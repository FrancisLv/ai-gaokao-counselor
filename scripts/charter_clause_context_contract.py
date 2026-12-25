"""Versioned contract for complete clause context extraction."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


SOURCE_UNIT_EXTRACTION_VERSION_V5 = "source-unit-v5"
SOURCE_UNIT_EXTRACTION_VERSION_V6 = "source-unit-v6"
BASELINE_EXTRACTION_VERSION_V4 = "source-unit-v4"
CLAUSE_CONTEXT_GROUPING_VERSION_V2 = "complete-clause-context-v2"
CLAUSE_CONTEXT_GROUPING_VERSION_V3 = "complete-clause-context-v3"
CLAUSE_CONTEXT_GROUPING_VERSION = CLAUSE_CONTEXT_GROUPING_VERSION_V2
CLAUSE_CONTEXT_GROUPING_VERSIONS = frozenset(
    {
        CLAUSE_CONTEXT_GROUPING_VERSION_V2,
        CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    }
)
BASELINE_PROMPT_VERSION = "v13"
BASELINE_SCHEMA_KEY = "m8_rule_extract_units_v8"
BASELINE_SCHEMA_VERSION = "v1"
CLAUSE_CONTEXT_PROMPT_VERSION_V14 = "v14"
CLAUSE_CONTEXT_PROMPT_VERSION_V15 = "v15"
CLAUSE_CONTEXT_PROMPT_VERSION = CLAUSE_CONTEXT_PROMPT_VERSION_V14
CLAUSE_CONTEXT_PROMPT_VERSIONS = frozenset(
    {
        CLAUSE_CONTEXT_PROMPT_VERSION_V14,
        CLAUSE_CONTEXT_PROMPT_VERSION_V15,
    }
)
CLAUSE_CONTEXT_SCHEMA_KEY = "m8_rule_extract_units_v9"
CLAUSE_CONTEXT_SCHEMA_VERSION = "v1"
CLAUSE_CONTEXT_REEXTRACT_PROMPT_KEY = "m8_rule_reextract_units"
CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V14 = "v14"
CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V15 = "v15"
CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION = (
    CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V14
)
CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT = 12000
COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS = frozenset(
    {
        SOURCE_UNIT_EXTRACTION_VERSION_V5,
        SOURCE_UNIT_EXTRACTION_VERSION_V6,
    }
)


def normalize_clause_context_max_input_chars(
    value: Any,
    *,
    error_code: str = "RULE_MODEL_CLAUSE_CONTEXT_MAX_INPUT_INVALID",
) -> int:
    raw = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
        if value in (None, "")
        else value
    )
    if isinstance(raw, bool):
        raise ValueError(error_code)
    try:
        normalized = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(error_code) from exc
    if normalized < 1:
        raise ValueError(error_code)
    return normalized


def requires_complete_clause_contexts(
    extraction_version: str,
) -> bool:
    return (
        str(extraction_version or "").strip()
        in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
    )


def clause_context_grouping_version_for(
    extraction_version: str,
) -> str:
    if (
        str(extraction_version or "").strip()
        == SOURCE_UNIT_EXTRACTION_VERSION_V6
    ):
        return CLAUSE_CONTEXT_GROUPING_VERSION_V3
    return CLAUSE_CONTEXT_GROUPING_VERSION_V2


def clause_context_prompt_version_for(
    extraction_version: str,
) -> str:
    if (
        str(extraction_version or "").strip()
        == SOURCE_UNIT_EXTRACTION_VERSION_V6
    ):
        return CLAUSE_CONTEXT_PROMPT_VERSION_V15
    return CLAUSE_CONTEXT_PROMPT_VERSION_V14


def clause_context_reextract_prompt_version_for(
    extraction_version: str,
) -> str:
    if (
        str(extraction_version or "").strip()
        == SOURCE_UNIT_EXTRACTION_VERSION_V6
    ):
        return CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V15
    return CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V14


def clause_context_contract_matches(
    *,
    prompt_version: str,
    schema_key: str,
    extraction_version: str = SOURCE_UNIT_EXTRACTION_VERSION_V5,
) -> bool:
    return (
        str(prompt_version or "").strip()
        == clause_context_prompt_version_for(extraction_version)
        and str(schema_key or "").strip()
        == CLAUSE_CONTEXT_SCHEMA_KEY
    )


def clause_context_fallback_metadata(
    source: Any,
) -> dict[str, Any]:
    fallback_reason = str(
        getattr(source, "fallback_reason", "") or ""
    )
    if not fallback_reason:
        return {}
    context = getattr(source, "context", None)
    original_context_length = getattr(
        source,
        "original_context_length",
        (
            len(context.text)
            if context is not None
            else len(getattr(source, "text", ""))
        ),
    )
    original_context_text_sha256 = str(
        getattr(
            source,
            "original_context_text_sha256",
            getattr(context, "text_sha256", ""),
        )
        or ""
    )
    return {
        "split_index": getattr(source, "split_index", None),
        "split_count": int(
            getattr(source, "split_count", 1)
        ),
        "fallback_reason": fallback_reason,
        "original_context_length": int(
            original_context_length
        ),
        "original_context_text_sha256": (
            original_context_text_sha256
        ),
        "parent_member_ids": tuple(
            getattr(source, "parent_member_ids", ())
        ),
        "owned_member_ids": tuple(
            getattr(source, "owned_member_ids", ())
        ),
    }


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
