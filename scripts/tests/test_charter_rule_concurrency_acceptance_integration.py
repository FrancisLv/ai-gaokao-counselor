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

from charter_rule_concurrency_acceptance import (  # noqa: E402
    activate_batch_concurrency_policy,
    activate_serial_concurrency_rollback,
)


class ConcurrencyAcceptanceIntegrationTests(unittest.TestCase):
    def test_activation_requires_same_model_and_skill_and_clears_shadow(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_EXTRACTION_CONCURRENCY_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest(
                "RULE_EXTRACTION_CONCURRENCY_TEST_DSN 未设置"
            )
        suffix = uuid4().hex[:10]
        release_id = f"rel_concurrency_acceptance_{suffix}"
        revision_id = str(uuid4())
        snapshot = "a" * 64
        skill_sha = "b" * 64
        acceptance_id = f"chre_concurrency_{suffix}"
        mismatch_policy = f"mismatch-{suffix}"
        base_policy = f"base-{suffix}"
        concurrent_policy = f"concurrent-{suffix}"
        rollback_policy = f"rollback-{suffix}"
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            conn.execute(
                """
                UPDATE charter_rule_extraction_rollout_policy
                SET status = 'REVOKED'
                WHERE status = 'ACTIVE'
                """
            )
            university_id = conn.execute(
                "SELECT nextval('university_id_seq') AS id"
            ).fetchone()["id"]
            conn.execute(
                """
                INSERT INTO university (id, school_id, name, province)
                VALUES (%s, %s, '并发验收测试大学', '湖南')
                """,
                (university_id, "ca-" + suffix),
            )
            charter_id = conn.execute(
                """
                INSERT INTO charter_identity (
                    university_id, application_year, document_type
                ) VALUES (%s, 2025, 'charter')
                RETURNING charter_id::text
                """,
                (university_id,),
            ).fetchone()["charter_id"]
            conn.execute(
                """
                INSERT INTO charter_revision (
                    revision_id, charter_id, revision_number,
                    university_id, school_id, application_year,
                    title, provinces, categories, batches,
                    acquired_at, acquired_method, effective_from,
                    file_uri, file_sha256, file_size, media_type,
                    provenance_status, status, created_by
                ) VALUES (
                    %s::uuid, %s::uuid, 1, %s, %s, 2025,
                    '并发验收测试章程', ARRAY['湖南'], ARRAY['物理类'],
                    ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
                    'test://concurrency-acceptance', %s, 1,
                    'text/plain', 'SOURCE_DECLARED', 'REVIEW_READY',
                    'test'
                )
                """,
                (
                    revision_id,
                    charter_id,
                    university_id,
                    "school-" + suffix,
                    "c" * 64,
                ),
            )
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                """,
                (release_id, "d" * 64),
            )

            def seed_batch(
                *,
                concurrency: int,
                completed: bool,
            ) -> str:
                batch_id = str(uuid4())
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, release_id, source_snapshot_sha256,
                        status, prompt_template_key,
                        prompt_template_version, response_schema_key,
                        response_schema_version, model_id, created_by,
                        batch_concurrency, extraction_contract_version,
                        created_at, completed_at
                    ) VALUES (
                        %s::uuid, %s, %s, 'REVIEW_READY',
                        'm8_rule_extract_units', 'v5',
                        'm8_rule_extract_units_v4', 'v1',
                        'deepseek-v4-pro', 'concurrency-test',
                        %s, 'SOURCE_UNIT_COVERAGE_V1',
                        NOW() - INTERVAL '1 second',
                        CASE WHEN %s THEN NOW() ELSE NULL END
                    )
                    """,
                    (
                        batch_id,
                        release_id,
                        snapshot,
                        concurrency,
                        completed,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch_plan (
                        batch_id, source_revision_id, identity_sha256,
                        context_sha256, total_batches, total_units
                    ) VALUES (
                        %s::uuid, %s::uuid, %s, %s, 1, 1
                    )
                    """,
                    (
                        batch_id,
                        revision_id,
                        "e" * 64,
                        "f" * 64,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch_checkpoint (
                        batch_id, initial_batch_index,
                        source_revision_id, extraction_version,
                        source_snapshot_sha256, prompt_key,
                        prompt_version, schema_key, schema_version,
                        model_id, extraction_skill_sha256,
                        rollout_policy_version, unitization_version,
                        hard_cue_inventory_version,
                        max_units_per_request, context_sha256,
                        unit_ids, unit_ids_sha256, outcomes,
                        candidates, attempt_count, recovery_path,
                        checkpoint_sha256
                    ) VALUES (
                        %s::uuid, 0, %s::uuid, 'source-unit-v3',
                        %s, 'm8_rule_extract_units', 'v5',
                        'm8_rule_extract_units_v4', 'v1',
                        'deepseek-v4-pro', %s, '',
                        'source-units-v5', 'hard-cues-v4', 12,
                        %s, ARRAY['rsu_aaaaaaaaaaaaaaaaaaaaaaaa'],
                        %s, '[]'::jsonb, '[]'::jsonb, 1,
                        '[]'::jsonb, %s
                    )
                    """,
                    (
                        batch_id,
                        revision_id,
                        snapshot,
                        skill_sha,
                        "1" * 64,
                        "2" * 64,
                        "3" * 64,
                    ),
                )
                return batch_id

            serial_batch_id = seed_batch(
                concurrency=1,
                completed=True,
            )
            concurrent_batch_id = seed_batch(
                concurrency=4,
                completed=True,
            )
            conn.execute(
                """
                INSERT INTO charter_rule_extraction_concurrency_acceptance (
                    acceptance_id, serial_batch_id,
                    concurrent_batch_id, source_snapshot_sha256,
                    serial_concurrency, concurrent_concurrency,
                    performance_target_ms, serial_elapsed_ms,
                    concurrent_elapsed_ms, serial_call_count,
                    concurrent_call_count, concurrent_recovery_count,
                    serial_permanent_failure_count,
                    concurrent_permanent_failure_count,
                    semantic_equal, semantic_report_sha256,
                    acceptance_status, report, verified_by
                ) VALUES (
                    %s, %s::uuid, %s::uuid, %s,
                    1, 4, 240000, 1000, 250, 1, 1, 0, 0, 0,
                    TRUE, %s, 'PASS', '{}'::jsonb, 'test'
                )
                """,
                (
                    acceptance_id,
                    serial_batch_id,
                    concurrent_batch_id,
                    snapshot,
                    "4" * 64,
                ),
            )

            def seed_policy(
                policy_version: str,
                *,
                model_id: str,
            ) -> None:
                conn.execute(
                    """
                    INSERT INTO charter_rule_extraction_rollout_policy (
                        policy_version, mode, extraction_version,
                        prompt_version, schema_version,
                        unitization_version, hard_cue_inventory_version,
                        batch_concurrency, model_id,
                        extraction_skill_sha256, activated_by,
                        eval_run_identity, eval_dataset_version,
                        eval_dataset_sha256, shadow_review_sha256,
                        status
                    ) VALUES (
                        %s, 'SOURCE_UNIT', 'source-unit-v3',
                        'v5', 'v1', 'source-units-v5', 'hard-cues-v4',
                        1, %s, %s, 'test', %s, 'test', %s, %s,
                        'ACTIVE'
                    )
                    """,
                    (
                        policy_version,
                        model_id,
                        skill_sha,
                        Jsonb({"kind": "TEST"}),
                        "5" * 64,
                        "0" * 64,
                    ),
                )

            seed_policy(mismatch_policy, model_id="other-model")
            conn.commit()

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_CONCURRENCY_POLICY_CONTRACT_CHANGED:model_id",
        ):
            activate_batch_concurrency_policy(
                dsn,
                acceptance_id=acceptance_id,
                policy_version=concurrent_policy,
                activated_by="review-test",
            )

        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            conn.execute(
                """
                UPDATE charter_rule_extraction_rollout_policy
                SET status = 'REVOKED'
                WHERE policy_version = %s
                """,
                (mismatch_policy,),
            )
            conn.execute(
                """
                INSERT INTO charter_rule_extraction_rollout_policy (
                    policy_version, mode, extraction_version,
                    prompt_version, schema_version,
                    unitization_version, hard_cue_inventory_version,
                    batch_concurrency, model_id,
                    extraction_skill_sha256, activated_by,
                    eval_run_identity, eval_dataset_version,
                    eval_dataset_sha256, shadow_review_sha256,
                    status
                ) VALUES (
                    %s, 'SOURCE_UNIT', 'source-unit-v3', 'v5', 'v1',
                    'source-units-v5', 'hard-cues-v4', 1,
                    'deepseek-v4-pro', %s, 'test', %s, 'test', %s,
                    %s, 'ACTIVE'
                )
                """,
                (
                    base_policy,
                    skill_sha,
                    Jsonb({"kind": "TEST"}),
                    "5" * 64,
                    "0" * 64,
                ),
            )
            conn.commit()

        active = activate_batch_concurrency_policy(
            dsn,
            acceptance_id=acceptance_id,
            policy_version=concurrent_policy,
            activated_by="review-test",
        )
        self.assertEqual(active["batch_concurrency"], 4)
        self.assertEqual(active["model_id"], "deepseek-v4-pro")
        self.assertEqual(active["extraction_skill_sha256"], skill_sha)
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            row = conn.execute(
                """
                SELECT shadow_batch_id, shadow_review_sha256
                FROM charter_rule_extraction_rollout_policy
                WHERE policy_version = %s
                """,
                (concurrent_policy,),
            ).fetchone()
        self.assertIsNone(row["shadow_batch_id"])
        self.assertEqual(row["shadow_review_sha256"], "0" * 64)

        rolled_back = activate_serial_concurrency_rollback(
            dsn,
            policy_version=rollback_policy,
            activated_by="review-test",
            reason="回退测试",
        )
        self.assertEqual(rolled_back["batch_concurrency"], 1)
        self.assertEqual(
            rolled_back["model_id"],
            "deepseek-v4-pro",
        )
        self.assertEqual(
            rolled_back["extraction_skill_sha256"],
            skill_sha,
        )


if __name__ == "__main__":
    unittest.main()
