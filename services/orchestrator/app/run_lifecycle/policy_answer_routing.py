"""政策回答生成模式的确定性裁定。"""
from __future__ import annotations

from dataclasses import dataclass
import re

from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_MAJOR_GROUP,
    POLICY_SCOPE_NAMED_MAJOR,
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_TARGETED_POLICY,
)


POLICY_ANSWER_ROUTING_VERSION = "policy-answer-routing-v1"
POLICY_ANSWER_MODE_DETERMINISTIC = "DETERMINISTIC"
POLICY_ANSWER_MODE_LLM_ASSISTED = "LLM_ASSISTED"
POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK = (
    "DETERMINISTIC_FALLBACK"
)
POLICY_ANSWER_MODE_VALUES = frozenset({
    POLICY_ANSWER_MODE_DETERMINISTIC,
    POLICY_ANSWER_MODE_LLM_ASSISTED,
    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK,
})
_DETERMINISTIC_SCOPE_KINDS = frozenset({
    POLICY_SCOPE_MAJOR_GROUP,
    POLICY_SCOPE_NAMED_MAJOR,
    POLICY_SCOPE_TARGETED_POLICY,
})
_DIRECT_POLICY_QUESTION_PATTERN = re.compile(
    r"(?:"
    r"有哪些|有什么|是什么|是否|能否|可以报考|限报|"
    r"要求|限制|规定|标准|禁止|不得|需要"
    r")"
)
_COMPLEX_POLICY_QUESTION_PATTERN = re.compile(
    r"(?:"
    r"比较|对比|区别|差异|为什么|为何|怎么理解|如何理解|"
    r"解释|原因|影响|意味着|总结|归纳|概括|分别|同时|"
    r"多个|几个"
    r")"
)
_QUESTION_MARK_PATTERN = re.compile(r"[?？]")
_POLICY_CLAUSE_KEYWORD_PATTERN = re.compile(
    r"招生章程|高校章程|章程|招生政策|政策限制|"
    r"资格限制|资格要求|报考限制|报考要求|录取限制|"
    r"体检|健康状况|健康要求|健康条件|身体健康|身体条件|"
    r"色弱|色盲|色觉|"
    r"单科|语种|选科要求|限报|限招|不招|"
    r"调剂|专业级差|录取规则|投档规则|"
    r"外语要求|体检要求|色觉要求"
)
_QUESTION_CLAUSE_SPLIT_PATTERN = re.compile(
    r"[，,；;。！!？?\n]+|"
    r"同时|并且|另外|此外|以及|而且"
)
_LEADING_CONJUNCTION_PATTERN = re.compile(
    r"^\s*(?:同时|并且|另外|此外|以及|而且|且|还有)\s*"
)


@dataclass(frozen=True, slots=True)
class PolicyAnswerModeInput:
    routing_decision_source: str
    policy_scope_kind: str
    policy_scope_decision_source: str
    query_text: str
    retrieval_status: str
    retrieval_degraded: bool
    scope_complete: bool
    policy_fact_count: int
    deterministic_payload_available: bool


@dataclass(frozen=True, slots=True)
class PolicyAnswerModeDecision:
    answer_mode: str
    reason_code: str
    routing_version: str = POLICY_ANSWER_ROUTING_VERSION


def decide_policy_answer_mode(
    value: PolicyAnswerModeInput,
) -> PolicyAnswerModeDecision:
    """只在全部简单事实条件成立时选择不调用模型的确定性直答。"""
    routing_source = value.routing_decision_source.strip().upper()
    scope_source = value.policy_scope_decision_source.strip().upper()
    scope_kind = value.policy_scope_kind.strip().upper()
    retrieval_status = value.retrieval_status.strip().upper()
    query = value.query_text.strip()

    if routing_source != "DETERMINISTIC":
        return _llm("MODEL_ROUTING_USED")
    if scope_source != "DETERMINISTIC":
        return _llm("POLICY_SCOPE_NOT_DETERMINISTIC")
    if scope_kind == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION:
        return _llm("SCHOOL_WIDE_ENUMERATION")
    if not value.scope_complete:
        return _llm("SCOPE_NOT_UNIQUE")
    if retrieval_status != "FOUND":
        return _llm("RETRIEVAL_NOT_FOUND")
    if value.retrieval_degraded:
        return _llm("RETRIEVAL_DEGRADED")
    if scope_kind not in _DETERMINISTIC_SCOPE_KINDS:
        return _llm("POLICY_SCOPE_REQUIRES_MODEL")
    if not _is_direct_policy_question(query):
        return _llm("QUERY_REQUIRES_MODEL")
    if value.policy_fact_count <= 0:
        return _llm("NO_POLICY_FACT")
    if value.policy_fact_count > 1:
        return _llm("MULTIPLE_POLICY_FACTS")
    if not value.deterministic_payload_available:
        return _llm("DETERMINISTIC_ANSWER_UNAVAILABLE")
    return PolicyAnswerModeDecision(
        answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
        reason_code="DIRECT_SINGLE_POLICY_FACT",
    )


