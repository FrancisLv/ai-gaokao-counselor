"""稳定、低基数的运行时指标；标签只能由本模块写入。"""
from __future__ import annotations

import math
import re
import threading
import time

from opentelemetry import metrics


METRIC_OTHER = "other"

RUN_SUBMITTED_TOTAL = "run_submitted_total"
RUN_QUEUE_REJECTIONS_TOTAL = "run_queue_rejections_total"
RUN_TERMINAL_TOTAL = "run_terminal_total"
RUN_QUEUE_WAIT_SECONDS = "run_queue_wait_seconds"
RUN_ACTIVE_EXECUTION_SECONDS = "run_active_execution_seconds"
AGENT_NODE_DURATION_SECONDS = "agent_node_duration_seconds"
AGENT_TOOL_CALLS_TOTAL = "agent_tool_calls_total"
AGENT_MODEL_CALLS_TOTAL = "agent_model_calls_total"
AGENT_RECOVERY_TOTAL = "agent_recovery_total"
AGENT_RECOVERY_SERIES_START_TIME_SECONDS = (
    "agent_recovery_series_start_time_seconds"
)
AGENT_DEGRADED_TOTAL = "agent_degraded_total"
LLM_PROVIDER_ATTEMPTS_TOTAL = "llm_provider_attempts_total"
LLM_PROVIDER_COST_MICRO_CNY_TOTAL = (
    "llm_provider_cost_micro_cny_total"
)
LLM_PROVIDER_TOKENS_TOTAL = "llm_provider_tokens_total"
LLM_BUDGET_REJECTIONS_TOTAL = "llm_budget_rejections_total"
LLM_BUDGET_REJECTIONS_SERIES_START_TIME_SECONDS = (
    "llm_budget_rejections_series_start_time_seconds"
)
LLM_RECONCILIATION_PENDING = "llm_reconciliation_pending"
ELIGIBILITY_GATE_RESULTS_TOTAL = "eligibility_gate_results_total"
POLICY_ANSWER_TOTAL = "policy_answer_total"
RUN_QUEUE_WAIT_SERIES_START_TIME_SECONDS = (
    "run_queue_wait_series_start_time_seconds"
)
RUN_ACTIVE_EXECUTION_SERIES_START_TIME_SECONDS = (
    "run_active_execution_series_start_time_seconds"
)
AGENT_NODE_DURATION_SERIES_START_TIME_SECONDS = (
    "agent_node_duration_series_start_time_seconds"
)

HISTOGRAM_BUCKETS = (
    0.1,
    0.2,
    0.25,
    0.3,
    0.4,
    0.5,
    0.75,
    1,
    1.5,
    2,
    2.5,
    3,
    4,
    5,
    6,
    7,
    8,
    10,
    12,
    15,
    20,
    25,
    30,
    60,
    120,
    300,
    600,
)

