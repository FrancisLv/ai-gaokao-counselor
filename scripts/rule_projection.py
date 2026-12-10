"""Deterministic province projection for school-level rule templates."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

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

SAMPLE_PENDING = "PENDING"
SAMPLE_NOT_REQUIRED = "NOT_REQUIRED"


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
    release_id: str,
    province: str,
    category: str,
    batch: str,
    plan_rows: list[dict[str, Any]],
    adapter: ProvinceAdapter,
) -> str:
    return _sha256_json(
        {
            "template_sha256": template_snapshot_sha256(template),
            "release_id": release_id,
            "province": province,
            "application_year": int(template["application_year"]),
            "category": category,
            "batch": batch,
            "adapter_version": adapter.adapter_version,
            "adapter_sha256": adapter.adapter_sha256,
            "alias_snapshot_sha256": _sha256_json(
                adapter.major_name_aliases
            ),
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
        }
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
    return QUALITY_CLEAN, SAMPLE_PENDING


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
    release_id: str,
    plan_rows: list[dict[str, Any]],
    adapter_loader: Callable[[str, int], ProvinceAdapter] = load_province_adapter,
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
    for province, category, batch in sorted(grouped):
        rows = grouped[(province, category, batch)]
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
        binding = bind_rule_template(
            template,
            plan_rows=binding_rows,
            release_id=release_id,
            province=province,
            category=category,
            batch=batch,
            province_adapter=adapter,
        )
        dependency_sha256 = projection_dependency_sha256(
            template=template,
            release_id=release_id,
            province=province,
            category=category,
            batch=batch,
            plan_rows=rows,
            adapter=adapter,
        )
        unsupported_special_plan_only = (
            not supported_rows
            and any(
                resolved_plan_program_type(row) != PLAN_PROGRAM_NORMAL
                for row in rows
            )
        )
        if unsupported_special_plan_only:
            binding["matched_offers"] = []
            binding["missing_major_names"] = []
            binding["ambiguous_major_names"] = []
            binding["exception_clusters"] = []
            quality_status = QUALITY_UNSUPPORTED_SPECIAL_PLAN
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
