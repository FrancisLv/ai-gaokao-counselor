#!/usr/bin/env python3
"""Run the immutable province rule-set mapping golden set."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from charter_rule_set_mapping_eval import (
    evaluate_mapping_dataset,
    load_mapping_dataset,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-set-mapping-hunan-2025-v0.1.0-draft"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, required=True)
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


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.output.exists():
        raise SystemExit(
            "RULE_SET_MAPPING_EVAL_OUTPUT_EXISTS"
        )
    dataset = load_mapping_dataset(args.dataset)
    report = evaluate_mapping_dataset(dataset)
    report["git_sha"] = git_sha()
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
    return 0 if report["gate_status"] != "FAILED_QUALITY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
