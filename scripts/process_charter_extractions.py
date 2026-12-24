"""Process parsed charter imports into governed rule-extraction batches."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import signal
import sys
import threading
import time
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import grpc
import psycopg
from google.protobuf.json_format import MessageToDict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from api.llmgw.v1 import llmgw_pb2_grpc
from api.llmgw.v1 import llmgw_pb2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from charter_rule_extraction import (
    LEGACY_EXTRACTION_VERSION,
    SOURCE_UNIT_EXTRACTION_VERSION_V2,
    SOURCE_UNIT_EXTRACTION_VERSION_V3,
    SOURCE_UNIT_EXTRACTION_VERSIONS,
    SOURCE_UNIT_PROMPT_KEY,
    SOURCE_UNIT_PROMPT_VERSION,
    RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS,
    SOURCE_UNIT_REEXTRACT_PROMPT_KEY,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
    SOURCE_UNIT_SCHEMA_KEY,
    SOURCE_UNIT_SCHEMA_KEY_V9,
    SOURCE_UNIT_SCHEMA_VERSION,
    CharterRuleExtractionExecutionContext,
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    RuleModelBatchRequest,
    RuleModelClauseContextInput,
    RuleModelClauseContextMemberInput,
    RuleModelInfrastructureError,
    RuleModelOutputMalformed,
    RuleModelOutputLimitUnavailable,
    RuleModelOutputTruncated,
    RuleModelRateLimited,
    RuleModelRequest,
    RuleModelSchemaRejected,
    RuleModelTimeout,
    RuleModelUnavailable,
    apply_explicit_major_scope,
    charter_chunks,
    extraction_chunks as build_extraction_chunks,
    parsed_charter_snapshot_sha256,
    prefer_deterministic_physical_candidates,
    resolve_extraction_version,
    sha256_text,
)
from charter_rule_checkpoint import (
    PostgresRuleExtractionCheckpointStore,
)
from charter_clause_context import validate_clause_context_input
from charter_clause_context_contract import (
    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    clause_context_prompt_version_for,
    clause_context_contract_matches,
    normalize_clause_context_max_input_chars,
    requires_complete_clause_contexts,
)
from charter_rule_extraction_concurrency import validate_batch_concurrency
from charter_rule_progress import (
    PostgresRuleExtractionProgressReporter,
)
from charter_rule_prefilter import (
    PREFILTER_MODE_DISABLED,
    RULE_PREFILTER_PROMPT_VERSION_V5,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION_V2,
    context_prefilter_contract_matches,
    validate_prefilter_mode,
)
from charter_rule_coverage_store import (
    persist_rule_source_coverage,
    persist_source_unit_extraction,
    persist_source_unit_reextraction,
)
from charter_rule_extraction_rollout import (
    resolve_optional_worker_policy,
    resolve_worker_policy,
)
from charter_rule_source_units import (
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
    RuleSourceUnit,
    RuleSourceUnitSet,
    build_outcome_coverage_plan,
    enumerate_rule_source_units,
    inventory_hard_cues,
)
from extract_rule_candidates import (
    PROMPT_KEY as RULE_EXTRACT_PROMPT_KEY,
    PROMPT_VERSION as RULE_EXTRACT_PROMPT_VERSION,
    SCHEMA_KEY as RULE_EXTRACT_SCHEMA_KEY,
    SCHEMA_VERSION as RULE_EXTRACT_SCHEMA_VERSION,
    candidate_rows,
    create_batch,
    extract_clause,
    extract_source_units,
    finish_internal_run,
    persist_candidates,
    prefilter_source_units,
    source_snapshot_sha256,
)
from charter_physical_rules import (
    _normalized_name as normalized_major_name,
    derive_physical_restriction_candidates,
)
from charter_major_names import canonical_major_name
from academic_unit_resolution_store import (
    ensure_academic_unit_resolutions,
    load_academic_unit_not_offered_confirmations,
    load_current_academic_unit_resolutions,
)
from charter_rule_templates import (
    derive_candidate_rule_template,
    derive_physical_rule_templates,
)
from import_rule_extraction_candidates import (
    profile_field_catalog_text,
    validate_candidate,
)
from province_adapter import load_province_adapter
from shared_policy_catalog import load_active_shared_policy_catalog
from major_class_resolution_store import (
    ensure_major_class_resolutions,
    load_current_major_class_resolutions,
)
from major_class_resolution_recompute import (
    process_major_class_resolution_recompute_jobs_once,
)
from major_class_resolution import major_class_needs_resolution
from rule_binding_suggestions import (
    PROMPT_KEY as RULE_BINDING_SUGGEST_PROMPT_KEY,
    PROMPT_VERSION as RULE_BINDING_SUGGEST_PROMPT_VERSION,
    SCHEMA_KEY as RULE_BINDING_SUGGEST_SCHEMA_KEY,
    SCHEMA_VERSION as RULE_BINDING_SUGGEST_SCHEMA_VERSION,
    persist_binding_alias_suggestions,
    suggest_binding_aliases,
)
from rule_projection import (
    apply_confirmed_no_plan_matches,
    project_rule_template,
    projection_quality,
    projection_sha256_for_binding,
)

RULE_AUDIT_PROMPT_KEY = "m8_rule_audit"
RULE_AUDIT_PROMPT_VERSION = "v4"
RULE_AUDIT_SCHEMA_KEY = "m8_rule_audit_v1"
RULE_AUDIT_SCHEMA_VERSION = "v2"
EXTRACTION_PENDING_LOCK_NAME = "charter-extraction-pending-v1"
LEASE_TTL_SECONDS = 60
LEASE_MAX_ATTEMPTS = 3
LEASE_MAX_RUNTIME_SECONDS = 30 * 60
LEASE_TABLES = {
    "charter_rule_projection_job",
    "rule_reextraction_job",
}


def try_acquire_extraction_pending_lock(conn) -> bool:
    row = conn.execute(
        """
        SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked
        """,
        (EXTRACTION_PENDING_LOCK_NAME,),
    ).fetchone()
    return bool(row and row.get("locked"))


def release_extraction_pending_lock(conn) -> None:
    conn.execute(
        """
        SELECT pg_advisory_unlock(hashtextextended(%s, 0))
        """,
        (EXTRACTION_PENDING_LOCK_NAME,),
    )


class LeaseLostError(ValueError):
    code = "LEASE_LOST"

    def __init__(self) -> None:
        super().__init__(self.code)


def _lease_owner(worker_id: str | None) -> str:
    return (
        str(worker_id or "").strip()
        or f"worker-{os.getpid()}-{uuid4().hex[:12]}"
    )


def _lease_table(table: str) -> str:
    if table not in LEASE_TABLES:
        raise ValueError("LEASE_TABLE_UNSUPPORTED")
    return table


def expire_exhausted_leases(
    conn,
    table: str,
    *,
    max_attempts: int = LEASE_MAX_ATTEMPTS,
) -> None:
    table = _lease_table(table)
    conn.execute(
        f"""
        UPDATE {table}
        SET status = 'FAILED',
            error_message = CASE
                WHEN deadline_at IS NOT NULL
                 AND deadline_at <= clock_timestamp()
                    THEN 'LEASE_DEADLINE_EXCEEDED'
                ELSE 'LEASE_ATTEMPTS_EXHAUSTED'
            END,
            completed_at = clock_timestamp(),
            lease_owner = '',
            lease_expires_at = NULL,
            heartbeat_at = NULL
        WHERE status IN ('QUEUED', 'RUNNING')
          AND (
              attempt_count >= %s
              OR (
                  deadline_at IS NOT NULL
                  AND deadline_at <= clock_timestamp()
              )
          )
        """,
        (max_attempts,),
    )


def renew_job_lease(
    dsn: str,
    *,
    table: str,
    job: Mapping[str, Any],
    lease_seconds: int = LEASE_TTL_SECONDS,
) -> None:
    table = _lease_table(table)
    with psycopg.connect(dsn, autocommit=False) as conn:
        renewed = conn.execute(
            f"""
            UPDATE {table}
            SET lease_expires_at =
                    clock_timestamp() + (%s * INTERVAL '1 second'),
                heartbeat_at = clock_timestamp()
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
              AND (
                  deadline_at IS NULL
                  OR deadline_at > clock_timestamp()
              )
            RETURNING job_id::text
            """,
            (
                lease_seconds,
                job["job_id"],
                job["lease_owner"],
                int(job["lease_epoch"]),
            ),
        ).fetchone()
        if renewed is None:
            conn.rollback()
            raise LeaseLostError()
        conn.commit()


def fail_job_if_owned(
    dsn: str,
    *,
    table: str,
    job: Mapping[str, Any],
    error_message: str,
) -> bool:
    table = _lease_table(table)
    with psycopg.connect(dsn, autocommit=False) as conn:
        updated = conn.execute(
            f"""
            UPDATE {table}
            SET status = 'FAILED',
                error_message = %s,
                completed_at = clock_timestamp(),
                lease_owner = '',
                lease_expires_at = NULL,
                heartbeat_at = NULL
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
            RETURNING job_id::text
            """,
            (
                str(error_message)[:1000],
                job["job_id"],
                job["lease_owner"],
                int(job["lease_epoch"]),
            ),
        ).fetchone()
        conn.commit()
        return updated is not None
RULE_REEXTRACT_PROMPT_KEY = "m8_rule_reextract"
RULE_REEXTRACT_PROMPT_VERSION = "v1"
SOURCE_UNIT_REEXTRACT_CONTRACT_VERSION = "SOURCE_UNIT_REEXTRACT_V1"
REQUIRED_WORKER_ROLES = (
    "rule_extract",
    "rule_binding_suggest",
)
REQUIRED_WORKER_PROMPTS = (
    (RULE_EXTRACT_PROMPT_KEY, RULE_EXTRACT_PROMPT_VERSION),
    (SOURCE_UNIT_PROMPT_KEY, SOURCE_UNIT_PROMPT_VERSION),
    (
        SOURCE_UNIT_REEXTRACT_PROMPT_KEY,
        SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
    ),
    (RULE_REEXTRACT_PROMPT_KEY, RULE_REEXTRACT_PROMPT_VERSION),
    (
        RULE_BINDING_SUGGEST_PROMPT_KEY,
        RULE_BINDING_SUGGEST_PROMPT_VERSION,
    ),
)
REQUIRED_WORKER_SCHEMAS = (
    (RULE_EXTRACT_SCHEMA_KEY, RULE_EXTRACT_SCHEMA_VERSION),
    (SOURCE_UNIT_SCHEMA_KEY, SOURCE_UNIT_SCHEMA_VERSION),
    (
        RULE_BINDING_SUGGEST_SCHEMA_KEY,
        RULE_BINDING_SUGGEST_SCHEMA_VERSION,
    ),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--gateway", default="127.0.0.1:9001")
    parser.add_argument("--config-release-id", required=True)
    parser.add_argument("--created-by", required=True)
    parser.add_argument("--model-id", default="deepseek-flash")
    parser.add_argument(
        "--extraction-version",
        default=LEGACY_EXTRACTION_VERSION,
        help="规则抽取实现版本；未知版本失败关闭",
    )
    parser.add_argument(
        "--rollout-policy-version",
        default="",
        help="读取数据库 ACTIVE rollout policy；仅影响随后创建的新批次",
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--worker-id", default="")
    parser.add_argument(
        "--lease-seconds",
        type=int,
        default=LEASE_TTL_SECONDS,
    )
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


def validate_worker_roles(roles: set[str]) -> None:
    missing = [
        role for role in REQUIRED_WORKER_ROLES if role not in roles
    ]
    if missing:
        raise ValueError(
            "CONFIG_RELEASE_MISSING_ROLES:" + ",".join(missing)
        )


def validate_worker_prompts(prompts: set[tuple[str, str]]) -> None:
    legacy_versions = {
        SOURCE_UNIT_PROMPT_KEY: {"v5"},
        SOURCE_UNIT_REEXTRACT_PROMPT_KEY: {"v5"},
    }
    missing = []
    for key, version in REQUIRED_WORKER_PROMPTS:
        accepted = {version} | legacy_versions.get(key, set())
        if not any((key, item) in prompts for item in accepted):
            missing.append(f"{key}@{version}")
    if missing:
        raise ValueError(
            "CONFIG_RELEASE_MISSING_PROMPTS:" + ",".join(missing)
        )


def validate_worker_schemas(schemas: set[tuple[str, str]]) -> None:
    missing = [
        f"{key}@{version}"
        for key, version in REQUIRED_WORKER_SCHEMAS
        if (key, version) not in schemas
    ]
    if missing:
        raise ValueError(
            "CONFIG_RELEASE_MISSING_SCHEMAS:" + ",".join(missing)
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
        prompts = {
            (str(key), str(version))
            for key, version in conn.execute(
                """
                SELECT prompt_template_key, prompt_template_version
                FROM llm_prompt_template
                WHERE release_id = %s
                """,
                (config_release_id,),
            ).fetchall()
        }
        schemas = {
            (str(key), str(version))
            for key, version in conn.execute(
                """
                SELECT response_schema_key, response_schema_version
                FROM llm_response_schema
                WHERE release_id = %s
                """,
                (config_release_id,),
            ).fetchall()
        }
    validate_worker_roles(roles)
    validate_worker_prompts(prompts)
    validate_worker_schemas(schemas)


def chunk_text(text: str, *, max_chars: int = 600) -> list[str]:
    return [
        chunk["text"]
        for chunk in charter_chunks(text, max_chars=max_chars)
    ]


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
               artifact.content_sha256 AS parsed_text_sha256,
               structure.payload AS parse_structure,
               structure.content_sha256 AS parse_structure_sha256
        FROM charter_import_item item
        JOIN charter_revision revision
          ON revision.revision_id = item.revision_id
        JOIN charter_processing_artifact artifact
          ON artifact.revision_id = revision.revision_id
         AND artifact.artifact_kind = 'PARSED_TEXT'
         AND artifact.artifact_id = 'parsed-text-v1'
        LEFT JOIN charter_processing_artifact structure
          ON structure.revision_id = revision.revision_id
         AND structure.artifact_kind = 'PARSED_STRUCTURE'
         AND structure.artifact_id = 'parsed-structure-v1'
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
                   artifact.content_sha256 AS parsed_text_sha256,
                   structure.payload AS parse_structure,
                   structure.content_sha256 AS parse_structure_sha256
            FROM charter_import_item item
            JOIN charter_revision revision
              ON revision.revision_id = item.revision_id
            JOIN charter_processing_artifact artifact
              ON artifact.revision_id = revision.revision_id
             AND artifact.artifact_kind = 'PARSED_TEXT'
             AND artifact.artifact_id = 'parsed-text-v1'
            LEFT JOIN charter_processing_artifact structure
              ON structure.revision_id = revision.revision_id
             AND structure.artifact_kind = 'PARSED_STRUCTURE'
             AND structure.artifact_id = 'parsed-structure-v1'
            JOIN university
              ON university.id = revision.university_id
            WHERE item.import_id = %s
              AND revision.status NOT IN ('VOIDED', 'SUPERSEDED')
            ORDER BY item.item_index
            """,
            (import_id,),
        ).fetchall()


def extraction_chunks(
    item: dict[str, Any],
    chunks: list[dict[str, str]],
) -> list[dict[str, Any]]:
    return build_extraction_chunks(
        ParsedCharter(
            source_revision_id=str(item["revision_id"]),
            title=str(item.get("title") or ""),
            school_name=str(item.get("school_name") or ""),
            school_id=str(item.get("university_id") or ""),
            university_id=int(item.get("university_id") or 0),
            application_year=int(item.get("application_year") or 0),
            provinces=tuple(item.get("provinces") or ()),
            categories=tuple(item.get("categories") or ()),
            batches=tuple(item.get("batches") or ()),
            text=str(item.get("text_content") or ""),
            parse_structure=(
                item.get("parse_structure")
                if isinstance(item.get("parse_structure"), dict)
                else None
            ),
            parse_structure_sha256=str(
                item.get("parse_structure_sha256") or ""
            ),
        ),
        chunks,
    )


def load_candidate_plan(
    conn,
    item: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT plan.province, plan.year,
                   plan.category, plan.batch, plan.major_group,
                   plan.major_code, plan.major_name,
                   plan.plan_program_type,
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


def load_template_plan_rows(
    conn,
    template: dict[str, Any],
) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in conn.execute(
            """
            SELECT plan.province, plan.year,
                   plan.category, plan.batch,
                   plan.major_group, plan.major_code, plan.major_name,
                   plan.plan_program_type,
                   COALESCE(plan.tuition, catalog.tuition, 0) AS tuition,
                   COALESCE(catalog.major_note, '') AS major_note,
                   current.revision_id AS data_revision_id
            FROM enrollment_plan plan
            JOIN admission_data_current_revision current
              ON current.province = plan.province
             AND current.application_year = plan.year
             AND current.category = plan.category
             AND current.batch = plan.batch
            LEFT JOIN major catalog ON catalog.id = plan.major_id
            WHERE plan.university_id = %s
              AND plan.year = %s
            ORDER BY plan.province, plan.category, plan.batch,
                     plan.major_group, plan.major_code
            """,
            (
                template["university_id"],
                template["application_year"],
            ),
        ).fetchall()
    ]


