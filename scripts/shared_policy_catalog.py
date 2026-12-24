"""Deterministic catalog and matching for reviewed shared policy clauses."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

from seed_shared_policy_asset import build_policy_draft, load_asset


GLOBAL_HEALTH_PREREQUISITE_POLICY_IDENTITY = (
    "national_physical_exam_guidance_2003"
)
GLOBAL_HEALTH_POLICY_MATCH_EXACT = "DETERMINISTIC_EXACT_CLAUSE_TEXT"
GLOBAL_HEALTH_POLICY_MATCH_GROUP_EXACT = "DETERMINISTIC_GROUP_EXACT_TEXT"
GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED = "UNRESOLVED"

_HARD_HEALTH_WORDING_RE = re.compile(
    r"不予录取|不得录取|不能录取|不得报考|不能报考|可不予录取"
)
_SEVERE_DISEASE_CUE_RE = re.compile(
    r"严重心脏病|先天性心脏病|心肌病|高血压病|"
    r"重症支气管扩张|哮喘|恶性肿瘤|慢性肾炎|尿毒症|"
    r"严重的?血液|内分泌及代谢系统疾病|风湿性疾病|"
    r"重症或难治性癫痫|难治性癫痫|神经系统疾病|"
    r"严重精神病|精神活性物质滥用|"
    r"慢性肝炎.{0,30}肝功能不正常|肝炎病原携带者|"
    r"结核病|原发型肺结核|浸润性肺结核|结核型胸膜炎|"
    r"肺外结核|血行性播散型肺结核|淋巴腺结核"
)
_POLICY_ARTICLE_RE = re.compile(
    r"第\s*([零〇一二三四五六七八九十百千两0-9]+)\s*条"
)
_LEADING_CLAUSE_NUMBER_RE = re.compile(
    r"^\s*(?:[（(][一二三四五六七八九十0-9]+[）)]|"
    r"[一二三四五六七八九十0-9]+[、.．])\s*"
)
_TOP_LEVEL_HEALTH_SECTION_RE = re.compile(
    r"(?m)^[ \t]*[一二三四五六七八九十]+、[^\r\n]*"
)
_GLOBAL_SERIOUS_DISEASE_HEADING_RE = re.compile(
    r"患有下列疾病者.{0,24}(?:不予录取|不得录取|不能录取|不得报考|不能报考)"
)
_PROFESSIONAL_HEALTH_RESTRICTION_RE = re.compile(
    r"(?:有关专业|相关专业).{0,24}(?:不予录取|不得录取|不能录取|不得报考|不能报考|"
    r"不宜就读)|色弱|色盲|色觉|视力|听力|身高|单色识别"
)
_POLICY_REFERENCE_VERB_RE = re.compile(
    r"参照|按照|依照|依据|根据|遵照|符合|满足"
)
_POLICY_REFERENCE_PURPOSE_RE = re.compile(r"执行|规定|要求")
_LIST_NUMBER_PREFIX_RE = re.compile(
    r"^[ \t]*(?:[0-9]{1,3}[.、．]|[（(][0-9]{1,3}[）)])[ \t]*$"
)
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


@dataclass(frozen=True)
class SharedPolicyClauseCatalogItem:
    policy_identity_id: str
    policy_title: str
    document_number: str
    issuers: tuple[str, ...]
    aliases: tuple[str, ...]
    revision_id: str
    revision_label: str
    official_url: str
    user_facing_url: str
    backup_url: str
    revision_sha256: str
    clause_id: str
    clause_path: str
    clause_heading: str
    clause_text: str
    clause_sha256: str
    parent_clause_id: str


@dataclass(frozen=True)
class GlobalHealthPolicyMatch:
    detected: bool
    review_status: str = ""
    clause: SharedPolicyClauseCatalogItem | None = None
    match_method: str = ""
    error_code: str = ""
    error_message: str = ""


@dataclass(frozen=True)
class GlobalHealthGroupPolicyMatch:
    detected: bool
    unit_indexes: tuple[int, ...] = ()
    match: GlobalHealthPolicyMatch | None = None


def load_shared_policy_catalog_from_asset(
    path: Path,
) -> tuple[SharedPolicyClauseCatalogItem, ...]:
    draft = build_policy_draft(load_asset(path))
    return tuple(
        SharedPolicyClauseCatalogItem(
            policy_identity_id=draft.policy_key,
            policy_title=draft.title,
            document_number=draft.document_number,
            issuers=draft.issuers,
            aliases=draft.aliases,
            revision_id=draft.revision_id,
            revision_label=draft.revision_label,
            official_url=draft.official_url,
            user_facing_url=draft.user_facing_url,
            backup_url=draft.backup_url,
            revision_sha256=draft.revision_sha256,
            clause_id=clause.clause_id,
            clause_path=clause.clause_path,
            clause_heading=clause.heading,
            clause_text=clause.text,
            clause_sha256=clause.content_sha256,
            parent_clause_id=clause.parent_clause_id or "",
        )
        for clause in draft.clauses
    )


def load_active_shared_policy_catalog(
    conn: Any,
) -> tuple[SharedPolicyClauseCatalogItem, ...]:
    if not hasattr(conn, "cursor"):
        # 测试替身只实现调用方所需的最小接口；没有游标时视为无目录。
        return ()
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT document.policy_identity_id,
                   document.canonical_title AS policy_title,
                   document.document_number,
                   document.issuers,
                   document.aliases,
                   revision.id AS revision_id,
                   COALESCE(revision.revision_label, '') AS revision_label,
                   COALESCE(revision.official_url, '') AS official_url,
                   COALESCE(revision.user_facing_url, '') AS user_facing_url,
                   COALESCE(revision.backup_url, '') AS backup_url,
                   revision.content_sha256::text AS revision_sha256,
                   clause.policy_clause_id AS clause_id,
                   clause.clause_path,
                   clause.heading AS clause_heading,
                   clause.text AS clause_text,
                   clause.content_sha256::text AS clause_sha256,
                   COALESCE(clause.parent_clause_id, '') AS parent_clause_id
            FROM policy_doc revision
            JOIN shared_policy_document document
              ON document.policy_identity_id = revision.policy_identity_id
            JOIN shared_policy_clause clause
              ON clause.policy_revision_id = revision.id
            WHERE revision.review_status = 'ACTIVE'
            ORDER BY document.policy_identity_id, clause.ordinal
            """
        )
        rows = cursor.fetchall()
    return tuple(
        SharedPolicyClauseCatalogItem(
            policy_identity_id=str(row["policy_identity_id"]),
            policy_title=str(row["policy_title"]),
            document_number=str(row["document_number"]),
            issuers=tuple(str(item) for item in row["issuers"]),
            aliases=tuple(str(item) for item in row["aliases"]),
            revision_id=str(row["revision_id"]),
            revision_label=str(row["revision_label"]),
            official_url=str(row["official_url"]),
            user_facing_url=str(row["user_facing_url"]),
            backup_url=str(row["backup_url"]),
            revision_sha256=str(row["revision_sha256"]),
            clause_id=str(row["clause_id"]),
            clause_path=str(row["clause_path"]),
            clause_heading=str(row["clause_heading"]),
            clause_text=str(row["clause_text"]),
            clause_sha256=str(row["clause_sha256"]),
            parent_clause_id=str(row["parent_clause_id"]),
        )
        for row in rows
    )


