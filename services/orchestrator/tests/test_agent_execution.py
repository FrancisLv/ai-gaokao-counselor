"""持久化 Agent 执行身份、状态编解码与工具幂等账本测试。"""
from __future__ import annotations

from datetime import datetime, timezone
import unittest
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.run_lifecycle.agent_execution import (
    AGENT_CHECKPOINT_INCOMPATIBLE,
    AGENT_EXECUTION_IDENTITY_MISMATCH,
    AGENT_EXECUTION_MODE_DURABLE,
    AGENT_EXECUTION_STATUS_COMPLETED,
    AGENT_GRAPH_REPORT_EXPLANATION,
    AGENT_GRAPH_VERSION_V1,
    AGENT_STATE_INVALID,
    AGENT_STATE_SCHEMA_VERSION,
    AGENT_TOOL_CANDIDATE_BUNDLE,
    AGENT_TOOL_EVIDENCE_DETAIL,
    AGENT_TOOL_POLICY_SEARCH,
    AGENT_TOOL_REPORT_OVERVIEW,
    TOOL_EFFECT_IDEMPOTENT_WRITE,
    TOOL_EFFECT_NON_IDEMPOTENT_WRITE,
    TOOL_EFFECT_READ_ONLY,
    TOOL_OPERATION_FAILED,
    TOOL_OPERATION_IN_PROGRESS,
    TOOL_OPERATION_PENDING_RECONCILIATION,
    TOOL_OPERATION_REJECTED,
    TOOL_OPERATION_SUCCEEDED,
    TOOL_OPERATION_CONFLICT,
    TOOL_REGISTRATION_INVALID,
    TOOL_RESULT_INVALID,
    AgentExecutionError,
    AgentExecutionRecord,
    AgentToolRegistry,
    ToolDefinition,
    ToolOperationRequest,
    agent_execution_input_sha256,
    agent_execution_input_payload,
    agent_execution_mode_for_task,
    agent_graph_name_for_task,
    checkpoint_thread_id,
    decode_agent_state,
    default_agent_tool_registry,
    encode_agent_state,
    new_agent_execution_identity,
    normalize_tool_result,
    tool_operation_id,
    tool_request_hash,
    validate_agent_execution_identity,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
)
from run_lifecycle_support import RunLifecyclePostgresTest


def _tool(
    *,
    name: str = "test_tool",
    version: str = "v1",
    effect_class: str = TOOL_EFFECT_READ_ONLY,
    max_result_bytes: int = 4096,
) -> ToolDefinition:
    return ToolDefinition(
        tool_name=name,
        tool_version=version,
        effect_class=effect_class,
        result_schema_version="test-result-v1",
        max_result_bytes=max_result_bytes,
    )