def _is_direct_policy_question(query_text: str) -> bool:
    if not query_text:
        return False
    if len(policy_question_clauses(query_text)) > 1:
        return False
    if len(_QUESTION_MARK_PATTERN.findall(query_text)) > 1:
        return False
    if _COMPLEX_POLICY_QUESTION_PATTERN.search(query_text):
        return False
    return _DIRECT_POLICY_QUESTION_PATTERN.search(query_text) is not None


def policy_question_clauses(query_text: str) -> tuple[str, ...]:
    """按确定性的句界拆分问题，返回包含政策关键词的独立子问题。"""
    segments = (
        _LEADING_CONJUNCTION_PATTERN.sub("", segment).strip()
        for segment in _QUESTION_CLAUSE_SPLIT_PATTERN.split(
            str(query_text or "").strip()
        )
    )
    return tuple(
        segment
        for segment in segments
        if segment
        and _POLICY_CLAUSE_KEYWORD_PATTERN.search(segment)
    )


def policy_question_focus_text(query_text: str) -> str:
    """只在问题中存在唯一政策子句时缩小裁定文本，否则保留原问题。"""
    clauses = policy_question_clauses(query_text)
    if len(clauses) == 1:
        return clauses[0]
    return str(query_text or "").strip()


def split_mixed_policy_question(
    query_text: str,
) -> tuple[str, str]:
    """拆分可唯一隔离的“报告 + 政策”混合问题。

    返回 ``(policy_text, report_text)``；任一结果为空表示不能确定性拆分，
    调用方应继续让模型处理完整问题，避免误丢报告子问题。
    """
    raw = str(query_text or "").strip()
    segments = tuple(
        filtered
        for raw_segment in _QUESTION_CLAUSE_SPLIT_PATTERN.split(raw)
        if (
            filtered := _LEADING_CONJUNCTION_PATTERN.sub(
                "", raw_segment
            ).strip()
        )
    )
    policy_segments = tuple(
        segment
        for segment in segments
        if _POLICY_CLAUSE_KEYWORD_PATTERN.search(segment)
    )
    report_segments = tuple(
        segment
        for segment in segments
        if not _POLICY_CLAUSE_KEYWORD_PATTERN.search(segment)
    )
    if len(policy_segments) != 1 or not report_segments:
        return "", ""
    return policy_segments[0], "，".join(report_segments)


def policy_scope_target_is_complete(
    *,
    policy_scope_kind: str,
    resolved_major_group: str,
    deterministic_policy_scope: str,
) -> bool:
    """目标专业组或具体专业是否已按确定性范围唯一解析。"""
    kind = str(policy_scope_kind or "").strip().upper()
    group = str(resolved_major_group or "").strip()
    deterministic = str(
        deterministic_policy_scope or ""
    ).strip().upper()
    if kind == POLICY_SCOPE_MAJOR_GROUP:
        return bool(group)
    if kind == POLICY_SCOPE_NAMED_MAJOR:
        return deterministic == POLICY_SCOPE_NAMED_MAJOR
    if kind == POLICY_SCOPE_TARGETED_POLICY:
        return bool(group)
    return False


def _llm(reason_code: str) -> PolicyAnswerModeDecision:
    return PolicyAnswerModeDecision(
        answer_mode=POLICY_ANSWER_MODE_LLM_ASSISTED,
        reason_code=reason_code,
    )
