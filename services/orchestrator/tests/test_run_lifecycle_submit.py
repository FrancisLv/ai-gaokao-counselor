"""Ticket #2：持久受理、release 绑定与事件读侧。"""
from __future__ import annotations

import asyncio
from uuid import uuid4

from run_lifecycle_support import RunLifecyclePostgresTest


class SubmitRunTests(RunLifecyclePostgresTest):
    async def test_runtime_release_operation_controls_switch_and_rollback(self):
        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        old_release = await self.seed_release(
            release_id="rel-runtime-op-v1",
        )
        new_release = await self.seed_release(
            release_id="rel-runtime-op-v2",
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET published_at = NOW() - INTERVAL '2 days'
                WHERE release_id = %s
                """,
                (old_release,),
            )
            await conn.execute(
                """
                UPDATE release
                SET published_at = NOW() - INTERVAL '1 day'
                WHERE release_id = %s
                """,
                (new_release,),
            )
            await conn.execute(
                """
                INSERT INTO runtime_release_operation (
                    scope, operation_type, release_id,
                    previous_release_id, operator_id,
                    probability_algorithm_version,
                    probability_parameter_version,
                    report_explain_contract_version,
                    evidence_refs, evidence_bundle_sha256
                ) VALUES (
                    'default', 'ACTIVATE', %s, %s, 'Francis',
                    'weighted-hit-v2', 'weighted-hit-v2-defaults',
                    'report-explain-v2', '[]'::jsonb, %s
                )
                """,
                (new_release, old_release, "a" * 64),
            )
        finally:
            await conn.close()

        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        command = SubmitRunCommand(
            principal_id="principal-runtime-switch",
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
            idempotency_key="runtime-switch-new",
        )
        switched = await lifecycle.SubmitRun(command)
        switched_view = await lifecycle.GetRun(
            principal_id="principal-runtime-switch",
            run_id=switched.run_id,
        )
        self.assertEqual(switched_view.release_id, new_release)

        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO runtime_release_operation (
                    scope, operation_type, release_id,
                    previous_release_id, operator_id,
                    probability_algorithm_version,
                    probability_parameter_version,
                    report_explain_contract_version,
                    evidence_refs, evidence_bundle_sha256
                ) VALUES (
                    'default', 'ROLLBACK', %s, %s, 'Francis',
                    'weighted-hit-v1', '', 'report-explain-v1',
                    '[]'::jsonb, %s
                )
                """,
                (old_release, new_release, "b" * 64),
            )
        finally:
            await conn.close()
        rolled_back = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-runtime-switch",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=command.input,
                idempotency_key="runtime-switch-old",
            )
        )
        rolled_back_view = await lifecycle.GetRun(
            principal_id="principal-runtime-switch",
            run_id=rolled_back.run_id,
        )
        self.assertEqual(
            rolled_back_view.release_id,
            old_release,
        )

    async def test_data_revision_change_marks_queued_run_stale(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-revision",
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
                idempotency_key="revision-change-submit",
            )
        )
        conn = await self._connect()
        try:
            new_revision_id = "adr_" + uuid4().hex[:24]
            await conn.execute(
                """
                INSERT INTO admission_data_revision (
                    revision_id, province, application_year,
                    category, batch, content_sha256,
                    source_import_id
                ) VALUES (
                    %s, '湖南', 2025, '物理类', '本科批', %s,
                    'STALE-RUN-TEST'
                )
                """,
                (new_revision_id, "f" * 64),
            )
            await conn.execute(
                """
                UPDATE admission_data_current_revision
                SET revision_id = %s,
                    updated_at = clock_timestamp()
                WHERE province = '湖南'
                  AND application_year = 2025
                  AND category = '物理类'
                  AND batch = '本科批'
                """,
                (new_revision_id,),
            )
            run = await (
                await conn.execute(
                    """
                    SELECT run_id, data_revision_set_id
                    FROM run
                    WHERE run_id = %s
                    """,
                    (receipt.run_id,),
                )
            ).fetchone()
            with self.assertRaises(RunLifecycleError) as raised:
                await lifecycle._ensure_run_admission_revision(
                    conn,
                    run,
                    fields={
                        "province": {"value": "湖南"},
                        "application_year": {"value": 2025},
                        "category": {"value": "物理类"},
                        "batch": {"value": "本科批"},
                    },
                )
            self.assertEqual(
                raised.exception.reason,
                "ADMISSION_DATA_REVISION_CHANGED",
            )
        finally:
            await conn.close()

        view = await lifecycle.GetRun(
            principal_id="principal-revision",
            run_id=receipt.run_id,
        )
        self.assertEqual(view.state, "STALE")
        self.assertEqual(
            view.terminal_reason,
            "ADMISSION_DATA_REVISION_CHANGED",
        )

    async def test_submit_returns_durable_receipt_and_initial_event(self):
        from app.run_lifecycle import RunLifecycle, StructuredProfileInput, SubmitRunCommand

        release_id = await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="submit-1",
            )
        )

        self.assertTrue(receipt.accepted)
        self.assertEqual(receipt.state, "QUEUED")
        self.assertEqual(receipt.first_event_seq, 1)
        self.assertFalse(receipt.replayed)

        view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=receipt.run_id,
        )
        self.assertEqual(view.release_id, release_id)
        self.assertTrue(view.data_revision_set_id.startswith("drs_"))
        self.assertEqual(view.state, "QUEUED")
        self.assertIsNone(view.result)

        events = lifecycle.WatchRun(
            principal_id="principal-a",
            run_id=receipt.run_id,
            after_event_seq=0,
            poll_interval=0.01,
        )
        event = await anext(events)
        await events.aclose()
        self.assertEqual(event.event_seq, 1)
        self.assertEqual(event.type, "STATE_CHANGED")
        self.assertEqual(event.payload["to_state"], "QUEUED")

    async def test_retried_submit_replays_the_original_receipt(self):
        from app.run_lifecycle import RunLifecycle, StructuredProfileInput, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        command = SubmitRunCommand(
            principal_id="principal-a",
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
            idempotency_key="submit-replay",
        )

        first = await lifecycle.SubmitRun(command)
        replay = await lifecycle.SubmitRun(command)

        self.assertEqual(replay.run_id, first.run_id)
        self.assertEqual(replay.session_id, first.session_id)
        self.assertTrue(replay.replayed)

    async def test_concurrent_submit_with_one_key_creates_only_one_run(self):
        from app.run_lifecycle import RunLifecycle, StructuredProfileInput, SubmitRunCommand

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        command = SubmitRunCommand(
            principal_id="principal-a",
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
            idempotency_key="submit-concurrent",
        )

        receipts = await asyncio.gather(
            *(lifecycle.SubmitRun(command) for _ in range(4))
        )

        self.assertEqual(len({receipt.run_id for receipt in receipts}), 1)
        self.assertEqual(sum(receipt.replayed for receipt in receipts), 3)

    async def test_same_idempotency_key_with_different_input_conflicts(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        base = dict(
            principal_id="principal-a",
            session_id=None,
            task_kind="GENERATE_PLAN",
            idempotency_key="submit-conflict",
        )
        first_input = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=600,
            subjects=("物理", "化学", "生物"),
        )
        changed_input = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=580,
            subjects=("物理", "化学", "生物"),
        )

        await lifecycle.SubmitRun(SubmitRunCommand(input=first_input, **base))
        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(SubmitRunCommand(input=changed_input, **base))

        self.assertEqual(raised.exception.reason, "IDEMPOTENCY_CONFLICT")

    async def test_submit_without_an_active_release_is_rejected(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release(status="STAGING")
        await self.revoke_release("rel_legacy_v1")
        lifecycle = RunLifecycle(self.dsn)

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-a",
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
                    idempotency_key="submit-no-release",
                )
            )

        self.assertEqual(raised.exception.reason, "RELEASE_UNAVAILABLE")

    async def test_submit_selects_release_by_requested_scope(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        hunan_release = await self.seed_release(
            status="PUBLISHED",
            release_id="rel-scope-hunan",
        )
        guangdong_release = await self.seed_release(
            status="STAGING",
            release_id="rel-scope-guangdong",
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET status = 'PUBLISHED', published_at = NOW() + INTERVAL '1 second'
                WHERE release_id = %s
                """,
                (guangdong_release,),
            )
            await conn.execute(
                """
                INSERT INTO release_scope (
                    release_id, province, application_year, category, batch
                ) VALUES (%s, '广东', 2025, '物理类', '本科批')
                """,
                (guangdong_release,),
            )
        finally:
            await conn.close()
        await self.seed_admission_scope(province="广东")

        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        guangdong = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="广东",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key="scope-guangdong",
            )
        )
        run_view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=guangdong.run_id,
        )
        self.assertEqual(run_view.release_id, guangdong_release)

        hunan = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="scope-hunan",
            )
        )
        hunan_view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=hunan.run_id,
        )
        self.assertEqual(hunan_view.release_id, hunan_release)

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-a",
                    session_id=None,
                    task_kind="GENERATE_PLAN",
                    input=StructuredProfileInput(
                        province="北京",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=("物理", "化学", "生物"),
                    ),
                    idempotency_key="scope-unsupported",
                )
            )
        self.assertEqual(
            raised.exception.reason,
            "RELEASE_SCOPE_UNAVAILABLE",
        )

    async def test_submit_cannot_attach_to_another_principals_session(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=600,
            subjects=("物理", "化学", "生物"),
        )
        first = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=profile,
                idempotency_key="owner-session",
            )
        )

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-b",
                    session_id=first.session_id,
                    task_kind="GENERATE_PLAN",
                    input=profile,
                    idempotency_key="foreign-session",
                )
            )

        self.assertEqual(raised.exception.reason, "RUN_FORBIDDEN")

    async def test_get_run_hides_another_principals_run(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="private-run",
            )
        )

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.GetRun(
                principal_id="principal-b",
                run_id=receipt.run_id,
            )

        self.assertEqual(raised.exception.reason, "RUN_NOT_FOUND")

    async def test_cancel_queued_run_produces_a_stable_terminal_state(self):
        from app.run_lifecycle import (
            CancelRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="cancel-submit",
            )
        )

        cancelled = await lifecycle.CancelRun(
            CancelRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                idempotency_key="cancel-1",
            )
        )
        view = await lifecycle.GetRun(principal_id="principal-a", run_id=submitted.run_id)
        repeated = await lifecycle.CancelRun(
            CancelRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                idempotency_key="cancel-2",
            )
        )

        self.assertTrue(cancelled.accepted)
        self.assertEqual(view.state, "CANCELLED")
        self.assertEqual(view.terminal_reason, "CANCELLED_BY_USER")
        self.assertFalse(repeated.accepted)
        self.assertEqual(repeated.reason, "RUN_ALREADY_TERMINAL")
        self.assertEqual(repeated.state, "CANCELLED")

    async def test_retried_cancel_replays_the_original_receipt(self):
        from app.run_lifecycle import (
            CancelRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="cancel-replay-submit",
            )
        )
        command = CancelRunCommand(
            principal_id="principal-a",
            run_id=submitted.run_id,
            idempotency_key="cancel-replay",
        )

        first = await lifecycle.CancelRun(command)
        replay = await lifecycle.CancelRun(command)

        self.assertTrue(replay.accepted)
        self.assertTrue(replay.replayed)
        self.assertEqual(replay.state_version, first.state_version)
        self.assertEqual(replay.first_event_seq, first.first_event_seq)

    async def test_concurrent_cancel_commands_commit_only_one_terminal_change(self):
        from app.run_lifecycle import (
            CancelRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="concurrent-cancel-submit",
            )
        )

        receipts = await asyncio.gather(
            *(
                lifecycle.CancelRun(
                    CancelRunCommand(
                        principal_id="principal-a",
                        run_id=submitted.run_id,
                        idempotency_key=f"cancel-{index}",
                    )
                )
                for index in range(2)
            )
        )
        view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=submitted.run_id,
        )

        self.assertEqual(sum(receipt.accepted for receipt in receipts), 1)
        self.assertEqual(view.state, "CANCELLED")
        self.assertEqual(view.state_version, 2)

    async def test_cancelled_run_event_can_be_replayed_from_its_cursor(self):
        from app.run_lifecycle import (
            CancelRunCommand,
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="watch-submit",
            )
        )
        cancelled = await lifecycle.CancelRun(
            CancelRunCommand(
                principal_id="principal-a",
                run_id=submitted.run_id,
                idempotency_key="watch-cancel",
            )
        )

        events = lifecycle.WatchRun(
            principal_id="principal-a",
            run_id=submitted.run_id,
            after_event_seq=1,
            poll_interval=0.01,
        )
        event = await anext(events)
        await events.aclose()
        view_after_watch = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=submitted.run_id,
        )

        self.assertEqual(event.event_seq, cancelled.first_event_seq)
        self.assertEqual(event.event_seq, 2)
        self.assertEqual(event.payload["to_state"], "CANCELLED")
        self.assertEqual(view_after_watch.state_version, cancelled.state_version)

    async def test_watch_run_hides_another_principals_run(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="watch-private-submit",
            )
        )
        events = lifecycle.WatchRun(
            principal_id="principal-b",
            run_id=submitted.run_id,
            after_event_seq=0,
        )

        with self.assertRaises(RunLifecycleError) as raised:
            await anext(events)
        await events.aclose()

        self.assertEqual(raised.exception.reason, "RUN_NOT_FOUND")

    async def test_watch_rejects_a_cursor_older_than_event_retention(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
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
                idempotency_key="expired-cursor-submit",
            )
        )
        await self.age_events_outside_retention(submitted.run_id)
        events = lifecycle.WatchRun(
            principal_id="principal-a",
            run_id=submitted.run_id,
            after_event_seq=0,
        )

        with self.assertRaises(RunLifecycleError) as raised:
            await anext(events)
        await events.aclose()

        self.assertEqual(raised.exception.reason, "EVENT_CURSOR_EXPIRED")
