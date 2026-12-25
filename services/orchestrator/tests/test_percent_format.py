"""面向用户的整数百分比格式与前端 Math.round 保持一致。"""
from __future__ import annotations

import unittest


class WholePercentFormatTests(unittest.TestCase):
    def test_positive_half_percent_boundaries_round_half_up(self):
        from app.run_lifecycle.percent_format import (
            format_whole_percent,
        )

        cases = (
            (0.005, "1%"),
            (0.705, "71%"),
            (0.715, "72%"),
            (0.985, "99%"),
            (0.7149, "71%"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(
                    format_whole_percent(value),
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
