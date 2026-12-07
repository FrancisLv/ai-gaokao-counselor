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

from charter_rule_coverage_store import persist_rule_source_coverage
from charter_rule_source_units import (
    enumerate_rule_source_units,
    inventory_hard_cues,
    sha256_text,
)


class CharterRuleCoverageStoreIntegrationTests(unittest.TestCase):
    def test_persists_units_dispositions_and_zero_candidate_summary(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第二条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
        )
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        candidate_id = str(uuid4())
        release_id = f"rel_t52_coverage_{uuid4().hex[:12]}"
        doc_id = f"charter:{revision_id}"
        unit_set = enumerate_rule_source_units(
            revision_id=revision_id,
            text=text,
        )
        inventory = inventory_hard_cues(unit_set.units)
        source_text = unit_set.units[0].text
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
                    VALUES (%s, %s, '覆盖账本测试大学', '湖南')
                    """,
                    (university_id, f"t52cov-{uuid4().hex[:12]}"),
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
                        '覆盖账本测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://coverage', %s, 1, 'text/plain',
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
                        batch_id, release_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by
                    ) VALUES (
                        %s::uuid, %s, %s, 'test', 'v1', 'test', 'v1',
                        'test-model', 'test'
                    )
                    """,
                    (batch_id, release_id, "c" * 64),
                )
                conn.execute(
                    """
                    INSERT INTO rule_extraction_candidate (
                        candidate_id, batch_id, doc_id, chunk_id,
                        source_section, source_text, source_sha256,
                        clause_classification, compile_status
                    ) VALUES (
                        %s::uuid, %s::uuid, %s, 'chunk-1',
                        %s, %s, %s, 'HARD_REQUIREMENT', 'VALID'
                    )
                    """,
                    (
                        candidate_id,
                        batch_id,
                        doc_id,
                        unit_set.units[0].source_section,
                        source_text,
                        sha256_text(source_text),
                    ),
                )
                conn.commit()

            persist_rule_source_coverage(
                dsn,
                batch_id=batch_id,
                unit_set=unit_set,
                cue_inventory=inventory,
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                coverage = conn.execute(
                    """
                    SELECT *
                    FROM rule_extraction_coverage
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                units = conn.execute(
                    """
                    SELECT unit.unit_id, COALESCE(disposition.disposition, '')
                               AS disposition,
                           COALESCE(mapped.candidate_ids, ARRAY[]::text[])
                               AS candidate_ids
                    FROM rule_source_unit unit
                    LEFT JOIN rule_source_unit_disposition disposition
                      ON disposition.batch_id = unit.batch_id
                     AND disposition.unit_id = unit.unit_id
                    LEFT JOIN LATERAL (
                        SELECT array_agg(candidate_id::text) AS candidate_ids
                        FROM rule_source_unit_candidate candidate
                        WHERE candidate.batch_id = unit.batch_id
                          AND candidate.unit_id = unit.unit_id
                    ) mapped ON TRUE
                    WHERE unit.batch_id = %s::uuid
                    ORDER BY unit.ordinal
                    """,
                    (batch_id,),
                ).fetchall()
                contract_version = conn.execute(
                    """
                    SELECT extraction_contract_version
                    FROM rule_extraction_batch
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["extraction_contract_version"]

            self.assertEqual(coverage["total_units"], 2)
            self.assertEqual(coverage["hard_cue_units"], 1)
            self.assertEqual(coverage["disposed_units"], 1)
            self.assertEqual(coverage["unresolved_units"], 1)
            self.assertEqual(coverage["unresolved_zero_candidate_units"], 1)
            self.assertEqual(coverage["rule_units"], 1)
            self.assertEqual(
                [unit["disposition"] for unit in units],
                ["RULE", ""],
            )
            self.assertEqual(units[0]["candidate_ids"], [candidate_id])
            self.assertEqual(
                contract_version,
                "SOURCE_UNIT_COVERAGE_V1",
            )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        "DELETE FROM rule_extraction_batch WHERE batch_id = %s::uuid",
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
                            "DELETE FROM charter_revision WHERE revision_id = %s::uuid",
                            (revision_id,),
                        )
                        conn.execute(
                            "DELETE FROM charter_identity WHERE charter_id = %s::uuid",
                            (charter_id,),
                        )
                    conn.execute(
                        "DELETE FROM university WHERE id = %s",
                        (university_id,),
                    )


if __name__ == "__main__":
    unittest.main()
