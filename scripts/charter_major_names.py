"""Canonical major-name forms shared by extraction and later projections."""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from typing import Any


def canonical_major_name(value: Any) -> str:
    normalized = re.sub(r"\s+", "", str(value or ""))
    normalized = normalized.replace("（", "(").replace("）", ")")
    normalized = normalized.strip("。；;，,：: ")
    if normalized in {"所有专业", "全部专业"}:
        return normalized
    return re.sub(r"专业+$", "", normalized)


def ordered_canonical_major_names(values: Sequence[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        canonical = canonical_major_name(value)
        if not canonical or canonical in seen:
            continue
        seen.add(canonical)
        result.append(canonical)
    return result


def merge_canonical_scope_items(
    items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    order: list[tuple[str, str, str]] = []
    proposers: dict[tuple[str, str, str], set[str]] = {}
    evidence_by_key: dict[
        tuple[str, str, str],
        dict[tuple[str, ...], dict[str, Any]],
    ] = {}
    for raw_item in items:
        if not isinstance(raw_item, Mapping):
            continue
        relation = str(raw_item.get("relation") or "").strip()
        observed_name = str(raw_item.get("source_name") or "").strip()
        source_name = (
            "所有专业"
            if relation == "ALL_MAJORS"
            else canonical_major_name(observed_name)
        )
        if not relation or not source_name:
            continue
        inherits_from = str(raw_item.get("inherits_from") or "").strip()
        key = (
            relation,
            source_name,
            inherits_from if relation == "INHERITED" else "",
        )
        if key not in merged:
            item = copy.deepcopy(dict(raw_item))
            item["source_name"] = source_name
            item["observed_name"] = observed_name
            item["observed_names"] = [observed_name]
            merged[key] = item
            order.append(key)
            proposers[key] = set()
            evidence_by_key[key] = {}
        else:
            item = merged[key]
            observed_names = list(item.get("observed_names") or [])
            if observed_name and observed_name not in observed_names:
                observed_names.append(observed_name)
            item["observed_names"] = observed_names

        proposer = str(raw_item.get("proposer") or "").strip()
        if proposer:
            proposers[key].add(proposer)
        for evidence in raw_item.get("evidence") or ():
            if not isinstance(evidence, Mapping):
                continue
            evidence_item = copy.deepcopy(dict(evidence))
            evidence_key = (
                str(evidence_item.get("source_unit_id") or ""),
                str(evidence_item.get("quote") or ""),
                str(evidence_item.get("role") or ""),
                str(evidence_item.get("start_offset") or ""),
                str(evidence_item.get("end_offset") or ""),
            )
            evidence_by_key[key][evidence_key] = evidence_item

    result: list[dict[str, Any]] = []
    for key in order:
        item = merged[key]
        values = proposers[key]
        if {"LLM", "DETERMINISTIC"} <= values:
            item["proposer"] = "HYBRID"
        elif "HYBRID" in values:
            item["proposer"] = "HYBRID"
        elif len(values) == 1:
            item["proposer"] = next(iter(values))
        item["evidence"] = list(evidence_by_key[key].values())
        result.append(item)
    return result
