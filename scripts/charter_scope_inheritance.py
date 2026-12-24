"""Deterministic closure of explicit major-scope inheritance in one context."""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from charter_clause_context import _article_number, _numbered_item
from charter_physical_rules import (
    _exact_source_substring,
    _normalized_name,
)
from charter_rule_semantics import canonical_expression
from charter_rule_scope_contract import (
    explicit_inherited_scope_reference_spans,
    inherited_scope_reference_transfers_scope,
    inherited_scope_reference_is_explicit,
)
from charter_rule_source_units import RuleSourceUnit, sha256_text


CONTEXT_SCOPE_INHERITANCE_CLOSED = (
    "CONTEXT_SCOPE_INHERITANCE_CLOSED"
)
CONTEXT_SCOPE_INHERITANCE_NEEDS_REVIEW = (
    "CONTEXT_SCOPE_INHERITANCE_NEEDS_REVIEW"
)

_ORDINAL_LABEL_RE = re.compile(
    r"第\s*([一二三四五六七八九十百千零〇两0-9]+)\s*条"
)
_POSITIONAL_REFERENCE_RE = re.compile(r"上述|前述|前条")
_COLOR_WEAK_RE = re.compile(r"色弱|轻度色觉异常")
_COLOR_BLIND_RE = re.compile(r"色盲|色觉异常II度|色觉异常Ⅱ度")


@dataclass(frozen=True)
class _ScopeReference:
    text: str
    color_selectors: tuple[str, ...]
    ordinal: int | None
    positional: bool


@dataclass(frozen=True)
class _EffectiveScopeItem:
    name: str
    rule_keys: tuple[str, ...]
    evidence: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class _ScopeContribution:
    name: str
    rule_keys: tuple[str, ...]
    references: tuple[str, ...]

    @classmethod
    def from_target(
        cls,
        target: _EffectiveScopeItem,
        reference: str,
    ) -> "_ScopeContribution":
        return cls(
            name=target.name,
            rule_keys=target.rule_keys,
            references=(reference,),
        )

    def merge(
        self,
        other: "_ScopeContribution",
    ) -> "_ScopeContribution":
        return _ScopeContribution(
            name=self.name,
            rule_keys=tuple(
                dict.fromkeys((*self.rule_keys, *other.rule_keys))
            ),
            references=tuple(
                dict.fromkeys((*self.references, *other.references))
            ),
        )


