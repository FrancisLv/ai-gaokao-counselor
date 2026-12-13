"""Deterministic extraction of physical-exam restrictions from charter text."""
from __future__ import annotations

import hashlib
import re
from typing import Any

from import_rule_extraction_candidates import validate_candidate
from province_adapter import ProvinceAdapter


def _normalized_name(value: str) -> str:
    return re.sub(r"\s+", "", value).replace("（", "(").replace("）", ")")


def _split_major_names(value: str) -> list[str]:
    value = re.sub(
        r"^.*?还包括",
        "",
        value.strip(),
        count=1,
    )
    value = re.split(r"[。；;]", value, maxsplit=1)[0].strip()
    names: list[str] = []
    for item in re.split(r"[、，,]", value):
        name = _normalized_name(item).strip("。；;，,：: ")
        name = re.sub(r"^(?:[0-9]+[.、]|[（(][0-9一二三四五六七八九十]+[）)])", "", name)
        name = re.sub(
            r"(?:类)?专业$",
            lambda match: "类" if "类" in match.group(0) else "",
            name,
        )
        name = re.sub(r"^到", "", name)
        name = name.strip("。；;，,：: ")
        if not name or name == "等":
            continue
        if any(
            marker in name
            for marker in (
                "不能",
                "考生",
                "颜色",
                "显示器",
                "录取",
                "识别",
                "数码",
                "字母",
                "导线",
                "按键",
                "信号灯",
                "几何图形",
                "上述",
                "还包括",
            )
        ):
            continue
        names.append(name)
    return list(dict.fromkeys(names))


def _line_major_names(
    text: str,
    keywords: tuple[str, ...],
    *,
    exclude_keywords: tuple[str, ...] = (),
) -> list[str]:
    names: list[str] = []
    for line in _logical_rule_lines(text):
        line = line.strip()
        if not line or not any(keyword in line for keyword in keywords):
            continue
        if any(keyword in line for keyword in exclude_keywords):
            continue
        if "不能录取" not in line and "不予录取" not in line:
            continue
        patterns = (
            r"(?:不能录取的专业|不予录取的专业)[：:]([^。；;]+?)(?:等专业)?(?=[。；;]|$)",
            r"不能录取(?!的专业|到)([^。；;]+?)(?:专业)?(?=[。；;]|$)",
            r"还包括([^。；;]+?)(?:等专业)?(?=[。；;]|$)",
            r"不能录取到([^。；;]+?)(?:专业)?(?=[。；;]|$)",
        )
        for pattern in patterns:
            for marker in re.finditer(pattern, line):
                names.extend(_split_major_names(marker.group(1)))
    return list(dict.fromkeys(names))


def _logical_rule_lines(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines()]
    logical: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line:
            index += 1
            continue
        if not re.search(
            r"(?:不能录取的专业|不予录取的专业)\s*[：:]\s*$",
            line,
        ):
            logical.append(line)
            index += 1
            continue
        parts = [line]
        next_index = index + 1
        while next_index < len(lines) and len(parts) <= 64:
            continuation = lines[next_index]
            if not continuation:
                next_index += 1
                continue
            if _starts_separate_clause(continuation):
                break
            parts.append(continuation)
            next_index += 1
            if re.search(r"[。；;]$", continuation):
                break
        logical.append("".join(parts))
        index = next_index
    return logical


def _starts_separate_clause(line: str) -> bool:
    if re.match(
        r"^(?:第[一二三四五六七八九十百千零〇两0-9]+条|"
        r"[（(][一二三四五六七八九十百0-9]+[）)]|"
        r"[0-9]{1,3}[.、])",
        line,
    ):
        return True
    return any(
        cue in line
        for cue in (
            "不能录取",
            "不予录取",
            "限招",
            "只招",
            "仅招",
            "色弱",
            "色盲",
            "色觉",
            "视力",
            "听力",
            "身高",
        )
    )


def _plan_aliases(row: dict[str, Any]) -> set[str]:
    name = _normalized_name(str(row.get("major_name") or ""))
    note = _normalized_name(str(row.get("major_note") or ""))
    aliases = {name}
    direction = re.match(r"^\(([^)]+)\)", note)
    if direction:
        direction_name = direction.group(1)
        aliases.add(f"{name}({direction_name})")
        if name.endswith("类"):
            aliases.add(f"{name[:-1]}({direction_name})")
    return aliases


def _contained_majors(row: dict[str, Any]) -> list[str]:
    note = _normalized_name(str(row.get("major_note") or ""))
    contained = re.search(
        r"包含(?:专业)?[：:]?([^）)]*)",
        note,
    )
    if not contained:
        return []
    return [
        re.sub(
            r"(?:[一二三四五六七八九十0-9]+个)?专业方向$",
            "",
            alias,
        )
        for item in re.split(r"[、，,]", contained.group(1))
        if (alias := _normalized_name(item))
    ]


