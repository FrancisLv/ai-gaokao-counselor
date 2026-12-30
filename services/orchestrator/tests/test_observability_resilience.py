"""#167：Collector 故障与关闭不得改变业务结果或阻塞请求。"""
from __future__ import annotations

from time import monotonic, sleep
import unittest
from unittest.mock import patch

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricExportResult,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

from app.observability import (
    observed_run_publish_transaction,
)
from run_lifecycle_support import RunLifecyclePostgresTest


class _FailingSpanExporter(SpanExporter):
    def __init__(self) -> None:
        self.attempts = 0

    def export(self, spans):
        self.attempts += 1
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        return None


class _SlowSpanExporter(SpanExporter):
    def export(self, spans):
        sleep(0.05)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


class _FailingMetricExporter(MetricExporter):
    def __init__(self) -> None:
        super().__init__()
        self.attempts = 0

    def export(
        self,
        metrics_data,
        timeout_millis: float = 10000,
        **kwargs,
    ) -> MetricExportResult:
        self.attempts += 1
        return MetricExportResult.FAILURE

    def force_flush(
        self,
        timeout_millis: float = 10000,
    ) -> bool:
        return False

    def shutdown(
        self,
        timeout_millis: float = 30000,
        **kwargs,
    ) -> None:
        return None


class _FakePublishConnection:
    def __init__(self) -> None:
        self.writes = 0
        self.committed = False

    def transaction(self):
        connection = self

        class Transaction:
            async def __aenter__(self):
                return connection

            async def __aexit__(
                self,
                exc_type,
                exc,
                traceback,
            ):
                connection.committed = exc_type is None
                return False

        return Transaction()


class ObservabilityExporterFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_publish_telemetry_does_not_rollback_transaction(
        self,
    ):
        exporter = _FailingSpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer("resilience-publish")
        self.addCleanup(provider.shutdown)
        connection = _FakePublishConnection()
        row = {
            "run_id": "run-telemetry-failure",
            "task_kind": "POLICY_QA",
        }

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            async with observed_run_publish_transaction(
                connection,
                row,
            ):
                connection.writes += 1

        self.assertEqual(connection.writes, 1)
        self.assertTrue(connection.committed)
        self.assertEqual(exporter.attempts, 1)

    def test_exporter_timeout_is_bounded_and_non_blocking(self):
        exporter = _SlowSpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            BatchSpanProcessor(
                exporter,
                schedule_delay_millis=1,
                export_timeout_millis=5,
                max_queue_size=16,
                max_export_batch_size=16,
            )
        )
        tracer = provider.get_tracer("resilience-timeout")

        started = monotonic()
        with tracer.start_as_current_span(
            "business.operation"
        ):
            pass
        business_elapsed = monotonic() - started
        self.assertLess(business_elapsed, 0.04)

        shutdown_started = monotonic()
        provider.shutdown()
        self.assertLess(
            monotonic() - shutdown_started,
            0.5,
        )

    def test_failed_metric_export_does_not_block_recording(self):
        exporter = _FailingMetricExporter()
        reader = PeriodicExportingMetricReader(
            exporter,
            export_interval_millis=10,
            export_timeout_millis=5,
        )
        provider = MeterProvider(
            metric_readers=(reader,),
        )
        counter = provider.get_meter(
            "resilience-metrics"
        ).create_counter("business_total")

        started = monotonic()
        counter.add(1, {"task_kind": "GENERATE_PLAN"})
        self.assertLess(monotonic() - started, 0.05)
        sleep(0.04)
        shutdown_started = monotonic()
        provider.shutdown()
        self.assertLess(
            monotonic() - shutdown_started,
            0.5,
        )
        self.assertGreaterEqual(exporter.attempts, 1)


class ObservabilityResilienceTests(
    RunLifecyclePostgresTest,
):
    async def test_failed_trace_export_does_not_change_run_receipt(
        self,
    ):
        from app.run_lifecycle import (
            CancelRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        exporter = _FailingSpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(exporter)
        )
        tracer = provider.get_tracer("resilience-test")
        self.addCleanup(provider.shutdown)
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            receipt = await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-collector-failure",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=610,
                        subjects=("物理", "化学", "生物"),
                    ),
                    idempotency_key="collector-failure-submit",
                )
            )
            cancelled = await lifecycle.CancelRun(
                CancelRunCommand(
                    principal_id="principal-collector-failure",
                    run_id=receipt.run_id,
                    idempotency_key="collector-failure-cancel",
                )
            )

        self.assertTrue(receipt.accepted)
        self.assertEqual(cancelled.state, "CANCELLED")
        self.assertGreaterEqual(exporter.attempts, 1)
        view = await lifecycle.GetRun(
            principal_id="principal-collector-failure",
            run_id=receipt.run_id,
        )
        self.assertEqual(view.state, "CANCELLED")

if __name__ == "__main__":
    unittest.main()
