"""OpenTelemetry 初始化、W3C 传播与 gRPC 边界测试。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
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
from opentelemetry.trace import (
    SpanKind,
    StatusCode,
    TraceFlags,
)

from app.observability import (
    _active_execution_seconds,
    _sampler_from_env,
    capture_run_trace_context,
    client_interceptors,
    emit_agent_tool_span,
    emit_policy_answer_span,
    init_observability,
    mark_current_run_attempt_error,
    observed_span,
    observe_run_publish,
    run_attempt_links,
    run_attempt_span,
    run_trace_parent_context,
    server_interceptors,
    trace_agent_node,
)
from app.run_lifecycle.trajectory import sanitize_tool_arguments


class ObservabilityTests(unittest.IsolatedAsyncioTestCase):
    def test_active_execution_seconds_includes_prior_and_current_segments(
        self,
    ):
        now = datetime.now(timezone.utc)
        elapsed = _active_execution_seconds({
            "active_execution_remaining_ms": 599_400,
            "active_execution_started_at": (
                now - timedelta(seconds=2)
            ),
        })
        self.assertGreaterEqual(elapsed, 2.5)
        self.assertLess(elapsed, 2.9)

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

    def test_policy_answer_span_records_only_closed_route_attributes(
        self,
    ):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer("policy-routing-test")
        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            emit_policy_answer_span(
                start_time_ns=1,
                attributes={
                    "routing_version": (
                        "policy-answer-routing-v1"
                    ),
                    "answer_mode": "DETERMINISTIC",
                    "policy_scope_kind": "MAJOR_GROUP",
                    "reason_code": "DIRECT_SINGLE_POLICY_FACT",
                },
            )
        spans = exporter.get_finished_spans()
        provider.shutdown()

        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.name, "policy.answer")
        self.assertEqual(
            dict(span.attributes),
            {
                "routing_version": (
                    "policy-answer-routing-v1"
                ),
                "answer_mode": "DETERMINISTIC",
                "policy_scope_kind": "MAJOR_GROUP",
                "reason_code": (
                    "DIRECT_SINGLE_POLICY_FACT"
                ),
            },
        )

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

    async def test_internal_span_does_not_record_exception_text(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "sk-secret-prompt",
            ):
                with observed_span("test.operation") as span:
                    span.set_attribute("safe", "yes")
                    raise RuntimeError(
                        "sk-secret-prompt user health text"
                    )

        recorded = exporter.get_finished_spans()[0]
        self.assertFalse(recorded.events)
        self.assertEqual(
            recorded.attributes["stable_error_code"],
            "INTERNAL",
        )
        self.assertEqual(
            recorded.status.status_code,
            StatusCode.ERROR,
        )
        for value in recorded.attributes.values():
            self.assertNotIn("sk-secret-prompt", str(value))

    async def test_agent_node_records_duration_and_stable_error(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)

        @trace_agent_node("policy_answer_agent", "prepare")
        async def node(state):
            if state.get("fail"):
                exc = RuntimeError("raw sensitive text")
                exc.reason = "MODEL_UNAVAILABLE"
                raise exc
            return {"ok": True}

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            await node({"run_id": "run-1"})
            with self.assertRaises(RuntimeError):
                await node({"run_id": "run-2", "fail": True})

        spans = exporter.get_finished_spans()
        self.assertEqual(len(spans), 2)
        self.assertTrue(
            all(span.name == "agent.node" for span in spans)
        )
        self.assertTrue(
            all(
                span.attributes["graph_name"]
                == "policy_answer_agent"
                for span in spans
            )
        )
        self.assertEqual(
            spans[0].status.status_code,
            StatusCode.OK,
        )
        self.assertEqual(
            spans[1].attributes["stable_error_code"],
            "MODEL_UNAVAILABLE",
        )
        self.assertFalse(spans[1].events)

    async def test_publish_decorator_emits_status_and_identity(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)

        @observe_run_publish()
        async def publish(**kwargs):
            return "published"

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            result = await publish(
                row={
                    "run_id": "run-1",
                    "task_kind": "POLICY_QA",
                }
            )

        self.assertEqual(result, "published")
        span = exporter.get_finished_spans()[0]
        self.assertEqual(span.name, "run.publish")
        self.assertEqual(
            span.attributes["task_kind"],
            "POLICY_QA",
        )
        self.assertEqual(span.attributes["run_id"], "run-1")
        self.assertEqual(
            span.status.status_code,
            StatusCode.OK,
        )

    async def test_deferred_attempt_keeps_call_in_progress_status(
        self,
    ):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)
        row = {
            "run_id": "run-call-in-progress",
            "task_kind": "POLICY_QA",
            "stage": "RETRIEVING",
            "otel_trace_id": "1" * 32,
            "otel_root_span_id": "2" * 16,
            "otel_last_attempt_span_id": None,
            "otel_trace_sampled": True,
        }

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            async with run_attempt_span(row):
                mark_current_run_attempt_error(
                    "CALL_IN_PROGRESS"
                )

        span = exporter.get_finished_spans()[0]
        self.assertEqual(
            span.status.status_code,
            StatusCode.ERROR,
        )
        self.assertEqual(
            span.attributes["stable_error_code"],
            "CALL_IN_PROGRESS",
        )

    def test_tool_span_reuses_trajectory_sanitization(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        self.addCleanup(provider.shutdown)
        arguments = {
            "query_text": (
                "色盲考生能不能报203专业组 "
                "sk-live-secret-123"
            ),
        }
        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            emit_agent_tool_span(
                tool_name="search_bound_policy",
                effect_class="READ_ONLY",
                status="SUCCEEDED",
                error_code="",
                start_time_ns=1,
                arguments=arguments,
                principal_id="principal-1",
                run_id="run-1",
                query_origin="USER_ORIGINAL",
            )

        safe = sanitize_tool_arguments(
            tool_name="search_bound_policy",
            arguments=arguments,
            principal_id="principal-1",
            run_id="run-1",
            query_origin="USER_ORIGINAL",
        )
        canonical = json.dumps(
            safe,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        recorded = exporter.get_finished_spans()[0]
        self.assertEqual(
            recorded.attributes[
                "tool_argument_summary_sha256"
            ],
            hashlib.sha256(canonical).hexdigest(),
        )
        self.assertEqual(
            recorded.attributes[
                "tool_argument_summary_bytes"
            ],
            len(canonical),
        )
        rendered = repr(dict(recorded.attributes))
        self.assertNotIn("sk-live-secret-123", rendered)
        self.assertNotIn("色盲", rendered)
