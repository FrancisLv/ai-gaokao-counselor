"""Run release-bound rule extraction through svc-llm-gateway.

The command creates an internal data-publishing principal/run so it never
forges a user run. Output remains in review tables and cannot affect users
until a named reviewer publishes the resulting RuleVersions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import grpc
import psycopg
from google.protobuf.json_format import MessageToDict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from api.common.v1 import common_pb2
from api.llmgw.v1 import llmgw_pb2, llmgw_pb2_grpc
sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_rule_extraction_candidates import (
    profile_field_catalog_text,
    validate_candidate,
)
from charter_rule_requirements import (
    CONTROLLED_REQUIREMENT_SCHEMA_KEYS,
    controlled_requirement_profile_fields,
)
from charter_rule_extraction_concurrency import validate_batch_concurrency
from charter_clause_context_contract import (
    CLAUSE_CONTEXT_PROMPT_VERSION,
)


PRINCIPAL = "rule-extract-service"
PROMPT_KEY = "m8_rule_extract"
PROMPT_VERSION = "v9"
SCHEMA_KEY = "m8_rule_extract_v1"
SCHEMA_VERSION = "v7"
DOCUMENT_TYPES = ("charter", "policy", "physical_exam", "university_notice")
DEFAULT_RULE_EXTRACT_MAX_TOKENS = 8192
_PROMPTS_WITH_PLAN_CONTEXT = frozenset(
    {"", "v1", "v2", "v3", "v4", "v5"}
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--gateway", default="127.0.0.1:9001")
    parser.add_argument(
        "--config-release-id",
        required=True,
        help="已发布且包含 rule_extract route/prompt/schema 的 release",
    )
    parser.add_argument("--target-release-id", required=True)
    parser.add_argument("--created-by", required=True)
    parser.add_argument("--model-id", default="deepseek-flash")
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="0 表示抽取全部材料；正数仅用于联调，不能据此签署 FULL 覆盖",
    )
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def load_chunks(dsn: str, release_id: str, limit: int) -> list[dict[str, Any]]:
    limit_sql = "LIMIT %s" if limit > 0 else ""
    parameters = [release_id, list(DOCUMENT_TYPES)]
    if limit > 0:
        parameters.append(limit)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        rows = conn.execute(
            f"""
            SELECT
                c.id AS chunk_id,
                c.doc_id,
                c.section_path,
                c.text,
                c.text_sha256,
                d.title,
                d.issuer,
                d.school_id,
                d.document_type,
                scope.application_year
            FROM release_policy_doc mapped
            JOIN policy_doc d ON d.id = mapped.doc_id
            JOIN policy_chunk c
              ON c.doc_id = mapped.doc_id
             AND c.chunk_set_version = mapped.chunk_set_version
            JOIN LATERAL (
                SELECT application_year
                FROM release_scope
                WHERE release_id = mapped.release_id
                ORDER BY application_year DESC
                LIMIT 1
            ) scope ON TRUE
            WHERE mapped.release_id = %s
              AND d.document_type = ANY(%s)
              AND c.text IS NOT NULL
              AND btrim(c.text) <> ''
              AND c.text_sha256 IS NOT NULL
            ORDER BY c.doc_id, c.id
            {limit_sql}
            """,
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def load_profile_fields(
    dsn: str,
    release_id: str,
) -> dict[str, dict[str, Any]]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        rows = conn.execute(
            """
            SELECT field_key, value_type, allowed_values
            FROM eligibility_profile_field
            WHERE release_id = %s
            ORDER BY field_key
            """,
            (release_id,),
        ).fetchall()
    return {
        row["field_key"]: {
            "value_type": row["value_type"],
            "allowed_values": row["allowed_values"],
        }
        for row in rows
    }


def source_snapshot_sha256(rows: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(str(row["doc_id"]).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row["chunk_id"]).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row["text_sha256"]).encode("ascii"))
        digest.update(b"\0")
        digest.update(str(row.get("section_path") or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row.get("context_text") or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(row["text"]).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def create_batch(
    dsn: str,
    *,
    config_release_id: str,
    target_release_id: str = "",
    snapshot_sha256: str,
    model_id: str,
    created_by: str,
    prompt_key: str = PROMPT_KEY,
    prompt_version: str = PROMPT_VERSION,
    schema_key: str = SCHEMA_KEY,
    schema_version: str = SCHEMA_VERSION,
    rollout_policy_version: str = "",
    rollout_role: str = "CONTROL",
    shadow_of_batch_id: str = "",
    batch_concurrency: int = 1,
) -> tuple[str, str, str]:
    resolved_batch_concurrency = validate_batch_concurrency(
        batch_concurrency
    )
    session_id = str(uuid4())
    run_id = str(uuid4())
    with psycopg.connect(dsn, autocommit=False) as conn:
        if target_release_id:
            target_release = conn.execute(
                "SELECT status FROM release WHERE release_id = %s",
                (target_release_id,),
            ).fetchone()
            if target_release is None:
                raise SystemExit("target release 不存在")
        config_release = conn.execute(
            "SELECT status FROM release WHERE release_id = %s",
            (config_release_id,),
        ).fetchone()
        if config_release is None or config_release[0] != "PUBLISHED":
            raise SystemExit("config release 必须已发布")
        batch_id = str(
            conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    source_snapshot_sha256, status,
                    prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by, rollout_policy_version,
                    rollout_role, shadow_of_batch_id, batch_concurrency
                ) VALUES (
                    %s, 'EXTRACTING', %s, %s, %s, %s, %s, %s,
                    NULLIF(%s, ''), %s, NULLIF(%s, '')::uuid, %s
                )
                RETURNING batch_id
                """,
                (
                    snapshot_sha256,
                    prompt_key,
                    prompt_version,
                    schema_key,
                    schema_version,
                    model_id,
                    created_by,
                    rollout_policy_version,
                    rollout_role,
                    shadow_of_batch_id,
                    resolved_batch_concurrency,
                ),
            ).fetchone()[0]
        )
        conn.execute(
            """
            INSERT INTO chat_session (
                id, user_id, principal_id, status, current_node,
                created_at, updated_at
            ) VALUES (%s, %s, %s, 'active', 'RULE_EXTRACTING', NOW(), NOW())
            """,
            (session_id, PRINCIPAL, PRINCIPAL),
        )
        conn.execute(
            """
            INSERT INTO run (
                run_id, session_id, principal_id, task_kind, task_input,
                state, stage, release_id, active_execution_started_at
            ) VALUES (
                %s, %s, %s, 'POLICY_QA', %s,
                'RUNNING', 'RULE_EXTRACTING', %s, NOW()
            )
            """,
            (
                run_id,
                session_id,
                PRINCIPAL,
                Jsonb({
                    "kind": "RULE_EXTRACT",
                    "batch_id": batch_id,
                    **(
                        {"target_release_id": target_release_id}
                        if target_release_id
                        else {}
                    ),
                }),
                config_release_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO llm_budget_scope (
                principal_id, session_id, token_limit, cost_limit_micro_usd
            ) VALUES (%s, %s, 5000000, 50000000)
            """,
            (PRINCIPAL, session_id),
        )
        conn.commit()
    return batch_id, session_id, run_id


def extract_clause(
    stub,
    *,
    batch_id: str,
    config_release_id: str,
    session_id: str,
    run_id: str,
    chunk: dict[str, Any],
    profile_fields: dict[str, Any] | None = None,
    candidate_plan_text: str = "",
    extraction_skill: str = "",
) -> dict[str, Any]:
    request = llmgw_pb2.ChatRequest(
        trace=common_pb2.Trace(
            trace_id=f"rule-extract:{batch_id}",
            session_id=session_id,
            node="rule_extract",
        ),
        role="rule_extract",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content="抽取这段官方招生材料中的资格要求。",
            ),
        ),
        temperature=0,
        max_tokens=8192,
        # Route timeout is release-owned; zero lets llm-gateway apply the
        # configured timeout without the worker drifting from an older route.
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=f"rule-extract:{batch_id}:{chunk['chunk_id']}",
        prompt_template_key=PROMPT_KEY,
        prompt_template_version=PROMPT_VERSION,
        response_schema_key=SCHEMA_KEY,
        response_schema_version=SCHEMA_VERSION,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables={
            "school_name": str(chunk.get("issuer") or ""),
            "application_year": str(chunk.get("application_year") or ""),
            "document_type": str(chunk.get("document_type") or ""),
            "section_path": str(chunk.get("section_path") or ""),
            "context_text": str(chunk.get("context_text") or ""),
            "extraction_skill": str(extraction_skill or ""),
            "source_text": str(chunk["text"]),
            "profile_fields": profile_field_catalog_text(
                profile_fields or {}
            ),
            "candidate_plan": candidate_plan_text,
        },
    )
    response = stub.Chat(
        request,
        metadata=(("x-principal-id", PRINCIPAL),),
    )
    if not response.HasField("structured_output"):
        raise ValueError("rule_extract returned no structured output")
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def extract_source_units(
    stub,
    *,
    batch_id: str,
    config_release_id: str,
    session_id: str,
    run_id: str,
    request,
) -> dict[str, Any]:
    units = [
        {
            "unit_id": unit.unit_id,
            "rule_group_id": unit.rule_group_id,
            "section_path": unit.section_path,
            "unit_type": unit.unit_type,
            "text": unit.text,
            "text_sha256": unit.text_sha256,
            "context_text": unit.context_text,
        }
        for unit in request.units
    ]
    try:
        units_json = json.dumps(
            units,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as error:
        raise ValueError("rule_extract_units request is not JSON serializable") from error
    clause_contexts_json = ""
    clause_contexts = tuple(
        getattr(request, "clause_contexts", ()) or ()
    )
    requested_unit_ids = {
        unit.unit_id for unit in request.units
    }
    if (
        clause_contexts
        or request.prompt_version == CLAUSE_CONTEXT_PROMPT_VERSION
    ):
        def serialize_context(context):
            payload = {
                "context_id": context.context_id,
                "grouping_version": context.grouping_version,
                "grouping_basis": context.grouping_basis,
                "section_path": context.section_path,
                "start": context.start,
                "end": context.end,
                "text": context.text,
                "text_sha256": context.text_sha256,
                "lead_unit_id": context.lead_unit_id,
                "members": [
                    {
                        "unit_id": member.unit_id,
                        "start": member.start,
                        "end": member.end,
                        "relative_start": member.relative_start,
                        "relative_end": member.relative_end,
                        "unit_type": member.unit_type,
                        "unit_role": member.unit_role,
                        "state": member.state,
                        "requested": (
                            member.unit_id in requested_unit_ids
                            and member.state == "OPEN"
                        ),
                        "text": member.text,
                        "text_sha256": member.text_sha256,
                    }
                    for member in context.members
                ],
            }
            fallback_reason = str(
                getattr(context, "fallback_reason", "") or ""
            )
            if fallback_reason:
                payload.update(
                    {
                        "split_index": context.split_index,
                        "split_count": context.split_count,
                        "fallback_reason": fallback_reason,
                        "original_context_length": (
                            context.original_context_length
                        ),
                        "original_context_text_sha256": (
                            context.original_context_text_sha256
                        ),
                        "parent_member_ids": list(
                            context.parent_member_ids
                        ),
                        "owned_member_ids": list(
                            context.owned_member_ids
                        ),
                    }
                )
            return payload

        serialized_contexts = [
            serialize_context(context)
            for context in clause_contexts
        ]
        try:
            clause_contexts_json = json.dumps(
                serialized_contexts,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        except (TypeError, ValueError) as error:
            raise ValueError(
                "rule_extract_units clause_contexts are not JSON serializable"
            ) from error
    prompt_variables = {
        "school_name": str(request.school_name),
        "application_year": str(request.application_year),
        "extraction_skill": str(request.extraction_skill or ""),
        "profile_fields": profile_field_catalog_text(
            controlled_requirement_profile_fields(
                dict(request.profile_fields)
            )
            if request.schema_key in CONTROLLED_REQUIREMENT_SCHEMA_KEYS
            else dict(request.profile_fields)
        ),
        "units_json": units_json,
        "feedback_context": str(
            getattr(request, "feedback_context", "") or ""
        ),
        "validation_feedback": str(
            getattr(request, "validation_feedback", "") or ""
        ),
    }
    if clause_contexts_json:
        prompt_variables["clause_contexts_json"] = clause_contexts_json
    if request.prompt_version in _PROMPTS_WITH_PLAN_CONTEXT:
        # v6 之前的 Prompt 仍包含该占位符；新训练/抽取阶段不再提供计划，
        # 因而只传空值保持历史批次可恢复。
        prompt_variables["candidate_plan"] = request.candidate_plan_text
    max_tokens = int(
        getattr(request, "max_tokens", 0)
        or DEFAULT_RULE_EXTRACT_MAX_TOKENS
    )
    chat_request = llmgw_pb2.ChatRequest(
        trace=common_pb2.Trace(
            trace_id=f"rule-extract-units:{batch_id}",
            session_id=session_id,
            node="rule_extract",
        ),
        role="rule_extract",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content="逐来源单元抽取招生资格规则。",
            ),
        ),
        temperature=0,
        max_tokens=max_tokens,
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=(
            f"rule-extract-units:{batch_id}:"
            f"{request.request_id}:{request.attempt_index}"
        ),
        prompt_template_key=request.prompt_key,
        prompt_template_version=request.prompt_version,
        response_schema_key=request.schema_key,
        response_schema_version=request.schema_version,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables=prompt_variables,
    )
    response = stub.Chat(
        chat_request,
        metadata=(("x-principal-id", PRINCIPAL),),
    )
    finish_reason = str(response.finish_reason or "").strip().lower()
    if finish_reason in {
        "length",
        "max_tokens",
        "max_output_tokens",
    }:
        usage = getattr(response, "usage", None)
        output_tokens = int(
            getattr(usage, "output_tokens", 0) or 0
        )
        raise ValueError(
            "RULE_MODEL_OUTPUT_TRUNCATED: "
            f"finish_reason={finish_reason}; "
            f"output_tokens={output_tokens}; "
            f"max_output_tokens={max_tokens}"
        )
    if not response.HasField("structured_output"):
        raise ValueError("rule_extract_units returned no structured output")
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def prefilter_source_units(
    stub,
    *,
    batch_id: str,
    config_release_id: str,
    session_id: str,
    run_id: str,
    request,
) -> dict[str, Any]:
    clause_contexts = tuple(
        getattr(request, "clause_contexts", ()) or ()
    )
    prompt_variables = {
        "school_name": str(request.school_name),
        "application_year": str(request.application_year),
    }
    if clause_contexts:
        serialized_contexts = [
            {
                "context_id": context.context_id,
                "grouping_version": context.grouping_version,
                "section_path": context.section_path,
                "start": context.start,
                "end": context.end,
                "text": context.text,
                "text_sha256": context.text_sha256,
                "members": [
                    {
                        "unit_id": member.unit_id,
                        "state": member.state,
                        "start": member.start,
                        "end": member.end,
                        "relative_start": member.relative_start,
                        "relative_end": member.relative_end,
                        "unit_type": member.unit_type,
                        "unit_role": member.unit_role,
                        "text": member.text,
                        "text_sha256": member.text_sha256,
                        "blocking_cue_kinds": list(
                            getattr(
                                member,
                                "blocking_cue_kinds",
                                (),
                            )
                            or ()
                        ),
                    }
                    for member in context.members
                ],
            }
            for context in clause_contexts
        ]
        prompt_variables["clause_contexts_json"] = json.dumps(
            serialized_contexts,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        message_content = (
            "只判断完整条款上下文是否需要主模型抽取资格规则。"
        )
    else:
        units = [
            {
                "unit_id": unit.unit_id,
                "rule_group_id": unit.rule_group_id,
                "section_path": unit.section_path,
                "unit_type": unit.unit_type,
                "unit_role": unit.unit_role,
                "text": unit.text,
                "text_sha256": unit.text_sha256,
                "context_text": str(
                    getattr(unit, "context_text", "") or ""
                ),
            }
            for unit in request.units
        ]
        prompt_variables["units_json"] = json.dumps(
            units,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        message_content = "只判断来源单元是否需要主模型抽取资格规则。"
    chat_request = llmgw_pb2.ChatRequest(
        trace=common_pb2.Trace(
            trace_id=f"rule-prefilter-units:{batch_id}",
            session_id=session_id,
            node="rule_prefilter",
        ),
        role="rule_prefilter",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content=message_content,
            ),
        ),
        temperature=0,
        max_tokens=2048,
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=(
            f"rule-prefilter-units:{batch_id}:"
            f"{request.request_id}:{request.attempt_index}"
        ),
        prompt_template_key=request.prompt_key,
        prompt_template_version=request.prompt_version,
        response_schema_key=request.schema_key,
        response_schema_version=request.schema_version,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables=prompt_variables,
    )
    response = stub.Chat(
        chat_request,
        metadata=(("x-principal-id", PRINCIPAL),),
    )
    if response.finish_reason == "length":
        raise ValueError("RULE_PREFILTER_OUTPUT_TRUNCATED")
    if not response.HasField("structured_output"):
        raise ValueError(
            "rule_prefilter_units returned no structured output"
        )
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def candidate_rows(
    chunk: dict[str, Any],
    output: dict[str, Any],
    profile_fields: dict[str, Any] | None = None,
    plan_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    classification = str(output.get("clause_classification") or "")
    rules = output.get("rules")
    if not isinstance(rules, list):
        raise ValueError("rule_extract rules must be an array")
    if classification != "HARD_REQUIREMENT":
        rules = []
    if not rules:
        compile_reason = str(output.get("review_note") or "")
        if classification == "HARD_REQUIREMENT":
            classification = "UNSUPPORTED"
            compile_reason = (
                "HARD_REQUIREMENT_UNMAPPED: "
                + compile_reason
            )[:2000]
        return [
            validate_candidate(
                {
                    "doc_id": chunk["doc_id"],
                    "chunk_id": chunk["chunk_id"],
                    "source_section": chunk.get("section_path") or "",
                    "source_text": chunk["text"],
                    "clause_classification": classification,
                    "normalized_rule": None,
                    "compile_status": "NEEDS_REVIEW",
                    "compile_reason": compile_reason,
                    "requires_manual_review": (
                        classification == "UNSUPPORTED"
                        and compile_reason.startswith(
                            "HARD_REQUIREMENT_UNMAPPED"
                        )
                    ),
                },
                profile_fields=profile_fields,
                plan_rows=plan_rows,
            )
        ]
    rows = []
    for rule in rules:
        normalized_rule = json.loads(json.dumps(rule))
        if not isinstance(normalized_rule, dict):
            raise ValueError("rule_extract rule must be an object")
        scope = normalized_rule.setdefault("scope", {})
        if not isinstance(scope, dict):
            raise ValueError("rule_extract scope must be an object")
        defaults = {
            "province": chunk.get("province"),
            "application_year": chunk.get("application_year"),
            "batch": chunk.get("batch"),
            "university_id": chunk.get("university_id"),
        }
        for key, default in defaults.items():
            if default not in (None, ""):
                scope[key] = default
        rows.append(
            validate_candidate(
                {
                    "doc_id": chunk["doc_id"],
                    "chunk_id": chunk["chunk_id"],
                    "source_section": chunk.get("section_path") or "",
                    "source_text": chunk["text"],
                    "clause_classification": classification,
                    "normalized_rule": normalized_rule,
                    "compile_status": "PENDING",
                },
                profile_fields=profile_fields,
                plan_rows=plan_rows,
            )
        )
    return rows


def persist_candidates(
    dsn: str,
    *,
    batch_id: str,
    rows: list[dict[str, Any]],
    complete_batch: bool = True,
) -> None:
    with psycopg.connect(dsn, autocommit=False) as conn:
        for row in rows:
            conn.execute(
                """
                INSERT INTO rule_extraction_candidate (
                    batch_id, doc_id, chunk_id, source_section,
                    source_text, source_sha256, clause_classification,
                    normalized_rule, compile_status, compile_reason,
                    requires_manual_review, rule_template_id,
                    rule_binding_id, mapping_summary, audit_finding_index
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                """,
                (
                    batch_id,
                    row["doc_id"],
                    row["chunk_id"],
                    row["source_section"],
                    row["source_text"],
                    row["source_sha256"],
                    row["clause_classification"],
                    (
                        Jsonb(row["normalized_rule"])
                        if row["normalized_rule"] is not None
                        else None
                    ),
                    row["compile_status"],
                    row["compile_reason"],
                    row["requires_manual_review"],
                    row["rule_template_id"],
                    row["rule_binding_id"],
                    Jsonb(row["mapping_summary"]),
                    row["audit_finding_index"],
                ),
            )
        if complete_batch:
            conn.execute(
                """
                UPDATE rule_extraction_batch
                SET status = 'REVIEW_READY', completed_at = NOW()
                WHERE batch_id = %s
                """,
                (batch_id,),
            )
        conn.commit()


def finish_internal_run(
    dsn: str,
    *,
    run_id: str,
    failed: bool,
    stage: str = "RULE_EXTRACT_COMPLETE",
) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            """
            UPDATE run
            SET state = %s,
                stage = %s,
                active_execution_started_at = NULL,
                updated_at = NOW()
            WHERE run_id = %s
            """,
            ("FAILED" if failed else "SUCCEEDED", stage, run_id),
        )


def main() -> None:
    args = parse_args()
    chunks = load_chunks(args.dsn, args.target_release_id, args.limit)
    if not chunks:
        raise SystemExit("target release 没有可抽取的官方材料 chunk")
    profile_fields = load_profile_fields(
        args.dsn,
        args.target_release_id,
    )
    if not profile_fields:
        raise SystemExit("target release 没有资格画像字段目录")
    snapshot = source_snapshot_sha256(chunks)
    batch_id, session_id, run_id = create_batch(
        args.dsn,
        config_release_id=args.config_release_id,
        target_release_id=args.target_release_id,
        snapshot_sha256=snapshot,
        model_id=args.model_id,
        created_by=args.created_by,
    )
    rows: list[dict[str, Any]] = []
    try:
        with grpc.insecure_channel(args.gateway) as channel:
            stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
            for chunk in chunks:
                output = extract_clause(
                    stub,
                    batch_id=batch_id,
                    config_release_id=args.config_release_id,
                    session_id=session_id,
                    run_id=run_id,
                    chunk=chunk,
                    profile_fields=profile_fields,
                )
                rows.extend(
                    candidate_rows(
                        chunk,
                        output,
                        profile_fields=profile_fields,
                    )
                )
        persist_candidates(args.dsn, batch_id=batch_id, rows=rows)
        finish_internal_run(args.dsn, run_id=run_id, failed=False)
    except Exception as exc:
        with psycopg.connect(args.dsn, autocommit=True) as conn:
            conn.execute(
                """
                UPDATE rule_extraction_batch
                SET status = 'FAILED', error_message = %s, completed_at = NOW()
                WHERE batch_id = %s
                """,
                (str(exc)[:1000], batch_id),
            )
        finish_internal_run(args.dsn, run_id=run_id, failed=True)
        raise
    summary = {
        "batch_id": batch_id,
        "target_release_id": args.target_release_id,
        "source_snapshot_sha256": snapshot,
        "chunk_count": len(chunks),
        "candidate_count": len(rows),
        "source_complete": args.limit == 0,
        "status": "REVIEW_READY",
    }
    if args.output:
        args.output.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
