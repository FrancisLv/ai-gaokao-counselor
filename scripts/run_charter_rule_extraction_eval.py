#!/usr/bin/env python3
"""Run the deterministic charter rule-extraction golden set."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from charter_rule_extraction_eval import evaluate_dataset, load_dataset


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.2.0-draft"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--fixture",
        action="store_true",
        help="运行脚本化边界替身；这是当前唯一支持的 CI 模式",
    )
    return parser.parse_args()


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "UNKNOWN"


def main() -> int:
    args = parse_args()
    if not args.fixture:
        raise SystemExit("CHARTER_RULE_EVAL_REQUIRES_EXPLICIT_FIXTURE_MODE")
    if args.output.exists():
        raise SystemExit("CHARTER_RULE_EVAL_OUTPUT_EXISTS")
    dataset = load_dataset(args.dataset)
    report = evaluate_dataset(dataset)
    report.update(
        {
            "mode": "FIXTURE",
            "quality_mode": "FIXTURE",
            "git_sha": git_sha(),
            "release_id": dataset.manifest["release_id"],
            "extraction_version": "source-unit-v1",
            "model_route": "scripted-source-unit-v1",
            "model_identity": {
                "model_route": "scripted-source-unit-v1",
                "fixture": True,
            },
            "authoritative_quality": False,
            "notice": (
                "fixture 结果只验证代码、指标和失败定位；"
                "不能替代真实模型或人工签字质量结论。"
            ),
        }
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2, sort_keys=True)
        output.write("\n")
    return 0 if report["gate_status"] != "FAILED_QUALITY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