def match_global_health_prerequisite(
    text: str,
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> GlobalHealthPolicyMatch:
    normalized_source = _normalize_policy_text(text)
    has_hard_wording = bool(_HARD_HEALTH_WORDING_RE.search(text))
    severe_cue_count = len(set(_SEVERE_DISEASE_CUE_RE.findall(text)))

    explicit_identities, alias_ambiguous = _explicit_policy_identities(
        text,
        catalog,
    )
    explicit_articles = _policy_article_numbers_near_aliases(
        text,
        catalog,
    )
    article_mismatch = bool(explicit_articles) and 1 not in explicit_articles

    exact_matches: list[SharedPolicyClauseCatalogItem] = []
    if not article_mismatch and catalog:
        identities = (
            explicit_identities
            if explicit_identities
            else _catalog_identity_ids(catalog)
        )
        for identity_id in sorted(identities):
            article_items = [
                item
                for item in catalog
                if item.policy_identity_id == identity_id
                and (
                    item.clause_path == "article-1"
                    or item.clause_path.startswith("article-1/")
                )
            ]
            exact_matches.extend(_exact_clause_matches(
                normalized_source,
                article_items,
            ))

    detected = has_hard_wording and (
        bool(exact_matches)
        or severe_cue_count >= 2
        or (
            severe_cue_count >= 1
            and bool(explicit_identities)
        )
    )
    if not detected:
        return GlobalHealthPolicyMatch(detected=False)

    if alias_ambiguous:
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_AMBIGUOUS",
            error_message="该健康条款匹配到多份共享政策文件，需要人工复核。",
        )
    if len(exact_matches) == 1:
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="VERIFIED",
            clause=exact_matches[0],
            match_method=GLOBAL_HEALTH_POLICY_MATCH_EXACT,
        )
    if len(exact_matches) > 1:
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_AMBIGUOUS",
            error_message="该健康条款可对应多个共享政策条款，需要人工复核。",
        )
    if not catalog:
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_UNAVAILABLE",
            error_message="当前没有已激活的共享体检政策，无法自动核验该条款。",
        )
    if article_mismatch:
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_CLAUSE_MISMATCH",
            error_message="原文引用的共享政策条款不是第一条严重疾病范围。",
        )
    if explicit_identities and all(
        not any(
            item.policy_identity_id == identity_id
            and (
                item.clause_path == "article-1"
                or item.clause_path.startswith("article-1/")
            )
            for item in catalog
        )
        for identity_id in explicit_identities
    ):
        return GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_CLAUSE_MISSING",
            error_message="共享政策中尚未收录第一条严重疾病条款。",
        )
    return GlobalHealthPolicyMatch(
        detected=True,
        review_status="PENDING_REVIEW",
        match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
        error_code="GLOBAL_HEALTH_POLICY_TEXT_MISMATCH",
        error_message="学校原文或例外与已审核共享政策条款不完全一致，需要人工复核。",
    )


