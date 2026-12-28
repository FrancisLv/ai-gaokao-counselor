from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import charter_rule_scope_contract as contract


class CharterRuleScopeContractTests(unittest.TestCase):
    def test_distinguishes_condition_and_scope_inheritance_references(
        self,
    ) -> None:
        self.assertFalse(
            contract.inherited_scope_reference_transfers_scope(
                "上述第 1 条",
                ("商务英语专业继续执行上述第 1 条要求。",),
            )
        )
        self.assertFalse(
            contract.inherited_scope_reference_transfers_scope(
                "上述第 1 条",
                ("商务英语专业执行上述第 1 条语种要求。",),
            )
        )
        self.assertFalse(
            contract.inherited_scope_reference_transfers_scope(
                "继续执行上述第 1 条要求",
                ("商务英语专业继续执行上述第 1 条要求。",),
            )
        )
        self.assertTrue(
            contract.inherited_scope_reference_transfers_scope(
                "上述第 1 条",
                ("商务英语专业执行上述第 1 条所列专业语种要求。",),
            )
        )
        self.assertTrue(
            contract.inherited_scope_reference_transfers_scope(
                "同轻度色觉异常列出专业",
                (
                    "除同轻度色觉异常列出专业外，还包括地理科学。",
                ),
            )
        )

    def test_external_policy_article_does_not_transfer_major_scope(
        self,
    ) -> None:
        source = (
            "第十八条 体检标准参照执行《普通高等学校招生体检工作"
            "指导意见》，对指导意见中第一条列出的六类疾病者不予录取。"
        )

        self.assertFalse(
            contract.inherited_scope_reference_transfers_scope(
                "第一条",
                (source,),
            )
        )

    def test_province_aliases_are_controlled_and_canonicalized(self) -> None:
        self.assertEqual(contract.canonical_province_name("北京市"), "北京")
        self.assertEqual(contract.canonical_province_name("在京"), "北京")
        self.assertEqual(contract.canonical_province_name("湖南省"), "湖南")
        self.assertEqual(contract.canonical_province_name("火星"), "")
        self.assertEqual(
            contract.normalize_applicable_provinces_strict(
                ["北京市", "湖南", "湖南"]
            ),
            ["北京", "湖南"],
        )

    def test_special_plan_name_normalization_keeps_plan_core_word(
        self,
    ) -> None:
        self.assertEqual(
            contract.normalize_special_plan_name(" “外培计划专业” "),
            "外培计划",
        )
        self.assertEqual(
            contract.normalize_special_plan_names(
                ["外培计划", "外培计划专业", " 高校专项计划 "]
            ),
            ["外培计划", "高校专项计划"],
        )

    def test_academic_unit_name_keeps_organization_and_only_strips_scope_suffix(
        self,
    ) -> None:
        self.assertEqual(
            contract.normalize_academic_unit_name(
                " “北京工业大学北京-都柏林国际学院专业” "
            ),
            "北京工业大学北京-都柏林国际学院",
        )
        self.assertEqual(
            contract.normalize_academic_unit_names(
                [
                    "北京工业大学北京-都柏林国际学院",
                    "北京工业大学北京-都柏林国际学院专业",
                ]
            ),
            ["北京工业大学北京-都柏林国际学院"],
        )

    def test_special_plan_matching_uses_complete_phrase_in_documented_order(
        self,
    ) -> None:
        self.assertTrue(
            contract.special_plan_name_matches_row(
                "高校专项计划",
                {"plan_program_type": "UNIVERSITY_SPECIAL"},
            )
        )
        self.assertTrue(
            contract.special_plan_name_matches_row(
                "外培计划",
                {"major_name": "计算机科学与技术（外培计划）"},
            )
        )
        self.assertTrue(
            contract.special_plan_name_matches_row(
                "外培计划",
                {"major_note": "公共专业备注：外培计划"},
            )
        )
        self.assertFalse(
            contract.special_plan_name_matches_row(
                "外培计划",
                {"major_note": "校外培训合作项目"},
            )
        )
        self.assertFalse(
            contract.special_plan_name_matches_row(
                "其他计划",
                {"plan_program_type": "OTHER"},
            )
        )

    def test_applicability_quote_must_support_exact_province_alias(
        self,
    ) -> None:
        self.assertTrue(
            contract.province_supported_by_quote("北京", ["在京招生"])
        )
        self.assertTrue(
            contract.province_supported_by_quote("湖南", ["湖南省招生"])
        )
        self.assertFalse(
            contract.province_supported_by_quote("湖南", ["在北京招生"])
        )

    def test_inherited_scope_reference_normalizes_only_unique_source_cue(
        self,
    ) -> None:
        self.assertTrue(
            contract.inherited_scope_reference_is_explicit(
                "同轻度色觉异常"
            )
        )
        self.assertFalse(
            contract.inherited_scope_reference_is_explicit(
                "轻度色觉异常"
            )
        )
        self.assertEqual(
            contract.normalize_inherited_scope_reference(
                "轻度色觉异常",
                [
                    "2、色觉异常Ⅱ度（俗称色盲）不能录取的专业，"
                    "除同轻度色觉异常外，还包括：美术学、地理科学；"
                ],
            ),
            ("同轻度色觉异常", True),
        )
        self.assertEqual(
            contract.normalize_inherited_scope_reference(
                "色觉异常Ⅱ度",
                [
                    "3、不能准确识别各种颜色者不能录取的专业；"
                    "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，"
                    "还包括：计算机科学与技术专业。"
                ],
            ),
            (
                "同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
                True,
            ),
        )

    def test_inherited_scope_reference_rejects_ambiguous_or_implicit_cue(
        self,
    ) -> None:
        self.assertEqual(
            contract.normalize_inherited_scope_reference(
                "色弱",
                ["色盲通常包含色弱。"],
            ),
            ("色弱", False),
        )
        self.assertEqual(
            contract.normalize_inherited_scope_reference(
                "色弱",
                ["同时，色弱考生应谨慎报考相关专业。"],
            ),
            ("色弱", False),
        )
        self.assertFalse(
            contract.inherited_scope_reference_matches_source(
                "上述第1条",
                ["除同轻度色觉异常外，还包括：地理科学。"],
            )
        )
        self.assertEqual(
            contract.normalize_inherited_scope_reference(
                "色弱",
                [
                    "除同轻度色弱外，还包括：化学。",
                    "除同重度色弱外，还包括：生物科学。",
                ],
            ),
            ("色弱", False),
        )


if __name__ == "__main__":
    unittest.main()
