"""官方 LangGraph saver 的 lease fencing 与 worker heartbeat。"""
from __future__ import annotations

import asyncio
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager
from datetime import timedelta
import logging
from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.run_lifecycle.agent_execution import (
    AGENT_EXECUTION_FENCED,
    AGENT_EXECUTION_IDENTITY_MISMATCH,
    AGENT_EXECUTION_MODE_DURABLE,
    AGENT_EXECUTION_STATUS_ACTIVE,
    AgentExecutionError,
    checkpoint_thread_id,
)
from app.run_lifecycle.agent_execution_store import RunLeaseFence


log = logging.getLogger(__name__)


class FencedAgentCheckpointSaver(AsyncPostgresSaver):
    """在官方 Postgres saver 写事务内校验当前 run lease。

    序列化、blob 拆分、pending write 和官方表结构均委托给
    `AsyncPostgresSaver`；这里只增加事务 fencing 和连接串行化。
    """

    def __init__(
        self,
        conn,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
        before_write_hook: Callable[[], Awaitable[None]]
        | None = None,
        pipe=None,
        serde=None,
    ) -> None:
        super().__init__(conn=conn, pipe=pipe, serde=serde)
        self._agent_execution_id = agent_execution_id
        self._lease = lease
        self._expected_thread_id = checkpoint_thread_id(
            agent_execution_id
        )
        self._fence_lock = asyncio.Lock()
        self._before_write_hook = before_write_hook

    @classmethod
    @asynccontextmanager
    async def from_execution(
        cls,
        dsn: str,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
        before_write_hook: Callable[[], Awaitable[None]]
        | None = None,
    ) -> AsyncIterator["FencedAgentCheckpointSaver"]:
        async with await AsyncConnection.connect(
            dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            yield cls(
                conn,
                agent_execution_id=agent_execution_id,
                lease=lease,
                before_write_hook=before_write_hook,
            )

    async def setup(self) -> None:
        async with self._fence_lock:
            await super().setup()

    async def aget_tuple(self, config):
        self._assert_thread(config)
        async with self._fence_lock:
            return await super().aget_tuple(config)

    async def alist(
        self,
        config=None,
        *,
        filter=None,
        before=None,
        limit=None,
    ):
        if config is not None:
            self._assert_thread(config)
        async with self._fence_lock:
            async for item in super().alist(
                config,
                filter=filter,
                before=before,
                limit=limit,
            ):
                yield item

    async def aput(
        self,
        config,
        checkpoint,
        metadata,
        new_versions,
    ):
        self._assert_thread(config)
        async with self._fence_lock:
            async with self.conn.transaction():
                await self._validate_lease()
                if self._before_write_hook is not None:
                    await self._before_write_hook()
                return await super().aput(
                    config,
                    checkpoint,
                    metadata,
                    new_versions,
                )

    async def aput_writes(
        self,
        config,
        writes,
        task_id,
        task_path: str = "",
    ) -> None:
        self._assert_thread(config)
        async with self._fence_lock:
            async with self.conn.transaction():
                await self._validate_lease()
                if self._before_write_hook is not None:
                    await self._before_write_hook()
                await super().aput_writes(
                    config,
                    writes,
                    task_id,
                    task_path,
                )

    async def aget_delta_channel_history(
        self,
        *,
        config,
        channels: Sequence[str],
    ):
        self._assert_thread(config)
        async with self._fence_lock:
            return await super().aget_delta_channel_history(
                config=config,
                channels=channels,
            )

    async def adelete_thread(self, thread_id: str) -> None:
        async with self._fence_lock:
            await super().adelete_thread(thread_id)

    def _assert_thread(self, config: Mapping[str, Any]) -> None:
        configurable = (
            config.get("configurable")
            if isinstance(config, Mapping)
            else None
        )
        actual = (
            str(configurable.get("thread_id") or "")
            if isinstance(configurable, Mapping)
            else ""
        )
        if actual != self._expected_thread_id:
            raise AgentExecutionError(
                AGENT_EXECUTION_IDENTITY_MISMATCH,
                "checkpoint thread does not match agent execution",
            )

    async def _validate_lease(self) -> None:
        row = await (
            await self.conn.execute(
                """
                SELECT execution.status AS execution_status,
                       run.state AS run_state,
                       run.lease_owner,
                       run.lease_epoch,
                       run.cancel_requested_at,
                       run.agent_execution_mode,
                       release.status AS release_status,
                       release.revoked_at AS release_revoked_at
                FROM run_agent_execution execution
                JOIN run
                  ON run.run_id = execution.run_id
                JOIN release
                  ON release.release_id = run.release_id
                WHERE execution.agent_execution_id = %s
                FOR SHARE OF execution, run, release
                """,
                (self._agent_execution_id,),
            )
        ).fetchone()
        if row is None or (
            row["agent_execution_mode"]
            != AGENT_EXECUTION_MODE_DURABLE
            or row["execution_status"]
            != AGENT_EXECUTION_STATUS_ACTIVE
            or row["run_state"] != "RUNNING"
            or row["lease_owner"] != self._lease.lease_owner
            or int(row["lease_epoch"]) != self._lease.lease_epoch
            or row["cancel_requested_at"] is not None
        ):
            raise AgentExecutionError(
                AGENT_EXECUTION_FENCED,
                "checkpoint write lost run lease",
            )
        if (
            row["release_status"] not in {"PUBLISHED", "STAGING"}
            or row["release_revoked_at"] is not None
        ):
            raise AgentExecutionError(
                "RELEASE_REVOKED",
                "checkpoint write release is revoked",
            )


class AgentLeaseHeartbeat:
    """Agent 执行期间只维护 lease 存活，不改变对外状态。"""

    def __init__(
        self,
        dsn: str,
        *,
        run_id: UUID,
        lease: RunLeaseFence,
        lease_duration: timedelta,
        interval: timedelta | None = None,
    ) -> None:
        if lease_duration.total_seconds() <= 0:
            raise ValueError("lease_duration must be positive")
        interval = interval or timedelta(
            seconds=max(
                lease_duration.total_seconds() / 3,
                0.05,
            )
        )
        if interval.total_seconds() <= 0:
            raise ValueError("heartbeat interval must be positive")
        self._dsn = dsn
        self._run_id = run_id
        self._lease = lease
        self._lease_duration = lease_duration
        self._interval = interval
        self._stopping = asyncio.Event()
        self._lost_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._lost_reason = ""

    @property
    def lost(self) -> bool:
        return self._lost_event.is_set()

    @property
    def lost_reason(self) -> str:
        return self._lost_reason

    async def start(self) -> "AgentLeaseHeartbeat":
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())
        return self

    async def stop(self) -> None:
        self._stopping.set()
        if self._task is not None:
            await self._task
            self._task = None

    async def wait_lost(self) -> str:
        await self._lost_event.wait()
        return self._lost_reason

    async def _run(self) -> None:
        try:
            async with await AsyncConnection.connect(
                self._dsn,
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
            ) as conn:
                while not self._stopping.is_set():
                    try:
                        await asyncio.wait_for(
                            self._stopping.wait(),
                            timeout=self._interval.total_seconds(),
                        )
                    except TimeoutError:
                        pass
                    if self._stopping.is_set():
                        return
                    try:
                        still_owner = (
                            await self._heartbeat_once(conn)
                        )
                    except Exception:
                        log.warning(
                            "agent lease heartbeat failed",
                            exc_info=True,
                        )
                        self._mark_lost("HEARTBEAT_FAILED")
                        return
                    if not still_owner:
                        return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning(
                "agent lease heartbeat could not start",
                exc_info=True,
            )
            self._mark_lost("HEARTBEAT_FAILED")

    async def _heartbeat_once(
        self,
        conn: AsyncConnection,
    ) -> bool:
        async with conn.transaction():
            row = await (
                await conn.execute(
                    """
                    SELECT run.state, run.lease_owner,
                           run.lease_epoch,
                           run.cancel_requested_at,
                           run.agent_execution_mode,
                           release.status AS release_status,
                           release.revoked_at AS release_revoked_at
                    FROM run
                    JOIN release
                      ON release.release_id = run.release_id
                    WHERE run.run_id = %s
                    FOR SHARE OF run, release
                    """,
                    (self._run_id,),
                )
            ).fetchone()
            if row is None or row["agent_execution_mode"] != (
                AGENT_EXECUTION_MODE_DURABLE
            ):
                self._mark_lost("LEASE_LOST")
                return False
            if row["cancel_requested_at"] is not None:
                self._mark_lost("CANCELLED")
                return False
            if (
                row["release_status"] not in {
                    "PUBLISHED",
                    "STAGING",
                }
                or row["release_revoked_at"] is not None
            ):
                self._mark_lost("RELEASE_REVOKED")
                return False
            if (
                row["state"] != "RUNNING"
                or row["lease_owner"]
                != self._lease.lease_owner
                or int(row["lease_epoch"])
                != self._lease.lease_epoch
            ):
                self._mark_lost("LEASE_LOST")
                return False
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET lease_expires_at =
                        clock_timestamp()
                        + (%s * INTERVAL '1 second')
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND lease_owner = %s
                      AND lease_epoch = %s
                      AND cancel_requested_at IS NULL
                    RETURNING run_id
                    """,
                    (
                        self._lease_duration.total_seconds(),
                        self._run_id,
                        self._lease.lease_owner,
                        self._lease.lease_epoch,
                    ),
                )
            ).fetchone()
            if updated is None:
                self._mark_lost("LEASE_LOST")
                return False
            return True

    def _mark_lost(self, reason: str) -> None:
        self._lost_reason = reason
        self._lost_event.set()


@asynccontextmanager
async def agent_lease_heartbeat(
    dsn: str,
    *,
    run_id: UUID,
    lease: RunLeaseFence,
    lease_duration: timedelta,
    interval: timedelta | None = None,
) -> AsyncIterator[AgentLeaseHeartbeat]:
    heartbeat = await AgentLeaseHeartbeat(
        dsn,
        run_id=run_id,
        lease=lease,
        lease_duration=lease_duration,
        interval=interval,
    ).start()
    try:
        yield heartbeat
    finally:
        await heartbeat.stop()
