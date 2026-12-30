"""候选处置记录与资格核验投影回归。"""
from __future__ import annotations

import asyncio
import unittest

from api.algo.v1 import algo_pb2

from app.run_lifecycle.candidate_disposition import (
    QUALIFICATION_STATUS_FAIL,
    QUALIFICATION_STATUS_PASS,
    QUALIFICATION_STATUS_UNAVAILABLE,
    QUALIFICATION_STATUS_UNKNOWN,
    build_candidate_dispositions,
    formal_qualification_results,
    missing_recommendation_projection,
    new_report_fallback_projection,
    qualification_failure_details,
    qualification_guidance_projection,
    qualification_status_label,
    target_from_missing_question,
)


def _candidate(
    code: str,
    name: str,
    group: str,
    *,
    majors: list[dict] | None = None,
) -> dict:
    return {
        "university_id": 100,
        "university_code": code,
        "university_name": name,
        "major_group": group,
        "majors": majors or [],
    }


class CandidateDispositionTests(unittest.TestCase):
    def test_builds_dispositions_with_target_and_recommendations(self):
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": _candidate(
                        "10005",
                        "北京工业大学",
                        "（203）",
                    ),
                    "stage": "CANDIDATE_POOL",
                    "reason_codes": [],
                    "reason_details": [],
                },
                {
                    "candidate": _candidate(
                        "10006",
                        "北京航空航天大学",
                        "（101）",
                    ),
                    "stage": "PROFILE_FILTER",
                    "reason_codes": [
                        "PROFILE_EXCLUDED_CITY"
                    ],
                    "reason_details": [
                        "院校所在城市命中你设置的排除城市：北京"
                    ],
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "10005|（203）",
                    "status": QUALIFICATION_STATUS_PASS,
                    "majors": [],
                },
                {
                    "group_key": "10006|（101）",
                    "status": QUALIFICATION_STATUS_PASS,
                    "majors": [],
                },
            ],
            recommended_ranks={
                ("10005", "203"): 2,
            },
            pending_target={
                "university_code": "10006",
                "university_name": "北京航空航天大学",
                "major_group": "101",
                "school_id": "35",
            },
            scope={
                "application_year": 2025,
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
            },
        )
        by_code = {
            row["university_code"]: row for row in dispositions
        }
        self.assertTrue(
            by_code["10005"]["recommended"]
        )
        self.assertEqual(
            by_code["10005"]["stage"],
            "RECOMMENDED",
        )
        self.assertTrue(
            by_code["10006"]["pending_target"]
        )
        self.assertFalse(
            by_code["10006"]["recommended"]
        )
        self.assertEqual(
            by_code["10006"]["stage"],
            "PROFILE_FILTER",
        )
        self.assertIn(
            "PROFILE_EXCLUDED_CITY",
            by_code["10006"]["reason_codes"],
        )

        visible = formal_qualification_results(
            dispositions
        )
        self.assertEqual(
            [item["university_code"] for item in visible],
            ["10006", "10005"],
        )
        self.assertTrue(visible[0]["pending_target"])
        self.assertFalse(visible[0]["recommended"])

    def test_outside_plan_target_is_explicitly_unverifiable(self):
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": _candidate(
                        "10005",
                        "北京工业大学",
                        "（203）",
                    ),
                    "stage": "CANDIDATE_POOL",
                    "reason_codes": [],
                    "reason_details": [],
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "10005|（203）",
                    "status": QUALIFICATION_STATUS_PASS,
                    "majors": [],
                },
            ],
            recommended_ranks={
                ("10005", "203"): 1,
            },
            pending_target={
                "university_code": "10486",
                "university_name": "武汉大学",
                "major_group": "09",
                "school_id": "20",
            },
            scope={
                "application_year": 2025,
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
            },
        )
        target = next(
            row
            for row in dispositions
            if row["pending_target"]
        )
        self.assertFalse(target["in_current_plan"])
        self.assertEqual(
            target["stage"],
            "OUTSIDE_CURRENT_PLAN",
        )
        self.assertEqual(
            target["qualification_status"],
            QUALIFICATION_STATUS_UNAVAILABLE,
        )
        self.assertIn(
            "当前 湖南2025物理类本科批 招生计划中没有该专业组",
            target["reason_details"][0],
        )
        self.assertEqual(
            qualification_status_label(
                target["qualification_status"]
            ),
            "无法核验",
        )

    def test_pending_target_matches_same_school_by_name_when_plan_code_differs(
        self,
    ):
        candidate = _candidate(
            "1111",
            "北京工业大学",
            "（203）",
        )
        candidate["school_id"] = "30"
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": candidate,
                    "stage": "CANDIDATE_POOL",
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "1111|（203）",
                    "status": QUALIFICATION_STATUS_PASS,
                },
            ],
            recommended_ranks={
                ("1111", "203"): 1,
            },
            pending_target={
                "university_code": "112002700",
                "university_name": "北京工业大学",
                "major_group": "203",
                "school_id": "30",
            },
            scope={
                "application_year": 2025,
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
            },
        )

        self.assertEqual(len(dispositions), 1)
        self.assertEqual(
            dispositions[0]["university_code"],
            "1111",
        )
        self.assertTrue(dispositions[0]["pending_target"])
        self.assertTrue(dispositions[0]["recommended"])
        self.assertEqual(
            dispositions[0]["qualification_status"],
            QUALIFICATION_STATUS_PASS,
        )

        visible = formal_qualification_results(dispositions)
        self.assertEqual(len(visible), 1)
        self.assertEqual(
            (
                visible[0]["university_code"],
                visible[0]["major_group"],
                visible[0]["pending_target"],
                visible[0]["recommended"],
                visible[0]["status"],
            ),
            ("1111", "（203）", True, True, "PASS"),
        )

    def test_missing_recommendation_projects_reason_and_primary_action(self):
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": _candidate(
                        "10001",
                        "U1大学",
                        "01",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
                {
                    "candidate": _candidate(
                        "10002",
                        "U2大学",
                        "01",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
                {
                    "candidate": _candidate(
                        "10003",
                        "U3大学",
                        "01",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "10001|01",
                    "status": QUALIFICATION_STATUS_PASS,
                },
                {
                    "group_key": "10002|01",
                    "status": QUALIFICATION_STATUS_FAIL,
                },
                {
                    "group_key": "10003|01",
                    "status": QUALIFICATION_STATUS_UNKNOWN,
                },
            ],
            recommended_ranks={},
            pending_target=None,
            scope={
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
            },
        )

        by_code = {
            row["university_code"]: row for row in dispositions
        }
        self.assertEqual(
            by_code["10001"]["reason_codes"],
            ["NOT_SELECTED_BY_ALLOCATION"],
        )
        self.assertEqual(
            by_code["10002"]["reason_codes"],
            ["ELIGIBILITY_HARD_REQUIREMENT_NOT_MET"],
        )
        self.assertEqual(
            by_code["10003"]["reason_codes"],
            ["ELIGIBILITY_INFO_REQUIRED"],
        )

        failed = missing_recommendation_projection(
            "为什么推荐报告里没有U2大学01专业组？",
            dispositions,
        )
        self.assertIsNotNone(failed)
        self.assertEqual(failed["status"], "ANSWERED")
        self.assertIn(
            "U2大学 01专业组未进入本次推荐",
            failed["answer"],
        )
        self.assertIn("不满足该专业组的硬性资格要求", failed["answer"])
        self.assertEqual(
            [
                action["action_target"]
                for action in failed["suggested_actions"]
            ],
            ["VIEW_ELIGIBILITY_REQUIREMENTS"],
        )

        unknown = missing_recommendation_projection(
            "为什么推荐里没有U3大学01专业组？",
            dispositions,
        )
        self.assertEqual(
            unknown["suggested_actions"][0]["action_target"],
            "SUPPLEMENT_ELIGIBILITY_INFO",
        )

        allocation = missing_recommendation_projection(
            "为什么推荐里没有U1大学01专业组？",
            dispositions,
        )
        self.assertIn("综合你的偏好和冲稳保配比", allocation["answer"])
        self.assertEqual(
            allocation["suggested_actions"][0]["action_target"],
            "ADJUST_PREFERENCES",
        )

    def test_missing_school_with_multiple_groups_requires_group_selection(self):
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": _candidate(
                        "10001",
                        "北京工业大学",
                        "203",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
                {
                    "candidate": _candidate(
                        "10001",
                        "北京工业大学",
                        "102",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "10001|203",
                    "status": QUALIFICATION_STATUS_PASS,
                },
                {
                    "group_key": "10001|102",
                    "status": QUALIFICATION_STATUS_PASS,
                },
            ],
            recommended_ranks={},
            pending_target=None,
            scope={
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
            },
        )

        projection = missing_recommendation_projection(
            "为什么推荐报告里没有北京工业大学？",
            dispositions,
        )

        self.assertEqual(
            projection["status"],
            "CLARIFICATION_REQUIRED",
        )
        self.assertIn("多个专业组", projection["answer"])
        self.assertIn("203专业组", projection["answer"])
        self.assertIn("102专业组", projection["answer"])
        self.assertEqual(projection["suggested_actions"], [])

    def test_missing_question_target_extraction_handles_natural_word_order(self):
        self.assertEqual(
            target_from_missing_question(
                "为什么北京工业大学203专业组不在推荐里？"
            ),
            {
                "university_code": "",
                "university_name": "北京工业大学",
                "major_group": "203",
                "school_id": "",
            },
        )
        self.assertEqual(
            target_from_missing_question(
                "为什么推荐里看不到同济大学（01）专业组？"
            ),
            {
                "university_code": "",
                "university_name": "同济大学",
                "major_group": "01",
                "school_id": "",
            },
        )

        fallback = new_report_fallback_projection(
            target_from_missing_question(
                "为什么推荐里没有同济大学01专业组？"
            )
        )
        self.assertIn("不能从旧报告反推", fallback["answer"])
        self.assertEqual(
            fallback["suggested_actions"][0]["action_target"],
            "START_FORMAL_REPORT",
        )

    def test_qualification_guidance_opens_existing_report_result(self):
        projection = qualification_guidance_projection(
            {
                "candidate_ref": "candidate:1001|203",
                "university_code": "1001",
                "university_name": "北京工业大学",
                "major_group": "203",
                "school_id": "school-1001",
                "qualification_status": QUALIFICATION_STATUS_PASS,
                "qualification_reason_details": [],
            },
            include_result=True,
        )

        self.assertEqual(projection["status"], "ANSWERED")
        self.assertIn(
            "北京工业大学 203专业组",
            projection["answer"],
        )
        self.assertIn("未发现硬性限制", projection["answer"])
        self.assertEqual(
            (
                projection["suggested_actions"][0][
                    "action_target"
                ],
                projection["suggested_actions"][0][
                    "target_university_code"
                ],
                projection["suggested_actions"][0][
                    "target_major_group"
                ],
            ),
            ("OPEN_QUALIFICATION", "1001", "203"),
        )

    def test_single_subject_failure_detail_uses_actual_and_required_scores(
        self,
    ):
        details = qualification_failure_details(
            {
                "single_subject_scores.外语": {
                    "state": "PROVIDED",
                    "value": 100,
                }
            },
            {
                "dublin_college_foreign_language_min": {
                    "rule_type": "SINGLE_SUBJECT_MIN",
                    "reason_code": "FOREIGN_LANGUAGE_SCORE_MIN",
                    "expression": {
                        "op": "NOT",
                        "child": {
                            "op": "GTE",
                            "field": "single_subject_scores.外语",
                            "value": 110,
                        },
                    },
                }
            },
            ("dublin_college_foreign_language_min",),
        )

        self.assertEqual(
            details,
            ["外语单科成绩为100分，低于该专业组要求的最低110分"],
        )

    def test_eligibility_failure_keeps_specific_reason_in_projection(self):
        reason = "外语单科成绩为100分，低于该专业组要求的最低110分"
        dispositions = build_candidate_dispositions(
            algorithm_dispositions=[
                {
                    "candidate": _candidate(
                        "1111",
                        "北京工业大学",
                        "（203）",
                    ),
                    "stage": "CANDIDATE_POOL",
                },
            ],
            eligibility_groups=[
                {
                    "group_key": "1111|（203）",
                    "status": QUALIFICATION_STATUS_FAIL,
                    "failure_details": [reason],
                },
            ],
            recommended_ranks={},
            pending_target=None,
            scope={
                "application_year": 2025,
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
            },
        )
        projection = missing_recommendation_projection(
            "为什么没有北京工业大学203专业组？",
            dispositions,
        )

        self.assertEqual(
            dispositions[0]["qualification_reason_details"],
            [reason],
        )
        self.assertIn(reason, projection["answer"])

    def test_service_maps_published_rule_to_specific_failure_detail(self):
        from app.run_lifecycle.service import RunLifecycle

        class FakeResult:
            async def fetchall(self):
                return [
                    {
                        "rule_key": (
                            "dublin_college_foreign_language_min"
                        ),
                        "version": 9,
                        "rule_type": "SINGLE_SUBJECT_MIN",
                        "expression": {
                            "op": "NOT",
                            "child": {
                                "op": "GTE",
                                "field": "single_subject_scores.外语",
                                "value": 110,
                            },
                        },
                        "reason_code": "FOREIGN_LANGUAGE_SCORE_MIN",
                    }
                ]

        class FakeConnection:
            def __init__(self):
                self.query = ""
                self.params = None

            async def execute(self, query, params):
                self.query = query
                self.params = params
                return FakeResult()

        connection = FakeConnection()
        eligibility = algo_pb2.EvaluateEligibilityReply(
            groups=[
                algo_pb2.GroupEligibility(
                    group_key="1111|（203）",
                    status=(
                        algo_pb2.GroupEligibilityStatus
                        .GROUP_ELIGIBILITY_STATUS_FAIL
                    ),
                    majors=[
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=(
                                algo_pb2.MajorEligibilityStatus
                                .MAJOR_ELIGIBILITY_STATUS_FAIL
                            ),
                            failure_rule_keys=[
                                "dublin_college_foreign_language_min"
                            ],
                        )
                    ],
                )
            ]
        )

        groups = asyncio.run(
            RunLifecycle._eligibility_disposition_groups(
                connection,
                release_id="rel-vp-test",
                eligibility=eligibility,
                profile_fields={
                    "single_subject_scores.外语": {
                        "state": "PROVIDED",
                        "value": 100,
                    }
                },
            )
        )

        self.assertEqual(
            groups[0]["failure_details"],
            ["外语单科成绩为100分，低于该专业组要求的最低110分"],
        )
        self.assertIn(
            "dublin_college_foreign_language_min",
            connection.params[1],
        )
        self.assertIn(
            "review_status = 'PUBLISHED'",
            connection.query,
        )
        self.assertIn("revoked_at IS NULL", connection.query)


if __name__ == "__main__":
    unittest.main()
