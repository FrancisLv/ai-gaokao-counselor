"""#41：确认画像后自动发布受控 V1_FORMAL 报告。"""
from __future__ import annotations

import asyncio
import unittest
from uuid import UUID

import grpc

from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


class SpecialPlanReportNoticeTests(unittest.TestCase):
    def test_report_scope_notice_excludes_all_official_special_plans(self):
        from app.run_lifecycle.report import REQUIRED_NOTICE_TEXTS

        notice = REQUIRED_NOTICE_TEXTS["RISK_NOTICE"]
        self.assertIn("国家专项", notice)
        self.assertIn("地方专项", notice)
        self.assertIn("高校专项", notice)
        self.assertIn("艺术类", notice)
        self.assertIn("体育类", notice)
        self.assertIn("定向类", notice)
        self.assertIn("不代表考生不具备专项资格", notice)

    def test_report_declares_drawing_foundation_is_self_declared(self):
        from app.run_lifecycle.report import REQUIRED_NOTICE_TEXTS

        disclaimer = REQUIRED_NOTICE_TEXTS["DISCLAIMER"]
        self.assertIn("绘画基础", disclaimer)
        self.assertIn("考生自述", disclaimer)
        self.assertIn("最终录取仍以学校审核为准", disclaimer)

    def test_advisory_display_state_matches_confirmed_profile(self):
        from app.run_lifecycle.service import (
            eligibility_advisory_display_state,
        )

        field = "physical_exam.color_vision"
        values = ("COLOR_WEAK", "COLOR_BLIND")
        self.assertEqual(
            eligibility_advisory_display_state(
                {
                    field: {
                        "state": "CONFIRMED",
                        "value": "COLOR_BLIND",
                    }
                },
                field,
                values,
            ),
            "MATCHED",
        )
        self.assertEqual(
            eligibility_advisory_display_state(
                {
                    field: {
                        "state": "CONFIRMED",
                        "value": "NORMAL",
                    }
                },
                field,
                values,
            ),
            "SUPPRESSED",
        )
        self.assertEqual(
            eligibility_advisory_display_state(
                {field: {"state": "UNKNOWN", "value": None}},
                field,
                values,
            ),
            "GENERIC",
        )

    def test_report_advisory_matches_candidate_by_university_id(self):
        from app.run_lifecycle.report import (
            ReportCandidate,
            ReportEligibilityAdvisory,
            ReportMajor,
            _applicable_report_advisories,
        )

        candidate = ReportCandidate(
            identity="4305|（111）",
            university_id=2394,
            university_code="4305",
            university_name="湖南农业大学",
            major_group="（111）",
            final_rank=1,
            probability=0.67,
            strategy_tier="稳",
            utility_score=None,
            majors=(
                ReportMajor(
                    major_code="46",
                    major_name="农学",
                    subject_req="首选物理，再选化学",
                    duration="四年",
                    min_score=520,
                    min_rank=40000,
                    reference_year=2024,
                    admission_probability=0.7,
                    probability_data_years=1,
                    probability_sample_years=(2024,),
                    plan_count=10,
                    tuition=4500.0,
                    recommended=True,
                    recommendation_rank=1,
                    selectable=True,
                    unavailable_reason="",
                ),
            ),
            history=(),
            plan_count=10,
            previous_plan_count=None,
            plan_adjust_factor=None,
        )
        advisory = ReportEligibilityAdvisory(
            advisory_id="advisory-color-vision",
            advisory_key="advisory_test",
            kind="HEALTH",
            label="体检提醒",
            condition_text="色盲、色弱谨慎填报的专业：农学",
            message="色盲、色弱考生请谨慎填报。",
            severity="CAUTION",
            source_unit_id="rsu_test",
            evidence_quote="色盲、色弱谨慎填报。",
            scope_basis="NAMED_MAJORS",
            major_group="（111）",
            major_code="46",
            major_name="农学",
            display_state="GENERIC",
            content_sha256="a" * 64,
            university_id=2394,
            university_code="432000900",
        )

        self.assertEqual(
            _applicable_report_advisories(
                (advisory,),
                (candidate,),
            ),
            (advisory,),
        )

    def test_report_payload_persists_stable_school_identity_without_changing_display_code(self):
        from app.run_lifecycle.report import _report_payload
        from evidence import (
            QualificationSummary,
            RequiredNotice,
            VerificationScope,
        )

        preview = {
            "audit_basis": {"sample_years": [2024]},
            "rank": 15860,
            "percentile": 0.1234,
            "wishlist": {
                "candidates": [
                    {
                        "cwp": {
                            "candidate": {
                                "university_id": 1676,
                                "university_code": "1111",
                                "school_id": "30",
                                "university_name": "北京工业大学",
                                "major_group": "（203）",
                                "majors": [
                                    {
                                        "major_code": "01",
                                        "major_name": "计算机类",
                                        "selectable": True,
                                    }
                                ],
                                "history_data": [],
                            },
                            "prob": {
                                "probability": 0.72,
                                "category": "稳",
                            },
                        },
                        "final_rank": 1,
                        "plan_count": 10,
                    }
                ]
            },
        }
        report = _report_payload(
            preview=preview,
            scope=VerificationScope(
                province="湖南",
                application_year=2025,
                category="物理类",
                batch="本科批",
                school_id=None,
            ),
            qualification=QualificationSummary(
                status="COMPLETE",
                coverage=(),
                groups=(),
                conflict_count=0,
                unknown_count=0,
            ),
            notices=tuple(
                RequiredNotice(
                    notice_type=notice_type,
                    normalized_text=notice_type,
                    content_sha256="a" * 64,
                    evidence_refs=(),
                )
                for notice_type in (
                    "RISK_NOTICE",
                    "DISCLAIMER",
                    "NO_ADMISSION_GUARANTEE",
                )
            ),
            claims=(),
        )
        section = next(
            item
            for item in report["sections"]
            if str(item.get("section_key", "")).startswith("candidate:")
        )

        self.assertEqual(section["university_id"], 1676)
        self.assertEqual(section["school_id"], "30")
        self.assertEqual(section["university_code"], "1111")
        self.assertIn("院校代码 1111", section["body"])


