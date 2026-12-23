"""Shared verification for persisted rule-extraction rollout evidence."""
from __future__ import annotations

import re
from typing import Any, Mapping

from canonical_json import jsonable, sha256_json
from charter_clause_context_shadow import (
    BASELINE_EXTRACTION_VERSION,
    SHADOW_COVERAGE_CATEGORIES,
    SHADOW_REPORT_VERSION,
)
from charter_clause_context_contract import (
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
)


_HEX_64 = re.compile(r"^[0-9a-f]{64}$")


def _sha256_json(value: Any) -> str:
    return sha256_json(jsonable(value))


def verify_persisted_eval_attestation(
    row: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
) -> dict[str, Any]:
    expected_id = str(eval_run_identity.get("eval_attestation_id") or "")
    expected_sha256 = str(eval_run_identity.get("report_sha256") or "")
    row_id = str(row.get("eval_attestation_id") or "")
    report_sha256 = str(row.get("report_sha256") or "")
    report = row.get("report")
    if (
        not expected_id
        or not expected_sha256
        or row_id != expected_id
        or report_sha256 != expected_sha256
        or not isinstance(report, Mapping)
        or _sha256_json(report) != report_sha256
    ):
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_INTEGRITY_FAILED")
    if (
        str(row.get("dataset_version") or "")
        != str(report.get("dataset_version") or "")
        or str(row.get("dataset_sha256") or "")
        != str(report.get("dataset_sha256") or "")
        or str(row.get("owner_status") or "")
        != str(report.get("owner_status") or "")
        or str(row.get("gate_status") or "")
        != str(report.get("gate_status") or "")
    ):
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_COLUMN_MISMATCH")
    metrics = report.get("metrics")
    if not isinstance(metrics, Mapping):
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_METRICS_MISSING")
    identity = report.get("dataset_identity")
    if not isinstance(identity, Mapping):
        raise ValueError(
            "CHARTER_RULE_EVAL_ATTESTATION_DATASET_IDENTITY_MISSING"
        )
    for key in (
        "prompt_version",
        "schema_version",
        "unitization_version",
        "hard_cue_inventory_version",
    ):
        expected = str(eval_run_identity.get(key) or "")
        if expected and str(identity.get(key) or "") != expected:
            raise ValueError(
                "CHARTER_RULE_EVAL_ATTESTATION_VERSION_MISMATCH:"
                f"{key}"
            )
    return {
        "evidence_source": "PERSISTED_ATTESTATION",
        "eval_attestation_id": row_id,
        "eval_report_sha256": report_sha256,
        "dataset_version": str(row.get("dataset_version") or ""),
        "dataset_sha256": str(row.get("dataset_sha256") or ""),
        "dataset_owner_status": str(row.get("owner_status") or ""),
        "eval_gate_status": str(row.get("gate_status") or ""),
        "quality_mode": str(report.get("quality_mode") or ""),
        "authoritative_quality": bool(
            report.get("authoritative_quality") is True
        ),
        "model_identity": dict(
            report.get("model_identity")
            if isinstance(report.get("model_identity"), Mapping)
            else {}
        ),
        "partition_case_counts": dict(
            report.get("partition_case_counts")
            if isinstance(report.get("partition_case_counts"), Mapping)
            else {}
        ),
        "high_risk_recall": float(metrics.get("high_risk_recall") or 0),
        "unsafe_scope_expansion_count": int(
            metrics.get("unsafe_scope_expansion_count") or 0
        ),
        "unlocatable_evidence_count": int(
            metrics.get("unlocatable_evidence_count") or 0
        ),
        "unresolved_unit_count": int(
            metrics.get("unresolved_unit_count") or 0
        ),
        "critical_failed_case_ids": list(
            report.get("critical_failed_case_ids") or ()
        ),
        "rollback_drill_status": str(
            report.get("rollback_drill_status") or ""
        ),
        "prompt_version": str(identity.get("prompt_version") or ""),
        "schema_version": str(identity.get("schema_version") or ""),
        "unitization_version": str(
            identity.get("unitization_version") or ""
        ),
        "hard_cue_inventory_version": str(
            identity.get("hard_cue_inventory_version") or ""
        ),
        "dataset_identity": dict(identity),
    }


