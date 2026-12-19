"""Resolve source major classes into school-offered major names."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from charter_major_names import canonical_major_name
from enrollment_plan_support import resolved_plan_program_type


AUTO_VERIFIED = "AUTO_VERIFIED"
PROPOSED = "PROPOSED"
UNRESOLVED = "UNRESOLVED"
CONFIRMED_NOT_OFFERED = "CONFIRMED_NOT_OFFERED"
DEFERRED = "DEFERRED"
STALE = "STALE"

_NATIONAL_MAJOR_CODE = re.compile(r"^\d{6,7}[A-Z]{0,2}$")
_TRAILING_PROGRAM_TYPE = re.compile(r"[（(][^（）()]*[）)]$")
_COMPLETE_MEMBER_NOTE_PREFIX = re.compile(
    r"(?:还包括|还包含|包含专业|包括专业|含专业|"
    r"包含|包括|含)\s*[：:]"
)
_NON_MEMBER_NOTE_MARKERS = (
    "校区",
    "校本部",
    "办学地点",
    "就读地点",
    "上课地点",
    "学费",
    "住宿",
    "外语",
    "语种",
    "学制",
    "元/年",
    "每年",
    "收费",
    "可参加",
    "选拔",
    "分流",
    "双学位",
    "另一校区",
)
_LOCAL_NOTE_MARKERS = (
    "双学位项目",
    "可参加",
    "选拔",
    "分流",
    "另一校区",
    "校本部",
)

SOURCE_NATIONAL_CATALOG = "NATIONAL_CATALOG"
SOURCE_PLAN_MEMBER_NOTE = "PLAN_MEMBER_NOTE"
SOURCE_PLAN_MEMBER_NOTE_CANDIDATE = "PLAN_MEMBER_NOTE_CANDIDATE"
SOURCE_PLAN_MEMBER_NOTE_CONFLICT = "PLAN_MEMBER_NOTE_CONFLICT"
SOURCE_PLAN_MEMBER_NOTE_AMBIGUOUS = "PLAN_MEMBER_NOTE_AMBIGUOUS"
SOURCE_STRUCTURED_MEMBER_TABLE = "STRUCTURED_MEMBER_TABLE"
SOURCE_LOCAL_NOTE_ONLY = "LOCAL_NOTE_ONLY"
SOURCE_SCHOOL_DIRECTORY = "SCHOOL_DIRECTORY"
SOURCE_SCHOOL_DIRECTORY_CANDIDATE = "SCHOOL_DIRECTORY_CANDIDATE"
SOURCE_SCHOOL_DIRECTORY_CONFLICT = "SCHOOL_DIRECTORY_CONFLICT"
SOURCE_SCHOOL_DIRECTORY_INCOMPLETE = "SCHOOL_DIRECTORY_INCOMPLETE"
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
class PlanMemberNote:
    source_text: str
    source_sha256: str
    members: tuple[tuple[str, str], ...]
    complete: bool
    source_row: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class NationalMajorMatch:
    status: str
    match_kind: str
    school_major_name: str
    base_major_name: str
    national_major_code: str = ""
    national_major_name: str = ""
    candidates: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ConfirmedClassDefinition:
    member_major_names: Sequence[str]
    evidence_summary: str


@dataclass(frozen=True)
class ConfirmedNotOffered:
    evidence_summary: str
    scope_key: str


@dataclass(frozen=True)
class SchoolDirectoryMember:
    national_major_code: str
    school_major_name: str
    base_major_name: str = ""


@dataclass(frozen=True)
class SchoolDirectoryCandidate:
    snapshot_id: str
    run_id: str
    source_url: str
    source_version: str
    content_sha256: str
    parser_version: str
    extraction_method: str
    class_name: str
    normalized_class_name: str
    complete: bool
    members: Sequence[SchoolDirectoryMember]
    evidence: Sequence[Mapping[str, Any]] = ()
    issues: Sequence[Mapping[str, Any]] = ()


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
    dependency_sha256: str = ""
    upstream_dependency_sha256: str = ""
    dependency_legacy_backfill: bool = False
    source_snapshot_id: str = ""
    source_extraction_run_id: str = ""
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
    while True:
        stripped = _TRAILING_PROGRAM_TYPE.sub("", canonical).strip()
        if stripped == canonical:
            return stripped
        canonical = stripped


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
    source_evidence_sha256: str = "",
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
            "source_evidence_sha256": str(
                source_evidence_sha256 or ""
            ),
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


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def plan_row_definition_scope(
    row: Mapping[str, Any],
) -> dict[str, str]:
    note = str(row.get("major_note") or "").strip()
    return {
        "province": str(row.get("province") or "").strip(),
        "category": str(row.get("category") or "").strip(),
        "batch": str(row.get("batch") or "").strip(),
        "major_group": str(row.get("major_group") or "").strip(),
        "plan_program_type": resolved_plan_program_type(row),
        "member_note_sha256": _sha256_text(note) if note else "",
    }


def definition_scope_matches_row(
    scope: Mapping[str, Any] | None,
    row: Mapping[str, Any],
    *,
    include_note_hash: bool = True,
) -> bool:
    expected = dict(scope or {})
    if not expected:
        return False
    actual = plan_row_definition_scope(row)
    for key, value in expected.items():
        if key not in actual:
            return False
        if key == "member_note_sha256" and not include_note_hash:
            continue
        if str(value or "").strip() != actual[key]:
            return False
    return True


def _member_note_segment_end(text: str, start: int) -> int:
    depth = 0
    for index in range(start, len(text)):
        character = text[index]
        if character in "（(":
            depth += 1
            continue
        if character in "）)":
            if depth == 0:
                return index
            depth -= 1
            continue
        if depth == 0 and character in "；;。\n":
            return index
    return len(text)


def _split_member_note_items(value: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    depth = 0
    for character in value:
        if character in "（(":
            depth += 1
        elif character in "）)" and depth > 0:
            depth -= 1
        if depth == 0 and character in "、，,；;\n":
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
            continue
        current.append(character)
    item = "".join(current).strip()
    if item:
        items.append(item)
    return items


def _strip_non_member_parentheticals(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        content = match.group(1)
        segments = re.split(r"[；;，,]", content)
        kept = [
            segment.strip()
            for segment in segments
            if segment.strip()
            and not any(
                marker in segment
                for marker in _NON_MEMBER_NOTE_MARKERS
            )
        ]
        if not kept:
            return ""
        return "（" + "，".join(kept) + "）"

    return re.sub(r"[（(]([^（）()]*)[）)]", replace, value)


def _parse_note_member(
    raw_item: str,
) -> tuple[tuple[str, str] | None, bool]:
    cleaned = _strip_non_member_parentheticals(raw_item.strip())
    cleaned = re.sub(
        r"^(?:[0-9]+[.、]|[（(][0-9一二三四五六七八九十]+[）)])\s*",
        "",
        cleaned,
    )
    incomplete = "等" in cleaned
    if incomplete:
        cleaned = cleaned.split("等", 1)[0]
    cleaned = cleaned.strip("。；;，,：: ")
    if not cleaned or any(
        marker in cleaned for marker in _NON_MEMBER_NOTE_MARKERS
    ):
        return None, incomplete
    national_code = ""
    code_match = re.match(
        r"^(?P<code>\d{6,7}[A-Z]{0,2})[\s:：\-—·]*(?P<name>.+)$",
        cleaned,
    )
    if code_match:
        national_code = code_match.group("code")
        cleaned = code_match.group("name")
    major_name = canonical_major_name(cleaned)
    if not major_name:
        return None, incomplete
    return (national_code, major_name), incomplete


def _parse_member_notes(
    note: str,
    source_row: Mapping[str, Any],
) -> list[PlanMemberNote]:
    raw = str(note or "")
    if not raw:
        return []
    result: list[PlanMemberNote] = []
    for match in _COMPLETE_MEMBER_NOTE_PREFIX.finditer(raw):
        capture_start = match.end()
        capture_end = _member_note_segment_end(raw, capture_start)
        raw_items = raw[capture_start:capture_end].strip()
        if not raw_items:
            continue
        members: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        incomplete = False
        for raw_item in _split_member_note_items(raw_items):
            member, item_incomplete = _parse_note_member(raw_item)
            incomplete = incomplete or item_incomplete
            if member is None or member in seen:
                continue
            seen.add(member)
            members.append(member)
        if not members:
            continue
        source_text = raw[match.start():capture_end].strip()
        result.append(
            PlanMemberNote(
                source_text=source_text,
                source_sha256=_sha256_text(source_text),
                members=tuple(members),
                complete=not incomplete,
                source_row=dict(source_row),
            )
        )
    return result


def _plan_member_notes_for_class(
    *,
    normalized_class_name: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> tuple[list[PlanMemberNote], list[Mapping[str, Any]]]:
    notes: list[PlanMemberNote] = []
    local_rows: list[Mapping[str, Any]] = []
    for row in plan_rows:
        if (
            canonical_major_name(row.get("major_name") or "")
            != normalized_class_name
        ):
            continue
        note = str(row.get("major_note") or "").strip()
        if not note:
            continue
        parsed = _parse_member_notes(note, row)
        notes.extend(parsed)
        if any(marker in note for marker in _LOCAL_NOTE_MARKERS):
            local_rows.append(row)
    return notes, local_rows


def major_class_needs_resolution(
    *,
    class_name: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> bool:
    normalized = canonical_major_name(class_name)
    if not normalized:
        return False
    matching_rows = [
        row
        for row in plan_rows
        if canonical_major_name(row.get("major_name") or "")
        == normalized
    ]
    if not matching_rows:
        return True
    for row in matching_rows:
        note = str(row.get("major_note") or "").strip()
        if not note:
            continue
        if _COMPLETE_MEMBER_NOTE_PREFIX.search(note):
            return True
        if any(marker in note for marker in _LOCAL_NOTE_MARKERS):
            return True
    return False


def _catalog_member_index(
    catalog: NationalCatalog | None,
) -> tuple[
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, str]]],
]:
    by_code: dict[str, list[tuple[str, str]]] = {}
    by_full_name: dict[str, list[tuple[str, str]]] = {}
    by_base_name: dict[str, list[tuple[str, str]]] = {}
    if catalog is None:
        return by_code, by_full_name, by_base_name
    for class_definition in catalog.classes:
        for member in class_definition.members:
            code = str(member.major_code or "").strip()
            name = canonical_major_name(member.major_name)
            if not code or not name:
                continue
            candidate = (code, name)
            by_code.setdefault(code, []).append(candidate)
            by_full_name.setdefault(name, []).append(candidate)
            by_base_name.setdefault(
                base_major_name(name),
                [],
            ).append(candidate)
    return by_code, by_full_name, by_base_name


def _match_national_major(
    *,
    school_major_name: str,
    national_major_code: str,
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
) -> NationalMajorMatch:
    by_code, by_full_name, by_base_name = catalog_index
    school_name = canonical_major_name(school_major_name)
    school_base_name = base_major_name(school_name)
    code = str(national_major_code or "").strip()
    if _NATIONAL_MAJOR_CODE.fullmatch(code):
        candidates = tuple(by_code.get(code, []))
        if candidates:
            matched_code, matched_name = candidates[0]
            return NationalMajorMatch(
                status="MATCHED",
                match_kind="NATIONAL_CODE",
                school_major_name=school_name,
                base_major_name=school_base_name,
                national_major_code=matched_code,
                national_major_name=matched_name,
                candidates=candidates,
            )
        if catalog is None:
            return NationalMajorMatch(
                status="MATCHED",
                match_kind="NATIONAL_CODE",
                school_major_name=school_name,
                base_major_name=school_base_name,
                national_major_code=code,
            )
        return NationalMajorMatch(
            status="UNMATCHED",
            match_kind="NATIONAL_CODE",
            school_major_name=school_name,
            base_major_name=school_base_name,
            national_major_code=code,
        )
    full_candidates = tuple(by_full_name.get(school_name, []))
    if len(full_candidates) == 1:
        matched_code, matched_name = full_candidates[0]
        return NationalMajorMatch(
            status="MATCHED",
            match_kind="FULL_NAME",
            school_major_name=school_name,
            base_major_name=school_base_name,
            national_major_code=matched_code,
            national_major_name=matched_name,
            candidates=full_candidates,
        )
    if len(full_candidates) > 1:
        return NationalMajorMatch(
            status="AMBIGUOUS",
            match_kind="FULL_NAME",
            school_major_name=school_name,
            base_major_name=school_base_name,
            candidates=full_candidates,
        )
    base_candidates = tuple(
        by_base_name.get(school_base_name, [])
    )
    if len(base_candidates) == 1:
        matched_code, matched_name = base_candidates[0]
        return NationalMajorMatch(
            status="MATCHED",
            match_kind="BASE_NAME",
            school_major_name=school_name,
            base_major_name=school_base_name,
            national_major_code=matched_code,
            national_major_name=matched_name,
            candidates=base_candidates,
        )
    if len(base_candidates) > 1:
        return NationalMajorMatch(
            status="AMBIGUOUS",
            match_kind="BASE_NAME",
            school_major_name=school_name,
            base_major_name=school_base_name,
            candidates=base_candidates,
        )
    return NationalMajorMatch(
        status="UNMATCHED",
        match_kind="",
        school_major_name=school_name,
        base_major_name=school_base_name,
    )


def _member_identity_from_match(
    match: NationalMajorMatch,
) -> dict[str, str]:
    return {
        "national_major_code": match.national_major_code,
        "national_major_name": match.national_major_name,
        "school_major_name": match.school_major_name,
        "base_major_name": match.base_major_name,
    }


def _member_match_evidence(
    match: NationalMajorMatch,
) -> dict[str, Any]:
    return {
        "school_major_name": match.school_major_name,
        "base_major_name": match.base_major_name,
        "national_major_code": match.national_major_code,
        "national_major_name": match.national_major_name,
        "status": match.status,
        "match_kind": match.match_kind,
        "candidate_codes": [
            code for code, _ in match.candidates
        ],
        "candidates": [
            {"major_code": code, "major_name": name}
            for code, name in match.candidates
        ],
    }


def _school_directory_signature(
    candidate: SchoolDirectoryCandidate,
) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                name
                for member in candidate.members
                if (
                    name := canonical_major_name(
                        member.school_major_name
                    )
                )
            }
        )
    )


def _school_directory_candidate_order(
    candidate: SchoolDirectoryCandidate,
) -> tuple[Any, ...]:
    return (
        0
        if candidate.extraction_method == "DETERMINISTIC_TABLE"
        else 1,
        str(candidate.snapshot_id or ""),
        str(candidate.run_id or ""),
        _school_directory_signature(candidate),
    )


def _school_directory_evidence_entry(
    candidate: SchoolDirectoryCandidate,
) -> dict[str, Any]:
    return {
        "kind": "SCHOOL_OFFICIAL_DIRECTORY",
        "snapshot_id": str(candidate.snapshot_id or ""),
        "run_id": str(candidate.run_id or ""),
        "source_url": str(candidate.source_url or ""),
        "source_version": str(candidate.source_version or ""),
        "content_sha256": str(candidate.content_sha256 or ""),
        "parser_version": str(candidate.parser_version or ""),
        "extraction_method": str(
            candidate.extraction_method or ""
        ),
        "class_name": str(candidate.class_name or ""),
        "complete": bool(candidate.complete),
        "members": [
            {
                "national_major_code": str(
                    member.national_major_code or ""
                ),
                "school_major_name": canonical_major_name(
                    member.school_major_name
                ),
                "base_major_name": base_major_name(
                    member.base_major_name
                    or member.school_major_name
                ),
            }
            for member in candidate.members
        ],
        "evidence": [
            dict(item)
            for item in candidate.evidence
            if isinstance(item, Mapping)
        ],
        "issues": [
            dict(item)
            for item in candidate.issues
            if isinstance(item, Mapping)
        ],
    }


def _school_directory_member_identities(
    candidate: SchoolDirectoryCandidate,
    *,
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for member in candidate.members:
        name = canonical_major_name(member.school_major_name)
        if not name or name in seen:
            continue
        seen.add(name)
        code = str(member.national_major_code or "").strip()
        if not _NATIONAL_MAJOR_CODE.fullmatch(code):
            code = ""
        match = _match_national_major(
            school_major_name=name,
            national_major_code=code,
            catalog=catalog,
            catalog_index=catalog_index,
        )
        national_code = (
            match.national_major_code
            if match.status == "MATCHED"
            and match.national_major_code
            else code
        )
        national_name = (
            match.national_major_name
            if match.status == "MATCHED"
            and match.national_major_name
            else name
        )
        result.append(
            {
                "national_major_code": national_code,
                "national_major_name": national_name,
                "school_major_name": name,
                "base_major_name": base_major_name(
                    member.base_major_name or name
                ),
            }
        )
    return result


def _resolve_school_directory_definition(
    *,
    source_name: str,
    normalized_class_name: str,
    candidates: Sequence[SchoolDirectoryCandidate],
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
    exact_class: NationalCatalogClass | None,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> MajorClassResolution:
    ordered = sorted(
        candidates,
        key=_school_directory_candidate_order,
    )
    evidence = [
        _school_directory_evidence_entry(candidate)
        for candidate in ordered
    ]
    evidence_sha256 = _sha256_json(evidence)
    primary = ordered[0]
    primary_snapshot_id = str(primary.snapshot_id or "")
    primary_run_id = str(primary.run_id or "")
    standard_code = (
        exact_class.class_code if exact_class else ""
    )
    standard_name = (
        exact_class.class_name if exact_class else ""
    )
    source_version = (
        str(primary.source_version or "").strip()
        or str(primary.content_sha256 or "").strip()
    )
    definition_key = school_definition_key(
        university_id=university_id,
        application_year=application_year,
        normalized_class_name=normalized_class_name,
    )
    complete_candidates = [
        candidate
        for candidate in ordered
        if candidate.complete
        and _school_directory_signature(candidate)
    ]
    complete_signatures = {
        _school_directory_signature(candidate)
        for candidate in complete_candidates
    }
    invalid_complete = any(
        candidate.complete
        and not _school_directory_signature(candidate)
        for candidate in ordered
    )
    conflict = (
        invalid_complete or len(complete_signatures) > 1
    )

    if len(complete_signatures) == 1 and not invalid_complete:
        chosen_signature = next(iter(complete_signatures))
        chosen_names = set(chosen_signature)
        for candidate in ordered:
            candidate_names = set(
                _school_directory_signature(candidate)
            )
            if (
                candidate_names
                and not candidate_names.issubset(chosen_names)
            ):
                conflict = True
                break

    if conflict:
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=standard_code,
            standard_class_name=standard_name,
            member_major_names=[],
            evidence_summary=(
                "学校官方招生目录对"
                f"“{normalized_class_name}”给出了冲突或"
                "不完整的成员集合，不能自动选择"
            ),
            definition_key=definition_key,
            definition_scope={},
            source_type=SOURCE_SCHOOL_DIRECTORY_CONFLICT,
            source_version=source_version,
            source_snapshot_id=primary_snapshot_id,
            source_extraction_run_id=primary_run_id,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary=(
                    "学校官方招生目录成员冲突"
                ),
                source_evidence_sha256=evidence_sha256,
            ),
            evidence=evidence,
        )

    if len(complete_signatures) == 1:
        selected = sorted(
            complete_candidates,
            key=_school_directory_candidate_order,
        )[0]
        members = _school_directory_member_identities(
            selected,
            catalog=catalog,
            catalog_index=catalog_index,
        )
        member_names = [
            item["school_major_name"] for item in members
        ]
        evidence_summary = (
            "学校官方招生目录"
            f"“{selected.source_url or '来源快照'}”"
            f"明确列出“{normalized_class_name}”的"
            f" {len(members)} 个成员专业"
        )
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=AUTO_VERIFIED,
            standard_class_code=standard_code,
            standard_class_name=standard_name,
            member_major_names=member_names,
            evidence_summary=evidence_summary,
            member_majors=members,
            definition_key=definition_key,
            definition_scope={},
            source_type=SOURCE_SCHOOL_DIRECTORY,
            source_version=source_version,
            source_snapshot_id=str(selected.snapshot_id or ""),
            source_extraction_run_id=str(selected.run_id or ""),
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                member_major_names=member_names,
                evidence_summary=evidence_summary,
                source_evidence_sha256=evidence_sha256,
            ),
            evidence=evidence,
        )

    partial_candidates = [
        candidate
        for candidate in ordered
        if _school_directory_signature(candidate)
    ]
    partial_signatures = {
        _school_directory_signature(candidate)
        for candidate in partial_candidates
    }
    if len(partial_signatures) > 1:
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=standard_code,
            standard_class_name=standard_name,
            member_major_names=[],
            evidence_summary=(
                "学校官方招生目录仅提供多个不同的不完整"
                f"“{normalized_class_name}”候选，无法形成唯一定义"
            ),
            definition_key=definition_key,
            definition_scope={},
            source_type=SOURCE_SCHOOL_DIRECTORY_CONFLICT,
            source_version=source_version,
            source_snapshot_id=primary_snapshot_id,
            source_extraction_run_id=primary_run_id,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary="多个不完整官方目录候选",
                source_evidence_sha256=evidence_sha256,
            ),
            evidence=evidence,
        )

    if not partial_candidates:
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=standard_code,
            standard_class_name=standard_name,
            member_major_names=[],
            evidence_summary=(
                "学校官方招生目录提到"
                f"“{normalized_class_name}”，但未给出可核验的成员专业"
            ),
            definition_key=definition_key,
            definition_scope={},
            source_type=SOURCE_SCHOOL_DIRECTORY_INCOMPLETE,
            source_version=source_version,
            source_snapshot_id=primary_snapshot_id,
            source_extraction_run_id=primary_run_id,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary="官方目录缺少成员专业",
                source_evidence_sha256=evidence_sha256,
            ),
            evidence=evidence,
        )

    selected = sorted(
        partial_candidates,
        key=_school_directory_candidate_order,
    )[0]
    members = _school_directory_member_identities(
        selected,
        catalog=catalog,
        catalog_index=catalog_index,
    )
    member_names = [
        item["school_major_name"] for item in members
    ]
    evidence_summary = (
        "学校官方招生目录仅给出"
        f"“{normalized_class_name}”的不完整成员候选，需人工核对"
    )
    return MajorClassResolution(
        source_class_name=source_name,
        normalized_class_name=normalized_class_name,
        status=PROPOSED,
        standard_class_code=standard_code,
        standard_class_name=standard_name,
        member_major_names=member_names,
        evidence_summary=evidence_summary,
        member_majors=members,
        definition_key=definition_key,
        definition_scope={},
        source_type=SOURCE_SCHOOL_DIRECTORY_CANDIDATE,
        source_version=source_version,
        source_snapshot_id=str(selected.snapshot_id or ""),
        source_extraction_run_id=str(selected.run_id or ""),
        input_sha256=_definition_input_sha256(
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            normalized_class_name=normalized_class_name,
            catalog=catalog,
            plan_rows=plan_rows,
            member_major_names=member_names,
            evidence_summary=evidence_summary,
            source_evidence_sha256=evidence_sha256,
        ),
        evidence=evidence,
    )


def _exact_catalog_class(
    catalog: NationalCatalog | None,
    normalized_class_name: str,
) -> NationalCatalogClass | None:
    if catalog is None:
        return None
    matches = [
        item
        for item in catalog.classes
        if canonical_major_name(item.class_name)
        == normalized_class_name
    ]
    return matches[0] if len(matches) == 1 else None


def _structured_table_rows(
    *,
    class_definition: NationalCatalogClass | None,
    school_major_rows: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    if class_definition is None:
        return []
    class_code = str(class_definition.class_code or "").strip()
    return [
        row
        for row in school_major_rows
        if (
            _NATIONAL_MAJOR_CODE.fullmatch(
                str(row.get("major_code") or "").strip()
            )
            and str(row.get("major_code") or "").strip().startswith(
                class_code
            )
        )
    ]


def _plan_row_evidence(row: Mapping[str, Any]) -> dict[str, str]:
    return {
        "province": str(row.get("province") or ""),
        "category": str(row.get("category") or ""),
        "batch": str(row.get("batch") or ""),
        "major_group": str(row.get("major_group") or ""),
        "major_code": str(row.get("major_code") or ""),
        "major_name": str(row.get("major_name") or ""),
        "major_note": str(row.get("major_note") or ""),
    }


def _note_source_version(
    notes: Sequence[PlanMemberNote],
) -> str:
    return _sha256_json(
        sorted(
            [
                {
                    "source_text": note.source_text,
                    "source_sha256": note.source_sha256,
                }
                for note in notes
            ],
            key=lambda item: (
                item["source_sha256"],
                item["source_text"],
            ),
        )
    )


def _note_evidence_entry(
    *,
    note: PlanMemberNote,
    matches: Sequence[NationalMajorMatch],
    catalog: NationalCatalog | None,
) -> dict[str, Any]:
    return {
        "kind": (
            "COMPLETE_MEMBER_NOTE"
            if note.complete
            else "PARTIAL_MEMBER_NOTE"
        ),
        "source_text": note.source_text,
        "source_sha256": note.source_sha256,
        "member_names": [
            match.school_major_name for match in matches
        ],
        "member_mappings": [
            _member_match_evidence(match) for match in matches
        ],
        "plan_row": _plan_row_evidence(note.source_row),
        "catalog_version_used": (
            catalog.catalog_version if catalog is not None else ""
        ),
    }


def _resolve_member_note(
    *,
    source_name: str,
    normalized_class_name: str,
    notes: Sequence[PlanMemberNote],
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
    exact_class: NationalCatalogClass | None,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    plan_rows: Sequence[Mapping[str, Any]],
    definition_scope: Mapping[str, Any] | None = None,
    definition_key: str = "",
) -> MajorClassResolution | None:
    scope_payload = dict(definition_scope or {})
    resolved_definition_key = (
        str(definition_key or "").strip()
        or school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=normalized_class_name,
            definition_scope=scope_payload,
        )
    )
    complete_notes = [note for note in notes if note.complete]
    complete_signatures = {
        tuple(sorted(note.members)) for note in complete_notes
    }
    if len(complete_signatures) > 1:
        evidence = []
        for note in complete_notes:
            matches = [
                _match_national_major(
                    school_major_name=name,
                    national_major_code=code,
                    catalog=catalog,
                    catalog_index=catalog_index,
                )
                for code, name in note.members
            ]
            evidence.append(
                _note_evidence_entry(
                    note=note,
                    matches=matches,
                    catalog=catalog,
                )
            )
        source_version = _note_source_version(complete_notes)
        source_texts = list(
            dict.fromkeys(
                note.source_text for note in complete_notes
            )
        )
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=(
                exact_class.class_code if exact_class else ""
            ),
            standard_class_name=(
                exact_class.class_name if exact_class else ""
            ),
            member_major_names=[],
            evidence_summary=(
                "招生计划存在多个不同完整成员备注“"
                + "；".join(source_texts)
                + "”，不能在规则解析阶段自动选择"
            ),
            member_majors=[],
            definition_key=resolved_definition_key,
            definition_scope=scope_payload,
            source_type=SOURCE_PLAN_MEMBER_NOTE_CONFLICT,
            source_version=source_version,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary=(
                    "多个不同完整成员备注"
                ),
            ),
            evidence=evidence,
        )

    selected_notes = (
        complete_notes
        if complete_notes
        else list(notes)
    )
    if not selected_notes:
        return None
    signatures = {
        tuple(sorted(note.members)) for note in selected_notes
    }
    if not complete_notes and len(signatures) > 1:
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=(
                exact_class.class_code if exact_class else ""
            ),
            standard_class_name=(
                exact_class.class_name if exact_class else ""
            ),
            member_major_names=[],
            evidence_summary=(
                "招生计划存在多个不同的不完整成员备注，"
                "无法形成唯一候选"
            ),
            definition_key=resolved_definition_key,
            definition_scope=scope_payload,
            source_type=SOURCE_PLAN_MEMBER_NOTE_CONFLICT,
            source_version=_note_source_version(selected_notes),
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary="多个不完整成员备注",
            ),
            evidence=[
                _note_evidence_entry(
                    note=note,
                    matches=[
                        _match_national_major(
                            school_major_name=name,
                            national_major_code=code,
                            catalog=catalog,
                            catalog_index=catalog_index,
                        )
                        for code, name in note.members
                    ],
                    catalog=catalog,
                )
                for note in selected_notes
            ],
        )

    reference_note = selected_notes[0]
    matches = [
        _match_national_major(
            school_major_name=name,
            national_major_code=code,
            catalog=catalog,
            catalog_index=catalog_index,
        )
        for code, name in reference_note.members
    ]
    evidence = [
        _note_evidence_entry(
            note=note,
            matches=[
                _match_national_major(
                    school_major_name=name,
                    national_major_code=code,
                    catalog=catalog,
                    catalog_index=catalog_index,
                )
                for code, name in note.members
            ],
            catalog=catalog,
        )
        for note in selected_notes
    ]
    source_version = _note_source_version(selected_notes)
    source_texts = list(
        dict.fromkeys(note.source_text for note in selected_notes)
    )
    ambiguous = [
        match for match in matches if match.status == "AMBIGUOUS"
    ]
    if ambiguous:
        return MajorClassResolution(
            source_class_name=source_name,
            normalized_class_name=normalized_class_name,
            status=UNRESOLVED,
            standard_class_code=(
                exact_class.class_code if exact_class else ""
            ),
            standard_class_name=(
                exact_class.class_name if exact_class else ""
            ),
            member_major_names=[],
            evidence_summary=(
                "完整成员备注“"
                + "；".join(source_texts)
                + "”中的专业无法唯一归类到国家目录："
                + "、".join(
                    match.school_major_name
                    for match in ambiguous
                )
            ),
            definition_key=resolved_definition_key,
            definition_scope=scope_payload,
            source_type=SOURCE_PLAN_MEMBER_NOTE_AMBIGUOUS,
            source_version=source_version,
            input_sha256=_definition_input_sha256(
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                normalized_class_name=normalized_class_name,
                catalog=catalog,
                plan_rows=plan_rows,
                evidence_summary="完整成员备注国家目录归类歧义",
            ),
            evidence=evidence,
        )

    member_majors = [
        _member_identity_from_match(match) for match in matches
    ]
    member_names = [
        match.school_major_name for match in matches
    ]
    complete = bool(complete_notes)
    evidence_summary = (
        (
            "招生计划完整成员备注“"
            + "；".join(source_texts)
            + "”"
        )
        if complete
        else (
            "招生计划成员备注不完整，仅作为候选：“"
            + "；".join(source_texts)
            + "”"
        )
    )
    return MajorClassResolution(
        source_class_name=source_name,
        normalized_class_name=normalized_class_name,
        status=AUTO_VERIFIED if complete else PROPOSED,
        standard_class_code=(
            exact_class.class_code if exact_class else ""
        ),
        standard_class_name=(
            exact_class.class_name if exact_class else ""
        ),
        member_major_names=member_names,
        evidence_summary=evidence_summary,
        member_majors=member_majors,
        definition_key=resolved_definition_key,
        definition_scope=scope_payload,
        source_type=(
            SOURCE_PLAN_MEMBER_NOTE
            if complete
            else SOURCE_PLAN_MEMBER_NOTE_CANDIDATE
        ),
        source_version=source_version,
        input_sha256=_definition_input_sha256(
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            normalized_class_name=normalized_class_name,
            catalog=catalog,
            plan_rows=plan_rows,
            member_major_names=member_names,
            evidence_summary=evidence_summary,
        ),
        evidence=evidence,
    )


def _scope_group_key(scope: Mapping[str, Any]) -> str:
    return json.dumps(
        dict(scope),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _source_row_key(row: Mapping[str, Any]) -> tuple[str, ...]:
    return (
        str(row.get("province") or "").strip(),
        str(row.get("category") or "").strip(),
        str(row.get("batch") or "").strip(),
        str(row.get("major_group") or "").strip(),
        str(row.get("major_code") or "").strip(),
        canonical_major_name(row.get("major_name") or ""),
        str(row.get("major_note") or "").strip(),
    )


def _resolve_plan_note_definitions(
    *,
    source_name: str,
    normalized_class_name: str,
    notes: Sequence[PlanMemberNote],
    local_note_rows: Sequence[Mapping[str, Any]],
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
    exact_class: NationalCatalogClass | None,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> list[MajorClassResolution]:
    by_scope: dict[
        str,
        tuple[dict[str, str], list[PlanMemberNote]],
    ] = {}
    parsed_row_keys: set[tuple[str, ...]] = set()
    for note in notes:
        scope = plan_row_definition_scope(note.source_row)
        key = _scope_group_key(scope)
        parsed_row_keys.add(_source_row_key(note.source_row))
        if key not in by_scope:
            by_scope[key] = (scope, [])
        by_scope[key][1].append(note)

    result: list[MajorClassResolution] = []
    for key in sorted(by_scope):
        scope, scoped_notes = by_scope[key]
        definition_key = school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=normalized_class_name,
            definition_scope=scope,
        )
        resolution = _resolve_member_note(
            source_name=source_name,
            normalized_class_name=normalized_class_name,
            notes=scoped_notes,
            catalog=catalog,
            catalog_index=catalog_index,
            exact_class=exact_class,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            plan_rows=plan_rows,
            definition_scope=scope,
            definition_key=definition_key,
        )
        if resolution is not None:
            result.append(resolution)

    local_by_scope: dict[
        str,
        tuple[dict[str, str], list[Mapping[str, Any]]],
    ] = {}
    for row in local_note_rows:
        if _source_row_key(row) in parsed_row_keys:
            continue
        scope = plan_row_definition_scope(row)
        key = _scope_group_key(scope)
        if key not in local_by_scope:
            local_by_scope[key] = (scope, [])
        local_by_scope[key][1].append(row)

    for key in sorted(local_by_scope):
        scope, rows = local_by_scope[key]
        evidence = [
            {
                "kind": "LOCAL_MEMBER_NOTE",
                "source_text": str(
                    row.get("major_note") or ""
                ).strip(),
                "source_sha256": _sha256_text(
                    str(row.get("major_note") or "").strip()
                ),
                "plan_row": _plan_row_evidence(row),
            }
            for row in rows
            if str(row.get("major_note") or "").strip()
        ]
        if not evidence:
            continue
        definition_key = school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=normalized_class_name,
            definition_scope=scope,
        )
        source_texts = list(
            dict.fromkeys(
                str(item["source_text"])
                for item in evidence
            )
        )
        evidence_summary = (
            "招生计划备注仅含局部说明，未形成完整成员列表：“"
            + "；".join(source_texts)
            + "”"
        )
        result.append(
            MajorClassResolution(
                source_class_name=source_name,
                normalized_class_name=normalized_class_name,
                status=UNRESOLVED,
                standard_class_code=(
                    exact_class.class_code if exact_class else ""
                ),
                standard_class_name=(
                    exact_class.class_name if exact_class else ""
                ),
                member_major_names=[],
                evidence_summary=evidence_summary,
                definition_key=definition_key,
                definition_scope=scope,
                source_type=SOURCE_LOCAL_NOTE_ONLY,
                source_version=_sha256_json(evidence),
                input_sha256=_definition_input_sha256(
                    university_id=university_id,
                    application_year=application_year,
                    source_revision_id=source_revision_id,
                    normalized_class_name=normalized_class_name,
                    catalog=catalog,
                    plan_rows=plan_rows,
                    evidence_summary=evidence_summary,
                ),
                evidence=evidence,
            )
        )
    return result


def _resolve_structured_table_definition(
    *,
    source_name: str,
    normalized_class_name: str,
    exact_class: NationalCatalogClass | None,
    catalog: NationalCatalog | None,
    catalog_index: tuple[
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
        dict[str, list[tuple[str, str]]],
    ],
    school_major_rows: Sequence[Mapping[str, Any]],
    university_id: int,
    application_year: int,
    source_revision_id: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> MajorClassResolution | None:
    table_rows = _structured_table_rows(
        class_definition=exact_class,
        school_major_rows=school_major_rows,
    )
    if not table_rows:
        return None
    unique_table_rows: list[Mapping[str, Any]] = []
    seen_table_rows: set[tuple[str, str]] = set()
    for row in table_rows:
        key = (
            str(row.get("major_code") or "").strip(),
            canonical_major_name(row.get("major_name") or ""),
        )
        if key in seen_table_rows:
            continue
        seen_table_rows.add(key)
        unique_table_rows.append(row)
    table_matches = [
        _match_national_major(
            school_major_name=str(row.get("major_name") or ""),
            national_major_code=str(row.get("major_code") or ""),
            catalog=catalog,
            catalog_index=catalog_index,
        )
        for row in unique_table_rows
    ]
    table_members = [
        _member_identity_from_match(match)
        for match in table_matches
    ]
    table_member_names = [
        match.school_major_name for match in table_matches
    ]
    table_evidence = [
        {
            "kind": "STRUCTURED_MEMBER_TABLE",
            "member_count": len(table_members),
            "member_names": table_member_names,
            "member_mappings": [
                _member_match_evidence(match)
                for match in table_matches
            ],
            "source_rows": [
                {
                    "major_code": str(row.get("major_code") or ""),
                    "major_name": str(row.get("major_name") or ""),
                    "college": str(row.get("college") or ""),
                }
                for row in unique_table_rows
            ],
            "catalog_version_used": (
                catalog.catalog_version
                if catalog is not None
                else ""
            ),
        }
    ]
    table_summary = (
        f"学校招生专业表列出{exact_class.class_name}的"
        f" {len(table_member_names)} 个成员专业"
    )
    return MajorClassResolution(
        source_class_name=source_name,
        normalized_class_name=normalized_class_name,
        status=AUTO_VERIFIED,
        standard_class_code=exact_class.class_code,
        standard_class_name=exact_class.class_name,
        member_major_names=table_member_names,
        evidence_summary=table_summary,
        member_majors=table_members,
        definition_key=school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=normalized_class_name,
        ),
        definition_scope={},
        source_type=SOURCE_STRUCTURED_MEMBER_TABLE,
        source_version=_sha256_json(table_evidence),
        input_sha256=_definition_input_sha256(
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            normalized_class_name=normalized_class_name,
            catalog=catalog,
            plan_rows=plan_rows,
            member_major_names=table_member_names,
            evidence_summary=table_summary,
        ),
        evidence=table_evidence,
    )


def _resolve_national_catalog_definition(
    *,
    source_name: str,
    normalized_class_name: str,
    catalog: NationalCatalog | None,
    complete_classes_by_name: Mapping[
        str,
        Sequence[NationalCatalogClass],
    ],
    university_id: int,
    application_year: int,
    source_revision_id: str,
    plan_rows: Sequence[Mapping[str, Any]],
) -> MajorClassResolution | None:
    exact_definitions = list(
        complete_classes_by_name.get(normalized_class_name, [])
    )
    if catalog is None or len(exact_definitions) != 1:
        return None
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
    return MajorClassResolution(
        source_class_name=source_name,
        normalized_class_name=normalized_class_name,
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
        catalog_version=catalog.catalog_version,
        catalog_source_uri=catalog.source_uri,
        catalog_content_sha256=catalog.content_sha256,
        catalog_coverage_status=catalog.coverage_status,
        member_majors=member_majors,
        definition_key=school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=normalized_class_name,
        ),
        definition_scope={},
        source_type=SOURCE_NATIONAL_CATALOG,
        source_version=catalog.catalog_version,
        input_sha256=_definition_input_sha256(
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            normalized_class_name=normalized_class_name,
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
    school_directory_candidates: Sequence[
        SchoolDirectoryCandidate
    ] = (),
) -> dict[str, list[MajorClassResolution]]:
    """Resolve school-year definitions through the confirmed public seam."""
    result: dict[str, list[MajorClassResolution]] = {}
    remaining_names: list[str] = []
    definitions = confirmed_definitions or {}
    not_offered = confirmed_not_offered or {}
    catalog_index = _catalog_member_index(catalog)
    catalog_classes = (
        {
            str(item.class_code): str(item.class_name)
            for item in catalog.classes
        }
        if catalog is not None
        else {}
    )
    complete_classes_by_name: dict[str, list[NationalCatalogClass]] = {}
    school_directory_by_class: dict[
        str,
        list[SchoolDirectoryCandidate],
    ] = {}
    for candidate in school_directory_candidates:
        normalized_candidate_class = canonical_major_name(
            candidate.normalized_class_name
            or candidate.class_name
        )
        if not normalized_candidate_class:
            continue
        school_directory_by_class.setdefault(
            normalized_candidate_class,
            [],
        ).append(candidate)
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
            result[normalized] = [
                MajorClassResolution(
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
            ]
            continue
        exact_class = _exact_catalog_class(catalog, normalized)
        plan_notes, local_note_rows = _plan_member_notes_for_class(
            normalized_class_name=normalized,
            plan_rows=plan_rows,
        )
        scoped_definitions = _resolve_plan_note_definitions(
            source_name=source_name,
            normalized_class_name=normalized,
            notes=plan_notes,
            local_note_rows=local_note_rows,
            catalog=catalog,
            catalog_index=catalog_index,
            exact_class=exact_class,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            plan_rows=plan_rows,
        )
        official_candidates = school_directory_by_class.get(
            normalized,
            [],
        )
        if official_candidates:
            official_definition = (
                _resolve_school_directory_definition(
                    source_name=source_name,
                    normalized_class_name=normalized,
                    candidates=official_candidates,
                    catalog=catalog,
                    catalog_index=catalog_index,
                    exact_class=exact_class,
                    university_id=university_id,
                    application_year=application_year,
                    source_revision_id=source_revision_id,
                    plan_rows=plan_rows,
                )
            )
            result[normalized] = list(scoped_definitions)
            result[normalized].append(official_definition)
            continue
        confirmed = definitions.get(normalized)
        if confirmed is not None:
            confirmed_names = _member_names(
                [
                    {"major_name": name}
                    for name in confirmed.member_major_names
                ]
            )
            result[normalized] = [
                MajorClassResolution(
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
            ]
            continue
        table_definition = _resolve_structured_table_definition(
            source_name=source_name,
            normalized_class_name=normalized,
            exact_class=exact_class,
            catalog=catalog,
            catalog_index=catalog_index,
            school_major_rows=school_major_rows,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            plan_rows=plan_rows,
        )
        national_definition = (
            None
            if table_definition is not None
            else _resolve_national_catalog_definition(
                source_name=source_name,
                normalized_class_name=normalized,
                catalog=catalog,
                complete_classes_by_name=complete_classes_by_name,
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                plan_rows=plan_rows,
            )
        )
        if scoped_definitions:
            fallback = table_definition or national_definition
            result[normalized] = list(scoped_definitions)
            if fallback is not None:
                result[normalized].append(fallback)
            continue
        if table_definition is not None:
            result[normalized] = [table_definition]
            continue
        if national_definition is not None:
            result[normalized] = [national_definition]
            continue
        remaining_names.append(normalized)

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
        enrichment: dict[str, Any] = {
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
        result[normalized] = [
            MajorClassResolution(
                **{**item.__dict__, **enrichment}
            )
        ]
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
