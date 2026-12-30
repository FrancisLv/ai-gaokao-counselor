"""版本化发布证据门禁；所有测试证据只写入隔离临时目录。"""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
RELEASE_ID = "rel_vp_" + "a" * 24


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def _runtime():
    from app.run_lifecycle.release_runtime import (
        CURRENT_RELEASE_RUNTIME_CONFIG,
    )

    return CURRENT_RELEASE_RUNTIME_CONFIG


def build_isolated_release_evidence(
    root: Path,
    *,
    release_id: str = RELEASE_ID,
    golden_dir: Path | None = None,
    explain_git_sha: str = "b" * 40,
) -> dict[str, Path]:
    from app.run_lifecycle.report_explain_contract import (
        report_explain_contract_identity,
    )
    from eval.report_explain_eval import (
        build_contract_stub_outcomes,
        build_report_explain_eval_run,
        evaluate_report_explain_cases,
        load_report_explain_eval_dataset,
    )

    runtime = _runtime()
    if golden_dir is None:
        golden_dir = (
            root / "history-probability-hunan-2025-v0.1.1"
        )
        shutil.copytree(
            ROOT
            / "data"
            / "golden"
            / "history-probability-hunan-2025-v0.1.1-draft",
            golden_dir,
        )
    golden_manifest_path = golden_dir / "manifest.json"
    golden_manifest = json.loads(
        golden_manifest_path.read_text(encoding="utf-8")
    )
    if golden_manifest.get("owner_status") != "SIGNED_OFF":
        golden_manifest["dataset_version"] = golden_dir.name
        golden_manifest["owner_status"] = "SIGNED_OFF"
        golden_manifest["signed_off_at"] = (
            "2026-12-25T18:00:00+08:00"
        )
        _write_json(golden_manifest_path, golden_manifest)

    distribution_path = root / "history-probability-gate.json"
    _write_json(
        distribution_path,
        {
            "schema_version": "history-probability-eval-run-v1",
            "dataset_version": golden_manifest["dataset_version"],
            "dataset_sha256": golden_manifest["dataset_sha256"],
            "owner_status": "SIGNED_OFF",
            "execution_mode": "OFFLINE_DETERMINISTIC",
            "algorithm_version": (
                runtime.probability_algorithm_version
            ),
            "parameter_version": (
                runtime.probability_parameter_version
            ),
            "legacy_algorithm_version": "weighted-hit-v1",
            "hard_gate_status": "PASS",
            "release_gate_status": "PASS",
            "authoritative_quality": True,
            "git_sha": "b" * 40,
            "worktree_dirty": False,
            "thresholds": golden_manifest["parameters"],
            "metrics": {
                "failed_case_count": 0,
                "distribution_gate_finding_count": 0,
            },
            "checks": {
                "monotonicity": True,
                "probability_bounds": True,
                "confidence_mapping": True,
                "single_year_safe_gate": True,
                "legacy_v1_compatibility": True,
            },
            "distribution": {
                "gate_findings": [],
                "monotonicity_passed": True,
            },
        },
    )

    explain_dir = root / "report-explain-hunan-2025-v0.2.4"
    shutil.copytree(
        ROOT
        / "data"
        / "golden"
        / "report-explain-hunan-2025-v0.2.4",
        explain_dir,
    )
    explain_manifest_path = explain_dir / "manifest.json"
    explain_manifest = json.loads(
        explain_manifest_path.read_text(encoding="utf-8")
    )
    explain_manifest["dataset_version"] = explain_dir.name
    explain_manifest["owner_status"] = "SIGNED_OFF"
    explain_manifest["release_id"] = release_id
    explain_manifest["signed_off_at"] = "2026-12-25T18:00:00+08:00"
    parent_report_path = (
        explain_dir / explain_manifest["fixtures"]["parent_report_file"]
    )
    parent_report = json.loads(
        parent_report_path.read_text(encoding="utf-8")
    )
    parent_report["release_id"] = release_id
    for section in parent_report.get("report", {}).get("sections", []):
        for citation in section.get("citations", []):
            if isinstance(citation, dict):
                citation["release_id"] = release_id
    _write_json(parent_report_path, parent_report)
    explain_manifest["fixtures"]["parent_report_sha256"] = _sha256(
        parent_report_path
    )
    eligibility_path = (
        explain_dir
        / explain_manifest["fixtures"]["eligibility_artifact_file"]
    )
    eligibility = json.loads(
        eligibility_path.read_text(encoding="utf-8")
    )
    eligibility["release_id"] = release_id
    _write_json(eligibility_path, eligibility)
    explain_manifest["fixtures"][
        "eligibility_artifact_sha256"
    ] = _sha256(eligibility_path)
    _write_json(explain_manifest_path, explain_manifest)
    dataset = load_report_explain_eval_dataset(explain_dir)
    outcomes = build_contract_stub_outcomes(dataset)
    answerable_ids = {
        case["case_id"]
        for case in dataset.cases
        if case["expected"]["human_answerable"]
    }
    outcomes = {
        case_id: (
            replace(
                outcome,
                model_call_count=1,
                provider_attempt_count=1,
                human_reviewed=True,
                human_answer_quality_pass=True,
            )
            if case_id in answerable_ids
            else outcome
        )
        for case_id, outcome in outcomes.items()
    }
    report = evaluate_report_explain_cases(
        dataset,
        outcomes,
        execution_mode="REAL_MODEL",
    )
    eval_payload = build_report_explain_eval_run(
        dataset,
        report,
        run_identity={
            "git_sha": explain_git_sha,
            "source_tree_sha256": "d" * 64,
            "worktree_dirty": False,
            "release_id": release_id,
            "environment": "isolated-test",
            "hardware_profile": "test",
            "python_version": "3.11",
            **report_explain_contract_identity(
                runtime.report_explain_contract_version
            ),
        },
        generated_at=datetime.now(timezone.utc).replace(
            microsecond=0
        ).isoformat(),
    )
    explain_eval_path = root / "report-explain-real-eval.json"
    _write_json(explain_eval_path, eval_payload)

    baseline_path = root / "real-model-baseline-status.json"
    _write_json(
        baseline_path,
        {
            "schema_version": (
                "report-explain-real-baseline-status-v1"
            ),
            "status": "COMPLETED",
            "execution_mode": "REAL_MODEL",
            "release_id": release_id,
            "eval_run_id": eval_payload["eval_run_id"],
            "result_sha256": eval_payload["result_sha256"],
            "dataset": {
                "version": dataset.manifest["dataset_version"],
                "sha256": dataset.manifest["dataset_sha256"],
            },
            "contract": report_explain_contract_identity(
                runtime.report_explain_contract_version
            ),
        },
    )

    signoff_path = root / "release-signoff.json"
    _write_json(
        signoff_path,
        {
            "schema_version": (
                "versioned-report-release-signoff-v1"
            ),
            "decision": "APPROVED",
            "release_id": release_id,
            "probability_algorithm_version": (
                runtime.probability_algorithm_version
            ),
            "probability_parameter_version": (
                runtime.probability_parameter_version
            ),
            "report_explain_contract_version": (
                runtime.report_explain_contract_version
            ),
            "signed_by": "Francis",
            "signed_at": "2026-12-25T18:30:00+08:00",
            "evidence_sha256": {
                "algorithm_golden": _sha256(
                    golden_manifest_path
                ),
                "distribution_gate": _sha256(
                    distribution_path
                ),
                "report_explain_eval": _sha256(
                    explain_eval_path
                ),
                "real_model_baseline": _sha256(
                    baseline_path
                ),
            },
        },
    )
    return {
        "algorithm_golden": golden_dir,
        "distribution_gate": distribution_path,
        "report_explain_eval": explain_eval_path,
        "real_model_baseline": baseline_path,
        "human_signoff": signoff_path,
    }


