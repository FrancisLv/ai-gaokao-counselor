"""#137：正式报告冻结概率依据，并生成可用的策略分档解释。"""
from __future__ import annotations

import asyncio
import json
from uuid import UUID, uuid4

import grpc
from api.algo.v1 import algo_pb2
from app.run_lifecycle.report_explain_agent import (
    ReportAnswerBlockDraft,
    ReportAnswerDraft,
    ReportExplainUnavailable,
    ReportToolCall,
    ReportToolPlan,
)
from psycopg.types.json import Jsonb

from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


TIER_QUESTION = "为什么北京工业大学 （203）专业组属于稳档？"


def versioned_runtime_manifest() -> dict:
    from app.run_lifecycle.release_runtime import (
        CURRENT_RELEASE_RUNTIME_CONFIG,
    )

    return {
        "runtime_config": (
            CURRENT_RELEASE_RUNTIME_CONFIG.manifest_payload()
        )
    }


class TierRewriteModel:
    def __init__(self, answer):
        self._answer = answer
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        context = json.loads(request.candidate_context_json)
        return ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(
                ReportToolCall(
                    name="get_candidate_explanation_bundle",
                    arguments={
                        "candidate_ref": context["candidate_ref"],
                    },
                ),
            ),
        )

    async def answer(self, request):
        self.answer_requests.append(request)
        item = self._answer(request)
        if isinstance(item, Exception):
            raise item
        return item


class LegacyTwoRoundModel(TierRewriteModel):
    async def plan(self, request):
        self.plan_requests.append(request)
        if len(self.plan_requests) > 1:
            return ReportToolPlan(action="READY_TO_ANSWER")
        context = json.loads(request.candidate_context_json)
        return ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(
                ReportToolCall(
                    name="get_candidate_explanation_bundle",
                    arguments={
                        "candidate_ref": context["candidate_ref"],
                    },
                ),
            ),
        )


def _missing_required_basis_answer(request):
    facts = json.loads(request.facts_json)
    conclusion = next(
        fact["fact_id"]
        for fact in facts
        if fact["fact_id"].endswith(".tier_conclusion")
    )
    return ReportAnswerDraft(
        status="ANSWERED",
        blocks=(
            ReportAnswerBlockDraft(
                kind="SUMMARY",
                text=f"结论：[[fact:{conclusion}]]",
            ),
        ),
        limitations=(),
        suggested_followups=(),
    )


def _limited_reorganization_answer(request):
    skeleton = json.loads(request.answer_skeleton_json)
    prefixes = (
        "分档结论：",
        "主要原因：",
        "补充说明：",
        "风险提示：",
    )
    return ReportAnswerDraft(
        status="ANSWERED",
        blocks=tuple(
            ReportAnswerBlockDraft(
                kind=block["kind"],
                text=(
                    prefix
                    + "[[fact:"
                    + block["fact_ids"][0]
                    + "]]"
                ),
            )
            for prefix, block in zip(prefixes, skeleton)
        ),
        limitations=(),
        suggested_followups=(),
    )


def _invented_reason_answer(request):
    skeleton = json.loads(request.answer_skeleton_json)
    return ReportAnswerDraft(
        status="ANSWERED",
        blocks=tuple(
            ReportAnswerBlockDraft(
                kind=block["kind"],
                text=(
                    ("因为学校综合实力强，" if index == 0 else "")
                    + "[[fact:"
                    + block["fact_ids"][0]
                    + "]]"
                ),
            )
            for index, block in enumerate(skeleton)
        ),
        limitations=(),
        suggested_followups=(),
    )


