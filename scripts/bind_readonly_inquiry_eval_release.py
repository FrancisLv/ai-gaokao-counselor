#!/usr/bin/env python3
"""将已签核的受控只读查询评测集绑定到目标 STAGING release。"""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any

import psycopg
from psycopg.rows import dict_row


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
    report_explain_contract_identity,
)
from app.run_lifecycle.release_runtime import (  # noqa: E402
    ReleaseRuntimeConfigError,
    resolve_release_runtime_config,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    ReadonlyInquiryEvalDataset,
    build_contract_stub_outcomes,
    evaluate_readonly_inquiry_cases,
    load_readonly_inquiry_eval_dataset,
)
from eval.report_explain_policy_fixture import (  # noqa: E402
    serialize_policy_evidence,
)
from rag.policy_retrieval import (  # noqa: E402
    ApplicabilityScope,
    EvidenceRef,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
    sanitize_policy_search_query,
)
from report_explain_section_paths import (  # noqa: E402
    section_path_matches_expected,
)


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


def _render_cases(cases: Sequence[Mapping[str, Any]]) -> bytes:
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


def _validate_timestamp(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} 不能为空")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label} 必须是 ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} 必须包含时区")
    return text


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


def _normalized_clause_text(value: str) -> str:
    return re.sub(r"\s+", "", value).strip()


def _evidence_matches_expected(
    expected: Mapping[str, Any],
    result: EvidenceRef,
) -> bool:
    document = result.document
    return (
        str(expected.get("document_type") or "").strip()
        == str(document.document_type or "").strip()
        and str(expected.get("title") or "").strip()
        == str(document.title or "").strip()
        and str(expected.get("issuer") or "").strip()
        == str(document.issuer or "").strip()
        and section_path_matches_expected(
            str(expected.get("section_path") or ""),
            str(document.section_path or ""),
            actual_excerpt=str(document.excerpt or ""),
        )
        and str(expected.get("school_id") or "").strip()
        == str(document.school_id or "").strip()
        and str(expected.get("source_uri") or "").strip()
        == str(document.source_uri or "").strip()
        and _normalized_clause_text(
            str(expected.get("excerpt") or "")
        )
        in _normalized_clause_text(
            str(document.excerpt or "")
        )
    )


def _match_case_evidence(
    case_id: str,
    expected: Sequence[Mapping[str, Any]],
    actual: PolicyRetrievalResult,
) -> tuple[EvidenceRef, ...]:
    matched: list[EvidenceRef] = []
    used_indexes: set[int] = set()
    for expected_item in expected:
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
                f"{expected_item.get('title')} / "
                f"{expected_item.get('section_path')}"
            )
        used_indexes.add(index)
        matched.append(actual.evidence[index])
    return tuple(matched)


def _policy_scope_for_case(
    case: Mapping[str, Any],
) -> ApplicabilityScope:
    raw_scope = case.get("scope")
    if not isinstance(raw_scope, Mapping):
        raise ValueError(f"{case['case_id']}: scope 无效")
    contract = case.get("policy_contract")
    evidence_scope = (
        contract.get("evidence_scope")
        if isinstance(contract, Mapping)
        else None
    )
    if not isinstance(evidence_scope, Mapping):
        evidence_scope = {}

    def pick(
        primary: Any,
        fallback: Any,
        default: str,
    ) -> str:
        for value in (primary, fallback):
            text = str(value or "").strip()
            if text:
                return text
        return default

    raw_year = raw_scope.get("application_year")
    if isinstance(raw_year, bool):
        raise ValueError(f"{case['case_id']}: scope 年份无效")
    try:
        application_year = int(str(raw_year or "").strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{case['case_id']}: scope 年份无效"
        ) from exc
    if application_year <= 0:
        raise ValueError(f"{case['case_id']}: scope 年份无效")
    return ApplicabilityScope(
        province=pick(
            evidence_scope.get("province"),
            raw_scope.get("province"),
            "湖南",
        ),
        application_year=application_year,
        category=pick(
            evidence_scope.get("category"),
            raw_scope.get("category"),
            "不限",
        ),
        batch=pick(
            evidence_scope.get("batch"),
            raw_scope.get("batch"),
            "不限",
        ),
    )