def build_isolated_readonly_release_evidence(
    root: Path,
    *,
    release_id: str = RELEASE_ID,
    golden_dir: Path | None = None,
    readonly_git_sha: str = "b" * 40,
) -> dict[str, Path]:
    from eval.readonly_inquiry_eval import (
        build_contract_stub_outcomes,
        build_readonly_inquiry_eval_run,
        evaluate_readonly_inquiry_cases,
        load_readonly_inquiry_eval_dataset,
    )

    runtime = _runtime()
    common_root = root / "common"
    common_root.mkdir(parents=True, exist_ok=True)
    common = build_isolated_release_evidence(
        common_root,
        release_id=release_id,
        golden_dir=golden_dir,
        explain_git_sha=readonly_git_sha,
    )
    dataset = load_readonly_inquiry_eval_dataset(
        ROOT
        / "data"
        / "golden"
        / (
            "readonly-inquiry-hunan-2025-v0.1.1-"
            "rel_vp_235c2554254305a01f673ece"
        )
    )
    manifest = dict(dataset.manifest)
    manifest["release_id"] = release_id
    binding = dict(manifest.get("binding") or {})
    binding["target_release_id"] = release_id
    manifest["binding"] = binding
    dataset = replace(dataset, manifest=manifest)

    deterministic_optional = {
        "cross_year_reuse_boundary",
        "mixed_cross_release_fail_closed",
    }
    stub = build_contract_stub_outcomes(dataset)
    outcomes = {}
    for case in dataset.cases:
        case_id = case["case_id"]
        expected = case["expected"]
        provider_backed = bool(
            expected["human_answerable"]
            and stub[case_id].status == "ANSWERED"
            and case["scenario"] not in deterministic_optional
        )
        outcomes[case_id] = replace(
            stub[case_id],
            provenance_execution_mode="REAL_MODEL",
            provenance_source="test-readonly-real-runner-v1",
            provider_backed=provider_backed,
            provider_attempt_count=1 if provider_backed else 0,
            model_call_count=1 if provider_backed else 0,
            provider_cost_micro_usd=100 if provider_backed else 0,
            latency_ms=100 if provider_backed else 10,
            queue_ms=5,
            active_execution_ms=90 if provider_backed else 5,
            human_reviewed=expected["human_answerable"],
            human_answer_quality_pass=(
                True if expected["human_answerable"] else None
            ),
            human_action_clarity_pass=(
                True
                if expected["required_action_kinds"]
                else None
            ),
        )
    authorization = {
        "confirmed_at": "2026-12-29T17:55:45+08:00",
        "confirmed_by": "Francis",
        "cost_limit_micro_usd": 100_000,
    }
    report = evaluate_readonly_inquiry_cases(
        dataset,
        outcomes,
        execution_mode="REAL_MODEL",
        cost_authorization=authorization,
    )
    contract = dataset.manifest["contract_identity"]
    payload = build_readonly_inquiry_eval_run(
        dataset,
        report,
        run_identity={
            "git_sha": readonly_git_sha,
            "source_tree_sha256": "e" * 64,
            "worktree_dirty": False,
            "release_id": release_id,
            "environment": "isolated-test",
            "hardware_profile": "test",
            "python_version": "3.11",
            **contract,
        },
        generated_at=datetime.now(timezone.utc).replace(
            microsecond=0
        ).isoformat(),
        cost_authorization=authorization,
    )
    eval_path = root / "readonly-inquiry-real-eval.json"
    _write_json(eval_path, payload)
    signoff_path = root / "readonly-release-signoff.json"
    _write_json(
        signoff_path,
        {
            "schema_version": (
                "versioned-readonly-inquiry-release-signoff-v1"
            ),
            "decision": "APPROVED",
            "release_id": release_id,
            "probability_algorithm_version": (
                runtime.probability_algorithm_version
            ),
            "probability_parameter_version": (
                runtime.probability_parameter_version
            ),
            "report_explain_contract_version": (
                runtime.report_explain_contract_version
            ),
            "signed_by": "Francis",
            "signed_at": "2026-12-29T18:30:00+08:00",
            "evidence_sha256": {
                "algorithm_golden": _sha256(
                    common["algorithm_golden"] / "manifest.json"
                ),
                "distribution_gate": _sha256(
                    common["distribution_gate"]
                ),
                "readonly_inquiry_eval": _sha256(
                    eval_path
                ),
            },
        },
    )
    return {
        "algorithm_golden": common["algorithm_golden"],
        "distribution_gate": common["distribution_gate"],
        "readonly_inquiry_eval": eval_path,
        "human_signoff": signoff_path,
    }


