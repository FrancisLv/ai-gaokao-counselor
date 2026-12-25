#!/usr/bin/env python3
"""显式发布、切换与回滚版本化概率/报告解释 release。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle.release_runtime import (  # noqa: E402
    CURRENT_RELEASE_RUNTIME_CONFIG,
    PROBABILITY_ALGORITHM_V2,
    ReleaseRuntimeConfig,
    ReleaseRuntimeConfigError,
    resolve_release_runtime_config,
)
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    answer_schema,
    plan_schema,
    report_explain_contract_identity,
    report_explain_prompt_contract,
)
from eval.eval_run import verify_eval_run  # noqa: E402
from eval.versioned_release import (  # noqa: E402
    ActivationEvidence,
    EvidenceRef,
    VersionedReleaseEvidenceError,
    build_release_manifest,
    canonical_manifest_sha256,
    prompt_template_sha256,
    response_schema_sha256,
    sha256_json,
    validate_activation_evidence,
    validate_algorithm_golden,
    validate_release_manifest,
    versioned_release_id,
)


DEFAULT_SCOPE = "default"
ROLLBACK_EVIDENCE_KIND = "ROLLBACK_DECISION"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "版本化概率算法与报告解释契约的发布、切换和回滚"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser(
        "prepare",
        help="创建内容哈希 STAGING release 并复制基础 release 配置",
    )
    prepare.add_argument("--dsn", required=True)
    prepare.add_argument("--base-release-id", required=True)
    prepare.add_argument("--actor", required=True)
    prepare.add_argument(
        "--algorithm-golden",
        type=Path,
        required=True,
    )
    prepare.add_argument(
        "--parameter-version",
        default=(
            CURRENT_RELEASE_RUNTIME_CONFIG.probability_parameter_version
        ),
    )
    prepare.add_argument(
        "--report-explain-contract",
        default=CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    )

    activate = subparsers.add_parser(
        "activate",
        help="校验完整证据后发布并切换到目标 release",
    )
    activate.add_argument("--dsn", required=True)
    activate.add_argument("--release-id", required=True)
    activate.add_argument("--actor", required=True)
    activate.add_argument(
        "--algorithm-golden",
        type=Path,
        required=True,
    )
    activate.add_argument(
        "--distribution-gate",
        type=Path,
        required=True,
    )
    activate.add_argument(
        "--report-explain-eval",
        type=Path,
        required=True,
    )
    activate.add_argument(
        "--real-model-baseline",
        type=Path,
        required=True,
    )
    activate.add_argument(
        "--human-signoff",
        type=Path,
        required=True,
    )

    rollback = subparsers.add_parser(
        "rollback",
        help="追加回退操作，不修改历史 release、run 或报告",
    )
    rollback.add_argument("--dsn", required=True)
    rollback.add_argument("--actor", required=True)
    rollback.add_argument("--reason", required=True)
    rollback.add_argument("--to-release-id")
    rollback.add_argument("--evidence", type=Path)

    status = subparsers.add_parser(
        "status",
        help="显示当前 active release 与版本绑定",
    )
    status.add_argument("--dsn", required=True)
    return parser.parse_args(argv)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _advisory_lock(conn, scope: str = DEFAULT_SCOPE) -> None:
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        (f"runtime-release-operation|{scope}",),
    )


def _latest_switch_operation(conn) -> dict[str, Any] | None:
    return conn.execute(
        """
        SELECT operation_id, operation_type, release_id,
               previous_release_id, operator_id,
               probability_algorithm_version,
               probability_parameter_version,
               report_explain_contract_version,
               evidence_refs, evidence_bundle_sha256, created_at
        FROM runtime_release_operation
        WHERE scope = %s
          AND operation_type IN ('ACTIVATE', 'ROLLBACK')
        ORDER BY operation_id DESC
        LIMIT 1
        """,
        (DEFAULT_SCOPE,),
    ).fetchone()


def _current_active_release_id(
    conn,
) -> str | None:
    row = conn.execute(
        """
        SELECT r.release_id
        FROM release r
        WHERE r.release_id = COALESCE(
            (
                SELECT operation.release_id
                FROM runtime_release_operation operation
                WHERE operation.scope = %s
                  AND operation.operation_type IN (
                      'ACTIVATE',
                      'ROLLBACK'
                  )
                ORDER BY operation.operation_id DESC
                LIMIT 1
            ),
            (
                SELECT fallback.release_id
                FROM release fallback
                WHERE fallback.status = 'PUBLISHED'
                  AND fallback.revoked_at IS NULL
                ORDER BY
                    fallback.published_at DESC NULLS LAST,
                    fallback.created_at DESC,
                    fallback.release_id DESC
                LIMIT 1
            )
        )
          AND r.status = 'PUBLISHED'
          AND r.revoked_at IS NULL
        LIMIT 1
        """,
        (DEFAULT_SCOPE,),
    ).fetchone()
    return str(row["release_id"]) if row is not None else None


def _copy_statement(
    conn,
    *,
    table: str,
    columns: tuple[str, ...],
    base_release_id: str,
    target_release_id: str,
) -> None:
    target_columns = ", ".join(columns)
    source_columns = ", ".join(columns[1:])
    conn.execute(
        f"""
        INSERT INTO {table} ({target_columns})
        SELECT %s, {source_columns}
        FROM {table}
        WHERE release_id = %s
        ON CONFLICT DO NOTHING
        """,
        (target_release_id, base_release_id),
    )


def _copy_release_configuration(
    conn,
    *,
    base_release_id: str,
    target_release_id: str,
    actor: str,
) -> None:
    statements = (
        (
            "release_scope",
            (
                "release_id",
                "province",
                "application_year",
                "category",
                "batch",
            ),
        ),
        (
            "release_component",
            (
                "release_id",
                "component_type",
                "dataset_key",
                "component_version",
                "content_sha256",
            ),
        ),
        (
            "release_charter_rule_set",
            ("release_id", "rule_set_id"),
        ),
        (
            "region_preset_catalog",
            (
                "release_id",
                "catalog_version",
                "provinces",
                "presets",
            ),
        ),
        (
            "release_policy_doc",
            ("release_id", "doc_id", "chunk_set_version"),
        ),
        (
            "release_policy_index",
            (
                "release_id",
                "embedding_model",
                "embedding_dim",
                "index_version",
            ),
        ),
        (
            "release_policy_relevance",
            (
                "release_id",
                "policy_version",
                "min_vector_similarity",
                "min_keyword_similarity",
            ),
        ),
        (
            "release_policy_rerank",
            (
                "release_id",
                "enabled",
                "model_name",
                "config_version",
                "timeout_ms",
            ),
        ),
        (
            "llm_prompt_template",
            (
                "release_id",
                "prompt_template_key",
                "prompt_template_version",
                "system_template",
                "user_template",
                "template_sha256",
                "status",
                "published_at",
                "revoked_at",
                "created_at",
            ),
        ),
        (
            "llm_response_schema",
            (
                "release_id",
                "response_schema_key",
                "response_schema_version",
                "schema_json",
                "schema_sha256",
                "status",
                "published_at",
                "revoked_at",
                "created_at",
            ),
        ),
        (
            "llm_model_allowlist",
            (
                "release_id",
                "model_id",
                "provider",
                "enabled",
                "created_at",
            ),
        ),
        (
            "llm_role_route",
            (
                "release_id",
                "role",
                "route_version",
                "primary_model_id",
                "fallback_model_ids",
                "max_output_tokens",
                "timeout_ms",
                "max_attempts",
                "price_table_version",
                "created_at",
                "requires_response_schema",
                "allowed_data_classes",
                "allow_result_cache",
            ),
        ),
        (
            "rule_coverage",
            (
                "release_id",
                "rule_type",
                "scope",
                "status",
                "covered_data_sources",
                "notes",
                "created_at",
            ),
        ),
        (
            "rule_coverage_attestation",
            (
                "release_id",
                "rule_type",
                "scope",
                "batch_id",
                "source_snapshot_sha256",
                "reviewed_by",
                "reviewed_at",
                "notes",
                "review_plan_id",
            ),
        ),
    )
    for table, columns in statements:
        _copy_statement(
            conn,
            table=table,
            columns=columns,
            base_release_id=base_release_id,
            target_release_id=target_release_id,
        )
    rule_version_mapping = _copy_published_rules(
        conn,
        base_release_id=base_release_id,
        target_release_id=target_release_id,
        actor=actor,
    )
    _copy_rule_province_activation(
        conn,
        base_release_id=base_release_id,
        target_release_id=target_release_id,
        actor=actor,
        rule_version_mapping=rule_version_mapping,
    )
    conn.execute(
        "SELECT ensure_region_preset_catalog(%s)",
        (target_release_id,),
    )


def _copy_published_rules(
    conn,
    *,
    base_release_id: str,
    target_release_id: str,
    actor: str,
) -> dict[str, str]:
    rows = conn.execute(
        """
        SELECT rule_id, version, rule_key, rule_type, scope,
               required_profile_fields, expression,
               outcome_when_true, reason_code, valid_from, valid_to,
               source_evidence, created_by, expression_version,
               reviewed_by, reviewed_at, published_by, published_at
        FROM rule_version
        WHERE release_id = %s
          AND review_status = 'PUBLISHED'
          AND (valid_to IS NULL OR valid_to > clock_timestamp())
        ORDER BY rule_id, version
        """,
        (base_release_id,),
    ).fetchall()
    now = datetime.now(timezone.utc)
    next_versions: dict[str, int] = {}
    mapping: dict[str, str] = {}
    for row in rows:
        if row["rule_id"] not in next_versions:
            next_versions[row["rule_id"]] = conn.execute(
                """
                SELECT COALESCE(MAX(version), 0) + 1 AS version
                FROM rule_version
                WHERE rule_id = %s
                """,
                (row["rule_id"],),
            ).fetchone()["version"]
        next_version = next_versions[row["rule_id"]]
        next_versions[row["rule_id"]] = next_version + 1
        evidence = list(row["source_evidence"] or ())
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                raise VersionedReleaseEvidenceError(
                    "rule source_evidence must contain objects"
                )
            evidence[index] = {
                **item,
                "release_id": target_release_id,
            }
        conn.execute(
            """
            INSERT INTO rule_version (
                rule_id, version, rule_key, rule_type, scope,
                required_profile_fields, expression,
                outcome_when_true, reason_code, review_status,
                valid_from, valid_to, release_id, source_evidence,
                created_by, expression_version
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, 'DRAFT', %s, %s, %s, %s, %s, %s
            )
            """,
            (
                row["rule_id"],
                next_version,
                row["rule_key"],
                row["rule_type"],
                Jsonb(row["scope"]),
                Jsonb(row["required_profile_fields"]),
                Jsonb(row["expression"]),
                row["outcome_when_true"],
                row["reason_code"],
                row["valid_from"],
                row["valid_to"],
                target_release_id,
                Jsonb(evidence),
                row["created_by"] or actor,
                row["expression_version"],
            ),
        )
        mapping[
            f"{row['rule_id']}@{row['version']}"
        ] = f"{row['rule_id']}@{next_version}"
        conn.execute(
            """
            UPDATE rule_version
            SET review_status = 'REVIEWED',
                reviewed_by = %s,
                reviewed_at = %s
            WHERE rule_id = %s
              AND version = %s
              AND release_id = %s
            """,
            (
                row["reviewed_by"] or actor,
                row["reviewed_at"] or now,
                row["rule_id"],
                next_version,
                target_release_id,
            ),
        )
        conn.execute(
            """
            UPDATE rule_version
            SET review_status = 'PUBLISHED',
                published_by = %s,
                published_at = %s
            WHERE rule_id = %s
              AND version = %s
              AND release_id = %s
            """,
            (
                row["published_by"] or actor,
                row["published_at"] or now,
                row["rule_id"],
                next_version,
                target_release_id,
            ),
        )
    return mapping


def _copy_rule_province_activation(
    conn,
    *,
    base_release_id: str,
    target_release_id: str,
    actor: str,
    rule_version_mapping: dict[str, str],
) -> None:
    rows = conn.execute(
        """
        SELECT province, application_year, status,
               adapter_version, adapter_sha256,
               plan_snapshot_sha256, manifest,
               rule_set_ids, rule_version_keys,
               execution_snapshot_sha256s, data_revision_set_id
        FROM rule_province_activation
        WHERE release_id = %s
          AND status = 'ACTIVE'
        ORDER BY province, application_year
        """,
        (base_release_id,),
    ).fetchall()
    for row in rows:
        old_keys = list(row["rule_version_keys"] or ())
        missing = [
            key for key in old_keys
            if key not in rule_version_mapping
        ]
        if missing:
            raise VersionedReleaseEvidenceError(
                "active province rule version cannot be carried: "
                + ", ".join(missing)
            )
        new_keys = [
            rule_version_mapping[key]
            for key in old_keys
        ]
        manifest = dict(row["manifest"] or {})
        manifest["release_id"] = target_release_id
        manifest["rule_version_keys"] = new_keys
        manifest_sha256 = sha256_json(manifest)
        conn.execute(
            """
            INSERT INTO rule_province_activation (
                release_id, province, application_year, status,
                adapter_version, adapter_sha256,
                plan_snapshot_sha256, manifest_sha256, manifest,
                rule_set_ids, rule_version_keys,
                execution_snapshot_sha256s, data_revision_set_id,
                activated_by, activation_reason,
                activated_at, updated_at
            ) VALUES (
                %s, %s, %s, 'ACTIVE', %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                clock_timestamp(), clock_timestamp()
            )
            ON CONFLICT (release_id, province, application_year)
            DO NOTHING
            """,
            (
                target_release_id,
                row["province"],
                row["application_year"],
                row["adapter_version"],
                row["adapter_sha256"],
                row["plan_snapshot_sha256"],
                manifest_sha256,
                Jsonb(manifest),
                list(row["rule_set_ids"] or ()),
                new_keys,
                list(row["execution_snapshot_sha256s"] or ()),
                row["data_revision_set_id"],
                actor,
                f"VERSIONED_RELEASE_COPY:{base_release_id}",
            ),
        )
def _ensure_prompt(
    conn,
    *,
    release_id: str,
    key: str,
    version: str,
    system: str,
    user: str,
) -> None:
    digest = prompt_template_sha256(system, user)
    existing = conn.execute(
        """
        SELECT system_template, user_template, template_sha256
        FROM llm_prompt_template
        WHERE release_id = %s
          AND prompt_template_key = %s
          AND prompt_template_version = %s
        """,
        (release_id, key, version),
    ).fetchone()
    if existing is not None:
        if (
            existing["system_template"] != system
            or existing["user_template"] != user
            or existing["template_sha256"] != digest
        ):
            raise VersionedReleaseEvidenceError(
                f"prompt conflict: {key}@{version}"
            )
        return
    conn.execute(
        """
        INSERT INTO llm_prompt_template (
            release_id, prompt_template_key,
            prompt_template_version, system_template,
            user_template, template_sha256
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (release_id, key, version, system, user, digest),
    )


