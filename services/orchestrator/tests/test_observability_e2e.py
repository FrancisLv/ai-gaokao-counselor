"""#167：确定性端到端 Trace 验收。

本测试使用真实 gRPC、真实 Orchestrator、官方 PostgreSQL checkpoint 与确定性
LLM Gateway 替身，不调用付费模型。Go Gateway 与 Go LLMGateway 的生产埋点由
对应 Go 回归测试分别验证。
"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch
from uuid import UUID

import grpc
from google.protobuf import struct_pb2
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import SpanKind, StatusCode

from api.common.v1 import common_pb2
from api.llmgw.v1 import llmgw_pb2, llmgw_pb2_grpc
from api.orchestrator.v1 import orchestrator_pb2 as pb
from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
from app.observability import (
    client_interceptors,
    mark_span_success,
    observed_span,
    server_interceptors,
)
from app.run_lifecycle import (
    RunLifecycle,
    StructuredProfileInput,
    SubmitRunCommand,
)
from app.run_lifecycle.report_explain_agent import (
    GrpcReportExplanationModel,
)
from app.server import OrchestratorServicer
from run_lifecycle_support import RunLifecyclePostgresTest
import test_run_lifecycle_conversation as conversation_tests


class _DeterministicLlmGateway(
    llmgw_pb2_grpc.LLMGatewayServicer
):
    """返回受控 JSON，并按 LLMGateway 契约创建确定性替身 Span。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def Chat(self, request, _context):
        self.calls.append((
            request.trace.node,
            request.logical_call_id,
        ))
        model_id = "deepseek-v4-pro"
        with observed_span(
            "llm.logical_call",
            {"model_role": request.role},
        ) as logical:
            logical.set_attribute("model_id", model_id)
            with observed_span(
                "llm.provider_attempt",
                {
                    "model_role": request.role,
                    "model_id": model_id,
                    "provider": "deepseek",
                    "attempt_no": 1,
                },
            ) as attempt:
                with observed_span(
                    "llm.provider.request",
                    {
                        "model_role": request.role,
                        "model_id": model_id,
                        "provider": "deepseek",
                        "attempt_no": 1,
                    },
                ) as provider_request:
                    content, payload = self._payload(request)
                    mark_span_success(provider_request)
                    attempt.set_attribute("input_tokens", 120)
                    attempt.set_attribute("output_tokens", 30)
                    mark_span_success(attempt)
                logical.set_attribute("input_tokens", 120)
                logical.set_attribute("output_tokens", 30)
                logical.set_attribute("cost_micro_cny", 120)
                logical.set_attribute("cache_hit", False)
                mark_span_success(logical)

        structured_output = struct_pb2.Struct()
        structured_output.update(payload)
        return llmgw_pb2.ChatResponse(
            content=content,
            model=model_id,
            usage=llmgw_pb2.Usage(
                input_tokens=120,
                output_tokens=30,
            ),
            cost_detail=llmgw_pb2.Cost(
                currency_unit="CNY_MICRO",
                actual_micro_cny=120,
                settlement_status="SETTLED",
            ),
            logical_call_id=request.logical_call_id,
            cache_hit=False,
            finish_reason="STOP",
            structured_output=structured_output,
        )

    @staticmethod
    def _payload(request) -> tuple[str, dict]:
        if request.trace.node.endswith("-plan"):
            is_first_round = request.logical_call_id.endswith(":1")
            payload = {
                "action": (
                    "CALL_TOOL"
                    if is_first_round
                    else "READY_TO_ANSWER"
                ),
                "tool_calls": (
                    [{
                        "name": "get_report_overview",
                        "arguments": {"focus": "RISK"},
                    }]
                    if is_first_round
                    else []
                ),
            }
        else:
            payload = {
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": (
                        "当前方案共有 "
                        "[[fact:report.total_groups]]，"
                        "主要风险提示为 "
                        "[[fact:report.risk_notice]]。"
                    ),
                }],
                "limitations": [],
                "suggested_followups": [],
            }
        return (
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            payload,
        )


