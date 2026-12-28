"""Deep seam for extracting review candidates from a parsed charter."""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from copy import deepcopy
from dataclasses import asdict, dataclass, field, is_dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from rag.etl import DocMeta, split_charter

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_physical_rules import derive_physical_restriction_candidates
import charter_physical_rules as physical
from canonical_json import sha256_json
from charter_rule_checkpoint import (
    RuleExtractionCheckpoint,
    RuleExtractionCheckpointError,
    RuleExtractionCheckpointIdentity,
    RuleExtractionCheckpointIdentityMismatch,
    RuleExtractionCheckpointPlan,
    RuleExtractionCheckpointStore,
)
from charter_rule_extraction_concurrency import validate_batch_concurrency
from charter_rule_admission_timing import (
    ADMISSION_TIMING_POLICY_VERSION,
    POST_ADMISSION_LANGUAGE_ADVISORY_DISPOSITION_SOURCE,
    detect_post_admission_language_notice,
)
from charter_rule_health_advisories import (
    DETERMINISTIC_SOFT_HEALTH_ADVISORY_DISPOSITION_SOURCE,
    HEALTH_ADVISORY_POLICY_VERSION,
    detect_soft_health_advisories,
)
from charter_rule_prefilter import (
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_ENABLED,
    PREFILTER_MODE_SHADOW,
    PREFILTER_SAFE_SKIP_REASON_CODE,
    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
    RULE_PREFILTER_PROMPT_KEY,
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_PROMPT_VERSION_V5,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_KEY,
    RULE_PREFILTER_SCHEMA_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION_V2,
    RulePrefilterBatchRequest,
    RulePrefilterClauseContextInput,
    RulePrefilterClauseContextMemberInput,
    RulePrefilterContextDecision,
    RulePrefilterModelAdapter,
    RulePrefilterUnitInput,
    context_prefilter_contract_matches,
    deterministic_force_main_reason,
    prefilter_uses_graded_hard_cues,
    shadow_prefilter_context_observations,
    shadow_prefilter_observation,
    validate_prefilter_context_response,
    validate_prefilter_mode,
    validate_prefilter_response,
)
from charter_major_names import (
    canonical_major_name,
    merge_canonical_scope_items,
    ordered_canonical_major_names,
)
from charter_major_scope import compile_major_scope
from charter_rule_semantics import (
    SEMANTIC_RULES_VERSION_V1,
    SEMANTIC_RULES_VERSION_V2,
    SEMANTIC_RULES_VERSION_V3,
    SOURCE_PRIORITY_DETERMINISTIC,
    SOURCE_PRIORITY_LLM,
    canonical_expression,
    deduplicate_rule_semantics,
)
from charter_rule_requirements import (
    CONTROLLED_REQUIREMENT_SCHEMA_KEYS,
    RequirementCompilationError,
    compile_admission_requirement,
    controlled_requirement_profile_fields,
    validate_requirement_evidence,
)
from charter_clause_context_contract import (
    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
    CLAUSE_CONTEXT_GROUPING_VERSION,
    CLAUSE_CONTEXT_GROUPING_VERSION_V2,
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    CLAUSE_CONTEXT_PROMPT_VERSION as SOURCE_UNIT_PROMPT_VERSION_V14,
    CLAUSE_CONTEXT_PROMPT_VERSION_V15 as SOURCE_UNIT_PROMPT_VERSION_V15,
    CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V14
    as SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V14,
    CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V15
    as SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V15,
    CLAUSE_CONTEXT_SCHEMA_KEY as SOURCE_UNIT_SCHEMA_KEY_V9,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    SOURCE_UNIT_EXTRACTION_VERSION_V6,
    ClauseContextMemberInput,
    clause_context_grouping_version_for,
    clause_context_contract_matches,
    clause_context_fallback_metadata,
    normalize_clause_context_max_input_chars,
    requires_complete_clause_contexts,
)
from charter_clause_context_fallback import (
    CONTEXT_SIZE_FALLBACK,
    ClauseContextSegment,
    ClauseContextSizeFailure,
    clause_context_fallback_checkpoint_record,
    plan_clause_context_batches,
)
from charter_rule_scope_contract import (
    INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED,
    INHERITED_SCOPE_REFERENCE_CUE_EXPANSION,
    academic_unit_name_supported_by_quote,
    canonical_province_name,
    explicit_inherited_scope_reference_spans,
    inherited_scope_reference_is_explicit,
    inherited_scope_reference_matches_source,
    inherited_scope_reference_transfers_scope,
    normalize_academic_unit_names,
    normalize_applicable_provinces_strict,
    normalize_inherited_scope_reference,
    normalize_special_plan_names,
    province_supported_by_quote,
)
from charter_rule_source_units import (
    HARD_CUE_STRENGTH_BLOCKING,
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
    HardCueInventory,
    RuleSourceUnit,
    RuleSourceUnitSet,
    enumerate_rule_source_units,
    inventory_hard_cues,
)
from charter_clause_context import (
    ClauseContext,
    build_clause_contexts,
    validate_clause_context_input,
)
from charter_rule_templates import (
    derive_candidate_rule_template,
    derive_physical_rule_templates,
)
from charter_rule_v1_scope import (
    ART_SPECIAL_MAJOR_ROSTER_VERSION,
    OUT_OF_V1_ART_SPECIAL,
    V1_ADMISSION_SCOPE_POLICY_VERSION_V1,
    V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
    V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT,
    V1_SCOPE_MIXED,
    V1_SCOPE_OUT_OF_SCOPE,
    V1AdmissionScopeDecision,
    classify_source_unit_v1_scope,
    filter_advisory_v1_scope,
    filter_rule_v1_scope,
    scope_item_level,
    scope_parent_lead_in,
    v1_scope_exclusion_records,
)
from charter_scope_inheritance import (
    close_context_scope_inheritance,
)
from extract_rule_candidates import candidate_rows
from import_rule_extraction_candidates import (
    FIELD_SOURCE_PATTERNS,
    normalize_integral_numbers,
    validate_candidate,
)
from shared_policy_catalog import (
    SharedPolicyClauseCatalogItem,
    global_health_policy_reference_identity,
    is_global_health_serious_disease_heading,
    load_shared_policy_catalog_from_asset,
    match_global_health_prerequisite,
    match_global_health_prerequisite_group,
)

LEGACY_EXTRACTION_VERSION = "legacy-v1"
SOURCE_UNIT_EXTRACTION_VERSION = "source-unit-v1"
SOURCE_UNIT_EXTRACTION_VERSION_V2 = "source-unit-v2"
SOURCE_UNIT_EXTRACTION_VERSION_V3 = "source-unit-v3"
SOURCE_UNIT_EXTRACTION_VERSION_V4 = "source-unit-v4"
SOURCE_UNIT_EXTRACTION_VERSIONS = {
    SOURCE_UNIT_EXTRACTION_VERSION,
    SOURCE_UNIT_EXTRACTION_VERSION_V2,
    SOURCE_UNIT_EXTRACTION_VERSION_V3,
    SOURCE_UNIT_EXTRACTION_VERSION_V4,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    SOURCE_UNIT_EXTRACTION_VERSION_V6,
}
SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS = {
    SEMANTIC_RULES_VERSION_V2,
    SEMANTIC_RULES_VERSION_V3,
}
SOURCE_UNIT_PROMPT_KEY = "m8_rule_extract_units"
SOURCE_UNIT_PROMPT_VERSION = "v11"
SOURCE_UNIT_PROMPT_VERSION_V12 = "v12"
SOURCE_UNIT_PROMPT_VERSION_V13 = "v13"
SOURCE_UNIT_SCHEMA_KEY_V6 = "m8_rule_extract_units_v6"
SOURCE_UNIT_SCHEMA_KEY_V7 = "m8_rule_extract_units_v7"
SOURCE_UNIT_SCHEMA_KEY = "m8_rule_extract_units_v8"
SOURCE_UNIT_SCHEMA_VERSION = "v1"
SOURCE_UNIT_REEXTRACT_PROMPT_KEY = "m8_rule_reextract_units"
SOURCE_UNIT_REEXTRACT_PROMPT_VERSION = "v12"
SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V13 = "v13"
SOURCE_UNIT_SCHOOL_SCOPE_SCHEMA_KEYS = {
    SOURCE_UNIT_SCHEMA_KEY_V6,
    SOURCE_UNIT_SCHEMA_KEY_V7,
    SOURCE_UNIT_SCHEMA_KEY,
    SOURCE_UNIT_SCHEMA_KEY_V9,
}
SOURCE_UNIT_SCHOOL_SCOPE_PROMPT_VERSIONS = {
    "v9",
    "v10",
    SOURCE_UNIT_PROMPT_VERSION,
    SOURCE_UNIT_PROMPT_VERSION_V12,
    SOURCE_UNIT_PROMPT_VERSION_V13,
    SOURCE_UNIT_PROMPT_VERSION_V14,
    SOURCE_UNIT_PROMPT_VERSION_V15,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V13,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V14,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V15,
}
SOURCE_UNIT_SEMANTIC_SCHEMA_KEYS = {
    "m8_rule_extract_units_v4",
    SOURCE_UNIT_SCHEMA_KEY_V6,
    SOURCE_UNIT_SCHEMA_KEY_V7,
    SOURCE_UNIT_SCHEMA_KEY,
    SOURCE_UNIT_SCHEMA_KEY_V9,
}
SOURCE_UNIT_SEMANTIC_PROMPT_VERSIONS = {
    "v5",
    "v6",
    "v7",
    "v8",
    "v9",
    "v10",
    SOURCE_UNIT_PROMPT_VERSION,
    SOURCE_UNIT_PROMPT_VERSION_V12,
    SOURCE_UNIT_PROMPT_VERSION_V13,
    SOURCE_UNIT_PROMPT_VERSION_V14,
    SOURCE_UNIT_PROMPT_VERSION_V15,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V13,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V14,
    SOURCE_UNIT_REEXTRACT_PROMPT_VERSION_V15,
}
RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS = 8192
RULE_EXTRACT_TRUNCATION_MAX_OUTPUT_TOKENS = 16384
RULE_EXTRACT_MAX_VALIDATION_FEEDBACK_RETRIES = 2
PREFILTER_RETRY_BACKOFF_SECONDS = 0.25
PREFILTER_RETRYABLE_ERROR_CODES = frozenset(
    {
        "RULE_MODEL_TIMEOUT",
        "RULE_MODEL_UNAVAILABLE",
        "RULE_MODEL_RATE_LIMITED",
    }
)
DETERMINISTIC_LENS_DEGREE_DISPOSITION_SOURCE = (
    "DETERMINISTIC_LENS_DEGREE_ADVISORY_V1"
)
DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT_DISPOSITION_SOURCE = (
    "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT"
)
DETERMINISTIC_GLOBAL_HEALTH_PREREQUISITE_DISPOSITION_SOURCE = (
    "DETERMINISTIC_GLOBAL_HEALTH_PREREQUISITE_V1"
)
DETERMINISTIC_GLOBAL_HEALTH_STRUCTURE_DISPOSITION_SOURCE = (
    "DETERMINISTIC_GLOBAL_HEALTH_STRUCTURE_V1"
)
DETERMINISTIC_CLAUSE_CONTEXT_LEAD_IN_DISPOSITION_SOURCE = (
    "DETERMINISTIC_CLAUSE_CONTEXT_LEAD_IN_V1"
)
DETERMINISTIC_PHYSICAL_RULE_DISPOSITION_SOURCE = (
    "deterministic-physical-rule-v1"
)
DETERMINISTIC_PHYSICAL_RULE_RECOVERY = (
    "DETERMINISTIC_PHYSICAL_RULE_RECOVERY"
)
MODEL_SEMANTIC_GLOBAL_HEALTH_RECONCILED_DISPOSITION_SOURCE = (
    "MODEL_SEMANTIC_GLOBAL_HEALTH_RECONCILED_V1"
)
MODEL_UNSUPPORTED_GLOBAL_HEALTH_STRUCTURE_RECONCILED_DISPOSITION_SOURCE = (
    "MODEL_UNSUPPORTED_GLOBAL_HEALTH_STRUCTURE_RECONCILED_V1"
)
MODEL_DISPOSITIONS = ("RULE", "ADVISORY", "NOT_RELEVANT", "UNSUPPORTED")
TERMINAL_EVIDENCE_PUNCTUATION = frozenset("。！？；.!?;")
_CLAUSE_ITEM_PREFIX_RE = re.compile(
    r"^\s*(?:(?:[（(][一二三四五六七八九十百]+[）)])|"
    r"(?:[0-9]{1,3}[.、])|(?:[（(][0-9]{1,3}[）)]))\s*"
)
_CLAUSE_LEAD_IN_SUFFIX_RE = re.compile(r"[:：]\s*$")
_EXCEPTION_SUFFIX_RE = re.compile(
    r"(?:除外|不适用|不含|不包括)[。；;]?$"
)
_EXCEPTION_FORBIDDEN_CUES_RE = re.compile(
    r"限招|限报|只招|仅招|不得|须|不予录取|不能录取"
)
_CONVENTIONAL_ARTICLE_COMPONENT_RE = re.compile(
    r"^\d{1,3}[.．、](?:\s|$)"
)
_CONVENTIONAL_SUBSECTION_COMPONENT_RE = re.compile(
    r"^[（(][一二三四五六七八九十百千零〇两]+[）)]"
)


def _global_health_scope_kind(match: Any) -> str:
    if match.review_status == "VERIFIED":
        return "NATIONAL_BASELINE"
    if match.error_code in {
        "GLOBAL_HEALTH_POLICY_TEXT_MISMATCH",
        "GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC",
    }:
        return "SCHOOL_SPECIFIC"
    return "UNRESOLVED"


def _conventional_subsection_scope(
    source_section: str,
) -> tuple[str, str, str] | None:
    parts = [
        part.strip()
        for part in source_section.split(" > ")
        if part.strip()
    ]
    if len(parts) < 3:
        return None
    if not _CONVENTIONAL_ARTICLE_COMPONENT_RE.match(parts[-1]):
        return None
    subsection = parts[-2]
    if not _CONVENTIONAL_SUBSECTION_COMPONENT_RE.match(subsection):
        return None
    return (
        " > ".join(parts[:-1]),
        " > ".join(parts[:-2]),
        subsection,
    )


def _section_is_ancestor(
    section: str,
    ancestor: str,
) -> bool:
    normalized_section = section.strip()
    normalized_ancestor = ancestor.strip()
    if not normalized_section or not normalized_ancestor:
        return False
    return (
        normalized_section == normalized_ancestor
        or normalized_ancestor.startswith(
            normalized_section + " > "
        )
    )


@dataclass(frozen=True)
class _GlobalHealthStructuralGroup:
    group_id: str
    heading_unit: RuleSourceUnit
    structural_units: tuple[RuleSourceUnit, ...]
    content_units: tuple[RuleSourceUnit, ...]
    match: Any


def _section_parent_path(source_section: str) -> str:
    parts = [
        part.strip()
        for part in source_section.split(" > ")
        if part.strip()
    ]
    if len(parts) < 2:
        return ""
    return " > ".join(parts[:-1])


def _global_health_structural_groups(
    units: Sequence[RuleSourceUnit],
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> tuple[_GlobalHealthStructuralGroup, ...]:
    """Resolve complete global-health groups split across source units."""
    if not units or not catalog:
        return ()
    ordered = tuple(
        sorted(
            units,
            key=lambda unit: (unit.start, unit.end, unit.unit_id),
        )
    )
    groups: list[_GlobalHealthStructuralGroup] = []
    seen_sections: set[str] = set()
    for heading_index, heading in enumerate(ordered):
        if not is_global_health_serious_disease_heading(
            heading.text
        ):
            continue
        subsection_section = heading.source_section.strip()
        if (
            not subsection_section
            or subsection_section in seen_sections
        ):
            continue
        block = [heading]
        cursor = heading_index + 1
        while cursor < len(ordered):
            candidate = ordered[cursor]
            section = candidate.source_section.strip()
            if not (
                section == subsection_section
                or section.startswith(subsection_section + " > ")
            ):
                break
            block.append(candidate)
            cursor += 1
        if len(block) < 2:
            continue

        ancestor_section = _section_parent_path(subsection_section)
        policy_references: list[RuleSourceUnit] = []
        cursor = heading_index - 1
        while cursor >= 0:
            candidate = ordered[cursor]
            if candidate.source_section.strip() != ancestor_section:
                break
            if not global_health_policy_reference_identity(
                candidate.text,
                catalog,
            ):
                break
            policy_references.append(candidate)
            cursor -= 1
        policy_references.reverse()
        combined_units = (
            *policy_references,
            *block,
        )
        group_match = match_global_health_prerequisite_group(
            tuple(unit.text for unit in combined_units),
            catalog,
        )
        if (
            not group_match.detected
            or group_match.match is None
            or group_match.match.review_status
            not in {"VERIFIED", "PENDING_REVIEW"}
        ):
            continue
        participating = tuple(
            combined_units[index]
            for index in group_match.unit_indexes
            if 0 <= index < len(combined_units)
        )
        participating_ids = {
            unit.unit_id for unit in participating
        }
        if heading.unit_id not in participating_ids:
            continue
        structural_units = tuple(
            unit
            for unit in participating
            if (
                unit.unit_id == heading.unit_id
                or bool(
                    global_health_policy_reference_identity(
                        unit.text,
                        catalog,
                    )
                )
            )
        )
        structural_ids = {
            unit.unit_id for unit in structural_units
        }
        content_units = tuple(
            unit
            for unit in participating
            if unit.unit_id not in structural_ids
        )
        if not content_units:
            continue
        groups.append(
            _GlobalHealthStructuralGroup(
                group_id=f"scope:{subsection_section}",
                heading_unit=heading,
                structural_units=structural_units,
                content_units=content_units,
                match=group_match.match,
            )
        )
        seen_sections.add(subsection_section)
    return tuple(groups)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_EVIDENCE_BOUNDARY_CHARS = frozenset(
    " \t\r\n、，,。；;：:!?！？()（）[]【】{}<>《》“”\"'·/|"
)


def _unique_boundary_evidence_start(
    source_text: str,
    quote: str,
) -> int | None:
    starts = _boundary_evidence_starts(source_text, quote)
    return starts[0] if len(starts) == 1 else None


def _boundary_evidence_starts(
    source_text: str,
    quote: str,
    *,
    start: int = 0,
    end: int | None = None,
) -> list[int]:
    if not quote:
        return []
    limit = len(source_text) if end is None else min(end, len(source_text))
    if start < 0 or start > limit:
        return []
    starts: list[int] = []
    cursor = start
    while True:
        found = source_text.find(quote, cursor, limit)
        if found < 0:
            break
        quote_end = found + len(quote)
        before_ok = (
            found == 0
            or source_text[found - 1] in _EVIDENCE_BOUNDARY_CHARS
        )
        after_ok = (
            quote_end == len(source_text)
            or source_text[quote_end] in _EVIDENCE_BOUNDARY_CHARS
        )
        if quote_end <= limit and before_ok and after_ok:
            starts.append(found)
        cursor = found + 1
    return starts


def _contextual_boundary_evidence_start(
    source_text: str,
    quote: str,
    *,
    source_unit_id: str,
    context_evidence: Sequence[Mapping[str, Any]],
) -> int | None:
    starts: set[int] = set()
    for anchor in context_evidence:
        if (
            str(anchor.get("source_unit_id") or "")
            != source_unit_id
        ):
            continue
        anchor_start = anchor.get("start_offset")
        anchor_end = anchor.get("end_offset")
        if (
            not isinstance(anchor_start, int)
            or isinstance(anchor_start, bool)
            or not isinstance(anchor_end, int)
            or isinstance(anchor_end, bool)
            or anchor_start < 0
            or anchor_end > len(source_text)
            or anchor_end <= anchor_start
        ):
            continue
        if (
            source_text[anchor_start:anchor_end]
            != str(anchor.get("quote") or "")
        ):
            continue
        starts.update(
            _boundary_evidence_starts(
                source_text,
                quote,
                start=anchor_start,
                end=anchor_end,
            )
        )
    return next(iter(starts)) if len(starts) == 1 else None


def _complete_evidence_quote(source_text: str, quote: str) -> str:
    if not quote or quote[-1] in TERMINAL_EVIDENCE_PUNCTUATION:
        return quote
    if source_text.count(quote) != 1:
        return quote
    end = source_text.index(quote) + len(quote)
    if (
        end < len(source_text)
        and source_text[end] in TERMINAL_EVIDENCE_PUNCTUATION
    ):
        return quote + source_text[end]
    return quote


def _strip_evidence_clause_item_prefix(
    source_text: str,
    quote: str,
) -> tuple[str, int]:
    match = _CLAUSE_ITEM_PREFIX_RE.match(quote)
    if match is None:
        return quote, 0
    stripped = quote[match.end() :]
    if not stripped or stripped not in source_text:
        return quote, 0
    return stripped, match.end()


def _structural_exception_quote(
    text: str,
) -> tuple[str, int, int] | None:
    for line_match in re.finditer(r"(?m)^[^\r\n]+", text):
        line = line_match.group(0)
        prefix = _CLAUSE_ITEM_PREFIX_RE.match(line)
        body_start = prefix.end() if prefix else 0
        body = line[body_start:].strip()
        if not body or len(body) > 120:
            continue
        if not _EXCEPTION_SUFFIX_RE.search(body):
            continue
        if _EXCEPTION_FORBIDDEN_CUES_RE.search(body):
            continue
        core = _EXCEPTION_SUFFIX_RE.sub("", body).strip()
        if len(core) < 2:
            continue
        start_in_line = line.find(body, body_start)
        if start_in_line < 0:
            continue
        start = line_match.start() + start_in_line
        return body, start, start + len(body)
    return None


@dataclass(frozen=True)
class ParsedCharter:
    source_revision_id: str
    title: str
    school_name: str
    school_id: str
    university_id: int
    application_year: int
    provinces: tuple[str, ...]
    categories: tuple[str, ...]
    batches: tuple[str, ...]
    text: str
    parse_structure: Mapping[str, Any] | None = None
    parse_structure_sha256: str = ""

    @property
    def document_id(self) -> str:
        return f"charter:{self.source_revision_id}"


@dataclass(frozen=True)
class EnrollmentPlanSnapshot:
    rows: tuple[Mapping[str, Any], ...]
    binding_deferred_reason: str = ""
    province_adapter: Any | None = None


@dataclass(frozen=True)
class CharterRuleExtractionPolicy:
    version: str
    extraction_skill: str = ""
    profile_fields: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    max_units_per_request: int = 12
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    )
    max_singleton_attempts: int = 2
    max_validation_feedback_retries: int = (
        RULE_EXTRACT_MAX_VALIDATION_FEEDBACK_RETRIES
    )
    max_split_depth: int = 8
    max_output_tokens: int = RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS
    truncation_retry_max_output_tokens: int = (
        RULE_EXTRACT_TRUNCATION_MAX_OUTPUT_TOKENS
    )
    model_attempt_headroom_ratio: float = 0.3
    model_attempt_min_headroom: int = 12
    max_model_attempts: int = 0
    batch_concurrency: int = 1
    transport_retry_backoff_seconds: float = 0.25
    transport_retry_jitter_ratio: float = 0.2
    prompt_key: str = SOURCE_UNIT_PROMPT_KEY
    prompt_version: str = SOURCE_UNIT_PROMPT_VERSION
    schema_key: str = SOURCE_UNIT_SCHEMA_KEY
    schema_version: str = SOURCE_UNIT_SCHEMA_VERSION
    unitization_version: str = UNITIZATION_VERSION
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION
    source_snapshot_sha256: str = ""
    feedback_context: str = ""
    prefilter_mode: str = PREFILTER_MODE_DISABLED
    prefilter_prompt_version: str = RULE_PREFILTER_PROMPT_VERSION
    prefilter_schema_version: str = RULE_PREFILTER_SCHEMA_VERSION
    prefilter_route_version: str = RULE_PREFILTER_ROUTE_VERSION
    prefilter_attestation_id: str = ""
    prefilter_max_units_per_request: int = 12
    prefilter_repack_enabled: bool = False


def _resolved_prefilter_batch_size(
    policy: CharterRuleExtractionPolicy,
) -> int:
    value = policy.prefilter_max_units_per_request
    if value < 1 or value > 64:
        raise ValueError(
            "RULE_PREFILTER_MAX_UNITS_PER_REQUEST_INVALID"
        )
    return value


@dataclass(frozen=True)
class RuleModelRequest:
    legacy_chunk_id: str
    school_name: str
    application_year: int
    section_path: str
    context_text: str
    source_text: str
    source_sha256: str
    profile_fields: Mapping[str, Mapping[str, Any]]
    candidate_plan_text: str
    extraction_skill: str


class RuleModelAdapter(Protocol):
    def extract(self, request: RuleModelRequest) -> Mapping[str, Any]:
        ...


@dataclass(frozen=True)
class RuleModelUnitInput:
    unit_id: str
    rule_group_id: str
    section_path: str
    unit_type: str
    text: str
    text_sha256: str
    context_text: str


@dataclass(frozen=True)
class RuleModelClauseContextMemberInput(ClauseContextMemberInput):
    pass


@dataclass(frozen=True)
class RuleModelClauseContextInput:
    context_id: str
    grouping_version: str
    grouping_basis: str
    section_path: str
    start: int
    end: int
    text: str
    text_sha256: str
    lead_unit_id: str
    members: tuple[RuleModelClauseContextMemberInput, ...]
    split_index: int | None = None
    split_count: int = 1
    fallback_reason: str = ""
    original_context_length: int = 0
    original_context_text_sha256: str = ""
    parent_member_ids: tuple[str, ...] = ()
    owned_member_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuleModelBatchRequest:
    request_id: str
    attempt_index: int
    source_snapshot_sha256: str
    school_name: str
    application_year: int
    units: tuple[RuleModelUnitInput, ...]
    profile_fields: Mapping[str, Mapping[str, Any]]
    candidate_plan_text: str
    extraction_skill: str
    prompt_key: str
    prompt_version: str
    schema_key: str
    schema_version: str
    feedback_context: str = ""
    validation_feedback: str = ""
    max_tokens: int = RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS
    clause_contexts: tuple[RuleModelClauseContextInput, ...] = ()


class SourceUnitRuleModelAdapter(Protocol):
    def extract_units(
        self,
        request: RuleModelBatchRequest,
    ) -> Mapping[str, Any]:
        ...


class ExtractionStopSignal(Protocol):
    def is_set(self) -> bool:
        ...


class RuleExtractionProgressReporter(Protocol):
    def record_call_started(
        self,
        *,
        batch_id: str,
    ) -> None:
        ...

    def record_call_finished(self, *, batch_id: str) -> None:
        ...

    def record_recovery(
        self,
        *,
        batch_id: str,
        failure_code: str,
        failure_message: str,
    ) -> None:
        ...


class RuleModelRecoverableError(Exception):
    code = "RULE_MODEL_RECOVERABLE_ERROR"


class RuleModelInfrastructureError(Exception):
    code = "RULE_MODEL_INFRASTRUCTURE_ERROR"


class RuleModelTransportError(RuleModelInfrastructureError):
    code = "RULE_MODEL_TRANSPORT_ERROR"


class RuleModelSchemaRejected(RuleModelRecoverableError):
    code = "RULE_MODEL_SCHEMA_REJECTED"

    def __init__(
        self,
        message: str = "",
        *,
        invalid_unit_ids: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.invalid_unit_ids = tuple(invalid_unit_ids)


class RuleModelTimeout(RuleModelTransportError):
    code = "RULE_MODEL_TIMEOUT"


class RuleModelUnavailable(RuleModelTransportError):
    code = "RULE_MODEL_UNAVAILABLE"


class RuleModelRateLimited(RuleModelTransportError):
    code = "RULE_MODEL_RATE_LIMITED"


class RuleModelOutputTruncated(RuleModelRecoverableError):
    code = "RULE_MODEL_OUTPUT_TRUNCATED"


class RuleModelOutputLimitUnavailable(RuleModelRecoverableError):
    code = "RULE_MODEL_OUTPUT_LIMIT_UNAVAILABLE"


class RuleModelOutputMalformed(RuleModelRecoverableError):
    code = "RULE_MODEL_OUTPUT_MALFORMED"


class RuleUnitSetMismatch(RuleModelRecoverableError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RuleEvidenceAmbiguous(RuleModelRecoverableError):
    code = "EVIDENCE_QUOTE_AMBIGUOUS"

    def __init__(
        self,
        message: str = "",
        *,
        unit_id: str = "",
        quote: str = "",
    ) -> None:
        super().__init__(message)
        self.unit_id = unit_id
        self.quote = quote


class RulePartialModelOutput(RuleModelRecoverableError):
    """Some units validated while other units in the same batch did not."""

    def __init__(
        self,
        *,
        outcomes: Sequence["RuleUnitOutcome"],
        candidates: Sequence[dict[str, Any]],
        failures: Sequence[tuple[str, str, str, int, int]],
    ) -> None:
        self.outcomes = tuple(outcomes)
        self.candidates = tuple(dict(item) for item in candidates)
        self.failures = tuple(failures)
        if not self.failures:
            raise ValueError("RULE_PARTIAL_OUTPUT_FAILURES_REQUIRED")
        first = self.failures[0]
        self.code = first[1] or "RULE_MODEL_OUTPUT_MALFORMED"
        super().__init__(first[2])


class RuleReextractionContextError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RuleUnitOutcome:
    unit_id: str
    disposition: str
    rules: tuple[dict[str, Any], ...]
    evidence: tuple[dict[str, Any], ...]
    review_note: str
    failure_code: str = ""
    failure_message: str = ""
    attempt_count: int = 0
    split_depth: int = 0
    advisories: tuple[dict[str, Any], ...] = ()
    global_health_prerequisites: tuple[dict[str, Any], ...] = ()
    disposition_source: str = ""
    normalization_events: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class CharterRuleExtractionFailure:
    code: str
    message: str
    cause: Exception | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class CharterRuleExtractionResult:
    source_revision_id: str
    extraction_version: str
    source_snapshot_sha256: str
    source_units: RuleSourceUnitSet
    hard_cue_inventory: HardCueInventory
    parsed_chunk_count: int
    candidates: tuple[dict[str, Any], ...]
    source_unit_count: int = 0
    unit_outcomes: tuple[RuleUnitOutcome, ...] = ()
    rule_templates: tuple[dict[str, Any], ...] = ()
    semantic_rules: tuple[dict[str, Any], ...] = ()
    failure: CharterRuleExtractionFailure | None = None
    interrupted: bool = False
    original_batch_count: int = 0
    prefilter_observations: tuple[dict[str, Any], ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.failure is None and not self.interrupted


@dataclass(frozen=True)
class CharterRuleExtractionExecutionContext:
    batch_id: str
    model_id: str
    rollout_policy_version: str = ""
    checkpoint_store: RuleExtractionCheckpointStore | None = None
    initial_batch_index_offset: int = 0
    stop_event: ExtractionStopSignal | None = None
    progress_reporter: RuleExtractionProgressReporter | None = None


@dataclass(frozen=True)
class _OriginalRuleUnitBatch:
    model_units: tuple[RuleSourceUnit, ...]
    units: tuple[RuleSourceUnit, ...]
    previous_context: str
    clause_contexts: tuple[RuleModelClauseContextInput, ...] = ()
    clause_context_fallbacks: tuple[Mapping[str, Any], ...] = ()
    initial_recovery_entries: tuple[Mapping[str, Any], ...] = ()


def _clause_context_model_input(
    context: ClauseContext,
    *,
    units_by_id: Mapping[str, RuleSourceUnit],
    open_ids: set[str],
) -> RuleModelClauseContextInput:
    members = []
    for member in context.members:
        unit = units_by_id.get(member.unit_id)
        if unit is None:
            raise ValueError(
                "CLAUSE_CONTEXT_SOURCE_UNIT_MISSING:"
                + member.unit_id
            )
        members.append(
            RuleModelClauseContextMemberInput(
                unit_id=member.unit_id,
                start=member.start,
                end=member.end,
                relative_start=member.relative_start,
                relative_end=member.relative_end,
                unit_type=member.unit_type,
                unit_role=member.unit_role,
                state=(
                    "OPEN"
                    if member.unit_id in open_ids
                    else "LOCKED"
                ),
                text=unit.text,
                text_sha256=unit.text_sha256,
            )
        )
    return RuleModelClauseContextInput(
        context_id=context.context_id,
        grouping_version=context.grouping_version,
        grouping_basis=context.grouping_basis,
        section_path=context.source_section,
        start=context.start,
        end=context.end,
        text=context.text,
        text_sha256=context.text_sha256,
        lead_unit_id=context.lead_unit_id,
        members=tuple(members),
    )


def _clause_context_segment_model_input(
    segment: ClauseContextSegment,
    *,
    units_by_id: Mapping[str, RuleSourceUnit],
    open_ids: set[str],
) -> RuleModelClauseContextInput:
    context = segment.context
    members = []
    for segment_member in segment.visible_members:
        member = segment_member.member
        unit = units_by_id.get(member.unit_id)
        if unit is None:
            raise ValueError(
                "CLAUSE_CONTEXT_SOURCE_UNIT_MISSING:"
                + member.unit_id
            )
        members.append(
            RuleModelClauseContextMemberInput(
                unit_id=member.unit_id,
                start=member.start,
                end=member.end,
                relative_start=segment_member.relative_start,
                relative_end=segment_member.relative_end,
                unit_type=member.unit_type,
                unit_role=member.unit_role,
                state=(
                    "OPEN"
                    if member.unit_id in open_ids
                    else "LOCKED"
                ),
                text=unit.text,
                text_sha256=unit.text_sha256,
            )
        )
    return RuleModelClauseContextInput(
        context_id=context.context_id,
        grouping_version=context.grouping_version,
        grouping_basis=context.grouping_basis,
        section_path=context.source_section,
        start=context.start,
        end=context.end,
        text=segment.text,
        text_sha256=segment.text_sha256,
        lead_unit_id=context.lead_unit_id,
        members=tuple(members),
        **clause_context_fallback_metadata(segment),
    )


def _clause_contexts_for_units(
    contexts: Sequence[RuleModelClauseContextInput],
    units: Sequence[RuleSourceUnit],
) -> tuple[RuleModelClauseContextInput, ...]:
    selected_ids = {unit.unit_id for unit in units}
    return tuple(
        context
        for context in contexts
        if any(
            member.unit_id in selected_ids
            for member in context.members
        )
    )


def _clause_context_evidence_units(
    contexts: Sequence[RuleModelClauseContextInput],
    requested_by_id: Mapping[str, RuleSourceUnit],
) -> dict[str, dict[str, RuleSourceUnit]]:
    if not contexts:
        return {}
    evidence_by_unit: dict[str, dict[str, RuleSourceUnit]] = {}
    for context in contexts:
        open_members: dict[str, RuleSourceUnit] = {}
        for member in context.members:
            if member.state != "OPEN":
                continue
            source_unit = requested_by_id.get(member.unit_id)
            if source_unit is None:
                source_unit = RuleSourceUnit(
                    unit_id=member.unit_id,
                    clause_group_id=context.context_id,
                    source_section=context.section_path,
                    start=member.start,
                    end=member.end,
                    text=member.text,
                    text_sha256=member.text_sha256,
                    unit_type=member.unit_type,
                    unit_role=member.unit_role,
                )
            open_members[member.unit_id] = source_unit
        for member in context.members:
            if member.unit_id in requested_by_id:
                evidence_by_unit[member.unit_id] = dict(open_members)
    return evidence_by_unit


def _clause_context_checkpoint_rows(
    contexts: Sequence[RuleModelClauseContextInput],
) -> tuple[dict[str, Any], ...]:
    rows = []
    for context in contexts:
        row = {
            "context_id": context.context_id,
            "grouping_version": context.grouping_version,
            "grouping_basis": context.grouping_basis,
            "section_path": context.section_path,
            "start": context.start,
            "end": context.end,
            "text_sha256": context.text_sha256,
            "lead_unit_id": context.lead_unit_id,
            "members": [
                {
                    "unit_id": member.unit_id,
                    "start": member.start,
                    "end": member.end,
                    "relative_start": member.relative_start,
                    "relative_end": member.relative_end,
                    "unit_type": member.unit_type,
                    "unit_role": member.unit_role,
                    "state": member.state,
                    "text_sha256": member.text_sha256,
                }
                for member in context.members
            ],
        }
        row.update(clause_context_fallback_metadata(context))
        rows.append(row)
    return tuple(rows)


class _ExtractionStopped(Exception):
    pass


class _SharedJobAttemptBudget:
    def __init__(self, *, attempts: int, limit: int) -> None:
        self._attempts = attempts
        self._limit = limit
        self._lock = threading.Lock()

    def reserve(self) -> int | None:
        with self._lock:
            if self._attempts >= self._limit:
                return None
            self._attempts += 1
            return self._attempts

    def refund(self) -> None:
        with self._lock:
            self._attempts = max(0, self._attempts - 1)

    def has_capacity(self) -> bool:
        with self._lock:
            return self._attempts < self._limit

    def ensure_limit(self, limit: int) -> tuple[int, int]:
        with self._lock:
            previous = self._limit
            self._limit = max(previous, int(limit))
            return previous, self._limit


@dataclass
class _OriginalBatchAttemptBudget:
    job_budget: _SharedJobAttemptBudget
    batch_limit: int
    unit_limit: int
    batch_attempts: int = 0
    transport_retries: int = 0
    unit_attempts: dict[str, int] = field(default_factory=dict)
    validation_feedback_attempts: dict[str, int] = field(
        default_factory=dict
    )
    truncation_retry_attempts: dict[str, int] = field(
        default_factory=dict
    )
    truncation_compression_attempts: dict[str, int] = field(
        default_factory=dict
    )
    deterministic_failure_attempts: dict[tuple[str, str, str], int] = field(
        default_factory=dict
    )
    recovery_path: list[dict[str, Any]] = field(default_factory=list)


def _deterministic_failure_fingerprint(
    exc: Exception,
    code: str,
) -> tuple[str, str] | None:
    if not isinstance(
        exc,
        (
            RuleEvidenceAmbiguous,
            RuleUnitSetMismatch,
        ),
    ):
        return None
    return (
        code or type(exc).__name__,
        str(exc),
    )


def _record_deterministic_failure_attempt(
    budget: _OriginalBatchAttemptBudget,
    units: tuple[RuleSourceUnit, ...],
    exc: Exception,
    code: str,
) -> None:
    if isinstance(exc, RulePartialModelOutput):
        allowed = {unit.unit_id for unit in units}
        for unit_id, failure_code, failure_message, _, _ in exc.failures:
            if unit_id not in allowed:
                continue
            key = (
                unit_id,
                failure_code or "RULE_MODEL_OUTPUT_MALFORMED",
                failure_message,
            )
            budget.deterministic_failure_attempts[key] = (
                budget.deterministic_failure_attempts.get(key, 0) + 1
            )
        return
    fingerprint = _deterministic_failure_fingerprint(exc, code)
    if fingerprint is None:
        return
    for unit in units:
        key = (unit.unit_id, *fingerprint)
        budget.deterministic_failure_attempts[key] = (
            budget.deterministic_failure_attempts.get(key, 0) + 1
        )


def _deterministic_failure_repeated_for_unit(
    budget: _OriginalBatchAttemptBudget,
    unit_id: str,
    exc: Exception,
    code: str,
) -> bool:
    fingerprint = _deterministic_failure_fingerprint(exc, code)
    if fingerprint is None:
        return False
    return (
        budget.deterministic_failure_attempts.get(
            (unit_id, *fingerprint),
            0,
        )
        >= 2
    )


def _validation_feedback_message(
    exc: Exception,
    *,
    unit_id: str = "",
    policy: CharterRuleExtractionPolicy | None = None,
    source_text: str = "",
) -> str:
    code = str(
        getattr(exc, "code", "") or "RULE_MODEL_OUTPUT_MALFORMED"
    )
    message = str(exc)
    if isinstance(exc, RulePartialModelOutput) and unit_id:
        for failure_unit_id, failure_code, failure_message, _, _ in (
            exc.failures
        ):
            if failure_unit_id == unit_id:
                code = failure_code or code
                message = failure_message
                break
    if code == "EVIDENCE_QUOTE_AMBIGUOUS":
        return (
            "上次输出的证据引用无法在来源单元中唯一定位。本次只允许把"
            "对应 evidence.quote 扩展为能唯一定位该事实的更长原文片段，"
            "优先包含相邻专业名称、括号说明或其他上下文；不得猜测、"
            "改写原文，也不得改变专业、作用范围、证据角色或规则事实。\n"
            f"错误代码：{code}\n"
            f"错误详情：{str(message)[:1200]}"
        )
    if "inherited scope" in str(message):
        path_match = re.search(
            r"\(([^()]*inherits_from)\)",
            str(message),
        )
        field_path = (
            path_match.group(1)
            if path_match is not None
            else "rules[].major_scope_items[].inherits_from"
        )
        source_excerpt = source_text.strip()[:800]
        spans = explicit_inherited_scope_reference_spans(source_text)
        feedback = (
            "上次输出未通过系统校验。本次只修正下列字段，不得改写原文"
            "事实、规则条件或专业范围：\n"
            f"字段路径：{field_path}\n"
            "当 relation=INHERITED 时，inherits_from 必须逐字复制当前"
            "来源单元中带显式承接词的原文片段，例如“同……”“上述”"
            "“前述”“前条”或“第1条”；不能只写被承接对象名称。\n"
            f"错误代码：{code}\n"
            f"错误详情：{str(message)[:1200]}"
        )
        if source_excerpt:
            feedback += f"\n当前来源单元原文：\n{source_excerpt}"
        if spans:
            feedback += (
                "\n可逐字填写："
                + json.dumps(
                    {"inherits_from": spans[0]},
                    ensure_ascii=False,
                )
            )
        else:
            feedback += (
                "\n当前来源单元未发现“同/上述/前述/前条/第1条”等"
                "显式承接片段；不得根据常识推断继承。请按原文改为"
                " DIRECT/EXCLUDED，或无法可靠表达时返回 UNSUPPORTED。"
            )
        feedback += "\n请重新返回该来源单元的完整结果，不要只返回局部补丁。"
        return feedback
    feedback = (
        "上次输出未通过系统校验。本次只修正字段结构、空白、重复项或"
        "取值格式；不得改写原文事实、证据引用、专业名称或继承关系，"
        "也不得放宽任何校验约束。\n"
        f"错误代码：{code}\n"
        f"错误详情：{str(message)[:1200]}"
    )
    if (
        policy is not None
        and "required_profile_fields" in str(message)
        and "issue=enum" in str(message)
        and policy.schema_key in CONTROLLED_REQUIREMENT_SCHEMA_KEYS
    ):
        allowed_fields = sorted(controlled_requirement_profile_fields())
        if allowed_fields:
            feedback += (
                "\n允许的 required_profile_fields 枚举值："
                + ", ".join(allowed_fields)
            )
    return feedback


def _truncation_feedback_message(exc: Exception) -> str:
    return (
        "上次输出因达到 token 长度上限被截断。本次请在完整返回所有必需字段"
        "的前提下精简说明文字；不得省略原文证据、专业范围、规则要求或提醒项。\n"
        f"错误详情：{str(exc)[:800]}"
    )


def _truncation_compression_feedback_message(exc: Exception) -> str:
    return (
        "上次模型端点拒绝了 16384 输出上限。本次请回到 8192 上限并精简"
        "说明文字，只保留完整、必需的规则字段；不得省略原文证据、专业范围、"
        "规则要求或提醒项，也不得改变原文事实。\n"
        f"错误详情：{str(exc)[:800]}"
    )


def _validation_feedback_retry_allowed(
    budget: _OriginalBatchAttemptBudget,
    unit_id: str,
    policy: CharterRuleExtractionPolicy,
) -> bool:
    return (
        policy.max_validation_feedback_retries > 0
        and budget.validation_feedback_attempts.get(unit_id, 0)
        < policy.max_validation_feedback_retries
        and budget.unit_attempts.get(unit_id, 0) < budget.unit_limit
        and budget.batch_attempts < budget.batch_limit
        and budget.job_budget.has_capacity()
    )


def _truncation_token_retry_allowed(
    budget: _OriginalBatchAttemptBudget,
    unit_id: str,
    policy: CharterRuleExtractionPolicy,
) -> bool:
    return (
        policy.truncation_retry_max_output_tokens
        > policy.max_output_tokens
        and budget.truncation_retry_attempts.get(unit_id, 0) < 1
        and budget.unit_attempts.get(unit_id, 0) < budget.unit_limit
        and budget.batch_attempts < budget.batch_limit
        and budget.job_budget.has_capacity()
    )


def _truncation_compression_retry_allowed(
    budget: _OriginalBatchAttemptBudget,
    unit_id: str,
    policy: CharterRuleExtractionPolicy,
) -> bool:
    return (
        budget.truncation_compression_attempts.get(unit_id, 0) < 1
        and budget.unit_attempts.get(unit_id, 0) < budget.unit_limit
        and budget.batch_attempts < budget.batch_limit
        and budget.job_budget.has_capacity()
    )


def _matched_schema_unit_ids(
    exc: Exception,
    units: tuple[RuleSourceUnit, ...],
) -> tuple[str, ...]:
    invalid: set[str] = set()
    if isinstance(exc, RuleModelSchemaRejected):
        invalid.update(exc.invalid_unit_ids)
    elif isinstance(exc, RuleEvidenceAmbiguous):
        if exc.unit_id:
            invalid.add(exc.unit_id)
        else:
            match = re.search(
                r"EVIDENCE_QUOTE_AMBIGUOUS:"
                r"(rsu_[0-9a-f]{24}):",
                str(exc),
            )
            if match is not None:
                invalid.add(match.group(1))
    else:
        return ()
    if not invalid:
        return ()
    return tuple(
        unit.unit_id
        for unit in units
        if unit.unit_id in invalid
    )


def _partial_model_output_units(
    units: tuple[RuleSourceUnit, ...],
    partial: RulePartialModelOutput,
) -> tuple[
    tuple[RuleSourceUnit, ...],
    tuple[RuleUnitOutcome, ...],
    tuple[RuleSourceUnit, ...],
]:
    outcomes_by_id = {
        outcome.unit_id: outcome
        for outcome in partial.outcomes
    }
    valid_units = tuple(
        unit for unit in units if unit.unit_id in outcomes_by_id
    )
    valid_outcomes = tuple(
        outcomes_by_id[unit.unit_id] for unit in valid_units
    )
    failed_units = tuple(
        unit for unit in units if unit.unit_id not in outcomes_by_id
    )
    return valid_units, valid_outcomes, failed_units


@dataclass(frozen=True)
class _OriginalBatchRun:
    batch_index: int
    outcomes: tuple[RuleUnitOutcome, ...] = ()
    candidates: tuple[dict[str, Any], ...] = ()
    interrupted: bool = False
    error: Exception | None = field(
        default=None,
        compare=False,
        repr=False,
    )


@dataclass(frozen=True)
class _ConcurrentUnitTask:
    batch_index: int
    units: tuple[RuleSourceUnit, ...]
    positions: tuple[int, ...]
    depth: int
    previous_context: str
    singleton_attempts: int = 0
    max_output_tokens: int = RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS
    validation_feedback: str = ""


@dataclass(frozen=True)
class _ConcurrentAttemptResult:
    task: _ConcurrentUnitTask
    kind: str
    outcomes: tuple[RuleUnitOutcome, ...] = ()
    candidates: tuple[dict[str, Any], ...] = ()
    error: Exception | None = field(
        default=None,
        compare=False,
        repr=False,
    )


@dataclass(frozen=True)
class CharterRuleExtractionRequest:
    charter: ParsedCharter
    plan: EnrollmentPlanSnapshot
    policy: CharterRuleExtractionPolicy
    rule_model: RuleModelAdapter | SourceUnitRuleModelAdapter
    prefilter_model: RulePrefilterModelAdapter | None = None
    source_units: RuleSourceUnitSet | None = None
    hard_cue_inventory: HardCueInventory | None = None
    unit_ids: tuple[str, ...] = ()
    frozen_clause_contexts: tuple[
        RuleModelClauseContextInput, ...
    ] = ()
    frozen_clause_context_candidates: tuple[
        Mapping[str, Any], ...
    ] = ()
    execution: CharterRuleExtractionExecutionContext | None = None
    shared_policy_catalog: tuple[
        SharedPolicyClauseCatalogItem, ...
    ] = ()


class CharterRuleExtraction(Protocol):
    def extract(
        self,
        request: CharterRuleExtractionRequest,
    ) -> CharterRuleExtractionResult:
        ...


@dataclass(frozen=True)
class SelectedCharterRuleExtraction:
    extraction_version: str
    extractor: CharterRuleExtraction


def resolve_extraction_version(
    requested_version: str | None,
) -> SelectedCharterRuleExtraction:
    version = str(requested_version or "").strip() or LEGACY_EXTRACTION_VERSION
    if version == LEGACY_EXTRACTION_VERSION:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=LegacyCharterRuleExtraction(),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V1,
            ),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION_V2:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V2,
            ),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION_V3:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V3,
            ),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION_V4:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V3,
                v1_admission_scope_policy_version=(
                    V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                ),
            ),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION_V5:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V3,
                v1_admission_scope_policy_version=(
                    V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                ),
                complete_clause_contexts=True,
                clause_context_grouping_version=(
                    CLAUSE_CONTEXT_GROUPING_VERSION_V2
                ),
            ),
        )
    if version == SOURCE_UNIT_EXTRACTION_VERSION_V6:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=SourceUnitCharterRuleExtraction(
                semantic_identity_version=SEMANTIC_RULES_VERSION_V3,
                v1_admission_scope_policy_version=(
                    V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                ),
                complete_clause_contexts=True,
                clause_context_grouping_version=(
                    CLAUSE_CONTEXT_GROUPING_VERSION_V3
                ),
            ),
        )
    raise ValueError(
        f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_VERSION:{version}"
    )


def charter_chunks(
    text: str,
    *,
    max_chars: int = 600,
) -> list[dict[str, str]]:
    previous_context = ""
    result = []
    for chunk in split_charter(
        text,
        DocMeta(),
        max_chunk_len=max_chars,
        min_chunk_len=min(300, max_chars),
    ):
        current_text = chunk.text.strip()
        if not current_text:
            continue
        section_path = chunk.section_path.strip()
        result.append(
            {
                "text": current_text,
                "section_path": section_path,
                "context_text": previous_context,
            }
        )
        previous_context = (
            f"{section_path}\n{current_text}".strip()
            if section_path
            else current_text
        )[:max_chars]
    return result


def extraction_chunks(
    charter: ParsedCharter,
    chunks: list[dict[str, str]],
) -> list[dict[str, Any]]:
    rows = []
    for index, chunk in enumerate(chunks):
        text = chunk["text"]
        rows.append(
            {
                "chunk_id": f"{charter.document_id}:c{index:04d}",
                "doc_id": charter.document_id,
                "source_revision_id": charter.source_revision_id,
                "section_path": chunk.get("section_path") or "",
                "text": text,
                "context_text": chunk.get("context_text") or "",
                "text_sha256": sha256_text(text),
                "title": charter.title,
                "issuer": charter.school_name,
                "school_id": charter.school_id,
                "university_id": charter.university_id,
                "province": (
                    charter.provinces[0]
                    if len(charter.provinces) == 1
                    else ""
                ),
                "batch": (
                    charter.batches[0]
                    if len(charter.batches) == 1
                    else ""
                ),
                "document_type": "charter",
                "application_year": charter.application_year,
            }
        )
    return rows


def source_snapshot_sha256(rows: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        for key in (
            "doc_id",
            "chunk_id",
            "text_sha256",
            "section_path",
            "context_text",
            "text",
        ):
            digest.update(str(row.get(key) or "").encode("utf-8"))
            digest.update(b"\0")
    return digest.hexdigest()


def _candidate_plan_text(rows: tuple[Mapping[str, Any], ...]) -> str:
    if not rows:
        return ""
    return "\n".join(
        [
            "省份|报考年|科类|批次|专业组|专业代码|专业名称|专业备注",
            *(
                "|".join(
                    (
                        str(row.get("province") or ""),
                        str(
                            row.get("year")
                            or row.get("application_year")
                            or ""
                        ),
                        str(row.get("category") or ""),
                        str(row.get("batch") or ""),
                        str(row.get("major_group") or ""),
                        str(row.get("major_code") or ""),
                        str(row.get("major_name") or ""),
                        str(row.get("major_note") or ""),
                    )
                )
                for row in rows
            ),
        ]
    )


def _relevant_plan_rows(
    units: tuple[RuleSourceUnit, ...],
    rows: tuple[Mapping[str, Any], ...],
) -> tuple[Mapping[str, Any], ...]:
    text = physical._normalized_name(
        "\n".join(unit.text for unit in units)
    )
    mentions: list[tuple[int, int, int]] = []
    for row_index, row in enumerate(rows):
        aliases = set(physical._plan_aliases(dict(row)))
        aliases.update(physical._contained_majors(dict(row)))
        for alias in aliases:
            for match in re.finditer(
                re.escape(alias)
                + r"(?=(?:专业|类|等|、|，|,|；|;|）|\)|$))",
                text,
            ):
                mentions.append(
                    (match.start(), match.end(), row_index)
                )
    selected: set[int] = set()
    for start, end, row_index in mentions:
        if any(
            other_start <= start
            and other_end >= end
            and other_end - other_start > end - start
            for other_start, other_end, _ in mentions
        ):
            continue
        selected.add(row_index)
    return tuple(rows[index] for index in sorted(selected))


def apply_explicit_major_scope(
    candidates: list[dict[str, Any]],
    *,
    source_text: str,
    plan_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not plan_rows:
        return candidates
    languages = ("英语", "日语", "俄语", "德语", "法语", "西班牙语")
    language_groups: list[tuple[set[str], set[str], str]] = []
    for sentence in re.split(r"[；。]", source_text):
        if "限招" not in sentence or "语种考生" not in sentence:
            continue
        match = re.search(r"(.+?)(?:专业)?限招(.+?)语种考生", sentence)
        if not match:
            continue
        names_text = re.sub(
            r"^\s*第[一二三四五六七八九十百]+条\s*",
            "",
            match.group(1),
        )
        names = {
            str(row.get("major_name") or "")
            for row in plan_rows
            if str(row.get("major_name") or "") in names_text
        }
        allowed = {language for language in languages if language in match.group(2)}
        if names and allowed:
            language_groups.append((names, allowed, sentence.strip()))

    for candidate in candidates:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        scope = rule.get("scope")
        if not isinstance(scope, dict):
            continue
        fields = rule.get("required_profile_fields")
        if not isinstance(fields, list):
            continue
        selected: list[dict[str, Any]] = []
        evidence_text = ""
        if any(
            str(field).startswith("single_subject_scores.")
            for field in fields
        ):
            subject = str(fields[0]).rsplit(".", 1)[-1]
            subject_terms = (
                ("外语", "日语", "俄语", "德语", "法语", "西班牙语")
                if subject == "外语"
                else (subject,)
            )
            score_sentences = [
                sentence
                for sentence in re.split(r"[；。]", source_text)
                if "中外合作办学" in sentence
                and any(term in sentence for term in subject_terms)
                and ("成绩" in sentence or "分数" in sentence)
            ]
            if score_sentences:
                evidence_text = score_sentences[0].strip()
                selected = [
                    row
                    for row in plan_rows
                    if "中外合作办学"
                    in str(row.get("major_note") or "")
                    and str(row.get("major_name") or "")
                    in evidence_text
                ]
        elif fields == ["foreign_language"]:
            allowed = _rule_allowed_languages(rule.get("expression"))
            for names, group_allowed, sentence in language_groups:
                if allowed == group_allowed:
                    evidence_text = sentence
                    selected.extend(
                        row
                        for row in plan_rows
                        if str(row.get("major_name") or "") in names
                    )
        codes = sorted(
            {
                str(row.get("major_code") or "").strip()
                for row in selected
                if str(row.get("major_code") or "").strip()
            },
            key=lambda code: (len(code), code),
        )
        if codes:
            scope["major_codes"] = codes
            scope.pop("major_code", None)
            scope.pop("major_group", None)
        elif selected == [] and (
            any(
                str(field).startswith("single_subject_scores.")
                for field in fields
            )
            or (
                fields == ["foreign_language"]
                and _rule_allowed_languages(rule.get("expression"))
            )
        ):
            candidate["compile_status"] = "NEEDS_REVIEW"
            candidate["compile_reason"] = (
                "EXPLICIT_RULE_MAJOR_PLAN_NOT_FOUND: "
                "原文专业名称无法映射到当前湖南招生计划"
            )
        if not evidence_text:
            evidence_text = _rule_support_sentence(source_text, rule)
        if evidence_text:
            rule["evidence_text"] = evidence_text.strip()
    return candidates


def _rule_allowed_languages(expression: Any) -> set[str]:
    if not isinstance(expression, dict):
        return set()
    if expression.get("field") == "foreign_language":
        if expression.get("op") == "NEQ" and isinstance(
            expression.get("value"),
            str,
        ):
            return {expression["value"]}
    child = expression.get("child")
    if expression.get("op") == "NOT" and isinstance(child, dict):
        if child.get("field") == "foreign_language" and child.get("op") == "IN":
            values = child.get("values")
            if isinstance(values, list):
                return {
                    value for value in values if isinstance(value, str)
                }
    return set()


def _allowed_languages_from_evidence(evidence_text: str) -> set[str]:
    allowed: set[str] = set()
    for match in re.finditer(
        r"(?:只招收|仅招收|限招收|只招|仅招|限招)"
        r"\s*([^。；，,\n]+?)\s*语种考生",
        evidence_text,
    ):
        allowed.update(
            value
            for value in re.split(r"[、/和及\s]+", match.group(1))
            if value
        )
    return allowed


def _compile_semantic_requirement(
    rule: dict[str, Any],
    profile_fields: Mapping[str, Mapping[str, Any]],
    evidence_text: str,
) -> None:
    if "expression" in rule:
        raise RuleModelOutputMalformed(
            "RULE_MODEL_OUTPUT_MALFORMED: "
            "model must not provide expression under requirement contract"
        )
    if "requirement" not in rule:
        raise RuleModelOutputMalformed(
            "RULE_MODEL_OUTPUT_MALFORMED: requirement is required"
        )
    requirement = normalize_integral_numbers(
        rule.get("requirement")
    )
    rule["requirement"] = requirement
    try:
        compiled = compile_admission_requirement(
            requirement,
            profile_fields,
        )
    except RequirementCompilationError as error:
        _mark_requirement_needs_review(rule, error.errors)
        return
    evidence_errors = validate_requirement_evidence(
        requirement,
        evidence_text,
    )
    if evidence_errors:
        _mark_requirement_needs_review(rule, evidence_errors)
        return
    declared_fields = rule.get("required_profile_fields")
    if (
        not isinstance(declared_fields, list)
        or any(not isinstance(field, str) for field in declared_fields)
    ):
        _mark_requirement_needs_review(
            rule,
            [
                "required_profile_fields must be an array of strings"
            ],
        )
        return
    # requirement 是受控语义事实，所需画像字段由确定性编译器推导。
    # 模型给出的字段清单只能作为输入声明，不能覆盖或阻断编译结果。
    rule["required_profile_fields"] = list(compiled.required_fields)
    rule["expression"] = compiled.expression
    rule["semantic_compilation"] = compiled.semantic_compilation
    rule["requirement_compilation"] = {
        "status": "COMPILED",
        "errors": [],
    }


def _mark_requirement_needs_review(
    rule: dict[str, Any],
    errors: tuple[str, ...] | list[str],
) -> None:
    normalized_errors = [
        str(error) for error in errors if str(error).strip()
    ]
    rule["requirement_compilation"] = {
        "status": "NEEDS_REVIEW",
        "errors": normalized_errors,
    }
    rule["_requirement_compile_error"] = (
        "ADMISSION_REQUIREMENT_INVALID: "
        + "; ".join(normalized_errors)
    )[:2000]


def _uses_semantic_requirement_contract(
    policy: CharterRuleExtractionPolicy,
) -> bool:
    return (
        policy.schema_key in SOURCE_UNIT_SEMANTIC_SCHEMA_KEYS
        and policy.prompt_version
        in SOURCE_UNIT_SEMANTIC_PROMPT_VERSIONS
    )


def _compile_controlled_rule_expression(
    rule: dict[str, Any],
    evidence: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> None:
    fields = rule.get("required_profile_fields")
    evidence_text = "\n".join(
        str(item.get("quote") or "")
        for item in evidence
        if isinstance(item, Mapping)
    )
    if (
        isinstance(fields, list)
        and len(fields) == 1
        and fields[0].startswith("single_subject_scores.")
    ):
        field = fields[0]
        subject = field.rsplit(".", 1)[-1]
        comparison = re.search(
            rf"{re.escape(subject)}"
            r"(?:成绩|分数)?\s*"
            r"(不低于|不少于|达到|不高于|不超过|不得高于|"
            r"高于|超过|低于|不足)\s*"
            r"(\d+)\s*分",
            evidence_text,
        )
        if comparison is None:
            return
        operator = comparison.group(1)
        threshold = int(comparison.group(2))
        if operator in {"不低于", "不少于", "达到"}:
            expression = {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": field,
                    "value": threshold,
                },
            }
        elif operator in {"不高于", "不超过", "不得高于"}:
            expression = {
                "op": "NOT",
                "child": {
                    "op": "LTE",
                    "field": field,
                    "value": threshold,
                },
            }
        elif operator in {"高于", "超过"}:
            expression = {
                "op": "LTE",
                "field": field,
                "value": threshold,
            }
        else:
            expression = {
                "op": "GTE",
                "field": field,
                "value": threshold,
            }
        rule["expression"] = expression
        rule["semantic_compilation"] = {
            "version": "controlled-rule-families-v1",
            "family": "SINGLE_SUBJECT_SCORE",
            "direction": "REJECT_OUTSIDE_BOUNDARY",
        }
        return
    if fields == ["gender"]:
        gender = re.search(
            r"(?:只招|仅招|限招)(?:男性|男生|女生|女性)",
            evidence_text,
        )
        if gender is None:
            return
        value = (
            "FEMALE"
            if re.search(r"(?:只招|仅招|限招)(?:女生|女性)", evidence_text)
            else "MALE"
        )
        rule["expression"] = {
            "op": "NEQ",
            "field": "gender",
            "value": value,
        }
        rule["semantic_compilation"] = {
            "version": "controlled-rule-families-v1",
            "family": "GENDER",
            "direction": "REJECT_NOT_ALLOWED",
        }
        return
    if fields == ["graduate_status"]:
        if re.search(
            r"(?:只招|仅招|限招)\s*应届(?:毕业生|生)?",
            evidence_text,
        ):
            value = "FRESH"
        elif re.search(
            r"(?:只招|仅招|限招)\s*往届(?:毕业生|生)?",
            evidence_text,
        ):
            value = "PREVIOUS"
        else:
            return
        rule["expression"] = {
            "op": "NEQ",
            "field": "graduate_status",
            "value": value,
        }
        rule["semantic_compilation"] = {
            "version": "controlled-rule-families-v1",
            "family": "GRADUATE_STATUS",
            "direction": "REJECT_NOT_ALLOWED",
        }
        return
    if fields != ["foreign_language"]:
        return
    allowed = _allowed_languages_from_evidence(evidence_text)
    if not allowed:
        return
    ordered = sorted(allowed)
    if len(ordered) == 1:
        expression = {
            "op": "NEQ",
            "field": "foreign_language",
            "value": ordered[0],
        }
    else:
        expression = {
            "op": "NOT",
            "child": {
                "op": "IN",
                "field": "foreign_language",
                "values": ordered,
            },
        }
    rule["expression"] = expression
    rule["semantic_compilation"] = {
        "version": "controlled-rule-families-v1",
        "family": "FOREIGN_LANGUAGE",
        "direction": "REJECT_NOT_ALLOWED",
    }


def _rule_support_sentence(source_text: str, rule: dict[str, Any]) -> str:
    field = ""
    expression = rule.get("expression")
    if isinstance(expression, dict):
        field = str(expression.get("field") or "")
        if expression.get("op") == "NOT" and isinstance(
            expression.get("child"),
            dict,
        ):
            field = str(expression["child"].get("field") or field)
    if field.startswith("single_subject_scores."):
        subject = field.rsplit(".", 1)[-1]
        subject_terms = (
            ("外语", "日语", "俄语", "德语", "法语", "西班牙语")
            if subject == "外语"
            else (subject,)
        )
        for sentence in re.split(r"[；。]", source_text):
            if (
                ("成绩" in sentence or "分" in sentence)
                and any(term in sentence for term in subject_terms)
            ):
                return sentence
    if field == "foreign_language":
        for sentence in re.split(r"[；。]", source_text):
            if "语种" in sentence and "限招" in sentence:
                return sentence
    expression_values = _expression_string_values(expression)
    for sentence in re.split(r"[；。]", source_text):
        if any(value in sentence for value in expression_values):
            return sentence
    return ""


def _expression_string_values(expression: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(expression, str):
        return result
    if isinstance(expression, list):
        for item in expression:
            result.update(_expression_string_values(item))
        return result
    if not isinstance(expression, dict):
        return result
    value = expression.get("value")
    if isinstance(value, str):
        result.add(value)
    values = expression.get("values")
    if isinstance(values, list):
        result.update(item for item in values if isinstance(item, str))
    child = expression.get("child")
    if child is not None:
        result.update(_expression_string_values(child))
    return result


def prefer_deterministic_physical_candidates(
    rows: list[dict[str, Any]],
    deterministic: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    deterministic_keys = set()
    deterministic_expressions = set()
    for candidate in deterministic:
        if (
            candidate.get("compile_status", "PENDING")
            not in {"PENDING", "VALID"}
            or candidate.get("requires_manual_review")
        ):
            continue
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        expression = rule.get("expression")
        if isinstance(expression, Mapping):
            deterministic_expressions.add(
                json.dumps(
                    expression,
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        deterministic_keys.add(_legacy_rule_semantic_key(candidate))
    kept = []
    for candidate in rows:
        if _legacy_rule_semantic_key(candidate) in deterministic_keys:
            continue
        rule = candidate.get("normalized_rule")
        if isinstance(rule, Mapping):
            expression = rule.get("expression")
            scope = rule.get("scope")
            if (
                isinstance(expression, Mapping)
                and json.dumps(
                    expression,
                    ensure_ascii=False,
                    sort_keys=True,
                )
                in deterministic_expressions
                and (
                    not isinstance(scope, Mapping)
                    or not scope.get("major_codes")
                )
            ):
                continue
        kept.append(candidate)
    kept.extend(deterministic)
    return kept


def _rule_has_subject_match(rule: Any) -> bool:
    if not isinstance(rule, Mapping):
        return False

    def contains(expression: Any) -> bool:
        if not isinstance(expression, Mapping):
            return False
        if expression.get("op") == "SUBJECT_MATCH":
            return True
        return any(
            contains(expression.get(key))
            for key in ("child", "left", "right")
        )

    return contains(rule.get("expression"))


_SPECIAL_ADMISSION_TYPE = re.compile(
    r"国家专项计划|地方专项计划|高校专项计划|"
    r"公费定向(?:培养|师范生)|(?:省属|地方)?公费师范生|"
    r"优师计划|教师专项计划|"
    r"高水平运动(?:员|队)|"
    r"运动训练|足球运动|保送录取优秀运动员|港澳台考生|台湾学测|"
    r"定向就业(?:生)?|内地新疆高中班|内地西藏班|"
    r"少数民族预科(?:班|生)?"
)
_SPECIAL_ADMISSION_REFERRAL = re.compile(
    r"(?:(?:相关事宜|招生事宜|有关事项).{0,120}"
    r"(?:以|按|参照).{0,120}(?:为准|执行|规定))|"
    r"(?:(?:按|依照).{0,120}(?:有关规定|规定|办法).{0,60}(?:执行|录取))"
)


def _out_of_v1_scope_reason(
    text: str,
    hard_cue_kinds: tuple[str, ...] = (),
) -> str:
    if re.search(
        r"(?<!设计)艺术[^。；]{0,30}专业[^。；]{0,120}"
        r"(?:联考|统考|校考|术科成绩|专业成绩|艺术类投档成绩)",
        text,
    ):
        return (
            "艺术类特殊类型招生不在 V1 普通本科招生范围内，"
            "不形成资格规则。"
        )
    if re.search(
        r"体育类专业.{0,80}"
        r"(?:联考|统考|术科成绩|专业成绩|体育类投档成绩)",
        text,
    ):
        return (
            "体育类特殊类型招生不在 V1 普通本科招生范围内，"
            "不形成资格规则。"
        )
    if re.search(
        r"高水平运动(?:员|队).{0,160}"
        r"(?:全国统测|统一测试|体育专业统测|"
        r"阳光高考平台|招生简章|招生政策|录取至)",
        text,
    ):
        return (
            "高水平运动队/高水平运动员特殊类型招生不在 V1 普通本科"
            "招生范围内，"
            "不形成资格规则。"
        )
    if re.search(
        r"(?:公费定向(?:培养|师范生)|(?:中小学)?教师专项计划)"
        r".{0,180}"
        r"(?:专项计划|单独院校专业组|招生录取至|定向服务|任教不少于)",
        text,
    ):
        return (
            "公费定向教师专项计划属于 V1 普通本科范围外的特殊类型招生，"
            "不形成资格规则。"
        )
    if re.search(
        r"(?:省属|地方)?公费师范生|优师计划",
        text,
    ) and re.search(
        r"(?:只|仅)(?:招收|招|录取)|单独院校专业组|"
        r"定向就业|定向服务|任教不少于|签订协议",
        text,
    ):
        return (
            "公费师范生、优师计划属于 V1 普通本科范围外的特殊类型招生，"
            "不形成资格规则。"
        )
    special_types = set(_SPECIAL_ADMISSION_TYPE.findall(text))
    if (
        len(special_types) >= 2
        and _SPECIAL_ADMISSION_REFERRAL.search(text)
        and (
            not hard_cue_kinds
            or set(hard_cue_kinds) == {"SPECIAL_PLAN"}
        )
    ):
        return (
            "该条款仅转引国家专项、地方专项、公费定向师范生、"
            "运动训练、港澳台等特殊类型招生文件，不属于 V1 "
            "普通本科批规则范围，不形成资格规则。"
        )
    return ""


_APPLICATION_PREFERENCE_ONLY = re.compile(
    r"(?:仅|只)(?:招收|录取)[^。；]{0,40}"
    r"(?:填报|报考)[^。；]{0,20}专业(?:志愿)?(?:的考生)?"
)


def _deterministic_not_relevant_reason(text: str) -> str:
    if _APPLICATION_PREFERENCE_ONLY.search(text):
        return (
            "该条款仅约束填报该专业志愿的申请行为，不形成可由考生画像"
            "判断的资格规则。"
        )
    return ""


_LENS_DEGREE_SOFT_ADVISORY = re.compile(
    r"(?P<condition>"
    r"(?:任何一眼矫正[^。；]{0,30}?)?"
    r"镜片度数(?:大于|超过|不低于)\s*\d+\s*度"
    r")"
    r"(?:的)?[，,]?\s*(?:不宜就读|不宜报考|慎重报考)"
    r"(?P<majors>[^。；]+)"
)


def _lens_degree_advisory_raw(
    unit: RuleSourceUnit,
) -> dict[str, Any] | None:
    if re.search(
        r"不招|不予录取|不得录取|不得报考|不能录取|限报|限招|仅招|只招",
        unit.text,
    ):
        return None
    match = _LENS_DEGREE_SOFT_ADVISORY.search(unit.text)
    if match is None:
        return None
    scope_text = re.sub(
        r"(?:等)?专业$",
        "",
        re.sub(r"[。；;]+$", "", match.group("majors").strip()),
    )
    major_names = list(dict.fromkeys(
        name
        for name in (
            re.sub(r"(?:等)?专业$", "", item.strip()).strip()
            for item in re.split(r"[、，,]", scope_text)
        )
        if name
    ))
    if not major_names:
        return None
    return {
        "kind": "HEALTH",
        "condition_text": match.group("condition"),
        "scope_basis": "NAMED_MAJORS",
        "major_names": major_names,
        "audience_field": None,
        "audience_values": [],
        "evidence": [
            {
                "source_unit_id": unit.unit_id,
                "quote": unit.text,
                "role": "CONDITION",
            },
            {
                "source_unit_id": unit.unit_id,
                "quote": unit.text,
                "role": "MAJOR_SCOPE",
            },
        ],
    }


_ADVISORY_SCOPE_INHERITANCE = re.compile(
    r"除[^。；;]{0,80}(?:列出)?专业外"
)

_ALL_MAJOR_ADVISORY_SCOPE = re.compile(
    r"所有专业|全校专业|全部专业|不限专业|"
    r"学校(?:公共)?外语(?:必修)?课?|"
    r"学校[^，。；]{0,24}(?:公共)?(?:基础)?外语|"
    r"全校(?:公共)?(?:基础)?外语|"
    r"新生入学后|全体(?:新生|学生)|全部(?:新生|学生)"
)
_ALL_MAJOR_ADVISORY_SCOPE_V5 = re.compile(
    _ALL_MAJOR_ADVISORY_SCOPE.pattern
    + r"|"
    r"(?:我校|学校|全校)?(?:各|每|所有|全部)类?专业(?:（类）|\(类\))?|"
    r"(?:我校|本校|学校)(?:公共)?(?:基础|大学)?外语(?:必修)?课?|"
    r"(?:我校|本校|学校)[^，。；]{0,24}(?:公共|基础|大学)?外语|"
    r"(?:新生|考生)?入学后"
)

_LANGUAGE_ADVISORY = re.compile(
    r"外语语种|公共(?:基础)?外语|修读的外语|外语仅限|"
    r"英语授课|英文教材|英语或法语|全英文|双语教学"
)

_UNSCOPED_HEALTH_ENFORCEMENT = re.compile(
    r"原则上不予录取.{0,40}健康状况不符合.{0,40}专业(?:录取)?要求"
)

_POLICY_REFERENCE_MENTION = re.compile(
    r"《[^》]{0,100}(?:指导意见|通知|规定|办法)[^》]{0,100}》"
    r"|[^，。；\s]{0,20}〔\d{4}〕\d+号"
)
_EXPLICIT_ALL_MAJOR_SCOPE_RE = re.compile(
    r"(?:所有|全部)(?:当年)?(?:招生)?专业"
)
_ADVISORY_BROAD_MAJOR_AFTER_RE = re.compile(
    r"(?:慎报|谨慎报考|慎重报考|不宜就读|不宜报考)"
    r"(?P<scope>[^，。；;]{1,50}?(?:类专业|类))"
)
_COLOR_VISION_VALUE_SOURCE_MARKERS = {
    "COLOR_WEAK": ("色弱", "轻度色觉异常"),
    "COLOR_BLIND": ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
}
PHYSICAL_COLOR_REQUIREMENT_NORMALIZATION_EVENT = (
    "PHYSICAL_COLOR_REQUIREMENT_NORMALIZED"
)
EXPLICIT_ALL_MAJORS_COMPLEMENT_NORMALIZATION_EVENT = (
    "EXPLICIT_ALL_MAJORS_COMPLEMENT_NORMALIZED"
)


def _explicit_all_major_scope_evidence(text: str) -> bool:
    normalized = physical._normalized_name(text)
    return bool(_EXPLICIT_ALL_MAJOR_SCOPE_RE.search(normalized)) or bool(
        physical.explicit_all_major_complement_groups(text)
    )


def _complement_scope_evidence(
    evidence: Sequence[Mapping[str, Any]],
) -> tuple[tuple[str, ...], list[dict[str, Any]]]:
    groups: list[tuple[str, ...]] = []
    scope_evidence: list[dict[str, Any]] = []
    seen_evidence: set[tuple[str, str, str]] = set()
    for item in evidence:
        quote = str(item.get("quote") or "")
        found = physical.explicit_all_major_complement_groups(quote)
        if not found:
            continue
        for group in found:
            if group not in groups:
                groups.append(group)
        scoped = {
            **dict(item),
            "role": "MAJOR_SCOPE",
        }
        identity = (
            str(scoped.get("source_unit_id") or ""),
            str(scoped.get("quote") or ""),
            str(scoped.get("role") or ""),
        )
        if identity in seen_evidence:
            continue
        seen_evidence.add(identity)
        scope_evidence.append(scoped)
    if len(groups) != 1 or not scope_evidence:
        return (), []
    return groups[0], scope_evidence


def _normalized_explicit_all_major_scope(
    *,
    scope_basis: str,
    major_names: list[str],
    scope_items: tuple[dict[str, Any], ...],
    evidence: tuple[dict[str, Any], ...],
    normalization_events: list[dict[str, Any]],
) -> tuple[str, list[str], tuple[dict[str, Any], ...]]:
    all_major_items = [
        item
        for item in scope_items
        if item.get("relation") == "ALL_MAJORS"
    ]
    excluded_items = [
        item
        for item in scope_items
        if item.get("relation") == "EXCLUDED"
    ]
    if scope_basis == "ALL_MAJORS_EXPLICIT":
        if (
            len(all_major_items) == 1
            and len(all_major_items) + len(excluded_items)
            == len(scope_items)
        ):
            ordered = (
                *all_major_items,
                *excluded_items,
            )
            if major_names:
                normalization_events.append(
                    {
                        "kind": (
                            EXPLICIT_ALL_MAJORS_COMPLEMENT_NORMALIZATION_EVENT
                        ),
                        "action": "CLEAR_MAJOR_NAMES",
                        "original_major_names": list(major_names),
                    }
                )
            return scope_basis, [], ordered
        return scope_basis, major_names, scope_items
    if (
        scope_basis not in {
            "NAMED_MAJORS",
            "MAJOR_GROUP",
            "UNKNOWN",
        }
        or not excluded_items
        or len(excluded_items) != len(scope_items)
    ):
        return scope_basis, major_names, scope_items
    source_exclusions, all_major_evidence = (
        _complement_scope_evidence(evidence)
    )
    if not source_exclusions or not all_major_evidence:
        return scope_basis, major_names, scope_items
    model_exclusions = {
        physical._normalized_name(str(item.get("source_name") or ""))
        for item in excluded_items
    }
    expected_exclusions = {
        physical._normalized_name(name)
        for name in source_exclusions
    }
    if model_exclusions != expected_exclusions:
        return scope_basis, major_names, scope_items
    all_major_item = {
        "relation": "ALL_MAJORS",
        "source_name": "所有专业",
        "proposer": "DETERMINISTIC",
        "evidence": all_major_evidence,
    }
    normalization_events.append(
        {
            "kind": (
                EXPLICIT_ALL_MAJORS_COMPLEMENT_NORMALIZATION_EVENT
            ),
            "action": "INFER_ALL_MAJORS_WITH_EXCLUSIONS",
            "original_scope_basis": scope_basis,
            "original_major_names": list(major_names),
            "excluded_major_names": list(source_exclusions),
        }
    )
    return (
        "ALL_MAJORS_EXPLICIT",
        [],
        (all_major_item, *excluded_items),
    )


def _normalize_advisory_broad_major_scope(
    *,
    condition_text: str,
    scope_basis: str,
    major_names: list[str],
    evidence: Sequence[Mapping[str, Any]],
    normalization_events: list[dict[str, Any]] | None,
) -> tuple[str, list[str]]:
    if scope_basis != "POLICY_SCOPED" or major_names:
        return scope_basis, major_names
    match = _ADVISORY_BROAD_MAJOR_AFTER_RE.search(condition_text)
    if match is None:
        return scope_basis, major_names
    scope_name = match.group("scope").strip()
    evidence_text = "\n".join(
        str(item.get("quote") or "")
        for item in evidence
        if isinstance(item, Mapping)
    )
    combined_text = f"{condition_text}\n{evidence_text}".strip()
    if (
        not scope_name
        or scope_name not in evidence_text
        or _POLICY_REFERENCE_MENTION.search(combined_text)
    ):
        return scope_basis, major_names
    if normalization_events is not None:
        normalization_events.append(
            {
                "kind": "BROAD_MAJOR_ADVISORY_SCOPE_NORMALIZED",
                "action": "POLICY_SCOPED_TO_NAMED_BROAD_CATEGORY",
                "scope_name": scope_name,
            }
        )
    return "NAMED_MAJORS", [scope_name]


def _flatten_color_forbidden_requirement(
    requirement: Any,
) -> dict[str, list[str]] | None:
    if not isinstance(requirement, Mapping):
        return None
    allowed_fields = {
        "physical_exam.color_vision",
        "physical_exam.color_discrimination",
    }
    result: dict[str, list[str]] = {}

    def visit(node: Any) -> bool:
        if not isinstance(node, Mapping):
            return False
        kind = str(node.get("kind") or "")
        if kind == "ANY":
            children = node.get("requirements")
            if not isinstance(children, list) or not children:
                return False
            return all(visit(child) for child in children)
        if kind != "FORBIDDEN_VALUES":
            return False
        field = str(node.get("field") or "")
        values = node.get("values")
        if (
            field not in allowed_fields
            or not isinstance(values, list)
            or not values
            or any(not isinstance(value, str) for value in values)
        ):
            return False
        bucket = result.setdefault(field, [])
        for value in values:
            if value not in bucket:
                bucket.append(value)
        return True

    return result if visit(requirement) else None


def _normalized_color_requirement_rules(
    *,
    rule: dict[str, Any],
    unit: RuleSourceUnit,
    normalization_events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if str(rule.get("rule_type") or "") != "PHYSICAL_RESTRICTION":
        return [rule]
    leaves = _flatten_color_forbidden_requirement(
        rule.get("requirement")
    )
    if not leaves:
        return [rule]
    if not FIELD_SOURCE_PATTERNS["physical_exam.color_vision"].search(
        unit.text
    ):
        return [rule]
    supports_discrimination = bool(
        FIELD_SOURCE_PATTERNS[
            "physical_exam.color_discrimination"
        ].search(unit.text)
    )
    remaining_fields: dict[str, list[str]] = {}
    removed_fields: list[str] = []
    removed_values: list[str] = []
    for field, values in leaves.items():
        if field == "physical_exam.color_discrimination":
            if supports_discrimination:
                remaining_fields[field] = list(values)
            else:
                removed_fields.append(field)
            continue
        if field == "physical_exam.color_vision":
            kept = [
                value
                for value in values
                if any(
                    marker in unit.text
                    for marker in _COLOR_VISION_VALUE_SOURCE_MARKERS.get(
                        value,
                        (),
                    )
                )
            ]
            removed_values.extend(
                value for value in values if value not in kept
            )
            if kept:
                remaining_fields[field] = kept
    if set(remaining_fields) != {"physical_exam.color_vision"}:
        return [rule]
    values = remaining_fields["physical_exam.color_vision"]
    if (
        not values
        or any(
            value not in {"COLOR_WEAK", "COLOR_BLIND"}
            for value in values
        )
    ):
        return [rule]
    ordered_values = [
        value
        for value in ("COLOR_WEAK", "COLOR_BLIND")
        if value in values
    ]
    original_requirement = rule.get("requirement")
    changed = bool(
        removed_fields
        or removed_values
        or len(ordered_values) > 1
        or not (
            isinstance(original_requirement, Mapping)
            and original_requirement.get("kind") == "FORBIDDEN_VALUES"
        )
    )
    if not changed:
        return [rule]
    rules: list[dict[str, Any]] = []
    base_rule_key = str(rule.get("rule_key") or "").strip()
    if not base_rule_key:
        base_rule_key = "physical_color_restriction"
    for value in ordered_values:
        normalized = deepcopy(rule)
        normalized["requirement"] = {
            "kind": "FORBIDDEN_VALUES",
            "field": "physical_exam.color_vision",
            "values": [value],
        }
        normalized["required_profile_fields"] = [
            "physical_exam.color_vision"
        ]
        if len(ordered_values) > 1:
            suffix = (
                "_color_weak"
                if value == "COLOR_WEAK"
                else "_color_blind"
            )
            normalized["rule_key"] = (
                base_rule_key[: 128 - len(suffix)] + suffix
            )
        normalized["reason_code"] = (
            "COLOR_WEAK_RESTRICTED_MAJOR"
            if value == "COLOR_WEAK"
            else "COLOR_BLIND_RESTRICTED_MAJOR"
        )
        rules.append(normalized)
    normalization_events.append(
        {
            "kind": PHYSICAL_COLOR_REQUIREMENT_NORMALIZATION_EVENT,
            "source_unit_id": unit.unit_id,
            "original_rule_key": str(rule.get("rule_key") or ""),
            "removed_fields": removed_fields,
            "removed_values": removed_values,
            "split_values": ordered_values,
            "result_rule_keys": [
                str(item.get("rule_key") or "")
                for item in rules
            ],
        }
    )
    return rules


def _advisory_key(unit_id: str, advisory: Mapping[str, Any]) -> str:
    identity = "|".join(
        (
            unit_id,
            str(advisory.get("kind") or ""),
            str(advisory.get("condition_text") or ""),
            str(advisory.get("scope_basis") or ""),
            ",".join(advisory.get("major_names") or ()),
            str(advisory.get("audience_field") or ""),
            ",".join(advisory.get("audience_values") or ()),
        )
    )
    return "advisory_" + sha256_text(identity)[:24]


def _advisory_major_scope_evidence_from_source(
    unit: RuleSourceUnit,
    major_names: Sequence[str],
) -> dict[str, Any] | None:
    """Locate the shortest exact source span covering all verified majors."""
    required = list(dict.fromkeys(
        str(name).strip()
        for name in major_names
        if str(name).strip()
    ))
    if not required:
        return None
    occurrences: list[tuple[int, int, str]] = []
    for name in required:
        start = 0
        found = False
        while True:
            index = unit.text.find(name, start)
            if index < 0:
                break
            occurrences.append((index, index + len(name), name))
            found = True
            start = index + 1
        if not found:
            return None

    occurrences.sort(key=lambda item: (item[0], item[1], item[2]))
    counts: dict[str, int] = {}
    covered = 0
    left = 0
    best: tuple[int, int, int] | None = None
    for right, (_, _, name) in enumerate(occurrences):
        counts[name] = counts.get(name, 0) + 1
        if counts[name] == 1:
            covered += 1
        while covered == len(required):
            window = occurrences[left:right + 1]
            start = min(item[0] for item in window)
            end = max(item[1] for item in window)
            candidate = (end - start, start, end)
            if best is None or candidate < best:
                best = candidate
            left_name = occurrences[left][2]
            counts[left_name] -= 1
            if counts[left_name] == 0:
                covered -= 1
            left += 1

    if best is None:
        return None
    _, start, end = best
    quote = unit.text[start:end]
    return {
        "source_unit_id": unit.unit_id,
        "quote": quote,
        "role": "MAJOR_SCOPE",
        "start_offset": start,
        "end_offset": end,
        "quote_sha256": sha256_text(quote),
        "source_unit_sha256": unit.text_sha256,
    }


def _all_major_advisory_scope_evidence_from_source(
    unit: RuleSourceUnit,
    pattern: re.Pattern[str],
) -> dict[str, Any] | None:
    """Locate an explicit school-wide scope phrase in the source unit."""
    match = pattern.search(unit.text)
    if match is None:
        return None
    start, end = match.span()
    quote = unit.text[start:end]
    return {
        "source_unit_id": unit.unit_id,
        "quote": quote,
        "role": "MAJOR_SCOPE",
        "start_offset": start,
        "end_offset": end,
        "quote_sha256": sha256_text(quote),
        "source_unit_sha256": unit.text_sha256,
    }


def _structural_clause_context_lead_in_unit_ids(
    units: Sequence[RuleSourceUnit],
) -> frozenset[str]:
    """Identify trailing-colon lead-ins whose siblings are all numbered items."""
    grouped: dict[str, list[RuleSourceUnit]] = {}
    for unit in units:
        grouped.setdefault(unit.clause_group_id, []).append(unit)
    lead_in_ids: set[str] = set()
    for group in grouped.values():
        if len(group) < 2:
            continue
        ordered = sorted(
            group,
            key=lambda unit: (unit.start, unit.end, unit.unit_id),
        )
        lead_in = ordered[0]
        if not _CLAUSE_LEAD_IN_SUFFIX_RE.search(lead_in.text):
            continue
        if not all(
            _CLAUSE_ITEM_PREFIX_RE.match(unit.text)
            for unit in ordered[1:]
        ):
            continue
        lead_in_ids.add(lead_in.unit_id)
    return frozenset(lead_in_ids)


def _previous_unit_context(
    units: Sequence[RuleSourceUnit],
    unit_id: str,
    fallback: str,
) -> str:
    for index, unit in enumerate(units):
        if unit.unit_id != unit_id:
            continue
        if index == 0:
            return fallback[-600:]
        previous = units[index - 1]
        return (
            f"{previous.source_section}\n{previous.text}"
        ).strip()[:600]
    return fallback[-600:]


def _inherit_advisory_major_scope(
    units: tuple[RuleSourceUnit, ...],
    outcomes: list[RuleUnitOutcome],
) -> list[RuleUnitOutcome]:
    outcome_by_unit = {
        outcome.unit_id: outcome for outcome in outcomes
    }
    previous_by_group: dict[
        tuple[str, str],
        dict[str, Any],
    ] = {}
    for unit in units:
        outcome = outcome_by_unit.get(unit.unit_id)
        if outcome is None:
            continue
        previous_before_unit = dict(previous_by_group)
        revised_advisories = []
        for advisory in outcome.advisories:
            current = dict(advisory)
            key = (unit.clause_group_id, str(current.get("kind") or ""))
            previous = previous_before_unit.get(key)
            advisory_text = str(current.get("condition_text") or "")
            if (
                previous is not None
                and current.get("scope_basis") == "NAMED_MAJORS"
                and _ADVISORY_SCOPE_INHERITANCE.search(advisory_text)
            ):
                current["major_names"] = list(dict.fromkeys(
                    [
                        *(previous.get("major_names") or ()),
                        *(current.get("major_names") or ()),
                    ]
                ))
                evidence = list(current.get("evidence") or ())
                seen_evidence = {
                    (
                        str(item.get("source_unit_id") or ""),
                        str(item.get("quote") or ""),
                        str(item.get("role") or ""),
                    )
                    for item in evidence
                }
                for item in previous.get("evidence") or ():
                    if item.get("role") != "MAJOR_SCOPE":
                        continue
                    identity = (
                        str(item.get("source_unit_id") or ""),
                        str(item.get("quote") or ""),
                        str(item.get("role") or ""),
                    )
                    if identity not in seen_evidence:
                        evidence.append(dict(item))
                        seen_evidence.add(identity)
                current["evidence"] = evidence
                current["advisory_key"] = _advisory_key(
                    unit.unit_id,
                    current,
                )
            revised_advisories.append(current)
            previous_by_group[key] = current
        outcome_by_unit[unit.unit_id] = RuleUnitOutcome(
            unit_id=outcome.unit_id,
            disposition=outcome.disposition,
            rules=outcome.rules,
            evidence=outcome.evidence,
            review_note=outcome.review_note,
            failure_code=outcome.failure_code,
            failure_message=outcome.failure_message,
            attempt_count=outcome.attempt_count,
            split_depth=outcome.split_depth,
            advisories=tuple(revised_advisories),
            global_health_prerequisites=(
                outcome.global_health_prerequisites
            ),
            disposition_source=outcome.disposition_source,
            normalization_events=outcome.normalization_events,
        )
    return [
        outcome_by_unit[outcome.unit_id]
        for outcome in outcomes
    ]


def _legacy_rule_semantic_key(candidate: dict[str, Any]) -> tuple[str, ...]:
    rule = candidate.get("normalized_rule")
    if not isinstance(rule, dict):
        return ("invalid", str(candidate.get("candidate_id") or id(candidate)))
    expression = canonical_expression(rule.get("expression"))
    scope = rule.get("scope")
    if not isinstance(scope, dict):
        scope = {}
    normalized_scope = {
        key: value
        for key, value in scope.items()
        if key not in {"major_codes"}
    }
    normalized_scope["major_codes"] = sorted(
        {
            str(value)
            for value in scope.get("major_codes") or []
            if str(value)
        }
    )
    return (
        str(rule.get("rule_type") or ""),
        _json_value(expression),
        _json_value(normalized_scope),
        str(candidate.get("chunk_id") or ""),
    )


def _json_value(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
    )


def _attach_physical_template_ids(
    candidates: list[dict[str, Any]],
    templates: list[dict[str, Any]],
) -> None:
    template_by_condition = {
        template["condition"]: template["template_id"]
        for template in templates
    }
    value_to_condition = {
        "COLOR_WEAK": "color_weak",
        "COLOR_BLIND": "color_blind",
        "IMPAIRED": "color_discrimination",
    }
    for candidate in candidates:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            continue
        condition = value_to_condition.get(str(expression.get("value") or ""))
        if condition is not None:
            candidate["rule_template_id"] = template_by_condition.get(
                condition
            )


def _json_digest(value: Any) -> str:
    return sha256_json(value)


def _checkpoint_jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {
            str(key): _checkpoint_jsonable(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_checkpoint_jsonable(item) for item in value]
    return str(value)


def source_units_snapshot_sha256(unit_set: RuleSourceUnitSet) -> str:
    return _json_digest(
        {
            "revision_id": unit_set.revision_id,
            "unitization_version": unit_set.unitization_version,
            "parse_structure_sha256": unit_set.parse_structure_sha256,
            "quality_policy_version": unit_set.quality_policy_version,
            "quality_codes": list(unit_set.quality_codes),
            "excluded_plan_backed_subject_units": (
                unit_set.excluded_plan_backed_subject_units
            ),
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "clause_group_id": unit.clause_group_id,
                    "source_section": unit.source_section,
                    "start": unit.start,
                    "end": unit.end,
                    "text_sha256": unit.text_sha256,
                    "unit_type": unit.unit_type,
                    "unit_role": unit.unit_role,
                    "structure_block_id": unit.structure_block_id,
                }
                for unit in unit_set.units
            ],
        }
    )


def combined_source_units_snapshot_sha256(
    unit_sets: list[RuleSourceUnitSet],
) -> str:
    return _json_digest(
        [
            {
                "revision_id": unit_set.revision_id,
                "source_snapshot_sha256": source_units_snapshot_sha256(
                    unit_set
                ),
            }
            for unit_set in unit_sets
        ]
    )


def parsed_charter_snapshot_sha256(
    items: list[Mapping[str, Any]],
) -> str:
    return _json_digest(
        [
            {
                "revision_id": str(item.get("revision_id") or ""),
                "text_sha256": sha256_text(
                    str(item.get("text_content") or "")
                ),
                "parse_structure_sha256": str(
                    item.get("parse_structure_sha256") or ""
                ),
            }
            for item in items
        ]
    )


def source_unit_model_attempt_limit(
    policy: CharterRuleExtractionPolicy,
    unit_count: int,
) -> int:
    if unit_count <= 0:
        return 0
    if policy.max_units_per_request < 1:
        raise ValueError("RULE_MODEL_MAX_UNITS_INVALID")
    if policy.model_attempt_headroom_ratio < 0:
        raise ValueError("RULE_MODEL_ATTEMPT_HEADROOM_INVALID")
    if policy.model_attempt_min_headroom < 0:
        raise ValueError("RULE_MODEL_ATTEMPT_HEADROOM_INVALID")
    base_attempts = math.ceil(unit_count / policy.max_units_per_request)
    recovery_headroom = max(
        policy.model_attempt_min_headroom,
        math.ceil(base_attempts * policy.model_attempt_headroom_ratio),
    )
    dynamic_limit = base_attempts + recovery_headroom
    if policy.max_model_attempts > 0:
        return max(
            base_attempts,
            min(dynamic_limit, policy.max_model_attempts),
        )
    return dynamic_limit


def _original_batch_split_depth(
    policy: CharterRuleExtractionPolicy,
    unit_count: int,
) -> int:
    if unit_count <= 1:
        return 0
    return min(
        policy.max_split_depth,
        math.ceil(math.log2(unit_count)),
    )


def source_unit_batch_attempt_limit(
    policy: CharterRuleExtractionPolicy,
    unit_count: int,
) -> int:
    if unit_count <= 0:
        return 0
    depth = _original_batch_split_depth(policy, unit_count)
    singleton_extra = max(0, policy.max_singleton_attempts - 1)
    return 1 + (2 * depth) + singleton_extra + 1


def source_unit_attempt_limit(
    policy: CharterRuleExtractionPolicy,
    unit_count: int,
) -> int:
    if unit_count <= 0:
        return 0
    depth = _original_batch_split_depth(policy, unit_count)
    singleton_extra = max(0, policy.max_singleton_attempts - 1)
    return 1 + depth + singleton_extra + 1


def canonicalize_v2_rule_scope(
    candidate: dict[str, Any],
) -> dict[str, Any]:
    normalized_rule = candidate.get("normalized_rule")
    if not isinstance(normalized_rule, dict):
        return candidate
    scope = normalized_rule.get("scope")
    if not isinstance(scope, dict):
        scope = {}
    category = str(scope.get("category") or "").strip()
    rule_key = str(normalized_rule.get("rule_key") or "").strip()
    if category:
        category_suffix = "_" + sha256_text(category)[:8]
        if rule_key.endswith(category_suffix):
            normalized_rule["rule_key"] = rule_key[:-len(category_suffix)]
        raw_scope_items = normalized_rule.get("major_scope_items")
        if isinstance(raw_scope_items, list):
            for item in raw_scope_items:
                if not isinstance(item, dict):
                    continue
                raw_rule_keys = item.get("resolved_rule_keys")
                if not isinstance(raw_rule_keys, list):
                    continue
                item["resolved_rule_keys"] = list(
                    dict.fromkeys(
                        (
                            value[:-len(category_suffix)]
                            if isinstance(value, str)
                            and value.endswith(category_suffix)
                            else value
                        )
                        for value in raw_rule_keys
                    )
                )
    candidate.pop("rule_template_semantic", None)
    normalized_rule["scope"] = {
        key: scope[key]
        for key in ("university_id", "application_year")
        if scope.get(key) not in (None, "")
    }
    return candidate


def canonicalize_v3_major_scope(
    candidate: dict[str, Any],
) -> dict[str, Any]:
    normalized_rule = candidate.get("normalized_rule")
    if not isinstance(normalized_rule, dict):
        return candidate
    raw_items = normalized_rule.get("major_scope_items")
    supplied_major_names = ordered_canonical_major_names(
        normalized_rule.get("major_names") or []
    )
    raw_special_plan_names = normalize_special_plan_names(
        normalized_rule.get("special_plan_names")
    )
    raw_academic_unit_names = normalize_academic_unit_names(
        normalized_rule.get("academic_unit_names")
    )
    if isinstance(raw_items, list):
        items = merge_canonical_scope_items(raw_items)
        normalized_rule["major_scope_items"] = items
        scope_basis = str(
            normalized_rule.get("scope_basis") or ""
        )
        excluded_names = {
            canonical_major_name(item.get("source_name"))
            for item in items
            if item.get("relation") == "EXCLUDED"
        }
        if (
            scope_basis == "SPECIAL_PLAN"
            and supplied_major_names
            and not raw_special_plan_names
        ):
            normalized_rule["major_names"] = supplied_major_names
        elif scope_basis in {
            "SPECIAL_PLAN",
            "NAMED_ACADEMIC_UNITS",
        }:
            normalized_rule["major_names"] = []
        else:
            normalized_rule["major_names"] = [
                name
                for name in ordered_canonical_major_names(
                    [
                        item.get("source_name")
                        for item in items
                        if item.get("relation")
                        in {"DIRECT", "INHERITED"}
                    ]
                )
                if name not in excluded_names
            ]
        normalized_rule["excluded_major_names"] = (
            ordered_canonical_major_names(
                [
                    item.get("source_name")
                    for item in items
                    if item.get("relation") == "EXCLUDED"
                ]
            )
        )
    else:
        normalized_rule["major_names"] = ordered_canonical_major_names(
            normalized_rule.get("major_names") or []
        )
        normalized_rule["excluded_major_names"] = (
            ordered_canonical_major_names(
                normalized_rule.get("excluded_major_names") or []
            )
        )
    normalized_rule["special_plan_names"] = (
        raw_special_plan_names
    )
    normalized_rule["academic_unit_names"] = (
        raw_academic_unit_names
    )
    if (
        str(normalized_rule.get("scope_basis") or "") == "SPECIAL_PLAN"
        and not normalized_rule["special_plan_names"]
        and not supplied_major_names
    ):
        normalized_rule["special_plan_names"] = (
            normalize_special_plan_names(
                [
                    item.get("source_name")
                    for item in normalized_rule.get(
                        "major_scope_items"
                    )
                    or []
                    if isinstance(item, Mapping)
                    and str(item.get("relation") or "")
                    in {"DIRECT", "INHERITED"}
                ]
            )
        )
    if (
        str(normalized_rule.get("scope_basis") or "")
        == "NAMED_ACADEMIC_UNITS"
        and not normalized_rule["academic_unit_names"]
    ):
        normalized_rule["academic_unit_names"] = (
            normalize_academic_unit_names(
                [
                    item.get("source_name")
                    for item in normalized_rule.get(
                        "major_scope_items"
                    )
                    or []
                    if isinstance(item, Mapping)
                    and str(item.get("relation") or "")
                    in {"DIRECT", "INHERITED"}
                ]
            )
        )
    if (
        str(normalized_rule.get("scope_basis") or "")
        == "NAMED_ACADEMIC_UNITS"
    ):
        normalized_rule["major_names"] = []
    normalized_rule["applicable_provinces"] = (
        normalize_applicable_provinces_strict(
            normalized_rule.get("applicable_provinces")
        )
    )
    normalized_rule["excluded_provinces"] = []
    normalized_rule["applicability_mode"] = (
        "LISTED_PROVINCES"
        if normalized_rule["applicable_provinces"]
        else "ALL_PLAN_PROVINCES"
    )
    candidate.pop("rule_template_semantic", None)
    return candidate


class SourceUnitCharterRuleExtraction:
    def __init__(
        self,
        *,
        semantic_identity_version: str = SEMANTIC_RULES_VERSION_V1,
        v1_admission_scope_policy_version: str = (
            V1_ADMISSION_SCOPE_POLICY_VERSION_V1
        ),
        complete_clause_contexts: bool = False,
        clause_context_grouping_version: str = (
            CLAUSE_CONTEXT_GROUPING_VERSION_V2
        ),
    ) -> None:
        self.semantic_identity_version = semantic_identity_version
        self.v1_admission_scope_policy_version = (
            v1_admission_scope_policy_version
        )
        self.complete_clause_contexts = complete_clause_contexts
        self.clause_context_grouping_version = (
            clause_context_grouping_version
        )

    def extract(
        self,
        request: CharterRuleExtractionRequest,
    ) -> CharterRuleExtractionResult:
        if self.complete_clause_contexts and (
            not clause_context_contract_matches(
                prompt_version=request.policy.prompt_version,
                schema_key=request.policy.schema_key,
                extraction_version=request.policy.version,
            )
            or self.clause_context_grouping_version
            != clause_context_grouping_version_for(
                request.policy.version
            )
        ):
            raise ValueError(
                "SOURCE_UNIT_CONTEXT_CONTRACT_MISMATCH"
            )
        if self.complete_clause_contexts:
            normalize_clause_context_max_input_chars(
                request.policy.clause_context_max_input_chars,
            )
        source_units = request.source_units or enumerate_rule_source_units(
            revision_id=request.charter.source_revision_id,
            text=request.charter.text,
            structure=request.charter.parse_structure,
            structure_sha256=request.charter.parse_structure_sha256,
            unitization_version=request.policy.unitization_version,
        )
        cue_inventory = (
            request.hard_cue_inventory
            or inventory_hard_cues(
                source_units.units,
                version=request.policy.hard_cue_inventory_version,
            )
        )
        snapshot = (
            request.policy.source_snapshot_sha256
            or source_units_snapshot_sha256(source_units)
        )
        if (
            not source_units.units
            and source_units.excluded_plan_backed_subject_units == 0
        ):
            return CharterRuleExtractionResult(
                source_revision_id=request.charter.source_revision_id,
                extraction_version=request.policy.version,
                source_snapshot_sha256=snapshot,
                source_units=source_units,
                hard_cue_inventory=cue_inventory,
                parsed_chunk_count=0,
                candidates=(),
                source_unit_count=0,
                failure=CharterRuleExtractionFailure(
                    code="RULE_SOURCE_UNITS_EMPTY",
                    message="RULE_SOURCE_UNITS_EMPTY",
                ),
            )
        requested_units = source_units.units
        if request.unit_ids:
            requested_ids = tuple(request.unit_ids)
            if len(set(requested_ids)) != len(requested_ids):
                raise ValueError("RULE_EXTRACTION_UNIT_IDS_DUPLICATE")
            requested_set = set(requested_ids)
            known_ids = {unit.unit_id for unit in source_units.units}
            unknown_ids = requested_set - known_ids
            if unknown_ids:
                raise ValueError(
                    "RULE_EXTRACTION_UNIT_IDS_UNKNOWN:"
                    + ",".join(sorted(unknown_ids))
                )
            requested_units = tuple(
                unit
                for unit in source_units.units
                if unit.unit_id in requested_set
            )
        model = request.rule_model
        if not hasattr(model, "extract_units"):
            return self._failed_result(
                request,
                source_units,
                cue_inventory,
                snapshot,
                "RULE_MODEL_ADAPTER_UNSUPPORTED",
                "source-unit-v1 requires extract_units",
            )
        try:
            if self.complete_clause_contexts and request.unit_ids:
                outcomes, candidates = (
                    self._extract_clause_context_reextraction(
                        request,
                        requested_units,
                        snapshot,
                        source_units=source_units,
                    )
                )
                original_batch_count = 0
                prefilter_observations = []
            else:
                extracted_units = self._extract_units(
                    request,
                    requested_units,
                    snapshot,
                    cue_inventory,
                    source_units=source_units,
                )
                if isinstance(
                    extracted_units,
                    CharterRuleExtractionResult,
                ):
                    return extracted_units
                (
                    outcomes,
                    candidates,
                    original_batch_count,
                    prefilter_observations,
                ) = extracted_units
        except RuleExtractionCheckpointError as exc:
            failure_code = str(
                getattr(exc, "code", "")
                or "RULE_EXTRACTION_CHECKPOINT_ERROR"
            )
            return self._failed_result(
                request,
                source_units,
                cue_inventory,
                snapshot,
                failure_code,
                str(exc),
                cause=exc,
            )
        except Exception as exc:
            failure_code = str(
                getattr(exc, "code", "")
                or "RULE_SOURCE_UNIT_EXTRACTION_FAILED"
            )
            return self._failed_result(
                request,
                source_units,
                cue_inventory,
                snapshot,
                failure_code,
                str(exc),
                cause=exc,
            )
        candidates = self._attach_clause_group_exception_evidence(
            source_units,
            candidates,
        )
        if (
            self.semantic_identity_version
            in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
        ):
            candidates = [
                canonicalize_v2_rule_scope(candidate)
                for candidate in candidates
            ]
        if self.semantic_identity_version == SEMANTIC_RULES_VERSION_V3:
            candidates = [
                canonicalize_v3_major_scope(candidate)
                for candidate in candidates
            ]
        candidates, semantic_rules = deduplicate_rule_semantics(
            candidates,
            source_units.units,
            university_id=request.charter.university_id,
            application_year=request.charter.application_year,
            identity_version=self.semantic_identity_version,
        )
        rule_templates = self._derive_rule_templates(
            request,
            source_units,
            candidates,
            semantic_rules,
        )
        return CharterRuleExtractionResult(
            source_revision_id=request.charter.source_revision_id,
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            source_units=source_units,
            hard_cue_inventory=cue_inventory,
            parsed_chunk_count=0,
            candidates=tuple(candidates),
            source_unit_count=len(source_units.units),
            unit_outcomes=tuple(outcomes),
            rule_templates=tuple(rule_templates),
            semantic_rules=tuple(semantic_rules),
            original_batch_count=original_batch_count,
            prefilter_observations=tuple(
                prefilter_observations
            ),
        )

    def _extract_clause_context_reextraction(
        self,
        request: CharterRuleExtractionRequest,
        requested_units: tuple[RuleSourceUnit, ...],
        snapshot: str,
        *,
        source_units: RuleSourceUnitSet,
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        frozen_contexts = tuple(
            request.frozen_clause_contexts or ()
        )
        if not frozen_contexts:
            raise RuleReextractionContextError(
                "REEXTRACTION_CLAUSE_CONTEXT_SNAPSHOT_REQUIRED"
            )
        units_by_id = {
            unit.unit_id: unit for unit in source_units.units
        }
        target_order = {
            unit.unit_id: index
            for index, unit in enumerate(requested_units)
        }
        selected: list[
            tuple[
                RuleModelClauseContextInput,
                tuple[RuleSourceUnit, ...],
            ]
        ] = []
        claimed_targets: dict[str, str] = {}
        max_input_chars = normalize_clause_context_max_input_chars(
            request.policy.clause_context_max_input_chars,
        )
        for context in frozen_contexts:
            try:
                validate_clause_context_input(
                    context,
                    units_by_id=units_by_id,
                    max_input_chars=max_input_chars,
                    error_prefix="REEXTRACTION_CONTEXT",
                    expected_grouping_version=(
                        self.clause_context_grouping_version
                    ),
                )
            except ValueError as exc:
                raise RuleReextractionContextError(
                    str(exc)
                ) from exc
            members_by_id = {
                member.unit_id: member
                for member in context.members
            }
            owned_ids = (
                set(context.owned_member_ids)
                if context.owned_member_ids
                else set(members_by_id)
            )
            context_target_ids = [
                unit_id
                for unit_id in target_order
                if unit_id in owned_ids
            ]
            if not context_target_ids:
                continue
            for unit_id in context_target_ids:
                member = members_by_id.get(unit_id)
                if member is None:
                    raise RuleReextractionContextError(
                        "REEXTRACTION_CONTEXT_TARGET_MISSING:"
                        + unit_id
                    )
                if member.state != "OPEN":
                    raise RuleReextractionContextError(
                        "REEXTRACTION_TARGET_LOCKED:"
                        + unit_id
                    )
                if unit_id in claimed_targets:
                    raise RuleReextractionContextError(
                        "REEXTRACTION_CONTEXT_TARGET_AMBIGUOUS:"
                        + unit_id
                    )
                claimed_targets[unit_id] = context.context_id
            target_units = tuple(
                units_by_id[unit_id]
                for unit_id in target_order
                if unit_id in owned_ids
            )
            selected.append((context, target_units))
        missing_targets = [
            unit_id
            for unit_id in target_order
            if unit_id not in claimed_targets
        ]
        if missing_targets:
            raise RuleReextractionContextError(
                "REEXTRACTION_CONTEXT_TARGET_MISSING:"
                + ",".join(missing_targets)
            )
        selected.sort(
            key=lambda item: min(
                target_order[unit.unit_id] for unit in item[1]
            )
        )
        outcomes: list[RuleUnitOutcome] = []
        candidates: list[dict[str, Any]] = []
        for context, target_units in selected:
            job_budget = _SharedJobAttemptBudget(
                attempts=0,
                limit=source_unit_model_attempt_limit(
                    request.policy,
                    len(target_units),
                ),
            )
            batch_budget = _OriginalBatchAttemptBudget(
                job_budget=job_budget,
                batch_limit=source_unit_batch_attempt_limit(
                    request.policy,
                    len(target_units),
                ),
                unit_limit=source_unit_attempt_limit(
                    request.policy,
                    len(target_units),
                ),
            )
            (
                context_outcomes,
                context_candidates,
                _,
            ) = (
                self._extract_batch(
                    request,
                    target_units,
                    snapshot,
                    depth=0,
                    previous_context="",
                    budget=batch_budget,
                    clause_contexts=(context,),
                    strict_unit_contract=True,
                )
            )
            outcomes.extend(context_outcomes)
            candidates.extend(context_candidates)
        return self._finalize_unit_extraction(
            request=request,
            units=source_units.units,
            model_units=requested_units,
            scoped_outcomes={},
            outcomes=outcomes,
            candidates=candidates,
            clause_contexts=tuple(
                request.frozen_clause_contexts or ()
            ),
        )

    def _derive_rule_templates(
        self,
        request: CharterRuleExtractionRequest,
        source_units: RuleSourceUnitSet,
        candidates: list[dict[str, Any]],
        semantic_rules: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        units_by_id = {
            unit.unit_id: unit for unit in source_units.units
        }
        templates_by_id: dict[str, dict[str, Any]] = {}
        candidate_by_ref = {
            str(candidate.get("semantic_candidate_ref") or ""): candidate
            for candidate in candidates
        }
        for semantic_rule in semantic_rules:
            representative = candidate_by_ref.get(
                str(
                    semantic_rule.get(
                        "representative_candidate_ref"
                    )
                    or ""
                )
            )
            if representative is None:
                continue
            template = self._template_for_candidate(
                request,
                units_by_id,
                representative,
                semantic_rule=semantic_rule,
            )
            if template is None:
                continue
            template_id = str(template["template_id"])
            templates_by_id.setdefault(template_id, template)
            for member_ref in semantic_rule.get(
                "merged_candidate_refs"
            ) or []:
                member = candidate_by_ref.get(str(member_ref))
                if member is not None:
                    member["rule_template_id"] = template_id
            semantic_rule["representative_rule_template_id"] = template_id
        for candidate in candidates:
            if candidate.get("semantic_rule_id"):
                continue
            compilation = candidate.get("scope_compilation")
            confirmation_pending = (
                isinstance(compilation, dict)
                and compilation.get("scope_basis")
                == "ALL_MAJORS_EXPLICIT"
                and compilation.get("status") == "NEEDS_REVIEW"
            )
            if not confirmation_pending and (
                candidate.get("compile_status") != "VALID"
                or candidate.get("requires_manual_review")
            ):
                continue
            unit_id = str(candidate.get("source_unit_id") or "")
            unit = units_by_id.get(unit_id)
            normalized_rule = candidate.get("normalized_rule")
            if unit is None or not isinstance(normalized_rule, dict):
                continue
            template = derive_candidate_rule_template(
                {
                    "university_id": request.charter.university_id,
                    "application_year": request.charter.application_year,
                    "source_revision_id": (
                        request.charter.source_revision_id
                    ),
                    "source_unit_id": unit_id,
                    "text_sha256": unit.text_sha256,
                },
                normalized_rule,
                [dict(row) for row in request.plan.rows],
            )
            if template is None:
                continue
            templates_by_id.setdefault(
                str(template["template_id"]),
                template,
            )
            candidate["rule_template_id"] = template["template_id"]
        return [
            templates_by_id[template_id]
            for template_id in sorted(templates_by_id)
        ]

    def _attach_clause_group_exception_evidence(
        self,
        source_units: RuleSourceUnitSet,
        candidates: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        units_by_id = {
            unit.unit_id: unit for unit in source_units.units
        }
        candidates_by_group: dict[str, list[dict[str, Any]]] = {}
        for candidate in candidates:
            unit = units_by_id.get(
                str(candidate.get("source_unit_id") or "")
            )
            if unit is None or not isinstance(
                candidate.get("normalized_rule"),
                dict,
            ):
                continue
            candidates_by_group.setdefault(
                unit.clause_group_id,
                [],
            ).append(candidate)
        for group_id, group_candidates in candidates_by_group.items():
            if len(group_candidates) != 1:
                continue
            candidate = group_candidates[0]
            rule = candidate["normalized_rule"]
            if str(rule.get("scope_basis") or "") in {"", "UNKNOWN"}:
                continue
            evidence = rule.get("evidence")
            if not isinstance(evidence, list) or any(
                isinstance(item, Mapping)
                and str(item.get("role") or "") == "EXCEPTION"
                for item in evidence
            ):
                continue
            if not any(
                isinstance(item, Mapping)
                and str(item.get("role") or "")
                in {"CONDITION", "SUPPORT"}
                for item in evidence
            ):
                continue
            primary_unit_id = str(
                candidate.get("source_unit_id") or ""
            )
            for unit in source_units.units:
                if (
                    unit.clause_group_id != group_id
                    or unit.unit_id == primary_unit_id
                ):
                    continue
                recovered = _structural_exception_quote(unit.text)
                if recovered is None:
                    continue
                quote, start, end = recovered
                evidence.append(
                    {
                        "source_unit_id": unit.unit_id,
                        "quote": quote,
                        "role": "EXCEPTION",
                        "start_offset": start,
                        "end_offset": end,
                        "quote_sha256": sha256_text(quote),
                        "source_unit_sha256": unit.text_sha256,
                    }
                )
        return candidates

    def _template_for_candidate(
        self,
        request: CharterRuleExtractionRequest,
        units_by_id: dict[str, RuleSourceUnit],
        candidate: dict[str, Any],
        *,
        semantic_rule: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        prebuilt = candidate.get("rule_template_semantic")
        if isinstance(prebuilt, Mapping):
            template = dict(prebuilt)
            if semantic_rule:
                template.update(
                    {
                        "semantic_rule_id": str(
                            semantic_rule.get("semantic_rule_id") or ""
                        ),
                        "semantic_identity_sha256": str(
                            semantic_rule.get(
                                "semantic_identity_sha256"
                            )
                            or ""
                        ),
                        "canonical_expression": semantic_rule.get(
                            "canonical_expression"
                        ),
                        "canonical_major_scope": semantic_rule.get(
                            "canonical_major_scope"
                        ),
                    }
                )
            return template
        compilation = candidate.get("scope_compilation")
        confirmation_pending = (
            isinstance(compilation, dict)
            and compilation.get("scope_basis") == "ALL_MAJORS_EXPLICIT"
            and compilation.get("status") == "NEEDS_REVIEW"
        )
        if not confirmation_pending and (
            candidate.get("compile_status") != "VALID"
            or candidate.get("requires_manual_review")
        ):
            return None
        unit_id = str(candidate.get("source_unit_id") or "")
        unit = units_by_id.get(unit_id)
        normalized_rule = candidate.get("normalized_rule")
        if unit is None or not isinstance(normalized_rule, dict):
            return None
        return derive_candidate_rule_template(
            {
                "university_id": request.charter.university_id,
                "application_year": request.charter.application_year,
                "source_revision_id": request.charter.source_revision_id,
                "source_unit_id": unit_id,
                "text_sha256": unit.text_sha256,
            },
            normalized_rule,
            [dict(row) for row in request.plan.rows],
            semantic_rule_id=str(
                (semantic_rule or {}).get("semantic_rule_id") or ""
            ),
            semantic_identity_sha256=str(
                (semantic_rule or {}).get(
                    "semantic_identity_sha256"
                )
                or ""
            ),
            canonical_expression=(
                (semantic_rule or {}).get("canonical_expression")
            ),
            canonical_major_scope=(
                (semantic_rule or {}).get("canonical_major_scope")
            ),
            compiled_offers=list(
                (candidate.get("scope_compilation") or {}).get("offers")
                or ()
            ),
        )

    def _v1_scope_context_parents(
        self,
        units: tuple[RuleSourceUnit, ...],
    ) -> dict[str, RuleSourceUnit]:
        if (
            self.v1_admission_scope_policy_version
            != V1_ADMISSION_SCOPE_POLICY_VERSION_V2
        ):
            return {}
        contexts: dict[str, RuleSourceUnit] = {}
        active_parent: RuleSourceUnit | None = None
        active_level = 0
        for unit in units:
            level = scope_item_level(unit.text)
            if active_parent is not None:
                if level == 0 or (
                    active_level > 0 and level <= active_level
                ):
                    active_parent = None
                else:
                    contexts[unit.unit_id] = active_parent
                    continue
            if not scope_parent_lead_in(unit.text):
                continue
            decision = classify_source_unit_v1_scope(
                unit.text,
                policy_version=(
                    self.v1_admission_scope_policy_version
                ),
            )
            if decision.decision == V1_SCOPE_OUT_OF_SCOPE:
                active_parent = unit
                active_level = level
        return contexts

    def _extract_units(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        snapshot: str,
        cue_inventory: HardCueInventory,
        *,
        source_units: RuleSourceUnitSet,
    ) -> (
        tuple[
            list[RuleUnitOutcome],
            list[dict[str, Any]],
            int,
            list[dict[str, Any]],
        ]
        | CharterRuleExtractionResult
    ):
        max_units = request.policy.max_units_per_request
        if max_units < 1:
            raise ValueError("RULE_MODEL_MAX_UNITS_INVALID")
        scoped_outcomes: dict[str, RuleUnitOutcome] = {}
        model_units = []
        scope_context_parents = self._v1_scope_context_parents(units)
        group_global_health_outcomes = (
            self._deterministic_global_health_group_outcomes(
                request,
                units,
            )
        )
        structure_global_health_outcomes = (
            self._deterministic_global_health_structure_outcomes(
                request,
                units,
                excluded_unit_ids=frozenset(
                    group_global_health_outcomes
                ),
            )
        )
        deterministic_global_health_outcomes = {
            **group_global_health_outcomes,
            **structure_global_health_outcomes,
        }
        scoped_outcomes.update(
            deterministic_global_health_outcomes
        )
        cue_kinds_by_unit: dict[str, list[str]] = {}
        blocking_cue_kinds_by_unit: dict[str, list[str]] = {}
        for hit in cue_inventory.hits:
            cue_kinds_by_unit.setdefault(hit.unit_id, []).append(
                hit.cue_kind
            )
            if hit.strength == HARD_CUE_STRENGTH_BLOCKING:
                blocking_cue_kinds_by_unit.setdefault(
                    hit.unit_id,
                    [],
                ).append(hit.cue_kind)
        for unit in units:
            if unit.unit_id in deterministic_global_health_outcomes:
                continue
            scope_decision: V1AdmissionScopeDecision | None = None
            if (
                self.v1_admission_scope_policy_version
                == V1_ADMISSION_SCOPE_POLICY_VERSION_V2
            ):
                scope_parent = scope_context_parents.get(unit.unit_id)
                scope_decision = classify_source_unit_v1_scope(
                    unit.text,
                    policy_version=(
                        self.v1_admission_scope_policy_version
                    ),
                    context_text=(
                        scope_parent.text
                        if scope_parent is not None
                        else ""
                    ),
                )
                if scope_decision.decision == V1_SCOPE_OUT_OF_SCOPE:
                    scoped_outcomes[unit.unit_id] = RuleUnitOutcome(
                        unit_id=unit.unit_id,
                        disposition="OUT_OF_V1_SCOPE",
                        rules=(),
                        evidence=(),
                        review_note=scope_decision.review_note,
                        disposition_source=(
                            self.v1_admission_scope_policy_version
                        ),
                        normalization_events=(
                            {
                                "kind": (
                                    V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT
                                ),
                                "policy_version": (
                                    self.v1_admission_scope_policy_version
                                ),
                                "art_special_major_roster_version": (
                                    ART_SPECIAL_MAJOR_ROSTER_VERSION
                                ),
                                "reason_code": scope_decision.reason_code,
                                "excluded_domains": list(
                                    scope_decision.excluded_domains
                                ),
                                "excluded_major_names": list(
                                    scope_decision.excluded_major_names
                                ),
                                "scope_context_unit_id": (
                                    scope_parent.unit_id
                                    if scope_parent is not None
                                    else ""
                                ),
                            },
                        ),
                    )
                    continue
            reason = ""
            if not (
                scope_decision is not None
                and scope_decision.decision == V1_SCOPE_MIXED
            ):
                reason = _out_of_v1_scope_reason(
                    unit.text,
                    tuple(cue_kinds_by_unit.get(unit.unit_id, ())),
                )
            if reason:
                scoped_outcomes[unit.unit_id] = RuleUnitOutcome(
                    unit_id=unit.unit_id,
                    disposition="OUT_OF_V1_SCOPE",
                    rules=(),
                    evidence=(),
                    review_note=reason,
                )
            else:
                soft_health_outcome = None
                post_admission_notice = None
                if (
                    self.v1_admission_scope_policy_version
                    == V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                ):
                    soft_health_outcome = (
                        self._deterministic_soft_health_advisory_outcome(
                            request,
                            unit,
                        )
                    )
                    if soft_health_outcome is None:
                        post_admission_notice = (
                            detect_post_admission_language_notice(
                                unit.text,
                                include_all_majors_public_course=(
                                    self.complete_clause_contexts
                                ),
                            )
                        )
                if soft_health_outcome is not None:
                    scoped_outcomes[unit.unit_id] = soft_health_outcome
                elif post_admission_notice is not None:
                    advisory = self._validated_advisory(
                        request,
                        unit,
                        {
                            "kind": "LANGUAGE",
                            "condition_text": unit.text.strip(),
                            "scope_basis": (
                                post_admission_notice.scope_basis
                            ),
                            "major_names": list(
                                post_admission_notice.major_names
                            ),
                            "audience_field": None,
                            "audience_values": [],
                            "evidence": [
                                {
                                    "source_unit_id": unit.unit_id,
                                    "quote": unit.text,
                                    "role": "CONDITION",
                                },
                                {
                                    "source_unit_id": unit.unit_id,
                                    "quote": unit.text,
                                    "role": "MAJOR_SCOPE",
                                },
                            ],
                        },
                        {unit.unit_id: unit},
                    )
                    scoped_outcomes[unit.unit_id] = RuleUnitOutcome(
                        unit_id=unit.unit_id,
                        disposition="ADVISORY",
                        rules=(),
                        evidence=(),
                        review_note=(
                            f"该条款属于{post_admission_notice.reason}，"
                            "不构成录取前资格规则，保留为语种提醒。"
                        ),
                        advisories=(advisory,),
                        disposition_source=(
                            POST_ADMISSION_LANGUAGE_ADVISORY_DISPOSITION_SOURCE
                        ),
                        normalization_events=(
                            {
                                "kind": (
                                    "POST_ADMISSION_LANGUAGE_ADVISORY"
                                ),
                                "policy_version": (
                                    ADMISSION_TIMING_POLICY_VERSION
                                ),
                                "scope_basis": (
                                    post_admission_notice.scope_basis
                                ),
                            },
                        ),
                    )
                else:
                    global_health_outcome = (
                        self._deterministic_global_health_prerequisite_outcome(
                            request,
                            unit,
                        )
                    )
                    if global_health_outcome is not None:
                        scoped_outcomes[unit.unit_id] = (
                            global_health_outcome
                        )
                    else:
                        not_relevant_reason = (
                            _deterministic_not_relevant_reason(unit.text)
                        )
                        if not_relevant_reason:
                            scoped_outcomes[unit.unit_id] = RuleUnitOutcome(
                                unit_id=unit.unit_id,
                                disposition="NOT_RELEVANT",
                                rules=(),
                                evidence=(),
                                review_note=not_relevant_reason,
                            )
                        else:
                            lens_outcome = (
                                self._deterministic_lens_degree_outcome(
                                    request,
                                    unit,
                                )
                            )
                            if lens_outcome is not None:
                                scoped_outcomes[unit.unit_id] = (
                                    lens_outcome
                                )
                            else:
                                model_units.append(unit)
        partition_units = tuple(model_units)
        prefilter_mode = validate_prefilter_mode(
            request.policy.prefilter_mode
        )
        execution = request.execution
        checkpoint_store = (
            execution.checkpoint_store
            if execution is not None
            else None
        )
        checkpoints: dict[int, RuleExtractionCheckpoint] = {}
        offset = 0
        identity: RuleExtractionCheckpointIdentity | None = None
        context_sha256 = ""
        if checkpoint_store is not None:
            if execution is None:
                raise ValueError(
                    "RULE_EXTRACTION_CHECKPOINT_EXECUTION_REQUIRED"
                )
            if not execution.batch_id.strip():
                raise ValueError(
                    "RULE_EXTRACTION_CHECKPOINT_BATCH_ID_REQUIRED"
                )
            if not execution.model_id.strip():
                raise ValueError(
                    "RULE_EXTRACTION_CHECKPOINT_MODEL_ID_REQUIRED"
                )
            if execution.initial_batch_index_offset < 0:
                raise ValueError(
                    "RULE_EXTRACTION_CHECKPOINT_OFFSET_INVALID"
                )
            offset = execution.initial_batch_index_offset
            identity = self._checkpoint_identity(
                request,
                execution,
                snapshot,
            )
            context_sha256 = self._checkpoint_context_sha256(request)
        repack_enabled = bool(
            request.policy.prefilter_repack_enabled
        ) and prefilter_mode != PREFILTER_MODE_DISABLED
        contextual = (
            self.complete_clause_contexts
            and not request.unit_ids
        )
        complete_clause_contexts: tuple[ClauseContext, ...] = ()
        if contextual:
            complete_clause_contexts = build_clause_contexts(
                revision_id=request.charter.source_revision_id,
                full_text=request.charter.text,
                units=tuple(units),
                grouping_version=(
                    self.clause_context_grouping_version
                ),
            )
        defer_batch_plan = repack_enabled or contextual
        original_batches: tuple[_OriginalRuleUnitBatch, ...] = ()
        if not defer_batch_plan:
            original_batches = self._original_unit_batches(
                tuple(units),
                partition_units,
                max_units=max_units,
            )
            if checkpoint_store is not None:
                checkpoint_store.record_plan(
                    RuleExtractionCheckpointPlan(
                        batch_id=execution.batch_id,
                        source_revision_id=(
                            request.charter.source_revision_id
                        ),
                        identity_sha256=identity.identity_sha256,
                        context_sha256=context_sha256,
                        total_batches=len(original_batches),
                        total_units=len(units),
                    )
                )
                checkpoints = self._load_checkpoint_map(
                    checkpoint_store,
                    batch_id=execution.batch_id,
                    identity=identity,
                    context_sha256=context_sha256,
                    original_batches=original_batches,
                    offset=offset,
                )
        resume_checkpoints: tuple[
            RuleExtractionCheckpoint, ...
        ] = tuple(checkpoints.values())
        if defer_batch_plan and checkpoint_store is not None:
            resume_checkpoints = tuple(
                checkpoint
                for checkpoint in checkpoint_store.load_batch(
                    execution.batch_id
                )
                if (
                    checkpoint.source_revision_id
                    == request.charter.source_revision_id
                    and checkpoint.identity.identity_sha256
                    == identity.identity_sha256
                    and checkpoint.context_sha256 == context_sha256
                )
            )
        existing_prefilter_observations: dict[
            str, dict[str, Any]
        ] = {}
        for checkpoint in resume_checkpoints:
            for observation in checkpoint.prefilter_observations:
                unit_id = str(
                    observation.get("unit_id") or ""
                )
                if unit_id:
                    existing_prefilter_observations[unit_id] = dict(
                        observation
                    )
        batch_concurrency = validate_batch_concurrency(
            request.policy.batch_concurrency
        )
        prefilter_batch_size = _resolved_prefilter_batch_size(
            request.policy
        )
        prefilter_call_allowance = (
            (
                len(partition_units)
                if contextual
                else (
                    len(partition_units)
                    + prefilter_batch_size
                    - 1
                )
                // prefilter_batch_size
            )
            if (
                prefilter_mode != PREFILTER_MODE_DISABLED
                and request.prefilter_model is not None
            )
            else 0
        )
        prefilter_retry_allowance = (
            len(partition_units)
            if (
                prefilter_mode != PREFILTER_MODE_DISABLED
                and request.prefilter_model is not None
            )
            else 0
        )
        job_budget = _SharedJobAttemptBudget(
            attempts=sum(
                checkpoint.attempt_count
                for checkpoint in resume_checkpoints
            ),
            limit=(
                source_unit_model_attempt_limit(
                    request.policy,
                    len(partition_units),
                )
                + prefilter_call_allowance
            ),
        )
        prefilter_retry_job_budget = _SharedJobAttemptBudget(
            attempts=0,
            limit=prefilter_retry_allowance,
        )
        if contextual:
            prefilter_observations = (
                self._run_clause_context_prefilter_observations(
                    request,
                    units=tuple(units),
                    open_units=partition_units,
                    blocking_cue_kinds_by_unit=(
                        blocking_cue_kinds_by_unit
                    ),
                    scoped_outcomes=scoped_outcomes,
                    snapshot=snapshot,
                    job_budget=job_budget,
                    retry_job_budget=prefilter_retry_job_budget,
                    existing_observations=(
                        existing_prefilter_observations
                    ),
                    contexts=complete_clause_contexts,
                )
            )
        else:
            prefilter_observations = self._run_prefilter_observations(
                request,
                partition_units,
                blocking_cue_kinds_by_unit,
                snapshot,
                job_budget=job_budget,
                retry_job_budget=prefilter_retry_job_budget,
                existing_observations=(
                    existing_prefilter_observations
                ),
            )
        safe_skip_outcomes = self._prefilter_safe_skip_outcomes(
            request,
            partition_units,
            prefilter_observations,
        )
        scoped_outcomes.update(safe_skip_outcomes)
        safe_skip_ids = set(safe_skip_outcomes)
        model_units = [
            unit
            for unit in partition_units
            if unit.unit_id not in safe_skip_ids
        ]
        if contextual:
            original_batches, size_failures = (
                self._original_clause_context_batches(
                    revision_id=request.charter.source_revision_id,
                    full_text=request.charter.text,
                    units=tuple(units),
                    model_units=tuple(model_units),
                    max_units=max_units,
                    max_input_chars=(
                        request.policy.clause_context_max_input_chars
                    ),
                    grouping_version=(
                        self.clause_context_grouping_version
                    ),
                    contexts=complete_clause_contexts,
                )
            )
            if size_failures:
                open_unit_ids = {
                    unit.unit_id for unit in model_units
                }
                failed_unit_ids: set[str] = set()
                for failure in size_failures:
                    for unit_id in failure.owned_member_ids:
                        if (
                            unit_id not in open_unit_ids
                            or unit_id in scoped_outcomes
                        ):
                            continue
                        scoped_outcomes[unit_id] = RuleUnitOutcome(
                            unit_id=unit_id,
                            disposition="UNSUPPORTED",
                            rules=(),
                            evidence=(),
                            review_note=failure.failure_message,
                            failure_code=failure.failure_code,
                            failure_message=failure.failure_message,
                        )
                        failed_unit_ids.add(unit_id)
                if failed_unit_ids:
                    model_units = [
                        unit
                        for unit in model_units
                        if unit.unit_id not in failed_unit_ids
                    ]
            if original_batches:
                (
                    previous_job_limit,
                    adjusted_job_limit,
                ) = job_budget.ensure_limit(
                    source_unit_model_attempt_limit(
                        request.policy,
                        len(original_batches) * max_units,
                    )
                    + prefilter_call_allowance
                )
                if adjusted_job_limit > previous_job_limit:
                    fallback_context_ids = {
                        str(record.get("context_id") or "")
                        for batch in original_batches
                        for record in batch.clause_context_fallbacks
                    }
                    fallback_context_ids.discard("")
                    budget_audit = {
                        "kind": (
                            "CONTEXT_BATCH_BUDGET_EXPANSION"
                        ),
                        "previous_limit": previous_job_limit,
                        "adjusted_limit": adjusted_job_limit,
                        "original_batch_count": len(
                            original_batches
                        ),
                        "fallback_context_count": len(
                            fallback_context_ids
                        ),
                    }
                    original_batches = tuple(
                        replace(
                            batch,
                            initial_recovery_entries=(
                                *batch.initial_recovery_entries,
                                budget_audit,
                            ),
                        )
                        for batch in original_batches
                    )
            if checkpoint_store is not None:
                checkpoint_store.record_plan(
                    RuleExtractionCheckpointPlan(
                        batch_id=execution.batch_id,
                        source_revision_id=(
                            request.charter.source_revision_id
                        ),
                        identity_sha256=identity.identity_sha256,
                        context_sha256=context_sha256,
                        total_batches=len(original_batches),
                        total_units=len(units),
                    )
                )
                checkpoints = self._load_checkpoint_map(
                    checkpoint_store,
                    batch_id=execution.batch_id,
                    identity=identity,
                    context_sha256=context_sha256,
                    original_batches=original_batches,
                    offset=offset,
                )
                for batch_index, original_batch in enumerate(
                    original_batches
                ):
                    if original_batch.model_units:
                        continue
                    checkpoint = checkpoints.get(
                        offset + batch_index
                    )
                    if checkpoint is None:
                        continue
                    allowed_ids = {
                        unit.unit_id
                        for unit in original_batch.units
                    }
                    for row in checkpoint.outcomes:
                        outcome = self._outcome_from_checkpoint(row)
                        if outcome.unit_id in allowed_ids:
                            scoped_outcomes[outcome.unit_id] = outcome
        elif repack_enabled:
            original_batches = self._original_unit_batches(
                tuple(units),
                tuple(model_units),
                max_units=max_units,
                previous_context_from_original_units=True,
            )
            if checkpoint_store is not None:
                checkpoint_store.record_plan(
                    RuleExtractionCheckpointPlan(
                        batch_id=execution.batch_id,
                        source_revision_id=(
                            request.charter.source_revision_id
                        ),
                        identity_sha256=identity.identity_sha256,
                        context_sha256=context_sha256,
                        total_batches=len(original_batches),
                        total_units=len(units),
                    )
                )
                checkpoints = self._load_checkpoint_map(
                    checkpoint_store,
                    batch_id=execution.batch_id,
                    identity=identity,
                    context_sha256=context_sha256,
                    original_batches=original_batches,
                    offset=offset,
                )
        else:
            original_batches = tuple(
                _OriginalRuleUnitBatch(
                    model_units=tuple(
                        unit
                        for unit in original_batch.model_units
                        if unit.unit_id not in safe_skip_ids
                    ),
                    units=original_batch.units,
                    previous_context=(
                        original_batch.previous_context
                    ),
                )
                for original_batch in original_batches
            )

        if request.policy.max_singleton_attempts < 1:
            raise ValueError("RULE_MODEL_SINGLETON_ATTEMPTS_INVALID")
        if request.policy.max_validation_feedback_retries < 0:
            raise ValueError(
                "RULE_MODEL_VALIDATION_FEEDBACK_RETRIES_INVALID"
            )
        if request.policy.max_output_tokens < 1:
            raise ValueError("RULE_MODEL_MAX_OUTPUT_TOKENS_INVALID")
        if (
            request.policy.truncation_retry_max_output_tokens
            < request.policy.max_output_tokens
        ):
            raise ValueError(
                "RULE_MODEL_TRUNCATION_RETRY_MAX_OUTPUT_TOKENS_INVALID"
            )
        if request.policy.transport_retry_backoff_seconds < 0:
            raise ValueError("RULE_MODEL_TRANSPORT_BACKOFF_INVALID")
        if request.policy.transport_retry_jitter_ratio < 0:
            raise ValueError("RULE_MODEL_TRANSPORT_JITTER_INVALID")
        results_by_index: dict[int, _OriginalBatchRun] = {}
        pending_batches: list[
            tuple[int, _OriginalRuleUnitBatch]
        ] = []
        for batch_index, original_batch in enumerate(original_batches):
            global_batch_index = offset + batch_index
            checkpoint = checkpoints.get(global_batch_index)
            if checkpoint is not None:
                checkpoint_outcomes = [
                    self._outcome_from_checkpoint(row)
                    for row in checkpoint.outcomes
                ]
                outcome_by_id = {
                    outcome.unit_id: outcome
                    for outcome in checkpoint_outcomes
                }
                for unit in original_batch.model_units:
                    outcome = outcome_by_id.get(unit.unit_id)
                    if outcome is None:
                        raise RuleExtractionCheckpointIdentityMismatch(
                            "RULE_EXTRACTION_CHECKPOINT_OUTCOME_MISSING:"
                            + unit.unit_id
                        )
                results_by_index[batch_index] = _OriginalBatchRun(
                    batch_index=batch_index,
                    outcomes=tuple(
                        outcome_by_id[unit.unit_id]
                        for unit in original_batch.model_units
                    ),
                    candidates=tuple(
                        dict(candidate)
                        for candidate in checkpoint.candidates
                    ),
                )
                continue
            pending_batches.append((batch_index, original_batch))

        checkpoint_lock = threading.Lock()
        interrupted = False
        errors_by_index: dict[int, Exception] = {}
        if batch_concurrency == 1:
            for batch_index, original_batch in pending_batches:
                if (
                    execution is not None
                    and execution.stop_event is not None
                    and execution.stop_event.is_set()
                ):
                    interrupted = True
                    break
                run = self._process_original_batch(
                    request,
                    original_batch,
                    batch_index=batch_index,
                    global_batch_index=offset + batch_index,
                    snapshot=snapshot,
                    job_budget=job_budget,
                    checkpoint_store=checkpoint_store,
                    identity=identity,
                    context_sha256=context_sha256,
                    execution=execution,
                    scoped_outcomes=scoped_outcomes,
                    prefilter_observations=prefilter_observations,
                    checkpoint_lock=checkpoint_lock,
                )
                if run.error is not None:
                    raise run.error
                if run.interrupted:
                    interrupted = True
                    break
                results_by_index[batch_index] = run
        else:
            concurrent_results, interrupted, concurrent_errors = (
                self._run_concurrent_pending_batches(
                    request,
                    pending_batches,
                    snapshot=snapshot,
                    offset=offset,
                    job_budget=job_budget,
                    batch_concurrency=batch_concurrency,
                    checkpoint_store=checkpoint_store,
                    identity=identity,
                    context_sha256=context_sha256,
                    execution=execution,
                    scoped_outcomes=scoped_outcomes,
                    prefilter_observations=prefilter_observations,
                    checkpoint_lock=checkpoint_lock,
                )
            )
            results_by_index.update(concurrent_results)
            errors_by_index.update(concurrent_errors)

        if errors_by_index:
            raise errors_by_index[min(errors_by_index)]
        if interrupted:
            return self._interrupted_result(
                request=request,
                source_units=source_units,
                cue_inventory=cue_inventory,
                snapshot=snapshot,
                original_batch_count=len(original_batches),
                prefilter_observations=prefilter_observations,
            )
        outcomes: list[RuleUnitOutcome] = []
        candidates: list[dict[str, Any]] = []
        for batch_index in sorted(results_by_index):
            run = results_by_index[batch_index]
            outcomes.extend(run.outcomes)
            candidates.extend(
                dict(candidate) for candidate in run.candidates
            )
        outcomes, candidates = self._finalize_unit_extraction(
            request=request,
            units=tuple(units),
            model_units=tuple(model_units),
            scoped_outcomes=scoped_outcomes,
            outcomes=outcomes,
            candidates=candidates,
            clause_contexts=complete_clause_contexts,
        )
        return (
            outcomes,
            candidates,
            len(original_batches),
            prefilter_observations,
        )

    def _run_prefilter_observations(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        blocking_cue_kinds_by_unit: Mapping[str, list[str]],
        snapshot: str,
        *,
        job_budget: _SharedJobAttemptBudget,
        retry_job_budget: _SharedJobAttemptBudget,
        existing_observations: Mapping[
            str, Mapping[str, Any]
        ] | None = None,
    ) -> list[dict[str, Any]]:
        mode = validate_prefilter_mode(
            request.policy.prefilter_mode
        )
        if mode == PREFILTER_MODE_DISABLED:
            return []
        if mode not in (
            PREFILTER_MODE_SHADOW,
            PREFILTER_MODE_ENABLED,
        ):
            raise ValueError("RULE_PREFILTER_MODE_INVALID")
        prefilter_attestation_id = (
            request.policy.prefilter_attestation_id.strip()
            if mode == PREFILTER_MODE_ENABLED
            else ""
        )
        prefilter_model = request.prefilter_model
        max_units = _resolved_prefilter_batch_size(
            request.policy
        )
        prompt_version = (
            request.policy.prefilter_prompt_version
            or RULE_PREFILTER_PROMPT_VERSION
        )
        schema_version = (
            request.policy.prefilter_schema_version
            or RULE_PREFILTER_SCHEMA_VERSION
        )
        route_version = (
            request.policy.prefilter_route_version
            or RULE_PREFILTER_ROUTE_VERSION
        )
        prefilter_version = (
            f"{RULE_PREFILTER_PROMPT_KEY}@{prompt_version}/"
            f"{RULE_PREFILTER_SCHEMA_KEY}@{schema_version}/"
            f"{route_version}"
        )
        unit_input_values = []
        previous_context = ""
        for unit in units:
            unit_input_values.append(
                RulePrefilterUnitInput(
                    unit_id=unit.unit_id,
                    rule_group_id=unit.clause_group_id,
                    section_path=unit.source_section,
                    unit_type=unit.unit_type,
                    unit_role=unit.unit_role,
                    text=unit.text,
                    text_sha256=unit.text_sha256,
                    context_text=previous_context,
                    blocking_cue_kinds=tuple(
                        blocking_cue_kinds_by_unit.get(
                            unit.unit_id,
                            (),
                        )
                    ),
                )
            )
            previous_context = unit.text[:600]
        unit_inputs = tuple(unit_input_values)
        forced_ids = {
            unit.unit_id
            for unit in unit_inputs
            if deterministic_force_main_reason(unit)
        }
        observe_forced_units_in_shadow = (
            mode == PREFILTER_MODE_SHADOW
            and prefilter_uses_graded_hard_cues(
                prompt_version=prompt_version,
                hard_cue_inventory_version=(
                    request.policy.hard_cue_inventory_version
                ),
            )
        )
        existing_by_id = {
            str(unit_id): dict(observation)
            for unit_id, observation in (
                existing_observations or {}
            ).items()
        }
        eligible = [
            unit
            for unit in unit_inputs
            if (
                unit.unit_id not in existing_by_id
                and (
                    observe_forced_units_in_shadow
                    or unit.unit_id not in forced_ids
                )
            )
        ]
        decisions_by_id: dict[str, Any] = {}
        if prefilter_model is not None and eligible:
            chunks = [
                tuple(eligible[start : start + max_units])
                for start in range(0, len(eligible), max_units)
            ]
            batch_concurrency = validate_batch_concurrency(
                request.policy.batch_concurrency
            )

            def evaluate_units(
                chunk: tuple[RulePrefilterUnitInput, ...],
                *,
                attempt_index: int,
                budget: _SharedJobAttemptBudget,
            ) -> tuple[Any, ...] | None:
                execution = request.execution
                if (
                    execution is not None
                    and execution.stop_event is not None
                    and execution.stop_event.is_set()
                ):
                    return None
                batch_request = RulePrefilterBatchRequest(
                    request_id=_json_digest(
                        {
                            "snapshot": snapshot,
                            "policy": request.policy.version,
                            "prefilter_version": prefilter_version,
                            "unit_ids": [
                                unit.unit_id for unit in chunk
                            ],
                        }
                    ),
                    attempt_index=attempt_index,
                    source_snapshot_sha256=snapshot,
                    school_name=request.charter.school_name,
                    application_year=request.charter.application_year,
                    units=chunk,
                    prompt_key=RULE_PREFILTER_PROMPT_KEY,
                    prompt_version=prompt_version,
                    schema_key=RULE_PREFILTER_SCHEMA_KEY,
                    schema_version=schema_version,
                    route_version=route_version,
                )
                if budget.reserve() is None:
                    return None
                self._record_call_started(request)
                try:
                    response = prefilter_model.prefilter_units(
                        batch_request
                    )
                    return validate_prefilter_response(
                        batch_request,
                        response,
                    )
                except Exception:
                    budget.refund()
                    raise
                finally:
                    self._record_call_finished(request)

            def evaluate_chunk(
                chunk: tuple[RulePrefilterUnitInput, ...],
            ):
                for attempt_index in (1, 2):
                    try:
                        decisions = evaluate_units(
                            chunk,
                            attempt_index=attempt_index,
                            budget=job_budget,
                        )
                    except Exception as exc:
                        error_code = str(
                            getattr(exc, "code", "") or ""
                        )
                        if (
                            attempt_index == 1
                            and error_code
                            in PREFILTER_RETRYABLE_ERROR_CODES
                        ):
                            if PREFILTER_RETRY_BACKOFF_SECONDS > 0:
                                time.sleep(
                                    PREFILTER_RETRY_BACKOFF_SECONDS
                                )
                            continue
                        return ()
                    if decisions is None:
                        return ()
                    return decisions
                return ()

            if batch_concurrency == 1:
                decision_chunks = [
                    evaluate_chunk(chunk) for chunk in chunks
                ]
            else:
                with ThreadPoolExecutor(
                    max_workers=batch_concurrency
                ) as executor:
                    decision_chunks = list(
                        executor.map(evaluate_chunk, chunks)
                    )
            for decisions in decision_chunks:
                for decision in decisions:
                    decisions_by_id[decision.unit_id] = decision

            retry_candidates = [
                decision
                for decision in decisions_by_id.values()
                if (
                    decision.route == "SAFE_SKIP"
                    and decision.reason_code
                    != PREFILTER_SAFE_SKIP_REASON_CODE
                )
            ]
            units_by_id = {
                unit.unit_id: unit for unit in eligible
            }
            for original_decision in retry_candidates:
                unit = units_by_id.get(original_decision.unit_id)
                if unit is None:
                    continue
                try:
                    retried = evaluate_units(
                        (unit,),
                        attempt_index=2,
                        budget=retry_job_budget,
                    )
                except Exception:
                    continue
                if not retried:
                    continue
                retried_decision = retried[0]
                if (
                    retried_decision.route == "SAFE_SKIP"
                    and retried_decision.reason_code
                    == PREFILTER_SAFE_SKIP_REASON_CODE
                ):
                    decisions_by_id[
                        retried_decision.unit_id
                    ] = retried_decision

        observations: list[dict[str, Any]] = []
        for unit_input in unit_inputs:
            existing = existing_by_id.get(unit_input.unit_id)
            if existing is not None:
                observations.append(existing)
                continue
            decision = decisions_by_id.get(unit_input.unit_id)
            observation = shadow_prefilter_observation(
                unit_input,
                decision,
                prefilter_mode=mode,
                prefilter_attestation_id=prefilter_attestation_id,
            )
            observation["prefilter_version"] = prefilter_version
            observation.update(
                {
                    "prefilter_prompt_version": prompt_version,
                    "prefilter_schema_version": schema_version,
                    "prefilter_route_version": route_version,
                }
            )
            observations.append(observation)
        return observations

    def _run_clause_context_prefilter_observations(
        self,
        request: CharterRuleExtractionRequest,
        *,
        units: tuple[RuleSourceUnit, ...],
        open_units: tuple[RuleSourceUnit, ...],
        blocking_cue_kinds_by_unit: Mapping[str, list[str]],
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
        snapshot: str,
        job_budget: _SharedJobAttemptBudget,
        retry_job_budget: _SharedJobAttemptBudget,
        existing_observations: Mapping[
            str, Mapping[str, Any]
        ] | None = None,
        contexts: Sequence[ClauseContext] | None = None,
    ) -> list[dict[str, Any]]:
        mode = validate_prefilter_mode(
            request.policy.prefilter_mode
        )
        if mode == PREFILTER_MODE_DISABLED:
            return []
        prompt_version = (
            request.policy.prefilter_prompt_version.strip()
            or RULE_PREFILTER_PROMPT_VERSION_V5
        )
        schema_version = (
            request.policy.prefilter_schema_version.strip()
            or RULE_PREFILTER_SCHEMA_VERSION_V2
        )
        route_version = (
            request.policy.prefilter_route_version.strip()
            or RULE_PREFILTER_ROUTE_VERSION
        )
        if not context_prefilter_contract_matches(
            prompt_version=prompt_version,
            schema_version=schema_version,
        ):
            raise ValueError(
                "RULE_PREFILTER_CONTEXT_CONTRACT_MISMATCH"
            )
        prefilter_attestation_id = (
            request.policy.prefilter_attestation_id.strip()
            if mode == PREFILTER_MODE_ENABLED
            else ""
        )
        prefilter_version = (
            f"{RULE_PREFILTER_PROMPT_KEY}@{prompt_version}/"
            f"{RULE_PREFILTER_SCHEMA_KEY}@{schema_version}/"
            f"{route_version}"
        )
        max_units = _resolved_prefilter_batch_size(request.policy)
        max_input_chars = (
            request.policy.clause_context_max_input_chars
        )
        if max_input_chars < 1:
            raise ValueError(
                "RULE_MODEL_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
            )
        if contexts is None:
            contexts = build_clause_contexts(
                revision_id=request.charter.source_revision_id,
                full_text=request.charter.text,
                units=units,
                grouping_version=(
                    self.clause_context_grouping_version
                ),
            )
        units_by_id = {unit.unit_id: unit for unit in units}
        open_unit_ids = {unit.unit_id for unit in open_units}
        open_units_by_id = {
            unit.unit_id: unit for unit in open_units
        }
        existing_by_id = {
            str(unit_id): dict(observation)
            for unit_id, observation in (
                existing_observations or {}
            ).items()
        }
        context_inputs: list[
            RulePrefilterClauseContextInput
        ] = []
        open_ids_by_context: dict[str, tuple[str, ...]] = {}
        forced_reason_by_context: dict[str, str] = {}
        oversize_context_ids: set[str] = set()
        for context in contexts:
            context_input = self._prefilter_clause_context_input(
                context,
                units_by_id=units_by_id,
                open_unit_ids=open_unit_ids,
                blocking_cue_kinds_by_unit=(
                    blocking_cue_kinds_by_unit
                ),
            )
            open_ids = tuple(
                member.unit_id
                for member in context_input.members
                if member.state == "OPEN"
            )
            if not open_ids:
                continue
            context_inputs.append(context_input)
            open_ids_by_context[context_input.context_id] = open_ids
            forced_reason = self._context_prefilter_forced_reason(
                context_input,
                open_units_by_id=open_units_by_id,
                scoped_outcomes=scoped_outcomes,
            )
            if len(context.text) > max_input_chars:
                oversize_context_ids.add(context_input.context_id)
                if not forced_reason:
                    forced_reason = CONTEXT_SIZE_FALLBACK
            forced_reason_by_context[
                context_input.context_id
            ] = forced_reason

        observations_by_unit: dict[str, dict[str, Any]] = {}
        eligible_contexts: list[
            RulePrefilterClauseContextInput
        ] = []
        observe_forced_contexts = (
            mode == PREFILTER_MODE_SHADOW
            and prefilter_uses_graded_hard_cues(
                prompt_version=prompt_version,
                hard_cue_inventory_version=(
                    request.policy.hard_cue_inventory_version
                ),
            )
        )
        for context_input in context_inputs:
            context_id = context_input.context_id
            open_ids = open_ids_by_context[context_id]
            reused = self._reuse_context_prefilter_observations(
                context_id=context_id,
                grouping_version=context_input.grouping_version,
                open_ids=open_ids,
                existing_by_id=existing_by_id,
                prefilter_mode=mode,
                prefilter_version=prefilter_version,
                prefilter_attestation_id=prefilter_attestation_id,
            )
            if reused is not None:
                for observation in reused:
                    observations_by_unit[
                        str(observation["unit_id"])
                    ] = observation
                continue
            forced_reason = forced_reason_by_context[context_id]
            if (
                context_id not in oversize_context_ids
                and request.prefilter_model is not None
                and (not forced_reason or observe_forced_contexts)
            ):
                eligible_contexts.append(context_input)

        decisions_by_context: dict[
            str, RulePrefilterContextDecision
        ] = {}
        if request.prefilter_model is not None and eligible_contexts:
            chunks = self._clause_context_prefilter_batches(
                eligible_contexts,
                max_units=max_units,
                max_input_chars=max_input_chars,
            )
            batch_concurrency = validate_batch_concurrency(
                request.policy.batch_concurrency
            )

            def evaluate_contexts(
                chunk: tuple[
                    RulePrefilterClauseContextInput, ...
                ],
                *,
                attempt_index: int,
                budget: _SharedJobAttemptBudget,
            ) -> tuple[RulePrefilterContextDecision, ...] | None:
                execution = request.execution
                if (
                    execution is not None
                    and execution.stop_event is not None
                    and execution.stop_event.is_set()
                ):
                    return None
                batch_request = RulePrefilterBatchRequest(
                    request_id=_json_digest(
                        {
                            "snapshot": snapshot,
                            "policy": request.policy.version,
                            "prefilter_version": prefilter_version,
                            "context_ids": [
                                context.context_id
                                for context in chunk
                            ],
                        }
                    ),
                    attempt_index=attempt_index,
                    source_snapshot_sha256=snapshot,
                    school_name=request.charter.school_name,
                    application_year=request.charter.application_year,
                    units=(),
                    clause_contexts=chunk,
                    prompt_key=RULE_PREFILTER_PROMPT_KEY,
                    prompt_version=prompt_version,
                    schema_key=RULE_PREFILTER_SCHEMA_KEY,
                    schema_version=schema_version,
                    route_version=route_version,
                )
                if budget.reserve() is None:
                    return None
                self._record_call_started(request)
                try:
                    response = (
                        request.prefilter_model.prefilter_units(
                            batch_request
                        )
                    )
                    return validate_prefilter_context_response(
                        batch_request,
                        response,
                    )
                except Exception:
                    budget.refund()
                    raise
                finally:
                    self._record_call_finished(request)

            def evaluate_context_chunk(
                chunk: tuple[
                    RulePrefilterClauseContextInput, ...
                ],
            ):
                for attempt_index in (1, 2):
                    try:
                        decisions = evaluate_contexts(
                            chunk,
                            attempt_index=attempt_index,
                            budget=job_budget,
                        )
                    except Exception as exc:
                        error_code = str(
                            getattr(exc, "code", "") or ""
                        )
                        if (
                            attempt_index == 1
                            and error_code
                            in PREFILTER_RETRYABLE_ERROR_CODES
                        ):
                            if PREFILTER_RETRY_BACKOFF_SECONDS > 0:
                                time.sleep(
                                    PREFILTER_RETRY_BACKOFF_SECONDS
                                )
                            continue
                        return ()
                    if decisions is None:
                        return ()
                    return decisions
                return ()

            if batch_concurrency == 1:
                decision_chunks = [
                    evaluate_context_chunk(chunk)
                    for chunk in chunks
                ]
            else:
                with ThreadPoolExecutor(
                    max_workers=batch_concurrency
                ) as executor:
                    decision_chunks = list(
                        executor.map(
                            evaluate_context_chunk,
                            chunks,
                        )
                    )
            for decisions in decision_chunks:
                for decision in decisions:
                    decisions_by_context[
                        decision.context_id
                    ] = decision

            retry_candidates = [
                decision
                for decision in decisions_by_context.values()
                if (
                    decision.route == "SAFE_SKIP"
                    and decision.reason_code
                    != PREFILTER_SAFE_SKIP_REASON_CODE
                )
            ]
            contexts_by_id = {
                context.context_id: context
                for context in eligible_contexts
            }
            for original_decision in retry_candidates:
                context = contexts_by_id.get(
                    original_decision.context_id
                )
                if context is None:
                    continue
                try:
                    retried = evaluate_contexts(
                        (context,),
                        attempt_index=2,
                        budget=retry_job_budget,
                    )
                except Exception:
                    continue
                if not retried:
                    continue
                retried_decision = retried[0]
                if (
                    retried_decision.route == "SAFE_SKIP"
                    and retried_decision.reason_code
                    == PREFILTER_SAFE_SKIP_REASON_CODE
                ):
                    decisions_by_context[
                        retried_decision.context_id
                    ] = retried_decision

        for context_input in context_inputs:
            context_id = context_input.context_id
            open_ids = open_ids_by_context[context_id]
            if all(
                unit_id in observations_by_unit
                for unit_id in open_ids
            ):
                continue
            observations = (
                shadow_prefilter_context_observations(
                    context_input,
                    decisions_by_context.get(context_id),
                    forced_reason=forced_reason_by_context.get(
                        context_id,
                        "",
                    ),
                    prefilter_mode=mode,
                    prefilter_attestation_id=(
                        prefilter_attestation_id
                    ),
                    prefilter_version=prefilter_version,
                )
            )
            for observation in observations:
                observations_by_unit[
                    str(observation["unit_id"])
                ] = observation

        return [
            observations_by_unit[unit.unit_id]
            for unit in open_units
            if unit.unit_id in observations_by_unit
        ]

    def _prefilter_clause_context_input(
        self,
        context: ClauseContext,
        *,
        units_by_id: Mapping[str, RuleSourceUnit],
        open_unit_ids: set[str],
        blocking_cue_kinds_by_unit: Mapping[str, list[str]],
    ) -> RulePrefilterClauseContextInput:
        members = []
        for member in context.members:
            unit = units_by_id.get(member.unit_id)
            if unit is None:
                raise ValueError(
                    "RULE_PREFILTER_CONTEXT_UNIT_MISSING:"
                    + member.unit_id
                )
            members.append(
                RulePrefilterClauseContextMemberInput(
                    unit_id=member.unit_id,
                    state=(
                        "OPEN"
                        if member.unit_id in open_unit_ids
                        else "LOCKED"
                    ),
                    start=member.start,
                    end=member.end,
                    relative_start=member.relative_start,
                    relative_end=member.relative_end,
                    unit_type=member.unit_type,
                    unit_role=member.unit_role,
                    text=unit.text,
                    text_sha256=unit.text_sha256,
                    blocking_cue_kinds=tuple(
                        blocking_cue_kinds_by_unit.get(
                            member.unit_id,
                            (),
                        )
                    ),
                )
            )
        return RulePrefilterClauseContextInput(
            context_id=context.context_id,
            grouping_version=context.grouping_version,
            section_path=context.source_section,
            start=context.start,
            end=context.end,
            text=context.text,
            text_sha256=context.text_sha256,
            members=tuple(members),
        )

    def _context_prefilter_forced_reason(
        self,
        context: RulePrefilterClauseContextInput,
        *,
        open_units_by_id: Mapping[str, RuleSourceUnit],
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
    ) -> str:
        for member in context.members:
            if member.state != "OPEN":
                continue
            unit = open_units_by_id.get(member.unit_id)
            if unit is None:
                continue
            reason = deterministic_force_main_reason(
                RulePrefilterUnitInput(
                    unit_id=unit.unit_id,
                    rule_group_id=context.context_id,
                    section_path=context.section_path,
                    unit_type=member.unit_type,
                    unit_role=member.unit_role,
                    text=member.text,
                    text_sha256=member.text_sha256,
                    context_text="",
                    blocking_cue_kinds=member.blocking_cue_kinds,
                )
            )
            if reason:
                return reason
        for member in context.members:
            if member.state == "OPEN":
                continue
            outcome = scoped_outcomes.get(member.unit_id)
            if outcome is not None and outcome.disposition not in {
                "NOT_RELEVANT",
                "OUT_OF_V1_SCOPE",
            }:
                return "LOCKED_RULE_OR_ADVISORY"
        if any(
            member.blocking_cue_kinds
            for member in context.members
        ):
            return "HARD_CUE"
        return ""

    @staticmethod
    def _reuse_context_prefilter_observations(
        *,
        context_id: str,
        grouping_version: str,
        open_ids: tuple[str, ...],
        existing_by_id: Mapping[str, Mapping[str, Any]],
        prefilter_mode: str,
        prefilter_version: str,
        prefilter_attestation_id: str,
    ) -> tuple[dict[str, Any], ...] | None:
        reused = []
        decision_signature: tuple[Any, ...] | None = None
        for unit_id in open_ids:
            observation = existing_by_id.get(unit_id)
            if (
                observation is None
                or str(
                    observation.get("clause_context_id") or ""
                )
                != context_id
                or str(
                    observation.get(
                        "clause_context_grouping_version"
                    )
                    or ""
                )
                != grouping_version
                or str(
                    observation.get("prefilter_version") or ""
                )
                != prefilter_version
                or str(
                    observation.get("prefilter_mode") or ""
                )
                != prefilter_mode
                or str(
                    observation.get("prefilter_attestation_id")
                    or ""
                )
                != prefilter_attestation_id
                or not str(
                    observation.get("observed_at") or ""
                ).strip()
            ):
                return None
            current_signature = (
                observation.get("proposed_route", ""),
                observation.get("effective_route", ""),
                observation.get("confidence"),
                observation.get("reason_code", ""),
                bool(observation.get("safe_skip_eligible")),
                observation.get("effective_reason", ""),
            )
            if (
                decision_signature is not None
                and current_signature != decision_signature
            ):
                return None
            decision_signature = current_signature
            reused.append(dict(observation))
        return tuple(reused)

    @staticmethod
    def _clause_context_prefilter_batches(
        contexts: Sequence[RulePrefilterClauseContextInput],
        *,
        max_units: int,
        max_input_chars: int,
    ) -> tuple[
        tuple[RulePrefilterClauseContextInput, ...], ...
    ]:
        chunks: list[
            tuple[RulePrefilterClauseContextInput, ...]
        ] = []
        current: list[RulePrefilterClauseContextInput] = []
        current_member_count = 0
        current_char_count = 0
        for context in contexts:
            if len(context.text) > max_input_chars:
                raise ValueError(
                    "RULE_PREFILTER_CONTEXT_INPUT_LIMIT_EXCEEDED"
                )
            context_size = len(context.members)
            if (
                current
                and (
                    current_member_count + context_size > max_units
                    or current_char_count + len(context.text)
                    > max_input_chars
                )
            ):
                chunks.append(tuple(current))
                current = []
                current_member_count = 0
                current_char_count = 0
            current.append(context)
            current_member_count += context_size
            current_char_count += len(context.text)
        if current:
            chunks.append(tuple(current))
        return tuple(chunks)

    def _prefilter_safe_skip_outcomes(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        observations: Sequence[Mapping[str, Any]],
    ) -> dict[str, RuleUnitOutcome]:
        mode = validate_prefilter_mode(
            request.policy.prefilter_mode
        )
        if (
            mode != PREFILTER_MODE_ENABLED
            or not request.policy.prefilter_attestation_id.strip()
        ):
            return {}
        units_by_id = {
            unit.unit_id: unit for unit in units
        }
        outcomes: dict[str, RuleUnitOutcome] = {}
        for observation in observations:
            if (
                observation.get("effective_route") != "SAFE_SKIP"
                or not observation.get("safe_skip_eligible")
                or observation.get("prefilter_mode")
                != PREFILTER_MODE_ENABLED
                or str(
                    observation.get(
                        "prefilter_attestation_id"
                    )
                    or ""
                ).strip()
                != request.policy.prefilter_attestation_id.strip()
            ):
                continue
            unit_id = str(observation.get("unit_id") or "")
            if unit_id not in units_by_id:
                continue
            reason_code = str(
                observation.get("reason_code")
                or "NO_ELIGIBILITY_CONTENT"
            )
            prefilter_version = str(
                observation.get("prefilter_version") or ""
            )
            outcomes[unit_id] = RuleUnitOutcome(
                unit_id=unit_id,
                disposition="NOT_RELEVANT",
                rules=(),
                evidence=(),
                review_note=(
                    "预筛安全跳过"
                    + (
                        f"（{prefilter_version}）"
                        if prefilter_version
                        else ""
                    )
                    + "："
                    + reason_code
                ),
                disposition_source=(
                    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
                ),
            )
        return outcomes

    def _process_original_batch(
        self,
        request: CharterRuleExtractionRequest,
        original_batch: _OriginalRuleUnitBatch,
        *,
        batch_index: int,
        global_batch_index: int,
        snapshot: str,
        job_budget: _SharedJobAttemptBudget,
        checkpoint_store: RuleExtractionCheckpointStore | None,
        identity: RuleExtractionCheckpointIdentity | None,
        context_sha256: str,
        execution: CharterRuleExtractionExecutionContext | None,
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
        prefilter_observations: Sequence[Mapping[str, Any]],
        checkpoint_lock: threading.Lock,
    ) -> _OriginalBatchRun:
        if (
            execution is not None
            and execution.stop_event is not None
            and execution.stop_event.is_set()
        ):
            return _OriginalBatchRun(
                batch_index=batch_index,
                interrupted=True,
            )
        batch_unit_count = len(original_batch.model_units)
        budget = _OriginalBatchAttemptBudget(
            job_budget=job_budget,
            batch_limit=source_unit_batch_attempt_limit(
                request.policy,
                batch_unit_count,
            ),
            unit_limit=source_unit_attempt_limit(
                request.policy,
                batch_unit_count,
            ),
            recovery_path=[
                dict(entry)
                for entry in original_batch.initial_recovery_entries
            ],
        )
        try:
            if original_batch.model_units:
                (
                    batch_outcomes,
                    batch_candidates,
                    budget,
                ) = self._extract_batch(
                    request,
                    original_batch.model_units,
                    snapshot,
                    depth=0,
                    previous_context=original_batch.previous_context,
                    budget=budget,
                    clause_contexts=original_batch.clause_contexts,
                )
            else:
                batch_outcomes, batch_candidates = [], []
            (
                batch_outcomes,
                batch_candidates,
            ) = self._reconcile_clause_context_lead_in_outcomes(
                request,
                original_batch.units,
                batch_outcomes,
                batch_candidates,
                scoped_outcomes=scoped_outcomes,
            )
            self._save_original_batch_checkpoint(
                request,
                original_batch,
                global_batch_index=global_batch_index,
                checkpoint_store=checkpoint_store,
                identity=identity,
                context_sha256=context_sha256,
                execution=execution,
                scoped_outcomes=scoped_outcomes,
                prefilter_observations=prefilter_observations,
                checkpoint_lock=checkpoint_lock,
                outcomes=batch_outcomes,
                candidates=batch_candidates,
                budget=budget,
            )
        except _ExtractionStopped:
            return _OriginalBatchRun(
                batch_index=batch_index,
                interrupted=True,
            )
        except Exception as exc:
            return _OriginalBatchRun(
                batch_index=batch_index,
                error=exc,
            )
        return _OriginalBatchRun(
            batch_index=batch_index,
            outcomes=tuple(batch_outcomes),
            candidates=tuple(
                dict(candidate)
                for candidate in batch_candidates
            ),
        )

    def _reconcile_clause_context_lead_in_outcomes(
        self,
        request: CharterRuleExtractionRequest,
        units: Sequence[RuleSourceUnit],
        outcomes: Sequence[RuleUnitOutcome],
        candidates: Sequence[dict[str, Any]],
        *,
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        if not self.complete_clause_contexts:
            return list(outcomes), list(candidates)
        lead_in_ids = (
            _structural_clause_context_lead_in_unit_ids(units)
            - frozenset(scoped_outcomes)
        )
        if not lead_in_ids:
            return list(outcomes), list(candidates)
        reconciled_ids: set[str] = set()
        reconciled_outcomes: list[RuleUnitOutcome] = []
        for outcome in outcomes:
            if (
                outcome.unit_id in lead_in_ids
                and outcome.disposition == "UNSUPPORTED"
            ):
                reconciled_ids.add(outcome.unit_id)
                reconciled_outcomes.append(
                    RuleUnitOutcome(
                        unit_id=outcome.unit_id,
                        disposition="NOT_RELEVANT",
                        rules=(),
                        evidence=(),
                        review_note=(
                            "该来源单元仅是后续连续编号子项的条款引导语；"
                            "具体条件由后续成员承载，已作为完整条款上下文"
                            "保留，不单独形成规则。"
                        ),
                        attempt_count=outcome.attempt_count,
                        split_depth=outcome.split_depth,
                        disposition_source=(
                            DETERMINISTIC_CLAUSE_CONTEXT_LEAD_IN_DISPOSITION_SOURCE
                        ),
                        normalization_events=(
                            {
                                "kind": "CLAUSE_CONTEXT_LEAD_IN",
                                "policy_version": (
                                    self.clause_context_grouping_version
                                ),
                            },
                        ),
                    )
                )
                continue
            reconciled_outcomes.append(outcome)
        return (
            reconciled_outcomes,
            [
                dict(candidate)
                for candidate in candidates
                if str(candidate.get("source_unit_id") or "")
                not in reconciled_ids
            ],
        )

    def _run_concurrent_pending_batches(
        self,
        request: CharterRuleExtractionRequest,
        pending_batches: Sequence[
            tuple[int, _OriginalRuleUnitBatch]
        ],
        *,
        snapshot: str,
        offset: int,
        job_budget: _SharedJobAttemptBudget,
        batch_concurrency: int,
        checkpoint_store: RuleExtractionCheckpointStore | None,
        identity: RuleExtractionCheckpointIdentity | None,
        context_sha256: str,
        execution: CharterRuleExtractionExecutionContext | None,
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
        prefilter_observations: Sequence[Mapping[str, Any]],
        checkpoint_lock: threading.Lock,
    ) -> tuple[
        dict[int, _OriginalBatchRun],
        bool,
        dict[int, Exception],
    ]:
        if not pending_batches:
            return {}, False, {}

        original_batches = {
            batch_index: original_batch
            for batch_index, original_batch in pending_batches
        }
        budgets: dict[int, _OriginalBatchAttemptBudget] = {}
        fragments: dict[
            int,
            list[
                tuple[
                    int,
                    tuple[RuleUnitOutcome, ...],
                    tuple[dict[str, Any], ...],
                ]
            ],
        ] = {batch_index: [] for batch_index in original_batches}
        outstanding = {batch_index: 0 for batch_index in original_batches}
        results: dict[int, _OriginalBatchRun] = {}
        errors_by_index: dict[int, Exception] = {}
        failed_batches: set[int] = set()
        interrupted_batches: set[int] = set()
        ready: deque[_ConcurrentUnitTask] = deque()
        delayed: list[tuple[float, _ConcurrentUnitTask]] = []
        running: dict[Any, _ConcurrentUnitTask] = {}
        interrupted = False
        fatal = False

        def stop_requested() -> bool:
            return bool(
                execution is not None
                and execution.stop_event is not None
                and execution.stop_event.is_set()
            )

        def enqueue(
            task: _ConcurrentUnitTask,
            *,
            delay_seconds: float = 0.0,
        ) -> None:
            outstanding[task.batch_index] += 1
            if delay_seconds > 0:
                delayed.append(
                    (time.monotonic() + delay_seconds, task)
                )
            else:
                ready.append(task)

        def task_previous_context(
            original_batch: _OriginalRuleUnitBatch,
            units: tuple[RuleSourceUnit, ...],
        ) -> str:
            del original_batch
            if not units:
                return ""
            previous = units[-1]
            return (
                f"{previous.source_section}\n{previous.text}"
            ).strip()[:600]

        def finish_batch_if_done(batch_index: int) -> None:
            if (
                outstanding[batch_index] != 0
                or batch_index in results
                or batch_index in failed_batches
                or batch_index in interrupted_batches
            ):
                return
            original_batch = original_batches[batch_index]
            ordered = sorted(
                fragments[batch_index],
                key=lambda item: item[0],
            )
            outcomes: list[RuleUnitOutcome] = []
            candidates: list[dict[str, Any]] = []
            for _, item_outcomes, item_candidates in ordered:
                outcomes.extend(item_outcomes)
                candidates.extend(
                    dict(candidate)
                    for candidate in item_candidates
                )
            (
                outcomes,
                candidates,
            ) = self._reconcile_clause_context_lead_in_outcomes(
                request,
                original_batch.units,
                outcomes,
                candidates,
                scoped_outcomes=scoped_outcomes,
            )
            self._save_original_batch_checkpoint(
                request,
                original_batch,
                global_batch_index=offset + batch_index,
                checkpoint_store=checkpoint_store,
                identity=identity,
                context_sha256=context_sha256,
                execution=execution,
                scoped_outcomes=scoped_outcomes,
                prefilter_observations=prefilter_observations,
                checkpoint_lock=checkpoint_lock,
                outcomes=outcomes,
                candidates=candidates,
                budget=budgets[batch_index],
            )
            results[batch_index] = _OriginalBatchRun(
                batch_index=batch_index,
                outcomes=tuple(outcomes),
                candidates=tuple(candidates),
            )

        def record_fragment(
            task: _ConcurrentUnitTask,
            outcomes: Sequence[RuleUnitOutcome],
            candidates: Sequence[Mapping[str, Any]],
        ) -> None:
            fragments[task.batch_index].append(
                (
                    min(task.positions),
                    tuple(outcomes),
                    tuple(dict(candidate) for candidate in candidates),
                )
            )

        def record_terminal_failure(
            task: _ConcurrentUnitTask,
            code: str,
            message: str,
        ) -> None:
            budget = budgets[task.batch_index]
            outcomes = self._batch_failure_outcomes(
                task.units,
                code,
                message,
                split_depth=task.depth,
                budget=budget,
            )
            record_fragment(task, outcomes, ())
            finish_batch_if_done(task.batch_index)

        def record_partial_failure(
            task: _ConcurrentUnitTask,
            partial: RulePartialModelOutput,
        ) -> None:
            outcomes, candidates = self._partial_model_output_result(
                task.units,
                partial,
            )
            record_fragment(task, outcomes, candidates)
            finish_batch_if_done(task.batch_index)

        def units_with_remaining_budget(
            task: _ConcurrentUnitTask,
        ) -> bool:
            budget = budgets[task.batch_index]
            return all(
                budget.unit_attempts.get(unit.unit_id, 0)
                < budget.unit_limit
                for unit in task.units
            )

        def execute_task(
            task: _ConcurrentUnitTask,
            job_attempt: int,
            unit_attempts: Mapping[str, int],
        ) -> _ConcurrentAttemptResult:
            if stop_requested():
                return _ConcurrentAttemptResult(
                    task=task,
                    kind="interrupted",
                )
            self._record_call_started(request)
            try:
                outcomes, candidates = self._extract_complete_batch(
                    request,
                    task.units,
                    snapshot,
                    depth=task.depth,
                    attempt_count=job_attempt,
                    unit_attempts=unit_attempts,
                    previous_context=task.previous_context,
                    max_output_tokens=task.max_output_tokens,
                    validation_feedback=task.validation_feedback,
                    clause_contexts=original_batches[
                        task.batch_index
                    ].clause_contexts,
                )
                return _ConcurrentAttemptResult(
                    task=task,
                    kind="success",
                    outcomes=tuple(outcomes),
                    candidates=tuple(
                        dict(candidate) for candidate in candidates
                    ),
                )
            except RuleModelTransportError as exc:
                return _ConcurrentAttemptResult(
                    task=task,
                    kind="transport",
                    error=exc,
                )
            except RuleModelRecoverableError as exc:
                return _ConcurrentAttemptResult(
                    task=task,
                    kind="recoverable",
                    error=exc,
                )
            except Exception as exc:
                return _ConcurrentAttemptResult(
                    task=task,
                    kind="error",
                    error=exc,
                )
            finally:
                self._record_call_finished(request)

        def submit_task(task: _ConcurrentUnitTask) -> None:
            budget = budgets[task.batch_index]
            exhausted = tuple(
                unit
                for unit in task.units
                if budget.unit_attempts.get(unit.unit_id, 0)
                >= budget.unit_limit
            )
            if exhausted:
                outstanding[task.batch_index] -= 1
                exhausted_ids = {
                    unit.unit_id for unit in exhausted
                }
                for unit in exhausted:
                    record_fragment(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=(unit,),
                            positions=(
                                task.positions[
                                    task.units.index(unit)
                                ],
                            ),
                            depth=task.depth,
                            previous_context=task.previous_context,
                        ),
                        (
                            self._failure_outcome(
                                unit.unit_id,
                                "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                                "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                                attempt_count=budget.unit_attempts.get(
                                    unit.unit_id,
                                    0,
                                ),
                                split_depth=task.depth,
                            ),
                        ),
                        (),
                    )
                remaining = tuple(
                    unit
                    for unit in task.units
                    if unit.unit_id not in exhausted_ids
                )
                if remaining:
                    positions = tuple(
                        task.positions[index]
                        for index, unit in enumerate(task.units)
                        if unit.unit_id not in exhausted_ids
                    )
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=remaining,
                            positions=positions,
                            depth=task.depth,
                            previous_context=task.previous_context,
                            max_output_tokens=task.max_output_tokens,
                            validation_feedback=task.validation_feedback,
                        )
                    )
                else:
                    finish_batch_if_done(task.batch_index)
                return
            if (
                budget.batch_attempts >= budget.batch_limit
            ):
                outstanding[task.batch_index] -= 1
                record_terminal_failure(
                    task,
                    "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                    "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                )
                return
            job_attempt = job_budget.reserve()
            if job_attempt is None:
                outstanding[task.batch_index] -= 1
                record_terminal_failure(
                    task,
                    "RULE_MODEL_ATTEMPT_LIMIT",
                    "RULE_MODEL_ATTEMPT_LIMIT",
                )
                return
            budget.batch_attempts += 1
            for unit in task.units:
                budget.unit_attempts[unit.unit_id] = (
                    budget.unit_attempts.get(unit.unit_id, 0) + 1
                )
            attempt_task = task
            if len(task.units) == 1:
                attempt_task = _ConcurrentUnitTask(
                    batch_index=task.batch_index,
                    units=task.units,
                    positions=task.positions,
                    depth=task.depth,
                    previous_context=task.previous_context,
                    singleton_attempts=task.singleton_attempts + 1,
                    max_output_tokens=task.max_output_tokens,
                    validation_feedback=task.validation_feedback,
                )
            future = executor.submit(
                execute_task,
                attempt_task,
                job_attempt,
                dict(budget.unit_attempts),
            )
            running[future] = attempt_task

        def handle_result(result: _ConcurrentAttemptResult) -> None:
            nonlocal fatal
            task = result.task
            outstanding[task.batch_index] -= 1
            budget = budgets[task.batch_index]
            if result.kind == "interrupted":
                interrupted_batches.add(task.batch_index)
                return
            if result.kind == "success":
                record_fragment(
                    task,
                    result.outcomes,
                    result.candidates,
                )
                finish_batch_if_done(task.batch_index)
                return
            if result.kind == "error":
                errors_by_index[task.batch_index] = (
                    result.error
                    or RuntimeError("RULE_MODEL_UNEXPECTED_ERROR")
                )
                failed_batches.add(task.batch_index)
                fatal = True
                return
            if result.kind == "transport":
                exc = result.error or RuleModelTransportError(
                    "RULE_MODEL_TRANSPORT_ERROR"
                )
                if (
                    not stop_requested()
                    and budget.transport_retries < 1
                    and units_with_remaining_budget(task)
                    and budget.batch_attempts < budget.batch_limit
                    and budget.job_budget.has_capacity()
                ):
                    failure_code = str(
                        getattr(exc, "code", "RULE_MODEL_TRANSPORT_ERROR")
                    )
                    self._record_recovery_progress(
                        request,
                        failure_code,
                        str(exc),
                    )
                    budget.transport_retries += 1
                    budget.recovery_path.append(
                        {
                            "kind": "TRANSPORT_RETRY",
                            "failure_code": failure_code,
                            "depth": task.depth,
                            "unit_ids": [
                                unit.unit_id for unit in task.units
                            ],
                        }
                    )
                    enqueue(
                        task,
                        delay_seconds=self._transport_retry_delay(
                            request.policy,
                            attempt_number=budget.transport_retries,
                        ),
                    )
                    return
                if stop_requested():
                    interrupted_batches.add(task.batch_index)
                    return
                errors_by_index[task.batch_index] = exc
                failed_batches.add(task.batch_index)
                fatal = True
                return

            exc = result.error or RuleModelRecoverableError(
                "RULE_MODEL_RECOVERABLE_ERROR"
            )
            code = str(
                getattr(exc, "code", "RULE_MODEL_RECOVERABLE_ERROR")
            )
            if (
                isinstance(exc, RulePartialModelOutput)
                and len(task.units) > 1
            ):
                (
                    valid_units,
                    valid_outcomes,
                    failed_units,
                ) = _partial_model_output_units(task.units, exc)
                _record_deterministic_failure_attempt(
                    budget,
                    failed_units,
                    exc,
                    code,
                )
                can_retry_failed_units = bool(
                    failed_units
                    and not stop_requested()
                    and task.depth
                    < request.policy.max_split_depth
                    and budget.job_budget.has_capacity()
                    and budget.batch_attempts < budget.batch_limit
                )
                if not can_retry_failed_units:
                    record_partial_failure(task, exc)
                    return
                positions_by_id = {
                    unit.unit_id: position
                    for unit, position in zip(
                        task.units,
                        task.positions,
                    )
                }
                if valid_units:
                    candidates_by_unit: dict[
                        str,
                        list[dict[str, Any]],
                    ] = {}
                    for candidate in exc.candidates:
                        candidates_by_unit.setdefault(
                            str(candidate.get("source_unit_id") or ""),
                            [],
                        ).append(dict(candidate))
                    for valid_unit, valid_outcome in zip(
                        valid_units,
                        valid_outcomes,
                    ):
                        record_fragment(
                            _ConcurrentUnitTask(
                                batch_index=task.batch_index,
                                units=(valid_unit,),
                                positions=(
                                    positions_by_id[valid_unit.unit_id],
                                ),
                                depth=task.depth,
                                previous_context=task.previous_context,
                            ),
                            (valid_outcome,),
                            tuple(
                                candidates_by_unit.get(
                                    valid_unit.unit_id,
                                    (),
                                )
                            ),
                        )
                fallback_outcomes_by_id = {
                    outcome.unit_id: outcome
                    for outcome in self._partial_model_output_result(
                        task.units,
                        exc,
                    )[0]
                }
                retry_failed_units: list[RuleSourceUnit] = []
                for failed_unit in failed_units:
                    if not _validation_feedback_retry_allowed(
                        budget,
                        failed_unit.unit_id,
                        request.policy,
                    ):
                        record_fragment(
                            _ConcurrentUnitTask(
                                batch_index=task.batch_index,
                                units=(failed_unit,),
                                positions=(
                                    positions_by_id[failed_unit.unit_id],
                                ),
                                depth=task.depth,
                                previous_context=task.previous_context,
                            ),
                            (
                                fallback_outcomes_by_id[
                                    failed_unit.unit_id
                                ],
                            ),
                            (),
                        )
                        continue
                    budget.validation_feedback_attempts[
                        failed_unit.unit_id
                    ] = (
                        budget.validation_feedback_attempts.get(
                            failed_unit.unit_id,
                            0,
                        )
                        + 1
                    )
                    retry_failed_units.append(failed_unit)
                if retry_failed_units:
                    self._record_recovery_progress(
                        request,
                        code,
                        str(exc),
                    )
                    budget.recovery_path.append(
                        {
                            "kind": "UNIT_ISOLATION",
                            "failure_code": code,
                            "depth": task.depth,
                            "unit_ids": [
                                unit.unit_id
                                for unit in retry_failed_units
                            ],
                        }
                    )
                for failed_unit in retry_failed_units:
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=(failed_unit,),
                            positions=(
                                positions_by_id[failed_unit.unit_id],
                            ),
                            depth=task.depth + 1,
                            previous_context=_previous_unit_context(
                                task.units,
                                failed_unit.unit_id,
                                task.previous_context,
                            ),
                            max_output_tokens=task.max_output_tokens,
                            validation_feedback=(
                                _validation_feedback_message(
                                    exc,
                                    unit_id=failed_unit.unit_id,
                                    policy=request.policy,
                                    source_text=failed_unit.text,
                                )
                            ),
                        )
                    )
                finish_batch_if_done(task.batch_index)
                return
            _record_deterministic_failure_attempt(
                budget,
                task.units,
                exc,
                code,
            )
            matched_invalid_ids = _matched_schema_unit_ids(
                exc,
                task.units,
            )
            if len(task.units) > 1 and matched_invalid_ids:
                if stop_requested():
                    interrupted_batches.add(task.batch_index)
                    return
                invalid_id_set = set(matched_invalid_ids)
                invalid_units = tuple(
                    unit
                    for unit in task.units
                    if unit.unit_id in invalid_id_set
                )
                positions_by_id = {
                    unit.unit_id: position
                    for unit, position in zip(
                        task.units,
                        task.positions,
                    )
                }
                remaining_units = tuple(
                    unit
                    for unit in task.units
                    if unit.unit_id not in invalid_id_set
                )
                remaining_positions = tuple(
                    task.positions[index]
                    for index, unit in enumerate(task.units)
                    if unit.unit_id not in invalid_id_set
                )
                self._record_recovery_progress(
                    request,
                    code,
                    str(exc),
                )
                budget.recovery_path.append(
                    {
                        "kind": "SCHEMA_UNIT_ISOLATION",
                        "failure_code": code,
                        "depth": task.depth,
                        "unit_ids": list(matched_invalid_ids),
                    }
                )
                if remaining_units:
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=remaining_units,
                            positions=remaining_positions,
                            depth=task.depth + 1,
                            previous_context=task.previous_context,
                            max_output_tokens=task.max_output_tokens,
                            validation_feedback=task.validation_feedback,
                        )
                    )
                fallback_outcomes_by_id = {
                    outcome.unit_id: outcome
                    for outcome in self._batch_failure_outcomes(
                        invalid_units,
                        code,
                        str(exc),
                        split_depth=task.depth,
                        budget=budget,
                    )
                }
                retry_invalid_units: list[RuleSourceUnit] = []
                for invalid_unit in invalid_units:
                    if not _validation_feedback_retry_allowed(
                        budget,
                        invalid_unit.unit_id,
                        request.policy,
                    ):
                        record_fragment(
                            _ConcurrentUnitTask(
                                batch_index=task.batch_index,
                                units=(invalid_unit,),
                                positions=(
                                    positions_by_id[
                                        invalid_unit.unit_id
                                    ],
                                ),
                                depth=task.depth,
                                previous_context=task.previous_context,
                            ),
                            (
                                fallback_outcomes_by_id[
                                    invalid_unit.unit_id
                                ],
                            ),
                            (),
                        )
                        continue
                    budget.validation_feedback_attempts[
                        invalid_unit.unit_id
                    ] = (
                        budget.validation_feedback_attempts.get(
                            invalid_unit.unit_id,
                            0,
                        )
                        + 1
                    )
                    retry_invalid_units.append(invalid_unit)
                for invalid_unit in retry_invalid_units:
                    budget.recovery_path.append(
                        {
                            "kind": "VALIDATION_FEEDBACK_RETRY",
                            "failure_code": code,
                            "depth": task.depth,
                            "unit_ids": [invalid_unit.unit_id],
                        }
                    )
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=(invalid_unit,),
                            positions=(
                                positions_by_id[invalid_unit.unit_id],
                            ),
                            depth=task.depth + 1,
                            previous_context=_previous_unit_context(
                                task.units,
                                invalid_unit.unit_id,
                                task.previous_context,
                            ),
                            max_output_tokens=task.max_output_tokens,
                            validation_feedback=(
                                _validation_feedback_message(
                                    exc,
                                    unit_id=invalid_unit.unit_id,
                                    policy=request.policy,
                                    source_text=invalid_unit.text,
                                )
                            ),
                        )
                    )
                finish_batch_if_done(task.batch_index)
                return
            if len(task.units) > 1:
                if (
                    stop_requested()
                    or task.depth >= request.policy.max_split_depth
                    or not budget.job_budget.has_capacity()
                    or budget.batch_attempts >= budget.batch_limit
                ):
                    if stop_requested():
                        interrupted_batches.add(task.batch_index)
                    else:
                        if isinstance(exc, RulePartialModelOutput):
                            record_partial_failure(task, exc)
                        else:
                            record_terminal_failure(
                                task,
                                code,
                                str(exc),
                            )
                    return
                self._record_recovery_progress(
                    request,
                    code,
                    str(exc),
                )
                middle = (len(task.units) + 1) // 2
                recovery_kind = (
                    "TRUNCATION_SPLIT"
                    if isinstance(exc, RuleModelOutputTruncated)
                    else "SCHEMA_SPLIT"
                )
                budget.recovery_path.append(
                    {
                        "kind": recovery_kind,
                        "failure_code": code,
                        "depth": task.depth,
                        "unit_ids": [
                            unit.unit_id for unit in task.units
                        ],
                    }
                )
                left_units = task.units[:middle]
                left_positions = task.positions[:middle]
                right_units = task.units[middle:]
                right_positions = task.positions[middle:]
                enqueue(
                    _ConcurrentUnitTask(
                        batch_index=task.batch_index,
                        units=left_units,
                        positions=left_positions,
                        depth=task.depth + 1,
                        previous_context=task.previous_context,
                        max_output_tokens=task.max_output_tokens,
                        validation_feedback=task.validation_feedback,
                    )
                )
                enqueue(
                    _ConcurrentUnitTask(
                        batch_index=task.batch_index,
                        units=right_units,
                        positions=right_positions,
                        depth=task.depth + 1,
                        previous_context=task_previous_context(
                            original_batches[task.batch_index],
                            left_units,
                        ),
                        max_output_tokens=task.max_output_tokens,
                        validation_feedback=task.validation_feedback,
                    )
                )
                return

            if stop_requested():
                interrupted_batches.add(task.batch_index)
                return
            if isinstance(exc, RuleModelOutputLimitUnavailable):
                message = str(exc)
                if (
                    task.max_output_tokens
                    > request.policy.max_output_tokens
                ):
                    if (
                        not self._unit_has_deterministic_physical_rules(
                            request,
                            task.units[0],
                        )
                        and _truncation_compression_retry_allowed(
                            budget,
                            task.units[0].unit_id,
                            request.policy,
                        )
                    ):
                        budget.truncation_compression_attempts[
                            task.units[0].unit_id
                        ] = 1
                        self._record_recovery_progress(
                            request,
                            code,
                            str(exc),
                        )
                        budget.recovery_path.append(
                            {
                                "kind": "TRUNCATION_COMPRESSION_RETRY",
                                "failure_code": code,
                                "depth": task.depth,
                                "unit_ids": [task.units[0].unit_id],
                                "max_output_tokens": (
                                    request.policy.max_output_tokens
                                ),
                            }
                        )
                        enqueue(
                            _ConcurrentUnitTask(
                                batch_index=task.batch_index,
                                units=task.units,
                                positions=task.positions,
                                depth=task.depth,
                                previous_context=task.previous_context,
                                singleton_attempts=(
                                    task.singleton_attempts
                                ),
                                max_output_tokens=(
                                    request.policy.max_output_tokens
                                ),
                                validation_feedback=(
                                    _truncation_compression_feedback_message(
                                        exc
                                    )
                                ),
                            )
                        )
                        return
                    message = (
                        "模型服务不接受 16384 输出 token 重试，"
                        "已回退为隔离该来源单元并保留人工处理；"
                        + message
                    )
                record_terminal_failure(
                    task,
                    "RULE_MODEL_OUTPUT_TRUNCATED",
                    message,
                )
                return
            if isinstance(exc, RuleModelOutputTruncated):
                if (
                    not self._unit_has_deterministic_physical_rules(
                        request,
                        task.units[0],
                    )
                    and _truncation_token_retry_allowed(
                        budget,
                        task.units[0].unit_id,
                        request.policy,
                    )
                ):
                    self._record_recovery_progress(
                        request,
                        code,
                        str(exc),
                    )
                    budget.truncation_retry_attempts[
                        task.units[0].unit_id
                    ] = 1
                    budget.recovery_path.append(
                        {
                            "kind": "TRUNCATION_TOKEN_RETRY",
                            "failure_code": code,
                            "depth": task.depth,
                            "unit_ids": [task.units[0].unit_id],
                            "max_output_tokens": (
                                request.policy
                                .truncation_retry_max_output_tokens
                            ),
                        }
                    )
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=task.units,
                            positions=task.positions,
                            depth=task.depth,
                            previous_context=task.previous_context,
                            singleton_attempts=task.singleton_attempts,
                            max_output_tokens=(
                                request.policy
                                .truncation_retry_max_output_tokens
                            ),
                            validation_feedback=(
                                _truncation_feedback_message(exc)
                            ),
                        )
                    )
                    return
                record_terminal_failure(task, code, str(exc))
                return
            if code in {
                "RULE_MODEL_SCHEMA_REJECTED",
                "RULE_MODEL_OUTPUT_MALFORMED",
                "EVIDENCE_QUOTE_AMBIGUOUS",
            }:
                if (
                    not self._unit_has_deterministic_physical_rules(
                        request,
                        task.units[0],
                    )
                    and _validation_feedback_retry_allowed(
                        budget,
                        task.units[0].unit_id,
                        request.policy,
                    )
                ):
                    budget.validation_feedback_attempts[
                        task.units[0].unit_id
                    ] = (
                        budget.validation_feedback_attempts.get(
                            task.units[0].unit_id,
                            0,
                        )
                        + 1
                    )
                    self._record_recovery_progress(
                        request,
                        code,
                        str(exc),
                    )
                    budget.recovery_path.append(
                        {
                            "kind": "VALIDATION_FEEDBACK_RETRY",
                            "failure_code": code,
                            "depth": task.depth,
                            "unit_ids": [task.units[0].unit_id],
                        }
                    )
                    enqueue(
                        _ConcurrentUnitTask(
                            batch_index=task.batch_index,
                            units=task.units,
                            positions=task.positions,
                            depth=task.depth,
                            previous_context=task.previous_context,
                            singleton_attempts=task.singleton_attempts,
                            max_output_tokens=task.max_output_tokens,
                            validation_feedback=(
                                _validation_feedback_message(
                                    exc,
                                    unit_id=task.units[0].unit_id,
                                    policy=request.policy,
                                    source_text=task.units[0].text,
                                )
                            ),
                        )
                    )
                    return
                record_terminal_failure(task, code, str(exc))
                return
            if (
                not stop_requested()
                and task.singleton_attempts
                < request.policy.max_singleton_attempts
                and units_with_remaining_budget(task)
                and budget.batch_attempts < budget.batch_limit
                and budget.job_budget.has_capacity()
                and not _deterministic_failure_repeated_for_unit(
                    budget,
                    task.units[0].unit_id,
                    exc,
                    code,
                )
                and not self._unit_has_deterministic_physical_rules(
                    request,
                    task.units[0],
                )
            ):
                self._record_recovery_progress(
                    request,
                    code,
                    str(exc),
                )
                budget.recovery_path.append(
                    {
                        "kind": "SINGLETON_RETRY",
                        "failure_code": code,
                        "depth": task.depth,
                        "unit_ids": [task.units[0].unit_id],
                    }
                )
                enqueue(task)
                return
            if stop_requested():
                interrupted_batches.add(task.batch_index)
                return
            if isinstance(exc, RulePartialModelOutput):
                record_partial_failure(task, exc)
                return
            record_fragment(
                task,
                (
                    self._failure_outcome(
                        task.units[0].unit_id,
                        code,
                        str(exc),
                        attempt_count=budget.unit_attempts.get(
                            task.units[0].unit_id,
                            0,
                        ),
                        split_depth=task.depth,
                    ),
                ),
                (),
            )
            finish_batch_if_done(task.batch_index)

        for batch_index, original_batch in pending_batches:
            budgets[batch_index] = _OriginalBatchAttemptBudget(
                job_budget=job_budget,
                batch_limit=source_unit_batch_attempt_limit(
                    request.policy,
                    len(original_batch.model_units),
                ),
                unit_limit=source_unit_attempt_limit(
                    request.policy,
                    len(original_batch.model_units),
                ),
                recovery_path=[
                    dict(entry)
                    for entry in original_batch.initial_recovery_entries
                ],
            )
            if not original_batch.model_units:
                self._save_original_batch_checkpoint(
                    request,
                    original_batch,
                    global_batch_index=offset + batch_index,
                    checkpoint_store=checkpoint_store,
                    identity=identity,
                    context_sha256=context_sha256,
                    execution=execution,
                    scoped_outcomes=scoped_outcomes,
                    prefilter_observations=prefilter_observations,
                    checkpoint_lock=checkpoint_lock,
                    outcomes=(),
                    candidates=(),
                    budget=budgets[batch_index],
                )
                results[batch_index] = _OriginalBatchRun(
                    batch_index=batch_index
                )
                continue
            enqueue(
                _ConcurrentUnitTask(
                    batch_index=batch_index,
                    units=original_batch.model_units,
                    positions=tuple(
                        range(len(original_batch.model_units))
                    ),
                    depth=0,
                    previous_context=original_batch.previous_context,
                    max_output_tokens=request.policy.max_output_tokens,
                )
            )

        with ThreadPoolExecutor(
            max_workers=batch_concurrency
        ) as executor:
            while ready or delayed or running:
                now = time.monotonic()
                due = [
                    item for item in delayed if item[0] <= now
                ]
                if due:
                    due_ids = {id(task) for _, task in due}
                    delayed = [
                        item
                        for item in delayed
                        if id(item[1]) not in due_ids
                    ]
                    ready.extend(task for _, task in due)
                if stop_requested():
                    interrupted = True
                while (
                    ready
                    and len(running) < batch_concurrency
                    and not fatal
                    and not stop_requested()
                ):
                    submit_task(ready.popleft())
                if not running:
                    if fatal or stop_requested():
                        break
                    if delayed:
                        wait_seconds = max(
                            0.0,
                            min(item[0] for item in delayed)
                            - time.monotonic(),
                        )
                        if wait_seconds > 0:
                            time.sleep(min(wait_seconds, 0.25))
                        continue
                    if ready:
                        continue
                    break
                timeout = None
                if (
                    delayed
                    and not ready
                    and len(running) < batch_concurrency
                ):
                    timeout = max(
                        0.0,
                        min(item[0] for item in delayed)
                        - time.monotonic(),
                    )
                completed, _ = wait(
                    running,
                    timeout=timeout,
                    return_when=FIRST_COMPLETED,
                )
                for future in completed:
                    task = running.pop(future)
                    try:
                        result = future.result()
                    except Exception as exc:
                        result = _ConcurrentAttemptResult(
                            task=task,
                            kind="error",
                            error=exc,
                        )
                    handle_result(result)

        if stop_requested():
            interrupted = True
        return results, interrupted, errors_by_index

    def _save_original_batch_checkpoint(
        self,
        request: CharterRuleExtractionRequest,
        original_batch: _OriginalRuleUnitBatch,
        *,
        global_batch_index: int,
        checkpoint_store: RuleExtractionCheckpointStore | None,
        identity: RuleExtractionCheckpointIdentity | None,
        context_sha256: str,
        execution: CharterRuleExtractionExecutionContext | None,
        scoped_outcomes: Mapping[str, RuleUnitOutcome],
        prefilter_observations: Sequence[Mapping[str, Any]],
        checkpoint_lock: threading.Lock,
        outcomes: Sequence[RuleUnitOutcome],
        candidates: Sequence[Mapping[str, Any]],
        budget: _OriginalBatchAttemptBudget,
    ) -> None:
        if (
            checkpoint_store is None
            or execution is None
            or identity is None
        ):
            return
        checkpoint_outcomes = {
            outcome.unit_id: outcome for outcome in outcomes
        }
        for unit in original_batch.units:
            scoped = scoped_outcomes.get(unit.unit_id)
            if scoped is not None:
                checkpoint_outcomes[unit.unit_id] = scoped
        ordered_checkpoint_outcomes = []
        for unit in original_batch.units:
            outcome = checkpoint_outcomes.get(unit.unit_id)
            if outcome is None:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_OUTCOME_MISSING:"
                    + unit.unit_id
                )
            ordered_checkpoint_outcomes.append(
                self._outcome_to_checkpoint_dict(outcome)
            )
        batch_unit_ids = {
            unit.unit_id for unit in original_batch.units
        }
        checkpoint = RuleExtractionCheckpoint(
            batch_id=execution.batch_id,
            initial_batch_index=global_batch_index,
            source_revision_id=request.charter.source_revision_id,
            identity=identity,
            context_sha256=context_sha256,
            unit_ids=tuple(
                unit.unit_id for unit in original_batch.units
            ),
            outcomes=tuple(ordered_checkpoint_outcomes),
            candidates=tuple(dict(candidate) for candidate in candidates),
            attempt_count=budget.batch_attempts,
            recovery_path=tuple(budget.recovery_path),
            prefilter_observations=tuple(
                dict(observation)
                for observation in prefilter_observations
                if observation.get("unit_id") in batch_unit_ids
            ),
            clause_contexts=_clause_context_checkpoint_rows(
                original_batch.clause_contexts
            ),
            clause_context_fallbacks=tuple(
                dict(record)
                for record in original_batch.clause_context_fallbacks
            ),
        )
        with checkpoint_lock:
            checkpoint_store.save(checkpoint)

    def _original_unit_batches(
        self,
        units: tuple[RuleSourceUnit, ...],
        model_units: tuple[RuleSourceUnit, ...],
        *,
        max_units: int,
        previous_context_from_original_units: bool = False,
    ) -> tuple[_OriginalRuleUnitBatch, ...]:
        if not units:
            return ()
        if not model_units:
            return (
                _OriginalRuleUnitBatch(
                    model_units=(),
                    units=units,
                    previous_context="",
                ),
            )
        model_groups = [
            model_units[start : start + max_units]
            for start in range(0, len(model_units), max_units)
        ]
        model_ids = {unit.unit_id for unit in model_units}
        scoped_by_group: list[list[RuleSourceUnit]] = [
            [] for _ in model_groups
        ]
        seen_model_units = 0
        for unit in units:
            if unit.unit_id in model_ids:
                seen_model_units += 1
                continue
            group_index = min(
                seen_model_units // max_units,
                len(model_groups) - 1,
            )
            scoped_by_group[group_index].append(unit)
        order = {
            unit.unit_id: index
            for index, unit in enumerate(units)
        }
        batches: list[_OriginalRuleUnitBatch] = []
        previous_model_group: tuple[RuleSourceUnit, ...] = ()
        for index, model_group in enumerate(model_groups):
            members = tuple(
                sorted(
                    (*model_group, *scoped_by_group[index]),
                    key=lambda unit: order[unit.unit_id],
                )
            )
            previous_context = ""
            if (
                previous_context_from_original_units
                and model_group
                and order[model_group[0].unit_id] > 0
            ):
                previous_unit = units[
                    order[model_group[0].unit_id] - 1
                ]
                previous_context = (
                    f"{previous_unit.source_section}\n"
                    f"{previous_unit.text}"
                ).strip()[:600]
            elif previous_model_group:
                previous_unit = previous_model_group[-1]
                previous_context = (
                    f"{previous_unit.source_section}\n"
                    f"{previous_unit.text}"
                ).strip()[:600]
            batches.append(
                _OriginalRuleUnitBatch(
                    model_units=model_group,
                    units=members,
                    previous_context=previous_context,
                )
            )
            if model_group:
                previous_model_group = model_group
        return tuple(batches)

    def _original_clause_context_batches(
        self,
        *,
        revision_id: str,
        full_text: str,
        units: tuple[RuleSourceUnit, ...],
        model_units: tuple[RuleSourceUnit, ...],
        max_units: int,
        max_input_chars: int,
        grouping_version: str = CLAUSE_CONTEXT_GROUPING_VERSION_V2,
        contexts: Sequence[ClauseContext] | None = None,
    ) -> tuple[
        tuple[_OriginalRuleUnitBatch, ...],
        tuple[ClauseContextSizeFailure, ...],
    ]:
        if not units:
            return (), ()
        if max_input_chars < 1:
            raise ValueError(
                "RULE_MODEL_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
            )
        if contexts is None:
            contexts = build_clause_contexts(
                revision_id=revision_id,
                full_text=full_text,
                units=units,
                grouping_version=grouping_version,
            )
        units_by_id = {unit.unit_id: unit for unit in units}
        open_ids = {unit.unit_id for unit in model_units}
        batch_plan = plan_clause_context_batches(
            contexts,
            units_by_id=units_by_id,
            open_unit_ids=frozenset(open_ids),
            max_units=max_units,
            max_input_chars=max_input_chars,
        )
        batches: list[_OriginalRuleUnitBatch] = []
        for group in batch_plan.normal_context_groups:
            context_inputs = tuple(
                _clause_context_model_input(
                    context,
                    units_by_id=units_by_id,
                    open_ids=open_ids,
                )
                for context in group
            )
            batch_units = tuple(
                units_by_id[member.unit_id]
                for context in group
                for member in context.members
            )
            batches.append(
                _OriginalRuleUnitBatch(
                    model_units=tuple(
                        unit
                        for unit in batch_units
                        if unit.unit_id in open_ids
                    ),
                    units=batch_units,
                    previous_context="",
                    clause_contexts=context_inputs,
                )
            )

        failures: list[ClauseContextSizeFailure] = []
        for fallback in batch_plan.fallback_contexts:
            context = fallback.context
            plan = fallback.plan
            failures.extend(plan.failures)
            fallback_record = (
                clause_context_fallback_checkpoint_record(
                    context,
                    plan,
                )
            )
            fallback_records = (fallback_record,)
            request_segments = (
                (
                    (plan.parent_request,)
                    if plan.parent_request is not None
                    else ()
                )
                + plan.segments
            )
            for segment in request_segments:
                context_input = (
                    _clause_context_segment_model_input(
                        segment,
                        units_by_id=units_by_id,
                        open_ids=open_ids,
                    )
                )
                batch_units = tuple(
                    units_by_id[unit_id]
                    for unit_id in segment.owned_member_ids
                )
                batches.append(
                    _OriginalRuleUnitBatch(
                        model_units=tuple(
                            unit
                            for unit in batch_units
                            if unit.unit_id in open_ids
                        ),
                        units=batch_units,
                        previous_context="",
                        clause_contexts=(context_input,),
                        clause_context_fallbacks=fallback_records,
                    )
                )

            failed_unit_ids: list[str] = []
            seen_failed_ids: set[str] = set()
            for failure in plan.failures:
                for unit_id in failure.owned_member_ids:
                    if (
                        unit_id not in open_ids
                        or unit_id in seen_failed_ids
                    ):
                        continue
                    seen_failed_ids.add(unit_id)
                    failed_unit_ids.append(unit_id)
            if failed_unit_ids:
                batches.append(
                    _OriginalRuleUnitBatch(
                        model_units=(),
                        units=tuple(
                            units_by_id[unit_id]
                            for unit_id in failed_unit_ids
                        ),
                        previous_context="",
                        clause_context_fallbacks=fallback_records,
                    )
                )
        return tuple(batches), tuple(failures)

    def _finalize_unit_extraction(
        self,
        *,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        model_units: tuple[RuleSourceUnit, ...],
        scoped_outcomes: dict[str, RuleUnitOutcome],
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
        clause_contexts: Sequence[Any] = (),
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        original_outcomes = {
            outcome.unit_id: outcome for outcome in outcomes
        }
        for unit_id, outcome in scoped_outcomes.items():
            original_outcomes.setdefault(unit_id, outcome)
        model_unsupported_unit_ids = {
            outcome.unit_id
            for outcome in outcomes
            if outcome.disposition == "UNSUPPORTED"
            and outcome.failure_code == "RULE_MODEL_UNSUPPORTED"
        }
        outcomes, candidates = self._merge_deterministic_physical_rules(
            request,
            model_units,
            outcomes,
            candidates,
            clause_contexts=clause_contexts,
            frozen_clause_context_candidates=(
                request.frozen_clause_context_candidates
                if request.unit_ids
                else ()
            ),
        )
        outcomes, candidates = (
            self._merge_deterministic_drawing_foundation_rules(
                request,
                model_units,
                outcomes,
                candidates,
            )
        )
        outcomes, candidates = (
            self._reconcile_model_global_health_scope_outcomes(
                request=request,
                units=units,
                outcomes=outcomes,
                candidates=candidates,
                scoped_outcomes=scoped_outcomes,
                original_outcomes=original_outcomes,
                model_unsupported_unit_ids=model_unsupported_unit_ids,
            )
        )
        outcomes, candidates = self._filter_v1_excluded_rule_scopes(
            request,
            units,
            outcomes,
            candidates,
        )
        outcomes, candidates = (
            self._drop_plan_backed_subject_requirement_candidates(
                outcomes,
                candidates,
            )
        )
        outcomes = _inherit_advisory_major_scope(
            units,
            outcomes,
        )
        outcomes.extend(scoped_outcomes.values())
        order = {
            unit.unit_id: index
            for index, unit in enumerate(units)
        }
        outcomes.sort(key=lambda outcome: order[outcome.unit_id])
        candidates = [
            candidate
            for candidate in candidates
            if str(candidate.get("source_unit_id") or "")
            not in scoped_outcomes
        ]
        candidates.sort(
            key=lambda candidate: order[
                str(candidate["source_unit_id"])
            ]
        )
        return outcomes, candidates

    def _reconcile_model_global_health_scope_outcomes(
        self,
        *,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
        scoped_outcomes: dict[str, RuleUnitOutcome],
        original_outcomes: Mapping[str, RuleUnitOutcome],
        model_unsupported_unit_ids: set[str],
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        catalog = request.shared_policy_catalog or ()
        if not catalog or not model_unsupported_unit_ids:
            return outcomes, candidates
        order = {
            unit.unit_id: index
            for index, unit in enumerate(units)
        }
        replacements: dict[str, RuleUnitOutcome] = {}
        handled_parent_scopes: set[str] = set()
        for structural_group in _global_health_structural_groups(
            units,
            catalog,
        ):
            structural_ids = {
                unit.unit_id
                for unit in structural_group.structural_units
            }
            content_ids = {
                unit.unit_id
                for unit in structural_group.content_units
            }
            structural_unsupported = (
                structural_ids & model_unsupported_unit_ids
            )
            content_unsupported = (
                content_ids & model_unsupported_unit_ids
            )
            if not structural_unsupported and not content_unsupported:
                continue
            parent_scope = structural_group.group_id.removeprefix(
                "scope:"
            )
            prerequisite = self._global_health_group_prerequisite(
                structural_group.content_units,
                structural_group.match,
                group_id=structural_group.group_id,
                source_heading=structural_group.heading_unit.text,
            )
            evidence_by_unit = {
                str(item["source_unit_id"]): item
                for item in prerequisite.get("evidence") or ()
                if isinstance(item, Mapping)
            }
            if content_unsupported:
                handled_parent_scopes.add(parent_scope)
                for unit in structural_group.content_units:
                    replacements[unit.unit_id] = (
                        self._global_health_reconciled_outcome(
                            unit=unit,
                            prerequisite=prerequisite,
                            match=structural_group.match,
                            scope=structural_group.group_id,
                            evidence=evidence_by_unit[unit.unit_id],
                            previous=original_outcomes.get(
                                unit.unit_id
                            ),
                        )
                    )
            for unit in structural_group.structural_units:
                if unit.unit_id not in structural_unsupported:
                    continue
                replacements[unit.unit_id] = (
                    self._global_health_structure_outcome(
                        unit=unit,
                        group=structural_group,
                        prerequisite=prerequisite,
                        previous=original_outcomes.get(unit.unit_id),
                        reconciled=True,
                    )
                )
        groups: dict[str, list[RuleSourceUnit]] = {}
        group_meta: dict[str, tuple[str, str]] = {}
        for unit in units:
            scope = _conventional_subsection_scope(
                unit.source_section
            )
            if scope is None:
                continue
            parent_scope, ancestor_scope, subsection = scope
            groups.setdefault(parent_scope, []).append(unit)
            group_meta[parent_scope] = (
                ancestor_scope,
                subsection,
            )
        for parent_scope, group_units in groups.items():
            if len(group_units) < 2:
                continue
            if parent_scope in handled_parent_scopes:
                continue
            if not any(
                unit.unit_id in model_unsupported_unit_ids
                for unit in group_units
            ):
                continue
            ancestor_scope, subsection = group_meta[parent_scope]
            first_unit_index = min(
                order[unit.unit_id] for unit in group_units
            )
            ancestor_texts = tuple(
                unit.text
                for unit in units
                if order[unit.unit_id] < first_unit_index
                and _section_is_ancestor(
                    unit.source_section,
                    ancestor_scope,
                )
            )
            group_match = match_global_health_prerequisite_group(
                (
                    *ancestor_texts,
                    subsection,
                    *(unit.text for unit in group_units),
                ),
                catalog,
            )
            if (
                not group_match.detected
                or group_match.match is None
                or not group_match.match.detected
                or group_match.match.review_status
                not in {"VERIFIED", "PENDING_REVIEW"}
            ):
                continue
            prerequisite = self._global_health_group_prerequisite(
                tuple(group_units),
                group_match.match,
                group_id=f"scope:{parent_scope}",
                source_heading=subsection,
            )
            evidence_by_unit = {
                str(item["source_unit_id"]): item
                for item in prerequisite.get("evidence") or ()
                if isinstance(item, Mapping)
            }
            for unit in group_units:
                replacements[unit.unit_id] = (
                    self._global_health_reconciled_outcome(
                        unit=unit,
                        prerequisite=prerequisite,
                        match=group_match.match,
                        scope=parent_scope,
                        evidence=evidence_by_unit[unit.unit_id],
                        previous=original_outcomes.get(unit.unit_id),
                    )
                )
        if not replacements:
            return outcomes, candidates
        converted_ids = set(replacements)
        outcomes = [
            outcome
            for outcome in outcomes
            if outcome.unit_id not in converted_ids
        ]
        outcomes.extend(replacements.values())
        for unit_id in converted_ids:
            scoped_outcomes.pop(unit_id, None)
        candidates = [
            candidate
            for candidate in candidates
            if str(candidate.get("source_unit_id") or "")
            not in converted_ids
        ]
        return outcomes, candidates

    def _filter_v1_excluded_rule_scopes(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        policy_version = self.v1_admission_scope_policy_version
        if policy_version != V1_ADMISSION_SCOPE_POLICY_VERSION_V2:
            return outcomes, candidates
        units_by_id = {unit.unit_id: unit for unit in units}
        scope_context_parents = self._v1_scope_context_parents(units)
        scope_override_by_unit: dict[
            str,
            tuple[V1AdmissionScopeDecision, RuleSourceUnit | None],
        ] = {}
        for unit in units:
            parent = scope_context_parents.get(unit.unit_id)
            decision = classify_source_unit_v1_scope(
                unit.text,
                policy_version=policy_version,
                context_text=(
                    parent.text if parent is not None else ""
                ),
            )
            if decision.decision == V1_SCOPE_OUT_OF_SCOPE:
                scope_override_by_unit[unit.unit_id] = (
                    decision,
                    parent,
                )
        filtered_candidates: list[dict[str, Any]] = []
        removed_by_unit: dict[str, list[str]] = {}
        removed_reason_by_unit: dict[str, str] = {}
        affected_units: set[str] = set()
        for candidate in candidates:
            source_unit_id = str(
                candidate.get("source_unit_id") or ""
            )
            normalized_rule = candidate.get("normalized_rule")
            unit = units_by_id.get(source_unit_id)
            if not isinstance(normalized_rule, Mapping) or unit is None:
                filtered_candidates.append(candidate)
                continue
            if source_unit_id in scope_override_by_unit:
                continue
            result = filter_rule_v1_scope(
                normalized_rule,
                policy_version=policy_version,
            )
            if result.removed_scope_names:
                affected_units.add(source_unit_id)
                removed = removed_by_unit.setdefault(
                    source_unit_id,
                    [],
                )
                for name in result.removed_scope_names:
                    if name and name not in removed:
                        removed.append(name)
                if result.exclusion_reason_code:
                    removed_reason_by_unit.setdefault(
                        source_unit_id,
                        result.exclusion_reason_code,
                    )
            if result.rule is None:
                continue
            if not result.removed_scope_names:
                filtered_candidates.append(candidate)
                continue
            rebuilt_rule = dict(result.rule)
            rebuilt_rule.pop("scope", None)
            rebuilt_rule.pop("v1_scope_exclusions", None)
            exclusions = v1_scope_exclusion_records(
                result,
                policy_version=policy_version,
            )
            if exclusions:
                rebuilt_rule["v1_scope_exclusions"] = exclusions
            rebuilt = self._candidate_for_rule(
                request,
                unit,
                rebuilt_rule,
            )
            rebuilt["source_priority"] = candidate.get(
                "source_priority"
            )
            filtered_candidates.append(rebuilt)

        candidates_by_unit: dict[str, list[dict[str, Any]]] = {}
        for candidate in filtered_candidates:
            candidates_by_unit.setdefault(
                str(candidate.get("source_unit_id") or ""),
                [],
            ).append(candidate)

        filtered_outcomes: list[RuleUnitOutcome] = []
        for outcome in outcomes:
            scope_override = scope_override_by_unit.get(
                outcome.unit_id
            )
            if scope_override is not None:
                decision, parent = scope_override
                filtered_outcomes.append(
                    RuleUnitOutcome(
                        unit_id=outcome.unit_id,
                        disposition="OUT_OF_V1_SCOPE",
                        rules=(),
                        evidence=(),
                        review_note=(
                            decision.review_note
                            or (
                                "该来源单元属于 V1 不支持的艺术类、"
                                "体育类或定向类招生范围，已跳过。"
                            )
                        ),
                        failure_code="",
                        failure_message="",
                        attempt_count=outcome.attempt_count,
                        split_depth=outcome.split_depth,
                        advisories=(),
                        global_health_prerequisites=(),
                        disposition_source=policy_version,
                        normalization_events=(
                            *outcome.normalization_events,
                            {
                                "kind": (
                                    V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT
                                ),
                                "policy_version": policy_version,
                                "stage": "POST_EXTRACTION_FALLBACK",
                                "reason_code": decision.reason_code,
                                "excluded_domains": list(
                                    decision.excluded_domains
                                ),
                                "excluded_major_names": list(
                                    decision.excluded_major_names
                                ),
                                "scope_context_unit_id": (
                                    parent.unit_id
                                    if parent is not None
                                    else ""
                                ),
                                "art_special_major_roster_version": (
                                    ART_SPECIAL_MAJOR_ROSTER_VERSION
                                ),
                            },
                        ),
                    )
                )
                continue
            unit_candidates = candidates_by_unit.get(
                outcome.unit_id,
                [],
            )
            remaining_rules = tuple(
                dict(candidate["normalized_rule"])
                for candidate in unit_candidates
                if isinstance(candidate.get("normalized_rule"), dict)
            )
            filtered_advisories = []
            advisories_changed = False
            for advisory in outcome.advisories:
                filtered_advisory = filter_advisory_v1_scope(
                    advisory,
                    policy_version=policy_version,
                )
                if filtered_advisory is None:
                    advisories_changed = True
                    continue
                if filtered_advisory != dict(advisory):
                    advisories_changed = True
                filtered_advisories.append(filtered_advisory)
            if advisories_changed:
                affected_units.add(outcome.unit_id)
            if outcome.unit_id not in affected_units:
                filtered_outcomes.append(outcome)
                continue

            remaining_advisories = tuple(filtered_advisories)
            disposition = outcome.disposition
            review_note = outcome.review_note
            failure_code = outcome.failure_code
            failure_message = outcome.failure_message
            if (
                disposition in {"RULE", "ADVISORY"}
                and not remaining_rules
                and not remaining_advisories
            ):
                disposition = "OUT_OF_V1_SCOPE"
                review_note = (
                    "该来源单元仅包含 V1 不支持的艺术类或定向类招生"
                    "范围，已跳过。"
                )
                failure_code = ""
                failure_message = ""
            elif disposition == "RULE" and not remaining_rules:
                disposition = (
                    "ADVISORY" if remaining_advisories else (
                        "OUT_OF_V1_SCOPE"
                    )
                )
            elif disposition == "ADVISORY" and not remaining_advisories:
                disposition = "RULE" if remaining_rules else (
                    "OUT_OF_V1_SCOPE"
                )
            evidence = tuple(
                dict(item)
                for rule in remaining_rules
                for item in rule.get("evidence") or ()
                if isinstance(item, Mapping)
            )
            removed_names = removed_by_unit.get(outcome.unit_id, [])
            normalization_events = (
                *outcome.normalization_events,
                {
                    "kind": V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT,
                    "policy_version": policy_version,
                    "art_special_major_roster_version": (
                        ART_SPECIAL_MAJOR_ROSTER_VERSION
                    ),
                    "removed_scope_names": list(removed_names),
                    "reason_code": removed_reason_by_unit.get(
                        outcome.unit_id,
                        "",
                    ),
                },
            )
            filtered_outcomes.append(
                RuleUnitOutcome(
                    unit_id=outcome.unit_id,
                    disposition=disposition,
                    rules=remaining_rules,
                    evidence=evidence,
                    review_note=review_note,
                    failure_code=failure_code,
                    failure_message=failure_message,
                    attempt_count=outcome.attempt_count,
                    split_depth=outcome.split_depth,
                    advisories=remaining_advisories,
                    global_health_prerequisites=(
                        outcome.global_health_prerequisites
                    ),
                    disposition_source=(
                        policy_version
                        if disposition == "OUT_OF_V1_SCOPE"
                        else outcome.disposition_source
                    ),
                    normalization_events=normalization_events,
                )
            )
        return filtered_outcomes, filtered_candidates

    def _checkpoint_identity(
        self,
        request: CharterRuleExtractionRequest,
        execution: CharterRuleExtractionExecutionContext,
        snapshot: str,
    ) -> RuleExtractionCheckpointIdentity:
        return RuleExtractionCheckpointIdentity(
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            prompt_key=request.policy.prompt_key,
            prompt_version=request.policy.prompt_version,
            schema_key=request.policy.schema_key,
            schema_version=request.policy.schema_version,
            model_id=execution.model_id,
            extraction_skill_sha256=sha256_text(
                request.policy.extraction_skill
            ),
            rollout_policy_version=execution.rollout_policy_version,
            unitization_version=request.policy.unitization_version,
            hard_cue_inventory_version=(
                request.policy.hard_cue_inventory_version
            ),
            max_units_per_request=(
                request.policy.max_units_per_request
            ),
        )

    def _checkpoint_context_sha256(
        self,
        request: CharterRuleExtractionRequest,
    ) -> str:
        return sha256_json(
            _checkpoint_jsonable(
                {
                    "plan_rows": [
                        dict(row) for row in request.plan.rows
                    ],
                    "binding_deferred_reason": (
                        request.plan.binding_deferred_reason
                    ),
                    "province_adapter": (
                        request.plan.province_adapter
                    ),
                    "profile_fields": request.policy.profile_fields,
                    "feedback_context": (
                        request.policy.feedback_context
                    ),
                }
            )
        )

    def _load_checkpoint_map(
        self,
        store: RuleExtractionCheckpointStore,
        *,
        batch_id: str,
        identity: RuleExtractionCheckpointIdentity,
        context_sha256: str,
        original_batches: tuple[_OriginalRuleUnitBatch, ...],
        offset: int,
    ) -> dict[int, RuleExtractionCheckpoint]:
        expected = {
            offset + index: tuple(
                unit.unit_id for unit in batch.units
            )
            for index, batch in enumerate(original_batches)
        }
        expected_contexts = {
            offset + index: _clause_context_checkpoint_rows(
                batch.clause_contexts
            )
            for index, batch in enumerate(original_batches)
        }
        expected_fallbacks = {
            offset + index: tuple(
                dict(record)
                for record in batch.clause_context_fallbacks
            )
            for index, batch in enumerate(original_batches)
        }
        loaded: dict[int, RuleExtractionCheckpoint] = {}
        for checkpoint in store.load_batch(batch_id):
            if checkpoint.identity != identity:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_IDENTITY_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            expected_unit_ids = expected.get(
                checkpoint.initial_batch_index
            )
            if expected_unit_ids is None:
                continue
            if checkpoint.context_sha256 != context_sha256:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_CONTEXT_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            if checkpoint.unit_ids != expected_unit_ids:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_UNITS_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            if _checkpoint_jsonable(
                checkpoint.clause_contexts
            ) != _checkpoint_jsonable(
                expected_contexts.get(
                    checkpoint.initial_batch_index,
                    (),
                )
            ):
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_CONTEXTS_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            if _checkpoint_jsonable(
                checkpoint.clause_context_fallbacks
            ) != _checkpoint_jsonable(
                expected_fallbacks.get(
                    checkpoint.initial_batch_index,
                    (),
                )
            ):
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_FALLBACKS_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            loaded[checkpoint.initial_batch_index] = checkpoint
        return loaded

    def _outcome_to_checkpoint_dict(
        self,
        outcome: RuleUnitOutcome,
    ) -> dict[str, Any]:
        return {
            "unit_id": outcome.unit_id,
            "disposition": outcome.disposition,
            "rules": [dict(rule) for rule in outcome.rules],
            "evidence": [
                dict(evidence) for evidence in outcome.evidence
            ],
            "review_note": outcome.review_note,
            "failure_code": outcome.failure_code,
            "failure_message": outcome.failure_message,
            "attempt_count": outcome.attempt_count,
            "split_depth": outcome.split_depth,
            "disposition_source": outcome.disposition_source,
            "advisories": [
                dict(advisory) for advisory in outcome.advisories
            ],
            "global_health_prerequisites": [
                dict(prerequisite)
                for prerequisite in outcome.global_health_prerequisites
            ],
            "normalization_events": [
                dict(event)
                for event in outcome.normalization_events
            ],
        }

    def _outcome_from_checkpoint(
        self,
        raw: Mapping[str, Any],
    ) -> RuleUnitOutcome:
        return RuleUnitOutcome(
            unit_id=str(raw.get("unit_id") or ""),
            disposition=str(raw.get("disposition") or ""),
            rules=tuple(
                dict(rule)
                for rule in (raw.get("rules") or [])
                if isinstance(rule, Mapping)
            ),
            evidence=tuple(
                dict(evidence)
                for evidence in (raw.get("evidence") or [])
                if isinstance(evidence, Mapping)
            ),
            review_note=str(raw.get("review_note") or ""),
            failure_code=str(raw.get("failure_code") or ""),
            failure_message=str(raw.get("failure_message") or ""),
            attempt_count=int(raw.get("attempt_count") or 0),
            split_depth=int(raw.get("split_depth") or 0),
            disposition_source=str(
                raw.get("disposition_source") or ""
            ),
            advisories=tuple(
                dict(advisory)
                for advisory in (raw.get("advisories") or [])
                if isinstance(advisory, Mapping)
            ),
            global_health_prerequisites=tuple(
                dict(prerequisite)
                for prerequisite in (
                    raw.get("global_health_prerequisites") or []
                )
                if isinstance(prerequisite, Mapping)
            ),
            normalization_events=tuple(
                dict(event)
                for event in (raw.get("normalization_events") or [])
                if isinstance(event, Mapping)
            ),
        )

    def _interrupted_result(
        self,
        *,
        request: CharterRuleExtractionRequest,
        source_units: RuleSourceUnitSet,
        cue_inventory: HardCueInventory,
        snapshot: str,
        original_batch_count: int,
        prefilter_observations: list[dict[str, Any]] | None = None,
    ) -> CharterRuleExtractionResult:
        return CharterRuleExtractionResult(
            source_revision_id=request.charter.source_revision_id,
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            source_units=source_units,
            hard_cue_inventory=cue_inventory,
            parsed_chunk_count=0,
            candidates=(),
            source_unit_count=len(source_units.units),
            interrupted=True,
            original_batch_count=original_batch_count,
            prefilter_observations=tuple(
                prefilter_observations or ()
            ),
        )

    def _merge_deterministic_drawing_foundation_rules(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        field_key = "aptitude.drawing_foundation"
        if field_key not in request.policy.profile_fields:
            return outcomes, candidates
        outcome_by_unit = {
            outcome.unit_id: outcome for outcome in outcomes
        }
        candidates_by_unit: dict[str, list[dict[str, Any]]] = {}
        for candidate in candidates:
            candidates_by_unit.setdefault(
                str(candidate.get("source_unit_id") or ""),
                [],
            ).append(candidate)
        merged: list[dict[str, Any]] = []
        for unit in units:
            match = re.search(
                r"报考(?P<major>[^，。；;]{2,30}?)专业的考生"
                r"[，,]?(?:需要|需|必须|须)(?:有|具备)?绘画基础",
                unit.text,
            )
            if match is None:
                merged.extend(candidates_by_unit.get(unit.unit_id, []))
                continue
            major_name = match.group("major").strip()
            if not major_name:
                merged.extend(candidates_by_unit.get(unit.unit_id, []))
                continue
            rule = {
                "rule_key": (
                    "drawing_foundation_"
                    + sha256_text(major_name)[:16]
                ),
                "rule_type": "OTHER_HARD",
                "scope_basis": "NAMED_MAJORS",
                "major_names": [major_name],
                "required_profile_fields": [field_key],
                "expression": {
                    "op": "NEQ",
                    "field": field_key,
                    "value": "CONFIRMED",
                },
                "reason_code": "DRAWING_FOUNDATION_REQUIRED",
                "evidence": [
                    {
                        "source_unit_id": unit.unit_id,
                        "quote": match.group(0),
                        "role": "CONDITION",
                        "start_offset": match.start(),
                        "end_offset": match.end(),
                        "quote_sha256": sha256_text(match.group(0)),
                        "source_unit_sha256": unit.text_sha256,
                    },
                    {
                        "source_unit_id": unit.unit_id,
                        "quote": match.group(0),
                        "role": "MAJOR_SCOPE",
                        "start_offset": match.start(),
                        "end_offset": match.end(),
                        "quote_sha256": sha256_text(match.group(0)),
                        "source_unit_sha256": unit.text_sha256,
                    },
                ],
            }
            candidate = self._candidate_for_rule(request, unit, rule)
            candidate["source_priority"] = SOURCE_PRIORITY_DETERMINISTIC
            existing = [
                item
                for item in candidates_by_unit.get(unit.unit_id, [])
                if (
                    (item.get("normalized_rule") or {}).get("expression")
                    or {}
                ).get("field")
                != field_key
            ]
            unit_candidates = [*existing, candidate]
            merged.extend(unit_candidates)
            outcome = outcome_by_unit[unit.unit_id]
            rules = tuple(
                dict(item["normalized_rule"])
                for item in unit_candidates
                if isinstance(item.get("normalized_rule"), dict)
            )
            evidence = tuple(
                dict(item)
                for rule_item in rules
                for item in rule_item.get("evidence") or ()
                if isinstance(item, Mapping)
            )
            outcome_by_unit[unit.unit_id] = RuleUnitOutcome(
                unit_id=outcome.unit_id,
                disposition="RULE",
                rules=rules,
                evidence=evidence,
                review_note=(
                    "确定性绘画基础规则命中，已覆盖模型漏抽。"
                ),
                failure_code="",
                failure_message="",
                attempt_count=outcome.attempt_count,
                split_depth=outcome.split_depth,
                advisories=outcome.advisories,
                disposition_source=outcome.disposition_source,
                normalization_events=outcome.normalization_events,
            )
        order = {unit.unit_id: index for index, unit in enumerate(units)}
        merged.sort(
            key=lambda candidate: (
                order[str(candidate.get("source_unit_id") or "")],
                int(candidate.get("source_priority") or 0),
                str(candidate.get("candidate_id") or ""),
            )
        )
        return (
            [outcome_by_unit[unit.unit_id] for unit in units],
            merged,
        )

    def _drop_plan_backed_subject_requirement_candidates(
        self,
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        filtered_candidates = [
            candidate
            for candidate in candidates
            if not _rule_has_subject_match(candidate.get("normalized_rule"))
        ]
        outcome_by_unit = {
            outcome.unit_id: outcome for outcome in outcomes
        }
        for unit_id, outcome in list(outcome_by_unit.items()):
            remaining_rules = tuple(
                rule
                for rule in outcome.rules
                if not _rule_has_subject_match(rule)
            )
            if len(remaining_rules) == len(outcome.rules):
                continue
            evidence = tuple(
                dict(item)
                for rule in remaining_rules
                for item in rule.get("evidence") or ()
                if isinstance(item, Mapping)
            )
            disposition = outcome.disposition
            review_note = outcome.review_note
            if disposition == "RULE" and not remaining_rules:
                disposition = "NOT_RELEVANT"
                review_note = (
                    "3+1+2 选科要求由招生计划执行，"
                    "不属于章程规则抽取范围。"
                )
            outcome_by_unit[unit_id] = RuleUnitOutcome(
                unit_id=outcome.unit_id,
                disposition=disposition,
                rules=remaining_rules,
                evidence=evidence,
                review_note=review_note,
                failure_code=outcome.failure_code,
                failure_message=outcome.failure_message,
                attempt_count=outcome.attempt_count,
                split_depth=outcome.split_depth,
                advisories=outcome.advisories,
                disposition_source=outcome.disposition_source,
                normalization_events=outcome.normalization_events,
            )
        return (
            [outcome_by_unit[outcome.unit_id] for outcome in outcomes],
            filtered_candidates,
        )

    def _merge_deterministic_physical_rules(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        outcomes: list[RuleUnitOutcome],
        candidates: list[dict[str, Any]],
        *,
        clause_contexts: Sequence[Any] = (),
        frozen_clause_context_candidates: Sequence[
            Mapping[str, Any]
        ] = (),
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        outcome_by_unit = {
            outcome.unit_id: outcome for outcome in outcomes
        }
        contexts_by_unit: dict[str, Any] = {}
        contexts_by_id: dict[str, Any] = {}
        context_member_ids: dict[str, set[str]] = {}
        for context in clause_contexts:
            if (
                str(
                    getattr(context, "grouping_version", "") or ""
                )
                != CLAUSE_CONTEXT_GROUPING_VERSION_V3
            ):
                continue
            context_id = str(
                getattr(context, "context_id", "") or ""
            )
            contexts_by_id[context_id] = context
            members = {
                str(member.unit_id)
                for member in getattr(context, "members", ()) or ()
                if str(getattr(member, "unit_id", "") or "")
            }
            context_member_ids[context_id] = members
            for unit_id in members:
                existing = contexts_by_unit.get(unit_id)
                if (
                    existing is not None
                    and str(existing.context_id) != context_id
                ):
                    raise ValueError(
                        "CLAUSE_CONTEXT_UNIT_ASSIGNMENT_DUPLICATE:"
                        + unit_id
                    )
                if (
                    existing is None
                    or len(str(context.text))
                    > len(str(existing.text))
                ):
                    contexts_by_unit[unit_id] = context
        candidates_by_unit: dict[str, list[dict[str, Any]]] = {}
        for candidate in candidates:
            candidates_by_unit.setdefault(
                str(candidate.get("source_unit_id") or ""),
                [],
            ).append(candidate)
        requested_unit_ids = {
            unit.unit_id for unit in units
        }
        frozen_context_candidates = [
            deepcopy(dict(candidate))
            for candidate in frozen_clause_context_candidates
            if isinstance(candidate, Mapping)
            and str(candidate.get("source_unit_id") or "")
            and str(candidate.get("source_unit_id") or "")
            not in requested_unit_ids
            and isinstance(
                candidate.get("normalized_rule"),
                Mapping,
            )
        ]
        deterministic_by_unit = {
            unit.unit_id: self._deterministic_physical_candidates(
                request,
                unit,
                units,
                frozen_context_text=(
                    str(contexts_by_unit[unit.unit_id].text)
                    if unit.unit_id in contexts_by_unit
                    else ""
                ),
            )
            for unit in units
        }
        all_deterministic = [
            candidate
            for values in deterministic_by_unit.values()
            for candidate in values
        ]
        merged: list[dict[str, Any]] = []
        for unit in units:
            deterministic = deterministic_by_unit[unit.unit_id]
            model_candidates = candidates_by_unit.get(unit.unit_id, [])
            if not deterministic:
                merged.extend(model_candidates)
                continue
            context = contexts_by_unit.get(unit.unit_id)
            context_members = (
                context_member_ids.get(
                    str(getattr(context, "context_id", "") or ""),
                    set(),
                )
                if context is not None
                else set()
            )
            inheritance_targets = (
                [
                    candidate
                    for candidate in (
                        *all_deterministic,
                        *candidates,
                        *frozen_context_candidates,
                    )
                    if str(
                        candidate.get("source_unit_id") or ""
                    )
                    in context_members
                ]
                if context is not None
                else all_deterministic
            )
            unit_candidates = physical.hybridize_physical_scope_candidates(
                model_candidates,
                deterministic,
                plan_rows=[
                    dict(row) for row in request.plan.rows
                ],
                province_adapter=request.plan.province_adapter,
                inheritance_targets=inheritance_targets,
                defer_plan_binding=(
                    self.semantic_identity_version
                    in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
                ),
                defer_inherited_scope_resolution=bool(
                    contexts_by_id
                ),
                suppress_plan_category_variants=(
                    self.clause_context_grouping_version
                    == CLAUSE_CONTEXT_GROUPING_VERSION_V3
                ),
            )
            unit_candidates = (
                physical.suppress_conflicting_llm_physical_candidates(
                    unit_candidates,
                    deterministic,
                )
            )
            for candidate in unit_candidates:
                normalized_rule = candidate.get("normalized_rule")
                if (
                    not isinstance(normalized_rule, dict)
                    or "major_scope_status" not in normalized_rule
                ):
                    continue
                candidate["scope_compilation"] = (
                    self._deterministic_scope_compilation(
                        request,
                        normalized_rule,
                    )
                )
                semantic_template = derive_candidate_rule_template(
                    {
                        "university_id": request.charter.university_id,
                        "application_year": (
                            request.charter.application_year
                        ),
                        "source_revision_id": (
                            request.charter.source_revision_id
                        ),
                        "source_unit_id": unit.unit_id,
                        "text_sha256": unit.text_sha256,
                    },
                    normalized_rule,
                    [dict(row) for row in request.plan.rows],
                    compiled_offers=list(
                        candidate["scope_compilation"].get("offers")
                        or ()
                    ),
                )
                if semantic_template is not None:
                    candidate["rule_template_semantic"] = (
                        semantic_template
                    )
                if (
                    self.semantic_identity_version
                    in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
                    and candidate.get("compile_status") != "NEEDS_REVIEW"
                ) or (
                    self.semantic_identity_version
                    not in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
                    and candidate["scope_compilation"]["status"]
                    == "COMPILED"
                    and candidate.get("compile_status") != "NEEDS_REVIEW"
                ):
                    candidate["compile_status"] = "VALID"
                    candidate["requires_manual_review"] = False
                else:
                    candidate["compile_status"] = "NEEDS_REVIEW"
                    candidate["requires_manual_review"] = True
                    diagnostics = (
                        candidate["scope_compilation"].get(
                            "diagnostics"
                        )
                        or [{}]
                    )
                    candidate["compile_reason"] = "; ".join(
                        value
                        for value in (
                            str(candidate.get("compile_reason") or ""),
                            str(
                                diagnostics[0].get("code")
                                or "HYBRID_MAJOR_SCOPE_INCOMPLETE"
                            ),
                        )
                        if value
                    )[:2000]
            merged.extend(unit_candidates)
            outcome = outcome_by_unit[unit.unit_id]
            rules = tuple(
                dict(candidate["normalized_rule"])
                for candidate in unit_candidates
                if isinstance(candidate.get("normalized_rule"), dict)
            )
            evidence = tuple(
                dict(item)
                for rule in rules
                for item in rule.get("evidence") or ()
                if isinstance(item, Mapping)
            )
            recovery_events = list(outcome.normalization_events)
            disposition_source = outcome.disposition_source
            if rules and outcome.disposition != "RULE":
                disposition_source = (
                    DETERMINISTIC_PHYSICAL_RULE_DISPOSITION_SOURCE
                )
                recovery_events.append(
                    {
                        "kind": (
                            DETERMINISTIC_PHYSICAL_RULE_RECOVERY
                        ),
                        "model_disposition": outcome.disposition,
                        "failure_code": outcome.failure_code,
                        "rule_keys": sorted(
                            {
                                str(
                                    rule.get("rule_key") or ""
                                )
                                for rule in rules
                                if str(
                                    rule.get("rule_key") or ""
                                )
                            }
                        ),
                    }
                )
            outcome_by_unit[unit.unit_id] = RuleUnitOutcome(
                unit_id=outcome.unit_id,
                disposition="RULE" if rules else outcome.disposition,
                rules=rules,
                evidence=evidence,
                review_note=(
                    outcome.review_note
                    or "确定性体检规则命中，已覆盖模型漏抽。"
                ),
                failure_code="" if rules else outcome.failure_code,
                failure_message="" if rules else outcome.failure_message,
                attempt_count=outcome.attempt_count,
                split_depth=outcome.split_depth,
                advisories=outcome.advisories,
                disposition_source=disposition_source,
                normalization_events=tuple(recovery_events),
            )
        order = {unit.unit_id: index for index, unit in enumerate(units)}
        if contexts_by_id:
            units_by_id = {
                unit.unit_id: unit
                for unit in (
                    request.source_units.units
                    if request.source_units is not None
                    else units
                )
            }
            scope_candidates = [
                *merged,
                *frozen_context_candidates,
            ]
            for context_id, context in contexts_by_id.items():
                member_ids = tuple(
                    str(member.unit_id)
                    for member in getattr(context, "members", ()) or ()
                )
                closure_events = close_context_scope_inheritance(
                    scope_candidates,
                    context_id=context_id,
                    member_ids=member_ids,
                    units_by_id=units_by_id,
                )
                for unit_id, events in closure_events.items():
                    if unit_id not in outcome_by_unit:
                        continue
                    outcome = outcome_by_unit[unit_id]
                    unit_candidates = [
                        candidate
                        for candidate in merged
                        if str(
                            candidate.get("source_unit_id") or ""
                        )
                        == unit_id
                    ]
                    for candidate in unit_candidates:
                        normalized_rule = candidate.get(
                            "normalized_rule"
                        )
                        if not isinstance(normalized_rule, dict):
                            continue
                        if "major_scope_status" in normalized_rule:
                            candidate["scope_compilation"] = (
                                self._deterministic_scope_compilation(
                                    request,
                                    normalized_rule,
                                )
                            )
                        else:
                            candidate["scope_compilation"] = (
                                self._compile_scope(
                                    request,
                                    normalized_rule,
                                )
                            )
                        unit = units_by_id[unit_id]
                        semantic_template = (
                            derive_candidate_rule_template(
                                {
                                    "university_id": (
                                        request.charter.university_id
                                    ),
                                    "application_year": (
                                        request.charter.application_year
                                    ),
                                    "source_revision_id": (
                                        request.charter.source_revision_id
                                    ),
                                    "source_unit_id": unit.unit_id,
                                    "text_sha256": unit.text_sha256,
                                },
                                normalized_rule,
                                [
                                    dict(row)
                                    for row in request.plan.rows
                                ],
                                compiled_offers=list(
                                    candidate[
                                        "scope_compilation"
                                    ].get("offers")
                                    or ()
                                ),
                            )
                        )
                        if semantic_template is not None:
                            candidate["rule_template_semantic"] = (
                                semantic_template
                            )
                    rules = tuple(
                        dict(candidate["normalized_rule"])
                        for candidate in unit_candidates
                        if isinstance(
                            candidate.get("normalized_rule"), dict
                        )
                    )
                    evidence = tuple(
                        dict(item)
                        for rule in rules
                        for item in rule.get("evidence") or ()
                        if isinstance(item, Mapping)
                    )
                    outcome_by_unit[unit_id] = replace(
                        outcome,
                        disposition=(
                            "RULE" if rules else outcome.disposition
                        ),
                        rules=rules,
                        evidence=evidence,
                        normalization_events=(
                            *outcome.normalization_events,
                            *events,
                        ),
                    )
        merged.sort(
            key=lambda candidate: (
                order[str(candidate.get("source_unit_id") or "")],
                int(candidate.get("source_priority") or 0),
                str(candidate.get("candidate_id") or ""),
            )
        )
        return (
            [outcome_by_unit[unit.unit_id] for unit in units],
            merged,
        )

    def _deterministic_physical_candidates(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
        all_units: tuple[RuleSourceUnit, ...] = (),
        *,
        frozen_context_text: str = "",
    ) -> list[dict[str, Any]]:
        province = (
            request.charter.provinces[0]
            if len(request.charter.provinces) == 1
            else ""
        )
        batch = (
            request.charter.batches[0]
            if len(request.charter.batches) == 1
            else ""
        )
        units = list(
            all_units
            or (
                request.source_units.units
                if request.source_units is not None
                else ()
            )
        )
        unit_index = next(
            (
                index
                for index, candidate in enumerate(units)
                if candidate.unit_id == unit.unit_id
            ),
            -1,
        )
        physical_context = [unit.text]

        def physical_context_sibling(
            previous: RuleSourceUnit,
        ) -> bool:
            current_section = unit.source_section.strip()
            previous_section = previous.source_section.strip()
            if current_section == previous_section:
                return True
            current_parts = [
                part.strip()
                for part in current_section.split(">")
                if part.strip()
            ]
            previous_parts = [
                part.strip()
                for part in previous_section.split(">")
                if part.strip()
            ]
            if (
                len(current_parts) < 2
                or len(previous_parts) < 2
                or current_parts[:-1] != previous_parts[:-1]
            ):
                return False
            numbered_leaf = (
                r"^(?:\d+|[一二三四五六七八九十百千零〇两]+)"
                r"[、.．](?:\s*\S.*)?$|"
                r"^[（(](?:\d+|[一二三四五六七八九十百千零〇两]+)"
                r"[）)](?:\s*\S.*)?$"
            )
            return bool(
                re.match(numbered_leaf, current_parts[-1])
                and re.match(numbered_leaf, previous_parts[-1])
            )

        if (
            not frozen_context_text
            and unit_index > 0
            and re.search(
            r"色弱|色盲|色觉|不能准确识别|显示器",
            unit.text,
            )
        ):
            current_section = unit.source_section.strip()
            for previous in reversed(units[:unit_index]):
                if not physical_context_sibling(previous):
                    break
                if not re.search(
                    r"色弱|色盲|色觉|不能准确识别|显示器",
                    previous.text,
                ):
                    if previous.source_section.strip() == current_section:
                        break
                    continue
                physical_context.insert(0, previous.text)
        chunk = {
            "doc_id": request.charter.document_id,
            "source_unit_id": unit.unit_id,
            "source_revision_id": request.charter.source_revision_id,
            "section_path": unit.source_section,
            "source_section": unit.source_section,
            "text": unit.text,
            "text_sha256": unit.text_sha256,
            "province": province,
            "batch": batch,
            "application_year": request.charter.application_year,
            "university_id": request.charter.university_id,
        }
        analysis_text = (
            frozen_context_text
            or "\n".join(physical_context)
        )
        school_level_plan_independent = (
            self.complete_clause_contexts
            and self.clause_context_grouping_version
            == CLAUSE_CONTEXT_GROUPING_VERSION_V3
        )
        candidates = derive_physical_restriction_candidates(
            chunk=chunk,
            plan_rows=(
                []
                if school_level_plan_independent
                else [dict(row) for row in request.plan.rows]
            ),
            province_adapter=(
                None
                if school_level_plan_independent
                else request.plan.province_adapter
            ),
            analysis_text=analysis_text,
        )
        physical_templates = derive_physical_rule_templates(
            {
                **chunk,
                "chunk_id": unit.unit_id,
                "text": analysis_text,
            }
        )
        current_text = unit.text
        if frozen_context_text:
            allowed_reasons = [
                {
                    "COLOR_WEAK": "COLOR_WEAK_",
                    "COLOR_BLIND": "COLOR_BLIND_",
                    "IMPAIRED": "COLOR_DISCRIMINATION_",
                }[value]
                for value in physical.primary_color_condition_values(
                    current_text
                )
            ]
        else:
            has_weak = bool(
                re.search(r"色弱|轻度色觉异常", current_text)
            )
            has_blind = bool(
                re.search(
                    r"色盲|色觉异常II度|色觉异常Ⅱ度",
                    current_text,
                )
            )
            has_discrimination = bool(
                re.search(
                    r"不能准确识别|能准确识别|显示器",
                    current_text,
                )
            )
            multiple_conditions = (
                sum(
                    (
                        has_weak,
                        has_blind,
                        has_discrimination,
                    )
                )
                > 1
                or len(
                    [
                        line
                        for line in current_text.splitlines()
                        if line.strip()
                    ]
                )
                > 1
                or len(
                    re.findall(
                        r"(?m)^\s*[0-9]{1,3}[.、]",
                        current_text,
                    )
                )
                > 1
            )
            if multiple_conditions:
                allowed_reasons = [
                    prefix
                    for enabled, prefix in (
                        (has_weak, "COLOR_WEAK_"),
                        (has_blind, "COLOR_BLIND_"),
                        (
                            has_discrimination,
                            "COLOR_DISCRIMINATION_",
                        ),
                    )
                    if enabled
                ]
            elif has_discrimination:
                allowed_reasons = ["COLOR_DISCRIMINATION_"]
            elif has_blind:
                allowed_reasons = ["COLOR_BLIND_"]
            elif has_weak:
                allowed_reasons = ["COLOR_WEAK_"]
            else:
                allowed_reasons = []
        if frozen_context_text:
            candidates = [
                candidate
                for candidate in candidates
                if any(
                    str(
                        (
                            candidate.get("normalized_rule")
                            if isinstance(
                                candidate.get("normalized_rule"),
                                Mapping,
                            )
                            else {}
                        ).get("reason_code")
                        or ""
                    ).startswith(reason)
                    for reason in allowed_reasons
                )
            ]
        elif allowed_reasons:
            candidates = [
                candidate
                for candidate in candidates
                if any(
                    str(
                        (
                            candidate.get("normalized_rule")
                            if isinstance(
                                candidate.get("normalized_rule"),
                                Mapping,
                            )
                            else {}
                        ).get("reason_code")
                        or ""
                    ).startswith(reason)
                    for reason in allowed_reasons
                )
            ]
        for candidate in candidates:
            normalized_rule = candidate.get("normalized_rule")
            if not isinstance(normalized_rule, dict):
                continue
            expression = normalized_rule.get("expression")
            condition_value = (
                str(expression.get("value") or "")
                if isinstance(expression, Mapping)
                else ""
            )
            quote = self._physical_evidence_quote(
                unit.text,
                condition_value,
            )
            quote = physical._exact_source_substring(
                unit.text,
                quote,
            )
            if not quote:
                continue
            start = unit.text.index(quote)
            evidence = {
                "source_unit_id": unit.unit_id,
                "quote": quote,
                "role": "MAJOR_SCOPE",
                "start_offset": start,
                "end_offset": start + len(quote),
                "quote_sha256": sha256_text(quote),
                "source_unit_sha256": unit.text_sha256,
            }
            conditions = [
                {
                    "source_unit_id": unit.unit_id,
                    "quote": quote,
                    "role": role,
                    "start_offset": start,
                    "end_offset": start + len(quote),
                    "quote_sha256": sha256_text(quote),
                    "source_unit_sha256": unit.text_sha256,
                }
                for role in ("CONDITION", "MAJOR_SCOPE")
            ]
            normalized_rule["evidence"] = conditions
            norm_scope_items = normalized_rule.get("major_scope_items")
            if isinstance(norm_scope_items, list):
                for item in norm_scope_items:
                    if not isinstance(item, dict):
                        continue
                    item["evidence"] = [
                        {
                            **evidence,
                            "role": (
                                "EXCEPTION"
                                if item.get("relation") == "EXCLUDED"
                                else "MAJOR_SCOPE"
                            ),
                        }
                    ]
            normalized_rule["scope_basis"] = "NAMED_MAJORS"
            template = next(
                (
                    item
                    for item in physical_templates
                    if item.get("expression")
                    == normalized_rule.get("expression")
                ),
                None,
            )
            if template is not None:
                candidate["rule_template_semantic"] = dict(template)
            candidate["source_unit_id"] = unit.unit_id
            candidate.pop("chunk_id", None)
            candidate["source_priority"] = SOURCE_PRIORITY_DETERMINISTIC
            candidate["scope_compilation"] = (
                self._deterministic_scope_compilation(
                    request,
                    normalized_rule,
                )
            )
            school_level_scope_deferred = (
                not request.plan.rows
                and request.plan.province_adapter is None
                and self.semantic_identity_version
                in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
                and candidate.get("compile_status") != "NEEDS_REVIEW"
            )
            if (
                candidate["scope_compilation"]["status"] == "COMPILED"
                or school_level_scope_deferred
            ):
                candidate["compile_status"] = "VALID"
                candidate["requires_manual_review"] = False
            else:
                candidate["compile_status"] = "NEEDS_REVIEW"
                candidate["requires_manual_review"] = True
        return candidates

    def _unit_has_deterministic_physical_rules(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
    ) -> bool:
        source_units = (
            request.source_units.units
            if request.source_units is not None
            else (unit,)
        )
        return bool(
            self._deterministic_physical_candidates(
                request,
                unit,
                source_units,
            )
        )

    def _deterministic_scope_compilation(
        self,
        request: CharterRuleExtractionRequest,
        normalized_rule: Mapping[str, Any],
    ) -> dict[str, Any]:
        scope = normalized_rule.get("scope")
        scope = scope if isinstance(scope, Mapping) else {}
        codes = {
            str(value)
            for value in scope.get("major_codes") or ()
            if str(value)
        }
        category = str(scope.get("category") or "")
        batch = str(scope.get("batch") or "")
        if codes:
            rows = [
                row
                for row in request.plan.rows
                if str(row.get("major_code") or "") in codes
                and (
                    not category
                    or str(row.get("category") or "") == category
                )
                and (
                    not batch
                    or str(row.get("batch") or "") == batch
                )
            ]
        elif (
            self.complete_clause_contexts
            and self.clause_context_grouping_version
            == CLAUSE_CONTEXT_GROUPING_VERSION_V3
        ):
            rows = physical._matched_plan_rows(
                [
                    str(name)
                    for name in normalized_rule.get("major_names")
                    or ()
                ],
                [dict(row) for row in request.plan.rows],
                request.plan.province_adapter,
            )
        else:
            rows = []
        offers = sorted(
            (
                {
                    "province": str(row.get("province") or ""),
                    "application_year": int(
                        row.get("year")
                        or row.get("application_year")
                        or 0
                    ),
                    "category": str(row.get("category") or ""),
                    "batch": str(row.get("batch") or ""),
                    "major_group": str(row.get("major_group") or ""),
                    "major_code": str(row.get("major_code") or ""),
                    "major_name": str(row.get("major_name") or ""),
                    "major_note": str(row.get("major_note") or ""),
                }
                for row in rows
            ),
            key=lambda offer: tuple(str(value) for value in offer.values()),
        )
        matched_codes = {
            str(offer["major_code"]) for offer in offers
        }
        status = (
            "COMPILED"
            if (
                (codes and matched_codes == codes)
                or (not codes and bool(offers))
            )
            else "NEEDS_REVIEW"
        )
        return {
            "scope_basis": "NAMED_MAJORS",
            "source_major_names": [
                str(offer["major_name"]) for offer in offers
            ],
            "status": status,
            "offers": offers,
            "matches": [],
            "missing_major_names": sorted(codes - matched_codes),
            "ambiguous_major_names": [],
            "diagnostics": [
                {
                    "code": (
                        "DETERMINISTIC_PHYSICAL_SCOPE_COMPILED"
                        if status == "COMPILED"
                        else "DETERMINISTIC_PHYSICAL_SCOPE_INCOMPLETE"
                    )
                }
            ],
            "adapter_version": (
                request.plan.province_adapter.adapter_version
                if request.plan.province_adapter
                else ""
            ),
            "adapter_sha256": (
                request.plan.province_adapter.adapter_sha256
                if request.plan.province_adapter
                else ""
            ),
            "plan_snapshot_sha256": "",
            "dependency_sha256": _json_digest(
                {
                    "scope": dict(scope),
                    "offers": offers,
                }
            ),
        }

    @staticmethod
    def _physical_evidence_quote(
        text: str,
        condition_value: str = "",
    ) -> str:
        markers_by_value = {
            "COLOR_WEAK": ("色弱", "轻度色觉异常"),
            "COLOR_BLIND": (
                "色盲",
                "色觉异常II度",
                "色觉异常Ⅱ度",
            ),
            "IMPAIRED": (
                "不能准确识别",
                "不能准确在显示器上识别",
                "能准确识别",
            ),
        }
        markers = markers_by_value.get(condition_value, ("色弱", "色盲"))
        for line in physical._logical_rule_lines(text):
            if not any(marker in line for marker in markers):
                continue
            line = line.strip()
            if "\n" in line:
                line = line.rsplit("\n", 1)[-1].strip()
            normalized = re.sub(
                r"^[（(][一二三四五六七八九十0-9]+[）)]\s*",
                "",
                line,
            )
            if "不招收" in normalized or "不录取" in normalized:
                normalized = re.sub(
                    r"^\s*[0-9]{1,3}[.、]\s*",
                    "",
                    normalized,
                )
            return normalized
        return ""

    def _extract_batch(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        snapshot: str,
        *,
        depth: int,
        previous_context: str,
        budget: _OriginalBatchAttemptBudget,
        max_output_tokens: int | None = None,
        validation_feedback: str = "",
        clause_contexts: tuple[
            RuleModelClauseContextInput, ...
        ] = (),
        strict_unit_contract: bool = False,
    ) -> tuple[
        list[RuleUnitOutcome],
        list[dict[str, Any]],
        _OriginalBatchAttemptBudget,
    ]:
        singleton_attempts = 0
        resolved_max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else request.policy.max_output_tokens
        )
        resolved_validation_feedback = validation_feedback
        while True:
            if budget.batch_attempts >= budget.batch_limit:
                return (
                    self._batch_failure_outcomes(
                        units,
                        "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                        "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                        split_depth=depth,
                        budget=budget,
                    ),
                    [],
                    budget,
                )
            exhausted_units = tuple(
                unit
                for unit in units
                if budget.unit_attempts.get(unit.unit_id, 0)
                >= budget.unit_limit
            )
            if exhausted_units:
                exhausted_outcomes = self._batch_failure_outcomes(
                    exhausted_units,
                    "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                    "RULE_MODEL_BATCH_ATTEMPT_LIMIT",
                    split_depth=depth,
                    budget=budget,
                )
                remaining_units = tuple(
                    unit for unit in units if unit not in exhausted_units
                )
                if not remaining_units:
                    return exhausted_outcomes, [], budget
                remaining_outcomes, remaining_candidates, budget = (
                    self._extract_batch(
                        request,
                        remaining_units,
                        snapshot,
                        depth=depth,
                        previous_context=previous_context,
                        budget=budget,
                        max_output_tokens=resolved_max_output_tokens,
                        validation_feedback=resolved_validation_feedback,
                        clause_contexts=clause_contexts,
                        strict_unit_contract=strict_unit_contract,
                    )
                )
                return (
                    exhausted_outcomes + remaining_outcomes,
                    remaining_candidates,
                    budget,
                )
            self._raise_if_stopped(request)
            job_attempt = budget.job_budget.reserve()
            if job_attempt is None:
                return (
                    self._batch_failure_outcomes(
                        units,
                        "RULE_MODEL_ATTEMPT_LIMIT",
                        "RULE_MODEL_ATTEMPT_LIMIT",
                        split_depth=depth,
                        budget=budget,
                    ),
                    [],
                    budget,
                )
            if len(units) == 1:
                singleton_attempts += 1
            budget.batch_attempts += 1
            for unit in units:
                budget.unit_attempts[unit.unit_id] = (
                    budget.unit_attempts.get(unit.unit_id, 0) + 1
                )
            self._record_call_started(request)
            try:
                outcomes, candidates = self._extract_complete_batch(
                    request,
                    units,
                    snapshot,
                    depth=depth,
                    attempt_count=job_attempt,
                    unit_attempts=budget.unit_attempts,
                    previous_context=previous_context,
                    max_output_tokens=resolved_max_output_tokens,
                    validation_feedback=resolved_validation_feedback,
                    clause_contexts=clause_contexts,
                )
                return outcomes, candidates, budget
            except RuleModelTransportError as exc:
                if (
                    budget.transport_retries >= 1
                    or not self._batch_can_attempt(units, budget)
                    or not budget.job_budget.has_capacity()
                ):
                    raise
                failure_code = str(
                    getattr(
                        exc,
                        "code",
                        "RULE_MODEL_TRANSPORT_ERROR",
                    )
                )
                self._record_recovery_progress(
                    request,
                    failure_code,
                    str(exc),
                )
                budget.transport_retries += 1
                budget.recovery_path.append(
                    {
                        "kind": "TRANSPORT_RETRY",
                        "failure_code": failure_code,
                        "depth": depth,
                        "unit_ids": [unit.unit_id for unit in units],
                    }
                )
                delay = self._transport_retry_delay(
                    request.policy,
                    attempt_number=budget.transport_retries,
                )
                if delay > 0:
                    time.sleep(delay)
                continue
            except RuleModelRecoverableError as exc:
                code = str(getattr(exc, "code", "RULE_MODEL_RECOVERABLE_ERROR"))
                if strict_unit_contract and (
                    isinstance(exc, RuleUnitSetMismatch)
                    or code
                    in {
                        "RULE_UNIT_UNKNOWN",
                        "RULE_UNIT_LOCKED",
                    }
                ):
                    raise
                if (
                    isinstance(exc, RulePartialModelOutput)
                    and len(units) > 1
                ):
                    (
                        _valid_units,
                        valid_outcomes,
                        failed_units,
                    ) = _partial_model_output_units(units, exc)
                    _record_deterministic_failure_attempt(
                        budget,
                        failed_units,
                        exc,
                        code,
                    )
                    can_retry_failed_units = bool(
                        failed_units
                        and depth < request.policy.max_split_depth
                        and budget.job_budget.has_capacity()
                        and budget.batch_attempts < budget.batch_limit
                    )
                    if can_retry_failed_units:
                        outcomes_by_id = {
                            outcome.unit_id: outcome
                            for outcome in valid_outcomes
                        }
                        fallback_outcomes_by_id = {
                            outcome.unit_id: outcome
                            for outcome in self._partial_model_output_result(
                                units,
                                exc,
                            )[0]
                        }
                        merged_candidates = list(exc.candidates)
                        retry_failed_unit_ids = {
                            unit.unit_id
                            for unit in failed_units
                            if _validation_feedback_retry_allowed(
                                budget,
                                unit.unit_id,
                                request.policy,
                            )
                        }
                        if retry_failed_unit_ids:
                            self._record_recovery_progress(
                                request,
                                code,
                                str(exc),
                            )
                            budget.recovery_path.append(
                                {
                                    "kind": "UNIT_ISOLATION",
                                    "failure_code": code,
                                    "depth": depth,
                                    "unit_ids": [
                                        unit.unit_id
                                        for unit in failed_units
                                        if unit.unit_id
                                        in retry_failed_unit_ids
                                    ],
                                }
                            )
                        for failed_unit in failed_units:
                            if (
                                failed_unit.unit_id
                                not in retry_failed_unit_ids
                            ):
                                outcomes_by_id[failed_unit.unit_id] = (
                                    fallback_outcomes_by_id[
                                        failed_unit.unit_id
                                    ]
                                )
                                continue
                            budget.validation_feedback_attempts[
                                failed_unit.unit_id
                            ] = (
                                budget.validation_feedback_attempts.get(
                                    failed_unit.unit_id,
                                    0,
                                )
                                + 1
                            )
                            (
                                retry_outcomes,
                                retry_candidates,
                                budget,
                            ) = self._extract_batch(
                                request,
                                (failed_unit,),
                                snapshot,
                                depth=depth + 1,
                                previous_context=_previous_unit_context(
                                    units,
                                    failed_unit.unit_id,
                                    previous_context,
                                ),
                                budget=budget,
                                max_output_tokens=resolved_max_output_tokens,
                                validation_feedback=(
                                    _validation_feedback_message(
                                        exc,
                                        unit_id=failed_unit.unit_id,
                                        policy=request.policy,
                                        source_text=failed_unit.text,
                                    )
                                ),
                                clause_contexts=clause_contexts,
                                strict_unit_contract=strict_unit_contract,
                            )
                            outcomes_by_id.update(
                                {
                                    outcome.unit_id: outcome
                                    for outcome in retry_outcomes
                                }
                            )
                            merged_candidates.extend(retry_candidates)
                        ordered_outcomes = tuple(
                            outcomes_by_id[unit.unit_id]
                            for unit in units
                            if unit.unit_id in outcomes_by_id
                        )
                        if len(ordered_outcomes) == len(units):
                            return (
                                ordered_outcomes,
                                merged_candidates,
                                budget,
                            )
                    partial_outcomes, partial_candidates = (
                        self._partial_model_output_result(units, exc)
                    )
                    return (
                        partial_outcomes,
                        partial_candidates,
                        budget,
                    )
                _record_deterministic_failure_attempt(
                    budget,
                    units,
                    exc,
                    code,
                )
                matched_invalid_ids = _matched_schema_unit_ids(
                    exc,
                    units,
                )
                if len(units) > 1 and matched_invalid_ids:
                    invalid_id_set = set(matched_invalid_ids)
                    invalid_units = tuple(
                        unit
                        for unit in units
                        if unit.unit_id in invalid_id_set
                    )
                    remaining_units = tuple(
                        unit
                        for unit in units
                        if unit.unit_id not in invalid_id_set
                    )
                    fallback_failures_by_id = {
                        unit.unit_id: self._failure_outcome(
                            unit.unit_id,
                            code,
                            str(exc),
                            attempt_count=budget.unit_attempts.get(
                                unit.unit_id,
                                0,
                            ),
                            split_depth=depth,
                        )
                        for unit in invalid_units
                    }
                    outcomes_by_id: dict[str, RuleUnitOutcome] = {}
                    merged_candidates: list[dict[str, Any]] = []
                    if remaining_units:
                        self._record_recovery_progress(
                            request,
                            code,
                            str(exc),
                        )
                        budget.recovery_path.append(
                            {
                                "kind": "SCHEMA_UNIT_ISOLATION",
                                "failure_code": code,
                                "depth": depth,
                                "unit_ids": list(
                                    matched_invalid_ids
                                ),
                            }
                        )
                        (
                            remaining_outcomes,
                            remaining_candidates,
                            budget,
                        ) = self._extract_batch(
                            request,
                            remaining_units,
                            snapshot,
                            depth=depth + 1,
                            previous_context=previous_context,
                            budget=budget,
                            max_output_tokens=resolved_max_output_tokens,
                            validation_feedback=resolved_validation_feedback,
                            clause_contexts=clause_contexts,
                            strict_unit_contract=strict_unit_contract,
                        )
                        outcomes_by_id.update(
                            {
                                outcome.unit_id: outcome
                                for outcome in remaining_outcomes
                            }
                        )
                        merged_candidates.extend(remaining_candidates)
                    for invalid_unit in invalid_units:
                        if not _validation_feedback_retry_allowed(
                            budget,
                            invalid_unit.unit_id,
                            request.policy,
                        ):
                            outcomes_by_id[invalid_unit.unit_id] = (
                                fallback_failures_by_id[
                                    invalid_unit.unit_id
                                ]
                            )
                            continue
                        budget.validation_feedback_attempts[
                            invalid_unit.unit_id
                        ] = (
                            budget.validation_feedback_attempts.get(
                                invalid_unit.unit_id,
                                0,
                            )
                            + 1
                        )
                        self._record_recovery_progress(
                            request,
                            code,
                            str(exc),
                        )
                        budget.recovery_path.append(
                            {
                                "kind": "VALIDATION_FEEDBACK_RETRY",
                                "failure_code": code,
                                "depth": depth,
                                "unit_ids": [
                                    invalid_unit.unit_id
                                ],
                            }
                        )
                        (
                            retry_outcomes,
                            retry_candidates,
                            budget,
                        ) = self._extract_batch(
                            request,
                            (invalid_unit,),
                            snapshot,
                            depth=depth + 1,
                            previous_context=_previous_unit_context(
                                units,
                                invalid_unit.unit_id,
                                previous_context,
                            ),
                            budget=budget,
                            max_output_tokens=(
                                resolved_max_output_tokens
                            ),
                            validation_feedback=(
                                _validation_feedback_message(
                                    exc,
                                    unit_id=invalid_unit.unit_id,
                                    policy=request.policy,
                                    source_text=invalid_unit.text,
                                )
                            ),
                            clause_contexts=clause_contexts,
                            strict_unit_contract=strict_unit_contract,
                        )
                        outcomes_by_id.update(
                            {
                                outcome.unit_id: outcome
                                for outcome in retry_outcomes
                            }
                        )
                        merged_candidates.extend(retry_candidates)
                    return (
                        tuple(
                            outcomes_by_id[
                                unit.unit_id
                            ]
                            for unit in units
                        ),
                        merged_candidates,
                        budget,
                    )
                if len(units) > 1:
                    if (
                        depth >= request.policy.max_split_depth
                        or not budget.job_budget.has_capacity()
                        or budget.batch_attempts >= budget.batch_limit
                    ):
                        if isinstance(exc, RulePartialModelOutput):
                            partial_outcomes, partial_candidates = (
                                self._partial_model_output_result(
                                    units,
                                    exc,
                                )
                            )
                            return (
                                partial_outcomes,
                                partial_candidates,
                                budget,
                            )
                        return (
                            self._batch_failure_outcomes(
                                units,
                                code,
                                str(exc),
                                split_depth=depth,
                                budget=budget,
                            ),
                            [],
                            budget,
                        )
                    self._record_recovery_progress(
                        request,
                        code,
                        str(exc),
                    )
                    middle = (len(units) + 1) // 2
                    recovery_kind = (
                        "TRUNCATION_SPLIT"
                        if isinstance(exc, RuleModelOutputTruncated)
                        else "SCHEMA_SPLIT"
                    )
                    budget.recovery_path.append(
                        {
                            "kind": recovery_kind,
                            "failure_code": code,
                            "depth": depth,
                            "unit_ids": [
                                unit.unit_id for unit in units
                            ],
                        }
                    )
                    left_outcomes, left_candidates, budget = (
                        self._extract_batch(
                            request,
                            units[:middle],
                            snapshot,
                            depth=depth + 1,
                            previous_context=previous_context,
                            budget=budget,
                            max_output_tokens=resolved_max_output_tokens,
                            validation_feedback=resolved_validation_feedback,
                            clause_contexts=clause_contexts,
                            strict_unit_contract=strict_unit_contract,
                        )
                    )
                    right_outcomes, right_candidates, budget = (
                        self._extract_batch(
                            request,
                            units[middle:],
                            snapshot,
                            depth=depth + 1,
                            previous_context=(
                                f"{units[middle - 1].source_section}\n"
                                f"{units[middle - 1].text}"
                            ).strip()[:600],
                            budget=budget,
                            max_output_tokens=resolved_max_output_tokens,
                            validation_feedback=resolved_validation_feedback,
                            clause_contexts=clause_contexts,
                            strict_unit_contract=strict_unit_contract,
                        )
                    )
                    return (
                        left_outcomes + right_outcomes,
                        left_candidates + right_candidates,
                        budget,
                    )
                if isinstance(exc, RuleModelOutputLimitUnavailable):
                    message = str(exc)
                    if (
                        resolved_max_output_tokens
                        > request.policy.max_output_tokens
                    ):
                        if (
                            not self._unit_has_deterministic_physical_rules(
                                request,
                                units[0],
                            )
                            and _truncation_compression_retry_allowed(
                                budget,
                                units[0].unit_id,
                                request.policy,
                            )
                        ):
                            budget.truncation_compression_attempts[
                                units[0].unit_id
                            ] = 1
                            self._record_recovery_progress(
                                request,
                                code,
                                str(exc),
                            )
                            budget.recovery_path.append(
                                {
                                    "kind": (
                                        "TRUNCATION_COMPRESSION_RETRY"
                                    ),
                                    "failure_code": code,
                                    "depth": depth,
                                    "unit_ids": [units[0].unit_id],
                                    "max_output_tokens": (
                                        request.policy.max_output_tokens
                                    ),
                                }
                            )
                            resolved_max_output_tokens = (
                                request.policy.max_output_tokens
                            )
                            resolved_validation_feedback = (
                                _truncation_compression_feedback_message(
                                    exc
                                )
                            )
                            continue
                        message = (
                            "模型服务不接受 16384 输出 token 重试，"
                            "已回退为隔离该来源单元并保留人工处理；"
                            + message
                        )
                    return (
                        [
                            self._failure_outcome(
                                units[0].unit_id,
                                "RULE_MODEL_OUTPUT_TRUNCATED",
                                message,
                                attempt_count=budget.unit_attempts.get(
                                    units[0].unit_id,
                                    0,
                                ),
                                split_depth=depth,
                            )
                        ],
                        [],
                        budget,
                    )
                if isinstance(exc, RuleModelOutputTruncated):
                    if (
                        not self._unit_has_deterministic_physical_rules(
                            request,
                            units[0],
                        )
                        and _truncation_token_retry_allowed(
                            budget,
                            units[0].unit_id,
                            request.policy,
                        )
                    ):
                        self._record_recovery_progress(
                            request,
                            code,
                            str(exc),
                        )
                        budget.truncation_retry_attempts[
                            units[0].unit_id
                        ] = 1
                        budget.recovery_path.append(
                            {
                                "kind": "TRUNCATION_TOKEN_RETRY",
                                "failure_code": code,
                                "depth": depth,
                                "unit_ids": [units[0].unit_id],
                                "max_output_tokens": (
                                    request.policy
                                    .truncation_retry_max_output_tokens
                                ),
                            }
                        )
                        resolved_max_output_tokens = (
                            request.policy
                            .truncation_retry_max_output_tokens
                        )
                        resolved_validation_feedback = (
                            _truncation_feedback_message(exc)
                        )
                        continue
                    return (
                        [
                            self._failure_outcome(
                                units[0].unit_id,
                                code,
                                str(exc),
                                attempt_count=budget.unit_attempts.get(
                                    units[0].unit_id,
                                    0,
                                ),
                                split_depth=depth,
                            )
                        ],
                        [],
                        budget,
                    )
                if code in {
                    "RULE_MODEL_SCHEMA_REJECTED",
                    "RULE_MODEL_OUTPUT_MALFORMED",
                    "EVIDENCE_QUOTE_AMBIGUOUS",
                }:
                    if (
                        not self._unit_has_deterministic_physical_rules(
                            request,
                            units[0],
                        )
                        and _validation_feedback_retry_allowed(
                            budget,
                            units[0].unit_id,
                            request.policy,
                        )
                    ):
                        budget.validation_feedback_attempts[
                            units[0].unit_id
                        ] = (
                            budget.validation_feedback_attempts.get(
                                units[0].unit_id,
                                0,
                            )
                            + 1
                        )
                        self._record_recovery_progress(
                            request,
                            code,
                            str(exc),
                        )
                        budget.recovery_path.append(
                            {
                                "kind": "VALIDATION_FEEDBACK_RETRY",
                                "failure_code": code,
                                "depth": depth,
                                "unit_ids": [units[0].unit_id],
                            }
                        )
                        resolved_validation_feedback = (
                            _validation_feedback_message(
                                exc,
                                unit_id=units[0].unit_id,
                                policy=request.policy,
                                source_text=units[0].text,
                            )
                        )
                        continue
                    return (
                        [
                            self._failure_outcome(
                                units[0].unit_id,
                                code,
                                str(exc),
                                attempt_count=budget.unit_attempts.get(
                                    units[0].unit_id,
                                    0,
                                ),
                                split_depth=depth,
                            )
                        ],
                        [],
                        budget,
                    )
                if (
                    singleton_attempts
                    < request.policy.max_singleton_attempts
                    and self._batch_can_attempt(units, budget)
                    and budget.job_budget.has_capacity()
                    and not _deterministic_failure_repeated_for_unit(
                        budget,
                        units[0].unit_id,
                        exc,
                        code,
                    )
                    and not self._unit_has_deterministic_physical_rules(
                        request,
                        units[0],
                    )
                ):
                    self._record_recovery_progress(
                        request,
                        code,
                        str(exc),
                    )
                    budget.recovery_path.append(
                        {
                            "kind": "SINGLETON_RETRY",
                            "failure_code": code,
                            "depth": depth,
                            "unit_ids": [units[0].unit_id],
                        }
                    )
                    continue
                if isinstance(exc, RulePartialModelOutput):
                    partial_outcomes, partial_candidates = (
                        self._partial_model_output_result(
                            units,
                            exc,
                        )
                    )
                    return partial_outcomes, partial_candidates, budget
                return (
                    [
                        self._failure_outcome(
                            units[0].unit_id,
                            code,
                            str(exc),
                            attempt_count=budget.unit_attempts.get(
                                units[0].unit_id,
                                0,
                            ),
                            split_depth=depth,
                        )
                    ],
                    [],
                    budget,
                )
            finally:
                self._record_call_finished(request)

    @staticmethod
    def _batch_can_attempt(
        units: tuple[RuleSourceUnit, ...],
        budget: _OriginalBatchAttemptBudget,
    ) -> bool:
        if budget.batch_attempts >= budget.batch_limit:
            return False
        return all(
            budget.unit_attempts.get(unit.unit_id, 0)
            < budget.unit_limit
            for unit in units
        )

    def _batch_failure_outcomes(
        self,
        units: tuple[RuleSourceUnit, ...],
        code: str,
        message: str,
        *,
        split_depth: int,
        budget: _OriginalBatchAttemptBudget,
    ) -> list[RuleUnitOutcome]:
        return [
            self._failure_outcome(
                unit.unit_id,
                code,
                message,
                attempt_count=budget.unit_attempts.get(
                    unit.unit_id,
                    0,
                ),
                split_depth=split_depth,
            )
            for unit in units
        ]

    @staticmethod
    def _transport_retry_delay(
        policy: CharterRuleExtractionPolicy,
        *,
        attempt_number: int,
    ) -> float:
        backoff = policy.transport_retry_backoff_seconds
        jitter_ratio = policy.transport_retry_jitter_ratio
        if backoff < 0:
            raise ValueError("RULE_MODEL_TRANSPORT_BACKOFF_INVALID")
        if jitter_ratio < 0:
            raise ValueError("RULE_MODEL_TRANSPORT_JITTER_INVALID")
        base = backoff * (2 ** max(0, attempt_number - 1))
        return base + random.uniform(0, base * jitter_ratio)

    @staticmethod
    def _raise_if_stopped(
        request: CharterRuleExtractionRequest,
    ) -> None:
        execution = request.execution
        if (
            execution is not None
            and execution.stop_event is not None
            and execution.stop_event.is_set()
        ):
            raise _ExtractionStopped()

    @staticmethod
    def _record_call_started(
        request: CharterRuleExtractionRequest,
    ) -> None:
        execution = request.execution
        if (
            execution is None
            or execution.progress_reporter is None
        ):
            return
        execution.progress_reporter.record_call_started(
            batch_id=execution.batch_id,
        )

    @staticmethod
    def _record_call_finished(
        request: CharterRuleExtractionRequest,
    ) -> None:
        execution = request.execution
        if (
            execution is None
            or execution.progress_reporter is None
        ):
            return
        execution.progress_reporter.record_call_finished(
            batch_id=execution.batch_id,
        )

    @staticmethod
    def _record_recovery_progress(
        request: CharterRuleExtractionRequest,
        failure_code: str,
        failure_message: str,
    ) -> None:
        execution = request.execution
        if (
            execution is None
            or execution.progress_reporter is None
        ):
            return
        execution.progress_reporter.record_recovery(
            batch_id=execution.batch_id,
            failure_code=failure_code,
            failure_message=failure_message[:1000],
        )

    def _extract_complete_batch(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        snapshot: str,
        *,
        depth: int,
        attempt_count: int,
        unit_attempts: Mapping[str, int],
        previous_context: str,
        max_output_tokens: int | None = None,
        validation_feedback: str = "",
        clause_contexts: tuple[
            RuleModelClauseContextInput, ...
        ] = (),
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        selected_clause_contexts = _clause_contexts_for_units(
            clause_contexts,
            units,
        )
        model_units = []
        previous_context = previous_context[-600:]
        for unit in units:
            model_units.append(
                RuleModelUnitInput(
                    unit_id=unit.unit_id,
                    rule_group_id=unit.clause_group_id,
                    section_path=unit.source_section,
                    unit_type=unit.unit_type,
                    text=unit.text,
                    text_sha256=unit.text_sha256,
                    context_text=(
                        ""
                        if selected_clause_contexts
                        else previous_context
                    ),
                )
            )
            previous_context = unit.text[:600]
        request_identity: dict[str, Any] = {
            "snapshot": snapshot,
            "policy": request.policy.version,
            "unit_ids": [unit.unit_id for unit in units],
        }
        if selected_clause_contexts:
            request_identity["context_ids"] = [
                context.context_id
                for context in selected_clause_contexts
            ]
        if request.policy.feedback_context:
            request_identity["feedback_context_sha256"] = (
                sha256_text(request.policy.feedback_context)
            )
        request_id = _json_digest(request_identity)
        output = request.rule_model.extract_units(
            RuleModelBatchRequest(
                request_id=request_id,
                attempt_index=attempt_count,
                source_snapshot_sha256=snapshot,
                school_name=request.charter.school_name,
                application_year=request.charter.application_year,
                units=tuple(model_units),
                profile_fields=request.policy.profile_fields,
                # 学校级规则抽取只处理原文条件和专业范围语义；省份计划
                # 绑定必须留到规则集投影阶段。
                candidate_plan_text="",
                extraction_skill=request.policy.extraction_skill,
                prompt_key=request.policy.prompt_key,
                prompt_version=request.policy.prompt_version,
                schema_key=request.policy.schema_key,
                schema_version=request.policy.schema_version,
                feedback_context=request.policy.feedback_context,
                validation_feedback=validation_feedback,
                max_tokens=(
                    max_output_tokens
                    if max_output_tokens is not None
                    else request.policy.max_output_tokens
                ),
                clause_contexts=selected_clause_contexts,
            )
        )
        locked_unit_ids = frozenset(
            member.unit_id
            for context in selected_clause_contexts
            for member in context.members
            if member.state == "LOCKED"
        )
        return self._validated_output(
            request,
            units,
            output,
            attempt_count=attempt_count,
            unit_attempts=unit_attempts,
            split_depth=depth,
            locked_unit_ids=locked_unit_ids,
            clause_contexts=selected_clause_contexts,
        )

    def _failure_outcome(
        self,
        unit_id: str,
        code: str,
        message: str,
        *,
        attempt_count: int,
        split_depth: int,
    ) -> RuleUnitOutcome:
        return RuleUnitOutcome(
            unit_id=unit_id,
            disposition="UNSUPPORTED",
            rules=(),
            evidence=(),
            review_note=message,
            failure_code=code,
            failure_message=message,
            attempt_count=attempt_count,
            split_depth=split_depth,
        )

    def _partial_model_output_result(
        self,
        units: Sequence[RuleSourceUnit],
        partial: RulePartialModelOutput,
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        valid_by_id = {
            outcome.unit_id: outcome for outcome in partial.outcomes
        }
        failures_by_id = {
            failure[0]: failure for failure in partial.failures
        }
        outcomes: list[RuleUnitOutcome] = []
        for unit in units:
            valid = valid_by_id.get(unit.unit_id)
            if valid is not None:
                outcomes.append(valid)
                continue
            failure = failures_by_id.get(unit.unit_id)
            if failure is None:
                outcomes.append(
                    self._failure_outcome(
                        unit.unit_id,
                        partial.code,
                        str(partial),
                        attempt_count=0,
                        split_depth=0,
                    )
                )
                continue
            outcomes.append(
                self._failure_outcome(
                    unit.unit_id,
                    failure[1],
                    failure[2],
                    attempt_count=failure[3],
                    split_depth=failure[4],
                )
            )
        return outcomes, list(partial.candidates)

    def _validated_output(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        output: Mapping[str, Any],
        *,
        attempt_count: int,
        unit_attempts: Mapping[str, int] | None = None,
        split_depth: int,
        locked_unit_ids: frozenset[str] = frozenset(),
        clause_contexts: Sequence[
            RuleModelClauseContextInput
        ] = (),
    ) -> tuple[list[RuleUnitOutcome], list[dict[str, Any]]]:
        if not isinstance(output, Mapping):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: output must be an object"
            )
        raw_units = output.get("units")
        if not isinstance(raw_units, list):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: units must be an array"
            )
        requested_by_id = {unit.unit_id: unit for unit in units}
        evidence_units_by_unit = _clause_context_evidence_units(
            clause_contexts,
            requested_by_id,
        )
        seen: set[str] = set()
        for raw_unit in raw_units:
            if not isinstance(raw_unit, Mapping):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: unit must be an object"
                )
            unit_id = str(raw_unit.get("unit_id") or "")
            if not unit_id:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: unit_id is required"
                )
            if unit_id in seen:
                raise RuleUnitSetMismatch(
                    "RULE_UNIT_DUPLICATE",
                    f"RULE_UNIT_DUPLICATE:{unit_id}",
                )
            seen.add(unit_id)
            if unit_id not in requested_by_id:
                if unit_id in locked_unit_ids:
                    raise RuleUnitSetMismatch(
                        "RULE_UNIT_LOCKED",
                        f"RULE_UNIT_LOCKED:{unit_id}",
                    )
                raise RuleUnitSetMismatch(
                    "RULE_UNIT_UNKNOWN",
                    f"RULE_UNIT_UNKNOWN:{unit_id}",
                )
        missing = [
            unit.unit_id
            for unit in units
            if unit.unit_id not in seen
        ]
        if missing:
            raise RuleUnitSetMismatch(
                "RULE_UNIT_MISSING",
                "RULE_UNIT_MISSING:" + ",".join(missing),
            )

        outcomes: list[RuleUnitOutcome] = []
        candidates: list[dict[str, Any]] = []
        failures: list[tuple[str, str, str, int, int]] = []
        first_error: RuleModelRecoverableError | None = None
        for raw_unit in raw_units:
            unit = requested_by_id[str(raw_unit["unit_id"])]
            resolved_attempt_count = (
                int(
                    unit_attempts.get(
                        unit.unit_id,
                        attempt_count,
                    )
                )
                if unit_attempts is not None
                else attempt_count
            )
            try:
                outcome, unit_candidates = self._validated_unit_output(
                    request,
                    unit,
                    raw_unit,
                    evidence_units_by_unit.get(
                        unit.unit_id,
                        (
                            {
                                unit.unit_id: unit,
                            }
                            if clause_contexts
                            else requested_by_id
                        ),
                    ),
                    attempt_count=resolved_attempt_count,
                    split_depth=split_depth,
                )
            except (
                RuleModelOutputMalformed,
                RuleUnitSetMismatch,
                RuleEvidenceAmbiguous,
            ) as exc:
                code = (
                    str(getattr(exc, "code", "") or "")
                    or "RULE_MODEL_OUTPUT_MALFORMED"
                )
                failures.append(
                    (
                        unit.unit_id,
                        code,
                        str(exc),
                        resolved_attempt_count,
                        split_depth,
                    )
                )
                if first_error is None:
                    first_error = exc
                continue
            outcomes.append(outcome)
            candidates.extend(unit_candidates)
        if failures:
            if outcomes:
                raise RulePartialModelOutput(
                    outcomes=outcomes,
                    candidates=candidates,
                    failures=failures,
                )
            if first_error is not None:
                raise first_error
        return outcomes, candidates

    def _validated_unit_output(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
        raw_unit: Mapping[str, Any],
        evidence_units_by_id: Mapping[str, RuleSourceUnit],
        *,
        attempt_count: int,
        split_depth: int,
    ) -> tuple[RuleUnitOutcome, list[dict[str, Any]]]:
        disposition = str(raw_unit.get("disposition") or "")
        if disposition not in MODEL_DISPOSITIONS:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: invalid disposition"
            )
        raw_rules = raw_unit.get("rules")
        if not isinstance(raw_rules, list):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: rules must be an array"
            )
        review_note = str(raw_unit.get("review_note") or "")
        forced_unscoped_health_exception = bool(
            _UNSCOPED_HEALTH_ENFORCEMENT.search(unit.text)
        )
        if forced_unscoped_health_exception:
            disposition = "UNSUPPORTED"
            raw_rules = []
            review_note = (
                "原文提出健康状况不符合相关专业要求可不予录取，"
                "但未明确可执行条件与专业范围，需要人工处理。"
            )
        filtered_raw_rules = [
            rule
            for rule in raw_rules
            if not (
                isinstance(rule, Mapping)
                and _rule_has_subject_match(rule)
            )
        ]
        if len(filtered_raw_rules) != len(raw_rules):
            raw_rules = filtered_raw_rules
            if disposition == "RULE" and not raw_rules:
                disposition = "NOT_RELEVANT"
                review_note = (
                    "3+1+2 选科要求由招生计划执行，"
                    "不属于章程规则抽取范围。"
                )
            else:
                review_note = (
                    review_note
                    or "已忽略由招生计划执行的选科要求。"
                )
        if disposition == "RULE" and not raw_rules:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: RULE requires rules"
            )
        if disposition != "RULE" and raw_rules:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: non-RULE requires empty rules"
            )
        rules: list[dict[str, Any]] = []
        evidence_items: list[dict[str, Any]] = []
        candidates: list[dict[str, Any]] = []
        normalization_events: list[dict[str, Any]] = []
        for rule_index, raw_rule in enumerate(raw_rules):
            if not isinstance(raw_rule, Mapping):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: rule must be an object"
                )
            rule = json.loads(json.dumps(raw_rule))
            if "scope" in rule:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "model must not provide scope or plan codes"
                )
            scope_basis = str(rule.get("scope_basis") or "")
            if scope_basis not in {
                "ALL_MAJORS_EXPLICIT",
                "NAMED_MAJORS",
                "MAJOR_GROUP",
                "NAMED_ACADEMIC_UNITS",
                "SPECIAL_PLAN",
                "UNKNOWN",
            }:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: invalid scope_basis"
                )
            major_names = rule.get("major_names")
            if (
                not isinstance(major_names, list)
                or any(
                    not isinstance(name, str)
                    or not name.strip()
                    for name in major_names
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: invalid major_names"
                )
            # 仅做空白与去重的安全归一化；专业身份本身仍必须与原文范围
            # 条目严格一致，不在这里猜测或扩展专业名称。
            major_names = list(
                dict.fromkeys(name.strip() for name in major_names)
            )
            raw_special_plan_names = rule.get("special_plan_names", [])
            if (
                not isinstance(raw_special_plan_names, list)
                or any(
                    not isinstance(name, str)
                    or not name.strip()
                    for name in raw_special_plan_names
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "invalid special_plan_names"
                )
            special_plan_names = normalize_special_plan_names(
                raw_special_plan_names
            )
            raw_academic_unit_names = rule.get(
                "academic_unit_names",
                [],
            )
            if (
                not isinstance(raw_academic_unit_names, list)
                or any(
                    not isinstance(name, str)
                    or not name.strip()
                    for name in raw_academic_unit_names
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "invalid academic_unit_names"
                )
            academic_unit_names = normalize_academic_unit_names(
                raw_academic_unit_names
            )
            raw_applicable_provinces = rule.get(
                "applicable_provinces",
                [],
            )
            if (
                not isinstance(raw_applicable_provinces, list)
                or any(
                    not isinstance(value, str)
                    or not value.strip()
                    for value in raw_applicable_provinces
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "invalid applicable_provinces"
                )
            invalid_provinces = [
                value
                for value in raw_applicable_provinces
                if not canonical_province_name(value)
            ]
            if invalid_provinces:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: unsupported "
                    "applicable_provinces: "
                    + ",".join(invalid_provinces)
                )
            applicable_provinces = (
                normalize_applicable_provinces_strict(
                    raw_applicable_provinces
                )
            )
            evidence = self._validated_evidence(
                rule.get("evidence"),
                evidence_units_by_id,
            )
            has_structured_scope = "major_scope_items" in rule
            scope_items = self._validated_major_scope_items(
                rule.get("major_scope_items"),
                major_names=major_names,
                evidence=evidence,
                units_by_id=evidence_units_by_id,
                rule_index=rule_index,
                strict_inherited_reference=(
                    request.policy.schema_key
                    in {
                        SOURCE_UNIT_SCHEMA_KEY_V7,
                        SOURCE_UNIT_SCHEMA_KEY,
                        SOURCE_UNIT_SCHEMA_KEY_V9,
                    }
                ),
                normalization_events=normalization_events,
            )
            (
                scope_basis,
                major_names,
                scope_items,
            ) = _normalized_explicit_all_major_scope(
                scope_basis=scope_basis,
                major_names=major_names,
                scope_items=scope_items,
                evidence=evidence,
                normalization_events=normalization_events,
            )
            rule["scope_basis"] = scope_basis
            scope_evidence = tuple(
                item
                for scope_item in scope_items
                for item in scope_item["evidence"]
            )
            evidence = tuple(
                {
                    (
                        str(item.get("source_unit_id") or ""),
                        str(item.get("quote") or ""),
                        str(item.get("role") or ""),
                    ): item
                    for item in (*evidence, *scope_evidence)
                }.values()
            )
            if disposition == "RULE" and not evidence:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: rule evidence is required"
                )
            if disposition == "RULE" and not any(
                item["role"] in {"CONDITION", "SUPPORT"}
                for item in evidence
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: rule requires "
                    "CONDITION or SUPPORT evidence"
                )
            proposed_names = list(
                dict.fromkeys(
                    str(item["source_name"])
                    for item in scope_items
                    if item["relation"] in {"DIRECT", "INHERITED"}
                )
            )
            proposed_special_plan_names = normalize_special_plan_names(
                proposed_names
            )
            proposed_academic_unit_names = (
                normalize_academic_unit_names(proposed_names)
            )
            complement_groups = (
                physical.explicit_all_major_complement_groups(
                    unit.text
                )
            )
            if (
                has_structured_scope
                and not proposed_names
                and complement_groups
                and scope_basis
                in {"NAMED_MAJORS", "MAJOR_GROUP", "UNKNOWN"}
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: source uses an "
                    "explicit all-major complement; use "
                    "scope_basis=ALL_MAJORS_EXPLICIT, one "
                    "ALL_MAJORS scope item, and every excluded "
                    "major as an EXCLUDED scope item"
                )
            if has_structured_scope and scope_basis in {
                "NAMED_MAJORS",
                "MAJOR_GROUP",
                "NAMED_ACADEMIC_UNITS",
                "SPECIAL_PLAN",
            } and not proposed_names:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: named scope requires "
                    "a DIRECT or INHERITED scope item"
                )
            if (
                has_structured_scope
                and scope_basis == "ALL_MAJORS_EXPLICIT"
                and not any(
                    item["relation"] == "ALL_MAJORS"
                    for item in scope_items
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: ALL_MAJORS requires "
                    "an ALL_MAJORS scope item"
                )
            if scope_basis == "SPECIAL_PLAN":
                if (
                    request.policy.schema_key
                    in SOURCE_UNIT_SCHOOL_SCOPE_SCHEMA_KEYS
                    and request.policy.prompt_version
                    in SOURCE_UNIT_SCHOOL_SCOPE_PROMPT_VERSIONS
                ):
                    if not special_plan_names:
                        special_plan_names = (
                            proposed_special_plan_names
                        )
                    if not special_plan_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "SPECIAL_PLAN requires "
                            "special_plan_names"
                        )
                    if set(special_plan_names) != set(
                        proposed_special_plan_names
                    ):
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "special_plan_names must equal DIRECT "
                            "and INHERITED scope items"
                        )
                    if major_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "SPECIAL_PLAN major_names must be empty"
                        )
                else:
                    # 历史 schema 允许“特殊计划”实际上只是带括号
                    # 后缀的具体专业，保持原规则语义不做自动迁移。
                    if not major_names and not special_plan_names:
                        special_plan_names = (
                            proposed_special_plan_names
                        )
                    if major_names and major_names != proposed_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "legacy SPECIAL_PLAN major_names must "
                            "equal DIRECT and INHERITED scope items"
                        )
                    if special_plan_names and set(
                        special_plan_names
                    ) != set(proposed_special_plan_names):
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "special_plan_names must equal DIRECT "
                            "and INHERITED scope items"
                        )
            elif scope_basis == "NAMED_ACADEMIC_UNITS":
                if (
                    request.policy.schema_key
                    in SOURCE_UNIT_SCHOOL_SCOPE_SCHEMA_KEYS
                    and request.policy.prompt_version
                    in SOURCE_UNIT_SCHOOL_SCOPE_PROMPT_VERSIONS
                ):
                    if not academic_unit_names:
                        academic_unit_names = (
                            proposed_academic_unit_names
                        )
                    if not academic_unit_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "NAMED_ACADEMIC_UNITS requires "
                            "academic_unit_names"
                        )
                    if set(academic_unit_names) != set(
                        proposed_academic_unit_names
                    ):
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "academic_unit_names must equal DIRECT "
                            "and INHERITED scope items"
                        )
                    if major_names or special_plan_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "NAMED_ACADEMIC_UNITS requires empty "
                            "major_names and special_plan_names"
                        )
                    scope_quotes = [
                        str(item.get("quote") or "")
                        for item in evidence
                        if item.get("role") == "MAJOR_SCOPE"
                    ]
                    for unit_name in academic_unit_names:
                        if not academic_unit_name_supported_by_quote(
                            unit_name,
                            scope_quotes,
                        ):
                            raise RuleModelOutputMalformed(
                                "RULE_MODEL_OUTPUT_MALFORMED: "
                                "MAJOR_SCOPE evidence does not "
                                f"support academic unit {unit_name}"
                            )
                else:
                    if not academic_unit_names:
                        academic_unit_names = (
                            proposed_academic_unit_names
                        )
                    if major_names:
                        raise RuleModelOutputMalformed(
                            "RULE_MODEL_OUTPUT_MALFORMED: "
                            "NAMED_ACADEMIC_UNITS major_names "
                            "must be empty"
                        )
            elif special_plan_names:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "special_plan_names require scope_basis=SPECIAL_PLAN"
                )
            if (
                scope_basis != "NAMED_ACADEMIC_UNITS"
                and academic_unit_names
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: academic_unit_names "
                    "require scope_basis=NAMED_ACADEMIC_UNITS"
                )
            dropped_condition_scope_names = {
                physical._normalized_name(
                    str(event.get("source_name") or "")
                )
                for event in normalization_events or ()
                if event.get("kind")
                == INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED
            }
            if (
                scope_basis
                not in {"SPECIAL_PLAN", "NAMED_ACADEMIC_UNITS"}
                and set(
                    name
                    for name in major_names
                    if physical._normalized_name(name)
                    not in dropped_condition_scope_names
                )
                != set(proposed_names)
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: major_names must equal "
                    "DIRECT and INHERITED scope items"
                )
            if (
                has_structured_scope
                and scope_basis
                not in {"SPECIAL_PLAN", "NAMED_ACADEMIC_UNITS"}
            ):
                # Scope items carry the source order; a set-equivalent
                # model major_names list must not fail validation just
                # because it serialized the same names in another order.
                major_names = list(proposed_names)
            if applicable_provinces and not any(
                item["role"] == "APPLICABILITY"
                for item in evidence
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: applicable_provinces "
                    "require APPLICABILITY evidence"
                )
            applicability_quotes = [
                str(item.get("quote") or "")
                for item in evidence
                if item.get("role") == "APPLICABILITY"
            ]
            for province in applicable_provinces:
                if not province_supported_by_quote(
                    province,
                    applicability_quotes,
                ):
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: APPLICABILITY "
                        f"evidence does not support province {province}"
                    )
            rule["major_names"] = major_names
            rule["special_plan_names"] = special_plan_names
            rule["academic_unit_names"] = academic_unit_names
            rule["applicable_provinces"] = applicable_provinces
            rule["excluded_provinces"] = []
            rule["applicability_mode"] = (
                "LISTED_PROVINCES"
                if applicable_provinces
                else "ALL_PLAN_PROVINCES"
            )
            if (
                disposition == "RULE"
                and (scope_basis != "UNKNOWN" or major_names)
                and not any(
                    item["role"] == "MAJOR_SCOPE"
                    for item in evidence
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: named rule scope "
                    "requires MAJOR_SCOPE evidence"
                )
            rule["evidence"] = list(evidence)
            rule["major_scope_items"] = list(scope_items)
            rule["excluded_major_names"] = [
                str(item["source_name"])
                for item in scope_items
                if item["relation"] == "EXCLUDED"
            ]
            if _uses_semantic_requirement_contract(request.policy):
                normalized_rules = (
                    _normalized_color_requirement_rules(
                        rule=rule,
                        unit=unit,
                        normalization_events=normalization_events,
                    )
                )
            else:
                normalized_rules = [rule]
            evidence_items.extend(evidence)
            for normalized_rule in normalized_rules:
                if _uses_semantic_requirement_contract(request.policy):
                    _compile_semantic_requirement(
                        normalized_rule,
                        request.policy.profile_fields,
                        "\n".join(
                            str(item.get("quote") or "")
                            for item in evidence
                            if item.get("role") in {
                                "CONDITION",
                                "SUPPORT",
                            }
                        ),
                    )
                else:
                    _compile_controlled_rule_expression(
                        normalized_rule,
                        evidence,
                    )
                rules.append(normalized_rule)
                candidates.append(
                    self._candidate_for_rule(
                        request,
                        unit,
                        normalized_rule,
                    )
                )
        failure_code = ""
        failure_message = ""
        if disposition == "UNSUPPORTED":
            failure_code = "RULE_MODEL_UNSUPPORTED"
            failure_message = review_note
        raw_advisories = (
            []
            if forced_unscoped_health_exception
            else raw_unit.get("advisories", [])
        )
        if not isinstance(raw_advisories, list):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: advisories must be an array"
            )
        advisories: list[dict[str, Any]] = []
        if disposition in {"RULE", "ADVISORY"}:
            advisories = [
                self._validated_advisory(
                    request,
                    unit,
                    advisory,
                    evidence_units_by_id,
                    normalization_events=normalization_events,
                )
                for advisory in raw_advisories
            ]
        elif raw_advisories:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "only RULE or ADVISORY may carry advisories"
            )
        return (
            RuleUnitOutcome(
                unit_id=unit.unit_id,
                disposition=disposition,
                rules=tuple(rules),
                evidence=tuple(evidence_items),
                review_note=review_note,
                failure_code=failure_code,
                failure_message=failure_message,
                attempt_count=attempt_count,
                split_depth=split_depth,
                advisories=tuple(advisories),
                disposition_source=(
                    DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT_DISPOSITION_SOURCE
                    if forced_unscoped_health_exception
                    else ""
                ),
                normalization_events=tuple(normalization_events),
            ),
            candidates,
        )

    def _deterministic_lens_degree_outcome(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
    ) -> RuleUnitOutcome | None:
        raw = _lens_degree_advisory_raw(unit)
        if raw is None:
            return None
        advisory = self._validated_advisory(
            request,
            unit,
            raw,
            {unit.unit_id: unit},
        )
        return RuleUnitOutcome(
            unit_id=unit.unit_id,
            disposition="ADVISORY",
            rules=(),
            evidence=(),
            review_note=(
                "镜片度数缺少精确受控画像字段，按原文保留为"
                "不参与确定性资格过滤的健康提醒。"
            ),
            advisories=(advisory,),
            disposition_source=(
                DETERMINISTIC_LENS_DEGREE_DISPOSITION_SOURCE
            ),
        )

    def _deterministic_soft_health_advisory_outcome(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
    ) -> RuleUnitOutcome | None:
        notices = detect_soft_health_advisories(unit.text)
        if not notices:
            return None
        advisories = []
        for notice in notices:
            evidence = [
                {
                    "source_unit_id": unit.unit_id,
                    "quote": notice.quote,
                    "role": "CONDITION",
                },
            ]
            if notice.scope_basis == "NAMED_MAJORS":
                evidence.append(
                    {
                        "source_unit_id": unit.unit_id,
                        "quote": notice.quote,
                        "role": "MAJOR_SCOPE",
                    }
                )
            advisories.append(
                self._validated_advisory(
                    request,
                    unit,
                    {
                        "kind": "HEALTH",
                        "condition_text": notice.condition_text,
                        "scope_basis": notice.scope_basis,
                        "major_names": list(notice.major_names),
                        "audience_field": None,
                        "audience_values": [],
                        "evidence": evidence,
                    },
                    {unit.unit_id: unit},
                )
            )
        return RuleUnitOutcome(
            unit_id=unit.unit_id,
            disposition="ADVISORY",
            rules=(),
            evidence=(),
            review_note=(
                "该条款仅包含健康风险软提醒，不构成录取前资格规则，"
                "已按独立条件保留为健康提醒。"
            ),
            advisories=tuple(advisories),
            disposition_source=(
                DETERMINISTIC_SOFT_HEALTH_ADVISORY_DISPOSITION_SOURCE
            ),
            normalization_events=(
                {
                    "kind": "SOFT_HEALTH_ADVISORY",
                    "policy_version": HEALTH_ADVISORY_POLICY_VERSION,
                    "advisory_count": len(advisories),
                },
            ),
        )

    def _deterministic_global_health_prerequisite_outcome(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
    ) -> RuleUnitOutcome | None:
        match = match_global_health_prerequisite(
            unit.text,
            request.shared_policy_catalog,
        )
        if not match.detected:
            return None
        clause = match.clause
        policy_identity_id = (
            clause.policy_identity_id if clause is not None else ""
        )
        policy_revision_id = (
            clause.revision_id if clause is not None else ""
        )
        policy_clause_id = (
            clause.clause_id if clause is not None else ""
        )
        policy_clause_path = (
            clause.clause_path if clause is not None else ""
        )
        revision_sha256 = (
            clause.revision_sha256 if clause is not None else ""
        )
        clause_sha256 = (
            clause.clause_sha256 if clause is not None else ""
        )
        identity = "|".join(
            (
                unit.unit_id,
                match.review_status,
                policy_identity_id,
                policy_clause_id,
                match.error_code,
            )
        )
        prerequisite_key = "ghp_" + sha256_text(identity)[:24]
        quote = unit.text
        evidence = {
            "source_unit_id": unit.unit_id,
            "quote": quote,
            "start_offset": 0,
            "end_offset": len(quote),
            "quote_sha256": sha256_text(quote),
            "source_unit_sha256": unit.text_sha256,
            "role": "SOURCE_UNIT",
        }
        prerequisite = {
            "prerequisite_key": prerequisite_key,
            "source_text": unit.text,
            "source_text_sha256": unit.text_sha256,
            "policy_identity_id": policy_identity_id,
            "policy_revision_id": policy_revision_id,
            "policy_clause_id": policy_clause_id,
            "policy_clause_path": policy_clause_path,
            "revision_sha256": revision_sha256,
            "clause_sha256": clause_sha256,
            "scope_kind": _global_health_scope_kind(match),
            "review_status": match.review_status,
            "match_method": match.match_method,
            "match_error_code": match.error_code,
            "match_error_message": match.error_message,
            "clause_group_id": unit.clause_group_id,
            "source_unit_ids": [unit.unit_id],
            "evidence": [evidence],
        }
        if match.review_status == "VERIFIED":
            review_note = (
                "已按已审核共享政策条款精确核验学校原文和例外，"
                "该条款进入全局健康前置，不生成普通规则。"
            )
        else:
            review_note = (
                match.error_message
                or "该严重疾病条款尚未唯一匹配共享政策，需要人工复核。"
            )
        return RuleUnitOutcome(
            unit_id=unit.unit_id,
            disposition="GLOBAL_HEALTH_PREREQUISITE",
            rules=(),
            evidence=(evidence,),
            review_note=review_note,
            global_health_prerequisites=(prerequisite,),
            disposition_source=(
                DETERMINISTIC_GLOBAL_HEALTH_PREREQUISITE_DISPOSITION_SOURCE
            ),
        )

    def _deterministic_global_health_group_outcomes(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
    ) -> dict[str, RuleUnitOutcome]:
        grouped: dict[tuple[str, str], list[RuleSourceUnit]] = {}
        for unit in units:
            key = (
                unit.source_section,
                unit.clause_group_id,
            )
            grouped.setdefault(key, []).append(unit)
        outcomes: dict[str, RuleUnitOutcome] = {}
        for group_units in grouped.values():
            if len(group_units) < 2:
                continue
            group_match = match_global_health_prerequisite_group(
                tuple(unit.text for unit in group_units),
                request.shared_policy_catalog,
            )
            if not group_match.detected or group_match.match is None:
                continue
            participating = tuple(
                group_units[index]
                for index in group_match.unit_indexes
                if 0 <= index < len(group_units)
            )
            if not participating:
                continue
            prerequisite = self._global_health_group_prerequisite(
                participating,
                group_match.match,
            )
            evidence_by_unit = {
                item["source_unit_id"]: item
                for item in prerequisite["evidence"]
            }
            for unit in participating:
                evidence = evidence_by_unit[unit.unit_id]
                review_note = (
                    "同一明确条款组继承前置共享政策引用，"
                    "已按已审核共享政策条款核验学校原文和例外。"
                    if group_match.match.review_status == "VERIFIED"
                    else (
                        group_match.match.error_message
                        or "条款组存在政策引用歧义或学校自定义内容，"
                        "需要人工复核。"
                    )
                )
                outcomes[unit.unit_id] = RuleUnitOutcome(
                    unit_id=unit.unit_id,
                    disposition="GLOBAL_HEALTH_PREREQUISITE",
                    rules=(),
                    evidence=(evidence,),
                    review_note=review_note,
                    global_health_prerequisites=(prerequisite,),
                    disposition_source=(
                        DETERMINISTIC_GLOBAL_HEALTH_PREREQUISITE_DISPOSITION_SOURCE
                    ),
                )
        return outcomes

    def _deterministic_global_health_structure_outcomes(
        self,
        request: CharterRuleExtractionRequest,
        units: tuple[RuleSourceUnit, ...],
        *,
        excluded_unit_ids: frozenset[str] = frozenset(),
    ) -> dict[str, RuleUnitOutcome]:
        catalog = request.shared_policy_catalog or ()
        outcomes: dict[str, RuleUnitOutcome] = {}
        for group in _global_health_structural_groups(
            units,
            catalog,
        ):
            structural_units = tuple(
                unit
                for unit in group.structural_units
                if unit.unit_id not in excluded_unit_ids
            )
            if not structural_units:
                continue
            prerequisite = self._global_health_group_prerequisite(
                group.content_units,
                group.match,
                group_id=group.group_id,
                source_heading=group.heading_unit.text,
            )
            for unit in structural_units:
                outcomes[unit.unit_id] = self._global_health_structure_outcome(
                    unit=unit,
                    group=group,
                    prerequisite=prerequisite,
                )
        return outcomes

    def _global_health_structure_outcome(
        self,
        *,
        unit: RuleSourceUnit,
        group: _GlobalHealthStructuralGroup,
        prerequisite: Mapping[str, Any],
        previous: RuleUnitOutcome | None = None,
        reconciled: bool = False,
    ) -> RuleUnitOutcome:
        role = (
            "PARENT_HEADING"
            if unit.unit_id == group.heading_unit.unit_id
            else "POLICY_REFERENCE"
        )
        if reconciled:
            review_note = (
                "模型将严重疾病父级标题返回为不支持；同一章节"
                "已确定性匹配完整全局健康疾病组，具体限制由"
                "疾病子项承载，该标题不单独形成规则。"
                if role == "PARENT_HEADING"
                else (
                    "模型将纯体检政策引用返回为不支持；同一章节"
                    "已确定性匹配完整全局健康疾病组，该引用不"
                    "单独形成规则。"
                )
            )
            disposition_source = (
                MODEL_UNSUPPORTED_GLOBAL_HEALTH_STRUCTURE_RECONCILED_DISPOSITION_SOURCE
            )
            normalization_prefix = "MODEL_UNSUPPORTED_RECONCILED"
        else:
            review_note = (
                "该来源单元是严重疾病清单的父级标题，具体疾病"
                "及例外由同一全局健康前置组承载，不单独形成规则。"
                if role == "PARENT_HEADING"
                else (
                    "该来源单元仅转引体检政策，具体严重疾病及"
                    "例外由同一全局健康前置组承载，不单独形成规则。"
                )
            )
            disposition_source = (
                DETERMINISTIC_GLOBAL_HEALTH_STRUCTURE_DISPOSITION_SOURCE
            )
            normalization_prefix = "GLOBAL_HEALTH_STRUCTURE"
        return RuleUnitOutcome(
            unit_id=unit.unit_id,
            disposition="NOT_RELEVANT",
            rules=(),
            evidence=(),
            review_note=review_note,
            attempt_count=(
                previous.attempt_count
                if previous is not None
                else 0
            ),
            split_depth=(
                previous.split_depth
                if previous is not None
                else 0
            ),
            disposition_source=disposition_source,
            normalization_events=(
                {
                    "kind": (
                        f"{normalization_prefix}_TO_NOT_RELEVANT"
                        if reconciled
                        else "GLOBAL_HEALTH_STRUCTURE_REFERENCE"
                    ),
                    "role": role,
                    "scope": group.group_id,
                    "prerequisite_key": prerequisite[
                        "prerequisite_key"
                    ],
                    "policy_identity_id": prerequisite[
                        "policy_identity_id"
                    ],
                    "policy_match_status": group.match.review_status,
                    "policy_match_error_code": group.match.error_code,
                },
            ),
        )

    def _global_health_reconciled_outcome(
        self,
        *,
        unit: RuleSourceUnit,
        prerequisite: Mapping[str, Any],
        match: Any,
        scope: str,
        evidence: Mapping[str, Any],
        previous: RuleUnitOutcome | None,
    ) -> RuleUnitOutcome:
        policy_note = (
            "已按已审核共享政策条款核验学校原文和例外，"
            "合并为全局健康前置。"
            if match.review_status == "VERIFIED"
            else (
                match.error_message
                or "共享政策文本未完全一致，已进入人工复核。"
            )
        )
        return RuleUnitOutcome(
            unit_id=unit.unit_id,
            disposition="GLOBAL_HEALTH_PREREQUISITE",
            rules=(),
            evidence=(evidence,),
            review_note=(
                "模型判定该条款属于受控画像字段无法准确表达的"
                "硬性健康限制；确定性代码依据章节作用域和共享"
                f"政策核验后归入全局健康前置。{policy_note}"
            ),
            attempt_count=(
                previous.attempt_count
                if previous is not None
                else 0
            ),
            split_depth=(
                previous.split_depth
                if previous is not None
                else 0
            ),
            global_health_prerequisites=(dict(prerequisite),),
            disposition_source=(
                MODEL_SEMANTIC_GLOBAL_HEALTH_RECONCILED_DISPOSITION_SOURCE
            ),
            normalization_events=(
                {
                    "kind": (
                        "MODEL_UNSUPPORTED_RECONCILED_TO_"
                        "GLOBAL_HEALTH_PREREQUISITE"
                    ),
                    "scope": scope,
                    "policy_match_status": match.review_status,
                    "policy_match_error_code": match.error_code,
                },
            ),
        )

    def _global_health_group_prerequisite(
        self,
        units: tuple[RuleSourceUnit, ...],
        match: Any,
        *,
        group_id: str = "",
        source_heading: str = "",
    ) -> dict[str, Any]:
        clause = match.clause
        policy_identity_id = (
            clause.policy_identity_id if clause is not None else ""
        )
        policy_revision_id = (
            clause.revision_id if clause is not None else ""
        )
        policy_clause_id = (
            clause.clause_id if clause is not None else ""
        )
        policy_clause_path = (
            clause.clause_path if clause is not None else ""
        )
        revision_sha256 = (
            clause.revision_sha256 if clause is not None else ""
        )
        clause_sha256 = (
            clause.clause_sha256 if clause is not None else ""
        )
        resolved_group_id = group_id or units[0].clause_group_id
        group_units_sha256 = sha256_text(
            "\n".join(unit.unit_id for unit in units)
        )
        identity = "|".join(
            (
                resolved_group_id,
                group_units_sha256,
                match.review_status,
                policy_identity_id,
                policy_clause_id,
                match.error_code,
            )
        )
        prerequisite_key = "ghp_" + sha256_text(identity)[:24]
        source_parts: list[str] = []
        evidence: list[dict[str, Any]] = []
        offset = 0
        normalized_heading = str(source_heading or "").strip()
        if normalized_heading:
            source_parts.append(normalized_heading)
            offset = len(normalized_heading)
        for unit in units:
            if source_parts:
                offset += 1
            source_parts.append(unit.text)
            evidence.append(
                {
                    "source_unit_id": unit.unit_id,
                    "quote": unit.text,
                    "start_offset": offset,
                    "end_offset": offset + len(unit.text),
                    "quote_sha256": sha256_text(unit.text),
                    "source_unit_sha256": unit.text_sha256,
                    "role": "SOURCE_UNIT",
                }
            )
            offset += len(unit.text)
        source_text = "\n".join(source_parts)
        return {
            "prerequisite_key": prerequisite_key,
            "source_text": source_text,
            "source_text_sha256": sha256_text(source_text),
            "policy_identity_id": policy_identity_id,
            "policy_revision_id": policy_revision_id,
            "policy_clause_id": policy_clause_id,
            "policy_clause_path": policy_clause_path,
            "revision_sha256": revision_sha256,
            "clause_sha256": clause_sha256,
            "scope_kind": _global_health_scope_kind(match),
            "review_status": match.review_status,
            "match_method": match.match_method,
            "match_error_code": match.error_code,
            "match_error_message": match.error_message,
            "clause_group_id": resolved_group_id,
            "source_unit_ids": [unit.unit_id for unit in units],
            "evidence": evidence,
        }

    def _validated_advisory(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
        raw: Any,
        units_by_id: Mapping[str, RuleSourceUnit],
        *,
        normalization_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: advisory must be an object"
            )
        kind = str(raw.get("kind") or "")
        if kind not in {"HEALTH", "LANGUAGE"}:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: unsupported advisory kind"
            )
        condition_text = str(raw.get("condition_text") or "").strip()
        if not condition_text or len(condition_text) > 500:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory condition_text is invalid"
            )
        # Schema v8 exposes LANGUAGE explicitly; normalize equivalent legacy
        # and model-reported language cautions deterministically as a guard.
        if _LANGUAGE_ADVISORY.search(condition_text):
            kind = "LANGUAGE"
        scope_basis = str(raw.get("scope_basis") or "")
        if scope_basis not in {
            "NAMED_MAJORS",
            "ALL_MAJORS_EXPLICIT",
            "POLICY_SCOPED",
        }:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory scope_basis is invalid"
            )
        raw_major_names = raw.get("major_names")
        if not isinstance(raw_major_names, list) or any(
            not isinstance(name, str) or not name.strip()
            for name in raw_major_names
        ):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory major_names is invalid"
            )
        major_names = list(dict.fromkeys(
            name.strip() for name in raw_major_names
        ))
        evidence = list(
            self._validated_evidence(raw.get("evidence"), units_by_id)
        )
        scope_basis, major_names = (
            _normalize_advisory_broad_major_scope(
                condition_text=condition_text,
                scope_basis=scope_basis,
                major_names=major_names,
                evidence=evidence,
                normalization_events=normalization_events,
            )
        )
        normalized_policy_scope = bool(
            scope_basis == "ALL_MAJORS_EXPLICIT"
            and not major_names
            and "相关专业" in unit.text
            and _POLICY_REFERENCE_MENTION.search(unit.text)
        )
        if normalized_policy_scope:
            scope_basis = "POLICY_SCOPED"
        if scope_basis == "NAMED_MAJORS" and not major_names:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "named advisory requires major_names"
            )
        if (
            scope_basis in {"ALL_MAJORS_EXPLICIT", "POLICY_SCOPED"}
            and major_names
        ):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "non-major advisory cannot name majors"
            )
        if normalized_policy_scope:
            evidence = [
                {
                    **item,
                    "role": (
                        "SUPPORT"
                        if item["role"] == "MAJOR_SCOPE"
                        else item["role"]
                    ),
                }
                for item in evidence
            ]
        if not evidence:
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory evidence is required"
            )
        if any(item["source_unit_id"] != unit.unit_id for item in evidence):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory evidence must come from its source unit"
            )
        if not any(item["role"] == "CONDITION" for item in evidence):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory requires CONDITION evidence"
            )
        scope_quotes = [
            item["quote"]
            for item in evidence
            if item["role"] == "MAJOR_SCOPE"
        ]
        if scope_basis == "NAMED_MAJORS":
            missing_source_names = [
                name for name in major_names if name not in unit.text
            ]
            if missing_source_names:
                displayed = "、".join(missing_source_names[:10])
                suffix = (
                    f"等 {len(missing_source_names)} 个"
                    if len(missing_source_names) > 10
                    else ""
                )
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "advisory major_names not verbatim in source "
                    f"({unit.unit_id}): {displayed}{suffix}"
                )
            if not scope_quotes or any(
                not any(name in quote for quote in scope_quotes)
                for name in major_names
            ):
                repaired = _advisory_major_scope_evidence_from_source(
                    unit,
                    major_names,
                )
                if repaired is None:
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: "
                        "advisory major scope evidence cannot be located "
                        f"in source ({unit.unit_id})"
                    )
                evidence = [
                    item
                    for item in evidence
                    if item["role"] != "MAJOR_SCOPE"
                ]
                evidence.append(repaired)
        elif scope_basis == "ALL_MAJORS_EXPLICIT":
            all_major_scope_pattern = (
                _ALL_MAJOR_ADVISORY_SCOPE_V5
                if requires_complete_clause_contexts(
                    request.policy.version
                )
                else _ALL_MAJOR_ADVISORY_SCOPE
            )
            explicit_scope = any(
                all_major_scope_pattern.search(quote)
                for quote in scope_quotes
            )
            if not explicit_scope:
                school_wide_evidence = next(
                    (
                        item
                        for item in evidence
                        if item["role"] == "CONDITION"
                        and all_major_scope_pattern.search(
                            item["quote"]
                        )
                    ),
                    None,
                )
                if school_wide_evidence is None:
                    school_wide_evidence = (
                        _all_major_advisory_scope_evidence_from_source(
                            unit,
                            all_major_scope_pattern,
                        )
                    )
                if school_wide_evidence is None:
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: "
                        "all-major advisory requires explicit scope evidence"
                    )
                if school_wide_evidence.get("role") == "MAJOR_SCOPE":
                    evidence.append(dict(school_wide_evidence))
                else:
                    evidence.append(
                        {
                            **school_wide_evidence,
                            "role": "MAJOR_SCOPE",
                        }
                    )
        if (
            scope_basis == "NAMED_MAJORS"
            and request.plan.province_adapter is not None
        ):
            major_names = list(
                dict.fromkeys(
                    request.plan.province_adapter.alias_major_name(name)
                    for name in major_names
                )
            )
        audience_field = str(raw.get("audience_field") or "").strip()
        raw_audience_values = raw.get("audience_values") or []
        if not isinstance(raw_audience_values, list) or any(
            not isinstance(value, str) or not value
            for value in raw_audience_values
        ):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory audience_values is invalid"
            )
        audience_values = list(dict.fromkeys(raw_audience_values))
        if (
            re.search(r"不能准确.{0,12}识别", condition_text)
            and "颜色" in condition_text
            and "physical_exam.color_discrimination"
            in request.policy.profile_fields
        ):
            audience_field = "physical_exam.color_discrimination"
            audience_values = ["IMPAIRED"]
        if bool(audience_field) != bool(audience_values):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "advisory audience field and values must be paired"
            )
        if audience_field:
            definition = request.policy.profile_fields.get(
                audience_field
            )
            if not isinstance(definition, Mapping):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "advisory audience field is not registered"
                )
            allowed = set(
                str(value)
                for value in definition.get("allowed_values", ())
            )
            if allowed and any(
                value not in allowed for value in audience_values
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "advisory audience value is not allowed"
                )
        identity = "|".join(
            (
                unit.unit_id,
                kind,
                condition_text,
                scope_basis,
                ",".join(major_names),
                audience_field,
                ",".join(audience_values),
            )
        )
        return {
            "advisory_key": "advisory_" + sha256_text(identity)[:24],
            "source_unit_id": unit.unit_id,
            "kind": kind,
            "condition_text": condition_text,
            "message": (
                f"{condition_text}考生请按相关政策条款核对拟报专业。"
                if scope_basis == "POLICY_SCOPED"
                else f"{condition_text}考生请谨慎填报。"
            ),
            "severity": "CAUTION",
            "scope_basis": scope_basis,
            "major_names": major_names,
            "audience_field": audience_field or None,
            "audience_values": audience_values,
            "evidence": evidence,
        }

    def _validated_evidence(
        self,
        raw_evidence: Any,
        units_by_id: Mapping[str, RuleSourceUnit],
        *,
        context_evidence: Sequence[Mapping[str, Any]] = (),
    ) -> tuple[dict[str, Any], ...]:
        if not isinstance(raw_evidence, list):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: evidence must be an array"
            )
        evidence = []
        for item in raw_evidence:
            if not isinstance(item, Mapping):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: evidence must be an object"
                )
            source_unit_id = str(item.get("source_unit_id") or "")
            quote = item.get("quote")
            role = str(item.get("role") or "")
            source_unit = units_by_id.get(source_unit_id)
            if source_unit is None:
                raise RuleUnitSetMismatch(
                    "RULE_UNIT_UNKNOWN",
                    f"RULE_UNIT_UNKNOWN:{source_unit_id}",
                )
            if not isinstance(quote, str) or not quote:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: evidence quote is not "
                    f"inside source unit {source_unit_id}"
                )
            occurrences = source_unit.text.count(quote)
            if occurrences > 1:
                start_offset = _unique_boundary_evidence_start(
                    source_unit.text,
                    quote,
                )
                if start_offset is None and context_evidence:
                    start_offset = (
                        _contextual_boundary_evidence_start(
                            source_unit.text,
                            quote,
                            source_unit_id=source_unit_id,
                            context_evidence=context_evidence,
                        )
                    )
                if start_offset is None:
                    raise RuleEvidenceAmbiguous(
                        "EVIDENCE_QUOTE_AMBIGUOUS:"
                        f"{source_unit_id}:{quote}",
                        unit_id=source_unit_id,
                        quote=quote,
                    )
            if occurrences == 0:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: evidence quote is not "
                    f"inside source unit {source_unit_id}"
                )
            if occurrences == 1:
                start_offset = source_unit.text.index(quote)
            quote, removed_prefix_length = (
                _strip_evidence_clause_item_prefix(
                    source_unit.text,
                    quote,
                )
            )
            start_offset += removed_prefix_length
            quote = _complete_evidence_quote(
                source_unit.text,
                quote,
            )
            if role not in {
                "CONDITION",
                "MAJOR_SCOPE",
                "APPLICABILITY",
                "EXCEPTION",
                "SUPPORT",
            }:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: invalid evidence role"
                )
            evidence.append(
                {
                    "source_unit_id": source_unit_id,
                    "quote": quote,
                    "role": role,
                    "start_offset": start_offset,
                    "end_offset": start_offset + len(quote),
                    "quote_sha256": sha256_text(quote),
                    "source_unit_sha256": source_unit.text_sha256,
                }
            )
        return tuple(evidence)

    def _validated_major_scope_items(
        self,
        raw_items: Any,
        *,
        major_names: list[str],
        evidence: tuple[dict[str, Any], ...],
        units_by_id: Mapping[str, RuleSourceUnit],
        rule_index: int = 0,
        strict_inherited_reference: bool = False,
        normalization_events: list[dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], ...]:
        if raw_items is None:
            return self._legacy_major_scope_items(
                major_names=major_names,
                evidence=evidence,
            )
        if not isinstance(raw_items, list):
            raise RuleModelOutputMalformed(
                "RULE_MODEL_OUTPUT_MALFORMED: "
                "major_scope_items must be an array"
            )
        scope_items: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for item_index, raw_item in enumerate(raw_items):
            if not isinstance(raw_item, Mapping):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "major scope item must be an object"
                )
            relation = str(raw_item.get("relation") or "")
            if relation not in {
                "DIRECT",
                "INHERITED",
                "EXCLUDED",
                "ALL_MAJORS",
            }:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "invalid major scope relation"
                )
            source_name = str(raw_item.get("source_name") or "").strip()
            if not source_name or len(source_name) > 128:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "major scope source_name is invalid"
                )
            identity = (relation, physical._normalized_name(source_name))
            if identity in seen:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "major scope item is duplicated"
                )
            seen.add(identity)
            inherits_from = str(
                raw_item.get("inherits_from") or ""
            ).strip()
            raw_scope_evidence = raw_item.get("evidence")
            if not isinstance(raw_scope_evidence, list) or not raw_scope_evidence:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: major scope evidence "
                    "is required"
                )
            role = (
                "EXCEPTION"
                if relation == "EXCLUDED"
                else "MAJOR_SCOPE"
            )
            context_evidence = tuple(
                item
                for item in evidence
                if str(item.get("role") or "") == role
            )
            scope_evidence = self._validated_evidence(
                [
                    {
                        **dict(item),
                        "role": role,
                    }
                    for item in raw_scope_evidence
                    if isinstance(item, Mapping)
                ],
                units_by_id,
                context_evidence=context_evidence,
            )
            if len(scope_evidence) != len(raw_scope_evidence):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: "
                    "major scope evidence must be an object"
                )
            field_path = (
                f"rules[{rule_index}].major_scope_items"
                f"[{item_index}].inherits_from"
            )
            source_unit_ids = list(
                dict.fromkeys(
                    str(item.get("source_unit_id") or "")
                    for item in scope_evidence
                )
            )
            source_texts = tuple(
                units_by_id[source_unit_id].text
                for source_unit_id in source_unit_ids
                if source_unit_id in units_by_id
            )
            if relation == "INHERITED":
                original_inherits_from = inherits_from
                normalized_scope_reference = False
                if strict_inherited_reference:
                    inherits_from, normalized_scope_reference = (
                        normalize_inherited_scope_reference(
                            inherits_from,
                            source_texts,
                        )
                    )
                if (
                    not inherits_from
                    or not inherited_scope_reference_is_explicit(
                        inherits_from
                    )
                ):
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: inherited scope "
                        "requires an explicit clause reference "
                        f"({field_path})"
                    )
                if (
                    strict_inherited_reference
                    and not inherited_scope_reference_matches_source(
                        inherits_from,
                        source_texts,
                    )
                ):
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: inherited scope "
                        "reference is not present in source unit "
                        f"({field_path})"
                    )
                if (
                    normalized_scope_reference
                    and normalization_events is not None
                ):
                    normalization_events.append(
                        {
                            "kind": (
                                INHERITED_SCOPE_REFERENCE_CUE_EXPANSION
                            ),
                            "field": field_path,
                            "source_unit_ids": source_unit_ids,
                            "source_name": source_name,
                            "original": original_inherits_from,
                            "normalized": inherits_from,
                        }
                    )
                if (
                    strict_inherited_reference
                    and not inherited_scope_reference_transfers_scope(
                        inherits_from,
                        source_texts,
                    )
                ):
                    if normalization_events is not None:
                        normalization_events.append(
                            {
                                "kind": (
                                    INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED
                                ),
                                "field": field_path,
                                "source_unit_ids": source_unit_ids,
                                "source_name": source_name,
                                "reference": inherits_from,
                            }
                        )
                    continue
            elif inherits_from:
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: inherits_from is only "
                    f"valid for INHERITED scope ({field_path})"
                )
            if relation != "ALL_MAJORS" and relation != "INHERITED":
                normalized_name = physical._normalized_name(source_name)
                if any(
                    normalized_name.rstrip("专业")
                    not in physical._normalized_name(item["quote"])
                    for item in scope_evidence
                ):
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: major scope evidence "
                        "does not contain its source name"
                    )
            if relation == "ALL_MAJORS" and not any(
                _explicit_all_major_scope_evidence(
                    str(item["quote"] or "")
                )
                for item in scope_evidence
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: all-major scope requires "
                    "explicit evidence"
                )
            if relation == "EXCLUDED" and not any(
                re.search(
                    r"除|不含|不包括|除外|排除",
                    physical._normalized_name(item["quote"]),
                )
                for item in scope_evidence
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: excluded scope requires "
                    "explicit exclusion evidence"
                )
            scope_items.append(
                {
                    "relation": relation,
                    "source_name": source_name,
                    "proposer": "LLM",
                    **(
                        {"inherits_from": inherits_from}
                        if inherits_from
                        else {}
                    ),
                    "evidence": list(scope_evidence),
                }
            )
        all_major_items = [
            item
            for item in scope_items
            if item["relation"] == "ALL_MAJORS"
        ]
        if all_major_items:
            if (
                len(all_major_items) != 1
                or any(
                    item["relation"]
                    not in {"ALL_MAJORS", "EXCLUDED"}
                    for item in scope_items
                )
            ):
                raise RuleModelOutputMalformed(
                    "RULE_MODEL_OUTPUT_MALFORMED: ALL_MAJORS cannot be "
                    "combined with DIRECT or INHERITED scope items"
                )
        return tuple(scope_items)

    def _legacy_major_scope_items(
        self,
        *,
        major_names: list[str],
        evidence: tuple[dict[str, Any], ...],
    ) -> tuple[dict[str, Any], ...]:
        scope_evidence = [
            item
            for item in evidence
            if item["role"] == "MAJOR_SCOPE"
        ]
        if major_names:
            items: list[dict[str, Any]] = []
            for name in major_names:
                normalized_name = physical._normalized_name(name)
                matching = [
                    item
                    for item in scope_evidence
                    if normalized_name.rstrip("专业")
                    in physical._normalized_name(item["quote"])
                ]
                if not matching:
                    matching = scope_evidence[:1]
                if not matching:
                    raise RuleModelOutputMalformed(
                        "RULE_MODEL_OUTPUT_MALFORMED: named rule scope "
                        "requires MAJOR_SCOPE evidence"
                    )
                items.append(
                    {
                        "relation": "DIRECT",
                        "source_name": name,
                        "proposer": "LLM",
                        "evidence": [
                            dict(item)
                            for item in matching
                        ],
                    }
                )
            return tuple(items)
        if scope_evidence and any(
            _explicit_all_major_scope_evidence(item["quote"])
            for item in scope_evidence
        ):
            return (
                {
                    "relation": "ALL_MAJORS",
                    "source_name": "所有专业",
                    "proposer": "LLM",
                    "evidence": list(scope_evidence),
                },
            )
        return ()

    def _candidate_for_rule(
        self,
        request: CharterRuleExtractionRequest,
        unit: RuleSourceUnit,
        rule: dict[str, Any],
    ) -> dict[str, Any]:
        normalized_rule = json.loads(json.dumps(rule))
        requirement_error = str(
            normalized_rule.pop("_requirement_compile_error", "") or ""
        )
        scope = normalized_rule.setdefault("scope", {})
        school_level_semantic = (
            self.semantic_identity_version
            in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
        )
        defaults = {
            "application_year": request.charter.application_year,
            "university_id": request.charter.university_id,
        }
        if not school_level_semantic:
            defaults.update({
                "province": (
                    request.charter.provinces[0]
                    if len(request.charter.provinces) == 1
                    else ""
                ),
                "batch": (
                    request.charter.batches[0]
                    if len(request.charter.batches) == 1
                    else ""
                ),
            })
        for key, value in defaults.items():
            if value not in (None, ""):
                scope[key] = value
        candidate = validate_candidate(
            {
                "doc_id": request.charter.document_id,
                "source_unit_id": unit.unit_id,
                "source_section": unit.source_section,
                "source_text": unit.text,
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": normalized_rule,
                "compile_status": (
                    "NEEDS_REVIEW"
                    if requirement_error
                    else "PENDING"
                ),
                "compile_reason": requirement_error,
                "requires_manual_review": bool(requirement_error),
            },
            profile_fields=dict(request.policy.profile_fields),
            plan_rows=[dict(row) for row in request.plan.rows],
        )
        candidate.pop("chunk_id", None)
        candidate["source_unit_id"] = unit.unit_id
        candidate["source_priority"] = SOURCE_PRIORITY_LLM
        candidate["scope_compilation"] = self._compile_scope(
            request,
            normalized_rule,
        )
        compile_status = str(
            candidate["scope_compilation"].get("status") or ""
        )
        scope_valid = compile_status in {
            "COMPILED",
            "PARTIAL",
            "ALL_MAJORS",
            "NOT_APPLICABLE",
        }
        if (
            self.semantic_identity_version
            in SCHOOL_LEVEL_RULE_SEMANTIC_VERSIONS
            and candidate["compile_status"] in {"PENDING", "VALID"}
        ):
            candidate["compile_status"] = "VALID"
        elif (
            scope_valid
            and candidate["compile_status"] in {"PENDING", "VALID"}
        ):
            candidate["compile_status"] = "VALID"
        elif not scope_valid:
            candidate["compile_status"] = "NEEDS_REVIEW"
            candidate["requires_manual_review"] = True
            code = str(
                (
                    candidate["scope_compilation"].get("diagnostics")
                    or [{}]
                )[0].get("code")
                or f"MAJOR_SCOPE_{compile_status}"
            )
            candidate["compile_reason"] = "; ".join(
                value
                for value in (
                    str(candidate.get("compile_reason") or ""),
                    code,
                )
                if value
            )[:2000]
        return candidate

    def _compile_scope(
        self,
        request: CharterRuleExtractionRequest,
        rule: dict[str, Any],
    ) -> dict[str, Any]:
        adapter = request.plan.province_adapter
        if adapter is None:
            return {
                "scope_basis": str(rule.get("scope_basis") or ""),
                "source_major_names": list(rule.get("major_names") or []),
                "status": "NEEDS_REVIEW",
                "offers": [],
                "matches": [],
                "missing_major_names": [],
                "ambiguous_major_names": [],
                "diagnostics": [
                    {"code": "PROVINCE_ADAPTER_MISSING"}
                ],
                "adapter_version": "",
                "adapter_sha256": "",
                "plan_snapshot_sha256": "",
                "dependency_sha256": "",
            }
        contexts = [
            {
                "province": (
                    request.charter.provinces[0]
                    if len(request.charter.provinces) == 1
                    else adapter.province
                ),
                "application_year": request.charter.application_year,
                "category": category,
                "batch": batch,
            }
            for category in (
                request.charter.categories or ("",)
            )
            for batch in (
                request.charter.batches or ("",)
            )
        ]
        return compile_major_scope(
            scope_basis=str(rule.get("scope_basis") or ""),
            major_names=tuple(rule.get("major_names") or ()),
            academic_unit_names=tuple(
                rule.get("academic_unit_names") or ()
            ),
            special_plan_names=tuple(
                rule.get("special_plan_names") or ()
            ),
            applicable_provinces=tuple(
                rule.get("applicable_provinces") or ()
            ),
            excluded_major_names=tuple(
                rule.get("excluded_major_names") or ()
            ),
            evidence=tuple(rule.get("evidence") or ()),
            allowed_contexts=tuple(contexts),
            plan_rows=request.plan.rows,
            province_adapter=adapter,
        )

    def _failed_result(
        self,
        request: CharterRuleExtractionRequest,
        source_units: RuleSourceUnitSet,
        cue_inventory: HardCueInventory,
        snapshot: str,
        code: str,
        message: str,
        *,
        cause: Exception | None = None,
    ) -> CharterRuleExtractionResult:
        return CharterRuleExtractionResult(
            source_revision_id=request.charter.source_revision_id,
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            source_units=source_units,
            hard_cue_inventory=cue_inventory,
            parsed_chunk_count=0,
            candidates=(),
            source_unit_count=len(source_units.units),
            failure=CharterRuleExtractionFailure(
                code=code,
                message=message,
                cause=cause,
            ),
        )


class LegacyCharterRuleExtraction:
    def extract(
        self,
        request: CharterRuleExtractionRequest,
    ) -> CharterRuleExtractionResult:
        chunks = charter_chunks(request.charter.text)
        chunk_rows = extraction_chunks(request.charter, chunks)
        snapshot = source_snapshot_sha256(chunk_rows)
        source_units = request.source_units or enumerate_rule_source_units(
            revision_id=request.charter.source_revision_id,
            text=request.charter.text,
            structure=request.charter.parse_structure,
            structure_sha256=request.charter.parse_structure_sha256,
        )
        cue_inventory = inventory_hard_cues(source_units.units)
        if not chunk_rows:
            return CharterRuleExtractionResult(
                source_revision_id=request.charter.source_revision_id,
                extraction_version=request.policy.version,
                source_snapshot_sha256=snapshot,
                source_units=source_units,
                hard_cue_inventory=cue_inventory,
                parsed_chunk_count=0,
                candidates=(),
                failure=CharterRuleExtractionFailure(
                    code="PARSED_TEXT_EMPTY",
                    message="PARSED_TEXT_EMPTY",
                ),
            )
        candidate_plan_text = _candidate_plan_text(request.plan.rows)
        candidates: list[dict[str, Any]] = []
        templates: dict[str, dict[str, Any]] = {}
        try:
            for chunk in chunk_rows:
                try:
                    output = request.rule_model.extract(
                        RuleModelRequest(
                            legacy_chunk_id=chunk["chunk_id"],
                            school_name=request.charter.school_name,
                            application_year=request.charter.application_year,
                            section_path=chunk["section_path"],
                            context_text=chunk["context_text"],
                            source_text=chunk["text"],
                            source_sha256=chunk["text_sha256"],
                            profile_fields=request.policy.profile_fields,
                            candidate_plan_text=candidate_plan_text,
                            extraction_skill=request.policy.extraction_skill,
                        )
                    )
                except RuleModelSchemaRejected as exc:
                    output = {
                        "clause_classification": "UNSUPPORTED",
                        "rules": [],
                    }
                    chunk_candidates = [
                        validate_candidate(
                            {
                                "doc_id": chunk["doc_id"],
                                "chunk_id": chunk["chunk_id"],
                                "source_section": chunk["section_path"],
                                "source_text": chunk["text"],
                                "clause_classification": "UNSUPPORTED",
                                "normalized_rule": None,
                                "compile_status": "NEEDS_REVIEW",
                                "compile_reason": (
                                    "RULE_EXTRACT_SCHEMA_REJECTED: "
                                    + str(exc)[:1000]
                                ),
                            },
                            profile_fields=dict(
                                request.policy.profile_fields
                            ),
                        )
                    ]
                else:
                    chunk_candidates = candidate_rows(
                        chunk,
                        dict(output),
                        profile_fields=dict(request.policy.profile_fields),
                        plan_rows=[dict(row) for row in request.plan.rows],
                    )
                    chunk_candidates = apply_explicit_major_scope(
                        chunk_candidates,
                        source_text=chunk["text"],
                        plan_rows=[dict(row) for row in request.plan.rows],
                    )

                physical_candidates = derive_physical_restriction_candidates(
                    chunk=chunk,
                    plan_rows=[dict(row) for row in request.plan.rows],
                    province_adapter=request.plan.province_adapter,
                )
                physical_templates = derive_physical_rule_templates(chunk)
                for template in physical_templates:
                    templates[template["template_id"]] = template
                _attach_physical_template_ids(
                    physical_candidates,
                    physical_templates,
                )
                for candidate in chunk_candidates:
                    normalized_rule = candidate.get("normalized_rule")
                    if not isinstance(normalized_rule, dict):
                        continue
                    template = derive_candidate_rule_template(
                        chunk,
                        normalized_rule,
                        [dict(row) for row in request.plan.rows],
                    )
                    if template is None:
                        continue
                    templates[template["template_id"]] = template
                    candidate["rule_template_id"] = template["template_id"]
                candidates.extend(
                    physical.hybridize_physical_scope_candidates(
                        chunk_candidates,
                        physical_candidates,
                        plan_rows=[
                            dict(row) for row in request.plan.rows
                        ],
                        province_adapter=request.plan.province_adapter,
                    )
                )
        except Exception as exc:
            return CharterRuleExtractionResult(
                source_revision_id=request.charter.source_revision_id,
                extraction_version=request.policy.version,
                source_snapshot_sha256=snapshot,
                source_units=source_units,
                hard_cue_inventory=cue_inventory,
                parsed_chunk_count=len(chunk_rows),
                candidates=tuple(candidates),
                rule_templates=tuple(templates.values()),
                failure=CharterRuleExtractionFailure(
                    code="RULE_MODEL_FAILED",
                    message=str(exc),
                    cause=exc,
                ),
            )
        return CharterRuleExtractionResult(
            source_revision_id=request.charter.source_revision_id,
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            source_units=source_units,
            hard_cue_inventory=cue_inventory,
            parsed_chunk_count=len(chunk_rows),
            candidates=tuple(candidates),
            rule_templates=tuple(templates.values()),
        )
