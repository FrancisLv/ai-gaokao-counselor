"""Global health prerequisite state, policy baseline, and deterministic copy."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

import psycopg


GLOBAL_HEALTH_POLICY_IDENTITY_ID = (
    "national_physical_exam_guidance_2003"
)
GLOBAL_HEALTH_QUESTION_VERSION = "global-health-v1"
GLOBAL_HEALTH_INTERRUPT_KIND = "GLOBAL_HEALTH_PREREQUISITE"
GLOBAL_HEALTH_QUESTION_KEY = "global_health.confirm"
GLOBAL_HEALTH_STATE_UNCONFIRMED = "UNCONFIRMED"
GLOBAL_HEALTH_STATE_CONFIRMED_NONE = "CONFIRMED_NONE"
GLOBAL_HEALTH_STATE_STOPPED = "STOPPED"
GLOBAL_HEALTH_ANSWER_NONE = "NONE"
GLOBAL_HEALTH_ANSWER_PRESENT = "PRESENT"
GLOBAL_HEALTH_ANSWER_UNSURE = "UNSURE"
GLOBAL_HEALTH_ANSWER_CLEAR = "CLEAR"
GLOBAL_HEALTH_ANSWERS = frozenset(
    {
        GLOBAL_HEALTH_ANSWER_NONE,
        GLOBAL_HEALTH_ANSWER_PRESENT,
        GLOBAL_HEALTH_ANSWER_UNSURE,
    }
)
GLOBAL_HEALTH_SUBMITTABLE_ANSWERS = GLOBAL_HEALTH_ANSWERS | {
    GLOBAL_HEALTH_ANSWER_CLEAR,
}
GLOBAL_HEALTH_POLICY_UNAVAILABLE = "GLOBAL_HEALTH_POLICY_UNAVAILABLE"
GLOBAL_HEALTH_STOPPED_REASON = "GLOBAL_HEALTH_PREREQUISITE_STOPPED"

GLOBAL_HEALTH_TITLE = "健康前置确认"
GLOBAL_HEALTH_PROMPT = (
    "请确认：你是否属于《普通高等学校招生体检工作指导意见》"
    "第一条列出的严重疾病范围（以官方原文及所列例外为准）？"
)
GLOBAL_HEALTH_BOUNDARY_NOTICE = (
    "系统无法代替学校或医疗机构进行体检与录取资格认定。"
    "选择“有”或“不确定”只会停止生成个性化推荐，"
    "并非医学诊断或学校录取结论；你不需要填写具体病名、"
    "诊断、病历或治疗信息。"
)
GLOBAL_HEALTH_OPTION_LABELS = ("没有", "有", "不确定")

_REQUIRED_ARTICLE_ONE_PATHS = frozenset(
    {
        "article-1",
        "article-1/item-1",
        "article-1/item-2",
        "article-1/item-3",
        "article-1/item-4",
        "article-1/item-5",
        "article-1/item-6",
        "article-1/item-6/subitem-1",
        "article-1/item-6/subitem-2",
        "article-1/item-6/subitem-3",
    }
)
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class GlobalHealthPolicyUnavailable(Exception):
    """The active reviewed national physical-exam baseline is unusable."""


@dataclass(frozen=True, slots=True)
class GlobalHealthPolicyClauseView:
    clause_path: str
    clause_heading: str
    clause_text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "clause_path": self.clause_path,
            "clause_heading": self.clause_heading,
            "clause_text": self.clause_text,
        }


@dataclass(frozen=True, slots=True)
class GlobalHealthPolicyView:
    policy_identity_id: str
    policy_title: str
    document_number: str
    issuers: tuple[str, ...]
    revision_id: str
    revision_label: str
    revision_status: str
    clause_id: str
    clause_path: str
    clause_heading: str
    clause_text: str
    clauses: tuple[GlobalHealthPolicyClauseView, ...]
    official_url: str
    user_facing_url: str
    backup_url: str
    revision_sha256: str
    clause_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_identity_id": self.policy_identity_id,
            "policy_title": self.policy_title,
            "document_number": self.document_number,
            "issuers": list(self.issuers),
            "revision_id": self.revision_id,
            "revision_label": self.revision_label,
            "revision_status": self.revision_status,
            "clause_id": self.clause_id,
            "clause_path": self.clause_path,
            "clause_heading": self.clause_heading,
            "clause_text": self.clause_text,
            "clauses": [item.to_dict() for item in self.clauses],
            "official_url": self.official_url,
            "user_facing_url": self.user_facing_url,
            "backup_url": self.backup_url,
            "revision_sha256": self.revision_sha256,
            "clause_sha256": self.clause_sha256,
        }


@dataclass(frozen=True, slots=True)
class GlobalHealthQuestionView:
    question_version: str
    title: str
    prompt: str
    boundary_notice: str
    options: tuple[str, ...]
    policy: GlobalHealthPolicyView

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_version": self.question_version,
            "title": self.title,
            "prompt": self.prompt,
            "boundary_notice": self.boundary_notice,
            "options": list(self.options),
            "policy": self.policy.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class GlobalHealthPrerequisiteView:
    state: str
    question_version: str
    policy_available: bool
    unavailable_reason: str
    question: GlobalHealthQuestionView | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "question_version": self.question_version,
            "policy_available": self.policy_available,
            "unavailable_reason": self.unavailable_reason,
            "question": (
                self.question.to_dict()
                if self.question is not None
                else None
            ),
        }


@dataclass(frozen=True, slots=True)
class GlobalHealthStateRecord:
    state: str
    question_version: str
    policy_identity_id: str
    policy_revision_id: str
    revision_sha256: str


def normalize_global_health_answer(
    answer: str,
    *,
    allow_clear: bool = False,
) -> str:
    normalized = str(answer or "").strip().upper()
    allowed = (
        GLOBAL_HEALTH_SUBMITTABLE_ANSWERS
        if allow_clear
        else GLOBAL_HEALTH_ANSWERS
    )
    if normalized not in allowed:
        raise ValueError("GLOBAL_HEALTH_ANSWER_INVALID")
    if normalized == GLOBAL_HEALTH_ANSWER_NONE:
        return GLOBAL_HEALTH_STATE_CONFIRMED_NONE
    if normalized == GLOBAL_HEALTH_ANSWER_CLEAR:
        return GLOBAL_HEALTH_STATE_UNCONFIRMED
    # “有”“不确定”和拒绝/关闭只保存同一个粗粒度停止状态。
    return GLOBAL_HEALTH_STATE_STOPPED


def global_health_state_lock_key(principal_id: str) -> str:
    return f"global-health-principal:{principal_id}"


async def load_active_global_health_policy(
    conn: psycopg.AsyncConnection,
) -> GlobalHealthPolicyView:
    rows = await (
        await conn.execute(
            """
            SELECT document.policy_identity_id,
                   document.canonical_title,
                   document.document_number,
                   document.issuers,
                   revision.id AS revision_id,
                   COALESCE(revision.revision_label, '') AS revision_label,
                   revision.review_status,
                   COALESCE(revision.reviewed_by, '') AS reviewed_by,
                   revision.reviewed_at,
                   COALESCE(revision.official_url, '') AS official_url,
                   COALESCE(revision.user_facing_url, '') AS user_facing_url,
                   COALESCE(revision.backup_url, '') AS backup_url,
                   revision.content_sha256::text AS revision_sha256
            FROM shared_policy_document document
            JOIN policy_doc revision
              ON revision.policy_identity_id =
                 document.policy_identity_id
            WHERE document.policy_identity_id = %s
              AND revision.review_status = 'ACTIVE'
            ORDER BY revision.reviewed_at DESC NULLS LAST,
                     revision.id
            LIMIT 2
            """,
            (GLOBAL_HEALTH_POLICY_IDENTITY_ID,),
        )
    ).fetchall()
    if len(rows) != 1:
        raise GlobalHealthPolicyUnavailable(
            GLOBAL_HEALTH_POLICY_UNAVAILABLE
        )
    revision = rows[0]
    if (
        not str(revision["canonical_title"] or "").strip()
        or not str(revision["document_number"] or "").strip()
        or not str(revision["official_url"] or "").strip()
        or not str(revision["reviewed_by"] or "").strip()
        or revision["reviewed_at"] is None
        or revision["review_status"] != "ACTIVE"
        or not _SHA256_PATTERN.fullmatch(
            str(revision["revision_sha256"] or "")
        )
    ):
        raise GlobalHealthPolicyUnavailable(
            GLOBAL_HEALTH_POLICY_UNAVAILABLE
        )

    clauses = await (
        await conn.execute(
            """
            SELECT policy_clause_id, clause_path, heading, text,
                   content_sha256::text AS content_sha256, ordinal
            FROM shared_policy_clause
            WHERE policy_revision_id = %s
              AND (
                  clause_path = 'article-1'
                  OR clause_path LIKE 'article-1/%%'
              )
            ORDER BY ordinal, policy_clause_id
            """,
            (revision["revision_id"],),
        )
    ).fetchall()
    by_path: dict[str, dict[str, Any]] = {}
    for clause in clauses:
        path = str(clause["clause_path"] or "")
        text = str(clause["text"] or "")
        expected_hash = str(clause["content_sha256"] or "")
        if (
            not path
            or not text.strip()
            or not _SHA256_PATTERN.fullmatch(expected_hash)
            or hashlib.sha256(text.encode("utf-8")).hexdigest()
            != expected_hash
        ):
            raise GlobalHealthPolicyUnavailable(
                GLOBAL_HEALTH_POLICY_UNAVAILABLE
            )
        by_path[path] = dict(clause)
    if not _REQUIRED_ARTICLE_ONE_PATHS.issubset(by_path):
        raise GlobalHealthPolicyUnavailable(
            GLOBAL_HEALTH_POLICY_UNAVAILABLE
        )
    root = by_path["article-1"]
    policy_clauses = tuple(
        GlobalHealthPolicyClauseView(
            clause_path=str(clause["clause_path"]),
            clause_heading=str(clause["heading"] or ""),
            clause_text=str(clause["text"]),
        )
        for clause in clauses
        if str(clause["clause_path"]) != "article-1"
    )
    return GlobalHealthPolicyView(
        policy_identity_id=str(revision["policy_identity_id"]),
        policy_title=str(revision["canonical_title"]),
        document_number=str(revision["document_number"]),
        issuers=tuple(str(item) for item in revision["issuers"]),
        revision_id=str(revision["revision_id"]),
        revision_label=str(revision["revision_label"]),
        revision_status=str(revision["review_status"]),
        clause_id=str(root["policy_clause_id"]),
        clause_path=str(root["clause_path"]),
        clause_heading=str(root["heading"] or ""),
        clause_text=str(root["text"]),
        clauses=policy_clauses,
        official_url=str(revision["official_url"]),
        user_facing_url=str(revision["user_facing_url"]),
        backup_url=str(revision["backup_url"]),
        revision_sha256=str(revision["revision_sha256"]),
        clause_sha256=str(root["content_sha256"]),
    )


async def load_global_health_state(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
) -> GlobalHealthStateRecord | None:
    row = await (
        await conn.execute(
            """
            SELECT state, question_version, policy_identity_id,
                   policy_revision_id, revision_sha256::text
            FROM principal_global_health_prerequisite_state
            WHERE principal_id = %s
            """,
            (principal_id,),
        )
    ).fetchone()
    if row is None:
        return None
    return GlobalHealthStateRecord(
        state=str(row["state"]),
        question_version=str(row["question_version"]),
        policy_identity_id=str(row["policy_identity_id"]),
        policy_revision_id=str(row["policy_revision_id"]),
        revision_sha256=str(row["revision_sha256"]),
    )


async def load_global_health_transition_target(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
    idempotency_key: str,
) -> str | None:
    row = await (
        await conn.execute(
            """
            SELECT target_state
            FROM principal_global_health_prerequisite_transition
            WHERE principal_id = %s
              AND idempotency_key = %s
            """,
            (principal_id, idempotency_key),
        )
    ).fetchone()
    return str(row["target_state"]) if row is not None else None


async def store_global_health_transition(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
    idempotency_key: str,
    target_state: str,
    policy_identity_id: str | None = None,
    policy_revision_id: str | None = None,
    revision_sha256: str | None = None,
    question_version: str = GLOBAL_HEALTH_QUESTION_VERSION,
) -> None:
    await conn.execute(
        """
        INSERT INTO principal_global_health_prerequisite_transition (
            principal_id, idempotency_key, target_state,
            question_version, policy_identity_id, policy_revision_id,
            revision_sha256
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            principal_id,
            idempotency_key,
            target_state,
            question_version,
            policy_identity_id,
            policy_revision_id,
            revision_sha256,
        ),
    )


