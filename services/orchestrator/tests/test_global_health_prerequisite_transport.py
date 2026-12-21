"""#103：健康前置状态的 gRPC 传输契约。"""
from __future__ import annotations

import asyncio

import grpc

from api.orchestrator.v1 import orchestrator_pb2 as pb
from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
from run_lifecycle_support import RunLifecyclePostgresTest
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


class GlobalHealthPrerequisiteGrpcTests(RunLifecyclePostgresTest):
    auto_confirm_global_health = False

    async def test_grpc_subject_state_read_and_idempotent_answer(self) -> None:
        from app.run_lifecycle import RunLifecycle

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        server, channel, client = await self._grpc_server(lifecycle)
        self.addAsyncCleanup(server.stop, None)
        self.addAsyncCleanup(channel.close)
        metadata = (("x-principal-id", "principal-grpc-health-api"),)

        initial = await client.GetGlobalHealthPrerequisiteState(
            pb.GetGlobalHealthPrerequisiteStateRequest(),
            metadata=metadata,
        )
        self.assertEqual(initial.state, "UNCONFIRMED")
        self.assertTrue(initial.policy_available)
        self.assertEqual(
            list(initial.question.options),
            ["没有", "有", "不确定"],
        )
        self.assertEqual(
            initial.question.policy.policy_title,
            "普通高等学校招生体检工作指导意见",
        )
        self.assertEqual(
            initial.question.policy.document_number,
            "教学〔2003〕3号",
        )

        confirmed = await client.SubmitGlobalHealthPrerequisiteAnswer(
            pb.SubmitGlobalHealthPrerequisiteAnswerRequest(
                answer="NONE",
                idempotency_key="grpc-health-none",
            ),
            metadata=metadata,
        )
        self.assertEqual(confirmed.state, "CONFIRMED_NONE")
        replayed = await client.SubmitGlobalHealthPrerequisiteAnswer(
            pb.SubmitGlobalHealthPrerequisiteAnswerRequest(
                answer="NONE",
                idempotency_key="grpc-health-none-replay",
            ),
            metadata=metadata,
        )
        self.assertEqual(replayed.state, "CONFIRMED_NONE")

    async def test_grpc_health_interrupt_stops_run_before_algorithm(
        self,
    ) -> None:
        from app.run_lifecycle import RunLifecycle
        from app.run_lifecycle.worker import RunLifecycleWorker
        from app.server import OrchestratorServicer

        await self.seed_release()
        algo = FakeAlgoClient()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            worker_owner="worker-grpc-health-stop",
            algo_client=algo,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)
        server, channel, client = await self._grpc_server(lifecycle)
        self.addAsyncCleanup(server.stop, None)
        self.addAsyncCleanup(channel.close)
        metadata = (("x-principal-id", "principal-grpc-health-stop"),)

        receipt = await client.SubmitRun(
            pb.SubmitRunRequest(
                profile_input=pb.StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=["物理", "化学", "生物"],
                ),
                task_kind=pb.GENERATE_PLAN,
                idempotency_key="grpc-health-stop-submit",
            ),
            metadata=metadata,
        )
        confirmation = await self._wait_for_interrupt(
            client,
            receipt.run_id,
            metadata,
            "PROFILE_CONFIRM",
        )
        await client.ResumeRun(
            pb.ResumeRunRequest(
                run_id=receipt.run_id,
                interrupt_id=(
                    confirmation.current_interrupt.interrupt_id
                ),
                expected_state_version=confirmation.state_version,
                profile_version=(
                    confirmation.current_interrupt.profile_version
                ),
                confirm_profile=pb.ConfirmProfileAnswer(),
                idempotency_key="grpc-health-stop-profile",
            ),
            metadata=metadata,
        )
        health = await self._wait_for_interrupt(
            client,
            receipt.run_id,
            metadata,
            "GLOBAL_HEALTH_PREREQUISITE",
        )
        view = health.current_interrupt.global_health_prerequisite
        self.assertEqual(view.state, "UNCONFIRMED")
        self.assertEqual(
            list(view.question.options),
            ["没有", "有", "不确定"],
        )
        self.assertTrue(
            view.question.policy.official_url.startswith(
                "http://www.moe.gov.cn/"
            )
        )
        self.assertEqual(algo.calls, [])

        stopped = await client.ResumeRun(
            pb.ResumeRunRequest(
                run_id=receipt.run_id,
                interrupt_id=health.current_interrupt.interrupt_id,
                expected_state_version=health.state_version,
                profile_version=(
                    health.current_interrupt.profile_version
                ),
                global_health_prerequisite_answer=(
                    pb.GlobalHealthPrerequisiteAnswer(
                        answer="UNSURE",
                    )
                ),
                idempotency_key="grpc-health-stop-answer",
            ),
            metadata=metadata,
        )
        self.assertEqual(stopped.state, pb.BLOCKED)
        completed = await self._wait_for_terminal(
            client,
            receipt.run_id,
            metadata,
        )
        self.assertEqual(completed.state, pb.BLOCKED)
        self.assertEqual(
            completed.terminal_reason,
            "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
        )
        self.assertFalse(completed.HasField("formal_result"))
        self.assertFalse(completed.HasField("result_preview"))
        self.assertEqual(algo.calls, [])

    async def _grpc_server(self, lifecycle):
        from app.server import OrchestratorServicer

        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=lifecycle),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        client = pb_grpc.OrchestratorStub(channel)
        return server, channel, client

    async def _wait_for_interrupt(
        self,
        client,
        run_id: str,
        metadata,
        kind: str,
    ):
        for _ in range(300):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=run_id),
                metadata=metadata,
            )
            if (
                view.state == pb.WAITING_HITL
                and view.HasField("current_interrupt")
                and view.current_interrupt.kind == kind
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail(f"run did not expose {kind}")

    async def _wait_for_terminal(self, client, run_id: str, metadata):
        for _ in range(300):
            view = await client.GetRun(
                pb.GetRunRequest(run_id=run_id),
                metadata=metadata,
            )
            if view.state in {
                pb.EXPIRED,
                pb.BLOCKED,
                pb.SUCCEEDED,
                pb.FAILED,
                pb.CANCELLED,
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not reach a terminal state")
