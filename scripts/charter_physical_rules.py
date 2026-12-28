"""Deterministic extraction of physical-exam restrictions from charter text."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from import_rule_extraction_candidates import validate_candidate
from province_adapter import ProvinceAdapter


def _normalized_name(value: str) -> str:
    return re.sub(r"\s+", "", value).replace("（", "(").replace("）", ")")


def _exact_source_substring(text: str, expected: str) -> str:
    if expected and expected in text:
        return expected
    positions = [
        (index, character)
        for index, character in enumerate(text)
        if not character.isspace()
    ]
    expected_characters = [
        character for character in expected if not character.isspace()
    ]
    if not expected_characters:
        return ""
    last_start = len(positions) - len(expected_characters)
    for start in range(last_start + 1):
        if all(
            positions[start + offset][1] == character
            for offset, character in enumerate(expected_characters)
        ):
            start_index = positions[start][0]
            end_index = positions[
                start + len(expected_characters) - 1
            ][0] + 1
            return text[start_index:end_index]
    return ""


_MAJOR_ITEM_PREFIX_RE = re.compile(
    r"^(?:[0-9]+[.、]|[（(][0-9一二三四五六七八九十]+[）)])"
)
_NON_MEMBER_QUALIFIER_RE = re.compile(
    r"^(?:师范|非师范|中外合作办学|中外合作|艺术专业|"
    r"定向(?:就业)?|公费师范(?:生)?|优师计划|预科?)$"
)
_MAJOR_SCOPE_FORBIDDEN_MARKERS = (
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
_POSITIVE_COLOR_REQUIREMENT_RE = re.compile(
    r"(?:要求|须|需|应当|应该|必须)\s*"
    r"(?:无色盲色弱|无色弱色盲|无色盲|无色弱|能准确识别)"
)


def _balanced_major_brackets(value: str) -> bool:
    round_depth = 0
    square_depth = 0
    for character in value:
        if character == "(":
            round_depth += 1
        elif character == ")":
            round_depth -= 1
            if round_depth < 0:
                return False
        elif character == "[":
            square_depth += 1
        elif character == "]":
            square_depth -= 1
            if square_depth < 0:
                return False
    return round_depth == 0 and square_depth == 0


def _split_top_level_major_items(
    value: str,
    *,
    delimiters: str = "、，,；;",
) -> list[str]:
    normalized = _normalized_name(value)
    items: list[str] = []
    current: list[str] = []
    round_depth = 0
    square_depth = 0
    for character in normalized:
        if character == "(":
            round_depth += 1
        elif character == ")" and round_depth > 0:
            round_depth -= 1
        elif character == "[":
            square_depth += 1
        elif character == "]" and square_depth > 0:
            square_depth -= 1
        if (
            character in delimiters
            and round_depth == 0
            and square_depth == 0
        ):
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


def _clean_major_selector(value: str) -> str:
    name = _normalized_name(value).strip("。；;，,：: ")
    name = _MAJOR_ITEM_PREFIX_RE.sub("", name).strip()
    name = re.sub(r"^包含(?:专业)?[：:]?", "", name).strip()
    if name.endswith("类专业"):
        name = name[:-2]
    elif name.endswith(("等专业", "各专业")):
        name = name[:-3]
    elif name.endswith("专业"):
        name = name[:-2]
    if name.endswith(("等", "各")):
        name = name[:-1]
    name = re.sub(r"^到", "", name)
    return name.strip("。；;，,：: ")


def _packed_class_members(name: str) -> list[str]:
    """Return members from ``某类（甲、乙）`` without considering qualifiers."""
    if not name.endswith(")") or not _balanced_major_brackets(name):
        return []
    depth = 0
    opening = -1
    for index in range(len(name) - 1, -1, -1):
        character = name[index]
        if character == ")":
            depth += 1
        elif character == "(":
            depth -= 1
            if depth == 0:
                opening = index
                break
    if opening <= 0 or not name[:opening].endswith("类"):
        return []
    if re.search(
        r"(?:试验班|实验班|书院)类?$",
        name[:opening],
    ):
        return []
    inner = name[opening + 1 : -1]
    members: list[str] = []
    for raw_member in _split_top_level_major_items(inner):
        member = _clean_major_selector(raw_member)
        if (
            not member
            or _NON_MEMBER_QUALIFIER_RE.fullmatch(member)
            or any(
                marker in member
                for marker in _MAJOR_SCOPE_FORBIDDEN_MARKERS
            )
        ):
            continue
        if member not in members:
            members.append(member)
    return members


def _strip_top_level_scope_intro(value: str) -> str:
    normalized = _normalized_name(value)
    round_depth = 0
    square_depth = 0
    markers = ("还包括", "还包含", "包含")
    for index, character in enumerate(normalized):
        if character == "(":
            round_depth += 1
            continue
        if character == ")" and round_depth > 0:
            round_depth -= 1
            continue
        if character == "[":
            square_depth += 1
            continue
        if character == "]" and square_depth > 0:
            square_depth -= 1
            continue
        if round_depth or square_depth:
            continue
        for marker in markers:
            if normalized.startswith(marker, index):
                return normalized[index + len(marker) :]
    return normalized


def _split_major_names(value: str) -> list[str]:
    value = _strip_top_level_scope_intro(value.strip())
    value = re.split(r"。", value, maxsplit=1)[0].strip()
    names: list[str] = []
    pending = _split_top_level_major_items(value)
    while pending:
        item = pending.pop(0)
        name = _clean_major_selector(item)
        if not name or name == "等":
            continue
        if not _balanced_major_brackets(name):
            continue
        members = _packed_class_members(name)
        if members:
            pending[0:0] = members
            continue
        if any(
            marker in name
            for marker in _MAJOR_SCOPE_FORBIDDEN_MARKERS
        ):
            continue
        if name not in names:
            names.append(name)
    return list(dict.fromkeys(names))


def _major_selector_is_well_formed(value: str) -> bool:
    name = _normalized_name(value).strip("。；;，,：: ")
    if not name or name in {"等", "各"}:
        return False
    if not _balanced_major_brackets(name):
        return False
    if name.endswith(("等", "各")):
        return False
    if any(
        marker in name
        for marker in _MAJOR_SCOPE_FORBIDDEN_MARKERS
    ):
        return False
    return len(_split_top_level_major_items(name)) == 1


def _parse_explicit_all_major_complement(
    text: str,
    start: int,
) -> tuple[tuple[str, ...], int] | None:
    round_depth = 0
    square_depth = 0
    cursor = start + 1
    while cursor < len(text):
        character = text[cursor]
        if character == "(":
            round_depth += 1
        elif character == ")":
            if round_depth > 0:
                round_depth -= 1
        elif character == "[":
            square_depth += 1
        elif character == "]":
            if square_depth > 0:
                square_depth -= 1
        if (
            character in "。；;"
            and round_depth == 0
            and square_depth == 0
        ):
            return None
        if (
            character == "外"
            and round_depth == 0
            and square_depth == 0
        ):
            excluded_text = text[start + 1 : cursor]
            if "专业" not in excluded_text:
                return None
            after = cursor + 1
            while (
                after < len(text)
                and text[after] in "，, \t"
            ):
                after += 1
            universal = re.match(
                r"(?:其余|其他|其它)(?:各|所有|全部)?"
                r"(?:招生)?专业",
                text[after:],
            )
            if universal is None:
                return None
            if excluded_text.endswith("以"):
                excluded_text = excluded_text[:-1]
            exclusions = tuple(_split_major_names(excluded_text))
            if not exclusions:
                return None
            return exclusions, after + universal.end()
        cursor += 1
    return None


def explicit_all_major_complement_groups(
    text: str,
) -> tuple[tuple[str, ...], ...]:
    normalized = _normalized_name(str(text or ""))
    if "除" not in normalized:
        return ()
    groups: list[tuple[str, ...]] = []
    round_depth = 0
    square_depth = 0
    index = 0
    while index < len(normalized):
        character = normalized[index]
        if character == "(":
            round_depth += 1
        elif character == ")":
            if round_depth > 0:
                round_depth -= 1
        elif character == "[":
            square_depth += 1
        elif character == "]":
            if square_depth > 0:
                square_depth -= 1
        if (
            character == "除"
            and round_depth == 0
            and square_depth == 0
        ):
            parsed = _parse_explicit_all_major_complement(
                normalized,
                index,
            )
            if parsed is not None:
                exclusions, end = parsed
                if exclusions not in groups:
                    groups.append(exclusions)
                index = end
                continue
        index += 1
    return tuple(groups)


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
        has_restriction_wording = any(
            marker in line
            for marker in (
                "不能录取",
                "不予录取",
                "不招收",
                "不录取",
            )
        )
        requirement_matches = list(
            _POSITIVE_COLOR_REQUIREMENT_RE.finditer(line)
        )
        if not has_restriction_wording and not requirement_matches:
            continue
        for marker in requirement_matches:
            prefix = line[: marker.start()].strip()
            if "专业" not in prefix:
                continue
            prefix = re.sub(
                r"^(?:所有|全部)(?:招生)?",
                "",
                prefix,
            ).strip()
            names.extend(_split_major_names(prefix))
        patterns = (
            r"(?:不能录取的专业|不予录取的专业)"
            r"[：:，,]\s*(?:包含|还包括|还包含)?\s*"
            r"(?!除)([^。]+?)(?:等专业)?(?=[。]|$)",
            r"(?:不能录取|不予录取)(?!的专业|到)"
            r"[：:，,]?\s*(?:包含|还包括|还包含)?\s*"
            r"(?!除)([^。]+?)(?:等专业)?(?=[。]|$)",
            r"(?:还包括|还包含|包含)[：:]?\s*"
            r"([^。]+?)(?:等专业)?(?=[。]|$)",
            r"不能录取到([^。]+?)(?:等专业)?(?=[。]|$)",
        )
        for pattern in patterns:
            for marker in re.finditer(pattern, line):
                names.extend(_split_major_names(marker.group(1)))
        if "不招收" in line or "不录取" in line:
            for marker in re.finditer(
                r"(?:^|[。；;])\s*"
                r"(?:[0-9]{1,3}[.、]|"
                r"[（(][0-9一二三四五六七八九十百]+[）)])?\s*"
                r"([^。；;]+?)(?:专业)?(?:不招收|不录取)",
                line,
            ):
                comma_parts = _split_top_level_major_items(
                    marker.group(1),
                    delimiters="，,",
                )
                raw_names = (
                    comma_parts[-1] if comma_parts else ""
                )
                names.extend(_split_major_names(raw_names))
    return list(dict.fromkeys(names))


def _logical_rule_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        segments = [
            segment.strip()
            for segment in re.findall(r".+?(?:[。；;]|$)", stripped)
            if segment.strip()
        ]
        for segment in segments:
            previous = lines[-1] if lines else ""
            continues_named_scope = bool(
                re.search(
                    r"(?:不能录取的专业|不予录取的专业)\s*[：:]",
                    previous,
                )
                and not _starts_separate_clause(segment)
            )
            if (
                lines
                and (
                    (
                        lines[-1].endswith(("专业；", "专业;"))
                        and re.match(
                            r"^(?:除|还包括|还包含)",
                            segment,
                        )
                    )
                    or continues_named_scope
                )
            ):
                lines[-1] += segment
            else:
                lines.append(segment)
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


def _condition_line(text: str, markers: tuple[str, ...]) -> str:
    for line in _logical_rule_lines(text):
        if any(marker in line for marker in markers):
            return line
    return ""


def _inheritance_reference(
    line: str,
    inherited_markers: tuple[str, ...],
) -> str:
    if not line:
        return ""
    for match in re.finditer(
        r"除(?P<reference>[^。；;]{1,120}?)(?:外|，还包括|,还包括)",
        line,
    ):
        reference = match.group("reference").strip()
        if any(marker in reference for marker in inherited_markers):
            return reference
    return ""


def _color_scope_inheritance(
    text: str,
) -> tuple[str, str, str]:
    blind_line = _condition_line(
        text,
        ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
    )
    discrimination_line = _condition_line(
        text,
        ("不能准确识别", "不能准确在显示器上识别"),
    )
    return (
        _inheritance_reference(
            blind_line,
            ("色弱", "轻度色觉异常"),
        ),
        _inheritance_reference(
            discrimination_line,
            ("色弱", "轻度色觉异常"),
        ),
        _inheritance_reference(
            discrimination_line,
            ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
        ),
    )


def primary_color_condition_values(text: str) -> tuple[str, ...]:
    """Return color conditions owned by this unit, excluding references."""
    without_inheritance = re.sub(
        r"除[^。；;]{1,180}?外",
        "",
        str(text or ""),
    )
    values = []
    if re.search(r"色弱|轻度色觉异常", without_inheritance):
        values.append("COLOR_WEAK")
    if re.search(
        r"色盲|色觉异常II度|色觉异常Ⅱ度",
        without_inheritance,
    ):
        values.append("COLOR_BLIND")
    if re.search(r"不能准确识别|能准确识别|显示器", without_inheritance):
        values.append("IMPAIRED")
    return tuple(values)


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
    marker = re.search(r"包含(?:专业)?[：:]?", note)
    if marker is None:
        return []
    start = marker.end()
    round_depth = 0
    square_depth = 0
    content_end = len(note)
    for index in range(start, len(note)):
        character = note[index]
        if character == "(":
            round_depth += 1
        elif character == ")":
            if round_depth == 0 and square_depth == 0:
                content_end = index
                break
            round_depth -= 1
        elif character == "[":
            square_depth += 1
        elif character == "]":
            square_depth -= 1
    names: list[str] = []
    for raw_item in _split_top_level_major_items(
        note[start:content_end]
    ):
        name = _clean_major_selector(raw_item)
        name = re.sub(
            r"(?:[一二三四五六七八九十0-9]+个)?专业方向$",
            "",
            name,
        )
        if name and name not in names:
            names.append(name)
    return names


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
    inherited_names: list[str] = (),
    inheritance_reference: str = "",
    reason_code: str,
    province_adapter: ProvinceAdapter | None = None,
) -> list[dict[str, Any]]:
    if not names:
        return []
    contexts: list[tuple[str, list[str]]] = []
    if plan_rows:
        matched = _matched_plan_rows(
            names,
            plan_rows,
            province_adapter,
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in matched:
            category = str(row.get("category") or "")
            if province_adapter:
                category = (
                    province_adapter.normalize_category(category)
                    or ""
                )
            if category:
                grouped.setdefault(category, []).append(row)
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
            if codes:
                contexts.append((category, codes))
    else:
        # School-level extraction keeps only source-level major scope.
        # Province/category/code binding happens in rule-set projection.
        contexts.append(("", []))

    rows = []
    for category, codes in contexts:
        scope: dict[str, Any] = {
            "application_year": int(chunk["application_year"]),
            "university_id": int(chunk["university_id"]),
        }
        if category:
            scope.update(
                {
                    "province": str(chunk["province"]),
                    "category": category,
                    "batch": (
                        province_adapter.normalize_batch(
                            str(chunk["batch"])
                        )
                        if province_adapter
                        else str(chunk["batch"])
                    ),
                    "major_codes": codes,
                }
            )
        rule = {
            "rule_key": (
                _rule_key(
                    condition,
                    int(chunk["university_id"]),
                    int(chunk["application_year"]),
                    category,
                )
                if category
                else (
                    f"charter_{condition}_"
                    f"{int(chunk['university_id'])}_"
                    f"{int(chunk['application_year'])}"
                )
            ),
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": scope,
            "required_profile_fields": [field_key],
            "expression": {
                "op": "EQ",
                "field": field_key,
                "value": field_value,
            },
            "reason_code": reason_code,
            "major_names": list(dict.fromkeys(names)),
            "major_scope_items": [
                {
                    "relation": (
                        "INHERITED"
                        if name in inherited_names
                        else "DIRECT"
                    ),
                    "source_name": name,
                    "proposer": "DETERMINISTIC",
                    **(
                        {"inherits_from": inheritance_reference}
                        if name in inherited_names
                        and inheritance_reference
                        else {}
                    ),
                }
                for name in dict.fromkeys(names)
            ],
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


def hybridize_physical_scope_candidates(
    rows: list[dict[str, Any]],
    deterministic: list[dict[str, Any]],
    plan_rows: list[dict[str, Any]] | None = None,
    province_adapter: ProvinceAdapter | None = None,
    inheritance_targets: list[dict[str, Any]] | None = None,
    defer_plan_binding: bool = False,
    defer_inherited_scope_resolution: bool = False,
    suppress_plan_category_variants: bool = False,
) -> list[dict[str, Any]]:
    def expression_key(candidate: Mapping[str, Any]) -> str:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            return ""
        expression = rule.get("expression")
        if not isinstance(expression, Mapping):
            return ""
        return json.dumps(
            expression,
            ensure_ascii=False,
            sort_keys=True,
        )

    def scope_items(candidate: Mapping[str, Any]) -> list[dict[str, Any]]:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            return []
        raw_items = rule.get("major_scope_items")
        if not isinstance(raw_items, list) or not raw_items:
            raw_items = [
                {
                    "relation": "DIRECT",
                    "source_name": name,
                    "proposer": "LLM",
                    "evidence": [
                        item
                        for item in rule.get("evidence") or ()
                        if isinstance(item, Mapping)
                        and item.get("role") == "MAJOR_SCOPE"
                        and _normalized_name(str(name))
                        .rstrip("专业")
                        in _normalized_name(
                            str(item.get("quote") or "")
                        )
                    ],
                }
                for name in rule.get("major_names") or ()
            ]
        result: list[dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, Mapping):
                continue
            relation = str(item.get("relation") or "DIRECT")
            source_name = str(item.get("source_name") or "").strip()
            if relation not in {
                "DIRECT",
                "INHERITED",
                "EXCLUDED",
                "ALL_MAJORS",
            } or not source_name:
                continue
            result.append(
                {
                    "relation": relation,
                    "source_name": source_name,
                    "inherits_from": str(
                        item.get("inherits_from") or ""
                    ).strip(),
                    "proposer": str(
                        item.get("proposer") or "LLM"
                    ),
                    "evidence": [
                        dict(evidence)
                        for evidence in item.get("evidence") or ()
                        if isinstance(evidence, Mapping)
                    ],
                }
            )
        return result

    def candidate_evidence(
        candidate: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            return []
        return [
            dict(item)
            for item in rule.get("evidence") or ()
            if isinstance(item, Mapping)
        ]

    def item_identity(item: Mapping[str, Any]) -> tuple[str, str]:
        return (
            str(item.get("relation") or ""),
            _normalized_name(str(item.get("source_name") or "")),
        )

    def item_is_source_supported(
        item: Mapping[str, Any],
        *,
        fallback_evidence: list[dict[str, Any]],
    ) -> bool:
        relation = str(item.get("relation") or "")
        source_name = str(item.get("source_name") or "")
        if (
            relation != "ALL_MAJORS"
            and not _major_selector_is_well_formed(source_name)
        ):
            return False
        if relation == "INHERITED":
            if not str(item.get("inherits_from") or "").strip():
                return False
            return True
        evidence = list(item.get("evidence") or []) or fallback_evidence
        quotes = [
            _normalized_name(str(value.get("quote") or ""))
            for value in evidence
            if isinstance(value, Mapping)
        ]
        if relation == "ALL_MAJORS":
            return any(
                re.search(r"(?:所有|全部)(?:当年)?(?:招生)?专业", quote)
                for quote in quotes
            )
        normalized_name = _normalized_name(source_name).rstrip("专业")
        if not any(normalized_name in quote for quote in quotes):
            return False
        if relation == "EXCLUDED" and not any(
            re.search(r"除|不含|不包括|除外|排除", quote)
            for quote in quotes
        ):
            return False
        return True

    llm_by_expression: dict[str, list[dict[str, Any]]] = {}
    for candidate in rows:
        key = expression_key(candidate)
        if key:
            llm_by_expression.setdefault(key, []).append(candidate)
    deterministic_by_expression: dict[str, list[dict[str, Any]]] = {}
    for candidate in deterministic:
        key = expression_key(candidate)
        if key:
            deterministic_by_expression.setdefault(key, []).append(
                candidate
            )

    direct_rule_keys_by_name: dict[str, set[str]] = {}
    for candidate in [
        *deterministic,
        *(inheritance_targets or []),
    ]:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            continue
        rule_key = str(rule.get("rule_key") or "")
        for item in scope_items(candidate):
            if item["relation"] not in {"DIRECT", "INHERITED"}:
                continue
            name = _normalized_name(str(item["source_name"]))
            if rule_key and item["relation"] == "DIRECT":
                direct_rule_keys_by_name.setdefault(name, set()).add(
                    rule_key
                )

    used_llm_ids: set[int] = set()
    result: list[dict[str, Any]] = []
    for key, deterministic_candidates in sorted(
        deterministic_by_expression.items()
    ):
        related = llm_by_expression.get(key, [])
        for candidate in related:
            used_llm_ids.add(id(candidate))
        deterministic_items = [
            item
            for candidate in deterministic_candidates
            for item in scope_items(candidate)
        ]
        llm_evidence = [
            evidence
            for candidate in related
            for evidence in candidate_evidence(candidate)
        ]
        llm_scope_items = [
            item
            for candidate in related
            for item in scope_items(candidate)
        ]
        invalid_llm_items: list[dict[str, Any]] = []
        valid_llm_items: list[dict[str, Any]] = []
        for item in llm_scope_items:
            if item_is_source_supported(
                item,
                fallback_evidence=llm_evidence,
            ):
                valid_llm_items.append(item)
            else:
                invalid_llm_items.append(item)

        deterministic_by_identity = {
            item_identity(item): item for item in deterministic_items
        }
        llm_by_identity = {
            item_identity(item): item for item in valid_llm_items
        }
        relation_conflicts = {
            _normalized_name(str(item["source_name"]))
            for identity, item in llm_by_identity.items()
            if identity[0] != "ALL_MAJORS"
            and any(
                other_name
                == _normalized_name(str(item["source_name"]))
                and other_relation
                in {"DIRECT", "INHERITED", "ALL_MAJORS"}
                and identity[0]
                in {"DIRECT", "INHERITED", "ALL_MAJORS"}
                and other_relation != identity[0]
                for (other_relation, other_name), _ in (
                    deterministic_by_identity.items()
                )
            )
        }

        all_names_by_identity = {
            *deterministic_by_identity,
            *llm_by_identity,
        }
        unresolved_inherited: list[str] = []
        if not defer_inherited_scope_resolution:
            for item in [
                *deterministic_items,
                *valid_llm_items,
            ]:
                if item["relation"] != "INHERITED":
                    continue
                normalized_name = _normalized_name(
                    str(item["source_name"])
                )
                direct_keys = direct_rule_keys_by_name.get(
                    normalized_name,
                    set(),
                )
                direct_key_count = sum(
                    1
                    for identity in all_names_by_identity
                    if identity[0] == "DIRECT"
                    and identity[1] == normalized_name
                )
                if len(direct_keys) != 1 and direct_key_count != 1:
                    unresolved_inherited.append(
                        str(item["source_name"])
                    )

        if invalid_llm_items or relation_conflicts or unresolved_inherited:
            status = "NEEDS_REVIEW"
        elif not related:
            status = "DETERMINISTIC_ONLY"
        elif set(deterministic_by_identity) == set(llm_by_identity):
            status = "EXACT_MATCH"
        elif set(llm_by_identity) - set(deterministic_by_identity):
            status = "HYBRID_ADDED_LLM"
        elif set(deterministic_by_identity) - set(llm_by_identity):
            status = "HYBRID_ADDED_DETERMINISTIC"
        else:
            status = "NEEDS_REVIEW"

        identities = [
            *deterministic_by_identity,
            *llm_by_identity,
        ]
        merged_items: list[dict[str, Any]] = []
        seen_identities: set[tuple[str, str]] = set()
        for identity in identities:
            if identity in seen_identities:
                continue
            seen_identities.add(identity)
            deterministic_item = deterministic_by_identity.get(identity)
            llm_item = llm_by_identity.get(identity)
            item = dict(deterministic_item or llm_item or {})
            item["proposer"] = (
                "HYBRID"
                if deterministic_item and llm_item
                else "DETERMINISTIC"
                if deterministic_item
                else "LLM"
            )
            evidence = [
                *(
                    deterministic_item.get("evidence") or []
                    if deterministic_item
                    else []
                ),
                *(llm_item.get("evidence") or [] if llm_item else []),
            ]
            item["evidence"] = [
                value
                for value in {
                    (
                        str(item.get("source_unit_id") or ""),
                        str(item.get("quote") or ""),
                        str(item.get("role") or ""),
                    ): dict(item)
                    for item in evidence
                    if isinstance(item, Mapping)
                }.values()
            ]
            if (
                item["relation"] == "INHERITED"
                and not defer_inherited_scope_resolution
            ):
                resolved_keys = sorted(
                    direct_rule_keys_by_name.get(
                        _normalized_name(str(item["source_name"])),
                        set(),
                    )
                )
                if resolved_keys:
                    item["resolved_rule_keys"] = resolved_keys
            merged_items.append(item)

        excluded_names = {
            _normalized_name(str(item["source_name"]))
            for item in merged_items
            if item["relation"] == "EXCLUDED"
        }
        merged_names = list(
            dict.fromkeys(
                str(item["source_name"])
                for item in merged_items
                if item["relation"] in {"DIRECT", "INHERITED"}
                and _normalized_name(str(item["source_name"]))
                not in excluded_names
            )
        )

        codes_by_category: dict[str, list[str]] = {}
        missing_names: list[str] = []
        if plan_rows is not None:
            matched_rows = _matched_plan_rows(
                merged_names,
                plan_rows,
                province_adapter,
            )
            excluded_rows = _matched_plan_rows(
                [
                    str(item["source_name"])
                    for item in merged_items
                    if item["relation"] == "EXCLUDED"
                ],
                plan_rows,
                province_adapter,
            )
            excluded_row_ids = {
                (
                    str(row.get("category") or ""),
                    str(row.get("major_code") or ""),
                )
                for row in excluded_rows
            }
            missing_names = [
                name
                for name in merged_names
                if not _matched_plan_rows(
                    [name],
                    plan_rows,
                    province_adapter,
                )
            ]
            for row in matched_rows:
                category = str(row.get("category") or "")
                if province_adapter:
                    category = (
                        province_adapter.normalize_category(category)
                        or ""
                    )
                code = str(row.get("major_code") or "")
                if (
                    not category
                    or not code
                    or (category, code) in excluded_row_ids
                ):
                    continue
                codes_by_category.setdefault(category, []).append(code)
            for category, codes in codes_by_category.items():
                codes_by_category[category] = sorted(
                    set(codes),
                    key=lambda value: (
                        (0, int(value))
                        if value.isdigit()
                        else (1, value)
                    ),
                )

        related_codes: dict[str, list[str]] = {}
        for candidate in related:
            rule = candidate.get("normalized_rule")
            if not isinstance(rule, Mapping):
                continue
            scope = rule.get("scope")
            if not isinstance(scope, Mapping):
                continue
            category = str(scope.get("category") or "")
            codes = [
                str(code)
                for code in scope.get("major_codes") or ()
                if str(code)
            ]
            if category and codes:
                related_codes.setdefault(category, []).extend(codes)
            else:
                related_codes.setdefault("", []).extend(codes)

        canonical = deterministic_candidates[0]
        final_candidates: list[dict[str, Any]] = []
        existing_categories = {
            str(
                (
                    candidate.get("normalized_rule") or {}
                ).get("scope", {}).get("category")
                or ""
            )
            for candidate in deterministic_candidates
            if isinstance(candidate.get("normalized_rule"), Mapping)
        }
        for candidate in deterministic_candidates:
            final_candidates.append(candidate)
        if not suppress_plan_category_variants:
            for category in sorted(
                set(codes_by_category) - existing_categories
            ):
                clone = json.loads(json.dumps(canonical))
                rule = clone.get("normalized_rule")
                if not isinstance(rule, dict):
                    continue
                scope = rule.setdefault("scope", {})
                scope["category"] = category
                rule["rule_key"] = (
                    "physical_hybrid_"
                    + hashlib.sha256(
                        f"{key}\0{category}".encode("utf-8")
                    ).hexdigest()[:24]
                )
                final_candidates.append(clone)

        for candidate in final_candidates:
            rule = candidate.get("normalized_rule")
            if not isinstance(rule, dict):
                continue
            scope = rule.get("scope")
            category = (
                str(scope.get("category") or "")
                if isinstance(scope, dict)
                else ""
            )
            if plan_rows is not None:
                codes = codes_by_category.get(category, [])
                if (
                    not suppress_plan_category_variants
                    and codes
                    and isinstance(scope, dict)
                ):
                    scope["major_codes"] = codes
            elif not invalid_llm_items:
                existing_codes = [
                    str(code)
                    for code in (
                        scope.get("major_codes")
                        if isinstance(scope, dict)
                        else ()
                    )
                    or ()
                ]
                added_codes = [
                    code
                    for values in related_codes.values()
                    for code in values
                ]
                if isinstance(scope, dict):
                    scope["major_codes"] = sorted(
                        set([*existing_codes, *added_codes]),
                        key=lambda value: (
                            (0, int(value))
                            if value.isdigit()
                            else (1, value)
                        ),
                    )
            rule["major_names"] = merged_names
            rule["excluded_major_names"] = sorted(
                {
                    str(item["source_name"])
                    for item in merged_items
                    if item["relation"] == "EXCLUDED"
                }
            )
            rule["major_scope_items"] = [
                json.loads(json.dumps(item)) for item in merged_items
            ]
            rule["major_scope_status"] = status
            rule["evidence"] = [
                value
                for value in {
                    (
                        str(item.get("source_unit_id") or ""),
                        str(item.get("quote") or ""),
                        str(item.get("role") or ""),
                    ): dict(item)
                    for item in [
                        *candidate_evidence(candidate),
                        *llm_evidence,
                        *[
                            evidence
                            for scope_item in merged_items
                            for evidence in scope_item.get("evidence") or ()
                        ],
                    ]
                    if isinstance(item, Mapping)
                }.values()
            ]
            candidate.pop("rule_template_semantic", None)
            scope_has_codes = bool(
                isinstance(scope, dict) and scope.get("major_codes")
            )
            if (
                status == "NEEDS_REVIEW"
                or (
                    not defer_plan_binding
                    and (
                        missing_names
                        or (plan_rows is not None and not scope_has_codes)
                    )
                )
            ):
                candidate["compile_status"] = "NEEDS_REVIEW"
                candidate["requires_manual_review"] = True
                reasons = ["HYBRID_MAJOR_SCOPE_NEEDS_REVIEW"]
                if invalid_llm_items:
                    reasons.append(
                        "UNVERIFIED_LLM_SCOPE:"
                        + "、".join(
                            str(item["source_name"])
                            for item in invalid_llm_items
                        )
                    )
                if relation_conflicts:
                    reasons.append(
                        "SCOPE_RELATION_CONFLICT:"
                        + "、".join(sorted(relation_conflicts))
                    )
                if unresolved_inherited:
                    reasons.append(
                        "INHERITANCE_UNRESOLVED:"
                        + "、".join(dict.fromkeys(unresolved_inherited))
                    )
                if missing_names and not defer_plan_binding:
                    reasons.append(
                        "MAJOR_SCOPE_PLAN_MISSING:"
                        + "、".join(missing_names)
                    )
                candidate["compile_reason"] = "; ".join(reasons)
            else:
                candidate["compile_status"] = "VALID"
                candidate["requires_manual_review"] = False
                candidate["compile_reason"] = ""
        result.extend(final_candidates)

    result.extend(
        candidate
        for candidate in rows
        if id(candidate) not in used_llm_ids
    )
    result.extend(
        candidate
        for candidate in deterministic
        if expression_key(candidate)
        not in deterministic_by_expression
    )
    return result


def _physical_condition_signature(
    value: Mapping[str, Any],
) -> tuple[str, tuple[str, ...]] | None:
    if "kind" in value:
        kind = str(value.get("kind") or "")
        if kind in {"ALL", "ANY"}:
            requirements = value.get("requirements")
            if not isinstance(requirements, list) or not requirements:
                return None
            children: list[str] = []
            for requirement in requirements:
                if not isinstance(requirement, Mapping):
                    return None
                child = _physical_condition_signature(requirement)
                if child is None:
                    return None
                field, values = child
                children.append(
                    field + "=" + ",".join(values)
                )
            if kind == "ANY":
                children.sort()
            return (
                kind + "(" + "&".join(children) + ")",
                (),
            )
        if kind in {"ALLOWED_VALUES", "FORBIDDEN_VALUES"}:
            field = str(value.get("field") or "")
            raw_values = value.get("values")
            if not field or not isinstance(raw_values, list):
                return None
            values = tuple(
                sorted(
                    str(item)
                    for item in raw_values
                    if str(item).strip()
                )
            )
            return (field, values) if values else None
        if kind in {"MIN_VALUE", "MAX_VALUE"}:
            field = str(value.get("field") or "")
            raw_value = value.get("value")
            if not field or raw_value is None:
                return None
            return (field, (str(raw_value),))
        return None
    op = str(value.get("op") or "")
    if op in {"AND", "OR"}:
        return None
    if op == "NOT":
        child = value.get("child")
        return (
            _physical_condition_signature(child)
            if isinstance(child, Mapping)
            else None
        )
    field = str(value.get("field") or "")
    if not field:
        return None
    raw_values = value.get("values")
    if isinstance(raw_values, list):
        values = tuple(
            sorted(
                str(item)
                for item in raw_values
                if str(item).strip()
            )
        )
        return (field, values) if values else None
    if "value" in value and value.get("value") is not None:
        return (field, (str(value.get("value")),))
    return None


def _candidate_physical_condition_signature(
    candidate: Mapping[str, Any],
) -> tuple[str, tuple[str, ...]] | None:
    rule = candidate.get("normalized_rule")
    if not isinstance(rule, Mapping):
        return None
    expression = rule.get("expression")
    if isinstance(expression, Mapping):
        return _physical_condition_signature(expression)
    requirement = rule.get("requirement")
    if isinstance(requirement, Mapping):
        return _physical_condition_signature(requirement)
    return None


def suppress_conflicting_llm_physical_candidates(
    rows: list[dict[str, Any]],
    deterministic: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    def condition_quotes(candidate: Mapping[str, Any]) -> list[str]:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            return []
        return [
            _normalized_name(str(item.get("quote") or ""))
            .strip("。；;，,：: ")
            for item in rule.get("evidence") or ()
            if isinstance(item, Mapping)
            and item.get("role") == "CONDITION"
            and str(item.get("quote") or "").strip()
        ]

    deterministic_conditions = [
        (
            quote,
            _candidate_physical_condition_signature(candidate),
        )
        for candidate in deterministic
        for quote in condition_quotes(candidate)
    ]
    deterministic_quotes = [
        quote
        for quote, signature in deterministic_conditions
        if signature is not None
    ]
    if not deterministic_quotes:
        return list(rows)

    kept: list[dict[str, Any]] = []
    for candidate in rows:
        if int(candidate.get("source_priority") or 0) == 0:
            kept.append(candidate)
            continue
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, Mapping):
            kept.append(candidate)
            continue
        if str(rule.get("rule_type") or "") != "PHYSICAL_RESTRICTION":
            kept.append(candidate)
            continue
        candidate_signature = (
            _candidate_physical_condition_signature(candidate)
        )
        quotes = condition_quotes(candidate)
        if candidate_signature is None or not quotes:
            kept.append(candidate)
            continue
        covered_signatures = [
            signature
            for deterministic_candidate in deterministic
            if condition_quotes(deterministic_candidate)
            and all(
                any(
                    quote in deterministic_quote
                    or deterministic_quote in quote
                    for deterministic_quote in condition_quotes(
                        deterministic_candidate
                    )
                )
                for quote in quotes
            )
            for signature in [
                _candidate_physical_condition_signature(
                    deterministic_candidate
                )
            ]
            if signature is not None
        ]
        if not covered_signatures or candidate_signature in covered_signatures:
            kept.append(candidate)
            continue
        # The raw model candidate remains available in the checkpoint. It is
        # only removed from the final review set because the deterministic
        # physical rule already describes the exact same condition evidence
        # with a different field/value.
    return kept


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
    discrimination_extra = _line_major_names(
        text,
        (
            "不能准确识别",
            "不能准确在显示器上识别",
            "能准确识别",
        ),
    )
    (
        blind_inherits_weak,
        discrimination_inherits_weak,
        discrimination_inherits_blind,
    ) = _color_scope_inheritance(text)
    blind_names = list(
        dict.fromkeys(
            [
                *(weak_names if blind_inherits_weak else ()),
                *blind_extra,
            ]
        )
    )
    discrimination_names = list(
        dict.fromkeys(
            [
                *(
                    weak_names
                    if discrimination_inherits_weak
                    else ()
                ),
                *(
                    blind_names
                    if discrimination_inherits_blind
                    else ()
                ),
                *discrimination_extra,
            ]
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
                inherited_names=(
                    weak_names if blind_inherits_weak else ()
                ),
                inheritance_reference=blind_inherits_weak,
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
                inherited_names=list(
                    dict.fromkeys(
                        [
                            *(
                                weak_names
                                if discrimination_inherits_weak
                                else ()
                            ),
                            *(
                                blind_names
                                if discrimination_inherits_blind
                                else ()
                            ),
                        ]
                    )
                ),
                inheritance_reference=(
                    discrimination_inherits_weak
                    or discrimination_inherits_blind
                ),
                reason_code="COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
                province_adapter=province_adapter,
            )
        )
    return candidates
