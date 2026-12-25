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
    _PolicyConfig,
    _policy_payload,
    activate_rollout_policy,
    activate_rollback_to_source_unit_v5_policy,
    load_persisted_activation_evidence,
    persist_eval_attestation,
    persist_shadow_attestation,
)
from charter_rule_policy_store import (  # noqa: E402
    insert_policy_row,
    load_active_policy_row,
    load_policy_row,
)


class CharterRuleExtractionRolloutIntegrationTests(unittest.TestCase):
    def test_v6_blocked_gate_preserves_active_policy_and_history(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_EXTRACTION_ATTESTATION_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_EXTRACTION_ATTESTATION_TEST_DSN 未设置")
        blocked_version = f"drill-v6-blocked-{uuid4().hex[:12]}"

        def policy_snapshot():
            with psycopg.connect(
                dsn,
                row_factory=dict_row,
            ) as conn:
                rows = conn.execute(
                    """
                    SELECT policy_version, mode, extraction_version,
                           prompt_version, schema_version,
                           extraction_skill_sha256, prefilter_mode,
                           status
                    FROM charter_rule_extraction_rollout_policy
                    ORDER BY policy_version
                    """
                ).fetchall()
                active = conn.execute(
                    """
                    SELECT policy_version
                    FROM charter_rule_extraction_rollout_policy
                    WHERE status = 'ACTIVE'
                    """
                ).fetchall()
            return [dict(row) for row in rows], [
                dict(row) for row in active
            ]

        before = policy_snapshot()
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
            "PREFILTER_ATTESTATION_NOT_FOUND",
        ):
            activate_rollout_policy(
                dsn,
                policy_version=blocked_version,
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v6",
                activated_by="rollback-drill",
                evidence={},
                eval_run_identity={
                    "eval_attestation_id": (
                        "chre_eval_missing_for_gate_drill"
                    ),
                    "report_sha256": "b" * 64,
                    "config_release_id": "rel-gate-drill",
                },
                eval_dataset_version=(
                    "charter-rule-extraction-hunan-2025-v0.10.1"
                ),
                eval_dataset_sha256="a" * 64,
                shadow_batch_id=(
                    "00000000-0000-0000-0000-000000000001"
                ),
                shadow_review_sha256="c" * 64,
                prompt_version="v15",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                clause_context_max_input_chars=12000,
                model_id="deepseek-flash",
                extraction_skill_sha256="d" * 64,
                prefilter_mode="ENABLED",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                prefilter_route_version=(
                    "rule-prefilter-deepseek-flash-v1"
                ),
                prefilter_attestation_id=(
                    "chre_prefilter_missing_for_gate_drill"
                ),
            )
        after = policy_snapshot()

        self.assertEqual(after, before)
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            inserted = conn.execute(
                """
                SELECT count(*) AS count
                FROM charter_rule_extraction_rollout_policy
                WHERE policy_version = %s
                """,
                (blocked_version,),
            ).fetchone()["count"]
        self.assertEqual(inserted, 0)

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
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by, rollout_role
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v1',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test', 'CONTROL'
                    )
                    """,
                    (control_batch_id, "c" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by, rollout_role,
                        shadow_of_batch_id
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v1',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test', 'SHADOW', %s::uuid
                    )
                    """,
                    (
                        batch_id,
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

    def test_v6_to_v5_rollback_preserves_history_and_batches(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_EXTRACTION_ATTESTATION_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_EXTRACTION_ATTESTATION_TEST_DSN 未设置")
        suffix = uuid4().hex[:12]
        source_version = f"drill-v5-source-{suffix}"
        active_v6_version = f"drill-v6-active-{suffix}"
        rollback_version = f"drill-v5-rollback-{suffix}"

        source_payload = _policy_payload(
            policy_version=source_version,
            mode="SOURCE_UNIT",
            policy_config=_PolicyConfig(
                extraction_version="source-unit-v5",
                prompt_version="v14",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                batch_concurrency=4,
                clause_context_max_input_chars=12000,
                model_id="deepseek-flash",
                extraction_skill_sha256="b" * 64,
                prefilter_mode="DISABLED",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            ),
            activated_by="rollback-drill",
            predecessor_policy_version="",
            eval_run_identity={"kind": "ISOLATED_ROLLBACK_DRILL"},
            eval_dataset_version="charter-rule-extraction-v0.9.0",
            eval_dataset_sha256="a" * 64,
            shadow_batch_id="",
            shadow_review_sha256="0" * 64,
        )
        v6_payload = _policy_payload(
            policy_version=active_v6_version,
            mode="SOURCE_UNIT",
            policy_config=_PolicyConfig(
                extraction_version="source-unit-v6",
                prompt_version="v15",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                batch_concurrency=4,
                clause_context_max_input_chars=12000,
                model_id="deepseek-flash",
                extraction_skill_sha256="b" * 64,
                prefilter_mode="DISABLED",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            ),
            activated_by="rollback-drill",
            predecessor_policy_version=source_version,
            eval_run_identity={"kind": "ISOLATED_ROLLBACK_DRILL"},
            eval_dataset_version="charter-rule-extraction-v0.10.1",
            eval_dataset_sha256="c" * 64,
            shadow_batch_id="",
            shadow_review_sha256="0" * 64,
        )

        try:
            with psycopg.connect(
                dsn,
                row_factory=dict_row,
                autocommit=False,
            ) as conn:
                insert_policy_row(conn, source_payload)
                conn.execute(
                    """
                    UPDATE charter_rule_extraction_rollout_policy
                    SET status = 'SUPERSEDED'
                    WHERE policy_version = %s
                    """,
                    (source_version,),
                )
                insert_policy_row(conn, v6_payload)
                conn.commit()

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                source_before = load_policy_row(conn, source_version)
                v6_before = load_policy_row(conn, active_v6_version)
                policy_count_before = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM charter_rule_extraction_rollout_policy
                    """
                ).fetchone()["count"]
                batch_count_before = conn.execute(
                    "SELECT count(*) AS count FROM rule_extraction_batch"
                ).fetchone()["count"]

            rollback = activate_rollback_to_source_unit_v5_policy(
                dsn,
                policy_version=rollback_version,
                activated_by="rollback-drill",
                reason="验证 v6 可回退到新 v5 policy",
                source_policy_version=source_version,
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                active = load_active_policy_row(conn)
                source_after = load_policy_row(conn, source_version)
                v6_after = load_policy_row(conn, active_v6_version)
                rollback_after = load_policy_row(
                    conn,
                    rollback_version,
                )
                policy_count_after = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM charter_rule_extraction_rollout_policy
                    """
                ).fetchone()["count"]
                batch_count_after = conn.execute(
                    "SELECT count(*) AS count FROM rule_extraction_batch"
                ).fetchone()["count"]
                active_count = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM charter_rule_extraction_rollout_policy
                    WHERE status = 'ACTIVE'
                    """
                ).fetchone()["count"]

            self.assertEqual(
                rollback["predecessor_policy_version"],
                active_v6_version,
            )
            self.assertEqual(active_count, 1)
            self.assertEqual(active["policy_version"], rollback_version)
            self.assertEqual(
                rollback_after["extraction_version"],
                "source-unit-v5",
            )
            self.assertEqual(rollback_after["prompt_version"], "v14")
            self.assertEqual(rollback_after["batch_concurrency"], 4)
            self.assertEqual(source_after, source_before)
            self.assertEqual(
                {
                    key: value
                    for key, value in v6_after.items()
                    if key != "status"
                },
                {
                    key: value
                    for key, value in v6_before.items()
                    if key != "status"
                },
            )
            self.assertEqual(v6_after["status"], "SUPERSEDED")
            self.assertEqual(
                policy_count_after,
                policy_count_before + 1,
            )
            self.assertEqual(batch_count_after, batch_count_before)
        finally:
            with psycopg.connect(dsn, autocommit=True) as conn:
                for policy_version in (
                    rollback_version,
                    active_v6_version,
                    source_version,
                ):
                    conn.execute(
                        """
                        DELETE FROM charter_rule_extraction_rollout_policy
                        WHERE policy_version = %s
                        """,
                        (policy_version,),
                    )


if __name__ == "__main__":
    unittest.main()
