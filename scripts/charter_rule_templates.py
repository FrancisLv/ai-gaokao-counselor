"""Province-independent charter rule templates and deterministic plan bindings."""
from __future__ import annotations

import hashlib
import json
from typing import Any

import charter_physical_rules as physical
from province_adapter import ProvinceAdapter


def _template_id(
    *,
    university_id: int,
    application_year: int,
    condition: str,
    source_sha256: str,
    rule_key: str,
    expression: dict[str, Any],
    major_names: list[str],
    applicability_mode: str,
    applicable_provinces: list[str],
    excluded_provinces: list[str],
) -> str:
    raw = json.dumps(
        {
            "university_id": university_id,
            "application_year": application_year,
            "condition": condition,
            "source_sha256": source_sha256,
            "rule_key": rule_key,
            "expression": expression,
            "major_names": major_names,
            "applicability_mode": applicability_mode,
            "applicable_provinces": applicable_provinces,
            "excluded_provinces": excluded_provinces,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return "rule_template_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def derive_physical_rule_templates(chunk: dict[str, Any]) -> list[dict[str, Any]]:
    text = str(chunk["text"])
    exclusions = ("不能准确识别", "显示器")
    weak_names = physical._line_major_names(
        text,
        ("色弱", "轻度色觉异常"),
        exclude_keywords=(
            *exclusions,
            "俗称色盲",
            "色觉异常II度",
            "色觉异常Ⅱ度",
        ),
    )
    blind_extra = physical._line_major_names(
        text,
        ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
        exclude_keywords=(*exclusions, "俗称色弱"),
    )
    blind_names = list(dict.fromkeys([*weak_names, *blind_extra]))
    discrimination_extra = physical._line_major_names(
        text,
        ("不能准确识别", "不能准确在显示器上识别"),
    )
    discrimination_names = list(
        dict.fromkeys([*weak_names, *blind_names, *discrimination_extra])
    )
    definitions = [
        (
            "color_weak",
            "color_weak_restricted_majors",
            "COLOR_WEAK",
            "physical_exam.color_vision",
            "COLOR_WEAK_RESTRICTED_MAJOR",
            weak_names,
        ),
    ]
    if blind_extra:
        definitions.append(
        (
            "color_blind",
            "color_blind_restricted_majors",
            "COLOR_BLIND",
            "physical_exam.color_vision",
            "COLOR_BLIND_RESTRICTED_MAJOR",
            blind_names,
        )
        )
    if discrimination_extra:
        definitions.append(
        (
            "color_discrimination",
            "color_discrimination_restricted_majors",
            "IMPAIRED",
            "physical_exam.color_discrimination",
            "COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
            discrimination_names,
        )
        )
    templates = []
    applicability_mode = "ALL_PLAN_PROVINCES"
    applicable_provinces: list[str] = []
    excluded_provinces: list[str] = []
    for (
        condition,
        rule_key,
        value,
        field_key,
        reason_code,
        major_names,
    ) in definitions:
        if not major_names:
            continue
        templates.append(
            {
                "template_id": _template_id(
                    university_id=int(chunk["university_id"]),
                    application_year=int(chunk["application_year"]),
                    condition=condition,
                    source_sha256=str(chunk["text_sha256"]),
                    rule_key=rule_key,
                    expression={
                        "op": "EQ",
                        "field": field_key,
                        "value": value,
                    },
                    major_names=list(dict.fromkeys(major_names)),
                    applicability_mode=applicability_mode,
                    applicable_provinces=applicable_provinces,
                    excluded_provinces=excluded_provinces,
                ),
                "condition": condition,
                "university_id": int(chunk["university_id"]),
                "application_year": int(chunk["application_year"]),
                "source_revision_id": str(
                    chunk.get("source_revision_id") or ""
                ),
                "source_chunk_id": str(chunk["chunk_id"]),
                "source_sha256": str(chunk["text_sha256"]),
                "rule_key": rule_key,
                "rule_type": "PHYSICAL_RESTRICTION",
                "reason_code": reason_code,
                "required_profile_fields": [field_key],
                "expression": {
                    "op": "EQ",
                    "field": field_key,
                    "value": value,
                },
                "major_names": list(dict.fromkeys(major_names)),
                "applicability_mode": applicability_mode,
                "applicable_provinces": applicable_provinces,
                "excluded_provinces": excluded_provinces,
            }
        )
    return templates


def derive_candidate_rule_template(
    chunk: dict[str, Any],
    normalized_rule: dict[str, Any],
    plan_rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    scope = normalized_rule.get("scope")
    if not isinstance(scope, dict):
        return None
    major_code = str(scope.get("major_code") or "").strip()
    major_codes = {
        str(value).strip()
        for value in scope.get("major_codes") or []
        if str(value).strip()
    }
    if major_code:
        major_codes.add(major_code)
    major_group = str(scope.get("major_group") or "").strip()
    selected_rows = []
    if major_codes:
        selected_rows = [
            row
            for row in plan_rows
            if str(row.get("major_code") or "").strip() in major_codes
        ]
        if len(
            {
                str(row.get("major_code") or "").strip()
                for row in selected_rows
            }
        ) != len(major_codes):
            return None
    elif major_group:
        normalized_group = physical._normalized_name(major_group)
        selected_rows = [
            row
            for row in plan_rows
            if physical._normalized_name(
                str(row.get("major_group") or "")
            )
            == normalized_group
        ]
        if not selected_rows:
            return None
    major_names = sorted(
        {
            physical._normalized_name(str(row.get("major_name") or ""))
            for row in selected_rows
            if physical._normalized_name(str(row.get("major_name") or ""))
        }
    )
    rule_key = str(normalized_rule.get("rule_key") or "").strip()
    rule_type = str(normalized_rule.get("rule_type") or "").strip()
    expression = normalized_rule.get("expression")
    required_profile_fields = normalized_rule.get("required_profile_fields")
    reason_code = str(normalized_rule.get("reason_code") or "").strip()
    if (
        not rule_key
        or not rule_type
        or not isinstance(expression, dict)
        or not isinstance(required_profile_fields, list)
        or not reason_code
    ):
        return None
    applicability_mode = "ALL_PLAN_PROVINCES"
    applicable_provinces: list[str] = []
    excluded_provinces: list[str] = []
    template_id = _template_id(
        university_id=int(chunk["university_id"]),
        application_year=int(chunk["application_year"]),
        condition=rule_key,
        source_sha256=str(chunk["text_sha256"]),
        rule_key=rule_key,
        expression=expression,
        major_names=major_names,
        applicability_mode=applicability_mode,
        applicable_provinces=applicable_provinces,
        excluded_provinces=excluded_provinces,
    )
    return {
        "template_id": template_id,
        "condition": rule_key,
        "university_id": int(chunk["university_id"]),
        "application_year": int(chunk["application_year"]),
        "source_revision_id": str(
            chunk.get("source_revision_id") or ""
        ),
        "source_chunk_id": str(chunk["chunk_id"]),
        "source_sha256": str(chunk["text_sha256"]),
        "rule_key": rule_key,
        "rule_type": rule_type,
        "expression": expression,
        "required_profile_fields": required_profile_fields,
        "reason_code": reason_code,
        "major_names": major_names,
        "applicability_mode": applicability_mode,
        "applicable_provinces": applicable_provinces,
        "excluded_provinces": excluded_provinces,
    }


def _match_selector(
    name: str,
    plan_rows: list[dict[str, Any]],
    selected_names: set[str],
) -> tuple[list[dict[str, Any]], bool]:
    normalized = physical._normalized_name(name)
    direct = [
        row
        for row in plan_rows
        if normalized in physical._plan_aliases(row)
    ]
    if direct:
        return direct, False
    child_matches = []
    partial_mapping = False
    for row in plan_rows:
        children = physical._contained_majors(row)
        if not children:
            continue
        if normalized in children:
            if all(child in selected_names for child in children):
                child_matches.append(row)
            else:
                partial_mapping = True
    if child_matches and not partial_mapping:
        return child_matches, False
    return [], partial_mapping


def _binding_exception_cluster(
    *,
    release_id: str,
    province: str,
    application_year: int,
    category: str,
    batch: str,
    kind: str,
    source_major_name: str,
    adapter_version: str,
) -> dict[str, Any]:
    raw = json.dumps(
        {
            "release_id": release_id,
            "province": province,
            "application_year": int(application_year),
            "category": category,
            "batch": batch,
            "kind": kind,
            "source_major_name": physical._normalized_name(source_major_name),
            "adapter_version": adapter_version,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "cluster_id": "binding_exception_"
        + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24],
        "release_id": release_id,
        "kind": kind,
        "source_major_name": source_major_name,
    }


def bind_rule_template(
    template: dict[str, Any],
    *,
    plan_rows: list[dict[str, Any]],
    release_id: str,
    province: str,
    category: str,
    batch: str,
    province_adapter: ProvinceAdapter | None = None,
) -> dict[str, Any]:
    canonical_category = (
        province_adapter.normalize_category(category)
        if province_adapter
        else category
    )
    canonical_batch = (
        province_adapter.normalize_batch(batch)
        if province_adapter
        else batch
    )
    if canonical_category is None or canonical_batch is None:
        unknown_kind = (
            "UNKNOWN_CATEGORY"
            if canonical_category is None
            else "UNKNOWN_BATCH"
        )
        unknown_name = category if canonical_category is None else batch
        return {
            "template_id": template["template_id"],
            "condition": template["condition"],
            "release_id": release_id,
            "province": province,
            "application_year": int(template["application_year"]),
            "category": canonical_category or category,
            "batch": canonical_batch or batch,
            "status": "NO_MATCH",
            "source_major_count": len(template["major_names"]),
            "matched_major_codes": [],
            "matched_offers": [],
            "matched_major_names": [],
            "missing_major_names": list(template["major_names"]),
            "ambiguous_major_names": [],
            "ambiguous_reason": "",
            "missing_reason": "省份适配器无法识别科类或批次",
            "adapter_version": (
                province_adapter.adapter_version if province_adapter else ""
            ),
            "adapter_sha256": (
                province_adapter.adapter_sha256 if province_adapter else ""
            ),
            "exception_clusters": [
                _binding_exception_cluster(
                    release_id=release_id,
                    province=province,
                    application_year=int(template["application_year"]),
                    category=canonical_category or category,
                    batch=canonical_batch or batch,
                    kind=unknown_kind,
                    source_major_name=unknown_name,
                    adapter_version=(
                        province_adapter.adapter_version
                        if province_adapter
                        else ""
                    ),
                )
            ],
        }
    scoped_rows = [
        row
        for row in plan_rows
        if str(row.get("province") or province) == province
        and (
            province_adapter.normalize_category(str(row.get("category") or ""))
            if province_adapter
            else str(row.get("category") or category)
        )
        == canonical_category
        and (
            province_adapter.normalize_batch(str(row.get("batch") or ""))
            if province_adapter
            else str(row.get("batch") or batch)
        )
        == canonical_batch
    ]
    source_names = [
        (
            province_adapter.normalize_major_name(name)
            if province_adapter
            else physical._normalized_name(name)
        )
        for name in template["major_names"]
    ]
    if not source_names:
        matched_rows = list(scoped_rows)
        missing_names: list[str] = []
        ambiguous_names: list[str] = []
    else:
        selected_names = set(source_names)
        matched_rows = []
        missing_names = []
        ambiguous_names = []
        for name in source_names:
            matches, ambiguous = _match_selector(
                name,
                scoped_rows,
                selected_names,
            )
            if matches:
                matched_rows.extend(matches)
            elif ambiguous:
                ambiguous_names.append(name)
            else:
                missing_names.append(name)
    matched_codes = sorted(
        {
            str(row.get("major_code") or "")
            for row in matched_rows
            if str(row.get("major_code") or "")
        },
        key=lambda value: (0, int(value)) if value.isdigit() else (1, value),
    )
    status = "COMPLETE"
    if missing_names or ambiguous_names:
        status = "PARTIAL" if matched_codes else "NO_MATCH"
    adapter_version = (
        province_adapter.adapter_version if province_adapter else ""
    )
    exception_clusters = [
        _binding_exception_cluster(
            release_id=release_id,
            province=province,
            application_year=int(template["application_year"]),
            category=canonical_category,
            batch=canonical_batch,
            kind="MISSING_MAJOR",
            source_major_name=name,
            adapter_version=adapter_version,
        )
        for name in missing_names
    ] + [
        _binding_exception_cluster(
            release_id=release_id,
            province=province,
            application_year=int(template["application_year"]),
            category=canonical_category,
            batch=canonical_batch,
            kind="AMBIGUOUS_MAJOR",
            source_major_name=name,
            adapter_version=adapter_version,
        )
        for name in ambiguous_names
    ]
    return {
        "template_id": template["template_id"],
        "condition": template["condition"],
        "release_id": release_id,
        "province": province,
        "application_year": int(template["application_year"]),
        "category": canonical_category,
        "batch": canonical_batch,
        "status": status,
        "source_major_count": len(source_names),
        "matched_major_codes": matched_codes,
        "matched_offers": [
            {
                "major_group": str(row.get("major_group") or ""),
                "major_code": str(row.get("major_code") or ""),
                "major_name": str(row.get("major_name") or ""),
            }
            for row in sorted(
                matched_rows,
                key=lambda row: (
                    str(row.get("major_group") or ""),
                    str(row.get("major_code") or ""),
                ),
            )
        ],
        "matched_major_names": sorted(
            {
                str(row.get("major_name") or "")
                for row in matched_rows
                if str(row.get("major_name") or "")
            }
        ),
        "missing_major_names": missing_names,
        "ambiguous_major_names": ambiguous_names,
        "ambiguous_reason": (
            "专业名只对应混合大类中的部分方向，不能整类映射"
            if ambiguous_names
            else ""
        ),
        "missing_reason": (
            "原文专业未在当前省份、科类、批次的招生计划中出现"
            if missing_names
            else ""
        ),
        "adapter_version": adapter_version,
        "adapter_sha256": (
            province_adapter.adapter_sha256 if province_adapter else ""
        ),
        "exception_clusters": exception_clusters,
    }
