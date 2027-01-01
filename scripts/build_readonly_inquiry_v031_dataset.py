#!/usr/bin/env python3
"""从已签核 v0.3.0 派生 v0.3.1 自然化措辞评测草稿。"""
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
SOURCE_VERSION = "readonly-inquiry-hunan-2025-v0.3.0"
TARGET_VERSION = "readonly-inquiry-hunan-2025-v0.3.1-draft"
SIGNED_VERSION = "readonly-inquiry-hunan-2025-v0.3.1"
CREATED_AT = "2027-01-01T17:10:00+08:00"
EVALUATION_CONTRACT_VERSION = "readonly-inquiry-eval-v2"
ANSWER_MODE_CONTRACT_VERSION = "policy-answer-routing-v1"

QUESTION_REWRITES: dict[str, str] = {
    "ri-052-policy-bju203-multi-requirement-summary": (
        "北京工业大学 203 专业组外语单科要多少分？"
        "色盲的话哪些专业不能报？"
    ),
    "ri-053-policy-ahmu101-color-health-difference": (
        "安徽医科大学 101 专业组对色盲色弱、听力不好和口吃"
        "这些情况分别有什么要求？"
    ),
    "ri-054-policy-hunau112-health-tier-summary": (
        "湖南农业大学 112 专业组体检有什么要求？"
        "色盲色弱或者分不清单色会有影响吗？"
    ),
    "ri-055-policy-gz108-color-category-comparison": (
        "广州大学 108 专业组里，色盲、色盲色弱和分不清单色"
        "分别不能报哪些专业？"
    ),
    "ri-056-policy-bju-computer-color-language": (
        "北京工业大学计算机科学与技术专业色盲能报吗？"
        "外语语种有要求吗？"
    ),
    "ri-057-policy-bju-school-wide-special-requirements": (
        "北京工业大学招生章程里，体检、外语语种和"
        "北京-都柏林国际学院分别有啥特殊要求？"
    ),
    "ri-058-policy-ahmu101-exception-summary": (
        "安徽医科大学 101 专业组哪些专业不收色盲色弱？"
        "有没有例外？"
    ),
    "ri-059-mixed-bju203-tier-and-complex-policy-summary": (
        "北京工业大学 203 专业组为什么是稳档？"
        "顺便说说招生章程里外语单科和色觉限制分别有什么要求。"
    ),
}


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
    changes = [
        "\n".join([
            f"## {index}. {case_id}",
            "",
            f"- 原问题：{source_by_id[case_id]['question']}",
            f"- 新问题：{question}",
            (
                "- 保持不变：预期模式 "
                f"`{source_by_id[case_id]['expected']['answer_mode']}`、"
                f"状态 `{source_by_id[case_id]['expected']['status']}`、"
                "证据、工具、回答模式和禁止扩围要求。"
            ),
            "",
        ])
        for index, (case_id, question) in enumerate(
            QUESTION_REWRITES.items(),
            start=47,
        )
    ]
    text = "\n".join([
        "# 受控只读查询自然化措辞审阅稿（v0.3.1-draft）",
        "",
        f"- 数据集：`{TARGET_VERSION}`",
        (
            f"- 来源：`{SOURCE_VERSION}`"
            f"（`{source_manifest['dataset_sha256']}`，54 条不可变保留）"
        ),
        "- 修改：仅自然化 8 条模型增强问题的用户提问措辞。",
        "- 状态：PENDING_SIGNOFF；尚未执行真实模型基线。",
        "",
        "## 本次审阅重点",
        "",
        "1. 只修改 8 条用户可见 `question` 文本，原 46 条问题保持不变；",
        "2. 54 条的 `answer_mode`、预期状态、证据引用、工具、回答模式和"
        "禁止扩围要求全部保持不变；",
        "3. 8 条问题应更像真实用户会说的话，不出现“请分别概括”"
        "“请总结”“明确例外”等评测出题语言；",
        "4. 8 条问题仍须能命中目标 STAGING 的真实政策条款，并保持"
        "`LLM_ASSISTED` 的复杂归纳/比较属性。",
        "",
        "## 回答模式总览",
        "",
        "| 用例 | 预期 answer_mode | 预期状态 |",
        "| --- | --- | --- |",
        *rows,
        "",
        "## 8 条措辞修改",
        "",
        *changes,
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
            "v0.3.1 must derive from the signed v0.3.0 dataset"
        )
    source_cases = _load_cases(source_root / "cases.jsonl")
    source_by_id = {
        str(case["case_id"]): case for case in source_cases
    }
    if set(QUESTION_REWRITES) - set(source_by_id):
        raise ValueError("question rewrite target is missing")
    for case_id, rewritten in QUESTION_REWRITES.items():
        if source_by_id[case_id]["question"] == rewritten:
            raise ValueError(
                f"{case_id}: rewritten question did not change"
            )

    cases: list[dict[str, Any]] = []
    for source_case in source_cases:
        case = copy.deepcopy(source_case)
        case_id = str(case["case_id"])
        if case_id in QUESTION_REWRITES:
            case["question"] = QUESTION_REWRITES[case_id]
        cases.append(case)
    case_tuple = tuple(cases)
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
            "从已签核 v0.3.0 派生：仅自然化 8 条模型增强问题的"
            "用户提问措辞，其他内容、预期模式、证据和门禁不变；"
            "待 Francis 审阅和签核。"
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
        "review_revision": 8,
        "review_revision_reason": (
            "自然化 8 条模型增强问题的用户提问措辞；不改问题时模式、"
            "证据、工具、回答边界或原 46 条案例。"
        ),
        "review_sha256": _sha256(review_bytes),
        "revised_case_count": len(QUESTION_REWRITES),
        "revised_case_ids": list(QUESTION_REWRITES),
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
        "# 自然化措辞评测数据集签核记录",
        "",
        f"- 数据集：`{SIGNED_VERSION}`",
        f"- 来源草稿：`{TARGET_VERSION}`",
        f"- 签核人：`{reviewer}`",
        f"- 签核时间：`{signed_off_at}`",
        f"- 数据集 SHA-256：`{_sha256(cases_bytes)}`",
        f"- 审阅稿 SHA-256：`{_sha256(review_bytes)}`",
        "- 结论：APPROVED。已确认仅自然化 8 条模型增强问题的用户提问措辞，"
        "原 v0.3.0 的预期模式、证据、工具、回答边界和其他案例保持不变。",
        "- 说明：本签核只确认数据集；真实模型增强基线与 release 激活"
        "仍需独立完成。",
        "",
    ]).encode("utf-8")
    manifest = copy.deepcopy(draft_manifest)
    manifest.update({
        "created_at": signed_off_at,
        "dataset_version": SIGNED_VERSION,
        "notes": (
            "由 v0.3.1-draft 人工签核后的正式数据集：v0.3.0 和"
            " v0.3.1-draft 均保持不可变；仅自然化 8 条问题措辞；"
            "真实模型增强基线与 release 激活分开执行。"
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
        description="构建只读查询 v0.3.1 自然化措辞评测草稿"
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
        help="人工签核后生成正式 v0.3.1 目录",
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
