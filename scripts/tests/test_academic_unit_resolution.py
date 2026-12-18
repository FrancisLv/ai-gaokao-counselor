from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import academic_unit_resolution as resolution


def plan_row(
    *,
    group: str,
    code: str,
    name: str,
    program_type: str,
    tuition: int,
    note: str,
) -> dict:
    return {
        "province": "湖南",
        "year": 2025,
        "category": "物理类",
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "plan_program_type": program_type,
        "tuition": tuition,
        "major_note": note,
        "data_revision_id": "adr_test",
    }


class AcademicUnitResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.unit = "北京工业大学北京-都柏林国际学院"
        self.charter = (
            "第八条 北京工业大学北京-都柏林国际学院是中外合作办学机构。\n"
            "第十六条 北京工业大学北京-都柏林国际学院学费为每学年95000元。"
        )
        self.rows = [
            plan_row(
                group="（102）",
                code="3",
                name="电子信息工程",
                program_type="NORMAL",
                tuition=5000,
                note="（实验班）",
            ),
            plan_row(
                group="（203）",
                code="3",
                name="电子信息工程",
                program_type="OTHER",
                tuition=95000,
                note="（中外合作办学）（学费9.5万元/学年、外语单科高考成绩不得低于110分）",
            ),
            plan_row(
                group="（203）",
                code="8",
                name="软件工程",
                program_type="OTHER",
                tuition=95000,
                note="（中外合作办学）（外语单科高考成绩不得低于110分）",
            ),
        ]

    def test_beijing_dublin_derives_two_proposed_offerings(self) -> None:
        proposal = resolution.propose_academic_unit_resolution(
            source_revision_id="00000000-0000-0000-0000-000000000001",
            unit_name=self.unit,
            charter_text=self.charter,
            plan_rows=self.rows,
        )

        self.assertEqual(
            proposal.status,
            resolution.PROPOSED,
        )
        self.assertEqual(
            list(proposal.member_offerings),
            [
                {
                    "major_name": "电子信息工程",
                    "plan_program_type": "OTHER",
                },
                {
                    "major_name": "软件工程",
                    "plan_program_type": "OTHER",
                },
            ],
        )
        self.assertNotIn(
            {
                "major_name": "电子信息工程",
                "plan_program_type": "NORMAL",
            },
            list(proposal.member_offerings),
        )
        self.assertEqual(
            proposal.diagnostics[0]["code"],
            "ACADEMIC_UNIT_DERIVED_CANDIDATE",
        )

    def test_direct_college_name_in_plan_is_auto_verified(self) -> None:
        rows = [
            plan_row(
                group="（203）",
                code="3",
                name="电子信息工程",
                program_type="OTHER",
                tuition=95000,
                note=f"（{self.unit}）",
            )
        ]
        proposal = resolution.propose_academic_unit_resolution(
            source_revision_id="00000000-0000-0000-0000-000000000001",
            unit_name=self.unit,
            charter_text=self.charter,
            plan_rows=rows,
        )

        self.assertEqual(
            proposal.status,
            resolution.AUTO_VERIFIED,
        )
        self.assertEqual(
            list(proposal.member_offerings),
            [
                {
                    "major_name": "电子信息工程",
                    "plan_program_type": "OTHER",
                }
            ],
        )

    def test_cross_group_derived_candidates_fail_closed(self) -> None:
        rows = [
            *self.rows,
            plan_row(
                group="（204）",
                code="9",
                name="金融学",
                program_type="OTHER",
                tuition=95000,
                note="（中外合作办学）",
            ),
        ]
        proposal = resolution.propose_academic_unit_resolution(
            source_revision_id="00000000-0000-0000-0000-000000000001",
            unit_name=self.unit,
            charter_text=self.charter,
            plan_rows=rows,
        )

        self.assertEqual(
            proposal.status,
            resolution.UNRESOLVED,
        )
        self.assertEqual(proposal.member_offerings, ())
        self.assertEqual(
            proposal.diagnostics[0]["code"],
            "ACADEMIC_UNIT_CROSS_GROUP_AMBIGUOUS",
        )

    def test_offering_identity_keeps_same_major_program_types_separate(
        self,
    ) -> None:
        normal = self.rows[0]
        other = self.rows[1]
        offering = {
            "major_name": "电子信息工程",
            "plan_program_type": "OTHER",
        }

        self.assertFalse(
            resolution.offering_matches_row(offering, normal)
        )
        self.assertTrue(
            resolution.offering_matches_row(offering, other)
        )


if __name__ == "__main__":
    unittest.main()
