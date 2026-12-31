#!/usr/bin/env python3
"""Verify signed offline evaluation outputs before CI can pass."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Mapping


EXPECTED: dict[str, dict[str, str]] = {
    "python": {
        "charter-rule-extraction.json": (
            "charter-rule-extraction-hunan-2025-v0.9.0"
        ),
        "report-explain.json": (
            "report-explain-hunan-2025-v0.2.6-"
            "rel_vp_844b0bc4a4f485e3f4f9d2b3"
        ),
        "readonly-inquiry.json": (
            "readonly-inquiry-hunan-2025-v0.1.1-"
            "rel_vp_235c2554254305a01f673ece"
        ),
        "agent-trajectory.json": (
            "agent-trajectory-hunan-2025-v0.1.1"
        ),
    },
    "history": {
        "history-probability.json": (
            "history-probability-hunan-2025-v0.1.1"
        ),
    },
}
_FIXTURE_MODES = frozenset({"CONTRACT_STUB", "FIXTURE"})


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _dataset_fields(payload: Mapping[str, Any]) -> tuple[str, str]:
    dataset = _mapping(payload.get("dataset"))
    version = str(
        dataset.get("dataset_version")
        or dataset.get("version")
        or payload.get("dataset_version")
        or ""
    )
    owner_status = str(
        dataset.get("owner_status")
        or payload.get("owner_status")
        or ""
    )
    return version, owner_status


def verify_output(
    path: Path,
    expected_version: str,
) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{path}: cannot load output: {exc}"]
    if not isinstance(payload, Mapping):
        return [f"{path}: evaluation output must be a JSON object"]

    problems: list[str] = []
    version, owner_status = _dataset_fields(payload)
    if version != expected_version:
        problems.append(
            f"{path}: dataset version {version!r} != "
            f"{expected_version!r}"
        )
    if "draft" in version.lower():
        problems.append(f"{path}: draft dataset is not allowed")
    if owner_status != "SIGNED_OFF":
        problems.append(
            f"{path}: owner_status must be SIGNED_OFF, got "
            f"{owner_status!r}"
        )
    hard_gate = str(
        payload.get("hard_gate_status")
        or payload.get("gate_status")
        or ""
    )
    if hard_gate != "PASS":
        problems.append(
            f"{path}: hard gate must be PASS, got {hard_gate!r}"
        )
    execution = _mapping(payload.get("execution"))
    mode = str(
        execution.get("execution_mode")
        or payload.get("execution_mode")
        or payload.get("mode")
        or ""
    )
    if (
        mode in _FIXTURE_MODES
        and payload.get("authoritative_quality") is True
    ):
        problems.append(
            f"{path}: fixture output cannot claim authoritative quality"
        )
    return problems


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("output_dir", type=Path)
    parser.add_argument(
        "--kind",
        choices=tuple(EXPECTED),
        required=True,
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    problems: list[str] = []
    for filename, expected_version in EXPECTED[args.kind].items():
        problems.extend(
            verify_output(
                args.output_dir / filename,
                expected_version,
            )
        )
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(
        f"verified {len(EXPECTED[args.kind])} signed offline "
        f"evaluation outputs ({args.kind})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
