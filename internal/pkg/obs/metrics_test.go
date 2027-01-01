package obs

import (
	"context"
	"slices"
	"strings"
	"testing"
	"time"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/metric/metricdata"
)

func TestHistogramBucketsCoverShortAndMultiSecondRuns(
	t *testing.T,
) {
	required := []float64{0.3, 0.4, 1, 2, 6, 7, 8, 12, 15, 20, 25}
	for _, boundary := range required {
		if !slices.Contains(histogramBuckets, boundary) {
			t.Fatalf(
				"histogram buckets missing %.1fs: %v",
				boundary,
				histogramBuckets,
			)
		}
	}
	if !slices.IsSorted(histogramBuckets) {
		t.Fatalf(
			"histogram buckets are not sorted: %v",
			histogramBuckets,
		)
	}
}

func TestRuntimeMetricsUseContractNamesAndBoundedLabels(
	t *testing.T,
) {
	reader := metric.NewManualReader()
	provider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer provider.Shutdown(context.Background())
	metrics := NewRuntimeMetrics(provider.Meter("metrics-test"))
	ctx := context.Background()
	secret := "sk-live-SECRET_METRIC"

	metrics.RunSubmitted(ctx, "GENERATE_PLAN")
	metrics.RunTerminal(
		ctx,
		"POLICY_QA",
		"FAILED",
		"release_id=secret/run-id",
	)
	metrics.RunQueueWait(ctx, "EXPLAIN_RESULT", 1.5)
	metrics.RunActiveExecution(
		ctx,
		"REVISE_PLAN",
		"SUCCEEDED",
		2.5,
	)
	metrics.AgentNodeDuration(
		ctx,
		"report_explanation_agent",
		"compose_answer",
		"SUCCEEDED",
		0.4,
	)
	metrics.AgentToolCall(
		ctx,
		"search_bound_policy",
		"READ_ONLY",
		"SUCCEEDED",
	)
	metrics.AgentModelCall(
		ctx,
		"report_explain",
		"deepseek-v4-pro",
		"SUCCEEDED",
	)
	metrics.AgentRecovery(
		ctx,
		"policy_answer_agent",
		"WORKER_TAKEOVER",
	)
	metrics.AgentDegraded(
		ctx,
		"POLICY_QA",
		"MODEL_TIMEOUT",
	)
	metrics.LLMProviderAttempt(
		ctx,
		"report_explain",
		"deepseek-v4-pro",
		"deepseek",
		"SUCCEEDED",
	)
	metrics.LLMProviderCost(
		ctx,
		"report_explain",
		"deepseek-v4-pro",
		"deepseek",
		1234,
	)
	metrics.LLMProviderTokenUsage(
		ctx,
		"report_explain",
		"deepseek-v4-pro",
		"deepseek",
		120,
		30,
	)
	metrics.LLMProviderCircuitState(
		ctx,
		"deepseek",
		"deepseek-v4-pro",
		2,
	)
	metrics.LLMBudgetRejection(ctx, "BUDGET_EXCEEDED")
	metrics.ReplaceLLMReconciliationPending(
		ctx,
		map[string]int64{
			"PROVIDER_TIMEOUT": 2,
			"session-id":       9,
		},
	)
	metrics.EligibilityGateResult(
		ctx,
		"GENERATE_PLAN",
		"PARTIAL",
	)
	metrics.RunSubmitted(ctx, secret)
	metrics.RunTerminal(ctx, secret, secret, secret)
	metrics.RunQueueWait(ctx, secret, 1)
	metrics.RunActiveExecution(ctx, secret, secret, 1)
	metrics.AgentNodeDuration(ctx, secret, secret, secret, 1)
	metrics.AgentToolCall(ctx, secret, secret, secret)
	metrics.AgentModelCall(ctx, secret, secret, secret)
	metrics.AgentRecovery(ctx, secret, secret)
	metrics.AgentDegraded(ctx, secret, secret)
	metrics.LLMProviderAttempt(ctx, secret, secret, secret, secret)
	metrics.LLMProviderCost(ctx, secret, secret, secret, 1)
	metrics.LLMProviderTokenUsage(ctx, secret, secret, secret, 1, 1)
	metrics.LLMProviderCircuitState(ctx, secret, secret, 2)
	metrics.LLMBudgetRejection(ctx, secret)
	metrics.ReplaceLLMReconciliationPending(
		ctx,
		map[string]int64{secret: 1},
	)
	metrics.EligibilityGateResult(ctx, secret, secret)

	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(ctx, &resourceMetrics); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	seen := map[string]bool{}
	forbiddenKeys := map[string]bool{
		"run_id":                true,
		"session_id":            true,
		"principal_id":          true,
		"agent_execution_id":    true,
		"result_version":        true,
		"parent_result_version": true,
		"checkpoint_thread_id":  true,
		"lease_owner":           true,
	}
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			seen[recorded.Name] = true
			for _, attrs := range metricAttributeSets(
				recorded.Data,
			) {
				for key, value := range attrs {
					if forbiddenKeys[key] {
						t.Fatalf(
							"metric %s exposed high-cardinality key %q",
							recorded.Name,
							key,
						)
					}
					if strings.Contains(value, secret) {
						t.Fatalf(
							"metric %s leaked sensitive value",
							recorded.Name,
						)
					}
					if key == "terminal_reason" && value == "release_id=secret/run-id" {
						t.Fatalf(
							"metric %s leaked free-text reason",
							recorded.Name,
						)
					}
				}
			}
		}
	}
	for _, name := range []string{
		MetricRunSubmitted,
		MetricRunTerminal,
		MetricRunQueueWait,
		MetricRunActiveExecution,
		MetricAgentNodeDuration,
		MetricAgentToolCalls,
		MetricAgentModelCalls,
		MetricAgentRecovery,
		MetricAgentRecoverySeriesStart,
		MetricAgentDegraded,
		MetricLLMProviderAttempts,
		MetricLLMProviderCostMicroCNY,
		MetricLLMProviderTokens,
		MetricLLMBudgetRejections,
		MetricLLMBudgetRejectionsSeriesStart,
		MetricLLMReconciliationPending,
		MetricLLMProviderCircuitState,
		MetricEligibilityGateResults,
	} {
		if !seen[name] {
			t.Errorf("missing metric %q", name)
		}
	}
}

