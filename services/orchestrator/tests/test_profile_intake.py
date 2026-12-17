"""自然语言采集契约与降级的离线测试，不调用模型或业务数据库。"""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from app.run_lifecycle.intake import (
    IntakeRequest, IntakeUnavailable, default_fields, parse_intake,
    safe_profile, validate_response, validate_text,
)
from app.run_lifecycle.intake_state import issues_from_view, make_intake_issue
from app.run_lifecycle.models import RunLifecycleError


def output(
    patch=None,
    evidence=None,
    questions=None,
    unsupported=None,
    resolved_issues=None,
):
    resolved = resolved_issues or []
    return {"patch": patch or {}, "evidence": evidence or {},
            "questions": questions or [], "unsupported_requirements": unsupported or [],
            "resolved_issue_ids": [item["issue_id"] for item in resolved],
            "resolution_evidence": [item["evidence"] for item in resolved]}


class IntakeValidationTests(unittest.TestCase):
    def test_signed_semantic_set_has_no_fabricated_measurements(self):
        import hashlib
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[3] / "data/golden/profile-intake-hunan-2025-v0.1.0"
        cases_text = (root / "cases.json").read_text()
        dataset = json.loads(cases_text)
        manifest = json.loads((root / "manifest.json").read_text())
        self.assertEqual(dataset["dataset_version"], "profile-intake-hunan-2025-v0.1.0")
        self.assertEqual(dataset["owner_status"], "SIGNED_OFF")
        self.assertTrue(dataset["authoritative_quality"])
        self.assertFalse(dataset["quality_gate_applied"])
        self.assertEqual(dataset["field_assertion_mode"], "CONTAINS")
        self.assertEqual(dataset["budget"], {
            "provider_attempt_limit": 30,
            "cost_limit_cny": 10,
            "cny_per_usd": 7.7,
            "cost_limit_micro_usd": 1290000,
        })
        self.assertEqual(
            manifest["dataset_sha256"],
            hashlib.sha256(cases_text.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertTrue(manifest["immutable"])
        record = dataset["record_template"]
        self.assertEqual(record["status"], "NOT_RUN")
        for metric in ("field_error_count", "clarification_rounds", "completed_after_explicit_confirmation", "cost_micro_usd", "latency_ms"):
            self.assertIsNone(record[metric])
        cases = dataset["cases"]
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual(len(cases), 20)
        self.assertEqual(sum(len(case["turns"]) for case in cases), 26)
        self.assertEqual(manifest["case_count"], 20)
        self.assertEqual(manifest["turn_count"], 26)
        for case in cases:
            for turn in case["turns"]:
                validate_text(turn["text"])
                self.assertIn(turn["expected"]["gate"], {"PROFILE_CONFIRM", "INTAKE_ASK", "BLOCKED", "FORM_REQUIRED"})
                if case["scenario"] in {"sensitive_health", "sensitive_identifier", "secret_input", "budget_exhausted"}:
                    self.assertEqual(turn["expected"]["provider_attempt_count"], 0)
        pending = next(case for case in cases if case["id"] == "PI-05")
        self.assertTrue(
            pending["turns"][1]["expected"]["same_issue_id_as_previous"]
        )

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

    def test_explicit_category_and_score_fill_model_omissions(self):
        text = "湖北物理类 580 分，物化生，保证录取"
        result = validate_response(
            output(
                {"subjects": ["物理", "化学", "生物"]},
                {"subjects": "物化生"},
                unsupported=["保证录取"],
            ),
            text,
        )
        self.assertEqual(result.patch["category"]["value"], "物理类")
        self.assertEqual(result.patch["province"]["value"], "湖北")
        self.assertEqual(result.patch["score"]["value"], 580)
        self.assertEqual(
            result.view["evidence"],
            {
                "subjects": "物化生",
                "category": "物理类",
                "province": "湖北",
                "score": "580 分",
            },
        )

    def test_explicit_fill_does_not_override_model_conflicts(self):
        result = validate_response(
            output(
                {
                    "category": "历史类",
                    "score": 590,
                    "subjects": ["物理", "化学", "生物"],
                },
                {
                    "category": "历史类",
                    "score": "590 分",
                    "subjects": "物化生",
                },
            ),
            "历史类和物理类有冲突，物化生，按 590 分处理",
        )
        self.assertEqual(result.patch["category"]["value"], "历史类")
        self.assertEqual(result.patch["score"]["value"], 590)

    def test_ambiguity_and_unsupported_requirements_block_confirmation(self):
        result = validate_response(output(questions=["计算机具体指哪个完整专业？"],
                                          unsupported=["学费不超过一万元"]),
                                   "喜欢计算机，学费不超过一万元")
        self.assertEqual(result.view["status"], "NEEDS_CLARIFICATION")
        self.assertEqual(result.patch, {})
        self.assertEqual(len(result.view["issues"]), 2)

    def test_unresolved_issues_survive_a_later_unrelated_turn(self):
        question = make_intake_issue("QUESTION", "计算机具体指哪个完整专业？")
        unsupported = make_intake_issue(
            "UNSUPPORTED_REQUIREMENT",
            "学费不超过一万元",
        )
        result = validate_response(
            output({"score": 590}, {"score": "590"}),
            "改为 590 分",
            (question, unsupported),
        )
        self.assertEqual(result.view["status"], "NEEDS_CLARIFICATION")
        self.assertEqual(result.view["questions"], [question.text])
        self.assertEqual(
            result.view["unsupported_requirements"],
            [unsupported.text],
        )
        self.assertEqual(
            {item["issue_id"] for item in result.view["issues"]},
            {question.issue_id, unsupported.issue_id},
        )

    def test_issue_resolution_requires_known_id_and_verbatim_evidence(self):
        issue = make_intake_issue("QUESTION", "计算机具体指哪个完整专业？")
        resolved = validate_response(
            output(
                {"major_interests": ["计算机科学与技术"]},
                {"major_interests": "计算机科学与技术"},
                resolved_issues=[{
                    "issue_id": issue.issue_id,
                    "evidence": "计算机科学与技术",
                }],
            ),
            "选计算机科学与技术",
            (issue,),
        )
        self.assertEqual(resolved.view["status"], "PARSED")
        self.assertEqual(resolved.view["issues"], [])
        with self.assertRaises(IntakeUnavailable):
            validate_response(
                output(resolved_issues=[{
                    "issue_id": "intake-00000000000000000000",
                    "evidence": "随便",
                }]),
                "随便",
                (issue,),
            )

    def test_legacy_issue_snapshot_is_reconstructed_with_stable_ids(self):
        view = {
            "questions": ["请确认分数"],
            "unsupported_requirements": ["学费上限"],
        }
        first = issues_from_view(view)
        second = issues_from_view(view)
        self.assertEqual(first, second)
        self.assertEqual(
            [(issue.kind, issue.text) for issue in first],
            [
                ("QUESTION", "请确认分数"),
                ("UNSUPPORTED_REQUIREMENT", "学费上限"),
            ],
        )

    def test_legacy_form_required_prompt_is_not_reclassified_as_an_issue(self):
        self.assertEqual(
            issues_from_view({
                "status": "FORM_REQUIRED",
                "questions": ["自然语言解析未完成，请使用结构化表单。"],
                "unsupported_requirements": [],
            }),
            (),
        )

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
        self.assertEqual(
            set(safe_profile(fields)),
            {"application_year", "batch", "risk_appetite", "score"},
        )

    def test_invalid_text_rejected_before_acceptance(self):
        for text in ("", "  ", "a" * 2001, None):
            with self.assertRaises(RunLifecycleError):
                validate_text(text)


class IntakeAdapterTests(unittest.IsolatedAsyncioTestCase):
    def request(self, text="580 分", pending_issues=()):
        return IntakeRequest(
            "p", "s", "r", "rel", "call", text, default_fields(),
            pending_issues,
        )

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

    async def test_form_fallback_preserves_existing_unresolved_issues(self):
        issue = make_intake_issue("UNSUPPORTED_REQUIREMENT", "学费不超过一万元")
        result = await parse_intake(
            None,
            None,
            self.request("改为 590 分", (issue,)),
        )
        self.assertEqual(result.view["status"], "FORM_REQUIRED")
        self.assertEqual(result.view["unsupported_requirements"], [issue.text])
        self.assertEqual(result.view["issues"][0]["issue_id"], issue.issue_id)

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
                                (make_intake_issue("QUESTION", "请确认分数"),))
        result = await parser.parse(request)
        self.assertEqual(result["patch"]["score"], 580)
        sent = stub.Chat.call_args.args[0]
        self.assertEqual(sent.role, "profile")
        self.assertEqual((sent.run_id, sent.session_id, sent.release_id), ("r", "s", "rel"))
        self.assertEqual(sent.logical_call_id, request.logical_call_id)
        self.assertEqual(sent.data_class, llmgw_pb2.PRINCIPAL_DATA)
        self.assertEqual(json.loads(sent.json_schema), response_schema())
        self.assertNotIn("physical_exam", sent.prompt_variables["profile"])
        self.assertEqual(
            json.loads(sent.prompt_variables["pending_issues"])[0]["text"],
            "请确认分数",
        )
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
        request = self.request("580 分，只看虚构专业")
        request.fields["category"] = {
            "state": "PROVIDED",
            "source": "USER_TEXT",
            "value": "物理类",
        }
        result = await parse_intake(conn, parser, request)
        self.assertEqual(result.patch["score"]["value"], 580)
        self.assertNotIn("preferences.required_major_names", result.patch)
        self.assertEqual(result.view["status"], "NEEDS_CLARIFICATION")
        self.assertIn("虚构专业", result.view["questions"][0])
        self.assertEqual(
            conn.execute.call_args.args[1],
            (2025, None, "物理类", "本科批", ["虚构专业"]),
        )


class IntakeWireTests(unittest.TestCase):
    def test_typed_issue_identity_is_exposed_on_interrupt(self):
        from api.orchestrator.v1 import orchestrator_pb2
        from app.run_lifecycle.wire import populate_interrupt

        issue = make_intake_issue("UNSUPPORTED_REQUIREMENT", "学费不超过一万元")
        target = orchestrator_pb2.InterruptView()
        populate_interrupt(
            target,
            interrupt_id="interrupt",
            kind="INTAKE_ASK",
            state="OPEN",
            question_key="profile.intake.clarify",
            payload_version=1,
            payload={
                "intake_parse": {
                    "status": "NEEDS_CLARIFICATION",
                    "questions": [],
                    "unsupported_requirements": [issue.text],
                    "evidence": {},
                    "issues": [{
                        "issue_id": issue.issue_id,
                        "kind": issue.kind,
                        "text": issue.text,
                    }],
                },
            },
        )
        self.assertEqual(target.intake_parse.issues[0].issue_id, issue.issue_id)
        self.assertEqual(
            target.intake_parse.issues[0].kind,
            "UNSUPPORTED_REQUIREMENT",
        )
