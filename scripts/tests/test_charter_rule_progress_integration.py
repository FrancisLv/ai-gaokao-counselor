from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

import process_charter_extractions as WORKER
from charter_rule_extraction import (
    CharterRuleExtractionFailure,
    RuleModelUnavailable,
)
from charter_rule_progress import (
    PostgresRuleExtractionProgressReporter,
)


def test_dsn() -> str:
    return os.environ.get(
        "RULE_SOURCE_COVERAGE_TEST_DSN",
        "",
    ).strip()


class CharterRuleProgressIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dsn = test_dsn()
        if not self.dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        self.release_id = f"rel_progress_{uuid4().hex[:12]}"
        self.batch_id = str(uuid4())
        with psycopg.connect(self.dsn, row_factory=dict_row) as conn:
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                """,
                (self.release_id, "a" * 64),
            )
            conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    batch_id, release_id, source_snapshot_sha256,
                    prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by
                ) VALUES (
                    %s::uuid, %s, %s,
                    'm8_rule_extract_units', 'v5',
                    'm8_rule_extract_units_v4', 'v1',
                    'deepseek-v4-pro', 'test'
                )
                """,
                (
                    self.batch_id,
                    self.release_id,
                    "b" * 64,
                ),
            )
            conn.commit()

    def tearDown(self) -> None:
        if not self.dsn or not self.batch_id:
            return
        with psycopg.connect(self.dsn) as conn:
            conn.execute(
                """
                DELETE FROM rule_extraction_batch
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            )
            conn.execute(
                "DELETE FROM release WHERE release_id = %s",
                (self.release_id,),
            )
            conn.commit()

    def test_progress_reporter_tracks_recovery_and_retryable_failure(
        self,
    ) -> None:
        reporter = PostgresRuleExtractionProgressReporter(self.dsn)
        reporter.record_running(batch_id=self.batch_id)
        reporter.record_recovery(
            batch_id=self.batch_id,
            failure_code="RULE_MODEL_SCHEMA_REJECTED",
            failure_message="schema rejected",
        )
        reporter.record_recovery(
            batch_id=self.batch_id,
            failure_code="RULE_MODEL_TIMEOUT",
            failure_message="timeout",
        )

        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT state, recovery_count, last_failure_code,
                       retryable
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(row["state"], "RECOVERING")
        self.assertEqual(row["recovery_count"], 2)
        self.assertEqual(
            row["last_failure_code"],
            "RULE_MODEL_TIMEOUT",
        )
        self.assertFalse(row["retryable"])

        reporter.record_infrastructure_failure(
            batch_id=self.batch_id,
            failure_code="RULE_MODEL_UNAVAILABLE",
            failure_message="provider unavailable",
        )
        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT state, recovery_count, last_failure_code,
                       retryable
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(row["state"], "INFRASTRUCTURE_FAILURE")
        self.assertTrue(row["retryable"])
        self.assertEqual(row["recovery_count"], 2)

        reporter.record_running(batch_id=self.batch_id)
        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT state, recovery_count, last_failure_code,
                       retryable
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(row["state"], "RUNNING")
        self.assertEqual(row["recovery_count"], 2)
        self.assertEqual(row["last_failure_code"], "")
        self.assertFalse(row["retryable"])

    def test_progress_reporter_tracks_active_concurrent_calls(self) -> None:
        reporter = PostgresRuleExtractionProgressReporter(self.dsn)
        reporter.record_running(batch_id=self.batch_id)
        reporter.record_call_started(
            batch_id=self.batch_id,
        )
        reporter.record_call_started(
            batch_id=self.batch_id,
        )

        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT active_call_count
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(row["active_call_count"], 2)

        reporter.record_call_finished(batch_id=self.batch_id)
        reporter.record_call_finished(batch_id=self.batch_id)
        reporter.record_call_finished(batch_id=self.batch_id)

        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT active_call_count
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(row["active_call_count"], 0)

    def test_worker_keeps_infrastructure_failure_retryable_without_coverage(
        self,
    ) -> None:
        failure = CharterRuleExtractionFailure(
            code="RULE_MODEL_UNAVAILABLE",
            message="provider unavailable",
            cause=RuleModelUnavailable("provider unavailable"),
        )

        class FailingExtractor:
            def extract(self, _request):
                return SimpleNamespace(
                    interrupted=False,
                    failure=failure,
                )

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一条 学校地址为长沙市。",
        }
        with (
            patch.object(
                WORKER,
                "resolve_extraction_version",
                return_value=SimpleNamespace(
                    extraction_version="source-unit-v3",
                    extractor=FailingExtractor(),
                ),
            ),
            patch.object(
                WORKER,
                "ensure_import_release",
                return_value="target-release",
            ),
            patch.object(
                WORKER,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                WORKER,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(
                WORKER,
                "_province_adapter_for_prepared",
                return_value=(None, ""),
            ),
            patch.object(
                WORKER,
                "load_candidate_plan",
                return_value=([], ""),
            ),
            patch.object(
                WORKER,
                "find_resumable_extraction_batch",
                return_value=(
                    self.batch_id,
                    "existing-session",
                    "existing-run",
                ),
            ),
        ):
            result = WORKER.process_charter_batch(
                self.dsn,
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-v4-pro",
                extraction_version="source-unit-v3",
                rollout_policy_version="policy-v1",
            )

        self.assertTrue(result["retryable_failure"])
        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            batch = conn.execute(
                """
                SELECT status, completed_at, error_message
                FROM rule_extraction_batch
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
            progress = conn.execute(
                """
                SELECT state, retryable, last_failure_code
                FROM rule_extraction_batch_progress
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
            coverage = conn.execute(
                """
                SELECT 1
                FROM rule_extraction_coverage
                WHERE batch_id = %s::uuid
                """,
                (self.batch_id,),
            ).fetchone()
        self.assertEqual(batch["status"], "EXTRACTING")
        self.assertIsNone(batch["completed_at"])
        self.assertEqual(
            progress["state"],
            "INFRASTRUCTURE_FAILURE",
        )
        self.assertTrue(progress["retryable"])
        self.assertEqual(
            progress["last_failure_code"],
            "RULE_MODEL_UNAVAILABLE",
        )
        self.assertIsNone(coverage)


if __name__ == "__main__":
    unittest.main()
