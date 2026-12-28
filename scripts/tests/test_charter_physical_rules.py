from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "charter_physical_rules.py"
sys.path.insert(0, str(SCRIPT_PATH.parent))
import province_adapter

SPEC = importlib.util.spec_from_file_location("charter_physical_rules", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def plan_row(
    category: str,
    group: str,
    code: str,
    name: str,
    note: str = "",
) -> dict:
    return {
        "category": category,
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "major_note": note,
    }


class CharterPhysicalRuleTests(unittest.TestCase):
    def test_suppresses_compound_model_rule_covering_deterministic_conditions(
        self,
    ) -> None:
        quote = (
            "化学、材料类、生物科学、生物技术专业"
            "不招收色弱、色盲考生。"
        )

        def deterministic_rule(
            rule_key: str,
            value: str,
        ) -> dict:
            return {
                "normalized_rule": {
                    "rule_key": rule_key,
                    "rule_type": "PHYSICAL_RESTRICTION",
                    "expression": {
                        "op": "EQ",
                        "field": "physical_exam.color_vision",
                        "value": value,
                    },
                    "major_names": [
                        "化学",
                        "材料类",
                        "生物科学",
                        "生物技术",
                    ],
                    "evidence": [
                        {
                            "role": "CONDITION",
                            "quote": quote,
                        }
                    ],
                },
                "compile_status": "VALID",
                "source_priority": 0,
            }

        deterministic = [
            deterministic_rule(
                "charter_color_weak_1001_2025",
                "COLOR_WEAK",
            ),
            deterministic_rule(
                "charter_color_blind_1001_2025",
                "COLOR_BLIND",
            ),
        ]
        compound = {
            "normalized_rule": {
                "rule_key": "model-compound-color",
                "rule_type": "PHYSICAL_RESTRICTION",
                "major_names": [
                    "化学",
                    "材料类",
                    "生物科学",
                    "生物技术",
                ],
                "requirement": {
                    "kind": "ALL",
                    "requirements": [
                        {
                            "kind": "FORBIDDEN_VALUES",
                            "field": "physical_exam.color_vision",
                            "values": [
                                "COLOR_WEAK",
                                "COLOR_BLIND",
                            ],
                        },
                        {
                            "kind": "FORBIDDEN_VALUES",
                            "field": (
                                "physical_exam.color_discrimination"
                            ),
                            "values": ["IMPAIRED"],
                        },
                    ],
                },
                "evidence": [
                    {
                        "role": "CONDITION",
                        "quote": quote,
                    }
                ],
            },
            "compile_status": "NEEDS_REVIEW",
            "source_priority": 10,
        }

        merged = MODULE.hybridize_physical_scope_candidates(
            [compound],
            deterministic,
            defer_plan_binding=True,
        )
        result = MODULE.suppress_conflicting_llm_physical_candidates(
            merged,
            deterministic,
        )

        self.assertEqual(
            {
                candidate["normalized_rule"]["rule_key"]
                for candidate in result
            },
            {
                "charter_color_weak_1001_2025",
                "charter_color_blind_1001_2025",
            },
        )

    def test_hybrid_scope_merges_only_source_supported_llm_names(self) -> None:
        expression = {
            "op": "EQ",
            "field": "physical_exam.color_vision",
            "value": "COLOR_WEAK",
        }
        deterministic = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {
                        "category": "物理类",
                        "major_codes": ["1", "2"],
                    },
                    "major_names": ["应用化学", "化学工程与工艺"],
                    "major_scope_items": [
                        {
                            "relation": "DIRECT",
                            "source_name": "应用化学",
                            "proposer": "DETERMINISTIC",
                        },
                        {
                            "relation": "DIRECT",
                            "source_name": "化学工程与工艺",
                            "proposer": "DETERMINISTIC",
                        },
                    ],
                },
                "compile_status": "PENDING",
            }
        ]
        llm = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {"major_codes": ["1", "2", "3"]},
                    "major_names": [
                        "应用化学",
                        "化学工程与工艺",
                        "交通运输类",
                    ],
                    "evidence": [
                        {
                            "role": "MAJOR_SCOPE",
                            "quote": (
                                "应用化学、化学工程与工艺、"
                                "交通运输类专业。"
                            ),
                        }
                    ],
                },
                "compile_status": "VALID",
            }
        ]

        result = MODULE.hybridize_physical_scope_candidates(
            llm,
            deterministic,
            plan_rows=[
                plan_row("物理类", "（01）", "1", "应用化学"),
                plan_row("物理类", "（01）", "2", "化学工程与工艺"),
                plan_row("物理类", "（01）", "3", "交通运输类"),
            ],
        )

        self.assertEqual(len(result), 1)
        rule = result[0]["normalized_rule"]
        self.assertEqual(
            rule["major_names"],
            ["应用化学", "化学工程与工艺", "交通运输类"],
        )
        self.assertEqual(
            rule["scope"]["major_codes"],
            ["1", "2", "3"],
        )
        self.assertEqual(
            rule["major_scope_status"],
            "HYBRID_ADDED_LLM",
        )
        self.assertEqual(
            {
                item["source_name"]: item["proposer"]
                for item in rule["major_scope_items"]
            },
            {
                "应用化学": "HYBRID",
                "化学工程与工艺": "HYBRID",
                "交通运输类": "LLM",
            },
        )

    def test_hybrid_scope_blocks_llm_name_without_scope_evidence(self) -> None:
        expression = {
            "op": "EQ",
            "field": "physical_exam.color_vision",
            "value": "COLOR_WEAK",
        }
        deterministic = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {"major_codes": ["1"]},
                    "major_names": ["应用化学"],
                    "major_scope_items": [],
                },
                "compile_status": "PENDING",
            }
        ]
        llm = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {"major_codes": ["1", "9"]},
                    "major_names": ["应用化学", "视觉传达设计"],
                    "evidence": [
                        {
                            "role": "MAJOR_SCOPE",
                            "quote": "应用化学专业。",
                        }
                    ],
                },
                "compile_status": "VALID",
            }
        ]

        result = MODULE.hybridize_physical_scope_candidates(
            llm,
            deterministic,
        )

        rule = result[0]["normalized_rule"]
        self.assertEqual(rule["major_names"], ["应用化学"])
        self.assertEqual(rule["major_scope_status"], "NEEDS_REVIEW")
        self.assertEqual(result[0]["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "视觉传达设计",
            result[0]["compile_reason"],
        )

    def test_hybrid_scope_rejects_split_residue_from_model_scope(self) -> None:
        expression = {
            "op": "EQ",
            "field": "physical_exam.color_vision",
            "value": "COLOR_BLIND",
        }
        quote = (
            "管理科学与工程类（工程管理、大数据管理与应用）、"
            "公共管理类（公共事业管理、行政管理）各专业。"
        )
        deterministic = [
            {
                "normalized_rule": {
                    "rule_key": "deterministic-clean",
                    "expression": expression,
                    "scope": {"major_codes": ["52", "53"]},
                    "major_names": ["工程管理", "大数据管理与应用"],
                    "major_scope_items": [
                        {
                            "relation": "DIRECT",
                            "source_name": "工程管理",
                            "proposer": "DETERMINISTIC",
                        },
                        {
                            "relation": "DIRECT",
                            "source_name": "大数据管理与应用",
                            "proposer": "DETERMINISTIC",
                        },
                    ],
                },
                "compile_status": "PENDING",
            }
        ]
        llm = [
            {
                "normalized_rule": {
                    "rule_key": "llm-malformed",
                    "expression": expression,
                    "scope": {"major_codes": ["52", "53"]},
                    "major_names": [
                        "管理科学与工程类(工程管理",
                        "大数据管理与应用)",
                        "公共管理类(公共事业管理",
                        "行政管理)各",
                    ],
                    "major_scope_items": [
                        {
                            "relation": "DIRECT",
                            "source_name": name,
                            "proposer": "LLM",
                            "evidence": [
                                {
                                    "role": "MAJOR_SCOPE",
                                    "quote": quote,
                                }
                            ],
                        }
                        for name in (
                            "管理科学与工程类(工程管理",
                            "大数据管理与应用)",
                            "公共管理类(公共事业管理",
                            "行政管理)各",
                        )
                    ],
                },
                "compile_status": "VALID",
            }
        ]

        result = MODULE.hybridize_physical_scope_candidates(
            llm,
            deterministic,
        )

        rule = result[0]["normalized_rule"]
        self.assertEqual(
            rule["major_names"],
            ["工程管理", "大数据管理与应用"],
        )
        self.assertEqual(rule["major_scope_status"], "NEEDS_REVIEW")
        self.assertFalse(
            any(
                ")" in name or "）" in name or name.endswith("各")
                for name in rule["major_names"]
            )
        )

    def test_hybrid_scope_applies_verified_exclusion_before_plan_binding(
        self,
    ) -> None:
        expression = {
            "op": "EQ",
            "field": "physical_exam.color_vision",
            "value": "COLOR_WEAK",
        }
        deterministic = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {
                        "category": "物理类",
                        "major_codes": ["1", "2"],
                    },
                    "major_names": ["应用化学", "化学工程与工艺"],
                    "major_scope_items": [
                        {
                            "relation": "DIRECT",
                            "source_name": "应用化学",
                            "proposer": "DETERMINISTIC",
                        },
                        {
                            "relation": "DIRECT",
                            "source_name": "化学工程与工艺",
                            "proposer": "DETERMINISTIC",
                        },
                    ],
                },
                "compile_status": "VALID",
            }
        ]
        quote = "应用化学专业；化学工程与工艺专业除外。"
        llm = [
            {
                "normalized_rule": {
                    "expression": expression,
                    "scope": {
                        "major_codes": ["1", "2"],
                    },
                    "major_names": ["应用化学"],
                    "major_scope_items": [
                        {
                            "relation": "DIRECT",
                            "source_name": "应用化学",
                            "proposer": "LLM",
                            "evidence": [
                                {"quote": quote, "role": "MAJOR_SCOPE"}
                            ],
                        },
                        {
                            "relation": "EXCLUDED",
                            "source_name": "化学工程与工艺",
                            "proposer": "LLM",
                            "evidence": [
                                {"quote": quote, "role": "EXCEPTION"}
                            ],
                        },
                    ],
                },
                "compile_status": "VALID",
            }
        ]

        result = MODULE.hybridize_physical_scope_candidates(
            llm,
            deterministic,
            plan_rows=[
                plan_row("物理类", "（01）", "1", "应用化学"),
                plan_row("物理类", "（01）", "2", "化学工程与工艺"),
            ],
        )

        rule = result[0]["normalized_rule"]
        self.assertEqual(rule["major_names"], ["应用化学"])
        self.assertEqual(rule["scope"]["major_codes"], ["1"])
        self.assertEqual(
            rule["excluded_major_names"],
            ["化学工程与工艺"],
        )
        self.assertEqual(
            rule["major_scope_status"],
            "HYBRID_ADDED_LLM",
        )
        self.assertEqual(result[0]["compile_status"], "VALID")

    def test_color_major_lists_drop_sentence_context_and_suffixes(self) -> None:
        text = (
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "应用化学、化学工程与工艺、设计艺术类专业；\n"
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除上述第1条（色弱）不能录取专业外，"
            "还包括无机非金属材料工程、交通运输类专业；\n"
            "3.不能准确识别红、黄、绿、兰、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括国际经济与贸易、金融学、会计学、财务管理、"
            "数字经济、工商管理、市场营销、工程管理。"
            "不能准确在显示器上识别红、黄、绿、兰、紫各颜色中任何一种"
            "颜色的数码、字母者不能录取到计算机类专业。"
        )

        weak = MODULE._line_major_names(
            text,
            ("色弱", "轻度色觉异常"),
            exclude_keywords=(
                "不能准确识别",
                "显示器",
                "俗称色盲",
                "色觉异常II度",
                "色觉异常Ⅱ度",
            ),
        )
        blind_extra = MODULE._line_major_names(
            text,
            ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
            exclude_keywords=("不能准确识别", "显示器", "俗称色弱"),
        )
        discrimination_extra = MODULE._line_major_names(
            text,
            ("不能准确识别", "不能准确在显示器上识别"),
        )

        self.assertEqual(
            weak,
            ["应用化学", "化学工程与工艺", "设计艺术类"],
        )
        self.assertEqual(
            blind_extra,
            ["无机非金属材料工程", "交通运输类"],
        )
        self.assertEqual(
            discrimination_extra,
            [
                "国际经济与贸易",
                "金融学",
                "会计学",
                "财务管理",
                "数字经济",
                "工商管理",
                "市场营销",
                "工程管理",
                "计算机类",
            ],
        )

    def test_parenthesized_major_class_lists_expand_without_residue(
        self,
    ) -> None:
        text = (
            "1．轻度色觉异常(俗称色弱)不能录取的专业：以颜色波长作为严格"
            "技术标准的化学类（化学、应用化学）、化工与制药类（化学工程"
            "与工艺）、药学类、生物科学类（生物科学）、生物工程、心理学、"
            "应用心理学、食品科学与工程、材料化学、过程装备与控制工程、"
            "学前教育、特殊教育各专业。\n"
            "2．色觉异常II度(俗称色盲)不能录取的专业，除同轻度色觉异常外，"
            "还包括美术学、绘画、艺术设计、环境设计、产品设计、视觉传达"
            "设计、动画、博物馆学、应用物理学、地理科学、材料物理等专业。\n"
            "3．不能准确识别红、黄、绿、兰、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业：除同轻度色觉"
            "异常、色觉异常II度两类列出专业外，还包括经济学类（经济学）、"
            "管理科学与工程类（工程管理、大数据管理与应用）、工商管理类"
            "（文化产业管理、工商管理、会计学）、公共管理类（公共事业管理、"
            "行政管理）各专业。不能准确在显示器上识别红、黄、绿、兰、紫各"
            "颜色中任何一种颜色的数码、字母者不能录取到计算机科学与技术"
            "等专业。"
        )

        weak = MODULE._line_major_names(
            text,
            ("色弱", "轻度色觉异常"),
            exclude_keywords=(
                "不能准确识别",
                "显示器",
                "俗称色盲",
                "色觉异常II度",
                "色觉异常Ⅱ度",
            ),
        )
        discrimination = MODULE._line_major_names(
            text,
            ("不能准确识别", "不能准确在显示器上识别"),
        )

        self.assertEqual(
            weak,
            [
                "化学",
                "应用化学",
                "化学工程与工艺",
                "药学类",
                "生物科学",
                "生物工程",
                "心理学",
                "应用心理学",
                "食品科学与工程",
                "材料化学",
                "过程装备与控制工程",
                "学前教育",
                "特殊教育",
            ],
        )
        self.assertEqual(
            discrimination,
            [
                "经济学",
                "工程管理",
                "大数据管理与应用",
                "文化产业管理",
                "工商管理",
                "会计学",
                "公共事业管理",
                "行政管理",
                "计算机科学与技术",
            ],
        )
        self.assertFalse(
            any(
                ")" in name or "）" in name or name.endswith("各")
                for name in (*weak, *discrimination)
            )
        )
        self.assertEqual(
            MODULE._split_major_names(
                "还包括经济学类（包含专业:经济学）"
            ),
            ["经济学"],
        )
        self.assertEqual(
            MODULE._split_major_names(
                "文科试验班类（生命科学）"
            ),
            ["文科试验班类(生命科学)"],
        )
        self.assertEqual(
            MODULE._line_major_names(
                "报考要求如下，管理科学与工程类（工程管理，"
                "大数据管理与应用）不招收色盲考生。",
                ("色盲", "色觉异常II度"),
            ),
            ["工程管理", "大数据管理与应用"],
        )

    def test_contained_major_notes_preserve_nested_parentheses(
        self,
    ) -> None:
        self.assertEqual(
            MODULE._contained_majors(
                {
                    "major_name": "化学类",
                    "major_note": (
                        "（包含专业:化学（师范）、应用化学）"
                    ),
                }
            ),
            ["化学(师范)", "应用化学"],
        )
        self.assertEqual(
            MODULE._contained_majors(
                {
                    "major_name": "心理学类",
                    "major_note": (
                        "（包含专业:心理学（师范）、应用心理学）"
                    ),
                }
            ),
            ["心理学(师范)", "应用心理学"],
        )
        self.assertEqual(
            MODULE._contained_majors(
                {
                    "major_name": "工商管理类",
                    "major_note": (
                        "（包含工商管理、会计学、大数据管理与应用"
                        "三个专业方向）"
                    ),
                }
            ),
            ["工商管理", "会计学", "大数据管理与应用"],
        )

    def test_explicit_all_major_complement_is_parenthesis_aware(
        self,
    ) -> None:
        text = (
            "学校2025年招生专业中除公共事业管理、健康服务与管理、"
            "健康服务与管理（中外合作办学）、法学、养老服务管理、"
            "大数据管理与应用、知识产权、运动康复、医疗保险等专业外，"
            "其余专业均不接收色盲色弱考生就读。"
        )

        groups = MODULE.explicit_all_major_complement_groups(text)

        self.assertEqual(
            groups,
            (
                (
                    "公共事业管理",
                    "健康服务与管理",
                    "健康服务与管理(中外合作办学)",
                    "法学",
                    "养老服务管理",
                    "大数据管理与应用",
                    "知识产权",
                    "运动康复",
                    "医疗保险",
                ),
            ),
        )
        self.assertEqual(
            MODULE.explicit_all_major_complement_groups(
                "除此以外，其他专业不作限制。"
            ),
            (),
        )

    def test_extracts_color_restrictions_with_exact_plan_major_codes(self) -> None:
        text = (
            "1.轻度色觉异常(俗称色弱)不能录取的专业："
            "理科试验班(生命科学)、农学、园艺、动物医学、中兽医学、"
            "兽医公共卫生、化学、应用化学等专业。\n"
            "2.色觉异常II度(俗称色盲)不能录取的专业，"
            "除同轻度色觉异常外，还包括应用气象学等专业。\n"
            "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括国际经济与贸易、金融学、工商管理、会计学、"
            "大数据管理与应用、电子商务、农林经济管理、"
            "公共事业管理等专业。"
            "不能准确在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种"
            "颜色的数码、字母者不能录取到计算机科学与技术等专业。"
        )
        chunk = {
            "doc_id": "doc-1",
            "chunk_id": "chunk-physical",
            "section_path": "体检要求",
            "text": text,
            "text_sha256": "a" * 64,
            "province": "湖南",
            "application_year": 2025,
            "batch": "普通本科批",
            "university_id": 2578,
        }
        rows = [
            plan_row("物理类", "（103）", "16", "农学"),
            plan_row("物理类", "（103）", "18", "园艺"),
            plan_row(
                "物理类",
                "（103）",
                "21",
                "动物医学类",
                "（包含专业:动物医学、中兽医学、兽医公共卫生）",
            ),
            plan_row(
                "物理类",
                "（103）",
                "27",
                "理科试验班类",
                "（生命科学）（包含专业:生物科学类、农学、园艺）",
            ),
            plan_row(
                "物理类",
                "（103）",
                "29",
                "化学类",
                "（包含专业:化学、应用化学）",
            ),
            plan_row(
                "物理类",
                "（103）",
                "34",
                "计算机类",
                "（包含专业:计算机科学与技术、数据科学与大数据技术）",
            ),
            plan_row(
                "物理类",
                "（103）",
                "37",
                "环境科学与工程类",
                "（包含专业:应用气象学、生态学、资源环境科学、环境工程）",
            ),
            plan_row(
                "历史类",
                "（101）",
                "7",
                "经济学类",
                "（包含专业:国际经济与贸易、金融学、农林经济管理）",
            ),
            plan_row(
                "历史类",
                "（101）",
                "12",
                "工商管理类",
                "（包含工商管理、会计学、大数据管理与应用三个专业方向）",
            ),
            plan_row("历史类", "（102）", "14", "公共事业管理"),
            plan_row("历史类", "（102）", "15", "电子商务"),
        ]

        candidates = MODULE.derive_physical_restriction_candidates(
            chunk=chunk,
            plan_rows=rows,
            province_adapter=province_adapter.load_province_adapter("湖南", 2025),
        )

        self.assertEqual(len(candidates), 4)
        by_field = {
            (
                candidate["normalized_rule"]["expression"]["value"],
                candidate["normalized_rule"]["scope"]["category"],
            ): candidate
            for candidate in candidates
        }
        weak = by_field[("COLOR_WEAK", "物理类")]
        blind = by_field[("COLOR_BLIND", "物理类")]
        discrimination_physics = by_field[("IMPAIRED", "物理类")]
        discrimination_history = by_field[("IMPAIRED", "历史类")]
        self.assertEqual(
            weak["normalized_rule"]["scope"]["batch"],
            "本科批",
        )

        self.assertEqual(
            weak["normalized_rule"]["scope"]["major_codes"],
            ["16", "18", "21", "27", "29"],
        )
        self.assertEqual(
            blind["normalized_rule"]["scope"]["major_codes"],
            ["16", "18", "21", "27", "29"],
        )
        blind_scope_items = {
            item["source_name"]: item["relation"]
            for item in blind["normalized_rule"]["major_scope_items"]
        }
        self.assertEqual(
            blind_scope_items["动物医学"],
            "INHERITED",
        )
        self.assertEqual(
            blind_scope_items["应用气象学"],
            "DIRECT",
        )
        self.assertEqual(
            discrimination_history["normalized_rule"]["scope"]["major_codes"],
            ["7", "12", "14", "15"],
        )
        self.assertEqual(
            discrimination_physics["normalized_rule"]["scope"]["major_codes"],
            ["16", "18", "21", "27", "29"],
        )
        for candidate in candidates:
            self.assertEqual(candidate["compile_status"], "PENDING")
            self.assertNotIn(
                "subjects",
                candidate["normalized_rule"]["required_profile_fields"],
            )

    def test_extracts_all_color_conditions_from_one_paragraph(self) -> None:
        weak_names = [
            "化学",
            "应用化学",
            "生物工程",
            "生物制药",
            "生物医学工程（中外合作办学）",
            "智能医学工程",
            "资源循环科学与工程",
            "环境工程",
            "过程装备与控制工程",
        ]
        blind_extra = [
            "环境设计",
            "视觉传达设计",
            "应用物理学",
            "材料物理",
            "矿物加工工程",
            "冶金工程",
        ]
        discrimination_extra = [
            "金融学",
            "经济学",
            "信息管理与信息系统",
            "工业工程",
            "工商管理",
            "市场营销",
            "会计学",
            "公共事业管理",
            "行政管理",
            "土地资源管理",
        ]
        screen_names = ["计算机科学与技术"]
        text = (
            "第十条 体检要求。根据专业培养的实际要求，"
            "有以下情况者有关专业不予录取，其中，"
            "轻度色觉异常（俗称色弱）不予录取的专业，包含"
            + "、".join(weak_names)
            + "等专业。"
            "色觉异常II度（俗称色盲）不予录取的专业，"
            "除同轻度色觉异常外，还包含"
            + "、".join(blind_extra)
            + "等专业。"
            "不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业，"
            "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，还包括"
            + "、".join(discrimination_extra)
            + "等专业。"
            "不能准确在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种"
            "颜色的数码、字母者不能录取到"
            + "、".join(screen_names)
            + "等专业。"
        )
        chunk = {
            "doc_id": "charter:neu",
            "chunk_id": "charter:neu:001",
            "section_path": "第四章 录取原则 > 第十条",
            "text": text,
            "text_sha256": "b" * 64,
            "province": "湖南",
            "application_year": 2025,
            "batch": "本科批",
            "university_id": 277,
        }
        all_names = (
            weak_names
            + blind_extra
            + discrimination_extra
            + screen_names
        )
        rows = [
            plan_row("物理类", "（105）", str(index), name)
            for index, name in enumerate(all_names, start=1)
        ]

        candidates = MODULE.derive_physical_restriction_candidates(
            chunk=chunk,
            plan_rows=rows,
            province_adapter=province_adapter.load_province_adapter(
                "湖南",
                2025,
            ),
        )

        by_value = {
            candidate["normalized_rule"]["expression"]["value"]: candidate
            for candidate in candidates
        }
        normalize = lambda name: name.replace("（", "(").replace("）", ")")
        self.assertEqual(
            set(by_value),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        self.assertEqual(
            set(by_value["COLOR_WEAK"]["normalized_rule"]["major_names"]),
            {normalize(name) for name in weak_names},
        )
        self.assertEqual(
            set(by_value["COLOR_BLIND"]["normalized_rule"]["major_names"]),
            {normalize(name) for name in weak_names + blind_extra},
        )
        self.assertEqual(
            set(by_value["IMPAIRED"]["normalized_rule"]["major_names"]),
            {normalize(name) for name in all_names},
        )
        for candidate in candidates:
            for name in candidate["normalized_rule"]["major_names"]:
                self.assertFalse(name.endswith("等"))

    def test_extracts_color_rules_from_enrollment_recruitment_wording(
        self,
    ) -> None:
        text = (
            "2.化学、材料类、生物科学、生物技术专业"
            "不招收色弱、色盲考生。"
        )
        chunk = {
            "doc_id": "charter:cqnu",
            "chunk_id": "charter:cqnu:039",
            "section_path": "第四章 报考条件 > 第十一条",
            "text": text,
            "text_sha256": "c" * 64,
            "province": "湖南",
            "application_year": 2025,
            "batch": "本科批",
            "university_id": 655,
        }

        candidates = MODULE.derive_physical_restriction_candidates(
            chunk=chunk,
            plan_rows=[],
        )

        by_value = {
            candidate["normalized_rule"]["expression"]["value"]: candidate
            for candidate in candidates
        }
        self.assertEqual(
            set(by_value),
            {"COLOR_WEAK", "COLOR_BLIND"},
        )
        for value in ("COLOR_WEAK", "COLOR_BLIND"):
            rule = by_value[value]["normalized_rule"]
            self.assertEqual(
                rule["major_names"],
                ["化学", "材料类", "生物科学", "生物技术"],
            )

    def test_extracts_required_color_vision_from_bjtu_article_18(
        self,
    ) -> None:
        text = (
            "第十八条 体检标准参照执行教育部、原卫生部、中国残疾人"
            "联合会制定的《普通高等学校招生体检工作指导意见》（简称"
            "“指导意见”）及有关补充规定，对指导意见中第一条列出的"
            "六类疾病者不予录取；所有艺术类专业、交通运输（中外合作办学）"
            "专业要求无色盲，能准确识别红、黄、绿、蓝、紫各种颜色中"
            "任何一种颜色的导线、按键、信号灯、几何图形；纳米材料与技术"
            "（中外合作办学）、环境工程（中外合作办学）专业要求无色盲"
            "色弱，能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色"
            "的导线、按键、信号灯、几何图形。"
        )
        chunk = {
            "doc_id": "charter:bjtu",
            "chunk_id": "charter:bjtu:018",
            "section_path": "第四章 录取规则 > 第十八条",
            "text": text,
            "text_sha256": "d" * 64,
            "province": "湖南",
            "application_year": 2025,
            "batch": "本科批",
            "university_id": 2321,
        }

        candidates = MODULE.derive_physical_restriction_candidates(
            chunk=chunk,
            plan_rows=[],
        )

        by_value = {
            candidate["normalized_rule"]["expression"]["value"]: (
                candidate["normalized_rule"]
            )
            for candidate in candidates
        }
        self.assertEqual(
            set(by_value),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        self.assertEqual(
            by_value["COLOR_WEAK"]["major_names"],
            [
                "纳米材料与技术(中外合作办学)",
                "环境工程(中外合作办学)",
            ],
        )
        expected_blind_names = [
            "艺术类",
            "交通运输(中外合作办学)",
            "纳米材料与技术(中外合作办学)",
            "环境工程(中外合作办学)",
        ]
        self.assertEqual(
            by_value["COLOR_BLIND"]["major_names"],
            expected_blind_names,
        )
        self.assertEqual(
            by_value["IMPAIRED"]["major_names"],
            expected_blind_names,
        )


if __name__ == "__main__":
    unittest.main()