def _ensure_schema(
    conn,
    *,
    release_id: str,
    key: str,
    version: str,
    schema: dict[str, Any],
) -> None:
    digest = response_schema_sha256(schema)
    existing = conn.execute(
        """
        SELECT schema_sha256
        FROM llm_response_schema
        WHERE release_id = %s
          AND response_schema_key = %s
          AND response_schema_version = %s
        """,
        (release_id, key, version),
    ).fetchone()
    if existing is not None:
        if existing["schema_sha256"] != digest:
            raise VersionedReleaseEvidenceError(
                f"schema conflict: {key}@{version}"
            )
        return
    conn.execute(
        """
        INSERT INTO llm_response_schema (
            release_id, response_schema_key,
            response_schema_version, schema_json, schema_sha256
        ) VALUES (%s, %s, %s, %s, %s)
        """,
        (
            release_id,
            key,
            version,
            Jsonb(schema),
            digest,
        ),
    )


def _ensure_report_explain_contract(
    conn,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
) -> None:
    contract = report_explain_prompt_contract(
        runtime.report_explain_contract_version
    )
    _ensure_prompt(
        conn,
        release_id=release_id,
        key=contract.plan_prompt_key,
        version=contract.plan_prompt_version,
        system=contract.plan_system,
        user=contract.plan_user,
    )
    _ensure_prompt(
        conn,
        release_id=release_id,
        key=contract.answer_prompt_key,
        version=contract.answer_prompt_version,
        system=contract.answer_system,
        user=contract.answer_user,
    )
    _ensure_schema(
        conn,
        release_id=release_id,
        key=contract.plan_schema_key,
        version=contract.plan_schema_version,
        schema=plan_schema(),
    )
    _ensure_schema(
        conn,
        release_id=release_id,
        key=contract.answer_schema_key,
        version=contract.answer_schema_version,
        schema=answer_schema(),
    )
    route = conn.execute(
        """
        SELECT route_version
        FROM llm_role_route
        WHERE release_id = %s
          AND role = 'report_explain'
        """,
        (release_id,),
    ).fetchone()
    if route is None:
        raise VersionedReleaseEvidenceError(
            "prepared release lacks report_explain route"
        )
    if route["route_version"] != contract.model_route_version:
        raise VersionedReleaseEvidenceError(
            "prepared release report_explain route version mismatch"
        )


