"""#164：异步 run 的 OTel Trace 身份、接管链接与租约隔离。"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from run_lifecycle_support import RunLifecyclePostgresTest


class _StopAfterClaim(Exception):
    """在 claim 与 attempt 身份落库后中止测试执行。"""


class RunObservabilityPostgresTests(RunLifecyclePostgresTest):
    async def test_submit_persists_trace_identity(self):
        from app.observability import StoredTraceContext
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        expected = StoredTraceContext(
            trace_id="1" * 32,
            span_id="2" * 16,
            sampled=True,
        )

        with patch(
            "app.run_lifecycle.service.capture_run_trace_context",
            return_value=expected,
        ):
            receipt = await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-run-trace",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=("物理", "化学", "生物"),
                    ),
                    idempotency_key="submit-run-trace",
                )
            )

        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT otel_trace_id, otel_root_span_id,
                           otel_last_attempt_span_id,
                           otel_trace_sampled
                    FROM run
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()

        self.assertEqual(row["otel_trace_id"], expected.trace_id)
        self.assertEqual(row["otel_root_span_id"], expected.span_id)
        self.assertIsNone(row["otel_last_attempt_span_id"])
        self.assertTrue(row["otel_trace_sampled"])

    async def test_submit_claim_and_process_share_one_trace(self):
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        class ClaimProbeLifecycle(RunLifecycle):
            async def _after_claim_hook(
                self,
                run_id,
                lease_epoch,
            ) -> None:
                raise _StopAfterClaim()

        await self.seed_release()
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("run-core-spans-test")
        self.addCleanup(provider.shutdown)

        lifecycle = ClaimProbeLifecycle(
            self.dsn,
            worker_owner="trace-worker",
        )
        self.addAsyncCleanup(lifecycle.close)
        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-trace-chain",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=("物理", "化学", "生物"),
                    ),
                    idempotency_key="submit-trace-chain",
                )
            )
            with self.assertRaises(_StopAfterClaim):
                await lifecycle.run_due_work_once()

        spans = {
            span.name: span
            for span in exporter.get_finished_spans()
        }
        self.assertEqual(
            set(spans),
            {"run.submit", "run.process", "run.claim"},
        )
        submit = spans["run.submit"]
        process = spans["run.process"]
        claim = spans["run.claim"]
        self.assertEqual(
            process.context.trace_id,
            submit.context.trace_id,
        )
        self.assertEqual(
            claim.context.trace_id,
            submit.context.trace_id,
        )
        self.assertEqual(
            process.parent.span_id,
            submit.context.span_id,
        )
        self.assertEqual(
            claim.parent.span_id,
            process.context.span_id,
        )
        self.assertEqual(
            process.status.status_code.name,
            "ERROR",
        )
        self.assertEqual(
            process.attributes["stable_error_code"],
            "INTERNAL",
        )
        self.assertTrue(claim.attributes["claimed"])
        self.assertFalse(claim.attributes["recovered"])

    async def test_reclaim_links_previous_attempt_and_stale_lease_cannot_replace_it(
        self,
    ):
        from app.observability import StoredTraceContext
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        class ClaimProbeLifecycle(RunLifecycle):
            async def _after_claim_hook(
                self,
                run_id,
                lease_epoch,
            ) -> None:
                raise _StopAfterClaim()

        await self.seed_release()
        submitter = RunLifecycle(self.dsn)
        self.addAsyncCleanup(submitter.close)
        trace_context = StoredTraceContext(
            trace_id="4" * 32,
            span_id="5" * 16,
            sampled=True,
        )
        with patch(
            "app.run_lifecycle.service.capture_run_trace_context",
            return_value=trace_context,
        ):
            receipt = await submitter.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-reclaim-trace",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=("物理", "化学", "生物"),
                    ),
                    idempotency_key="submit-reclaim-trace",
                )
            )

        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("run-observability-test")
        self.addCleanup(provider.shutdown)

        lifecycle = ClaimProbeLifecycle(
            self.dsn,
            worker_owner="observability-worker",
        )
        self.addAsyncCleanup(lifecycle.close)

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            with self.assertRaises(_StopAfterClaim):
                await lifecycle._process_profile_run(
                    receipt.run_id
                )

        conn = await self._connect()
        try:
            first = await (
                await conn.execute(
                    """
                    SELECT lease_owner, lease_epoch,
                           otel_last_attempt_span_id
                    FROM run
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
            ).fetchone()
            self.assertEqual(first["lease_owner"], "observability-worker")
            self.assertEqual(int(first["lease_epoch"]), 1)
            self.assertIsNotNone(first["otel_last_attempt_span_id"])
            first_attempt_span_id = str(
                first["otel_last_attempt_span_id"]
            )

            await conn.execute(
                """
                UPDATE run
                SET lease_expires_at = NOW() - INTERVAL '5 seconds',
                    active_execution_started_at = NOW() - INTERVAL '5 seconds'
                WHERE run_id = %s
                """,
                (receipt.run_id,),
            )
        finally:
            await conn.close()

        with patch(
            "app.observability.trace.get_tracer",
            return_value=tracer,
        ):
            with self.assertRaises(_StopAfterClaim):
                await lifecycle.run_due_work_once()

        conn = await self._connect()
        try:
            second = await (
                await conn.execute(
                    """
                    SELECT lease_epoch, otel_last_attempt_span_id
                    FROM run
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
            ).fetchone()
            second_attempt_span_id = str(
                second["otel_last_attempt_span_id"]
            )
            self.assertEqual(int(second["lease_epoch"]), 2)
            self.assertNotEqual(
                second_attempt_span_id,
                first_attempt_span_id,
            )

            await lifecycle._record_run_attempt_span(
                conn,
                {
                    "run_id": receipt.run_id,
                    "lease_epoch": 1,
                },
                "f" * 16,
            )
            after_stale_write = await (
                await conn.execute(
                    """
                    SELECT otel_last_attempt_span_id
                    FROM run
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
            ).fetchone()
            self.assertEqual(
                after_stale_write["otel_last_attempt_span_id"],
                second_attempt_span_id,
            )
        finally:
            await conn.close()

        spans = [
            span
            for span in exporter.get_finished_spans()
            if span.name == "run.process"
        ]
        self.assertEqual(len(spans), 2)
        first_span, second_span = spans
        recovery_spans = [
            span
            for span in exporter.get_finished_spans()
            if span.name == "run.recover"
        ]
        self.assertEqual(len(recovery_spans), 1)
        recovery_span = recovery_spans[0]
        self.assertEqual(
            f"{first_span.context.span_id:016x}",
            first_attempt_span_id,
        )
        self.assertEqual(
            f"{second_span.context.span_id:016x}",
            second_attempt_span_id,
        )
        self.assertEqual(
            second_span.context.trace_id,
            int(trace_context.trace_id, 16),
        )
        self.assertEqual(
            first_span.parent.span_id,
            int(trace_context.span_id, 16),
        )
        self.assertEqual(
            recovery_span.parent.span_id,
            int(trace_context.span_id, 16),
        )
        self.assertEqual(
            second_span.parent.span_id,
            recovery_span.context.span_id,
        )
        self.assertEqual(len(second_span.links), 1)
        self.assertEqual(
            second_span.links[0].context.span_id,
            first_span.context.span_id,
        )
        self.assertEqual(
            second_span.links[0].context.trace_id,
            first_span.context.trace_id,
        )
        self.assertEqual(len(recovery_span.links), 1)
        self.assertEqual(
            recovery_span.links[0].context.span_id,
            first_span.context.span_id,
        )
        self.assertFalse(first_span.events)
        self.assertFalse(second_span.events)
        self.assertFalse(recovery_span.events)

    async def test_normal_requeue_is_not_recovery_and_records_one_queue_wait(
        self,
    ):
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        class ClaimProbeLifecycle(RunLifecycle):
            async def _after_claim_hook(
                self,
                run_id,
                lease_epoch,
            ) -> None:
                raise _StopAfterClaim()

        await self.seed_release()
        submitter = RunLifecycle(self.dsn)
        self.addAsyncCleanup(submitter.close)
        receipt = await submitter.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-normal-requeue",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="normal-requeue",
            )
        )

        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("normal-requeue-test")
        self.addCleanup(provider.shutdown)
        lifecycle = ClaimProbeLifecycle(
            self.dsn,
            worker_owner="normal-requeue-worker",
        )
        self.addAsyncCleanup(lifecycle.close)

        conn = await self._connect()
        try:
            with (
                patch(
                    "app.observability.trace.get_tracer",
                    return_value=tracer,
                ),
                patch(
                    "app.run_lifecycle.service.runtime_metrics."
                    "record_run_queue_wait"
                ) as queue_wait,
            ):
                first = await lifecycle._claim_run(
                    conn,
                    receipt.run_id,
                )
                self.assertIsNotNone(first)
                self.assertIn(
                    "_otel_queue_wait_seconds",
                    first,
                )
                await lifecycle._record_run_attempt_span(
                    conn,
                    first,
                    "a" * 16,
                )
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'QUEUED',
                        lease_owner = NULL,
                        lease_expires_at = NULL
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
                with self.assertRaises(_StopAfterClaim):
                    await lifecycle._process_profile_run(
                        receipt.run_id
                    )
        finally:
            await conn.close()

        self.assertEqual(queue_wait.call_count, 1)
        self.assertFalse(
            any(
                span.name == "run.recover"
                for span in exporter.get_finished_spans()
            )
        )


if __name__ == "__main__":
    unittest.main()
