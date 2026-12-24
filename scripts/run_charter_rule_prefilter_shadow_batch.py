#!/usr/bin/env python3
"""Run one isolated prefilter SHADOW batch without changing ACTIVE policy."""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import grpc
import psycopg
from psycopg.rows import dict_row


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from api.llmgw.v1 import llmgw_pb2_grpc  # noqa: E402
from charter_clause_context_contract import (  # noqa: E402
    CLAUSE_CONTEXT_PROMPT_VERSION,
    CLAUSE_CONTEXT_PROMPT_VERSION_V15,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    SOURCE_UNIT_EXTRACTION_VERSION_V6,
)
from charter_rule_extraction import (  # noqa: E402
    SOURCE_UNIT_EXTRACTION_VERSION_V3,
    SOURCE_UNIT_EXTRACTION_VERSION_V4,
    SOURCE_UNIT_PROMPT_VERSION,
    SOURCE_UNIT_PROMPT_VERSION_V12,
    SOURCE_UNIT_PROMPT_VERSION_V13,
    SOURCE_UNIT_SCHEMA_VERSION,
)
from charter_rule_extraction_rollout import (  # noqa: E402
    NewBatchSelection,
    select_new_batch_version,
)
from charter_rule_policy_store import load_policy_row  # noqa: E402
from charter_rule_prefilter import (  # noqa: E402
    PREFILTER_MODE_SHADOW,
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_PROMPT_VERSION_V4,
    RULE_PREFILTER_PROMPT_VERSION_V5,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION_V2,
)
from charter_rule_source_units import (  # noqa: E402
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
)
from process_charter_extractions import (  # noqa: E402
    load_import_items,
    process_charter_batch,
    release_extraction_pending_lock,
    try_acquire_extraction_pending_lock,
)

ISOLATED_SHADOW_VERSION_CONTRACTS = frozenset(
    {
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V3,
            SOURCE_UNIT_PROMPT_VERSION,
            RULE_PREFILTER_PROMPT_VERSION,
            RULE_PREFILTER_SCHEMA_VERSION,
        ),
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V3,
            SOURCE_UNIT_PROMPT_VERSION_V12,
            RULE_PREFILTER_PROMPT_VERSION_V4,
            RULE_PREFILTER_SCHEMA_VERSION,
        ),
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V4,
            SOURCE_UNIT_PROMPT_VERSION_V12,
            RULE_PREFILTER_PROMPT_VERSION_V4,
            RULE_PREFILTER_SCHEMA_VERSION,
        ),
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V4,
            SOURCE_UNIT_PROMPT_VERSION_V13,
            RULE_PREFILTER_PROMPT_VERSION_V4,
            RULE_PREFILTER_SCHEMA_VERSION,
        ),
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V5,
            CLAUSE_CONTEXT_PROMPT_VERSION,
            RULE_PREFILTER_PROMPT_VERSION_V5,
            RULE_PREFILTER_SCHEMA_VERSION_V2,
        ),
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V6,
            CLAUSE_CONTEXT_PROMPT_VERSION_V15,
            RULE_PREFILTER_PROMPT_VERSION_V5,
            RULE_PREFILTER_SCHEMA_VERSION_V2,
        ),
    }
)


def validate_isolated_shadow_policy(
    policy: Mapping[str, Any],
) -> NewBatchSelection:
    policy_version = str(policy.get("policy_version") or "").strip()
    if not policy_version:
        raise ValueError(
            "CHARTER_RULE_SHADOW_POLICY_VERSION_MISSING"
        )
    if str(policy.get("status") or "").strip().upper() == "ACTIVE":
        raise ValueError(
            "CHARTER_RULE_SHADOW_POLICY_MUST_NOT_BE_ACTIVE"
        )
    selection = select_new_batch_version(
        policy,
        requested_policy_version=policy_version,
    )
    if selection.mode != "SOURCE_UNIT":
        raise ValueError(
            "CHARTER_RULE_SHADOW_POLICY_MODE_INVALID"
        )
    if selection.extraction_version not in {
        SOURCE_UNIT_EXTRACTION_VERSION_V3,
        SOURCE_UNIT_EXTRACTION_VERSION_V4,
        SOURCE_UNIT_EXTRACTION_VERSION_V5,
        SOURCE_UNIT_EXTRACTION_VERSION_V6,
    }:
        raise ValueError(
            "CHARTER_RULE_SHADOW_EXTRACTION_VERSION_INVALID"
        )
    if selection.prompt_version not in {
        SOURCE_UNIT_PROMPT_VERSION,
        SOURCE_UNIT_PROMPT_VERSION_V12,
        SOURCE_UNIT_PROMPT_VERSION_V13,
        CLAUSE_CONTEXT_PROMPT_VERSION,
        CLAUSE_CONTEXT_PROMPT_VERSION_V15,
    }:
        raise ValueError(
            "CHARTER_RULE_SHADOW_PROMPT_VERSION_INVALID"
        )
    if selection.schema_version != SOURCE_UNIT_SCHEMA_VERSION:
        raise ValueError(
            "CHARTER_RULE_SHADOW_SCHEMA_VERSION_INVALID"
        )
    if selection.unitization_version != UNITIZATION_VERSION:
        raise ValueError(
            "CHARTER_RULE_SHADOW_UNITIZATION_VERSION_INVALID"
        )
    if (
        selection.hard_cue_inventory_version
        != HARD_CUE_INVENTORY_VERSION
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_HARD_CUE_VERSION_INVALID"
        )
    if selection.prefilter_mode != PREFILTER_MODE_SHADOW:
        raise ValueError(
            "CHARTER_RULE_SHADOW_PREFILTER_MODE_INVALID"
        )
    if selection.prefilter_prompt_version not in {
        RULE_PREFILTER_PROMPT_VERSION,
        RULE_PREFILTER_PROMPT_VERSION_V4,
        RULE_PREFILTER_PROMPT_VERSION_V5,
    }:
        raise ValueError(
            "CHARTER_RULE_SHADOW_PREFILTER_PROMPT_VERSION_INVALID"
        )
    if selection.prefilter_schema_version not in {
        RULE_PREFILTER_SCHEMA_VERSION,
        RULE_PREFILTER_SCHEMA_VERSION_V2,
    }:
        raise ValueError(
            "CHARTER_RULE_SHADOW_PREFILTER_SCHEMA_VERSION_INVALID"
        )
    if (
        selection.prefilter_route_version
        != RULE_PREFILTER_ROUTE_VERSION
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_PREFILTER_ROUTE_INVALID"
        )
    if not selection.model_id.strip():
        raise ValueError("CHARTER_RULE_SHADOW_MODEL_MISSING")
    if (
        selection.extraction_version,
        selection.prompt_version,
        selection.prefilter_prompt_version,
        selection.prefilter_schema_version,
    ) not in ISOLATED_SHADOW_VERSION_CONTRACTS:
        raise ValueError(
            "CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID"
        )
    return selection


