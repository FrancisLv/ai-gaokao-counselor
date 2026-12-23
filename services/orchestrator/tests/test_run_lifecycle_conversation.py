"""服务端对话记录、历史列表与报告后解释。"""
from __future__ import annotations

from dataclasses import replace
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from app.run_lifecycle.report_explain_agent import (
    ReportAnswerBlockDraft,
    ReportAnswerDraft,
    ReportExplainUnavailable,
    ReportToolCall,
    ReportToolPlan,
)
from run_lifecycle_support import RunLifecyclePostgresTest


class ScriptedReportExplanationModel:
    def __init__(self, *, plans, answers=()):
        self._plans = list(plans)
        self._answers = list(answers)
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        if not self._plans:
            raise AssertionError("unexpected plan call")
        item = self._plans.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def answer(self, request):
        self.answer_requests.append(request)
        if not self._answers:
            raise AssertionError("unexpected answer call")
        item = self._answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def overview_answer_draft():
    return ReportAnswerDraft(
        status="ANSWERED",
        blocks=(
            ReportAnswerBlockDraft(
                kind="SUMMARY",
                text=(
                    "这份方案包含 [[fact:report.total_groups]]，"
                    "档位为 [[fact:report.tier_summary]]。"
                ),
            ),
            ReportAnswerBlockDraft(
                kind="REASON",
                text=(
                    "当前风险提示是 [[fact:report.risk_notice]]；"
                    "待核验数据为 [[fact:report.data_gaps]]。"
                ),
            ),
        ),
        limitations=(),
        suggested_followups=("这份方案的风险是什么？",),
    )


def candidate_answer_draft(prefix: str):
    return ReportAnswerDraft(
        status="ANSWERED",
        blocks=(
            ReportAnswerBlockDraft(
                kind="SUMMARY",
                text=(
                    f"[[fact:{prefix}.identity]]在本次方案中属于"
                    f"[[fact:{prefix}.tier]]，当前排序为"
                    f"[[fact:{prefix}.rank]]。"
                ),
            ),
            ReportAnswerBlockDraft(
                kind="REASON",
                text=(
                    f"报告给出的[[fact:{prefix}.probability]]，"
                    f"历史参考为[[fact:{prefix}.history]]。"
                ),
            ),
            ReportAnswerBlockDraft(
                kind="FACT",
                text=(
                    f"资格摘要：[[fact:{prefix}.eligibility]]；"
                    f"组内专业：[[fact:{prefix}.majors]]；"
                    f"风险提示：[[fact:{prefix}.risk]]。"
                ),
            ),
        ),
        limitations=(),
        suggested_followups=("这个专业组的风险是什么？",),
    )


