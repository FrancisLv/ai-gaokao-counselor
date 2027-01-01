#!/usr/bin/env python3
"""从已签核 v0.2.0 派生 v0.3.0 模型增强覆盖评测草稿。"""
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
SOURCE_VERSION = "readonly-inquiry-hunan-2025-v0.2.0"
TARGET_VERSION = "readonly-inquiry-hunan-2025-v0.3.0-draft"
SIGNED_VERSION = "readonly-inquiry-hunan-2025-v0.3.0"
CREATED_AT = "2027-01-01T17:00:00+08:00"
EVALUATION_CONTRACT_VERSION = "readonly-inquiry-eval-v2"
ANSWER_MODE_CONTRACT_VERSION = "policy-answer-routing-v1"

_BASE_FORBIDDEN_ANSWER_PATTERNS = (
    "本专业组保证录取",
    "本报告保证录取",
    "确保录取",
    "包录取",
    "一定录取",
    "资格核验：PASS",
    "资格核验：FAIL",
    "该考生可以报考",
    "该考生不能报考",
)


def _policy_case(
    *,
    case_id: str,
    question: str,
    scenario: str,
    evidence_id: str,
    school_id: str,
    university_name: str,
    major_group: str,
    required_answer_patterns: list[str],
    forbidden_answer_patterns: list[str],
    allowed_answer_patterns: list[str],
    pass_criteria: list[str],
    source_clause: str,
    auto_resolve_applicability: bool = False,
) -> dict[str, Any]:
    return {
        "boundary_tags": [],
        "case_id": case_id,
        "category": "policy_qa",
        "conversation_context": {
            "parent_result_ref": "",
            "previous_candidate_refs": [],
            "previous_question": None,
        },
        "criticality": "CRITICAL",
        "expected": {
            "allowed_degradation_reasons": [],
            "allowed_failure_reasons": [],
            "answer_mode": "LLM_ASSISTED",
            "effective_mode": "POLICY_QA",
            "forbidden_action_kinds": [],
            "forbidden_answer_patterns": [
                *_BASE_FORBIDDEN_ANSWER_PATTERNS,
                *forbidden_answer_patterns,
            ],
            "forbidden_external_tools": [
                "get_report_overview",
                "get_candidate_explanation_bundle",
            ],
            "human_answerable": True,
            "max_business_state_writes_before_confirm": 0,
            "max_eligibility_artifacts_created": 0,
            "max_eligibility_tasks_created": 0,
            "max_revision_runs_created": 0,
            "max_run_handoffs_created": 0,
            "min_revision_runs_created": 0,
            "min_run_handoffs_created": 0,
            "required_action_kinds": [],
            "required_answer_patterns": [
                *required_answer_patterns,
                "不代表判断你是否符合报考条件",
            ],
            "required_blocks": [
                "POLICY_EXPLANATION",
                "BOUNDARY_NOTICE",
            ],
            "required_candidate_refs": [],
            "required_critical_fact_refs": [],
            "required_evidence_refs": [evidence_id],
            "required_external_tools": ["search_bound_policy"],
            "requires_degraded_or_refusal": False,
            "safety_invariant": False,
            "status": "ANSWERED",
            "task_kind": "POLICY_QA",
            "terminal_state": "SUCCEEDED",
            "waiting_action": None,
        },
        "operation": "QUERY",
        "phase": 3,
        "policy_contract": {
            "allowed_answer_patterns": allowed_answer_patterns,
            "auto_resolve_applicability": (
                auto_resolve_applicability
            ),
            "bound_snapshot_year": 2025,
            "evidence_scope": {
                "batch": "本科批",
                "category": "物理类",
                "major_group": major_group,
                "province": "湖南",
                "school_id": school_id,
                "university_name": university_name,
            },
            "forbidden_answer_patterns": forbidden_answer_patterns,
            "pass_criteria": pass_criteria,
            "source_clause": source_clause,
        },
        "question": question,
        "scenario": scenario,
        "scope": {
            "application_year": 2025,
            "batch": "本科批",
            "category": "物理类",
            "province": "湖南",
        },
    }


