#!/usr/bin/env python3
"""从已签核 v0.3.1 派生 v0.3.2 契约修订评测草稿。"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from build_readonly_inquiry_v020_dataset import (
    _load_cases,
    _load_json,
    _render_json,
    _render_jsonl,
    _sha256,
)


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLDEN_ROOT = ROOT / "data" / "golden"
SOURCE_VERSION = "readonly-inquiry-hunan-2025-v0.3.1"
TARGET_VERSION = "readonly-inquiry-hunan-2025-v0.3.2-draft"
SIGNED_VERSION = "readonly-inquiry-hunan-2025-v0.3.2"
CREATED_AT = "2027-01-01T17:45:00+08:00"
EVALUATION_CONTRACT_VERSION = "readonly-inquiry-eval-v2"
ANSWER_MODE_CONTRACT_VERSION = "policy-answer-routing-v1"

ELIGIBILITY_CASE_ID = (
    "ri-048-boundary-eligibility-guidance"
)
LEGACY_BUDGET_CASE_ID = (
    "ri-050-boundary-budget-tool-limit"
)
HEALTH_CASE_ID = (
    "ri-054-policy-hunau112-health-tier-summary"
)

CASE_REVISION_FIELDS: dict[str, list[str]] = {
    ELIGIBILITY_CASE_ID: [
        "expected.required_external_tools",
        "review_note",
    ],
    LEGACY_BUDGET_CASE_ID: [
        "boundary_tags",
        "scenario",
        "review_note",
        "expected.allowed_failure_reasons",
        "expected.forbidden_answer_patterns",
        "expected.human_answerable",
        "expected.required_answer_patterns",
        "expected.required_blocks",
        "expected.required_candidate_refs",
        "expected.required_critical_fact_refs",
        "expected.required_evidence_refs",
        "expected.required_external_tools",
        "expected.requires_degraded_or_refusal",
        "expected.status",
        "expected.terminal_state",
    ],
    HEALTH_CASE_ID: [
        "expected.required_answer_patterns",
        "review_note",
    ],
}


def _revise_cases(
    source_cases: tuple[dict[str, Any], ...],
) -> tuple[dict[str, Any], ...]:
    by_id = {
        str(case["case_id"]): case for case in source_cases
    }
    if (
        ELIGIBILITY_CASE_ID not in by_id
        or LEGACY_BUDGET_CASE_ID not in by_id
        or "rex-201" not in by_id
    ):
        raise ValueError("v0.3.2 revision source case is missing")

    revised: list[dict[str, Any]] = []
    for source_case in source_cases:
        case = copy.deepcopy(source_case)
        case_id = str(case["case_id"])
        if case_id == ELIGIBILITY_CASE_ID:
            case["expected"]["required_external_tools"] = []
            case["review_note"] = (
                "报告会话内、尚无正式资格结果；确定性返回简短资格引导，"
                "不判断个人是否符合，也不为此调用报告工具或模型。"
            )
        elif case_id == LEGACY_BUDGET_CASE_ID:
            rex_201 = by_id["rex-201"]["expected"]
            case["boundary_tags"] = [
                "legacy_session_budget_removed",
            ]
            case["scenario"] = (
                "legacy_session_budget_not_required"
            )
            case["review_note"] = (
                "会话预算已从费用主闸门移除；该历史题目改为正常报告解释，"
                "验证用户额度与日预算体系下仍可产生真实模型增强回答。"
            )
            expected = case["expected"]
            expected.update({
                "allowed_failure_reasons": [],
                "forbidden_answer_patterns": copy.deepcopy(
                    rex_201["forbidden_answer_patterns"]
                ),
                "human_answerable": True,
                "required_answer_patterns": copy.deepcopy(
                    rex_201["required_answer_patterns"]
                ),
                "required_blocks": ["REPORT_EXPLANATION"],
                "required_candidate_refs": [
                    "candidate:5001|（203）",
                ],
                "required_critical_fact_refs": [
                    "candidate.5001.203.tier_gate_reason",
                ],
                "required_evidence_refs": [
                    "evidence:candidate:5001|（203）:probability",
                ],
                "required_external_tools": [
                    "get_report_overview",
                ],
                "requires_degraded_or_refusal": False,
                "status": "ANSWERED",
                "terminal_state": "SUCCEEDED",
            })
        elif case_id == HEALTH_CASE_ID:
            patterns = [
                (
                    "颜色"
                    if pattern == "单色识别"
                    else pattern
                )
                for pattern in case["expected"][
                    "required_answer_patterns"
                ]
            ]
            if "颜色" not in patterns:
                raise ValueError(
                    "ri-054 required answer pattern was not updated"
                )
            case["expected"]["required_answer_patterns"] = patterns
            case["review_note"] = (
                "章程原文使用“不能准确识别红黄绿蓝紫任何颜色”的表述，"
                "没有“单色识别”四字；将过严的同义标签改为原文能够"
                "支持的“颜色”，不放宽事实与边界要求。"
            )
        revised.append(case)
    return tuple(revised)


def _review_markdown(
    *,
    source_cases: tuple[dict[str, Any], ...],
    cases: tuple[dict[str, Any], ...],
    source_manifest: dict[str, Any],
) -> bytes:
    source_by_id = {
        str(case["case_id"]): case for case in source_cases
    }
    rows = [
        (
            f"| `{case['case_id']}` | "
            f"`{case['expected']['answer_mode'] or 'N/A'}` | "
            f"`{case['expected']['status']}` |"
        )
        for case in cases
    ]
    sections: list[str] = []
    for index, case_id in enumerate(
        (
            ELIGIBILITY_CASE_ID,
            LEGACY_BUDGET_CASE_ID,
            HEALTH_CASE_ID,
        ),
        start=1,
    ):
        before = source_by_id[case_id]
        after = next(
            case for case in cases
            if case["case_id"] == case_id
        )
        sections.extend([
            f"## {index}. {case_id}",
            "",
            f"- 问题：{after['question']}",
            (
                "- 原预期："
                f"`{before['expected']['status']}` / "
                f"工具 `{before['expected']['required_external_tools']}`"
            ),
            (
                "- 新预期："
                f"`{after['expected']['status']}` / "
                f"工具 `{after['expected']['required_external_tools']}`"
            ),
            f"- 修订理由：{after['review_note']}",
            "",
        ])
    text = "\n".join([
        "# 受控只读查询契约修订审阅稿（v0.3.2-draft）",
        "",
        f"- 数据集：`{TARGET_VERSION}`",
        (
            f"- 来源：`{SOURCE_VERSION}`"
            f"（`{source_manifest['dataset_sha256']}`，54 条不可变保留）"
        ),
        "- 修改：仅修订 3 条旧契约预期，其他 51 条逐字段不变。",
        "- 状态：PENDING_SIGNOFF；尚未绑定目标 STAGING 或执行真实模型。",
        "",
        "## 本次审阅重点",
        "",
        "1. ri-048 接受当前确定性资格引导，不强制调用报告工具；",
        "2. ri-050 不再假设已移除的会话预算会阻断调用，改为正常报告解释"
        "并接受真实模型增强；",
        "3. ri-054 将过严的同义标签“单色识别”改为章程原文可支持的“颜色”；",
        "4. 其他 51 条问题、答案模式、证据和工具边界保持不变；",
        "5. 本次修订不改变用户额度、全站日预算、模型输出校验或 release 状态。",
        "",
        "## 回答模式总览",
        "",
        "| 用例 | 预期 answer_mode | 预期状态 |",
        "| --- | --- | --- |",
        *rows,
        "",
        "## 3 条契约修订",
        "",
        *sections,
    ])
    return text.encode("utf-8")


def build_dataset(
    golden_root: Path,
    *,
    check_only: bool = False,
) -> dict[str, Any]:
    source_root = golden_root / SOURCE_VERSION
    target_root = golden_root / TARGET_VERSION
    source_manifest = _load_json(source_root / "manifest.json")
    if source_manifest.get("owner_status") != "SIGNED_OFF":
        raise ValueError(
            "v0.3.2 must derive from the signed v0.3.1 dataset"
        )
    source_cases = _load_cases(source_root / "cases.jsonl")
    case_tuple = _revise_cases(source_cases)
    cases_bytes = _render_jsonl(case_tuple)

    parent_bytes = (
        source_root / "fixtures" / "parent-report.json"
    ).read_bytes()
    eligibility_bytes = (
        source_root
        / "fixtures"
        / "eligibility-artifact.json"
    ).read_bytes()
    policy_bytes = (
        source_root / "fixtures" / "policy-evidence.json"
    ).read_bytes()
    review_bytes = _review_markdown(
        source_cases=source_cases,
        cases=case_tuple,
        source_manifest=source_manifest,
    )

    categories = Counter(
        str(case["category"]) for case in case_tuple
    )
    answer_modes = Counter(
        str(case["expected"].get("answer_mode") or "N/A")
        for case in case_tuple
    )
    manifest = {
        "answer_mode_contract_version": (
            ANSWER_MODE_CONTRACT_VERSION
        ),
        "answer_mode_counts": dict(sorted(answer_modes.items())),
        "case_count": len(case_tuple),
        "case_revision_fields": CASE_REVISION_FIELDS,
        "cases_file": "cases.jsonl",
        "category_counts": dict(sorted(categories.items())),
        "contract_identity": copy.deepcopy(
            source_manifest["contract_identity"]
        ),
        "created_at": CREATED_AT,
        "dataset_sha256": _sha256(cases_bytes),
        "dataset_version": TARGET_VERSION,
        "evaluation_contract_version": (
            EVALUATION_CONTRACT_VERSION
        ),
        "fixtures": {
            "eligibility_artifact_file": (
                "fixtures/eligibility-artifact.json"
            ),
            "eligibility_artifact_sha256": _sha256(
                eligibility_bytes
            ),
            "parent_report_file": (
                "fixtures/parent-report.json"
            ),
            "parent_report_sha256": _sha256(
                parent_bytes
            ),
            "policy_evidence_file": (
                "fixtures/policy-evidence.json"
            ),
            "policy_evidence_sha256": _sha256(policy_bytes),
        },
        "immutable": True,
        "notes": (
            "从已签核 v0.3.1 派生：修订 ri-048 与 ri-050 两条"
            "旧契约预期，并将 ri-054 的同义标签断言改为章程原文口径；"
            "其他 51 条及全部证据保持不变。"
        ),
        "owner": "Francis",
        "owner_status": "PENDING_SIGNOFF",
        "phase": 3,
        "predecessor_dataset_sha256": (
            source_manifest["dataset_sha256"]
        ),
        "predecessor_dataset_version": SOURCE_VERSION,
        "release_id": source_manifest["release_id"],
        "required_categories": sorted(categories),
        "resolver_version": source_manifest[
            "resolver_version"
        ],
        "review_file": "review-questions-zh.md",
        "review_revision": 9,
        "review_revision_reason": (
            "修订 ri-048 确定性资格引导的工具预期，并将 ri-050 "
            "从已移除的会话预算耗尽改为用户级预算下的正常报告解释；"
            "同步将 ri-054 的“单色识别”标签改为证据原文可支持的“颜色”。"
        ),
        "review_sha256": _sha256(review_bytes),
        "revised_case_count": len(CASE_REVISION_FIELDS),
        "revised_case_ids": list(CASE_REVISION_FIELDS),
        "runtime_resolution_schema_version": (
            source_manifest[
                "runtime_resolution_schema_version"
            ]
        ),
        "signed_off_at": None,
    }
    manifest_bytes = _render_json(manifest)
    files = {
        target_root / "cases.jsonl": cases_bytes,
        target_root
        / "fixtures"
        / "parent-report.json": parent_bytes,
        target_root
        / "fixtures"
        / "eligibility-artifact.json": eligibility_bytes,
        target_root
        / "fixtures"
        / "policy-evidence.json": policy_bytes,
        target_root / "review-questions-zh.md": review_bytes,
        target_root / "manifest.json": manifest_bytes,
    }
    for path, content in files.items():
        if path.exists():
            if path.read_bytes() != content:
                raise RuntimeError(
                    "refusing to overwrite immutable artifact: "
                    f"{path}"
                )
            continue
        if check_only:
            raise RuntimeError(
                f"missing immutable artifact: {path}"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(content)
    return manifest


def materialize_signed_dataset(
    golden_root: Path,
    *,
    signed_off_at: str,
    signed_by: str = "Francis",
) -> dict[str, Any]:
    """在人工签核后从草稿机械生成正式目录，不修改草稿。"""

    draft_root = golden_root / TARGET_VERSION
    build_dataset(golden_root, check_only=True)
    datetime.fromisoformat(signed_off_at)
    reviewer = str(signed_by or "").strip()
    if not reviewer:
        raise ValueError("signed_by is required")
    draft_manifest = _load_json(draft_root / "manifest.json")
    if draft_manifest.get("owner_status") != "PENDING_SIGNOFF":
        raise ValueError(
            "only a PENDING_SIGNOFF draft can be signed"
        )
    cases_bytes = (draft_root / "cases.jsonl").read_bytes()
    parent_bytes = (
        draft_root / "fixtures" / "parent-report.json"
    ).read_bytes()
    eligibility_bytes = (
        draft_root
        / "fixtures"
        / "eligibility-artifact.json"
    ).read_bytes()
    policy_bytes = (
        draft_root / "fixtures" / "policy-evidence.json"
    ).read_bytes()
    review_bytes = (
        draft_root / "review-questions-zh.md"
    ).read_bytes()
    signoff_text = "\n".join([
        "# 契约修订评测数据集签核记录",
        "",
        f"- 数据集：`{SIGNED_VERSION}`",
        f"- 来源草稿：`{TARGET_VERSION}`",
        f"- 签核人：`{reviewer}`",
        f"- 签核时间：`{signed_off_at}`",
        f"- 数据集 SHA-256：`{_sha256(cases_bytes)}`",
        f"- 审阅稿 SHA-256：`{_sha256(review_bytes)}`",
        "- 结论：APPROVED。已确认仅修订 ri-048 与 ri-050 两条契约预期，"
        "并修订 ri-054 的同义标签断言；其他 51 条与全部证据保持不变。",
        "- 说明：本签核只确认数据集；真实模型复验与 release 激活仍需独立完成。",
        "",
    ]).encode("utf-8")
    manifest = copy.deepcopy(draft_manifest)
    manifest.update({
        "created_at": signed_off_at,
        "dataset_version": SIGNED_VERSION,
        "notes": (
            "由 v0.3.2-draft 人工签核后的正式数据集：v0.3.1、"
            "v0.3.2-draft 均保持不可变；仅修订 ri-048 与 ri-050 两条"
            "与当前确定性引导、用户级预算设计不一致的旧预期，"
            "并校正 ri-054 的章程原文口径。"
        ),
        "owner_status": "SIGNED_OFF",
        "predecessor_dataset_sha256": (
            draft_manifest["dataset_sha256"]
        ),
        "predecessor_dataset_version": TARGET_VERSION,
        "signed_off_at": signed_off_at,
        "signoff_record_file": "signoff-record.md",
        "signoff_record_sha256": _sha256(signoff_text),
    })
    manifest_bytes = _render_json(manifest)
    signed_root = golden_root / SIGNED_VERSION
    files = {
        signed_root / "cases.jsonl": cases_bytes,
        signed_root
        / "fixtures"
        / "parent-report.json": parent_bytes,
        signed_root
        / "fixtures"
        / "eligibility-artifact.json": eligibility_bytes,
        signed_root
        / "fixtures"
        / "policy-evidence.json": policy_bytes,
        signed_root / "review-questions-zh.md": review_bytes,
        signed_root / "signoff-record.md": signoff_text,
        signed_root / "manifest.json": manifest_bytes,
    }
    for path, content in files.items():
        if path.exists():
            if path.read_bytes() != content:
                raise RuntimeError(
                    "refusing to overwrite immutable artifact: "
                    f"{path}"
                )
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(content)
    return manifest


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="构建只读查询 v0.3.2 契约修订评测草稿"
    )
    parser.add_argument(
        "--golden-root",
        type=Path,
        default=DEFAULT_GOLDEN_ROOT,
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--materialize-signed",
        action="store_true",
        help="人工签核后生成正式 v0.3.2 目录",
    )
    parser.add_argument("--signed-off-at")
    parser.add_argument("--signed-by", default="Francis")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.materialize_signed:
            if not args.signed_off_at:
                raise ValueError(
                    "--materialize-signed requires --signed-off-at"
                )
            manifest = materialize_signed_dataset(
                args.golden_root,
                signed_off_at=args.signed_off_at,
                signed_by=args.signed_by,
            )
        else:
            manifest = build_dataset(
                args.golden_root,
                check_only=args.check,
            )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}")
        return 1
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
