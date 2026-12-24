from __future__ import annotations

import dataclasses
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import province_adapter
import academic_unit_resolution
import major_class_resolution
import rule_projection


def plan_row(
    province: str,
    category: str,
    group: str,
    code: str,
    name: str,
    program_type: str = "NORMAL",
    note: str = "",
    tuition: int = 0,
) -> dict:
    return {
        "province": province,
        "category": category,
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "major_note": note,
        "plan_program_type": program_type,
        "tuition": tuition,
    }


def template(**overrides):
    value = {
        "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
        "condition": "subject_physics",
        "university_id": 2578,
        "application_year": 2025,
        "source_revision_id": "00000000-0000-0000-0000-000000000001",
        "source_chunk_id": "chunk-1",
        "source_sha256": "a" * 64,
        "rule_key": "subject-physics",
        "rule_type": "SUBJECT_REQUIREMENT",
        "expression": {
            "op": "EQ",
            "field": "subjects",
            "value": "物理",
        },
        "required_profile_fields": ["subjects"],
        "reason_code": "SUBJECT_REQUIRED",
        "major_names": ["农学"],
        "academic_unit_names": [],
        "special_plan_names": [],
        "source_scope_basis": "NAMED_MAJORS",
        "applicability_mode": rule_projection.APPLICABILITY_ALL,
        "applicable_provinces": [],
        "excluded_provinces": [],
    }
    value.update(overrides)
    return value


