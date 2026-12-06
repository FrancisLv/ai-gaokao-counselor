"""自然语言画像采集中可跨轮追踪的未解决问题。"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable

QUESTION = "QUESTION"
UNSUPPORTED_REQUIREMENT = "UNSUPPORTED_REQUIREMENT"
ISSUE_KINDS = {QUESTION, UNSUPPORTED_REQUIREMENT}


@dataclass(frozen=True, slots=True)
class IntakeIssue:
    issue_id: str
    kind: str
    text: str


def _canonical_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def make_intake_issue(kind: str, text: str) -> IntakeIssue:
    if kind not in ISSUE_KINDS:
        raise ValueError("画像采集问题类型非法")
    canonical = _canonical_text(text)
    if not canonical:
        raise ValueError("画像采集问题不能为空")
    digest = hashlib.sha256(f"{kind}\0{canonical}".encode("utf-8")).hexdigest()
    return IntakeIssue(f"intake-{digest[:20]}", kind, canonical)


def issues_from_view(view: Any) -> tuple[IntakeIssue, ...]:
    """读取新结构；兼容旧的 questions/unsupported_requirements 快照。"""
    if not isinstance(view, dict):
        return ()
    raw_issues = view.get("issues")
    issues: list[IntakeIssue] = []
    if isinstance(raw_issues, list):
        for raw in raw_issues:
            if not isinstance(raw, dict):
                continue
            issue_id = raw.get("issue_id")
            kind = raw.get("kind")
            text = raw.get("text")
            if (
                isinstance(issue_id, str)
                and issue_id.strip()
                and kind in ISSUE_KINDS
                and isinstance(text, str)
                and text.strip()
            ):
                issues.append(IntakeIssue(issue_id.strip(), kind, _canonical_text(text)))
    if issues:
        return _deduplicate(issues)
    if view.get("status") == "FORM_REQUIRED":
        # 旧版 FORM_REQUIRED 的 questions 只是表单降级提示，不是待解决画像问题。
        return ()
    for kind, key in (
        (QUESTION, "questions"),
        (UNSUPPORTED_REQUIREMENT, "unsupported_requirements"),
    ):
        raw = view.get(key)
        if isinstance(raw, list):
            for text in raw:
                if isinstance(text, str) and text.strip():
                    issues.append(make_intake_issue(kind, text))
    return _deduplicate(issues)


def _deduplicate(issues: Iterable[IntakeIssue]) -> tuple[IntakeIssue, ...]:
    by_id: dict[str, IntakeIssue] = {}
    for issue in issues:
        by_id.setdefault(issue.issue_id, issue)
    return tuple(sorted(by_id.values(), key=lambda item: (item.kind, item.text, item.issue_id)))


def merge_intake_issues(
    pending: Iterable[IntakeIssue],
    *,
    questions: Iterable[str] = (),
    unsupported_requirements: Iterable[str] = (),
    resolved_issue_ids: Iterable[str] = (),
) -> tuple[IntakeIssue, ...]:
    """模型漏掉旧问题时仍保留；只有本次明确解决提议才能移除。"""
    resolved = set(resolved_issue_ids)
    merged = [issue for issue in pending if issue.issue_id not in resolved]
    merged.extend(make_intake_issue(QUESTION, text) for text in questions)
    merged.extend(
        make_intake_issue(UNSUPPORTED_REQUIREMENT, text)
        for text in unsupported_requirements
    )
    return _deduplicate(merged)


def split_intake_issues(
    issues: Iterable[IntakeIssue],
) -> tuple[list[str], list[str]]:
    ordered = _deduplicate(issues)
    return (
        [issue.text for issue in ordered if issue.kind == QUESTION],
        [
            issue.text
            for issue in ordered
            if issue.kind == UNSUPPORTED_REQUIREMENT
        ],
    )


def issue_payload(issues: Iterable[IntakeIssue]) -> list[dict[str, str]]:
    return [
        {"issue_id": issue.issue_id, "kind": issue.kind, "text": issue.text}
        for issue in _deduplicate(issues)
    ]