class AgentExecutionContractTests(unittest.TestCase):
    def test_agent_state_codec_round_trip_and_reject_non_json(self):
        state = {
            "schema_version": AGENT_STATE_SCHEMA_VERSION,
            "decision_rounds": 1,
            "pending_calls": [
                {
                    "name": AGENT_TOOL_POLICY_SEARCH,
                    "arguments": {
                        "query_text": "测试",
                        "flags": [True, None, 2.5],
                    },
                },
            ],
        }
        encoded = encode_agent_state(state)
        self.assertEqual(
            decode_agent_state(encoded.encode("utf-8")),
            state,
        )

        invalid_states = (
            ("tuple", {"items": ("not", "json")}),
            ("object", {"items": object()}),
            ("integer_key", {1: "not-json"}),
            ("nan", {"value": float("nan")}),
        )
        for name, invalid in invalid_states:
            with self.subTest(name=name):
                with self.assertRaises(AgentExecutionError) as raised:
                    encode_agent_state({
                        "schema_version": (
                            AGENT_STATE_SCHEMA_VERSION
                        ),
                        **invalid,
                    })
                self.assertEqual(
                    raised.exception.reason,
                    AGENT_STATE_INVALID,
                )

        with self.assertRaises(AgentExecutionError) as raised:
            encode_agent_state({
                "schema_version": "agent-state-v999",
                "node": "prepare",
            })
        self.assertEqual(
            raised.exception.reason,
            AGENT_CHECKPOINT_INCOMPATIBLE,
        )
        with self.assertRaises(AgentExecutionError) as raised:
            decode_agent_state("{")
        self.assertEqual(
            raised.exception.reason,
            AGENT_STATE_INVALID,
        )

    def test_execution_identity_is_stable_and_version_checked(self):
        run_id = uuid4()
        execution_id = uuid4()
        result_version = uuid4()
        payload_a = {"run": str(run_id), "items": [1, 2]}
        payload_b = {"items": [1, 2], "run": str(run_id)}
        first = new_agent_execution_identity(
            run_id=run_id,
            graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
            graph_version=AGENT_GRAPH_VERSION_V1,
            state_schema_version=AGENT_STATE_SCHEMA_VERSION,
            input_payload=payload_a,
            result_version=result_version,
            agent_execution_id=execution_id,
        )
        second = new_agent_execution_identity(
            run_id=run_id,
            graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
            graph_version=AGENT_GRAPH_VERSION_V1,
            state_schema_version=AGENT_STATE_SCHEMA_VERSION,
            input_payload=payload_b,
            result_version=result_version,
            agent_execution_id=execution_id,
        )
        self.assertEqual(first, second)
        self.assertEqual(
            first.checkpoint_thread_id,
            checkpoint_thread_id(execution_id),
        )
        self.assertEqual(
            agent_execution_input_sha256(payload_a),
            agent_execution_input_sha256(payload_b),
        )

        now = datetime.now(timezone.utc)
        record = AgentExecutionRecord(
            agent_execution_id=first.agent_execution_id,
            run_id=first.run_id,
            graph_name=first.graph_name,
            graph_version=first.graph_version,
            state_schema_version=(
                first.state_schema_version
            ),
            input_sha256=first.input_sha256,
            result_version=first.result_version,
            checkpoint_thread_id=(
                first.checkpoint_thread_id
            ),
            status="ACTIVE",
            result_sha256=None,
            terminal_reason=None,
            resume_count=0,
            last_resumed_at=None,
            created_at=now,
            completed_at=None,
            updated_at=now,
        )
        validate_agent_execution_identity(
            record,
            graph_name=first.graph_name,
            graph_version=first.graph_version,
            state_schema_version=first.state_schema_version,
            input_sha256=first.input_sha256,
            result_version=first.result_version,
        )
        with self.assertRaises(AgentExecutionError) as raised:
            validate_agent_execution_identity(
                record,
                graph_version="v2",
            )
        self.assertEqual(
            raised.exception.reason,
            AGENT_CHECKPOINT_INCOMPATIBLE,
        )
        with self.assertRaises(AgentExecutionError) as raised:
            validate_agent_execution_identity(
                record,
                input_sha256="f" * 64,
            )
        self.assertEqual(
            raised.exception.reason,
            AGENT_EXECUTION_IDENTITY_MISMATCH,
        )
        self.assertEqual(
            agent_execution_mode_for_task("POLICY_QA"),
            AGENT_EXECUTION_MODE_DURABLE,
        )
        self.assertEqual(
            agent_execution_mode_for_task("EXPLAIN_RESULT"),
            AGENT_EXECUTION_MODE_DURABLE,
        )
        self.assertIsNone(
            agent_execution_mode_for_task("GENERATE_PLAN")
        )

    def test_task_graph_mapping_and_durable_input_identity(self):
        self.assertEqual(
            agent_graph_name_for_task("POLICY_QA"),
            "policy_answer_agent",
        )
        self.assertEqual(
            agent_graph_name_for_task("EXPLAIN_RESULT"),
            "report_explanation_agent",
        )
        with self.assertRaises(AgentExecutionError) as raised:
            agent_graph_name_for_task("GENERATE_PLAN")
        self.assertEqual(
            raised.exception.reason,
            "AGENT_EXECUTION_MODE_INVALID",
        )

        row = {
            "run_id": uuid4(),
            "session_id": uuid4(),
            "principal_id": "principal-a",
            "task_kind": "POLICY_QA",
            "release_id": "rel-v1",
            "parent_result_version": None,
            "working_profile_version": None,
            "confirmed_profile_version": None,
            "data_revision_set_id": "",
            "task_input": {
                "query_text": "章程要求",
                "school_ids": ["30"],
            },
            "runtime_resolution": {
                "effective_mode": "POLICY_QA",
                "scope": {"application_year": 2025},
            },
        }
        payload = agent_execution_input_payload(row)
        first_hash = agent_execution_input_sha256(payload)
        row_changed = {
            **row,
            "task_input": {
                "query_text": "已改变",
                "school_ids": ["30"],
            },
        }
        self.assertNotEqual(
            first_hash,
            agent_execution_input_sha256(
                agent_execution_input_payload(
                    row_changed
                )
            ),
        )

    def test_tool_operation_identity_request_hash_and_conflict_shape(self):
        execution_id = uuid4()
        tool = _tool()
        same = tool_operation_id(
            execution_id,
            "execute_tools",
            2,
            1,
        )
        self.assertEqual(len(same), 64)
        self.assertEqual(
            same,
            tool_operation_id(
                execution_id,
                "execute_tools",
                2,
                1,
            ),
        )
        self.assertNotEqual(
            same,
            tool_operation_id(
                execution_id,
                "compose_answer",
                2,
                1,
            ),
        )
        self.assertNotEqual(
            same,
            tool_operation_id(
                execution_id,
                "execute_tools",
                3,
                1,
            ),
        )

        first = tool_request_hash(
            agent_execution_id=execution_id,
            node_name="execute_tools",
            decision_round=2,
            call_ordinal=1,
            tool=tool,
            release_id="rel_v1",
            arguments={"b": 2, "a": [1, 2]},
        )
        reordered = tool_request_hash(
            agent_execution_id=execution_id,
            node_name="execute_tools",
            decision_round=2,
            call_ordinal=1,
            tool=tool,
            release_id="rel_v1",
            arguments={"a": [1, 2], "b": 2},
        )
        changed = tool_request_hash(
            agent_execution_id=execution_id,
            node_name="execute_tools",
            decision_round=2,
            call_ordinal=1,
            tool=tool,
            release_id="rel_v1",
            arguments={"a": [1, 3], "b": 2},
        )
        self.assertEqual(first, reordered)
        self.assertNotEqual(first, changed)

    def test_default_registry_and_effect_class_enforcement(self):
        registry = default_agent_tool_registry()
        self.assertEqual(
            {
                tool.tool_name for tool in registry.as_tuple()
            },
            {
                AGENT_TOOL_REPORT_OVERVIEW,
                AGENT_TOOL_CANDIDATE_BUNDLE,
                AGENT_TOOL_POLICY_SEARCH,
                AGENT_TOOL_EVIDENCE_DETAIL,
            },
        )
        self.assertTrue(
            all(
                tool.effect_class == TOOL_EFFECT_READ_ONLY
                for tool in registry.as_tuple()
            )
        )

        registry.register(_tool(
            name="idempotent_write",
            effect_class=TOOL_EFFECT_IDEMPOTENT_WRITE,
        ))
        self.assertEqual(
            registry.require_executable(
                "idempotent_write"
            ).effect_class,
            TOOL_EFFECT_IDEMPOTENT_WRITE,
        )
        registry.register(_tool(
            name="unsafe_write",
            effect_class=TOOL_EFFECT_NON_IDEMPOTENT_WRITE,
        ))
        with self.assertRaises(AgentExecutionError) as raised:
            registry.require_executable("unsafe_write")
        self.assertEqual(
            raised.exception.reason,
            TOOL_REGISTRATION_INVALID,
        )
        with self.assertRaises(AgentExecutionError) as raised:
            registry.require_executable("missing")
        self.assertEqual(
            raised.exception.reason,
            TOOL_REGISTRATION_INVALID,
        )

    def test_tool_result_normalization_and_size_limit(self):
        tool = _tool(max_result_bytes=128)
        payload, digest, size = normalize_tool_result(
            {"b": 2, "a": [1, None, True]},
            tool=tool,
        )
        self.assertEqual(payload["b"], 2)
        self.assertEqual(len(digest), 64)
        self.assertLessEqual(size, 128)
        with self.assertRaises(AgentExecutionError) as raised:
            normalize_tool_result(
                {"value": "x" * 256},
                tool=tool,
            )
        self.assertEqual(
            raised.exception.reason,
            TOOL_RESULT_INVALID,
        )
        with self.assertRaises(AgentExecutionError) as raised:
            normalize_tool_result(
                {"value": ("not", "json")},
                tool=tool,
            )
        self.assertEqual(
            raised.exception.reason,
            TOOL_RESULT_INVALID,
        )


