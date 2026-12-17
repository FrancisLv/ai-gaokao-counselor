"""Deterministic province projection for school-level rule templates."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import Any, Callable

import charter_physical_rules as physical
import major_class_resolution
from charter_major_names import canonical_major_name, ordered_canonical_major_names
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
    normalized = {
        str(value).strip()
        for value in values
        if str(value).strip()
    }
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
) -> str:
    class_snapshot = {
        name: asdict(resolution)
        for name, resolution in sorted(
            (major_class_resolutions or {}).items()
        )
    }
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
                "evidence_summary": resolution.evidence_summary,
                "resolution_id": resolution.resolution_id,
            }
        )
        if effective_status == major_class_resolution.AUTO_VERIFIED:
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
) -> dict[str, Any]:
    application_year = int(template.get("application_year") or 0)
    if application_year <= 0:
        raise ValueError("template application year is required")
    supported_plan_rows = v1_supported_plan_rows(plan_rows)
    applicable = set(applicable_plan_provinces(template, plan_rows))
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
        binding_rows = supported_rows or rows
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
        )
        binding["unresolved_major_class_names"] = list(
            unresolved_class_names
        )
        binding["major_class_diagnostics"] = class_diagnostics
        binding["major_class_resolution_ids"] = sorted(
            {
                str(item.get("resolution_id") or "")
                for item in class_diagnostics
                if str(item.get("resolution_id") or "")
            }
        )
        unsupported_special_plan_only = (
            not supported_rows
            and any(
                resolved_plan_program_type(row) != PLAN_PROGRAM_NORMAL
                for row in rows
            )
        )
        major_group_context_ambiguous = (
            not unsupported_special_plan_only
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
            quality_status = QUALITY_UNSUPPORTED_SPECIAL_PLAN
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
