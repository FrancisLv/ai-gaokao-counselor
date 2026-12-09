"""Deterministically enumerate immutable rule-source units from charter text."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from canonical_json import sha256_json


UNITIZATION_VERSION = "source-units-v1"
HARD_CUE_INVENTORY_VERSION = "hard-cues-v1"

_ARTICLE_RE = re.compile(
    r"(?m)^[ \t]*(第[一二三四五六七八九十百千零〇两0-9]+条"
    r"[^\r\n]*)[ \t]*$"
)
_CHAPTER_RE = re.compile(
    r"(?m)^[ \t]*(第[一二三四五六七八九十百千零〇两0-9]+章"
    r"[^\r\n]*)[ \t]*$"
)
_ITEM_RE = re.compile(
    r"(?m)^[ \t]*(?:(?:[（(][一二三四五六七八九十百]+[）)])|"
    r"(?:[0-9]{1,3}[.、])|(?:[（(][0-9]{1,3}[）)]))"
)
_HARD_CUE_PATTERNS = (
    (
        "PROHIBITION",
        re.compile(r"不得(?:报考|录取|申请)|不予录取|不能录取"),
    ),
    (
        "LIMITED_ENROLLMENT",
        re.compile(r"限报|限招|只招|仅招|退档"),
    ),
    (
        "SCORE_THRESHOLD",
        re.compile(r"(?:成绩|分数)(?:不低于|须达到)|单科.{0,8}分"),
    ),
    (
        "PHYSICAL_EXAM",
        re.compile(r"色弱|色盲|色觉|视力|听力|身高|体检"),
    ),
    ("GENDER", re.compile(r"性别|男生|女生|男性|女性")),
    ("GRADUATE_STATUS", re.compile(r"应届|往届|毕业")),
    (
        "SPECIAL_PLAN",
        re.compile(r"定向就业|专项计划|中外合作|特殊类型"),
    ),
)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RuleSourceUnit:
    unit_id: str
    clause_group_id: str
    source_section: str
    start: int
    end: int
    text: str
    text_sha256: str
    unit_type: str
    unit_role: str = "BODY"
    structure_block_id: str = ""


@dataclass(frozen=True)
class RuleSourceUnitSet:
    revision_id: str
    unitization_version: str
    units: tuple[RuleSourceUnit, ...]
    parse_structure_sha256: str = ""
    quality_policy_version: str = ""
    quality_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class HardCueHit:
    unit_id: str
    cue_kind: str
    matched_text: str


@dataclass(frozen=True)
class HardCueInventory:
    version: str
    hits: tuple[HardCueHit, ...]


def inventory_hard_cues(
    units: tuple[RuleSourceUnit, ...] | list[RuleSourceUnit],
    *,
    version: str = HARD_CUE_INVENTORY_VERSION,
) -> HardCueInventory:
    hits: list[HardCueHit] = []
    for unit in units:
        for cue_kind, pattern in _HARD_CUE_PATTERNS:
            for match in pattern.finditer(unit.text):
                hits.append(
                    HardCueHit(
                        unit_id=unit.unit_id,
                        cue_kind=cue_kind,
                        matched_text=match.group(0),
                    )
                )
    return HardCueInventory(
        version=version,
        hits=tuple(hits),
    )


@dataclass(frozen=True)
class UnitCoverage:
    unit: RuleSourceUnit
    disposition: str
    candidate_ids: tuple[str, ...]


@dataclass(frozen=True)
class CoverageSummary:
    total_units: int
    hard_cue_units: int
    disposed_units: int
    unresolved_units: int
    unresolved_zero_candidate_units: int


@dataclass(frozen=True)
class CoveragePlan:
    units: tuple[UnitCoverage, ...]
    summary: CoverageSummary
    unit_snapshot_sha256: str
    ledger_sha256: str


def build_coverage_plan(
    unit_set: RuleSourceUnitSet,
    inventory: HardCueInventory,
    candidates: Sequence[Mapping[str, Any]],
) -> CoveragePlan:
    candidate_ids_by_unit: dict[str, list[str]] = {}
    classifications_by_unit: dict[str, list[str]] = {}
    units_by_exact_text: dict[str, list[RuleSourceUnit]] = {}
    for unit in unit_set.units:
        units_by_exact_text.setdefault(unit.text.strip(), []).append(unit)
    for candidate in candidates:
        candidate_text = str(candidate.get("source_text") or "").strip()
        if not candidate_text:
            continue
        exact_units = units_by_exact_text.get(candidate_text, [])
        if len(exact_units) != 1:
            continue
        for unit in exact_units:
            unit_candidate_ids = candidate_ids_by_unit.setdefault(
                unit.unit_id,
                [],
            )
            candidate_id = str(candidate.get("candidate_id") or "")
            if candidate_id and candidate_id not in unit_candidate_ids:
                unit_candidate_ids.append(candidate_id)
            classifications_by_unit.setdefault(unit.unit_id, []).append(
                str(candidate.get("clause_classification") or "")
            )

    return _build_coverage_plan(
        unit_set,
        inventory,
        {
            unit.unit_id: _single_disposition(
                classifications_by_unit.get(unit.unit_id, ())
            )
            for unit in unit_set.units
        },
        candidate_ids_by_unit,
    )


def build_outcome_coverage_plan(
    unit_set: RuleSourceUnitSet,
    inventory: HardCueInventory,
    dispositions: Mapping[str, str],
    candidate_ids_by_unit: Mapping[str, Sequence[str]],
) -> CoveragePlan:
    return _build_coverage_plan(
        unit_set,
        inventory,
        dispositions,
        candidate_ids_by_unit,
    )


def _build_coverage_plan(
    unit_set: RuleSourceUnitSet,
    inventory: HardCueInventory,
    dispositions: Mapping[str, str],
    candidate_ids_by_unit: Mapping[str, Sequence[str]],
) -> CoveragePlan:
    hard_cue_ids = {hit.unit_id for hit in inventory.hits}
    covered_units = tuple(
        UnitCoverage(
            unit=unit,
            disposition=dispositions.get(unit.unit_id, ""),
            candidate_ids=tuple(
                candidate_ids_by_unit.get(unit.unit_id, ())
            ),
        )
        for unit in unit_set.units
    )
    disposed = sum(1 for unit in covered_units if unit.disposition)
    summary = CoverageSummary(
        total_units=len(covered_units),
        hard_cue_units=sum(
            1 for unit in unit_set.units if unit.unit_id in hard_cue_ids
        ),
        disposed_units=disposed,
        unresolved_units=len(covered_units) - disposed,
        unresolved_zero_candidate_units=sum(
            1
            for unit in covered_units
            if not unit.disposition and not unit.candidate_ids
        ),
    )
    unit_snapshot_sha256 = _digest_json(
        {
            "revision_id": unit_set.revision_id,
            "unitization_version": unit_set.unitization_version,
            "parse_structure_sha256": unit_set.parse_structure_sha256,
            "quality_policy_version": unit_set.quality_policy_version,
            "quality_codes": list(unit_set.quality_codes),
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "clause_group_id": unit.clause_group_id,
                    "source_section": unit.source_section,
                    "start": unit.start,
                    "end": unit.end,
                    "text_sha256": unit.text_sha256,
                    "unit_type": unit.unit_type,
                    "unit_role": unit.unit_role,
                    "structure_block_id": unit.structure_block_id,
                }
                for unit in unit_set.units
            ],
        }
    )
    ledger_sha256 = _digest_json(
        {
            "unit_snapshot_sha256": unit_snapshot_sha256,
            "hard_cue_inventory_version": inventory.version,
            "summary": summary.__dict__,
            "units": [
                {
                    "unit_id": item.unit.unit_id,
                    "disposition": item.disposition,
                    "candidate_ids": list(item.candidate_ids),
                }
                for item in covered_units
            ],
        }
    )
    return CoveragePlan(
        units=covered_units,
        summary=summary,
        unit_snapshot_sha256=unit_snapshot_sha256,
        ledger_sha256=ledger_sha256,
    )


def _single_disposition(classifications: Sequence[str]) -> str:
    mapping = {
        "HARD_REQUIREMENT": "RULE",
        "ADVISORY": "ADVISORY",
        "NOT_RELEVANT": "NOT_RELEVANT",
        "UNSUPPORTED": "UNSUPPORTED",
    }
    dispositions = {mapping.get(value, "UNSUPPORTED") for value in classifications}
    return dispositions.pop() if len(dispositions) == 1 else ""


def _digest_json(value: Any) -> str:
    return sha256_json(value)


def enumerate_rule_source_units(
    *,
    revision_id: str,
    text: str,
    structure: Mapping[str, Any] | None = None,
    structure_sha256: str = "",
    unitization_version: str = UNITIZATION_VERSION,
) -> RuleSourceUnitSet:
    if structure is not None:
        return _structure_rule_source_units(
            revision_id=revision_id,
            text=text,
            structure=structure,
            structure_sha256=structure_sha256,
            unitization_version=unitization_version,
        )
    articles = list(_ARTICLE_RE.finditer(text))
    if not articles:
        return RuleSourceUnitSet(
            revision_id=revision_id,
            unitization_version=unitization_version,
            units=tuple(_paragraph_units(revision_id, text)),
        )

    units: list[RuleSourceUnit] = []
    for index, article in enumerate(articles):
        article_end = (
            articles[index + 1].start()
            if index + 1 < len(articles)
            else len(text)
        )
        heading = article.group(1).strip()
        article_start = article.start(1)
        heading_end = article.end(1)
        group_id = _stable_id(
            "rsg",
            revision_id,
            str(article_start),
            heading,
        )
        section = _section_path(text, article_start, heading)
        body_start = heading_end
        body_end = _trimmed_end(text, body_start, article_end)

        table_rows = _table_rows(
            revision_id=revision_id,
            text=text,
            body_start=body_start,
            body_end=body_end,
            section=section,
            group_id=group_id,
        )
        if table_rows:
            units.append(
                _unit(
                    text,
                    revision_id,
                    article_start,
                    heading_end,
                    section,
                    group_id,
                    "ARTICLE",
                )
            )
            units.extend(table_rows)
            continue

        items = list(_ITEM_RE.finditer(text, body_start, body_end))
        if items:
            lead_end = _trimmed_end(text, body_start, items[0].start())
            if lead_end > body_start:
                units.append(
                    _unit(
                        text,
                        revision_id,
                        article_start,
                        lead_end,
                        section,
                        group_id,
                        "ARTICLE",
                        role="INTRODUCTION",
                    )
                )
            else:
                units.append(
                    _unit(
                        text,
                        revision_id,
                        article_start,
                        heading_end,
                        section,
                        group_id,
                        "ARTICLE",
                    )
                )
            for item_index, item in enumerate(items):
                item_end = (
                    items[item_index + 1].start()
                    if item_index + 1 < len(items)
                    else body_end
                )
                start = _trimmed_start(text, item.start(), item_end)
                end = _trimmed_end(text, start, item_end)
                if end <= start:
                    continue
                units.append(
                    _unit(
                        text,
                        revision_id,
                        start,
                        end,
                        section,
                        group_id,
                        "ITEM",
                    )
                )
            continue

        if body_end > article_start:
            units.append(
                _unit(
                    text,
                    revision_id,
                    article_start,
                    body_end,
                    section,
                    group_id,
                    "ARTICLE",
                )
            )
    return RuleSourceUnitSet(
        revision_id=revision_id,
        unitization_version=unitization_version,
        units=tuple(units),
    )


def _structure_rule_source_units(
    *,
    revision_id: str,
    text: str,
    structure: Mapping[str, Any],
    structure_sha256: str,
    unitization_version: str,
) -> RuleSourceUnitSet:
    canonical_sha256 = str(
        structure.get("canonical_text_sha256") or ""
    )
    if canonical_sha256 and canonical_sha256 != sha256_text(text):
        raise ValueError("PARSED_STRUCTURE_TEXT_MISMATCH")
    diagnostics = structure.get("diagnostics")
    diagnostic_rows = (
        diagnostics if isinstance(diagnostics, list) else []
    )
    lost_table_ids = {
        str(details.get("table_id") or "")
        for diagnostic in diagnostic_rows
        if isinstance(diagnostic, Mapping)
        and diagnostic.get("code") == "TABLE_RELATION_LOST"
        for details in (diagnostic.get("details"),)
        if isinstance(details, Mapping)
    }
    quality_codes = tuple(
        sorted(
            {
                str(diagnostic.get("code") or "")
                for diagnostic in diagnostic_rows
                if isinstance(diagnostic, Mapping)
                and diagnostic.get("code")
            }
        )
    )
    blocks = structure.get("blocks")
    block_rows = blocks if isinstance(blocks, list) else []
    blocks = sorted(
        (
            block
            for block in block_rows
            if isinstance(block, Mapping)
        ),
        key=lambda block: int(block.get("ordinal") or 0),
    )
    blocks = _coalesce_plain_text_table_blocks(text, blocks)
    body_article_labels = {
        str(block.get("article_label") or "").strip()
        for block in blocks
        if str(block.get("role") or "BODY") == "BODY"
        and str(block.get("article_label") or "").strip()
    }
    units: list[RuleSourceUnit] = []
    for block in blocks:
        role = str(block.get("role") or "BODY")
        kind = str(block.get("kind") or "")
        if kind == "HEADING":
            continue
        article_label = str(block.get("article_label") or "").strip()
        if role != "BODY":
            if (
                role != "CONTEXT"
                or not article_label
                or article_label in body_article_labels
                or not str(block.get("text") or "").startswith(
                    article_label
                )
            ):
                continue
        value = str(block.get("text") or "")
        if not value:
            continue
        start = _utf8_offset_to_character_offset(
            text,
            int(block.get("start_utf8") or 0),
        )
        end = _utf8_offset_to_character_offset(
            text,
            int(block.get("end_utf8") or 0),
        )
        if text[start:end] != value:
            raise ValueError("PARSED_STRUCTURE_BLOCK_SPAN_MISMATCH")
        block_id = str(block.get("block_id") or "")
        section_path = [
            str(part).strip()
            for part in block.get("section_path") or ()
            if str(part).strip()
        ]
        section = " > ".join(section_path) or "招生章程"
        group_key = article_label or f"block:{block_id}"
        group_id = _stable_id("rsg", revision_id, group_key)
        table = block.get("table")
        table_id = (
            str(table.get("table_id") or "")
            if isinstance(table, Mapping)
            else ""
        )
        unit_type = {
            "LIST_ITEM": "ITEM",
            "TABLE_ROW": "TABLE_ROW",
            "PARAGRAPH": "ARTICLE" if article_label else "PARAGRAPH",
        }.get(kind, "PARAGRAPH")
        if unit_type == "TABLE_ROW" and table_id in lost_table_ids:
            unit_type = "PARAGRAPH"
        units.append(
            RuleSourceUnit(
                unit_id=_stable_id(
                    "rsu",
                    revision_id,
                    unit_type,
                    str(start),
                    str(end),
                    sha256_text(value),
                    block_id,
                ),
                clause_group_id=group_id,
                source_section=section,
                start=start,
                end=end,
                text=value,
                text_sha256=sha256_text(value),
                unit_type=unit_type,
                structure_block_id=block_id,
            )
        )
    return RuleSourceUnitSet(
        revision_id=revision_id,
        unitization_version=unitization_version,
        units=tuple(units),
        parse_structure_sha256=(
            structure_sha256 or _digest_json(structure)
        ),
        quality_policy_version=str(
            structure.get("quality_policy_version") or ""
        ),
        quality_codes=quality_codes,
    )


def _coalesce_plain_text_table_blocks(
    text: str,
    blocks: list[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        article_label = str(block.get("article_label") or "").strip()
        if not _plain_text_table_lead(block):
            result.append(block)
            index += 1
            continue
        preface = None
        if result and _plain_text_table_preface(
            result[-1],
            article_label,
        ):
            preface = result.pop()
        run = [preface, block] if preface is not None else [block]
        next_index = index + 1
        while next_index < len(blocks):
            candidate = blocks[next_index]
            if (
                str(candidate.get("role") or "BODY") != "BODY"
                or str(candidate.get("kind") or "") != "PARAGRAPH"
                or str(candidate.get("article_label") or "").strip()
                != article_label
            ):
                break
            run.append(candidate)
            next_index += 1
        if len(run) == 1:
            result.append(block)
            index += 1
            continue
        first = run[0]
        last = run[-1]
        coalesced = dict(first)
        start = _utf8_offset_to_character_offset(
            text,
            int(first.get("start_utf8") or 0),
        )
        end = _utf8_offset_to_character_offset(
            text,
            int(last.get("end_utf8") or 0),
        )
        coalesced["text"] = text[start:end]
        coalesced["end_utf8"] = int(last.get("end_utf8") or 0)
        coalesced["text_sha256"] = sha256_text(str(coalesced["text"]))
        coalesced["coalesced_block_ids"] = [
            str(item.get("block_id") or "")
            for item in run
        ]
        result.append(coalesced)
        index = next_index
    return result


def _plain_text_table_lead(block: Mapping[str, Any]) -> bool:
    article_label = str(block.get("article_label") or "")
    return bool(
        article_label
        and any(
            cue in article_label
            for cue in (
                "如下表",
                "见下表",
                "详见下表",
                "见下表所示",
            )
        )
        and str(block.get("role") or "BODY") == "BODY"
        and str(block.get("kind") or "") == "PARAGRAPH"
    )


def _plain_text_table_preface(
    block: Mapping[str, Any],
    article_label: str,
) -> bool:
    text = str(block.get("text") or "")
    return bool(
        article_label
        and str(block.get("role") or "") == "CONTEXT"
        and str(block.get("kind") or "") == "PARAGRAPH"
        and str(block.get("article_label") or "").strip()
        == article_label
        and text.startswith(article_label)
    )


def _utf8_offset_to_character_offset(
    text: str,
    byte_offset: int,
) -> int:
    if byte_offset < 0:
        raise ValueError("PARSED_STRUCTURE_OFFSET_INVALID")
    encoded = text.encode("utf-8")
    if byte_offset > len(encoded):
        raise ValueError("PARSED_STRUCTURE_OFFSET_INVALID")
    try:
        return len(encoded[:byte_offset].decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError("PARSED_STRUCTURE_OFFSET_INVALID") from exc


def _table_rows(
    *,
    revision_id: str,
    text: str,
    body_start: int,
    body_end: int,
    section: str,
    group_id: str,
) -> list[RuleSourceUnit]:
    rows = []
    offset = body_start
    for line in text[body_start:body_end].splitlines(keepends=True):
        start = offset
        offset += len(line)
        content = line.strip()
        if content.count("|") < 2:
            continue
        relative = line.index(content[0])
        start += relative
        end = start + len(content)
        rows.append(
            _unit(
                text,
                revision_id,
                start,
                end,
                section,
                group_id,
                "TABLE_ROW",
            )
        )
    return rows


def _paragraph_units(
    revision_id: str,
    text: str,
) -> list[RuleSourceUnit]:
    units = []
    for paragraph in re.finditer(r"(?m)(?:^|\n)(?=\S)(.+?)(?=\n\s*\n|\Z)", text):
        start = _trimmed_start(text, paragraph.start(1), paragraph.end(1))
        end = _trimmed_end(text, start, paragraph.end(1))
        if end <= start:
            continue
        group_id = _stable_id("rsg", revision_id, str(start))
        units.append(
            _unit(
                text,
                revision_id,
                start,
                end,
                "招生章程",
                group_id,
                "PARAGRAPH",
            )
        )
    return units


def _unit(
    source_text: str,
    revision_id: str,
    start: int,
    end: int,
    section: str,
    group_id: str,
    unit_type: str,
    *,
    role: str = "BODY",
) -> RuleSourceUnit:
    unit_text = source_text[start:end]
    return RuleSourceUnit(
        unit_id=_stable_id(
            "rsu",
            revision_id,
            unit_type,
            str(start),
            str(end),
            sha256_text(unit_text),
        ),
        clause_group_id=group_id,
        source_section=section,
        start=start,
        end=end,
        text=unit_text,
        text_sha256=sha256_text(unit_text),
        unit_type=unit_type,
        unit_role=role,
    )


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()
    return f"{prefix}_{digest[:24]}"


def _section_path(text: str, article_start: int, article_heading: str) -> str:
    chapter = ""
    for match in _CHAPTER_RE.finditer(text, 0, article_start):
        chapter = match.group(1).strip()
    label = article_heading.splitlines()[0].strip()
    return f"{chapter} > {label}" if chapter else label


def _trimmed_start(text: str, start: int, end: int) -> int:
    while start < end and text[start].isspace():
        start += 1
    return start


def _trimmed_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1].isspace():
        end -= 1
    return end
