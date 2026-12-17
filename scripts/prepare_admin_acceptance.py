"""Prepare an isolated database for the internal rule-review acceptance flow."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parents[1]
RELEASE_ID = "rel_admin_acceptance_2025"
USER_INVITE = "USER-ACCEPTANCE-2026"
MIGRATIONS = (
    "00_schema.sql",
    "07_policy_chunk_trgm.sql",
    "08_release_and_run_foundation.sql",
    "09_profile_run_lifecycle.sql",
    "11_algorithm_preview_results.sql",
    "13_release_data_dimensions.sql",
    "15_policy_retrieval_release_scope.sql",
    "21_eligibility_rules.sql",
    "22_rule_lifecycle.sql",
    "23_rule_expression_contract.sql",
    "24_eligibility_profile_fields.sql",
    "25_rule_coverage_contract.sql",
    "26_release_bound_profile_fields.sql",
    "49_account_authentication.sql",
    "45_wishlist_draft_versions.sql",
    "56_eligibility_backfill_and_rule_extraction.sql",
    "57_rule_extraction_candidate_promotion.sql",
    "58_admin_rule_roles.sql",
    "59_rule_review_plan.sql",
    "60_charter_import.sql",
    "61_enrollment_plan_renamed_university_backfill.sql",
    "62_rule_candidate_revisions.sql",
    "63_ensure_wishlist_draft_risk.sql",
    "64_rule_scope_major_codes_and_omission_audit.sql",
    "65_rule_candidate_manual_review.sql",
    "66_rule_review_audit_lane.sql",
    "67_color_discrimination_profile_field.sql",
    "68_cross_province_rule_templates.sql",
    "69_rule_audit_disposition.sql",
    "70_data_governance_audit_role.sql",
    "71_province_adapter_binding_provenance.sql",
    "72_rule_binding_exception_cluster.sql",
    "73_binding_exception_resolution.sql",
    "74_employee_identity_realm.sql",
    "75_rule_scope_verification.sql",
    "76_rule_extraction_review_v2.sql",
    "77_skill_sequential_restriction_dependencies.sql",
    "78_skill_tighten_prior_scope_inheritance.sql",
    "79_skill_defer_derived_category_binding.sql",
    "80_skill_special_plan_scope_fail_closed.sql",
    "81_rule_template_projection.sql",
    "82_rule_binding_sampling.sql",
    "83_rule_binding_alias_suggestions.sql",
    "84_charter_rule_sets.sql",
    "85_allow_all_major_rule_templates.sql",
    "86_rule_binding_not_applicable.sql",
    "87_charter_rule_set_view_confirmation.sql",
    "88_rule_source_unit_coverage.sql",
    "89_rule_source_unit_extraction_outcomes.sql",
    "90_rule_source_unit_structure_lineage.sql",
    "91_rule_evidence_and_review_validity.sql",
    "92_rule_major_scope_compilation.sql",
    "93_rule_semantic_dedup.sql",
    "94_rule_unit_feedback_reextraction.sql",
    "95_charter_rule_set_approval_attestation.sql",
    "96_charter_rule_extraction_rollout_policy.sql",
    "97_charter_rule_extraction_attestations.sql",
    "98_rule_canonical_source_scope.sql",
    "99_rule_high_risk_review.sql",
    "100_rule_execution_snapshot.sql",
    "101_rule_province_activation_manifest.sql",
    "102_rule_worker_lease.sql",
    "103_manual_rule_exclusions.sql",
    "104_enrollment_plan_program_type.sql",
    "105_unsupported_special_plan_binding.sql",
    "106_drawing_foundation_profile_field.sql",
    "107_out_of_v1_scope_disposition.sql",
    "108_eligibility_advisory.sql",
    "109_eligibility_advisory_publication.sql",
    "110_shared_policy_reference.sql",
    "111_shared_policy_immutability.sql",
    "112_policy_scoped_advisory.sql",
    "113_advisory_resolution_closed_loop.sql",
    "114_llm_transport_error_detail.sql",
    "115_reviewable_rule_semantic_groups.sql",
    "116_ignore_eligibility_advisory.sql",
    "117_canonical_major_name_semantic_v3.sql",
    "118_major_class_resolution.sql",
    "119_rule_extraction_batch_checkpoints.sql",
    "120_rule_extraction_batch_progress.sql",
    "121_rule_extraction_batch_concurrency.sql",
    "122_rule_extraction_concurrency_acceptance.sql",
    "123_rule_extraction_prefilter.sql",
    "124_rule_extraction_prefilter_activation.sql",
    "125_rule_extraction_policy_identity_and_prefilter_evidence.sql",
    "126_skill_visual_condition_disambiguation_draft.sql",
    "127_advisory_language_kind.sql",
    "128_release_copyable_admission_snapshots.sql",
    "129_advisory_reextraction_feedback.sql",
    "130_current_admission_data.sql",
    "131_decouple_plan_revisions_and_rule_releases.sql",
)

# The curated list above predates several LLM tables required by later
# migrations. Build the acceptance schema from the same ordered migration set
# used by deployment so this script cannot silently miss a dependency.
MIGRATIONS = tuple(
    path.name
    for path in sorted(
        (ROOT / "migrations").glob("*.sql"),
        key=lambda path: (int(path.name.split("_", 1)[0]), path.name),
    )
    if path.name == "00_schema.sql"
    or int(path.name.split("_", 1)[0]) >= 7
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--reset-schema", action="store_true")
    return parser.parse_args()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def candidate(
    *,
    source_section: str,
    source_text: str,
    classification: str,
    rule: dict | None,
) -> tuple:
    return (
        "doc_admin_acceptance",
        None,
        source_section,
        source_text,
        sha256(source_text),
        classification,
        Jsonb(rule) if rule is not None else None,
        "PENDING",
        "",
    )


def main() -> None:
    args = parse_args()
    with psycopg.connect(args.dsn, autocommit=False) as conn:
        database = conn.execute("SELECT current_database()").fetchone()[0]
        if not any(token in database.lower() for token in ("test", "acceptance")):
            raise SystemExit(f"拒绝准备非测试/验收数据库: {database}")
        if args.reset_schema:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
        for filename in MIGRATIONS:
            conn.execute(
                (ROOT / "migrations" / filename).read_text(encoding="utf-8")
            )

        conn.execute(
            """
            INSERT INTO release (
                release_id, status, manifest, manifest_sha256
            ) VALUES (%s, 'STAGING', %s, %s)
            ON CONFLICT (release_id) DO UPDATE
            SET status = 'STAGING', manifest = EXCLUDED.manifest
            """,
            (
                RELEASE_ID,
                Jsonb({"purpose": "admin acceptance"}),
                sha256("admin-acceptance-release"),
            ),
        )
        conn.execute(
            """
            INSERT INTO university (
                id, school_id, name, province
            ) VALUES (
                1001, '31', '验收测试大学', '湖南'
            )
            ON CONFLICT (id) DO UPDATE
            SET school_id = EXCLUDED.school_id,
                name = EXCLUDED.name,
                province = EXCLUDED.province
            """
        )
        for plan_id, category, major_group, major_code, major_name in (
            (1001001, "物理类", "01", "080901", "计算机科学与技术"),
            (1001002, "历史类", "02", "050201", "英语"),
        ):
            conn.execute(
                """
                INSERT INTO enrollment_plan (
                    id, university_id, province, year, category, batch,
                    university_code, university_name, major_group,
                    major_code, major_name, plan_count
                ) VALUES (
                    %s, 1001, '湖南', 2025, %s, '本科批',
                    '31', '验收测试大学', %s, %s, %s, 10
                )
                """,
                (
                    plan_id,
                    category,
                    major_group,
                    major_code,
                    major_name,
                ),
            )
        for category in ("物理类", "历史类"):
            conn.execute(
                """
                SELECT ensure_admission_data_revision(
                    '湖南', 2025, %s, '本科批',
                    'ADMIN_ACCEPTANCE'
                )
                """,
                (category,),
            )
        snapshot = sha256("admin-acceptance-source-snapshot")
        batch_id = conn.execute(
            """
            INSERT INTO rule_extraction_batch (
                source_snapshot_sha256, status,
                prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version,
                model_id, created_by, completed_at
            ) VALUES (
                %s, 'REVIEW_READY',
                'm8_rule_extract', 'v1',
                'm8_rule_extract_v1', 'v1',
                'deepseek-v4-pro', 'acceptance-seed', NOW()
            )
            RETURNING batch_id
            """,
            (snapshot,),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO rule_extraction_omission_audit (
                batch_id, chunk_id, source_sha256, status, findings,
                model_id, prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version, review_note
            ) VALUES (
                %s, 'acceptance-omission-audit', %s, 'INCOMPLETE',
                %s::JSONB, 'deepseek-flash', 'm8_rule_audit', 'v2',
                'm8_rule_audit_v1', 'v2', '验收夹具包含一条待处置发现'
            )
            """,
            (
                batch_id,
                snapshot,
                Jsonb(
                    [
                        {
                            "kind": "MISSING_REQUIREMENT",
                            "source_quote": "获得高校专项计划资格的考生方可填报专项计划。",
                            "reason": "专项计划资格要求未被抽取为规则。",
                        },
                        {
                            "kind": "MISSING_REQUIREMENT",
                            "source_quote": "报考英语专业仅限英语语种考生。",
                            "reason": "英语专业语种要求未被抽取为规则。",
                        },
                        {
                            "kind": "UNSUPPORTED_FACT",
                            "source_quote": "报考者须如实报告镜片度数。",
                            "reason": "缺少受控镜片度数画像字段。",
                        },
                    ]
                ),
            ),
        )

        candidates = [
            candidate(
                source_section="第五章 > 体检要求",
                source_text="色盲考生不得报考计算机科学与技术专业。",
                classification="HARD_REQUIREMENT",
                rule={
                    "rule_key": "acceptance-color-blind-cs",
                    "rule_type": "PHYSICAL_RESTRICTION",
                    "scope": {
                        "province": "湖南",
                        "application_year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "university_id": 1001,
                        "major_code": "080901",
                    },
                    "required_profile_fields": [
                        "physical_exam.color_vision"
                    ],
                    "expression": {
                        "op": "IN",
                        "field": "physical_exam.color_vision",
                        "values": ["COLOR_BLIND"],
                    },
                    "reason_code": "COLOR_BLIND_NOT_ELIGIBLE",
                },
            ),
            candidate(
                source_section="第五章 > 单科要求",
                source_text="英语专业英语单科成绩不得低于120分。",
                classification="HARD_REQUIREMENT",
                rule={
                    "rule_key": "acceptance-english-min-120",
                    "rule_type": "SINGLE_SUBJECT_MIN",
                    "scope": {
                        "province": "湖南",
                        "application_year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "university_id": 1001,
                        "major_code": "050201",
                    },
                    "required_profile_fields": [
                        "single_subject_scores.英语"
                    ],
                    "expression": {
                        "op": "LTE",
                        "field": "single_subject_scores.英语",
                        "value": 119,
                    },
                    "reason_code": "SINGLE_SUBJECT_SCORE_BELOW_MIN",
                },
            ),
            candidate(
                source_section="第五章 > 培养提示",
                source_text="色觉异常考生慎重报考该专业。",
                classification="ADVISORY",
                rule=None,
            ),
        ]
        for item in candidates:
            conn.execute(
                """
                INSERT INTO rule_extraction_candidate (
                    batch_id, doc_id, chunk_id, source_section,
                    source_text, source_sha256, clause_classification,
                    normalized_rule, compile_status, compile_reason
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (batch_id, *item),
            )
        conn.execute(
            """
            INSERT INTO rule_extraction_candidate (
                batch_id, doc_id, chunk_id, source_section,
                source_text, source_sha256, clause_classification,
                normalized_rule, compile_status, compile_reason,
                requires_manual_review, audit_finding_index
            ) VALUES (
                %s, 'doc_admin_acceptance', 'acceptance-omission-audit',
                '第五章 > 专项计划',
                '获得高校专项计划资格的考生方可填报专项计划。',
                %s, 'UNSUPPORTED', NULL, 'NEEDS_REVIEW', %s,
                TRUE, 0
            )
            """,
            (
                batch_id,
                sha256("获得高校专项计划资格的考生方可填报专项计划。"),
                (
                    "OMISSION_AUDIT_MISSING_REQUIREMENT: "
                    "专项计划资格要求未被抽取为规则。 | 原文："
                    "获得高校专项计划资格的考生方可填报专项计划。"
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO rule_extraction_candidate (
                batch_id, doc_id, chunk_id, source_section,
                source_text, source_sha256, clause_classification,
                normalized_rule, compile_status, compile_reason,
                requires_manual_review, audit_finding_index
            ) VALUES (
                %s, 'doc_admin_acceptance', 'acceptance-omission-audit',
                '第五章 > 外语语种',
                '报考英语专业仅限英语语种考生。',
                %s, 'UNSUPPORTED', NULL, 'NEEDS_REVIEW', %s,
                TRUE, 1
            )
            """,
            (
                batch_id,
                sha256("报考英语专业仅限英语语种考生。"),
                (
                    "OMISSION_AUDIT_MISSING_REQUIREMENT: "
                    "英语专业语种要求未被抽取为规则。 | 原文："
                    "报考英语专业仅限英语语种考生。"
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO rule_extraction_candidate (
                batch_id, doc_id, chunk_id, source_section,
                source_text, source_sha256, clause_classification,
                normalized_rule, compile_status, compile_reason,
                requires_manual_review, audit_finding_index
            ) VALUES (
                %s, 'doc_admin_acceptance', 'acceptance-omission-audit',
                '第五章 > 体检要求',
                '报考者须如实报告镜片度数。',
                %s, 'UNSUPPORTED', NULL, 'NEEDS_REVIEW', %s,
                TRUE, 2
            )
            """,
            (
                batch_id,
                sha256("报考者须如实报告镜片度数。"),
                (
                    "OMISSION_AUDIT_UNSUPPORTED_FACT: "
                    "缺少受控镜片度数画像字段。 | 原文："
                    "报考者须如实报告镜片度数。"
                ),
            ),
        )

        conn.execute(
            """
            INSERT INTO invite_code (code_hash, expires_at)
            VALUES (%s, NOW() + INTERVAL '30 days')
            ON CONFLICT (code_hash) DO UPDATE
            SET status = 'AVAILABLE',
                expires_at = NOW() + INTERVAL '30 days',
                consumed_by_account_id = NULL,
                consumed_at = NULL
            """,
            (sha256(USER_INVITE),),
        )
        conn.commit()

    print(
        "\n".join(
            (
                f"release_id={RELEASE_ID}",
                f"batch_id={batch_id}",
                f"user_invite={USER_INVITE}",
                "admin_employee=provision with make admin-provision",
                "candidate_count=6",
            )
        )
    )


if __name__ == "__main__":
    main()
