from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import seed_llm_release


class SeedRuleUnitMajorScopeSchemaTests(unittest.TestCase):
    def test_source_unit_rule_schema_accepts_names_and_basis_only(self) -> None:
        schema = seed_llm_release.rule_extract_units_schema()
        rule = schema["properties"]["units"]["items"]["properties"]["rules"][
            "items"
        ]

        self.assertIn("scope_basis", rule["required"])
        self.assertIn("major_names", rule["required"])
        self.assertNotIn("scope", rule["required"])
        self.assertNotIn("scope", rule["properties"])
        self.assertEqual(
            set(rule["properties"]),
            {
                "rule_key",
                "rule_type",
                "required_profile_fields",
                "expression",
                "reason_code",
                "scope_basis",
                "major_names",
                "evidence",
            },
        )


if __name__ == "__main__":
    unittest.main()