def verify_persisted_shadow_attestation(
    row: Mapping[str, Any],
    *,
    shadow_batch_id: str,
    shadow_review_sha256: str,
) -> dict[str, Any]:
    report = row.get("report")
    report_sha256 = str(row.get("report_sha256") or "")
    if (
        str(row.get("batch_id") or "") != shadow_batch_id
        or report_sha256 != shadow_review_sha256
        or not isinstance(report, Mapping)
        or _sha256_json(report) != report_sha256
        or str(row.get("diff_sha256") or "")
        != str(report.get("diff_sha256") or "")
    ):
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_INTEGRITY_FAILED")
    if row.get("real_batch") is not True:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_NOT_REAL_BATCH")
    if str(row.get("model_mode") or "") in {"", "SCRIPTED_FIXTURE"}:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_MODEL_NOT_REAL")
    result = {
        "evidence_source": "PERSISTED_ATTESTATION",
        "shadow_review_id": str(row.get("shadow_review_id") or ""),
        "shadow_batch_id": str(row.get("batch_id") or ""),
        "shadow_review_sha256": report_sha256,
        "shadow_review_status": str(row.get("review_status") or ""),
        "critical_diff_dispositions": list(
            row.get("critical_diff_dispositions") or ()
        ),
    }
    if report.get("report_version") != SHADOW_REPORT_VERSION:
        return result

    snapshot = str(row.get("source_snapshot_sha256") or "")
    if (
        not _HEX_64.fullmatch(snapshot)
        or snapshot
        != str(report.get("source_snapshot_sha256") or "")
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_ATTESTATION_SOURCE_MISMATCH"
        )
    if (
        str(row.get("model_mode") or "")
        != str(report.get("model_mode") or "")
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_ATTESTATION_MODEL_MISMATCH"
        )
    if not _HEX_64.fullmatch(
        str(report.get("diff_sha256") or "")
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_ATTESTATION_DIFF_HASH_INVALID"
        )
    if (
        str(report.get("baseline_version") or "")
        != BASELINE_EXTRACTION_VERSION
        or str(report.get("shadow_version") or "")
        != SOURCE_UNIT_EXTRACTION_VERSION_V5
    ):
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_VERSION_INVALID")
    report_dispositions = list(
        report.get("critical_diff_dispositions") or ()
    )
    if report_dispositions != list(
        row.get("critical_diff_dispositions") or ()
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_ATTESTATION_DISPOSITIONS_MISMATCH"
        )
    critical_diffs = list(report.get("critical_diffs") or ())
    critical_ids = {
        str(item.get("diff_id") or "")
        for item in critical_diffs
        if isinstance(item, Mapping)
    }
    if (
        len(critical_ids) != len(critical_diffs)
        or "" in critical_ids
        or int(report.get("critical_diff_count") or -1)
        != len(critical_diffs)
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_ATTESTATION_DIFF_SET_INVALID"
        )
    if str(row.get("review_status") or "") == "PASS":
        if str(report.get("review_status") or "") != "PASS":
            raise ValueError(
                "CHARTER_RULE_SHADOW_ATTESTATION_REVIEW_NOT_SIGNED"
            )
        if not str(report.get("reviewed_by") or "").strip():
            raise ValueError(
                "CHARTER_RULE_SHADOW_ATTESTATION_REVIEWER_MISSING"
            )
        if any(
            not isinstance(item, Mapping)
            or not str(item.get("note") or "").strip()
            or not str(item.get("reviewed_by") or "").strip()
            for item in report_dispositions
        ):
            raise ValueError(
                "CHARTER_RULE_SHADOW_ATTESTATION_REVIEW_METADATA_MISSING"
            )
        disposition_ids = {
            str(item.get("diff_id") or "")
            for item in report_dispositions
            if isinstance(item, Mapping)
            and str(item.get("decision") or "").upper()
            in {"ACCEPTED", "RESOLVED"}
        }
        if (
            len(report_dispositions) != len(critical_ids)
            or disposition_ids != critical_ids
        ):
            raise ValueError(
                "CHARTER_RULE_SHADOW_ATTESTATION_DIFF_UNREVIEWED"
            )
    result.update(
        {
            "shadow_report_version": str(
                report.get("report_version") or ""
            ),
            "shadow_baseline_version": str(
                report.get("baseline_version") or ""
            ),
            "shadow_extraction_version": str(
                report.get("shadow_version") or ""
            ),
            "shadow_prompt_version": str(
                report.get("shadow_prompt_version") or ""
            ),
            "shadow_schema_key": str(
                report.get("shadow_schema_key") or ""
            ),
            "shadow_schema_version": str(
                report.get("shadow_schema_version") or ""
            ),
            "shadow_model_mode": str(
                report.get("model_mode") or ""
            ),
            "shadow_baseline_model_mode": str(
                report.get("baseline_model_mode") or ""
            ),
            "shadow_baseline_quality_mode": str(
                report.get("baseline_quality_mode") or ""
            ),
            "shadow_quality_mode": str(
                report.get("quality_mode") or ""
            ),
            "shadow_baseline_status": str(
                report.get("baseline_status") or ""
            ),
            "shadow_batch_status": str(
                report.get("shadow_status") or ""
            ),
            "shadow_source_snapshot_sha256": snapshot,
            "shadow_coverage_complete": bool(
                report.get("coverage_complete") is True
            ),
            "shadow_coverage_categories": list(
                report.get("coverage_categories") or ()
            ),
            "shadow_required_coverage_categories": list(
                SHADOW_COVERAGE_CATEGORIES
            ),
            "shadow_clause_context_audit": dict(
                report.get("clause_context_audit")
                if isinstance(
                    report.get("clause_context_audit"), Mapping
                )
                else {}
            ),
            "shadow_failure_count": int(
                (report.get("metrics") or {}).get("failure_count")
                or 0
            )
            if isinstance(report.get("metrics"), Mapping)
            else -1,
            "shadow_critical_diff_count": len(critical_diffs),
        }
    )
    return result


