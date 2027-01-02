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
    POLICY_GROUP_SCOPE_CLARIFICATION,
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

    def test_present_recorded_keeps_grounded_school_context(self):
        evidence_id = "evidence-r13-school"
        fact_bundle = ReportFactBundle(
            facts=(
                ReportOverviewFact(
                    fact_id=(
                        "candidate.policy.identity"
                    ),
                    text=(
                        "北京工业大学 203专业组"
                        "（院校代码 112002700）"
                    ),
                ),
                ReportOverviewFact(
                    fact_id=(
                        "policy.evidence."
                        "evidence-r13-school.source"
                    ),
                    text=(
                        "北京工业大学北京-都柏林国际学院"
                        "只录取有该学院专业志愿的考生；"
                        "该学院录取考生的外语单科高考成绩"
                        "不得低于110分（满分150分）。"
                    ),
                    evidence_ids=(evidence_id,),
                ),
            ),
            citations=(
                ReportExplanationCitationView(
                    evidence_id=evidence_id,
                    evidence_type="DOCUMENT",
                    label="北京工业大学2025年本科招生章程",
                    source_uri=(
                        "https://example.invalid/charter"
                    ),
                    section_path="第四章 录取 > 第十五条",
                    release_id="release-2025",
                    content_sha256="b" * 64,
                    excerpt=(
                        "北京工业大学北京-都柏林国际学院"
                        "只录取有该学院专业志愿的考生"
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
            question_text=(
                "我能不能报考北京工业大学 203 专业组？"
                "招生章程有哪些资格限制？"
            ),
        )
        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "能否报考需结合您的选科、体检、"
                        "外语单科成绩及是否填报该学院"
                        "专业志愿等条件判断。"
                    ),
                ),
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "北京工业大学北京-都柏林国际学院"
                        "只录取有该学院专业志愿的考生，"
                        "无该学院专业志愿者不予调剂；"
                        "该学院录取考生的外语单科"
                        "高考成绩不得低于110分"
                        "（满分150分）。"
                    ),
                ),
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "您询问的北京工业大学 203专业组"
                        "（院校代码 112002700）属于"
                        "北京工业大学北京-都柏林国际学院。"
                    ),
                ),
            ),
            limitations=(
                "未提供您的选科、体检、外语单科成绩"
                "及是否填报该学院专业志愿等信息，"
                "无法判断具体报考资格。",
            ),
            suggested_followups=(),
        )

        payload = PolicyAnswerPresenter().present_recorded(
            draft=draft,
            fact_bundle=fact_bundle,
            context=context,
        )

        self.assertIn(
            "北京工业大学 203专业组",
            payload["answer"],
        )
        self.assertIn(
            "北京工业大学北京-都柏林国际学院",
            payload["answer"],
        )
        self.assertIn(
            "外语单科",
            payload["answer"],
        )

    def test_group_scope_list_clarifies_scope_and_strips_locative(self):
        identity = "广州大学 108专业组（院校代码 442001400）"
        policy_fact_id = (
            "policy.evidence.evidence-r14-group.source"
        )
        policy_text = (
            "不招色盲的专业：美术学、环境设计。"
            "不招色盲色弱的专业：化学、生物科学。"
            "不招单色识别不全者的专业：人工智能、"
            "计算机科学与技术。"
        )
        fact_bundle = ReportFactBundle(
            facts=(
                ReportOverviewFact(
                    fact_id="candidate.policy.identity",
                    text=identity,
                ),
                ReportOverviewFact(
                    fact_id=policy_fact_id,
                    text=policy_text,
                    evidence_ids=(
                        "evidence-r14-group",
                    ),
                ),
            ),
            citations=(),
            forbidden_names=(),
        )
        context = PolicyAnswerRenderContext(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            question_text=(
                "广州大学 108 专业组里，色盲、色盲色弱"
                "和分不清单色分别不能报哪些专业？"
            ),
            policy_scope_kind="MAJOR_GROUP",
        )
        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        f"{identity}中，色盲、色盲色弱和"
                        "单色识别不全者分别不能报的"
                        "专业如下。"
                    ),
                ),
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=f"[[fact:{policy_fact_id}]]",
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )

        payload = PolicyAnswerPresenter().present_recorded(
            draft=draft,
            fact_bundle=fact_bundle,
            context=context,
        )
        lines = payload["answer"].splitlines()

        self.assertEqual(lines[0], identity)
        self.assertFalse(lines[1].startswith("中，"))
        self.assertTrue(
            lines[1].startswith("色盲、色盲色弱")
        )
        self.assertIn(
            POLICY_GROUP_SCOPE_CLARIFICATION,
            payload["answer"],
        )
        self.assertIn(
            POLICY_GROUP_SCOPE_CLARIFICATION,
            payload["limitations"],
        )

    def test_group_scope_clarifies_etc_major_limit_phrase(self):
        payload = PolicyAnswerPresenter().present_recorded(
            draft=ReportAnswerDraft(
                status="ANSWERED",
                blocks=(
                    ReportAnswerBlockDraft(
                        kind="SUMMARY",
                        text=(
                            "[[fact:candidate.policy.identity]]\n"
                            "[[fact:policy.evidence."
                            "evidence-r15-list.source]]"
                        ),
                    ),
                ),
                limitations=(),
                suggested_followups=(),
            ),
            fact_bundle=ReportFactBundle(
                facts=(
                    ReportOverviewFact(
                        fact_id="candidate.policy.identity",
                        text=(
                            "北京工业大学 203专业组"
                            "（院校代码 112002700）"
                        ),
                    ),
                    ReportOverviewFact(
                        fact_id=(
                            "policy.evidence."
                            "evidence-r15-list.source"
                        ),
                        text=(
                            "外语单科成绩不得低于110分。"
                            "土木工程、软件工程等专业色盲考生限报。"
                        ),
                        evidence_ids=("evidence-r15-list",),
                    ),
                ),
                citations=(),
                forbidden_names=(),
            ),
            context=PolicyAnswerRenderContext(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                question_text="北京工业大学 203专业组有哪些限制？",
                policy_scope_kind="MAJOR_GROUP",
            ),
        )

        self.assertIn(
            POLICY_GROUP_SCOPE_CLARIFICATION,
            payload["answer"],
        )


def asyncio_run(awaitable):
    import asyncio

    return asyncio.run(awaitable)


if __name__ == "__main__":
    unittest.main()
