from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "charter_rule_concurrency_acceptance.py"
)
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_concurrency_acceptance",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterRuleConcurrencyAcceptanceTests(unittest.TestCase):
    def test_checkpoint_identity_includes_model_and_skill(self) -> None:
        class Cursor:
            def fetchall(self):
                return [
                    {
                        "extraction_version": "source-unit-v3",
                        "prompt_key": "m8_rule_extract_units",
                        "prompt_version": "v5",
                        "schema_key": "m8_rule_extract_units_v4",
                        "schema_version": "v1",
                        "unitization_version": "source-units-v5",
                        "hard_cue_inventory_version": "hard-cues-v4",
                        "model_id": "deepseek-v4-pro",
                        "extraction_skill_sha256": "a" * 64,
                    }
                ]

        class Connection:
            def execute(self, _query, _params=None):
                return Cursor()

        identity = MODULE._checkpoint_policy_identity(
            Connection(),
            "00000000-0000-0000-0000-000000000001",
        )

        self.assertEqual(identity["model_id"], "deepseek-v4-pro")
        self.assertEqual(
            identity["extraction_skill_sha256"],
            "a" * 64,
        )

    def test_policy_transition_preserves_identity_and_clears_shadow(
        self,
    ) -> None:
        active = {
            "policy_version": "policy-old",
            "mode": "SOURCE_UNIT",
            "extraction_version": "source-unit-v3",
            "prompt_version": "v5",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v4",
            "batch_concurrency": 1,
            "model_id": "deepseek-v4-pro",
            "extraction_skill_sha256": "a" * 64,
            "prefilter_mode": "SHADOW",
            "prefilter_prompt_version": "v1",
            "prefilter_schema_version": "v1",
            "prefilter_route_version": "route-v1",
            "prefilter_attestation_id": None,
            "activated_by": "old",
            "eval_run_identity": {"kind": "OLD"},
            "eval_dataset_version": "old",
            "eval_dataset_sha256": "b" * 64,
            "shadow_batch_id": "00000000-0000-0000-0000-000000000001",
            "shadow_review_sha256": "c" * 64,
            "predecessor_policy_version": None,
            "status": "ACTIVE",
        }

        payload = MODULE.policy_payload_from_active(
            active,
            policy_version="policy-new",
            activated_by="review-fix",
            batch_concurrency=4,
            shadow_batch_id=None,
            shadow_review_sha256="0" * 64,
        )

        self.assertEqual(payload["model_id"], "deepseek-v4-pro")
        self.assertEqual(
            payload["extraction_skill_sha256"],
            "a" * 64,
        )
        self.assertEqual(payload["prefilter_mode"], "SHADOW")
        self.assertEqual(payload["batch_concurrency"], 4)
        self.assertEqual(payload["predecessor_policy_version"], "policy-old")
        self.assertIsNone(payload["shadow_batch_id"])
        self.assertEqual(payload["shadow_review_sha256"], "0" * 64)

    def test_acceptance_passes_only_with_equal_fast_and_no_new_failure(
        self,
    ) -> None:
        decision = MODULE.evaluate_concurrency_acceptance(
            semantic_equal=True,
            concurrent_elapsed_ms=180_000,
            performance_target_ms=240_000,
            serial_permanent_failure_count=1,
            concurrent_permanent_failure_count=1,
        )

        self.assertEqual(decision["status"], "PASS")
        self.assertEqual(decision["blockers"], [])

    def test_acceptance_reports_semantic_failure_and_performance(
        self,
    ) -> None:
        decision = MODULE.evaluate_concurrency_acceptance(
            semantic_equal=False,
            concurrent_elapsed_ms=250_000,
            performance_target_ms=240_000,
            serial_permanent_failure_count=0,
            concurrent_permanent_failure_count=1,
        )

        self.assertEqual(decision["status"], "FAIL")
        self.assertEqual(
            decision["blockers"],
            [
                "NEW_PERMANENT_FAILURE",
                "PERFORMANCE_TARGET_EXCEEDED",
                "SEMANTIC_RESULTS_DIFFER",
            ],
        )

    def test_volatile_ids_do_not_affect_semantic_cleanup(self) -> None:
        left = {
            "candidate_id": "11111111-1111-1111-1111-111111111111",
            "normalized_rule": {
                "expression": {"op": "NEQ", "value": "英语"},
                "evidence": [
                    {
                        "evidence_id": "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                        "quote": "英语专业限招英语语种考生",
                        "start_offset": 2,
                    }
                ],
            },
        }
        right = {
            "candidate_id": "22222222-2222-2222-2222-222222222222",
            "normalized_rule": {
                "expression": {"op": "NEQ", "value": "英语"},
                "evidence": [
                    {
                        "evidence_id": "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "quote": "英语专业限招英语语种考生",
                        "start_offset": 2,
                    }
                ],
            },
        }

        self.assertEqual(
            MODULE._clean_json(left),
            MODULE._clean_json(right),
        )
        self.assertNotIn(
            "candidate_id",
            MODULE._clean_json(left),
        )

    def test_snapshot_hash_is_stable_for_reordered_mappings(self) -> None:
        first = {
            "b": 2,
            "a": {"d": 4, "c": 3},
        }
        second = {
            "a": {"c": 3, "d": 4},
            "b": 2,
        }

        self.assertEqual(
            MODULE._sha256_json(first),
            MODULE._sha256_json(second),
        )


if __name__ == "__main__":
    unittest.main()
