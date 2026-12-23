"""Versioned contract for complete clause context extraction."""
from __future__ import annotations

from dataclasses import dataclass


SOURCE_UNIT_EXTRACTION_VERSION_V5 = "source-unit-v5"
CLAUSE_CONTEXT_PROMPT_VERSION = "v14"
CLAUSE_CONTEXT_SCHEMA_KEY = "m8_rule_extract_units_v9"
CLAUSE_CONTEXT_SCHEMA_VERSION = "v1"
CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT = 12000


def requires_complete_clause_contexts(
    extraction_version: str,
) -> bool:
    return (
        str(extraction_version or "").strip()
        == SOURCE_UNIT_EXTRACTION_VERSION_V5
    )


def clause_context_contract_matches(
    *,
    prompt_version: str,
    schema_key: str,
) -> bool:
    return (
        str(prompt_version or "").strip()
        == CLAUSE_CONTEXT_PROMPT_VERSION
        and str(schema_key or "").strip()
        == CLAUSE_CONTEXT_SCHEMA_KEY
    )


@dataclass(frozen=True)
class ClauseContextMemberInput:
    unit_id: str
    state: str
    start: int
    end: int
    relative_start: int
    relative_end: int
    unit_type: str
    unit_role: str
    text: str
    text_sha256: str
