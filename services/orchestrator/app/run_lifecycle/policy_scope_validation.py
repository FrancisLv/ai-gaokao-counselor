"""政策回答的专业范围确定性校验。"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
import unicodedata

from app.run_lifecycle.major_catalog import (
    MajorCatalogSnapshot,
)


POLICY_SCOPE_EXPANSION_REASON = (
    "MODEL_OUTPUT_POLICY_SCOPE_EXPANSION"
)
_POLICY_VAGUE_SCOPE_PATTERN = re.compile(
    r"等专业|相关专业"
)
_POLICY_UNIVERSAL_SCOPE_PATTERN = re.compile(
    r"所有专业|全部专业|各专业|任意专业|任何专业"
)
_POLICY_SCOPED_NO_CONSTRAINT_PATTERN = re.compile(
    r"(?:所有|全部|各|其他|其它|其余)专业.{0,20}"
    r"(?:无|没有|不设|不限).{0,20}"
    r"(?:限制|要求|比例|级差|语种|单科|选科|性别|男女)"
)
_SENTENCE_SPLIT_PATTERN = re.compile(r"[。！？\n]+")
_MAJOR_LIST_END_PATTERN = re.compile(
    r"(?:专业包括|专业如下|专业有|专业为)$"
)
_MAJOR_LIST_VERB_HEADER_PATTERN = re.compile(
    r"(?:限报|限招|不招|不能报|不可报|慎报|"
    r"谨慎填报|慎重填报|不能报考|不可报考|"
    r"不录取).{0,24}专业$"
)
_MAJOR_LIST_INTRODUCER_PATTERN = re.compile(
    r"限报|限招|不招|不能报|不可报|不能报考|"
    r"不可报考|慎报|谨慎填报|慎重填报|不宜就读|"
    r"不予录取|不录取"
)
_MAJOR_LIST_QUALIFIER_PATTERN = re.compile(
    r"^.{0,24}?专业(?:包括|如下|为|有)?"
)
_GENERIC_LIST_ITEMS = frozenset({
    "专业",
    "该专业",
    "本专业",
    "此专业",
    "相关专业",
    "等专业",
    "上述专业",
    "下列专业",
    "以下专业",
    "所有专业",
    "全部专业",
    "各专业",
    "其他专业",
    "其它专业",
    "部分专业",
})
_LIST_LEADING_FILLERS = (
    "包括",
    "如下",
    "为",
    "有",
)
_MAJOR_MENTION_CONNECTORS = (
    "等相关",
    "等有关",
    "等类似",
    "为代表",
    "相关",
    "有关",
    "类似",
    "等",
    "的",
)


@dataclass(frozen=True, slots=True)
class PolicyScopeValidation:
    allowed: bool
    reason: str = ""
    detail: str = ""


def _blocked(detail: str) -> PolicyScopeValidation:
    return PolicyScopeValidation(
        allowed=False,
        reason=POLICY_SCOPE_EXPANSION_REASON,
        detail=detail,
    )


def _compact(text: str) -> str:
    return re.sub(
        r"\s+",
        "",
        unicodedata.normalize("NFKC", str(text or "")).casefold(),
    )


def _content_key(text: str) -> str:
    normalized = unicodedata.normalize(
        "NFKC",
        str(text or ""),
    ).casefold()
    return re.sub(
        r"[\s，。；：、,.!?！？;:（）()【】\[\]“”\"'—\-]+",
        "",
        normalized,
    )


def _strip_parenthetical_suffix(text: str) -> str:
    return re.sub(
        r"(?:\([^()]*\))+$",
        "",
        text,
    ).strip()


def _strip_major_mention_decorations(text: str) -> str:
    cleaned = text
    while cleaned:
        before = cleaned
        for connector in _MAJOR_MENTION_CONNECTORS:
            if cleaned.endswith(connector):
                cleaned = cleaned[:-len(connector)].rstrip()
                break
        cleaned = _strip_parenthetical_suffix(cleaned)
        if cleaned == before:
            break
    return cleaned


def _list_item_grounded(
    item: str,
    source_keys: Sequence[str],
) -> bool:
    item_key = _content_key(item)
    if len(item_key) < 2:
        return True
    if any(item_key in source for source in source_keys):
        return True
    base = _strip_parenthetical_suffix(item)
    base_key = _content_key(base)
    return (
        len(base_key) >= 2
        and base_key != item_key
        and any(base_key in source for source in source_keys)
    )


def _split_top_level_items(text: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    depth = 0
    delimiters = frozenset("、，,；;")
    for character in str(text or ""):
        if character in "（(":
            depth += 1
        elif character in "）)":
            depth = max(0, depth - 1)
        if depth == 0 and character in delimiters:
            item = "".join(current).strip()
            if item:
                items.append(item)
            current = []
            continue
        current.append(character)
    tail = "".join(current).strip()
    if tail:
        items.append(tail)
    return items


def _clean_list_item(item: str) -> str:
    cleaned = str(item or "").strip().strip(
        " ，,。；;：:"
    )
    for filler in _LIST_LEADING_FILLERS:
        if cleaned.startswith(filler):
            cleaned = cleaned[len(filler):].lstrip()
            break
    introducers = list(
        _MAJOR_LIST_INTRODUCER_PATTERN.finditer(cleaned)
    )
    if introducers:
        cleaned = cleaned[introducers[-1].end():].lstrip(
            "的：: "
        ).strip()
        cleaned = _MAJOR_LIST_QUALIFIER_PATTERN.sub(
            "",
            cleaned,
            count=1,
        ).strip()
    cleaned = re.sub(r"(?:等专业|等)$", "", cleaned).strip()
    cleaned = re.sub(
        r"专业(?:[（(][^（）()]*[）)])*$",
        "",
        cleaned,
    ).strip()
    return cleaned


def _validate_list_items(
    items: Sequence[str],
    source_keys: Sequence[str],
) -> PolicyScopeValidation | None:
    for raw in items:
        item = _clean_list_item(raw)
        if not item or item in _GENERIC_LIST_ITEMS:
            continue
        if len(_content_key(item)) < 2:
            continue
        if "专业" in item:
            if item.endswith("专业"):
                item = item[:-2].rstrip()
            else:
                continue
        if not item or item in _GENERIC_LIST_ITEMS:
            continue
        if not _list_item_grounded(item, source_keys):
            return _blocked(f"ungrounded_list_item:{item}")
    return None


def _is_major_list_header(header: str) -> bool:
    cleaned = re.sub(r"\s+", "", header)
    if _MAJOR_LIST_END_PATTERN.search(cleaned):
        return True
    if _MAJOR_LIST_VERB_HEADER_PATTERN.search(cleaned):
        return True
    return (
        cleaned.endswith("的专业")
        and any(
            cue in cleaned
            for cue in (
                "限报",
                "限招",
                "不招",
                "不能报",
                "不可报",
                "慎报",
                "谨慎填报",
                "慎重填报",
                "不能报考",
                "不可报考",
            )
        )
    )


def _validate_explicit_lists(
    answer_text: str,
    source_keys: Sequence[str],
) -> PolicyScopeValidation | None:
    text = unicodedata.normalize("NFKC", answer_text)
    for raw_sentence in _SENTENCE_SPLIT_PATTERN.split(text):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        colons = list(re.finditer(r"[:：]", sentence))
        for index, colon in enumerate(colons):
            header = sentence[:colon.start()].strip()
            next_colon_start = (
                colons[index + 1].start()
                if index + 1 < len(colons)
                else len(sentence)
            )
            body = sentence[
                colon.end():next_colon_start
            ].strip()
            if (
                body
                and "专业" in header
                and _is_major_list_header(header)
            ):
                violation = _validate_list_items(
                    _split_top_level_items(body),
                    source_keys,
                )
                if violation is not None:
                    return violation
        for marker in re.finditer(r"等专业", sentence):
            prefix = sentence[:marker.start()]
            separators = list(
                re.finditer(r"[，,:：]", prefix)
            )
            segment = (
                prefix[separators[-1].end():]
                if separators
                else prefix
            )
            segment = segment.lstrip("，,:： ")
            items = _split_top_level_items(segment)
            if not items or (
                len(items) == 1
                and len(_content_key(items[0])) < 2
            ):
                continue
            violation = _validate_list_items(
                items,
                source_keys,
            )
            if violation is not None:
                return violation
    return None


def _catalog_name_sets(
    major_catalog: MajorCatalogSnapshot,
) -> tuple[frozenset[str], int]:
    names = frozenset(
        _compact(name)
        for name in major_catalog.major_names
        if len(_compact(name)) >= 2
    )
    max_length = max(
        (len(name) for name in names),
        default=0,
    )
    return names, max_length


def _validate_catalog_major_mentions(
    answer_text: str,
    source_keys: Sequence[str],
    major_catalog: MajorCatalogSnapshot | None,
) -> PolicyScopeValidation | None:
    if major_catalog is None:
        return None
    catalog_names, max_length = _catalog_name_sets(
        major_catalog
    )
    if not catalog_names:
        return None
    normalized = _compact(answer_text)
    source_normalized = tuple(
        _compact(source) for source in source_keys
    )
    cursor = 0
    while True:
        position = normalized.find("专业", cursor)
        if position < 0:
            return None
        following = (
            normalized[position + 2:position + 3]
        )
        if following in {"组", "类"}:
            cursor = position + 2
            continue
        prefix = _strip_major_mention_decorations(
            normalized[:position],
        )
        matched = ""
        for length in range(
            min(max_length, len(prefix)),
            1,
            -1,
        ):
            candidate = prefix[-length:]
            if candidate in catalog_names:
                matched = candidate
                break
        if matched and not any(
            matched in source
            for source in source_normalized
        ):
            return _blocked(f"ungrounded_major:{matched}")
        cursor = position + 2


def validate_policy_scope(
    *,
    answer_text: str,
    bound_source_texts: Sequence[str],
    candidate_major_names: Sequence[str] = (),
    major_catalog: MajorCatalogSnapshot | None = None,
) -> PolicyScopeValidation:
    """校验模型回答是否引入绑定政策证据之外的专业范围。"""
    answer = str(answer_text or "").strip()
    sources = tuple(
        str(text).strip()
        for text in bound_source_texts
        if str(text).strip()
    )
    if not answer:
        return PolicyScopeValidation(allowed=True)
    source_keys = tuple(
        _content_key(text) for text in sources
    )

    for name in candidate_major_names:
        major = str(name or "").strip()
        major_key = _content_key(major)
        if (
            len(major_key) >= 2
            and major_key in _content_key(answer)
            and not any(
                major_key in source
                for source in source_keys
            )
        ):
            return _blocked(f"ungrounded_candidate_major:{major}")

    unscoped = _POLICY_SCOPED_NO_CONSTRAINT_PATTERN.sub(
        "",
        answer,
    )
    vague_sources = [
        source
        for source in sources
        if _POLICY_VAGUE_SCOPE_PATTERN.search(source)
    ]
    if (
        _POLICY_UNIVERSAL_SCOPE_PATTERN.search(unscoped)
        and vague_sources
        and not any(
            _POLICY_UNIVERSAL_SCOPE_PATTERN.search(source)
            for source in sources
        )
    ):
        return _blocked("universal_scope_expansion")

    violation = _validate_explicit_lists(
        answer,
        source_keys,
    )
    if violation is not None:
        return violation
    violation = _validate_catalog_major_mentions(
        answer,
        source_keys,
        major_catalog,
    )
    if violation is not None:
        return violation

    if (
        _POLICY_VAGUE_SCOPE_PATTERN.search(answer)
        and not vague_sources
    ):
        return _blocked("vague_scope_expansion")
    return PolicyScopeValidation(allowed=True)


__all__ = (
    "POLICY_SCOPE_EXPANSION_REASON",
    "PolicyScopeValidation",
    "validate_policy_scope",
)
