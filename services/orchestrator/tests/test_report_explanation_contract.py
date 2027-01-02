"""报告解释结果的结构化状态和旧文本兼容投影。"""
from __future__ import annotations

import asyncio
import copy
from datetime import date
import json
from pathlib import Path
import unittest
from uuid import uuid4


def _load_v024_parent_payload() -> dict:
    root = Path(__file__).resolve().parents[3]
    return copy.deepcopy(
        json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.4"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
    )


def _load_v024_payload_with_bju_102_and_203() -> dict:
    payload = _load_v024_parent_payload()
    sections = payload["report"]["sections"]
    bju_203 = next(
        section
        for section in sections
        if section.get("section_key")
        == "candidate:5001|（203）"
    )
    bju_102 = copy.deepcopy(bju_203)
    bju_102["section_key"] = "candidate:5001|（102）"
    bju_102["title"] = "2. 北京工业大学 （102）专业组"
    bju_102["body"] = (
        "院校：北京工业大学 （102）专业组，院校代码 5001。"
        "历史估计概率约 51%，策略分档：稳。"
    )
    bju_102["major_group"] = "（102）"
    bju_102["historical_estimation_probability"] = 0.51
    bju_102["probability"] = 0.51
    bju_102["strategy_tier_basis"][
        "historical_estimation_probability"
    ] = 0.51
    bju_102["probability_basis"]["raw_probability"] = 0.51
    sections.insert(sections.index(bju_203), bju_102)
    return payload


def _load_v025_parent_payload() -> dict:
    root = Path(__file__).resolve().parents[3]
    return copy.deepcopy(
        json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.5-draft"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
    )


def _load_v026_bound_parent_payload() -> dict:
    root = Path(__file__).resolve().parents[3]
    return copy.deepcopy(
        json.loads(
            (
                root
                / "data"
                / "golden"
                / (
                    "report-explain-hunan-2025-v0.2.6-"
                    "rel_vp_844b0bc4a4f485e3f4f9d2b3"
                )
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
    )


def _load_v025_eligibility_artifact() -> dict:
    root = Path(__file__).resolve().parents[3]
    return copy.deepcopy(
        json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.5-draft"
                / "fixtures"
                / "eligibility-artifact.json"
            ).read_text(encoding="utf-8")
        )
    )


_BJU_ARTICLE_15_EXCERPT = (
    "【第四章 录取】\n"
    "专业录取的特殊要求和限制条件\n"
    "1.北京工业大学北京-都柏林国际学院只录取有该学院专业志愿的"
    "考生，无该学院专业志愿者不予调剂；该学院录取考生的外语单科"
    "高考成绩不得低于110分（满分150分）。\n"
    "2.录取的体检标准执行国家相关体检工作指导意见。根据专业（类）"
    "特点，土木工程、土木类、智能建造、建筑环境与能源应用工程"
    "（建环和信计双学士学位）、材料类、交通运输类、生物医学工程、"
    "生物技术、计算机科学与技术、信息安全、物联网工程等专业色盲"
    "考生限报，建筑学、城乡规划、工业设计、环境科学与工程类、"
    "新能源科学与工程 (新能源和环科双学士学位)、应用化学、化学生物学、"
    "生物医学工程（化生医工交叉双学士学位）、设计学类、美术学类等"
    "专业色盲、色弱考生限报。\n"
    "3.英语专业只招收英语考生，其它专业不限考生语种，入学后公共"
    "外语只开设英语。\n"
    "4.在京招生的“外培计划”专业，外语单科成绩不得低于120分"
    "（满分150分）。"
)

# 这些模型恢复用例需要真实经过 planner；使用明确要求解释机制的复杂问法，
# 避免被 ADR-0140 的“直接单政策事实”确定性短路正确绕过。
_COMPLEX_BOUND_POLICY_QUESTION = (
    "为什么北京工业大学 203专业组的资格限制是这些要求？"
)


