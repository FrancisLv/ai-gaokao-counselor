from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_extraction_rollout import (  # noqa: E402
    load_persisted_activation_evidence,
    persist_eval_attestation,
    persist_shadow_attestation,
)


class CharterRuleExtractionRolloutIntegrationTests(unittest.TestCase):
    def test_scripted_shadow_evidence_cannot_unlock_activation(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_EXTRACTION_ATTESTATION_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_EXTRACTION_ATTESTATION_TEST_DSN 未设置")
        control_batch_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel-attestation-{uuid4().hex[:12]}"
        eval_report = {
            "dataset_version": "golden-v2",
            "dataset_sha256": "a" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "rollback_drill_status": "PASS",
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
            "dataset_identity": {
                "prompt_version": "v1",
                "schema_version": "v1",
                "unitization_version": "source-units-v1",
                "hard_cue_inventory_version": "hard-cues-v1",
            },
        }
        shadow_report = {
            "run_id": uuid4().hex,
            "batch_kind": "SHADOW",
            "model_mode": "GOVERNED_MODEL",
            "diff_sha256": "b" * 64,
            "source_snapshot_sha256": "c" * 64,
            "critical_diff_dispositions": [],
        }

        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                conn.execute(
                    """
                    INSERT INTO release (
                        release_id, status, manifest, manifest_sha256
                    ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                    """,
                    (release_id, "d" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, release_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by, rollout_role
                    ) VALUES (
                        %s::uuid, %s, %s, 'm8_rule_extract_units', 'v1',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test', 'CONTROL'
                    )
                    """,
                    (control_batch_id, release_id, "c" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, release_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by, rollout_role,
                        shadow_of_batch_id
                    ) VALUES (
                        %s::uuid, %s, %s, 'm8_rule_extract_units', 'v1',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test', 'SHADOW', %s::uuid
                    )
                    """,
                    (
                        batch_id,
                        release_id,
                        "c" * 64,
                        control_batch_id,
                    ),
                )
                conn.commit()

            eval_row = persist_eval_attestation(
                dsn,
                report=eval_report,
                persisted_by="test-reviewer",
            )
            shadow_row = persist_shadow_attestation(
                dsn,
                batch_id=batch_id,
                report=shadow_report,
                reviewed_by="test-reviewer",
                review_status="FAIL",
                real_batch=False,
            )
            self.assertEqual(
                shadow_row["review_status"],
                "FAIL",
            )
            # Scripted fixture evidence remains queryable but can never satisfy
            # the source-unit activation gate.
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                with self.assertRaisesRegex(
                    ValueError,
                    "CHARTER_RULE_SHADOW_ATTESTATION_NOT_REAL_BATCH",
                ):
                    load_persisted_activation_evidence(
                        conn,
                        eval_run_identity={
                            "eval_attestation_id": eval_row[
                                "eval_attestation_id"
                            ],
                            "report_sha256": eval_row["report_sha256"],
                            "prompt_version": "v1",
                            "schema_version": "v1",
                            "unitization_version": "source-units-v1",
                            "hard_cue_inventory_version": "hard-cues-v1",
                        },
                        shadow_batch_id=batch_id,
                        shadow_review_sha256=shadow_row["report_sha256"],
                    )
        finally:
            # Attestations are intentionally immutable and remain in the
            # disposable integration database for audit-style verification.
            pass


if __name__ == "__main__":
    unittest.main()
