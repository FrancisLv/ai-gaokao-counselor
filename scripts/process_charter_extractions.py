"""Process parsed charter imports into governed rule-extraction batches."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import grpc
import psycopg
from google.protobuf.json_format import MessageToDict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from api.llmgw.v1 import llmgw_pb2_grpc
from api.llmgw.v1 import llmgw_pb2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_rule_candidates import (
    candidate_rows,
    create_batch,
    extract_clause,
    finish_internal_run,
    persist_candidates,
    source_snapshot_sha256,
)
from charter_physical_rules import derive_physical_restriction_candidates
from charter_rule_templates import (
    bind_rule_template,
    derive_physical_rule_templates,
)
from import_rule_extraction_candidates import (
    profile_field_catalog_text,
    validate_candidate,
)
from province_adapter import load_province_adapter

RULE_AUDIT_PROMPT_KEY = "m8_rule_audit"
RULE_AUDIT_PROMPT_VERSION = "v2"
RULE_AUDIT_SCHEMA_KEY = "m8_rule_audit_v1"
RULE_AUDIT_SCHEMA_VERSION = "v2"
REQUIRED_WORKER_ROLES = ("rule_extract", "rule_audit")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--gateway", default="127.0.0.1:9001")
    parser.add_argument("--config-release-id", required=True)
    parser.add_argument("--created-by", required=True)
    parser.add_argument("--model-id", default="deepseek-v4-pro")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--reprocess-import-id",
        default="",
        help="一次性重新抽取指定导入批次的当前文件；不得与 --watch 同用",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="常驻轮询待抽取任务，直到收到 SIGINT/SIGTERM",
    )
    parser.add_argument("--poll-interval", type=float, default=5.0)
    return parser.parse_args()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_worker_roles(roles: set[str]) -> None:
    missing = [
        role for role in REQUIRED_WORKER_ROLES if role not in roles
    ]
    if missing:
        raise ValueError(
            "CONFIG_RELEASE_MISSING_ROLES:" + ",".join(missing)
        )


def validate_worker_config(dsn: str, config_release_id: str) -> None:
    with psycopg.connect(dsn) as conn:
        release = conn.execute(
            "SELECT status FROM release WHERE release_id = %s",
            (config_release_id,),
        ).fetchone()
        if release is None or release[0] != "PUBLISHED":
            raise ValueError(
                f"CONFIG_RELEASE_NOT_PUBLISHED:{config_release_id}"
            )
        roles = {
            str(row[0])
            for row in conn.execute(
                """
                SELECT role
                FROM llm_role_route
                WHERE release_id = %s
                """,
                (config_release_id,),
            ).fetchall()
        }
    validate_worker_roles(roles)


def chunk_text(text: str, *, max_chars: int = 600) -> list[str]:
    text = "\n".join(
        line.strip()
        for line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        if line.strip()
    )
    if not text:
        return []
    paragraphs = [part for part in re.split(r"\n+", text) if part]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        while len(paragraph) > max_chars:
            cut = max(
                paragraph.rfind(mark, 0, max_chars)
                for mark in "。；;！？!?"
            )
            if cut < 1:
                cut = max_chars
            else:
                cut += 1
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.append(paragraph[:cut])
            paragraph = paragraph[cut:]
        candidate = f"{buffer}\n{paragraph}".strip() if buffer else paragraph
        if len(candidate) <= max_chars:
            buffer = candidate
        else:
            chunks.append(buffer)
            buffer = paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def load_pending(conn, limit: int) -> list[dict[str, Any]]:
    limit_sql = "LIMIT %s" if limit > 0 else ""
    parameters: list[Any] = []
    if limit > 0:
        parameters.append(limit)
    return conn.execute(
        f"""
        SELECT item.import_id, item.item_index, item.revision_id::text,
               revision.charter_id::text, revision.title,
               revision.university_id, revision.application_year,
               revision.provinces, revision.categories, revision.batches,
               university.name AS school_name,
               artifact.text_content,
               artifact.content_sha256 AS parsed_text_sha256
        FROM charter_import_item item
        JOIN charter_revision revision
          ON revision.revision_id = item.revision_id
        JOIN charter_processing_artifact artifact
          ON artifact.revision_id = revision.revision_id
         AND artifact.artifact_kind = 'PARSED_TEXT'
         AND artifact.artifact_id = 'parsed-text-v1'
        JOIN charter_import_batch batch
          ON batch.import_id = item.import_id
        JOIN university
          ON university.id = revision.university_id
        WHERE batch.status = 'EXTRACTING'
          AND item.status = 'EXTRACTING'
          AND revision.status = 'EXTRACTING'
        ORDER BY batch.created_at, item.import_id, item.item_index
        {limit_sql}
        """,
        parameters,
    ).fetchall()


def load_import_items(dsn: str, import_id: str) -> list[dict[str, Any]]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT item.import_id, item.item_index, item.revision_id::text,
                   revision.charter_id::text, revision.title,
                   revision.university_id, revision.application_year,
                   revision.provinces, revision.categories, revision.batches,
                   university.name AS school_name,
                   artifact.text_content,
                   artifact.content_sha256 AS parsed_text_sha256
            FROM charter_import_item item
            JOIN charter_revision revision
              ON revision.revision_id = item.revision_id
            JOIN charter_processing_artifact artifact
              ON artifact.revision_id = revision.revision_id
             AND artifact.artifact_kind = 'PARSED_TEXT'
             AND artifact.artifact_id = 'parsed-text-v1'
            JOIN university
              ON university.id = revision.university_id
            WHERE item.import_id = %s
              AND revision.status NOT IN ('VOIDED', 'SUPERSEDED')
            ORDER BY item.item_index
            """,
            (import_id,),
        ).fetchall()