def verify_persisted_prefilter_evidence(
    conn,
    *,
    eval_attestation_id: str,
    shadow_review_id: str,
    prompt_version: str,
    schema_version: str,
    route_version: str,
) -> dict[str, Any]:
    blockers: list[str] = []
    eval_row = conn.execute(
        """
        SELECT eval_attestation_id, report_sha256, dataset_version,
               dataset_sha256, owner_status, gate_status, report
        FROM charter_rule_extraction_eval_attestation
        WHERE eval_attestation_id = %s
        """,
        (eval_attestation_id,),
    ).fetchone()
    shadow_row = conn.execute(
        """
        SELECT shadow_review_id, batch_id::text, report_sha256,
               diff_sha256, source_snapshot_sha256, model_mode,
               real_batch, review_status,
               critical_diff_dispositions, report
        FROM charter_rule_extraction_shadow_attestation
        WHERE shadow_review_id = %s
        """,
        (shadow_review_id,),
    ).fetchone()
    if eval_row is None:
        blockers.append("PREFILTER_EVAL_ATTESTATION_NOT_FOUND")
    if shadow_row is None:
        blockers.append("PREFILTER_SHADOW_ATTESTATION_NOT_FOUND")
    if eval_row is None or shadow_row is None:
        return {
            "status": "BLOCKED",
            "blockers": sorted(set(blockers)),
            "data": {},
        }

    eval_value = dict(eval_row)
    shadow_value = dict(shadow_row)
    try:
        eval_evidence = verify_persisted_eval_attestation(
            eval_value,
            {
                "eval_attestation_id": eval_attestation_id,
                "report_sha256": str(
                    eval_value.get("report_sha256") or ""
                ),
            },
        )
    except ValueError as exc:
        blockers.append(str(exc))
        eval_evidence = {}
    try:
        shadow_evidence = verify_persisted_shadow_attestation(
            shadow_value,
            shadow_batch_id=str(shadow_value.get("batch_id") or ""),
            shadow_review_sha256=str(
                shadow_value.get("report_sha256") or ""
            ),
        )
    except ValueError as exc:
        blockers.append(str(exc))
        shadow_evidence = {}

    if eval_evidence:
        if eval_evidence.get("dataset_owner_status") != "SIGNED_OFF":
            blockers.append("GOLDEN_SET_NOT_SIGNED")
        if eval_evidence.get("eval_gate_status") != "PASS":
            blockers.append("EXTRACTION_QUALITY_GATE_NOT_PASSED")
        if eval_evidence.get("quality_mode") != "REAL_MODEL":
            blockers.append("PREFILTER_QUALITY_NOT_REAL_MODEL")
        if eval_evidence.get("authoritative_quality") is not True:
            blockers.append("PREFILTER_QUALITY_NOT_AUTHORITATIVE")
        if not eval_evidence.get("model_identity"):
            blockers.append("REAL_MODEL_IDENTITY_MISSING")
        partition_counts = eval_evidence.get("partition_case_counts") or {}
        if (
            int(partition_counts.get("DEBUG") or 0) <= 0
            or int(partition_counts.get("HOLDOUT") or 0) <= 0
        ):
            blockers.append("PARTITION_COVERAGE_INCOMPLETE")
        if float(eval_evidence.get("high_risk_recall") or 0) < 1.0:
            blockers.append("HIGH_RISK_RECALL_INCOMPLETE")
        for key, code in (
            ("unsafe_scope_expansion_count", "UNSAFE_SCOPE_EXPANSION"),
            ("unlocatable_evidence_count", "UNLOCATABLE_EVIDENCE"),
            ("unresolved_unit_count", "UNRESOLVED_UNITS"),
        ):
            if int(eval_evidence.get(key) or 0) != 0:
                blockers.append(code)
        if eval_evidence.get("critical_failed_case_ids"):
            blockers.append("CRITICAL_GOLDEN_CASE_FAILED")

        report = eval_value.get("report")
        if not isinstance(report, Mapping):
            blockers.append("PREFILTER_EVAL_REPORT_MISSING")
            identity = {}
            prefilter_metrics = {}
        else:
            identity = report.get("prefilter_identity")
            if not isinstance(identity, Mapping):
                identity = {}
                blockers.append("PREFILTER_IDENTITY_MISSING")
            prefilter_metrics = report.get("prefilter")
            if not isinstance(prefilter_metrics, Mapping):
                prefilter_metrics = {}
                blockers.append("PREFILTER_METRICS_MISSING")
        if (
            str(identity.get("prompt_version") or "") != prompt_version
            or str(identity.get("schema_version") or "")
            != schema_version
            or str(identity.get("route_version") or "") != route_version
        ):
            blockers.append("PREFILTER_IDENTITY_MISMATCH")
        if prefilter_metrics.get("zero_miss") is not True:
            blockers.append("PREFILTER_ZERO_MISS_NOT_PROVEN")
        if prefilter_metrics.get("shadow_consistent") is not True:
            blockers.append("PREFILTER_SHADOW_NOT_CONSISTENT")
        if int(prefilter_metrics.get("proposed_safe_skip_count") or 0) <= 0:
            blockers.append("PREFILTER_SAFE_SKIP_NOT_EVALUATED")
        if int(prefilter_metrics.get("false_safe_skip_count") or 0) != 0:
            blockers.append("PREFILTER_FALSE_SAFE_SKIP")
        if int(prefilter_metrics.get("missed_rule_count") or 0) != 0:
            blockers.append("PREFILTER_HARD_RULE_MISSED")
        if int(prefilter_metrics.get("missed_evidence_count") or 0) != 0:
            blockers.append("PREFILTER_EVIDENCE_MISSED")
    else:
        identity = {}
        prefilter_metrics = {}

    if shadow_evidence:
        if shadow_evidence.get("shadow_review_status") != "PASS":
            blockers.append("PREFILTER_SHADOW_NOT_CONSISTENT")
        unresolved_dispositions = [
            item
            for item in shadow_evidence.get(
                "critical_diff_dispositions"
            )
            or ()
            if str(item.get("decision") or "").upper()
            not in {"ACCEPTED", "RESOLVED"}
        ]
        if unresolved_dispositions:
            blockers.append("PREFILTER_CRITICAL_SHADOW_DIFF_UNRESOLVED")
        if (
            str(prompt_version or "") == "v5"
            and str(schema_version or "") == "v2"
        ):
            if (
                shadow_evidence.get("shadow_report_version")
                != SHADOW_REPORT_VERSION
                or shadow_evidence.get("shadow_extraction_version")
                != SOURCE_UNIT_EXTRACTION_VERSION_V5
            ):
                blockers.append("PREFILTER_SHADOW_VERSION_MISMATCH")
            if (
                shadow_evidence.get(
                    "shadow_baseline_model_mode"
                )
                != "REAL_MODEL"
                or shadow_evidence.get(
                    "shadow_baseline_quality_mode"
                )
                != "REAL_MODEL"
                or shadow_evidence.get("shadow_model_mode")
                != "REAL_MODEL"
                or shadow_evidence.get("shadow_quality_mode")
                != "REAL_MODEL"
            ):
                blockers.append("PREFILTER_SHADOW_NOT_REAL_MODEL")
            if shadow_evidence.get(
                "shadow_coverage_complete"
            ) is not True:
                blockers.append(
                    "PREFILTER_SHADOW_COVERAGE_INCOMPLETE"
                )
            audit = shadow_evidence.get(
                "shadow_clause_context_audit"
            )
            if (
                not isinstance(audit, Mapping)
                or audit.get("mapping_available") is not True
                or audit.get("valid") is not True
            ):
                blockers.append(
                    "PREFILTER_SHADOW_CONTEXT_AUDIT_INVALID"
                )
            if (
                shadow_evidence.get("shadow_baseline_status")
                != "REVIEW_READY"
                or shadow_evidence.get("shadow_batch_status")
                != "REVIEW_READY"
            ):
                blockers.append(
                    "PREFILTER_SHADOW_BATCH_NOT_READY"
                )
            if int(
                shadow_evidence.get("shadow_failure_count") or 0
            ) != 0:
                blockers.append(
                    "PREFILTER_SHADOW_EXTRACTION_FAILED"
                )
            if eval_evidence:
                identity = eval_evidence.get("dataset_identity")
                if not isinstance(identity, Mapping):
                    identity = {}
                extraction_versions = [
                    str(value)
                    for value in identity.get(
                        "extraction_versions"
                    )
                    or ()
                ]
                if SOURCE_UNIT_EXTRACTION_VERSION_V5 not in (
                    extraction_versions
                ):
                    blockers.append(
                        "PREFILTER_EVAL_EXTRACTION_VERSION_MISMATCH"
                    )

    snapshot = str(shadow_value.get("source_snapshot_sha256") or "")
    if not _HEX_64.fullmatch(snapshot):
        blockers.append("PREFILTER_SHADOW_SNAPSHOT_INVALID")

    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": sorted(set(blockers)),
        "data": {
            "eval_attestation_id": eval_attestation_id,
            "shadow_review_id": shadow_review_id,
            "dataset_version": str(
                eval_value.get("dataset_version") or ""
            ),
            "dataset_sha256": str(
                eval_value.get("dataset_sha256") or ""
            ),
            "source_snapshot_sha256": snapshot,
            "prompt_version": prompt_version,
            "schema_version": schema_version,
            "route_version": route_version,
            "eval_evidence": eval_evidence,
            "shadow_evidence": shadow_evidence,
            "prefilter_identity": dict(identity),
            "prefilter": dict(prefilter_metrics),
        },
    }
