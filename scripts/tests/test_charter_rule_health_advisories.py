from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "charter_rule_health_advisories.py"
)
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_health_advisories",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterRuleHealthAdvisoryTests(unittest.TestCase):
    def test_cqnu_soft_health_clause_becomes_three_advisories(self) -> None:
        text = (
            "（一）报考师范专业的考生，还应参考相关省市教师资格认定的"
            "体检标准，如身体健康状况不符合相关要求的，建议谨慎报考；"
            "口吃的考生建议谨慎报考师范类专业；考生因身体受限不宜就读"
            "的专业，建议谨慎报考。"
        )

        notices = MODULE.detect_soft_health_advisories(text)

        self.assertEqual(len(notices), 3)
        self.assertEqual(
            [notice.scope_basis for notice in notices],
            ["NAMED_MAJORS", "NAMED_MAJORS", "POLICY_SCOPED"],
        )
        self.assertEqual(
            [notice.major_names for notice in notices],
            [("师范专业",), ("师范类专业",), ()],
        )
        self.assertEqual(
            [notice.start_offset for notice in notices],
            [3, 56, 73],
        )
        self.assertEqual(
            [notice.end_offset for notice in notices],
            [56, 73, 95],
        )
        self.assertTrue(
            all(
                notice.quote in text
                for notice in notices
            )
        )

    def test_hard_or_mixed_health_restriction_is_not_downgraded(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.detect_soft_health_advisories(
                "色弱、色盲考生不能录取化学专业。"
            ),
            (),
        )
        self.assertEqual(
            MODULE.detect_soft_health_advisories(
                "色盲考生不能录取化学专业；"
                "色弱考生建议谨慎报考材料类专业。"
            ),
            (),
        )
        self.assertEqual(
            MODULE.detect_soft_health_advisories(
                "除法学、医疗保险专业外，其余专业均不接收色盲色弱考生；"
                "听力受限、口吃等需慎报医学类专业。"
            ),
            (),
        )

    def test_language_teaching_caution_is_not_health_advisory(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.detect_soft_health_advisories(
                "部分课程采用英语授课，非英语语种考生请慎重报考。"
            ),
            (),
        )


if __name__ == "__main__":
    unittest.main()
