// Package llmgw implements the LLM governance seam.
package llmgw

import (
	"context"
	"math/rand"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	llmgwdb "github.com/choucisan/ai-gaokao-counselor/internal/llmgw/dbgen"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type Service struct {
	llmgwv1.UnimplementedLLMGatewayServer
	llmgwv1.UnimplementedLLMBudgetControlServer

	pool                *pgxpool.Pool
	queries             *llmgwdb.Queries
	provider            Provider
	now                 func() time.Time
	newID               func() string
	evaluation          EvaluationPolicy
	budget              BudgetPolicy
	providerLimiter     ratelimit.Limiter
	providerMaxTotal    int64
	providerMaxPerModel int64
	providerAcquireWait time.Duration
	circuit             ratelimit.CircuitBreaker
	retryBaseDelay      time.Duration
	retryMaxDelay       time.Duration
	retryJitterRatio    float64
	random              func() float64
	sleep               func(context.Context, time.Duration) error
	metrics             *obs.RuntimeMetrics
}

const maxProviderAttempts int32 = 2

type Option func(*Service)

type BudgetPolicy struct {
	GlobalDailyLimitMicroCNY   int64
	BillingTimezone            string
	DefaultFreeAccountMicroCNY int64
	UnlimitedLocal             bool
}

func WithClock(now func() time.Time) Option {
	return func(s *Service) {
		if now != nil {
			s.now = now
		}
	}
}

func WithIDGenerator(newID func() string) Option {
	return func(s *Service) {
		if newID != nil {
			s.newID = newID
		}
	}
}

func WithMetrics(metrics *obs.RuntimeMetrics) Option {
	return func(s *Service) {
		s.metrics = metrics
	}
}

func WithBudgetPolicy(policy BudgetPolicy) Option {
	return func(s *Service) {
		if policy.BillingTimezone == "" {
			policy.BillingTimezone = "Asia/Shanghai"
		}
		s.budget = policy
	}
}

func WithProviderConcurrency(
	limiter ratelimit.Limiter,
	maxTotal int64,
	maxPerModel int64,
	acquireWait time.Duration,
) Option {
	return func(s *Service) {
		s.providerLimiter = limiter
		s.providerMaxTotal = maxTotal
		s.providerMaxPerModel = maxPerModel
		s.providerAcquireWait = acquireWait
	}
}

func WithProviderCircuit(circuit ratelimit.CircuitBreaker) Option {
	return func(s *Service) {
		s.circuit = circuit
	}
}

func WithRetryPolicy(
	base time.Duration,
	maxDelay time.Duration,
	jitterRatio float64,
	random func() float64,
) Option {
	return func(s *Service) {
		if base >= 0 {
			s.retryBaseDelay = base
		}
		if maxDelay >= 0 {
			s.retryMaxDelay = maxDelay
		}
		if jitterRatio >= 0 {
			s.retryJitterRatio = jitterRatio
		}
		if random != nil {
			s.random = random
		}
	}
}

func NewService(pool *pgxpool.Pool, provider Provider, opts ...Option) *Service {
	if provider == nil {
		provider = unavailableProvider{}
	}
	service := &Service{
		pool:     pool,
		queries:  llmgwdb.New(pool),
		provider: provider,
		now:      time.Now,
		newID:    uuid.NewString,
		budget: BudgetPolicy{
			BillingTimezone:            "Asia/Shanghai",
			DefaultFreeAccountMicroCNY: 3_000_000,
			UnlimitedLocal:             true,
		},
		retryBaseDelay:   100 * time.Millisecond,
		retryMaxDelay:    time.Second,
		retryJitterRatio: 0.2,
		random:           rand.Float64,
		sleep:            sleepContext,
		metrics:          obs.DefaultMetrics(),
	}
	for _, opt := range opts {
		opt(service)
	}
	return service
}

func sleepContext(ctx context.Context, delay time.Duration) error {
	if delay <= 0 {
		return nil
	}
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

type governedRequest struct {
	PrincipalID        string
	SessionID          string
	RunID              string
	Role               string
	ReleaseID          string
	LogicalCallID      string
	PromptTemplateKey  string
	PromptVersion      string
	SchemaKey          string
	SchemaVersion      string
	DataClassification string
	Messages           []ProviderMessage
	RawSchema          string
	PromptVariables    map[string]string
	Temperature        float64
	MaxTokens          int32
	TimeoutMS          int32
	TraceID            string
}

type runBinding struct {
	releaseStatus string
	remainingMS   int64
}

type modelPrice struct {
	modelID    string
	provider   string
	inputRate  int64
	outputRate int64
}

type routeConfig struct {
	version                string
	priceVersion           string
	primaryModel           string
	allowedDataClasses     []string
	maxOutput              int32
	timeoutMS              int32
	maxAttempts            int32
	allowResultCache       bool
	requiresResponseSchema bool
	models                 []modelPrice
}

type promptTemplate struct {
	key      string
	version  string
	system   string
	user     string
	digest   string
	messages []ProviderMessage
}

type preparedCall struct {
	logicalCallPK        string
	ledgerEntryID        string
	attemptID            string
	principalID          string
	sessionID            string
	runID                string
	role                 string
	releaseID            string
	dataClassification   string
	logicalCallID        string
	requestHash          string
	route                routeConfig
	prompt               promptTemplate
	schema               *responseSchema
	selected             modelPrice
	inputBound           int64
	outputBound          int64
	reservedTokens       int64
	reservedCost         int64
	attemptTokenCap      int64
	attemptCostCap       int64
	cacheKeyHash         string
	cacheClaimToken      string
	cacheHit             bool
	accountBudgetApplied bool
	platformPeriodStart  *time.Time
	providerRequest      ProviderRequest
	providerCapacity     []ratelimit.Lease
	traceID              string
	startedAt            time.Time
	attemptStartedAt     time.Time
}

type canonicalRequest struct {
	Role               string            `json:"role"`
	Messages           []ProviderMessage `json:"messages"`
	PromptTemplateKey  string            `json:"prompt_template_key"`
	PromptVersion      string            `json:"prompt_template_version"`
	SchemaKey          string            `json:"response_schema_key"`
	SchemaVersion      string            `json:"response_schema_version"`
	DataClassification string            `json:"data_classification"`
	Temperature        float64           `json:"temperature"`
	MaxOutputTokens    int32             `json:"max_output_tokens"`
	TimeoutMS          int32             `json:"timeout_ms"`
	ReleaseID          string            `json:"release_id"`
	RouteVersion       string            `json:"route_version"`
	Models             []string          `json:"models"`
	PromptDigest       string            `json:"prompt_template_sha256"`
	SchemaDigest       string            `json:"response_schema_sha256,omitempty"`
}

type providerResult struct {
	Content           string         `json:"content"`
	StructuredOutput  map[string]any `json:"structured_output,omitempty"`
	InputTokens       int64          `json:"input_tokens"`
	OutputTokens      int64          `json:"output_tokens"`
	ProviderRequestID string         `json:"provider_request_id,omitempty"`
	FinishReason      string         `json:"finish_reason"`
}