class FakeReportNarrativeWriter:
    def __init__(
        self,
        *,
        overview: str,
        candidate_reasons: tuple[str, ...],
        note: str | None = None,
    ) -> None:
        self.overview = overview
        self.candidate_reasons = candidate_reasons
        self.note = note
        self.requests = []

    async def compose(self, request):
        from app.run_lifecycle.report import ReportNarrative

        self.requests.append(request)
        return ReportNarrative(
            overview=self.overview,
            candidate_reasons=self.candidate_reasons,
            note=self.note,
        )


class UnavailableReportNarrativeWriter:
    async def compose(self, request):
        from app.run_lifecycle.report import ReportNarrativeUnavailable

        raise ReportNarrativeUnavailable("PROVIDER_TIMEOUT")


class SchemaPollutingReportNarrativeWriter:
    async def compose(self, request):
        from types import SimpleNamespace

        return SimpleNamespace(
            overview="方案兼顾不同录取机会。",
            candidate_reasons=("该院校专业组可作为重点核对对象。",),
            note=None,
            evidence_refs=("ev-forged",),
        )


class RewriteOnceReportNarrativeWriter:
    def __init__(self) -> None:
        self.calls = 0

    async def compose(self, request):
        from app.run_lifecycle.report import (
            ReportNarrative,
            ReportNarrativeRewriteRequired,
        )

        self.calls += 1
        if self.calls == 1:
            raise ReportNarrativeRewriteRequired("NARRATIVE_RETRY")
        return ReportNarrative(
            overview="方案兼顾不同录取机会，请结合个人偏好谨慎复核。",
            candidate_reasons=("该院校专业组可作为重点核对对象。",),
        )