_TASK_KINDS = frozenset({
    "GENERATE_PLAN",
    "REVISE_PLAN",
    "EXPLAIN_RESULT",
    "POLICY_QA",
})
_RUN_STATES = frozenset({
    "SUCCEEDED",
    "FAILED",
    "CANCELLED",
    "EXPIRED",
    "STALE",
    "BLOCKED",
})
_GRAPH_NAMES = frozenset({
    "report_explanation_agent",
    "policy_answer_agent",
    "run_lifecycle",
})
_NODE_NAMES = frozenset({
    "prepare",
    "plan",
    "execute_tools",
    "compose_answer",
    "finalize",
})
_OPERATION_STATUSES = frozenset({
    "SUCCEEDED",
    "FAILED",
    "REJECTED",
    "UNKNOWN",
})
_TOOL_NAMES = frozenset({
    "get_report_overview",
    "get_candidate_explanation_bundle",
    "search_bound_policy",
    "get_evidence_detail",
})
_EFFECT_CLASSES = frozenset({
    "READ_ONLY",
    "IDEMPOTENT_WRITE",
    "NON_IDEMPOTENT_WRITE",
})
_TOOL_STATUSES = frozenset({
    "SUCCEEDED",
    "FAILED",
    "REJECTED",
    "IN_PROGRESS",
})
_MODEL_ROLES = frozenset({
    "profile",
    "report",
    "report_explain",
    "verify",
    "policy_qa",
    "rule_extract",
    "rule_prefilter",
    "rule_audit",
    "rule_binding_suggest",
})
_MODEL_CALL_STATUSES = frozenset({
    "SUCCEEDED",
    "FAILED",
    "CACHE_HIT",
    "REPLAYED",
})
_MODEL_IDS = frozenset({
    "deepseek-v4-pro",
    "deepseek-flash",
})
_PROVIDER_STATUSES = frozenset({
    "SUCCEEDED",
    "RETRYABLE_FAILURE",
    "FAILED",
    "NO_CHARGE",
    "PENDING_RECONCILIATION",
    "REJECTED",
    "BUDGET_OVERRUN",
})
_PROVIDERS = frozenset({
    "deepseek",
    "fixture",
})
_BUDGET_REASONS = frozenset({
    "BUDGET_EXCEEDED",
    "BUDGET_OVERRUN",
    "BUDGET_EXHAUSTED",
})
_RECONCILIATION_REASONS = frozenset({
    "RECONCILIATION_REQUIRED",
    "PROVIDER_TIMEOUT",
    "STREAM_INTERRUPTED",
})
_ELIGIBILITY_STATUSES = frozenset({
    "COMPLETE",
    "PARTIAL",
    "BLOCKED",
    "ERROR",
    "UNKNOWN",
})
_POLICY_ANSWER_MODES = frozenset({
    "DETERMINISTIC",
    "LLM_ASSISTED",
    "DETERMINISTIC_FALLBACK",
})
_POLICY_ANSWER_STATUSES = frozenset({
    "ANSWERED",
    "PARTIAL_ANSWERED",
    "INSUFFICIENT_EVIDENCE",
    "CLARIFICATION_REQUIRED",
    "DECLINED",
    "HANDOFF_REQUIRED",
    "OUT_OF_SCOPE",
    "REFUSED",
    "FAILED",
})
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

_METER = metrics.get_meter("ai-gaokao-counselor")
_RUN_QUEUE_WAIT_SERIES_START_TIME = _METER.create_gauge(
    RUN_QUEUE_WAIT_SERIES_START_TIME_SECONDS,
    unit="s",
    description="first queue-wait observation time for a series",
)
_RUN_ACTIVE_EXECUTION_SERIES_START_TIME = _METER.create_gauge(
    RUN_ACTIVE_EXECUTION_SERIES_START_TIME_SECONDS,
    unit="s",
    description="first active-execution observation time for a series",
)
_AGENT_NODE_DURATION_SERIES_START_TIME = _METER.create_gauge(
    AGENT_NODE_DURATION_SERIES_START_TIME_SECONDS,
    unit="s",
    description="first agent-node observation time for a series",
)
_AGENT_RECOVERY_SERIES_START_TIME = _METER.create_gauge(
    AGENT_RECOVERY_SERIES_START_TIME_SECONDS,
    unit="s",
    description="first recovery observation time for a series",
)
_RUN_SUBMITTED = _METER.create_counter(
    RUN_SUBMITTED_TOTAL,
    description="accepted runs",
)
_RUN_QUEUE_REJECTIONS = _METER.create_counter(
    RUN_QUEUE_REJECTIONS_TOTAL,
    description="run admission rejections",
)
_RUN_TERMINAL = _METER.create_counter(
    RUN_TERMINAL_TOTAL,
    description="terminal run transitions",
)
_RUN_QUEUE_WAIT = _METER.create_histogram(
    RUN_QUEUE_WAIT_SECONDS,
    unit="s",
    description="QUEUED to first claim latency",
    explicit_bucket_boundaries_advisory=HISTOGRAM_BUCKETS,
)
_RUN_ACTIVE_EXECUTION = _METER.create_histogram(
    RUN_ACTIVE_EXECUTION_SECONDS,
    unit="s",
    description="active execution latency",
    explicit_bucket_boundaries_advisory=HISTOGRAM_BUCKETS,
)
_AGENT_NODE_DURATION = _METER.create_histogram(
    AGENT_NODE_DURATION_SECONDS,
    unit="s",
    description="durable agent node duration",
    explicit_bucket_boundaries_advisory=HISTOGRAM_BUCKETS,
)
_AGENT_TOOL_CALLS = _METER.create_counter(
    AGENT_TOOL_CALLS_TOTAL,
    description="durable agent tool terminal results",
)
_AGENT_MODEL_CALLS = _METER.create_counter(
    AGENT_MODEL_CALLS_TOTAL,
    description="agent logical model calls",
)
_AGENT_RECOVERY = _METER.create_counter(
    AGENT_RECOVERY_TOTAL,
    description="real worker recoveries",
)
_AGENT_DEGRADED = _METER.create_counter(
    AGENT_DEGRADED_TOTAL,
    description="degraded agent outcomes",
)
_LLM_PROVIDER_ATTEMPTS = _METER.create_counter(
    LLM_PROVIDER_ATTEMPTS_TOTAL,
    description="LLM provider attempts",
)
_LLM_PROVIDER_COST = _METER.create_counter(
    LLM_PROVIDER_COST_MICRO_CNY_TOTAL,
    description="settled provider cost in micro CNY",
)
_LLM_PROVIDER_TOKENS = _METER.create_counter(
    LLM_PROVIDER_TOKENS_TOTAL,
    description="settled provider tokens",
)
_LLM_BUDGET_REJECTIONS = _METER.create_counter(
    LLM_BUDGET_REJECTIONS_TOTAL,
    description="LLM budget rejections",
)
_LLM_BUDGET_REJECTIONS_SERIES_START_TIME = _METER.create_gauge(
    LLM_BUDGET_REJECTIONS_SERIES_START_TIME_SECONDS,
    unit="s",
    description="first budget rejection observation time for a series",
)
_LLM_RECONCILIATION_PENDING_GAUGE = _METER.create_gauge(
    LLM_RECONCILIATION_PENDING,
    description="provider attempts pending reconciliation",
)
_ELIGIBILITY_GATE_RESULTS = _METER.create_counter(
    ELIGIBILITY_GATE_RESULTS_TOTAL,
    description="eligibility gate results",
)
_POLICY_ANSWER = _METER.create_counter(
    POLICY_ANSWER_TOTAL,
    description="policy answers by generation mode and status",
)

