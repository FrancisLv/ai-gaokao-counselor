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

from academic_unit_resolution_store import (
    decide_academic_unit_resolution,
    ensure_academic_unit_resolutions,
    load_academic_unit_not_offered_confirmations,
    load_current_academic_unit_resolutions,
)


class AcademicUnitResolutionIntegrationTests(unittest.TestCase):
    def test_resolution_is_versioned_and_not_offered_is_revision_scoped(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        unit_name = "北京工业大学北京-都柏林国际学院"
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
                    VALUES (%s, %s, '学院解析测试大学', '湖南')
                    """,
                    (university_id, f"au-{uuid4().hex[:12]}"),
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
                        '学院解析测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://academic-unit', %s, 1, 'text/plain',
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
                university_code = f"AU{uuid4().hex[:8]}"
                for group, code, name, program_type, tuition in (
                    ("（102）", "3", "电子信息工程", "NORMAL", 5000),
                    ("（203）", "3", "电子信息工程", "OTHER", 95000),
                    ("（203）", "8", "软件工程", "OTHER", 95000),
                ):
                    conn.execute(
                        """
                        INSERT INTO enrollment_plan (
                            university_id, province, year, category, batch,
                            university_code, university_name,
                            major_group, major_code, major_name,
                            plan_count, tuition, plan_program_type
                        ) VALUES (
                            %s, '湖南', 2025, '物理类', '本科批',
                            %s, '学院解析测试大学', %s, %s, %s,
                            1, %s, %s
                        )
                        """,
                        (
                            university_id,
                            university_code,
                            group,
                            code,
                            name,
                            tuition,
                            program_type,
                        ),
                    )
                data_revision_id = conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '湖南', 2025, '物理类', '本科批', 'ACADEMIC-UNIT-TEST'
                    ) AS revision_id
                    """
                ).fetchone()["revision_id"]
                plan_rows = [
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": group,
                        "major_code": code,
                        "major_name": name,
                        "plan_program_type": program_type,
                        "tuition": tuition,
                        "major_note": (
                            "（中外合作办学）"
                            if program_type == "OTHER"
                            else "（实验班）"
                        ),
                        "data_revision_id": data_revision_id,
                    }
                    for group, code, name, program_type, tuition in (
                        ("（102）", "3", "电子信息工程", "NORMAL", 5000),
                        ("（203）", "3", "电子信息工程", "OTHER", 95000),
                        ("（203）", "8", "软件工程", "OTHER", 95000),
                    )
                ]
                resolutions = ensure_academic_unit_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text=(
                        "第八条 北京工业大学北京-都柏林国际学院是中外合作办学机构。\n"
                        "第十六条 北京工业大学北京-都柏林国际学院学费为每学年95000元。"
                    ),
                    unit_names=[unit_name],
                    plan_rows=plan_rows,
                    created_by="test",
                )
                proposal = resolutions[unit_name]
                self.assertEqual(proposal.status, "PROPOSED")
                self.assertEqual(
                    proposal.member_offerings,
                    (
                        {
                            "major_name": "电子信息工程",
                            "plan_program_type": "OTHER",
                        },
                        {
                            "major_name": "软件工程",
                            "plan_program_type": "OTHER",
                        },
                    ),
                )

                confirmed_id, _ = decide_academic_unit_resolution(
                    conn,
                    resolution_id=proposal.resolution_id,
                    action="CONFIRM",
                    member_offerings=[],
                    province="",
                    note="",
                    actor_id="governor",
                    idempotency_key="confirm-academic-unit",
                )
                current = load_current_academic_unit_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                )[unit_name]
                self.assertEqual(confirmed_id, current.resolution_id)
                self.assertEqual(current.status, "CONFIRMED")

                with self.assertRaisesRegex(
                    ValueError,
                    "ACADEMIC_UNIT_OFFERED_IN_PROVINCE",
                ):
                    decide_academic_unit_resolution(
                        conn,
                        resolution_id=confirmed_id,
                        action="NOT_OFFERED",
                        member_offerings=[],
                        province="湖南",
                        note="错误地尝试忽略仍投放的学院",
                        actor_id="governor",
                        idempotency_key="not-offered-hunan-invalid",
                    )
                conn.execute(
                    """
                    INSERT INTO enrollment_plan (
                        university_id, province, year, category, batch,
                        university_code, university_name,
                        major_group, major_code, major_name,
                        plan_count, tuition, plan_program_type
                    ) VALUES (
                        %s, '北京', 2025, '物理类', '本科批',
                        %s, '学院解析测试大学',
                        '（01）', '1', '农学',
                        1, 5000, 'NORMAL'
                    )
                    """,
                    (university_id, university_code),
                )
                beijing_data_revision_id = conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '北京', 2025, '物理类', '本科批',
                        'ACADEMIC-UNIT-BEIJING-TEST'
                    ) AS revision_id
                    """
                ).fetchone()["revision_id"]
                _, province = decide_academic_unit_resolution(
                    conn,
                    resolution_id=confirmed_id,
                    action="NOT_OFFERED",
                    member_offerings=[],
                    province="北京",
                    note="已核对当前招生计划",
                    actor_id="governor",
                    idempotency_key="not-offered-beijing-2025",
                )
                self.assertEqual(province, "北京")
                confirmations = (
                    load_academic_unit_not_offered_confirmations(
                        conn,
                        university_id=university_id,
                        application_year=2025,
                    )
                )
                self.assertIn(
                    (unit_name, "北京", beijing_data_revision_id),
                    confirmations,
                )

                invalidated = ensure_academic_unit_resolutions(
                    conn,
                    university_id=university_id,
                    application_year=2025,
                    source_revision_id=revision_id,
                    charter_text=(
                        "第八条 北京工业大学北京-都柏林国际学院"
                        "是中外合作办学机构。\n"
                        "第十六条 北京工业大学北京-都柏林国际学院"
                        "学费为每学年95000元。"
                    ),
                    unit_names=[unit_name],
                    plan_rows=[plan_rows[0]],
                    created_by="test",
                )[unit_name]
                self.assertEqual(invalidated.status, "UNRESOLVED")
                self.assertEqual(invalidated.member_offerings, ())
                self.assertEqual(invalidated.version, 3)
                superseded = conn.execute(
                    """
                    SELECT supersedes_resolution_id::text
                    FROM academic_unit_resolution
                    WHERE resolution_id = %s::uuid
                    """,
                    (invalidated.resolution_id,),
                ).fetchone()["supersedes_resolution_id"]
                self.assertEqual(superseded, confirmed_id)
            finally:
                conn.rollback()


if __name__ == "__main__":
    unittest.main()
