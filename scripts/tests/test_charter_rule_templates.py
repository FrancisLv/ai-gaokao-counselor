from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "charter_rule_templates.py"
sys.path.insert(0, str(SCRIPT_PATH.parent))
SPEC = importlib.util.spec_from_file_location("charter_rule_templates", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def plan_row(
    province: str,
    category: str,
    group: str,
    code: str,
    name: str,
    note: str = "",
) -> dict:
    return {
        "province": province,
        "category": category,
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "major_note": note,
    }


class CharterRuleTemplateTests(unittest.TestCase):
    def test_candidate_rule_template_filters_plan_context_before_code_lookup(
        self,
    ) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2578,
                "province": "湖南",
                "application_year": 2025,
                "source_revision_id": (
                    "00000000-0000-0000-0000-000000000001"
                ),
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "same-code-cross-group",
                "rule_type": "OTHER_HARD",
                "scope": {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（02）",
                    "major_code": "16",
                },
                "required_profile_fields": ["foreign_language"],
                "expression": {
                    "op": "NEQ",
                    "field": "foreign_language",
                    "value": "英语",
                },
                "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
            },
            [
                plan_row("湖南", "物理类", "（01）", "16", "农学"),
                plan_row(
                    "湖南",
                    "物理类",
                    "（02）",
                    "16",
                    "智慧农业",
                ),
            ],
        )

        self.assertIsNotNone(template)
        self.assertEqual(template["major_names"], ["智慧农业"])

    def test_candidate_rule_template_uses_model_major_names_without_codes(
        self,
    ) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2578,
                "application_year": 2025,
                "source_revision_id": (
                    "00000000-0000-0000-0000-000000000001"
                ),
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "business-english-language",
                "rule_type": "OTHER_HARD",
                "scope": {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["商务英语"],
                "required_profile_fields": ["foreign_language"],
                "expression": {
                    "op": "NEQ",
                    "field": "foreign_language",
                    "value": "英语",
                },
                "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
            },
            [
                plan_row("湖南", "物理类", "（01）", "11", "英语"),
                plan_row(
                    "湖南",
                    "物理类",
                    "（02）",
                    "12",
                    "商务英语",
                ),
            ],
        )

        self.assertIsNotNone(template)
        self.assertEqual(template["major_names"], ["商务英语"])

    def test_candidate_rule_template_uses_semantic_major_names(self) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2578,
                "application_year": 2025,
                "source_revision_id": "00000000-0000-0000-0000-000000000001",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "color-weak",
                "rule_type": "PHYSICAL_RESTRICTION",
                "scope": {"major_codes": ["16", "18"]},
                "required_profile_fields": ["physical_exam.color_vision"],
                "expression": {
                    "op": "EQ",
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
                "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
            },
            [
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("湖南", "物理类", "01", "18", "园艺"),
                plan_row("湖南", "物理类", "01", "20", "计算机科学与技术"),
            ],
        )

        self.assertIsNotNone(template)
        self.assertEqual(template["major_names"], ["农学", "园艺"])

    def test_candidate_rule_template_preserves_source_major_order(self) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2360,
                "application_year": 2025,
                "source_revision_id": "00000000-0000-0000-0000-000000000001",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "color-discrimination",
                "rule_type": "PHYSICAL_RESTRICTION",
                "scope_basis": "NAMED_MAJORS",
                "major_names": [
                    "交通运输类",
                    "会计学",
                    "计算机类",
                    "化学",
                ],
                "scope": {},
                "required_profile_fields": [
                    "physical_exam.color_discrimination"
                ],
                "expression": {
                    "op": "EQ",
                    "field": "physical_exam.color_discrimination",
                    "value": "IMPAIRED",
                },
                "reason_code": "COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
            },
            [],
        )

        self.assertIsNotNone(template)
        self.assertEqual(
            template["source_major_names"],
            ["交通运输类", "会计学", "计算机类", "化学"],
        )
        self.assertEqual(
            template["major_names"],
            ["交通运输类", "会计学", "计算机类", "化学"],
        )

    def test_candidate_rule_template_preserves_v1_scope_exclusions(
        self,
    ) -> None:
        base_rule = {
            "rule_key": "color-blind",
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope_basis": "NAMED_MAJORS",
            "major_names": ["地理科学"],
            "scope": {},
            "required_profile_fields": [
                "physical_exam.color_vision"
            ],
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_vision",
                "value": "COLOR_BLIND",
            },
            "reason_code": "COLOR_BLIND_RESTRICTED_MAJOR",
        }
        exclusions = [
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
        chunk = {
            "university_id": 2668,
            "application_year": 2025,
            "source_revision_id": (
                "00000000-0000-0000-0000-000000000001"
            ),
            "chunk_id": "chunk-1",
            "text_sha256": "a" * 64,
        }
        base = MODULE.derive_candidate_rule_template(
            chunk,
            base_rule,
            [],
        )
        excluded = MODULE.derive_candidate_rule_template(
            chunk,
            {**base_rule, "v1_scope_exclusions": exclusions},
            [],
        )

        self.assertIsNotNone(base)
        self.assertIsNotNone(excluded)
        assert base is not None and excluded is not None
        self.assertNotIn("v1_scope_exclusions", base)
        self.assertEqual(
            excluded["v1_scope_exclusions"],
            exclusions,
        )
        self.assertNotEqual(
            base["template_id"],
            excluded["template_id"],
        )

    def test_candidate_template_keeps_exact_structured_exclusions(
        self,
    ) -> None:
        excluded_names = (
            "公共事业管理",
            "健康服务与管理",
            "健康服务与管理（中外合作办学）",
            "法学",
            "养老服务管理",
            "大数据管理与应用",
            "知识产权",
            "运动康复",
            "医疗保险",
        )
        exclusion_quote = (
            "除公共事业管理、健康服务与管理、健康服务与管理"
            "（中外合作办学）、法学、养老服务管理、大数据管理与应用、"
            "知识产权、运动康复、医疗保险等专业外"
        )
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2730,
                "application_year": 2025,
                "source_revision_id": (
                    "00000000-0000-0000-0000-000000000001"
                ),
                "chunk_id": "chunk-anhui-16",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "ahmu-color-vision",
                "rule_type": "PHYSICAL_RESTRICTION",
                "scope_basis": "ALL_MAJORS_EXPLICIT",
                "major_names": [],
                "major_scope_items": [
                    {
                        "relation": "ALL_MAJORS",
                        "source_name": "所有专业",
                        "proposer": "LLM",
                        "evidence": [
                            {
                                "role": "MAJOR_SCOPE",
                                "quote": (
                                    "其余专业均不接收色盲色弱考生就读。"
                                ),
                            }
                        ],
                    },
                    *(
                        {
                            "relation": "EXCLUDED",
                            "source_name": name,
                            "proposer": "LLM",
                            "evidence": [
                                {
                                    "role": "EXCEPTION",
                                    "quote": exclusion_quote,
                                }
                            ],
                        }
                        for name in excluded_names
                    ),
                ],
                "scope": {},
                "required_profile_fields": [
                    "physical_exam.color_vision"
                ],
                "expression": {
                    "op": "EQ",
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_BLIND",
                },
                "reason_code": "COLOR_BLIND_RESTRICTED_MAJOR",
                "evidence": [
                    {
                        "role": "EXCEPTION",
                        "quote": exclusion_quote,
                    }
                ],
            },
            [],
        )

        self.assertIsNotNone(template)
        assert template is not None
        self.assertEqual(
            template["excluded_major_selectors"],
            sorted(
                "EXCEPTION_MAJOR:"
                + MODULE.physical._normalized_name(name)
                for name in excluded_names
            ),
        )
        self.assertNotIn(
            "EXCEPTION_MARKER:中外合作办学",
            template["excluded_major_selectors"],
        )
        self.assertNotIn(
            "EXCEPTION_MAJOR:医疗保险等",
            template["excluded_major_selectors"],
        )

    def test_candidate_template_parses_complement_fallback_exactly(
        self,
    ) -> None:
        quote = (
            "除公共事业管理、健康服务与管理、健康服务与管理"
            "（中外合作办学）、法学、养老服务管理、大数据管理与应用、"
            "知识产权、运动康复、医疗保险等专业外，其余专业均不接收"
            "色盲色弱考生就读。"
        )
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 2730,
                "application_year": 2025,
                "source_revision_id": (
                    "00000000-0000-0000-0000-000000000001"
                ),
                "chunk_id": "chunk-anhui-16-fallback",
                "text_sha256": "b" * 64,
            },
            {
                "rule_key": "ahmu-color-vision-fallback",
                "rule_type": "PHYSICAL_RESTRICTION",
                "scope_basis": "ALL_MAJORS_EXPLICIT",
                "major_names": [],
                "scope": {},
                "required_profile_fields": [
                    "physical_exam.color_vision"
                ],
                "expression": {
                    "op": "EQ",
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_BLIND",
                },
                "reason_code": "COLOR_BLIND_RESTRICTED_MAJOR",
                "evidence": [
                    {
                        "role": "MAJOR_SCOPE",
                        "quote": quote,
                    },
                    {
                        "role": "EXCEPTION",
                        "quote": quote,
                    },
                ],
            },
            [],
        )

        self.assertIsNotNone(template)
        assert template is not None
        selectors = template["excluded_major_selectors"]
        self.assertEqual(len(selectors), 9)
        self.assertIn(
            "EXCEPTION_MAJOR:健康服务与管理(中外合作办学)",
            selectors,
        )
        self.assertNotIn("EXCEPTION_MARKER:中外合作办学", selectors)
        self.assertNotIn("EXCEPTION_MAJOR:医疗保险等", selectors)

    def test_empty_major_selector_never_expands_to_all_majors(self) -> None:
        binding = MODULE.bind_rule_template(
            {
                "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                "condition": "all-majors",
                "application_year": 2025,
                "source_scope_basis": "NAMED_MAJORS",
                "major_names": [],
            },
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("湖南", "物理类", "01", "20", "计算机科学与技术"),
            ],
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
        )

        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(binding["matched_major_codes"], [])
        self.assertIn("规则缺少有效", binding["missing_reason"])

    def test_explicit_all_majors_binds_all_scoped_majors(self) -> None:
        binding = MODULE.bind_rule_template(
            {
                "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                "condition": "all-majors",
                "application_year": 2025,
                "source_scope_basis": "ALL_MAJORS_EXPLICIT",
                "major_names": [],
            },
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("湖南", "物理类", "01", "20", "计算机科学与技术"),
            ],
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
        )

        self.assertEqual(binding["status"], "COMPLETE")
        self.assertEqual(binding["matched_major_codes"], ["16", "20"])

    def test_candidate_template_preserves_special_plan_and_applicability(
        self,
    ) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 1676,
                "application_year": 2025,
                "source_revision_id": "00000000-0000-0000-0000-000000000001",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "foreign-language-score",
                "rule_type": "SINGLE_SUBJECT_MIN",
                "scope": {},
                "scope_basis": "SPECIAL_PLAN",
                "major_names": [],
                "special_plan_names": ["外培计划"],
                "applicable_provinces": ["北京"],
                "applicability_mode": "LISTED_PROVINCES",
                "major_scope_items": [
                    {
                        "relation": "DIRECT",
                        "source_name": "外培计划",
                    }
                ],
                "evidence": [
                    {
                        "role": "MAJOR_SCOPE",
                        "quote": "在京招生的“外培计划”专业",
                    },
                    {
                        "role": "APPLICABILITY",
                        "quote": "在京招生",
                    },
                ],
                "required_profile_fields": [
                    "single_subject_scores.外语"
                ],
                "expression": {
                    "op": "NOT",
                    "child": {
                        "op": "GTE",
                        "field": "single_subject_scores.外语",
                        "value": 120,
                    },
                },
                "reason_code": "FOREIGN_LANGUAGE_SCORE_MIN",
            },
            [],
        )

        self.assertIsNotNone(template)
        self.assertEqual(template["major_names"], [])
        self.assertEqual(template["special_plan_names"], ["外培计划"])
        self.assertEqual(template["applicable_provinces"], ["北京"])
        self.assertEqual(
            template["applicability_mode"],
            "LISTED_PROVINCES",
        )

    def test_candidate_template_preserves_academic_unit_scope(self) -> None:
        template = MODULE.derive_candidate_rule_template(
            {
                "university_id": 1676,
                "application_year": 2025,
                "source_revision_id": "00000000-0000-0000-0000-000000000001",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
            },
            {
                "rule_key": "dublin-foreign-language-score",
                "rule_type": "SINGLE_SUBJECT_MIN",
                "scope": {},
                "scope_basis": "NAMED_ACADEMIC_UNITS",
                "major_names": [],
                "academic_unit_names": [
                    "北京工业大学北京-都柏林国际学院"
                ],
                "major_scope_items": [
                    {
                        "relation": "DIRECT",
                        "source_name": "北京工业大学北京-都柏林国际学院",
                    }
                ],
                "evidence": [
                    {
                        "role": "MAJOR_SCOPE",
                        "quote": "北京工业大学北京-都柏林国际学院",
                    },
                    {
                        "role": "CONDITION",
                        "quote": "外语单科高考成绩不得低于110分",
                    },
                ],
                "required_profile_fields": [
                    "single_subject_scores.外语"
                ],
                "expression": {
                    "op": "NOT",
                    "child": {
                        "op": "GTE",
                        "field": "single_subject_scores.外语",
                        "value": 110,
                    },
                },
                "reason_code": "FOREIGN_LANGUAGE_SCORE_MIN",
            },
            [],
        )

        self.assertIsNotNone(template)
        self.assertEqual(template["source_scope_basis"], "NAMED_ACADEMIC_UNITS")
        self.assertEqual(
            template["academic_unit_names"],
            ["北京工业大学北京-都柏林国际学院"],
        )
        self.assertEqual(template["major_names"], [])

    def test_academic_unit_never_binds_all_rows_before_resolution(self) -> None:
        binding = MODULE.bind_rule_template(
            {
                "template_id": "rule_template_academic_unit",
                "condition": "dublin-foreign-language-score",
                "application_year": 2025,
                "source_scope_basis": "NAMED_ACADEMIC_UNITS",
                "academic_unit_names": [
                    "北京工业大学北京-都柏林国际学院"
                ],
                "major_names": [],
            },
            plan_rows=[
                plan_row("湖南", "物理类", "（102）", "3", "电子信息工程"),
                plan_row("湖南", "物理类", "（203）", "8", "软件工程"),
            ],
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
        )

        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(binding["matched_major_codes"], [])
        self.assertEqual(
            binding["academic_unit_names"],
            ["北京工业大学北京-都柏林国际学院"],
        )

    def test_special_plan_matches_name_note_and_program_type(self) -> None:
        base = {
            "template_id": "rule_template_bbbbbbbbbbbbbbbbbbbbbbbb",
            "condition": "special-plan",
            "application_year": 2025,
            "source_scope_basis": "SPECIAL_PLAN",
            "major_names": [],
        }
        cases = [
            (
                {"special_plan_names": ["外培计划"]},
                plan_row(
                    "北京",
                    "物理类",
                    "01",
                    "16",
                    "计算机科学与技术（外培计划）",
                ),
            ),
            (
                {"special_plan_names": ["外培计划"]},
                plan_row(
                    "北京",
                    "物理类",
                    "01",
                    "17",
                    "软件工程",
                    "公共备注：外培计划",
                ),
            ),
            (
                {"special_plan_names": ["高校专项计划"]},
                {
                    **plan_row("湖南", "物理类", "315", "18", "农学"),
                    "plan_program_type": "UNIVERSITY_SPECIAL",
                },
            ),
        ]
        for overrides, row in cases:
            with self.subTest(overrides=overrides, row=row):
                binding = MODULE.bind_rule_template(
                    {**base, **overrides},
                    plan_rows=[row],
                    rule_set_id="rule-set-1",
                    data_revision_id="revision-1",
                    province=row["province"],
                    category="物理类",
                    batch="本科批",
                )
                self.assertEqual(binding["status"], "COMPLETE")
                self.assertEqual(
                    binding["matched_major_codes"],
                    [row["major_code"]],
                )

    def test_unmatched_special_plan_never_binds_all_rows(self) -> None:
        binding = MODULE.bind_rule_template(
            {
                "template_id": "rule_template_cccccccccccccccccccccccc",
                "condition": "special-plan",
                "application_year": 2025,
                "source_scope_basis": "SPECIAL_PLAN",
                "special_plan_names": ["外培计划"],
                "major_names": [],
            },
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("湖南", "物理类", "01", "17", "软件工程"),
            ],
            rule_set_id="rule-set-1",
            data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
        )

        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(binding["matched_major_codes"], [])
        self.assertEqual(binding["missing_special_plan_names"], ["外培计划"])

    def test_template_identity_changes_with_province_applicability(self) -> None:
        base = {
            "university_id": 2578,
            "application_year": 2025,
            "condition": "color_weak",
            "source_sha256": "a" * 64,
            "rule_key": "color-weak",
            "expression": {"op": "EQ"},
            "major_names": ["农学"],
            "applicability_mode": "ALL_PLAN_PROVINCES",
            "applicable_provinces": [],
            "excluded_provinces": [],
        }
        first = MODULE._template_id(**base)
        second = MODULE._template_id(
            **{
                **base,
                "applicability_mode": "LISTED_PROVINCES",
                "applicable_provinces": ["湖南"],
            }
        )

        self.assertNotEqual(first, second)

    def test_same_template_can_be_bound_to_different_provincial_plans(self) -> None:
        text = (
            "轻度色觉异常(俗称色弱)不能录取的专业："
            "农学、园艺、生物科学、生物技术、生态学、环境工程、"
            "动物医学、中兽医学、兽医公共卫生、园林、生物工程等专业。"
        )
        chunk = {
            "doc_id": "doc-1",
            "chunk_id": "chunk-1",
            "section_path": "体检要求",
            "text": text,
            "text_sha256": "a" * 64,
            "university_id": 2578,
            "application_year": 2025,
            "source_revision_id": "00000000-0000-0000-0000-000000000001",
        }
        templates = MODULE.derive_physical_rule_templates(chunk)
        self.assertEqual(len(templates), 1)
        template = templates[0]

        hunan_rows = [
            plan_row("湖南", "物理类", "（103）", "16", "农学"),
            plan_row("湖南", "物理类", "（103）", "18", "园艺"),
            plan_row(
                "湖南",
                "物理类",
                "（103）",
                "21",
                "动物医学类",
                "（包含专业:动物医学、中兽医学、兽医公共卫生）",
            ),
            plan_row(
                "湖南",
                "物理类",
                "（103）",
                "30",
                "生物科学类",
                "（包含专业:生物科学、生物技术）",
            ),
            plan_row(
                "湖南",
                "物理类",
                "（103）",
                "37",
                "环境科学与工程类",
                "（包含专业:应用气象学、生态学、资源环境科学、环境工程）",
            ),
        ]
        hunan = MODULE.bind_rule_template(
            template,
            plan_rows=hunan_rows,
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
        )
        self.assertEqual(hunan["status"], "COMPLETE")
        self.assertEqual(
            set(hunan["matched_major_codes"]),
            {"16", "18", "21", "30", "37"},
        )
        self.assertEqual(
            set(hunan["missing_major_names"]),
            {"园林", "生物工程"},
        )
        self.assertIn("生态学", hunan["ambiguous_major_names"])
        self.assertIn("环境工程", hunan["ambiguous_major_names"])
        self.assertEqual(hunan["exception_clusters"], [])

        jiangsu_rows = [
            plan_row("江苏", "物理类", "08", "01", "农学"),
            plan_row("江苏", "物理类", "08", "02", "园艺"),
            plan_row(
                "江苏",
                "物理类",
                "08",
                "03",
                "动物医学类",
                "（包含专业:动物医学、中兽医学、兽医公共卫生）",
            ),
            plan_row(
                "江苏",
                "物理类",
                "08",
                "04",
                "生物科学类",
                "（包含专业:生物科学、生物技术）",
            ),
        ]
        jiangsu = MODULE.bind_rule_template(
            template,
            plan_rows=jiangsu_rows,
            rule_set_id="release-jiangsu", data_revision_id="revision-1",
            province="江苏",
            category="物理类",
            batch="本科批",
        )
        self.assertEqual(jiangsu["template_id"], hunan["template_id"])
        self.assertEqual(jiangsu["status"], "COMPLETE")
        self.assertEqual(
            set(jiangsu["matched_major_codes"]),
            {"01", "02", "03", "04"},
        )
        self.assertIn("园林", jiangsu["missing_major_names"])
        self.assertIn("生物工程", jiangsu["missing_major_names"])
        self.assertEqual(jiangsu["exception_clusters"], [])


if __name__ == "__main__":
    unittest.main()
