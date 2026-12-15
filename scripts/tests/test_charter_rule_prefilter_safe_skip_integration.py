from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_coverage_store import (  # noqa: E402
    persist_source_unit_extraction,
)
from charter_rule_extraction import (  # noqa: E402
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
)
from charter_rule_prefilter import (  # noqa: E402
    PREFILTER_MODE_ENABLED,
    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION,
    persist_prefilter_attestation,
)
from charter_rule_extraction_rollout import (  # noqa: E402
    persist_eval_attestation,
    persist_shadow_attestation,
)


class SafeSkipPrefilter:
    def prefilter_units(self, request):
        return {
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "route": "SAFE_SKIP",
                    "confidence": 0.99,
                    "reason_code": "NO_ELIGIBILITY_CONTENT",
                }
                for unit in request.units
            ]
        }


class NeverCalledMainModel:
    def extract_units(self, request):
        raise AssertionError(
            f"main model should not be called: {request.units}"
        )


class PrefilterSafeSkipPersistenceIntegrationTests(
    unittest.TestCase
):
    def test_safe_skip_persists_traceable_not_relevant(self) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")

        revision_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel_prefilter_persist_{uuid4().hex[:10]}"
        policy_version = "policy-prefilter-enabled"
        source_text = "第一条 学校地址\n学校地址位于长沙市。"
        request = CharterRuleExtractionRequest(
            charter=ParsedCharter(
                source_revision_id=revision_id,
                title="预筛安全跳过持久化测试大学2025年招生章程",
                school_name="预筛安全跳过持久化测试大学",
                school_id="prefilter-skip-test",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类",),
                batches=("本科批",),
                text=source_text,
            ),
            plan=EnrollmentPlanSnapshot(rows=()),
            policy=CharterRuleExtractionPolicy(
                version="source-unit-v3",
                extraction_skill="只抽取资格规则。",
                prefilter_mode=PREFILTER_MODE_ENABLED,
                prefilter_attestation_id="pending",
            ),
            rule_model=NeverCalledMainModel(),
            prefilter_model=SafeSkipPrefilter(),
        )
        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)
        self.assertTrue(result.succeeded)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "NOT_RELEVANT",
        )
        self.assertEqual(
            result.unit_outcomes[0].disposition_source,
            PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
        )

        evidence_release_id = (
            f"rel_prefilter_evidence_{uuid4().hex[:10]}"
        )
        evidence_batch_id = str(uuid4())
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                """,
                (evidence_release_id, "1" * 64),
            )
            conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    batch_id, release_id, source_snapshot_sha256,
                    status, prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by, completed_at
                ) VALUES (
                    %s::uuid, %s, %s, 'REVIEW_READY',
                    'm8_rule_extract_units', 'v5',
                    'm8_rule_extract_units_v4', 'v1',
                    'deepseek-v4-pro', 'prefilter-test', NOW()
                )
                """,
                (
                    evidence_batch_id,
                    evidence_release_id,
                    result.source_snapshot_sha256,
                ),
            )
            conn.commit()
        eval_attestation = persist_eval_attestation(
            dsn,
            report={
                "dataset_version": "prefilter-safe-skip-test",
                "dataset_sha256": "1" * 64,
                "owner_status": "SIGNED_OFF",
                "gate_status": "PASS",
                "quality_mode": "REAL_MODEL",
                "authoritative_quality": True,
                "model_identity": {
                    "model_route": "deepseek-v4-pro",
                    "release_id": evidence_release_id,
                },
                "partition_case_counts": {
                    "DEBUG": 1,
                    "HOLDOUT": 1,
                },
                "metrics": {
                    "high_risk_recall": 1.0,
                    "unsafe_scope_expansion_count": 0,
                    "unlocatable_evidence_count": 0,
                    "unresolved_unit_count": 0,
                },
                "critical_failed_case_ids": [],
                "rollback_drill_status": "PASS",
                "dataset_identity": {
                    "prompt_version": "v5",
                    "schema_version": "v1",
                    "unitization_version": "source-units-v5",
                    "hard_cue_inventory_version": "hard-cues-v4",
                },
                "prefilter_identity": {
                    "prompt_version": (
                        RULE_PREFILTER_PROMPT_VERSION
                    ),
                    "schema_version": (
                        RULE_PREFILTER_SCHEMA_VERSION
                    ),
                    "route_version": (
                        RULE_PREFILTER_ROUTE_VERSION
                    ),
                },
                "prefilter": {
                    "proposed_safe_skip_count": 1,
                    "false_safe_skip_count": 0,
                    "missed_rule_count": 0,
                    "missed_evidence_count": 0,
                    "zero_miss": True,
                    "shadow_consistent": True,
                },
            },
            persisted_by="prefilter-persistence-test",
        )
        shadow_attestation = persist_shadow_attestation(
            dsn,
            batch_id=evidence_batch_id,
            report={
                "diff_sha256": "9" * 64,
                "source_snapshot_sha256": (
                    result.source_snapshot_sha256
                ),
                "model_mode": "GOVERNED_MODEL",
            },
            reviewed_by="prefilter-persistence-test",
            review_status="PASS",
            real_batch=True,
        )
        attestation = persist_prefilter_attestation(
            dsn,
            eval_attestation_id=eval_attestation[
                "eval_attestation_id"
            ],
            shadow_review_id=shadow_attestation[
                "shadow_review_id"
            ],
            verified_by="prefilter-persistence-test",
        )
        attestation_id = attestation["attestation_id"]
        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            replace(
                request,
                policy=replace(
                    request.policy,
                    prefilter_attestation_id=attestation_id,
                ),
            )
        )

        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            university_id = conn.execute(
                "SELECT nextval('university_id_seq') AS id"
            ).fetchone()["id"]
            conn.execute(
                """
                INSERT INTO university (id, school_id, name, province)
                VALUES (%s, %s, '预筛安全跳过持久化测试大学', '湖南')
                """,
                (university_id, f"pf-{uuid4().hex[:10]}"),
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
                    '预筛安全跳过持久化测试章程', ARRAY['湖南'],
                    ARRAY['物理类'], ARRAY['本科批'],
                    clock_timestamp(), 'TEST', CURRENT_DATE,
                    'test://prefilter-safe-skip', %s, 1, 'text/plain',
                    'SOURCE_DECLARED', 'REVIEW_READY', 'test'
                )
                """,
                (
                    revision_id,
                    charter_id,
                    university_id,
                    f"school-{uuid4().hex[:8]}",
                    "2" * 64,
                ),
            )
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', '{}'::jsonb, %s)
                """,
                (release_id, "3" * 64),
            )
            conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    batch_id, release_id, source_snapshot_sha256,
                    prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by, rollout_policy_version
                ) VALUES (
                    %s::uuid, %s, %s, 'm8_rule_extract_units', 'v5',
                    'm8_rule_extract_units_v4', 'v1',
                    'deepseek-v4-pro', 'test', %s
                )
                """,
                (
                    batch_id,
                    release_id,
                    result.source_snapshot_sha256,
                    policy_version,
                ),
            )
            conn.commit()

        persist_source_unit_extraction(
            dsn,
            batch_id=batch_id,
            result=result,
            created_by="test",
        )

        with psycopg.connect(
            dsn,
            row_factory=dict_row,
        ) as conn:
            disposition = conn.execute(
                """
                SELECT disposition, disposition_source, rationale
                FROM rule_source_unit_disposition
                WHERE batch_id = %s::uuid
                """,
                (batch_id,),
            ).fetchone()
            observation = conn.execute(
                """
                SELECT prefilter_policy_version, prefilter_mode,
                       prefilter_version, prefilter_attestation_id,
                       proposed_route, effective_route, confidence,
                       reason_code, safe_skip_eligible
                FROM rule_extraction_prefilter_observation
                WHERE batch_id = %s::uuid
                """,
                (batch_id,),
            ).fetchone()
            candidate_count = conn.execute(
                """
                SELECT count(*) AS count
                FROM rule_extraction_candidate
                WHERE batch_id = %s::uuid
                """,
                (batch_id,),
            ).fetchone()["count"]

        self.assertEqual(disposition["disposition"], "NOT_RELEVANT")
        self.assertEqual(
            disposition["disposition_source"],
            PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
        )
        self.assertIn("预筛安全跳过", disposition["rationale"])
        self.assertEqual(
            observation["prefilter_policy_version"],
            policy_version,
        )
        self.assertEqual(observation["prefilter_mode"], "ENABLED")
        self.assertEqual(
            observation["prefilter_attestation_id"],
            attestation_id,
        )
        self.assertEqual(observation["proposed_route"], "SAFE_SKIP")
        self.assertEqual(observation["effective_route"], "SAFE_SKIP")
        self.assertTrue(observation["safe_skip_eligible"])
        self.assertEqual(candidate_count, 0)


if __name__ == "__main__":
    unittest.main()