class BasisAwareAlgoClient(FakeAlgoClient):
    def __init__(self) -> None:
        super().__init__()
        self.candidate.candidate.university_code = "1001"
        self.candidate.candidate.university_name = "北京工业大学"
        self.candidate.candidate.major_group = "（203）"
        del self.candidate.candidate.history_data[:]
        self.candidate.candidate.history_data.extend([
            algo_pb2.AdmissionRecord(
                year=2024,
                group_min_score=610,
                group_min_rank=11707,
                total_count=313685,
                min_percentile=11707 / 313685,
                mapping_method="EXACT_CODE",
                mapping_confidence=1,
            ),
        ])
        self.candidate.prob.CopyFrom(algo_pb2.ProbEstimate(
            probability=0.99,
            method="weighted_hit",
            data_years=1,
            category="稳",
            probability_algorithm_version="weighted-hit-v2",
            probability_parameter_version="weighted-hit-v2-defaults",
            estimation_confidence="低",
            data_quality_risks=["MISSING_HISTORY_YEARS"],
            probability_basis=algo_pb2.ProbabilityBasis(
                raw_probability=1.0,
                years=[
                    algo_pb2.ProbabilityYearBasis(
                        year=2024,
                        history_percentile=11707 / 313685,
                        difference=0.05,
                        hit_strength=1.0,
                        time_weight=1.0,
                        critical=False,
                        mapping_method="EXACT_CODE",
                        mapping_confidence=1.0,
                    ),
                ],
                valid_years=[2024],
                missing_years=[2022, 2023],
                window_years=3,
                decay_factor=0.7,
                critical_margin=0.002,
                hit_strength_band_width=0.02,
                rush_threshold=0.2,
                stable_threshold=0.5,
                safe_threshold=0.8,
                min_safe_guard_years=2,
                min_mapping_confidence=0.6,
                high_confidence_years=3,
                report_year=2025,
            ),
            strategy_tier_gate=algo_pb2.StrategyTierGate(
                safe_tier_eligible=False,
                safe_guard_eligible=False,
                blocking_reasons=["INSUFFICIENT_HISTORY_YEARS"],
            ),
        ))

    async def EstimateProb(self, request):
        reply = await super().EstimateProb(request)
        reply.basis.probability_algorithm_version = "weighted-hit-v2"
        reply.basis.probability_parameter_version = (
            "weighted-hit-v2-defaults"
        )
        return reply


class ThreeYearStableAlgoClient(BasisAwareAlgoClient):
    def __init__(self) -> None:
        super().__init__()
        del self.candidate.candidate.history_data[:]
        self.candidate.candidate.history_data.extend(
            [
                algo_pb2.AdmissionRecord(
                    year=year,
                    group_min_score=600 + index,
                    group_min_rank=14000 - index * 300,
                    total_count=313685,
                    min_percentile=(
                        14000 - index * 300
                    )
                    / 313685,
                    mapping_method="EXACT_CODE",
                    mapping_confidence=1,
                )
                for index, year in enumerate(
                    (2022, 2023, 2024)
                )
            ]
        )
        self.candidate.prob.CopyFrom(
            algo_pb2.ProbEstimate(
                probability=0.78,
                method="weighted_hit",
                data_years=3,
                category="稳",
                probability_algorithm_version="weighted-hit-v2",
                probability_parameter_version=(
                    "weighted-hit-v2-defaults"
                ),
                estimation_confidence="高",
                probability_basis=algo_pb2.ProbabilityBasis(
                    raw_probability=0.78,
                    years=[
                        algo_pb2.ProbabilityYearBasis(
                            year=2024,
                            history_percentile=0.04,
                            difference=0.03,
                            hit_strength=1.0,
                            time_weight=1.0,
                            mapping_method="EXACT_CODE",
                            mapping_confidence=1.0,
                        ),
                        algo_pb2.ProbabilityYearBasis(
                            year=2023,
                            history_percentile=0.04,
                            difference=0.02,
                            hit_strength=0.8,
                            time_weight=0.7,
                            mapping_method="EXACT_CODE",
                            mapping_confidence=1.0,
                        ),
                        algo_pb2.ProbabilityYearBasis(
                            year=2022,
                            history_percentile=0.04,
                            difference=0.01,
                            hit_strength=0.6,
                            time_weight=0.49,
                            mapping_method="EXACT_CODE",
                            mapping_confidence=1.0,
                        ),
                    ],
                    valid_years=[2022, 2023, 2024],
                    missing_years=[],
                    window_years=3,
                    decay_factor=0.7,
                    critical_margin=0.002,
                    hit_strength_band_width=0.02,
                    rush_threshold=0.2,
                    stable_threshold=0.5,
                    safe_threshold=0.8,
                    min_safe_guard_years=2,
                    min_mapping_confidence=0.6,
                    high_confidence_years=3,
                    report_year=2025,
                ),
                strategy_tier_gate=algo_pb2.StrategyTierGate(
                    safe_tier_eligible=True,
                    safe_guard_eligible=True,
                ),
            )
        )


