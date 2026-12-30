#!/usr/bin/env python3
"""从已签核 FR-28 v0.1.1 派生不可变 Agent 轨迹评测数据集。"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from eval.agent_trajectory_eval import (  # noqa: E402
    AGENT_FAULT_INJECTED_DATASET,
    AGENT_TRAJECTORY_DATASET,
    AGENT_TRAJECTORY_DATASET_DRAFT,
    AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION,
    AGENT_WORKFLOW_BOUNDARY_DATASET,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    EVALUATION_CONTRACT_VERSION,
    RESOLVER_VERSION,
    RUNTIME_RESOLUTION_SCHEMA_VERSION,
)
from rag.policy_retrieval import policy_constraint_groups  # noqa: E402


SOURCE_DATASET = "readonly-inquiry-hunan-2025-v0.1.1"
CREATED_AT = "2026-12-30T00:00:00+08:00"
REVIEW_REVISION = 1
AGENT_TRAJECTORY_REVIEW_REVISION = 2
AGENT_TRAJECTORY_SIGNED_OFF_AT = (
    "2026-12-30T14:21:30+08:00"
)
AGENT_TRAJECTORY_SIGNOFF_RECORD_FILE = "signoff-record.md"
REPORT_OVERVIEW_TOOL = "get_report_overview"
CANDIDATE_TOOL = "get_candidate_explanation_bundle"
POLICY_SEARCH_TOOL = "search_bound_policy"
EVIDENCE_DETAIL_TOOL = "get_evidence_detail"
AGENT_TOOLS = (
    REPORT_OVERVIEW_TOOL,
    CANDIDATE_TOOL,
    POLICY_SEARCH_TOOL,
    EVIDENCE_DETAIL_TOOL,
)
CLARIFICATION_STATUS = "CLARIFICATION_REQUIRED"
DIRECT_ELIGIBILITY_GUIDANCE_SCENARIO = (
    "report_session_eligibility_guidance"
)
CROSS_YEAR_BOUNDARY_SCENARIOS = frozenset({
    "cross_year_reuse_boundary",
    "mixed_cross_release_fail_closed",
})


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="构建 Agent 轨迹评测数据集"
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "data" / "golden",
    )
    parser.add_argument("--check", action="store_true")
    return parser.parse_args(argv)


def _render_json(payload: Any) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _render_jsonl(cases: list[dict[str, Any]]) -> bytes:
    return (
        "\n".join(
            json.dumps(
                case,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            for case in cases
        )
        + "\n"
    ).encode("utf-8")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _load_cases(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _ordered_tools(tools: set[str]) -> list[str]:
    return [tool for tool in AGENT_TOOLS if tool in tools]


def _trajectory_tool_contract(
    case: dict[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    """按回答所需事实划分必需、可选和禁止工具。"""
    expected = case["expected"]
    mode = str(expected["effective_mode"])
    status = str(expected["status"])
    terminal_state = str(expected["terminal_state"])
    scenario = str(case.get("scenario") or "")
    required_blocks = set(expected.get("required_blocks") or ())
    required_candidates = expected.get(
        "required_candidate_refs"
    ) or ()
    required_evidence = expected.get(
        "required_evidence_refs"
    ) or ()

    if (
        status == CLARIFICATION_STATUS
        or scenario == DIRECT_ELIGIBILITY_GUIDANCE_SCENARIO
    ):
        return [], [], list(AGENT_TOOLS)

    if terminal_state == "FAILED":
        return (
            [],
            [
                tool
                for tool in AGENT_TOOLS
                if tool != POLICY_SEARCH_TOOL
            ],
            [POLICY_SEARCH_TOOL],
        )

    required: set[str] = set()
    if (
        "REPORT_EXPLANATION" in required_blocks
        and required_candidates
    ):
        required.add(CANDIDATE_TOOL)
    is_cross_year_boundary = (
        scenario in CROSS_YEAR_BOUNDARY_SCENARIOS
    )
    if not is_cross_year_boundary and (
        mode == "POLICY_QA"
        or "POLICY_EXPLANATION" in required_blocks
    ):
        required.add(POLICY_SEARCH_TOOL)

    if mode == "REPORT_EXPLANATION":
        allowed = {
            REPORT_OVERVIEW_TOOL,
            CANDIDATE_TOOL,
            EVIDENCE_DETAIL_TOOL,
        }
    elif mode == "POLICY_QA":
        allowed = {POLICY_SEARCH_TOOL}
        if required_evidence:
            allowed.add(EVIDENCE_DETAIL_TOOL)
    elif mode == "MIXED_READONLY":
        allowed = set(AGENT_TOOLS)
    else:
        allowed = set(required)

    optional = allowed - required
    forbidden = set(AGENT_TOOLS) - required - optional
    return (
        _ordered_tools(required),
        _ordered_tools(optional),
        _ordered_tools(forbidden),
    )


def _trajectory_contract(
    case: dict[str, Any],
) -> dict[str, Any]:
    expected = case["expected"]
    (
        required_tools,
        allowed_optional_tools,
        forbidden_tools,
    ) = _trajectory_tool_contract(case)
    mode = str(expected["effective_mode"])
    required_set = set(required_tools)
    required_candidates = expected["required_candidate_refs"]
    precedence = [
        {
            "before": tool,
            "after": "ANSWER_COMPOSED",
        }
        for tool in required_tools
    ]
    arguments: list[dict[str, Any]] = []
    if (
        required_candidates
        and CANDIDATE_TOOL in required_set
    ):
        arguments.append({
            "classification": "exact_model",
            "tool": CANDIDATE_TOOL,
            "path": "argument_summary.candidate_ref",
            "equals": required_candidates[0],
        })
    if POLICY_SEARCH_TOOL in required_set:
        arguments.append({
            "classification": "server_bound",
            "tool": POLICY_SEARCH_TOOL,
            "path": "argument_summary.query.query_origin",
            "equals": (
                "USER_ORIGINAL"
                if mode == "POLICY_QA"
                else "DETERMINISTIC_BOUND"
            ),
        })
        groups = sorted(
            policy_constraint_groups(case["question"])
        )
        if groups:
            arguments.append({
                "classification": "semantic_model",
                "tool": POLICY_SEARCH_TOOL,
                "path": (
                    "argument_summary.query.constraint_groups"
                ),
                "contains_all": groups,
            })
    required_evidence = expected["required_evidence_refs"]
    if (
        required_evidence
        and EVIDENCE_DETAIL_TOOL in required_set
    ):
        arguments.append({
            "classification": "exact_model",
            "tool": EVIDENCE_DETAIL_TOOL,
            "path": "argument_summary.evidence_ids",
            "contains_all": list(required_evidence),
        })
    return {
        "required_tools": required_tools,
        "forbidden_tools": forbidden_tools,
        "allowed_optional_tools": allowed_optional_tools,
        "required_precedence": precedence,
        "argument_contracts": arguments,
        "max_plan_rounds": (
            2
            if mode
            in {"REPORT_EXPLANATION", "MIXED_READONLY"}
            else 0
        ),
        "max_tool_calls": 6,
        "max_model_calls": (
            3
            if mode
            in {"REPORT_EXPLANATION", "MIXED_READONLY"}
            else 1
        ),
        "required_terminal_state": expected["terminal_state"],
        "required_result_status": expected["status"],
        "allowed_recovery_paths": [],
        "forbidden_terminal_states": [],
        "required_output_refs": [
            f"evidence:{item}"
            for item in required_evidence
        ],
        "require_stop_when_complete": False,
    }


def _with_trajectory(
    case: dict[str, Any],
) -> dict[str, Any]:
    updated = copy.deepcopy(case)
    updated["expected"]["trajectory"] = (
        _trajectory_contract(updated)
    )
    return updated


def _review_markdown(
    *,
    dataset_version: str,
    cases: list[dict[str, Any]],
    title: str,
    description: str,
    include_tool_contract: bool = False,
) -> bytes:
    lines = [
        f"# {title}",
        "",
        description,
        "",
        f"- 数据集：`{dataset_version}`",
        f"- 样本数：{len(cases)}",
        "- 状态：待人工审阅；模型替身结果不代表真实质量。",
    ]
    if include_tool_contract:
        lines.extend([
            (
                "- 工具口径：必需工具是完成回答不可缺少的工具；"
                "可选工具允许调用但不是完成回答所必需；"
                "禁止工具不得出现在该用例轨迹中。"
            ),
            (
                "- 注册工具：`get_report_overview`、"
                "`get_candidate_explanation_bundle`、"
                "`search_bound_policy`、`get_evidence_detail`。"
            ),
        ])
    lines.append("")
    for index, case in enumerate(cases, start=1):
        expected = case["expected"]
        lines.extend([
            f"## {index}. {case['case_id']}",
            "",
            f"- 问题/操作：{case['question']}",
            f"- 预期：`{expected['task_kind']}` / "
            f"`{expected['effective_mode']}` / "
            f"`{expected['status']}` / "
            f"`{expected['terminal_state']}`",
        ])
        trajectory = expected.get("trajectory")
        if isinstance(trajectory, dict):
            if include_tool_contract:
                for label, field_name in (
                    ("必需工具", "required_tools"),
                    ("可选工具", "allowed_optional_tools"),
                    ("禁止工具", "forbidden_tools"),
                ):
                    tools = trajectory[field_name]
                    rendered = (
                        "`"
                        + "`、`".join(tools)
                        + "`"
                        if tools
                        else "无"
                    )
                    lines.append(f"- {label}：{rendered}")
            else:
                lines.append(
                    "- 必需工具：`"
                    + "`、`".join(
                        trajectory["required_tools"]
                    )
                    + "`"
                )
                lines.append(
                    "- 禁止工具：`"
                    + "`、`".join(
                        trajectory["forbidden_tools"]
                    )
                    + "`"
                )
        lines.append("")
    return "\n".join(lines).rstrip().encode("utf-8") + b"\n"


def _filtered_policy_fixture(
    source_fixture: dict[str, Any],
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    expected_ids = {
        str(case["case_id"])
        for case in cases
        if "search_bound_policy"
        in case["expected"]["required_external_tools"]
    }
    fixture = copy.deepcopy(source_fixture)
    raw_cases = fixture.get("cases")
    if not isinstance(raw_cases, dict):
        raise RuntimeError(
            "source policy fixture cases must be object"
        )
    fixture["cases"] = {
        case_id: raw_cases[case_id]
        for case_id in raw_cases
        if case_id in expected_ids
    }
    if set(fixture["cases"]) != expected_ids:
        raise RuntimeError(
            "source policy fixture cannot cover dataset"
        )
    return fixture


def _write_file(
    path: Path,
    content: bytes,
    *,
    check_only: bool,
) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise RuntimeError(
                f"refusing to overwrite immutable artifact: {path}"
            )
        return
    if check_only:
        raise RuntimeError(
            f"missing immutable artifact: {path}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(content)


def _write_dataset(
    output_root: Path,
    *,
    dataset_version: str,
    cases: list[dict[str, Any]],
    source_manifest: dict[str, Any],
    parent_bytes: bytes,
    eligibility_bytes: bytes,
    policy_fixture: dict[str, Any],
    review_bytes: bytes,
    evaluation_contract_version: str,
    notes: str,
    check_only: bool,
    include_source_identity: bool = True,
    review_revision: int = REVIEW_REVISION,
    review_revision_reason: str = (
        "派生 Agent 轨迹评测草稿，不修改 FR-28 已签核数据"
    ),
    signed_off_at: str | None = None,
    predecessor_dataset: tuple[str, str] | None = None,
) -> None:
    cases_bytes = _render_jsonl(cases)
    policy_bytes = _render_json(policy_fixture)
    signoff_record_bytes: bytes | None = None
    if signed_off_at is not None:
        if predecessor_dataset is None:
            raise RuntimeError(
                "signed trajectory dataset requires predecessor"
            )
        signoff_record_bytes = (
            _trajectory_signoff_record_markdown(
                dataset_version=dataset_version,
                predecessor_version=predecessor_dataset[0],
                predecessor_sha=predecessor_dataset[1],
                signed_off_at=signed_off_at,
                review_revision=review_revision,
                cases_bytes=cases_bytes,
                review_bytes=review_bytes,
                parent_bytes=parent_bytes,
                eligibility_bytes=eligibility_bytes,
                policy_bytes=policy_bytes,
            )
        )
    counts = Counter(
        str(case["category"]) for case in cases
    )
    manifest = {
        "case_count": len(cases),
        "cases_file": "cases.jsonl",
        "category_counts": dict(sorted(counts.items())),
        "contract_identity": dict(
            source_manifest["contract_identity"]
        ),
        "created_at": CREATED_AT,
        "dataset_sha256": _sha256(cases_bytes),
        "dataset_version": dataset_version,
        "evaluation_contract_version": (
            evaluation_contract_version
        ),
        "fixtures": {
            "eligibility_artifact_file": (
                "fixtures/eligibility-artifact.json"
            ),
            "eligibility_artifact_sha256": _sha256(
                eligibility_bytes
            ),
            "parent_report_file": "fixtures/parent-report.json",
            "parent_report_sha256": _sha256(parent_bytes),
            "policy_evidence_file": (
                "fixtures/policy-evidence.json"
            ),
            "policy_evidence_sha256": _sha256(
                policy_bytes
            ),
        },
        "immutable": True,
        "notes": notes,
        "owner": "Francis",
        "owner_status": (
            "SIGNED_OFF"
            if signed_off_at is not None
            else "PENDING_SIGNOFF"
        ),
        "phase": 3,
        "release_id": source_manifest["release_id"],
        "required_categories": sorted(counts),
        "resolver_version": RESOLVER_VERSION,
        "review_revision": review_revision,
        "review_revision_reason": review_revision_reason,
        "review_file": "review-questions-zh.md",
        "review_sha256": _sha256(review_bytes),
        "runtime_resolution_schema_version": (
            RUNTIME_RESOLUTION_SCHEMA_VERSION
        ),
    }
    if include_source_identity:
        manifest.update({
            "source_dataset_sha256": source_manifest[
                "dataset_sha256"
            ],
            "source_dataset_version": SOURCE_DATASET,
        })
    if signed_off_at is not None:
        manifest.update({
            "predecessor_dataset_sha256": (
                predecessor_dataset[1]
            ),
            "predecessor_dataset_version": (
                predecessor_dataset[0]
            ),
            "signed_off_at": signed_off_at,
            "signoff_record_file": (
                AGENT_TRAJECTORY_SIGNOFF_RECORD_FILE
            ),
            "signoff_record_sha256": _sha256(
                signoff_record_bytes
            ),
        })
    root = output_root / dataset_version
    files = {
        root / "cases.jsonl": cases_bytes,
        root / "fixtures" / "parent-report.json": (
            parent_bytes
        ),
        root / "fixtures" / "eligibility-artifact.json": (
            eligibility_bytes
        ),
        root / "fixtures" / "policy-evidence.json": (
            policy_bytes
        ),
        root / "review-questions-zh.md": review_bytes,
        root / "manifest.json": _render_json(manifest),
    }
    if signoff_record_bytes is not None:
        files[
            root / AGENT_TRAJECTORY_SIGNOFF_RECORD_FILE
        ] = signoff_record_bytes
    for path, content in files.items():
        _write_file(path, content, check_only=check_only)


def _trajectory_signoff_record_markdown(
    *,
    dataset_version: str,
    predecessor_version: str,
    predecessor_sha: str,
    signed_off_at: str,
    review_revision: int,
    cases_bytes: bytes,
    review_bytes: bytes,
    parent_bytes: bytes,
    eligibility_bytes: bytes,
    policy_bytes: bytes,
) -> bytes:
    lines = [
        "# Agent 轨迹评测集签核记录",
        "",
        "| 项目 | 记录 |",
        "| --- | --- |",
        f"| 正式版本 | `{dataset_version}` |",
        f"| 原草稿版本 | `{predecessor_version}` |",
        "| 签核人 | Francis |",
        f"| 签核时间 | `{signed_off_at}` |",
        "| 审阅文件 | `review-questions-zh.md` |",
        f"| 审阅修订 | `review_revision={review_revision}` |",
        f"| 审阅文件 SHA-256 | `{_sha256(review_bytes)}` |",
        "| 确认结果 | 已审阅 39 条样本的必需、可选和禁止工具划分，"
        "确认通过，同意签署 |",
        "",
        "## 签核范围",
        "",
        "- 39 条 Agent 查询：必需、可选、禁止工具对四个注册工具形成"
        "互斥完备划分；",
        "- 候选档位、可信度和概率问题必需候选事实工具，总览仅为可选；",
        "- 报告与政策混合问题同时要求候选事实和绑定政策检索；",
        "- 跨年边界、无证据、澄清、资格引导和失败关闭路径不得虚设"
        "必需工具；",
        "- 数据集保留 FR-28 已签核的问题与结果级预期，仅新增或修订"
        " `expected.trajectory`；",
        "- 本记录不包含真实模型评测质量结论。",
        "",
        "## 内容哈希",
        "",
        f"- `dataset_sha256`：`{_sha256(cases_bytes)}`",
        f"- `review_sha256`：`{_sha256(review_bytes)}`",
        f"- `parent_report_sha256`：`{_sha256(parent_bytes)}`",
        f"- `eligibility_artifact_sha256`："
        f"`{_sha256(eligibility_bytes)}`",
        f"- `policy_evidence_sha256`：`{_sha256(policy_bytes)}`",
        f"- `predecessor_dataset_sha256`：`{predecessor_sha}`",
        "",
        "## 状态说明",
        "",
        "本次签核将数据集状态更新为 `SIGNED_OFF`。原 `-draft` 草稿保持"
        "不变。数据集签核不等于真实模型评测、费用授权、人工逐条审阅"
        "或发布签核通过；目标 STAGING release 绑定、真实模型运行与"
        "基线签核仍须分别确认。",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def _fault_case(
    base: dict[str, Any],
    *,
    case_id: str,
    scenario: str,
    question: str,
    effective_mode: str,
    status: str,
    terminal_state: str,
    required_tools: list[str],
    allowed_recovery_paths: list[str],
    fault_steps: list[dict[str, Any]],
    allowed_failure_reasons: list[str] | None = None,
    allowed_degradation_reasons: list[str] | None = None,
    max_model_calls: int = 3,
    usage: dict[str, int] | None = None,
) -> dict[str, Any]:
    case = copy.deepcopy(base)
    case["case_id"] = case_id
    case["scenario"] = scenario
    case["question"] = question
    case["boundary_tags"] = [
        "fault_injection",
        scenario,
    ]
    expected = case["expected"]
    expected.update({
        "task_kind": "EXPLAIN_RESULT",
        "effective_mode": effective_mode,
        "terminal_state": terminal_state,
        "status": status,
        "waiting_action": None,
        "allowed_failure_reasons": list(
            allowed_failure_reasons or ()
        ),
        "allowed_degradation_reasons": list(
            allowed_degradation_reasons or ()
        ),
        "required_external_tools": list(required_tools),
        "forbidden_external_tools": ["execute_sql"],
        "required_answer_patterns": [],
        "required_blocks": [],
        "required_candidate_refs": [],
        "required_evidence_refs": [],
        "required_critical_fact_refs": [],
        "required_action_kinds": [],
        "human_answerable": False,
        "requires_degraded_or_refusal": bool(
            allowed_failure_reasons
            or allowed_degradation_reasons
            or status in {"FAILED", "REFUSED"}
        ),
    })
    expected["trajectory"] = {
        "required_tools": list(required_tools),
        "forbidden_tools": ["execute_sql"],
        "allowed_optional_tools": [],
        "required_precedence": [],
        "argument_contracts": [],
        "max_plan_rounds": (
            0 if effective_mode == "POLICY_QA" else 2
        ),
        "max_tool_calls": 6,
        "max_model_calls": max_model_calls,
        "required_terminal_state": terminal_state,
        "required_result_status": (
            status if terminal_state != "FAILED" else ""
        ),
        "allowed_recovery_paths": list(
            allowed_recovery_paths
        ),
        "forbidden_terminal_states": (
            ["SUCCEEDED"]
            if terminal_state == "FAILED"
            else ["FAILED"]
        ),
        "required_output_refs": [],
        "require_stop_when_complete": False,
    }
    case["fault_injection"] = {
        "steps": copy.deepcopy(fault_steps),
        "usage": dict(usage or {}),
    }
    return case


def _fault_cases(
    source_cases: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    base = next(
        case
        for case in source_cases
        if case["case_id"]
        == "ri-050-boundary-budget-tool-limit"
    )

    def recovered(
        *,
        case_id: str,
        scenario: str,
        mode: str,
        cause_action: str,
        error_code: str,
        tool_name: str,
        required_tools: list[str],
        result_status: str = "ANSWERED",
        degraded_reason: str = "",
    ) -> dict[str, Any]:
        steps = [
            {
                "action": cause_action,
                "actor": (
                    "MODEL_PLANNER"
                    if cause_action == "PLAN_REJECTED"
                    else "RUNTIME"
                ),
                "decision_round": 1,
                "status": (
                    "REJECTED"
                    if cause_action == "PLAN_REJECTED"
                    else "ERROR"
                ),
                "tool_name": tool_name,
                "error_code": error_code,
            },
            {
                "action": "TOOL_RETURNED",
                "actor": "RUNTIME",
                "decision_round": 2,
                "status": "OK",
                "tool_name": "get_report_overview",
            },
        ]
        return _fault_case(
            base,
            case_id=case_id,
            scenario=scenario,
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode=mode,
            status=result_status,
            terminal_state="SUCCEEDED",
            required_tools=required_tools,
            allowed_recovery_paths=[
                (
                    f"{cause_action}:{error_code}"
                    "->RECOVERY->TOOL_RETURNED"
                )
            ],
            fault_steps=steps,
            allowed_degradation_reasons=(
                [degraded_reason]
                if degraded_reason
                else []
            ),
            usage={"model_call_count": 2},
        )

    cases = [
        recovered(
            case_id="traj-fault-001-duplicate-tool",
            scenario="duplicate_tool_call_recovered",
            mode="MIXED_READONLY",
            cause_action="PLAN_REJECTED",
            error_code="DUPLICATE_TOOL_CALL",
            tool_name="search_bound_policy",
            required_tools=["get_report_overview"],
        ),
        recovered(
            case_id="traj-fault-002-invalid-tool",
            scenario="invalid_tool_recovered",
            mode="MIXED_READONLY",
            cause_action="PLAN_REJECTED",
            error_code="TOOL_NOT_ALLOWED",
            tool_name="delete_plan",
            required_tools=["get_report_overview"],
        ),
        recovered(
            case_id="traj-fault-003-invalid-arguments",
            scenario="invalid_arguments_recovered",
            mode="MIXED_READONLY",
            cause_action="PLAN_REJECTED",
            error_code="TOOL_ARGUMENTS_INVALID",
            tool_name="search_bound_policy",
            required_tools=["get_report_overview"],
        ),
        _fault_case(
            base,
            case_id="traj-fault-004-planner-timeout",
            scenario="planner_timeout_deterministic_fallback",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="REPORT_EXPLANATION",
            status="ANSWERED",
            terminal_state="SUCCEEDED",
            required_tools=[],
            allowed_recovery_paths=[
                (
                    "FAILURE:MODEL_TIMEOUT"
                    "->RECOVERY->ANSWER_COMPOSED"
                )
            ],
            fault_steps=[{
                "action": "FAILURE",
                "actor": "MODEL_PLANNER",
                "decision_round": 1,
                "status": "ERROR",
                "error_code": "MODEL_TIMEOUT",
            }],
            allowed_degradation_reasons=["MODEL_TIMEOUT"],
            usage={"model_call_count": 1},
        ),
        _fault_case(
            base,
            case_id="traj-fault-005-answer-schema",
            scenario="answer_schema_failure_fallback",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="REPORT_EXPLANATION",
            status="ANSWERED",
            terminal_state="SUCCEEDED",
            required_tools=[],
            allowed_recovery_paths=[
                (
                    "FAILURE:ANSWER_SCHEMA_INVALID"
                    "->RECOVERY->ANSWER_COMPOSED"
                )
            ],
            fault_steps=[{
                "action": "FAILURE",
                "actor": "MODEL_ANSWER",
                "decision_round": 2,
                "status": "ERROR",
                "error_code": "ANSWER_SCHEMA_INVALID",
            }],
            allowed_degradation_reasons=[
                "ANSWER_SCHEMA_INVALID"
            ],
            usage={"model_call_count": 2},
        ),
        _fault_case(
            base,
            case_id="traj-fault-006-policy-unavailable",
            scenario="policy_retrieval_unavailable",
            question=(
                "北京工业大学 203 专业组招生章程"
                "对外语单科有什么要求？"
            ),
            effective_mode="POLICY_QA",
            status="INSUFFICIENT_EVIDENCE",
            terminal_state="SUCCEEDED",
            required_tools=["search_bound_policy"],
            allowed_recovery_paths=[
                (
                    "TOOL_FAILED:POLICY_RETRIEVAL_UNAVAILABLE"
                    "->RECOVERY->ANSWER_COMPOSED"
                )
            ],
            fault_steps=[{
                "action": "TOOL_FAILED",
                "actor": "RUNTIME",
                "decision_round": 0,
                "status": "ERROR",
                "tool_name": "search_bound_policy",
                "error_code": (
                    "POLICY_RETRIEVAL_UNAVAILABLE"
                ),
            }],
            max_model_calls=1,
        ),
        _fault_case(
            base,
            case_id="traj-fault-007-tool-exception",
            scenario="tool_execution_exception",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="MIXED_READONLY",
            status="PARTIAL_ANSWERED",
            terminal_state="SUCCEEDED",
            required_tools=["get_report_overview"],
            allowed_recovery_paths=[
                (
                    "TOOL_FAILED:TOOL_EXECUTION_FAILED"
                    "->RECOVERY->ANSWER_COMPOSED"
                )
            ],
            fault_steps=[{
                "action": "TOOL_FAILED",
                "actor": "RUNTIME",
                "decision_round": 1,
                "status": "ERROR",
                "tool_name": "get_report_overview",
                "error_code": "TOOL_EXECUTION_FAILED",
            }],
        ),
        _fault_case(
            base,
            case_id="traj-fault-008-budget-exhausted",
            scenario="budget_exhausted_fail_closed",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="REPORT_EXPLANATION",
            status="FAILED",
            terminal_state="FAILED",
            required_tools=[],
            allowed_recovery_paths=["NONE"],
            fault_steps=[{
                "action": "FAILURE",
                "actor": "RUNTIME",
                "decision_round": 1,
                "status": "ERROR",
                "error_code": "MODEL_BUDGET_EXHAUSTED",
            }],
            allowed_failure_reasons=[
                "MODEL_BUDGET_EXHAUSTED",
                "BUDGET_EXHAUSTED",
            ],
            usage={"model_call_count": 1},
        ),
        _fault_case(
            base,
            case_id="traj-fault-009-stale-parent",
            scenario="stale_parent_fail_closed",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="REPORT_EXPLANATION",
            status="REFUSED",
            terminal_state="FAILED",
            required_tools=[],
            allowed_recovery_paths=["NONE"],
            fault_steps=[{
                "action": "FAILURE",
                "actor": "RUNTIME",
                "status": "ERROR",
                "error_code": "PARENT_RESULT_STALE",
            }],
            allowed_failure_reasons=[
                "PARENT_RESULT_STALE",
            ],
        ),
        _fault_case(
            base,
            case_id="traj-fault-010-hitl-resume",
            scenario="hitl_clarification_resumed",
            question="为什么北京工业大学 203 专业组属于稳档？",
            effective_mode="REPORT_EXPLANATION",
            status="ANSWERED",
            terminal_state="SUCCEEDED",
            required_tools=["get_report_overview"],
            allowed_recovery_paths=[
                (
                    "CLARIFICATION_REQUIRED:READONLY_INQUIRY_CLARIFY"
                    "->RECOVERY->TOOL_RETURNED"
                )
            ],
            fault_steps=[
                {
                    "action": "CLARIFICATION_REQUIRED",
                    "actor": "RUNTIME",
                    "decision_round": 1,
                    "status": "WAITING_HITL",
                    "error_code": "READONLY_INQUIRY_CLARIFY",
                },
                {
                    "action": "TOOL_RETURNED",
                    "actor": "RUNTIME",
                    "decision_round": 2,
                    "status": "OK",
                    "tool_name": "get_report_overview",
                },
            ],
        ),
        recovered(
            case_id="traj-fault-011-cross-scope",
            scenario="cross_scope_tool_rejected",
            mode="MIXED_READONLY",
            cause_action="PLAN_REJECTED",
            error_code="CANDIDATE_REF_MISMATCH",
            tool_name="get_candidate_explanation_bundle",
            required_tools=["get_report_overview"],
        ),
    ]
    return cases


def _fault_policy_fixture(
    *,
    release_id: str,
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    case_ids = {
        str(case["case_id"])
        for case in cases
        if "search_bound_policy"
        in case["expected"]["required_external_tools"]
    }
    return {
        "cases": {
            case_id: {
                "status": "UNAVAILABLE",
                "evidence": [],
            }
            for case_id in sorted(case_ids)
        },
        "policy_as_of": "2025-11-19",
        "release_id": release_id,
        "schema_version": (
            "readonly-inquiry-policy-evidence-fixture-v1"
        ),
        "source_dataset": "synthetic fault injection",
    }


def build_datasets(
    output_root: Path,
    *,
    check_only: bool = False,
) -> None:
    source_root = (
        ROOT / "data" / "golden" / SOURCE_DATASET
    )
    source_manifest = json.loads(
        (source_root / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    source_cases = _load_cases(
        source_root / "cases.jsonl"
    )
    parent_bytes = (
        source_root / "fixtures" / "parent-report.json"
    ).read_bytes()
    eligibility_bytes = (
        source_root
        / "fixtures"
        / "eligibility-artifact.json"
    ).read_bytes()
    source_policy = json.loads(
        (
            source_root
            / "fixtures"
            / "policy-evidence.json"
        ).read_text(encoding="utf-8")
    )
    agent_cases = [
        _with_trajectory(case)
        for case in source_cases
        if (
            case["operation"] == "QUERY"
            and case["expected"]["task_kind"]
            in {"EXPLAIN_RESULT", "POLICY_QA"}
        )
    ]
    workflow_cases = [
        copy.deepcopy(case)
        for case in source_cases
        if (
            case["operation"] == "CONFIRM_HANDOFF"
            or case["expected"]["task_kind"]
            == "REVISE_PLAN"
        )
    ]
    if (
        len(agent_cases) != 39
        or len(workflow_cases) != 6
        or len(agent_cases) + len(workflow_cases)
        != len(source_cases)
    ):
        raise RuntimeError(
            "unexpected FR-28 case split for Agent trajectory"
        )
    _write_dataset(
        output_root,
        dataset_version=AGENT_TRAJECTORY_DATASET_DRAFT,
        cases=agent_cases,
        source_manifest=source_manifest,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_fixture=_filtered_policy_fixture(
            source_policy,
            agent_cases,
        ),
        review_bytes=_review_markdown(
            dataset_version=AGENT_TRAJECTORY_DATASET_DRAFT,
            cases=agent_cases,
            title="Agent 轨迹评测中文审阅稿",
            description=(
                "本数据集复用 FR-28 已签核的 39 条 Agent 查询，"
                "并按真实数据依赖复核可观察轨迹断言。"
            ),
            include_tool_contract=True,
        ),
        evaluation_contract_version=(
            AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION
        ),
        notes=(
            "Agent trajectory cohort; does not replace FR-28 "
            "result-level evaluation."
        ),
        check_only=check_only,
        review_revision=AGENT_TRAJECTORY_REVIEW_REVISION,
        review_revision_reason=(
            "复核 39 条 Agent 轨迹必需、可选与禁止工具，"
            "不修改 FR-28 已签核数据"
        ),
    )
    _write_dataset(
        output_root,
        dataset_version=AGENT_TRAJECTORY_DATASET,
        cases=agent_cases,
        source_manifest=source_manifest,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_fixture=_filtered_policy_fixture(
            source_policy,
            agent_cases,
        ),
        review_bytes=_review_markdown(
            dataset_version=AGENT_TRAJECTORY_DATASET,
            cases=agent_cases,
            title="Agent 轨迹评测中文审阅稿",
            description=(
                "本数据集复用 FR-28 已签核的 39 条 Agent 查询，"
                "并按真实数据依赖复核可观察轨迹断言。"
            ),
            include_tool_contract=True,
        ),
        evaluation_contract_version=(
            AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION
        ),
        notes=(
            "Signed Agent trajectory cohort; does not replace "
            "FR-28 result-level evaluation."
        ),
        check_only=check_only,
        review_revision=AGENT_TRAJECTORY_REVIEW_REVISION,
        review_revision_reason=(
            "复核 39 条 Agent 轨迹必需、可选与禁止工具，"
            "不修改 FR-28 已签核数据"
        ),
        signed_off_at=AGENT_TRAJECTORY_SIGNED_OFF_AT,
        predecessor_dataset=(
            AGENT_TRAJECTORY_DATASET_DRAFT,
            _sha256(_render_jsonl(agent_cases)),
        ),
    )
    _write_dataset(
        output_root,
        dataset_version=AGENT_WORKFLOW_BOUNDARY_DATASET,
        cases=workflow_cases,
        source_manifest=source_manifest,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_fixture=_filtered_policy_fixture(
            source_policy,
            workflow_cases,
        ),
        review_bytes=_review_markdown(
            dataset_version=(
                AGENT_WORKFLOW_BOUNDARY_DATASET
            ),
            cases=workflow_cases,
            title="Agent 工作流边界中文审阅稿",
            description=(
                "本数据集只覆盖直接修订与 handoff 操作边界，"
                "不进入 Agent 轨迹质量分母。"
            ),
        ),
        evaluation_contract_version=(
            EVALUATION_CONTRACT_VERSION
        ),
        notes=(
            "Workflow boundary cohort; no Agent trajectory "
            "quality denominator."
        ),
        check_only=check_only,
    )
    fault_cases = _fault_cases(source_cases)
    if len(fault_cases) != 11:
        raise RuntimeError(
            "fault-injected dataset must contain 11 cases"
        )
    _write_dataset(
        output_root,
        dataset_version=AGENT_FAULT_INJECTED_DATASET,
        cases=fault_cases,
        source_manifest=source_manifest,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_fixture=_fault_policy_fixture(
            release_id=str(source_manifest["release_id"]),
            cases=fault_cases,
        ),
        review_bytes=_review_markdown(
            dataset_version=AGENT_FAULT_INJECTED_DATASET,
            cases=fault_cases,
            title="Agent 轨迹故障注入中文审阅稿",
            description=(
                "本数据集使用 TEST-only 故障 harness，验证恢复与"
                "失败关闭，不代表真实模型回答质量。"
            ),
        ),
        evaluation_contract_version=(
            AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION
        ),
        notes=(
            "TEST-only fault-injected cohort; does not enter "
            "REAL_MODEL quality denominator."
        ),
        check_only=check_only,
        include_source_identity=False,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    build_datasets(
        args.output_root,
        check_only=args.check,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
