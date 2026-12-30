#!/usr/bin/env python3
"""版本化 release 发布、切换、回滚与状态查询 CLI。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import psycopg

from manage_versioned_release import (
    activate_agent_trajectory_release,
    activate_readonly_inquiry_release,
    activate_versioned_release,
    prepare_versioned_release,
    release_status,
    rollback_versioned_release,
)
from app.run_lifecycle.release_runtime import (
    CURRENT_RELEASE_RUNTIME_CONFIG,
)
from app.run_lifecycle.report_explain_contract import (
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
)
from eval.versioned_release import VersionedReleaseEvidenceError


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
    prepare.add_argument("--policy-source-release-id")
    prepare.add_argument("--policy-as-of")
    prepare.add_argument("--policy-top-k", type=int)
    prepare.add_argument("--policy-pool-k", type=int)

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
    activate.add_argument(
        "--dry-run",
        action="store_true",
        help="只读校验证据与目标 release，不写入任何状态",
    )

    activate_readonly = subparsers.add_parser(
        "activate-readonly-inquiry",
        help=(
            "校验只读查询真实评测证据后发布并切换到目标 release"
        ),
    )
    activate_readonly.add_argument("--dsn", required=True)
    activate_readonly.add_argument("--release-id", required=True)
    activate_readonly.add_argument("--actor", required=True)
    activate_readonly.add_argument(
        "--algorithm-golden",
        type=Path,
        required=True,
    )
    activate_readonly.add_argument(
        "--distribution-gate",
        type=Path,
        required=True,
    )
    activate_readonly.add_argument(
        "--readonly-inquiry-eval",
        type=Path,
        required=True,
    )
    activate_readonly.add_argument(
        "--human-signoff",
        type=Path,
        required=True,
    )
    activate_readonly.add_argument(
        "--dry-run",
        action="store_true",
        help="只读校验证据与目标 release，不写入任何状态",
    )

    activate_agent = subparsers.add_parser(
        "activate-agent-trajectory-eval",
        help=(
            "校验 Agent 轨迹、故障恢复与基线 diff 证据后"
            "发布并切换到目标 release"
        ),
    )
    activate_agent.add_argument("--dsn", required=True)
    activate_agent.add_argument("--release-id", required=True)
    activate_agent.add_argument("--actor", required=True)
    activate_agent.add_argument(
        "--algorithm-golden",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--distribution-gate",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--agent-trajectory-eval",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--agent-trajectory-signoff",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--fault-injected-eval",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--baseline-eval",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--baseline-signoff",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--baseline-diff",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--human-signoff",
        type=Path,
        required=True,
    )
    activate_agent.add_argument(
        "--dry-run",
        action="store_true",
        help="只读校验证据与目标 release，不写入任何状态",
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
                policy_as_of=args.policy_as_of,
                policy_top_k=args.policy_top_k,
                policy_pool_k=args.policy_pool_k,
                policy_source_release_id=(
                    args.policy_source_release_id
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
                dry_run=args.dry_run,
            )
        elif args.command == "activate-readonly-inquiry":
            result = activate_readonly_inquiry_release(
                args.dsn,
                release_id=args.release_id,
                actor=args.actor,
                algorithm_golden=args.algorithm_golden,
                distribution_gate=args.distribution_gate,
                readonly_inquiry_eval=args.readonly_inquiry_eval,
                human_signoff=args.human_signoff,
                dry_run=args.dry_run,
            )
        elif args.command == "activate-agent-trajectory-eval":
            result = activate_agent_trajectory_release(
                args.dsn,
                release_id=args.release_id,
                actor=args.actor,
                algorithm_golden=args.algorithm_golden,
                distribution_gate=args.distribution_gate,
                agent_trajectory_eval=(
                    args.agent_trajectory_eval
                ),
                agent_trajectory_signoff=(
                    args.agent_trajectory_signoff
                ),
                fault_injected_eval=args.fault_injected_eval,
                baseline_eval=args.baseline_eval,
                baseline_signoff=args.baseline_signoff,
                baseline_diff=args.baseline_diff,
                human_signoff=args.human_signoff,
                dry_run=args.dry_run,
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
