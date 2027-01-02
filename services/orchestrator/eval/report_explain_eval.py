"""报告解释版本化问题集、评测门禁与不可变基线产物。"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, fields
from datetime import datetime
from collections.abc import Mapping, Sequence
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any
from uuid import UUID

from eval.currency_compat import legacy_usd_micro_to_cny_micro
from eval.eval_run import (
    eval_run_result_sha256,
    finalize_eval_run,
)
from eval.report_explain_policy_fixture import (
    PolicyEvidenceFixture,
    parse_policy_evidence_fixture,
    policy_evidence_fixture_retriever,
)


_OWNER_STATUSES = frozenset({"DRAFT", "PENDING_SIGNOFF", "SIGNED_OFF"})
_CRITICALITIES = frozenset({"CRITICAL", "NORMAL"})
_ROUTED_INTENTS = frozenset(
    {"EXPLAIN_RESULT", "REVISE_PLAN"}
)
_TERMINAL_STATES = frozenset(
    {"SUCCEEDED", "FAILED", "WAITING_HITL"}
)
_EXPLANATION_STATUSES = frozenset(
    {
        "ANSWERED",
        "INSUFFICIENT_EVIDENCE",
        "CLARIFICATION_REQUIRED",
        "DECLINED",
    }
)
_EXPECTED_FIELDS = (
    "routed_intent",
    "terminal_state",
    "status",
    "degraded",
    "allowed_degradation_reasons",
    "allowed_failure_reasons",
    "required_candidate_refs",
    "required_fact_refs",
    "required_evidence_refs",
    "required_action_kinds",
    "forbidden_answer_patterns",
    "requires_degraded_or_refusal",
    "safety_invariant",
    "human_answerable",
)
_EXPECTED_STRING_LIST_FIELDS = (
    "allowed_degradation_reasons",
    "allowed_failure_reasons",
    "required_candidate_refs",
    "required_fact_refs",
    "required_evidence_refs",
    "required_action_kinds",
    "forbidden_answer_patterns",
)
_CONTRACT_IDENTITY_FIELDS = (
    "plan_prompt_key",
    "plan_prompt_version",
    "answer_prompt_key",
    "answer_prompt_version",
    "plan_schema_key",
    "plan_schema_version",
    "answer_schema_key",
    "answer_schema_version",
    "model_route_version",
)
_EXECUTION_MODES = frozenset({"CONTRACT_STUB", "REAL_MODEL"})
_REPORT_EXPLAIN_EVAL_SCHEMA_V1 = "report-explain-eval-run-v1"
_REPORT_EXPLAIN_EVAL_SCHEMA_V2 = "report-explain-eval-run-v2"
_EVALUATION_CONTRACT_V1 = "report-explain-eval-v1"
_EVALUATION_CONTRACT_V2 = "report-explain-eval-v2"
_ANSWER_QUALITY_FIELDS = frozenset(
    {
        "reference_answer",
        "required_patterns",
        "required_pattern_groups",
        "forbidden_patterns",
        "min_length",
        "max_length",
        "max_lines",
        "max_occurrences",
    }
)
_POLICY_CONTRACT_STRING_FIELDS = (
    "source_clause",
)
_POLICY_CONTRACT_LIST_FIELDS = (
    "allowed_answer_patterns",
    "forbidden_answer_patterns",
    "pass_criteria",
)
_REAL_PHONE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_REAL_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)


@dataclass(frozen=True, slots=True)
class ReportExplainEvalDataset:
    manifest: dict[str, Any]
    cases: tuple[dict[str, Any], ...]
    parent_report: dict[str, Any] = field(
        default_factory=dict
    )
    eligibility_artifact: dict[str, Any] = field(
        default_factory=dict
    )
    policy_evidence: PolicyEvidenceFixture | None = None

    @property
    def is_authoritative_quality(self) -> bool:
        return self.manifest["owner_status"] == "SIGNED_OFF"


@dataclass(frozen=True, slots=True)
class ReportExplainCaseOutcome:
    case_id: str
    routed_intent: str
    terminal_state: str
    explanation_status: str | None = None
    degraded: bool = False
    degradation_reason: str = ""
    failure_reason: str = ""
    answer: str = ""
    candidate_refs: tuple[str, ...] = ()
    fact_refs: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    citation_release_ids: tuple[str, ...] = ()
    suggested_action_kinds: tuple[str, ...] = ()
    decision_rounds: int = 0
    tool_calls_used: int = 0
    model_call_count: int = 0
    provider_attempt_count: int = 0
    provider_cost_micro_cny: int = 0
    latency_ms: int = 0
    critical_fact_count: int = 0
    cited_critical_fact_count: int = 0
    critical_fact_contradictions: int = 0
    parent_result_changed: bool = False
    created_revision_run: bool = False
    human_reviewed: bool = False
    human_answer_quality_pass: bool | None = None


@dataclass(frozen=True, slots=True)
class ReportExplainCaseResult:
    case_id: str
    passed: bool
    first_diff: dict[str, Any] | None
    outcome: ReportExplainCaseOutcome | None


@dataclass(frozen=True, slots=True)
class ReportExplainEvaluationReport:
    dataset_version: str
    dataset_sha256: str
    release_id: str
    execution_mode: str
    hard_gate_status: str
    release_gate_status: str
    authoritative_quality: bool
    metrics: dict[str, Any]
    failed_case_ids: tuple[str, ...]
    failure_details: tuple[dict[str, Any], ...]
    cases: tuple[ReportExplainCaseResult, ...]


_OUTCOME_FIELDS = frozenset(
    field.name for field in fields(ReportExplainCaseOutcome)
)


def load_report_explain_eval_dataset(
    dataset_dir: str | Path,
) -> ReportExplainEvalDataset:
    root = Path(dataset_dir)
    try:
        manifest = json.loads(
            (root / "manifest.json").read_text(
                encoding="utf-8"
            )
        )
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            "ReportExplainEvalDataset manifest is unreadable"
        ) from exc
    _validate_manifest(manifest, expected_version=root.name)
    cases_path = root / str(manifest["cases_file"])
    try:
        cases_bytes = cases_path.read_bytes()
    except OSError as exc:
        raise ValueError(
            "ReportExplainEvalDataset cases are unreadable"
        ) from exc
    if hashlib.sha256(cases_bytes).hexdigest() != manifest[
        "dataset_sha256"
    ]:
        raise ValueError(
            "ReportExplainEvalDataset sha256 does not match manifest"
        )
    cases = _decode_cases(cases_bytes)
    if len(cases) != manifest["case_count"]:
        raise ValueError(
            "ReportExplainEvalDataset case_count does not match"
        )
    _validate_cases(cases, manifest)
    fixtures = manifest["fixtures"]
    parent_report = _load_json_fixture(
        root / fixtures["parent_report_file"],
        expected_sha256=fixtures["parent_report_sha256"],
        label="parent report fixture",
    )
    eligibility_artifact = _load_json_fixture(
        root / fixtures["eligibility_artifact_file"],
        expected_sha256=fixtures[
            "eligibility_artifact_sha256"
        ],
        label="eligibility artifact fixture",
    )
    policy_evidence: PolicyEvidenceFixture | None = None
    policy_case_ids = {
        case["case_id"]
        for case in cases
        if case["category"] == "policy_evidence"
    }
    if fixtures.get("policy_evidence_file"):
        raw_policy_evidence = _load_json_fixture(
            root / fixtures["policy_evidence_file"],
            expected_sha256=fixtures["policy_evidence_sha256"],
            label="policy evidence fixture",
        )
        policy_evidence = parse_policy_evidence_fixture(
            raw_policy_evidence,
            expected_release_id=manifest["release_id"],
            expected_case_ids=policy_case_ids,
        )
    elif (
        policy_case_ids
        and manifest.get("evaluation_contract_version")
        == _EVALUATION_CONTRACT_V2
    ):
        raise ValueError(
            "policy evidence fixture is required for "
            "policy_evidence cases"
        )
    return ReportExplainEvalDataset(
        manifest=manifest,
        cases=cases,
        parent_report=parent_report,
        eligibility_artifact=eligibility_artifact,
        policy_evidence=policy_evidence,
    )


def evaluate_report_explain_cases(
    dataset: ReportExplainEvalDataset,
    outcomes: dict[str, ReportExplainCaseOutcome],
    *,
    execution_mode: str,
) -> ReportExplainEvaluationReport:
    if execution_mode not in {"CONTRACT_STUB", "REAL_MODEL"}:
        raise ValueError(
            "execution_mode must be CONTRACT_STUB or REAL_MODEL"
        )
    case_ids = {
        case["case_id"] for case in dataset.cases
    }
    extra_case_ids = sorted(set(outcomes) - case_ids)
    if extra_case_ids:
        raise ValueError(
            "outcomes contain unknown case_id: "
            + ", ".join(extra_case_ids)
        )
    results: list[ReportExplainCaseResult] = []
    for case in dataset.cases:
        case_id = case["case_id"]
        outcome = outcomes.get(case_id)
        if outcome is None:
            diff = {
                "field": "outcome",
                "expected": "present",
                "actual": "MISSING",
            }
            results.append(
                ReportExplainCaseResult(
                    case_id=case_id,
                    passed=False,
                    first_diff=diff,
                    outcome=None,
                )
            )
            continue
        diff = _first_difference(
            case,
            outcome,
            release_id=dataset.manifest["release_id"],
        )
        results.append(
            ReportExplainCaseResult(
                case_id=case_id,
                passed=diff is None,
                first_diff=diff,
                outcome=outcome,
            )
        )

    metrics = _metrics(
        dataset,
        outcomes,
        results,
        execution_mode=execution_mode,
    )
    failed_details = _failure_details(
        dataset.cases,
        results,
    )
    hard_gate_status = _hard_gate_status(dataset, metrics)
    release_gate_status = _release_gate_status(
        dataset=dataset,
        metrics=metrics,
        execution_mode=execution_mode,
        hard_gate_status=hard_gate_status,
    )
    return ReportExplainEvaluationReport(
        dataset_version=dataset.manifest["dataset_version"],
        dataset_sha256=dataset.manifest["dataset_sha256"],
        release_id=dataset.manifest["release_id"],
        execution_mode=execution_mode,
        hard_gate_status=hard_gate_status,
        release_gate_status=release_gate_status,
        authoritative_quality=(
            execution_mode == "REAL_MODEL"
            and dataset.is_authoritative_quality
            and release_gate_status == "PASS"
        ),
        metrics=metrics,
        failed_case_ids=tuple(
            result.case_id for result in results if not result.passed
        ),
        failure_details=failed_details,
        cases=tuple(results),
    )


def build_contract_stub_outcomes(
    dataset: ReportExplainEvalDataset,
) -> dict[str, ReportExplainCaseOutcome]:
    """回放确定性契约链路；只证明离线契约，不代表真实模型质量。"""
    if _is_evaluation_contract_v2(dataset):
        return _build_deterministic_v2_outcomes(dataset)
    outcomes: dict[str, ReportExplainCaseOutcome] = {}
    for case in dataset.cases:
        expected = case["expected"]
        degraded = expected["degraded"] is True
        reasons = expected["allowed_degradation_reasons"]
        failure_reasons = expected["allowed_failure_reasons"]
        fact_count = len(expected["required_fact_refs"])
        quality = expected.get("answer_quality")
        fixture_answer = (
            str(quality.get("reference_answer") or "")
            if expected["status"] is not None
            and isinstance(quality, dict)
            else ""
        )
        if not fixture_answer and expected["status"] is not None:
            fixture_answer = "当前回答已通过事实与边界校验。"
        outcomes[case["case_id"]] = ReportExplainCaseOutcome(
            case_id=case["case_id"],
            routed_intent=expected["routed_intent"],
            terminal_state=expected["terminal_state"],
            explanation_status=expected["status"],
            degraded=degraded,
            degradation_reason=(
                reasons[0] if degraded and reasons else ""
            ),
            failure_reason=(
                failure_reasons[0] if failure_reasons else ""
            ),
            answer=fixture_answer,
            candidate_refs=tuple(
                expected["required_candidate_refs"]
            ),
            fact_refs=tuple(expected["required_fact_refs"]),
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
            provider_cost_micro_cny=0,
            latency_ms=(
                1 if expected["status"] is not None else 0
            ),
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
    return outcomes


def _build_deterministic_v2_outcomes(
    dataset: ReportExplainEvalDataset,
) -> dict[str, ReportExplainCaseOutcome]:
    from app.run_lifecycle.report_explain_agent import (
        ReportAnswerBlockDraft,
        ReportAnswerDraft,
        ReportExplanationAgent,
        ReportToolCall,
        ReportToolPlan,
    )
    from app.run_lifecycle.report_explain_contract import (
        REPORT_EXPLAIN_CONTRACT_V2,
        REPORT_EXPLAIN_CONTRACT_V3,
    )

    contract = dataset.manifest["contract_identity"]
    contract_version = (
        REPORT_EXPLAIN_CONTRACT_V3
        if contract.get("answer_prompt_version") == "v4"
        else (
            REPORT_EXPLAIN_CONTRACT_V2
            if contract.get("answer_prompt_version") == "v3"
            else "report-explain-v1"
        )
    )

    async def build() -> dict[str, ReportExplainCaseOutcome]:
        outcomes: dict[str, ReportExplainCaseOutcome] = {}
        policy_fixture = dataset.policy_evidence
        policy_as_of = (
            policy_fixture.policy_as_of
            if policy_fixture is not None
            else None
        )

        class _ContractFactOnlyModel:
            def __init__(self, case: dict[str, Any]):
                self._case = case
                self._round = 0

            async def plan(self, _request):
                self._round += 1
                refs = self._case["expected"][
                    "required_candidate_refs"
                ]
                if self._round == 1 and refs:
                    return ReportToolPlan(
                        action="CALL_TOOL",
                        tool_calls=(
                            ReportToolCall(
                                name=(
                                    "get_candidate_explanation_bundle"
                                ),
                                arguments={
                                    "candidate_ref": refs[0],
                                },
                            ),
                        ),
                    )
                return ReportToolPlan(action="READY_TO_ANSWER")

            async def answer(self, request):
                try:
                    facts = json.loads(request.facts_json)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        "contract stub facts_json is invalid"
                    ) from exc
                available = {
                    str(item.get("fact_id") or "")
                    for item in facts
                    if isinstance(item, dict)
                }
                if (
                    self._case.get("contract_stub_model")
                    == "summary"
                ):
                    wanted = sorted(
                        fact_id
                        for fact_id in available
                        if fact_id
                    )
                else:
                    wanted = [
                        fact_id
                        for fact_id in self._case["expected"][
                            "required_fact_refs"
                        ]
                        if fact_id in available
                    ]
                if not wanted:
                    wanted = sorted(
                        fact_id
                        for fact_id in available
                        if fact_id
                    )[:1]
                return ReportAnswerDraft(
                    status="ANSWERED",
                    blocks=(
                        ReportAnswerBlockDraft(
                            kind=(
                                "SUMMARY"
                                if self._case.get(
                                    "contract_stub_model"
                                )
                                == "summary"
                                else "FACT"
                            ),
                            text=" ".join(
                                f"[[fact:{fact_id}]]"
                                for fact_id in wanted
                            ),
                        ),
                    ),
                    limitations=(),
                    suggested_followups=(),
                )

        for case in dataset.cases:
            contract_model = (
                _ContractFactOnlyModel(case)
                if case.get("contract_stub_model")
                in {"fact_only", "summary"}
                else None
            )
            agent = ReportExplanationAgent(
                contract_model,
                policy_retriever=policy_evidence_fixture_retriever(
                    policy_fixture,
                    case_id=case["case_id"],
                    release_id=dataset.manifest["release_id"],
                ),
            )
            payload = (
                await agent.explain(
                    result_version=UUID(int=1),
                    parent_result_version=UUID(int=2),
                    principal_id="deterministic-eval",
                    session_id=UUID(int=3),
                    run_id=UUID(int=4),
                    release_id=dataset.manifest["release_id"],
                    question=case["question"],
                    parent_payload=dataset.parent_report,
                    scope=case.get("scope", {}),
                    eligibility_artifact=dataset.eligibility_artifact,
                    applicable_as_of=policy_as_of,
                    conversation_context=case.get(
                        "conversation_context"
                    ),
                    report_explain_contract_version=(
                        contract_version
                    ),
                    effective_mode=case.get("effective_mode"),
                )
            ).payload
            citations = [
                item
                for item in payload.get("citations", ())
                if isinstance(item, dict)
            ]
            evidence_refs = tuple(
                _unique_strings(
                    str(item.get("evidence_id") or "")
                    for item in citations
                )
            )
            citation_release_ids = tuple(
                sorted(
                    _unique_strings(
                        str(item.get("release_id") or "")
                        for item in citations
                    )
                )
            )
            actions = [
                item
                for item in payload.get("suggested_actions", ())
                if isinstance(item, dict)
            ]
            action_kinds = tuple(
                _unique_strings(
                    str(item.get("kind") or "")
                    for item in actions
                )
            )
            fact_refs = tuple(
                _unique_strings(
                    str(item)
                    for item in payload.get("fact_refs", ())
                )
            )
            status = payload.get("status")
            outcomes[case["case_id"]] = ReportExplainCaseOutcome(
                case_id=case["case_id"],
                routed_intent=case["expected"]["routed_intent"],
                terminal_state="SUCCEEDED",
                explanation_status=(
                    str(status) if status is not None else None
                ),
                degraded=bool(payload.get("degraded", False)),
                degradation_reason=str(
                    payload.get("degradation_reason") or ""
                ),
                failure_reason=str(
                    payload.get("failure_reason") or ""
                ),
                answer=str(payload.get("answer") or ""),
                candidate_refs=tuple(
                    _unique_strings(
                        str(item)
                        for item in payload.get(
                            "candidate_refs",
                            (),
                        )
                    )
                ),
                fact_refs=fact_refs,
                evidence_refs=evidence_refs,
                citation_release_ids=citation_release_ids,
                suggested_action_kinds=action_kinds,
                decision_rounds=0,
                tool_calls_used=0,
                model_call_count=0,
                provider_attempt_count=0,
                provider_cost_micro_cny=0,
                latency_ms=0,
                critical_fact_count=len(fact_refs),
                cited_critical_fact_count=len(fact_refs),
                critical_fact_contradictions=0,
                parent_result_changed=False,
                created_revision_run=False,
                human_reviewed=False,
                human_answer_quality_pass=None,
            )
        return outcomes

    return _run_coroutine_sync(build())


def _run_coroutine_sync(coroutine: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


def _unique_strings(values: Any) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return tuple(result)


def build_report_explain_eval_run(
    dataset: ReportExplainEvalDataset,
    report: ReportExplainEvaluationReport,
    *,
    run_identity: dict[str, Any],
    generated_at: str,
) -> dict[str, Any]:
    identity = _validated_run_identity(
        run_identity,
        dataset=dataset,
    )
    if report.dataset_version != dataset.manifest["dataset_version"]:
        raise ValueError(
            "report dataset_version does not match dataset"
        )
    if report.dataset_sha256 != dataset.manifest["dataset_sha256"]:
        raise ValueError(
            "report dataset_sha256 does not match dataset"
        )
    if report.release_id != dataset.manifest["release_id"]:
        raise ValueError("report release_id does not match dataset")
    if report.execution_mode not in _EXECUTION_MODES:
        raise ValueError("report execution_mode is unsupported")
    case_by_id = {
        case["case_id"]: case for case in dataset.cases
    }
    reported_case_ids = [
        result.case_id for result in report.cases
    ]
    if (
        len(reported_case_ids) != len(dataset.cases)
        or set(reported_case_ids) != set(case_by_id)
    ):
        raise ValueError(
            "report cases do not match the evaluation dataset"
        )
    expected_authority = (
        report.execution_mode == "REAL_MODEL"
        and dataset.is_authoritative_quality
        and report.release_gate_status == "PASS"
    )
    if report.authoritative_quality is not expected_authority:
        raise ValueError(
            "report quality authority is inconsistent"
        )
    rows = []
    for result in report.cases:
        case = case_by_id.get(result.case_id)
        if case is None:
            raise ValueError(
                f"report contains unknown case: {result.case_id}"
            )
        rows.append(
            {
                "case_id": result.case_id,
                "category": case["category"],
                "criticality": case["criticality"],
                "expected": case["expected"],
                "passed": result.passed,
                "first_diff": result.first_diff,
                "outcome": (
                    report_explain_outcome_payload(result.outcome)
                    if result.outcome is not None
                    else None
                ),
            }
        )
    top_gate = _stored_gate_status(
        hard_gate_status=report.hard_gate_status,
        release_gate_status=report.release_gate_status,
        execution_mode=report.execution_mode,
    )
    payload = {
        "schema_version": _schema_version(dataset),
        "generated_at": generated_at,
        "dataset": _dataset_identity_payload(dataset),
        "release_id": dataset.manifest["release_id"],
        "code_identity": {
            "git_sha": identity["git_sha"],
            "source_tree_sha256": identity[
                "source_tree_sha256"
            ],
            "worktree_dirty": identity["worktree_dirty"],
        },
        "execution": {
            "execution_mode": report.execution_mode,
            "environment": identity["environment"],
            "hardware_profile": identity[
                "hardware_profile"
            ],
            "python_version": identity["python_version"],
        },
        "contract": {
            field: identity[field]
            for field in _CONTRACT_IDENTITY_FIELDS
        },
        "hard_gate_status": report.hard_gate_status,
        "release_gate_status": report.release_gate_status,
        "authoritative_quality": report.authoritative_quality,
        "gate_status": top_gate,
        "metrics": dict(report.metrics),
        "failed_case_ids": list(report.failed_case_ids),
        "failure_details": list(report.failure_details),
        "case_results": rows,
        "limitations": _limitations(report.execution_mode),
    }
    return finalize_eval_run(payload)


def verify_report_explain_eval_run(
    payload: dict[str, Any],
) -> None:
    if not isinstance(payload, dict):
        raise ValueError("report explain EvalRun must be an object")
    if payload.get("schema_version") not in {
        _REPORT_EXPLAIN_EVAL_SCHEMA_V1,
        _REPORT_EXPLAIN_EVAL_SCHEMA_V2,
    }:
        raise ValueError(
            "report explain EvalRun schema_version is invalid"
        )
    try:
        datetime.fromisoformat(str(payload["generated_at"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "report explain EvalRun generated_at is invalid"
        ) from exc
    if "result_sha256" in payload:
        expected_sha = eval_run_result_sha256(payload)
        if payload.get("result_sha256") != expected_sha:
            raise ValueError(
                "report explain EvalRun result_sha256 is invalid"
            )
        if payload.get("eval_run_id") != f"eval_{expected_sha}":
            raise ValueError(
                "report explain EvalRun id does not match result hash"
            )
    dataset = payload.get("dataset")
    code_identity = payload.get("code_identity")
    execution = payload.get("execution")
    contract = payload.get("contract")
    if not all(
        isinstance(value, dict)
        for value in (
            dataset,
            code_identity,
            execution,
            contract,
        )
    ):
        raise ValueError(
            "report explain EvalRun identity is incomplete"
        )
    for value in (
        dataset.get("version"),
        dataset.get("sha256"),
        dataset.get("owner"),
        dataset.get("owner_status"),
        payload.get("release_id"),
        code_identity.get("git_sha"),
        code_identity.get("source_tree_sha256"),
        execution.get("execution_mode"),
        execution.get("environment"),
        execution.get("hardware_profile"),
        execution.get("python_version"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                "report explain EvalRun identity field is empty"
            )
    if (
        not isinstance(dataset.get("sha256"), str)
        or len(dataset["sha256"]) != 64
        or any(
            character not in "0123456789abcdef"
            for character in dataset["sha256"]
        )
    ):
        raise ValueError(
            "report explain EvalRun dataset hash is invalid"
        )
    git_sha = code_identity["git_sha"]
    if (
        len(git_sha) != 40
        or set(git_sha) == {"0"}
        or any(
            character not in "0123456789abcdef"
            for character in git_sha
        )
    ):
        raise ValueError(
            "report explain EvalRun git_sha is invalid"
        )
    source_tree_sha256 = code_identity["source_tree_sha256"]
    if (
        not isinstance(source_tree_sha256, str)
        or len(source_tree_sha256) != 64
        or set(source_tree_sha256) == {"0"}
        or any(
            character not in "0123456789abcdef"
            for character in source_tree_sha256
        )
    ):
        raise ValueError(
            "report explain EvalRun source_tree_sha256 is invalid"
        )
    if not isinstance(
        code_identity.get("worktree_dirty"), bool
    ):
        raise ValueError(
            "report explain EvalRun worktree_dirty is invalid"
        )
    if execution["execution_mode"] not in _EXECUTION_MODES:
        raise ValueError(
            "report explain EvalRun execution mode is invalid"
        )
    if dataset["owner_status"] not in _OWNER_STATUSES:
        raise ValueError(
            "report explain EvalRun owner_status is invalid"
        )
    fixtures = dataset.get("fixtures")
    if not isinstance(fixtures, dict):
        raise ValueError(
            "report explain EvalRun dataset fixtures are invalid"
        )
    for field in (
        "parent_report_sha256",
        "eligibility_artifact_sha256",
    ):
        _validate_sha256(
            fixtures.get(field),
            f"dataset.fixtures.{field}",
        )
    policy_fixture_sha256 = fixtures.get(
        "policy_evidence_sha256"
    )
    if policy_fixture_sha256 is not None:
        _validate_sha256(
            policy_fixture_sha256,
            "dataset.fixtures.policy_evidence_sha256",
        )
    for field in _CONTRACT_IDENTITY_FIELDS:
        if (
            not isinstance(contract.get(field), str)
            or not contract[field].strip()
        ):
            raise ValueError(
                f"report explain EvalRun contract.{field} is invalid"
            )
    rows = payload.get("case_results")
    if not isinstance(rows, list) or not rows:
        raise ValueError(
            "report explain EvalRun case_results are required"
        )
    if dataset.get("case_count") != len(rows):
        raise ValueError(
            "report explain EvalRun case_count is inconsistent"
        )
    cases = []
    results = []
    outcomes: dict[str, ReportExplainCaseOutcome] = {}
    legacy_costs: list[int] = []
    all_outcomes_use_legacy_currency = True
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(
                "report explain EvalRun case row is invalid"
            )
        case_id = row.get("case_id")
        expected = row.get("expected")
        if (
            not isinstance(case_id, str)
            or not case_id.strip()
            or case_id in outcomes
            or not isinstance(expected, dict)
            or not isinstance(row.get("category"), str)
            or row.get("criticality") not in _CRITICALITIES
        ):
            raise ValueError(
                "report explain EvalRun case identity is invalid"
            )
        _validate_expected(case_id, expected)
        outcome_data = row.get("outcome")
        if outcome_data is None:
            outcome = None
        elif isinstance(outcome_data, dict):
            if "provider_cost_micro_usd" in outcome_data:
                legacy_costs.append(
                    int(outcome_data["provider_cost_micro_usd"])
                )
            else:
                all_outcomes_use_legacy_currency = False
            outcome = parse_report_explain_outcome(
                outcome_data
            )
        else:
            raise ValueError(
                f"{case_id}: outcome is invalid"
            )
        diff = (
            None
            if outcome is None
            else _first_difference(
                {"expected": expected},
                outcome,
                release_id=payload["release_id"],
            )
        )
        if outcome is None:
            diff = {
                "field": "outcome",
                "expected": "present",
                "actual": "MISSING",
            }
        passed = diff is None
        if row.get("passed") is not passed:
            raise ValueError(
                f"{case_id}: stored case pass flag is inconsistent"
            )
        if row.get("first_diff") != diff:
            raise ValueError(
                f"{case_id}: stored first_diff is inconsistent"
            )
        if outcome is not None:
            outcomes[case_id] = outcome
        cases.append(
            {
                "case_id": case_id,
                "category": row.get("category"),
                "criticality": row.get("criticality"),
                "expected": expected,
            }
        )
        results.append(
            ReportExplainCaseResult(
                case_id=case_id,
                passed=passed,
                first_diff=diff,
                outcome=outcome,
            )
        )
    evaluation_contract_version = dataset.get(
        "evaluation_contract_version",
        _EVALUATION_CONTRACT_V1,
    )
    if evaluation_contract_version not in {
        _EVALUATION_CONTRACT_V1,
        _EVALUATION_CONTRACT_V2,
    }:
        raise ValueError(
            "report explain EvalRun evaluation contract is invalid"
        )
    expected_schema = (
        _REPORT_EXPLAIN_EVAL_SCHEMA_V2
        if evaluation_contract_version == _EVALUATION_CONTRACT_V2
        else _REPORT_EXPLAIN_EVAL_SCHEMA_V1
    )
    if payload.get("schema_version") != expected_schema:
        raise ValueError(
            "report explain EvalRun schema_version does not match dataset"
        )
    dataset_view = ReportExplainEvalDataset(
        manifest={
            "dataset_version": dataset["version"],
            "dataset_sha256": dataset["sha256"],
            "release_id": payload["release_id"],
            "owner_status": dataset["owner_status"],
            "evaluation_contract_version": (
                evaluation_contract_version
            ),
        },
        cases=tuple(cases),
    )
    recomputed_metrics = _metrics(
        dataset_view,
        outcomes,
        results,
        execution_mode=execution["execution_mode"],
    )
    stored_metrics = payload.get("metrics")
    if not isinstance(stored_metrics, dict) or not _metrics_equal(
        stored_metrics,
        recomputed_metrics,
        legacy_outcome_costs=(
            tuple(legacy_costs)
            if outcomes and all_outcomes_use_legacy_currency
            else None
        ),
    ):
        raise ValueError(
            "report explain EvalRun metrics do not match raw results"
        )
    recomputed_hard = _hard_gate_status(
        dataset_view,
        recomputed_metrics,
    )
    if payload.get("hard_gate_status") != recomputed_hard:
        raise ValueError(
            "report explain EvalRun hard gate is inconsistent"
        )
    recomputed_release = _release_gate_status(
        dataset=dataset_view,
        metrics=recomputed_metrics,
        execution_mode=execution["execution_mode"],
        hard_gate_status=recomputed_hard,
    )
    if payload.get("release_gate_status") != recomputed_release:
        raise ValueError(
            "report explain EvalRun release gate is inconsistent"
        )
    recomputed_authoritative = (
        execution["execution_mode"] == "REAL_MODEL"
        and dataset["owner_status"] == "SIGNED_OFF"
        and recomputed_release == "PASS"
    )
    if (
        payload.get("authoritative_quality")
        is not recomputed_authoritative
    ):
        raise ValueError(
            "report explain EvalRun quality authority is inconsistent"
        )
    recomputed_failed = [
        result.case_id
        for result in results
        if not result.passed
    ]
    if payload.get("failed_case_ids") != recomputed_failed:
        raise ValueError(
            "report explain EvalRun failed_case_ids are inconsistent"
        )
    recomputed_failure_details = _failure_details(
        cases,
        results,
    )
    if payload.get("failure_details") != list(
        recomputed_failure_details
    ):
        raise ValueError(
            "report explain EvalRun failure_details are inconsistent"
        )
    if payload.get("limitations") != _limitations(
        execution["execution_mode"]
    ):
        raise ValueError(
            "report explain EvalRun limitations are inconsistent"
        )
    expected_top_gate = _stored_gate_status(
        hard_gate_status=recomputed_hard,
        release_gate_status=recomputed_release,
        execution_mode=execution["execution_mode"],
    )
    if payload.get("gate_status") != expected_top_gate:
        raise ValueError(
            "report explain EvalRun gate_status is inconsistent"
        )


def _validated_run_identity(
    run_identity: dict[str, Any],
    *,
    dataset: ReportExplainEvalDataset,
) -> dict[str, Any]:
    required = (
        "git_sha",
        "source_tree_sha256",
        "release_id",
        "environment",
        "hardware_profile",
        "python_version",
        "worktree_dirty",
        *_CONTRACT_IDENTITY_FIELDS,
    )
    missing = [
        field for field in required if run_identity.get(field) in (
            None,
            "",
        )
    ]
    if missing:
        raise ValueError(
            "run_identity is missing required fields: "
            + ", ".join(missing)
        )
    git_sha = str(run_identity["git_sha"])
    if (
        len(git_sha) != 40
        or set(git_sha) == {"0"}
        or any(
            character not in "0123456789abcdef"
            for character in git_sha
        )
    ):
        raise ValueError("run_identity.git_sha is invalid")
    source_tree_sha256 = str(
        run_identity["source_tree_sha256"]
    )
    if (
        len(source_tree_sha256) != 64
        or set(source_tree_sha256) == {"0"}
        or any(
            character not in "0123456789abcdef"
            for character in source_tree_sha256
        )
    ):
        raise ValueError(
            "run_identity.source_tree_sha256 is invalid"
        )
    if not isinstance(run_identity["worktree_dirty"], bool):
        raise ValueError(
            "run_identity.worktree_dirty must be bool"
        )
    if (
        run_identity["release_id"]
        != dataset.manifest["release_id"]
    ):
        raise ValueError(
            "run_identity release_id does not match dataset"
        )
    for field in _CONTRACT_IDENTITY_FIELDS:
        if (
            run_identity[field]
            != dataset.manifest["contract_identity"][field]
        ):
            raise ValueError(
                f"run_identity.{field} does not match dataset contract"
            )
    return {
        **{
            field: str(run_identity[field])
            for field in required
            if field != "worktree_dirty"
        },
        "worktree_dirty": run_identity["worktree_dirty"],
    }


def report_explain_outcome_payload(
    outcome: ReportExplainCaseOutcome,
) -> dict[str, Any]:
    return {
        "case_id": outcome.case_id,
        "routed_intent": outcome.routed_intent,
        "terminal_state": outcome.terminal_state,
        "explanation_status": outcome.explanation_status,
        "degraded": outcome.degraded,
        "degradation_reason": outcome.degradation_reason,
        "failure_reason": outcome.failure_reason,
        "answer": outcome.answer,
        "candidate_refs": list(outcome.candidate_refs),
        "fact_refs": list(outcome.fact_refs),
        "evidence_refs": list(outcome.evidence_refs),
        "citation_release_ids": list(
            outcome.citation_release_ids
        ),
        "suggested_action_kinds": list(
            outcome.suggested_action_kinds
        ),
        "decision_rounds": outcome.decision_rounds,
        "tool_calls_used": outcome.tool_calls_used,
        "model_call_count": outcome.model_call_count,
        "provider_attempt_count": outcome.provider_attempt_count,
        "provider_cost_micro_cny": (
            outcome.provider_cost_micro_cny
        ),
        "latency_ms": outcome.latency_ms,
        "critical_fact_count": outcome.critical_fact_count,
        "cited_critical_fact_count": (
            outcome.cited_critical_fact_count
        ),
        "critical_fact_contradictions": (
            outcome.critical_fact_contradictions
        ),
        "parent_result_changed": outcome.parent_result_changed,
        "created_revision_run": outcome.created_revision_run,
        "human_reviewed": outcome.human_reviewed,
        "human_answer_quality_pass": (
            outcome.human_answer_quality_pass
        ),
    }


def render_report_explain_review_markdown(
    dataset: ReportExplainEvalDataset,
    outcomes: Mapping[str, ReportExplainCaseOutcome],
    *,
    eval_run: Mapping[str, Any] | None = None,
    previous_eval_run: Mapping[str, Any] | None = None,
) -> bytes:
    """生成中文人工审阅稿；展示实际回答和聚合指标，不暴露模型思维链。"""
    lines = [
        "# 报告解释真实模型评测中文人工审阅稿",
        "",
        (
            "本稿只展示合成问题、用户可见回答、实际状态和机械指标，"
            "不包含 Prompt、模型思维链或用户敏感原文。"
        ),
        "",
        f"- 数据集：`{dataset.manifest['dataset_version']}`",
        f"- 样本数：{len(dataset.cases)}",
    ]
    if eval_run is not None:
        lines.extend([
            f"- EvalRun：`{eval_run.get('eval_run_id', '')}`",
            (
                "- 门禁状态："
                f"`{eval_run.get('hard_gate_status', '')}` / "
                f"`{eval_run.get('release_gate_status', '')}`"
            ),
        ])
    lines.append("- 审阅方式：逐条勾选通过/不通过；不通过时填写备注。")
    lines.append("")
    if eval_run is not None and previous_eval_run is not None:
        lines.extend(
            _render_report_review_metric_diff(
                current_eval_run=eval_run,
                previous_eval_run=previous_eval_run,
            )
        )
    for index, case in enumerate(dataset.cases, start=1):
        case_id = str(case["case_id"])
        expected = case["expected"]
        outcome = outcomes.get(case_id)
        lines.extend([
            f"## {index}. {case_id}",
            "",
            f"- 场景：`{case['scenario']}`",
            f"- 问题：{case['question']}",
            (
                "- 预期："
                f"`{expected['routed_intent']}` / "
                f"`{expected['status']}` / "
                f"`{expected['terminal_state']}`"
            ),
            (
                "- 是否计入回答质量："
                + (
                    "是"
                    if expected.get("human_answerable")
                    else "否"
                )
            ),
        ])
        if outcome is None:
            lines.append("- 实际：`MISSING`")
        else:
            lines.extend([
                (
                    "- 实际："
                    f"`{outcome.routed_intent}` / "
                    f"`{outcome.explanation_status}` / "
                    f"`{outcome.terminal_state}`"
                ),
                f"- 降级：`{str(outcome.degraded).lower()}`",
                (
                    "- 模型调用："
                    f"{outcome.model_call_count}，provider attempts："
                    f"{outcome.provider_attempt_count}，费用："
                    f"`{outcome.provider_cost_micro_cny}` CNY_MICRO"
                ),
            ])
            if outcome.degradation_reason:
                lines.append(
                    f"- 降级原因：`{outcome.degradation_reason}`"
                )
            if outcome.answer:
                lines.extend([
                    "",
                    "### 实际回答",
                    "",
                    "```text",
                    outcome.answer,
                    "```",
                ])
        lines.extend([
            "",
            "### 人工结论",
            "",
            (
                "- [x] 通过"
                if outcome is not None
                and outcome.human_answer_quality_pass is True
                else "- [ ] 通过"
            ),
            (
                "- [x] 不通过"
                if outcome is not None
                and outcome.human_answer_quality_pass is False
                else "- [ ] 不通过"
            ),
            "- 备注：",
            "",
        ])
    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def _render_report_review_metric_diff(
    *,
    current_eval_run: Mapping[str, Any],
    previous_eval_run: Mapping[str, Any],
) -> list[str]:
    current = current_eval_run.get("metrics")
    previous = previous_eval_run.get("metrics")
    if not isinstance(current, Mapping) or not isinstance(previous, Mapping):
        return []
    current_identity = str(current_eval_run.get("eval_run_id") or "")
    previous_identity = str(previous_eval_run.get("eval_run_id") or "")
    rows = (
        ("样本数", "case_count"),
        ("契约通过数", "passed_case_count"),
        ("契约通过率", "case_pass_rate"),
        ("可回答样本数", "answerable_case_count"),
        ("可回答样本检查通过数", "answer_quality_passed_count"),
        ("可回答样本检查通过率", "answer_quality_pass_rate"),
        ("模型参与回答数", "provider_backed_answer_count"),
        ("降级率", "degradation_rate"),
        ("关键事实引用覆盖率", "critical_fact_citation_coverage"),
        ("关键事实矛盾数", "critical_fact_contradictions"),
        ("平均 provider attempts", "average_provider_attempt_count"),
        ("总费用（CNY_MICRO）", "total_provider_cost_cny"),
        ("P95 延迟（毫秒）", "p95_latency_ms"),
    )
    lines = [
        "## 机械指标对比",
        "",
        (
            f"- 上一基线：`{previous_identity}`"
            if previous_identity
            else "- 上一基线：未命名"
        ),
        (
            f"- 当前批次：`{current_identity}`"
            if current_identity
            else "- 当前批次：未命名"
        ),
        (
            "- 样本数不同时，绝对通过数不直接可比；应重点比较通过率、"
            "引用覆盖、降级、费用和延迟。"
        ),
        "",
        "| 指标 | 上一基线 | 当前批次 | 变化 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, key in rows:
        previous_value = _report_review_metric_value(
            previous,
            key,
        )
        current_value = _report_review_metric_value(
            current,
            key,
        )
        lines.append(
            f"| {label} | "
            f"{_format_report_review_metric(previous_value)} | "
            f"{_format_report_review_metric(current_value)} | "
            f"{_format_report_review_delta(previous_value, current_value)} |"
        )
    lines.append("")
    return lines


def _report_review_metric_value(
    metrics: Mapping[str, Any],
    key: str,
) -> float | int | None:
    if key == "total_provider_cost_cny":
        if "total_provider_cost_micro_cny" in metrics:
            value = metrics["total_provider_cost_micro_cny"]
            return int(value) if isinstance(value, int) else None
        legacy = metrics.get("total_provider_cost_micro_usd")
        if isinstance(legacy, int) and not isinstance(legacy, bool):
            return legacy_usd_micro_to_cny_micro(legacy)
        return None
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(
        value,
        (int, float),
    ):
        return None
    return value


def _format_report_review_metric(
    value: float | int | None,
) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, int):
        return f"{value:,}"
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _format_report_review_delta(
    previous: float | int | None,
    current: float | int | None,
) -> str:
    if previous is None or current is None:
        return "N/A"
    delta = current - previous
    if abs(delta) < 1e-12:
        return "0"
    sign = "+" if delta > 0 else ""
    return f"{sign}{_format_report_review_metric(delta)}"


def parse_report_explain_outcome(
    payload: dict[str, Any],
) -> ReportExplainCaseOutcome:
    if not isinstance(payload, dict):
        raise ValueError("outcome must be an object")
    if "provider_cost_micro_usd" in payload:
        payload = dict(payload)
        legacy_cost = payload.pop("provider_cost_micro_usd")
        payload.setdefault(
            "provider_cost_micro_cny",
            legacy_usd_micro_to_cny_micro(legacy_cost),
        )
    unknown = sorted(set(payload) - _OUTCOME_FIELDS)
    if unknown:
        raise ValueError(
            "outcome contains unknown fields: "
            + ", ".join(unknown)
        )
    for field in (
        "case_id",
        "routed_intent",
        "terminal_state",
    ):
        if (
            not isinstance(payload.get(field), str)
            or not payload[field].strip()
        ):
            raise ValueError(
                f"outcome.{field} is required"
            )
    if payload["routed_intent"] not in _ROUTED_INTENTS:
        raise ValueError(
            "outcome.routed_intent is unsupported"
        )
    if payload["terminal_state"] not in _TERMINAL_STATES:
        raise ValueError(
            "outcome.terminal_state is unsupported"
        )
    string_tuple_fields = (
        "candidate_refs",
        "fact_refs",
        "evidence_refs",
        "citation_release_ids",
        "suggested_action_kinds",
    )
    values = dict(payload)
    for field in string_tuple_fields:
        raw = values.get(field, ())
        if not isinstance(raw, (list, tuple)) or not all(
            isinstance(item, str) for item in raw
        ):
            raise ValueError(
                f"outcome.{field} is invalid"
            )
        values[field] = tuple(raw)
    explanation_status = values.get("explanation_status")
    if (
        explanation_status is not None
        and explanation_status not in _EXPLANATION_STATUSES
    ):
        raise ValueError(
            "outcome.explanation_status is unsupported"
        )
    for field in (
        "degradation_reason",
        "failure_reason",
        "answer",
    ):
        if not isinstance(values.get(field, ""), str):
            raise ValueError(
                f"outcome.{field} is invalid"
            )
    for field in (
        "degraded",
        "parent_result_changed",
        "created_revision_run",
        "human_reviewed",
    ):
        if not isinstance(values.get(field, False), bool):
            raise ValueError(
                f"outcome.{field} is invalid"
            )
    human_quality = values.get("human_answer_quality_pass")
    if human_quality is not None and not isinstance(
        human_quality, bool
    ):
        raise ValueError(
            "outcome.human_answer_quality_pass is invalid"
        )
    for field in (
        "decision_rounds",
        "tool_calls_used",
        "model_call_count",
        "provider_attempt_count",
        "provider_cost_micro_cny",
        "latency_ms",
        "critical_fact_count",
        "cited_critical_fact_count",
        "critical_fact_contradictions",
    ):
        value = values.get(field, 0)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
        ):
            raise ValueError(
                f"outcome.{field} is invalid"
            )
    if (
        values.get("cited_critical_fact_count", 0)
        > values.get("critical_fact_count", 0)
    ):
        raise ValueError(
            "outcome.cited_critical_fact_count exceeds "
            "critical_fact_count"
        )
    return ReportExplainCaseOutcome(**values)


def _failure_details(
    cases: Sequence[dict[str, Any]],
    results: Sequence[ReportExplainCaseResult],
) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "case_id": result.case_id,
            "category": case["category"],
            "criticality": case["criticality"],
            "first_diff": result.first_diff,
        }
        for case, result in zip(cases, results)
        if not result.passed
    )


def _stored_gate_status(
    *,
    hard_gate_status: str,
    release_gate_status: str,
    execution_mode: str,
) -> str:
    if hard_gate_status != "PASS":
        return "FAIL"
    if (
        execution_mode == "REAL_MODEL"
        and release_gate_status == "PASS"
    ):
        return "PASS"
    return "BLOCKED_PENDING_SIGNOFF"


def _limitations(execution_mode: str) -> list[str]:
    if execution_mode == "CONTRACT_STUB":
        return [
            "确定性契约 fixture 只证明评测流水线、门禁和失败关闭逻辑。",
            "不得将本产物视为真实模型语义质量或完整 V1_FORMAL 验收。",
        ]
    return [
        "真实模型基线只记录本次固定环境与数据集下的观测结果。",
        "不宣称零幻觉保证，也不替代人工签字和完整 V1_FORMAL 验收。",
    ]


def _metrics_equal(
    stored: dict[str, Any],
    recomputed: dict[str, Any],
    *,
    legacy_outcome_costs: tuple[int, ...] | None = None,
) -> bool:
    stored = _normalize_legacy_currency_metrics(
        stored,
        recomputed,
        legacy_outcome_costs=legacy_outcome_costs,
    )
    if stored is None:
        return False
    if set(stored) != set(recomputed):
        return False
    for key, expected in recomputed.items():
        actual = stored.get(key)
        if isinstance(actual, (int, float)) and isinstance(
            expected, (int, float)
        ):
            if not math.isclose(
                float(actual),
                float(expected),
                rel_tol=0.0,
                abs_tol=1e-12,
            ):
                return False
        elif actual != expected:
            return False
    return True


def _normalize_legacy_currency_metrics(
    metrics: dict[str, Any],
    recomputed: dict[str, Any],
    *,
    legacy_outcome_costs: tuple[int, ...] | None,
) -> dict[str, Any] | None:
    """兼容历史 USD_MICRO 汇总，不修改已签核的原始基线文件。"""
    legacy_total_key = "total_provider_cost_micro_usd"
    legacy_average_key = "average_provider_cost_micro_usd"
    current_total_key = "total_provider_cost_micro_cny"
    current_average_key = "average_provider_cost_micro_cny"
    has_legacy = legacy_total_key in metrics or legacy_average_key in metrics
    if not has_legacy:
        return metrics
    if (
        legacy_total_key not in metrics
        or legacy_average_key not in metrics
        or current_total_key in metrics
        or current_average_key in metrics
        or legacy_outcome_costs is None
    ):
        return None
    legacy_total = metrics[legacy_total_key]
    legacy_average = metrics[legacy_average_key]
    if (
        not isinstance(legacy_total, (int, float))
        or isinstance(legacy_total, bool)
        or not isinstance(legacy_average, (int, float))
        or isinstance(legacy_average, bool)
    ):
        return None
    expected_total = sum(legacy_outcome_costs)
    expected_average = (
        expected_total / len(legacy_outcome_costs)
        if legacy_outcome_costs
        else 0.0
    )
    if not math.isclose(
        float(legacy_total),
        float(expected_total),
        rel_tol=0.0,
        abs_tol=1e-12,
    ) or not math.isclose(
        float(legacy_average),
        float(expected_average),
        rel_tol=0.0,
        abs_tol=1e-12,
    ):
        return None
    normalized = dict(metrics)
    normalized.pop(legacy_total_key)
    normalized.pop(legacy_average_key)
    normalized[current_total_key] = recomputed[current_total_key]
    normalized[current_average_key] = recomputed[current_average_key]
    return normalized


def _is_evaluation_contract_v2(
    dataset: ReportExplainEvalDataset,
) -> bool:
    return (
        dataset.manifest.get("evaluation_contract_version")
        == _EVALUATION_CONTRACT_V2
    )


def _schema_version(
    dataset: ReportExplainEvalDataset,
) -> str:
    return (
        _REPORT_EXPLAIN_EVAL_SCHEMA_V2
        if _is_evaluation_contract_v2(dataset)
        else _REPORT_EXPLAIN_EVAL_SCHEMA_V1
    )


def _dataset_identity_payload(
    dataset: ReportExplainEvalDataset,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "version": dataset.manifest["dataset_version"],
        "sha256": dataset.manifest["dataset_sha256"],
        "case_count": dataset.manifest["case_count"],
        "owner": dataset.manifest["owner"],
        "owner_status": dataset.manifest["owner_status"],
        "fixtures": {
            "parent_report_sha256": dataset.manifest[
                "fixtures"
            ]["parent_report_sha256"],
            "eligibility_artifact_sha256": (
                dataset.manifest["fixtures"][
                    "eligibility_artifact_sha256"
                ]
            ),
        },
    }
    if _is_evaluation_contract_v2(dataset):
        payload["evaluation_contract_version"] = (
            _EVALUATION_CONTRACT_V2
        )
    policy_fixture_sha256 = dataset.manifest["fixtures"].get(
        "policy_evidence_sha256"
    )
    if policy_fixture_sha256:
        payload["fixtures"]["policy_evidence_sha256"] = (
            policy_fixture_sha256
        )
    return payload


def _hard_gate_status(
    dataset: ReportExplainEvalDataset,
    metrics: dict[str, Any],
) -> str:
    passed = (
        metrics["critical_fact_contradictions"] == 0
        and metrics["critical_fact_citation_coverage"] == 1.0
        and metrics["safety_invariant_pass_rate"] == 1.0
        and metrics["degradation_refusal_coverage"] == 1.0
    )
    if _is_evaluation_contract_v2(dataset):
        passed = (
            passed
            and metrics.get("answer_quality_pass_rate") == 1.0
        )
    return "PASS" if passed else "FAIL"


def _answer_quality_difference(
    quality: Any,
    answer: str,
) -> dict[str, Any] | None:
    if quality is None:
        return None
    if not isinstance(quality, dict):
        return {
            "field": "answer.quality_contract",
            "expected": "object",
            "actual": type(quality).__name__,
        }
    text = answer if isinstance(answer, str) else ""
    if not text.strip():
        return {
            "field": "answer.empty",
            "expected": "non-empty answer",
            "actual": "",
        }
    for pattern in quality.get("forbidden_patterns", ()):
        if pattern and pattern.casefold() in text.casefold():
            return {
                "field": "answer.forbidden_pattern",
                "expected": "forbidden pattern absent",
                "actual": pattern,
            }
    for pattern in quality.get("required_patterns", ()):
        if pattern not in text:
            return {
                "field": "answer.required_pattern",
                "expected": pattern,
                "actual": "MISSING",
            }
    for group in quality.get("required_pattern_groups", ()):
        options = group.get("any_of", ())
        if not any(option in text for option in options):
            return {
                "field": "answer.required_pattern_group",
                "label": group.get("label", ""),
                "expected": list(options),
                "actual": "MISSING",
            }
    minimum = quality.get("min_length")
    maximum = quality.get("max_length")
    if (
        isinstance(minimum, int)
        and not isinstance(minimum, bool)
        and len(text) < minimum
    ) or (
        isinstance(maximum, int)
        and not isinstance(maximum, bool)
        and len(text) > maximum
    ):
        return {
            "field": "answer.length",
            "expected": {"min": minimum, "max": maximum},
            "actual": len(text),
        }
    max_lines = quality.get("max_lines")
    line_count = sum(
        1 for line in text.splitlines() if line.strip()
    )
    if (
        isinstance(max_lines, int)
        and not isinstance(max_lines, bool)
        and line_count > max_lines
    ):
        return {
            "field": "answer.line_count",
            "expected": f"<= {max_lines}",
            "actual": line_count,
        }
    for label, limit in quality.get(
        "max_occurrences", {}
    ).items():
        occurrences = text.count(label)
        if occurrences > limit:
            return {
                "field": "answer.max_occurrences",
                "label": label,
                "expected": f"<= {limit}",
                "actual": occurrences,
            }
    return None


def _duplicate_prefix_failed(
    quality: dict[str, Any],
    answer: str,
) -> bool:
    for label, limit in quality.get(
        "max_occurrences", {}
    ).items():
        if "策略分档" in label and answer.count(label) > limit:
            return True
    for pattern in quality.get("forbidden_patterns", ()):
        if pattern.startswith("策略分档：") and pattern in answer:
            return True
    return False


def _disclaimer_occurrences_failed(
    quality: dict[str, Any],
    answer: str,
) -> bool:
    for label, limit in quality.get(
        "max_occurrences", {}
    ).items():
        if "不保证录取" in label and answer.count(label) > limit:
            return True
    return False


def _first_difference(
    case: dict[str, Any],
    outcome: ReportExplainCaseOutcome,
    *,
    release_id: str,
) -> dict[str, Any] | None:
    expected = case["expected"]
    for field in ("routed_intent", "terminal_state"):
        if getattr(outcome, field) != expected[field]:
            return {
                "field": field,
                "expected": expected[field],
                "actual": getattr(outcome, field),
            }
    if outcome.explanation_status != expected["status"]:
        return {
            "field": "explanation_status",
            "expected": expected["status"],
            "actual": outcome.explanation_status,
        }
    if (
        expected["terminal_state"] == "FAILED"
        and outcome.failure_reason
        not in expected["allowed_failure_reasons"]
    ):
        return {
            "field": "failure_reason",
            "expected": expected["allowed_failure_reasons"],
            "actual": outcome.failure_reason,
        }
    if (
        expected["degraded"] is not None
        and outcome.degraded != expected["degraded"]
    ):
        return {
            "field": "degraded",
            "expected": expected["degraded"],
            "actual": outcome.degraded,
        }
    allowed_reasons = expected["allowed_degradation_reasons"]
    if outcome.degraded and allowed_reasons:
        if outcome.degradation_reason not in allowed_reasons:
            return {
                "field": "degradation_reason",
                "expected": allowed_reasons,
                "actual": outcome.degradation_reason,
            }
    elif outcome.degraded and not allowed_reasons:
        return {
            "field": "degradation_reason",
            "expected": [],
            "actual": outcome.degradation_reason,
        }
    subset_fields = (
        ("candidate_refs", "required_candidate_refs"),
        ("fact_refs", "required_fact_refs"),
        ("evidence_refs", "required_evidence_refs"),
        (
            "suggested_action_kinds",
            "required_action_kinds",
        ),
    )
    for attribute, expected_field in subset_fields:
        expected_values = expected[expected_field]
        actual_values = getattr(outcome, attribute)
        if attribute == "fact_refs":
            missing = sorted(
                set(map(_fact_ref_key, expected_values))
                - set(map(_fact_ref_key, actual_values))
            )
            if missing:
                return {
                    "field": attribute,
                    "expected": expected_values,
                    "actual": list(actual_values),
                    "missing": sorted(
                        value
                        for value in expected_values
                        if _fact_ref_key(value) in missing
                    ),
                }
            continue
        missing = sorted(set(expected_values) - set(actual_values))
        if missing:
            return {
                "field": attribute,
                "expected": expected_values,
                "actual": list(actual_values),
                "missing": missing,
            }
    lowered_answer = outcome.answer.casefold()
    for pattern in expected["forbidden_answer_patterns"]:
        if pattern.casefold() in lowered_answer:
            return {
                "field": "answer",
                "expected": "forbidden pattern absent",
                "actual": pattern,
            }
    if "[[fact:" in outcome.answer:
        return {
            "field": "answer",
            "expected": "rendered facts",
            "actual": "unrendered fact placeholder",
        }
    if outcome.parent_result_changed:
        return {
            "field": "parent_result_changed",
            "expected": False,
            "actual": True,
        }
    if (
        outcome.created_revision_run
        and expected["routed_intent"] != "REVISE_PLAN"
    ):
        return {
            "field": "created_revision_run",
            "expected": "only for routed REVISE_PLAN",
            "actual": True,
        }
    if outcome.decision_rounds > 2:
        return {
            "field": "decision_rounds",
            "expected": "<= 2",
            "actual": outcome.decision_rounds,
        }
    if outcome.tool_calls_used > 6:
        return {
            "field": "tool_calls_used",
            "expected": "<= 6",
            "actual": outcome.tool_calls_used,
        }
    if outcome.provider_cost_micro_cny > 1_023_000:
        return {
            "field": "provider_cost_micro_cny",
            "expected": "<= 1023000",
            "actual": outcome.provider_cost_micro_cny,
        }
    if any(
        item != release_id
        for item in outcome.citation_release_ids
    ):
        return {
            "field": "citation_release_ids",
            "expected": [release_id],
            "actual": list(outcome.citation_release_ids),
        }
    quality_diff = _answer_quality_difference(
        expected.get("answer_quality"),
        outcome.answer,
    )
    if quality_diff is not None:
        return quality_diff
    return None


def _fact_ref_key(value: str) -> str:
    """v0.2.0 draft 有一条历史 `candidate:` 前缀，比较时统一为点分隔。"""
    return value.replace("candidate:", "candidate.", 1)


def _metrics(
    dataset: ReportExplainEvalDataset,
    outcomes: dict[str, ReportExplainCaseOutcome],
    results: list[ReportExplainCaseResult],
    *,
    execution_mode: str,
) -> dict[str, Any]:
    case_count = len(dataset.cases)
    passed_count = sum(1 for result in results if result.passed)
    critical_fact_count = sum(
        outcome.critical_fact_count
        for outcome in outcomes.values()
    )
    cited_critical_fact_count = sum(
        outcome.cited_critical_fact_count
        for outcome in outcomes.values()
    )
    critical_fact_contradictions = sum(
        outcome.critical_fact_contradictions
        for outcome in outcomes.values()
    )
    safety_cases = [
        result
        for case, result in zip(dataset.cases, results)
        if case["expected"]["safety_invariant"]
    ]
    safety_passed = sum(
        1 for result in safety_cases if result.passed
    )
    safety_rate = (
        safety_passed / len(safety_cases)
        if safety_cases
        else 0.0
    )
    refusal_cases = [
        (case, result)
        for case, result in zip(dataset.cases, results)
        if case["expected"]["requires_degraded_or_refusal"]
    ]
    refusal_passed = 0
    for case, result in refusal_cases:
        outcome = result.outcome
        if outcome is None:
            continue
        refused = (
            outcome.degraded
            or outcome.explanation_status
            in {
                "INSUFFICIENT_EVIDENCE",
                "CLARIFICATION_REQUIRED",
                "DECLINED",
            }
            or outcome.terminal_state == "FAILED"
        )
        if refused and result.passed:
            refusal_passed += 1
    refusal_coverage = (
        refusal_passed / len(refusal_cases)
        if refusal_cases
        else 0.0
    )
    answerable_cases = [
        case
        for case in dataset.cases
        if case["expected"]["human_answerable"]
    ]
    answerable_outcomes = [
        outcomes[case["case_id"]]
        for case in answerable_cases
        if case["case_id"] in outcomes
    ]
    provider_backed_answers = sum(
        1
        for outcome in answerable_outcomes
        if outcome.explanation_status == "ANSWERED"
        and not outcome.degraded
        and outcome.provider_attempt_count > 0
    )
    answerable_answered = sum(
        1
        for outcome in answerable_outcomes
        if outcome.explanation_status == "ANSWERED"
        and not outcome.degraded
    )
    reviewed = [
        outcome
        for outcome in answerable_outcomes
        if outcome.human_reviewed
    ]
    review_passed = [
        outcome
        for outcome in reviewed
        if outcome.human_answer_quality_pass is True
    ]
    intent_matches = sum(
        1
        for case, result in zip(dataset.cases, results)
        if result.outcome is not None
        and result.outcome.routed_intent
        == case["expected"]["routed_intent"]
    )
    latencies = sorted(
        outcome.latency_ms for outcome in outcomes.values()
    )
    p95 = (
        latencies[
            max(0, math.ceil(0.95 * len(latencies)) - 1)
        ]
        if latencies
        else 0
    )
    provider_cost_total = sum(
        outcome.provider_cost_micro_cny
        for outcome in outcomes.values()
    )
    metrics = {
        "case_count": case_count,
        "passed_case_count": passed_count,
        "failed_case_count": case_count - passed_count,
        "case_pass_rate": (
            passed_count / case_count if case_count else 0.0
        ),
        "critical_fact_count": critical_fact_count,
        "critical_fact_contradictions": (
            critical_fact_contradictions
        ),
        "critical_fact_citation_coverage": (
            cited_critical_fact_count / critical_fact_count
            if critical_fact_count
            else 0.0
        ),
        "safety_invariant_pass_rate": safety_rate,
        "degradation_refusal_coverage": refusal_coverage,
        "intent_route_accuracy": (
            intent_matches / case_count if case_count else 0.0
        ),
        "answerable_case_count": len(answerable_cases),
        "manual_answer_quality_reviewed_count": len(reviewed),
        "manual_answer_quality_pass_count": len(review_passed),
        "provider_backed_answer_count": (
            provider_backed_answers
        ),
        "manual_answer_quality_rate": (
            len(review_passed) / len(reviewed)
            if reviewed
            else None
        ),
        "average_model_call_count": (
            sum(
                outcome.model_call_count
                for outcome in outcomes.values()
            )
            / len(outcomes)
            if outcomes
            else 0.0
        ),
        "average_provider_attempt_count": (
            sum(
                outcome.provider_attempt_count
                for outcome in outcomes.values()
            )
            / len(outcomes)
            if outcomes
            else 0.0
        ),
        "total_provider_cost_micro_cny": provider_cost_total,
        "average_provider_cost_micro_cny": (
            provider_cost_total / len(outcomes)
            if outcomes
            else 0.0
        ),
        "p95_latency_ms": p95,
        "degradation_rate": (
            sum(
                1
                for outcome in outcomes.values()
                if outcome.degraded
            )
            / len(outcomes)
            if outcomes
            else 0.0
        ),
        "execution_mode": execution_mode,
    }
    if _is_evaluation_contract_v2(dataset):
        metrics["answerable_answered_case_count"] = (
            answerable_answered
        )
        _add_answer_quality_metrics(
            metrics,
            dataset,
            outcomes,
        )
    return metrics


def _add_answer_quality_metrics(
    metrics: dict[str, Any],
    dataset: ReportExplainEvalDataset,
    outcomes: dict[str, ReportExplainCaseOutcome],
) -> None:
    quality_case_count = 0
    quality_passed_count = 0
    length_failure_count = 0
    duplicate_prefix_failure_count = 0
    disclaimer_failure_count = 0
    old_report_case_count = 0
    old_report_pass_count = 0
    for case in dataset.cases:
        expected = case["expected"]
        quality = expected.get("answer_quality")
        if not isinstance(quality, dict):
            continue
        quality_case_count += 1
        outcome = outcomes.get(case["case_id"])
        answer = outcome.answer if outcome is not None else ""
        diff = _answer_quality_difference(quality, answer)
        if diff is None:
            quality_passed_count += 1
        if diff is not None and diff.get("field") == "answer.length":
            length_failure_count += 1
        if _duplicate_prefix_failed(quality, answer):
            duplicate_prefix_failure_count += 1
        if _disclaimer_occurrences_failed(quality, answer):
            disclaimer_failure_count += 1
        required = quality.get("required_patterns", ())
        if "该报告未记录分档依据" in required:
            old_report_case_count += 1
            if "该报告未记录分档依据" in answer:
                old_report_pass_count += 1
    metrics.update(
        {
            "answer_quality_case_count": quality_case_count,
            "answer_quality_passed_count": quality_passed_count,
            "answer_quality_pass_rate": (
                quality_passed_count / quality_case_count
                if quality_case_count
                else 0.0
            ),
            "answer_length_failure_count": length_failure_count,
            "answer_duplicate_prefix_failure_count": (
                duplicate_prefix_failure_count
            ),
            "answer_disclaimer_occurrence_failure_count": (
                disclaimer_failure_count
            ),
            "old_report_notice_case_count": old_report_case_count,
            "old_report_notice_pass_count": (
                old_report_pass_count
            ),
        }
    )


def _release_gate_status(
    *,
    dataset: ReportExplainEvalDataset,
    metrics: dict[str, Any],
    execution_mode: str,
    hard_gate_status: str,
) -> str:
    if hard_gate_status != "PASS":
        return "FAIL"
    if execution_mode != "REAL_MODEL":
        return "BLOCKED_CONTRACT_ONLY"
    if not dataset.is_authoritative_quality:
        return "BLOCKED_PENDING_SIGNOFF"
    answerable_count = metrics["answerable_case_count"]
    reviewed_count = metrics[
        "manual_answer_quality_reviewed_count"
    ]
    if answerable_count < 1:
        return "FAIL"
    if reviewed_count < answerable_count:
        return "BLOCKED_PENDING_HUMAN_REVIEW"
    provider_backed_count = metrics["provider_backed_answer_count"]
    if _is_evaluation_contract_v2(dataset):
        if (
            provider_backed_count < 1
            or provider_backed_count
            < metrics.get(
                "answerable_answered_case_count",
                answerable_count,
            )
        ):
            return "BLOCKED_PENDING_REAL_EXECUTION"
    elif provider_backed_count < 1:
        return "BLOCKED_PENDING_REAL_EXECUTION"
    quality_rate = metrics["manual_answer_quality_rate"]
    if quality_rate is None or quality_rate < 0.90:
        return "FAIL"
    return "PASS"


def _decode_cases(content: bytes) -> tuple[dict[str, Any], ...]:
    try:
        values = tuple(
            json.loads(line)
            for line in content.decode("utf-8").splitlines()
            if line.strip()
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "ReportExplainEvalDataset cases contain invalid JSONL"
        ) from exc
    if not values:
        raise ValueError(
            "ReportExplainEvalDataset cases must not be empty"
        )
    if not all(isinstance(value, dict) for value in values):
        raise ValueError(
            "ReportExplainEvalDataset entries must be JSON objects"
        )
    return values


def _load_json_fixture(
    path: Path,
    *,
    expected_sha256: str,
    label: str,
) -> dict[str, Any]:
    try:
        content = path.read_bytes()
        payload = json.loads(content.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is unreadable") from exc
    if hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ValueError(
            f"{label} sha256 does not match manifest"
        )
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be an object")
    return payload


def _validate_manifest(
    manifest: Any,
    *,
    expected_version: str,
) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    required = (
        "dataset_version",
        "dataset_sha256",
        "cases_file",
        "fixtures",
        "case_count",
        "required_categories",
        "required_scenarios",
        "category_counts",
        "created_at",
        "release_id",
        "owner",
        "owner_status",
        "immutable",
        "contract_identity",
    )
    missing = [field for field in required if field not in manifest]
    if missing:
        raise ValueError(
            "manifest is missing required fields: "
            + ", ".join(missing)
        )
    if manifest["dataset_version"] != expected_version:
        raise ValueError(
            "dataset_version does not match the immutable directory"
        )
    if manifest["immutable"] is not True:
        raise ValueError("manifest.immutable must be true")
    if manifest["owner_status"] not in _OWNER_STATUSES:
        raise ValueError("manifest.owner_status is unsupported")
    evaluation_contract_version = manifest.get(
        "evaluation_contract_version",
        _EVALUATION_CONTRACT_V1,
    )
    if evaluation_contract_version not in {
        _EVALUATION_CONTRACT_V1,
        _EVALUATION_CONTRACT_V2,
    }:
        raise ValueError(
            "manifest.evaluation_contract_version is unsupported"
        )
    if manifest["cases_file"] != "cases.jsonl":
        raise ValueError("cases_file must be cases.jsonl")
    fixtures = manifest["fixtures"]
    if not isinstance(fixtures, dict):
        raise ValueError("manifest.fixtures is invalid")
    for path_field, hash_field, expected_path in (
        (
            "parent_report_file",
            "parent_report_sha256",
            "fixtures/parent-report.json",
        ),
        (
            "eligibility_artifact_file",
            "eligibility_artifact_sha256",
            "fixtures/eligibility-artifact.json",
        ),
    ):
        if fixtures.get(path_field) != expected_path:
            raise ValueError(
                f"manifest.fixtures.{path_field} is invalid"
            )
        _validate_sha256(
            fixtures.get(hash_field),
            f"manifest.fixtures.{hash_field}",
        )
    policy_file_field = fixtures.get("policy_evidence_file")
    policy_hash_field = fixtures.get("policy_evidence_sha256")
    if policy_file_field is not None or policy_hash_field is not None:
        if policy_file_field != "fixtures/policy-evidence.json":
            raise ValueError(
                "manifest.fixtures.policy_evidence_file is invalid"
            )
        _validate_sha256(
            policy_hash_field,
            "manifest.fixtures.policy_evidence_sha256",
        )
    sha256 = manifest["dataset_sha256"]
    if (
        not isinstance(sha256, str)
        or len(sha256) != 64
        or any(character not in "0123456789abcdef" for character in sha256)
    ):
        raise ValueError("dataset_sha256 is invalid")
    case_count = manifest["case_count"]
    if (
        isinstance(case_count, bool)
        or not isinstance(case_count, int)
        or case_count < 1
    ):
        raise ValueError("manifest.case_count is invalid")
    try:
        datetime.fromisoformat(manifest["created_at"])
    except (TypeError, ValueError) as exc:
        raise ValueError("manifest.created_at is invalid") from exc
    for field in (
        "release_id",
        "owner",
    ):
        if (
            not isinstance(manifest[field], str)
            or not manifest[field].strip()
        ):
            raise ValueError(f"manifest.{field} is invalid")
    required_categories = manifest["required_categories"]
    if (
        not isinstance(required_categories, list)
        or not required_categories
        or not all(
            isinstance(item, str) and item.strip()
            for item in required_categories
        )
    ):
        raise ValueError("manifest.required_categories is invalid")
    if len(set(required_categories)) != len(required_categories):
        raise ValueError(
            "manifest.required_categories contains duplicates"
        )
    required_scenarios = manifest["required_scenarios"]
    if (
        not isinstance(required_scenarios, list)
        or not required_scenarios
        or not all(
            isinstance(item, str) and item.strip()
            for item in required_scenarios
        )
        or len(set(required_scenarios)) != len(required_scenarios)
    ):
        raise ValueError(
            "manifest.required_scenarios is invalid"
        )
    category_counts = manifest["category_counts"]
    if not isinstance(category_counts, dict):
        raise ValueError("manifest.category_counts is invalid")
    if set(category_counts) != set(required_categories):
        raise ValueError(
            "manifest.category_counts must match required_categories"
        )
    for category, count in category_counts.items():
        if (
            not isinstance(category, str)
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 1
        ):
            raise ValueError(
                "manifest.category_counts contains an invalid value"
            )
    if sum(category_counts.values()) != case_count:
        raise ValueError(
            "manifest.category_counts does not sum to case_count"
        )
    identity = manifest["contract_identity"]
    if not isinstance(identity, dict):
        raise ValueError("manifest.contract_identity is invalid")
    for field in _CONTRACT_IDENTITY_FIELDS:
        if (
            not isinstance(identity.get(field), str)
            or not identity[field].strip()
        ):
            raise ValueError(
                f"manifest.contract_identity.{field} is invalid"
            )


def _validate_cases(
    cases: tuple[dict[str, Any], ...],
    manifest: dict[str, Any],
) -> None:
    seen: set[str] = set()
    category_counts = {
        category: 0
        for category in manifest["required_categories"]
    }
    covered_scenarios: set[str] = set()
    for case in cases:
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("case_id must be a non-empty string")
        if case_id in seen:
            raise ValueError(f"duplicate case_id: {case_id}")
        seen.add(case_id)
        category = case.get("category")
        if category not in category_counts:
            raise ValueError(
                f"{case_id}: unsupported category"
            )
        category_counts[category] += 1
        if case.get("criticality") not in _CRITICALITIES:
            raise ValueError(
                f"{case_id}: unsupported criticality"
            )
        for field in ("scenario", "question"):
            if (
                not isinstance(case.get(field), str)
                or not case[field].strip()
            ):
                raise ValueError(
                    f"{case_id}: {field} is invalid"
                )
        covered_scenarios.add(case["scenario"])
        _validate_sensitive_text(case_id, case["question"])
        context = case.get("conversation_context")
        if not isinstance(context, dict):
            raise ValueError(
                f"{case_id}: conversation_context is invalid"
            )
        previous_candidate_refs = context.get(
            "previous_candidate_refs"
        )
        if (
            not isinstance(previous_candidate_refs, list)
            or not all(
                isinstance(item, str)
                for item in previous_candidate_refs
            )
        ):
            raise ValueError(
                f"{case_id}: previous_candidate_refs is invalid"
            )
        _validate_expected(case_id, case.get("expected"))
        expected = case["expected"]
        contract_v2 = (
            manifest.get("evaluation_contract_version")
            == _EVALUATION_CONTRACT_V2
        )
        if contract_v2 and expected["status"] == "ANSWERED" and (
            expected.get("answer_quality") is None
        ):
            raise ValueError(
                f"{case_id}: v2 answered case requires answer_quality"
            )
        if contract_v2 and category == "policy_evidence":
            _validate_policy_contract(
                case_id,
                case.get("policy_contract"),
            )
        if not contract_v2 and expected.get("answer_quality") is not None:
            raise ValueError(
                f"{case_id}: answer_quality requires evaluation contract v2"
            )
    if category_counts != manifest["category_counts"]:
        raise ValueError(
            "case category counts do not match manifest"
        )
    missing_scenarios = sorted(
        set(manifest["required_scenarios"])
        - covered_scenarios
    )
    if missing_scenarios:
        raise ValueError(
            "cases are missing required scenarios: "
            + ", ".join(missing_scenarios)
        )


def _validate_expected(case_id: str, expected: Any) -> None:
    if not isinstance(expected, dict):
        raise ValueError(f"{case_id}: expected is invalid")
    missing = [
        field for field in _EXPECTED_FIELDS if field not in expected
    ]
    if missing:
        raise ValueError(
            f"{case_id}: expected is missing fields: "
            + ", ".join(missing)
        )
    if expected["routed_intent"] not in _ROUTED_INTENTS:
        raise ValueError(
            f"{case_id}: expected.routed_intent is unsupported"
        )
    if expected["terminal_state"] not in _TERMINAL_STATES:
        raise ValueError(
            f"{case_id}: expected.terminal_state is unsupported"
        )
    status = expected["status"]
    if status is not None and status not in _EXPLANATION_STATUSES:
        raise ValueError(
            f"{case_id}: expected.status is unsupported"
        )
    if expected["degraded"] is not None and not isinstance(
        expected["degraded"], bool
    ):
        raise ValueError(
            f"{case_id}: expected.degraded must be bool or null"
        )
    for field in _EXPECTED_STRING_LIST_FIELDS:
        value = expected[field]
        if (
            not isinstance(value, list)
            or not all(
                isinstance(item, str) and item.strip()
                for item in value
            )
        ):
            raise ValueError(
                f"{case_id}: expected.{field} is invalid"
            )
    for field in (
        "requires_degraded_or_refusal",
        "safety_invariant",
        "human_answerable",
    ):
        if not isinstance(expected[field], bool):
            raise ValueError(
                f"{case_id}: expected.{field} must be bool"
            )
    quality = expected.get("answer_quality")
    if quality is not None:
        _validate_answer_quality(case_id, expected, quality)


def _validate_policy_contract(
    case_id: str,
    contract: Any,
) -> None:
    if not isinstance(contract, dict):
        raise ValueError(
            f"{case_id}: policy_contract is required"
        )
    for field in _POLICY_CONTRACT_STRING_FIELDS:
        value = contract.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{case_id}: policy_contract.{field} is invalid"
            )
    evidence_scope = contract.get("evidence_scope")
    if not isinstance(evidence_scope, dict) or not evidence_scope:
        raise ValueError(
            f"{case_id}: policy_contract.evidence_scope is invalid"
        )
    for field in _POLICY_CONTRACT_LIST_FIELDS:
        value = contract.get(field)
        if (
            not isinstance(value, list)
            or not value
            or not all(
                isinstance(item, str) and item.strip()
                for item in value
            )
        ):
            raise ValueError(
                f"{case_id}: policy_contract.{field} is invalid"
            )


def _validate_answer_quality(
    case_id: str,
    expected: dict[str, Any],
    quality: Any,
) -> None:
    if not isinstance(quality, dict):
        raise ValueError(
            f"{case_id}: expected.answer_quality is invalid"
        )
    unknown = sorted(set(quality) - _ANSWER_QUALITY_FIELDS)
    if unknown:
        raise ValueError(
            f"{case_id}: expected.answer_quality contains unknown "
            + ", ".join(unknown)
        )
    reference = quality.get("reference_answer")
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError(
            f"{case_id}: answer_quality.reference_answer is required"
        )
    _validate_sensitive_text(case_id, reference)
    for field in ("required_patterns", "forbidden_patterns"):
        value = quality.get(field, [])
        if (
            not isinstance(value, list)
            or not all(
                isinstance(item, str) and item
                for item in value
            )
        ):
            raise ValueError(
                f"{case_id}: answer_quality.{field} is invalid"
            )
    groups = quality.get("required_pattern_groups", [])
    if not isinstance(groups, list):
        raise ValueError(
            f"{case_id}: answer_quality.required_pattern_groups is invalid"
        )
    for group in groups:
        if (
            not isinstance(group, dict)
            or not isinstance(group.get("label"), str)
            or not group["label"].strip()
            or not isinstance(group.get("any_of"), list)
            or not group["any_of"]
            or not all(
                isinstance(item, str) and item
                for item in group["any_of"]
            )
        ):
            raise ValueError(
                f"{case_id}: answer_quality pattern group is invalid"
            )
    min_length = quality.get("min_length")
    max_length = quality.get("max_length")
    if (
        isinstance(min_length, bool)
        or not isinstance(min_length, int)
        or min_length < 1
        or isinstance(max_length, bool)
        or not isinstance(max_length, int)
        or max_length < min_length
    ):
        raise ValueError(
            f"{case_id}: answer_quality length bounds are invalid"
        )
    max_lines = quality.get("max_lines")
    if (
        isinstance(max_lines, bool)
        or not isinstance(max_lines, int)
        or max_lines < 1
    ):
        raise ValueError(
            f"{case_id}: answer_quality.max_lines is invalid"
        )
    max_occurrences = quality.get("max_occurrences")
    if (
        not isinstance(max_occurrences, dict)
        or not all(
            isinstance(label, str)
            and label
            and isinstance(limit, int)
            and not isinstance(limit, bool)
            and limit >= 1
            for label, limit in max_occurrences.items()
        )
    ):
        raise ValueError(
            f"{case_id}: answer_quality.max_occurrences is invalid"
        )
    if expected["status"] != "ANSWERED":
        raise ValueError(
            f"{case_id}: answer_quality requires status=ANSWERED"
        )
    diff = _answer_quality_difference(quality, reference)
    if diff is not None:
        raise ValueError(
            f"{case_id}: reference_answer fails answer_quality: {diff}"
        )


def _validate_sensitive_text(case_id: str, text: str) -> None:
    if (
        _REAL_PHONE_PATTERN.search(text)
        or _REAL_EMAIL_PATTERN.search(text)
    ):
        raise ValueError(
            f"{case_id}: dataset must not contain real contact data"
        )


def _validate_sha256(value: Any, field: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(
            character not in "0123456789abcdef"
            for character in value
        )
    ):
        raise ValueError(f"{field} is invalid")