@dataclass
class _RuleEntry:
    candidate: dict[str, Any]
    rule: dict[str, Any]
    unit_id: str
    unit: RuleSourceUnit
    unit_order: int
    ordinal: int | None
    references: tuple[_ScopeReference, ...]
    dependencies: list[tuple[_ScopeReference, "_RuleEntry"]] = field(
        default_factory=list
    )
    blockers: list[str] = field(default_factory=list)
    added_major_names: list[str] = field(default_factory=list)

    @property
    def rule_key(self) -> str:
        return str(self.rule.get("rule_key") or "").strip()

    def apply_inherited_scope(
        self,
    ) -> list[str]:
        contributions: OrderedDict[
            str,
            _ScopeContribution,
        ] = OrderedDict()
        for reference, target in self.dependencies:
            target_scope, target_blockers = _effective_target_scope(
                target
            )
            if target_blockers:
                self.blockers.extend(target_blockers)
                continue
            for normalized, target_item in target_scope.items():
                incoming = _ScopeContribution.from_target(
                    target_item,
                    reference.text,
                )
                existing = contributions.get(normalized)
                contributions[normalized] = (
                    incoming
                    if existing is None
                    else existing.merge(incoming)
                )
        if self.blockers:
            _needs_review(self, self.blockers)
            return []

        current_items = [
            dict(item)
            for item in self.rule.get("major_scope_items") or ()
            if isinstance(item, Mapping)
        ]
        current_by_name = {
            _normalized_name(str(item.get("source_name") or "")): item
            for item in current_items
        }
        excluded = {
            normalized
            for normalized, item in current_by_name.items()
            if str(item.get("relation") or "") == "EXCLUDED"
        }
        conflict_blockers: list[str] = []
        for normalized, contribution in contributions.items():
            existing = current_by_name.get(normalized)
            if existing is None:
                continue
            relation = str(existing.get("relation") or "")
            if relation in {"DIRECT", "ALL_MAJORS"}:
                conflict_blockers.append(
                    "SCOPE_RELATION_CONFLICT:" + contribution.name
                )
        for normalized, item in current_by_name.items():
            if str(item.get("relation") or "") != "INHERITED":
                continue
            contribution = contributions.get(normalized)
            name = str(item.get("source_name") or normalized)
            if contribution is None:
                conflict_blockers.append(
                    "SCOPE_RELATION_CONFLICT:" + name
                )
                continue
            current_keys = {
                str(key)
                for key in item.get("resolved_rule_keys") or ()
                if str(key).strip()
            }
            if (
                current_keys
                and current_keys != set(contribution.rule_keys)
            ):
                conflict_blockers.append(
                    "SCOPE_RELATION_CONFLICT:" + name
                )
        if conflict_blockers:
            self.blockers.extend(conflict_blockers)
            _needs_review(self, self.blockers)
            return []

        evidence_by_name: dict[str, list[dict[str, Any]]] = {}
        for normalized, contribution in contributions.items():
            if normalized in excluded:
                continue
            reference_evidence = []
            for reference in contribution.references:
                evidence = _reference_evidence(self.unit, reference)
                if evidence is None:
                    self.blockers.append(
                        "INHERITED_SCOPE_EVIDENCE_MISSING:"
                        + contribution.name
                    )
                    _needs_review(self, self.blockers)
                    return []
                reference_evidence.append(evidence)
            evidence_by_name[normalized] = reference_evidence

        added_names: list[str] = []
        rule_reference_evidence: list[dict[str, Any]] = []
        for normalized, contribution in contributions.items():
            if normalized in excluded:
                continue
            reference_evidence = evidence_by_name[normalized]
            rule_reference_evidence.extend(reference_evidence)
            existing = current_by_name.get(normalized)
            reference_text = contribution.references[0]
            if existing is None:
                item = {
                    "relation": "INHERITED",
                    "source_name": contribution.name,
                    "proposer": "DETERMINISTIC",
                    "inherits_from": reference_text,
                    "resolved_rule_keys": list(
                        contribution.rule_keys
                    ),
                    "evidence": [
                        dict(evidence)
                        for evidence in reference_evidence
                    ],
                }
                current_items.append(item)
                current_by_name[normalized] = item
                added_names.append(contribution.name)
                continue
            existing["inherits_from"] = (
                str(existing.get("inherits_from") or "").strip()
                or reference_text
            )
            existing["resolved_rule_keys"] = list(
                contribution.rule_keys
            )
            item_evidence = [
                dict(value)
                for value in existing.get("evidence") or ()
                if isinstance(value, Mapping)
            ]
            for evidence in reference_evidence:
                _append_unique_evidence(item_evidence, evidence)
            existing["evidence"] = item_evidence
            if str(existing.get("proposer") or "") == "LLM":
                existing["proposer"] = "HYBRID"

        all_excluded = {
            _normalized_name(str(item.get("source_name") or ""))
            for item in current_items
            if str(item.get("relation") or "") == "EXCLUDED"
        }
        ordered_names: list[str] = []
        for item in current_items:
            relation = str(item.get("relation") or "")
            if relation not in {"DIRECT", "INHERITED"}:
                continue
            name = str(item.get("source_name") or "").strip()
            normalized = _normalized_name(name)
            if (
                name
                and normalized not in all_excluded
                and name not in ordered_names
            ):
                ordered_names.append(name)
        self.rule["major_names"] = ordered_names
        self.rule["major_scope_items"] = current_items
        rule_evidence = [
            dict(value)
            for value in self.rule.get("evidence") or ()
            if isinstance(value, Mapping)
        ]
        for evidence in rule_reference_evidence:
            _append_unique_evidence(rule_evidence, evidence)
        self.rule["evidence"] = rule_evidence
        self.added_major_names = sorted(
            dict.fromkeys(added_names)
        )
        return list(self.added_major_names)


def _unit_ordinal(unit: RuleSourceUnit) -> int | None:
    parts = [
        part.strip()
        for part in unit.source_section.split(">")
        if part.strip()
    ]
    candidates = []
    if parts:
        candidates.append(parts[-1])
    candidates.append(unit.text.strip())
    for value in candidates:
        marker = _numbered_item(value)
        if marker is not None:
            return marker[1]
        match = _ORDINAL_LABEL_RE.search(value)
        if match:
            ordinal = _article_number(match.group(1))
            if ordinal is not None:
                return ordinal
    return None


