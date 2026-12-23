"""报告解释 gRPC adapter 的注册契约与结构化响应解析。"""
from __future__ import annotations

import unittest

from google.protobuf import json_format, struct_pb2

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
        return self.responses.pop(0)


class FakeChannel:
    def __init__(self, responses):
        self.chat = FakeCall(responses)

    def unary_unary(self, *_args, **_kwargs):
        return self.chat

    def unary_stream(self, *_args, **_kwargs):
        return None


class ReportExplanationModelAdapterTests(unittest.TestCase):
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
            "v2",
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


if __name__ == "__main__":
    unittest.main()
