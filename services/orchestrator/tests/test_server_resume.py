"""Orchestrator ResumeRun protobuf 到领域答案的转换。"""

from __future__ import annotations

from unittest import IsolatedAsyncioTestCase
from uuid import UUID

from api.orchestrator.v1 import orchestrator_pb2 as pb


class _Context:
    @staticmethod
    def invocation_metadata():
        return (("x-principal-id", "principal-test"),)


class _Lifecycle:
    def __init__(self) -> None:
        self.command = None
        self.handoff_command = None
        self.submit_command = None

    async def SubmitRun(self, command):
        from app.run_lifecycle import RunReceipt

        self.submit_command = command
        return RunReceipt(
            accepted=True,
            reason=None,
            run_id=UUID(
                "00000000-0000-0000-0000-000000000001"
            ),
            session_id=UUID(
                "00000000-0000-0000-0000-000000000002"
            ),
            state="QUEUED",
            stage="INTAKE",
            state_version=1,
            first_event_seq=1,
        )

    async def ResumeRun(self, command):
        from app.run_lifecycle import RunReceipt

        self.command = command
        return RunReceipt(
            accepted=True,
            reason=None,
            run_id=command.run_id,
            session_id=UUID("00000000-0000-0000-0000-000000000002"),
            state="QUEUED",
            stage="ELIGIBILITY_BACKFILL",
            state_version=command.expected_state_version + 1,
            first_event_seq=1,
        )

    async def ConfirmRunHandoff(self, command):
        from app.run_lifecycle import RunHandoffConfirmation

        self.handoff_command = command
        return RunHandoffConfirmation(
            handoff_id=command.handoff_id,
            session_id=UUID(
                "00000000-0000-0000-0000-000000000002"
            ),
            run_id=UUID("00000000-0000-0000-0000-000000000005"),
            task_kind="REVISE_PLAN",
            status="QUEUED",
            replayed=False,
        )


