"""Deterministic catalog and matching for reviewed shared policy clauses."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

from seed_shared_policy_asset import build_policy_draft, load_asset


GLOBAL_HEALTH_PREREQUISITE_POLICY_IDENTITY = (
    "national_physical_exam_guidance_2003"
)
GLOBAL_HEALTH_POLICY_MATCH_EXACT = "DETERMINISTIC_EXACT_CLAUSE_TEXT"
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
    result = result.replace("我校可以不予录取", "不予录取")
    result = result.replace("我校不予录取", "不予录取")
    result = result.replace("学校可以不予录取", "不予录取")
    result = result.replace("学校不予录取", "不予录取")
    result = result.replace("可以不予录取", "不予录取")
    result = result.replace("可不予录取", "不予录取")
    result = result.replace("结核型胸膜炎", "结核性胸膜炎")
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