def extraction_chunks(item: dict[str, Any], chunks: list[str]) -> list[dict[str, Any]]:
    doc_id = f"charter:{item['revision_id']}"
    rows = []
    for index, text in enumerate(chunks):
        rows.append(
            {
                "chunk_id": f"{doc_id}:c{index:04d}",
                "doc_id": doc_id,
                "source_revision_id": item["revision_id"],
                "section_path": "",
                "text": text,
                "text_sha256": sha256_text(text),
                "title": item["title"],
                "issuer": item["school_name"],
                "school_id": str(item["university_id"]),
                "university_id": item["university_id"],
                "province": (
                    item["provinces"][0]
                    if len(item["provinces"]) == 1
                    else ""
                ),
                "batch": (
                    item["batches"][0]
                    if len(item["batches"]) == 1
                    else ""
                ),
                "document_type": "charter",
                "application_year": item["application_year"],
            }
        )
    return rows


def load_candidate_plan(
    conn,
    item: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT plan.category, plan.batch, plan.major_group,
                   plan.major_code, plan.major_name,
                   COALESCE(catalog.major_note, '') AS major_note
            FROM enrollment_plan plan
            LEFT JOIN major catalog ON catalog.id = plan.major_id
            WHERE plan.university_id = %s
              AND plan.province = ANY(%s)
              AND plan.year = %s
              AND plan.batch = ANY(%s)
              AND plan.category = ANY(%s)
            ORDER BY plan.category, plan.batch,
                     plan.major_group, plan.major_code
            """,
            (
                item["university_id"],
                item["provinces"],
                item["application_year"],
                item["batches"],
                item["categories"],
            ),
        ).fetchall()
    ]
    lines = [
        "科类|批次|专业组|专业代码|专业名称|专业备注",
        *(
            "|".join(
                (
                    str(row["category"]),
                    str(row["batch"]),
                    str(row["major_group"]),
                    str(row["major_code"]),
                    str(row["major_name"]),
                    str(row["major_note"] or ""),
                )
            )
            for row in rows
        ),
    ]
    return rows, "\n".join(lines)


def load_profile_fields(
    conn,
    release_id: str,
) -> dict[str, dict[str, Any]]:
    return {
        row["field_key"]: {
            "value_type": row["value_type"],
            "allowed_values": row["allowed_values"],
        }
        for row in conn.execute(
            """
            SELECT field_key, value_type, allowed_values
            FROM eligibility_profile_field
            WHERE release_id = %s
            ORDER BY field_key
            """,
            (release_id,),
        ).fetchall()
    }


def ensure_import_release(
    conn,
    pending: list[dict[str, Any]],
    all_chunks: list[dict[str, Any]],
) -> str:
    import_id = pending[0]["import_id"]
    snapshot = source_snapshot_sha256(all_chunks)
    digest = sha256_text(import_id + "\0" + snapshot)
    release_id = "rel_charter_import_" + digest[:20]
    manifest = {
        "kind": "CHARTER_IMPORT",
        "import_id": import_id,
        "document_count": len(pending),
        "chunk_count": len(all_chunks),
    }
    conn.execute(
        """
        INSERT INTO release (
            release_id, status, manifest, manifest_sha256
        ) VALUES (%s, 'STAGING', %s, %s)
        ON CONFLICT (release_id) DO NOTHING
        """,
        (release_id, Jsonb(manifest), digest),
    )
    scopes = {
        (province, item["application_year"], category, batch)
        for item in pending
        for province in item["provinces"]
        for category in item["categories"]
        for batch in item["batches"]
    }
    for province, application_year, category, batch in sorted(scopes):
        conn.execute(
            """
            INSERT INTO release_scope (
                release_id, province, application_year, category, batch
            ) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            (
                release_id,
                province,
                application_year,
                category,
                batch,
            ),
        )
    for item in pending:
        conn.execute(
            """
            INSERT INTO release_charter_revision (release_id, revision_id)
            VALUES (%s, %s::uuid)
            ON CONFLICT DO NOTHING
            """,
            (release_id, item["revision_id"]),
        )
    return release_id


