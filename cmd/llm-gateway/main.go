// svc-llm-gateway：LLM 治理服务（Kratos gRPC）。
//
// 职责：按 role 路由模型、缓存、预算闸门、重试/降级、成本记账。
// 关键约束：
//   - 模型 key 只存在于此服务；
//   - 直连模型厂商，**绝不回调 svc-orchestrator**（否则破坏单向 DAG）。
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/go-kratos/kratos/v2"
	"github.com/go-kratos/kratos/v2/transport/grpc"
	"github.com/jackc/pgx/v5/pgxpool"
	"gopkg.in/yaml.v3"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type bootstrap struct {
	Server struct {
		GRPC struct {
			Addr    string `yaml:"addr"`
			Timeout string `yaml:"timeout"`
		} `yaml:"grpc"`
	} `yaml:"server"`
	LLM struct {
		Database struct {
			DSNEnv string `yaml:"dsn_env"`
		} `yaml:"database"`
		Provider struct {
			Mode        string `yaml:"mode"`
			BaseURLEnv  string `yaml:"base_url_env"`
			APIKeyEnv   string `yaml:"api_key_env"`
			HTTPTimeout string `yaml:"http_timeout"`
		} `yaml:"provider"`
	} `yaml:"llm"`
}

func main() {
	shutdown, obsErr := obs.Init(
		context.Background(),
		"svc-llm-gateway",
		os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
	)
	if obsErr != nil {
		log.Printf("OpenTelemetry disabled: %v", obsErr)
	} else {
		defer obs.Shutdown(shutdown)
	}

	configPath := flag.String("conf", "configs/llm-gateway.yaml", "服务配置文件路径")
	grpcAddr := flag.String("grpc-addr", "", "覆盖 gRPC 监听地址")
	evaluationReleaseID := flag.String("evaluation-release-id", "", "显式授权的 STAGING 评测 release")
	evaluationPrincipalID := flag.String("evaluation-principal-id", "", "显式授权的评测主体")
	evaluationSessionID := flag.String("evaluation-session-id", "", "显式授权的评测会话")
	evaluationMaxAttempts := flag.Int64("evaluation-max-provider-attempts", 0, "评测 provider attempts 硬上限")
	evaluationPolicyFile := flag.String("evaluation-policy-file", "", "多会话/角色 STAGING 评测放行策略 JSON 文件")
	flag.Parse()
	config := loadConfig(*configPath)
	if mode := os.Getenv("LLM_PROVIDER_MODE"); mode != "" {
		config.LLM.Provider.Mode = mode
	}
	dsnEnv := config.LLM.Database.DSNEnv
	if dsnEnv == "" {
		dsnEnv = "LLMGW_DSN"
	}
	dsn := os.Getenv(dsnEnv)
	if dsn == "" {
		log.Fatalf("%s 未配置", dsnEnv)
	}
	pool, err := pgxpool.New(context.Background(), dsn)
	if err != nil {
		log.Fatal("模型网关数据库配置不可用")
	}
	defer pool.Close()
	if err := pool.Ping(context.Background()); err != nil {
		log.Fatal("模型网关数据库连接不可用")
	}

	addr := *grpcAddr
	if addr == "" {
		addr = config.Server.GRPC.Addr
	}
	if addr == "" {
		addr = ":9001"
	}
	timeout := 120 * time.Second
	if parsed, err := time.ParseDuration(config.Server.GRPC.Timeout); err == nil && parsed > 0 {
		timeout = parsed
	}
	gs := grpc.NewServer(
		grpc.Address(addr),
		grpc.Timeout(timeout),
		grpc.Options(obs.GRPCServerOption()),
	)
	var provider llmgw.Provider
	switch config.LLM.Provider.Mode {
	case "fail_closed":
		provider = nil
	case "deepseek":
		apiKeyEnv := config.LLM.Provider.APIKeyEnv
		if apiKeyEnv == "" {
			apiKeyEnv = "DEEPSEEK_API_KEY"
		}
		baseURLEnv := config.LLM.Provider.BaseURLEnv
		if baseURLEnv == "" {
			baseURLEnv = "DEEPSEEK_BASE_URL"
		}
		apiKey := os.Getenv(apiKeyEnv)
		if apiKey == "" {
			log.Fatalf("%s 未配置", apiKeyEnv)
		}
		baseURL := os.Getenv(baseURLEnv)
		if baseURL == "" {
			baseURL = "https://api.deepseek.com"
		}
		httpTimeout := 60 * time.Second
		if parsed, err := time.ParseDuration(config.LLM.Provider.HTTPTimeout); err == nil && parsed > 0 {
			httpTimeout = parsed
		}
		provider, err = llmgw.NewDeepSeekProvider(
			baseURL,
			apiKey,
			&http.Client{Timeout: httpTimeout},
		)
		if err != nil {
			log.Fatal("DeepSeek provider 配置不可用")
		}
	default:
		log.Fatalf("不支持的 LLM provider mode: %s", config.LLM.Provider.Mode)
	}
	serviceOptions := make([]llmgw.Option, 0, 1)
	legacyEvaluationFlags := *evaluationReleaseID != "" ||
		*evaluationPrincipalID != "" ||
		*evaluationSessionID != "" ||
		*evaluationMaxAttempts != 0
	if *evaluationPolicyFile != "" && legacyEvaluationFlags {
		log.Fatal("评测放行策略文件不能与单会话评测参数同时使用")
	}
	if *evaluationPolicyFile != "" {
		policy, err := loadEvaluationPolicyFile(*evaluationPolicyFile)
		if err != nil {
			log.Fatalf("评测放行策略不可用: %v", err)
		}
		serviceOptions = append(
			serviceOptions,
			llmgw.WithEvaluationPolicy(policy),
		)
	} else if legacyEvaluationFlags {
		if *evaluationReleaseID == "" ||
			*evaluationPrincipalID == "" ||
			*evaluationSessionID == "" ||
			*evaluationMaxAttempts < 1 {
			log.Fatal("评测放行参数必须完整且 provider attempts 上限为正数")
		}
		serviceOptions = append(
			serviceOptions,
			llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
				ReleaseID:           *evaluationReleaseID,
				PrincipalID:         *evaluationPrincipalID,
				SessionIDs:          []string{*evaluationSessionID},
				Roles:               []string{"report_explain"},
				MaxProviderAttempts: *evaluationMaxAttempts,
			}),
		)
	}
	serviceOptions = append(
		serviceOptions,
		llmgw.WithBudgetPolicy(loadBudgetPolicy()),
	)
	serviceOptions = append(
		serviceOptions,
		loadProviderResilienceOptions()...,
	)
	service := llmgw.NewService(pool, provider, serviceOptions...)
	llmgwv1.RegisterLLMGatewayServer(gs, service)
	llmgwv1.RegisterLLMBudgetControlServer(gs, service)
	metricsCtx, metricsCancel := context.WithCancel(
		context.Background(),
	)
	defer metricsCancel()
	go service.RunReconciliationMetrics(
		metricsCtx,
		15*time.Second,
	)

	app := kratos.New(
		kratos.Name("svc-llm-gateway"),
		kratos.Server(gs),
	)
	if err := app.Run(); err != nil {
		log.Fatal(err)
	}
}

