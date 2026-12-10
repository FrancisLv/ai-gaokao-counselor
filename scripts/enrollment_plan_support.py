"""V1 support policy for enrollment-plan program types."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


PLAN_PROGRAM_NORMAL = "NORMAL"
PLAN_PROGRAM_NATIONAL_SPECIAL = "NATIONAL_SPECIAL"
PLAN_PROGRAM_LOCAL_SPECIAL = "LOCAL_SPECIAL"
PLAN_PROGRAM_UNIVERSITY_SPECIAL = "UNIVERSITY_SPECIAL"
PLAN_PROGRAM_OTHER = "OTHER"
PLAN_PROGRAM_UNKNOWN = "UNKNOWN"

SPECIAL_PLAN_PROGRAM_TYPES = frozenset(
    {
        PLAN_PROGRAM_NATIONAL_SPECIAL,
        PLAN_PROGRAM_LOCAL_SPECIAL,
        PLAN_PROGRAM_UNIVERSITY_SPECIAL,
    }
)
V1_SUPPORTED_PLAN_PROGRAM_TYPES = frozenset(
    {PLAN_PROGRAM_NORMAL, PLAN_PROGRAM_OTHER}
)


def classify_plan_program_type(major_note: Any) -> str:
    note = "".join(str(major_note or "").split())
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
    if any(
        marker in note
        for marker in ("定向就业", "中外合作", "预科", "民族班")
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
        if program_type not in {
            PLAN_PROGRAM_NORMAL,
            *SPECIAL_PLAN_PROGRAM_TYPES,
            PLAN_PROGRAM_OTHER,
            PLAN_PROGRAM_UNKNOWN,
        }:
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
    if explicit:
        return explicit
    return classify_plan_program_type(row.get("major_note"))


def plan_program_type_label(program_type: str) -> str:
    return {
        PLAN_PROGRAM_NORMAL: "普通计划",
        PLAN_PROGRAM_NATIONAL_SPECIAL: "国家专项",
        PLAN_PROGRAM_LOCAL_SPECIAL: "地方专项",
        PLAN_PROGRAM_UNIVERSITY_SPECIAL: "高校专项",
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
