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

from charter_rule_coverage_store import persist_source_unit_extraction
from charter_rule_extraction import (
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    sha256_text,
    resolve_extraction_version,
)
from province_adapter import load_province_adapter
class ScriptedUnitModel:
    def __init__(self, response):
        self.response = response

    def extract_units(self, request):
        response = self.response(*request.units)
        return {"units": response}

    def prefilter_units(self, request):
        return {
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "route": "EXTRACT",
                    "confidence": 0.99,
                    "reason_code": "ELIGIBILITY_CONTENT",
                }
                for unit in request.units
            ]
        }


class SourceUnitPersistenceIntegrationTests(unittest.TestCase):
    def test_outcomes_candidates_and_coverage_are_persisted_atomically(
        self,
    ) -> None:
        dsn = os.environ.get("RULE_SOURCE_COVERAGE_TEST_DSN", "").strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第二条 特殊条件\n"
            "考生婚姻状况须符合特殊要求。\n"
            "第三条 艺术类招生\n"
            "凡报考学校艺术类专业的考生，需参加生源省艺术类专业联考及高考。\n"
            "第四条 体检提醒\n"
            "色盲、色弱谨慎填报的专业：农学、园艺。\n"
        )
        first_text = "第一条 外语要求\n英语专业限招英语语种考生。"
        second_text = "第二条 特殊条件\n考生婚姻状况须符合特殊要求。"
        third_text = (
            "第三条 艺术类招生\n"
            "凡报考学校艺术类专业的考生，需参加生源省艺术类专业联考及高考。"
        )
        advisory_text = (
            "第四条 体检提醒\n"
            "色盲、色弱谨慎填报的专业：农学、园艺。"
        )

        def structure_block(
            block_id: str,
            ordinal: int,
            value: str,
            article_label: str,
        ) -> dict:
            start = text.index(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "section_path": ["第一章 录取规则", article_label],
                "article_label": article_label,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": sha256_text(value),
                "locator": {},
            }

        parse_structure = {
            "schema_version": "parsed-structure-v1",
            "format": "HTML",
            "parser": {"name": "charter-html", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": sha256_text(text),
            "blocks": [
                {
                    "block_id": "pblk_heading",
                    "ordinal": 0,
                    "kind": "HEADING",
                    "role": "BODY",
                    "section_path": ["第一章 录取规则"],
                    "article_label": "",
                    "text": "第一章 录取规则",
                    "start_utf8": 0,
                    "end_utf8": len("第一章 录取规则".encode("utf-8")),
                    "text_sha256": sha256_text("第一章 录取规则"),
                    "locator": {},
                },
                structure_block(
                    "pblk_first_article",
                    1,
                    first_text,
                    "第一条 外语要求",
                ),
                structure_block(
                    "pblk_second_article",
                    2,
                    second_text,
                    "第二条 特殊条件",
                ),
                structure_block(
                    "pblk_third_article",
                    3,
                    third_text,
                    "第三条 艺术类招生",
                ),
                structure_block(
                    "pblk_advisory_article",
                    4,
                    advisory_text,
                    "第四条 体检提醒",
                ),
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }
        revision_id = str(uuid4())
        batch_id = str(uuid4())
        release_id = f"rel_t53_units_{uuid4().hex[:12]}"
        university_id = 0
        charter_id = ""

        def response(first, second, advisory):
            return [
                {
                    "unit_id": first.unit_id,
                    "disposition": "RULE",
                    "rules": [
                        {
                            "rule_key": "english-language-only",
                            "rule_type": "OTHER_HARD",
                            "scope_basis": "NAMED_MAJORS",
                            "major_names": ["英语"],
                            "required_profile_fields": ["foreign_language"],
                            "expression": {
                                "op": "NEQ",
                                "field": "foreign_language",
                                "value": "英语",
                            },
                            "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
                            "evidence": [
                                {
                                    "source_unit_id": first.unit_id,
                                    "quote": "英语专业限招英语语种考生。",
                                    "role": "SUPPORT",
                                    },
                                    {
                                        "source_unit_id": first.unit_id,
                                        "quote": "英语专业限招英语语种考生。",
                                        "role": "MAJOR_SCOPE",
                                }
                            ],
                        }
                    ],
                    "review_note": "明确限招英语语种。",
                },
                {
                    "unit_id": second.unit_id,
                    "disposition": "UNSUPPORTED",
                    "rules": [],
                    "review_note": "画像字段目录无法表达婚姻状况。",
                },
                {
                    "unit_id": advisory.unit_id,
                    "disposition": "ADVISORY",
                    "rules": [],
                    "advisories": [
                        {
                            "kind": "HEALTH",
                            "condition_text": "色盲、色弱",
                            "scope_basis": "NAMED_MAJORS",
                            "major_names": ["农学", "园艺"],
                            "audience_field": (
                                "physical_exam.color_vision"
                            ),
                            "audience_values": [
                                "COLOR_WEAK",
                                "COLOR_BLIND",
                            ],
                            "evidence": [
                                {
                                    "source_unit_id": advisory.unit_id,
                                    "quote": (
                                        "色盲、色弱谨慎填报的专业："
                                        "农学、园艺。"
                                    ),
                                    "role": "CONDITION",
                                },
                                {
                                    "source_unit_id": advisory.unit_id,
                                    "quote": (
                                        "色盲、色弱谨慎填报的专业："
                                        "农学、园艺。"
                                    ),
                                    "role": "MAJOR_SCOPE",
                                },
                            ],
                        }
                    ],
                    "review_note": "学校体检提醒。",
                },
            ]

        model = ScriptedUnitModel(response)
        result = resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            CharterRuleExtractionRequest(
                charter=ParsedCharter(
                    source_revision_id=revision_id,
                    title="来源单元持久化测试章程",
                    school_name="来源单元持久化测试大学",
                    school_id=f"t53-{uuid4().hex[:8]}",
                    university_id=1,
                    application_year=2025,
                    provinces=("湖南",),
                    categories=("历史类",),
                    batches=("本科批",),
                    text=text,
                    parse_structure=parse_structure,
                    parse_structure_sha256="e" * 64,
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
                    version="source-unit-v2",
                    prefilter_mode="SHADOW",
                    prompt_version="v4",
                    schema_key="m8_rule_extract_units_v3",
                    profile_fields={
                        "foreign_language": {
                            "value_type": "STRING",
                            "allowed_values": [],
                        },
                        "physical_exam.color_vision": {
                            "value_type": "STRING",
                            "allowed_values": [
                                "NORMAL",
                                "COLOR_WEAK",
                                "COLOR_BLIND",
                            ],
                        },
                    },
                ),
                rule_model=model,
                prefilter_model=model,
            )
        )
        self.assertTrue(result.succeeded)

        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                university_id = conn.execute(
                    "SELECT nextval('university_id_seq') AS id"
                ).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO university (id, school_id, name, province)
                    VALUES (%s, %s, '来源单元持久化测试大学', '湖南')
                    """,
                    (university_id, f"t53-{uuid4().hex[:12]}"),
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
                        '来源单元持久化测试章程', ARRAY['湖南'],
                        ARRAY['历史类'], ARRAY['本科批'],
                        clock_timestamp(), 'TEST', CURRENT_DATE,
                        'test://source-units', %s, 1, 'text/plain',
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
                        %s::uuid, %s, 'm8_rule_extract_units', 'v1',
                        'm8_rule_extract_units_v1', 'v1',
                        'test-model', 'test'
                    )
                    """,
                    (
                        batch_id,
                        result.source_snapshot_sha256,
                    ),
                )
                conn.commit()

            failed_result = copy.deepcopy(result)
            failed_result.candidates[0]["rule_template_id"] = (
                "rule_template_" + "f" * 24
            )
            with self.assertRaisesRegex(
                ValueError,
                "RULE_TEMPLATE_MISSING",
            ):
                persist_source_unit_extraction(
                    dsn,
                    batch_id=batch_id,
                    result=failed_result,
                )
            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                self.assertEqual(
                    conn.execute(
                        """
                        SELECT count(*) AS count
                        FROM rule_template
                        WHERE source_revision_id = %s::uuid
                        """,
                        (revision_id,),
                    ).fetchone()["count"],
                    0,
                )

            persist_source_unit_extraction(
                dsn,
                batch_id=batch_id,
                result=result,
                created_by="test",
            )

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                dispositions = conn.execute(
                    """
                    SELECT unit_id, disposition, failure_code,
                           attempt_count, split_depth
                    FROM rule_source_unit_disposition
                    WHERE batch_id = %s::uuid
                    ORDER BY unit_id
                    """,
                    (batch_id,),
                ).fetchall()
                persisted_rules = conn.execute(
                    """
                    SELECT normalized_rule
                    FROM rule_extraction_candidate
                    WHERE batch_id = %s::uuid
                    ORDER BY candidate_id
                    """,
                    (batch_id,),
                ).fetchall()
                coverage = conn.execute(
                    """
                    SELECT total_units, disposed_units, unresolved_units,
                           rule_units, advisory_units, out_of_v1_scope_units,
                           unsupported_units, candidate_count
                    FROM rule_extraction_coverage
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()
                advisories = conn.execute(
                    """
                    SELECT advisory_id::text, advisory_key, kind,
                           condition_text, message, severity, scope_basis,
                           major_names, audience_field, audience_values,
                           review_status, content_sha256
                    FROM eligibility_advisory
                    WHERE batch_id = %s::uuid
                    ORDER BY advisory_id
                    """,
                    (batch_id,),
                ).fetchall()
                advisory_evidence = conn.execute(
                    """
                    SELECT advisory_id::text, source_unit_id, quote,
                           evidence_role, ordinal
                    FROM eligibility_advisory_evidence
                    WHERE batch_id = %s::uuid
                    ORDER BY advisory_id, ordinal
                    """,
                    (batch_id,),
                ).fetchall()
                linked = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM rule_source_unit_candidate
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["count"]
                prefilter_observations = conn.execute(
                    """
                    SELECT unit_id, proposed_route, effective_route,
                           safe_skip_eligible, effective_reason,
                           clause_context_id,
                           clause_context_grouping_version,
                           clause_context_text_sha256,
                           observed_at
                    FROM rule_extraction_prefilter_observation
                    WHERE batch_id = %s::uuid
                    ORDER BY unit_id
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
                compilations = conn.execute(
                    """
                    SELECT scope_basis, compiled_scope_status,
                           source_major_names, compiled_offers
                    FROM rule_major_scope_compilation
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchall()
                evidence = conn.execute(
                    """
                    SELECT source_unit_id, quote, start_offset, end_offset,
                           quote_sha256, source_unit_sha256, evidence_role,
                           ordinal
                    FROM rule_evidence
                    WHERE batch_id = %s::uuid
                    ORDER BY ordinal
                    """,
                    (batch_id,),
                ).fetchall()
                source_unit_lineage = conn.execute(
                    """
                    SELECT structure_block_id,
                           parse_structure_sha256::text,
                           quality_policy_version
                    FROM rule_source_unit
                    WHERE batch_id = %s::uuid
                    ORDER BY ordinal
                    """,
                    (batch_id,),
                ).fetchall()
                semantic_groups = conn.execute(
                    """
                    SELECT semantic_rule_id, semantic_identity_sha256,
                           semantic_identity_version,
                           representative_candidate_id::text,
                           representative_rule_template_id,
                           merged_candidate_count, merged_evidence_count,
                           source_priority,
                           canonical_expression,
                           canonical_major_scope
                    FROM rule_extraction_semantic_rule
                    WHERE batch_id = %s::uuid
                    ORDER BY semantic_rule_id
                    """,
                    (batch_id,),
                ).fetchall()
                semantic_members = conn.execute(
                    """
                    SELECT semantic_rule_id, candidate_id::text,
                           source_priority, ordinal
                    FROM rule_extraction_semantic_member
                    WHERE batch_id = %s::uuid
                    ORDER BY semantic_rule_id, ordinal
                    """,
                    (batch_id,),
                ).fetchall()

            self.assertEqual(len(dispositions), 4)
            self.assertEqual(
                len(prefilter_observations),
                len(result.prefilter_observations),
            )
            self.assertTrue(
                all(
                    row["effective_route"] == "EXTRACT"
                    for row in prefilter_observations
                )
            )
            self.assertTrue(
                all(
                    row["clause_context_id"] == ""
                    and row["clause_context_grouping_version"] == ""
                    and row["clause_context_text_sha256"] is None
                    for row in prefilter_observations
                )
            )
            self.assertTrue(
                all(
                    row["observed_at"] is not None
                    for row in prefilter_observations
                )
            )
            self.assertTrue(persisted_rules)
            self.assertTrue(
                all(
                    set(row["normalized_rule"].get("scope") or {})
                    <= {"university_id", "application_year"}
                    for row in persisted_rules
                    if isinstance(row["normalized_rule"], dict)
                )
            )
            self.assertEqual(
                {row["disposition"] for row in dispositions},
                {"RULE", "ADVISORY", "OUT_OF_V1_SCOPE", "UNSUPPORTED"},
            )
            unsupported = next(
                row
                for row in dispositions
                if row["disposition"] == "UNSUPPORTED"
            )
            self.assertEqual(
                unsupported["failure_code"],
                "RULE_MODEL_UNSUPPORTED",
            )
            self.assertEqual(unsupported["attempt_count"], 1)
            self.assertEqual(unsupported["split_depth"], 0)
            self.assertEqual(
                coverage,
                {
                    "total_units": 4,
                    "disposed_units": 4,
                    "unresolved_units": 0,
                    "rule_units": 1,
                    "advisory_units": 1,
                    "out_of_v1_scope_units": 1,
                    "unsupported_units": 1,
                    "candidate_count": 2,
                },
            )
            self.assertEqual(len(advisories), 1)
            self.assertEqual(advisories[0]["kind"], "HEALTH")
            self.assertEqual(
                advisories[0]["condition_text"],
                "色盲、色弱",
            )
            self.assertEqual(
                advisories[0]["message"],
                "色盲、色弱考生请谨慎填报。",
            )
            self.assertEqual(advisories[0]["severity"], "CAUTION")
            self.assertEqual(
                advisories[0]["major_names"],
                ["农学", "园艺"],
            )
            self.assertEqual(advisories[0]["review_status"], "PENDING")
            self.assertEqual(len(advisory_evidence), 2)
            self.assertEqual(
                {
                    row["evidence_role"]
                    for row in advisory_evidence
                },
                {"CONDITION", "MAJOR_SCOPE"},
            )
            self.assertEqual(linked, 2)
            self.assertEqual(
                contract_version,
                "SOURCE_UNIT_COVERAGE_V1",
            )
            self.assertEqual(len(compilations), 1)
            self.assertEqual(compilations[0]["scope_basis"], "NAMED_MAJORS")
            self.assertEqual(
                compilations[0]["compiled_scope_status"],
                "COMPILED",
            )
            self.assertEqual(compilations[0]["source_major_names"], ["英语"])
            self.assertEqual(
                [
                    (
                        offer["major_group"],
                        offer["major_code"],
                        offer["major_name"],
                    )
                    for offer in compilations[0]["compiled_offers"]
                ],
                [("（01）", "11", "英语")],
            )
            self.assertEqual(len(evidence), 2)
            self.assertEqual(len(semantic_groups), 1)
            self.assertEqual(
                semantic_groups[0]["semantic_identity_version"],
                "semantic-rules-v2",
            )
            self.assertEqual(
                semantic_groups[0]["merged_candidate_count"],
                1,
            )
            self.assertEqual(
                semantic_groups[0]["merged_evidence_count"],
                2,
            )
            self.assertEqual(
                semantic_groups[0]["source_priority"],
                1,
            )
            self.assertEqual(
                semantic_groups[0]["canonical_major_scope"][
                    "scope_basis"
                ],
                "NAMED_MAJORS",
            )
            self.assertEqual(len(semantic_members), 1)
            self.assertEqual(
                semantic_members[0]["candidate_id"],
                semantic_groups[0]["representative_candidate_id"],
            )
            support_evidence = next(
                row for row in evidence if row["evidence_role"] == "SUPPORT"
            )
            self.assertEqual(
                support_evidence["source_unit_id"],
                result.source_units.units[0].unit_id,
            )
            self.assertEqual(
                support_evidence["quote"],
                "英语专业限招英语语种考生。",
            )
            self.assertEqual(support_evidence["start_offset"], 9)
            self.assertEqual(support_evidence["end_offset"], 22)
            self.assertEqual(
                support_evidence["quote_sha256"],
                sha256_text("英语专业限招英语语种考生。"),
            )
            self.assertEqual(
                support_evidence["source_unit_sha256"],
                result.source_units.units[0].text_sha256,
            )
            self.assertEqual(support_evidence["ordinal"], 0)

            with psycopg.connect(dsn, row_factory=dict_row) as conn:
                conn.execute(
                    """
                    INSERT INTO rule_evidence (
                        batch_id, candidate_id, evidence_id, source_unit_id,
                        quote, start_offset, end_offset, quote_sha256,
                        source_unit_sha256, evidence_role, ordinal
                    )
                    SELECT batch_id, candidate_id, evidence_id, source_unit_id,
                           quote, start_offset, end_offset, quote_sha256,
                           source_unit_sha256, evidence_role, ordinal
                    FROM rule_evidence
                    WHERE batch_id = %s::uuid
                    ON CONFLICT (batch_id, candidate_id, ordinal) DO NOTHING
                    """,
                    (batch_id,),
                )
                duplicate_count = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM rule_evidence
                    WHERE batch_id = %s::uuid
                    """,
                    (batch_id,),
                ).fetchone()["count"]
                self.assertEqual(duplicate_count, 2)
                with self.assertRaises(psycopg.errors.CheckViolation):
                    conn.execute(
                        """
                        UPDATE rule_evidence
                        SET quote = '篡改证据'
                        WHERE batch_id = %s::uuid
                        """,
                        (batch_id,),
                    )
            self.assertEqual(
                source_unit_lineage,
                [
                    {
                        "structure_block_id": "pblk_first_article",
                        "parse_structure_sha256": "e" * 64,
                        "quality_policy_version": "charter-parse-quality-v1",
                    },
                    {
                        "structure_block_id": "pblk_second_article",
                        "parse_structure_sha256": "e" * 64,
                        "quality_policy_version": "charter-parse-quality-v1",
                    },
                    {
                        "structure_block_id": "pblk_third_article",
                        "parse_structure_sha256": "e" * 64,
                        "quality_policy_version": "charter-parse-quality-v1",
                    },
                    {
                        "structure_block_id": "pblk_advisory_article",
                        "parse_structure_sha256": "e" * 64,
                        "quality_policy_version": "charter-parse-quality-v1",
                    },
                ],
            )
        finally:
            if university_id:
                with psycopg.connect(dsn) as conn:
                    conn.execute(
                        "DELETE FROM rule_extraction_batch WHERE batch_id = %s::uuid",
                        (batch_id,),
                    )
                    for rule_template in result.rule_templates:
                        conn.execute(
                            """
                            DELETE FROM rule_template
                            WHERE template_id = %s
                            """,
                            (rule_template["template_id"],),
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
