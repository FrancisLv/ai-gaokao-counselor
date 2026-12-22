from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_prefilter import (  # noqa: E402
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION,
    activate_prefilter_policy,
    persist_prefilter_attestation,
    validate_prefilter_policy_activation,
)
from charter_rule_extraction_rollout import (  # noqa: E402
    persist_eval_attestation,
    persist_shadow_attestation,
)


class CharterRulePrefilterIntegrationTests(unittest.TestCase):
    def test_prefilter_attestation_gate_blocks_and_shadow_policy_versions(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_PREFILTER_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_PREFILTER_TEST_DSN 未设置")
        release_id = f"rel_prefilter_{uuid4().hex[:12]}"
        shadow_batch_id = str(uuid4())
        base_policy = f"base-{uuid4().hex[:10]}"
        shadow_policy = f"shadow-{uuid4().hex[:10]}"
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', %s, %s)
                """,
                (
                    release_id,
                    Jsonb({"purpose": "prefilter-test"}),
                    "a" * 64,
                ),
            )
            conn.execute(
                """
                INSERT INTO charter_rule_extraction_rollout_policy (
                    policy_version, mode, extraction_version,
                    prompt_version, schema_version, unitization_version,
                    hard_cue_inventory_version, batch_concurrency,
                    model_id, extraction_skill_sha256,
                    activated_by, eval_run_identity,
                    eval_dataset_version, eval_dataset_sha256,
                    shadow_review_sha256, status
                ) VALUES (
                    %s, 'SOURCE_UNIT', 'source-unit-v3',
                    'v5', 'v1', 'source-units-v5', 'hard-cues-v4',
                    4, 'deepseek-v4-pro', %s, 'prefilter-test', %s, 'base-dataset',
                    %s, %s, 'ACTIVE'
                )
                """,
                (
                    base_policy,
                    "f" * 64,
                    Jsonb({"kind": "BASE_POLICY"}),
                    "b" * 64,
                    "c" * 64,
                ),
            )
            conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    batch_id, source_snapshot_sha256,
                    status, prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by, completed_at
                ) VALUES (
                    %s::uuid, %s, 'REVIEW_READY',
                    'm8_rule_extract_units', 'v5',
                    'm8_rule_extract_units_v4', 'v1',
                    'deepseek-v4-pro', 'prefilter-test', NOW()
                )
                """,
                (
                    shadow_batch_id,
                    "e" * 64,
                ),
            )
            conn.commit()

        eval_report = {
            "dataset_version": "golden-prefilter-test",
            "dataset_sha256": "d" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "model_route": "deepseek-v4-pro",
                "release_id": release_id,
            },
            "partition_case_counts": {
                "DEBUG": 2,
                "HOLDOUT": 2,
            },
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
            "rollback_drill_status": "PASS",
            "dataset_identity": {
                "extraction_versions": ["source-unit-v4"],
                "prompt_version": "v13",
                "schema_version": "v1",
                "unitization_version": "source-units-v5",
                "hard_cue_inventory_version": "hard-cues-v5",
            },
            "prefilter_identity": {
                "prompt_version": RULE_PREFILTER_PROMPT_VERSION,
                "schema_version": RULE_PREFILTER_SCHEMA_VERSION,
                "route_version": RULE_PREFILTER_ROUTE_VERSION,
            },
            "prefilter": {
                "proposed_safe_skip_count": 3,
                "false_safe_skip_count": 0,
                "missed_rule_count": 0,
                "missed_evidence_count": 0,
                "zero_miss": True,
                "shadow_consistent": True,
            },
        }
        eval_attestation = persist_eval_attestation(
            dsn,
            report=eval_report,
            persisted_by="prefilter-integration-test",
        )
        shadow_attestation = persist_shadow_attestation(
            dsn,
            batch_id=shadow_batch_id,
            report={
                "diff_sha256": "b" * 64,
                "source_snapshot_sha256": "e" * 64,
                "model_mode": "GOVERNED_MODEL",
            },
            reviewed_by="prefilter-integration-test",
            review_status="PASS",
            real_batch=True,
        )
        attestation = persist_prefilter_attestation(
            dsn,
            eval_attestation_id=eval_attestation["eval_attestation_id"],
            shadow_review_id=shadow_attestation["shadow_review_id"],
            verified_by="prefilter-integration-test",
        )
        self.assertEqual(
            attestation["gate_status"],
            "PASS",
        )

        missing = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode="ENABLED",
        )
        self.assertEqual(missing["status"], "BLOCKED")
        self.assertIn(
            "PREFILTER_ATTESTATION_MISSING",
            missing["blockers"],
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
            "PREFILTER_ATTESTATION_MISSING",
        ):
            activate_prefilter_policy(
                dsn,
                policy_version=(
                    f"blocked-{uuid4().hex[:10]}"
                ),
                prefilter_mode="ENABLED",
                activated_by="prefilter-integration-test",
            )

        validated = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode="ENABLED",
            attestation_id=attestation["attestation_id"],
        )
        self.assertEqual(validated["status"], "PASS")
        validated_v5 = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode="ENABLED",
            attestation_id=attestation["attestation_id"],
            hard_cue_inventory_version="hard-cues-v5",
        )
        self.assertEqual(validated_v5["status"], "PASS")
        validated_v4 = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode="ENABLED",
            attestation_id=attestation["attestation_id"],
            hard_cue_inventory_version="hard-cues-v4",
        )
        self.assertEqual(validated_v4["status"], "BLOCKED")
        self.assertIn(
            "PREFILTER_HARD_CUE_VERSION_MISMATCH",
            validated_v4["blockers"],
        )
        rejected_policy = f"wrong-hard-cue-{uuid4().hex[:10]}"
        with self.assertRaisesRegex(
            ValueError,
            "PREFILTER_HARD_CUE_VERSION_MISMATCH",
        ):
            activate_prefilter_policy(
                dsn,
                policy_version=rejected_policy,
                prefilter_mode="ENABLED",
                activated_by="prefilter-integration-test",
                attestation_id=attestation["attestation_id"],
                hard_cue_inventory_version="hard-cues-v4",
            )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            active_after_rejection = conn.execute(
                """
                SELECT policy_version
                FROM charter_rule_extraction_rollout_policy
                WHERE status = 'ACTIVE'
                """
            ).fetchone()
            rejected_row = conn.execute(
                """
                SELECT 1
                FROM charter_rule_extraction_rollout_policy
                WHERE policy_version = %s
                """,
                (rejected_policy,),
            ).fetchone()
        self.assertEqual(
            active_after_rejection["policy_version"],
            base_policy,
        )
        self.assertIsNone(rejected_row)

        policy = activate_prefilter_policy(
            dsn,
            policy_version=shadow_policy,
            prefilter_mode="SHADOW",
            activated_by="prefilter-integration-test",
        )
        self.assertEqual(policy["prefilter_mode"], "SHADOW")
        self.assertEqual(policy["status"], "ACTIVE")
        self.assertEqual(
            policy["prefilter_route_version"],
            RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(
            policy["predecessor_policy_version"],
            base_policy,
        )
        enabled_policy = activate_prefilter_policy(
            dsn,
            policy_version=f"enabled-{uuid4().hex[:10]}",
            prefilter_mode="ENABLED",
            activated_by="prefilter-integration-test",
            attestation_id=attestation["attestation_id"],
            prompt_version=RULE_PREFILTER_PROMPT_VERSION,
            schema_version=RULE_PREFILTER_SCHEMA_VERSION,
            route_version=RULE_PREFILTER_ROUTE_VERSION,
            prefilter_max_units_per_request=32,
            prefilter_repack_enabled=True,
            hard_cue_inventory_version="hard-cues-v5",
            extraction_version="source-unit-v4",
            extraction_prompt_version="v13",
        )
        self.assertEqual(enabled_policy["prefilter_mode"], "ENABLED")
        self.assertEqual(
            enabled_policy["extraction_version"],
            "source-unit-v4",
        )
        self.assertEqual(enabled_policy["prompt_version"], "v13")
        self.assertEqual(
            enabled_policy["prefilter_attestation_id"],
            attestation["attestation_id"],
        )
        self.assertEqual(
            enabled_policy["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            enabled_policy["eval_dataset_version"],
            "golden-prefilter-test",
        )
        self.assertEqual(
            enabled_policy["eval_dataset_sha256"],
            "d" * 64,
        )
        self.assertEqual(
            enabled_policy["shadow_batch_id"],
            shadow_batch_id,
        )
        self.assertEqual(
            enabled_policy["shadow_review_sha256"],
            shadow_attestation["report_sha256"],
        )
        self.assertEqual(
            enabled_policy["eval_run_identity"],
            {
                "kind": "PREFILTER_POLICY_ACTIVATION",
                "prefilter_attestation_id": attestation[
                    "attestation_id"
                ],
                "eval_attestation_id": eval_attestation[
                    "eval_attestation_id"
                ],
                "report_sha256": eval_attestation["report_sha256"],
                "shadow_review_id": shadow_attestation[
                    "shadow_review_id"
                ],
                "shadow_batch_id": shadow_batch_id,
                "shadow_review_sha256": shadow_attestation[
                    "report_sha256"
                ],
                "hard_cue_inventory_version": "hard-cues-v5",
            },
        )
        self.assertEqual(enabled_policy["batch_concurrency"], 4)
        self.assertEqual(
            enabled_policy["prefilter_max_units_per_request"],
            32,
        )
        self.assertTrue(
            enabled_policy["prefilter_repack_enabled"]
        )
        self.assertEqual(
            enabled_policy["model_id"],
            "deepseek-v4-pro",
        )
        self.assertEqual(
            enabled_policy["extraction_skill_sha256"],
            "f" * 64,
        )
        self.assertEqual(
            enabled_policy["predecessor_policy_version"],
            shadow_policy,
        )

        disabled_policy = activate_prefilter_policy(
            dsn,
            policy_version=f"disabled-{uuid4().hex[:10]}",
            prefilter_mode="DISABLED",
            activated_by="prefilter-integration-test",
        )
        self.assertEqual(
            disabled_policy["prefilter_mode"],
            "DISABLED",
        )
        self.assertIsNone(
            disabled_policy["prefilter_attestation_id"]
        )
        self.assertEqual(disabled_policy["batch_concurrency"], 4)
        self.assertEqual(
            disabled_policy["extraction_version"],
            "source-unit-v3",
        )
        self.assertEqual(
            disabled_policy["predecessor_policy_version"],
            enabled_policy["policy_version"],
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            old_status = conn.execute(
                """
                SELECT status
                FROM charter_rule_extraction_rollout_policy
                WHERE policy_version = %s
                """,
                (base_policy,),
            ).fetchone()["status"]
        self.assertEqual(old_status, "SUPERSEDED")


if __name__ == "__main__":
    unittest.main()
