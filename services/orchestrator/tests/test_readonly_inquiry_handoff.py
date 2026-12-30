"""受控只读查询的修订交接与资格边界测试。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import unittest
from uuid import UUID

from app.run_lifecycle import (
    ConfirmRunHandoffCommand,
    RunLifecycle,
    RunLifecycleError,
    SubmitRunCommand,
)
from rag.policy_retrieval import PolicyRetrievalResult
from run_lifecycle_support import RunLifecyclePostgresTest
import test_run_lifecycle_conversation as conversation_support


class ReadonlyInquiryHandoffTests(RunLifecyclePostgresTest):
    async def _create_handoff(
        self,
        *,
        principal_id: str = "principal-handoff",
        message_text: str = (
            "为什么中南大学03专业组属于冲档，"
            "有哪些资格限制，同时不要武汉？"
        ),
    ):
        release_id = await self.seed_release()
        retriever = conversation_support.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=(
                    conversation_support.policy_evidence(
                        evidence_id="evidence-handoff-149",
                        release_id=release_id,
                        excerpt="色盲考生不得录取到计算机科学与技术专业。",
                    ),
                ),
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="handoff-149-worker",
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key=f"{principal_id}-parent",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id=principal_id,
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text=message_text,
            idempotency_key=f"{principal_id}-readonly",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id=principal_id,
            run_id=submission.run_id,
        )
        action = next(
            item
            for item in view.report_explanation.suggested_actions
            if item.kind == "HANDOFF_REVISE_PLAN"
        )
        return {
            "lifecycle": lifecycle,
            "parent": parent,
            "parent_result_version": parent_result_version,
            "submission": submission,
            "view": view,
            "action": action,
            "principal_id": principal_id,
            "message_text": message_text,
        }

    async def test_mixed_readonly_creates_handoff_then_confirm_creates_one_revision(self):
        data = await self._create_handoff()
        action = data["action"]
        lifecycle = data["lifecycle"]
        submission = data["submission"]

        self.assertEqual(submission.task_kind, "EXPLAIN_RESULT")
        self.assertEqual(
            data["view"].report_explanation.effective_mode,
            "MIXED_READONLY",
        )
        self.assertEqual(action.kind, "HANDOFF_REVISE_PLAN")
        self.assertTrue(action.handoff_id)
        self.assertIsNotNone(action.expires_at)
        handoff_id = UUID(action.handoff_id)

        conn = await self._connect()
        try:
            handoff = await (
                await conn.execute(
                    """
                    SELECT status, intent_text, source_run_id
                    FROM run_handoff
                    WHERE handoff_id = %s
                    """,
                    (handoff_id,),
                )
            ).fetchone()
            revisions_before = await (
                await conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM run
                         WHERE session_id = %s
                           AND task_kind = 'REVISE_PLAN'
                        ) AS revisions,
                        (SELECT COUNT(*) FROM profile_revision
                         WHERE session_id = %s
                        ) AS profile_revisions,
                        (SELECT COUNT(*) FROM run_result result
                         JOIN run source
                           ON source.run_id = result.run_id
                         WHERE source.session_id = %s
                           AND result.result_kind = 'V1_FORMAL'
                        ) AS formal_results
                    """,
                    (
                        data["parent"].session_id,
                        data["parent"].session_id,
                        data["parent"].session_id,
                    ),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(handoff["status"], "OPEN")
        self.assertEqual(
            handoff["intent_text"],
            data["message_text"],
        )
        self.assertEqual(handoff["source_run_id"], submission.run_id)
        self.assertEqual(revisions_before["revisions"], 0)
        self.assertEqual(revisions_before["profile_revisions"], 1)
        self.assertEqual(revisions_before["formal_results"], 1)

        confirmed = await lifecycle.ConfirmRunHandoff(
            ConfirmRunHandoffCommand(
                principal_id=data["principal_id"],
                handoff_id=handoff_id,
                idempotency_key="handoff-confirm-1",
            )
        )
        self.assertEqual(confirmed.task_kind, "REVISE_PLAN")
        self.assertEqual(confirmed.status, "QUEUED")
        self.assertFalse(confirmed.replayed)

        replayed = await lifecycle.ConfirmRunHandoff(
            ConfirmRunHandoffCommand(
                principal_id=data["principal_id"],
                handoff_id=handoff_id,
                idempotency_key="handoff-confirm-2",
            )
        )
        self.assertEqual(replayed.run_id, confirmed.run_id)
        self.assertTrue(replayed.replayed)

        await lifecycle.run_due_work_once()
        revision = await lifecycle.GetRun(
            principal_id=data["principal_id"],
            run_id=confirmed.run_id,
        )
        self.assertEqual(revision.state, "WAITING_HITL")
        self.assertEqual(
            revision.current_interrupt.kind,
            "PROFILE_CONFIRM",
        )
        fields = revision.current_interrupt.payload["fields"]
        self.assertIn(
            "武汉",
            fields["preferences.excluded_cities"]["value"],
        )

        conn = await self._connect()
        try:
            status = await (
                await conn.execute(
                    """
                    SELECT status, consumed_by_run_id
                    FROM run_handoff
                    WHERE handoff_id = %s
                    """,
                    (handoff_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(status["status"], "CONSUMED")
        self.assertEqual(
            status["consumed_by_run_id"],
            confirmed.run_id,
        )

    async def test_concurrent_handoff_confirmation_returns_the_same_revision(self):
        data = await self._create_handoff(
            principal_id="principal-handoff-concurrent"
        )
        handoff_id = UUID(data["action"].handoff_id)
        lifecycle = data["lifecycle"]
        first, second = await asyncio.gather(
            lifecycle.ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=data["principal_id"],
                    handoff_id=handoff_id,
                    idempotency_key="handoff-concurrent-1",
                )
            ),
            lifecycle.ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=data["principal_id"],
                    handoff_id=handoff_id,
                    idempotency_key="handoff-concurrent-2",
                )
            ),
        )
        self.assertEqual(first.run_id, second.run_id)
        self.assertNotEqual(first.replayed, second.replayed)

    async def test_cross_principal_handoff_confirmation_is_rejected(self):
        data = await self._create_handoff(
            principal_id="principal-handoff-owner"
        )
        with self.assertRaises(RunLifecycleError) as raised:
            await data["lifecycle"].ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id="principal-handoff-other",
                    handoff_id=UUID(data["action"].handoff_id),
                    idempotency_key="handoff-cross-owner",
                )
            )
        self.assertEqual(raised.exception.reason, "RUN_FORBIDDEN")

    async def test_expired_handoff_is_marked_expired_without_revision(self):
        data = await self._create_handoff(
            principal_id="principal-handoff-expired"
        )
        handoff_id = UUID(data["action"].handoff_id)
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run_handoff
                SET expires_at = NOW() - INTERVAL '1 minute'
                WHERE handoff_id = %s
                """,
                (handoff_id,),
            )
        finally:
            await conn.close()

        with self.assertRaises(RunLifecycleError) as raised:
            await data["lifecycle"].ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=data["principal_id"],
                    handoff_id=handoff_id,
                    idempotency_key="handoff-expired",
                )
            )
        self.assertEqual(
            raised.exception.reason,
            "READONLY_HANDOFF_EXPIRED",
        )
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT status
                    FROM run_handoff
                    WHERE handoff_id = %s
                    """,
                    (handoff_id,),
                )
            ).fetchone()
            revision_count = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run
                    WHERE session_id = %s
                      AND task_kind = 'REVISE_PLAN'
                    """,
                    (data["parent"].session_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["status"], "EXPIRED")
        self.assertEqual(revision_count["count"], 0)

    async def test_stale_parent_marks_handoff_stale_without_revision(self):
        data = await self._create_handoff(
            principal_id="principal-handoff-stale"
        )
        handoff_id = UUID(data["action"].handoff_id)
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET status = 'REVOKED', revoked_at = NOW()
                WHERE release_id = (
                    SELECT release_id
                    FROM run
                    WHERE run_id = %s
                )
                """,
                (data["submission"].run_id,),
            )
        finally:
            await conn.close()

        with self.assertRaises(RunLifecycleError) as raised:
            await data["lifecycle"].ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=data["principal_id"],
                    handoff_id=handoff_id,
                    idempotency_key="handoff-stale",
                )
            )
        self.assertEqual(
            raised.exception.reason,
            "READONLY_HANDOFF_STALE",
        )
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT status
                    FROM run_handoff
                    WHERE handoff_id = %s
                    """,
                    (handoff_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["status"], "STALE")

    async def test_stale_source_result_marks_handoff_stale_without_revision(self):
        data = await self._create_handoff(
            principal_id="principal-handoff-source-stale"
        )
        handoff_id = UUID(data["action"].handoff_id)
        source_result_version = data["view"].result.result_version
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO run_result_state_event (
                    result_version, status, reason
                )
                VALUES (
                    %s, 'STALE', 'SOURCE_RESULT_SUPERSEDED'
                )
                """,
                (source_result_version,),
            )
        finally:
            await conn.close()

        with self.assertRaises(RunLifecycleError) as raised:
            await data["lifecycle"].ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=data["principal_id"],
                    handoff_id=handoff_id,
                    idempotency_key="handoff-source-stale",
                )
            )
        self.assertEqual(
            raised.exception.reason,
            "READONLY_HANDOFF_STALE",
        )
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT status
                    FROM run_handoff
                    WHERE handoff_id = %s
                    """,
                    (handoff_id,),
                )
            ).fetchone()
            revision_count = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run
                    WHERE session_id = %s
                      AND task_kind = 'REVISE_PLAN'
                    """,
                    (data["parent"].session_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(row["status"], "STALE")
        self.assertEqual(revision_count["count"], 0)

    async def test_pure_revision_keeps_direct_entry_without_handoff(self):
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="direct-revision-149-worker",
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-direct-revision-149",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key="parent-direct-revision-149",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_minimal_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-direct-revision-149",
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text="不要武汉",
            idempotency_key="direct-revision-149",
        )

        self.assertEqual(submission.task_kind, "REVISE_PLAN")
        conn = await self._connect()
        try:
            counts = await (
                await conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM run_handoff
                         WHERE session_id = %s) AS handoffs,
                        (SELECT COUNT(*) FROM run
                         WHERE session_id = %s
                           AND task_kind = 'REVISE_PLAN') AS revisions
                    """,
                    (parent.session_id, parent.session_id),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(counts["handoffs"], 0)
        self.assertEqual(counts["revisions"], 1)

    async def test_model_cannot_turn_readonly_proposal_into_direct_revision(self):
        from app.run_lifecycle import RunLifecycle, SubmitRunCommand
        from app.run_lifecycle.conversation_intent import ConversationIntent

        class MixedIntentClassifier:
            def __init__(self):
                self.calls = 0

            async def classify(self, request):
                self.calls += 1
                return ConversationIntent(
                    decision="REVISE_PLAN",
                    patch={"excluded_cities": ["武汉"]},
                    requires_policy_evidence=True,
                )

        release_id = await self.seed_release()
        classifier = MixedIntentClassifier()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="model-mixed-handoff-149-worker",
            conversation_intent_classifier=classifier,
            policy_retriever=conversation_support.ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-model-mixed-handoff-149",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key="parent-model-mixed-handoff-149",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-model-mixed-handoff-149",
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text="帮我看看中南大学03专业组，把武汉筛掉",
            idempotency_key="model-mixed-handoff-149",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id="principal-model-mixed-handoff-149",
            run_id=submission.run_id,
        )

        self.assertEqual(classifier.calls, 1)
        self.assertEqual(submission.task_kind, "POLICY_QA")
        self.assertEqual(
            view.runtime_resolution["effective_mode"],
            "POLICY_QA",
        )
        self.assertTrue(
            any(
                action.kind == "HANDOFF_REVISE_PLAN"
                and action.handoff_id
                for action in view.policy_answer.suggested_actions
            )
        )
        conn = await self._connect()
        try:
            revisions = await (
                await conn.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM run
                    WHERE session_id = %s
                      AND task_kind = 'REVISE_PLAN'
                    """,
                    (parent.session_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(revisions["count"], 0)

    async def test_policy_qa_modification_creates_handoff_and_eligibility_guidance(self):
        release_id = await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="policy-handoff-149-worker",
            policy_retriever=conversation_support.ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy-handoff-149",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key="parent-policy-handoff-149",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-policy-handoff-149",
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text=(
                "我能不能报考中南大学03专业组？"
                "有哪些资格限制，同时不要武汉？"
            ),
            idempotency_key="policy-handoff-149",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id="principal-policy-handoff-149",
            run_id=submission.run_id,
        )

        self.assertEqual(submission.task_kind, "POLICY_QA")
        actions = {
            action.kind: action
            for action in view.policy_answer.suggested_actions
        }
        self.assertIn("HANDOFF_REVISE_PLAN", actions)
        self.assertIn("HANDOFF_ELIGIBILITY_CHECK", actions)
        self.assertFalse(
            actions["HANDOFF_ELIGIBILITY_CHECK"].handoff_id
        )
        conn = await self._connect()
        try:
            counts = await (
                await conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM run_handoff
                         WHERE source_run_id = %s) AS handoffs,
                        (SELECT COUNT(*) FROM run
                         WHERE session_id = %s
                           AND task_kind = 'REVISE_PLAN') AS revisions
                    """,
                    (submission.run_id, parent.session_id),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(counts["handoffs"], 1)
        self.assertEqual(counts["revisions"], 0)

        confirmed = await lifecycle.ConfirmRunHandoff(
            ConfirmRunHandoffCommand(
                principal_id="principal-policy-handoff-149",
                handoff_id=UUID(
                    actions["HANDOFF_REVISE_PLAN"].handoff_id
                ),
                idempotency_key="policy-handoff-confirm-149",
            )
        )
        self.assertEqual(confirmed.task_kind, "REVISE_PLAN")
        self.assertEqual(confirmed.status, "QUEUED")

    async def test_report_personal_eligibility_without_gate_adds_guidance_only(self):
        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="eligibility-guidance-149-worker",
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-eligibility-guidance-149",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key="parent-eligibility-guidance-149",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_minimal_formal(
                self,
                parent.run_id,
                parent.session_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-eligibility-guidance-149",
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text="我能不能报考中南大学03专业组？",
            idempotency_key="eligibility-guidance-149",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id="principal-eligibility-guidance-149",
            run_id=submission.run_id,
        )
        self.assertIn(
            "个人报考资格不能在报告解释中直接判断",
            view.report_explanation.answer,
        )
        self.assertIn(
            "请在正式方案中",
            view.report_explanation.answer,
        )
        self.assertIn(
            "不能代替资格结论",
            view.report_explanation.answer,
        )
        self.assertEqual(
            view.report_explanation.blocks[0].kind,
            "REPORT_EXPLANATION",
        )
        self.assertIn(
            "candidate:1001|03",
            list(view.report_explanation.candidate_refs),
        )
        actions = view.report_explanation.suggested_actions
        guidance = next(
            action
            for action in actions
            if action.kind == "HANDOFF_ELIGIBILITY_CHECK"
        )
        self.assertTrue(
            any(
                action.kind == "HANDOFF_ELIGIBILITY_CHECK"
                for action in actions
            )
        )
        self.assertFalse(guidance.handoff_id)
        self.assertIsNone(guidance.expires_at)
        self.assertFalse(
            any(
                action.kind == "HANDOFF_REVISE_PLAN"
                for action in actions
            )
        )
        conn = await self._connect()
        try:
            count = await (
                await conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM run_handoff
                         WHERE source_run_id = %s) AS handoffs,
                        (SELECT COUNT(*) FROM run
                         WHERE session_id = %s) AS runs,
                        (SELECT COUNT(*) FROM run_formal_gate_artifact
                         WHERE run_id = %s) AS eligibility_artifacts
                    """,
                    (
                        submission.run_id,
                        parent.session_id,
                        submission.run_id,
                    ),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(count["handoffs"], 0)
        self.assertEqual(count["runs"], 2)
        self.assertEqual(count["eligibility_artifacts"], 0)

    async def test_grpc_confirm_handoff_is_idempotent(self):
        import grpc

        from api.orchestrator.v1 import orchestrator_pb2 as pb
        from api.orchestrator.v1 import orchestrator_pb2_grpc as pb_grpc
        from app.server import OrchestratorServicer

        data = await self._create_handoff(
            principal_id="principal-grpc-handoff-149"
        )
        server = grpc.aio.server()
        pb_grpc.add_OrchestratorServicer_to_server(
            OrchestratorServicer(lifecycle=data["lifecycle"]),
            server,
        )
        port = server.add_insecure_port("127.0.0.1:0")
        await server.start()
        channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
        client = pb_grpc.OrchestratorStub(channel)
        metadata = (
            ("x-principal-id", data["principal_id"]),
        )
        try:
            first = await client.ConfirmRunHandoff(
                pb.ConfirmRunHandoffRequest(
                    handoff_id=data["action"].handoff_id,
                    idempotency_key="grpc-handoff-first",
                ),
                metadata=metadata,
            )
            replay = await client.ConfirmRunHandoff(
                pb.ConfirmRunHandoffRequest(
                    handoff_id=data["action"].handoff_id,
                    idempotency_key="grpc-handoff-replay",
                ),
                metadata=metadata,
            )
        finally:
            await channel.close()
            await server.stop(None)

        self.assertEqual(first.run_id, replay.run_id)
        self.assertEqual(first.task_kind, "REVISE_PLAN")
        self.assertFalse(first.replayed)
        self.assertTrue(replay.replayed)

    async def test_evaluation_staging_release_allows_readonly_handoff_round_trip(
        self,
    ):
        release_id = await self.seed_release(status="STAGING")
        await self.seed_admission_scope(
            province="湖南",
            category="物理类",
            batch="本科批",
        )
        retriever = conversation_support.ScriptedPolicyRetriever(
            result=PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="readonly-staging-eval",
            policy_retriever=retriever,
            evaluation_staging_release_id=release_id,
        )
        self.addAsyncCleanup(lifecycle.close)
        parent = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-staging-readonly",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=conversation_support.ConversationHistoryTests.profile(),
                idempotency_key="staging-readonly-parent",
            )
        )
        parent_result_version = (
            await conversation_support.ConversationHistoryTests.publish_candidate_formal(
                self,
                parent.run_id,
                parent.session_id,
                release_id=release_id,
            )
        )
        submission = await lifecycle.SubmitConversationMessage(
            principal_id="principal-staging-readonly",
            session_id=parent.session_id,
            profile=conversation_support.ConversationHistoryTests.profile(),
            parent_result_version=parent_result_version,
            message_text=(
                "为什么中南大学03专业组属于冲档，"
                "同时不要武汉？"
            ),
            idempotency_key="staging-readonly-handoff",
        )
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(
            principal_id="principal-staging-readonly",
            run_id=submission.run_id,
        )
        self.assertEqual(view.release_id, release_id)
        action = next(
            item
            for item in (
                view.report_explanation.suggested_actions
            )
            if item.kind == "HANDOFF_REVISE_PLAN"
        )
        confirmed = await lifecycle.ConfirmRunHandoff(
            ConfirmRunHandoffCommand(
                principal_id="principal-staging-readonly",
                handoff_id=UUID(action.handoff_id),
                idempotency_key="staging-readonly-confirm",
            )
        )
        self.assertEqual(confirmed.task_kind, "REVISE_PLAN")
        self.assertEqual(confirmed.status, "QUEUED")


