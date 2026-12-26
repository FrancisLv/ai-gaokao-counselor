"""授权真实报告解释评测执行器的离线安全约束。"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest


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


class ReportExplainRealEvalRunnerTests(unittest.TestCase):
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
        self.assertEqual(first, second)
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
            max_provider_attempts=36,
            cost_limit_micro_usd=1_300_000,
        )
        with self.assertRaisesRegex(ValueError, "provider"):
            RUNNER.validate_run_limits(
                max_provider_attempts=37,
                cost_limit_micro_usd=1_300_000,
            )
        with self.assertRaisesRegex(ValueError, "cost_limit"):
            RUNNER.validate_run_limits(
                max_provider_attempts=36,
                cost_limit_micro_usd=1_300_001,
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
            provider_cost_micro_usd=123,
            latency_ms=456,
        )
        self.assertFalse(outcome.human_reviewed)
        self.assertIsNone(outcome.human_answer_quality_pass)
        self.assertEqual(outcome.provider_attempt_count, 2)
        self.assertEqual(outcome.provider_cost_micro_usd, 123)


if __name__ == "__main__":
    unittest.main()
