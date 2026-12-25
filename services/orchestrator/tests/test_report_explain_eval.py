"""报告解释评测集、门禁与不可变 EvalRun。"""
from __future__ import annotations

from pathlib import Path
import unittest

from run_lifecycle_support import RunLifecyclePostgresTest


REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_DATASET_ROOT = (
    REPO_ROOT
    / "data"
    / "golden"
)
DRAFT_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.1.0-draft"
)
DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.1.0"
)


class ReportExplainEvalDatasetTests(unittest.TestCase):
    def test_loads_signed_versioned_fifty_case_dataset(self):
        import hashlib

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.1.0",
        )
        self.assertEqual(dataset.manifest["case_count"], 50)
        self.assertEqual(len(dataset.cases), 50)
        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(dataset.manifest["owner"], "Francis")
        self.assertTrue(dataset.manifest["signed_off_at"])
        self.assertTrue(dataset.is_authoritative_quality)
        review_hash = hashlib.sha256(
            (
                DATASET_DIR / "review-questions-zh.md"
            ).read_bytes()
        ).hexdigest()
        self.assertEqual(
            dataset.manifest["review_sha256"],
            review_hash,
        )
        signoff_hash = hashlib.sha256(
            (
                DATASET_DIR / "signoff-record.md"
            ).read_bytes()
        ).hexdigest()
        self.assertEqual(
            dataset.manifest["signoff_record_sha256"],
            signoff_hash,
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

    def test_draft_version_is_preserved_as_pending_signoff(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        draft = load_report_explain_eval_dataset(
            DRAFT_DATASET_DIR
        )
        signed = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            draft.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.1.0-draft",
        )
        self.assertEqual(
            draft.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            draft.manifest["dataset_sha256"],
            signed.manifest["dataset_sha256"],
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
        self.assertEqual(
            status["dataset"]["owner_status"],
            "SIGNED_OFF",
        )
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
            report.metrics["critical_fact_count"],
            sum(
                len(case["expected"]["required_fact_refs"])
                for case in dataset.cases
            ),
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
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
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

        tampered_details = {
            **first,
            "failure_details": [
                {
                    "case_id": "rex-001",
                    "category": "ranking_evidence",
                    "criticality": "CRITICAL",
                    "first_diff": {"field": "fabricated"},
                }
            ],
        }
        tampered_details.pop("result_sha256", None)
        tampered_details.pop("eval_run_id", None)
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered_details)

        tampered_limits = {
            **first,
            "limitations": ["no limitations"],
        }
        tampered_limits.pop("result_sha256", None)
        tampered_limits.pop("eval_run_id", None)
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered_limits)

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
        )

        draft = load_report_explain_eval_dataset(
            DRAFT_DATASET_DIR
        )
        signed = load_report_explain_eval_dataset(DATASET_DIR)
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
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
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

    def test_outcome_parser_rejects_invalid_text_status_and_counts(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            parse_report_explain_outcome,
            report_explain_outcome_payload,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcome = build_contract_stub_outcomes(dataset)["rex-001"]
        base = report_explain_outcome_payload(outcome)

        for field, value in (
            ("answer", None),
            ("explanation_status", "UNKNOWN"),
            ("routed_intent", "DELETE"),
            (
                "cited_critical_fact_count",
                base["critical_fact_count"] + 1,
            ),
        ):
            with self.subTest(field=field):
                invalid = {**base, field: value}
                with self.assertRaises(ValueError):
                    parse_report_explain_outcome(invalid)


class ReportExplainEvalStoreTests(RunLifecyclePostgresTest):
    async def test_report_explain_eval_run_round_trips_immutably(self):
        import psycopg

        from eval.eval_run import load_eval_run, persist_eval_run
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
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
