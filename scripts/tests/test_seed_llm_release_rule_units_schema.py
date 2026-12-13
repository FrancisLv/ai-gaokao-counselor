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
    def test_rule_units_schema_requires_one_structured_unit_result(self) -> None:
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
        self.assertIn("evidence", rule_schema["required"])
        self.assertIn("major_scope_items", rule_schema["required"])
        evidence_schema = rule_schema["properties"]["evidence"]["items"]
        self.assertEqual(
            set(evidence_schema["properties"]["role"]["enum"]),
            {"CONDITION", "MAJOR_SCOPE", "EXCEPTION", "SUPPORT"},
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
            set(advisory_schema["properties"]["scope_basis"]["enum"]),
            {
                "NAMED_MAJORS",
                "ALL_MAJORS_EXPLICIT",
                "POLICY_SCOPED",
            },
        )
        self.assertIn("POLICY_SCOPED", MODULE.RULE_EXTRACT_UNITS_SYSTEM)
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


if __name__ == "__main__":
    unittest.main()
