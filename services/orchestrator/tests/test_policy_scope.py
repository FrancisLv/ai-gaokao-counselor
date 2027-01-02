from __future__ import annotations

import unittest

from app.run_lifecycle.major_catalog import (
    MajorCatalogSnapshot,
)
from app.run_lifecycle.policy_scope_validation import (
    POLICY_SCOPE_EXPANSION_REASON,
    validate_policy_scope,
)


def _catalog(*names: str) -> MajorCatalogSnapshot:
    return MajorCatalogSnapshot(
        catalog_version="cn-undergraduate-2025-full-v1",
        application_year=2025,
        major_names=tuple(names),
    )


class PolicyScopeValidatorTests(unittest.TestCase):
    def test_predicate_before_major_word_does_not_expand_scope(
        self,
    ):
        source = (
            "不招色盲的专业：美术学、计算机科学与技术。"
            "色盲、色弱考生均限报专业：视觉传达设计。"
            "不招单色识别不全者的专业：人工智能。"
        )
        answer = (
            "色弱考生均限报专业包括：视觉传达设计。"
            "色盲、色盲色弱和单色识别不全者分别不能报的"
            "专业如下：计算机科学与技术、人工智能。"
        )

        result = validate_policy_scope(
            answer_text=answer,
            bound_source_texts=(source,),
            major_catalog=_catalog(
                "视觉传达设计",
                "计算机科学与技术",
                "人工智能",
            ),
        )

        self.assertTrue(result.allowed, result)

    def test_known_major_outside_evidence_is_rejected(self):
        for answer in (
            "动画专业也建议慎重填报。",
            "动画等相关专业也建议慎重填报。",
        ):
            with self.subTest(answer=answer):
                result = validate_policy_scope(
                    answer_text=answer,
                    bound_source_texts=(
                        "建议色盲考生慎重填报视觉传达设计、"
                        "环境设计等专业。",
                    ),
                    major_catalog=_catalog(
                        "动画",
                        "视觉传达设计",
                        "环境设计",
                    ),
                )

                self.assertFalse(result.allowed)
                self.assertEqual(
                    result.reason,
                    POLICY_SCOPE_EXPANSION_REASON,
                )
                self.assertEqual(
                    result.detail,
                    "ungrounded_major:动画",
                )

    def test_major_group_word_is_not_treated_as_major(
        self,
    ):
        result = validate_policy_scope(
            answer_text=(
                "动画专业组的外语单科要求如下："
                "视觉传达设计。"
            ),
            bound_source_texts=(
                "视觉传达设计专业英语单科不低于110分。",
            ),
            major_catalog=_catalog(
                "动画",
                "视觉传达设计",
            ),
        )

        self.assertTrue(result.allowed, result)

    def test_explicit_colon_list_rejects_ungrounded_known_major(
        self,
    ):
        result = validate_policy_scope(
            answer_text=(
                "不招色盲的专业：视觉传达设计、"
                "环境设计、动画。"
            ),
            bound_source_texts=(
                "不招色盲的专业：视觉传达设计、环境设计。",
            ),
            major_catalog=_catalog(
                "视觉传达设计",
                "环境设计",
                "动画",
            ),
        )

        self.assertFalse(result.allowed)
        self.assertEqual(
            result.detail,
            "ungrounded_list_item:动画",
        )

    def test_explicit_colon_list_rejects_unknown_invented_item(
        self,
    ):
        for answer in (
            "不能报的专业如下：视觉传达设计、量子魔法。",
            (
                "说明：不能报的专业如下：视觉传达设计、"
                "量子魔法。"
            ),
            (
                "不能报的专业如下：视觉传达设计、"
                "量子魔法专业（实验班）。"
            ),
        ):
            with self.subTest(answer=answer):
                result = validate_policy_scope(
                    answer_text=answer,
                    bound_source_texts=(
                        "不能报的专业：视觉传达设计。",
                    ),
                    major_catalog=_catalog("视觉传达设计"),
                )

                self.assertFalse(result.allowed)
                self.assertEqual(
                    result.detail,
                    "ungrounded_list_item:量子魔法",
                )

    def test_etc_major_list_checks_each_item(self):
        valid = validate_policy_scope(
            answer_text=(
                "建筑学、城乡规划等专业色盲考生限报。"
            ),
            bound_source_texts=(
                "建筑学、城乡规划等专业色盲考生限报。",
            ),
            major_catalog=_catalog("建筑学", "城乡规划"),
        )
        self.assertTrue(valid.allowed, valid)

        invalid = validate_policy_scope(
            answer_text=(
                "建筑学、城乡规划、动画等专业色盲考生限报。"
            ),
            bound_source_texts=(
                "建筑学、城乡规划等专业色盲考生限报。",
            ),
            major_catalog=_catalog(
                "建筑学",
                "城乡规划",
                "动画",
            ),
        )
        self.assertFalse(invalid.allowed)
        self.assertEqual(
            invalid.detail,
            "ungrounded_list_item:动画",
        )

    def test_inline_major_list_strips_predicate_introduction(self):
        source = (
            "色盲考生限报视觉传达设计、环境设计等专业；"
            "色盲、色弱考生限报建筑学、城乡规划等专业。"
        )
        answer = (
            "色盲考生限报视觉传达设计、环境设计等专业；"
            "色盲、色弱考生限报建筑学、城乡规划等专业。"
        )

        allowed = validate_policy_scope(
            answer_text=answer,
            bound_source_texts=(source,),
            major_catalog=_catalog(
                "建筑学",
                "城乡规划",
                "视觉传达设计",
                "环境设计",
            ),
        )
        self.assertTrue(allowed.allowed, allowed)

        rejected = validate_policy_scope(
            answer_text=(
                "色盲考生限报视觉传达设计、环境设计、"
                "量子魔法等专业。"
            ),
            bound_source_texts=(source,),
            major_catalog=_catalog(
                "建筑学",
                "城乡规划",
                "视觉传达设计",
                "环境设计",
            ),
        )
        self.assertFalse(rejected.allowed)
        self.assertEqual(
            rejected.detail,
            "ungrounded_list_item:量子魔法",
        )

    def test_candidate_major_must_appear_in_bound_evidence(self):
        result = validate_policy_scope(
            answer_text="该专业组包含计算机科学与技术。",
            bound_source_texts=(
                "该专业组外语单科成绩不得低于110分。",
            ),
            candidate_major_names=("计算机科学与技术",),
            major_catalog=_catalog("计算机科学与技术"),
        )

        self.assertFalse(result.allowed)
        self.assertEqual(
            result.detail,
            "ungrounded_candidate_major:计算机科学与技术",
        )

    def test_universal_scope_expansion_remains_blocked(self):
        result = validate_policy_scope(
            answer_text="该专业组所有专业都建议慎重填报。",
            bound_source_texts=(
                "建议色盲考生慎重填报视觉传达设计、"
                "环境设计等专业。",
            ),
            major_catalog=_catalog(
                "视觉传达设计",
                "环境设计",
            ),
        )

        self.assertFalse(result.allowed)
        self.assertEqual(
            result.detail,
            "universal_scope_expansion",
        )


if __name__ == "__main__":
    unittest.main()
