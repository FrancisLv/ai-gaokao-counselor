"""OpenTelemetry 初始化、W3C 传播与 gRPC 边界测试。"""
from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import grpc
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind, TraceFlags

from app.observability import (
    _sampler_from_env,
    capture_run_trace_context,
    client_interceptors,
    init_observability,
    run_attempt_links,
    run_trace_parent_context,
    server_interceptors,
)


class ObservabilityTests(unittest.IsolatedAsyncioTestCase):
    def test_capture_run_trace_context_uses_active_span(self):
        provider = TracerProvider()
        tracer = provider.get_tracer("test")
        with tracer.start_as_current_span("submit") as span:
            captured = capture_run_trace_context()
        context = span.get_span_context()
        self.assertEqual(
            captured.trace_id,
            f"{context.trace_id:032x}",
        )
        self.assertEqual(
            captured.span_id,
            f"{context.span_id:016x}",
        )
        self.assertEqual(
            captured.sampled,
            context.trace_flags.sampled,
        )
        provider.shutdown()

    def test_capture_run_trace_context_falls_back_without_provider(self):
        captured = capture_run_trace_context()
        self.assertEqual(len(captured.trace_id), 32)
        self.assertEqual(len(captured.span_id), 16)
        self.assertFalse(captured.sampled)

    def test_run_trace_context_and_attempt_link(self):
        row = {
            "otel_trace_id": "1" * 32,
            "otel_root_span_id": "2" * 16,
            "otel_last_attempt_span_id": "3" * 16,
            "otel_trace_sampled": True,
        }
        parent = run_trace_parent_context(row)
        self.assertIsNotNone(parent)
        from opentelemetry.trace import SpanContext
        from opentelemetry import trace

        parent_context = trace.get_current_span(
            parent
        ).get_span_context()
        self.assertEqual(type(parent_context.trace_flags), TraceFlags)
        self.assertTrue(parent_context.trace_flags.sampled)
        self.assertEqual(
            parent_context.trace_id,
            int("1" * 32, 16),
        )
        self.assertEqual(
            parent_context.span_id,
            int("2" * 16, 16),
        )
        links = run_attempt_links(row)
        self.assertEqual(len(links), 1)
        self.assertEqual(
            links[0].context.trace_id,
            int("1" * 32, 16),
        )
        self.assertTrue(links[0].context.trace_flags.sampled)

        invalid = dict(row)
        invalid["otel_trace_id"] = "0" * 32
        self.assertIsNone(run_trace_parent_context(invalid))
        self.assertEqual(
            links[0].context.span_id,
            int("3" * 16, 16),
        )

    def test_disabled_init_returns_no_providers(self):
        with patch.dict(
            os.environ,
            {"OTEL_SDK_DISABLED": "true"},
            clear=False,
        ):
            runtime = init_observability(
                "svc-test",
                endpoint="http://127.0.0.1:4317",
            )
        self.assertIsNone(runtime.tracer_provider)
        self.assertIsNone(runtime.meter_provider)
        asyncio.run(runtime.shutdown())

    def test_sampler_from_standard_environment(self):
        with patch.dict(
            os.environ,
            {"OTEL_TRACES_SAMPLER": "always_off"},
            clear=False,
        ):
            sampler = _sampler_from_env()
        result = sampler.should_sample(
            None,
            trace_id=(1 << 128) - 1,
            name="test",
        )
        self.assertFalse(result.decision.is_sampled())

        with patch.dict(
            os.environ,
            {
                "OTEL_TRACES_SAMPLER": (
                    "parentbased_traceidratio"
                ),
                "OTEL_TRACES_SAMPLER_ARG": "0.25",
            },
            clear=False,
        ):
            sampler = _sampler_from_env()
        result = sampler.should_sample(
            None,
            trace_id=(1 << 128) - 1,
            name="test",
        )
        self.assertFalse(result.decision.is_sampled())

        with patch.dict(
            os.environ,
            {
                "OTEL_TRACES_SAMPLER": "traceidratio",
                "OTEL_TRACES_SAMPLER_ARG": "nan",
            },
            clear=False,
        ):
            sampler = _sampler_from_env()
        result = sampler.should_sample(
            None,
            trace_id=(1 << 128) - 1,
            name="test",
        )
        self.assertTrue(result.decision.is_sampled())

    async def test_grpc_interceptors_propagate_w3c_context(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer("test")

        async def echo(request, context):
            return request

        handler = grpc.unary_unary_rpc_method_handler(
            echo,
            request_deserializer=lambda value: value,
            response_serializer=lambda value: value,
        )
        generic = grpc.method_handlers_generic_handler(
            "test.Echo",
            {"Call": handler},
        )
        server = grpc.aio.server(
            interceptors=server_interceptors(
                tracer=tracer
            )
        )
        server.add_generic_rpc_handlers((generic,))
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(
            f"127.0.0.1:{port}",
            interceptors=client_interceptors(
                tracer=tracer
            ),
        )
        call = channel.unary_unary(
            "/test.Echo/Call",
            request_serializer=lambda value: value,
            response_deserializer=lambda value: value,
        )
        try:
            with tracer.start_as_current_span(
                "parent"
            ) as parent:
                response = await call(b"hello")
                parent_context = parent.get_span_context()
            self.assertEqual(response, b"hello")
        finally:
            await channel.close()
            await server.stop(grace=0.1)
            provider.shutdown()

        spans = exporter.get_finished_spans()
        client_span = next(
            span
            for span in spans
            if span.kind == SpanKind.CLIENT
        )
        server_span = next(
            span
            for span in spans
            if span.kind == SpanKind.SERVER
        )
        self.assertEqual(
            client_span.context.trace_id,
            parent_context.trace_id,
        )
        self.assertEqual(
            server_span.context.trace_id,
            parent_context.trace_id,
        )
        self.assertEqual(
            server_span.parent.span_id,
            client_span.context.span_id,
        )

    async def test_server_interceptor_ignores_missing_or_invalid_context(
        self,
    ):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)

        async def echo(request, _context):
            return request

        handler = grpc.unary_unary_rpc_method_handler(
            echo,
            request_deserializer=lambda value: value,
            response_serializer=lambda value: value,
        )

        async def continuation(_details):
            return handler

        interceptor = server_interceptors(tracer=tracer)[0]
        for metadata in (
            (),
            (("traceparent", "not-a-traceparent"),),
        ):
            details = SimpleNamespace(
                method="/test.Echo/Call",
                invocation_metadata=metadata,
            )
            wrapped = await interceptor.intercept_service(
                continuation,
                details,
            )
            response = await wrapped.unary_unary(b"hello", None)
            self.assertEqual(response, b"hello")

        spans = exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)
        for span in spans:
            self.assertTrue(span.context.is_valid)
            self.assertIsNone(span.parent)
