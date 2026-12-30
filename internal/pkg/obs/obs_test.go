package obs

import (
	"context"
	"net"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/go-kratos/kratos/v2/transport"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/propagation"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc"
	grpccodes "google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	grpcstatus "google.golang.org/grpc/status"
)

type testHeaderCarrier http.Header

func (h testHeaderCarrier) Get(key string) string {
	return http.Header(h).Get(key)
}

func (h testHeaderCarrier) Set(key, value string) {
	http.Header(h).Set(key, value)
}

func (h testHeaderCarrier) Add(key, value string) {
	http.Header(h).Add(key, value)
}

func (h testHeaderCarrier) Keys() []string {
	keys := make([]string, 0, len(http.Header(h)))
	for key := range http.Header(h) {
		keys = append(keys, key)
	}
	return keys
}

func (h testHeaderCarrier) Values(key string) []string {
	return http.Header(h).Values(key)
}

type testHTTPTransport struct {
	header testHeaderCarrier
}

func (t *testHTTPTransport) Kind() transport.Kind {
	return transport.KindHTTP
}

func (t *testHTTPTransport) Endpoint() string {
	return "http://gateway.test"
}

func (t *testHTTPTransport) Operation() string {
	return "/gateway.v1.Gateway/SubmitRun"
}

func (t *testHTTPTransport) RequestHeader() transport.Header {
	return t.header
}

func (t *testHTTPTransport) ReplyHeader() transport.Header {
	return t.header
}

func TestHTTPTraceMiddlewareExtractsW3C(t *testing.T) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previousProvider := otel.GetTracerProvider()
	previousPropagator := otel.GetTextMapPropagator()
	otel.SetTracerProvider(provider)
	otel.SetTextMapPropagator(Propagator())
	defer otel.SetTracerProvider(previousProvider)
	defer otel.SetTextMapPropagator(previousPropagator)

	parentContext, parent := provider.Tracer("test").Start(
		context.Background(),
		"parent",
	)
	defer parent.End()

	header := testHeaderCarrier{}
	Propagator().Inject(
		trace.ContextWithSpan(parentContext, parent),
		header,
	)
	requestContext := transport.NewServerContext(
		context.Background(),
		&testHTTPTransport{header: header},
	)
	var serverTraceID trace.TraceID
	handler := HTTPTraceMiddleware("svc-gateway")(
		func(ctx context.Context, _ interface{}) (interface{}, error) {
			serverTraceID = trace.SpanContextFromContext(ctx).TraceID()
			return "ok", nil
		},
	)
	if _, err := handler(requestContext, "request"); err != nil {
		t.Fatalf("middleware returned error: %v", err)
	}
	if serverTraceID != parent.SpanContext().TraceID() {
		t.Fatalf(
			"server trace id = %s, want %s",
			serverTraceID,
			parent.SpanContext().TraceID(),
		)
	}
}

func TestHTTPTraceMiddlewareIgnoresMissingOrInvalidContext(t *testing.T) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previousProvider := otel.GetTracerProvider()
	previousPropagator := otel.GetTextMapPropagator()
	otel.SetTracerProvider(provider)
	otel.SetTextMapPropagator(Propagator())
	defer otel.SetTracerProvider(previousProvider)
	defer otel.SetTextMapPropagator(previousPropagator)

	handler := HTTPTraceMiddleware("svc-gateway")(
		func(ctx context.Context, _ interface{}) (interface{}, error) {
			if !trace.SpanFromContext(ctx).SpanContext().IsValid() {
				t.Fatal("middleware did not create a valid fallback span")
			}
			return "ok", nil
		},
	)
	for _, traceparent := range []string{"", "not-a-traceparent"} {
		header := testHeaderCarrier{}
		if traceparent != "" {
			header["Traceparent"] = []string{traceparent}
		}
		requestContext := transport.NewServerContext(
			context.Background(),
			&testHTTPTransport{header: header},
		)
		if _, err := handler(requestContext, "request"); err != nil {
			t.Fatalf(
				"middleware with traceparent %q failed: %v",
				traceparent,
				err,
			)
		}
	}
	if got := len(exporter.GetSpans()); got != 2 {
		t.Fatalf("exported spans = %d, want 2", got)
	}
}

