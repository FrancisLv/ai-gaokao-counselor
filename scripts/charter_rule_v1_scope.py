"""Versioned deterministic V1 admission-scope decisions for rule extraction."""
from __future__ import annotations

import copy
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from charter_major_names import canonical_major_name


V1_ADMISSION_SCOPE_POLICY_VERSION_V1 = "v1-admission-scope-v1"
V1_ADMISSION_SCOPE_POLICY_VERSION_V2 = "v1-admission-scope-v2"
ART_SPECIAL_MAJOR_ROSTER_VERSION = "art-special-majors-2025-12-v2"

V1_SCOPE_IN_SCOPE = "IN_SCOPE"
V1_SCOPE_OUT_OF_SCOPE = "OUT_OF_V1_SCOPE"
V1_SCOPE_MIXED = "MIXED_V1_SCOPE"

OUT_OF_V1_ART_SPECIAL = "ART_SPECIAL_ADMISSION_OUT_OF_V1"
OUT_OF_V1_SPORTS_SPECIAL = "SPORTS_SPECIAL_ADMISSION_OUT_OF_V1"
OUT_OF_V1_DIRECTED_SPECIAL = "DIRECTED_ADMISSION_OUT_OF_V1"

V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT = (
    "V1_ADMISSION_SCOPE_EXCLUSION"
)

ART_SPECIAL_MAJOR_NAMES = frozenset(
    {
        "音乐学",
        "音乐表演",
        "音乐教育",
        "作曲与作曲技术理论",
        "舞蹈学",
        "舞蹈表演",
        "舞蹈编导",
        "舞蹈教育",
        "美术学",
        "绘画",
        "雕塑",
        "摄影",
        "中国画",
        "实验艺术",
        "跨媒体艺术",
        "文物保护与修复",
        "漫画",
        "纤维艺术",
        "科技艺术",
        "美术教育",
        "视觉传达设计",
        "环境设计",
        "产品设计",
        "服装与服饰设计",
        "公共艺术",
        "工艺美术",
        "数字媒体艺术",
        "艺术与科技",
        "陶瓷艺术设计",
        "新媒体艺术",
        "包装设计",
        "珠宝首饰设计与工艺",
        "戏剧影视美术设计",
        "动画",
        "影视摄影与制作",
        "播音与主持艺术",
        "表演",
        "戏剧影视导演",
        "书法学",
        "航空服务艺术与管理",
    }
)

ART_SPECIAL_SCOPE_CLASS_NAMES = frozenset(
    {
        "艺术类",
        "美术类",
        "音乐类",
        "舞蹈类",
    }
)

SPORTS_SPECIAL_MAJOR_NAMES = frozenset(
    {
        "体育教育",
        "运动训练",
        "社会体育指导与管理",
        "武术与民族传统体育",
    }
)

