"""Run and record real serial-vs-concurrent rule extraction acceptance."""
from __future__ import annotations

import argparse
import json

import grpc
import psycopg

from api.llmgw.v1 import llmgw_pb2_grpc

from charter_rule_concurrency_acceptance import (
    DEFAULT_PERFORMANCE_TARGET_MS,
    activate_batch_concurrency_policy,
    activate_serial_concurrency_rollback,
    persist_concurrency_acceptance,
)
from charter_rule_extraction_concurrency import (
    validate_batch_concurrency,
)
from process_charter_extractions import (
    load_import_items,
    process_charter_batch,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run")
    run.add_argument("--dsn", required=True)
    run.add_argument("--gateway", default="127.0.0.1:9001")
    run.add_argument("--import-id", required=True)
    run.add_argument("--config-release-id", required=True)
    run.add_argument(
        "--extraction-version",
        default="source-unit-v3",
    )
    run.add_argument("--model-id", default="deepseek-v4-pro")
    run.add_argument(
        "--created-by",
        default="concurrency-acceptance",
    )
    run.add_argument(
        "--concurrency",
        type=int,
        required=True,
    )
    run.add_argument(
        "--rollout-role",
        choices=("CONTROL", "CANDIDATE"),
        required=True,
    )

    record = subparsers.add_parser("record")
    record.add_argument("--dsn", required=True)
    record.add_argument("--serial-batch-id", required=True)
    record.add_argument("--concurrent-batch-id", required=True)
    record.add_argument(
        "--performance-target-ms",
        type=int,
        default=DEFAULT_PERFORMANCE_TARGET_MS,
    )
    record.add_argument(
        "--verified-by",
        default="concurrency-acceptance",
    )

    activate = subparsers.add_parser("activate")
    activate.add_argument("--dsn", required=True)
    activate.add_argument("--acceptance-id", required=True)
    activate.add_argument("--policy-version", required=True)
    activate.add_argument("--activated-by", required=True)

    rollback = subparsers.add_parser("rollback")
    rollback.add_argument("--dsn", required=True)
    rollback.add_argument("--policy-version", required=True)
    rollback.add_argument("--activated-by", required=True)
    rollback.add_argument("--reason", required=True)
    return parser.parse_args()


def _run_batch(args: argparse.Namespace) -> dict:
    concurrency = validate_batch_concurrency(args.concurrency)
    lock_name = "charter-extraction-pending-v1"
    with psycopg.connect(args.dsn, autocommit=True) as lock_conn:
        locked = lock_conn.execute(
            """
            SELECT pg_try_advisory_lock(
                hashtextextended(%s, 0)
            )
            """,
            (lock_name,),
        ).fetchone()[0]
        if not locked:
            raise SystemExit("EXTRACTION_ALREADY_RUNNING")
        try:
            pending = load_import_items(args.dsn, args.import_id)
            with grpc.insecure_channel(args.gateway) as channel:
                stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
                return process_charter_batch(
                    args.dsn,
                    pending,
                    stub=stub,
                    config_release_id=args.config_release_id,
                    created_by=args.created_by,
                    model_id=args.model_id,
                    extraction_version=args.extraction_version,
                    rollout_role=args.rollout_role,
                    batch_concurrency=concurrency,
                )
        finally:
            lock_conn.execute(
                """
                SELECT pg_advisory_unlock(
                    hashtextextended(%s, 0)
                )
                """,
                (lock_name,),
            )


def main() -> None:
    args = parse_args()
    if args.command == "run":
        result = _run_batch(args)
    elif args.command == "record":
        result = persist_concurrency_acceptance(
            args.dsn,
            serial_batch_id=args.serial_batch_id,
            concurrent_batch_id=args.concurrent_batch_id,
            performance_target_ms=args.performance_target_ms,
            verified_by=args.verified_by,
        )
    elif args.command == "activate":
        result = activate_batch_concurrency_policy(
            args.dsn,
            acceptance_id=args.acceptance_id,
            policy_version=args.policy_version,
            activated_by=args.activated_by,
        )
    else:
        result = activate_serial_concurrency_rollback(
            args.dsn,
            policy_version=args.policy_version,
            activated_by=args.activated_by,
            reason=args.reason,
        )
    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
