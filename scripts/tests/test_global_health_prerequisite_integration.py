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

from charter_rule_coverage_store import persist_source_unit_extraction
from charter_rule_extraction import (
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
)
from shared_policy_catalog import load_shared_policy_catalog_from_asset
from seed_shared_policy_asset import (
    build_policy_draft,
    load_asset,
    seed_policy,
)


class FailingSourceUnitModel:
    def extract_units(self, request):
        raise AssertionError(
            "完整严重疾病条款应由确定性代码直接形成全局健康前置条款。"
        )


class GlobalHealthPrerequisitePersistenceIntegrationTests(
    unittest.TestCase,
):
    def test_exact_global_health_prerequisite_is_persisted_outside_rules(
        self,
    ) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")

        asset_path = (
            Path(__file__).resolve().parents[2]
            / "data"
            / "policies"
            / "national-physical-exam-guidance-2003.json"
        )
        catalog = load_shared_policy_catalog_from_asset(asset_path)
        draft = build_policy_draft(load_asset(asset_path))
        seed_policy(
            dsn,
            draft,
            activate=True,
            reviewed_by="integration-test",
        )

        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
        )
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        university_id = 0
        charter_id = ""

        result = resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            CharterRuleExtractionRequest(
                charter=ParsedCharter(
                    source_revision_id=revision_id,
                    title="全局健康前置持久化测试章程",
                    school_name="全局健康前置测试大学",
                    school_id=f"ghp-{uuid4().hex[:8]}",
                    university_id=1,
                    application_year=2025,
                    provinces=("湖南",),
                    categories=("物理类",),
                    batches=("本科批",),
                    text=text,
                ),
                plan=EnrollmentPlanSnapshot(
                    rows=(),
                ),
                policy=CharterRuleExtractionPolicy(
                    version="source-unit-v2",
                    prompt_version="v4",
                    schema_key="m8_rule_extract_units_v3",
                ),
                rule_model=FailingSourceUnitModel(),
                shared_policy_catalog=catalog,
            )
        )
        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "GLOBAL_HEALTH_PREREQUISITE",
        )

        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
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
                        f"ghp-{uuid4().hex[:12]}",
                        f"全局健康前置测试大学-{uuid4().hex[:6]}",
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
                        '全局健康前置持久化测试章程', ARRAY['湖南'],
                        ARRAY['物理类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://global-health-prerequisite', %s, 1,
                        'text/plain', 'SOURCE_DECLARED', 'REVIEW_READY',
                        'integration-test'
                    )
                    """,
                    (
                        revision_id,
                        charter_id,
                        university_id,
                        f"ghp-school-{uuid4().hex[:8]}",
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
                    INSERT INTO rule_extraction_batch (
                        batch_id, source_snapshot_sha256,
                        prompt_template_key, prompt_template_version,
                        response_schema_key, response_schema_version,
                        model_id, created_by
                    ) VALUES (
                        %s::uuid, %s, 'm8_rule_extract_units', 'v4',
                        'm8_rule_extract_units_v3', 'v1', 'test-model',
                        'integration-test'
                    )
                    """,
                    (
                        batch_id,
                        result.source_snapshot_sha256,
                    ),
                )
                conn.commit()

            persist_source_unit_extraction(
                dsn,
                batch_id=batch_id,
                result=result,
                created_by="integration-test",
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                disposition = conn.execute(
                    """
                    SELECT disposition
                    FROM rule_source_unit_disposition
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["disposition"]
                candidate_count = conn.execute(
                    """
                    SELECT count(*)::int AS count
                    FROM rule_extraction_candidate
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["count"]
                prerequisite = conn.execute(
                    """
                    SELECT prerequisite_key, source_text,
                           policy_identity_id, policy_revision_id,
                           policy_clause_id, revision_sha256,
                           clause_sha256, review_status,
                           reviewed_by
                    FROM global_health_prerequisite
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                clause_path = conn.execute(
                    """
                    SELECT clause_path
                    FROM shared_policy_clause
                    WHERE policy_clause_id = %s
                    """,
                    (prerequisite["policy_clause_id"],),
                ).fetchone()["clause_path"]
                evidence = conn.execute(
                    """
                    SELECT quote, evidence_role
                    FROM global_health_prerequisite_evidence
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                coverage = conn.execute(
                    """
                    SELECT disposed_units,
                           global_health_prerequisite_units,
                           rule_units, unsupported_units
                    FROM rule_extraction_coverage
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()

            self.assertEqual(
                disposition,
                "GLOBAL_HEALTH_PREREQUISITE",
            )
            self.assertEqual(candidate_count, 0)
            self.assertEqual(
                prerequisite["policy_identity_id"],
                "national_physical_exam_guidance_2003",
            )
            self.assertEqual(
                prerequisite["policy_revision_id"],
                draft.revision_id,
            )
            self.assertEqual(clause_path, "article-1/item-1")
            self.assertEqual(
                prerequisite["review_status"],
                "VERIFIED",
            )
            self.assertEqual(
                prerequisite["reviewed_by"],
                "deterministic-policy-match",
            )
            self.assertEqual(len(prerequisite["revision_sha256"]), 64)
            self.assertEqual(len(prerequisite["clause_sha256"]), 64)
            self.assertEqual(evidence["quote"], text.strip())
            self.assertEqual(evidence["evidence_role"], "SOURCE_UNIT")
            self.assertEqual(
                coverage,
                {
                    "disposed_units": 1,
                    "global_health_prerequisite_units": 1,
                    "rule_units": 0,
                    "unsupported_units": 0,
                },
            )
        finally:
            with psycopg.connect(dsn, autocommit=True) as conn:
                if batch_id:
                    conn.execute(
                        "DELETE FROM rule_extraction_batch WHERE batch_id = %s::uuid",
                        (batch_id,),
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
                if revision_id:
                    conn.execute(
                        """
                        DELETE FROM charter_revision
                        WHERE revision_id = %s::uuid
                        """,
                        (revision_id,),
                    )
                if charter_id:
                    conn.execute(
                        """
                        DELETE FROM charter_identity
                        WHERE charter_id = %s::uuid
                        """,
                        (charter_id,),
                    )
                if university_id:
                    conn.execute(
                        "DELETE FROM university WHERE id = %s",
                        (university_id,),
                    )


if __name__ == "__main__":
    unittest.main()