async def clear_global_health_state(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
) -> None:
    await conn.execute(
        """
        DELETE FROM principal_global_health_prerequisite_state
        WHERE principal_id = %s
        """,
        (principal_id,),
    )


async def global_health_content_block_reason(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
) -> str:
    record = await load_global_health_state(
        conn,
        principal_id=principal_id,
    )
    if (
        record is not None
        and record.state == GLOBAL_HEALTH_STATE_STOPPED
    ):
        return GLOBAL_HEALTH_STOPPED_REASON
    return ""


async def store_global_health_state(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
    state: str,
    policy_identity_id: str,
    policy_revision_id: str,
    revision_sha256: str,
    question_version: str = GLOBAL_HEALTH_QUESTION_VERSION,
) -> None:
    if state not in {
        GLOBAL_HEALTH_STATE_CONFIRMED_NONE,
        GLOBAL_HEALTH_STATE_STOPPED,
    }:
        raise ValueError("GLOBAL_HEALTH_STATE_INVALID")
    if not _SHA256_PATTERN.fullmatch(revision_sha256):
        raise ValueError("GLOBAL_HEALTH_POLICY_HASH_INVALID")
    await conn.execute(
        """
        INSERT INTO principal_global_health_prerequisite_state (
            principal_id, state, question_version,
            policy_identity_id, policy_revision_id, revision_sha256,
            updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp())
        ON CONFLICT (principal_id) DO UPDATE SET
            state = EXCLUDED.state,
            question_version = EXCLUDED.question_version,
            policy_identity_id = EXCLUDED.policy_identity_id,
            policy_revision_id = EXCLUDED.policy_revision_id,
            revision_sha256 = EXCLUDED.revision_sha256,
            updated_at = clock_timestamp()
        """,
        (
            principal_id,
            state,
            question_version,
            policy_identity_id,
            policy_revision_id,
            revision_sha256,
        ),
    )


