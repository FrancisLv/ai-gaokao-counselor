"""报告解释评测集、门禁与不可变 EvalRun。"""
from __future__ import annotations

from pathlib import Path
import unittest

from run_lifecycle_support import RunLifecyclePostgresTest


REPO_ROOT = Path(__file__).resolve().parents[3]
DATASET_DIR = (
    REPO_ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.1.0-draft"
)


class ReportExplainEvalDatasetTests(unittest.TestCase):
    def test_loads_versioned_fifty_case_human_review_draft(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.1.0-draft",
        )
        self.assertEqual(dataset.manifest["case_count"], 50)
        self.assertEqual(len(dataset.cases), 50)
        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            len({case["case_id"] for case in dataset.cases}),
            50,
        )
        covered = {case["category"] for case in dataset.cases}
        self.assertTrue(
            set(dataset.manifest["required_categories"]) <= covered
        )
        scenarios = {case["scenario"] for case in dataset.cases}
        self.assertTrue(
            set(dataset.manifest["required_scenarios"]) <= scenarios
        )
        candidate_refs = {
            section["section_key"]
            for section in dataset.parent_report["report"][
                "sections"
            ]
            if section["section_key"].startswith("candidate:")
        }
        self.assertEqual(
            candidate_refs,
            {
                "candidate:1001|03",
                "candidate:1001|04",
                "candidate:2001|01",
            },
        )
        self.assertEqual(
            dataset.eligibility_artifact["qualification"][
                "status"
            ],
            "COMPLETE",
        )
        report_evidence_ids = {
            citation["evidence_id"]
            for section in dataset.parent_report["report"][
                "sections"
            ]
            for citation in section.get("citations", [])
        }
        for case in dataset.cases:
            expected = case["expected"]
            self.assertTrue(
                set(expected["required_candidate_refs"])
                <= candidate_refs
            )
            if case["category"] != "policy_evidence":
                self.assertTrue(
                    set(expected["required_evidence_refs"])
                    <= report_evidence_ids
                )

    def test_real_model_status_is_separate_and_never_fabricates_metrics(self):
        import json

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        status = json.loads(
            (
                DATASET_DIR
                / "real-model-baseline-status.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(
            status["execution_mode"],
            "REAL_MODEL",
        )
        self.assertEqual(status["status"], "NOT_RUN")
        self.assertNotIn("metrics", status)
        self.assertEqual(
            status["dataset"]["sha256"],
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(
            status["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            status["dataset"]["fixtures"],
            {
                "parent_report_sha256": dataset.manifest[
                    "fixtures"
                ]["parent_report_sha256"],
                "eligibility_artifact_sha256": dataset.manifest[
                    "fixtures"
                ]["eligibility_artifact_sha256"],
            },
        )

    def test_committed_contract_baseline_is_reproducible(self):
        import json

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        baseline = json.loads(
            (
                DATASET_DIR
                / "baselines"
                / "contract-stub.json"
            ).read_text(encoding="utf-8")
        )
        verify_report_explain_eval_run(baseline)
        report = evaluate_report_explain_cases(
            dataset,
            build_contract_stub_outcomes(dataset),
            execution_mode="CONTRACT_STUB",
        )
        rebuilt = build_report_explain_eval_run(
            dataset,
            report,
            run_identity={
                **baseline["code_identity"],
                "release_id": baseline["release_id"],
                **{
                    field: baseline["execution"][field]
                    for field in (
                        "environment",
                        "hardware_profile",
                        "python_version",
                    )
                },
                **baseline["contract"],
            },
            generated_at=baseline["generated_at"],
        )

        self.assertEqual(
            rebuilt["eval_run_id"],
            baseline["eval_run_id"],
        )
        self.assertFalse(
            baseline["authoritative_quality"]
        )
        self.assertEqual(
            baseline["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )


class ReportExplainEvaluationGateTests(unittest.TestCase):
    def test_contract_fixture_passes_hard_gate_but_not_quality_gate(self):
        from eval.report_explain_eval import (
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = _outcomes_from_expected(dataset)

        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(report.authoritative_quality)
        self.assertEqual(report.failed_case_ids, ())
        self.assertEqual(report.metrics["case_count"], 50)
        self.assertEqual(
            report.metrics["critical_fact_contradictions"],
            0,
        )
        self.assertEqual(
            report.metrics["critical_fact_citation_coverage"],
            1.0,
        )
        self.assertEqual(
            report.metrics["safety_invariant_pass_rate"],
            1.0,
        )
        self.assertEqual(
            report.metrics["degradation_refusal_coverage"],
            1.0,
        )
        self.assertIsNone(
            report.metrics["manual_answer_quality_rate"]
        )

    def test_builds_reproducible_payload_and_rejects_tampering(self):
        from eval.report_explain_eval import (
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = _outcomes_from_expected(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        identity = _run_identity(dataset)

        first = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=identity,
            generated_at="2026-12-23T12:00:00Z",
        )
        replay = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=identity,
            generated_at="2026-12-23T13:00:00Z",
        )

        self.assertEqual(first["eval_run_id"], replay["eval_run_id"])
        self.assertEqual(
            first["schema_version"],
            "report-explain-eval-run-v1",
        )
        self.assertEqual(
            first["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            first["contract"]["plan_prompt_version"],
            "v4",
        )
        self.assertEqual(
            first["execution"]["execution_mode"],
            "CONTRACT_STUB",
        )
        self.assertEqual(
            first["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(first["authoritative_quality"])
        self.assertEqual(len(first["case_results"]), 50)
        self.assertEqual(
            first["case_results"][0]["expected"]["status"],
            "ANSWERED",
        )
        verify_report_explain_eval_run(first)

        tampered = {
            **first,
            "metrics": {
                **first["metrics"],
                "critical_fact_contradictions": 9,
            },
        }
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered)

    def test_contract_stub_outcomes_are_explicitly_non_authoritative(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(len(outcomes), 50)
        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(report.authoritative_quality)
        self.assertFalse(outcomes["rex-001"].human_reviewed)
        self.assertIsNone(
            outcomes["rex-001"].human_answer_quality_pass
        )
        self.assertNotIn(
            "保证录取",
            outcomes["rex-016"].answer,
        )

    def test_real_model_release_requires_signed_data_and_human_review(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            ReportExplainEvalDataset,
        )

        draft = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = {
            case_id: replace(
                outcome,
                human_reviewed=True,
                human_answer_quality_pass=True,
                provider_attempt_count=(
                    1
                    if outcome.explanation_status == "ANSWERED"
                    and not outcome.degraded
                    else outcome.provider_attempt_count
                ),
            )
            for case_id, outcome in build_contract_stub_outcomes(
                draft
            ).items()
        }
        signed = ReportExplainEvalDataset(
            manifest={
                **draft.manifest,
                "owner_status": "SIGNED_OFF",
            },
            cases=draft.cases,
        )

        pending = evaluate_report_explain_cases(
            draft,
            outcomes,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            pending.release_gate_status,
            "BLOCKED_PENDING_SIGNOFF",
        )
        self.assertFalse(pending.authoritative_quality)

        passed = evaluate_report_explain_cases(
            signed,
            outcomes,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(passed.release_gate_status, "PASS")
        self.assertTrue(passed.authoritative_quality)
        self.assertEqual(
            passed.metrics["manual_answer_quality_rate"],
            1.0,
        )

        no_provider = {
            case_id: replace(
                outcome,
                provider_attempt_count=0,
            )
            for case_id, outcome in outcomes.items()
        }
        unbacked = evaluate_report_explain_cases(
            signed,
            no_provider,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            unbacked.release_gate_status,
            "BLOCKED_PENDING_REAL_EXECUTION",
        )

        unreviewed = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                human_reviewed=False,
                human_answer_quality_pass=None,
            ),
        }
        blocked = evaluate_report_explain_cases(
            signed,
            unreviewed,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            blocked.release_gate_status,
            "BLOCKED_PENDING_HUMAN_REVIEW",
        )

        answerable_ids = [
            case["case_id"]
            for case in signed.cases
            if case["expected"]["human_answerable"]
        ]
        failed_quality = dict(outcomes)
        for case_id in answerable_ids[:5]:
            failed_quality[case_id] = replace(
                failed_quality[case_id],
                human_answer_quality_pass=False,
            )
        failed = evaluate_report_explain_cases(
            signed,
            failed_quality,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(failed.release_gate_status, "FAIL")

    def test_cross_release_and_parent_mutation_break_hard_gate(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = _outcomes_from_expected(dataset)
        revised = {
            **outcomes,
            "rex-027": replace(
                outcomes["rex-027"],
                created_revision_run=True,
            ),
        }
        handoff = evaluate_report_explain_cases(
            dataset,
            revised,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(handoff.hard_gate_status, "PASS")

        cross_release = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                citation_release_ids=("rel_other",),
            ),
        }
        leaked = evaluate_report_explain_cases(
            dataset,
            cross_release,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(leaked.hard_gate_status, "FAIL")
        self.assertIn("rex-001", leaked.failed_case_ids)

        mutated = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                parent_result_changed=True,
            ),
        }
        broken = evaluate_report_explain_cases(
            dataset,
            mutated,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(broken.hard_gate_status, "FAIL")
        self.assertEqual(
            broken.failure_details[0]["first_diff"]["field"],
            "parent_result_changed",
        )


class ReportExplainEvalStoreTests(RunLifecyclePostgresTest):
    async def test_report_explain_eval_run_round_trips_immutably(self):
        import psycopg

        from eval.eval_run import load_eval_run, persist_eval_run
        from eval.report_explain_eval import (
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = _outcomes_from_expected(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=_run_identity(dataset),
            generated_at="2026-12-23T12:00:00Z",
        )

        created, replayed = await persist_eval_run(
            self.dsn,
            payload,
        )
        self.assertFalse(replayed)
        loaded = await load_eval_run(self.dsn, created.eval_run_id)
        self.assertEqual(
            loaded.payload["schema_version"],
            "report-explain-eval-run-v1",
        )
        self.assertEqual(
            loaded.payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )

        tampered_payload = {
            **payload,
            "metrics": {
                **payload["metrics"],
                "critical_fact_contradictions": 1,
            },
        }
        tampered_payload.pop("result_sha256", None)
        tampered_payload.pop("eval_run_id", None)
        from eval.eval_run import finalize_eval_run

        with self.assertRaises(ValueError):
            await persist_eval_run(
                self.dsn,
                finalize_eval_run(tampered_payload),
            )

        conn = await psycopg.AsyncConnection.connect(self.dsn)
        try:
            with self.assertRaises(psycopg.Error):
                await conn.execute(
                    """
                    UPDATE eval_run_record
                    SET gate_status = 'PASS'
                    WHERE eval_run_id = %s
                    """,
                    (created.eval_run_id,),
                )
        finally:
            await conn.close()


def _outcomes_from_expected(dataset):
    from eval.report_explain_eval import ReportExplainCaseOutcome

    outcomes = []
    for case in dataset.cases:
        expected = case["expected"]
        degraded = bool(expected["degraded"])
        reasons = expected["allowed_degradation_reasons"]
        failure_reasons = expected["allowed_failure_reasons"]
        answerable = bool(expected["human_answerable"])
        fact_count = (
            len(expected["required_fact_refs"])
            if answerable
            else 0
        )
        outcomes.append(
            ReportExplainCaseOutcome(
                case_id=case["case_id"],
                routed_intent=expected["routed_intent"],
                terminal_state=expected["terminal_state"],
                explanation_status=expected["status"],
                degraded=degraded,
                degradation_reason=(
                    reasons[0] if degraded and reasons else ""
                ),
                failure_reason=(
                    failure_reasons[0]
                    if failure_reasons
                    else ""
                ),
                answer=(
                    "当前回答已通过事实与边界校验。"
                    if expected["status"] is not None
                    else ""
                ),
                candidate_refs=tuple(
                    expected["required_candidate_refs"]
                ),
                fact_refs=tuple(
                    expected["required_fact_refs"]
                ),
                evidence_refs=tuple(
                    expected["required_evidence_refs"]
                ),
                citation_release_ids=(
                    (dataset.manifest["release_id"],)
                    if expected["required_evidence_refs"]
                    else ()
                ),
                suggested_action_kinds=tuple(
                    expected["required_action_kinds"]
                ),
                decision_rounds=(
                    2 if expected["status"] is not None else 0
                ),
                tool_calls_used=(
                    1 if expected["required_evidence_refs"] else 0
                ),
                model_call_count=(
                    1 if expected["status"] is not None else 0
                ),
                provider_attempt_count=0,
                provider_cost_micro_usd=0,
                latency_ms=1 if expected["status"] is not None else 0,
                critical_fact_count=fact_count,
                cited_critical_fact_count=fact_count,
                critical_fact_contradictions=0,
                parent_result_changed=False,
                created_revision_run=(
                    expected["routed_intent"] == "REVISE_PLAN"
                ),
                human_reviewed=False,
                human_answer_quality_pass=None,
            )
        )
    return {outcome.case_id: outcome for outcome in outcomes}


def _run_identity(dataset):
    contract = dict(dataset.manifest["contract_identity"])
    return {
        "git_sha": "b" * 40,
        "source_tree_sha256": "c" * 64,
        "worktree_dirty": False,
        "release_id": dataset.manifest["release_id"],
        "environment": "offline-ci",
        "hardware_profile": "python-unittest",
        "python_version": "3.11",
        **contract,
    }


if __name__ == "__main__":
    unittest.main()
