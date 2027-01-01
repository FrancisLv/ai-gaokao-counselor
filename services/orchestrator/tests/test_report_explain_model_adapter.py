"""报告解释 gRPC adapter 的注册契约与结构化响应解析。"""
from __future__ import annotations

import unittest

import grpc
from google.protobuf import any_pb2, json_format, struct_pb2
from google.rpc import error_details_pb2, status_pb2

from api.llmgw.v1 import llmgw_pb2
from app.run_lifecycle.report_explain_agent import (
    GrpcReportExplanationModel,
    ReportAnswerRequest,
    ReportExplainUnavailable,
    ReportPlanRequest,
)


def chat_response(payload: dict):
    output = struct_pb2.Struct()
    json_format.ParseDict(payload, output)
    return llmgw_pb2.ChatResponse(structured_output=output)


class FakeCall:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def __call__(self, request, metadata=None, timeout=None):
        self.requests.append((request, metadata, timeout))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeChannel:
    def __init__(self, responses):
        self.chat = FakeCall(responses)

    def unary_unary(self, *_args, **_kwargs):
        return self.chat

    def unary_stream(self, *_args, **_kwargs):
        return None


class ReportExplanationModelAdapterTests(unittest.TestCase):
    def _plan_request(self):
        return ReportPlanRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-1",
            release_id="release-1",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            round_no=1,
            previous_tool_calls_json="[]",
            tool_results_json="[]",
            candidate_context_json='{"status":"NOT_REQUIRED"}',
            conversation_context_json='{"recent_messages":[]}',
        )

    def test_plan_and_answer_use_registered_report_explain_contract(self):
        import asyncio

        channel = FakeChannel([
            chat_response({
                "action": "CALL_TOOL",
                "tool_calls": [{
                    "name": "get_report_overview",
                    "arguments": {"focus": "RISK"},
                }],
            }),
            chat_response({
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": "报告包含 [[fact:report.total_groups]]。",
                }],
                "limitations": [],
                "suggested_followups": [],
            }),
        ])
        model = GrpcReportExplanationModel(channel)
        plan = asyncio.run(model.plan(ReportPlanRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-1",
            release_id="release-1",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            round_no=1,
            previous_tool_calls_json="[]",
            tool_results_json="[]",
            candidate_context_json='{"status":"NOT_REQUIRED"}',
            conversation_context_json='{"recent_messages":[]}',
        )))
        answer = asyncio.run(model.answer(ReportAnswerRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-1",
            release_id="release-1",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            facts_json='[{"fact_id":"report.total_groups","text":"1 个院校专业组"}]',
            conversation_context_json='{"recent_messages":[]}',
        )))

        self.assertEqual(plan.action, "CALL_TOOL")
        self.assertEqual(plan.tool_calls[0].name, "get_report_overview")
        self.assertEqual(plan.tool_calls[0].arguments, {"focus": "RISK"})
        self.assertEqual(answer.status, "ANSWERED")

        plan_request = channel.chat.requests[0][0]
        self.assertEqual(plan_request.role, "report_explain")
        self.assertEqual(
            plan_request.prompt_template_key,
            "m5b_report_explain_plan",
        )
        self.assertEqual(
            plan_request.prompt_template_version,
            "v4",
        )
        self.assertEqual(
            plan_request.response_schema_key,
            "m5b_report_explain_plan_v1",
        )
        self.assertEqual(
            plan_request.response_schema_version,
            "v3",
        )
        self.assertEqual(
            plan_request.logical_call_id,
            "report-explain:run-1:plan:1",
        )
        self.assertEqual(
            plan_request.data_class,
            llmgw_pb2.PRINCIPAL_DATA,
        )
        self.assertEqual(
            plan_request.prompt_variables["parent_result_version"],
            "parent-1",
        )
        self.assertIn(
            "get_report_overview",
            plan_request.prompt_variables["available_tools_json"],
        )
        self.assertIn(
            "search_bound_policy",
            plan_request.prompt_variables["available_tools_json"],
        )
        self.assertIn(
            "get_evidence_detail",
            plan_request.prompt_variables["available_tools_json"],
        )
        self.assertEqual(
            plan_request.prompt_variables["candidate_context_json"],
            '{"status":"NOT_REQUIRED"}',
        )
        self.assertEqual(
            plan_request.prompt_variables["conversation_context_json"],
            '{"recent_messages":[]}',
        )

        answer_request = channel.chat.requests[1][0]
        self.assertEqual(
            answer_request.prompt_template_key,
            "m5b_report_explain_answer",
        )
        self.assertEqual(
            answer_request.prompt_template_version,
            "v4",
        )
        self.assertEqual(
            answer_request.response_schema_key,
            "m5b_report_explain_answer_v1",
        )
        self.assertEqual(
            answer_request.logical_call_id,
            "report-explain:run-1:answer",
        )
        self.assertIn(
            "report.total_groups",
            answer_request.prompt_variables["facts_json"],
        )
        self.assertEqual(
            answer_request.prompt_variables[
                "conversation_context_json"
            ],
            '{"recent_messages":[]}',
        )
        self.assertEqual(
            answer_request.prompt_variables[
                "answer_skeleton_json"
            ],
            "[]",
        )

    def test_answer_retry_uses_unique_logical_call_and_feedback_message(self):
        import asyncio

        channel = FakeChannel([
            chat_response({
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": "回答 [[fact:report.total_groups]]。",
                }],
                "limitations": [],
                "suggested_followups": [],
            }),
        ])
        model = GrpcReportExplanationModel(channel)
        asyncio.run(model.answer(ReportAnswerRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-1",
            release_id="release-1",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            facts_json='[{"fact_id":"report.total_groups","text":"1 个院校专业组"}]',
            conversation_context_json='{"recent_messages":[]}',
            answer_attempt=2,
            answer_retry_feedback="请仅使用受控事实占位符。",
            agent_execution_id="execution-1",
        )))

        answer_request = channel.chat.requests[0][0]
        self.assertEqual(
            answer_request.logical_call_id,
            "agent-execution:execution-1:answer:retry:1",
        )
        self.assertEqual(len(answer_request.messages), 2)
        self.assertEqual(
            answer_request.messages[1].content,
            "请仅使用受控事实占位符。",
        )

    def test_missing_structured_output_is_rejected(self):
        import asyncio

        channel = FakeChannel([llmgw_pb2.ChatResponse(content="plain")])
        model = GrpcReportExplanationModel(channel)
        with self.assertRaises(ReportExplainUnavailable) as raised:
            asyncio.run(model.plan(ReportPlanRequest(
                principal_id="principal-1",
                session_id="session-1",
                run_id="run-1",
                release_id="release-1",
                parent_result_version="parent-1",
                question="这份方案有哪些风险？",
                round_no=1,
                previous_tool_calls_json="[]",
                tool_results_json="[]",
                candidate_context_json='{"status":"NOT_REQUIRED"}',
                conversation_context_json='{"recent_messages":[]}',
            )))
        self.assertEqual(raised.exception.reason, "MODEL_SCHEMA_FAILED")

    def test_legacy_release_uses_legacy_answer_contract(self):
        import asyncio

        channel = FakeChannel([
            chat_response({
                "action": "READY_TO_ANSWER",
                "tool_calls": [],
            }),
            chat_response({
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": "旧报告解释 [[fact:report.total_groups]]。",
                }],
                "limitations": [],
                "suggested_followups": [],
            }),
        ])
        model = GrpcReportExplanationModel(channel)
        plan = asyncio.run(model.plan(ReportPlanRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-legacy",
            release_id="release-legacy",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            round_no=1,
            previous_tool_calls_json="[]",
            tool_results_json="[]",
            candidate_context_json='{"status":"NOT_REQUIRED"}',
            conversation_context_json='{"recent_messages":[]}',
            report_explain_contract_version="report-explain-v1",
        )))
        answer = asyncio.run(model.answer(ReportAnswerRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-legacy",
            release_id="release-legacy",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            facts_json='[{"fact_id":"report.total_groups","text":"1 个院校专业组"}]',
            conversation_context_json='{"recent_messages":[]}',
            report_explain_contract_version="report-explain-v1",
        )))

        self.assertEqual(plan.action, "READY_TO_ANSWER")
        self.assertEqual(answer.status, "ANSWERED")
        answer_request = channel.chat.requests[1][0]
        self.assertEqual(
            answer_request.prompt_template_version,
            "v2",
        )
        self.assertNotIn(
            "answer_skeleton_json",
            answer_request.prompt_variables,
        )

    def test_malformed_plan_and_answer_outputs_are_rejected(self):
        import asyncio

        channel = FakeChannel([
            chat_response({"action": "CALL_TOOL"}),
            chat_response({"status": "ANSWERED"}),
        ])
        model = GrpcReportExplanationModel(channel)
        with self.assertRaises(ReportExplainUnavailable) as plan_error:
            asyncio.run(
                model.plan(self._plan_request())
            )
        self.assertEqual(
            plan_error.exception.reason,
            "MODEL_SCHEMA_FAILED",
        )
        with self.assertRaises(
            ReportExplainUnavailable
        ) as answer_error:
            asyncio.run(
                model.answer(
                    ReportAnswerRequest(
                        principal_id="principal-1",
                        session_id="session-1",
                        run_id="run-1",
                        release_id="release-1",
                        parent_result_version="parent-1",
                        question="这份方案有哪些风险？",
                        facts_json="[]",
                        conversation_context_json=(
                            '{"recent_messages":[]}'
                        ),
                    )
                )
            )
        self.assertEqual(
            answer_error.exception.reason,
            "MODEL_SCHEMA_FAILED",
        )

    def test_gateway_failures_map_to_stable_fail_closed_reasons(self):
        import asyncio

        cases = (
            (
                "ROLE_NOT_ALLOWED",
                grpc.StatusCode.INVALID_ARGUMENT,
                "MODEL_CONTRACT_UNAVAILABLE",
            ),
            (
                "PROMPT_TEMPLATE_NOT_ALLOWED",
                grpc.StatusCode.INVALID_ARGUMENT,
                "MODEL_CONTRACT_UNAVAILABLE",
            ),
            (
                "RESPONSE_SCHEMA_NOT_ALLOWED",
                grpc.StatusCode.INVALID_ARGUMENT,
                "MODEL_CONTRACT_UNAVAILABLE",
            ),
            (
                "MODEL_NOT_ALLOWED",
                grpc.StatusCode.FAILED_PRECONDITION,
                "MODEL_CONTRACT_UNAVAILABLE",
            ),
            (
                "BUDGET_EXCEEDED",
                grpc.StatusCode.RESOURCE_EXHAUSTED,
                "MODEL_BUDGET_EXHAUSTED",
            ),
            (
                "SCHEMA_VALIDATION_FAILED",
                grpc.StatusCode.FAILED_PRECONDITION,
                "MODEL_SCHEMA_FAILED",
            ),
            (
                "SENSITIVE_DATA_NOT_ALLOWED",
                grpc.StatusCode.FAILED_PRECONDITION,
                "SENSITIVE_DATA_NOT_ALLOWED",
            ),
            (
                "PROVIDER_TIMEOUT",
                grpc.StatusCode.DEADLINE_EXCEEDED,
                "MODEL_TIMEOUT",
            ),
            (
                "PROVIDER_RATE_LIMITED",
                grpc.StatusCode.RESOURCE_EXHAUSTED,
                "MODEL_RATE_LIMITED",
            ),
            (
                "MODEL_CALLS_DISABLED",
                grpc.StatusCode.UNAVAILABLE,
                "MODEL_CALLS_DISABLED",
            ),
            (
                "PROVIDER_UNAVAILABLE",
                grpc.StatusCode.UNAVAILABLE,
                "MODEL_UNAVAILABLE",
            ),
            (
                "CALL_IN_PROGRESS",
                grpc.StatusCode.ABORTED,
                "CALL_IN_PROGRESS",
            ),
            (
                "RECONCILIATION_REQUIRED",
                grpc.StatusCode.ABORTED,
                "RECONCILIATION_REQUIRED",
            ),
        )
        for gateway_reason, status_code, expected in cases:
            with self.subTest(gateway_reason=gateway_reason):
                info = error_details_pb2.ErrorInfo(
                    reason=gateway_reason,
                    domain="llmgw",
                )
                detail = any_pb2.Any()
                detail.Pack(info)
                status = status_pb2.Status(
                    code=status_code.value[0],
                    message="gateway rejected",
                    details=[detail],
                )
                error = grpc.aio.AioRpcError(
                    status_code,
                    (),
                    ((
                        "grpc-status-details-bin",
                        status.SerializeToString(),
                    ),),
                    "gateway rejected",
                )
                channel = FakeChannel([error])
                model = GrpcReportExplanationModel(channel)
                with self.assertRaises(
                    ReportExplainUnavailable
                ) as raised:
                    asyncio.run(
                        model.plan(self._plan_request())
                    )
                self.assertEqual(
                    raised.exception.reason,
                    expected,
                )

    def test_durable_logical_call_ids_use_agent_execution_id(self):
        import asyncio

        channel = FakeChannel([
            chat_response({
                "action": "READY_TO_ANSWER",
                "tool_calls": [],
            }),
            chat_response({
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": "回答。",
                }],
                "limitations": [],
                "suggested_followups": [],
            }),
        ])
        model = GrpcReportExplanationModel(channel)
        from dataclasses import replace

        plan_request = replace(
            self._plan_request(),
            agent_execution_id="execution-1",
        )
        asyncio.run(model.plan(plan_request))
        answer_request = ReportAnswerRequest(
            principal_id="principal-1",
            session_id="session-1",
            run_id="run-1",
            release_id="release-1",
            parent_result_version="parent-1",
            question="这份方案有哪些风险？",
            facts_json="[]",
            conversation_context_json='{"recent_messages":[]}',
            agent_execution_id="execution-1",
        )
        asyncio.run(model.answer(answer_request))

        self.assertEqual(
            channel.chat.requests[0][0].logical_call_id,
            "agent-execution:execution-1:plan:1",
        )
        self.assertEqual(
            channel.chat.requests[1][0].logical_call_id,
            "agent-execution:execution-1:answer",
        )


if __name__ == "__main__":
    unittest.main()
