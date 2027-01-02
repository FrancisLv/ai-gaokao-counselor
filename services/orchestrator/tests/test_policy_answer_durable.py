"""DURABLE 独立政策问答图、工具账本与恢复边界测试。"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from langgraph.errors import NodeCancelledError
from langgraph.graph import END, StateGraph
from psycopg.types.json import Jsonb

from app.run_lifecycle import (
    RunLifecycle,
    StructuredProfileInput,
    SubmitRunCommand,
)
from app.run_lifecycle import policy_answer as pa
from app.run_lifecycle import policy_answer_durable as durable
from app.run_lifecycle import report_explain_agent as rea
from app.run_lifecycle.agent_execution import (
    AGENT_CHECKPOINT_INCOMPATIBLE,
    AGENT_CHECKPOINT_MISSING,
    AGENT_EXECUTION_FENCED,
    AGENT_GRAPH_POLICY_ANSWER,
    AGENT_GRAPH_VERSION_V1,
    AGENT_STATE_SCHEMA_VERSION,
    AgentCallInProgress,
    AgentExecutionError,
    ToolOperationRequest,
    agent_execution_input_payload,
    default_agent_tool_registry,
)
from app.run_lifecycle.agent_checkpoint import (
    FencedAgentCheckpointSaver,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
)
from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_MAJOR_GROUP,
    POLICY_SCOPE_TARGETED_POLICY,
)
from app.run_lifecycle.readonly_inquiry import (
    EFFECTIVE_MODE_POLICY_QA,
    READONLY_INQUIRY_RESOLVER_VERSION,
    READONLY_INQUIRY_SCHEMA_VERSION,
    ReadonlyInquiryResolution,
)
from app.run_lifecycle.report_explain_agent import (
    ReportAnswerBlockDraft,
    ReportAnswerDraft,
    ReportExplainUnavailable,
)
from rag.policy_retrieval import (
    PolicyRetrievalDiagnostics,
    PolicyRetrievalResult,
)
from run_lifecycle_support import RunLifecyclePostgresTest
import test_run_lifecycle_conversation as conversation_tests


class _CachedPolicyAnswerModel:
    def __init__(self) -> None:
        self.answer_requests = []
        self.provider_answer_calls = set()

    async def plan(self, request):
        raise AssertionError("policy answer must not call planner")

    async def answer(self, request):
        self.answer_requests.append(request)
        self.provider_answer_calls.add(
            request.agent_execution_id
        )
        return ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="FACT",
                    text=(
                        "[[fact:policy.evidence."
                        "evidence-policy-1.source]]"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )


class _DigitRetryPolicyAnswerModel(_CachedPolicyAnswerModel):
    async def answer(self, request):
        self.answer_requests.append(request)
        if request.answer_attempt == 1:
            return ReportAnswerDraft(
                status="ANSWERED",
                blocks=(
                    ReportAnswerBlockDraft(
                        kind="SUMMARY",
                        text="外语单科成绩不得低于110分。",
                    ),
                ),
                limitations=(),
                suggested_followups=(),
            )
        return ReportAnswerDraft(
            status="ANSWERED",
            blocks=(
                ReportAnswerBlockDraft(
                    kind="SUMMARY",
                    text=(
                        "[[fact:policy.evidence."
                        "evidence-policy-1.source]]"
                    ),
                ),
            ),
            limitations=(),
            suggested_followups=(),
        )


class _FailingPolicyAnswerModel:
    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.answer_requests = []

    async def plan(self, request):
        raise AssertionError("policy answer must not call planner")

    async def answer(self, request):
        self.answer_requests.append(request)
        raise ReportExplainUnavailable(self.reason)


class _NoModel:
    async def plan(self, request):
        raise AssertionError("model must not be called")

    async def answer(self, request):
        raise AssertionError("model must not be called")


@dataclass(frozen=True, slots=True)
class _SeededPolicyRun:
    run_id: object
    session_id: object
    release_id: str
    execution: object
    lease: RunLeaseFence
    resolution: ReadonlyInquiryResolution
    query_text: str


class _CrashBeforePolicyPublishLifecycle(RunLifecycle):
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
            raise RuntimeError(
                "injected policy crash before publish"
            )


class DurablePolicyAnswerTests(
    RunLifecyclePostgresTest,
):
    _QUERY = "中南大学 03 专业组有哪些录取限制？"

    async def _seed_policy_execution(
        self,
        *,
        release_id: str | None = None,
        resolution: ReadonlyInquiryResolution | None = None,
        query_text: str | None = None,
    ) -> _SeededPolicyRun:
        value_release = release_id or await self.seed_release()
        session_id = uuid4()
        run_id = uuid4()
        lease = RunLeaseFence("policy-worker-a", 1)
        resolution = resolution or self._resolution()
        query = query_text or self._QUERY
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO chat_session (
                    id, user_id, status, created_at, updated_at
                ) VALUES (
                    %s, 'durable-policy-test', 'active',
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
                    runtime_resolution, lease_owner,
                    lease_epoch, lease_expires_at,
                    active_execution_remaining_ms,
                    active_execution_started_at,
                    agent_execution_mode
                ) VALUES (
                    %s, %s, 'durable-policy-test',
                    'POLICY_QA', %s, 'RUNNING', 'RETRIEVING',
                    %s, %s, %s, %s, %s,
                    120000, %s, 'DURABLE'
                )
                """,
                (
                    run_id,
                    session_id,
                    Jsonb({"query_text": query}),
                    value_release,
                    Jsonb(resolution.as_dict()),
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
                    graph_name=AGENT_GRAPH_POLICY_ANSWER,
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
        return _SeededPolicyRun(
            run_id=run_id,
            session_id=session_id,
            release_id=value_release,
            execution=execution,
            lease=lease,
            resolution=resolution,
            query_text=query,
        )

    @staticmethod
    def _resolution() -> ReadonlyInquiryResolution:
        return ReadonlyInquiryResolution(
            schema_version=READONLY_INQUIRY_SCHEMA_VERSION,
            resolver_version=READONLY_INQUIRY_RESOLVER_VERSION,
            effective_mode=EFFECTIVE_MODE_POLICY_QA,
            policy_required=True,
            personal_eligibility_requested=False,
            modification_requested=False,
            parent_result_version="",
            resolved_candidate_ref="",
            resolved_school_id="1001",
            scope={
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
            },
            clarification=None,
            handoff_kind="",
            eligibility_guidance=False,
            authorized_tools=(
                "search_bound_policy",
                "get_evidence_detail",
            ),
            decision_source="DETERMINISTIC",
            policy_scope_kind=POLICY_SCOPE_TARGETED_POLICY,
        )

    def _found_retriever(
        self,
        release_id: str,
    ):
        return conversation_tests.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=(
                    conversation_tests.policy_evidence(
                        evidence_id="evidence-policy-1",
                        release_id=release_id,
                        excerpt=(
                            "该专业组按投档成绩择优录取，"
                            "不设专业级差。"
                        ),
                    ),
                ),
                diagnostics=PolicyRetrievalDiagnostics(),
            )
        )

    async def _answer(
        self,
        seeded: _SeededPolicyRun,
        model,
        retriever,
        *,
        major_catalog=None,
    ):
        return await pa.PolicyAnswerAgent(
            model,
            policy_retriever=retriever,
            major_catalog=major_catalog,
        ).answer_durable(
            dsn=self.dsn,
            execution=seeded.execution,
            lease=seeded.lease,
            result_version=(
                seeded.execution.result_version
            ),
            run_id=seeded.run_id,
            principal_id="durable-policy-test",
            session_id=seeded.session_id,
            release_id=seeded.release_id,
            query_text=seeded.query_text,
            resolution=seeded.resolution,
            school_name="中南大学",
            applicable_as_of=date(2025, 6, 1),
        )

    async def _submit_policy(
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
            message_text="为什么中南大学03专业组有这些资格限制？",
            idempotency_key=f"{suffix}-policy",
        )

    async def test_direct_single_fact_answer_skips_model_and_replays(self):
        resolution = replace(
            self._resolution(),
            resolved_major_group="03",
            policy_scope_kind=POLICY_SCOPE_MAJOR_GROUP,
            deterministic_policy_scope=POLICY_SCOPE_MAJOR_GROUP,
            policy_scope_decision_source="DETERMINISTIC",
        )
        seeded = await self._seed_policy_execution(
            resolution=resolution,
            query_text="中南大学03专业组有哪些资格限制？",
        )
        retriever = self._found_retriever(seeded.release_id)
        first = await self._answer(
            seeded,
            _NoModel(),
            retriever,
        )
        second = await self._answer(
            seeded,
            _NoModel(),
            retriever,
        )

        self.assertEqual(first.payload["status"], "ANSWERED")
        self.assertEqual(
            first.payload["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertFalse(first.payload["degraded"])
        self.assertEqual(second.payload, first.payload)
        self.assertEqual(len(retriever.queries), 1)

    async def test_direct_answer_matches_the_ordinary_path(self):
        resolution = replace(
            self._resolution(),
            resolved_major_group="03",
            deterministic_policy_scope=POLICY_SCOPE_MAJOR_GROUP,
            policy_scope_kind=POLICY_SCOPE_MAJOR_GROUP,
            policy_scope_decision_source="DETERMINISTIC",
        )
        seeded = await self._seed_policy_execution(
            resolution=resolution,
            query_text="中南大学03专业组有哪些资格限制？",
        )
        durable = await self._answer(
            seeded,
            _NoModel(),
            self._found_retriever(seeded.release_id),
        )
        ordinary = await pa.PolicyAnswerAgent(
            _NoModel(),
            policy_retriever=self._found_retriever(
                seeded.release_id
            ),
        ).answer(
            result_version=seeded.execution.result_version,
            run_id=seeded.run_id,
            principal_id="durable-policy-test",
            session_id=seeded.session_id,
            release_id=seeded.release_id,
            query_text=seeded.query_text,
            resolution=resolution,
            school_name="中南大学",
            applicable_as_of=date(2025, 6, 1),
        )

        for field in (
            "status",
            "answer_mode",
            "degraded",
            "degradation_reason",
            "answer",
            "blocks",
            "citations",
            "fact_refs",
            "candidate_refs",
            "limitations",
        ):
            self.assertEqual(
                durable.payload[field],
                ordinary.payload[field],
                field,
            )

    async def test_fallback_matches_ordinary_path_and_keeps_stop_reason(
        self,
    ):
        resolution = replace(
            self._resolution(),
            resolved_major_group="03",
            deterministic_policy_scope=POLICY_SCOPE_MAJOR_GROUP,
            policy_scope_kind=POLICY_SCOPE_MAJOR_GROUP,
            policy_scope_decision_source="DETERMINISTIC",
        )
        seeded = await self._seed_policy_execution(
            resolution=resolution,
            query_text="请解释中南大学03专业组有哪些资格限制？",
        )
        durable = await self._answer(
            seeded,
            _FailingPolicyAnswerModel("MODEL_CALLS_DISABLED"),
            self._found_retriever(seeded.release_id),
        )
        ordinary = await pa.PolicyAnswerAgent(
            _FailingPolicyAnswerModel("MODEL_CALLS_DISABLED"),
            policy_retriever=self._found_retriever(
                seeded.release_id
            ),
        ).answer(
            result_version=seeded.execution.result_version,
            run_id=seeded.run_id,
            principal_id="durable-policy-test",
            session_id=seeded.session_id,
            release_id=seeded.release_id,
            query_text=seeded.query_text,
            resolution=resolution,
            school_name="中南大学",
            applicable_as_of=date(2025, 6, 1),
        )

        self.assertEqual(
            durable.payload["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertTrue(durable.payload["degraded"])
        self.assertEqual(
            durable.payload["degradation_reason"],
            "MODEL_CALLS_DISABLED",
        )
        for field in (
            "status",
            "answer_mode",
            "degraded",
            "degradation_reason",
            "answer",
            "blocks",
            "citations",
            "fact_refs",
            "candidate_refs",
            "limitations",
        ):
            self.assertEqual(
                durable.payload[field],
                ordinary.payload[field],
                field,
            )

    async def test_final_checkpoint_skips_search_and_model(self):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        model = _CachedPolicyAnswerModel()

        first = await self._answer(
            seeded,
            model,
            retriever,
        )
        self.assertEqual(first.payload["status"], "ANSWERED")
        self.assertEqual(
            first.payload["answer_mode"],
            "LLM_ASSISTED",
            first.payload,
        )
        self.assertFalse(first.payload["degraded"])
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(len(model.answer_requests), 1)
        self.assertEqual(
            model.answer_requests[
                0
            ].agent_execution_id,
            str(seeded.execution.agent_execution_id),
        )
        second = await self._answer(
            seeded,
            model,
            retriever,
        )
        self.assertEqual(second.payload, first.payload)
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(len(model.answer_requests), 1)
        conn = await self._connect()
        try:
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
        self.assertEqual(len(duration_events), 1)
        self.assertEqual(
            [
                sample["node_name"]
                for sample in duration_events[0]["payload"]["samples"]
            ],
            [
                "prepare",
                "compose_answer",
                "finalize",
            ],
        )

    async def test_missing_major_catalog_falls_back_before_model_call(
        self,
    ):
        from app.run_lifecycle.major_catalog import StaticMajorCatalog

        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(seeded.release_id)
        model = _CachedPolicyAnswerModel()

        outcome = await self._answer(
            seeded,
            model,
            retriever,
            major_catalog=StaticMajorCatalog(()),
        )

        self.assertEqual(
            outcome.payload["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertTrue(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["degradation_reason"],
            "MAJOR_CATALOG_UNAVAILABLE",
        )
        self.assertEqual(model.answer_requests, [])

    async def test_digit_violation_retries_once_without_degrading(self):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        model = _DigitRetryPolicyAnswerModel()

        outcome = await self._answer(
            seeded,
            model,
            retriever,
        )

        self.assertEqual(outcome.payload["status"], "ANSWERED")
        self.assertEqual(
            outcome.payload["answer_mode"],
            "LLM_ASSISTED",
        )
        self.assertFalse(
            outcome.payload["degraded"],
            outcome.payload,
        )
        self.assertEqual(
            len(model.answer_requests),
            2,
        )
        self.assertEqual(
            [
                request.answer_attempt
                for request in model.answer_requests
            ],
            [1, 2],
        )
        self.assertIn(
            "[[fact:<fact_id>]]",
            model.answer_requests[
                1
            ].answer_retry_feedback,
        )

    async def test_crash_after_search_commit_reuses_operation(
        self,
    ):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        model = _CachedPolicyAnswerModel()
        original = durable._json_object
        calls = 0

        def crash_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise asyncio.CancelledError()
            return original(*args, **kwargs)

        with patch.object(
            durable,
            "_json_object",
            side_effect=crash_once,
        ):
            with self.assertRaises(NodeCancelledError):
                await self._answer(
                    seeded,
                    model,
                    retriever,
                )

        result = await self._answer(
            seeded,
            model,
            retriever,
        )
        self.assertEqual(result.payload["status"], "ANSWERED")
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(len(model.answer_requests), 1)

    async def test_crash_after_model_reuses_logical_answer(self):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        model = _CachedPolicyAnswerModel()
        original = rea._render_model_answer
        calls = 0

        def crash_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise asyncio.CancelledError()
            return original(*args, **kwargs)

        with patch.object(
            rea,
            "_render_model_answer",
            side_effect=crash_once,
        ):
            with self.assertRaises(NodeCancelledError):
                await self._answer(
                    seeded,
                    model,
                    retriever,
                )

        await self._answer(seeded, model, retriever)
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(len(model.answer_requests), 2)
        self.assertEqual(
            len(model.provider_answer_calls),
            1,
        )

    async def test_no_evidence_never_calls_model_or_retries_search(
        self,
    ):
        seeded = await self._seed_policy_execution()
        retriever = conversation_tests.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=seeded.release_id,
                evidence=(),
                diagnostics=PolicyRetrievalDiagnostics(),
            )
        )

        first = await self._answer(
            seeded,
            _NoModel(),
            retriever,
        )
        second = await self._answer(
            seeded,
            _NoModel(),
            retriever,
        )

        self.assertEqual(
            first.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(
            first.payload["answer_mode"],
            "DETERMINISTIC",
        )
        self.assertEqual(second.payload, first.payload)
        self.assertEqual(len(retriever.queries), 1)

    async def test_unbound_school_evidence_fails_closed_without_model(
        self,
    ):
        seeded = await self._seed_policy_execution()
        retriever = conversation_tests.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="FOUND",
                release_id=seeded.release_id,
                evidence=(
                    conversation_tests.policy_evidence(
                        evidence_id="evidence-cross-school",
                        release_id=seeded.release_id,
                        school_id="9999",
                        excerpt="其他学校规则。",
                    ),
                ),
                diagnostics=PolicyRetrievalDiagnostics(),
            )
        )

        outcome = await self._answer(
            seeded,
            _NoModel(),
            retriever,
        )

        self.assertEqual(
            outcome.payload["status"],
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertIn(
            "不完全匹配",
            outcome.payload["answer"],
        )
        self.assertEqual(len(retriever.queries), 1)

    async def test_call_in_progress_and_reconciliation_are_not_retried(
        self,
    ):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        in_progress = _FailingPolicyAnswerModel(
            "CALL_IN_PROGRESS"
        )
        with self.assertRaises(AgentCallInProgress):
            await self._answer(
                seeded,
                in_progress,
                retriever,
            )

        reconciled_run = await self._seed_policy_execution()
        reconciled_retriever = self._found_retriever(
            reconciled_run.release_id
        )
        reconciliation = _FailingPolicyAnswerModel(
            "RECONCILIATION_REQUIRED"
        )
        outcome = await self._answer(
            reconciled_run,
            reconciliation,
            reconciled_retriever,
        )
        self.assertEqual(
            len(reconciliation.answer_requests),
            1,
        )
        self.assertTrue(outcome.payload["degraded"])
        self.assertEqual(
            outcome.payload["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )

    async def test_stale_lease_and_release_revocation_fail_closed(
        self,
    ):
        seeded = await self._seed_policy_execution()
        retriever = self._found_retriever(
            seeded.release_id
        )
        model = _CachedPolicyAnswerModel()
        await self._answer(seeded, model, retriever)

        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET lease_owner = 'policy-worker-b',
                    lease_epoch = lease_epoch + 1
                WHERE run_id = %s
                """,
                (seeded.run_id,),
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as stale:
            await self._answer(seeded, model, retriever)
        self.assertEqual(
            stale.exception.reason,
            AGENT_EXECUTION_FENCED,
        )

        cancelled = await self._seed_policy_execution(
            release_id=seeded.release_id,
        )
        cancelled_retriever = self._found_retriever(
            cancelled.release_id
        )
        cancelled_model = _CachedPolicyAnswerModel()
        await self._answer(
            cancelled,
            cancelled_model,
            cancelled_retriever,
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET cancel_requested_at = NOW()
                WHERE run_id = %s
                """,
                (cancelled.run_id,),
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as cancelled_error:
            await self._answer(
                cancelled,
                cancelled_model,
                cancelled_retriever,
            )
        self.assertEqual(
            cancelled_error.exception.reason,
            AGENT_EXECUTION_FENCED,
        )

        revoked = await self._seed_policy_execution()
        revoked_retriever = self._found_retriever(
            revoked.release_id
        )
        revoked_model = _CachedPolicyAnswerModel()
        await self._answer(
            revoked,
            revoked_model,
            revoked_retriever,
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET status = 'REVOKED', revoked_at = NOW()
                WHERE release_id = %s
                """,
                (revoked.release_id,),
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as release_error:
            await self._answer(
                revoked,
                revoked_model,
                revoked_retriever,
            )
        self.assertEqual(
            release_error.exception.reason,
            "RELEASE_REVOKED",
        )

    async def test_missing_and_incompatible_checkpoints_fail_closed(
        self,
    ):
        seeded = await self._seed_policy_execution()
        request = ToolOperationRequest(
            agent_execution_id=(
                seeded.execution.agent_execution_id
            ),
            node_name="prepare",
            decision_round=0,
            call_ordinal=0,
            tool=default_agent_tool_registry()
            .require_executable("search_bound_policy"),
            release_id=seeded.release_id,
            arguments={
                "query_text": seeded.query_text,
            },
        )
        conn = await self._connect()
        try:
            await AgentExecutionRepository().start_tool_operation(
                conn,
                request=request,
                lease=seeded.lease,
            )
        finally:
            await conn.close()
        with self.assertRaises(
            AgentExecutionError
        ) as missing:
            await self._answer(
                seeded,
                _CachedPolicyAnswerModel(),
                self._found_retriever(
                    seeded.release_id
                ),
            )
        self.assertEqual(
            missing.exception.reason,
            AGENT_CHECKPOINT_MISSING,
        )

        incompatible = await self._seed_policy_execution()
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
                durable._DurablePolicyAnswerState
            )
            graph.add_node("prepare", write_old_schema)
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
        ) as incompatible_error:
            await self._answer(
                incompatible,
                _CachedPolicyAnswerModel(),
                self._found_retriever(
                    incompatible.release_id
                ),
            )
        self.assertEqual(
            incompatible_error.exception.reason,
            AGENT_CHECKPOINT_INCOMPATIBLE,
        )

    async def test_service_persists_completed_execution_and_replays_publish(
        self,
    ):
        retriever = self._found_retriever("rel_legacy_v1")
        crash_flag = {"enabled": True}
        worker = _CrashBeforePolicyPublishLifecycle(
            self.dsn,
            worker_owner="policy-publish-crash",
            policy_retriever=retriever,
            crash_flag=crash_flag,
        )
        submission = await self._submit_policy(
            worker,
            suffix="policy-replay",
        )
        self.assertEqual(submission.task_kind, "POLICY_QA")
        with self.assertRaisesRegex(
            RuntimeError,
            "injected policy crash before publish",
        ):
            await worker.run_due_work_once()
        queries_after_checkpoint = len(retriever.queries)

        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET lease_expires_at =
                    clock_timestamp() - INTERVAL '1 second'
                WHERE run_id = %s
                """,
                (submission.run_id,),
            )
        finally:
            await conn.close()
        await RunLifecycle(
            self.dsn,
            worker_owner="policy-publish-recovery",
            policy_retriever=retriever,
        ).run_due_work_once()

        self.assertEqual(
            len(retriever.queries),
            queries_after_checkpoint,
        )
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.agent_execution_mode,
                           run.state,
                           execution.status,
                           execution.result_version,
                           result.result_version
                               AS published_version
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
        self.assertEqual(row["state"], "SUCCEEDED")
        self.assertEqual(row["status"], "COMPLETED")
        self.assertEqual(
            row["result_version"],
            row["published_version"],
        )

    async def test_call_in_progress_defers_run_without_degrading(self):
        retriever = self._found_retriever("rel_legacy_v1")
        worker = RunLifecycle(
            self.dsn,
            worker_owner="policy-call-in-progress",
            worker_principal_id="principal-policy-wait",
            policy_retriever=retriever,
            report_explanation_model=(
                _FailingPolicyAnswerModel(
                    "CALL_IN_PROGRESS"
                )
            ),
        )
        submission = await self._submit_policy(
            worker,
            suffix="policy-wait",
        )
        await worker.run_due_work_once()

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run.state, run.lease_owner,
                           run.lease_expires_at,
                           execution.status,
                           COUNT(result.result_version)
                               AS result_count
                    FROM run
                    JOIN run_agent_execution execution
                      ON execution.run_id = run.run_id
                    LEFT JOIN run_result result
                      ON result.run_id = run.run_id
                    WHERE run.run_id = %s
                    GROUP BY run.state, run.lease_owner,
                             run.lease_expires_at,
                             execution.status
                    """,
                    (submission.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["state"], "RUNNING")
        self.assertIsNone(row["lease_owner"])
        self.assertIsNotNone(row["lease_expires_at"])
        self.assertEqual(row["status"], "ACTIVE")
        self.assertEqual(row["result_count"], 0)
        self.assertEqual(len(retriever.queries), 1)
