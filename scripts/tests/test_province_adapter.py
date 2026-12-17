from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import province_adapter
from charter_rule_templates import bind_rule_template


class ProvinceAdapterTests(unittest.TestCase):
    def test_loads_hunan_3_plus_1_plus_2_adapter(self) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)

        self.assertEqual(adapter.adapter_version, "hunan-2025-v2")
        self.assertEqual(adapter.exam_model, "3+1+2")
        self.assertEqual(adapter.plan_unit, "MAJOR_GROUP")
        self.assertEqual(len(adapter.adapter_sha256), 64)
        self.assertEqual(adapter.normalize_category("物理"), "物理类")
        self.assertEqual(adapter.normalize_batch("普通本科批"), "本科批")
        self.assertEqual(
            adapter.alias_major_name("数据与大数据技术"),
            "数据科学与大数据技术",
        )
        self.assertEqual(
            adapter.alias_major_name("食品科学与工程（含中外合作办学）"),
            "食品科学与工程",
        )
        self.assertEqual(adapter.alias_major_name("计算机科学与技术"), "计算机科学与技术")

    def test_adapter_checksum_is_content_sensitive(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = {
                "adapter_version": "test-2025-v1",
                "province": "测试省",
                "application_year": 2025,
                "exam_model": "3+1+2",
                "plan_unit": "MAJOR_GROUP",
                "category_aliases": {"物理": "物理类"},
                "batch_aliases": {"本科": "本科批"},
                "major_name_aliases": {},
            }
            first = root / "first.json"
            second = root / "second.json"
            first.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
            changed = {**base, "batch_aliases": {"本科": "本科提前批"}}
            second.write_text(
                json.dumps(changed, ensure_ascii=False),
                encoding="utf-8",
            )

            first_adapter = province_adapter.load_province_adapter_file(first)
            second_adapter = province_adapter.load_province_adapter_file(second)

            self.assertNotEqual(
                first_adapter.adapter_sha256,
                second_adapter.adapter_sha256,
            )

    def test_rule_template_binding_uses_province_adapter(self) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)
        template = {
            "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
            "condition": "color_weak",
            "application_year": 2025,
            "major_names": ["农学"],
        }
        binding = bind_rule_template(
            template,
            plan_rows=[
                {
                    "province": "湖南",
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "01",
                    "major_code": "16",
                    "major_name": "农学",
                    "major_note": "",
                }
            ],
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理",
            batch="普通本科批",
            province_adapter=adapter,
        )

        self.assertEqual(binding["status"], "COMPLETE")
        self.assertEqual(binding["category"], "物理类")
        self.assertEqual(binding["batch"], "本科批")
        self.assertEqual(binding["matched_major_codes"], ["16"])
        self.assertEqual(binding["adapter_version"], "hunan-2025-v2")
        self.assertEqual(
            binding["adapter_sha256"],
            adapter.adapter_sha256,
        )

    def test_missing_major_is_audited_without_an_exception_cluster(
        self,
    ) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)
        base_template = {
            "condition": "color_weak",
            "application_year": 2025,
            "major_names": ["园林"],
        }
        bindings = [
            bind_rule_template(
                {
                    **base_template,
                    "template_id": template_id,
                },
                plan_rows=[
                    {
                        "province": "湖南",
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "01",
                        "major_code": "16",
                        "major_name": "农学",
                        "major_note": "",
                    }
                ],
                rule_set_id="release-hunan", data_revision_id="revision-1",
                province="湖南",
                category="物理类",
                batch="本科批",
                province_adapter=adapter,
            )
            for template_id in (
                "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                "rule_template_bbbbbbbbbbbbbbbbbbbbbbbb",
            )
        ]

        for binding in bindings:
            self.assertEqual(binding["status"], "NO_MATCH")
            self.assertEqual(binding["missing_major_names"], ["园林"])
            self.assertEqual(binding["exception_clusters"], [])

    def test_unsupported_batch_is_ignored_without_an_exception_cluster(
        self,
    ) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)
        binding = bind_rule_template(
            {
                "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                "condition": "color_weak",
                "application_year": 2025,
                "major_names": ["农学"],
            },
            plan_rows=[
                {
                    "province": "湖南",
                    "category": "物理类",
                    "batch": "本科批（特殊类型）",
                    "major_group": "01",
                    "major_code": "16",
                    "major_name": "农学",
                    "major_note": "",
                }
            ],
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批（特殊类型）",
            province_adapter=adapter,
        )

        self.assertEqual(binding["status"], "NO_MATCH")
        self.assertEqual(binding["exception_clusters"], [])

    def test_resolved_major_alias_propagates_to_binding(self) -> None:
        adapter = province_adapter.load_province_adapter(
            "湖南",
            2025,
        ).with_major_aliases({"生物科学(师范)": "生物科学"})
        binding = bind_rule_template(
            {
                "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                "condition": "color_weak",
                "application_year": 2025,
                "major_names": ["生物科学（师范）"],
            },
            plan_rows=[
                {
                    "province": "湖南",
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "01",
                    "major_code": "30",
                    "major_name": "生物科学",
                    "major_note": "",
                }
            ],
            rule_set_id="release-hunan", data_revision_id="revision-1",
            province="湖南",
            category="物理类",
            batch="本科批",
            province_adapter=adapter,
        )

        self.assertEqual(binding["status"], "COMPLETE")
        self.assertEqual(binding["matched_major_codes"], ["30"])
        self.assertEqual(binding["exception_clusters"], [])


if __name__ == "__main__":
    unittest.main()
