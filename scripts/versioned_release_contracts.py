"""版本化 release 的 Prompt、Schema 与模型路由注册和校验。"""
from __future__ import annotations

from typing import Any, Mapping

from psycopg.types.json import Jsonb

from app.run_lifecycle.release_runtime import ReleaseRuntimeConfig
from app.run_lifecycle.report_explain_contract import (
    answer_schema,
    plan_schema,
    report_explain_prompt_contract,
)
from eval.versioned_release import (
    VersionedReleaseEvidenceError,
    prompt_template_sha256,
    response_schema_sha256,
)


def ensure_report_explain_contract(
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


def verify_contract_records(
    conn,
    *,
    release_id: str,
    runtime: ReleaseRuntimeConfig,
    readonly_inquiry_contract: Mapping[str, str] | None = None,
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
    if readonly_inquiry_contract is None:
        return
    key = str(
        readonly_inquiry_contract.get(
            "conversation_intent_prompt_key"
        )
        or ""
    ).strip()
    version = str(
        readonly_inquiry_contract.get(
            "conversation_intent_prompt_version"
        )
        or ""
    ).strip()
    prompt_row = conn.execute(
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
    if prompt_row is None:
        raise VersionedReleaseEvidenceError(
            "release conversation intent prompt is missing or inactive: "
            f"{key}@{version}"
        )
    schema_key = str(
        readonly_inquiry_contract.get(
            "conversation_intent_schema_key"
        )
        or ""
    ).strip()
    schema_version = str(
        readonly_inquiry_contract.get(
            "conversation_intent_schema_version"
        )
        or ""
    ).strip()
    schema_row = conn.execute(
        """
        SELECT schema_sha256
        FROM llm_response_schema
        WHERE release_id = %s
          AND response_schema_key = %s
          AND response_schema_version = %s
          AND status = 'ACTIVE'
          AND revoked_at IS NULL
        """,
        (release_id, schema_key, schema_version),
    ).fetchone()
    if schema_row is None:
        raise VersionedReleaseEvidenceError(
            "release conversation intent schema is missing or inactive: "
            f"{schema_key}@{schema_version}"
        )
    profile_route = conn.execute(
        """
        SELECT route_version
        FROM llm_role_route
        WHERE release_id = %s
          AND role = 'profile'
        """,
        (release_id,),
    ).fetchone()
    if (
        profile_route is None
        or not str(
            profile_route["route_version"] or ""
        ).strip()
    ):
        raise VersionedReleaseEvidenceError(
            "release profile route is missing"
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
