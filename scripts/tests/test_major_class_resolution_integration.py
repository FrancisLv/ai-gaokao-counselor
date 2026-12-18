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

from major_class_resolution_store import (  # noqa: E402
    ensure_major_class_resolutions,
)


class MajorClassResolutionIntegrationTests(unittest.TestCase):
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
                )["材料类"]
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


if __name__ == "__main__":
    unittest.main()