_DIRECTED_ADMISSION_RE = re.compile(
    r"(?:"
    r"定向就业(?:生|计划|专业)?|"
    r"定向培养(?:计划|生|专业)?|"
    r"定向招生(?:计划|生|专业)?|"
    r"定向类(?:招生|计划|专业)?|"
    r"[（(]定向[）)]|"
    r"公费定向(?:培养|师范生|招生|计划)?|"
    r"优师(?:专项)?计划|"
    r"(?:省属|地方|国家|部属)?公费师范生|"
    r"(?:中小学)?教师专项计划|"
    r"(?:农村)?订单定向(?:免费医学生|医学生|师范生|培养|招生)?|"
    r"免费医学定向生|"
    r"定向(?:师范生|医学生)"
    r")"
)
_ART_ADMISSION_CONTEXT_RE = re.compile(
    r"(?<!设计)(?:艺术类|美术类|音乐类|舞蹈类)"
)
_SPORTS_ADMISSION_CONTEXT_RE = re.compile(r"体育类")
_ORDINARY_SCOPE_GUARD_RE = re.compile(
    r"普通类(?:专业|招生|计划)?|"
    r"普通(?:专业|批次|本科批|类招生)|"
    r"所有专业|全部专业|全校专业|其他专业|"
    r"非艺术类?|非体育类?|非定向"
)
_SPECIAL_EXCEPTION_GUARD_RE = re.compile(
    r"除[^。；]{0,80}(?:艺术|体育|定向|优师|公费)"
    r"[^。；]{0,40}(?:外|除外)"
)
_MIXED_ADMISSION_SCOPE_RE = re.compile(
    r"(?:艺术类|体育类|定向类)"
    r"[^。；;]{0,20}(?:与|和|及|以及)"
    r"(?![^。；;]{0,8}(?:专业)?"
    r"(?:成绩|考试|分数|测试|统考|联考|校考))"
    r"[^。；;，,]{1,20}(?:类|专业|招生计划)"
)
_SCOPE_CONDITION_BOUNDARY_RE = re.compile(
    r"要求|须|需|应当|应该|必须|"
    r"不招收|不予录取|不能录取|不得录取|不得报考|不录取|不接收|"
    r"只招收|仅招收|只招|仅招|限招|限报|"
    r"色盲|色弱|色觉|考生|分别|执行"
)
_RESTRICTION_PREDICATE_RE = re.compile(
    r"不招收|不予录取|不能录取|不得录取|不得报考|不录取|"
    r"限招|限报|仅招收|只招收|仅招|只招"
)
_SPORTS_CONDITION_RE = re.compile(
    r"专业统考|统考|联考|术科|专业成绩|体育成绩|"
    r"体育专项|运动等级|运动员"
)
_ARTICLE_HEADING_RE = re.compile(
    r"^\s*第[一二三四五六七八九十百千零〇两0-9]+条\s*"
)
_NUMBERING_RE = re.compile(
    r"^\s*(?:"
    r"[0-9]{1,3}[.、]|"
    r"[（(][0-9一二三四五六七八九十百]+[）)]"
    r")\s*"
)
_SCOPE_PREFIX_RE = re.compile(
    r"^(?:(?:凡|所有|全部|报考|招收|录取|就读|学校|我校|本校|对|在)+)"
)
_NON_MAJOR_SCOPE_TOKENS = frozenset(
    {
        "以上",
        "上述",
        "该",
        "本",
        "相关",
        "部分",
        "各",
        "其他",
        "全部",
        "所有",
        "根据",
    }
)
_MAJOR_QUALIFIER_SUFFIX_RE = re.compile(
    r"(?:"
    r"本科|专科|职业本科|职教本科|"
    r"[（(][^）)]*[）)]|"
    r"\[[^\]]*\]"
    r")\s*$"
)
_SCOPE_ITEM_LEVEL_PATTERNS = (
    (
        1,
        re.compile(r"^[一二三四五六七八九十百]+[、.．]"),
    ),
    (
        2,
        re.compile(r"^[（(][一二三四五六七八九十百]+[）)]"),
    ),
    (
        3,
        re.compile(r"^[0-9]{1,3}[.、．]"),
    ),
    (
        4,
        re.compile(r"^[（(][0-9]{1,3}[）)]"),
    ),
)


@dataclass(frozen=True)
class V1AdmissionScopeDecision:
    decision: str
    reason_code: str = ""
    review_note: str = ""
    excluded_major_names: tuple[str, ...] = ()
    excluded_domains: tuple[str, ...] = ()


@dataclass(frozen=True)
class V1ScopeFilterResult:
    rule: dict[str, Any] | None
    removed_scope_names: tuple[str, ...] = ()
    exclusion_reason_code: str = ""


def normalize_v1_scope_exclusions(
    value: Any,
) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in value:
        if not isinstance(item, Mapping):
            continue
        reason_code = str(item.get("reason_code") or "").strip()
        policy_version = str(
            item.get("policy_version") or ""
        ).strip()
        roster_version = str(
            item.get("art_special_major_roster_version") or ""
        ).strip()
        if not reason_code or not policy_version:
            continue
        major_names: list[str] = []
        for raw_name in item.get("major_names") or ():
            name = str(raw_name or "").strip()
            if name and name not in major_names:
                major_names.append(name)
        if not major_names:
            continue
        key = (reason_code, policy_version, roster_version)
        existing = merged.get(key)
        if existing is None:
            merged[key] = {
                "major_names": major_names,
                "reason_code": reason_code,
                "policy_version": policy_version,
                "art_special_major_roster_version": (
                    roster_version
                ),
            }
            continue
        for name in major_names:
            if name not in existing["major_names"]:
                existing["major_names"].append(name)
    return [
        dict(
            merged[key],
            major_names=list(merged[key]["major_names"]),
        )
        for key in sorted(merged)
    ]


