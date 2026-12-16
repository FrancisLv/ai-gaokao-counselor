#!/usr/bin/env python3
"""Run the charter rule-extraction golden set in fixture or real mode."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from charter_rule_extraction_eval import (
    dataset_identity,
    evaluate_dataset,
    load_dataset,
)
from charter_rule_extraction_real_eval import (
    DEFAULT_CNY_PER_USD,
    DEFAULT_CONFIG_RELEASE_ID,
    DEFAULT_COST_LIMIT_CNY,
    DEFAULT_PROVIDER_ATTEMPT_LIMIT,
    DEFAULT_TOKEN_LIMIT,
    RealEvalLimits,
    RealEvaluationBudgetStop,
    run_real_evaluation,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.0-draft"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--fixture",
        action="store_true",
        help="运行离线脚本化边界替身，不产生模型费用",
    )
    mode.add_argument(
        "--execute-real",
        action="store_true",
        help="显式执行真实模型评测；会产生模型费用且要求数据集已签核",
    )
    parser.add_argument(
        "--dsn",
        help="真实模式必填：本地/测试 PostgreSQL DSN",
    )
    parser.add_argument(
        "--llm-gateway",
        help="真实模式必填：svc-llm-gateway 地址",
    )
    parser.add_argument(
        "--config-release-id",
        help=(
            "真实模式必填：包含规则抽取与预筛路由的已发布配置 "
            f"release，例如 {DEFAULT_CONFIG_RELEASE_ID}"
        ),
    )
    parser.add_argument(
        "--provider-attempt-limit",
        type=int,
        default=DEFAULT_PROVIDER_ATTEMPT_LIMIT,
    )
    parser.add_argument(
        "--cost-limit-cny",
        type=float,
        default=DEFAULT_COST_LIMIT_CNY,
    )
    parser.add_argument(
        "--cny-per-usd",
        type=float,
        default=DEFAULT_CNY_PER_USD,
    )
    parser.add_argument(
        "--token-limit",
        type=int,
        default=DEFAULT_TOKEN_LIMIT,
    )
    return parser.parse_args(argv)


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "UNKNOWN"


def _extraction_version(manifest: dict) -> str:
    versions = [
        str(version)
        for version in manifest.get("extraction_versions") or ()
        if str(version).strip()
    ]
    if len(versions) == 1:
        return versions[0]
    return "source-unit-v1"


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2, sort_keys=True)
        output.write("\n")


def _fixture_report(dataset, report: dict) -> dict:
    extraction_version = _extraction_version(dataset.manifest)
    report.update(
        {
            "mode": "FIXTURE",
            "quality_mode": "FIXTURE",
            "execution_status": "COMPLETED",
            "git_sha": git_sha(),
            "release_id": dataset.manifest["release_id"],
            "extraction_version": extraction_version,
            "model_route": f"scripted-{extraction_version}",
            "model_identity": {
                "model_route": f"scripted-{extraction_version}",
                "fixture": True,
            },
            "authoritative_quality": False,
            "notice": (
                "fixture 结果只验证代码、指标和失败定位；"
                "不能替代真实模型或人工签字质量结论。"
            ),
        }
    )
    return report


def _budget_stop_report(dataset, stop: RealEvaluationBudgetStop) -> dict:
    return {
        "dataset_version": dataset.manifest["dataset_version"],
        "dataset_sha256": dataset.dataset_sha256,
        "cases_sha256": dataset.cases_sha256,
        "dataset_identity": dataset_identity(dataset.manifest),
        "owner_status": dataset.manifest.get("owner_status"),
        "mode": "REAL_MODEL",
        "quality_mode": "REAL_MODEL",
        "authoritative_quality": False,
        "execution_status": "BUDGET_STOP",
        "gate_status": "BLOCKED_BUDGET",
        "release_id": stop.model_identity.get(
            "config_release_id",
            "",
        ),
        "dataset_release_id": dataset.manifest.get("release_id"),
        "stop_reason": stop.stop_reason,
        "run_id": stop.run_id,
        "session_id": stop.session_id,
        "model_identity": stop.model_identity,
        "budget": stop.budget,
        "git_sha": git_sha(),
        "notice": (
            "真实评测在预算门禁处停止；该报告不构成质量证明，"
            "不得持久化为 PASS 证明。"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.fixture and not args.execute_real:
        raise SystemExit("CHARTER_RULE_EVAL_REQUIRES_EXPLICIT_MODE")
    if args.output.exists():
        raise SystemExit("CHARTER_RULE_EVAL_OUTPUT_EXISTS")
    if args.execute_real:
        missing = [
            flag
            for flag, value in (
                ("--dsn", args.dsn),
                ("--llm-gateway", args.llm_gateway),
                ("--config-release-id", args.config_release_id),
            )
            if not str(value or "").strip()
        ]
        if missing:
            raise SystemExit(
                "CHARTER_RULE_EVAL_REAL_CONFIG_REQUIRED: "
                + ", ".join(missing)
            )
        try:
            limits = RealEvalLimits(
                provider_attempt_limit=args.provider_attempt_limit,
                cost_limit_cny=args.cost_limit_cny,
                cny_per_usd=args.cny_per_usd,
                token_limit=args.token_limit,
            )
            limits.validate()
        except ValueError as error:
            raise SystemExit(str(error)) from None
    dataset = load_dataset(args.dataset)
    if args.fixture:
        report = _fixture_report(dataset, evaluate_dataset(dataset))
        _write_report(args.output, report)
        return 0 if report["gate_status"] != "FAILED_QUALITY" else 1

    try:
        report = run_real_evaluation(
            dataset,
            dsn=args.dsn,
            llm_gateway=args.llm_gateway,
            config_release_id=args.config_release_id,
            limits=limits,
        )
    except RealEvaluationBudgetStop as stop:
        _write_report(
            args.output,
            _budget_stop_report(dataset, stop),
        )
        return 2
    report.update(
        {
            "git_sha": git_sha(),
            "extraction_version": _extraction_version(dataset.manifest),
        }
    )
    _write_report(args.output, report)
    return 0 if report["gate_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