def complete_extraction_batch(
    dsn: str,
    batch_id: str,
    *,
    failed: bool,
    notice: str = "",
) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            """
            UPDATE rule_extraction_batch
            SET status = %s,
                completed_at = NOW(),
                error_message = CASE
                    WHEN %s THEN 'one or more charter items failed'
                    ELSE NULLIF(%s, '')
                END
            WHERE batch_id = %s
            """,
            (
                "FAILED" if failed else "REVIEW_READY",
                failed,
                notice[:1000],
                batch_id,
            ),
        )


def is_rule_extract_schema_rejection(error: grpc.RpcError) -> bool:
    return (
        error.code() == grpc.StatusCode.FAILED_PRECONDITION
        and "response schema" in str(error.details())
    )


def schema_rejection_candidate(
    chunk: dict[str, Any],
    error: grpc.RpcError,
    profile_fields: dict[str, Any],
) -> dict[str, Any]:
    return validate_candidate(
        {
            "doc_id": chunk["doc_id"],
            "chunk_id": chunk["chunk_id"],
            "source_section": chunk.get("section_path") or "",
            "source_text": chunk["text"],
            "clause_classification": "UNSUPPORTED",
            "normalized_rule": None,
            "compile_status": "NEEDS_REVIEW",
            "compile_reason": (
                "RULE_EXTRACT_SCHEMA_REJECTED: "
                + str(error.details())[:1000]
            ),
        },
        profile_fields=profile_fields,
    )


def mark_extracted(
    conn,
    *,
    item: dict[str, Any],
    extraction_batch_id: str,
    release_id: str,
    chunks: list[dict[str, Any]],
) -> None:
    payload = {
        "release_id": release_id,
        "rule_extraction_batch_id": extraction_batch_id,
        "chunks": chunks,
    }
    content_sha = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    conn.execute(
        """
        INSERT INTO charter_processing_artifact (
            revision_id, artifact_kind, artifact_id,
            content_sha256, payload
        ) VALUES (
            %s::uuid, 'RULE_EXTRACTION_BATCH', %s, %s, %s
        )
        ON CONFLICT DO NOTHING
        """,
        (
            item["revision_id"],
            extraction_batch_id,
            content_sha,
            Jsonb(payload),
        ),
    )
    conn.execute(
        "UPDATE charter_revision SET status = 'REVIEW_READY' WHERE revision_id = %s::uuid",
        (item["revision_id"],),
    )
    conn.execute(
        """
        UPDATE charter_import_item
        SET status = 'REVIEW_READY', error_code = '', error_message = ''
        WHERE import_id = %s AND item_index = %s
        """,
        (item["import_id"], item["item_index"]),
    )
    conn.execute(
        """
        UPDATE charter_import_batch
        SET status = 'REVIEW_READY', updated_at = NOW()
        WHERE import_id = %s
          AND NOT EXISTS (
              SELECT 1 FROM charter_import_item
              WHERE import_id = %s AND status <> 'REVIEW_READY'
          )
        """,
        (item["import_id"], item["import_id"]),
    )
    conn.execute(
        """
        INSERT INTO charter_import_event (
            import_id, revision_id, event_kind, actor, payload
        ) VALUES (
            %s, %s::uuid, 'EXTRACTION_COMPLETED',
            'charter-extraction-worker',
            jsonb_build_object(
                'release_id', %s::text,
                'rule_extraction_batch_id', %s::text
            )
        )
        """,
        (
            item["import_id"],
            item["revision_id"],
            release_id,
            extraction_batch_id,
        ),
    )


