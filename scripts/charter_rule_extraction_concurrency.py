"""Shared batch concurrency bounds for rule extraction."""
from __future__ import annotations

from typing import Any


BATCH_CONCURRENCY_MIN = 1
BATCH_CONCURRENCY_MAX = 8


def validate_batch_concurrency(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(
            "CHARTER_RULE_EXTRACTION_BATCH_CONCURRENCY_INVALID"
        )
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "CHARTER_RULE_EXTRACTION_BATCH_CONCURRENCY_INVALID"
        ) from exc
    if not BATCH_CONCURRENCY_MIN <= parsed <= BATCH_CONCURRENCY_MAX:
        raise ValueError(
            "CHARTER_RULE_EXTRACTION_BATCH_CONCURRENCY_INVALID"
        )
    return parsed
