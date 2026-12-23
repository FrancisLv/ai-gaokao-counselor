"""Deterministically enumerate immutable rule-source units from charter text."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from canonical_json import sha256_json


UNITIZATION_VERSION = "source-units-v5"
HARD_CUE_INVENTORY_VERSION = "hard-cues-v5"
HARD_CUE_STRENGTH_BLOCKING = "BLOCKING"
HARD_CUE_STRENGTH_HINT = "HINT"
GRADED_HARD_CUE_INVENTORY_VERSIONS = frozenset({"hard-cues-v5"})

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
_CONVENTIONAL_ARTICLE_LABEL_RE = re.compile(
    r"^[0-9]{1,3}[.．、](?:\s|$)"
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
        re.compile(r"色弱|色盲|色觉|视力|听力|身高|体检|不宜就读"),
    ),
    ("GENDER", re.compile(r"性别|男生|女生|男性|女性")),
    ("GRADUATE_STATUS", re.compile(r"应届|往届|毕业")),
    (
        "SPECIAL_PLAN",
        re.compile(r"定向就业|专项计划|中外合作|特殊类型"),
    ),
)
_EXPLICIT_ELIGIBILITY_RESTRICTION = re.compile(
    r"不得(?:报考|录取|招收|申请|接收)|不予(?:录取|招收)|"
    r"不能(?:录取|报考)|不招(?:收)?|不录取|不接受|"
    r"限报|限招|只招(?:收)?|仅招(?:收)?|"
    r"只录取|仅录取|仅限|只限|"
    r"限(?:应届|往届|男生|女生|男性|女性)|"
    r"(?:须|必须)(?:为|是|符合|达到|具备)"
)
_PLAN_BACKED_SUBJECT_RE = re.compile(
    r"选考科目要求|选科要求|均须选考|必须选考|"
    r"(?:首选(?:物理|历史)|再选(?:化学|生物|思想政治|地理))|"
    r"(?:物理类|历史类).{0,8}(?:限招|仅招|只招)"
)
_PLAN_BACKED_MAJOR_HEADERS = (
    "招生专业目录",
    "专业名称",
    "专业（类）",
)
_PLAN_BACKED_SUBJECT_HEADERS = (
    "选考科目要求",
    "选科要求",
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
    excluded_plan_backed_subject_units: int = 0
    parse_structure_sha256: str = ""
    quality_policy_version: str = ""
    quality_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class HardCueHit:
    unit_id: str
    cue_kind: str
    matched_text: str
    strength: str = HARD_CUE_STRENGTH_BLOCKING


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
                        strength=_hard_cue_strength(
                            cue_kind,
                            unit.text,
                            match.group(0),
                            version=version,
                        ),
                    )
                )
    return HardCueInventory(
        version=version,
        hits=tuple(hits),
    )


def _hard_cue_strength(
    cue_kind: str,
    unit_text: str,
    matched_text: str,
    *,
    version: str,
) -> str:
    if not supports_graded_hard_cues(version):
        return HARD_CUE_STRENGTH_BLOCKING
    if cue_kind in {"PROHIBITION", "SCORE_THRESHOLD"}:
        return HARD_CUE_STRENGTH_BLOCKING
    if cue_kind in {"LIMITED_ENROLLMENT", "PHYSICAL_EXAM"}:
        return (
            HARD_CUE_STRENGTH_HINT
            if matched_text in {"退档", "体检"}
            else HARD_CUE_STRENGTH_BLOCKING
        )
    if cue_kind in {
        "GRADUATE_STATUS",
        "GENDER",
        "SPECIAL_PLAN",
    }:
        return (
            HARD_CUE_STRENGTH_BLOCKING
            if _EXPLICIT_ELIGIBILITY_RESTRICTION.search(unit_text)
            else HARD_CUE_STRENGTH_HINT
        )
    return HARD_CUE_STRENGTH_BLOCKING


def supports_graded_hard_cues(version: str) -> bool:
    return version in GRADED_HARD_CUE_INVENTORY_VERSIONS


def _text_has_hard_cue(value: str) -> bool:
    return any(pattern.search(value) for _kind, pattern in _HARD_CUE_PATTERNS)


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
            "excluded_plan_backed_subject_units": (
                unit_set.excluded_plan_backed_subject_units
            ),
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
        paragraph_units = _paragraph_units(revision_id, text)
        filtered_paragraph_units = tuple(
            unit
            for unit in paragraph_units
            if not _is_plan_backed_subject_only_text(unit.text)
        )
        return RuleSourceUnitSet(
            revision_id=revision_id,
            unitization_version=unitization_version,
            units=filtered_paragraph_units,
            excluded_plan_backed_subject_units=(
                len(paragraph_units) - len(filtered_paragraph_units)
            ),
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
    filtered_units = tuple(
        unit
        for unit in units
        if not _is_plan_backed_subject_only_text(unit.text)
    )
    return RuleSourceUnitSet(
        revision_id=revision_id,
        unitization_version=unitization_version,
        units=filtered_units,
        excluded_plan_backed_subject_units=(
            len(units) - len(filtered_units)
        ),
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
    blocks = _infer_plain_text_major_tables(text, blocks)
    blocks = _coalesce_plain_text_table_blocks(text, blocks)
    blocks = _split_independently_scoped_semicolon_blocks(text, blocks)
    plan_backed_table_ids = _plan_backed_subject_table_ids(blocks)
    body_article_labels = {
        str(block.get("article_label") or "").strip()
        for block in blocks
        if str(block.get("role") or "BODY") == "BODY"
        and str(block.get("article_label") or "").strip()
    }
    units: list[RuleSourceUnit] = []
    excluded_plan_backed_subject_units = 0
    in_attachment_rule_block = False
    for block in blocks:
        role = str(block.get("role") or "BODY")
        kind = str(block.get("kind") or "")
        if kind == "HEADING":
            continue
        article_label = str(block.get("article_label") or "").strip()
        value = str(block.get("text") or "")
        if not value:
            continue
        if (
            role == "CONTEXT"
            and not article_label
            and _text_has_hard_cue(value)
        ):
            in_attachment_rule_block = True
        if role != "BODY":
            article_context = (
                role == "CONTEXT"
                and article_label
                and article_label not in body_article_labels
                and value.startswith(article_label)
            )
            if not article_context and not (
                role == "CONTEXT" and in_attachment_rule_block
            ):
                continue
        elif in_attachment_rule_block:
            in_attachment_rule_block = False
        table = block.get("table")
        table_id = (
            str(table.get("table_id") or "")
            if isinstance(table, Mapping)
            else ""
        )
        if table_id in plan_backed_table_ids:
            table_cells = _plan_backed_table_cells(block)
            is_header = bool(
                table.get("header")
                if isinstance(table, Mapping)
                else False
            )
            if (
                is_header
                or _plan_backed_table_row_out_of_v1_scope(table_cells)
                or not _table_row_has_non_subject_hard_cue(table_cells)
            ):
                excluded_plan_backed_subject_units += 1
                continue
        if _is_plan_backed_subject_only_text(value):
            excluded_plan_backed_subject_units += 1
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
        unit_type = {
            "LIST_ITEM": "ITEM",
            "TABLE_ROW": "TABLE_ROW",
            "PARAGRAPH": "ARTICLE" if article_label else "PARAGRAPH",
        }.get(kind, "PARAGRAPH")
        if unit_type == "TABLE_ROW" and table_id in lost_table_ids:
            unit_type = "PARAGRAPH"
        group_key = article_label or f"block:{block_id}"
        if article_label and _CONVENTIONAL_ARTICLE_LABEL_RE.match(
            article_label
        ):
            group_key = f"{section}\x00{article_label}"
        if unit_type == "TABLE_ROW" and table_id and not article_label:
            group_key = f"table:{table_id}"
        group_id = _stable_id("rsg", revision_id, group_key)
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
        excluded_plan_backed_subject_units=(
            excluded_plan_backed_subject_units
        ),
        parse_structure_sha256=(
            structure_sha256 or _digest_json(structure)
        ),
        quality_policy_version=str(
            structure.get("quality_policy_version") or ""
        ),
        quality_codes=quality_codes,
    )


def _plan_backed_subject_table_ids(
    blocks: list[Mapping[str, Any]],
) -> set[str]:
    table_ids: set[str] = set()
    for block in blocks:
        if str(block.get("kind") or "") != "TABLE_ROW":
            continue
        table = block.get("table")
        if not isinstance(table, Mapping):
            continue
        cells = _plan_backed_table_cells(block)
        if (
            any(
                cell.strip() == "专业"
                or any(
                    alias in cell
                    for alias in _PLAN_BACKED_MAJOR_HEADERS
                )
                for cell in cells
            )
            and any(
                any(
                    alias in cell
                    for alias in _PLAN_BACKED_SUBJECT_HEADERS
                )
                for cell in cells
            )
        ):
            table_ids.add(str(table.get("table_id") or ""))
    return table_ids


def _split_independently_scoped_semicolon_blocks(
    text: str,
    blocks: list[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = []
    for block in blocks:
        value = str(block.get("text") or "")
        if (
            str(block.get("kind") or "") != "PARAGRAPH"
            or not any(marker in value for marker in ("；", ";"))
        ):
            result.append(block)
            continue
        base_start = _utf8_offset_to_character_offset(
            text,
            int(block.get("start_utf8") or 0),
        )
        base_end = _utf8_offset_to_character_offset(
            text,
            int(block.get("end_utf8") or 0),
        )
        if text[base_start:base_end] != value:
            result.append(block)
            continue
        segments: list[str] = []
        start = 0
        for separator in re.finditer(r"[；;]", value):
            segment = value[start : separator.start()].strip()
            if segment:
                segments.append(segment)
            start = separator.end()
        final = value[start:].strip()
        if final:
            segments.append(final)
        scoped = [
            segment
            for segment in segments
            if _independently_scoped_requirement(segment)
        ]
        if len(scoped) < 2:
            result.append(block)
            continue
        cursor = base_start
        for index, segment in enumerate(segments):
            segment_start = text.find(segment, cursor, base_end)
            if segment_start < 0:
                result.append(block)
                segments = []
                break
            segment_end = segment_start + len(segment)
            split = dict(block)
            split.update(
                {
                    "block_id": "pblk_" + sha256_text(
                        f"{block.get('block_id')}\x00{index}\x00"
                        f"{segment_start}\x00{segment}"
                    )[:24],
                    "text": segment,
                    "start_utf8": len(
                        text[:segment_start].encode("utf-8")
                    ),
                    "end_utf8": len(
                        text[:segment_end].encode("utf-8")
                    ),
                    "text_sha256": sha256_text(segment),
                    "role": "BODY",
                    "table": None,
                }
            )
            result.append(split)
            cursor = segment_end
    return result


def _independently_scoped_requirement(value: str) -> bool:
    return bool(
        "专业" in value
        and re.search(
            r"(?:报考|仅限|限招|招收).{0,80}"
            r"(?:必须|需|须|限|只|不得|不予|退档|慎重)",
            value,
        )
    )


def _plan_backed_table_cells(
    block: Mapping[str, Any],
) -> list[str]:
    table = block.get("table")
    cells = table.get("cells") if isinstance(table, Mapping) else None
    if isinstance(cells, list):
        values = [
            str(cell.get("text") or "").strip()
            for cell in cells
            if isinstance(cell, Mapping)
        ]
        if any(values):
            return values
    text = str(block.get("text") or "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) == 1 and lines[0].startswith("|"):
        return [
            value.strip()
            for value in lines[0].strip().strip("|").split("|")
        ]
    return lines


def _is_plan_backed_subject_only_text(value: str) -> bool:
    if not _PLAN_BACKED_SUBJECT_RE.search(value):
        return False
    return not any(
        pattern.search(value)
        for _, pattern in _HARD_CUE_PATTERNS
    )


def _plan_backed_table_row_out_of_v1_scope(
    cells: list[str],
) -> bool:
    value = "\n".join(cells)
    return any(
        marker in value
        for marker in (
            "职高对口",
            "艺术文",
            "艺术理",
            "体育类",
            "中外合作办学",
            "国家专项",
            "地方专项",
            "高校专项",
        )
    )


def _table_row_has_non_subject_hard_cue(
    cells: list[str],
) -> bool:
    value = "\n".join(cells)
    return any(
        pattern.search(value)
        for _, pattern in _HARD_CUE_PATTERNS
    )


def _infer_plain_text_major_tables(
    text: str,
    blocks: list[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    result: list[Mapping[str, Any]] = []
    index = 0
    while index < len(blocks):
        width, data_start, ok = _plain_text_major_table_header(
            blocks,
            index,
        )
        if (
            not ok
            or not result
            or not _plain_text_major_table_title(
                str(result[-1].get("text") or "")
            )
        ):
            result.append(blocks[index])
            index += 1
            continue
        next_index = data_start
        row_blocks: list[list[Mapping[str, Any]]] = []
        while next_index < len(blocks):
            span = _plain_text_table_row_span(
                blocks,
                next_index,
                width,
            )
            if (
                span < 3
                or next_index + span > len(blocks)
                or not _plain_text_table_row_cells(
                    blocks[next_index : next_index + span]
                )
            ):
                break
            row_blocks.append(
                blocks[next_index : next_index + span]
            )
            next_index += span
        if not row_blocks:
            result.append(blocks[index])
            index += 1
            continue
        title = dict(result.pop())
        title_text = str(title.get("text") or "")
        title.update(
            {
                "kind": "HEADING",
                "role": "CONTEXT",
                "article_label": "",
                "section_path": [title_text],
                "table": None,
            }
        )
        result.append(title)
        table_id = "table_plain_" + sha256_text(
            title_text
            + "\x00"
            + " | ".join(
                str(block.get("text") or "")
                for block in blocks[index : index + width]
            )
        )[:24]
        result.append(
            _plain_text_table_row_block(
                text,
                table_id,
                0,
                True,
                title_text,
                blocks[index : index + width],
            )
        )
        for row_index, row in enumerate(row_blocks, start=1):
            result.append(
                _plain_text_table_row_block(
                    text,
                    table_id,
                    row_index,
                    False,
                    title_text,
                    row,
                )
            )
        index = next_index
    return result


def _plain_text_major_table_header(
    blocks: list[Mapping[str, Any]],
    start: int,
) -> tuple[int, int, bool]:
    if start >= len(blocks):
        return 0, 0, False
    first = str(blocks[start].get("text") or "").strip()
    data_start = -1
    if first == "序号":
        for index in range(start + 1, min(start + 13, len(blocks))):
            if _plain_text_table_index(
                str(blocks[index].get("text") or "")
            ):
                data_start = index
                break
    elif (
        first == "专业"
        or "专业名称" in first
        or "招生专业目录" in first
    ):
        for index in range(start + 1, min(start + 13, len(blocks))):
            if "备注" in str(blocks[index].get("text") or ""):
                data_start = index + 1
                break
    if data_start < 0:
        return 0, 0, False
    width = data_start - start
    if width < 3 or width > 12:
        return 0, 0, False
    major_index = -1
    subject_index = -1
    for index in range(start, data_start):
        value = str(blocks[index].get("text") or "")
        if (
            value.strip() == "专业"
            or "招生专业目录" in value
            or "专业名称" in value
            or "专业（类）" in value
        ):
            major_index = index - start
        elif "选考科目要求" in value or "选科要求" in value:
            subject_index = index - start
    if major_index < 0 or subject_index < 0:
        return 0, 0, False
    return width, data_start, True


def _plain_text_major_table_title(value: str) -> bool:
    text = value.strip()
    if text in {"附件", "附表"} or text.startswith(
        ("附件：", "附表：")
    ):
        return True
    return (
        len(text) <= 120
        and "专业" in text
        and ("一览表" in text or text.endswith("表"))
    )


def _plain_text_table_row_cells(
    cells: list[Mapping[str, Any]],
) -> bool:
    if not cells:
        return False
    first = str(cells[0].get("text") or "").strip()
    return bool(first) and len(first) <= 80 and not any(
        marker in first for marker in ("。", "；", ";")
    )


def _plain_text_table_row_span(
    blocks: list[Mapping[str, Any]],
    start: int,
    width: int,
) -> int:
    if width <= 3 or start + width - 1 >= len(blocks):
        return min(width, len(blocks) - start)
    if str(blocks[start].get("text") or "").strip() == "职高对口":
        return width - 1
    candidate = str(blocks[start + width - 1].get("text") or "")
    if _plain_text_table_note(candidate):
        return width
    if (
        start + width < len(blocks)
        and not _plain_text_table_subject_value(candidate)
        and _plain_text_table_subject_value(
            str(blocks[start + width].get("text") or "")
        )
    ):
        return width - 1
    return width


def _plain_text_table_note(value: str) -> bool:
    text = value.strip()
    return any(
        marker in text
        for marker in (
            "只招",
            "仅招",
            "限招",
            "面向",
            "备注",
            "须",
            "需",
            "要求",
        )
    )


def _plain_text_table_subject_value(value: str) -> bool:
    text = value.strip()
    if text in {
        "物理",
        "历史",
        "化学",
        "生物",
        "政治",
        "思想政治",
        "地理",
        "职高对口",
    }:
        return True
    return (
        any(marker in text for marker in ("选考", "选科", "不提科目"))
        or text.startswith(
            (
                "物理+",
                "历史+",
                "化学+",
                "生物+",
                "政治+",
                "思想政治+",
                "地理+",
            )
        )
    )


def _plain_text_table_index(value: str) -> bool:
    text = value.strip()
    return bool(text) and text.isascii() and text.isdigit()


def _plain_text_table_row_block(
    text: str,
    table_id: str,
    row_index: int,
    header: bool,
    section: str,
    cells: list[Mapping[str, Any]],
) -> dict[str, Any]:
    start_utf8 = int(cells[0].get("start_utf8") or 0)
    end_utf8 = int(cells[-1].get("end_utf8") or 0)
    start = _utf8_offset_to_character_offset(text, start_utf8)
    end = _utf8_offset_to_character_offset(text, end_utf8)
    value = text[start:end]
    cell_values = [
        str(cell.get("text") or "").strip()
        for cell in cells
    ]
    return {
        "block_id": "pblk_" + sha256_text(
            f"{table_id}\x00{row_index}\x00{value}"
        )[:24],
        "ordinal": int(cells[0].get("ordinal") or 0),
        "kind": "TABLE_ROW",
        "role": "BODY",
        "section_path": [section],
        "article_label": "",
        "text": value,
        "start_utf8": start_utf8,
        "end_utf8": end_utf8,
        "text_sha256": sha256_text(value),
        "locator": {},
        "table": {
            "table_id": table_id,
            "row_index": row_index,
            "header": header,
            "cells": [
                {
                    "column_index": cell_index,
                    "row_span": 1,
                    "column_span": 1,
                    "text": cell_value,
                    "start_utf8": 0,
                    "end_utf8": 0,
                }
                for cell_index, cell_value in enumerate(cell_values)
            ],
        },
    }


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
