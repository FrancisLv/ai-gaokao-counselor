"""授权真实报告解释评测执行器的离线安全约束。"""
from __future__ import annotations

import asyncio
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import UUID


ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "scripts", ROOT / "services" / "orchestrator"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import run_report_explain_real_eval as RUNNER  # noqa: E402
from eval.report_explain_eval import (  # noqa: E402
    load_report_explain_eval_dataset,
)


DATASET = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.3-rel_vp_d5061c4067507029d069c417"
)
DATASET_V025 = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.5-draft"
)


class _LedgerResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _LedgerConnection:
    def __init__(
        self,
        *,
        attempts: int = 0,
        cost: int = 0,
        tokens: int = 0,
        unknown_usage: int = 0,
    ):
        self._attempts = attempts
        self._cost = cost
        self._tokens = tokens
        self._unknown_usage = unknown_usage

    def execute(self, _sql, _params=()):
        return _LedgerResult({
            "attempts": self._attempts,
            "cost_micro_cny": self._cost,
            "tokens": self._tokens,
            "unknown_usage": self._unknown_usage,
            "calls": 0,
        })


class _ScriptedPlanModel:
    def __init__(self):
        self.plans = []

    async def plan(self, request):
        from app.run_lifecycle.report_explain_agent import (
            ReportToolPlan,
        )

        self.plans.append(request)
        return ReportToolPlan(action="READY_TO_ANSWER")

    async def answer(self, _request):
        raise AssertionError(
            "无证据政策问题不应调用回答模型"
        )


class _RecordingNoEvidenceRetriever:
    def __init__(self):
        self.queries = []

    async def retrieve(self, query):
        from rag.policy_retrieval import PolicyRetrievalResult

        self.queries.append(query)
        return PolicyRetrievalResult(
            status="NO_EVIDENCE",
            release_id=query.release_id,
        )


