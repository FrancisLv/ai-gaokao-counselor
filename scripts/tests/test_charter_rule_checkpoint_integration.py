from __future__ import annotations

import os
import unittest
from dataclasses import replace
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from charter_rule_checkpoint import (
    RuleExtractionCheckpoint,
    RuleExtractionCheckpointConflict,
    RuleExtractionCheckpointIdentity,
    RuleExtractionCheckpointIdentityMismatch,
    RuleExtractionCheckpointPlan,
    RuleExtractionCheckpointPlanMismatch,
    PostgresRuleExtractionCheckpointStore,
)
from process_charter_extractions import find_resumable_extraction_batch


class CharterRuleCheckpointIntegrationTests(unittest.TestCase):
    def test_checkpoints_are_immutable_resumable_and_batch_scoped(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")

        revision_id = str(uuid4())
        first_batch_id = str(uuid4())
        second_batch_id = str(uuid4())
        release_id = f"rel_checkpoint_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""
        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '检查点集成测试大学', '湖南')
                    """,
                    (university_id, f"cp-{uuid4().hex[:10]}"),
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
                        '检查点集成测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://checkpoint', %s, 1, 'text/plain',
                        'SOURCE_DECLARED', 'EXTRACTING', 'test'
                    )
                    """,
                    (
                        revision_id,
                        charter_id,
                        university_id,
                        f"school-{uuid4().hex[:8]}",
                        "a" * 64,
                    ),
                )
                conn.execute(
                    """
                    UPDATE charter_identity
                    SET current_revision_id = %s::uuid
                    WHERE charter_id = %s::uuid
                    """,
                    (revision_id, charter_id),
                )
                conn.execute(
                    """
                    INSERT INTO release (
                        release_id, status, manifest, manifest_sha256
                    ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                    """,
                    (release_id, "b" * 64),
                )
                for batch_id in (first_batch_id, second_batch_id):
                    conn.execute(
                        """
                        INSERT INTO rule_extraction_batch (
                            batch_id, release_id, source_snapshot_sha256,
                            prompt_template_key, prompt_template_version,
                            response_schema_key, response_schema_version,
                            model_id, created_by
                        ) VALUES (
                            %s::uuid, %s, %s, 'm8_rule_extract_units', 'v5',
                            'm8_rule_extract_units_v4', 'v1',
                            'deepseek-v4-pro', 'test'
                        )
                        """,
                        (batch_id, release_id, "c" * 64),
                    )
                conn.commit()

            store = PostgresRuleExtractionCheckpointStore(dsn)
            identity = RuleExtractionCheckpointIdentity(
                extraction_version="source-unit-v3",
                source_snapshot_sha256="c" * 64,
                prompt_key="m8_rule_extract_units",
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
                schema_version="v1",
                model_id="deepseek-v4-pro",
                extraction_skill_sha256="d" * 64,
                rollout_policy_version="policy-v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v4",
                max_units_per_request=12,
            )
            plan = RuleExtractionCheckpointPlan(
                batch_id=first_batch_id,
                source_revision_id=revision_id,
                identity_sha256=identity.identity_sha256,
                context_sha256="e" * 64,
                total_batches=2,
                total_units=13,
            )
            store.record_plan(plan)
            store.record_plan(plan)

            with self.assertRaises(
                RuleExtractionCheckpointIdentityMismatch
            ):
                store.record_plan(
                    replace(plan, identity_sha256="f" * 64)
                )
            with self.assertRaises(
                RuleExtractionCheckpointPlanMismatch
            ):
                store.record_plan(
                    replace(plan, context_sha256="f" * 64)
                )

            checkpoint = RuleExtractionCheckpoint(
                batch_id=first_batch_id,
                initial_batch_index=3,
                source_revision_id=revision_id,
                identity=identity,
                context_sha256="e" * 64,
                unit_ids=("rsu_aaaaaaaaaaaaaaaaaaaaaaaa",),
                outcomes=(
                    {
                        "unit_id": "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "evidence": [],
                        "review_note": "与资格无关。",
                        "failure_code": "",
                        "failure_message": "",
                        "attempt_count": 1,
                        "split_depth": 0,
                        "advisories": [],
                    },
                ),
                candidates=(),
                attempt_count=1,
                prefilter_observations=(
                    {
                        "unit_id": "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                        "prefilter_mode": "ENABLED",
                        "prefilter_version": "prefilter-v1",
                        "prefilter_attestation_id": (
                            "chre_prefilter_test"
                        ),
                        "proposed_route": "SAFE_SKIP",
                        "effective_route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": "NO_ELIGIBILITY_CONTENT",
                        "safe_skip_eligible": True,
                        "forced_main_reason": "",
                    },
                ),
            )
            store.save(checkpoint)
            store.save(checkpoint)
            with self.assertRaises(RuleExtractionCheckpointConflict):
                store.save(replace(checkpoint, attempt_count=2))

            loaded = store.load_batch(first_batch_id)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(
                loaded[0].content_sha256,
                checkpoint.content_sha256,
            )
            self.assertEqual(
                loaded[0].initial_batch_index,
                3,
            )
            self.assertEqual(
                loaded[0].prefilter_observations,
                checkpoint.prefilter_observations,
            )
            self.assertEqual(store.load_batch(second_batch_id), ())

            with psycopg.connect(dsn) as conn:
                with self.assertRaises(psycopg.errors.CheckViolation):
                    conn.execute(
                        """
                        UPDATE rule_extraction_batch_checkpoint
                        SET attempt_count = 99
                        WHERE batch_id = %s::uuid
                          AND initial_batch_index = 3
                        """,
                        (first_batch_id,),
                    )
            with psycopg.connect(dsn) as conn:
                with self.assertRaises(psycopg.errors.CheckViolation):
                    conn.execute(
                        """
                        UPDATE rule_extraction_batch_plan
                        SET total_units = 99
                        WHERE batch_id = %s::uuid
                          AND source_revision_id = %s::uuid
                        """,
                        (first_batch_id, revision_id),
                    )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_batch
                        WHERE batch_id = ANY(%s::uuid[])
                        """,
                        ([first_batch_id, second_batch_id],),
                    )
                    conn.execute(
                        "DELETE FROM release WHERE release_id = %s",
                        (release_id,),
                    )
                    if charter_id:
                        conn.execute(
                            """
                            UPDATE charter_identity
                            SET current_revision_id = NULL
                            WHERE charter_id = %s::uuid
                            """,
                            (charter_id,),
                        )
                        conn.execute(
                            """
                            DELETE FROM charter_revision
                            WHERE revision_id = %s::uuid
                            """,
                            (revision_id,),
                        )
                        conn.execute(
                            """
                            DELETE FROM charter_identity
                            WHERE charter_id = %s::uuid
                            """,
                            (charter_id,),
                        )
                    conn.execute(
                        "DELETE FROM university WHERE id = %s",
                        (university_id,),
                    )

    def test_worker_resumes_the_same_extracting_batch_or_fails_closed(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")

        revision_id = str(uuid4())
        batch_id = str(uuid4())
        session_id = str(uuid4())
        run_id = str(uuid4())
        release_id = f"rel_resume_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""
        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '恢复批次测试大学', '湖南')
                    """,
                    (university_id, f"rs-{uuid4().hex[:10]}"),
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
                        '恢复批次测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://resume', %s, 1, 'text/plain',
                        'SOURCE_DECLARED', 'EXTRACTING', 'test'
                    )
                    """,
                    (
                        revision_id,
                        charter_id,
                        university_id,
                        f"school-{uuid4().hex[:8]}",
                        "a" * 64,
                    ),
                )
                conn.execute(
                    """
                    UPDATE charter_identity
                    SET current_revision_id = %s::uuid
                    WHERE charter_id = %s::uuid
                    """,
                    (revision_id, charter_id),
                )
                conn.execute(
                    """
                    INSERT INTO release (
                        release_id, status, manifest, manifest_sha256
                    ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                    """,
                    (release_id, "b" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_batch (
                        batch_id, release_id, source_snapshot_sha256,
                        status, prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by, rollout_policy_version,
                        rollout_role
                    ) VALUES (
                        %s::uuid, %s, %s, 'EXTRACTING',
                        'm8_rule_extract_units', 'v5',
                        'm8_rule_extract_units_v4', 'v1',
                        'deepseek-v4-pro', 'test', 'policy-v1', 'CONTROL'
                    )
                    """,
                    (batch_id, release_id, "c" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO chat_session (
                        id, user_id, principal_id, status, current_node
                    ) VALUES (
                        %s::uuid, 'rule-extract-service',
                        'rule-extract-service', 'active', 'RULE_EXTRACTING'
                    )
                    """,
                    (session_id,),
                )
                conn.execute(
                    """
                    INSERT INTO run (
                        run_id, session_id, principal_id, task_kind,
                        task_input, state, stage, release_id
                    ) VALUES (
                        %s::uuid, %s::uuid, 'rule-extract-service',
                        'POLICY_QA',
                        jsonb_build_object(
                            'kind', 'RULE_EXTRACT',
                            'batch_id', %s::text
                        ),
                        'RUNNING', 'RULE_EXTRACTING', %s
                    )
                    """,
                    (run_id, session_id, batch_id, release_id),
                )
                conn.commit()

            expected = {
                "release_id": release_id,
                "snapshot_sha256": "c" * 64,
                "prompt_key": "m8_rule_extract_units",
                "prompt_version": "v5",
                "schema_key": "m8_rule_extract_units_v4",
                "schema_version": "v1",
                "model_id": "deepseek-v4-pro",
                "rollout_policy_version": "policy-v1",
                "rollout_role": "CONTROL",
                "shadow_of_batch_id": "",
            }
            resumed = find_resumable_extraction_batch(dsn, **expected)
            self.assertEqual(
                resumed,
                (batch_id, session_id, run_id),
            )

            with self.assertRaisesRegex(
                ValueError,
                "RULE_EXTRACTION_RESUME_IDENTITY_MISMATCH",
            ):
                find_resumable_extraction_batch(
                    dsn,
                    **{**expected, "model_id": "deepseek-flash"},
                )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                status = conn.execute(
                    """
                    SELECT status, error_message
                    FROM rule_extraction_batch
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
            self.assertEqual(status["status"], "FAILED")
            self.assertIn(
                "RULE_EXTRACTION_RESUME_IDENTITY_MISMATCH",
                status["error_message"],
            )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        "DELETE FROM run WHERE run_id = %s::uuid",
                        (run_id,),
                    )
                    conn.execute(
                        "DELETE FROM chat_session WHERE id = %s::uuid",
                        (session_id,),
                    )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_batch
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    conn.execute(
                        "DELETE FROM release WHERE release_id = %s",
                        (release_id,),
                    )
                    if charter_id:
                        conn.execute(
                            """
                            UPDATE charter_identity
                            SET current_revision_id = NULL
                            WHERE charter_id = %s::uuid
                            """,
                            (charter_id,),
                        )
                        conn.execute(
                            """
                            DELETE FROM charter_revision
                            WHERE revision_id = %s::uuid
                            """,
                            (revision_id,),
                        )
                        conn.execute(
                            """
                            DELETE FROM charter_identity
                            WHERE charter_id = %s::uuid
                            """,
                            (charter_id,),
                        )
                    conn.execute(
                        "DELETE FROM university WHERE id = %s",
                        (university_id,),
                    )


if __name__ == "__main__":
    unittest.main()
