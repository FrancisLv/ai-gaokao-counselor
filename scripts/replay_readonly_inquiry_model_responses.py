#!/usr/bin/env python3
"""导出并离线回放受控只读查询 r1～r12 的原始模型回答。"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import copy
from dataclasses import fields
from datetime import date, datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Mapping, Sequence
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from psycopg.rows import dict_row


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (SCRIPTS, ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle.models import (  # noqa: E402
    ReportExplanationCitationView,
)
from app.run_lifecycle.major_catalog import (  # noqa: E402
    MajorCatalog,
    MajorCatalogSnapshot,
    MajorCatalogUnavailable,
    PostgresMajorCatalog,
    StaticMajorCatalog,
)
from app.run_lifecycle.policy_answer import (  # noqa: E402
    PolicyAnswerAgent,
    _policy_answer_bundle_with_candidate_identity,
)
from app.run_lifecycle.policy_answer_presenter import (  # noqa: E402
    DEFAULT_POLICY_ANSWER_PRESENTER,
    PolicyAnswerRenderContext,
)
from app.run_lifecycle.readonly_inquiry import (  # noqa: E402
    ReadonlyInquiryResolution,
)
from app.run_lifecycle.report_explain_agent import (  # noqa: E402
    ReportAnswerDraft,
    ReportExplainRejected,
    ReportExplainUnavailable,
    ReportFactBundle,
    ReportOverviewFact,
    _parse_answer_payload,
    _policy_evidence_only_fact_bundle,
    _policy_model_fact_bundle,
    _render_model_answer,
    _without_candidate_eligibility_policy_blocks,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    load_readonly_inquiry_eval_dataset,
)
from run_readonly_inquiry_real_eval import (  # noqa: E402
    evaluation_binding,
)
from rag.policy_retrieval import (  # noqa: E402
    DocumentApplicability,
    DocumentEvidence,
    EvidenceRef,
    PolicyRetrievalDiagnostics,
    PolicyRetrievalResult,
)


REPLAY_SCHEMA_VERSION = "readonly-inquiry-response-replay-v1"
REPLAY_MANIFEST_SCHEMA_VERSION = (
    "readonly-inquiry-response-replay-manifest-v1"
)
DEFAULT_DATASET = (
    ROOT
    / "data"
    / "golden"
    / (
        "readonly-inquiry-hunan-2025-v0.3.2-"
        "rel_vp_aa13c51be91f812b4687276f"
    )
)
DEFAULT_MATRIX = (
    ROOT
    / "data"
    / "replay"
    / (
        "readonly-inquiry-model-responses-"
        "v032-r1-r12.jsonl.gz"
    )
)
LEGACY_V032_R1_R11_MATRIX = (
    ROOT
    / "data"
    / "replay"
    / (
        "readonly-inquiry-model-responses-"
        "v032-r1-r11.jsonl.gz"
    )
)
DEFAULT_MAJOR_CATALOG = (
    ROOT
    / "data"
    / "replay"
    / "major-catalog-cn-undergraduate-2025.json"
)
MAJOR_CATALOG_FIXTURE_SCHEMA_VERSION = (
    "major-catalog-replay-fixture-v1"
)
V032_HISTORICAL_BATCH_IDS = (
    "readonly-inquiry-20270101-v032-r1",
    "readonly-inquiry-20270101-v032-r2",
    "readonly-inquiry-20270101-v032-r3",
    "readonly-inquiry-20270101-v032-r4",
    "readonly-inquiry-20270101-v032-r5",
    "readonly-inquiry-20270101-v032-r6",
    "readonly-inquiry-20270101-v032-r7",
    "readonly-inquiry-20270102-v032-r8",
    "readonly-inquiry-20270102-v032-r9",
    "readonly-inquiry-20270102-v032-r10",
    "readonly-inquiry-20270102-v032-r11",
)
V032_R12_BATCH_ID = "readonly-inquiry-20270102-v032-r12"
V032_BATCH_IDS = (
    *V032_HISTORICAL_BATCH_IDS,
    V032_R12_BATCH_ID,
)
_RETRY_ATTEMPT_PATTERN = re.compile(
    r":answer:retry:(?P<attempt>[0-9]+)$"
)
_PUNCTUATION_SPACE_PATTERN = re.compile(
    r"[ \t]+(?=[，。；：！？、）])"
)
_INTERNAL_POLICY_LABEL_PATTERN = re.compile(
    r"(?:硬性资格要求|资格风险提醒)\s*[：:]"
)
_SAFE_REJECTION_OUTCOMES = frozenset({
    "NO_STRUCTURED_RESPONSE",
    "REJECTED_SAFE",
    "SKIPPED_UNSUPPORTED",
})
_POLICY_CHARTER_SCOPE_LIMITATION = (
    "以上仅说明招生章程要求，不代表判断你是否符合报考条件；"
    "最终以学校和招生考试机构的正式审核结果为准，也不构成录取保证。"
)


def _stable_uuid(label: str, value: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"replay:{label}:{value}")


def _batches(
    dataset_path: Path,
    batch_ids: Sequence[str],
) -> list[dict[str, Any]]:
    dataset = load_readonly_inquiry_eval_dataset(dataset_path)
    release_id = str(dataset.manifest["release_id"])
    result: list[dict[str, Any]] = []
    for batch_id in batch_ids:
        binding = evaluation_binding(
            dataset,
            batch_id=batch_id,
        )
        session_to_case = {
            str(value["session_id"]): case_id
            for case_id, value in binding[
                "case_bindings"
            ].items()
        }
        result.append({
            "batch_id": batch_id,
            "principal_id": str(binding["principal_id"]),
            "release_id": release_id,
            "session_to_case": session_to_case,
        })
    return result


def _attempt_number(logical_call_id: str) -> int:
    match = _RETRY_ATTEMPT_PATTERN.search(logical_call_id)
    if match is None:
        return 1
    return int(match.group("attempt")) + 1


def _compact_tool_result(
    result_payload: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(result_payload, Mapping):
        return {}
    result_kind = str(
        result_payload.get("result_kind") or ""
    )
    compact = {
        "bundle": result_payload.get("bundle"),
    }
    if result_kind == "policy_search_outcome":
        for key in (
            "status",
            "limitation",
            "failure_reason",
            "degraded_reason",
        ):
            compact[key] = result_payload.get(key, "")
    return compact


def export_major_catalog_fixture(
    *,
    dsn: str,
    application_year: int = 2025,
    output_path: Path = DEFAULT_MAJOR_CATALOG,
) -> dict[str, Any]:
    """从验收库导出 sealed/COMPLETE 专业目录为不可变回放 fixture。"""
    snapshot = asyncio.run(
        PostgresMajorCatalog(dsn).snapshot(application_year)
    )
    payload = {
        "schema_version": MAJOR_CATALOG_FIXTURE_SCHEMA_VERSION,
        "catalog_version": snapshot.catalog_version,
        "application_year": snapshot.application_year,
        "coverage_status": "COMPLETE",
        "is_sealed": True,
        "major_count": len(snapshot.major_names),
        "major_names": list(snapshot.major_names),
    }
    rendered = (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")
    digest = hashlib.sha256(
        output_path.read_bytes()
    ).hexdigest()
    return {
        "fixture": _relative_path(output_path),
        "sha256": digest,
        "catalog_version": snapshot.catalog_version,
        "application_year": snapshot.application_year,
        "major_count": len(snapshot.major_names),
    }


def load_major_catalog_fixture(
    path: Path = DEFAULT_MAJOR_CATALOG,
) -> MajorCatalogSnapshot:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("major catalog fixture must be an object")
    if (
        payload.get("schema_version")
        != MAJOR_CATALOG_FIXTURE_SCHEMA_VERSION
    ):
        raise ValueError(
            "unsupported major catalog fixture schema"
        )
    if (
        payload.get("coverage_status") != "COMPLETE"
        or payload.get("is_sealed") is not True
    ):
        raise ValueError(
            "major catalog fixture must be sealed and complete"
        )
    major_names = payload.get("major_names")
    if not isinstance(major_names, list):
        raise ValueError(
            "major catalog fixture major_names must be a list"
        )
    snapshot = MajorCatalogSnapshot(
        catalog_version=str(
            payload.get("catalog_version") or ""
        ),
        application_year=int(
            payload.get("application_year") or 0
        ),
        major_names=tuple(
            str(name) for name in major_names
        ),
    )
    if int(payload.get("major_count") or 0) != len(
        snapshot.major_names
    ):
        raise ValueError(
            "major catalog fixture major_count mismatch"
        )
    return snapshot


def _relative_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def export_replay_matrix(
    *,
    dsn: str,
    dataset_path: Path,
    output_path: Path,
    batch_ids: Sequence[str] = V032_BATCH_IDS,
    major_catalog_path: Path = DEFAULT_MAJOR_CATALOG,
) -> dict[str, Any]:
    batches = _batches(dataset_path, batch_ids)
    major_catalog = load_major_catalog_fixture(
        major_catalog_path
    )
    major_catalog_sha256 = hashlib.sha256(
        major_catalog_path.read_bytes()
    ).hexdigest()
    principal_to_batch = {
        item["principal_id"]: item for item in batches
    }
    principals = sorted(principal_to_batch)
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
    ) as conn:
        calls = conn.execute(
            """
            SELECT
                c.logical_call_id,
                c.status,
                c.error_reason,
                c.response_payload,
                c.created_at,
                r.run_id,
                r.session_id,
                r.principal_id,
                r.task_input,
                r.runtime_resolution,
                e.agent_execution_id,
                e.graph_name
            FROM llm_logical_call c
            JOIN run r ON r.run_id = c.run_id
            JOIN run_agent_execution e
              ON e.run_id = r.run_id
            WHERE r.principal_id = ANY(%s::text[])
              AND c.role = 'report_explain'
              AND c.logical_call_id LIKE
                  'agent-execution:%%:answer%%'
            ORDER BY
                r.principal_id,
                r.session_id,
                c.created_at,
                c.logical_call_id
            """,
            (principals,),
        ).fetchall()
        execution_ids = sorted({
            str(row["agent_execution_id"])
            for row in calls
        })
        operations = (
            conn.execute(
                """
                SELECT
                    agent_execution_id,
                    tool_name,
                    decision_round,
                    call_ordinal,
                    operation_id,
                    result_payload
                FROM run_tool_operation
                WHERE agent_execution_id = ANY(%s::uuid[])
                  AND result_payload->>'result_kind' IN (
                      'policy_search_outcome',
                      'report_fact_bundle'
                  )
                ORDER BY
                    agent_execution_id,
                    decision_round,
                    call_ordinal,
                    operation_id
                """,
                (execution_ids,),
            ).fetchall()
            if execution_ids
            else []
        )

    tools_by_execution: dict[str, list[dict[str, Any]]] = {}
    for row in operations:
        execution_id = str(row["agent_execution_id"])
        payload = row["result_payload"]
        tools_by_execution.setdefault(
            execution_id,
            [],
        ).append({
            "tool_name": str(row["tool_name"] or ""),
            "result_kind": str(
                payload.get("result_kind") or ""
            ),
            "decision_round": int(row["decision_round"]),
            "call_ordinal": int(row["call_ordinal"]),
            "payload": _compact_tool_result(payload),
        })

    records: list[dict[str, Any]] = []
    for row in calls:
        principal_id = str(row["principal_id"])
        batch = principal_to_batch.get(principal_id)
        if batch is None:
            continue
        session_id = str(row["session_id"])
        response_payload = row["response_payload"]
        structured = (
            response_payload.get("structured_output")
            if isinstance(response_payload, Mapping)
            else None
        )
        if not isinstance(structured, Mapping):
            structured = None
        execution_id = str(row["agent_execution_id"])
        logical_call_id = str(row["logical_call_id"])
        task_input = (
            row["task_input"]
            if isinstance(row["task_input"], Mapping)
            else {}
        )
        runtime_resolution = (
            row["runtime_resolution"]
            if isinstance(
                row["runtime_resolution"],
                Mapping,
            )
            else {}
        )
        records.append({
            "schema_version": REPLAY_SCHEMA_VERSION,
            "batch_id": batch["batch_id"],
            "case_id": batch["session_to_case"].get(
                session_id,
                session_id,
            ),
            "principal_id": principal_id,
            "run_id": str(row["run_id"]),
            "session_id": session_id,
            "agent_execution_id": execution_id,
            "graph_name": str(row["graph_name"] or ""),
            "logical_call_id": logical_call_id,
            "attempt_number": _attempt_number(logical_call_id),
            "call_status": str(row["status"] or ""),
            "error_reason": str(row["error_reason"] or ""),
            "query_text": str(
                task_input.get("query_text") or ""
            ),
            "resolution": dict(runtime_resolution),
            "tool_results": tools_by_execution.get(
                execution_id,
                [],
            ),
            "response": (
                dict(structured)
                if structured is not None
                else None
            ),
        })
    records.sort(
        key=lambda item: (
            batch_ids.index(str(item["batch_id"])),
            str(item["case_id"]),
            int(item["attempt_number"]),
            str(item["logical_call_id"]),
        )
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as raw_output:
        with gzip.GzipFile(
            filename="",
            mode="wb",
            fileobj=raw_output,
            mtime=0,
        ) as compressed:
            for record in records:
                compressed.write(
                    json.dumps(
                        record,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ).encode("utf-8")
                    + b"\n"
                )
    digest = hashlib.sha256(
        output_path.read_bytes()
    ).hexdigest()
    manifest = {
        "schema_version": REPLAY_MANIFEST_SCHEMA_VERSION,
        "matrix_sha256": digest,
        "release_id": batches[0]["release_id"],
        "batch_ids": list(batch_ids),
        "record_count": len(records),
        "structured_response_count": sum(
            record["response"] is not None
            for record in records
        ),
        "major_catalog": {
            "fixture": _relative_path(major_catalog_path),
            "sha256": major_catalog_sha256,
            "catalog_version": (
                major_catalog.catalog_version
            ),
            "application_year": (
                major_catalog.application_year
            ),
            "major_count": len(
                major_catalog.major_names
            ),
        },
    }
    manifest_path = output_path.with_name(
        output_path.name.replace(
            ".jsonl.gz",
            ".manifest.json",
        )
    )
    manifest_path.write_text(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest


def load_replay_matrix(
    path: Path,
) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        records = [
            json.loads(line)
            for line in handle
            if line.strip()
        ]
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("replay record must be an object")
        if (
            record.get("schema_version")
            != REPLAY_SCHEMA_VERSION
        ):
            raise ValueError(
                "unsupported replay schema version"
            )
    return records


def _variant_record(
    base: Mapping[str, Any],
    *,
    variant_id: str,
) -> dict[str, Any]:
    record = copy.deepcopy(dict(base))
    base_call_id = str(base.get("logical_call_id") or "")
    record["source_logical_call_id"] = base_call_id
    record["variant_id"] = variant_id
    record["logical_call_id"] = (
        f"{base_call_id}:variant:{variant_id}"
    )
    return record


def _r11_record(
    records: Sequence[Mapping[str, Any]],
    case_id: str,
) -> Mapping[str, Any]:
    return next(
        item
        for item in records
        if str(item.get("batch_id") or "").endswith(
            "-r11"
        )
        and item.get("case_id") == case_id
        and isinstance(item.get("response"), Mapping)
    )


def _r12_record(
    records: Sequence[Mapping[str, Any]],
    case_id: str,
) -> Mapping[str, Any]:
    return next(
        item
        for item in records
        if item.get("batch_id") == V032_R12_BATCH_ID
        and item.get("case_id") == case_id
        and isinstance(item.get("response"), Mapping)
    )


def _variant_blocks(
    record: Mapping[str, Any],
) -> list[dict[str, Any]]:
    response = record.get("response")
    if not isinstance(response, Mapping):
        return []
    return [
        copy.deepcopy(dict(block))
        for block in response.get("blocks") or ()
        if isinstance(block, Mapping)
    ]


def _set_variant_blocks(
    record: dict[str, Any],
    blocks: Sequence[Mapping[str, Any]],
) -> None:
    response = record.get("response")
    if not isinstance(response, dict):
        raise ValueError("variant response must be an object")
    response["blocks"] = [
        dict(block) for block in blocks
    ]


def build_synthetic_variants(
    records: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """围绕身份、年份、标点与 limitation 自由度生成确定性变体。"""
    ri_009 = _r11_record(
        records,
        "ri-009-policy-personal-eligibility",
    )
    ri_004 = _r11_record(
        records,
        "ri-004-policy-general-rules-default-year",
    )
    ri_056 = _r11_record(
        records,
        "ri-056-policy-bju-computer-color-language",
    )
    ri_052 = _r11_record(
        records,
        "ri-052-policy-bju203-multi-requirement-summary",
    )
    ri_055 = _r11_record(
        records,
        "ri-055-policy-gz108-color-category-comparison",
    )
    identity = (
        "北京工业大学 203专业组"
        "（院校代码 112002700）"
    )
    variants: list[dict[str, Any]] = []

    omitted = _variant_record(
        ri_009,
        variant_id="identity_omitted",
    )
    _set_variant_blocks(
        omitted,
        [
            block
            for block in _variant_blocks(omitted)
            if str(block.get("text") or "").strip()
            != identity
        ],
    )
    variants.append(omitted)

    mid_sentence = _variant_record(
        ri_009,
        variant_id="identity_mid_summary_placeholder",
    )
    policy_blocks = [
        block
        for block in _variant_blocks(mid_sentence)
        if str(block.get("text") or "").strip()
        != identity
    ]
    _set_variant_blocks(
        mid_sentence,
        [
            {
                "kind": "SUMMARY",
                "text": (
                    "能否报考需结合您的个人条件判断，"
                    "但招生章程对 "
                    "[[fact:candidate.policy.identity]] "
                    "存在明确资格限制。"
                ),
            },
            *policy_blocks,
        ],
    )
    variants.append(mid_sentence)

    literal_prefix = _variant_record(
        ri_009,
        variant_id="identity_literal_prefix",
    )
    _set_variant_blocks(
        literal_prefix,
        [
            {
                "kind": "SUMMARY",
                "text": f"{identity}的资格限制如下。",
            },
            *policy_blocks,
        ],
    )
    variants.append(literal_prefix)

    duplicate_limitation = _variant_record(
        ri_009,
        variant_id="duplicate_boundary_limitation",
    )
    duplicate_limitation["response"][
        "limitations"
    ] = [
        _POLICY_CHARTER_SCOPE_LIMITATION,
        _POLICY_CHARTER_SCOPE_LIMITATION,
    ]
    variants.append(duplicate_limitation)

    year_removed = _variant_record(
        ri_004,
        variant_id="charter_year_removed",
    )
    year_blocks = _variant_blocks(year_removed)
    year_blocks[0]["text"] = str(
        year_blocks[0].get("text") or ""
    ).replace("2025年", "")
    _set_variant_blocks(year_removed, year_blocks)
    variants.append(year_removed)

    unbound_number = _variant_record(
        ri_004,
        variant_id="summary_unbound_number",
    )
    unbound_blocks = _variant_blocks(unbound_number)
    unbound_blocks[0]["text"] = (
        "北京工业大学2025年招生章程的录取比例约为33%。"
    )
    _set_variant_blocks(unbound_number, unbound_blocks)
    variants.append(unbound_number)

    punctuation = _variant_record(
        ri_056,
        variant_id="punctuation_spacing",
    )
    punctuation_blocks = _variant_blocks(punctuation)
    for block in punctuation_blocks:
        block["text"] = str(
            block.get("text") or ""
        ).replace("。", " 。")
    _set_variant_blocks(punctuation, punctuation_blocks)
    variants.append(punctuation)

    major_verb_phrase = _variant_record(
        ri_052,
        variant_id="major_list_verb_phrase",
    )
    verb_blocks = _variant_blocks(major_verb_phrase)
    for block in verb_blocks:
        text = str(block.get("text") or "")
        if "色盲、色弱" in text:
            block["text"] = (
                "色弱考生均限报专业包括："
                + text.split("：", 1)[-1]
            )
    _set_variant_blocks(major_verb_phrase, verb_blocks)
    variants.append(major_verb_phrase)

    short_predicate = _variant_record(
        ri_055,
        variant_id="color_category_short_predicate",
    )
    predicate_blocks = _variant_blocks(short_predicate)
    predicate_blocks[0]["text"] = (
        "广州大学 108专业组（院校代码 442001400）中，"
        "色盲、色盲色弱和单色识别不全者分别不能报的"
        "专业如下。"
    )
    _set_variant_blocks(short_predicate, predicate_blocks)
    variants.append(short_predicate)

    r12_ri_052 = _r12_record(
        records,
        "ri-052-policy-bju203-multi-requirement-summary",
    )
    catalog_outside_major = _variant_record(
        r12_ri_052,
        variant_id="catalog_outside_major",
    )
    outside_blocks = _variant_blocks(catalog_outside_major)
    outside_blocks.append(
        {
            "kind": "FACT",
            "text": "动画专业色盲考生限报。",
        }
    )
    _set_variant_blocks(
        catalog_outside_major,
        outside_blocks,
    )
    variants.append(catalog_outside_major)

    r12_ri_055 = _r12_record(
        records,
        "ri-055-policy-gz108-color-category-comparison",
    )
    explicit_list_extra = _variant_record(
        r12_ri_055,
        variant_id="explicit_list_extra_item",
    )
    extra_blocks = _variant_blocks(explicit_list_extra)
    extra_blocks[1]["text"] = (
        str(extra_blocks[1].get("text") or "").rstrip("。")
        + "、量子魔法。"
    )
    _set_variant_blocks(
        explicit_list_extra,
        extra_blocks,
    )
    variants.append(explicit_list_extra)

    catalog_unavailable = _variant_record(
        r12_ri_052,
        variant_id="catalog_unavailable",
    )
    catalog_unavailable[
        "replay_scenario"
    ] = "CATALOG_UNAVAILABLE"
    variants.append(catalog_unavailable)
    return variants


def _resolution_from_payload(
    payload: Mapping[str, Any],
) -> ReadonlyInquiryResolution:
    allowed = {
        item.name for item in fields(
            ReadonlyInquiryResolution
        )
    }
    values = {
        key: value
        for key, value in payload.items()
        if key in allowed
    }
    values["scope"] = dict(
        payload.get("scope") or {}
    )
    values["authorized_tools"] = tuple(
        payload.get("authorized_tools") or ()
    )
    clarification = payload.get("clarification")
    values["clarification"] = (
        dict(clarification)
        if isinstance(clarification, Mapping)
        else None
    )
    return ReadonlyInquiryResolution(**values)


def _bundle_from_payload(
    payload: Mapping[str, Any] | None,
) -> ReportFactBundle | None:
    if not isinstance(payload, Mapping):
        return None
    facts = tuple(
        ReportOverviewFact(
            fact_id=str(item.get("fact_id") or ""),
            text=str(item.get("text") or ""),
            evidence_ids=tuple(
                item.get("evidence_ids") or ()
            ),
            candidate_refs=tuple(
                item.get("candidate_refs") or ()
            ),
        )
        for item in payload.get("facts") or ()
        if isinstance(item, Mapping)
        and str(item.get("fact_id") or "")
    )
    citations = tuple(
        ReportExplanationCitationView(
            evidence_id=str(
                item.get("evidence_id") or ""
            ),
            evidence_type=str(
                item.get("evidence_type")
                or "DOCUMENT"
            ),
            label=str(item.get("label") or ""),
            source_uri=str(item.get("source_uri") or ""),
            section_path=str(
                item.get("section_path") or ""
            ),
            release_id=str(
                item.get("release_id") or ""
            ),
            content_sha256=str(
                item.get("content_sha256") or ""
            ),
            excerpt=str(item.get("excerpt") or ""),
            applicable_candidate_refs=tuple(
                item.get("applicable_candidate_refs")
                or ()
            ),
            applicable_candidate_labels=tuple(
                item.get("applicable_candidate_labels")
                or ()
            ),
        )
        for item in payload.get("citations") or ()
        if isinstance(item, Mapping)
        and str(item.get("evidence_id") or "")
    )
    return ReportFactBundle(
        facts=facts,
        citations=citations,
        forbidden_names=tuple(
            payload.get("forbidden_names") or ()
        ),
        candidate_major_names=tuple(
            payload.get("candidate_major_names") or ()
        ),
    )


def _merge_bundle_values(
    tool_results: Sequence[Mapping[str, Any]],
    *,
    include_result_kinds: frozenset[str],
) -> ReportFactBundle | None:
    merged: ReportFactBundle | None = None
    for item in tool_results:
        if item.get("result_kind") not in include_result_kinds:
            continue
        payload = item.get("payload")
        if not isinstance(payload, Mapping):
            continue
        bundle = _bundle_from_payload(payload.get("bundle"))
        if bundle is None:
            continue
        merged = (
            bundle
            if merged is None
            else merged.merged_with(bundle)
        )
    return merged


def _policy_tool_result(
    tool_results: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any] | None:
    return next(
        (
            item
            for item in tool_results
            if item.get("result_kind")
            == "policy_search_outcome"
        ),
        None,
    )


def _policy_limitations(
    policy_tool: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    if not isinstance(policy_tool, Mapping):
        return ()
    payload = policy_tool.get("payload")
    if not isinstance(payload, Mapping):
        return ()
    limitation = str(
        payload.get("limitation") or ""
    ).strip()
    return (limitation,) if limitation else ()


def _is_policy_response(
    record: Mapping[str, Any],
    policy_tool: Mapping[str, Any] | None,
) -> bool:
    if record.get("graph_name") == "policy_answer_agent":
        return True
    return (
        str(record.get("resolution", {}).get(
            "effective_mode"
        ) or "")
        == "MIXED_READONLY"
        and policy_tool is not None
    )


def _policy_render_context(
    record: Mapping[str, Any],
    policy_tool: Mapping[str, Any],
    *,
    major_catalog: MajorCatalogSnapshot,
) -> tuple[
    ReportFactBundle,
    PolicyAnswerRenderContext,
]:
    resolution = _resolution_from_payload(
        record.get("resolution") or {}
    )
    scope_kind = (
        str(resolution.policy_scope_kind or "")
        .strip()
        .upper()
    )
    query_text = str(record.get("query_text") or "")
    tool_results = tuple(
        item
        for item in record.get("tool_results") or ()
        if isinstance(item, Mapping)
    )
    policy_payload = policy_tool.get("payload")
    if not isinstance(policy_payload, Mapping):
        raise ValueError("policy tool result missing payload")
    policy_bundle = _bundle_from_payload(
        policy_payload.get("bundle")
    )
    if policy_bundle is None:
        raise ValueError("policy tool result missing bundle")

    required_policy_fact_ids: tuple[str, ...] = ()
    if record.get("graph_name") == "policy_answer_agent":
        full_bundle = (
            _policy_answer_bundle_with_candidate_identity(
                policy_bundle,
                resolution=resolution,
                school_name=(
                    resolution.resolved_university_name
                ),
            )
        )
        model_bundle = (
            _policy_model_fact_bundle(
                full_bundle,
                query_text=query_text,
                policy_scope_kind=scope_kind,
            )
            or full_bundle
        )
        if scope_kind == "SCHOOL_WIDE_ENUMERATION":
            required_policy_fact_ids = tuple(
                fact.fact_id
                for fact in full_bundle.facts
                if fact.fact_id.startswith(
                    "policy.evidence."
                )
            )
    else:
        merged = _merge_bundle_values(
            tool_results,
            include_result_kinds=frozenset({
                "report_fact_bundle",
                "policy_search_outcome",
            }),
        )
        policy_only = (
            _policy_evidence_only_fact_bundle(merged)
            if merged is not None
            else None
        )
        if policy_only is None or not policy_only.facts:
            raise ValueError(
                "mixed policy replay bundle missing"
            )
        model_bundle = (
            _policy_model_fact_bundle(
                policy_only,
                query_text=query_text,
                policy_scope_kind=scope_kind,
            )
            or policy_only
        )

    call_id = str(record.get("logical_call_id") or "")
    context = PolicyAnswerRenderContext(
        result_version=_stable_uuid(
            "result",
            call_id,
        ),
        parent_result_version=_stable_uuid(
            "parent",
            call_id,
        ),
        question_text=query_text,
        policy_scope_kind=scope_kind,
        required_policy_fact_ids=(
            required_policy_fact_ids
        ),
        allow_fact_only_policy_answer=True,
        extra_limitations=_policy_limitations(
            policy_tool
        ),
        remove_classification_labels=True,
        major_catalog=major_catalog,
    )
    return model_bundle, context


def _render_with_policy_repairs(
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle,
    context: PolicyAnswerRenderContext,
) -> dict[str, Any]:
    return DEFAULT_POLICY_ANSWER_PRESENTER.present_recorded(
        draft=draft,
        fact_bundle=fact_bundle,
        context=context,
    )


def _identity_text(
    fact_bundle: ReportFactBundle | None,
) -> str:
    if fact_bundle is None:
        return ""
    fact = fact_bundle.fact_map.get(
        "candidate.policy.identity"
    )
    return (
        str(fact.text or "").strip()
        if fact is not None
        else ""
    )


def _presentation_failures(
    payload: Mapping[str, Any],
    *,
    policy_mode: bool,
    fact_bundle: ReportFactBundle | None,
) -> list[str]:
    answer = str(payload.get("answer") or "")
    failures: list[str] = []
    if "[[" in answer or "]]" in answer:
        failures.append("TEMPLATE_MARKER_VISIBLE")
    if _PUNCTUATION_SPACE_PATTERN.search(answer):
        failures.append("SPACE_BEFORE_CJK_PUNCTUATION")
    lines = [
        line.strip()
        for line in answer.splitlines()
        if line.strip()
    ]
    if len(lines) != len(dict.fromkeys(lines)):
        failures.append("DUPLICATE_VISIBLE_LINE")
    if "策略分档：策略分档：" in answer:
        failures.append("DUPLICATE_TIER_PREFIX")
    if policy_mode:
        if _INTERNAL_POLICY_LABEL_PATTERN.search(answer):
            failures.append("INTERNAL_POLICY_LABEL_VISIBLE")
        if "依据：" in answer:
            failures.append("BARE_BASIS_LABEL_VISIBLE")
        identity = _identity_text(fact_bundle)
        if identity and (
            not lines
            or lines[0] != identity
        ):
            failures.append("POLICY_IDENTITY_NOT_FIRST_LINE")
    return failures


def _catalog_unavailable_evidence(
    record: Mapping[str, Any],
    *,
    resolution: ReadonlyInquiryResolution,
) -> tuple[EvidenceRef, ...]:
    tool_results = tuple(
        item
        for item in record.get("tool_results") or ()
        if isinstance(item, Mapping)
    )
    policy_tool = _policy_tool_result(tool_results)
    if policy_tool is None:
        return ()
    payload = policy_tool.get("payload")
    if not isinstance(payload, Mapping):
        return ()
    bundle = _bundle_from_payload(payload.get("bundle"))
    if bundle is None:
        return ()
    scope = dict(resolution.scope)
    fetched = datetime(
        2025,
        1,
        1,
        tzinfo=timezone.utc,
    )
    school_id = (
        str(resolution.resolved_school_id or "").strip()
        or None
    )
    school_name = str(
        resolution.resolved_university_name or ""
    ).strip()
    refs: list[EvidenceRef] = []
    for citation in bundle.citations:
        excerpt = citation.excerpt or citation.label
        excerpt_sha256 = (
            citation.content_sha256
            or hashlib.sha256(
                excerpt.encode("utf-8")
            ).hexdigest()
        )
        document = DocumentEvidence(
            doc_id=f"replay-doc-{citation.evidence_id}",
            chunk_id=f"replay-chunk-{citation.evidence_id}",
            title=citation.label or "招生章程",
            document_type="charter",
            issuer=school_name or "招生院校",
            issuer_type="university",
            issuer_id=(
                f"school-{school_id}"
                if school_id
                else "replay-issuer"
            ),
            school_id=school_id,
            source_uri=(
                citation.source_uri
                or "https://example.invalid/charter"
            ),
            fetched_at=fetched,
            applicability=DocumentApplicability(
                regions=(
                    str(scope.get("province") or "湖南"),
                ),
                categories=(
                    str(scope.get("category") or "物理类"),
                ),
                batches=(
                    str(scope.get("batch") or "不限"),
                ),
                valid_from=date(2025, 1, 1),
                valid_to=date(2025, 12, 31),
            ),
            section_path=citation.section_path,
            excerpt_sha256=excerpt_sha256,
            char_start=0,
            char_end=len(excerpt),
            excerpt=excerpt,
            release_id=(
                citation.release_id
                or _resolution_release_id(record)
            ),
            document_content_sha256=excerpt_sha256,
            raw_storage_uri="",
            chunk_set_version="replay-fixture-v1",
        )
        refs.append(
            EvidenceRef(
                evidence_id=citation.evidence_id,
                evidence_type=(
                    citation.evidence_type or "DOCUMENT"
                ),
                release_id=(
                    citation.release_id
                    or _resolution_release_id(record)
                ),
                content_sha256=excerpt_sha256,
                created_at=fetched,
                producer_version="policy-retrieval-v1",
                document=document,
            )
        )
    return tuple(refs)


def _resolution_release_id(
    record: Mapping[str, Any],
) -> str:
    for tool in record.get("tool_results") or ():
        if not isinstance(tool, Mapping):
            continue
        payload = tool.get("payload")
        if not isinstance(payload, Mapping):
            continue
        bundle = payload.get("bundle")
        if not isinstance(bundle, Mapping):
            continue
        for citation in bundle.get("citations") or ():
            if not isinstance(citation, Mapping):
                continue
            release_id = str(
                citation.get("release_id") or ""
            ).strip()
            if release_id:
                return release_id
    return ""


def _replay_catalog_unavailable(
    record: Mapping[str, Any],
) -> dict[str, Any]:
    call_id = str(record.get("logical_call_id") or "")
    tool_results = tuple(
        item
        for item in record.get("tool_results") or ()
        if isinstance(item, Mapping)
    )
    policy_tool = _policy_tool_result(tool_results)
    common = {
        "logical_call_id": call_id,
        "batch_id": record.get("batch_id"),
        "case_id": record.get("case_id"),
        "variant_id": str(
            record.get("variant_id") or ""
        ),
        "replay_mode": "POLICY",
    }
    resolution = _resolution_from_payload(
        record.get("resolution") or {}
    )
    evidence = _catalog_unavailable_evidence(
        record,
        resolution=resolution,
    )
    release_id = _resolution_release_id(record)

    class Retriever:
        async def retrieve(self, query):
            return PolicyRetrievalResult(
                status="FOUND",
                release_id=release_id,
                evidence=evidence,
                diagnostics=PolicyRetrievalDiagnostics(),
            )

    class Model:
        def __init__(self):
            self.answer_called = False

        async def plan(self, request):
            raise AssertionError(
                "policy answer must not call planner"
            )

        async def answer(self, request):
            self.answer_called = True
            raise AssertionError(
                "catalog unavailable must not call model"
            )

    model = Model()
    outcome = asyncio.run(
        PolicyAnswerAgent(
            model,
            policy_retriever=Retriever(),
            major_catalog=StaticMajorCatalog(()),
            policy_answer_presenter=(
                DEFAULT_POLICY_ANSWER_PRESENTER
            ),
        ).answer(
            result_version=_stable_uuid(
                "result",
                call_id,
            ),
            run_id=_stable_uuid("run", call_id),
            principal_id=str(
                record.get("principal_id") or ""
            ),
            session_id=_stable_uuid(
                "session",
                call_id,
            ),
            release_id=release_id,
            query_text=str(
                record.get("query_text") or ""
            ),
            resolution=resolution,
            school_name=(
                resolution.resolved_university_name
            ),
            applicable_as_of=date(2025, 6, 1),
        )
    )
    payload = outcome.payload
    accepted = (
        not model.answer_called
        and payload.get("status") == "ANSWERED"
        and payload.get("answer_mode")
        == "DETERMINISTIC_FALLBACK"
        and payload.get("degradation_reason")
        == "MAJOR_CATALOG_UNAVAILABLE"
        and bool(str(payload.get("answer") or "").strip())
    )
    return {
        **common,
        "outcome": (
            "ACCEPTED" if accepted else "UNEXPECTED_ERROR"
        ),
        "failure_reason": (
            ""
            if accepted
            else "CATALOG_UNAVAILABLE_FALLBACK_MISMATCH"
        ),
        "invariant_failures": [],
    }


def _replay_record(
    record: Mapping[str, Any],
    *,
    major_catalog_snapshot: MajorCatalogSnapshot | None,
) -> dict[str, Any]:
    if (
        record.get("replay_scenario")
        == "CATALOG_UNAVAILABLE"
    ):
        return _replay_catalog_unavailable(record)
    call_id = str(record.get("logical_call_id") or "")
    tool_results = tuple(
        item
        for item in record.get("tool_results") or ()
        if isinstance(item, Mapping)
    )
    policy_tool = _policy_tool_result(tool_results)
    policy_mode = _is_policy_response(
        record,
        policy_tool,
    )
    common = {
        "logical_call_id": call_id,
        "batch_id": record.get("batch_id"),
        "case_id": record.get("case_id"),
        "variant_id": str(
            record.get("variant_id") or ""
        ),
        "replay_mode": (
            "POLICY" if policy_mode else "REPORT"
        ),
    }
    response = record.get("response")
    if not isinstance(response, Mapping):
        return {
            **common,
            "outcome": "NO_STRUCTURED_RESPONSE",
            "failure_reason": str(
                record.get("error_reason") or ""
            ),
            "invariant_failures": [],
        }

    try:
        draft = _parse_answer_payload(dict(response))
        if policy_mode:
            if policy_tool is None:
                return {
                    **common,
                    "outcome": "SKIPPED_UNSUPPORTED",
                    "failure_reason": (
                        "POLICY_BUNDLE_MISSING"
                    ),
                    "invariant_failures": [],
                }
            if major_catalog_snapshot is None:
                return {
                    **common,
                    "outcome": "REJECTED_SAFE",
                    "failure_reason": (
                        "MAJOR_CATALOG_UNAVAILABLE"
                    ),
                    "invariant_failures": [],
                }
            fact_bundle, render_context = (
                _policy_render_context(
                    record,
                    policy_tool,
                    major_catalog=(
                        major_catalog_snapshot
                    ),
                )
            )
            payload = _render_with_policy_repairs(
                draft,
                fact_bundle,
                render_context,
            )
        else:
            fact_bundle = _merge_bundle_values(
                tool_results,
                include_result_kinds=frozenset({
                    "report_fact_bundle",
                }),
            )
            prepared = (
                _without_candidate_eligibility_policy_blocks(
                    draft,
                    fact_bundle,
                )
                if policy_tool is not None
                else draft
            )
            payload = _render_model_answer(
                draft=prepared,
                fact_bundle=fact_bundle,
                result_version=_stable_uuid(
                    "result",
                    call_id,
                ),
                parent_result_version=_stable_uuid(
                    "parent",
                    call_id,
                ),
                question_text=str(
                    record.get("query_text") or ""
                ),
                require_policy_evidence=False,
                allow_fact_only_policy_answer=False,
            )
    except ReportExplainUnavailable as exc:
        return {
            **common,
            "outcome": "REJECTED_SAFE",
            "failure_reason": exc.reason,
            "invariant_failures": [],
        }
    except ReportExplainRejected as exc:
        return {
            **common,
            "outcome": "REJECTED_SAFE",
            "failure_reason": exc.reason,
            "invariant_failures": [],
        }
    except (ValueError, TypeError) as exc:
        return {
            **common,
            "outcome": "UNEXPECTED_ERROR",
            "failure_reason": type(exc).__name__,
            "invariant_failures": [],
        }

    invariant_failures = _presentation_failures(
        payload,
        policy_mode=policy_mode,
        fact_bundle=fact_bundle,
    )
    outcome = (
        "ACCEPTED"
        if not invariant_failures
        else "INVARIANT_FAILED"
    )
    return {
        **common,
        "outcome": outcome,
        "failure_reason": "",
        "invariant_failures": invariant_failures,
    }


def replay_records(
    records: Sequence[Mapping[str, Any]],
    *,
    major_catalog: MajorCatalog | None = None,
) -> dict[str, Any]:
    catalog = major_catalog or StaticMajorCatalog((
        load_major_catalog_fixture(),
    ))
    snapshots: dict[
        int,
        MajorCatalogSnapshot | None,
    ] = {}
    results: list[dict[str, Any]] = []
    for record in records:
        resolution = record.get("resolution")
        scope = (
            resolution.get("scope")
            if isinstance(resolution, Mapping)
            and isinstance(
                resolution.get("scope"),
                Mapping,
            )
            else {}
        )
        year = int(
            scope.get("application_year") or 2025
        )
        if year not in snapshots:
            try:
                snapshots[year] = asyncio.run(
                    catalog.snapshot(year)
                )
            except (
                MajorCatalogUnavailable,
                TypeError,
                ValueError,
            ):
                snapshots[year] = None
        results.append(
            _replay_record(
                record,
                major_catalog_snapshot=snapshots[year],
            )
        )
    outcomes = Counter(
        str(item["outcome"]) for item in results
    )
    batch_counts = Counter(
        str(item["batch_id"]) for item in results
    )
    unexpected = [
        item
        for item in results
        if item["outcome"] in {
            "UNEXPECTED_ERROR",
            "INVARIANT_FAILED",
        }
    ]
    return {
        "schema_version": (
            "readonly-inquiry-response-replay-summary-v1"
        ),
        "record_count": len(results),
        "outcomes": dict(sorted(outcomes.items())),
        "batch_counts": dict(sorted(batch_counts.items())),
        "unexpected": unexpected,
        "results": results,
    }


def parse_args(argv: Sequence[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "导出或离线回放受控只读查询 r1～r12 "
            "原始模型回答；不调用模型。"
        )
    )
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )
    export = subparsers.add_parser("export")
    export.add_argument("--dsn", required=True)
    export.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
    )
    export.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_MATRIX,
    )
    export.add_argument(
        "--batch-id",
        action="append",
        dest="batch_ids",
    )
    export.add_argument(
        "--major-catalog",
        type=Path,
        default=DEFAULT_MAJOR_CATALOG,
    )

    export_catalog = subparsers.add_parser(
        "export-catalog"
    )
    export_catalog.add_argument("--dsn", required=True)
    export_catalog.add_argument(
        "--application-year",
        type=int,
        default=2025,
    )
    export_catalog.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_MAJOR_CATALOG,
    )

    replay = subparsers.add_parser("replay")
    replay.add_argument(
        "--matrix",
        type=Path,
        default=DEFAULT_MATRIX,
    )
    replay.add_argument(
        "--summary-output",
        type=Path,
    )
    replay.add_argument(
        "--include-synthetic",
        action="store_true",
    )
    replay.add_argument(
        "--major-catalog",
        type=Path,
        default=DEFAULT_MAJOR_CATALOG,
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "export":
        manifest = export_replay_matrix(
            dsn=args.dsn,
            dataset_path=args.dataset,
            output_path=args.output,
            batch_ids=tuple(
                args.batch_ids or V032_BATCH_IDS
            ),
            major_catalog_path=args.major_catalog,
        )
        print(
            json.dumps(
                manifest,
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    if args.command == "export-catalog":
        exported = export_major_catalog_fixture(
            dsn=args.dsn,
            application_year=args.application_year,
            output_path=args.output,
        )
        print(
            json.dumps(
                exported,
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    records = load_replay_matrix(args.matrix)
    if args.include_synthetic:
        records = [
            *records,
            *build_synthetic_variants(records),
        ]
    summary = replay_records(
        records,
        major_catalog=StaticMajorCatalog((
            load_major_catalog_fixture(
                args.major_catalog
            ),
        )),
    )
    rendered = json.dumps(
        summary,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    if args.summary_output is not None:
        args.summary_output.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        args.summary_output.write_text(
            rendered + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {
                "record_count": summary["record_count"],
                "outcomes": summary["outcomes"],
                "unexpected_count": len(
                    summary["unexpected"]
                ),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 1 if summary["unexpected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
