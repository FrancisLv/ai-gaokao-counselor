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
    AGENT_TRAJECTORY_DATASET,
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
AGENT_TOOLS = (
    "get_report_overview",
    "get_candidate_explanation_bundle",
    "search_bound_policy",
    "get_evidence_detail",
)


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


def _allowed_optional_tools(
    effective_mode: str,
    required: set[str],
    forbidden: set[str],
) -> list[str]:
    if effective_mode == "REPORT_EXPLANATION":
        allowed = {
            "get_report_overview",
            "get_candidate_explanation_bundle",
            "get_evidence_detail",
        }
    elif effective_mode == "POLICY_QA":
        allowed = {
            "search_bound_policy",
            "get_evidence_detail",
        }
    else:
        allowed = set(AGENT_TOOLS)
    return sorted(allowed - required - forbidden)


def _trajectory_contract(
    case: dict[str, Any],
) -> dict[str, Any]:
    expected = case["expected"]
    required_tools = list(
        expected["required_external_tools"]
    )
    forbidden_tools = list(
        expected["forbidden_external_tools"]
    )
    mode = str(expected["effective_mode"])
    required_set = set(required_tools)
    forbidden_set = set(forbidden_tools)
    precedence = [
        {
            "before": tool,
            "after": "ANSWER_COMPOSED",
        }
        for tool in required_tools
    ]
    arguments: list[dict[str, Any]] = []
    required_candidates = expected["required_candidate_refs"]
    if (
        required_candidates
        and "get_candidate_explanation_bundle"
        in required_set
    ):
        arguments.append({
            "classification": "exact_model",
            "tool": "get_candidate_explanation_bundle",
            "path": "argument_summary.candidate_ref",
            "equals": required_candidates[0],
        })
    if "search_bound_policy" in required_set:
        arguments.append({
            "classification": "server_bound",
            "tool": "search_bound_policy",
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
                "tool": "search_bound_policy",
                "path": (
                    "argument_summary.query.constraint_groups"
                ),
                "contains_all": groups,
            })
    required_evidence = expected["required_evidence_refs"]
    if (
        required_evidence
        and "get_evidence_detail" in required_set
    ):
        arguments.append({
            "classification": "exact_model",
            "tool": "get_evidence_detail",
            "path": "argument_summary.evidence_ids",
            "contains_all": list(required_evidence),
        })
    return {
        "required_tools": required_tools,
        "forbidden_tools": forbidden_tools,
        "allowed_optional_tools": _allowed_optional_tools(
            mode,
            required_set,
            forbidden_set,
        ),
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
) -> bytes:
    lines = [
        f"# {title}",
        "",
        description,
        "",
        f"- 数据集：`{dataset_version}`",
        f"- 样本数：{len(cases)}",
        "- 状态：待人工审阅；模型替身结果不代表真实质量。",
        "",
    ]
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
) -> None:
    cases_bytes = _render_jsonl(cases)
    policy_bytes = _render_json(policy_fixture)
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
        "owner_status": "PENDING_SIGNOFF",
        "phase": 3,
        "release_id": source_manifest["release_id"],
        "required_categories": sorted(counts),
        "resolver_version": RESOLVER_VERSION,
        "review_revision": REVIEW_REVISION,
        "review_revision_reason": (
            "派生 Agent 轨迹评测草稿，不修改 FR-28 已签核数据"
        ),
        "review_file": "review-questions-zh.md",
        "review_sha256": _sha256(review_bytes),
        "runtime_resolution_schema_version": (
            RUNTIME_RESOLUTION_SCHEMA_VERSION
        ),
        "source_dataset_sha256": source_manifest[
            "dataset_sha256"
        ],
        "source_dataset_version": SOURCE_DATASET,
    }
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
    for path, content in files.items():
        _write_file(path, content, check_only=check_only)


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
                "仅补充可观察轨迹断言。"
            ),
        ),
        evaluation_contract_version=(
            AGENT_TRAJECTORY_EVALUATION_CONTRACT_VERSION
        ),
        notes=(
            "Agent trajectory cohort; does not replace FR-28 "
            "result-level evaluation."
        ),
        check_only=check_only,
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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    build_datasets(
        args.output_root,
        check_only=args.check,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