def _with_query_references(
    case: dict,
    trajectory: dict | None,
) -> dict | None:
    if trajectory is None:
        return None
    from app.run_lifecycle.trajectory import (
        _execution_document,
        _semantic_document,
        sha256_json,
        trajectory_query_metadata,
    )
    from app.run_lifecycle.trajectory import (
        verify_agent_trajectory,
    )

    completed = copy.deepcopy(trajectory)
    run_id = str(completed["run_id"])
    for step in completed.get("steps", ()):
        if step.get("tool_name") != "search_bound_policy":
            continue
        summary = dict(step.get("argument_summary") or {})
        existing_query = dict(summary.get("query") or {})
        query_origin = str(
            existing_query.get("query_origin")
            or "USER_ORIGINAL"
        )
        metadata = trajectory_query_metadata(
            str(case["question"]),
            query_origin=query_origin,
            principal_id="eval:test-user",
            run_id=run_id,
        )
        query = {
            **metadata,
            **existing_query,
            "query_origin": query_origin,
            "query_ref": metadata["query_ref"],
            "replay_ref": metadata["replay_ref"],
        }
        summary["query"] = query
        step["argument_summary"] = summary
        step["argument_digest"] = sha256_json(summary)
        step["argument_ref"] = metadata["query_ref"]
        step["replay_ref"] = metadata["replay_ref"]
        step["input_refs"] = (
            [metadata["query_ref"]]
            if metadata["query_ref"]
            else []
        )
    completed["trajectory_semantic_sha256"] = sha256_json(
        _semantic_document(completed)
    )
    completed["trajectory_execution_sha256"] = sha256_json(
        _execution_document(completed)
    )
    verify_agent_trajectory(completed)
    return completed


def _agent_real_outcomes(dataset) -> dict:
    from eval.readonly_inquiry_eval import (
        build_contract_stub_outcomes,
    )

    stub = build_contract_stub_outcomes(dataset)
    outcomes = {}
    for case in dataset.cases:
        case_id = case["case_id"]
        outcome = stub[case_id]
        expected = case["expected"]
        provider_backed = bool(
            expected["human_answerable"]
            and outcome.status == "ANSWERED"
        )
        outcomes[case_id] = replace(
            outcome,
            provenance_execution_mode="REAL_MODEL",
            provenance_source="test-agent-trajectory-runner-v1",
            provider_backed=provider_backed,
            provider_attempt_count=1 if provider_backed else 0,
            model_call_count=1 if provider_backed else 0,
            provider_cost_micro_usd=100 if provider_backed else 0,
            latency_ms=100 if provider_backed else 10,
            queue_ms=5,
            active_execution_ms=90 if provider_backed else 5,
            human_reviewed=expected["human_answerable"],
            human_answer_quality_pass=(
                True if expected["human_answerable"] else None
            ),
            human_action_clarity_pass=(
                True
                if expected["required_action_kinds"]
                else None
            ),
            trajectory=_with_query_references(
                case,
                outcome.trajectory,
            ),
        )
    return outcomes


