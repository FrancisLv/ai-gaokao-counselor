from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import seed_llm_release


class SeedRuleUnitMajorScopeSchemaTests(unittest.TestCase):
    def test_source_unit_rule_schema_accepts_structured_scope_proposal(self) -> None:
        schema = seed_llm_release.rule_extract_units_schema()
        rule = schema["properties"]["units"]["items"]["properties"]["rules"][
            "items"
        ]

        self.assertIn("scope_basis", rule["required"])
        self.assertIn("major_names", rule["required"])
        self.assertIn("academic_unit_names", rule["required"])
        self.assertIn("special_plan_names", rule["required"])
        self.assertIn("applicable_provinces", rule["required"])
        self.assertIn("major_scope_items", rule["required"])
        self.assertIn("requirement", rule["required"])
        self.assertNotIn("expression", rule["required"])
        self.assertNotIn("scope", rule["required"])
        self.assertNotIn("scope", rule["properties"])
        self.assertNotIn("expression", rule["properties"])
        self.assertEqual(
            set(rule["properties"]),
            {
                "rule_key",
                "rule_type",
                "required_profile_fields",
                "requirement",
                "reason_code",
                "scope_basis",
                "major_names",
                "academic_unit_names",
                "special_plan_names",
                "applicable_provinces",
                "major_scope_items",
                "evidence",
            },
        )
        item = rule["properties"]["major_scope_items"]["items"]
        self.assertEqual(
            set(item["properties"]["relation"]["enum"]),
            {"DIRECT", "INHERITED", "EXCLUDED", "ALL_MAJORS"},
        )
        self.assertIn("inherits_from", item["properties"])
        self.assertNotIn("role", item["properties"]["evidence"]["items"]["properties"])


if __name__ == "__main__":
    unittest.main()
