from __future__ import annotations

import dataclasses
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import province_adapter
import rule_projection


def plan_row(
    province: str,
    category: str,
    group: str,
    code: str,
    name: str,
) -> dict:
    return {
        "province": province,
        "category": category,
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "major_note": "",
    }


def template(**overrides):
    value = {
        "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
        "condition": "subject_physics",
        "university_id": 2578,
        "application_year": 2025,
        "source_revision_id": "00000000-0000-0000-0000-000000000001",
        "source_chunk_id": "chunk-1",
        "source_sha256": "a" * 64,
        "rule_key": "subject-physics",
        "rule_type": "SUBJECT_REQUIREMENT",
        "expression": {
            "op": "EQ",
            "field": "subjects",
            "value": "物理",
        },
        "required_profile_fields": ["subjects"],
        "reason_code": "SUBJECT_REQUIRED",
        "major_names": ["农学"],
        "applicability_mode": rule_projection.APPLICABILITY_ALL,
        "applicable_provinces": [],
        "excluded_provinces": [],
    }
    value.update(overrides)
    return value


class RuleProjectionTests(unittest.TestCase):
    def test_applicability_modes_filter_plan_provinces(self) -> None:
        rows = [
            plan_row("湖南", "物理类", "01", "16", "农学"),
            plan_row("安徽", "物理类", "01", "16", "农学"),
        ]

        self.assertEqual(
            rule_projection.applicable_plan_provinces(template(), rows),
            ("安徽", "湖南"),
        )
        self.assertEqual(
            rule_projection.applicable_plan_provinces(
                template(
                    applicability_mode=rule_projection.APPLICABILITY_LISTED,
                    applicable_provinces=["湖南"],
                ),
                rows,
            ),
            ("湖南",),
        )
        self.assertEqual(
            rule_projection.applicable_plan_provinces(
                template(
                    applicability_mode=rule_projection.APPLICABILITY_EXCLUDED,
                    excluded_provinces=["安徽"],
                ),
                rows,
            ),
            ("湖南",),
        )

    def test_projection_uses_one_template_and_defers_missing_adapter(self) -> None:
        result = rule_projection.project_rule_template(
            template(),
            release_id="release-2025",
            plan_rows=[
                plan_row("湖南", "物理类", "01", "16", "农学"),
                plan_row("安徽", "物理类", "01", "16", "农学"),
            ],
        )

        self.assertEqual(len(result["bindings"]), 1)
        self.assertEqual(result["bindings"][0]["province"], "湖南")
        self.assertEqual(
            result["bindings"][0]["quality_status"],
            rule_projection.QUALITY_CLEAN,
        )
        self.assertEqual(
            result["bindings"][0]["sample_status"],
            rule_projection.SAMPLE_PENDING,
        )
        self.assertEqual(result["deferred"][0]["province"], "安徽")

    def test_projection_dependency_changes_with_plan_and_adapter(self) -> None:
        adapter = province_adapter.load_province_adapter("湖南", 2025)
        first_rows = [plan_row("湖南", "物理类", "01", "16", "农学")]
        changed_rows = [plan_row("湖南", "物理类", "01", "17", "农学")]
        first = rule_projection.projection_dependency_sha256(
            template=template(),
            release_id="release-2025",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=first_rows,
            adapter=adapter,
        )
        changed_plan = rule_projection.projection_dependency_sha256(
            template=template(),
            release_id="release-2025",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=changed_rows,
            adapter=adapter,
        )
        changed_adapter = rule_projection.projection_dependency_sha256(
            template=template(),
            release_id="release-2025",
            province="湖南",
            category="物理类",
            batch="本科批",
            plan_rows=first_rows,
            adapter=dataclasses.replace(
                adapter,
                major_name_aliases={"农学": "农学(师范)"},
            ),
        )

        self.assertNotEqual(first, changed_plan)
        self.assertNotEqual(first, changed_adapter)


if __name__ == "__main__":
    unittest.main()
