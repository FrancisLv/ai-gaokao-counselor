// svc-gateway：唯一对外的入口（Kratos HTTP + SSE）。
//
// 职责：HTTP/SSE 接入、鉴权、限流、会话、HITL 门控与推送。
// 它是对 svc-orchestrator 的「上游调用方」，不直接连接模型供应商或算法；
// 额度管理控制面直接调用 svc-llm-gateway 的 BudgetControl 内部 gRPC。
package main

import (
	"context"
	"log"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/go-kratos/kratos/v2"
	"github.com/go-kratos/kratos/v2/transport/http"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"

	gatewayv1 "github.com/choucisan/ai-gaokao-counselor/api/gateway/v1"
	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	orchestratorv1 "github.com/choucisan/ai-gaokao-counselor/api/orchestrator/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/gateway"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/middleware"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

// 正式报告同时携带候选、专业、证据与校验详情，可能超过 gRPC 默认 4 MiB。
const maxOrchestratorResponseBytes = 16 << 20

func main() {
	shutdown, err := obs.Init(
		context.Background(),
		"svc-gateway",
		os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
	)
	if err != nil {
		log.Printf("OpenTelemetry disabled: %v", err)
	} else {
		defer obs.Shutdown(shutdown)
	}

	orchestratorAddr := os.Getenv("ORCHESTRATOR_ENDPOINT")
	if orchestratorAddr == "" {
		orchestratorAddr = "localhost:9100"
	}
	conn, err := newOrchestratorClient(orchestratorAddr)
	if err != nil {
		log.Fatal(err)
	}
	defer conn.Close()
	llmGatewayAddr := os.Getenv("LLM_GATEWAY_ENDPOINT")
	if llmGatewayAddr == "" {
		llmGatewayAddr = "localhost:9001"
	}
	llmGatewayConn, err := newOrchestratorClient(llmGatewayAddr)
	if err != nil {
		log.Fatal(err)
	}
	defer llmGatewayConn.Close()

	dsn := os.Getenv("GATEWAY_DSN")
	var pool *pgxpool.Pool
	var identity *gateway.PostgresIdentity
	var admin *gateway.PostgresAdmin
	var charters *gateway.PostgresCharterImports
	var employees *gateway.PostgresEmployeeIdentity
	supportedApplicationYear := gateway.DefaultSupportedApplicationYear
	if raw := strings.TrimSpace(
		os.Getenv("SUPPORTED_APPLICATION_YEAR"),
	); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed <= 0 {
			log.Fatal("SUPPORTED_APPLICATION_YEAR 必须是正整数")
		}
		supportedApplicationYear = parsed
	}
	mfaMode, err := gateway.ParseEmployeeMFAMode(os.Getenv("ADMIN_MFA_MODE"))
	if err != nil {
		log.Fatal(err)
	}
	employeeAuthOptions := gateway.EmployeeAuthOptions{
		CookieSecure: os.Getenv("GATEWAY_COOKIE_SECURE") != "false",
		MFAMode:      mfaMode,
	}
	if dsn != "" {
		pool, err = pgxpool.New(context.Background(), dsn)
		if err != nil {
			log.Fatal(err)
		}
		defer pool.Close()
		identity, err = gateway.NewPostgresIdentity(pool)
		if err != nil {
			log.Fatal(err)
		}
		admin, err = gateway.NewPostgresAdmin(pool)
		if err != nil {
			log.Fatal(err)
		}
		totpKey, err := gateway.LoadTOTPEncryptionKey(
			os.Getenv("ADMIN_TOTP_ENCRYPTION_KEY"),
		)
		if err != nil {
			if mfaMode != gateway.EmployeeMFAOff {
				log.Printf("管理后台员工认证不可用: %v", err)
			}
		} else {
			employees, err = gateway.NewPostgresEmployeeIdentity(
				pool,
				totpKey,
				employeeAuthOptions,
			)
			if err != nil {
				log.Fatal(err)
			}
		}
		if employees == nil && mfaMode == gateway.EmployeeMFAOff {
			employees, err = gateway.NewPostgresEmployeeIdentity(
				pool,
				nil,
				employeeAuthOptions,
			)
			if err != nil {
				log.Fatal(err)
			}
		}
		charterStorageDir := os.Getenv("CHARTER_STORAGE_DIR")
		if charterStorageDir == "" {
			charterStorageDir = "var/charter-store"
		}
		objects, err := gateway.NewLocalCharterObjectStore(charterStorageDir)
		if err != nil {
			log.Fatal(err)
		}
		charters, err = gateway.NewPostgresCharterImports(pool, objects)
		if err != nil {
			log.Fatal(err)
		}
	}

	gatewayAddr := os.Getenv("GATEWAY_ADDR")
	if gatewayAddr == "" {
		gatewayAddr = ":8000"
	}
	var runtimeRateLimiter *gateway.RuntimeRateLimiter
	redisAddr := strings.TrimSpace(os.Getenv("RATE_LIMIT_REDIS_ADDR"))
	appEnv := strings.ToLower(strings.TrimSpace(os.Getenv("APP_ENV")))
	if redisAddr == "" {
		if appEnv == "production" || appEnv == "staging" {
			log.Fatal("正式和预发环境必须配置 RATE_LIMIT_REDIS_ADDR")
		}
	} else {
		redisLimiter := ratelimit.NewRedisLimiter(redisAddr)
		pingCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		err := redisLimiter.Ping(pingCtx)
		cancel()
		if err != nil {
			log.Fatal("共享限流 Redis 不可用")
		}
		runtimeRateLimiter = gateway.NewRuntimeRateLimiter(
			redisLimiter,
			gateway.DefaultRateLimitPolicy(),
		)
	}
	httpFilters := []http.FilterFunc{}
	if runtimeRateLimiter != nil {
		httpFilters = append(
			httpFilters,
			gateway.RateLimitFilter(runtimeRateLimiter),
		)
	}
	hs := http.NewServer(
		http.Address(gatewayAddr),
		http.Timeout(60*time.Second),
		http.Middleware(middleware.Default()...),
		http.Filter(httpFilters...),
	)
	orchestratorClient := orchestratorv1.NewOrchestratorClient(conn)
	var service *gateway.Service
	if identity == nil {
		log.Print("GATEWAY_DSN 未设置：账号与私有接口不可用")
		service = gateway.NewServiceForOrchestrator(orchestratorClient)
	} else {
		service = gateway.NewServiceForOrchestratorWithIdentityAndAdmin(
			orchestratorClient,
			identity,
			admin,
			gateway.AuthOptions{
				CookieSecure: os.Getenv("GATEWAY_COOKIE_SECURE") != "false",
			},
		)
		service.SetCharterImports(charters)
		service.SetRuleBindingSampling(admin)
		service.SetCharterRuleSets(admin)
		service.SetMajorClassResolutions(admin)
		service.SetMajorClassResolutionHistory(admin)
		service.SetNationalMajorCatalogs(admin)
		service.SetSchoolMajorDirectories(admin)
		service.SetMajorCategoryDiscoveryJobs(admin)
		service.SetAcademicUnitResolutions(admin)
		service.SetCharterRulePlanCheck(admin)
		service.SetProfileScopeResolver(
			gateway.NewPostgresProfileScopeResolver(
				pool,
				supportedApplicationYear,
			),
		)
		if employees != nil {
			service.SetEmployeeIdentity(employees, employeeAuthOptions)
		}
		accountDirectory, err := gateway.NewPostgresAccountDirectory(pool)
		if err != nil {
			log.Fatal(err)
		}
		service.SetAccountDirectory(accountDirectory)
	}
	service.SetBudgetControl(
		llmgwv1.NewLLMBudgetControlClient(llmGatewayConn),
	)
	service.SetRuntimeRateLimiter(runtimeRateLimiter)
	gatewayv1.RegisterGatewayHTTPServer(
		hs,
		service,
	)
	gateway.RegisterRunEventStream(
		hs,
		service,
		gateway.EventStreamOptions{},
	)
	gateway.RegisterCharterAdminRoutes(hs, service)
	gateway.RegisterProfileScopeRoutes(hs, service)
	gateway.RegisterEmployeeAdminAuthRoutes(hs, service)
	gateway.RegisterQuotaRoutes(hs, service)
	if identity != nil {
		go func() {
			ticker := time.NewTicker(24 * time.Hour)
			defer ticker.Stop()
			for {
				if err := service.CleanupDormantAccounts(
					context.Background(),
				); err != nil {
					log.Printf("dormant account cleanup failed: %v", err)
				}
				if err := service.CleanupDormantEmployees(
					context.Background(),
				); err != nil {
					log.Printf("dormant employee cleanup failed: %v", err)
				}
				<-ticker.C
			}
		}()
	}

	app := kratos.New(
		kratos.Name("svc-gateway"),
		kratos.Server(hs),
	)
	if err := app.Run(); err != nil {
		log.Fatal(err)
	}
}

func newOrchestratorClient(
	target string,
	opts ...grpc.DialOption,
) (*grpc.ClientConn, error) {
	dialOptions := []grpc.DialOption{
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		obs.GRPCClientOption(),
		grpc.WithDefaultCallOptions(
			grpc.MaxCallRecvMsgSize(maxOrchestratorResponseBytes),
		),
	}
	dialOptions = append(dialOptions, opts...)
	return grpc.NewClient(target, dialOptions...)
}
