"""Deterministic request-size fallback for complete clause contexts."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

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
    split_index: int | None
    split_count: int
    parent_member_ids: tuple[str, ...]
    owned_member_ids: tuple[str, ...]
    visible_members: tuple[ClauseContextSegmentMember, ...]
    text: str
    text_sha256: str
    fallback_reason: str


@dataclass(frozen=True)
class ClauseContextSizeFailure:
    context_id: str
    grouping_version: str
    original_context_length: int
    original_context_text_sha256: str
    parent_member_ids: tuple[str, ...]
    owned_member_ids: tuple[str, ...]
    context_member_ids: tuple[str, ...]
    failure_code: str
    failure_message: str
    fallback_reason: str = CONTEXT_SIZE_FALLBACK


@dataclass(frozen=True)
class ClauseContextFallbackPlan:
    requires_fallback: bool
    max_input_chars: int
    parent_member_ids: tuple[str, ...]
    parent_request: ClauseContextSegment | None
    segments: tuple[ClauseContextSegment, ...]
    failures: tuple[ClauseContextSizeFailure, ...]


@dataclass(frozen=True)
class ClauseContextFallbackContext:
    context: ClauseContext
    plan: ClauseContextFallbackPlan


@dataclass(frozen=True)
class ClauseContextBatchPlan:
    normal_context_groups: tuple[tuple[ClauseContext, ...], ...]
    fallback_contexts: tuple[ClauseContextFallbackContext, ...]


def plan_clause_context_batches(
    contexts: Sequence[ClauseContext],
    *,
    units_by_id: Mapping[str, RuleSourceUnit],
    open_unit_ids: frozenset[str],
    max_units: int,
    max_input_chars: int,
) -> ClauseContextBatchPlan:
    if max_units < 1:
        raise ValueError(
            "RULE_MODEL_MAX_UNITS_PER_REQUEST_INVALID"
        )
    if max_input_chars < 1:
        raise ValueError(
            "RULE_MODEL_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
        )
    normal_groups: list[tuple[ClauseContext, ...]] = []
    fallback_contexts: list[ClauseContextFallbackContext] = []
    current: list[ClauseContext] = []
    current_member_count = 0
    current_char_count = 0

    def flush_normal() -> None:
        nonlocal current_member_count, current_char_count
        if not current:
            return
        normal_groups.append(tuple(current))
        current.clear()
        current_member_count = 0
        current_char_count = 0

    for context in contexts:
        if not any(
            member.unit_id in open_unit_ids
            for member in context.members
        ):
            continue
        if len(context.text) <= max_input_chars:
            context_member_count = len(context.members)
            context_char_count = len(context.text)
            if current and (
                current_member_count + context_member_count > max_units
                or current_char_count + context_char_count
                > max_input_chars
            ):
                flush_normal()
            current.append(context)
            current_member_count += context_member_count
            current_char_count += context_char_count
            continue
        flush_normal()
        fallback_contexts.append(
            ClauseContextFallbackContext(
                context=context,
                plan=plan_clause_context_fallback(
                    context,
                    units_by_id=units_by_id,
                    open_unit_ids=open_unit_ids,
                    max_input_chars=max_input_chars,
                ),
            )
        )
    flush_normal()
    return ClauseContextBatchPlan(
        normal_context_groups=tuple(normal_groups),
        fallback_contexts=tuple(fallback_contexts),
    )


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
            max_input_chars=max_input_chars,
            parent_member_ids=(),
            parent_request=None,
            segments=(),
            failures=(),
        )

    parent_members = _parent_members(context, units_by_id)
    parent_ids = tuple(member.unit_id for member in parent_members)
    parent_text, parent_spans = _compose_members(
        parent_members,
        (),
        units_by_id,
    )
    if len(parent_text) > max_input_chars:
        return ClauseContextFallbackPlan(
            requires_fallback=True,
            max_input_chars=max_input_chars,
            parent_member_ids=parent_ids,
            parent_request=None,
            segments=(),
            failures=(
                _failure(
                    context,
                    parent_ids=parent_ids,
                    affected_members=open_members,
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
            max_input_chars=max_input_chars,
            parent_member_ids=parent_ids,
            parent_request=None,
            segments=(),
            failures=(
                _failure(
                    context,
                    parent_ids=parent_ids,
                    affected_members=open_members,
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
        affected = (
            (child,) if child.unit_id in open_unit_ids else ()
        )
        failures.append(
            _failure(
                context,
                parent_ids=parent_ids,
                affected_members=affected,
                failure_code=CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE,
                failure_message=(
                    f"来源单元 {child.unit_id} 无法与父级上下文"
                    "一起放入输入上限："
                    f"{len(candidate_text)} > {max_input_chars}"
                ),
                context_member_ids=(child.unit_id,),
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

    segments = tuple(
        ClauseContextSegment(
            context=context,
            split_index=split_index,
            split_count=len(child_groups),
            parent_member_ids=parent_ids,
            owned_member_ids=tuple(
                member.unit_id for member in child_group
            ),
            visible_members=spans,
            text=segment_text,
            text_sha256=sha256_text(segment_text),
            fallback_reason=CONTEXT_SIZE_FALLBACK,
        )
        for split_index, child_group in enumerate(child_groups)
        for segment_text, spans in (
            _compose_members(
                parent_members,
                child_group,
                units_by_id,
            ),
        )
    )
    parent_open_ids = tuple(
        member.unit_id
        for member in parent_members
        if member.unit_id in open_unit_ids
    )
    parent_request = (
        ClauseContextSegment(
            context=context,
            split_index=None,
            split_count=len(child_groups),
            parent_member_ids=parent_ids,
            owned_member_ids=parent_ids,
            visible_members=parent_spans,
            text=parent_text,
            text_sha256=sha256_text(parent_text),
            fallback_reason=CONTEXT_SIZE_FALLBACK,
        )
        if parent_open_ids
        else None
    )
    return ClauseContextFallbackPlan(
        requires_fallback=True,
        max_input_chars=max_input_chars,
        parent_member_ids=parent_ids,
        parent_request=parent_request,
        segments=segments,
        failures=tuple(failures),
    )


def clause_context_fallback_checkpoint_record(
    context: ClauseContext,
    plan: ClauseContextFallbackPlan,
) -> dict[str, Any]:
    return {
        "context_id": context.context_id,
        "grouping_version": context.grouping_version,
        "fallback_reason": CONTEXT_SIZE_FALLBACK,
        "max_input_chars": plan.max_input_chars,
        "original_context_length": len(context.text),
        "original_context_text_sha256": context.text_sha256,
        "parent_member_ids": list(plan.parent_member_ids),
        "split_count": len(plan.segments),
        "parent_request": (
            _segment_checkpoint_record(plan.parent_request)
            if plan.parent_request is not None
            else None
        ),
        "segments": [
            _segment_checkpoint_record(segment)
            for segment in plan.segments
        ],
        "failures": [
            {
                "owned_member_ids": list(failure.owned_member_ids),
                "context_member_ids": list(
                    failure.context_member_ids
                ),
                "fallback_reason": failure.fallback_reason,
                "failure_code": failure.failure_code,
                "failure_message": failure.failure_message,
            }
            for failure in plan.failures
        ],
    }


def _segment_checkpoint_record(
    segment: ClauseContextSegment,
) -> dict[str, Any]:
    return {
        "split_index": segment.split_index,
        "split_count": segment.split_count,
        "owned_member_ids": list(segment.owned_member_ids),
        "visible_member_ids": [
            item.member.unit_id
            for item in segment.visible_members
        ],
        "text_length": len(segment.text),
        "text_sha256": segment.text_sha256,
        "fallback_reason": segment.fallback_reason,
    }


def _failure(
    context: ClauseContext,
    *,
    parent_ids: tuple[str, ...],
    affected_members: tuple[ClauseContextMember, ...],
    failure_code: str,
    failure_message: str,
    context_member_ids: tuple[str, ...] | None = None,
) -> ClauseContextSizeFailure:
    return ClauseContextSizeFailure(
        context_id=context.context_id,
        grouping_version=context.grouping_version,
        original_context_length=len(context.text),
        original_context_text_sha256=context.text_sha256,
        parent_member_ids=parent_ids,
        owned_member_ids=tuple(
            member.unit_id for member in affected_members
        ),
        context_member_ids=(
            context_member_ids
            if context_member_ids is not None
            else tuple(
                member.unit_id for member in context.members
            )
        ),
        failure_code=failure_code,
        failure_message=failure_message,
        fallback_reason=CONTEXT_SIZE_FALLBACK,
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
