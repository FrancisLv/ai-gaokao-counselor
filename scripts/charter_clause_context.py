"""Deterministically group rule source units into complete clause contexts."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from charter_clause_context_contract import (
    CLAUSE_CONTEXT_GROUPING_VERSION,
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    CLAUSE_CONTEXT_GROUPING_VERSIONS,
)
from charter_rule_source_units import RuleSourceUnit, sha256_text


CLAUSE_CONTEXT_BASIS_CLAUSE_GROUP = "CLAUSE_GROUP"
CLAUSE_CONTEXT_BASIS_LEAD_IN_ITEMS = "LEAD_IN_ITEMS"
CLAUSE_CONTEXT_BASIS_PARENT_CHILD_ITEMS = "PARENT_CHILD_ITEMS"
CLAUSE_CONTEXT_BASIS_SECTION_GROUP = "SECTION_GROUP"
CLAUSE_CONTEXT_BASIS_SINGLETON = "SINGLETON"
CLAUSE_CONTEXT_BASIS_TABLE_ROW = "TABLE_ROW"


@dataclass(frozen=True)
class ClauseContextMember:
    unit_id: str
    start: int
    end: int
    relative_start: int
    relative_end: int
    unit_type: str
    unit_role: str
    text_sha256: str


@dataclass(frozen=True)
class ClauseContext:
    context_id: str
    grouping_version: str
    grouping_basis: str
    source_section: str
    start: int
    end: int
    text: str
    text_sha256: str
    lead_unit_id: str
    members: tuple[ClauseContextMember, ...]


@dataclass(frozen=True)
class _ClauseContextGroup:
    units: tuple[RuleSourceUnit, ...]
    basis: str


_LEAD_IN_PATTERN = re.compile(
    r"(?:如下|以下|下列)\s*[:：]?\s*$|[:：]\s*$"
)
_NUMBERED_MARKER_PATTERNS = (
    (
        "PAREN_ARABIC",
        re.compile(r"^[（(]([0-9]{1,3})[）)]"),
    ),
    (
        "PAREN_CHINESE",
        re.compile(r"^[（(]([一二三四五六七八九十百]+)[）)]"),
    ),
    (
        "ARABIC_ORDINAL",
        re.compile(r"^([0-9]{1,3})[.．、]"),
    ),
    (
        "CHINESE_ORDINAL",
        re.compile(r"^([一二三四五六七八九十百千零〇两]+)[、.．]"),
    ),
)


def build_clause_contexts(
    *,
    revision_id: str,
    full_text: str,
    units: Sequence[RuleSourceUnit],
    grouping_version: str = CLAUSE_CONTEXT_GROUPING_VERSION,
) -> tuple[ClauseContext, ...]:
    if not units:
        return ()
    normalized_grouping_version = str(grouping_version or "").strip()
    if (
        normalized_grouping_version
        not in CLAUSE_CONTEXT_GROUPING_VERSIONS
    ):
        raise ValueError(
            "CLAUSE_CONTEXT_GROUPING_VERSION_UNSUPPORTED:"
            + normalized_grouping_version
        )
    ordered_units = tuple(
        sorted(
            units,
            key=lambda unit: (unit.start, unit.end, unit.unit_id),
        )
    )
    groups = _group_context_units(ordered_units)
    groups = _merge_lead_in_groups(groups)
    groups = _merge_section_paragraph_groups(groups, ordered_units)
    if (
        normalized_grouping_version
        == CLAUSE_CONTEXT_GROUPING_VERSION_V3
    ):
        groups = _merge_parent_child_numbered_groups(groups)
    return tuple(
        _build_context(
            revision_id=revision_id.strip(),
            full_text=full_text,
            group=group,
            grouping_version=normalized_grouping_version,
        )
        for group in groups
    )


def validate_clause_context_input(
    context: Any,
    *,
    units_by_id: Mapping[str, RuleSourceUnit],
    max_input_chars: int | None = None,
    error_prefix: str = "CLAUSE_CONTEXT",
    expected_grouping_version: str | None = None,
) -> None:
    prefix = str(error_prefix or "CLAUSE_CONTEXT").strip()
    grouping_version = str(
        getattr(context, "grouping_version", "") or ""
    ).strip()
    if grouping_version not in CLAUSE_CONTEXT_GROUPING_VERSIONS:
        raise ValueError(prefix + "_GROUPING_VERSION_MISMATCH")
    if (
        expected_grouping_version
        and grouping_version
        != str(expected_grouping_version).strip()
    ):
        raise ValueError(prefix + "_GROUPING_VERSION_MISMATCH")
    context_id = str(getattr(context, "context_id", "") or "")
    text = str(getattr(context, "text", "") or "")
    if sha256_text(text) != str(
        getattr(context, "text_sha256", "") or ""
    ):
        raise ValueError(
            prefix + "_TEXT_HASH_MISMATCH:" + context_id
        )
    if max_input_chars is not None and len(text) > max_input_chars:
        raise ValueError(
            prefix + "_INPUT_LIMIT_EXCEEDED:" + context_id
        )
    members = tuple(getattr(context, "members", ()) or ())
    for member in members:
        unit_id = str(getattr(member, "unit_id", "") or "")
        unit = units_by_id.get(unit_id)
        if unit is None:
            raise ValueError(
                prefix + "_UNIT_UNKNOWN:" + unit_id
            )
        if (
            int(getattr(member, "start", -1))
            != unit.start
            or int(getattr(member, "end", -1)) != unit.end
            or str(getattr(member, "text", "") or "")
            != unit.text
            or str(getattr(member, "text_sha256", "") or "")
            != unit.text_sha256
        ):
            raise ValueError(
                prefix + "_MEMBER_MISMATCH:" + unit_id
            )
        state = str(getattr(member, "state", "") or "")
        if state not in {"OPEN", "LOCKED"}:
            raise ValueError(
                prefix + "_STATE_INVALID:" + unit_id
            )
        relative_start = int(
            getattr(member, "relative_start", -1)
        )
        relative_end = int(getattr(member, "relative_end", -1))
        if (
            relative_start < 0
            or relative_end > len(text)
            or relative_start > relative_end
            or text[relative_start:relative_end] != unit.text
        ):
            raise ValueError(
                prefix + "_MEMBER_OFFSET_MISMATCH:" + unit_id
            )


def _group_context_units(
    units: tuple[RuleSourceUnit, ...],
) -> tuple[_ClauseContextGroup, ...]:
    groups: list[_ClauseContextGroup] = []
    index = 0
    while index < len(units):
        unit = units[index]
        if (
            unit.unit_type == "TABLE_ROW"
            or not unit.clause_group_id.strip()
        ):
            basis = (
                CLAUSE_CONTEXT_BASIS_TABLE_ROW
                if unit.unit_type == "TABLE_ROW"
                else CLAUSE_CONTEXT_BASIS_SINGLETON
            )
            groups.append(
                _ClauseContextGroup(units=(unit,), basis=basis)
            )
            index += 1
            continue
        end = index + 1
        while (
            end < len(units)
            and units[end].unit_type != "TABLE_ROW"
            and units[end].clause_group_id.strip()
            == unit.clause_group_id.strip()
            and _same_section(unit, units[end])
        ):
            end += 1
        basis = (
            CLAUSE_CONTEXT_BASIS_CLAUSE_GROUP
            if end - index > 1
            else CLAUSE_CONTEXT_BASIS_SINGLETON
        )
        groups.append(
            _ClauseContextGroup(
                units=units[index:end],
                basis=basis,
            )
        )
        index = end
    return tuple(groups)


def _merge_lead_in_groups(
    groups: tuple[_ClauseContextGroup, ...],
) -> tuple[_ClauseContextGroup, ...]:
    merged: list[_ClauseContextGroup] = []
    index = 0
    while index < len(groups):
        current = groups[index]
        if not _is_lead_in_group(current):
            merged.append(current)
            index += 1
            continue
        lead = current.units[0]
        context_units = list(current.units)
        expected_style = ""
        expected_number = 0
        next_index = index + 1
        while next_index < len(groups):
            next_group = groups[next_index]
            if not _group_shares_section(lead, next_group):
                break
            step = _group_item_step(
                next_group,
                expected_style,
                expected_number,
            )
            if step is not None:
                style, next_number = step
                context_units.extend(next_group.units)
                expected_style = style
                expected_number = next_number
                next_index += 1
                continue
            if (
                next_index + 1 < len(groups)
                and _is_continuation_group(next_group)
                and _group_shares_section(lead, groups[next_index + 1])
            ):
                following = groups[next_index + 1]
                step = _group_item_step(
                    following,
                    expected_style,
                    expected_number,
                )
                if step is not None:
                    style, next_number = step
                    context_units.extend(next_group.units)
                    context_units.extend(following.units)
                    expected_style = style
                    expected_number = next_number
                    next_index += 2
                    continue
            break
        basis = current.basis
        if len(context_units) > 1:
            basis = CLAUSE_CONTEXT_BASIS_LEAD_IN_ITEMS
        merged.append(
            _ClauseContextGroup(
                units=tuple(context_units),
                basis=basis,
            )
        )
        index = next_index
    return tuple(merged)


def _merge_section_paragraph_groups(
    groups: tuple[_ClauseContextGroup, ...],
    ordered_units: tuple[RuleSourceUnit, ...],
) -> tuple[_ClauseContextGroup, ...]:
    parent_sections: set[str] = set()
    for unit in ordered_units:
        parts = [
            part.strip()
            for part in unit.source_section.split(" > ")
            if part.strip()
        ]
        for end in range(1, len(parts)):
            parent_sections.add(" > ".join(parts[:end]))

    def eligible(group: _ClauseContextGroup) -> bool:
        if (
            len(group.units) != 1
            or group.basis != CLAUSE_CONTEXT_BASIS_SINGLETON
        ):
            return False
        unit = group.units[0]
        if unit.unit_type != "PARAGRAPH":
            return False
        if _numbered_item(unit.text) is not None:
            return False
        section = unit.source_section.strip()
        return bool(
            section
            and section != "招生章程"
            and section not in parent_sections
        )

    merged: list[_ClauseContextGroup] = []
    index = 0
    while index < len(groups):
        current = groups[index]
        if not eligible(current):
            merged.append(current)
            index += 1
            continue
        section = current.units[0].source_section.strip()
        combined = list(current.units)
        next_index = index + 1
        while (
            next_index < len(groups)
            and eligible(groups[next_index])
            and groups[next_index].units[0].source_section.strip()
            == section
        ):
            combined.extend(groups[next_index].units)
            next_index += 1
        if len(combined) > 1:
            merged.append(
                _ClauseContextGroup(
                    units=tuple(combined),
                    basis=CLAUSE_CONTEXT_BASIS_SECTION_GROUP,
                )
            )
        else:
            merged.append(current)
        index = next_index
    return tuple(merged)


def _section_parent_path(section: str) -> str:
    parts = _section_path_parts(section)
    if len(parts) < 2:
        return ""
    return " > ".join(parts[:-1])


def _section_path_parts(section: str) -> tuple[str, ...]:
    return tuple(
        part.strip()
        for part in section.split(">")
        if part.strip()
    )


def _compact_section_heading(value: str) -> str:
    return re.sub(r"\s+", "", value.strip())


def _numbered_child_parent(
    group: _ClauseContextGroup,
) -> tuple[str, str, int] | None:
    if not group.units or any(
        unit.unit_type == "TABLE_ROW" for unit in group.units
    ):
        return None
    sections = {
        unit.source_section.strip() for unit in group.units
    }
    if len(sections) != 1:
        return None
    section = next(iter(sections))
    parent = _section_parent_path(section)
    if not parent:
        return None
    marker = _numbered_item(group.units[0].text)
    if marker is None:
        return None
    style, ordinal = marker
    return parent, style, ordinal


def _is_parent_section_heading(
    group: _ClauseContextGroup,
    parent_section: str,
) -> bool:
    if not group.units or any(
        unit.unit_type == "TABLE_ROW" for unit in group.units
    ):
        return False
    if any(
        unit.source_section.strip() != parent_section
        for unit in group.units
    ):
        return False
    parts = _section_path_parts(parent_section)
    if not parts:
        return False
    expected = _compact_section_heading(parts[-1])
    return bool(expected) and any(
        _compact_section_heading(unit.text) == expected
        for unit in group.units
    )


def _group_within_section_path(
    group: _ClauseContextGroup,
    section_path: tuple[str, ...],
) -> bool:
    if (
        not section_path
        or not group.units
        or any(
            unit.unit_type == "TABLE_ROW"
            for unit in group.units
        )
    ):
        return False
    for unit in group.units:
        unit_path = _section_path_parts(unit.source_section)
        if (
            len(unit_path) < len(section_path)
            or unit_path[: len(section_path)] != section_path
        ):
            return False
    return True


def _merge_parent_child_numbered_groups(
    groups: tuple[_ClauseContextGroup, ...],
) -> tuple[_ClauseContextGroup, ...]:
    working = list(groups)
    parent_positions: dict[str, tuple[int, int]] = {}
    for index, group in enumerate(working):
        child = _numbered_child_parent(group)
        if child is None:
            continue
        parent = child[0]
        depth = len(_section_path_parts(parent))
        parent_positions.setdefault(parent, (depth, index))
    parents = sorted(
        parent_positions,
        key=lambda parent: (
            -parent_positions[parent][0],
            parent_positions[parent][1],
            parent,
        ),
    )
    for parent in parents:
        index = 0
        while index < len(working):
            child = _numbered_child_parent(working[index])
            if child is None or child[0] != parent:
                index += 1
                continue
            expected_style = child[1]
            expected_ordinal = child[2]
            sequence_start = index
            sequence_end = index
            direct_child_count = 0
            subordinate_count = 0
            while sequence_end < len(working):
                next_child = _numbered_child_parent(
                    working[sequence_end]
                )
                if (
                    next_child is None
                    or next_child[0] != parent
                    or next_child[1] != expected_style
                    or next_child[2] != expected_ordinal
                ):
                    break
                child_group = working[sequence_end]
                child_section_path = _section_path_parts(
                    child_group.units[0].source_section
                )
                expected_ordinal += 1
                sequence_end += 1
                direct_child_count += 1
                while sequence_end < len(working):
                    following = working[sequence_end]
                    following_child = _numbered_child_parent(
                        following
                    )
                    if (
                        following_child is not None
                        and following_child[0] == parent
                        and following_child[1] == expected_style
                        and following_child[2]
                        == expected_ordinal
                    ):
                        break
                    if not _group_within_section_path(
                        following,
                        child_section_path,
                    ):
                        break
                    sequence_end += 1
                    subordinate_count += 1
            heading_index: int | None = None
            if sequence_start > 0 and _is_parent_section_heading(
                working[sequence_start - 1],
                parent,
            ):
                heading_index = sequence_start - 1
            if (
                direct_child_count < 2
                and subordinate_count == 0
                and heading_index is None
            ):
                index = sequence_end
                continue
            merged_units = tuple(
                unit
                for group in working[
                    (
                        heading_index
                        if heading_index is not None
                        else sequence_start
                    ):sequence_end
                ]
                for unit in group.units
            )
            replacement_start = (
                heading_index
                if heading_index is not None
                else sequence_start
            )
            working[replacement_start:sequence_end] = [
                _ClauseContextGroup(
                    units=merged_units,
                    basis=CLAUSE_CONTEXT_BASIS_PARENT_CHILD_ITEMS,
                )
            ]
            index = replacement_start + 1
    return tuple(working)


def _is_lead_in_group(group: _ClauseContextGroup) -> bool:
    if (
        len(group.units) != 1
        or group.basis != CLAUSE_CONTEXT_BASIS_SINGLETON
    ):
        return False
    unit = group.units[0]
    return (
        unit.unit_type != "TABLE_ROW"
        and _LEAD_IN_PATTERN.search(unit.text.strip()) is not None
    )


def _group_shares_section(
    lead: RuleSourceUnit,
    group: _ClauseContextGroup,
) -> bool:
    return bool(group.units) and all(
        unit.unit_type != "TABLE_ROW"
        and _same_section(lead, unit)
        for unit in group.units
    )


def _is_continuation_group(group: _ClauseContextGroup) -> bool:
    if (
        len(group.units) != 1
        or group.basis != CLAUSE_CONTEXT_BASIS_SINGLETON
    ):
        return False
    unit = group.units[0]
    if unit.unit_type == "TABLE_ROW":
        return False
    return _numbered_item(unit.text) is None


def _group_item_step(
    group: _ClauseContextGroup,
    expected_style: str,
    expected_number: int,
) -> tuple[str, int] | None:
    style = expected_style
    next_number = expected_number
    found_numbered = False
    for unit in group.units:
        if unit.unit_type == "TABLE_ROW":
            return None
        marker = _numbered_item(unit.text)
        if marker is None:
            if len(group.units) == 1:
                return None
            continue
        unit_style, ordinal = marker
        if not style:
            if ordinal <= 0:
                return None
            style = unit_style
            next_number = ordinal
        if unit_style != style or ordinal != next_number:
            return None
        found_numbered = True
        next_number += 1
    if not found_numbered:
        return None
    return style, next_number


def _numbered_item(value: str) -> tuple[str, int] | None:
    text = value.strip()
    for style, pattern in _NUMBERED_MARKER_PATTERNS:
        match = pattern.match(text)
        if match is None:
            continue
        ordinal = _article_number(match.group(1))
        if ordinal is None:
            return None
        return style, ordinal
    return None


def is_numbered_clause_item(value: str) -> bool:
    return _numbered_item(value) is not None


def _article_number(value: str) -> int | None:
    if value.isascii() and value.isdigit():
        ordinal = int(value)
        return ordinal if ordinal > 0 else None
    digits = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    total = 0
    current = 0
    for character in value:
        if character == "十":
            total += (current or 1) * 10
            current = 0
        elif character == "百":
            total += (current or 1) * 100
            current = 0
        elif character == "千":
            total += (current or 1) * 1000
            current = 0
        else:
            digit = digits.get(character)
            if digit is None:
                return None
            current = digit
    total += current
    return total if total > 0 else None


def _same_section(
    left: RuleSourceUnit,
    right: RuleSourceUnit,
) -> bool:
    return left.source_section.strip() == right.source_section.strip()


def _build_context(
    *,
    revision_id: str,
    full_text: str,
    group: _ClauseContextGroup,
    grouping_version: str = CLAUSE_CONTEXT_GROUPING_VERSION,
) -> ClauseContext:
    if not group.units:
        raise ValueError(
            "charter clause context requires at least one source unit"
        )
    start = min(unit.start for unit in group.units)
    end = max(unit.end for unit in group.units)
    members: list[ClauseContextMember] = []
    for unit in group.units:
        if (
            unit.start < 0
            or unit.end < unit.start
            or unit.end > len(full_text)
        ):
            raise ValueError(
                "charter clause context source unit "
                f"{unit.unit_id} has invalid range "
                f"{unit.start}:{unit.end}"
            )
        members.append(
            ClauseContextMember(
                unit_id=unit.unit_id,
                start=unit.start,
                end=unit.end,
                relative_start=unit.start - start,
                relative_end=unit.end - start,
                unit_type=unit.unit_type,
                unit_role=unit.unit_role,
                text_sha256=unit.text_sha256,
            )
        )
    if start < 0 or end > len(full_text) or end < start:
        raise ValueError(
            "charter clause context has invalid range "
            f"{start}:{end}"
        )
    context_text = full_text[start:end]
    for unit, member in zip(group.units, members, strict=True):
        if (
            member.relative_start < 0
            or member.relative_end > len(context_text)
            or full_text[member.start:member.end] != unit.text
        ):
            raise ValueError(
                "charter clause context source unit "
                f"{unit.unit_id} does not match canonical text"
            )
    identity_parts: list[str] = []
    for unit in group.units:
        identity_parts.extend(
            (unit.unit_id, str(unit.start), str(unit.end))
        )
    context_id_seed = "\x00".join(
        (
            grouping_version,
            revision_id,
            *identity_parts,
        )
    )
    return ClauseContext(
        context_id=(
            "rcc_" + sha256_text(context_id_seed)[:24]
        ),
        grouping_version=grouping_version,
        grouping_basis=group.basis,
        source_section=group.units[0].source_section,
        start=start,
        end=end,
        text=context_text,
        text_sha256=sha256_text(context_text),
        lead_unit_id=group.units[0].unit_id,
        members=tuple(members),
    )