def load_charter_text(conn, revision_id: str) -> str:
    row = conn.execute(
        """
        SELECT text_content
        FROM charter_processing_artifact
        WHERE revision_id = %s::uuid
          AND artifact_kind = 'PARSED_TEXT'
          AND artifact_id = 'parsed-text-v1'
        """,
        (revision_id,),
    ).fetchone()
    return str(row["text_content"] or "") if row else ""


def template_major_class_names(
    template: dict[str, Any],
    plan_rows: list[dict[str, Any]],
) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in (
        template.get("source_major_names")
        or template.get("major_names")
        or []
    ):
        name = canonical_major_name(value)
        if (
            not name.endswith("类")
            or name in seen
        ):
            continue
        if not major_class_needs_resolution(
            class_name=name,
            plan_rows=plan_rows,
        ):
            continue
        seen.add(name)
        result.append(name)
    return result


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


def load_published_extraction_skill(conn) -> str:
    row = conn.execute(
        """
        SELECT content
        FROM rule_extraction_skill_version
        WHERE status = 'PUBLISHED'
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    return str(row["content"]) if row else ""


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


def find_resumable_extraction_batch(
    dsn: str,
    *,
    snapshot_sha256: str,
    prompt_key: str,
    prompt_version: str,
    schema_key: str,
    schema_version: str,
    model_id: str,
    rollout_policy_version: str,
    rollout_role: str,
    shadow_of_batch_id: str,
    batch_concurrency: int = 1,
) -> tuple[str, str, str] | None:
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        rows = conn.execute(
            """
            SELECT batch_id::text, prompt_template_key,
                   prompt_template_version, response_schema_key,
                   response_schema_version, model_id,
                   COALESCE(rollout_policy_version, '') AS rollout_policy_version,
                   rollout_role,
                   COALESCE(shadow_of_batch_id::text, '') AS shadow_of_batch_id,
                   batch_concurrency
            FROM rule_extraction_batch
            WHERE status = 'EXTRACTING'
              AND source_snapshot_sha256 = %s
            ORDER BY created_at, batch_id
            FOR UPDATE
            """,
            (snapshot_sha256,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            raise ValueError(
                "RULE_EXTRACTION_RESUME_AMBIGUOUS"
            )
        batch = rows[0]
        batch_id = str(batch["batch_id"])
        expected = (
            prompt_key,
            prompt_version,
            schema_key,
            schema_version,
            model_id,
            rollout_policy_version,
            rollout_role,
            shadow_of_batch_id,
            validate_batch_concurrency(batch_concurrency),
        )
        actual = (
            str(batch["prompt_template_key"]),
            str(batch["prompt_template_version"]),
            str(batch["response_schema_key"]),
            str(batch["response_schema_version"]),
            str(batch["model_id"]),
            str(batch["rollout_policy_version"] or ""),
            str(batch["rollout_role"]),
            str(batch["shadow_of_batch_id"] or ""),
            int(batch["batch_concurrency"]),
        )
        if actual != expected:
            message = (
                "RULE_EXTRACTION_RESUME_IDENTITY_MISMATCH:"
                + batch_id
            )
            conn.execute(
                """
                UPDATE rule_extraction_batch
                SET status = 'FAILED',
                    completed_at = NOW(),
                    error_message = %s
                WHERE batch_id = %s::uuid
                """,
                (message, batch_id),
            )
            conn.commit()
            raise ValueError(message)
        run = conn.execute(
            """
            SELECT run_id::text, session_id::text
            FROM run
            WHERE task_input->>'batch_id' = %s
              AND state = 'RUNNING'
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (batch_id,),
        ).fetchone()
        if run is None:
            message = (
                "RULE_EXTRACTION_RESUME_RUN_MISSING:"
                + batch_id
            )
            conn.execute(
                """
                UPDATE rule_extraction_batch
                SET status = 'FAILED',
                    completed_at = NOW(),
                    error_message = %s
                WHERE batch_id = %s::uuid
                """,
                (message, batch_id),
            )
            conn.commit()
            raise ValueError(message)
        conn.commit()
        return (
            batch_id,
            str(run["session_id"]),
            str(run["run_id"]),
        )


def is_rule_extract_schema_rejection(error: grpc.RpcError) -> bool:
    return (
        error.code() == grpc.StatusCode.FAILED_PRECONDITION
        and "response schema" in str(error.details())
    )


def is_rule_extract_output_truncation(error: grpc.RpcError) -> bool:
    details = str(error.details() or "")
    return (
        error.code() == grpc.StatusCode.FAILED_PRECONDITION
        and (
            "RULE_MODEL_OUTPUT_TRUNCATED" in details
            or "模型输出达到长度上限" in details
        )
    )