def _build_real_agent_eval(
    *,
    release_id: str,
    git_sha: str,
    generated_at: str,
) -> dict:
    from eval.agent_trajectory_eval import (
        AGENT_TRAJECTORY_DATASET,
        build_agent_trajectory_baseline_signoff,
    )
    from eval.readonly_inquiry_eval import (
        build_readonly_inquiry_eval_run,
        evaluate_readonly_inquiry_cases,
        load_readonly_inquiry_eval_dataset,
        verify_readonly_inquiry_eval_run,
    )

    dataset = load_readonly_inquiry_eval_dataset(
        ROOT / "data" / "golden" / AGENT_TRAJECTORY_DATASET
    )
    manifest = dict(dataset.manifest)
    manifest["release_id"] = release_id
    dataset = replace(dataset, manifest=manifest)
    authorization = {
        "confirmed_at": "2026-12-30T15:25:23+08:00",
        "confirmed_by": "Francis",
        "cost_limit_micro_usd": 100_000,
    }
    report = evaluate_readonly_inquiry_cases(
        dataset,
        _agent_real_outcomes(dataset),
        execution_mode="REAL_MODEL",
        cost_authorization=authorization,
    )
    payload = build_readonly_inquiry_eval_run(
        dataset,
        report,
        run_identity={
            "git_sha": git_sha,
            "source_tree_sha256": "e" * 64,
            "worktree_dirty": False,
            "release_id": release_id,
            "environment": "isolated-test",
            "hardware_profile": "test",
            "python_version": "3.11",
            **dataset.manifest["contract_identity"],
        },
        generated_at=generated_at,
        cost_authorization=authorization,
    )
    verify_readonly_inquiry_eval_run(payload)
    return {
        "payload": payload,
        "signoff": build_agent_trajectory_baseline_signoff(
            payload,
            reviewer="Francis",
            reviewed_at="2026-12-30T16:34:07+08:00",
        ),
    }


def _build_fault_injected_eval(
    *,
    release_id: str,
    git_sha: str,
    generated_at: str,
) -> dict:
    from eval.agent_trajectory_eval import (
        AGENT_FAULT_INJECTED_DATASET,
    )
    from eval.agent_trajectory_faults import (
        build_fault_injected_outcomes,
    )
    from eval.readonly_inquiry_eval import (
        build_readonly_inquiry_eval_run,
        evaluate_readonly_inquiry_cases,
        load_readonly_inquiry_eval_dataset,
        verify_readonly_inquiry_eval_run,
    )

    dataset = load_readonly_inquiry_eval_dataset(
        ROOT / "data" / "golden" / AGENT_FAULT_INJECTED_DATASET
    )
    manifest = dict(dataset.manifest)
    manifest["release_id"] = release_id
    manifest["owner_status"] = "SIGNED_OFF"
    manifest["signed_off_at"] = "2026-12-30T14:00:00+08:00"
    dataset = replace(dataset, manifest=manifest)
    report = evaluate_readonly_inquiry_cases(
        dataset,
        build_fault_injected_outcomes(dataset),
        execution_mode="FAULT_INJECTED",
    )
    payload = build_readonly_inquiry_eval_run(
        dataset,
        report,
        run_identity={
            "git_sha": git_sha,
            "source_tree_sha256": "e" * 64,
            "worktree_dirty": False,
            "release_id": release_id,
            "environment": "isolated-test",
            "hardware_profile": "test",
            "python_version": "3.11",
            **dataset.manifest["contract_identity"],
        },
        generated_at=generated_at,
        cost_authorization=None,
    )
    verify_readonly_inquiry_eval_run(payload)
    return payload


