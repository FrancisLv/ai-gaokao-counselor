package service

import (
	"context"
	"strings"

	kerrors "github.com/go-kratos/kratos/v2/errors"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/trace"
)

const algoTracerName = "svc-algo"

func startAlgoRPCSpan(
	ctx context.Context,
	method string,
) (context.Context, trace.Span) {
	return otel.Tracer(algoTracerName).Start(
		ctx,
		"algo.rpc",
		trace.WithSpanKind(trace.SpanKindServer),
		trace.WithAttributes(
			attribute.String("rpc.system", "grpc"),
			attribute.String(
				"rpc.service",
				"algo.v1.Algo",
			),
			attribute.String("rpc.method", method),
		),
	)
}

func finishAlgoRPCSpan(span trace.Span, err error) {
	if span == nil {
		return
	}
	if err == nil {
		span.SetStatus(codes.Ok, "")
		span.End()
		return
	}
	reason := strings.TrimSpace(
		kerrors.FromError(err).GetReason(),
	)
	if reason == "" || reason == "UNKNOWN" {
		reason = "INTERNAL"
	}
	span.SetAttributes(
		attribute.String("stable_error_code", reason),
	)
	span.SetStatus(codes.Error, reason)
	span.End()
}