class AgentExecutionPostgresTests(RunLifecyclePostgresTest):
    async def _seed_durable_run(self) -> tuple:
        release_id = await self.seed_release()
        session_id = uuid4()
        run_id = uuid4()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO chat_session (
                    id, user_id, status, created_at, updated_at
                ) VALUES (
                    %s, 'agent-test', 'active', NOW(), NOW()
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
                    agent_execution_mode
                ) VALUES (
                    %s, %s, 'agent-test', 'EXPLAIN_RESULT',
                    %s, 'RUNNING', 'EXPLAINING', %s,
                    'worker-a', 1, NOW() + INTERVAL '1 minute',
                    'DURABLE'
                )
                """,
                (
                    run_id,
                    session_id,
                    Jsonb({"question": "为什么"}),
                    release_id,
                ),
            )
        finally:
            await conn.close()
        return run_id, RunLeaseFence("worker-a", 1)

    async def test_schema_constraints_and_single_active_execution(self):
        run_id, lease = await self._seed_durable_run()
        conn = await self._connect()
        repository = AgentExecutionRepository()
        try:
            tables = await (
                await conn.execute(
                    """
                    SELECT
                        to_regclass(
                            'public.run_agent_execution'
                        ) AS execution,
                        to_regclass(
                            'public.run_tool_operation'
                        ) AS operation
                    """
                )
            ).fetchone()
            self.assertIsNotNone(tables["execution"])
            self.assertIsNotNone(tables["operation"])
            execution, created = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么"},
                    lease=lease,
                )
            )
            self.assertTrue(created)
            duplicate_id = uuid4()
            with self.assertRaises(
                psycopg.errors.UniqueViolation
            ):
                await conn.execute(
                    """
                    INSERT INTO run_agent_execution (
                        agent_execution_id, run_id, graph_name,
                        graph_version, state_schema_version,
                        input_sha256, result_version,
                        checkpoint_thread_id, status
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, 'ACTIVE'
                    )
                    """,
                    (
                        duplicate_id,
                        run_id,
                        AGENT_GRAPH_REPORT_EXPLANATION,
                        AGENT_GRAPH_VERSION_V1,
                        AGENT_STATE_SCHEMA_VERSION,
                        "b" * 64,
                        uuid4(),
                        checkpoint_thread_id(duplicate_id),
                    ),
                )
            with self.assertRaises(
                psycopg.errors.CheckViolation
            ):
                await conn.execute(
                    """
                    UPDATE run
                    SET agent_execution_mode = 'UNSUPPORTED'
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            await conn.execute(
                """
                UPDATE run
                SET agent_execution_mode = NULL
                WHERE run_id = %s
                """,
                (run_id,),
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么"},
                    lease=lease,
                )
            self.assertEqual(
                raised.exception.reason,
                "AGENT_EXECUTION_MODE_INVALID",
            )
        finally:
            await conn.close()

    async def test_migration_upgrades_a_pre_durable_agent_schema(self):
        conn = await self._connect()
        try:
            await conn.execute(
                "DROP TABLE IF EXISTS run_tool_operation"
            )
            await conn.execute(
                "DROP TABLE IF EXISTS run_agent_execution"
            )
            await conn.execute(
                """
                ALTER TABLE run
                DROP COLUMN IF EXISTS agent_execution_mode CASCADE
                """
            )
            await self._apply_sql_file(
                conn,
                "migrations/159_durable_agent_execution.sql",
            )
            columns = await (
                await conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'run'
                      AND column_name = 'agent_execution_mode'
                    """
                )
            ).fetchone()
            tables = await (
                await conn.execute(
                    """
                    SELECT
                        to_regclass(
                            'public.run_agent_execution'
                        ) AS execution,
                        to_regclass(
                            'public.run_tool_operation'
                        ) AS operation
                    """
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertIsNotNone(columns)
        self.assertIsNotNone(tables["execution"])
        self.assertIsNotNone(tables["operation"])

    async def test_execution_create_replay_identity_and_terminal_state(self):
        run_id, lease = await self._seed_durable_run()
        conn = await self._connect()
        repository = AgentExecutionRepository()
        try:
            execution, created = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么", "n": 1},
                    lease=lease,
                )
            )
            self.assertTrue(created)
            replayed, created_again = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"n": 1, "question": "为什么"},
                    lease=lease,
                )
            )
            self.assertFalse(created_again)
            self.assertEqual(execution, replayed)

            with self.assertRaises(AgentExecutionError) as raised:
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version="v2",
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么", "n": 1},
                    lease=lease,
                )
            self.assertEqual(
                raised.exception.reason,
                AGENT_CHECKPOINT_INCOMPATIBLE,
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "已改变", "n": 1},
                    lease=lease,
                )
            self.assertEqual(
                raised.exception.reason,
                AGENT_EXECUTION_IDENTITY_MISMATCH,
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么", "n": 1},
                    lease=RunLeaseFence("worker-stale", 99),
                )
            self.assertEqual(
                raised.exception.reason,
                "AGENT_EXECUTION_FENCED",
            )

            completed = await repository.mark_completed(
                conn,
                agent_execution_id=execution.agent_execution_id,
                result_sha256="c" * 64,
                lease=lease,
            )
            self.assertEqual(
                completed.status,
                AGENT_EXECUTION_STATUS_COMPLETED,
            )
            self.assertEqual(
                completed.result_sha256,
                "c" * 64,
            )
        finally:
            await conn.close()

    async def test_execution_terminal_transition_requires_current_lease(self):
        run_id, lease = await self._seed_durable_run()
        conn = await self._connect()
        repository = AgentExecutionRepository()
        try:
            execution, _ = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么"},
                    lease=lease,
                )
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.mark_terminal(
                    conn,
                    agent_execution_id=(
                        execution.agent_execution_id
                    ),
                    status="CANCELLED",
                    terminal_reason="CANCELLED_BY_USER",
                    lease=RunLeaseFence("worker-stale", 1),
                )
            self.assertEqual(
                raised.exception.reason,
                "AGENT_EXECUTION_FENCED",
            )
            cancelled = await repository.mark_terminal(
                conn,
                agent_execution_id=(
                    execution.agent_execution_id
                ),
                status="CANCELLED",
                terminal_reason="CANCELLED_BY_USER",
                lease=lease,
            )
            self.assertEqual(cancelled.status, "CANCELLED")
            self.assertEqual(
                cancelled.terminal_reason,
                "CANCELLED_BY_USER",
            )
        finally:
            await conn.close()

    async def test_tool_operation_replay_conflict_retry_and_result(self):
        run_id, lease_a = await self._seed_durable_run()
        conn = await self._connect()
        repository = AgentExecutionRepository()
        registry = default_agent_tool_registry()
        try:
            execution, _ = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么"},
                    lease=lease_a,
                )
            )
            tool = registry.require_executable(
                AGENT_TOOL_POLICY_SEARCH
            )
            request = ToolOperationRequest(
                agent_execution_id=execution.agent_execution_id,
                node_name="execute_tools",
                decision_round=1,
                call_ordinal=0,
                tool=tool,
                release_id="rel_agent_tool",
                arguments={
                    "query_text": "章程要求",
                    "flags": [1, 2],
                },
            )
            started, execute = (
                await repository.start_tool_operation(
                    conn,
                    request=request,
                    lease=lease_a,
                )
            )
            self.assertTrue(execute)
            self.assertEqual(
                started.status,
                TOOL_OPERATION_IN_PROGRESS,
            )
            completed = (
                await repository.finish_tool_operation(
                    conn,
                    request=request,
                    lease=lease_a,
                    status=TOOL_OPERATION_SUCCEEDED,
                    result_payload={
                        "facts": [{"fact_id": "f1"}],
                    },
                )
            )
            self.assertEqual(
                completed.status,
                TOOL_OPERATION_SUCCEEDED,
            )
            replayed, execute = (
                await repository.start_tool_operation(
                    conn,
                    request=ToolOperationRequest(
                        agent_execution_id=(
                            execution.agent_execution_id
                        ),
                        node_name="execute_tools",
                        decision_round=1,
                        call_ordinal=0,
                        tool=tool,
                        release_id="rel_agent_tool",
                        arguments={
                            "flags": [1, 2],
                            "query_text": "章程要求",
                        },
                    ),
                    lease=lease_a,
                )
            )
            self.assertFalse(execute)
            self.assertEqual(replayed, completed)

            with self.assertRaises(AgentExecutionError) as raised:
                await repository.start_tool_operation(
                    conn,
                    request=ToolOperationRequest(
                        agent_execution_id=(
                            execution.agent_execution_id
                        ),
                        node_name="execute_tools",
                        decision_round=1,
                        call_ordinal=0,
                        tool=tool,
                        release_id="rel_agent_tool",
                        arguments={"query_text": "改变参数"},
                    ),
                    lease=lease_a,
                )
            self.assertEqual(
                raised.exception.reason,
                TOOL_OPERATION_CONFLICT,
            )

            retry_request = ToolOperationRequest(
                agent_execution_id=execution.agent_execution_id,
                node_name="execute_tools",
                decision_round=2,
                call_ordinal=0,
                tool=tool,
                release_id="rel_agent_tool",
                arguments={"query_text": "重试"},
            )
            await repository.start_tool_operation(
                conn,
                request=retry_request,
                lease=lease_a,
            )
            lease_b = RunLeaseFence("worker-b", 2)
            await conn.execute(
                """
                UPDATE run
                SET lease_owner = %s, lease_epoch = %s
                WHERE run_id = %s
                """,
                (
                    lease_b.lease_owner,
                    lease_b.lease_epoch,
                    run_id,
                ),
            )
            retried, execute = (
                await repository.start_tool_operation(
                    conn,
                    request=retry_request,
                    lease=lease_b,
                )
            )
            self.assertTrue(execute)
            self.assertEqual(retried.attempt_count, 2)
            rejected = (
                await repository.finish_tool_operation(
                    conn,
                    request=retry_request,
                    lease=lease_b,
                    status=TOOL_OPERATION_REJECTED,
                    error_code="TOOL_NOT_ALLOWED",
                )
            )
            self.assertEqual(
                rejected.status,
                TOOL_OPERATION_REJECTED,
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.finish_tool_operation(
                    conn,
                    request=retry_request,
                    lease=lease_b,
                    status=TOOL_OPERATION_FAILED,
                    error_code="OTHER_FAILURE",
                )
            self.assertEqual(
                raised.exception.reason,
                TOOL_OPERATION_CONFLICT,
            )
        finally:
            await conn.close()

    async def test_write_tool_pending_reconciliation_and_result_size(self):
        run_id, lease_a = await self._seed_durable_run()
        conn = await self._connect()
        repository = AgentExecutionRepository()
        try:
            execution, _ = (
                await repository.create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
                    graph_version=AGENT_GRAPH_VERSION_V1,
                    state_schema_version=AGENT_STATE_SCHEMA_VERSION,
                    input_payload={"question": "为什么"},
                    lease=lease_a,
                )
            )
            write_tool = _tool(
                name="idempotent_write",
                effect_class=TOOL_EFFECT_IDEMPOTENT_WRITE,
            )
            write_request = ToolOperationRequest(
                agent_execution_id=execution.agent_execution_id,
                node_name="execute_tools",
                decision_round=1,
                call_ordinal=0,
                tool=write_tool,
                release_id="rel_agent_tool",
                arguments={"operation": "write"},
            )
            await repository.start_tool_operation(
                conn,
                request=write_request,
                lease=lease_a,
            )
            lease_b = RunLeaseFence("worker-b", 2)
            await conn.execute(
                """
                UPDATE run
                SET lease_owner = %s, lease_epoch = %s
                WHERE run_id = %s
                """,
                (
                    lease_b.lease_owner,
                    lease_b.lease_epoch,
                    run_id,
                ),
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.start_tool_operation(
                    conn,
                    request=write_request,
                    lease=lease_b,
                )
            self.assertEqual(
                raised.exception.reason,
                TOOL_OPERATION_PENDING_RECONCILIATION,
            )

            small_tool = _tool(
                name="size_limited",
                max_result_bytes=16,
            )
            size_request = ToolOperationRequest(
                agent_execution_id=execution.agent_execution_id,
                node_name="execute_tools",
                decision_round=2,
                call_ordinal=0,
                tool=small_tool,
                release_id="rel_agent_tool",
                arguments={"operation": "size"},
            )
            await repository.start_tool_operation(
                conn,
                request=size_request,
                lease=lease_b,
            )
            with self.assertRaises(AgentExecutionError) as raised:
                await repository.finish_tool_operation(
                    conn,
                    request=size_request,
                    lease=lease_b,
                    status=TOOL_OPERATION_SUCCEEDED,
                    result_payload={
                        "value": "x" * 100,
                    },
                )
            self.assertEqual(
                raised.exception.reason,
                TOOL_RESULT_INVALID,
            )
            stored = await repository.load_tool_operation(
                conn,
                agent_execution_id=(
                    execution.agent_execution_id
                ),
                operation_id=size_request.operation_id,
            )
            self.assertIsNotNone(stored)
            self.assertEqual(
                stored.status,
                TOOL_OPERATION_IN_PROGRESS,
            )
        finally:
            await conn.close()


if __name__ == "__main__":
    unittest.main()