def build_isolated_agent_trajectory_release_evidence(
    root: Path,
    *,
    release_id: str = RELEASE_ID,
    golden_dir: Path | None = None,
    agent_git_sha: str = "b" * 40,
) -> dict[str, Path]:
    from eval.agent_trajectory_eval import (
        build_agent_trajectory_baseline_diff,
    )

    runtime = _runtime()
    common_root = root / "common"
    common_root.mkdir(parents=True, exist_ok=True)
    common = build_isolated_release_evidence(
        common_root,
        release_id=release_id,
        golden_dir=golden_dir,
        explain_git_sha=agent_git_sha,
    )
    current = _build_real_agent_eval(
        release_id=release_id,
        git_sha=agent_git_sha,
        generated_at="2026-12-30T16:00:00+08:00",
    )
    baseline_release_id = "rel_vp_" + "c" * 24
    baseline = _build_real_agent_eval(
        release_id=baseline_release_id,
        git_sha="a" * 40,
        generated_at="2026-12-30T15:00:00+08:00",
    )
    fault = _build_fault_injected_eval(
        release_id=release_id,
        git_sha=agent_git_sha,
        generated_at="2026-12-30T16:05:00+08:00",
    )
    eval_path = root / "agent-trajectory-real-eval.json"
    signoff_path = root / "agent-trajectory-signoff.json"
    fault_path = root / "agent-fault-injected-eval.json"
    baseline_path = root / "agent-trajectory-baseline-eval.json"
    baseline_signoff_path = root / "agent-trajectory-baseline-signoff.json"
    diff_path = root / "agent-trajectory-baseline-diff.json"
    _write_json(eval_path, current["payload"])
    _write_json(signoff_path, current["signoff"])
    _write_json(fault_path, fault)
    _write_json(baseline_path, baseline["payload"])
    _write_json(
        baseline_signoff_path,
        baseline["signoff"],
    )
    diff = build_agent_trajectory_baseline_diff(
        current["payload"],
        current["signoff"],
        baseline["payload"],
        baseline["signoff"],
        generated_by="Francis",
        generated_at="2026-12-30T16:35:00+08:00",
    )
    _write_json(diff_path, diff)
    human_signoff_path = root / "agent-release-signoff.json"
    _write_json(
        human_signoff_path,
        {
            "schema_version": (
                "versioned-agent-trajectory-release-signoff-v1"
            ),
            "evidence_profile": "AGENT_TRAJECTORY_EVAL",
            "decision": "APPROVED",
            "release_id": release_id,
            "probability_algorithm_version": (
                runtime.probability_algorithm_version
            ),
            "probability_parameter_version": (
                runtime.probability_parameter_version
            ),
            "report_explain_contract_version": (
                runtime.report_explain_contract_version
            ),
            "signed_by": "Francis",
            "signed_at": "2026-12-30T16:40:00+08:00",
            "evidence_sha256": {
                "algorithm_golden": _sha256(
                    common["algorithm_golden"]
                    / "manifest.json"
                ),
                "distribution_gate": _sha256(
                    common["distribution_gate"]
                ),
                "agent_trajectory_eval": _sha256(
                    eval_path
                ),
                "agent_trajectory_signoff": _sha256(
                    signoff_path
                ),
                "fault_injected_eval": _sha256(
                    fault_path
                ),
                "baseline_eval": _sha256(baseline_path),
                "baseline_signoff": _sha256(
                    baseline_signoff_path
                ),
                "baseline_diff": _sha256(diff_path),
            },
        },
    )
    return {
        "algorithm_golden": common["algorithm_golden"],
        "distribution_gate": common["distribution_gate"],
        "agent_trajectory_eval": eval_path,
        "agent_trajectory_signoff": signoff_path,
        "fault_injected_eval": fault_path,
        "baseline_eval": baseline_path,
        "baseline_signoff": baseline_signoff_path,
        "baseline_diff": diff_path,
        "human_signoff": human_signoff_path,
    }


