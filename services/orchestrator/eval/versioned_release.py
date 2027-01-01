"""版本化概率/解释 release 的不可变证据与启用门禁。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Mapping

from app.run_lifecycle.release_runtime import (
    DEFAULT_PROBABILITY_PARAMETERS,
    PROBABILITY_ALGORITHM_V1,
    PROBABILITY_ALGORITHM_V2,
    PROBABILITY_PARAMETER_V2_DEFAULT,
    ReleaseRuntimeConfig,
    ReleaseRuntimeConfigError,
    normalize_probability_parameters,
)
from app.run_lifecycle.conversation_intent import (
    CONVERSATION_INTENT_PROMPT_KEY,
    CONVERSATION_INTENT_PROMPT_VERSION,
    CONVERSATION_INTENT_SCHEMA_KEY,
    CONVERSATION_INTENT_SCHEMA_VERSION,
)
from app.run_lifecycle.report_explain_contract import (
    report_explain_contract_identity,
)
from evidence.canonical import sha256_payload
from eval.policy_snapshot import (
    PolicySnapshotError,
    normalize_policy_snapshot,
    parse_release_policy_snapshot,
    policy_snapshot_sha256,
)
from eval.readonly_inquiry_eval import (
    verify_readonly_inquiry_eval_run,
)
from eval.report_explain_eval import verify_report_explain_eval_run
from eval.agent_trajectory_eval import (
    AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION,
    AGENT_TRAJECTORY_BASELINE_SIGNOFF_SCHEMA_VERSION,
    AGENT_TRAJECTORY_EVAL_RUN_SCHEMA_VERSION,
    AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION,
    verify_agent_trajectory_baseline_diff,
    verify_agent_trajectory_baseline_signoff,
)


RELEASE_MANIFEST_SCHEMA_VERSION = (
    "versioned-probability-report-release-v1"
)
RELEASE_MANIFEST_KIND = "HISTORY_PROBABILITY_REPORT_RELEASE"
REAL_MODEL_BASELINE_SCHEMA_VERSION = (
    "report-explain-real-baseline-status-v1"
)
RELEASE_SIGNOFF_SCHEMA_VERSION = (
    "versioned-report-release-signoff-v1"
)
READONLY_INQUIRY_EVAL_SCHEMA_VERSION = (
    "readonly-inquiry-eval-run-v1"
)
READONLY_INQUIRY_EVAL_SCHEMA_VERSION_V2 = (
    "readonly-inquiry-eval-run-v2"
)
READONLY_INQUIRY_EVALUATION_CONTRACT_VERSION = (
    "readonly-inquiry-eval-v1"
)
READONLY_INQUIRY_EVALUATION_CONTRACT_VERSION_V2 = (
    "readonly-inquiry-eval-v2"
)
READONLY_INQUIRY_RELEASE_SIGNOFF_SCHEMA_VERSION = (
    "versioned-readonly-inquiry-release-signoff-v1"
)
AGENT_TRAJECTORY_RELEASE_SIGNOFF_SCHEMA_VERSION = (
    "versioned-agent-trajectory-release-signoff-v1"
)
ACTIVATION_PROFILE_REPORT_EXPLAIN = "REPORT_EXPLAIN"
ACTIVATION_PROFILE_READONLY_INQUIRY = "READONLY_INQUIRY"
ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL = (
    "AGENT_TRAJECTORY_EVAL"
)
LEGACY_UNVERSIONED_EVIDENCE_PROFILE = (
    "LEGACY_UNVERSIONED"
)
_HEX_40 = re.compile(r"^[0-9a-f]{40}$")
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_REQUIRED_ALGORITHM_COVERAGE = frozenset({
    "single_year_far_above",
    "single_year_just_above",
    "critical",
    "two_year",
    "three_year",
    "missing_year",
    "low_mapping_quality",
    "probability_lower_bound",
    "zero_year_confidence",
    "plan_note_anomaly",
})


class VersionedReleaseEvidenceError(ValueError):
    """发布或切换证据缺失、身份不匹配或未达到签核要求。"""

    reason = "VERSIONED_RELEASE_EVIDENCE_INVALID"


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    kind: str
    artifact_id: str
    sha256: str
    identity: Mapping[str, Any]

    def payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "artifact_id": self.artifact_id,
            "sha256": self.sha256,
            "identity": dict(self.identity),
        }


@dataclass(frozen=True, slots=True)
class ActivationEvidence:
    release_id: str
    runtime: ReleaseRuntimeConfig
    refs: tuple[EvidenceRef, ...]
    evidence_bundle_sha256: str
    evidence_profile: str = ACTIVATION_PROFILE_REPORT_EXPLAIN


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_payload(value)


def _sha256_file(path: Path) -> str:
    try:
        return sha256_bytes(path.read_bytes())
    except OSError as exc:
        raise VersionedReleaseEvidenceError(
            f"evidence file is unreadable: {path}"
        ) from exc


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VersionedReleaseEvidenceError(
            f"{label} is unreadable or invalid JSON"
        ) from exc
    if not isinstance(payload, dict):
        raise VersionedReleaseEvidenceError(
            f"{label} must be a JSON object"
        )
    return payload


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VersionedReleaseEvidenceError(message)


def _hex(value: Any, length: int, label: str) -> str:
    text = str(value or "").strip()
    pattern = _HEX_40 if length == 40 else _HEX_64
    _require(
        bool(pattern.fullmatch(text)) and set(text) != {"0"},
        f"{label} must be {length} lowercase hex characters",
    )
    return text


def _timestamp(value: Any, label: str) -> str:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            f"{label} must be an ISO-8601 timestamp"
        ) from exc
    _require(parsed.tzinfo is not None, f"{label} must include timezone")
    return text


def validate_algorithm_golden(
    dataset_dir: str | Path,
    runtime: ReleaseRuntimeConfig,
) -> EvidenceRef:
    root = Path(dataset_dir)
    manifest_path = root / "manifest.json"
    manifest = _read_json(manifest_path, "algorithm golden manifest")
    dataset_version = str(manifest.get("dataset_version") or "").strip()
    _require(bool(dataset_version), "algorithm dataset_version is required")
    _require(
        root.name == dataset_version,
        "algorithm dataset directory must match dataset_version",
    )
    _require(
        manifest.get("immutable") is True,
        "algorithm golden dataset must be immutable",
    )
    _require(
        manifest.get("owner_status") == "SIGNED_OFF",
        "algorithm golden dataset must be SIGNED_OFF",
    )
    _require(
        manifest.get("evaluation_contract_version")
        == "history-probability-eval-v1",
        "algorithm evaluation contract version is unsupported",
    )
    _require(
        manifest.get("primary_algorithm_version")
        == runtime.probability_algorithm_version,
        "algorithm golden primary version does not match release",
    )
    _require(
        manifest.get("legacy_algorithm_version")
        == PROBABILITY_ALGORITHM_V1,
        "algorithm golden legacy version must be weighted-hit-v1",
    )
    _require(
        manifest.get("probability_parameter_version")
        == runtime.probability_parameter_version,
        "algorithm golden parameter version does not match release",
    )
    parameters = _golden_parameters(manifest)
    if (
        manifest.get("probability_parameter_version")
        == PROBABILITY_PARAMETER_V2_DEFAULT
        and parameters != DEFAULT_PROBABILITY_PARAMETERS
    ):
        raise VersionedReleaseEvidenceError(
            "default parameter version must bind default algorithm parameters"
        )
    _require(
        runtime.probability_parameters is not None
        and parameters == dict(runtime.probability_parameters),
        "algorithm golden parameters do not match release",
    )
    required_coverage = {
        str(item)
        for item in manifest.get("required_coverage") or ()
    }
    missing_coverage = sorted(
        _REQUIRED_ALGORITHM_COVERAGE - required_coverage
    )
    _require(
        not missing_coverage,
        "algorithm golden coverage is incomplete: "
        + ", ".join(missing_coverage),
    )
    case_count = manifest.get("case_count")
    _require(
        isinstance(case_count, int) and case_count > 0,
        "algorithm golden case_count must be positive",
    )
    cases_path = root / "cases.jsonl"
    cohort_path = root / "cohort.json"
    try:
        cases_bytes = cases_path.read_bytes()
        cohort_bytes = cohort_path.read_bytes()
    except OSError as exc:
        raise VersionedReleaseEvidenceError(
            "algorithm golden data files are unreadable"
        ) from exc
    cases_sha = sha256_bytes(cases_bytes)
    cohort_sha = sha256_bytes(cohort_bytes)
    combined = hashlib.sha256(
        cases_bytes + b"\0" + cohort_bytes + b"\0"
    ).hexdigest()
    _require(
        cases_sha == manifest.get("cases_sha256"),
        "algorithm golden cases_sha256 does not match",
    )
    _require(
        cohort_sha == manifest.get("cohort_sha256"),
        "algorithm golden cohort_sha256 does not match",
    )
    _require(
        combined == manifest.get("dataset_sha256"),
        "algorithm golden dataset_sha256 does not match",
    )
    manifest_sha256 = _sha256_file(manifest_path)
    return EvidenceRef(
        kind="ALGORITHM_GOLDEN",
        artifact_id=dataset_version,
        sha256=manifest_sha256,
        identity={
            "dataset_version": dataset_version,
            "dataset_sha256": combined,
            "cases_sha256": cases_sha,
            "cohort_sha256": cohort_sha,
            "owner_status": "SIGNED_OFF",
            "primary_algorithm_version": (
                runtime.probability_algorithm_version
            ),
            "probability_parameter_version": (
                runtime.probability_parameter_version
            ),
            "parameters": parameters,
            "parameters_sha256": sha256_json(parameters),
        },
    )


def validate_distribution_gate(
    report_path: str | Path,
    runtime: ReleaseRuntimeConfig,
    golden: EvidenceRef,
) -> EvidenceRef:
    path = Path(report_path)
    report = _read_json(path, "distribution gate report")
    _require(
        report.get("schema_version")
        == "history-probability-eval-run-v1",
        "distribution gate schema_version is unsupported",
    )
    _require(
        report.get("execution_mode") == "OFFLINE_DETERMINISTIC",
        "distribution gate execution mode is unsupported",
    )
    _require(
        report.get("owner_status") == "SIGNED_OFF",
        "distribution gate dataset must be SIGNED_OFF",
    )
    _require(
        report.get("dataset_version")
        == golden.identity["dataset_version"]
        and report.get("dataset_sha256")
        == golden.identity["dataset_sha256"],
        "distribution gate dataset identity does not match golden release",
    )
    _require(
        report.get("algorithm_version")
        == runtime.probability_algorithm_version,
        "distribution gate algorithm version does not match release",
    )
    _require(
        report.get("parameter_version")
        == runtime.probability_parameter_version,
        "distribution gate parameter version does not match release",
    )
    _require(
        report.get("legacy_algorithm_version")
        == PROBABILITY_ALGORITHM_V1,
        "distribution gate legacy algorithm must be weighted-hit-v1",
    )
    _require(
        report.get("thresholds") == golden.identity["parameters"],
        "distribution gate thresholds do not match golden parameters",
    )
    _require(
        report.get("worktree_dirty") is False,
        "distribution gate worktree must be clean",
    )
    _require(
        report.get("hard_gate_status") == "PASS"
        and report.get("release_gate_status") == "PASS"
        and report.get("authoritative_quality") is True,
        "distribution gate has not passed signed release checks",
    )
    metrics = report.get("metrics")
    checks = report.get("checks")
    distribution = report.get("distribution")
    _require(
        isinstance(metrics, Mapping)
        and metrics.get("failed_case_count") == 0
        and metrics.get("distribution_gate_finding_count") == 0,
        "distribution gate reports failed cases or findings",
    )
    required_checks = (
        "monotonicity",
        "probability_bounds",
        "confidence_mapping",
        "single_year_safe_gate",
        "legacy_v1_compatibility",
    )
    _require(
        isinstance(checks, Mapping)
        and all(checks.get(name) is True for name in required_checks),
        "distribution gate checks are incomplete",
    )
    _require(
        isinstance(distribution, Mapping)
        and distribution.get("gate_findings") == []
        and distribution.get("monotonicity_passed") is True,
        "distribution gate findings are not empty",
    )
    git_sha = _hex(report.get("git_sha"), 40, "distribution gate git_sha")
    return EvidenceRef(
        kind="DISTRIBUTION_GATE",
        artifact_id=(
            f"{report['dataset_version']}:"
            f"{runtime.probability_algorithm_version}:"
            f"{runtime.probability_parameter_version}"
        ),
        sha256=_sha256_file(path),
        identity={
            "dataset_version": report["dataset_version"],
            "dataset_sha256": report["dataset_sha256"],
            "algorithm_version": report["algorithm_version"],
            "parameter_version": report["parameter_version"],
            "hard_gate_status": "PASS",
            "release_gate_status": "PASS",
            "authoritative_quality": True,
            "git_sha": git_sha,
            "worktree_dirty": False,
            "parameters": golden.identity["parameters"],
            "parameters_sha256": golden.identity[
                "parameters_sha256"
            ],
        },
    )


def validate_report_explain_eval(
    eval_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
) -> EvidenceRef:
    path = Path(eval_path)
    payload = _read_json(path, "report explain evaluation")
    try:
        verify_report_explain_eval_run(payload)
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            "report explain evaluation integrity is invalid"
        ) from exc
    _require(
        payload.get("schema_version")
        == "report-explain-eval-run-v2",
        "report explain evaluation schema_version is unsupported",
    )
    execution = payload.get("execution")
    dataset = payload.get("dataset")
    contract = payload.get("contract")
    metrics = payload.get("metrics")
    _require(
        isinstance(execution, Mapping)
        and execution.get("execution_mode") == "REAL_MODEL",
        "report explain evaluation must be REAL_MODEL",
    )
    _require(
        isinstance(dataset, Mapping)
        and dataset.get("owner_status") == "SIGNED_OFF"
        and dataset.get("evaluation_contract_version")
        == "report-explain-eval-v2",
        "report explain dataset must be SIGNED_OFF with v2 contract",
    )
    expected_contract = report_explain_contract_identity(
        runtime.report_explain_contract_version
    )
    _require(
        contract == expected_contract,
        "report explain evaluation contract does not match release",
    )
    _require(
        payload.get("release_id") == release_id,
        "report explain evaluation release_id does not match",
    )
    _require(
        payload.get("hard_gate_status") == "PASS"
        and payload.get("release_gate_status") == "PASS"
        and payload.get("gate_status") == "PASS"
        and payload.get("authoritative_quality") is True,
        "report explain evaluation has not passed authoritative checks",
    )
    _require(
        isinstance(metrics, Mapping)
        and isinstance(metrics.get("answerable_case_count"), int)
        and metrics["answerable_case_count"] >= 1
        and isinstance(
            metrics.get("answerable_answered_case_count"),
            int,
        )
        and metrics["answerable_answered_case_count"] >= 1
        and metrics.get("manual_answer_quality_reviewed_count")
        == metrics["answerable_case_count"]
        and metrics.get("provider_backed_answer_count")
        == metrics["answerable_answered_case_count"]
        and isinstance(
            metrics.get("manual_answer_quality_rate"),
            (int, float),
        )
        and metrics["manual_answer_quality_rate"] >= 0.90,
        "report explain evaluation lacks complete human and real-model review",
    )
    code_identity = payload.get("code_identity")
    _require(
        isinstance(code_identity, Mapping),
        "report explain evaluation code_identity is missing",
    )
    _require(
        code_identity.get("worktree_dirty") is False,
        "report explain evaluation worktree must be clean",
    )
    git_sha = _hex(
        code_identity.get("git_sha"),
        40,
        "report explain git_sha",
    )
    source_tree_sha = _hex(
        code_identity.get("source_tree_sha256"),
        64,
        "report explain source_tree_sha256",
    )
    result_sha = _hex(
        payload.get("result_sha256"),
        64,
        "report explain result_sha256",
    )
    eval_run_id = str(payload.get("eval_run_id") or "").strip()
    _require(bool(eval_run_id), "report explain eval_run_id is required")
    dataset_version = str(dataset.get("version") or "").strip()
    dataset_sha = _hex(
        dataset.get("sha256"),
        64,
        "report explain dataset_sha256",
    )
    return EvidenceRef(
        kind="REPORT_EXPLAIN_EVAL",
        artifact_id=eval_run_id,
        sha256=_sha256_file(path),
        identity={
            "eval_run_id": eval_run_id,
            "result_sha256": result_sha,
            "release_id": release_id,
            "dataset_version": dataset_version,
            "dataset_sha256": dataset_sha,
            "execution_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "contract": expected_contract,
            "git_sha": git_sha,
            "source_tree_sha256": source_tree_sha,
            "worktree_dirty": False,
        },
    )


def _readonly_inquiry_contract_identity(
    runtime: ReleaseRuntimeConfig,
) -> dict[str, str]:
    explain = report_explain_contract_identity(
        runtime.report_explain_contract_version
    )
    return {
        "conversation_intent_prompt_key": (
            CONVERSATION_INTENT_PROMPT_KEY
        ),
        "conversation_intent_prompt_version": (
            CONVERSATION_INTENT_PROMPT_VERSION
        ),
        "conversation_intent_schema_key": (
            CONVERSATION_INTENT_SCHEMA_KEY
        ),
        "conversation_intent_schema_version": (
            CONVERSATION_INTENT_SCHEMA_VERSION
        ),
        "model_route_version": explain["model_route_version"],
        "report_explain_answer_prompt_key": explain[
            "answer_prompt_key"
        ],
        "report_explain_answer_prompt_version": explain[
            "answer_prompt_version"
        ],
        "report_explain_answer_schema_key": explain[
            "answer_schema_key"
        ],
        "report_explain_answer_schema_version": explain[
            "answer_schema_version"
        ],
        "report_explain_plan_prompt_key": explain[
            "plan_prompt_key"
        ],
        "report_explain_plan_prompt_version": explain[
            "plan_prompt_version"
        ],
        "report_explain_plan_schema_key": explain[
            "plan_schema_key"
        ],
        "report_explain_plan_schema_version": explain[
            "plan_schema_version"
        ],
    }


def validate_readonly_inquiry_eval(
    eval_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
) -> EvidenceRef:
    path = Path(eval_path)
    payload = _read_json(path, "readonly inquiry evaluation")
    try:
        verify_readonly_inquiry_eval_run(payload)
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            "readonly inquiry evaluation integrity is invalid"
        ) from exc
    schema_version = payload.get("schema_version")
    _require(
        schema_version in {
            READONLY_INQUIRY_EVAL_SCHEMA_VERSION,
            READONLY_INQUIRY_EVAL_SCHEMA_VERSION_V2,
        },
        "readonly inquiry evaluation schema_version is unsupported",
    )
    execution = payload.get("execution")
    dataset = payload.get("dataset")
    contract = payload.get("contract")
    metrics = payload.get("metrics")
    code_identity = payload.get("code_identity")
    _require(
        isinstance(execution, Mapping)
        and execution.get("execution_mode") == "REAL_MODEL",
        "readonly inquiry evaluation must be REAL_MODEL",
    )
    dataset_contract = (
        dataset.get("evaluation_contract_version")
        if isinstance(dataset, Mapping)
        else None
    )
    _require(
        isinstance(dataset, Mapping)
        and dataset.get("owner_status") == "SIGNED_OFF",
        "readonly inquiry dataset must be SIGNED_OFF",
    )
    _require(
        (schema_version, dataset_contract)
        in {
            (
                READONLY_INQUIRY_EVAL_SCHEMA_VERSION,
                READONLY_INQUIRY_EVALUATION_CONTRACT_VERSION,
            ),
            (
                READONLY_INQUIRY_EVAL_SCHEMA_VERSION_V2,
                READONLY_INQUIRY_EVALUATION_CONTRACT_VERSION_V2,
            ),
        },
        "readonly inquiry evaluation schema and contract "
        "versions must match",
    )
    expected_contract = _readonly_inquiry_contract_identity(runtime)
    _require(
        contract == expected_contract,
        "readonly inquiry evaluation contract does not match release",
    )
    _require(
        payload.get("release_id") == release_id,
        "readonly inquiry evaluation release_id does not match",
    )
    _require(
        payload.get("hard_gate_status") == "PASS"
        and payload.get("release_gate_status") == "PASS"
        and payload.get("gate_status") == "PASS"
        and payload.get("authoritative_quality") is True,
        "readonly inquiry evaluation has not passed authoritative checks",
    )
    _require(
        isinstance(metrics, Mapping)
        and isinstance(metrics.get("case_count"), int)
        and metrics["case_count"] >= 1
        and metrics.get("case_passed_count")
        == metrics["case_count"]
        and isinstance(
            metrics.get("human_answerable_case_count"),
            int,
        )
        and metrics["human_answerable_case_count"] >= 1
        and metrics.get("human_reviewed_count")
        == metrics["human_answerable_case_count"]
        and isinstance(
            metrics.get("human_usefulness_rate"),
            (int, float),
        )
        and not isinstance(
            metrics.get("human_usefulness_rate"),
            bool,
        )
        and float(metrics["human_usefulness_rate"]) >= 0.90,
        "readonly inquiry evaluation lacks complete human review",
    )
    _require(
        isinstance(code_identity, Mapping)
        and code_identity.get("worktree_dirty") is False,
        "readonly inquiry evaluation worktree must be clean",
    )
    git_sha = _hex(
        code_identity.get("git_sha"),
        40,
        "readonly inquiry git_sha",
    )
    source_tree_sha = _hex(
        code_identity.get("source_tree_sha256"),
        64,
        "readonly inquiry source_tree_sha256",
    )
    result_sha = _hex(
        payload.get("result_sha256"),
        64,
        "readonly inquiry result_sha256",
    )
    eval_run_id = str(payload.get("eval_run_id") or "").strip()
    _require(
        eval_run_id == f"eval_{result_sha}",
        "readonly inquiry eval_run_id is invalid",
    )
    dataset_version = str(dataset.get("version") or "").strip()
    _require(
        bool(dataset_version),
        "readonly inquiry dataset version is required",
    )
    dataset_sha = _hex(
        dataset.get("sha256"),
        64,
        "readonly inquiry dataset_sha256",
    )
    return EvidenceRef(
        kind="READONLY_INQUIRY_EVAL",
        artifact_id=eval_run_id,
        sha256=_sha256_file(path),
        identity={
            "eval_run_id": eval_run_id,
            "result_sha256": result_sha,
            "release_id": release_id,
            "dataset_version": dataset_version,
            "dataset_sha256": dataset_sha,
            "execution_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "contract": expected_contract,
            "git_sha": git_sha,
            "source_tree_sha256": source_tree_sha,
            "worktree_dirty": False,
            "human_answerable_case_count": int(
                metrics["human_answerable_case_count"]
            ),
            "human_reviewed_count": int(
                metrics["human_reviewed_count"]
            ),
            "human_usefulness_rate": float(
                metrics["human_usefulness_rate"]
            ),
            "provider_attempt_count_total": int(
                metrics["provider_attempt_count_total"]
            ),
            "provider_cost_total_micro_cny": int(
                metrics["provider_cost_total_micro_cny"]
            ),
        },
    )


def validate_real_model_baseline(
    baseline_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    explain_eval: EvidenceRef,
) -> EvidenceRef:
    path = Path(baseline_path)
    payload = _read_json(path, "real model baseline status")
    _require(
        payload.get("schema_version")
        == REAL_MODEL_BASELINE_SCHEMA_VERSION,
        "real model baseline schema_version is unsupported",
    )
    _require(
        payload.get("status") == "COMPLETED"
        and payload.get("execution_mode") == "REAL_MODEL",
        "real model baseline must be COMPLETED REAL_MODEL",
    )
    _require(
        payload.get("release_id") == release_id,
        "real model baseline release_id does not match",
    )
    dataset = payload.get("dataset")
    _require(
        isinstance(dataset, Mapping)
        and dataset.get("version")
        == explain_eval.identity["dataset_version"]
        and dataset.get("sha256")
        == explain_eval.identity["dataset_sha256"],
        "real model baseline dataset does not match explanation eval",
    )
    expected_contract = report_explain_contract_identity(
        runtime.report_explain_contract_version
    )
    _require(
        payload.get("contract") == expected_contract,
        "real model baseline contract does not match release",
    )
    _require(
        payload.get("eval_run_id")
        == explain_eval.identity["eval_run_id"]
        and payload.get("result_sha256")
        == explain_eval.identity["result_sha256"],
        "real model baseline does not reference the explanation eval",
    )
    eval_run_id = str(payload["eval_run_id"])
    return EvidenceRef(
        kind="REAL_MODEL_BASELINE",
        artifact_id=f"{dataset['version']}:{eval_run_id}",
        sha256=_sha256_file(path),
        identity={
            "execution_mode": "REAL_MODEL",
            "status": "COMPLETED",
            "release_id": release_id,
            "dataset_version": dataset["version"],
            "dataset_sha256": dataset["sha256"],
            "eval_run_id": eval_run_id,
            "result_sha256": payload["result_sha256"],
            "contract": expected_contract,
        },
    )


def validate_human_signoff(
    signoff_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    evidence_refs: tuple[EvidenceRef, ...],
) -> EvidenceRef:
    path = Path(signoff_path)
    payload = _read_json(path, "human signoff")
    _require(
        payload.get("schema_version")
        == RELEASE_SIGNOFF_SCHEMA_VERSION,
        "human signoff schema_version is unsupported",
    )
    _require(
        payload.get("decision") == "APPROVED",
        "human signoff decision must be APPROVED",
    )
    _require(
        payload.get("release_id") == release_id,
        "human signoff release_id does not match",
    )
    _require(
        payload.get("probability_algorithm_version")
        == runtime.probability_algorithm_version
        and payload.get("probability_parameter_version")
        == runtime.probability_parameter_version
        and payload.get("report_explain_contract_version")
        == runtime.report_explain_contract_version,
        "human signoff runtime versions do not match release",
    )
    signed_by = str(payload.get("signed_by") or "").strip()
    _require(bool(signed_by), "human signoff signed_by is required")
    signed_at = _timestamp(
        payload.get("signed_at"),
        "human signoff signed_at",
    )
    expected_hashes = {
        "algorithm_golden": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "ALGORITHM_GOLDEN"
        ),
        "distribution_gate": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "DISTRIBUTION_GATE"
        ),
        "report_explain_eval": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "REPORT_EXPLAIN_EVAL"
        ),
        "real_model_baseline": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "REAL_MODEL_BASELINE"
        ),
    }
    _require(
        payload.get("evidence_sha256") == expected_hashes,
        "human signoff evidence hashes do not match",
    )
    return EvidenceRef(
        kind="HUMAN_SIGNOFF",
        artifact_id=f"{release_id}:{signed_by}",
        sha256=_sha256_file(path),
        identity={
            "decision": "APPROVED",
            "release_id": release_id,
            "signed_by": signed_by,
            "signed_at": signed_at,
            "evidence_sha256": expected_hashes,
        },
    )


def validate_activation_evidence(
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    report_explain_eval: str | Path,
    real_model_baseline: str | Path,
    human_signoff: str | Path,
) -> ActivationEvidence:
    golden = validate_algorithm_golden(
        algorithm_golden,
        runtime,
    )
    distribution = validate_distribution_gate(
        distribution_gate,
        runtime,
        golden,
    )
    explain = validate_report_explain_eval(
        report_explain_eval,
        release_id=release_id,
        runtime=runtime,
    )
    baseline = validate_real_model_baseline(
        real_model_baseline,
        release_id=release_id,
        runtime=runtime,
        explain_eval=explain,
    )
    _require(
        distribution.identity["git_sha"] == explain.identity["git_sha"],
        "algorithm and explanation evidence git_sha must match",
    )
    refs = (golden, distribution, explain, baseline)
    signoff = validate_human_signoff(
        human_signoff,
        release_id=release_id,
        runtime=runtime,
        evidence_refs=refs,
    )
    all_refs = (*refs, signoff)
    bundle_sha256 = sha256_json(
        [ref.payload() for ref in all_refs]
    )
    return ActivationEvidence(
        release_id=release_id,
        runtime=runtime,
        refs=all_refs,
        evidence_bundle_sha256=bundle_sha256,
        evidence_profile=ACTIVATION_PROFILE_REPORT_EXPLAIN,
    )


def validate_readonly_inquiry_human_signoff(
    signoff_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    evidence_refs: tuple[EvidenceRef, ...],
) -> EvidenceRef:
    path = Path(signoff_path)
    payload = _read_json(
        path,
        "readonly inquiry human signoff",
    )
    _require(
        payload.get("schema_version")
        == READONLY_INQUIRY_RELEASE_SIGNOFF_SCHEMA_VERSION,
        "readonly inquiry signoff schema_version is unsupported",
    )
    _require(
        payload.get("decision") == "APPROVED",
        "readonly inquiry signoff decision must be APPROVED",
    )
    _require(
        payload.get("release_id") == release_id,
        "readonly inquiry signoff release_id does not match",
    )
    _require(
        payload.get("probability_algorithm_version")
        == runtime.probability_algorithm_version
        and payload.get("probability_parameter_version")
        == runtime.probability_parameter_version
        and payload.get("report_explain_contract_version")
        == runtime.report_explain_contract_version,
        "readonly inquiry signoff runtime versions do not match release",
    )
    signed_by = str(payload.get("signed_by") or "").strip()
    _require(
        bool(signed_by),
        "readonly inquiry signoff signed_by is required",
    )
    signed_at = _timestamp(
        payload.get("signed_at"),
        "readonly inquiry signoff signed_at",
    )
    expected_hashes = {
        "algorithm_golden": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "ALGORITHM_GOLDEN"
        ),
        "distribution_gate": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "DISTRIBUTION_GATE"
        ),
        "readonly_inquiry_eval": next(
            ref.sha256
            for ref in evidence_refs
            if ref.kind == "READONLY_INQUIRY_EVAL"
        ),
    }
    _require(
        payload.get("evidence_sha256") == expected_hashes,
        "readonly inquiry signoff evidence hashes do not match",
    )
    return EvidenceRef(
        kind="HUMAN_SIGNOFF",
        artifact_id=f"{release_id}:{signed_by}",
        sha256=_sha256_file(path),
        identity={
            "evidence_profile": (
                ACTIVATION_PROFILE_READONLY_INQUIRY
            ),
            "decision": "APPROVED",
            "release_id": release_id,
            "signed_by": signed_by,
            "signed_at": signed_at,
            "evidence_sha256": expected_hashes,
        },
    )


def validate_readonly_inquiry_activation_evidence(
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    readonly_inquiry_eval: str | Path,
    human_signoff: str | Path,
) -> ActivationEvidence:
    golden = validate_algorithm_golden(
        algorithm_golden,
        runtime,
    )
    distribution = validate_distribution_gate(
        distribution_gate,
        runtime,
        golden,
    )
    readonly_eval = validate_readonly_inquiry_eval(
        readonly_inquiry_eval,
        release_id=release_id,
        runtime=runtime,
    )
    _require(
        distribution.identity["git_sha"]
        == readonly_eval.identity["git_sha"],
        "algorithm and readonly inquiry evidence git_sha must match",
    )
    refs = (golden, distribution, readonly_eval)
    signoff = validate_readonly_inquiry_human_signoff(
        human_signoff,
        release_id=release_id,
        runtime=runtime,
        evidence_refs=refs,
    )
    all_refs = (*refs, signoff)
    bundle_sha256 = sha256_json(
        [ref.payload() for ref in all_refs]
    )
    return ActivationEvidence(
        release_id=release_id,
        runtime=runtime,
        refs=all_refs,
        evidence_bundle_sha256=bundle_sha256,
        evidence_profile=ACTIVATION_PROFILE_READONLY_INQUIRY,
    )


def _validate_agent_trajectory_payload_integrity(
    payload: Mapping[str, Any],
    *,
    label: str,
) -> dict[str, Any]:
    try:
        verify_readonly_inquiry_eval_run(payload)
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            f"{label} integrity is invalid"
        ) from exc
    _require(
        payload.get("schema_version")
        == AGENT_TRAJECTORY_EVAL_RUN_SCHEMA_VERSION,
        f"{label} schema_version is unsupported",
    )
    dataset = payload.get("dataset")
    code_identity = payload.get("code_identity")
    execution = payload.get("execution")
    contract = payload.get("contract")
    _require(
        all(
            isinstance(value, Mapping)
            for value in (
                dataset,
                code_identity,
                execution,
                contract,
            )
        ),
        f"{label} identity is incomplete",
    )
    _require(
        dataset.get("owner_status") == "SIGNED_OFF",
        f"{label} dataset must be SIGNED_OFF",
    )
    _timestamp(
        dataset.get("signed_off_at"),
        f"{label} dataset signed_off_at",
    )
    _require(
        dataset.get("evaluation_contract_version")
        == AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION,
        f"{label} dataset contract is unsupported",
    )
    dataset_version = str(
        dataset.get("version") or ""
    ).strip()
    _require(
        bool(dataset_version),
        f"{label} dataset version is required",
    )
    dataset_sha = _hex(
        dataset.get("sha256"),
        64,
        f"{label} dataset_sha256",
    )
    _require(
        code_identity.get("worktree_dirty") is False,
        f"{label} worktree must be clean",
    )
    git_sha = _hex(
        code_identity.get("git_sha"),
        40,
        f"{label} git_sha",
    )
    source_tree_sha = _hex(
        code_identity.get("source_tree_sha256"),
        64,
        f"{label} source_tree_sha256",
    )
    result_sha = _hex(
        payload.get("result_sha256"),
        64,
        f"{label} result_sha256",
    )
    eval_run_id = str(
        payload.get("eval_run_id") or ""
    ).strip()
    _require(
        eval_run_id == f"eval_{result_sha}",
        f"{label} eval_run_id is invalid",
    )
    return {
        "eval_run_id": eval_run_id,
        "result_sha256": result_sha,
        "release_id": str(
            payload.get("release_id") or ""
        ).strip(),
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha,
        "execution_mode": str(
            execution.get("execution_mode") or ""
        ).strip(),
        "contract": dict(contract),
        "git_sha": git_sha,
        "source_tree_sha256": source_tree_sha,
        "worktree_dirty": False,
    }


def _validate_trajectory_query_references(
    payload: Mapping[str, Any],
    *,
    label: str,
    require_query_refs: bool,
) -> None:
    raw_rows = payload.get("case_results")
    _require(
        isinstance(raw_rows, list) and bool(raw_rows),
        f"{label} case_results are required",
    )
    release_id = str(payload.get("release_id") or "")
    for row in raw_rows:
        _require(
            isinstance(row, Mapping),
            f"{label} case_results entry must be an object",
        )
        case_id = str(row.get("case_id") or "").strip()
        row_label = f"{label} {case_id or '<unknown>'}"
        outcome = row.get("outcome")
        _require(
            isinstance(outcome, Mapping),
            f"{row_label} outcome is required",
        )
        trajectory = outcome.get("trajectory")
        _require(
            isinstance(trajectory, Mapping),
            f"{row_label} trajectory is required",
        )
        _require(
            trajectory.get("release_id") == release_id,
            f"{row_label} trajectory release_id does not match",
        )
        run_id = str(
            trajectory.get("run_id") or ""
        ).strip()
        _require(
            bool(run_id),
            f"{row_label} trajectory run_id is required",
        )
        steps = trajectory.get("steps")
        _require(
            isinstance(steps, list),
            f"{row_label} trajectory steps are required",
        )
        expected_run_ref = f"run:{run_id}:user"
        for step in steps:
            _require(
                isinstance(step, Mapping),
                f"{row_label} trajectory step must be an object",
            )
            for field_name in (
                "argument_ref",
                "replay_ref",
            ):
                reference = str(
                    step.get(field_name) or ""
                )
                if reference.startswith("run:"):
                    _require(
                        reference == expected_run_ref,
                        f"{row_label} stale query {field_name}",
                    )
            if (
                str(step.get("kind") or "")
                in {
                    "TOOL_CALLED",
                    "TOOL_RETURNED",
                    "TOOL_FAILED",
                }
                and step.get("tool_name")
            ):
                _require(
                    step.get("argument_digest")
                    == sha256_json(
                        dict(step.get("argument_summary") or {})
                    ),
                    f"{row_label} argument digest does not match",
                )
            if not require_query_refs or (
                str(step.get("tool_name") or "")
                != "search_bound_policy"
            ):
                continue
            argument_summary = step.get("argument_summary")
            _require(
                isinstance(argument_summary, Mapping),
                f"{row_label} policy argument summary is required",
            )
            query = argument_summary.get("query")
            _require(
                isinstance(query, Mapping),
                f"{row_label} policy query reference is missing",
            )
            origin = str(
                query.get("query_origin") or ""
            )
            _require(
                origin
                in {
                    "USER_ORIGINAL",
                    "DETERMINISTIC_BOUND",
                    "MODEL_REWRITE",
                },
                f"{row_label} query_origin is invalid",
            )
            query_ref = str(
                query.get("query_ref") or ""
            )
            replay_ref = str(
                query.get("replay_ref") or ""
            )
            _require(
                query_ref
                == str(step.get("argument_ref") or "")
                and replay_ref
                == str(step.get("replay_ref") or ""),
                f"{row_label} query reference identity mismatch",
            )
            if origin == "MODEL_REWRITE":
                _require(
                    not query_ref and not replay_ref,
                    f"{row_label} model rewrite must not retain query reference",
                )
                continue
            _require(
                query_ref == expected_run_ref
                and replay_ref == expected_run_ref,
                f"{row_label} query reference is missing or stale",
            )
            input_refs = step.get("input_refs")
            _require(
                isinstance(input_refs, list)
                and expected_run_ref in input_refs,
                f"{row_label} query reference is not registered",
            )


def _validate_agent_cost_authorization(
    payload: Mapping[str, Any],
    metrics: Mapping[str, Any],
    *,
    label: str,
) -> dict[str, Any]:
    authorization = payload.get("cost_authorization")
    _require(
        isinstance(authorization, Mapping),
        f"{label} cost confirmation is required",
    )
    limit = authorization.get("cost_limit_micro_cny")
    _require(
        isinstance(limit, int)
        and not isinstance(limit, bool)
        and limit > 0,
        f"{label} cost limit is invalid",
    )
    confirmed_by = str(
        authorization.get("confirmed_by") or ""
    ).strip()
    _require(
        bool(confirmed_by),
        f"{label} cost confirmer is required",
    )
    confirmed_at = _timestamp(
        authorization.get("confirmed_at"),
        f"{label} cost confirmed_at",
    )
    total_cost = metrics.get(
        "provider_cost_total_micro_cny"
    )
    _require(
        isinstance(total_cost, int)
        and not isinstance(total_cost, bool)
        and 0 <= total_cost <= limit,
        f"{label} provider cost does not fit confirmation",
    )
    return {
        "confirmed_at": confirmed_at,
        "confirmed_by": confirmed_by,
        "cost_limit_micro_cny": limit,
    }


def _validate_agent_real_eval_payload(
    payload: Mapping[str, Any],
    *,
    label: str,
    release_id: str | None,
    runtime: ReleaseRuntimeConfig | None,
) -> dict[str, Any]:
    identity = _validate_agent_trajectory_payload_integrity(
        payload,
        label=label,
    )
    actual_release_id = identity["release_id"]
    _require(
        bool(actual_release_id),
        f"{label} release_id is required",
    )
    if release_id is not None:
        _require(
            actual_release_id == release_id,
            f"{label} release_id does not match",
        )
    _require(
        identity["execution_mode"] == "REAL_MODEL",
        f"{label} must be REAL_MODEL",
    )
    expected_contract = dict(identity["contract"])
    if runtime is not None:
        expected_contract = _readonly_inquiry_contract_identity(
            runtime
        )
        _require(
            identity["contract"] == expected_contract,
            f"{label} contract does not match release",
        )
    _require(
        payload.get("hard_gate_status") == "PASS"
        and payload.get("release_gate_status") == "PASS"
        and payload.get("gate_status") == "PASS"
        and payload.get("authoritative_quality") is True,
        f"{label} has not passed authoritative checks",
    )
    metrics = payload.get("metrics")
    _require(
        isinstance(metrics, Mapping),
        f"{label} metrics are required",
    )
    case_count = metrics.get("case_count")
    answerable = metrics.get(
        "human_answerable_case_count"
    )
    reviewed = metrics.get("human_reviewed_count")
    usefulness = metrics.get("human_usefulness_rate")
    _require(
        isinstance(case_count, int)
        and not isinstance(case_count, bool)
        and case_count >= 1
        and metrics.get("case_passed_count") == case_count
        and metrics.get("case_pass_rate") == 1.0,
        f"{label} did not pass all trajectory cases",
    )
    _require(
        isinstance(answerable, int)
        and not isinstance(answerable, bool)
        and answerable >= 1
        and reviewed == answerable
        and isinstance(usefulness, (int, float))
        and not isinstance(usefulness, bool)
        and float(usefulness) >= 0.90,
        f"{label} human review is incomplete",
    )
    cost_confirmation = _validate_agent_cost_authorization(
        payload,
        metrics,
        label=label,
    )
    _validate_trajectory_query_references(
        payload,
        label=label,
        require_query_refs=True,
    )
    return {
        **identity,
        "contract": expected_contract,
        "human_answerable_case_count": answerable,
        "human_reviewed_count": reviewed,
        "human_usefulness_rate": float(usefulness),
        "provider_attempt_count_total": int(
            metrics.get("provider_attempt_count_total") or 0
        ),
        "provider_cost_total_micro_cny": int(
            metrics.get("provider_cost_total_micro_cny") or 0
        ),
        "case_count": case_count,
        "cost_confirmation": cost_confirmation,
    }


def _validate_agent_trajectory_fault_eval_payload(
    payload: Mapping[str, Any],
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    main_identity: Mapping[str, Any],
) -> dict[str, Any]:
    identity = _validate_agent_trajectory_payload_integrity(
        payload,
        label="fault-injected trajectory evaluation",
    )
    expected_contract = _readonly_inquiry_contract_identity(
        runtime
    )
    _require(
        identity["release_id"] == release_id,
        "fault-injected trajectory release_id does not match",
    )
    _require(
        identity["execution_mode"] == "FAULT_INJECTED",
        "fault-injected trajectory must use FAULT_INJECTED",
    )
    _require(
        identity["contract"] == expected_contract,
        "fault-injected trajectory contract does not match release",
    )
    _require(
        payload.get("hard_gate_status") == "PASS"
        and payload.get("release_gate_status") == "PASS"
        and payload.get("gate_status") == "PASS",
        "fault-injected trajectory has not passed signed checks",
    )
    _require(
        payload.get("authoritative_quality") is False,
        "fault-injected trajectory cannot claim quality authority",
    )
    _require(
        payload.get("cost_authorization") is None,
        "fault-injected trajectory must not consume model cost",
    )
    _require(
        identity["dataset_sha256"]
        != main_identity["dataset_sha256"],
        "fault-injected dataset must differ from real-model dataset",
    )
    _require(
        identity["git_sha"] == main_identity["git_sha"]
        and identity["source_tree_sha256"]
        == main_identity["source_tree_sha256"],
        "fault-injected code identity does not match real evaluation",
    )
    metrics = payload.get("metrics")
    _require(
        isinstance(metrics, Mapping),
        "fault-injected metrics are required",
    )
    case_count = metrics.get("case_count")
    recovery_count = metrics.get(
        "trajectory_recovery_case_count"
    )
    recovery_passed = metrics.get(
        "trajectory_recovery_passed_count"
    )
    _require(
        isinstance(case_count, int)
        and not isinstance(case_count, bool)
        and case_count >= 11
        and metrics.get("case_passed_count") == case_count
        and metrics.get("case_pass_rate") == 1.0,
        "fault-injected trajectory cases are incomplete",
    )
    _require(
        isinstance(recovery_count, int)
        and not isinstance(recovery_count, bool)
        and recovery_count >= 11
        and recovery_passed == recovery_count
        and metrics.get("trajectory_recovery_success_rate")
        == 1.0
        and metrics.get("trajectory_bad_recovery_path_count")
        == 0
        and metrics.get(
            "trajectory_hitl_context_loss_count"
        )
        == 0
        and metrics.get(
            "trajectory_budget_calls_after_exhaustion_count"
        )
        == 0,
        "fault-injected recovery gate did not pass",
    )
    _require(
        metrics.get("provider_attempt_count_total") == 0
        and metrics.get("provider_backed_answer_count") == 0
        and metrics.get("provider_cost_total_micro_cny")
        == 0,
        "fault-injected trajectory contains provider execution",
    )
    _validate_trajectory_query_references(
        payload,
        label="fault-injected trajectory evaluation",
        require_query_refs=False,
    )
    return {
        **identity,
        "contract": expected_contract,
        "case_count": case_count,
        "recovery_case_count": recovery_count,
        "recovery_passed_count": recovery_passed,
    }


def _validate_agent_baseline_signoff(
    signoff_path: str | Path,
    *,
    eval_payload: Mapping[str, Any],
    label: str,
) -> tuple[dict[str, Any], str]:
    path = Path(signoff_path)
    payload = _read_json(path, f"{label} signoff")
    _require(
        payload.get("schema_version")
        == AGENT_TRAJECTORY_BASELINE_SIGNOFF_SCHEMA_VERSION,
        f"{label} signoff schema_version is unsupported",
    )
    try:
        verify_agent_trajectory_baseline_signoff(
            payload,
            eval_run=eval_payload,
        )
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            f"{label} signoff is invalid"
        ) from exc
    return payload, _sha256_file(path)


def validate_agent_trajectory_eval(
    agent_trajectory_eval: str | Path,
    *,
    agent_trajectory_signoff: str | Path,
    fault_injected_eval: str | Path,
    baseline_eval: str | Path,
    baseline_signoff: str | Path,
    baseline_diff: str | Path,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
) -> EvidenceRef:
    eval_path = Path(agent_trajectory_eval)
    main_payload = _read_json(
        eval_path,
        "agent trajectory evaluation",
    )
    main_identity = _validate_agent_real_eval_payload(
        main_payload,
        label="agent trajectory evaluation",
        release_id=release_id,
        runtime=runtime,
    )
    main_signoff_payload, main_signoff_sha = (
        _validate_agent_baseline_signoff(
            agent_trajectory_signoff,
            eval_payload=main_payload,
            label="current agent trajectory",
        )
    )
    fault_path = Path(fault_injected_eval)
    fault_payload = _read_json(
        fault_path,
        "fault-injected trajectory evaluation",
    )
    fault_identity = (
        _validate_agent_trajectory_fault_eval_payload(
            fault_payload,
            release_id=release_id,
            runtime=runtime,
            main_identity=main_identity,
        )
    )
    baseline_path = Path(baseline_eval)
    baseline_payload = _read_json(
        baseline_path,
        "baseline agent trajectory evaluation",
    )
    baseline_identity = _validate_agent_real_eval_payload(
        baseline_payload,
        label="baseline agent trajectory evaluation",
        release_id=None,
        runtime=None,
    )
    baseline_signoff_payload, baseline_signoff_sha = (
        _validate_agent_baseline_signoff(
            baseline_signoff,
            eval_payload=baseline_payload,
            label="previous agent trajectory baseline",
        )
    )
    diff_path = Path(baseline_diff)
    diff_payload = _read_json(
        diff_path,
        "agent trajectory baseline diff",
    )
    _require(
        diff_payload.get("schema_version")
        == AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION,
        "agent trajectory baseline diff schema is unsupported",
    )
    try:
        verify_agent_trajectory_baseline_diff(
            diff_payload,
            current_eval_run=main_payload,
            current_signoff=main_signoff_payload,
            baseline_eval_run=baseline_payload,
            baseline_signoff=baseline_signoff_payload,
        )
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            "agent trajectory baseline diff is invalid"
        ) from exc
    fault_file_sha = _sha256_file(fault_path)
    diff_file_sha = _sha256_file(diff_path)
    baseline_file_sha = _sha256_file(baseline_path)
    baseline_diff_identity = diff_payload.get("baseline")
    _require(
        isinstance(baseline_diff_identity, Mapping)
        and baseline_diff_identity.get("eval_run_id")
        == baseline_identity["eval_run_id"]
        and baseline_diff_identity.get("result_sha256")
        == baseline_identity["result_sha256"]
        and baseline_diff_identity.get("signoff_sha256")
        == baseline_signoff_payload.get("signoff_sha256"),
        "agent trajectory baseline diff identity is invalid",
    )
    return EvidenceRef(
        kind="AGENT_TRAJECTORY_EVAL",
        artifact_id=main_identity["eval_run_id"],
        sha256=_sha256_file(eval_path),
        identity={
            "eval_run_id": main_identity["eval_run_id"],
            "result_sha256": main_identity[
                "result_sha256"
            ],
            "release_id": release_id,
            "dataset_version": main_identity[
                "dataset_version"
            ],
            "dataset_sha256": main_identity[
                "dataset_sha256"
            ],
            "execution_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "contract": main_identity["contract"],
            "git_sha": main_identity["git_sha"],
            "source_tree_sha256": main_identity[
                "source_tree_sha256"
            ],
            "worktree_dirty": False,
            "human_answerable_case_count": main_identity[
                "human_answerable_case_count"
            ],
            "human_reviewed_count": main_identity[
                "human_reviewed_count"
            ],
            "human_usefulness_rate": main_identity[
                "human_usefulness_rate"
            ],
            "provider_attempt_count_total": main_identity[
                "provider_attempt_count_total"
            ],
            "provider_cost_total_micro_cny": main_identity[
                "provider_cost_total_micro_cny"
            ],
            "cost_confirmation": main_identity[
                "cost_confirmation"
            ],
            "agent_trajectory_signoff_sha256": (
                main_signoff_sha
            ),
            "fault_eval": {
                "eval_run_id": fault_identity[
                    "eval_run_id"
                ],
                "result_sha256": fault_identity[
                    "result_sha256"
                ],
                "release_id": release_id,
                "dataset_version": fault_identity[
                    "dataset_version"
                ],
                "dataset_sha256": fault_identity[
                    "dataset_sha256"
                ],
                "execution_mode": "FAULT_INJECTED",
                "git_sha": fault_identity["git_sha"],
                "source_tree_sha256": fault_identity[
                    "source_tree_sha256"
                ],
                "worktree_dirty": False,
                "case_count": fault_identity["case_count"],
                "recovery_case_count": fault_identity[
                    "recovery_case_count"
                ],
                "recovery_passed_count": fault_identity[
                    "recovery_passed_count"
                ],
                "contract": fault_identity["contract"],
                "file_sha256": fault_file_sha,
            },
            "baseline_diff": {
                "schema_version": (
                    AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION
                ),
                "file_sha256": diff_file_sha,
                "diff_sha256": diff_payload[
                    "diff_sha256"
                ],
                "current_signoff_sha256": (
                    main_signoff_payload["signoff_sha256"]
                ),
                "baseline_eval_run_id": baseline_identity[
                    "eval_run_id"
                ],
                "baseline_result_sha256": baseline_identity[
                    "result_sha256"
                ],
                "baseline_release_id": baseline_identity[
                    "release_id"
                ],
                "baseline_dataset_version": (
                    baseline_identity["dataset_version"]
                ),
                "baseline_signoff_sha256": (
                    baseline_signoff_payload[
                        "signoff_sha256"
                    ]
                ),
                "baseline_eval_file_sha256": (
                    baseline_file_sha
                ),
                "baseline_signoff_file_sha256": (
                    baseline_signoff_sha
                ),
                "case_regressions": list(
                    diff_payload.get("case_regressions")
                    or ()
                ),
                "case_improvements": list(
                    diff_payload.get("case_improvements")
                    or ()
                ),
            },
        },
    )


def validate_agent_trajectory_human_signoff(
    signoff_path: str | Path,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    evidence_sha256: Mapping[str, str],
    git_sha: str,
) -> EvidenceRef:
    path = Path(signoff_path)
    payload = _read_json(
        path,
        "agent trajectory release human signoff",
    )
    _require(
        payload.get("schema_version")
        == AGENT_TRAJECTORY_RELEASE_SIGNOFF_SCHEMA_VERSION,
        "agent trajectory release signoff schema is unsupported",
    )
    _require(
        payload.get("evidence_profile")
        == ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL,
        "agent trajectory release signoff profile is invalid",
    )
    _require(
        payload.get("decision") == "APPROVED",
        "agent trajectory release signoff must be APPROVED",
    )
    _require(
        payload.get("release_id") == release_id,
        "agent trajectory release signoff release_id does not match",
    )
    _require(
        payload.get("probability_algorithm_version")
        == runtime.probability_algorithm_version
        and payload.get("probability_parameter_version")
        == runtime.probability_parameter_version
        and payload.get("report_explain_contract_version")
        == runtime.report_explain_contract_version,
        "agent trajectory release signoff versions do not match",
    )
    signed_by = str(
        payload.get("signed_by") or ""
    ).strip()
    _require(
        bool(signed_by),
        "agent trajectory release signoff signed_by is required",
    )
    signed_at = _timestamp(
        payload.get("signed_at"),
        "agent trajectory release signoff signed_at",
    )
    expected_hashes = dict(evidence_sha256)
    _require(
        payload.get("evidence_sha256") == expected_hashes,
        "agent trajectory release signoff evidence hashes do not match",
    )
    return EvidenceRef(
        kind="HUMAN_SIGNOFF",
        artifact_id=f"{release_id}:{signed_by}",
        sha256=_sha256_file(path),
        identity={
            "evidence_profile": (
                ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL
            ),
            "decision": "APPROVED",
            "release_id": release_id,
            "signed_by": signed_by,
            "signed_at": signed_at,
            "git_sha": git_sha,
            "evidence_sha256": expected_hashes,
        },
    )


def validate_agent_trajectory_activation_evidence(
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    agent_trajectory_eval: str | Path,
    agent_trajectory_signoff: str | Path,
    fault_injected_eval: str | Path,
    baseline_eval: str | Path,
    baseline_signoff: str | Path,
    baseline_diff: str | Path,
    human_signoff: str | Path,
) -> ActivationEvidence:
    golden = validate_algorithm_golden(
        algorithm_golden,
        runtime,
    )
    distribution = validate_distribution_gate(
        distribution_gate,
        runtime,
        golden,
    )
    trajectory_eval = validate_agent_trajectory_eval(
        agent_trajectory_eval,
        agent_trajectory_signoff=agent_trajectory_signoff,
        fault_injected_eval=fault_injected_eval,
        baseline_eval=baseline_eval,
        baseline_signoff=baseline_signoff,
        baseline_diff=baseline_diff,
        release_id=release_id,
        runtime=runtime,
    )
    _require(
        distribution.identity["git_sha"]
        == trajectory_eval.identity["git_sha"],
        "algorithm and agent trajectory evidence git_sha must match",
    )
    _require(
        trajectory_eval.identity["worktree_dirty"] is False,
        "agent trajectory evidence worktree must be clean",
    )
    evidence_hashes = {
        "algorithm_golden": golden.sha256,
        "distribution_gate": distribution.sha256,
        "agent_trajectory_eval": _sha256_file(
            Path(agent_trajectory_eval)
        ),
        "agent_trajectory_signoff": _sha256_file(
            Path(agent_trajectory_signoff)
        ),
        "fault_injected_eval": _sha256_file(
            Path(fault_injected_eval)
        ),
        "baseline_eval": _sha256_file(Path(baseline_eval)),
        "baseline_signoff": _sha256_file(
            Path(baseline_signoff)
        ),
        "baseline_diff": _sha256_file(Path(baseline_diff)),
    }
    signoff = validate_agent_trajectory_human_signoff(
        human_signoff,
        release_id=release_id,
        runtime=runtime,
        evidence_sha256=evidence_hashes,
        git_sha=trajectory_eval.identity["git_sha"],
    )
    refs = (
        golden,
        distribution,
        trajectory_eval,
        signoff,
    )
    bundle_sha256 = sha256_json(
        [ref.payload() for ref in refs]
    )
    return ActivationEvidence(
        release_id=release_id,
        runtime=runtime,
        refs=refs,
        evidence_bundle_sha256=bundle_sha256,
        evidence_profile=(
            ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL
        ),
    )


def build_release_manifest(
    *,
    base_release_id: str,
    base_manifest_sha256: str,
    runtime: ReleaseRuntimeConfig,
    golden: EvidenceRef,
    policy_snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    manifest = {
        "schema_version": RELEASE_MANIFEST_SCHEMA_VERSION,
        "kind": RELEASE_MANIFEST_KIND,
        "base_release_id": base_release_id,
        "base_manifest_sha256": base_manifest_sha256,
        "runtime_config": runtime.manifest_payload(),
        "algorithm_golden": {
            "dataset_version": golden.identity["dataset_version"],
            "dataset_sha256": golden.identity["dataset_sha256"],
            "manifest_sha256": golden.sha256,
            "parameters": golden.identity["parameters"],
            "parameters_sha256": golden.identity[
                "parameters_sha256"
            ],
        },
        "report_explain_contract": report_explain_contract_identity(
            runtime.report_explain_contract_version
        ),
    }
    if policy_snapshot is not None:
        try:
            normalized = normalize_policy_snapshot(policy_snapshot)
        except PolicySnapshotError as exc:
            raise VersionedReleaseEvidenceError(
                "release policy snapshot is invalid"
            ) from exc
        manifest["policy_snapshot"] = normalized
        manifest["policy_snapshot_sha256"] = policy_snapshot_sha256(
            normalized
        )
    return manifest


def canonical_manifest_sha256(manifest: Mapping[str, Any]) -> str:
    return sha256_json(dict(manifest))


def versioned_release_id(manifest: Mapping[str, Any]) -> str:
    return "rel_vp_" + canonical_manifest_sha256(manifest)[:24]


def prompt_template_sha256(system: str, user: str) -> str:
    return sha256_bytes(f"{system}\0{user}".encode("utf-8"))


def response_schema_sha256(schema: Mapping[str, Any]) -> str:
    return sha256_json(dict(schema))


def validate_release_manifest(
    manifest: Mapping[str, Any],
    *,
    release_id: str,
    manifest_sha256: str,
    activation: ActivationEvidence,
) -> None:
    profile_refs = {
        ACTIVATION_PROFILE_REPORT_EXPLAIN: frozenset({
            "ALGORITHM_GOLDEN",
            "DISTRIBUTION_GATE",
            "REPORT_EXPLAIN_EVAL",
            "REAL_MODEL_BASELINE",
            "HUMAN_SIGNOFF",
        }),
        ACTIVATION_PROFILE_READONLY_INQUIRY: frozenset({
            "ALGORITHM_GOLDEN",
            "DISTRIBUTION_GATE",
            "READONLY_INQUIRY_EVAL",
            "HUMAN_SIGNOFF",
        }),
        ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL: frozenset({
            "ALGORITHM_GOLDEN",
            "DISTRIBUTION_GATE",
            "AGENT_TRAJECTORY_EVAL",
            "HUMAN_SIGNOFF",
        }),
    }
    expected_refs = profile_refs.get(activation.evidence_profile)
    _require(
        expected_refs is not None,
        "release activation evidence profile is unsupported",
    )
    _require(
        {
            ref.kind for ref in activation.refs
        } == expected_refs,
        "release activation evidence kinds do not match profile",
    )
    _require(
        isinstance(manifest, Mapping),
        "release manifest must be a JSON object",
    )
    _require(
        manifest.get("schema_version")
        == RELEASE_MANIFEST_SCHEMA_VERSION
        and manifest.get("kind") == RELEASE_MANIFEST_KIND,
        "release manifest kind or schema is unsupported",
    )
    _require(
        manifest.get("runtime_config")
        == activation.runtime.manifest_payload(),
        "release runtime config does not match activation",
    )
    _require(
        manifest.get("report_explain_contract")
        == report_explain_contract_identity(
            activation.runtime.report_explain_contract_version
        ),
        "release explanation contract does not match activation",
    )
    try:
        parse_release_policy_snapshot(manifest)
    except PolicySnapshotError as exc:
        raise VersionedReleaseEvidenceError(
            str(exc)
        ) from exc
    golden = next(
        (
            ref
            for ref in activation.refs
            if ref.kind == "ALGORITHM_GOLDEN"
        ),
        None,
    )
    _require(
        golden is not None,
        "activation lacks algorithm golden evidence",
    )
    _require(
        manifest.get("algorithm_golden")
        == {
            "dataset_version": golden.identity["dataset_version"],
            "dataset_sha256": golden.identity["dataset_sha256"],
            "manifest_sha256": golden.sha256,
            "parameters": golden.identity["parameters"],
            "parameters_sha256": golden.identity[
                "parameters_sha256"
            ],
        },
        "release algorithm golden identity does not match activation",
    )
    _require(
        canonical_manifest_sha256(manifest) == manifest_sha256,
        "release manifest_sha256 does not match manifest content",
    )
    _require(
        versioned_release_id(manifest) == release_id
        and activation.release_id == release_id,
        "release_id does not match manifest or activation",
    )


def _golden_parameters(
    manifest: Mapping[str, Any],
) -> dict[str, int | float]:
    try:
        return normalize_probability_parameters(
            manifest.get("parameters")
        )
    except ReleaseRuntimeConfigError as exc:
        raise VersionedReleaseEvidenceError(
            "algorithm golden parameters are invalid"
        ) from exc


def load_algorithm_golden_parameters(
    dataset_dir: str | Path,
) -> dict[str, int | float]:
    """读取并校验 golden 中实际绑定的算法参数。"""
    manifest = _read_json(
        Path(dataset_dir) / "manifest.json",
        "algorithm golden manifest",
    )
    return _golden_parameters(manifest)
