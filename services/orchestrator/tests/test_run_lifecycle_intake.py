"""隔离 PostgreSQL 验证自然语言受理、worker 恢复与幂等，不使用真实模型。"""
from __future__ import annotations

import asyncio
from uuid import UUID

from run_lifecycle_support import RunLifecyclePostgresTest
from test_profile_intake import output
from app.run_lifecycle import (
    AccountExamContext,
    AnswerFields, ConfirmProfileAnswer, NaturalLanguageAnswer, NaturalLanguageInput,
    ResumeRunCommand, RunLifecycle, RunLifecycleError, SubmitRunCommand,
)
from app.run_lifecycle.service import _requests_unsupported_special_plan


class Parser:
    def __init__(self):
        self.calls = []

    async def parse(self, request):
        self.calls.append(request)
        if request.text == "湖南物理类 580 分，物化生":
            return output(
                {
                    "category": "物理类",
                    "score": 580,
                    "subjects": ["物理", "化学", "生物"],
                },
                {
                    "category": "物理类",
                    "score": "580",
                    "subjects": "物化生",
                },
                resolved_issues=[
                    {
                        "issue_id": issue.issue_id,
                        "evidence": "湖南物理类 580 分，物化生",
                    }
                    for issue in request.pending_issues
                ],
            )
        if request.text == "改为 590 分":
            return output({"score": 590}, {"score": "590"})
        return output(questions=["请补充分数、科类和选科。"])


class ForgetfulIssueParser:
    async def parse(self, request):
        if request.text == "湖南物理类 580 分，物化生，喜欢物理":
            return output(
                {
                    "province": "湖南",
                    "category": "物理类",
                    "score": 580,
                    "subjects": ["物理", "化学", "生物"],
                },
                {
                    "province": "湖南",
                    "category": "物理类",
                    "score": "580",
                    "subjects": "物化生",
                },
                questions=["物理学具体指哪个完整专业？"],
            )
        if request.text == "改为 590 分":
            # 故意漏掉旧问题，服务端仍必须保留。
            return output({"score": 590}, {"score": "590"})
        if request.text == "不再关心这个专业了":
            issue = request.pending_issues[0]
            return output(
                resolved_issues=[{
                    "issue_id": issue.issue_id,
                    "evidence": "不再关心",
                }],
            )
        return output(questions=["请继续补充画像。"])