func TestEventCountersPublishStableSeriesStartTimes(
	t *testing.T,
) {
	reader := metric.NewManualReader()
	provider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer provider.Shutdown(context.Background())
	metrics := NewRuntimeMetrics(provider.Meter("metrics-test"))
	ctx := context.Background()

	metrics.LLMBudgetRejection(ctx, "BUDGET_EXCEEDED")
	budgetStart := seriesStartTime(
		t,
		reader,
		ctx,
		"llm_budget_rejections_series_start_time_seconds",
	)
	time.Sleep(time.Millisecond)
	metrics.LLMBudgetRejection(ctx, "BUDGET_EXCEEDED")
	budgetStartAgain := seriesStartTime(
		t,
		reader,
		ctx,
		"llm_budget_rejections_series_start_time_seconds",
	)
	if budgetStart <= 0 || budgetStartAgain != budgetStart {
		t.Fatalf(
			"budget series start changed: %v -> %v",
			budgetStart,
			budgetStartAgain,
		)
	}

	metrics.AgentRecovery(
		ctx,
		"policy_answer_agent",
		"WORKER_TAKEOVER",
	)
	recoveryStart := seriesStartTime(
		t,
		reader,
		ctx,
		"agent_recovery_series_start_time_seconds",
	)
	time.Sleep(time.Millisecond)
	metrics.AgentRecovery(
		ctx,
		"policy_answer_agent",
		"WORKER_TAKEOVER",
	)
	recoveryStartAgain := seriesStartTime(
		t,
		reader,
		ctx,
		"agent_recovery_series_start_time_seconds",
	)
	if recoveryStart <= 0 || recoveryStartAgain != recoveryStart {
		t.Fatalf(
			"recovery series start changed: %v -> %v",
			recoveryStart,
			recoveryStartAgain,
		)
	}
}

func seriesStartTime(
	t *testing.T,
	reader *metric.ManualReader,
	ctx context.Context,
	name string,
) float64 {
	t.Helper()
	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(ctx, &resourceMetrics); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			if recorded.Name != name {
				continue
			}
			typed, ok := recorded.Data.(metricdata.Gauge[float64])
			if !ok || len(typed.DataPoints) == 0 {
				t.Fatalf("metric %s has no float gauge samples", name)
			}
			return typed.DataPoints[0].Value
		}
	}
	t.Fatalf("missing series start metric %s", name)
	return 0
}

func metricAttributeSets(
	data metricdata.Aggregation,
) []map[string]string {
	var result []map[string]string
	add := func(attrs attribute.Set) {
		values := map[string]string{}
		for _, item := range attrs.ToSlice() {
			values[string(item.Key)] = item.Value.Emit()
		}
		result = append(result, values)
	}
	switch typed := data.(type) {
	case metricdata.Sum[int64]:
		for _, point := range typed.DataPoints {
			add(point.Attributes)
		}
	case metricdata.Gauge[int64]:
		for _, point := range typed.DataPoints {
			add(point.Attributes)
		}
	case metricdata.Histogram[float64]:
		for _, point := range typed.DataPoints {
			add(point.Attributes)
		}
	}
	return result
}
