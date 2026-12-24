"""Shared persistence helpers for immutable rule-extraction policies."""
from __future__ import annotations

from typing import Any, Mapping

from psycopg.types.json import Jsonb

from charter_clause_context_contract import (
    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
)


_ZERO_SHA256 = "0" * 64
SOURCE_UNIT_ACTIVATION_EXTRACTION_VERSIONS = frozenset(
    {
        "source-unit-v3",
        "source-unit-v4",
        "source-unit-v5",
        "source-unit-v6",
    }
)

POLICY_COLUMNS = (
    "policy_version",
    "mode",
    "extraction_version",
    "prompt_version",
    "schema_version",
    "unitization_version",
    "hard_cue_inventory_version",
    "batch_concurrency",
    "clause_context_max_input_chars",
    "model_id",
    "extraction_skill_sha256",
    "prefilter_mode",
    "prefilter_prompt_version",
    "prefilter_schema_version",
    "prefilter_route_version",
    "prefilter_attestation_id",
    "prefilter_max_units_per_request",
    "prefilter_repack_enabled",
    "activated_by",
    "eval_run_identity",
    "eval_dataset_version",
    "eval_dataset_sha256",
    "shadow_batch_id",
    "shadow_review_sha256",
    "predecessor_policy_version",
    "status",
)

POLICY_DEFAULTS: dict[str, Any] = {
    "batch_concurrency": 1,
    "clause_context_max_input_chars": (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    ),
    "model_id": "",
    "extraction_skill_sha256": _ZERO_SHA256,
    "prefilter_mode": "DISABLED",
    "prefilter_prompt_version": "",
    "prefilter_schema_version": "",
    "prefilter_route_version": "",
    "prefilter_attestation_id": None,
    "prefilter_max_units_per_request": 12,
    "prefilter_repack_enabled": False,
    "eval_run_identity": {},
    "eval_dataset_version": "",
    "eval_dataset_sha256": _ZERO_SHA256,
    "shadow_batch_id": None,
    "shadow_review_sha256": _ZERO_SHA256,
    "predecessor_policy_version": None,
    "status": "ACTIVE",
}


def load_active_policy_row(conn, *, for_update: bool = False) -> dict[str, Any] | None:
    lock = " FOR UPDATE" if for_update else ""
    rows = conn.execute(
        f"""
        SELECT {", ".join(POLICY_COLUMNS)}
        FROM charter_rule_extraction_rollout_policy
        WHERE status = 'ACTIVE'
        ORDER BY policy_version
        {lock}
        """
    ).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_AMBIGUOUS"
        )
    return dict(rows[0])


def load_policy_row(
    conn,
    policy_version: str,
) -> dict[str, Any] | None:
    normalized = str(policy_version or "").strip()
    if not normalized:
        return None
    row = conn.execute(
        f"""
        SELECT {", ".join(POLICY_COLUMNS)}
        FROM charter_rule_extraction_rollout_policy
        WHERE policy_version = %s
        """,
        (normalized,),
    ).fetchone()
    return dict(row) if row is not None else None


def supersede_active_policy(conn, policy_version: str) -> None:
    conn.execute(
        """
        UPDATE charter_rule_extraction_rollout_policy
        SET status = 'SUPERSEDED'
        WHERE policy_version = %s
          AND status = 'ACTIVE'
        """,
        (policy_version,),
    )


def policy_payload_from_active(
    active: Mapping[str, Any],
    *,
    policy_version: str,
    activated_by: str,
    **overrides: Any,
) -> dict[str, Any]:
    payload = {
        key: active.get(key, POLICY_DEFAULTS.get(key))
        for key in POLICY_COLUMNS
    }
    payload.update(
        {
            "policy_version": policy_version,
            "activated_by": activated_by,
            "predecessor_policy_version": str(
                active.get("policy_version") or ""
            )
            or None,
            "status": "ACTIVE",
        }
    )
    payload.update(overrides)
    return payload


def insert_policy_row(conn, payload: Mapping[str, Any]) -> dict[str, Any]:
    values = {
        key: payload.get(key, POLICY_DEFAULTS.get(key))
        for key in POLICY_COLUMNS
    }
    values["eval_run_identity"] = Jsonb(
        values.get("eval_run_identity") or {}
    )
    conn.execute(
        f"""
        INSERT INTO charter_rule_extraction_rollout_policy (
            {", ".join(POLICY_COLUMNS)}
        ) VALUES (
            {", ".join("%(" + key + ")s" for key in POLICY_COLUMNS)}
        )
        """,
        values,
    )
    return {
        **values,
        "eval_run_identity": payload.get("eval_run_identity") or {},
    }
