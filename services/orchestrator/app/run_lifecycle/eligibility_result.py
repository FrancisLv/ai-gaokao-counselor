"""正式报告无法生成时返回的点名专业组资格结果投影。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from app.run_lifecycle.models import (
    EligibilityResultView,
    ReportExplanationActionView,
)


ELIGIBILITY_RESULT_SCHEMA_VERSION = "formal-eligibility-result-v1"


def normalize_eligibility_result_view(
    *,
    result_version: UUID,
    run_id: UUID,
    payload: Mapping[str, Any] | None,
) -> EligibilityResultView:
    raw = payload if isinstance(payload, Mapping) else {}
    qualifications = []
    for item in raw.get("qualification_results") or ():
        if not isinstance(item, Mapping):
            continue
        status = str(item.get("status") or "").strip().upper()
        university_code = str(
            item.get("university_code") or ""
        ).strip()
        major_group = str(item.get("major_group") or "").strip()
        if not status or not major_group or (
            not university_code and not item.get("university_name")
        ):
            continue
        qualifications.append({
            "candidate_ref": str(
                item.get("candidate_ref") or ""
            ).strip(),
            "university_code": university_code,
            "university_id": _int(item.get("university_id")),
            "university_name": str(
                item.get("university_name") or ""
            ).strip(),
            "major_group": major_group,
            "school_id": str(item.get("school_id") or "").strip(),
            "status": status,
            "reason_details": _string_list(
                item.get("reason_details")
            ),
            "recommended": bool(item.get("recommended")),
            "pending_target": bool(
                item.get("pending_target")
            ),
        })
    actions = []
    for item in raw.get("suggested_actions") or ():
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "").strip()
        label = str(item.get("label") or "").strip()
        if not kind or not label:
            continue
        actions.append(
            ReportExplanationActionView(
                kind=kind,
                label=label,
                message_text=str(
                    item.get("message_text") or ""
                ).strip(),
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
    return EligibilityResultView(
        result_version=result_version,
        run_id=run_id,
        status=str(raw.get("status") or "TARGET_ONLY").strip(),
        answer=str(raw.get("answer") or "").strip(),
        qualification_results=tuple(qualifications),
        suggested_actions=tuple(actions),
        degraded=bool(raw.get("degraded", False)),
        degradation_reason=str(
            raw.get("degradation_reason") or ""
        ).strip(),
        schema_version=str(
            raw.get("schema_version")
            or ELIGIBILITY_RESULT_SCHEMA_VERSION
        ).strip(),
    )


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return list(dict.fromkeys(
        str(item).strip()
        for item in value
        if str(item).strip()
    ))


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
