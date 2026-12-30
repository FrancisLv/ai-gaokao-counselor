package service

import (
	"context"
	"testing"

	kerrors "github.com/go-kratos/kratos/v2/errors"
	"go.opentelemetry.io/otel"
	otelcodes "go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	oteltrace "go.opentelemetry.io/otel/trace"
)

func TestAlgoRPCSPanUsesStableErrorCode(t *testing.T) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previous := otel.GetTracerProvider()
	otel.SetTracerProvider(provider)
	defer otel.SetTracerProvider(previous)
	defer provider.Shutdown(context.Background())

	_, span := startAlgoRPCSpan(
		context.Background(),
		"EvaluateEligibility",
	)
	finishAlgoRPCSpan(
		span,
		kerrors.BadRequest(
			"INVALID_QUERY",
			"raw user input must not reach span status",
		),
	)

	spans := exporter.GetSpans()
	if len(spans) != 1 {
		t.Fatalf("spans = %d, want 1", len(spans))
	}
	recorded := spans[0]
	if recorded.Name != "algo.rpc" {
		t.Fatalf("span name = %q", recorded.Name)
	}
	if recorded.SpanKind != oteltrace.SpanKindServer {
		t.Fatalf("span kind = %v", recorded.SpanKind)
	}
	if recorded.Status.Code != otelcodes.Error ||
		recorded.Status.Description != "INVALID_QUERY" {
		t.Fatalf("status = %+v", recorded.Status)
	}
	if len(recorded.Events) != 0 {
		t.Fatal("Algo span unexpectedly recorded sensitive events")
	}
}
