"""Resolve source major classes into school-offered major names."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from charter_major_names import canonical_major_name


AUTO_VERIFIED = "AUTO_VERIFIED"
PROPOSED = "PROPOSED"
UNRESOLVED = "UNRESOLVED"
CONFIRMED_NOT_OFFERED = "CONFIRMED_NOT_OFFERED"
DEFERRED = "DEFERRED"
STALE = "STALE"

_NATIONAL_MAJOR_CODE = re.compile(r"^\d{6}[A-Z]{0,2}$")
_TRAILING_PROGRAM_TYPE = re.compile(r"[（(][^（）()]*[）)]$")

SOURCE_NATIONAL_CATALOG = "NATIONAL_CATALOG"
MAJOR_TYPES = frozenset({"BASIC", "SPECIAL", "STATE_CONTROLLED"})


@dataclass(frozen=True)
class NationalCatalogMajor:
    major_code: str
    major_name: str
    major_type: str
    member_order: int


@dataclass(frozen=True)
class NationalCatalogClass:
    class_code: str
    class_name: str
    members: Sequence[NationalCatalogMajor]


@dataclass(frozen=True)
class NationalCatalog:
    catalog_version: str
    effective_year: int
    source_uri: str
    content_sha256: str
    coverage_status: str
    classes: Sequence[NationalCatalogClass]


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
    catalog_version: str = ""
    catalog_source_uri: str = ""
    catalog_content_sha256: str = ""
    catalog_coverage_status: str = ""
    member_majors: list[dict[str, str]] = field(default_factory=list)
    definition_key: str = ""
    definition_scope: dict[str, Any] = field(default_factory=dict)
    source_type: str = ""
    source_version: str = ""
    input_sha256: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def base_major_name(name: str) -> str:
    canonical = canonical_major_name(name)
    return _TRAILING_PROGRAM_TYPE.sub("", canonical).strip()


def school_definition_key(
    *,
    university_id: int,
    application_year: int,
    normalized_class_name: str,
    definition_scope: Mapping[str, Any] | None = None,
) -> str:
    prefix = (
        f"school:{int(university_id)}:{int(application_year)}:"
        f"{normalized_class_name}"
    )
    scope = dict(definition_scope or {})
    if not scope:
        return prefix
    return f"{prefix}:scope:{_sha256_json(scope)[:16]}"


def _member_identities_from_names(
    names: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, str]]:
    rows_by_name: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        name = canonical_major_name(row.get("major_name") or "")
        if name and name not in rows_by_name:
            rows_by_name[name] = row
    result: list[dict[str, str]] = []
    for raw_name in names:
        name = canonical_major_name(raw_name)
        if not name:
            continue
        row = rows_by_name.get(name)
        national_code = str(
            (row or {}).get("major_code") or ""
        ).strip()
        if not _NATIONAL_MAJOR_CODE.fullmatch(national_code):
            national_code = ""
        result.append(
            {
                "national_major_code": national_code,
                "national_major_name": name,
                "school_major_name": name,
                "base_major_name": base_major_name(name),
            }
        )
    return result


def _definition_input_sha256(
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    normalized_class_name: str,
    catalog: NationalCatalog | None,
    plan_rows: Sequence[Mapping[str, Any]],
    member_major_names: Sequence[str] = (),
    evidence_summary: str = "",
) -> str:
    relevant_plans = sorted(
        (
            {
                "province": str(row.get("province") or ""),
                "category": str(row.get("category") or ""),
                "batch": str(row.get("batch") or ""),
                "major_group": str(row.get("major_group") or ""),
                "major_code": str(row.get("major_code") or ""),
                "major_name": str(row.get("major_name") or ""),
                "major_note": str(row.get("major_note") or ""),
                "year": int(
                    row.get("year")
                    or row.get("application_year")
                    or 0
                ),
            }
            for row in plan_rows
        ),
        key=lambda row: json.dumps(
            row,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
    )
    return _sha256_json(
        {
            "version": "major-class-definition-input-v1",
            "university_id": int(university_id),
            "application_year": int(application_year),
            "source_revision_id": str(source_revision_id or ""),
            "normalized_class_name": normalized_class_name,
            "catalog_version": (
                catalog.catalog_version if catalog is not None else ""
            ),
            "catalog_content_sha256": (
                catalog.content_sha256 if catalog is not None else ""
            ),
            "member_major_names": list(member_major_names),
            "evidence_summary": str(evidence_summary or ""),
            "plan_rows": relevant_plans,
        }
    )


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


def _complete_catalog_class(
    catalog: NationalCatalog,
    class_definition: NationalCatalogClass,
) -> bool:
    if catalog.coverage_status != "COMPLETE":
        return False
    if not str(class_definition.class_code or "").strip():
        return False
    if not canonical_major_name(class_definition.class_name):
        return False
    if not class_definition.members:
        return False
    return all(
        _NATIONAL_MAJOR_CODE.fullmatch(str(member.major_code or ""))
        and str(member.major_code).startswith(class_definition.class_code)
        and bool(canonical_major_name(member.major_name))
        and str(member.major_type or "").strip() in MAJOR_TYPES
        for member in class_definition.members
    )


def _catalog_member_identity(
    member: NationalCatalogMajor,
) -> dict[str, str]:
    name = canonical_major_name(member.major_name)
    return {
        "national_major_code": str(member.major_code).strip(),
        "national_major_name": name,
        "school_major_name": name,
        "base_major_name": base_major_name(name),
    }


def resolve_school_major_class_definitions(
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    class_names: Sequence[Any],
    catalog: NationalCatalog | None,
    school_major_rows: Sequence[Mapping[str, Any]],
    plan_rows: Sequence[Mapping[str, Any]] = (),
    confirmed_definitions: Mapping[
        str,
        ConfirmedClassDefinition,
    ] | None = None,
    confirmed_not_offered: Mapping[str, ConfirmedNotOffered] | None = None,
    resolution_scope_key: str = "",
) -> dict[str, MajorClassResolution]:
    """Resolve school-year definitions through the confirmed public seam."""
    result: dict[str, MajorClassResolution] = {}
    remaining_names: list[str] = []
    definitions = confirmed_definitions or {}
    not_offered = confirmed_not_offered or {}
    catalog_classes = (
        {
            str(item.class_code): str(item.class_name)
            for item in catalog.classes
        }
        if catalog is not None
        else {}
    )
    complete_classes_by_name: dict[str, list[NationalCatalogClass]] = {}
    if catalog is not None:
        for class_definition in catalog.classes:
            if not _complete_catalog_class(catalog, class_definition):
                continue
            normalized_name = canonical_major_name(
                class_definition.class_name
            )
            complete_classes_by_name.setdefault(
                normalized_name,
                [],
            ).append(class_definition)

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
                resolution_scope_key=resolution_scope_key,
                member_majors=[],
                definition_key=school_definition_key(
                    university_id=university_id,
                    application_year=application_year,
                    normalized_class_name=normalized,
                ),
                definition_scope={},
                source_type=CONFIRMED_NOT_OFFERED,
                source_version=str(source_revision_id or ""),
                input_sha256=_definition_input_sha256(
                    university_id=university_id,
                    application_year=application_year,
                    source_revision_id=source_revision_id,
                    normalized_class_name=normalized,
                    catalog=catalog,
                    plan_rows=plan_rows,
                    evidence_summary=(
                        not_offered_definition.evidence_summary
                    ),
                ),
            )
            continue
        confirmed = definitions.get(normalized)
        if confirmed is not None:
            confirmed_names = _member_names(
                [
                    {"major_name": name}
                    for name in confirmed.member_major_names
                ]
            )
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=AUTO_VERIFIED,
                standard_class_code="",
                standard_class_name="",
                member_major_names=confirmed_names,
                evidence_summary=confirmed.evidence_summary,
                resolution_scope_key=resolution_scope_key,
                member_majors=_member_identities_from_names(
                    confirmed_names,
                    school_major_rows,
                ),
                definition_key=school_definition_key(
                    university_id=university_id,
                    application_year=application_year,
                    normalized_class_name=normalized,
                ),
                definition_scope={},
                source_type="SCHOOL_MATERIAL",
                source_version=str(source_revision_id or ""),
                input_sha256=_definition_input_sha256(
                    university_id=university_id,
                    application_year=application_year,
                    source_revision_id=source_revision_id,
                    normalized_class_name=normalized,
                    catalog=catalog,
                    plan_rows=plan_rows,
                    member_major_names=confirmed_names,
                    evidence_summary=confirmed.evidence_summary,
                ),
            )
            continue
        exact_definitions = complete_classes_by_name.get(normalized, [])
        if len(exact_definitions) != 1:
            remaining_names.append(normalized)
            continue
        class_definition = exact_definitions[0]
        member_majors = [
            _catalog_member_identity(member)
            for member in class_definition.members
        ]
        member_names = [
            item["national_major_name"] for item in member_majors
        ]
        evidence = [
            {
                "kind": "NATIONAL_CATALOG_CLASS",
                "catalog_version": catalog.catalog_version,
                "catalog_source_uri": catalog.source_uri,
                "catalog_content_sha256": catalog.content_sha256,
                "coverage_status": catalog.coverage_status,
                "class_code": class_definition.class_code,
                "class_name": class_definition.class_name,
                "member_count": len(member_majors),
                "members": [
                    {
                        "major_code": member.major_code,
                        "major_name": canonical_major_name(
                            member.major_name
                        ),
                        "major_type": member.major_type,
                        "member_order": member.member_order,
                    }
                    for member in class_definition.members
                ],
            }
        ]
        result[normalized] = MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized,
            status=AUTO_VERIFIED,
            standard_class_code=str(class_definition.class_code),
            standard_class_name=str(class_definition.class_name),
            member_major_names=member_names,
            evidence_summary=(
                "完整国家本科专业目录"
                f" {catalog.catalog_version} 标准专业类"
                f" {class_definition.class_code}"
                f" {class_definition.class_name}，包含"
                f" {len(member_majors)} 个标准成员专业"
            ),
            resolution_scope_key=resolution_scope_key,
            catalog_version=catalog.catalog_version,
            catalog_source_uri=catalog.source_uri,
            catalog_content_sha256=catalog.content_sha256,
            catalog_coverage_status=catalog.coverage_status,
            member_majors=member_majors,
            definition_key=school_definition_key(
                university_id=university_id,
                application_year=application_year,
                normalized_class_name=normalized,
            ),
            definition_scope={},
            source_type=SOURCE_NATIONAL_CATALOG,
            source_version=catalog.catalog_version,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized,
                catalog=catalog,
                plan_rows=plan_rows,
                member_major_names=member_names,
                evidence_summary=(
                    f"国家目录 {catalog.catalog_version}"
                    f" {class_definition.class_code}"
                ),
            ),
            evidence=evidence,
        )

    fallback = resolve_major_classes(
        class_names=remaining_names,
        school_major_rows=school_major_rows,
        catalog_classes=catalog_classes,
        confirmed_definitions=confirmed_definitions,
        confirmed_not_offered=confirmed_not_offered,
        resolution_scope_key=resolution_scope_key,
    )
    for normalized, item in fallback.items():
        source_type = "NONE"
        source_version = ""
        if item.status == AUTO_VERIFIED:
            source_type = (
                "SCHOOL_PLAN_MAJOR_CODE"
                if item.standard_class_code
                else "SCHOOL_MATERIAL"
            )
            source_version = (
                catalog.catalog_version
                if catalog is not None and item.standard_class_code
                else str(source_revision_id or "")
            )
        elif item.status == PROPOSED:
            source_type = "SCHOOL_PLAN_MAJOR_CODE_PROPOSAL"
        elif item.status == CONFIRMED_NOT_OFFERED:
            source_type = "MANUAL_CONFIRMATION"
        result[normalized] = MajorClassResolution(
            **{
                **item.__dict__,
                "catalog_version": (
                    catalog.catalog_version
                    if catalog is not None
                    and item.standard_class_code
                    and item.status in {AUTO_VERIFIED, PROPOSED}
                    else ""
                ),
                "catalog_source_uri": (
                    catalog.source_uri
                    if catalog is not None
                    and item.standard_class_code
                    and item.status in {AUTO_VERIFIED, PROPOSED}
                    else ""
                ),
                "catalog_content_sha256": (
                    catalog.content_sha256
                    if catalog is not None
                    and item.standard_class_code
                    and item.status in {AUTO_VERIFIED, PROPOSED}
                    else ""
                ),
                "catalog_coverage_status": (
                    catalog.coverage_status
                    if catalog is not None
                    and item.standard_class_code
                    and item.status in {AUTO_VERIFIED, PROPOSED}
                    else ""
                ),
                "member_majors": _member_identities_from_names(
                    item.member_major_names,
                    school_major_rows,
                ),
                "definition_key": school_definition_key(
                    university_id=university_id,
                    application_year=application_year,
                    normalized_class_name=normalized,
                ),
                "definition_scope": {},
                "source_type": source_type,
                "source_version": source_version,
                "input_sha256": _definition_input_sha256(
                    university_id=university_id,
                    application_year=application_year,
                    source_revision_id=source_revision_id,
                    normalized_class_name=normalized,
                    catalog=catalog,
                    plan_rows=plan_rows,
                    member_major_names=item.member_major_names,
                    evidence_summary=item.evidence_summary,
                ),
            }
        )
    return result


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
            exact_members = _member_names(rows_by_code[exact_code])
            if not exact_members:
                result[normalized] = MajorClassResolution(
                    source_class_name=source_name,
                    normalized_class_name=normalized,
                    status=UNRESOLVED,
                    standard_class_code=exact_code,
                    standard_class_name=str(catalog_classes[exact_code]),
                    member_major_names=[],
                    evidence_summary=(
                        f"国家专业类 {exact_code}"
                        f"{catalog_classes[exact_code]}缺少完整成员专业"
                    ),
                )
                continue
            result[normalized] = MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized,
                status=AUTO_VERIFIED,
                standard_class_code=exact_code,
                standard_class_name=str(catalog_classes[exact_code]),
                member_major_names=exact_members,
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
