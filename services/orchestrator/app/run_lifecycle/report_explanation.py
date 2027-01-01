"""报告后确定性解释及其结构化结果投影。"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
import re
from typing import Any
from uuid import UUID

from app.run_lifecycle.models import (
    ReportExplanationActionView,
    ReportExplanationBlockView,
    ReportExplanationCitationView,
    ReportExplanationView,
)
from app.run_lifecycle.policy_answer_routing import (
    POLICY_ANSWER_MODE_VALUES,
)


EXPLANATION_STATUS_ANSWERED = "ANSWERED"
EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
EXPLANATION_STATUS_CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
EXPLANATION_STATUS_DECLINED = "DECLINED"
EXPLANATION_STATUS_PARTIAL_ANSWERED = "PARTIAL_ANSWERED"
EXPLANATION_STATUS_HANDOFF_REQUIRED = "HANDOFF_REQUIRED"
EXPLANATION_STATUS_OUT_OF_SCOPE = "OUT_OF_SCOPE"
EXPLANATION_STATUS_REFUSED = "REFUSED"
EXPLANATION_STATUS_FAILED = "FAILED"

REPORT_EXPLANATION_STATUSES = frozenset({
    EXPLANATION_STATUS_ANSWERED,
    EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE,
    EXPLANATION_STATUS_CLARIFICATION_REQUIRED,
    EXPLANATION_STATUS_DECLINED,
    EXPLANATION_STATUS_PARTIAL_ANSWERED,
    EXPLANATION_STATUS_HANDOFF_REQUIRED,
    EXPLANATION_STATUS_OUT_OF_SCOPE,
    EXPLANATION_STATUS_REFUSED,
    EXPLANATION_STATUS_FAILED,
})
REPORT_EXPLANATION_BLOCK_KINDS = frozenset({
    "SUMMARY",
    "REASON",
    "FACT",
    "LIMITATION",
    "REPORT_EXPLANATION",
    "POLICY_EXPLANATION",
    "STRUCTURED_FACT",
    "BOUNDARY_NOTICE",
})

_UNIVERSITY_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z]{2,30}(?:大学|学院)"
)
_STRUCTURED_KEYS = frozenset({
    "status",
    "blocks",
    "candidate_refs",
    "fact_refs",
    "citations",
    "limitations",
    "suggested_followups",
    "suggested_actions",
})


def build_deterministic_report_explanation(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    question: str,
    payload: Mapping[str, Any],
    degraded: bool = False,
    degradation_reason: str = "",
) -> dict[str, Any]:
    """把当前确定性报告解释转换为兼容旧文案的结构化结果。"""

    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    candidates = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith("candidate:")
    ]
    matched = _matched_candidates(question, candidates)
    question_universities = set(_UNIVERSITY_PATTERN.findall(question))

    chosen: list[dict[str, Any]] = []
    if not candidates:
        status = EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE
        summary = (
            "当前正式报告没有可用于解释的候选依据，无法确认这个问题。"
        )
    elif question_universities and not matched:
        status = EXPLANATION_STATUS_CLARIFICATION_REQUIRED
        summary = (
            "当前正式报告中没有找到你提到的院校，请确认学校全称或专业组。"
        )
    else:
        status = EXPLANATION_STATUS_ANSWERED
        chosen = matched[:3] if matched else candidates[:3]
        summary = (
            "这份方案先使用已确认的画像筛除不符合选科与资格规则的院校专业组，"
            "再由确定性算法估计录取概率、按志愿策略完成排序；模型不会改写候选身份、"
            "概率或顺序。"
        )

    verification_report = _mapping(payload.get("verification_report"))
    claims_by_evidence = _claims_by_evidence(verification_report)
    citations_by_id: dict[str, ReportExplanationCitationView] = {}
    candidate_refs: list[str] = []
    fact_refs: list[str] = []
    blocks: list[ReportExplanationBlockView] = [
        ReportExplanationBlockView(kind="SUMMARY", text=summary)
    ]

    for section in chosen:
        section_key = str(section.get("section_key") or "").strip()
        if section_key:
            candidate_refs.append(section_key)
        section_citations: list[ReportExplanationCitationView] = []
        section_claim_refs: list[str] = []
        for raw_citation in _mapping_sequence(section.get("citations")):
            citation = _citation_view(raw_citation)
            if citation is None:
                continue
            citations_by_id.setdefault(citation.evidence_id, citation)
            section_citations.append(citation)
            for claim_id in claims_by_evidence.get(citation.evidence_id, ()):
                if claim_id not in section_claim_refs:
                    section_claim_refs.append(claim_id)
                if claim_id not in fact_refs:
                    fact_refs.append(claim_id)
        title = str(section.get("title") or "").strip()
        body = str(section.get("body") or "").strip()
        if title and body:
            text = f"{title}：{body}"
        else:
            text = title or body
        if text:
            blocks.append(
                ReportExplanationBlockView(
                    kind="REASON",
                    text=text,
                    fact_refs=tuple(section_claim_refs),
                    evidence_ids=tuple(
                        _unique(
                            citation.evidence_id
                            for citation in section_citations
                        )
                    ),
                )
            )

    limitations = _report_limitations(payload=payload, report=report)
    suggested_followups = _suggested_followups(
        status=status,
        chosen=chosen,
    )
    answer_lines = [block.text for block in blocks if block.text]
    risk_notice = str(payload.get("risk_notice") or "").strip()
    if risk_notice and f"风险提示：{risk_notice}" not in answer_lines:
        answer_lines.append(f"风险提示：{risk_notice}")
    answer = "\n".join(answer_lines)

    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": answer,
        "status": status,
        "blocks": [
            {
                "kind": block.kind,
                "text": block.text,
                "fact_refs": list(block.fact_refs),
                "evidence_ids": list(block.evidence_ids),
            }
            for block in blocks
        ],
        "candidate_refs": candidate_refs,
        "fact_refs": fact_refs,
        "citations": [
            {
                "evidence_id": citation.evidence_id,
                "evidence_type": citation.evidence_type,
                "label": citation.label,
                "source_uri": citation.source_uri,
                "section_path": citation.section_path,
                "release_id": citation.release_id,
                "content_sha256": citation.content_sha256,
                "excerpt": citation.excerpt,
                "applicable_candidate_refs": list(
                    citation.applicable_candidate_refs
                ),
                "applicable_candidate_labels": list(
                    citation.applicable_candidate_labels
                ),
            }
            for citation in citations_by_id.values()
        ],
        "limitations": limitations,
        "suggested_followups": suggested_followups,
        "suggested_actions": [],
        "degraded": degraded,
        "degradation_reason": degradation_reason,
    }


def normalize_report_explanation_view(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    payload: Mapping[str, Any] | None,
) -> ReportExplanationView:
    """读取新结构化结果；旧记录只有 answer 时兼容投影为单块回答。"""

    raw = _mapping(payload)
    answer = str(raw.get("answer") or "").strip()
    structured = any(key in raw for key in _STRUCTURED_KEYS)
    if not structured:
        blocks = (
            (ReportExplanationBlockView(kind="SUMMARY", text=answer),)
            if answer
            else ()
        )
        return ReportExplanationView(
            result_version=result_version,
            parent_result_version=parent_result_version,
            status=(
                EXPLANATION_STATUS_ANSWERED
                if answer
                else EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE
            ),
            blocks=blocks,
            candidate_refs=(),
            fact_refs=(),
            citations=(),
            limitations=(),
            suggested_followups=(),
            suggested_actions=(),
            degraded=False,
            degradation_reason="",
            answer=answer,
            effective_mode=str(
                raw.get("effective_mode") or ""
            ),
            schema_version=str(
                raw.get("schema_version") or ""
            ),
        )

    status = str(raw.get("status") or "").strip()
    degraded = bool(raw.get("degraded", False))
    degradation_reason = str(raw.get("degradation_reason") or "").strip()
    if status not in REPORT_EXPLANATION_STATUSES:
        status = (
            EXPLANATION_STATUS_ANSWERED
            if answer
            else EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE
        )
        degraded = True
        degradation_reason = degradation_reason or "INVALID_EXPLANATION_PAYLOAD"

    blocks: list[ReportExplanationBlockView] = []
    for item in _mapping_sequence(raw.get("blocks")):
        kind = str(item.get("kind") or "").strip()
        text = str(item.get("text") or "").strip()
        if kind not in REPORT_EXPLANATION_BLOCK_KINDS or not text:
            continue
        answer_mode = str(
            item.get("answer_mode") or ""
        ).strip().upper()
        if (
            kind != "POLICY_EXPLANATION"
            or answer_mode not in POLICY_ANSWER_MODE_VALUES
        ):
            answer_mode = ""
        blocks.append(
            ReportExplanationBlockView(
                kind=kind,
                text=text,
                fact_refs=_string_tuple(item.get("fact_refs")),
                evidence_ids=_string_tuple(item.get("evidence_ids")),
                answer_mode=answer_mode,
            )
        )
    if not blocks and answer:
        blocks.append(ReportExplanationBlockView(kind="SUMMARY", text=answer))
    if not answer and blocks:
        answer = "\n".join(block.text for block in blocks)

    citations: list[ReportExplanationCitationView] = []
    seen_evidence: set[str] = set()
    for item in _mapping_sequence(raw.get("citations")):
        citation = _citation_view(item)
        if citation is None or citation.evidence_id in seen_evidence:
            continue
        seen_evidence.add(citation.evidence_id)
        citations.append(citation)

    actions: list[ReportExplanationActionView] = []
    for item in _mapping_sequence(raw.get("suggested_actions")):
        kind = str(item.get("kind") or "").strip()
        label = str(item.get("label") or "").strip()
        if not kind or not label:
            continue
        # 兼容过滤旧结果中的说明型占位动作；
        # 真正的方案修订必须使用带 handoff_id 的 HANDOFF_REVISE_PLAN。
        if kind == "REVISE_PLAN":
            continue
        expires_at = _parse_datetime(item.get("expires_at"))
        handoff_id = str(item.get("handoff_id") or "").strip()
        if kind == "HANDOFF_REVISE_PLAN" and not handoff_id:
            continue
        actions.append(
            ReportExplanationActionView(
                kind=kind,
                label=label,
                message_text=str(item.get("message_text") or "").strip(),
                handoff_id=(
                    handoff_id
                    if kind == "HANDOFF_REVISE_PLAN"
                    else ""
                ),
                expires_at=(
                    expires_at
                    if kind == "HANDOFF_REVISE_PLAN"
                    else None
                ),
                action_target=str(
                    item.get("action_target") or ""
                ).strip(),
                target_university_code=str(
                    item.get("target_university_code") or ""
                ).strip(),
                target_university_name=str(
                    item.get("target_university_name") or ""
                ).strip(),
                target_major_group=str(
                    item.get("target_major_group") or ""
                ).strip(),
                target_school_id=str(
                    item.get("target_school_id") or ""
                ).strip(),
            )
        )

    if status == EXPLANATION_STATUS_ANSWERED and not blocks:
        degraded = True
        degradation_reason = (
            degradation_reason or "EMPTY_EXPLANATION_ANSWER"
        )
        status = EXPLANATION_STATUS_INSUFFICIENT_EVIDENCE

    return ReportExplanationView(
        result_version=result_version,
        parent_result_version=parent_result_version,
        status=status,
        blocks=tuple(blocks),
        candidate_refs=_string_tuple(raw.get("candidate_refs")),
        fact_refs=_string_tuple(raw.get("fact_refs")),
        citations=tuple(citations),
        limitations=_string_tuple(raw.get("limitations")),
        suggested_followups=_string_tuple(raw.get("suggested_followups")),
        suggested_actions=tuple(actions),
        degraded=degraded,
        degradation_reason=degradation_reason,
        answer=answer,
        effective_mode=str(raw.get("effective_mode") or ""),
        schema_version=str(raw.get("schema_version") or ""),
    )


def _matched_candidates(
    question: str,
    candidates: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    question_tokens = set(_UNIVERSITY_PATTERN.findall(question))
    school_matched: list[dict[str, Any]] = []
    for candidate in candidates:
        name = _candidate_university_name(candidate)
        if name and name in question:
            school_matched.append(dict(candidate))
    if school_matched:
        group_matched = [
            candidate
            for candidate in school_matched
            if _mentions_major_group(
                question,
                str(candidate.get("major_group") or ""),
            )
        ]
        return group_matched or school_matched

    matched = []
    for candidate in candidates:
        title = str(candidate.get("title") or "")
        body = str(candidate.get("body") or "")
        if question_tokens and any(
            token in title or token in body
            for token in question_tokens
        ):
            matched.append(dict(candidate))
    return matched


def _clean_major_group(value: Any) -> str:
    group = str(value or "").strip()
    if not group:
        return ""
    for left, right in (("（", "）"), ("(", ")")):
        if group.startswith(left) and group.endswith(right):
            group = group[1:-1].strip()
            break
    return group


def _mentions_major_group(question: str, group: str) -> bool:
    clean = _clean_major_group(group)
    if not clean:
        return False
    escaped = re.escape(clean)
    return (
        re.search(
            rf"(?<![0-9A-Za-z]){escaped}\s*(?:专业)?组",
            question,
            re.IGNORECASE,
        )
        is not None
        or re.search(
            rf"(?<![0-9A-Za-z])[（(]\s*{escaped}\s*[）)]"
            r"\s*(?:专业)?组",
            question,
            re.IGNORECASE,
        )
        is not None
        or re.search(
            rf"专业组\s*(?:[（(]\s*{escaped}\s*[）)]|"
            rf"{escaped}(?![0-9A-Za-z]))",
            question,
            re.IGNORECASE,
        )
        is not None
    )


def _candidate_university_name(section: Mapping[str, Any]) -> str:
    name = str(section.get("university_name") or "").strip()
    if name:
        return name
    title = str(section.get("title") or "")
    match = _UNIVERSITY_PATTERN.search(title)
    return match.group(0) if match is not None else ""


def _claims_by_evidence(
    verification_report: Mapping[str, Any],
) -> dict[str, tuple[str, ...]]:
    refs: dict[str, list[str]] = {}
    for claim in _mapping_sequence(verification_report.get("claims")):
        claim_id = str(claim.get("claim_id") or "").strip()
        if not claim_id:
            continue
        for evidence_id in _string_tuple(claim.get("checked_against")):
            refs.setdefault(evidence_id, []).append(claim_id)
    return {
        evidence_id: tuple(_unique(claim_ids))
        for evidence_id, claim_ids in refs.items()
    }


def _citation_view(
    raw: Mapping[str, Any],
) -> ReportExplanationCitationView | None:
    evidence_id = str(raw.get("evidence_id") or "").strip()
    if not evidence_id:
        return None
    return ReportExplanationCitationView(
        evidence_id=evidence_id,
        evidence_type=str(raw.get("evidence_type") or "").strip(),
        label=str(raw.get("label") or "").strip(),
        source_uri=str(raw.get("source_uri") or "").strip(),
        section_path=str(raw.get("section_path") or "").strip(),
        release_id=str(raw.get("release_id") or "").strip(),
        content_sha256=str(raw.get("content_sha256") or "").strip(),
        excerpt=str(raw.get("excerpt") or "").strip(),
        applicable_candidate_refs=_string_tuple(
            raw.get("applicable_candidate_refs")
        ),
        applicable_candidate_labels=_string_tuple(
            raw.get("applicable_candidate_labels")
        ),
    )


def citation_view_from_payload(
    raw: Mapping[str, Any],
) -> ReportExplanationCitationView | None:
    return _citation_view(raw)


def _report_limitations(
    *,
    payload: Mapping[str, Any],
    report: Mapping[str, Any],
) -> list[str]:
    values: list[str] = []
    for fact in _string_tuple(report.get("unverified_facts")):
        if fact and fact != "无。":
            values.append(f"待核验：{fact}")
    for key, source in (
        ("risk_notice", payload),
        ("no_admission_guarantee", payload),
        ("disclaimer", payload),
        ("risk_notice", report),
        ("no_admission_guarantee", report),
        ("disclaimer", report),
    ):
        text = str(source.get(key) or "").strip()
        if text:
            values.append(text)
    return _unique(values)


def _suggested_followups(
    *,
    status: str,
    chosen: Sequence[Mapping[str, Any]],
) -> list[str]:
    if status != EXPLANATION_STATUS_ANSWERED or not chosen:
        return []
    name = _candidate_university_name(chosen[0])
    group = _clean_major_group(chosen[0].get("major_group"))
    label = f"{name} {group}专业组" if name and group else name
    suggestions = []
    if label:
        suggestions.append(f"{label}的录取风险是什么？")
    suggestions.append("这份方案包含哪些院校专业组？")
    return suggestions


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mapping_sequence(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return ()
    return tuple(
        _unique(
            str(item).strip()
            for item in value
            if isinstance(item, str) and item.strip()
        )
    )


def _unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
