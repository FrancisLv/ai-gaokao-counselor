#!/usr/bin/env python3
"""Run paired isolated complete-clause context shadow batches."""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_clause_context_shadow import (  # noqa: E402
    build_clause_context_shadow_report,
    load_batch_shadow_snapshot,
)
from charter_clause_context_shadow_contract import (  # noqa: E402
    shadow_version_pair_blockers,
)
from run_charter_rule_prefilter_shadow_batch import (  # noqa: E402
    ensure_active_policy_unchanged,
    load_active_policy_snapshot,
    load_policy_by_version,
    run_isolated_shadow_batch,
    validate_isolated_shadow_policy,
)


ShadowBatchRunner = Callable[..., Mapping[str, Any]]
ShadowSnapshotLoader = Callable[[str, str], Mapping[str, Any]]


def validate_clause_context_shadow_policy_pair(
    *,
    baseline_policy: Mapping[str, Any],
    shadow_policy: Mapping[str, Any],
) -> None:
    baseline = validate_isolated_shadow_policy(baseline_policy)
    shadow = validate_isolated_shadow_policy(shadow_policy)
    version_blockers = shadow_version_pair_blockers(
        baseline_version=baseline.extraction_version,
        shadow_version=shadow.extraction_version,
    )
    if "BASELINE_VERSION_INVALID" in version_blockers:
        raise ValueError(
            "CHARTER_RULE_SHADOW_BASELINE_VERSION_INVALID"
        )
    if version_blockers:
        raise ValueError("CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID")
    if baseline.policy_version == shadow.policy_version:
        raise ValueError(
            "CHARTER_RULE_SHADOW_POLICY_PAIR_MUST_DIFFER"
        )
    if baseline.model_id != shadow.model_id:
        raise ValueError("CHARTER_RULE_SHADOW_MODEL_MISMATCH")


def _summary_batch_id(
    summary: Mapping[str, Any],
    *,
    role: str,
) -> str:
    batch_id = str(summary.get("batch_id") or "").strip()
    if not batch_id:
        batch_ids = [
            str(value)
            for value in summary.get("batch_ids") or ()
            if str(value).strip()
        ]
        if len(batch_ids) == 1:
            batch_id = batch_ids[0]
    if not batch_id:
        raise ValueError(
            f"CHARTER_RULE_SHADOW_{role.upper()}_BATCH_ID_REQUIRED"
        )
    return batch_id


def _require_successful_summary(
    summary: Mapping[str, Any],
    *,
    role: str,
) -> None:
    result = summary.get("result")
    failures = (
        result.get("failures") or ()
        if isinstance(result, Mapping)
        else ()
    )
    if failures:
        raise ValueError(
            f"CHARTER_RULE_SHADOW_{role.upper()}_FAILED"
        )


def run_clause_context_shadow_pair(
    dsn: str,
    *,
    llm_gateway: str,
    config_release_id: str,
    import_id: str,
    shadow_policy_version: str,
    created_by: str,
    baseline_policy_version: str = "",
    baseline_batch_id: str = "",
    batch_runner: ShadowBatchRunner | None = None,
    snapshot_loader: ShadowSnapshotLoader | None = None,
    connection_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    baseline_version = str(
        baseline_policy_version or ""
    ).strip()
    reused_baseline_batch_id = str(
        baseline_batch_id or ""
    ).strip()
    shadow_version = str(shadow_policy_version or "").strip()
    if not shadow_version:
        raise ValueError(
            "CHARTER_RULE_SHADOW_V5_POLICY_VERSION_REQUIRED"
        )
    if bool(baseline_version) == bool(reused_baseline_batch_id):
        raise ValueError(
            "CHARTER_RULE_SHADOW_BASELINE_SOURCE_REQUIRED"
        )
    connect = connection_factory or psycopg.connect
    with connect(dsn, row_factory=dict_row) as conn:
        active_before = load_active_policy_snapshot(conn)
        if active_before is None:
            raise ValueError(
                "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MISSING"
            )
        shadow_policy = load_policy_by_version(
            conn,
            shadow_version,
        )
        if baseline_version:
            baseline_policy = load_policy_by_version(
                conn,
                baseline_version,
            )
            validate_clause_context_shadow_policy_pair(
                baseline_policy=baseline_policy,
                shadow_policy=shadow_policy,
            )
        else:
            validate_isolated_shadow_policy(shadow_policy)

    run_batch = batch_runner or run_isolated_shadow_batch
    baseline_summary: dict[str, Any] = {}
    if baseline_version:
        baseline_summary = dict(
            run_batch(
                dsn,
                llm_gateway=llm_gateway,
                config_release_id=config_release_id,
                import_id=import_id,
                policy_version=baseline_version,
                created_by=created_by,
            )
        )
    shadow_summary = dict(
        run_batch(
            dsn,
            llm_gateway=llm_gateway,
            config_release_id=config_release_id,
            import_id=import_id,
            policy_version=shadow_version,
            created_by=created_by,
        )
    )
    if baseline_version:
        _require_successful_summary(
            baseline_summary,
            role="BASELINE",
        )
    _require_successful_summary(
        shadow_summary,
        role="CANDIDATE",
    )

    with connect(dsn, row_factory=dict_row) as conn:
        active_after = load_active_policy_snapshot(conn)
    ensure_active_policy_unchanged(active_before, active_after)

    resolved_baseline_batch_id = reused_baseline_batch_id or (
        _summary_batch_id(
            baseline_summary,
            role="baseline",
        )
    )
    shadow_batch_id = _summary_batch_id(
        shadow_summary,
        role="shadow",
    )
    load_snapshot = snapshot_loader or load_batch_shadow_snapshot
    baseline_snapshot = load_snapshot(
        dsn,
        resolved_baseline_batch_id,
    )
    shadow_snapshot = load_snapshot(dsn, shadow_batch_id)
    return build_clause_context_shadow_report(
        baseline=baseline_snapshot,
        shadow=shadow_snapshot,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--gateway", default="127.0.0.1:9001")
    parser.add_argument("--config-release-id", required=True)
    parser.add_argument("--import-id", required=True)
    parser.add_argument("--baseline-policy-version")
    parser.add_argument(
        "--baseline-batch-id",
        help="复用同来源快照的既有基线批次，不再重跑基线策略",
    )
    parser.add_argument("--shadow-policy-version", required=True)
    parser.add_argument("--created-by", required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.output.exists():
        raise SystemExit("CHARTER_RULE_SHADOW_OUTPUT_EXISTS")
    report = run_clause_context_shadow_pair(
        args.dsn,
        llm_gateway=args.gateway,
        config_release_id=args.config_release_id,
        import_id=args.import_id,
        baseline_policy_version=(
            args.baseline_policy_version or ""
        ),
        baseline_batch_id=args.baseline_batch_id or "",
        shadow_policy_version=args.shadow_policy_version,
        created_by=args.created_by,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(
            report,
            output,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        output.write("\n")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "report_version": report["report_version"],
                "critical_diff_count": report[
                    "critical_diff_count"
                ],
                "coverage_categories": report[
                    "coverage_categories"
                ],
                "review_status": report["review_status"],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
