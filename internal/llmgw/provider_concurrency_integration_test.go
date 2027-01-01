//go:build integration

package llmgw_test

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"google.golang.org/grpc/codes"

	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type fakeConcurrencyLimiter struct {
	deny     bool
	acquires int
	releases int
	mu       sync.Mutex
}

type fakeCircuitBreaker struct {
	allow        bool
	failures     int
	successes    int
	lastProvider string
	lastModel    string
}

func (f *fakeCircuitBreaker) Allow(
	_ context.Context,
	provider string,
	model string,
) (bool, time.Duration, error) {
	f.lastProvider = provider
	f.lastModel = model
	return f.allow, 0, nil
}

func (f *fakeCircuitBreaker) RecordSuccess(
	_ context.Context,
	provider string,
	model string,
) error {
	f.successes++
	f.lastProvider = provider
	f.lastModel = model
	return nil
}

func (f *fakeCircuitBreaker) RecordFailure(
	_ context.Context,
	provider string,
	model string,
) error {
	f.failures++
	f.lastProvider = provider
	f.lastModel = model
	return nil
}

func (f *fakeConcurrencyLimiter) Take(
	context.Context,
	string,
	int64,
	time.Duration,
) (ratelimit.Decision, error) {
	return ratelimit.Decision{Allowed: true}, nil
}

func (f *fakeConcurrencyLimiter) Acquire(
	_ context.Context,
	key string,
	_ int64,
	_ time.Duration,
	_ time.Duration,
) (ratelimit.Lease, bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.acquires++
	if f.deny {
		return ratelimit.Lease{}, false, nil
	}
	return ratelimit.Lease{Key: key, Token: "lease"}, true, nil
}

func (f *fakeConcurrencyLimiter) Release(
	context.Context,
	ratelimit.Lease,
) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.releases++
	return nil
}

func (f *fakeConcurrencyLimiter) Renew(
	context.Context,
	ratelimit.Lease,
	time.Duration,
) error {
	return nil
}

func (f *fakeConcurrencyLimiter) Reset(context.Context, string) error {
	return nil
}

func TestProviderConcurrencyDeniesBeforeProviderCall(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{
		err: errors.New("provider must not be called"),
	}
	limiter := &fakeConcurrencyLimiter{deny: true}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderConcurrency(limiter, 1, 1, 0),
	)
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-provider-capacity"),
	)
	assertStableError(
		t,
		err,
		codes.Unavailable,
		llmgw.ReasonProviderCapacityExceeded,
	)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("并发拒绝仍调用 provider %d 次", len(calls))
	}
	var reserved int64
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT COALESCE(SUM(cost_reserved_micro_usd), 0)
		FROM llm_budget_scope
		WHERE principal_id = $1
	`, fixture.principal).Scan(&reserved); err != nil {
		t.Fatalf("读取并发拒绝后的预占: %v", err)
	}
	if reserved != 0 {
		t.Fatalf("并发拒绝未释放预占: %d", reserved)
	}
	var logicalCalls, attempts int
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_logical_call`,
	).Scan(&logicalCalls); err != nil {
		t.Fatalf("统计并发拒绝 logical call: %v", err)
	}
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_provider_attempt`,
	).Scan(&attempts); err != nil {
		t.Fatalf("统计并发拒绝 provider attempt: %v", err)
	}
	if logicalCalls != 0 || attempts != 0 {
		t.Fatalf(
			"并发拒绝创建了账本记录: logical=%d attempt=%d",
			logicalCalls,
			attempts,
		)
	}
}

func TestProviderConcurrencyLeaseReleasedAfterCall(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{
		response: llmgw.ProviderResponse{
			Content:      "ok",
			InputTokens:  10,
			OutputTokens: 5,
			FinishReason: "STOP",
			UsageStatus:  llmgw.ProviderUsageTrusted,
		},
	}
	limiter := &fakeConcurrencyLimiter{}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderConcurrency(limiter, 1, 1, 0),
	)
	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-provider-concurrency-release"),
	); err != nil {
		t.Fatalf("Chat: %v", err)
	}
	limiter.mu.Lock()
	defer limiter.mu.Unlock()
	if limiter.acquires != 2 || limiter.releases != 2 {
		t.Fatalf(
			"并发租约 acquires=%d releases=%d, want 2/2",
			limiter.acquires,
			limiter.releases,
		)
	}
}

func TestProviderCircuitOpenRejectsWithoutProviderCall(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{}
	circuit := &fakeCircuitBreaker{allow: false}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderCircuit(circuit),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-circuit-open"),
	)
	assertStableError(t, err, codes.Unavailable, llmgw.ReasonProviderCircuitOpen)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("熔断打开仍调用 provider %d 次", len(calls))
	}
}

func TestProviderFallbackRecordsCircuitSuccess(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.enableFallback(t)
	provider := &fakeProvider{
		behaviors: []fakeBehavior{
			{
				err: &llmgw.ProviderFailure{
					Code:      llmgw.ReasonProviderUnavailable,
					Retryable: true,
				},
			},
			{
				response: llmgw.ProviderResponse{
					Content:      "fallback-ok",
					InputTokens:  10,
					OutputTokens: 5,
					FinishReason: "STOP",
					UsageStatus:  llmgw.ProviderUsageTrusted,
				},
			},
		},
	}
	circuit := &fakeCircuitBreaker{allow: true}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderCircuit(circuit),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	response, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-circuit-fallback"),
	)
	if err != nil {
		t.Fatalf("fallback Chat: %v", err)
	}
	if response.GetContent() != "fallback-ok" {
		t.Fatalf("fallback content = %q", response.GetContent())
	}
	if circuit.failures != 1 || circuit.successes != 1 {
		t.Fatalf(
			"熔断记录 failures=%d successes=%d",
			circuit.failures,
			circuit.successes,
		)
	}
}
