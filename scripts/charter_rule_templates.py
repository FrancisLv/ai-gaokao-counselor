"""Province-independent charter rule templates and deterministic plan bindings."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

import charter_physical_rules as physical
from charter_rule_scope_contract import (
    normalize_academic_unit_names,
    normalize_applicable_provinces_strict,
    normalize_special_plan_names,
    row_matches_special_plan_names,
)
from charter_rule_v1_scope import (
    canonical_v1_scope_exclusions,
    normalize_v1_scope_exclusions,
)
from province_adapter import ProvinceAdapter


def _ordered_normalized_names(values: Any) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or ():
        normalized = physical._normalized_name(str(value))
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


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
    academic_unit_names: list[str] | None = None,
    special_plan_names: list[str] | None = None,
    excluded_major_selectors: list[str] | None = None,
    v1_scope_exclusions: list[dict[str, Any]] | None = None,
    source_scope_basis: str = "",
    semantic_identity_sha256: str = "",
) -> str:
    academic_unit_names = academic_unit_names or []
    special_plan_names = special_plan_names or []
    excluded_major_selectors = excluded_major_selectors or []
    canonical_v1_exclusions = canonical_v1_scope_exclusions(
        v1_scope_exclusions or []
    )
    if semantic_identity_sha256:
        identity = {
            "version": "rule-template-semantic-v1",
            "semantic_identity_sha256": semantic_identity_sha256,
            "major_names": sorted(set(major_names)),
            "academic_unit_names": sorted(set(academic_unit_names)),
            "special_plan_names": sorted(set(special_plan_names)),
            "excluded_major_selectors": sorted(
                set(excluded_major_selectors)
            ),
            "source_scope_basis": source_scope_basis,
            "applicability_mode": applicability_mode,
            "applicable_provinces": sorted(set(applicable_provinces)),
            "excluded_provinces": sorted(set(excluded_provinces)),
        }
        if canonical_v1_exclusions:
            identity["v1_scope_exclusions"] = (
                canonical_v1_exclusions
            )
        return "rule_template_" + hashlib.sha256(
            json.dumps(
                identity,
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:24]
    identity = {
        "university_id": university_id,
        "application_year": application_year,
        "condition": condition,
        "source_sha256": source_sha256,
        "rule_key": rule_key,
        "expression": expression,
        "major_names": major_names,
        "academic_unit_names": academic_unit_names,
        "special_plan_names": special_plan_names,
        "excluded_major_selectors": excluded_major_selectors,
        "source_scope_basis": source_scope_basis,
        "applicability_mode": applicability_mode,
        "applicable_provinces": applicable_provinces,
        "excluded_provinces": excluded_provinces,
    }
    if canonical_v1_exclusions:
        identity["v1_scope_exclusions"] = (
            canonical_v1_exclusions
        )
    raw = json.dumps(
        identity,
        ensure_ascii=False,
        sort_keys=True,
    )
    return "rule_template_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


_STATIC_EXCEPTION_MARKERS = (
    "中外合作办学",
    "中外合作",
    "专项计划",
    "定向就业",
    "特殊类型",
    "预科",
)


def _exception_major_selectors(
    normalized_rule: Mapping[str, Any],
) -> list[str]:
    selectors: set[str] = set()
    raw_items = normalized_rule.get("major_scope_items")
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, Mapping):
                continue
            if str(item.get("relation") or "") != "EXCLUDED":
                continue
            source_name = physical._normalized_name(
                str(item.get("source_name") or "")
            )
            if not source_name:
                continue
            if source_name in _STATIC_EXCEPTION_MARKERS:
                selectors.add(
                    f"EXCEPTION_MARKER:{source_name}"
                )
            else:
                selectors.add(f"EXCEPTION_MAJOR:{source_name}")
    if selectors:
        return sorted(selectors)
    evidence = normalized_rule.get("evidence")
    if not isinstance(evidence, list):
        return []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        if str(item.get("role") or "") != "EXCEPTION":
            continue
        quote = physical._normalized_name(str(item.get("quote") or ""))
        if not quote:
            continue
        complement_groups = (
            physical.explicit_all_major_complement_groups(quote)
        )
        if complement_groups:
            for group in complement_groups:
                for name in group:
                    if name in _STATIC_EXCEPTION_MARKERS:
                        selectors.add(f"EXCEPTION_MARKER:{name}")
                    else:
                        selectors.add(f"EXCEPTION_MAJOR:{name}")
            continue
        named_quote = re.sub(r"^(?:除|除了)", "", quote)
        named_quote = re.sub(
            r"(?:等)?专业(?:除外|不适用|不含|排除|外)[。；;]?$",
            "",
            named_quote,
        )
        parsed_names = physical._split_major_names(named_quote)
        specific_names = [
            name
            for name in parsed_names
            if name not in _STATIC_EXCEPTION_MARKERS
        ]
        if specific_names:
            for name in specific_names:
                selectors.add(f"EXCEPTION_MAJOR:{name}")
            continue
        matching_markers = [
            marker
            for marker in parsed_names
            if marker in _STATIC_EXCEPTION_MARKERS
        ]
        if not matching_markers:
            matching_markers = [
                marker
                for marker in _STATIC_EXCEPTION_MARKERS
                if marker in quote
            ]
        if matching_markers:
            marker = max(matching_markers, key=len)
            selectors.add(f"EXCEPTION_MARKER:{marker}")
    return sorted(selectors)


def row_matches_exception_selector(
    row: dict[str, Any],
    selector: str,
) -> bool:
    value = str(selector or "").strip()
    if not value:
        return False
    normalized_name = physical._normalized_name(
        str(row.get("major_name") or "")
    )
    normalized_note = physical._normalized_name(
        str(row.get("major_note") or "")
    )
    searchable = normalized_name + normalized_note
    if value.startswith("EXCEPTION_MARKER:"):
        marker = physical._normalized_name(value.split(":", 1)[1])
        return bool(marker) and marker in searchable
    if value.startswith("EXCEPTION_MAJOR:"):
        wanted = physical._normalized_name(value.split(":", 1)[1])
        aliases = {
            physical._normalized_name(str(alias))
            for alias in physical._plan_aliases(row)
        }
        aliases.update(physical._contained_majors(row))
        return wanted in aliases
    return False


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
                    source_scope_basis="NAMED_MAJORS",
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
                "source_scope_basis": "NAMED_MAJORS",
                "source_major_names": list(dict.fromkeys(major_names)),
                "academic_unit_names": [],
                "special_plan_names": [],
                "excluded_major_selectors": [],
                "all_majors_explicit": False,
                "source_scope_evidence": [],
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
    *,
    semantic_rule_id: str = "",
    semantic_identity_sha256: str = "",
    canonical_expression: dict[str, Any] | None = None,
    canonical_major_scope: dict[str, Any] | None = None,
    compiled_offers: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    source_unit_id = str(chunk.get("source_unit_id") or "")
    source_chunk_id = str(
        chunk.get("chunk_id") or source_unit_id
    )
    scope = normalized_rule.get("scope")
    if not isinstance(scope, dict):
        return None
    scoped_plan_rows = plan_rows
    for key in ("category", "batch"):
        wanted = str(scope.get(key) or "").strip()
        if wanted:
            scoped_plan_rows = [
                row
                for row in scoped_plan_rows
                if str(row.get(key) or "").strip() == wanted
            ]
    wanted_province = str(scope.get("province") or "").strip()
    if wanted_province:
        scoped_plan_rows = [
            row
            for row in scoped_plan_rows
            if str(row.get("province") or wanted_province)
            == wanted_province
        ]
    wanted_year = int(scope.get("application_year") or 0)
    if wanted_year:
        scoped_plan_rows = [
            row
            for row in scoped_plan_rows
            if int(row.get("year") or wanted_year) == wanted_year
        ]
    wanted_group = physical._normalized_name(
        str(scope.get("major_group") or "")
    )
    if wanted_group:
        scoped_plan_rows = [
            row
            for row in scoped_plan_rows
            if physical._normalized_name(
                str(row.get("major_group") or "")
            )
            == wanted_group
        ]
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
            for row in scoped_plan_rows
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
            for row in scoped_plan_rows
            if physical._normalized_name(
                str(row.get("major_group") or "")
            )
            == normalized_group
        ]
        if not selected_rows:
            return None
    plan_major_names = sorted(
        {
            physical._normalized_name(str(row.get("major_name") or ""))
            for row in selected_rows
            if physical._normalized_name(str(row.get("major_name") or ""))
        }
    )
    scope_basis = str(normalized_rule.get("scope_basis") or "").strip()
    model_major_names = normalized_rule.get("major_names")
    source_major_names = _ordered_normalized_names(model_major_names)
    special_plan_names = normalize_special_plan_names(
        normalized_rule.get("special_plan_names")
    )
    academic_unit_names = normalize_academic_unit_names(
        normalized_rule.get("academic_unit_names")
    )
    if (
        scope_basis == "NAMED_ACADEMIC_UNITS"
        and not academic_unit_names
    ):
        academic_unit_names = normalize_academic_unit_names(
            [
                item.get("source_name")
                for item in normalized_rule.get(
                    "major_scope_items"
                )
                or []
                if isinstance(item, dict)
                and str(item.get("relation") or "")
                in {"DIRECT", "INHERITED"}
            ]
        )
    if scope_basis == "SPECIAL_PLAN" and not special_plan_names:
        special_plan_names = normalize_special_plan_names(
            [
                item.get("source_name")
                for item in normalized_rule.get(
                    "major_scope_items"
                )
                or []
                if isinstance(item, dict)
                and str(item.get("relation") or "")
                in {"DIRECT", "INHERITED"}
            ]
        )
    excluded_major_selectors = _exception_major_selectors(
        normalized_rule
    )
    v1_scope_exclusions = normalize_v1_scope_exclusions(
        normalized_rule.get("v1_scope_exclusions")
    )
    compiled_major_names = sorted(
        {
            physical._normalized_name(
                str(offer.get("major_name") or "")
            )
            for offer in compiled_offers or ()
            if physical._normalized_name(
                str(offer.get("major_name") or "")
            )
        }
    )
    if scope_basis == "ALL_MAJORS_EXPLICIT":
        major_names = []
    elif scope_basis == "NAMED_ACADEMIC_UNITS":
        major_names = []
        source_major_names = []
        special_plan_names = []
    elif scope_basis == "SPECIAL_PLAN":
        if special_plan_names:
            major_names = []
            source_major_names = []
        elif source_major_names:
            major_names = list(source_major_names)
        else:
            major_names = []
    elif source_major_names:
        major_names = list(source_major_names)
    elif scope_basis == "MAJOR_GROUP" and compiled_major_names:
        major_names = compiled_major_names
    elif not scope_basis and plan_major_names:
        major_names = plan_major_names
    else:
        major_names = []
    if (
        scope_basis
        and scope_basis != "ALL_MAJORS_EXPLICIT"
        and not major_names
        and not special_plan_names
        and not academic_unit_names
    ):
        return None
    if (
        scope_basis != "NAMED_ACADEMIC_UNITS"
        and academic_unit_names
    ):
        return None
    if scope_basis != "SPECIAL_PLAN" and special_plan_names:
        return None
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
    applicable_provinces = normalize_applicable_provinces_strict(
        normalized_rule.get("applicable_provinces")
    )
    excluded_provinces = normalize_applicable_provinces_strict(
        normalized_rule.get("excluded_provinces")
    )
    requested_applicability = str(
        normalized_rule.get("applicability_mode") or ""
    ).strip()
    if requested_applicability:
        applicability_mode = requested_applicability
    elif applicable_provinces:
        applicability_mode = "LISTED_PROVINCES"
    elif excluded_provinces:
        applicability_mode = "EXCLUDED_PROVINCES"
    else:
        applicability_mode = "ALL_PLAN_PROVINCES"
    if (
        applicability_mode == "LISTED_PROVINCES"
        and not applicable_provinces
    ) or (
        applicability_mode == "EXCLUDED_PROVINCES"
        and not excluded_provinces
    ):
        return None
    template_id = _template_id(
        university_id=int(chunk["university_id"]),
        application_year=int(chunk["application_year"]),
        condition=rule_key,
        source_sha256=str(chunk["text_sha256"]),
        rule_key=rule_key,
        expression=expression,
        major_names=major_names,
        academic_unit_names=academic_unit_names,
        special_plan_names=special_plan_names,
        applicability_mode=applicability_mode,
        applicable_provinces=applicable_provinces,
        excluded_provinces=excluded_provinces,
        excluded_major_selectors=excluded_major_selectors,
        v1_scope_exclusions=v1_scope_exclusions,
        source_scope_basis=scope_basis,
        semantic_identity_sha256=semantic_identity_sha256,
    )
    template = {
        "template_id": template_id,
        "condition": rule_key,
        "university_id": int(chunk["university_id"]),
        "application_year": int(chunk["application_year"]),
        "source_revision_id": str(
            chunk.get("source_revision_id") or ""
        ),
        "source_chunk_id": source_chunk_id,
        "source_unit_id": source_unit_id,
        "source_sha256": str(chunk["text_sha256"]),
        "rule_key": rule_key,
        "rule_type": rule_type,
        "expression": expression,
        "required_profile_fields": required_profile_fields,
        "reason_code": reason_code,
        "scope_basis": scope_basis,
        "source_scope_basis": scope_basis,
        "major_names": major_names,
        "source_major_names": source_major_names,
        "academic_unit_names": academic_unit_names,
        "special_plan_names": special_plan_names,
        "excluded_major_selectors": excluded_major_selectors,
        "all_majors_explicit": scope_basis == "ALL_MAJORS_EXPLICIT",
        "source_scope_evidence": [
            {
                "role": str(item.get("role") or ""),
                "quote": str(item.get("quote") or ""),
            }
            for item in normalized_rule.get("evidence") or []
            if isinstance(item, dict)
            and str(item.get("role") or "")
            in {"MAJOR_SCOPE", "APPLICABILITY", "EXCEPTION"}
        ],
        "applicability_mode": applicability_mode,
        "applicable_provinces": applicable_provinces,
        "excluded_provinces": excluded_provinces,
    }
    if v1_scope_exclusions:
        template["v1_scope_exclusions"] = v1_scope_exclusions
    if semantic_identity_sha256:
        template.update(
            {
                "semantic_rule_id": semantic_rule_id,
                "semantic_identity_sha256": semantic_identity_sha256,
                "canonical_expression": canonical_expression,
                "canonical_major_scope": canonical_major_scope,
            }
        )
    return template


def _match_selector(
    name: str,
    plan_rows: list[dict[str, Any]],
    selected_names: set[str],
) -> tuple[list[dict[str, Any]], bool]:
    normalized = physical._normalized_name(name)
    matched_indexes = set()
    partial_mapping = False
    for index, row in enumerate(plan_rows):
        if normalized in physical._plan_aliases(row):
            matched_indexes.add(index)
        children = physical._contained_majors(row)
        if not children:
            continue
        if normalized in children:
            matched_indexes.add(index)
            if not all(child in selected_names for child in children):
                partial_mapping = True
    return [plan_rows[index] for index in sorted(matched_indexes)], partial_mapping


def _binding_exception_cluster(
    *,
    rule_set_id: str,
    data_revision_id: str,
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
            "rule_set_id": rule_set_id,
            "data_revision_id": data_revision_id,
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
        "rule_set_id": rule_set_id,
        "data_revision_id": data_revision_id,
        "kind": kind,
        "source_major_name": source_major_name,
    }


def bind_rule_template(
    template: dict[str, Any],
    *,
    plan_rows: list[dict[str, Any]],
    rule_set_id: str,
    data_revision_id: str,
    province: str,
    category: str,
    batch: str,
    province_adapter: ProvinceAdapter | None = None,
    selector_row_matches: Mapping[
        str,
        Sequence[dict[str, Any]],
    ] | None = None,
) -> dict[str, Any]:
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
        return {
            "template_id": template["template_id"],
            "condition": template["condition"],
            "rule_set_id": rule_set_id,
            "data_revision_id": data_revision_id,
            "province": province,
            "application_year": int(template["application_year"]),
            "category": canonical_category or category,
            "batch": canonical_batch or batch,
            "status": "NO_MATCH",
            "source_major_count": len(template["major_names"]),
            "scope_basis": scope_basis,
            "academic_unit_names": academic_unit_names,
            "special_plan_names": special_plan_names,
            "missing_academic_unit_names": list(academic_unit_names),
            "missing_special_plan_names": list(special_plan_names),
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
            "exception_clusters": [],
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
    missing_academic_unit_names: list[str] = []
    missing_special_plan_names: list[str] = []
    if scope_basis == "NAMED_ACADEMIC_UNITS":
        matched_rows = []
        missing_names = []
        ambiguous_names = []
        missing_academic_unit_names = list(academic_unit_names)
    elif scope_basis == "SPECIAL_PLAN" and special_plan_names:
        matched_rows = [
            row
            for row in scoped_rows
            if row_matches_special_plan_names(
                row,
                special_plan_names,
            )
        ]
        missing_names = []
        ambiguous_names = []
        if not matched_rows:
            missing_special_plan_names = list(special_plan_names)
    elif source_names:
        selected_names = set(source_names)
        allowed_row_ids = {id(row) for row in scoped_rows}
        matched_rows = []
        missing_names = []
        ambiguous_names = []
        for name in source_names:
            if (
                selector_row_matches is not None
                and name in selector_row_matches
            ):
                matches = [
                    row
                    for row in selector_row_matches[name]
                    if id(row) in allowed_row_ids
                ]
                ambiguous = False
            else:
                matches, ambiguous = _match_selector(
                    name,
                    scoped_rows,
                    selected_names,
                )
            if matches:
                matched_rows.extend(matches)
            if ambiguous:
                ambiguous_names.append(name)
            if not matches:
                missing_names.append(name)
    elif scope_basis in {
        "ALL_MAJORS_EXPLICIT",
        "MAJOR_GROUP",
    } or bool(template.get("all_majors_explicit")):
        matched_rows = list(scoped_rows)
        missing_names: list[str] = []
        ambiguous_names: list[str] = []
    else:
        matched_rows = []
        missing_names = []
        ambiguous_names = []
    excluded_selectors = [
        str(value)
        for value in template.get("excluded_major_selectors") or []
        if str(value)
    ]
    if excluded_selectors:
        matched_rows = [
            row
            for row in matched_rows
            if not any(
                row_matches_exception_selector(row, selector)
                for selector in excluded_selectors
            )
        ]
    matched_codes = sorted(
        {
            str(row.get("major_code") or "")
            for row in matched_rows
            if str(row.get("major_code") or "")
        },
        key=lambda value: (0, int(value)) if value.isdigit() else (1, value),
    )
    if not matched_codes:
        status = "NO_MATCH"
    else:
        status = "COMPLETE"
    adapter_version = (
        province_adapter.adapter_version if province_adapter else ""
    )
    exception_clusters: list[dict[str, Any]] = []
    return {
        "template_id": template["template_id"],
        "condition": template["condition"],
        "rule_set_id": rule_set_id,
        "data_revision_id": data_revision_id,
        "province": province,
        "application_year": int(template["application_year"]),
        "category": canonical_category,
        "batch": canonical_batch,
        "status": status,
        "source_major_count": len(source_names),
        "scope_basis": scope_basis,
        "academic_unit_names": academic_unit_names,
        "special_plan_names": special_plan_names,
        "missing_academic_unit_names": missing_academic_unit_names,
        "missing_special_plan_names": missing_special_plan_names,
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
            "专业由混合大类包含，已保守地将相关计划行整行纳入规则"
            if ambiguous_names
            else ""
        ),
        "missing_reason": (
            "校内教学单位的专业集合尚未解析，不能扩大为全部专业"
            if scope_basis == "NAMED_ACADEMIC_UNITS"
            else (
                (
                    "当前省份、科类、批次的招生计划未匹配特殊计划："
                    + "、".join(missing_special_plan_names)
                    if missing_special_plan_names
                    else ""
                )
                if scope_basis == "SPECIAL_PLAN" and special_plan_names
                else (
                    "原文专业未在当前省份、科类、批次的招生计划中出现"
                    if missing_names
                    else (
                        "规则缺少有效专业或特殊计划范围选择器"
                        if scope_basis
                        and not source_names
                        and scope_basis
                        not in {
                            "ALL_MAJORS_EXPLICIT",
                            "MAJOR_GROUP",
                        }
                        else ""
                    )
                )
            )
        ),
        "excluded_major_selectors": excluded_selectors,
        "adapter_version": adapter_version,
        "adapter_sha256": (
            province_adapter.adapter_sha256 if province_adapter else ""
        ),
        "exception_clusters": exception_clusters,
    }