func TestGRPCTracePropagation(t *testing.T) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previousProvider := otel.GetTracerProvider()
	previousPropagator := otel.GetTextMapPropagator()
	otel.SetTracerProvider(provider)
	otel.SetTextMapPropagator(Propagator())
	defer otel.SetTracerProvider(previousProvider)
	defer otel.SetTextMapPropagator(previousPropagator)

	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer listener.Close()
	server := grpc.NewServer(GRPCServerOption())
	healthpb.RegisterHealthServer(server, health.NewServer())
	go func() {
		_ = server.Serve(listener)
	}()
	defer server.Stop()

	conn, err := grpc.NewClient(
		listener.Addr().String(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		GRPCClientOption(),
	)
	if err != nil {
		t.Fatalf("grpc client: %v", err)
	}
	defer conn.Close()

	ctx, parent := provider.Tracer("test").Start(
		context.Background(),
		"parent",
	)
	defer parent.End()
	callContext, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	if _, err := healthpb.NewHealthClient(conn).Check(
		callContext,
		&healthpb.HealthCheckRequest{},
	); err != nil {
		t.Fatalf("health check: %v", err)
	}

	var clientSpanID trace.SpanID
	var serverSpanID trace.SpanID
	var serverParent trace.SpanID
	for _, span := range exporter.GetSpans() {
		if !strings.Contains(span.Name, "Health") {
			continue
		}
		switch span.SpanKind {
		case trace.SpanKindClient:
			clientSpanID = span.SpanContext.SpanID()
		case trace.SpanKindServer:
			serverSpanID = span.SpanContext.SpanID()
			serverParent = span.Parent.SpanID()
		}
		if span.SpanContext.TraceID() != parent.SpanContext().TraceID() {
			t.Fatalf(
				"grpc span trace id = %s, want %s",
				span.SpanContext.TraceID(),
				parent.SpanContext().TraceID(),
			)
		}
	}
	if !clientSpanID.IsValid() || !serverSpanID.IsValid() {
		t.Fatalf("missing gRPC client/server spans")
	}
	if serverParent != clientSpanID {
		t.Fatalf(
			"server parent span = %s, want client %s",
			serverParent,
			clientSpanID,
		)
	}
}

func TestGatewayHTTPMiddlewarePropagatesToDownstreamGRPC(
	t *testing.T,
) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previousProvider := otel.GetTracerProvider()
	previousPropagator := otel.GetTextMapPropagator()
	otel.SetTracerProvider(provider)
	otel.SetTextMapPropagator(Propagator())
	defer otel.SetTracerProvider(previousProvider)
	defer otel.SetTextMapPropagator(previousPropagator)

	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer listener.Close()
	server := grpc.NewServer(GRPCServerOption())
	healthpb.RegisterHealthServer(server, health.NewServer())
	go func() {
		_ = server.Serve(listener)
	}()
	defer server.Stop()

	conn, err := grpc.NewClient(
		listener.Addr().String(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		GRPCClientOption(),
	)
	if err != nil {
		t.Fatalf("grpc client: %v", err)
	}
	defer conn.Close()

	parentContext, parent := provider.Tracer("test").Start(
		context.Background(),
		"upstream",
	)
	header := testHeaderCarrier{}
	Propagator().Inject(
		trace.ContextWithSpan(parentContext, parent),
		header,
	)
	requestContext := transport.NewServerContext(
		context.Background(),
		&testHTTPTransport{header: header},
	)
	const sensitiveRequest = "SECRET_USER_PROMPT sk-live-gateway"
	handler := HTTPTraceMiddleware("svc-gateway")(
		func(ctx context.Context, _ interface{}) (interface{}, error) {
			active := trace.SpanContextFromContext(ctx)
			if !active.IsValid() ||
				active.TraceID() != parent.SpanContext().TraceID() {
				t.Fatalf(
					"HTTP middleware lost incoming trace context",
				)
			}
			callContext, cancel := context.WithTimeout(
				ctx,
				2*time.Second,
			)
			defer cancel()
			_, callErr := healthpb.NewHealthClient(conn).Check(
				callContext,
				&healthpb.HealthCheckRequest{},
			)
			return nil, callErr
		},
	)
	if _, err := handler(requestContext, sensitiveRequest); err != nil {
		t.Fatalf("middleware handler: %v", err)
	}
	parent.End()

	spans := exporter.GetSpans()
	httpServerSpan := false
	grpcClientSpan := false
	grpcServerSpan := false
	for _, span := range spans {
		if span.SpanContext.TraceID() !=
			parent.SpanContext().TraceID() {
			t.Fatalf(
				"span %s trace id = %s, want %s",
				span.Name,
				span.SpanContext.TraceID(),
				parent.SpanContext().TraceID(),
			)
		}
		if strings.Contains(span.Name, "Health") {
			switch span.SpanKind {
			case trace.SpanKindClient:
				grpcClientSpan = true
			case trace.SpanKindServer:
				grpcServerSpan = true
			}
		} else if span.Name == "http.server.request" &&
			span.SpanKind == trace.SpanKindServer {
			httpServerSpan = true
		}
		if strings.Contains(span.Name, sensitiveRequest) {
			t.Fatalf("span name leaked request text")
		}
		for _, attr := range span.Attributes {
			if strings.Contains(
				attr.Value.Emit(),
				sensitiveRequest,
			) || strings.Contains(
				attr.Value.Emit(),
				"sk-live-gateway",
			) {
				t.Fatalf(
					"span %s leaked sensitive request text",
					span.Name,
				)
			}
		}
		if len(span.Events) != 0 {
			t.Fatalf(
				"span %s unexpectedly recorded request events",
				span.Name,
			)
		}
	}
	if !httpServerSpan || !grpcClientSpan || !grpcServerSpan {
		t.Fatalf(
			"missing trace boundary span: http=%t client=%t server=%t",
			httpServerSpan,
			grpcClientSpan,
			grpcServerSpan,
		)
	}
}

