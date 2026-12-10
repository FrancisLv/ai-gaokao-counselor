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
