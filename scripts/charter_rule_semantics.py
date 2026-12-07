"""Deterministic semantic identity and deduplication for charter rules."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from charter_rule_source_units import RuleSourceUnit


SEMANTIC_RULES_VERSION = "semantic-rules-v1"
SOURCE_PRIORITY_DETERMINISTIC = 0
SOURCE_PRIORITY_LLM = 1
SOURCE_PRIORITY_MANUAL_REVISION = 2

_COMMUTATIVE_SET_OPERATIONS = {
    "IN",
    "CONTAINS_ALL",
    "CONTAINS_ANY",
}
_COMMUTATIVE_TREE_OPERATIONS = {"AND", "OR"}
_VALID_COMPILE_STATUSES = {"PENDING", "VALID"}
_VALID_SCOPE_STATUSES = {
    "COMPILED",
    "PARTIAL",
    "ALL_MAJORS",
    "NOT_APPLICABLE",
}


@dataclass(frozen=True)
class RuleSemanticIdentity:
    canonical_expression: Any
    canonical_major_scope: Mapping[str, Any]
    university_id: int
    application_year: int
    rule_type: str
    evidence_group: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "canonical_expression": self.canonical_expression,
            "canonical_major_scope": dict(self.canonical_major_scope),
            "university_id": self.university_id,
            "application_year": self.application_year,
            "rule_type": self.rule_type,
            "evidence_group": list(self.evidence_group),
        }

    @property
    def identity_sha256(self) -> str:
        return _sha256_json(self.as_dict())

    @property
    def semantic_rule_id(self) -> str:
        return "rsr_" + self.identity_sha256[:24]


def canonical_expression(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [canonical_expression(item) for item in value]
    if not isinstance(value, Mapping):
        return value

    normalized = {
        str(key): canonical_expression(item)
        for key, item in value.items()
    }
    operation = str(normalized.get("op") or "").upper()
    if operation in _COMMUTATIVE_SET_OPERATIONS:
        values = normalized.get("values")
        if isinstance(values, list):
            normalized["values"] = sorted(
                {
                    _compact_json(item): item
                    for item in values
                }.values(),
                key=_compact_json,
            )
    if operation in _COMMUTATIVE_TREE_OPERATIONS:
        children = normalized.get("children")
        if isinstance(children, list):
            normalized["children"] = sorted(children, key=_compact_json)
        elif "left" in normalized and "right" in normalized:
            left, right = sorted(
                (normalized["left"], normalized["right"]),
                key=_compact_json,
            )
            normalized["left"] = left
            normalized["right"] = right
    return normalized


def canonical_major_scope(
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    compilation = candidate.get("scope_compilation")
    if not isinstance(compilation, Mapping):
        raise ValueError("SEMANTIC_SCOPE_COMPILATION_MISSING")
    offers = sorted(
        {
            _compact_json(_canonical_offer(offer)): _canonical_offer(offer)
            for offer in compilation.get("offers") or []
            if isinstance(offer, Mapping)
        }.values(),
        key=_compact_json,
    )
    contexts = sorted(
        {
            _compact_json(context): context
            for context in (
                {
                    "province": offer["province"],
                    "application_year": offer["application_year"],
                    "category": offer["category"],
                    "batch": offer["batch"],
                }
                for offer in offers
            )
        }.values(),
        key=_compact_json,
    )
    if not contexts:
        normalized_rule = candidate.get("normalized_rule")
        scope = (
            normalized_rule.get("scope")
            if isinstance(normalized_rule, Mapping)
            else {}
        )
        context = {
            key: scope.get(key)
            for key in (
                "province",
                "application_year",
                "category",
                "batch",
            )
            if scope.get(key) not in (None, "")
        }
        if context:
            contexts = [context]
    return {
        "scope_basis": str(compilation.get("scope_basis") or ""),
        "compiled_scope_status": str(
            compilation.get("status")
            or compilation.get("compiled_scope_status")
            or ""
        ),
        "normalized_source_major_names": _sorted_normalized_strings(
            compilation.get("source_major_names")
        ),
        "normalized_allowed_contexts": contexts,
        "compiled_offers": offers,
        "missing_major_names": _sorted_normalized_strings(
            compilation.get("missing_major_names")
        ),
        "ambiguous_major_names": _sorted_normalized_strings(
            compilation.get("ambiguous_major_names")
        ),
    }


def deduplicate_rule_semantics(
    candidates: Sequence[Mapping[str, Any]],
    units: Sequence[RuleSourceUnit],
    *,
    university_id: int,
    application_year: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    unit_by_id = {unit.unit_id: unit for unit in units}
    copied = [json.loads(json.dumps(candidate)) for candidate in candidates]
    grouped: dict[str, list[tuple[dict[str, Any], RuleSemanticIdentity]]] = {}
    for candidate in copied:
        identity = _identity_for_candidate(
            candidate,
            unit_by_id,
            university_id=university_id,
            application_year=application_year,
        )
        if identity is None:
            continue
        grouped.setdefault(identity.semantic_rule_id, []).append(
            (candidate, identity)
        )

    groups = []
    for semantic_rule_id in sorted(grouped):
        members = grouped[semantic_rule_id]
        members.sort(
            key=lambda item: _representative_sort_key(
                item[0],
                item[1],
                unit_by_id,
            )
        )
        representative, identity = members[0]
        member_refs = [
            str(candidate["semantic_candidate_ref"])
            for candidate, _ in members
        ]
        representative_ref = representative["semantic_candidate_ref"]
        evidence_count = sum(
            len(
                (
                    candidate.get("normalized_rule") or {}
                ).get("evidence")
                or []
            )
            for candidate, _ in members
        )
        source_priority = min(
            int(candidate.get("source_priority", SOURCE_PRIORITY_LLM))
            for candidate, _ in members
        )
        group = {
            "semantic_rule_id": semantic_rule_id,
            "semantic_identity_sha256": identity.identity_sha256,
            "canonical_expression": identity.canonical_expression,
            "canonical_major_scope": dict(
                identity.canonical_major_scope
            ),
            "evidence_group": list(identity.evidence_group),
            "evidence_group_sha256": _sha256_json(
                list(identity.evidence_group)
            ),
            "university_id": identity.university_id,
            "application_year": identity.application_year,
            "rule_type": identity.rule_type,
            "representative_candidate_id": "",
            "representative_candidate_ref": representative_ref,
            "merged_candidate_ids": [],
            "merged_candidate_refs": member_refs,
            "merged_candidate_count": len(members),
            "merged_evidence_count": evidence_count,
            "source_priority": source_priority,
            "status": "CURRENT",
        }
        for candidate, _ in members:
            candidate["semantic_rule_id"] = semantic_rule_id
            candidate["semantic_identity_sha256"] = (
                identity.identity_sha256
            )
            candidate["semantic_candidate_ref"] = (
                candidate["semantic_candidate_ref"]
            )
            candidate["semantic_representative_candidate_id"] = ""
            candidate["semantic_representative_candidate_ref"] = (
                representative_ref
            )
            candidate["semantic_representative"] = (
                candidate["semantic_candidate_ref"] == representative_ref
            )
            candidate["merged_candidate_ids"] = []
            candidate["merged_candidate_refs"] = list(member_refs)
            candidate["merged_candidate_count"] = len(members)
            candidate["merged_evidence_count"] = evidence_count
            candidate["source_priority"] = int(
                candidate.get("source_priority", SOURCE_PRIORITY_LLM)
            )
        groups.append(group)
    return copied, groups


def semantic_rules_sha256(
    groups: Sequence[Mapping[str, Any]],
    selected_provinces: Sequence[str],
) -> str:
    identities = sorted(
        {
            str(group["semantic_identity_sha256"])
            for group in groups
            if group.get("semantic_identity_sha256")
        }
    )
    return _sha256_json(
        {
            "version": SEMANTIC_RULES_VERSION,
            "selected_provinces": sorted(
                str(province) for province in selected_provinces
            ),
            "semantic_identity_sha256": identities,
        }
    )


def _identity_for_candidate(
    candidate: Mapping[str, Any],
    unit_by_id: Mapping[str, RuleSourceUnit],
    *,
    university_id: int,
    application_year: int,
) -> RuleSemanticIdentity | None:
    if (
        candidate.get("clause_classification") != "HARD_REQUIREMENT"
        or candidate.get("requires_manual_review")
        or candidate.get("compile_status") not in _VALID_COMPILE_STATUSES
    ):
        return None
    normalized_rule = candidate.get("normalized_rule")
    if not isinstance(normalized_rule, Mapping):
        return None
    compilation = candidate.get("scope_compilation")
    if not isinstance(compilation, Mapping) or (
        str(compilation.get("status") or "")
        not in _VALID_SCOPE_STATUSES
    ):
        return None
    expression = normalized_rule.get("expression")
    rule_type = str(normalized_rule.get("rule_type") or "").strip()
    if not isinstance(expression, Mapping) or not rule_type:
        return None
    evidence = normalized_rule.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        return None
    evidence_group = sorted(
        {
            unit_by_id[source_unit_id].clause_group_id
            for item in evidence
            if isinstance(item, Mapping)
            and (source_unit_id := str(item.get("source_unit_id") or ""))
            in unit_by_id
        }
    )
    if not evidence_group:
        return None
    candidate["semantic_candidate_ref"] = _sha256_json(
        {
            "source_unit_id": str(candidate.get("source_unit_id") or ""),
            "canonical_rule": canonical_expression(normalized_rule),
        }
    )
    return RuleSemanticIdentity(
        canonical_expression=canonical_expression(expression),
        canonical_major_scope=canonical_major_scope(candidate),
        university_id=university_id,
        application_year=application_year,
        rule_type=rule_type,
        evidence_group=tuple(evidence_group),
    )


def _representative_sort_key(
    candidate: Mapping[str, Any],
    identity: RuleSemanticIdentity,
    unit_by_id: Mapping[str, RuleSourceUnit],
) -> tuple[Any, ...]:
    unit = unit_by_id.get(str(candidate.get("source_unit_id") or ""))
    evidence = (
        (candidate.get("normalized_rule") or {}).get("evidence") or []
    )
    payload = {
        "rule_type": identity.rule_type,
        "canonical_expression": identity.canonical_expression,
        "canonical_major_scope": dict(identity.canonical_major_scope),
    }
    return (
        int(candidate.get("source_priority", SOURCE_PRIORITY_LLM)),
        _sha256_json(list(identity.evidence_group)),
        _sha256_json(payload),
        unit.start if unit else 0,
        unit.end if unit else 0,
        int(evidence[0].get("start_offset") or 0)
        if evidence and isinstance(evidence[0], Mapping)
        else 0,
        int(evidence[0].get("end_offset") or 0)
        if evidence and isinstance(evidence[0], Mapping)
        else 0,
        str(candidate.get("semantic_candidate_ref") or ""),
    )


def _canonical_offer(offer: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "province": str(offer.get("province") or ""),
        "application_year": int(offer.get("application_year") or 0),
        "category": str(offer.get("category") or ""),
        "batch": str(offer.get("batch") or ""),
        "major_group": str(offer.get("major_group") or ""),
        "major_code": str(offer.get("major_code") or ""),
        "major_name": str(offer.get("major_name") or ""),
    }


def _sorted_normalized_strings(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    return sorted(
        {
            " ".join(str(value).split()).replace("（", "(").replace("）", ")")
            for value in values
            if str(value).strip()
        }
    )


def _compact_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_compact_json(value).encode("utf-8")).hexdigest()
