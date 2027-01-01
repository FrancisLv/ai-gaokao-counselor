//go:build integration

package llmgw_test

import (
	"context"
	"testing"

	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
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
