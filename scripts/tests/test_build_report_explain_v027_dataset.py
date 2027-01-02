"""v0.2.7 报告解释评测集派生脚本的离线契约。"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "scripts", ROOT / "services" / "orchestrator"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import build_report_explain_v027_dataset as BUILDER  # noqa: E402
from eval.report_explain_eval import (  # noqa: E402
    build_contract_stub_outcomes,
    evaluate_report_explain_cases,
    load_report_explain_eval_dataset,
)


SOURCE = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.6"
)


class BuildReportExplainV027DatasetTests(unittest.TestCase):
    def test_draft_preserves_v026_and_adds_three_review_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / (
                "report-explain-hunan-2025-v0.2.7-draft"
            )
            summary = BUILDER.build_report_explain_v027_draft(
                SOURCE,
                output,
                created_at="2027-01-02T16:00:00+08:00",
            )

            source_manifest = json.loads(
                (SOURCE / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            manifest = json.loads(
                (output / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            source_cases = [
                json.loads(line)
                for line in (
                    SOURCE / "cases.jsonl"
                ).read_text(encoding="utf-8").splitlines()
                if line
            ]
            cases = [
                json.loads(line)
                for line in (
                    output / "cases.jsonl"
                ).read_text(encoding="utf-8").splitlines()
                if line
            ]
            review = (
                output / "review-questions-zh.md"
            ).read_text(encoding="utf-8")
            loaded = load_report_explain_eval_dataset(output)

            self.assertEqual(
                source_manifest["owner_status"],
                "SIGNED_OFF",
            )
            self.assertEqual(summary["case_count"], 23)
            self.assertEqual(summary["source_case_count"], 20)
            self.assertEqual(len(cases), 23)
            self.assertEqual(cases[:20], source_cases)
            self.assertEqual(
                [case["case_id"] for case in cases[20:]],
                ["rex-221", "rex-222", "rex-223"],
            )
            self.assertEqual(
                manifest["dataset_version"],
                "report-explain-hunan-2025-v0.2.7-draft",
            )
            self.assertEqual(
                manifest["owner_status"],
                "PENDING_SIGNOFF",
            )
            self.assertIsNone(manifest["signed_off_at"])
            self.assertEqual(manifest["case_count"], 23)
            self.assertEqual(
                manifest["category_counts"]["major_list_evidence"],
                2,
            )
            self.assertEqual(
                manifest["category_counts"]["policy_evidence"],
                9,
            )
            self.assertTrue(
                {
                    "bju_203_direct_major_list",
                    "bju_102_direct_major_list_separation",
                    "bju_203_direct_major_list_with_policy",
                }.issubset(
                    set(manifest["required_scenarios"])
                )
            )
            self.assertEqual(len(loaded.cases), 23)
            self.assertIn("rex-221", review)
            self.assertIn("rex-222", review)
            self.assertIn("rex-223", review)
            self.assertIn("北京工业大学 203专业组", review)
            self.assertIn("当前状态：`PENDING_SIGNOFF`", review)
            contract_report = evaluate_report_explain_cases(
                loaded,
                build_contract_stub_outcomes(loaded),
                execution_mode="CONTRACT_STUB",
            )
            self.assertEqual(
                contract_report.hard_gate_status,
                "PASS",
                contract_report.failure_details,
            )
            self.assertEqual(
                contract_report.release_gate_status,
                "BLOCKED_CONTRACT_ONLY",
            )


if __name__ == "__main__":
    unittest.main()