def _verify_contract_records(
    conn,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
) -> None:
    contract = report_explain_prompt_contract(
        runtime.report_explain_contract_version
    )
    expected_prompts = (
        (
            contract.plan_prompt_key,
            contract.plan_prompt_version,
            prompt_template_sha256(
                contract.plan_system,
                contract.plan_user,
            ),
        ),
        (
            contract.answer_prompt_key,
            contract.answer_prompt_version,
            prompt_template_sha256(
                contract.answer_system,
                contract.answer_user,
            ),
        ),
    )
    for key, version, digest in expected_prompts:
        row = conn.execute(
            """
            SELECT template_sha256
            FROM llm_prompt_template
            WHERE release_id = %s
              AND prompt_template_key = %s
              AND prompt_template_version = %s
              AND status = 'ACTIVE'
              AND revoked_at IS NULL
            """,
            (release_id, key, version),
        ).fetchone()
        if row is None or row["template_sha256"] != digest:
            raise VersionedReleaseEvidenceError(
                f"release prompt identity mismatch: {key}@{version}"
            )
    expected_schemas = (
        (
            contract.plan_schema_key,
            contract.plan_schema_version,
            response_schema_sha256(plan_schema()),
        ),
        (
            contract.answer_schema_key,
            contract.answer_schema_version,
            response_schema_sha256(answer_schema()),
        ),
    )
    for key, version, digest in expected_schemas:
        row = conn.execute(
            """
            SELECT schema_sha256
            FROM llm_response_schema
            WHERE release_id = %s
              AND response_schema_key = %s
              AND response_schema_version = %s
              AND status = 'ACTIVE'
              AND revoked_at IS NULL
            """,
            (release_id, key, version),
        ).fetchone()
        if row is None or row["schema_sha256"] != digest:
            raise VersionedReleaseEvidenceError(
                f"release schema identity mismatch: {key}@{version}"
            )
    route = conn.execute(
        """
        SELECT route_version
        FROM llm_role_route
        WHERE release_id = %s
          AND role = 'report_explain'
        """,
        (release_id,),
    ).fetchone()
    if (
        route is None
        or route["route_version"] != contract.model_route_version
    ):
        raise VersionedReleaseEvidenceError(
            "release report_explain route is missing or mismatched"
        )


