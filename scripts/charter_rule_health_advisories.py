"""Deterministic extraction of soft health reminders as advisories."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


HEALTH_ADVISORY_POLICY_VERSION = "soft-health-advisory-v1"
DETERMINISTIC_SOFT_HEALTH_ADVISORY_DISPOSITION_SOURCE = (
    "DETERMINISTIC_SOFT_HEALTH_ADVISORY_V1"
)

_HARD_RESTRICTION_RE = re.compile(
    r"不招收|不接收|不予录取|不能录取|不录取|不得录取|不得报考|"
    r"限招|限报|只招|仅招"
)
_SOFT_HEALTH_CUE_RE = re.compile(
    r"建议(?:谨慎|慎重)报考|(?:请|应)?(?:谨慎|慎重)报考|"
    r"慎报|不宜就读|不宜报考"
)
_HEALTH_TOPIC_RE = re.compile(
    r"体检|身体健康|身体条件|身体受限|健康状况|口吃|"
    r"色弱|色盲|视力|听力|嗅觉|残疾|疾病"
)
_ITEM_PREFIX_RE = re.compile(
    r"^\s*(?:(?:[（(][一二三四五六七八九十百]+[）)])|"
    r"(?:[0-9]{1,3}[.、])|(?:[（(][0-9]{1,3}[）)]))\s*"
)
_NAMED_BEFORE_RE = re.compile(
    r"(?:报考|招收|录取|就读)"
    r"([^，。；;]{1,60}?专业)"
)
_NAMED_AFTER_RE = re.compile(
    r"(?:建议|请)(?:谨慎|慎重)?报考"
    r"([^，。；;]{1,60}?专业)"
)
_GENERIC_MAJOR_NAMES = frozenset(
    {
        "相关专业",
        "有关专业",
        "其他专业",
        "其它专业",
        "部分专业",
        "本专业",
        "该专业",
        "上述专业",
        "以下专业",
        "专业",
    }
)


@dataclass(frozen=True)
class SoftHealthAdvisoryNotice:
    condition_text: str
    scope_basis: str
    major_names: tuple[str, ...]
    quote: str
    start_offset: int
    end_offset: int


def _clause_major_names(condition_text: str) -> tuple[str, ...]:
    names: list[str] = []
    for pattern in (_NAMED_BEFORE_RE, _NAMED_AFTER_RE):
        match = pattern.search(condition_text)
        if match is None:
            continue
        for raw in re.split(r"[、，,]", match.group(1)):
            name = re.sub(r"^的", "", raw.strip())
            if not name or name in _GENERIC_MAJOR_NAMES:
                continue
            if name not in names:
                names.append(name)
    return tuple(names)


def detect_soft_health_advisories(
    text: Any,
) -> tuple[SoftHealthAdvisoryNotice, ...]:
    original = str(text or "")
    if not original.strip():
        return ()
    if _HARD_RESTRICTION_RE.search(original):
        return ()
    if not _SOFT_HEALTH_CUE_RE.search(original):
        return ()
    if not _HEALTH_TOPIC_RE.search(original):
        return ()

    notices: list[SoftHealthAdvisoryNotice] = []
    for part in re.finditer(r"[^；;。\r\n]+(?:[；;。]|$)", original):
        raw = part.group(0)
        if not raw.strip():
            continue
        if not _SOFT_HEALTH_CUE_RE.search(raw):
            return ()
        if not _HEALTH_TOPIC_RE.search(raw):
            return ()
        prefix = _ITEM_PREFIX_RE.match(raw)
        prefix_length = prefix.end() if prefix is not None else 0
        body = raw[prefix_length:]
        leading = len(body) - len(body.lstrip())
        start = part.start() + prefix_length + leading
        end = part.end()
        while end > start and original[end - 1].isspace():
            end -= 1
        quote = original[start:end]
        condition_text = quote.rstrip("；;。").strip()
        if not condition_text:
            continue
        major_names = _clause_major_names(condition_text)
        notices.append(
            SoftHealthAdvisoryNotice(
                condition_text=condition_text,
                scope_basis=(
                    "NAMED_MAJORS"
                    if major_names
                    else "POLICY_SCOPED"
                ),
                major_names=major_names,
                quote=quote,
                start_offset=start,
                end_offset=end,
            )
        )
    return tuple(notices)
