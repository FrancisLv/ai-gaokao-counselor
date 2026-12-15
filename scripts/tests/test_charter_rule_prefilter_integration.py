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
                    activated_by, eval_run_identity,
                    eval_dataset_version, eval_dataset_sha256,
                    shadow_review_sha256, status
                ) VALUES (
                    %s, 'SOURCE_UNIT', 'source-unit-v3',
                    'v5', 'v1', 'source-units-v5', 'hard-cues-v4',
                    4, 'prefilter-test', %s, 'base-dataset',
                    %s, %s, 'ACTIVE'
                )
                """,
                (
                    base_policy,
                    Jsonb({"kind": "BASE_POLICY"}),
                    "b" * 64,
                    "c" * 64,
                ),
            )
            conn.commit()

        report = {
            "gate_status": "PASS",
            "dataset_version": "golden-prefilter-test",
            "dataset_sha256": "d" * 64,
            "source_snapshot_sha256": "e" * 64,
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
        attestation = persist_prefilter_attestation(
            dsn,
            report=report,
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
        )
        self.assertEqual(enabled_policy["prefilter_mode"], "ENABLED")
        self.assertEqual(
            enabled_policy["prefilter_attestation_id"],
            attestation["attestation_id"],
        )
        self.assertEqual(enabled_policy["batch_concurrency"], 4)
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
