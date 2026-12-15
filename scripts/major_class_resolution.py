"""Resolve source major classes into school-offered major names."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from charter_major_names import canonical_major_name


AUTO_VERIFIED = "AUTO_VERIFIED"
PROPOSED = "PROPOSED"
UNRESOLVED = "UNRESOLVED"
CONFIRMED_NOT_OFFERED = "CONFIRMED_NOT_OFFERED"
DEFERRED = "DEFERRED"
STALE = "STALE"

_NATIONAL_MAJOR_CODE = re.compile(r"^\d{6}[A-Z]{0,2}$")


@dataclass(frozen=True)
class ConfirmedClassDefinition:
    member_major_names: Sequence[str]
    evidence_summary: str


@dataclass(frozen=True)
class ConfirmedNotOffered:
    evidence_summary: str
    scope_key: str


@dataclass(frozen=True)
class MajorClassResolution:
    source_class_name: str
    normalized_class_name: str
    status: str
    standard_class_code: str
    standard_class_name: str
    member_major_names: list[str]
    evidence_summary: str
    resolution_id: str = ""
    resolution_scope_key: str = ""


def resolution_scope_key(
    *,
    province: str,
    application_year: int,
    category: str,
    batch: str,
    plan_snapshot_sha256: str,
) -> str:
    return ":".join(
        (
            province,
            str(int(application_year)),
            category,
            batch,
            plan_snapshot_sha256,
        )
    )


def extract_school_major_rows(
    text: str,
) -> list[dict[str, str]]:
    lines = [
        re.sub(r"\s+", "", line)
        for line in str(text or "").splitlines()
        if re.sub(r"\s+", "", line)
    ]
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for index, line in enumerate(lines):
        if not _NATIONAL_MAJOR_CODE.fullmatch(line):
            continue
        college_index = -1
        for candidate in range(index + 1, min(index + 7, len(lines))):
            if lines[candidate].endswith("学院"):
                college_index = candidate
                break
        if college_index <= index + 1:
            continue
        major_name = "".join(lines[index + 1:college_index])
        college = lines[college_index]
        if not major_name:
            continue
        key = (line, major_name, college)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "major_code": line,
                "major_name": major_name,
                "college": college,
            }
        )
    return rows


def _ordered_unique(values: Sequence[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _rows_by_class_code(
    school_major_rows: Sequence[Mapping[str, Any]],
    catalog_classes: Mapping[str, str],
) -> dict[str, list[Mapping[str, Any]]]:
    result: dict[str, list[Mapping[str, Any]]] = {
        code: [] for code in sorted(catalog_classes)
    }
    for row in school_major_rows:
        code = str(row.get("major_code") or "").strip()
        prefix = code[:4]
        if prefix in result:
            result[prefix].append(row)
    return result


def _member_names(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    return _ordered_unique(
        str(row.get("major_name") or "") for row in rows
    )


def _candidate_class_code(
    normalized_name: str,
    rows_by_code: Mapping[str, Sequence[Mapping[str, Any]]],
    catalog_classes: Mapping[str, str],
) -> str:
    core = normalized_name.removesuffix("类")
    if len(core) < 3:
        return ""
    candidates: list[str] = []
    for code, rows in rows_by_code.items():
        if not rows:
            continue
        standard_name = str(catalog_classes.get(code) or "").removesuffix(
            "类"
        )
        colleges = [
            str(row.get("college") or "").strip()
            for row in rows
            if str(row.get("college") or "").strip()
        ]
        if core in standard_name or (
            colleges
            and all(core in college for college in colleges)
        ):
            candidates.append(code)
    return candidates[0] if len(candidates) == 1 else ""


def resolve_major_classes(
    *,
    class_names: Sequence[Any],
    school_major_rows: Sequence[Mapping[str, Any]],
    catalog_classes: Mapping[str, str],
    confirmed_definitions: Mapping[
        str,
        ConfirmedClassDefinition,
    ] | None = None,
    confirmed_not_offered: Mapping[str, ConfirmedNotOffered] | None = None,
    resolution_scope_key: str = "",
) -> dict[str, MajorClassResolution]:
    definitions = confirmed_definitions or {}
    not_offered = confirmed_not_offered or {}
    rows_by_code = _rows_by_class_code(school_major_rows, catalog_classes)
    result: dict[str, MajorClassResolution] = {}
    for raw_name in class_names:
        source_name = str(raw_name or "").strip()
        normalized = canonical_major_name(source_name)
        if not normalized or normalized in result:
            continue
        not_offered_definition = not_offered.get(normalized)
        if (
            not_offered_definition is not None
            and not_offered_definition.scope_key == resolution_scope_key
        ):
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=CONFIRMED_NOT_OFFERED,
                standard_class_code="",
                standard_class_name="",
                member_major_names=[],
                evidence_summary=not_offered_definition.evidence_summary,
            )
            continue
        confirmed = definitions.get(normalized)
        if confirmed is not None:
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=AUTO_VERIFIED,
                standard_class_code="",
                standard_class_name="",
                member_major_names=_member_names(
                    [
                        {"major_name": name}
                        for name in confirmed.member_major_names
                    ]
                ),
                evidence_summary=confirmed.evidence_summary,
            )
            continue
        exact_code = next(
            (
                code
                for code, name in sorted(catalog_classes.items())
                if canonical_major_name(name) == normalized
            ),
            "",
        )
        if exact_code:
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=AUTO_VERIFIED,
                standard_class_code=exact_code,
                standard_class_name=str(catalog_classes[exact_code]),
                member_major_names=_member_names(rows_by_code[exact_code]),
                evidence_summary=(
                    f"国家专业代码族 {exact_code} 对应"
                    f"{catalog_classes[exact_code]}"
                ),
            )
            continue
        candidate_code = _candidate_class_code(
            normalized,
            rows_by_code,
            catalog_classes,
        )
        if candidate_code:
            candidate_rows = rows_by_code[candidate_code]
            colleges = _ordered_unique(
                str(row.get("college") or "")
                for row in candidate_rows
            )
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=PROPOSED,
                standard_class_code=candidate_code,
                standard_class_name=str(catalog_classes[candidate_code]),
                member_major_names=_member_names(candidate_rows),
                evidence_summary=(
                    f"国家专业代码族 {candidate_code}；所属学院："
                    + "、".join(colleges)
                ),
            )
            continue
        result[normalized] = MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized,
            status=UNRESOLVED,
            standard_class_code="",
            standard_class_name="",
            member_major_names=[],
            evidence_summary="没有唯一可验证的专业代码族或学校专业目录成员",
        )
    return result
