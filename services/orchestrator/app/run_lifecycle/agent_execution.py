"""持久化 Agent 执行身份、JSON 状态与工具幂等契约。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
from typing import Any
from uuid import UUID, uuid4

from app.run_lifecycle.models import RunLifecycleError


AGENT_EXECUTION_MODE_DURABLE = "DURABLE"
AGENT_STATE_SCHEMA_VERSION = "agent-state-v1"
AGENT_GRAPH_REPORT_EXPLANATION = "report_explanation_agent"
AGENT_GRAPH_POLICY_ANSWER = "policy_answer_agent"
AGENT_GRAPH_VERSION_V1 = "v1"
AGENT_EXECUTION_STATUS_ACTIVE = "ACTIVE"
AGENT_EXECUTION_STATUS_COMPLETED = "COMPLETED"
AGENT_EXECUTION_STATUS_FAILED = "FAILED"
AGENT_EXECUTION_STATUS_CANCELLED = "CANCELLED"
AGENT_EXECUTION_STATUSES = frozenset({
    AGENT_EXECUTION_STATUS_ACTIVE,
    AGENT_EXECUTION_STATUS_COMPLETED,
    AGENT_EXECUTION_STATUS_FAILED,
    AGENT_EXECUTION_STATUS_CANCELLED,
})

TOOL_EFFECT_READ_ONLY = "READ_ONLY"
TOOL_EFFECT_IDEMPOTENT_WRITE = "IDEMPOTENT_WRITE"
TOOL_EFFECT_NON_IDEMPOTENT_WRITE = "NON_IDEMPOTENT_WRITE"
TOOL_EFFECT_CLASSES = frozenset({
    TOOL_EFFECT_READ_ONLY,
    TOOL_EFFECT_IDEMPOTENT_WRITE,
    TOOL_EFFECT_NON_IDEMPOTENT_WRITE,
})
EXECUTABLE_TOOL_EFFECT_CLASSES = frozenset({
    TOOL_EFFECT_READ_ONLY,
    TOOL_EFFECT_IDEMPOTENT_WRITE,
})

TOOL_OPERATION_IN_PROGRESS = "IN_PROGRESS"
TOOL_OPERATION_SUCCEEDED = "SUCCEEDED"
TOOL_OPERATION_REJECTED = "REJECTED"
TOOL_OPERATION_FAILED = "FAILED"
TOOL_OPERATION_TERMINAL_STATUSES = frozenset({
    TOOL_OPERATION_SUCCEEDED,
    TOOL_OPERATION_REJECTED,
    TOOL_OPERATION_FAILED,
})
TOOL_OPERATION_STATUSES = frozenset({
    TOOL_OPERATION_IN_PROGRESS,
    *TOOL_OPERATION_TERMINAL_STATUSES,
})

AGENT_TOOL_REPORT_OVERVIEW = "get_report_overview"
AGENT_TOOL_CANDIDATE_BUNDLE = "get_candidate_explanation_bundle"
AGENT_TOOL_POLICY_SEARCH = "search_bound_policy"
AGENT_TOOL_EVIDENCE_DETAIL = "get_evidence_detail"
AGENT_TOOL_VERSION_V1 = "v1"
AGENT_TOOL_RESULT_SCHEMA_V1 = "report-fact-bundle-v1"

AGENT_EXECUTION_MODE_INVALID = "AGENT_EXECUTION_MODE_INVALID"
AGENT_EXECUTION_IDENTITY_MISMATCH = (
    "AGENT_EXECUTION_IDENTITY_MISMATCH"
)
AGENT_EXECUTION_FENCED = "AGENT_EXECUTION_FENCED"
AGENT_CHECKPOINT_INCOMPATIBLE = "AGENT_CHECKPOINT_INCOMPATIBLE"
AGENT_CHECKPOINT_MISSING = "AGENT_CHECKPOINT_MISSING"
AGENT_STATE_INVALID = "AGENT_STATE_INVALID"
TOOL_REGISTRATION_INVALID = "TOOL_REGISTRATION_INVALID"
TOOL_OPERATION_CONFLICT = "TOOL_OPERATION_CONFLICT"
TOOL_OPERATION_PENDING_RECONCILIATION = (
    "TOOL_OPERATION_PENDING_RECONCILIATION"
)
TOOL_OPERATION_MISSING = "TOOL_OPERATION_MISSING"
TOOL_RESULT_INVALID = "TOOL_RESULT_INVALID"
AGENT_CALL_IN_PROGRESS = "CALL_IN_PROGRESS"

_MAX_JSON_DEPTH = 64


class AgentExecutionError(RunLifecycleError):
    """持久化 Agent 执行的稳定失败原因。"""


class AgentCallInProgress(RunLifecycleError):
    """同一逻辑 LLM 调用仍在执行，当前 worker 应释放租约退避。"""


def _require(condition: bool, reason: str, message: str) -> None:
    if not condition:
        raise AgentExecutionError(reason, message)


def _token(value: Any, *, label: str, reason: str) -> str:
    text = str(value or "").strip()
    _require(bool(text), reason, f"{label} is required")
    return text


def _sha256_hex(value: Any, *, label: str, reason: str) -> str:
    text = str(value or "").strip()
    _require(
        len(text) == 64
        and all(character in "0123456789abcdef" for character in text),
        reason,
        f"{label} must be 64 lowercase hex characters",
    )
    return text


def _normalize_json_value(
    value: Any,
    *,
    label: str,
    reason: str,
    depth: int = 0,
) -> Any:
    _require(
        depth <= _MAX_JSON_DEPTH,
        reason,
        f"{label} exceeds maximum JSON depth",
    )
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        _require(
            math.isfinite(value),
            reason,
            f"{label} must not contain NaN or infinity",
        )
        return value
    if isinstance(value, list):
        return [
            _normalize_json_value(
                item,
                label=f"{label}[{index}]",
                reason=reason,
                depth=depth + 1,
            )
            for index, item in enumerate(value)
        ]
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            _require(
                isinstance(key, str),
                reason,
                f"{label} object keys must be strings",
            )
            normalized[key] = _normalize_json_value(
                item,
                label=f"{label}.{key}",
                reason=reason,
                depth=depth + 1,
            )
        return normalized
    raise AgentExecutionError(
        reason,
        f"{label} must contain only JSON-safe values",
    )


def _canonical_json(
    value: Any,
    *,
    label: str,
    reason: str,
) -> str:
    normalized = _normalize_json_value(
        value,
        label=label,
        reason=reason,
    )
    return json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def sha256_json_value(
    value: Any,
    *,
    label: str = "value",
    reason: str = AGENT_STATE_INVALID,
) -> str:
    canonical = _canonical_json(
        value,
        label=label,
        reason=reason,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def encode_agent_state(state: Mapping[str, Any]) -> str:
    """把版本化 Agent state 规范化为不可变 JSON 文本。"""
    _require(
        isinstance(state, dict),
        AGENT_STATE_INVALID,
        "agent state must be a JSON object",
    )
    _require(
        state.get("schema_version") == AGENT_STATE_SCHEMA_VERSION,
        AGENT_CHECKPOINT_INCOMPATIBLE,
        "agent state schema_version is unsupported",
    )
    return _canonical_json(
        state,
        label="agent state",
        reason=AGENT_STATE_INVALID,
    )


def decode_agent_state(raw: str | bytes) -> dict[str, Any]:
    """解析并验证 `agent-state-v1`，拒绝对象图和非法 JSON。"""
    try:
        text = (
            raw.decode("utf-8")
            if isinstance(raw, bytes)
            else str(raw)
        )
        payload = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgentExecutionError(
            AGENT_STATE_INVALID,
            "agent state is not valid JSON",
        ) from exc
    _require(
        isinstance(payload, dict),
        AGENT_STATE_INVALID,
        "agent state must be a JSON object",
    )
    encode_agent_state(payload)
    return payload


def agent_execution_input_sha256(
    input_payload: Mapping[str, Any],
) -> str:
    _require(
        isinstance(input_payload, Mapping),
        AGENT_EXECUTION_IDENTITY_MISMATCH,
        "agent execution input must be an object",
    )
    return sha256_json_value(
        dict(input_payload),
        label="agent execution input",
        reason=AGENT_EXECUTION_IDENTITY_MISMATCH,
    )


def checkpoint_thread_id(agent_execution_id: UUID) -> str:
    return f"agent:{agent_execution_id}"


def agent_execution_mode_for_task(
    task_kind: str,
) -> str | None:
    """只有新建的受控 Agent 任务进入 DURABLE 模式。"""
    return (
        AGENT_EXECUTION_MODE_DURABLE
        if str(task_kind or "").strip()
        in {"POLICY_QA", "EXPLAIN_RESULT"}
        else None
    )


def agent_graph_name_for_task(task_kind: str) -> str:
    normalized = str(task_kind or "").strip()
    if normalized == "POLICY_QA":
        return AGENT_GRAPH_POLICY_ANSWER
    if normalized == "EXPLAIN_RESULT":
        return AGENT_GRAPH_REPORT_EXPLANATION
    raise AgentExecutionError(
        AGENT_EXECUTION_MODE_INVALID,
        "task_kind does not use a durable agent graph",
    )


def agent_execution_input_payload(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """从已持久化 run 行构造稳定的 Agent 输入身份摘要来源。"""
    def optional_text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def mapping(value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, Mapping) else {}

    parent_version = optional_text(
        row.get("parent_result_version")
    )
    confirmed_version = optional_text(
        row.get("confirmed_profile_version")
    )
    working_version = optional_text(
        row.get("working_profile_version")
    )
    return {
        "run_id": str(row.get("run_id") or ""),
        "session_id": str(row.get("session_id") or ""),
        "principal_id": str(
            row.get("principal_id") or ""
        ),
        "task_kind": str(row.get("task_kind") or ""),
        "release_id": str(row.get("release_id") or ""),
        "parent_result_version": parent_version or "",
        "working_profile_version": working_version or "",
        "confirmed_profile_version": confirmed_version or "",
        "data_revision_set_id": (
            optional_text(row.get("data_revision_set_id")) or ""
        ),
        "task_input": mapping(row.get("task_input")),
        "runtime_resolution": mapping(
            row.get("runtime_resolution")
        ),
    }


def agent_call_in_progress_delay_ms(
    lease_epoch: int,
) -> int:
    """按领取轮次给出 500ms 到 5s 的有界退避。"""
    _require(
        isinstance(lease_epoch, int)
        and not isinstance(lease_epoch, bool)
        and lease_epoch >= 0,
        AGENT_EXECUTION_FENCED,
        "lease_epoch must be a non-negative integer",
    )
    exponent = min(max(lease_epoch - 1, 0), 4)
    return min(500 * (2 ** exponent), 5000)


@dataclass(frozen=True, slots=True)
class AgentExecutionIdentity:
    agent_execution_id: UUID
    run_id: UUID
    graph_name: str
    graph_version: str
    state_schema_version: str
    input_sha256: str
    result_version: UUID
    checkpoint_thread_id: str

    def __post_init__(self) -> None:
        _require(
            isinstance(self.agent_execution_id, UUID)
            and isinstance(self.run_id, UUID)
            and isinstance(self.result_version, UUID),
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "agent execution identity UUID is invalid",
        )
        for field_name in (
            "graph_name",
            "graph_version",
            "state_schema_version",
        ):
            value = _token(
                getattr(self, field_name),
                label=field_name,
                reason=AGENT_EXECUTION_IDENTITY_MISMATCH,
            )
            object.__setattr__(self, field_name, value)
        _sha256_hex(
            self.input_sha256,
            label="input_sha256",
            reason=AGENT_EXECUTION_IDENTITY_MISMATCH,
        )
        _require(
            self.checkpoint_thread_id
            == checkpoint_thread_id(self.agent_execution_id),
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "checkpoint_thread_id does not match execution identity",
        )


def new_agent_execution_identity(
    *,
    run_id: UUID,
    graph_name: str,
    graph_version: str,
    state_schema_version: str,
    input_payload: Mapping[str, Any],
    result_version: UUID | None = None,
    agent_execution_id: UUID | None = None,
) -> AgentExecutionIdentity:
    execution_id = agent_execution_id or uuid4()
    _require(
        state_schema_version == AGENT_STATE_SCHEMA_VERSION,
        AGENT_CHECKPOINT_INCOMPATIBLE,
        "agent state_schema_version is unsupported",
    )
    return AgentExecutionIdentity(
        agent_execution_id=execution_id,
        run_id=run_id,
        graph_name=graph_name,
        graph_version=graph_version,
        state_schema_version=state_schema_version,
        input_sha256=agent_execution_input_sha256(input_payload),
        result_version=result_version or uuid4(),
        checkpoint_thread_id=checkpoint_thread_id(execution_id),
    )


@dataclass(frozen=True, slots=True)
class AgentExecutionRecord:
    agent_execution_id: UUID
    run_id: UUID
    graph_name: str
    graph_version: str
    state_schema_version: str
    input_sha256: str
    result_version: UUID
    checkpoint_thread_id: str
    status: str
    result_sha256: str | None
    terminal_reason: str | None
    resume_count: int
    last_resumed_at: datetime | None
    created_at: datetime
    completed_at: datetime | None
    updated_at: datetime

    @property
    def identity(self) -> AgentExecutionIdentity:
        return AgentExecutionIdentity(
            agent_execution_id=self.agent_execution_id,
            run_id=self.run_id,
            graph_name=self.graph_name,
            graph_version=self.graph_version,
            state_schema_version=self.state_schema_version,
            input_sha256=self.input_sha256,
            result_version=self.result_version,
            checkpoint_thread_id=self.checkpoint_thread_id,
        )


def validate_agent_execution_identity(
    record: AgentExecutionRecord,
    *,
    graph_name: str | None = None,
    graph_version: str | None = None,
    state_schema_version: str | None = None,
    input_sha256: str | None = None,
    result_version: UUID | None = None,
) -> None:
    if graph_name is not None:
        _require(
            record.graph_name == graph_name,
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "agent graph_name does not match",
        )
    for field_name, expected in (
        ("graph_version", graph_version),
        (
            "state_schema_version",
            state_schema_version,
        ),
    ):
        if expected is not None:
            _require(
                getattr(record, field_name) == expected,
                AGENT_CHECKPOINT_INCOMPATIBLE,
                f"agent {field_name} does not match",
            )
    if input_sha256 is not None:
        _require(
            record.input_sha256 == input_sha256,
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "agent execution input_sha256 does not match",
        )
    if result_version is not None:
        _require(
            record.result_version == result_version,
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "agent result_version does not match",
        )
    _require(
        record.checkpoint_thread_id
        == checkpoint_thread_id(record.agent_execution_id),
        AGENT_EXECUTION_IDENTITY_MISMATCH,
        "agent checkpoint_thread_id is invalid",
    )


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    tool_name: str
    tool_version: str
    effect_class: str
    result_schema_version: str
    max_result_bytes: int

    def __post_init__(self) -> None:
        for field_name in (
            "tool_name",
            "tool_version",
            "result_schema_version",
        ):
            value = _token(
                getattr(self, field_name),
                label=field_name,
                reason=TOOL_REGISTRATION_INVALID,
            )
            object.__setattr__(self, field_name, value)
        _require(
            self.effect_class in TOOL_EFFECT_CLASSES,
            TOOL_REGISTRATION_INVALID,
            "tool effect_class is unsupported",
        )
        _require(
            isinstance(self.max_result_bytes, int)
            and not isinstance(self.max_result_bytes, bool)
            and self.max_result_bytes > 0,
            TOOL_REGISTRATION_INVALID,
            "tool max_result_bytes must be positive",
        )

    def as_payload(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "tool_version": self.tool_version,
            "effect_class": self.effect_class,
            "result_schema_version": (
                self.result_schema_version
            ),
            "max_result_bytes": self.max_result_bytes,
        }


class AgentToolRegistry:
    """服务端独占的工具能力与效果类别注册表。"""

    def __init__(
        self,
        tools: tuple[ToolDefinition, ...] = (),
    ) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: ToolDefinition) -> None:
        _require(
            isinstance(tool, ToolDefinition),
            TOOL_REGISTRATION_INVALID,
            "tool definition is invalid",
        )
        existing = self._tools.get(tool.tool_name)
        if existing is not None and existing != tool:
            raise AgentExecutionError(
                TOOL_REGISTRATION_INVALID,
                f"tool registration conflicts: {tool.tool_name}",
            )
        self._tools[tool.tool_name] = tool

    def get(self, tool_name: str) -> ToolDefinition:
        normalized = str(tool_name or "").strip()
        tool = self._tools.get(normalized)
        _require(
            tool is not None,
            TOOL_REGISTRATION_INVALID,
            "agent tool is not registered",
        )
        return tool

    def require_executable(self, tool_name: str) -> ToolDefinition:
        tool = self.get(tool_name)
        _require(
            tool.effect_class in EXECUTABLE_TOOL_EFFECT_CLASSES,
            TOOL_REGISTRATION_INVALID,
            "non-idempotent write tool cannot run in an agent",
        )
        return tool

    def as_tuple(self) -> tuple[ToolDefinition, ...]:
        return tuple(
            self._tools[name]
            for name in sorted(self._tools)
        )


def default_agent_tool_registry() -> AgentToolRegistry:
    return AgentToolRegistry((
        ToolDefinition(
            tool_name=AGENT_TOOL_REPORT_OVERVIEW,
            tool_version=AGENT_TOOL_VERSION_V1,
            effect_class=TOOL_EFFECT_READ_ONLY,
            result_schema_version=AGENT_TOOL_RESULT_SCHEMA_V1,
            max_result_bytes=128 * 1024,
        ),
        ToolDefinition(
            tool_name=AGENT_TOOL_CANDIDATE_BUNDLE,
            tool_version=AGENT_TOOL_VERSION_V1,
            effect_class=TOOL_EFFECT_READ_ONLY,
            result_schema_version=AGENT_TOOL_RESULT_SCHEMA_V1,
            max_result_bytes=256 * 1024,
        ),
        ToolDefinition(
            tool_name=AGENT_TOOL_POLICY_SEARCH,
            tool_version=AGENT_TOOL_VERSION_V1,
            effect_class=TOOL_EFFECT_READ_ONLY,
            result_schema_version=AGENT_TOOL_RESULT_SCHEMA_V1,
            max_result_bytes=512 * 1024,
        ),
        ToolDefinition(
            tool_name=AGENT_TOOL_EVIDENCE_DETAIL,
            tool_version=AGENT_TOOL_VERSION_V1,
            effect_class=TOOL_EFFECT_READ_ONLY,
            result_schema_version=AGENT_TOOL_RESULT_SCHEMA_V1,
            max_result_bytes=512 * 1024,
        ),
    ))


@dataclass(frozen=True, slots=True)
class ToolOperationRequest:
    agent_execution_id: UUID
    node_name: str
    decision_round: int
    call_ordinal: int
    tool: ToolDefinition
    release_id: str
    arguments: Mapping[str, Any]

    def __post_init__(self) -> None:
        _require(
            isinstance(self.agent_execution_id, UUID),
            AGENT_EXECUTION_IDENTITY_MISMATCH,
            "agent_execution_id must be a UUID",
        )
        node_name = _token(
            self.node_name,
            label="node_name",
            reason=TOOL_REGISTRATION_INVALID,
        )
        object.__setattr__(self, "node_name", node_name)
        for field_name in ("decision_round", "call_ordinal"):
            value = getattr(self, field_name)
            _require(
                isinstance(value, int)
                and not isinstance(value, bool)
                and value >= 0,
                TOOL_REGISTRATION_INVALID,
                f"{field_name} must be a non-negative integer",
            )
        _require(
            isinstance(self.tool, ToolDefinition),
            TOOL_REGISTRATION_INVALID,
            "tool definition is invalid",
        )
        release_id = _token(
            self.release_id,
            label="release_id",
            reason=AGENT_EXECUTION_IDENTITY_MISMATCH,
        )
        object.__setattr__(self, "release_id", release_id)
        _require(
            isinstance(self.arguments, Mapping),
            TOOL_RESULT_INVALID,
            "tool arguments must be an object",
        )
        normalized_arguments = _normalize_json_value(
            dict(self.arguments),
            label="tool arguments",
            reason=TOOL_RESULT_INVALID,
        )
        object.__setattr__(
            self,
            "arguments",
            normalized_arguments,
        )

    @property
    def operation_id(self) -> str:
        return tool_operation_id(
            self.agent_execution_id,
            self.node_name,
            self.decision_round,
            self.call_ordinal,
        )

    @property
    def request_hash(self) -> str:
        return tool_request_hash(
            agent_execution_id=self.agent_execution_id,
            node_name=self.node_name,
            decision_round=self.decision_round,
            call_ordinal=self.call_ordinal,
            tool=self.tool,
            release_id=self.release_id,
            arguments=self.arguments,
        )


def tool_operation_id(
    agent_execution_id: UUID,
    node_name: str,
    decision_round: int,
    call_ordinal: int,
) -> str:
    _require(
        isinstance(agent_execution_id, UUID),
        TOOL_REGISTRATION_INVALID,
        "agent_execution_id must be a UUID",
    )
    node = _token(
        node_name,
        label="node_name",
        reason=TOOL_REGISTRATION_INVALID,
    )
    for field_name, value in (
        ("decision_round", decision_round),
        ("call_ordinal", call_ordinal),
    ):
        _require(
            isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 0,
            TOOL_REGISTRATION_INVALID,
            f"{field_name} must be a non-negative integer",
        )
    return sha256_json_value(
        [
            str(agent_execution_id),
            node,
            int(decision_round),
            int(call_ordinal),
        ],
        label="tool operation identity",
        reason=TOOL_REGISTRATION_INVALID,
    )


def tool_request_hash(
    *,
    agent_execution_id: UUID,
    node_name: str,
    decision_round: int,
    call_ordinal: int,
    tool: ToolDefinition,
    release_id: str,
    arguments: Mapping[str, Any],
) -> str:
    request = ToolOperationRequest(
        agent_execution_id=agent_execution_id,
        node_name=node_name,
        decision_round=decision_round,
        call_ordinal=call_ordinal,
        tool=tool,
        release_id=release_id,
        arguments=arguments,
    )
    _require(
        request.tool.effect_class
        in EXECUTABLE_TOOL_EFFECT_CLASSES,
        TOOL_REGISTRATION_INVALID,
        "non-idempotent write tool cannot run in an agent",
    )
    return sha256_json_value(
        {
            "tool_name": request.tool.tool_name,
            "tool_version": request.tool.tool_version,
            "effect_class": request.tool.effect_class,
            "result_schema_version": (
                request.tool.result_schema_version
            ),
            "release_id": request.release_id,
            "arguments": dict(request.arguments),
        },
        label="tool request",
        reason=TOOL_RESULT_INVALID,
    )


def normalize_tool_result(
    payload: Mapping[str, Any],
    *,
    tool: ToolDefinition,
) -> tuple[dict[str, Any], str, int]:
    _require(
        isinstance(payload, Mapping),
        TOOL_RESULT_INVALID,
        "tool result must be an object",
    )
    normalized = _normalize_json_value(
        dict(payload),
        label="tool result",
        reason=TOOL_RESULT_INVALID,
    )
    _require(
        isinstance(normalized, dict),
        TOOL_RESULT_INVALID,
        "tool result must be an object",
    )
    canonical = _canonical_json(
        normalized,
        label="tool result",
        reason=TOOL_RESULT_INVALID,
    )
    encoded = canonical.encode("utf-8")
    _require(
        len(encoded) <= tool.max_result_bytes,
        TOOL_RESULT_INVALID,
        "tool result exceeds registered size limit",
    )
    return (
        normalized,
        hashlib.sha256(encoded).hexdigest(),
        len(encoded),
    )


@dataclass(frozen=True, slots=True)
class ToolOperationRecord:
    agent_execution_id: UUID
    operation_id: str
    node_name: str
    decision_round: int
    call_ordinal: int
    tool_name: str
    tool_version: str
    effect_class: str
    request_hash: str
    result_schema_version: str
    result_payload: dict[str, Any] | None
    result_sha256: str | None
    status: str
    attempt_count: int
    last_lease_epoch: int
    error_code: str | None
    started_at: datetime
    completed_at: datetime | None