class ReadonlyInquiryHandoffBoundaryTests(unittest.TestCase):
    def test_server_replaces_forged_handoff_identity(self):
        server_handoff_id = UUID(
            "00000000-0000-0000-0000-000000000149"
        )
        expires_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
        projected = RunLifecycle._with_handoff_action(
            {
                "suggested_actions": [
                    {
                        "kind": "REVISE_PLAN",
                        "label": "旧动作",
                        "message_text": "调整",
                    },
                    {
                        "kind": "HANDOFF_REVISE_PLAN",
                        "label": "伪造交接",
                        "handoff_id": "forged",
                        "expires_at": "2099-01-01T00:00:00+00:00",
                    },
                    {
                        "kind": "HANDOFF_ELIGIBILITY_CHECK",
                        "label": "资格引导",
                        "handoff_id": "forged-guidance",
                    },
                ]
            },
            handoff_id=server_handoff_id,
            expires_at=expires_at,
        )

        handoffs = [
            action
            for action in projected["suggested_actions"]
            if action["kind"] == "HANDOFF_REVISE_PLAN"
        ]
        self.assertEqual(len(handoffs), 1)
        self.assertEqual(
            handoffs[0]["handoff_id"],
            str(server_handoff_id),
        )
        self.assertEqual(
            handoffs[0]["expires_at"],
            expires_at.isoformat(),
        )
        self.assertFalse(
            any(
                action["kind"] == "REVISE_PLAN"
                for action in projected["suggested_actions"]
            )
        )
        guidance = next(
            action
            for action in projected["suggested_actions"]
            if action["kind"] == "HANDOFF_ELIGIBILITY_CHECK"
        )
        self.assertNotIn("handoff_id", guidance)
        self.assertNotIn("expires_at", guidance)

    def test_eligibility_guidance_cannot_publish_forged_handoff(self):
        projected = RunLifecycle._with_eligibility_guidance_action(
            {
                "suggested_actions": [
                    {
                        "kind": "HANDOFF_REVISE_PLAN",
                        "label": "伪造交接",
                        "handoff_id": "forged",
                    },
                    {
                        "kind": "HANDOFF_ELIGIBILITY_CHECK",
                        "label": "伪造引导",
                        "handoff_id": "forged-guidance",
                        "expires_at": "2099-01-01T00:00:00+00:00",
                    },
                ]
            }
        )

        self.assertFalse(
            any(
                action["kind"] == "HANDOFF_REVISE_PLAN"
                for action in projected["suggested_actions"]
            )
        )
        guidance = [
            action
            for action in projected["suggested_actions"]
            if action["kind"] == "HANDOFF_ELIGIBILITY_CHECK"
        ]
        self.assertEqual(len(guidance), 1)
        self.assertNotIn("handoff_id", guidance[0])
        self.assertNotIn("expires_at", guidance[0])


if __name__ == "__main__":
    import unittest

    unittest.main()