class RuleProjectionTests(unittest.TestCase):
    def test_academic_unit_projects_only_resolved_program_offerings(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        resolution = academic_unit_resolution.AcademicUnitResolution(
            resolution_id="resolution-1",
            source_unit_name=unit_name,
            normalized_unit_name=unit_name,
            status=academic_unit_resolution.CONFIRMED,
            member_offerings=(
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
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="NAMED_ACADEMIC_UNITS",
                major_names=[],
                academic_unit_names=[unit_name],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（102）",
                    "3",
                    "电子信息工程",
                    tuition=5000,
                    note="（实验班）",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（203）",
                    "3",
                    "电子信息工程",
                    program_type="OTHER",
                    tuition=95000,
                    note="中外合作办学",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（203）",
                    "8",
                    "软件工程",
                    program_type="OTHER",
                    tuition=95000,
                    note="中外合作办学",
                ),
            ],
            academic_unit_resolutions={
                unit_name: resolution,
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["status"], "COMPLETE")
        self.assertEqual(
            binding["matched_major_codes"],
            ["3", "8"],
        )
        self.assertEqual(
            {offer["major_group"] for offer in binding["matched_offers"]},
            {"（203）"},
        )
        self.assertEqual(
            binding["academic_unit_resolution_ids"],
            ["resolution-1"],
        )

    def test_unconfirmed_academic_unit_blocks_without_all_major_fallback(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        resolution = academic_unit_resolution.AcademicUnitResolution(
            resolution_id="resolution-1",
            source_unit_name=unit_name,
            normalized_unit_name=unit_name,
            status=academic_unit_resolution.PROPOSED,
            member_offerings=(
                {
                    "major_name": "电子信息工程",
                    "plan_program_type": "OTHER",
                },
            ),
        )
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="NAMED_ACADEMIC_UNITS",
                major_names=[],
                academic_unit_names=[unit_name],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（203）",
                    "3",
                    "电子信息工程",
                    program_type="OTHER",
                ),
                plan_row("湖南", "物理类", "（102）", "4", "农学"),
            ],
            academic_unit_resolutions={
                unit_name: resolution,
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["quality_status"], "PENDING")
        self.assertEqual(
            binding["blocking_reason"],
            "UNRESOLVED_ACADEMIC_UNIT",
        )
        self.assertEqual(binding["matched_offers"], [])
        self.assertEqual(
            binding["unresolved_academic_unit_names"],
            [unit_name],
        )

    def test_resolved_academic_unit_absent_from_province_is_not_applicable(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        resolution = academic_unit_resolution.AcademicUnitResolution(
            resolution_id="resolution-1",
            source_unit_name=unit_name,
            normalized_unit_name=unit_name,
            status=academic_unit_resolution.CONFIRMED,
            member_offerings=(
                {
                    "major_name": "电子信息工程",
                    "plan_program_type": "OTHER",
                },
            ),
        )
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="NAMED_ACADEMIC_UNITS",
                major_names=[],
                academic_unit_names=[unit_name],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "（102）", "4", "农学"),
            ],
            academic_unit_resolutions={
                unit_name: resolution,
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["quality_status"],
            rule_projection.QUALITY_NOT_APPLICABLE,
        )
        self.assertEqual(binding["blocking_reason"], "")

    def test_academic_unit_not_offered_confirmation_is_revision_scoped(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        resolution = academic_unit_resolution.AcademicUnitResolution(
            resolution_id="resolution-1",
            source_unit_name=unit_name,
            normalized_unit_name=unit_name,
            status=academic_unit_resolution.UNRESOLVED,
            member_offerings=(),
        )
        rows = [
            plan_row(
                "湖南",
                "物理类",
                "（102）",
                "4",
                "农学",
                note="",
            ),
        ]
        confirmed = rule_projection.project_rule_template(
            template(
                source_scope_basis="NAMED_ACADEMIC_UNITS",
                major_names=[],
                academic_unit_names=[unit_name],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            academic_unit_resolutions={unit_name: resolution},
            confirmed_academic_unit_not_offered={
                (unit_name, "湖南", "revision-1"),
            },
        )["bindings"][0]
        stale = rule_projection.project_rule_template(
            template(
                source_scope_basis="NAMED_ACADEMIC_UNITS",
                major_names=[],
                academic_unit_names=[unit_name],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            academic_unit_resolutions={unit_name: resolution},
            confirmed_academic_unit_not_offered={
                (unit_name, "湖南", "revision-old"),
            },
        )["bindings"][0]

        self.assertEqual(
            confirmed["quality_status"],
            rule_projection.QUALITY_NOT_APPLICABLE,
        )
        self.assertEqual(stale["quality_status"], "PENDING")
        self.assertEqual(
            stale["blocking_reason"],
            "UNRESOLVED_ACADEMIC_UNIT",
        )

    def test_academic_unit_dependency_only_hashes_current_province(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        resolution = academic_unit_resolution.AcademicUnitResolution(
            resolution_id="resolution-1",
            source_unit_name=unit_name,
            normalized_unit_name=unit_name,
            status=academic_unit_resolution.UNRESOLVED,
            member_offerings=(),
        )
        rule_template = template(
            source_scope_basis="NAMED_ACADEMIC_UNITS",
            major_names=[],
            academic_unit_names=[unit_name],
        )
        rows = [
            plan_row("湖南", "物理类", "（102）", "4", "农学"),
        ]

        unrelated = rule_projection.project_rule_template(
            rule_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            academic_unit_resolutions={
                unit_name: resolution,
                "其他学院": academic_unit_resolution.AcademicUnitResolution(
                    resolution_id="resolution-other",
                    source_unit_name="其他学院",
                    normalized_unit_name="其他学院",
                    status=academic_unit_resolution.CONFIRMED,
                    member_offerings=({
                        "major_name": "农学",
                        "plan_program_type": "NORMAL",
                    },),
                ),
            },
            confirmed_academic_unit_not_offered={
                (unit_name, "北京", "revision-1"),
                ("其他学院", "湖南", "revision-1"),
                (unit_name, "湖南", "revision-old"),
            },
            selected_provinces=["湖南"],
        )["bindings"][0]
        relevant = rule_projection.project_rule_template(
            rule_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            academic_unit_resolutions={unit_name: resolution},
            confirmed_academic_unit_not_offered={
                (unit_name, "湖南", "revision-1"),
            },
            selected_provinces=["湖南"],
        )["bindings"][0]
        baseline = rule_projection.project_rule_template(
            rule_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            academic_unit_resolutions={unit_name: resolution},
            selected_provinces=["湖南"],
        )["bindings"][0]

        self.assertEqual(
            unrelated["dependency_sha256"],
            baseline["dependency_sha256"],
        )
        self.assertNotEqual(
            relevant["dependency_sha256"],
            baseline["dependency_sha256"],
        )

    def test_special_plan_is_not_applicable_outside_listed_province(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="SPECIAL_PLAN",
                major_names=[],
                special_plan_names=["外培计划"],
                applicability_mode=rule_projection.APPLICABILITY_LISTED,
                applicable_provinces=["北京"],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-hunan",
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
            ],
            selected_provinces=["湖南"],
        )

        self.assertEqual(result["bindings"], [])

    def test_selected_provinces_never_expand_a_listed_rule(self) -> None:
        result = rule_projection.project_rule_template(
            template(
                applicability_mode=rule_projection.APPLICABILITY_LISTED,
                applicable_provinces=["北京"],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-hunan",
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
            ],
            selected_provinces=["湖南"],
        )

        self.assertEqual(result["bindings"], [])

    def test_special_plan_matches_note_without_expanding_other_rows(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="SPECIAL_PLAN",
                major_names=[],
                special_plan_names=["外培计划"],
            ),
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row(
                    "湖南",
                    "物理类",
                    "01",
                    "17",
                    "计算机科学与技术",
                    note="公共备注：外培计划",
                ),
            ],
        )

        self.assertEqual(len(result["bindings"]), 1)
        binding = result["bindings"][0]
        self.assertEqual(binding["special_plan_names"], ["外培计划"])
        self.assertEqual(binding["matched_major_codes"], ["17"])
        self.assertEqual(binding["quality_status"], "CLEAN")

    def test_special_plan_no_match_blocks_until_revision_confirmation(
        self,
    ) -> None:
        special_template = template(
            source_scope_basis="SPECIAL_PLAN",
            major_names=[],
            special_plan_names=["外培计划"],
        )
        rows = [
            plan_row("湖南", "物理类", "01", "16", "农学"),
        ]
        blocked = rule_projection.project_rule_template(
            special_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
        )

        self.assertEqual(len(blocked["bindings"]), 1)
        binding = blocked["bindings"][0]
        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(
            binding["quality_status"],
            rule_projection.QUALITY_UNSUPPORTED_SPECIAL_PLAN,
        )
        self.assertEqual(
            binding["blocking_reason"],
            rule_projection.BLOCKING_UNSUPPORTED_SPECIAL_PLAN,
        )
        self.assertEqual(binding["matched_major_codes"], [])
        self.assertEqual(
            binding["special_plan_match_status"],
            "NOT_FOUND",
        )

        confirmed = rule_projection.project_rule_template(
            special_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            confirmed_special_plan_not_offered_revisions={
                "revision-1"
            },
        )["bindings"][0]
        self.assertEqual(confirmed["status"], "NO_MATCH")
        self.assertEqual(
            confirmed["quality_status"],
            rule_projection.QUALITY_NOT_APPLICABLE,
        )
        self.assertEqual(confirmed["blocking_reason"], "")
        self.assertTrue(
            confirmed["special_plan_not_offered_confirmed"]
        )
        self.assertEqual(
            confirmed["matched_major_codes"],
            [],
        )
        stale_confirmation = rule_projection.project_rule_template(
            special_template,
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            plan_rows=rows,
            confirmed_special_plan_not_offered_revisions={
                "revision-old"
            },
        )["bindings"][0]
        self.assertEqual(
            stale_confirmation["quality_status"],
            rule_projection.QUALITY_UNSUPPORTED_SPECIAL_PLAN,
        )
        self.assertEqual(
            stale_confirmation["blocking_reason"],
            rule_projection.BLOCKING_UNSUPPORTED_SPECIAL_PLAN,
        )

    def test_projection_keeps_normal_binding_and_drops_special_plan(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "105", "16", "农学"),
                plan_row(
                    "湖南",
                    "物理类",
                    "315",
                    "16",
                    "农学",
                    program_type="NATIONAL_SPECIAL",
                ),
            ],
        )

        self.assertEqual(len(result["bindings"]), 1)
        self.assertEqual(
            [
                offer["major_group"]
                for offer in result["bindings"][0]["matched_offers"]
            ],
            ["105"],
        )

    def test_special_plan_only_has_distinct_non_executable_reason(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "315",
                    "16",
                    "农学",
                    program_type="NATIONAL_SPECIAL",
                ),
            ],
        )

        self.assertEqual(len(result["bindings"]), 1)
        self.assertEqual(
            result["bindings"][0]["quality_status"],
            rule_projection.QUALITY_UNSUPPORTED_SPECIAL_PLAN,
        )
        self.assertEqual(result["bindings"][0]["status"], "NO_MATCH")
        self.assertEqual(result["bindings"][0]["matched_major_codes"], [])
        self.assertEqual(result["bindings"][0]["matched_major_names"], [])
        self.assertEqual(result["bindings"][0]["matched_offers"], [])
        self.assertEqual(
            result["bindings"][0]["blocking_reason"],
            "UNSUPPORTED_SPECIAL_PLAN",
        )

    def test_major_group_without_group_identity_is_blocked_when_ambiguous(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="MAJOR_GROUP",
                major_names=[],
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "105", "16", "农学"),
                plan_row("湖南", "物理类", "106", "17", "园艺"),
            ],
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(binding["quality_status"], "PENDING")
        self.assertEqual(
            binding["blocking_reason"],
            "MAJOR_GROUP_CONTEXT_AMBIGUOUS",
        )
        self.assertEqual(binding["matched_offers"], [])

    def test_single_major_group_binds_without_manual_blocking(
        self,
    ) -> None:
        result = rule_projection.project_rule_template(
            template(
                source_scope_basis="MAJOR_GROUP",
                major_names=[],
                rule_type="PHYSICAL_RESTRICTION",
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "105", "16", "农学"),
                plan_row("湖南", "物理类", "105", "17", "园艺"),
            ],
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["status"], "COMPLETE")
        self.assertEqual(binding["quality_status"], "HIGH_RISK")
        self.assertEqual(
            [offer["major_code"] for offer in binding["matched_offers"]],
            ["16", "17"],
        )

    def test_applicability_modes_filter_plan_provinces(self) -> None:
        rows = [
            plan_row("湖南", "物理类", "01", "16", "农学"),
            plan_row("安徽", "物理类", "01", "16", "农学"),
        ]

        self.assertEqual(
            rule_projection.applicable_plan_provinces(template(), rows),
            ("安徽", "湖南"),
        )
        self.assertEqual(
            rule_projection.applicable_plan_provinces(
                template(
                    applicability_mode=rule_projection.APPLICABILITY_LISTED,
                    applicable_provinces=["湖南"],
                ),
                rows,
            ),
            ("湖南",),
        )
        self.assertEqual(
            rule_projection.applicable_plan_provinces(
                template(
                    applicability_mode=rule_projection.APPLICABILITY_EXCLUDED,
                    excluded_provinces=["安徽"],
                ),
                rows,
            ),
            ("湖南",),
        )

    def test_projection_uses_one_template_and_defers_missing_adapter(self) -> None:
        result = rule_projection.project_rule_template(
            template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("安徽", "物理类", "01", "16", "农学"),
            ],
        )

        self.assertEqual(len(result["bindings"]), 1)
        self.assertEqual(result["bindings"][0]["province"], "湖南")
        self.assertEqual(
            result["bindings"][0]["quality_status"],
            rule_projection.QUALITY_CLEAN,
        )
        self.assertEqual(
            result["bindings"][0]["sample_status"],
            rule_projection.SAMPLE_NOT_REQUIRED,
        )
        self.assertEqual(result["deferred"][0]["province"], "安徽")

    def test_projection_dependency_changes_with_plan_and_adapter(self) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)
        first_rows = [plan_row("湖南", "物理类", "01", "16", "农学")]
        changed_rows = [plan_row("湖南", "物理类", "01", "17", "农学")]
        first = rule_projection.projection_dependency_sha256(
            template=template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=first_rows,
            adapter=adapter,
        )
        changed_plan = rule_projection.projection_dependency_sha256(
            template=template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=changed_rows,
            adapter=adapter,
        )
        changed_adapter = rule_projection.projection_dependency_sha256(
            template=template(),
            rule_set_id="release-2025", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=first_rows,
            adapter=dataclasses.replace(
                adapter,
                major_name_aliases={"农学": "农学(师范)"},
            ),
        )

        self.assertNotEqual(first, changed_plan)
        self.assertNotEqual(first, changed_adapter)

    def test_semantic_projection_input_ignores_duplicate_source_members(
        self,
    ) -> None:
        semantic = {
            "semantic_rule_id": "rsr_" + "a" * 24,
            "semantic_identity_sha256": "b" * 64,
            "canonical_expression": {
                "op": "EQ",
                "field": "subjects",
                "value": "物理",
            },
            "canonical_major_scope": {
                "scope_basis": "NAMED_MAJORS",
                "compiled_scope_status": "COMPILED",
                "compiled_offers": [],
            },
        }
        first = template(
            **semantic,
            source_revision_id="revision-a",
            source_chunk_id="chunk-a",
            source_sha256="c" * 64,
            rule_key="subject-physics-a",
        )
        second = template(
            **semantic,
            source_revision_id="revision-a",
            source_chunk_id="chunk-b",
            source_sha256="d" * 64,
            rule_key="subject-physics-b",
        )

        self.assertEqual(
            rule_projection.template_snapshot_sha256(first),
            rule_projection.template_snapshot_sha256(second),
        )

    def test_template_snapshot_records_v1_scope_exclusions(
        self,
    ) -> None:
        base = template()
        excluded = template(
            v1_scope_exclusions=[
                {
                    "major_names": ["美术学", "绘画"],
                    "reason_code": (
                        "ART_SPECIAL_ADMISSION_OUT_OF_V1"
                    ),
                    "policy_version": "v1-admission-scope-v2",
                    "art_special_major_roster_version": (
                        "art-special-majors-2025-12-v2"
                    ),
                }
            ]
        )

        self.assertNotEqual(
            rule_projection.template_snapshot_sha256(base),
            rule_projection.template_snapshot_sha256(excluded),
        )

    def test_confirmed_no_plan_match_becomes_not_applicable(self) -> None:
        quality, sample = rule_projection.projection_quality(
            binding={
                "status": "NO_MATCH",
                "missing_major_names": [],
                "ambiguous_major_names": [],
                "exception_clusters": [],
            },
            rule_type="PHYSICAL_RESTRICTION",
        )

        self.assertEqual(quality, rule_projection.QUALITY_NOT_APPLICABLE)
        self.assertEqual(sample, rule_projection.SAMPLE_NOT_REQUIRED)

    def test_verified_major_class_expands_to_plan_major_names(self) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            source_class_name="计算机类",
            normalized_class_name="计算机类",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0809",
            standard_class_name="计算机类",
            member_major_names=["计算机科学与技术", "软件工程"],
            evidence_summary="学校专业目录",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["计算机类", "会计学"],
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "105",
                    "46",
                    "计算机科学与技术",
                ),
                plan_row("湖南", "物理类", "105", "54", "软件工程"),
                plan_row("湖南", "物理类", "105", "49", "人工智能"),
                plan_row("湖南", "物理类", "103", "24", "会计学"),
            ],
            major_class_resolutions={"计算机类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_major_names"],
            ["会计学", "计算机科学与技术", "软件工程"],
        )
        self.assertEqual(binding["unresolved_major_class_names"], [])
        self.assertNotEqual(binding["quality_status"], "PENDING")

    def test_verified_major_class_matches_category_and_member_rows(
        self,
    ) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-material-1",
            source_class_name="材料类",
            normalized_class_name="材料类",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0804",
            standard_class_name="材料类",
            catalog_version="cn-undergraduate-2025-full-v1",
            catalog_source_uri="https://www.moe.gov.cn/catalog/2025",
            catalog_coverage_status="COMPLETE",
            member_major_names=["材料科学与工程", "材料物理"],
            member_majors=[
                {
                    "national_major_code": "080401",
                    "national_major_name": "材料科学与工程",
                    "school_major_name": "材料科学与工程",
                    "base_major_name": "材料科学与工程",
                },
                {
                    "national_major_code": "080402",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料物理",
                    "base_major_name": "材料物理",
                },
            ],
            definition_key="school:1676:2025:材料类",
            definition_scope={},
            source_type="NATIONAL_CATALOG",
            source_version="cn-undergraduate-2025-full-v1",
            input_sha256="a" * 64,
            evidence_summary="完整国家本科专业目录",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["材料类"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "37",
                    "材料类",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "材料科学与工程",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "39",
                    "材料物理",
                ),
            ],
            major_class_resolutions={"材料类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_major_names"],
            ["材料物理", "材料科学与工程", "材料类"],
        )
        self.assertEqual(
            binding["major_class_resolution_ids"],
            ["resolution-material-1"],
        )
        self.assertEqual(binding["unresolved_major_class_names"], [])
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(diagnostic["resolution_id"], "resolution-material-1")
        self.assertEqual(
            diagnostic["definition_key"],
            "school:1676:2025:材料类",
        )
        self.assertEqual(
            diagnostic["catalog_version"],
            "cn-undergraduate-2025-full-v1",
        )
        self.assertEqual(
            diagnostic["matched_plan_rows"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "37",
                    "major_name": "材料类",
                    "match_kind": "CATEGORY",
                    "matched_source_name": "材料类",
                    "selected_resolution_id": "resolution-material-1",
                    "selected_definition_key": "school:1676:2025:材料类",
                    "selected_definition_scope": {},
                },
                {
                    "major_group": "（105）",
                    "major_code": "38",
                    "major_name": "材料科学与工程",
                    "match_kind": "MEMBER",
                    "matched_source_name": "材料科学与工程",
                    "selected_resolution_id": "resolution-material-1",
                    "selected_definition_key": "school:1676:2025:材料类",
                    "selected_definition_scope": {},
                },
                {
                    "major_group": "（106）",
                    "major_code": "39",
                    "major_name": "材料物理",
                    "match_kind": "MEMBER",
                    "matched_source_name": "材料物理",
                    "selected_resolution_id": "resolution-material-1",
                    "selected_definition_key": "school:1676:2025:材料类",
                    "selected_definition_scope": {},
                },
            ],
        )
        self.assertEqual(binding["missing_reason"], "")
        self.assertNotEqual(binding["quality_status"], "PENDING")

    def test_verified_major_class_absent_from_province_plan_is_not_applicable(
        self,
    ) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-material-1",
            source_class_name="材料类",
            normalized_class_name="材料类",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0804",
            standard_class_name="材料类",
            member_major_names=["材料科学与工程", "材料物理"],
            definition_key="school:1676:2025:材料类",
            source_type="NATIONAL_CATALOG",
            evidence_summary="完整国家本科专业目录",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["材料类"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（103）",
                    "24",
                    "会计学",
                ),
            ],
            major_class_resolutions={"材料类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_offers"], [])
        self.assertEqual(binding["unresolved_major_class_names"], [])
        self.assertEqual(binding["missing_major_names"], [])
        self.assertEqual(binding["quality_status"], "NOT_APPLICABLE")
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(
            diagnostic["plan_applicability_status"],
            "NOT_APPLICABLE",
        )
        self.assertEqual(
            diagnostic["plan_applicability_reason"],
            "CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN",
        )
        self.assertEqual(diagnostic["matched_plan_rows"], [])

    def test_verified_major_class_preserves_program_type_variant_in_match(
        self,
    ) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-material-variant",
            source_class_name="材料类",
            normalized_class_name="材料类",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0804",
            standard_class_name="材料类",
            member_major_names=["材料物理(实验班)"],
            member_majors=[
                {
                    "national_major_code": "080402",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料物理(实验班)",
                    "base_major_name": "材料物理",
                }
            ],
            definition_key="school:1676:2025:材料类",
            definition_scope={},
            source_type="PLAN_MEMBER_NOTE",
            source_version="b" * 64,
            input_sha256="c" * 64,
            evidence_summary="招生计划完整成员备注",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["材料类"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "材料物理",
                    note="（实验班）",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "39",
                    "材料物理（实验班）",
                ),
            ],
            major_class_resolutions={"材料类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_offers"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "38",
                    "major_name": "材料物理",
                },
                {
                    "major_group": "（106）",
                    "major_code": "39",
                    "major_name": "材料物理（实验班）",
                },
            ],
        )
        self.assertEqual(binding["unresolved_major_class_names"], [])
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(
            diagnostic["member_major_names"],
            ["材料物理(实验班)"],
        )
        self.assertEqual(
            diagnostic["matched_plan_rows"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "38",
                    "major_name": "材料物理",
                    "match_kind": "MEMBER",
                    "matched_source_name": "材料物理(实验班)",
                    "selected_resolution_id": (
                        "resolution-material-variant"
                    ),
                    "selected_definition_key": "school:1676:2025:材料类",
                    "selected_definition_scope": {},
                },
                {
                    "major_group": "（106）",
                    "major_code": "39",
                    "major_name": "材料物理（实验班）",
                    "match_kind": "MEMBER",
                    "matched_source_name": "材料物理(实验班)",
                    "selected_resolution_id": (
                        "resolution-material-variant"
                    ),
                    "selected_definition_key": "school:1676:2025:材料类",
                    "selected_definition_scope": {},
                },
            ],
        )

    def test_ambiguous_member_note_blocks_other_matching_majors(
        self,
    ) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-note-ambiguous",
            source_class_name="材料类",
            normalized_class_name="材料类",
            status=major_class_resolution.UNRESOLVED,
            standard_class_code="0804",
            standard_class_name="材料类",
            member_major_names=[],
            member_majors=[],
            definition_key="school:1676:2025:材料类",
            source_type="PLAN_MEMBER_NOTE_AMBIGUOUS",
            evidence_summary="完整成员备注中的专业无法唯一归类到国家目录",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["材料类", "会计学"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "材料物理",
                    note="（实验班）",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（103）",
                    "24",
                    "会计学",
                ),
            ],
            major_class_resolutions={"材料类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_major_names"], ["会计学"])
        self.assertEqual(
            binding["unresolved_major_class_names"],
            ["材料类"],
        )
        self.assertEqual(binding["quality_status"], "PENDING")

    def test_scoped_major_class_definitions_do_not_cross_major_groups(
        self,
    ) -> None:
        first = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-105",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            member_majors=[
                {
                    "national_major_code": "080901",
                    "national_major_name": "计算机科学与技术",
                    "school_major_name": "计算机科学与技术",
                    "base_major_name": "计算机科学与技术",
                }
            ],
            definition_key=(
                "school:1676:2025:工科试验班:scope:first"
            ),
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": "a" * 64,
            },
            source_type="PLAN_MEMBER_NOTE",
            source_version="a" * 64,
            input_sha256="1" * 64,
            evidence_summary="105组完整成员备注",
        )
        second = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-106",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["软件工程"],
            member_majors=[
                {
                    "national_major_code": "080902",
                    "national_major_name": "软件工程",
                    "school_major_name": "软件工程",
                    "base_major_name": "软件工程",
                }
            ],
            definition_key=(
                "school:1676:2025:工科试验班:scope:second"
            ),
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（106）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": "b" * 64,
            },
            source_type="PLAN_MEMBER_NOTE",
            source_version="b" * 64,
            input_sha256="2" * 64,
            evidence_summary="106组完整成员备注",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "计算机科学与技术",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "39",
                    "软件工程",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "40",
                    "计算机科学与技术",
                ),
            ],
            major_class_resolutions={
                "工科试验班": [first, second],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_offers"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "38",
                    "major_name": "计算机科学与技术",
                },
                {
                    "major_group": "（106）",
                    "major_code": "39",
                    "major_name": "软件工程",
                },
            ],
        )
        self.assertEqual(binding["unresolved_major_class_names"], [])
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
            {"resolution-105", "resolution-106"},
        )
        self.assertEqual(
            {
                (
                    row["major_group"],
                    row["major_code"],
                    row["selected_resolution_id"],
                )
                for row in diagnostic["matched_plan_rows"]
            },
            {
                ("（105）", "38", "resolution-105"),
                ("（106）", "39", "resolution-106"),
            },
        )

    def test_scoped_definitions_match_category_rows_by_note_hash(
        self,
    ) -> None:
        first_note = "（包含专业：计算机科学与技术）"
        second_note = "（包含专业：软件工程）"
        first_hash = hashlib.sha256(
            first_note.encode("utf-8")
        ).hexdigest()
        second_hash = hashlib.sha256(
            second_note.encode("utf-8")
        ).hexdigest()
        first = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-note-a",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key="school:1676:2025:工科试验班:note:a",
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": first_hash,
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="第一份备注",
        )
        second = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-note-b",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["软件工程"],
            definition_key="school:1676:2025:工科试验班:note:b",
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": second_hash,
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="第二份备注",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "37",
                    "工科试验班",
                    note=first_note,
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "工科试验班",
                    note=second_note,
                ),
            ],
            major_class_resolutions={
                "工科试验班": [first, second],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(
            {
                (
                    row["major_code"],
                    row["selected_resolution_id"],
                    row["match_kind"],
                )
                for row in binding["major_class_diagnostics"][0][
                    "matched_plan_rows"
                ]
            },
            {
                ("37", "resolution-note-a", "CATEGORY"),
                ("38", "resolution-note-b", "CATEGORY"),
            },
        )

    def test_scoped_member_row_ambiguity_blocks_without_global_fallback(
        self,
    ) -> None:
        first = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-note-a",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key="school:1676:2025:工科试验班:note:a",
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": "a" * 64,
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="第一份备注",
        )
        second = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-note-b",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["软件工程"],
            definition_key="school:1676:2025:工科试验班:note:b",
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
                "member_note_sha256": "b" * 64,
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="第二份备注",
        )
        global_definition = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-global",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key="school:1676:2025:工科试验班",
            definition_scope={},
            source_type="SCHOOL_MATERIAL",
            evidence_summary="学校年度唯一定义",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "计算机科学与技术",
                ),
            ],
            major_class_resolutions={
                "工科试验班": [
                    first,
                    second,
                    global_definition,
                ],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_offers"], [])
        self.assertEqual(
            binding["unresolved_major_class_names"],
            ["工科试验班"],
        )
        self.assertEqual(binding["quality_status"], "PENDING")
        self.assertEqual(
            binding["blocking_reason"],
            rule_projection.DEFINITION_CONFLICT_REASON,
        )
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertTrue(diagnostic["conflict"])
        self.assertEqual(
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
            {"resolution-note-a", "resolution-note-b"},
        )

    def test_scoped_definition_overrides_school_global_fallback(
        self,
    ) -> None:
        scoped = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-scoped",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key=(
                "school:1676:2025:工科试验班:scope:scoped"
            ),
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="105组作用域定义",
        )
        school_global = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-global",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["软件工程"],
            definition_key="school:1676:2025:工科试验班",
            definition_scope={},
            source_type="SCHOOL_MATERIAL",
            evidence_summary="学校年度唯一定义",
        )
        national = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-national",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0809",
            standard_class_name="计算机类",
            member_major_names=["人工智能"],
            definition_key="school:1676:2025:工科试验班:national",
            definition_scope={},
            source_type="NATIONAL_CATALOG",
            evidence_summary="国家目录回退",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "软件工程",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "39",
                    "计算机科学与技术",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "40",
                    "软件工程",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "41",
                    "人工智能",
                ),
            ],
            major_class_resolutions={
                "工科试验班": [
                    scoped,
                    school_global,
                    national,
                ],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_offers"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "39",
                    "major_name": "计算机科学与技术",
                },
                {
                    "major_group": "（106）",
                    "major_code": "40",
                    "major_name": "软件工程",
                },
            ],
        )
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
            {"resolution-scoped", "resolution-global"},
        )
        self.assertNotIn(
            "resolution-national",
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
        )

    def test_national_catalog_definition_is_last_fallback(self) -> None:
        scoped = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-scoped",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key=(
                "school:1676:2025:工科试验班:scope:scoped"
            ),
            definition_scope={
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "plan_program_type": "NORMAL",
            },
            source_type="PLAN_MEMBER_NOTE",
            evidence_summary="105组作用域定义",
        )
        national = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-national",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0809",
            standard_class_name="计算机类",
            member_major_names=["人工智能"],
            definition_key="school:1676:2025:工科试验班:national",
            definition_scope={},
            source_type="NATIONAL_CATALOG",
            evidence_summary="国家目录回退",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "计算机科学与技术",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "39",
                    "人工智能",
                ),
            ],
            major_class_resolutions={
                "工科试验班": [scoped, national],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_offers"],
            [
                {
                    "major_group": "（105）",
                    "major_code": "38",
                    "major_name": "计算机科学与技术",
                },
                {
                    "major_group": "（106）",
                    "major_code": "39",
                    "major_name": "人工智能",
                },
            ],
        )
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
            {"resolution-scoped", "resolution-national"},
        )
        by_resolution = {
            item["resolution_id"]: item
            for item in diagnostic["selected_definitions"]
        }
        self.assertEqual(
            by_resolution["resolution-national"]["source_type"],
            "NATIONAL_CATALOG",
        )
        self.assertEqual(
            by_resolution["resolution-national"]["definition_scope"],
            {},
        )

    def test_same_layer_major_class_conflict_blocks_without_fallback(
        self,
    ) -> None:
        first = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-global-a",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["软件工程"],
            definition_key="school:1676:2025:工科试验班:a",
            definition_scope={},
            source_type="SCHOOL_MATERIAL",
            evidence_summary="学校材料定义一",
        )
        second = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-global-b",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=["计算机科学与技术"],
            definition_key="school:1676:2025:工科试验班:b",
            definition_scope={},
            source_type="MANUAL_CONFIRMATION",
            evidence_summary="学校材料定义二",
        )
        national = major_class_resolution.MajorClassResolution(
            resolution_id="resolution-national",
            source_class_name="工科试验班",
            normalized_class_name="工科试验班",
            status=major_class_resolution.AUTO_VERIFIED,
            standard_class_code="0809",
            standard_class_name="计算机类",
            member_major_names=["人工智能"],
            definition_key="school:1676:2025:工科试验班:national",
            definition_scope={},
            source_type="NATIONAL_CATALOG",
            evidence_summary="国家目录回退",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["工科试验班"],
            ),
            rule_set_id="release-2025",
            data_revision_id="revision-1",
            plan_rows=[
                plan_row(
                    "湖南",
                    "物理类",
                    "（105）",
                    "38",
                    "软件工程",
                ),
                plan_row(
                    "湖南",
                    "物理类",
                    "（106）",
                    "39",
                    "人工智能",
                ),
            ],
            major_class_resolutions={
                "工科试验班": [first, second, national],
            },
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_offers"], [])
        self.assertEqual(
            binding["unresolved_major_class_names"],
            ["工科试验班"],
        )
        self.assertEqual(binding["quality_status"], "PENDING")
        self.assertEqual(
            binding["blocking_reason"],
            rule_projection.DEFINITION_CONFLICT_REASON,
        )
        diagnostic = binding["major_class_diagnostics"][0]
        self.assertEqual(diagnostic["status"], "CONFLICT")
        self.assertTrue(diagnostic["conflict"])
        self.assertEqual(
            diagnostic["conflict_reason"],
            rule_projection.DEFINITION_CONFLICT_REASON,
        )
        self.assertEqual(
            {
                item["resolution_id"]
                for item in diagnostic["selected_definitions"]
            },
            {"resolution-global-a", "resolution-global-b"},
        )
        self.assertEqual(len(diagnostic["conflict_plan_rows"]), 2)

    def test_proposed_major_class_blocks_even_when_other_majors_match(
        self,
    ) -> None:
        resolution = major_class_resolution.MajorClassResolution(
            source_class_name="交通运输类",
            normalized_class_name="交通运输类",
            status=major_class_resolution.PROPOSED,
            standard_class_code="0818",
            standard_class_name="交通运输类",
            member_major_names=["交通运输", "交通工程"],
            evidence_summary="待确认",
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["交通运输类", "会计学"],
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=[
                plan_row("湖南", "物理类", "105", "60", "交通运输"),
                plan_row("湖南", "物理类", "105", "61", "交通工程"),
                plan_row("湖南", "物理类", "103", "24", "会计学"),
            ],
            major_class_resolutions={"交通运输类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_major_names"], ["会计学"])
        self.assertEqual(
            binding["unresolved_major_class_names"],
            ["交通运输类"],
        )
        self.assertEqual(binding["quality_status"], "PENDING")

    def test_confirmed_not_offered_major_class_does_not_block(self) -> None:
        rows = [
            plan_row("湖南", "物理类", "103", "24", "会计学"),
        ]
        scope_key = major_class_resolution.resolution_scope_key(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            plan_snapshot_sha256=rule_projection.plan_snapshot_sha256(
                rows
            ),
        )
        resolution = major_class_resolution.MajorClassResolution(
            source_class_name="设计艺术类",
            normalized_class_name="设计艺术类",
            status=major_class_resolution.CONFIRMED_NOT_OFFERED,
            standard_class_code="1305",
            standard_class_name="设计学类",
            member_major_names=[],
            evidence_summary="本范围未投放",
            resolution_scope_key=scope_key,
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["设计艺术类", "会计学"],
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=rows,
            major_class_resolutions={"设计艺术类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(binding["matched_major_names"], ["会计学"])
        self.assertEqual(binding["unresolved_major_class_names"], [])
        self.assertNotEqual(binding["quality_status"], "PENDING")

    def test_scope_specific_not_offered_falls_back_to_verified_members(
        self,
    ) -> None:
        rows = [
            plan_row("湖南", "物理类", "105", "46", "计算机科学与技术"),
        ]
        resolution = major_class_resolution.MajorClassResolution(
            source_class_name="计算机类",
            normalized_class_name="计算机类",
            status=major_class_resolution.CONFIRMED_NOT_OFFERED,
            standard_class_code="0809",
            standard_class_name="计算机类",
            member_major_names=["计算机科学与技术"],
            evidence_summary="历史类本范围未投放",
            resolution_scope_key=(
                "湖南:2025:历史类:本科批:"
                + "f" * 64
            ),
        )

        result = rule_projection.project_rule_template(
            template(
                rule_type="PHYSICAL_RESTRICTION",
                major_names=["计算机类"],
            ),
            rule_set_id="release-2025", data_revision_id="revision-1",
            plan_rows=rows,
            major_class_resolutions={"计算机类": resolution},
        )

        binding = result["bindings"][0]
        self.assertEqual(
            binding["matched_major_names"],
            ["计算机科学与技术"],
        )
        self.assertEqual(binding["unresolved_major_class_names"], [])

    def test_missing_major_does_not_block_matched_majors(self) -> None:
        quality, sample = rule_projection.projection_quality(
            binding={
                "status": "PARTIAL",
                "matched_offers": [{"major_code": "16", "major_name": "农学"}],
                "missing_major_names": ["园林"],
                "ambiguous_major_names": [],
                "exception_clusters": [],
            },
            rule_type="PHYSICAL_RESTRICTION",
        )

        self.assertEqual(quality, rule_projection.QUALITY_HIGH_RISK)
        self.assertEqual(sample, rule_projection.SAMPLE_NOT_REQUIRED)

    def test_conservative_broad_major_mapping_is_not_an_exception(self) -> None:
        quality, sample = rule_projection.projection_quality(
            binding={
                "status": "COMPLETE",
                "matched_offers": [
                    {"major_code": "37", "major_name": "环境科学与工程类"}
                ],
                "missing_major_names": [],
                "ambiguous_major_names": ["生态学", "环境工程"],
                "exception_clusters": [],
            },
            rule_type="PHYSICAL_RESTRICTION",
        )

        self.assertEqual(quality, rule_projection.QUALITY_HIGH_RISK)
        self.assertEqual(sample, rule_projection.SAMPLE_NOT_REQUIRED)

    def test_only_ignored_missing_majors_are_not_applicable(self) -> None:
        quality, sample = rule_projection.projection_quality(
            binding={
                "status": "NO_MATCH",
                "matched_offers": [],
                "missing_major_names": ["农学", "园林"],
                "ambiguous_major_names": [],
                "exception_clusters": [],
            },
            rule_type="SUBJECT_REQUIREMENT",
        )

        self.assertEqual(quality, rule_projection.QUALITY_NOT_APPLICABLE)
        self.assertEqual(sample, rule_projection.SAMPLE_NOT_REQUIRED)

    def test_confirmed_unknown_scope_clears_derived_missing_majors(self) -> None:
        binding = {
            "status": "NO_MATCH",
            "missing_major_names": ["农学", "园林"],
            "ambiguous_major_names": [],
            "exception_clusters": [
                {
                    "kind": "UNKNOWN_BATCH",
                    "source_major_name": "本科批（特殊类型）",
                }
            ],
        }

        rule_projection.apply_confirmed_no_plan_matches(
            binding,
            {("UNKNOWN_BATCH", "本科批（特殊类型）")},
        )

        self.assertEqual(binding["missing_major_names"], [])
        self.assertEqual(binding["exception_clusters"], [])
        self.assertEqual(
            rule_projection.projection_quality(
                binding=binding,
                rule_type="PHYSICAL_RESTRICTION",
            ),
            (
                rule_projection.QUALITY_NOT_APPLICABLE,
                rule_projection.SAMPLE_NOT_REQUIRED,
            ),
        )

    def test_confirmed_no_plan_match_preserves_other_exception_kinds(self) -> None:
        binding = {
            "status": "PARTIAL",
            "missing_major_names": ["农学"],
            "ambiguous_major_names": ["生态学"],
            "exception_clusters": [
                {
                    "kind": "MISSING_MAJOR",
                    "source_major_name": "农学",
                },
                {
                    "kind": "AMBIGUOUS_MAJOR",
                    "source_major_name": "生态学",
                },
            ],
        }

        rule_projection.apply_confirmed_no_plan_matches(
            binding,
            {("MISSING_MAJOR", "农学")},
        )

        self.assertEqual(binding["missing_major_names"], [])
        self.assertEqual(binding["ambiguous_major_names"], ["生态学"])
        self.assertEqual(
            binding["exception_clusters"],
            [{"kind": "AMBIGUOUS_MAJOR", "source_major_name": "生态学"}],
        )


if __name__ == "__main__":
    unittest.main()
