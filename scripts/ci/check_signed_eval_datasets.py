#!/usr/bin/env python3
"""Validate manifests used by the offline evaluation CI gate."""
from __future__ import annotations

import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
DATASETS = (
    ROOT
    / "data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json",
    ROOT
    / "data/golden/readonly-inquiry-hunan-2025-v0.1.1-"
    "rel_vp_235c2554254305a01f673ece/manifest.json",
    ROOT
    / "data/golden/report-explain-hunan-2025-v0.2.6-"
    "rel_vp_844b0bc4a4f485e3f4f9d2b3/manifest.json",
    ROOT
    / "data/golden/report-explain-hunan-2025-v0.2.7/"
    "manifest.json",
    ROOT
    / "data/golden/agent-trajectory-hunan-2025-v0.1.1/manifest.json",
    ROOT
    / "data/golden/history-probability-hunan-2025-v0.1.1/manifest.json",
    ROOT
    / "data/golden/charter-rule-extraction-hunan-2025-v0.9.0/"
    "manifest.json",
)


def validate_manifest(path: Path) -> list[str]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{path}: cannot load manifest: {exc}"]
    problems: list[str] = []
    version = str(manifest.get("dataset_version") or "")
    if manifest.get("owner_status") != "SIGNED_OFF":
        problems.append(
            f"{path}: owner_status must be SIGNED_OFF, got "
            f"{manifest.get('owner_status')!r}"
        )
    if manifest.get("immutable") is not True:
        problems.append(f"{path}: immutable must be true")
    if "draft" in version.lower():
        problems.append(f"{path}: draft dataset is not allowed")
    case_count = manifest.get("case_count")
    if (
        not isinstance(case_count, int)
        or isinstance(case_count, bool)
        or case_count <= 0
    ):
        problems.append(f"{path}: case_count must be a positive integer")
    if not manifest.get("dataset_sha256"):
        problems.append(f"{path}: dataset_sha256 is missing")
    return problems


def main() -> int:
    problems: list[str] = []
    for path in DATASETS:
        problems.extend(validate_manifest(path))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(f"validated {len(DATASETS)} signed evaluation manifests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
