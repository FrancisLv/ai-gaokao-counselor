"""Deterministic request-size fallback for complete clause contexts."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from charter_clause_context import (
    ClauseContext,
    ClauseContextMember,
    is_numbered_clause_item,
)
from charter_rule_source_units import RuleSourceUnit, sha256_text


CONTEXT_SIZE_FALLBACK = "CONTEXT_SIZE_FALLBACK"
CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE = (
    "CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE"
)
CONTEXT_SIZE_PARENT_TOO_LARGE = "CONTEXT_SIZE_PARENT_TOO_LARGE"
CONTEXT_SIZE_UNSPLITTABLE = "CONTEXT_SIZE_UNSPLITTABLE"


@dataclass(frozen=True)
class ClauseContextSegmentMember:
    member: ClauseContextMember
    relative_start: int
    relative_end: int


@dataclass(frozen=True)
class ClauseContextSegment:
    context: ClauseContext
    split_index: int
    split_count: int
    parent_member_ids: tuple[str, ...]
    owned_member_ids: tuple[str, ...]
    visible_members: tuple[ClauseContextSegmentMember, ...]
    text: str
    text_sha256: str
    fallback_reason: str


@dataclass(frozen=True)
class ClauseContextSizeFailure:
    unit_ids: tuple[str, ...]
    failure_code: str
    failure_message: str


@dataclass(frozen=True)
class ClauseContextFallbackPlan:
    requires_fallback: bool
    segments: tuple[ClauseContextSegment, ...]
    failures: tuple[ClauseContextSizeFailure, ...]


def plan_clause_context_fallback(
    context: ClauseContext,
    *,
    units_by_id: Mapping[str, RuleSourceUnit],
    open_unit_ids: frozenset[str],
    max_input_chars: int,
) -> ClauseContextFallbackPlan:
    if max_input_chars < 1:
        raise ValueError(
            "RULE_MODEL_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
        )
    open_members = tuple(
        member
        for member in context.members
        if member.unit_id in open_unit_ids
    )
    if len(context.text) <= max_input_chars or not open_members:
        return ClauseContextFallbackPlan(
            requires_fallback=False,
            segments=(),
            failures=(),
        )

    parent_members = _parent_members(context, units_by_id)
    parent_ids = tuple(member.unit_id for member in parent_members)
    parent_text, _ = _compose_members(
        parent_members,
        (),
        units_by_id,
    )
    if len(parent_text) > max_input_chars:
        return ClauseContextFallbackPlan(
            requires_fallback=True,
            segments=(),
            failures=(
                ClauseContextSizeFailure(
                    unit_ids=tuple(
                        member.unit_id for member in open_members
                    ),
                    failure_code=CONTEXT_SIZE_PARENT_TOO_LARGE,
                    failure_message=(
                        "完整条款的父级标题或引导语超过输入上限"
                        f"（{len(parent_text)} > {max_input_chars}）："
                        + "、".join(parent_ids)
                    ),
                ),
            ),
        )

    children = context.members[len(parent_members):]
    if not children:
        return ClauseContextFallbackPlan(
            requires_fallback=True,
            segments=(),
            failures=(
                ClauseContextSizeFailure(
                    unit_ids=tuple(
                        member.unit_id for member in open_members
                    ),
                    failure_code=CONTEXT_SIZE_UNSPLITTABLE,
                    failure_message=(
                        "完整条款超过输入上限且没有可拆分的子项："
                        f"{len(context.text)} > {max_input_chars}"
                    ),
                ),
            ),
        )

    valid_children: list[ClauseContextMember] = []
    failures: list[ClauseContextSizeFailure] = []
    for child in children:
        candidate_text, _ = _compose_members(
            parent_members,
            (child,),
            units_by_id,
        )
        if len(candidate_text) <= max_input_chars:
            valid_children.append(child)
            continue
        if child.unit_id in open_unit_ids:
            failures.append(
                ClauseContextSizeFailure(
                    unit_ids=(child.unit_id,),
                    failure_code=(
                        CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE
                    ),
                    failure_message=(
                        f"来源单元 {child.unit_id} 无法与父级上下文"
                        "一起放入输入上限："
                        f"{len(candidate_text)} > {max_input_chars}"
                    ),
                )
            )

    child_groups: list[tuple[ClauseContextMember, ...]] = []
    current_children: list[ClauseContextMember] = []
    for child in valid_children:
        candidate_children = (*current_children, child)
        candidate_text, _ = _compose_members(
            parent_members,
            candidate_children,
            units_by_id,
        )
        if current_children and len(candidate_text) > max_input_chars:
            child_groups.append(tuple(current_children))
            current_children = [child]
        else:
            current_children.append(child)
    if current_children:
        child_groups.append(tuple(current_children))

    if not child_groups:
        open_parent_ids = tuple(
            member.unit_id
            for member in parent_members
            if member.unit_id in open_unit_ids
        )
        if not open_parent_ids:
            return ClauseContextFallbackPlan(
                requires_fallback=True,
                segments=(),
                failures=tuple(failures),
            )
        child_groups = [()]

    split_count = len(child_groups)
    segments: list[ClauseContextSegment] = []
    for split_index, child_group in enumerate(child_groups):
        segment_text, spans = _compose_members(
            parent_members,
            child_group,
            units_by_id,
        )
        owned_members = (
            (*parent_members, *child_group)
            if split_index == 0
            else tuple(child_group)
        )
        segments.append(
            ClauseContextSegment(
                context=context,
                split_index=split_index,
                split_count=split_count,
                parent_member_ids=parent_ids,
                owned_member_ids=tuple(
                    member.unit_id for member in owned_members
                ),
                visible_members=spans,
                text=segment_text,
                text_sha256=sha256_text(segment_text),
                fallback_reason=CONTEXT_SIZE_FALLBACK,
            )
        )

    return ClauseContextFallbackPlan(
        requires_fallback=True,
        segments=tuple(segments),
        failures=tuple(failures),
    )


def _parent_members(
    context: ClauseContext,
    units_by_id: Mapping[str, RuleSourceUnit],
) -> tuple[ClauseContextMember, ...]:
    members = context.members
    if not members:
        return ()
    if len(members) == 1:
        return (members[0],)
    parent_end = 1
    found_child = False
    for index in range(1, len(members)):
        unit = _member_unit(members[index], units_by_id)
        if is_numbered_clause_item(unit.text):
            found_child = True
            break
        parent_end = index + 1
    if not found_child:
        parent_end = 1
    return tuple(members[:parent_end])


def _compose_members(
    parent_members: tuple[ClauseContextMember, ...],
    child_members: tuple[ClauseContextMember, ...],
    units_by_id: Mapping[str, RuleSourceUnit],
) -> tuple[str, tuple[ClauseContextSegmentMember, ...]]:
    visible = (*parent_members, *child_members)
    parts: list[str] = []
    spans: list[ClauseContextSegmentMember] = []
    cursor = 0
    for member in visible:
        unit = _member_unit(member, units_by_id)
        if parts:
            cursor += 1
        relative_start = cursor
        cursor += len(unit.text)
        parts.append(unit.text)
        spans.append(
            ClauseContextSegmentMember(
                member=member,
                relative_start=relative_start,
                relative_end=cursor,
            )
        )
    return "\n".join(parts), tuple(spans)


def _member_unit(
    member: ClauseContextMember,
    units_by_id: Mapping[str, RuleSourceUnit],
) -> RuleSourceUnit:
    unit = units_by_id.get(member.unit_id)
    if unit is None:
        raise ValueError(
            "CLAUSE_CONTEXT_SOURCE_UNIT_MISSING:"
            + member.unit_id
        )
    return unit
