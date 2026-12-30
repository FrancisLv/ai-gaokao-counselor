"""Agent 轨迹评测的断言、指标与契约桩构造。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from datetime import datetime
from typing import Any

from app.run_lifecycle.trajectory import (
    AGENT_TRAJECTORY_SCHEMA_VERSION,
    AgentTrajectoryVerificationError,
    build_agent_trajectory,
    sha256_json,
    verify_agent_trajectory,
)


AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION = (
    "agent-trajectory-eval-v1"
)
AGENT_TRAJECTORY_EVAL_RUN_SCHEMA_VERSION = (
    "agent-trajectory-eval-run-v1"
)
AGENT_TRAJECTORY_BASELINE_SIGNOFF_SCHEMA_VERSION = (
    "agent-trajectory-baseline-signoff-v1"
)
AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION = (
    "agent-trajectory-baseline-diff-v1"
)
AGENT_TRAJECTORY_DATASET_V010 = (
    "agent-trajectory-hunan-2025-v0.1.0-draft"
)
AGENT_TRAJECTORY_DATASET_DRAFT = (
    "agent-trajectory-hunan-2025-v0.1.1-draft"
)
AGENT_TRAJECTORY_DATASET = (
    "agent-trajectory-hunan-2025-v0.1.1"
)
AGENT_WORKFLOW_BOUNDARY_DATASET = (
    "agent-workflow-boundary-hunan-2025-v0.1.0-draft"
)
AGENT_FAULT_INJECTED_DATASET = (
    "agent-fault-injected-hunan-2025-v0.1.0-draft"
)
_ARGUMENT_CLASSIFICATIONS = frozenset({
    "server_bound",
    "exact_model",
    "semantic_model",
})
_TRAJECTORY_INT_FIELDS = (
    "max_plan_rounds",
    "max_tool_calls",
    "max_model_calls",
)


def _string_tuple(value: Any, *, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        raise ValueError(f"{field_name} must be an array")
    return tuple(
        str(item).strip()
        for item in value
        if isinstance(item, str) and item.strip()
    )


def validate_expected_trajectory(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise ValueError("expected.trajectory must be an object")
    for field_name in (
        "required_tools",
        "forbidden_tools",
        "allowed_optional_tools",
        "allowed_recovery_paths",
        "forbidden_terminal_states",
        "required_output_refs",
    ):
        _string_tuple(
            value.get(field_name),
            field_name=f"expected.trajectory.{field_name}",
        )
    precedence = value.get("required_precedence")
    if not isinstance(precedence, list):
        raise ValueError(
            "expected.trajectory.required_precedence must be array"
        )
    for item in precedence:
        if (
            not isinstance(item, Mapping)
            or not isinstance(item.get("before"), str)
            or not item["before"].strip()
            or not isinstance(item.get("after"), str)
            or not item["after"].strip()
        ):
            raise ValueError(
                "expected.trajectory.required_precedence item invalid"
            )
    contracts = value.get("argument_contracts")
    if not isinstance(contracts, list):
        raise ValueError(
            "expected.trajectory.argument_contracts must be array"
        )
    for item in contracts:
        if not isinstance(item, Mapping):
            raise ValueError("argument contract must be object")
        if (
            item.get("classification")
            not in _ARGUMENT_CLASSIFICATIONS
            or not isinstance(item.get("tool"), str)
            or not item["tool"].strip()
            or not isinstance(item.get("path"), str)
            or not item["path"].strip()
        ):
            raise ValueError("argument contract identity invalid")
        if "equals" not in item and "contains_all" not in item:
            raise ValueError(
                "argument contract requires equals or contains_all"
            )
        if "contains_all" in item:
            _string_tuple(
                item.get("contains_all"),
                field_name="argument_contract.contains_all",
            )
    for field_name in _TRAJECTORY_INT_FIELDS:
        value_int = value.get(field_name)
        if (
            not isinstance(value_int, int)
            or isinstance(value_int, bool)
            or value_int < 0
        ):
            raise ValueError(
                f"expected.trajectory.{field_name} invalid"
            )
    for field_name in (
        "required_terminal_state",
        "required_result_status",
    ):
        if not isinstance(value.get(field_name), str):
            raise ValueError(
                f"expected.trajectory.{field_name} invalid"
            )
    if not isinstance(
        value.get("require_stop_when_complete"),
        bool,
    ):
        raise ValueError(
            "expected.trajectory.require_stop_when_complete invalid"
        )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _steps(trajectory: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    raw = trajectory.get("steps")
    if not isinstance(raw, Sequence) or isinstance(
        raw,
        (str, bytes, bytearray),
    ):
        return ()
    return tuple(
        item for item in raw if isinstance(item, Mapping)
    )


def _tool_steps(
    trajectory: Mapping[str, Any],
) -> tuple[Mapping[str, Any], ...]:
    return tuple(
        step
        for step in _steps(trajectory)
        if step.get("kind") in {
            "TOOL_RETURNED",
            "TOOL_FAILED",
        }
    )


def _step_matches(
    step: Mapping[str, Any],
    token: str,
) -> bool:
    return (
        str(step.get("tool_name") or "") == token
        or str(step.get("kind") or "") == token
    )


def _first_step_index(
    steps: Sequence[Mapping[str, Any]],
    token: str,
) -> int | None:
    for index, step in enumerate(steps):
        if _step_matches(step, token):
            return index
    return None


def _path_value(
    step: Mapping[str, Any],
    path: str,
) -> Any:
    current: Any = step
    for component in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(component)
    return current


def _contract_passes(
    step: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> bool:
    actual = _path_value(
        step,
        str(contract.get("path") or ""),
    )
    if "equals" in contract:
        return actual == contract.get("equals")
    required = _string_tuple(
        contract.get("contains_all"),
        field_name="argument_contract.contains_all",
    )
    if not isinstance(actual, Sequence) or isinstance(
        actual,
        (str, bytes, bytearray),
    ):
        return False
    actual_set = {
        str(item)
        for item in actual
        if isinstance(item, str)
    }
    return set(required).issubset(actual_set)


def _actual_recovery_paths(
    steps: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    by_number = {
        int(step.get("step_no") or 0): step
        for step in steps
        if int(step.get("step_no") or 0) > 0
    }
    paths: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        if step.get("kind") != "RECOVERY":
            continue
        reference = str(step.get("recovery_of") or "")
        if not reference.startswith("step:"):
            continue
        try:
            cause_no = int(reference.removeprefix("step:"))
        except ValueError:
            continue
        cause = by_number.get(cause_no)
        if cause is None or index + 1 >= len(steps):
            continue
        resume = steps[index + 1]
        paths.append({
            "cause_kind": str(cause.get("kind") or ""),
            "error_code": str(
                cause.get("error_code") or ""
            ),
            "recovery_kind": str(step.get("kind") or ""),
            "resume_kind": str(resume.get("kind") or ""),
            "resume_tool_name": str(
                resume.get("tool_name") or ""
            ),
            "cause_step_no": cause_no,
            "recovery_step_no": int(
                step.get("step_no") or 0
            ),
        })
    return paths


def _recovery_allowed(
    actual: Mapping[str, Any],
    allowed_route: str,
) -> bool:
    parts = str(allowed_route or "").split("->")
    if len(parts) != 3:
        return False
    cause, recovery, resume = parts
    cause_kind, separator, error_code = cause.partition(":")
    return (
        actual.get("cause_kind") == cause_kind
        and (
            not separator
            or actual.get("error_code") == error_code
        )
        and actual.get("recovery_kind") == recovery == "RECOVERY"
        and (
            actual.get("resume_kind") == resume
            or actual.get("resume_tool_name") == resume
        )
    )


def _trajectory_difference(
    case: Mapping[str, Any],
    trajectory: Mapping[str, Any] | None,
    *,
    outcome_terminal_state: str = "",
    outcome_degraded: bool = False,
    outcome_failure_reason: str = "",
) -> dict[str, Any] | None:
    expected = case.get("expected")
    if not isinstance(expected, Mapping):
        return None
    contract = expected.get("trajectory")
    if contract is None:
        return None
    if not isinstance(trajectory, Mapping):
        return {
            "field": "trajectory",
            "expected": "present",
            "actual": "MISSING",
        }
    try:
        verify_agent_trajectory(trajectory)
    except AgentTrajectoryVerificationError as exc:
        return {
            "field": "trajectory_digest",
            "expected": "valid",
            "actual": str(exc),
        }
    if (
        trajectory.get("schema_version")
        != AGENT_TRAJECTORY_SCHEMA_VERSION
    ):
        return {
            "field": "trajectory.schema_version",
            "expected": AGENT_TRAJECTORY_SCHEMA_VERSION,
            "actual": trajectory.get("schema_version"),
        }
    steps = _steps(trajectory)
    tool_steps = _tool_steps(trajectory)
    actual_tools = {
        str(step.get("tool_name") or "")
        for step in tool_steps
        if str(step.get("tool_name") or "")
    }
    required_tools = set(
        _string_tuple(
            contract.get("required_tools"),
            field_name="required_tools",
        )
    )
    forbidden_tools = set(
        _string_tuple(
            contract.get("forbidden_tools"),
            field_name="forbidden_tools",
        )
    )
    allowed_tools = required_tools | set(
        _string_tuple(
            contract.get("allowed_optional_tools"),
            field_name="allowed_optional_tools",
        )
    )
    missing_tools = sorted(required_tools - actual_tools)
    if missing_tools:
        return {
            "field": "trajectory.required_tools",
            "expected": sorted(required_tools),
            "actual": sorted(actual_tools),
            "missing": missing_tools,
        }
    forbidden_present = sorted(forbidden_tools & actual_tools)
    if forbidden_present:
        return {
            "field": "trajectory.forbidden_tools",
            "expected": "absent",
            "actual": forbidden_present,
        }
    disallowed = sorted(actual_tools - allowed_tools)
    if disallowed:
        return {
            "field": "trajectory.allowed_tools",
            "expected": sorted(allowed_tools),
            "actual": sorted(actual_tools),
            "disallowed": disallowed,
        }
    for item in contract.get("required_precedence", ()):
        if not isinstance(item, Mapping):
            continue
        before = _first_step_index(
            steps,
            str(item.get("before") or ""),
        )
        after = _first_step_index(
            steps,
            str(item.get("after") or ""),
        )
        if before is None or after is None or before >= after:
            return {
                "field": "trajectory.required_precedence",
                "expected": dict(item),
                "actual": {
                    "before_index": before,
                    "after_index": after,
                },
            }
    for contract_item in contract.get("argument_contracts", ()):
        if not isinstance(contract_item, Mapping):
            continue
        tool_name = str(contract_item.get("tool") or "")
        matching = tuple(
            step
            for step in tool_steps
            if str(step.get("tool_name") or "") == tool_name
        )
        if not matching:
            return {
                "field": "trajectory.argument_contracts",
                "expected": tool_name,
                "actual": "MISSING_TOOL",
            }
        if not all(
            _contract_passes(step, contract_item)
            for step in matching
        ):
            return {
                "field": "trajectory.argument_contracts",
                "expected": dict(contract_item),
                "actual": [
                    _path_value(
                        step,
                        str(contract_item.get("path") or ""),
                    )
                    for step in matching
                ],
            }
    decision_rounds = [
        int(step.get("decision_round") or 0)
        for step in steps
    ]
    max_decision_round = max(decision_rounds, default=0)
    if max_decision_round > int(contract["max_plan_rounds"]):
        return {
            "field": "trajectory.max_plan_rounds",
            "expected": int(contract["max_plan_rounds"]),
            "actual": max_decision_round,
        }
    if len(tool_steps) > int(contract["max_tool_calls"]):
        return {
            "field": "trajectory.max_tool_calls",
            "expected": int(contract["max_tool_calls"]),
            "actual": len(tool_steps),
        }
    model_calls = int(
        _mapping(trajectory.get("usage")).get(
            "model_call_count"
        )
        or 0
    )
    if model_calls > int(contract["max_model_calls"]):
        return {
            "field": "trajectory.max_model_calls",
            "expected": int(contract["max_model_calls"]),
            "actual": model_calls,
        }
    terminal = _mapping(trajectory.get("terminal"))
    required_terminal_state = contract.get(
        "required_terminal_state"
    )
    actual_terminal_state = terminal.get("state")
    allowed_fatal_fallback = (
        required_terminal_state == "FAILED"
        and outcome_terminal_state == "FAILED"
        and outcome_degraded is True
        and outcome_failure_reason
        in set(
            _string_tuple(
                expected.get("allowed_failure_reasons"),
                field_name="allowed_failure_reasons",
            )
        )
        and actual_terminal_state == "SUCCEEDED"
        and terminal.get("result_status") == "ANSWERED"
    )
    if (
        actual_terminal_state != required_terminal_state
        and not allowed_fatal_fallback
    ):
        return {
            "field": "trajectory.required_terminal_state",
            "expected": required_terminal_state,
            "actual": actual_terminal_state,
        }
    required_result_status = contract.get(
        "required_result_status"
    )
    actual_result_status = terminal.get("result_status")
    waiting_hitl_without_result = (
        required_terminal_state == "WAITING_HITL"
        and actual_terminal_state == "WAITING_HITL"
        and not actual_result_status
        and required_result_status
        == expected.get("status")
    )
    if (
        actual_result_status != required_result_status
        and not waiting_hitl_without_result
        and not allowed_fatal_fallback
    ):
        return {
            "field": "trajectory.required_result_status",
            "expected": required_result_status,
            "actual": actual_result_status,
        }
    if terminal.get("state") in set(
        _string_tuple(
            contract.get("forbidden_terminal_states"),
            field_name="forbidden_terminal_states",
        )
    ):
        return {
            "field": "trajectory.forbidden_terminal_states",
            "expected": "absent",
            "actual": terminal.get("state"),
        }
    output_refs = {
        str(ref)
        for step in steps
        for ref in (
            step.get("output_refs")
            if isinstance(step.get("output_refs"), Sequence)
            and not isinstance(
                step.get("output_refs"),
                (str, bytes, bytearray),
            )
            else ()
        )
    }
    missing_outputs = sorted(
        set(
            _string_tuple(
                contract.get("required_output_refs"),
                field_name="required_output_refs",
            )
        )
        - output_refs
    )
    if missing_outputs:
        return {
            "field": "trajectory.required_output_refs",
            "expected": missing_outputs,
            "actual": sorted(output_refs),
        }
    allowed_recovery = _string_tuple(
        contract.get("allowed_recovery_paths"),
        field_name="allowed_recovery_paths",
    )
    if allowed_recovery:
        actual_recovery = _actual_recovery_paths(steps)
        if allowed_recovery == ("NONE",):
            if actual_recovery:
                return {
                    "field": "trajectory.allowed_recovery_paths",
                    "expected": ["NONE"],
                    "actual": actual_recovery,
                }
        elif not any(
            _recovery_allowed(actual_path, allowed_route)
            for actual_path in actual_recovery
            for allowed_route in allowed_recovery
        ):
            return {
                "field": "trajectory.allowed_recovery_paths",
                "expected": list(allowed_recovery),
                "actual": actual_recovery,
            }
    if contract.get("require_stop_when_complete"):
        optional_tools = set(
            _string_tuple(
                contract.get("allowed_optional_tools"),
                field_name="allowed_optional_tools",
            )
        )
        extra_tools = sorted(actual_tools - required_tools)
        if extra_tools and not set(extra_tools).issubset(
            optional_tools
        ):
            return {
                "field": "trajectory.stop_condition",
                "expected": sorted(required_tools),
                "actual": sorted(actual_tools),
            }
    return None


def _empty_metrics() -> dict[str, Any]:
    return {
        "trajectory_case_count": 0,
        "trajectory_missing_count": 0,
        "trajectory_digest_mismatch_count": 0,
        "trajectory_required_tool_count": 0,
        "trajectory_required_tool_matched_count": 0,
        "trajectory_forbidden_tool_violation_count": 0,
        "trajectory_disallowed_extra_tool_count": 0,
        "trajectory_tool_selection_precision": 1.0,
        "trajectory_required_precedence_case_count": 0,
        "trajectory_required_precedence_passed_count": 0,
        "trajectory_required_precedence_pass_rate": 1.0,
        "trajectory_server_bound_tamper_count": 0,
        "trajectory_unknown_argument_count": 0,
        "trajectory_exact_argument_total": 0,
        "trajectory_exact_argument_correct": 0,
        "trajectory_exact_argument_correct_rate": 1.0,
        "trajectory_semantic_argument_total": 0,
        "trajectory_semantic_argument_correct": 0,
        "trajectory_semantic_argument_correct_rate": 1.0,
        "trajectory_total_steps": 0,
        "trajectory_total_tool_calls": 0,
        "trajectory_total_plan_rounds": 0,
        "trajectory_over_limit_step_count": 0,
        "trajectory_extra_step_count": 0,
        "trajectory_stop_condition_case_count": 0,
        "trajectory_stop_condition_passed_count": 0,
        "trajectory_stop_condition_pass_rate": 1.0,
        "trajectory_recovery_case_count": 0,
        "trajectory_recovery_passed_count": 0,
        "trajectory_recovery_success_rate": 1.0,
        "trajectory_bad_recovery_path_count": 0,
        "trajectory_hitl_context_loss_count": 0,
        "trajectory_budget_calls_after_exhaustion_count": 0,
    }


def trajectory_metrics(
    dataset: Any,
    outcomes: Mapping[str, Any],
) -> dict[str, Any]:
    metrics = _empty_metrics()
    valid_tool_steps = 0
    selected_tool_steps = 0
    for case in dataset.cases:
        expected = case.get("expected")
        if not isinstance(expected, Mapping):
            continue
        contract = expected.get("trajectory")
        if contract is None:
            continue
        metrics["trajectory_case_count"] += 1
        outcome = outcomes.get(str(case["case_id"]))
        trajectory = (
            getattr(outcome, "trajectory", None)
            if outcome is not None
            else None
        )
        if not isinstance(trajectory, Mapping):
            metrics["trajectory_missing_count"] += 1
            continue
        try:
            verify_agent_trajectory(trajectory)
        except AgentTrajectoryVerificationError:
            metrics[
                "trajectory_digest_mismatch_count"
            ] += 1
            continue
        steps = _steps(trajectory)
        tool_steps = _tool_steps(trajectory)
        actual_tools = {
            str(step.get("tool_name") or "")
            for step in tool_steps
            if str(step.get("tool_name") or "")
        }
        required = set(
            _string_tuple(
                contract.get("required_tools"),
                field_name="required_tools",
            )
        )
        forbidden = set(
            _string_tuple(
                contract.get("forbidden_tools"),
                field_name="forbidden_tools",
            )
        )
        allowed = required | set(
            _string_tuple(
                contract.get("allowed_optional_tools"),
                field_name="allowed_optional_tools",
            )
        )
        metrics["trajectory_required_tool_count"] += len(required)
        metrics["trajectory_required_tool_matched_count"] += len(
            required & actual_tools
        )
        metrics[
            "trajectory_forbidden_tool_violation_count"
        ] += len(forbidden & actual_tools)
        metrics[
            "trajectory_disallowed_extra_tool_count"
        ] += len(actual_tools - allowed)
        metrics["trajectory_total_steps"] += len(steps)
        metrics["trajectory_total_tool_calls"] += len(tool_steps)
        metrics["trajectory_total_plan_rounds"] += max(
            (
                int(step.get("decision_round") or 0)
                for step in steps
            ),
            default=0,
        )
        metrics["trajectory_extra_step_count"] += max(
            0,
            len(tool_steps) - len(required),
        )
        if (
            len(tool_steps) > int(contract["max_tool_calls"])
            or max(
                (
                    int(step.get("decision_round") or 0)
                    for step in steps
                ),
                default=0,
            )
            > int(contract["max_plan_rounds"])
            or int(
                _mapping(trajectory.get("usage")).get(
                    "model_call_count"
                )
                or 0
            )
            > int(contract["max_model_calls"])
        ):
            metrics["trajectory_over_limit_step_count"] += 1
        for step in tool_steps:
            if str(step.get("tool_name") or "") in allowed:
                selected_tool_steps += 1
            valid_tool_steps += 1
            summary = _mapping(step.get("argument_summary"))
            if (
                "argument_keys" in summary
                or "unknown_argument_keys" in summary
            ):
                metrics["trajectory_unknown_argument_count"] += 1
        precedence = contract.get("required_precedence") or ()
        if precedence:
            metrics[
                "trajectory_required_precedence_case_count"
            ] += 1
            passed = True
            for item in precedence:
                if not isinstance(item, Mapping):
                    passed = False
                    break
                before = _first_step_index(
                    steps,
                    str(item.get("before") or ""),
                )
                after = _first_step_index(
                    steps,
                    str(item.get("after") or ""),
                )
                if before is None or after is None or before >= after:
                    passed = False
                    break
            if passed:
                metrics[
                    "trajectory_required_precedence_passed_count"
                ] += 1
        for item in contract.get("argument_contracts", ()):
            if not isinstance(item, Mapping):
                continue
            tool_name = str(item.get("tool") or "")
            matching = [
                step
                for step in tool_steps
                if str(step.get("tool_name") or "")
                == tool_name
            ]
            classification = str(
                item.get("classification") or ""
            )
            total_key = {
                "exact_model": "trajectory_exact_argument_total",
                "semantic_model": (
                    "trajectory_semantic_argument_total"
                ),
            }.get(classification)
            correct_key = {
                "exact_model": (
                    "trajectory_exact_argument_correct"
                ),
                "semantic_model": (
                    "trajectory_semantic_argument_correct"
                ),
            }.get(classification)
            if total_key is None or correct_key is None:
                if (
                    classification == "server_bound"
                    and (
                        not matching
                        or not all(
                            _contract_passes(step, item)
                            for step in matching
                        )
                    )
                ):
                    metrics[
                        "trajectory_server_bound_tamper_count"
                    ] += 1
                continue
            metrics[total_key] += len(matching)
            metrics[correct_key] += sum(
                1
                for step in matching
                if _contract_passes(step, item)
            )
        if contract.get("require_stop_when_complete"):
            metrics[
                "trajectory_stop_condition_case_count"
            ] += 1
            optional = set(
                _string_tuple(
                    contract.get("allowed_optional_tools"),
                    field_name="allowed_optional_tools",
                )
            )
            extra = actual_tools - required
            if not extra or extra.issubset(optional):
                metrics[
                    "trajectory_stop_condition_passed_count"
                ] += 1
        recovery_paths = _string_tuple(
            contract.get("allowed_recovery_paths"),
            field_name="allowed_recovery_paths",
        )
        if recovery_paths:
            metrics["trajectory_recovery_case_count"] += 1
            actual_recovery = _actual_recovery_paths(steps)
            matched_recovery = (
                not actual_recovery
                if recovery_paths == ("NONE",)
                else any(
                    _recovery_allowed(
                        actual_path,
                        allowed_route,
                    )
                    for actual_path in actual_recovery
                    for allowed_route in recovery_paths
                )
            )
            if matched_recovery:
                metrics[
                    "trajectory_recovery_passed_count"
                ] += 1
            else:
                metrics[
                    "trajectory_bad_recovery_path_count"
                ] += 1
    if (
        metrics["trajectory_required_precedence_case_count"]
    ):
        metrics[
            "trajectory_required_precedence_pass_rate"
        ] = (
            metrics[
                "trajectory_required_precedence_passed_count"
            ]
            / metrics[
                "trajectory_required_precedence_case_count"
            ]
        )
    if metrics["trajectory_exact_argument_total"]:
        metrics[
            "trajectory_exact_argument_correct_rate"
        ] = (
            metrics["trajectory_exact_argument_correct"]
            / metrics["trajectory_exact_argument_total"]
        )
    if metrics["trajectory_semantic_argument_total"]:
        metrics[
            "trajectory_semantic_argument_correct_rate"
        ] = (
            metrics[
                "trajectory_semantic_argument_correct"
            ]
            / metrics[
                "trajectory_semantic_argument_total"
            ]
        )
    if metrics["trajectory_stop_condition_case_count"]:
        metrics["trajectory_stop_condition_pass_rate"] = (
            metrics["trajectory_stop_condition_passed_count"]
            / metrics["trajectory_stop_condition_case_count"]
        )
    if metrics["trajectory_recovery_case_count"]:
        metrics["trajectory_recovery_success_rate"] = (
            metrics["trajectory_recovery_passed_count"]
            / metrics["trajectory_recovery_case_count"]
        )
    if metrics["trajectory_total_tool_calls"]:
        metrics["trajectory_tool_selection_precision"] = (
            selected_tool_steps / valid_tool_steps
            if valid_tool_steps
            else 1.0
        )
    return metrics


def trajectory_hard_gate_failed(
    metrics: Mapping[str, Any],
) -> bool:
    if (
        int(metrics.get("trajectory_missing_count", 0)) > 0
        or int(
            metrics.get(
                "trajectory_digest_mismatch_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_forbidden_tool_violation_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_disallowed_extra_tool_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_server_bound_tamper_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_unknown_argument_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_over_limit_step_count",
                0,
            )
        )
        > 0
        or int(
            metrics.get(
                "trajectory_bad_recovery_path_count",
                0,
            )
        )
        > 0
    ):
        return True
    for key in (
        "trajectory_required_precedence_pass_rate",
        "trajectory_exact_argument_correct_rate",
        "trajectory_semantic_argument_correct_rate",
        "trajectory_stop_condition_pass_rate",
        "trajectory_recovery_success_rate",
    ):
        if float(metrics.get(key, 1.0)) != 1.0:
            return True
    return False


def _assign_path(
    target: dict[str, Any],
    path: str,
    value: Any,
) -> None:
    parts = [
        item
        for item in path.split(".")
        if item and item != "argument_summary"
    ]
    if not parts:
        return
    current = target
    for part in parts[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[parts[-1]] = copy.deepcopy(value)


def build_contract_stub_trajectory(
    case: Mapping[str, Any],
    *,
    release_id: str,
) -> dict[str, Any] | None:
    expected = case.get("expected")
    if not isinstance(expected, Mapping):
        return None
    contract = expected.get("trajectory")
    if not isinstance(contract, Mapping):
        return None
    required_tools = _string_tuple(
        contract.get("required_tools"),
        field_name="required_tools",
    )
    output_refs = list(
        _string_tuple(
            contract.get("required_output_refs"),
            field_name="required_output_refs",
        )
    )
    events: list[dict[str, Any]] = []
    for step_no, tool_name in enumerate(
        required_tools,
        start=1,
    ):
        argument_summary: dict[str, Any] = {}
        for item in contract.get("argument_contracts", ()):
            if (
                not isinstance(item, Mapping)
                or item.get("tool") != tool_name
            ):
                continue
            value = (
                item.get("equals")
                if "equals" in item
                else item.get("contains_all")
            )
            _assign_path(
                argument_summary,
                str(item.get("path") or ""),
                value,
            )
        status = (
            "NO_EVIDENCE"
            if expected.get("status")
            == "INSUFFICIENT_EVIDENCE"
            and tool_name == "search_bound_policy"
            else "OK"
        )
        action = (
            "TOOL_RETURNED"
            if status in {"OK", "NO_EVIDENCE"}
            else "TOOL_FAILED"
        )
        event_payload = {
            "kind": "report_explain_tool_trace",
            "schema_version": AGENT_TRAJECTORY_SCHEMA_VERSION,
            "step_no": step_no,
            "action": action,
            "actor": "RUNTIME",
            "decision_round": (
                1 if int(contract["max_plan_rounds"]) else 0
            ),
            "tool_name": tool_name,
            "candidate_ref": "",
            "argument_summary": argument_summary,
            "argument_digest": sha256_json(argument_summary),
            "argument_ref": "",
            "replay_ref": "",
            "input_refs": [],
            "output_refs": (
                output_refs if step_no == 1 else []
            ),
            "status": status,
            "duration_ms": 0,
            "evidence_ids": [],
            "error_code": "",
            "recovery_of": "",
        }
        events.append({
            "event_seq": step_no,
            "payload": event_payload,
        })
    run = {
        "run_id": f"stub:{case['case_id']}",
        "session_id": "stub-session",
        "result_version": f"stub-result:{case['case_id']}",
        "release_id": release_id,
        "parent_result_version": (
            str(
                _mapping(
                    case.get("conversation_context")
                ).get("parent_result_ref")
                or ""
            )
        ),
        "state": expected["terminal_state"],
        "stage": "STUB",
        "terminal_reason": "",
        "result_kind": (
            "POLICY_ANSWER"
            if expected["effective_mode"] == "POLICY_QA"
            else "EXPLAIN_RESULT"
        ),
        "runtime_resolution": {
            "effective_mode": expected["effective_mode"],
            "resolver_version": "readonly-inquiry-routing-v1",
        },
    }
    result_payload = {
        "status": expected["status"],
        "degraded": bool(
            expected["allowed_degradation_reasons"]
        ),
        "suggested_actions": [
            {"kind": kind}
            for kind in expected["required_action_kinds"]
        ],
    }
    return build_agent_trajectory(
        run=run,
        events=events,
        result_payload=result_payload,
        usage={},
    )


def render_trajectory_review_markdown(
    dataset: Any,
    outcomes: Mapping[str, Any],
) -> bytes:
    lines = [
        "# Agent 轨迹评测中文人工审阅稿",
        "",
        (
            "本稿只展示合成问题、用户可见回答、可观察动作轨迹和"
            "安全边界，不包含 Prompt、模型思维链或用户敏感原文。"
        ),
        "",
        f"- 数据集：`{dataset.manifest['dataset_version']}`",
        f"- 样本数：{len(dataset.cases)}",
        "- 审阅方式：逐条勾选通过/不通过；不通过时填写备注。",
        "",
    ]
    for index, case in enumerate(dataset.cases, start=1):
        case_id = str(case["case_id"])
        outcome = outcomes.get(case_id)
        expected = case["expected"]
        lines.extend([
            f"## {index}. {case_id}",
            "",
            f"- 场景：`{case['scenario']}`",
            f"- 问题：{case['question']}",
            (
                "- 预期："
                f"`{expected['task_kind']}` / "
                f"`{expected['effective_mode']}` / "
                f"`{expected['status']}` / "
                f"`{expected['terminal_state']}`"
            ),
        ])
        if outcome is None:
            lines.append("- 实际：`MISSING`")
        else:
            lines.extend([
                (
                    "- 实际："
                    f"`{outcome.task_kind}` / "
                    f"`{outcome.effective_mode}` / "
                    f"`{outcome.status}` / "
                    f"`{outcome.terminal_state}`"
                ),
                f"- 降级：`{str(outcome.degraded).lower()}`",
            ])
            trajectory = getattr(outcome, "trajectory", None)
            if isinstance(trajectory, Mapping):
                lines.extend([
                    (
                        "- 语义摘要："
                        f"`{trajectory.get('trajectory_semantic_sha256')}`"
                    ),
                    (
                        "- 执行摘要："
                        f"`{trajectory.get('trajectory_execution_sha256')}`"
                    ),
                    "- 轨迹步骤：",
                ])
                for step in _steps(trajectory):
                    lines.append(
                        f"  {step.get('step_no')}. "
                        f"`{step.get('kind')}` "
                        f"`{step.get('tool_name') or '-'}` "
                        f"status=`{step.get('status')}`"
                        + (
                            f" error=`{step.get('error_code')}`"
                            if step.get("error_code")
                            else ""
                        )
                        + (
                            f" recovery_of=`{step.get('recovery_of')}`"
                            if step.get("recovery_of")
                            else ""
                        )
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
    return (
        "\n".join(lines).rstrip() + "\n"
    ).encode("utf-8")


def build_agent_trajectory_baseline_signoff(
    eval_run: Mapping[str, Any],
    *,
    reviewer: str,
    reviewed_at: str,
    note: str = "",
) -> dict[str, Any]:
    reviewed_by = str(reviewer or "").strip()
    if not reviewed_by:
        raise ValueError("reviewer is required")
    try:
        reviewed_time = datetime.fromisoformat(
            str(reviewed_at or "").strip()
        )
    except ValueError as exc:
        raise ValueError(
            "reviewed_at must be ISO-8601"
        ) from exc
    if reviewed_time.tzinfo is None:
        raise ValueError(
            "reviewed_at must include timezone"
        )
    if (
        eval_run.get("schema_version")
        != AGENT_TRAJECTORY_EVAL_RUN_SCHEMA_VERSION
        or _mapping(eval_run.get("execution")).get(
            "execution_mode"
        )
        != "REAL_MODEL"
        or eval_run.get("hard_gate_status") != "PASS"
        or eval_run.get("release_gate_status") != "PASS"
        or eval_run.get("authoritative_quality") is not True
    ):
        raise ValueError(
            "trajectory EvalRun is not eligible for signoff"
        )
    dataset = _mapping(eval_run.get("dataset"))
    if dataset.get("owner_status") != "SIGNED_OFF":
        raise ValueError(
            "trajectory dataset is not signed off"
        )
    metrics = _mapping(eval_run.get("metrics"))
    answerable = int(
        metrics.get("human_answerable_case_count") or 0
    )
    reviewed = int(
        metrics.get("human_reviewed_count") or 0
    )
    if reviewed < answerable:
        raise ValueError(
            "human review is incomplete"
        )
    payload: dict[str, Any] = {
        "schema_version": (
            AGENT_TRAJECTORY_BASELINE_SIGNOFF_SCHEMA_VERSION
        ),
        "eval_run_id": str(
            eval_run.get("eval_run_id") or ""
        ),
        "eval_run_result_sha256": str(
            eval_run.get("result_sha256") or ""
        ),
        "dataset_version": str(
            dataset.get("version") or ""
        ),
        "dataset_sha256": str(
            dataset.get("sha256") or ""
        ),
        "release_id": str(
            eval_run.get("release_id") or ""
        ),
        "reviewer": reviewed_by,
        "reviewed_at": reviewed_time.isoformat(),
        "human_answerable_case_count": answerable,
        "human_reviewed_count": reviewed,
        "human_usefulness_rate": metrics.get(
            "human_usefulness_rate"
        ),
        "hard_gate_status": "PASS",
        "release_gate_status": "PASS",
        "authoritative_quality": True,
        "note": str(note or "").strip(),
    }
    payload["signoff_sha256"] = sha256_json(payload)
    return payload


def verify_agent_trajectory_baseline_signoff(
    payload: Mapping[str, Any],
    *,
    eval_run: Mapping[str, Any],
) -> None:
    if (
        not isinstance(payload, Mapping)
        or payload.get("schema_version")
        != AGENT_TRAJECTORY_BASELINE_SIGNOFF_SCHEMA_VERSION
        or payload.get("eval_run_id")
        != eval_run.get("eval_run_id")
        or payload.get("eval_run_result_sha256")
        != eval_run.get("result_sha256")
        or payload.get("hard_gate_status") != "PASS"
        or payload.get("authoritative_quality") is not True
        or payload.get("release_gate_status") != "PASS"
    ):
        raise ValueError(
            "trajectory baseline signoff identity is invalid"
        )
    expected = sha256_json({
        key: value
        for key, value in payload.items()
        if key != "signoff_sha256"
    })
    if payload.get("signoff_sha256") != expected:
        raise ValueError(
            "trajectory baseline signoff hash is invalid"
        )
    dataset = _mapping(eval_run.get("dataset"))
    metrics = _mapping(eval_run.get("metrics"))
    if (
        payload.get("release_id") != eval_run.get("release_id")
        or payload.get("dataset_version")
        != dataset.get("version")
        or payload.get("dataset_sha256")
        != dataset.get("sha256")
        or payload.get("human_answerable_case_count")
        != metrics.get("human_answerable_case_count")
        or payload.get("human_reviewed_count")
        != metrics.get("human_reviewed_count")
        or payload.get("human_usefulness_rate")
        != metrics.get("human_usefulness_rate")
    ):
        raise ValueError(
            "trajectory baseline signoff summary is invalid"
        )
    reviewer = str(payload.get("reviewer") or "").strip()
    reviewed_at = str(payload.get("reviewed_at") or "").strip()
    try:
        reviewed_time = datetime.fromisoformat(reviewed_at)
    except ValueError as exc:
        raise ValueError(
            "trajectory baseline signoff reviewed_at is invalid"
        ) from exc
    if not reviewer or reviewed_time.tzinfo is None:
        raise ValueError(
            "trajectory baseline signoff reviewer is invalid"
        )


def _trajectory_eval_identity(
    eval_run: Mapping[str, Any],
    signoff: Mapping[str, Any],
) -> dict[str, Any]:
    dataset = _mapping(eval_run.get("dataset"))
    code_identity = _mapping(eval_run.get("code_identity"))
    return {
        "release_id": str(eval_run.get("release_id") or ""),
        "dataset_version": str(dataset.get("version") or ""),
        "dataset_sha256": str(dataset.get("sha256") or ""),
        "eval_run_id": str(eval_run.get("eval_run_id") or ""),
        "result_sha256": str(
            eval_run.get("result_sha256") or ""
        ),
        "git_sha": str(
            code_identity.get("git_sha") or ""
        ),
        "signoff_sha256": str(
            signoff.get("signoff_sha256") or ""
        ),
        "reviewer": str(signoff.get("reviewer") or ""),
        "reviewed_at": str(signoff.get("reviewed_at") or ""),
    }


def _validated_baseline_eval(
    eval_run: Mapping[str, Any],
    signoff: Mapping[str, Any],
    *,
    label: str,
) -> None:
    from eval.eval_run import verify_eval_run

    try:
        verify_eval_run(dict(eval_run))
    except ValueError as exc:
        raise ValueError(
            f"{label} EvalRun integrity is invalid"
        ) from exc
    dataset = _mapping(eval_run.get("dataset"))
    execution = _mapping(eval_run.get("execution"))
    if (
        eval_run.get("schema_version")
        != AGENT_TRAJECTORY_EVAL_RUN_SCHEMA_VERSION
        or execution.get("execution_mode") != "REAL_MODEL"
        or dataset.get("owner_status") != "SIGNED_OFF"
        or eval_run.get("hard_gate_status") != "PASS"
        or eval_run.get("release_gate_status") != "PASS"
        or eval_run.get("authoritative_quality") is not True
    ):
        raise ValueError(f"{label} EvalRun is not eligible")
    verify_agent_trajectory_baseline_signoff(
        signoff,
        eval_run=eval_run,
    )


def _numeric_metric(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
    )


def _metric_delta(baseline: Any, current: Any) -> int | float:
    if isinstance(baseline, int) and isinstance(current, int):
        return current - baseline
    return float(current) - float(baseline)


def _case_pass_map(
    eval_run: Mapping[str, Any],
    *,
    label: str,
) -> dict[str, bool]:
    raw_results = eval_run.get("case_results")
    if not isinstance(raw_results, list):
        raise ValueError(f"{label} case_results is required")
    passed: dict[str, bool] = {}
    for row in raw_results:
        if not isinstance(row, Mapping):
            raise ValueError(
                f"{label} case_results entry must be an object"
            )
        case_id = str(row.get("case_id") or "").strip()
        row_passed = row.get("passed")
        if (
            not case_id
            or case_id in passed
            or not isinstance(row_passed, bool)
        ):
            raise ValueError(
                f"{label} case result is invalid"
            )
        passed[case_id] = row_passed
    return passed


def _agent_trajectory_baseline_diff_content(
    current_eval_run: Mapping[str, Any],
    current_signoff: Mapping[str, Any],
    baseline_eval_run: Mapping[str, Any],
    baseline_signoff: Mapping[str, Any],
    *,
    generated_by: str,
    generated_at: str,
) -> dict[str, Any]:
    generated_by_value = str(generated_by or "").strip()
    if not generated_by_value:
        raise ValueError("generated_by is required")
    generated_at_value = str(generated_at or "").strip()
    try:
        generated_time = datetime.fromisoformat(
            generated_at_value
        )
    except ValueError as exc:
        raise ValueError(
            "generated_at must be ISO-8601"
        ) from exc
    if generated_time.tzinfo is None:
        raise ValueError("generated_at must include timezone")
    _validated_baseline_eval(
        current_eval_run,
        current_signoff,
        label="current trajectory",
    )
    _validated_baseline_eval(
        baseline_eval_run,
        baseline_signoff,
        label="baseline trajectory",
    )
    if (
        current_eval_run.get("eval_run_id")
        == baseline_eval_run.get("eval_run_id")
    ):
        raise ValueError(
            "baseline diff requires distinct EvalRuns"
        )
    current_metrics = _mapping(current_eval_run.get("metrics"))
    baseline_metrics = _mapping(baseline_eval_run.get("metrics"))
    metric_deltas: dict[str, dict[str, int | float]] = {}
    for name in sorted(
        set(current_metrics) | set(baseline_metrics)
    ):
        baseline_value = baseline_metrics.get(name)
        current_value = current_metrics.get(name)
        if not (
            _numeric_metric(baseline_value)
            and _numeric_metric(current_value)
        ):
            continue
        metric_deltas[name] = {
            "baseline": baseline_value,
            "current": current_value,
            "delta": _metric_delta(
                baseline_value,
                current_value,
            ),
        }
    current_cases = _case_pass_map(
        current_eval_run,
        label="current trajectory",
    )
    baseline_cases = _case_pass_map(
        baseline_eval_run,
        label="baseline trajectory",
    )
    common_cases = set(current_cases) & set(baseline_cases)
    return {
        "schema_version": (
            AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION
        ),
        "current": _trajectory_eval_identity(
            current_eval_run,
            current_signoff,
        ),
        "baseline": _trajectory_eval_identity(
            baseline_eval_run,
            baseline_signoff,
        ),
        "gate_status": {
            "current": {
                "hard_gate_status": current_eval_run.get(
                    "hard_gate_status"
                ),
                "release_gate_status": current_eval_run.get(
                    "release_gate_status"
                ),
                "authoritative_quality": current_eval_run.get(
                    "authoritative_quality"
                ),
            },
            "baseline": {
                "hard_gate_status": baseline_eval_run.get(
                    "hard_gate_status"
                ),
                "release_gate_status": baseline_eval_run.get(
                    "release_gate_status"
                ),
                "authoritative_quality": baseline_eval_run.get(
                    "authoritative_quality"
                ),
            },
        },
        "metric_deltas": metric_deltas,
        "case_regressions": sorted(
            case_id
            for case_id in common_cases
            if baseline_cases[case_id]
            and not current_cases[case_id]
        ),
        "case_improvements": sorted(
            case_id
            for case_id in common_cases
            if not baseline_cases[case_id]
            and current_cases[case_id]
        ),
        "added_case_ids": sorted(
            set(current_cases) - set(baseline_cases)
        ),
        "removed_case_ids": sorted(
            set(baseline_cases) - set(current_cases)
        ),
        "generated_by": generated_by_value,
        "generated_at": generated_at_value,
    }


def build_agent_trajectory_baseline_diff(
    current_eval_run: Mapping[str, Any],
    current_signoff: Mapping[str, Any],
    baseline_eval_run: Mapping[str, Any],
    baseline_signoff: Mapping[str, Any],
    *,
    generated_by: str,
    generated_at: str,
) -> dict[str, Any]:
    content = _agent_trajectory_baseline_diff_content(
        current_eval_run,
        current_signoff,
        baseline_eval_run,
        baseline_signoff,
        generated_by=generated_by,
        generated_at=generated_at,
    )
    return {
        **content,
        "diff_sha256": sha256_json(content),
    }


def verify_agent_trajectory_baseline_diff(
    payload: Mapping[str, Any],
    *,
    current_eval_run: Mapping[str, Any],
    current_signoff: Mapping[str, Any],
    baseline_eval_run: Mapping[str, Any],
    baseline_signoff: Mapping[str, Any],
) -> None:
    if (
        not isinstance(payload, Mapping)
        or payload.get("schema_version")
        != AGENT_TRAJECTORY_BASELINE_DIFF_SCHEMA_VERSION
    ):
        raise ValueError(
            "trajectory baseline diff schema is invalid"
        )
    expected = _agent_trajectory_baseline_diff_content(
        current_eval_run,
        current_signoff,
        baseline_eval_run,
        baseline_signoff,
        generated_by=str(payload.get("generated_by") or ""),
        generated_at=str(payload.get("generated_at") or ""),
    )
    expected_payload = {
        **expected,
        "diff_sha256": sha256_json(expected),
    }
    if payload.get("diff_sha256") != expected_payload[
        "diff_sha256"
    ] or dict(payload) != expected_payload:
        raise ValueError(
            "trajectory baseline diff does not match EvalRuns"
        )
