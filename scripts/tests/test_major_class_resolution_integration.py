from __future__ import annotations

import os
import sys
import unittest
import json
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from major_class_resolution_store import (  # noqa: E402
    decide_major_class_resolution,
    ensure_major_class_resolutions,
    import_major_catalog_version,
    load_current_major_class_resolutions,
    load_national_catalog,
    load_school_major_directory_candidates,
)
import rule_projection  # noqa: E402


def create_charter_revision(
    conn,
    *,
    university_name: str,
    sha_character: str,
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
            %s, ARRAY['湖南'],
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
            f"mcr-{uuid4().hex[:8]}",
            university_name + "章程",
            sha_character * 64,
        ),
    )
    return university_id, revision_id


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


if __name__ == "__main__":
    unittest.main()
