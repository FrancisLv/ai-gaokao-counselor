"""Deterministic compilation of model-proposed major scope into plan offers."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

import charter_physical_rules as physical
from province_adapter import ProvinceAdapter


SCOPE_BASES = {
    "ALL_MAJORS_EXPLICIT",
    "NAMED_MAJORS",
    "MAJOR_GROUP",
    "SPECIAL_PLAN",
    "UNKNOWN",
}

COMPILED = "COMPILED"
ALL_MAJORS = "ALL_MAJORS"
NOT_APPLICABLE = "NOT_APPLICABLE"
AMBIGUOUS = "AMBIGUOUS"
NEEDS_REVIEW = "NEEDS_REVIEW"
INVALID = "INVALID"


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def plan_snapshot_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    return _sha256_json(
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
        quote = physical._normalized_name(str(item.get("quote") or ""))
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


def compile_major_scope(
    *,
    scope_basis: str,
    major_names: Sequence[str],
    evidence: Sequence[Mapping[str, Any]],
    allowed_contexts: Sequence[Mapping[str, Any]],
    plan_rows: Sequence[Mapping[str, Any]],
    province_adapter: ProvinceAdapter,
) -> dict[str, Any]:
    basis = str(scope_basis or "").strip()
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
        for row in plan_rows
        if any(
            _row_in_context(row, context, province_adapter)
            for context in contexts
        )
    )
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
            "dependency_sha256": _sha256_json(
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
        offers = tuple(_offers(scoped_rows))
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
                    "ALL_MAJORS_CONFIRMED"
                    if explicit
                    else "ALL_MAJORS_EVIDENCE_REQUIRED"
                ),
                "candidate_offers": list(offers),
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
            "dependency_sha256": _sha256_json(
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
            "dependency_sha256": _sha256_json(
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
    if basis not in SCOPE_BASES or not names:
        status = NEEDS_REVIEW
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
    dependency = _sha256_json(
        {
            "scope_basis": basis,
            "major_names": list(names),
            "evidence": list(evidence),
            "offers": list(offers),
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