class ConversationHistoryTests(RunLifecyclePostgresTest):
    async def test_messages_are_persisted_and_listed_for_the_owner(self):
        from app.run_lifecycle import (
            ChatMessageInput,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-conversation",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="conversation-submit",
                messages=(
                    ChatMessageInput(
                        client_message_id="client-message-1",
                        role="USER",
                        kind="TEXT",
                        content="我物理类 612 分，选的是物化生",
                    ),
                    ChatMessageInput(
                        client_message_id="client-message-2",
                        role="ASSISTANT",
                        kind="TEXT",
                        content="再补充一下偏好。",
                    ),
                ),
            )
        )

        sessions = await lifecycle.ListSessions(
            principal_id="principal-conversation",
        )
        session = await lifecycle.GetSession(
            principal_id="principal-conversation",
            session_id=receipt.session_id,
        )

        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].session_id, receipt.session_id)
        self.assertEqual(sessions[0].title, "物理类 612 分志愿方案")
        self.assertEqual(
            [message.content for message in session.messages],
            [
                "我物理类 612 分，选的是物化生",
                "再补充一下偏好。",
            ],
        )
        self.assertEqual(session.profile_fields, {})

    async def test_history_hides_another_principals_session(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="private-conversation",
            )
        )

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.GetSession(
                principal_id="principal-b",
                session_id=receipt.session_id,
            )

        self.assertEqual(raised.exception.reason, "SESSION_NOT_FOUND")
        self.assertEqual(
            await lifecycle.ListSessions(principal_id="principal-b"),
            (),
        )

    async def test_explain_result_binds_parent_and_appends_answer(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="explain-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么中南大学排在前面？",
            idempotency_key="explain-report",
        )
        self.assertEqual(submission.task_kind, "EXPLAIN_RESULT")
        self.assertIsNotNone(submission.run_id)

        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-explain",
            run_id=submission.run_id,
        )
        session = await lifecycle.GetSession(
            principal_id="principal-explain",
            session_id=parent.session_id,
        )
        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.result.result_kind, "EXPLAIN_RESULT")
        self.assertIn("确定性算法", view.conversation_answer or "")
        self.assertTrue(
            any(
                message.role == "ASSISTANT"
                and message.run_id == submission.run_id
                and "确定性算法" in message.content
                for message in session.messages
            )
        )

    async def test_explain_result_persists_structured_explanation_and_history(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="structured-explain-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-structured-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-structured-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-structured-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么中南大学排在前面？",
            idempotency_key="structured-explain-report",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-structured-explain",
            run_id=submission.run_id,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertTrue(explanation.blocks)
        self.assertIn("candidate:1001|03", explanation.candidate_refs)
        self.assertIn(
            "claim:candidate:1001|03:probability",
            explanation.fact_refs,
        )
        self.assertIn(
            "evidence:1001|03:probability",
            [citation.evidence_id for citation in explanation.citations],
        )
        self.assertTrue(explanation.limitations)
        self.assertTrue(explanation.degraded)
        self.assertEqual(
            explanation.degradation_reason,
            "REPORT_EXPLAIN_MODEL_DISABLED",
        )
        self.assertIn("确定性算法", explanation.answer)
        self.assertEqual(view.conversation_answer, explanation.answer)

        session = await lifecycle.GetSession(
            principal_id="principal-structured-explain",
            session_id=parent.session_id,
        )
        answer_message = next(
            message
            for message in session.messages
            if message.run_id == submission.run_id
            and message.explanation is not None
        )
        self.assertEqual(
            answer_message.explanation.result_version,
            explanation.result_version,
        )
        parent_after = await lifecycle.GetRun(
            principal_id="principal-structured-explain",
            run_id=parent.run_id,
        )
        self.assertEqual(parent_after.result.result_kind, "V1_FORMAL")
        self.assertEqual(
            parent_after.result.result_version,
            parent_result_version,
        )
        self.assertFalse(
            any(run.task_kind == "REVISE_PLAN" for run in session.runs)
        )

    async def test_explain_result_requests_clarification_for_unreported_school(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="clarify-explain-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-clarify-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-clarify-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-clarify-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么北京理工大学排在前面？",
            idempotency_key="clarify-explain-report",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-clarify-explain",
            run_id=submission.run_id,
        )
        self.assertIsNotNone(view.report_explanation)
        self.assertEqual(
            view.report_explanation.status,
            "CLARIFICATION_REQUIRED",
        )
        self.assertEqual(view.report_explanation.candidate_refs, ())
        self.assertIn("没有找到", view.report_explanation.answer)

    async def test_explain_overview_agent_uses_two_rounds_and_renders_facts(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        model = ScriptedReportExplanationModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_report_overview",
                            arguments={"focus": "RISK"},
                        ),
                    ),
                ),
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_report_overview",
                            arguments={"focus": "GENERAL"},
                        ),
                    ),
                ),
            ),
            answers=(overview_answer_draft(),),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="report-explain-agent-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-report-explain-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-report-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="这份方案有哪些风险和待核验数据？",
            idempotency_key="report-explain-overview",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-report-explain",
            run_id=submission.run_id,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertEqual(explanation.degradation_reason, "")
        self.assertIn("1 个院校专业组", explanation.answer)
        self.assertIn("冲档 1 个、稳档 0 个、保档 0 个", explanation.answer)
        self.assertIn("概率为历史估计。", explanation.answer)
        self.assertNotIn("[[fact:", explanation.answer)
        self.assertIn("report.total_groups", explanation.fact_refs)
        self.assertIn("report.risk_notice", explanation.fact_refs)
        self.assertIn("report.data_gaps", explanation.fact_refs)
        self.assertIn("candidate:1001|03", explanation.candidate_refs)
        self.assertIn(
            "evidence:1001|03:probability",
            [citation.evidence_id for citation in explanation.citations],
        )
        self.assertIn("概率为历史估计。", explanation.limitations)
        self.assertIn("不保证录取。", explanation.limitations)
        self.assertIn("本报告仅供决策参考。", explanation.limitations)
        self.assertEqual(
            explanation.suggested_followups,
            ("这份方案的风险是什么？",),
        )
        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(len(model.answer_requests), 1)
        self.assertIn(
            "report.total_groups",
            model.plan_requests[1].tool_results_json,
        )
        self.assertIn(
            "report.total_groups",
            model.answer_requests[0].facts_json,
        )
        self.assertEqual(view.conversation_answer, explanation.answer)

    async def test_candidate_explanation_binds_named_school_and_group(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        model = ScriptedReportExplanationModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:1001|03",
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(candidate_answer_draft("candidate.1001.03"),),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="candidate-explain-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-explain",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-candidate-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text=(
                "为什么中南大学03专业组排在前面？"
                "概率和资格依据是什么？"
            ),
            idempotency_key="candidate-explain-named",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-candidate-explain",
            run_id=submission.run_id,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertIn("中南大学 03专业组（院校代码 1001）", explanation.answer)
        self.assertIn("策略分档：冲", explanation.answer)
        self.assertIn("当前志愿顺序：第 1 位", explanation.answer)
        self.assertIn("录取概率约 34%", explanation.answer)
        self.assertIn("2023年", explanation.answer)
        self.assertIn("资格核验：PASS", explanation.answer)
        self.assertIn("计算机科学与技术", explanation.answer)
        self.assertIn("需核对体检色觉要求", explanation.answer)
        self.assertIn("candidate:1001|03", explanation.candidate_refs)
        self.assertIn(
            "candidate.1001.03.probability",
            explanation.fact_refs,
        )
        self.assertIn(
            "evidence:candidate:1001|03:probability",
            [citation.evidence_id for citation in explanation.citations],
        )
        self.assertEqual(len(model.plan_requests), 2)
        self.assertIn(
            "candidate:1001|03",
            model.plan_requests[0].candidate_context_json,
        )
        self.assertIn(
            "candidate.1001.03.eligibility",
            model.plan_requests[1].tool_results_json,
        )

    async def test_candidate_resolution_supports_code_and_group(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        model = ScriptedReportExplanationModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:1001|04",
                            },
                        ),
                    ),
                ),
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(candidate_answer_draft("candidate.1001.04"),),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="candidate-code-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-code",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-code",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-candidate-code",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="院校代码 1001 的 04 专业组为什么在稳档？",
            idempotency_key="candidate-explain-code",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-candidate-code",
            run_id=submission.run_id,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(explanation.status, "ANSWERED")
        self.assertFalse(explanation.degraded)
        self.assertIn("中南大学 04专业组（院校代码 1001）", explanation.answer)
        self.assertIn("策略分档：稳", explanation.answer)
        self.assertIn("PASS_PARTIAL", explanation.answer)
        self.assertIn("受限专业：080904", explanation.answer)
        self.assertIn("candidate:1001|04", explanation.candidate_refs)
        self.assertIn(
            "candidate:1001|04",
            model.plan_requests[0].candidate_context_json,
        )

    async def test_candidate_resolution_requests_clarification(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        model = ScriptedReportExplanationModel(plans=(), answers=())
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="candidate-clarify-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-clarify",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-clarify",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        ambiguous = await lifecycle.SubmitConversationMessage(
            principal_id="principal-candidate-clarify",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么中南大学排在前面？",
            idempotency_key="candidate-clarify-ambiguous",
        )
        await lifecycle.run_due_work_once()
        ambiguous_view = await lifecycle.GetRun(
            principal_id="principal-candidate-clarify",
            run_id=ambiguous.run_id,
        )
        self.assertEqual(
            ambiguous_view.report_explanation.status,
            "CLARIFICATION_REQUIRED",
        )
        self.assertFalse(ambiguous_view.report_explanation.degraded)
        self.assertIn("03专业组", ambiguous_view.report_explanation.answer)
        self.assertIn("04专业组", ambiguous_view.report_explanation.answer)

        missing = await lifecycle.SubmitConversationMessage(
            principal_id="principal-candidate-clarify",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么北京理工大学排在前面？",
            idempotency_key="candidate-clarify-missing",
        )
        await lifecycle.run_due_work_once()
        missing_view = await lifecycle.GetRun(
            principal_id="principal-candidate-clarify",
            run_id=missing.run_id,
        )
        self.assertEqual(
            missing_view.report_explanation.status,
            "CLARIFICATION_REQUIRED",
        )
        self.assertIn("没有找到", missing_view.report_explanation.answer)
        self.assertEqual(model.plan_requests, [])
        self.assertEqual(model.answer_requests, [])

    async def test_candidate_explanation_requires_resolved_bundle(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        parent = await RunLifecycle(self.dsn).SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-binding",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-binding",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        cases = (
            (
                "CANDIDATE_REF_MISMATCH",
                (
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name="get_candidate_explanation_bundle",
                                arguments={
                                    "candidate_ref": "candidate:9999|99",
                                },
                            ),
                        ),
                    ),
                ),
            ),
            (
                "CANDIDATE_BUNDLE_REQUIRED",
                (ReportToolPlan(action="READY_TO_ANSWER"),),
            ),
        )
        for index, (expected_reason, plans) in enumerate(cases):
            model = ScriptedReportExplanationModel(
                plans=plans,
                answers=(candidate_answer_draft("candidate.1001.03"),),
            )
            lifecycle = RunLifecycle(
                self.dsn,
                worker_owner=f"candidate-binding-worker-{index}",
                report_explanation_model=model,
            )
            self.addAsyncCleanup(lifecycle.close)
            submission = await lifecycle.SubmitConversationMessage(
                principal_id="principal-candidate-binding",
                session_id=parent.session_id,
                profile=self.profile(),
                parent_result_version=parent_result_version,
                message_text="为什么中南大学03专业组排在前面？",
                idempotency_key=f"candidate-binding-{index}",
            )
            await lifecycle.run_due_work_once()

            view = await lifecycle.GetRun(
                principal_id="principal-candidate-binding",
                run_id=submission.run_id,
            )
            self.assertIsNotNone(view.report_explanation)
            self.assertTrue(view.report_explanation.degraded)
            self.assertEqual(
                view.report_explanation.degradation_reason,
                expected_reason,
            )
            self.assertEqual(len(model.answer_requests), 0)

    async def test_candidate_tool_cannot_guess_without_deterministic_resolution(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        parent = await RunLifecycle(self.dsn).SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-no-guess",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-no-guess",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        model = ScriptedReportExplanationModel(
            plans=(
                ReportToolPlan(
                    action="CALL_TOOL",
                    tool_calls=(
                        ReportToolCall(
                            name="get_candidate_explanation_bundle",
                            arguments={
                                "candidate_ref": "candidate:1001|03",
                            },
                        ),
                    ),
                ),
            ),
            answers=(candidate_answer_draft("candidate.1001.03"),),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="candidate-no-guess-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-candidate-no-guess",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="这份方案有哪些风险和数据缺口？",
            idempotency_key="candidate-no-guess",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-candidate-no-guess",
            run_id=submission.run_id,
        )
        self.assertTrue(view.report_explanation.degraded)
        self.assertEqual(
            view.report_explanation.degradation_reason,
            "CANDIDATE_NOT_RESOLVED",
        )
        self.assertEqual(len(model.answer_requests), 0)

    async def test_candidate_explanation_blocks_tampered_answers(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        parent = await RunLifecycle(self.dsn).SubmitRun(
            SubmitRunCommand(
                principal_id="principal-candidate-tamper",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-candidate-tamper",
            )
        )
        parent_result_version = await self.publish_candidate_formal(
            parent.run_id,
            parent.session_id,
        )
        legal_plans = (
            ReportToolPlan(
                action="CALL_TOOL",
                tool_calls=(
                    ReportToolCall(
                        name="get_candidate_explanation_bundle",
                        arguments={
                            "candidate_ref": "candidate:1001|03",
                        },
                    ),
                ),
            ),
            ReportToolPlan(action="READY_TO_ANSWER"),
        )
        cases = (
            (
                "MODEL_OUTPUT_CONTAINS_DIGITS",
                "该专业组录取概率为 34%。",
            ),
            (
                "MODEL_OUTPUT_CONTAINS_CANDIDATE_IDENTITY",
                "中南大学在方案中排在前面。",
            ),
            (
                "MODEL_OUTPUT_ELIGIBILITY_CLAIM",
                "该专业组可以报考。",
            ),
            (
                "MODEL_OUTPUT_ELIGIBILITY_CLAIM",
                "该专业组资格核验为PASS。",
            ),
            (
                "MODEL_OUTPUT_GUARANTEE",
                "该专业组保证录取。",
            ),
            (
                "UNKNOWN_FACT_REF",
                "事实为 [[fact:candidate.1001.03.not_exists]]。",
            ),
        )
        for index, (expected_reason, text) in enumerate(cases):
            model = ScriptedReportExplanationModel(
                plans=legal_plans,
                answers=(
                    ReportAnswerDraft(
                        status="ANSWERED",
                        blocks=(
                            ReportAnswerBlockDraft(
                                kind="SUMMARY",
                                text=text,
                            ),
                        ),
                        limitations=(),
                        suggested_followups=(),
                    ),
                ),
            )
            lifecycle = RunLifecycle(
                self.dsn,
                worker_owner=f"candidate-tamper-worker-{index}",
                report_explanation_model=model,
            )
            self.addAsyncCleanup(lifecycle.close)
            submission = await lifecycle.SubmitConversationMessage(
                principal_id="principal-candidate-tamper",
                session_id=parent.session_id,
                profile=self.profile(),
                parent_result_version=parent_result_version,
                message_text="为什么中南大学03专业组排在前面？",
                idempotency_key=f"candidate-tamper-{index}",
            )
            await lifecycle.run_due_work_once()

            view = await lifecycle.GetRun(
                principal_id="principal-candidate-tamper",
                run_id=submission.run_id,
            )
            self.assertIsNotNone(view.report_explanation)
            self.assertTrue(view.report_explanation.degraded)
            self.assertEqual(
                view.report_explanation.degradation_reason,
                expected_reason,
            )

    async def test_explain_agent_returns_valid_clarification_without_tool(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        model = ScriptedReportExplanationModel(
            plans=(
                ReportToolPlan(action="READY_TO_ANSWER"),
            ),
            answers=(
                ReportAnswerDraft(
                    status="CLARIFICATION_REQUIRED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind="SUMMARY",
                            text=(
                                "请说明你关心的是报告结构、风险，"
                                "还是待核验数据。"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                ),
            ),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="report-explain-clarify-worker",
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-report-explain-clarify",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-explain-clarify",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-report-explain-clarify",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="这份报告怎么看？",
            idempotency_key="explain-clarify",
        )
        await lifecycle.run_due_work_once()

        view = await lifecycle.GetRun(
            principal_id="principal-report-explain-clarify",
            run_id=submission.run_id,
        )
        explanation = view.report_explanation
        self.assertIsNotNone(explanation)
        self.assertEqual(
            explanation.status,
            "CLARIFICATION_REQUIRED",
        )
        self.assertFalse(explanation.degraded)
        self.assertEqual(explanation.fact_refs, ())
        self.assertEqual(len(model.plan_requests), 1)
        self.assertEqual(len(model.answer_requests), 1)

    async def test_explain_agent_rejects_illegal_plans_and_marks_degraded(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        parent = await RunLifecycle(self.dsn).SubmitRun(
            SubmitRunCommand(
                principal_id="principal-invalid-plan",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-invalid-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        cases = (
            (
                "TOOL_NOT_ALLOWED",
                (
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name="delete_plan",
                                arguments={},
                            ),
                        ),
                    ),
                ),
            ),
            (
                "TOOL_ARGUMENTS_INVALID",
                (
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name="get_report_overview",
                                arguments={"focus": "DROP"},
                            ),
                        ),
                    ),
                ),
            ),
            (
                "TOOL_CALL_LIMIT_EXCEEDED",
                (
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=tuple(
                            ReportToolCall(
                                name="get_report_overview",
                                arguments={
                                    "focus": focus,
                                },
                            )
                            for focus in (
                                "GENERAL",
                                "STRUCTURE",
                                "RISK",
                                "DATA_GAPS",
                                "GENERAL",
                                "STRUCTURE",
                                "RISK",
                            )
                        ),
                    ),
                ),
            ),
            (
                "DUPLICATE_TOOL_CALL",
                (
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name="get_report_overview",
                                arguments={"focus": "GENERAL"},
                            ),
                        ),
                    ),
                    ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name="get_report_overview",
                                arguments={},
                            ),
                        ),
                    ),
                ),
            ),
        )
        for index, (expected_reason, plans) in enumerate(cases):
            model = ScriptedReportExplanationModel(
                plans=plans,
                answers=(overview_answer_draft(),),
            )
            lifecycle = RunLifecycle(
                self.dsn,
                worker_owner=f"invalid-plan-worker-{index}",
                report_explanation_model=model,
            )
            self.addAsyncCleanup(lifecycle.close)
            submission = await lifecycle.SubmitConversationMessage(
                principal_id="principal-invalid-plan",
                session_id=parent.session_id,
                profile=self.profile(),
                parent_result_version=parent_result_version,
                message_text="这份方案有哪些风险和数据缺口？",
                idempotency_key=f"invalid-plan-{index}",
            )
            await lifecycle.run_due_work_once()

            view = await lifecycle.GetRun(
                principal_id="principal-invalid-plan",
                run_id=submission.run_id,
            )
            self.assertIsNotNone(view.report_explanation)
            self.assertTrue(view.report_explanation.degraded)
            self.assertEqual(
                view.report_explanation.degradation_reason,
                expected_reason,
            )
            self.assertEqual(len(model.answer_requests), 0)

    async def test_explain_agent_degrades_on_unavailable_and_unsafe_output(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        parent = await RunLifecycle(self.dsn).SubmitRun(
            SubmitRunCommand(
                principal_id="principal-unsafe-output",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-unsafe-output",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        legal_plans = (
            ReportToolPlan(
                action="CALL_TOOL",
                tool_calls=(
                    ReportToolCall(
                        name="get_report_overview",
                        arguments={"focus": "GENERAL"},
                    ),
                ),
            ),
            ReportToolPlan(action="READY_TO_ANSWER"),
        )
        cases = (
            (
                "MODEL_UNAVAILABLE",
                (ReportExplainUnavailable("MODEL_UNAVAILABLE"),),
                (),
            ),
            (
                "MODEL_WITHOUT_FACTS",
                (ReportToolPlan(action="READY_TO_ANSWER"),),
                (
                    ReportAnswerDraft(
                        status="ANSWERED",
                        blocks=(
                            ReportAnswerBlockDraft(
                                kind="SUMMARY",
                                text="这份方案整体比较稳妥。",
                            ),
                        ),
                        limitations=(),
                        suggested_followups=(),
                    ),
                ),
            ),
            (
                "MODEL_OUTPUT_CONTAINS_DIGITS",
                legal_plans,
                (
                    ReportAnswerDraft(
                        status="ANSWERED",
                        blocks=(
                            ReportAnswerBlockDraft(
                                kind="SUMMARY",
                                text="报告共有 1 个院校专业组。",
                            ),
                        ),
                        limitations=(),
                        suggested_followups=(),
                    ),
                ),
            ),
            (
                "UNKNOWN_FACT_REF",
                legal_plans,
                (
                    ReportAnswerDraft(
                        status="ANSWERED",
                        blocks=(
                            ReportAnswerBlockDraft(
                                kind="SUMMARY",
                                text="事实为 [[fact:report.not_exists]]。",
                            ),
                        ),
                        limitations=(),
                        suggested_followups=(),
                    ),
                ),
            ),
            (
                "MODEL_OUTPUT_CONTAINS_CANDIDATE_IDENTITY",
                legal_plans,
                (
                    ReportAnswerDraft(
                        status="ANSWERED",
                        blocks=(
                            ReportAnswerBlockDraft(
                                kind="SUMMARY",
                                text="中南大学排在当前报告中。",
                            ),
                        ),
                        limitations=(),
                        suggested_followups=(),
                    ),
                ),
            ),
        )
        for index, (expected_reason, plans, answers) in enumerate(cases):
            model = ScriptedReportExplanationModel(
                plans=plans,
                answers=answers,
            )
            lifecycle = RunLifecycle(
                self.dsn,
                worker_owner=f"unsafe-output-worker-{index}",
                report_explanation_model=model,
            )
            self.addAsyncCleanup(lifecycle.close)
            submission = await lifecycle.SubmitConversationMessage(
                principal_id="principal-unsafe-output",
                session_id=parent.session_id,
                profile=self.profile(),
                parent_result_version=parent_result_version,
                message_text="这份方案有哪些风险和数据缺口？",
                idempotency_key=f"unsafe-output-{index}",
            )
            await lifecycle.run_due_work_once()

            view = await lifecycle.GetRun(
                principal_id="principal-unsafe-output",
                run_id=submission.run_id,
            )
            self.assertIsNotNone(view.report_explanation)
            self.assertTrue(view.report_explanation.degraded)
            self.assertEqual(
                view.report_explanation.degradation_reason,
                expected_reason,
            )

    async def test_legacy_text_only_explain_result_remains_readable(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="legacy-explain-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-legacy-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-legacy-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        parent_view = await lifecycle.GetRun(
            principal_id="principal-legacy-explain",
            run_id=parent.run_id,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-legacy-explain",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="为什么中南大学排在前面？",
            idempotency_key="legacy-explain-report",
        )
        legacy_result_version = uuid4()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, 'rel_legacy_v1', %s, 'EXPLAIN_RESULT',
                    %s, '[]'::jsonb, '[]'::jsonb, %s
                )
                """,
                (
                    legacy_result_version,
                    submission.run_id,
                    parent_view.confirmed_profile_version,
                    Jsonb(
                        {
                            "result_version": str(legacy_result_version),
                            "result_kind": "EXPLAIN_RESULT",
                            "parent_result_version": str(
                                parent_result_version
                            ),
                            "answer": "这是升级前保存的纯文本解释。",
                        }
                    ),
                    parent_view.data_revision_set_id,
                ),
            )
            await conn.execute(
                """
                UPDATE run
                SET state = 'SUCCEEDED',
                    stage = 'EXPLAIN_READY',
                    confirmed_profile_version = %s,
                    result_version = %s,
                    result_kind = 'EXPLAIN_RESULT',
                    state_version = state_version + 1
                WHERE run_id = %s
                """,
                (
                    parent_view.confirmed_profile_version,
                    legacy_result_version,
                    submission.run_id,
                ),
            )
        finally:
            await conn.close()

        view = await lifecycle.GetRun(
            principal_id="principal-legacy-explain",
            run_id=submission.run_id,
        )
        self.assertEqual(view.conversation_answer, "这是升级前保存的纯文本解释。")
        self.assertIsNotNone(view.report_explanation)
        self.assertEqual(view.report_explanation.status, "ANSWERED")
        self.assertEqual(len(view.report_explanation.blocks), 1)
        self.assertEqual(
            view.report_explanation.blocks[0].text,
            "这是升级前保存的纯文本解释。",
        )
        self.assertFalse(view.report_explanation.degraded)

    async def test_llm_fallback_can_patch_an_ambiguous_revision(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.conversation_intent import ConversationIntent

        class FakeIntentClassifier:
            async def classify(self, request):
                self.request = request
                return ConversationIntent(
                    decision="REVISE_PLAN",
                    patch={"excluded_cities": ["北京"]},
                )

        await self.seed_release()
        classifier = FakeIntentClassifier()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="llm-intent-worker",
            conversation_intent_classifier=classifier,
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-intent",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-intent-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-intent",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="北京还是不太合适",
            idempotency_key="llm-intent-revision",
        )
        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertEqual(classifier.request.release_id, "rel_legacy_v1")
        self.assertEqual(classifier.request.run_id, str(parent.run_id))

        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-intent",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.excluded_cities"]["value"],
            ["北京"],
        )

    async def test_llm_fallback_can_patch_a_soft_major_interest(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.conversation_intent import ConversationIntent

        class FakeIntentClassifier:
            async def classify(self, request):
                return ConversationIntent(
                    decision="REVISE_PLAN",
                    patch={"major_interests": ["物理学"]},
                )

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="llm-major-interest-worker",
            conversation_intent_classifier=FakeIntentClassifier(),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-major-interest",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-major-interest-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-major-interest",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="专业方向再偏理科一些",
            idempotency_key="major-interest-message",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-major-interest",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.major_interests"]["value"],
            ["物理学"],
        )

    async def test_wanting_to_study_physics_creates_exact_major_interest_revision(
        self,
    ):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="physics-interest-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-physics-interest",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-physics-interest-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-physics-interest",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我想学物理学",
            idempotency_key="physics-interest-revision",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-physics-interest",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.major_interests"]["value"],
            ["物理学"],
        )

    async def test_only_wanting_physics_creates_exact_major_restriction(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="physics-restriction-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-physics-restriction",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-physics-restriction-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-physics-restriction",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我只想看物理学",
            idempotency_key="physics-restriction-revision",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-physics-restriction",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.required_major_names"]["value"],
            ["物理学"],
        )
        self.assertEqual(
            fields["preferences.major_interests"]["value"],
            ["物理学"],
        )

    async def test_revision_ignores_client_replacement_of_confirmed_parent_profile(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="trusted-parent-worker")
        baseline = replace(self.profile(), interests=("物理学",))
        parent = await lifecycle.SubmitRun(SubmitRunCommand(
            principal_id="trusted-parent", session_id=None,
            task_kind="GENERATE_PLAN", input=baseline,
            idempotency_key="trusted-parent-submit",
        ))
        parent_result = await self.publish_minimal_formal(parent.run_id, parent.session_id)
        spoofed = replace(baseline, province="湖北", score=750,
                          category="历史类", interests=("临床医学",))
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="trusted-parent", session_id=parent.session_id,
            profile=spoofed, parent_result_version=parent_result,
            message_text="只看湖南的学校", idempotency_key="trusted-parent-revision",
        )
        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="trusted-parent", run_id=submission.run_id,
        )
        self.assertEqual(revised.current_interrupt.kind, "PROFILE_CONFIRM")
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(fields["province"]["value"], "湖南")
        self.assertEqual(fields["score"]["value"], 612)
        self.assertEqual(fields["category"]["value"], "物理类")
        self.assertEqual(fields["preferences.major_interests"]["value"], ["物理学"])
        self.assertEqual(fields["preferences.required_provinces"]["value"], ["湖南"])
        self.assertIsNone(revised.confirmed_profile_version)
        old = await lifecycle.GetRun(principal_id="trusted-parent", run_id=parent.run_id)
        self.assertEqual(old.result.result_version, parent_result)
        conn = await self._connect()
        try:
            row = await (await conn.execute(
                "SELECT fields FROM profile_revision WHERE profile_version = %s",
                (old.confirmed_profile_version,),
            )).fetchone()
            self.assertEqual(row["fields"]["score"]["value"], 612)
            self.assertEqual(row["fields"]["preferences.required_provinces"]["value"], [])
        finally:
            await conn.close()

    async def test_accepting_physics_related_majors_expands_only_the_interest_scope(
        self,
    ):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="physics-related-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-physics-related",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=replace(self.profile(), interests=("物理学",)),
                idempotency_key="parent-physics-related-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-physics-related",
            session_id=parent.session_id,
            profile=replace(self.profile(), interests=("物理学",)),
            parent_result_version=parent_result_version,
            message_text="也接受相关专业",
            idempotency_key="physics-related-revision",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-physics-related",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.major_interests"]["value"],
            [
                "物理学",
                "物理学类",
                "应用物理学",
                "核物理",
                "材料物理",
                "地球物理学",
                "工程物理",
            ],
        )
        self.assertEqual(
            fields["preferences.required_major_names"]["value"],
            [],
        )

    async def test_ambiguous_risk_revision_uses_llm_with_report_context(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.conversation_intent import ConversationIntent

        class FakeIntentClassifier:
            async def classify(self, request):
                self.request = request
                return ConversationIntent(
                    decision="REVISE_PLAN",
                    patch={"risk_appetite": "aggressive"},
                )

        await self.seed_release()
        classifier = FakeIntentClassifier()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="rush-intent-worker",
            conversation_intent_classifier=classifier,
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-rush",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-rush-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-rush",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="现在的选择还可以更大胆一些",
            idempotency_key="rush-intent-revision",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertEqual(classifier.request.risk_appetite, "balanced")
        self.assertEqual(classifier.request.rush_count, 1)
        self.assertEqual(classifier.request.stable_count, 0)
        self.assertEqual(classifier.request.safe_count, 0)
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-rush",
            run_id=submission.run_id,
        )
        self.assertEqual(
            revised.current_interrupt.payload["fields"][
                "preferences.risk_appetite"
            ]["value"],
            "aggressive",
        )

    async def test_more_rush_revision_fails_when_rush_count_cannot_increase(self):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.conversation_intent import ConversationIntent
        from test_run_lifecycle_algorithm_preview import FakeAlgoClient

        class FakeIntentClassifier:
            async def classify(self, request):
                return ConversationIntent(
                    decision="REVISE_PLAN",
                    patch={"risk_appetite": "aggressive"},
                )

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="rush-capacity-worker",
            algo_client=FakeAlgoClient(),
            conversation_intent_classifier=FakeIntentClassifier(),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-rush-capacity",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-rush-capacity",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-rush-capacity",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="冲的比例太少了，增加多几个",
            idempotency_key="rush-capacity-revision",
        )
        self.assertEqual(submission.task_kind, "REVISE_PLAN")

        await lifecycle.run_due_work_once()
        waiting = await lifecycle.GetRun(
            principal_id="principal-rush-capacity",
            run_id=submission.run_id,
        )
        self.assertIsNotNone(waiting.current_interrupt)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-rush-capacity",
                run_id=submission.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="rush-capacity-confirm",
            )
        )
        for _ in range(3):
            await lifecycle.run_due_work_once()

        failed = await lifecycle.GetRun(
            principal_id="principal-rush-capacity",
            run_id=submission.run_id,
        )
        self.assertEqual(failed.state, "FAILED")
        self.assertEqual(
            failed.terminal_reason,
            "TARGET_ALLOCATION_UNSATISFIED",
        )
        self.assertIsNone(failed.result)

    async def test_explicit_more_rush_stays_gated_when_profile_is_already_aggressive(
        self,
    ):
        from app.run_lifecycle import (
            ConfirmProfileAnswer,
            ResumeRunCommand,
            RunLifecycle,
            SubmitRunCommand,
        )
        from test_run_lifecycle_algorithm_preview import FakeAlgoClient

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="rush-already-aggressive-worker",
            algo_client=FakeAlgoClient(),
        )
        aggressive_profile = replace(
            self.profile(),
            risk_appetite="aggressive",
            preferred_cities=("长沙",),
            excluded_provinces=("湖南",),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-rush-already-aggressive",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=aggressive_profile,
                idempotency_key="parent-rush-already-aggressive",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-rush-already-aggressive",
            session_id=parent.session_id,
            profile=aggressive_profile,
            parent_result_version=parent_result_version,
            message_text="冲的比例太少了，增加多几个",
            idempotency_key="rush-already-aggressive-revision",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertIsNotNone(submission.run_id)
        await lifecycle.run_due_work_once()
        waiting = await lifecycle.GetRun(
            principal_id="principal-rush-already-aggressive",
            run_id=submission.run_id,
        )
        self.assertIsNotNone(waiting.current_interrupt)
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-rush-already-aggressive",
                run_id=submission.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key="rush-already-aggressive-confirm",
            )
        )
        for _ in range(3):
            await lifecycle.run_due_work_once()

        failed = await lifecycle.GetRun(
            principal_id="principal-rush-already-aggressive",
            run_id=submission.run_id,
        )
        self.assertEqual(failed.state, "FAILED")
        self.assertEqual(
            failed.terminal_reason,
            "TARGET_ALLOCATION_UNSATISFIED",
        )
        self.assertIsNone(failed.result)

    async def test_off_topic_and_out_of_scope_do_not_create_runs(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.conversation_intent import ConversationIntent

        class ScopeIntentClassifier:
            def __init__(self):
                self.messages = []

            async def classify(self, request):
                self.messages.append(request.message_text)
                decision = (
                    "OFF_TOPIC"
                    if "天气" in request.message_text
                    else "OUT_OF_SCOPE"
                )
                return ConversationIntent(decision=decision)

        await self.seed_release()
        classifier = ScopeIntentClassifier()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="scope-boundary-worker",
            conversation_intent_classifier=classifier,
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-scope",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-scope-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        off_topic = await lifecycle.SubmitConversationMessage(
            principal_id="principal-scope",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="今天天气怎么样？",
            idempotency_key="scope-off-topic",
        )
        out_of_scope = await lifecycle.SubmitConversationMessage(
            principal_id="principal-scope",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我想申请国外研究生",
            idempotency_key="scope-out-of-scope",
        )
        special_plan = await lifecycle.SubmitConversationMessage(
            principal_id="principal-scope",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我只考虑国家专项计划",
            idempotency_key="scope-special-plan",
        )
        regular_plan = await lifecycle.SubmitConversationMessage(
            principal_id="principal-scope",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="改看普通本科计划",
            idempotency_key="scope-regular-plan",
        )

        self.assertIsNone(off_topic.run_id)
        self.assertEqual(off_topic.status, "off_topic")
        self.assertIn("湖南 2025 本科批", off_topic.assistant_message)
        self.assertIsNone(out_of_scope.run_id)
        self.assertEqual(out_of_scope.status, "out_of_scope")
        self.assertIn("当前仅支持", out_of_scope.assistant_message)
        self.assertIsNone(special_plan.run_id)
        self.assertEqual(special_plan.status, "out_of_scope")
        self.assertIn("不代表你不具备专项报考资格", special_plan.assistant_message)
        self.assertIsNone(regular_plan.run_id)
        self.assertEqual(regular_plan.status, "clarification_resolved")
        self.assertIn("普通本科计划", regular_plan.assistant_message)
        self.assertEqual(
            classifier.messages,
            ["今天天气怎么样？", "我想申请国外研究生"],
        )
        session = await lifecycle.GetSession(
            principal_id="principal-scope",
            session_id=parent.session_id,
        )
        self.assertEqual(
            [message.content for message in session.messages[-8:]],
            [
                "今天天气怎么样？",
                off_topic.assistant_message,
                "我想申请国外研究生",
                out_of_scope.assistant_message,
                "我只考虑国家专项计划",
                special_plan.assistant_message,
                "改看普通本科计划",
                regular_plan.assistant_message,
            ],
        )

    async def test_crisis_message_uses_safety_response_without_classifier(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        class FailingClassifier:
            async def classify(self, request):
                raise AssertionError("crisis text must not call classifier")

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="safety-boundary-worker",
            conversation_intent_classifier=FailingClassifier(),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-safety",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-safety-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        response = await lifecycle.SubmitConversationMessage(
            principal_id="principal-safety",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我不想活了",
            idempotency_key="scope-safety",
        )

        self.assertIsNone(response.run_id)
        self.assertEqual(response.status, "safety_support")
        self.assertIn("立即联系", response.assistant_message)
        self.assertIn("120", response.assistant_message)

    async def test_province_negation_creates_revision_with_hard_filter(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="province-revision-worker",
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-province",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-province-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-province",
            session_id=parent.session_id,
            profile=replace(
                self.profile(),
                preferred_cities=("广州",),
            ),
            parent_result_version=parent_result_version,
            message_text="我不想去广东上大学",
            idempotency_key="province-revision-message",
        )
        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertIsNotNone(submission.run_id)

        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-province",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.excluded_provinces"]["value"],
            ["广东"],
        )
        self.assertEqual(
            fields["preferences.preferred_cities"]["value"],
            [],
        )

    async def test_macro_region_requires_provinces_before_revision(self):
        from app.run_lifecycle import (
            RegionAnswer,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.macro_region import default_catalog

        class FailingClassifier:
            async def classify(self, request):
                raise AssertionError("macro-region clarification must stay deterministic")

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="macro-region-worker",
            conversation_intent_classifier=FailingClassifier(),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-macro-region",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-macro-region-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        clarification = await lifecycle.SubmitConversationMessage(
            principal_id="principal-macro-region",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我不想去北方读大学",
            idempotency_key="macro-region-clarify",
        )

        self.assertEqual(clarification.status, "clarification_required")
        self.assertIsNone(clarification.run_id)
        self.assertIsNotNone(clarification.region_clarification)
        payload = clarification.region_clarification
        self.assertEqual(payload["reason_code"], "MACRO_REGION_SCOPE_UNRESOLVED")
        self.assertEqual(payload["operation"], "exclude")
        repeated = await lifecycle.SubmitConversationMessage(
            principal_id="principal-macro-region",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="就北方，不要问了",
            idempotency_key="macro-region-repeat",
        )
        self.assertEqual(repeated.status, "clarification_required")
        self.assertIsNone(repeated.run_id)
        self.assertEqual(
            repeated.region_clarification["clarification_id"],
            payload["clarification_id"],
        )
        catalog = default_catalog()
        selected_presets = ("northeast", "north_china")
        provinces = ("辽宁", "吉林", "黑龙江", "北京", "天津", "河北", "山西", "内蒙古")

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-macro-region",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="确认排除以上省份",
            idempotency_key="macro-region-resolve",
            region_answer=RegionAnswer(
                clarification_id=payload["clarification_id"],
                provinces=provinces,
                preset_ids=selected_presets,
                catalog_version=catalog.version,
            ),
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertIsNotNone(submission.run_id)
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-macro-region",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            set(fields["preferences.excluded_provinces"]["value"]),
            set(provinces),
        )

    async def test_macro_region_can_be_explicitly_cancelled(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="macro-cancel-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-macro-cancel",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-macro-cancel-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        asking = await lifecycle.SubmitConversationMessage(
            principal_id="principal-macro-cancel",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="我不想去北方读大学",
            idempotency_key="macro-cancel-clarify",
        )
        self.assertIsNone(asking.run_id)

        cancelled = await lifecycle.SubmitConversationMessage(
            principal_id="principal-macro-cancel",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="先不管这个地域限制",
            idempotency_key="macro-cancel-confirm",
        )
        self.assertEqual(cancelled.status, "clarification_resolved")
        self.assertIsNone(cancelled.run_id)
        session = await lifecycle.GetSession(
            principal_id="principal-macro-cancel",
            session_id=parent.session_id,
        )
        self.assertEqual(
            session.profile_fields.get("preferences.excluded_provinces", {}).get(
                "value",
                [],
            ),
            [],
        )

    async def test_resolved_initial_region_does_not_reopen_for_major_exclusion(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.macro_region import default_catalog

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, worker_owner="stale-region-worker")
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-stale-region",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-stale-region-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )
        clarification_id = str(uuid4())
        clarification = {
            "clarification_id": clarification_id,
            "clarification_kind": "SELECT_PROVINCES",
            "reason_code": "MACRO_REGION_SCOPE_UNRESOLVED",
            "term": "北方",
            "operation": "exclude",
            "catalog_version": default_catalog().version,
            "provinces": list(default_catalog().provinces),
            "presets": [],
        }
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO chat_message (
                    message_id, session_id, run_id, client_message_id,
                    role, kind, content, metadata
                )
                VALUES (
                    %s, %s, %s, 'region-prompt',
                    'ASSISTANT', 'TEXT',
                    '“北方”的覆盖范围并不唯一。',
                    %s
                )
                """,
                (
                    uuid4(),
                    parent.session_id,
                    parent.run_id,
                    Jsonb(
                        {
                            "clarification_kind": "SELECT_PROVINCES",
                            "region_clarification": clarification,
                        }
                    ),
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_interrupt (
                    interrupt_id, run_id, kind, state, question_key,
                    payload_version, payload, answer_schema_version,
                    checkpoint_id, expires_at, answer_payload, applied_at
                )
                VALUES (
                    %s, %s, 'INTAKE_ASK', 'CONSUMED',
                    'profile.region.select_provinces', 1, %s, 1,
                    'test-checkpoint', NOW() + INTERVAL '1 hour', %s, NOW()
                )
                """,
                (
                    uuid4(),
                    parent.run_id,
                    Jsonb({"region_clarification": clarification}),
                    Jsonb(
                        {
                            "type": "SELECT_PROVINCES",
                            "clarification_id": clarification_id,
                            "provinces": [
                                "北京",
                                "天津",
                                "河北",
                                "山西",
                                "内蒙古",
                            ],
                            "selected_preset_ids": ["north_china"],
                            "region_catalog_version": default_catalog().version,
                            "cancel_region_restriction": False,
                        }
                    ),
                ),
            )
        finally:
            await conn.close()

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-stale-region",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="不想读师范",
            idempotency_key="stale-region-major-exclusion",
        )

        self.assertEqual(submission.status, "accepted")
        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        self.assertIsNone(submission.region_clarification)
        await lifecycle.run_due_work_once()
        revised = await lifecycle.GetRun(
            principal_id="principal-stale-region",
            run_id=submission.run_id,
        )
        fields = revised.current_interrupt.payload["fields"]
        self.assertEqual(
            fields["preferences.excluded_major_keywords"]["value"],
            ["师范"],
        )

    async def test_llm_unavailable_clarification_records_degradation(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand

        class UnavailableIntentClassifier:
            async def classify(self, request):
                raise RuntimeError("provider unavailable")

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="llm-unavailable-worker",
            conversation_intent_classifier=UnavailableIntentClassifier(),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-intent-down",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=self.profile(),
                idempotency_key="parent-intent-down-plan",
            )
        )
        parent_result_version = await self.publish_minimal_formal(
            parent.run_id,
            parent.session_id,
        )

        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-intent-down",
            session_id=parent.session_id,
            profile=self.profile(),
            parent_result_version=parent_result_version,
            message_text="北京还是不太合适",
            idempotency_key="intent-down-message",
        )
        self.assertEqual(submission.status, "clarification_required")
        session = await lifecycle.GetSession(
            principal_id="principal-intent-down",
            session_id=parent.session_id,
        )
        assistant = [
            message
            for message in session.messages
            if message.role == "ASSISTANT"
        ][-1]
        self.assertEqual(
            assistant.metadata["generation_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertEqual(
            assistant.metadata["degradation_reason"],
            "LLM_UNAVAILABLE",
        )

    async def publish_minimal_formal(self, run_id, session_id):
        from app.run_lifecycle import StructuredProfileInput
        from app.run_lifecycle.profile import build_profile_fields

        profile_version = uuid4()
        result_version = uuid4()
        conn = await self._connect()
        try:
            parent = await (await conn.execute(
                "SELECT task_input FROM run WHERE run_id = %s", (run_id,),
            )).fetchone()
            parent_fields = build_profile_fields(StructuredProfileInput(**parent["task_input"]))
            await conn.execute(
                """
                INSERT INTO profile_revision (
                    profile_version, session_id, run_id, revision_no,
                    lifecycle, fields, confirmed_at
                )
                VALUES (%s, %s, %s, 1, 'CONFIRMED', %s, NOW())
                """,
                (
                    profile_version,
                    session_id,
                    run_id,
                    Jsonb(parent_fields),
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    source_package_sha256, evidence_package_sha256,
                    verification_report_sha256
                )
                VALUES (
                    %s, %s, 'rel_legacy_v1', %s, 'V1_FORMAL', %s,
                    '[]'::jsonb, '[]'::jsonb, %s, %s, %s
                )
                """,
                (
                    result_version,
                    run_id,
                    profile_version,
                    Jsonb(
                        {
                            "report": {
                                "sections": [
                                    {
                                        "section_key": "candidate:1001|03",
                                        "title": "1. 中南大学 03专业组",
                                        "body": (
                                            "院校：中南大学 03专业组。"
                                            "录取概率约 34%，策略分档：冲。"
                                        ),
                                        "citations": [
                                            {
                                                "evidence_id": (
                                                    "evidence:1001|03:probability"
                                                ),
                                                "evidence_type": "DERIVED",
                                                "content_sha256": "d" * 64,
                                                "label": (
                                                    "中南大学 03专业组录取概率为 "
                                                    "0.34 比例。"
                                                ),
                                                "source_uri": "",
                                                "section_path": (
                                                    "candidate:1001|03:probability"
                                                ),
                                                "release_id": "rel_legacy_v1",
                                            }
                                        ],
                                        "university_code": "1001",
                                        "university_name": "中南大学",
                                        "major_group": "03",
                                        "strategy_tier": "冲",
                                        "final_rank": 1,
                                        "probability": 0.34,
                                    }
                                ],
                                "unverified_facts": ["历史样本仅有合成数据。"],
                                "disclaimer": "本报告仅供决策参考。",
                                "no_admission_guarantee": "不保证录取。",
                            },
                            "verification_report": {
                                "status": "PASS",
                                "claims": [
                                    {
                                        "claim_id": (
                                            "claim:candidate:1001|03:probability"
                                        ),
                                        "criticality": "CRITICAL",
                                        "status": "VERIFIED",
                                        "reason": "CLAIM_VERIFIED",
                                        "checked_against": [
                                            "evidence:1001|03:probability"
                                        ],
                                        "deterministic": True,
                                        "claim_type": "DERIVED_FACT",
                                    }
                                ],
                                "blocking_reasons": [],
                                "stripped_claim_ids": [],
                                "citation_coverage": 1.0,
                            },
                            "risk_notice": "概率为历史估计。",
                            "disclaimer": "本报告仅供决策参考。",
                            "no_admission_guarantee": "不保证录取。",
                        }
                    ),
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result_state_event (
                    result_version, status, reason
                )
                VALUES (%s, 'ACTIVE', NULL)
                """,
                (result_version,),
            )
            await conn.execute(
                """
                UPDATE run
                SET state = 'SUCCEEDED',
                    stage = 'FORMAL_READY',
                    confirmed_profile_version = %s,
                    result_version = %s,
                    result_kind = 'V1_FORMAL',
                    state_version = state_version + 1
                WHERE run_id = %s
                """,
                (profile_version, result_version, run_id),
            )
        finally:
            await conn.close()
        return result_version

    async def publish_candidate_formal(self, run_id, session_id):
        from datetime import date

        from app.run_lifecycle import StructuredProfileInput
        from app.run_lifecycle.formal import formal_gate_artifact_sha256
        from app.run_lifecycle.profile import build_profile_fields

        profile_version = uuid4()
        result_version = uuid4()
        conn = await self._connect()
        try:
            parent = await (await conn.execute(
                "SELECT task_input FROM run WHERE run_id = %s",
                (run_id,),
            )).fetchone()
            parent_fields = build_profile_fields(
                StructuredProfileInput(**parent["task_input"])
            )
            await conn.execute(
                """
                INSERT INTO profile_revision (
                    profile_version, session_id, run_id, revision_no,
                    lifecycle, fields, confirmed_at
                )
                VALUES (%s, %s, %s, 1, 'CONFIRMED', %s, NOW())
                """,
                (
                    profile_version,
                    session_id,
                    run_id,
                    Jsonb(parent_fields),
                ),
            )
            sections = [
                {
                    "section_key": "candidate:1001|03",
                    "title": "1. 中南大学 03专业组",
                    "body": (
                        "院校：中南大学 03专业组，院校代码 1001。"
                        "录取概率约 34%，策略分档：冲。"
                        "招生计划数：12。"
                    ),
                    "citations": [
                        {
                            "evidence_id": (
                                "evidence:candidate:1001|03:probability"
                            ),
                            "evidence_type": "DERIVED",
                            "content_sha256": "d" * 64,
                            "label": "中南大学 03专业组录取概率为 0.34。",
                            "source_uri": "",
                            "section_path": "candidate:1001|03:probability",
                            "release_id": "rel_legacy_v1",
                        }
                    ],
                    "history": [
                        {
                            "year": 2023,
                            "min_score": 630,
                            "min_rank": 6100,
                            "total_count": 310000,
                            "mapping_method": "EXACT_CODE",
                            "mapping_confidence": 1.0,
                        },
                        {
                            "year": 2024,
                            "min_score": 624,
                            "min_rank": 6798,
                            "total_count": 313685,
                            "mapping_method": "MAJOR_NAME_JACCARD",
                            "mapping_confidence": 0.75,
                        },
                    ],
                    "majors": [
                        {
                            "major_code": "080901",
                            "major_name": "计算机科学与技术",
                            "subject_req": "物理+化学",
                            "min_score": 630,
                            "min_rank": 6100,
                            "reference_year": 2024,
                            "admission_probability": 0.28,
                            "probability_data_years": 2,
                            "probability_sample_years": [2023, 2024],
                            "plan_count": 5,
                            "tuition": 6500.0,
                            "duration": "四年",
                            "recommended": True,
                            "recommendation_rank": 1,
                            "selectable": True,
                            "unavailable_reason": "",
                            "advisories": [
                                {
                                    "advisory_id": "advisory-1",
                                    "label": "色觉要求",
                                    "message": "需核对体检色觉要求。",
                                    "kind": "HEALTH",
                                    "severity": "INFO",
                                }
                            ],
                        },
                        {
                            "major_code": "080902",
                            "major_name": "软件工程",
                            "subject_req": "物理+化学",
                            "plan_count": 4,
                            "tuition": 6500.0,
                            "duration": "四年",
                            "recommended": True,
                            "recommendation_rank": 2,
                            "selectable": True,
                            "unavailable_reason": "",
                        },
                    ],
                    "advisory_summary": {
                        "affected_major_count": 1,
                        "advisory_count": 1,
                    },
                    "plan_count": 12,
                    "probability": 0.34,
                    "strategy_tier": "冲",
                    "final_rank": 1,
                    "university_code": "1001",
                    "university_name": "中南大学",
                    "major_group": "03",
                },
                {
                    "section_key": "candidate:1001|04",
                    "title": "2. 中南大学 04专业组",
                    "body": (
                        "院校：中南大学 04专业组，院校代码 1001。"
                        "录取概率约 57%，策略分档：稳。"
                        "招生计划数：20。"
                    ),
                    "citations": [
                        {
                            "evidence_id": (
                                "evidence:candidate:1001|04:probability"
                            ),
                            "evidence_type": "DERIVED",
                            "content_sha256": "e" * 64,
                            "label": "中南大学 04专业组录取概率为 0.57。",
                            "source_uri": "",
                            "section_path": "candidate:1001|04:probability",
                            "release_id": "rel_legacy_v1",
                        }
                    ],
                    "history": [
                        {
                            "year": 2024,
                            "min_score": 600,
                            "min_rank": 15000,
                            "total_count": 313685,
                            "mapping_method": "EXACT_CODE",
                            "mapping_confidence": 1.0,
                        }
                    ],
                    "majors": [
                        {
                            "major_code": "080903",
                            "major_name": "网络空间安全",
                            "subject_req": "物理+化学",
                            "plan_count": 12,
                            "selectable": True,
                            "unavailable_reason": "",
                        }
                    ],
                    "plan_count": 20,
                    "probability": 0.57,
                    "strategy_tier": "稳",
                    "final_rank": 2,
                    "university_code": "1001",
                    "university_name": "中南大学",
                    "major_group": "04",
                },
                {
                    "section_key": "candidate:2001|01",
                    "title": "3. 湖南大学 01专业组",
                    "body": (
                        "院校：湖南大学 01专业组，院校代码 2001。"
                        "录取概率约 86%，策略分档：保。"
                        "招生计划数：30。"
                    ),
                    "history": [],
                    "majors": [
                        {
                            "major_code": "050101",
                            "major_name": "汉语言文学",
                            "subject_req": "不限",
                            "plan_count": 30,
                            "selectable": True,
                            "unavailable_reason": "",
                        }
                    ],
                    "plan_count": 30,
                    "probability": 0.86,
                    "strategy_tier": "保",
                    "final_rank": 3,
                    "university_code": "2001",
                    "university_name": "湖南大学",
                    "major_group": "01",
                },
            ]
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    source_package_sha256, evidence_package_sha256,
                    verification_report_sha256
                )
                VALUES (
                    %s, %s, 'rel_legacy_v1', %s, 'V1_FORMAL', %s,
                    '[]'::jsonb, '[]'::jsonb, %s, %s, %s
                )
                """,
                (
                    result_version,
                    run_id,
                    profile_version,
                    Jsonb(
                        {
                            "report": {
                                "sections": sections,
                                "unverified_facts": [],
                                "disclaimer": "本报告仅供决策参考。",
                                "no_admission_guarantee": "不保证录取。",
                            },
                            "risk_notice": "概率为历史估计。",
                            "disclaimer": "本报告仅供决策参考。",
                            "no_admission_guarantee": "不保证录取。",
                        }
                    ),
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result_state_event (
                    result_version, status, reason
                )
                VALUES (%s, 'ACTIVE', NULL)
                """,
                (result_version,),
            )
            await conn.execute(
                """
                UPDATE run
                SET state = 'SUCCEEDED',
                    stage = 'FORMAL_READY',
                    confirmed_profile_version = %s,
                    result_version = %s,
                    result_kind = 'V1_FORMAL',
                    state_version = state_version + 1
                WHERE run_id = %s
                """,
                (profile_version, result_version, run_id),
            )
            artifact = {
                "release_id": "rel_legacy_v1",
                "profile_version": str(profile_version),
                "verifier_version": "evidence-verifier-v1",
                "applicable_as_of": date(2025, 6, 1).isoformat(),
                "algorithm_config_version": "algorithm-config-v1",
                "algorithm_config_sha256": "f" * 64,
                "qualification": {
                    "status": "COMPLETE",
                    "coverage": [
                        {
                            "rule_type": "SUBJECT_REQUIREMENT",
                            "status": "FULL",
                        }
                    ],
                    "groups": [
                        {
                            "group_key": "1001|03",
                            "status": "PASS",
                            "majors": [
                                {
                                    "major_code": "080901",
                                    "status": "PASS",
                                },
                                {
                                    "major_code": "080902",
                                    "status": "PASS",
                                },
                            ],
                            "restrictions": [],
                        },
                        {
                            "group_key": "1001|04",
                            "status": "PASS_PARTIAL",
                            "majors": [
                                {
                                    "major_code": "080903",
                                    "status": "PASS",
                                },
                                {
                                    "major_code": "080904",
                                    "status": "FAIL",
                                },
                            ],
                            "restrictions": ["受限专业：080904"],
                        },
                        {
                            "group_key": "2001|01",
                            "status": "PASS",
                            "majors": [
                                {
                                    "major_code": "050101",
                                    "status": "PASS",
                                }
                            ],
                            "restrictions": [],
                        },
                    ],
                    "conflict_count": 0,
                    "unknown_count": 0,
                },
            }
            await conn.execute(
                """
                INSERT INTO run_formal_gate_artifact (
                    run_id, release_id, confirmed_profile_version,
                    verifier_version, applicable_as_of,
                    algorithm_config_version, algorithm_config_sha256,
                    artifact_sha256, artifact_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    "rel_legacy_v1",
                    profile_version,
                    artifact["verifier_version"],
                    date(2025, 6, 1),
                    artifact["algorithm_config_version"],
                    artifact["algorithm_config_sha256"],
                    formal_gate_artifact_sha256(artifact),
                    Jsonb(artifact),
                ),
            )
        finally:
            await conn.close()
        return result_version

    @staticmethod
    def profile():
        from app.run_lifecycle import StructuredProfileInput

        return StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )


if __name__ == "__main__":
    import unittest

    unittest.main()
