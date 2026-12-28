"""Shared contracts for rule applicability and special-plan scope."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from enrollment_plan_support import resolved_plan_program_type


MAINLAND_PROVINCES = (
    "北京",
    "天津",
    "河北",
    "山西",
    "内蒙古",
    "辽宁",
    "吉林",
    "黑龙江",
    "上海",
    "江苏",
    "浙江",
    "安徽",
    "福建",
    "江西",
    "山东",
    "河南",
    "湖北",
    "湖南",
    "广东",
    "广西",
    "海南",
    "重庆",
    "四川",
    "贵州",
    "云南",
    "西藏",
    "陕西",
    "甘肃",
    "青海",
    "宁夏",
    "新疆",
)
MAINLAND_PROVINCE_SET = frozenset(MAINLAND_PROVINCES)

_PROVINCE_SUFFIXES = {
    "北京": ("北京市", "在京"),
    "天津": ("天津市", "在津"),
    "上海": ("上海市", "在沪"),
    "重庆": ("重庆市", "在渝"),
    "内蒙古": ("内蒙古自治区",),
    "广西": ("广西壮族自治区",),
    "西藏": ("西藏自治区",),
    "宁夏": ("宁夏回族自治区",),
    "新疆": ("新疆维吾尔自治区",),
}

INHERITED_SCOPE_REFERENCE_PATTERN = (
    r"(?:第[一二三四五六七八九十百千零〇两0-9]+条|上述|前述|前条|同)"
)
INHERITED_SCOPE_REFERENCE_RE = re.compile(
    INHERITED_SCOPE_REFERENCE_PATTERN
)
INHERITED_SCOPE_REFERENCE_CUE_EXPANSION = (
    "INHERITED_SCOPE_REFERENCE_CUE_EXPANSION"
)
INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED = (
    "INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED"
)
_INHERITED_SCOPE_SOURCE_REFERENCE_RE = re.compile(
    r"(?:"
    r"第\s*[一二三四五六七八九十百千零〇两0-9]+\s*条"
    r"(?:所列(?:专业)?)?"
    r"|上述(?:\s*第\s*[一二三四五六七八九十百千零〇两0-9]+\s*条)?"
    r"(?:所列(?:专业)?)?"
    r"|前述(?:\s*第\s*[一二三四五六七八九十百千零〇两0-9]+\s*条)?"
    r"(?:所列(?:专业)?)?"
    r"|前条(?:所列(?:专业)?)?"
    r"|同(?!时|样|等|意|学|步|事|志|级|为|属)"
    r"[^，。；;\n]{1,80}?(?=外|[，。；;\n]|$)"
    r")"
)
_EXTERNAL_POLICY_REFERENCE_PREFIX_RE = re.compile(
    r"(?:指导意见|《[^》\n]{1,120}》)\s*(?:中|里|内)?\s*$"
)


def province_source_aliases(province: str) -> tuple[str, ...]:
    normalized = str(province or "").strip()
    if normalized not in MAINLAND_PROVINCE_SET:
        return ()
    aliases = _PROVINCE_SUFFIXES.get(normalized)
    if aliases is not None:
        return (normalized, *aliases)
    return (normalized, normalized + "省")


def normalize_scope_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"[\s\"'“”‘’《》〈〉()（）\[\]【】]", "", text)
    if text.endswith("计划专业"):
        text = text[:-2]
    return text


def normalize_special_plan_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.strip().strip("\"'“”‘’《》〈〉")
    text = "".join(text.split())
    if text.endswith("计划专业"):
        text = text[:-2]
    return text


def normalize_special_plan_names(
    values: Sequence[Any] | Any,
) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    result: list[str] = []
    for value in values:
        normalized = normalize_special_plan_name(value)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def normalize_academic_unit_name(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.strip().strip("\"'“”‘’《》〈〉")
    text = "".join(text.split())
    if text.endswith("学院专业"):
        text = text[:-2]
    return text


def normalize_academic_unit_names(
    values: Sequence[Any] | Any,
) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    result: list[str] = []
    for value in values:
        normalized = normalize_academic_unit_name(value)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def academic_unit_name_supported_by_quote(
    academic_unit_name: str,
    quotes: Sequence[str],
) -> bool:
    normalized_name = normalize_scope_text(academic_unit_name)
    if not normalized_name:
        return False
    return any(
        normalized_name in normalize_scope_text(quote)
        for quote in quotes
    )


def inherited_scope_reference_is_explicit(value: Any) -> bool:
    return bool(
        INHERITED_SCOPE_REFERENCE_RE.search(
            str(value or "").strip()
        )
    )


def explicit_inherited_scope_reference_spans(
    source_text: Any,
) -> tuple[str, ...]:
    text = str(source_text or "")
    result: list[str] = []
    seen: set[str] = set()
    for match in _INHERITED_SCOPE_SOURCE_REFERENCE_RE.finditer(text):
        span = match.group(0).strip(" \t\r\n，。；;、")
        identity = normalize_scope_text(span)
        if not span or not identity or identity in seen:
            continue
        seen.add(identity)
        result.append(span)
    return tuple(result)


def inherited_scope_reference_transfers_scope(
    value: Any,
    source_texts: Sequence[Any],
) -> bool:
    reference = str(value or "").strip()
    if not reference:
        return False
    normalized_reference = normalize_scope_text(reference)
    if any(
        marker in normalized_reference
        for marker in ("专业", "色弱", "色盲", "色觉")
    ):
        return True
    if re.search(r"(?:要求|条件|规定|规则)$", normalized_reference):
        return False
    saw_external_policy_reference = False
    for source_text in source_texts:
        text = str(source_text or "")
        position = text.find(reference)
        if position < 0:
            continue
        prefix = text[max(0, position - 120) : position]
        if _EXTERNAL_POLICY_REFERENCE_PREFIX_RE.search(prefix):
            saw_external_policy_reference = True
            continue
        tail = normalize_scope_text(
            text[position + len(reference) : position + len(reference) + 40]
        )
        if re.match(
            r"^(?:所列|列出|上述|同类|该类|以下)?专业",
            tail,
        ):
            return True
        if re.match(
            r"^(?:的)?(?:语种|外语|语言|体检|身体|单科|选科|录取|报考)?"
            r"(?:要求|条件|规定|规则)",
            tail,
        ):
            return False
    return not saw_external_policy_reference


def inherited_scope_reference_matches_source(
    value: Any,
    source_texts: Sequence[Any],
) -> bool:
    identity = normalize_scope_text(value)
    if not identity:
        return False
    return any(
        identity in normalize_scope_text(source_text)
        for source_text in source_texts
    )


def normalize_inherited_scope_reference(
    value: Any,
    source_texts: Sequence[Any],
) -> tuple[str, bool]:
    raw = str(value or "").strip()
    if not raw:
        return "", False
    normalized_value = normalize_scope_text(raw)
    if inherited_scope_reference_is_explicit(raw):
        return raw, False

    candidates: dict[str, str] = {}
    for source_text in source_texts:
        for span in explicit_inherited_scope_reference_spans(source_text):
            normalized_span = normalize_scope_text(span)
            if normalized_value and normalized_value in normalized_span:
                candidates.setdefault(normalized_span, span)
    if len(candidates) != 1:
        return raw, False
    normalized = next(iter(candidates.values()))
    return normalized, normalized != raw


def normalize_applicable_provinces(
    values: Sequence[Any] | Any,
) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    result: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if normalized in MAINLAND_PROVINCE_SET and normalized not in result:
            result.append(normalized)
    return result


def canonical_province_name(value: Any) -> str:
    normalized = str(value or "").strip()
    if normalized in MAINLAND_PROVINCE_SET:
        return normalized
    for province in MAINLAND_PROVINCES:
        if normalized in province_source_aliases(province):
            return province
    return ""


def normalize_applicable_provinces_strict(
    values: Sequence[Any] | Any,
) -> list[str]:
    if not isinstance(values, (list, tuple, set)):
        return []
    result: list[str] = []
    for value in values:
        normalized = canonical_province_name(value)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def province_supported_by_quote(
    province: str,
    quotes: Sequence[str],
) -> bool:
    aliases = province_source_aliases(province)
    normalized_quotes = [normalize_scope_text(quote) for quote in quotes]
    return any(
        alias in quote
        for alias in aliases
        for quote in normalized_quotes
    )


def special_plan_name_supported_by_quote(
    special_plan_name: str,
    quotes: Sequence[str],
) -> bool:
    normalized_name = normalize_scope_text(special_plan_name)
    if not normalized_name:
        return False
    return any(
        normalized_name in normalize_scope_text(quote)
        for quote in quotes
    )


_PROGRAM_TYPE_SPECIAL_PLAN_ALIASES = {
    "NATIONAL_SPECIAL": ("国家专项", "国家专项计划"),
    "LOCAL_SPECIAL": ("地方专项", "地方专项计划"),
    "UNIVERSITY_SPECIAL": ("高校专项", "高校专项计划"),
}


def _normalized_program_type_aliases(program_type: str) -> set[str]:
    return {
        normalize_scope_text(alias)
        for alias in _PROGRAM_TYPE_SPECIAL_PLAN_ALIASES.get(
            str(program_type or "").strip(),
            (),
        )
    }


def special_plan_name_matches_row(
    special_plan_name: str,
    row: Mapping[str, Any],
) -> bool:
    selector = normalize_scope_text(special_plan_name)
    if not selector:
        return False
    if selector in _normalized_program_type_aliases(
        resolved_plan_program_type(row)
    ):
        return True
    major_name = normalize_scope_text(row.get("major_name"))
    if major_name and selector in major_name:
        return True
    major_note = normalize_scope_text(
        row.get("major_note")
        or row.get("notes")
        or row.get("plan_note")
    )
    return bool(major_note and selector in major_note)


def row_matches_special_plan_names(
    row: Mapping[str, Any],
    special_plan_names: Sequence[str],
) -> bool:
    return any(
        special_plan_name_matches_row(name, row)
        for name in special_plan_names
    )
