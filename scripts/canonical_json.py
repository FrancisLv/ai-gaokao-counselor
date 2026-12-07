"""Canonical JSON bytes shared by deterministic hashes and identities."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def compact_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(compact_json(value).encode("utf-8")).hexdigest()
