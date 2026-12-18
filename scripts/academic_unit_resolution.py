"""Evidence-backed resolution of an academic unit to plan offerings."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from canonical_json import sha256_json
from charter_major_names import canonical_major_name
from charter_rule_scope_contract import (
    normalize_academic_unit_name,
    normalize_scope_text,
)
from enrollment_plan_support import (
    PLAN_PROGRAM_OTHER,
    resolved_plan_program_type,
)


AUTO_VERIFIED = "AUTO_VERIFIED"
PROPOSED = "PROPOSED"
CONFIRMED = "CONFIRMED"
UNRESOLVED = "UNRESOLVED"
STALE = "STALE"
EXECUTABLE_STATUSES = frozenset({AUTO_VERIFIED, CONFIRMED})

_COOPERATIVE_MARKERS = (
    "中外合作办学",
    "中外合作",
    "国际项目",
    "国际学院",
    "合作办学",
)
_TUITION_PATTERNS = (
    re.compile(
        r"学费(?:标准)?(?:为|是)?[^。；\n]{0,12}?"
        r"(?:每学年|每年)?[^。；\n]{0,8}?"
        r"(\d+(?:\.\d+)?)\s*(万元|元)"
    ),
    re.compile(
        r"(?:每学年|每年)[^。；\n]{0,10}?"
        r"(\d+(?:\.\d+)?)\s*(万元|元)[^。；\n]{0,6}?学费"
    ),
)


@dataclass(frozen=True)
class AcademicUnitResolution:
    source_unit_name: str
    normalized_unit_name: str
    status: str
    member_offerings: tuple[dict[str, str], ...] = ()
    evidence_summary: str = ""
    evidence_sha256: str = ""
    plan_snapshot_sha256: str = ""
    resolution_id: str = ""
    version: int = 0
    confirmed_by: str = ""

    @property
    def is_executable(self) -> bool:
        return self.status in EXECUTABLE_STATUSES


@dataclass(frozen=True)
class AcademicUnitProposal:
    source_unit_name: str
    normalized_unit_name: str
    status: str
    member_offerings: tuple[dict[str, str], ...]
    evidence: tuple[dict[str, Any], ...]
    evidence_summary: str
    evidence_sha256: str
    plan_snapshot_sha256: str
    diagnostics: tuple[dict[str, Any], ...] = field(
        default_factory=tuple
    )


def row_tuition(row: Mapping[str, Any]) -> int:
    raw = row.get("tuition")
    if raw in (None, ""):
        raw = row.get("plan_tuition")
    if raw in (None, ""):
        raw = row.get("catalog_tuition")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return 0
    if value < 0 or value != value.to_integral_value():
        return 0
    return int(value)


def _row_notes(row: Mapping[str, Any]) -> str:
    return " ".join(
        str(value or "")
        for value in (
            row.get("major_note"),
            row.get("notes"),
            row.get("plan_note"),
        )
    )


def _offering_key(offering: Mapping[str, Any]) -> tuple[str, str]:
    return (
        canonical_major_name(offering.get("major_name")),
        str(offering.get("plan_program_type") or "").strip(),
    )


def member_offering_from_row(
    row: Mapping[str, Any],
) -> dict[str, str]:
    return {
        "major_name": canonical_major_name(row.get("major_name")),
        "plan_program_type": resolved_plan_program_type(row),
    }


def normalize_member_offerings(
    values: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, str], ...]:
    by_key: dict[tuple[str, str], dict[str, str]] = {}
    for value in values:
        offering = {
            "major_name": canonical_major_name(
                value.get("major_name")
            ),
            "plan_program_type": str(
                value.get("plan_program_type") or ""
            ).strip(),
        }
        if not offering["major_name"]:
            continue
        by_key[_offering_key(offering)] = offering
    return tuple(
        by_key[key] for key in sorted(by_key)
    )


def offering_matches_row(
    offering: Mapping[str, Any],
    row: Mapping[str, Any],
) -> bool:
    return _offering_key(offering) == _offering_key(
        member_offering_from_row(row)
    )


def school_year_plan_snapshot_sha256(
    rows: Sequence[Mapping[str, Any]],
) -> str:
    normalized = sorted(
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
                "plan_program_type": resolved_plan_program_type(row),
                "tuition": row_tuition(row),
                "major_note": _row_notes(row),
                "data_revision_id": str(
                    row.get("data_revision_id") or ""
                ),
            }
            for row in rows
        ),
        key=lambda item: tuple(
            str(item[key])
            for key in (
                "province",
                "application_year",
                "category",
                "batch",
                "major_group",
                "major_code",
                "major_name",
                "plan_program_type",
                "tuition",
                "major_note",
                "data_revision_id",
            )
        ),
    )
    return sha256_json(normalized)


def _extract_unit_facts(
    unit_name: str,
    charter_text: str,
) -> dict[str, Any]:
    normalized_unit = normalize_scope_text(unit_name)
    facts: dict[str, Any] = {
        "cooperative": False,
        "tuition": 0,
        "quotes": [],
    }
    if not normalized_unit:
        return facts
    for raw_sentence in re.split(r"[\n。；;]", charter_text):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        normalized_sentence = normalize_scope_text(sentence)
        if normalized_unit not in normalized_sentence:
            continue
        used = False
        if any(
            marker in normalized_sentence
            for marker in _COOPERATIVE_MARKERS
        ):
            facts["cooperative"] = True
            used = True
        for pattern in _TUITION_PATTERNS:
            match = pattern.search(sentence)
            if match is None:
                continue
            amount = Decimal(match.group(1))
            if match.group(2) == "万元":
                amount *= 10000
            if amount >= 0 and amount == amount.to_integral_value():
                facts["tuition"] = int(amount)
            used = True
            break
        if used:
            facts["quotes"].append(sentence)
    facts["quotes"] = list(dict.fromkeys(facts["quotes"]))
    return facts


def _direct_named_rows(
    unit_name: str,
    rows: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    normalized_unit = normalize_scope_text(unit_name)
    if not normalized_unit:
        return []
    result = []
    for row in rows:
        major_name = normalize_scope_text(row.get("major_name"))
        note = normalize_scope_text(_row_notes(row))
        if (
            normalized_unit in major_name
            or normalized_unit in note
        ):
            result.append(row)
    return result


def _row_supports_cooperation(row: Mapping[str, Any]) -> bool:
    if resolved_plan_program_type(row) != PLAN_PROGRAM_OTHER:
        return False
    note = normalize_scope_text(_row_notes(row))
    return any(
        marker in note for marker in _COOPERATIVE_MARKERS
    )


def _rows_share_group_per_scope(
    rows: Sequence[Mapping[str, Any]],
) -> bool:
    groups: dict[tuple[str, str, str], set[str]] = {}
    for row in rows:
        group = str(row.get("major_group") or "").strip()
        if not group:
            continue
        key = (
            str(row.get("province") or "").strip(),
            str(row.get("category") or "").strip(),
            str(row.get("batch") or "").strip(),
        )
        groups.setdefault(key, set()).add(group)
    return all(len(values) <= 1 for values in groups.values())


def _plan_evidence_row(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "kind": "PLAN_OFFERING",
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
        "plan_program_type": resolved_plan_program_type(row),
        "tuition": row_tuition(row),
        "major_note": _row_notes(row).strip(),
        "data_revision_id": str(
            row.get("data_revision_id") or ""
        ),
    }


def propose_academic_unit_resolution(
    *,
    source_revision_id: str,
    unit_name: str,
    charter_text: str,
    plan_rows: Sequence[Mapping[str, Any]],
    plan_snapshot_sha256: str | None = None,
) -> AcademicUnitProposal:
    normalized_unit_name = normalize_academic_unit_name(unit_name)
    plan_snapshot = (
        plan_snapshot_sha256
        or school_year_plan_snapshot_sha256(plan_rows)
    )
    direct_rows = _direct_named_rows(
        normalized_unit_name,
        plan_rows,
    )
    if direct_rows:
        offerings = normalize_member_offerings(
            [member_offering_from_row(row) for row in direct_rows]
        )
        evidence = tuple(
            _plan_evidence_row(row)
            for row in sorted(
                direct_rows,
                key=lambda item: tuple(
                    str(item.get(key) or "")
                    for key in (
                        "province",
                        "category",
                        "batch",
                        "major_group",
                        "major_code",
                        "major_name",
                    )
                ),
            )
        )
        evidence_hash = sha256_json(
            {
                "source_revision_id": source_revision_id,
                "unit_name": normalized_unit_name,
                "evidence": evidence,
            }
        )
        names = "、".join(
            f"{item['major_name']}（{item['plan_program_type']}）"
            for item in offerings
        )
        return AcademicUnitProposal(
            source_unit_name=str(unit_name).strip(),
            normalized_unit_name=normalized_unit_name,
            status=AUTO_VERIFIED,
            member_offerings=offerings,
            evidence=evidence,
            evidence_summary=(
                f"招生计划字段明确写出“{unit_name}”，"
                f"匹配到 {names}。"
            ),
            evidence_sha256=evidence_hash,
            plan_snapshot_sha256=plan_snapshot,
            diagnostics=(
                {
                    "code": "ACADEMIC_UNIT_DIRECT_PLAN_MATCH",
                    "member_count": len(offerings),
                },
            ),
        )

    facts = _extract_unit_facts(
        normalized_unit_name,
        charter_text,
    )
    candidate_rows: list[Mapping[str, Any]] = []
    if facts["tuition"] or facts["cooperative"]:
        for row in plan_rows:
            if not canonical_major_name(row.get("major_name")):
                continue
            if facts["tuition"] and row_tuition(row) != facts["tuition"]:
                continue
            if facts["cooperative"] and not _row_supports_cooperation(row):
                continue
            candidate_rows.append(row)

    offerings = normalize_member_offerings(
        [member_offering_from_row(row) for row in candidate_rows]
    )
    diagnostics: list[dict[str, Any]] = []
    if not candidate_rows:
        diagnostics.append(
            {
                "code": "ACADEMIC_UNIT_NO_UNIQUE_PLAN_CANDIDATE",
                "reason": "没有找到同时满足学院事实的唯一计划专业集合",
            }
        )
        status = UNRESOLVED
    elif not _rows_share_group_per_scope(candidate_rows):
        diagnostics.append(
            {
                "code": "ACADEMIC_UNIT_CROSS_GROUP_AMBIGUOUS",
                "reason": "候选成员在同一招生范围内跨多个专业组",
            }
        )
        status = UNRESOLVED
    else:
        diagnostics.append(
            {
                "code": "ACADEMIC_UNIT_DERIVED_CANDIDATE",
                "reason": "根据章程事实与当前招生计划推导出的唯一候选",
                "cooperative": bool(facts["cooperative"]),
                "tuition": int(facts["tuition"]),
            }
        )
        status = PROPOSED

    evidence_list: list[dict[str, Any]] = []
    for quote in facts["quotes"]:
        evidence_list.append(
            {
                "kind": "CHARTER_FACT",
                "source_revision_id": source_revision_id,
                "quote": quote,
            }
        )
    for row in sorted(
        candidate_rows,
        key=lambda item: tuple(
            str(item.get(key) or "")
            for key in (
                "province",
                "category",
                "batch",
                "major_group",
                "major_code",
                "major_name",
            )
        ),
    ):
        evidence_list.append(_plan_evidence_row(row))
    evidence = tuple(evidence_list)
    evidence_hash = sha256_json(
        {
            "source_revision_id": source_revision_id,
            "unit_name": normalized_unit_name,
            "status": status,
            "member_offerings": offerings,
            "evidence": evidence,
        }
    )
    if status == PROPOSED:
        names = "、".join(
            f"{item['major_name']}（{item['plan_program_type']}）"
            for item in offerings
        )
        summary = (
            f"根据章程中的学院事实与当前招生计划生成唯一候选："
            f"{names}；需数据治理确认后生效。"
        )
    else:
        summary = (
            "当前已导入章程和招生计划不足以唯一确定学院专业集合，"
            "需要数据治理补充依据或确认本省未投放。"
        )
    return AcademicUnitProposal(
        source_unit_name=str(unit_name).strip(),
        normalized_unit_name=normalized_unit_name,
        status=status,
        member_offerings=offerings if status == PROPOSED else (),
        evidence=evidence,
        evidence_summary=summary,
        evidence_sha256=evidence_hash,
        plan_snapshot_sha256=plan_snapshot,
        diagnostics=tuple(diagnostics),
    )


def available_plan_offerings(
    plan_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in plan_rows:
        offering = member_offering_from_row(row)
        key = _offering_key(offering)
        if not key[0]:
            continue
        item = grouped.setdefault(
            key,
            {
                **offering,
                "tuition": row_tuition(row),
                "major_groups": set(),
            },
        )
        group = str(row.get("major_group") or "").strip()
        if group:
            item["major_groups"].add(group)
    return [
        {
            **item,
            "major_groups": sorted(item["major_groups"]),
        }
        for _, item in sorted(grouped.items())
    ]
