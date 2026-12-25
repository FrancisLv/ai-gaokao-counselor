"""Human sign-off and contract checks for shadow comparison reports."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from charter_clause_context_shadow_contract import (
    shadow_report_contract_blockers,
    shadow_report_version_for,
)


def review_signoff_blockers(
    report: Mapping[str, Any],
) -> list[str]:
    return shadow_report_contract_blockers(report)


def finalize_clause_context_shadow_review(
    report: Mapping[str, Any],
    *,
    decisions: Sequence[Mapping[str, Any]],
    reviewed_by: str,
    reviewed_at: str = "",
) -> dict[str, Any]:
    """Attach explicit human review decisions without mutating the raw report."""
    reviewer = str(reviewed_by or "").strip()
    if not reviewer:
        raise ValueError("CHARTER_RULE_SHADOW_REVIEWER_REQUIRED")
    if str(report.get("report_version") or "") != (
        shadow_report_version_for(
            report.get("shadow_version")
        )
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_REPORT_VERSION_INVALID"
        )
    blockers = review_signoff_blockers(report)
    if blockers:
        raise ValueError(
            "CHARTER_RULE_SHADOW_SIGNOFF_BLOCKED:"
            + ",".join(blockers)
        )
    resolved_reviewed_at = (
        reviewed_at.strip()
        or datetime.now(timezone.utc).isoformat()
    )
    critical_diffs = {
        str(item.get("diff_id") or ""): dict(item)
        for item in report.get("critical_diffs") or ()
        if isinstance(item, Mapping)
    }
    raw_critical_diffs = list(report.get("critical_diffs") or ())
    if (
        "" in critical_diffs
        or len(critical_diffs) != len(raw_critical_diffs)
        or int(report.get("critical_diff_count") or -1)
        != len(critical_diffs)
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_DIFF_SET_INVALID"
        )
    dispositions: dict[str, dict[str, Any]] = {}
    for raw_decision in decisions:
        if not isinstance(raw_decision, Mapping):
            raise ValueError(
                "CHARTER_RULE_SHADOW_DISPOSITION_INVALID"
            )
        diff_id = str(raw_decision.get("diff_id") or "").strip()
        decision = str(
            raw_decision.get("decision") or ""
        ).strip().upper()
        note = str(raw_decision.get("note") or "").strip()
        if diff_id not in critical_diffs:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_UNKNOWN:" + diff_id
            )
        if diff_id in dispositions:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_DUPLICATE:" + diff_id
            )
        if decision not in {"ACCEPTED", "RESOLVED"}:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_DECISION_INVALID:"
                + diff_id
            )
        if not note:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_NOTE_REQUIRED:"
                + diff_id
            )
        dispositions[diff_id] = {
            "diff_id": diff_id,
            "kind": str(
                critical_diffs[diff_id].get("kind") or ""
            ),
            "decision": decision,
            "note": note,
            "reviewed_by": reviewer,
            "reviewed_at": resolved_reviewed_at,
        }
    missing = sorted(set(critical_diffs) - set(dispositions))
    if missing:
        raise ValueError(
            "CHARTER_RULE_SHADOW_DIFF_UNREVIEWED:"
            + ",".join(missing)
        )
    signed = dict(report)
    signed.update(
        {
            "critical_diff_dispositions": [
                dispositions[diff_id]
                for diff_id in sorted(dispositions)
            ],
            "review_status": "PASS",
            "reviewed_by": reviewer,
            "reviewed_at": resolved_reviewed_at,
        }
    )
    return signed
