"""Deterministic province projection for school-level rule templates."""
from __future__ import annotations

import hashlib
import json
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
    major_class_resolutions: dict[
        str,
        major_class_resolution.MajorClassResolution,
    ] | None = None,
    academic_unit_resolutions: dict[
        str,
        academic_unit_resolution.AcademicUnitResolution,
    ] | None = None,
    confirmed_academic_unit_not_offered: set[
        tuple[str, str, str]
    ] | None = None,
) -> str:
    class_snapshot = {
        name: asdict(resolution)
        for name, resolution in sorted(
            (major_class_resolutions or {}).items()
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


def _expand_major_class_selectors(
    template: dict[str, Any],
    major_class_resolutions: dict[
        str,
        major_class_resolution.MajorClassResolution,
    ],
    scope_key: str,
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    expanded_names: list[str] = []
    unresolved_names: list[str] = []
    diagnostics: list[dict[str, Any]] = []
    for raw_name in template.get("major_names") or []:
        source_name = str(raw_name or "").strip()
        normalized = canonical_major_name(source_name)
        resolution = major_class_resolutions.get(normalized)
        if resolution is None:
            expanded_names.append(source_name)
            continue
        effective_status = resolution.status
        if (
            resolution.status
            == major_class_resolution.CONFIRMED_NOT_OFFERED
            and resolution.resolution_scope_key != scope_key
        ):
            effective_status = (
                major_class_resolution.AUTO_VERIFIED
                if resolution.member_major_names
                else major_class_resolution.UNRESOLVED
            )
        diagnostics.append(
            {
                "source_class_name": resolution.source_class_name,
                "status": effective_status,
                "source_status": resolution.status,
                "standard_class_code": resolution.standard_class_code,
                "standard_class_name": resolution.standard_class_name,
                "member_major_names": list(
                    resolution.member_major_names
                ),
                "member_majors": [
                    dict(member) for member in resolution.member_majors
                ],
                "evidence_summary": resolution.evidence_summary,
                "resolution_id": resolution.resolution_id,
                "definition_key": resolution.definition_key,
                "definition_scope": dict(
                    resolution.definition_scope or {}
                ),
                "catalog_version": resolution.catalog_version,
                "catalog_source_uri": resolution.catalog_source_uri,
                "catalog_coverage_status": (
                    resolution.catalog_coverage_status
                ),
                "source_type": resolution.source_type,
                "source_version": resolution.source_version,
            }
        )
        if effective_status == major_class_resolution.AUTO_VERIFIED:
            expanded_names.append(source_name)
            expanded_names.extend(resolution.member_major_names)
            continue
        if effective_status == major_class_resolution.CONFIRMED_NOT_OFFERED:
            continue
        unresolved_names.append(normalized)
    expanded = dict(template)
    expanded["major_names"] = ordered_canonical_major_names(
        expanded_names
    )
    return expanded, unresolved_names, diagnostics


def _apply_major_class_plan_matches(
    binding: dict[str, Any],
    diagnostics: list[dict[str, Any]],
    plan_rows: list[dict[str, Any]],
) -> None:
    offers = list(binding.get("matched_offers") or [])
    rows_by_offer: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in plan_rows:
        key = (
            str(row.get("major_group") or ""),
            str(row.get("major_code") or ""),
            str(row.get("major_name") or ""),
        )
        rows_by_offer.setdefault(key, row)
    for diagnostic in diagnostics:
        if diagnostic.get("status") != major_class_resolution.AUTO_VERIFIED:
            continue
        category_name = physical._normalized_name(
            canonical_major_name(
                diagnostic.get("source_class_name") or ""
            )
        )
        member_names = [
            (
                str(name),
                physical._normalized_name(
                    canonical_major_name(name)
                ),
            )
            for name in diagnostic.get("member_major_names") or []
            if canonical_major_name(name)
        ]
        matched_plan_rows: list[dict[str, str]] = []
        for offer in offers:
            offer_key = (
                str(offer.get("major_group") or ""),
                str(offer.get("major_code") or ""),
                str(offer.get("major_name") or ""),
            )
            row = rows_by_offer.get(offer_key)
            aliases = (
                physical._plan_aliases(row)
                if row is not None
                else {
                    physical._normalized_name(
                        canonical_major_name(
                            offer.get("major_name") or ""
                        )
                    )
                }
            )
            contained = (
                {
                    physical._normalized_name(name)
                    for name in physical._contained_majors(row)
                }
                if row is not None
                else set()
            )
            if category_name in aliases or category_name in contained:
                match_kind = "CATEGORY"
                matched_source_name = str(
                    diagnostic.get("source_class_name") or ""
                )
            else:
                matched_source_name = ""
                for member_name, normalized_name in member_names:
                    if (
                        normalized_name in aliases
                        or normalized_name in contained
                    ):
                        matched_source_name = member_name
                        break
                if not matched_source_name:
                    continue
                match_kind = "MEMBER"
            matched_plan_rows.append(
                {
                    "major_group": str(
                        offer.get("major_group") or ""
                    ),
                    "major_code": str(offer.get("major_code") or ""),
                    "major_name": str(offer.get("major_name") or ""),
                    "match_kind": match_kind,
                    "matched_source_name": matched_source_name,
                }
            )
        diagnostic["matched_plan_rows"] = matched_plan_rows
        if matched_plan_rows:
            diagnostic["plan_applicability_status"] = "APPLICABLE"
            diagnostic["plan_applicability_reason"] = ""
        else:
            diagnostic["plan_applicability_status"] = "NOT_APPLICABLE"
            diagnostic["plan_applicability_reason"] = (
                "CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN"
            )

        expanded_class_names = {
            category_name,
            *(name for _, name in member_names),
        }
        binding["missing_major_names"] = [
            name
            for name in binding.get("missing_major_names") or []
            if physical._normalized_name(
                canonical_major_name(name)
            )
            not in expanded_class_names
        ]
        if (
            matched_plan_rows
            and not binding.get("missing_major_names")
            and not binding.get("ambiguous_major_names")
        ):
            binding["missing_reason"] = ""
        if (
            not matched_plan_rows
            and not binding.get("matched_offers")
            and not binding.get("unresolved_major_class_names")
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
    major_class_resolutions: dict[
        str,
        major_class_resolution.MajorClassResolution,
    ] | None = None,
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
    resolutions = major_class_resolutions or {}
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
        expanded_template, unresolved_class_names, class_diagnostics = (
            _expand_major_class_selectors(
                template,
                resolutions,
                scope_key,
            )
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
            rows,
        )
        binding["major_class_diagnostics"] = class_diagnostics
        binding["major_class_resolution_ids"] = sorted(
            {
                str(item.get("resolution_id") or "")
                for item in class_diagnostics
                if str(item.get("resolution_id") or "")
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
