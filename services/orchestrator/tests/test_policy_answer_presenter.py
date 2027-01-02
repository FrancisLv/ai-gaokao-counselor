from __future__ import annotations

import unittest
from uuid import uuid4

from app.run_lifecycle.major_catalog import (
    MajorCatalogSnapshot,
)
from app.run_lifecycle.models import (
    ReportExplanationCitationView,
)
from app.run_lifecycle.policy_answer_presenter import (
    PolicyAnswerPresenter,
    PolicyAnswerRenderContext,
)
from app.run_lifecycle.report_explain_agent import (
    ReportAnswerBlockDraft,
    ReportAnswerDraft,
    ReportAnswerRequest,
    ReportExplainRejected,
    ReportFactBundle,
    ReportOverviewFact,
    _POLICY_CHARTER_SCOPE_LIMITATION,
)


def _presenter_inputs():
    evidence_id = "evidence-policy-1"
    identity = "北京工业大学 203专业组（院校代码 112002700）"
    fact_bundle = ReportFactBundle(
        facts=(
            ReportOverviewFact(
                fact_id="candidate.policy.identity",
                text=identity,
            ),
            ReportOverviewFact(
                fact_id="policy.evidence.evidence-policy-1.source",
                text=(
                    "外语单科成绩不得低于110分。"
                    "建议色盲考生慎重填报视觉传达设计、"
                    "环境设计等专业。"
                ),
                evidence_ids=(evidence_id,),
            ),
        ),
        citations=(
            ReportExplanationCitationView(
                evidence_id=evidence_id,
                evidence_type="DOCUMENT",
                label="北京工业大学2025年本科招生章程",
                source_uri="https://example.invalid/charter",
                section_path="第四章 录取 > 第十五条",
                release_id="release-2025",
                content_sha256="a" * 64,
                excerpt=(
                    "外语单科成绩不得低于110分。"
                    "建议色盲考生慎重填报视觉传达设计、"
                    "环境设计等专业。"
                ),
                applicable_candidate_refs=(),
                applicable_candidate_labels=(),
            ),
        ),
        forbidden_names=(),
    )
    context = PolicyAnswerRenderContext(
        result_version=uuid4(),
        parent_result_version=uuid4(),
        question_text="北京工业大学203专业组有哪些资格限制？",
        major_catalog=MajorCatalogSnapshot(
            catalog_version="cn-undergraduate-2025-full-v1",
            application_year=2025,
            major_names=(
                "动画",
                "环境设计",
                "视觉传达设计",
            ),
        ),
    )
    return fact_bundle, context, identity


class PolicyAnswerPresenterTests(unittest.TestCase):
    def test_present_unifies_identity_boundary_and_citations(self):
        fact_bundle, context, identity = _presenter_inputs()
        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "[[fact:candidate.policy.identity]]"
                        "的资格限制如下："
                    ),
                ),
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "[[fact:policy.evidence."
                        "evidence-policy-1.source]]"
                    ),
                ),
            ),
            limitations=(
                _POLICY_CHARTER_SCOPE_LIMITATION,
            ),
            suggested_followups=(),
        )

        payload = PolicyAnswerPresenter().present(
            draft=draft,
            fact_bundle=fact_bundle,
            context=context,
        )

        self.assertEqual(payload["status"], "ANSWERED")
        self.assertEqual(
            payload["blocks"][0]["text"],
            identity,
        )
        self.assertIn(
            "外语单科成绩不得低于110分",
            payload["answer"],
        )
        self.assertIn(
            "视觉传达设计、环境设计等专业",
            payload["answer"],
        )
        self.assertEqual(
            payload["answer"].count(
                _POLICY_CHARTER_SCOPE_LIMITATION
            ),
            1,
        )
        self.assertIn(
            "evidence-policy-1",
            {
                citation["evidence_id"]
                for citation in payload["citations"]
            },
        )

    def test_present_rejects_ungrounded_catalog_major(self):
        fact_bundle, context, _identity = _presenter_inputs()
        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "[[fact:candidate.policy.identity]]："
                        "动画专业也建议慎重填报。"
                    ),
                ),
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "[[fact:policy.evidence."
                        "evidence-policy-1.source]]"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )

        with self.assertRaises(ReportExplainRejected) as raised:
            PolicyAnswerPresenter().present(
                draft=draft,
                fact_bundle=fact_bundle,
                context=context,
            )

        self.assertEqual(
            raised.exception.reason,
            "MODEL_OUTPUT_POLICY_SCOPE_EXPANSION",
        )

    def test_answer_interface_binds_grounded_digits_without_retry(self):
        fact_bundle, context, identity = _presenter_inputs()

        class Model:
            def __init__(self):
                self.answer_calls = 0

            async def answer(self, request):
                self.answer_calls += 1
                return ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.policy.identity]]："
                                "外语单科成绩不得低于110分。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                )

        model = Model()
        result = asyncio_run(
            PolicyAnswerPresenter().answer(
                model=model,
                request=ReportAnswerRequest(
                    principal_id="principal",
                    session_id=str(uuid4()),
                    run_id=str(uuid4()),
                    release_id="release-2025",
                    parent_result_version="",
                    question=context.question_text,
                    facts_json=fact_bundle.facts_json(),
                    conversation_context_json="{}",
                ),
                fact_bundle=fact_bundle,
                context=context,
            )
        )

        self.assertEqual(result.failure_reason, "")
        self.assertEqual(model.answer_calls, 1)
        self.assertIsNotNone(result.payload)
        self.assertEqual(
            result.payload["blocks"][0]["text"],
            identity,
        )


def asyncio_run(awaitable):
    import asyncio

    return asyncio.run(awaitable)


if __name__ == "__main__":
    unittest.main()