def is_rule_extract_output_limit_rejection(
    error: grpc.RpcError,
    request: RuleModelBatchRequest,
) -> bool:
    if (
        error.code() != grpc.StatusCode.INVALID_ARGUMENT
        or int(getattr(request, "max_tokens", 0) or 0)
        <= RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS
    ):
        return False
    details = str(error.details() or "")
    return (
        "供应商拒绝请求参数" in details
        or "max_tokens 超过角色上限" in details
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
    config_release_id: str,
    chunks: list[dict[str, Any]],
) -> None:
    payload = {
        "config_release_id": config_release_id,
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
                'config_release_id', %s::text,
                'rule_extraction_batch_id', %s::text
            )
        )
        """,
        (
            item["import_id"],
            item["revision_id"],
            config_release_id,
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
    extraction_skill: str = "",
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
            "context_text": str(chunk.get("context_text") or ""),
            "extraction_skill": str(extraction_skill or ""),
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
    current_source = "".join(str(chunk["text"]).split())
    valid_findings = []
    outside_source = 0
    for finding in findings:
        if (
            not isinstance(finding, dict)
            or not str(finding.get("kind") or "").strip()
            or not str(finding.get("source_quote") or "").strip()
            or not str(finding.get("reason") or "").strip()
        ):
            raise ValueError("rule_audit returned an invalid finding")
        source_quote = "".join(
            str(finding["source_quote"]).split()
        )
        if source_quote in current_source:
            valid_findings.append(finding)
        else:
            outside_source += 1
    if outside_source > 0:
        status = "UNKNOWN"
    elif valid_findings and status == "COMPLETE":
        status = "INCOMPLETE"
    review_note = str(result.get("review_note") or "")
    if outside_source > 0:
        boundary_note = (
            f"{outside_source} 条审计引用不在当前条款原文内，"
            "上下文不能作为独立规则证据"
        )
        review_note = "; ".join(
            part for part in (review_note, boundary_note) if part
        )
    return {
        "status": status,
        "findings": valid_findings,
        "review_note": review_note,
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
                special_plan_names, v1_scope_exclusions,
                academic_unit_names,
                source_scope_basis, source_major_names,
                excluded_major_selectors, all_majors_explicit,
                source_scope_evidence,
                applicability_mode, applicable_provinces,
                excluded_provinces,
                created_by
            ) VALUES (
                %s, %s, %s, %s::uuid, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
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
                template.get("special_plan_names") or [],
                Jsonb(template.get("v1_scope_exclusions") or []),
                template.get("academic_unit_names") or [],
                template.get(
                    "source_scope_basis",
                    template.get("scope_basis", ""),
                ),
                template.get("source_major_names")
                or template.get("major_names")
                or [],
                template.get("excluded_major_selectors") or [],
                bool(template.get("all_majors_explicit")),
                Jsonb(template.get("source_scope_evidence") or []),
                template.get(
                    "applicability_mode",
                    "ALL_PLAN_PROVINCES",
                ),
                template.get("applicable_provinces") or [],
                template.get("excluded_provinces") or [],
                created_by,
            ),
        )


def _persist_major_class_projection_version(
    conn,
    binding: Mapping[str, Any],
) -> str:
    resolution_ids = [
        str(value)
        for value in binding.get("major_class_resolution_ids") or []
        if str(value).strip()
    ]
    unresolved_names = [
        str(value)
        for value in binding.get("unresolved_major_class_names") or []
        if str(value).strip()
    ]
    diagnostics = list(binding.get("major_class_diagnostics") or [])
    projection_sha256 = str(binding.get("projection_sha256") or "").strip()
    if (
        not projection_sha256
        or not (resolution_ids or unresolved_names or diagnostics)
    ):
        return ""
    dependency_hashes: dict[str, str] = {}
    if resolution_ids:
        rows = conn.execute(
            """
            SELECT resolution_id::text, dependency_sha256::text
            FROM major_class_definition_dependency
            WHERE resolution_id = ANY(%s::uuid[])
            ORDER BY resolution_id
            """,
            (resolution_ids,),
        ).fetchall()
        dependency_hashes = {
            str(
                row["resolution_id"]
                if isinstance(row, Mapping)
                else row[0]
            ): str(
                row["dependency_sha256"]
                if isinstance(row, Mapping)
                else row[1]
            )
            for row in rows
        }
    row = conn.execute(
        """
        INSERT INTO major_class_projection_version (
            projection_sha256, rule_set_id, template_id,
            data_revision_id, application_year,
            province, category, batch,
            major_class_resolution_ids,
            major_class_dependency_sha256s,
            plan_snapshot_sha256, dependency_sha256,
            matched_offers, unresolved_major_class_names,
            major_class_diagnostics, binding_status,
            quality_status, blocking_reason
        ) VALUES (
            %s, %s::uuid, %s, %s, %s, %s, %s, %s,
            %s::uuid[], %s::text[],
            %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (
            rule_set_id, template_id, data_revision_id, application_year,
            province, category, batch, projection_sha256
        ) DO NOTHING
        RETURNING projection_version_id::text
        """,
        (
            projection_sha256,
            binding["rule_set_id"],
            binding["template_id"],
            binding["data_revision_id"],
            binding["application_year"],
            binding["province"],
            binding["category"],
            binding["batch"],
            resolution_ids,
            [
                dependency_hashes.get(resolution_id, "")
                for resolution_id in resolution_ids
            ],
            str(binding.get("plan_snapshot_sha256") or ""),
            str(binding.get("dependency_sha256") or ""),
            Jsonb(binding.get("matched_offers", [])),
            unresolved_names,
            Jsonb(diagnostics),
            str(binding.get("status") or ""),
            str(binding.get("quality_status") or ""),
            str(binding.get("blocking_reason") or ""),
        ),
    ).fetchone()
    if row is not None:
        return str(
            row["projection_version_id"]
            if isinstance(row, Mapping)
            else row[0]
        )
    existing = conn.execute(
        """
        SELECT projection_version_id::text
        FROM major_class_projection_version
        WHERE rule_set_id = %s::uuid
          AND template_id = %s
          AND data_revision_id = %s
          AND application_year = %s
          AND province = %s
          AND category = %s
          AND batch = %s
          AND projection_sha256 = %s
        """,
        (
            binding["rule_set_id"],
            binding["template_id"],
            binding["data_revision_id"],
            binding["application_year"],
            binding["province"],
            binding["category"],
            binding["batch"],
            projection_sha256,
        ),
    ).fetchone()
    return (
        str(
            existing["projection_version_id"]
            if isinstance(existing, Mapping)
            else existing[0]
        )
        if existing is not None
        else ""
    )


def persist_rule_template_binding(
    dsn: str,
    binding: dict[str, Any],
    *,
    conn=None,
) -> str:
    if conn is None:
        with psycopg.connect(dsn, autocommit=False) as owned:
            binding_id = persist_rule_template_binding(
                dsn,
                binding,
                conn=owned,
            )
            owned.commit()
            return binding_id
    with nullcontext(conn) as conn:
        conn.execute(
            """
            UPDATE rule_province_activation
            SET status = 'SUSPENDED',
                suspended_at = clock_timestamp(),
                activated_at = NULL,
                activated_by = NULL,
                activation_reason = 'PROJECTION_CHANGED',
                updated_at = clock_timestamp()
            WHERE %s::text = ANY(rule_set_ids)
              AND province = %s
              AND application_year = %s
              AND status = 'ACTIVE'
              AND EXISTS (
                  SELECT 1
                  FROM rule_template_plan_binding existing
                  WHERE existing.template_id = %s
                    AND existing.rule_set_id = %s::uuid
                    AND existing.province = %s
                    AND existing.application_year = %s
                    AND existing.category = %s
                    AND existing.batch = %s
                    AND existing.dependency_sha256
                        IS DISTINCT FROM %s
              )
            """,
            (
                binding["rule_set_id"],
                binding["province"],
                binding["application_year"],
                binding["template_id"],
                binding["rule_set_id"],
                binding["province"],
                binding["application_year"],
                binding["category"],
                binding["batch"],
                binding.get("dependency_sha256"),
            ),
        )
        projection_version_id = (
            _persist_major_class_projection_version(conn, binding)
        )
        binding_row = conn.execute(
            """
            INSERT INTO rule_template_plan_binding (
                template_id, rule_set_id, data_revision_id,
                province, application_year,
                category, batch, status, matched_offers,
                missing_major_names, ambiguous_major_names, notes,
                adapter_version, adapter_sha256,
                plan_snapshot_sha256, dependency_sha256,
                projection_sha256, quality_status,
                sample_status, blocking_reason,
                major_class_resolution_ids,
                unresolved_major_class_names,
                major_class_diagnostics,
                academic_unit_resolution_ids,
                unresolved_academic_unit_names,
                academic_unit_diagnostics,
                major_class_projection_version_id,
                projected_at
            ) VALUES (
                %s, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s::uuid[],
                %s, %s, %s::uuid[], %s, %s,
                NULLIF(%s, '')::uuid,
                CASE WHEN %s::text IS NULL
                     THEN NULL
                     ELSE clock_timestamp()
                END
            )
            ON CONFLICT (
                template_id, rule_set_id, data_revision_id, province,
                application_year, category, batch
            ) DO UPDATE SET
                status = EXCLUDED.status,
                matched_offers = EXCLUDED.matched_offers,
                missing_major_names = EXCLUDED.missing_major_names,
                ambiguous_major_names = EXCLUDED.ambiguous_major_names,
                notes = EXCLUDED.notes,
                adapter_version = EXCLUDED.adapter_version,
                adapter_sha256 = EXCLUDED.adapter_sha256,
                plan_snapshot_sha256 = EXCLUDED.plan_snapshot_sha256,
                dependency_sha256 = EXCLUDED.dependency_sha256,
                projection_sha256 = EXCLUDED.projection_sha256,
                quality_status = EXCLUDED.quality_status,
                sample_status = EXCLUDED.sample_status,
                blocking_reason = EXCLUDED.blocking_reason,
                major_class_resolution_ids =
                    EXCLUDED.major_class_resolution_ids,
                unresolved_major_class_names =
                    EXCLUDED.unresolved_major_class_names,
                major_class_diagnostics =
                    EXCLUDED.major_class_diagnostics,
                academic_unit_resolution_ids =
                    EXCLUDED.academic_unit_resolution_ids,
                unresolved_academic_unit_names =
                    EXCLUDED.unresolved_academic_unit_names,
                academic_unit_diagnostics =
                    EXCLUDED.academic_unit_diagnostics,
                major_class_projection_version_id =
                    EXCLUDED.major_class_projection_version_id,
                projected_at = EXCLUDED.projected_at
            RETURNING binding_id::text
            """,
            (
                binding["template_id"],
                binding["rule_set_id"],
                binding["data_revision_id"],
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
                        "scope_basis": binding.get(
                            "scope_basis",
                            "",
                        ),
                        "special_plan_names": binding.get(
                            "special_plan_names",
                            [],
                        ),
                        "special_plan_match_status": binding.get(
                            "special_plan_match_status",
                            "",
                        ),
                        "special_plan_not_offered_confirmed": bool(
                            binding.get(
                                "special_plan_not_offered_confirmed"
                            )
                        ),
                        "academic_unit_names": binding.get(
                            "academic_unit_names",
                            [],
                        ),
                        "academic_unit_not_offered_names": binding.get(
                            "academic_unit_not_offered_names",
                            [],
                        ),
                    }
                ),
                binding["adapter_version"],
                binding["adapter_sha256"],
                binding.get("plan_snapshot_sha256"),
                binding.get("dependency_sha256"),
                binding.get("projection_sha256"),
                binding.get("quality_status", "PENDING"),
                binding.get("sample_status", "NOT_REQUIRED"),
                binding.get("blocking_reason", ""),
                binding.get("major_class_resolution_ids", []),
                binding.get("unresolved_major_class_names", []),
                Jsonb(binding.get("major_class_diagnostics", [])),
                binding.get("academic_unit_resolution_ids", []),
                binding.get("unresolved_academic_unit_names", []),
                Jsonb(binding.get("academic_unit_diagnostics", [])),
                projection_version_id,
                binding.get("projection_sha256"),
            ),
        ).fetchone()
        binding_id = str(
            binding_row["binding_id"]
            if isinstance(binding_row, Mapping)
            else binding_row[0]
        )
        for cluster in binding.get("exception_clusters") or []:
            conn.execute(
                """
                INSERT INTO rule_binding_exception_cluster (
                    cluster_id, data_revision_id, province,
                    application_year,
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
                    binding["data_revision_id"],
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
        return binding_id


def refresh_rule_set_advisory_bindings(
    dsn: str,
    rule_set_id: str,
) -> int:
    """Materialize approved named-major advisories for the current data."""
    inserted = 0
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        advisories = conn.execute(
            """
            SELECT advisory.advisory_id::text,
                   advisory.major_names,
                   advisory.content_sha256::text,
                   revision.university_id,
                   revision.application_year,
                   ruleset.selected_provinces
            FROM charter_rule_set_advisory member
            JOIN charter_rule_set ruleset
              ON ruleset.rule_set_id = member.rule_set_id
            JOIN eligibility_advisory advisory
              ON advisory.advisory_id = member.advisory_id
            JOIN charter_revision revision
              ON revision.revision_id = advisory.revision_id
            WHERE member.rule_set_id = %s::uuid
              AND advisory.review_status = 'APPROVED'
              AND advisory.scope_basis = 'NAMED_MAJORS'
            ORDER BY advisory.advisory_id
            """,
            (rule_set_id,),
        ).fetchall()
        for advisory in advisories:
            plans = conn.execute(
                """
                SELECT DISTINCT
                       plan.province, plan.year, plan.category,
                       plan.batch, plan.major_group, plan.major_code,
                       plan.major_name,
                       current.revision_id AS data_revision_id
                FROM enrollment_plan plan
                JOIN admission_data_current_revision current
                  ON current.province = plan.province
                 AND current.application_year = plan.year
                 AND current.category = plan.category
                 AND current.batch = plan.batch
                WHERE plan.university_id = %s
                  AND plan.year = %s
                  AND plan.province = ANY(%s::text[])
                  AND plan.major_name = ANY(%s::text[])
                  AND plan.plan_program_type = 'NORMAL'
                ORDER BY plan.province, plan.category, plan.batch,
                         plan.major_group, plan.major_code
                """,
                (
                    int(advisory["university_id"]),
                    int(advisory["application_year"]),
                    list(advisory["selected_provinces"]),
                    list(advisory["major_names"]),
                ),
            ).fetchall()
            for plan in plans:
                dependency = json.dumps(
                    {
                        "version": "eligibility-advisory-binding-v1",
                        "advisory_sha256": str(
                            advisory["content_sha256"]
                        ),
                        "province": str(plan["province"]),
                        "application_year": int(plan["year"]),
                        "category": str(plan["category"]),
                        "batch": str(plan["batch"]),
                        "major_group": str(plan["major_group"]),
                        "major_code": str(plan["major_code"]),
                        "major_name": str(plan["major_name"]),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                dependency_sha256 = hashlib.sha256(
                    dependency.encode("utf-8")
                ).hexdigest()
                cursor = conn.execute(
                    """
                    INSERT INTO eligibility_advisory_binding (
                        advisory_binding_id, rule_set_id, advisory_id,
                        data_revision_id, province, application_year,
                        category, batch, major_group, major_code,
                        major_name, dependency_sha256
                    ) VALUES (
                        %s::uuid, %s::uuid, %s::uuid, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        str(uuid4()),
                        rule_set_id,
                        str(advisory["advisory_id"]),
                        str(plan["data_revision_id"]),
                        str(plan["province"]),
                        int(plan["year"]),
                        str(plan["category"]),
                        str(plan["batch"]),
                        str(plan["major_group"]),
                        str(plan["major_code"]),
                        str(plan["major_name"]),
                        dependency_sha256,
                    ),
                )
                inserted += max(cursor.rowcount, 0)
        conn.commit()
    return inserted


def attach_rule_template_bindings(
    candidates: list[dict[str, Any]],
    templates: list[dict[str, Any]],
    bindings: list[dict[str, Any]],
) -> None:
    template_by_condition = {
        template["condition"]: template["template_id"]
        for template in templates
    }
    binding_by_condition_province_category = {
        (
            binding["condition"],
            binding["province"],
            binding["category"],
        ): binding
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
        scope = rule.get("scope") or {}
        province = str(scope.get("province") or "")
        category = str(scope.get("category") or "")
        if condition is None:
            continue
        candidate["rule_template_id"] = template_by_condition.get(condition)
        binding = binding_by_condition_province_category.get(
            (condition, province, category)
        )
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


def _province_adapter_for_binding(
    province: str,
    application_year: int,
):
    if not province or application_year <= 0:
        return None, ""
    try:
        return load_province_adapter(province, application_year), ""
    except ValueError as exc:
        missing_prefix = "PROVINCE_ADAPTER_MISSING:"
        if str(exc).startswith(missing_prefix):
            return (
                None,
                f"PROVINCE_BINDING_DEFERRED:{province}:{application_year}",
            )
        raise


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
    return _province_adapter_for_binding(province, application_year)


def load_binding_alias_resolutions(
    conn,
    *,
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
        JOIN admission_data_current_revision current
          ON current.revision_id = cluster.data_revision_id
         AND current.province = cluster.province
         AND current.application_year = cluster.application_year
         AND current.category = cluster.category
         AND current.batch = cluster.batch
        WHERE cluster.province = %s
          AND cluster.application_year = %s
          AND cluster.status = 'RESOLVED'
          AND resolution.resolution_kind = 'ALIAS_TO_MAJOR'
        ORDER BY cluster.cluster_id
        """,
        (province, int(application_year)),
    ).fetchall()
    aliases: dict[str, str] = {}
    for row in rows:
        if isinstance(row, Mapping):
            source = row.get("source_major_name")
            target = row.get("target_major_name")
        else:
            source, target = row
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


def load_confirmed_no_plan_matches(
    conn,
    *,
    province: str,
    application_year: int,
    category: str,
    batch: str,
) -> set[tuple[str, str]]:
    rows = conn.execute(
        """
            SELECT cluster.kind, cluster.source_major_name
            FROM rule_binding_exception_cluster cluster
            JOIN rule_binding_exception_resolution resolution
              ON resolution.cluster_id = cluster.cluster_id
            JOIN admission_data_current_revision current
              ON current.revision_id = cluster.data_revision_id
             AND current.province = cluster.province
             AND current.application_year = cluster.application_year
             AND current.category = cluster.category
             AND current.batch = cluster.batch
            WHERE cluster.province = %s
              AND cluster.application_year = %s
              AND cluster.category = %s
              AND cluster.batch = %s
              AND cluster.status = 'RESOLVED'
              AND resolution.resolution_kind = 'NO_PLAN_MATCH_CONFIRMED'
            """,
            (
                province,
                int(application_year),
                category,
                batch,
            ),
        ).fetchall()
    return {
        (str(row["kind"]), str(row["source_major_name"]))
        for row in rows
    }


def load_confirmed_special_plan_not_offered_revisions(
    conn,
    *,
    rule_set_id: str,
    template_id: str,
    application_year: int,
) -> set[str]:
    rows = conn.execute(
        """
        SELECT confirmation.data_revision_id
        FROM rule_special_plan_not_offered_confirmation confirmation
        JOIN admission_data_current_revision current
          ON current.revision_id = confirmation.data_revision_id
         AND current.province = confirmation.province
         AND current.application_year =
             confirmation.application_year
        WHERE confirmation.rule_set_id = %s::uuid
          AND confirmation.template_id = %s
          AND confirmation.application_year = %s
        """,
        (rule_set_id, template_id, int(application_year)),
    ).fetchall()
    return {
        str(
            row["data_revision_id"]
            if isinstance(row, Mapping)
            else row[0]
        )
        for row in rows
    }


def projection_adapter_loader(dsn: str):
    def load(province: str, application_year: int):
        adapter = load_province_adapter(province, application_year)
        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            aliases = load_binding_alias_resolutions(
                conn,
                province=province,
                application_year=application_year,
            )
        return adapter.with_major_aliases(aliases)

    return load


_SCHEMA_INVALID_UNIT_IDS = re.compile(
    r"\s*\[invalid_unit_ids=([a-z0-9_,]+)\]\s*$"
)


def schema_rejection_message(
    details: str,
) -> tuple[str, tuple[str, ...]]:
    message = str(details or "")
    match = _SCHEMA_INVALID_UNIT_IDS.search(message)
    if match is None:
        return message, ()
    invalid_ids = tuple(
        item
        for item in match.group(1).split(",")
        if item
    )
    return message[:match.start()].strip(), invalid_ids


class GatewayRuleModelAdapter:
    def __init__(
        self,
        stub,
        *,
        batch_id: str,
        config_release_id: str,
        session_id: str,
        run_id: str,
    ) -> None:
        self._stub = stub
        self._batch_id = batch_id
        self._config_release_id = config_release_id
        self._session_id = session_id
        self._run_id = run_id

    def extract(self, request: RuleModelRequest) -> dict[str, Any]:
        chunk = {
            "chunk_id": request.legacy_chunk_id,
            "issuer": request.school_name,
            "application_year": request.application_year,
            "section_path": request.section_path,
            "context_text": request.context_text,
            "text": request.source_text,
            "text_sha256": request.source_sha256,
            "document_type": "charter",
        }
        try:
            return extract_clause(
                self._stub,
                batch_id=self._batch_id,
                config_release_id=self._config_release_id,
                session_id=self._session_id,
                run_id=self._run_id,
                chunk=chunk,
                profile_fields=dict(request.profile_fields),
                candidate_plan_text=request.candidate_plan_text,
                extraction_skill=request.extraction_skill,
            )
        except grpc.RpcError as error:
            if is_rule_extract_output_truncation(error):
                raise RuleModelOutputTruncated(
                    str(error.details())
                ) from error
            if is_rule_extract_schema_rejection(error):
                message, invalid_unit_ids = schema_rejection_message(
                    error.details()
                )
                raise RuleModelSchemaRejected(
                    message,
                    invalid_unit_ids=invalid_unit_ids,
                ) from error
            raise

    def extract_units(
        self,
        request: RuleModelBatchRequest,
    ) -> dict[str, Any]:
        try:
            return extract_source_units(
                self._stub,
                batch_id=self._batch_id,
                config_release_id=self._config_release_id,
                session_id=self._session_id,
                run_id=self._run_id,
                request=request,
            )
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
                raise RuleModelTimeout(str(error.details())) from error
            if error.code() == grpc.StatusCode.UNAVAILABLE:
                raise RuleModelUnavailable(str(error.details())) from error
            if error.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
                raise RuleModelRateLimited(str(error.details())) from error
            if is_rule_extract_output_truncation(error):
                raise RuleModelOutputTruncated(
                    str(error.details())
                ) from error
            if is_rule_extract_schema_rejection(error):
                message, invalid_unit_ids = schema_rejection_message(
                    error.details()
                )
                raise RuleModelSchemaRejected(
                    message,
                    invalid_unit_ids=invalid_unit_ids,
                ) from error
            if is_rule_extract_output_limit_rejection(error, request):
                raise RuleModelOutputLimitUnavailable(
                    str(error.details())
                ) from error
            raise
        except ValueError as error:
            if "RULE_MODEL_OUTPUT_TRUNCATED" in str(error):
                raise RuleModelOutputTruncated(str(error)) from error
            if "structured output" in str(error):
                raise RuleModelOutputMalformed(str(error)) from error
            raise

    def prefilter_units(
        self,
        request,
    ) -> dict[str, Any]:
        try:
            return prefilter_source_units(
                self._stub,
                batch_id=self._batch_id,
                config_release_id=self._config_release_id,
                session_id=self._session_id,
                run_id=self._run_id,
                request=request,
            )
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
                raise RuleModelTimeout(str(error.details())) from error
            if error.code() == grpc.StatusCode.UNAVAILABLE:
                raise RuleModelUnavailable(str(error.details())) from error
            if error.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
                raise RuleModelRateLimited(str(error.details())) from error
            if is_rule_extract_schema_rejection(error):
                message, invalid_unit_ids = schema_rejection_message(
                    error.details()
                )
                raise RuleModelSchemaRejected(
                    message,
                    invalid_unit_ids=invalid_unit_ids,
                ) from error
            raise
        except ValueError as error:
            if "RULE_PREFILTER_OUTPUT_TRUNCATED" in str(error):
                raise RuleModelOutputTruncated(str(error)) from error
            if "structured output" in str(error):
                raise RuleModelOutputMalformed(str(error)) from error
            raise


def is_retryable_infrastructure_exception(
    error: Exception | None,
) -> bool:
    return isinstance(
        error,
        (
            RuleModelInfrastructureError,
            grpc.RpcError,
            psycopg.OperationalError,
            psycopg.InterfaceError,
        ),
    )


def is_retryable_infrastructure_failure(failure) -> bool:
    if failure is None:
        return False
    if is_retryable_infrastructure_exception(
        getattr(failure, "cause", None)
    ):
        return True
    return str(getattr(failure, "code", "")) in {
        "RULE_MODEL_INFRASTRUCTURE_ERROR",
        "RULE_MODEL_TRANSPORT_ERROR",
        "RULE_MODEL_TIMEOUT",
        "RULE_MODEL_UNAVAILABLE",
        "RULE_MODEL_RATE_LIMITED",
    }


def process_charter_batch(
    dsn: str,
    pending: list[dict[str, Any]],
    *,
    stub,
    config_release_id: str,
    created_by: str,
    model_id: str,
    extraction_version: str = LEGACY_EXTRACTION_VERSION,
    rollout_policy_version: str = "",
    rollout_role: str = "CONTROL",
    shadow_of_batch_id: str = "",
    batch_concurrency: int = 1,
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    ),
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
    prefilter_max_units_per_request: int = 12,
    prefilter_repack_enabled: bool = False,
    expected_extraction_skill_sha256: str = "",
    prompt_version: str = "",
    schema_version: str = "",
    unitization_version: str = "",
    hard_cue_inventory_version: str = "",
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    selected_extraction = resolve_extraction_version(extraction_version)
    clause_context_max_input_chars = (
        normalize_clause_context_max_input_chars(
            clause_context_max_input_chars,
        )
    )
    resolved_batch_concurrency = validate_batch_concurrency(
        batch_concurrency
    )
    resolved_prefilter_mode = validate_prefilter_mode(
        prefilter_mode
    )
    is_source_unit_extraction = (
        selected_extraction.extraction_version
        in SOURCE_UNIT_EXTRACTION_VERSIONS
    )
    uses_complete_clause_contexts = requires_complete_clause_contexts(
        selected_extraction.extraction_version
    )
    resolved_prefilter_prompt_version = prefilter_prompt_version
    resolved_prefilter_schema_version = prefilter_schema_version
    resolved_prefilter_route_version = prefilter_route_version
    if (
        uses_complete_clause_contexts
        and resolved_prefilter_mode != PREFILTER_MODE_DISABLED
    ):
        resolved_prefilter_prompt_version = (
            resolved_prefilter_prompt_version
            or RULE_PREFILTER_PROMPT_VERSION_V5
        )
        resolved_prefilter_schema_version = (
            resolved_prefilter_schema_version
            or RULE_PREFILTER_SCHEMA_VERSION_V2
        )
        resolved_prefilter_route_version = (
            resolved_prefilter_route_version
            or RULE_PREFILTER_ROUTE_VERSION
        )
        if not context_prefilter_contract_matches(
            prompt_version=resolved_prefilter_prompt_version,
            schema_version=resolved_prefilter_schema_version,
        ):
            raise ValueError(
                "RULE_PREFILTER_CONTEXT_CONTRACT_MISMATCH"
            )
    resolved_prompt_key = (
        SOURCE_UNIT_PROMPT_KEY
        if is_source_unit_extraction
        else RULE_EXTRACT_PROMPT_KEY
    )
    resolved_prompt_version = (
        (
            prompt_version
            or (
                clause_context_prompt_version_for(
                    selected_extraction.extraction_version
                )
                if uses_complete_clause_contexts
                else SOURCE_UNIT_PROMPT_VERSION
            )
        )
        if is_source_unit_extraction
        else RULE_EXTRACT_PROMPT_VERSION
    )
    resolved_schema_key = (
        (
            SOURCE_UNIT_SCHEMA_KEY_V9
            if uses_complete_clause_contexts
            else SOURCE_UNIT_SCHEMA_KEY
        )
        if is_source_unit_extraction
        else RULE_EXTRACT_SCHEMA_KEY
    )
    resolved_schema_version = (
        (schema_version or SOURCE_UNIT_SCHEMA_VERSION)
        if is_source_unit_extraction
        else RULE_EXTRACT_SCHEMA_VERSION
    )
    if uses_complete_clause_contexts and not (
        clause_context_contract_matches(
            prompt_version=resolved_prompt_version,
            schema_key=resolved_schema_key,
            extraction_version=selected_extraction.extraction_version,
        )
    ):
        raise ValueError(
            "SOURCE_UNIT_CONTEXT_CONTRACT_MISMATCH"
        )
    prepared_items = []
    initial_failures = []
    for item in pending:
        chunks = charter_chunks(item["text_content"] or "")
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
    snapshot = (
        parsed_charter_snapshot_sha256(
            [prepared["item"] for prepared in prepared_items]
        )
        if selected_extraction.extraction_version
        in SOURCE_UNIT_EXTRACTION_VERSIONS
        else source_snapshot_sha256(all_chunk_rows)
    )
    binding_deferred_reasons: list[str] = []
    try:
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            shared_policy_catalog = (
                load_active_shared_policy_catalog(conn)
            )
            profile_fields = load_profile_fields(
                conn,
                config_release_id,
            )
            extraction_skill = load_published_extraction_skill(conn)
            expected_skill = expected_extraction_skill_sha256.strip()
            if expected_skill and expected_skill != "0" * 64:
                if sha256_text(extraction_skill) != expected_skill:
                    raise ValueError(
                        "RULE_EXTRACTION_POLICY_SKILL_MISMATCH"
                    )
            prepared_context = []
            for prepared in prepared_items:
                (
                    province_adapter,
                    binding_deferred_reason,
                ) = _province_adapter_for_prepared(prepared)
                if binding_deferred_reason:
                    binding_deferred_reasons.append(
                        binding_deferred_reason
                    )
                    plan_rows, candidate_plan_text = [], ""
                else:
                    plan_rows, candidate_plan_text = load_candidate_plan(
                        conn,
                        prepared["item"],
                    )
                if province_adapter is not None:
                    province = province_adapter.province
                    province_adapter = province_adapter.with_major_aliases(
                        load_binding_alias_resolutions(
                            conn,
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
                        "binding_deferred_reason": (
                            binding_deferred_reason or ""
                        ),
                    }
                )
            conn.commit()
        if not profile_fields:
            raise ValueError("PROFILE_FIELD_CATALOG_EMPTY")

        existing_batch = None
        if is_source_unit_extraction:
            existing_batch = find_resumable_extraction_batch(
                dsn,
                snapshot_sha256=snapshot,
                prompt_key=resolved_prompt_key,
                prompt_version=resolved_prompt_version,
                schema_key=resolved_schema_key,
                schema_version=resolved_schema_version,
                model_id=model_id,
                rollout_policy_version=rollout_policy_version,
                rollout_role=rollout_role,
                shadow_of_batch_id=shadow_of_batch_id,
                batch_concurrency=resolved_batch_concurrency,
            )
        if existing_batch is not None:
            extraction_batch_id, session_id, run_id = (
                existing_batch
            )
        else:
            extraction_batch_id, session_id, run_id = create_batch(
                dsn,
                config_release_id=config_release_id,
                snapshot_sha256=snapshot,
                model_id=model_id,
                created_by=created_by,
                prompt_key=resolved_prompt_key,
                prompt_version=resolved_prompt_version,
                schema_key=resolved_schema_key,
                schema_version=resolved_schema_version,
                rollout_policy_version=rollout_policy_version,
                rollout_role=rollout_role,
                shadow_of_batch_id=shadow_of_batch_id,
                batch_concurrency=resolved_batch_concurrency,
            )
    except Exception as exc:
        if (
            is_source_unit_extraction
            and is_retryable_infrastructure_exception(exc)
        ):
            failure_code = str(
                getattr(exc, "code", "")
                or "RULE_MODEL_INFRASTRUCTURE_ERROR"
            )
            failure_message = str(exc)[:1000]
            return {
                "processed": 0,
                "results": [],
                "failures": [
                    {
                        "code": failure_code,
                        "message": failure_message,
                        "retryable": True,
                    }
                ],
                "retryable_failure": True,
            }
        failure = f"EXTRACTION_ABORTED: {exc}"
        for prepared in prepared_items:
            mark_failed(
                dsn,
                item=prepared["item"],
                error=failure,
            )
        raise
    results = []
    failures = list(initial_failures)
    outstanding_items = [
        prepared["item"]
        for prepared in prepared_context
    ]
    checkpoint_store = (
        PostgresRuleExtractionCheckpointStore(dsn)
        if is_source_unit_extraction
        else None
    )
    progress_reporter = (
        PostgresRuleExtractionProgressReporter(dsn)
        if is_source_unit_extraction
        else None
    )
    initial_batch_index_offset = 0
    try:
        for prepared in prepared_context:
            item = prepared["item"]
            if progress_reporter is not None:
                progress_reporter.record_running(
                    batch_id=extraction_batch_id
                )
            model_adapter = GatewayRuleModelAdapter(
                stub,
                batch_id=extraction_batch_id,
                config_release_id=config_release_id,
                session_id=session_id,
                run_id=run_id,
            )
            extraction_result = selected_extraction.extractor.extract(
                CharterRuleExtractionRequest(
                    charter=ParsedCharter(
                        source_revision_id=item["revision_id"],
                        title=str(item.get("title") or ""),
                        school_name=str(item.get("school_name") or ""),
                        school_id=str(item.get("university_id") or ""),
                        university_id=int(item.get("university_id") or 0),
                        application_year=int(
                            item.get("application_year") or 0
                        ),
                        provinces=tuple(item.get("provinces") or ()),
                        categories=tuple(item.get("categories") or ()),
                        batches=tuple(item.get("batches") or ()),
                        text=str(item.get("text_content") or ""),
                        parse_structure=(
                            item.get("parse_structure")
                            if isinstance(item.get("parse_structure"), dict)
                            else None
                        ),
                        parse_structure_sha256=str(
                            item.get("parse_structure_sha256") or ""
                        ),
                    ),
                    plan=EnrollmentPlanSnapshot(
                        rows=tuple(
                            dict(row) for row in prepared["plan_rows"]
                        ),
                        binding_deferred_reason=str(
                            prepared.get("binding_deferred_reason")
                            or ""
                        ),
                        province_adapter=prepared["province_adapter"],
                    ),
                    policy=CharterRuleExtractionPolicy(
                        version=selected_extraction.extraction_version,
                        extraction_skill=extraction_skill,
                        profile_fields=profile_fields,
                        batch_concurrency=resolved_batch_concurrency,
                        clause_context_max_input_chars=(
                            clause_context_max_input_chars
                        ),
                        prefilter_mode=resolved_prefilter_mode,
                        prefilter_prompt_version=(
                            resolved_prefilter_prompt_version
                        ),
                        prefilter_schema_version=(
                            resolved_prefilter_schema_version
                        ),
                        prefilter_route_version=(
                            resolved_prefilter_route_version
                        ),
                        prefilter_attestation_id=(
                            prefilter_attestation_id
                        ),
                        prefilter_max_units_per_request=(
                            prefilter_max_units_per_request
                        ),
                        prefilter_repack_enabled=(
                            prefilter_repack_enabled
                        ),
                        prompt_key=SOURCE_UNIT_PROMPT_KEY,
                        prompt_version=(
                            resolved_prompt_version
                            if is_source_unit_extraction
                            else (
                                prompt_version
                                or SOURCE_UNIT_PROMPT_VERSION
                            )
                        ),
                        schema_key=(
                            resolved_schema_key
                            if is_source_unit_extraction
                            else RULE_EXTRACT_SCHEMA_KEY
                        ),
                        schema_version=(
                            resolved_schema_version
                            if is_source_unit_extraction
                            else (
                                schema_version
                                or SOURCE_UNIT_SCHEMA_VERSION
                            )
                        ),
                        unitization_version=(
                            unitization_version or UNITIZATION_VERSION
                        ),
                        hard_cue_inventory_version=(
                            hard_cue_inventory_version
                            or HARD_CUE_INVENTORY_VERSION
                        ),
                        source_snapshot_sha256=(
                            snapshot
                            if selected_extraction.extraction_version
                            in SOURCE_UNIT_EXTRACTION_VERSIONS
                            else ""
                        ),
                    ),
                    rule_model=model_adapter,
                    prefilter_model=(
                        model_adapter
                        if resolved_prefilter_mode
                        != PREFILTER_MODE_DISABLED
                        else None
                    ),
                    execution=(
                        CharterRuleExtractionExecutionContext(
                            batch_id=extraction_batch_id,
                            model_id=model_id,
                            rollout_policy_version=(
                                rollout_policy_version
                            ),
                            checkpoint_store=checkpoint_store,
                            initial_batch_index_offset=(
                                initial_batch_index_offset
                            ),
                            stop_event=stop_event,
                            progress_reporter=progress_reporter,
                        )
                        if checkpoint_store is not None
                        else None
                    ),
                    shared_policy_catalog=shared_policy_catalog,
                )
            )
            if extraction_result.interrupted:
                return {
                    "processed": len(results),
                    "results": results,
                    "failures": failures,
                    "interrupted": True,
                    "rule_extraction_batch_id": extraction_batch_id,
                }
            if extraction_result.failure is not None:
                if (
                    progress_reporter is not None
                    and is_retryable_infrastructure_failure(
                        extraction_result.failure
                    )
                ):
                    failure_code = (
                        extraction_result.failure.code
                        or "RULE_SOURCE_UNIT_EXTRACTION_FAILED"
                    )
                    failure_message = (
                        extraction_result.failure.message[:1000]
                    )
                    try:
                        progress_reporter.record_infrastructure_failure(
                            batch_id=extraction_batch_id,
                            failure_code=failure_code,
                            failure_message=failure_message,
                        )
                    except Exception:
                        pass
                    return {
                        "processed": len(results),
                        "results": results,
                        "failures": [
                            {
                                "rule_extraction_batch_id": (
                                    extraction_batch_id
                                ),
                                "code": failure_code,
                                "message": failure_message,
                                "retryable": True,
                            }
                        ],
                        "retryable_failure": True,
                        "rule_extraction_batch_id": extraction_batch_id,
                    }
                if extraction_result.failure.cause is not None:
                    raise extraction_result.failure.cause
                raise RuntimeError(
                    f"{extraction_result.failure.code}: "
                    f"{extraction_result.failure.message}"
                )
            rows = list(extraction_result.candidates)
            if extraction_result.unit_outcomes:
                def finalize_source_unit_extraction(conn) -> None:
                    mark_extracted(
                        conn,
                        item=item,
                        extraction_batch_id=extraction_batch_id,
                        config_release_id=config_release_id,
                        chunks=prepared["chunk_rows"],
                    )

                persist_source_unit_extraction(
                    dsn,
                    batch_id=extraction_batch_id,
                    result=extraction_result,
                    finalize=finalize_source_unit_extraction,
                    created_by=created_by,
                )
            else:
                for rule_template in extraction_result.rule_templates:
                    persist_rule_template(
                        dsn,
                        dict(rule_template),
                        created_by=created_by,
                    )
                persist_candidates(
                    dsn,
                    batch_id=extraction_batch_id,
                    rows=rows,
                    complete_batch=False,
                )
                persist_rule_source_coverage(
                    dsn,
                    batch_id=extraction_batch_id,
                    unit_set=extraction_result.source_units,
                    cue_inventory=extraction_result.hard_cue_inventory,
                )
                with psycopg.connect(dsn, autocommit=False) as conn:
                    mark_extracted(
                        conn,
                        item=item,
                        extraction_batch_id=extraction_batch_id,
                        config_release_id=config_release_id,
                        chunks=prepared["chunk_rows"],
                    )
            results.append(
                {
                    "import_id": item["import_id"],
                    "revision_id": item["revision_id"],
                    "config_release_id": config_release_id,
                    "rule_extraction_batch_id": extraction_batch_id,
                    "chunk_count": len(prepared["chunks"]),
                    "candidate_count": len(rows),
                    "extraction_version": (
                        extraction_result.extraction_version
                    ),
                }
            )
            initial_batch_index_offset += (
                extraction_result.original_batch_count
            )
            outstanding_items.remove(item)
        finish_internal_run(dsn, run_id=run_id, failed=False)
        completion_notices = [
            notice
            for notice in (
                "; ".join(sorted(set(binding_deferred_reasons))),
            )
            if notice
        ]
        complete_extraction_batch(
            dsn,
            extraction_batch_id,
            failed=False,
            notice="; ".join(completion_notices),
        )
    except Exception as exc:
        if (
            progress_reporter is not None
            and is_retryable_infrastructure_exception(exc)
        ):
            failure_code = (
                getattr(exc, "code", "")
                or "RULE_MODEL_INFRASTRUCTURE_ERROR"
            )
            failure_message = str(exc)[:1000]
            try:
                progress_reporter.record_infrastructure_failure(
                    batch_id=extraction_batch_id,
                    failure_code=str(failure_code),
                    failure_message=failure_message,
                )
            except Exception:
                pass
            return {
                "processed": len(results),
                "results": results,
                "failures": [
                    {
                        "rule_extraction_batch_id": extraction_batch_id,
                        "code": str(failure_code),
                        "message": failure_message,
                        "retryable": True,
                    }
                ],
                "retryable_failure": True,
                "rule_extraction_batch_id": extraction_batch_id,
            }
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


def create_reextraction_runtime(
    dsn: str,
    *,
    job_id: str,
    config_release_id: str,
    lease_owner: str,
    lease_epoch: int,
) -> tuple[str, str]:
    session_id = str(uuid4())
    run_id = str(uuid4())
    with psycopg.connect(dsn, autocommit=False) as conn:
        conn.execute(
            """
            INSERT INTO chat_session (
                id, user_id, principal_id, status, current_node,
                created_at, updated_at
            ) VALUES (%s, 'rule-extract-service', 'rule-extract-service',
                      'active', 'RULE_REEXTRACTING', NOW(), NOW())
            """,
            (session_id,),
        )
        conn.execute(
            """
            INSERT INTO run (
                run_id, session_id, principal_id, task_kind, task_input,
                state, stage, release_id, active_execution_started_at
            ) VALUES (
                %s, %s, 'rule-extract-service', 'POLICY_QA', %s,
                'RUNNING', 'RULE_REEXTRACTING', %s, NOW()
            )
            """,
            (
                run_id,
                session_id,
                Jsonb({"kind": "RULE_REEXTRACT", "job_id": job_id}),
                config_release_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO llm_budget_scope (
                principal_id, session_id, token_limit, cost_limit_micro_usd
            ) VALUES ('rule-extract-service', %s, 1000000, 10000000)
            ON CONFLICT DO NOTHING
            """,
            (session_id,),
        )
        updated = conn.execute(
            """
            UPDATE rule_reextraction_job
            SET session_id = %s::uuid, run_id = %s::uuid
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
            RETURNING job_id::text
            """,
            (
                session_id,
                run_id,
                job_id,
                lease_owner,
                lease_epoch,
            ),
        ).fetchone()
        if updated is None:
            conn.rollback()
            raise LeaseLostError()
        conn.commit()
    return session_id, run_id


def create_projection_runtime(
    dsn: str,
    *,
    rule_set_id: str,
    config_release_id: str,
    job_id: str,
    lease_owner: str,
    lease_epoch: int,
) -> tuple[str, str]:
    session_id = str(uuid4())
    run_id = str(uuid4())
    with psycopg.connect(dsn, autocommit=False) as conn:
        conn.execute(
            """
            INSERT INTO chat_session (
                id, user_id, principal_id, status, current_node,
                created_at, updated_at
            ) VALUES (%s, 'rule-extract-service', 'rule-extract-service',
                      'active', 'RULE_PROJECTING', NOW(), NOW())
            """,
            (session_id,),
        )
        conn.execute(
            """
            INSERT INTO run (
                run_id, session_id, principal_id, task_kind, task_input,
                state, stage, release_id, active_execution_started_at
            ) VALUES (
                %s, %s, 'rule-extract-service', 'POLICY_QA', %s,
                'RUNNING', 'RULE_PROJECTING', %s, NOW()
            )
            """,
            (
                run_id,
                session_id,
                Jsonb({"kind": "RULE_PROJECTION", "rule_set_id": rule_set_id}),
                config_release_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO llm_budget_scope (
                principal_id, session_id, token_limit, cost_limit_micro_usd
            ) VALUES ('rule-extract-service', %s, 1000000, 10000000)
            ON CONFLICT DO NOTHING
            """,
            (session_id,),
        )
        updated = conn.execute(
            """
            UPDATE charter_rule_projection_job
            SET session_id = %s::uuid, run_id = %s::uuid
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
            RETURNING job_id::text
            """,
            (
                session_id,
                run_id,
                job_id,
                lease_owner,
                lease_epoch,
            ),
        ).fetchone()
        if updated is None:
            conn.rollback()
            raise LeaseLostError()
        conn.commit()
    return session_id, run_id


def claim_charter_rule_projection_job(
    dsn: str,
    *,
    worker_id: str | None = None,
    lease_seconds: int = LEASE_TTL_SECONDS,
    max_attempts: int = LEASE_MAX_ATTEMPTS,
) -> dict[str, Any] | None:
    if lease_seconds <= 0:
        raise ValueError("LEASE_TTL_INVALID")
    owner = _lease_owner(worker_id)
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        expire_exhausted_leases(
            conn,
            "charter_rule_projection_job",
            max_attempts=max_attempts,
        )
        job = conn.execute(
            """
            SELECT job.job_id::text, job.rule_set_id::text,
                   job.lease_epoch, job.deadline_at,
                   ruleset.batch_id::text, ruleset.doc_id,
                   ruleset.selected_provinces
            FROM charter_rule_projection_job job
            JOIN charter_rule_set ruleset
              ON ruleset.rule_set_id = job.rule_set_id
            WHERE (
                job.status = 'QUEUED'
                OR (
                    job.status = 'RUNNING'
                    AND job.lease_expires_at < clock_timestamp()
                )
            )
              AND job.attempt_count < %s
              AND (
                  job.deadline_at IS NULL
                  OR job.deadline_at > clock_timestamp()
              )
            ORDER BY
                CASE WHEN job.status = 'QUEUED' THEN 0 ELSE 1 END,
                job.created_at
            LIMIT 1
            FOR UPDATE OF job SKIP LOCKED
            """,
            (max_attempts,),
        ).fetchone()
        if job is None:
            conn.rollback()
            return None
        claimed = conn.execute(
            """
            UPDATE charter_rule_projection_job
            SET status = 'RUNNING',
                attempt_count = attempt_count + 1,
                started_at = COALESCE(started_at, clock_timestamp()),
                error_message = '',
                lease_owner = %s,
                lease_epoch = lease_epoch + 1,
                lease_expires_at =
                    clock_timestamp() + (%s * INTERVAL '1 second'),
                heartbeat_at = clock_timestamp(),
                deadline_at = COALESCE(
                    deadline_at,
                    clock_timestamp()
                    + (%s * INTERVAL '1 second')
                )
            WHERE job_id = %s::uuid
            RETURNING lease_owner, lease_epoch, lease_expires_at,
                      heartbeat_at, deadline_at
            """,
            (
                owner,
                lease_seconds,
                LEASE_MAX_RUNTIME_SECONDS,
                job["job_id"],
            ),
        ).fetchone()
        if claimed is None:
            conn.rollback()
            raise LeaseLostError()
        conn.commit()
        return {
            **job,
            **dict(claimed),
        }


def load_rule_set_templates(
    conn,
    *,
    rule_set_id: str,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT DISTINCT template.template_id, template.university_id,
               template.application_year, template.source_revision_id::text,
               template.source_chunk_id, template.source_sha256,
               template.rule_key, template.rule_type, template.expression,
               template.required_profile_fields, template.reason_code,
               template.major_selectors, template.special_plan_names,
               template.academic_unit_names,
               template.v1_scope_exclusions,
               template.source_scope_basis, template.source_major_names,
               template.excluded_major_selectors,
               template.all_majors_explicit,
               template.source_scope_evidence,
               template.applicability_mode,
               template.applicable_provinces,
               template.excluded_provinces
        FROM charter_rule_set_candidate member
        JOIN rule_extraction_candidate candidate
          ON candidate.candidate_id = member.candidate_id
        JOIN rule_template template
          ON template.template_id = candidate.rule_template_id
        WHERE member.rule_set_id = %s::uuid
        ORDER BY template.template_id
        """,
        (rule_set_id,),
    ).fetchall()
    return [
        {
            **dict(row),
            "condition": (
                str(row["major_selectors"][0])
                if row["major_selectors"]
                else row["template_id"]
            ),
            "major_names": list(row["major_selectors"]),
            "special_plan_names": list(
                row["special_plan_names"]
            ),
            "academic_unit_names": list(
                row["academic_unit_names"]
            ),
            "v1_scope_exclusions": list(
                row["v1_scope_exclusions"] or []
            ),
            "source_scope_basis": str(row["source_scope_basis"] or ""),
            "source_major_names": list(row["source_major_names"]),
            "excluded_major_selectors": list(
                row["excluded_major_selectors"]
            ),
            "all_majors_explicit": bool(row["all_majors_explicit"]),
            "source_scope_evidence": list(row["source_scope_evidence"]),
            "applicability_mode": str(row["applicability_mode"]),
            "applicable_provinces": list(row["applicable_provinces"]),
            "excluded_provinces": list(row["excluded_provinces"]),
        }
        for row in rows
    ]


def backfill_projected_candidate_bindings(
    conn,
    rule_set_id: str,
) -> None:
    """Backfill legacy scope-bound candidate links.

    School-level candidates intentionally keep ``rule_binding_id`` empty when
    one template projects to multiple province/category bindings.
    """
    conn.execute(
        """
        UPDATE rule_extraction_candidate candidate
        SET rule_binding_id = binding.binding_id,
            mapping_summary = jsonb_build_object(
                'status', binding.status,
                'matched_major_codes', binding.matched_offers,
                'missing_major_names',
                    binding.missing_major_names,
                'ambiguous_major_names',
                    binding.ambiguous_major_names,
                'unresolved_major_class_names',
                    binding.unresolved_major_class_names,
                'major_class_diagnostics',
                    binding.major_class_diagnostics,
                'major_class_resolution_ids',
                    binding.major_class_resolution_ids,
                'academic_unit_resolution_ids',
                    binding.academic_unit_resolution_ids,
                'unresolved_academic_unit_names',
                    binding.unresolved_academic_unit_names,
                'academic_unit_diagnostics',
                    binding.academic_unit_diagnostics,
                'adapter_version',
                    binding.adapter_version,
                'adapter_sha256', binding.adapter_sha256
            )
        FROM charter_rule_set_candidate member,
             rule_template_plan_binding binding
        WHERE member.rule_set_id = %s::uuid
          AND member.candidate_id = candidate.candidate_id
          AND candidate.rule_template_id = binding.template_id
          AND binding.rule_set_id = %s::uuid
          AND binding.province =
              candidate.normalized_rule->'scope'->>'province'
          AND binding.category =
              candidate.normalized_rule->'scope'->>'category'
          AND binding.data_revision_id = (
              SELECT current.revision_id
              FROM admission_data_current_revision current
              WHERE current.province =
                    candidate.normalized_rule->'scope'->>'province'
                AND current.application_year =
                    (candidate.normalized_rule->'scope'
                     ->>'application_year')::int
                AND current.category =
                    candidate.normalized_rule->'scope'->>'category'
                AND current.batch =
                    candidate.normalized_rule->'scope'->>'batch'
          )
        """,
        (rule_set_id, rule_set_id),
    )


def process_charter_rule_projection_jobs_once(
    args: argparse.Namespace,
    stub,
    *,
    limit: int = 3,
) -> dict[str, Any]:
    processed = []
    failures = []
    recompute = process_major_class_resolution_recompute_jobs_once(
        args.dsn,
        limit=5,
    )
    processed.extend(recompute["results"])
    failures.extend(recompute["failures"])
    for _ in range(limit):
        job = claim_charter_rule_projection_job(
            args.dsn,
            worker_id=getattr(args, "worker_id", None),
            lease_seconds=int(
                getattr(args, "lease_seconds", LEASE_TTL_SECONDS)
            ),
        )
        if job is None:
            break
        run_id = ""
        try:
            session_id, run_id = create_projection_runtime(
                args.dsn,
                rule_set_id=job["rule_set_id"],
                config_release_id=args.config_release_id,
                job_id=job["job_id"],
                lease_owner=job["lease_owner"],
                lease_epoch=int(job["lease_epoch"]),
            )
            with psycopg.connect(
                args.dsn,
                row_factory=dict_row,
            ) as conn:
                templates = load_rule_set_templates(
                    conn,
                    rule_set_id=job["rule_set_id"],
                )
            if not templates:
                raise ValueError("RULE_SET_HAS_NO_PROJECTABLE_TEMPLATES")
            all_bindings = []
            deferred = []
            for template in templates:
                with psycopg.connect(
                    args.dsn,
                    row_factory=dict_row,
                ) as conn:
                    plan_rows = load_template_plan_rows(conn, template)
                    confirmed_special_plan_revisions = (
                        load_confirmed_special_plan_not_offered_revisions(
                            conn,
                            rule_set_id=job["rule_set_id"],
                            template_id=str(template["template_id"]),
                            application_year=int(
                                template["application_year"]
                            ),
                        )
                    )
                    class_names = template_major_class_names(
                        template,
                        plan_rows,
                    )
                    academic_unit_names = [
                        str(name)
                        for name in template.get(
                            "academic_unit_names"
                        )
                        or []
                        if str(name).strip()
                    ]
                    charter_text = ""
                    if class_names or academic_unit_names:
                        charter_text = load_charter_text(
                            conn,
                            str(template["source_revision_id"]),
                        )
                    if class_names:
                        ensure_major_class_resolutions(
                            conn,
                            university_id=int(template["university_id"]),
                            application_year=int(
                                template["application_year"]
                            ),
                            source_revision_id=str(
                                template["source_revision_id"]
                            ),
                            charter_text=charter_text,
                            class_names=class_names,
                            plan_rows=plan_rows,
                            created_by=job["lease_owner"],
                        )
                    if academic_unit_names and str(
                        template.get("source_revision_id") or ""
                    ):
                        ensure_academic_unit_resolutions(
                            conn,
                            university_id=int(
                                template["university_id"]
                            ),
                            application_year=int(
                                template["application_year"]
                            ),
                            source_revision_id=str(
                                template["source_revision_id"]
                            ),
                            charter_text=charter_text,
                            unit_names=academic_unit_names,
                            plan_rows=plan_rows,
                            created_by=job["lease_owner"],
                        )
                    if class_names or academic_unit_names:
                        conn.commit()
                    major_class_resolutions = (
                        load_current_major_class_resolutions(
                            conn,
                            university_id=int(
                                template["university_id"]
                            ),
                            application_year=int(
                                template["application_year"]
                            ),
                        )
                    )
                    academic_unit_resolutions = (
                        load_current_academic_unit_resolutions(
                            conn,
                            university_id=int(
                                template["university_id"]
                            ),
                            application_year=int(
                                template["application_year"]
                            ),
                        )
                    )
                    confirmed_academic_unit_not_offered = (
                        load_academic_unit_not_offered_confirmations(
                            conn,
                            university_id=int(
                                template["university_id"]
                            ),
                            application_year=int(
                                template["application_year"]
                            ),
                        )
                    )
                projection = project_rule_template(
                    template,
                    rule_set_id=job["rule_set_id"],
                    plan_rows=plan_rows,
                    adapter_loader=projection_adapter_loader(args.dsn),
                    major_class_resolutions=major_class_resolutions,
                    academic_unit_resolutions=(
                        academic_unit_resolutions
                    ),
                    confirmed_academic_unit_not_offered=(
                        confirmed_academic_unit_not_offered
                    ),
                    selected_provinces=list(job["selected_provinces"]),
                    confirmed_special_plan_not_offered_revisions=(
                        confirmed_special_plan_revisions
                    ),
                )
                deferred.extend(projection["deferred"])
                for binding in projection["bindings"]:
                    if (
                        not binding.get("rule_set_id")
                        or not binding.get("data_revision_id")
                    ):
                        raise ValueError(
                            "PROJECTION_REVISION_IDENTITY_REQUIRED"
                        )
                    with psycopg.connect(
                        args.dsn,
                        row_factory=dict_row,
                    ) as conn:
                        confirmed_no_match = load_confirmed_no_plan_matches(
                            conn,
                            province=str(binding["province"]),
                            application_year=int(
                                binding["application_year"]
                            ),
                            category=str(binding["category"]),
                            batch=str(binding["batch"]),
                        )
                    if confirmed_no_match:
                        apply_confirmed_no_plan_matches(
                            binding,
                            confirmed_no_match,
                        )
                        has_remaining_issues = bool(
                            binding["missing_major_names"]
                            or binding["ambiguous_major_names"]
                            or binding["exception_clusters"]
                            or binding.get(
                                "unresolved_academic_unit_names"
                            )
                        )
                        if binding.get("matched_offers"):
                            binding["status"] = (
                                "PARTIAL"
                                if has_remaining_issues
                                else "COMPLETE"
                            )
                        else:
                            binding["status"] = "NO_MATCH"
                        if (
                            binding.get(
                                "unresolved_major_class_names"
                            )
                            or binding.get(
                                "unresolved_academic_unit_names"
                            )
                        ):
                            quality_status = "PENDING"
                            sample_status = "NOT_REQUIRED"
                        else:
                            quality_status, sample_status = (
                                projection_quality(
                                    binding=binding,
                                    rule_type=str(
                                        template["rule_type"]
                                    ),
                                )
                            )
                        binding["quality_status"] = quality_status
                        binding["sample_status"] = sample_status
                        binding["projection_sha256"] = (
                            projection_sha256_for_binding(
                                binding["dependency_sha256"],
                                binding,
                            )
                        )
                    binding["binding_id"] = persist_rule_template_binding(
                        args.dsn,
                        binding,
                    )
                    all_bindings.append(binding)
                    clusters = [
                        cluster
                        for cluster in binding.get("exception_clusters") or []
                        if cluster.get("kind")
                        in {"MISSING_MAJOR", "AMBIGUOUS_MAJOR"}
                    ]
                    if clusters:
                        matching_rows = [
                            row
                            for row in plan_rows
                            if str(row.get("province") or "")
                            == str(binding.get("province") or "")
                            and str(row.get("category") or "")
                            == str(binding.get("category") or "")
                            and str(row.get("batch") or "")
                            == str(binding.get("batch") or "")
                        ]
                        suggestions = suggest_binding_aliases(
                            stub,
                            config_release_id=args.config_release_id,
                            session_id=session_id,
                            run_id=run_id,
                            binding=binding,
                            clusters=clusters,
                            plan_rows=matching_rows,
                        )
                        persist_binding_alias_suggestions(
                            args.dsn,
                            clusters=clusters,
                            suggestions=suggestions,
                            model_id=args.model_id,
                        )
            refresh_rule_set_advisory_bindings(
                args.dsn,
                job["rule_set_id"],
            )
            renew_job_lease(
                args.dsn,
                table="charter_rule_projection_job",
                job=job,
            )
            with psycopg.connect(args.dsn, autocommit=False) as conn:
                backfill_projected_candidate_bindings(
                    conn,
                    str(job["rule_set_id"]),
                )
                completed = conn.execute(
                    """
                    UPDATE charter_rule_projection_job
                    SET status = 'SUCCEEDED',
                        result_json = %s,
                        error_message = '',
                        completed_at = clock_timestamp(),
                        lease_owner = '',
                        lease_expires_at = NULL,
                        heartbeat_at = NULL
                    WHERE job_id = %s::uuid
                      AND status = 'RUNNING'
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING job_id::text
                    """,
                    (
                        Jsonb(
                            {
                                "binding_count": len(all_bindings),
                                "deferred": deferred,
                            }
                        ),
                        job["job_id"],
                        job["lease_owner"],
                        int(job["lease_epoch"]),
                    ),
                ).fetchone()
                if completed is None:
                    conn.rollback()
                    raise LeaseLostError()
                conn.execute(
                    """
                    UPDATE charter_rule_set
                    SET status = 'REVIEW_READY',
                        updated_at = clock_timestamp()
                    WHERE rule_set_id = %s::uuid
                    """,
                    (job["rule_set_id"],),
                )
                conn.commit()
            finish_internal_run(
                args.dsn,
                run_id=run_id,
                failed=False,
                stage="RULE_PROJECTION_COMPLETE",
            )
            processed.append(
                {
                    "job_id": job["job_id"],
                    "rule_set_id": job["rule_set_id"],
                    "binding_count": len(all_bindings),
                    "deferred_count": len(deferred),
                }
            )
        except Exception as exc:
            owned = fail_job_if_owned(
                args.dsn,
                table="charter_rule_projection_job",
                job=job,
                error_message=str(exc),
            )
            if owned:
                with psycopg.connect(args.dsn, autocommit=True) as conn:
                    conn.execute(
                        """
                        UPDATE charter_rule_set
                        SET status = 'FAILED',
                            error_message = %s,
                            updated_at = clock_timestamp()
                        WHERE rule_set_id = %s::uuid
                        """,
                        (str(exc)[:1000], job["rule_set_id"]),
                    )
            if run_id:
                finish_internal_run(
                    args.dsn,
                    run_id=run_id,
                    failed=True,
                    stage="RULE_PROJECTION_FAILED",
                )
            failures.append(
                {
                    "job_id": job["job_id"],
                    "rule_set_id": job["rule_set_id"],
                    "error": str(exc),
                }
            )
    return {"processed": len(processed), "results": processed, "failures": failures}


def claim_reextraction_job(
    dsn: str,
    *,
    worker_id: str | None = None,
    lease_seconds: int = LEASE_TTL_SECONDS,
    max_attempts: int = LEASE_MAX_ATTEMPTS,
) -> dict[str, Any] | None:
    if lease_seconds <= 0:
        raise ValueError("LEASE_TTL_INVALID")
    owner = _lease_owner(worker_id)
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        expire_exhausted_leases(
            conn,
            "rule_reextraction_job",
            max_attempts=max_attempts,
        )
        row = conn.execute(
            """
            SELECT job.job_id::text, job.feedback_id::text,
                   job.lease_epoch, job.deadline_at,
                   job.source_snapshot_sha256,
                   job.unit_snapshot_sha256,
                   job.skill_content_sha256,
                   job.extraction_version, job.prompt_key,
                   job.prompt_version, job.schema_key, job.schema_version,
                   job.reextraction_contract_version,
                   feedback.batch_id::text, feedback.doc_id,
                   COALESCE(feedback.candidate_id::text, '') AS candidate_id,
                   feedback.feedback_kind, feedback.reason_code,
                   feedback.reason_label, feedback.review_note,
                   COALESCE(feedback.semantic_rule_id, '')
                       AS semantic_rule_id,
                   feedback.target_contract_version,
                   feedback.clause_id, feedback.clause_section,
                   feedback.clause_start, feedback.clause_end,
                   feedback.clause_text,
                   ARRAY(
                       SELECT unit_id
                       FROM rule_reextraction_job_unit unit
                       WHERE unit.job_id = job.job_id
                       ORDER BY unit.original_ordinal
                   ) AS requested_unit_ids,
                   batch.source_snapshot_sha256 AS batch_source_snapshot_sha256,
                   revision.revision_id::text,
                   revision.university_id,
                   revision.application_year,
                   revision.provinces, revision.categories, revision.batches,
                   university.name AS school_name,
                   artifact.text_content AS full_text,
                   COALESCE(structure.payload::text, '')
                       AS parse_structure_payload,
                   coverage.unitization_version,
                   coverage.hard_cue_inventory_version,
                   policy.clause_context_max_input_chars,
                   skill.skill_version_id, skill.content AS skill_content,
                   COALESCE(candidate.normalized_rule::text, '') AS original_rule,
                   COALESCE(candidate.source_text, '') AS original_source_text
            FROM rule_reextraction_job job
            JOIN rule_extraction_feedback feedback
              ON feedback.feedback_id = job.feedback_id
            JOIN rule_extraction_batch batch
              ON batch.batch_id = feedback.batch_id
            LEFT JOIN charter_rule_extraction_rollout_policy policy
              ON policy.policy_version = batch.rollout_policy_version
            LEFT JOIN rule_extraction_candidate candidate
              ON candidate.candidate_id = feedback.candidate_id
            JOIN charter_revision revision
              ON revision.revision_id =
                 substring(feedback.doc_id FROM 9)::uuid
            JOIN university ON university.id = revision.university_id
            JOIN charter_processing_artifact artifact
              ON artifact.revision_id = revision.revision_id
             AND artifact.artifact_kind = 'PARSED_TEXT'
             AND artifact.artifact_id = 'parsed-text-v1'
            LEFT JOIN charter_processing_artifact structure
              ON structure.revision_id = revision.revision_id
             AND structure.artifact_kind = 'PARSED_STRUCTURE'
             AND structure.artifact_id = 'parsed-structure-v1'
            LEFT JOIN rule_extraction_coverage coverage
              ON coverage.batch_id = feedback.batch_id
             AND coverage.doc_id = feedback.doc_id
            JOIN rule_extraction_skill_version skill
              ON skill.skill_version_id = job.skill_version_id
            WHERE (
                job.status = 'QUEUED'
                OR (
                    job.status = 'RUNNING'
                    AND job.lease_expires_at < clock_timestamp()
                )
            )
              AND job.attempt_count < %s
              AND (
                  job.deadline_at IS NULL
                  OR job.deadline_at > clock_timestamp()
              )
            ORDER BY
                CASE WHEN job.status = 'QUEUED' THEN 0 ELSE 1 END,
                job.created_at
            LIMIT 1
            FOR UPDATE OF job SKIP LOCKED
            """,
            (max_attempts,),
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        claimed = conn.execute(
            """
            UPDATE rule_reextraction_job
            SET status = 'RUNNING',
                attempt_count = attempt_count + 1,
                started_at = COALESCE(started_at, clock_timestamp()),
                error_message = '',
                lease_owner = %s,
                lease_epoch = lease_epoch + 1,
                lease_expires_at =
                    clock_timestamp() + (%s * INTERVAL '1 second'),
                heartbeat_at = clock_timestamp(),
                deadline_at = COALESCE(
                    deadline_at,
                    clock_timestamp()
                    + (%s * INTERVAL '1 second')
                )
            WHERE job_id = %s::uuid
            RETURNING lease_owner, lease_epoch, lease_expires_at,
                      heartbeat_at, deadline_at
            """,
            (
                owner,
                lease_seconds,
                LEASE_MAX_RUNTIME_SECONDS,
                row["job_id"],
            ),
        ).fetchone()
        if claimed is None:
            conn.rollback()
            raise LeaseLostError()
        conn.commit()
        return {
            **dict(row),
            **dict(claimed),
        }


def reextract_clause(
    stub,
    *,
    job: dict[str, Any],
    config_release_id: str,
    session_id: str,
    run_id: str,
    profile_fields: dict[str, Any],
    candidate_plan_text: str,
) -> dict[str, Any]:
    full_text = str(job["full_text"])
    start = max(0, int(job["clause_start"]))
    context_text = full_text[max(0, start - 600):start]
    request = llmgw_pb2.ChatRequest(
        trace={
            "trace_id": f"rule-reextract:{job['job_id']}",
            "session_id": session_id,
            "node": "rule_reextract",
        },
        role="rule_extract",
        messages=(
            llmgw_pb2.Msg(
                role="user",
                content="根据审核反馈重新判断当前招生章程条款。",
            ),
        ),
        temperature=0,
        max_tokens=8192,
        timeout_ms=0,
        session_id=session_id,
        run_id=run_id,
        release_id=config_release_id,
        logical_call_id=f"rule-reextract:{job['job_id']}",
        prompt_template_key=RULE_REEXTRACT_PROMPT_KEY,
        prompt_template_version=RULE_REEXTRACT_PROMPT_VERSION,
        response_schema_key=RULE_EXTRACT_SCHEMA_KEY,
        response_schema_version=RULE_EXTRACT_SCHEMA_VERSION,
        data_classification="PUBLIC_DATA",
        data_class=llmgw_pb2.PUBLIC_DATA,
        prompt_variables={
            "school_name": str(job["school_name"]),
            "application_year": str(job["application_year"]),
            "document_type": "charter",
            "section_path": str(job["clause_section"]),
            "feedback_kind": str(job["feedback_kind"]),
            "reason_label": str(job["reason_label"]),
            "review_note": str(job["review_note"]),
            "extraction_skill": str(job["skill_content"]),
            "profile_fields": profile_field_catalog_text(profile_fields),
            "candidate_plan": candidate_plan_text,
            "original_candidate_json": str(job["original_rule"]),
            "context_text": context_text,
            "source_text": str(job["clause_text"]),
        },
    )
    response = stub.Chat(
        request,
        metadata=(("x-principal-id", "rule-extract-service"),),
    )
    if not response.HasField("structured_output"):
        raise ValueError("rule_reextract returned no structured output")
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def validate_reextraction_outcome(
    job: dict[str, Any],
    result: Any,
) -> None:
    if not getattr(result, "succeeded", False):
        failure = getattr(result, "failure", None)
        code = str(getattr(failure, "code", "") or "")
        raise ValueError(code or "REEXTRACTION_PIPELINE_FAILED")
    outcomes = tuple(getattr(result, "unit_outcomes", ()) or ())
    if not outcomes:
        raise ValueError("REEXTRACTION_FEEDBACK_UNRESOLVED")
    valid_candidates = [
        candidate
        for candidate in tuple(getattr(result, "candidates", ()) or ())
        if str(candidate.get("clause_classification") or "")
        == "HARD_REQUIREMENT"
        and str(candidate.get("compile_status") or "")
        in {"PENDING", "VALID"}
        and not bool(candidate.get("requires_manual_review"))
        and isinstance(candidate.get("normalized_rule"), dict)
    ]
    feedback_kind = str(job.get("feedback_kind") or "")
    if feedback_kind == "MISSING_RULE":
        if not valid_candidates:
            raise ValueError("REEXTRACTION_FEEDBACK_UNRESOLVED")
        return
    if feedback_kind == "MISSING_ADVISORY":
        structured_advisories = [
            advisory
            for outcome in outcomes
            if str(outcome.disposition) in {"ADVISORY", "RULE"}
            for advisory in tuple(
                getattr(outcome, "advisories", ()) or ()
            )
            if isinstance(advisory, Mapping)
            and str(advisory.get("kind") or "") in {"HEALTH", "LANGUAGE"}
            and str(advisory.get("condition_text") or "").strip()
        ]
        has_rule_outcome = any(
            str(outcome.disposition) == "RULE"
            for outcome in outcomes
        )
        if not structured_advisories or (
            has_rule_outcome and not valid_candidates
        ):
            raise ValueError("REEXTRACTION_FEEDBACK_UNRESOLVED")
        return
    if any(
        str(outcome.disposition) == "UNSUPPORTED"
        for outcome in outcomes
    ):
        raise ValueError("REEXTRACTION_FEEDBACK_UNRESOLVED")
    if any(
        str(outcome.disposition) == "RULE"
        for outcome in outcomes
    ) and not valid_candidates:
        raise ValueError("REEXTRACTION_FEEDBACK_UNRESOLVED")


def build_skill_draft(
    base_content: str,
    *,
    job: dict[str, Any],
    candidate_count: int,
    output: dict[str, Any],
    rows: list[dict[str, Any]],
) -> tuple[str, str, bool]:
    principle = build_skill_principle(job, output, rows)
    draft, changed = append_skill_principle(base_content, principle)
    return principle, draft, changed


def build_skill_principle(
    job: dict[str, Any],
    output: dict[str, Any],
    rows: list[dict[str, Any]],
) -> str:
    classification = str(output.get("clause_classification") or "")
    if classification == "GLOBAL_HEALTH_PREREQUISITE":
        return (
            "国家体检政策第一条的严重疾病硬性条款应形成独立的全局健康前置条款，"
            "不得生成普通 RuleVersion、招生计划专业绑定或资格风险提醒。"
        )
    if job.get("feedback_kind") == "MISSING_ADVISORY":
        return (
            "原文使用建议、慎重或风险提醒等非禁止性表述时，"
            "应恢复结构化资格风险提醒，不得强行生成硬性资格规则。"
        )
    if job.get("feedback_kind") == "WRONG_RULE":
        if classification in {"ADVISORY", "NOT_RELEVANT"} or not rows:
            return (
                "原文使用建议、慎重、提醒等非禁止性表述时，"
                "不应形成会产生 FAIL 的硬性资格规则。"
            )
        return (
            "审核员判定误抽后，只应保留能唯一映射原文语义并通过确定性校验的"
            "硬规则，替换候选必须进入人工复核。"
        )
    if not rows:
        return (
            "审核员确认条款存在硬性资格要求但无法稳定结构化时，"
            "必须保留为 UNSUPPORTED 并进入人工复核，不能忽略。"
        )
    first_rule = rows[0].get("normalized_rule") or {}
    rule_type = str(first_rule.get("rule_type") or "")
    if rule_type == "PHYSICAL_RESTRICTION":
        return (
            "原文明确列出体检限制和受限专业范围时，"
            "必须生成对应的体检硬规则并绑定全部可唯一映射的专业。"
        )
    if rule_type in {"SINGLE_SUBJECT_MIN", "OTHER_HARD"}:
        expression = first_rule.get("expression") or {}
        field = str(expression.get("field") or "")
        if field == "foreign_language":
            return (
                "原文明确限定某专业外语语种时，"
                "必须生成外语语种硬规则并绑定对应专业范围。"
            )
        return (
            "原文明确存在硬性资格要求时，"
            "必须按原文字段、比较方向和专业范围生成规则。"
        )
    if rule_type == "SUBJECT_REQUIREMENT":
        return (
            "3+1+2 选科要求由招生计划执行，"
            "不得从招生章程重复生成选科规则。"
        )
    return (
        "审核员确认条款存在硬性资格要求时，"
        "必须根据原文证据生成可确定性执行的规则。"
    )


def append_skill_principle(
    base_content: str,
    principle: str,
) -> tuple[str, bool]:
    normalized = normalize_skill_principle(principle)
    for line in base_content.splitlines():
        if normalize_skill_principle(line) == normalized:
            return base_content, False
    section = "## 审核经验原则"
    if section in base_content:
        draft = base_content.rstrip() + "\n- " + principle
    else:
        draft = base_content.rstrip() + "\n\n" + section + "\n- " + principle
    return draft, True


def normalize_skill_principle(value: str) -> str:
    value = str(value or "").strip()
    value = re.sub(r"^[\s\d.、_\-*]+", "", value)
    return re.sub(r"\s+", "", value)


def persist_reextraction_success(
    dsn: str,
    *,
    job: dict[str, Any],
    rows: list[dict[str, Any]],
    output: dict[str, Any],
) -> dict[str, Any]:
    chunk_id = f"{job['doc_id']}:feedback:{job['feedback_id']}"
    candidate_ids = []
    principle, skill_content, skill_changed = build_skill_draft(
        str(job["skill_content"]),
        job=job,
        candidate_count=len(rows),
        output=output,
        rows=rows,
    )
    skill_sha = sha256_text(skill_content)
    skill_version_id = (
        "rule_skill_" + sha256_text(job["job_id"] + "\0" + skill_sha)[:24]
    ) if skill_changed else ""
    outcome = {
        "candidate_count": len(rows),
        "clause_classification": str(
            output.get("clause_classification") or ""
        ),
        "review_note": str(output.get("review_note") or ""),
    }
    with psycopg.connect(dsn, autocommit=False) as conn:
        for row in rows:
            candidate_ids.append(
                conn.execute(
                    """
                    INSERT INTO rule_extraction_candidate (
                        batch_id, doc_id, chunk_id, source_section,
                        source_text, source_sha256, clause_classification,
                        normalized_rule, compile_status, compile_reason,
                        requires_manual_review, rule_template_id,
                        rule_binding_id, mapping_summary, audit_finding_index
                    ) VALUES (
                        %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s
                    )
                    RETURNING candidate_id::text
                    """,
                    (
                        job["batch_id"],
                        job["doc_id"],
                        chunk_id,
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
                ).fetchone()[0]
            )
        if skill_changed:
            conn.execute(
                """
                INSERT INTO rule_extraction_skill_version (
                    skill_version_id, parent_skill_version_id, status,
                    content, content_sha256, created_by
                ) VALUES (%s, %s, 'DRAFT', %s, %s, %s)
                """,
                (
                    skill_version_id,
                    job["skill_version_id"],
                    skill_content,
                    skill_sha,
                    job["reviewed_by"],
                ),
            )
        conn.execute(
            """
            INSERT INTO rule_extraction_experience (
                feedback_id, skill_draft_version_id,
                source_skill_version_id, principle_text,
                outcome_json, created_by
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s
            )
            ON CONFLICT (feedback_id) DO NOTHING
            """,
            (
                job["feedback_id"],
                skill_version_id or None,
                job["skill_version_id"],
                principle,
                Jsonb(outcome),
                job["reviewed_by"],
            ),
        )
        result_json = {
            **outcome,
            "candidate_ids": candidate_ids,
        }
        if skill_changed:
            result_json["skill_draft_version_id"] = skill_version_id
        completed = conn.execute(
            """
            UPDATE rule_reextraction_job
            SET status = 'SUCCEEDED',
                result_json = %s,
                error_message = '',
                completed_at = clock_timestamp(),
                lease_owner = '',
                lease_expires_at = NULL,
                heartbeat_at = NULL
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
            RETURNING job_id::text
            """,
            (
                Jsonb(result_json),
                job["job_id"],
                job["lease_owner"],
                int(job["lease_epoch"]),
            ),
        ).fetchone()
        if completed is None:
            conn.rollback()
            raise LeaseLostError()
        conn.execute(
            """
            UPDATE rule_review_plan
            SET status = 'STALE',
                revision = revision + 1,
                updated_at = clock_timestamp()
            WHERE batch_id = %s::uuid AND status <> 'STALE'
            """,
            (job["batch_id"],),
        )
        conn.commit()
    return result_json


def _restore_reextraction_unit_set(
    *,
    job: Mapping[str, Any],
    unit_set: RuleSourceUnitSet,
    unit_rows: list[dict[str, Any]],
    parse_structure: Mapping[str, Any],
) -> RuleSourceUnitSet:
    full_text = str(job.get("full_text") or "")
    if not full_text:
        raise ValueError("REEXTRACTION_UNIT_SNAPSHOT_MISMATCH")
    rebuilt = enumerate_rule_source_units(
        revision_id=unit_set.revision_id,
        text=full_text,
        structure=parse_structure or None,
        structure_sha256=str(
            unit_rows[0].get("parse_structure_sha256") or ""
        ),
        unitization_version=unit_set.unitization_version,
    )

    def snapshot_identity(value: RuleSourceUnitSet) -> tuple[Any, ...]:
        return (
            value.revision_id,
            value.unitization_version,
            value.parse_structure_sha256,
            value.quality_policy_version,
            value.quality_codes,
            tuple(
                (
                    unit.unit_id,
                    unit.clause_group_id,
                    unit.source_section,
                    unit.start,
                    unit.end,
                    unit.text_sha256,
                    unit.unit_type,
                    unit.unit_role,
                    unit.structure_block_id,
                )
                for unit in value.units
            ),
        )

    if snapshot_identity(unit_set) != snapshot_identity(rebuilt):
        raise ValueError("REEXTRACTION_UNIT_SNAPSHOT_MISMATCH")
    return replace(
        unit_set,
        excluded_plan_backed_subject_units=(
            rebuilt.excluded_plan_backed_subject_units
        ),
    )


def load_reextraction_source_units(
    dsn: str,
    job: dict[str, Any],
) -> RuleSourceUnitSet:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        unit_rows = conn.execute(
            """
            SELECT unit_id, clause_group_id, source_section,
                   start_offset, end_offset, text_content, text_sha256,
                   unit_type, unit_role, structure_block_id,
                   COALESCE(parse_structure_sha256::text, '')
                       AS parse_structure_sha256,
                   quality_policy_version
            FROM rule_source_unit
            WHERE batch_id = %s::uuid AND doc_id = %s
            ORDER BY ordinal
            """,
            (job["batch_id"], job["doc_id"]),
        ).fetchall()
    units = tuple(
        RuleSourceUnit(
            unit_id=str(row["unit_id"]),
            clause_group_id=str(row["clause_group_id"]),
            source_section=str(row["source_section"]),
            start=int(row["start_offset"]),
            end=int(row["end_offset"]),
            text=str(row["text_content"]),
            text_sha256=str(row["text_sha256"]),
            unit_type=str(row["unit_type"]),
            unit_role=str(row["unit_role"]),
            structure_block_id=str(row["structure_block_id"]),
        )
        for row in unit_rows
    )
    if not units:
        raise ValueError("RULE_SOURCE_UNITS_EMPTY")
    parse_structure: dict[str, Any] = {}
    raw_structure = str(job.get("parse_structure_payload") or "")
    if raw_structure:
        parsed = json.loads(raw_structure)
        if isinstance(parsed, dict):
            parse_structure = parsed
    diagnostics = parse_structure.get("diagnostics")
    quality_codes = tuple(
        sorted(
            {
                str(item.get("code") or "")
                for item in diagnostics or ()
                if isinstance(item, dict) and item.get("code")
            }
        )
    )
    unit_set = RuleSourceUnitSet(
        revision_id=str(job["revision_id"]),
        unitization_version=str(
            job.get("unitization_version") or "source-units-v1"
        ),
        units=units,
        parse_structure_sha256=str(
            unit_rows[0]["parse_structure_sha256"] or ""
        ),
        quality_policy_version=str(
            unit_rows[0]["quality_policy_version"] or ""
        ),
        quality_codes=quality_codes,
    )
    return _restore_reextraction_unit_set(
        job=job,
        unit_set=unit_set,
        unit_rows=unit_rows,
        parse_structure=parse_structure,
    )


def _checkpoint_context_owned_member_ids(
    row: Mapping[str, Any],
) -> tuple[str, ...]:
    owned = row.get("owned_member_ids")
    if isinstance(owned, (list, tuple)) and owned:
        return tuple(str(unit_id) for unit_id in owned)
    raw_members = row.get("members")
    if not isinstance(raw_members, list):
        return ()
    return tuple(
        str(member.get("unit_id") or "")
        for member in raw_members
        if isinstance(member, Mapping)
        and str(member.get("unit_id") or "")
    )


def _clause_context_input_from_checkpoint_row(
    row: Mapping[str, Any],
    *,
    full_text: str,
    units_by_id: Mapping[str, RuleSourceUnit],
) -> RuleModelClauseContextInput:
    grouping_version = str(row.get("grouping_version") or "")
    context_id = str(row.get("context_id") or "").strip()
    if not context_id:
        raise ValueError(
            "REEXTRACTION_CONTEXT_ID_MISSING"
        )
    raw_members = row.get("members")
    if not isinstance(raw_members, list) or not raw_members:
        raise ValueError(
            "REEXTRACTION_CONTEXT_MEMBERS_MISSING:"
            + context_id
        )
    members: list[RuleModelClauseContextMemberInput] = []
    for raw_member in raw_members:
        if not isinstance(raw_member, Mapping):
            raise ValueError(
                "REEXTRACTION_CONTEXT_MEMBER_INVALID:"
                + context_id
            )
        unit_id = str(raw_member.get("unit_id") or "")
        unit = units_by_id.get(unit_id)
        if unit is None:
            raise ValueError(
                "REEXTRACTION_CONTEXT_UNIT_UNKNOWN:"
                + unit_id
            )
        state = str(raw_member.get("state") or "")
        if (
            int(raw_member.get("start") or 0) != unit.start
            or int(raw_member.get("end") or 0) != unit.end
            or str(raw_member.get("text_sha256") or "")
            != unit.text_sha256
        ):
            raise ValueError(
                "REEXTRACTION_CONTEXT_MEMBER_MISMATCH:"
                + unit_id
            )
        members.append(
            RuleModelClauseContextMemberInput(
                unit_id=unit_id,
                state=state,
                start=unit.start,
                end=unit.end,
                relative_start=int(
                    raw_member.get("relative_start") or 0
                ),
                relative_end=int(
                    raw_member.get("relative_end") or 0
                ),
                unit_type=unit.unit_type,
                unit_role=unit.unit_role,
                text=unit.text,
                text_sha256=unit.text_sha256,
            )
        )
    fallback_reason = str(row.get("fallback_reason") or "")
    if fallback_reason:
        context_text = "\n".join(member.text for member in members)
    else:
        start = int(row.get("start") or 0)
        end = int(row.get("end") or 0)
        if start < 0 or end < start or end > len(full_text):
            raise ValueError(
                "REEXTRACTION_CONTEXT_RANGE_INVALID:"
                + context_id
            )
        context_text = full_text[start:end]
    text_sha256 = str(row.get("text_sha256") or "")
    owned_member_ids = tuple(
        str(unit_id)
        for unit_id in row.get("owned_member_ids") or ()
        if str(unit_id)
    )
    parent_member_ids = tuple(
        str(unit_id)
        for unit_id in row.get("parent_member_ids") or ()
        if str(unit_id)
    )
    context_input = RuleModelClauseContextInput(
        context_id=context_id,
        grouping_version=grouping_version,
        grouping_basis=str(row.get("grouping_basis") or ""),
        section_path=str(row.get("section_path") or ""),
        start=int(row.get("start") or 0),
        end=int(row.get("end") or 0),
        text=context_text,
        text_sha256=text_sha256,
        lead_unit_id=str(row.get("lead_unit_id") or ""),
        members=tuple(members),
        split_index=(
            int(row["split_index"])
            if row.get("split_index") is not None
            else None
        ),
        split_count=int(row.get("split_count") or 1),
        fallback_reason=fallback_reason,
        original_context_length=int(
            row.get("original_context_length")
            or (len(context_text) if fallback_reason else 0)
        ),
        original_context_text_sha256=str(
            row.get("original_context_text_sha256")
            or (text_sha256 if fallback_reason else "")
        ),
        parent_member_ids=parent_member_ids,
        owned_member_ids=owned_member_ids,
    )
    validate_clause_context_input(
        context_input,
        units_by_id=units_by_id,
        error_prefix="REEXTRACTION_CONTEXT",
    )
    return context_input


def reextraction_clause_context_inputs(
    checkpoints: list[Any] | tuple[Any, ...],
    *,
    revision_id: str,
    full_text: str,
    units: tuple[RuleSourceUnit, ...],
    requested_unit_ids: tuple[str, ...],
) -> tuple[RuleModelClauseContextInput, ...]:
    units_by_id = {unit.unit_id: unit for unit in units}
    ordered_rows: list[
        tuple[int, int, Mapping[str, Any], tuple[str, ...]]
    ] = []
    fallback_failures: list[tuple[str, tuple[str, ...]]] = []
    for checkpoint in checkpoints:
        source_revision_id = str(
            getattr(checkpoint, "source_revision_id", "")
            or (
                checkpoint.get("source_revision_id", "")
                if isinstance(checkpoint, Mapping)
                else ""
            )
        )
        if source_revision_id != str(revision_id):
            continue
        batch_index = int(
            getattr(
                checkpoint,
                "initial_batch_index",
                (
                    checkpoint.get("initial_batch_index", 0)
                    if isinstance(checkpoint, Mapping)
                    else 0
                ),
            )
            or 0
        )
        raw_contexts = getattr(
            checkpoint,
            "clause_contexts",
            (
                checkpoint.get("clause_contexts", ())
                if isinstance(checkpoint, Mapping)
                else ()
            ),
        )
        for row_index, raw_row in enumerate(raw_contexts or ()):
            if not isinstance(raw_row, Mapping):
                continue
            row = dict(raw_row)
            owned_ids = _checkpoint_context_owned_member_ids(row)
            if not owned_ids:
                continue
            ordered_rows.append(
                (batch_index, row_index, row, owned_ids)
            )
        raw_fallbacks = getattr(
            checkpoint,
            "clause_context_fallbacks",
            (
                checkpoint.get("clause_context_fallbacks", ())
                if isinstance(checkpoint, Mapping)
                else ()
            ),
        )
        for fallback in raw_fallbacks or ():
            if not isinstance(fallback, Mapping):
                continue
            for failure in fallback.get("failures") or ():
                if not isinstance(failure, Mapping):
                    continue
                failure_code = str(
                    failure.get("failure_code")
                    or "CONTEXT_SIZE_FALLBACK"
                )
                fallback_failures.append(
                    (
                        failure_code,
                        tuple(
                            str(unit_id)
                            for unit_id in failure.get(
                                "owned_member_ids"
                            )
                            or ()
                        ),
                    )
                )
    selected_rows: dict[
        tuple[Any, ...], tuple[int, int, Mapping[str, Any]]
    ] = {}
    for unit_id in requested_unit_ids:
        matches = [
            (batch_index, row_index, row)
            for batch_index, row_index, row, owned_ids in ordered_rows
            if unit_id in owned_ids
        ]
        if not matches:
            for failure_code, owned_ids in fallback_failures:
                if unit_id in owned_ids:
                    raise ValueError(
                        "REEXTRACTION_CONTEXT_SIZE_FAILURE:"
                        + failure_code
                    )
            raise ValueError(
                "REEXTRACTION_CONTEXT_SNAPSHOT_MISSING:"
                + unit_id
            )
        if len(matches) > 1:
            raise ValueError(
                "REEXTRACTION_CONTEXT_TARGET_AMBIGUOUS:"
                + unit_id
            )
        batch_index, row_index, row = matches[0]
        row_key = (
            str(row.get("context_id") or ""),
            row.get("split_index"),
            tuple(
                str(unit_id)
                for unit_id in row.get("owned_member_ids") or ()
            ),
            str(row.get("text_sha256") or ""),
        )
        selected_rows.setdefault(
            row_key,
            (batch_index, row_index, row),
        )
    ordered_selected = sorted(
        selected_rows.values(),
        key=lambda item: (item[0], item[1]),
    )
    return tuple(
        _clause_context_input_from_checkpoint_row(
            row,
            full_text=full_text,
            units_by_id=units_by_id,
        )
        for _batch_index, _row_index, row in ordered_selected
    )


def load_reextraction_clause_contexts(
    dsn: str,
    job: Mapping[str, Any],
    *,
    unit_set: RuleSourceUnitSet,
    requested_unit_ids: tuple[str, ...],
) -> tuple[RuleModelClauseContextInput, ...]:
    checkpoints = (
        PostgresRuleExtractionCheckpointStore(dsn).load_batch(
            str(job["batch_id"])
        )
    )
    return reextraction_clause_context_inputs(
        checkpoints,
        revision_id=str(job["revision_id"]),
        full_text=str(job["full_text"]),
        units=unit_set.units,
        requested_unit_ids=requested_unit_ids,
    )


def reextraction_context_candidates_from_rows(
    rows: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
    *,
    units: tuple[RuleSourceUnit, ...],
    member_unit_ids: set[str],
) -> tuple[dict[str, Any], ...]:
    units_by_id = {unit.unit_id: unit for unit in units}
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        unit_id = str(row.get("mapped_unit_id") or "")
        unit = units_by_id.get(unit_id)
        normalized_rule = row.get("normalized_rule")
        if (
            unit is None
            or unit_id not in member_unit_ids
            or not isinstance(normalized_rule, Mapping)
            or str(row.get("source_text") or "") != unit.text
            or str(row.get("source_sha256") or "").strip()
            != unit.text_sha256
        ):
            continue
        candidate_id = str(row.get("candidate_id") or "")
        identity = (unit_id, candidate_id)
        if not candidate_id or identity in seen:
            continue
        seen.add(identity)
        candidates.append(
            {
                "candidate_id": candidate_id,
                "doc_id": row.get("doc_id"),
                "chunk_id": row.get("chunk_id"),
                "source_unit_id": unit_id,
                "source_section": (
                    str(row.get("source_section") or "")
                    or unit.source_section
                ),
                "source_text": unit.text,
                "source_sha256": unit.text_sha256,
                "clause_classification": str(
                    row.get("clause_classification") or ""
                ),
                "normalized_rule": copy.deepcopy(
                    dict(normalized_rule)
                ),
                "compile_status": str(
                    row.get("compile_status") or ""
                ),
                "compile_reason": str(
                    row.get("compile_reason") or ""
                ),
                "requires_manual_review": bool(
                    row.get("requires_manual_review")
                ),
            }
        )
    return tuple(candidates)


def load_reextraction_context_candidates(
    conn,
    *,
    job: Mapping[str, Any],
    unit_set: RuleSourceUnitSet,
    frozen_contexts: tuple[RuleModelClauseContextInput, ...],
    excluded_unit_ids: tuple[str, ...] = (),
) -> tuple[dict[str, Any], ...]:
    excluded = set(excluded_unit_ids)
    member_unit_ids = {
        str(member.unit_id)
        for context in frozen_contexts
        if str(
            getattr(context, "grouping_version", "") or ""
        )
        == CLAUSE_CONTEXT_GROUPING_VERSION_V3
        for member in context.members
        if str(member.unit_id) not in excluded
    }
    if not member_unit_ids:
        return ()
    rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT mapped.unit_id AS mapped_unit_id,
                   candidate.candidate_id::text AS candidate_id,
                   candidate.doc_id, candidate.chunk_id,
                   candidate.source_section, candidate.source_text,
                   candidate.source_sha256,
                   candidate.clause_classification,
                   candidate.normalized_rule,
                   candidate.compile_status,
                   candidate.compile_reason,
                   candidate.requires_manual_review
            FROM rule_source_unit_candidate mapped
            JOIN rule_extraction_candidate candidate
              ON candidate.candidate_id = mapped.candidate_id
            WHERE mapped.batch_id = %s::uuid
              AND mapped.active
              AND mapped.unit_id = ANY(%s::text[])
              AND candidate.normalized_rule IS NOT NULL
            ORDER BY mapped.unit_id, candidate.candidate_id
            """,
            (
                str(job["batch_id"]),
                sorted(member_unit_ids),
            ),
        ).fetchall()
    ]
    return reextraction_context_candidates_from_rows(
        rows,
        units=unit_set.units,
        member_unit_ids=member_unit_ids,
    )


def resolve_source_unit_reextraction(extraction_version: str):
    selected = resolve_extraction_version(
        str(extraction_version or SOURCE_UNIT_EXTRACTION_VERSION_V3)
    )
    if selected.extraction_version not in SOURCE_UNIT_EXTRACTION_VERSIONS:
        raise ValueError("REEXTRACTION_EXTRACTION_VERSION_UNSUPPORTED")
    return selected


def select_reextraction_targets(
    *,
    requested_unit_ids: tuple[str, ...],
    frozen_contexts: tuple[Any, ...],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    states: dict[str, str] = {}
    for context in frozen_contexts:
        for member in getattr(context, "members", ()) or ():
            unit_id = str(getattr(member, "unit_id", "") or "")
            if unit_id not in requested_unit_ids:
                continue
            state = str(getattr(member, "state", "") or "")
            existing = states.get(unit_id)
            if existing is not None and existing != state:
                raise ValueError(
                    "REEXTRACTION_CONTEXT_STATE_CONFLICT:"
                    + unit_id
                )
            states[unit_id] = state
    mutable = tuple(
        unit_id
        for unit_id in requested_unit_ids
        if states.get(unit_id) == "OPEN"
    )
    locked = tuple(
        unit_id
        for unit_id in requested_unit_ids
        if states.get(unit_id) == "LOCKED"
    )
    missing = [
        unit_id
        for unit_id in requested_unit_ids
        if unit_id not in states
    ]
    if missing:
        raise ValueError(
            "REEXTRACTION_CONTEXT_SNAPSHOT_MISSING:"
            + ",".join(missing)
        )
    invalid = [
        unit_id
        for unit_id in requested_unit_ids
        if states[unit_id] not in {"OPEN", "LOCKED"}
    ]
    if invalid:
        raise ValueError(
            "REEXTRACTION_CONTEXT_STATE_INVALID:"
            + ",".join(invalid)
        )
    if not mutable:
        raise ValueError(
            "REEXTRACTION_TARGET_LOCKED:"
            + ",".join(locked or requested_unit_ids)
        )
    return mutable, locked


def prepare_reextraction_clause_contexts(
    args: argparse.Namespace,
    job: Mapping[str, Any],
    *,
    unit_set: RuleSourceUnitSet,
    requested_unit_ids: tuple[str, ...],
) -> tuple[
    tuple[RuleModelClauseContextInput, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    uses_complete_clause_contexts = requires_complete_clause_contexts(
        str(job.get("extraction_version") or "")
    )
    if not uses_complete_clause_contexts:
        return (), requested_unit_ids, ()
    frozen_contexts = load_reextraction_clause_contexts(
        args.dsn,
        job,
        unit_set=unit_set,
        requested_unit_ids=requested_unit_ids,
    )
    mutable, locked = select_reextraction_targets(
        requested_unit_ids=requested_unit_ids,
        frozen_contexts=frozen_contexts,
    )
    return frozen_contexts, mutable, locked


def build_reextraction_feedback_payload(
    job: Mapping[str, Any],
    *,
    requested_unit_ids: tuple[str, ...],
    mutable_requested_unit_ids: tuple[str, ...],
    locked_requested_unit_ids: tuple[str, ...],
    frozen_contexts: tuple[RuleModelClauseContextInput, ...],
) -> dict[str, Any]:
    payload = {
        "feedback_kind": str(job["feedback_kind"]),
        "reason_code": str(job["reason_code"]),
        "reason_label": str(job["reason_label"]),
        "review_note": str(job["review_note"]),
        "semantic_rule_id": str(
            job.get("semantic_rule_id") or ""
        ),
        "requested_unit_ids": list(requested_unit_ids),
        "mutable_requested_unit_ids": list(
            mutable_requested_unit_ids
        ),
        "locked_requested_unit_ids": list(
            locked_requested_unit_ids
        ),
        "original_candidate_rule": str(
            job.get("original_rule") or ""
        ),
    }
    if frozen_contexts:
        payload.update(
            {
                "clause_context_ids": [
                    context.context_id
                    for context in frozen_contexts
                ],
                "clause_context_grouping_versions": sorted(
                    {
                        context.grouping_version
                        for context in frozen_contexts
                    }
                ),
            }
        )
    return payload


def process_source_unit_reextraction(
    args: argparse.Namespace,
    stub,
    *,
    job: dict[str, Any],
    session_id: str,
    run_id: str,
) -> dict[str, Any]:
    requested_unit_ids = tuple(
        str(unit_id) for unit_id in job.get("requested_unit_ids") or ()
    )
    if not requested_unit_ids:
        raise ValueError("REEXTRACTION_REQUESTED_UNITS_EMPTY")
    if (
        job["source_snapshot_sha256"]
        != job["batch_source_snapshot_sha256"]
    ):
        raise ValueError("REEXTRACTION_SOURCE_SNAPSHOT_MISMATCH")
    unit_set = load_reextraction_source_units(args.dsn, job)
    requested_set = set(requested_unit_ids)
    known_set = {unit.unit_id for unit in unit_set.units}
    if requested_set - known_set:
        raise ValueError("REEXTRACTION_JOB_UNIT_SET_MISMATCH")
    (
        frozen_clause_contexts,
        mutable_requested_unit_ids,
        locked_requested_unit_ids,
    ) = prepare_reextraction_clause_contexts(
        args,
        job,
        unit_set=unit_set,
        requested_unit_ids=requested_unit_ids,
    )
    hard_cue_inventory_version = str(
        job.get("hard_cue_inventory_version")
        or HARD_CUE_INVENTORY_VERSION
    )
    cue_inventory = inventory_hard_cues(
        unit_set.units,
        version=hard_cue_inventory_version,
    )
    snapshot_plan = build_outcome_coverage_plan(
        unit_set,
        cue_inventory,
        {},
        {},
    )
    if snapshot_plan.unit_snapshot_sha256 != job["unit_snapshot_sha256"]:
        raise ValueError("REEXTRACTION_UNIT_SNAPSHOT_MISMATCH")

    province_adapter = None
    binding_deferred_reason = ""
    frozen_context_candidates: tuple[dict[str, Any], ...] = ()
    with psycopg.connect(args.dsn, row_factory=dict_row) as conn:
        frozen_context_candidates = (
            load_reextraction_context_candidates(
                conn,
                job=job,
                unit_set=unit_set,
                frozen_contexts=frozen_clause_contexts,
                excluded_unit_ids=mutable_requested_unit_ids,
            )
        )
        shared_policy_catalog = load_active_shared_policy_catalog(conn)
        profile_fields = load_profile_fields(
            conn,
            args.config_release_id,
        )
        provinces = tuple(job.get("provinces") or ())
        if len(provinces) == 1:
            (
                province_adapter,
                binding_deferred_reason,
            ) = _province_adapter_for_binding(
                provinces[0],
                int(job["application_year"]),
            )
        if binding_deferred_reason:
            plan_rows = []
        else:
            plan_rows, _ = load_candidate_plan(conn, job)
        if province_adapter is not None:
            province_adapter = province_adapter.with_major_aliases(
                load_binding_alias_resolutions(
                    conn,
                    province=provinces[0],
                    application_year=int(job["application_year"]),
                )
            )
    feedback_payload = build_reextraction_feedback_payload(
        job,
        requested_unit_ids=requested_unit_ids,
        mutable_requested_unit_ids=mutable_requested_unit_ids,
        locked_requested_unit_ids=locked_requested_unit_ids,
        frozen_contexts=frozen_clause_contexts,
    )
    feedback_context = json.dumps(
        feedback_payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    selected_reextraction = resolve_source_unit_reextraction(
        str(
            job.get("extraction_version")
            or SOURCE_UNIT_EXTRACTION_VERSION_V3
        )
    )
    result = selected_reextraction.extractor.extract(
        CharterRuleExtractionRequest(
            charter=ParsedCharter(
                source_revision_id=str(job["revision_id"]),
                title="",
                school_name=str(job["school_name"]),
                school_id=str(job["university_id"]),
                university_id=int(job["university_id"]),
                application_year=int(job["application_year"]),
                provinces=tuple(job.get("provinces") or ()),
                categories=tuple(job.get("categories") or ()),
                batches=tuple(job.get("batches") or ()),
                text=str(job["full_text"]),
            ),
            plan=EnrollmentPlanSnapshot(
                rows=tuple(dict(row) for row in plan_rows),
                province_adapter=province_adapter,
                binding_deferred_reason=binding_deferred_reason,
            ),
            policy=CharterRuleExtractionPolicy(
                version=str(job["extraction_version"]),
                extraction_skill=str(job["skill_content"]),
                profile_fields=profile_fields,
                prompt_key=str(job["prompt_key"]),
                prompt_version=str(job["prompt_version"]),
                schema_key=str(job["schema_key"]),
                schema_version=str(job["schema_version"]),
                unitization_version=str(
                    job.get("unitization_version") or "source-units-v1"
                ),
                hard_cue_inventory_version=hard_cue_inventory_version,
                source_snapshot_sha256=str(
                    job["source_snapshot_sha256"]
                ),
                clause_context_max_input_chars=(
                    normalize_clause_context_max_input_chars(
                        job.get("clause_context_max_input_chars")
                    )
                ),
                feedback_context=feedback_context,
            ),
            rule_model=GatewayRuleModelAdapter(
                stub,
                batch_id=job["batch_id"],
                config_release_id=args.config_release_id,
                session_id=session_id,
                run_id=run_id,
            ),
            source_units=unit_set,
            hard_cue_inventory=cue_inventory,
            unit_ids=mutable_requested_unit_ids,
            frozen_clause_contexts=frozen_clause_contexts,
            frozen_clause_context_candidates=(
                frozen_context_candidates
            ),
            shared_policy_catalog=shared_policy_catalog,
        )
    )
    validate_reextraction_outcome(job, result)
    valid_candidates = [
        candidate
        for candidate in result.candidates
        if str(candidate.get("clause_classification") or "")
        == "HARD_REQUIREMENT"
        and str(candidate.get("compile_status") or "")
        in {"PENDING", "VALID"}
    ]
    classification = (
        "RULE"
        if valid_candidates
        else str(result.unit_outcomes[0].disposition)
    )
    output = {
        "clause_classification": classification,
        "review_note": "; ".join(
            str(outcome.review_note)
            for outcome in result.unit_outcomes
            if outcome.review_note
        ),
    }
    rows = [
        {"normalized_rule": candidate.get("normalized_rule")}
        for candidate in valid_candidates
    ]
    principle, skill_content, skill_changed = build_skill_draft(
        str(job["skill_content"]),
        job=job,
        candidate_count=len(valid_candidates),
        output=output,
        rows=rows,
    )
    skill_version_id = ""
    if skill_changed:
        skill_version_id = (
            "rule_skill_"
            + sha256_text(
                str(job["job_id"])
                + "\0"
                + sha256_text(skill_content)
            )[:24]
        )
    success_payload = {
        "candidate_count": len(valid_candidates),
        "clause_classification": classification,
        "review_note": output["review_note"],
        "requested_unit_count": len(requested_unit_ids),
        "updated_unit_count": len(mutable_requested_unit_ids),
        "locked_unit_count": len(locked_requested_unit_ids),
    }
    if frozen_clause_contexts:
        success_payload.update(
            {
                "clause_context_ids": [
                    context.context_id
                    for context in frozen_clause_contexts
                ],
                "clause_context_grouping_versions": sorted(
                    {
                        context.grouping_version
                        for context in frozen_clause_contexts
                    }
                ),
            }
        )
    renew_job_lease(
        args.dsn,
        table="rule_reextraction_job",
        job=job,
    )
    persist_source_unit_reextraction(
        args.dsn,
        job=job,
        result=result,
        requested_unit_ids=mutable_requested_unit_ids,
        success_payload=success_payload,
        experience={
            "principle_text": principle,
            "skill_content": skill_content,
            "skill_version_id": skill_version_id,
            "created_by": job["reviewed_by"],
        },
    )
    return {
        "job_id": job["job_id"],
        "feedback_id": job["feedback_id"],
        "status": "SUCCEEDED",
        "candidate_count": len(valid_candidates),
    }


def process_reextraction_jobs_once(
    args: argparse.Namespace,
    stub,
    *,
    limit: int = 3,
) -> dict[str, Any]:
    processed = []
    failures = []
    for _ in range(limit):
        job = claim_reextraction_job(
            args.dsn,
            worker_id=getattr(args, "worker_id", None),
            lease_seconds=int(
                getattr(args, "lease_seconds", LEASE_TTL_SECONDS)
            ),
        )
        if job is None:
            break
        session_id = ""
        run_id = ""
        try:
            session_id, run_id = create_reextraction_runtime(
                args.dsn,
                job_id=job["job_id"],
                config_release_id=args.config_release_id,
                lease_owner=job["lease_owner"],
                lease_epoch=int(job["lease_epoch"]),
            )
            with psycopg.connect(args.dsn, row_factory=dict_row) as conn:
                job["reviewed_by"] = conn.execute(
                    """
                    SELECT reviewed_by
                    FROM rule_extraction_feedback
                    WHERE feedback_id = %s::uuid
                    """,
                    (job["feedback_id"],),
                ).fetchone()["reviewed_by"]
            if (
                job["reextraction_contract_version"]
                == SOURCE_UNIT_REEXTRACT_CONTRACT_VERSION
            ):
                result = process_source_unit_reextraction(
                    args,
                    stub,
                    job=job,
                    session_id=session_id,
                    run_id=run_id,
                )
                finish_internal_run(
                    args.dsn,
                    run_id=run_id,
                    failed=False,
                    stage="RULE_REEXTRACT_COMPLETE",
                )
                processed.append(result)
                continue
            with psycopg.connect(args.dsn, row_factory=dict_row) as conn:
                profile_fields = load_profile_fields(
                    conn,
                    args.config_release_id,
                )
                plan_rows, candidate_plan_text = load_candidate_plan(
                    conn,
                    job,
                )
            output = reextract_clause(
                stub,
                job=job,
                config_release_id=args.config_release_id,
                session_id=session_id,
                run_id=run_id,
                profile_fields=profile_fields,
                candidate_plan_text=candidate_plan_text,
            )
            chunk = {
                "doc_id": job["doc_id"],
                "chunk_id": f"{job['doc_id']}:feedback:{job['feedback_id']}",
                "section_path": job["clause_section"],
                "text": job["clause_text"],
                "context_text": str(job["full_text"])[
                    max(0, int(job["clause_start"]) - 600):
                    int(job["clause_start"])
                ],
                "issuer": job["school_name"],
                "university_id": job["university_id"],
                "application_year": job["application_year"],
                "province": (
                    job["provinces"][0]
                    if len(job["provinces"]) == 1
                    else ""
                ),
                "batch": (
                    job["batches"][0]
                    if len(job["batches"]) == 1
                    else ""
                ),
                "document_type": "charter",
            }
            rows = candidate_rows(
                chunk,
                output,
                profile_fields=profile_fields,
                plan_rows=plan_rows,
            )
            renew_job_lease(
                args.dsn,
                table="rule_reextraction_job",
                job=job,
            )
            result = persist_reextraction_success(
                args.dsn,
                job=job,
                rows=rows,
                output=output,
            )
            finish_internal_run(
                args.dsn,
                run_id=run_id,
                failed=False,
                stage="RULE_REEXTRACT_COMPLETE",
            )
            processed.append(
                {
                    "job_id": job["job_id"],
                    "feedback_id": job["feedback_id"],
                    "status": "SUCCEEDED",
                    "candidate_count": len(result["candidate_ids"]),
                }
            )
        except Exception as exc:
            fail_job_if_owned(
                args.dsn,
                table="rule_reextraction_job",
                job=job,
                error_message=str(exc),
            )
            if run_id:
                finish_internal_run(
                    args.dsn,
                    run_id=run_id,
                    failed=True,
                    stage="RULE_REEXTRACT_FAILED",
                )
            failures.append(
                {
                    "job_id": job["job_id"],
                    "feedback_id": job["feedback_id"],
                    "status": "FAILED",
                    "error": str(exc),
                }
            )
    return {
        "processed": len(processed),
        "results": processed,
        "failures": failures,
    }


def process_pending_once(
    args: argparse.Namespace,
    *,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    resolve_extraction_version(args.extraction_version)
    requested_policy_version = str(
        getattr(args, "rollout_policy_version", "") or ""
    )
    with psycopg.connect(
        args.dsn,
        row_factory=dict_row,
        autocommit=True,
    ) as conn:
        if not try_acquire_extraction_pending_lock(conn):
            return {
                "processed": 0,
                "results": [],
                "failures": [],
                "skipped": "EXTRACTION_ALREADY_RUNNING",
            }
        try:
            selection = (
                resolve_worker_policy(
                    conn,
                    requested_policy_version=requested_policy_version,
                )
                if requested_policy_version
                else resolve_optional_worker_policy(conn)
            )
            selected_model_id = (
                str(getattr(selection, "model_id", "") or "")
                if selection is not None
                else ""
            )
            if selected_model_id and selected_model_id != args.model_id:
                raise ValueError(
                    "RULE_EXTRACTION_POLICY_MODEL_MISMATCH"
                )
            if args.reprocess_import_id:
                pending = load_import_items(
                    args.dsn,
                    args.reprocess_import_id,
                )
            else:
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
                    extraction_version=(
                        selection.extraction_version
                        if selection is not None
                        else args.extraction_version
                    ),
                    rollout_policy_version=(
                        selection.policy_version
                        if selection is not None
                        else ""
                    ),
                    rollout_role=(
                        selection.rollout_role
                        if selection is not None
                        else "CONTROL"
                    ),
                    batch_concurrency=(
                        selection.batch_concurrency
                        if selection is not None
                        else 1
                    ),
                    clause_context_max_input_chars=(
                        getattr(
                            selection,
                            "clause_context_max_input_chars",
                            CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
                        )
                        if selection is not None
                        else CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
                    ),
                    prefilter_mode=(
                        getattr(
                            selection,
                            "prefilter_mode",
                            PREFILTER_MODE_DISABLED,
                        )
                        if selection is not None
                        else PREFILTER_MODE_DISABLED
                    ),
                    prefilter_prompt_version=(
                        getattr(
                            selection,
                            "prefilter_prompt_version",
                            "",
                        )
                        if selection is not None
                        else ""
                    ),
                    prefilter_schema_version=(
                        getattr(
                            selection,
                            "prefilter_schema_version",
                            "",
                        )
                        if selection is not None
                        else ""
                    ),
                    prefilter_route_version=(
                        getattr(
                            selection,
                            "prefilter_route_version",
                            "",
                        )
                        if selection is not None
                        else ""
                    ),
                    prefilter_attestation_id=(
                        getattr(
                            selection,
                            "prefilter_attestation_id",
                            "",
                        )
                        if selection is not None
                        else ""
                    ),
                    prefilter_max_units_per_request=(
                        getattr(
                            selection,
                            "prefilter_max_units_per_request",
                            12,
                        )
                        if selection is not None
                        else 12
                    ),
                    prefilter_repack_enabled=(
                        getattr(
                            selection,
                            "prefilter_repack_enabled",
                            False,
                        )
                        if selection is not None
                        else False
                    ),
                    expected_extraction_skill_sha256=(
                        str(
                            getattr(
                                selection,
                                "extraction_skill_sha256",
                                "",
                            )
                            or ""
                        )
                        if selection is not None
                        else ""
                    ),
                    prompt_version=(
                        selection.prompt_version
                        if selection is not None
                        else ""
                    ),
                    schema_version=(
                        selection.schema_version
                        if selection is not None
                        else ""
                    ),
                    unitization_version=(
                        selection.unitization_version
                        if selection is not None
                        else ""
                    ),
                    hard_cue_inventory_version=(
                        selection.hard_cue_inventory_version
                        if selection is not None
                        else ""
                    ),
                    stop_event=stop_event,
                )
        finally:
            release_extraction_pending_lock(conn)


def process_worker_once(
    args: argparse.Namespace,
    *,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    extraction_args = args
    if not getattr(args, "reprocess_import_id", ""):
        extraction_args = copy.copy(args)
        extraction_args.limit = 1
    extraction = process_pending_once(
        extraction_args,
        stop_event=stop_event,
    )
    if stop_event is not None and stop_event.is_set():
        return extraction
    with grpc.insecure_channel(args.gateway) as channel:
        stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
        projection = process_charter_rule_projection_jobs_once(args, stub)
        reextraction = process_reextraction_jobs_once(args, stub)
    extraction["processed"] += (
        projection["processed"] + reextraction["processed"]
    )
    extraction.setdefault("results", []).extend(projection["results"])
    extraction.setdefault("failures", []).extend(projection["failures"])
    extraction.setdefault("results", []).extend(reextraction["results"])
    extraction.setdefault("failures", []).extend(reextraction["failures"])
    return extraction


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
            lambda: process_worker_once(
                args,
                stop_event=stop_event,
            ),
            poll_interval=args.poll_interval,
            stop_event=stop_event,
        )
        return
    summary = process_worker_once(args)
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
