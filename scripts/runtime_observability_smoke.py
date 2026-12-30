#!/usr/bin/env python3
"""发送带固定低敏标识的 OTel Trace/Metric 探针。

该脚本用于 Runbook 中的 Collector 停止、重启与恢复验证，不读取业务数据，
也不会写入应用数据库。
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import secrets
from time import monotonic

from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
    OTLPMetricExporter,
)
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricExportResult,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import Status, StatusCode


@dataclass(frozen=True, slots=True)
class SmokeResult:
    endpoint: str
    probe_id: str
    trace_id: str
    span_id: str
    trace_exported: bool
    metrics_exported: bool
    duration_ms: int

    @property
    def delivery_confirmed(self) -> bool:
        return self.trace_exported and self.metrics_exported


class _RecordingSpanExporter(SpanExporter):
    def __init__(self, delegate: SpanExporter) -> None:
        self._delegate = delegate
        self.last_result: SpanExportResult | None = None

    def export(self, spans):
        try:
            self.last_result = self._delegate.export(spans)
        except Exception:
            self.last_result = SpanExportResult.FAILURE
        return self.last_result

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._delegate.force_flush(timeout_millis)

    def shutdown(self) -> None:
        self._delegate.shutdown()


class _RecordingMetricExporter(MetricExporter):
    def __init__(self, delegate: MetricExporter) -> None:
        super().__init__(
            preferred_temporality=delegate._preferred_temporality,
            preferred_aggregation=delegate._preferred_aggregation,
        )
        self._delegate = delegate
        self.last_result: MetricExportResult | None = None

    def export(
        self,
        metrics_data,
        timeout_millis: float = 10000,
        **kwargs,
    ) -> MetricExportResult:
        try:
            self.last_result = self._delegate.export(
                metrics_data,
                timeout_millis=timeout_millis,
                **kwargs,
            )
        except Exception:
            self.last_result = MetricExportResult.FAILURE
        return self.last_result

    def force_flush(
        self,
        timeout_millis: float = 10000,
    ) -> bool:
        return self._delegate.force_flush(
            timeout_millis=timeout_millis,
        )

    def shutdown(
        self,
        timeout_millis: float = 30000,
        **kwargs,
    ) -> None:
        self._delegate.shutdown(
            timeout_millis=timeout_millis,
            **kwargs,
        )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="发送一次无业务数据的 OTel Trace/Metric 探针",
    )
    parser.add_argument(
        "--endpoint",
        default="http://127.0.0.1:4317",
        help="Collector OTLP gRPC endpoint",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=1000,
        help="单次导出与 flush 超时，默认 1000ms",
    )
    parser.add_argument(
        "--allow-export-failure",
        action="store_true",
        help=(
            "Collector 不可用时仍返回 0；用于验证观测故障不会阻塞业务流程"
        ),
    )
    return parser.parse_args()


def run_probe(
    *,
    endpoint: str,
    timeout_ms: int = 1000,
) -> SmokeResult:
    timeout_ms = max(1, int(timeout_ms))
    timeout_seconds = max(0.2, timeout_ms / 1000)
    probe_id = secrets.token_hex(8)
    resource = Resource.create({
        "service.name": "svc-observability-smoke",
    })
    trace_exporter = _RecordingSpanExporter(
        OTLPSpanExporter(
            endpoint=endpoint,
            insecure=not endpoint.lower().startswith(
                ("https://", "grpcs://", "tls://")
            ),
            timeout=timeout_seconds,
        )
    )
    trace_provider = TracerProvider(resource=resource)
    trace_provider.add_span_processor(
        BatchSpanProcessor(
            trace_exporter,
            max_queue_size=8,
            schedule_delay_millis=1,
            max_export_batch_size=8,
            export_timeout_millis=timeout_ms,
        )
    )

    metric_exporter = _RecordingMetricExporter(
        OTLPMetricExporter(
            endpoint=endpoint,
            insecure=not endpoint.lower().startswith(
                ("https://", "grpcs://", "tls://")
            ),
            timeout=timeout_seconds,
        )
    )
    metric_reader = PeriodicExportingMetricReader(
        metric_exporter,
        export_interval_millis=max(100, timeout_ms),
        export_timeout_millis=timeout_ms,
    )
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=(metric_reader,),
    )
    counter = meter_provider.get_meter(
        "ai-gaokao-counselor"
    ).create_counter(
        "observability_smoke_probes_total",
        description="local observability failure-drill probes",
    )

    started = monotonic()
    trace_id = ""
    span_id = ""
    try:
        span = trace_provider.get_tracer(
            "runtime-observability-smoke"
        ).start_span(
            "observability.stack.smoke",
            attributes={
                "probe.kind": "collector_restart",
                "probe.id": probe_id,
            },
        )
        context = span.get_span_context()
        trace_id = f"{context.trace_id:032x}"
        span_id = f"{context.span_id:016x}"
        span.set_status(Status(StatusCode.OK))
        span.end()

        counter.add(
            1,
            {
                "service": "svc-observability-smoke",
                "status": "ok",
            },
        )
        trace_provider.force_flush(
            timeout_millis=timeout_ms
        )
        meter_provider.force_flush(
            timeout_millis=timeout_ms
        )
    finally:
        try:
            trace_provider.shutdown()
        except Exception:
            trace_exporter.last_result = SpanExportResult.FAILURE
        try:
            meter_provider.shutdown()
        except Exception:
            metric_exporter.last_result = MetricExportResult.FAILURE

    return SmokeResult(
        endpoint=endpoint,
        probe_id=probe_id,
        trace_id=trace_id,
        span_id=span_id,
        trace_exported=(
            trace_exporter.last_result
            == SpanExportResult.SUCCESS
        ),
        metrics_exported=(
            metric_exporter.last_result
            == MetricExportResult.SUCCESS
        ),
        duration_ms=round((monotonic() - started) * 1000),
    )


def main() -> int:
    args = _parse_args()
    result = run_probe(
        endpoint=args.endpoint,
        timeout_ms=args.timeout_ms,
    )
    print(json.dumps({
        **asdict(result),
        "delivery_confirmed": result.delivery_confirmed,
    }, ensure_ascii=False, indent=2))
    if result.delivery_confirmed or args.allow_export_failure:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