class ThresholdDriftAlgoClient(BasisAwareAlgoClient):
    async def EstimateProb(self, request):
        reply = await super().EstimateProb(request)
        for candidate in (
            *reply.rush_candidates,
            *reply.stable_candidates,
            *reply.safe_candidates,
        ):
            candidate.prob.probability_basis.safe_threshold = 0.81
        return reply


class FormalReportBasisLifecycleTests(RunLifecyclePostgresTest):
    @staticmethod
    def profile():
        from app.run_lifecycle import StructuredProfileInput

        return StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )

    async def _seed_versioned_release(self) -> str:
        return await self.seed_release(
            release_id=f"rel-vp-{uuid4().hex}",
            manifest=versioned_runtime_manifest(),
        )

    async def test_v2_release_rejects_threshold_identity_drift(self):
        await self._seed_versioned_release()
        completed = await self._run_formal_parent(
            principal_id="principal-threshold-drift",
            algo_client=ThresholdDriftAlgoClient(),
        )

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(
            completed.terminal_reason,
            "VALIDATION_FAILED",
        )

    async def test_legacy_release_rejects_v2_algorithm_response(self):
        await self.seed_release()
        completed = await self._run_formal_parent(
            principal_id="principal-legacy-version-drift",
            algo_client=BasisAwareAlgoClient(),
        )

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(
            completed.terminal_reason,
            "VALIDATION_FAILED",
        )

    async def test_formal_report_exposes_frozen_probability_basis_through_get_run(
        self,
    ):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self._seed_versioned_release()
        algo = BasisAwareAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="report-basis-worker",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report-basis",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="report-basis-parent",
            )
        )
        waiting = await self._wait_for_interrupt(
            lifecycle,
            submitted.run_id,
            principal_id="principal-report-basis",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report-basis",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="report-basis-confirm",
            )
        )
        completed = await self._wait_for_terminal(
            lifecycle,
            submitted.run_id,
            principal_id="principal-report-basis",
        )
        await worker.stop()

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertIsNotNone(completed.formal_result)
        estimate_request = next(
            request
            for name, request in algo.calls
            if name == "EstimateProb"
        )
        self.assertEqual(
            estimate_request.probability_algorithm_version,
            "weighted-hit-v2",
        )
        self.assertEqual(
            estimate_request.probability_parameter_version,
            "weighted-hit-v2-defaults",
        )
        candidate = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "candidate:1001|（203）"
        )
        self.assertEqual(candidate["probability"], 0.99)
        self.assertEqual(
            candidate["historical_estimation_probability"],
            0.99,
        )
        self.assertEqual(candidate["estimation_confidence"], "低")
        self.assertEqual(
            candidate["data_quality_risks"],
            ["MISSING_HISTORY_YEARS"],
        )
        self.assertEqual(
            candidate["probability_algorithm_version"],
            "weighted-hit-v2",
        )
        self.assertEqual(
            candidate["probability_parameter_version"],
            "weighted-hit-v2-defaults",
        )
        self.assertEqual(candidate["probability_basis"]["raw_probability"], 1)
        self.assertEqual(
            candidate["probability_basis"]["valid_years"],
            [2024],
        )
        self.assertEqual(
            candidate["probability_basis"]["missing_years"],
            [2022, 2023],
        )
        self.assertEqual(
            candidate["strategy_tier_gate"]["blocking_reasons"],
            ["INSUFFICIENT_HISTORY_YEARS"],
        )
        self.assertEqual(
            candidate["strategy_tier_basis"]["strategy_tier"],
            "稳",
        )
        self.assertEqual(
            candidate["strategy_tier_basis"]["thresholds"],
            {
                "rush_min": 0.2,
                "stable_min": 0.5,
                "safe_min": 0.8,
            },
        )

        from api.orchestrator.v1 import orchestrator_pb2 as pb
        from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
        from app.server import OrchestratorServicer

        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        reply = await pb_grpc.OrchestratorStub(channel).GetRun(
            pb.GetRunRequest(run_id=str(submitted.run_id)),
            metadata=(("x-principal-id", "principal-report-basis"),),
        )
        rpc_candidate = next(
            section
            for section in reply.formal_result.report.sections
            if section.section_key == "candidate:1001|（203）"
        )
        self.assertEqual(
            rpc_candidate.section_key,
            "candidate:1001|（203）",
        )
        self.assertAlmostEqual(
            rpc_candidate.historical_estimation_probability,
            0.99,
        )
        self.assertEqual(
            rpc_candidate.estimation_confidence,
            "低",
        )
        self.assertEqual(
            list(rpc_candidate.data_quality_risks),
            ["MISSING_HISTORY_YEARS"],
        )
        self.assertEqual(
            rpc_candidate.probability_algorithm_version,
            "weighted-hit-v2",
        )
        self.assertEqual(
            rpc_candidate.probability_parameter_version,
            "weighted-hit-v2-defaults",
        )
        self.assertAlmostEqual(
            rpc_candidate.probability_basis.raw_probability,
            1,
        )
        self.assertEqual(
            list(
                rpc_candidate.probability_basis.missing_years
            ),
            [2022, 2023],
        )
        self.assertEqual(
            list(
                rpc_candidate.strategy_tier_gate.blocking_reasons
            ),
            ["INSUFFICIENT_HISTORY_YEARS"],
        )
        self.assertAlmostEqual(
            rpc_candidate.strategy_tier_basis.thresholds.safe_min,
            0.8,
        )
        self.assertEqual(
            list(
                reply.formal_result.report.probability_algorithm_versions
            ),
            ["weighted-hit-v2"],
        )

    async def test_why_tier_question_returns_useful_deterministic_skeleton(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-tier-skeleton",
        )
        model = TierRewriteModel(
            lambda request: ReportAnswerDraft(
                status="ANSWERED",
                blocks=(
                    ReportAnswerBlockDraft(
                        kind="SUMMARY",
                        text=(
                            "北京工业大学（203）专业组综合实力强，"
                            "属于稳档，录取概率 99%。"
                        ),
                    ),
                ),
                limitations=("该专业组保证录取。",),
                suggested_followups=(),
            )
        )
        view, _ = await self._explain_tier_question(
            "principal-tier-skeleton",
            parent=parent,
            model=model,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertEqual(explanation.degradation_reason, "")
        self.assertIn("candidate:1001|（203）", explanation.candidate_refs)
        self.assertIn("策略分档：稳", explanation.answer)
        self.assertNotIn("综合实力强", explanation.answer)
        self.assertNotIn("该专业组保证录取", explanation.answer)
        self.assertIn("80%", explanation.answer)
        self.assertIn("99%", explanation.answer)
        self.assertIn("2024", explanation.answer)
        self.assertIn("2024一年可用历史", explanation.answer)
        self.assertNotIn("命中强度", explanation.answer)
        self.assertNotIn("时效权重", explanation.answer)
        self.assertNotIn("原始概率", explanation.answer)
        self.assertNotIn("1%–99%", explanation.answer)
        self.assertIn("2022", explanation.answer)
        self.assertIn("2023", explanation.answer)
        self.assertIn("估计可信度", explanation.answer)
        self.assertIn("低", explanation.answer)
        self.assertIn("缺失2022、2023年", explanation.answer)
        self.assertIn("保档", explanation.answer)
        self.assertIn("稳拿保底", explanation.answer)
        self.assertIn("不保证录取", explanation.answer)
        self.assertNotIn("冲档20%–50%", explanation.answer)
        self.assertEqual(
            explanation.answer.count("策略分档："),
            1,
        )
        self.assertEqual(
            explanation.answer.count("不保证录取"),
            1,
        )
        self.assertLessEqual(len(explanation.answer), 250)
        self.assertLessEqual(len(explanation.blocks), 4)
        self.assertEqual(len(model.answer_requests), 2)
        self.assertEqual(
            model.answer_requests[0].report_explain_contract_version,
            "report-explain-v3",
        )

    async def test_old_report_keeps_original_tier_and_reports_missing_basis(
        self,
    ):
        release_id = await self._seed_versioned_release()
        parent = await self._publish_legacy_two_group_formal(
            principal_id="principal-old-report",
            release_id=release_id,
        )
        view, lifecycle = await self._explain_tier_question(
            "principal-old-report",
            parent=parent,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertEqual(
            explanation.candidate_refs,
            ("candidate:1001|（203）",),
        )
        self.assertIn("策略分档：稳", explanation.answer)
        self.assertIn("历史估计概率75%", explanation.answer)
        self.assertIn("该报告未记录分档依据", explanation.answer)
        self.assertIn("不能按当前算法配置反推", explanation.answer)
        self.assertNotIn("分档规则：", explanation.answer)
        self.assertFalse(explanation.degraded)

        parent_view = await lifecycle.GetRun(
            principal_id="principal-old-report",
            run_id=parent.run_id,
        )
        old_sections = parent_view.result_payload["report"]["sections"]
        old_203 = next(
            section
            for section in old_sections
            if section["section_key"] == "candidate:1001|（203）"
        )
        self.assertEqual(old_203["probability"], 0.75)
        self.assertEqual(old_203["strategy_tier"], "稳")
        self.assertNotIn("probability_basis", old_203)

    async def test_legacy_release_uses_legacy_explanation_contract(self):
        parent = await self._publish_legacy_two_group_formal(
            principal_id="principal-legacy-contract",
        )
        model = LegacyTwoRoundModel(
            lambda request: ReportExplainUnavailable(
                "legacy-contract-observed"
            )
        )
        await self._explain_tier_question(
            "principal-legacy-contract",
            parent=parent,
            model=model,
        )

        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(
            {
                request.report_explain_contract_version
                for request in model.plan_requests
            },
            {"report-explain-v1"},
        )
        self.assertEqual(len(model.answer_requests), 1)
        self.assertEqual(
            model.answer_requests[0].report_explain_contract_version,
            "report-explain-v1",
        )
        self.assertEqual(
            model.answer_requests[0].answer_skeleton_json,
            "[]",
        )

    async def test_tier_explanation_rejects_model_answer_missing_required_basis(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-incomplete-tier-rewrite",
        )
        model = TierRewriteModel(_missing_required_basis_answer)
        view, _ = await self._explain_tier_question(
            "principal-incomplete-tier-rewrite",
            parent=parent,
            model=model,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertIn("80%", explanation.answer)
        self.assertIn("历史估计概率99%", explanation.answer)
        self.assertIn("估计可信度：低", explanation.answer)
        self.assertIn("不保证录取", explanation.answer)
        self.assertNotIn("[[fact:", explanation.answer)
        self.assertLessEqual(len(explanation.blocks), 4)
        self.assertEqual(len(model.answer_requests), 1)

    async def test_tier_explanation_publishes_limited_model_reorganization(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-valid-tier-rewrite",
        )
        model = TierRewriteModel(_limited_reorganization_answer)
        view, _ = await self._explain_tier_question(
            "principal-valid-tier-rewrite",
            parent=parent,
            model=model,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertTrue(explanation.answer.startswith("分档结论："))
        self.assertIn("主要原因：", explanation.answer)
        self.assertIn("补充说明：", explanation.answer)
        self.assertNotIn("命中强度", explanation.answer)
        self.assertIn("80%", explanation.answer)
        self.assertIn("历史估计概率99%", explanation.answer)
        self.assertIn("不保证录取", explanation.answer)
        self.assertEqual(len(explanation.blocks), 3)
        self.assertEqual(len(model.answer_requests), 1)
        skeleton = json.loads(
            model.answer_requests[0].answer_skeleton_json
        )
        self.assertEqual(len(skeleton), 3)
        self.assertTrue(
            all(block["fact_ids"] for block in skeleton)
        )
        self.assertTrue(skeleton[0]["focus"] is False)
        self.assertTrue(skeleton[1]["focus"] is True)

    async def test_tier_explanation_rejects_model_invented_reason(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-invented-tier-reason",
        )
        view, _ = await self._explain_tier_question(
            "principal-invented-tier-reason",
            parent=parent,
            model=TierRewriteModel(_invented_reason_answer),
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertNotIn("学校综合实力强", explanation.answer)
        self.assertNotIn("分档规则：", explanation.answer)
        self.assertIn("80%保档门槛", explanation.answer)
        self.assertIn(
            "系统要求至少有2年有效历史相互参考",
            explanation.answer,
        )
        self.assertIn("目前不满足该条件", explanation.answer)
        self.assertIn("历史估计概率99%", explanation.answer)

    async def test_tier_explanation_uses_skeleton_when_model_rewrite_fails(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-tier-model-failure",
        )
        view, _ = await self._explain_tier_question(
            "principal-tier-model-failure",
            parent=parent,
            model=TierRewriteModel(
                lambda request: ReportExplainUnavailable(
                    "MODEL_BUDGET_EXHAUSTED"
                )
            ),
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertTrue(explanation.degraded)
        self.assertEqual(
            explanation.degradation_reason,
            "MODEL_BUDGET_EXHAUSTED",
        )
        self.assertIn("80%保档门槛", explanation.answer)
        self.assertIn(
            "系统要求至少有2年有效历史相互参考",
            explanation.answer,
        )
        self.assertIn("目前不满足该条件", explanation.answer)
        self.assertIn("历史估计概率99%", explanation.answer)
        self.assertIn("不保证录取", explanation.answer)
        self.assertNotIn("本次回答使用安全降级内容", explanation.answer)

    async def test_three_year_tier_explanation_stays_within_length_budget(
        self,
    ):
        await self._seed_versioned_release()
        parent = await self._generate_formal_parent(
            principal_id="principal-three-year-tier",
            algo_client=ThreeYearStableAlgoClient(),
        )
        view, _ = await self._explain_tier_question(
            "principal-three-year-tier",
            parent=parent,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertIn("50%–80%稳档区间", explanation.answer)
        self.assertNotIn("命中强度", explanation.answer)
        self.assertNotIn("时效权重", explanation.answer)
        self.assertNotIn("加权平均", explanation.answer)
        self.assertIn("估计可信度：高", explanation.answer)
        self.assertIn("2022、2023、2024三年可用历史", explanation.answer)
        self.assertNotIn("冲档20%–50%", explanation.answer)
        self.assertGreaterEqual(len(explanation.answer), 100)
        self.assertLessEqual(len(explanation.answer), 250)
        self.assertLessEqual(len(explanation.blocks), 4)

    async def _generate_formal_parent(
        self,
        *,
        principal_id: str,
        algo_client=None,
    ):
        completed = await self._run_formal_parent(
            principal_id=principal_id,
            algo_client=algo_client,
        )
        self.assertEqual(completed.state, "SUCCEEDED")
        return completed

    async def _run_formal_parent(
        self,
        *,
        principal_id: str,
        algo_client=None,
    ):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner=f"{principal_id}-worker",
            algo_client=algo_client or BasisAwareAlgoClient(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key=f"{principal_id}-parent",
            )
        )
        waiting = await self._wait_for_interrupt(
            lifecycle,
            submitted.run_id,
            principal_id=principal_id,
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id=principal_id,
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key=f"{principal_id}-confirm",
            )
        )
        completed = await self._wait_for_terminal(
            lifecycle,
            submitted.run_id,
            principal_id=principal_id,
        )
        await worker.stop()
        return completed

    async def _explain_tier_question(
        self,
        principal_id: str,
        *,
        parent,
        model=None,
    ):
        from app.run_lifecycle import RunLifecycle

        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner=f"{principal_id}-explain-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        submission = await lifecycle.SubmitConversationMessage(
            principal_id=principal_id,
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent.result.result_version,
            message_text=TIER_QUESTION,
            idempotency_key=f"{principal_id}-question",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id=principal_id,
            run_id=submission.run_id,
        )
        return view, lifecycle

    async def _publish_legacy_two_group_formal(
        self,
        *,
        principal_id: str,
        release_id: str | None = None,
    ):
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.profile import build_profile_fields

        if release_id is None:
            release_id = await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=612,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key=f"{principal_id}-plan",
            )
        )
        profile_version = uuid4()
        result_version = uuid4()
        conn = await self._connect()
        try:
            parent = await (
                await conn.execute(
                    "SELECT task_input FROM run WHERE run_id = %s",
                    (submitted.run_id,),
                )
            ).fetchone()
            fields = build_profile_fields(
                StructuredProfileInput(**parent["task_input"])
            )
            await conn.execute(
                """
                INSERT INTO profile_revision (
                    profile_version, session_id, run_id, revision_no,
                    lifecycle, fields, confirmed_at
                )
                VALUES (%s, %s, %s, 1, 'CONFIRMED', %s, NOW())
                """,
                (
                    profile_version,
                    submitted.session_id,
                    submitted.run_id,
                    Jsonb(fields),
                ),
            )
            sections = []
            for group, final_rank in (("102", 1), ("（203）", 2)):
                sections.append(
                    {
                        "section_key": f"candidate:1001|{group}",
                        "title": f"{final_rank}. 北京工业大学 {group}专业组",
                        "body": (
                            f"院校：北京工业大学 {group}专业组，"
                            "院校代码 1001。录取概率约 75%，"
                            "策略分档：稳。"
                        ),
                        "citations": [],
                        "history": [],
                        "majors": [],
                        "plan_count": 20,
                        "probability": 0.75,
                        "strategy_tier": "稳",
                        "final_rank": final_rank,
                        "university_code": "1001",
                        "university_name": "北京工业大学",
                        "major_group": group,
                    }
                )
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    source_package_sha256, evidence_package_sha256,
                    verification_report_sha256
                )
                VALUES (
                    %s, %s, %s, %s, 'V1_FORMAL', %s,
                    '[]'::jsonb, '[]'::jsonb, %s, %s, %s
                )
                """,
                (
                    result_version,
                    submitted.run_id,
                    release_id,
                    profile_version,
                    Jsonb(
                        {
                            "report": {
                                "sections": sections,
                                "unverified_facts": [],
                                "disclaimer": "本报告仅供决策参考。",
                                "no_admission_guarantee": "不保证录取。",
                            },
                            "risk_notice": "概率为历史估计。",
                            "disclaimer": "本报告仅供决策参考。",
                            "no_admission_guarantee": "不保证录取。",
                        }
                    ),
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result_state_event (
                    result_version, status, reason
                )
                VALUES (%s, 'ACTIVE', NULL)
                """,
                (result_version,),
            )
            await conn.execute(
                """
                UPDATE run
                SET state = 'SUCCEEDED',
                    stage = 'FORMAL_READY',
                    confirmed_profile_version = %s,
                    result_version = %s,
                    result_kind = 'V1_FORMAL',
                    state_version = state_version + 1
                WHERE run_id = %s
                """,
                (profile_version, result_version, submitted.run_id),
            )
        finally:
            await conn.close()
        return await lifecycle.GetRun(
            principal_id=principal_id,
            run_id=submitted.run_id,
        )

    async def _wait_for_interrupt(
        self,
        lifecycle,
        run_id,
        *,
        principal_id,
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if (
                view.state == "WAITING_HITL"
                and view.current_interrupt is not None
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail("等待画像确认超时")

    async def _wait_for_terminal(
        self,
        lifecycle,
        run_id,
        *,
        principal_id,
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if view.state in {
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
                "BLOCKED",
                "EXPIRED",
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail("等待正式报告完成超时")