def mark_failed(
    dsn: str,
    *,
    item: dict[str, Any],
    error: str,
) -> None:
    with psycopg.connect(dsn, autocommit=False) as conn:
        conn.execute(
            """
            UPDATE charter_revision
            SET status = 'FAILED'
            WHERE revision_id = %s::uuid
            """,
            (item["revision_id"],),
        )
        conn.execute(
            """
            UPDATE charter_import_item
            SET status = 'FAILED', error_code = 'EXTRACTION_FAILED',
                error_message = %s
            WHERE import_id = %s AND item_index = %s
            """,
            (error[:1000], item["import_id"], item["item_index"]),
        )
        conn.execute(
            """
            UPDATE charter_import_batch
            SET status = CASE
                WHEN EXISTS (
                    SELECT 1 FROM charter_import_item
                    WHERE import_id = %s AND status <> 'FAILED'
                ) THEN 'PARTIAL'
                ELSE 'FAILED'
            END,
            updated_at = NOW()
            WHERE import_id = %s
            """,
            (item["import_id"], item["import_id"]),
        )
        conn.execute(
            """
            INSERT INTO charter_import_event (
                import_id, revision_id, event_kind, actor, reason
            ) VALUES (
                %s, %s::uuid, 'EXTRACTION_FAILED',
                'charter-extraction-worker', %s
            )
            """,
            (item["import_id"], item["revision_id"], error[:1000]),
        )
        conn.commit()


def audit_extraction(
    stub,
    *,
    batch_id: str,
    config_release_id: str,
    session_id: str,
    run_id: str,
    chunk: dict[str, Any],
    extraction_output: dict[str, Any],
    profile_fields: dict[str, Any],
    candidate_plan_text: str,
) -> dict[str, Any]:
    request = llmgw_pb2.ChatRequest(
        trace={
            "trace_id": f"rule-audit:{batch_id}",
            "session_id": session_id,
            "node": "rule_audit",
        },
        role="rule_audit",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content="独立审计这段官方招生材料的资格规则是否完整。",
            ),
        ),
        temperature=0,
        max_tokens=4096,
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=f"rule-audit:{batch_id}:{chunk['chunk_id']}",
        prompt_template_key=RULE_AUDIT_PROMPT_KEY,
        prompt_template_version=RULE_AUDIT_PROMPT_VERSION,
        response_schema_key=RULE_AUDIT_SCHEMA_KEY,
        response_schema_version=RULE_AUDIT_SCHEMA_VERSION,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables={
            "school_name": str(chunk.get("issuer") or ""),
            "application_year": str(chunk.get("application_year") or ""),
            "document_type": str(chunk.get("document_type") or ""),
            "section_path": str(chunk.get("section_path") or ""),
            "source_text": str(chunk["text"]),
            "profile_fields": profile_field_catalog_text(profile_fields),
            "candidate_plan": candidate_plan_text,
            "extraction_output": json.dumps(
                extraction_output,
                ensure_ascii=False,
                sort_keys=True,
            ),
        },
    )
    response = stub.Chat(
        request,
        metadata=(("x-principal-id", "rule-extract-service"),),
    )
    if not response.HasField("structured_output"):
        raise ValueError("rule_audit returned no structured output")
    result = MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )
    status = str(result.get("status") or "")
    findings = result.get("findings")
    if status not in {"COMPLETE", "INCOMPLETE", "UNKNOWN"}:
        raise ValueError("rule_audit returned an invalid status")
    if not isinstance(findings, list):
        raise ValueError("rule_audit findings must be an array")
    for finding in findings:
        if (
            not isinstance(finding, dict)
            or not str(finding.get("kind") or "").strip()
            or not str(finding.get("source_quote") or "").strip()
            or not str(finding.get("reason") or "").strip()
        ):
            raise ValueError("rule_audit returned an invalid finding")
    if findings and status == "COMPLETE":
        status = "INCOMPLETE"
    return {
        "status": status,
        "findings": findings,
        "review_note": str(result.get("review_note") or ""),
    }


