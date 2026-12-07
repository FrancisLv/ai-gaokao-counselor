from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from charter_rule_semantics import canonical_expression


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


if __name__ == "__main__":
    unittest.main()