def _verify_persisted_report_explain_eval(
    conn,
    *,
    release_id: str,
    explain_ref: EvidenceRef,
) -> None:
    row = conn.execute(
        """
        SELECT result_sha256, dataset_version, dataset_sha256,
               release_id, git_sha, gate_status, payload
        FROM eval_run_record
        WHERE eval_run_id = %s
        """,
        (explain_ref.artifact_id,),
    ).fetchone()
    if row is None:
        raise VersionedReleaseEvidenceError(
            "report explain evaluation is not persisted"
        )
    try:
        record = verify_eval_run(dict(row["payload"]))
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            "persisted report explain evaluation is invalid"
        ) from exc
    if (
        row["result_sha256"] != explain_ref.identity["result_sha256"]
        or record.result_sha256
        != explain_ref.identity["result_sha256"]
        or row["release_id"] != release_id
        or row["dataset_version"]
        != explain_ref.identity["dataset_version"]
        or row["dataset_sha256"]
        != explain_ref.identity["dataset_sha256"]
        or row["git_sha"] != explain_ref.identity["git_sha"]
        or row["gate_status"] != "PASS"
    ):
        raise VersionedReleaseEvidenceError(
            "persisted report explain evaluation identity mismatch"
        )


def _activation_payload(
    activation: ActivationEvidence,
    *,
    operation_id: int | None = None,
) -> dict[str, Any]:
    return {
        "release_id": activation.release_id,
        "probability_algorithm_version": (
            activation.runtime.probability_algorithm_version
        ),
        "probability_parameter_version": (
            activation.runtime.probability_parameter_version
        ),
        "report_explain_contract_version": (
            activation.runtime.report_explain_contract_version
        ),
        "evidence_bundle_sha256": (
            activation.evidence_bundle_sha256
        ),
        "evidence_refs": [
            ref.payload() for ref in activation.refs
        ],
        **(
            {"operation_id": int(operation_id)}
            if operation_id is not None
            else {}
        ),
    }


