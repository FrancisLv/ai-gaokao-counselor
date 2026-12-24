from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from charter_rule_semantics import (
    SEMANTIC_RULES_VERSION_V2,
    canonical_major_scope,
    canonical_expression,
    deduplicate_rule_semantics,
)
from charter_rule_source_units import RuleSourceUnit


class CharterRuleSemanticsTests(unittest.TestCase):
    def test_canonical_expression_normalizes_commutative_nodes(self) -> None:
        expression = {
            "op": "AND",
            "left": {
                "op": "IN",
                "field": "foreign_language",
                "values": ["日语", "英语", "日语"],
            },
            "right": {
                "op": "GTE",
                "field": "single_subject_scores.英语",
                "value": 120.0,
            },
        }

        self.assertEqual(
            canonical_expression(expression),
            {
                "op": "AND",
                "left": {
                    "op": "IN",
                    "field": "foreign_language",
                    "values": ["日语", "英语"],
                },
                "right": {
                    "op": "GTE",
                    "field": "single_subject_scores.英语",
                    "value": 120,
                },
            },
        )

    def test_canonical_expression_does_not_rewrite_not_child(self) -> None:
        self.assertEqual(
            canonical_expression(
                {
                    "op": "NOT",
                    "child": {
                        "op": "IN",
                        "field": "foreign_language",
                        "values": ["英语", "日语"],
                    },
                }
            ),
            {
                "op": "NOT",
                "child": {
                    "op": "IN",
                    "field": "foreign_language",
                    "values": ["日语", "英语"],
                },
            },
        )

    def test_v2_does_not_merge_same_condition_with_different_major_names(
        self,
    ) -> None:
        unit = RuleSourceUnit(
            unit_id="rsu_english",
            clause_group_id="rsg_language",
            source_section="第一条 外语要求",
            start=0,
            end=20,
            text="英语、商务英语专业限招英语语种考生。",
            text_sha256="a" * 64,
            unit_type="ARTICLE",
        )

        def candidate(reference: str, major_name: str) -> dict:
            return {
                "semantic_candidate_ref": reference,
                "source_unit_id": unit.unit_id,
                "clause_classification": "HARD_REQUIREMENT",
                "compile_status": "NEEDS_REVIEW",
                "requires_manual_review": True,
                "source_priority": 1,
                "normalized_rule": {
                    "rule_type": "SUBJECT_REQUIREMENT",
                    "scope_basis": "NAMED_MAJORS",
                    "major_names": [major_name],
                    "excluded_major_names": [],
                    "scope": {
                        "province": "湖南",
                        "category": "历史类",
                    },
                    "expression": {
                        "op": "NEQ",
                        "field": "foreign_language",
                        "value": "英语",
                    },
                    "evidence": [
                        {
                            "source_unit_id": unit.unit_id,
                            "quote": "英语、商务英语专业限招英语语种考生。",
                            "role": "CONDITION",
                        }
                    ],
                },
            }

        candidates, groups = deduplicate_rule_semantics(
            [
                candidate("english", "英语"),
                candidate("business-english", "商务英语"),
            ],
            [unit],
            university_id=2360,
            application_year=2025,
            identity_version=SEMANTIC_RULES_VERSION_V2,
        )

        self.assertEqual(len(candidates), 2)
        self.assertEqual(len(groups), 2)
        self.assertTrue(
            all(group["semantic_identity_version"] == "semantic-rules-v2"
                for group in groups)
        )

    def test_special_plan_and_province_scope_enter_semantic_identity(
        self,
    ) -> None:
        first = {
            "normalized_rule": {
                "scope_basis": "SPECIAL_PLAN",
                "major_names": [],
                "special_plan_names": ["外培计划"],
                "applicable_provinces": ["北京"],
                "applicability_mode": "LISTED_PROVINCES",
                "scope": {},
            }
        }
        different_plan = {
            "normalized_rule": {
                **first["normalized_rule"],
                "special_plan_names": ["高校专项计划"],
            }
        }
        different_province = {
            "normalized_rule": {
                **first["normalized_rule"],
                "applicable_provinces": ["湖南"],
            }
        }

        first_scope = canonical_major_scope(
            first,
            identity_version=SEMANTIC_RULES_VERSION_V2,
        )
        self.assertNotEqual(
            first_scope,
            canonical_major_scope(
                different_plan,
                identity_version=SEMANTIC_RULES_VERSION_V2,
            ),
        )
        self.assertNotEqual(
            first_scope,
            canonical_major_scope(
                different_province,
                identity_version=SEMANTIC_RULES_VERSION_V2,
            ),
        )

    def test_v1_scope_exclusions_enter_canonical_scope(self) -> None:
        candidate = {
            "normalized_rule": {
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["地理科学"],
                "v1_scope_exclusions": [
                    {
                        "major_names": ["绘画", "美术学"],
                        "reason_code": (
                            "ART_SPECIAL_ADMISSION_OUT_OF_V1"
                        ),
                        "policy_version": "v1-admission-scope-v2",
                    }
                ],
                "scope": {},
            }
        }

        scope = canonical_major_scope(
            candidate,
            identity_version=SEMANTIC_RULES_VERSION_V2,
        )

        self.assertEqual(
            scope["v1_scope_exclusions"][0]["major_names"],
            ["绘画", "美术学"],
        )


if __name__ == "__main__":
    unittest.main()
