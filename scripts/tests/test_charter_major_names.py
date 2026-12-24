from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from charter_major_names import (  # noqa: E402
    canonical_major_name,
    merge_canonical_scope_items,
)


class CharterMajorNameTests(unittest.TestCase):
    def test_canonical_major_name_removes_only_trailing_major_suffix(
        self,
    ) -> None:
        self.assertEqual(canonical_major_name("设计艺术类专业"), "设计艺术类")
        self.assertEqual(canonical_major_name("计算机类专业"), "计算机类")
        self.assertEqual(canonical_major_name("英语专业"), "英语")
        self.assertEqual(canonical_major_name("专业英语"), "专业英语")
        self.assertEqual(canonical_major_name("所有专业"), "所有专业")

    def test_same_relation_variants_merge_and_keep_observed_names(
        self,
    ) -> None:
        items = merge_canonical_scope_items(
            [
                {
                    "relation": "DIRECT",
                    "source_name": "化学",
                    "proposer": "DETERMINISTIC",
                    "evidence": [
                        {
                            "source_unit_id": "unit-1",
                            "quote": "化学、设计艺术类专业。",
                            "role": "MAJOR_SCOPE",
                        }
                    ],
                },
                {
                    "relation": "DIRECT",
                    "source_name": "设计艺术类",
                    "proposer": "DETERMINISTIC",
                    "evidence": [
                        {
                            "source_unit_id": "unit-1",
                            "quote": "化学、设计艺术类专业。",
                            "role": "MAJOR_SCOPE",
                        }
                    ],
                },
                {
                    "relation": "DIRECT",
                    "source_name": "设计艺术类专业",
                    "proposer": "LLM",
                    "evidence": [
                        {
                            "source_unit_id": "unit-1",
                            "quote": "设计艺术类专业",
                            "role": "MAJOR_SCOPE",
                        }
                    ],
                },
            ]
        )

        self.assertEqual(
            [item["source_name"] for item in items],
            ["化学", "设计艺术类"],
        )
        merged = items[1]
        self.assertEqual(merged["proposer"], "HYBRID")
        self.assertEqual(
            merged["observed_names"],
            ["设计艺术类", "设计艺术类专业"],
        )
        self.assertEqual(len(merged["evidence"]), 2)

    def test_different_relations_are_not_merged(self) -> None:
        items = merge_canonical_scope_items(
            [
                {
                    "relation": "DIRECT",
                    "source_name": "设计艺术类专业",
                    "proposer": "LLM",
                    "evidence": [],
                },
                {
                    "relation": "EXCLUDED",
                    "source_name": "设计艺术类",
                    "proposer": "DETERMINISTIC",
                    "evidence": [],
                },
            ]
        )

        self.assertEqual(len(items), 2)

    def test_all_majors_scope_uses_stable_source_name(self) -> None:
        items = merge_canonical_scope_items(
            [
                {
                    "relation": "ALL_MAJORS",
                    "source_name": "学校2025年招生专业",
                    "proposer": "LLM",
                    "evidence": [],
                },
                {
                    "relation": "ALL_MAJORS",
                    "source_name": "所有专业",
                    "proposer": "DETERMINISTIC",
                    "evidence": [],
                },
            ]
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source_name"], "所有专业")
        self.assertEqual(items[0]["proposer"], "HYBRID")
        self.assertEqual(
            items[0]["observed_names"],
            ["学校2025年招生专业", "所有专业"],
        )


if __name__ == "__main__":
    unittest.main()