def canonical_v1_scope_exclusions(
    value: Any,
) -> list[dict[str, Any]]:
    normalized = normalize_v1_scope_exclusions(value)
    return [
        {
            **item,
            "major_names": sorted(
                set(item["major_names"])
            ),
        }
        for item in normalized
    ]


def v1_scope_exclusion_records(
    result: V1ScopeFilterResult,
    *,
    policy_version: str = V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
) -> list[dict[str, Any]]:
    major_names = list(
        dict.fromkeys(
            name
            for name in result.removed_scope_names
            if str(name or "").strip()
        )
    )
    if not major_names or not result.exclusion_reason_code:
        return []
    roster_version = (
        ART_SPECIAL_MAJOR_ROSTER_VERSION
        if result.exclusion_reason_code
        == OUT_OF_V1_ART_SPECIAL
        else ""
    )
    return [
        {
            "major_names": major_names,
            "reason_code": result.exclusion_reason_code,
            "policy_version": policy_version,
            "art_special_major_roster_version": roster_version,
        }
    ]


def _normalize_text(value: Any) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def _artifact_major_name(value: Any) -> str:
    name = canonical_major_name(value)
    previous = ""
    while name and name != previous:
        previous = name
        name = _MAJOR_QUALIFIER_SUFFIX_RE.sub("", name).strip()
    return name


def scope_item_level(value: Any) -> int:
    normalized = _normalize_text(value)
    for level, pattern in _SCOPE_ITEM_LEVEL_PATTERNS:
        if pattern.match(normalized):
            return level
    return 0


def scope_parent_lead_in(value: Any) -> bool:
    normalized = _normalize_text(value)
    return bool(
        re.search(
            r"(?:如下|以下|下列)\s*[:：]?\s*$|[:：]\s*$",
            normalized,
        )
    )


def _scope_prefix(value: str) -> str:
    normalized = _NUMBERING_RE.sub("", value.strip())
    normalized = _ARTICLE_HEADING_RE.sub("", normalized)
    previous = ""
    while normalized != previous:
        previous = normalized
        normalized = _SCOPE_PREFIX_RE.sub("", normalized).strip()
    return normalized


def _scope_tokens_from_clause(clause: str) -> tuple[str, ...]:
    text = _scope_prefix(clause)
    if not text:
        return ()
    first_profession = text.find("专业")
    predicate = _RESTRICTION_PREDICATE_RE.search(text)
    cut_points = [
        index
        for index in (
            first_profession,
            predicate.start() if predicate is not None else -1,
        )
        if index > 0
    ]
    if not cut_points:
        return ()
    prefix = text[: min(cut_points)]
    prefix = re.split(r"[，,：:]", prefix)[-1]
    prefix = _scope_prefix(prefix)
    if not prefix:
        return ()
    result: list[str] = []
    for raw in re.split(r"[、]", prefix):
        token = _scope_prefix(raw.strip())
        token = re.sub(r"^(?:和|及|与)", "", token).strip()
        token = re.sub(r"(?:等)?专业(?:类)?$", "", token).strip()
        token = re.split(
            r"(?:中的|内的|下设的|所含的)",
            token,
        )[-1].strip()
        token = _artifact_major_name(token)
        if (
            not token
            or len(token) > 30
            or token in _NON_MAJOR_SCOPE_TOKENS
            or re.search(
                r"考生|条件|要求|学校|本科|专科|招生|录取|批次|"
                r"成绩|原则|须|应当|不得|不招",
                token,
            )
        ):
            continue
        if token not in result:
            result.append(token)
    return tuple(result)


def named_scope_tokens(text: Any) -> tuple[str, ...]:
    names: list[str] = []
    for clause in re.split(r"[。；;\n]+", _normalize_text(text)):
        for token in _scope_tokens_from_clause(clause):
            if token and token not in names:
                names.append(token)
    return tuple(names)


