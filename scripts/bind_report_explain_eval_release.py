#!/usr/bin/env python3
"""将已签核报告解释评测集机械绑定到目标 STAGING 或当前 active release。"""
from __future__ import annotations

import argparse
import asyncio
from collections.abc import Mapping
import copy
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (SCRIPTS, ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle.policy import (  # noqa: E402
    PostgresPolicyRetriever,
)
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    MAX_POLICY_EVIDENCE,
)
from eval.report_explain_eval import (  # noqa: E402
    ReportExplainEvalDataset,
    build_contract_stub_outcomes,
    evaluate_report_explain_cases,
    load_report_explain_eval_dataset,
)
from eval.release_evaluation_target import (  # noqa: E402
    EVALUATION_TARGET_STAGING,
    normalize_evaluation_target,
)
from eval.report_explain_policy_fixture import (  # noqa: E402
    POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION,
    PolicyEvidenceCaseFixture,
    PolicyEvidenceItemFixture,
    serialize_policy_evidence,
)
from eval.versioned_release import (  # noqa: E402
    REAL_MODEL_BASELINE_SCHEMA_VERSION,
)
from rag.policy_retrieval import (  # noqa: E402
    ApplicabilityScope,
    EvidenceRef,
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
)
from run_report_explain_real_eval import (  # noqa: E402
    dataset_requires_policy_retrieval,
    evaluation_scope_for_case,
)
from report_explain_section_paths import (  # noqa: E402
    section_path_matches_expected,
)


_SAFE_FACT_COMPONENT = re.compile(r"[^0-9A-Za-z_.:-]+")


@dataclass(frozen=True, slots=True)
class _ReleaseBindingContext:
    source_dir: Path
    output_dir: Path
    release_id: str
    evaluation_target: str
    confirmed_by: str
    confirmed_at: str
    created_at: str


@dataclass(frozen=True, slots=True)
class _BindingHashes:
    review_sha256: str
    dataset_sha256: str
    parent_report_sha256: str
    eligibility_artifact_sha256: str
    policy_evidence_sha256: str | None