def policy_retrieval_queries(
    dataset: ReadonlyInquiryEvalDataset,
    *,
    release_id: str,
) -> tuple[tuple[str, PolicyRetrievalQuery], ...]:
    fixture_cases = dict(dataset.policy_evidence.get("cases") or {})
    queries: list[tuple[str, PolicyRetrievalQuery]] = []
    for case in dataset.cases:
        case_id = str(case["case_id"])
        fixture_entry = fixture_cases.get(case_id)
        if not isinstance(fixture_entry, Mapping):
            continue
        if fixture_entry.get("status") != "FOUND":
            continue
        contract = case.get("policy_contract")
        evidence_scope = (
            contract.get("evidence_scope")
            if isinstance(contract, Mapping)
            else None
        )
        if not isinstance(evidence_scope, Mapping):
            raise ValueError(
                f"{case_id}: policy_contract.evidence_scope 无效"
            )
        school_id = str(
            evidence_scope.get("school_id") or ""
        ).strip()
        if not school_id:
            raise ValueError(
                f"{case_id}: 缺少稳定 school_id"
            )
        queries.append((
            case_id,
            PolicyRetrievalQuery(
                principal_id=f"eval-binding:{release_id}",
                query_text=sanitize_policy_search_query(
                    str(case["question"])
                ),
                scope=_policy_scope_for_case(case),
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
    dataset: ReadonlyInquiryEvalDataset,
    *,
    release_id: str,
    retriever,
) -> dict[str, PolicyRetrievalResult]:
    results: dict[str, PolicyRetrievalResult] = {}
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


def _validate_release_metadata(
    dataset: ReadonlyInquiryEvalDataset,
    *,
    release_id: str,
    release_metadata: Mapping[str, Any] | None,
) -> None:
    if release_metadata is None:
        return
    if release_metadata.get("status") != "STAGING":
        raise ValueError(
            "真实评测目标必须是未撤销的 STAGING release"
        )
    if release_metadata.get("revoked_at") is not None:
        raise ValueError("目标 STAGING release 已撤销")
    manifest = release_metadata.get("manifest")
    if not isinstance(manifest, Mapping):
        raise ValueError("目标 release manifest 无效")
    if (
        not isinstance(manifest.get("policy_snapshot"), Mapping)
        or not str(manifest.get("policy_snapshot_sha256") or "").strip()
    ):
        raise ValueError(
            "目标 STAGING release 缺少固化政策快照"
        )
    try:
        runtime = resolve_release_runtime_config(manifest)
    except ReleaseRuntimeConfigError as exc:
        raise ValueError(
            f"目标 STAGING release runtime_config 无效：{exc}"
        ) from exc
    contract = report_explain_contract_identity(
        runtime.report_explain_contract_version
    )
    dataset_contract = dataset.manifest.get("contract_identity")
    if not isinstance(dataset_contract, Mapping):
        raise ValueError("数据集 contract_identity 无效")
    for key, value in contract.items():
        dataset_key = (
            "model_route_version"
            if key == "model_route_version"
            else f"report_explain_{key}"
        )
        if dataset_contract.get(dataset_key) != value:
            raise ValueError(
                f"数据集契约与目标 release 不匹配：{dataset_key}"
            )
    if release_metadata.get("report_explain_route_version") != (
        contract["model_route_version"]
    ):
        raise ValueError(
            "目标 STAGING release 缺少匹配的模型路由"
        )


def validate_staging_release(
    dsn: str,
    release_id: str,
) -> dict[str, Any]:
    if not str(dsn or "").strip():
        raise ValueError("绑定目标 STAGING release 必须提供 --dsn")
    with psycopg.connect(
        dsn,
        autocommit=True,
        row_factory=dict_row,
    ) as conn:
        release = conn.execute(
            """
            SELECT status, revoked_at, manifest
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        ).fetchone()
        if release is None:
            raise ValueError("目标 release 不存在")
        route = conn.execute(
            """
            SELECT route_version
            FROM llm_role_route
            WHERE release_id = %s
              AND role = 'report_explain'
            """,
            (release_id,),
        ).fetchone()
    return {
        "status": release["status"],
        "revoked_at": release["revoked_at"],
        "manifest": release["manifest"],
        "report_explain_route_version": (
            str(route["route_version"] or "")
            if route is not None
            else ""
        ),
    }


def _bound_policy_evidence(
    dataset: ReadonlyInquiryEvalDataset,
    *,
    release_id: str,
    results_by_case: Mapping[str, PolicyRetrievalResult],
) -> tuple[
    tuple[dict[str, Any], ...],
    dict[str, Any],
    tuple[dict[str, str], ...],
]:
    fixture = dict(dataset.policy_evidence)
    fixture_cases = dict(fixture.get("cases") or {})
    bound_cases: list[dict[str, Any]] = []
    mismatches: list[dict[str, str]] = []
    for raw_case in dataset.cases:
        case = json.loads(json.dumps(raw_case, ensure_ascii=False))
        case_id = str(case["case_id"])
        fixture_entry = fixture_cases.get(case_id)
        if (
            not isinstance(fixture_entry, dict)
            or fixture_entry.get("status") != "FOUND"
        ):
            bound_cases.append(case)
            continue
        result = results_by_case.get(case_id)
        if result is None:
            mismatches.append({
                "case_id": case_id,
                "reason": "MISSING_TARGET_RESULT",
            })
            bound_cases.append(case)
            continue
        if result.status != "FOUND":
            mismatches.append({
                "case_id": case_id,
                "reason": f"TARGET_STATUS_{result.status}",
            })
            bound_cases.append(case)
            continue
        expected_evidence = fixture_entry.get("evidence")
        if (
            not isinstance(expected_evidence, list)
            or not expected_evidence
        ):
            raise ValueError(
                f"{case_id}: FOUND fixture 缺少 evidence"
            )
        try:
            matched = _match_case_evidence(
                case_id,
                expected_evidence,
                result,
            )
        except ValueError:
            mismatches.append({
                "case_id": case_id,
                "reason": "EXPECTED_EVIDENCE_NOT_FOUND",
            })
            bound_cases.append(case)
            continue
        expected_refs = case["expected"].get(
            "required_evidence_refs"
        )
        if not isinstance(expected_refs, list):
            raise ValueError(
                f"{case_id}: required_evidence_refs 无效"
            )
        if expected_refs and len(expected_refs) != len(matched):
            raise ValueError(
                f"{case_id}: required_evidence_refs 与证据数量不一致"
            )
        if expected_refs:
            remapped_evidence_ids = [
                item.evidence_id for item in matched
            ]
            case["expected"]["required_evidence_refs"] = (
                remapped_evidence_ids
            )
            trajectory = case["expected"].get("trajectory")
            if isinstance(trajectory, dict):
                trajectory["required_output_refs"] = [
                    f"evidence:{evidence_id}"
                    for evidence_id in remapped_evidence_ids
                ]
                contracts = trajectory.get(
                    "argument_contracts"
                )
                if isinstance(contracts, list):
                    for contract in contracts:
                        if (
                            isinstance(contract, dict)
                            and contract.get("tool")
                            == "get_evidence_detail"
                            and "contains_all" in contract
                        ):
                            contract["contains_all"] = list(
                                remapped_evidence_ids
                            )
        fixture_cases[case_id] = {
            "status": "FOUND",
            "evidence": [
                serialize_policy_evidence(item)
                for item in matched
            ],
        }
        bound_cases.append(case)

    fixture.update({
        "cases": fixture_cases,
        "release_id": release_id,
    })
    return tuple(bound_cases), fixture, tuple(mismatches)


def _binding_signoff_record(
    *,
    source_version: str,
    output_version: str,
    case_count: int,
    release_id: str,
    confirmed_by: str,
    confirmed_at: str,
    created_at: str,
    source_signed_off_at: str,
    review_file: str,
    review_bytes: bytes,
    cases_bytes: bytes,
    parent_bytes: bytes,
    eligibility_bytes: bytes,
    policy_bytes: bytes,
    policy_evidence_mismatch_count: int,
) -> bytes:
    lines = [
        "# 受控只读查询评测集目标 STAGING release 绑定记录",
        "",
        "| 项目 | 记录 |",
        "| --- | --- |",
        f"| 来源已签核版本 | `{source_version}` |",
        f"| 绑定版本 | `{output_version}` |",
        f"| 目标 STAGING release | `{release_id}` |",
        f"| 绑定确认人 | {confirmed_by} |",
        f"| 绑定确认时间 | `{confirmed_at}` |",
        f"| 来源数据签核时间 | `{source_signed_off_at}` |",
        f"| 审阅文件 | `{review_file}` |",
        "",
        "## 绑定范围",
        "",
        f"- 继承来源版本的 {case_count} 条问题、预期回答和质量边界；",
        "- 仅替换目标 release 身份，并把 FOUND 政策样本的证据身份重映射为目标"
        "政策快照中的真实检索结果；",
        f"- 目标快照政策证据未匹配样本数：{policy_evidence_mismatch_count}；"
        "未匹配样本保留原验收预期，真实评测会将其暴露为失败信号；",
        "- 不改变已签核的问题、预期状态、必需回答或禁止回答；",
        "- 本记录不代表真实模型评测或发布激活通过。",
        "",
        "## 内容哈希",
        "",
        f"- `dataset_sha256`：`{_sha256_bytes(cases_bytes)}`",
        f"- `review_sha256`：`{_sha256_bytes(review_bytes)}`",
        f"- `parent_report_sha256`：`{_sha256_bytes(parent_bytes)}`",
        f"- `eligibility_artifact_sha256`："
        f"`{_sha256_bytes(eligibility_bytes)}`",
        f"- `policy_evidence_sha256`：`{_sha256_bytes(policy_bytes)}`",
        "",
        "## 状态说明",
        "",
        "目标 release 仍未激活；真实模型执行、费用授权、真实回答人工逐条审阅和"
        "发布签核仍需独立完成。",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def bind_readonly_inquiry_eval_release(
    source_dir: str | Path,
    output_dir: str | Path,
    *,
    release_id: str,
    confirmed_by: str,
    confirmed_at: str,
    results_by_case: Mapping[str, PolicyRetrievalResult],
    release_metadata: Mapping[str, Any] | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    source_path = Path(source_dir).resolve()
    output_path = Path(output_dir).resolve()
    release_id = str(release_id or "").strip()
    confirmed_by = str(confirmed_by or "").strip()
    if not release_id:
        raise ValueError("release_id 不能为空")
    if not confirmed_by:
        raise ValueError("confirmed_by 不能为空")
    confirmed_at = _validate_timestamp(
        confirmed_at,
        "confirmed_at",
    )
    created_at = _validate_timestamp(
        created_at or confirmed_at,
        "created_at",
    )
    dataset = load_readonly_inquiry_eval_dataset(source_path)
    if dataset.manifest["owner_status"] != "SIGNED_OFF":
        raise ValueError(
            "只有 SIGNED_OFF 数据集可以绑定目标 release"
        )
    if dataset.manifest.get("binding") is not None:
        raise ValueError("已绑定的数据集不能重复绑定")
    if output_path.exists():
        raise RuntimeError("拒绝覆盖已有绑定评测集")
    source_version = str(
        dataset.manifest["dataset_version"]
    )
    expected_prefix = f"{source_version}-"
    if not output_path.name.startswith(expected_prefix):
        raise ValueError(
            f"绑定目录名必须以 {expected_prefix} 开头"
        )
    _validate_release_metadata(
        dataset,
        release_id=release_id,
        release_metadata=release_metadata,
    )

    source_release_id = str(dataset.manifest["release_id"])
    bound_cases, policy_fixture, policy_mismatches = (
        _bound_policy_evidence(
            dataset,
            release_id=release_id,
            results_by_case=results_by_case,
        )
    )
    if release_metadata is not None:
        policy_as_of = str(
            release_metadata.get("policy_as_of") or ""
        ).strip()
        if policy_as_of:
            policy_fixture["policy_as_of"] = policy_as_of
    parent_report = _replace_release_id(
        dataset.parent_report,
        old_release_id=source_release_id,
        new_release_id=release_id,
    )
    eligibility_artifact = _replace_release_id(
        dataset.eligibility_artifact,
        old_release_id=source_release_id,
        new_release_id=release_id,
    )
    cases_bytes = _render_cases(bound_cases)
    parent_bytes = _render_json(parent_report)
    eligibility_bytes = _render_json(eligibility_artifact)
    policy_bytes = _render_json(policy_fixture)
    review_name = str(dataset.manifest["review_file"])
    review_relative = Path(review_name)
    if (
        review_relative.is_absolute()
        or ".." in review_relative.parts
    ):
        raise ValueError("review_file 路径无效")
    review_path = source_path / review_relative
    review_bytes = review_path.read_bytes()
    review_sha = _sha256_bytes(review_bytes)
    if review_sha != dataset.manifest["review_sha256"]:
        raise ValueError("审阅文件哈希与 manifest 不一致")

    manifest = json.loads(json.dumps(
        dataset.manifest,
        ensure_ascii=False,
    ))
    manifest.pop("predecessor_dataset_version", None)
    manifest.pop("predecessor_dataset_sha256", None)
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
        "policy_evidence_file": "fixtures/policy-evidence.json",
        "policy_evidence_sha256": (
            _sha256_bytes(policy_bytes)
        ),
    })
    manifest.update({
        "binding": {
            "confirmed_at": confirmed_at,
            "confirmed_by": confirmed_by,
            "created_at": created_at,
            "policy_as_of": str(
                policy_fixture.get("policy_as_of") or ""
            ),
            "policy_evidence_mismatches": list(
                policy_mismatches
            ),
            "source_dataset_sha256": (
                dataset.manifest["dataset_sha256"]
            ),
            "source_dataset_version": source_version,
            "source_signed_off_at": dataset.manifest[
                "signed_off_at"
            ],
            "target_release_id": release_id,
        },
        "cases_file": "cases.jsonl",
        "created_at": created_at,
        "dataset_sha256": _sha256_bytes(cases_bytes),
        "dataset_version": output_path.name,
        "fixtures": fixtures,
        "notes": (
            "由已签核受控只读查询评测集派生的目标 STAGING release "
            "绑定版本；仅替换 release 身份并重映射真实政策证据，"
            "原已签核数据集保持不变。"
        ),
        "release_id": release_id,
        "review_file": review_name,
        "review_sha256": review_sha,
        "signoff_record_file": "signoff-record.md",
    })
    signoff_bytes = _binding_signoff_record(
        source_version=source_version,
        output_version=output_path.name,
        case_count=len(bound_cases),
        release_id=release_id,
        confirmed_by=confirmed_by,
        confirmed_at=confirmed_at,
        created_at=created_at,
        source_signed_off_at=str(
            dataset.manifest["signed_off_at"]
        ),
        review_file=review_name,
        review_bytes=review_bytes,
        cases_bytes=cases_bytes,
        parent_bytes=parent_bytes,
        eligibility_bytes=eligibility_bytes,
        policy_bytes=policy_bytes,
        policy_evidence_mismatch_count=len(
            policy_mismatches
        ),
    )
    manifest["signoff_record_sha256"] = _sha256_bytes(
        signoff_bytes
    )
    manifest_bytes = _render_json(manifest)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(
            prefix=f".{output_path.name}.",
            dir=output_path.parent,
        )
    )
    staging_dir = staging_root / output_path.name
    try:
        (staging_dir / "fixtures").mkdir(parents=True)
        (staging_dir / "cases.jsonl").write_bytes(cases_bytes)
        (staging_dir / "fixtures" / "parent-report.json").write_bytes(
            parent_bytes
        )
        (
            staging_dir / "fixtures" / "eligibility-artifact.json"
        ).write_bytes(eligibility_bytes)
        (
            staging_dir / "fixtures" / "policy-evidence.json"
        ).write_bytes(policy_bytes)
        review_target = staging_dir / review_name
        review_target.parent.mkdir(parents=True, exist_ok=True)
        review_target.write_bytes(review_bytes)
        (staging_dir / "signoff-record.md").write_bytes(
            signoff_bytes
        )
        (staging_dir / "manifest.json").write_bytes(
            manifest_bytes
        )
        source_aliases = {
            source_version: source_path,
        }
        trajectory_source_version = str(
            manifest.get("source_dataset_version") or ""
        ).strip()
        if trajectory_source_version:
            source_aliases.setdefault(
                trajectory_source_version,
                source_path.parent / trajectory_source_version,
            )
        for alias_name, alias_target in source_aliases.items():
            if not alias_target.is_dir():
                raise ValueError(
                    "评测集依赖目录不存在："
                    + str(alias_target)
                )
            source_alias = staging_root / alias_name
            if not source_alias.exists():
                source_alias.symlink_to(
                    alias_target,
                    target_is_directory=True,
                )
        staged = load_readonly_inquiry_eval_dataset(staging_dir)
        report = evaluate_readonly_inquiry_cases(
            staged,
            build_contract_stub_outcomes(staged),
            execution_mode="CONTRACT_STUB",
        )
        if report.hard_gate_status != "PASS":
            raise ValueError(
                "绑定后的确定性契约门禁未通过："
                + ", ".join(report.failed_case_ids)
            )
        staging_dir.rename(output_path)
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    return {
        "action": "BIND_READONLY_INQUIRY_EVAL_RELEASE",
        "case_count": len(bound_cases),
        "dataset_version": output_path.name,
        "output": str(output_path),
        "policy_evidence_mismatch_count": len(
            policy_mismatches
        ),
        "release_id": release_id,
        "source_dataset": source_version,
    }


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "将已签核受控只读查询评测集绑定到目标 STAGING "
            "release；不调用模型、不激活 release"
        )
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--confirmed-by", required=True)
    parser.add_argument("--confirmed-at", required=True)
    parser.add_argument("--created-at")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        dataset = load_readonly_inquiry_eval_dataset(args.dataset)
        release_metadata = validate_staging_release(
            args.dsn,
            args.release_id,
        )
        retriever = PostgresPolicyRetriever(
            args.dsn,
            evaluation_release_id=args.release_id,
            strict_embedding=True,
        )
        snapshot = retriever.preflight_evaluation(
            args.release_id
        )
        policy_as_of = str(
            snapshot.get("policy_as_of") or ""
        ).strip()
        import asyncio

        results = asyncio.run(
            retrieve_policy_cases(
                dataset,
                release_id=args.release_id,
                retriever=retriever,
            )
        )
        summary = bind_readonly_inquiry_eval_release(
            args.dataset,
            args.output,
            release_id=args.release_id,
            confirmed_by=args.confirmed_by,
            confirmed_at=args.confirmed_at,
            results_by_case=results,
            release_metadata={
                **release_metadata,
                "policy_as_of": policy_as_of,
            },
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
    except (
        OSError,
        RuntimeError,
        ValueError,
        psycopg.Error,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