def _named_major_scope(
    text: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    art_names: list[str] = []
    other_names: list[str] = []
    for clause in re.split(r"[。；;\n]+", text):
        tokens = _scope_tokens_from_clause(clause)
        if not tokens:
            continue
        for token in tokens:
            if _artifact_major_name(token) in ART_SPECIAL_MAJOR_NAMES:
                if token not in art_names:
                    art_names.append(token)
            elif token not in other_names:
                other_names.append(token)
    return tuple(art_names), tuple(other_names)


def _split_scope_major_items(value: str) -> tuple[str, ...]:
    items: list[str] = []
    current: list[str] = []
    round_depth = 0
    square_depth = 0
    for character in _normalize_text(value):
        if character == "(":
            round_depth += 1
        elif character == ")" and round_depth > 0:
            round_depth -= 1
        elif character == "[":
            square_depth += 1
        elif character == "]" and square_depth > 0:
            square_depth -= 1
        if (
            character in "、，,与和及"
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
    return tuple(items)


def _scope_major_item_name(value: str) -> str:
    normalized = _scope_prefix(_normalize_text(value))
    normalized = re.sub(
        r"(?:等)?专业(?:类)?$",
        "",
        normalized,
    ).strip()
    return _artifact_major_name(normalized)


def _has_ordinary_major_alongside_special_scope(
    text: str,
) -> bool:
    for clause in re.split(r"[。；;\n]+", text):
        if not (
            _ART_ADMISSION_CONTEXT_RE.search(clause)
            or _SPORTS_ADMISSION_CONTEXT_RE.search(clause)
            or _DIRECTED_ADMISSION_RE.search(clause)
        ):
            continue
        boundary = _SCOPE_CONDITION_BOUNDARY_RE.search(clause)
        prefix = (
            clause[: boundary.start()]
            if boundary is not None
            else clause
        )
        for raw_item in _split_scope_major_items(prefix):
            item = raw_item.strip()
            if not item.endswith(("专业", "类")):
                continue
            name = _scope_major_item_name(item)
            if not name:
                continue
            if (
                name in ART_SPECIAL_MAJOR_NAMES
                or name in SPORTS_SPECIAL_MAJOR_NAMES
                or _ART_ADMISSION_CONTEXT_RE.search(name)
                or _SPORTS_ADMISSION_CONTEXT_RE.search(name)
                or _DIRECTED_ADMISSION_RE.search(name)
            ):
                continue
            return True
    return False


def _named_sports_scope(
    text: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if not _SPORTS_CONDITION_RE.search(text):
        return (), ()
    sports_names: list[str] = []
    other_names: list[str] = []
    for clause in re.split(r"[。；;\n]+", text):
        tokens = _scope_tokens_from_clause(clause)
        if not tokens:
            continue
        for token in tokens:
            if (
                _artifact_major_name(token)
                in SPORTS_SPECIAL_MAJOR_NAMES
            ):
                if token not in sports_names:
                    sports_names.append(token)
            elif token not in other_names:
                other_names.append(token)
    return tuple(sports_names), tuple(other_names)


def classify_source_unit_v1_scope(
    text: Any,
    *,
    policy_version: str = V1_ADMISSION_SCOPE_POLICY_VERSION_V1,
    context_text: Any = "",
) -> V1AdmissionScopeDecision:
    if policy_version != V1_ADMISSION_SCOPE_POLICY_VERSION_V2:
        return V1AdmissionScopeDecision(decision=V1_SCOPE_IN_SCOPE)
    raw_text = _normalize_text(text)
    raw_context = _normalize_text(context_text)
    normalized = (
        f"{raw_context}\n{raw_text}"
        if raw_context and raw_text
        else raw_text or raw_context
    )
    if not normalized:
        return V1AdmissionScopeDecision(decision=V1_SCOPE_IN_SCOPE)
    ordinary_guard = bool(
        _ORDINARY_SCOPE_GUARD_RE.search(normalized)
        or _SPECIAL_EXCEPTION_GUARD_RE.search(normalized)
        or _MIXED_ADMISSION_SCOPE_RE.search(normalized)
        or _has_ordinary_major_alongside_special_scope(normalized)
    )

    if _DIRECTED_ADMISSION_RE.search(normalized):
        if ordinary_guard:
            return V1AdmissionScopeDecision(
                decision=V1_SCOPE_MIXED,
                excluded_domains=("DIRECTED",),
            )
        return V1AdmissionScopeDecision(
            decision=V1_SCOPE_OUT_OF_SCOPE,
            reason_code=OUT_OF_V1_DIRECTED_SPECIAL,
            review_note=(
                "该条款涉及定向类招生计划，不在 V1 普通本科招生范围内，"
                "不形成资格规则。"
            ),
            excluded_domains=("DIRECTED",),
        )

    if _ART_ADMISSION_CONTEXT_RE.search(normalized):
        if ordinary_guard:
            return V1AdmissionScopeDecision(
                decision=V1_SCOPE_MIXED,
                excluded_domains=("ART",),
            )
        return V1AdmissionScopeDecision(
            decision=V1_SCOPE_OUT_OF_SCOPE,
            reason_code=OUT_OF_V1_ART_SPECIAL,
            review_note=(
                "该条款属于艺术类特殊招生，不在 V1 普通本科招生范围内，"
                "不形成资格规则。"
            ),
            excluded_domains=("ART",),
        )

    if _SPORTS_ADMISSION_CONTEXT_RE.search(normalized):
        if ordinary_guard:
            return V1AdmissionScopeDecision(
                decision=V1_SCOPE_MIXED,
                excluded_domains=("SPORTS",),
            )
        return V1AdmissionScopeDecision(
            decision=V1_SCOPE_OUT_OF_SCOPE,
            reason_code=OUT_OF_V1_SPORTS_SPECIAL,
            review_note=(
                "该条款属于体育类特殊招生，不在 V1 普通本科招生范围内，"
                "不形成资格规则。"
            ),
            excluded_domains=("SPORTS",),
        )

    art_names, other_names = _named_major_scope(normalized)
    if art_names:
        if other_names:
            return V1AdmissionScopeDecision(
                decision=V1_SCOPE_MIXED,
                excluded_major_names=art_names,
                excluded_domains=("ART",),
            )
        return V1AdmissionScopeDecision(
            decision=V1_SCOPE_OUT_OF_SCOPE,
            reason_code=OUT_OF_V1_ART_SPECIAL,
            review_note=(
                "该条款仅涉及艺术类特殊招生专业，不在 V1 普通本科招生"
                "范围内，不形成资格规则。"
            ),
            excluded_major_names=art_names,
            excluded_domains=("ART",),
        )

    sports_names, sports_other_names = _named_sports_scope(normalized)
    if sports_names:
        if sports_other_names:
            return V1AdmissionScopeDecision(
                decision=V1_SCOPE_MIXED,
                excluded_major_names=sports_names,
                excluded_domains=("SPORTS",),
            )
        return V1AdmissionScopeDecision(
            decision=V1_SCOPE_OUT_OF_SCOPE,
            reason_code=OUT_OF_V1_SPORTS_SPECIAL,
            review_note=(
                "该条款仅涉及体育类特殊招生专业，不在 V1 普通本科招生"
                "范围内，不形成资格规则。"
            ),
            excluded_major_names=sports_names,
            excluded_domains=("SPORTS",),
        )
    return V1AdmissionScopeDecision(decision=V1_SCOPE_IN_SCOPE)


def is_art_special_scope_name(value: Any) -> bool:
    name = _artifact_major_name(value)
    return bool(
        name in ART_SPECIAL_MAJOR_NAMES
        or name in ART_SPECIAL_SCOPE_CLASS_NAMES
    )


def is_directed_admission_name(value: Any) -> bool:
    return bool(_DIRECTED_ADMISSION_RE.search(_normalize_text(value)))


def _is_excluded_scope_name(
    name: Any,
    *,
    scope_basis: str,
) -> bool:
    if scope_basis == "SPECIAL_PLAN":
        return is_directed_admission_name(name)
    if scope_basis == "NAMED_MAJORS":
        return is_art_special_scope_name(name)
    return False


def filter_rule_v1_scope(
    rule: Mapping[str, Any],
    *,
    policy_version: str = V1_ADMISSION_SCOPE_POLICY_VERSION_V1,
) -> V1ScopeFilterResult:
    if policy_version != V1_ADMISSION_SCOPE_POLICY_VERSION_V2:
        return V1ScopeFilterResult(rule=copy.deepcopy(dict(rule)))
    filtered = copy.deepcopy(dict(rule))
    scope_basis = str(filtered.get("scope_basis") or "")
    if scope_basis not in {"NAMED_MAJORS", "SPECIAL_PLAN"}:
        return V1ScopeFilterResult(rule=filtered)

    removed: list[str] = []
    exclusion_reason_code = (
        OUT_OF_V1_DIRECTED_SPECIAL
        if scope_basis == "SPECIAL_PLAN"
        else OUT_OF_V1_ART_SPECIAL
    )
    raw_items = filtered.get("major_scope_items")
    if isinstance(raw_items, list):
        kept_items: list[dict[str, Any]] = []
        for raw_item in raw_items:
            if not isinstance(raw_item, Mapping):
                kept_items.append(dict(raw_item))
                continue
            source_name = str(raw_item.get("source_name") or "")
            relation = str(raw_item.get("relation") or "")
            if (
                relation in {"DIRECT", "INHERITED", "EXCLUDED"}
                and _is_excluded_scope_name(
                    source_name,
                    scope_basis=scope_basis,
                )
            ):
                removed_name = _artifact_major_name(source_name)
                if removed_name and removed_name not in removed:
                    removed.append(removed_name)
                continue
            kept_items.append(dict(raw_item))
        filtered["major_scope_items"] = kept_items
        active_names = [
            canonical_major_name(item.get("source_name"))
            for item in kept_items
            if str(item.get("relation") or "")
            in {"DIRECT", "INHERITED"}
        ]
        if scope_basis == "SPECIAL_PLAN":
            filtered["special_plan_names"] = [
                name for name in active_names if name
            ]
            if not filtered["special_plan_names"]:
                return V1ScopeFilterResult(
                    rule=None,
                    removed_scope_names=tuple(removed),
                    exclusion_reason_code=(
                        exclusion_reason_code if removed else ""
                    ),
                )
        else:
            excluded_names = {
                canonical_major_name(item.get("source_name"))
                for item in kept_items
                if str(item.get("relation") or "") == "EXCLUDED"
            }
            filtered["major_names"] = [
                name
                for name in active_names
                if name and name not in excluded_names
            ]
            if not filtered["major_names"]:
                return V1ScopeFilterResult(
                    rule=None,
                    removed_scope_names=tuple(removed),
                    exclusion_reason_code=(
                        exclusion_reason_code if removed else ""
                    ),
                )
            filtered["excluded_major_names"] = sorted(excluded_names)
        return V1ScopeFilterResult(
            rule=filtered,
            removed_scope_names=tuple(removed),
            exclusion_reason_code=(
                exclusion_reason_code if removed else ""
            ),
        )

    if scope_basis == "SPECIAL_PLAN":
        special_plan_names = list(
            filtered.get("special_plan_names") or ()
        )
        kept_plans: list[str] = []
        for name in special_plan_names:
            if is_directed_admission_name(name):
                removed.append(str(name))
            else:
                kept_plans.append(str(name))
        filtered["special_plan_names"] = kept_plans
        if not kept_plans and not filtered.get("major_names"):
            return V1ScopeFilterResult(
                rule=None,
                removed_scope_names=tuple(removed),
                exclusion_reason_code=(
                    exclusion_reason_code if removed else ""
                ),
            )
        return V1ScopeFilterResult(
            rule=filtered,
            removed_scope_names=tuple(removed),
            exclusion_reason_code=(
                exclusion_reason_code if removed else ""
            ),
        )

    major_names = list(filtered.get("major_names") or ())
    kept_major_names: list[str] = []
    for name in major_names:
        if is_art_special_scope_name(name):
            removed_name = _artifact_major_name(str(name))
            if removed_name and removed_name not in removed:
                removed.append(removed_name)
        else:
            kept_major_names.append(str(name))
    filtered["major_names"] = kept_major_names
    if not kept_major_names:
        return V1ScopeFilterResult(
            rule=None,
            removed_scope_names=tuple(removed),
            exclusion_reason_code=(
                exclusion_reason_code if removed else ""
            ),
        )
    return V1ScopeFilterResult(
        rule=filtered,
        removed_scope_names=tuple(removed),
        exclusion_reason_code=(
            exclusion_reason_code if removed else ""
        ),
    )


def filter_advisory_v1_scope(
    advisory: Mapping[str, Any],
    *,
    policy_version: str = V1_ADMISSION_SCOPE_POLICY_VERSION_V1,
) -> dict[str, Any] | None:
    if policy_version != V1_ADMISSION_SCOPE_POLICY_VERSION_V2:
        return copy.deepcopy(dict(advisory))
    if str(advisory.get("scope_basis") or "") != "NAMED_MAJORS":
        return copy.deepcopy(dict(advisory))
    major_names = list(advisory.get("major_names") or ())
    kept = [
        str(name)
        for name in major_names
        if not is_art_special_scope_name(name)
    ]
    if not kept:
        return None
    filtered = copy.deepcopy(dict(advisory))
    filtered["major_names"] = kept
    return filtered
