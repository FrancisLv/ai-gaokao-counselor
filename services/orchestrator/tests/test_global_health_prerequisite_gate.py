"""#103：首次个性化推荐前的全局健康前置确认。"""
from __future__ import annotations

import asyncio
import json
import unittest
from uuid import UUID

from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


class GlobalHealthPrerequisiteGateTests(RunLifecyclePostgresTest):
    auto_confirm_global_health = False

    async def test_health_question_appears_after_profile_confirmation(
        self,
    ) -> None:
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        draft, _seeded = await self.seed_global_health_policy()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-global-health-question",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-health-question",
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
                idempotency_key="health-question-submit",
            )
        )
        profile_confirmation = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-question",
            run_id=submitted.run_id,
            kind="PROFILE_CONFIRM",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-health-question",
                run_id=submitted.run_id,
                interrupt_id=(
                    profile_confirmation.current_interrupt.interrupt_id
                ),
                expected_state_version=(
                    profile_confirmation.state_version
                ),
                profile_version=UUID(
                    profile_confirmation.current_interrupt.payload[
                        "profile_version"
                    ]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="health-question-confirm-profile",
            )
        )

        waiting = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-question",
            run_id=submitted.run_id,
            kind="GLOBAL_HEALTH_PREREQUISITE",
        )
        self.assertEqual(
            waiting.current_interrupt.question_key,
            "global_health.confirm",
        )
        payload = waiting.current_interrupt.payload
        self.assertEqual(
            payload["global_health_prerequisite"]["state"],
            "UNCONFIRMED",
        )
        question = payload["global_health_prerequisite"]["question"]
        self.assertEqual(question["question_version"], "global-health-v1")
        self.assertEqual(
            question["options"],
            ["没有", "有", "不确定"],
        )
        self.assertIn(
            "无法代替学校或医疗机构",
            question["boundary_notice"],
        )
        self.assertNotIn("所有学校都不会录取", question["boundary_notice"])
        policy = question["policy"]
        self.assertEqual(
            policy["policy_identity_id"],
            "national_physical_exam_guidance_2003",
        )
        self.assertEqual(
            policy["policy_title"],
            "普通高等学校招生体检工作指导意见",
        )
        self.assertEqual(policy["document_number"], "教学〔2003〕3号")
        self.assertEqual(
            policy["revision_id"],
            draft.revision_id,
        )
        self.assertEqual(policy["clause_path"], "article-1")
        self.assertIn("严重心脏病", policy["clause_text"])
        self.assertGreaterEqual(len(policy["clauses"]), 9)
        self.assertEqual(
            policy["official_url"],
            draft.official_url,
        )
        self.assertEqual(algo.calls, [])

    async def test_none_answer_persists_and_reuses_confirmed_state(
        self,
    ) -> None:
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            GlobalHealthPrerequisiteAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        await self.seed_global_health_policy()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-global-health-none",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        first = await self._submit_plan(
            lifecycle,
            principal_id="principal-health-none",
            suffix="health-none-first",
        )
        profile_interrupt = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-none",
            run_id=first.run_id,
            kind="PROFILE_CONFIRM",
        )
        await self._confirm_profile(
            lifecycle,
            principal_id="principal-health-none",
            run_id=first.run_id,
            waiting=profile_interrupt,
            suffix="health-none-first",
        )
        health_interrupt = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-none",
            run_id=first.run_id,
            kind="GLOBAL_HEALTH_PREREQUISITE",
        )

        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-health-none",
                run_id=first.run_id,
                interrupt_id=(
                    health_interrupt.current_interrupt.interrupt_id
                ),
                expected_state_version=health_interrupt.state_version,
                profile_version=UUID(
                    health_interrupt.current_interrupt.payload[
                        "profile_version"
                    ]
                ),
                answer=GlobalHealthPrerequisiteAnswer("NONE"),
                idempotency_key="health-none-answer",
            )
        )
        completed = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-health-none",
            run_id=first.run_id,
        )
        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertTrue(algo.calls)

        conn = await self._connect()
        try:
            state = await (
                await conn.execute(
                    """
                    SELECT state, question_version
                    FROM principal_global_health_prerequisite_state
                    WHERE principal_id = %s
                    """,
                    ("principal-health-none",),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(state["state"], "CONFIRMED_NONE")
        self.assertEqual(state["question_version"], "global-health-v1")

        second = await self._submit_plan(
            lifecycle,
            principal_id="principal-health-none",
            suffix="health-none-second",
        )
        second_profile = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-none",
            run_id=second.run_id,
            kind="PROFILE_CONFIRM",
        )
        await self._confirm_profile(
            lifecycle,
            principal_id="principal-health-none",
            run_id=second.run_id,
            waiting=second_profile,
            suffix="health-none-second",
        )
        reused = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-health-none",
            run_id=second.run_id,
        )
        self.assertEqual(reused.state, "SUCCEEDED")

    async def test_present_and_unsure_share_stopped_state_and_fail_closed(
        self,
    ) -> None:
        from app.run_lifecycle import (
            GlobalHealthPrerequisiteAnswer,
            ResumeRunCommand,
            RunLifecycle,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        await self.seed_global_health_policy()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-global-health-stopped",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        for answer in ("PRESENT", "UNSURE"):
            principal_id = f"principal-health-{answer.lower()}"
            with self.subTest(answer=answer):
                first = await self._submit_plan(
                    lifecycle,
                    principal_id=principal_id,
                    suffix=f"stopped-{answer}-first",
                )
                profile_interrupt = await self._wait_for_interrupt(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=first.run_id,
                    kind="PROFILE_CONFIRM",
                )
                await self._confirm_profile(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=first.run_id,
                    waiting=profile_interrupt,
                    suffix=f"stopped-{answer}-first",
                )
                health_interrupt = await self._wait_for_interrupt(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=first.run_id,
                    kind="GLOBAL_HEALTH_PREREQUISITE",
                )
                receipt = await lifecycle.ResumeRun(
                    ResumeRunCommand(
                        principal_id=principal_id,
                        run_id=first.run_id,
                        interrupt_id=(
                            health_interrupt.current_interrupt.interrupt_id
                        ),
                        expected_state_version=(
                            health_interrupt.state_version
                        ),
                        profile_version=UUID(
                            health_interrupt.current_interrupt.payload[
                                "profile_version"
                            ]
                        ),
                        answer=GlobalHealthPrerequisiteAnswer(answer),
                        idempotency_key=f"stopped-{answer}-answer",
                    )
                )
                self.assertEqual(receipt.state, "BLOCKED")
                self.assertEqual(
                    receipt.stage,
                    "GLOBAL_HEALTH_STOPPED",
                )
                blocked = await self._wait_for_terminal(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=first.run_id,
                )
                self.assertEqual(blocked.state, "BLOCKED")
                self.assertEqual(
                    blocked.terminal_reason,
                    "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
                )
                self.assertIsNone(blocked.result)
                self.assertIsNone(blocked.formal_result)
                self.assertEqual(algo.calls, [])

                conn = await self._connect()
                try:
                    row = await (
                        await conn.execute(
                            """
                            SELECT *
                            FROM principal_global_health_prerequisite_state
                            WHERE principal_id = %s
                            """,
                            (principal_id,),
                        )
                    ).fetchone()
                    interrupt_row = await (
                        await conn.execute(
                            """
                            SELECT answer_payload
                            FROM run_interrupt
                            WHERE run_id = %s
                              AND kind = 'GLOBAL_HEALTH_PREREQUISITE'
                            """,
                            (first.run_id,),
                        )
                    ).fetchone()
                finally:
                    await conn.close()
                self.assertEqual(row["state"], "STOPPED")
                persisted = json.dumps(
                    row,
                    ensure_ascii=False,
                    default=str,
                )
                self.assertNotIn(answer, persisted)
                self.assertEqual(
                    interrupt_row["answer_payload"],
                    {
                        "type": "GLOBAL_HEALTH_PREREQUISITE",
                        "state": "STOPPED",
                    },
                )

                second = await self._submit_plan(
                    lifecycle,
                    principal_id=principal_id,
                    suffix=f"stopped-{answer}-second",
                )
                second_profile = await self._wait_for_interrupt(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=second.run_id,
                    kind="PROFILE_CONFIRM",
                )
                await self._confirm_profile(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=second.run_id,
                    waiting=second_profile,
                    suffix=f"stopped-{answer}-second",
                )
                reused = await self._wait_for_terminal(
                    lifecycle,
                    principal_id=principal_id,
                    run_id=second.run_id,
                )
                self.assertEqual(reused.state, "BLOCKED")
                self.assertEqual(
                    reused.terminal_reason,
                    "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
                )
                self.assertEqual(algo.calls, [])

    async def test_revising_or_explaining_personalized_result_is_blocked(
        self,
    ) -> None:
        from app.run_lifecycle import (
            GlobalHealthPrerequisiteAnswer,
            ResumeRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-global-health-explain",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        principal_id = "principal-health-explain"
        initial = await self._submit_plan(
            lifecycle,
            principal_id=principal_id,
            suffix="health-explain-initial",
        )
        response = await self._wait_for_interrupt(
            lifecycle,
            principal_id=principal_id,
            run_id=initial.run_id,
            kind="PROFILE_CONFIRM",
        )
        await self._confirm_profile(
            lifecycle,
            principal_id=principal_id,
            run_id=initial.run_id,
            waiting=response,
            suffix="health-explain-initial",
        )
        health = await self._wait_for_interrupt(
            lifecycle,
            principal_id=principal_id,
            run_id=initial.run_id,
            kind="GLOBAL_HEALTH_PREREQUISITE",
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id=principal_id,
                run_id=initial.run_id,
                interrupt_id=health.current_interrupt.interrupt_id,
                expected_state_version=health.state_version,
                profile_version=UUID(
                    health.current_interrupt.payload["profile_version"]
                ),
                answer=GlobalHealthPrerequisiteAnswer("NONE"),
                idempotency_key="health-explain-none",
            )
        )
        completed = await self._wait_for_terminal(
            lifecycle,
            principal_id=principal_id,
            run_id=initial.run_id,
        )
        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertIsNotNone(completed.formal_result)

        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE principal_global_health_prerequisite_state
                SET state = 'STOPPED'
                WHERE principal_id = %s
                """,
                (principal_id,),
            )
        finally:
            await conn.close()
        algo.calls.clear()

        explain = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=completed.session_id,
                task_kind="EXPLAIN_RESULT",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                parent_result_version=(
                    completed.formal_result.result_version
                ),
                user_message="为什么推荐这所学校？",
                idempotency_key="health-explain-blocked",
            )
        )
        blocked = await self._wait_for_terminal(
            lifecycle,
            principal_id=principal_id,
            run_id=explain.run_id,
        )
        self.assertEqual(blocked.state, "BLOCKED")
        self.assertEqual(
            blocked.terminal_reason,
            "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
        )
        self.assertEqual(algo.calls, [])

        revised = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=completed.session_id,
                task_kind="REVISE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                parent_result_version=(
                    completed.formal_result.result_version
                ),
                user_message="只看长沙的学校",
                idempotency_key="health-revise-blocked",
            )
        )
        confirmation = await self._wait_for_interrupt(
            lifecycle,
            principal_id=principal_id,
            run_id=revised.run_id,
            kind="PROFILE_CONFIRM",
        )
        await self._confirm_profile(
            lifecycle,
            principal_id=principal_id,
            run_id=revised.run_id,
            waiting=confirmation,
            suffix="health-revise-blocked",
        )
        blocked_revision = await self._wait_for_terminal(
            lifecycle,
            principal_id=principal_id,
            run_id=revised.run_id,
        )
        self.assertEqual(blocked_revision.state, "BLOCKED")
        self.assertEqual(
            blocked_revision.terminal_reason,
            "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
        )
        self.assertEqual(algo.calls, [])

    async def test_policy_unavailable_fails_before_algorithm(self) -> None:
        from app.run_lifecycle import RunLifecycle
        from app.run_lifecycle.worker import RunLifecycleWorker

        await self.seed_release()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE policy_doc
                SET review_status = 'SUPERSEDED'
                WHERE policy_identity_id =
                      'national_physical_exam_guidance_2003'
                  AND review_status = 'ACTIVE'
                """
            )
        finally:
            await conn.close()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-global-health-policy-missing",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        submitted = await self._submit_plan(
            lifecycle,
            principal_id="principal-health-policy-missing",
            suffix="policy-missing",
        )
        profile_interrupt = await self._wait_for_interrupt(
            lifecycle,
            principal_id="principal-health-policy-missing",
            run_id=submitted.run_id,
            kind="PROFILE_CONFIRM",
        )
        await self._confirm_profile(
            lifecycle,
            principal_id="principal-health-policy-missing",
            run_id=submitted.run_id,
            waiting=profile_interrupt,
            suffix="policy-missing",
        )
        failed = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-health-policy-missing",
            run_id=submitted.run_id,
        )
        self.assertEqual(failed.state, "FAILED")
        self.assertEqual(
            failed.terminal_reason,
            "GLOBAL_HEALTH_POLICY_UNAVAILABLE",
        )
        self.assertIsNone(failed.result)
        self.assertEqual(algo.calls, [])

    async def test_policy_qa_is_not_blocked_by_stopped_health_state(
        self,
    ) -> None:
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult
        from test_policy_qa_lifecycle import FakePolicyRetriever

        release_id = await self.seed_release()
        draft, _seeded = await self.seed_global_health_policy()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO principal_global_health_prerequisite_state (
                    principal_id, state, question_version,
                    policy_identity_id, policy_revision_id,
                    revision_sha256
                ) VALUES (%s, 'STOPPED', 'global-health-v1',
                          %s, %s, %s)
                """,
                (
                    "principal-policy-stopped",
                    "national_physical_exam_guidance_2003",
                    draft.revision_id,
                    draft.revision_sha256,
                ),
            )
        finally:
            await conn.close()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy-stopped",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="招生体检政策怎么说？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                ),
                idempotency_key="policy-stopped-query",
            )
        )
        await lifecycle.run_due_work_once()
        completed = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy-stopped",
            run_id=submitted.run_id,
        )
        self.assertEqual(completed.state, "SUCCEEDED")
        self.assertEqual(len(retriever.queries), 1)
        self.assertIsNone(completed.current_interrupt)

    async def test_subject_health_api_reads_and_updates_coarse_state(
        self,
    ) -> None:
        from app.run_lifecycle import RunLifecycle, RunLifecycleError

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        initial = await lifecycle.GetGlobalHealthPrerequisiteState(
            principal_id="principal-health-api-none",
        )
        self.assertEqual(initial.state, "UNCONFIRMED")
        self.assertTrue(initial.policy_available)
        self.assertIsNotNone(initial.question)
        self.assertEqual(
            initial.question.policy.document_number,
            "教学〔2003〕3号",
        )
        self.assertIn(
            "系统无法代替学校或医疗机构",
            initial.question.boundary_notice,
        )

        confirmed = await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
            principal_id="principal-health-api-none",
            answer="NONE",
            idempotency_key="health-api-none-1",
        )
        self.assertEqual(confirmed.state, "CONFIRMED_NONE")
        replayed = await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
            principal_id="principal-health-api-none",
            answer="NONE",
            idempotency_key="health-api-none-2",
        )
        self.assertEqual(replayed.state, "CONFIRMED_NONE")
        with self.assertRaises(RunLifecycleError) as conflict:
            await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
                principal_id="principal-health-api-none",
                answer="PRESENT",
                idempotency_key="health-api-none-conflict",
            )
        self.assertEqual(
            conflict.exception.reason,
            "GLOBAL_HEALTH_STATE_CONFLICT",
        )

        stopped = await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
            principal_id="principal-health-api-stop",
            answer="PRESENT",
            idempotency_key="health-api-stop-1",
        )
        self.assertEqual(stopped.state, "STOPPED")
        replayed_stop = (
            await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
                principal_id="principal-health-api-stop",
                answer="UNSURE",
                idempotency_key="health-api-stop-2",
            )
        )
        self.assertEqual(replayed_stop.state, "STOPPED")

    async def test_subject_health_api_reports_unavailable_policy(
        self,
    ) -> None:
        from app.run_lifecycle import RunLifecycle, RunLifecycleError

        await self.seed_release()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE policy_doc
                SET review_status = 'SUPERSEDED'
                WHERE policy_identity_id =
                      'national_physical_exam_guidance_2003'
                  AND review_status = 'ACTIVE'
                """
            )
        finally:
            await conn.close()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        view = await lifecycle.GetGlobalHealthPrerequisiteState(
            principal_id="principal-health-api-unavailable",
        )
        self.assertEqual(view.state, "UNCONFIRMED")
        self.assertFalse(view.policy_available)
        self.assertIsNone(view.question)
        self.assertEqual(
            view.unavailable_reason,
            "GLOBAL_HEALTH_POLICY_UNAVAILABLE",
        )
        with self.assertRaises(RunLifecycleError) as unavailable:
            await lifecycle.SubmitGlobalHealthPrerequisiteAnswer(
                principal_id="principal-health-api-unavailable",
                answer="NONE",
                idempotency_key="health-api-unavailable",
            )
        self.assertEqual(
            unavailable.exception.reason,
            "GLOBAL_HEALTH_POLICY_UNAVAILABLE",
        )

    async def _submit_plan(
        self,
        lifecycle,
        *,
        principal_id: str,
        suffix: str,
    ):
        from app.run_lifecycle import (
            StructuredProfileInput,
            SubmitRunCommand,
        )

        return await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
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
            )
        )

    async def _confirm_profile(
        self,
        lifecycle,
        *,
        principal_id: str,
        run_id,
        waiting,
        suffix: str,
    ) -> None:
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
        )

        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id=principal_id,
                run_id=run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key=f"{suffix}-confirm-profile",
            )
        )

    async def _wait_for_terminal(
        self,
        lifecycle,
        *,
        principal_id: str,
        run_id,
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if view.state in {
                "EXPIRED",
                "BLOCKED",
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not reach a terminal state")

    async def _wait_for_interrupt(
        self,
        lifecycle,
        *,
        principal_id,
        run_id,
        kind,
    ):
        for _ in range(300):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            interrupt = view.current_interrupt
            if (
                view.state == "WAITING_HITL"
                and interrupt is not None
                and interrupt.kind == kind
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail(f"run did not expose {kind} interrupt")


if __name__ == "__main__":
    unittest.main()
