"""V1 support policy for enrollment-plan program types."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any


PLAN_PROGRAM_NORMAL = "NORMAL"
PLAN_PROGRAM_NATIONAL_SPECIAL = "NATIONAL_SPECIAL"
PLAN_PROGRAM_LOCAL_SPECIAL = "LOCAL_SPECIAL"
PLAN_PROGRAM_UNIVERSITY_SPECIAL = "UNIVERSITY_SPECIAL"
PLAN_PROGRAM_DIRECTED_SPECIAL = "DIRECTED_SPECIAL"
PLAN_PROGRAM_ART_SPECIAL = "ART_SPECIAL"
PLAN_PROGRAM_SPORTS_SPECIAL = "SPORTS_SPECIAL"
PLAN_PROGRAM_OTHER = "OTHER"
PLAN_PROGRAM_UNKNOWN = "UNKNOWN"

SPECIAL_PLAN_PROGRAM_TYPES = frozenset(
    {
        PLAN_PROGRAM_NATIONAL_SPECIAL,
        PLAN_PROGRAM_LOCAL_SPECIAL,
        PLAN_PROGRAM_UNIVERSITY_SPECIAL,
    }
)
V1_UNSUPPORTED_ADMISSION_PROGRAM_TYPES = frozenset(
    {
        PLAN_PROGRAM_DIRECTED_SPECIAL,
        PLAN_PROGRAM_ART_SPECIAL,
        PLAN_PROGRAM_SPORTS_SPECIAL,
    }
)
V1_SUPPORTED_PLAN_PROGRAM_TYPES = frozenset(
    {PLAN_PROGRAM_NORMAL, PLAN_PROGRAM_OTHER}
)
KNOWN_PLAN_PROGRAM_TYPES = frozenset(
    {
        PLAN_PROGRAM_NORMAL,
        *SPECIAL_PLAN_PROGRAM_TYPES,
        *V1_UNSUPPORTED_ADMISSION_PROGRAM_TYPES,
        PLAN_PROGRAM_OTHER,
        PLAN_PROGRAM_UNKNOWN,
    }
)
_DIRECTED_PROGRAM_RE = re.compile(
    r"定向就业|定向培养|定向招生|定向类(?:招生|计划|专业)?|"
    r"[（(]定向[）)]|公费定向|优师计划|"
    r"公费师范生|教师专项计划|农村订单定向|订单定向|"
    r"免费医学定向生|定向师范生|定向医学生"
)


def classify_plan_program_type(
    major_note: Any,
    *,
    category: Any = "",
    batch: Any = "",
    major_name: Any = "",
) -> str:
    note = "".join(str(major_note or "").split())
    normalized_category = "".join(str(category or "").split())
    normalized_batch = "".join(str(batch or "").split())
    normalized_major_name = "".join(str(major_name or "").split())
    admission_scope = normalized_category + normalized_batch
    if "体育" in admission_scope:
        return PLAN_PROGRAM_SPORTS_SPECIAL
    if "艺术" in admission_scope:
        return PLAN_PROGRAM_ART_SPECIAL
    matched = [
        program_type
        for marker, program_type in (
            ("国家专项", PLAN_PROGRAM_NATIONAL_SPECIAL),
            ("地方专项", PLAN_PROGRAM_LOCAL_SPECIAL),
            ("高校专项", PLAN_PROGRAM_UNIVERSITY_SPECIAL),
        )
        if marker in note
    ]
    if len(matched) > 1:
        return PLAN_PROGRAM_UNKNOWN
    if matched:
        return matched[0]
    if _DIRECTED_PROGRAM_RE.search(note) or _DIRECTED_PROGRAM_RE.search(
        normalized_major_name
    ):
        return PLAN_PROGRAM_DIRECTED_SPECIAL
    if any(
        marker in note
        for marker in ("中外合作", "预科", "民族班")
    ):
        return PLAN_PROGRAM_OTHER
    return PLAN_PROGRAM_NORMAL


def v1_supported_plan_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    group_types: dict[tuple[str, str, str, str, str], set[str]] = {}
    normalized_rows: list[dict[str, Any]] = []
    for source in rows:
        row = dict(source)
        program_type = resolved_plan_program_type(row)
        if program_type not in KNOWN_PLAN_PROGRAM_TYPES:
            program_type = PLAN_PROGRAM_UNKNOWN
        row["plan_program_type"] = program_type
        key = _group_key(row)
        group_types.setdefault(key, set()).add(program_type)
        normalized_rows.append(row)

    supported: list[dict[str, Any]] = []
    for row in normalized_rows:
        types = group_types[_group_key(row)]
        if types.issubset(V1_SUPPORTED_PLAN_PROGRAM_TYPES):
            supported.append(row)
    return supported


def resolved_plan_program_type(row: Mapping[str, Any]) -> str:
    explicit = str(row.get("plan_program_type") or "").strip()
    inferred = classify_plan_program_type(
        row.get("major_note")
        or row.get("notes")
        or row.get("plan_note"),
        category=row.get("category"),
        batch=row.get("batch"),
        major_name=row.get("major_name"),
    )
    if inferred in {
        PLAN_PROGRAM_NATIONAL_SPECIAL,
        PLAN_PROGRAM_LOCAL_SPECIAL,
        PLAN_PROGRAM_UNIVERSITY_SPECIAL,
        *V1_UNSUPPORTED_ADMISSION_PROGRAM_TYPES,
    }:
        return inferred
    if explicit:
        return explicit
    return inferred


def plan_program_type_label(program_type: str) -> str:
    return {
        PLAN_PROGRAM_NORMAL: "普通计划",
        PLAN_PROGRAM_NATIONAL_SPECIAL: "国家专项",
        PLAN_PROGRAM_LOCAL_SPECIAL: "地方专项",
        PLAN_PROGRAM_UNIVERSITY_SPECIAL: "高校专项",
        PLAN_PROGRAM_DIRECTED_SPECIAL: "定向类招生",
        PLAN_PROGRAM_ART_SPECIAL: "艺术类特殊招生",
        PLAN_PROGRAM_SPORTS_SPECIAL: "体育类特殊招生",
        PLAN_PROGRAM_OTHER: "其他特殊类型",
        PLAN_PROGRAM_UNKNOWN: "计划类型待确认",
    }.get(program_type, "计划类型待确认")


def _group_key(row: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    return (
        str(row.get("province") or "").strip(),
        str(row.get("application_year") or row.get("year") or "").strip(),
        str(row.get("category") or "").strip(),
        str(row.get("batch") or "").strip(),
        str(row.get("major_group") or "").strip(),
    )
