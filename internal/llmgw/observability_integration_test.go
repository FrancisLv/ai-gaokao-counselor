//go:build integration

package llmgw_test

import (
	"context"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
	kerrors "github.com/go-kratos/kratos/v2/errors"
	"go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/metric/metricdata"
)

func TestProviderCostMetricCountsOnceAcrossCacheAndReplay(
	t *testing.T,
) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(
		context.Background(),
		`
		UPDATE llm_role_route
		SET allow_result_cache = TRUE
		WHERE release_id = $1
		  AND role = 'profile'
		`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("启用结果缓存: %v", err)
	}
	provider := &fakeProvider{
		response: llmgw.ProviderResponse{
			Content:           "ok",
			InputTokens:       1000,
			OutputTokens:      500,
			ProviderRequestID: "provider-cost-once",
			FinishReason:      "STOP",
			UsageStatus:       llmgw.ProviderUsageTrusted,
		},
	}
	reader := metric.NewManualReader()
	meterProvider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer meterProvider.Shutdown(context.Background())
	runtimeMetrics := obs.NewRuntimeMetrics(
		meterProvider.Meter("llmgw-cost-test"),
	)
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithMetrics(runtimeMetrics),
	)
	ctx := trustedChatContext(fixture.principal)
	first, err := client.Chat(
		ctx,
		fixture.chatRequest("logical-cost-first"),
	)
	if err != nil {
		t.Fatalf("首次 Chat: %v", err)
	}
	if first.GetCacheHit() {
		t.Fatal("首次调用不应命中缓存")
	}
	second, err := client.Chat(
		ctx,
		fixture.chatRequest("logical-cost-cache"),
	)
	if err != nil {
		t.Fatalf("缓存 Chat: %v", err)
	}
	if !second.GetCacheHit() {
		t.Fatal("第二次同内容调用应命中缓存")
	}
	replayed, err := client.Chat(
		ctx,
		fixture.chatRequest("logical-cost-first"),
	)
	if err != nil {
		t.Fatalf("重放 Chat: %v", err)
	}
	if replayed.GetLogicalCallId() != "logical-cost-first" {
		t.Fatalf(
			"重放 logical_call_id = %q",
			replayed.GetLogicalCallId(),
		)
	}

	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(
		context.Background(),
		&resourceMetrics,
	); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	var costs []int64
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			if recorded.Name != obs.MetricLLMProviderCostMicroUSD {
				continue
			}
			sum, ok := recorded.Data.(metricdata.Sum[int64])
			if !ok {
				t.Fatalf(
					"cost metric type = %T",
					recorded.Data,
				)
			}
			for _, point := range sum.DataPoints {
				costs = append(costs, point.Value)
			}
		}
	}
	if len(costs) != 1 || costs[0] != 2000 {
		t.Fatalf(
			"provider cost metric = %v, want [2000]",
			costs,
		)
	}
	if tokens := int64MetricValue(
		t,
		reader,
		obs.MetricLLMProviderTokens,
	); tokens != 1500 {
		t.Fatalf(
			"provider token metric = %d, want 1500",
			tokens,
		)
	}
}

func TestBudgetRejectionMetricAndStableError(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 1)
	provider := &fakeProvider{
		response: llmgw.ProviderResponse{
			Content:      "must not be called",
			InputTokens:  100,
			OutputTokens: 50,
			UsageStatus:  llmgw.ProviderUsageTrusted,
		},
	}
	reader := metric.NewManualReader()
	meterProvider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer meterProvider.Shutdown(context.Background())
	runtimeMetrics := obs.NewRuntimeMetrics(
		meterProvider.Meter("llmgw-budget-test"),
	)
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithMetrics(runtimeMetrics),
	)
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-budget-metric"),
	)
	if err == nil {
		t.Fatal("budget rejection unexpectedly succeeded")
	}
	if got := kerrors.Reason(err); got != llmgw.ReasonAccountBudgetExceeded {
		t.Fatalf(
			"stable reason = %q, want %q",
			got,
			llmgw.ReasonAccountBudgetExceeded,
		)
	}
	if got := int64MetricValue(
		t,
		reader,
		obs.MetricLLMBudgetRejections,
	); got != 1 {
		t.Fatalf(
			"budget rejection metric = %d, want 1",
			got,
		)
	}
}

func TestProviderCircuitStateMetricUpdatesOnTransition(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	redisServer := miniredis.RunT(t)
	breaker := ratelimit.NewRedisCircuitBreaker(
		redisServer.Addr(),
		2,
		time.Minute,
	)
	reader := metric.NewManualReader()
	meterProvider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer meterProvider.Shutdown(context.Background())
	runtimeMetrics := obs.NewRuntimeMetrics(
		meterProvider.Meter("llmgw-circuit-metric-test"),
	)
	provider := &fakeProvider{
		err: &llmgw.ProviderFailure{
			Code:      llmgw.ReasonProviderUnavailable,
			Retryable: false,
		},
	}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderCircuit(breaker),
		llmgw.WithMetrics(runtimeMetrics),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	for index := 0; index < 2; index++ {
		if _, err := client.Chat(
			trustedChatContext(fixture.principal),
			fixture.chatRequest("logical-circuit-metric-"+string(rune('1'+index))),
		); err == nil {
			t.Fatal("故障注入应返回错误")
		}
	}
	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(
		context.Background(),
		&resourceMetrics,
	); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	found := false
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			if recorded.Name != obs.MetricLLMProviderCircuitState {
				continue
			}
			gauge, ok := recorded.Data.(metricdata.Gauge[int64])
			if !ok {
				t.Fatalf("circuit metric type = %T", recorded.Data)
			}
			for _, point := range gauge.DataPoints {
				if point.Value == 2 {
					found = true
				}
			}
		}
	}
	if !found {
		t.Fatal("熔断打开后未发布 state=2 指标")
	}
}

func int64MetricValue(
	t *testing.T,
	reader *metric.ManualReader,
	name string,
) int64 {
	t.Helper()
	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(
		context.Background(),
		&resourceMetrics,
	); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	var total int64
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			if recorded.Name != name {
				continue
			}
			sum, ok := recorded.Data.(metricdata.Sum[int64])
			if !ok {
				t.Fatalf("metric %s type = %T", name, recorded.Data)
			}
			for _, point := range sum.DataPoints {
				total += point.Value
			}
		}
	}
	return total
}
