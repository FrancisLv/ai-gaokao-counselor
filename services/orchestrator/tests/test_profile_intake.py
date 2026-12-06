"""自然语言采集契约与降级的离线测试，不调用模型或业务数据库。"""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from app.run_lifecycle.intake import (
    IntakeRequest, IntakeUnavailable, default_fields, parse_intake,
    safe_profile, validate_response, validate_text,
)
from app.run_lifecycle.models import RunLifecycleError


def output(patch=None, evidence=None, questions=None, unsupported=None):
    return {"patch": patch or {}, "evidence": evidence or {},
            "questions": questions or [], "unsupported_requirements": unsupported or []}


class IntakeValidationTests(unittest.TestCase):
    def test_semantic_draft_has_no_fabricated_measurements(self):
        import json
        from pathlib import Path

        dataset = json.loads((Path(__file__).resolve().parents[3] / "data/golden/profile-intake-hunan-2025-v0.1.0-draft.json").read_text())
        self.assertEqual(dataset["owner_status"], "PENDING_SIGNOFF")
        self.assertFalse(dataset["authoritative_quality"])
        self.assertFalse(dataset["quality_gate_applied"])
        record = dataset["record_template"]
        self.assertEqual(record["status"], "NOT_RUN")
        for metric in ("field_error_count", "clarification_rounds", "completed_after_explicit_confirmation", "cost_micro_usd", "latency_ms"):
            self.assertIsNone(record[metric])
        cases = dataset["cases"]
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual(len(cases), 20)
        for case in cases:
            for turn in case["turns"]:
                validate_text(turn["text"])
                self.assertIn(turn["expected"]["gate"], {"PROFILE_CONFIRM", "INTAKE_ASK", "BLOCKED", "FORM_REQUIRED"})
                if case["scenario"] in {"sensitive_health", "sensitive_identifier", "secret_input", "budget_exhausted"}:
                    self.assertEqual(turn["expected"]["provider_attempt_count"], 0)

    def test_multi_information_soft_preference_and_illegal_score_are_not_rewritten(self):
        text = "物理类 800 分，物化生，喜欢计算机科学与技术"
        result = validate_response(output(
            {"category": "物理类", "score": 800.0, "subjects": ["物理", "化学", "生物"],
             "major_interests": ["计算机科学与技术"]},
            {"category": "物理类", "score": "800 分", "subjects": "物化生",
             "major_interests": "喜欢计算机科学与技术"},
        ), text)
        self.assertEqual(result.patch["score"]["value"], 800)
        self.assertEqual(result.patch["score"]["source"], "USER_TEXT")
        self.assertNotIn("preferences.required_major_names", result.patch)
        self.assertEqual(result.view["status"], "PARSED")

    def test_ambiguity_and_unsupported_requirements_block_confirmation(self):
        result = validate_response(output(questions=["计算机具体指哪个完整专业？"],
                                          unsupported=["学费不超过一万元"]),
                                   "喜欢计算机，学费不超过一万元")
        self.assertEqual(result.view["status"], "NEEDS_CLARIFICATION")
        self.assertEqual(result.patch, {})

    def test_forbidden_facts_and_invented_evidence_are_rejected(self):
        for patch, evidence in [
            ({"rank": 1000}, {"rank": "580"}),
            ({"physical_exam.color_vision": "NORMAL"}, {"physical_exam.color_vision": "580"}),
            ({"score": 600}, {"score": "600"}),
            ({"score": 600}, {"score": "580"}),
            ({"major_interests": ["计算机科学与技术"]}, {"major_interests": "计算机"}),
        ]:
            with self.subTest(patch=patch), self.assertRaises(IntakeUnavailable):
                validate_response(output(patch, evidence), "580 分，喜欢计算机")

    def test_numeric_and_list_schema_is_strict(self):
        for value in (True, float("nan"), float("inf"), 580.5, 10 ** 1000, "580"):
            with self.subTest(value=type(value)), self.assertRaises(IntakeUnavailable):
                validate_response(output({"score": value}, {"score": "580"}), "580")
        with self.assertRaises(IntakeUnavailable):
            validate_response(output({"subjects": ["物理", "物理"]}, {"subjects": "物理"}), "物理")

    def test_explicit_retraction_uses_empty_list(self):
        result = validate_response(output({"required_provinces": []},
                                          {"required_provinces": "取消湖南限定"}), "取消湖南限定")
        self.assertEqual(result.patch["preferences.required_provinces"]["value"], [])

    def test_private_facts_never_enter_model_profile(self):
        fields = {**default_fields(), "rank": {"value": 1234},
                  "physical_exam.color_vision": {"value": "NORMAL"},
                  "consent": {"value": "secret"}, "score": {"value": 580}}
        self.assertEqual(set(safe_profile(fields)), {"province", "application_year", "batch", "risk_appetite", "score"})

    def test_invalid_text_rejected_before_acceptance(self):
        for text in ("", "  ", "a" * 2001, None):
            with self.assertRaises(RunLifecycleError):
                validate_text(text)


