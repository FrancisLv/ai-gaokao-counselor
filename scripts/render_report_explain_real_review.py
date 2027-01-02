#!/usr/bin/env python3
"""从报告解释真实评测产物生成中文人工审阅稿。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from eval.report_explain_eval import (  # noqa: E402
    ReportExplainCaseOutcome,
    load_report_explain_eval_dataset,
    parse_report_explain_outcome,
    render_report_explain_review_markdown,
    verify_report_explain_eval_run,
)


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="生成报告解释真实模型评测中文人工审阅稿",
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--outcomes", type=Path, required=True)
    parser.add_argument("--eval-run", type=Path, required=True)
    parser.add_argument("--previous-eval-run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args(argv)


def load_outcomes(
    path: Path,
) -> dict[str, ReportExplainCaseOutcome]:
    try:
        payloads = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "outcomes file is unreadable or invalid JSONL"
        ) from exc
    outcomes: dict[str, ReportExplainCaseOutcome] = {}
    for payload in payloads:
        outcome = parse_report_explain_outcome(payload)
        if outcome.case_id in outcomes:
            raise ValueError(
                f"duplicate outcome case_id: {outcome.case_id}"
            )
        outcomes[outcome.case_id] = outcome
    return outcomes


def load_eval_run(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "eval run file is unreadable or invalid JSON"
        ) from exc
    if not isinstance(payload, dict):
        raise ValueError("eval run payload must be an object")
    verify_report_explain_eval_run(payload)
    return payload


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        dataset = load_report_explain_eval_dataset(args.dataset)
        outcomes = load_outcomes(args.outcomes)
        expected_ids = {
            str(case["case_id"]) for case in dataset.cases
        }
        if set(outcomes) != expected_ids:
            raise ValueError(
                "outcomes do not match dataset case_ids"
            )
        eval_run = load_eval_run(args.eval_run)
        dataset_identity = eval_run.get("dataset")
        if (
            not isinstance(dataset_identity, dict)
            or dataset_identity.get("version")
            != dataset.manifest["dataset_version"]
        ):
            raise ValueError(
                "eval run dataset does not match dataset"
            )
        previous_eval_run = (
            load_eval_run(args.previous_eval_run)
            if args.previous_eval_run is not None
            else None
        )
        if args.output.exists():
            raise RuntimeError("拒绝覆盖已有审阅稿")
        rendered = render_report_explain_review_markdown(
            dataset,
            outcomes,
            eval_run=eval_run,
            previous_eval_run=previous_eval_run,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as handle:
            handle.write(rendered)
        print(
            f"cases={len(dataset.cases)} output={args.output}"
        )
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
