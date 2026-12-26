"""复制版本化 release 的不可变配置、规则与省份激活。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from psycopg.types.json import Jsonb

from eval.versioned_release import (
    VersionedReleaseEvidenceError,
    sha256_json,
)


def copy_release_configuration(
    conn,
    *,
    base_release_id: str,
    target_release_id: str,
    actor: str,
    policy_source_release_id: str | None = None,
    excluded_prompt_identities: tuple[tuple[str, str], ...] = (),
    excluded_schema_identities: tuple[tuple[str, str], ...] = (),
) -> None:
    policy_tables = frozenset({
        "release_policy_doc",
        "release_policy_index",
        "release_policy_relevance",
        "release_policy_rerank",
    })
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
        source_release_id = base_release_id
        if table in policy_tables and policy_source_release_id:
            source_release_id = policy_source_release_id
        excluded_identities: tuple[tuple[str, str], ...] = ()
        key_column = ""
        version_column = ""
        if table == "llm_prompt_template":
            excluded_identities = excluded_prompt_identities
            key_column = "prompt_template_key"
            version_column = "prompt_template_version"
        elif table == "llm_response_schema":
            excluded_identities = excluded_schema_identities
            key_column = "response_schema_key"
            version_column = "response_schema_version"
        _copy_statement(
            conn,
            table=table,
            columns=columns,
            source_release_id=source_release_id,
            target_release_id=target_release_id,
            excluded_identities=excluded_identities,
            key_column=key_column,
            version_column=version_column,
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


def _copy_statement(
    conn,
    *,
    table: str,
    columns: tuple[str, ...],
    source_release_id: str,
    target_release_id: str,
    excluded_identities: tuple[tuple[str, str], ...] = (),
    key_column: str = "",
    version_column: str = "",
) -> None:
    target_columns = ", ".join(columns)
    source_columns = ", ".join(columns[1:])
    exclusion = ""
    params: list[Any] = [target_release_id, source_release_id]
    if excluded_identities:
        if not key_column or not version_column:
            raise ValueError(
                "excluded identities require key and version columns"
            )
        exclusion = f"""
          AND NOT EXISTS (
              SELECT 1
              FROM unnest(%s::text[], %s::text[])
              AS excluded(excluded_key, excluded_version)
              WHERE excluded.excluded_key = {table}.{key_column}
                AND excluded.excluded_version = {table}.{version_column}
          )
        """
        params.extend(
            (
                [identity[0] for identity in excluded_identities],
                [identity[1] for identity in excluded_identities],
            )
        )
    conn.execute(
        f"""
        INSERT INTO {table} ({target_columns})
        SELECT %s, {source_columns}
        FROM {table}
        WHERE release_id = %s
        {exclusion}
        ON CONFLICT DO NOTHING
        """,
        params,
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
        manifest: dict[str, Any] = dict(row["manifest"] or {})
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
