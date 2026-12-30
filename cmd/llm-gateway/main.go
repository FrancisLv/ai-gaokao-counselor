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
	"time"

	"github.com/go-kratos/kratos/v2"
	"github.com/go-kratos/kratos/v2/transport/grpc"
	"github.com/jackc/pgx/v5/pgxpool"
	"gopkg.in/yaml.v3"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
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
	service := llmgw.NewService(pool, provider, serviceOptions...)
	llmgwv1.RegisterLLMGatewayServer(gs, service)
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