func TestHTTPTraceMiddlewareDoesNotRecordSensitiveErrorText(
	t *testing.T,
) {
	exporter := tracetest.NewInMemoryExporter()
	provider := sdktrace.NewTracerProvider(
		sdktrace.WithSyncer(exporter),
	)
	previousProvider := otel.GetTracerProvider()
	otel.SetTracerProvider(provider)
	defer otel.SetTracerProvider(previousProvider)

	const sensitiveError = "sk-live-secret-gateway"
	handler := HTTPTraceMiddleware("svc-gateway")(
		func(context.Context, interface{}) (interface{}, error) {
			return nil, grpcstatus.Error(
				grpccodes.Internal,
				sensitiveError,
			)
		},
	)
	requestContext := transport.NewServerContext(
		context.Background(),
		&testHTTPTransport{header: testHeaderCarrier{}},
	)
	if _, err := handler(requestContext, sensitiveError); err == nil {
		t.Fatal("middleware unexpectedly swallowed the handler error")
	}

	spans := exporter.GetSpans()
	if len(spans) != 1 {
		t.Fatalf("spans = %d, want 1", len(spans))
	}
	recorded := spans[0]
	if recorded.Name != "http.server.request" {
		t.Fatalf("span name = %q", recorded.Name)
	}
	if recorded.SpanKind != trace.SpanKindServer {
		t.Fatalf("span kind = %v", recorded.SpanKind)
	}
	if len(recorded.Events) != 0 {
		t.Fatal("HTTP span unexpectedly recorded exception events")
	}
	if recorded.Status.Code != codes.Error ||
		recorded.Status.Description != "INTERNAL" {
		t.Fatalf("status = %+v", recorded.Status)
	}
	attributes := map[string]string{}
	for _, attr := range recorded.Attributes {
		attributes[string(attr.Key)] = attr.Value.Emit()
	}
	if attributes["stable_error_code"] != "INTERNAL" ||
		attributes["http.response.status_code"] != "500" {
		t.Fatalf("HTTP error attributes = %#v", attributes)
	}
	if strings.Contains(
		strings.ToLower(recorded.Status.Description),
		"sk-live",
	) || strings.Contains(
		strings.ToLower(attributes["stable_error_code"]),
		"sk-live",
	) {
		t.Fatal("HTTP span leaked sensitive error text")
	}
}

func TestDisabledInitInstallsPropagatorOnly(t *testing.T) {
	t.Setenv("OTEL_SDK_DISABLED", "true")
	shutdown, err := Init(
		context.Background(),
		"svc-test",
		"http://127.0.0.1:4317",
	)
	if err != nil {
		t.Fatalf("Init: %v", err)
	}
	Shutdown(shutdown)

	carrier := propagation.MapCarrier{}
	Propagator().Inject(context.Background(), carrier)
	_ = carrier
}
