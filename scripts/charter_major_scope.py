"""Deterministic compilation of model-proposed major scope into plan offers."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

import charter_physical_rules as physical
from canonical_json import sha256_json
from charter_rule_scope_contract import (
    normalize_academic_unit_names,
    normalize_applicable_provinces_strict,
    normalize_special_plan_names,
)
from enrollment_plan_support import (
    resolved_plan_program_type,
    v1_supported_plan_rows,
)
from province_adapter import ProvinceAdapter


SCOPE_BASES = {
    "ALL_MAJORS_EXPLICIT",
    "NAMED_MAJORS",
    "MAJOR_GROUP",
    "NAMED_ACADEMIC_UNITS",
    "SPECIAL_PLAN",
    "UNKNOWN",
}

COMPILED = "COMPILED"
ALL_MAJORS = "ALL_MAJORS"
NOT_APPLICABLE = "NOT_APPLICABLE"
AMBIGUOUS = "AMBIGUOUS"
NEEDS_REVIEW = "NEEDS_REVIEW"
INVALID = "INVALID"


def plan_snapshot_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    return sha256_json(
        sorted(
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
                    "plan_program_type": resolved_plan_program_type(row),
                }
                for row in rows
            ),
            key=lambda row: tuple(str(row[key]) for key in (
                "province",
                "application_year",
                "category",
                "batch",
                "major_group",
                "major_code",
                "major_name",
                "major_note",
                "plan_program_type",
            )),
        )
    )


def _offer(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "province": str(row.get("province") or ""),
        "application_year": int(
            row.get("year") or row.get("application_year") or 0
        ),
        "category": str(row.get("category") or ""),
        "batch": str(row.get("batch") or ""),
        "major_group": str(row.get("major_group") or ""),
        "major_code": str(row.get("major_code") or ""),
        "major_name": str(row.get("major_name") or ""),
        "major_note": str(row.get("major_note") or ""),
        "plan_program_type": resolved_plan_program_type(row),
    }


def _offers(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (_offer(row) for row in rows),
        key=lambda offer: (
            offer["province"],
            offer["application_year"],
            offer["category"],
            offer["batch"],
            offer["major_group"],
            offer["major_code"],
            offer["major_name"],
            offer["major_note"],
            offer["plan_program_type"],
        ),
    )


def _row_in_context(
    row: Mapping[str, Any],
    context: Mapping[str, Any],
    adapter: ProvinceAdapter,
) -> bool:
    for key in ("province", "application_year", "major_group"):
        wanted = str(context.get(key) or "").strip()
        actual = str(
            row.get("year" if key == "application_year" else key) or ""
        ).strip()
        if wanted and wanted != actual:
            return False
    for key, normalizer in (
        ("category", adapter.normalize_category),
        ("batch", adapter.normalize_batch),
    ):
        wanted = str(context.get(key) or "").strip()
        if not wanted:
            continue
        if normalizer(wanted) != normalizer(
            str(row.get(key) or "").strip()
        ):
            return False
    return True


def _match_plan_rows(
    source_name: str,
    rows: Sequence[Mapping[str, Any]],
    adapter: ProvinceAdapter,
) -> tuple[list[Mapping[str, Any]], str]:
    normalized_source = physical._normalized_name(source_name)
    canonical_source = adapter.normalize_major_name(normalized_source)
    direct: list[Mapping[str, Any]] = []
    aliases: list[Mapping[str, Any]] = []
    contained: list[Mapping[str, Any]] = []
    for row in rows:
        normalized_row_name = physical._normalized_name(
            str(row.get("major_name") or "")
        )
        if canonical_source == normalized_row_name:
            direct.append(row)
            continue
        if canonical_source in physical._plan_aliases(dict(row)):
            aliases.append(row)
            continue
        if canonical_source in physical._contained_majors(dict(row)):
            contained.append(row)
    if direct:
        return direct, (
            "ALIAS" if normalized_source != canonical_source else "DIRECT"
        )
    if aliases:
        return aliases, "ALIAS"
    if contained:
        return contained, "CONTAINED"
    return [], ""


def _explicit_all_majors_evidence(
    evidence: Sequence[Mapping[str, Any]],
) -> bool:
    for item in evidence:
        if str(item.get("role") or "") != "MAJOR_SCOPE":
            continue
        raw_quote = str(item.get("quote") or "")
        if physical.explicit_all_major_complement_groups(raw_quote):
            return True
        quote = physical._normalized_name(raw_quote)
        match = re.search(
            r"(?:学校|本校)?(?:当年)?(?:招生)?(?:的)?"
            r"(?:所有|全部)(?:当年)?(?:招生)?专业",
            quote,
        )
        if match is None:
            continue
        prefix = quote[max(0, match.start() - 8) : match.start()]
        if re.search(r"(?:不|非|并非|不是|除外|除了|不含).{0,6}$", prefix):
            continue
        return True
    return False


def _normalized_group_id(value: str) -> str:
    normalized = physical._normalized_name(value)
    normalized = re.sub(r"^第?", "", normalized)
    normalized = re.sub(r"专业组$", "", normalized)
    return normalized.strip("()（）").lower()


def _evidence_group_ids(
    evidence: Sequence[Mapping[str, Any]],
) -> set[str]:
    result: set[str] = set()
    for item in evidence:
        if str(item.get("role") or "") != "MAJOR_SCOPE":
            continue
        quote = str(item.get("quote") or "")
        for match in re.finditer(
            r"第?\s*[（(]?\s*([0-9A-Za-z]{1,16})\s*[）)]?\s*专业组",
            quote,
        ):
            result.add(_normalized_group_id(match.group(1)))
    return result


def _exception_excluded_offers(
    *,
    evidence: Sequence[Mapping[str, Any]],
    excluded_major_names: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
    province_adapter: ProvinceAdapter,
) -> tuple[list[dict[str, Any]], list[str]]:
    normalized_excluded_names = tuple(
        dict.fromkeys(
            name
            for name in (
                str(value or "").strip()
                for value in excluded_major_names
            )
            if name
        )
    )
    if normalized_excluded_names:
        excluded: list[dict[str, Any]] = []
        reasons: list[str] = []
        for name in normalized_excluded_names:
            matched, _match_method = _match_plan_rows(
                name,
                rows,
                province_adapter,
            )
            if not matched:
                continue
            excluded.extend(_offer(row) for row in matched)
            reasons.append(name)
        unique = {
            (
                offer["province"],
                offer["application_year"],
                offer["category"],
                offer["batch"],
                offer["major_group"],
                offer["major_code"],
                offer["major_name"],
            ): offer
            for offer in excluded
        }
        return (
            [unique[key] for key in sorted(unique)],
            sorted(set(reasons)),
        )
    quotes = [
        physical._normalized_name(str(item.get("quote") or ""))
        for item in evidence
        if str(item.get("role") or "") == "EXCEPTION"
        and str(item.get("quote") or "").strip()
    ]
    if not quotes:
        return [], []
    static_markers = (
        "中外合作办学",
        "中外合作",
        "专项计划",
        "定向就业",
        "特殊类型",
        "预科",
    )
    excluded: list[dict[str, Any]] = []
    reasons: list[str] = []
    for row in rows:
        name = physical._normalized_name(str(row.get("major_name") or ""))
        note = physical._normalized_name(str(row.get("major_note") or ""))
        searchable = name + note
        aliases = set(physical._plan_aliases(dict(row)))
        aliases.update(physical._contained_majors(dict(row)))
        aliases.add(name)
        for quote in quotes:
            matched = sorted(
                marker
                for marker in static_markers
                if marker in quote and marker in searchable
            )
            matched.extend(
                sorted(
                    alias
                    for alias in aliases
                    if alias and alias in quote and alias in searchable
                )
            )
            if not matched:
                continue
            excluded.append(_offer(row))
            reasons.extend(matched)
            break
    unique = {
        (
            offer["province"],
            offer["application_year"],
            offer["category"],
            offer["batch"],
            offer["major_group"],
            offer["major_code"],
            offer["major_name"],
        ): offer
        for offer in excluded
    }
    return (
        [unique[key] for key in sorted(unique)],
        sorted(set(reasons)),
    )


def compile_major_scope(
    *,
    scope_basis: str,
    major_names: Sequence[str],
    academic_unit_names: Sequence[str] = (),
    special_plan_names: Sequence[str] = (),
    applicable_provinces: Sequence[str] = (),
    excluded_major_names: Sequence[str] = (),
    evidence: Sequence[Mapping[str, Any]],
    allowed_contexts: Sequence[Mapping[str, Any]],
    plan_rows: Sequence[Mapping[str, Any]],
    province_adapter: ProvinceAdapter,
) -> dict[str, Any]:
    basis = str(scope_basis or "").strip()
    supported_plan_rows = v1_supported_plan_rows(plan_rows)
    names = tuple(
        dict.fromkeys(
            str(name).strip()
            for name in major_names
            if str(name).strip()
        )
    )
    contexts = tuple(
        dict(context)
        for context in allowed_contexts
        if isinstance(context, Mapping)
    ) or (
        {
            "province": province_adapter.province,
            "application_year": province_adapter.application_year,
        },
    )
    scoped_rows = tuple(
        row
        for row in supported_plan_rows
        if any(
            _row_in_context(row, context, province_adapter)
            for context in contexts
        )
    )
    normalized_special_plans = normalize_special_plan_names(
        special_plan_names
    )
    normalized_academic_units = normalize_academic_unit_names(
        academic_unit_names
    )
    if basis == "NAMED_ACADEMIC_UNITS":
        diagnostics = [
            {
                "code": (
                    "ACADEMIC_UNIT_DEFERRED_TO_PROJECTION"
                    if normalized_academic_units
                    else "ACADEMIC_UNIT_NAME_REQUIRED"
                ),
                "academic_unit_names": normalized_academic_units,
            }
        ]
        status = (
            COMPILED
            if normalized_academic_units
            else NEEDS_REVIEW
        )
        return {
            "scope_basis": basis,
            "source_major_names": [],
            "academic_unit_names": normalized_academic_units,
            "status": status,
            "offers": [],
            "matches": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "diagnostics": diagnostics,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            "dependency_sha256": sha256_json(
                {
                    "scope_basis": basis,
                    "academic_unit_names": normalized_academic_units,
                    "evidence": list(evidence),
                    "adapter_sha256": province_adapter.adapter_sha256,
                }
            ),
        }
    if basis == "SPECIAL_PLAN" and normalized_special_plans:
        normalized_provinces = normalize_applicable_provinces_strict(
            applicable_provinces
        )
        diagnostics = [
            {
                "code": (
                    "SPECIAL_PLAN_DEFERRED_TO_PROJECTION"
                    if normalized_special_plans
                    else "SPECIAL_PLAN_NAME_REQUIRED"
                ),
                "special_plan_names": normalized_special_plans,
                "applicable_provinces": normalized_provinces,
            }
        ]
        status = (
            COMPILED
            if normalized_special_plans
            else NEEDS_REVIEW
        )
        return {
            "scope_basis": basis,
            "source_major_names": [],
            "special_plan_names": normalized_special_plans,
            "applicable_provinces": normalized_provinces,
            "status": status,
            "offers": [],
            "matches": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "diagnostics": diagnostics,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            "dependency_sha256": sha256_json(
                {
                    "scope_basis": basis,
                    "special_plan_names": normalized_special_plans,
                    "applicable_provinces": normalized_provinces,
                    "evidence": list(evidence),
                    "adapter_sha256": province_adapter.adapter_sha256,
                }
            ),
        }
    group_contexts = {
        (
            province_adapter.normalize_category(
                str(row.get("category") or "")
            ),
            province_adapter.normalize_batch(str(row.get("batch") or "")),
            str(row.get("major_group") or ""),
        )
        for row in scoped_rows
    }
    if basis == "MAJOR_GROUP":
        wanted_groups = _evidence_group_ids(evidence)
        wanted_groups.update(
            _normalized_group_id(str(context.get("major_group") or ""))
            for context in contexts
            if str(context.get("major_group") or "").strip()
        )
        wanted_groups.update(
            _normalized_group_id(name) for name in names
        )
        wanted_groups.discard("")
        group_rows = tuple(
            row
            for row in scoped_rows
            if not wanted_groups
            or _normalized_group_id(
                str(row.get("major_group") or "")
            )
            in wanted_groups
        )
        selected_group_contexts = {
            (
                province_adapter.normalize_category(
                    str(row.get("category") or "")
                ),
                province_adapter.normalize_batch(
                    str(row.get("batch") or "")
                ),
                _normalized_group_id(
                    str(row.get("major_group") or "")
                ),
            )
            for row in group_rows
        }
        if len(selected_group_contexts) == 1 and group_rows:
            selected_group_context = next(iter(selected_group_contexts))
            offers = tuple(_offers(group_rows))
            diagnostics = [
                {
                    "code": "MAJOR_GROUP_CONTEXT_COMPILED",
                    "group_id": selected_group_context[2],
                    "candidate_offers": list(offers),
                    "adapter_version": province_adapter.adapter_version,
                    "adapter_sha256": province_adapter.adapter_sha256,
                    "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                }
            ]
            return {
                "scope_basis": basis,
                "source_major_names": list(names),
                "status": COMPILED,
                "offers": list(offers),
                "matches": [
                    {
                        "source_major_name": names[0]
                        if names
                        else diagnostics[0]["group_id"],
                        "match_kind": "GROUP_CONTEXT",
                        "offers": list(offers),
                    }
                ],
                "missing_major_names": [],
                "ambiguous_major_names": [],
                "diagnostics": diagnostics,
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                "dependency_sha256": sha256_json(
                    {
                        "scope_basis": basis,
                        "group_contexts": list(selected_group_context),
                        "evidence": list(evidence),
                        "offers": list(offers),
                        "adapter_sha256": province_adapter.adapter_sha256,
                        "plan_snapshot_sha256": plan_snapshot_sha256(
                            plan_rows
                        ),
                    }
                ),
            }
    if basis == "MAJOR_GROUP" and len(group_contexts) > 1:
        diagnostics = [
            {
                "code": "AMBIGUOUS_GROUP_CONTEXT",
                "candidate_offers": _offers(scoped_rows),
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            }
        ]
        return {
            "scope_basis": basis,
            "source_major_names": list(names),
            "status": AMBIGUOUS,
            "offers": [],
            "matches": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "diagnostics": diagnostics,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            "dependency_sha256": sha256_json(
                {
                    "scope_basis": basis,
                    "major_names": list(names),
                    "evidence": list(evidence),
                    "diagnostics": diagnostics,
                    "adapter_sha256": province_adapter.adapter_sha256,
                    "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                }
            ),
        }
    if basis == "ALL_MAJORS_EXPLICIT":
        explicit = _explicit_all_majors_evidence(evidence)
        excluded_offers, exception_reasons = _exception_excluded_offers(
            evidence=evidence,
            excluded_major_names=excluded_major_names,
            rows=scoped_rows,
            province_adapter=province_adapter,
        )
        excluded_keys = {
            (
                offer["province"],
                offer["application_year"],
                offer["category"],
                offer["batch"],
                offer["major_group"],
                offer["major_code"],
                offer["major_name"],
            )
            for offer in excluded_offers
        }
        offers = tuple(
            offer
            for offer in _offers(scoped_rows)
            if (
                offer["province"],
                offer["application_year"],
                offer["category"],
                offer["batch"],
                offer["major_group"],
                offer["major_code"],
                offer["major_name"],
            )
            not in excluded_keys
        )
        status = (
            ALL_MAJORS
            if explicit and offers
            else NOT_APPLICABLE
            if explicit
            else NEEDS_REVIEW
        )
        diagnostics = [
            {
                "code": (
                    "ALL_MAJORS_EXCEPTIONS_APPLIED"
                    if explicit and excluded_offers
                    else "ALL_MAJORS_CONFIRMED"
                    if explicit
                    else "ALL_MAJORS_EVIDENCE_REQUIRED"
                ),
                "candidate_offers": list(offers),
                "excluded_offers": excluded_offers,
                "exception_reasons": exception_reasons,
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            }
        ]
        return {
            "scope_basis": basis,
            "source_major_names": list(names),
            "status": status,
            "offers": list(offers) if status == ALL_MAJORS else [],
            "matches": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "diagnostics": diagnostics,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                "dependency_sha256": sha256_json(
                {
                    "scope_basis": basis,
                    "evidence": list(evidence),
                    "offers": list(offers) if status == ALL_MAJORS else [],
                    "diagnostics": diagnostics,
                    "adapter_sha256": province_adapter.adapter_sha256,
                    "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                }
            ),
        }
    if basis == "UNKNOWN":
        diagnostics = [
            {
                "code": "MAJOR_SCOPE_UNKNOWN",
                "source_major_name": name,
                "candidate_offers": _offers(scoped_rows),
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            }
            for name in names
        ] or [
            {
                "code": "MAJOR_SCOPE_UNKNOWN",
                "candidate_offers": _offers(scoped_rows),
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            }
        ]
        return {
            "scope_basis": basis,
            "source_major_names": list(names),
            "status": NEEDS_REVIEW,
            "offers": [],
            "matches": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "diagnostics": diagnostics,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            "dependency_sha256": sha256_json(
                {
                    "scope_basis": basis,
                    "major_names": list(names),
                    "evidence": list(evidence),
                    "diagnostics": diagnostics,
                    "adapter_sha256": province_adapter.adapter_sha256,
                    "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
                }
            ),
        }
    matches = []
    matched_rows: list[Mapping[str, Any]] = []
    missing_names: list[str] = []
    for name in names:
        rows, match_kind = _match_plan_rows(
            name,
            scoped_rows,
            province_adapter,
        )
        if not rows:
            missing_names.append(name)
            continue
        matched_rows.extend(rows)
        matches.append(
            {
                "source_major_name": name,
                "match_kind": match_kind,
                "offers": _offers(rows),
            }
        )
    unique_offers = {
        (
            offer["province"],
            offer["application_year"],
            offer["category"],
            offer["batch"],
            offer["major_group"],
            offer["major_code"],
            offer["major_name"],
        ): offer
        for offer in (_offer(row) for row in matched_rows)
    }
    offers = tuple(
        unique_offers[key]
        for key in sorted(unique_offers)
    )
    excluded_offers, exception_reasons = _exception_excluded_offers(
        evidence=evidence,
        excluded_major_names=excluded_major_names,
        rows=scoped_rows,
        province_adapter=province_adapter,
    )
    excluded_keys = {
        (
            offer["province"],
            offer["application_year"],
            offer["category"],
            offer["batch"],
            offer["major_group"],
            offer["major_code"],
            offer["major_name"],
        )
        for offer in excluded_offers
    }
    offers = tuple(
        offer
        for offer in offers
        if (
            offer["province"],
            offer["application_year"],
            offer["category"],
            offer["batch"],
            offer["major_group"],
            offer["major_code"],
            offer["major_name"],
        )
        not in excluded_keys
    )
    if basis not in SCOPE_BASES or not names:
        status = NEEDS_REVIEW
    elif excluded_offers and not offers:
        status = NOT_APPLICABLE
    elif offers and not missing_names:
        status = COMPILED
    elif offers:
        status = "PARTIAL"
    else:
        status = NOT_APPLICABLE
    diagnostics = [
        {
            "code": (
                "NO_PLAN_MATCH"
                if name in missing_names
                else "MAJOR_SCOPE_MATCHED"
            ),
            "source_major_name": name,
            "candidate_offers": _offers(scoped_rows),
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
        }
        for name in names
    ]
    if excluded_offers:
        diagnostics.append(
            {
                "code": "NAMED_MAJOR_EXCEPTIONS_APPLIED",
                "excluded_offers": excluded_offers,
                "exception_reasons": exception_reasons,
                "adapter_version": province_adapter.adapter_version,
                "adapter_sha256": province_adapter.adapter_sha256,
                "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
            }
        )
    dependency = sha256_json(
        {
            "scope_basis": basis,
            "major_names": list(names),
            "evidence": list(evidence),
            "offers": list(offers),
            "excluded_offers": excluded_offers,
            "exception_reasons": exception_reasons,
            "adapter_version": province_adapter.adapter_version,
            "adapter_sha256": province_adapter.adapter_sha256,
            "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
        }
    )
    return {
        "scope_basis": basis,
        "source_major_names": list(names),
        "status": status,
        "offers": list(offers),
        "matches": matches,
        "missing_major_names": missing_names,
        "ambiguous_major_names": [],
        "diagnostics": diagnostics,
        "adapter_version": province_adapter.adapter_version,
        "adapter_sha256": province_adapter.adapter_sha256,
        "plan_snapshot_sha256": plan_snapshot_sha256(plan_rows),
        "dependency_sha256": dependency,
    }
