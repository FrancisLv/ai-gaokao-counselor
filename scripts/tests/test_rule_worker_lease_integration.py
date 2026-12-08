from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


SCRIPT = Path(__file__).resolve().parents[1] / "process_charter_extractions.py"
SPEC = importlib.util.spec_from_file_location(
    "process_charter_extractions_lease",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class RuleWorkerLeaseIntegrationTests(unittest.TestCase):
    def test_projection_lease_takeover_heartbeat_and_fencing(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        release_id = f"rel_lease_{uuid4().hex[:12]}"
        batch_id = str(uuid4())
        rule_set_id = str(uuid4())
        exhausted_rule_set_id = str(uuid4())
        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                conn.execute(
                    """
                    INSERT INTO release (
                        release_id, status, manifest, manifest_sha256
                    ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                    """,
                    (release_id, "c" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, release_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by,
                        extraction_contract_version
                    ) VALUES (
                        %s::uuid, %s, %s, 'm8_rule_extract_units', 'v2',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test',
                        'SOURCE_UNIT_COVERAGE_V1'
                    )
                    """,
                    (batch_id, release_id, "d" * 64),
                )
                for current_rule_set_id, revision in (
                    (rule_set_id, 1),
                    (exhausted_rule_set_id, 2),
                ):
                    conn.execute(
                        """
                        INSERT INTO charter_rule_set (
                            rule_set_id, batch_id, doc_id, revision,
                            selected_provinces, rule_count, rules_sha256,
                            source_snapshot_sha256, approved_by
                        ) VALUES (
                            %s::uuid, %s::uuid, 'lease-doc', %s,
                            ARRAY['湖南'], 1, %s, %s, 'approver'
                        )
                        """,
                        (
                            current_rule_set_id,
                            batch_id,
                            revision,
                            "e" * 64,
                            "d" * 64,
                        ),
                    )
                conn.execute(
                    """
                    INSERT INTO charter_rule_projection_job (rule_set_id)
                    VALUES (%s::uuid)
                    """,
                    (rule_set_id,),
                )
                conn.execute(
                    """
                    INSERT INTO charter_rule_projection_job (
                        rule_set_id, status, attempt_count,
                        started_at, lease_owner, lease_epoch,
                        lease_expires_at, heartbeat_at,
                        deadline_at
                    ) VALUES (
                        %s::uuid, 'RUNNING', 3,
                        clock_timestamp(), 'dead-worker', 1,
                        clock_timestamp() - INTERVAL '1 second',
                        clock_timestamp() - INTERVAL '2 seconds',
                        clock_timestamp() - INTERVAL '1 second'
                    )
                    """,
                    (exhausted_rule_set_id,),
                )
                conn.commit()

            first = MODULE.claim_charter_rule_projection_job(
                dsn,
                worker_id="worker-a",
                lease_seconds=30,
            )
            self.assertIsNotNone(first)
            assert first is not None
            self.assertEqual(first["lease_owner"], "worker-a")
            self.assertEqual(first["lease_epoch"], 1)
            self.assertIsNotNone(first["lease_expires_at"])

            with psycopg.connect(dsn) as conn:
                conn.execute(
                    """
                    UPDATE charter_rule_projection_job
                    SET lease_expires_at =
                        clock_timestamp() - INTERVAL '1 second'
                    WHERE job_id = %s::uuid
                    """,
                    (first["job_id"],),
                )

            second = MODULE.claim_charter_rule_projection_job(
                dsn,
                worker_id="worker-b",
                lease_seconds=30,
            )
            self.assertIsNotNone(second)
            assert second is not None
            self.assertEqual(second["job_id"], first["job_id"])
            self.assertEqual(second["lease_owner"], "worker-b")
            self.assertEqual(second["lease_epoch"], 2)
            with self.assertRaises(MODULE.LeaseLostError):
                MODULE.renew_job_lease(
                    dsn,
                    table="charter_rule_projection_job",
                    job=first,
                )
            self.assertFalse(
                MODULE.fail_job_if_owned(
                    dsn,
                    table="charter_rule_projection_job",
                    job=first,
                    error_message="stale worker",
                )
            )
            self.assertTrue(
                MODULE.fail_job_if_owned(
                    dsn,
                    table="charter_rule_projection_job",
                    job=second,
                    error_message="current worker failed",
                )
            )

            self.assertIsNone(
                MODULE.claim_charter_rule_projection_job(
                    dsn,
                    worker_id="worker-c",
                )
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                exhausted = conn.execute(
                    """
                    SELECT job.status, job.error_message,
                           job.lease_owner, job.lease_expires_at
                    FROM charter_rule_projection_job job
                    JOIN charter_rule_set ruleset
                      ON ruleset.rule_set_id = job.rule_set_id
                    WHERE ruleset.rule_set_id = %s::uuid
                    """,
                    (exhausted_rule_set_id,),
                ).fetchone()
            self.assertEqual(exhausted["status"], "FAILED")
            self.assertEqual(
                exhausted["error_message"],
                "LEASE_DEADLINE_EXCEEDED",
            )
            self.assertEqual(exhausted["lease_owner"], "")
            self.assertIsNone(exhausted["lease_expires_at"])
        finally:
            with psycopg.connect(dsn) as conn:
                conn.execute(
                    "DELETE FROM rule_extraction_batch WHERE batch_id = %s::uuid",
                    (batch_id,),
                )
                conn.execute(
                    "DELETE FROM release WHERE release_id = %s",
                    (release_id,),
                )


if __name__ == "__main__":
    unittest.main()