def _color_selectors(value: str) -> tuple[str, ...]:
    selectors = []
    if _COLOR_WEAK_RE.search(value):
        selectors.append("COLOR_WEAK")
    if _COLOR_BLIND_RE.search(value):
        selectors.append("COLOR_BLIND")
    return tuple(selectors)


def _reference_ordinal(value: str) -> int | None:
    match = _ORDINAL_LABEL_RE.search(value)
    if not match:
        return None
    return _article_number(match.group(1))


def _scope_references(
    unit_text: str,
    existing_items: Sequence[Mapping[str, Any]],
) -> tuple[_ScopeReference, ...]:
    spans: list[str] = []
    stripped_unit_text = unit_text.lstrip()
    for span in explicit_inherited_scope_reference_spans(unit_text):
        # An article label at the beginning of a source unit identifies the
        # current clause; it does not ask this clause to inherit from itself.
        if (
            stripped_unit_text.startswith(span)
            and _ORDINAL_LABEL_RE.fullmatch(span.strip())
        ):
            continue
        if not inherited_scope_reference_transfers_scope(
            span,
            (unit_text,),
        ):
            continue
        if span not in spans:
            spans.append(span)
    for item in existing_items:
        if str(item.get("relation") or "") != "INHERITED":
            continue
        reference = str(item.get("inherits_from") or "").strip()
        if (
            reference
            and inherited_scope_reference_is_explicit(reference)
            and inherited_scope_reference_transfers_scope(
                reference,
                (unit_text,),
            )
            and reference not in spans
            and reference in unit_text
        ):
            spans.append(reference)
    references = []
    for span in spans:
        color_selectors = _color_selectors(span)
        ordinal = _reference_ordinal(span)
        positional = bool(_POSITIONAL_REFERENCE_RE.search(span))
        if not color_selectors and ordinal is None and not positional:
            continue
        references.append(
            _ScopeReference(
                text=span,
                color_selectors=color_selectors,
                ordinal=ordinal,
                positional=positional,
            )
        )
    return tuple(references)


def _contains_constant(value: Any, constant: str) -> bool:
    if isinstance(value, Mapping):
        return any(
            _contains_constant(item, constant)
            for item in value.values()
        )
    if isinstance(value, (list, tuple)):
        return any(
            _contains_constant(item, constant) for item in value
        )
    return str(value or "") == constant


def _rule_color_selectors(rule: Mapping[str, Any]) -> tuple[str, ...]:
    reason = str(rule.get("reason_code") or "").upper()
    expression = rule.get("expression")
    requirement = rule.get("requirement")
    selectors = []
    if (
        "COLOR_WEAK" in reason
        or _contains_constant(expression, "COLOR_WEAK")
        or _contains_constant(requirement, "COLOR_WEAK")
    ):
        selectors.append("COLOR_WEAK")
    if (
        "COLOR_BLIND" in reason
        or _contains_constant(expression, "COLOR_BLIND")
        or _contains_constant(requirement, "COLOR_BLIND")
    ):
        selectors.append("COLOR_BLIND")
    return tuple(selectors)


