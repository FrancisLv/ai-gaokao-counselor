// Package obs provides vendor-neutral OpenTelemetry initialization and helpers.
//
// Business services only depend on OpenTelemetry. Trace/metric backends such as
// Jaeger, Prometheus, or an optional Langfuse exporter remain deployment
// configuration outside application code.
package obs

import (
	"context"
	"errors"
	"math"
	"os"
	"strconv"
	"strings"
	"time"

	kerrors "github.com/go-kratos/kratos/v2/errors"
	"github.com/go-kratos/kratos/v2/middleware"
	"github.com/go-kratos/kratos/v2/transport"
	khttp "github.com/go-kratos/kratos/v2/transport/http"
	"go.opentelemetry.io/contrib/instrumentation/google.golang.org/grpc/otelgrpc"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/exporters/otlp/otlpmetric/otlpmetricgrpc"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc"
	grpccodes "google.golang.org/grpc/codes"
	grpcstatus "google.golang.org/grpc/status"
)

const exportTimeout = 5 * time.Second

var textMapPropagator = propagation.NewCompositeTextMapPropagator(
	propagation.TraceContext{},
	propagation.Baggage{},
)

// Propagator returns the process-wide W3C trace/baggage propagator.
func Propagator() propagation.TextMapPropagator {
	return textMapPropagator
}

// HTTPTraceMiddleware creates Kratos HTTP server spans for the gateway.
func HTTPTraceMiddleware(serviceName string) middleware.Middleware {
	name := strings.TrimSpace(serviceName)
	if name == "" {
		name = "kratos"
	}
	return func(handler middleware.Handler) middleware.Handler {
		return func(ctx context.Context, req interface{}) (
			reply interface{},
			err error,
		) {
			tr, ok := transport.FromServerContext(ctx)
			if !ok {
				return handler(ctx, req)
			}
			attributes := make([]attribute.KeyValue, 0, 3)
			if httpTransport, ok := tr.(khttp.Transporter); ok {
				attributes = append(
					attributes,
					attribute.String(
						"http.method",
						httpTransport.Request().Method,
					),
					attribute.String(
						"http.route",
						httpTransport.PathTemplate(),
					),
				)
			}
			parent := Propagator().Extract(
				ctx,
				tr.RequestHeader(),
			)
			ctx, span := otel.Tracer(name).Start(
				parent,
				"http.server.request",
				trace.WithSpanKind(trace.SpanKindServer),
				trace.WithAttributes(attributes...),
			)
			defer func() {
				if recovered := recover(); recovered != nil {
					span.SetAttributes(
						attribute.String(
							"stable_error_code",
							"INTERNAL",
						),
						attribute.Int(
							"http.response.status_code",
							500,
						),
					)
					span.SetStatus(codes.Error, "INTERNAL")
					span.End()
					panic(recovered)
				}
				if err != nil {
					stableCode, httpCode := safeHTTPError(err)
					span.SetAttributes(
						attribute.String(
							"stable_error_code",
							stableCode,
						),
						attribute.Int(
							"http.response.status_code",
							httpCode,
						),
					)
					span.SetStatus(codes.Error, stableCode)
				} else {
					span.SetAttributes(
						attribute.Int(
							"http.response.status_code",
							200,
						),
					)
					span.SetStatus(codes.Ok, "")
				}
				span.End()
			}()
			return handler(ctx, req)
		}
	}
}

func safeHTTPError(err error) (string, int) {
	if grpcError, ok := grpcstatus.FromError(err); ok &&
		grpcError.Code() != grpccodes.OK {
		if reason := stableSpanToken(grpcError.Message()); reason != "" {
			return reason, grpcCodeToHTTPStatus(grpcError.Code())
		}
		return strings.ToUpper(grpcError.Code().String()),
			grpcCodeToHTTPStatus(grpcError.Code())
	}
	kratosError := kerrors.FromError(err)
	if kratosError != nil && kratosError.Code > 0 {
		if reason := stableSpanToken(kratosError.Reason); reason != "" &&
			reason != "UNKNOWN" {
			return reason, int(kratosError.Code)
		}
		return "INTERNAL", int(kratosError.Code)
	}
	return "INTERNAL", 500
}

func stableSpanToken(value string) string {
	normalized := strings.TrimSpace(value)
	if len(normalized) == 0 || len(normalized) > 64 {
		return ""
	}
	for index, character := range normalized {
		if character < 'A' || character > 'Z' {
			if index == 0 ||
				((character < '0' || character > '9') &&
					character != '_') {
				return ""
			}
		}
	}
	return normalized
}

func grpcCodeToHTTPStatus(code grpccodes.Code) int {
	switch code {
	case grpccodes.InvalidArgument, grpccodes.FailedPrecondition,
		grpccodes.OutOfRange:
		return 400
	case grpccodes.Unauthenticated:
		return 401
	case grpccodes.PermissionDenied:
		return 403
	case grpccodes.NotFound:
		return 404
	case grpccodes.AlreadyExists, grpccodes.Aborted:
		return 409
	case grpccodes.ResourceExhausted:
		return 429
	case grpccodes.Canceled:
		return 499
	case grpccodes.Unimplemented:
		return 501
	case grpccodes.Unavailable:
		return 503
	case grpccodes.DeadlineExceeded:
		return 504
	default:
		return 500
	}
}

// GRPCServerOption returns the standard gRPC server tracing/metrics handler.
func GRPCServerOption() grpc.ServerOption {
	return grpc.StatsHandler(otelgrpc.NewServerHandler(
		otelgrpc.WithPropagators(Propagator()),
	))
}

