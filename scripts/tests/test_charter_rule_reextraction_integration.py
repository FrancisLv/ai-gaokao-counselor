from __future__ import annotations

import copy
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

from charter_rule_coverage_store import (
    persist_source_unit_extraction,
    persist_source_unit_reextraction,
)
from charter_rule_extraction import (
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
    sha256_text,
)
from province_adapter import load_province_adapter
from process_charter_extractions import claim_reextraction_job
from process_charter_extractions import validate_reextraction_outcome


class ScriptedUnitModel:
    def __init__(self, respond):
        self.respond = respond

    def extract_units(self, request):
        return {"units": self.respond(request)}


class SourceUnitReextractionIntegrationTests(unittest.TestCase):
    def test_reextraction_preserves_sibling_in_shared_semantic_group(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        text = (
            "第一章 录取规则\n"
            "第十三条 英语专业要求\n"
            "（1）英语专业只招收英语语种考生。\n"
            "（2）英语专业只招收英语语种考生。\n"
        )
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel_semantic_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""
        job_id = ""

        def initial_response(request):
            response = []
            for unit in request.units:
                if "只招收英语语种考生" not in unit.text:
                    response.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "背景说明。",
                        }
                    )
                    continue
                response.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "英语专业限招英语语种。",
                    }
                )
            return response

        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            university_id = conn.execute(
                "SELECT nextval('university_id_seq') AS id"
            ).fetchone()["id"]
            conn.execute(
                """
                INSERT INTO university (id, school_id, name, province)
                VALUES (%s, %s, '语义组重抽测试大学', '湖南')
                """,
                (university_id, f"sg{uuid4().hex[:12]}"),
            )
            conn.commit()
        try:
            initial = self._extract(
                text,
                revision_id,
                initial_response,
                university_id=university_id,
            )
            self.assertTrue(initial.succeeded, initial.failure)
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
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
                        '语义组重抽测试章程', ARRAY['湖南'],
                        ARRAY['历史类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://semantic-reextraction', %s, 1, 'text/plain',
                        'SOURCE_DECLARED', 'REVIEW_READY', 'test'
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
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v4',
                        'm8_rule_extract_units_v3', 'v1',
                        'test-model', 'test'
                    )
                    """,
                    (
                        batch_id,
                        initial.source_snapshot_sha256,
                    ),
                )
                conn.commit()

            persist_source_unit_extraction(
                dsn,
                batch_id=batch_id,
                result=initial,
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                active_candidates = conn.execute(
                    """
                    SELECT mapped.unit_id,
                           mapped.candidate_id::text,
                           member.semantic_rule_id
                    FROM rule_source_unit_candidate mapped
                    JOIN rule_extraction_candidate candidate
                      ON candidate.batch_id = mapped.batch_id
                     AND candidate.candidate_id = mapped.candidate_id
                    JOIN rule_extraction_semantic_member member
                      ON member.batch_id = mapped.batch_id
                     AND member.candidate_id = mapped.candidate_id
                     AND member.active
                    WHERE mapped.batch_id = %s::uuid
                      AND mapped.active
                      AND candidate.normalized_rule IS NOT NULL
                    ORDER BY mapped.unit_id
                    """,
                    (batch_id,),
                ).fetchall()
                self.assertEqual(len(active_candidates), 2)
                self.assertEqual(
                    {
                        row["semantic_rule_id"]
                        for row in active_candidates
                    },
                    {active_candidates[0]["semantic_rule_id"]},
                )
                semantic_rule_id = active_candidates[0][
                    "semantic_rule_id"
                ]
                target_unit_id = active_candidates[1]["unit_id"]
                target_candidate_id = active_candidates[1][
                    "candidate_id"
                ]
                sibling_unit_id = active_candidates[0]["unit_id"]
                sibling_candidate_id = active_candidates[0][
                    "candidate_id"
                ]
            job = self._create_reextraction_job(
                dsn,
                batch_id=batch_id,
                revision_id=revision_id,
                unit_ids=(target_unit_id, sibling_unit_id),
                semantic_rule_id=semantic_rule_id,
                candidate_id=target_candidate_id,
            )
            job_id = str(job["job_id"])
            reextracted = self._extract(
                text,
                revision_id,
                lambda request: [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "重抽确认无需规则。",
                    }
                    for unit in request.units
                ],
                unit_ids=(target_unit_id,),
                university_id=university_id,
            )
            persist_source_unit_reextraction(
                dsn,
                job=job,
                result=reextracted,
                requested_unit_ids=(target_unit_id,),
                success_payload={
                    "candidate_count": 0,
                    "clause_classification": "NOT_RELEVANT",
                    "review_note": "重抽确认无需规则。",
                    "requested_unit_count": 1,
                },
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                active_candidate_ids = {
                    row["candidate_id"]
                    for row in conn.execute(
                        """
                        SELECT candidate_id::text
                        FROM rule_source_unit_candidate
                        WHERE batch_id = %s::uuid
                          AND active
                          AND unit_id = ANY(%s::text[])
                        """,
                        (
                            batch_id,
                            [
                                row["unit_id"]
                                for row in active_candidates
                            ],
                        ),
                    ).fetchall()
                }
                semantic_members = conn.execute(
                    """
                    SELECT candidate_id::text, active
                    FROM rule_extraction_semantic_member
                    WHERE batch_id = %s::uuid
                      AND semantic_rule_id = %s
                    ORDER BY candidate_id
                    """,
                    (batch_id, semantic_rule_id),
                ).fetchall()
                semantic_rule = conn.execute(
                    """
                    SELECT status, representative_candidate_id::text,
                           merged_candidate_count,
                           merged_evidence_count
                    FROM rule_extraction_semantic_rule
                    WHERE batch_id = %s::uuid
                      AND semantic_rule_id = %s
                    """,
                    (batch_id, semantic_rule_id),
                ).fetchone()

            self.assertEqual(
                active_candidate_ids,
                {sibling_candidate_id},
            )
            self.assertEqual(
                {
                    row["candidate_id"]
                    for row in semantic_members
                    if row["active"]
                },
                {sibling_candidate_id},
            )
            self.assertEqual(semantic_rule["status"], "CURRENT")
            self.assertEqual(
                semantic_rule["representative_candidate_id"],
                sibling_candidate_id,
            )
            self.assertEqual(
                semantic_rule["merged_candidate_count"],
                1,
            )
            self.assertEqual(
                semantic_rule["merged_evidence_count"],
                2,
            )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        """
                        DELETE FROM rule_source_unit_disposition_revision
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    if job_id:
                        conn.execute(
                            """
                            UPDATE rule_extraction_feedback
                            SET feedback_kind = 'MISSING_RULE',
                                candidate_id = NULL,
                                semantic_rule_id = NULL
                            WHERE feedback_id = (
                                SELECT feedback_id
                                FROM rule_reextraction_job
                                WHERE job_id = %s::uuid
                            )
                            """,
                            (job_id,),
                        )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_candidate
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    if job_id:
                        conn.execute(
                            """
                            DELETE FROM rule_reextraction_job
                            WHERE job_id = %s::uuid
                            """,
                            (job_id,),
                        )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_batch
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    conn.execute(
                        """
                        DELETE FROM rule_template
                        WHERE source_revision_id = %s::uuid
                        """,
                        (revision_id,),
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

    def test_advisory_reextraction_persists_structured_advisory(self) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        text = (
            "第一章 录取规则\n"
            "第十六条 体检提醒\n"
            "色盲、色弱谨慎填报的专业：农学、园艺。\n"
        )
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel_advisory_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""
        advisory_job_id = ""
        try:
            initial = self._extract(
                text,
                revision_id,
                lambda request: [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "初次抽取未识别提醒。",
                    }
                    for unit in request.units
                ],
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '提醒重抽测试大学', '湖南')
                    """,
                    (university_id, f"ra{uuid4().hex[:12]}"),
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
                        '提醒重抽测试章程', ARRAY['湖南'],
                        ARRAY['历史类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://advisory-reextraction', %s, 1, 'text/plain',
                        'SOURCE_DECLARED', 'REVIEW_READY', 'test'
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
                    INSERT INTO charter_processing_artifact (
                        revision_id, artifact_kind, artifact_id,
                        content_sha256, text_content
                    ) VALUES (
                        %s::uuid, 'PARSED_TEXT', 'parsed-text-v1',
                        %s, %s
                    )
                    """,
                    (revision_id, sha256_text(text), text),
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
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v6',
                        'm8_rule_extract_units_v4', 'v1',
                        'test-model', 'test'
                    )
                    """,
                    (batch_id, initial.source_snapshot_sha256),
                )
                conn.commit()

            persist_source_unit_extraction(
                dsn,
                batch_id=batch_id,
                result=initial,
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                unit = conn.execute(
                    """
                    SELECT unit_id
                    FROM rule_source_unit
                    WHERE batch_id = %s::uuid
                      AND text_content LIKE '%%谨慎填报的专业%%'
                    """,
                    (batch_id,),
                ).fetchone()
                coverage = conn.execute(
                    """
                    SELECT source_snapshot_sha256,
                           unit_snapshot_sha256
                    FROM rule_extraction_coverage
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                skill = conn.execute(
                    """
                    SELECT skill_version_id, content_sha256
                    FROM rule_extraction_skill_version
                    ORDER BY created_at
                    LIMIT 1
                    """
                ).fetchone()
                feedback_id = conn.execute(
                    """
                    INSERT INTO rule_extraction_feedback (
                        batch_id, doc_id, feedback_kind, reason_code,
                        reason_label, review_note, source_snapshot_sha256,
                        reviewed_by, idempotency_key,
                        target_contract_version
                    ) VALUES (
                        %s::uuid, %s, 'MISSING_ADVISORY',
                        'ADVISORY_NOT_EXTRACTED', '漏掉了资格风险提醒',
                        '该条应恢复为谨慎填报提醒。', %s,
                        'reviewer', %s, 'SOURCE_UNIT_FEEDBACK_V1'
                    )
                    RETURNING feedback_id::text
                    """,
                    (
                        batch_id,
                        f"charter:{revision_id}",
                        coverage["source_snapshot_sha256"],
                        f"feedback-{uuid4().hex}",
                    ),
                ).fetchone()["feedback_id"]
                advisory_job_id = conn.execute(
                    """
                    INSERT INTO rule_reextraction_job (
                        feedback_id, skill_version_id, status,
                        attempt_count, source_snapshot_sha256,
                        unit_snapshot_sha256, skill_content_sha256,
                        extraction_version, prompt_key, prompt_version,
                        schema_key, schema_version,
                        reextraction_contract_version
                    ) VALUES (
                        %s::uuid, %s, 'QUEUED', 0, %s, %s, %s,
                        'source-unit-v1', 'm8_rule_reextract_units', 'v7',
                        'm8_rule_extract_units_v4', 'v1',
                        'SOURCE_UNIT_REEXTRACT_V1'
                    )
                    RETURNING job_id::text
                    """,
                    (
                        feedback_id,
                        skill["skill_version_id"],
                        coverage["source_snapshot_sha256"],
                        coverage["unit_snapshot_sha256"],
                        skill["content_sha256"],
                    ),
                ).fetchone()["job_id"]
                conn.execute(
                    """
                    INSERT INTO rule_reextraction_job_unit (
                        job_id, batch_id, unit_id, original_ordinal
                    ) VALUES (%s::uuid, %s::uuid, %s, 0)
                    """,
                    (advisory_job_id, batch_id, unit["unit_id"]),
                )
                conn.execute(
                    """
                    UPDATE rule_reextraction_job
                    SET status = 'RUNNING',
                        attempt_count = 1,
                        started_at = clock_timestamp(),
                        lease_owner = 'advisory-reextract-test',
                        lease_epoch = 1,
                        lease_expires_at =
                            clock_timestamp() + interval '1 minute',
                        heartbeat_at = clock_timestamp()
                    WHERE job_id = %s::uuid
                    """,
                    (advisory_job_id,),
                )
                conn.commit()

            reextracted = self._extract(
                text,
                revision_id,
                lambda request: [
                    {
                        "unit_id": requested.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": "色盲、色弱",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["农学", "园艺"],
                                "evidence": [
                                    {
                                        "source_unit_id": (
                                            requested.unit_id
                                        ),
                                        "quote": requested.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": (
                                            requested.unit_id
                                        ),
                                        "quote": requested.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "恢复资格风险提醒。",
                    }
                    for requested in request.units
                    if requested.unit_id == unit["unit_id"]
                ],
                unit_ids=(unit["unit_id"],),
            )
            claimed = {
                "job_id": advisory_job_id,
                "batch_id": batch_id,
                "feedback_kind": "MISSING_ADVISORY",
                "lease_owner": "advisory-reextract-test",
                "lease_epoch": 1,
            }
            validate_reextraction_outcome(claimed, reextracted)
            result_json = persist_source_unit_reextraction(
                dsn,
                job=claimed,
                result=reextracted,
                requested_unit_ids=(unit["unit_id"],),
                success_payload={
                    "candidate_count": 0,
                    "clause_classification": "ADVISORY",
                    "review_note": "恢复资格风险提醒。",
                    "requested_unit_count": 1,
                },
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                persisted = conn.execute(
                    """
                    SELECT advisory.kind, advisory.condition_text,
                           advisory.major_names, advisory.review_status,
                           job.status
                    FROM eligibility_advisory advisory
                    JOIN rule_reextraction_job job
                      ON job.job_id = %s::uuid
                    WHERE advisory.batch_id = %s::uuid
                      AND advisory.source_unit_id = %s
                    """,
                    (advisory_job_id, batch_id, unit["unit_id"]),
                ).fetchall()
                evidence_count = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM eligibility_advisory_evidence
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["count"]

            self.assertEqual(result_json["candidate_ids"], [])
            self.assertEqual(len(persisted), 1)
            self.assertEqual(persisted[0]["kind"], "HEALTH")
            self.assertEqual(persisted[0]["condition_text"], "色盲、色弱")
            self.assertEqual(persisted[0]["major_names"], ["农学", "园艺"])
            self.assertEqual(persisted[0]["review_status"], "PENDING")
            self.assertEqual(persisted[0]["status"], "SUCCEEDED")
            self.assertEqual(evidence_count, 2)
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        """
                        DELETE FROM rule_source_unit_disposition_revision
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_candidate
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    if advisory_job_id:
                        conn.execute(
                            """
                            DELETE FROM rule_reextraction_job
                            WHERE job_id = %s::uuid
                            """,
                            (advisory_job_id,),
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

    def test_reextraction_persists_templates_before_success(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业只招英语语种考生。\n"
        )
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel_reextract_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""
        job_id = ""
        failure_job_id = ""
        try:
            initial = self._extract(
                text,
                revision_id,
                lambda request: [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "初次抽取未识别规则。",
                    }
                    for unit in request.units
                ],
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '反馈重抽测试大学', '湖南')
                    """,
                    (university_id, f"rt{uuid4().hex[:12]}"),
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
                        '反馈重抽测试章程', ARRAY['湖南'],
                        ARRAY['历史类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://reextraction', %s, 1, 'text/plain',
                        'SOURCE_DECLARED', 'REVIEW_READY', 'test'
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
                    INSERT INTO charter_processing_artifact (
                        revision_id, artifact_kind, artifact_id,
                        content_sha256, text_content
                    ) VALUES (
                        %s::uuid, 'PARSED_TEXT', 'parsed-text-v1',
                        %s, %s
                    )
                    """,
                    (revision_id, sha256_text(text), text),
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
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v2',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test'
                    )
                    """,
                    (batch_id, initial.source_snapshot_sha256),
                )
                conn.commit()

            persist_source_unit_extraction(
                dsn,
                batch_id=batch_id,
                result=initial,
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                unit = conn.execute(
                    """
                    SELECT unit_id
                    FROM rule_source_unit
                    WHERE batch_id = %s::uuid
                      AND text_content LIKE '%%只招英语语种考生%%'
                    """,
                    (batch_id,),
                ).fetchone()
                coverage = conn.execute(
                    """
                    SELECT source_snapshot_sha256,
                           unit_snapshot_sha256
                    FROM rule_extraction_coverage
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                skill = conn.execute(
                    """
                    SELECT skill_version_id, content_sha256
                    FROM rule_extraction_skill_version
                    ORDER BY created_at
                    LIMIT 1
                    """
                ).fetchone()
                feedback_id = conn.execute(
                    """
                    INSERT INTO rule_extraction_feedback (
                        batch_id, doc_id, feedback_kind, reason_code,
                        reason_label, review_note, source_snapshot_sha256,
                        reviewed_by, idempotency_key,
                        target_contract_version
                    ) VALUES (
                        %s::uuid, %s, 'MISSING_RULE', 'MISSING_RULE',
                        '漏掉规则', '该条应形成语种限制。', %s,
                        'reviewer', %s, 'SOURCE_UNIT_FEEDBACK_V1'
                    )
                    RETURNING feedback_id::text
                    """,
                    (
                        batch_id,
                        f"charter:{initial.source_units.revision_id}",
                        coverage["source_snapshot_sha256"],
                        f"feedback-{uuid4().hex}",
                    ),
                ).fetchone()["feedback_id"]
                job_id = conn.execute(
                    """
                    INSERT INTO rule_reextraction_job (
                        feedback_id, skill_version_id, status,
                        attempt_count, source_snapshot_sha256,
                        unit_snapshot_sha256, skill_content_sha256,
                        extraction_version, prompt_key, prompt_version,
                        schema_key, schema_version,
                        reextraction_contract_version
                    ) VALUES (
                        %s::uuid, %s, 'QUEUED', 0, %s, %s, %s,
                        'source-unit-v1', 'm8_rule_reextract_units', 'v2',
                        'm8_rule_extract_units_v1', 'v1',
                        'SOURCE_UNIT_REEXTRACT_V1'
                    )
                    RETURNING job_id::text
                    """,
                    (
                        feedback_id,
                        skill["skill_version_id"],
                        coverage["source_snapshot_sha256"],
                        coverage["unit_snapshot_sha256"],
                        skill["content_sha256"],
                    ),
                ).fetchone()["job_id"]
                conn.execute(
                    """
                    INSERT INTO rule_reextraction_job_unit (
                        job_id, batch_id, unit_id, original_ordinal
                    ) VALUES (%s::uuid, %s::uuid, %s, 0)
                    """,
                    (job_id, batch_id, unit["unit_id"]),
                )
                conn.commit()

            reextracted = self._extract(
                text,
                revision_id,
                lambda request: [
                    {
                        "unit_id": requested.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": (
                                            requested.unit_id
                                        ),
                                        "quote": requested.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": (
                                            requested.unit_id
                                        ),
                                        "quote": requested.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "反馈要求补充语种限制。",
                    }
                    for requested in request.units
                    if requested.unit_id == unit["unit_id"]
                ],
                unit_ids=(unit["unit_id"],),
            )
            self.assertTrue(reextracted.rule_templates)

            claimed = claim_reextraction_job(
                dsn,
                worker_id="reextract-worker",
                lease_seconds=30,
            )
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed["job_id"], job_id)
            self.assertEqual(claimed["lease_owner"], "reextract-worker")
            self.assertEqual(claimed["lease_epoch"], 1)
            result_json = persist_source_unit_reextraction(
                dsn,
                job=claimed,
                result=reextracted,
                requested_unit_ids=(unit["unit_id"],),
                success_payload={
                    "candidate_count": len(reextracted.candidates),
                    "clause_classification": "RULE",
                    "review_note": "反馈要求补充语种限制。",
                    "requested_unit_count": 1,
                },
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                persisted = conn.execute(
                    """
                    SELECT candidate.rule_template_id,
                           template.template_id,
                           job.status, job.result_json
                    FROM rule_extraction_candidate candidate
                    JOIN rule_template template
                      ON template.template_id =
                         candidate.rule_template_id
                    JOIN rule_reextraction_job job
                      ON job.job_id = %s::uuid
                    WHERE candidate.batch_id = %s::uuid
                      AND candidate.rule_template_id IS NOT NULL
                    """,
                    (job_id, batch_id),
                ).fetchall()
                template_count = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM rule_template
                    WHERE source_revision_id = %s::uuid
                    """,
                    (revision_id,),
                ).fetchone()["count"]
                candidate_count = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM rule_extraction_candidate
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["count"]

            self.assertEqual(len(persisted), 1)
            self.assertEqual(
                persisted[0]["rule_template_id"],
                persisted[0]["template_id"],
            )
            self.assertEqual(persisted[0]["status"], "SUCCEEDED")
            self.assertEqual(template_count, 1)
            self.assertEqual(len(result_json["candidate_ids"]), 1)
            self.assertEqual(len(result_json["rule_template_ids"]), 1)
            with self.assertRaises(ValueError):
                persist_source_unit_reextraction(
                    dsn,
                    job=claimed,
                    result=reextracted,
                    requested_unit_ids=(unit["unit_id"],),
                    success_payload={
                        "candidate_count": len(reextracted.candidates),
                        "clause_classification": "RULE",
                        "review_note": "重复提交。",
                        "requested_unit_count": 1,
                    },
                )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT count(*) AS count
                        FROM rule_extraction_candidate
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    ).fetchone()["count"],
                    candidate_count,
                )

            failure_result = copy.deepcopy(reextracted)
            failure_result.candidates[0]["rule_template_id"] = (
                "rule_template_" + "f" * 24
            )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                failure_feedback_id = conn.execute(
                    """
                    INSERT INTO rule_extraction_feedback (
                        batch_id, doc_id, feedback_kind, reason_code,
                        reason_label, review_note, source_snapshot_sha256,
                        reviewed_by, idempotency_key,
                        target_contract_version
                    ) VALUES (
                        %s::uuid, %s, 'MISSING_RULE', 'MISSING_RULE',
                        '漏掉规则', '故障注入。', %s,
                        'reviewer', %s, 'SOURCE_UNIT_FEEDBACK_V1'
                    )
                    RETURNING feedback_id::text
                    """,
                    (
                        batch_id,
                        f"charter:{initial.source_units.revision_id}",
                        coverage["source_snapshot_sha256"],
                        f"feedback-{uuid4().hex}",
                    ),
                ).fetchone()["feedback_id"]
                failure_job_id = conn.execute(
                    """
                    INSERT INTO rule_reextraction_job (
                        feedback_id, skill_version_id, status,
                        attempt_count, source_snapshot_sha256,
                        unit_snapshot_sha256, skill_content_sha256,
                        extraction_version, prompt_key, prompt_version,
                        schema_key, schema_version,
                        reextraction_contract_version, started_at
                    ) VALUES (
                        %s::uuid, %s, 'RUNNING', 1, %s, %s, %s,
                        'source-unit-v1', 'm8_rule_reextract_units', 'v2',
                        'm8_rule_extract_units_v1', 'v1',
                        'SOURCE_UNIT_REEXTRACT_V1', clock_timestamp()
                    )
                    RETURNING job_id::text
                    """,
                    (
                        failure_feedback_id,
                        skill["skill_version_id"],
                        coverage["source_snapshot_sha256"],
                        coverage["unit_snapshot_sha256"],
                        skill["content_sha256"],
                    ),
                ).fetchone()["job_id"]
                conn.execute(
                    """
                    INSERT INTO rule_reextraction_job_unit (
                        job_id, batch_id, unit_id, original_ordinal
                    ) VALUES (%s::uuid, %s::uuid, %s, 0)
                    """,
                    (failure_job_id, batch_id, unit["unit_id"]),
                )
                conn.commit()

            with self.assertRaisesRegex(
                ValueError,
                "REEXTRACTION_RULE_TEMPLATE_MISSING",
            ):
                persist_source_unit_reextraction(
                    dsn,
                    job={
                        "job_id": failure_job_id,
                        "batch_id": batch_id,
                    },
                    result=failure_result,
                    requested_unit_ids=(unit["unit_id"],),
                    success_payload={
                        "candidate_count": 1,
                        "clause_classification": "RULE",
                        "review_note": "故障注入。",
                        "requested_unit_count": 1,
                    },
                )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                failed_job = conn.execute(
                    """
                    SELECT status, result_json
                    FROM rule_reextraction_job
                    WHERE job_id = %s::uuid
                    """,
                    (failure_job_id,),
                ).fetchone()
                self.assertEqual(failed_job["status"], "RUNNING")
                self.assertEqual(failed_job["result_json"], {})
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT count(*) AS count
                        FROM rule_template
                        WHERE source_revision_id = %s::uuid
                        """,
                        (revision_id,),
                    ).fetchone()["count"],
                    1,
                )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        """
                        DELETE FROM rule_source_unit_disposition_revision
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_candidate
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    if job_id:
                        conn.execute(
                            """
                            DELETE FROM rule_reextraction_job
                            WHERE job_id = %s::uuid
                            """,
                            (job_id,),
                        )
                    if failure_job_id:
                        conn.execute(
                            """
                            DELETE FROM rule_reextraction_job
                            WHERE job_id = %s::uuid
                            """,
                            (failure_job_id,),
                        )
                    conn.execute(
                        """
                        DELETE FROM rule_extraction_batch
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
                    conn.execute(
                        """
                        DELETE FROM rule_template
                        WHERE source_revision_id = %s::uuid
                        """,
                        (revision_id,),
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

    def _create_reextraction_job(
        self,
        dsn: str,
        *,
        batch_id: str,
        revision_id: str,
        unit_ids: tuple[str, ...],
        semantic_rule_id: str,
        candidate_id: str,
    ) -> dict:
        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            coverage = conn.execute(
                """
                SELECT source_snapshot_sha256, unit_snapshot_sha256
                FROM rule_extraction_coverage
                WHERE batch_id = %s::uuid
                """,
                (batch_id,),
            ).fetchone()
            skill = conn.execute(
                """
                SELECT skill_version_id, content_sha256
                FROM rule_extraction_skill_version
                ORDER BY created_at
                LIMIT 1
                """
            ).fetchone()
            feedback_id = conn.execute(
                """
                INSERT INTO rule_extraction_feedback (
                    batch_id, doc_id, candidate_id,
                    feedback_kind, reason_code,
                    reason_label, review_note, source_snapshot_sha256,
                    semantic_rule_id, reviewed_by, idempotency_key,
                    target_contract_version
                ) VALUES (
                    %s::uuid, %s, %s::uuid,
                    'WRONG_RULE', 'WRONG_RULE',
                    '误抽规则', '目标候选应从语义组中退役。', %s,
                    %s, 'reviewer', %s, 'SOURCE_UNIT_FEEDBACK_V1'
                )
                RETURNING feedback_id::text
                """,
                (
                    batch_id,
                    f"charter:{revision_id}",
                    candidate_id,
                    coverage["source_snapshot_sha256"],
                    semantic_rule_id,
                    f"semantic-feedback-{uuid4().hex}",
                ),
            ).fetchone()["feedback_id"]
            job_id = conn.execute(
                """
                INSERT INTO rule_reextraction_job (
                    feedback_id, skill_version_id, status,
                    attempt_count, source_snapshot_sha256,
                    unit_snapshot_sha256, skill_content_sha256,
                    extraction_version, prompt_key, prompt_version,
                    schema_key, schema_version,
                    reextraction_contract_version
                ) VALUES (
                    %s::uuid, %s, 'QUEUED', 0, %s, %s, %s,
                    'source-unit-v1', 'm8_rule_reextract_units', 'v7',
                    'm8_rule_extract_units_v4', 'v1',
                    'SOURCE_UNIT_REEXTRACT_V1'
                )
                RETURNING job_id::text
                """,
                (
                    feedback_id,
                    skill["skill_version_id"],
                    coverage["source_snapshot_sha256"],
                    coverage["unit_snapshot_sha256"],
                    skill["content_sha256"],
                ),
            ).fetchone()["job_id"]
            for ordinal, unit_id in enumerate(unit_ids):
                conn.execute(
                    """
                    INSERT INTO rule_reextraction_job_unit (
                        job_id, batch_id, unit_id, original_ordinal
                    ) VALUES (%s::uuid, %s::uuid, %s, %s)
                    """,
                    (job_id, batch_id, unit_id, ordinal),
                )
            conn.execute(
                """
                UPDATE rule_reextraction_job
                SET status = 'RUNNING',
                    attempt_count = 1,
                    started_at = clock_timestamp(),
                    lease_owner = 'semantic-reextraction-test',
                    lease_epoch = 1,
                    lease_expires_at =
                        clock_timestamp() + interval '1 minute',
                    heartbeat_at = clock_timestamp()
                WHERE job_id = %s::uuid
                """,
                (job_id,),
            )
            conn.commit()
        return {
            "job_id": job_id,
            "batch_id": batch_id,
            "lease_owner": "semantic-reextraction-test",
            "lease_epoch": 1,
        }

    def _extract(
        self,
        text: str,
        revision_id: str,
        respond,
        *,
        unit_ids=(),
        university_id: int = 2001,
    ):
        return resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            CharterRuleExtractionRequest(
                charter=ParsedCharter(
                    source_revision_id=revision_id,
                    title="反馈重抽测试章程",
                    school_name="反馈重抽测试大学",
                    school_id="reextraction-test",
                    university_id=university_id,
                    application_year=2025,
                    provinces=("湖南",),
                    categories=("历史类",),
                    batches=("本科批",),
                    text=text,
                ),
                plan=EnrollmentPlanSnapshot(
                    rows=(
                        {
                            "province": "湖南",
                            "year": 2025,
                            "category": "历史类",
                            "batch": "本科批",
                            "major_group": "（01）",
                            "major_code": "11",
                            "major_name": "英语",
                            "major_note": "",
                        },
                    ),
                    province_adapter=load_province_adapter("湖南", 2025),
                ),
                policy=CharterRuleExtractionPolicy(
                    version="source-unit-v1",
                    prompt_version="v4",
                    schema_key="m8_rule_extract_units_v3",
                ),
                rule_model=ScriptedUnitModel(respond),
                unit_ids=tuple(unit_ids),
            )
        )


if __name__ == "__main__":
    unittest.main()
