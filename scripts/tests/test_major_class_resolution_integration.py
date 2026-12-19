from __future__ import annotations

import hashlib
import json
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

from major_class_resolution_store import (  # noqa: E402
    decide_major_class_resolution,
    enqueue_major_class_dependency_change,
    ensure_major_class_resolutions,
    import_major_catalog_version,
    load_current_major_class_resolutions,
    load_national_catalog,
    load_school_major_directory_candidates,
)
import major_class_resolution  # noqa: E402
from major_class_resolution_recompute import (  # noqa: E402
    process_major_class_resolution_recompute_job,
)
import rule_projection  # noqa: E402


def create_charter_revision(
    conn,
    *,
    university_name: str,
    sha_character: str,
    province: str = "湖南",
    category: str = "物理类",
    batch: str = "本科批",
) -> tuple[int, str]:
    university_id = conn.execute(
        "SELECT nextval('university_id_seq') AS id"
    ).fetchone()["id"]
    conn.execute(
        """
        INSERT INTO university (id, school_id, name, province)
        VALUES (%s, %s, %s, '湖南')
        """,
        (
            university_id,
            f"mcr-{uuid4().hex[:12]}",
            university_name,
        ),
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
    revision_id = str(uuid4())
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
            %s, ARRAY[%s],
            ARRAY[%s], ARRAY[%s],
            clock_timestamp(), 'TEST', CURRENT_DATE,
            'test://major-class-resolution', %s, 1,
            'text/plain', 'SOURCE_DECLARED',
            'REVIEW_READY', 'test'
        )
        """,
        (
            revision_id,
            charter_id,
            university_id,
            f"mcr-{uuid4().hex[:8]}",
            university_name + "章程",
            province,
            category,
            batch,
            sha_character * 64,
        ),
    )
    return university_id, revision_id


def create_rule_set_fixture(
    conn,
    *,
    university_id: int,
    source_revision_id: str,
    normalized_class_name: str,
    province: str,
    category: str = "物理类",
    batch: str = "本科批",
    normalized_class_names: list[str] | None = None,
) -> dict[str, str]:
    class_names = list(
        normalized_class_names or [normalized_class_name]
    )
    batch_id = str(uuid4())
    template_id = "rule_template_" + uuid4().hex[:24]
    candidate_id = str(uuid4())
    rule_set_id = str(uuid4())
    doc_id = f"charter:{source_revision_id}"
    conn.execute(
        """
        INSERT INTO rule_extraction_batch (
            batch_id, source_snapshot_sha256, status,
            prompt_template_key, prompt_template_version,
            response_schema_key, response_schema_version,
            model_id, created_by, extraction_contract_version
        ) VALUES (
            %s::uuid, %s, 'REVIEW_READY',
            'major-class-dependency-test', 'v1',
            'major-class-dependency-test', 'v1',
            'major-class-dependency-test', 'integration-test',
            'SOURCE_UNIT_COVERAGE_V1'
        )
        """,
        (batch_id, "a" * 64),
    )
    conn.execute(
        """
        INSERT INTO rule_template (
            template_id, university_id, application_year,
            source_revision_id, source_chunk_id, source_sha256,
            rule_key, rule_type, expression,
            required_profile_fields, reason_code,
            major_selectors, source_major_names, created_by
        ) VALUES (
            %s, %s, 2025, %s::uuid, 'chunk-1', %s,
            'dependency-test', 'OTHER_HARD', '{}'::jsonb,
            '[]'::jsonb, 'TEST',
            %s::text[], %s::text[], 'integration-test'
        )
        """,
        (
            template_id,
            int(university_id),
            source_revision_id,
            "b" * 64,
            class_names,
            class_names,
        ),
    )
    conn.execute(
        """
        INSERT INTO rule_extraction_candidate (
            candidate_id, batch_id, doc_id, chunk_id, source_text,
            source_sha256, clause_classification,
            compile_status, rule_template_id
        ) VALUES (
            %s::uuid, %s::uuid, %s, 'chunk-1', '限制专业类别',
            %s, 'HARD_REQUIREMENT', 'VALID', %s
        )
        """,
        (
            candidate_id,
            batch_id,
            doc_id,
            "c" * 64,
            template_id,
        ),
    )
    conn.execute(
        """
        INSERT INTO charter_rule_set (
            rule_set_id, batch_id, doc_id, revision, status,
            selected_provinces, rule_count, rules_sha256,
            source_snapshot_sha256, approved_by
        ) VALUES (
            %s::uuid, %s::uuid, %s, 1, 'REVIEW_READY',
            ARRAY[%s], %s, %s, %s, 'integration-test'
        )
        """,
        (
            rule_set_id,
            batch_id,
            doc_id,
            province,
            len(class_names),
            "d" * 64,
            "a" * 64,
        ),
    )
    conn.execute(
        """
        INSERT INTO charter_rule_set_candidate (
            rule_set_id, candidate_id
        ) VALUES (%s::uuid, %s::uuid)
        """,
        (rule_set_id, candidate_id),
    )
    return {
        "batch_id": batch_id,
        "template_id": template_id,
        "candidate_id": candidate_id,
        "rule_set_id": rule_set_id,
        "doc_id": doc_id,
    }


def create_admission_plan_fixture(
    conn,
    *,
    university_id: int,
    university_name: str,
    province: str,
    category: str = "物理类",
    batch: str = "本科批",
    major_name: str = "材料类",
    major_note: str = "",
    plan_count: int = 1,
) -> dict[str, str]:
    major_id = conn.execute(
        """
        INSERT INTO major (
            university_id, major_code, major_name,
            major_group, major_note, tuition
        ) VALUES (
            %s, '37', %s, '（105）', %s, 5000
        )
        RETURNING id
        """,
        (int(university_id), major_name, major_note),
    ).fetchone()["id"]
    university_code = "T" + uuid4().hex[:9].upper()
    conn.execute(
        """
        INSERT INTO enrollment_plan (
            university_id, major_id, province, year,
            category, batch, university_code, university_name,
            major_group, major_code, major_name, plan_count
        ) VALUES (
            %s, %s, %s, 2025, %s, %s, %s, %s,
            '（105）', '37', %s, %s
        )
        """,
        (
            int(university_id),
            major_id,
            province,
            category,
            batch,
            university_code,
            university_name,
            major_name,
            int(plan_count),
        ),
    )
    revision_id = conn.execute(
        """
        SELECT ensure_admission_data_revision(
            %s, 2025, %s, %s, 'major-class-dependency-test'
        ) AS revision_id
        """,
        (province, category, batch),
    ).fetchone()["revision_id"]
    return {
        "major_id": str(major_id),
        "university_code": university_code,
        "revision_id": str(revision_id),
        "plan_row": {
            "province": province,
            "year": 2025,
            "category": category,
            "batch": batch,
            "major_group": "（105）",
            "major_code": "37",
            "major_name": major_name,
            "major_note": major_note,
            "data_revision_id": str(revision_id),
        },
    }


def create_plan_binding_fixture(
    conn,
    *,
    rule_set_id: str,
    template_id: str,
    data_revision_id: str,
    province: str,
    category: str = "物理类",
    batch: str = "本科批",
) -> str:
    binding_id = str(uuid4())
    conn.execute(
        """
        INSERT INTO rule_template_plan_binding (
            binding_id, template_id, rule_set_id, data_revision_id,
            province, application_year, category, batch,
            status, matched_offers, quality_status, sample_status
        ) VALUES (
            %s::uuid, %s, %s::uuid, %s,
            %s, 2025, %s, %s,
            'COMPLETE', '[]'::jsonb, 'PENDING', 'NOT_REQUIRED'
        )
        """,
        (
            binding_id,
            template_id,
            rule_set_id,
            data_revision_id,
            province,
            category,
            batch,
        ),
    )
    return binding_id


def load_recompute_job(conn, university_id: int) -> dict:
    return conn.execute(
        """
        SELECT job_id::text, university_id, application_year,
               status, generation, affected_class_names
        FROM major_class_resolution_recompute_job
        WHERE university_id = %s
          AND application_year = 2025
        """,
        (int(university_id),),
    ).fetchone()


def create_plan_rows_fixture(
    conn,
    *,
    university_id: int,
    university_name: str,
    province: str,
    rows: list[dict[str, str]],
    category: str = "物理类",
    batch: str = "本科批",
) -> tuple[str, list[dict[str, str]]]:
    university_code = "T" + uuid4().hex[:9].upper()
    inserted: list[dict[str, str]] = []
    for row in rows:
        major_id = conn.execute(
            """
            INSERT INTO major (
                university_id, major_code, major_name,
                major_group, major_note, tuition
            ) VALUES (
                %s, %s, %s, %s, %s, 5000
            )
            RETURNING id
            """,
            (
                int(university_id),
                row["major_code"],
                row["major_name"],
                row["major_group"],
                row.get("major_note", ""),
            ),
        ).fetchone()["id"]
        conn.execute(
            """
            INSERT INTO enrollment_plan (
                university_id, major_id, province, year,
                category, batch, university_code, university_name,
                major_group, major_code, major_name,
                plan_program_type, plan_count
            ) VALUES (
                %s, %s, %s, 2025, %s, %s, %s, %s,
                %s, %s, %s, 'NORMAL', 1
            )
            """,
            (
                int(university_id),
                major_id,
                province,
                category,
                batch,
                university_code,
                university_name,
                row["major_group"],
                row["major_code"],
                row["major_name"],
            ),
        )
        inserted.append(
            {
                **row,
                "province": province,
                "year": 2025,
                "category": category,
                "batch": batch,
                "plan_program_type": "NORMAL",
                "tuition": 5000,
            }
        )
    revision_id = str(
        conn.execute(
            """
            SELECT ensure_admission_data_revision(
                %s, 2025, %s, %s, 'major-category-acceptance-test'
            ) AS revision_id
            """,
            (province, category, batch),
        ).fetchone()["revision_id"]
    )
    for row in inserted:
        row["data_revision_id"] = revision_id
    return revision_id, inserted


def insert_legacy_major_class_resolution(
    conn,
    *,
    university_id: int,
    source_revision_id: str,
    class_name: str,
    status: str,
    catalog_version: str | None = None,
    standard_class_code: str | None = None,
    standard_class_name: str = "",
    evidence_summary: str = "",
    confirmed_by: str = "",
) -> str:
    resolution_id = str(uuid4())
    evidence_sha256 = "1" * 64
    definition_key = major_class_resolution.school_definition_key(
        university_id=university_id,
        application_year=2025,
        normalized_class_name=class_name,
        definition_scope={},
    )
    conn.execute(
        """
        INSERT INTO major_class_resolution (
            resolution_id, university_id, application_year,
            source_revision_id, source_class_name,
            normalized_class_name, status,
            catalog_version, standard_class_code,
            standard_class_name, member_major_names,
            evidence, evidence_summary, evidence_sha256,
            resolution_scope_key, version, created_by,
            confirmed_by, confirmed_at, decision_note,
            definition_key, definition_scope, member_majors,
            source_type, source_version, input_sha256
        ) VALUES (
            %s::uuid, %s, 2025, %s::uuid, %s,
            %s, %s, %s, %s, %s, ARRAY[]::text[],
            '[]'::jsonb, %s, %s, '', 1, 'legacy-worker',
            %s,
            CASE WHEN %s = '' THEN NULL
                 ELSE clock_timestamp() END,
            '', %s, '{}'::jsonb, '[]'::jsonb,
            'LEGACY', %s, %s
        )
        """,
        (
            resolution_id,
            int(university_id),
            source_revision_id,
            class_name,
            class_name,
            status,
            catalog_version,
            standard_class_code,
            standard_class_name,
            evidence_summary,
            evidence_sha256,
            confirmed_by,
            confirmed_by,
            definition_key,
            "legacy:" + evidence_sha256,
            evidence_sha256,
        ),
    )
    scope_sha256 = hashlib.sha256(b"{}").hexdigest()
    member_set_sha256 = hashlib.sha256(b"[]").hexdigest()
    dependency_payload = {
        "version": "major-class-definition-dependency-v1",
        "legacy_backfill": True,
        "upstream": {
            "version": "major-class-definition-upstream-v1",
            "university_id": int(university_id),
            "definition_key": definition_key,
            "normalized_class_name": class_name,
            "status": status,
            "source_type": "LEGACY",
            "source_version": "legacy:" + evidence_sha256,
            "catalog_version": catalog_version or "",
            "catalog_content_sha256": "",
            "official_snapshot_ids": [],
            "official_snapshot_sha256s": [],
            "official_extraction_run_ids": [],
            "plan_revision_ids": [],
            "plan_snapshot_sha256": evidence_sha256,
            "definition_scope": {},
            "definition_scope_sha256": scope_sha256,
            "member_major_names": [],
            "member_set_sha256": member_set_sha256,
            "evidence_sha256": evidence_sha256,
        },
    }
    conn.execute(
        """
        INSERT INTO major_class_definition_dependency (
            resolution_id, university_id, application_year,
            definition_key, normalized_class_name,
            definition_scope, definition_scope_sha256,
            catalog_version, catalog_content_sha256,
            official_snapshot_ids, official_snapshot_sha256s,
            official_extraction_run_ids,
            plan_revision_ids, plan_snapshot_sha256,
            member_major_names, member_set_sha256,
            evidence_sha256, upstream_dependency_sha256,
            decision_sha256, dependency_sha256,
            dependency_payload
        ) VALUES (
            %s::uuid, %s, 2025, %s, %s,
            '{}'::jsonb, %s, %s, '',
            ARRAY[]::text[], ARRAY[]::text[],
            ARRAY[]::text[], ARRAY[]::text[], %s,
            ARRAY[]::text[], %s, %s, %s,
            %s, %s, %s::jsonb
        )
        """,
        (
            resolution_id,
            int(university_id),
            definition_key,
            class_name,
            scope_sha256,
            catalog_version or "",
            evidence_sha256,
            member_set_sha256,
            evidence_sha256,
            evidence_sha256,
            (
                hashlib.sha256(
                    json.dumps(
                        {
                            "decision_note": "",
                            "status": status,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()
                if confirmed_by
                else ""
            ),
            evidence_sha256,
            json.dumps(dependency_payload, ensure_ascii=False),
        ),
    )
    return resolution_id


def create_official_snapshot_fixture(
    conn,
    *,
    university_id: int,
    source_url: str,
    source_version: str,
    fetched_at: str,
    class_name: str,
    members: list[str],
    sha_character: str,
) -> tuple[str, str]:
    snapshot_id = str(uuid4())
    run_id = str(uuid4())
    parsed_text = (
        f"{class_name}：包含专业：" + "、".join(members)
    )
    raw_content = parsed_text.encode("utf-8")
    conn.execute(
        """
        INSERT INTO school_major_directory_snapshot (
            snapshot_id, university_id, application_year,
            source_url, source_version, fetched_at,
            media_type, file_name, content_sha256,
            content_size, parser_version, parsed_text,
            raw_content, created_by
        ) VALUES (
            %s::uuid, %s, 2025, %s, %s, %s,
            'text/plain', 'directory.txt', %s,
            %s, 'school-major-directory-v1', %s,
            %s, 'integration-test'
        )
        """,
        (
            snapshot_id,
            int(university_id),
            source_url,
            source_version,
            fetched_at,
            sha_character * 64,
            len(raw_content),
            parsed_text,
            raw_content,
        ),
    )
    candidates = [
        {
            "class_name": class_name,
            "normalized_class_name": class_name,
            "complete": True,
            "members": [
                {
                    "national_major_code": "",
                    "school_major_name": member,
                    "base_major_name": member,
                }
                for member in members
            ],
            "evidence": [],
            "extraction_method": "DETERMINISTIC_TABLE",
        }
    ]
    conn.execute(
        """
        INSERT INTO school_major_directory_extraction_run (
            run_id, snapshot_id, extraction_method,
            parser_version, status, candidates, issues,
            output_sha256, created_by
        ) VALUES (
            %s::uuid, %s::uuid, 'DETERMINISTIC_TABLE',
            'school-major-directory-v1', 'PARSED',
            %s::jsonb, '[]'::jsonb, %s, 'integration-test'
        )
        """,
        (
            run_id,
            snapshot_id,
            json.dumps(candidates, ensure_ascii=False),
            "e" * 64,
        ),
    )
    return snapshot_id, run_id


class MajorClassResolutionIntegrationTests(unittest.TestCase):
    def test_only_unresolved_classes_enqueue_one_reusable_discovery_job(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=(
                        "按需发现任务测试大学"
                        + uuid4().hex[:6]
                    ),
                    sha_character="1",
                )
                conn.execute(
                    """
                    UPDATE university
                    SET website = 'https://www.discovery-job.edu.cn/'
                    WHERE id = %s
                    """,
                    (university_id,),
                )
                charter_text = (
                    "招生专业目录："
                    "https://admissions.discovery-job.edu.cn/"
                    "2025/major-directory.html"
                )
                unresolved = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text=charter_text,
                    class_names=["未知类"],
                    created_by="worker-1",
                )
                self.assertEqual(
                    unresolved["未知类"][0].status,
                    "UNRESOLVED",
                )
                rows = conn.execute(
                    """
                    SELECT job_id::text, status, trigger_class_names,
                           source_candidates
                    FROM major_category_discovery_job
                    WHERE university_id = %s
                      AND application_year = 2025
                    """,
                    (university_id,),
                ).fetchall()
                self.assertEqual(len(rows), 1)
                job = rows[0]
                self.assertEqual(job["status"], "QUEUED")
                self.assertEqual(job["trigger_class_names"], ["未知类"])
                candidates = job["source_candidates"]
                self.assertTrue(
                    any(
                        item["url"].endswith(
                            "/2025/major-directory.html"
                        )
                        and item["origin"] == "CHARTER_LINK"
                        and item["explicit"]
                        for item in candidates
                    )
                )
                self.assertTrue(
                    any(
                        item["origin"] == "SCHOOL_WEBSITE"
                        for item in candidates
                    )
                )

                ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text=charter_text,
                    class_names=["未知类", "另一未知类"],
                    created_by="worker-2",
                )
                repeated = conn.execute(
                    """
                    SELECT job_id::text, trigger_class_names,
                           attempt_count
                    FROM major_category_discovery_job
                    WHERE university_id = %s
                      AND application_year = 2025
                    """,
                    (university_id,),
                ).fetchall()
                self.assertEqual(len(repeated), 1)
                self.assertEqual(
                    repeated[0]["job_id"],
                    job["job_id"],
                )
                self.assertEqual(
                    repeated[0]["trigger_class_names"],
                    ["未知类", "另一未知类"],
                )
                self.assertEqual(repeated[0]["attempt_count"], 0)

                proposed_university, proposed_revision = (
                    create_charter_revision(
                        conn,
                        university_name=(
                            "PROPOSED 不触发发现"
                            + uuid4().hex[:6]
                        ),
                        sha_character="2",
                    )
                )
                proposed = ensure_major_class_resolutions(
                    conn,
                    university_id=proposed_university,
                    application_year=2025,
                    source_revision_id=proposed_revision,
                    charter_text="",
                    class_names=["材料类"],
                    plan_rows=[
                        {
                            "province": "湖南",
                            "year": 2025,
                            "category": "物理类",
                            "batch": "本科批",
                            "major_group": "（105）",
                            "major_code": "37",
                            "major_name": "材料类",
                            "major_note": (
                                "包含专业：材料科学与工程等"
                            ),
                        }
                    ],
                    created_by="worker",
                )
                self.assertEqual(
                    proposed["材料类"][0].status,
                    "PROPOSED",
                )
                self.assertIsNone(
                    conn.execute(
                        """
                        SELECT job_id
                        FROM major_category_discovery_job
                        WHERE university_id = %s
                          AND application_year = 2025
                        """,
                        (proposed_university,),
                    ).fetchone()
                )

                reuse_university, reuse_revision = (
                    create_charter_revision(
                        conn,
                        university_name=(
                            "成功快照复用大学"
                            + uuid4().hex[:6]
                        ),
                        sha_character="3",
                    )
                )
                snapshot_id = str(uuid4())
                run_id = str(uuid4())
                raw_content = b"other"
                candidates = [
                    {
                        "class_name": "其他类",
                        "normalized_class_name": "其他类",
                        "complete": True,
                        "members": [
                            {
                                "national_major_code": "",
                                "school_major_name": "其他专业",
                                "base_major_name": "其他专业",
                            }
                        ],
                        "evidence": [],
                        "extraction_method": "DETERMINISTIC_TABLE",
                    }
                ]
                conn.execute(
                    """
                    INSERT INTO school_major_directory_snapshot (
                        snapshot_id, university_id, application_year,
                        source_url, source_version, fetched_at,
                        media_type, file_name, source_kind,
                        content_sha256, content_size, parser_version,
                        parsed_text, raw_content, created_by
                    ) VALUES (
                        %s::uuid, %s, 2025,
                        'https://admissions.reuse.example.edu.cn/',
                        'auto-v1', clock_timestamp(),
                        'text/html', 'directory.html', 'AUTO_DISCOVERY',
                        %s, %s, 'school-major-directory-v1',
                        'other', %s, 'worker'
                    )
                    """,
                    (
                        snapshot_id,
                        reuse_university,
                        "4" * 64,
                        len(raw_content),
                        raw_content,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO school_major_directory_extraction_run (
                        run_id, snapshot_id, extraction_method,
                        parser_version, status, candidates, issues,
                        output_sha256, created_by
                    ) VALUES (
                        %s::uuid, %s::uuid, 'DETERMINISTIC_TABLE',
                        'school-major-directory-v1', 'PARSED',
                        %s::jsonb, '[]'::jsonb, %s, 'worker'
                    )
                    """,
                    (
                        run_id,
                        snapshot_id,
                        json.dumps(candidates, ensure_ascii=False),
                        "5" * 64,
                    ),
                )
                ensure_major_class_resolutions(
                    conn,
                    university_id=reuse_university,
                    application_year=2025,
                    source_revision_id=reuse_revision,
                    charter_text="",
                    class_names=["仍未解析类"],
                    created_by="worker",
                )
                reuse_job = conn.execute(
                    """
                    SELECT status, snapshot_id::text,
                           extraction_run_id::text,
                           last_error_code, force_refresh
                    FROM major_category_discovery_job
                    WHERE university_id = %s
                      AND application_year = 2025
                    """,
                    (reuse_university,),
                ).fetchone()
                self.assertEqual(reuse_job["status"], "NEEDS_MATERIAL")
                self.assertEqual(
                    reuse_job["snapshot_id"],
                    snapshot_id,
                )
                self.assertEqual(
                    reuse_job["extraction_run_id"],
                    run_id,
                )
                self.assertEqual(
                    reuse_job["last_error_code"],
                    "EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES",
                )
                self.assertTrue(reuse_job["force_refresh"])
                ensure_major_class_resolutions(
                    conn,
                    university_id=reuse_university,
                    application_year=2025,
                    source_revision_id=reuse_revision,
                    charter_text="",
                    class_names=["仍未解析类"],
                    created_by="worker",
                )
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT COUNT(*)::int AS count
                        FROM major_category_discovery_job
                        WHERE university_id = %s
                          AND application_year = 2025
                        """,
                        (reuse_university,),
                    ).fetchone()["count"],
                    1,
                )
            finally:
                conn.rollback()

    def test_official_directory_becomes_highest_priority_and_is_reused(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=(
                        "官方目录集成测试大学"
                        + uuid4().hex[:6]
                    ),
                    sha_character="e",
                )
                catalog_version = (
                    "cn-undergraduate-2025-directory-"
                    + uuid4().hex[:8]
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/test-directory",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )
                lower_priority = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="test",
                )["材料类"][0]
                self.assertEqual(
                    lower_priority.source_type,
                    "NATIONAL_CATALOG",
                )

                snapshot_id = str(uuid4())
                run_id = str(uuid4())
                raw_content = (
                    "材料类：包含专业：材料科学与工程、材料物理\n"
                    "交通运输类：包含专业：交通运输、交通工程"
                ).encode("utf-8")
                parsed_text = raw_content.decode("utf-8")
                candidates = [
                    {
                        "class_name": "材料类",
                        "normalized_class_name": "材料类",
                        "complete": True,
                        "members": [
                            {
                                "national_major_code": "080401",
                                "school_major_name": "材料科学与工程",
                                "base_major_name": "材料科学与工程",
                            },
                            {
                                "national_major_code": "080402T",
                                "school_major_name": "材料物理",
                                "base_major_name": "材料物理",
                            },
                        ],
                        "evidence": [
                            {
                                "quote": (
                                    "材料类：包含专业："
                                    "材料科学与工程、材料物理"
                                ),
                                "start_offset": 0,
                                "end_offset": len(
                                    "材料类：包含专业："
                                    "材料科学与工程、材料物理".encode(
                                        "utf-8"
                                    )
                                ),
                                "quote_sha256": "a" * 64,
                            }
                        ],
                        "extraction_method": "DETERMINISTIC_TABLE",
                    },
                    {
                        "class_name": "交通运输类",
                        "normalized_class_name": "交通运输类",
                        "complete": True,
                        "members": [
                            {
                                "national_major_code": "081801",
                                "school_major_name": "交通运输",
                                "base_major_name": "交通运输",
                            },
                            {
                                "national_major_code": "081802",
                                "school_major_name": "交通工程",
                                "base_major_name": "交通工程",
                            },
                        ],
                        "evidence": [
                            {
                                "quote": "交通运输类：包含专业：交通运输、交通工程",
                                "start_offset": 0,
                                "end_offset": 0,
                                "quote_sha256": "b" * 64,
                            }
                        ],
                        "extraction_method": "DETERMINISTIC_TABLE",
                    },
                ]
                conn.execute(
                    """
                    INSERT INTO school_major_directory_snapshot (
                        snapshot_id, university_id, application_year,
                        source_url, source_version, fetched_at,
                        media_type, file_name, content_sha256,
                        content_size, parser_version, parsed_text,
                        raw_content, created_by
                    ) VALUES (
                        %s::uuid, %s, 2025,
                        'https://admissions.example.edu.cn/directory',
                        '2025-v1', clock_timestamp(),
                        'text/plain', 'directory.txt', %s,
                        %s, 'school-major-directory-v1', %s,
                        %s, 'test'
                    )
                    """,
                    (
                        snapshot_id,
                        university_id,
                        "c" * 64,
                        len(raw_content),
                        parsed_text,
                        raw_content,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO school_major_directory_extraction_run (
                        run_id, snapshot_id, extraction_method,
                        parser_version, status, candidates, issues,
                        output_sha256, created_by
                    ) VALUES (
                        %s::uuid, %s::uuid, 'DETERMINISTIC_TABLE',
                        'school-major-directory-v1', 'PARSED',
                        %s::jsonb, '[]'::jsonb, %s, 'test'
                    )
                    """,
                    (
                        run_id,
                        snapshot_id,
                        json.dumps(candidates, ensure_ascii=False),
                        "d" * 64,
                    ),
                )

                loaded = load_school_major_directory_candidates(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )
                self.assertEqual(len(loaded), 2)
                self.assertEqual(
                    {candidate.snapshot_id for candidate in loaded},
                    {snapshot_id},
                )
                self.assertEqual(
                    {candidate.run_id for candidate in loaded},
                    {run_id},
                )

                resolved = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类", "交通运输类"],
                    created_by="test",
                )
                rows = conn.execute(
                    """
                    SELECT resolution_id::text,
                           normalized_class_name,
                           version,
                           status,
                           source_type,
                           source_snapshot_id::text,
                           source_extraction_run_id::text,
                           member_major_names
                    FROM major_class_resolution
                    WHERE university_id = %s
                      AND application_year = 2025
                      AND normalized_class_name IN (
                          '材料类', '交通运输类'
                      )
                    ORDER BY normalized_class_name, version
                    """,
                    (university_id,),
                ).fetchall()
                latest = {
                    row["normalized_class_name"]: row
                    for row in rows
                }
                self.assertEqual(len(rows), 3)
                for class_name, expected_members in {
                    "材料类": [
                        "材料科学与工程",
                        "材料物理",
                    ],
                    "交通运输类": ["交通运输", "交通工程"],
                }.items():
                    row = latest[class_name]
                    self.assertEqual(row["status"], "AUTO_VERIFIED")
                    self.assertEqual(
                        row["source_type"],
                        "SCHOOL_DIRECTORY",
                    )
                    self.assertEqual(
                        row["source_snapshot_id"],
                        snapshot_id,
                    )
                    self.assertEqual(
                        row["source_extraction_run_id"],
                        run_id,
                    )
                    self.assertEqual(
                        row["member_major_names"],
                        expected_members,
                    )
                self.assertEqual(latest["材料类"]["version"], 2)
                self.assertEqual(
                    resolved["材料类"][0].source_snapshot_id,
                    snapshot_id,
                )
                self.assertEqual(
                    resolved["交通运输类"][0].source_snapshot_id,
                    snapshot_id,
                )
                decided_id = decide_major_class_resolution(
                    conn,
                    resolution_id=latest["材料类"][
                        "resolution_id"
                    ],
                    action="CONFIRM",
                    member_major_names=[],
                    note="按学校官方目录确认",
                    scope_key="",
                    actor_id="test",
                    idempotency_key="official-directory-confirm-test",
                )
                decided = conn.execute(
                    """
                    SELECT version,
                           source_snapshot_id::text,
                           source_extraction_run_id::text
                    FROM major_class_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (decided_id,),
                ).fetchone()
                self.assertEqual(decided["version"], 3)
                self.assertEqual(
                    decided["source_snapshot_id"],
                    snapshot_id,
                )
                self.assertEqual(
                    decided["source_extraction_run_id"],
                    run_id,
                )

                refreshed_snapshot_id = str(uuid4())
                refreshed_run_id = str(uuid4())
                refreshed_candidates = json.loads(
                    json.dumps(candidates, ensure_ascii=False)
                )
                refreshed_candidates[0]["members"][1] = {
                    "national_major_code": "080403K",
                    "school_major_name": "材料化学",
                    "base_major_name": "材料化学",
                }
                conn.execute(
                    """
                    INSERT INTO school_major_directory_snapshot (
                        snapshot_id, university_id, application_year,
                        source_url, source_version, fetched_at,
                        media_type, file_name, content_sha256,
                        content_size, parser_version, parsed_text,
                        raw_content, created_by
                    ) VALUES (
                        %s::uuid, %s, 2025,
                        'https://admissions.example.edu.cn/directory',
                        '2025-v2',
                        clock_timestamp() + interval '1 minute',
                        'text/plain', 'directory-v2.txt', %s,
                        %s, 'school-major-directory-v1', %s,
                        %s, 'test'
                    )
                    """,
                    (
                        refreshed_snapshot_id,
                        university_id,
                        "f" * 64,
                        len(raw_content),
                        parsed_text,
                        raw_content,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO school_major_directory_extraction_run (
                        run_id, snapshot_id, extraction_method,
                        parser_version, status, candidates, issues,
                        output_sha256, created_by
                    ) VALUES (
                        %s::uuid, %s::uuid, 'DETERMINISTIC_TABLE',
                        'school-major-directory-v1', 'PARSED',
                        %s::jsonb, '[]'::jsonb, %s, 'test'
                    )
                    """,
                    (
                        refreshed_run_id,
                        refreshed_snapshot_id,
                        json.dumps(
                            refreshed_candidates,
                            ensure_ascii=False,
                        ),
                        "9" * 64,
                    ),
                )
                active_candidates = (
                    load_school_major_directory_candidates(
                        conn,
                        university_id=university_id,
                        application_year=2025,
                    )
                )
                self.assertEqual(
                    {
                        candidate.snapshot_id
                        for candidate in active_candidates
                    },
                    {refreshed_snapshot_id},
                )
                refreshed = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="test",
                )["材料类"][0]
                self.assertEqual(refreshed.status, "AUTO_VERIFIED")
                self.assertEqual(
                    refreshed.source_snapshot_id,
                    refreshed_snapshot_id,
                )
                self.assertEqual(
                    refreshed.member_major_names,
                    ["材料科学与工程", "材料化学"],
                )
            finally:
                conn.rollback()

    def test_complete_catalog_import_is_versioned_and_immutable(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        catalog_version = (
            "cn-undergraduate-2025-integration-"
            + uuid4().hex[:8]
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                imported = import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/test-catalog",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0809",
                            "class_name": "计算机类",
                            "members": [
                                {
                                    "major_code": "080901",
                                    "major_name": "计算机科学与技术",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080910T",
                                    "major_name": "数据科学与大数据技术",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080904K",
                                    "major_name": "信息安全",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )

                self.assertEqual(imported.catalog_version, catalog_version)
                self.assertEqual(imported.coverage_status, "COMPLETE")
                self.assertEqual(len(imported.content_sha256), 64)
                self.assertEqual(
                    load_national_catalog(conn, 2025).catalog_version,
                    catalog_version,
                )
                before_effective_year = load_national_catalog(conn, 2024)
                if before_effective_year is not None:
                    self.assertNotEqual(
                        before_effective_year.catalog_version,
                        catalog_version,
                    )
                version_row = conn.execute(
                    """
                    SELECT effective_year, source_uri, coverage_status,
                           is_sealed
                    FROM major_catalog_version
                    WHERE catalog_version = %s
                    """,
                    (catalog_version,),
                ).fetchone()
                self.assertEqual(
                    version_row,
                    {
                        "effective_year": 2025,
                        "source_uri": "https://www.moe.gov.cn/test-catalog",
                        "coverage_status": "COMPLETE",
                        "is_sealed": True,
                    },
                )
                members = conn.execute(
                    """
                    SELECT major_code, class_code, major_name,
                           major_type, member_order
                    FROM major_catalog_major
                    WHERE catalog_version = %s
                    ORDER BY member_order
                    """,
                    (catalog_version,),
                ).fetchall()
                self.assertEqual(
                    members,
                    [
                        {
                            "major_code": "080901",
                            "class_code": "0809",
                            "major_name": "计算机科学与技术",
                            "major_type": "BASIC",
                            "member_order": 1,
                        },
                        {
                            "major_code": "080910T",
                            "class_code": "0809",
                            "major_name": "数据科学与大数据技术",
                            "major_type": "SPECIAL",
                            "member_order": 2,
                        },
                        {
                            "major_code": "080904K",
                            "class_code": "0809",
                            "major_name": "信息安全",
                            "major_type": "STATE_CONTROLLED",
                            "member_order": 3,
                        },
                    ],
                )

                with self.assertRaisesRegex(
                    ValueError,
                    "MAJOR_CATALOG_VERSION_EXISTS",
                ):
                    import_major_catalog_version(
                        conn,
                        catalog_version=catalog_version,
                        effective_year=2025,
                        source_uri="https://www.moe.gov.cn/test-catalog",
                        coverage_status="COMPLETE",
                        classes=[
                            {
                                "class_code": "0809",
                                "class_name": "计算机类",
                                "members": [
                                    {
                                        "major_code": "080901",
                                        "major_name": "计算机科学与技术",
                                        "major_type": "BASIC",
                                    },
                                    {
                                        "major_code": "080910T",
                                        "major_name": "数据科学与大数据技术",
                                        "major_type": "SPECIAL",
                                    },
                                    {
                                        "major_code": "080904K",
                                        "major_name": "信息安全",
                                        "major_type": "STATE_CONTROLLED",
                                    },
                                ],
                            },
                        ],
                    )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            UPDATE major_catalog_major
                            SET major_name = '被篡改专业'
                            WHERE catalog_version = %s
                              AND major_code = '080901'
                            """,
                            (catalog_version,),
                        )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            UPDATE major_catalog_version
                            SET source_uri = 'https://example.invalid'
                            WHERE catalog_version = %s
                            """,
                            (catalog_version,),
                        )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            DELETE FROM major_catalog_major
                            WHERE catalog_version = %s
                              AND major_code = '080901'
                            """,
                            (catalog_version,),
                        )
            finally:
                conn.rollback()

    def test_complete_catalog_persists_auto_verified_definition(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        catalog_version = (
            "cn-undergraduate-2025-resolution-"
            + uuid4().hex[:8]
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '标准类别自动解析测试大学', '湖南')
                    """,
                    (university_id, f"mcr-{uuid4().hex[:12]}"),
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
                revision_id = str(uuid4())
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
                        '标准类别自动解析测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://major-class-resolution', %s, 1,
                        'text/plain', 'SOURCE_DECLARED',
                        'REVIEW_READY', 'test'
                    )
                    """,
                    (
                        revision_id,
                        charter_id,
                        university_id,
                        f"mcr-auto-{uuid4().hex[:8]}",
                        "b" * 64,
                    ),
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/test-catalog",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0809",
                            "class_name": "计算机类",
                            "members": [
                                {
                                    "major_code": "080901",
                                    "major_name": "计算机科学与技术",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080910T",
                                    "major_name": "数据科学与大数据技术",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080904K",
                                    "major_name": "信息安全",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )

                resolved = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["计算机类"],
                    plan_rows=[
                        {
                            "province": "湖南",
                            "year": 2025,
                            "category": "物理类",
                            "batch": "本科批",
                            "major_group": "105",
                            "major_code": "46",
                            "major_name": "计算机科学与技术",
                            "major_note": "",
                        }
                    ],
                    created_by="test",
                )["计算机类"][0]

                row = conn.execute(
                    """
                    SELECT status, catalog_version, standard_class_code,
                           member_major_names, member_majors,
                           definition_key, definition_scope, source_type,
                           source_version, input_sha256, evidence
                    FROM major_class_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (resolved.resolution_id,),
                ).fetchone()

                self.assertEqual(row["status"], "AUTO_VERIFIED")
                self.assertEqual(row["catalog_version"], catalog_version)
                self.assertEqual(row["standard_class_code"], "0809")
                self.assertEqual(
                    row["member_major_names"],
                    [
                        "计算机科学与技术",
                        "数据科学与大数据技术",
                        "信息安全",
                    ],
                )
                self.assertEqual(
                    row["member_majors"],
                    [
                        {
                            "national_major_code": "080901",
                            "national_major_name": "计算机科学与技术",
                            "school_major_name": "计算机科学与技术",
                            "base_major_name": "计算机科学与技术",
                        },
                        {
                            "national_major_code": "080910T",
                            "national_major_name": "数据科学与大数据技术",
                            "school_major_name": "数据科学与大数据技术",
                            "base_major_name": "数据科学与大数据技术",
                        },
                        {
                            "national_major_code": "080904K",
                            "national_major_name": "信息安全",
                            "school_major_name": "信息安全",
                            "base_major_name": "信息安全",
                        },
                    ],
                )
                self.assertEqual(
                    row["definition_key"],
                    f"school:{university_id}:2025:计算机类",
                )
                self.assertEqual(row["definition_scope"], {})
                self.assertEqual(row["source_type"], "NATIONAL_CATALOG")
                self.assertEqual(row["source_version"], catalog_version)
                self.assertEqual(len(row["input_sha256"]), 64)
                self.assertEqual(
                    row["evidence"][0]["catalog_version"],
                    catalog_version,
                )

                adjusted_id = decide_major_class_resolution(
                    conn,
                    resolution_id=resolved.resolution_id,
                    action="ADJUST",
                    member_major_names=[
                        "计算机科学与技术",
                        "信息安全",
                    ],
                    note="学校官方目录确认仅投放两个成员专业",
                    scope_key="",
                    actor_id="governor-1",
                    idempotency_key="major-class-adjust-1",
                )
                adjusted = conn.execute(
                    """
                    SELECT status, version, definition_key,
                           member_major_names, member_majors,
                           source_type, input_sha256
                    FROM major_class_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (adjusted_id,),
                ).fetchone()
                self.assertEqual(adjusted["status"], "AUTO_VERIFIED")
                self.assertEqual(adjusted["version"], 2)
                self.assertEqual(
                    adjusted["definition_key"],
                    row["definition_key"],
                )
                self.assertEqual(
                    adjusted["member_major_names"],
                    ["计算机科学与技术", "信息安全"],
                )
                self.assertEqual(
                    [
                        member["national_major_code"]
                        for member in adjusted["member_majors"]
                    ],
                    ["080901", "080904K"],
                )
                self.assertEqual(
                    adjusted["source_type"],
                    "MANUAL_CONFIRMATION",
                )
                self.assertNotEqual(
                    adjusted["input_sha256"],
                    row["input_sha256"],
                )
            finally:
                conn.rollback()

    def test_multiple_scoped_definitions_persist_without_overwrite(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name="多作用域类别测试大学",
                    sha_character="9",
                )
                plan_rows = [
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（105）",
                        "major_code": "37",
                        "major_name": "工科试验班",
                        "major_note": "（包含专业：计算机科学与技术）",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（106）",
                        "major_code": "38",
                        "major_name": "工科试验班",
                        "major_note": "（包含专业：软件工程）",
                    },
                ]

                current = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["工科试验班"],
                    plan_rows=plan_rows,
                    created_by="test",
                )

                definitions = current["工科试验班"]
                self.assertEqual(len(definitions), 2)
                by_group = {
                    item.definition_scope["major_group"]: item
                    for item in definitions
                }
                self.assertEqual(set(by_group), {"（105）", "（106）"})
                self.assertEqual(
                    by_group["（105）"].member_major_names,
                    ["计算机科学与技术"],
                )
                self.assertEqual(
                    by_group["（106）"].member_major_names,
                    ["软件工程"],
                )
                self.assertNotEqual(
                    by_group["（105）"].definition_key,
                    by_group["（106）"].definition_key,
                )
                self.assertEqual(
                    by_group["（105）"].definition_scope[
                        "province"
                    ],
                    "湖南",
                )
                self.assertEqual(
                    len(
                        by_group["（105）"].definition_scope[
                            "member_note_sha256"
                        ]
                    ),
                    64,
                )

                repeated = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["工科试验班"],
                    plan_rows=plan_rows,
                    created_by="test",
                )
                self.assertEqual(len(repeated["工科试验班"]), 2)
                stored_count = conn.execute(
                    """
                    SELECT count(*)::int
                    FROM major_class_resolution
                    WHERE university_id = %s
                      AND application_year = 2025
                      AND normalized_class_name = '工科试验班'
                    """,
                    (university_id,),
                ).fetchone()["count"]
                self.assertEqual(stored_count, 2)

                reloaded = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )
                self.assertEqual(
                    {
                        item.definition_key
                        for item in reloaded["工科试验班"]
                    },
                    {
                        by_group["（105）"].definition_key,
                        by_group["（106）"].definition_key,
                    },
                )

                projection_rows = [
                    *plan_rows,
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（105）",
                        "major_code": "39",
                        "major_name": "计算机科学与技术",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（106）",
                        "major_code": "40",
                        "major_name": "软件工程",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（106）",
                        "major_code": "41",
                        "major_name": "计算机科学与技术",
                        "major_note": "",
                    },
                ]
                projection = rule_projection.project_rule_template(
                    {
                        "template_id": "major-class-scope-test",
                        "condition": "subject_physics",
                        "university_id": university_id,
                        "application_year": 2025,
                        "source_revision_id": revision_id,
                        "source_chunk_id": "chunk-1",
                        "source_sha256": "a" * 64,
                        "rule_key": "major-class-scope-test",
                        "rule_type": "PHYSICAL_RESTRICTION",
                        "expression": {
                            "op": "EQ",
                            "field": "physical_exam.color_vision",
                            "value": "COLOR_WEAK",
                        },
                        "required_profile_fields": [
                            "physical_exam.color_vision"
                        ],
                        "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
                        "major_names": ["工科试验班"],
                        "academic_unit_names": [],
                        "special_plan_names": [],
                        "source_scope_basis": "NAMED_MAJORS",
                        "applicability_mode": (
                            rule_projection.APPLICABILITY_ALL
                        ),
                        "applicable_provinces": [],
                        "excluded_provinces": [],
                    },
                    rule_set_id="rule-set-1",
                    data_revision_id="revision-1",
                    plan_rows=projection_rows,
                    major_class_resolutions=reloaded,
                )
                binding = projection["bindings"][0]
                self.assertEqual(
                    {
                        (
                            offer["major_group"],
                            offer["major_code"],
                            offer["major_name"],
                        )
                        for offer in binding["matched_offers"]
                    },
                    {
                        ("（105）", "37", "工科试验班"),
                        ("（105）", "39", "计算机科学与技术"),
                        ("（106）", "38", "工科试验班"),
                        ("（106）", "40", "软件工程"),
                    },
                )
                self.assertEqual(
                    binding["unresolved_major_class_names"],
                    [],
                )

                adjusted_id = decide_major_class_resolution(
                    conn,
                    resolution_id=by_group["（105）"].resolution_id,
                    action="ADJUST",
                    member_major_names=[
                        "计算机科学与技术",
                        "人工智能",
                    ],
                    note="仅调整105组定义",
                    scope_key="",
                    actor_id="governor-1",
                    idempotency_key="scoped-adjust-105",
                )
                after_adjust = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )["工科试验班"]
                self.assertEqual(len(after_adjust), 2)
                adjusted_by_group = {
                    item.definition_scope["major_group"]: item
                    for item in after_adjust
                }
                self.assertEqual(
                    adjusted_by_group["（105）"].resolution_id,
                    adjusted_id,
                )
                self.assertEqual(
                    adjusted_by_group["（105）"].member_major_names,
                    ["计算机科学与技术", "人工智能"],
                )
                self.assertEqual(
                    adjusted_by_group["（106）"].resolution_id,
                    by_group["（106）"].resolution_id,
                )
                self.assertEqual(
                    adjusted_by_group["（106）"].member_major_names,
                    ["软件工程"],
                )
            finally:
                conn.rollback()

    def test_unresolved_class_does_not_bind_catalog_version(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '专业类别解析测试大学', '湖南')
                    """,
                    (university_id, f"mcr-{uuid4().hex[:12]}"),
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
                revision_id = str(uuid4())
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
                        '专业类别解析测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://major-class-resolution', %s, 1,
                        'text/plain', 'SOURCE_DECLARED',
                        'REVIEW_READY', 'test'
                    )
                    """,
                    (
                        revision_id,
                        charter_id,
                        university_id,
                        f"mcr-school-{uuid4().hex[:8]}",
                        "a" * 64,
                    ),
                )

                resolved = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="test",
                )["材料类"][0]
                row = conn.execute(
                    """
                    SELECT status, catalog_version, standard_class_code
                    FROM major_class_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (resolved.resolution_id,),
                ).fetchone()

                self.assertEqual(row["status"], "UNRESOLVED")
                self.assertIsNone(row["catalog_version"])
                self.assertIsNone(row["standard_class_code"])
            finally:
                conn.rollback()

    def test_complete_member_note_persists_auto_verified_variant(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        catalog_version = (
            "cn-undergraduate-2025-member-note-"
            + uuid4().hex[:8]
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name="完整成员备注测试大学",
                    sha_character="8",
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/test-catalog",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )

                resolved = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    plan_rows=[
                        {
                            "province": "湖南",
                            "year": 2025,
                            "category": "物理类",
                            "batch": "本科批",
                            "major_group": "（105）",
                            "major_code": "37",
                            "major_name": "材料类",
                            "major_note": (
                                "（包含专业:材料科学与工程、"
                                "材料物理（新能源材料方向））"
                            ),
                        }
                    ],
                    created_by="test",
                )["材料类"][0]

                row = conn.execute(
                    """
                    SELECT status, source_type, source_version,
                           member_major_names, member_majors,
                           catalog_version, evidence,
                           evidence_sha256, input_sha256,
                           definition_scope
                    FROM major_class_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (resolved.resolution_id,),
                ).fetchone()

                self.assertEqual(row["status"], "AUTO_VERIFIED")
                self.assertEqual(row["source_type"], "PLAN_MEMBER_NOTE")
                self.assertEqual(len(row["source_version"]), 64)
                self.assertIsNone(row["catalog_version"])
                self.assertEqual(
                    row["member_major_names"],
                    [
                        "材料科学与工程",
                        "材料物理(新能源材料方向)",
                    ],
                )
                self.assertEqual(
                    row["member_majors"],
                    [
                        {
                            "national_major_code": "080401",
                            "national_major_name": "材料科学与工程",
                            "school_major_name": "材料科学与工程",
                            "base_major_name": "材料科学与工程",
                        },
                        {
                            "national_major_code": "080402T",
                            "national_major_name": "材料物理",
                            "school_major_name": (
                                "材料物理(新能源材料方向)"
                            ),
                            "base_major_name": "材料物理",
                        },
                    ],
                )
                self.assertEqual(row["evidence"][0]["kind"], "COMPLETE_MEMBER_NOTE")
                self.assertEqual(
                    len(row["evidence"][0]["source_sha256"]),
                    64,
                )
                self.assertIn(
                    "包含专业",
                    row["evidence"][0]["source_text"],
                )
                self.assertEqual(len(row["evidence_sha256"]), 64)
                self.assertEqual(len(row["input_sha256"]), 64)
                self.assertEqual(
                    row["definition_scope"]["major_group"],
                    "（105）",
                )
                self.assertEqual(
                    row["definition_scope"]["province"],
                    "湖南",
                )
            finally:
                conn.rollback()

    def test_national_catalog_update_creates_version_and_requeues(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        suffix = uuid4().hex[:8]
        v1 = f"cn-2025-v1-{suffix}"
        v2 = f"cn-2025-v2-{suffix}"
        classes = [
            {
                "class_code": "0804",
                "class_name": "材料类",
                "members": [
                    {
                        "major_code": "080401",
                        "major_name": "材料科学与工程",
                        "major_type": "BASIC",
                    },
                    {
                        "major_code": "080402T",
                        "major_name": "材料物理",
                        "major_type": "SPECIAL",
                    },
                    {
                        "major_code": "080403K",
                        "major_name": "材料化学",
                        "major_type": "STATE_CONTROLLED",
                    },
                ],
            },
        ]
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"目录重算测试大学-{suffix}",
                    sha_character="1",
                    province=f"目录省-{suffix}",
                )
                fixture = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name="材料类",
                    province=f"目录省-{suffix}",
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=v1,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/v1",
                    coverage_status="COMPLETE",
                    classes=classes,
                )
                first_job = load_recompute_job(conn, university_id)
                first_event = conn.execute(
                    """
                    SELECT change_kind, source_id,
                           requeued_rule_set_count
                    FROM major_class_dependency_change_event
                    WHERE university_id = %s
                      AND source_id = %s
                    """,
                    (university_id, v1),
                ).fetchone()
                self.assertEqual(first_event["change_kind"], "NATIONAL_CATALOG")
                self.assertEqual(first_event["requeued_rule_set_count"], 1)
                first_result = (
                    process_major_class_resolution_recompute_job(
                        conn,
                        job=first_job,
                        worker_id="dependency-test",
                    )
                )
                self.assertEqual(first_result["new_version_count"], 1)
                self.assertEqual(
                    first_result["requeued_rule_set_count"],
                    1,
                )
                first_resolutions = (
                    load_current_major_class_resolutions(
                        conn,
                        university_id=university_id,
                        application_year=2025,
                    )["材料类"]
                )
                old_resolution_id = first_resolutions[0].resolution_id

                import_major_catalog_version(
                    conn,
                    catalog_version=v2,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/v2",
                    coverage_status="COMPLETE",
                    classes=classes,
                )
                second_job = load_recompute_job(conn, university_id)
                self.assertEqual(second_job["status"], "QUEUED")
                self.assertEqual(second_job["generation"], 2)
                second_event = conn.execute(
                    """
                    SELECT change_kind, requeued_rule_set_count
                    FROM major_class_dependency_change_event
                    WHERE university_id = %s
                      AND source_id = %s
                    """,
                    (university_id, v2),
                ).fetchone()
                self.assertEqual(
                    second_event["change_kind"],
                    "NATIONAL_CATALOG",
                )
                self.assertEqual(
                    second_event["requeued_rule_set_count"],
                    1,
                )
                projection_status = conn.execute(
                    """
                    SELECT status
                    FROM charter_rule_projection_job
                    WHERE rule_set_id = %s::uuid
                    """,
                    (fixture["rule_set_id"],),
                ).fetchone()["status"]
                self.assertEqual(projection_status, "QUEUED")

                second_result = (
                    process_major_class_resolution_recompute_job(
                        conn,
                        job=second_job,
                        worker_id="dependency-test",
                    )
                )
                self.assertEqual(second_result["new_version_count"], 1)
                self.assertEqual(
                    second_result["requeued_rule_set_count"],
                    1,
                )
                versions = conn.execute(
                    """
                    SELECT resolution.resolution_id::text,
                           resolution.version,
                           dependency.catalog_version,
                           dependency.dependency_sha256::text
                               AS dependency_sha256
                    FROM major_class_resolution resolution
                    JOIN major_class_definition_dependency dependency
                      ON dependency.resolution_id =
                         resolution.resolution_id
                    WHERE resolution.university_id = %s
                      AND resolution.application_year = 2025
                      AND resolution.normalized_class_name = '材料类'
                    ORDER BY resolution.version
                    """,
                    (university_id,),
                ).fetchall()
                self.assertEqual(
                    [row["catalog_version"] for row in versions],
                    [v1, v2],
                )
                self.assertNotEqual(
                    versions[0]["dependency_sha256"],
                    versions[1]["dependency_sha256"],
                )
                self.assertEqual(
                    versions[0]["resolution_id"],
                    old_resolution_id,
                )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            UPDATE major_class_resolution
                            SET status = 'STALE'
                            WHERE resolution_id = %s::uuid
                            """,
                            (old_resolution_id,),
                        )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            UPDATE major_class_definition_dependency
                            SET catalog_version = 'tampered'
                            WHERE resolution_id = %s::uuid
                            """,
                            (old_resolution_id,),
                        )
            finally:
                conn.rollback()

    def test_official_snapshot_update_creates_new_version(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        suffix = uuid4().hex[:8]
        province = f"快照省-{suffix}"
        source_url = (
            f"https://admissions.snapshot-{suffix}.edu.cn/2025/directory"
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"快照重算测试大学-{suffix}",
                    sha_character="2",
                    province=province,
                )
                fixture = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name="材料类",
                    province=province,
                )
                first_snapshot_id, first_run_id = (
                    create_official_snapshot_fixture(
                        conn,
                        university_id=university_id,
                        source_url=source_url,
                        source_version="2025-v1",
                        fetched_at="2026-12-19T08:00:00+00:00",
                        class_name="材料类",
                        members=["材料科学与工程", "材料物理"],
                        sha_character="3",
                    )
                )
                initial = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="test",
                )["材料类"][0]
                self.assertEqual(
                    initial.source_snapshot_id,
                    first_snapshot_id,
                )

                second_snapshot_id, second_run_id = (
                    create_official_snapshot_fixture(
                        conn,
                        university_id=university_id,
                        source_url=source_url,
                        source_version="2025-v2",
                        fetched_at="2026-12-19T09:00:00+00:00",
                        class_name="材料类",
                        members=["材料科学与工程", "材料化学"],
                        sha_character="4",
                    )
                )
                enqueue = enqueue_major_class_dependency_change(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    change_kind="OFFICIAL_SNAPSHOT",
                    source_id=f"{second_snapshot_id}:{second_run_id}",
                    source_sha256="4" * 64,
                    class_names=["材料类"],
                    provinces=[province],
                    payload={
                        "snapshot_id": second_snapshot_id,
                        "extraction_run_id": second_run_id,
                    },
                    idempotency_key=(
                        f"OFFICIAL_SNAPSHOT:{second_snapshot_id}:"
                        f"{second_run_id}"
                    ),
                )
                self.assertEqual(enqueue["requeued_rule_set_count"], 1)
                job = load_recompute_job(conn, university_id)
                self.assertEqual(job["status"], "QUEUED")
                result = process_major_class_resolution_recompute_job(
                    conn,
                    job=job,
                    worker_id="dependency-test",
                )
                self.assertEqual(result["new_version_count"], 1)
                versions = conn.execute(
                    """
                    SELECT resolution.resolution_id::text,
                           resolution.version,
                           resolution.source_snapshot_id::text,
                           dependency.official_snapshot_ids
                    FROM major_class_resolution resolution
                    JOIN major_class_definition_dependency dependency
                      ON dependency.resolution_id =
                         resolution.resolution_id
                    WHERE resolution.university_id = %s
                      AND resolution.application_year = 2025
                      AND resolution.normalized_class_name = '材料类'
                    ORDER BY resolution.version
                    """,
                    (university_id,),
                ).fetchall()
                self.assertEqual(len(versions), 2)
                self.assertEqual(
                    versions[0]["source_snapshot_id"],
                    first_snapshot_id,
                )
                self.assertEqual(
                    versions[1]["source_snapshot_id"],
                    second_snapshot_id,
                )
                self.assertEqual(
                    versions[0]["official_snapshot_ids"],
                    [first_snapshot_id],
                )
                self.assertEqual(
                    versions[1]["official_snapshot_ids"],
                    [second_snapshot_id],
                )
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT status
                        FROM charter_rule_projection_job
                        WHERE rule_set_id = %s::uuid
                        """,
                        (fixture["rule_set_id"],),
                    ).fetchone()["status"],
                    "QUEUED",
                )
            finally:
                conn.rollback()

    def test_admission_plan_and_member_note_changes_trigger_recompute(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")

        def run_case(
            conn,
            *,
            suffix: str,
            major_note: str,
            expected_change_kind: str,
        ) -> None:
            province = f"计划省-{suffix}"
            university_name = f"计划重算测试大学-{suffix}"
            university_id, revision_id = create_charter_revision(
                conn,
                university_name=university_name,
                sha_character="5",
                province=province,
            )
            fixture = create_rule_set_fixture(
                conn,
                university_id=university_id,
                source_revision_id=revision_id,
                normalized_class_name="材料类",
                province=province,
            )
            plan = create_admission_plan_fixture(
                conn,
                university_id=university_id,
                university_name=university_name,
                province=province,
                major_note=major_note,
            )
            create_plan_binding_fixture(
                conn,
                rule_set_id=fixture["rule_set_id"],
                template_id=fixture["template_id"],
                data_revision_id=plan["revision_id"],
                province=province,
            )
            initial = ensure_major_class_resolutions(
                conn,
                university_id=university_id,
                application_year=2025,
                source_revision_id=revision_id,
                charter_text="",
                class_names=["材料类"],
                plan_rows=[plan["plan_row"]],
                created_by="test",
            )["材料类"][0]
            conn.execute(
                """
                UPDATE enrollment_plan
                SET plan_count = plan_count + 1
                WHERE university_id = %s
                  AND province = %s
                """,
                (university_id, province),
            )
            new_revision_id = conn.execute(
                """
                SELECT ensure_admission_data_revision(
                    %s, 2025, '物理类', '本科批',
                    'major-class-dependency-test'
                ) AS revision_id
                """,
                (province,),
            ).fetchone()["revision_id"]
            self.assertNotEqual(new_revision_id, plan["revision_id"])
            job = load_recompute_job(conn, university_id)
            self.assertEqual(job["status"], "QUEUED")
            event = conn.execute(
                """
                SELECT change_kind, affected_provinces,
                       requeued_rule_set_count
                FROM major_class_dependency_change_event
                WHERE university_id = %s
                  AND source_id = %s
                """,
                (university_id, new_revision_id),
            ).fetchone()
            self.assertEqual(
                event["change_kind"],
                expected_change_kind,
            )
            self.assertEqual(event["affected_provinces"], [province])
            self.assertEqual(event["requeued_rule_set_count"], 1)
            result = process_major_class_resolution_recompute_job(
                conn,
                job=job,
                worker_id="dependency-test",
            )
            self.assertEqual(result["new_version_count"], 1)
            versions = conn.execute(
                """
                SELECT resolution.version,
                       dependency.plan_revision_ids
                FROM major_class_resolution resolution
                JOIN major_class_definition_dependency dependency
                  ON dependency.resolution_id =
                     resolution.resolution_id
                WHERE resolution.university_id = %s
                  AND resolution.application_year = 2025
                  AND resolution.normalized_class_name = '材料类'
                ORDER BY resolution.version
                """,
                (university_id,),
            ).fetchall()
            self.assertGreaterEqual(len(versions), 2)
            self.assertIn(
                new_revision_id,
                versions[-1]["plan_revision_ids"],
            )
            self.assertEqual(
                conn.execute(
                    """
                    SELECT status
                    FROM charter_rule_projection_job
                    WHERE rule_set_id = %s::uuid
                    """,
                    (fixture["rule_set_id"],),
                ).fetchone()["status"],
                "QUEUED",
            )
            self.assertEqual(initial.normalized_class_name, "材料类")

        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                run_case(
                    conn,
                    suffix="plan-" + uuid4().hex[:6],
                    major_note="",
                    expected_change_kind="ADMISSION_PLAN",
                )
                run_case(
                    conn,
                    suffix="note-" + uuid4().hex[:6],
                    major_note="包含专业：材料科学与工程、材料物理",
                    expected_change_kind="COMPLETE_MEMBER_NOTE",
                )
            finally:
                conn.rollback()

    def test_category_disposition_creates_event_without_auto_overwrite(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        suffix = uuid4().hex[:8]
        province = f"处置省-{suffix}"
        catalog_version = f"cn-2025-disposition-{suffix}"
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"类别处置测试大学-{suffix}",
                    sha_character="6",
                    province=province,
                )
                fixture = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name="材料类",
                    province=province,
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/disposition",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )
                initial_job = load_recompute_job(conn, university_id)
                process_major_class_resolution_recompute_job(
                    conn,
                    job=initial_job,
                    worker_id="dependency-test",
                )
                initial = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )["材料类"][0]
                decided_id = decide_major_class_resolution(
                    conn,
                    resolution_id=initial.resolution_id,
                    action="ADJUST",
                    member_major_names=[
                        "材料科学与工程",
                        "材料物理",
                    ],
                    note="按学校培养方向仅保留两个成员专业",
                    scope_key="",
                    actor_id="governance-test",
                    idempotency_key=f"adjust-{suffix}",
                )
                event = conn.execute(
                    """
                    SELECT change_kind, requeued_rule_set_count
                    FROM major_class_dependency_change_event
                    WHERE university_id = %s
                      AND source_id = %s
                    """,
                    (university_id, decided_id),
                ).fetchone()
                self.assertEqual(
                    event["change_kind"],
                    "CATEGORY_DISPOSITION",
                )
                self.assertEqual(event["requeued_rule_set_count"], 1)
                disposition_job = load_recompute_job(
                    conn,
                    university_id,
                )
                self.assertEqual(disposition_job["status"], "QUEUED")
                result = process_major_class_resolution_recompute_job(
                    conn,
                    job=disposition_job,
                    worker_id="dependency-test",
                )
                self.assertEqual(result["new_version_count"], 0)
                current = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )["材料类"][0]
                self.assertEqual(current.resolution_id, decided_id)
                self.assertEqual(
                    current.source_type,
                    "MANUAL_CONFIRMATION",
                )
                dependencies = conn.execute(
                    """
                    SELECT resolution.version,
                           dependency.decision_sha256,
                           dependency.dependency_payload
                    FROM major_class_resolution resolution
                    JOIN major_class_definition_dependency dependency
                      ON dependency.resolution_id =
                         resolution.resolution_id
                    WHERE resolution.university_id = %s
                      AND resolution.application_year = 2025
                      AND resolution.normalized_class_name = '材料类'
                    ORDER BY resolution.version
                    """,
                    (university_id,),
                ).fetchall()
                self.assertEqual(
                    [row["version"] for row in dependencies],
                    [1, 2],
                )
                self.assertEqual(dependencies[0]["decision_sha256"], "")
                self.assertEqual(
                    len(dependencies[1]["decision_sha256"]),
                    64,
                )
                self.assertEqual(
                    dependencies[1]["dependency_payload"]["manual"][
                        "action"
                    ],
                    "ADJUST",
                )
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT status
                        FROM charter_rule_projection_job
                        WHERE rule_set_id = %s::uuid
                        """,
                        (fixture["rule_set_id"],),
                    ).fetchone()["status"],
                    "QUEUED",
                )
            finally:
                conn.rollback()

    def test_projection_version_is_scoped_and_immutable(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        root = Path(__file__).resolve().parents[2]
        pb_path = str(root / "services/orchestrator/pb")
        if pb_path not in sys.path:
            sys.path.insert(0, pb_path)
        from process_charter_extractions import (  # noqa: E402
            persist_rule_template_binding,
        )

        suffix = uuid4().hex[:8]
        province = f"投影省-{suffix}"
        catalog_version = f"cn-2025-projection-{suffix}"
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"投影版本测试大学-{suffix}",
                    sha_character="7",
                    province=province,
                )
                first_rule_set = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name="材料类",
                    province=province,
                )
                second_rule_set = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name="材料类",
                    province=province,
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/projection",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )
                initial_job = load_recompute_job(conn, university_id)
                process_major_class_resolution_recompute_job(
                    conn,
                    job=initial_job,
                    worker_id="dependency-test",
                )
                resolution = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )["材料类"][0]
                plan = create_admission_plan_fixture(
                    conn,
                    university_id=university_id,
                    university_name=f"投影版本测试大学-{suffix}",
                    province=province,
                )
                projection_sha256 = "8" * 64

                def binding_for(
                    rule_set: dict[str, str],
                ) -> dict:
                    return {
                        "template_id": rule_set["template_id"],
                        "rule_set_id": rule_set["rule_set_id"],
                        "data_revision_id": plan["revision_id"],
                        "province": province,
                        "application_year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "status": "COMPLETE",
                        "matched_offers": [
                            {
                                "major_group": "（105）",
                                "major_code": "37",
                                "major_name": "材料类",
                            }
                        ],
                        "missing_major_names": [],
                        "ambiguous_major_names": [],
                        "missing_reason": "",
                        "ambiguous_reason": "",
                        "adapter_version": "test-adapter-v1",
                        "adapter_sha256": "9" * 64,
                        "plan_snapshot_sha256": "a" * 64,
                        "dependency_sha256": "b" * 64,
                        "projection_sha256": projection_sha256,
                        "quality_status": "CLEAN",
                        "sample_status": "NOT_REQUIRED",
                        "blocking_reason": "",
                        "major_class_resolution_ids": [
                            resolution.resolution_id
                        ],
                        "unresolved_major_class_names": [],
                        "major_class_diagnostics": [
                            {
                                "source_class_name": "材料类",
                                "resolution_id": resolution.resolution_id,
                            }
                        ],
                        "academic_unit_resolution_ids": [],
                        "unresolved_academic_unit_names": [],
                        "academic_unit_diagnostics": [],
                        "exception_clusters": [],
                    }

                first_binding_id = persist_rule_template_binding(
                    dsn,
                    binding_for(first_rule_set),
                    conn=conn,
                )
                second_binding_id = persist_rule_template_binding(
                    dsn,
                    binding_for(second_rule_set),
                    conn=conn,
                )
                bindings = conn.execute(
                    """
                    SELECT binding_id::text,
                           major_class_projection_version_id::text,
                           major_class_resolution_ids
                    FROM rule_template_plan_binding
                    WHERE binding_id = ANY(%s::uuid[])
                    ORDER BY binding_id
                    """,
                    ([first_binding_id, second_binding_id],),
                ).fetchall()
                self.assertEqual(len(bindings), 2)
                projection_ids = [
                    row["major_class_projection_version_id"]
                    for row in bindings
                ]
                self.assertTrue(all(projection_ids))
                self.assertEqual(len(set(projection_ids)), 2)
                for row in bindings:
                    self.assertEqual(
                        [
                            str(value)
                            for value in row[
                                "major_class_resolution_ids"
                            ]
                        ],
                        [resolution.resolution_id],
                    )
                versions = conn.execute(
                    """
                    SELECT projection_version_id::text,
                           application_year,
                           projection_sha256::text,
                           major_class_resolution_ids,
                           major_class_dependency_sha256s
                    FROM major_class_projection_version
                    WHERE projection_version_id = ANY(%s::uuid[])
                    ORDER BY projection_version_id
                    """,
                    (projection_ids,),
                ).fetchall()
                self.assertEqual(len(versions), 2)
                self.assertEqual(
                    {row["application_year"] for row in versions},
                    {2025},
                )
                self.assertEqual(
                    {row["projection_sha256"] for row in versions},
                    {projection_sha256},
                )
                for row in versions:
                    self.assertEqual(
                        [
                            str(value)
                            for value in row[
                                "major_class_resolution_ids"
                            ]
                        ],
                        [resolution.resolution_id],
                    )
                    self.assertEqual(
                        row["major_class_dependency_sha256s"],
                        [resolution.dependency_sha256],
                    )
                with self.assertRaises(psycopg.DatabaseError):
                    with conn.transaction():
                        conn.execute(
                            """
                            UPDATE major_class_projection_version
                            SET quality_status = 'STALE'
                            WHERE projection_version_id = %s::uuid
                            """,
                            (projection_ids[0],),
                        )
            finally:
                conn.rollback()

    def test_legacy_manual_backfill_survives_until_recompute_event(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        suffix = uuid4().hex[:8]
        province = f"迁移省-{suffix}"
        catalog_version = f"cn-2025-legacy-{suffix}"
        resolution_id = str(uuid4())
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"迁移兼容测试大学-{suffix}",
                    sha_character="8",
                    province=province,
                )
                definition_key = (
                    f"school:{university_id}:2025:材料类"
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/legacy",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                    ],
                )
                conn.execute(
                    """
                    INSERT INTO major_class_resolution (
                        resolution_id, university_id, application_year,
                        source_revision_id, source_class_name,
                        normalized_class_name, status,
                        standard_class_code, standard_class_name,
                        member_major_names, evidence, evidence_summary,
                        evidence_sha256, version, created_by,
                        confirmed_by, confirmed_at, decision_note,
                        definition_key, definition_scope,
                        member_majors, source_type, source_version,
                        input_sha256
                    ) VALUES (
                        %s::uuid, %s, 2025, %s::uuid, '材料类',
                        '材料类', 'AUTO_VERIFIED',
                        '0804', '材料类',
                        ARRAY['材料科学与工程'], '[]'::jsonb,
                        '迁移前人工确认', %s, 1, 'legacy',
                        'legacy-reviewer', clock_timestamp(),
                        '保留人工确认', %s, '{}'::jsonb,
                        '[]'::jsonb, 'MANUAL_CONFIRMATION', 'legacy-v1',
                        %s
                    )
                    """,
                    (
                        resolution_id,
                        university_id,
                        revision_id,
                        "1" * 64,
                        definition_key,
                        "1" * 64,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO major_class_definition_dependency (
                        resolution_id, university_id, application_year,
                        definition_key, normalized_class_name,
                        definition_scope, definition_scope_sha256,
                        catalog_version, catalog_content_sha256,
                        official_snapshot_ids, official_snapshot_sha256s,
                        official_extraction_run_ids,
                        plan_revision_ids, plan_snapshot_sha256,
                        member_major_names, member_set_sha256,
                        evidence_sha256, upstream_dependency_sha256,
                        decision_sha256, dependency_sha256,
                        dependency_payload
                    ) VALUES (
                        %s::uuid, %s, 2025, %s, '材料类',
                        '{}'::jsonb, %s, %s, '',
                        ARRAY[]::text[], ARRAY[]::text[],
                        ARRAY[]::text[], ARRAY[]::text[], %s,
                        ARRAY['材料科学与工程'], %s, %s,
                        %s, %s, %s,
                        '{"version":"major-class-definition-dependency-v1","legacy_backfill":true,"upstream":{}}'::jsonb
                    )
                    """,
                    (
                        resolution_id,
                        university_id,
                        definition_key,
                        "1" * 64,
                        catalog_version,
                        "1" * 64,
                        "1" * 64,
                        "1" * 64,
                        "1" * 64,
                        "1" * 64,
                        "1" * 64,
                    ),
                )
                normal = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="projection-worker",
                )
                self.assertEqual(
                    normal["材料类"][0].resolution_id,
                    resolution_id,
                )
                refresher = ensure_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text="",
                    class_names=["材料类"],
                    created_by="recompute-worker",
                    force_dependency_refresh=True,
                )
                self.assertNotEqual(
                    refresher["材料类"][0].resolution_id,
                    resolution_id,
                )
                self.assertEqual(
                    refresher["材料类"][0].source_type,
                    "NATIONAL_CATALOG",
                )
                count = conn.execute(
                    """
                    SELECT COUNT(*)::int AS count
                    FROM major_class_resolution
                    WHERE university_id = %s
                      AND application_year = 2025
                      AND normalized_class_name = '材料类'
                    """,
                    (university_id,),
                ).fetchone()["count"]
                self.assertEqual(count, 2)
            finally:
                conn.rollback()

    def test_legacy_scope_backfill_helpers_are_deterministic_and_verified(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        plan_snapshot = "a" * 64
        scope_key = f"湖南:2025:物理类:本科批:{plan_snapshot}"
        expected_scope = {
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
            "plan_snapshot_sha256": plan_snapshot,
        }
        expected_sha256 = hashlib.sha256(
            json.dumps(
                expected_scope,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                row = conn.execute(
                    """
                    SELECT
                        major_class_legacy_definition_scope(
                            %s
                        ) AS scope,
                        major_class_legacy_definition_scope_sha256(
                            %s
                        ) AS scope_sha256,
                        major_class_legacy_definition_key(
                            1676, 2025, '材料类', %s
                        ) AS definition_key,
                        major_class_legacy_definition_scope(
                            ''
                        ) AS empty_scope
                    """,
                    (scope_key, scope_key, scope_key),
                ).fetchone()
                self.assertEqual(row["scope"], expected_scope)
                self.assertEqual(row["scope_sha256"], expected_sha256)
                self.assertEqual(row["empty_scope"], {})
                self.assertEqual(
                    row["definition_key"],
                    major_class_resolution.school_definition_key(
                        university_id=1676,
                        application_year=2025,
                        normalized_class_name="材料类",
                        definition_scope=expected_scope,
                    ),
                )
                with self.assertRaises(psycopg.DatabaseError) as error:
                    with conn.transaction():
                        conn.execute(
                            """
                            SELECT major_class_legacy_definition_scope(
                                '无法识别的旧作用域'
                            )
                            """
                        )
                self.assertIn(
                    "MAJOR_CLASS_LEGACY_SCOPE_UNRECOGNIZED",
                    str(error.exception),
                )
                issues = conn.execute(
                    """
                    SELECT resolution_id::text, issue
                    FROM major_class_resolution_migration_verification_v1()
                    """
                ).fetchall()
                self.assertEqual(issues, [])
            finally:
                conn.rollback()

    def test_beijing_industrial_university_category_acceptance(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        suffix = uuid4().hex[:8]
        province = "湖南"
        standard_classes = [
            "材料类",
            "环境科学与工程类",
            "美术学类",
            "交通运输类",
            "设计学类",
        ]
        all_classes = [*standard_classes, "设计艺术类"]
        catalog_version = f"cn-2025-bjut-100-{suffix}"
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                university_id, revision_id = create_charter_revision(
                    conn,
                    university_name=f"北京工业大学-{suffix}",
                    sha_character="c",
                    province=province,
                )
                rule_fixture = create_rule_set_fixture(
                    conn,
                    university_id=university_id,
                    source_revision_id=revision_id,
                    normalized_class_name=standard_classes[0],
                    normalized_class_names=all_classes,
                    province=province,
                )
                legacy_ids = {
                    item[0]: insert_legacy_major_class_resolution(
                        conn,
                        university_id=university_id,
                        source_revision_id=revision_id,
                        class_name=item[0],
                        status=item[1],
                        catalog_version=item[2],
                        standard_class_code=item[3],
                        standard_class_name=item[4],
                        evidence_summary=item[5],
                    )
                    for item in [
                        (
                            "交通运输类",
                            "AUTO_VERIFIED",
                            "cn-undergraduate-2025-partial-v1",
                            "0818",
                            "交通运输类",
                            "国家专业代码族 0818 对应交通运输类",
                        ),
                        (
                            "材料类",
                            "UNRESOLVED",
                            None,
                            None,
                            "",
                            "没有唯一可验证的专业代码族或学校专业目录成员",
                        ),
                        (
                            "环境科学与工程类",
                            "UNRESOLVED",
                            None,
                            None,
                            "",
                            "没有唯一可验证的专业代码族或学校专业目录成员",
                        ),
                        (
                            "美术学类",
                            "UNRESOLVED",
                            None,
                            None,
                            "",
                            "没有唯一可验证的专业代码族或学校专业目录成员",
                        ),
                        (
                            "设计学类",
                            "AUTO_VERIFIED",
                            "cn-undergraduate-2025-partial-v1",
                            "1305",
                            "设计学类",
                            "国家专业代码族 1305 对应设计学类",
                        ),
                    ]
                }
                snapshot_id, run_id = create_official_snapshot_fixture(
                    conn,
                    university_id=university_id,
                    source_url=(
                        "https://admissions.bjut.edu.cn/2025/"
                        "major-directory.txt"
                    ),
                    source_version="2025-v1",
                    fetched_at="2026-12-19T08:00:00+00:00",
                    class_name="美术学类",
                    members=["美术学", "绘画"],
                    sha_character="d",
                )
                _, plan_rows = create_plan_rows_fixture(
                    conn,
                    university_id=university_id,
                    university_name=f"北京工业大学-{suffix}",
                    province=province,
                    rows=[
                        {
                            "major_group": "（105）",
                            "major_code": "37",
                            "major_name": "材料类",
                            "major_note": "",
                        },
                        {
                            "major_group": "（105）",
                            "major_code": "38",
                            "major_name": "材料科学与工程",
                            "major_note": "",
                        },
                        {
                            "major_group": "（105）",
                            "major_code": "39",
                            "major_name": "材料物理",
                            "major_note": "",
                        },
                        {
                            "major_group": "（106）",
                            "major_code": "40",
                            "major_name": "环境科学与工程类",
                            "major_note": (
                                "（包含专业：环境科学与工程、环境工程）"
                            ),
                        },
                        {
                            "major_group": "（106）",
                            "major_code": "41",
                            "major_name": "环境科学与工程",
                            "major_note": "",
                        },
                        {
                            "major_group": "（106）",
                            "major_code": "42",
                            "major_name": "环境工程",
                            "major_note": "",
                        },
                        {
                            "major_group": "（107）",
                            "major_code": "43",
                            "major_name": "美术学类",
                            "major_note": "",
                        },
                        {
                            "major_group": "（107）",
                            "major_code": "44",
                            "major_name": "美术学",
                            "major_note": "",
                        },
                        {
                            "major_group": "（108）",
                            "major_code": "45",
                            "major_name": "交通运输",
                            "major_note": "",
                        },
                        {
                            "major_group": "（108）",
                            "major_code": "46",
                            "major_name": "交通工程",
                            "major_note": "",
                        },
                        {
                            "major_group": "（109）",
                            "major_code": "47",
                            "major_name": "视觉传达设计",
                            "major_note": "",
                        },
                        {
                            "major_group": "（109）",
                            "major_code": "48",
                            "major_name": "环境设计",
                            "major_note": "",
                        },
                        {
                            "major_group": "（110）",
                            "major_code": "49",
                            "major_name": "设计艺术类",
                            "major_note": "（可参加某学院选拔）",
                        },
                    ],
                )
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri=(
                        "https://www.moe.gov.cn/"
                        "2025-undergraduate-catalog"
                    ),
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0804",
                            "class_name": "材料类",
                            "members": [
                                {
                                    "major_code": "080401",
                                    "major_name": "材料科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "080402T",
                                    "major_name": "材料物理",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "080403K",
                                    "major_name": "材料化学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        },
                        {
                            "class_code": "0825",
                            "class_name": "环境科学与工程类",
                            "members": [
                                {
                                    "major_code": "082501",
                                    "major_name": "环境科学与工程",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "082502T",
                                    "major_name": "环境工程",
                                    "major_type": "SPECIAL",
                                },
                            ],
                        },
                        {
                            "class_code": "1304",
                            "class_name": "美术学类",
                            "members": [
                                {
                                    "major_code": "130401",
                                    "major_name": "美术学",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "130402T",
                                    "major_name": "绘画",
                                    "major_type": "SPECIAL",
                                },
                            ],
                        },
                        {
                            "class_code": "0818",
                            "class_name": "交通运输类",
                            "members": [
                                {
                                    "major_code": "081801",
                                    "major_name": "交通运输",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "081802T",
                                    "major_name": "交通工程",
                                    "major_type": "SPECIAL",
                                },
                            ],
                        },
                        {
                            "class_code": "1305",
                            "class_name": "设计学类",
                            "members": [
                                {
                                    "major_code": "130501",
                                    "major_name": "视觉传达设计",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "130502T",
                                    "major_name": "环境设计",
                                    "major_type": "SPECIAL",
                                },
                            ],
                        },
                    ],
                )
                job = load_recompute_job(conn, university_id)
                self.assertEqual(job["status"], "QUEUED")
                self.assertIn("材料类", job["affected_class_names"])
                result = process_major_class_resolution_recompute_job(
                    conn,
                    job=job,
                    worker_id="bjut-acceptance-worker",
                )
                self.assertGreaterEqual(result["new_version_count"], 6)
                current = load_current_major_class_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )
                material = current["材料类"][0]
                self.assertEqual(material.status, "AUTO_VERIFIED")
                self.assertEqual(
                    material.source_type,
                    major_class_resolution.SOURCE_NATIONAL_CATALOG,
                )
                self.assertEqual(
                    material.member_major_names,
                    ["材料科学与工程", "材料物理", "材料化学"],
                )

                environment_definitions = current[
                    "环境科学与工程类"
                ]
                environment_note = next(
                    item
                    for item in environment_definitions
                    if item.source_type
                    == major_class_resolution.SOURCE_PLAN_MEMBER_NOTE
                )
                self.assertEqual(
                    environment_note.member_major_names,
                    ["环境科学与工程", "环境工程"],
                )
                self.assertTrue(environment_note.definition_scope)
                self.assertTrue(
                    any(
                        item.source_type
                        == major_class_resolution.SOURCE_NATIONAL_CATALOG
                        for item in environment_definitions
                    )
                )

                art = current["美术学类"][0]
                self.assertEqual(art.status, "AUTO_VERIFIED")
                self.assertEqual(
                    art.source_type,
                    major_class_resolution.SOURCE_SCHOOL_DIRECTORY,
                )
                self.assertEqual(
                    art.source_snapshot_id,
                    snapshot_id,
                )
                self.assertEqual(
                    art.source_extraction_run_id,
                    run_id,
                )
                self.assertEqual(
                    art.member_major_names,
                    ["美术学", "绘画"],
                )

                transport = current["交通运输类"][0]
                self.assertEqual(transport.status, "AUTO_VERIFIED")
                self.assertEqual(
                    transport.source_type,
                    major_class_resolution.SOURCE_NATIONAL_CATALOG,
                )
                self.assertEqual(
                    transport.member_major_names,
                    ["交通运输", "交通工程"],
                )
                design = current["设计学类"][0]
                self.assertEqual(design.status, "AUTO_VERIFIED")
                self.assertEqual(
                    design.member_major_names,
                    ["视觉传达设计", "环境设计"],
                )

                custom_definitions = current["设计艺术类"]
                self.assertEqual(len(custom_definitions), 1)
                custom = custom_definitions[0]
                self.assertIn(
                    custom.status,
                    {"PROPOSED", "UNRESOLVED"},
                )
                self.assertEqual(custom.member_major_names, [])
                self.assertEqual(custom.member_majors, [])

                retained = conn.execute(
                    """
                    SELECT COUNT(*)::int AS count
                    FROM major_class_resolution
                    WHERE resolution_id = ANY(%s::uuid[])
                    """,
                    (list(legacy_ids.values()),),
                ).fetchone()["count"]
                self.assertEqual(retained, 5)
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT status
                        FROM charter_rule_set
                        WHERE rule_set_id = %s::uuid
                        """,
                        (rule_fixture["rule_set_id"],),
                    ).fetchone()["status"],
                    "PROJECTING",
                )

                standard_template = {
                    "template_id": rule_fixture["template_id"],
                    "university_id": university_id,
                    "application_year": 2025,
                    "source_revision_id": revision_id,
                    "source_chunk_id": "chunk-1",
                    "source_sha256": "b" * 64,
                    "rule_key": "bjut-category-acceptance",
                    "rule_type": "PHYSICAL_RESTRICTION",
                    "condition": "color_blind",
                    "expression": {
                        "field": "physical_exam.color_vision",
                        "op": "NEQ",
                        "value": "COLOR_BLIND",
                    },
                    "required_profile_fields": [
                        "physical_exam.color_vision"
                    ],
                    "reason_code": "COLOR_BLIND_RESTRICTED_MAJOR",
                    "major_names": list(standard_classes),
                    "source_major_names": list(standard_classes),
                    "academic_unit_names": [],
                    "special_plan_names": [],
                    "source_scope_basis": "NAMED_MAJORS",
                    "applicability_mode": (
                        rule_projection.APPLICABILITY_ALL
                    ),
                    "applicable_provinces": [],
                    "excluded_provinces": [],
                }
                standard_projection = rule_projection.project_rule_template(
                    standard_template,
                    rule_set_id=rule_fixture["rule_set_id"],
                    plan_rows=plan_rows,
                    major_class_resolutions=current,
                    selected_provinces=[province],
                )
                standard_binding = standard_projection["bindings"][0]
                self.assertEqual(
                    standard_binding["unresolved_major_class_names"],
                    [],
                )
                self.assertNotEqual(
                    standard_binding["quality_status"],
                    "PENDING",
                )
                self.assertTrue(
                    {
                        "材料类",
                        "材料科学与工程",
                        "材料物理",
                        "环境科学与工程类",
                        "环境科学与工程",
                        "环境工程",
                        "美术学类",
                        "美术学",
                        "交通运输",
                        "交通工程",
                        "视觉传达设计",
                        "环境设计",
                    }.issubset(
                        set(standard_binding["matched_major_names"])
                    )
                )
                diagnostics = {
                    item["source_class_name"]: item
                    for item in standard_binding[
                        "major_class_diagnostics"
                    ]
                }
                for class_name in standard_classes:
                    self.assertEqual(
                        diagnostics[class_name]["status"],
                        "AUTO_VERIFIED",
                    )
                self.assertGreaterEqual(
                    len(
                        set(
                            standard_binding[
                                "major_class_resolution_ids"
                            ]
                        )
                    ),
                    5,
                )

                custom_template = {
                    **standard_template,
                    "rule_key": "bjut-custom-category-acceptance",
                    "major_names": ["设计艺术类"],
                    "source_major_names": ["设计艺术类"],
                }
                custom_projection = rule_projection.project_rule_template(
                    custom_template,
                    rule_set_id=rule_fixture["rule_set_id"],
                    plan_rows=plan_rows,
                    major_class_resolutions=current,
                    selected_provinces=[province],
                )
                custom_binding = custom_projection["bindings"][0]
                self.assertIn(
                    "设计艺术类",
                    custom_binding["unresolved_major_class_names"],
                )
                self.assertEqual(
                    custom_binding["quality_status"],
                    "PENDING",
                )
                self.assertEqual(
                    custom_binding["matched_offers"],
                    [],
                )
            finally:
                conn.rollback()

    def test_catalog_persists_seven_digit_national_major_codes(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        catalog_version = (
            "cn-undergraduate-2025-seven-digit-"
            + uuid4().hex[:8]
        )
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            try:
                import_major_catalog_version(
                    conn,
                    catalog_version=catalog_version,
                    effective_year=2025,
                    source_uri="https://www.moe.gov.cn/catalog/2025",
                    coverage_status="COMPLETE",
                    classes=[
                        {
                            "class_code": "0502",
                            "class_name": "外国语言文学类",
                            "members": [
                                {
                                    "major_code": "050201",
                                    "major_name": "英语",
                                    "major_type": "BASIC",
                                },
                                {
                                    "major_code": "050299T",
                                    "major_name": "塞苏陀语",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "0502100T",
                                    "major_name": "语言学",
                                    "major_type": "SPECIAL",
                                },
                                {
                                    "major_code": "0502104TK",
                                    "major_name": "区域国别学",
                                    "major_type": "STATE_CONTROLLED",
                                },
                            ],
                        }
                    ],
                )
                rows = conn.execute(
                    """
                    SELECT major_code, major_name, major_type
                    FROM major_catalog_major
                    WHERE catalog_version = %s
                    ORDER BY member_order
                    """,
                    (catalog_version,),
                ).fetchall()
                self.assertEqual(
                    [row["major_code"] for row in rows],
                    [
                        "050201",
                        "050299T",
                        "0502100T",
                        "0502104TK",
                    ],
                )
            finally:
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
