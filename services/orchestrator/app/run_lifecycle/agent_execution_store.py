"""持久化 Agent 执行与工具操作账本的 PostgreSQL 仓库。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
import logging
import math
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.run_lifecycle.agent_execution import (
    AGENT_EXECUTION_FENCED,
    AGENT_EXECUTION_MODE_DURABLE,
    AGENT_EXECUTION_STATUS_ACTIVE,
    AGENT_EXECUTION_STATUS_CANCELLED,
    AGENT_EXECUTION_STATUS_COMPLETED,
    AGENT_EXECUTION_STATUS_FAILED,
    TOOL_EFFECT_IDEMPOTENT_WRITE,
    TOOL_EFFECT_READ_ONLY,
    TOOL_OPERATION_IN_PROGRESS,
    TOOL_OPERATION_PENDING_RECONCILIATION,
    TOOL_OPERATION_SUCCEEDED,
    TOOL_OPERATION_TERMINAL_STATUSES,
    TOOL_OPERATION_CONFLICT,
    TOOL_OPERATION_MISSING,
    TOOL_REGISTRATION_INVALID,
    TOOL_RESULT_INVALID,
    AgentExecutionError,
    AgentExecutionRecord,
    ToolOperationRecord,
    ToolOperationRequest,
    agent_execution_input_sha256,
    new_agent_execution_identity,
    normalize_tool_result,
    validate_agent_execution_identity,
)
from app.run_lifecycle.events import append_event

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RunLeaseFence:
    """当前 worker 对 run 的执行权 fencing 身份。"""

    lease_owner: str
    lease_epoch: int

    def __post_init__(self) -> None:
        owner = str(self.lease_owner or "").strip()
        if not owner:
            raise AgentExecutionError(
                AGENT_EXECUTION_FENCED,
                "lease_owner is required",
            )
        if (
            not isinstance(self.lease_epoch, int)
            or isinstance(self.lease_epoch, bool)
            or self.lease_epoch < 0
        ):
            raise AgentExecutionError(
                AGENT_EXECUTION_FENCED,
                "lease_epoch must be a non-negative integer",
            )
        object.__setattr__(self, "lease_owner", owner)


class AgentExecutionRepository:
    """封装执行记录、官方 checkpoint thread 身份和工具操作状态。"""

    async def create_or_load_execution(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        graph_name: str,
        graph_version: str,
        state_schema_version: str,
        input_payload: Mapping[str, Any],
        lease: RunLeaseFence,
        result_version: UUID | None = None,
    ) -> tuple[AgentExecutionRecord, bool]:
        """创建新的 ACTIVE 执行，或按稳定输入身份恢复已有 ACTIVE 执行。"""
        candidate = new_agent_execution_identity(
            run_id=run_id,
            graph_name=graph_name,
            graph_version=graph_version,
            state_schema_version=state_schema_version,
            input_payload=input_payload,
            result_version=result_version,
        )
        async with conn.transaction():
            run_row = await _lock_run_for_lease(
                conn,
                run_id,
                lease,
                for_update=True,
            )
            existing = await (
                await conn.execute(
                    """
                    SELECT *
                    FROM run_agent_execution
                    WHERE run_id = %s
                      AND graph_name = %s
                      AND status = 'ACTIVE'
                    FOR UPDATE
                    """,
                    (run_id, candidate.graph_name),
                )
            ).fetchone()
            if existing is not None:
                record = _execution_from_row(existing)
                validate_agent_execution_identity(
                    record,
                    graph_name=candidate.graph_name,
                    graph_version=candidate.graph_version,
                    state_schema_version=(
                        candidate.state_schema_version
                    ),
                    input_sha256=candidate.input_sha256,
                    result_version=result_version,
                )
                _validate_run_result_version(
                    run_row,
                    record.result_version,
                )
                return record, False
            _validate_run_result_version(
                run_row,
                candidate.result_version,
            )
            inserted = await (
                await conn.execute(
                    """
                    INSERT INTO run_agent_execution (
                        agent_execution_id, run_id, graph_name,
                        graph_version, state_schema_version,
                        input_sha256, result_version,
                        checkpoint_thread_id, status
                    ) VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, 'ACTIVE'
                    )
                    RETURNING *
                    """,
                    (
                        candidate.agent_execution_id,
                        candidate.run_id,
                        candidate.graph_name,
                        candidate.graph_version,
                        candidate.state_schema_version,
                        candidate.input_sha256,
                        candidate.result_version,
                        candidate.checkpoint_thread_id,
                    ),
                )
            ).fetchone()
            return _execution_from_row(inserted), True

    async def load_execution(
        self,
        conn: psycopg.AsyncConnection,
        agent_execution_id: UUID,
    ) -> AgentExecutionRecord | None:
        row = await (
            await conn.execute(
                """
                SELECT *
                FROM run_agent_execution
                WHERE agent_execution_id = %s
                """,
                (agent_execution_id,),
            )
        ).fetchone()
        return _execution_from_row(row) if row is not None else None

    async def load_active_execution(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        graph_name: str,
    ) -> AgentExecutionRecord | None:
        row = await (
            await conn.execute(
                """
                SELECT *
                FROM run_agent_execution
                WHERE run_id = %s
                  AND graph_name = %s
                  AND status = 'ACTIVE'
                """,
                (run_id, graph_name),
            )
        ).fetchone()
        return _execution_from_row(row) if row is not None else None

    async def load_latest_execution(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        graph_name: str,
    ) -> AgentExecutionRecord | None:
        row = await (
            await conn.execute(
                """
                SELECT *
                FROM run_agent_execution
                WHERE run_id = %s
                  AND graph_name = %s
                ORDER BY created_at DESC, agent_execution_id DESC
                LIMIT 1
                """,
                (run_id, graph_name),
            )
        ).fetchone()
        return _execution_from_row(row) if row is not None else None

    async def load_by_checkpoint_thread(
        self,
        conn: psycopg.AsyncConnection,
        checkpoint_thread_id: str,
    ) -> AgentExecutionRecord | None:
        row = await (
            await conn.execute(
                """
                SELECT *
                FROM run_agent_execution
                WHERE checkpoint_thread_id = %s
                """,
                (checkpoint_thread_id,),
            )
        ).fetchone()
        return _execution_from_row(row) if row is not None else None

    async def record_node_duration_samples(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        agent_execution_id: UUID,
        graph_name: str,
        samples: Sequence[Mapping[str, Any]],
    ) -> bool:
        normalized = _normalize_node_duration_samples(samples)
        if not normalized:
            return False
        async with conn.transaction():
            run_row = await (
                await conn.execute(
                    """
                    SELECT stage, state_version
                    FROM run
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
            if run_row is None:
                raise AgentExecutionError(
                    "RUN_NOT_FOUND",
                    "run for node duration samples is missing",
                )
            execution_row = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM run_agent_execution
                    WHERE agent_execution_id = %s
                      AND run_id = %s
                    """,
                    (agent_execution_id, run_id),
                )
            ).fetchone()
            if execution_row is None:
                raise AgentExecutionError(
                    "AGENT_EXECUTION_NOT_FOUND",
                    "agent execution for node duration samples is missing",
                )
            existing = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM run_event
                    WHERE run_id = %s
                      AND event_type = 'PROGRESS'
                      AND payload->>'kind' =
                          'agent_node_duration_samples'
                      AND payload->>'agent_execution_id' = %s
                    LIMIT 1
                    """,
                    (
                        run_id,
                        str(agent_execution_id),
                    ),
                )
            ).fetchone()
            if existing is not None:
                return False
            await append_event(
                conn,
                run_id=run_id,
                event_type="PROGRESS",
                stage=str(run_row["stage"]),
                state_version=int(run_row["state_version"]),
                payload={
                    "kind": "agent_node_duration_samples",
                    "schema_version": 1,
                    "agent_execution_id": str(
                        agent_execution_id
                    ),
                    "graph_name": graph_name,
                    "samples": normalized,
                },
            )
        return True

    async def mark_completed(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        result_sha256: str,
        lease: RunLeaseFence,
    ) -> AgentExecutionRecord:
        normalized_sha = _sha256_hex(
            result_sha256,
            label="result_sha256",
        )
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                agent_execution_id,
                lease,
            )
            if (
                execution.status
                == AGENT_EXECUTION_STATUS_COMPLETED
            ):
                if execution.result_sha256 == normalized_sha:
                    return execution
                raise AgentExecutionError(
                    TOOL_OPERATION_CONFLICT,
                    "completed agent execution result hash conflicts",
                )
            if execution.status != AGENT_EXECUTION_STATUS_ACTIVE:
                raise AgentExecutionError(
                    "RUN_STATE_CONFLICT",
                    "agent execution is not ACTIVE",
                )
            row = await (
                await conn.execute(
                    """
                    UPDATE run_agent_execution
                    SET status = 'COMPLETED',
                        result_sha256 = %s,
                        completed_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    WHERE agent_execution_id = %s
                      AND status = 'ACTIVE'
                    RETURNING *
                    """,
                    (
                        normalized_sha,
                        agent_execution_id,
                    ),
                )
            ).fetchone()
            if row is None:
                raise AgentExecutionError(
                    "RUN_STATE_CONFLICT",
                    "agent execution completion conflict",
                )
            return _execution_from_row(row)

    async def record_resume(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
    ) -> AgentExecutionRecord:
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                agent_execution_id,
                lease,
            )
            if execution.status == AGENT_EXECUTION_STATUS_CANCELLED:
                return execution
            row = await (
                await conn.execute(
                    """
                    UPDATE run_agent_execution
                    SET resume_count = resume_count + 1,
                        last_resumed_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    WHERE agent_execution_id = %s
                    RETURNING *
                    """,
                    (agent_execution_id,),
                )
            ).fetchone()
            return _execution_from_row(row)

    async def mark_terminal(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        status: str,
        terminal_reason: str,
        lease: RunLeaseFence,
    ) -> AgentExecutionRecord:
        if status not in {
            AGENT_EXECUTION_STATUS_FAILED,
            AGENT_EXECUTION_STATUS_CANCELLED,
        }:
            raise AgentExecutionError(
                "RUN_STATE_CONFLICT",
                "terminal status must be FAILED or CANCELLED",
            )
        reason = str(terminal_reason or "").strip()
        if not reason:
            raise AgentExecutionError(
                "RUN_STATE_CONFLICT",
                "terminal_reason is required",
            )
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                agent_execution_id,
                lease,
            )
            if (
                execution.status == status
                and execution.terminal_reason == reason
            ):
                return execution
            if execution.status != AGENT_EXECUTION_STATUS_ACTIVE:
                raise AgentExecutionError(
                    "RUN_STATE_CONFLICT",
                    "agent execution is not ACTIVE",
                )
            row = await (
                await conn.execute(
                    """
                    UPDATE run_agent_execution
                    SET status = %s,
                        terminal_reason = %s,
                        completed_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    WHERE agent_execution_id = %s
                      AND status = 'ACTIVE'
                    RETURNING *
                    """,
                    (
                        status,
                        reason,
                        agent_execution_id,
                    ),
                )
            ).fetchone()
            if row is None:
                raise AgentExecutionError(
                    "RUN_STATE_CONFLICT",
                    "agent execution terminal transition conflict",
                )
            return _execution_from_row(row)

    async def start_tool_operation(
        self,
        conn: psycopg.AsyncConnection,
        *,
        request: ToolOperationRequest,
        lease: RunLeaseFence,
    ) -> tuple[ToolOperationRecord, bool]:
        """返回当前操作和是否需要由本次 lease 执行工具。"""
        _require_executable_request(request)
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                request.agent_execution_id,
                lease,
            )
            _require_active_execution(execution)
            row = await (
                await conn.execute(
                    """
                    SELECT *
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                      AND operation_id = %s
                    FOR UPDATE
                    """,
                    (
                        request.agent_execution_id,
                        request.operation_id,
                    ),
                )
            ).fetchone()
            if row is not None:
                existing = _operation_from_row(row)
                if existing.request_hash != request.request_hash:
                    raise AgentExecutionError(
                        TOOL_OPERATION_CONFLICT,
                        "tool operation key is bound to a different request",
                    )
                if existing.status in TOOL_OPERATION_TERMINAL_STATUSES:
                    return existing, False
                if existing.effect_class != TOOL_EFFECT_READ_ONLY:
                    raise AgentExecutionError(
                        TOOL_OPERATION_PENDING_RECONCILIATION,
                        "write tool operation is pending reconciliation",
                    )
                retried = await (
                    await conn.execute(
                        """
                        UPDATE run_tool_operation
                        SET attempt_count = attempt_count + 1,
                            last_lease_epoch = %s,
                            started_at = clock_timestamp()
                        WHERE agent_execution_id = %s
                          AND operation_id = %s
                          AND status = 'IN_PROGRESS'
                        RETURNING *
                        """,
                        (
                            lease.lease_epoch,
                            request.agent_execution_id,
                            request.operation_id,
                        ),
                    )
                ).fetchone()
                return _operation_from_row(retried), True
            inserted = await (
                await conn.execute(
                    """
                    INSERT INTO run_tool_operation (
                        agent_execution_id, operation_id,
                        node_name, decision_round, call_ordinal,
                        tool_name, tool_version, effect_class,
                        request_hash, result_schema_version,
                        status, attempt_count, last_lease_epoch
                    ) VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        'IN_PROGRESS', 1, %s
                    )
                    RETURNING *
                    """,
                    (
                        request.agent_execution_id,
                        request.operation_id,
                        request.node_name,
                        request.decision_round,
                        request.call_ordinal,
                        request.tool.tool_name,
                        request.tool.tool_version,
                        request.tool.effect_class,
                        request.request_hash,
                        request.tool.result_schema_version,
                        lease.lease_epoch,
                    ),
                )
            ).fetchone()
            return _operation_from_row(inserted), True

    async def finish_tool_operation(
        self,
        conn: psycopg.AsyncConnection,
        *,
        request: ToolOperationRequest,
        lease: RunLeaseFence,
        status: str,
        result_payload: Mapping[str, Any] | None = None,
        error_code: str = "",
    ) -> ToolOperationRecord:
        _require_executable_request(request)
        if status not in TOOL_OPERATION_TERMINAL_STATUSES:
            raise AgentExecutionError(
                TOOL_OPERATION_CONFLICT,
                "tool operation requires a terminal status",
            )
        normalized_error = str(error_code or "").strip()
        result_json: dict[str, Any] | None = None
        result_sha256: str | None = None
        if status == TOOL_OPERATION_SUCCEEDED:
            if normalized_error:
                raise AgentExecutionError(
                    TOOL_RESULT_INVALID,
                    "successful tool result cannot carry error_code",
                )
            if not isinstance(result_payload, Mapping):
                raise AgentExecutionError(
                    TOOL_RESULT_INVALID,
                    "successful tool operation requires an object result",
                )
            (
                result_json,
                result_sha256,
                _,
            ) = normalize_tool_result(
                result_payload,
                tool=request.tool,
            )
        else:
            if not normalized_error:
                raise AgentExecutionError(
                    TOOL_RESULT_INVALID,
                    "failed or rejected tool operation requires error_code",
                )
            if result_payload is not None:
                result_json, _, _ = normalize_tool_result(
                    result_payload,
                    tool=request.tool,
                )
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                request.agent_execution_id,
                lease,
            )
            _require_active_execution(execution)
            existing_row = await (
                await conn.execute(
                    """
                    SELECT *
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                      AND operation_id = %s
                    FOR UPDATE
                    """,
                    (
                        request.agent_execution_id,
                        request.operation_id,
                    ),
                )
            ).fetchone()
            if existing_row is None:
                raise AgentExecutionError(
                    TOOL_OPERATION_MISSING,
                    "tool operation was not started",
                )
            existing = _operation_from_row(existing_row)
            if existing.request_hash != request.request_hash:
                raise AgentExecutionError(
                    TOOL_OPERATION_CONFLICT,
                    "tool operation key is bound to a different request",
                )
            if existing.status in TOOL_OPERATION_TERMINAL_STATUSES:
                if (
                    existing.status == status
                    and existing.result_sha256 == result_sha256
                    and existing.error_code
                    == (normalized_error or None)
                ):
                    return existing
                raise AgentExecutionError(
                    TOOL_OPERATION_CONFLICT,
                    "tool operation terminal state cannot be overwritten",
                )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run_tool_operation
                    SET status = %s,
                        result_payload = %s,
                        result_sha256 = %s,
                        error_code = %s,
                        last_lease_epoch = %s,
                        completed_at = clock_timestamp()
                    WHERE agent_execution_id = %s
                      AND operation_id = %s
                      AND status = 'IN_PROGRESS'
                    RETURNING *
                    """,
                    (
                        status,
                        Jsonb(result_json)
                        if result_json is not None
                        else None,
                        result_sha256,
                        normalized_error or None,
                        lease.lease_epoch,
                        request.agent_execution_id,
                        request.operation_id,
                    ),
                )
            ).fetchone()
            if updated is None:
                raise AgentExecutionError(
                    TOOL_OPERATION_CONFLICT,
                    "tool operation completion conflict",
                )
            return _operation_from_row(updated)

    async def load_tool_operation(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        operation_id: str,
    ) -> ToolOperationRecord | None:
        row = await (
            await conn.execute(
                """
                SELECT *
                FROM run_tool_operation
                WHERE agent_execution_id = %s
                  AND operation_id = %s
                """,
                (agent_execution_id, operation_id),
            )
        ).fetchone()
        return _operation_from_row(row) if row is not None else None

    async def assert_active(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
    ) -> AgentExecutionRecord:
        """在节点、模型调用和发布边界重新验证当前 lease 仍有效。"""
        execution = await self.assert_lease(
            conn,
            agent_execution_id=agent_execution_id,
            lease=lease,
        )
        _require_active_execution(execution)
        return execution

    async def assert_lease(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
    ) -> AgentExecutionRecord:
        """校验 run/release/lease；供已提交最终 checkpoint 的发布重放。"""
        async with conn.transaction():
            execution = await _lock_execution_for_lease(
                conn,
                agent_execution_id,
                lease,
            )
            return execution

    async def has_tool_operations(
        self,
        conn: psycopg.AsyncConnection,
        *,
        agent_execution_id: UUID,
    ) -> bool:
        row = await (
            await conn.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM run_tool_operation
                    WHERE agent_execution_id = %s
                ) AS present
                """,
                (agent_execution_id,),
            )
        ).fetchone()
        return bool(row is not None and row["present"])