func loadProviderResilienceOptions() []llmgw.Option {
	addr := strings.TrimSpace(os.Getenv("CONCURRENCY_REDIS_ADDR"))
	if addr == "" {
		addr = strings.TrimSpace(os.Getenv("RATE_LIMIT_REDIS_ADDR"))
	}
	parse := func(name string) int64 {
		raw := strings.TrimSpace(os.Getenv(name))
		if raw == "" {
			return 0
		}
		value, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || value < 0 {
			log.Fatalf("%s 必须是非负整数", name)
		}
		return value
	}
	maxTotal := parse("LLM_MAX_INFLIGHT_TOTAL")
	maxPerModel := parse("LLM_MAX_INFLIGHT_PER_MODEL")
	waitMS := parse("LLM_PROVIDER_ACQUIRE_WAIT_MS")
	if waitMS == 0 {
		waitMS = 1000
	}
	retryBaseMS := parse("LLM_RETRY_BASE_DELAY_MS")
	if retryBaseMS == 0 {
		retryBaseMS = 100
	}
	retryMaxMS := parse("LLM_RETRY_MAX_DELAY_MS")
	if retryMaxMS == 0 {
		retryMaxMS = 1000
	}
	jitterRatio := 0.2
	if raw := strings.TrimSpace(os.Getenv("LLM_RETRY_JITTER_RATIO")); raw != "" {
		parsed, err := strconv.ParseFloat(raw, 64)
		if err != nil || parsed < 0 || parsed > 1 {
			log.Fatal("LLM_RETRY_JITTER_RATIO 必须在 0 到 1 之间")
		}
		jitterRatio = parsed
	}
	options := []llmgw.Option{
		llmgw.WithRetryPolicy(
			time.Duration(retryBaseMS)*time.Millisecond,
			time.Duration(retryMaxMS)*time.Millisecond,
			jitterRatio,
			nil,
		),
	}
	appEnv := strings.ToLower(strings.TrimSpace(os.Getenv("APP_ENV")))
	production := appEnv == "production" || appEnv == "staging"
	if addr == "" {
		if production {
			log.Fatal("正式和预发环境必须配置模型并发 Redis")
		}
		return options
	}
	if maxTotal <= 0 || maxPerModel <= 0 {
		if production {
			log.Fatal("正式和预发环境必须配置模型在途并发上限")
		}
		return options
	}
	limiter := ratelimit.NewRedisLimiter(addr)
	pingCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	err := limiter.Ping(pingCtx)
	cancel()
	if err != nil {
		log.Fatal("模型并发 Redis 不可用")
	}
	circuit := ratelimit.NewRedisCircuitBreaker(
		addr,
		3,
		30*time.Second,
	)
	pingCtx, cancel = context.WithTimeout(context.Background(), 3*time.Second)
	err = circuit.Ping(pingCtx)
	cancel()
	if err != nil {
		log.Fatal("模型熔断 Redis 不可用")
	}
	options = append(
		options,
		llmgw.WithProviderConcurrency(
			limiter,
			maxTotal,
			maxPerModel,
			time.Duration(waitMS)*time.Millisecond,
		),
		llmgw.WithProviderCircuit(circuit),
	)
	return options
}

