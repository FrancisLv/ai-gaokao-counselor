"""Agent 评测轨迹的规范化、脱敏与摘要契约。

本模块不保存用户原始问题、Prompt 或模型思维链。轨迹只由脱敏
``run_event`` 和服务端权威身份重建，用于评测和回归门禁。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import hmac
import json
import os
import re
from typing import Any

from rag.policy_retrieval import policy_constraint_groups


AGENT_TRAJECTORY_SCHEMA_VERSION = "agent-trajectory-v1"
TRAJECTORY_REDACTION_VERSION = "trajectory-redaction-v1"
TRAJECTORY_QUERY_DIGEST_UNAVAILABLE = "UNAVAILABLE"
TRAJECTORY_QUERY_ORIGINS = frozenset({
    "USER_ORIGINAL",
    "DETERMINISTIC_BOUND",
    "MODEL_REWRITE",
})
TRAJECTORY_STEP_KINDS = frozenset({
    "MODE_RESOLVED",
    "PLAN_ACCEPTED",
    "PLAN_REJECTED",
    "TOOL_CALLED",
    "TOOL_RETURNED",
    "TOOL_FAILED",
    "OBSERVATION_MERGED",
    "ANSWER_COMPOSED",
    "ANSWER_VERIFIED",
    "CLARIFICATION_REQUIRED",
    "HANDOFF_CREATED",
    "FAILURE",
    "RECOVERY",
})
_SENSITIVE_CONSTRAINT_GROUPS = frozenset({
    "color_vision",
    "physical_health",
    "height",
    "bmi",
    "eyesight",
    "hearing",
})
_WHITESPACE_PATTERN = re.compile(r"\s+")
_HMAC_KEY_ENV = "TRAJECTORY_HMAC_KEY"
_HMAC_KEY_VERSION_ENV = "TRAJECTORY_HMAC_KEY_VERSION"


class AgentTrajectoryVerificationError(ValueError):
    """轨迹身份或摘要无法通过独立重算。"""


def normalize_query_text(text: str) -> str:
    return _WHITESPACE_PATTERN.sub(
        " ",
        str(text or "").strip(),
    )


def _is_evaluation_principal(principal_id: str) -> bool:
    return str(principal_id or "").startswith("eval:")


def _trajectory_hmac_key() -> bytes | None:
    raw = str(os.environ.get(_HMAC_KEY_ENV) or "").strip()
    return raw.encode("utf-8") if raw else None


def _query_digest(
    normalized_text: str,
    *,
    principal_id: str,
) -> tuple[str, str]:
    if _is_evaluation_principal(principal_id):
        return (
            hashlib.sha256(
                normalized_text.encode("utf-8")
            ).hexdigest(),
            "SHA-256",
        )
    key = _trajectory_hmac_key()
    if key is None:
        return "", TRAJECTORY_QUERY_DIGEST_UNAVAILABLE
    return (
        hmac.new(
            key,
            normalized_text.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest(),
        "HMAC-SHA256",
    )


def _constraint_group_values(
    normalized_text: str,
    *,
    principal_id: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    groups = sorted(policy_constraint_groups(normalized_text))
    if not groups:
        return (), ()
    sensitive = [
        group
        for group in groups
        if group in _SENSITIVE_CONSTRAINT_GROUPS
    ]
    classes = (
        ("SENSITIVE_ELIGIBILITY",)
        if sensitive
        else ()
    )
    if _is_evaluation_principal(principal_id):
        return tuple(groups), classes
    visible = [
        group
        for group in groups
        if group not in _SENSITIVE_CONSTRAINT_GROUPS
    ]
    key = _trajectory_hmac_key()
    if sensitive and key is not None:
        for group in sensitive:
            token = hmac.new(
                key,
                f"constraint:{group}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()[:16]
            visible.append(f"SENSITIVE_ELIGIBILITY:{token}")
    elif sensitive:
        visible.append("SENSITIVE_ELIGIBILITY")
    return tuple(sorted(visible)), classes


def trajectory_query_metadata(
    text: str,
    *,
    query_origin: str,
    principal_id: str,
    run_id: str,
) -> dict[str, Any]:
    normalized = normalize_query_text(text)
    origin = str(query_origin or "DETERMINISTIC_BOUND").upper()
    if origin not in TRAJECTORY_QUERY_ORIGINS:
        origin = "DETERMINISTIC_BOUND"
    digest, algorithm = _query_digest(
        normalized,
        principal_id=principal_id,
    )
    groups, sensitivity_classes = _constraint_group_values(
        normalized,
        principal_id=principal_id,
    )
    query_ref = (
        ""
        if origin == "MODEL_REWRITE"
        else f"run:{run_id}:user"
    )
    replay_ref = query_ref if digest else ""
    return {
        "query_ref": query_ref,
        "query_origin": origin,
        "query_digest": digest,
        "query_digest_algorithm": algorithm,
        "hmac_key_version": (
            str(
                os.environ.get(_HMAC_KEY_VERSION_ENV)
                or "v1"
            )
            if algorithm == "HMAC-SHA256"
            else ""
        ),
        "normalized_length": len(normalized),
        "constraint_groups": list(groups),
        "sensitivity_classes": list(sensitivity_classes),
        "redaction_version": TRAJECTORY_REDACTION_VERSION,
        "replay_ref": replay_ref,
    }


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(
        canonical_json(value).encode("utf-8")
    ).hexdigest()


def action_for_tool_status(status: str) -> str:
    normalized = str(status or "").strip().upper()
    if normalized in {"OK", "NO_EVIDENCE"}:
        return "TOOL_RETURNED"
    return "TOOL_FAILED"


def sanitize_tool_arguments(
    *,
    tool_name: str,
    arguments: Mapping[str, Any],
    principal_id: str,
    run_id: str,
    query_origin: str = "",
) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    input_refs: list[str] = []
    expected_arguments = {
        "get_report_overview": {"focus"},
        "get_candidate_explanation_bundle": {
            "candidate_ref",
        },
        "search_bound_policy": {"query_text"},
        "get_evidence_detail": {"evidence_ids"},
    }.get(tool_name)
    if expected_arguments is not None:
        unknown_keys = sorted(
            str(key)
            for key in arguments
            if key not in expected_arguments
        )
        if unknown_keys:
            safe["unknown_argument_keys"] = unknown_keys
    if tool_name == "get_report_overview":
        focus = str(arguments.get("focus") or "GENERAL").strip()
        safe["focus"] = focus
    elif tool_name == "get_candidate_explanation_bundle":
        candidate_ref = str(
            arguments.get("candidate_ref") or ""
        ).strip()
        safe["candidate_ref"] = candidate_ref
        if candidate_ref:
            input_refs.append(candidate_ref)
    elif tool_name == "search_bound_policy":
        query_text = str(arguments.get("query_text") or "")
        query = trajectory_query_metadata(
            query_text,
            query_origin=query_origin,
            principal_id=principal_id,
            run_id=run_id,
        )
        safe["query"] = query
        if query.get("query_ref"):
            input_refs.append(str(query["query_ref"]))
    elif tool_name == "get_evidence_detail":
        raw_ids = arguments.get("evidence_ids") or ()
        if isinstance(raw_ids, Sequence) and not isinstance(
            raw_ids,
            (str, bytes, bytearray),
        ):
            evidence_ids = [
                str(item).strip()
                for item in raw_ids
                if isinstance(item, str) and item.strip()
            ]
        else:
            evidence_ids = []
        safe["evidence_ids"] = evidence_ids
        input_refs.extend(
            f"evidence:{item}" for item in evidence_ids
        )
    else:
        safe["argument_keys"] = sorted(
            str(key)
            for key in arguments
            if isinstance(key, str)
        )
    query = safe.get("query")
    replay_ref = (
        str(query.get("replay_ref") or "")
        if isinstance(query, Mapping)
        else ""
    )
    argument_ref = (
        str(query.get("query_ref") or "")
        if isinstance(query, Mapping)
        else ""
    )
    return {
        "argument_summary": safe,
        "argument_digest": sha256_json(safe),
        "argument_ref": argument_ref,
        "replay_ref": replay_ref,
        "input_refs": list(dict.fromkeys(input_refs)),
    }


def tool_trace_event_payload(
    *,
    tool_name: str,
    candidate_ref: str,
    status: str,
    duration_ms: int,
    evidence_ids: Sequence[str],
    error_code: str,
    arguments: Mapping[str, Any],
    principal_id: str,
    run_id: str,
    step_no: int,
    decision_round: int = 0,
    action: str = "",
    actor: str = "RUNTIME",
    query_origin: str = "",
    recovery_of: str = "",
) -> dict[str, Any]:
    argument_metadata = sanitize_tool_arguments(
        tool_name=tool_name,
        arguments=arguments,
        principal_id=principal_id,
        run_id=run_id,
        query_origin=query_origin,
    )
    output_refs = [
        f"evidence:{item}"
        for item in evidence_ids
        if str(item).strip()
    ]
    return {
        "kind": "report_explain_tool_trace",
        "schema_version": AGENT_TRAJECTORY_SCHEMA_VERSION,
        "step_no": step_no,
        "action": action or action_for_tool_status(status),
        "actor": actor,
        "decision_round": decision_round,
        "tool_name": tool_name,
        "candidate_ref": candidate_ref,
        "argument_summary": argument_metadata["argument_summary"],
        "argument_digest": argument_metadata["argument_digest"],
        "argument_ref": argument_metadata["argument_ref"],
        "replay_ref": argument_metadata["replay_ref"],
        "input_refs": argument_metadata["input_refs"],
        "output_refs": output_refs,
        "status": status,
        "duration_ms": duration_ms,
        "evidence_ids": list(evidence_ids),
        "error_code": error_code,
        "recovery_of": recovery_of,
    }


def _step_from_trace_event(
    payload: Mapping[str, Any],
    *,
    step_no: int,
) -> dict[str, Any]:
    action = str(
        payload.get("action")
        or action_for_tool_status(
            str(payload.get("status") or "")
        )
    ).strip()
    if action not in TRAJECTORY_STEP_KINDS:
        action = "TOOL_FAILED"
    return {
        "step_no": step_no,
        "kind": action,
        "actor": str(payload.get("actor") or "RUNTIME"),
        "decision_round": int(
            payload.get("decision_round") or 0
        ),
        "tool_name": str(payload.get("tool_name") or ""),
        "argument_summary": dict(
            payload.get("argument_summary") or {}
        ),
        "argument_digest": str(
            payload.get("argument_digest") or ""
        ),
        "argument_ref": str(
            payload.get("argument_ref") or ""
        ),
        "replay_ref": str(payload.get("replay_ref") or ""),
        "status": str(payload.get("status") or ""),
        "error_code": str(payload.get("error_code") or ""),
        "duration_ms": int(payload.get("duration_ms") or 0),
        "input_refs": list(payload.get("input_refs") or ()),
        "output_refs": list(payload.get("output_refs") or ()),
        "recovery_of": str(
            payload.get("recovery_of") or ""
        ),
    }


def _normalized_usage(usage: Mapping[str, Any] | None) -> dict[str, int]:
    raw = usage if isinstance(usage, Mapping) else {}
    fields = (
        "model_call_count",
        "provider_attempt_count",
        "input_tokens",
        "output_tokens",
        "tokens",
        "provider_cost_micro_usd",
        "queue_ms",
        "active_execution_ms",
        "latency_ms",
    )
    result: dict[str, int] = {}
    for field in fields:
        value = raw.get(field)
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, (int, float)) and value >= 0:
            result[field] = int(round(value))
    return result


def _step_without_duration(
    step: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        key: value
        for key, value in step.items()
        if key != "duration_ms"
    }


def _semantic_document(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: payload.get(key)
        for key in (
            "schema_version",
            "run_id",
            "session_id",
            "result_version",
            "release_id",
            "parent_result_version",
            "effective_mode",
            "resolver_version",
            "terminal",
        )
    } | {
        "steps": [
            _step_without_duration(step)
            for step in payload.get("steps", ())
            if isinstance(step, Mapping)
        ]
    }


def _execution_document(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "semantic": _semantic_document(payload),
        "steps": [
            dict(step)
            for step in payload.get("steps", ())
            if isinstance(step, Mapping)
        ],
        "usage": dict(payload.get("usage") or {}),
    }


def build_agent_trajectory(
    *,
    run: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    result_payload: Mapping[str, Any] | None = None,
    usage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    runtime = run.get("runtime_resolution") or {}
    if not isinstance(runtime, Mapping):
        runtime = {}
    steps: list[dict[str, Any]] = []

    def append_step(**values: Any) -> dict[str, Any]:
        step = {
            "step_no": len(steps) + 1,
            "kind": "",
            "actor": "RUNTIME",
            "decision_round": 0,
            "tool_name": "",
            "argument_summary": {},
            "argument_digest": "",
            "argument_ref": "",
            "replay_ref": "",
            "status": "",
            "error_code": "",
            "duration_ms": 0,
            "input_refs": [],
            "output_refs": [],
            "recovery_of": "",
            **values,
        }
        if step["kind"] not in TRAJECTORY_STEP_KINDS:
            raise AgentTrajectoryVerificationError(
                "TRAJECTORY_STEP_KIND_INVALID"
            )
        steps.append(step)
        return step

    append_step(
        kind="MODE_RESOLVED",
        actor="RUNTIME",
        argument_summary={
            "effective_mode": str(
                runtime.get("effective_mode") or ""
            ),
            "resolver_version": str(
                runtime.get("resolver_version") or ""
            ),
        },
        status="RESOLVED",
    )
    accepted_rounds: set[int] = set()
    pending_recovery_step_no = 0
    pending_recovery_round = 0
    ordered_events = sorted(
        (
            event
            for event in events
            if isinstance(event, Mapping)
        ),
        key=lambda item: int(item.get("event_seq") or 0),
    )
    for event in ordered_events:
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            continue
        if payload.get("kind") == "agent_execution_recovery":
            append_step(
                kind="RECOVERY",
                actor="RUNTIME",
                argument_summary={
                    "reason": str(
                        payload.get("reason")
                        or "WORKER_TAKEOVER"
                    ),
                    "resume_count": int(
                        payload.get("resume_count") or 0
                    ),
                },
                status="RECOVERED",
            )
            continue
        if payload.get("kind") != "report_explain_tool_trace":
            continue
        next_no = len(steps) + 1
        step = _step_from_trace_event(
            payload,
            step_no=next_no,
        )
        round_no = int(step["decision_round"] or 0)
        if step["kind"] == "PLAN_REJECTED":
            steps.append(step)
            pending_recovery_step_no = step["step_no"]
            pending_recovery_round = round_no
            continue
        if round_no > 0 and round_no not in accepted_rounds:
            recovery_ref = (
                f"step:{pending_recovery_step_no}"
                if pending_recovery_step_no
                else ""
            )
            append_step(
                kind="PLAN_ACCEPTED",
                actor="MODEL_PLANNER",
                decision_round=round_no,
                status="ACCEPTED",
                recovery_of=recovery_ref,
            )
            accepted_rounds.add(round_no)
            if recovery_ref:
                append_step(
                    kind="RECOVERY",
                    actor="RUNTIME",
                    decision_round=round_no,
                    status="RECOVERED",
                    recovery_of=recovery_ref,
                )
                pending_recovery_step_no = 0
                pending_recovery_round = 0
        if step["kind"] in {
            "TOOL_FAILED",
            "CLARIFICATION_REQUIRED",
            "FAILURE",
        }:
            step["step_no"] = len(steps) + 1
            steps.append(step)
            pending_recovery_step_no = step["step_no"]
            pending_recovery_round = round_no
            continue
        if pending_recovery_step_no:
            append_step(
                kind="RECOVERY",
                actor="RUNTIME",
                decision_round=pending_recovery_round,
                status="RECOVERED",
                recovery_of=(
                    f"step:{pending_recovery_step_no}"
                ),
            )
            pending_recovery_step_no = 0
            pending_recovery_round = 0
        step["step_no"] = len(steps) + 1
        steps.append(step)

    result = (
        dict(result_payload)
        if isinstance(result_payload, Mapping)
        else {}
    )
    result_status = str(result.get("status") or "").strip()
    if result:
        if pending_recovery_step_no:
            append_step(
                kind="RECOVERY",
                actor="RUNTIME",
                decision_round=pending_recovery_round,
                status="RECOVERED",
                recovery_of=(
                    f"step:{pending_recovery_step_no}"
                ),
            )
            pending_recovery_step_no = 0
        append_step(
            kind="ANSWER_COMPOSED",
            actor="RUNTIME",
            argument_summary={
                "result_status": result_status,
                "degraded": bool(result.get("degraded")),
            },
            status=result_status or "COMPOSED",
        )
        if result_status == "CLARIFICATION_REQUIRED":
            append_step(
                kind="CLARIFICATION_REQUIRED",
                actor="RUNTIME",
                status="WAITING_HITL",
            )
        actions = result.get("suggested_actions")
        if isinstance(actions, Sequence) and not isinstance(
            actions,
            (str, bytes, bytearray),
        ):
            handoff_actions = [
                item
                for item in actions
                if isinstance(item, Mapping)
                and str(item.get("kind") or "").startswith(
                    "HANDOFF_"
                )
            ]
            if handoff_actions:
                append_step(
                    kind="HANDOFF_CREATED",
                    actor="RUNTIME",
                    argument_summary={
                        "kinds": sorted(
                            str(item.get("kind") or "")
                            for item in handoff_actions
                        )
                    },
                    status="CREATED",
                )
    if str(run.get("state") or "") == "FAILED":
        append_step(
            kind="FAILURE",
            actor="RUNTIME",
            status="FAILED",
            error_code=str(
                run.get("terminal_reason") or ""
            ),
        )

    payload: dict[str, Any] = {
        "schema_version": AGENT_TRAJECTORY_SCHEMA_VERSION,
        "run_id": str(run.get("run_id") or ""),
        "session_id": str(run.get("session_id") or ""),
        "result_version": str(
            run.get("result_version") or ""
        ),
        "release_id": str(run.get("release_id") or ""),
        "parent_result_version": str(
            run.get("parent_result_version") or ""
        ),
        "effective_mode": str(
            runtime.get("effective_mode") or ""
        ),
        "resolver_version": str(
            runtime.get("resolver_version") or ""
        ),
        "steps": steps,
        "terminal": {
            "state": str(run.get("state") or ""),
            "stage": str(run.get("stage") or ""),
            "terminal_reason": str(
                run.get("terminal_reason") or ""
            ),
            "result_kind": str(
                run.get("result_kind") or ""
            ),
            "result_status": result_status,
        },
        "usage": _normalized_usage(usage),
    }
    payload["trajectory_semantic_sha256"] = sha256_json(
        _semantic_document(payload)
    )
    payload["trajectory_execution_sha256"] = sha256_json(
        _execution_document(payload)
    )
    return payload


def verify_agent_trajectory(
    payload: Mapping[str, Any],
) -> None:
    if (
        not isinstance(payload, Mapping)
        or payload.get("schema_version")
        != AGENT_TRAJECTORY_SCHEMA_VERSION
    ):
        raise AgentTrajectoryVerificationError(
            "TRAJECTORY_SCHEMA_INVALID"
        )
    expected_semantic = sha256_json(
        _semantic_document(payload)
    )
    if (
        payload.get("trajectory_semantic_sha256")
        != expected_semantic
    ):
        raise AgentTrajectoryVerificationError(
            "TRAJECTORY_SEMANTIC_DIGEST_MISMATCH"
        )
    expected_execution = sha256_json(
        _execution_document(payload)
    )
    if (
        payload.get("trajectory_execution_sha256")
        != expected_execution
    ):
        raise AgentTrajectoryVerificationError(
            "TRAJECTORY_EXECUTION_DIGEST_MISMATCH"
        )
