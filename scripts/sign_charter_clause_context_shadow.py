#!/usr/bin/env python3
"""Apply explicit human decisions to a complete-clause shadow report."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canonical_json import sha256_json  # noqa: E402
from charter_clause_context_shadow import (  # noqa: E402
    finalize_clause_context_shadow_review,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--decisions",
        type=Path,
        required=True,
        help="JSON 数组：[{diff_id, decision, note}, ...]",
    )
    parser.add_argument("--reviewed-by", required=True)
    parser.add_argument("--reviewed-at", default="")
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.output.exists():
        raise SystemExit("CHARTER_RULE_SHADOW_SIGNED_OUTPUT_EXISTS")
    report = json.loads(
        args.report.read_text(encoding="utf-8")
    )
    decisions = json.loads(
        args.decisions.read_text(encoding="utf-8")
    )
    if not isinstance(decisions, list):
        raise SystemExit(
            "CHARTER_RULE_SHADOW_DECISIONS_MUST_BE_LIST"
        )
    if not isinstance(report, dict):
        raise SystemExit("CHARTER_RULE_SHADOW_REPORT_INVALID")
    signed = finalize_clause_context_shadow_review(
        report,
        decisions=decisions,
        reviewed_by=args.reviewed_by,
        reviewed_at=args.reviewed_at,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(
            signed,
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
                "report_sha256": sha256_json(signed),
                "review_status": signed["review_status"],
                "critical_diff_count": signed[
                    "critical_diff_count"
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
