from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
SCRIPT = SCRIPT_DIR / "seed_llm_release.py"
SPEC = importlib.util.spec_from_file_location("seed_llm_release_rule_units", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class RuleUnitsSchemaTests(unittest.TestCase):
    def test_reextract_v14_prompt_preserves_context_and_target_scope(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.RULE_REEXTRACT_UNITS_PROMPT_VERSION_V14,
            "v14",
        )
        self.assertIn(
            "{{clause_contexts_json}}",
            MODULE.RULE_REEXTRACT_UNITS_USER_V14,
        )
        self.assertIn(
            "{{feedback_context}}",
            MODULE.RULE_REEXTRACT_UNITS_USER_V14,
        )
        self.assertIn(
            "requested=true",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "requested=false",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "不得返回或修改",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "CONTEXT_SIZE_FALLBACK",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V14,
        )

    def test_v9_schema_allows_complete_clause_contexts_over_batch_size(
        self,
    ) -> None:
        legacy = MODULE.rule_extract_units_schema()
        clause_context = MODULE.rule_extract_units_schema(
            max_units=None,
        )

        self.assertEqual(
            legacy["properties"]["units"]["maxItems"],
            32,
        )
        self.assertNotIn(
            "maxItems",
            clause_context["properties"]["units"],
        )

    def test_rule_units_context_prompt_is_versioned_for_clause_contexts(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_PROMPT_VERSION_V14,
            "v14",
        )
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_SCHEMA_KEY_V9,
            "m8_rule_extract_units_v9",
        )
        self.assertIn(
            "{{clause_contexts_json}}",
            MODULE.RULE_EXTRACT_UNITS_USER_V14,
        )
        self.assertIn(
            "state=OPEN",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "state=LOCKED",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "requested=true",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "requested=false",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "不得返回 LOCKED 成员",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "fallback_reason=CONTEXT_SIZE_FALLBACK",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "split_index=null",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "requested=false",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )
        self.assertIn(
            "不能把降级片段当作完整条款",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V14,
        )

    def test_rule_units_prompt_decouples_school_rules_from_plan_mapping(
        self,
    ) -> None:
        self.assertNotIn(
            "{{candidate_plan}}",
            MODULE.RULE_EXTRACT_UNITS_USER,
        )
        self.assertNotIn(
            "招生计划候选专业映射",
            MODULE.RULE_EXTRACT_UNITS_USER,
        )
        self.assertIn(
            "不得因为缺少专业代码、专业组或招生计划专业",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "镜片度数没有对应受控画像字段",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "scope_basis=SPECIAL_PLAN",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "major_names 必须为空数组",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "{{validation_feedback}}",
            MODULE.RULE_EXTRACT_UNITS_USER,
        )
        self.assertIn(
            "inherits_from 必须逐字复制",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "只写被承接对象名称",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )

    def test_rule_units_schema_requires_one_structured_unit_result(self) -> None:
        self.assertEqual(MODULE.RULE_EXTRACT_UNITS_PROMPT_VERSION, "v11")
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_SCHEMA_KEY,
            "m8_rule_extract_units_v8",
        )
        schema = MODULE.rule_extract_units_schema()

        self.assertEqual(schema["required"], ["units"])
        self.assertFalse(schema["additionalProperties"])
        unit_schema = schema["properties"]["units"]["items"]
        self.assertEqual(
            set(unit_schema["required"]),
            {
                "unit_id",
                "disposition",
                "rules",
                "advisories",
                "review_note",
            },
        )
        self.assertFalse(unit_schema["additionalProperties"])
        self.assertEqual(
            set(
                unit_schema["properties"]["disposition"]["enum"]
            ),
            {"RULE", "ADVISORY", "NOT_RELEVANT", "UNSUPPORTED"},
        )
        rule_schema = unit_schema["properties"]["rules"]["items"]
        inherited_scope_schema = rule_schema["properties"][
            "major_scope_items"
        ]["items"]["properties"]["inherits_from"]
        self.assertIn(
            "显式承接片段",
            inherited_scope_schema["description"],
        )
        self.assertIn("evidence", rule_schema["required"])
        self.assertIn("major_scope_items", rule_schema["required"])
        self.assertIn("academic_unit_names", rule_schema["required"])
        self.assertIn("special_plan_names", rule_schema["required"])
        self.assertIn("applicable_provinces", rule_schema["required"])
        self.assertIn("requirement", rule_schema["required"])
        self.assertNotIn("expression", rule_schema["properties"])
        requirement_schema = schema["$defs"]["requirement"]
        requirement_kinds = {
            kind
            for variant in requirement_schema["oneOf"]
            for kind in variant["properties"]["kind"].get("enum", [])
        }
        self.assertEqual(
            requirement_kinds,
            {
                "ALLOWED_VALUES",
                "FORBIDDEN_VALUES",
                "MIN_VALUE",
                "MAX_VALUE",
                "ALL",
                "ANY",
            },
        )

        evidence_schema = rule_schema["properties"]["evidence"]["items"]
        self.assertEqual(
            set(evidence_schema["properties"]["role"]["enum"]),
            {
                "CONDITION",
                "MAJOR_SCOPE",
                "APPLICABILITY",
                "EXCEPTION",
                "SUPPORT",
            },
        )
        self.assertIn(
            "single_subject_scores.外语",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "special_plan_names",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "NAMED_ACADEMIC_UNITS",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "academic_unit_names",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "applicable_provinces",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "role=APPLICABILITY",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn("MAJOR_SCOPE", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("major_scope_items", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("inherits_from", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn(
            "scope_basis 为 NAMED_MAJORS",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        advisory_schema = unit_schema["properties"]["advisories"]["items"]
        self.assertEqual(
            set(advisory_schema["properties"]["kind"]["enum"]),
            {"HEALTH", "LANGUAGE"},
        )
        self.assertEqual(
            set(advisory_schema["properties"]["scope_basis"]["enum"]),
            {
                "NAMED_MAJORS",
                "ALL_MAJORS_EXPLICIT",
                "POLICY_SCOPED",
            },
        )
        self.assertIn("POLICY_SCOPED", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn(
            "LANGUAGE 用于外语语种、英文教材、英语授课、双语教学等语言提醒",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertIn("requirement", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("ALLOWED_VALUES", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("FORBIDDEN_VALUES", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("MIN_VALUE", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn("MAX_VALUE", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
        self.assertIn(
            "不得输出 expression",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM,
        )
        self.assertEqual(
            set(advisory_schema["required"]),
            {
                "kind",
                "condition_text",
                "scope_basis",
                "major_names",
                "audience_field",
                "audience_values",
                "evidence",
            },
        )
        self.assertEqual(
            MODULE.prompt_digest(
                MODULE.RULE_EXTRACT_UNITS_SYSTEM,
                MODULE.RULE_EXTRACT_UNITS_USER,
            ),
            "822579d265773438526492d3e18822b9a5ab844307a60d399394cb866db13d80",
        )
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_PROMPT_VERSION_V12,
            "v12",
        )
        self.assertIn(
            "录取后签订协议、拒签取消该计划录取资格",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V12,
        )
        self.assertIn(
            "必须返回 NOT_RELEVANT",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V12,
        )
        self.assertIn(
            "专业组/代码映射不属于本阶段失败原因",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V12,
        )
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_PROMPT_VERSION_V13,
            "v13",
        )
        self.assertIn(
            "录取后专业分流、转专业、入学后修读或校内培养安排",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V13,
        )
        self.assertIn(
            "ALL_MAJORS_EXPLICIT",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V13,
        )
        self.assertIn(
            "不得映射成录取阶段 SUBJECT_REQUIREMENT 硬规则",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V13,
        )

    def test_reextract_units_prompt_separates_advisory_from_missing_rule(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.RULE_REEXTRACT_UNITS_PROMPT_VERSION,
            "v12",
        )
        self.assertEqual(
            MODULE.RULE_REEXTRACT_UNITS_PROMPT_VERSION_V13,
            "v13",
        )
        self.assertEqual(
            MODULE.prompt_digest(
                MODULE.RULE_REEXTRACT_UNITS_SYSTEM,
                MODULE.RULE_REEXTRACT_UNITS_USER,
            ),
            "f74dd9a27c2bed72670bf3031de9d5513764e0f570478e6dccc9164fb328bc51",
        )
        self.assertIn(
            "MISSING_ADVISORY",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "不得强行形成 RULE",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM,
        )
        self.assertIn(
            "必须返回 NOT_RELEVANT",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V13,
        )

    def test_v15_prompts_describe_parent_child_context_v3(self) -> None:
        self.assertEqual(
            MODULE.RULE_EXTRACT_UNITS_PROMPT_VERSION_V15,
            "v15",
        )
        self.assertEqual(
            MODULE.RULE_REEXTRACT_UNITS_PROMPT_VERSION_V15,
            "v15",
        )
        self.assertIn(
            "父标题、连续编号子项和嵌套子项",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V15,
        )
        self.assertIn(
            "同一个 context_id",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V15,
        )
        self.assertIn(
            "不得只依据当前 unit 的文本",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V15,
        )
        self.assertIn(
            "requested=true",
            MODULE.RULE_EXTRACT_UNITS_SYSTEM_V15,
        )
        self.assertIn(
            "父标题、连续编号子项和嵌套子项",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V15,
        )
        self.assertIn(
            "不得返回或修改",
            MODULE.RULE_REEXTRACT_UNITS_SYSTEM_V15,
        )


if __name__ == "__main__":
    unittest.main()
