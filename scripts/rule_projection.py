"""Deterministic province projection for school-level rule templates."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any, Callable

import charter_physical_rules as physical
import academic_unit_resolution
import major_class_resolution
from charter_major_names import canonical_major_name, ordered_canonical_major_names
from charter_rule_scope_contract import (
    canonical_province_name,
    normalize_academic_unit_name,
    normalize_academic_unit_names,
    normalize_special_plan_names,
    row_matches_special_plan_names,
)
from charter_rule_v1_scope import canonical_v1_scope_exclusions
from charter_rule_templates import (
    bind_rule_template,
    row_matches_exception_selector,
)
from enrollment_plan_support import (
    PLAN_PROGRAM_NORMAL,
    resolved_plan_program_type,
    v1_supported_plan_rows,
)
from province_adapter import ProvinceAdapter, load_province_adapter


APPLICABILITY_ALL = "ALL_PLAN_PROVINCES"
APPLICABILITY_LISTED = "LISTED_PROVINCES"
APPLICABILITY_EXCLUDED = "EXCLUDED_PROVINCES"

QUALITY_CLEAN = "CLEAN"
QUALITY_EXCEPTION = "EXCEPTION"
QUALITY_HIGH_RISK = "HIGH_RISK"
QUALITY_NOT_APPLICABLE = "NOT_APPLICABLE"
QUALITY_UNSUPPORTED_SPECIAL_PLAN = "UNSUPPORTED_SPECIAL_PLAN"

BLOCKING_MAJOR_GROUP_CONTEXT_AMBIGUOUS = (
    "MAJOR_GROUP_CONTEXT_AMBIGUOUS"
)
BLOCKING_UNSUPPORTED_SPECIAL_PLAN = "UNSUPPORTED_SPECIAL_PLAN"
BLOCKING_UNRESOLVED_ACADEMIC_UNIT = "UNRESOLVED_ACADEMIC_UNIT"

SAMPLE_PENDING = "PENDING"
SAMPLE_NOT_REQUIRED = "NOT_REQUIRED"


def _distinct_major_groups(
    rows: list[dict[str, Any]],
) -> set[str]:
    groups: set[str] = set()
    for row in rows:
        normalized = physical._normalized_name(
            str(row.get("major_group") or "")
        )
        if normalized:
            groups.add(normalized)
    return groups


def _major_group_requires_single_context(
    template: dict[str, Any],
) -> bool:
    return (
        str(
            template.get("source_scope_basis")
            or template.get("scope_basis")
            or ""
        )
        == "MAJOR_GROUP"
        and not [
            name
            for name in template.get("major_names") or ()
            if str(name).strip()
        ]
    )


def _sha256_json(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _province_set(values: Any) -> tuple[str, ...]:
    if values is None:
        return ()
    if not isinstance(values, (list, tuple, set)):
        raise ValueError("province applicability must be an array")
    normalized: set[str] = set()
    for value in values:
        raw = str(value).strip()
        if not raw:
            continue
        province = canonical_province_name(raw)
        if not province:
            raise ValueError(f"unsupported province applicability: {raw}")
        normalized.add(province)
    return tuple(sorted(normalized))


def normalize_applicability(
    template: dict[str, Any],
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    mode = str(
        template.get("applicability_mode") or APPLICABILITY_ALL
    ).strip()
    applicable = _province_set(template.get("applicable_provinces"))
    excluded = _province_set(template.get("excluded_provinces"))
    if mode == APPLICABILITY_ALL:
        if applicable or excluded:
            raise ValueError("ALL_PLAN_PROVINCES cannot list provinces")
    elif mode == APPLICABILITY_LISTED:
        if not applicable or excluded:
            raise ValueError(
                "LISTED_PROVINCES requires applicable and no excluded provinces"
            )
    elif mode == APPLICABILITY_EXCLUDED:
        if applicable or not excluded:
            raise ValueError(
                "EXCLUDED_PROVINCES requires excluded and no applicable provinces"
            )
    else:
        raise ValueError(f"unsupported applicability mode: {mode}")
    return mode, applicable, excluded


def applicable_plan_provinces(
    template: dict[str, Any],
    plan_rows: list[dict[str, Any]],
    selected_provinces: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    mode, applicable, excluded = normalize_applicability(template)
    plan_provinces = {
        str(row.get("province") or "").strip()
        for row in plan_rows
        if str(row.get("province") or "").strip()
    }
    if mode == APPLICABILITY_ALL:
        selected = plan_provinces
    elif mode == APPLICABILITY_LISTED:
        selected = plan_provinces.intersection(applicable)
    else:
        selected = plan_provinces.difference(excluded)
    if selected_provinces is not None:
        selected = selected.intersection(
            _province_set(selected_provinces)
        )
    return tuple(sorted(selected))


def plan_snapshot_sha256(plan_rows: list[dict[str, Any]]) -> str:
    normalized = sorted(
        (
            {
                "province": str(row.get("province") or ""),
                "category": str(row.get("category") or ""),
                "batch": str(row.get("batch") or ""),
                "major_group": str(row.get("major_group") or ""),
                "major_code": str(row.get("major_code") or ""),
                "major_name": str(row.get("major_name") or ""),
                "major_note": str(row.get("major_note") or ""),
                "plan_program_type": resolved_plan_program_type(row),
                "tuition": academic_unit_resolution.row_tuition(row),
                "application_year": int(
                    row.get("year")
                    or row.get("application_year")
                    or 0
                ),
            }
            for row in plan_rows
        ),
        key=lambda row: (
            row["province"],
            row["category"],
            row["batch"],
            row["major_group"],
            row["major_code"],
            row["major_name"],
            row["major_note"],
            row["plan_program_type"],
            row["tuition"],
            row["application_year"],
        ),
    )
    return _sha256_json(normalized)


def template_snapshot_sha256(template: dict[str, Any]) -> str:
    mode, applicable, excluded = normalize_applicability(template)
    source_scope = {
        "scope_basis": str(template.get("source_scope_basis") or ""),
        "source_major_names": sorted(
            {
                str(value)
                for value in template.get("source_major_names") or []
                if str(value)
            }
        ),
        "academic_unit_names": sorted(
            {
                str(value)
                for value in template.get("academic_unit_names") or []
                if str(value)
            }
        ),
        "excluded_major_selectors": sorted(
            {
                str(value)
                for value in template.get("excluded_major_selectors") or []
                if str(value)
            }
        ),
        "all_majors_explicit": bool(
            template.get("all_majors_explicit")
        ),
        "source_scope_evidence": list(
            template.get("source_scope_evidence") or []
        ),
    }
    v1_exclusions = canonical_v1_scope_exclusions(
        template.get("v1_scope_exclusions")
    )
    if v1_exclusions:
        source_scope["v1_scope_exclusions"] = v1_exclusions
    if template.get("semantic_identity_sha256"):
        return _sha256_json(
            {
                "version": "semantic-template-v1",
                "semantic_rule_id": str(
                    template.get("semantic_rule_id") or ""
                ),
                "semantic_identity_sha256": str(
                    template["semantic_identity_sha256"]
                ),
                "university_id": int(
                    template.get("university_id") or 0
                ),
                "application_year": int(
                    template.get("application_year") or 0
                ),
                "rule_type": str(template.get("rule_type") or ""),
                "canonical_expression": template.get(
                    "canonical_expression"
                )
                or {},
                "canonical_major_scope": template.get(
                    "canonical_major_scope"
                )
                or {},
                "major_selectors": sorted(
                    {
                        str(value)
                        for value in template.get("major_names") or []
                        if str(value)
                    }
                ),
                "special_plan_names": sorted(
                    set(
                        normalize_special_plan_names(
                            template.get("special_plan_names")
                        )
                    )
                ),
                "academic_unit_names": normalize_academic_unit_names(
                    template.get("academic_unit_names")
                ),
                "applicability_mode": mode,
                "applicable_provinces": list(applicable),
                "excluded_provinces": list(excluded),
                "source_scope": source_scope,
            }
        )
    return _sha256_json(
        {
            "template_id": str(template.get("template_id") or ""),
            "university_id": int(template.get("university_id") or 0),
            "application_year": int(template.get("application_year") or 0),
            "source_revision_id": str(
                template.get("source_revision_id") or ""
            ),
            "source_chunk_id": str(template.get("source_chunk_id") or ""),
            "source_sha256": str(template.get("source_sha256") or ""),
            "rule_key": str(template.get("rule_key") or ""),
            "rule_type": str(template.get("rule_type") or ""),
            "expression": template.get("expression") or {},
            "required_profile_fields": (
                template.get("required_profile_fields") or []
            ),
            "reason_code": str(template.get("reason_code") or ""),
            "major_selectors": list(template.get("major_names") or []),
            "special_plan_names": normalize_special_plan_names(
                template.get("special_plan_names")
            ),
            "academic_unit_names": normalize_academic_unit_names(
                template.get("academic_unit_names")
            ),
            "applicability_mode": mode,
            "applicable_provinces": list(applicable),
            "excluded_provinces": list(excluded),
            "source_scope": source_scope,
        }
    )


def projection_dependency_sha256(
    *,
    template: dict[str, Any],
    rule_set_id: str,
    data_revision_id: str,
    province: str,
    category: str,
    batch: str,
    plan_rows: list[dict[str, Any]],
    adapter: ProvinceAdapter,
    major_class_resolutions: MajorClassResolutionLookup | None = None,
    academic_unit_resolutions: dict[
        str,
        academic_unit_resolution.AcademicUnitResolution,
    ] | None = None,
    confirmed_academic_unit_not_offered: set[
        tuple[str, str, str]
    ] | None = None,
) -> str:
    normalized_major_classes = (
        _normalized_major_class_resolutions(
            major_class_resolutions
        )
    )
    class_snapshot = {
        name: [asdict(resolution) for resolution in resolutions]
        for name, resolutions in sorted(
            normalized_major_classes.items()
        )
    }
    relevant_academic_unit_names = set(
        normalize_academic_unit_names(
            template.get("academic_unit_names")
        )
    )
    academic_unit_snapshot = {
        name: asdict(resolution)
        for name, resolution in sorted(
            (academic_unit_resolutions or {}).items()
        )
        if name in relevant_academic_unit_names
    }
    relevant_not_offered = sorted(
        list(value)
        for value in (
            confirmed_academic_unit_not_offered or set()
        )
        if (
            value[0] in relevant_academic_unit_names
            and value[1] == province
            and value[2] == data_revision_id
        )
    )
    return _sha256_json(
        {
            "template_sha256": template_snapshot_sha256(template),
            "rule_set_id": rule_set_id,
            "data_revision_id": data_revision_id,
            "province": province,
            "application_year": int(template["application_year"]),
            "category": category,
            "batch": batch,
            "adapter_version": adapter.adapter_version,
            "adapter_sha256": adapter.adapter_sha256,
            "alias_snapshot_sha256": _sha256_json(
                adapter.major_name_aliases
            ),
            "major_class_resolution_sha256": _sha256_json(
                class_snapshot
            ),
            "academic_unit_resolution_sha256": _sha256_json(
                academic_unit_snapshot
            ),
            "academic_unit_not_offered_sha256": _sha256_json(
                relevant_not_offered
            ),
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
        }
    )


DEFINITION_CONFLICT_REASON = "MAJOR_CLASS_SCOPE_CONFLICT"

MajorClassResolutionValue = (
    major_class_resolution.MajorClassResolution
    | Sequence[major_class_resolution.MajorClassResolution]
)
MajorClassResolutionLookup = Mapping[
    str,
    MajorClassResolutionValue,
]


def _resolution_identity(
    resolution: major_class_resolution.MajorClassResolution,
) -> str:
    return (
        str(resolution.definition_key or "").strip()
        or str(resolution.resolution_id or "").strip()
        or _sha256_json(asdict(resolution))
    )


def _normalized_major_class_resolutions(
    values: MajorClassResolutionLookup | None,
) -> dict[str, list[major_class_resolution.MajorClassResolution]]:
    result: dict[
        str,
        list[major_class_resolution.MajorClassResolution],
    ] = {}
    for raw_name, raw_value in (values or {}).items():
        normalized_name = canonical_major_name(raw_name)
        if not normalized_name:
            continue
        resolutions = (
            [raw_value]
            if isinstance(
                raw_value,
                major_class_resolution.MajorClassResolution,
            )
            else list(raw_value)
        )
        by_identity: dict[
            str,
            major_class_resolution.MajorClassResolution,
        ] = {}
        for resolution in resolutions:
            identity = _resolution_identity(resolution)
            by_identity.setdefault(identity, resolution)
        result[normalized_name] = sorted(
            by_identity.values(),
            key=lambda item: (
                item.definition_key,
                item.resolution_id,
                item.status,
            ),
        )
    return result


def _effective_resolution_status(
    resolution: major_class_resolution.MajorClassResolution,
    binding_scope_key: str,
) -> str:
    if (
        resolution.status
        == major_class_resolution.CONFIRMED_NOT_OFFERED
        and resolution.resolution_scope_key != binding_scope_key
    ):
        return (
            major_class_resolution.AUTO_VERIFIED
            if resolution.member_major_names
            else major_class_resolution.UNRESOLVED
        )
    return resolution.status


def _row_matching_names(row: dict[str, Any]) -> set[str]:
    return {
        *physical._plan_aliases(row),
        *(
            physical._normalized_name(name)
            for name in physical._contained_majors(row)
        ),
    }


def _row_category_match(
    row: dict[str, Any],
    source_class_name: str,
) -> bool:
    category_name = physical._normalized_name(
        canonical_major_name(source_class_name)
    )
    return category_name in _row_matching_names(row)


def _row_definition_match(
    row: dict[str, Any],
    source_class_name: str,
    resolution: major_class_resolution.MajorClassResolution,
) -> tuple[str, str] | None:
    aliases = _row_matching_names(row)
    category_name = physical._normalized_name(
        canonical_major_name(source_class_name)
    )
    if category_name in aliases:
        return "CATEGORY", source_class_name
    for member_name in resolution.member_major_names:
        normalized = physical._normalized_name(
            canonical_major_name(member_name)
        )
        if normalized in aliases:
            return "MEMBER", str(member_name)
    return None


def _select_definition_for_row(
    definitions: Sequence[major_class_resolution.MajorClassResolution],
    row: dict[str, Any],
) -> tuple[
    major_class_resolution.MajorClassResolution | None,
    list[major_class_resolution.MajorClassResolution],
]:
    scoped = [
        item for item in definitions if item.definition_scope
    ]
    context_matches = [
        item
        for item in scoped
        if major_class_resolution.definition_scope_matches_row(
            item.definition_scope,
            row,
            include_note_hash=False,
        )
    ]
    if context_matches:
        exact_matches = [
            item
            for item in context_matches
            if major_class_resolution.definition_scope_matches_row(
                item.definition_scope,
                row,
                include_note_hash=True,
            )
        ]
        candidates = exact_matches or context_matches
        candidates = list(
            {
                _resolution_identity(item): item
                for item in candidates
            }.values()
        )
        if len(candidates) == 1:
            return candidates[0], []
        return None, candidates

    unscoped_plan_note_sources = {
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_CANDIDATE,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_CONFLICT,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_AMBIGUOUS,
    }
    school_global = [
        item
        for item in definitions
        if (
            not item.definition_scope
            and item.source_type
            != major_class_resolution.SOURCE_NATIONAL_CATALOG
            and (
                not scoped
                or item.source_type
                not in unscoped_plan_note_sources
            )
        )
    ]
    school_global = list(
        {
            _resolution_identity(item): item
            for item in school_global
        }.values()
    )
    if school_global:
        if len(school_global) == 1:
            return school_global[0], []
        return None, school_global

    national = [
        item
        for item in definitions
        if (
            not item.definition_scope
            and item.source_type
            == major_class_resolution.SOURCE_NATIONAL_CATALOG
        )
    ]
    national = list(
        {
            _resolution_identity(item): item
            for item in national
        }.values()
    )
    if len(national) == 1:
        return national[0], []
    if len(national) > 1:
        return None, national
    return None, []


def _selected_definition_trace(
    resolution: major_class_resolution.MajorClassResolution,
    matched_rows: Sequence[dict[str, str]] = (),
) -> dict[str, Any]:
    return {
        "resolution_id": resolution.resolution_id,
        "definition_key": resolution.definition_key,
        "definition_scope": dict(
            resolution.definition_scope or {}
        ),
        "status": resolution.status,
        "source_type": resolution.source_type,
        "source_version": resolution.source_version,
        "source_snapshot_id": resolution.source_snapshot_id,
        "source_extraction_run_id": (
            resolution.source_extraction_run_id
        ),
        "member_major_names": list(resolution.member_major_names),
        "member_majors": [
            dict(member) for member in resolution.member_majors
        ],
        "evidence_summary": resolution.evidence_summary,
        "matched_plan_rows": list(matched_rows),
    }


def _single_value(
    values: Sequence[Any],
) -> Any:
    unique: list[Any] = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return unique[0] if len(unique) == 1 else ""


def _resolve_major_class_selectors(
    *,
    template: dict[str, Any],
    major_class_resolutions: MajorClassResolutionLookup,
    binding_rows: list[dict[str, Any]],
    binding_scope_key: str,
    adapter: ProvinceAdapter,
) -> tuple[
    dict[str, Any],
    dict[str, list[dict[str, Any]]],
    list[str],
    list[dict[str, Any]],
]:
    resolved_names: list[str] = []
    selector_row_matches: dict[str, list[dict[str, Any]]] = {}
    unresolved_names: list[str] = []
    diagnostics: list[dict[str, Any]] = []
    for raw_name in template.get("major_names") or []:
        source_name = str(raw_name or "").strip()
        if not source_name:
            continue
        normalized = canonical_major_name(source_name)
        definitions = major_class_resolutions.get(normalized, [])
        if not definitions:
            resolved_names.append(source_name)
            continue

        selected_by_identity: dict[
            str,
            major_class_resolution.MajorClassResolution,
        ] = {}
        conflict_by_identity: dict[
            str,
            major_class_resolution.MajorClassResolution,
        ] = {}
        matched_rows_by_identity: dict[str, list[dict[str, Any]]] = {}
        matched_plan_rows: list[dict[str, Any]] = []
        direct_category_rows: list[dict[str, Any]] = []
        matched_row_objects: list[dict[str, Any]] = []
        non_executable_statuses: list[str] = []
        conflict_rows: list[dict[str, Any]] = []
        not_offered_for_binding = False

        for row in binding_rows:
            selected, conflicts = _select_definition_for_row(
                definitions,
                row,
            )
            if conflicts:
                conflict_rows.append(
                    {
                        "major_group": str(
                            row.get("major_group") or ""
                        ),
                        "major_code": str(
                            row.get("major_code") or ""
                        ),
                        "major_name": str(
                            row.get("major_name") or ""
                        ),
                        "candidate_definition_keys": sorted(
                            str(
                                item.definition_key
                                or item.resolution_id
                            )
                            for item in conflicts
                        ),
                    }
                )
                for item in conflicts:
                    conflict_by_identity[
                        _resolution_identity(item)
                    ] = item
                continue
            if selected is None:
                if _row_category_match(row, source_name):
                    direct_category_rows.append(row)
                    matched_row_objects.append(row)
                    matched_plan_rows.append(
                        {
                            "major_group": str(
                                row.get("major_group") or ""
                            ),
                            "major_code": str(
                                row.get("major_code") or ""
                            ),
                            "major_name": str(
                                row.get("major_name") or ""
                            ),
                            "match_kind": "CATEGORY",
                            "matched_source_name": source_name,
                            "selected_resolution_id": "",
                            "selected_definition_key": "",
                            "selected_definition_scope": {},
                        }
                    )
                continue

            identity = _resolution_identity(selected)
            selected_by_identity[identity] = selected
            effective_status = _effective_resolution_status(
                selected,
                binding_scope_key,
            )
            if (
                effective_status
                == major_class_resolution.CONFIRMED_NOT_OFFERED
            ):
                if selected.resolution_scope_key == binding_scope_key:
                    not_offered_for_binding = True
                continue
            if (
                effective_status
                != major_class_resolution.AUTO_VERIFIED
            ):
                non_executable_statuses.append(effective_status)
                continue
            match = _row_definition_match(
                row,
                source_name,
                selected,
            )
            if match is None:
                continue
            match_kind, matched_source_name = match
            matched_row = {
                "major_group": str(
                    row.get("major_group") or ""
                ),
                "major_code": str(row.get("major_code") or ""),
                "major_name": str(row.get("major_name") or ""),
                "match_kind": match_kind,
                "matched_source_name": matched_source_name,
                "selected_resolution_id": selected.resolution_id,
                "selected_definition_key": selected.definition_key,
                "selected_definition_scope": dict(
                    selected.definition_scope or {}
                ),
            }
            matched_plan_rows.append(matched_row)
            matched_row_objects.append(row)
            matched_rows_by_identity.setdefault(
                identity,
                [],
            ).append(matched_row)

        conflicting = bool(conflict_rows)
        has_non_executable = bool(non_executable_statuses)
        all_selected = {
            **selected_by_identity,
            **conflict_by_identity,
        }
        if conflicting or has_non_executable:
            unresolved_names.append(normalized)
            status = (
                "CONFLICT"
                if conflicting
                else non_executable_statuses[0]
            )
            diagnostics.append(
                _major_class_diagnostic(
                    source_name=source_name,
                    status=status,
                    definitions=list(all_selected.values()),
                    matched_plan_rows=[],
                    matched_rows_by_identity={
                        identity: [
                            {
                                key: value
                                for key, value in row.items()
                                if key
                                not in {
                                    "selected_resolution_id",
                                    "selected_definition_key",
                                    "selected_definition_scope",
                                }
                            }
                            for row in rows
                        ]
                        for identity, rows
                        in matched_rows_by_identity.items()
                    },
                    conflicting=conflicting,
                    conflict_rows=conflict_rows,
                    not_applicable_reason="",
                )
            )
            continue

        selector_key = adapter.normalize_major_name(
            canonical_major_name(source_name)
        )
        if selected_by_identity:
            selector_row_matches[selector_key] = matched_row_objects
            if not_offered_for_binding:
                selector_row_matches[selector_key] = []
            resolved_names.append(source_name)
            diagnostics.append(
                _major_class_diagnostic(
                    source_name=source_name,
                    status=_single_value(
                        [
                            _effective_resolution_status(
                                item,
                                binding_scope_key,
                            )
                            for item in selected_by_identity.values()
                        ]
                    )
                    or major_class_resolution.AUTO_VERIFIED,
                    definitions=list(
                        selected_by_identity.values()
                    ),
                    matched_plan_rows=matched_plan_rows,
                    matched_rows_by_identity={
                        identity: [
                            {
                                key: value
                                for key, value in row.items()
                                if key
                                not in {
                                    "selected_resolution_id",
                                    "selected_definition_key",
                                    "selected_definition_scope",
                                }
                            }
                            for row in rows
                        ]
                        for identity, rows
                        in matched_rows_by_identity.items()
                    },
                    conflicting=False,
                    conflict_rows=[],
                    not_applicable_reason=(
                        "CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN"
                        if not matched_plan_rows
                        else ""
                    ),
                )
            )
            continue

        if direct_category_rows:
            selector_row_matches[selector_key] = matched_row_objects
            resolved_names.append(source_name)
            continue

        resolved_names.append(source_name)
        selector_row_matches[selector_key] = []
        diagnostics.append(
            _major_class_diagnostic(
                source_name=source_name,
                status="NOT_APPLICABLE",
                definitions=[],
                matched_plan_rows=[],
                matched_rows_by_identity={},
                conflicting=False,
                conflict_rows=[],
                not_applicable_reason=(
                    "CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN"
                ),
            )
        )

    resolved = dict(template)
    resolved["major_names"] = ordered_canonical_major_names(
        resolved_names
    )
    return (
        resolved,
        selector_row_matches,
        unresolved_names,
        diagnostics,
    )


def _major_class_diagnostic(
    *,
    source_name: str,
    status: str,
    definitions: Sequence[
        major_class_resolution.MajorClassResolution
    ],
    matched_plan_rows: Sequence[Mapping[str, Any]],
    matched_rows_by_identity: Mapping[
        str,
        Sequence[Mapping[str, Any]],
    ],
    conflicting: bool,
    conflict_rows: Sequence[Mapping[str, Any]],
    not_applicable_reason: str,
) -> dict[str, Any]:
    ordered_definitions = sorted(
        definitions,
        key=lambda item: (
            item.definition_key,
            item.resolution_id,
            item.status,
        ),
    )
    single = (
        ordered_definitions[0]
        if len(ordered_definitions) == 1
        else None
    )
    member_names: list[str] = []
    member_majors: list[dict[str, str]] = []
    if not conflicting:
        for item in ordered_definitions:
            for name in item.member_major_names:
                if name not in member_names:
                    member_names.append(name)
            for member in item.member_majors:
                if member not in member_majors:
                    member_majors.append(dict(member))
    return {
        "source_class_name": source_name,
        "status": status,
        "source_status": (
            single.status if single is not None else status
        ),
        "standard_class_code": (
            single.standard_class_code if single is not None else ""
        ),
        "standard_class_name": (
            single.standard_class_name if single is not None else ""
        ),
        "member_major_names": member_names,
        "member_majors": member_majors,
        "evidence_summary": "；".join(
            dict.fromkeys(
                item.evidence_summary
                for item in ordered_definitions
                if item.evidence_summary
            )
        ),
        "resolution_id": (
            single.resolution_id if single is not None else ""
        ),
        "definition_key": (
            single.definition_key if single is not None else ""
        ),
        "definition_scope": (
            dict(single.definition_scope or {})
            if single is not None
            else {}
        ),
        "catalog_version": (
            single.catalog_version if single is not None else ""
        ),
        "catalog_source_uri": (
            single.catalog_source_uri if single is not None else ""
        ),
        "catalog_coverage_status": (
            single.catalog_coverage_status
            if single is not None
            else ""
        ),
        "source_type": (
            single.source_type if single is not None else ""
        ),
        "source_version": (
            single.source_version if single is not None else ""
        ),
        "source_snapshot_id": (
            single.source_snapshot_id
            if single is not None
            else ""
        ),
        "source_extraction_run_id": (
            single.source_extraction_run_id
            if single is not None
            else ""
        ),
        "matched_plan_rows": [
            dict(row) for row in matched_plan_rows
        ],
        "plan_applicability_status": (
            "CONFLICT"
            if conflicting
            else (
                "NOT_APPLICABLE"
                if not matched_plan_rows
                else "APPLICABLE"
            )
        ),
        "plan_applicability_reason": (
            DEFINITION_CONFLICT_REASON
            if conflicting
            else not_applicable_reason
        ),
        "conflict": conflicting,
        "conflict_reason": (
            DEFINITION_CONFLICT_REASON if conflicting else ""
        ),
        "conflict_plan_rows": [
            dict(row) for row in conflict_rows
        ],
        "selected_definitions": [
            _selected_definition_trace(
                item,
                matched_rows_by_identity.get(
                    _resolution_identity(item),
                    (),
                ),
            )
            for item in ordered_definitions
        ],
    }


def _apply_major_class_plan_matches(
    binding: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> None:
    for diagnostic in diagnostics:
        category_name = physical._normalized_name(
            canonical_major_name(
                diagnostic.get("source_class_name") or ""
            )
        )
        expanded_class_names = {
            category_name,
            *(
                physical._normalized_name(
                    canonical_major_name(name)
                )
                for name in diagnostic.get(
                    "member_major_names",
                )
                or []
                if canonical_major_name(name)
            ),
        }
        binding["missing_major_names"] = [
            name
            for name in binding.get("missing_major_names") or []
            if physical._normalized_name(
                canonical_major_name(name)
            )
            not in expanded_class_names
        ]
        if diagnostic.get("conflict"):
            binding["blocking_reason"] = (
                DEFINITION_CONFLICT_REASON
            )
            binding["missing_reason"] = (
                "同一类别在当前计划行作用域下命中多个不同定义，"
                "不能回退或串用"
            )
        if (
            diagnostic.get("matched_plan_rows")
            and not binding.get("missing_major_names")
            and not binding.get("ambiguous_major_names")
        ):
            binding["missing_reason"] = ""
    if (
        not binding.get("matched_offers")
        and not binding.get("unresolved_major_class_names")
        and not binding.get("blocking_reason")
    ):
        binding["missing_reason"] = (
            "当前省份、科类、批次的完整招生计划未出现该专业类别"
            "或任何成员专业"
        )


def projection_quality(
    *,
    binding: dict[str, Any],
    rule_type: str,
) -> tuple[str, str]:
    if binding.get("exception_clusters"):
        return QUALITY_EXCEPTION, SAMPLE_NOT_REQUIRED
    if not binding.get("matched_offers"):
        return QUALITY_NOT_APPLICABLE, SAMPLE_NOT_REQUIRED
    if rule_type != "SUBJECT_REQUIREMENT":
        return QUALITY_HIGH_RISK, SAMPLE_NOT_REQUIRED
    # 质量抽检是可选的发布后审计，不阻断省份启用。
    return QUALITY_CLEAN, SAMPLE_NOT_REQUIRED


def apply_confirmed_no_plan_matches(
    binding: dict[str, Any],
    confirmed_clusters: set[tuple[str, str]],
) -> None:
    if not confirmed_clusters:
        return
    clusters = list(binding.get("exception_clusters") or [])
    confirmed_invalid_scope = any(
        (
            cluster.get("kind"),
            cluster.get("source_major_name"),
        )
        in confirmed_clusters
        and cluster.get("kind") in {"UNKNOWN_CATEGORY", "UNKNOWN_BATCH"}
        for cluster in clusters
    )
    if confirmed_invalid_scope:
        binding["missing_major_names"] = []
        binding["ambiguous_major_names"] = []
    else:
        confirmed_missing = {
            name
            for kind, name in confirmed_clusters
            if kind == "MISSING_MAJOR"
        }
        confirmed_ambiguous = {
            name
            for kind, name in confirmed_clusters
            if kind == "AMBIGUOUS_MAJOR"
        }
        binding["missing_major_names"] = [
            name
            for name in binding.get("missing_major_names") or []
            if name not in confirmed_missing
        ]
        binding["ambiguous_major_names"] = [
            name
            for name in binding.get("ambiguous_major_names") or []
            if name not in confirmed_ambiguous
        ]
    binding["exception_clusters"] = [
        cluster
        for cluster in clusters
        if (
            cluster.get("kind"),
            cluster.get("source_major_name"),
        )
        not in confirmed_clusters
    ]


def projection_sha256_for_binding(
    dependency_sha256: str,
    binding: dict[str, Any],
) -> str:
    return _sha256_json(
        {
            "dependency_sha256": dependency_sha256,
            "binding": {
                key: value
                for key, value in binding.items()
                if key not in {
                    "dependency_sha256",
                    "projection_sha256",
                    "quality_status",
                    "sample_status",
                }
            },
        }
    )


def _plan_row_identity(row: dict[str, Any]) -> tuple[str, str, str, str, str]:
    return (
        str(row.get("major_group") or ""),
        str(row.get("major_code") or ""),
        str(row.get("major_name") or ""),
        resolved_plan_program_type(row),
        str(row.get("major_note") or ""),
    )


def _special_plan_matched_rows(
    binding: dict[str, Any],
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    matched_keys = {
        (
            str(offer.get("major_group") or ""),
            str(offer.get("major_code") or ""),
        )
        for offer in binding.get("matched_offers") or []
    }
    return [
        row
        for row in rows
        if (
            str(row.get("major_group") or ""),
            str(row.get("major_code") or ""),
        )
        in matched_keys
    ]


def project_rule_template(
    template: dict[str, Any],
    *,
    rule_set_id: str = "",
    data_revision_id: str = "",
    plan_rows: list[dict[str, Any]],
    adapter_loader: Callable[[str, int], ProvinceAdapter] = load_province_adapter,
    major_class_resolutions: MajorClassResolutionLookup | None = None,
    academic_unit_resolutions: dict[
        str,
        academic_unit_resolution.AcademicUnitResolution,
    ] | None = None,
    confirmed_academic_unit_not_offered: set[
        tuple[str, str, str]
    ] | None = None,
    selected_provinces: list[str] | tuple[str, ...] | None = None,
    confirmed_special_plan_not_offered_revisions: set[str] | None = None,
) -> dict[str, Any]:
    application_year = int(template.get("application_year") or 0)
    if application_year <= 0:
        raise ValueError("template application year is required")
    supported_plan_rows = v1_supported_plan_rows(plan_rows)
    applicable = set(
        applicable_plan_provinces(
            template,
            plan_rows,
            selected_provinces=selected_provinces,
        )
    )
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    supported_grouped: dict[
        tuple[str, str, str],
        list[dict[str, Any]],
    ] = {}
    for row in plan_rows:
        province = str(row.get("province") or "").strip()
        category = str(row.get("category") or "").strip()
        batch = str(row.get("batch") or "").strip()
        if province not in applicable or not category or not batch:
            continue
        grouped.setdefault((province, category, batch), []).append(row)
    for row in supported_plan_rows:
        province = str(row.get("province") or "").strip()
        category = str(row.get("category") or "").strip()
        batch = str(row.get("batch") or "").strip()
        if province not in applicable or not category or not batch:
            continue
        supported_grouped.setdefault(
            (province, category, batch),
            [],
        ).append(row)

    bindings = []
    deferred = []
    resolutions = _normalized_major_class_resolutions(
        major_class_resolutions
    )
    academic_resolutions = academic_unit_resolutions or {}
    not_offered_confirmations = (
        confirmed_academic_unit_not_offered or set()
    )
    for province, category, batch in sorted(grouped):
        rows = grouped[(province, category, batch)]
        scope_data_revision_id = str(
            (supported_grouped.get((province, category, batch)) or rows)[0].get(
                "data_revision_id"
            )
            or rows[0].get("data_revision_id")
            or data_revision_id
            or ""
        )
        supported_rows = supported_grouped.get(
            (province, category, batch),
            [],
        )
        try:
            adapter = adapter_loader(province, application_year)
        except ValueError as exc:
            if str(exc).startswith("PROVINCE_ADAPTER_MISSING:"):
                deferred.append(
                    {
                        "province": province,
                        "application_year": application_year,
                        "reason": (
                            "PROVINCE_BINDING_DEFERRED:"
                            f"{province}:{application_year}"
                        ),
                    }
                )
                continue
            raise
        scope_basis = str(
            template.get("source_scope_basis")
            or template.get("scope_basis")
            or ""
        ).strip()
        special_plan_names = normalize_special_plan_names(
            template.get("special_plan_names")
        )
        academic_unit_names = normalize_academic_unit_names(
            template.get("academic_unit_names")
        )
        is_named_special_plan_scope = (
            scope_basis == "SPECIAL_PLAN" and bool(special_plan_names)
        )
        is_academic_unit_scope = (
            scope_basis == "NAMED_ACADEMIC_UNITS"
            and bool(academic_unit_names)
        )
        binding_rows = (
            rows
            if is_named_special_plan_scope or is_academic_unit_scope
            else (supported_rows or rows)
        )
        scope_key = major_class_resolution.resolution_scope_key(
            province=province,
            application_year=application_year,
            category=category,
            batch=batch,
            plan_snapshot_sha256=plan_snapshot_sha256(
                supported_rows or rows
            ),
        )
        (
            expanded_template,
            selector_row_matches,
            unresolved_class_names,
            class_diagnostics,
        ) = _resolve_major_class_selectors(
            template=template,
            major_class_resolutions=resolutions,
            binding_rows=binding_rows,
            binding_scope_key=scope_key,
            adapter=adapter,
        )
        unresolved_academic_unit_names: list[str] = []
        academic_unit_resolution_ids: list[str] = []
        academic_unit_diagnostics: list[dict[str, Any]] = []
        academic_unit_not_offered_names: list[str] = []
        academic_unit_matched_rows: list[dict[str, Any]] = []
        academic_unit_matched_supported_rows: list[dict[str, Any]] = []
        if is_academic_unit_scope:
            matched_all: dict[tuple[str, ...], dict[str, Any]] = {}
            for unit_name in academic_unit_names:
                normalized_unit_name = (
                    normalize_academic_unit_name(unit_name)
                )
                if (
                    normalized_unit_name,
                    province,
                    scope_data_revision_id,
                ) in not_offered_confirmations:
                    academic_unit_not_offered_names.append(
                        normalized_unit_name
                    )
                    academic_unit_diagnostics.append(
                        {
                            "academic_unit_name": normalized_unit_name,
                            "status": "NOT_OFFERED_CONFIRMED",
                            "reason": (
                                "数据治理已确认当前招生数据修订版"
                                "未在本省投放该学院"
                            ),
                        }
                    )
                    continue
                resolution = academic_resolutions.get(
                    normalized_unit_name
                )
                if (
                    resolution is None
                    or not resolution.is_executable
                    or not resolution.member_offerings
                ):
                    unresolved_academic_unit_names.append(
                        normalized_unit_name
                    )
                    academic_unit_diagnostics.append(
                        {
                            "academic_unit_name": normalized_unit_name,
                            "status": (
                                resolution.status
                                if resolution is not None
                                else "MISSING"
                            ),
                            "resolution_id": (
                                resolution.resolution_id
                                if resolution is not None
                                else ""
                            ),
                            "reason": (
                                "学院专业集合尚未确认或无法唯一解析"
                            ),
                        }
                    )
                    continue
                academic_unit_resolution_ids.append(
                    resolution.resolution_id
                )
                unit_rows = [
                    row
                    for row in rows
                    if any(
                        academic_unit_resolution.offering_matches_row(
                            offering, row
                        )
                        for offering in resolution.member_offerings
                    )
                ]
                for row in unit_rows:
                    matched_all[_plan_row_identity(row)] = row
                academic_unit_diagnostics.append(
                    {
                        "academic_unit_name": normalized_unit_name,
                        "resolution_id": resolution.resolution_id,
                        "status": resolution.status,
                        "member_offerings": [
                            dict(offering)
                            for offering in resolution.member_offerings
                        ],
                        "matched_plan_rows": len(unit_rows),
                    }
                )
            supported_identities = {
                _plan_row_identity(row) for row in supported_rows
            }
            academic_unit_matched_rows = [
                matched_all[key] for key in sorted(matched_all)
            ]
            academic_unit_matched_supported_rows = [
                row
                for row in academic_unit_matched_rows
                if _plan_row_identity(row) in supported_identities
            ]
            academic_binder_template = {
                **expanded_template,
                "source_scope_basis": "ALL_MAJORS_EXPLICIT",
                "scope_basis": "ALL_MAJORS_EXPLICIT",
                "major_names": [],
                "academic_unit_names": [],
                "special_plan_names": [],
                "all_majors_explicit": True,
            }
            binding = bind_rule_template(
                academic_binder_template,
                plan_rows=academic_unit_matched_supported_rows,
                rule_set_id=rule_set_id,
                data_revision_id=scope_data_revision_id,
                province=province,
                category=category,
                batch=batch,
                province_adapter=adapter,
            )
            binding["scope_basis"] = "NAMED_ACADEMIC_UNITS"
            binding["academic_unit_names"] = academic_unit_names
            binding["special_plan_names"] = []
            binding["missing_academic_unit_names"] = []
        else:
            binding = bind_rule_template(
                expanded_template,
                plan_rows=binding_rows,
                rule_set_id=rule_set_id,
                data_revision_id=scope_data_revision_id,
                province=province,
                category=category,
                batch=batch,
                province_adapter=adapter,
                selector_row_matches=selector_row_matches,
            )
        binding["academic_unit_resolution_ids"] = sorted(
            set(academic_unit_resolution_ids)
        )
        binding["unresolved_academic_unit_names"] = list(
            unresolved_academic_unit_names
        )
        binding["academic_unit_diagnostics"] = list(
            academic_unit_diagnostics
        )
        binding["academic_unit_not_offered_names"] = list(
            academic_unit_not_offered_names
        )
        binding.setdefault("blocking_reason", "")
        special_plan_match_status = ""
        if is_named_special_plan_scope:
            probe_matched_rows = _special_plan_matched_rows(binding, rows)
            supported_identities = {
                _plan_row_identity(row) for row in supported_rows
            }
            supported_matched_rows = [
                row
                for row in probe_matched_rows
                if _plan_row_identity(row) in supported_identities
            ]
            if supported_matched_rows:
                binding = bind_rule_template(
                    expanded_template,
                    plan_rows=supported_matched_rows,
                    rule_set_id=rule_set_id,
                    data_revision_id=scope_data_revision_id,
                    province=province,
                    category=category,
                    batch=batch,
                    province_adapter=adapter,
                    selector_row_matches=selector_row_matches,
                )
                special_plan_match_status = "MATCHED"
            elif probe_matched_rows:
                special_plan_match_status = "V1_UNSUPPORTED"
            elif special_plan_names:
                special_plan_match_status = "NOT_FOUND"
            else:
                special_plan_match_status = "MISSING_SELECTOR"
        binding["special_plan_match_status"] = special_plan_match_status
        binding["unresolved_major_class_names"] = list(
            unresolved_class_names
        )
        _apply_major_class_plan_matches(
            binding,
            class_diagnostics,
        )
        binding["major_class_diagnostics"] = class_diagnostics
        binding["major_class_resolution_ids"] = sorted(
            {
                resolution_id
                for item in class_diagnostics
                for resolution_id in (
                    [
                        str(item.get("resolution_id") or "")
                    ]
                    + [
                        str(selected.get("resolution_id") or "")
                        for selected in item.get(
                            "selected_definitions",
                        )
                        or []
                    ]
                )
                if resolution_id
            }
        )
        dependency_sha256 = projection_dependency_sha256(
            template=template,
            rule_set_id=rule_set_id,
            data_revision_id=scope_data_revision_id,
            province=province,
            category=category,
            batch=batch,
            plan_rows=rows,
            adapter=adapter,
            major_class_resolutions=resolutions,
            academic_unit_resolutions=academic_resolutions,
            confirmed_academic_unit_not_offered=(
                not_offered_confirmations
            ),
        )
        academic_unit_special_plan_only = (
            is_academic_unit_scope
            and bool(academic_unit_matched_rows)
            and not academic_unit_matched_supported_rows
        )
        academic_unit_unresolved = bool(
            unresolved_academic_unit_names
        )
        unsupported_special_plan_only = (
            is_named_special_plan_scope
            and special_plan_match_status != "MATCHED"
        ) or (
            not is_named_special_plan_scope
            and not is_academic_unit_scope
            and not supported_rows
            and any(
                resolved_plan_program_type(row) != PLAN_PROGRAM_NORMAL
                for row in rows
            )
        ) or academic_unit_special_plan_only
        confirmed_special_plan_not_offered = (
            is_named_special_plan_scope
            and special_plan_match_status == "NOT_FOUND"
            and scope_data_revision_id
            in (confirmed_special_plan_not_offered_revisions or set())
        )
        if confirmed_special_plan_not_offered:
            unsupported_special_plan_only = False
        empty_major_selector = (
            not is_named_special_plan_scope
            and not is_academic_unit_scope
            and not list(expanded_template.get("major_names") or [])
            and not unresolved_class_names
            and scope_basis
            not in {"ALL_MAJORS_EXPLICIT", "MAJOR_GROUP"}
            and not bool(expanded_template.get("all_majors_explicit"))
        )
        major_group_context_ambiguous = (
            not unsupported_special_plan_only
            and not empty_major_selector
            and _major_group_requires_single_context(template)
            and len(_distinct_major_groups(binding_rows)) > 1
        )
        if unsupported_special_plan_only:
            binding["status"] = "NO_MATCH"
            binding["matched_major_codes"] = []
            binding["matched_offers"] = []
            binding["matched_major_names"] = []
            binding["missing_major_names"] = []
            binding["ambiguous_major_names"] = []
            binding["exception_clusters"] = []
            binding["blocking_reason"] = (
                BLOCKING_UNSUPPORTED_SPECIAL_PLAN
            )
            if special_plan_match_status in {
                "V1_UNSUPPORTED",
                "MISSING_SELECTOR",
            }:
                binding["missing_reason"] = (
                    "仅命中当前版本不支持的专项计划或特殊类型"
                    if special_plan_match_status
                    == "V1_UNSUPPORTED"
                    else "规则缺少有效专业或特殊计划范围选择器"
                )
            elif academic_unit_special_plan_only:
                binding["missing_reason"] = (
                    "校内教学单位成员仅命中当前版本不支持的专项计划"
                    "专业组"
                )
            quality_status = QUALITY_UNSUPPORTED_SPECIAL_PLAN
            sample_status = SAMPLE_NOT_REQUIRED
        elif confirmed_special_plan_not_offered:
            binding["status"] = "NO_MATCH"
            binding["matched_major_codes"] = []
            binding["matched_offers"] = []
            binding["matched_major_names"] = []
            binding["missing_major_names"] = []
            binding["ambiguous_major_names"] = []
            binding["exception_clusters"] = []
            binding["blocking_reason"] = ""
            binding["missing_reason"] = (
                "审核员已确认本省当前招生计划未投放该特殊计划"
            )
            binding["special_plan_not_offered_confirmed"] = True
            quality_status = QUALITY_NOT_APPLICABLE
            sample_status = SAMPLE_NOT_REQUIRED
        elif academic_unit_unresolved:
            binding["status"] = (
                "PARTIAL"
                if binding.get("matched_offers")
                else "NO_MATCH"
            )
            binding["blocking_reason"] = (
                BLOCKING_UNRESOLVED_ACADEMIC_UNIT
            )
            binding["missing_reason"] = (
                "校内教学单位专业集合尚未确认或无法唯一解析："
                + "、".join(unresolved_academic_unit_names)
            )
            quality_status = "PENDING"
            sample_status = SAMPLE_NOT_REQUIRED
        elif empty_major_selector:
            binding["status"] = "NO_MATCH"
            binding["matched_major_codes"] = []
            binding["matched_offers"] = []
            binding["matched_major_names"] = []
            binding["missing_major_names"] = []
            binding["ambiguous_major_names"] = []
            binding["exception_clusters"] = []
            binding["blocking_reason"] = "EMPTY_MAJOR_SELECTOR"
            binding["missing_reason"] = (
                "规则没有有效专业或特殊计划范围选择器，"
                "不得解释为全部专业"
            )
            quality_status = "PENDING"
            sample_status = SAMPLE_NOT_REQUIRED
        elif major_group_context_ambiguous:
            binding["status"] = "NO_MATCH"
            binding["matched_major_codes"] = []
            binding["matched_offers"] = []
            binding["matched_major_names"] = []
            binding["missing_major_names"] = []
            binding["ambiguous_major_names"] = []
            binding["missing_reason"] = ""
            binding["ambiguous_reason"] = ""
            binding["exception_clusters"] = []
            binding["blocking_reason"] = (
                BLOCKING_MAJOR_GROUP_CONTEXT_AMBIGUOUS
            )
            quality_status = "PENDING"
            sample_status = SAMPLE_NOT_REQUIRED
        else:
            if unresolved_class_names:
                quality_status = "PENDING"
                sample_status = SAMPLE_NOT_REQUIRED
            else:
                quality_status, sample_status = projection_quality(
                    binding=binding,
                    rule_type=str(template.get("rule_type") or ""),
                )
            if (
                is_academic_unit_scope
                and not binding.get("matched_offers")
            ):
                binding["missing_reason"] = (
                    "本省当前招生计划未投放该学院任何成员专业"
                )
                if (
                    academic_unit_not_offered_names
                    and len(academic_unit_not_offered_names)
                    == len(academic_unit_names)
                ):
                    binding["academic_unit_not_offered_confirmed"] = True
        projection_sha256 = projection_sha256_for_binding(
            dependency_sha256,
            binding,
        )
        bindings.append(
            {
                **binding,
                "plan_snapshot_sha256": plan_snapshot_sha256(
                    supported_rows or rows
                ),
                "dependency_sha256": dependency_sha256,
                "projection_sha256": projection_sha256,
                "quality_status": quality_status,
                "sample_status": sample_status,
            }
        )
    return {
        "template_id": str(template.get("template_id") or ""),
        "template_sha256": template_snapshot_sha256(template),
        "bindings": bindings,
        "deferred": deferred,
    }