def _expression_identity(rule: Mapping[str, Any]) -> str:
    expression = rule.get("expression")
    if expression is None:
        expression = rule.get("normalized_expression")
    return json.dumps(
        canonical_expression(expression),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _compatible_targets(
    current: _RuleEntry,
    candidates: Sequence[_RuleEntry],
) -> tuple[list[_RuleEntry], list[str]]:
    if not candidates:
        return [], ["INHERITED_TARGET_MISSING"]
    if len(candidates) == 1:
        return [candidates[0]], []
    current_type = str(current.rule.get("rule_type") or "")
    same_type = [
        entry
        for entry in candidates
        if str(entry.rule.get("rule_type") or "") == current_type
    ]
    if len(same_type) == 1:
        return same_type, []
    current_expression = _expression_identity(current.rule)
    same_expression = [
        entry
        for entry in same_type
        if _expression_identity(entry.rule) == current_expression
    ]
    if len(same_expression) == 1:
        return same_expression, []
    return [], [
        "INHERITED_TARGET_AMBIGUOUS:"
        + ",".join(
            sorted(entry.rule_key or entry.unit_id for entry in candidates)
        )
    ]


def _resolve_reference(
    entry: _RuleEntry,
    reference: _ScopeReference,
    entries: Sequence[_RuleEntry],
) -> tuple[list[_RuleEntry], list[str]]:
    if reference.color_selectors:
        targets: list[_RuleEntry] = []
        blockers: list[str] = []
        for selector in reference.color_selectors:
            matches = [
                candidate
                for candidate in entries
                if candidate is not entry
                and selector in _rule_color_selectors(candidate.rule)
            ]
            if not matches:
                blockers.append(
                    "INHERITED_TARGET_MISSING:" + selector
                )
            elif len(matches) > 1:
                blockers.append(
                    "INHERITED_TARGET_AMBIGUOUS:" + selector
                )
            else:
                targets.append(matches[0])
        return _unique_entries(targets), blockers

    if reference.ordinal is not None:
        candidates = [
            candidate
            for candidate in entries
            if candidate.ordinal == reference.ordinal
        ]
        return _compatible_targets(entry, candidates)

    if reference.positional:
        candidates = [
            candidate
            for candidate in entries
            if candidate is not entry
            and candidate.unit_order < entry.unit_order
        ]
        return _compatible_targets(entry, candidates)

    return [], []


def _unique_entries(
    entries: Sequence[_RuleEntry],
) -> list[_RuleEntry]:
    result: list[_RuleEntry] = []
    seen: set[int] = set()
    for entry in entries:
        identity = id(entry)
        if identity not in seen:
            seen.add(identity)
            result.append(entry)
    return result


def _effective_target_scope(
    target: _RuleEntry,
) -> tuple[
    OrderedDict[str, _EffectiveScopeItem],
    list[str],
]:
    scope: OrderedDict[
        str,
        _EffectiveScopeItem,
    ] = OrderedDict()
    blockers: list[str] = []
    final_names = {
        _normalized_name(str(name))
        for name in target.rule.get("major_names") or ()
        if str(name).strip()
    }
    raw_items = [
        dict(item)
        for item in target.rule.get("major_scope_items") or ()
        if isinstance(item, Mapping)
    ]
    if not raw_items and final_names:
        blockers.append(
            "INHERITED_SCOPE_EVIDENCE_MISSING:"
            + (target.rule_key or target.unit_id)
        )
        return scope, blockers
    covered_names: set[str] = set()
    for item in raw_items:
        relation = str(item.get("relation") or "")
        if relation not in {"DIRECT", "INHERITED"}:
            continue
        name = str(item.get("source_name") or "").strip()
        normalized = _normalized_name(name)
        if not normalized or normalized not in final_names:
            continue
        covered_names.add(normalized)
        evidence = [
            dict(value)
            for value in item.get("evidence") or ()
            if isinstance(value, Mapping)
        ]
        if not evidence:
            blockers.append(
                "INHERITED_SCOPE_EVIDENCE_MISSING:" + name
            )
            continue
        if relation == "DIRECT":
            keys = [target.rule_key] if target.rule_key else []
        else:
            keys = [
                str(key)
                for key in item.get("resolved_rule_keys") or ()
                if str(key).strip()
            ]
        if not keys:
            blockers.append(
                "INHERITED_TARGET_UNRESOLVED:"
                + (target.rule_key or target.unit_id)
            )
            continue
        scope[normalized] = _EffectiveScopeItem(
            name=name,
            rule_keys=tuple(keys),
            evidence=tuple(evidence),
        )
    for normalized in sorted(final_names - covered_names):
        blockers.append(
            "INHERITED_SCOPE_EVIDENCE_MISSING:" + normalized
        )
    return scope, blockers


def _reference_evidence(
    unit: RuleSourceUnit,
    reference: str,
) -> dict[str, Any] | None:
    quote = _exact_source_substring(unit.text, reference)
    if not quote:
        return None
    start = unit.text.index(quote)
    return {
        "source_unit_id": unit.unit_id,
        "quote": quote,
        "role": "MAJOR_SCOPE",
        "start_offset": start,
        "end_offset": start + len(quote),
        "quote_sha256": sha256_text(quote),
        "source_unit_sha256": unit.text_sha256,
    }


def _append_unique_evidence(
    target: list[dict[str, Any]],
    evidence: Mapping[str, Any],
) -> None:
    identity = (
        str(evidence.get("source_unit_id") or ""),
        str(evidence.get("quote") or ""),
        str(evidence.get("role") or ""),
    )
    existing = {
        (
            str(item.get("source_unit_id") or ""),
            str(item.get("quote") or ""),
            str(item.get("role") or ""),
        )
        for item in target
        if isinstance(item, Mapping)
    }
    if identity not in existing:
        target.append(dict(evidence))


def _needs_review(
    entry: _RuleEntry,
    blockers: Sequence[str],
) -> None:
    normalized_blockers = list(dict.fromkeys(blockers))
    entry.blockers.extend(normalized_blockers)
    candidate = entry.candidate
    candidate["compile_status"] = "NEEDS_REVIEW"
    candidate["requires_manual_review"] = True
    existing = str(candidate.get("compile_reason") or "")
    additions = [
        blocker
        for blocker in dict.fromkeys(blockers)
        if blocker not in existing
    ]
    if additions:
        candidate["compile_reason"] = "; ".join(
            value for value in (existing, *additions) if value
        )[:2000]


def close_context_scope_inheritance(
    candidates: Sequence[dict[str, Any]],
    *,
    context_id: str,
    member_ids: Sequence[str],
    units_by_id: Mapping[str, RuleSourceUnit],
) -> dict[str, list[dict[str, Any]]]:
    ordered_members = tuple(
        dict.fromkeys(str(unit_id) for unit_id in member_ids)
    )
    member_order = {
        unit_id: index
        for index, unit_id in enumerate(ordered_members)
    }
    entries: list[_RuleEntry] = []
    for candidate in candidates:
        unit_id = str(candidate.get("source_unit_id") or "")
        if unit_id not in member_order:
            continue
        unit = units_by_id.get(unit_id)
        rule = candidate.get("normalized_rule")
        if unit is None or not isinstance(rule, dict):
            continue
        existing_items = [
            item
            for item in rule.get("major_scope_items") or ()
            if isinstance(item, Mapping)
        ]
        entries.append(
            _RuleEntry(
                candidate=candidate,
                rule=rule,
                unit_id=unit_id,
                unit=unit,
                unit_order=member_order[unit_id],
                ordinal=_unit_ordinal(unit),
                references=_scope_references(
                    unit.text,
                    existing_items,
                ),
            )
        )

    for entry in entries:
        for reference in entry.references:
            targets, blockers = _resolve_reference(
                entry,
                reference,
                entries,
            )
            entry.blockers.extend(blockers)
            entry.dependencies.extend(
                (reference, target) for target in targets
            )

    pending = {id(entry): entry for entry in entries}
    while pending:
        ready = [
            entry
            for entry in pending.values()
            if all(
                id(target) not in pending
                for _reference, target in entry.dependencies
            )
        ]
        if not ready:
            for entry in pending.values():
                entry.blockers.append("INHERITANCE_CYCLE")
            for entry in pending.values():
                _needs_review(entry, entry.blockers)
            pending.clear()
            break
        for entry in sorted(
            ready,
            key=lambda item: item.unit_order,
        ):
            has_inherited_items = any(
                isinstance(item, Mapping)
                and str(item.get("relation") or "") == "INHERITED"
                for item in entry.rule.get("major_scope_items") or ()
            )
            if not entry.references and not has_inherited_items:
                pending.pop(id(entry), None)
                continue
            blocked_targets = [
                target
                for _reference, target in entry.dependencies
                if target.blockers
            ]
            if blocked_targets:
                entry.blockers.extend(
                    "INHERITED_TARGET_UNRESOLVED:"
                    + (target.rule_key or target.unit_id)
                    for target in blocked_targets
                )
            if not entry.blockers:
                entry.apply_inherited_scope()
            elif entry.blockers:
                _needs_review(entry, entry.blockers)
            pending.pop(id(entry), None)

    events: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        has_inherited_items = any(
            isinstance(item, Mapping)
            and str(item.get("relation") or "") == "INHERITED"
            for item in entry.rule.get("major_scope_items") or ()
        )
        if (
            not entry.references
            and not has_inherited_items
            and not entry.blockers
        ):
            continue
        blockers = sorted(dict.fromkeys(entry.blockers))
        event = {
            "kind": (
                CONTEXT_SCOPE_INHERITANCE_NEEDS_REVIEW
                if blockers
                else CONTEXT_SCOPE_INHERITANCE_CLOSED
            ),
            "context_id": context_id,
            "rule_key": entry.rule_key,
            "added_major_names": list(entry.added_major_names),
            "resolved_rule_keys": sorted(
                {
                    str(key)
                    for _reference, target in entry.dependencies
                    for key in [target.rule_key]
                    if key
                }
            ),
            "blockers": blockers,
        }
        events.setdefault(entry.unit_id, []).append(event)
    return events