def build_isolated_shadow_batch_arguments(
    policy: Mapping[str, Any],
    *,
    config_release_id: str,
    created_by: str,
) -> dict[str, Any]:
    resolved_config_release_id = str(config_release_id).strip()
    resolved_created_by = str(created_by).strip()
    if not resolved_config_release_id:
        raise ValueError(
            "CHARTER_RULE_SHADOW_CONFIG_RELEASE_REQUIRED"
        )
    if not resolved_created_by:
        raise ValueError("CHARTER_RULE_SHADOW_CREATED_BY_REQUIRED")
    selection = validate_isolated_shadow_policy(policy)
    eval_identity = policy.get("eval_run_identity")
    if isinstance(eval_identity, Mapping):
        bound_release = str(
            eval_identity.get("config_release_id") or ""
        ).strip()
        if (
            bound_release
            and bound_release != resolved_config_release_id
        ):
            raise ValueError(
                "CHARTER_RULE_SHADOW_CONFIG_RELEASE_MISMATCH"
            )
    return {
        "config_release_id": resolved_config_release_id,
        "created_by": resolved_created_by,
        "model_id": selection.model_id,
        "extraction_version": selection.extraction_version,
        "rollout_policy_version": selection.policy_version,
        "rollout_role": "CONTROL",
        "batch_concurrency": selection.batch_concurrency,
        "clause_context_max_input_chars": (
            selection.clause_context_max_input_chars
        ),
        "prefilter_mode": selection.prefilter_mode,
        "prefilter_prompt_version": (
            selection.prefilter_prompt_version
        ),
        "prefilter_schema_version": (
            selection.prefilter_schema_version
        ),
        "prefilter_route_version": selection.prefilter_route_version,
        "prefilter_attestation_id": "",
        "prefilter_max_units_per_request": (
            selection.prefilter_max_units_per_request
        ),
        "prefilter_repack_enabled": (
            selection.prefilter_repack_enabled
        ),
        "expected_extraction_skill_sha256": (
            selection.extraction_skill_sha256
        ),
        "prompt_version": selection.prompt_version,
        "schema_version": selection.schema_version,
        "unitization_version": selection.unitization_version,
        "hard_cue_inventory_version": (
            selection.hard_cue_inventory_version
        ),
    }


def ensure_active_policy_unchanged(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
) -> None:
    before_value = dict(before or {})
    after_value = dict(after or {})
    if not before_value or not after_value:
        raise ValueError(
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MISSING"
        )
    if before_value != after_value:
        raise ValueError(
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MUTATED"
        )


