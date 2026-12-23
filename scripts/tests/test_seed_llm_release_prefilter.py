from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
SCRIPT = SCRIPT_DIR / "seed_llm_release.py"
SPEC = importlib.util.spec_from_file_location(
    "seed_llm_release_prefilter",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class RulePrefilterSeedTests(unittest.TestCase):
    def test_context_prefilter_has_versioned_prompt_and_schema(self) -> None:
        self.assertEqual(
            MODULE.RULE_PREFILTER_PROMPT_VERSION_V5,
            "v5",
        )
        self.assertEqual(
            MODULE.RULE_PREFILTER_SCHEMA_VERSION_V2,
            "v2",
        )
        schema = MODULE.rule_prefilter_contexts_schema()
        self.assertFalse(schema["additionalProperties"])
        context_schema = schema["properties"]["contexts"]["items"]
        self.assertEqual(
            set(context_schema["required"]),
            {
                "context_id",
                "route",
                "confidence",
                "reason_code",
            },
        )
        self.assertEqual(
            context_schema["properties"]["context_id"]["pattern"],
            "^rcc_[0-9a-f]{24}$",
        )
        self.assertIn(
            "clause_contexts_json",
            MODULE.RULE_PREFILTER_USER_V5,
        )
        self.assertIn(
            "state=LOCKED",
            MODULE.RULE_PREFILTER_SYSTEM_V5,
        )
        self.assertIn(
            "每个 context_id",
            MODULE.RULE_PREFILTER_SYSTEM_V5,
        )

    def test_rule_extract_uses_deepseek_v41_flash_with_pro_fallback(
        self,
    ) -> None:
        route = MODULE.rule_extract_route_definition()

        self.assertEqual(route[0], "rule_extract")
        self.assertEqual(route[1], "rule-extract-deepseek-v1")
        self.assertEqual(route[2], "deepseek-flash")
        self.assertEqual(route[3], ["deepseek-v4-pro"])
        self.assertEqual(route[4], 16384)
        self.assertEqual(route[5], 120_000)
        self.assertEqual(route[6], 2)
        self.assertEqual(route[7], ("PUBLIC_DATA",))

    def test_prefilter_has_independent_prompt_schema_and_route(self) -> None:
        schema = MODULE.rule_prefilter_units_schema()

        self.assertEqual(
            MODULE.RULE_PREFILTER_PROMPT_KEY,
            "m8_rule_prefilter_units",
        )
        self.assertEqual(
            MODULE.RULE_PREFILTER_PROMPT_VERSION,
            "v3",
        )
        self.assertEqual(
            MODULE.RULE_PREFILTER_SCHEMA_KEY,
            "m8_rule_prefilter_units_v2",
        )
        self.assertFalse(schema["additionalProperties"])
        unit_schema = schema["properties"]["units"]["items"]
        self.assertEqual(
            set(unit_schema["required"]),
            {
                "unit_id",
                "route",
                "confidence",
                "reason_code",
            },
        )
        self.assertEqual(
            set(unit_schema["properties"]["route"]["enum"]),
            {"EXTRACT", "SAFE_SKIP"},
        )
        self.assertIn(
            "route=SAFE_SKIP 时 reason_code 只能是",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertIn(
            "NO_ELIGIBILITY_CONTENT",
            unit_schema["properties"]["reason_code"][
                "description"
            ],
        )
        self.assertFalse(unit_schema["additionalProperties"])
        self.assertNotIn("rules", unit_schema["properties"])
        self.assertNotIn("requirement", unit_schema["properties"])
        self.assertNotIn("expression", unit_schema["properties"])
        self.assertIn(
            "不得生成规则",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertIn(
            "SAFE_SKIP 仅用于",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertIn(
            "面向考生的报考资格条件、限制、禁止或风险提醒",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertIn(
            "纯程序、机构职责、招生计划编制",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertIn(
            "不要仅因出现",
            MODULE.RULE_PREFILTER_SYSTEM,
        )
        self.assertEqual(
            MODULE.prompt_digest(
                MODULE.RULE_PREFILTER_SYSTEM,
                MODULE.RULE_PREFILTER_USER,
            ),
            "85c330648256d69e2e3532ecb6dda109fa486d5f036da3217de1b8834f4c99b6",
        )
        self.assertEqual(
            MODULE.RULE_PREFILTER_PROMPT_VERSION_V4,
            "v4",
        )
        self.assertIn(
            "特殊计划、定向培养、地方优师计划",
            MODULE.RULE_PREFILTER_SYSTEM_V4,
        )
        self.assertIn(
            "录取后签订协议、拒签取消该计划录取资格",
            MODULE.RULE_PREFILTER_SYSTEM_V4,
        )
        self.assertIn(
            "应选择 SAFE_SKIP",
            MODULE.RULE_PREFILTER_SYSTEM_V4,
        )
        self.assertIn(
            "一旦原文出现上述任一向考生的资格条件或限制，必须选择 EXTRACT",
            MODULE.RULE_PREFILTER_SYSTEM_V4,
        )

        route = MODULE.prefilter_route_definition()
        self.assertEqual(route[0], "rule_prefilter")
        self.assertEqual(route[2], "deepseek-flash")
        self.assertEqual(route[3], [])
        self.assertEqual(route[4], 2048)
        self.assertEqual(route[7], ("PUBLIC_DATA",))


if __name__ == "__main__":
    unittest.main()
