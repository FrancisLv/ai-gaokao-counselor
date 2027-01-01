"""运行时可观测性：OpenTelemetry 初始化、W3C 传播与 gRPC 边界。

本模块只依赖 OpenTelemetry API/SDK，不接入 Langfuse 或其他厂商 SDK。
Trace 仅记录安全的运行属性，不记录 Prompt、用户原文或模型回答。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import (
    AsyncExitStack,
    asynccontextmanager,
    contextmanager,
)
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
import secrets
from time import perf_counter
from typing import Any

import grpc
from opentelemetry import metrics, propagate, trace
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
    OTLPMetricExporter,
)
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_OFF,
    ALWAYS_ON,
    ParentBased,
    TraceIdRatioBased,
)
from opentelemetry.trace import (
    Link,
    NonRecordingSpan,
    SpanContext,
    SpanKind,
    Status,
    StatusCode,
    TraceFlags,
)
from opentelemetry.trace.propagation.tracecontext import (
    TraceContextTextMapPropagator,
)

from app import observability_metrics as runtime_metrics

log = logging.getLogger(__name__)

_CURRENT_RUN_ATTEMPT: ContextVar[
    tuple[str, str, trace.Span] | None
] = ContextVar("run_attempt_trace", default=None)
_ACTIVE_EXECUTION_BUDGET_MS = 600_000


@dataclass(frozen=True, slots=True)
class StoredTraceContext:
    trace_id: str
    span_id: str
    sampled: bool


@dataclass(frozen=True, slots=True)
class ObservabilityRuntime:
    tracer_provider: TracerProvider | None
    meter_provider: MeterProvider | None

    async def shutdown(self) -> None:
        for provider in (
            self.tracer_provider,
            self.meter_provider,
        ):
            if provider is None:
                continue
            try:
                provider.shutdown()
            except Exception:
                log.warning(
                    "OpenTelemetry provider shutdown failed",
                    exc_info=True,
                )


def _propagator() -> CompositePropagator:
    return CompositePropagator((
        TraceContextTextMapPropagator(),
        W3CBaggagePropagator(),
    ))


def _disabled() -> bool:
    return (
        os.getenv("OTEL_SDK_DISABLED", "false")
        .strip()
        .lower()
        == "true"
    )


def _endpoint_uses_tls(endpoint: str) -> bool:
    return endpoint.lower().startswith(
        ("https://", "grpcs://", "tls://")
    )


def _sampler_from_env():
    """按标准 OTel 环境变量配置采样，非法比例安全回落到 1.0。"""
    name = os.getenv("OTEL_TRACES_SAMPLER", "").strip().lower()
    raw_ratio = os.getenv("OTEL_TRACES_SAMPLER_ARG", "").strip()
    ratio = 1.0
    if raw_ratio:
        try:
            parsed = float(raw_ratio)
        except ValueError:
            parsed = None
        if parsed is not None and math.isfinite(parsed):
            ratio = min(1.0, max(0.0, parsed))
    if name == "always_on":
        return ALWAYS_ON
    if name == "always_off":
        return ALWAYS_OFF
    if name == "traceidratio":
        return TraceIdRatioBased(ratio)
    if name == "parentbased_traceidratio":
        return ParentBased(TraceIdRatioBased(ratio))
    if name == "parentbased_always_off":
        return ParentBased(ALWAYS_OFF)
    return ParentBased(ALWAYS_ON)


def init_observability(
    service_name: str,
    *,
    endpoint: str | None = None,
    span_exporter=None,
    metric_reader=None,
) -> ObservabilityRuntime:
    """初始化全局 OTel provider；未配置 endpoint 时保持 no-op。

    `span_exporter` / `metric_reader` 是测试 seam，允许使用内存 exporter
    验证 Span 与传播，不依赖真实 Collector。
    """
    propagate.set_global_textmap(_propagator())
    if _disabled():
        return ObservabilityRuntime(None, None)

    configured_endpoint = str(
        endpoint
        if endpoint is not None
        else os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    ).strip()
    if not configured_endpoint and span_exporter is None:
        return ObservabilityRuntime(None, None)

    resource = Resource.create(
        {"service.name": service_name.strip() or "svc-orchestrator"}
    )
    trace_provider = TracerProvider(
        resource=resource,
        sampler=_sampler_from_env(),
    )
    if span_exporter is not None:
        trace_provider.add_span_processor(
            BatchSpanProcessor(
                span_exporter,
                max_queue_size=2048,
                schedule_delay_millis=1000,
                max_export_batch_size=512,
                export_timeout_millis=5000,
            )
        )
    elif configured_endpoint:
        trace_provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=configured_endpoint,
                    insecure=not _endpoint_uses_tls(
                        configured_endpoint
                    ),
                    timeout=5,
                ),
                max_queue_size=2048,
                schedule_delay_millis=1000,
                max_export_batch_size=512,
                export_timeout_millis=5000,
            )
        )

    meter_provider: MeterProvider | None = None
    if metric_reader is not None:
        meter_provider = MeterProvider(
            resource=resource,
            metric_readers=(metric_reader,),
        )
    elif configured_endpoint:
        meter_provider = MeterProvider(
            resource=resource,
            metric_readers=(
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(
                        endpoint=configured_endpoint,
                        insecure=not _endpoint_uses_tls(
                            configured_endpoint
                        ),
                        timeout=5,
                    ),
                    export_interval_millis=15000,
                    export_timeout_millis=5000,
                ),
            ),
        )

    trace.set_tracer_provider(trace_provider)
    if meter_provider is not None:
        metrics.set_meter_provider(meter_provider)
    return ObservabilityRuntime(
        trace_provider,
        meter_provider,
    )


def capture_run_trace_context() -> StoredTraceContext:
    """为新建 run 固化可跨异步 worker 传递的最小 trace context。"""
    current = trace.get_current_span().get_span_context()
    if current.is_valid:
        return StoredTraceContext(
            trace_id=f"{current.trace_id:032x}",
            span_id=f"{current.span_id:016x}",
            sampled=current.trace_flags.sampled,
        )
    # 本地直接调用或 OTel 未接入时仍为 run 保留稳定的关联身份。
    return StoredTraceContext(
        trace_id=secrets.token_hex(16),
        span_id=secrets.token_hex(8),
        sampled=False,
    )


def _remote_span_context(
    trace_id: str,
    span_id: str,
    *,
    sampled: bool = False,
) -> SpanContext:
    context = SpanContext(
        trace_id=int(trace_id, 16),
        span_id=int(span_id, 16),
        is_remote=True,
        trace_flags=TraceFlags(
            TraceFlags.SAMPLED
            if sampled
            else TraceFlags.DEFAULT
        ),
    )
    if not context.is_valid:
        raise ValueError("invalid remote OTel span context")
    return context


def run_trace_parent_context(
    row: Mapping[str, Any],
) -> Context | None:
    """从已持久化 run 恢复 worker 的远端父上下文。"""
    trace_id = str(row.get("otel_trace_id") or "").strip()
    span_id = str(row.get("otel_root_span_id") or "").strip()
    if not trace_id or not span_id:
        return None
    try:
        span_context = _remote_span_context(
            trace_id,
            span_id,
            sampled=bool(row.get("otel_trace_sampled")),
        )
    except (TypeError, ValueError):
        return None
    return trace.set_span_in_context(
        NonRecordingSpan(span_context)
    )


def run_attempt_links(
    row: Mapping[str, Any],
) -> tuple[Link, ...]:
    """为恢复 attempt 建立指向上一 worker attempt 的 Span Link。"""
    trace_id = str(row.get("otel_trace_id") or "").strip()
    previous = str(
        row.get("otel_last_attempt_span_id") or ""
    ).strip()
    root = str(row.get("otel_root_span_id") or "").strip()
    if not trace_id or not previous or previous == root:
        return ()
    try:
        context = _remote_span_context(
            trace_id,
            previous,
            sampled=bool(row.get("otel_trace_sampled")),
        )
    except (TypeError, ValueError):
        return ()
    return (Link(context),)


@asynccontextmanager
async def run_attempt_span(
    row: Mapping[str, Any],
    *,
    recovery_expected: bool | None = None,
):
    """为单次 worker attempt 建立同一逻辑 Trace 下的执行 Span。"""
    run_id = str(row.get("run_id") or "").strip()
    attributes = {
        "run_id": run_id,
        "task_kind": str(row.get("task_kind") or ""),
        "stage": str(row.get("stage") or ""),
    }
    tracer = trace.get_tracer("svc-orchestrator")
    parent_context = run_trace_parent_context(row)
    recovered = (
        str(row.get("state") or "").strip().upper()
        == "RUNNING"
        if recovery_expected is None
        else bool(recovery_expected)
    )
    links = run_attempt_links(row) if recovered else ()
    async with AsyncExitStack() as stack:
        recovery_span = None
        process_parent = parent_context
        if links:
            recovery_span = stack.enter_context(
                tracer.start_as_current_span(
                    "run.recover",
                    context=parent_context,
                    kind=SpanKind.INTERNAL,
                    links=links,
                    attributes={
                        **attributes,
                        "recovery_reason": "WORKER_TAKEOVER",
                    },
                    record_exception=False,
                    set_status_on_exception=False,
                )
            )
            process_parent = trace.set_span_in_context(
                recovery_span
            )
        span = stack.enter_context(
            tracer.start_as_current_span(
                "run.process",
                context=process_parent,
                kind=SpanKind.INTERNAL,
                links=links,
                attributes=attributes,
                record_exception=False,
                set_status_on_exception=False,
            )
        )
        span_id = (
            f"{span.get_span_context().span_id:016x}"
            if span.get_span_context().is_valid
            else ""
        )
        token = _CURRENT_RUN_ATTEMPT.set(
            (run_id, span_id, span) if span_id else None
        )
        try:
            yield span
        except BaseException as exc:
            code = stable_error_code(exc)
            if recovery_span is not None:
                mark_span_error(recovery_span, code)
            mark_span_error(span, code)
            raise
        else:
            mark_span_success(span)
            if recovery_span is not None:
                mark_span_success(recovery_span)
        finally:
            _CURRENT_RUN_ATTEMPT.reset(token)


def current_run_attempt_span_id(
    run_id: str,
) -> str | None:
    current = _CURRENT_RUN_ATTEMPT.get()
    if current is None or current[0] != str(run_id):
        return None
    return current[1] or None


def stable_error_code(exc: BaseException | str | None) -> str:
    """把异常压缩为稳定、可标签的错误码，不暴露原始错误文本。"""
    if isinstance(exc, str):
        value = exc
    else:
        value = str(getattr(exc, "reason", "") or "")
    normalized = value.strip().upper()
    if (
        1 <= len(normalized) <= 64
        and all(
            character.isupper()
            or character.isdigit()
            or character in {"_", "-"}
            for character in normalized
        )
    ):
        return normalized
    return "INTERNAL"


def _span_attributes(
    attributes: Mapping[str, Any] | None,
) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        if value is None:
            continue
        if isinstance(value, (str, bool, int, float)):
            safe[str(key)] = value
    return safe


@contextmanager
def observed_span(
    name: str,
    attributes: Mapping[str, Any] | None = None,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
):
    """创建不自动采集异常堆栈的内部 Span，异常只记录稳定错误码。"""
    tracer = trace.get_tracer("svc-orchestrator")
    with tracer.start_as_current_span(
        name,
        kind=kind,
        attributes=_span_attributes(attributes),
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except BaseException as exc:
            code = stable_error_code(exc)
            span.set_attribute("stable_error_code", code)
            span.set_status(Status(StatusCode.ERROR, code))
            raise


def mark_span_success(span: trace.Span) -> None:
    current = getattr(span, "status", None)
    if (
        current is not None
        and getattr(current, "status_code", None)
        == StatusCode.ERROR
    ):
        return
    span.set_status(Status(StatusCode.OK))


def mark_span_error(
    span: trace.Span,
    reason: str,
) -> None:
    code = stable_error_code(reason)
    span.set_attribute("stable_error_code", code)
    span.set_status(Status(StatusCode.ERROR, code))


def emit_span(
    name: str,
    attributes: Mapping[str, Any] | None,
    *,
    start_time_ns: int,
    status: str = "SUCCEEDED",
    error_code: str = "",
) -> None:
    """在当前父上下文下补发已有精确起止时间的 Span。"""
    tracer = trace.get_tracer("svc-orchestrator")
    span = tracer.start_span(
        name,
        attributes=_span_attributes(attributes),
        start_time=start_time_ns,
        record_exception=False,
        set_status_on_exception=False,
    )
    if status == "SUCCEEDED":
        mark_span_success(span)
    else:
        mark_span_error(span, error_code or status)
    span.end()


def emit_agent_tool_span(
    *,
    tool_name: str,
    effect_class: str,
    status: str,
    error_code: str,
    start_time_ns: int,
    arguments: Mapping[str, Any],
    principal_id: str,
    run_id: str,
    query_origin: str = "",
) -> None:
    """发工具 Span；参数仅保留复用 trajectory 规则后的摘要哈希。"""
    from app.run_lifecycle.trajectory import (
        sanitize_tool_arguments,
    )

    safe_arguments = sanitize_tool_arguments(
        tool_name=tool_name,
        arguments=arguments,
        principal_id=principal_id,
        run_id=run_id,
        query_origin=query_origin,
    )
    canonical = json.dumps(
        safe_arguments,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    emit_span(
        "agent.tool",
        {
            "tool_name": tool_name,
            "tool_effect_class": effect_class,
            "tool_status": status,
            "tool_argument_summary_sha256": (
                hashlib.sha256(canonical).hexdigest()
            ),
            "tool_argument_summary_bytes": len(canonical),
        },
        start_time_ns=start_time_ns,
        status=status,
        error_code=error_code,
    )
    runtime_metrics.record_agent_tool_call(
        tool_name,
        effect_class,
        status,
    )


def emit_policy_answer_span(
    *,
    start_time_ns: int,
    attributes: Mapping[str, Any],
) -> None:
    """发出无身份、无正文的政策回答模式 Span。"""
    safe_codes = {
        "routing_version": "policy-answer-routing-v1",
        "answer_mode": "UNKNOWN",
        "policy_scope_kind": "UNKNOWN",
        "reason_code": "UNKNOWN",
    }
    for key in tuple(safe_codes):
        raw = str(attributes.get(key) or "").strip()
        if (
            1 <= len(raw) <= 64
            and raw.isascii()
            and all(
                character.isalnum()
                or character in {"_", "-", "."}
                for character in raw
            )
        ):
            safe_codes[key] = raw
    emit_span(
        "policy.answer",
        safe_codes,
        start_time_ns=start_time_ns,
        status="SUCCEEDED",
    )


def mark_current_run_attempt_error(reason: str) -> None:
    current = _CURRENT_RUN_ATTEMPT.get()
    if current is None:
        return
    mark_span_error(current[2], reason)


def trace_agent_node(
    graph_name: str,
    node_name: str,
):
    """为 DURABLE LangGraph 节点统一记录 Span 与耗时指标。"""

    def decorator(func):
        @wraps(func)
        async def wrapped(*args, **kwargs):
            state = (
                args[0]
                if args and isinstance(args[0], Mapping)
                else {}
            )
            run_id = str(state.get("run_id") or "")
            attributes = {
                "graph_name": graph_name,
                "node_name": node_name,
                "run_id": run_id,
            }
            started = perf_counter()
            status = "SUCCEEDED"
            duration_seconds = 0.0
            with observed_span("agent.node", attributes) as span:
                try:
                    result = await func(*args, **kwargs)
                except BaseException:
                    status = "FAILED"
                    raise
                else:
                    mark_span_success(span)
                finally:
                    duration_seconds = max(
                        0.0,
                        perf_counter() - started,
                    )
                    runtime_metrics.record_agent_node_duration(
                        graph_name,
                        node_name,
                        status,
                        duration_seconds,
                    )
            if not isinstance(result, Mapping):
                return result
            raw_samples = state.get("node_duration_samples")
            samples = (
                [
                    dict(sample)
                    for sample in raw_samples
                    if isinstance(sample, Mapping)
                ]
                if isinstance(raw_samples, Sequence)
                and not isinstance(
                    raw_samples,
                    (str, bytes, bytearray),
                )
                else []
            )
            samples.append({
                "node_name": node_name,
                "status": status,
                "duration_ms": duration_seconds * 1000.0,
                "completed_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            })
            return {
                **dict(result),
                "node_duration_samples": samples,
            }

        return wrapped

    return decorator


def _find_run_row(args, kwargs) -> Mapping[str, Any] | None:
    row = kwargs.get("row")
    if isinstance(row, Mapping):
        return row
    for value in args:
        if isinstance(value, Mapping) and "run_id" in value:
            return value
    return None


def _active_execution_seconds(row: Mapping[str, Any] | None) -> float:
    if row is None:
        return 0.0
    prior_seconds = 0.0
    remaining_ms = row.get("active_execution_remaining_ms")
    if isinstance(remaining_ms, (int, float)) and not isinstance(
        remaining_ms,
        bool,
    ):
        clamped_remaining_ms = min(
            _ACTIVE_EXECUTION_BUDGET_MS,
            max(0.0, float(remaining_ms)),
        )
        prior_seconds = (
            _ACTIVE_EXECUTION_BUDGET_MS - clamped_remaining_ms
        ) / 1000
    started_at = row.get("active_execution_started_at")
    if not isinstance(started_at, datetime):
        return prior_seconds
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    current_seconds = max(
        0.0,
        (datetime.now(timezone.utc) - started_at).total_seconds(),
    )
    return prior_seconds + current_seconds


def observe_run_publish(task_kind: str | None = None):
    """记录成功发布事务的 Span、终态计数与主动执行耗时。"""

    def decorator(func):
        @wraps(func)
        async def wrapped(*args, **kwargs):
            row = _find_run_row(args, kwargs)
            run_id = (
                str(row.get("run_id") or "")
                if row is not None
                else ""
            )
            resolved_task_kind = (
                str(task_kind or "")
                or (
                    str(row.get("task_kind") or "")
                    if row is not None
                    else ""
                )
            )
            with observed_span(
                "run.publish",
                {
                    "task_kind": resolved_task_kind,
                    "run_id": run_id,
                },
            ) as span:
                result = await func(*args, **kwargs)
                mark_span_success(span)
                span.set_attribute("state", "SUCCEEDED")
                _record_run_success(row, resolved_task_kind)
                degradation_reason = (
                    _publish_degradation_reason(kwargs)
                )
                if degradation_reason:
                    runtime_metrics.record_agent_degraded(
                        resolved_task_kind,
                        degradation_reason,
                    )
                return result

        return wrapped

    return decorator


def _record_run_success(
    row: Mapping[str, Any] | None,
    task_kind: str,
) -> None:
    runtime_metrics.record_run_active_execution(
        task_kind,
        "SUCCEEDED",
        _active_execution_seconds(row),
    )
    runtime_metrics.record_run_terminal(
        task_kind,
        "SUCCEEDED",
        "SUCCEEDED",
    )


def record_committed_run_publish(
    row: Mapping[str, Any],
    *,
    task_kind: str,
    start_time_ns: int,
) -> None:
    """在发布事务提交后补发 run.publish 与成功指标。"""
    resolved_task_kind = str(
        task_kind or row.get("task_kind") or ""
    ).strip()
    emit_span(
        "run.publish",
        {
            "task_kind": resolved_task_kind,
            "run_id": str(row.get("run_id") or ""),
            "state": "SUCCEEDED",
        },
        start_time_ns=start_time_ns,
    )
    _record_run_success(row, resolved_task_kind)


def _publish_degradation_reason(
    kwargs: Mapping[str, Any],
) -> str:
    payload = kwargs.get("payload")
    if not isinstance(payload, Mapping):
        return ""
    if not bool(payload.get("degraded")):
        return ""
    return str(
        payload.get("degradation_reason")
        or "DEGRADED"
    )


@asynccontextmanager
async def observed_run_publish_transaction(
    conn,
    row: Mapping[str, Any],
    *,
    degradation_reason: str = "",
):
    """把发布事务与提交后的成功指标放进同一 run.publish 生命周期。"""
    task_kind = str(row.get("task_kind") or "")
    run_id = str(row.get("run_id") or "")
    with observed_span(
        "run.publish",
        {
            "task_kind": task_kind,
            "run_id": run_id,
        },
    ) as span:
        async with conn.transaction():
            yield span
        span.set_attribute("state", "SUCCEEDED")
        mark_span_success(span)
        _record_run_success(row, task_kind)
        if degradation_reason:
            runtime_metrics.record_agent_degraded(
                task_kind,
                degradation_reason,
            )


def _metadata_carrier(
    metadata: Sequence[tuple[str, str]] | None,
) -> dict[str, str]:
    carrier: dict[str, str] = {}
    for key, value in metadata or ():
        normalized = str(key).lower()
        if normalized.endswith("-bin"):
            continue
        carrier.setdefault(normalized, str(value))
    return carrier


def _rpc_attributes(method: Any) -> tuple[str, dict[str, str]]:
    full_method = (
        method.decode("utf-8", errors="replace")
        if isinstance(method, bytes)
        else str(method or "")
    )
    normalized = full_method.lstrip("/")
    service, _, rpc_method = normalized.partition("/")
    span_name = normalized or "grpc"
    return span_name, {
        "rpc.system": "grpc",
        "rpc.service": service,
        "rpc.method": rpc_method or normalized,
    }


def _grpc_status_name(value: Any) -> str:
    code = getattr(value, "code", None)
    if callable(code):
        try:
            value = code()
        except Exception:
            value = None
    if isinstance(value, grpc.StatusCode):
        return value.name
    if isinstance(value, str) and value:
        return value
    return "UNKNOWN"


def _mark_error(
    span: trace.Span,
    exc: BaseException,
    *,
    context: Any = None,
) -> None:
    code = _grpc_status_name(exc)
    if code == "UNKNOWN" and context is not None:
        code = _grpc_status_name(context)
    span.set_attribute("rpc.grpc.status_code", code)
    span.set_status(Status(StatusCode.ERROR, code))


class _ServerInterceptor(grpc.aio.ServerInterceptor):
    def __init__(
        self,
        *,
        tracer: trace.Tracer | None = None,
        propagator: propagate.TextMapPropagator | None = None,
    ) -> None:
        self._tracer = tracer or trace.get_tracer(__name__)
        self._propagator = (
            propagator or _propagator()
        )

    async def intercept_service(
        self,
        continuation,
        handler_call_details,
    ):
        handler = await continuation(handler_call_details)
        if handler is None:
            return None
        span_name, attributes = _rpc_attributes(
            handler_call_details.method
        )
        parent_context = self._propagator.extract(
            _metadata_carrier(
                handler_call_details.invocation_metadata
            )
        )

        def start_span():
            return self._tracer.start_as_current_span(
                span_name,
                context=parent_context,
                kind=SpanKind.SERVER,
                attributes=attributes,
                record_exception=False,
                set_status_on_exception=False,
            )

        if (
            not handler.request_streaming
            and not handler.response_streaming
        ):
            original = handler.unary_unary

            async def unary_unary(request, context):
                with start_span() as span:
                    try:
                        response = await original(
                            request,
                            context,
                        )
                    except BaseException as exc:
                        _mark_error(
                            span,
                            exc,
                            context=context,
                        )
                        raise
                    span.set_status(
                        Status(StatusCode.OK)
                    )
                    return response

            return grpc.unary_unary_rpc_method_handler(
                unary_unary,
                request_deserializer=(
                    handler.request_deserializer
                ),
                response_serializer=(
                    handler.response_serializer
                ),
            )
        if (
            not handler.request_streaming
            and handler.response_streaming
        ):
            original = handler.unary_stream

            async def unary_stream(request, context):
                with start_span() as span:
                    try:
                        async for response in original(
                            request,
                            context,
                        ):
                            yield response
                    except BaseException as exc:
                        _mark_error(
                            span,
                            exc,
                            context=context,
                        )
                        raise
                    span.set_status(
                        Status(StatusCode.OK)
                    )

            return grpc.unary_stream_rpc_method_handler(
                unary_stream,
                request_deserializer=(
                    handler.request_deserializer
                ),
                response_serializer=(
                    handler.response_serializer
                ),
            )
        if (
            handler.request_streaming
            and not handler.response_streaming
        ):
            original = handler.stream_unary

            async def stream_unary(request_iterator, context):
                with start_span() as span:
                    try:
                        response = await original(
                            request_iterator,
                            context,
                        )
                    except BaseException as exc:
                        _mark_error(
                            span,
                            exc,
                            context=context,
                        )
                        raise
                    span.set_status(
                        Status(StatusCode.OK)
                    )
                    return response

            return grpc.stream_unary_rpc_method_handler(
                stream_unary,
                request_deserializer=(
                    handler.request_deserializer
                ),
                response_serializer=(
                    handler.response_serializer
                ),
            )
        original = handler.stream_stream

        async def stream_stream(
            request_iterator,
            context,
        ):
            with start_span() as span:
                try:
                    async for response in original(
                        request_iterator,
                        context,
                    ):
                        yield response
                except BaseException as exc:
                    _mark_error(
                        span,
                        exc,
                        context=context,
                    )
                    raise
                span.set_status(Status(StatusCode.OK))

        return grpc.stream_stream_rpc_method_handler(
            stream_stream,
            request_deserializer=(
                handler.request_deserializer
            ),
            response_serializer=(
                handler.response_serializer
            ),
        )


class _ClientInterceptor(
    grpc.aio.UnaryUnaryClientInterceptor
):
    def __init__(
        self,
        *,
        tracer: trace.Tracer | None = None,
        propagator: propagate.TextMapPropagator | None = None,
    ) -> None:
        self._tracer = tracer or trace.get_tracer(__name__)
        self._propagator = (
            propagator or _propagator()
        )

    async def intercept_unary_unary(
        self,
        continuation,
        client_call_details,
        request,
    ):
        span_name, attributes = _rpc_attributes(
            client_call_details.method
        )
        # gRPC 客户端 Span 必须继承当前业务上下文。出站 metadata 中的
        # traceparent 由下面统一注入，不能用它反向覆盖当前 Span 的父关系。
        with self._tracer.start_as_current_span(
            span_name,
            kind=SpanKind.CLIENT,
            attributes=attributes,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            encoded: dict[str, str] = {}
            self._propagator.inject(
                encoded,
                context=trace.set_span_in_context(
                    span,
                ),
            )
            metadata = [
                (key, value)
                for key, value in (
                    client_call_details.metadata or ()
                )
                if str(key).lower()
                not in {key.lower() for key in encoded}
            ]
            metadata.extend(encoded.items())
            details = client_call_details._replace(
                metadata=tuple(metadata)
            )
            try:
                response = await continuation(details, request)
            except BaseException as exc:
                _mark_error(span, exc)
                raise
            span.set_status(Status(StatusCode.OK))
            return response


def server_interceptors(
    *,
    tracer: trace.Tracer | None = None,
    propagator: propagate.TextMapPropagator | None = None,
) -> tuple[grpc.aio.ServerInterceptor, ...]:
    return (
        _ServerInterceptor(
            tracer=tracer,
            propagator=propagator,
        ),
    )


def client_interceptors(
    *,
    tracer: trace.Tracer | None = None,
    propagator: propagate.TextMapPropagator | None = None,
) -> tuple[grpc.aio.UnaryUnaryClientInterceptor, ...]:
    return (
        _ClientInterceptor(
            tracer=tracer,
            propagator=propagator,
        ),
    )
