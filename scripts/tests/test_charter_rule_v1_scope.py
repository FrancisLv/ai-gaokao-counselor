from __future__ import annotations

import unittest

import charter_rule_v1_scope as scope


class CharterRuleV1ScopeTests(unittest.TestCase):
    def test_directed_teacher_program_units_are_out_of_v1_scope(
        self,
    ) -> None:
        texts = (
            (
                "第六条 小学教育（全科教师）专业纳入重庆市农村小学"
                "全科教师定向培养计划，在本科提前批次录取。就业面向"
                "涪陵区、长寿区、江津区、铜梁区、荣昌区等5个区县。"
            ),
            (
                "第七条 地方优师计划采取定向培养的方式，在本科提前"
                "批次录取，就业面向万州区、黔江区等11个区县中学。"
            ),
            (
                "地方优师计划师范生在校期间免学费、免住宿费。在录取"
                "后须签订相关协议，对拒签协议的录取学生，取消其优师"
                "计划录取资格。"
            ),
            "定向类招生专业按本市定向培养政策执行。",
        )

        for text in texts:
            with self.subTest(text=text[:30]):
                decision = scope.classify_source_unit_v1_scope(
                    text,
                    policy_version=(
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                )
                self.assertEqual(
                    decision.decision,
                    scope.V1_SCOPE_OUT_OF_SCOPE,
                )
                self.assertEqual(
                    decision.reason_code,
                    scope.OUT_OF_V1_DIRECTED_SPECIAL,
                )

    def test_art_special_major_restrictions_are_out_of_v1_scope(
        self,
    ) -> None:
        texts = (
            "1.音乐学、音乐表演专业发声器官及呼吸器官无疾病。",
            (
                "3.美术学、绘画、视觉传达设计、环境设计、服装与服饰"
                "设计、数字媒体艺术、影视摄影与制作不招收色盲考生。"
            ),
            (
                "第十二条 音乐表演专业仅招收声乐（美声、民族、通俗"
                "唱法）、钢琴、二胡、古筝、小提琴、大提琴、长笛等"
                "方向的考生。"
            ),
            "第十三条 舞蹈学、舞蹈表演专业只招收中国舞舞种。",
        )

        for text in texts:
            with self.subTest(text=text[:30]):
                decision = scope.classify_source_unit_v1_scope(
                    text,
                    policy_version=(
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                )
                self.assertEqual(
                    decision.decision,
                    scope.V1_SCOPE_OUT_OF_SCOPE,
                )
                self.assertEqual(
                    decision.reason_code,
                    scope.OUT_OF_V1_ART_SPECIAL,
                )

    def test_ordinary_science_color_vision_rule_remains_in_scope(
        self,
    ) -> None:
        decision = scope.classify_source_unit_v1_scope(
            "2.化学、材料类、生物科学、生物技术专业不招收色弱、色盲考生。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(decision.decision, scope.V1_SCOPE_IN_SCOPE)

    def test_mixed_art_and_ordinary_scope_is_not_skipped_wholesale(
        self,
    ) -> None:
        decision = scope.classify_source_unit_v1_scope(
            "化学、视觉传达设计专业不招收色盲考生。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(decision.decision, scope.V1_SCOPE_MIXED)
        self.assertEqual(
            decision.excluded_major_names,
            ("视觉传达设计",),
        )

    def test_explicit_art_and_ordinary_types_are_mixed(self) -> None:
        decision = scope.classify_source_unit_v1_scope(
            "艺术类专业与计算机类专业分别执行不同录取规则。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(decision.decision, scope.V1_SCOPE_MIXED)

    def test_sports_special_restriction_is_out_of_v1_scope(self) -> None:
        decision = scope.classify_source_unit_v1_scope(
            (
                "体育教育专业在非平行志愿投档的批次，以专业成绩为"
                "排序分录取。"
            ),
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(
            decision.decision,
            scope.V1_SCOPE_OUT_OF_SCOPE,
        )
        self.assertEqual(
            decision.reason_code,
            scope.OUT_OF_V1_SPORTS_SPECIAL,
        )

    def test_ordinary_majors_with_art_or_sports_words_remain_in_scope(
        self,
    ) -> None:
        texts = (
            "广播电视编导、戏剧影视文学专业执行普通类专业录取规则。",
            "体育经济与管理专业不限选考科目。",
            "工业设计、服装设计与工程专业学习设计基础课程。",
            "艺术设计学专业按普通类招生计划执行。",
            "设计艺术类专业色盲考生不予录取。",
        )

        for text in texts:
            with self.subTest(text=text):
                decision = scope.classify_source_unit_v1_scope(
                    text,
                    policy_version=(
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                )
                self.assertEqual(
                    decision.decision,
                    scope.V1_SCOPE_IN_SCOPE,
                )

    def test_filter_rule_removes_only_excluded_art_major_scope(
        self,
    ) -> None:
        rule = {
            "scope_basis": "NAMED_MAJORS",
            "major_names": ["化学", "视觉传达设计"],
            "major_scope_items": [
                {
                    "relation": "DIRECT",
                    "source_name": "化学",
                    "evidence": [],
                },
                {
                    "relation": "DIRECT",
                    "source_name": "视觉传达设计",
                    "evidence": [],
                },
            ],
        }

        result = scope.filter_rule_v1_scope(
            rule,
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertIsNotNone(result.rule)
        assert result.rule is not None
        self.assertEqual(result.rule["major_names"], ["化学"])
        self.assertEqual(
            [
                item["source_name"]
                for item in result.rule["major_scope_items"]
            ],
            ["化学"],
        )
        self.assertEqual(
            result.removed_scope_names,
            ("视觉传达设计",),
        )

    def test_filter_rule_drops_art_only_rule(self) -> None:
        result = scope.filter_rule_v1_scope(
            {
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["美术学"],
                "major_scope_items": [
                    {
                        "relation": "DIRECT",
                        "source_name": "美术学",
                        "evidence": [],
                    }
                ],
            },
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertIsNone(result.rule)
        self.assertEqual(result.removed_scope_names, ("美术学",))

    def test_filter_rule_removes_directed_special_plan_only(self) -> None:
        result = scope.filter_rule_v1_scope(
            {
                "scope_basis": "SPECIAL_PLAN",
                "special_plan_names": ["优师计划", "外培计划"],
                "major_names": [],
                "major_scope_items": [
                    {
                        "relation": "DIRECT",
                        "source_name": "优师计划",
                        "evidence": [],
                    },
                    {
                        "relation": "DIRECT",
                        "source_name": "外培计划",
                        "evidence": [],
                    },
                ],
            },
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertIsNotNone(result.rule)
        assert result.rule is not None
        self.assertEqual(
            result.rule["special_plan_names"],
            ["外培计划"],
        )
        self.assertEqual(
            result.removed_scope_names,
            ("优师计划",),
        )

    def test_filter_advisory_drops_art_only_scope(self) -> None:
        self.assertIsNone(
            scope.filter_advisory_v1_scope(
                {
                    "scope_basis": "NAMED_MAJORS",
                    "major_names": ["音乐表演"],
                },
                policy_version=(
                    scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                ),
            )
        )
        filtered = scope.filter_advisory_v1_scope(
            {
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["音乐表演", "化学"],
            },
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )
        self.assertIsNotNone(filtered)
        assert filtered is not None
        self.assertEqual(filtered["major_names"], ["化学"])

    def test_legacy_policy_version_preserves_previous_behavior(self) -> None:
        decision = scope.classify_source_unit_v1_scope(
            "音乐表演专业只招收钢琴方向考生。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V1,
        )

        self.assertEqual(decision.decision, scope.V1_SCOPE_IN_SCOPE)


if __name__ == "__main__":
    unittest.main()