def _explain_payload(
    payload: dict,
    question: str,
    *,
    model=None,
    contract: str = "report-explain-v3",
) -> dict:
    from app.run_lifecycle.report_explain_agent import (
        ReportExplanationAgent,
    )

    result = asyncio.run(
        ReportExplanationAgent(model).explain(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            principal_id="principal",
            session_id=uuid4(),
            run_id=uuid4(),
            release_id=payload["release_id"],
            question=question,
            parent_payload=payload,
            scope={
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
            report_explain_contract_version=contract,
        )
    )
    return result.payload


class _ScriptedModel:
    def __init__(self, *, plans=(), answers=()):
        self._plans = list(plans)
        self._answers = list(answers)
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        return self._plans.pop(0)

    async def answer(self, request):
        self.answer_requests.append(request)
        return self._answers.pop(0)


class ReportExplanationContractTests(unittest.TestCase):
    def test_policy_answer_allows_negated_classification_and_third_person_rule(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-advisory-negation",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲、色弱考生建议慎重填报"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "这不是硬性资格要求，而是资格风险提醒："
                                "[[fact:policy.evidence."
                                "evidence-advisory-negation.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertFalse(outcome.payload["degraded"])
        self.assertIn("资格风险提醒", outcome.payload["answer"])
        policy_traces = [
            trace
            for trace in outcome.tool_trace
            if trace.tool_name == "search_bound_policy"
        ]
        self.assertEqual(len(policy_traces), 1)
        self.assertEqual(
            policy_traces[0].decision_round,
            0,
        )
        self.assertEqual(
            policy_traces[0].query_origin,
            "DETERMINISTIC_BOUND",
        )
        self.assertIn(
            "evidence-advisory-negation",
            model.plan_requests[0].tool_results_json,
        )
        self.assertIn(
            "search_bound_policy",
            model.plan_requests[0].previous_tool_calls_json,
        )

        no_hard_model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "该专业组没有硬性资格限制，"
                                "只有资格风险提醒："
                                "[[fact:policy.evidence."
                                "evidence-advisory-negation.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        no_hard_outcome = asyncio.run(
            ReportExplanationAgent(
                no_hard_model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        self.assertEqual(no_hard_outcome.payload["status"], "ANSWERED")
        self.assertFalse(no_hard_outcome.payload["degraded"])
        self.assertIn("没有硬性资格限制", no_hard_outcome.payload["answer"])

        class HardRetriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-hard-third-person",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不能报考"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        hard_model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "该条款规定色盲考生不能报考"
                                "计算机科学与技术专业："
                                "[[fact:policy.evidence."
                                "evidence-hard-third-person.source]]"
                            ),
                        ),
                    ),
                    limitations=(
                        "以上仅说明招生章程要求，不代表判断你是否符合"
                        "报考条件；最终以学校和招生考试机构的正式审核"
                        "结果为准，也不构成录取保证。",
                    ),
                    suggested_followups=(),
                ),
            ),
        )
        hard_outcome = asyncio.run(
            ReportExplanationAgent(
                hard_model,
                policy_retriever=HardRetriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        self.assertEqual(hard_outcome.payload["status"], "ANSWERED")
        self.assertFalse(hard_outcome.payload["degraded"])
        self.assertIn("色盲考生不能报考", hard_outcome.payload["answer"])
        self.assertIn(
            "不代表判断你是否符合报考条件",
            hard_outcome.payload["answer"],
        )
        self.assertEqual(
            hard_outcome.payload["answer"].count(
                "不代表判断你是否符合报考条件"
            ),
            1,
        )
        self.assertEqual(
            hard_outcome.payload["limitations"].count(
                "以上仅说明招生章程要求，不代表判断你是否符合"
                "报考条件；最终以学校和招生考试机构的正式审核"
                "结果为准，也不构成录取保证。"
            ),
            1,
        )

    def test_mixed_precheck_blocks_repeated_policy_search(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        candidate = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        candidate["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.calls = 0

            async def retrieve(self, query):
                self.calls += 1
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-bound-once",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不得录取到"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        retriever = Retriever()
        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="search_bound_policy",
                            arguments={
                                "query_text": "请再次检索招生章程",
                            },
                        ),
                    ),
                ),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "[[fact:policy.evidence."
                                "evidence-bound-once.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )

        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=retriever,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=_COMPLEX_BOUND_POLICY_QUESTION,
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        returned = [
            trace
            for trace in outcome.tool_trace
            if (
                trace.tool_name == "search_bound_policy"
                and trace.status != "REJECTED"
            )
        ]
        self.assertEqual(len(returned), 1)
        self.assertEqual(retriever.calls, 1)
        self.assertTrue(
            any(
                trace.tool_name == "search_bound_policy"
                and trace.error_code == "DUPLICATE_TOOL_CALL"
                for trace in outcome.tool_trace
            )
        )

    def test_satisfied_policy_presearch_only_drops_one_bound_call(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportToolCall,
            ReportToolPlan,
            _strip_satisfied_policy_search_call,
        )

        candidate = ReportToolCall(
            name="get_candidate_explanation_bundle",
            arguments={
                "candidate_ref": "candidate:5001|（203）",
            },
        )
        policy = ReportToolCall(
            name="search_bound_policy",
            arguments={
                "query_text": "请再次检索招生章程",
            },
        )
        second_policy = ReportToolCall(
            name="search_bound_policy",
            arguments={
                "query_text": "再检索一次",
            },
        )
        invalid = ReportToolCall(
            name="search_bound_policy",
            arguments={
                "query_text": "重复",
                "unexpected": True,
            },
        )
        plan = ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(candidate, policy, second_policy, invalid),
        )

        normalized, ignored = (
            _strip_satisfied_policy_search_call(
                plan,
                policy_presearch_completed=True,
            )
        )
        self.assertEqual(ignored, (policy,))
        self.assertEqual(normalized.action, "CALL_TOOL")
        self.assertEqual(
            normalized.tool_calls,
            (candidate, second_policy, invalid),
        )

        unchanged, ignored_without_presearch = (
            _strip_satisfied_policy_search_call(
                plan,
                policy_presearch_completed=False,
            )
        )
        self.assertEqual(unchanged, plan)
        self.assertEqual(ignored_without_presearch, ())

        ready, only_ignored = (
            _strip_satisfied_policy_search_call(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(policy,),
                ),
                policy_presearch_completed=True,
            )
        )
        self.assertEqual(only_ignored, (policy,))
        self.assertEqual(ready.action, "READY_TO_ANSWER")
        self.assertEqual(ready.tool_calls, ())

    def test_bound_policy_repeat_keeps_other_calls_and_second_round(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key")
            == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.calls = 0

            async def retrieve(self, query):
                self.calls += 1
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-bound-repeat",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不得录取到"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        retriever = Retriever()
        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:5001|（203）",
                            },
                        ),
                        ReportToolCall(
                            name="search_bound_policy",
                            arguments={
                                "query_text": "请再次检索招生章程",
                            },
                        ),
                    ),
                ),
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_evidence_detail",
                            arguments={
                                "evidence_ids": [
                                    "evidence-bound-repeat",
                                ],
                            },
                        ),
                    ),
                ),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "[[fact:policy.evidence."
                                "evidence-bound-repeat.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )

        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=retriever,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=_COMPLEX_BOUND_POLICY_QUESTION,
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(retriever.calls, 1)
        self.assertTrue(
            any(
                trace.tool_name == "search_bound_policy"
                and trace.error_code == "DUPLICATE_TOOL_CALL"
                for trace in outcome.tool_trace
            )
        )

    def test_policy_answer_uses_user_facing_boundary_language(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-user-facing-boundary",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "只录取有该学院专业志愿的考生。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertIn("在招生章程中的相关要求如下：", answer)
        self.assertIn(
            "以上仅说明招生章程要求，不代表判断你是否符合报考条件；"
            "最终以学校和招生考试机构的正式审核结果为准，"
            "也不构成录取保证。",
            answer,
        )
        for internal_term in (
            "当前绑定版本",
            "父报告",
            "冻结",
            "政策快照",
        ):
            self.assertNotIn(internal_term, answer)

    def test_policy_model_internal_terms_fall_back_to_user_facing_copy(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-internal-copy",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "只录取有该学院专业志愿的考生。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "根据父报告冻结结果，招生章程要求为 "
                                "[[fact:policy.evidence."
                                "evidence-internal-copy.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertTrue(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["degradation_reason"],
            "MODEL_OUTPUT_INTERNAL_TERM",
        )
        self.assertNotIn("父报告冻结结果", answer)
        self.assertIn("在招生章程中的相关要求如下：", answer)

    def test_policy_tool_rejects_non_charter_evidence(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-national-policy",
                            release_id=release_id,
                            school_id=None,
                            title="全国普通高等学校招生体检工作指导意见",
                            excerpt="考生须符合相关体检要求。",
                            regions=("全国",),
                            categories=("不限",),
                            batches=("不限",),
                            valid_from=date(2020, 1, 1),
                            valid_to=None,
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(outcome.payload["citations"], [])
        self.assertNotIn(
            "考生须符合相关体检要求",
            outcome.payload["answer"],
        )
        self.assertIn(
            "找到的部分章程内容与当前报告不一致，"
            "已自动排除，不能作为回答依据。",
            outcome.payload["answer"],
        )
        self.assertNotIn("绑定", outcome.payload["answer"])

    def test_no_policy_evidence_uses_user_facing_language(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                    diagnostics=PolicyRetrievalDiagnostics(
                        vector_candidates=1,
                        keyword_candidates=1,
                        relevance_filtered_candidates=2,
                    ),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组对身高和BMI有什么资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertIn(
            "现有招生章程中没有找到与此问题直接相关的规定，"
            "因此暂时无法确认是否存在该限制，"
            "也不能据此认为没有限制。",
            answer,
        )
        for internal_term in (
            "当前绑定版本",
            "父报告",
            "冻结",
            "政策快照",
        ):
            self.assertNotIn(internal_term, answer)

    def test_policy_retrieval_unavailable_uses_user_facing_language(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import PolicyRetrievalError

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                raise PolicyRetrievalError(
                    "RETRIEVAL_UNAVAILABLE"
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertTrue(outcome.payload["degraded"])
        self.assertIn(
            "暂时无法核对当前院校的招生章程，"
            "因此暂时无法确认相关资格限制，请稍后再试。",
            answer,
        )
        self.assertNotIn("部分招生章程暂时无法核对。", answer)
        for internal_term in (
            "当前绑定版本",
            "父报告",
            "冻结",
            "政策快照",
            "政策检索",
        ):
            self.assertNotIn(internal_term, answer)

    def test_unsupported_policy_scope_uses_user_facing_language(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="UNSUPPORTED_SCOPE",
                    release_id=release_id,
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertIn(
            "当前报告的省份、年份、科类或批次暂不支持招生章程核对，"
            "因此无法确认相关限制。",
            answer,
        )
        for internal_term in (
            "当前绑定版本",
            "父报告",
            "政策检索",
        ):
            self.assertNotIn(internal_term, answer)

    def test_policy_retrieval_degradation_uses_user_facing_language(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-degraded-copy",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "只录取有该学院专业志愿的考生。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(
                        degraded_reason="VECTOR_UNAVAILABLE",
                    ),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertIn(
            "部分招生章程核对能力暂不可用，"
            "本次仅展示已找到的章程内容。",
            answer,
        )
        for internal_term in ("向量检索", "关键词检索", "重排"):
            self.assertNotIn(internal_term, answer)

    def test_policy_retrieval_query_is_bound_to_the_user_question(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                self.queries.append(query)
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-query-binding",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不得录取到"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        retriever = Retriever()
        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:5001|（203）",
                            },
                        ),
                        ReportToolCall(
                            name="search_bound_policy",
                            arguments={"query_text": "奖学金政策"},
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]："
                                "[[fact:policy.evidence."
                                "evidence-query-binding.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=retriever,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertEqual(
            retriever.queries[0].query_text,
            "北京工业大学 203专业组有哪些资格限制？",
        )
        self.assertEqual(
            retriever.queries[0].document_types,
            ("charter",),
        )

    def test_health_policy_answer_keeps_context_and_explains_catch_all(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]
        health_excerpt = (
            "考生的身体健康状况以高考招生体检表记载的信息为准，按教育部、"
            "原卫生部、中国残疾人联合会颁布的《普通高等学校招生体检工作指导"
            "意见》（教学〔2003〕3号）及有关补充规定执行。学校从对考生负责、"
            "维护考生利益的原则出发，做如下补充说明：\n"
            "1、考生患有《指导意见》第一条中列出的六大类疾病，所有专业请"
            "谨慎填报。\n"
            "2、色盲、色弱谨慎填报的专业：生物工程、动物科学、动物医学、"
            "应用心理学、生态学、食品科学与工程（含中外合作办学）、农学、"
            "园艺、植物保护、茶学、农业资源与环境、水产养殖学、材料化学、"
            "环境工程、体育教育、视觉传达设计、环境设计、产品设计。\n"
            "3、不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、"
            "按键、信号灯、几何图形者谨慎填报的专业：除色盲、色弱列出专业外，"
            "还包括工商管理、会计学、市场营销、行政管理、劳动与社会保障、"
            "经济学、农林经济管理（含中外合作办学）、农村区域发展。不能准确"
            "在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种颜色的数码、"
            "字母者谨慎填报的专业：计算机科学与技术、智能科学与技术、"
            "数据与大数据技术。\n"
            "学校原则上不予录取健康状况不符合相关专业录取要求的考生。"
        )

        base = policy_evidence(
            evidence_id="evidence-health-context",
            release_id=release_id,
            school_id="392",
            title="湖南农业大学2025年普通高校招生章程",
            section_path=(
                "第四章 招生专业（类）及录取要求 > 第十二条~第十六条"
            ),
            excerpt=health_excerpt,
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="湖南农业大学",
                issuer_id="school-392",
            ),
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "湖南农业大学 112专业组对色盲、色弱或健康状况"
                    "有哪些限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertLessEqual(len(answer), 600)
        self.assertLessEqual(
            sum(1 for line in answer.splitlines() if line.strip()),
            6,
        )
        for expected in (
            "普通高等学校招生体检工作指导意见",
            "六大类疾病",
            "不能准确在显示器上识别",
            "计算机科学与技术、智能科学与技术、数据与大数据技术",
            "学校原则上不予录取健康状况不符合相关专业录取要求的考生",
            "“健康状况不符合相关专业录取要求”是兜底条款",
            "本身没有列出具体疾病名称",
            "不能据此判断你的个人体检结果",
        ):
            self.assertIn(expected, answer)
        self.assertNotIn("色盲、色弱谨慎填报的专业", answer)
        self.assertNotIn("生物工程、动物科学", answer)
        self.assertNotIn("工商管理、会计学", answer)
        self.assertNotIn("你可以报考", answer)
        self.assertNotIn("你符合报考条件", answer)

    def test_generic_policy_answer_keeps_group_relevant_clause(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]
        base = policy_evidence(
            evidence_id="evidence-multiline-policy",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第四章 录取 > 第十五条",
            excerpt=_BJU_ARTICLE_15_EXCERPT,
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="北京工业大学",
                issuer_id="school-30",
            ),
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertLessEqual(len(answer), 600)
        self.assertLessEqual(
            sum(1 for line in answer.splitlines() if line.strip()),
            6,
        )
        self.assertIn("北京-都柏林国际学院", answer)
        self.assertIn("外语单科高考成绩不得低于110分", answer)
        self.assertNotIn("土木工程、土木类", answer)
        self.assertNotIn("英语专业只招收英语考生", answer)
        self.assertNotIn("外培计划", answer)
        self.assertNotIn("当前绑定版本", answer)

    def test_policy_number_question_keeps_only_matching_clause(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]
        base = policy_evidence(
            evidence_id="evidence-specific-score",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第四章 录取 > 第十五条",
            excerpt=_BJU_ARTICLE_15_EXCERPT,
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="北京工业大学",
                issuer_id="school-30",
            ),
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "北京工业大学 203专业组英语单科成绩 "
                    "110 分是什么要求？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertIn("外语单科高考成绩不得低于110分", answer)
        self.assertNotIn("外培计划", answer)
        self.assertNotIn("不得低于120分", answer)
        self.assertNotIn("英语专业只招收英语考生", answer)

    def test_policy_scope_hints_select_matching_academic_unit(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]
        base = policy_evidence(
            evidence_id="evidence-academic-unit",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第四章 录取 > 第十五条",
            excerpt=(
                "1.北京工业大学北京-都柏林国际学院只录取有该学院"
                "专业志愿的考生。\n"
                "2.北京工业大学其他学院只录取第一志愿考生。"
            ),
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="北京工业大学",
                issuer_id="school-30",
            ),
        )

        class Retriever:
            def __init__(self):
                self.hint_queries = []

            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

            async def academic_unit_names(self, **kwargs):
                self.hint_queries.append(kwargs)
                return (
                    "北京工业大学北京-都柏林国际学院",
                )

        retriever = Retriever()
        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=retriever,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="北京工业大学 203专业组有哪些资格限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertIn("北京-都柏林国际学院", answer)
        self.assertNotIn("其他学院", answer)
        self.assertEqual(len(retriever.hint_queries), 1)
        self.assertEqual(
            retriever.hint_queries[0]["major_group"],
            "203",
        )
        self.assertEqual(
            retriever.hint_queries[0]["school_id"],
            "30",
        )
        self.assertEqual(
            retriever.hint_queries[0]["major_names"],
            ("电子信息工程", "软件工程"),
        )

    def test_policy_answer_recovers_relevant_fact_when_model_claims_insufficient(
        self,
    ):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v026_bound_parent_payload()
        release_id = payload["release_id"]
        base = policy_evidence(
            evidence_id="evidence-article-15",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第四章 录取 > 第十五条",
            excerpt=_BJU_ARTICLE_15_EXCERPT,
        )
        relevant = replace(
            base,
            document=replace(
                base.document,
                issuer="北京工业大学",
                issuer_id="school-30",
            ),
        )
        general = policy_evidence(
            evidence_id="evidence-general-provisions",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第一章 总则 > 第一条~第四条",
            excerpt=(
                "【第一章 总则】\n"
                "根据《中华人民共和国教育法》及有关规定，制定本章程。\n"
                "学校地址：平乐园校区位于北京市朝阳区平乐园100号。"
            ),
        )
        general = replace(
            general,
            document=replace(
                general.document,
                issuer="北京工业大学",
                issuer_id="school-30",
            ),
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(general, relevant),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name=(
                                "get_candidate_explanation_bundle"
                            ),
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                ),
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="INSUFFICIENT_EVIDENCE",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "现有招生章程中没有找到与此问题"
                                "直接相关的规定，因此暂时无法确认"
                                "是否存在该限制，也不能据此认为"
                                "没有限制。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertTrue(output["degraded"])
        self.assertEqual(
            output["degradation_reason"],
            "POLICY_ANSWER_STATUS_INVALID",
        )
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertIn(
            "北京-都柏林国际学院只录取有该学院专业志愿的考生",
            output["answer"],
        )
        self.assertIn(
            "外语单科高考成绩不得低于110分（满分150分）",
            output["answer"],
        )
        self.assertNotIn("学校地址", output["answer"])
        self.assertNotIn("概率为历史估计。", output["answer"])
        self.assertNotIn("本报告仅供决策参考。", output["answer"])
        self.assertEqual(
            [
                citation["section_path"]
                for citation in output["citations"]
            ],
            ["第四章 录取 > 第十五条"],
        )
        facts = json.loads(
            model.answer_requests[0].facts_json
        )
        fact_ids = {item["fact_id"] for item in facts}
        self.assertFalse(
            any(
                fact_id.endswith(".eligibility")
                for fact_id in fact_ids
            )
        )
        self.assertNotIn("report.risk_notice", fact_ids)
        self.assertNotIn(
            "report.no_admission_guarantee",
            fact_ids,
        )
        self.assertNotIn("report.disclaimer", fact_ids)

    def test_policy_no_evidence_does_not_call_model_planner(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        payload = _load_v025_parent_payload()
        candidate = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        candidate["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        class NoCallModel:
            def __init__(self):
                self.called = False

            async def plan(self, request):
                self.called = True
                raise AssertionError("无证据问题不应进入模型规划")

            async def answer(self, request):
                self.called = True
                raise AssertionError("无证据问题不应调用回答模型")

        model = NoCallModel()
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "北京工业大学 203专业组对身高和BMI"
                    "有什么资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertFalse(outcome.payload["degraded"])
        self.assertEqual(outcome.decision_rounds, 0)
        self.assertEqual(outcome.tool_calls_used, 3)
        self.assertEqual(
            {trace.tool_name for trace in outcome.tool_trace},
            {
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "search_bound_policy",
            },
        )
        self.assertFalse(model.called)

    def test_policy_advisory_includes_matching_major_category(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        candidate = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:3407|（101）"
        )
        candidate["school_id"] = "72"
        release_id = payload["release_id"]
        excerpt = (
            "【第四章 录取规则】\n"
            "学校不限外语应试语种，但新生入学后，中外合作办学专业部分"
            "课程教学培养及其他专业公共外语教学均使用英语，请非英语"
            "语种考生谨慎报考。\n"
            "学校2025年招生专业中除公共事业管理、健康服务与管理、"
            "健康服务与管理（中外合作办学）、法学、养老服务管理、"
            "大数据管理与应用、知识产权、运动康复、医疗保险等专业外，"
            "其余专业均不接收色盲色弱考生就读。听力受限、斜视、"
            "嗅觉迟钝、口吃等需慎报医学类专业，其它体检项目参照"
            "《普通高等学校招生体检工作指导意见》（教学〔2003〕3号）"
            "及有关补充规定执行。新生入学后，将进行体检复查。\n"
            "学校2025年增设临床医学（阜外生活方式医学班，与中国医学"
            "科学院阜外医院联合培养）。"
        )
        base = policy_evidence(
            evidence_id="evidence-ahmu-101-health",
            release_id=release_id,
            school_id="72",
            title="安徽医科大学2025年普通全日制本科招生章程",
            section_path="第四章 录取规则 > 第十五条~第十八条",
            excerpt=excerpt,
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="安徽医科大学",
                issuer_id="school-72",
            ),
        )
        medical_classes = (
            {
                "major_name": "妇幼保健医学",
                "class_code": "1004",
                "class_name": "公共卫生与预防医学类",
            },
            {
                "major_name": "药学",
                "class_code": "1007",
                "class_name": "药学类",
            },
            {
                "major_name": "医学影像技术",
                "class_code": "1010",
                "class_name": "医学技术类",
            },
            {
                "major_name": "临床医学",
                "class_code": "1002",
                "class_name": "临床医学类",
            },
        )

        for catalog_rows in ((), medical_classes):
            with self.subTest(
                catalog_available=bool(catalog_rows)
            ):
                class Retriever:
                    def __init__(self):
                        self.catalog_queries = []

                    async def retrieve(self, query):
                        return PolicyRetrievalResult(
                            status="FOUND",
                            release_id=release_id,
                            evidence=(evidence,),
                            diagnostics=(
                                PolicyRetrievalDiagnostics()
                            ),
                        )

                    async def major_catalog_classes(self, **kwargs):
                        self.catalog_queries.append(kwargs)
                        return catalog_rows

                retriever = Retriever()
                outcome = asyncio.run(
                    ReportExplanationAgent(
                        None,
                        policy_retriever=retriever,
                    ).explain(
                        result_version=uuid4(),
                        parent_result_version=uuid4(),
                        principal_id="principal",
                        session_id=uuid4(),
                        run_id=uuid4(),
                        release_id=release_id,
                        question=(
                            "安徽医科大学 101专业组有哪些体检和"
                            "色觉限制？"
                        ),
                        parent_payload=payload,
                        scope={
                            "province": "湖南",
                            "application_year": "2025",
                            "category": "物理类",
                            "batch": "本科批",
                        },
                    )
                )
                answer = outcome.payload["answer"]

                self.assertEqual(
                    outcome.payload["status"],
                    "ANSWERED",
                )
                self.assertIn(
                    "同时包含硬性资格要求和资格风险提醒",
                    answer,
                )
                self.assertIn(
                    "其余专业均不接收色盲色弱考生就读",
                    answer,
                )
                self.assertIn(
                    "听力受限、斜视、嗅觉迟钝、口吃等需慎报医学类专业",
                    answer,
                )
                self.assertIn("新生入学后，将进行体检复查", answer)
                self.assertNotIn("不限外语应试语种", answer)
                self.assertNotIn("阜外生活方式医学班", answer)
                self.assertEqual(len(retriever.catalog_queries), 1)
                self.assertEqual(
                    retriever.catalog_queries[0][
                        "application_year"
                    ],
                    2025,
                )

    def test_policy_hard_major_list_requires_candidate_match(self):
        from dataclasses import replace

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        candidate = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:4427|（108）"
        )
        candidate["school_id"] = "293"
        release_id = payload["release_id"]
        excerpt = (
            "【第六章 录取体检标准】\n"
            "学校录取考生的体检标准按照教育部、卫生部、中国残疾人"
            "联合会颁布的《普通高等学校招生体检工作指导意见》和"
            "《教育部办公厅卫生部办公厅关于普通高等学校招生学生"
            "入学身体检查取消乙肝项目检测有关问题的通知》的有关规定"
            "执行。对于残障考生，若其生活能够自理，符合所报专业要求，"
            "且高考成绩达到录取标准，予以正常录取。\n"
            "1.不招色盲的专业：美术学、环境设计、产品设计、数字媒体"
            "艺术、天文学、地理科学、人文地理与城乡规划、地理信息科学、"
            "遥感科学与技术、建筑学、城乡规划。\n"
            "2.不招色盲色弱的专业：化学、化学工程与工艺、生物科学、"
            "生物制药、应用心理学、学前教育、特殊教育、体育教育、"
            "环境工程。\n"
            "3.不招单色识别不全者的专业：人工智能、计算机科学与技术、"
            "软件工程、网络工程。"
        )
        base = policy_evidence(
            evidence_id="evidence-gzhu-108-color",
            release_id=release_id,
            school_id="293",
            title="广州大学2025年夏季高考招生章程",
            section_path="第六章 录取体检标准 > 第三十条~第三十一条",
            excerpt=excerpt,
        )
        evidence = replace(
            base,
            document=replace(
                base.document,
                issuer="广州大学",
                issuer_id="school-293",
            ),
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        outcome = asyncio.run(
            ReportExplanationAgent(
                None,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question="广州大学 108专业组对色盲考生有哪些限制？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        answer = outcome.payload["answer"]

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertIn("1.不招色盲的专业", answer)
        self.assertIn("建筑学", answer)
        self.assertNotIn("2.不招色盲色弱的专业", answer)
        self.assertNotIn("学前教育", answer)
        self.assertNotIn("环境工程", answer)

    def test_policy_answer_recovers_grounded_fact_copy_with_digits(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]
        evidence_fact = (
            "硬性资格要求：【第四章 录取】"
            "专业录取的特殊要求和限制条件 "
            "1.北京工业大学北京-都柏林国际学院只录取有该学院"
            "专业志愿的考生，无该学院专业志愿者不予调剂；"
            "该学院录取考生的外语单科高考成绩不得低于110分"
            "（满分150分）。"
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-recover-copy",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=evidence_fact.removeprefix(
                                "硬性资格要求："
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name=(
                                "get_candidate_explanation_bundle"
                            ),
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                ),
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "资格核验：PASS；组内专业均通过正式"
                                "资格核验。"
                                "[[fact:candidate.5001.203.eligibility]]"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                f"{evidence_fact}"
                                "[[fact:policy.evidence."
                                "evidence-recover-copy.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "资格核验：PASS；组内专业均通过正式"
                                "资格核验。"
                                "[[fact:candidate.5001.203.eligibility]]"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                f"{evidence_fact}"
                                "[[fact:policy.evidence."
                                "evidence-recover-copy.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                eligibility_artifact=(
                    _load_v025_eligibility_artifact()
                ),
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertTrue(output["degraded"])
        self.assertEqual(
            output["degradation_reason"],
            "CANDIDATE_BUNDLE_REQUIRED",
        )
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertIn("北京工业大学 203专业组", output["answer"])
        self.assertIn("北京-都柏林国际学院", output["answer"])
        self.assertIn("不得低于110分（满分150分）", output["answer"])
        self.assertNotIn("资格核验：PASS", output["answer"])
        self.assertIn(
            "policy.evidence.evidence-recover-copy.source",
            output["fact_refs"],
        )
        self.assertLessEqual(len(output["answer"]), 600)
        self.assertLessEqual(len(output["answer"].splitlines()), 6)

    def test_policy_answer_recovers_grounded_fact_copy_without_placeholders(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]
        excerpt = (
            "1.不招色盲的专业：美术学、环境设计、建筑学、城乡规划。"
            " 2.不招色盲色弱的专业：化学、化学工程与工艺。"
        )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-recover-direct",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=excerpt,
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "硬性资格要求：不招色盲的专业包括"
                                "美术学、环境设计、建筑学、城乡规划。"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "北京工业大学 203专业组包含建筑学专业。"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "资格核验：PASS；组内专业均通过正式"
                                "资格核验。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "硬性资格要求：不招色盲的专业包括"
                                "美术学、环境设计、建筑学、城乡规划。"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "北京工业大学 203专业组包含建筑学专业。"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "资格核验：PASS；组内专业均通过正式"
                                "资格核验。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组对色盲有哪些限制？"
                ),
                parent_payload=payload,
                eligibility_artifact=(
                    _load_v025_eligibility_artifact()
                ),
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"])
        self.assertEqual(output["degradation_reason"], "")
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "LLM_ASSISTED",
        )
        self.assertIn(
            "1.不招色盲的专业：美术学、环境设计、建筑学、城乡规划",
            output["answer"],
        )
        self.assertNotIn("资格核验：PASS", output["answer"])
        self.assertIn(
            "policy.evidence.evidence-recover-direct.source",
            output["fact_refs"],
        )

    def test_policy_answer_binds_grounded_digits_without_model_retry(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-digit-retry",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "该学院录取考生的外语单科高考成绩"
                                "不得低于110分（满分150分）。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "北京工业大学 203专业组的外语单科"
                                "高考成绩不得低于110分"
                                "（满分150分）。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"], output)
        self.assertEqual(output["degradation_reason"], "")
        self.assertIn("110", output["answer"])
        self.assertIn(
            "candidate.5001.203.identity",
            output["fact_refs"],
        )
        self.assertIn(
            "policy.evidence.evidence-digit-retry.source",
            output["fact_refs"],
        )
        self.assertEqual(len(model.answer_requests), 1)
        self.assertEqual(model.answer_requests[0].answer_attempt, 1)

    def test_report_policy_answer_accepts_fact_only_model_blocks(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-fact-only",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "该学院录取考生的外语单科高考成绩"
                                "不得低于110分（满分150分）。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "[[fact:candidate.5001.203.identity]]；"
                                "[[fact:policy.evidence."
                                "evidence-fact-only.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertFalse(outcome.payload["degraded"], outcome.payload)
        self.assertIn("110", outcome.payload["answer"])
        self.assertEqual(len(model.answer_requests), 1)

    def test_mixed_deterministic_policy_skips_answer_model(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-mixed-policy",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=_BJU_ARTICLE_15_EXCERPT,
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        class PlanOnlyModel:
            def __init__(self):
                self.plan_requests = []
                self.answer_requests = []

            async def plan(self, request):
                self.plan_requests.append(request)
                if len(self.plan_requests) == 1:
                    return ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name=(
                                    "get_candidate_explanation_bundle"
                                ),
                                arguments={
                                    "candidate_ref": (
                                        "candidate:5001|（203）"
                                    ),
                                },
                            ),
                        ),
                    )
                return ReportToolPlan(
                    action="READY_TO_ANSWER"
                )

            async def answer(self, request):
                self.answer_requests.append(request)
                raise AssertionError("answer model must not be called")

        model = PlanOnlyModel()
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "为什么北京工业大学 203 专业组属于稳档，"
                    "同时有哪些资格限制？"
                ),
                parent_payload=payload,
                effective_mode="MIXED_READONLY",
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"], output)
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertEqual(len(model.answer_requests), 0)
        self.assertIn("策略分档：稳", output["answer"])
        self.assertIn("外语单科", output["answer"])
        self.assertIn(
            "REPORT_EXPLANATION",
            [block["kind"] for block in output["blocks"]],
        )
        self.assertIn(
            "POLICY_EXPLANATION",
            [block["kind"] for block in output["blocks"]],
        )

    def test_mixed_complex_policy_uses_policy_only_answer_model(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id=(
                                "evidence-complex-background"
                            ),
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path=(
                                "第一章 总则 > 第五条~第八条"
                            ),
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "是教育部批准的中外合作办学机构。"
                            ),
                        ),
                        policy_evidence(
                            evidence_id="evidence-complex-policy",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=_BJU_ARTICLE_15_EXCERPT,
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        class PlanAndPolicyAnswerModel:
            def __init__(self):
                self.plan_requests = []
                self.answer_requests = []

            async def plan(self, request):
                self.plan_requests.append(request)
                if len(self.plan_requests) == 1:
                    return ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name=(
                                    "get_candidate_explanation_bundle"
                                ),
                                arguments={
                                    "candidate_ref": (
                                        "candidate:5001|（203）"
                                    ),
                                },
                            ),
                        ),
                    )
                return ReportToolPlan(
                    action="READY_TO_ANSWER"
                )

            async def answer(self, request):
                self.answer_requests.append(request)
                return ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "北京工业大学北京-都柏林国际学院"
                                "录取考生的外语单科高考成绩不得低于"
                                "110分（满分150分）。根据专业（类）"
                                "特点，土木工程、土木类、智能建造、"
                                "建筑环境与能源应用工程、材料类、"
                                "交通运输类、生物医学工程、生物技术、"
                                "计算机科学与技术、信息安全、"
                                "物联网工程等专业色盲考生限报；"
                                "建筑学、城乡规划、工业设计、"
                                "环境科学与工程类、新能源科学与工程、"
                                "应用化学、化学生物学、生物医学工程、"
                                "设计学类、美术学类等专业色盲、色弱"
                                "考生限报。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                )

        model = PlanAndPolicyAnswerModel()
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "北京工业大学 203 专业组为什么是稳档？"
                    "顺便说说招生章程里外语单科和色觉限制"
                    "分别有什么要求。"
                ),
                parent_payload=payload,
                effective_mode="MIXED_READONLY",
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"], output)
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "LLM_ASSISTED",
        )
        self.assertEqual(len(model.answer_requests), 1)
        self.assertNotIn(
            "candidate.5001.203",
            model.answer_requests[0].facts_json,
        )
        self.assertNotIn(
            "report.risk_notice",
            model.answer_requests[0].facts_json,
        )
        self.assertNotIn(
            "evidence-complex-background",
            model.answer_requests[0].facts_json,
        )
        self.assertIn(
            "evidence-complex-policy",
            model.answer_requests[0].facts_json,
        )
        self.assertIn("策略分档：稳", output["answer"])
        self.assertIn("外语单科", output["answer"])
        self.assertIn("色盲", output["answer"])
        self.assertIn(
            "REPORT_EXPLANATION",
            [block["kind"] for block in output["blocks"]],
        )
        self.assertIn(
            "POLICY_EXPLANATION",
            [block["kind"] for block in output["blocks"]],
        )

    def test_policy_answer_falls_back_after_single_digit_retry(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v025_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-grounding-check",
                            release_id=release_id,
                            school_id="30",
                            title="北京工业大学2025年本科招生章程",
                            section_path="第四章 录取 > 第十五条",
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "只录取有该学院专业志愿的考生。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text="该专业组每学年学费固定为5000元。",
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text="该专业组每学年学费固定为5000元。",
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=_COMPLEX_BOUND_POLICY_QUESTION,
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertTrue(output["degraded"])
        self.assertEqual(
            output["degradation_reason"],
            "MODEL_OUTPUT_CONTAINS_DIGITS",
        )
        self.assertNotIn("5000", output["answer"])
        self.assertEqual(len(model.answer_requests), 2)
        self.assertEqual(model.answer_requests[0].answer_attempt, 1)
        self.assertEqual(model.answer_requests[1].answer_attempt, 2)
        self.assertIn(
            "5000",
            model.answer_requests[1].answer_retry_feedback,
        )

    def test_direct_digit_binding_ignores_aggregate_candidate_index(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportFactBundle,
            ReportOverviewFact,
            _bind_report_answer_fact_references,
        )

        identity = ReportOverviewFact(
            fact_id="candidate.5001.203.identity",
            text="北京工业大学 203专业组（院校代码 5001）",
        )
        index = ReportOverviewFact(
            fact_id="report.candidate_index",
            text=(
                "1. 中南大学 03专业组（冲档）；"
                "2. 北京工业大学 203专业组（稳档）"
            ),
        )
        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text="北京工业大学 203专业组有哪些限制？",
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )

        repaired = _bind_report_answer_fact_references(
            draft=draft,
            fact_bundle=ReportFactBundle(
                facts=(identity, index),
                citations=(),
                forbidden_names=(),
            ),
        )

        self.assertEqual(
            repaired.blocks[0].text,
            "[[fact:candidate.5001.203.identity]]",
        )

    def test_direct_digit_binding_rejects_ambiguous_facts(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportFactBundle,
            ReportOverviewFact,
            _bind_report_answer_fact_references,
        )

        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text="03专业组有哪些资格限制？",
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )
        repaired = _bind_report_answer_fact_references(
            draft=draft,
            fact_bundle=ReportFactBundle(
                facts=(
                    ReportOverviewFact(
                        fact_id="candidate.5001.03.identity",
                        text="甲大学 03专业组",
                    ),
                    ReportOverviewFact(
                        fact_id="candidate.5002.03.identity",
                        text="乙大学 03专业组",
                    ),
                ),
                citations=(),
                forbidden_names=(),
            ),
        )

        self.assertEqual(repaired, draft)
        self.assertEqual(
            repaired.blocks[0].text,
            "03专业组有哪些资格限制？",
        )

    def test_policy_recovery_rejects_guarantee_even_with_digits(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            _policy_model_draft_has_unsafe_recovery_content,
        )

        draft = ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text="达到110分后保证录取。",
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )

        self.assertTrue(
            _policy_model_draft_has_unsafe_recovery_content(draft)
        )

    def test_invalid_planner_plan_still_forces_policy_retrieval(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
            ReportToolCall,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                self.queries.append(query)
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-invalid-plan",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不得录取到"
                                "计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        retriever = Retriever()
        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="READY_TO_ANSWER",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:5001|（203）",
                            },
                        ),
                    ),
                ),
            ),
        )
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=retriever,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=_COMPLEX_BOUND_POLICY_QUESTION,
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertTrue(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["degradation_reason"],
            "TOOL_PLAN_INVALID",
        )
        self.assertIn(
            "色盲考生不得录取到计算机科学与技术专业",
            outcome.payload["answer"],
        )

    def test_policy_answer_cannot_expand_vague_scope_to_all_majors(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from app.run_lifecycle.major_catalog import (
            MajorCatalogSnapshot,
            StaticMajorCatalog,
        )
        from app.run_lifecycle.policy_answer_presenter import (
            PolicyAnswerPresenter,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-vague-all",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "建议色盲考生慎重填报视觉传达设计、"
                                "环境设计等专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        retriever = Retriever()
        major_catalog = StaticMajorCatalog((
            MajorCatalogSnapshot(
                catalog_version=(
                    "cn-undergraduate-2025-full-v1"
                ),
                application_year=2025,
                major_names=(
                    "动画",
                    "计算机科学与技术",
                    "视觉传达设计",
                    "环境设计",
                ),
            ),
        ))

        class TrackingPresenter(PolicyAnswerPresenter):
            def __init__(self):
                self.answer_calls = 0
                self.present_calls = 0

            async def answer(self, *args, **kwargs):
                self.answer_calls += 1
                return await super().answer(*args, **kwargs)

            def present(self, *args, **kwargs):
                self.present_calls += 1
                return super().present(*args, **kwargs)

        presenter = TrackingPresenter()
        for fragment in (
            "该专业组所有专业都建议慎重填报",
            "动画专业也建议慎重填报",
        ):
            with self.subTest(fragment=fragment):
                model = _ScriptedModel(
                    plans=(
                        ReportToolPlan(action="READY_TO_ANSWER"),
                        ReportToolPlan(action="READY_TO_ANSWER"),
                    ),
                    answers=(
                        ReportAnswerDraft(
                            status="ANSWERED",
                            blocks=(
                                ReportAnswerBlockDraft(
                                    kind="SUMMARY",
                                    text=(
                                        "[[fact:candidate.5001.203."
                                        "identity]]："
                                        f"{fragment}："
                                        "[[fact:policy.evidence."
                                        "evidence-vague-all.source]]"
                                    ),
                                ),
                            ),
                            limitations=(),
                            suggested_followups=(),
                        ),
                    ),
                )
                outcome = asyncio.run(
                    ReportExplanationAgent(
                        model,
                        policy_retriever=retriever,
                        major_catalog=major_catalog,
                        policy_answer_presenter=presenter,
                    ).explain(
                        result_version=uuid4(),
                        parent_result_version=uuid4(),
                        principal_id="principal",
                        session_id=uuid4(),
                        run_id=uuid4(),
                        release_id=release_id,
                        question=(
                            "请解释北京工业大学 203专业组"
                            "有哪些资格限制？"
                        ),
                        parent_payload=payload,
                        scope={
                            "province": "湖南",
                            "application_year": "2025",
                            "category": "物理类",
                            "batch": "本科批",
                        },
                    )
                )

                self.assertEqual(
                    outcome.payload["status"],
                    "ANSWERED",
                )
                self.assertTrue(outcome.payload["degraded"])
                self.assertEqual(
                    outcome.payload["degradation_reason"],
                    "MODEL_OUTPUT_POLICY_SCOPE_EXPANSION",
                )
                self.assertNotIn(
                    fragment,
                    outcome.payload["answer"],
                )
                self.assertIn(
                    "视觉传达设计、环境设计等专业",
                    outcome.payload["answer"],
                )

        unavailable_model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(),
        )
        unavailable_outcome = asyncio.run(
            ReportExplanationAgent(
                unavailable_model,
                policy_retriever=retriever,
                major_catalog=StaticMajorCatalog(()),
                policy_answer_presenter=presenter,
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组"
                    "有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(
            unavailable_outcome.payload["degradation_reason"],
            "MAJOR_CATALOG_UNAVAILABLE",
        )
        self.assertEqual(unavailable_model.answer_requests, [])
        self.assertEqual(presenter.answer_calls, 2)
        self.assertGreaterEqual(presenter.present_calls, 2)
        self.assertIn(
            "视觉传达设计、环境设计等专业",
            unavailable_outcome.payload["answer"],
        )

    def test_policy_answer_ignores_model_followups_for_supported_templates(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-policy-followup",
                            release_id=release_id,
                            school_id="30",
                            excerpt=(
                                "色盲考生不得录取到计算机科学与技术专业。"
                            ),
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]的"
                                "章程条款：[[fact:policy.evidence."
                                "evidence-policy-followup.source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(
                        "有没有资格限制？",
                        "我可以报考吗？",
                    ),
                ),
            ),
        )

        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=release_id,
                question=(
                    "请解释北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertFalse(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["suggested_followups"],
            [
                "北京工业大学 203专业组的录取风险是什么？",
                "北京工业大学 203专业组的招生计划数是多少？",
                "北京工业大学 203专业组的历史录取数据如何？",
            ],
        )

    def test_supported_followups_use_whitelist_and_policy_coverage(self):
        from app.run_lifecycle.report_explain_agent import (
            apply_supported_followups,
        )

        payload = _load_v026_bound_parent_payload()
        release_id = payload["release_id"]
        scope = {
            "province": "湖南",
            "application_year": "2025",
            "category": "物理类",
            "batch": "本科批",
        }
        base = {
            "status": "ANSWERED",
            "degraded": False,
            "candidate_refs": ["candidate:5001|（203）"],
            "fact_refs": [],
        }

        class Retriever:
            def __init__(self, available: bool):
                self.available = available
                self.calls = []

            async def has_bound_policy_document(self, **kwargs):
                self.calls.append(kwargs)
                return self.available

        covered = Retriever(True)
        output = asyncio.run(
            apply_supported_followups(
                base,
                parent_payload=payload,
                question="为什么北京工业大学 203专业组属于稳档？",
                conversation_context=None,
                release_id=release_id,
                scope=scope,
                policy_retriever=covered,
            )
        )
        self.assertEqual(
            output["suggested_followups"],
            [
                "北京工业大学 203专业组的录取风险是什么？",
                "北京工业大学 203专业组有哪些资格限制？",
                "北京工业大学 203专业组包含哪些专业？",
            ],
        )
        self.assertEqual(covered.calls[0]["school_id"], "30")

        uncovered = Retriever(False)
        output = asyncio.run(
            apply_supported_followups(
                base,
                parent_payload=payload,
                question="为什么北京工业大学 203专业组属于稳档？",
                conversation_context=None,
                release_id=release_id,
                scope=scope,
                policy_retriever=uncovered,
            )
        )
        self.assertEqual(
            output["suggested_followups"],
            [
                "北京工业大学 203专业组的录取风险是什么？",
                "北京工业大学 203专业组包含哪些专业？",
                "北京工业大学 203专业组的招生计划数是多少？",
            ],
        )

    def test_supported_followups_dedupe_and_hide_when_unsafe(self):
        from app.run_lifecycle.report_explain_agent import (
            apply_supported_followups,
        )

        payload = _load_v026_bound_parent_payload()
        release_id = payload["release_id"]
        scope = {
            "province": "湖南",
            "application_year": "2025",
            "category": "物理类",
            "batch": "本科批",
        }

        class Retriever:
            async def has_bound_policy_document(self, **kwargs):
                return True

        output = asyncio.run(
            apply_supported_followups(
                {
                    "status": "ANSWERED",
                    "degraded": False,
                    "candidate_refs": [
                        "candidate:5001|（203）",
                    ],
                    "fact_refs": [],
                },
                parent_payload=payload,
                question="北京工业大学 203专业组的录取风险是什么？",
                conversation_context={
                    "asked_questions": [
                        "北京工业大学 203专业组包含哪些专业？",
                    ],
                },
                release_id=release_id,
                scope=scope,
                policy_retriever=Retriever(),
            )
        )
        self.assertEqual(
            output["suggested_followups"],
            [
                "北京工业大学 203专业组有哪些资格限制？",
                "北京工业大学 203专业组的招生计划数是多少？",
                "北京工业大学 203专业组的历史录取数据如何？",
            ],
        )

        for result in (
            {
                "status": "INSUFFICIENT_EVIDENCE",
                "degraded": False,
                "candidate_refs": [
                    "candidate:5001|（203）",
                ],
                "fact_refs": [],
            },
            {
                "status": "ANSWERED",
                "degraded": True,
                "candidate_refs": [
                    "candidate:5001|（203）",
                ],
                "fact_refs": [],
            },
        ):
            hidden = asyncio.run(
                apply_supported_followups(
                    result,
                    parent_payload=payload,
                    question="北京工业大学 203专业组有哪些资格限制？",
                    conversation_context=None,
                    release_id=release_id,
                    scope=scope,
                    policy_retriever=Retriever(),
                )
            )
            self.assertEqual(
                hidden["suggested_followups"],
                [],
            )

    def test_plan_followups_are_contextual_and_not_repeating(self):
        from app.run_lifecycle.report_explain_agent import (
            apply_supported_followups,
        )

        payload = _load_v026_bound_parent_payload()

        output = asyncio.run(
            apply_supported_followups(
                {
                    "status": "ANSWERED",
                    "degraded": False,
                    "candidate_refs": [],
                    "fact_refs": [],
                },
                parent_payload=payload,
                question="这份方案怎么看？",
                conversation_context=None,
                release_id=payload["release_id"],
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
                policy_retriever=None,
            )
        )
        self.assertEqual(
            output["suggested_followups"],
            [
                "中南大学 03专业组的录取风险是什么？",
                "这份方案包含哪些院校专业组？",
            ],
        )

        repeated = asyncio.run(
            apply_supported_followups(
                {
                    "status": "ANSWERED",
                    "degraded": False,
                    "candidate_refs": [],
                    "fact_refs": [],
                },
                parent_payload=payload,
                question="这份方案包含哪些院校专业组？",
                conversation_context=None,
                release_id=payload["release_id"],
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
                policy_retriever=None,
            )
        )
        self.assertEqual(
            repeated["suggested_followups"],
            ["中南大学 03专业组的录取风险是什么？"],
        )

    def test_plan_group_list_question_lists_every_group_deterministically(
        self,
    ):
        class UnexpectedModel:
            def __init__(self):
                self.calls = 0

            async def plan(self, request):
                self.calls += 1
                raise AssertionError("plan should not be called")

            async def answer(self, request):
                self.calls += 1
                raise AssertionError("answer should not be called")

        payload = _load_v026_bound_parent_payload()
        candidate_keys = [
            section["section_key"]
            for section in payload["report"]["sections"]
            if str(section.get("section_key") or "").startswith(
                "candidate:"
            )
        ]
        model = UnexpectedModel()

        result = _explain_payload(
            payload,
            "这份方案包含哪些院校专业组？",
            model=model,
        )

        self.assertEqual(result["status"], "ANSWERED")
        self.assertFalse(result["degraded"])
        self.assertEqual(result["degradation_reason"], "")
        self.assertEqual(model.calls, 0)
        self.assertEqual(result["candidate_refs"], candidate_keys)
        answer = result["answer"]
        self.assertIn(
            f"这份方案包含 {len(candidate_keys)} 个院校专业组",
            answer,
        )
        for line in (
            "1. 中南大学 03专业组（冲档）",
            "2. 中南大学 04专业组（稳档）",
            "3. 北京工业大学 203专业组（稳档）",
            "4. 湖南大学 01专业组（保档）",
            "5. 南京大学 01专业组（稳档）",
            "6. 北京科技大学 01专业组（稳档）",
            "7. 北京工业大学 102专业组（保档）",
            "8. 安徽医科大学 101专业组（稳档）",
            "9. 湖南农业大学 112专业组（稳档）",
            "10. 广州大学 108专业组（稳档）",
        ):
            self.assertIn(line, answer)
        self.assertNotIn("模型不会改写候选身份", answer)
        self.assertNotIn("这份方案先使用已确认的画像", answer)
        self.assertNotIn("专业组历史录取参考", answer)
        self.assertNotIn("院校代码", answer)
        self.assertEqual(
            result["suggested_followups"],
            ["中南大学 03专业组的录取风险是什么？"],
        )

    def test_initial_report_followups_use_context_and_policy_coverage(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            build_initial_report_followups,
        )

        payload = _load_v026_bound_parent_payload()
        first_candidate = next(
            section
            for section in payload["report"]["sections"]
            if str(section.get("section_key") or "").startswith(
                "candidate:"
            )
        )
        first_candidate["school_id"] = "1001"
        scope = {
            "province": "湖南",
            "application_year": "2025",
            "category": "物理类",
            "batch": "本科批",
        }

        class Retriever:
            def __init__(self, available: bool):
                self.available = available

            async def has_bound_policy_document(self, **kwargs):
                return self.available

        covered = asyncio.run(
            build_initial_report_followups(
                parent_payload=payload,
                release_id=payload["release_id"],
                scope=scope,
                policy_retriever=Retriever(True),
            )
        )
        self.assertEqual(
            covered,
            [
                "中南大学 03专业组的录取风险是什么？",
                "中南大学 03专业组有哪些资格限制？",
                "这份方案包含哪些院校专业组？",
            ],
        )

        uncovered = asyncio.run(
            build_initial_report_followups(
                parent_payload=payload,
                release_id=payload["release_id"],
                scope=scope,
                policy_retriever=Retriever(False),
            )
        )
        self.assertEqual(
            uncovered,
            [
                "中南大学 03专业组的录取风险是什么？",
                "为什么中南大学 03专业组属于冲档？",
                "这份方案包含哪些院校专业组？",
            ],
        )

        payload["report"]["unverified_facts"] = [
            "历史样本仅有合成数据。",
        ]
        with_data_gaps = asyncio.run(
            build_initial_report_followups(
                parent_payload=payload,
                release_id=payload["release_id"],
                scope=scope,
                policy_retriever=Retriever(False),
            )
        )
        self.assertEqual(with_data_gaps, uncovered)

    def test_policy_terms_force_retrieval_with_stable_school_identity(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
            ReportToolPlan,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        payload = _load_v024_parent_payload()
        bju = next(
            section
            for section in payload["report"]["sections"]
            if section.get("section_key") == "candidate:5001|（203）"
        )
        bju["school_id"] = "30"
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                self.queries.append(query)
                return PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        terms = (
            "资格限制",
            "章程限制",
            "体检",
            "色弱",
            "色盲",
            "单科",
            "语种",
            "选科要求",
            "限报",
        )
        for term in terms:
            with self.subTest(term=term):
                retriever = Retriever()
                model = _ScriptedModel(
                    plans=(
                        ReportToolPlan(action="READY_TO_ANSWER"),
                        ReportToolPlan(action="READY_TO_ANSWER"),
                    ),
                )
                outcome = asyncio.run(
                    ReportExplanationAgent(
                        model,
                        policy_retriever=retriever,
                    ).explain(
                        result_version=uuid4(),
                        parent_result_version=uuid4(),
                        principal_id="principal",
                        session_id=uuid4(),
                        run_id=uuid4(),
                        release_id=release_id,
                        question=(
                            f"北京工业大学 203专业组{term}是什么？"
                        ),
                        parent_payload=payload,
                        scope={
                            "province": "湖南",
                            "application_year": "2025",
                            "category": "物理类",
                            "batch": "本科批",
                        },
                    )
                )
                self.assertEqual(len(retriever.queries), 1)
                self.assertEqual(
                    retriever.queries[0].school_ids,
                    ("30",),
                )
                self.assertEqual(
                    outcome.payload["status"],
                    "INSUFFICIENT_EVIDENCE",
                )

    def test_policy_tool_uses_stable_school_id_not_enrollment_code(self):
        from app.run_lifecycle.report_explain_agent import (
            CandidateResolution,
            ReportEvidenceRegistry,
            ReportPolicyTool,
            ReportToolCall,
        )
        from rag.policy_retrieval import PolicyRetrievalResult
        from test_run_lifecycle_conversation import policy_evidence

        payload = _load_v024_parent_payload()
        release_id = payload["release_id"]

        class Retriever:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                self.queries.append(query)
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id="evidence-school-30",
                            release_id=release_id,
                            school_id="30",
                        ),
                    ),
                )

        retriever = Retriever()
        tool = ReportPolicyTool(
            retriever=retriever,
            principal_id="principal",
            release_id=release_id,
            scope={
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
            resolution=CandidateResolution(
                status="RESOLVED",
                candidate_ref="candidate:5001|（203）",
                candidate_refs=("candidate:5001|（203）",),
                candidate_labels=("北京工业大学 （203）专业组",),
                university_code="5001",
                school_id="30",
            ),
            applicable_as_of=None,
            registry=ReportEvidenceRegistry(
                release_id=release_id,
                payload=payload,
            ),
        )

        outcome = asyncio.run(
            tool.search(
                ReportToolCall(
                    name="search_bound_policy",
                    arguments={"query_text": "有哪些资格限制？"},
                )
            )
        )

        self.assertEqual(outcome.status, "FOUND")
        self.assertEqual(retriever.queries[0].school_ids, ("30",))

    def test_policy_tool_fails_closed_for_old_report_without_school_id(self):
        from app.run_lifecycle.report_explain_agent import (
            CandidateResolution,
            ReportEvidenceRegistry,
            ReportPolicyTool,
            ReportToolCall,
        )

        payload = _load_v024_parent_payload()
        class Retriever:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                self.queries.append(query)
                raise AssertionError(
                    "old report must not query policy retrieval"
                )

        retriever = Retriever()
        tool = ReportPolicyTool(
            retriever=retriever,
            principal_id="principal",
            release_id=payload["release_id"],
            scope={
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
            resolution=CandidateResolution(
                status="RESOLVED",
                candidate_ref="candidate:5001|（203）",
                candidate_refs=("candidate:5001|（203）",),
                candidate_labels=("北京工业大学 （203）专业组",),
                university_code="5001",
            ),
            applicable_as_of=None,
            registry=ReportEvidenceRegistry(
                release_id=payload["release_id"],
                payload=payload,
            ),
        )

        outcome = asyncio.run(
            tool.search(
                ReportToolCall(
                    name="search_bound_policy",
                    arguments={"query_text": "有哪些资格限制？"},
                )
            )
        )

        self.assertEqual(outcome.status, "SCOPE_MISMATCH")
        self.assertEqual(
            outcome.failure_reason,
            "POLICY_SCHOOL_IDENTITY_MISSING",
        )
        self.assertEqual(
            outcome.limitation,
            "当前报告缺少可用于匹配招生章程的学校信息，"
            "因此无法确认相关限制。",
        )
        self.assertEqual(retriever.queries, [])

    def test_prompt_contract_versions_keep_legacy_answer_v2_separate(self):
        from app.run_lifecycle.report_explain_contract import (
            report_explain_contract_identity,
        )

        legacy = report_explain_contract_identity(
            "report-explain-v1"
        )
        current = report_explain_contract_identity(
            "report-explain-v2"
        )
        clarified = report_explain_contract_identity(
            "report-explain-v3"
        )

        self.assertEqual(legacy["answer_prompt_version"], "v2")
        self.assertEqual(current["answer_prompt_version"], "v3")
        self.assertEqual(clarified["answer_prompt_version"], "v4")
        self.assertEqual(
            legacy["plan_prompt_version"],
            current["plan_prompt_version"],
        )
        self.assertEqual(
            current["plan_prompt_version"],
            clarified["plan_prompt_version"],
        )

    def test_legacy_contract_does_not_enable_new_tier_skeleton(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.3-draft"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
        question = "为什么北京工业大学（203）专业组属于稳档？"
        result_version = uuid4()
        parent_version = uuid4()
        common = {
            "result_version": result_version,
            "parent_result_version": parent_version,
            "principal_id": "principal",
            "session_id": uuid4(),
            "run_id": uuid4(),
            "release_id": payload["release_id"],
            "question": question,
            "parent_payload": payload,
            "scope": {
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
        }

        legacy = asyncio.run(
            ReportExplanationAgent(None).explain(
                **common,
                report_explain_contract_version="report-explain-v1",
            )
        )
        current = asyncio.run(
            ReportExplanationAgent(None).explain(
                **common,
                report_explain_contract_version="report-explain-v2",
            )
        )

        self.assertTrue(legacy.payload["degraded"])
        self.assertEqual(
            legacy.payload["degradation_reason"],
            "REPORT_EXPLAIN_MODEL_DISABLED",
        )
        self.assertFalse(current.payload.get("degraded", False))
        self.assertTrue(
            any(
                fact_id.endswith(".tier_conclusion")
                for fact_id in current.payload.get("fact_refs", ())
            )
        )

    def test_tier_explanation_focuses_on_question_without_internal_mechanics(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.3-draft"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )

        def answer_for(question: str) -> tuple[str, tuple[str, ...]]:
            result = asyncio.run(
                ReportExplanationAgent(None).explain(
                    result_version=uuid4(),
                    parent_result_version=uuid4(),
                    principal_id="principal",
                    session_id=uuid4(),
                    run_id=uuid4(),
                    release_id=payload["release_id"],
                    question=question,
                    parent_payload=payload,
                    scope={
                        "province": "湖南",
                        "application_year": "2025",
                        "category": "物理类",
                        "batch": "本科批",
                    },
                    report_explain_contract_version=(
                        "report-explain-v2"
                    ),
                )
            )
            return (
                result.payload["answer"],
                tuple(result.payload.get("fact_refs", ())),
            )

        bju_answer, bju_refs = answer_for(
            "为什么北京工业大学（203）专业组属于稳档？"
        )
        bju_lines = bju_answer.splitlines()
        self.assertEqual(len(bju_lines), 3)
        self.assertIn("80%保档门槛", bju_lines[1])
        self.assertIn("未达到保档最低2年要求", bju_lines[1])
        self.assertIn("估计可信度：低", bju_lines[2])
        self.assertIn("2024一年可用历史", bju_lines[2])
        self.assertNotIn("冲档20%–50%", bju_answer)
        self.assertTrue(
            any(ref.endswith(".tier_gate_reason") for ref in bju_refs)
        )

        hnu_answer, hnu_refs = answer_for(
            "为什么湖南大学01专业组属于保档，估计可信度只有中？"
        )
        hnu_lines = hnu_answer.splitlines()
        self.assertTrue(hnu_lines[1].startswith("估计可信度：中"))
        self.assertIn("0年不可估计、1年低、2年中、3年高", hnu_lines[1])
        self.assertIn("2022、2024两年可用历史", hnu_lines[1])
        self.assertIn("缺失2023年", hnu_lines[1])
        self.assertIn("历史估计概率99%", hnu_lines[2])
        self.assertIn("80%保档门槛", hnu_lines[2])
        self.assertNotIn("冲档20%–50%", hnu_answer)
        self.assertTrue(
            any(
                ref.endswith(".tier_confidence_reason")
                for ref in hnu_refs
            )
        )

        nju_answer, nju_refs = answer_for(
            "为什么南京大学01专业组历史估计概率99%仍只属于稳档？"
        )
        nju_lines = nju_answer.splitlines()
        self.assertIn("历史估计概率99%", nju_lines[1])
        self.assertIn("跨年对应关系不够稳定", nju_lines[1])
        self.assertIn("不能进入保档", nju_lines[1])
        self.assertIn("估计可信度：高", nju_lines[2])
        self.assertIn("2022、2023、2024三年可用历史", nju_lines[2])
        self.assertTrue(
            any(ref.endswith(".tier_gate_reason") for ref in nju_refs)
        )

        probability_answer, probability_refs = answer_for(
            "为什么中南大学04专业组是稳档，历史估计概率怎么算出来的？"
        )
        probability_lines = probability_answer.splitlines()
        self.assertEqual(len(probability_lines), 4)
        self.assertIn("历史估计概率57%", probability_lines[1])
        self.assertIn(
            "系统根据近3年历史录取情况估算",
            probability_lines[1],
        )
        self.assertIn("50%–80%稳档区间", probability_lines[2])
        self.assertTrue(
            any(
                ref.endswith(".tier_probability_basis")
                for ref in probability_refs
            )
        )

        internal_answer, internal_refs = answer_for(
            "中南大学04专业组的历史估计概率具体用了什么权重和公式？"
        )
        self.assertIn("历史估计概率57%", internal_answer)
        self.assertIn("主要看可用历史年份", internal_answer)
        self.assertIn(
            "具体权重、公式等内部计算参数不在对话中展开",
            internal_answer,
        )
        self.assertIn("用于复核与审计", internal_answer)
        self.assertTrue(
            any(
                ref.endswith(".tier_internal_parameter_boundary")
                for ref in internal_refs
            )
        )
        for forbidden in (
            "商业机密",
            "商业秘密",
            "无法回答",
            "不能回答",
            "命中强度",
            "时效权重",
            "加权平均",
            "原始概率",
            "1%–99%",
            "映射置信度",
            "0.59",
            "0.7",
        ):
            self.assertNotIn(forbidden, internal_answer)

        boundary_answer, boundary_refs = answer_for(
            "为什么中南大学03专业组属于冲档，而不是稳档？"
        )
        self.assertIn("20%–50%冲档区间", boundary_answer)
        self.assertNotIn("保档≥80%", boundary_answer)
        self.assertTrue(
            any(
                ref.endswith(".tier_rule_boundary")
                for ref in boundary_refs
            )
        )

        rules_answer, _ = answer_for(
            "北京工业大学（203）专业组的冲稳保怎么划分？"
        )
        self.assertIn("冲档20%–50%", rules_answer)
        self.assertIn("稳档50%–80%", rules_answer)
        self.assertIn("保档≥80%", rules_answer)

        for answer in (
            bju_answer,
            hnu_answer,
            nju_answer,
            probability_answer,
            internal_answer,
            boundary_answer,
            rules_answer,
        ):
            self.assertIn("策略分档：", answer)
            self.assertEqual(answer.count("策略分档："), 1)
            self.assertEqual(answer.count("不保证录取"), 1)
            self.assertLessEqual(len(answer), 250)
            self.assertGreaterEqual(len(answer), 100)
            for forbidden in (
                "命中强度",
                "时效权重",
                "加权平均",
                "原始概率",
                "1%–99%",
                "映射置信度",
                "0.59",
                "保档门禁",
            ):
                self.assertNotIn(forbidden, answer)

    def test_v3_explains_system_safe_guard_years_clearly(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.4"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )

        def answer_for(question: str, contract: str) -> str:
            result = asyncio.run(
                ReportExplanationAgent(None).explain(
                    result_version=uuid4(),
                    parent_result_version=uuid4(),
                    principal_id="principal",
                    session_id=uuid4(),
                    run_id=uuid4(),
                    release_id=payload["release_id"],
                    question=question,
                    parent_payload=payload,
                    scope={
                        "province": "湖南",
                        "application_year": "2025",
                        "category": "物理类",
                        "batch": "本科批",
                    },
                    report_explain_contract_version=contract,
                )
            )
            return result.payload["answer"]

        question = "为什么北京工业大学 （203）专业组属于稳档？"
        v2_answer = answer_for(question, "report-explain-v2")
        v3_answer = answer_for(question, "report-explain-v3")

        self.assertIn("未达到保档最低2年要求", v2_answer)
        self.assertIn(
            "系统要求至少有2年有效历史相互参考",
            v3_answer,
        )
        self.assertIn("以降低单一年份波动", v3_answer)
        self.assertIn("目前不满足该条件", v3_answer)
        self.assertNotIn("未达到保档最低2年要求", v3_answer)
        self.assertLessEqual(len(v3_answer), 250)

        safe_answer = answer_for(
            "湖南大学01专业组为什么属于保档，而不是稳档？",
            "report-explain-v3",
        )
        self.assertIn("至少有2年有效历史相互参考", safe_answer)
        self.assertNotIn("通过保档条件", safe_answer)

    def test_candidate_risk_question_answers_only_requested_group(self):
        payload = _load_v024_payload_with_bju_102_and_203()
        output = _explain_payload(
            payload,
            "北京工业大学 203专业组的录取风险是什么？",
        )
        answer = output["answer"]

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"])
        self.assertEqual(output["degradation_reason"], "")
        self.assertEqual(
            output["candidate_refs"],
            ["candidate:5001|（203）"],
        )
        self.assertIn("北京工业大学 203专业组", answer)
        self.assertNotIn("102", answer)
        self.assertIn("历史数据", answer)
        self.assertIn("估计可信度", answer)
        self.assertIn("滑档风险", answer)
        self.assertIn("不能进入保档", answer)
        self.assertIn("不保证录取", answer)
        self.assertIn(
            "系统要求至少有2年有效历史相互参考",
            answer,
        )
        self.assertNotIn("学校要求", answer)
        self.assertNotIn("考试院要求", answer)
        self.assertNotIn("这份方案先使用已确认的画像", answer)
        self.assertLessEqual(len(answer), 250)
        for forbidden in (
            "命中强度",
            "时效权重",
            "加权平均",
            "原始概率",
            "1%–99%",
            "映射置信度",
            "保档门禁",
        ):
            self.assertNotIn(forbidden, answer)

    def test_candidate_risk_question_does_not_use_numeric_model_draft(
        self,
    ):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportToolCall,
            ReportToolPlan,
        )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                )
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "北京工业大学 203专业组的主要风险是"
                                "历史数据不足。"
                            ),
                        ),
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "历史估计概率99%：系统目前只有2024年"
                                "历史录取数据，缺少2022、2023年数据。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        payload = _load_v024_parent_payload()
        output = _explain_payload(
            payload,
            "北京工业大学 203专业组的录取风险是什么？",
            model=model,
        )

        self.assertFalse(output["degraded"])
        self.assertEqual(output["degradation_reason"], "")
        self.assertEqual(
            output["candidate_refs"],
            ["candidate:5001|（203）"],
        )
        self.assertIn("历史数据不足", output["answer"])
        self.assertNotIn(
            "MODEL_OUTPUT_CONTAINS_DIGITS",
            output["answer"],
        )

    def test_direct_major_list_accepts_fact_only_model_answer(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportToolCall,
            ReportToolPlan,
        )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                )
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "[[fact:candidate.5001.203.identity]]"
                                "包含以下专业："
                                "[[fact:candidate.5001.203.majors]]。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        payload = _load_v026_bound_parent_payload()
        output = _explain_payload(
            payload,
            "北京工业大学 203专业组包含哪些专业？",
            model=model,
        )

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"])
        self.assertEqual(output["degradation_reason"], "")
        self.assertIn("电子信息工程", output["answer"])
        self.assertIn("软件工程", output["answer"])

    def test_pure_direct_major_list_skips_model(self):
        class UnexpectedModel:
            def __init__(self):
                self.plan_requests = []
                self.answer_requests = []

            async def plan(self, request):
                self.plan_requests.append(request)
                raise AssertionError(
                    "直接专业列表不应调用 plan 模型"
                )

            async def answer(self, request):
                self.answer_requests.append(request)
                raise AssertionError(
                    "直接专业列表不应调用 answer 模型"
                )

        model = UnexpectedModel()
        output = _explain_payload(
            _load_v026_bound_parent_payload(),
            "北京工业大学 203专业组包含哪些专业？",
            model=model,
        )

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"], output)
        self.assertIn("电子信息工程", output["answer"])
        self.assertIn("软件工程", output["answer"])
        self.assertEqual(model.plan_requests, [])
        self.assertEqual(model.answer_requests, [])

    def test_mixed_direct_major_list_still_requires_summary(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportToolCall,
            ReportToolPlan,
        )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                )
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "[[fact:candidate.5001.203.identity]]"
                                "包含以下专业："
                                "[[fact:candidate.5001.203.majors]]。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        output = _explain_payload(
            _load_v026_bound_parent_payload(),
            (
                "北京工业大学 203专业组包含哪些专业，"
                "并说明这些专业的特点是什么？"
            ),
            model=model,
        )

        self.assertTrue(output["degraded"])
        self.assertEqual(
            output["degradation_reason"],
            "MODEL_SUMMARY_REQUIRED",
        )

    def test_pure_policy_question_skips_model_when_deterministic(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )
        from test_run_lifecycle_conversation import policy_evidence

        class UnexpectedModel:
            def __init__(self):
                self.plan_requests = []
                self.answer_requests = []

            async def plan(self, request):
                self.plan_requests.append(request)
                raise AssertionError(
                    "纯政策问题不应调用 plan 模型"
                )

            async def answer(self, request):
                self.answer_requests.append(request)
                raise AssertionError(
                    "纯政策问题不应调用 answer 模型"
                )

        class Retriever:
            async def retrieve(self, query):
                return PolicyRetrievalResult(
                    status="FOUND",
                    release_id=payload_release_id,
                    evidence=(
                        policy_evidence(
                            evidence_id=(
                                "evidence-pure-policy-deterministic"
                            ),
                            release_id=payload_release_id,
                            school_id="30",
                            title=(
                                "北京工业大学2025年本科招生章程"
                            ),
                            section_path=(
                                "第四章 录取 > 第十五条"
                            ),
                            excerpt=_BJU_ARTICLE_15_EXCERPT,
                        ),
                    ),
                    diagnostics=PolicyRetrievalDiagnostics(),
                )

        payload = _load_v026_bound_parent_payload()
        payload_release_id = payload["release_id"]
        model = UnexpectedModel()
        outcome = asyncio.run(
            ReportExplanationAgent(
                model,
                policy_retriever=Retriever(),
            ).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=payload_release_id,
                question=(
                    "北京工业大学 203专业组有哪些资格限制？"
                ),
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
            )
        )
        output = outcome.payload

        self.assertEqual(output["status"], "ANSWERED")
        self.assertFalse(output["degraded"], output)
        self.assertEqual(
            output["policy_answer_routing"]["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertIn("外语单科", output["answer"])
        self.assertIn("110分", output["answer"])
        self.assertEqual(model.plan_requests, [])
        self.assertEqual(model.answer_requests, [])

    def test_fallback_keeps_requested_candidate_group(self):
        payload = _load_v024_payload_with_bju_102_and_203()
        output = _explain_payload(
            payload,
            "北京工业大学 203专业组有哪些特色？",
        )

        self.assertEqual(
            output["candidate_refs"],
            ["candidate:5001|（203）"],
        )
        self.assertNotIn("102", output["answer"])

    def test_candidate_risk_fact_contains_admission_risks(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
            ReportToolCall,
            ReportToolPlan,
        )

        model = _ScriptedModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": (
                                    "candidate:5001|（203）"
                                )
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "[[fact:candidate.5001.203.identity]]"
                                "需要注意："
                                "[[fact:candidate.5001.203.risk]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        payload = _load_v024_parent_payload()
        output = _explain_payload(
            payload,
            "北京工业大学 203专业组有哪些需要注意的？",
            model=model,
        )
        answer = output["answer"]

        self.assertFalse(output["degraded"])
        self.assertIn("估计可信度", answer)
        self.assertIn("滑档风险", answer)
        self.assertIn("不能进入保档", answer)
        self.assertNotIn("未标记该候选的专项资格提醒", answer)

    def test_whole_percent_rounding_matches_frontend_math_round(self):
        import copy

        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = copy.deepcopy(
            json.loads(
                (
                    root
                    / "data"
                    / "golden"
                    / "report-explain-hunan-2025-v0.2.3-draft"
                    / "fixtures"
                    / "parent-report.json"
                ).read_text(encoding="utf-8")
            )
        )
        for section in payload["report"]["sections"]:
            if section["section_key"] == "candidate:5001|（203）":
                section["probability"] = 0.705
                section["historical_estimation_probability"] = 0.705
                section["probability_basis"]["raw_probability"] = 0.705
                section["strategy_tier_basis"][
                    "historical_estimation_probability"
                ] = 0.705
                break

        result = asyncio.run(
            ReportExplanationAgent(None).explain(
                result_version=uuid4(),
                parent_result_version=uuid4(),
                principal_id="principal",
                session_id=uuid4(),
                run_id=uuid4(),
                release_id=payload["release_id"],
                question="为什么北京工业大学（203）专业组属于稳档？",
                parent_payload=payload,
                scope={
                    "province": "湖南",
                    "application_year": "2025",
                    "category": "物理类",
                    "batch": "本科批",
                },
                report_explain_contract_version="report-explain-v2",
            )
        )
        answer = result.payload["answer"]
        self.assertIn("历史估计概率71%", answer)
        self.assertNotIn("历史估计概率70%", answer)

    def test_normalizes_supported_statuses_and_degradation(self):
        from app.run_lifecycle.report_explanation import (
            REPORT_EXPLANATION_STATUSES,
            normalize_report_explanation_view,
        )

        parent_version = uuid4()
        for status in sorted(REPORT_EXPLANATION_STATUSES):
            result_version = uuid4()
            view = normalize_report_explanation_view(
                result_version=result_version,
                parent_result_version=parent_version,
                payload={
                    "status": status,
                    "blocks": [
                        {
                            "kind": "SUMMARY",
                            "text": f"{status} 说明",
                        }
                    ],
                    "degraded": status == "DECLINED",
                    "degradation_reason": (
                        "MODEL_UNAVAILABLE"
                        if status == "DECLINED"
                        else ""
                    ),
                    "answer": f"{status} 说明",
                },
            )

            self.assertEqual(view.status, status)
            self.assertEqual(view.blocks[0].text, f"{status} 说明")
            self.assertEqual(
                view.degraded,
                status == "DECLINED",
            )
            if status == "DECLINED":
                self.assertEqual(
                    view.degradation_reason,
                    "MODEL_UNAVAILABLE",
                )

    def test_deterministic_answer_does_not_add_generic_plan_action(self):
        from app.run_lifecycle.report_explanation import (
            build_deterministic_report_explanation,
        )

        result = build_deterministic_report_explanation(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            question="北京工业大学 102专业组是什么档位？",
            payload={
                "report": {
                    "sections": [
                        {
                            "section_key": "candidate:1111|（102）",
                            "title": "北京工业大学 （102）专业组",
                            "body": "策略分档：稳。",
                            "citations": [],
                        }
                    ]
                }
            },
        )

        self.assertEqual(result["status"], "ANSWERED")
        self.assertEqual(result["suggested_actions"], [])

    def test_normalizer_drops_legacy_generic_action_but_keeps_handoff(self):
        from app.run_lifecycle.report_explanation import (
            normalize_report_explanation_view,
        )

        handoff_id = uuid4()
        view = normalize_report_explanation_view(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            payload={
                "status": "ANSWERED",
                "blocks": [
                    {
                        "kind": "SUMMARY",
                        "text": "北京工业大学已出现在正式报告中。",
                    }
                ],
                "suggested_actions": [
                    {
                        "kind": "REVISE_PLAN",
                        "label": "调整当前方案",
                        "message_text": "我想调整当前方案",
                    },
                    {
                        "kind": "HANDOFF_REVISE_PLAN",
                        "label": "确认调整方案",
                        "handoff_id": str(handoff_id),
                    },
                ],
                "answer": "北京工业大学已出现在正式报告中。",
            },
        )

        self.assertEqual(
            [action.kind for action in view.suggested_actions],
            ["HANDOFF_REVISE_PLAN"],
        )
        self.assertEqual(
            view.suggested_actions[0].handoff_id,
            str(handoff_id),
        )

    def test_legacy_text_only_payload_remains_a_summary_block(self):
        from app.run_lifecycle.report_explanation import (
            normalize_report_explanation_view,
        )

        result_version = uuid4()
        parent_version = uuid4()
        view = normalize_report_explanation_view(
            result_version=result_version,
            parent_result_version=parent_version,
            payload={"answer": "升级前的纯文本解释。"},
        )

        self.assertEqual(view.status, "ANSWERED")
        self.assertEqual(len(view.blocks), 1)
        self.assertEqual(view.blocks[0].kind, "SUMMARY")
        self.assertEqual(view.blocks[0].text, "升级前的纯文本解释。")
        self.assertEqual(view.answer, "升级前的纯文本解释。")

    def test_normalizes_mixed_readonly_blocks_and_mode_identity(self):
        from app.run_lifecycle.report_explanation import (
            normalize_report_explanation_view,
        )

        view = normalize_report_explanation_view(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            payload={
                "effective_mode": "MIXED_READONLY",
                "schema_version": "readonly-inquiry-answer-v1",
                "status": "PARTIAL_ANSWERED",
                "blocks": [
                    {
                        "kind": "REPORT_EXPLANATION",
                        "text": "当前报告显示该专业组属于冲档。",
                    },
                    {
                        "kind": "POLICY_EXPLANATION",
                        "text": "招生章程没有找到直接相关条款。",
                        "answer_mode": "LLM_ASSISTED",
                    },
                    {
                        "kind": "BOUNDARY_NOTICE",
                        "text": "不能据此认为没有限制。",
                    },
                ],
                "answer": "当前报告显示该专业组属于冲档。",
            },
        )

        self.assertEqual(view.status, "PARTIAL_ANSWERED")
        self.assertEqual(view.effective_mode, "MIXED_READONLY")
        self.assertEqual(
            view.schema_version,
            "readonly-inquiry-answer-v1",
        )
        self.assertEqual(
            [block.kind for block in view.blocks],
            [
                "REPORT_EXPLANATION",
                "POLICY_EXPLANATION",
                "BOUNDARY_NOTICE",
            ],
        )
        self.assertEqual(
            view.blocks[1].answer_mode,
            "LLM_ASSISTED",
        )

    def test_unknown_block_answer_mode_is_not_exposed(self):
        from app.run_lifecycle.report_explanation import (
            normalize_report_explanation_view,
        )

        view = normalize_report_explanation_view(
            result_version=uuid4(),
            parent_result_version=uuid4(),
            payload={
                "status": "ANSWERED",
                "blocks": [
                    {
                        "kind": "POLICY_EXPLANATION",
                        "text": "招生章程要求。",
                        "answer_mode": "PRIVATE_VALUE",
                    },
                ],
                "answer": "招生章程要求。",
            },
        )

        self.assertEqual(view.blocks[0].answer_mode, "")


if __name__ == "__main__":
    unittest.main()
