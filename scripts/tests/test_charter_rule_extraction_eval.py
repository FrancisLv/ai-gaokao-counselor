from __future__ import annotations

import importlib.util
import sys
import unittest
from dataclasses import replace
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "charter_rule_extraction_eval.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_extraction_eval",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.1.0-draft"
)
SHADOW_SCRIPT = ROOT / "scripts" / "charter_rule_extraction_shadow.py"
SHADOW_SNAPSHOT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-shadow-xiangtan-2025-v0.1.0"
    / "snapshot.json"
)


class CharterRuleExtractionEvalDatasetTests(unittest.TestCase):
    def test_checked_in_dataset_is_immutable_and_has_required_coverage(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)

        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        tags = {
            tag
            for case in dataset.cases
            for tag in case.get("tags", [])
        }
        self.assertTrue(
            set(dataset.manifest["required_coverage_tags"]) <= tags
        )
        self.assertEqual(
            dataset.manifest["case_count"],
            len(dataset.cases),
        )

    def test_fixture_evaluation_reports_rule_quality_and_blocks_unsigned_gate(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)

        report = MODULE.evaluate_dataset(dataset)

        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["hard_precision"], 1.0)
        self.assertEqual(report["metrics"]["scope_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["evidence_span_accuracy"], 1.0)
        self.assertEqual(report["gate_status"], "BLOCKED_PENDING_SIGNOFF")
        self.assertEqual(report["failed_case_ids"], [])

    def test_signed_high_risk_set_passes_but_scope_expansion_fails_closed(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)
        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"
        signed_manifest["thresholds"] = {
            "hard_recall_min": 1.0,
            "hard_precision_min": 1.0,
            "scope_accuracy_min": 1.0,
            "evidence_span_accuracy_min": 1.0,
            "schema_recovery_rate_min": 1.0,
            "unit_closure_rate_min": 1.0,
            "duplicate_rate_max": 0.0,
        }
        signed = replace(dataset, manifest=signed_manifest)

        self.assertEqual(MODULE.evaluate_dataset(signed)["gate_status"], "PASS")

        unsafe_case = dict(dataset.cases[0])
        unsafe_case["forbidden_major_names"] = ["英语"]
        unsafe = replace(signed, cases=(unsafe_case,))
        report = MODULE.evaluate_dataset(unsafe)

        self.assertEqual(
            report["metrics"]["unsafe_scope_expansion_count"],
            1,
        )
        self.assertEqual(report["gate_status"], "FAILED_QUALITY")

    def test_shadow_comparison_is_isolated_and_lists_failure_units(
        self,
    ) -> None:
        spec = importlib.util.spec_from_file_location(
            "charter_rule_extraction_shadow",
            SHADOW_SCRIPT,
        )
        assert spec and spec.loader
        shadow = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = shadow
        spec.loader.exec_module(shadow)

        report = shadow.run_shadow(SHADOW_SNAPSHOT)

        self.assertEqual(report["batch_kind"], "SHADOW")
        self.assertFalse(report["formal_state_mutated"])
        self.assertEqual(report["review_status"], "PENDING_HUMAN_REVIEW")
        self.assertTrue(report["diff"]["only_new"])
        self.assertEqual(report["new_failure_units"], [])
        self.assertEqual(
            report["source_snapshot"]["source_baseline"],
            "data/golden/baselines/retrieval-hunan-2025-v0.4.0-draft.vector.real-pending-signoff.json",
        )


if __name__ == "__main__":
    unittest.main()