class NaturalLanguageLifecycleTests(RunLifecyclePostgresTest):
    def command(self, text, key="initial"):
        return SubmitRunCommand(principal_id="principal-a", session_id=None,
                                task_kind="GENERATE_PLAN", input=NaturalLanguageInput(text),
                                idempotency_key=key)

    def answer(self, view, answer, key="answer"):
        return ResumeRunCommand(
            principal_id="principal-a", run_id=view.run_id,
            interrupt_id=view.current_interrupt.interrupt_id,
            expected_state_version=view.state_version,
            profile_version=UUID(view.current_interrupt.payload["profile_version"]),
            answer=answer, idempotency_key=key,
        )

    async def view(self, lifecycle, run_id):
        return await lifecycle.GetRun(principal_id="principal-a", run_id=run_id)

    async def test_special_plan_request_fails_before_run_creation(self):
        self.assertTrue(
            _requests_unsupported_special_plan("我只考虑国家专项计划")
        )
        self.assertFalse(
            _requests_unsupported_special_plan("不用考虑专项计划")
        )
        self.assertTrue(
            _requests_unsupported_special_plan("我想报艺术类专业")
        )
        self.assertTrue(
            _requests_unsupported_special_plan("只考虑地方优师计划")
        )
        self.assertFalse(
            _requests_unsupported_special_plan("不看艺术类专业")
        )
        lifecycle = RunLifecycle(self.dsn)

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                self.command(
                    "我只考虑国家专项计划",
                    key="unsupported-special-plan",
                )
            )
        self.assertEqual(raised.exception.reason, "SPECIAL_PLAN_UNSUPPORTED")
        with self.assertRaises(RunLifecycleError) as structured:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-a",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=self.command("湖南物理类 580 分，物化生").input,
                    user_message="我只考虑地方专项计划",
                    idempotency_key="unsupported-structured-special-plan",
                )
            )
        self.assertEqual(
            structured.exception.reason,
            "SPECIAL_PLAN_UNSUPPORTED",
        )

    async def test_account_exam_context_is_authoritative_for_natural_language(self):
        class ConflictingParser:
            async def parse(self, request):
                return output(
                    {
                        "province": "湖南",
                        "category": "历史类",
                        "subjects": ["历史", "政治", "地理"],
                        "score": 600,
                    },
                    {
                        "province": "湖南",
                        "category": "历史类",
                        "subjects": "史政地",
                        "score": "600",
                    },
                )

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            intake_parser=ConflictingParser(),
        )
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=NaturalLanguageInput(
                    "湖南历史类 600分 史政地"
                ),
                idempotency_key="account-exam-context",
                account_exam_context=AccountExamContext(
                    application_year=2025,
                    subjects=("物理", "化学", "生物"),
                ),
            )
        )
        await lifecycle.run_due_work_once()
        view = await self.view(lifecycle, receipt.run_id)

        self.assertEqual(
            view.current_interrupt.kind,
            "PROFILE_CONFIRM",
            msg=view.current_interrupt.payload,
        )
        fields = view.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["application_year"]["value"],
            2025,
        )
        self.assertEqual(
            fields["category"]["value"],
            "物理类",
        )
        self.assertEqual(
            fields["subjects"]["value"],
            ["物理", "化学", "生物"],
        )
        self.assertEqual(
            fields["application_year"]["source"],
            "ACCOUNT_PROFILE",
        )

    async def test_unsupported_account_year_ends_before_profile_intake(self):
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-a",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=NaturalLanguageInput("我想报本科"),
                    idempotency_key="unsupported-account-exam-year",
                    account_exam_context=AccountExamContext(
                        application_year=2026,
                        subjects=("物理", "化学", "生物"),
                    ),
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "APPLICATION_YEAR_UNSUPPORTED",
        )
        self.assertEqual(
            str(raised.exception),
            "当前系统仅支持 2025 年。",
        )

    async def test_durable_acceptance_restart_and_answer_replay_apply_once(self):
        await self.seed_release()
        parser = Parser()
        first = RunLifecycle(self.dsn, intake_parser=parser)
        receipt = await first.SubmitRun(self.command("我想报本科"))
        replay = await first.SubmitRun(self.command("我想报本科"))
        self.assertEqual(receipt.run_id, replay.run_id)
        self.assertEqual(parser.calls, [])
        await first.close()

        worker = RunLifecycle(self.dsn, intake_parser=parser)
        await worker.run_due_work_once()
        asking = await self.view(worker, receipt.run_id)
        self.assertEqual(asking.current_interrupt.kind, "INTAKE_ASK")
        with self.assertRaises(RunLifecycleError):
            await worker.ResumeRun(self.answer(asking, ConfirmProfileAnswer(), "invalid-confirm"))
        command = self.answer(asking, NaturalLanguageAnswer("湖南物理类 580 分，物化生"))
        answers = await asyncio.gather(worker.ResumeRun(command), worker.ResumeRun(command))
        self.assertEqual(sum(answer.replayed for answer in answers), 1)
        self.assertEqual(len(parser.calls), 1)
        await worker.close()

        restarted = RunLifecycle(self.dsn, intake_parser=parser)
        self.addAsyncCleanup(restarted.close)
        await restarted.run_due_work_once()
        await restarted.run_due_work_once()
        confirmation = await self.view(restarted, receipt.run_id)
        self.assertEqual(confirmation.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertIsNone(confirmation.confirmed_profile_version)
        self.assertEqual(confirmation.current_interrupt.payload["fields"]["score"]["value"], 580)
        self.assertEqual([call.logical_call_id for call in parser.calls], [
            f"profile-intake:{receipt.run_id}:initial",
            f"profile-intake:{receipt.run_id}:{asking.current_interrupt.interrupt_id}",
        ])
        self.assertTrue((await restarted.ResumeRun(command)).replayed)
        conn = await self._connect()
        try:
            count = await (await conn.execute("SELECT COUNT(*) AS n FROM profile_revision WHERE run_id = %s", (receipt.run_id,))).fetchone()
            self.assertEqual(count["n"], 2)
            applied = await (await conn.execute("SELECT applied_at FROM run_interrupt WHERE interrupt_id = %s", (asking.current_interrupt.interrupt_id,))).fetchone()
            self.assertIsNotNone(applied["applied_at"])
        finally:
            await conn.close()

    async def test_confirmation_text_edit_requires_new_confirmation(self):
        await self.seed_release()
        parser = Parser()
        lifecycle = RunLifecycle(self.dsn, intake_parser=parser)
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(self.command("湖南物理类 580 分，物化生"))
        await lifecycle.run_due_work_once()
        before = await self.view(lifecycle, receipt.run_id)
        await lifecycle.ResumeRun(self.answer(before, NaturalLanguageAnswer("改为 590 分")))
        await lifecycle.run_due_work_once()
        await lifecycle.run_due_work_once()
        after = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(after.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertIsNone(after.confirmed_profile_version)
        self.assertNotEqual(before.current_interrupt.payload["profile_version"], after.current_interrupt.payload["profile_version"])
        self.assertEqual(after.current_interrupt.payload["fields"]["score"]["value"], 590)
        session = await lifecycle.GetSession(principal_id="principal-a", session_id=receipt.session_id)
        self.assertIn("改为 590 分", [message.content for message in session.messages])
        self.assertNotIn("确认画像", [message.content for message in session.messages])

    async def expire_lease(self, run_id):
        conn = await self._connect()
        try:
            await conn.execute(
                "UPDATE run SET lease_expires_at = NOW() - INTERVAL '1 second' WHERE run_id = %s",
                (run_id,),
            )
        finally:
            await conn.close()

    async def test_crash_after_answer_parse_reuses_call_id_and_applies_once(self):
        from unittest.mock import AsyncMock, patch

        await self.seed_release()
        parser = Parser()
        lifecycle = RunLifecycle(self.dsn, intake_parser=parser, worker_owner="before-crash")
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(self.command("湖南物理类 580 分，物化生"))
        await lifecycle.run_due_work_once()
        before = await self.view(lifecycle, receipt.run_id)
        command = self.answer(before, NaturalLanguageAnswer("改为 590 分"))
        await lifecycle.ResumeRun(command)
        # 模型已返回、官方 saver 已消费回答，但 revision 尚未提交时中断 worker。
        with patch.object(lifecycle, "_apply_profile_answer_and_create_revision",
                          AsyncMock(side_effect=RuntimeError("模拟 worker 中断"))):
            with self.assertRaisesRegex(RuntimeError, "模拟 worker 中断"):
                await lifecycle.run_due_work_once()
        await lifecycle.close()
        await self.expire_lease(receipt.run_id)
        recovered = RunLifecycle(self.dsn, intake_parser=parser, worker_owner="after-crash")
        self.addAsyncCleanup(recovered.close)
        await recovered.run_due_work_once()
        await recovered.run_due_work_once()
        after = await self.view(recovered, receipt.run_id)
        self.assertEqual(after.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertEqual(after.current_interrupt.payload["fields"]["score"]["value"], 590)
        self.assertIsNone(after.confirmed_profile_version)
        self.assertEqual(parser.calls[-1].logical_call_id, parser.calls[-2].logical_call_id)
        self.assertTrue((await recovered.ResumeRun(command)).replayed)
        conn = await self._connect()
        try:
            count = await (await conn.execute(
                "SELECT COUNT(*) AS n FROM profile_revision WHERE run_id = %s", (receipt.run_id,),
            )).fetchone()
            self.assertEqual(count["n"], 2)
            old = await (await conn.execute(
                "SELECT fields FROM profile_revision WHERE profile_version = %s",
                (UUID(before.current_interrupt.payload["profile_version"]),),
            )).fetchone()
            self.assertEqual(old["fields"]["score"]["value"], 580)
        finally:
            await conn.close()

    async def test_expired_worker_cannot_apply_late_initial_patch(self):
        from unittest.mock import AsyncMock

        await self.seed_release()
        entered, finish = asyncio.Event(), asyncio.Event()

        async def delayed_parse(request):
            entered.set()
            await finish.wait()
            return await Parser().parse(request)

        slow = RunLifecycle(self.dsn, intake_parser=AsyncMock(parse=delayed_parse), worker_owner="slow")
        fast = RunLifecycle(self.dsn, intake_parser=Parser(), worker_owner="replacement")
        self.addAsyncCleanup(slow.close)
        self.addAsyncCleanup(fast.close)
        receipt = await slow.SubmitRun(self.command("湖南物理类 580 分，物化生"))
        task = asyncio.create_task(slow.run_due_work_once())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            await self.expire_lease(receipt.run_id)
            await fast.run_due_work_once()
            finish.set()
            with self.assertRaises(RunLifecycleError) as raised:
                await task
            self.assertEqual(raised.exception.reason, "RUN_STATE_CONFLICT")
            view = await self.view(fast, receipt.run_id)
            self.assertEqual(view.current_interrupt.kind, "PROFILE_CONFIRM")
            self.assertIsNone(view.confirmed_profile_version)
            conn = await self._connect()
            try:
                count = await (await conn.execute(
                    "SELECT COUNT(*) AS n FROM profile_revision WHERE run_id = %s", (receipt.run_id,),
                )).fetchone()
                self.assertEqual(count["n"], 1)
            finally:
                await conn.close()
        finally:
            finish.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_disabled_parser_form_can_recover_same_run(self):
        from app.run_lifecycle.profile import build_profile_fields
        from app.run_lifecycle import StructuredProfileInput
        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(self.command("湖南物理类 580 分，物化生"))
        await lifecycle.run_due_work_once()
        asking = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(asking.current_interrupt.payload["intake_parse"]["status"], "FORM_REQUIRED")
        fields = build_profile_fields(StructuredProfileInput(
            province="湖南", application_year=2025, category="物理类", batch="本科批",
            score=580, subjects=("物理", "化学", "生物"),
        ))
        await lifecycle.ResumeRun(self.answer(asking, AnswerFields(fields)))
        await lifecycle.run_due_work_once()
        await lifecycle.run_due_work_once()
        after = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(after.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertNotIn("intake_parse", after.current_interrupt.payload)

    async def test_model_omission_keeps_issue_until_explicit_resolution(self):
        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, intake_parser=ForgetfulIssueParser())
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            self.command("湖南物理类 580 分，物化生，喜欢物理")
        )
        await lifecycle.run_due_work_once()
        first = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(first.current_interrupt.kind, "INTAKE_ASK")
        self.assertEqual(
            first.current_interrupt.payload["intake_parse"]["questions"],
            ["物理学具体指哪个完整专业？"],
        )

        await lifecycle.ResumeRun(self.answer(
            first,
            NaturalLanguageAnswer("改为 590 分"),
            key="unrelated-turn",
        ))
        await lifecycle.run_due_work_once()
        await lifecycle.run_due_work_once()
        second = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(second.current_interrupt.kind, "INTAKE_ASK")
        parse_view = second.current_interrupt.payload["intake_parse"]
        self.assertEqual(
            parse_view["questions"],
            ["物理学具体指哪个完整专业？"],
        )
        self.assertEqual(parse_view["issues"][0]["kind"], "QUESTION")

        await lifecycle.ResumeRun(self.answer(
            second,
            NaturalLanguageAnswer("不再关心这个专业了"),
            key="resolve-major",
        ))
        await lifecycle.run_due_work_once()
        await lifecycle.run_due_work_once()
        resolved = await self.view(lifecycle, receipt.run_id)
        self.assertEqual(resolved.current_interrupt.kind, "PROFILE_CONFIRM")
        self.assertEqual(
            resolved.current_interrupt.payload["intake_parse"]["issues"],
            [],
        )