def _matched_plan_rows(
    names: list[str],
    plan_rows: list[dict[str, Any]],
    province_adapter: ProvinceAdapter | None = None,
) -> list[dict[str, Any]]:
    wanted = {
        (
            province_adapter.normalize_major_name(name)
            if province_adapter
            else _normalized_name(name)
        )
        for name in names
    }
    matches = []
    for row in plan_rows:
        aliases = _plan_aliases(row)
        if wanted.intersection(aliases):
            matches.append(row)
            continue
        children = _contained_majors(row)
        if children and all(child in wanted for child in children):
            matches.append(row)
    return matches


def _rule_key(
    condition: str,
    university_id: int,
    application_year: int,
    category: str,
) -> str:
    suffix = hashlib.sha256(category.encode("utf-8")).hexdigest()[:8]
    return f"charter_{condition}_{university_id}_{application_year}_{suffix}"


def _candidates_for_condition(
    *,
    chunk: dict[str, Any],
    plan_rows: list[dict[str, Any]],
    condition: str,
    field_key: str,
    field_value: str,
    names: list[str],
    reason_code: str,
    province_adapter: ProvinceAdapter | None = None,
) -> list[dict[str, Any]]:
    if not names:
        return []
    matched = _matched_plan_rows(names, plan_rows, province_adapter)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in matched:
        category = str(row.get("category") or "")
        if province_adapter:
            category = province_adapter.normalize_category(category) or ""
        if category:
            grouped.setdefault(category, []).append(row)
    rows = []
    for category in sorted(grouped):
        codes = sorted(
            {
                str(row.get("major_code") or "")
                for row in grouped[category]
                if str(row.get("major_code") or "")
            },
            key=lambda value: (
                0,
                int(value),
            )
            if value.isdigit()
            else (1, value),
        )
        if not codes:
            continue
        rule = {
            "rule_key": _rule_key(
                condition,
                int(chunk["university_id"]),
                int(chunk["application_year"]),
                category,
            ),
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": {
                "province": str(chunk["province"]),
                "application_year": int(chunk["application_year"]),
                "category": category,
                "batch": (
                    province_adapter.normalize_batch(str(chunk["batch"]))
                    if province_adapter
                    else str(chunk["batch"])
                ),
                "university_id": int(chunk["university_id"]),
                "major_codes": codes,
            },
            "required_profile_fields": [field_key],
            "expression": {
                "op": "EQ",
                "field": field_key,
                "value": field_value,
            },
            "reason_code": reason_code,
        }
        rows.append(
            validate_candidate(
                {
                    "doc_id": chunk["doc_id"],
                    "chunk_id": chunk.get("chunk_id"),
                    "source_unit_id": chunk.get("source_unit_id"),
                    "source_section": chunk.get("section_path") or "",
                    "source_text": chunk["text"],
                    "clause_classification": "HARD_REQUIREMENT",
                    "normalized_rule": rule,
                    "compile_status": "PENDING",
                },
                plan_rows=plan_rows,
            )
        )
        rows[-1]["source_priority"] = 0
    return rows


def derive_physical_restriction_candidates(
    *,
    chunk: dict[str, Any],
    plan_rows: list[dict[str, Any]],
    province_adapter: ProvinceAdapter | None = None,
    analysis_text: str = "",
) -> list[dict[str, Any]]:
    text = analysis_text or str(chunk["text"])
    color_identification_exclusions = ("不能准确识别", "显示器")
    weak_names = _line_major_names(
        text,
        ("色弱", "轻度色觉异常"),
        exclude_keywords=(
            *color_identification_exclusions,
            "俗称色盲",
            "色觉异常II度",
            "色觉异常Ⅱ度",
        ),
    )
    blind_extra = _line_major_names(
        text,
        ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
        exclude_keywords=(
            *color_identification_exclusions,
            "俗称色弱",
        ),
    )
    blind_names = list(dict.fromkeys([*weak_names, *blind_extra]))
    discrimination_extra = _line_major_names(
        text,
        ("不能准确识别", "不能准确在显示器上识别"),
    )
    discrimination_names = list(
        dict.fromkeys(
            [*weak_names, *blind_names, *discrimination_extra]
        )
    )
    candidates = []
    candidates.extend(
        _candidates_for_condition(
            chunk=chunk,
            plan_rows=plan_rows,
            condition="color_weak",
            field_key="physical_exam.color_vision",
            field_value="COLOR_WEAK",
            names=weak_names,
            reason_code="COLOR_WEAK_RESTRICTED_MAJOR",
            province_adapter=province_adapter,
        )
    )
    if blind_extra:
        candidates.extend(
            _candidates_for_condition(
                chunk=chunk,
                plan_rows=plan_rows,
                condition="color_blind",
                field_key="physical_exam.color_vision",
                field_value="COLOR_BLIND",
                names=blind_names,
                reason_code="COLOR_BLIND_RESTRICTED_MAJOR",
                province_adapter=province_adapter,
            )
        )
    if discrimination_extra:
        candidates.extend(
            _candidates_for_condition(
                chunk=chunk,
                plan_rows=plan_rows,
                condition="color_discrimination",
                field_key="physical_exam.color_discrimination",
                field_value="IMPAIRED",
                names=discrimination_names,
                reason_code="COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
                province_adapter=province_adapter,
            )
        )
    return candidates