def prepare_versioned_release(
    dsn: str,
    *,
    base_release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    parameter_version: str = (
        CURRENT_RELEASE_RUNTIME_CONFIG.probability_parameter_version
    ),
    report_explain_contract: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
) -> dict[str, Any]:
    actor_value = actor.strip()
    if not actor_value:
        raise ValueError("actor is required")
    runtime = ReleaseRuntimeConfig(
        probability_algorithm_version=PROBABILITY_ALGORITHM_V2,
        probability_parameter_version=parameter_version.strip(),
        report_explain_contract_version=report_explain_contract.strip(),
    )
    # 复用严格解析器，确保参数与契约版本可被运行时消费。
    runtime = resolve_release_runtime_config({
        "runtime_config": runtime.manifest_payload(),
    })
    if (
        runtime.probability_algorithm_version
        != PROBABILITY_ALGORITHM_V2
        or runtime.report_explain_contract_version
        != CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ):
        raise VersionedReleaseEvidenceError(
            "new release requires weighted-hit-v2 and report-explain-v2"
        )
    golden = validate_algorithm_golden(
        algorithm_golden,
        runtime,
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _advisory_lock(conn)
        base = conn.execute(
            """
            SELECT status, manifest_sha256, revoked_at
            FROM release
            WHERE release_id = %s
            """,
            (base_release_id,),
        ).fetchone()
        if (
            base is None
            or base["status"] != "PUBLISHED"
            or base["revoked_at"] is not None
        ):
            raise VersionedReleaseEvidenceError(
                "base release must be published and active"
            )
        manifest = build_release_manifest(
            base_release_id=base_release_id,
            base_manifest_sha256=base["manifest_sha256"],
            runtime=runtime,
            golden=golden,
        )
        manifest_sha256 = canonical_manifest_sha256(manifest)
        release_id = versioned_release_id(manifest)
        existing = conn.execute(
            """
            SELECT status, manifest, manifest_sha256
            FROM release
            WHERE release_id = %s
            FOR UPDATE
            """,
            (release_id,),
        ).fetchone()
        if existing is not None:
            if (
                canonical_manifest_sha256(existing["manifest"])
                != manifest_sha256
                or existing["manifest_sha256"] != manifest_sha256
                or existing["status"] == "REVOKED"
            ):
                raise VersionedReleaseEvidenceError(
                    "prepared release identity conflict"
                )
            replayed = True
        else:
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', %s, %s)
                """,
                (
                    release_id,
                    Jsonb(manifest),
                    manifest_sha256,
                ),
            )
            replayed = False
        if not replayed:
            _copy_release_configuration(
                conn,
                base_release_id=base_release_id,
                target_release_id=release_id,
                actor=actor_value,
            )
        _ensure_report_explain_contract(
            conn,
            release_id=release_id,
            runtime=runtime,
        )
        conn.commit()
    return {
        "action": "PREPARE",
        "release_id": release_id,
        "status": "STAGING",
        "base_release_id": base_release_id,
        "operator_id": actor_value,
        "manifest_sha256": manifest_sha256,
        "runtime_config": runtime.manifest_payload(),
        "replayed": replayed,
    }


def activate_versioned_release(
    dsn: str,
    *,
    release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    report_explain_eval: str | Path,
    real_model_baseline: str | Path,
    human_signoff: str | Path,
) -> dict[str, Any]:
    actor_value = actor.strip()
    if not actor_value:
        raise ValueError("actor is required")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _advisory_lock(conn)
        release = conn.execute(
            """
            SELECT status, manifest, manifest_sha256, revoked_at
            FROM release
            WHERE release_id = %s
            FOR UPDATE
            """,
            (release_id,),
        ).fetchone()
        if release is None or release["revoked_at"] is not None:
            raise VersionedReleaseEvidenceError(
                "target release is missing or revoked"
            )
        if release["status"] not in {"STAGING", "PUBLISHED"}:
            raise VersionedReleaseEvidenceError(
                "target release status cannot be activated"
            )
        try:
            runtime = resolve_release_runtime_config(
                release["manifest"]
            )
        except ReleaseRuntimeConfigError as exc:
            raise VersionedReleaseEvidenceError(
                "target release runtime config is invalid"
            ) from exc
        activation = validate_activation_evidence(
            release_id=release_id,
            runtime=runtime,
            algorithm_golden=algorithm_golden,
            distribution_gate=distribution_gate,
            report_explain_eval=report_explain_eval,
            real_model_baseline=real_model_baseline,
            human_signoff=human_signoff,
        )
        validate_release_manifest(
            release["manifest"],
            release_id=release_id,
            manifest_sha256=release["manifest_sha256"],
            activation=activation,
        )
        _verify_contract_records(
            conn,
            release_id=release_id,
            runtime=runtime,
        )
        explain_ref = next(
            ref
            for ref in activation.refs
            if ref.kind == "REPORT_EXPLAIN_EVAL"
        )
        _verify_persisted_report_explain_eval(
            conn,
            release_id=release_id,
            explain_ref=explain_ref,
        )
        existing = conn.execute(
            """
            SELECT operation_id
            FROM runtime_release_operation
            WHERE scope = %s
              AND operation_type = 'ACTIVATE'
              AND release_id = %s
              AND evidence_bundle_sha256 = %s
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                activation.evidence_bundle_sha256,
            ),
        ).fetchone()
        if existing is not None:
            latest = _latest_switch_operation(conn)
            if (
                latest is not None
                and latest["operation_id"]
                == existing["operation_id"]
            ):
                conn.commit()
                return {
                    **_activation_payload(
                        activation,
                        operation_id=existing["operation_id"],
                    ),
                    "action": "ACTIVATE",
                    "operator_id": actor_value,
                    "replayed": True,
                }
            raise VersionedReleaseEvidenceError(
                "activation evidence is stale and cannot overwrite a newer switch"
            )

        previous_release_id = _current_active_release_id(conn)
        evidence_refs = Jsonb([
            ref.payload() for ref in activation.refs
        ])
        conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'PUBLISH', %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (
                scope, operation_type, release_id,
                evidence_bundle_sha256
            ) DO NOTHING
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                previous_release_id,
                actor_value,
                runtime.probability_algorithm_version,
                runtime.probability_parameter_version,
                runtime.report_explain_contract_version,
                evidence_refs,
                activation.evidence_bundle_sha256,
            ),
        )
        conn.execute(
            """
            UPDATE release
            SET status = 'PUBLISHED',
                published_at = COALESCE(published_at, clock_timestamp())
            WHERE release_id = %s
              AND status = 'STAGING'
            """,
            (release_id,),
        )
        inserted = conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'ACTIVATE', %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (
                scope, operation_type, release_id,
                evidence_bundle_sha256
            ) DO NOTHING
            RETURNING operation_id
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                previous_release_id,
                actor_value,
                runtime.probability_algorithm_version,
                runtime.probability_parameter_version,
                runtime.report_explain_contract_version,
                evidence_refs,
                activation.evidence_bundle_sha256,
            ),
        ).fetchone()
        if inserted is None:
            raise VersionedReleaseEvidenceError(
                "activation was concurrently recorded"
            )
        conn.commit()
    return {
        **_activation_payload(
            activation,
            operation_id=inserted["operation_id"],
        ),
        "action": "ACTIVATE",
        "operator_id": actor_value,
        "previous_release_id": previous_release_id,
        "replayed": False,
    }


