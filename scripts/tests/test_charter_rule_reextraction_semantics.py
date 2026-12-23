from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_coverage_store import semantic_group_summary


class ReextractionSemanticGroupTests(unittest.TestCase):
    def test_keeps_active_sibling_representative_when_target_is_retired(
        self,
    ) -> None:
        summary = semantic_group_summary(
            [
                {
                    "candidate_id": "sibling",
                    "source_priority": 1,
                    "ordinal": 0,
                    "rule_template_id": "rule_template_sibling",
                    "evidence_count": 2,
                },
                {
                    "candidate_id": "new",
                    "source_priority": 1,
                    "ordinal": 3,
                    "rule_template_id": "rule_template_new",
                    "evidence_count": 1,
                },
            ],
            preferred_candidate_id="sibling",
        )

        self.assertEqual(
            summary,
            {
                "representative_candidate_id": "sibling",
                "representative_rule_template_id": (
                    "rule_template_sibling"
                ),
                "source_priority": 1,
                "merged_candidate_count": 2,
                "merged_evidence_count": 3,
            },
        )

    def test_selects_deterministic_replacement_when_old_rep_is_gone(
        self,
    ) -> None:
        summary = semantic_group_summary(
            [
                {
                    "candidate_id": "sibling_b",
                    "source_priority": 1,
                    "ordinal": 2,
                    "rule_template_id": "rule_template_b",
                    "evidence_count": 1,
                },
                {
                    "candidate_id": "sibling_a",
                    "source_priority": 1,
                    "ordinal": 1,
                    "rule_template_id": "rule_template_a",
                    "evidence_count": 2,
                },
            ],
            preferred_candidate_id="retired",
        )

        self.assertEqual(
            summary["representative_candidate_id"],
            "sibling_a",
        )
        self.assertEqual(summary["merged_candidate_count"], 2)
        self.assertEqual(summary["merged_evidence_count"], 3)


if __name__ == "__main__":
    unittest.main()
