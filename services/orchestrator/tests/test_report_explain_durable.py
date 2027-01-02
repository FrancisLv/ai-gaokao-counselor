"""DURABLE 报告解释图、工具账本与恢复边界测试。"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from dataclasses import dataclass
import json
from unittest.mock import patch
from uuid import uuid4

from langgraph.graph import END, StateGraph
from langgraph.errors import NodeCancelledError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from psycopg.types.json import Jsonb

from app.run_lifecycle import (
    RunLifecycle,
    StructuredProfileInput,
    SubmitRunCommand,
)
from app.run_lifecycle import report_explain_agent as rea
from app.run_lifecycle import report_explain_durable as durable
from app.run_lifecycle.agent_checkpoint import (
    FencedAgentCheckpointSaver,
)
from app.run_lifecycle.agent_execution import (
    AGENT_CHECKPOINT_INCOMPATIBLE,
    AGENT_CHECKPOINT_MISSING,
    AGENT_EXECUTION_FENCED,
    AGENT_GRAPH_REPORT_EXPLANATION,
    AGENT_GRAPH_VERSION_V1,
    AGENT_STATE_SCHEMA_VERSION,
    AgentExecutionError,
    AgentCallInProgress,
    ToolOperationRequest,
    agent_execution_input_payload,
    default_agent_tool_registry,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
)
from run_lifecycle_support import RunLifecyclePostgresTest
import test_run_lifecycle_conversation as conversation_tests
from rag.policy_retrieval import (
    PolicyRetrievalDiagnostics,
    PolicyRetrievalResult,
)


class _CachedReportModel:
    """模拟 LLM Gateway 按 logical call 重放同一已结算结果。"""

    def __init__(self) -> None:
        self.plan_requests = []
        self.answer_requests = []
        self.provider_plan_calls = set()
        self.provider_answer_calls = set()

    async def plan(self, request):
        self.plan_requests.append(request)
        key = (
            request.agent_execution_id,
            request.round_no,
        )
        self.provider_plan_calls.add(key)
        if request.round_no > 1:
            return rea.ReportToolPlan(
                action="READY_TO_ANSWER"
            )
        return rea.ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(
                rea.ReportToolCall(
                    name="get_report_overview",
                    arguments={"focus": "RISK"},
                ),
            ),
        )

    async def answer(self, request):
        self.answer_requests.append(request)
        key = request.agent_execution_id
        self.provider_answer_calls.add(key)
        return rea.ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                rea.ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "当前方案共有 "
                        "[[fact:report.total_groups]]，"
                        "主要风险提示为 "
                        "[[fact:report.risk_notice]]。"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )


class _FailingPlanModel:
    def __init__(self, reason: str) -> None:
        self._reason = reason
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        raise rea.ReportExplainUnavailable(self._reason)

    async def answer(self, request):
        self.answer_requests.append(request)
        raise AssertionError("answer must not be called")


class _CandidateReportModel:
    """混合查询只回答报告事实，由运行时独立生成政策块。"""

    def __init__(self) -> None:
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        if request.round_no > 1:
            return rea.ReportToolPlan(
                action="READY_TO_ANSWER"
            )
        return rea.ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(
                rea.ReportToolCall(
                    name="get_candidate_explanation_bundle",
                    arguments={
                        "candidate_ref": "candidate:1001|03",
                    },
                ),
            ),
        )

    async def answer(self, request):
        self.answer_requests.append(request)
        return rea.ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                rea.ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "[[fact:candidate.1001.03.identity]]属于"
                        "[[fact:candidate.1001.03.tier]]。"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )


class _FactOnlyMajorListModel:
    """直接专业列表问题返回已绑定事实的纯 FACT 回答。"""

    def __init__(self) -> None:
        self.plan_requests = []
        self.answer_requests = []

    async def plan(self, request):
        self.plan_requests.append(request)
        if request.round_no > 1:
            return rea.ReportToolPlan(
                action="READY_TO_ANSWER"
            )
        return rea.ReportToolPlan(
            action="CALL_TOOL",
            tool_calls=(
                rea.ReportToolCall(
                    name="get_candidate_explanation_bundle",
                    arguments={
                        "candidate_ref": "candidate:1001|03",
                    },
                ),
            ),
        )

    async def answer(self, request):
        self.answer_requests.append(request)
        return rea.ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                rea.ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "[[fact:candidate.1001.03.identity]]"
                        "包含以下专业："
                        "[[fact:candidate.1001.03.majors]]。"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )


@dataclass(frozen=True, slots=True)
class _SeededDurableRun:
    run_id: object
    session_id: object
    release_id: str
    execution: object
    lease: RunLeaseFence


class _CrashBeforePublishRunLifecycle(RunLifecycle):
    def __init__(self, *args, crash_flag: dict, **kwargs):
        super().__init__(*args, **kwargs)
        self._crash_flag = crash_flag

    async def _agent_checkpoint_committed_hook(
        self,
        run_id,
        execution,
    ) -> None:
        if self._crash_flag["enabled"]:
            self._crash_flag["enabled"] = False
            raise RuntimeError("injected crash before publish")


class _ActionBeforePublishRunLifecycle(
    _CrashBeforePublishRunLifecycle
):
    def __init__(
        self,
        *args,
        action,
        **kwargs,
    ):
        super().__init__(*args, crash_flag={"enabled": True}, **kwargs)
        self._action = action

    async def _agent_checkpoint_committed_hook(
        self,
        run_id,
        execution,
    ) -> None:
        await self._action(run_id, execution)
        await super()._agent_checkpoint_committed_hook(
            run_id,
            execution,
        )


class DurableReportExplanationTests(
    RunLifecyclePostgresTest,
):
    async def _seed_execution(
        self,
        *,
        task_input: dict | None = None,
    ) -> _SeededDurableRun:
        release_id = await self.seed_release()
        session_id = uuid4()
        run_id = uuid4()
        lease = RunLeaseFence("worker-a", 1)
        question = "这份方案有哪些风险？"
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO chat_session (
                    id, user_id, status, created_at, updated_at
                ) VALUES (
                    %s, 'durable-report-test', 'active',
                    NOW(), NOW()
                )
                """,
                (session_id,),
            )
            await conn.execute(
                """
                INSERT INTO run (
                    run_id, session_id, principal_id, task_kind,
                    task_input, state, stage, release_id,
                    lease_owner, lease_epoch, lease_expires_at,
                    active_execution_remaining_ms,
                    active_execution_started_at,
                    agent_execution_mode
                ) VALUES (
                    %s, %s, 'durable-report-test',
                    'EXPLAIN_RESULT', %s, 'RUNNING',
                    'EXPLAINING', %s, %s, %s, %s,
                    120000, %s, 'DURABLE'
                )
                """,
                (
                    run_id,
                    session_id,
                    Jsonb(task_input or {"question": question}),
                    release_id,
                    lease.lease_owner,
                    lease.lease_epoch,
                    datetime.now(timezone.utc)
                    + timedelta(minutes=5),
                    datetime.now(timezone.utc),
                ),
            )
            row = await (
                await conn.execute(
                    """
                    SELECT run_id, session_id, principal_id,
                           task_kind, release_id,
                           parent_result_version,
                           working_profile_version,
                           confirmed_profile_version,
                           data_revision_set_id, task_input,
                           runtime_resolution
                    FROM run
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
            execution, _ = (
                await AgentExecutionRepository()
                .create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=(
                        AGENT_STATE_SCHEMA_VERSION
                    ),
                    input_payload=(
                        agent_execution_input_payload(row)
                    ),
                    lease=lease,
                )
            )
        finally:
            await conn.close()
        return _SeededDurableRun(
            run_id=run_id,
            session_id=session_id,
            release_id=release_id,
            execution=execution,
            lease=lease,
        )

    @staticmethod
    def _parent_payload(release_id: str) -> dict:
        return {
            "report": {
                "sections": [
                    {
                        "section_key": "candidate:1001|03",
                        "title": "1. 中南大学 03专业组",
                        "body": (
                            "院校：中南大学 03专业组。"
                            "录取概率约 34%，策略分档：冲。"
                        ),
                        "citations": [],
                        "university_code": "1001",
                        "school_id": "1001",
                        "university_name": "中南大学",
                        "major_group": "03",
                        "strategy_tier": "冲",
                        "final_rank": 1,
                        "probability": 0.34,
                        "release_id": release_id,
                    },
                ],
                "unverified_facts": ["历史样本仅有合成数据。"],
                "disclaimer": "本报告仅供决策参考。",
                "no_admission_guarantee": "不保证录取。",
            },
            "risk_notice": "概率为历史估计。",
            "disclaimer": "本报告仅供决策参考。",
            "no_admission_guarantee": "不保证录取。",
        }

    async def _explain(
        self,
        seeded: _SeededDurableRun,
        model,
        *,
        question: str = "这份方案有哪些风险？",
        parent_payload: dict | None = None,
        scope: dict | None = None,
        policy_retriever=None,
        effective_mode: str
        | None = rea.REPORT_EXPLANATION_EFFECTIVE_MODE,
        major_catalog=None,
        policy_answer_presenter=None,
    ):
        agent = rea.ReportExplanationAgent(
            model,
            policy_retriever=policy_retriever,
            major_catalog=major_catalog,
            policy_answer_presenter=(
                policy_answer_presenter
            ),
        )
        return await agent.explain_durable(
            dsn=self.dsn,
            execution=seeded.execution,
            lease=seeded.lease,
            result_version=(
                seeded.execution.result_version
            ),
            parent_result_version=uuid4(),
            principal_id="durable-report-test",
            session_id=seeded.session_id,
            run_id=seeded.run_id,
            release_id=seeded.release_id,
            question=question,
            parent_payload=(
                parent_payload
                or self._parent_payload(
                    seeded.release_id
                )
            ),
            scope=scope
            or {
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
            applicable_as_of=date(2025, 6, 1),
            effective_mode=effective_mode,
        )

    async def _submit_explain(
        self,
        lifecycle,
        *,
        suffix: str,
    ):
        await self.seed_release()
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )
        principal_id = f"principal-{suffix}"
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=profile,
                idempotency_key=f"{suffix}-parent",
            )
        )
        parent_result_version = (
            await conversation_tests.ConversationHistoryTests
            .publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        return await lifecycle.SubmitConversationMessage(
            principal_id=principal_id,
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent_result_version,
            message_text="这份方案有哪些风险？",
            idempotency_key=f"{suffix}-explain",
        )

    async def _expire_lease(self, run_id) -> None:
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET lease_expires_at =
                    clock_timestamp() - INTERVAL '1 second'
                WHERE run_id = %s
                """,
                (run_id,),
            )
        finally:
            await conn.close()

    async def test_call_in_progress_propagates_from_prepared_policy_graph(
        self,
    ):
        seeded = await self._seed_execution()
        question = "为什么中南大学 03专业组有哪些资格限制？"
        retriever = conversation_tests.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="FOUND",
                release_id=seeded.release_id,
                evidence=(
                    conversation_tests.policy_evidence(
                        evidence_id="evidence-policy-1",
                        release_id=seeded.release_id,
                        excerpt=(
                            "该专业组按投档成绩择优录取，"
                            "不设专业级差。"
                        ),
                    ),
                ),
                diagnostics=(
                    PolicyRetrievalDiagnostics()
                ),
            )
        )
        model = _FailingPlanModel(
            "CALL_IN_PROGRESS"
        )

        with self.assertRaises(AgentCallInProgress):
            await self._explain(
                seeded,
                model,
                question=question,
                policy_retriever=retriever,
                effective_mode=(
                    rea.MIXED_READONLY_EFFECTIVE_MODE
                ),
            )
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(len(model.plan_requests), 1)

        conn = await self._connect()
        try:
            operation = await (
                await conn.execute(
                    """
                    SELECT node_name, tool_name, status
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                    """,
                    (
                        seeded.execution
                        .agent_execution_id,
                    ),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(operation["node_name"], "prepare")
        self.assertEqual(
            operation["tool_name"],
            "search_bound_policy",
        )
        self.assertEqual(operation["status"], "SUCCEEDED")

    async def test_reconciliation_failure_does_not_retry_model(
        self,
    ):
        seeded = await self._seed_execution()
        model = _FailingPlanModel(
            "RECONCILIATION_REQUIRED"
        )

        result = await self._explain(seeded, model)

        self.assertTrue(result.payload["degraded"])
        self.assertEqual(
            result.payload["degradation_reason"],
            "RECONCILIATION_REQUIRED",
        )
        self.assertEqual(len(model.plan_requests), 1)
        self.assertEqual(len(model.answer_requests), 0)

    async def test_final_checkpoint_skips_plan_tools_and_answer(self):
        seeded = await self._seed_execution()
        model = _CachedReportModel()

        first = await self._explain(seeded, model)
        self.assertEqual(first.payload["status"], "ANSWERED")
        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(len(model.answer_requests), 1)
        self.assertEqual(
            model.plan_requests[0].agent_execution_id,
            str(seeded.execution.agent_execution_id),
        )
        self.assertEqual(
            model.answer_requests[0].agent_execution_id,
            str(seeded.execution.agent_execution_id),
        )

        second = await self._explain(seeded, model)
        self.assertEqual(second.payload, first.payload)
        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(len(model.answer_requests), 1)

        conn = await self._connect()
        try:
            operation = await (
                await conn.execute(
                    """
                    SELECT tool_name, status, attempt_count
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                    """,
                    (seeded.execution.agent_execution_id,),
                )
            ).fetchone()
            checkpoint = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM checkpoints
                    WHERE thread_id = %s
                    """,
                    (
                        seeded.execution
                        .checkpoint_thread_id,
                    ),
                )
            ).fetchone()
            duration_events = await (
                await conn.execute(
                    """
                    SELECT payload
                    FROM run_event
                    WHERE run_id = %s
                      AND event_type = 'PROGRESS'
                      AND payload->>'kind' =
                          'agent_node_duration_samples'
                    """,
                    (seeded.run_id,),
                )
            ).fetchall()
        finally:
            await conn.close()
        self.assertEqual(operation["status"], "SUCCEEDED")
        self.assertEqual(operation["attempt_count"], 1)
        self.assertGreater(checkpoint["count"], 0)
        self.assertEqual(len(duration_events), 1)
        samples = duration_events[0]["payload"]["samples"]
        self.assertEqual(
            [sample["node_name"] for sample in samples],
            [
                "prepare",
                "plan",
                "execute_tools",
                "plan",
                "compose_answer",
                "finalize",
            ],
        )
        self.assertTrue(
            all(
                sample["duration_ms"] >= 0
                and isinstance(sample["completed_at"], str)
                for sample in samples
            )
        )

    async def test_mixed_simple_policy_is_deterministic_and_replays(
        self,
    ):
        seeded = await self._seed_execution()
        retriever = (
            conversation_tests.ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="FOUND",
                    release_id=seeded.release_id,
                    evidence=(
                        conversation_tests.policy_evidence(
                            evidence_id=(
                                "evidence-durable-mixed-policy"
                            ),
                            release_id=seeded.release_id,
                            excerpt="该专业组不设专业级差。",
                        ),
                    ),
                    diagnostics=(
                        PolicyRetrievalDiagnostics()
                    ),
                )
            )
        )
        model = _CandidateReportModel()
        question = (
            "为什么中南大学03专业组属于冲档，"
            "同时有哪些资格限制？"
        )

        first = await self._explain(
            seeded,
            model,
            question=question,
            policy_retriever=retriever,
            effective_mode=(
                rea.MIXED_READONLY_EFFECTIVE_MODE
            ),
        )
        second = await self._explain(
            seeded,
            model,
            question=question,
            policy_retriever=retriever,
            effective_mode=(
                rea.MIXED_READONLY_EFFECTIVE_MODE
            ),
        )

        self.assertEqual(
            first.payload,
            second.payload,
        )
        self.assertFalse(first.payload["degraded"])
        policy_block = next(
            block
            for block in first.payload["blocks"]
            if block["kind"] == "POLICY_EXPLANATION"
        )
        self.assertEqual(
            policy_block["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertEqual(len(model.answer_requests), 0)
        self.assertEqual(len(retriever.queries), 1)

    async def test_direct_major_list_accepts_fact_only_answer(self):
        seeded = await self._seed_execution()
        payload = self._parent_payload(seeded.release_id)
        payload["report"]["sections"][0]["majors"] = [{
            "major_code": "18",
            "major_name": "建筑学",
        }]
        model = _FactOnlyMajorListModel()

        result = await self._explain(
            seeded,
            model,
            question="中南大学 03专业组包含哪些专业？",
            parent_payload=payload,
            effective_mode=(
                rea.REPORT_EXPLANATION_EFFECTIVE_MODE
            ),
        )

        self.assertEqual(result.payload["status"], "ANSWERED")
        self.assertFalse(result.payload["degraded"])
        self.assertEqual(
            result.payload["degradation_reason"],
            "",
        )
        self.assertIn("建筑学", result.payload["answer"])

    async def test_mixed_direct_major_list_requires_summary_answer(self):
        seeded = await self._seed_execution()
        payload = self._parent_payload(seeded.release_id)
        payload["report"]["sections"][0]["majors"] = [{
            "major_code": "18",
            "major_name": "建筑学",
        }]
        model = _FactOnlyMajorListModel()

        result = await self._explain(
            seeded,
            model,
            question=(
                "中南大学 03专业组包含哪些专业，"
                "并说明这些专业的特点是什么？"
            ),
            parent_payload=payload,
            effective_mode=(
                rea.REPORT_EXPLANATION_EFFECTIVE_MODE
            ),
        )

        self.assertTrue(result.payload["degraded"])
        self.assertEqual(
            result.payload["degradation_reason"],
            "MODEL_SUMMARY_REQUIRED",
        )

    async def test_mixed_complex_policy_answers_only_policy_part(
        self,
    ):
        from app.run_lifecycle.major_catalog import (
            MajorCatalogSnapshot,
            StaticMajorCatalog,
        )
        from app.run_lifecycle.policy_answer_presenter import (
            PolicyAnswerPresenter,
        )

        seeded = await self._seed_execution()
        retriever = (
            conversation_tests.ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="FOUND",
                    release_id=seeded.release_id,
                    evidence=(
                        conversation_tests.policy_evidence(
                            evidence_id=(
                                "evidence-durable-complex-background"
                            ),
                            release_id=seeded.release_id,
                            excerpt=(
                                "北京工业大学北京-都柏林国际学院"
                                "是教育部批准的中外合作办学机构。"
                            ),
                        ),
                        conversation_tests.policy_evidence(
                            evidence_id=(
                                "evidence-durable-complex-policy"
                            ),
                            release_id=seeded.release_id,
                            excerpt=(
                                "色盲考生限报；英语专业只招收"
                                "英语考生，其它专业不限考生语种。"
                            ),
                        ),
                    ),
                    diagnostics=(
                        PolicyRetrievalDiagnostics()
                    ),
                )
            )
        )

        class PolicyOnlyModel:
            def __init__(self):
                self.plan_requests = []
                self.answer_requests = []

            async def plan(self, request):
                self.plan_requests.append(request)
                if len(self.plan_requests) == 1:
                    return rea.ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            rea.ReportToolCall(
                                name=(
                                    "get_candidate_explanation_bundle"
                                ),
                                arguments={
                                    "candidate_ref": (
                                        "candidate:1001|03"
                                    ),
                                },
                            ),
                        ),
                    )
                return rea.ReportToolPlan(
                    action="READY_TO_ANSWER"
                )

            async def answer(self, request):
                self.answer_requests.append(request)
                return rea.ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        rea.ReportAnswerBlockDraft(
                            kind="FACT",
                            text=(
                                "[[fact:policy.evidence."
                                "evidence-durable-complex-policy"
                                ".source]]"
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                )

        model = PolicyOnlyModel()

        class TrackingPresenter(PolicyAnswerPresenter):
            def __init__(self):
                self.answer_calls = 0
                self.contexts = []

            async def answer(self, *args, **kwargs):
                self.answer_calls += 1
                self.contexts.append(kwargs["context"])
                return await super().answer(*args, **kwargs)

        presenter = TrackingPresenter()
        outcome = await self._explain(
            seeded,
            model,
            question=(
                "为什么中南大学03专业组属于冲档？"
                "顺便说说招生章程里外语单科和色觉限制"
                "分别有什么要求？"
            ),
            policy_retriever=retriever,
            effective_mode=(
                rea.MIXED_READONLY_EFFECTIVE_MODE
            ),
            major_catalog=StaticMajorCatalog((
                MajorCatalogSnapshot(
                    catalog_version=(
                        "cn-undergraduate-2025-full-v1"
                    ),
                    application_year=2025,
                    major_names=(
                        "英语",
                        "视觉传达设计",
                    ),
                ),
            )),
            policy_answer_presenter=presenter,
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertFalse(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["policy_answer_routing"][
                "answer_mode"
            ],
            "LLM_ASSISTED",
        )
        self.assertEqual(len(model.answer_requests), 1)
        self.assertEqual(presenter.answer_calls, 1)
        self.assertEqual(
            presenter.contexts[0].major_catalog.catalog_version,
            "cn-undergraduate-2025-full-v1",
        )
        self.assertIn(
            "policy.evidence.evidence-durable-complex-policy",
            model.answer_requests[0].facts_json,
        )
        self.assertNotIn(
            "candidate.1001.03",
            model.answer_requests[0].facts_json,
        )
        self.assertNotIn(
            "evidence-durable-complex-background",
            model.answer_requests[0].facts_json,
        )
        self.assertIn("策略分档", outcome.payload["answer"])
        self.assertIn("色盲", outcome.payload["answer"])
        self.assertIn(
            "REPORT_EXPLANATION",
            [block["kind"] for block in outcome.payload["blocks"]],
        )
        self.assertIn(
            "POLICY_EXPLANATION",
            [block["kind"] for block in outcome.payload["blocks"]],
        )

    async def test_crash_after_tool_commit_reuses_terminal_operation(
        self,
    ):
        seeded = await self._seed_execution()
        model = _CachedReportModel()
        original = durable.encode_tool_trace
        calls = 0

        def crash_once(trace):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise asyncio.CancelledError()
            return original(trace)

        with patch.object(
            durable,
            "encode_tool_trace",
            side_effect=crash_once,
        ):
            with self.assertRaises(NodeCancelledError):
                await self._explain(seeded, model)

        result = await self._explain(seeded, model)
        self.assertEqual(result.payload["status"], "ANSWERED")
        self.assertEqual(len(model.plan_requests), 2)
        self.assertEqual(
            sum(
                request.round_no == 1
                for request in model.plan_requests
            ),
            1,
        )
        self.assertEqual(len(model.provider_plan_calls), 2)
        self.assertEqual(len(model.answer_requests), 1)

        conn = await self._connect()
        try:
            operations = await (
                await conn.execute(
                    """
                    SELECT status, attempt_count
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                    """,
                    (seeded.execution.agent_execution_id,),
                )
            ).fetchall()
        finally:
            await conn.close()
        self.assertEqual(len(operations), 1)
        self.assertEqual(operations[0]["status"], "SUCCEEDED")
        self.assertEqual(operations[0]["attempt_count"], 1)

    async def test_crash_after_plan_model_reuses_logical_call_id(self):
        seeded = await self._seed_execution()
        model = _CachedReportModel()
        original = rea._validate_plan
        calls = 0

        def crash_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise asyncio.CancelledError()
            return original(*args, **kwargs)

        with patch.object(
            rea,
            "_validate_plan",
            side_effect=crash_once,
        ):
            with self.assertRaises(NodeCancelledError):
                await self._explain(seeded, model)

        await self._explain(seeded, model)
        self.assertEqual(len(model.plan_requests), 3)
        self.assertEqual(
            {
                (
                    request.agent_execution_id,
                    request.round_no,
                )
                for request in model.plan_requests
            },
            {
                (
                    str(
                        seeded.execution
                        .agent_execution_id
                    ),
                    1,
                ),
                (
                    str(
                        seeded.execution
                        .agent_execution_id
                    ),
                    2,
                ),
            },
        )
        self.assertEqual(len(model.provider_plan_calls), 2)
        self.assertEqual(len(model.provider_answer_calls), 1)

    async def test_old_lease_cancel_and_release_are_fenced(self):
        seeded = await self._seed_execution()
        model = _CachedReportModel()
        await self._explain(seeded, model)

        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET lease_epoch = lease_epoch + 1,
                    lease_owner = 'worker-b'
                WHERE run_id = %s
                """,
                (seeded.run_id,),
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as stale:
            await self._explain(seeded, model)
        self.assertEqual(
            stale.exception.reason,
            AGENT_EXECUTION_FENCED,
        )

        released = await self._seed_execution()
        released_model = _CachedReportModel()
        await self._explain(released, released_model)
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET status = 'REVOKED', revoked_at = NOW()
                WHERE release_id = %s
                """,
                (released.release_id,),
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as revoked:
            await self._explain(released, released_model)
        self.assertEqual(
            revoked.exception.reason,
            "RELEASE_REVOKED",
        )

    async def test_durable_graph_emits_node_and_tool_spans(self):
        seeded = await self._seed_execution()
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("durable-report-test")
        self.addCleanup(provider.shutdown)

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            await self._explain(
                seeded,
                _CachedReportModel(),
            )

        spans = exporter.get_finished_spans()
        node_spans = [
            span
            for span in spans
            if span.name == "agent.node"
        ]
        tool_spans = [
            span
            for span in spans
            if span.name == "agent.tool"
        ]
        self.assertEqual(len(tool_spans), 1)
        self.assertEqual(
            tool_spans[0].attributes["tool_name"],
            "get_report_overview",
        )
        self.assertEqual(
            tool_spans[0].attributes["tool_status"],
            "SUCCEEDED",
        )
        self.assertEqual(
            set(
                span.attributes["node_name"]
                for span in node_spans
            ),
            {
                "prepare",
                "plan",
                "execute_tools",
                "compose_answer",
                "finalize",
            },
        )
        self.assertTrue(
            all(
                span.attributes["graph_name"]
                == AGENT_GRAPH_REPORT_EXPLANATION
                for span in node_spans
            )
        )
        self.assertTrue(
            all(not span.events for span in spans)
        )

    async def test_service_uses_durable_mode_and_one_result_version(
        self,
    ):
        await self.seed_release()
        model = _CachedReportModel()
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="durable-explanation-worker",
            report_explanation_model=model,
        )
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-durable-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=profile,
                idempotency_key="durable-parent",
            )
        )
        parent_result_version = (
            await conversation_tests.ConversationHistoryTests
            .publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = (
            await lifecycle.SubmitConversationMessage(
                principal_id="principal-durable-explain",
                session_id=parent.session_id,
                profile=profile,
                parent_result_version=(
                    parent_result_version
                ),
                message_text="这份方案有哪些风险？",
                idempotency_key="durable-explain",
            )
        )

        await lifecycle.run_due_work_once()

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.agent_execution_mode,
                           execution.status AS execution_status,
                           execution.result_version
                               AS execution_result_version,
                           result.result_version
                               AS published_result_version
                    FROM run
                    JOIN run_agent_execution execution
                      ON execution.run_id = run.run_id
                    JOIN run_result result
                      ON result.run_id = run.run_id
                    WHERE run.run_id = %s
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(
            row["agent_execution_mode"],
            "DURABLE",
        )
        self.assertEqual(
            row["execution_status"],
            "COMPLETED",
        )
        self.assertEqual(
            row["execution_result_version"],
            row["published_result_version"],
        )
        model_calls = (
            len(model.plan_requests),
            len(model.answer_requests),
        )
        await lifecycle.run_due_work_once()
        self.assertEqual(
            (
                len(model.plan_requests),
                len(model.answer_requests),
            ),
            model_calls,
        )

    async def test_final_checkpoint_replays_only_business_publish(
        self,
    ):
        await self.seed_release()
        model = _CachedReportModel()
        crash_flag = {"enabled": True}
        exporter = InMemorySpanExporter()
        tracer_provider = TracerProvider()
        tracer_provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = tracer_provider.get_tracer(
            "durable-recovery-trace"
        )
        self.addCleanup(tracer_provider.shutdown)
        first_worker = _CrashBeforePublishRunLifecycle(
            self.dsn,
            worker_owner="durable-crash-worker",
            lease_duration=timedelta(milliseconds=80),
            report_explanation_model=model,
            crash_flag=crash_flag,
        )
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )
        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            parent = await first_worker.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-replay-explain",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=profile,
                    idempotency_key="replay-parent",
                )
            )
            parent_result_version = (
                await conversation_tests.ConversationHistoryTests
                .publish_candidate_formal(
                    self,
                    parent.run_id,
                    parent.session_id,
                )
            )
            submission = (
                await first_worker.SubmitConversationMessage(
                    principal_id="principal-replay-explain",
                    session_id=parent.session_id,
                    profile=profile,
                    parent_result_version=(
                        parent_result_version
                    ),
                    message_text="这份方案有哪些风险？",
                    idempotency_key="replay-explain",
                )
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "injected crash before publish",
            ):
                await first_worker.run_due_work_once()
            calls_after_checkpoint = (
                len(model.plan_requests),
                len(model.answer_requests),
            )
            await asyncio.sleep(0.12)

            second_worker = RunLifecycle(
                self.dsn,
                worker_owner="durable-publish-worker",
                report_explanation_model=model,
            )
            await second_worker.run_due_work_once()

        self.assertEqual(
            (
                len(model.plan_requests),
                len(model.answer_requests),
            ),
            calls_after_checkpoint,
        )
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.state,
                           execution.status,
                           run.otel_trace_id,
                           run.otel_last_attempt_span_id,
                           COUNT(result.result_version)
                               OVER () AS result_count
                    FROM run
                    JOIN run_agent_execution execution
                      ON execution.run_id = run.run_id
                    JOIN run_result result
                      ON result.run_id = run.run_id
                    WHERE run.run_id = %s
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["state"], "SUCCEEDED")
        self.assertEqual(row["status"], "COMPLETED")
        self.assertEqual(row["result_count"], 1)
        trace_id = int(row["otel_trace_id"], 16)
        trace_spans = [
            span
            for span in exporter.get_finished_spans()
            if span.context.trace_id == trace_id
        ]
        process_spans = [
            span
            for span in trace_spans
            if span.name == "run.process"
        ]
        recovery_spans = [
            span
            for span in trace_spans
            if span.name == "run.recover"
        ]
        self.assertEqual(len(process_spans), 2)
        self.assertEqual(len(recovery_spans), 1)
        self.assertEqual(
            len(
                [
                    span
                    for span in trace_spans
                    if span.name == "run.publish"
                ]
            ),
            1,
        )
        self.assertEqual(
            recovery_spans[0].links[0].context.span_id,
            process_spans[0].context.span_id,
        )
        self.assertEqual(
            process_spans[1].parent.span_id,
            recovery_spans[0].context.span_id,
        )
        self.assertEqual(
            row["otel_last_attempt_span_id"],
            f"{process_spans[1].context.span_id:016x}",
        )

        conn = await self._connect()
        try:
            await first_worker._record_run_attempt_span(
                conn,
                {
                    "run_id": submission.run_id,
                    "lease_epoch": 1,
                },
                "f" * 16,
            )
            stale = await (
                await conn.execute(
                    """
                    SELECT otel_last_attempt_span_id
                    FROM run
                    WHERE run_id = %s
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(
            stale["otel_last_attempt_span_id"],
            row["otel_last_attempt_span_id"],
        )

    async def test_cancel_after_final_checkpoint_does_not_publish(
        self,
    ):
        model = _CachedReportModel()

        async def cancel_run(_run_id, _execution):
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE run
                    SET cancel_requested_at = NOW()
                    WHERE run_id = %s
                    """,
                    (_run_id,),
                )
            finally:
                await conn.close()

        worker = _ActionBeforePublishRunLifecycle(
            self.dsn,
            worker_owner="durable-cancel-worker",
            report_explanation_model=model,
            action=cancel_run,
        )
        submission = await self._submit_explain(
            worker,
            suffix="cancel-after-checkpoint",
        )
        with self.assertRaisesRegex(
            RuntimeError,
            "injected crash before publish",
        ):
            await worker.run_due_work_once()
        await self._expire_lease(submission.run_id)

        await RunLifecycle(
            self.dsn,
            worker_owner="durable-cancel-recovery",
            report_explanation_model=model,
        ).run_due_work_once()

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.state,
                           COUNT(result.result_version)
                               AS result_count
                    FROM run
                    LEFT JOIN run_result result
                      ON result.run_id = run.run_id
                    WHERE run.run_id = %s
                    GROUP BY run.state
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["state"], "CANCELLED")
        self.assertEqual(row["result_count"], 0)

    async def test_release_revoke_after_final_checkpoint_fails_publish(
        self,
    ):
        model = _CachedReportModel()

        async def revoke_release(_run_id, _execution):
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release
                    SET status = 'REVOKED',
                        revoked_at = NOW()
                    WHERE release_id = 'rel_legacy_v1'
                    """
                )
            finally:
                await conn.close()

        worker = _ActionBeforePublishRunLifecycle(
            self.dsn,
            worker_owner="durable-revoke-worker",
            report_explanation_model=model,
            action=revoke_release,
        )
        submission = await self._submit_explain(
            worker,
            suffix="revoke-after-checkpoint",
        )
        with self.assertRaisesRegex(
            RuntimeError,
            "injected crash before publish",
        ):
            await worker.run_due_work_once()
        await self._expire_lease(submission.run_id)

        await RunLifecycle(
            self.dsn,
            worker_owner="durable-revoke-recovery",
            report_explanation_model=model,
        ).run_due_work_once()

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.state, run.terminal_reason,
                           COUNT(result.result_version)
                               AS result_count
                    FROM run
                    LEFT JOIN run_result result
                      ON result.run_id = run.run_id
                    WHERE run.run_id = %s
                    GROUP BY run.state, run.terminal_reason
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(
            row["terminal_reason"],
            "RELEASE_REVOKED",
        )
        self.assertEqual(row["result_count"], 0)

    async def test_missing_and_incompatible_checkpoints_fail_closed(
        self,
    ):
        seeded = await self._seed_execution()
        registry = default_agent_tool_registry()
        request = ToolOperationRequest(
            agent_execution_id=(
                seeded.execution.agent_execution_id
            ),
            node_name="execute_tools",
            decision_round=1,
            call_ordinal=0,
            tool=registry.require_executable(
                "get_report_overview"
            ),
            release_id=seeded.release_id,
            arguments={"focus": "GENERAL"},
        )
        repository = AgentExecutionRepository()
        conn = await self._connect()
        try:
            await repository.start_tool_operation(
                conn,
                request=request,
                lease=seeded.lease,
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as missing:
            await self._explain(
                seeded,
                _CachedReportModel(),
            )
        self.assertEqual(
            missing.exception.reason,
            AGENT_CHECKPOINT_MISSING,
        )

        incompatible = await self._seed_execution()
        async with FencedAgentCheckpointSaver.from_execution(
            self.dsn,
            agent_execution_id=(
                incompatible.execution
                .agent_execution_id
            ),
            lease=incompatible.lease,
        ) as saver:
            await saver.setup()

            async def write_old_schema(_state):
                return {
                    "schema_version": "agent-state-v0"
                }

            graph = StateGraph(
                durable._DurableReportState
            )
            graph.add_node(
                "prepare",
                write_old_schema,
            )
            graph.set_entry_point("prepare")
            graph.add_edge("prepare", END)
            await graph.compile(
                checkpointer=saver
            ).ainvoke(
                {},
                {
                    "configurable": {
                        "thread_id": (
                            incompatible.execution
                            .checkpoint_thread_id
                        )
                    }
                },
            )
        with self.assertRaises(
            AgentExecutionError
        ) as schema:
            await self._explain(
                incompatible,
                _CachedReportModel(),
            )
        self.assertEqual(
            schema.exception.reason,
            AGENT_CHECKPOINT_INCOMPATIBLE,
        )
