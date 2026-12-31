"""Ticket #22: RunLifecycle uses EvaluateEligibility as the formal eligibility gate."""
from __future__ import annotations

from uuid import UUID
import unittest
from unittest.mock import patch

from api.algo.v1 import algo_pb2

from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


def _candidate(
    university_code: str,
    *,
    probability: float = 0.67,
    major_codes: tuple[str, ...] = ("M01",),
    in_current_plan: bool = True,
) -> algo_pb2.CandidateWithProb:
    return algo_pb2.CandidateWithProb(
        candidate=algo_pb2.Candidate(
            university_id=int(university_code.removeprefix("U") or "0"),
            university_code=university_code,
            university_name=f"{university_code}大学",
            major_group="01",
            plan_count=20,
            majors=[
                algo_pb2.MajorDetail(
                    major_code=major_code,
                    major_name=f"{major_code}专业",
                    subject_req="首选物理，再选不限",
                    in_current_plan=in_current_plan,
                )
                for major_code in major_codes
            ],
        ),
        prob=algo_pb2.ProbEstimate(
            probability=probability,
            method="weighted_hit",
            data_years=3,
            category="稳",
        ),
    )


def _group(
    university_code: str,
    status: algo_pb2.GroupEligibilityStatus,
    majors: list[algo_pb2.MajorEligibility],
) -> algo_pb2.GroupEligibility:
    return algo_pb2.GroupEligibility(
        group_key=f"{university_code}|01",
        status=status,
        majors=majors,
        evidence_refs=[
            algo_pb2.EligibilityEvidenceRef(
                evidence_id=f"rule:{university_code}",
                evidence_type="STRUCTURED",
                release_id="rel-legacy-v1",
                content_sha256="a" * 64,
            )
        ],
    )


def _disposition(
    candidate: algo_pb2.CandidateWithProb,
    *,
    stage: str = "CANDIDATE_POOL",
    reason_codes: tuple[str, ...] = (),
    reason_details: tuple[str, ...] = (),
) -> algo_pb2.CandidateDisposition:
    return algo_pb2.CandidateDisposition(
        candidate=candidate.candidate,
        stage=stage,
        reason_codes=list(reason_codes),
        reason_details=list(reason_details),
    )


class EligibilityAlgo(FakeAlgoClient):
    def __init__(
        self,
        candidates: list[algo_pb2.CandidateWithProb],
        reply,
        dispositions=(),
    ):
        super().__init__()
        self.candidates = candidates
        self.reply = reply
        self.dispositions = list(dispositions)
        self.candidate = candidates[0] if candidates else None

    async def EstimateProb(self, request):
        self.calls.append(("EstimateProb", request))
        return algo_pb2.EstimateProbReply(
            stable_candidates=self.candidates,
            stable_total=len(self.candidates),
            basis=algo_pb2.AuditBasis(
                user_rank=15860,
                user_percentile=0.1234,
                sample_years=[2022, 2023, 2024],
                method="weighted_hit",
                province="湖南",
                category="物理类",
            ),
            candidate_dispositions=self.dispositions,
        )

    async def EvaluateEligibility(self, request):
        self.calls.append(("EvaluateEligibility", request))
        if isinstance(self.reply, list):
            return self.reply.pop(0)
        return self.reply

    async def OptimizeWishlist(self, request):
        self.calls.append(("OptimizeWishlist", request))
        return algo_pb2.OptimizeWishlistReply(
            wishlist=algo_pb2.WishlistResult(
                candidates=[
                    algo_pb2.CandidateWithScore(
                        cwp=item,
                        utility=algo_pb2.UtilityScore(score=0.8),
                        final_rank=index,
                    )
                    for index, item in enumerate(request.candidates, start=1)
                ],
                report=algo_pb2.OptimizationReport(
                    stable_count=len(request.candidates),
                    safe_guard_ok=False,
                ),
            )
        )


