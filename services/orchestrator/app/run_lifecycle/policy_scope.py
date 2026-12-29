"""政策问题范围的确定性初判与模型提议校验。

模型只能提供范围提议；最终范围由本模块按明确对象优先、确定性规则优先、
未知提议回退的规则裁决，不能改变 release、学校、工具或证据来源。
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from rag.policy_retrieval import policy_constraint_groups


POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION = "SCHOOL_WIDE_ENUMERATION"
POLICY_SCOPE_MAJOR_GROUP = "MAJOR_GROUP"
POLICY_SCOPE_NAMED_MAJOR = "NAMED_MAJOR"
POLICY_SCOPE_TARGETED_POLICY = "TARGETED_POLICY"
POLICY_SCOPE_UNKNOWN = "UNKNOWN"
POLICY_SCOPE_VALUES = frozenset({
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_MAJOR_GROUP,
    POLICY_SCOPE_NAMED_MAJOR,
    POLICY_SCOPE_TARGETED_POLICY,
})
POLICY_SCOPE_PROPOSAL_VALUES = (
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_MAJOR_GROUP,
    POLICY_SCOPE_NAMED_MAJOR,
    POLICY_SCOPE_TARGETED_POLICY,
    POLICY_SCOPE_UNKNOWN,
)
POLICY_SCOPE_SOURCES = frozenset({
    "DETERMINISTIC",
    "MODEL_PROPOSAL_VALIDATED",
    "DETERMINISTIC_OVERRIDE",
    "DETERMINISTIC_FALLBACK",
})
_SCHOOL_RULE_SECTION_KEYWORDS = ("录取", "录取规则")
_SCHOOL_RULE_QUERY_EXPANSION = (
    "录取原则 调档比例 专业录取 调剂 征集志愿"
)

_MAJOR_GROUP_PATTERN = re.compile(
    r"(?:专业组\s*[（(]?\s*"
    r"([0-9A-Za-z]{1,8}"
    r"(?:\s*[、,，/和及]\s*[0-9A-Za-z]{1,8})*)"
    r"\s*[）)]?"
    r"|[（(]?\s*"
    r"([0-9A-Za-z]{1,8}"
    r"(?:\s*[、,，/和及]\s*[0-9A-Za-z]{1,8})*)"
    r"\s*[）)]?\s*专业组)",
    re.IGNORECASE,
)
_NAMED_MAJOR_PATTERN = re.compile(
    r"([\u4e00-\u9fffA-Za-z]{2,12})专业"
)
_MAJOR_CATEGORY_PATTERN = re.compile(r"(?:类专业|专业类)")
_SCHOOL_SCOPE_CONTEXT_PATTERN = re.compile(
    r"招生章程|大学|学院|学校|高校|院校|全校|本校|该校"
)
_GENERIC_MAJOR_TOKENS = (
    "该",
    "本",
    "此",
    "这",
    "那",
    "相关",
    "所有",
    "全部",
    "各",
    "任何",
    "某",
    "其他",
    "其它",
    "报考",
    "录取",
    "招生",
    "就读",
    "选报",
    "专业",
    "组内",
    "同一",
    "具体",
    "目标",
    "上述",
    "以下",
    "下列",
    "此类",
    "这类",
    "一个",
    "多个",
    "什么",
    "哪些",
    "哪个",
)
_GENERIC_MAJOR_PHRASE_SUFFIXES = (
    "对",
    "的",
    "在",
    "有",
    "为",
    "是",
    "按",
    "把",
    "将",
    "和",
    "与",
    "及",
    "或",
    "关于",
    "对于",
    "针对",
    "涉及",
    "包括",
    "包含",
    "根据",
    "按照",
    "什么",
    "哪些",
    "哪个",
    "是否",
    "可以",
    "能否",
    "需要",
    "要求",
    "规定",
    "类",
)
_SCHOOL_RULE_ENUMERATION_PATTERN = re.compile(
    r"(?:"
    r"(?:有哪些|哪些|全部|所有|包括哪些|包含哪些|有什么).{0,10}"
    r"(?:录取规则|招生规则|录取规定|招生规定|录取要求|招生要求)|"
    r"(?:录取规则|招生规则|录取规定|招生规定|录取要求|招生要求)"
    r".{0,10}(?:有哪些|是什么|包括哪些|包含哪些|有什么)"
    r"|专业录取.{0,4}"
    r"(?:有哪些|有什么|包括哪些|包含哪些).{0,6}"
    r"(?:规则|规定|要求)"
    r")"
)


@dataclass(frozen=True, slots=True)
class PolicyScopeDecision:
    deterministic_kind: str
    model_proposal: str
    final_kind: str
    decision_source: str


def infer_policy_scope(
    query_text: str,
    *,
    resolved_candidate_ref: str = "",
) -> tuple[str, bool]:
    """返回确定性初判范围及其是否足以直接裁决。"""

    query = str(query_text or "").strip()
    if query_mentions_named_major(query):
        return POLICY_SCOPE_NAMED_MAJOR, True
    if unique_major_group(query):
        return POLICY_SCOPE_MAJOR_GROUP, True
    if _MAJOR_CATEGORY_PATTERN.search(query):
        return POLICY_SCOPE_TARGETED_POLICY, True
    if policy_constraint_groups(query):
        return POLICY_SCOPE_TARGETED_POLICY, True
    if (
        _SCHOOL_RULE_ENUMERATION_PATTERN.search(query)
        and _SCHOOL_SCOPE_CONTEXT_PATTERN.search(query)
    ):
        return POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION, True
    if str(resolved_candidate_ref or "").strip():
        return POLICY_SCOPE_MAJOR_GROUP, True
    return POLICY_SCOPE_UNKNOWN, False


def resolve_policy_scope_decision(
    query_text: str,
    *,
    resolved_candidate_ref: str = "",
    model_proposal: object = "",
) -> PolicyScopeDecision:
    deterministic_kind, deterministic_sufficient = (
        infer_policy_scope(
            query_text,
            resolved_candidate_ref=resolved_candidate_ref,
        )
    )
    proposal = normalize_policy_scope_proposal(model_proposal)
    if deterministic_sufficient:
        source = (
            "DETERMINISTIC_OVERRIDE"
            if proposal
            and proposal != POLICY_SCOPE_UNKNOWN
            and proposal != deterministic_kind
            else "DETERMINISTIC"
        )
        return PolicyScopeDecision(
            deterministic_kind=deterministic_kind,
            model_proposal=proposal,
            final_kind=deterministic_kind,
            decision_source=source,
        )
    if proposal in {
        POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
        POLICY_SCOPE_TARGETED_POLICY,
    }:
        return PolicyScopeDecision(
            deterministic_kind=POLICY_SCOPE_UNKNOWN,
            model_proposal=proposal,
            final_kind=proposal,
            decision_source="MODEL_PROPOSAL_VALIDATED",
        )
    return PolicyScopeDecision(
        deterministic_kind=POLICY_SCOPE_UNKNOWN,
        model_proposal=proposal,
        final_kind=POLICY_SCOPE_TARGETED_POLICY,
        decision_source="DETERMINISTIC_FALLBACK",
    )


def normalize_policy_scope_proposal(value: object) -> str:
    proposal = str(value or "").strip().upper()
    if proposal in POLICY_SCOPE_PROPOSAL_VALUES:
        return proposal
    return ""


def retrieval_section_keywords_for_scope(
    scope_kind: str,
) -> tuple[str, ...]:
    if scope_kind == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION:
        return _SCHOOL_RULE_SECTION_KEYWORDS
    return ()


def retrieval_query_text_for_scope(
    query_text: str,
    scope_kind: str,
) -> str:
    query = str(query_text or "").strip()
    if (
        scope_kind
        != POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
        or not query
    ):
        return query
    return f"{query} {_SCHOOL_RULE_QUERY_EXPANSION}"


def unique_major_group(query_text: str) -> str:
    labels = tuple(
        dict.fromkeys(
            label
            for match in _MAJOR_GROUP_PATTERN.finditer(
                str(query_text or "")
            )
            for raw_group in match.groups()
            if raw_group
            for label in re.findall(
                r"[0-9A-Za-z]{1,8}",
                raw_group,
            )
        )
    )
    return labels[0] if len(labels) == 1 else ""


def query_mentions_named_major(query_text: str) -> bool:
    query = str(query_text or "")
    for match in _NAMED_MAJOR_PATTERN.finditer(query):
        if match.end() < len(query) and query[match.end()] in {
            "组",
            "类",
        }:
            continue
        raw = match.group(1).strip()
        for offset in range(len(raw)):
            phrase = raw[offset:]
            if len(phrase) < 2:
                continue
            if any(
                prefix in phrase
                for prefix in _GENERIC_MAJOR_TOKENS
            ) or any(
                token in phrase
                for token in (
                    "大学",
                    "学院",
                    "学校",
                    "招生",
                    "章程",
                )
            ) or phrase.endswith(_GENERIC_MAJOR_PHRASE_SUFFIXES):
                continue
            return True
    return False