class ResumeRunConversionTests(IsolatedAsyncioTestCase):
    def test_report_explanation_transport_omits_audit_evidence(self):
        from datetime import datetime, timezone

        from app.run_lifecycle.models import (
            ReportExplanationActionView,
            ReportExplanationBlockView,
            ReportExplanationCitationView,
            ReportExplanationView,
        )
        from app.server import OrchestratorServicer

        view = ReportExplanationView(
            result_version=UUID(
                "00000000-0000-0000-0000-000000000010"
            ),
            parent_result_version=UUID(
                "00000000-0000-0000-0000-000000000011"
            ),
            status="ANSWERED",
            blocks=(
                ReportExplanationBlockView(
                    kind="POLICY_EXPLANATION",
                    text="北京工业大学 203专业组的策略分档：稳。",
                    fact_refs=("candidate.5001.203.tier_conclusion",),
                    evidence_ids=("evidence:candidate:5001:probability",),
                    answer_mode="DETERMINISTIC",
                ),
            ),
            candidate_refs=("candidate:5001|（203）",),
            fact_refs=("candidate.5001.203.tier_conclusion",),
            citations=(
                ReportExplanationCitationView(
                    evidence_id="evidence:candidate:5001:probability",
                    evidence_type="DERIVED",
                    label="北京工业大学 203专业组历史估计概率为 0.99。",
                    source_uri="",
                    section_path="candidate:5001|（203）:probability",
                    release_id="rel_vp_test",
                    content_sha256="a" * 64,
                ),
            ),
            limitations=(),
            suggested_followups=(),
            suggested_actions=(
                ReportExplanationActionView(
                    kind="HANDOFF_REVISE_PLAN",
                    label="确认调整方案",
                    handoff_id=(
                        "00000000-0000-0000-0000-000000000012"
                    ),
                    expires_at=datetime(
                        2027,
                        1,
                        1,
                        tzinfo=timezone.utc,
                    ),
                ),
            ),
            degraded=False,
            degradation_reason="",
            answer="北京工业大学 203专业组的策略分档：稳。",
            effective_mode="MIXED_READONLY",
            schema_version="readonly-inquiry-answer-v1",
        )

        message = OrchestratorServicer._report_explanation_message(view)

        self.assertEqual(message.answer, view.answer)
        self.assertEqual(
            message.effective_mode,
            "MIXED_READONLY",
        )
        self.assertEqual(
            message.schema_version,
            "readonly-inquiry-answer-v1",
        )
        self.assertEqual(
            list(message.candidate_refs),
            ["candidate:5001|（203）"],
        )
        self.assertEqual(len(message.blocks), 1)
        self.assertEqual(message.blocks[0].text, view.blocks[0].text)
        self.assertEqual(
            message.blocks[0].answer_mode,
            "DETERMINISTIC",
        )
        self.assertEqual(len(message.fact_refs), 0)
        self.assertEqual(len(message.blocks[0].fact_refs), 0)
        self.assertEqual(len(message.blocks[0].evidence_ids), 0)
        self.assertEqual(len(message.citations), 0)
        self.assertEqual(
            message.suggested_actions[0].kind,
            "HANDOFF_REVISE_PLAN",
        )
        self.assertEqual(
            message.suggested_actions[0].handoff_id,
            "00000000-0000-0000-0000-000000000012",
        )
        self.assertEqual(
            message.suggested_actions[0].expires_at.ToDatetime().year,
            2027,
        )

    def test_policy_answer_transport_preserves_answer_mode(self):
        from app.run_lifecycle.models import (
            PolicyAnswerView,
            ReportExplanationBlockView,
        )
        from app.server import OrchestratorServicer

        view = PolicyAnswerView(
            result_version=UUID(
                "00000000-0000-0000-0000-000000000020"
            ),
            run_id=UUID(
                "00000000-0000-0000-0000-000000000021"
            ),
            effective_mode="POLICY_QA",
            schema_version="readonly-inquiry-answer-v1",
            status="ANSWERED",
            blocks=(
                ReportExplanationBlockView(
                    kind="POLICY_EXPLANATION",
                    text="色弱考生不得报考医学类专业。",
                ),
            ),
            candidate_refs=(),
            limitations=(),
            suggested_followups=(),
            suggested_actions=(),
            degraded=False,
            degradation_reason="",
            answer="色弱考生不得报考医学类专业。",
            answer_mode="DETERMINISTIC",
        )

        message = OrchestratorServicer._policy_answer_message(view)

        self.assertEqual(message.answer_mode, "DETERMINISTIC")

    async def test_answer_fields_are_converted_from_the_nested_map(self):
        from app.server import OrchestratorServicer

        lifecycle = _Lifecycle()
        servicer = OrchestratorServicer(lifecycle=lifecycle)
        request = pb.ResumeRunRequest(
            run_id="00000000-0000-0000-0000-000000000001",
            interrupt_id="00000000-0000-0000-0000-000000000003",
            expected_state_version=4,
            profile_version="00000000-0000-0000-0000-000000000004",
            idempotency_key="answer-fields",
            answer_fields=pb.AnswerFields(
                fields={
                    "single_subject_scores.英语": pb.ProfileFieldView(
                        state="PROVIDED",
                        source="USER_FORM",
                        int_value=120,
                    )
                }
            ),
        )

        reply = await servicer.ResumeRun(request, _Context())

        self.assertTrue(reply.accepted)
        self.assertEqual(
            lifecycle.command.answer.fields,
            {
                "single_subject_scores.英语": {
                    "state": "PROVIDED",
                    "source": "USER_FORM",
                    "value": 120,
                }
            },
        )

    async def test_confirm_handoff_transports_principal_and_receipt(self):
        from app.server import OrchestratorServicer

        lifecycle = _Lifecycle()
        servicer = OrchestratorServicer(lifecycle=lifecycle)
        request = pb.ConfirmRunHandoffRequest(
            handoff_id="00000000-0000-0000-0000-000000000012",
            idempotency_key="handoff-confirm-149",
        )

        reply = await servicer.ConfirmRunHandoff(
            request,
            _Context(),
        )

        self.assertEqual(
            lifecycle.handoff_command.principal_id,
            "principal-test",
        )
        self.assertEqual(
            str(lifecycle.handoff_command.handoff_id),
            request.handoff_id,
        )
        self.assertEqual(
            lifecycle.handoff_command.idempotency_key,
            "handoff-confirm-149",
        )
        self.assertEqual(reply.handoff_id, request.handoff_id)
        self.assertEqual(reply.task_kind, "REVISE_PLAN")
        self.assertEqual(reply.status, "QUEUED")
        self.assertFalse(reply.replayed)

    async def test_submit_run_transports_account_exam_context(self):
        from app.server import OrchestratorServicer

        lifecycle = _Lifecycle()
        servicer = OrchestratorServicer(lifecycle=lifecycle)
        request = pb.SubmitRunRequest(
            task_kind=pb.GENERATE_PLAN,
            natural_language_input=pb.NaturalLanguageInput(
                text="我是湖南考生，612 分"
            ),
            account_exam_context=pb.AccountExamContext(
                application_year=2025,
                subjects=["物理", "化学", "生物"],
            ),
            idempotency_key="account-context-transport",
        )

        await servicer.SubmitRun(request, _Context())

        context = lifecycle.submit_command.account_exam_context
        self.assertIsNotNone(context)
        self.assertEqual(context.application_year, 2025)
        self.assertEqual(
            context.subjects,
            ("物理", "化学", "生物"),
        )

    def test_eligibility_result_transport_preserves_target_actions(self):
        from app.run_lifecycle.models import (
            EligibilityResultView,
            ReportExplanationActionView,
        )
        from app.server import OrchestratorServicer

        view = EligibilityResultView(
            result_version=UUID(
                "00000000-0000-0000-0000-000000000030"
            ),
            run_id=UUID(
                "00000000-0000-0000-0000-000000000031"
            ),
            status="NO_FORMAL_REPORT",
            answer="仅核验该专业组，不代表正式报告候选结论。",
            qualification_results=(
                {
                    "candidate_ref": "candidate:1001|203",
                    "university_code": "1001",
                    "university_id": 1001,
                    "university_name": "北京工业大学",
                    "major_group": "203",
                    "school_id": "school-1001",
                    "status": "FAIL",
                    "reason_details": [
                        "按当前填写信息，不满足该专业组的硬性资格要求"
                    ],
                    "recommended": False,
                    "pending_target": True,
                },
            ),
            suggested_actions=(
                ReportExplanationActionView(
                    kind="HANDOFF_ELIGIBILITY_CHECK",
                    label="查看资格要求",
                    action_target="VIEW_ELIGIBILITY_REQUIREMENTS",
                    target_university_code="1001",
                    target_university_name="北京工业大学",
                    target_major_group="203",
                    target_school_id="school-1001",
                ),
            ),
            schema_version="formal-eligibility-result-v1",
        )

        message = (
            OrchestratorServicer._eligibility_result_message(view)
        )

        self.assertEqual(message.status, "NO_FORMAL_REPORT")
        self.assertEqual(
            message.qualification_results[0].university_code,
            "1001",
        )
        self.assertEqual(
            message.qualification_results[0].major_group,
            "203",
        )
        self.assertTrue(
            message.qualification_results[0].pending_target
        )
        self.assertEqual(
            list(message.qualification_results[0].reason_details),
            ["按当前填写信息，不满足该专业组的硬性资格要求"],
        )
        action = message.suggested_actions[0]
        self.assertEqual(
            action.action_target,
            "VIEW_ELIGIBILITY_REQUIREMENTS",
        )
        self.assertEqual(
            action.target_university_name,
            "北京工业大学",
        )
        self.assertEqual(action.target_major_group, "203")
