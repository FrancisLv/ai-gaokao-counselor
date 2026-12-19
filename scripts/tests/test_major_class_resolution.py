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


def plan_row(
    name: str,
    note: str,
) -> dict[str, object]:
    return {
        "province": "湖南",
        "year": 2025,
        "category": "物理类",
        "batch": "本科批",
        "major_group": "（105）",
        "major_code": "37",
        "major_name": name,
        "major_note": note,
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
        )["计算机类"][0]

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
        )["计算机类"][0]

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

    def test_catalog_import_accepts_seven_digit_standard_major_codes(
        self,
    ) -> None:
        payload = major_class_resolution_store.normalize_major_catalog_import(
            catalog_version="cn-undergraduate-2025-seven-digit-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            coverage_status="COMPLETE",
            classes=[
                {
                    "class_code": "0502",
                    "class_name": "外国语言文学类",
                    "members": [
                        {
                            "major_code": "050201",
                            "major_name": "英语",
                            "major_type": "BASIC",
                        },
                        {
                            "major_code": "050299T",
                            "major_name": "塞苏陀语",
                            "major_type": "SPECIAL",
                        },
                        {
                            "major_code": "0502100T",
                            "major_name": "语言学",
                            "major_type": "SPECIAL",
                        },
                        {
                            "major_code": "0502104TK",
                            "major_name": "区域国别学",
                            "major_type": "STATE_CONTROLLED",
                        },
                    ],
                }
            ],
        )
        self.assertEqual(
            [
                member["major_code"]
                for member in payload["classes"][0]["members"]
            ],
            [
                "050201",
                "050299T",
                "0502100T",
                "0502104TK",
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
        )["计算机类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(result.member_major_names, ["软件工程"])
        self.assertEqual(result.source_type, "SCHOOL_MATERIAL")
        self.assertEqual(result.catalog_version, "")
        self.assertIn(
            "学校官方招生目录",
            result.evidence_summary,
        )

    def test_complete_plan_member_note_auto_verifies_with_variant(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="1" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料科学与工程",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=2,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080403",
                            major_name="材料化学",
                            major_type="BASIC",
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
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业:材料科学与工程、"
                    "材料物理（新能源材料方向））",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_major_names,
            ["材料科学与工程", "材料物理(新能源材料方向)"],
        )
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080401",
                    "national_major_name": "材料科学与工程",
                    "school_major_name": "材料科学与工程",
                    "base_major_name": "材料科学与工程",
                },
                {
                    "national_major_code": "080402",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料物理(新能源材料方向)",
                    "base_major_name": "材料物理",
                },
            ],
        )
        self.assertEqual(result.source_type, "PLAN_MEMBER_NOTE")
        self.assertEqual(
            result.definition_scope["major_group"],
            "（105）",
        )
        self.assertEqual(
            result.definition_scope["province"],
            "湖南",
        )
        self.assertNotEqual(
            result.definition_key,
            "school:1676:2025:材料类",
        )
        self.assertEqual(len(result.source_version), 64)
        self.assertEqual(len(result.input_sha256), 64)
        self.assertEqual(
            result.evidence[0]["kind"],
            "COMPLETE_MEMBER_NOTE",
        )
        self.assertIn("包含专业", result.evidence[0]["source_text"])
        self.assertEqual(
            len(result.evidence[0]["source_sha256"]),
            64,
        )

    def test_local_plan_notes_do_not_auto_verify(self) -> None:
        local_notes = (
            "（含某双学位项目）",
            "（可参加某学院选拔）",
            "（8 月可分流到环境设计）",
            "（其中某专业在另一校区）",
        )
        for note in local_notes:
            with self.subTest(note=note):
                result = (
                    major_class_resolution
                    .resolve_school_major_class_definitions(
                        university_id=1676,
                        application_year=2025,
                        source_revision_id="revision-1",
                        class_names=["设计艺术类"],
                        catalog=None,
                        school_major_rows=[],
                        plan_rows=[plan_row("设计艺术类", note)],
                    )["设计艺术类"][0]
                )

                self.assertEqual(result.status, "UNRESOLVED")
                self.assertEqual(result.member_major_names, [])
                self.assertEqual(result.member_majors, [])
                self.assertEqual(
                    result.source_type,
                    "LOCAL_NOTE_ONLY",
                )
                self.assertIn("局部说明", result.evidence_summary)
                self.assertIn(
                    note,
                    result.evidence[0]["source_text"],
                )

    def test_member_note_matching_prefers_national_code(self) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="2" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料科学与工程",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=2,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业：080402 材料科学与工程）",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080402",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料科学与工程",
                    "base_major_name": "材料科学与工程",
                }
            ],
        )
        self.assertEqual(
            result.evidence[0]["member_mappings"][0]["match_kind"],
            "NATIONAL_CODE",
        )

    def test_member_note_matching_prefers_exact_full_name(self) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="3" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402T",
                            major_name="材料物理(新能源方向)",
                            major_type="SPECIAL",
                            member_order=2,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（含专业：材料物理（新能源方向））",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080402T",
                    "national_major_name": "材料物理(新能源方向)",
                    "school_major_name": "材料物理(新能源方向)",
                    "base_major_name": "材料物理",
                }
            ],
        )
        self.assertEqual(
            result.evidence[0]["member_mappings"][0]["match_kind"],
            "FULL_NAME",
        )

    def test_member_note_matching_uses_unique_base_name_and_preserves_variant(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="4" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402",
                            major_name="材料化学",
                            major_type="BASIC",
                            member_order=2,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包括：材料物理（实验班））",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080401",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料物理(实验班)",
                    "base_major_name": "材料物理",
                }
            ],
        )
        self.assertEqual(
            result.evidence[0]["member_mappings"][0]["match_kind"],
            "BASE_NAME",
        )

    def test_member_note_matching_ambiguity_blocks_auto_verification(
        self,
    ) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="5" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402T",
                            major_name="材料物理(中外合作办学)",
                            major_type="SPECIAL",
                            member_order=2,
                        ),
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业：材料物理（实验班））",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "UNRESOLVED")
        self.assertEqual(result.member_major_names, [])
        self.assertEqual(result.member_majors, [])
        self.assertEqual(
            result.source_type,
            "PLAN_MEMBER_NOTE_AMBIGUOUS",
        )
        mapping = result.evidence[0]["member_mappings"][0]
        self.assertEqual(mapping["status"], "AMBIGUOUS")
        self.assertEqual(
            mapping["candidate_codes"],
            ["080401", "080402T"],
        )

    def test_incomplete_member_note_with_etc_stays_candidate(self) -> None:
        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=None,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业：材料科学与工程、材料物理等专业）",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(
            result.member_major_names,
            ["材料科学与工程", "材料物理"],
        )
        self.assertEqual(
            result.source_type,
            "PLAN_MEMBER_NOTE_CANDIDATE",
        )
        self.assertIn("不完整", result.evidence_summary)

    def test_different_complete_member_notes_create_scoped_definitions(
        self,
    ) -> None:
        other_row = plan_row(
            "材料类",
            "（包含专业：材料化学、材料物理）",
        )
        other_row["province"] = "湖北"
        definitions = (
            major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=None,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业：材料科学与工程、材料物理）",
                ),
                other_row,
            ],
            )["材料类"]
        )

        self.assertEqual(len(definitions), 2)
        by_province = {
            item.definition_scope["province"]: item
            for item in definitions
        }
        self.assertEqual(set(by_province), {"湖南", "湖北"})
        self.assertEqual(
            by_province["湖南"].member_major_names,
            ["材料科学与工程", "材料物理"],
        )
        self.assertEqual(
            by_province["湖北"].member_major_names,
            ["材料化学", "材料物理"],
        )
        self.assertTrue(
            all(
                item.status == "AUTO_VERIFIED"
                and item.source_type == "PLAN_MEMBER_NOTE"
                for item in definitions
            )
        )
        self.assertNotEqual(
            by_province["湖南"].definition_key,
            by_province["湖北"].definition_key,
        )

    def test_same_group_different_notes_create_note_scoped_definitions(
        self,
    ) -> None:
        second_row = plan_row(
            "工科试验班",
            "（包含专业：软件工程）",
        )
        second_row["major_code"] = "38"
        definitions = (
            major_class_resolution.resolve_school_major_class_definitions(
                university_id=1676,
                application_year=2025,
                source_revision_id="revision-1",
                class_names=["工科试验班"],
                catalog=None,
                school_major_rows=[],
                plan_rows=[
                    plan_row(
                        "工科试验班",
                        "（包含专业：计算机科学与技术）",
                    ),
                    second_row,
                ],
            )["工科试验班"]
        )

        self.assertEqual(len(definitions), 2)
        self.assertNotEqual(
            definitions[0].definition_scope["member_note_sha256"],
            definitions[1].definition_scope["member_note_sha256"],
        )
        self.assertEqual(
            {
                tuple(item.member_major_names)
                for item in definitions
            },
            {
                ("计算机科学与技术",),
                ("软件工程",),
            },
        )

    def test_structured_major_table_auto_verifies_with_variant(self) -> None:
        catalog = major_class_resolution.NationalCatalog(
            catalog_version="cn-undergraduate-2025-full-v1",
            effective_year=2025,
            source_uri="https://www.moe.gov.cn/catalog/2025",
            content_sha256="6" * 64,
            coverage_status="COMPLETE",
            classes=(
                major_class_resolution.NationalCatalogClass(
                    class_code="0804",
                    class_name="材料类",
                    members=(
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080401",
                            major_name="材料科学与工程",
                            major_type="BASIC",
                            member_order=1,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080402",
                            major_name="材料物理",
                            major_type="BASIC",
                            member_order=2,
                        ),
                        major_class_resolution.NationalCatalogMajor(
                            major_code="080403",
                            major_name="材料化学",
                            major_type="BASIC",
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
            class_names=["材料类"],
            catalog=catalog,
            school_major_rows=[
                major_row(
                    "080401",
                    "材料科学与工程（实验班）",
                    "材料学院",
                ),
                major_row("080402", "材料物理", "材料学院"),
            ],
            plan_rows=[],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_major_names,
            ["材料科学与工程(实验班)", "材料物理"],
        )
        self.assertEqual(
            result.member_majors,
            [
                {
                    "national_major_code": "080401",
                    "national_major_name": "材料科学与工程",
                    "school_major_name": "材料科学与工程(实验班)",
                    "base_major_name": "材料科学与工程",
                },
                {
                    "national_major_code": "080402",
                    "national_major_name": "材料物理",
                    "school_major_name": "材料物理",
                    "base_major_name": "材料物理",
                },
            ],
        )
        self.assertEqual(
            result.source_type,
            "STRUCTURED_MEMBER_TABLE",
        )
        self.assertEqual(
            result.evidence[0]["kind"],
            "STRUCTURED_MEMBER_TABLE",
        )

    def test_member_note_strips_non_member_annotations(self) -> None:
        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1676,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["材料类"],
            catalog=None,
            school_major_rows=[],
            plan_rows=[
                plan_row(
                    "材料类",
                    "（包含专业：材料科学与工程（校本部）、"
                    "材料物理（新能源材料方向；学费5000元）、"
                    "材料化学（外语要求：英语））",
                )
            ],
        )["材料类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.member_major_names,
            [
                "材料科学与工程",
                "材料物理(新能源材料方向)",
                "材料化学",
            ],
        )
        self.assertEqual(len(result.member_majors), 3)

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

    def test_official_school_directory_overrides_lower_priority_evidence(
        self,
    ) -> None:
        official = major_class_resolution.SchoolDirectoryCandidate(
            snapshot_id="snapshot-1",
            run_id="run-1",
            source_url="https://admissions.example.edu.cn/directory",
            source_version="2025-v1",
            content_sha256="a" * 64,
            parser_version="school-major-directory-v1",
            extraction_method="DETERMINISTIC_TABLE",
            class_name="计算机类",
            normalized_class_name="计算机类",
            complete=True,
            members=(
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="080901",
                    school_major_name="计算机科学与技术",
                    base_major_name="计算机科学与技术",
                ),
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="080902",
                    school_major_name="软件工程",
                    base_major_name="软件工程",
                ),
            ),
            evidence=(
                {
                    "quote": "计算机类 | 计算机科学与技术、软件工程",
                    "start_offset": 0,
                    "end_offset": 29,
                    "quote_sha256": "b" * 64,
                },
            ),
        )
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
                    ),
                ),
            ),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=catalog,
            school_major_rows=self.rows,
            school_directory_candidates=[official],
        )["计算机类"][0]

        self.assertEqual(result.status, "AUTO_VERIFIED")
        self.assertEqual(
            result.source_type,
            major_class_resolution.SOURCE_SCHOOL_DIRECTORY,
        )
        self.assertEqual(
            result.member_major_names,
            ["计算机科学与技术", "软件工程"],
        )
        self.assertEqual(result.source_snapshot_id, "snapshot-1")
        self.assertEqual(result.source_extraction_run_id, "run-1")
        self.assertEqual(
            result.evidence[0]["snapshot_id"],
            "snapshot-1",
        )

    def test_official_school_directory_conflict_blocks_lower_fallback(
        self,
    ) -> None:
        first = major_class_resolution.SchoolDirectoryCandidate(
            snapshot_id="snapshot-1",
            run_id="run-1",
            source_url="https://admissions.example.edu.cn/a",
            source_version="a",
            content_sha256="a" * 64,
            parser_version="school-major-directory-v1",
            extraction_method="DETERMINISTIC_TABLE",
            class_name="计算机类",
            normalized_class_name="计算机类",
            complete=True,
            members=(
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="",
                    school_major_name="计算机科学与技术",
                    base_major_name="计算机科学与技术",
                ),
            ),
            evidence=({"quote": "计算机类：计算机科学与技术"},),
        )
        second = major_class_resolution.SchoolDirectoryCandidate(
            snapshot_id="snapshot-2",
            run_id="run-2",
            source_url="https://admissions.example.edu.cn/b",
            source_version="b",
            content_sha256="c" * 64,
            parser_version="school-major-directory-v1",
            extraction_method="DETERMINISTIC_TABLE",
            class_name="计算机类",
            normalized_class_name="计算机类",
            complete=True,
            members=(
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="",
                    school_major_name="软件工程",
                    base_major_name="软件工程",
                ),
            ),
            evidence=({"quote": "计算机类：软件工程"},),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=None,
            school_major_rows=self.rows,
            school_directory_candidates=[first, second],
        )["计算机类"][0]

        self.assertEqual(result.status, "UNRESOLVED")
        self.assertEqual(
            result.source_type,
            major_class_resolution.SOURCE_SCHOOL_DIRECTORY_CONFLICT,
        )
        self.assertEqual(result.member_major_names, [])

    def test_incomplete_official_directory_does_not_fall_back(self) -> None:
        incomplete = major_class_resolution.SchoolDirectoryCandidate(
            snapshot_id="snapshot-1",
            run_id="run-1",
            source_url="https://admissions.example.edu.cn/directory",
            source_version="2025-v1",
            content_sha256="a" * 64,
            parser_version="school-major-directory-v1",
            extraction_method="DETERMINISTIC_TABLE",
            class_name="计算机类",
            normalized_class_name="计算机类",
            complete=False,
            members=(
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="",
                    school_major_name="计算机科学与技术",
                    base_major_name="计算机科学与技术",
                ),
            ),
            evidence=({"quote": "计算机类：包含计算机科学与技术等"},),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=None,
            school_major_rows=self.rows,
            school_directory_candidates=[incomplete],
        )["计算机类"][0]

        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(
            result.source_type,
            major_class_resolution.SOURCE_SCHOOL_DIRECTORY_CANDIDATE,
        )
        self.assertEqual(result.source_snapshot_id, "snapshot-1")

    def test_official_global_definition_keeps_more_specific_plan_scope(
        self,
    ) -> None:
        official = major_class_resolution.SchoolDirectoryCandidate(
            snapshot_id="snapshot-1",
            run_id="run-1",
            source_url="https://admissions.example.edu.cn/directory",
            source_version="2025-v1",
            content_sha256="a" * 64,
            parser_version="school-major-directory-v1",
            extraction_method="DETERMINISTIC_TABLE",
            class_name="计算机类",
            normalized_class_name="计算机类",
            complete=True,
            members=(
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="080901",
                    school_major_name="计算机科学与技术",
                    base_major_name="计算机科学与技术",
                ),
                major_class_resolution.SchoolDirectoryMember(
                    national_major_code="080902",
                    school_major_name="软件工程",
                    base_major_name="软件工程",
                ),
            ),
            evidence=({"quote": "计算机类 | 计算机科学与技术、软件工程"},),
        )

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类"],
            catalog=None,
            school_major_rows=self.rows,
            plan_rows=[
                plan_row(
                    "计算机类",
                    "包含专业：计算机科学与技术、人工智能",
                )
            ],
            school_directory_candidates=[official],
        )["计算机类"]

        self.assertEqual(len(result), 2)
        scoped = next(
            item
            for item in result
            if item.definition_scope
        )
        official_global = next(
            item
            for item in result
            if not item.definition_scope
        )
        self.assertEqual(scoped.source_type, "PLAN_MEMBER_NOTE")
        self.assertEqual(
            scoped.member_major_names,
            ["计算机科学与技术", "人工智能"],
        )
        self.assertEqual(
            official_global.source_type,
            major_class_resolution.SOURCE_SCHOOL_DIRECTORY,
        )
        self.assertEqual(
            official_global.member_major_names,
            ["计算机科学与技术", "软件工程"],
        )

    def test_multiple_classes_share_one_official_snapshot(self) -> None:
        candidates = [
            major_class_resolution.SchoolDirectoryCandidate(
                snapshot_id="snapshot-shared",
                run_id="run-shared",
                source_url="https://admissions.example.edu.cn/directory",
                source_version="2025-v1",
                content_sha256="d" * 64,
                parser_version="school-major-directory-v1",
                extraction_method="DETERMINISTIC_TABLE",
                class_name=class_name,
                normalized_class_name=class_name,
                complete=True,
                members=(
                    major_class_resolution.SchoolDirectoryMember(
                        national_major_code="",
                        school_major_name=member_name,
                        base_major_name=member_name,
                    ),
                ),
                evidence=({"quote": f"{class_name} | {member_name}"},),
            )
            for class_name, member_name in (
                ("计算机类", "计算机科学与技术"),
                ("交通运输类", "交通运输"),
            )
        ]

        result = major_class_resolution.resolve_school_major_class_definitions(
            university_id=1,
            application_year=2025,
            source_revision_id="revision-1",
            class_names=["计算机类", "交通运输类"],
            catalog=None,
            school_major_rows=self.rows,
            school_directory_candidates=candidates,
        )

        self.assertEqual(
            result["计算机类"][0].source_snapshot_id,
            "snapshot-shared",
        )
        self.assertEqual(
            result["交通运输类"][0].source_snapshot_id,
            "snapshot-shared",
        )
        self.assertEqual(
            result["计算机类"][0].source_extraction_run_id,
            "run-shared",
        )
        self.assertEqual(
            result["交通运输类"][0].source_extraction_run_id,
            "run-shared",
        )


if __name__ == "__main__":
    unittest.main()
