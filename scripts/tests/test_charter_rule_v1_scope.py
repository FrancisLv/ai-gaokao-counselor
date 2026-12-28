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

    def test_art_and_regular_restrictions_in_one_clause_are_mixed(
        self,
    ) -> None:
        texts = (
            "艺术类、计算机类专业要求无色盲。",
            (
                "第十八条 体检标准参照执行《普通高等学校招生体检"
                "工作指导意见》及有关补充规定，对指导意见中第一条"
                "列出的六类疾病者不予录取；所有艺术类专业、交通运输"
                "（中外合作办学）专业要求无色盲，能准确识别红、黄、"
                "绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、"
                "几何图形；纳米材料与技术（中外合作办学）、环境工程"
                "（中外合作办学）专业要求无色盲色弱，能准确识别红、黄、"
                "绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、"
                "几何图形。"
            ),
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
                    scope.V1_SCOPE_MIXED,
                )
                self.assertEqual(
                    decision.excluded_domains,
                    ("ART",),
                )

    def test_directed_plan_named_major_remains_out_of_v1_scope(
        self,
    ) -> None:
        decision = scope.classify_source_unit_v1_scope(
            "地方优师计划中的小学教育专业只招男生。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(
            decision.decision,
            scope.V1_SCOPE_OUT_OF_SCOPE,
        )
        self.assertEqual(
            decision.reason_code,
            scope.OUT_OF_V1_DIRECTED_SPECIAL,
        )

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

    def test_music_qualifier_notation_matches_art_scope(self) -> None:
        decision = scope.classify_source_unit_v1_scope(
            (
                "11.音乐学[器乐]本科专业只招小提琴、钢琴器种考生；"
                "音乐教育[器乐主项]本科专业只招钢琴、琵琶器种考生。"
            ),
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertEqual(
            decision.decision,
            scope.V1_SCOPE_OUT_OF_SCOPE,
        )
        self.assertEqual(decision.reason_code, scope.OUT_OF_V1_ART_SPECIAL)
        self.assertIn("音乐学", decision.excluded_major_names)
        self.assertIn("音乐教育", decision.excluded_major_names)

    def test_parent_context_applies_to_numbered_health_subitems(
        self,
    ) -> None:
        context = (
            "13.航空服务艺术与管理专业报考条件"
            "航空服务艺术与管理为校企合作专业，考生身体要求以当年"
            "高考体检表为准，相关要求如下："
        )
        children = (
            "（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；",
            "（3）五官端正、身材匀称、肤色健康，无“X”形腿、“O”形腿，"
            "无骨关节疾病或畸形；",
            "（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、无自残型疤痕；",
            "（5）无精神病史，肝功能正常，无各类慢性疾病；",
        )

        for text in children:
            with self.subTest(text=text[:20]):
                own = scope.classify_source_unit_v1_scope(
                    text,
                    policy_version=(
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                )
                inherited = scope.classify_source_unit_v1_scope(
                    text,
                    policy_version=(
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                    context_text=context,
                )
                self.assertEqual(own.decision, scope.V1_SCOPE_IN_SCOPE)
                self.assertEqual(
                    inherited.decision,
                    scope.V1_SCOPE_OUT_OF_SCOPE,
                )
                self.assertEqual(
                    inherited.reason_code,
                    scope.OUT_OF_V1_ART_SPECIAL,
                )

    def test_natural_language_is_not_misread_as_mixed_scope(self) -> None:
        texts = (
            (
                "7.航空服务艺术与管理本科专业录取规则"
                "航空服务艺术与管理的专业成绩使用河北省服装表演类"
                "专业统考成绩。执行河北省艺术类相应类别平行志愿投档规则。"
            ),
            (
                "8.体育类本科专业录取规则文化和专业成绩均达到生源省份"
                "录取控制分数线的进档考生，采用专业志愿优先的方法按"
                "综合成绩从高分到低分录取。"
            ),
        )

        for text in texts:
            with self.subTest(text=text[:20]):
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

        explicit_mixed = scope.classify_source_unit_v1_scope(
            "艺术类专业与计算机类专业分别执行不同录取规则。",
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )
        self.assertEqual(
            explicit_mixed.decision,
            scope.V1_SCOPE_MIXED,
        )

    def test_scope_item_levels_identify_parent_and_children(self) -> None:
        self.assertEqual(scope.scope_item_level("13.航空服务..."), 3)
        self.assertEqual(scope.scope_item_level("（1）男生身高..."), 4)
        self.assertEqual(scope.scope_item_level("（一）普通要求"), 2)
        self.assertTrue(
            scope.scope_parent_lead_in("航空服务艺术与管理专业要求如下：")
        )
        self.assertFalse(
            scope.scope_parent_lead_in("（6）其它身体条件按指导意见执行。")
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
        self.assertEqual(
            result.exclusion_reason_code,
            scope.OUT_OF_V1_ART_SPECIAL,
        )

    def test_filter_rule_removes_generic_art_admission_class(
        self,
    ) -> None:
        ordinary_names = [
            "交通运输（中外合作办学）",
            "纳米材料与技术（中外合作办学）",
            "环境工程（中外合作办学）",
        ]
        rule = {
            "scope_basis": "NAMED_MAJORS",
            "major_names": ["艺术类", "艺术类专业", *ordinary_names],
            "major_scope_items": [
                {
                    "relation": "DIRECT",
                    "source_name": name,
                    "evidence": [],
                }
                for name in ["艺术类", "艺术类专业", *ordinary_names]
            ],
        }

        result = scope.filter_rule_v1_scope(
            rule,
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertIsNotNone(result.rule)
        assert result.rule is not None
        self.assertEqual(result.removed_scope_names, ("艺术类",))
        self.assertEqual(
            result.rule["major_names"],
            [
                "交通运输(中外合作办学)",
                "纳米材料与技术(中外合作办学)",
                "环境工程(中外合作办学)",
            ],
        )
        self.assertEqual(
            scope.v1_scope_exclusion_records(result),
            [
                {
                    "major_names": ["艺术类"],
                    "reason_code": scope.OUT_OF_V1_ART_SPECIAL,
                    "policy_version": (
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                    "art_special_major_roster_version": (
                        scope.ART_SPECIAL_MAJOR_ROSTER_VERSION
                    ),
                }
            ],
        )

    def test_filter_rule_builds_structured_v1_scope_exclusions(
        self,
    ) -> None:
        result = scope.filter_rule_v1_scope(
            {
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["地理科学", "美术学", "绘画"],
                "major_scope_items": [
                    {
                        "relation": "DIRECT",
                        "source_name": "地理科学",
                        "evidence": [],
                    },
                    {
                        "relation": "DIRECT",
                        "source_name": "美术学",
                        "evidence": [],
                    },
                    {
                        "relation": "DIRECT",
                        "source_name": "绘画",
                        "evidence": [],
                    },
                ],
            },
            policy_version=scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )

        self.assertIsNotNone(result.rule)
        self.assertEqual(
            scope.v1_scope_exclusion_records(result),
            [
                {
                    "major_names": ["美术学", "绘画"],
                    "reason_code": scope.OUT_OF_V1_ART_SPECIAL,
                    "policy_version": (
                        scope.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                    "art_special_major_roster_version": (
                        scope.ART_SPECIAL_MAJOR_ROSTER_VERSION
                    ),
                }
            ],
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
