"""Validated release targets for evidence-only real-model evaluation."""
from __future__ import annotations

from typing import Any, Mapping

from app.run_lifecycle.release_runtime import (
    RUNTIME_RELEASE_SWITCH_SELECTION_SQL,
)


EVALUATION_TARGET_STAGING = "staging"
EVALUATION_TARGET_ACTIVE = "active"
EVALUATION_TARGETS = frozenset({
    EVALUATION_TARGET_STAGING,
    EVALUATION_TARGET_ACTIVE,
})


class ReleaseEvaluationTargetError(ValueError):
    """The requested release is not valid for the selected evaluation mode."""

    reason = "RELEASE_UNAVAILABLE"


def normalize_evaluation_target(value: str | None) -> str:
    target = str(value or EVALUATION_TARGET_STAGING).strip().lower()
    if target not in EVALUATION_TARGETS:
        raise ValueError(
            "evaluation target 必须是 staging 或 active"
        )
    return target


def validate_release_for_evaluation(
    conn,
    release_id: str,
    target: str | None = EVALUATION_TARGET_STAGING,
) -> Mapping[str, Any]:
    normalized_target = normalize_evaluation_target(target)
    cleaned_release_id = str(release_id or "").strip()
    if not cleaned_release_id:
        raise ReleaseEvaluationTargetError(
            "评测目标 release_id 不能为空"
        )
    release = conn.execute(
        """
        SELECT status, revoked_at, manifest
        FROM release
        WHERE release_id = %s
        """,
        (cleaned_release_id,),
    ).fetchone()
    if release is None or release["revoked_at"] is not None:
        raise ReleaseEvaluationTargetError(
            "评测目标 release 不存在或已撤销"
        )
    if normalized_target == EVALUATION_TARGET_STAGING:
        if release["status"] != "STAGING":
            raise ReleaseEvaluationTargetError(
                "STAGING 评测只接受未撤销的 STAGING release"
            )
        return release

    if release["status"] != "PUBLISHED":
        raise ReleaseEvaluationTargetError(
            "active release 评测只接受已发布的 release"
        )
    active = conn.execute(
        f"""
        SELECT {RUNTIME_RELEASE_SWITCH_SELECTION_SQL} AS release_id
        """
    ).fetchone()
    if (
        active is None
        or active["release_id"] != cleaned_release_id
    ):
        raise ReleaseEvaluationTargetError(
            "active release 评测只接受当前 active release"
        )
    return release
