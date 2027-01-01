package llmgw

import (
	"context"
	"strings"
	"testing"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"go.opentelemetry.io/otel"
	otelcodes "go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/metric/metricdata"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	oteltrace "go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc/codes"
)

type observabilityProvider struct {
	response ProviderResponse
	err      error
	called   bool
}

func (p *observabilityProvider) Chat(
	ctx context.Context,
	_ ProviderRequest,
) (ProviderResponse, error) {
	p.called = oteltrace.SpanContextFromContext(ctx).IsValid()
	return p.response, p.err
}

func TestLLMCoreSpansAndMetricsDoNotExposeContent(
	t *testing.T,
) {
	spanExporter := tracetest.NewInMemoryExporter()
	tracerProvider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(spanExporter),
	)
	previousProvider := otel.GetTracerProvider()
	otel.SetTracerProvider(tracerProvider)
	defer otel.SetTracerProvider(previousProvider)
	defer tracerProvider.Shutdown(context.Background())

	reader := metric.NewManualReader()
	meterProvider := metric.NewMeterProvider(
		metric.WithReader(reader),
	)
	defer meterProvider.Shutdown(context.Background())
	runtimeMetrics := obs.NewRuntimeMetrics(
		meterProvider.Meter("llmgw-observability-test"),
	)
	provider := &observabilityProvider{
		response: ProviderResponse{
			Content:           "MODEL_OUTPUT_SECRET",
			InputTokens:       12,
			OutputTokens:      8,
			ProviderRequestID: "provider-request-1",
			FinishReason:      "STOP",
			UsageStatus:       ProviderUsageTrusted,
		},
	}
	service := NewService(
		nil,
		provider,
		WithMetrics(runtimeMetrics),
	)
	prepared := &preparedCall{
		role: "report_explain",
		selected: modelPrice{
			modelID:  "deepseek-v4-pro",
			provider: "deepseek",
		},
		providerRequest: ProviderRequest{
			AttemptNo: 1,
			ModelRole: "report_explain",
			Model:     "deepseek-v4-pro",
			Provider:  "deepseek",
			Messages: []ProviderMessage{{
				Role:    "user",
				Content: "SECRET_PROMPT sk-api-secret",
			}},
		},
	}

	ctx := context.Background()
	ctx, logicalSpan := service.startLogicalCallSpan(
		ctx,
		"report_explain",
	)
	response, err := service.callProviderAttempt(
		ctx,
		prepared,
		1,
		nil,
	)
	if err != nil {
		t.Fatalf("provider attempt: %v", err)
	}
	if !provider.called {
		t.Fatal("provider request lost active trace context")
	}
	chatResponse := buildResponse(
		prepared,
		providerResult{
			Content:      response.Content,
			InputTokens:  response.InputTokens,
			OutputTokens: response.OutputTokens,
			FinishReason: response.FinishReason,
		},
		1234,
		nil,
	)
	service.finishLogicalCallSpan(
		ctx,
		logicalSpan,
		"report_explain",
		chatResponse,
		nil,
	)
	service.recordProviderCost(
		ctx,
		prepared.role,
		prepared.selected.modelID,
		prepared.selected.provider,
		1234,
	)
	service.adjustReconciliationPending(
		ctx,
		ReasonProviderTimeout,
		1,
	)

	_, budgetSpan := service.startLogicalCallSpan(
		ctx,
		"policy_qa",
	)
	budgetErr := newStableError(
		codes.ResourceExhausted,
		429,
		ReasonBudgetExceeded,
		"budget rejected",
	)
	service.finishLogicalCallSpan(
		ctx,
		budgetSpan,
		"policy_qa",
		nil,
		budgetErr,
	)

	spans := spanExporter.GetSpans()
	names := map[string]bool{}
	byName := map[string]tracetest.SpanStub{}
	for _, span := range spans {
		names[span.Name] = true
		if _, exists := byName[span.Name]; !exists {
			byName[span.Name] = span
		}
		if len(span.Events) != 0 {
			t.Fatalf(
				"span %s unexpectedly recorded events",
				span.Name,
			)
		}
		for _, attr := range span.Attributes {
			value := attr.Value.Emit()
			if strings.Contains(value, "SECRET") ||
				strings.Contains(value, "sk-api") {
				t.Fatalf(
					"span %s leaked sensitive content",
					span.Name,
				)
			}
		}
	}
	for _, name := range []string{
		"llm.logical_call",
		"llm.provider_attempt",
		"llm.provider.request",
	} {
		if !names[name] {
			t.Errorf("missing span %q", name)
		}
	}
	logical := byName["llm.logical_call"]
	attempt := byName["llm.provider_attempt"]
	providerRequest := byName["llm.provider.request"]
	if attempt.Parent.SpanID() != logical.SpanContext.SpanID() {
		t.Fatalf(
			"provider attempt parent = %s, want logical %s",
			attempt.Parent.SpanID(),
			logical.SpanContext.SpanID(),
		)
	}
	if providerRequest.Parent.SpanID() !=
		attempt.SpanContext.SpanID() {
		t.Fatalf(
			"provider request parent = %s, want attempt %s",
			providerRequest.Parent.SpanID(),
			attempt.SpanContext.SpanID(),
		)
	}
	for _, span := range spans {
		if span.Name == "llm.logical_call" &&
			span.Status.Code == otelcodes.Error {
			found := false
			for _, attr := range span.Attributes {
				if attr.Key == "stable_error_code" &&
					attr.Value.AsString() == ReasonBudgetExceeded {
					found = true
				}
			}
			if !found {
				t.Fatal("budget span lacks stable error code")
			}
		}
	}

	var resourceMetrics metricdata.ResourceMetrics
	if err := reader.Collect(ctx, &resourceMetrics); err != nil {
		t.Fatalf("collect metrics: %v", err)
	}
	metricNames := map[string]bool{}
	for _, scope := range resourceMetrics.ScopeMetrics {
		for _, recorded := range scope.Metrics {
			metricNames[recorded.Name] = true
		}
	}
	for _, name := range []string{
		obs.MetricAgentModelCalls,
		obs.MetricLLMProviderAttempts,
		obs.MetricLLMProviderCostMicroCNY,
		obs.MetricLLMBudgetRejections,
		obs.MetricLLMReconciliationPending,
	} {
		if !metricNames[name] {
			t.Errorf("missing metric %q", name)
		}
	}
}
