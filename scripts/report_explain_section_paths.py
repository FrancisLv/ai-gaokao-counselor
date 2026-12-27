"""报告解释政策证据的章节路径语义比较。"""
from __future__ import annotations

import re
import unicodedata


_ARTICLE_RE = re.compile(
    r"第\s*([零〇一二三四五六七八九十百千两0-9]+)\s*条"
)
_RANGE_SEPARATOR_RE = re.compile(r"\s*(?:~|～|至|—|–|-)\s*")
_ARTICLE_CHAIN_RE = re.compile(
    r"第\s*[零〇一二三四五六七八九十百千两0-9]+\s*条"
    r"(?:\s*(?:~|～|至|—|–|-)\s*"
    r"第\s*[零〇一二三四五六七八九十百千两0-9]+\s*条)*"
)
_WHITESPACE_RE = re.compile(r"\s+")

_CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CHINESE_UNITS = {"十": 10, "百": 100, "千": 1000}


def _parse_article_number(value: str) -> int | None:
    if value.isdigit():
        number = int(value)
        return number if number > 0 else None
    total = 0
    current = 0
    saw_number = False
    for char in value:
        if char in _CHINESE_DIGITS:
            current = _CHINESE_DIGITS[char]
            saw_number = True
            continue
        unit = _CHINESE_UNITS.get(char)
        if unit is None:
            return None
        if current == 0:
            current = 1
        total += current * unit
        current = 0
        saw_number = True
    total += current
    return total if saw_number and total > 0 else None


def _normalized_path(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or ""))
    return _WHITESPACE_RE.sub("", normalized).replace("＞", ">")


def _path_parts(value: str) -> tuple[str, str]:
    normalized = _normalized_path(value)
    if ">" not in normalized:
        return normalized, ""
    chapter, remainder = normalized.split(">", 1)
    return chapter, remainder


def _article_numbers(value: str) -> list[tuple[int, re.Match[str]]]:
    numbers = []
    for match in _ARTICLE_RE.finditer(value):
        number = _parse_article_number(match.group(1))
        if number is not None:
            numbers.append((number, match))
    return numbers


def _covered_article_numbers(remainder: str) -> set[int]:
    articles = _article_numbers(remainder)
    covered: set[int] = set()
    for index, (number, match) in enumerate(articles):
        start = number
        end = number
        if index + 1 < len(articles):
            next_number, next_match = articles[index + 1]
            between = remainder[
                match.end():next_match.start()
            ]
            if _RANGE_SEPARATOR_RE.fullmatch(between):
                end = next_number
        if start <= end:
            covered.update(range(start, end + 1))
        else:
            covered.add(start)
    return covered


def _required_articles_and_subtitle(
    remainder: str,
) -> tuple[set[int], str]:
    articles = _article_numbers(remainder)
    required = {number for number, _match in articles}
    subtitle = _ARTICLE_CHAIN_RE.sub("", remainder)
    subtitle = _WHITESPACE_RE.sub("", subtitle).strip(
        ">、，,;；:："
    )
    return required, subtitle


def section_path_matches_expected(
    expected_section_path: str,
    actual_section_path: str,
    *,
    actual_excerpt: str,
) -> bool:
    """要求章节一致、条号被真实范围覆盖、副标题出现在真实原文中。"""
    expected_chapter, expected_remainder = _path_parts(
        expected_section_path
    )
    actual_chapter, actual_remainder = _path_parts(
        actual_section_path
    )
    if not expected_chapter or expected_chapter != actual_chapter:
        return False
    required_articles, subtitle = _required_articles_and_subtitle(
        expected_remainder
    )
    if not required_articles:
        return (
            _normalized_path(expected_remainder)
            in _normalized_path(actual_remainder)
        )
    actual_articles = _covered_article_numbers(actual_remainder)
    if not required_articles.issubset(actual_articles):
        return False
    if not subtitle:
        return True
    normalized_excerpt = _WHITESPACE_RE.sub(
        "",
        unicodedata.normalize("NFKC", actual_excerpt),
    )
    return subtitle in normalized_excerpt