def load_active_policy_snapshot(conn) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT to_jsonb(policy) AS payload
        FROM charter_rule_extraction_rollout_policy policy
        WHERE policy.status = 'ACTIVE'
        """
    ).fetchone()
    if row is None:
        return None
    payload = row["payload"]
    return dict(payload) if isinstance(payload, Mapping) else None


def load_policy_by_version(
    conn,
    policy_version: str,
) -> dict[str, Any]:
    row = load_policy_row(conn, policy_version)
    if row is None:
        raise ValueError("CHARTER_RULE_SHADOW_POLICY_NOT_FOUND")
    return row


def _batch_ids_from_result(
    result: Mapping[str, Any],
) -> list[str]:
    batch_ids: set[str] = set()
    for section in ("results", "failures"):
        for item in result.get(section) or ():
            if not isinstance(item, Mapping):
                continue
            batch_id = str(
                item.get("rule_extraction_batch_id") or ""
            ).strip()
            if batch_id:
                batch_ids.add(batch_id)
    return sorted(batch_ids)


@contextmanager
def _pending_extraction_lock(conn):
    if not try_acquire_extraction_pending_lock(conn):
        raise RuntimeError("EXTRACTION_ALREADY_RUNNING")
    try:
        yield
    finally:
        release_extraction_pending_lock(conn)


def _require_published_config_release(
    conn,
    config_release_id: str,
) -> None:
    release_row = conn.execute(
        """
        SELECT status
        FROM release
        WHERE release_id = %s
        """,
        (config_release_id,),
    ).fetchone()
    if (
        release_row is None
        or release_row["status"] != "PUBLISHED"
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_CONFIG_RELEASE_NOT_PUBLISHED"
        )


def _require_active_policy_snapshot(conn) -> dict[str, Any]:
    snapshot = load_active_policy_snapshot(conn)
    if snapshot is None:
        raise ValueError(
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MISSING"
        )
    return snapshot


def _process_isolated_shadow_batch(
    dsn: str,
    *,
    llm_gateway: str,
    pending: list[dict[str, Any]],
    arguments: Mapping[str, Any],
    process_fn: Callable[..., Mapping[str, Any]],
    open_channel: Callable[..., Any],
) -> dict[str, Any]:
    with open_channel(llm_gateway) as channel:
        stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
        return dict(
            process_fn(
                dsn,
                pending,
                stub=stub,
                **arguments,
            )
        )


def _shadow_run_summary(
    *,
    policy_version: str,
    config_release_id: str,
    import_id: str,
    active_before: Mapping[str, Any],
    active_after: Mapping[str, Any] | None,
    result: Mapping[str, Any],
) -> dict[str, Any]:
    batch_ids = _batch_ids_from_result(result)
    return {
        "policy_version": policy_version,
        "config_release_id": config_release_id,
        "import_id": import_id,
        "active_policy_before": dict(active_before),
        "active_policy_after": (
            dict(active_after) if active_after is not None else None
        ),
        "batch_id": batch_ids[0] if len(batch_ids) == 1 else "",
        "batch_ids": batch_ids,
        "result": dict(result),
    }


def run_isolated_shadow_batch(
    dsn: str,
    *,
    llm_gateway: str,
    config_release_id: str,
    import_id: str,
    policy_version: str,
    created_by: str,
    process_batch_fn: Callable[..., Mapping[str, Any]] | None = None,
    connection_factory: Callable[..., Any] | None = None,
    channel_factory: Callable[..., Any] | None = None,
    import_loader: Callable[[str, str], list[dict[str, Any]]]
    | None = None,
) -> dict[str, Any]:
    process_fn = process_batch_fn or process_charter_batch
    connect = connection_factory or psycopg.connect
    open_channel = channel_factory or grpc.insecure_channel
    load_items = import_loader or load_import_items

    with connect(
        dsn,
        row_factory=dict_row,
        autocommit=True,
    ) as conn:
        with _pending_extraction_lock(conn):
            _require_published_config_release(
                conn,
                config_release_id,
            )
            active_before = _require_active_policy_snapshot(conn)
            policy = load_policy_by_version(conn, policy_version)
            arguments = build_isolated_shadow_batch_arguments(
                policy,
                config_release_id=config_release_id,
                created_by=created_by,
            )
            pending = load_items(dsn, import_id)
            if not pending:
                raise ValueError(
                    "CHARTER_RULE_SHADOW_IMPORT_EMPTY"
                )
            result = _process_isolated_shadow_batch(
                dsn,
                llm_gateway=llm_gateway,
                pending=pending,
                arguments=arguments,
                process_fn=process_fn,
                open_channel=open_channel,
            )
            active_after = load_active_policy_snapshot(conn)
            ensure_active_policy_unchanged(
                active_before,
                active_after,
            )
            return _shadow_run_summary(
                policy_version=policy_version,
                config_release_id=config_release_id,
                import_id=import_id,
                active_before=active_before,
                active_after=active_after,
                result=result,
            )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--gateway", default="127.0.0.1:9001")
    parser.add_argument("--config-release-id", required=True)
    parser.add_argument("--import-id", required=True)
    parser.add_argument("--policy-version", required=True)
    parser.add_argument("--created-by", required=True)
    parser.add_argument("--output", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.output is not None and args.output.exists():
        raise SystemExit("CHARTER_RULE_SHADOW_OUTPUT_EXISTS")
    summary = run_isolated_shadow_batch(
        args.dsn,
        llm_gateway=args.gateway,
        config_release_id=args.config_release_id,
        import_id=args.import_id,
        policy_version=args.policy_version,
        created_by=args.created_by,
    )
    encoded = json.dumps(
        summary,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as output:
            output.write(encoded)
            output.write("\n")
    print(encoded)
    result = summary.get("result") or {}
    return (
        0
        if summary.get("batch_id")
        and not result.get("failures")
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