def _normalize_node_duration_samples(
    samples: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for sample in samples:
        if not isinstance(sample, Mapping):
            continue
        node_name = str(sample.get("node_name") or "").strip()
        if not node_name:
            continue
        status = str(sample.get("status") or "").strip().upper()
        if not status:
            continue
        raw_duration = sample.get("duration_ms")
        if isinstance(raw_duration, bool):
            continue
        try:
            duration_ms = float(raw_duration)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(duration_ms) or duration_ms < 0:
            continue
        completed_at = str(
            sample.get("completed_at") or ""
        ).strip()
        if not completed_at:
            continue
        try:
            datetime.fromisoformat(
                completed_at.replace("Z", "+00:00")
            )
        except ValueError:
            continue
        normalized.append({
            "node_name": node_name,
            "status": status,
            "duration_ms": duration_ms,
            "completed_at": completed_at,
        })
    return normalized


async def persist_agent_node_duration_samples(
    dsn: str,
    *,
    run_id: UUID,
    agent_execution_id: UUID,
    graph_name: str,
    samples: Sequence[Mapping[str, Any]],
) -> bool:
    if not samples:
        return False
    try:
        async with await psycopg.AsyncConnection.connect(
            dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            return await AgentExecutionRepository(
            ).record_node_duration_samples(
                conn,
                run_id=run_id,
                agent_execution_id=agent_execution_id,
                graph_name=graph_name,
                samples=samples,
            )
    except Exception:
        logger.warning(
            "agent node duration samples persistence failed",
            exc_info=True,
        )
        return False


def _require_executable_request(
    request: ToolOperationRequest,
) -> None:
    if (
        not isinstance(request, ToolOperationRequest)
        or request.tool.effect_class
        not in {
            TOOL_EFFECT_READ_ONLY,
            TOOL_EFFECT_IDEMPOTENT_WRITE,
        }
    ):
        raise AgentExecutionError(
            TOOL_REGISTRATION_INVALID,
            "tool operation is not executable in an agent",
        )


def _require_active_execution(
    execution: AgentExecutionRecord,
) -> None:
    if execution.status != AGENT_EXECUTION_STATUS_ACTIVE:
        raise AgentExecutionError(
            "RUN_STATE_CONFLICT",
            "agent execution is not ACTIVE",
        )


async def _lock_run_for_lease(
    conn: psycopg.AsyncConnection,
    run_id: UUID,
    lease: RunLeaseFence,
    *,
    for_update: bool,
) -> Mapping[str, Any]:
    lock = "FOR UPDATE OF r" if for_update else "FOR SHARE OF r"
    row = await (
        await conn.execute(
            f"""
            SELECT r.run_id, r.state, r.lease_owner, r.lease_epoch,
                   r.cancel_requested_at, r.result_version,
                   r.agent_execution_mode,
                   rel.status AS release_status,
                   rel.revoked_at AS release_revoked_at
            FROM run r
            JOIN release rel
              ON rel.release_id = r.release_id
            WHERE r.run_id = %s
            {lock}
            """,
            (run_id,),
        )
    ).fetchone()
    if row is None:
        raise AgentExecutionError(
            AGENT_EXECUTION_FENCED,
            "agent execution run is missing",
        )
    if row["agent_execution_mode"] != AGENT_EXECUTION_MODE_DURABLE:
        raise AgentExecutionError(
            "AGENT_EXECUTION_MODE_INVALID",
            "run is not in DURABLE agent execution mode",
        )
    if (
        row["state"] != "RUNNING"
        or row["lease_owner"] != lease.lease_owner
        or int(row["lease_epoch"]) != lease.lease_epoch
        or row["cancel_requested_at"] is not None
    ):
        raise AgentExecutionError(
            AGENT_EXECUTION_FENCED,
            "run lease does not own agent execution",
        )
    if (
        row["release_status"] not in {"PUBLISHED", "STAGING"}
        or row["release_revoked_at"] is not None
    ):
        raise AgentExecutionError(
            "RELEASE_REVOKED",
            "run release is revoked or unavailable",
        )
    return row


async def _lock_execution_for_lease(
    conn: psycopg.AsyncConnection,
    agent_execution_id: UUID,
    lease: RunLeaseFence,
) -> AgentExecutionRecord:
    row = await (
        await conn.execute(
            """
            SELECT execution.*,
                   run.state AS run_state,
                   run.lease_owner,
                   run.lease_epoch,
                   run.cancel_requested_at,
                   run.result_version AS run_result_version,
                   run.agent_execution_mode,
                   release.status AS release_status,
                   release.revoked_at AS release_revoked_at
            FROM run_agent_execution execution
            JOIN run
              ON run.run_id = execution.run_id
            JOIN release
              ON release.release_id = run.release_id
            WHERE execution.agent_execution_id = %s
            FOR UPDATE OF execution FOR SHARE OF run
            """,
            (agent_execution_id,),
        )
    ).fetchone()
    if row is None:
        raise AgentExecutionError(
            AGENT_EXECUTION_FENCED,
            "agent execution is missing",
        )
    if row["agent_execution_mode"] != AGENT_EXECUTION_MODE_DURABLE:
        raise AgentExecutionError(
            "AGENT_EXECUTION_MODE_INVALID",
            "run is not in DURABLE agent execution mode",
        )
    if (
        row["run_state"] != "RUNNING"
        or row["lease_owner"] != lease.lease_owner
        or int(row["lease_epoch"]) != lease.lease_epoch
        or row["cancel_requested_at"] is not None
    ):
        raise AgentExecutionError(
            AGENT_EXECUTION_FENCED,
            "run lease does not own agent execution",
        )
    if (
        row["release_status"] not in {"PUBLISHED", "STAGING"}
        or row["release_revoked_at"] is not None
    ):
        raise AgentExecutionError(
            "RELEASE_REVOKED",
            "run release is revoked or unavailable",
        )
    record = _execution_from_row(row)
    _validate_run_result_version(
        row,
        record.result_version,
        result_key="run_result_version",
    )
    return record


def _validate_run_result_version(
    run_row: Mapping[str, Any],
    result_version: UUID,
    *,
    result_key: str = "result_version",
) -> None:
    existing = run_row.get(result_key)
    if existing is not None and existing != result_version:
        raise AgentExecutionError(
            "AGENT_EXECUTION_IDENTITY_MISMATCH",
            "run result_version does not match agent execution",
        )


def _sha256_hex(value: Any, *, label: str) -> str:
    text = str(value or "").strip()
    if (
        len(text) != 64
        or any(character not in "0123456789abcdef" for character in text)
    ):
        raise AgentExecutionError(
            TOOL_RESULT_INVALID,
            f"{label} must be 64 lowercase hex characters",
        )
    return text


def _execution_from_row(
    row: Mapping[str, Any],
) -> AgentExecutionRecord:
    return AgentExecutionRecord(
        agent_execution_id=row["agent_execution_id"],
        run_id=row["run_id"],
        graph_name=str(row["graph_name"]),
        graph_version=str(row["graph_version"]),
        state_schema_version=str(
            row["state_schema_version"]
        ),
        input_sha256=str(row["input_sha256"]).strip(),
        result_version=row["result_version"],
        checkpoint_thread_id=str(
            row["checkpoint_thread_id"]
        ),
        status=str(row["status"]),
        result_sha256=(
            str(row["result_sha256"]).strip()
            if row["result_sha256"] is not None
            else None
        ),
        terminal_reason=(
            str(row["terminal_reason"])
            if row["terminal_reason"] is not None
            else None
        ),
        resume_count=int(row["resume_count"]),
        last_resumed_at=row["last_resumed_at"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
        updated_at=row["updated_at"],
    )


def _operation_from_row(
    row: Mapping[str, Any],
) -> ToolOperationRecord:
    payload = row["result_payload"]
    return ToolOperationRecord(
        agent_execution_id=row["agent_execution_id"],
        operation_id=str(row["operation_id"]).strip(),
        node_name=str(row["node_name"]),
        decision_round=int(row["decision_round"]),
        call_ordinal=int(row["call_ordinal"]),
        tool_name=str(row["tool_name"]),
        tool_version=str(row["tool_version"]),
        effect_class=str(row["effect_class"]),
        request_hash=str(row["request_hash"]).strip(),
        result_schema_version=str(
            row["result_schema_version"]
        ),
        result_payload=(
            dict(payload)
            if isinstance(payload, Mapping)
            else None
        ),
        result_sha256=(
            str(row["result_sha256"]).strip()
            if row["result_sha256"] is not None
            else None
        ),
        status=str(row["status"]),
        attempt_count=int(row["attempt_count"]),
        last_lease_epoch=int(row["last_lease_epoch"]),
        error_code=(
            str(row["error_code"])
            if row["error_code"] is not None
            else None
        ),
        started_at=row["started_at"],
        completed_at=row["completed_at"],
    )


async def create_or_load_agent_execution(
    conn: psycopg.AsyncConnection,
    *,
    run_id: UUID,
    graph_name: str,
    graph_version: str,
    state_schema_version: str,
    input_payload: Mapping[str, Any],
    lease: RunLeaseFence,
    result_version: UUID | None = None,
) -> tuple[AgentExecutionRecord, bool]:
    return await AgentExecutionRepository().create_or_load_execution(
        conn,
        run_id=run_id,
        graph_name=graph_name,
        graph_version=graph_version,
        state_schema_version=state_schema_version,
        input_payload=input_payload,
        lease=lease,
        result_version=result_version,
    )


async def execution_input_sha256(
    input_payload: Mapping[str, Any],
) -> str:
    return agent_execution_input_sha256(input_payload)