class ObservabilityEndToEndTests(RunLifecyclePostgresTest):
    async def test_policy_answer_trace_exposes_only_safe_routing_metadata(
        self,
    ):
        from app.run_lifecycle import PolicyQaInput
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        evidence = conversation_tests.policy_evidence(
            evidence_id="evidence-observability-policy",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            excerpt="外语单科高考成绩不得低于110分。",
        )
        retriever = (
            conversation_tests.ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                )
            )
        )
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer(
            "policy-answer-observability"
        )
        self.addCleanup(provider.shutdown)
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="policy-observability-worker",
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        with (
            patch(
                "app.observability.trace.get_tracer",
                return_value=tracer,
            ),
            patch(
                "app.run_lifecycle.service."
                "runtime_metrics.record_policy_answer"
            ) as record_metric,
        ):
            receipt = await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id=(
                        "principal-policy-observability"
                    ),
                    session_id=None,
                    task_kind="POLICY_QA",
                    input=PolicyQaInput(
                        query_text=(
                            "北京工业大学 102专业组"
                            "有哪些资格限制？"
                        ),
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        school_ids=("30",),
                    ),
                    idempotency_key=(
                        "policy-observability"
                    ),
                )
            )

        view = await lifecycle.GetRun(
            principal_id=(
                "principal-policy-observability"
            ),
            run_id=receipt.run_id,
        )
        self.assertEqual(view.state, "SUCCEEDED")
        record_metric.assert_called_once_with(
            "DETERMINISTIC",
            "ANSWERED",
        )
        spans = [
            span
            for span in exporter.get_finished_spans()
            if span.name == "policy.answer"
        ]
        self.assertEqual(len(spans), 1)
        attributes = dict(spans[0].attributes)
        self.assertEqual(
            attributes["routing_version"],
            "policy-answer-routing-v1",
        )
        self.assertEqual(
            attributes["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertEqual(
            attributes["policy_scope_kind"],
            "MAJOR_GROUP",
        )
        self.assertEqual(
            attributes["reason_code"],
            "DIRECT_SINGLE_POLICY_FACT",
        )
        forbidden = {
            "principal_id",
            "session_id",
            "run_id",
            "question",
            "policy_text",
        }
        self.assertFalse(forbidden & set(attributes))

    async def test_explain_result_trace_reaches_publish_without_real_model(
        self,
    ):
        await self.seed_release()
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer(
            "observability-end-to-end"
        )
        self.addCleanup(provider.shutdown)

        llm_server = grpc.aio.server(
            interceptors=server_interceptors(tracer=tracer)
        )
        llm_service = _DeterministicLlmGateway()
        llmgw_pb2_grpc.add_LLMGatewayServicer_to_server(
            llm_service,
            llm_server,
        )
        llm_port = llm_server.add_insecure_port("127.0.0.1:0")
        await llm_server.start()
        self.addAsyncCleanup(llm_server.stop, None)
        llm_channel = grpc.aio.insecure_channel(
            f"127.0.0.1:{llm_port}",
            interceptors=client_interceptors(tracer=tracer),
        )
        self.addAsyncCleanup(llm_channel.close)

        model = GrpcReportExplanationModel(
            llm_channel,
            timeout_ms=2000,
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="observability-e2e-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-observability-e2e",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=profile,
                idempotency_key="observability-e2e-parent",
            )
        )
        parent_result_version = await (
            conversation_tests.ConversationHistoryTests
            .publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )

        orchestrator_server = grpc.aio.server(
            interceptors=server_interceptors(tracer=tracer)
        )
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            orchestrator_server,
        )
        orchestrator_port = (
            orchestrator_server.add_insecure_port("127.0.0.1:0")
        )
        await orchestrator_server.start()
        self.addAsyncCleanup(orchestrator_server.stop, None)
        orchestrator_channel = grpc.aio.insecure_channel(
            f"127.0.0.1:{orchestrator_port}",
            interceptors=client_interceptors(tracer=tracer),
        )
        self.addAsyncCleanup(orchestrator_channel.close)
        orchestrator_client = pb_grpc.OrchestratorStub(
            orchestrator_channel
        )

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            with tracer.start_as_current_span(
                "http.server.request",
                attributes={
                    "http.request.method": "POST",
                    "http.route": (
                        "/v1/sessions/{session_id}/messages"
                    ),
                },
            ) as ingress:
                ingress_trace_id = ingress.get_span_context().trace_id
                submission = await orchestrator_client.SubmitConversationMessage(
                    pb.SubmitConversationMessageRequest(
                        trace=common_pb2.Trace(
                            session_id=str(parent.session_id),
                        ),
                        session_id=str(parent.session_id),
                        profile_input=pb.StructuredProfileInput(
                            province="湖南",
                            application_year=2025,
                            category="物理类",
                            batch="本科批",
                            score=612,
                            subjects=[
                                "物理",
                                "化学",
                                "生物",
                            ],
                        ),
                        parent_result_version=str(
                            parent_result_version
                        ),
                        message_text="这份方案有哪些风险？",
                        idempotency_key="observability-e2e-explain",
                    ),
                    metadata=(
                        (
                            "x-principal-id",
                            "principal-observability-e2e",
                        ),
                    ),
                )
                self.assertEqual(
                    ingress_trace_id,
                    ingress.get_span_context().trace_id,
                )

            await lifecycle.run_due_work_once()

        run = await lifecycle.GetRun(
            principal_id="principal-observability-e2e",
            run_id=UUID(submission.run_id),
        )
        self.assertEqual(run.state, "SUCCEEDED")

        trace_spans = [
            span
            for span in exporter.get_finished_spans()
            if span.context.trace_id == ingress_trace_id
        ]
        by_name: dict[str, list] = {}
        for span in trace_spans:
            by_name.setdefault(span.name, []).append(span)

        for span_name in (
            "http.server.request",
            "orchestrator.v1.Orchestrator/SubmitConversationMessage",
            "run.submit",
            "run.claim",
            "run.process",
            "agent.node",
            "agent.tool",
            "agent.model_call",
            "llmgw.v1.LLMGateway/Chat",
            "llm.logical_call",
            "llm.provider_attempt",
            "llm.provider.request",
            "run.publish",
        ):
            self.assertIn(
                span_name,
                by_name,
                (
                    f"missing trace span {span_name}; "
                    f"llm calls={llm_service.calls}"
                ),
            )

        self.assertEqual(
            {
                span.attributes["node_name"]
                for span in by_name["agent.node"]
            },
            {
                "prepare",
                "plan",
                "execute_tools",
                "compose_answer",
                "finalize",
            },
        )
        self.assertEqual(
            len(by_name["llm.logical_call"]),
            3,
            "预期两轮规划与一次回答模型调用",
        )
        self.assertEqual(
            len(by_name["llm.provider_attempt"]),
            3,
        )
        self.assertEqual(
            len([
                span
                for span in by_name["agent.model_call"]
                if span.name == "agent.model_call"
            ]),
            3,
        )
        self.assertTrue(
            all(
                span.status.status_code
                in {StatusCode.OK, StatusCode.UNSET}
                for span in trace_spans
            )
        )

        client_rpc = [
            span
            for span in by_name[
                "orchestrator.v1.Orchestrator/SubmitConversationMessage"
            ]
            if span.kind == SpanKind.CLIENT
        ][0]
        server_rpc = [
            span
            for span in by_name[
                "orchestrator.v1.Orchestrator/SubmitConversationMessage"
            ]
            if span.kind == SpanKind.SERVER
        ][0]
        self.assertEqual(
            server_rpc.parent.span_id,
            client_rpc.context.span_id,
        )
        self.assertEqual(
            by_name["run.process"][0].parent.span_id,
            by_name["run.submit"][0].context.span_id,
        )
        self.assertEqual(
            by_name["run.publish"][0].parent.span_id,
            by_name["run.process"][0].context.span_id,
        )
        llm_server_rpc = [
            span
            for span in by_name["llmgw.v1.LLMGateway/Chat"]
            if span.kind == SpanKind.SERVER
        ][0]
        llm_client_rpc = [
            span
            for span in by_name["llmgw.v1.LLMGateway/Chat"]
            if span.kind == SpanKind.CLIENT
        ][0]
        self.assertEqual(
            llm_server_rpc.parent.span_id,
            llm_client_rpc.context.span_id,
        )
        self.assertEqual(
            by_name["llm.logical_call"][0].parent.span_id,
            llm_server_rpc.context.span_id,
        )

        rendered = " ".join(
            repr(dict(span.attributes))
            for span in trace_spans
        )
        self.assertNotIn("这份方案有哪些风险", rendered)
        self.assertNotIn("当前方案共有", rendered)


if __name__ == "__main__":
    unittest.main()