class FormalReportLifecycleTests(RunLifecyclePostgresTest):
    async def test_formal_report_freezes_stable_school_identity(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        conn = await self._connect()
        try:
            university_id = (
                await (
                    await conn.execute(
                        """
                        INSERT INTO university (
                            school_id, enrollment_code, name, province
                        ) VALUES (
                            '30', '1111', '北京工业大学', '北京'
                        )
                        RETURNING id
                        """
                    )
                ).fetchone()
            )["id"]
        finally:
            await conn.close()
        algo = FakeAlgoClient()
        algo.candidate.candidate.university_id = int(university_id)
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-stable-school-identity",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-stable-school",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="stable-school-submit",
            )
        )
        waiting = await self._wait_for_interrupt(
            lifecycle,
            submitted.run_id,
            principal_id="principal-stable-school",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-stable-school",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="stable-school-confirm",
            )
        )
        completed = await self._wait_for_terminal(
            lifecycle,
            submitted.run_id,
            principal_id="principal-stable-school",
        )
        section = next(
            item
            for item in completed.formal_result.report["sections"]
            if str(item.get("section_key", "")).startswith("candidate:")
        )

        self.assertEqual(section["university_id"], int(university_id))
        self.assertEqual(section["school_id"], "30")
        self.assertEqual(section["university_code"], "U001")
        self.assertIn("院校代码 U001", section["body"])

    async def test_confirmed_profile_publishes_a_deterministic_formal_report(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        release_id = await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-formal-report",
            algo_client=FakeAlgoClient(),
        )
        self.addAsyncCleanup(lifecycle.close)
        async def sample_advisories(_conn, *, release_id, fields):
            from app.run_lifecycle.report import (
                ReportEligibilityAdvisory,
                ReportPolicyReference,
            )

            return (
                ReportEligibilityAdvisory(
                    advisory_id="advisory-1",
                    advisory_key="advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
                    kind="HEALTH",
                    label="体检提醒",
                    condition_text="色盲、色弱",
                    message="色盲、色弱考生请谨慎填报。",
                    severity="CAUTION",
                    source_unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    evidence_quote="色盲、色弱谨慎填报。",
                    scope_basis="NAMED_MAJORS",
                    major_group="01",
                    major_code="M01",
                    major_name="测试专业",
                    display_state="MATCHED",
                    content_sha256="a" * 64,
                    university_code="U001",
                ),
                ReportEligibilityAdvisory(
                    advisory_id="advisory-2",
                    advisory_key="advisory_bbbbbbbbbbbbbbbbbbbbbbbb",
                    kind="HEALTH",
                    label="体检提醒",
                    condition_text="不能准确识别指定颜色",
                    message="不能准确识别指定颜色的考生请谨慎填报。",
                    severity="CAUTION",
                    source_unit_id="rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
                    evidence_quote="不能准确识别指定颜色者谨慎填报。",
                    scope_basis="NAMED_MAJORS",
                    major_group="01",
                    major_code="M01",
                    major_name="测试专业",
                    display_state="GENERIC",
                    content_sha256="b" * 64,
                    university_code="U001",
                ),
                ReportEligibilityAdvisory(
                    advisory_id="advisory-school",
                    advisory_key="advisory_cccccccccccccccccccccccc",
                    kind="HEALTH",
                    label="体检提醒",
                    condition_text="指导意见第一条和第三条相关疾病",
                    message="请按相关政策条款核对拟报专业。",
                    severity="CAUTION",
                    source_unit_id="rsu_cccccccccccccccccccccccc",
                    evidence_quote="谨慎填报相关专业。",
                    scope_basis="POLICY_SCOPED",
                    major_group="",
                    major_code="",
                    major_name="",
                    display_state="GENERIC",
                    content_sha256="c" * 64,
                    university_code="U001",
                    policy_references=(
                        ReportPolicyReference(
                            policy_reference_id=(
                                "00000000-0000-0000-0000-000000000084"
                            ),
                            policy_identity_id=(
                                "national_physical_exam_guidance_2003"
                            ),
                            policy_title="普通高等学校招生体检工作指导意见",
                            document_number="教学〔2003〕3号",
                            issuers=("教育部", "卫生部", "中国残疾人联合会"),
                            revision_id="policy_revision_physical_exam",
                            revision_label="moe-2026-12-12",
                            clause_id="article-1",
                            clause_path="article-1",
                            clause_heading="一、患有下列疾病者，学校可以不予录取",
                            clause_text=(
                                "1、严重心脏病……；2、重症支气管扩张、"
                                "哮喘……；6、结核病除下列情况外可以不予录取。"
                            ),
                            official_url=(
                                "http://www.moe.gov.cn/srcsite/A15/moe_776/"
                                "s3258/200303/t20030303_79883.html"
                            ),
                            official_view_url=(
                                "https://yz.chsi.com.cn/kyzx/zcdh/"
                                "200809/20080903/8145649.html"
                            ),
                            backup_url=(
                                "https://www.sceea.cn/Html/202306/"
                                "Newsdetail_3238.html"
                            ),
                            link_state="PRIMARY",
                            revision_sha256="d" * 64,
                            clause_sha256="e" * 64,
                        ),
                    ),
                ),
                ReportEligibilityAdvisory(
                    advisory_id="advisory-other-school",
                    advisory_key="advisory_dddddddddddddddddddddddd",
                    kind="HEALTH",
                    label="体检提醒",
                    condition_text="其他学校全体专业提醒",
                    message="这条提醒不属于本报告推荐的学校。",
                    severity="CAUTION",
                    source_unit_id="rsu_dddddddddddddddddddddddd",
                    evidence_quote="其他学校提醒。",
                    scope_basis="ALL_MAJORS_EXPLICIT",
                    major_group="",
                    major_code="",
                    major_name="",
                    display_state="GENERIC",
                    content_sha256="d" * 64,
                    university_code="U999",
                ),
                ReportEligibilityAdvisory(
                    advisory_id="advisory-other-school-major",
                    advisory_key="advisory_eeeeeeeeeeeeeeeeeeeeeeee",
                    kind="HEALTH",
                    label="体检提醒",
                    condition_text="其他学校同组专业提醒",
                    message="院校代码不同，不能串入当前学校的专业行。",
                    severity="CAUTION",
                    source_unit_id="rsu_eeeeeeeeeeeeeeeeeeeeeeee",
                    evidence_quote="其他学校专业提醒。",
                    scope_basis="NAMED_MAJORS",
                    major_group="01",
                    major_code="M01",
                    major_name="测试专业",
                    display_state="GENERIC",
                    content_sha256="e" * 64,
                    university_code="U999",
                ),
            )

        lifecycle._load_report_eligibility_advisories = sample_advisories
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertEqual(completed.result.result_kind, "V1_FORMAL")
        self.assertEqual(completed.release_id, release_id)
        self.assertIsNotNone(completed.formal_result)
        self.assertEqual(
            completed.formal_result.verification_report["status"],
            "PASS",
        )
        self.assertEqual(
            completed.formal_result.report["report_version"],
            "m5b-report-v1",
        )
        self.assertEqual(
            completed.formal_result.report["generation_mode"],
            "DETERMINISTIC",
        )
        self.assertEqual(
            [
                section["section_key"]
                for section in completed.formal_result.report["sections"]
            ],
            [
                "plan",
                "qualification",
                "candidate:U001|01",
                "advisories",
                "risk",
                "data_gaps",
            ],
        )
        candidate_section = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"].startswith("candidate:")
        )
        self.assertIn("测试大学", candidate_section["body"])
        self.assertIn("测试专业（M01）", candidate_section["body"])
        self.assertIn("67%", candidate_section["body"])
        self.assertIn("策略分档：稳", candidate_section["body"])
        self.assertEqual(
            candidate_section["advisory_summary"],
            {
                "affected_major_count": 1,
                "advisory_count": 2,
            },
        )
        self.assertEqual(
            candidate_section["majors"][0]["advisories"][0][
                "display_state"
            ],
            "MATCHED",
        )
        self.assertEqual(
            len(candidate_section["majors"][0]["advisories"]),
            2,
        )
        self.assertEqual(
            candidate_section["majors"][0]["advisories"][0]["message"],
            "色盲、色弱考生请谨慎填报。",
        )
        self.assertNotIn(
            "policy_references",
            candidate_section["majors"][0]["advisories"][0],
        )
        advisory_section = completed.formal_result.report["sections"][3]
        self.assertEqual(
            [item["advisory_id"] for item in advisory_section["advisories"]],
            ["advisory-school"],
        )
        policy_reference = advisory_section["advisories"][0][
            "policy_references"
        ][0]
        self.assertEqual(
            policy_reference["policy_title"],
            "普通高等学校招生体检工作指导意见",
        )
        self.assertEqual(policy_reference["document_number"], "教学〔2003〕3号")
        self.assertEqual(policy_reference["clause_path"], "article-1")
        self.assertIn("严重心脏病", policy_reference["clause_text"])
        self.assertEqual(policy_reference["link_state"], "PRIMARY")
        self.assertTrue(
            policy_reference["official_view_url"].startswith("https://")
        )
        self.assertIn("指导意见第一条和第三条相关疾病", advisory_section["body"])
        self.assertEqual(
            len(advisory_section["advisories"]),
            1,
        )
        self.assertIn("招生计划数：120", candidate_section["body"])
        self.assertIn("2022、2023、2024", candidate_section["body"])
        self.assertTrue(candidate_section["citations"])
        self.assertEqual(candidate_section["university_code"], "U001")
        risk_section = completed.formal_result.report["sections"][4]
        self.assertIn("绘画基础", risk_section["body"])
        self.assertIn("考生自述", risk_section["body"])
        self.assertIn("最终录取仍以学校审核为准", risk_section["body"])
        self.assertEqual(candidate_section["major_group"], "01")
        self.assertEqual(candidate_section["final_rank"], 1)
        self.assertEqual(candidate_section["probability"], 0.67)
        self.assertEqual(candidate_section["utility_score"], 0.8)
        self.assertEqual(candidate_section["plan_count"], 120)
        self.assertEqual(candidate_section["previous_plan_count"], 138)
        self.assertIsNone(candidate_section["plan_adjust_factor"])
        major = candidate_section["majors"][0]
        self.assertEqual(major["major_code"], "M01")
        self.assertEqual(major["major_name"], "测试专业")
        self.assertEqual(major["subject_req"], "首选物理，再选不限")
        self.assertEqual(major["duration"], "四年")
        self.assertEqual(major["reference_year"], 2024)
        self.assertEqual(major["min_score"], 610)
        self.assertEqual(major["min_rank"], 17000)
        self.assertEqual(major["admission_probability"], 0.73)
        self.assertEqual(major["probability_data_years"], 2)
        self.assertEqual(major["probability_sample_years"], [2023, 2024])
        self.assertEqual(major["plan_count"], 10)
        self.assertEqual(major["tuition"], 5000)
        self.assertTrue(major["recommended"])
        self.assertEqual(major["recommendation_rank"], 1)
        self.assertTrue(major["selectable"])
        self.assertEqual(major["unavailable_reason"], "")
        self.assertTrue(
            all(
                citation["evidence_id"]
                and citation["content_sha256"]
                and citation["release_id"] == release_id
                for citation in candidate_section["citations"]
            )
        )
        major_claim_id = "claim:candidate:U001|01:major:M01:major_code"
        plan_count_claim_id = "claim:candidate:U001|01:plan_count"
        tuition_claim_id = "claim:candidate:U001|01:major:M01:tuition"
        probability_claim_id = (
            "claim:candidate:U001|01:major:M01:admission_probability"
        )
        major_plan_claim_id = (
            "claim:candidate:U001|01:major:M01:plan_count"
        )
        strategy_claim_id = "claim:candidate:U001|01:strategy_tier"
        self.assertIn(
            major_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertIn(
            plan_count_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertIn(
            tuition_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertIn(
            probability_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertIn(
            major_plan_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertIn(
            strategy_claim_id,
            completed.formal_result.report["claim_ids"],
        )
        self.assertEqual(
            completed.formal_result.report["unverified_facts"],
            [],
        )
        claims = {
            claim["claim_id"]: claim
            for claim in completed.formal_result.verification_report["claims"]
        }
        self.assertEqual(claims[major_claim_id]["status"], "VERIFIED")
        self.assertEqual(claims[plan_count_claim_id]["status"], "VERIFIED")
        self.assertEqual(claims[tuition_claim_id]["status"], "VERIFIED")
        self.assertEqual(claims[probability_claim_id]["status"], "VERIFIED")
        self.assertEqual(claims[major_plan_claim_id]["status"], "VERIFIED")
        self.assertEqual(claims[strategy_claim_id]["status"], "VERIFIED")
        self.assertIn("15860", completed.formal_result.report["sections"][0]["body"])
        from app.run_lifecycle.report import REQUIRED_NOTICE_TEXTS

        self.assertEqual(
            completed.formal_result.disclaimer,
            REQUIRED_NOTICE_TEXTS["DISCLAIMER"],
        )
        self.assertEqual(
            completed.formal_result.no_admission_guarantee,
            "不保证录取。",
        )
        events = lifecycle.WatchRun(
            principal_id="principal-report",
            run_id=submitted.run_id,
            after_event_seq=0,
            poll_interval=0.01,
        )
        result_event = None
        try:
            while result_event is None:
                event = await anext(events)
                if event.type == "RESULT":
                    result_event = event
        finally:
            await events.aclose()
        self.assertEqual(
            result_event.payload["formal_result"]["report"],
            completed.formal_result.report,
        )
        self.assertEqual(
            result_event.payload["formal_result"]["verification_report"],
            completed.formal_result.verification_report,
        )

        from api.orchestrator.v1 import orchestrator_pb2 as pb
        from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
        from app.server import OrchestratorServicer

        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        reply = await pb_grpc.OrchestratorStub(channel).GetRun(
            pb.GetRunRequest(run_id=str(submitted.run_id)),
            metadata=(("x-principal-id", "principal-report"),),
        )
        self.assertEqual(
            reply.formal_result.report.report_version,
            "m5b-report-v1",
        )
        self.assertEqual(
            [
                section.section_key
                for section in reply.formal_result.report.sections
            ],
            [
                "plan",
                "qualification",
                "candidate:U001|01",
                "advisories",
                "risk",
                "data_gaps",
            ],
        )
        remote_candidate = next(
            section
            for section in reply.formal_result.report.sections
            if section.section_key.startswith("candidate:")
        )
        self.assertTrue(
            remote_candidate.citations
        )
        self.assertEqual(
            list(reply.formal_result.report.unverified_facts),
            [],
        )

    async def test_formal_report_blocks_when_plan_count_is_missing(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-plan-count-missing",
            algo_client=FakeAlgoClient(plan_count=None),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-plan-count",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-plan-count-submit",
            )
        )
        waiting = await self._wait_for_interrupt(
            lifecycle,
            submitted.run_id,
            principal_id="principal-plan-count",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-plan-count",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-plan-count-confirm",
            )
        )

        completed = await self._wait_for_terminal(
            lifecycle,
            submitted.run_id,
            principal_id="principal-plan-count",
        )
        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.result)
        self.assertIsNone(completed.formal_result)

    async def test_formal_report_uses_the_confirmed_profile_scope(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            RejectOrEditProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        class RequestScopeAlgo(FakeAlgoClient):
            async def EstimateProb(self, request):
                reply = await super().EstimateProb(request)
                reply.basis.category = request.category
                return reply

        release_id = await self.seed_release()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO release_scope (
                    release_id, province, application_year, category, batch
                )
                VALUES (%s, '湖南', 2025, '历史类', '本科批')
                ON CONFLICT DO NOTHING
                """,
                (release_id,),
            )
        finally:
            await conn.close()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-confirmed-scope",
            algo_client=RequestScopeAlgo(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-confirmed-scope-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=RejectOrEditProfileAnswer(
                    patch={
                        "category": waiting.current_interrupt.payload["fields"][
                            "category"
                        ]
                        | {"value": "历史类"},
                        "subjects": waiting.current_interrupt.payload["fields"][
                            "subjects"
                        ]
                        | {"value": ["历史", "政治", "地理"]},
                    }
                ),
                idempotency_key="formal-report-confirmed-scope-edit",
            )
        )
        revised = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=revised.current_interrupt.interrupt_id,
                expected_state_version=revised.state_version,
                profile_version=UUID(
                    revised.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-confirmed-scope-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        plan = completed.formal_result.report["sections"][0]
        self.assertIn("湖南历史类考生", plan["body"])
        self.assertNotIn("湖南物理类考生", plan["body"])

    async def test_controlled_narrative_is_rendered_without_changing_facts(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = FakeReportNarrativeWriter(
            overview="方案兼顾不同录取机会，请结合个人偏好谨慎复核。",
            candidate_reasons=("该院校专业组可作为重点核对对象。",),
        )
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertEqual(
            completed.formal_result.report["generation_mode"],
            "LLM_ASSISTED",
        )
        sections = {
            section["section_key"]: section
            for section in completed.formal_result.report["sections"]
        }
        self.assertEqual(
            sections["narrative"]["body"],
            "方案兼顾不同录取机会，请结合个人偏好谨慎复核。",
        )
        candidate = sections["candidate:U001|01"]["body"]
        self.assertIn("该院校专业组可作为重点核对对象。", candidate)
        self.assertIn("67%", candidate)
        self.assertIn("2022、2023、2024", candidate)
        self.assertEqual(len(writer.requests), 1)
        self.assertEqual(writer.requests[0].candidate_count, 1)

    async def test_narrative_that_rewrites_an_algorithm_fact_fails_closed(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = FakeReportNarrativeWriter(
            overview="测试大学录取概率为 67%，样本年份为 2022。",
            candidate_reasons=("该院校专业组可报考。",),
        )
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-violation",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-violation-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-violation-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.result)
        self.assertIsNone(completed.formal_result)

    async def test_unavailable_report_model_marks_a_deterministic_fallback(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-fallback",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=UnavailableReportNarrativeWriter(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-fallback-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-fallback-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertEqual(
            completed.formal_result.report["generation_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertEqual(
            completed.formal_result.report["degradation_reason"],
            "PROVIDER_TIMEOUT",
        )
        risk = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "risk"
        )
        self.assertIn("生成质量降级", risk["body"])
        candidate_section = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"].startswith("candidate:")
        )
        self.assertIn("67%", candidate_section["body"])

    async def test_unsupported_noncritical_narrative_is_stripped(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = FakeReportNarrativeWriter(
            overview="方案兼顾不同录取机会，请结合个人偏好谨慎复核。",
            candidate_reasons=("该院校专业组可作为重点核对对象。",),
            note="校园生活信息尚需进一步核对。",
        )
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-strip",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-strip-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-strip-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertIn(
            "claim:report-narrative-note",
            completed.formal_result.verification_report["stripped_claim_ids"],
        )
        self.assertNotIn(
            "claim:report-narrative-note",
            completed.formal_result.report["claim_ids"],
        )
        self.assertNotIn(
            "校园生活信息尚需进一步核对。",
            str(completed.formal_result.report),
        )

    async def test_narrative_admission_guarantee_fails_closed(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = FakeReportNarrativeWriter(
            overview="该方案录取稳了。",
            candidate_reasons=("该院校专业组可作为重点核对对象。",),
        )
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-guarantee",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-guarantee-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-guarantee-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "FAILED", completed.terminal_reason)
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.formal_result)

    async def test_report_model_schema_pollution_fails_closed(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-schema",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=SchemaPollutingReportNarrativeWriter(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-schema-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-schema-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "FAILED", completed.terminal_reason)
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.formal_result)

    async def test_report_narrative_rewrites_at_most_twice(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = RewriteOnceReportNarrativeWriter()
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-retry",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-retry-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-retry-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertEqual(
            completed.formal_result.report["generation_mode"],
            "LLM_ASSISTED",
        )
        self.assertEqual(writer.calls, 2)

    async def test_narrative_cannot_decide_eligibility(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        writer = FakeReportNarrativeWriter(
            overview="方案兼顾不同录取机会，请结合个人偏好谨慎复核。",
            candidate_reasons=("该院校专业组可以报考。",),
        )
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-narrative-eligibility",
            algo_client=FakeAlgoClient(),
            report_narrative_writer=writer,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-narrative-eligibility-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-narrative-eligibility-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "FAILED", completed.terminal_reason)
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.formal_result)

    async def test_missing_algorithm_sample_years_fail_the_formal_report_closed(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        class MissingSampleYearsAlgo(FakeAlgoClient):
            async def EstimateProb(self, request):
                reply = await super().EstimateProb(request)
                reply.basis.ClearField("sample_years")
                return reply

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-report-missing-years",
            algo_client=MissingSampleYearsAlgo(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="formal-report-missing-years-submit",
            )
        )
        waiting = await self._wait_for_interrupt(lifecycle, submitted.run_id)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-report",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="formal-report-missing-years-confirm",
            )
        )

        completed = await self._wait_for_terminal(lifecycle, submitted.run_id)

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.result)
        self.assertIsNone(completed.formal_result)

    async def _wait_for_interrupt(
        self,
        lifecycle,
        run_id,
        *,
        principal_id="principal-report",
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if view.state == "WAITING_HITL" and view.current_interrupt is not None:
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not expose a profile interrupt")

    async def _wait_for_terminal(
        self,
        lifecycle,
        run_id,
        *,
        principal_id="principal-report",
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if view.state in {
                "EXPIRED",
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not reach a terminal state")


class FormalReportWireCompatibilityTests(unittest.TestCase):
    def test_formal_report_fields_are_additive(self):
        from api.orchestrator.v1 import orchestrator_pb2 as pb

        formal_fields = {
            field.name: field.number
            for field in pb.FormalResultSummary.DESCRIPTOR.fields
        }
        self.assertEqual(formal_fields["result_version"], 1)
        self.assertEqual(formal_fields["result_kind"], 2)
        self.assertEqual(formal_fields["evidence_package_sha256"], 5)
        self.assertEqual(formal_fields["no_admission_guarantee"], 16)
        self.assertEqual(formal_fields["report"], 17)
        self.assertEqual(formal_fields["data_revision_set_id"], 18)

        claim_fields = {
            field.name: field.number
            for field in pb.FormalClaimVerification.DESCRIPTOR.fields
        }
        self.assertEqual(claim_fields["criticality"], 2)
        self.assertEqual(claim_fields["deterministic"], 6)
        self.assertEqual(claim_fields["claim_type"], 7)

        report_fields = {
            field.name: field.number
            for field in pb.FormalReport.DESCRIPTOR.fields
        }
        self.assertEqual(
            report_fields,
            {
                "report_version": 1,
                "generation_mode": 2,
                "sections": 3,
                "claim_ids": 4,
                "unverified_facts": 5,
                "degradation_reason": 6,
                "historical_demo": 7,
                "data_revision_set_id": 8,
                "probability_algorithm_versions": 9,
                "probability_parameter_versions": 10,
            },
        )
        section_fields = {
            field.name: field.number
            for field in pb.FormalReportSection.DESCRIPTOR.fields
        }
        self.assertEqual(section_fields["citations"], 4)
        self.assertEqual(section_fields["history"], 5)
        self.assertEqual(section_fields["majors"], 6)
        self.assertEqual(section_fields["university_code"], 11)
        self.assertEqual(
            section_fields["historical_estimation_probability"],
            19,
        )
        self.assertEqual(section_fields["estimation_confidence"], 20)
        self.assertEqual(section_fields["data_quality_risks"], 21)
        self.assertEqual(
            section_fields["probability_algorithm_version"],
            22,
        )
        self.assertEqual(
            section_fields["probability_parameter_version"],
            23,
        )
        self.assertEqual(section_fields["probability_basis"], 24)
        self.assertEqual(section_fields["strategy_tier_gate"], 25)
        self.assertEqual(section_fields["strategy_tier_basis"], 26)
        self.assertEqual(section_fields["university_id"], 27)
        self.assertEqual(section_fields["school_id"], 28)
        major_fields = {
            field.name: field.number
            for field in pb.ReportMajor.DESCRIPTOR.fields
        }
        self.assertEqual(major_fields["admission_probability"], 7)
        self.assertEqual(major_fields["plan_count"], 9)
        self.assertEqual(major_fields["selectable"], 14)
        self.assertEqual(major_fields["probability_sample_years"], 16)
        advisory_fields = {
            field.name: field.number
            for field in pb.ReportEligibilityAdvisory.DESCRIPTOR.fields
        }
        self.assertEqual(advisory_fields["content_sha256"], 12)
        self.assertEqual(advisory_fields["policy_references"], 13)
        policy_fields = {
            field.name: field.number
            for field in pb.ReportPolicyReference.DESCRIPTOR.fields
        }
        self.assertEqual(policy_fields["policy_reference_id"], 1)
        self.assertEqual(policy_fields["clause_path"], 9)
        self.assertEqual(policy_fields["official_view_url"], 13)
        self.assertEqual(policy_fields["clause_sha256"], 17)
        history_fields = {
            field.name: field.number
            for field in pb.HistoricalAdmissionReference.DESCRIPTOR.fields
        }
        self.assertEqual(
            history_fields,
            {
                "year": 1,
                "min_score": 2,
                "min_rank": 3,
                "total_count": 4,
                "mapping_method": 5,
                "mapping_confidence": 6,
            },
        )
