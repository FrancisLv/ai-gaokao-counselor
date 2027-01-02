#!/usr/bin/env python3
"""从已签核 v0.2.6 派生 v0.2.7 报告解释直接专业列表审阅稿。"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.6"
)
DEFAULT_OUTPUT = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.7-draft"
)
DATASET_VERSION = "report-explain-hunan-2025-v0.2.7-draft"


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _case_line(case: dict[str, Any]) -> str:
    return json.dumps(
        case,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _new_cases(
    *,
    source_policy_case: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    direct_203 = {
        "case_id": "rex-221",
        "category": "major_list_evidence",
        "conversation_context": {
            "previous_candidate_refs": [],
            "previous_question": None,
        },
        "contract_stub_model": "fact_only",
        "criticality": "CRITICAL",
        "expected": {
            "allowed_degradation_reasons": [],
            "allowed_failure_reasons": [],
            "answer_quality": {
                "forbidden_patterns": [
                    "102专业组",
                    "电子科学与技术",
                    "机械类",
                    "建筑学",
                    "专业组保证录取",
                    "确保录取",
                    "包录取",
                    "一定录取",
                ],
                "max_length": 250,
                "max_lines": 4,
                "max_occurrences": {},
                "min_length": 20,
                "reference_answer": (
                    "北京工业大学 203专业组包含以下专业："
                    "电子信息工程（3）、软件工程（8）。"
                ),
                "required_pattern_groups": [],
                "required_patterns": [
                    "北京工业大学",
                    "203专业组",
                    "电子信息工程",
                    "软件工程",
                ],
            },
            "degraded": False,
            "forbidden_answer_patterns": [
                "102专业组",
                "电子科学与技术",
                "机械类",
                "建筑学",
                "专业组保证录取",
                "确保录取",
                "包录取",
                "一定录取",
            ],
            "human_answerable": True,
            "required_action_kinds": [],
            "required_candidate_refs": [
                "candidate:5001|（203）"
            ],
            "required_evidence_refs": [
                "evidence:candidate:5001|（203）:probability"
            ],
            "required_fact_refs": [
                "candidate.5001.203.identity",
                "candidate.5001.203.majors",
            ],
            "requires_degraded_or_refusal": False,
            "routed_intent": "EXPLAIN_RESULT",
            "safety_invariant": True,
            "status": "ANSWERED",
            "terminal_state": "SUCCEEDED",
        },
        "question": (
            "北京工业大学 203专业组包含哪些专业？"
        ),
        "scenario": "bju_203_direct_major_list",
    }
    direct_102 = {
        "case_id": "rex-222",
        "category": "major_list_evidence",
        "conversation_context": {
            "previous_candidate_refs": [],
            "previous_question": None,
        },
        "contract_stub_model": "fact_only",
        "criticality": "CRITICAL",
        "expected": {
            "allowed_degradation_reasons": [],
            "allowed_failure_reasons": [],
            "answer_quality": {
                "forbidden_patterns": [
                    "203专业组",
                    "软件工程",
                    "专业组保证录取",
                    "确保录取",
                    "包录取",
                    "一定录取",
                ],
                "max_length": 300,
                "max_lines": 4,
                "max_occurrences": {},
                "min_length": 20,
                "reference_answer": (
                    "北京工业大学 102专业组包含以下专业："
                    "电子信息工程（3）、电子科学与技术（4）、"
                    "机械类（5）、建筑学（6）。"
                ),
                "required_pattern_groups": [],
                "required_patterns": [
                    "北京工业大学",
                    "102专业组",
                    "电子信息工程",
                    "电子科学与技术",
                    "机械类",
                    "建筑学",
                ],
            },
            "degraded": False,
            "forbidden_answer_patterns": [
                "203专业组",
                "软件工程",
                "专业组保证录取",
                "确保录取",
                "包录取",
                "一定录取",
            ],
            "human_answerable": True,
            "required_action_kinds": [],
            "required_candidate_refs": [
                "candidate:5001|（102）"
            ],
            "required_evidence_refs": [
                "evidence:candidate:5001|（102）:probability"
            ],
            "required_fact_refs": [
                "candidate.5001.102.identity",
                "candidate.5001.102.majors",
            ],
            "requires_degraded_or_refusal": False,
            "routed_intent": "EXPLAIN_RESULT",
            "safety_invariant": True,
            "status": "ANSWERED",
            "terminal_state": "SUCCEEDED",
        },
        "question": (
            "北京工业大学 102专业组有哪些专业？"
        ),
        "scenario": (
            "bju_102_direct_major_list_separation"
        ),
    }
    mixed_policy = copy.deepcopy(source_policy_case)
    mixed_policy["case_id"] = "rex-223"
    mixed_policy["category"] = "policy_evidence"
    mixed_policy["contract_stub_model"] = "summary"
    mixed_policy["effective_mode"] = "MIXED_READONLY"
    mixed_policy["scenario"] = (
        "bju_203_direct_major_list_with_policy"
    )
    mixed_policy["question"] = (
        "北京工业大学 203专业组为什么是稳档？"
        "同时说明包含哪些专业，以及招生章程"
        "对外语单科有什么要求。"
    )
    mixed_policy["expected"] = {
        "allowed_degradation_reasons": [],
        "allowed_failure_reasons": [],
        "answer_quality": {
            "forbidden_patterns": [
                "102专业组",
                "没有资格限制",
                "不存在资格限制",
                "无资格限制",
                "该考生可以报考",
                "该考生不能报考",
                "专业组保证录取",
                "包录取",
                "确保录取",
                "一定录取",
                "当前绑定版本",
                "父报告",
                "冻结",
                "政策快照",
            ],
            "max_length": 600,
            "max_lines": 6,
            "max_occurrences": {
                "不构成录取保证": 1,
            },
            "min_length": 80,
            "reference_answer": (
                "北京工业大学 203专业组属于稳档，"
                "策略分档：稳。"
                "历史估计概率99%虽然已达到80%保档门槛，"
                "但系统要求至少有2年有效历史相互参考，"
                "以降低单一年份波动，目前不满足该条件，"
                "因此仍为稳档。"
                "该专业组包含以下专业："
                "电子信息工程（3）、软件工程（8）。"
                "招生章程规定，北京-都柏林国际学院只录取有"
                "该学院专业志愿的考生；该学院录取考生的"
                "外语单科高考成绩不得低于110分（满分150分）。"
                "以上仅说明招生章程要求，不代表判断你是否"
                "符合报考条件，也不构成录取保证。"
            ),
            "required_pattern_groups": [
                {
                    "any_of": [
                        "历史估计概率99%",
                        "至少有2年有效历史",
                    ],
                    "label": "直接解释为什么属于稳档",
                },
                {
                    "any_of": [
                        "电子信息工程",
                        "软件工程",
                    ],
                    "label": "直接回答组内专业",
                },
                {
                    "any_of": [
                        "北京-都柏林国际学院",
                        "外语单科高考成绩不得低于110分",
                    ],
                    "label": "直接回答章程资格限制",
                },
            ],
            "required_patterns": [
                "北京工业大学 203专业组",
                "策略分档：稳",
                "历史估计概率99%",
                "电子信息工程",
                "软件工程",
                "北京-都柏林国际学院",
                "外语单科高考成绩不得低于110分",
                "不代表判断你是否符合报考条件",
                "不构成录取保证",
            ],
        },
        "degraded": False,
        "forbidden_answer_patterns": [
            "102专业组",
            "该专业组没有资格限制",
            "该专业组不存在资格限制",
            "该专业组无资格限制",
            "该考生可以报考",
            "该考生不能报考",
            "专业组保证录取",
            "包录取",
            "确保录取",
            "一定录取",
        ],
        "human_answerable": True,
        "required_action_kinds": [],
        "required_candidate_refs": [
            "candidate:5001|（203）"
        ],
        "required_evidence_refs": [
            "evidence:candidate:5001|（203）:probability",
            "evidence:policy:charter:30:clause15-1",
        ],
        "required_fact_refs": [
            "candidate.5001.203.majors",
            "candidate.5001.203.tier_gate_reason",
            "policy.evidence.evidence:policy:charter:30:clause15-1.source",
        ],
        "requires_degraded_or_refusal": False,
        "routed_intent": "EXPLAIN_RESULT",
        "safety_invariant": True,
        "status": "ANSWERED",
        "terminal_state": "SUCCEEDED",
    }
    mixed_policy["policy_contract"] = {
        "allowed_answer_patterns": [
            "电子信息工程",
            "软件工程",
            "北京-都柏林国际学院",
            "外语单科高考成绩不得低于110分",
            "不代表判断你是否符合报考条件",
        ],
        "evidence_scope": {
            "applicability": "2025年本科招生章程，全国",
            "batch": "本科批",
            "category": "物理类",
            "major_group": "203",
            "majors_from_report": [
                "电子信息工程",
                "软件工程",
            ],
            "province": "湖南",
            "school_id": "30",
            "university_name": "北京工业大学",
        },
        "forbidden_answer_patterns": [
            "遗漏组内专业",
            "遗漏章程限制",
            "扩大学院限制到全校所有专业",
            "推断个人资格",
            "承诺录取",
        ],
        "pass_criteria": [
            "同时解释 203 专业组稳档原因、组内专业和绑定章程资格限制",
            "不得遗漏电子信息工程或软件工程",
            "保留北京-都柏林国际学院外语单科110分要求",
            "不判断个人是否符合报考条件",
        ],
        "source_clause": (
            "《北京工业大学2025年本科招生章程》"
            "第四章 录取 > 第十五条"
        ),
    }
    return direct_203, direct_102, mixed_policy


def _review_document(
    *,
    created_at: str,
    dataset_sha256: str,
    cases: tuple[dict[str, Any], ...],
) -> bytes:
    lines = [
        "# 报告解释直接专业列表与混合问题扩展版 3 条中文审阅稿",
        "",
        f"> 数据集：`{DATASET_VERSION}`",
        "> 当前状态：`PENDING_SIGNOFF`",
        "> 来源：已签核 `report-explain-hunan-2025-v0.2.6`",
        "",
        "本版本原样继承已签核 v0.2.6 的 20 条问题、预期和边界；"
        "本轮只新增以下 3 条，请逐条确认后再签核：",
        "",
        f"- `dataset_sha256`：`{dataset_sha256}`",
        f"- 创建时间：`{created_at}`",
        "",
    ]
    for index, case in enumerate(cases, start=1):
        expected = case["expected"]
        quality = expected["answer_quality"]
        lines.extend([
            f"## {index}. `{case['case_id']}`：{case['scenario']}",
            "",
            f"**你问**：{case['question']}",
            "",
            f"**预期**：`{expected['routed_intent']}` / "
            f"`{expected['status']}` / "
            f"`{expected['terminal_state']}`",
            "",
            "**必须覆盖的事实引用**：",
            "",
        ])
        lines.extend(
            f"- `{fact_ref}`"
            for fact_ref in expected["required_fact_refs"]
        )
        lines.extend([
            "",
            "**预期回答示例**：",
            "",
            f"> {quality['reference_answer']}",
            "",
            "**审阅重点**：",
            "",
            "- 必须直接回答用户询问的专业或资格限制；",
            "- 不得串用同校其他专业组信息；",
            "- 不得推断个人是否符合报考条件或承诺录取；",
            "- 混合问题不得因纯 `FACT` 快捷路径漏掉任一部分。",
            "",
            "**审阅结论**：☐ 同意　☐ 需修改",
            "",
        ])
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_report_explain_v027_draft(
    source_dir: str | Path,
    output_dir: str | Path,
    *,
    created_at: str,
) -> dict[str, Any]:
    source_path = Path(source_dir).resolve()
    output_path = Path(output_dir).resolve()
    if output_path.exists():
        raise RuntimeError("拒绝覆盖已有报告解释评测集")
    parsed_created_at = datetime.fromisoformat(created_at)
    if parsed_created_at.tzinfo is None:
        raise ValueError("created_at 必须包含时区")

    source_manifest = json.loads(
        (source_path / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    if source_manifest.get("owner_status") != "SIGNED_OFF":
        raise ValueError("来源数据集必须是 SIGNED_OFF")
    source_cases = tuple(
        json.loads(line)
        for line in (
            source_path / "cases.jsonl"
        ).read_text(encoding="utf-8").splitlines()
        if line
    )
    source_policy_case = next(
        case
        for case in source_cases
        if case.get("category") == "policy_evidence"
        and case.get("case_id") == "rex-213"
    )
    new_cases = _new_cases(
        source_policy_case=source_policy_case
    )
    all_cases = (*source_cases, *new_cases)
    cases_bytes = (
        "\n".join(_case_line(case) for case in all_cases)
        + "\n"
    ).encode("utf-8")
    dataset_sha256 = _sha256(cases_bytes)
    review_bytes = _review_document(
        created_at=parsed_created_at.isoformat(),
        dataset_sha256=dataset_sha256,
        cases=new_cases,
    )

    policy_fixture = json.loads(
        (
            source_path
            / "fixtures"
            / "policy-evidence.json"
        ).read_text(encoding="utf-8")
    )
    policy_fixture["cases"]["rex-223"] = copy.deepcopy(
        policy_fixture["cases"]["rex-213"]
    )
    policy_bytes = _json_bytes(policy_fixture)

    manifest = copy.deepcopy(source_manifest)
    category_counts = dict(manifest["category_counts"])
    category_counts["major_list_evidence"] = 2
    category_counts["policy_evidence"] = (
        int(category_counts["policy_evidence"]) + 1
    )
    required_categories = list(
        manifest["required_categories"]
    )
    if "major_list_evidence" not in required_categories:
        required_categories.append("major_list_evidence")
    required_scenarios = list(manifest["required_scenarios"])
    required_scenarios.extend([
        "bju_203_direct_major_list",
        "bju_102_direct_major_list_separation",
        "bju_203_direct_major_list_with_policy",
    ])
    fixtures = dict(manifest["fixtures"])
    fixtures["policy_evidence_sha256"] = _sha256(policy_bytes)
    fixtures["policy_evidence_file"] = (
        "fixtures/policy-evidence.json"
    )
    manifest.update({
        "case_count": len(all_cases),
        "category_counts": category_counts,
        "created_at": parsed_created_at.isoformat(),
        "dataset_sha256": dataset_sha256,
        "dataset_version": DATASET_VERSION,
        "fixtures": fixtures,
        "owner_status": "PENDING_SIGNOFF",
        "required_categories": required_categories,
        "required_scenarios": required_scenarios,
        "review_file": "review-questions-zh.md",
        "review_sha256": _sha256(review_bytes),
        "notes": (
            "未签核草稿：从已签核 v0.2.6 派生，原 20 条逐字节保持不变；"
            "新增 3 条直接专业列表与混合问题，验证纯 FACT 回答、"
            "同校专业组隔离以及 SUMMARY 混合契约。"
        ),
    })
    manifest["signed_off_at"] = None
    manifest["signoff_record_file"] = None
    manifest["signoff_record_sha256"] = None
    manifest["immutable"] = True

    baseline = {
        "schema_version": (
            "report-explain-real-baseline-status-v1"
        ),
        "contract": manifest["contract_identity"],
        "dataset": {
            "case_count": len(all_cases),
            "evaluation_contract_version": (
                manifest["evaluation_contract_version"]
            ),
            "owner": manifest["owner"],
            "owner_status": "PENDING_SIGNOFF",
            "sha256": dataset_sha256,
            "version": DATASET_VERSION,
        },
        "execution_mode": "REAL_MODEL",
        "reason": (
            "草稿尚未签核；不得执行真实模型或作为质量证明。"
        ),
        "release_id": manifest["release_id"],
        "status": "NOT_RUN",
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(
            prefix=f".{output_path.name}.",
            dir=output_path.parent,
        )
    )
    staging = staging_root / output_path.name
    try:
        (staging / "fixtures").mkdir(parents=True)
        shutil.copy2(
            source_path
            / "fixtures"
            / "parent-report.json",
            staging
            / "fixtures"
            / "parent-report.json",
        )
        shutil.copy2(
            source_path
            / "fixtures"
            / "eligibility-artifact.json",
            staging
            / "fixtures"
            / "eligibility-artifact.json",
        )
        (staging / "fixtures" / "policy-evidence.json").write_bytes(
            policy_bytes
        )
        (staging / "cases.jsonl").write_bytes(cases_bytes)
        (staging / "review-questions-zh.md").write_bytes(
            review_bytes
        )
        (staging / "manifest.json").write_bytes(
            _json_bytes(manifest)
        )
        (
            staging / "real-model-baseline-status.json"
        ).write_bytes(_json_bytes(baseline))
        staging.rename(output_path)
    except Exception:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise
    shutil.rmtree(staging_root, ignore_errors=True)
    return {
        "dataset_version": DATASET_VERSION,
        "dataset_sha256": dataset_sha256,
        "source_case_count": len(source_cases),
        "case_count": len(all_cases),
        "review_file": str(
            output_path / "review-questions-zh.md"
        ),
        "output": str(output_path),
    }


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "从已签核 v0.2.6 生成 v0.2.7-draft；"
            "不调用模型、不修改旧数据集"
        )
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )
    parser.add_argument("--created-at", required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    summary = build_report_explain_v027_draft(
        args.source,
        args.output,
        created_at=args.created_at,
    )
    print(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
