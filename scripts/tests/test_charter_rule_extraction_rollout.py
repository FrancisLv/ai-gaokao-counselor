from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "charter_rule_extraction_rollout.py"
)
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_extraction_rollout",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterRuleExtractionRolloutTests(unittest.TestCase):
    def test_modes_select_versions_without_mutating_historical_batches(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.new_batch_versions("LEGACY"),
            {"formal": "legacy-v1", "shadow": ""},
        )
        self.assertEqual(
            MODULE.new_batch_versions("SHADOW"),
            {"formal": "legacy-v1", "shadow": "source-unit-v1"},
        )
        self.assertEqual(
            MODULE.new_batch_versions("SOURCE_UNIT"),
            {"formal": "source-unit-v1", "shadow": ""},
        )
        with self.assertRaisesRegex(
            ValueError,
            "UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE",
        ):
            MODULE.new_batch_versions("FUTURE")

    def test_activation_gate_requires_signed_shadow_and_rollback_evidence(
        self,
    ) -> None:
        evidence = {
            "dataset_owner_status": "SIGNED_OFF",
            "high_risk_recall": 1.0,
            "unsafe_scope_expansion_count": 0,
            "unlocatable_evidence_count": 0,
            "unresolved_unit_count": 0,
            "critical_failed_case_ids": [],
            "shadow_review_status": "PASS",
            "shadow_batch_id": "00000000-0000-0000-0000-000000000001",
            "critical_diff_dispositions": [],
            "rollback_drill_status": "PASS",
        }

        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=evidence,
        )

        self.assertEqual(decision["status"], "PASS")
        self.assertEqual(decision["blockers"], [])

        unsafe = dict(evidence)
        unsafe["dataset_owner_status"] = "PENDING_SIGNOFF"
        unsafe["high_risk_recall"] = 0.5
        unsafe["unsafe_scope_expansion_count"] = 1
        rejected = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=unsafe,
        )

        self.assertEqual(rejected["status"], "BLOCKED")
        self.assertEqual(
            set(rejected["blockers"]),
            {
                "GOLDEN_SET_NOT_SIGNED",
                "HIGH_RISK_RECALL_INCOMPLETE",
                "UNSAFE_SCOPE_EXPANSION",
            },
        )

    def test_rollback_is_a_new_legacy_policy_version(self) -> None:
        policy = MODULE.rollback_policy(
            previous_policy_version="rollout-2",
            policy_version="rollout-3",
            activated_by="Francis",
            reason="回退演练",
        )

        self.assertEqual(policy["mode"], "LEGACY")
        self.assertEqual(policy["policy_version"], "rollout-3")
        self.assertEqual(policy["predecessor_policy_version"], "rollout-2")
        self.assertEqual(policy["status"], "ACTIVE")

    def test_multiple_active_policies_fail_closed(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_AMBIGUOUS",
        ):
            MODULE.select_active_policy(
                [
                    {"policy_version": "rollout-1"},
                    {"policy_version": "rollout-2"},
                ]
            )

    def test_worker_reads_active_shadow_policy_for_new_batches(self) -> None:
        class Connection:
            def execute(self, _query):
                return self

            def fetchall(self):
                return [
                    {
                        "policy_version": "rollout-2",
                        "mode": "SHADOW",
                        "status": "ACTIVE",
                    }
                ]

        selection = MODULE.resolve_worker_policy(
            Connection(),
            requested_policy_version="rollout-2",
        )

        self.assertEqual(selection.policy_version, "rollout-2")
        self.assertEqual(selection.extraction_version, "legacy-v1")
        self.assertEqual(
            selection.shadow_extraction_version,
            "source-unit-v1",
        )


if __name__ == "__main__":
    unittest.main()
