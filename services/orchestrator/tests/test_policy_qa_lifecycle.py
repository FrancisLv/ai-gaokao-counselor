"""POLICY_QA 在线检索结果通过 RunLifecycle 外部行为验收。"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

from run_lifecycle_support import RunLifecyclePostgresTest
import test_run_lifecycle_conversation as conversation_support


class FakePolicyRetriever:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.queries = []

    async def retrieve(self, query):
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return self.result


class FakePolicyAnswerModel:
    def __init__(
        self,
        *,
        answer_result=None,
        error=None,
    ):
        self.answer_result = answer_result
        self.error = error
        self.plan_calls = 0
        self.answer_calls = []

    async def plan(self, request):
        self.plan_calls += 1
        raise AssertionError("POLICY_QA 不得调用报告工具规划")

    async def answer(self, request):
        self.answer_calls.append(request)
        if self.error is not None:
            raise self.error
        return self.answer_result


class PolicyQaLifecycleTests(RunLifecyclePostgresTest):
    async def test_direct_policy_qa_uses_deterministic_answer(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        evidence = conversation_support.policy_evidence(
            evidence_id="evidence-bju-direct-lifecycle",
            release_id=release_id,
            school_id="30",
            title="北京工业大学2025年本科招生章程",
            section_path="第四章 录取 > 第十五条",
            excerpt="外语单科高考成绩不得低于110分（满分150分）。",
        )
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=(evidence,),
            )
        )
        model = FakePolicyAnswerModel(
            error=AssertionError("deterministic route called model")
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy-direct",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学 102专业组有哪些资格限制？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    school_ids=("30",),
                ),
                idempotency_key="policy-direct-deterministic",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy-direct",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(
            view.policy_answer.answer_mode,
            "DETERMINISTIC",
        )
        self.assertFalse(view.policy_answer.degraded)
        self.assertEqual(model.answer_calls, [])
        self.assertIn("110", view.policy_answer.answer)

    async def test_policy_qa_submit_is_persisted_before_worker_retrieval(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    school_ids=("1001",),
                ),
                idempotency_key="policy-qa-worker-owned",
            )
        )

        self.assertEqual(receipt.state, "QUEUED")
        self.assertEqual(retriever.queries, [])
        await lifecycle.run_due_work_once()
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(len(retriever.queries), 1)

    async def test_normal_worker_does_not_claim_evaluation_principal_runs(
        self,
    ):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        principal_id = "eval:readonly-inquiry:worker-scope"
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        evaluator = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="readonly-eval-worker",
            worker_principal_id=principal_id,
            policy_retriever=retriever,
        )
        normal_worker = RunLifecycle(
            self.dsn,
            auto_profile=False,
            worker_owner="normal-worker",
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(evaluator.close)
        self.addAsyncCleanup(normal_worker.close)

        receipt = await evaluator.SubmitRun(
            SubmitRunCommand(
                principal_id=principal_id,
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    school_ids=("1001",),
                ),
                idempotency_key="eval-worker-ownership",
            )
        )

        await normal_worker.run_due_work_once()
        queued = await normal_worker.GetRun(
            principal_id=principal_id,
            run_id=receipt.run_id,
        )
        self.assertEqual(queued.state, "QUEUED")
        self.assertEqual(retriever.queries, [])

        await evaluator.run_due_work_once()
        finished = await self._wait_for_terminal(
            evaluator,
            principal_id=principal_id,
            run_id=receipt.run_id,
        )
        self.assertEqual(finished.state, "SUCCEEDED")

    async def test_policy_qa_rejects_a_profile_only_input(self):
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)
        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-policy",
                    session_id=None,
                    task_kind="POLICY_QA",
                    input=StructuredProfileInput(
                        province="湖南",
                        application_year=2025,
                        category="物理类",
                        batch="本科批",
                    ),
                    idempotency_key="policy-qa-wrong-input",
                )
            )
        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_SCOPE_INVALID",
        )

    async def test_policy_qa_rejects_an_unpublished_year_before_creating_a_run(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            RunLifecycleError,
            SubmitRunCommand,
        )

        await self.seed_release()
        lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-policy",
                    session_id=None,
                    task_kind="POLICY_QA",
                    input=PolicyQaInput(
                        query_text="转专业政策是什么？",
                        province="湖南",
                        application_year=2026,
                        category="物理类",
                        batch="本科批",
                    ),
                    idempotency_key="policy-qa-unpublished-year",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "APPLICATION_YEAR_UNSUPPORTED",
        )

    async def test_policy_qa_publishes_a_retrievable_evidence_result(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
            PolicyRetrievalDiagnostics,
            PolicyRetrievalResult,
        )

        release_id = await self.seed_release()
        evidence = EvidenceRef(
            evidence_id="evidence-policy-1",
            evidence_type="DOCUMENT",
            release_id=release_id,
            content_sha256="a" * 64,
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            producer_version="policy-retrieval-v1",
            document=DocumentEvidence(
                doc_id="doc-charter",
                chunk_id="chunk-transfer",
                title="湖南测试大学2025年招生章程",
                document_type="charter",
                issuer="湖南测试大学",
                issuer_type="university",
                issuer_id="school-1001",
                school_id="1001",
                source_uri="https://example.invalid/charter",
                fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                applicability=DocumentApplicability(
                    regions=("湖南",),
                    categories=("物理类",),
                    batches=("本科批",),
                    valid_from=date(2025, 1, 1),
                    valid_to=date(2025, 12, 31),
                ),
                section_path="第二章 > 转专业",
                excerpt_sha256="a" * 64,
                char_start=0,
                char_end=14,
                excerpt="第一条 学生可以申请转专业。",
                release_id=release_id,
                document_content_sha256="b" * 64,
                raw_storage_uri="s3://bucket/charter.txt",
                chunk_set_version="chunks-v1",
            ),
        )
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=(evidence,),
                diagnostics=PolicyRetrievalDiagnostics(
                    vector_candidates=2,
                    relevance_filtered_candidates=1,
                    relevance_policy_version="m4a-relevance-v1",
                ),
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    school_ids=("1001",),
                    document_types=("charter",),
                    mode="hybrid",
                ),
                idempotency_key="policy-qa-result",
            )
        )

        for _ in range(200):
            view = await lifecycle.GetRun(
                principal_id="principal-policy",
                run_id=receipt.run_id,
            )
            if view.state == "SUCCEEDED":
                break
            await asyncio.sleep(0.01)

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.result.result_kind, "POLICY_ANSWER")
        self.assertIsNotNone(view.policy_answer)
        self.assertEqual(view.policy_answer.status, "ANSWERED")
        self.assertEqual(view.policy_answer.effective_mode, "POLICY_QA")
        self.assertIn(
            "POLICY_EXPLANATION",
            [block.kind for block in view.policy_answer.blocks],
        )
        self.assertIn(
            "BOUNDARY_NOTICE",
            [block.kind for block in view.policy_answer.blocks],
        )
        self.assertEqual(
            view.result_payload["citations"][0]["evidence_id"],
            "evidence-policy-1",
        )
        self.assertEqual(
            view.result_payload["citations"][0]["release_id"],
            release_id,
        )
        self.assertEqual(retriever.queries[0].release_id, release_id)
        self.assertEqual(retriever.queries[0].school_ids, ("1001",))
        self.assertEqual(
            view.runtime_resolution["effective_mode"],
            "POLICY_QA",
        )
        self.assertEqual(
            view.runtime_resolution["authorized_tools"],
            ["search_bound_policy", "get_evidence_detail"],
        )
        session = await lifecycle.GetSession(
            principal_id="principal-policy",
            session_id=receipt.session_id,
        )
        user_messages = [
            message
            for message in session.messages
            if message.role == "USER"
        ]
        answer_messages = [
            message
            for message in session.messages
            if message.policy_answer is not None
        ]
        self.assertEqual(len(user_messages), 1)
        self.assertEqual(
            user_messages[0].content,
            "转专业政策是什么？",
        )
        self.assertEqual(len(answer_messages), 1)
        self.assertEqual(
            answer_messages[0].content,
            view.policy_answer.answer,
        )
        self.assertEqual(
            answer_messages[0].metadata,
            {
                "result_kind": "POLICY_ANSWER",
                "result_version": str(view.result.result_version),
            },
        )

    async def test_policy_qa_unsupported_scope_fails_with_the_stable_reason(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=FakePolicyRetriever(
                PolicyRetrievalResult(
                    status="UNSUPPORTED_SCOPE",
                    release_id=release_id,
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="本科批",
                    school_ids=("1001",),
                ),
                idempotency_key="policy-qa-unsupported",
            )
        )

        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.result.result_kind, "POLICY_ANSWER")
        self.assertEqual(
            view.policy_answer.status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertTrue(view.policy_answer.degraded)

    async def test_policy_qa_index_identity_error_is_not_no_evidence(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalError

        await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=FakePolicyRetriever(
                error=PolicyRetrievalError(
                    "INDEX_MODEL_MISMATCH",
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="转专业政策是什么？",
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    school_ids=("1001",),
                ),
                idempotency_key="policy-qa-index-error",
            )
        )

        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.result.result_kind, "POLICY_ANSWER")
        self.assertEqual(
            view.policy_answer.status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(
            view.policy_answer.degradation_reason,
            "POLICY_RETRIEVAL_UNAVAILABLE",
        )

    async def test_policy_qa_accepts_only_school_and_year_when_scope_is_unambiguous(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程有哪些要求？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="policy-school-year-only",
            )
        )

        for _ in range(100):
            view = await lifecycle.GetRun(
                principal_id="principal-policy",
                run_id=receipt.run_id,
            )
            if view.state in {"SUCCEEDED", "FAILED", "WAITING_HITL"}:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(len(retriever.queries), 1)
        scope = retriever.queries[0].scope
        self.assertEqual(scope.province, "湖南")
        self.assertEqual(scope.category, "不限")
        self.assertEqual(scope.batch, "不限")

    async def test_policy_qa_missing_year_waits_for_hitl_then_resumes(self):
        from app.run_lifecycle import (
            NaturalLanguageAnswer,
            PolicyQaInput,
            ResumeRunCommand,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些要求？",
                    province="湖南",
                    application_year=None,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-missing-year",
            )
        )

        self.assertEqual(receipt.state, "WAITING_HITL")
        view = await lifecycle.GetRun(
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(
            view.current_interrupt.kind,
            "READONLY_INQUIRY_CLARIFY",
        )
        self.assertEqual(
            view.current_interrupt.payload["clarification"]["reason_code"],
            "READONLY_APPLICABLE_SCOPE_REQUIRED",
        )
        self.assertEqual(
            view.current_interrupt.payload["clarification"][
                "missing_fields"
            ],
            ["application_year"],
        )
        self.assertEqual(retriever.queries, [])

        resumed = await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="principal-policy",
                run_id=receipt.run_id,
                interrupt_id=view.current_interrupt.interrupt_id,
                expected_state_version=view.state_version,
                profile_version=None,
                answer=NaturalLanguageAnswer(text="2025 年"),
                idempotency_key="policy-missing-year-resume",
            )
        )
        self.assertEqual(resumed.state, "QUEUED")
        final = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(final.state, "SUCCEEDED")
        self.assertEqual(final.result.result_kind, "POLICY_ANSWER")
        self.assertEqual(len(retriever.queries), 1)

    async def test_general_charter_rules_use_broad_scope_without_clarification(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text=(
                        "北京工业大学 2025 年招生章程"
                        "有哪些录取规则？"
                    ),
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="policy-general-rules-broad-scope",
            )
        )

        self.assertEqual(receipt.state, "QUEUED")
        await lifecycle.run_due_work_once()
        final = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(final.state, "SUCCEEDED")
        self.assertEqual(len(retriever.queries), 2)
        self.assertEqual(
            retriever.queries[0].section_path_keywords,
            ("录取", "录取规则"),
        )
        self.assertEqual(
            retriever.queries[1].section_path_keywords,
            (),
        )
        self.assertEqual(
            retriever.queries[0].scope.province,
            "湖南",
        )
        self.assertEqual(
            retriever.queries[0].scope.category,
            "不限",
        )
        self.assertEqual(
            retriever.queries[0].scope.batch,
            "不限",
        )

    async def test_account_exam_context_overrides_policy_scope(self):
        from app.run_lifecycle import (
            AccountExamContext,
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些要求？",
                    province="湖南",
                    application_year=2027,
                    category="历史类",
                    batch="本科批",
                    school_ids=("30",),
                ),
                idempotency_key="account-policy-context",
                account_exam_context=AccountExamContext(
                    application_year=2025,
                    subjects=("物理", "化学", "生物"),
                ),
            )
        )
        await lifecycle.run_due_work_once()
        final = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(final.state, "SUCCEEDED")
        self.assertEqual(len(retriever.queries), 1)
        self.assertEqual(
            retriever.queries[0].scope.application_year,
            2025,
        )
        self.assertEqual(
            retriever.queries[0].scope.category,
            "物理类",
        )

    async def test_policy_qa_multiple_schools_enters_clarification(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )

        await self.seed_release()
        retriever = FakePolicyRetriever()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学和湖南大学2025年招生章程有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30", "1001"),
                ),
                idempotency_key="policy-multi-school",
            )
        )

        self.assertEqual(receipt.state, "WAITING_HITL")
        view = await lifecycle.GetRun(
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(
            view.current_interrupt.payload["clarification"]["reason_code"],
            "READONLY_MULTI_SUBJECT_UNSUPPORTED",
        )
        self.assertEqual(retriever.queries, [])

    async def test_policy_qa_no_evidence_does_not_call_answer_model(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
        )
        model = FakePolicyAnswerModel()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-no-evidence-model",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(
            view.policy_answer.status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertEqual(
            view.policy_answer.answer_mode,
            "DETERMINISTIC",
        )
        self.assertEqual(model.answer_calls, [])
        self.assertIn("不能据此认为没有限制", view.policy_answer.answer)

    async def test_policy_qa_model_failure_uses_deterministic_excerpt(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.report_explain_agent import (
            ReportExplainUnavailable,
        )
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
            PolicyRetrievalResult,
        )
        from datetime import date, datetime, timezone

        release_id = await self.seed_release()
        evidence = EvidenceRef(
            evidence_id="evidence-policy-answer",
            evidence_type="DOCUMENT",
            release_id=release_id,
            content_sha256="a" * 64,
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            producer_version="policy-retrieval-v1",
            document=DocumentEvidence(
                doc_id="doc-charter",
                chunk_id="chunk-color",
                title="北京工业大学2025年本科招生章程",
                document_type="charter",
                issuer="北京工业大学",
                issuer_type="university",
                issuer_id="school-30",
                school_id="30",
                source_uri="https://example.invalid/charter",
                fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                applicability=DocumentApplicability(
                    regions=("全国",),
                    categories=("不限",),
                    batches=("不限",),
                    valid_from=date(2025, 1, 1),
                    valid_to=date(2025, 12, 31),
                ),
                section_path="第十八条",
                excerpt_sha256="a" * 64,
                char_start=0,
                char_end=23,
                excerpt="色弱考生不得报考医学类专业。",
                release_id=release_id,
                document_content_sha256="b" * 64,
                raw_storage_uri="s3://bucket/charter.txt",
                chunk_set_version="chunks-v1",
            ),
        )
        retriever = FakePolicyRetriever(
            PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=(evidence,),
            )
        )
        model = FakePolicyAnswerModel(
            error=ReportExplainUnavailable("MODEL_CALLS_DISABLED")
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=retriever,
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-model-fallback",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.policy_answer.status, "ANSWERED")
        self.assertTrue(view.policy_answer.degraded)
        self.assertEqual(
            view.policy_answer.answer_mode,
            "DETERMINISTIC_FALLBACK",
        )
        self.assertEqual(
            view.policy_answer.degradation_reason,
            "MODEL_CALLS_DISABLED",
        )
        self.assertEqual(len(model.answer_calls), 1)
        self.assertIn("色弱考生不得报考医学类专业", view.policy_answer.answer)
        self.assertEqual(model.plan_calls, 0)

    async def test_policy_qa_model_answer_keeps_hard_requirement_and_boundary(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
        )
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
            PolicyRetrievalResult,
        )
        from datetime import date, datetime, timezone

        release_id = await self.seed_release()
        evidence = EvidenceRef(
            evidence_id="evidence-model-answer",
            evidence_type="DOCUMENT",
            release_id=release_id,
            content_sha256="a" * 64,
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            producer_version="policy-retrieval-v1",
            document=DocumentEvidence(
                doc_id="doc-model-answer",
                chunk_id="chunk-model-answer",
                title="北京工业大学2025年本科招生章程",
                document_type="charter",
                issuer="北京工业大学",
                issuer_type="university",
                issuer_id="school-30",
                school_id="30",
                source_uri="https://example.invalid/charter",
                fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                applicability=DocumentApplicability(
                    regions=("全国",),
                    categories=("不限",),
                    batches=("不限",),
                    valid_from=date(2025, 1, 1),
                    valid_to=date(2025, 12, 31),
                ),
                section_path="第十八条",
                excerpt_sha256="a" * 64,
                char_start=0,
                char_end=23,
                excerpt="色弱考生不得报考医学类专业。",
                release_id=release_id,
                document_content_sha256="b" * 64,
                raw_storage_uri="s3://bucket/charter.txt",
                chunk_set_version="chunks-v1",
            ),
        )
        model = FakePolicyAnswerModel(
            answer_result=ReportAnswerDraft(
                status="ANSWERED",
                blocks=(
                    ReportAnswerBlockDraft(
                        kind="SUMMARY",
                        text=(
                            "[[fact:policy.evidence."
                            "evidence-model-answer.source]]"
                        ),
                    ),
                ),
                limitations=(),
                suggested_followups=("这所学校还有哪些单科要求？",),
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=FakePolicyRetriever(
                PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                )
            ),
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-model-answer",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.policy_answer.status, "ANSWERED")
        self.assertEqual(
            view.policy_answer.answer_mode,
            "LLM_ASSISTED",
        )
        self.assertIn("硬性资格要求", view.policy_answer.answer)
        self.assertIn(
            "BOUNDARY_NOTICE",
            [block.kind for block in view.policy_answer.blocks],
        )
        self.assertEqual(len(model.answer_calls), 1)
        self.assertEqual(model.plan_calls, 0)
        self.assertIn(
            "policy.evidence.",
            model.answer_calls[0].facts_json,
        )

    async def test_policy_qa_invalid_model_claim_falls_back_safely(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from app.run_lifecycle.report_explain_agent import (
            ReportAnswerBlockDraft,
            ReportAnswerDraft,
        )
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
            PolicyRetrievalResult,
        )
        from datetime import date, datetime, timezone

        release_id = await self.seed_release()
        evidence = EvidenceRef(
            evidence_id="evidence-invalid-model",
            evidence_type="DOCUMENT",
            release_id=release_id,
            content_sha256="a" * 64,
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            producer_version="policy-retrieval-v1",
            document=DocumentEvidence(
                doc_id="doc-invalid-model",
                chunk_id="chunk-invalid-model",
                title="北京工业大学2025年本科招生章程",
                document_type="charter",
                issuer="北京工业大学",
                issuer_type="university",
                issuer_id="school-30",
                school_id="30",
                source_uri="https://example.invalid/charter",
                fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                applicability=DocumentApplicability(
                    regions=("全国",),
                    categories=("不限",),
                    batches=("不限",),
                    valid_from=date(2025, 1, 1),
                    valid_to=date(2025, 12, 31),
                ),
                section_path="第十八条",
                excerpt_sha256="a" * 64,
                char_start=0,
                char_end=23,
                excerpt="色弱考生不得报考医学类专业。",
                release_id=release_id,
                document_content_sha256="b" * 64,
                raw_storage_uri="s3://bucket/charter.txt",
                chunk_set_version="chunks-v1",
            ),
        )
        model = FakePolicyAnswerModel(
            answer_result=ReportAnswerDraft(
                status="ANSWERED",
                blocks=(
                    ReportAnswerBlockDraft(
                        kind="SUMMARY",
                        text="你可以报考，资格核验通过。",
                    ),
                ),
                limitations=(),
                suggested_followups=(),
            )
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=FakePolicyRetriever(
                PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                )
            ),
            report_explanation_model=model,
        )
        self.addAsyncCleanup(lifecycle.close)

        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-invalid-model-claim",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )

        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(view.policy_answer.status, "ANSWERED")
        self.assertTrue(view.policy_answer.degraded)
        self.assertNotIn("你可以报考", view.policy_answer.answer)
        self.assertIn("色弱考生不得报考医学类专业", view.policy_answer.answer)

    async def test_policy_qa_cross_principal_and_cross_session_are_rejected(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            RunLifecycleError,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import PolicyRetrievalResult

        release_id = await self.seed_release()
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=False,
            policy_retriever=FakePolicyRetriever(
                PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-a",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程有哪些要求？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-principal-a",
            )
        )
        with self.assertRaises(RunLifecycleError):
            await lifecycle.GetRun(
                principal_id="principal-b",
                run_id=receipt.run_id,
            )
        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id="principal-b",
                    session_id=receipt.session_id,
                    task_kind="POLICY_QA",
                    input=PolicyQaInput(
                        query_text="北京工业大学2025年招生章程有哪些要求？",
                        province="湖南",
                        application_year=2025,
                        category="不限",
                        batch="不限",
                        school_ids=("30",),
                    ),
                    idempotency_key="policy-cross-session",
                )
            )
        self.assertEqual(raised.exception.reason, "RUN_FORBIDDEN")

    async def test_policy_qa_rejects_cross_release_evidence(self):
        from app.run_lifecycle import (
            PolicyQaInput,
            RunLifecycle,
            SubmitRunCommand,
        )
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
            PolicyRetrievalResult,
        )
        from datetime import date, datetime, timezone

        release_id = await self.seed_release()
        wrong_release = "rel-wrong"
        evidence = EvidenceRef(
            evidence_id="evidence-wrong-release",
            evidence_type="DOCUMENT",
            release_id=wrong_release,
            content_sha256="a" * 64,
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
            producer_version="policy-retrieval-v1",
            document=DocumentEvidence(
                doc_id="doc-charter",
                chunk_id="chunk-color",
                title="北京工业大学2025年本科招生章程",
                document_type="charter",
                issuer="北京工业大学",
                issuer_type="university",
                issuer_id="school-30",
                school_id="30",
                source_uri="https://example.invalid/charter",
                fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                applicability=DocumentApplicability(
                    regions=("全国",),
                    categories=("不限",),
                    batches=("不限",),
                    valid_from=date(2025, 1, 1),
                    valid_to=date(2025, 12, 31),
                ),
                section_path="第十八条",
                excerpt_sha256="a" * 64,
                char_start=0,
                char_end=10,
                excerpt="不得报考医学类专业。",
                release_id=wrong_release,
                document_content_sha256="b" * 64,
                raw_storage_uri="s3://bucket/charter.txt",
                chunk_set_version="chunks-v1",
            ),
        )
        lifecycle = RunLifecycle(
            self.dsn,
            auto_profile=True,
            policy_retriever=FakePolicyRetriever(
                PolicyRetrievalResult(
                    status="FOUND",
                    release_id=release_id,
                    evidence=(evidence,),
                )
            ),
        )
        self.addAsyncCleanup(lifecycle.close)
        receipt = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="principal-policy",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="policy-cross-release",
            )
        )
        view = await self._wait_for_terminal(
            lifecycle,
            principal_id="principal-policy",
            run_id=receipt.run_id,
        )
        self.assertEqual(view.state, "SUCCEEDED")
        self.assertEqual(
            view.policy_answer.status,
            "INSUFFICIENT_EVIDENCE",
        )
        self.assertNotIn(
            "evidence-wrong-release",
            str(view.result_payload),
        )

    @staticmethod
    async def _wait_for_terminal(lifecycle, *, principal_id, run_id):
        for _ in range(200):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
            if view.state in {"SUCCEEDED", "FAILED", "EXPIRED", "CANCELLED"}:
                return view
            await asyncio.sleep(0.01)
        raise AssertionError("run did not reach a terminal state")
