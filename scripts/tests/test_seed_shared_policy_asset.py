from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import seed_shared_policy_asset


ROOT = Path(__file__).resolve().parents[2]
ASSET = (
    ROOT
    / "data"
    / "policies"
    / "national-physical-exam-guidance-2003.json"
)
HEPATITIS_NOTICE_ASSET = (
    ROOT
    / "data"
    / "policies"
    / "national-hepatitis-b-test-notice-2010.json"
)


class SharedPolicyAssetTests(unittest.TestCase):
    def test_builds_whole_hepatitis_notice_policy(self) -> None:
        draft = seed_shared_policy_asset.build_policy_draft(
            seed_shared_policy_asset.load_asset(HEPATITIS_NOTICE_ASSET)
        )

        self.assertEqual(
            draft.policy_key,
            "national_hepatitis_b_test_notice_2010",
        )
        self.assertEqual(draft.document_number, "教学厅〔2010〕2号")
        self.assertEqual(
            [clause.clause_path for clause in draft.clauses],
            [
                "article-1",
                "article-2",
                "article-3",
                "article-1/item-1",
                "article-2/item-1",
                "article-3/item-1",
            ],
        )
        self.assertIn("取消普通高等学校招生学生入学身体检查乙肝项目检测", draft.full_text)
        self.assertIn("ALT，简称转氨酶", draft.full_text)

    def test_asset_builds_complete_hierarchical_clause_index(self) -> None:
        draft = seed_shared_policy_asset.build_policy_draft(
            seed_shared_policy_asset.load_asset(ASSET)
        )

        self.assertEqual(
            draft.policy_key,
            "national_physical_exam_guidance_2003",
        )
        self.assertEqual(draft.document_number, "教学〔2003〕3号")
        self.assertEqual(draft.clauses[0].clause_path, "article-1")
        self.assertEqual(len(draft.clauses), 31)
        self.assertEqual(
            {
                clause.clause_path
                for clause in draft.clauses
            },
            {
                "article-1",
                "article-1/item-1",
                "article-1/item-2",
                "article-1/item-3",
                "article-1/item-4",
                "article-1/item-5",
                "article-1/item-6",
                "article-1/item-6/subitem-1",
                "article-1/item-6/subitem-2",
                "article-1/item-6/subitem-3",
                "article-2",
                "article-2/item-1",
                "article-2/item-2",
                "article-2/item-3",
                "article-2/item-4",
                "article-2/item-5",
                "article-2/item-6",
                "article-3",
                "article-3/item-1",
                "article-3/item-2",
                "article-3/item-3",
                "article-3/item-4",
                "article-3/item-5",
                "article-3/item-6",
                "article-3/item-7",
                "article-3/item-8",
                "article-3/item-9",
                "article-4",
                "article-4/item-1",
                "article-4/item-2",
                "article-4/item-3",
            },
        )
        self.assertIn(
            "一、患有下列疾病者，学校可以不予录取",
            draft.full_text,
        )
        self.assertIn(
            "5、任何一眼矫正到4.8镜片度数大于800度的",
            draft.full_text,
        )
        for clause in draft.clauses:
            self.assertEqual(
                draft.full_text[clause.char_start : clause.char_end],
                clause.text,
            )

    def test_duplicate_clause_paths_fail_closed(self) -> None:
        raw = copy.deepcopy(seed_shared_policy_asset.load_asset(ASSET))
        raw["document"]["sections"][0]["items"][1]["key"] = "item-1"

        with self.assertRaisesRegex(
            seed_shared_policy_asset.SharedPolicyAssetError,
            "SHARED_POLICY_CLAUSE_DUPLICATE",
        ):
            seed_shared_policy_asset.build_policy_draft(raw)

    def test_revision_identity_is_content_sensitive(self) -> None:
        raw = seed_shared_policy_asset.load_asset(ASSET)
        first = seed_shared_policy_asset.build_policy_draft(raw)
        changed = copy.deepcopy(raw)
        changed["document"]["sections"][3]["items"][2]["text"] += "更新。"
        second = seed_shared_policy_asset.build_policy_draft(changed)

        self.assertNotEqual(first.revision_sha256, second.revision_sha256)
        self.assertNotEqual(first.revision_id, second.revision_id)

    def test_revision_identity_includes_controlled_source_metadata(
        self,
    ) -> None:
        raw = seed_shared_policy_asset.load_asset(ASSET)
        first = seed_shared_policy_asset.build_policy_draft(raw)
        changed = copy.deepcopy(raw)
        changed["user_facing_url"] = "https://example.gov.cn/updated"
        second = seed_shared_policy_asset.build_policy_draft(changed)

        self.assertEqual(first.full_text, second.full_text)
        self.assertNotEqual(first.revision_sha256, second.revision_sha256)
        self.assertNotEqual(first.revision_id, second.revision_id)

    def test_user_facing_source_must_use_https(self) -> None:
        raw = copy.deepcopy(seed_shared_policy_asset.load_asset(ASSET))
        raw["user_facing_url"] = "http://example.gov.cn/guidance"

        with self.assertRaisesRegex(
            seed_shared_policy_asset.SharedPolicyAssetError,
            "SHARED_POLICY_URL_SCHEME_INVALID:user_facing_url",
        ):
            seed_shared_policy_asset.build_policy_draft(raw)


if __name__ == "__main__":
    unittest.main()