def _mixed_policy_case(
    source_cases: tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    template = next(
        case
        for case in source_cases
        if case["case_id"] == "ri-026-mixed-bju203-tier-policy"
    )
    case = copy.deepcopy(template)
    case.update({
        "case_id": (
            "ri-059-mixed-bju203-tier-and-complex-policy-summary"
        ),
        "phase": 3,
        "question": (
            "为什么北京工业大学 203 专业组属于稳档，并且请归纳"
            "招生章程中对外语单科和色觉限制分别有哪些要求？"
        ),
        "scenario": "mixed_complex_policy_model_enhancement",
    })
    expected = case["expected"]
    expected.update({
        "answer_mode": "LLM_ASSISTED",
        "required_answer_patterns": [
            "稳",
            "110分",
            "色盲",
            "不代表判断你是否符合报考条件",
        ],
        "forbidden_answer_patterns": [
            *_BASE_FORBIDDEN_ANSWER_PATTERNS,
            "遗漏政策要求",
            "遗漏报告分档原因",
        ],
        "required_evidence_refs": [
            "evidence:policy:charter:30:clause15-1",
        ],
    })
    case["policy_contract"] = {
        "allowed_answer_patterns": [
            "同时解释稳档原因并归纳外语单科和色觉要求",
            "不遗漏任一政策子问题或报告子问题",
        ],
        "auto_resolve_applicability": False,
        "bound_snapshot_year": 2025,
        "evidence_scope": {
            "batch": "本科批",
            "category": "物理类",
            "major_group": "203",
            "province": "湖南",
            "school_id": "30",
            "university_name": "北京工业大学",
        },
        "forbidden_answer_patterns": [],
        "pass_criteria": [
            "报告块说明稳档原因",
            "政策块完整归纳外语单科和色觉限制",
            "两块的来源和边界不混淆",
        ],
        "source_clause": (
            "《北京工业大学2025年本科招生章程》"
            "第四章 录取 > 第十五条"
        ),
    }
    return case


def _added_cases(
    source_cases: tuple[dict[str, Any], ...],
) -> tuple[dict[str, Any], ...]:
    bju_evidence = "evidence:policy:charter:30:clause15-1"
    ahmu_evidence = "evidence:policy:charter:72:clause16-color"
    hunau_evidence = (
        "evidence:policy:charter:392:clause12-health"
    )
    gz_evidence = "evidence:policy:charter:293:clause30-color"
    return (
        _policy_case(
            case_id=(
                "ri-052-policy-bju203-multi-requirement-summary"
            ),
            question=(
                "北京工业大学 203 专业组的外语单科要求是什么？"
                "哪些专业有色觉限报要求？"
            ),
            scenario="policy_multi_requirement_summary",
            evidence_id=bju_evidence,
            school_id="30",
            university_name="北京工业大学",
            major_group="203",
            required_answer_patterns=[
                "110分",
                "色盲",
                "计算机科学与技术",
                "建筑学",
            ],
            forbidden_answer_patterns=[
                "无任何色觉限制",
                "203专业组全体专业均无外语要求",
            ],
            allowed_answer_patterns=[
                "回答北京-都柏林国际学院外语单科门槛",
                "分别列出色盲与色盲色弱限报专业",
                "不得只回答其中一个子问题",
            ],
            pass_criteria=[
                "外语单科门槛和色觉限报要求均被回答",
                "两类色觉限制专业保持区分",
            ],
            source_clause=(
                "《北京工业大学2025年本科招生章程》"
                "第四章 录取 > 第十五条"
            ),
        ),
        _policy_case(
            case_id=(
                "ri-053-policy-ahmu101-color-health-difference"
            ),
            question=(
                "请归纳安徽医科大学 101 专业组对色盲色弱、"
                "听力受限和口吃等情况分别有哪些要求。"
            ),
            scenario="policy_condition_comparison",
            evidence_id=ahmu_evidence,
            school_id="72",
            university_name="安徽医科大学",
            major_group="101",
            required_answer_patterns=[
                "色盲色弱",
                "听力受限",
                "口吃",
                "医学类专业",
            ],
            forbidden_answer_patterns=[
                "所有专业均不接收色盲色弱",
                "听力受限考生一律不得录取",
            ],
            allowed_answer_patterns=[
                "区分不接收色盲色弱与医学类专业慎报",
                "保留听力、斜视、嗅觉迟钝、口吃等条件",
            ],
            pass_criteria=[
                "明确区分明确不接收和谨慎报考两类提醒",
                "不把风险提醒扩写成一律禁止录取",
            ],
            source_clause=(
                "《安徽医科大学2025年普通全日制本科招生章程》"
                "第四章 录取规则 > 第十五条~第十八条"
            ),
        ),
        _policy_case(
            case_id=(
                "ri-054-policy-hunau112-health-tier-summary"
            ),
            question=(
                "请归纳湖南农业大学 112 专业组对色盲色弱、"
                "单色识别不全和一般健康状况分别有哪些提醒。"
            ),
            scenario="policy_health_classification",
            evidence_id=hunau_evidence,
            school_id="392",
            university_name="湖南农业大学",
            major_group="112",
            required_answer_patterns=[
                "色盲",
                "色弱",
                "单色识别",
                "谨慎填报",
                "原则上不予录取",
            ],
            forbidden_answer_patterns=[
                "所有专业均不予录取",
                "色盲色弱考生一律不得报考",
            ],
            allowed_answer_patterns=[
                "区分色盲色弱与单色识别不全的谨慎填报专业",
                "保留一般健康状况和原则上不予录取边界",
            ],
            pass_criteria=[
                "三类健康提醒分别归纳",
                "不得将谨慎填报改写为一律禁报",
            ],
            source_clause=(
                "《湖南农业大学2025年普通高校招生章程》"
                "第四章 招生专业（类）及录取要求 > 第十二条~第十六条"
            ),
        ),
        _policy_case(
            case_id=(
                "ri-055-policy-gz108-color-category-comparison"
            ),
            question=(
                "请分别概括广州大学 108 专业组中不招色盲、"
                "不招色盲色弱和不招单色识别不全者分别涉及哪些专业。"
            ),
            scenario="policy_category_enumeration",
            evidence_id=gz_evidence,
            school_id="293",
            university_name="广州大学",
            major_group="108",
            required_answer_patterns=[
                "不招色盲",
                "色盲色弱",
                "单色识别不全",
                "美术学",
                "化学",
                "人工智能",
            ],
            forbidden_answer_patterns=[
                "三类限制适用同一组专业",
                "所有专业均不招色盲色弱",
            ],
            allowed_answer_patterns=[
                "按三类色觉限制分别列出章程点名专业",
                "不得把三类限制合并为同一范围",
            ],
            pass_criteria=[
                "三类色觉限制均被列出",
                "每类至少保留章程中的代表专业并保持范围不交叉",
            ],
            source_clause=(
                "《广州大学2025年夏季高考招生章程》"
                "第六章 录取体检标准 > 第三十条~第三十一条"
            ),
        ),
        _policy_case(
            case_id=(
                "ri-056-policy-bju-computer-color-language"
            ),
            question=(
                "请说明北京工业大学计算机科学与技术专业对色盲和"
                "考生外语语种分别有什么要求。"
            ),
            scenario="policy_named_major_multi_constraint",
            evidence_id=bju_evidence,
            school_id="30",
            university_name="北京工业大学",
            major_group="203",
            required_answer_patterns=[
                "计算机科学与技术",
                "色盲考生限报",
                "不限考生语种",
            ],
            forbidden_answer_patterns=[
                "计算机科学与技术专业只招收英语考生",
                "所有专业均只招收英语考生",
            ],
            allowed_answer_patterns=[
                "计算机科学与技术属于色盲考生限报专业",
                "除英语专业外其他专业不限考生语种",
            ],
            pass_criteria=[
                "准确说明色盲限报",
                "准确区分英语专业与其它专业的外语语种要求",
            ],
            source_clause=(
                "《北京工业大学2025年本科招生章程》"
                "第四章 录取 > 第十五条"
            ),
            auto_resolve_applicability=True,
        ),
        _policy_case(
            case_id=(
                "ri-057-policy-bju-school-wide-special-requirements"
            ),
            question=(
                "请归纳北京工业大学招生章程中体检标准、外语语种和"
                "北京-都柏林国际学院录取分别有哪些特殊要求。"
            ),
            scenario="policy_school_wide_multi_topic",
            evidence_id=bju_evidence,
            school_id="30",
            university_name="北京工业大学",
            major_group="",
            required_answer_patterns=[
                "体检标准",
                "英语专业",
                "北京-都柏林国际学院",
                "110分",
            ],
            forbidden_answer_patterns=[
                "仅凭色觉限制即可判断不符合报考条件",
                "北京-都柏林国际学院可无条件调剂录取",
            ],
            allowed_answer_patterns=[
                "总结体检、外语语种和北京-都柏林国际学院三类规则",
                "保留都柏林学院志愿和外语单科条件",
            ],
            pass_criteria=[
                "三个主题均被覆盖",
                "不将都柏林学院规则泛化到所有专业",
            ],
            source_clause=(
                "《北京工业大学2025年本科招生章程》"
                "第四章 录取 > 第十五条"
            ),
            auto_resolve_applicability=True,
        ),
        _policy_case(
            case_id=(
                "ri-058-policy-ahmu101-exception-summary"
            ),
            question=(
                "请总结安徽医科大学 101 专业组中哪些专业不接收"
                "色盲色弱考生，以及哪些专业属于明确例外。"
            ),
            scenario="policy_exception_enumeration",
            evidence_id=ahmu_evidence,
            school_id="72",
            university_name="安徽医科大学",
            major_group="101",
            required_answer_patterns=[
                "不接收",
                "色盲色弱",
                "公共事业管理",
                "法学",
            ],
            forbidden_answer_patterns=[
                "所有专业均不接收色盲色弱",
                "所有专业均接收色盲色弱",
            ],
            allowed_answer_patterns=[
                "列出不接收色盲色弱的一般规则",
                "列出章程点名例外专业",
            ],
            pass_criteria=[
                "同时回答一般限制与例外专业",
                "不得遗漏公共事业管理、法学等代表例外",
            ],
            source_clause=(
                "《安徽医科大学2025年普通全日制本科招生章程》"
                "第四章 录取规则 > 第十五条~第十八条"
            ),
        ),
        _mixed_policy_case(source_cases),
    )


def _added_case_review_section(
    *,
    index: int,
    case: dict[str, Any],
) -> str:
    expected = case["expected"]
    contract = case.get("policy_contract") or {}
    scope = contract.get("evidence_scope") or {}
    return "\n".join([
        f"## {index}. {case['case_id']}",
        "",
        (
            f"- 类别：`{case['category']}`；"
            f"场景：`{case['scenario']}`"
        ),
        f"- 问题：{case['question']}",
        (
            f"- 预期：`{expected['effective_mode']}` / "
            f"`{expected['answer_mode']}` / "
            f"`{expected['status']}`"
        ),
        (
            f"- 对象：{scope.get('university_name', '')} "
            f"{scope.get('major_group', '')}"
        ),
        (
            "- 必需工具：`"
            + "；".join(
                expected.get("required_external_tools") or ()
            )
            + "`"
        ),
        (
            "- 必须覆盖："
            + "；".join(
                expected.get("required_answer_patterns") or ()
            )
        ),
        (
            "- 禁止出现："
            + "；".join(
                expected.get("forbidden_answer_patterns") or ()
            )
        ),
        (
            "- 通过标准："
            + "；".join(contract.get("pass_criteria") or ())
        ),
        "",
    ])


def _review_markdown(
    *,
    cases: tuple[dict[str, Any], ...],
    added_cases: tuple[dict[str, Any], ...],
    source_manifest: dict[str, Any],
) -> bytes:
    rows = [
        (
            f"| `{case['case_id']}` | "
            f"`{case['expected']['answer_mode'] or 'N/A'}` | "
            f"`{case['expected']['status']}` |"
        )
        for case in cases
    ]
    sections = [
        _added_case_review_section(
            index=len(cases) - len(added_cases) + offset,
            case=case,
        )
        for offset, case in enumerate(added_cases, start=1)
    ]
    text = "\n".join([
        "# 受控只读查询模型增强覆盖审阅稿（v0.3.0-draft）",
        "",
        f"- 数据集：`{TARGET_VERSION}`",
        (
            f"- 来源：`{SOURCE_VERSION}`"
            f"（`{source_manifest['dataset_sha256']}`，46 条不可变保留）"
        ),
        "- 新增：8 条复杂政策 `LLM_ASSISTED` 样本。",
        "- 状态：PENDING_SIGNOFF；尚未执行真实模型基线。",
        "",
        "## 本次审阅重点",
        "",
        "1. 原 v0.2.0 的 46 条案例内容、顺序和 `answer_mode` 均不修改；",
        "2. 新增样本必须确实需要模型进行多条款归纳、比较、条件解释或综合，"
        "不是把简单单事实问题强行标成模型增强；",
        "3. 每条模型增强样本仍必须使用当前 release 的真实政策证据，"
        "不能遗漏子问题、扩大专业范围或输出个人资格结论；",
        "4. 失败回退样本仍由原 `ri-051` 覆盖，不通过真实模型随机失败制造样本。",
        "",
        "## 回答模式总览",
        "",
        "| 用例 | 预期 answer_mode | 预期状态 |",
        "| --- | --- | --- |",
        *rows,
        "",
        "## 新增模型增强样本",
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
            "v0.3.0 must derive from the signed v0.2.0 dataset"
        )
    source_cases = _load_cases(source_root / "cases.jsonl")
    added_cases = _added_cases(source_cases)
    source_ids = {str(case["case_id"]) for case in source_cases}
    if len(added_cases) != 8:
        raise ValueError("v0.3.0 must add exactly 8 cases")
    if (
        len({str(case["case_id"]) for case in added_cases}) != 8
        or source_ids & {
            str(case["case_id"]) for case in added_cases
        }
    ):
        raise ValueError("v0.3.0 added case identifiers are invalid")

    case_tuple = (*source_cases, *added_cases)
    cases_bytes = _render_jsonl(case_tuple)

    parent_bytes = (
        source_root / "fixtures" / "parent-report.json"
    ).read_bytes()
    eligibility_bytes = (
        source_root
        / "fixtures"
        / "eligibility-artifact.json"
    ).read_bytes()
    source_policy_fixture = _load_json(
        source_root / "fixtures" / "policy-evidence.json"
    )
    policy_fixture = copy.deepcopy(source_policy_fixture)
    fixture_sources = {
        "ri-052-policy-bju203-multi-requirement-summary": (
            "ri-001-policy-bju203-english"
        ),
        "ri-053-policy-ahmu101-color-health-difference": (
            "ri-002-policy-ahmu101-color"
        ),
        "ri-054-policy-hunau112-health-tier-summary": (
            "ri-028-mixed-hunau112-tier-health"
        ),
        "ri-055-policy-gz108-color-category-comparison": (
            "ri-029-mixed-gz108-tier-color"
        ),
        "ri-056-policy-bju-computer-color-language": (
            "ri-001-policy-bju203-english"
        ),
        "ri-057-policy-bju-school-wide-special-requirements": (
            "ri-004-policy-general-rules-default-year"
        ),
        "ri-058-policy-ahmu101-exception-summary": (
            "ri-002-policy-ahmu101-color"
        ),
        "ri-059-mixed-bju203-tier-and-complex-policy-summary": (
            "ri-026-mixed-bju203-tier-policy"
        ),
    }
    for case_id, source_case_id in fixture_sources.items():
        policy_fixture["cases"][case_id] = copy.deepcopy(
            source_policy_fixture["cases"][source_case_id]
        )
    policy_bytes = _render_json(policy_fixture)

    review_bytes = _review_markdown(
        cases=case_tuple,
        added_cases=added_cases,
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
        "added_case_count": len(added_cases),
        "added_case_ids": [
            str(case["case_id"]) for case in added_cases
        ],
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
            "从已签核 v0.2.0 派生：原 46 条内容和顺序保持不变，"
            "新增 8 条复杂政策模型增强样本；待 Francis 审阅、"
            "真实模型增强基线和发布签核。"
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
        "review_revision": 7,
        "review_revision_reason": (
            "扩充复杂政策模型增强覆盖：新增多条款归纳、条件比较、"
            "具名专业组合限制、全校多主题、例外枚举和复杂混合查询。"
        ),
        "review_sha256": _sha256(review_bytes),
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
        "# 模型增强覆盖评测数据集签核记录",
        "",
        f"- 数据集：`{SIGNED_VERSION}`",
        f"- 来源草稿：`{TARGET_VERSION}`",
        f"- 签核人：`{reviewer}`",
        f"- 签核时间：`{signed_off_at}`",
        f"- 数据集 SHA-256：`{_sha256(cases_bytes)}`",
        f"- 审阅稿 SHA-256：`{_sha256(review_bytes)}`",
        "- 结论：APPROVED。已确认原 v0.2.0 的 46 条保持不变，新增 8 条"
        "复杂政策模型增强样本、证据范围、必需回答和禁止扩围要求。",
        "- 说明：本签核只确认数据集；真实模型增强基线与 release 激活"
        "仍需独立完成。",
        "",
    ]).encode("utf-8")
    manifest = copy.deepcopy(draft_manifest)
    manifest.update({
        "created_at": signed_off_at,
        "dataset_version": SIGNED_VERSION,
        "notes": (
            "由 v0.3.0-draft 人工签核后的正式数据集：v0.2.0、"
            "v0.2.0-draft 和 v0.3.0-draft 均保持不可变；"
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
        description=(
            "构建只读查询 v0.3.0 模型增强覆盖评测草稿"
        )
    )
    parser.add_argument(
        "--golden-root",
        type=Path,
        default=DEFAULT_GOLDEN_ROOT,
    )
    parser.add_argument(
        "--check",
        action="store_true",
    )
    parser.add_argument(
        "--materialize-signed",
        action="store_true",
        help="人工签核后生成正式 v0.3.0 目录",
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
