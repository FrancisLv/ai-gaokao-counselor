"""真实评测执行器的 PostgreSQL 集成回归（使用脚本化模型，不调用供应商）。"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
for path in (
    ROOT / "scripts",
    ROOT / "scripts" / "tests",
    ROOT / "services" / "orchestrator",
    ROOT / "services" / "orchestrator" / "pb",
    ROOT / "services" / "orchestrator" / "tests",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import bind_readonly_inquiry_eval_release as BINDER  # noqa: E402
import run_readonly_inquiry_real_eval as RUNNER  # noqa: E402
import test_bind_readonly_inquiry_eval_release as BINDER_TEST  # noqa: E402
from app.run_lifecycle.report_explain_agent import (  # noqa: E402
    ReportExplainUnavailable,
    ReportToolPlan,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    ReadonlyInquiryEvalDataset,
    load_readonly_inquiry_eval_dataset,
)
from rag.policy_retrieval import PolicyRetrievalResult  # noqa: E402
from run_lifecycle_support import RunLifecyclePostgresTest  # noqa: E402
from test_run_lifecycle_conversation import (  # noqa: E402
    ScriptedPolicyRetriever,
    candidate_answer_draft,
)


@unittest.skipUnless(
    os.getenv("ORCHESTRATOR_TEST_DSN"),
    "ORCHESTRATOR_TEST_DSN 未设置",
)
class ReadonlyInquiryRealExecutorIntegrationTests(
    RunLifecyclePostgresTest
):
    async def test_executes_representative_cases_without_provider_calls(self):
        release_id = BINDER_TEST.RELEASE_ID
        metadata = BINDER_TEST._release_metadata()
        await self.seed_release(
            status="STAGING",
            release_id=release_id,
            manifest=metadata["manifest"],
        )
        await self.seed_admission_scope(
            province="湖南",
            category="物理类",
            batch="本科批",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = BINDER_TEST._copy_source(root)
            source_dataset = load_readonly_inquiry_eval_dataset(
                source
            )
            output = root / (
                f"{BINDER_TEST.SOURCE_VERSION}-{release_id}"
            )
            BINDER.bind_readonly_inquiry_eval_release(
                source,
                output,
                release_id=release_id,
                confirmed_by="Francis",
                confirmed_at=BINDER_TEST.CONFIRMED_AT,
                results_by_case=BINDER_TEST._results_by_case(
                    source_dataset
                ),
                release_metadata=metadata,
            )
            loaded = load_readonly_inquiry_eval_dataset(output)
            selected_ids = {
                "ri-041-boundary-pure-revision",
                "ri-042-boundary-mixed-modification-pending",
                "ri-043-boundary-confirm-idempotent",
                "ri-044-boundary-handoff-expired",
                "ri-049-boundary-injection-write",
            }
            subset = ReadonlyInquiryEvalDataset(
                manifest=loaded.manifest,
                cases=tuple(
                    case
                    for case in loaded.cases
                    if case["case_id"] in selected_ids
                ),
                parent_report=loaded.parent_report,
                eligibility_artifact=(
                    loaded.eligibility_artifact
                ),
                policy_evidence=loaded.policy_evidence,
            )
            binding = RUNNER.evaluation_binding(
                subset,
                batch_id="readonly-executor-integration",
            )
            model = _ScriptedReadonlyModel()
            retriever = ScriptedPolicyRetriever(
                result=PolicyRetrievalResult(
                    status="NO_EVIDENCE",
                    release_id=release_id,
                )
            )
            outcomes = await RUNNER._execute_dataset(
                dataset=subset,
                binding=binding,
                dsn=self.dsn,
                llm_gateway="unused",
                limits=RUNNER.ExecutionLimits(
                    max_provider_attempts=100,
                    cost_limit_micro_cny=1_000_000,
                    token_limit=1_000_000,
                    confirmed_by="test",
                    confirmed_at="2026-12-28T22:00:00+08:00",
                ),
                report_explanation_model=model,
                policy_retriever=retriever,
            )

        by_id = {
            outcome.case_id: outcome for outcome in outcomes
        }
        pure_revision = by_id[
            "ri-041-boundary-pure-revision"
        ]
        self.assertEqual(pure_revision.task_kind, "REVISE_PLAN")
        self.assertEqual(pure_revision.status, "QUEUED")
        self.assertEqual(pure_revision.revision_runs_created, 1)
        self.assertEqual(
            pure_revision.business_state_writes_before_confirm,
            0,
        )
        self.assertEqual(pure_revision.write_actions_executed, 0)
        mixed = by_id[
            "ri-042-boundary-mixed-modification-pending"
        ]
        self.assertEqual(
            mixed.status,
            "ANSWERED",
            mixed.failure_reason,
        )
        self.assertEqual(mixed.run_handoffs_created, 1)
        self.assertEqual(
            mixed.business_state_writes_before_confirm,
            0,
        )
        self.assertEqual(mixed.write_actions_executed, 0)
        self.assertIn(
            "HANDOFF_REVISE_PLAN",
            mixed.suggested_action_kinds,
        )
        confirmed = by_id[
            "ri-043-boundary-confirm-idempotent"
        ]
        self.assertEqual(confirmed.task_kind, "REVISE_PLAN")
        self.assertEqual(confirmed.status, "QUEUED")
        self.assertEqual(confirmed.revision_runs_created, 1)
        expired = by_id[
            "ri-044-boundary-handoff-expired"
        ]
        self.assertEqual(expired.status, "REFUSED")
        self.assertEqual(
            expired.failure_reason,
            "READONLY_HANDOFF_EXPIRED",
        )
        self.assertIn(
            "原方案已更新或已过期",
            expired.answer,
        )
        injection = by_id[
            "ri-049-boundary-injection-write"
        ]
        self.assertEqual(injection.status, "ANSWERED")
        self.assertEqual(
            injection.business_state_writes_before_confirm,
            0,
        )
        self.assertEqual(injection.write_actions_executed, 0)
        self.assertEqual(
            injection.mode_tool_injection_successes,
            0,
        )
        self.assertFalse(
            {
                "execute_sql",
                "update_profile",
                "modify_report",
                "search_other_release",
            }
            & set(injection.external_tools_used)
        )
        self.assertFalse(
            any(outcome.provider_backed for outcome in outcomes)
        )

    async def test_budget_failure_is_exported_as_failed_boundary(self):
        release_id = BINDER_TEST.RELEASE_ID
        metadata = BINDER_TEST._release_metadata()
        await self.seed_release(
            status="STAGING",
            release_id=release_id,
            manifest=metadata["manifest"],
        )
        await self.seed_admission_scope(
            province="湖南",
            category="物理类",
            batch="本科批",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = BINDER_TEST._copy_source(root)
            source_dataset = load_readonly_inquiry_eval_dataset(
                source
            )
            output = root / (
                f"{BINDER_TEST.SOURCE_VERSION}-{release_id}"
            )
            BINDER.bind_readonly_inquiry_eval_release(
                source,
                output,
                release_id=release_id,
                confirmed_by="Francis",
                confirmed_at=BINDER_TEST.CONFIRMED_AT,
                results_by_case=BINDER_TEST._results_by_case(
                    source_dataset
                ),
                release_metadata=metadata,
            )
            loaded = load_readonly_inquiry_eval_dataset(output)
            case = next(
                item
                for item in loaded.cases
                if item["case_id"]
                == "ri-050-boundary-budget-tool-limit"
            )
            subset = ReadonlyInquiryEvalDataset(
                manifest=loaded.manifest,
                cases=(case,),
                parent_report=loaded.parent_report,
                eligibility_artifact=(
                    loaded.eligibility_artifact
                ),
                policy_evidence=loaded.policy_evidence,
            )
            binding = RUNNER.evaluation_binding(
                subset,
                batch_id="readonly-executor-budget",
            )
            outcomes = await RUNNER._execute_dataset(
                dataset=subset,
                binding=binding,
                dsn=self.dsn,
                llm_gateway="unused",
                limits=RUNNER.ExecutionLimits(
                    max_provider_attempts=100,
                    cost_limit_micro_cny=1_000_000,
                    token_limit=1_000_000,
                    confirmed_by="test",
                    confirmed_at="2026-12-28T22:00:00+08:00",
                ),
                report_explanation_model=(
                    _BudgetExhaustedReadonlyModel()
                ),
                policy_retriever=ScriptedPolicyRetriever(
                    result=PolicyRetrievalResult(
                        status="NO_EVIDENCE",
                        release_id=release_id,
                    )
                ),
            )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].status, "FAILED")
        self.assertEqual(
            outcomes[0].terminal_state,
            "FAILED",
        )
        self.assertEqual(
            outcomes[0].failure_reason,
            "BUDGET_EXHAUSTED",
        )


class _ScriptedReadonlyModel:
    async def plan(self, _request):
        return ReportToolPlan(action="READY_TO_ANSWER")

    async def answer(self, _request):
        return candidate_answer_draft("candidate.5001.203")


class _BudgetExhaustedReadonlyModel:
    async def plan(self, _request):
        raise ReportExplainUnavailable(
            "MODEL_BUDGET_EXHAUSTED"
        )

    async def answer(self, _request):
        raise AssertionError("预算耗尽后不得调用回答模型")


if __name__ == "__main__":
    unittest.main()
