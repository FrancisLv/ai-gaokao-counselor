"""RunLifecycle 的 gRPC 传输适配验收。"""
from __future__ import annotations

from uuid import UUID

import grpc

from api.algo.v1 import algo_pb2
from api.common.v1 import common_pb2
from api.orchestrator.v1 import orchestrator_pb2 as pb
from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


class NoEvidencePolicyRetriever:
    async def retrieve(self, query):
        from rag.policy_retrieval import (
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        return PolicyRetrievalResult(
            status="NO_EVIDENCE",
            release_id=query.release_id,
            diagnostics=PolicyRetrievalDiagnostics(
                relevance_filtered_candidates=2,
                relevance_policy_version="m4a-relevance-v1",
            ),
        )


class MissingBasisAlgoClient(FakeAlgoClient):
    async def EstimateProb(self, request):
        self.calls.append(("EstimateProb", request))
        return algo_pb2.EstimateProbReply(stable_candidates=[self.candidate])


class RunLifecycleGrpcTests(RunLifecyclePostgresTest):
    async def test_grpc_policy_qa_requires_query_text(self):
        await self.seed_release()
        with self.assertRaises(grpc.aio.AioRpcError) as raised:
            await self.client.SubmitRun(
                pb.SubmitRunRequest(
                    task_kind=pb.POLICY_QA,
                    policy_input=pb.PolicyQaInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                    ),
                    idempotency_key="grpc-policy-no-query",
                ),
                metadata=(("x-principal-id", "principal-policy"),),
            )
        self.assertEqual(
            raised.exception.details(),
            "RETRIEVAL_QUERY_REQUIRED",
        )

    async def test_grpc_policy_qa_returns_typed_no_evidence_result(self):
        import asyncio

        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=NoEvidencePolicyRetriever(),
        )
        self.addAsyncCleanup(lifecycle.close)
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-policy"),)

        receipt = await client.SubmitRun(
            pb.SubmitRunRequest(
                task_kind=pb.POLICY_QA,
                policy_input=pb.PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    mode="keyword",
                    school_ids=["1001"],
                ),
                idempotency_key="grpc-policy-qa",
            ),
            metadata=metadata,
        )

        for _ in range(200):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=receipt.run_id),
                metadata=metadata,
            )
            if view.state == pb.SUCCEEDED:
                break
            await asyncio.sleep(0.01)

        self.assertTrue(receipt.accepted)
        self.assertEqual(view.task_kind, pb.POLICY_QA)
        self.assertEqual(view.result.result_kind, "POLICY_ANSWER")
        self.assertEqual(
            view.policy_answer.status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(
            view.policy_answer.effective_mode,
            "POLICY_QA",
        )
        self.assertIn(
            "BOUNDARY_NOTICE",
            [block.kind for block in view.policy_answer.blocks],
        )
        events = client.WatchRun(
            pb.WatchRunRequest(
                run_id=receipt.run_id,
                after_event_seq=0,
            ),
            metadata=metadata,
        )
        result_event = None
        while result_event is None:
            event = await asyncio.wait_for(events.read(), timeout=1)
            if event.type == pb.RESULT:
                result_event = event
        events.cancel()
        self.assertEqual(
            result_event.policy_answer,
            view.policy_answer,
        )
        session = await client.GetSession(
            pb.GetSessionRequest(session_id=receipt.session_id),
            metadata=metadata,
        )
        answer_messages = [
            message
            for message in session.messages
            if message.HasField("policy_answer")
        ]
        self.assertEqual(len(answer_messages), 1)
        self.assertEqual(
            answer_messages[0].policy_answer,
            view.policy_answer,
        )

    async def test_grpc_policy_qa_clarification_is_typed(self):
        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=NoEvidencePolicyRetriever(),
        )
        self.addAsyncCleanup(lifecycle.close)
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-policy"),)

        receipt = await client.SubmitRun(
            pb.SubmitRunRequest(
                task_kind=pb.POLICY_QA,
                policy_input=pb.PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些要求？",
                    province="湖南",
                    category="不限",
                    batch="不限",
                    school_ids=["30"],
                ),
                idempotency_key="grpc-policy-clarify",
            ),
            metadata=metadata,
        )
        view = await client.GetRun(
            pb.GetRunRequest(run_id=receipt.run_id),
            metadata=metadata,
        )

        self.assertEqual(view.state, pb.WAITING_HITL)
        self.assertEqual(
            view.current_interrupt.kind,
            "READONLY_INQUIRY_CLARIFY",
        )
        clarification = (
            view.current_interrupt.readonly_inquiry_clarification
        )
        self.assertEqual(
            clarification.reason_code,
            "READONLY_APPLICABLE_SCOPE_REQUIRED",
        )
        self.assertEqual(
            list(clarification.missing_fields),
            ["application_year"],
        )
        self.assertIn("报考年份", clarification.question)

    async def test_legacy_start_graph_delegates_to_submit_run(self):
        import json

        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn, auto_profile=True)
        self.addAsyncCleanup(lifecycle.close)
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-a"),)

        stream = client.StartGraph(
            pb.StartGraphRequest(
                trace=common_pb2.Trace(trace_id="legacy-trace"),
                user_text=json.dumps(
                    {
                        "province": "湖南",
                        "application_year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "score": 600,
                        "subjects": ["物理", "化学", "生物"],
                        "idempotency_key": "legacy-submit",
                    },
                    ensure_ascii=False,
                ),
            ),
            metadata=metadata,
        )
        try:
            event = await stream.read()
        finally:
            stream.cancel()
        payload = json.loads(event.payload_json)
        self.assertEqual(event.node, "ACCEPTED")
        self.assertTrue(payload["run_id"])
        view = await lifecycle.GetRun(
            principal_id="principal-a",
            run_id=UUID(payload["run_id"]),
        )
        self.assertEqual(view.state, "WAITING_HITL")

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        self.server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=RunLifecycle(self.dsn)),
            self.server,
        )
        port = self.server.add_insecure_port("127.0.0.1:0")
        await self.server.start()
        self.channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.client = pb_grpc.OrchestratorStub(self.channel)

    async def asyncTearDown(self) -> None:
        await self.channel.close()
        await self.server.stop(grace=None)

    async def test_grpc_transport_exposes_submit_get_watch_and_cancel(self):
        release_id = await self.seed_release()
        metadata = (("x-principal-id", "principal-a"),)

        receipt = await self.client.SubmitRun(
            pb.SubmitRunRequest(
                task_kind=pb.GENERATE_PLAN,
                profile_input=pb.StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=["物理", "化学", "生物"],
                ),
                idempotency_key="grpc-submit",
            ),
            metadata=metadata,
        )
        view = await self.client.GetRun(
            pb.GetRunRequest(run_id=receipt.run_id),
            metadata=metadata,
        )

        self.assertTrue(receipt.accepted)
        self.assertEqual(receipt.state, pb.QUEUED)
        self.assertEqual(view.release_id, release_id)

        events = self.client.WatchRun(
            pb.WatchRunRequest(run_id=receipt.run_id, after_event_seq=0),
            metadata=metadata,
        )
        event = await events.read()
        events.cancel()
        self.assertEqual(event.event_seq, 1)
        self.assertEqual(event.state_changed.to_state, "QUEUED")

        cancelled = await self.client.CancelRun(
            pb.CancelRunRequest(
                run_id=receipt.run_id,
                idempotency_key="grpc-cancel",
            ),
            metadata=metadata,
        )
        self.assertTrue(cancelled.accepted)
        self.assertEqual(cancelled.state, pb.CANCELLED)

    async def test_grpc_transport_requires_a_trusted_principal(self):
        await self.seed_release()

        with self.assertRaises(grpc.aio.AioRpcError) as raised:
            await self.client.SubmitRun(
                pb.SubmitRunRequest(
                    task_kind=pb.GENERATE_PLAN,
                    profile_input=pb.StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=["物理", "化学", "生物"],
                    ),
                    idempotency_key="grpc-no-principal",
                )
            )

        self.assertEqual(raised.exception.code(), grpc.StatusCode.UNAUTHENTICATED)
        self.assertEqual(raised.exception.details(), "PRINCIPAL_REQUIRED")

    async def test_grpc_resume_confirms_the_interrupt_profile_version(self):
        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        await self.seed_release()
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(
                lifecycle=RunLifecycle(self.dsn, auto_profile=True),
            ),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-a"),)

        try:
            receipt = await client.SubmitRun(
                pb.SubmitRunRequest(
                    task_kind=pb.GENERATE_PLAN,
                    profile_input=pb.StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=["物理", "化学", "生物"],
                    ),
                    idempotency_key="grpc-profile-submit",
                ),
                metadata=metadata,
            )
            waiting = await self._wait_for_grpc_interrupt(client, receipt.run_id, metadata)
            profile_version = waiting.current_interrupt.profile_version
            events = client.WatchRun(
                pb.WatchRunRequest(run_id=receipt.run_id, after_event_seq=0),
                metadata=metadata,
            )
            replayed_interrupt = None
            progress_event = None
            try:
                while replayed_interrupt is None or progress_event is None:
                    event = await events.read()
                    if event.type == pb.INTERRUPT:
                        replayed_interrupt = event.interrupt
                    elif event.type == pb.PROGRESS:
                        progress_event = event.progress
            finally:
                events.cancel()

            resumed = await client.ResumeRun(
                pb.ResumeRunRequest(
                    run_id=receipt.run_id,
                    interrupt_id=waiting.current_interrupt.interrupt_id,
                    expected_state_version=waiting.state_version,
                    profile_version=profile_version,
                    confirm_profile=pb.ConfirmProfileAnswer(),
                    idempotency_key="grpc-profile-confirm",
                ),
                metadata=metadata,
            )
            view = await self._wait_for_grpc_confirmation(client, receipt.run_id, metadata)

            self.assertTrue(resumed.accepted)
            self.assertEqual(resumed.state, pb.QUEUED)
            self.assertEqual(view.confirmed_profile_version, profile_version)
            self.assertFalse(view.HasField("current_interrupt"))
            self.assertEqual(replayed_interrupt.profile_version, profile_version)
            self.assertGreater(view.expires_at.seconds, 0)
            self.assertEqual(progress_event.stage, "INTAKE")
            self.assertTrue(progress_event.metadata["profile_version"])
        finally:
            await channel.close()
            await server.stop(grace=None)

    async def test_grpc_result_event_and_get_run_share_the_formal_report(self):
        from app.run_lifecycle import RunLifecycle
        from app.run_lifecycle.worker import RunLifecycleWorker
        from app.server import OrchestratorServicer

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="grpc-preview-worker",
            algo_client=FakeAlgoClient(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-a"),)

        receipt = await client.SubmitRun(
            pb.SubmitRunRequest(
                task_kind=pb.GENERATE_PLAN,
                profile_input=pb.StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=["物理", "化学", "生物"],
                ),
                idempotency_key="grpc-preview-submit",
            ),
            metadata=metadata,
        )
        waiting = await self._wait_for_grpc_interrupt(client, receipt.run_id, metadata)
        await client.ResumeRun(
            pb.ResumeRunRequest(
                run_id=receipt.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=waiting.current_interrupt.profile_version,
                confirm_profile=pb.ConfirmProfileAnswer(),
                idempotency_key="grpc-preview-confirm",
            ),
            metadata=metadata,
        )
        view = await self._wait_for_grpc_formal(client, receipt.run_id, metadata)
        events = client.WatchRun(
            pb.WatchRunRequest(run_id=receipt.run_id, after_event_seq=0),
            metadata=metadata,
        )
        result_event = None
        try:
            while result_event is None:
                event = await events.read()
                if event.type == pb.RESULT:
                    result_event = event
        finally:
            events.cancel()

        self.assertEqual(view.state, pb.SUCCEEDED)
        self.assertEqual(view.result.result_kind, "V1_FORMAL")
        self.assertEqual(view.formal_result.verification_status, "PASS")
        self.assertEqual(
            view.formal_result.report.report_version,
            "m5b-report-v1",
        )
        candidate_sections = [
            section
            for section in view.formal_result.report.sections
            if section.section_key == "candidate:U001|01"
        ]
        self.assertEqual(len(candidate_sections), 1)
        self.assertIn("U001", candidate_sections[0].body)
        self.assertEqual(result_event.formal_result, view.formal_result)

    async def test_grpc_error_event_has_a_typed_stable_reason(self):
        from app.run_lifecycle import RunLifecycle
        from app.run_lifecycle.worker import RunLifecycleWorker
        from app.server import OrchestratorServicer

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="grpc-error-worker",
            algo_client=MissingBasisAlgoClient(),
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        self.addAsyncCleanup(server.stop, None)
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        self.addAsyncCleanup(channel.close)
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-a"),)

        receipt = await client.SubmitRun(
            pb.SubmitRunRequest(
                task_kind=pb.GENERATE_PLAN,
                profile_input=pb.StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=["物理", "化学", "生物"],
                ),
                idempotency_key="grpc-error-submit",
            ),
            metadata=metadata,
        )
        waiting = await self._wait_for_grpc_interrupt(client, receipt.run_id, metadata)
        await client.ResumeRun(
            pb.ResumeRunRequest(
                run_id=receipt.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=waiting.current_interrupt.profile_version,
                confirm_profile=pb.ConfirmProfileAnswer(),
                idempotency_key="grpc-error-confirm",
            ),
            metadata=metadata,
        )
        events = client.WatchRun(
            pb.WatchRunRequest(run_id=receipt.run_id, after_event_seq=0),
            metadata=metadata,
        )
        error_event = None
        try:
            while error_event is None:
                event = await events.read()
                if event.type == pb.ERROR:
                    error_event = event.error
        finally:
            events.cancel()

        view = await client.GetRun(
            pb.GetRunRequest(run_id=receipt.run_id),
            metadata=metadata,
        )
        self.assertEqual(error_event.code, "VALIDATION_FAILED")
        self.assertFalse(error_event.retryable)
        self.assertEqual(view.state, pb.FAILED)
        self.assertFalse(view.HasField("result_preview"))

    async def test_grpc_macro_region_answer_uses_typed_clarification(self):
        from app.run_lifecycle import RunLifecycle
        from app.server import OrchestratorServicer

        await self.seed_release()
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(
                lifecycle=RunLifecycle(self.dsn, auto_profile=True),
            ),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (("x-principal-id", "principal-a"),)

        try:
            receipt = await client.SubmitRun(
                pb.SubmitRunRequest(
                    task_kind=pb.GENERATE_PLAN,
                    profile_input=pb.StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                        score=600,
                        subjects=["物理", "化学", "生物"],
                    ),
                    user_message="我不想去北方读大学",
                    idempotency_key="grpc-macro-region-submit",
                ),
                metadata=metadata,
            )
            asking = await self._wait_for_grpc_interrupt(
                client,
                receipt.run_id,
                metadata,
            )
            clarification = asking.current_interrupt.region_clarification
            self.assertEqual(
                clarification.reason_code,
                "MACRO_REGION_SCOPE_UNRESOLVED",
            )
            self.assertEqual(clarification.term, "北方")
            self.assertEqual(clarification.operation, "exclude")
            self.assertEqual(len(clarification.provinces), 31)
            self.assertEqual(len(clarification.presets), 7)

            await client.ResumeRun(
                pb.ResumeRunRequest(
                    run_id=receipt.run_id,
                    interrupt_id=asking.current_interrupt.interrupt_id,
                    expected_state_version=asking.state_version,
                    profile_version=(
                        asking.current_interrupt.profile_version
                    ),
                    region_answer=pb.RegionAnswer(
                        clarification_id=clarification.clarification_id,
                        provinces=[
                            "北京",
                            "天津",
                            "河北",
                            "山西",
                            "内蒙古",
                        ],
                        preset_ids=["north_china"],
                        catalog_version=clarification.catalog_version,
                    ),
                    idempotency_key="grpc-macro-region-answer",
                ),
                metadata=metadata,
            )
            confirmation = await self._wait_for_grpc_interrupt(
                client,
                receipt.run_id,
                metadata,
            )
            self.assertEqual(
                confirmation.current_interrupt.kind,
                "PROFILE_CONFIRM",
            )
            excluded = (
                confirmation.current_interrupt.fields[
                    "preferences.excluded_provinces"
                ].string_list.values
            )
            self.assertEqual(
                set(excluded),
                {"北京", "天津", "河北", "山西", "内蒙古"},
            )
            session = await client.GetSession(
                pb.GetSessionRequest(session_id=str(receipt.session_id)),
                metadata=metadata,
            )
            region_metadata = [
                message.metadata
                for message in session.messages
                if "region_clarification" in message.metadata
                or "resolved_provinces" in message.metadata
            ]
            self.assertTrue(region_metadata)
            self.assertTrue(
                all(
                    isinstance(value, str)
                    for metadata_item in region_metadata
                    for value in metadata_item.values()
                )
            )
        finally:
            await channel.close()
            await server.stop(grace=None)

    async def _wait_for_grpc_interrupt(self, client, run_id, metadata):
        import asyncio

        for _ in range(200):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=run_id),
                metadata=metadata,
            )
            if (
                view.state == pb.WAITING_HITL
                and view.HasField("current_interrupt")
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail("gRPC run 未进入 interrupt")

    async def test_grpc_report_explanation_is_typed_and_restorable(self):
        import asyncio

        from app.run_lifecycle import (
            RunLifecycle,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        await self.seed_release()
        profile = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=612,
            subjects=("物理", "化学", "生物"),
        )
        lifecycle = RunLifecycle(self.dsn, worker_owner="grpc-explain-worker")
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-grpc-explain",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=profile,
                idempotency_key="grpc-parent-explain",
            )
        )
        parent_result_version = await self._publish_minimal_formal(
            parent.run_id,
            parent.session_id,
            profile,
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-grpc-explain",
            session_id=parent.session_id,
            profile=profile,
            parent_result_version=parent_result_version,
            message_text="为什么中南大学排在前面？",
            idempotency_key="grpc-explain-question",
        )
        await lifecycle.run_due_work_once()

        metadata = (("x-principal-id", "principal-grpc-explain"),)
        view = await self.client.GetRun(
            pb.GetRunRequest(run_id=str(submission.run_id)),
            metadata=metadata,
        )
        self.assertEqual(view.report_explanation.status, "ANSWERED")
        self.assertEqual(
            view.report_explanation.effective_mode,
            "REPORT_EXPLANATION",
        )
        self.assertEqual(
            view.report_explanation.schema_version,
            "readonly-inquiry-answer-v1",
        )
        self.assertEqual(
            view.report_explanation.answer,
            view.conversation_answer,
        )
        self.assertIn(
            "candidate:1001|03",
            list(view.report_explanation.candidate_refs),
        )
        self.assertEqual(len(view.report_explanation.citations), 0)
        self.assertEqual(len(view.report_explanation.blocks[0].evidence_ids), 0)

        events = self.client.WatchRun(
            pb.WatchRunRequest(
                run_id=str(submission.run_id),
                after_event_seq=0,
            ),
            metadata=metadata,
        )
        result_event = None
        try:
            while result_event is None:
                event = await asyncio.wait_for(events.read(), timeout=1)
                if event.type == pb.RESULT:
                    result_event = event
        finally:
            events.cancel()
        self.assertEqual(
            result_event.report_explanation,
            view.report_explanation,
        )

        session = await self.client.GetSession(
            pb.GetSessionRequest(session_id=str(parent.session_id)),
            metadata=metadata,
        )
        answer_message = next(
            message
            for message in session.messages
            if message.HasField("report_explanation")
        )
        self.assertEqual(
            answer_message.report_explanation,
            view.report_explanation,
        )

    async def _wait_for_grpc_confirmation(self, client, run_id, metadata):
        import asyncio

        for _ in range(200):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=run_id),
                metadata=metadata,
            )
            if view.confirmed_profile_version:
                return view
            await asyncio.sleep(0.01)
        self.fail("gRPC run 未确认画像")

    async def _wait_for_grpc_formal(self, client, run_id, metadata):
        import asyncio

        for _ in range(300):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=run_id),
                metadata=metadata,
            )
            if view.HasField("formal_result"):
                return view
            await asyncio.sleep(0.01)
        self.fail("gRPC run 未发布 V1_FORMAL 正式报告")

    async def _publish_minimal_formal(self, run_id, session_id, profile):
        from uuid import uuid4

        from psycopg.types.json import Jsonb

        from app.run_lifecycle.profile import build_profile_fields

        profile_version = uuid4()
        result_version = uuid4()
        conn = await self._connect()
        try:
            run_row = await (
                await conn.execute(
                    "SELECT data_revision_set_id FROM run WHERE run_id = %s",
                    (run_id,),
                )
            ).fetchone()
            await conn.execute(
                """
                INSERT INTO profile_revision (
                    profile_version, session_id, run_id, revision_no,
                    lifecycle, fields, confirmed_at
                )
                VALUES (%s, %s, %s, 1, 'CONFIRMED', %s, NOW())
                """,
                (
                    profile_version,
                    session_id,
                    run_id,
                    Jsonb(build_profile_fields(profile)),
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    source_package_sha256, evidence_package_sha256,
                    verification_report_sha256, data_revision_set_id
                )
                VALUES (
                    %s, %s, 'rel_legacy_v1', %s, 'V1_FORMAL', %s,
                    '[]'::jsonb, '[]'::jsonb, %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    run_id,
                    profile_version,
                    Jsonb(
                        {
                            "report": {
                                "sections": [
                                    {
                                        "section_key": "candidate:1001|03",
                                        "title": "1. 中南大学 03专业组",
                                        "body": (
                                            "录取概率约 34%，策略分档：冲。"
                                        ),
                                        "citations": [
                                            {
                                                "evidence_id": (
                                                    "evidence:1001|03:probability"
                                                ),
                                                "evidence_type": "DERIVED",
                                                "content_sha256": "d" * 64,
                                                "label": (
                                                    "中南大学 03专业组录取概率为 "
                                                    "0.34 比例。"
                                                ),
                                                "source_uri": "",
                                                "section_path": (
                                                    "candidate:1001|03:probability"
                                                ),
                                                "release_id": "rel_legacy_v1",
                                            }
                                        ],
                                        "university_code": "1001",
                                        "university_name": "中南大学",
                                        "major_group": "03",
                                        "strategy_tier": "冲",
                                        "final_rank": 1,
                                        "probability": 0.34,
                                    }
                                ],
                                "unverified_facts": [],
                                "disclaimer": "仅供志愿参考。",
                                "no_admission_guarantee": "不保证录取。",
                            },
                            "verification_report": {
                                "claims": [
                                    {
                                        "claim_id": (
                                            "claim:candidate:1001|03:probability"
                                        ),
                                        "checked_against": [
                                            "evidence:1001|03:probability"
                                        ],
                                    }
                                ],
                            },
                            "risk_notice": "概率为历史估计。",
                        }
                    ),
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                    run_row["data_revision_set_id"],
                ),
            )
            await conn.execute(
                """
                INSERT INTO run_result_state_event (
                    result_version, status, reason
                )
                VALUES (%s, 'ACTIVE', NULL)
                """,
                (result_version,),
            )
            await conn.execute(
                """
                UPDATE run
                SET state = 'SUCCEEDED',
                    stage = 'FORMAL_READY',
                    confirmed_profile_version = %s,
                    result_version = %s,
                    result_kind = 'V1_FORMAL',
                    state_version = state_version + 1
                WHERE run_id = %s
                """,
                (profile_version, result_version, run_id),
            )
        finally:
            await conn.close()
        return result_version
