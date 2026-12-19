from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import major_class_resolution
import major_class_resolution_store


def major_row(
    code: str,
    name: str,
    college: str,
) -> dict[str, str]:
    return {
        "major_code": code,
        "major_name": name,
        "college": college,
    }


class MajorClassResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [
            major_row("080717T", "人工智能", "人工智能学院"),
            major_row("080901", "计算机科学与技术", "计算机学院"),
            major_row("080902", "软件工程", "计算机学院"),
            major_row("081801", "交通运输", "交通学院"),
            major_row("081802", "交通工程", "交通学院"),
            major_row("130502", "视觉传达设计", "设计艺术学院"),
            major_row("130503", "环境设计", "设计艺术学院"),
            major_row("130507", "工艺美术", "设计艺术学院"),
            major_row("130508", "数字媒体艺术", "设计艺术学院"),
        ]
        self.classes = {
            "0809": "计算机类",
            "0818": "交通运输类",
            "1305": "设计学类",
        }

    def test_exact_standard_class_auto_verifies_only_its_members(self) -> None:
        result = major_class_resolution.resolve_major_classes(
            class_names=["计算机类"],
            school_major_rows=self.rows,
            catalog_classes=self.classes,
        )["计算机类"]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(result.standard_class_code, "0809")
        self.assertEqual(
            result.member_major_names,
            ["计算机科学与技术", "软件工程"],
        )
        self.assertNotIn("人工智能", result.member_major_names)

    def test_full_catalog_exact_class_auto_verifies_standard_members(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="d" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0809",
                    class_name="计算机类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080901",
                            major_name="计算机科学与技术",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080910T",
                            major_name="数据科学与大数据技术",
                            major_type="SPECIAL",
                            member_order=2,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080904K",
                            major_name="信息安全",
                            major_type="STATE_CONTROLLED",
                            member_order=3,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[],
        )["计算机类"]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(result.standard_class_code, "0809")
        self.assertEqual(result.standard_class_name, "计算机类")
        self.assertEqual(result.catalog_version, "cn-undergraduate-2025-full-v1")
        self.assertEqual(result.source_type, "NATIONAL_CATALOG")
        self.assertEqual(
            result.member_major_names,
            [
                "计算机科学与技术",
                "数据科学与大数据技术",
                "信息安全",
            ],
        )
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080901",
                    "national_major_name": "计算机科学与技术",
                    "school_major_name": "计算机科学与技术",
                    "base_major_name": "计算机科学与技术",
                },
                {
                    "national_major_code": "080910T",
                    "national_major_name": "数据科学与大数据技术",
                    "school_major_name": "数据科学与大数据技术",
                    "base_major_name": "数据科学与大数据技术",
                },
                {
                    "national_major_code": "080904K",
                    "national_major_name": "信息安全",
                    "school_major_name": "信息安全",
                    "base_major_name": "信息安全",
                },
            ],
        )
        self.assertEqual(result.definition_scope, {})
        self.assertTrue(result.definition_key.startswith("school:1676:2025:"))
        self.assertEqual(len(result.input_sha256), 64)
        self.assertTrue(result.evidence)
        self.assertEqual(
            result.evidence[0]["catalog_version"],
            "cn-undergraduate-2025-full-v1",
        )
        self.assertEqual(result.evidence[0]["member_count"], 3)

    def test_partial_catalog_does_not_auto_verify_without_school_members(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-partial-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/",
            content_sha256="e" * 64,
            coverage_status="PARTIAL",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0809",
                    class_name="计算机类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080901",
                            major_name="计算机科学与技术",
                            major_type="BASIC",
                            member_order=1,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[],
        )["计算机类"]

        self.assertEqual(result.status, "UNRESOLVED")
        self.assertEqual(result.member_major_names, [])
        self.assertEqual(result.member_majors, [])
        self.assertEqual(result.catalog_version, "")

    def test_complete_catalog_import_requires_all_national_major_types(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "MAJOR_CATALOG_MAJOR_TYPES_INCOMPLETE",
        ):
            major_class_resolution_store.normalize_major_catalog_import(
                catalog_version="cn-undergraduate-2025-incomplete-v1",
                effective_year=2025,
                source_uri="https://www.moe.gov.cn/catalog/2025",
                coverage_status="COMPLETE",
                classes=[
                    {
                        "class_code": "0809",
                        "class_name": "计算机类",
                        "members": [
                            {
                                "major_code": "080901",
                                "major_name": "计算机科学与技术",
                                "major_type": "BASIC",
                            },
                            {
                                "major_code": "080910T",
                                "major_name": "数据科学与大数据技术",
                                "major_type": "SPECIAL",
                            },
                        ],
                    }
                ],
            )

    def test_confirmed_school_definition_overrides_complete_catalog(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="f" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0809",
                    class_name="计算机类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080901",
                            major_name="计算机科学与技术",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080910T",
                            major_name="数据科学与大数据技术",
                            major_type="SPECIAL",
                            member_order=2,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080904K",
                            major_name="信息安全",
                            major_type="STATE_CONTROLLED",
                            member_order=3,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[],
            confirmed_definitions={
                "计算机类": (
                    major_class_resolution.ConfirmedClassDefinition(
                        member_major_names=["软件工程"],
                        evidence_summary="学校官方招生目录确认计算机类仅含软件工程",
                    )
                )
            },
        )["计算机类"]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(result.member_major_names, ["软件工程"])
        self.assertEqual(result.source_type, "SCHOOL_MATERIAL")
        self.assertEqual(result.catalog_version, "")
        self.assertIn(
            "学校官方招生目录",
            result.evidence_summary,
        )

    def test_nonstandard_name_with_unique_material_candidate_is_proposed(
        self,
    ) -> None:
        result = major_class_resolution.resolve_major_classes(
            class_names=["设计艺术类"],
            school_major_rows=self.rows,
            catalog_classes=self.classes,
        )["设计艺术类"]

        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(result.standard_class_code, "1305")
        self.assertEqual(
            result.member_major_names,
            ["视觉传达设计", "环境设计", "工艺美术", "数字媒体艺术"],
        )
        self.assertIn("设计艺术学院", result.evidence_summary)

    def test_multiple_material_candidates_remain_unresolved(self) -> None:
        result = major_class_resolution.resolve_major_classes(
            class_names=["艺术类"],
            school_major_rows=self.rows,
            catalog_classes=self.classes,
        )["艺术类"]

        self.assertEqual(result.status, "UNRESOLVED")
        self.assertEqual(result.member_major_names, [])

    def test_explicit_school_definition_overrides_catalog_inference(self) -> None:
        result = major_class_resolution.resolve_major_classes(
            class_names=["计算机类"],
            school_major_rows=self.rows,
            catalog_classes=self.classes,
            confirmed_definitions={
                "计算机类": major_class_resolution.ConfirmedClassDefinition(
                    member_major_names=["软件工程"],
                    evidence_summary="学校专业目录明确说明计算机类仅含软件工程",
                )
            },
        )["计算机类"]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(result.member_major_names, ["软件工程"])

    def test_confirmed_not_offered_is_a_terminal_resolution(self) -> None:
        result = major_class_resolution.resolve_major_classes(
            class_names=["设计艺术类"],
            school_major_rows=[],
            catalog_classes=self.classes,
            confirmed_not_offered={
                "设计艺术类": (
                    major_class_resolution.ConfirmedNotOffered(
                        evidence_summary="学校确认该省普通本科批无设计艺术类计划",
                        scope_key=(
                            "湖南:2025:物理类:本科批:"
                            + "a" * 64
                        ),
                    )
                )
            },
            resolution_scope_key=(
                "湖南:2025:物理类:本科批:"
                + "a" * 64
            ),
        )["设计艺术类"]

        self.assertEqual(result.status, "CONFIRMED_NOT_OFFERED")
        self.assertEqual(result.member_major_names, [])

    def test_extracts_school_major_table_with_wrapped_names(self) -> None:
        rows = major_class_resolution.extract_school_major_rows(
            """
第十二条 学校2025年招生专业
080901
计算机科学与技术
计算机学院
4
5900
英语
物理+化学
理科
080910T
数据科学
与大数据技术
计算机学院
4
5900
英语
物理+化学
理科
081801
交通运输
交通学院
4
5900
英语
物理+化学
理科
具体在各省的招生专业及相关类别，以各省招生考试机构公布的为准。
"""
        )

        self.assertEqual(
            rows,
            [
                major_row(
                    "080901",
                    "计算机科学与技术",
                    "计算机学院",
                ),
                major_row(
                    "080910T",
                    "数据科学与大数据技术",
                    "计算机学院",
                ),
                major_row("081801", "交通运输", "交通学院"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
