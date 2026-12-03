from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "extract_rule_candidates.py"
)
SPEC = importlib.util.spec_from_file_location(
    "extract_rule_candidates",
    SCRIPT_PATH,
)
assert SPEC is not None and SPEC.loader is not None
extractor = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = extractor
SPEC.loader.exec_module(extractor)


class RuleExtractionRunnerTests(unittest.TestCase):
    def test_source_snapshot_is_stable_and_content_sensitive(self):
        rows = [
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
                "text": "英语专业只招英语语种考生。",
            }
        ]
        first = extractor.source_snapshot_sha256(rows)
        second = extractor.source_snapshot_sha256(rows)
        rows[0]["text"] = "色盲考生不得报考。"
        third = extractor.source_snapshot_sha256(rows)
        self.assertEqual(first, second)
        self.assertNotEqual(first, third)
        rows[0]["text"] = "英语专业只招英语语种考生。"
        rows[0]["section_path"] = "第二章 录取规则 > 第五条"
        fourth = extractor.source_snapshot_sha256(rows)
        self.assertNotEqual(first, fourth)

    def test_advisory_output_is_not_promoted_to_a_hard_rule(self):
        rows = extractor.candidate_rows(
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "section_path": "体检要求",
                "text": "色觉异常考生慎重报考。",
            },
            {
                "clause_classification": "ADVISORY",
                "rules": [
                    {
                        "rule_key": "should-not-be-used",
                    }
                ],
                "review_note": "建议性表述",
            },
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["clause_classification"], "ADVISORY")
        self.assertIsNone(rows[0]["normalized_rule"])

    def test_unmapped_hard_requirement_is_retained_for_manual_review(self):
        rows = extractor.candidate_rows(
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "section_path": "",
                "text": "色盲考生不得报考农学。",
            },
            {
                "clause_classification": "HARD_REQUIREMENT",
                "rules": [],
                "review_note": "专业代码无法唯一映射",
            },
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["clause_classification"], "UNSUPPORTED")
        self.assertEqual(rows[0]["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(rows[0]["requires_manual_review"])
        self.assertIn("HARD_REQUIREMENT_UNMAPPED", rows[0]["compile_reason"])


if __name__ == "__main__":
    unittest.main()
