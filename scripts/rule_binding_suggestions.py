"""LLM suggestions for ambiguous province rule-binding mappings."""
from __future__ import annotations

import hashlib
import json
from typing import Any

import psycopg
from google.protobuf.json_format import MessageToDict

from api.common.v1 import common_pb2
from api.llmgw.v1 import llmgw_pb2


PROMPT_KEY = "m8_rule_binding_suggest"
PROMPT_VERSION = "v1"
SCHEMA_KEY = "m8_rule_binding_suggest_v1"
SCHEMA_VERSION = "v1"
PRINCIPAL = "rule-extract-service"


def suggest_binding_aliases(
    stub,
    *,
    config_release_id: str,
    session_id: str,
    run_id: str,
    binding: dict[str, Any],
    clusters: list[dict[str, Any]],
    plan_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    source_names = sorted(
        {
            str(cluster.get("source_major_name") or "").strip()
            for cluster in clusters
            if str(cluster.get("source_major_name") or "").strip()
        }
    )
    kinds = sorted(
        {
            str(cluster.get("kind") or "").strip()
            for cluster in clusters
            if str(cluster.get("kind") or "").strip()
        }
    )
    candidate_rows = "\n".join(
        "|".join(
            (
                str(row.get("major_group") or ""),
                str(row.get("major_code") or ""),
                str(row.get("major_name") or ""),
                str(row.get("major_note") or ""),
            )
        )
        for row in plan_rows
    )
    request = llmgw_pb2.ChatRequest(
        trace=common_pb2.Trace(
            trace_id=f"rule-binding-suggest:{binding['binding_id']}",
            session_id=session_id,
            node="rule_binding_suggest",
        ),
        role="rule_binding_suggest",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content="请给出可人工复核的专业映射建议。",
            ),
        ),
        temperature=0,
        max_tokens=4096,
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=f"rule-binding-suggest:{binding['binding_id']}",
        prompt_template_key=PROMPT_KEY,
        prompt_template_version=PROMPT_VERSION,
        response_schema_key=SCHEMA_KEY,
        response_schema_version=SCHEMA_VERSION,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables={
            "province": str(binding.get("province") or ""),
            "application_year": str(
                binding.get("application_year") or ""
            ),
            "category": str(binding.get("category") or ""),
            "batch": str(binding.get("batch") or ""),
            "source_major_names": "、".join(source_names),
            "exception_kind": "、".join(kinds),
            "candidate_plan_rows": candidate_rows,
        },
    )
    response = stub.Chat(
        request,
        metadata=(("x-principal-id", PRINCIPAL),),
    )
    if not response.HasField("structured_output"):
        raise ValueError("rule_binding_suggest returned no structured output")
    output = MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )
    suggestions = output.get("suggestions")
    if not isinstance(suggestions, list):
        raise ValueError("rule_binding_suggest suggestions must be an array")
    valid = []
    plan_codes = {
        str(row.get("major_code") or "").strip()
        for row in plan_rows
    }
    source_set = set(source_names)
    for suggestion in suggestions:
        if not isinstance(suggestion, dict):
            raise ValueError("rule_binding_suggest suggestion must be an object")
        source = str(suggestion.get("source_major_name") or "").strip()
        target_code = str(
            suggestion.get("target_major_code") or ""
        ).strip()
        rationale = str(suggestion.get("rationale") or "").strip()
        if not source or not rationale:
            raise ValueError("rule_binding_suggest suggestion is incomplete")
        if source not in source_set:
            continue
        if target_code and target_code not in plan_codes:
            continue
        valid.append(
            {
                "source_major_name": source,
                "target_major_name": str(
                    suggestion.get("target_major_name") or ""
                ).strip(),
                "target_major_group": str(
                    suggestion.get("target_major_group") or ""
                ).strip(),
                "target_major_code": target_code,
                "rationale": rationale,
            }
        )
    return valid


def persist_binding_alias_suggestions(
    dsn: str,
    *,
    clusters: list[dict[str, Any]],
    suggestions: list[dict[str, Any]],
    model_id: str,
) -> int:
    cluster_by_source = {
        str(cluster.get("source_major_name") or "").strip(): cluster
        for cluster in clusters
    }
    inserted = 0
    with psycopg.connect(dsn, autocommit=False) as conn:
        for suggestion in suggestions:
            cluster = cluster_by_source.get(
                suggestion["source_major_name"]
            )
            if cluster is None:
                continue
            input_sha256 = hashlib.sha256(
                json.dumps(
                    suggestion,
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()
            tag = conn.execute(
                """
                INSERT INTO rule_binding_alias_suggestion (
                    cluster_id, source_major_name,
                    target_major_name, target_major_group,
                    target_major_code, rationale, model_id,
                    prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    input_sha256
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (cluster_id, input_sha256) DO NOTHING
                """,
                (
                    cluster["cluster_id"],
                    suggestion["source_major_name"],
                    suggestion["target_major_name"],
                    suggestion["target_major_group"],
                    suggestion["target_major_code"],
                    suggestion["rationale"],
                    model_id,
                    PROMPT_KEY,
                    PROMPT_VERSION,
                    SCHEMA_KEY,
                    SCHEMA_VERSION,
                    input_sha256,
                ),
            )
            inserted += tag.rowcount
        conn.commit()
    return inserted