@dataclass(frozen=True, slots=True)
class _BindingPayloads:
    manifest: dict[str, Any]
    cases_bytes: bytes
    parent_bytes: bytes
    eligibility_bytes: bytes
    policy_bytes: bytes | None
    review_file: Path
    review_bytes: bytes
    signoff_bytes: bytes
    baseline_bytes: bytes


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _render_json(payload: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _render_cases(cases: tuple[dict[str, Any], ...]) -> bytes:
    return (
        "\n".join(
            json.dumps(
                case,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            for case in cases
        )
        + "\n"
    ).encode("utf-8")


def _replace_release_id(
    value: Any,
    *,
    old_release_id: str,
    new_release_id: str,
) -> Any:
    if isinstance(value, str):
        return (
            new_release_id
            if value == old_release_id
            else value
        )
    if isinstance(value, list):
        return [
            _replace_release_id(
                item,
                old_release_id=old_release_id,
                new_release_id=new_release_id,
            )
            for item in value
        ]
    if isinstance(value, dict):
        return {
            key: _replace_release_id(
                item,
                old_release_id=old_release_id,
                new_release_id=new_release_id,
            )
            for key, item in value.items()
        }
    return value


def _safe_fact_component(value: str) -> str:
    cleaned = _SAFE_FACT_COMPONENT.sub("_", value).strip("_")
    return cleaned or "evidence"


def _policy_fact_ref(evidence_id: str) -> str:
    return (
        "policy.evidence."
        f"{_safe_fact_component(evidence_id)}.source"
    )


def _normalized_clause_text(value: str) -> str:
    return re.sub(r"\s+", "", value).strip()


def _evidence_matches_expected(
    expected: PolicyEvidenceItemFixture,
    result: EvidenceRef,
) -> bool:
    document = result.document
    return (
        expected.document_type == document.document_type
        and expected.title.strip() == str(document.title).strip()
        and expected.issuer.strip() == str(document.issuer).strip()
        and section_path_matches_expected(
            expected.section_path,
            str(document.section_path),
            actual_excerpt=str(document.excerpt),
        )
        and str(expected.school_id or "").strip()
        == str(document.school_id or "").strip()
        and expected.source_uri.strip()
        == str(document.source_uri).strip()
        and _normalized_clause_text(expected.excerpt)
        in _normalized_clause_text(str(document.excerpt))
    )


def _match_case_evidence(
    case_id: str,
    expected: PolicyEvidenceCaseFixture,
    actual: PolicyRetrievalResult,
) -> tuple[EvidenceRef, ...]:
    matched = []
    used_indexes: set[int] = set()
    for expected_item in expected.evidence:
        index = next(
            (
                index
                for index, result in enumerate(actual.evidence)
                if (
                    index not in used_indexes
                    and _evidence_matches_expected(
                        expected_item,
                        result,
                    )
                )
            ),
            None,
        )
        if index is None:
            raise ValueError(
                f"{case_id}: 目标快照未检索到已审阅章程条款 "
                f"{expected_item.title} / "
                f"{expected_item.section_path}"
            )
        used_indexes.add(index)
        matched.append(actual.evidence[index])
    return tuple(matched)


def policy_retrieval_queries(
    dataset: ReportExplainEvalDataset,
    *,
    release_id: str,
) -> tuple[tuple[str, PolicyRetrievalQuery], ...]:
    queries = []
    for case in dataset.cases:
        if case.get("category") != "policy_evidence":
            continue
        if case["expected"]["status"] == "CLARIFICATION_REQUIRED":
            continue
        contract = case.get("policy_contract")
        evidence_scope = (
            contract.get("evidence_scope")
            if isinstance(contract, Mapping)
            else None
        )
        if not isinstance(evidence_scope, Mapping):
            raise ValueError(
                f"{case['case_id']}: policy_contract.evidence_scope 无效"
            )
        school_id = str(
            evidence_scope.get("school_id") or ""
        ).strip()
        if not school_id:
            raise ValueError(
                f"{case['case_id']}: 缺少稳定 school_id"
            )
        scope = evaluation_scope_for_case(case)
        queries.append((
            case["case_id"],
            PolicyRetrievalQuery(
                principal_id=f"eval-binding:{release_id}",
                query_text=case["question"],
                scope=ApplicabilityScope(
                    province=scope["province"],
                    application_year=int(
                        scope["application_year"]
                    ),
                    category=scope["category"],
                    batch=scope["batch"],
                ),
                release_id=release_id,
                mode="hybrid",
                school_ids=(school_id,),
                document_types=("charter",),
                top_k=MAX_POLICY_EVIDENCE,
                pool_k=20,
            ),
        ))
    return tuple(queries)


async def retrieve_policy_cases(
    dataset: ReportExplainEvalDataset,
    *,
    release_id: str,
    retriever,
) -> dict[str, PolicyRetrievalResult]:
    results = {}
    for case_id, query in policy_retrieval_queries(
        dataset,
        release_id=release_id,
    ):
        result = await retriever.retrieve(query)
        if result.release_id != release_id:
            raise ValueError(
                f"{case_id}: 政策检索返回了其他 release"
            )
        results[case_id] = result
    return results


def _bind_policy_cases(
    dataset: ReportExplainEvalDataset,
    *,
    release_id: str,
    policy_as_of: date | None,
    results_by_case: Mapping[str, PolicyRetrievalResult],
) -> tuple[
    tuple[dict[str, Any], ...],
    dict[str, Any] | None,
]:
    fixture = dataset.policy_evidence
    if dataset_requires_policy_retrieval(dataset) and fixture is None:
        raise ValueError("政策评测集缺少 policy evidence fixture")
    if fixture is None:
        return tuple(copy.deepcopy(dataset.cases)), None
    if policy_as_of is None:
        raise ValueError("目标快照缺少 policy_as_of")

    bound_cases: list[dict[str, Any]] = []
    fixture_cases: dict[str, Any] = {}
    for case in dataset.cases:
        if case.get("category") != "policy_evidence":
            bound_cases.append(copy.deepcopy(case))
            continue
        case_id = case["case_id"]
        expected_fixture = fixture.case(case_id)
        if expected_fixture is None:
            raise ValueError(
                f"{case_id}: 缺少政策证据 fixture"
            )
        expected_case = copy.deepcopy(case)
        expected = expected_case["expected"]
        expected_found = expected_fixture.status == "FOUND"
        if bool(expected["required_evidence_refs"]) != expected_found:
            raise ValueError(
                f"{case_id}: fixture 与 required_evidence_refs 不一致"
            )
        if expected["status"] == "CLARIFICATION_REQUIRED":
            if expected_found:
                raise ValueError(
                    f"{case_id}: 澄清样本不能要求政策证据"
                )
            if case_id in results_by_case:
                raise ValueError(
                    f"{case_id}: 澄清样本不应执行政策检索"
                )
            fixture_cases[case_id] = {
                "status": "NO_EVIDENCE",
                "evidence": [],
            }
            bound_cases.append(expected_case)
            continue

        result = results_by_case.get(case_id)
        if result is None:
            raise ValueError(
                f"{case_id}: 缺少目标快照的真实检索结果"
            )
        if result.release_id != release_id:
            raise ValueError(
                f"{case_id}: 检索结果 release 不匹配"
            )
        if not expected_found:
            if result.status != "NO_EVIDENCE":
                raise ValueError(
                    f"{case_id}: 预期无证据，但真实检索返回 "
                    f"{result.status}"
                )
            fixture_cases[case_id] = {
                "status": "NO_EVIDENCE",
                "evidence": [],
            }
            bound_cases.append(expected_case)
            continue

        if result.status != "FOUND":
            raise ValueError(
                f"{case_id}: 预期命中章程，但真实检索返回 "
                f"{result.status}"
            )
        matched = _match_case_evidence(
            case_id,
            expected_fixture,
            result,
        )
        evidence_ids = tuple(
            item.evidence_id for item in matched
        )
        expected["required_evidence_refs"] = list(
            evidence_ids
        )
        existing_non_policy_facts = [
            item
            for item in expected["required_fact_refs"]
            if not item.startswith("policy.evidence.")
        ]
        expected["required_fact_refs"] = [
            *existing_non_policy_facts,
            *(
                _policy_fact_ref(evidence_id)
                for evidence_id in evidence_ids
            ),
        ]
        fixture_cases[case_id] = {
            "status": "FOUND",
            "evidence": [
                serialize_policy_evidence(item)
                for item in matched
            ],
        }
        bound_cases.append(expected_case)

    return tuple(bound_cases), {
        "schema_version": POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION,
        "release_id": release_id,
        "source_dataset": fixture.source_dataset,
        "policy_as_of": policy_as_of.isoformat(),
        "cases": fixture_cases,
    }


def _validate_timestamp(value: str, label: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} 必须是 ISO-8601 时间") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} 必须包含时区")
    return parsed.isoformat()


def _signoff_record(
    binding: _ReleaseBindingContext,
    *,
    source_version: str,
    source_owner: str,
    source_signed_off_at: str,
    hashes: _BindingHashes,
) -> bytes:
    active_target = (
        binding.evaluation_target == "active"
    )
    heading_target = (
        "当前 active release 证据复验绑定"
        if active_target
        else "目标 release 绑定"
    )
    release_label = (
        "当前 active release"
        if active_target
        else "目标 STAGING release"
    )
    snapshot_label = (
        "当前 active release"
        if active_target
        else "目标 STAGING"
    )
    lines = [
        f"# 报告解释评测集 {binding.output_dir.name}"
        f"（{heading_target}）签核记录",
        "",
        "| 项目 | 记录 |",
        "| --- | --- |",
        f"| 绑定版本 | `{binding.output_dir.name}` |",
        f"| 继承的签核版本 | `{source_version}` |",
        f"| {release_label} | `{binding.release_id}` |",
        f"| 原签核人 | {source_owner} |",
        f"| 原签核时间 | `{source_signed_off_at}` |",
        f"| release 绑定确认人 | {binding.confirmed_by} |",
        f"| release 绑定确认时间 | `{binding.confirmed_at}` |",
        f"| 审阅文件 SHA-256 | `{hashes.review_sha256}` |",
        "",
        "## 继承与变更边界",
        "",
        "- 继承已签核的问题、预期回答、回答重点和边界条件；",
        "- `fixtures/parent-report.json` 与",
        "  `fixtures/eligibility-artifact.json` 只替换目标 release 身份；",
        f"- 政策样本先对{snapshot_label} 快照执行无模型真实检索，逐条确认",
        "  章程标题、章节、学校、来源和原文覆盖已审阅条款后，才替换为",
        "  真实 `evidence_id` 与 `fact_ref`；",
        "- 预期无证据或需要澄清的样本若检索到章程，绑定直接失败关闭；",
        "- 本记录不包含真实模型质量结论；真实执行、人工逐条审阅和发布签核",
        "  仍须单独完成。",
        "",
        "## 内容哈希",
        "",
        f"- `dataset_sha256`：`{hashes.dataset_sha256}`",
        f"- `parent_report_sha256`：`{hashes.parent_report_sha256}`",
        "- `eligibility_artifact_sha256`：",
        f"  `{hashes.eligibility_artifact_sha256}`",
    ]
    if hashes.policy_evidence_sha256 is not None:
        lines.extend([
            f"- `policy_evidence_sha256`："
            f"`{hashes.policy_evidence_sha256}`",
        ])
    if active_target:
        lines.extend([
            "",
            "## 证据边界",
            "",
            "- 本目录只用于当前 active release 的 evidence-only 报告解释复验，"
            "不修改 active release，也不形成新的发布或激活操作。",
        ])
    return ("\n".join(lines) + "\n").encode("utf-8")


def _baseline_status_payload(
    source_dir: Path,
    *,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    source = source_dir / "real-model-baseline-status.json"
    if source.is_file():
        payload = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("real-model-baseline-status 必须是对象")
    else:
        payload = {
            "schema_version": REAL_MODEL_BASELINE_SCHEMA_VERSION,
            "contract": manifest["contract_identity"],
        }
    for field in (
        "eval_run_id",
        "result_sha256",
        "human_review",
        "total_provider_attempts",
        "total_provider_cost_micro_usd",
        "total_provider_cost_micro_cny",
    ):
        payload.pop(field, None)
    evaluation_target = normalize_evaluation_target(
        str(
            manifest.get("evaluation_target")
            or EVALUATION_TARGET_STAGING
        )
    )
    target_label = (
        "当前 active release"
        if evaluation_target == "active"
        else "目标 STAGING release"
    )
    payload.update({
        "execution_mode": "REAL_MODEL",
        "evaluation_target": evaluation_target,
        "release_gate": "BLOCKED_CONTRACT_ONLY",
        "release_id": manifest["release_id"],
        "status": "NOT_RUN",
        "reason": (
            f"已完成{target_label}绑定；真实模型尚未执行，"
            "不得用契约 fixture 冒充真实模型质量。"
        ),
        "reproduction_command": (
            "make report-explain-eval-real "
            f"DATASET='{manifest['dataset_version']}' "
            "OUTCOMES=/path/to/outcomes.jsonl "
            "OUTPUT=/tmp/report-explain-real-baseline.json "
            "DSN=postgresql://..."
        ),
        "required_before_run": [
            "明确授权的真实模型费用上限",
            f"绑定{target_label}的临时 LLM Gateway",
            f"{manifest['case_count']} 条真实执行 outcomes.jsonl",
            "人工逐条审阅全部可回答样本",
        ],
        "dataset": {
            "case_count": manifest["case_count"],
            "evaluation_contract_version": (
                manifest["evaluation_contract_version"]
            ),
            "fixtures": {
                field: manifest["fixtures"][field]
                for field in (
                    "eligibility_artifact_sha256",
                    "parent_report_sha256",
                    "policy_evidence_sha256",
                )
                if field in manifest["fixtures"]
            },
            "owner": manifest["owner"],
            "owner_status": manifest["owner_status"],
            "sha256": manifest["dataset_sha256"],
            "signed_off_at": manifest["signed_off_at"],
            "version": manifest["dataset_version"],
        },
    })
    payload["contract"] = manifest["contract_identity"]
    return payload


def _build_binding_payloads(
    source_dataset: ReportExplainEvalDataset,
    bound_cases: tuple[dict[str, Any], ...],
    policy_fixture: dict[str, Any] | None,
    binding: _ReleaseBindingContext,
) -> _BindingPayloads:
    source_manifest = source_dataset.manifest
    old_release_id = str(source_manifest["release_id"])
    parent_report = _replace_release_id(
        source_dataset.parent_report,
        old_release_id=old_release_id,
        new_release_id=binding.release_id,
    )
    eligibility_artifact = _replace_release_id(
        source_dataset.eligibility_artifact,
        old_release_id=old_release_id,
        new_release_id=binding.release_id,
    )
    cases_bytes = _render_cases(bound_cases)
    parent_bytes = _render_json(parent_report)
    eligibility_bytes = _render_json(eligibility_artifact)
    policy_bytes = (
        _render_json(policy_fixture)
        if policy_fixture is not None
        else None
    )
    review_file = Path(str(source_manifest["review_file"]))
    if review_file.is_absolute() or ".." in review_file.parts:
        raise ValueError("review_file 路径无效")
    source_review = binding.source_dir / review_file
    review_bytes = source_review.read_bytes()
    if (
        source_manifest.get("review_sha256")
        and _sha256_bytes(review_bytes)
        != source_manifest["review_sha256"]
    ):
        raise ValueError("审阅文件哈希与 manifest 不一致")

    manifest = copy.deepcopy(source_manifest)
    fixtures = dict(manifest["fixtures"])
    fixtures.update({
        "parent_report_file": "fixtures/parent-report.json",
        "parent_report_sha256": _sha256_bytes(parent_bytes),
        "eligibility_artifact_file": (
            "fixtures/eligibility-artifact.json"
        ),
        "eligibility_artifact_sha256": (
            _sha256_bytes(eligibility_bytes)
        ),
    })
    if policy_bytes is not None:
        fixtures.update({
            "policy_evidence_file": (
                "fixtures/policy-evidence.json"
            ),
            "policy_evidence_sha256": (
                _sha256_bytes(policy_bytes)
            ),
        })
    manifest.update({
        "cases_file": "cases.jsonl",
        "created_at": binding.created_at,
        "dataset_sha256": _sha256_bytes(cases_bytes),
        "dataset_version": binding.output_dir.name,
        "evaluation_target": binding.evaluation_target,
        "fixtures": fixtures,
        "release_id": binding.release_id,
        "signoff_record_file": "signoff-record.md",
        "binding": {
            "confirmed_by": binding.confirmed_by,
            "confirmed_at": binding.confirmed_at,
            "source_dataset_version": (
                source_manifest["dataset_version"]
            ),
            "source_dataset_sha256": (
                source_manifest["dataset_sha256"]
            ),
        },
        "notes": (
            "由已签核评测集派生的"
            + (
                "当前 active release evidence-only 复验绑定版本："
                if binding.evaluation_target == "active"
                else "目标 STAGING release 绑定版本："
            )
            +
            "只替换 release 身份，并把政策样本映射到目标快照真实"
            "检索证据身份；原已签核数据集保持不变。"
        ),
    })
    source_signed_off_at = _validate_timestamp(
        str(source_manifest.get("signed_off_at") or ""),
        "source signed_off_at",
    )
    hashes = _BindingHashes(
        review_sha256=_sha256_bytes(review_bytes),
        dataset_sha256=manifest["dataset_sha256"],
        parent_report_sha256=fixtures["parent_report_sha256"],
        eligibility_artifact_sha256=fixtures[
            "eligibility_artifact_sha256"
        ],
        policy_evidence_sha256=fixtures.get(
            "policy_evidence_sha256"
        ),
    )
    signoff_bytes = _signoff_record(
        binding,
        source_version=str(
            manifest["binding"]["source_dataset_version"]
        ),
        source_owner=str(manifest["owner"]),
        source_signed_off_at=source_signed_off_at,
        hashes=hashes,
    )
    manifest["signoff_record_sha256"] = _sha256_bytes(
        signoff_bytes
    )
    baseline_bytes = _render_json(
        _baseline_status_payload(
            binding.source_dir,
            manifest=manifest,
        )
    )
    return _BindingPayloads(
        manifest=manifest,
        cases_bytes=cases_bytes,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_bytes=policy_bytes,
        review_file=review_file,
        review_bytes=review_bytes,
        signoff_bytes=signoff_bytes,
        baseline_bytes=baseline_bytes,
    )


def _stage_binding_payloads(
    binding: _ReleaseBindingContext,
    payloads: _BindingPayloads,
) -> None:
    output_dir = binding.output_dir
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(
            prefix=f".{output_dir.name}.",
            dir=output_dir.parent,
        )
    )
    staging_dir = staging_root / output_dir.name
    try:
        (staging_dir / "fixtures").mkdir(parents=True)
        (staging_dir / "cases.jsonl").write_bytes(
            payloads.cases_bytes
        )
        (staging_dir / payloads.review_file).write_bytes(
            payloads.review_bytes
        )
        (staging_dir / "fixtures" / "parent-report.json").write_bytes(
            payloads.parent_bytes
        )
        (
            staging_dir
            / "fixtures"
            / "eligibility-artifact.json"
        ).write_bytes(payloads.eligibility_bytes)
        if payloads.policy_bytes is not None:
            (
                staging_dir
                / "fixtures"
                / "policy-evidence.json"
            ).write_bytes(payloads.policy_bytes)
        (staging_dir / "signoff-record.md").write_bytes(
            payloads.signoff_bytes
        )
        (
            staging_dir / "real-model-baseline-status.json"
        ).write_bytes(payloads.baseline_bytes)
        (staging_dir / "manifest.json").write_bytes(
            _render_json(payloads.manifest)
        )
        staged_dataset = load_report_explain_eval_dataset(
            staging_dir
        )
        report = evaluate_report_explain_cases(
            staged_dataset,
            build_contract_stub_outcomes(staged_dataset),
            execution_mode="CONTRACT_STUB",
        )
        if report.hard_gate_status != "PASS":
            first_failure = (
                report.failure_details[0]["first_diff"]
                if report.failure_details
                else None
            )
            raise ValueError(
                "绑定后的确定性契约门禁未通过："
                + ", ".join(report.failed_case_ids)
                + f"；首个差异：{first_failure}"
            )
        staging_dir.rename(output_dir)
    except Exception:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise
    shutil.rmtree(staging_root, ignore_errors=True)


def _write_binding(
    *,
    source_dataset: ReportExplainEvalDataset,
    bound_cases: tuple[dict[str, Any], ...],
    policy_fixture: dict[str, Any] | None,
    binding: _ReleaseBindingContext,
) -> None:
    if binding.output_dir.exists():
        raise RuntimeError("拒绝覆盖已有绑定评测集")
    payloads = _build_binding_payloads(
        source_dataset,
        bound_cases,
        policy_fixture,
        binding,
    )
    _stage_binding_payloads(binding, payloads)


def bind_report_explain_eval_release(
    source_dir: str | Path,
    output_dir: str | Path,
    *,
    release_id: str,
    policy_as_of: date | None,
    results_by_case: Mapping[str, PolicyRetrievalResult],
    confirmed_by: str,
    confirmed_at: str,
    created_at: str | None = None,
    target_mode: str = EVALUATION_TARGET_STAGING,
) -> dict[str, Any]:
    evaluation_target = normalize_evaluation_target(target_mode)
    source_path = Path(source_dir).resolve()
    output_path = Path(output_dir).resolve()
    dataset = load_report_explain_eval_dataset(source_path)
    if dataset.manifest["owner_status"] != "SIGNED_OFF":
        raise ValueError("只有 SIGNED_OFF 数据集可以绑定目标 release")
    if not str(release_id).strip():
        raise ValueError("release_id 不能为空")
    if not str(confirmed_by).strip():
        raise ValueError("confirmed_by 不能为空")
    confirmed_at = _validate_timestamp(
        confirmed_at,
        "confirmed_at",
    )
    created_at = _validate_timestamp(
        created_at or confirmed_at,
        "created_at",
    )
    bound_cases, policy_fixture = _bind_policy_cases(
        dataset,
        release_id=release_id,
        policy_as_of=policy_as_of,
        results_by_case=results_by_case,
    )
    _write_binding(
        source_dataset=dataset,
        bound_cases=bound_cases,
        policy_fixture=policy_fixture,
        binding=_ReleaseBindingContext(
            source_dir=source_path,
            output_dir=output_path,
            release_id=release_id,
            evaluation_target=evaluation_target,
            confirmed_by=confirmed_by.strip(),
            confirmed_at=confirmed_at,
            created_at=created_at,
        ),
    )
    return {
        "action": "BIND_REPORT_EXPLAIN_EVAL_RELEASE",
        "source_dataset": dataset.manifest["dataset_version"],
        "dataset_version": output_path.name,
        "release_id": release_id,
        "evaluation_target": evaluation_target,
        "case_count": len(bound_cases),
        "policy_case_count": (
            len(policy_fixture["cases"])
            if policy_fixture is not None
            else 0
        ),
        "output": str(output_path),
    }


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "将已签核报告解释评测集绑定到目标 STAGING 或当前 active release；"
            "不调用模型、不修改数据库或已有数据集"
        )
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--dsn")
    parser.add_argument("--confirmed-by", required=True)
    parser.add_argument("--confirmed-at", required=True)
    parser.add_argument("--created-at")
    parser.add_argument(
        "--target-mode",
        choices=("staging", "active"),
        default=EVALUATION_TARGET_STAGING,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        dataset = load_report_explain_eval_dataset(args.dataset)
        if dataset.manifest["owner_status"] != "SIGNED_OFF":
            raise ValueError(
                "只有 SIGNED_OFF 数据集可以绑定目标 release"
            )
        if args.output.exists():
            raise RuntimeError("拒绝覆盖已有绑定评测集")
        results: dict[str, PolicyRetrievalResult] = {}
        policy_as_of = (
            dataset.policy_evidence.policy_as_of
            if dataset.policy_evidence is not None
            else None
        )
        if dataset_requires_policy_retrieval(dataset):
            if not args.dsn:
                raise ValueError(
                    "政策评测集绑定必须提供 --dsn"
                )
            retriever = PostgresPolicyRetriever(
                args.dsn,
                evaluation_release_id=args.release_id,
                evaluation_target=args.target_mode,
                strict_embedding=True,
            )
            snapshot = retriever.preflight_evaluation(
                args.release_id
            )
            policy_as_of = date.fromisoformat(
                snapshot["policy_as_of"]
            )
            results = asyncio.run(
                retrieve_policy_cases(
                    dataset,
                    release_id=args.release_id,
                    retriever=retriever,
                )
            )
        summary = bind_report_explain_eval_release(
            args.dataset,
            args.output,
            release_id=args.release_id,
            policy_as_of=policy_as_of,
            results_by_case=results,
            confirmed_by=args.confirmed_by,
            confirmed_at=args.confirmed_at,
            created_at=args.created_at,
            target_mode=args.target_mode,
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
    except PolicyRetrievalError as exc:
        print(
            f"error: {exc.reason}: {exc}",
            file=sys.stderr,
        )
        return 1
    except (
        OSError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