def match_global_health_prerequisite_group(
    texts: Sequence[str],
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> GlobalHealthGroupPolicyMatch:
    anchor_index, explicit_identities = (
        _explicit_complete_policy_reference_anchor(texts, catalog)
    )
    if anchor_index is None:
        incomplete_index = _incomplete_policy_reference_anchor(
            texts,
            catalog,
        )
        if incomplete_index is not None:
            participating_indexes = _global_health_group_unit_indexes(
                texts,
                incomplete_index,
            )
            return GlobalHealthGroupPolicyMatch(
                detected=True,
                unit_indexes=participating_indexes,
                match=GlobalHealthPolicyMatch(
                    detected=True,
                    review_status="PENDING_REVIEW",
                    match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
                    error_code="GLOBAL_HEALTH_POLICY_REFERENCE_INCOMPLETE",
                    error_message=(
                        "条款组引用的共享政策名称不完整或依赖上下文指代，"
                        "需要人工复核。"
                    ),
                ),
            )
        return GlobalHealthGroupPolicyMatch(detected=False)

    participating_indexes = _global_health_group_unit_indexes(
        texts,
        anchor_index,
    )
    participating_texts = tuple(
        _trim_global_health_group_text(texts[index])
        for index in participating_indexes
    )
    combined_text = "\n".join(participating_texts)
    if len(explicit_identities) > 1:
        return GlobalHealthGroupPolicyMatch(
            detected=True,
            unit_indexes=participating_indexes,
            match=GlobalHealthPolicyMatch(
                detected=True,
                review_status="PENDING_REVIEW",
                match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
                error_code="GLOBAL_HEALTH_POLICY_AMBIGUOUS",
                error_message="条款组引用了多份共享体检政策，需要人工复核。",
            ),
        )

    article_match = _group_article_baseline_match(
        combined_text,
        explicit_identities,
        catalog,
    )
    if article_match is not None:
        return GlobalHealthGroupPolicyMatch(
            detected=True,
            unit_indexes=participating_indexes,
            match=GlobalHealthPolicyMatch(
                detected=True,
                review_status="VERIFIED",
                clause=article_match,
                match_method=GLOBAL_HEALTH_POLICY_MATCH_GROUP_EXACT,
            ),
        )

    match = match_global_health_prerequisite(combined_text, catalog)
    if not match.detected:
        return GlobalHealthGroupPolicyMatch(detected=False)
    if (
        match.error_code == "GLOBAL_HEALTH_POLICY_AMBIGUOUS"
        and len(explicit_identities) == 1
    ):
        identity = explicit_identities[0]
        normalized_source = _normalize_policy_text(combined_text)
        matched_subclauses = sum(
            1
            for item in catalog
            if item.policy_identity_id == identity
            and (
                item.clause_path == "article-1"
                or item.clause_path.startswith("article-1/")
            )
            and _normalize_policy_text(item.clause_text)
            in normalized_source
        )
        if matched_subclauses >= 2:
            match = GlobalHealthPolicyMatch(
                detected=True,
                review_status="PENDING_REVIEW",
                match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
                error_code="GLOBAL_HEALTH_POLICY_TEXT_MISMATCH",
                error_message=(
                    "条款组对应同一共享政策的严重疾病清单，但学校原文"
                    "与政策条款未完全一致，需要人工复核。"
                ),
            )
    if match.review_status == "VERIFIED":
        match = GlobalHealthPolicyMatch(
            detected=True,
            review_status="PENDING_REVIEW",
            match_method=GLOBAL_HEALTH_POLICY_MATCH_UNRESOLVED,
            error_code="GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC",
            error_message=(
                "学校条款在共享体检政策严重疾病范围之外增加了自定义内容，"
                "需要人工复核；该条款不会加入全国统一用户健康询问基线。"
            ),
        )
    return GlobalHealthGroupPolicyMatch(
        detected=True,
        unit_indexes=participating_indexes,
        match=match,
    )


def is_global_health_serious_disease_heading(text: str) -> bool:
    """Return whether text is a non-major-specific serious-disease heading."""
    heading = _GLOBAL_SERIOUS_DISEASE_HEADING_RE.search(text)
    return bool(
        heading is not None
        and not _PROFESSIONAL_HEALTH_RESTRICTION_RE.search(
            heading.group(0)
        )
    )


def global_health_policy_reference_identity(
    text: str,
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> str:
    """Return the unique complete policy identity for a pure reference unit."""
    if not catalog:
        return ""
    anchor_index, identities = _explicit_complete_policy_reference_anchor(
        (text,),
        catalog,
    )
    if anchor_index is None or len(identities) != 1:
        return ""
    if (
        _HARD_HEALTH_WORDING_RE.search(text)
        or _SEVERE_DISEASE_CUE_RE.search(text)
        or _PROFESSIONAL_HEALTH_RESTRICTION_RE.search(text)
    ):
        return ""
    return identities[0]


def _explicit_complete_policy_reference_anchor(
    texts: Sequence[str],
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> tuple[int | None, tuple[str, ...]]:
    anchor_index: int | None = None
    identities: set[str] = set()
    for index, text in enumerate(texts):
        compact_source = _compact_spaces(text)
        matched_identities: set[str] = set()
        for item in catalog:
            complete_aliases = {
                _compact_spaces(item.policy_title),
                _compact_spaces(item.document_number),
            }
            for alias in complete_aliases:
                if not alias:
                    continue
                for found in re.finditer(re.escape(alias), compact_source):
                    if not _has_policy_reference_around(
                        compact_source,
                        found.start(),
                        found.end(),
                    ):
                        continue
                    matched_identities.add(item.policy_identity_id)
                    break
        if matched_identities:
            if anchor_index is None:
                anchor_index = index
            identities.update(matched_identities)
    return anchor_index, tuple(sorted(identities))


def _has_policy_reference_around(
    compact_source: str,
    alias_start: int,
    alias_end: int,
) -> bool:
    prefix = compact_source[max(0, alias_start - 48) : alias_start]
    suffix = compact_source[alias_end : alias_end + 48]
    return bool(
        _POLICY_REFERENCE_VERB_RE.search(prefix)
        and _POLICY_REFERENCE_PURPOSE_RE.search(suffix)
    )


def _incomplete_policy_reference_anchor(
    texts: Sequence[str],
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> int | None:
    for index, text in enumerate(texts):
        compact_source = _compact_spaces(text)
        for item in catalog:
            complete_aliases = {
                compact
                for compact in (
                    _compact_spaces(item.policy_title),
                    _compact_spaces(item.document_number),
                )
                if compact
            }
            for alias in item.aliases:
                compact_alias = _compact_spaces(alias)
                if (
                    not compact_alias
                    or compact_alias in complete_aliases
                ):
                    continue
                for found in re.finditer(
                    re.escape(compact_alias),
                    compact_source,
                ):
                    if any(
                        complete_alias in compact_source[
                            max(0, found.start() - len(complete_alias)) :
                            found.end() + len(complete_alias)
                        ]
                        for complete_alias in complete_aliases
                    ):
                        continue
                    if _has_policy_reference_around(
                        compact_source,
                        found.start(),
                        found.end(),
                    ):
                        return index
        if (
            _POLICY_REFERENCE_VERB_RE.search(compact_source)
            and re.search(
                r"上述(?:指导意见|规定|政策|要求)|"
                r"前述(?:指导意见|规定|政策|要求)|"
                r"该(?:指导意见|规定|政策|要求)",
                compact_source,
            )
        ):
            return index
    return None


def _global_health_group_unit_indexes(
    texts: Sequence[str],
    anchor_index: int,
) -> tuple[int, ...]:
    indexes: list[int] = []
    for index in range(anchor_index, len(texts)):
        text = texts[index]
        boundary = _professional_health_boundary_start(text)
        if boundary is not None:
            prefix = text[:boundary].strip()
            if index == anchor_index or prefix:
                indexes.append(index)
            break
        indexes.append(index)
    return tuple(indexes)


def _trim_global_health_group_text(text: str) -> str:
    boundary = _professional_health_boundary_start(text)
    if boundary is not None and text[:boundary].strip():
        return text[:boundary]
    return text


def _professional_health_boundary_start(text: str) -> int | None:
    candidates: list[int] = []
    for match in _TOP_LEVEL_HEALTH_SECTION_RE.finditer(text):
        heading = match.group(0)
        if (
            _GLOBAL_SERIOUS_DISEASE_HEADING_RE.search(heading)
            and not _PROFESSIONAL_HEALTH_RESTRICTION_RE.search(heading)
        ):
            continue
        candidates.append(match.start())
    for match in _PROFESSIONAL_HEALTH_RESTRICTION_RE.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        prefix = text[line_start : match.start()]
        if _LIST_NUMBER_PREFIX_RE.match(prefix):
            candidates.append(line_start)
        else:
            candidates.append(match.start())
    return min(candidates) if candidates else None


def _group_article_baseline_match(
    combined_text: str,
    explicit_identities: tuple[str, ...],
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> SharedPolicyClauseCatalogItem | None:
    if not explicit_identities:
        return None
    heading_match = _GLOBAL_SERIOUS_DISEASE_HEADING_RE.search(combined_text)
    normalized_candidate = _normalize_policy_text(
        combined_text[heading_match.start() :]
        if heading_match is not None
        else combined_text
    )
    matches: list[SharedPolicyClauseCatalogItem] = []
    for item in catalog:
        if (
            item.policy_identity_id not in explicit_identities
            or item.clause_path != "article-1"
        ):
            continue
        _heading, separator, body = item.clause_text.partition("\n")
        if not separator:
            continue
        normalized_body = _normalize_policy_text(body)
        if heading_match is not None:
            if (
                normalized_candidate
                == _normalize_policy_text(item.clause_text)
            ):
                matches.append(item)
            continue
        position = normalized_candidate.find(normalized_body)
        if position >= 0 and position + len(normalized_body) == len(
            normalized_candidate
        ):
            matches.append(item)
    return matches[0] if len(matches) == 1 else None


def _catalog_identity_ids(
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> list[str]:
    return sorted(
        {item.policy_identity_id for item in catalog}
    )


def _explicit_policy_identities(
    text: str,
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> tuple[list[str], bool]:
    compact_source = _compact_spaces(text)
    owners: dict[str, set[str]] = {}
    for item in catalog:
        aliases = (item.policy_title, item.document_number, *item.aliases)
        for alias in aliases:
            compact_alias = _compact_spaces(alias)
            if compact_alias and compact_alias in compact_source:
                owners.setdefault(compact_alias, set()).add(
                    item.policy_identity_id
                )
    ambiguous = any(len(values) > 1 for values in owners.values())
    identities = sorted({
        identity
        for values in owners.values()
        for identity in values
    })
    return identities, ambiguous


def _policy_article_numbers_near_aliases(
    text: str,
    catalog: tuple[SharedPolicyClauseCatalogItem, ...],
) -> set[int]:
    compact_source = _compact_spaces(text)
    aliases = sorted({
        _compact_spaces(alias)
        for item in catalog
        for alias in (item.policy_title, item.document_number, *item.aliases)
        if _compact_spaces(alias)
    }, key=len, reverse=True)
    numbers: set[int] = set()
    for alias in aliases:
        for match in re.finditer(re.escape(alias), compact_source):
            window = compact_source[match.end() : match.end() + 90]
            window = re.split(r"[。；;]", window, maxsplit=1)[0]
            article = _POLICY_ARTICLE_RE.search(window)
            if article is None:
                continue
            number = _parse_clause_number(article.group(1))
            if number is not None:
                numbers.add(number)
    return numbers


def _exact_clause_matches(
    normalized_source: str,
    items: list[SharedPolicyClauseCatalogItem],
) -> list[SharedPolicyClauseCatalogItem]:
    by_path = {item.clause_path: item for item in items}
    matches: list[SharedPolicyClauseCatalogItem] = []
    for item in items:
        clause_text = _normalize_policy_text(item.clause_text)
        if clause_text not in normalized_source:
            continue
        descendants = [
            descendant
            for path, descendant in by_path.items()
            if path.startswith(item.clause_path + "/")
        ]
        if all(
            _normalize_policy_text(descendant.clause_text)
            in normalized_source
            for descendant in descendants
        ):
            matches.append(item)
    if not matches:
        return []
    return [
        item
        for item in matches
        if not any(
            other.clause_path != item.clause_path
            and item.clause_path.startswith(
                other.clause_path + "/"
            )
            for other in matches
        )
    ]


def _normalize_policy_text(value: str) -> str:
    result = _compact_spaces(value)
    result = result.replace("不得录取", "不予录取")
    result = result.replace("不能录取", "不予录取")
    result = result.replace("我校可以不予录取", "不予录取")
    result = result.replace("我校不予录取", "不予录取")
    result = result.replace("学校可以不予录取", "不予录取")
    result = result.replace("学校不予录取", "不予录取")
    result = result.replace("可以不予录取", "不予录取")
    result = result.replace("可不予录取", "不予录取")
    result = result.replace("结核型胸膜炎", "结核性胸膜炎")
    result = result.replace("腹膜结核等等", "腹膜结核等")
    result = _LEADING_CLAUSE_NUMBER_RE.sub("", result)
    return "".join(
        char
        for char in result
        if not char.isspace()
        and not unicodedata.category(char).startswith(("P", "S"))
    )


def _compact_spaces(value: str) -> str:
    return re.sub(r"\s+", "", value)


def _parse_clause_number(value: str) -> int | None:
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
