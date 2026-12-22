from __future__ import annotations

import unittest

import enrollment_plan_support as support


class EnrollmentPlanSupportTests(unittest.TestCase):
    def test_classifies_official_special_plan_notes(self) -> None:
        cases = {
            "（外语要求:英语）": support.PLAN_PROGRAM_NORMAL,
            "（国家专项）（外语要求:英语）": (
                support.PLAN_PROGRAM_NATIONAL_SPECIAL
            ),
            "（地方专项）": support.PLAN_PROGRAM_LOCAL_SPECIAL,
            "（高校专项）": support.PLAN_PROGRAM_UNIVERSITY_SPECIAL,
            "（国家专项）（地方专项）": support.PLAN_PROGRAM_UNKNOWN,
            "（中外合作办学）": support.PLAN_PROGRAM_OTHER,
        }
        for note, expected in cases.items():
            with self.subTest(note=note):
                self.assertEqual(
                    support.classify_plan_program_type(note),
                    expected,
                )

    def test_excludes_a_group_when_any_row_is_not_normal(self) -> None:
        rows = [
            plan_row("（105）", "11", "英语", support.PLAN_PROGRAM_NORMAL),
            plan_row("（105）", "8", "翻译", support.PLAN_PROGRAM_NATIONAL_SPECIAL),
            plan_row("（315）", "11", "英语", support.PLAN_PROGRAM_NORMAL),
            plan_row("（106）", "12", "商务英语", support.PLAN_PROGRAM_OTHER),
        ]

        supported = support.v1_supported_plan_rows(rows)

        self.assertEqual(
            [(row["major_group"], row["major_code"]) for row in supported],
            [("（315）", "11"), ("（106）", "12")],
        )

    def test_missing_type_falls_back_to_the_authoritative_note(self) -> None:
        row = plan_row(
            "（315）",
            "11",
            "英语",
            support.PLAN_PROGRAM_NORMAL,
        )
        row.pop("plan_program_type")
        row["major_note"] = "（国家专项）"

        self.assertEqual(support.v1_supported_plan_rows([row]), [])

    def test_directed_admission_is_a_distinct_unsupported_type(self) -> None:
        self.assertEqual(
            support.classify_plan_program_type(
                "（定向就业）（师范）"
            ),
            support.PLAN_PROGRAM_DIRECTED_SPECIAL,
        )
        self.assertEqual(
            support.classify_plan_program_type(
                "（地方优师计划）"
            ),
            support.PLAN_PROGRAM_DIRECTED_SPECIAL,
        )
        self.assertEqual(
            support.classify_plan_program_type(
                "",
                major_name="临床医学（定向）",
            ),
            support.PLAN_PROGRAM_DIRECTED_SPECIAL,
        )
        self.assertNotIn(
            support.PLAN_PROGRAM_DIRECTED_SPECIAL,
            support.V1_SUPPORTED_PLAN_PROGRAM_TYPES,
        )

    def test_art_and_sports_categories_are_classified_as_unsupported(
        self,
    ) -> None:
        art = plan_row(
            "（L艺术类）",
            "11",
            "视觉传达设计",
            support.PLAN_PROGRAM_NORMAL,
        )
        art["category"] = "艺术类（历史）"
        art["batch"] = "艺术类本科批"
        sports = plan_row(
            "（W体育类）",
            "12",
            "体育教育",
            support.PLAN_PROGRAM_NORMAL,
        )
        sports["category"] = "体育类（物理）"
        sports["batch"] = "体育类本科批"

        self.assertEqual(
            support.resolved_plan_program_type(art),
            support.PLAN_PROGRAM_ART_SPECIAL,
        )
        self.assertEqual(
            support.resolved_plan_program_type(sports),
            support.PLAN_PROGRAM_SPORTS_SPECIAL,
        )
        self.assertEqual(
            support.v1_supported_plan_rows([art, sports]),
            [],
        )

    def test_ordinary_plan_keeps_art_or_sports_named_majors(self) -> None:
        rows = [
            {
                **plan_row(
                    "（Y05）",
                    "27",
                    "广播电视编导",
                    support.PLAN_PROGRAM_NORMAL,
                ),
                "category": "历史类",
                "batch": "本科批",
            },
            {
                **plan_row(
                    "（106）",
                    "28",
                    "体育经济与管理",
                    support.PLAN_PROGRAM_NORMAL,
                ),
                "category": "物理类",
                "batch": "本科批",
            },
        ]

        self.assertEqual(len(support.v1_supported_plan_rows(rows)), 2)


def plan_row(
    major_group: str,
    major_code: str,
    major_name: str,
    program_type: str,
) -> dict[str, str | int]:
    return {
        "province": "湖南",
        "application_year": 2025,
        "category": "历史类",
        "batch": "本科批",
        "major_group": major_group,
        "major_code": major_code,
        "major_name": major_name,
        "plan_program_type": program_type,
    }


if __name__ == "__main__":
    unittest.main()
