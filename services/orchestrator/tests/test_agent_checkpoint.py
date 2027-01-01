"""DURABLE Agent 的官方 saver fencing、heartbeat 与领取恢复测试。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from typing import TypedDict
import unittest
from unittest.mock import patch
from uuid import uuid4

from langgraph.graph import END, StateGraph
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.run_lifecycle.agent_checkpoint import (
    AgentLeaseHeartbeat,
    FencedAgentCheckpointSaver,
)
from app.run_lifecycle.agent_execution import (
    AGENT_CHECKPOINT_INCOMPATIBLE,
    AGENT_CHECKPOINT_MISSING,
    AGENT_EXECUTION_FENCED,
    AGENT_GRAPH_POLICY_ANSWER,
    AGENT_STATE_SCHEMA_VERSION,
    AgentExecutionError,
    agent_call_in_progress_delay_ms,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
)
from app.run_lifecycle.service import RunLifecycle
from run_lifecycle_support import RunLifecyclePostgresTest


class _CheckpointState(TypedDict, total=False):
    value: int


def _increment_graph(saver):
    async def increment(state: _CheckpointState):
        return {"value": int(state.get("value", 0)) + 1}

    graph = StateGraph(_CheckpointState)
    graph.add_node("increment", increment)
    graph.set_entry_point("increment")
    graph.add_edge("increment", END)
    return graph.compile(checkpointer=saver)


class AgentCheckpointTests(RunLifecyclePostgresTest):
    async def _seed_run(
        self,
        *,
        state: str = "RUNNING",
        mode: str | None = "DURABLE",
        lease_owner: str | None = "worker-a",
        lease_epoch: int = 1,
        lease_expires_at: datetime | None = None,
        release_id: str | None = None,
        task_input: dict | None = None,
    ) -> tuple[str, object, RunLeaseFence | None]:
        value_release_id = release_id or f"rel-agent-{uuid4().hex}"
        await self.seed_release(
            release_id=value_release_id,
        )
        session_id = uuid4()
        run_id = uuid4()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO chat_session (
                    id, user_id, status, created_at, updated_at
                ) VALUES (
                    %s, 'agent-checkpoint-test', 'active',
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
                    active_execution_started_at,
                    agent_execution_mode
                ) VALUES (
                    %s, %s, 'agent-checkpoint-test', 'POLICY_QA',
                    %s, %s, 'RETRIEVING', %s,
                    %s, %s, %s, %s, %s
                )
                """,
                (
                    run_id,
                    session_id,
                    Jsonb(
                        task_input
                        or {"query_text": "章程要求"}
                    ),
                    state,
                    value_release_id,
                    lease_owner,
                    lease_epoch,
                    lease_expires_at,
                    (
                        datetime.now(timezone.utc)
                        if state == "RUNNING"
                        and lease_owner is not None
                        else None
                    ),
                    mode,
                ),
            )
        finally:
            await conn.close()
        lease = (
            RunLeaseFence(lease_owner, lease_epoch)
            if lease_owner is not None
            else None
        )
        return value_release_id, run_id, lease

    async def _create_execution(
        self,
        *,
        run_id,
        lease: RunLeaseFence,
        graph_name: str = AGENT_GRAPH_POLICY_ANSWER,
    ):
        conn = await self._connect()
        try:
            execution, _ = (
                await AgentExecutionRepository()
                .create_or_load_execution(
                    conn,
                    run_id=run_id,
                    graph_name=graph_name,
                    graph_version="v1",
                    state_schema_version=(
                        AGENT_STATE_SCHEMA_VERSION
                    ),
                    input_payload={"query_text": "章程要求"},
                    lease=lease,
                )
            )
            return execution
        finally:
            await conn.close()

    async def test_fenced_saver_persists_and_rejects_stale_epoch(self):
        _release_id, run_id, lease = await self._seed_run()
        assert lease is not None
        execution = await self._create_execution(
            run_id=run_id,
            lease=lease,
        )
        config = {
            "configurable": {
                "thread_id": execution.checkpoint_thread_id,
            }
        }
        async with FencedAgentCheckpointSaver.from_execution(
            self.dsn,
            agent_execution_id=execution.agent_execution_id,
            lease=lease,
        ) as saver:
            await saver.setup()
            graph = _increment_graph(saver)
            result = await graph.ainvoke(
                {"value": 1},
                config,
            )
            self.assertEqual(result, {"value": 2})
            conn = await self._connect()
            try:
                before = await (
                    await conn.execute(
                        """
                        SELECT COUNT(*) AS count
                        FROM checkpoints
                        WHERE thread_id = %s
                        """,
                        (execution.checkpoint_thread_id,),
                    )
                ).fetchone()
                self.assertGreater(before["count"], 0)
                await conn.execute(
                    """
                    UPDATE run
                    SET lease_owner = 'worker-b',
                        lease_epoch = lease_epoch + 1
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            finally:
                await conn.close()

            with self.assertRaises(AgentExecutionError) as raised:
                await graph.ainvoke(
                    {"value": 10},
                    config,
                )
            self.assertEqual(
                raised.exception.reason,
                AGENT_EXECUTION_FENCED,
            )
            conn = await self._connect()
            try:
                after = await (
                    await conn.execute(
                        """
                        SELECT COUNT(*) AS count
                        FROM checkpoints
                        WHERE thread_id = %s
                        """,
                        (execution.checkpoint_thread_id,),
                    )
                ).fetchone()
            finally:
                await conn.close()
            self.assertEqual(after["count"], before["count"])

            with self.assertRaises(AgentExecutionError) as raised:
                await saver.aget_tuple({
                    "configurable": {
                        "thread_id": "agent:wrong",
                    }
                })
            self.assertEqual(
                raised.exception.reason,
                "AGENT_EXECUTION_IDENTITY_MISMATCH",
            )

    async def test_checkpoint_write_holds_run_lock_until_commit(self):
        _release_id, run_id, lease = await self._seed_run()
        assert lease is not None
        execution = await self._create_execution(
            run_id=run_id,
            lease=lease,
        )
        entered = asyncio.Event()
        allow = asyncio.Event()
        first = [True]

        async def hold_first_write() -> None:
            if first[0]:
                first[0] = False
                entered.set()
                await allow.wait()

        updater_finished = asyncio.Event()

        async def take_lease() -> None:
            conn = await AsyncConnection.connect(
                self.dsn,
                autocommit=True,
                row_factory=dict_row,
            )
            try:
                await conn.execute(
                    """
                    UPDATE run
                    SET lease_owner = 'worker-b',
                        lease_epoch = lease_epoch + 1
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
                updater_finished.set()
            finally:
                await conn.close()

        async with FencedAgentCheckpointSaver.from_execution(
            self.dsn,
            agent_execution_id=execution.agent_execution_id,
            lease=lease,
            before_write_hook=hold_first_write,
        ) as saver:
            await saver.setup()
            config = {
                "configurable": {
                    "thread_id": execution.checkpoint_thread_id,
                    "checkpoint_ns": "",
                    "checkpoint_id": (
                        "00000000-0000-0000-0000-000000000001"
                    ),
                }
            }
            invocation = asyncio.create_task(
                saver.aput_writes(
                    config,
                    [("test_channel", {"value": 1})],
                    "task-1",
                )
            )
            await asyncio.wait_for(entered.wait(), timeout=2)
            updater = asyncio.create_task(take_lease())
            await asyncio.sleep(0.05)
            self.assertFalse(updater_finished.is_set())
            allow.set()
            await asyncio.wait_for(invocation, timeout=2)
            await asyncio.wait_for(updater, timeout=2)

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT lease_owner, lease_epoch
                    FROM run
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["lease_owner"], "worker-b")
        self.assertEqual(int(row["lease_epoch"]), 2)

    async def test_heartbeat_extends_lease_and_stops_on_cancel(self):
        _release_id, run_id, lease = await self._seed_run(
            lease_expires_at=(
                datetime.now(timezone.utc)
                + timedelta(seconds=10)
            )
        )
        assert lease is not None
        conn = await self._connect()
        try:
            before = await (
                await conn.execute(
                    """
                    SELECT lease_expires_at, state_version,
                           active_execution_remaining_ms,
                           active_execution_started_at
                    FROM run
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
            events_before = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run_event
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()

        heartbeat = await AgentLeaseHeartbeat(
            self.dsn,
            run_id=run_id,
            lease=lease,
            lease_duration=timedelta(seconds=10),
            interval=timedelta(seconds=0.05),
        ).start()
        try:
            for _ in range(50):
                conn = await self._connect()
                try:
                    row = await (
                        await conn.execute(
                            """
                            SELECT lease_expires_at
                            FROM run
                            WHERE run_id = %s
                            """,
                            (run_id,),
                        )
                    ).fetchone()
                finally:
                    await conn.close()
                if row["lease_expires_at"] > before["lease_expires_at"]:
                    break
                await asyncio.sleep(0.02)
            else:
                self.fail("heartbeat did not extend lease")

            conn = await self._connect()
            try:
                after = await (
                    await conn.execute(
                        """
                        SELECT state_version,
                               active_execution_remaining_ms,
                               active_execution_started_at
                        FROM run
                        WHERE run_id = %s
                        """,
                        (run_id,),
                    )
                ).fetchone()
                events_after = await (
                    await conn.execute(
                        """
                        SELECT COUNT(*) AS count
                        FROM run_event
                        WHERE run_id = %s
                        """,
                        (run_id,),
                    )
                ).fetchone()
                await conn.execute(
                    """
                    UPDATE run
                    SET cancel_requested_at = NOW()
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            finally:
                await conn.close()
            self.assertEqual(
                after["state_version"],
                before["state_version"],
            )
            self.assertEqual(
                after["active_execution_remaining_ms"],
                before["active_execution_remaining_ms"],
            )
            self.assertEqual(
                after["active_execution_started_at"],
                before["active_execution_started_at"],
            )
            self.assertEqual(
                events_after["count"],
                events_before["count"],
            )
            reason = await asyncio.wait_for(
                heartbeat.wait_lost(),
                timeout=2,
            )
            self.assertEqual(reason, "CANCELLED")
        finally:
            await heartbeat.stop()

    async def test_heartbeat_detects_lease_loss_and_release_revocation(
        self,
    ):
        for reason, statement in (
            (
                "LEASE_LOST",
                """
                UPDATE run
                SET lease_owner = 'worker-b',
                    lease_epoch = lease_epoch + 1
                WHERE run_id = %s
                """,
            ),
            (
                "RELEASE_REVOKED",
                """
                UPDATE release
                SET revoked_at = NOW()
                WHERE release_id = %s
                """,
            ),
        ):
            with self.subTest(reason=reason):
                release_id, run_id, lease = await self._seed_run(
                    lease_expires_at=(
                        datetime.now(timezone.utc)
                        + timedelta(seconds=10)
                    )
                )
                assert lease is not None
                heartbeat = await AgentLeaseHeartbeat(
                    self.dsn,
                    run_id=run_id,
                    lease=lease,
                    lease_duration=timedelta(seconds=10),
                    interval=timedelta(seconds=0.05),
                ).start()
                try:
                    await asyncio.sleep(0.07)
                    conn = await self._connect()
                    try:
                        await conn.execute(
                            statement,
                            (
                                release_id
                                if reason == "RELEASE_REVOKED"
                                else run_id,
                            ),
                        )
                    finally:
                        await conn.close()
                    self.assertEqual(
                        await asyncio.wait_for(
                            heartbeat.wait_lost(),
                            timeout=2,
                        ),
                        reason,
                    )
                finally:
                    await heartbeat.stop()

    async def test_durable_claim_creates_and_resumes_execution(self):
        release_id, run_id, _lease = await self._seed_run(
            state="QUEUED",
            lease_owner=None,
            lease_epoch=0,
        )
        lifecycle_a = RunLifecycle(
            self.dsn,
            worker_owner="worker-a",
            lease_duration=timedelta(seconds=30),
        )
        self.addAsyncCleanup(lifecycle_a.close)
        conn = await lifecycle_a._connect(autocommit=True)
        try:
            claimed = await lifecycle_a._claim_run(
                conn,
                run_id,
            )
        finally:
            await conn.close()
        self.assertIsNotNone(claimed)
        execution = claimed["agent_execution"]
        self.assertEqual(
            execution.graph_name,
            AGENT_GRAPH_POLICY_ANSWER,
        )
        self.assertEqual(
            execution.checkpoint_thread_id,
            f"agent:{execution.agent_execution_id}",
        )
        self.assertEqual(claimed["state_version"], 2)
        conn = await self._connect()
        try:
            first_events = await (
                await conn.execute(
                    """
                    SELECT event_type, payload
                    FROM run_event
                    WHERE run_id = %s
                    ORDER BY event_seq
                    """,
                    (run_id,),
                )
            ).fetchall()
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
        self.assertEqual(
            [row["event_type"] for row in first_events],
            ["STATE_CHANGED"],
        )

        lifecycle_b = RunLifecycle(
            self.dsn,
            worker_owner="worker-b",
            lease_duration=timedelta(seconds=30),
        )
        self.addAsyncCleanup(lifecycle_b.close)
        conn = await lifecycle_b._connect(autocommit=True)
        try:
            resumed = await lifecycle_b._claim_run(
                conn,
                run_id,
            )
        finally:
            await conn.close()
        self.assertIsNotNone(resumed)
        self.assertTrue(resumed["agent_execution_resumed"])
        self.assertEqual(
            resumed["agent_execution"].resume_count,
            1,
        )
        self.assertEqual(resumed["state_version"], 2)
        self.assertEqual(int(resumed["lease_epoch"]), 2)
        conn = await self._connect()
        try:
            events = await (
                await conn.execute(
                    """
                    SELECT event_type, payload
                    FROM run_event
                    WHERE run_id = %s
                    ORDER BY event_seq
                    """,
                    (run_id,),
                )
            ).fetchall()
        finally:
            await conn.close()
        self.assertEqual(
            [row["event_type"] for row in events],
            ["STATE_CHANGED", "PROGRESS"],
        )
        self.assertEqual(
            events[-1]["payload"]["kind"],
            "agent_execution_recovery",
        )
        self.assertEqual(
            events[-1]["payload"]["resume_count"],
            1,
        )
        self.assertEqual(
            set(events[-1]["payload"]),
            {
                "kind",
                "schema_version",
                "reason",
                "resume_count",
            },
        )

    async def test_durable_claim_rejects_missing_and_incompatible_checkpoint(
        self,
    ):
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="worker-b",
        )
        self.addAsyncCleanup(lifecycle.close)

        async def claim_failure(
            run_id,
        ) -> tuple[bool, str | None]:
            conn = await lifecycle._connect(
                autocommit=True
            )
            try:
                claimed = await lifecycle._claim_run(
                    conn,
                    run_id,
                )
            finally:
                await conn.close()
            conn = await self._connect()
            try:
                row = await (
                    await conn.execute(
                        """
                        SELECT state, terminal_reason
                        FROM run
                        WHERE run_id = %s
                        """,
                        (run_id,),
                    )
                ).fetchone()
            finally:
                await conn.close()
            return (
                claimed is None,
                row["terminal_reason"],
            )

        _release, missing_run_id, _lease = (
            await self._seed_run(
                lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=1)
                )
            )
        )
        rejected, reason = await claim_failure(
            missing_run_id
        )
        self.assertTrue(rejected)
        self.assertEqual(
            reason,
            AGENT_CHECKPOINT_MISSING,
        )

        _release, version_run_id, version_lease = (
            await self._seed_run(
                lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=1)
                )
            )
        )
        assert version_lease is not None
        version_execution = await self._create_execution(
            run_id=version_run_id,
            lease=version_lease,
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run_agent_execution
                SET graph_version = 'v999'
                WHERE agent_execution_id = %s
                """,
                (version_execution.agent_execution_id,),
            )
        finally:
            await conn.close()
        rejected, reason = await claim_failure(
            version_run_id
        )
        self.assertTrue(rejected)
        self.assertEqual(
            reason,
            AGENT_CHECKPOINT_INCOMPATIBLE,
        )

        _release, input_run_id, input_lease = (
            await self._seed_run(
                lease_expires_at=(
                    datetime.now(timezone.utc)
                    - timedelta(seconds=1)
                )
            )
        )
        assert input_lease is not None
        await self._create_execution(
            run_id=input_run_id,
            lease=input_lease,
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run
                SET task_input = %s
                WHERE run_id = %s
                """,
                (
                    Jsonb({"query_text": "已改变的输入"}),
                    input_run_id,
                ),
            )
        finally:
            await conn.close()
        rejected, reason = await claim_failure(
            input_run_id
        )
        self.assertTrue(rejected)
        self.assertEqual(
            reason,
            "AGENT_EXECUTION_IDENTITY_MISMATCH",
        )

    async def test_call_in_progress_backoff_and_budget_timeout(self):
        _release_id, run_id, _lease = await self._seed_run(
            state="QUEUED",
            lease_owner=None,
            lease_epoch=0,
        )
        lifecycle_a = RunLifecycle(
            self.dsn,
            worker_owner="worker-a",
            lease_duration=timedelta(seconds=30),
        )
        self.addAsyncCleanup(lifecycle_a.close)
        conn = await lifecycle_a._connect(autocommit=True)
        try:
            claimed = await lifecycle_a._claim_run(
                conn,
                run_id,
            )
            self.assertIsNotNone(claimed)
            deferred = (
                await lifecycle_a._defer_agent_call_in_progress(
                    conn,
                    claimed,
                    delay_ms=25,
                )
            )
        finally:
            await conn.close()
        self.assertIsNotNone(deferred)
        self.assertEqual(deferred["state"], "RUNNING")
        self.assertIsNone(deferred["lease_owner"])
        self.assertEqual(
            deferred["state_version"],
            claimed["state_version"],
        )
        self.assertGreater(
            deferred["lease_expires_at"],
            datetime.now(timezone.utc),
        )
        conn = await self._connect()
        try:
            event_count = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run_event
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(event_count["count"], 1)

        await asyncio.sleep(0.04)
        lifecycle_b = RunLifecycle(
            self.dsn,
            worker_owner="worker-b",
            lease_duration=timedelta(seconds=30),
        )
        self.addAsyncCleanup(lifecycle_b.close)
        conn = await lifecycle_b._connect(autocommit=True)
        try:
            resumed = await lifecycle_b._claim_run(
                conn,
                run_id,
            )
        finally:
            await conn.close()
        self.assertIsNotNone(resumed)
        self.assertFalse(resumed["agent_execution_resumed"])
        self.assertEqual(resumed["state_version"], 2)
        self.assertEqual(int(resumed["lease_epoch"]), 2)
        self.assertEqual(
            resumed["active_execution_remaining_ms"],
            deferred["active_execution_remaining_ms"],
        )
        conn = await self._connect()
        try:
            event_count = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run_event
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(event_count["count"], 1)

        _release_id_b, timeout_run_id, _lease_b = (
            await self._seed_run(
                state="QUEUED",
                lease_owner=None,
                lease_epoch=0,
            )
        )
        with patch.dict(
            os.environ,
            {"ORCHESTRATOR_MAX_ACTIVE_RUNS": "2"},
        ):
            lifecycle_c = RunLifecycle(
                self.dsn,
                worker_owner="worker-c",
                lease_duration=timedelta(seconds=30),
            )
        self.addAsyncCleanup(lifecycle_c.close)
        conn = await lifecycle_c._connect(autocommit=True)
        try:
            timeout_claim = await lifecycle_c._claim_run(
                conn,
                timeout_run_id,
            )
            timeout_claim["active_execution_remaining_ms"] = 1
            timeout_claim["active_execution_started_at"] = (
                datetime.now(timezone.utc)
                - timedelta(seconds=1)
            )
            result = (
                await lifecycle_c._defer_agent_call_in_progress(
                    conn,
                    timeout_claim,
                )
            )
        finally:
            await conn.close()
        self.assertIsNone(result)
        conn = await self._connect()
        try:
            failed = await (
                await conn.execute(
                    """
                    SELECT state, terminal_reason
                    FROM run
                    WHERE run_id = %s
                    """,
                    (timeout_run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(failed["state"], "FAILED")
        self.assertEqual(
            failed["terminal_reason"],
            "EXECUTION_TIMEOUT",
        )

    async def test_legacy_null_mode_claim_keeps_old_path(self):
        _release_id, run_id, _lease = await self._seed_run(
            state="RUNNING",
            mode=None,
            lease_owner="worker-pre-upgrade",
            lease_epoch=1,
            lease_expires_at=(
                datetime.now(timezone.utc)
                - timedelta(seconds=1)
            ),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            worker_owner="worker-a",
        )
        self.addAsyncCleanup(lifecycle.close)
        conn = await lifecycle._connect(autocommit=True)
        try:
            claimed = await lifecycle._claim_run(
                conn,
                run_id,
            )
        finally:
            await conn.close()
        self.assertIsNotNone(claimed)
        self.assertNotIn("agent_execution", claimed)
        self.assertEqual(claimed["state_version"], 2)
        conn = await self._connect()
        try:
            execution_count = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run_agent_execution
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(execution_count["count"], 0)


class AgentCallInProgressDelayTests(unittest.TestCase):
    def test_backoff_is_bounded(self):
        self.assertEqual(
            agent_call_in_progress_delay_ms(0),
            500,
        )
        self.assertEqual(
            agent_call_in_progress_delay_ms(1),
            500,
        )
        self.assertEqual(
            agent_call_in_progress_delay_ms(2),
            1000,
        )
        self.assertEqual(
            agent_call_in_progress_delay_ms(5),
            5000,
        )
        self.assertEqual(
            agent_call_in_progress_delay_ms(100),
            5000,
        )