def persist_omission_audit(
    dsn: str,
    *,
    batch_id: str,
    chunk: dict[str, Any],
    result: dict[str, Any],
    model_id: str,
) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            """
            INSERT INTO rule_extraction_omission_audit (
                batch_id, chunk_id, source_sha256, status, findings,
                model_id, prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version, review_note
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                batch_id,
                chunk["chunk_id"],
                chunk["text_sha256"],
                result["status"],
                Jsonb(result["findings"]),
                model_id,
                RULE_AUDIT_PROMPT_KEY,
                RULE_AUDIT_PROMPT_VERSION,
                RULE_AUDIT_SCHEMA_KEY,
                RULE_AUDIT_SCHEMA_VERSION,
                result["review_note"][:1000],
            ),
        )


def apply_omission_audit_to_candidates(
    candidates: list[dict[str, Any]],
    findings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not findings:
        return candidates
    summary = "; ".join(
        "OMISSION_AUDIT_"
        + str(finding.get("kind") or "")
        + ": "
        + str(finding.get("reason") or "")
        for finding in findings
    )[:1800]
    for candidate in candidates:
        if candidate.get("normalized_rule") is None:
            continue
        candidate["requires_manual_review"] = True
        candidate["compile_status"] = "NEEDS_REVIEW"
        candidate["compile_reason"] = "; ".join(
            part
            for part in (
                str(candidate.get("compile_reason") or ""),
                summary,
            )
            if part
        )[:2000]
    return candidates


def persist_rule_template(
    dsn: str,
    template: dict[str, Any],
    *,
    created_by: str,
) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            """
            INSERT INTO rule_template (
                template_id, university_id, application_year,
                source_revision_id, source_chunk_id, source_sha256,
                rule_key, rule_type, expression,
                required_profile_fields, reason_code, major_selectors,
                created_by
            ) VALUES (
                %s, %s, %s, %s::uuid, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (template_id) DO NOTHING
            """,
            (
                template["template_id"],
                template["university_id"],
                template["application_year"],
                template["source_revision_id"] or None,
                template["source_chunk_id"],
                template["source_sha256"],
                template["rule_key"],
                template["rule_type"],
                Jsonb(template["expression"]),
                Jsonb(template["required_profile_fields"]),
                template["reason_code"],
                template["major_names"],
                created_by,
            ),
        )


def persist_rule_template_binding(
    dsn: str,
    binding: dict[str, Any],
) -> str:
    with psycopg.connect(dsn, autocommit=False) as conn:
        binding_id = conn.execute(
            """
            INSERT INTO rule_template_plan_binding (
                template_id, release_id, province, application_year,
                category, batch, status, matched_offers,
                missing_major_names, ambiguous_major_names, notes,
                adapter_version, adapter_sha256
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (
                template_id, release_id, province,
                application_year, category, batch
            ) DO UPDATE SET
                status = EXCLUDED.status,
                matched_offers = EXCLUDED.matched_offers,
                missing_major_names = EXCLUDED.missing_major_names,
                ambiguous_major_names = EXCLUDED.ambiguous_major_names,
                notes = EXCLUDED.notes,
                adapter_version = EXCLUDED.adapter_version,
                adapter_sha256 = EXCLUDED.adapter_sha256
            RETURNING binding_id::text
            """,
            (
                binding["template_id"],
                binding["release_id"],
                binding["province"],
                binding["application_year"],
                binding["category"],
                binding["batch"],
                binding["status"],
                Jsonb(binding["matched_offers"]),
                binding["missing_major_names"],
                binding["ambiguous_major_names"],
                Jsonb(
                    {
                        "missing_reason": binding["missing_reason"],
                        "ambiguous_reason": binding["ambiguous_reason"],
                    }
                ),
                binding["adapter_version"],
                binding["adapter_sha256"],
            ),
        ).fetchone()[0]
        for cluster in binding.get("exception_clusters") or []:
            conn.execute(
                """
                INSERT INTO rule_binding_exception_cluster (
                    cluster_id, release_id, province, application_year,
                    category, batch, kind, source_major_name,
                    adapter_version, adapter_sha256
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (cluster_id) DO UPDATE SET
                    adapter_version = EXCLUDED.adapter_version,
                    adapter_sha256 = EXCLUDED.adapter_sha256,
                    updated_at = clock_timestamp()
                """,
                (
                    cluster["cluster_id"],
                    binding["release_id"],
                    binding["province"],
                    binding["application_year"],
                    binding["category"],
                    binding["batch"],
                    cluster["kind"],
                    cluster["source_major_name"],
                    binding["adapter_version"],
                    binding["adapter_sha256"],
                ),
            )
            conn.execute(
                """
                INSERT INTO rule_binding_exception_member (
                    cluster_id, binding_id
                ) VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (cluster["cluster_id"], binding_id),
            )
        conn.commit()
        return binding_id


def attach_rule_template_bindings(
    candidates: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    bindings: list[dict[str, Any]],
) -> None:
    template_by_condition = {
        template["condition"]: template["template_id"]
        for template in templates
    }
    binding_by_condition_category = {
        (binding["condition"], binding["category"]): binding
        for binding in bindings
    }
    value_to_condition = {
        "COLOR_WEAK": "color_weak",
        "COLOR_BLIND": "color_blind",
        "IMPAIRED": "color_discrimination",
    }
    for candidate in candidates:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        condition = value_to_condition.get(
            str((rule.get("expression") or {}).get("value") or "")
        )
        category = str((rule.get("scope") or {}).get("category") or "")
        if condition is None:
            continue
        candidate["rule_template_id"] = template_by_condition.get(condition)
        binding = binding_by_condition_category.get((condition, category))
        if binding is None:
            continue
        candidate["rule_binding_id"] = binding["binding_id"]
        candidate["mapping_summary"] = {
            "status": binding["status"],
            "source_major_count": binding["source_major_count"],
            "matched_major_codes": binding["matched_major_codes"],
            "missing_major_names": binding["missing_major_names"],
            "ambiguous_major_names": binding["ambiguous_major_names"],
            "missing_reason": binding["missing_reason"],
            "ambiguous_reason": binding["ambiguous_reason"],
            "adapter_version": binding["adapter_version"],
            "adapter_sha256": binding["adapter_sha256"],
            "exception_clusters": binding["exception_clusters"],
        }


def prefer_deterministic_physical_candidates(
    rows: list[dict[str, Any]],
    deterministic: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    deterministic_keys = set()
    for candidate in deterministic:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            continue
        deterministic_keys.add(
            (
                str(rule.get("rule_type") or ""),
                str(expression.get("field") or ""),
                json.dumps(
                    expression.get("value"),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            )
        )
    kept = []
    for candidate in rows:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            kept.append(candidate)
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            kept.append(candidate)
            continue
        key = (
            str(rule.get("rule_type") or ""),
            str(expression.get("field") or ""),
            json.dumps(
                expression.get("value"),
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
        if key not in deterministic_keys:
            kept.append(candidate)
    kept.extend(deterministic)
    return kept


def _province_adapter_for_prepared(
    prepared: dict[str, Any],
):
    provinces = prepared["item"].get("provinces") or []
    province = str(
        (
            provinces[0]
            if len(provinces) == 1
            else prepared["chunk_rows"][0].get("province")
        )
        or ""
    )
    application_year = int(
        prepared["item"].get("application_year")
        or prepared["chunk_rows"][0].get("application_year")
        or 0
    )
    if not province or application_year <= 0:
        return None
    return load_province_adapter(province, application_year)


def load_binding_alias_resolutions(
    conn,
    *,
    release_id: str,
    province: str,
    application_year: int,
) -> dict[str, str]:
    rows = conn.execute(
        """
        SELECT cluster.source_major_name,
               resolution.target_major_name
        FROM rule_binding_exception_cluster cluster
        JOIN rule_binding_exception_resolution resolution
          ON resolution.cluster_id = cluster.cluster_id
        WHERE cluster.release_id = %s
          AND cluster.province = %s
          AND cluster.application_year = %s
          AND cluster.status = 'RESOLVED'
          AND resolution.resolution_kind = 'ALIAS_TO_MAJOR'
        ORDER BY cluster.cluster_id
        """,
        (release_id, province, int(application_year)),
    ).fetchall()
    aliases: dict[str, str] = {}
    for source, target in rows:
        source = str(source or "")
        target = str(target or "")
        if not source or not target:
            continue
        existing = aliases.get(source)
        if existing is not None and existing != target:
            raise ValueError(
                f"BINDING_ALIAS_CONFLICT:{province}:{application_year}:{source}"
            )
        aliases[source] = target
    return aliases


def process_charter_batch(
    dsn: str,
    pending: list[dict[str, Any]],
    *,
    stub,
    config_release_id: str,
    created_by: str,
    model_id: str,
) -> dict[str, Any]:
    prepared_items = []
    initial_failures = []
    for item in pending:
        chunks = chunk_text(item["text_content"] or "")
        if not chunks:
            mark_failed(dsn, item=item, error="PARSED_TEXT_EMPTY")
            initial_failures.append(
                {
                    "import_id": item["import_id"],
                    "revision_id": item["revision_id"],
                    "error": "PARSED_TEXT_EMPTY",
                }
            )
            continue
        prepared_items.append(
            {
                "item": item,
                "chunks": chunks,
                "chunk_rows": extraction_chunks(item, chunks),
            }
        )
    if not prepared_items:
        return {
            "processed": 0,
            "results": [],
            "failures": initial_failures,
        }

    all_chunk_rows = [
        row
        for prepared in prepared_items
        for row in prepared["chunk_rows"]
    ]
    snapshot = source_snapshot_sha256(all_chunk_rows)
    with psycopg.connect(dsn, row_factory=dict_row, autocommit=False) as conn:
        release_id = ensure_import_release(
            conn,
            [prepared["item"] for prepared in prepared_items],
            all_chunk_rows,
        )
        profile_fields = load_profile_fields(conn, release_id)
        prepared_context = []
        for prepared in prepared_items:
            plan_rows, candidate_plan_text = load_candidate_plan(
                conn,
                prepared["item"],
            )
            province_adapter = _province_adapter_for_prepared(prepared)
            if province_adapter is not None:
                province = province_adapter.province
                province_adapter = province_adapter.with_major_aliases(
                    load_binding_alias_resolutions(
                        conn,
                        release_id=release_id,
                        province=province,
                        application_year=province_adapter.application_year,
                    )
                )
            prepared_context.append(
                {
                    **prepared,
                    "plan_rows": plan_rows,
                    "candidate_plan_text": candidate_plan_text,
                    "province_adapter": province_adapter,
                }
            )
        conn.commit()
    if not profile_fields:
        raise ValueError("PROFILE_FIELD_CATALOG_EMPTY")

    extraction_batch_id, session_id, run_id = create_batch(
        dsn,
        config_release_id=config_release_id,
        target_release_id=release_id,
        snapshot_sha256=snapshot,
        model_id=model_id,
        created_by=created_by,
    )
    results = []
    failures = list(initial_failures)
    audit_findings = 0
    audit_unknown_chunks = 0
    outstanding_items = [
        prepared["item"]
        for prepared in prepared_context
    ]
    try:
        for prepared in prepared_context:
            item = prepared["item"]
            rows = []
            for chunk in prepared["chunk_rows"]:
                try:
                    output = extract_clause(
                        stub,
                        batch_id=extraction_batch_id,
                        config_release_id=config_release_id,
                        session_id=session_id,
                        run_id=run_id,
                        chunk=chunk,
                        profile_fields=profile_fields,
                        candidate_plan_text=prepared["candidate_plan_text"],
                    )
                except grpc.RpcError as error:
                    if not is_rule_extract_schema_rejection(error):
                        raise
                    extraction_output = {
                        "clause_classification": "UNSUPPORTED",
                        "rules": [],
                        "review_note": str(error.details())[:1000],
                    }
                    rows.append(
                        schema_rejection_candidate(
                            chunk,
                            error,
                            profile_fields,
                        )
                    )
                else:
                    extraction_output = output
                physical_candidates = (
                    derive_physical_restriction_candidates(
                        chunk=chunk,
                        plan_rows=prepared["plan_rows"],
                        province_adapter=prepared["province_adapter"],
                    )
                )
                rule_templates = derive_physical_rule_templates(chunk)
                for rule_template in rule_templates:
                    persist_rule_template(
                        dsn,
                        rule_template,
                        created_by=created_by,
                    )
                rule_bindings = []
                categories = sorted(
                    {
                        str(row.get("category") or "")
                        for row in prepared["plan_rows"]
                        if str(row.get("category") or "")
                    }
                )
                for rule_template in rule_templates:
                    for category in categories:
                        binding = bind_rule_template(
                            rule_template,
                            plan_rows=prepared["plan_rows"],
                            release_id=release_id,
                            province=str(item["provinces"][0])
                            if len(item["provinces"]) == 1
                            else str(chunk.get("province") or ""),
                            category=category,
                            batch=str(chunk.get("batch") or ""),
                            province_adapter=prepared["province_adapter"],
                        )
                        binding["binding_id"] = (
                            persist_rule_template_binding(dsn, binding)
                        )
                        rule_bindings.append(binding)
                attach_rule_template_bindings(
                    physical_candidates,
                    rule_templates,
                    rule_bindings,
                )
                audit_output = {
                    **extraction_output,
                    "rules": [
                        *(
                            extraction_output.get("rules")
                            if isinstance(
                                extraction_output.get("rules"),
                                list,
                            )
                            else []
                        ),
                        *[
                            candidate["normalized_rule"]
                            for candidate in physical_candidates
                        ],
                    ],
                }
                if physical_candidates:
                    audit_output["clause_classification"] = "HARD_REQUIREMENT"
                audit_result = audit_extraction(
                    stub,
                    batch_id=extraction_batch_id,
                    config_release_id=config_release_id,
                    session_id=session_id,
                    run_id=run_id,
                    chunk=chunk,
                    extraction_output=audit_output,
                    profile_fields=profile_fields,
                    candidate_plan_text=prepared["candidate_plan_text"],
                )
                persist_omission_audit(
                    dsn,
                    batch_id=extraction_batch_id,
                    chunk=chunk,
                    result=audit_result,
                    model_id=model_id,
                )
                if audit_result["status"] == "UNKNOWN":
                    audit_unknown_chunks += 1
                audit_findings += len(audit_result["findings"])
                for finding_index, finding in enumerate(
                    audit_result["findings"]
                ):
                    rows.append(
                        validate_candidate(
                            {
                                "doc_id": chunk["doc_id"],
                                "chunk_id": chunk["chunk_id"],
                                "source_section": (
                                    chunk.get("section_path") or ""
                                ),
                                "source_text": chunk["text"],
                                "clause_classification": "UNSUPPORTED",
                                "normalized_rule": None,
                                "compile_status": "NEEDS_REVIEW",
                                "requires_manual_review": True,
                                "audit_finding_index": finding_index,
                                "compile_reason": (
                                    "OMISSION_AUDIT_"
                                    + str(finding.get("kind") or "")
                                    + ": "
                                    + str(finding.get("reason") or "")
                                    + " | 原文："
                                    + str(finding.get("source_quote") or "")
                                )[:2000],
                            },
                            profile_fields=profile_fields,
                            plan_rows=prepared["plan_rows"],
                        )
                    )
                if extraction_output.get("clause_classification") != "UNSUPPORTED":
                    rows.extend(
                        apply_omission_audit_to_candidates(
                            candidate_rows(
                                chunk,
                                extraction_output,
                                profile_fields=profile_fields,
                                plan_rows=prepared["plan_rows"],
                            ),
                            audit_result["findings"],
                        )
                    )
                rows = prefer_deterministic_physical_candidates(
                    rows,
                    physical_candidates,
                )
            persist_candidates(
                dsn,
                batch_id=extraction_batch_id,
                rows=rows,
                complete_batch=False,
            )
            with psycopg.connect(dsn, autocommit=False) as conn:
                mark_extracted(
                    conn,
                    item=item,
                    extraction_batch_id=extraction_batch_id,
                    release_id=release_id,
                    chunks=prepared["chunk_rows"],
                )
            results.append(
                {
                    "import_id": item["import_id"],
                    "revision_id": item["revision_id"],
                    "release_id": release_id,
                    "rule_extraction_batch_id": extraction_batch_id,
                    "chunk_count": len(prepared["chunks"]),
                    "candidate_count": len(rows),
                }
            )
            outstanding_items.remove(item)
        finish_internal_run(dsn, run_id=run_id, failed=False)
        audit_notice = ""
        if audit_findings or audit_unknown_chunks:
            audit_notice = (
                "OMISSION_AUDIT_INCOMPLETE: "
                f"{audit_findings} findings, "
                f"{audit_unknown_chunks} unknown chunks"
            )
        complete_extraction_batch(
            dsn,
            extraction_batch_id,
            failed=False,
            notice=audit_notice,
        )
    except Exception as exc:
        failure = f"EXTRACTION_ABORTED: {exc}"
        for item in outstanding_items:
            mark_failed(dsn, item=item, error=failure)
        finish_internal_run(dsn, run_id=run_id, failed=True)
        complete_extraction_batch(dsn, extraction_batch_id, failed=True)
        raise
    return {
        "processed": len(results),
        "results": results,
        "failures": failures,
    }


def process_pending_once(args: argparse.Namespace) -> dict[str, Any]:
    if args.reprocess_import_id:
        pending = load_import_items(args.dsn, args.reprocess_import_id)
    else:
        with psycopg.connect(args.dsn, row_factory=dict_row) as conn:
            pending = load_pending(conn, args.limit)
    if not pending:
        return {"processed": 0, "results": [], "failures": []}
    with grpc.insecure_channel(args.gateway) as channel:
        stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
        return process_charter_batch(
            args.dsn,
            pending,
            stub=stub,
            config_release_id=args.config_release_id,
            created_by=args.created_by,
            model_id=args.model_id,
        )


def run_watch_loop(
    process_once: Callable[[], dict[str, Any]],
    *,
    poll_interval: float,
    stop_event: threading.Event,
    wait: Callable[[float], Any] | None = None,
) -> None:
    wait_for_next_poll = wait or stop_event.wait
    last_idle_log = 0.0
    while not stop_event.is_set():
        try:
            summary = process_once()
            now = time.monotonic()
            if (
                summary.get("processed", 0) > 0
                or summary.get("failures")
                or last_idle_log == 0
                or now - last_idle_log >= 60
            ):
                print(
                    json.dumps(
                        {"watch": True, **summary},
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                if summary.get("processed", 0) == 0:
                    last_idle_log = now
        except Exception as error:
            print(
                json.dumps(
                    {
                        "watch": True,
                        "processed": 0,
                        "error": str(error),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        if stop_event.is_set():
            break
        wait_for_next_poll(poll_interval)


def main() -> None:
    args = parse_args()
    if args.poll_interval <= 0:
        raise SystemExit("--poll-interval must be greater than zero")
    if args.watch and args.reprocess_import_id:
        raise SystemExit("--watch 与 --reprocess-import-id 不能同时使用")
    validate_worker_config(args.dsn, args.config_release_id)
    if args.watch:
        stop_event = threading.Event()
        signal.signal(signal.SIGINT, lambda *_: stop_event.set())
        signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
        run_watch_loop(
            lambda: process_pending_once(args),
            poll_interval=args.poll_interval,
            stop_event=stop_event,
        )
        return
    summary = process_pending_once(args)
    print(
        json.dumps(
            summary,
            ensure_ascii=False,
        )
    )
    if summary["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