class EligibilityResultStatusMetricLabelTests(unittest.TestCase):
    def test_maps_protobuf_status_codes_to_metric_labels(self):
        from app.run_lifecycle.service import (
            _eligibility_result_status_name,
        )

        self.assertEqual(
            _eligibility_result_status_name(
                algo_pb2.EligibilityResultStatus
                .ELIGIBILITY_RESULT_STATUS_COMPLETE
            ),
            "COMPLETE",
        )
        self.assertEqual(
            _eligibility_result_status_name(
                algo_pb2.EligibilityResultStatus
                .ELIGIBILITY_RESULT_STATUS_PARTIAL
            ),
            "PARTIAL",
        )
        self.assertEqual(
            _eligibility_result_status_name(
                algo_pb2.EligibilityResultStatus
                .ELIGIBILITY_RESULT_STATUS_BLOCKED
            ),
            "BLOCKED",
        )
        self.assertEqual(
            _eligibility_result_status_name(
                algo_pb2.EligibilityResultStatus
                .ELIGIBILITY_RESULT_STATUS_UNSPECIFIED
            ),
            "UNKNOWN",
        )
        self.assertEqual(
            _eligibility_result_status_name(999),
            "UNKNOWN",
        )


class EligibilityRunLifecycleTests(RunLifecyclePostgresTest):
    async def _run_preview(
        self,
        algo,
        suffix: str,
        pending_eligibility_target=None,
    ):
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
            worker_owner=f"worker-{suffix}",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key=f"{suffix}-submit",
                pending_eligibility_target=(
                    pending_eligibility_target
                ),
            )
        )
        waiting = await self._wait_for(lifecycle, submitted.run_id, "interrupt")
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key=f"{suffix}-confirm",
            )
        )
        completed = await self._wait_for(lifecycle, submitted.run_id, "terminal")
        return lifecycle, submitted.run_id, release_id, completed

    async def _beijing_two_group_report(self, suffix: str):
        from app.run_lifecycle import StructuredProfileInput

        candidates = []
        groups = []
        for group_code in ("102", "203"):
            candidate = _candidate(
                "1111",
                major_codes=("M01",),
            )
            candidate.candidate.university_id = 1676
            candidate.candidate.university_name = "北京工业大学"
            candidate.candidate.major_group = f"（{group_code}）"
            candidates.append(candidate)
            group = _group(
                "1111",
                algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                [
                    algo_pb2.MajorEligibility(
                        major_code="M01",
                        status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                    )
                ],
            )
            group.group_key = f"1111|（{group_code}）"
            groups.append(group)
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=groups,
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=2,
                unknown_count=0,
            ),
        )
        lifecycle, _, _, parent = await self._run_preview(
            EligibilityAlgo(candidates, reply),
            suffix,
        )
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=600,
            subjects=("物理", "化学", "生物"),
        )
        return lifecycle, parent, profile

    async def test_complete_eligibility_gates_optimization_and_exposes_formal_facts(self):
        source = _candidate("U001", major_codes=("M01", "M02"))
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        ),
                        algo_pb2.MajorEligibility(
                            major_code="M02",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        ),
                    ],
                )
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 admissions plan"],
                )
            ],
            evidence_bundle_id="eligibility:test",
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=1,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo([source], reply)

        with patch(
            "app.run_lifecycle.service.runtime_metrics."
            "record_eligibility_gate_result"
        ) as eligibility_metric:
            _, _, release_id, completed = await self._run_preview(
                algo,
                "eligible",
            )

        self.assertEqual(completed.state, "SUCCEEDED", completed.terminal_reason)
        eligibility_metric.assert_called_once_with(
            "GENERATE_PLAN",
            "COMPLETE",
        )
        self.assertEqual(
            [name for name, _ in algo.calls],
            [
                "RankConvert",
                "EstimateProb",
                "EvaluateEligibility",
                "OptimizeWishlist",
            ],
        )
        request = algo.calls[2][1]
        self.assertEqual(request.release_id, release_id)
        self.assertEqual(
            request.profile_lifecycle,
            algo_pb2.EligibilityProfileLifecycle.ELIGIBILITY_PROFILE_LIFECYCLE_CONFIRMED,
        )
        self.assertEqual(request.scope.province, "湖南")
        self.assertEqual(request.scope.application_year, 2025)
        self.assertEqual(request.candidate_groups[0].university_code, "U001")
        self.assertEqual(
            [major.major_code for major in request.candidate_groups[0].majors],
            ["M01", "M02"],
        )
        self.assertTrue(
            all(
                major.in_current_plan
                for major in request.candidate_groups[0].majors
            )
        )
        self.assertIn(
            "subjects",
            {fact.field_key for fact in request.profile_facts},
        )
        self.assertRegex(request.profile_snapshot_sha256, r"^[0-9a-f]{64}$")
        self.assertEqual(
            [item.candidate.university_code for item in algo.calls[3][1].candidates],
            ["U001"],
        )
        self.assertEqual(completed.result.result_kind, "V1_FORMAL")
        self.assertEqual(
            completed.formal_result.verification_report["status"],
            "PASS",
        )
        qualification = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "qualification"
        )
        self.assertNotIn("U001|01=PASS", qualification["body"])
        self.assertEqual(
            [
                (
                    item["university_code"],
                    item["major_group"],
                    item["status"],
                    item["recommended"],
                )
                for item in qualification["qualification_results"]
            ],
            [("U001", "01", "PASS", True)],
        )
        candidate = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "candidate:U001|01"
        )
        self.assertIn("67%", candidate["body"])
        conn = await self._connect()
        try:
            gate_results = await (
                await conn.execute(
                    """
                    SELECT task_kind, status
                    FROM run_eligibility_gate_result
                    WHERE run_id = %s
                    ORDER BY result_id
                    """,
                    (completed.run_id,),
                )
            ).fetchall()
        finally:
            await conn.close()
        self.assertEqual(
            [
                (row["task_kind"], row["status"])
                for row in gate_results
            ],
            [("GENERATE_PLAN", "COMPLETE")],
        )

    async def test_non_full_coverage_blocks_the_formal_report(self):
        source = _candidate("U001")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                )
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                ),
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="GENDER_RESTRICTION",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_NONE,
                    notes="gender rules not published",
                ),
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(unknown_count=0),
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "coverage-gap")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.result)
        self.assertIsNone(completed.formal_result)

    async def test_coverage_blocked_candidates_use_specific_terminal_reason(self):
        source = _candidate("U001")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_PARTIAL,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_UNKNOWN,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
                            unknown_reasons=["RULE_COVERAGE_MISSING"],
                        )
                    ],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(unknown_count=1),
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "coverage-blocked")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "RULE_COVERAGE_BLOCKED")
        self.assertIsNone(completed.result)
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_current_plan_membership_comes_from_algorithm_candidate(self):
        source = _candidate("U001", in_current_plan=False)
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_PARTIAL,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_FAIL,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_NOT_APPLICABLE,
                            unknown_reasons=["CANDIDATE_NOT_IN_PLAN"],
                        )
                    ],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(unknown_count=1),
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "historical-major")

        request = algo.calls[2][1]
        self.assertFalse(request.candidate_groups[0].majors[0].in_current_plan)
        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "NO_RELIABLE_DATA")

    async def test_partial_eligibility_excludes_unknown_from_formal_and_optimization(self):
        eligible = _candidate("U001")
        unknown = _candidate("U002")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_PARTIAL,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
                _group(
                    "U002",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_UNKNOWN,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
                            unknown_reasons=[
                                "RULE_COVERAGE_MISSING",
                            ],
                        )
                    ],
                ),
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 university charter"],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(unknown_count=1),
        )
        algo = EligibilityAlgo([eligible, unknown], reply)

        _, _, _, completed = await self._run_preview(algo, "partial")

        self.assertEqual(completed.state, "SUCCEEDED", completed.terminal_reason)
        self.assertEqual(
            [item.candidate.university_code for item in algo.calls[3][1].candidates],
            ["U001"],
        )
        self.assertEqual(completed.result.result_kind, "V1_FORMAL")
        self.assertEqual(
            completed.formal_result.verification_report["status"],
            "PASS",
        )

    async def test_failed_diagnostic_groups_are_excluded_from_formal_qualification(self):
        eligible = _candidate("U001")
        failed = _candidate("U002", major_codes=("M01", "M02"))
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
                _group(
                    "U002",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_FAIL,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        ),
                        algo_pb2.MajorEligibility(
                            major_code="M02",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_FAIL,
                            failure_rule_keys=["SUBJECT_REQUIREMENT"],
                        )
                    ],
                ),
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 admissions plan"],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=1,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo([eligible, failed], reply)

        _, _, _, completed = await self._run_preview(
            algo,
            "failed-diagnostic",
        )

        self.assertEqual(completed.state, "SUCCEEDED", completed.terminal_reason)
        self.assertEqual(
            [item.candidate.university_code for item in algo.calls[3][1].candidates],
            ["U001"],
        )
        qualification = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "qualification"
        )
        self.assertNotIn("U001|01=PASS", qualification["body"])
        self.assertEqual(
            [
                (
                    item["university_code"],
                    item["status"],
                )
                for item in qualification["qualification_results"]
            ],
            [("U001", "PASS")],
        )
        self.assertNotIn("U002|01", qualification["body"])
        self.assertNotIn(
            "U002",
            {
                item["university_code"]
                for item in qualification["qualification_results"]
            },
        )
        risk = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "risk"
        )
        self.assertIn(
            "含硬性资格不合格专业的院校专业组已整组排除",
            risk["body"],
        )

    async def test_missing_eligibility_fact_backfills_before_optimization(self):
        from app.run_lifecycle import (
            AnswerFields,
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        source = _candidate("U001")
        missing_reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_PARTIAL,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_UNKNOWN,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_MISSING_REQUIRED_FACT,
                            missing_fields=["physical_exam.color_vision"],
                        )
                    ],
                )
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="PHYSICAL_RESTRICTION",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 university charter"],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(unknown_count=1),
        )
        passed_reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                )
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="PHYSICAL_RESTRICTION",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 university charter"],
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=1,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo([source], [missing_reply, passed_reply])
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-backfill",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="backfill-submit",
            )
        )
        confirmation = await self._wait_for(
            lifecycle,
            submitted.run_id,
            "interrupt",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                interrupt_id=confirmation.current_interrupt.interrupt_id,
                expected_state_version=confirmation.state_version,
                profile_version=UUID(
                    confirmation.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="backfill-confirm-initial",
            )
        )
        asking = await self._wait_for_kind(
            lifecycle,
            submitted.run_id,
            "BACKFILL_ASK",
        )
        self.assertEqual(asking.stage, "ELIGIBILITY_BACKFILL")
        self.assertEqual(asking.current_interrupt.payload["affected_group_count"], 1)
        await self.seed_consent(principal_id="principal-a")
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                interrupt_id=asking.current_interrupt.interrupt_id,
                expected_state_version=asking.state_version,
                profile_version=UUID(
                    asking.current_interrupt.payload["profile_version"]
                ),
                answer=AnswerFields(
                    fields={
                        "physical_exam.color_vision": {
                            "state": "PROVIDED",
                            "source": "USER_FORM",
                            "value": "NORMAL",
                        }
                    }
                ),
                idempotency_key="backfill-answer",
            )
        )
        revised = await self._wait_for_kind(
            lifecycle,
            submitted.run_id,
            "PROFILE_CONFIRM",
        )
        self.assertEqual(revised.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertNotEqual(
            revised.current_interrupt.payload["profile_version"],
            confirmation.current_interrupt.payload["profile_version"],
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                interrupt_id=revised.current_interrupt.interrupt_id,
                expected_state_version=revised.state_version,
                profile_version=UUID(
                    revised.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="backfill-confirm-revised",
            )
        )
        completed = await self._wait_for(
            lifecycle,
            submitted.run_id,
            "terminal",
        )
        self.assertEqual(completed.state, "SUCCEEDED", completed.terminal_reason)
        self.assertEqual(
            [name for name, _ in algo.calls].count("EvaluateEligibility"),
            2,
        )
        second_request = [
            request
            for name, request in algo.calls
            if name == "EvaluateEligibility"
        ][1]
        color_fact = next(
            fact
            for fact in second_request.profile_facts
            if fact.field_key == "physical_exam.color_vision"
        )
        self.assertEqual(color_fact.string_value, "NORMAL")
        self.assertEqual(
            completed.formal_result.verification_report["status"],
            "PASS",
        )

    async def test_pass_partial_with_failed_major_is_rejected(self):
        source = _candidate("U001", major_codes=("M01", "M02"))
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS_PARTIAL,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        ),
                        algo_pb2.MajorEligibility(
                            major_code="M02",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_FAIL,
                            failure_rule_keys=["single_subject.math"],
                        ),
                    ],
                )
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                    covered_data_sources=["2025 admissions plan"],
                )
            ],
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "pass-partial")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertIsNone(completed.result)
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_blocked_eligibility_release_is_terminal_and_never_optimized(self):
        source = _candidate("U001")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_BLOCKED,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_UNKNOWN,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
                            unknown_reasons=["RELEASE_REVOKED"],
                        )
                    ],
                )
            ],
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "blocked")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "RELEASE_REVOKED")
        self.assertIsNone(completed.result)
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_blocked_rule_conflict_is_machine_observable(self):
        source = _candidate("U001")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_BLOCKED,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_UNKNOWN,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
                            unknown_reasons=["RULE_CONFLICT"],
                        )
                    ],
                )
            ],
        )
        algo = EligibilityAlgo([source], reply)

        lifecycle, run_id, _, completed = await self._run_preview(
            algo,
            "rule-conflict",
        )

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        error = await self._error_payload(lifecycle, run_id)
        self.assertEqual(error["terminal_reason"], "VALIDATION_FAILED")
        self.assertIn("RULE_CONFLICT", error["message"])
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_eligibility_cannot_inject_an_unestimated_group(self):
        source = _candidate("U001")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U999",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                )
            ],
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "injected")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_eligibility_cannot_inject_or_hide_a_major(self):
        source = _candidate("U001", major_codes=("M01", "M02"))
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M99",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                )
            ],
        )
        algo = EligibilityAlgo([source], reply)

        _, _, _, completed = await self._run_preview(algo, "injected-major")

        self.assertEqual(completed.state, "FAILED")
        self.assertEqual(completed.terminal_reason, "VALIDATION_FAILED")
        self.assertNotIn("OptimizeWishlist", [name for name, _ in algo.calls])

    async def test_pending_eligibility_target_is_verified_but_not_recommended(self):
        from app.run_lifecycle import EligibilityCheckTarget

        source = _candidate("U001")
        target = _candidate("U002")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
                _group(
                    "U002",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_FAIL,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_FAIL,
                            failure_rule_keys=["SUBJECT_REQUIREMENT"],
                        )
                    ],
                ),
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=2,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo(
            [source],
            reply,
            dispositions=[
                _disposition(source),
                _disposition(
                    target,
                    stage="PROFILE_FILTER",
                    reason_codes=("PROFILE_EXCLUDED_CITY",),
                    reason_details=(
                        "院校所在城市命中你设置的排除城市：北京",
                    ),
                ),
            ],
        )

        lifecycle, run_id, _, completed = await self._run_preview(
            algo,
            "pending-target",
            EligibilityCheckTarget(
                university_code="U002",
                university_name="U002大学",
                major_group="01",
                school_id="school-u002",
            ),
        )

        if completed.state != "SUCCEEDED":
            error_payload = await self._error_payload(
                lifecycle,
                run_id,
            )
            self.fail(
                f"{completed.terminal_reason}: {error_payload}"
            )
        self.assertEqual(
            completed.state,
            "SUCCEEDED",
            completed.terminal_reason,
        )
        self.assertEqual(completed.result.result_kind, "V1_FORMAL")
        self.assertEqual(
            [
                item.university_code
                for item in algo.calls[2][1].candidate_groups
            ],
            ["U001", "U002"],
        )
        self.assertEqual(
            [
                item.candidate.university_code
                for item in algo.calls[3][1].candidates
            ],
            ["U001"],
        )
        qualification = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "qualification"
        )
        self.assertEqual(
            [
                (
                    item["university_code"],
                    item["status"],
                    item["pending_target"],
                    item["recommended"],
                )
                for item in qualification["qualification_results"]
            ],
            [
                ("U002", "FAIL", True, False),
                ("U001", "PASS", False, True),
            ],
        )
        self.assertFalse(
            any(
                section["section_key"] == "candidate:U002|01"
                for section in completed.formal_result.report["sections"]
            )
        )

    async def test_pending_target_uses_stable_school_id_over_plan_code(self):
        from app.run_lifecycle import EligibilityCheckTarget

        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO university (
                    id, school_id, enrollment_code, name, province
                )
                VALUES (1676, '30', '112002700', '北京工业大学', '北京')
                ON CONFLICT (id) DO NOTHING
                """
            )
        finally:
            await conn.close()

        candidate = _candidate(
            "1111",
            major_codes=("M01",),
        )
        candidate.candidate.university_id = 1676
        candidate.candidate.university_name = "北京工业大学"
        candidate.candidate.major_group = "（203）"
        group = _group(
            "1111",
            algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
            [
                algo_pb2.MajorEligibility(
                    major_code="M01",
                    status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                )
            ],
        )
        group.group_key = "1111|（203）"
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[group],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=1,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo(
            [candidate],
            reply,
            dispositions=[_disposition(candidate)],
        )

        _, _, _, completed = await self._run_preview(
            algo,
            "same-school-code-mismatch",
            EligibilityCheckTarget(
                university_code="112002700",
                university_name="北京工业大学",
                major_group="203",
                school_id="30",
            ),
        )

        self.assertEqual(
            completed.state,
            "SUCCEEDED",
            completed.terminal_reason,
        )
        qualification = next(
            section
            for section in completed.formal_result.report["sections"]
            if section["section_key"] == "qualification"
        )
        self.assertEqual(
            [
                (
                    item["university_code"],
                    item["major_group"],
                    item["status"],
                    item["recommended"],
                    item["pending_target"],
                )
                for item in qualification["qualification_results"]
            ],
            [("1111", "（203）", "PASS", True, True)],
        )
        self.assertFalse(
            any(
                "112002700" in section["body"]
                for section in completed.formal_result.report["sections"]
            )
        )

    async def test_all_recommendations_failed_publishes_target_only_eligibility_result(self):
        from app.run_lifecycle import EligibilityCheckTarget

        source = _candidate("U001")
        target = _candidate("U002")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_FAIL,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_FAIL,
                            failure_rule_keys=["SUBJECT_REQUIREMENT"],
                        )
                    ],
                ),
                _group(
                    "U002",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=2,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo(
            [source],
            reply,
            dispositions=[
                _disposition(source),
                _disposition(target),
            ],
        )

        lifecycle, _, _, completed = await self._run_preview(
            algo,
            "target-only",
            EligibilityCheckTarget(
                university_code="U002",
                university_name="U002大学",
                major_group="01",
                school_id="school-u002",
            ),
        )

        self.assertEqual(
            completed.state,
            "SUCCEEDED",
            completed.terminal_reason,
        )
        self.assertEqual(
            completed.result.result_kind,
            "ELIGIBILITY_RESULT",
        )
        self.assertIsNone(completed.formal_result)
        self.assertNotIn(
            "OptimizeWishlist",
            [name for name, _ in algo.calls],
        )
        self.assertIsNotNone(completed.eligibility_result)
        self.assertEqual(
            completed.eligibility_result.status,
            "NO_FORMAL_REPORT",
        )
        self.assertEqual(
            [
                (
                    item["university_code"],
                    item["status"],
                    item["pending_target"],
                )
                for item in completed.eligibility_result.qualification_results
            ],
            [("U002", "PASS", True)],
        )
        self.assertIn(
            "不代表正式报告的推荐候选结论",
            completed.eligibility_result.answer,
        )
        session = await lifecycle.GetSession(
            principal_id="principal-a",
            session_id=completed.session_id,
        )
        self.assertTrue(
            any(
                message.eligibility_result is not None
                for message in session.messages
            )
        )

    async def test_missing_recommendation_explanation_uses_saved_disposition(self):
        from app.run_lifecycle import (
            EligibilityCheckTarget,
            StructuredProfileInput,
        )

        source = _candidate("U001")
        target = _candidate("U002")
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=[
                _group(
                    "U001",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
                _group(
                    "U002",
                    algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                    [
                        algo_pb2.MajorEligibility(
                            major_code="M01",
                            status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                        )
                    ],
                ),
            ],
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=2,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo(
            [source],
            reply,
            dispositions=[
                _disposition(source),
                _disposition(
                    target,
                    stage="PROFILE_FILTER",
                    reason_codes=("PROFILE_EXCLUDED_CITY",),
                    reason_details=(
                        "院校所在城市命中你设置的排除城市：北京",
                    ),
                ),
            ],
        )
        lifecycle, _, _, parent = await self._run_preview(
            algo,
            "missing-reason",
            EligibilityCheckTarget(
                university_code="U002",
                university_name="U002大学",
                major_group="01",
                school_id="school-u002",
            ),
        )

        self.assertEqual(
            parent.state,
            "SUCCEEDED",
            parent.terminal_reason,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=StructuredProfileInput(
                province="湖南",
                application_year=2025,
                category="物理类",
                batch="本科批",
                score=600,
                subjects=("物理", "化学", "生物"),
            ),
            parent_result_version=parent.result.result_version,
            message_text="为什么正式报告里没有U002大学01专业组？",
            idempotency_key="missing-recommendation-reason",
        )
        explained = await self._wait_for(
            lifecycle,
            submission.run_id,
            "terminal",
        )

        self.assertEqual(explained.state, "SUCCEEDED")
        explanation = explained.report_explanation
        self.assertIsNotNone(explanation)
        self.assertIn(
            "U002大学 01专业组未进入本次推荐",
            explanation.answer,
        )
        self.assertIn(
            "排除城市：北京",
            explanation.answer,
        )
        self.assertEqual(
            [
                action.action_target
                for action in explanation.suggested_actions
            ],
            ["ADJUST_FILTERS"],
        )

    async def test_why_reported_school_is_missing_returns_group_clarification(
        self,
    ):
        from app.run_lifecycle import StructuredProfileInput

        candidates = []
        groups = []
        for group_code in ("102", "203"):
            candidate = _candidate(
                "1111",
                major_codes=("M01",),
            )
            candidate.candidate.university_id = 1676
            candidate.candidate.university_name = "北京工业大学"
            candidate.candidate.major_group = f"（{group_code}）"
            candidates.append(candidate)
            group = _group(
                "1111",
                algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
                [
                    algo_pb2.MajorEligibility(
                        major_code="M01",
                        status=algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS,
                    )
                ],
            )
            group.group_key = f"1111|（{group_code}）"
            groups.append(group)
        reply = algo_pb2.EvaluateEligibilityReply(
            status=algo_pb2.EligibilityResultStatus.ELIGIBILITY_RESULT_STATUS_COMPLETE,
            groups=groups,
            coverage=[
                algo_pb2.EligibilityRuleCoverage(
                    rule_type="SUBJECT_REQUIREMENT",
                    status=algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL,
                )
            ],
            diagnostics=algo_pb2.EligibilityDiagnostics(
                evaluated_rule_count=2,
                unknown_count=0,
            ),
        )
        algo = EligibilityAlgo(candidates, reply)
        lifecycle, _, _, parent = await self._run_preview(
            algo,
            "reported-school-question",
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=StructuredProfileInput(
                province="湖南",
                application_year=2025,
                category="物理类",
                batch="本科批",
                score=600,
                subjects=("物理", "化学", "生物"),
            ),
            parent_result_version=parent.result.result_version,
            message_text="为什么没有北京工业大学？",
            idempotency_key="why-reported-school-missing",
        )
        explained = await self._wait_for(
            lifecycle,
            submission.run_id,
            "terminal",
        )

        self.assertEqual(
            explained.state,
            "SUCCEEDED",
            explained.terminal_reason,
        )
        self.assertIsNotNone(explained.report_explanation)
        self.assertIn(
            "北京工业大学已出现在当前正式报告中",
            explained.report_explanation.answer,
        )
        self.assertIn(
            "多个专业组",
            explained.report_explanation.answer,
        )
        self.assertIn(
            "（102）专业组",
            explained.report_explanation.answer,
        )
        self.assertIn(
            "（203）专业组",
            explained.report_explanation.answer,
        )

    async def test_new_question_supersedes_waiting_report_clarification(
        self,
    ):
        lifecycle, parent, profile = await self._beijing_two_group_report(
            "supersede-clarification",
        )
        waiting = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent.result.result_version,
            message_text="北京工业大学为什么属于稳档，有哪些资格限制？",
            idempotency_key="ambiguous-report-question",
        )
        waiting_view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=waiting.run_id,
        )
        self.assertEqual(waiting_view.state, "WAITING_HITL")
        self.assertEqual(
            waiting_view.current_interrupt.kind,
            "READONLY_INQUIRY_CLARIFY",
        )

        replacement = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent.result.result_version,
            message_text=(
                "为什么北京工业大学 203 专业组属于稳档，"
                "往年招生章程的限制可以直接套用吗？"
            ),
            idempotency_key="replacement-report-question",
        )

        self.assertIsNotNone(replacement.run_id)
        self.assertNotEqual(replacement.run_id, waiting.run_id)
        self.assertEqual(replacement.task_kind, "EXPLAIN_RESULT")
        old_view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=waiting.run_id,
        )
        self.assertEqual(old_view.state, "CANCELLED")
        new_view = await self._wait_for(
            lifecycle,
            replacement.run_id,
            "terminal",
        )
        self.assertEqual(new_view.state, "SUCCEEDED")

    async def test_short_answer_resumes_waiting_report_clarification(
        self,
    ):
        lifecycle, parent, profile = await self._beijing_two_group_report(
            "resume-clarification",
        )
        waiting = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent.result.result_version,
            message_text="北京工业大学为什么属于稳档，有哪些资格限制？",
            idempotency_key="ambiguous-report-question-for-resume",
        )
        waiting_view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=waiting.run_id,
        )
        self.assertEqual(waiting_view.state, "WAITING_HITL")
        self.assertEqual(
            waiting_view.current_interrupt.kind,
            "READONLY_INQUIRY_CLARIFY",
        )

        resumed = await lifecycle.SubmitConversationMessage(
            principal_id="principal-a",
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent.result.result_version,
            message_text="203专业组",
            idempotency_key="short-answer-for-report-clarification",
        )

        self.assertEqual(resumed.run_id, waiting.run_id)
        self.assertEqual(resumed.task_kind, "EXPLAIN_RESULT")
        self.assertEqual(resumed.status, "accepted")
        resumed_view = await self._wait_for(
            lifecycle,
            resumed.run_id,
            "terminal",
        )
        self.assertEqual(resumed_view.state, "SUCCEEDED")

    async def _wait_for(self, lifecycle, run_id, target: str, *, attempts: int = 300):
        import asyncio

        for _ in range(attempts):
            view = await lifecycle.GetRun(
                principal_id="principal-a",
                run_id=run_id,
            )
            if (
                target == "interrupt"
                and view.state == "WAITING_HITL"
                and view.current_interrupt is not None
            ):
                return view
            if target == "terminal" and view.state in {
                "EXPIRED",
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail(f"run did not reach {target}")

    async def _wait_for_kind(
        self,
        lifecycle,
        run_id,
        kind: str,
        *,
        attempts: int = 300,
    ):
        import asyncio

        for _ in range(attempts):
            view = await lifecycle.GetRun(
                principal_id="principal-a",
                run_id=run_id,
            )
            if (
                view.state == "WAITING_HITL"
                and view.current_interrupt is not None
                and view.current_interrupt.kind == kind
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail(f"run did not reach interrupt {kind}")

    async def _error_payload(self, lifecycle, run_id):
        events = lifecycle.WatchRun(
            principal_id="principal-a",
            run_id=run_id,
            after_event_seq=0,
            poll_interval=0.01,
        )
        try:
            async for event in events:
                if event.type == "ERROR":
                    return event.payload
        finally:
            await events.aclose()
        self.fail("run 缺少 ERROR 事件")
