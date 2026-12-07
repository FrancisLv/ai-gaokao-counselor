#!/usr/bin/env python3
"""Write an isolated shadow comparison report without mutating formal state."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from charter_rule_extraction_shadow import run_shadow


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SNAPSHOT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-shadow-xiangtan-2025-v0.1.0"
    / "snapshot.json"
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fixture", action="store_true")
    args = parser.parse_args()
    if not args.fixture:
        raise SystemExit("CHARTER_RULE_SHADOW_REQUIRES_EXPLICIT_FIXTURE_MODE")
    if args.output.exists():
        raise SystemExit("CHARTER_RULE_SHADOW_OUTPUT_EXISTS")
    report = run_shadow(args.snapshot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2, sort_keys=True)
        output.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
