from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_requirements import (
    RequirementCompilationError,
    compile_admission_requirement,
    validate_requirement_evidence,
)


class CharterRuleRequirementCompilerTests(unittest.TestCase):
    def test_english_major_language_requirement_rejects_other_languages(
        self,
    ) -> None:
        compiled = compile_admission_requirement(
            {
                "kind": "ALLOWED_VALUES",
                "field": "foreign_language",
                "values": ["英语"],
            }
        )

        self.assertEqual(
            compiled.expression,
            {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
        )
        self.assertEqual(compiled.required_fields, ("foreign_language",))
        self.assertEqual(
            compiled.semantic_compilation["version"],
            "admission-requirement-v1",
        )

    def test_multiple_allowed_languages_compile_to_not_in(self) -> None:
        compiled = compile_admission_requirement(
            {
                "kind": "ALLOWED_VALUES",
                "field": "foreign_language",
                "values": ["英语", "日语"],
            }
        )

        self.assertEqual(
            compiled.expression,
            {
                "op": "NOT",
                "child": {
                    "op": "IN",
                    "field": "foreign_language",
                    "values": ["日语", "英语"],
                },
            },
        )

    def test_forbidden_values_compile_to_positive_failure_match(self) -> None:
        compiled = compile_admission_requirement(
            {
                "kind": "FORBIDDEN_VALUES",
                "field": "physical_exam.color_vision",
                "values": ["COLOR_BLIND", "COLOR_WEAK"],
            }
        )

        self.assertEqual(
            compiled.expression,
            {
                "op": "IN",
                "field": "physical_exam.color_vision",
                "values": ["COLOR_BLIND", "COLOR_WEAK"],
            },
        )

    def test_numeric_requirements_compile_to_reject_outside_bounds(
        self,
    ) -> None:
        minimum = compile_admission_requirement(
            {
                "kind": "MIN_VALUE",
                "field": "single_subject_scores.英语",
                "value": 120,
            }
        )
        maximum = compile_admission_requirement(
            {
                "kind": "MAX_VALUE",
                "field": "physical_exam.height_cm",
                "value": 180,
            }
        )

        self.assertEqual(
            minimum.expression,
            {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.英语",
                    "value": 120,
                },
            },
        )
        self.assertEqual(
            maximum.expression,
            {
                "op": "NOT",
                "child": {
                    "op": "LTE",
                    "field": "physical_exam.height_cm",
                    "value": 180,
                },
            },
        )

    def test_composite_requirements_apply_deterministic_de_morgan_rules(
        self,
    ) -> None:
        all_required = compile_admission_requirement(
            {
                "kind": "ALL",
                "requirements": [
                    {
                        "kind": "ALLOWED_VALUES",
                        "field": "foreign_language",
                        "values": ["英语"],
                    },
                    {
                        "kind": "MIN_VALUE",
                        "field": "single_subject_scores.英语",
                        "value": 120,
                    },
                ],
            }
        )
        any_required = compile_admission_requirement(
            {
                "kind": "ANY",
                "requirements": [
                    {
                        "kind": "ALLOWED_VALUES",
                        "field": "foreign_language",
                        "values": ["英语"],
                    },
                    {
                        "kind": "FORBIDDEN_VALUES",
                        "field": "physical_exam.color_vision",
                        "values": ["COLOR_BLIND"],
                    },
                ],
            }
        )

        self.assertEqual(
            all_required.expression,
            {
                "op": "OR",
                "left": {
                    "op": "NEQ",
                    "field": "foreign_language",
                    "value": "英语",
                },
                "right": {
                    "op": "NOT",
                    "child": {
                        "op": "GTE",
                        "field": "single_subject_scores.英语",
                        "value": 120,
                    },
                },
            },
        )
        self.assertEqual(
            all_required.required_fields,
            ("foreign_language", "single_subject_scores.英语"),
        )
        self.assertEqual(
            any_required.expression,
            {
                "op": "AND",
                "left": {
                    "op": "NEQ",
                    "field": "foreign_language",
                    "value": "英语",
                },
                "right": {
                    "op": "EQ",
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_BLIND",
                },
            },
        )

    def test_invalid_or_unknown_requirements_fail_closed(self) -> None:
        invalid = (
            {
                "kind": "ALLOWED_VALUES",
                "field": "foreign_language",
                "values": ["火星语"],
            },
            {
                "kind": "ALLOWED_VALUES",
                "field": "physical_exam.color_vision",
                "values": ["COLOR_NORMAL"],
            },
            {
                "kind": "MIN_VALUE",
                "field": "foreign_language",
                "value": 100,
            },
            {
                "kind": "FORBIDDEN_VALUES",
                "field": "gender",
                "values": ["MALE", "MALE"],
            },
            {
                "kind": "ALLOWED_VALUES",
                "field": "foreign_language",
                "values": ["英语"],
                "expression": {"op": "EQ"},
            },
        )

        for requirement in invalid:
            with self.subTest(requirement=requirement):
                with self.assertRaises(RequirementCompilationError):
                    compile_admission_requirement(requirement)

    def test_requirement_values_must_be_grounded_in_evidence(self) -> None:
        english = {
            "kind": "ALLOWED_VALUES",
            "field": "foreign_language",
            "values": ["英语"],
        }

        self.assertEqual(
            validate_requirement_evidence(
                english,
                "报考学校英语专业的考生限其参加全国统考的外语语种为英语",
            ),
            [],
        )
        self.assertIn(
            "foreign_language",
            " ".join(
                validate_requirement_evidence(
                    english,
                    "报考其他专业的考生，不限定外语语种",
                )
            ),
        )
        self.assertTrue(
            validate_requirement_evidence(
                {
                    "kind": "FORBIDDEN_VALUES",
                    "field": "physical_exam.color_vision",
                    "values": ["COLOR_BLIND"],
                },
                "轻度色觉异常考生不得报考。",
            )
        )

    def test_generic_foreign_language_score_is_not_bound_to_english(
        self,
    ) -> None:
        generic = {
            "kind": "MIN_VALUE",
            "field": "single_subject_scores.外语",
            "value": 120,
        }
        english = {
            "kind": "MIN_VALUE",
            "field": "single_subject_scores.英语",
            "value": 120,
        }

        self.assertEqual(
            validate_requirement_evidence(
                generic,
                "外培计划专业外语单科成绩不得低于120分",
            ),
            [],
        )
        self.assertTrue(
            validate_requirement_evidence(
                english,
                "外培计划专业外语单科成绩不得低于120分",
            )
        )
        self.assertTrue(
            validate_requirement_evidence(
                generic,
                "英语专业英语单科成绩不得低于120分",
            )
        )
        self.assertEqual(
            validate_requirement_evidence(
                english,
                "英语专业英语单科成绩不得低于120分",
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