class IntakeAdapterTests(unittest.IsolatedAsyncioTestCase):
    def request(self, text="580 分"):
        return IntakeRequest("p", "s", "r", "rel", "call", text, default_fields())

    async def test_disabled_timeout_and_bad_output_explicitly_require_form(self):
        for parser, reason in [
            (None, "INTAKE_MODEL_DISABLED"),
            (AsyncMock(parse=AsyncMock(side_effect=TimeoutError())), "INTAKE_MODEL_TIMEOUT"),
            (AsyncMock(parse=AsyncMock(return_value={"rank": 1})), "SCHEMA_VALIDATION_FAILED"),
        ]:
            with self.subTest(reason=reason):
                result = await parse_intake(None, parser, self.request())
                self.assertEqual(result.patch, {})
                self.assertEqual(result.view["status"], "FORM_REQUIRED")
                self.assertEqual(result.view["reason"], reason)

    async def test_gateway_rejection_does_not_echo_sensitive_provider_details(self):
        import grpc

        for reason, expected in [("BUDGET_EXCEEDED", "INTAKE_MODEL_UNAVAILABLE"),
                                 ("SENSITIVE_DATA_NOT_ALLOWED", "SENSITIVE_DATA_NOT_ALLOWED")]:
            error = grpc.aio.AioRpcError(
                grpc.StatusCode.FAILED_PRECONDITION, (), (),
                f"{reason}: 不得回显的供应商细节",
            )
            parser = AsyncMock(parse=AsyncMock(side_effect=error))
            result = await parse_intake(None, parser, self.request())
            self.assertEqual(result.view["status"], "FORM_REQUIRED")
            self.assertEqual(result.view["reason"], expected)
            self.assertEqual(result.patch, {})
            self.assertNotIn("不得回显", str(result.view))

    async def test_grpc_adapter_binds_identity_and_only_non_sensitive_context(self):
        import json
        from unittest.mock import patch
        from api.llmgw.v1 import llmgw_pb2
        from app.run_lifecycle.intake import GrpcIntakeParser, response_schema

        stub = AsyncMock()
        reply = llmgw_pb2.ChatResponse()
        reply.structured_output.update(output({"score": 580}, {"score": "580"}))
        stub.Chat.return_value = reply
        with patch("app.run_lifecycle.intake.llmgw_pb2_grpc.LLMGatewayStub", return_value=stub):
            parser = GrpcIntakeParser(None)
        request = IntakeRequest("p", "s", "r", "rel", "profile-intake:r:initial", "580 分",
                                {**default_fields(), "physical_exam.color_vision": {"value": "NORMAL"}},
                                ("请确认分数",))
        result = await parser.parse(request)
        self.assertEqual(result["patch"]["score"], 580)
        sent = stub.Chat.call_args.args[0]
        self.assertEqual(sent.role, "profile")
        self.assertEqual((sent.run_id, sent.session_id, sent.release_id), ("r", "s", "rel"))
        self.assertEqual(sent.logical_call_id, request.logical_call_id)
        self.assertEqual(sent.data_class, llmgw_pb2.PRINCIPAL_DATA)
        self.assertEqual(json.loads(sent.json_schema), response_schema())
        self.assertNotIn("physical_exam", sent.prompt_variables["profile"])
        self.assertEqual(json.loads(sent.prompt_variables["pending_questions"]), ["请确认分数"])
        self.assertEqual(stub.Chat.call_args.kwargs["metadata"], (("x-principal-id", "p"),))

    async def test_unmatched_major_preserves_other_fields_but_blocks_confirmation(self):
        conn = AsyncMock()
        cursor = AsyncMock()
        cursor.fetchall.return_value = []
        conn.execute.return_value = cursor
        parser = AsyncMock(parse=AsyncMock(return_value=output(
            {"score": 580, "required_major_names": ["虚构专业"]},
            {"score": "580", "required_major_names": "只看虚构专业"},
        )))
        result = await parse_intake(conn, parser, self.request("580 分，只看虚构专业"))
        self.assertEqual(result.patch["score"]["value"], 580)
        self.assertNotIn("preferences.required_major_names", result.patch)
        self.assertEqual(result.view["status"], "NEEDS_CLARIFICATION")
        self.assertIn("虚构专业", result.view["questions"][0])
        self.assertEqual(conn.execute.call_args.args[1], ("rel", ["虚构专业"]))