// GRPCClientOption returns the standard gRPC client tracing/metrics handler.
func GRPCClientOption() grpc.DialOption {
	return grpc.WithStatsHandler(otelgrpc.NewClientHandler(
		otelgrpc.WithPropagators(Propagator()),
	))
}

// Init configures OpenTelemetry for one service.
//
// An empty endpoint or OTEL_SDK_DISABLED=true leaves exporters disabled while
// still installing the W3C propagator. This keeps local tests and services
// without an observability stack fully functional.
func Init(
	ctx context.Context,
	serviceName string,
	otlpEndpoint string,
) (func(context.Context) error, error) {
	otel.SetTextMapPropagator(Propagator())
	runtimeMetrics.Store(nil)
	if strings.EqualFold(
		strings.TrimSpace(os.Getenv("OTEL_SDK_DISABLED")),
		"true",
	) {
		return noopShutdown, nil
	}

	endpoint := strings.TrimSpace(otlpEndpoint)
	if endpoint == "" {
		endpoint = strings.TrimSpace(
			os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
		)
	}
	if endpoint == "" {
		return noopShutdown, nil
	}
	if configuredName := strings.TrimSpace(
		os.Getenv("OTEL_SERVICE_NAME"),
	); configuredName != "" {
		serviceName = configuredName
	}
	if strings.TrimSpace(serviceName) == "" {
		serviceName = "unknown_service"
	}
	resolvedServiceName := strings.TrimSpace(serviceName)
	serviceInstanceID := resolvedServiceName + "-" +
		strconv.Itoa(os.Getpid()) + "-" +
		strconv.FormatInt(time.Now().UnixNano(), 10)

	res, err := resource.New(
		ctx,
		resource.WithFromEnv(),
		resource.WithTelemetrySDK(),
		resource.WithAttributes(
			attribute.String(
				"service.name",
				resolvedServiceName,
			),
			attribute.String(
				"service.instance.id",
				serviceInstanceID,
			),
		),
	)
	if err != nil {
		return nil, err
	}

	traceExporter, err := otlptracegrpc.New(
		ctx,
		otlptracegrpc.WithEndpointURL(endpoint),
		otlptracegrpc.WithTimeout(exportTimeout),
	)
	if err != nil {
		return nil, err
	}
	metricExporter, err := otlpmetricgrpc.New(
		ctx,
		otlpmetricgrpc.WithEndpointURL(endpoint),
		otlpmetricgrpc.WithTimeout(exportTimeout),
	)
	if err != nil {
		_ = traceExporter.Shutdown(ctx)
		return nil, err
	}

	tracerProvider := sdktrace.NewTracerProvider(
		sdktrace.WithResource(res),
		sdktrace.WithSampler(samplerFromEnv()),
		sdktrace.WithBatcher(
			traceExporter,
			sdktrace.WithBatchTimeout(time.Second),
			sdktrace.WithExportTimeout(exportTimeout),
			sdktrace.WithMaxQueueSize(2048),
			sdktrace.WithMaxExportBatchSize(512),
		),
	)
	meterProvider := metric.NewMeterProvider(
		metric.WithResource(res),
		metric.WithReader(
			metric.NewPeriodicReader(
				metricExporter,
				metric.WithInterval(15*time.Second),
				metric.WithTimeout(exportTimeout),
			),
		),
	)

	otel.SetTracerProvider(tracerProvider)
	otel.SetMeterProvider(meterProvider)
	installMetrics(
		meterProvider.Meter("ai-gaokao-counselor"),
	)
	return func(shutdownCtx context.Context) error {
		traceErr := tracerProvider.Shutdown(shutdownCtx)
		metricErr := meterProvider.Shutdown(shutdownCtx)
		return errors.Join(traceErr, metricErr)
	}, nil
}

// Shutdown flushes providers with a bounded context.
func Shutdown(shutdown func(context.Context) error) {
	if shutdown == nil {
		return
	}
	ctx, cancel := context.WithTimeout(
		context.Background(),
		exportTimeout,
	)
	defer cancel()
	_ = shutdown(ctx)
}

func samplerFromEnv() sdktrace.Sampler {
	name := strings.ToLower(strings.TrimSpace(
		os.Getenv("OTEL_TRACES_SAMPLER"),
	))
	ratio := 1.0
	if raw := strings.TrimSpace(
		os.Getenv("OTEL_TRACES_SAMPLER_ARG"),
	); raw != "" {
		if parsed, err := strconv.ParseFloat(raw, 64); err == nil {
			if !math.IsNaN(parsed) && !math.IsInf(parsed, 0) {
				if parsed < 0 {
					parsed = 0
				}
				if parsed > 1 {
					parsed = 1
				}
				ratio = parsed
			}
		}
	}
	switch name {
	case "always_on":
		return sdktrace.AlwaysSample()
	case "always_off":
		return sdktrace.NeverSample()
	case "traceidratio":
		return sdktrace.TraceIDRatioBased(ratio)
	case "parentbased_traceidratio":
		return sdktrace.ParentBased(
			sdktrace.TraceIDRatioBased(ratio),
		)
	case "parentbased_always_off":
		return sdktrace.ParentBased(sdktrace.NeverSample())
	case "parentbased_always_on", "":
		return sdktrace.ParentBased(sdktrace.AlwaysSample())
	default:
		return sdktrace.ParentBased(sdktrace.AlwaysSample())
	}
}

func noopShutdown(context.Context) error {
	return nil
}