def rollback_versioned_release(
    dsn: str,
    *,
    actor: str,
    reason: str,
    to_release_id: str | None = None,
    evidence_path: str | Path | None = None,
) -> dict[str, Any]:
    actor_value = actor.strip()
    reason_value = reason.strip()
    if not actor_value or not reason_value:
        raise ValueError("actor and reason are required")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _advisory_lock(conn)
        current = _latest_switch_operation(conn)
        if current is None:
            raise VersionedReleaseEvidenceError(
                "no active version switch exists to roll back"
            )
        from_release_id = str(current["release_id"])
        target_release_id = (
            str(to_release_id).strip()
            if to_release_id
            else str(current["previous_release_id"] or "").strip()
        )
        if (
            not target_release_id
            or target_release_id == from_release_id
        ):
            raise VersionedReleaseEvidenceError(
                "rollback target must differ from active release"
            )
        target = conn.execute(
            """
            SELECT status, manifest, revoked_at
            FROM release
            WHERE release_id = %s
            """,
            (target_release_id,),
        ).fetchone()
        if (
            target is None
            or target["status"] != "PUBLISHED"
            or target["revoked_at"] is not None
        ):
            raise VersionedReleaseEvidenceError(
                "rollback target is missing, revoked or unpublished"
            )
        try:
            target_runtime = resolve_release_runtime_config(
                target["manifest"]
            )
        except ReleaseRuntimeConfigError as exc:
            raise VersionedReleaseEvidenceError(
                "rollback target runtime config is invalid"
            ) from exc
        refs = [{
            "kind": ROLLBACK_EVIDENCE_KIND,
            "artifact_id": (
                f"rollback:{from_release_id}:{target_release_id}"
            ),
            "sha256": current["evidence_bundle_sha256"],
            "identity": {
                "reason": reason_value,
                "from_release_id": from_release_id,
                "to_release_id": target_release_id,
                "from_operation_id": int(current["operation_id"]),
                "from_evidence_bundle_sha256": (
                    current["evidence_bundle_sha256"]
                ),
                "operator_id": actor_value,
            },
        }]
        if evidence_path is not None:
            path = Path(evidence_path)
            refs.append({
                "kind": "ROLLBACK_EVIDENCE",
                "artifact_id": path.name,
                "sha256": _sha256_file(path),
                "identity": {
                    "reason": reason_value,
                    "from_release_id": from_release_id,
                    "to_release_id": target_release_id,
                },
            })
        bundle_sha256 = sha256_json(refs)
        existing = conn.execute(
            """
            SELECT operation_id
            FROM runtime_release_operation
            WHERE scope = %s
              AND operation_type = 'ROLLBACK'
              AND release_id = %s
              AND evidence_bundle_sha256 = %s
            """,
            (
                DEFAULT_SCOPE,
                target_release_id,
                bundle_sha256,
            ),
        ).fetchone()
        if existing is not None:
            latest = _latest_switch_operation(conn)
            if (
                latest is not None
                and latest["operation_id"]
                == existing["operation_id"]
            ):
                conn.commit()
                return {
                    "action": "ROLLBACK",
                    "release_id": target_release_id,
                    "previous_release_id": from_release_id,
                    "operator_id": actor_value,
                    "reason": reason_value,
                    "evidence_bundle_sha256": bundle_sha256,
                    "operation_id": int(existing["operation_id"]),
                    "replayed": True,
                }
            raise VersionedReleaseEvidenceError(
                "rollback evidence is stale"
            )
        inserted = conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'ROLLBACK', %s, %s, %s, %s, %s, %s, %s, %s
            )
            RETURNING operation_id
            """,
            (
                DEFAULT_SCOPE,
                target_release_id,
                from_release_id,
                actor_value,
                target_runtime.probability_algorithm_version,
                target_runtime.probability_parameter_version,
                target_runtime.report_explain_contract_version,
                Jsonb(refs),
                bundle_sha256,
            ),
        ).fetchone()
        conn.commit()
    return {
        "action": "ROLLBACK",
        "release_id": target_release_id,
        "previous_release_id": from_release_id,
        "operator_id": actor_value,
        "reason": reason_value,
        "evidence_bundle_sha256": bundle_sha256,
        "operation_id": int(inserted["operation_id"]),
        "replayed": False,
    }


def release_status(dsn: str) -> dict[str, Any]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        current = _latest_switch_operation(conn)
        release_id = _current_active_release_id(conn)
        if release_id is None:
            return {"active_release_id": None}
        release = conn.execute(
            """
            SELECT status, manifest
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        ).fetchone()
    runtime = resolve_release_runtime_config(release["manifest"])
    return {
        "active_release_id": release_id,
        "release_status": release["status"],
        "runtime_config": runtime.manifest_payload(),
        "latest_switch": (
            {
                "operation_id": int(current["operation_id"]),
                "operation_type": current["operation_type"],
                "operator_id": current["operator_id"],
                "evidence_bundle_sha256": (
                    current["evidence_bundle_sha256"]
                ),
                "created_at": current["created_at"].isoformat(),
            }
            if current is not None
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        if args.command == "prepare":
            result = prepare_versioned_release(
                args.dsn,
                base_release_id=args.base_release_id,
                actor=args.actor,
                algorithm_golden=args.algorithm_golden,
                parameter_version=args.parameter_version,
                report_explain_contract=(
                    args.report_explain_contract
                ),
            )
        elif args.command == "activate":
            result = activate_versioned_release(
                args.dsn,
                release_id=args.release_id,
                actor=args.actor,
                algorithm_golden=args.algorithm_golden,
                distribution_gate=args.distribution_gate,
                report_explain_eval=args.report_explain_eval,
                real_model_baseline=args.real_model_baseline,
                human_signoff=args.human_signoff,
            )
        elif args.command == "rollback":
            result = rollback_versioned_release(
                args.dsn,
                actor=args.actor,
                reason=args.reason,
                to_release_id=args.to_release_id,
                evidence_path=args.evidence,
            )
        else:
            result = release_status(args.dsn)
        print(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                default=str,
            )
        )
        return 0
    except (
        OSError,
        ValueError,
        VersionedReleaseEvidenceError,
        psycopg.Error,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