class ReportExplainRealEvalRunnerTests(unittest.TestCase):
    def test_policy_cases_require_retrieval_and_use_per_case_scope(self):
        dataset = load_report_explain_eval_dataset(DATASET_V025)
        cases = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertTrue(
            RUNNER.dataset_requires_policy_retrieval(dataset)
        )
        self.assertEqual(
            RUNNER.evaluation_scope_for_case(cases["rex-219"]),
            {
                "province": "湖南",
                "application_year": "2026",
                "category": "物理类",
                "batch": "本科批",
            },
        )
        self.assertEqual(
            RUNNER.evaluation_scope_for_case(cases["rex-213"]),
            {
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
        )

        legacy = load_report_explain_eval_dataset(DATASET)
        self.assertFalse(
            RUNNER.dataset_requires_policy_retrieval(legacy)
        )
        self.assertEqual(
            RUNNER.evaluation_scope_for_case(legacy.cases[0]),
            RUNNER.REPORT_EXPLAIN_SCOPE,
        )

    def test_policy_dataset_requires_a_real_policy_retriever(self):
        dataset = load_report_explain_eval_dataset(DATASET_V025)
        case = dataset.cases[-1]
        binding = {
            "release_id": dataset.manifest["release_id"],
            "principal_id": "eval-policy",
            "session_id": "session-policy",
            "parent_result_version": "parent-policy",
            "case_runs": {
                case["case_id"]: {
                    "run_id": "run-policy",
                    "result_version": "result-policy",
                },
            },
        }

        with self.assertRaisesRegex(
            RuntimeError,
            "真实政策检索器",
        ):
            asyncio.run(
                RUNNER._execute_cases(
                    dataset=dataset,
                    binding=binding,
                    conn=_LedgerConnection(),
                    llm_gateway="unused",
                    max_provider_attempts=50,
                    cost_limit_micro_cny=1_500_000,
                    token_limit=1_000_000,
                    report_explain_contract_version=(
                        "report-explain-v3"
                    ),
                )
            )

    def test_policy_case_execution_injects_retriever_and_scope(self):
        from eval.report_explain_eval import (
            ReportExplainEvalDataset,
        )

        loaded = load_report_explain_eval_dataset(DATASET_V025)
        case = next(
            item
            for item in loaded.cases
            if item["case_id"] == "rex-219"
        )
        dataset = ReportExplainEvalDataset(
            manifest=loaded.manifest,
            cases=(case,),
            parent_report=loaded.parent_report,
            eligibility_artifact=loaded.eligibility_artifact,
            policy_evidence=loaded.policy_evidence,
        )
        binding = {
            "release_id": dataset.manifest["release_id"],
            "principal_id": "eval-policy",
            "session_id": str(UUID(int=1)),
            "parent_result_version": str(UUID(int=2)),
            "case_runs": {
                case["case_id"]: {
                    "run_id": str(UUID(int=3)),
                    "result_version": str(UUID(int=4)),
                },
            },
        }
        model = _ScriptedPlanModel()
        retriever = _RecordingNoEvidenceRetriever()

        outcomes = asyncio.run(
            RUNNER._execute_cases(
                dataset=dataset,
                binding=binding,
                conn=_LedgerConnection(),
                llm_gateway="unused",
                max_provider_attempts=50,
                cost_limit_micro_cny=1_500_000,
                token_limit=1_000_000,
                report_explain_contract_version=(
                    "report-explain-v3"
                ),
                model=model,
                policy_retriever=retriever,
            )
        )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(
            outcomes[0].explanation_status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(len(retriever.queries), 1)
        query = retriever.queries[0]
        self.assertEqual(query.release_id, binding["release_id"])
        self.assertEqual(query.school_ids, ("30",))
        self.assertEqual(query.scope.application_year, 2026)
        self.assertEqual(query.scope.province, "湖南")
        self.assertEqual(query.scope.category, "物理类")
        self.assertEqual(query.scope.batch, "本科批")

    def test_no_evidence_case_runs_at_exhausted_provider_attempts(self):
        from eval.report_explain_eval import (
            ReportExplainEvalDataset,
        )

        loaded = load_report_explain_eval_dataset(DATASET_V025)
        case = next(
            item
            for item in loaded.cases
            if item["case_id"] == "rex-219"
        )
        dataset = ReportExplainEvalDataset(
            manifest=loaded.manifest,
            cases=(case,),
            parent_report=loaded.parent_report,
            eligibility_artifact=loaded.eligibility_artifact,
            policy_evidence=loaded.policy_evidence,
        )
        binding = {
            "release_id": dataset.manifest["release_id"],
            "principal_id": "eval-policy",
            "session_id": str(UUID(int=1)),
            "parent_result_version": str(UUID(int=2)),
            "case_runs": {
                case["case_id"]: {
                    "run_id": str(UUID(int=3)),
                    "result_version": str(UUID(int=4)),
                },
            },
        }
        model = _ScriptedPlanModel()
        outcomes = asyncio.run(
            RUNNER._execute_cases(
                dataset=dataset,
                binding=binding,
                conn=_LedgerConnection(attempts=50),
                llm_gateway="unused",
                max_provider_attempts=50,
                cost_limit_micro_cny=1_500_000,
                token_limit=1_000_000,
                report_explain_contract_version=(
                    "report-explain-v3"
                ),
                model=model,
                policy_retriever=_RecordingNoEvidenceRetriever(),
            )
        )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(
            outcomes[0].explanation_status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(model.plans, [])

    def test_budget_exhaustion_stops_before_next_model_call(self):
        from eval.report_explain_eval import (
            ReportExplainEvalDataset,
        )

        loaded = load_report_explain_eval_dataset(DATASET)
        case = dict(loaded.cases[0])
        case["question"] = (
            "北京工业大学 203专业组包含哪些专业？"
        )
        dataset = ReportExplainEvalDataset(
            manifest=loaded.manifest,
            cases=(case,),
            parent_report=loaded.parent_report,
            eligibility_artifact=loaded.eligibility_artifact,
            policy_evidence=loaded.policy_evidence,
        )
        binding = {
            "release_id": dataset.manifest["release_id"],
            "principal_id": "eval-report",
            "session_id": str(UUID(int=1)),
            "parent_result_version": str(UUID(int=2)),
            "case_runs": {
                case["case_id"]: {
                    "run_id": str(UUID(int=3)),
                    "result_version": str(UUID(int=4)),
                },
            },
        }
        model = _ScriptedPlanModel()
        with self.assertRaisesRegex(
            RuntimeError,
            "MODEL_BUDGET_EXHAUSTED",
        ):
            asyncio.run(
                RUNNER._execute_cases(
                    dataset=dataset,
                    binding=binding,
                    conn=_LedgerConnection(attempts=50),
                    llm_gateway="unused",
                    max_provider_attempts=50,
                    cost_limit_micro_cny=1_500_000,
                    token_limit=1_000_000,
                    report_explain_contract_version=(
                        "report-explain-v3"
                    ),
                    model=model,
                )
            )
        self.assertEqual(model.plans, [])

    def test_real_execution_refuses_unsigned_dataset(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "outcomes.jsonl"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                exit_code = RUNNER.main([
                    "--dataset",
                    str(DATASET_V025),
                    "--dsn",
                    "postgresql://unused",
                    "--llm-gateway",
                    "127.0.0.1:1",
                    "--output",
                    str(output),
                ])
            output_exists = output.exists()

        self.assertEqual(exit_code, 1)
        self.assertIn("SIGNED_OFF", stderr.getvalue())
        self.assertFalse(output_exists)

    def test_binding_is_stable_and_release_bound(self):
        dataset = load_report_explain_eval_dataset(DATASET)
        first = RUNNER.evaluation_binding(
            dataset,
            batch_id="batch-1",
        )
        second = RUNNER.evaluation_binding(
            dataset,
            batch_id="batch-1",
        )
        different_batch = RUNNER.evaluation_binding(
            dataset,
            batch_id="batch-2",
        )
        self.assertEqual(first, second)
        self.assertNotEqual(
            first["session_id"],
            different_batch["session_id"],
        )
        self.assertEqual(
            set(first["case_runs"]),
            set(different_batch["case_runs"]),
        )
        self.assertTrue(
            {
                item["run_id"]
                for item in first["case_runs"].values()
            }.isdisjoint(
                {
                    item["run_id"]
                    for item in different_batch[
                        "case_runs"
                    ].values()
                }
            )
        )
        self.assertEqual(
            first["release_id"],
            "rel_vp_d5061c4067507029d069c417",
        )
        self.assertEqual(
            first["principal_id"],
            (
                "eval:report-explain:"
                "rel_vp_d5061c4067507029d069c417"
            ),
        )
        self.assertEqual(len(first["case_runs"]), 12)
        self.assertEqual(
            len(
                {
                    item["run_id"]
                    for item in first["case_runs"].values()
                }
            ),
            12,
        )

    def test_limits_cannot_exceed_authorized_caps(self):
        RUNNER.validate_run_limits(
            max_provider_attempts=50,
            cost_limit_micro_cny=1_500_000,
            token_limit=1_000_000,
        )
        with self.assertRaisesRegex(ValueError, "provider"):
            RUNNER.validate_run_limits(
                max_provider_attempts=51,
                cost_limit_micro_cny=1_500_000,
                token_limit=1_000_000,
            )
        with self.assertRaisesRegex(ValueError, "cost_limit"):
            RUNNER.validate_run_limits(
                max_provider_attempts=50,
                cost_limit_micro_cny=1_500_001,
                token_limit=1_000_000,
            )
        with self.assertRaisesRegex(ValueError, "token"):
            RUNNER.validate_run_limits(
                max_provider_attempts=50,
                cost_limit_micro_cny=1_500_000,
                token_limit=1_000_001,
            )

    def test_active_binding_exports_exact_gateway_budget_policy(self):
        dataset = load_report_explain_eval_dataset(DATASET)
        binding = RUNNER.evaluation_binding(
            dataset,
            batch_id="active-revalidation",
            evaluation_target="active",
        )
        policy = RUNNER.gateway_evaluation_policy(
            dataset,
            batch_id="active-revalidation",
            evaluation_target="active",
            max_provider_attempts=50,
            cost_limit_micro_cny=1_500_000,
            token_limit=1_000_000,
        )

        self.assertEqual(binding["evaluation_target"], "active")
        self.assertEqual(
            policy,
            {
                "release_id": binding["release_id"],
                "principal_id": binding["principal_id"],
                "session_ids": [binding["session_id"]],
                "roles": ["report_explain"],
                "max_provider_attempts": 50,
                "max_cost_micro_cny": 1_500_000,
                "max_tokens": 1_000_000,
            },
        )

    def test_active_bound_dataset_cannot_run_as_staging(self):
        from eval.report_explain_eval import (
            ReportExplainEvalDataset,
        )

        loaded = load_report_explain_eval_dataset(DATASET)
        manifest = dict(loaded.manifest)
        manifest["evaluation_target"] = "active"
        bound = ReportExplainEvalDataset(
            manifest=manifest,
            cases=loaded.cases,
            parent_report=loaded.parent_report,
            eligibility_artifact=loaded.eligibility_artifact,
            policy_evidence=loaded.policy_evidence,
        )

        with self.assertRaisesRegex(
            ValueError,
            "绑定目标不一致",
        ):
            RUNNER.dataset_evaluation_target(
                bound,
                "staging",
            )
        self.assertEqual(
            RUNNER.dataset_evaluation_target(
                bound,
                "active",
            ),
            "active",
        )

    def test_invalid_batch_id_is_rejected(self):
        dataset = load_report_explain_eval_dataset(DATASET)
        with self.assertRaisesRegex(ValueError, "batch_id"):
            RUNNER.evaluation_binding(
                dataset,
                batch_id="../escape",
            )

    def test_real_outcome_remains_pending_human_review(self):
        outcome = RUNNER.build_real_outcome(
            case_id="case-1",
            payload={
                "status": "ANSWERED",
                "degraded": False,
                "answer": "根据已注册事实回答。",
                "fact_refs": ["candidate.1.1.reason"],
                "blocks": [
                    {
                        "fact_refs": ["candidate.1.1.reason"],
                        "evidence_ids": ["evidence-1"],
                    }
                ],
                "citations": [
                    {
                        "evidence_id": "evidence-1",
                        "release_id": "rel-test",
                    }
                ],
            },
            decision_rounds=1,
            tool_calls_used=1,
            model_call_count=2,
            provider_attempt_count=2,
            provider_cost_micro_cny=123,
            latency_ms=456,
        )
        self.assertFalse(outcome.human_reviewed)
        self.assertIsNone(outcome.human_answer_quality_pass)
        self.assertEqual(outcome.provider_attempt_count, 2)
        self.assertEqual(outcome.provider_cost_micro_cny, 123)


if __name__ == "__main__":
    unittest.main()
