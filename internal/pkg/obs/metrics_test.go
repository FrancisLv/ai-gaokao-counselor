package obs

import (
	"context"
	"testing"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/metric/metricdata"
)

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

	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(ctx, &resourceMetrics); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	seen := map[string]bool{}
	forbiddenKeys := map[string]bool{
		"run_id":       true,
		"session_id":   true,
		"principal_id": true,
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
		MetricAgentDegraded,
		MetricLLMProviderAttempts,
		MetricLLMProviderCostMicroUSD,
		MetricLLMProviderTokens,
		MetricLLMBudgetRejections,
		MetricLLMReconciliationPending,
		MetricEligibilityGateResults,
	} {
		if !seen[name] {
			t.Errorf("missing metric %q", name)
		}
	}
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