func loadBudgetPolicy() llmgw.BudgetPolicy {
	timezone := strings.TrimSpace(os.Getenv("BUDGET_TIMEZONE"))
	if timezone == "" {
		timezone = "Asia/Shanghai"
	}
	if _, err := time.LoadLocation(timezone); err != nil &&
		timezone != "Asia/Shanghai" {
		log.Fatalf("BUDGET_TIMEZONE 无效: %v", err)
	}
	defaultFree := int64(3_000_000)
	if raw := strings.TrimSpace(
		os.Getenv("DEFAULT_FREE_ACCOUNT_BUDGET_MICRO_CNY"),
	); raw != "" {
		parsed, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || parsed < 0 {
			log.Fatal("DEFAULT_FREE_ACCOUNT_BUDGET_MICRO_CNY 必须是非负整数")
		}
		defaultFree = parsed
	}
	var globalLimit int64
	if raw := strings.TrimSpace(
		os.Getenv("GLOBAL_DAILY_BUDGET_MICRO_CNY"),
	); raw != "" {
		parsed, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || parsed <= 0 {
			log.Fatal("GLOBAL_DAILY_BUDGET_MICRO_CNY 必须是正整数")
		}
		globalLimit = parsed
	}
	appEnv := strings.ToLower(strings.TrimSpace(os.Getenv("APP_ENV")))
	unlimitedLocal := strings.EqualFold(
		strings.TrimSpace(os.Getenv("GLOBAL_BUDGET_UNLIMITED_LOCAL")),
		"true",
	)
	if appEnv == "production" || appEnv == "staging" {
		if globalLimit <= 0 {
			log.Fatal("正式和预发环境必须配置 GLOBAL_DAILY_BUDGET_MICRO_CNY")
		}
		if unlimitedLocal {
			log.Fatal("正式和预发环境禁止 GLOBAL_BUDGET_UNLIMITED_LOCAL")
		}
	}
	if unlimitedLocal {
		if appEnv != "local" && appEnv != "test" {
			log.Fatal(
				"GLOBAL_BUDGET_UNLIMITED_LOCAL 只允许用于 APP_ENV=local/test",
			)
		}
	} else if globalLimit <= 0 {
		log.Fatal(
			"必须配置 GLOBAL_DAILY_BUDGET_MICRO_CNY，或显式启用" +
				"本地/test 无限额度",
		)
	}
	return llmgw.BudgetPolicy{
		GlobalDailyLimitMicroCNY:   globalLimit,
		BillingTimezone:            timezone,
		DefaultFreeAccountMicroCNY: defaultFree,
		UnlimitedLocal:             unlimitedLocal,
	}
}

func loadEvaluationPolicyFile(
	path string,
) (llmgw.EvaluationPolicy, error) {
	file, err := os.Open(path)
	if err != nil {
		return llmgw.EvaluationPolicy{}, fmt.Errorf("open policy file: %w", err)
	}
	defer file.Close()
	decoder := json.NewDecoder(file)
	decoder.DisallowUnknownFields()
	var policy llmgw.EvaluationPolicy
	if err := decoder.Decode(&policy); err != nil {
		return llmgw.EvaluationPolicy{}, fmt.Errorf("decode policy file: %w", err)
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		if err == nil {
			err = fmt.Errorf("multiple JSON documents")
		}
		return llmgw.EvaluationPolicy{}, fmt.Errorf("decode policy file: %w", err)
	}
	normalized, err := llmgw.NormalizeEvaluationPolicy(policy)
	if err != nil {
		return llmgw.EvaluationPolicy{}, err
	}
	return normalized, nil
}

func loadConfig(path string) bootstrap {
	config := bootstrap{}
	config.Server.GRPC.Addr = ":9001"
	config.Server.GRPC.Timeout = "120s"
	config.LLM.Database.DSNEnv = "LLMGW_DSN"
	config.LLM.Provider.Mode = "fail_closed"
	config.LLM.Provider.BaseURLEnv = "DEEPSEEK_BASE_URL"
	config.LLM.Provider.APIKeyEnv = "DEEPSEEK_API_KEY"
	config.LLM.Provider.HTTPTimeout = "60s"

	body, err := os.ReadFile(path)
	if err != nil {
		log.Fatalf("读取配置失败: %v", err)
	}
	if err := yaml.Unmarshal(body, &config); err != nil {
		log.Fatalf("解析配置失败: %v", err)
	}
	return config
}