_RECONCILIATION_LOCK = threading.Lock()
_RECONCILIATION_COUNTS: dict[str, int] = {}
_SERIES_START_LOCK = threading.Lock()
_RUN_QUEUE_WAIT_SERIES_START: dict[tuple[str], float] = {}
_RUN_ACTIVE_EXECUTION_SERIES_START: dict[
    tuple[str, str],
    float,
] = {}
_AGENT_NODE_DURATION_SERIES_START: dict[
    tuple[str, str, str],
    float,
] = {}
_AGENT_RECOVERY_SERIES_START: dict[
    tuple[str, str],
    float,
] = {}
_LLM_BUDGET_REJECTIONS_SERIES_START: dict[
    tuple[str],
    float,
] = {}


def _normalize_known(value, allowed, *, upper=False) -> str:
    normalized = str(value or "").strip()
    if upper:
        normalized = normalized.upper()
    return normalized if normalized in allowed else METRIC_OTHER


def _normalize_identifier(value, *, upper=False) -> str:
    normalized = str(value or "").strip()
    if upper:
        normalized = normalized.upper()
    if not _IDENTIFIER_PATTERN.fullmatch(normalized):
        return METRIC_OTHER
    return normalized


def _non_negative(value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number >= 0 else 0.0


def _record_series_start(
    store: dict[tuple[str, ...], float],
    key: tuple[str, ...],
    instrument,
    attributes: dict[str, str],
) -> None:
    with _SERIES_START_LOCK:
        started_at = store.get(key)
        if started_at is None:
            started_at = time.time()
            store[key] = started_at
    instrument.set(started_at, attributes)


def record_run_submitted(task_kind: str) -> None:
    _RUN_SUBMITTED.add(
        1,
        {
            "task_kind": _normalize_known(
                task_kind,
                _TASK_KINDS,
                upper=True,
            )
        },
    )


def record_run_queue_rejection(
    task_kind: str,
    reason: str,
) -> None:
    _RUN_QUEUE_REJECTIONS.add(
        1,
        {
            "task_kind": _normalize_known(
                task_kind,
                _TASK_KINDS,
                upper=True,
            ),
            "reason": _normalize_known(
                reason,
                {
                    "GLOBAL_QUEUE_FULL",
                    "PRINCIPAL_ACTIVE_LIMIT",
                },
                upper=True,
            ),
        },
    )


def record_run_terminal(
    task_kind: str,
    state: str,
    terminal_reason: str,
) -> None:
    _RUN_TERMINAL.add(
        1,
        {
            "task_kind": _normalize_known(
                task_kind,
                _TASK_KINDS,
                upper=True,
            ),
            "state": _normalize_known(
                state,
                _RUN_STATES,
                upper=True,
            ),
            "terminal_reason": _normalize_identifier(
                terminal_reason,
                upper=True,
            ),
        },
    )


def record_run_queue_wait(
    task_kind: str,
    seconds: float,
) -> None:
    attributes = {
        "task_kind": _normalize_known(
            task_kind,
            _TASK_KINDS,
            upper=True,
        )
    }
    _record_series_start(
        _RUN_QUEUE_WAIT_SERIES_START,
        (attributes["task_kind"],),
        _RUN_QUEUE_WAIT_SERIES_START_TIME,
        attributes,
    )
    _RUN_QUEUE_WAIT.record(
        _non_negative(seconds),
        attributes,
    )


def record_run_active_execution(
    task_kind: str,
    state: str,
    seconds: float,
) -> None:
    attributes = {
        "task_kind": _normalize_known(
            task_kind,
            _TASK_KINDS,
            upper=True,
        ),
        "state": _normalize_known(
            state,
            _RUN_STATES,
            upper=True,
        ),
    }
    _record_series_start(
        _RUN_ACTIVE_EXECUTION_SERIES_START,
        (
            attributes["task_kind"],
            attributes["state"],
        ),
        _RUN_ACTIVE_EXECUTION_SERIES_START_TIME,
        attributes,
    )
    _RUN_ACTIVE_EXECUTION.record(
        _non_negative(seconds),
        attributes,
    )


def record_agent_node_duration(
    graph_name: str,
    node_name: str,
    status: str,
    seconds: float,
) -> None:
    attributes = {
        "graph_name": _normalize_known(
            graph_name,
            _GRAPH_NAMES,
        ),
        "node_name": _normalize_known(
            node_name,
            _NODE_NAMES,
        ),
        "status": _normalize_known(
            status,
            _OPERATION_STATUSES,
            upper=True,
        ),
    }
    _record_series_start(
        _AGENT_NODE_DURATION_SERIES_START,
        (
            attributes["graph_name"],
            attributes["node_name"],
            attributes["status"],
        ),
        _AGENT_NODE_DURATION_SERIES_START_TIME,
        attributes,
    )
    _AGENT_NODE_DURATION.record(
        _non_negative(seconds),
        attributes,
    )


def record_agent_tool_call(
    tool_name: str,
    effect_class: str,
    status: str,
) -> None:
    _AGENT_TOOL_CALLS.add(
        1,
        {
            "tool_name": _normalize_known(
                tool_name,
                _TOOL_NAMES,
            ),
            "effect_class": _normalize_known(
                effect_class,
                _EFFECT_CLASSES,
                upper=True,
            ),
            "status": _normalize_known(
                status,
                _TOOL_STATUSES,
                upper=True,
            ),
        },
    )


def record_agent_model_call(
    role: str,
    model_id: str,
    status: str,
) -> None:
    _AGENT_MODEL_CALLS.add(
        1,
        {
            "model_role": _normalize_known(
                role,
                _MODEL_ROLES,
            ),
            "model_id": _normalize_known(
                model_id,
                _MODEL_IDS,
            ),
            "status": _normalize_known(
                status,
                _MODEL_CALL_STATUSES,
                upper=True,
            ),
        },
    )


def record_agent_recovery(
    graph_name: str,
    reason: str,
) -> None:
    attributes = {
        "graph_name": _normalize_known(
            graph_name,
            _GRAPH_NAMES,
        ),
        "reason": _normalize_identifier(
            reason,
            upper=True,
        ),
    }
    _record_series_start(
        _AGENT_RECOVERY_SERIES_START,
        (
            attributes["graph_name"],
            attributes["reason"],
        ),
        _AGENT_RECOVERY_SERIES_START_TIME,
        attributes,
    )
    _AGENT_RECOVERY.add(
        1,
        attributes,
    )


def record_agent_degraded(
    task_kind: str,
    reason: str,
) -> None:
    _AGENT_DEGRADED.add(
        1,
        {
            "task_kind": _normalize_known(
                task_kind,
                _TASK_KINDS,
                upper=True,
            ),
            "reason": _normalize_identifier(
                reason,
                upper=True,
            ),
        },
    )


def record_policy_answer(
    answer_mode: str,
    status: str,
) -> None:
    _POLICY_ANSWER.add(
        1,
        {
            "answer_mode": _normalize_known(
                answer_mode,
                _POLICY_ANSWER_MODES,
                upper=True,
            ),
            "status": _normalize_known(
                status,
                _POLICY_ANSWER_STATUSES,
                upper=True,
            ),
        },
    )


def record_llm_provider_attempt(
    role: str,
    model_id: str,
    provider: str,
    status: str,
) -> None:
    _LLM_PROVIDER_ATTEMPTS.add(
        1,
        {
            "model_role": _normalize_known(role, _MODEL_ROLES),
            "model_id": _normalize_known(
                model_id,
                _MODEL_IDS,
            ),
            "provider": _normalize_known(
                str(provider or "").strip().lower(),
                _PROVIDERS,
            ),
            "status": _normalize_known(
                status,
                _PROVIDER_STATUSES,
                upper=True,
            ),
        },
    )


def record_llm_provider_cost(
    role: str,
    model_id: str,
    provider: str,
    cost_micro_cny: int,
) -> None:
    if cost_micro_cny <= 0:
        return
    _LLM_PROVIDER_COST.add(
        int(cost_micro_cny),
        {
            "model_role": _normalize_known(role, _MODEL_ROLES),
            "model_id": _normalize_known(
                model_id,
                _MODEL_IDS,
            ),
            "provider": _normalize_known(
                str(provider or "").strip().lower(),
                _PROVIDERS,
            ),
        },
    )


def record_llm_provider_tokens(
    role: str,
    model_id: str,
    provider: str,
    input_tokens: int,
    output_tokens: int,
) -> None:
    base = {
        "model_role": _normalize_known(role, _MODEL_ROLES),
        "model_id": _normalize_known(
            model_id,
            _MODEL_IDS,
        ),
        "provider": _normalize_known(
            str(provider or "").strip().lower(),
            _PROVIDERS,
        ),
    }
    if input_tokens > 0:
        _LLM_PROVIDER_TOKENS.add(
            int(input_tokens),
            {**base, "direction": "input"},
        )
    if output_tokens > 0:
        _LLM_PROVIDER_TOKENS.add(
            int(output_tokens),
            {**base, "direction": "output"},
        )


def record_llm_budget_rejection(reason: str) -> None:
    attributes = {
        "reason": _normalize_known(
            reason,
            _BUDGET_REASONS,
            upper=True,
        )
    }
    _record_series_start(
        _LLM_BUDGET_REJECTIONS_SERIES_START,
        (attributes["reason"],),
        _LLM_BUDGET_REJECTIONS_SERIES_START_TIME,
        attributes,
    )
    _LLM_BUDGET_REJECTIONS.add(
        1,
        attributes,
    )


def adjust_llm_reconciliation_pending(
    reason: str,
    delta: int,
) -> None:
    if delta == 0:
        return
    normalized = _normalize_known(
        reason,
        _RECONCILIATION_REASONS,
        upper=True,
    )
    with _RECONCILIATION_LOCK:
        current = max(
            0,
            _RECONCILIATION_COUNTS.get(normalized, 0)
            + int(delta),
        )
        _RECONCILIATION_COUNTS[normalized] = current
    _LLM_RECONCILIATION_PENDING_GAUGE.set(
        current,
        {"reason": normalized},
    )


def record_eligibility_gate_result(
    task_kind: str,
    status: str,
) -> None:
    _ELIGIBILITY_GATE_RESULTS.add(
        1,
        {
            "task_kind": _normalize_known(
                task_kind,
                _TASK_KINDS,
                upper=True,
            ),
            "status": _normalize_known(
                status,
                _ELIGIBILITY_STATUSES,
                upper=True,
            ),
        },
    )
