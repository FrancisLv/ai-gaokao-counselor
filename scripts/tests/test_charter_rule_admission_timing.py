from __future__ import annotations

import unittest

import charter_rule_admission_timing as timing


class CharterRuleAdmissionTimingTests(unittest.TestCase):
    def test_translation_streaming_language_requirement_is_advisory(
        self,
    ) -> None:
        notice = timing.detect_post_admission_language_notice(
            "（二）外国语言文学类中的翻译专业，在大类专业分流时"
            "考生语种须为英语。"
        )

        self.assertIsNotNone(notice)
        assert notice is not None
        self.assertEqual(notice.scope_basis, "NAMED_MAJORS")
        self.assertEqual(notice.major_names, ("翻译",))

    def test_school_wide_public_language_is_all_major_advisory(
        self,
    ) -> None:
        notice = timing.detect_post_admission_language_notice(
            "（三）学校以英语作为公共基础外语安排教学。"
        )

        self.assertIsNotNone(notice)
        assert notice is not None
        self.assertEqual(notice.scope_basis, "ALL_MAJORS_EXPLICIT")
        self.assertEqual(notice.major_names, ())

    def test_all_majors_english_public_course_is_all_major_advisory(
        self,
    ) -> None:
        notice = timing.detect_post_admission_language_notice(
            "我校各专业（类）不限制语种，但只开设英语公共课。",
            include_all_majors_public_course=True,
        )

        self.assertIsNotNone(notice)
        assert notice is not None
        self.assertEqual(notice.scope_basis, "ALL_MAJORS_EXPLICIT")
        self.assertEqual(notice.major_names, ())

    def test_post_admission_english_teaching_is_all_major_advisory(
        self,
    ) -> None:
        notice = timing.detect_post_admission_language_notice(
            "为了便于组织教学，考生入学后外语公共课及相关专业课程"
            "将全部采用英语教学，请非英语语种考生慎报。",
            include_all_majors_public_course=True,
        )

        self.assertIsNotNone(notice)
        assert notice is not None
        self.assertEqual(notice.scope_basis, "ALL_MAJORS_EXPLICIT")
        self.assertEqual(notice.major_names, ())

    def test_admission_stage_language_limit_is_not_downgraded(
        self,
    ) -> None:
        self.assertIsNone(
            timing.detect_post_admission_language_notice(
                "翻译专业限招英语语种考生。"
            )
        )
        self.assertIsNone(
            timing.detect_post_admission_language_notice(
                "英语专业只招收外语语种为英语的考生。"
                "计算机科学与技术专业入学后部分课程采用英语授课，"
                "非英语考生请慎重报考。"
            )
        )

    def test_plain_teaching_statement_without_language_notice_is_ignored(
        self,
    ) -> None:
        self.assertIsNone(
            timing.detect_post_admission_language_notice(
                "学校实行学分制管理。"
            )
        )


if __name__ == "__main__":
    unittest.main()