def build_global_health_question(
    policy: GlobalHealthPolicyView,
) -> GlobalHealthQuestionView:
    return GlobalHealthQuestionView(
        question_version=GLOBAL_HEALTH_QUESTION_VERSION,
        title=GLOBAL_HEALTH_TITLE,
        prompt=GLOBAL_HEALTH_PROMPT,
        boundary_notice=GLOBAL_HEALTH_BOUNDARY_NOTICE,
        options=GLOBAL_HEALTH_OPTION_LABELS,
        policy=policy,
    )


async def load_global_health_prerequisite_view(
    conn: psycopg.AsyncConnection,
    *,
    principal_id: str,
) -> GlobalHealthPrerequisiteView:
    record = await load_global_health_state(
        conn,
        principal_id=principal_id,
    )
    state = (
        record.state
        if record is not None
        else GLOBAL_HEALTH_STATE_UNCONFIRMED
    )
    try:
        policy = await load_active_global_health_policy(conn)
    except GlobalHealthPolicyUnavailable:
        return GlobalHealthPrerequisiteView(
            state=state,
            question_version=GLOBAL_HEALTH_QUESTION_VERSION,
            policy_available=False,
            unavailable_reason=GLOBAL_HEALTH_POLICY_UNAVAILABLE,
            question=None,
        )
    return GlobalHealthPrerequisiteView(
        state=state,
        question_version=GLOBAL_HEALTH_QUESTION_VERSION,
        policy_available=True,
        unavailable_reason="",
        question=build_global_health_question(policy),
    )