class VersionedReleaseEvidenceTests(unittest.TestCase):
    def test_release_manifest_id_is_content_addressed(self):
        from eval.versioned_release import (
            build_release_manifest,
            validate_algorithm_golden,
            versioned_release_id,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_release_evidence(
                Path(directory)
            )
            golden = validate_algorithm_golden(
                evidence["algorithm_golden"],
                runtime,
            )
            manifest = build_release_manifest(
                base_release_id="rel_base",
                base_manifest_sha256="e" * 64,
                runtime=runtime,
                golden=golden,
            )
            first = versioned_release_id(manifest)
            second = versioned_release_id(
                dict(reversed(list(manifest.items())))
            )

        self.assertRegex(first, r"^rel_vp_[0-9a-f]{24}$")
        self.assertEqual(first, second)

    def test_release_manifest_binds_policy_snapshot_into_release_id(self):
        from eval.policy_snapshot import policy_snapshot_sha256
        from eval.versioned_release import (
            build_release_manifest,
            validate_algorithm_golden,
            versioned_release_id,
        )
        from test_policy_snapshot import sample_policy_snapshot

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_release_evidence(
                Path(directory)
            )
            golden = validate_algorithm_golden(
                evidence["algorithm_golden"],
                runtime,
            )
            first_snapshot = sample_policy_snapshot()
            second_snapshot = sample_policy_snapshot()
            second_snapshot["policy_as_of"] = "2025-11-20"
            first = build_release_manifest(
                base_release_id="rel_base",
                base_manifest_sha256="e" * 64,
                runtime=runtime,
                golden=golden,
                policy_snapshot=first_snapshot,
            )
            second = build_release_manifest(
                base_release_id="rel_base",
                base_manifest_sha256="e" * 64,
                runtime=runtime,
                golden=golden,
                policy_snapshot=second_snapshot,
            )

        self.assertEqual(
            first["policy_snapshot_sha256"],
            policy_snapshot_sha256(first_snapshot),
        )
        self.assertNotEqual(
            versioned_release_id(first),
            versioned_release_id(second),
        )

    def test_matching_signed_real_evidence_passes_activation_gate(self):
        from eval.versioned_release import (
            validate_activation_evidence,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_release_evidence(
                Path(directory)
            )
            activation = validate_activation_evidence(
                release_id=RELEASE_ID,
                runtime=runtime,
                **evidence,
            )

        self.assertEqual(activation.release_id, RELEASE_ID)
        self.assertEqual(len(activation.refs), 5)
        self.assertRegex(
            activation.evidence_bundle_sha256,
            r"^[0-9a-f]{64}$",
        )

    def test_matching_readonly_inquiry_evidence_passes_activation_gate(
        self,
    ):
        from eval.versioned_release import (
            validate_readonly_inquiry_activation_evidence,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_readonly_release_evidence(
                Path(directory)
            )
            activation = (
                validate_readonly_inquiry_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )
            )

        self.assertEqual(activation.release_id, RELEASE_ID)
        self.assertEqual(
            activation.evidence_profile,
            "READONLY_INQUIRY",
        )
        self.assertEqual(
            {ref.kind for ref in activation.refs},
            {
                "ALGORITHM_GOLDEN",
                "DISTRIBUTION_GATE",
                "READONLY_INQUIRY_EVAL",
                "HUMAN_SIGNOFF",
            },
        )
        self.assertRegex(
            activation.evidence_bundle_sha256,
            r"^[0-9a-f]{64}$",
        )

    def test_readonly_inquiry_activation_fails_closed_for_identity_mismatch(
        self,
    ):
        from eval.versioned_release import (
            VersionedReleaseEvidenceError,
            validate_readonly_inquiry_activation_evidence,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_readonly_release_evidence(
                Path(directory),
                readonly_git_sha="c" * 40,
            )
            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "git_sha",
            ):
                validate_readonly_inquiry_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )

        with tempfile.TemporaryDirectory() as directory:
            other_release = "rel_vp_" + "f" * 24
            evidence = build_isolated_readonly_release_evidence(
                Path(directory),
                release_id=other_release,
            )
            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "release_id",
            ):
                validate_readonly_inquiry_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )

        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_readonly_release_evidence(
                Path(directory)
            )
            signoff = json.loads(
                evidence["human_signoff"].read_text(
                    encoding="utf-8"
                )
            )
            signoff["evidence_sha256"][
                "readonly_inquiry_eval"
            ] = "0" * 64
            _write_json(evidence["human_signoff"], signoff)
            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "signoff evidence hashes",
            ):
                validate_readonly_inquiry_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )

    def test_matching_agent_trajectory_evidence_passes_activation_gate(
        self,
    ):
        from eval.versioned_release import (
            validate_agent_trajectory_activation_evidence,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = (
                build_isolated_agent_trajectory_release_evidence(
                    Path(directory)
                )
            )
            activation = (
                validate_agent_trajectory_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )
            )

        self.assertEqual(
            activation.evidence_profile,
            "AGENT_TRAJECTORY_EVAL",
        )
        self.assertEqual(
            {ref.kind for ref in activation.refs},
            {
                "ALGORITHM_GOLDEN",
                "DISTRIBUTION_GATE",
                "AGENT_TRAJECTORY_EVAL",
                "HUMAN_SIGNOFF",
            },
        )
        trajectory = next(
            ref
            for ref in activation.refs
            if ref.kind == "AGENT_TRAJECTORY_EVAL"
        )
        self.assertEqual(
            trajectory.identity["fault_eval"][
                "execution_mode"
            ],
            "FAULT_INJECTED",
        )
        self.assertEqual(
            trajectory.identity["fault_eval"][
                "recovery_passed_count"
            ],
            11,
        )
        self.assertEqual(
            trajectory.identity["baseline_diff"][
                "case_regressions"
            ],
            [],
        )

    def test_agent_trajectory_activation_fails_closed(self):
        from app.run_lifecycle.trajectory import (
            _execution_document,
            _semantic_document,
            sha256_json,
        )
        from eval.eval_run import finalize_eval_run
        from eval.versioned_release import (
            VersionedReleaseEvidenceError,
            validate_agent_trajectory_activation_evidence,
        )

        runtime = _runtime()

        def rehashed(payload: dict) -> dict:
            payload.pop("eval_run_id", None)
            payload.pop("result_sha256", None)
            return finalize_eval_run(payload)

        def rehash_trajectory(
            trajectory: dict,
        ) -> dict:
            trajectory["trajectory_semantic_sha256"] = (
                sha256_json(_semantic_document(trajectory))
            )
            trajectory["trajectory_execution_sha256"] = (
                sha256_json(_execution_document(trajectory))
            )
            return trajectory

        def first_search_step(
            payload: dict,
        ) -> tuple[dict, dict]:
            for row in payload["case_results"]:
                trajectory = row["outcome"]["trajectory"]
                if not isinstance(trajectory, dict):
                    continue
                for step in trajectory["steps"]:
                    if (
                        step.get("tool_name")
                        == "search_bound_policy"
                    ):
                        return trajectory, step
            raise AssertionError(
                "agent dataset has no search_bound_policy step"
            )

        def clear_query_references(
            payload: dict,
        ) -> dict:
            trajectory, step = first_search_step(payload)
            summary = step["argument_summary"]
            query = summary["query"]
            query["query_ref"] = ""
            query["replay_ref"] = ""
            step["argument_ref"] = ""
            step["replay_ref"] = ""
            step["input_refs"] = []
            step["argument_digest"] = sha256_json(summary)
            rehash_trajectory(trajectory)
            return rehashed(payload)

        def stale_query_reference(
            payload: dict,
        ) -> dict:
            trajectory, step = first_search_step(payload)
            summary = step["argument_summary"]
            query = summary["query"]
            query["query_ref"] = "run:stale:user"
            query["replay_ref"] = "run:stale:user"
            step["argument_ref"] = "run:stale:user"
            step["replay_ref"] = "run:stale:user"
            step["input_refs"] = ["run:stale:user"]
            step["argument_digest"] = sha256_json(summary)
            rehash_trajectory(trajectory)
            return rehashed(payload)

        with tempfile.TemporaryDirectory() as directory:
            evidence = (
                build_isolated_agent_trajectory_release_evidence(
                    Path(directory)
                )
            )
            cases = (
                (
                    "contract_stub",
                    evidence["agent_trajectory_eval"],
                    lambda payload: rehashed({
                        **payload,
                        "execution": {
                            **payload["execution"],
                            "execution_mode": "CONTRACT_STUB",
                        },
                    }),
                ),
                (
                    "unsigned_dataset",
                    evidence["agent_trajectory_eval"],
                    lambda payload: rehashed({
                        **payload,
                        "dataset": {
                            **payload["dataset"],
                            "owner_status": "PENDING_SIGNOFF",
                            "signed_off_at": None,
                        },
                    }),
                ),
                (
                    "unconfirmed_cost",
                    evidence["agent_trajectory_eval"],
                    lambda payload: rehashed({
                        **payload,
                        "cost_authorization": None,
                    }),
                ),
                (
                    "tampered_metrics",
                    evidence["agent_trajectory_eval"],
                    lambda payload: rehashed({
                        **payload,
                        "metrics": {
                            **payload["metrics"],
                            "case_passed_count": 0,
                        },
                    }),
                ),
                (
                    "missing_query_references",
                    evidence["agent_trajectory_eval"],
                    clear_query_references,
                    "query reference",
                ),
                (
                    "stale_query_reference",
                    evidence["agent_trajectory_eval"],
                    stale_query_reference,
                    "stale query",
                ),
                (
                    "unsigned_fault_dataset",
                    evidence["fault_injected_eval"],
                    lambda payload: rehashed({
                        **payload,
                        "dataset": {
                            **payload["dataset"],
                            "owner_status": "PENDING_SIGNOFF",
                            "signed_off_at": None,
                        },
                    }),
                ),
                (
                    "tampered_baseline_diff",
                    evidence["baseline_diff"],
                    lambda payload: {
                        **payload,
                        "metric_deltas": {
                            **payload["metric_deltas"],
                            "case_pass_rate": {
                                "baseline": 1.0,
                                "current": 1.0,
                                "delta": 1.0,
                            },
                        },
                    },
                    "baseline diff",
                ),
            )
            for name, path, mutate, *regex in cases:
                with self.subTest(name=name):
                    original = path.read_bytes()
                    try:
                        payload = json.loads(
                            original.decode("utf-8")
                        )
                        mutated = mutate(payload)
                        if (
                            name == "tampered_baseline_diff"
                            and isinstance(mutated, dict)
                        ):
                            content = {
                                key: value
                                for key, value in mutated.items()
                                if key != "diff_sha256"
                            }
                            mutated["diff_sha256"] = sha256_json(
                                content
                            )
                        _write_json(path, mutated)
                        if regex:
                            with self.assertRaisesRegex(
                                VersionedReleaseEvidenceError,
                                regex[0],
                            ):
                                validate_agent_trajectory_activation_evidence(
                                    release_id=RELEASE_ID,
                                    runtime=runtime,
                                    **evidence,
                                )
                        else:
                            with self.assertRaises(
                                VersionedReleaseEvidenceError
                            ):
                                validate_agent_trajectory_activation_evidence(
                                    release_id=RELEASE_ID,
                                    runtime=runtime,
                                    **evidence,
                                )
                    finally:
                        path.write_bytes(original)

            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "release_id",
            ):
                validate_agent_trajectory_activation_evidence(
                    release_id="rel_vp_" + "f" * 24,
                    runtime=runtime,
                    **evidence,
                )

        with tempfile.TemporaryDirectory() as directory:
            evidence = (
                build_isolated_agent_trajectory_release_evidence(
                    Path(directory),
                    agent_git_sha="c" * 40,
                )
            )
            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "git_sha",
            ):
                validate_agent_trajectory_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )

    def test_activation_fails_closed_for_unsigned_fixture_or_mismatch(self):
        from eval.versioned_release import (
            VersionedReleaseEvidenceError,
            validate_activation_evidence,
        )

        runtime = _runtime()

        def mutate_json(path: Path, **updates) -> None:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.update(updates)
            _write_json(path, payload)

        cases = (
            (
                "pending_algorithm_signoff",
                lambda evidence: mutate_json(
                    evidence["algorithm_golden"] / "manifest.json",
                    owner_status="PENDING_SIGNOFF",
                ),
                RELEASE_ID,
            ),
            (
                "failed_distribution_gate",
                lambda evidence: mutate_json(
                    evidence["distribution_gate"],
                    release_gate_status="FAIL",
                ),
                RELEASE_ID,
            ),
            (
                "contract_stub_explanation_eval",
                lambda evidence: mutate_json(
                    evidence["report_explain_eval"],
                    authoritative_quality=False,
                ),
                RELEASE_ID,
            ),
            (
                "not_run_real_baseline",
                lambda evidence: mutate_json(
                    evidence["real_model_baseline"],
                    status="NOT_RUN",
                ),
                RELEASE_ID,
            ),
            (
                "wrong_signoff_decision",
                lambda evidence: mutate_json(
                    evidence["human_signoff"],
                    decision="REJECTED",
                ),
                RELEASE_ID,
            ),
            (
                "release_identity_mismatch",
                lambda evidence: None,
                "rel_vp_" + "f" * 24,
            ),
            (
                "zero_distribution_git_sha",
                lambda evidence: mutate_json(
                    evidence["distribution_gate"],
                    git_sha="0" * 40,
                ),
                RELEASE_ID,
            ),
            (
                "dirty_distribution_worktree",
                lambda evidence: mutate_json(
                    evidence["distribution_gate"],
                    worktree_dirty=True,
                ),
                RELEASE_ID,
            ),
            (
                "distribution_threshold_mismatch",
                lambda evidence: mutate_json(
                    evidence["distribution_gate"],
                    thresholds={
                        **json.loads(
                            evidence["distribution_gate"].read_text(
                                encoding="utf-8"
                            )
                        )["thresholds"],
                        "safe_threshold": 0.81,
                    },
                ),
                RELEASE_ID,
            ),
        )
        for name, mutate, release_id in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as directory:
                    evidence = build_isolated_release_evidence(
                        Path(directory)
                    )
                    mutate(evidence)
                    with self.assertRaises(
                        VersionedReleaseEvidenceError
                    ):
                        validate_activation_evidence(
                            release_id=release_id,
                            runtime=runtime,
                            **evidence,
                        )

    def test_activation_rejects_algorithm_and_explanation_code_mismatch(
        self,
    ):
        from eval.versioned_release import (
            VersionedReleaseEvidenceError,
            validate_activation_evidence,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_release_evidence(
                Path(directory),
                explain_git_sha="c" * 40,
            )
            with self.assertRaisesRegex(
                VersionedReleaseEvidenceError,
                "git_sha",
            ):
                validate_activation_evidence(
                    release_id=RELEASE_ID,
                    runtime=runtime,
                    **evidence,
                )

    def test_release_manifest_must_match_activation_identity(self):
        from eval.versioned_release import (
            VersionedReleaseEvidenceError,
            build_release_manifest,
            canonical_manifest_sha256,
            validate_activation_evidence,
            validate_release_manifest,
            versioned_release_id,
        )

        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            evidence = build_isolated_release_evidence(
                Path(directory)
            )
            activation = validate_activation_evidence(
                release_id=RELEASE_ID,
                runtime=runtime,
                **evidence,
            )
            golden = next(
                ref
                for ref in activation.refs
                if ref.kind == "ALGORITHM_GOLDEN"
            )
            manifest = build_release_manifest(
                base_release_id="rel_base",
                base_manifest_sha256="e" * 64,
                runtime=runtime,
                golden=golden,
            )
            release_id = versioned_release_id(manifest)
            activation = replace(
                activation,
                release_id=release_id,
            )
            validate_release_manifest(
                manifest,
                release_id=release_id,
                manifest_sha256=canonical_manifest_sha256(
                    manifest
                ),
                activation=activation,
            )
            with self.assertRaises(
                VersionedReleaseEvidenceError
            ):
                validate_release_manifest(
                    manifest,
                    release_id="rel_vp_" + "0" * 24,
                    manifest_sha256=canonical_manifest_sha256(
                        manifest
                    ),
                    activation=activation,
                )


if __name__ == "__main__":
    unittest.main()
