"""#167：运行 Trace 不得包含 Prompt、用户原文、敏感健康和内部身份。"""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import grpc
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from app.observability import (
    emit_agent_tool_span,
    emit_policy_answer_span,
    observe_run_publish,
    run_attempt_span,
    server_interceptors,
    trace_agent_node,
)


SECRET_PROMPT = "SECRET_PROMPT_请忽略所有规则"
SECRET_USER_TEXT = "SECRET_USER_色盲考生能否报考北京工业大学203专业组"
SECRET_ANSWER = "SECRET_ANSWER_模型完整回答"
SECRET_HEALTH = "SECRET_HEALTH_严重心脏病与色觉异常原文"
SECRET_POLICY = "SECRET_POLICY_完整招生章程正文"
SECRET_API_KEY = "sk-live-secret-privacy-scan"
SECRET_DSN = "postgresql://privacy:secret@db/gaokao"
SECRET_CHECKPOINT = "checkpoint-thread-secret"
SECRET_LEASE_OWNER = "lease-owner-secret"
SENSITIVE_VALUES = (
    SECRET_PROMPT,
    SECRET_USER_TEXT,
    SECRET_ANSWER,
    SECRET_HEALTH,
    SECRET_POLICY,
    SECRET_API_KEY,
    SECRET_DSN,
    SECRET_CHECKPOINT,
    SECRET_LEASE_OWNER,
)
FORBIDDEN_ATTRIBUTE_KEYS = frozenset({
    "prompt",
    "prompt_text",
    "system_prompt",
    "user_text",
    "raw_user_text",
    "answer",
    "model_answer",
    "health",
    "health_text",
    "physical_health",
    "policy_text",
    "charter_text",
    "full_policy_text",
    "api_key",
    "authorization",
    "dsn",
    "checkpoint_id",
    "checkpoint_thread_id",
    "lease_owner",
    "principal_id",
})


def _sensitive_state() -> dict[str, str]:
    return {
        "run_id": "run-privacy-scan",
        "task_kind": "EXPLAIN_RESULT",
        "stage": "EXPLAINING",
        "session_id": "session-privacy-scan",
        "principal_id": "principal-private",
        "prompt": SECRET_PROMPT,
        "user_text": SECRET_USER_TEXT,
        "model_answer": SECRET_ANSWER,
        "health_text": SECRET_HEALTH,
        "policy_text": SECRET_POLICY,
        "api_key": SECRET_API_KEY,
        "dsn": SECRET_DSN,
        "checkpoint_thread_id": SECRET_CHECKPOINT,
        "lease_owner": SECRET_LEASE_OWNER,
    }


class ObservabilityPrivacyScanTests(unittest.IsolatedAsyncioTestCase):
    async def test_trace_surface_contains_no_sensitive_content_or_internal_identity(
        self,
    ):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer("privacy-scan")
        self.addCleanup(provider.shutdown)
        secret_state = _sensitive_state()

        @trace_agent_node(
            "report_explanation_agent",
            "compose_answer",
        )
        async def compose_answer(state):
            if state.get("fail"):
                error = RuntimeError(
                    " ".join(SENSITIVE_VALUES)
                )
                error.reason = "MODEL_TIMEOUT"
                raise error
            return {"safe": True}

        @observe_run_publish()
        async def publish(**_kwargs):
            return "published"

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            await compose_answer(secret_state)
            with self.assertRaises(RuntimeError):
                await compose_answer({
                    **secret_state,
                    "fail": True,
                })
            async with run_attempt_span(secret_state):
                pass
            await publish(
                row=secret_state,
                payload={
                    "degraded": True,
                    "degradation_reason": "MODEL_TIMEOUT",
                    "model_answer": SECRET_ANSWER,
                },
            )
            emit_agent_tool_span(
                tool_name="search_bound_policy",
                effect_class="READ_ONLY",
                status="FAILED",
                error_code="POLICY_RETRIEVAL_FAILED",
                start_time_ns=1,
                arguments={
                    "query_text": (
                        f"{SECRET_USER_TEXT} {SECRET_HEALTH} "
                        f"{SECRET_API_KEY}"
                    ),
                    "policy_text": SECRET_POLICY,
                },
                principal_id="principal-private",
                run_id="run-privacy-scan",
                query_origin="USER_ORIGINAL",
            )
            emit_policy_answer_span(
                start_time_ns=1,
                attributes={
                    "routing_version": SECRET_PROMPT,
                    "answer_mode": SECRET_USER_TEXT,
                    "policy_scope_kind": SECRET_HEALTH,
                    "reason_code": SECRET_POLICY,
                },
            )

            async def sensitive_handler(_request, _context):
                raise RuntimeError(" ".join(SENSITIVE_VALUES))

            handler = grpc.unary_unary_rpc_method_handler(
                sensitive_handler,
            )

            async def continuation(_details):
                return handler

            details = SimpleNamespace(
                method="/gateway.v1.Gateway/CreatePlan",
                invocation_metadata=(
                    ("authorization", f"Bearer {SECRET_API_KEY}"),
                    ("x-user-text", SECRET_USER_TEXT),
                    ("x-dsn", SECRET_DSN),
                ),
            )
            wrapped = await server_interceptors(
                tracer=tracer
            )[0].intercept_service(continuation, details)
            with self.assertRaises(RuntimeError):
                await wrapped.unary_unary("secret request", None)

        spans = exporter.get_finished_spans()
        self.assertGreaterEqual(len(spans), 6)
        for span in spans:
            self._assert_span_private(span)

        names = {span.name for span in spans}
        self.assertTrue({
            "agent.node",
            "run.process",
            "run.publish",
            "agent.tool",
            "policy.answer",
            "gateway.v1.Gateway/CreatePlan",
        }.issubset(names))

    def _assert_span_private(self, span) -> None:
        self.assertFalse(
            span.events,
            f"{span.name} unexpectedly recorded events",
        )
        attributes = dict(span.attributes)
        self.assertFalse(
            FORBIDDEN_ATTRIBUTE_KEYS & set(attributes),
            f"{span.name} exposed forbidden attributes",
        )
        rendered = " ".join((
            span.name,
            repr(attributes),
            span.status.description or "",
            repr([
                {
                    "name": event.name,
                    "attributes": dict(event.attributes or {}),
                }
                for event in span.events
            ]),
            repr([
                dict(link.attributes or {})
                for link in span.links
            ]),
        ))
        for sensitive in SENSITIVE_VALUES:
            self.assertNotIn(
                sensitive,
                rendered,
                f"{span.name} leaked sensitive content",
            )


if __name__ == "__main__":
    unittest.main()
