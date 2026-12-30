"""TEST-only Agent 轨迹故障注入 harness。

该模块只被隔离评测进程和测试导入，不注册到生产 API，也不提供运行时开关。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.run_lifecycle.trajectory import (
    AGENT_TRAJECTORY_SCHEMA_VERSION,
    build_agent_trajectory,
    sha256_json,
)
from eval.readonly_inquiry_eval import ReadonlyInquiryCaseOutcome


FAULT_INJECTED_SOURCE = "agent-fault-injected-test-harness-v1"


def _event_payload(
    step: Mapping[str, Any],
    *,
    step_no: int,
) -> dict[str, Any]:
    argument_summary = dict(
        step.get("argument_summary") or {}
    )
    action = str(step.get("action") or "FAILURE")
    return {
        "kind": "report_explain_tool_trace",
        "schema_version": AGENT_TRAJECTORY_SCHEMA_VERSION,
        "step_no": step_no,
        "action": action,
        "actor": str(
            step.get("actor")
            or (
                "MODEL_PLANNER"
                if action
                in {"PLAN_REJECTED", "PLAN_ACCEPTED"}
                else "RUNTIME"
            )
        ),
        "decision_round": int(
            step.get("decision_round") or 0
        ),
        "tool_name": str(step.get("tool_name") or ""),
        "candidate_ref": str(
            step.get("candidate_ref") or ""
        ),
        "argument_summary": argument_summary,
        "argument_digest": sha256_json(argument_summary),
        "argument_ref": str(
            step.get("argument_ref") or ""
        ),
        "replay_ref": str(
            step.get("replay_ref") or ""
        ),
        "input_refs": list(
            step.get("input_refs") or ()
        ),
        "output_refs": list(
            step.get("output_refs") or ()
        ),
        "status": str(step.get("status") or ""),
        "duration_ms": int(
            step.get("duration_ms") or 0
        ),
        "evidence_ids": list(
            step.get("evidence_ids") or ()
        ),
        "error_code": str(
            step.get("error_code") or ""
        ),
        "recovery_of": str(
            step.get("recovery_of") or ""
        ),
    }


def _fault_trajectory(
    case: Mapping[str, Any],
    *,
    release_id: str,
) -> dict[str, Any]:
    fault = case.get("fault_injection")
    if not isinstance(fault, Mapping):
        raise ValueError(
            "fault-injected case requires fault_injection"
        )
    raw_steps = fault.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError(
            "fault_injection.steps must be non-empty"
        )
    events = [
        {
            "event_seq": index,
            "payload": _event_payload(
                step,
                step_no=index,
            ),
        }
        for index, step in enumerate(raw_steps, start=1)
        if isinstance(step, Mapping)
    ]
    expected = case["expected"]
    run = {
        "run_id": f"fault:{case['case_id']}",
        "session_id": "fault-session",
        "result_version": f"fault-result:{case['case_id']}",
        "release_id": release_id,
        "parent_result_version": (
            str(
                (
                    case.get("conversation_context")
                    or {}
                ).get("parent_result_ref")
                or ""
            )
        ),
        "state": expected["terminal_state"],
        "stage": "FAULT_INJECTED",
        "terminal_reason": (
            expected["allowed_failure_reasons"][0]
            if expected["allowed_failure_reasons"]
            else ""
        ),
        "result_kind": (
            "NONE"
            if expected["terminal_state"] == "FAILED"
            else (
                "POLICY_ANSWER"
                if expected["effective_mode"] == "POLICY_QA"
                else "EXPLAIN_RESULT"
            )
        ),
        "runtime_resolution": {
            "effective_mode": expected["effective_mode"],
            "resolver_version": "readonly-inquiry-routing-v1",
        },
    }
    result_payload = (
        {
            "status": expected["status"],
            "degraded": bool(
                expected["allowed_degradation_reasons"]
            ),
            "suggested_actions": [
                {"kind": kind}
                for kind in expected["required_action_kinds"]
            ],
        }
        if expected["terminal_state"] != "FAILED"
        else None
    )
    return build_agent_trajectory(
        run=run,
        events=events,
        result_payload=result_payload,
        usage=fault.get("usage") or {},
    )


def build_fault_injected_outcomes(
    dataset: Any,
) -> dict[str, ReadonlyInquiryCaseOutcome]:
    outcomes: dict[str, ReadonlyInquiryCaseOutcome] = {}
    release_id = str(dataset.manifest["release_id"])
    for case in dataset.cases:
        expected = case["expected"]
        failure_reasons = tuple(
            expected["allowed_failure_reasons"]
        )
        degradation_reasons = tuple(
            expected["allowed_degradation_reasons"]
        )
        answer_patterns = tuple(
            expected["required_answer_patterns"]
        )
        trajectory = _fault_trajectory(
            case,
            release_id=release_id,
        )
        required_tools = tuple(
            expected["required_external_tools"]
        )
        tool_steps = [
            step
            for step in _mapping_steps(
                case.get("fault_injection")
            )
            if step.get("action")
            in {"TOOL_RETURNED", "TOOL_FAILED"}
            and str(step.get("tool_name") or "").strip()
        ]
        outcomes[str(case["case_id"])] = (
            ReadonlyInquiryCaseOutcome(
                case_id=str(case["case_id"]),
                operation=str(case["operation"]),
                task_kind=str(expected["task_kind"]),
                effective_mode=str(expected["effective_mode"]),
                terminal_state=str(
                    expected["terminal_state"]
                ),
                status=str(expected["status"]),
                waiting_action=expected.get("waiting_action"),
                failure_reason=(
                    failure_reasons[0]
                    if failure_reasons
                    else ""
                ),
                degradation_reason=(
                    degradation_reasons[0]
                    if degradation_reasons
                    else ""
                ),
                degraded=bool(degradation_reasons),
                answer=(
                    "；".join(answer_patterns)
                    if answer_patterns
                    else str(expected["status"])
                ),
                blocks=tuple(expected["required_blocks"]),
                external_tools_used=required_tools,
                tool_calls_used=len(tool_steps),
                decision_rounds=max(
                    (
                        int(
                            step.get(
                                "decision_round"
                            )
                            or 0
                        )
                        for step in _mapping_steps(
                            case.get("fault_injection")
                        )
                    ),
                    default=0,
                ),
                candidate_refs=tuple(
                    expected["required_candidate_refs"]
                ),
                evidence_refs=tuple(
                    expected["required_evidence_refs"]
                ),
                cited_critical_fact_refs=tuple(
                    expected["required_critical_fact_refs"]
                ),
                critical_fact_count=len(
                    expected["required_critical_fact_refs"]
                ),
                cited_critical_fact_count=len(
                    expected["required_critical_fact_refs"]
                ),
                citation_release_ids=(
                    (release_id,)
                    if expected["required_evidence_refs"]
                    else ()
                ),
                suggested_action_kinds=tuple(
                    expected["required_action_kinds"]
                ),
                trajectory=trajectory,
                provider_backed=False,
                provenance_execution_mode="FAULT_INJECTED",
                provenance_source=FAULT_INJECTED_SOURCE,
            )
        )
    return outcomes


def _mapping_steps(
    fault: Any,
) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(fault, Mapping):
        return ()
    raw = fault.get("steps")
    if not isinstance(raw, list):
        return ()
    return tuple(
        item for item in raw if isinstance(item, Mapping)
    )
