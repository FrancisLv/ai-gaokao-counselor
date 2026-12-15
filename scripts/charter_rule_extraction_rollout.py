"""Versioned rollout policy for charter rule extraction."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from charter_rule_source_units import (
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
)
from charter_rule_extraction_concurrency import validate_batch_concurrency
from charter_rule_prefilter import (
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_ENABLED,
    validate_prefilter_policy_activation,
    validate_prefilter_mode,
)


ROLLOUT_MODES = ("LEGACY", "SHADOW", "SOURCE_UNIT")


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def new_batch_versions(mode: str) -> dict[str, str]:
    normalized = str(mode or "").strip().upper()
    if normalized == "LEGACY":
        return {"formal": "legacy-v1", "shadow": ""}
    if normalized == "SHADOW":
        return {"formal": "legacy-v1", "shadow": "source-unit-v3"}
    if normalized == "SOURCE_UNIT":
        return {"formal": "source-unit-v3", "shadow": ""}
    raise ValueError(
        f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{normalized}"
    )


def verify_persisted_eval_attestation(
    row: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
) -> dict[str, Any]:
    expected_id = str(
        eval_run_identity.get("eval_attestation_id") or ""
    )
    expected_sha256 = str(
        eval_run_identity.get("report_sha256") or ""
    )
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
    return {
        "evidence_source": "PERSISTED_ATTESTATION",
        "shadow_review_id": str(row.get("shadow_review_id") or ""),
        "shadow_batch_id": str(row.get("batch_id") or ""),
        "shadow_review_sha256": report_sha256,
        "shadow_review_status": str(row.get("review_status") or ""),
        "critical_diff_dispositions": list(
            row.get("critical_diff_dispositions") or ()
        ),
    }


def persist_eval_attestation(
    dsn: str,
    *,
    report: Mapping[str, Any],
    persisted_by: str,
) -> dict[str, Any]:
    report_value = dict(report)
    report_sha256 = _sha256_json(report_value)
    attestation_id = f"chre_eval_{report_sha256[:24]}"
    gate_status = str(report_value.get("gate_status") or "")
    if gate_status not in {
        "PASS",
        "FAILED_QUALITY",
        "BLOCKED_PENDING_SIGNOFF",
    }:
        raise ValueError("CHARTER_RULE_EVAL_GATE_STATUS_INVALID")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_eval_attestation (
                eval_attestation_id, report_sha256, dataset_version,
                dataset_sha256, owner_status, gate_status, report,
                persisted_by
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (eval_attestation_id) DO NOTHING
            """,
            (
                attestation_id,
                report_sha256,
                str(report_value.get("dataset_version") or ""),
                str(report_value.get("dataset_sha256") or ""),
                str(report_value.get("owner_status") or ""),
                gate_status,
                Jsonb(report_value),
                persisted_by,
            ),
        )
        row = conn.execute(
            """
            SELECT eval_attestation_id, report_sha256, dataset_version,
                   dataset_sha256, owner_status, gate_status, report
            FROM charter_rule_extraction_eval_attestation
            WHERE eval_attestation_id = %s
            """,
            (attestation_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_PERSIST_FAILED")
    result = dict(row)
    if result["report_sha256"] != report_sha256:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_CONFLICT")
    return result


def persist_shadow_attestation(
    dsn: str,
    *,
    batch_id: str,
    report: Mapping[str, Any],
    reviewed_by: str,
    review_status: str,
    real_batch: bool,
) -> dict[str, Any]:
    report_value = dict(report)
    report_sha256 = _sha256_json(report_value)
    review_id = f"chre_shadow_{report_sha256[:24]}"
    dispositions = list(
        report_value.get("critical_diff_dispositions") or ()
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_shadow_attestation (
                shadow_review_id, batch_id, report_sha256, diff_sha256,
                source_snapshot_sha256, model_mode, real_batch,
                review_status, critical_diff_dispositions, report,
                reviewed_by
            ) VALUES (
                %s, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (shadow_review_id) DO NOTHING
            """,
            (
                review_id,
                batch_id,
                report_sha256,
                str(report_value.get("diff_sha256") or ""),
                str(report_value.get("source_snapshot_sha256") or ""),
                str(report_value.get("model_mode") or ""),
                real_batch,
                review_status,
                Jsonb(dispositions),
                Jsonb(report_value),
                reviewed_by,
            ),
        )
        row = conn.execute(
            """
            SELECT shadow_review_id, batch_id::text, report_sha256,
                   diff_sha256, model_mode, real_batch, review_status,
                   critical_diff_dispositions, report
            FROM charter_rule_extraction_shadow_attestation
            WHERE shadow_review_id = %s
            """,
            (review_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_PERSIST_FAILED")
    result = dict(row)
    if result["report_sha256"] != report_sha256:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_CONFLICT")
    return result


def evaluate_activation(
    *,
    mode: str,
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    normalized_mode = str(mode or "").strip().upper()
    if normalized_mode not in ROLLOUT_MODES:
        raise ValueError(
            "UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:"
            f"{normalized_mode}"
        )
    blockers = []
    if normalized_mode != "LEGACY":
        if evidence.get("evidence_source") != "PERSISTED_ATTESTATION":
            blockers.append("ACTIVATION_EVIDENCE_NOT_PERSISTED")
        if evidence.get("eval_gate_status") not in (None, "PASS"):
            blockers.append("EVAL_GATE_NOT_PASSED")
        if evidence.get("dataset_owner_status") != "SIGNED_OFF":
            blockers.append("GOLDEN_SET_NOT_SIGNED")
        if evidence.get("quality_mode") != "REAL_MODEL":
            blockers.append("QUALITY_EVIDENCE_NOT_REAL_MODEL")
        if evidence.get("authoritative_quality") is not True:
            blockers.append("QUALITY_EVIDENCE_NOT_AUTHORITATIVE")
        model_identity = evidence.get("model_identity")
        if not isinstance(model_identity, Mapping) or not model_identity:
            blockers.append("REAL_MODEL_IDENTITY_MISSING")
        partition_counts = evidence.get("partition_case_counts")
        if (
            not isinstance(partition_counts, Mapping)
            or int(partition_counts.get("DEBUG") or 0) <= 0
            or int(partition_counts.get("HOLDOUT") or 0) <= 0
        ):
            blockers.append("PARTITION_COVERAGE_INCOMPLETE")
        if float(evidence.get("high_risk_recall") or 0) < 1.0:
            blockers.append("HIGH_RISK_RECALL_INCOMPLETE")
        if int(evidence.get("unsafe_scope_expansion_count") or 0) != 0:
            blockers.append("UNSAFE_SCOPE_EXPANSION")
        if int(evidence.get("unlocatable_evidence_count") or 0) != 0:
            blockers.append("UNLOCATABLE_EVIDENCE")
        if int(evidence.get("unresolved_unit_count") or 0) != 0:
            blockers.append("UNRESOLVED_UNITS")
        if evidence.get("critical_failed_case_ids"):
            blockers.append("CRITICAL_GOLDEN_CASE_FAILED")
        if evidence.get("shadow_review_status") != "PASS":
            blockers.append("SHADOW_REVIEW_NOT_PASSED")
        if not str(evidence.get("shadow_batch_id") or "").strip():
            blockers.append("SHADOW_BATCH_MISSING")
        unresolved_dispositions = [
            item
            for item in evidence.get("critical_diff_dispositions") or ()
            if str(item.get("decision") or "").upper()
            not in {"ACCEPTED", "RESOLVED"}
        ]
        if unresolved_dispositions:
            blockers.append("CRITICAL_SHADOW_DIFF_UNRESOLVED")
        if evidence.get("rollback_drill_status") != "PASS":
            blockers.append("ROLLBACK_DRILL_NOT_PASSED")
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": sorted(set(blockers)),
        "mode": normalized_mode,
        "new_batches": new_batch_versions(normalized_mode),
    }


def select_active_policy(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if not rows:
        raise ValueError("CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING")
    if len(rows) != 1:
        raise ValueError("CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_AMBIGUOUS")
    return dict(rows[0])


@dataclass(frozen=True)
class NewBatchSelection:
    policy_version: str
    mode: str
    extraction_version: str
    shadow_extraction_version: str
    prompt_version: str = ""
    schema_version: str = ""
    unitization_version: str = ""
    hard_cue_inventory_version: str = ""
    rollout_role: str = "CONTROL"
    batch_concurrency: int = 1
    prefilter_mode: str = PREFILTER_MODE_DISABLED
    prefilter_prompt_version: str = ""
    prefilter_schema_version: str = ""
    prefilter_route_version: str = ""
    prefilter_attestation_id: str = ""


def select_new_batch_version(
    policy: Mapping[str, Any],
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection:
    version = str(policy.get("policy_version") or "")
    if (
        requested_policy_version
        and version != requested_policy_version
    ):
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISMATCH:"
            f"{requested_policy_version}:{version}"
        )
    mode = str(policy.get("mode") or "")
    fallback = new_batch_versions(mode)
    recorded_extraction_version = str(
        policy.get("extraction_version") or ""
    ).strip()
    extraction_version = recorded_extraction_version or fallback["formal"]
    if mode.strip().upper() == "LEGACY":
        extraction_version = fallback["formal"]
    shadow_extraction_version = fallback["shadow"]
    if shadow_extraction_version and recorded_extraction_version:
        shadow_extraction_version = recorded_extraction_version
    prefilter_mode = validate_prefilter_mode(
        policy.get("prefilter_mode", PREFILTER_MODE_DISABLED)
    )
    prefilter_prompt_version = str(
        policy.get("prefilter_prompt_version") or ""
    )
    prefilter_schema_version = str(
        policy.get("prefilter_schema_version") or ""
    )
    prefilter_route_version = str(
        policy.get("prefilter_route_version") or ""
    )
    prefilter_attestation_id = str(
        policy.get("prefilter_attestation_id") or ""
    )
    if prefilter_mode != PREFILTER_MODE_DISABLED and not (
        prefilter_prompt_version
        and prefilter_schema_version
        and prefilter_route_version
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_VERSION_MISSING"
        )
    return NewBatchSelection(
        policy_version=version,
        mode=mode,
        extraction_version=extraction_version,
        shadow_extraction_version=shadow_extraction_version,
        prompt_version=str(policy.get("prompt_version") or ""),
        schema_version=str(policy.get("schema_version") or ""),
        unitization_version=str(
            policy.get("unitization_version") or ""
        ),
        hard_cue_inventory_version=str(
            policy.get("hard_cue_inventory_version") or ""
        ),
        batch_concurrency=validate_batch_concurrency(
            policy.get("batch_concurrency", 1)
        ),
        prefilter_mode=prefilter_mode,
        prefilter_prompt_version=prefilter_prompt_version,
        prefilter_schema_version=prefilter_schema_version,
        prefilter_route_version=prefilter_route_version,
        prefilter_attestation_id=(
            prefilter_attestation_id
            if prefilter_mode == PREFILTER_MODE_ENABLED
            else ""
        ),
    )


def load_active_policy(conn) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT policy_version, mode, extraction_version,
               prompt_version, schema_version, unitization_version,
               hard_cue_inventory_version, batch_concurrency,
               prefilter_mode, prefilter_prompt_version,
               prefilter_schema_version, prefilter_route_version,
               prefilter_attestation_id,
               effective_from, activated_by,
               eval_run_identity, eval_dataset_version,
               eval_dataset_sha256, shadow_batch_id,
               shadow_review_sha256, predecessor_policy_version,
               status, created_at
        FROM charter_rule_extraction_rollout_policy
        WHERE status = 'ACTIVE'
        ORDER BY policy_version
        """
    ).fetchall()
    return select_active_policy(rows)


def load_persisted_activation_evidence(
    conn,
    *,
    eval_run_identity: Mapping[str, Any],
    shadow_batch_id: str,
    shadow_review_sha256: str,
) -> dict[str, Any]:
    eval_attestation_id = str(
        eval_run_identity.get("eval_attestation_id") or ""
    )
    if not eval_attestation_id:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_ID_REQUIRED")
    eval_row = conn.execute(
        """
        SELECT eval_attestation_id, report_sha256, dataset_version,
               dataset_sha256, owner_status, gate_status, report
        FROM charter_rule_extraction_eval_attestation
        WHERE eval_attestation_id = %s
        """,
        (eval_attestation_id,),
    ).fetchone()
    if eval_row is None:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_NOT_FOUND")
    shadow_row = conn.execute(
        """
        SELECT shadow_review_id, batch_id::text, report_sha256,
               diff_sha256, model_mode, real_batch, review_status,
               critical_diff_dispositions, report
        FROM charter_rule_extraction_shadow_attestation
        WHERE batch_id = %s::uuid AND report_sha256 = %s
        """,
        (shadow_batch_id, shadow_review_sha256),
    ).fetchone()
    if shadow_row is None:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_NOT_FOUND")
    return {
        **verify_persisted_eval_attestation(
            dict(eval_row),
            eval_run_identity,
        ),
        **verify_persisted_shadow_attestation(
            dict(shadow_row),
            shadow_batch_id=shadow_batch_id,
            shadow_review_sha256=shadow_review_sha256,
        ),
    }


def resolve_worker_policy(
    conn,
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection:
    policy = load_active_policy(conn)
    return select_new_batch_version(
        policy,
        requested_policy_version=requested_policy_version,
    )


def resolve_optional_worker_policy(
    conn,
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection | None:
    if requested_policy_version:
        return resolve_worker_policy(
            conn,
            requested_policy_version=requested_policy_version,
        )
    try:
        policy = load_active_policy(conn)
    except ValueError as exc:
        if str(exc) != "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING":
            raise
        return None
    return select_new_batch_version(policy)


def _policy_payload(
    *,
    policy_version: str,
    mode: str,
    extraction_version: str,
    activated_by: str,
    predecessor_policy_version: str,
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str,
    shadow_review_sha256: str,
    prompt_version: str = "v1",
    schema_version: str = "v1",
    unitization_version: str = UNITIZATION_VERSION,
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION,
    batch_concurrency: int = 1,
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
) -> dict[str, Any]:
    if mode not in ROLLOUT_MODES:
        raise ValueError(
            f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{mode}"
        )
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_IDENTITY_MISSING")
    validated_concurrency = validate_batch_concurrency(
        batch_concurrency
    )
    normalized_prefilter_mode = validate_prefilter_mode(
        prefilter_mode
    )
    if normalized_prefilter_mode != PREFILTER_MODE_DISABLED and not (
        prefilter_prompt_version
        and prefilter_schema_version
        and prefilter_route_version
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_VERSION_MISSING"
        )
    if (
        normalized_prefilter_mode == PREFILTER_MODE_ENABLED
        and not prefilter_attestation_id.strip()
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_ATTESTATION_ID_MISSING"
        )
    return {
        "policy_version": policy_version,
        "mode": mode,
        "extraction_version": extraction_version,
        "prompt_version": prompt_version,
        "schema_version": schema_version,
        "unitization_version": unitization_version,
        "hard_cue_inventory_version": hard_cue_inventory_version,
        "batch_concurrency": validated_concurrency,
        "prefilter_mode": normalized_prefilter_mode,
        "prefilter_prompt_version": prefilter_prompt_version,
        "prefilter_schema_version": prefilter_schema_version,
        "prefilter_route_version": prefilter_route_version,
        "prefilter_attestation_id": (
            prefilter_attestation_id.strip()
            if normalized_prefilter_mode == PREFILTER_MODE_ENABLED
            else None
        ),
        "activated_by": activated_by,
        "eval_run_identity": dict(eval_run_identity),
        "eval_dataset_version": eval_dataset_version,
        "eval_dataset_sha256": eval_dataset_sha256,
        "shadow_batch_id": shadow_batch_id or None,
        "shadow_review_sha256": shadow_review_sha256 or "0" * 64,
        "predecessor_policy_version": (
            predecessor_policy_version or None
        ),
        "status": "ACTIVE",
    }


def activate_rollout_policy(
    dsn: str,
    *,
    policy_version: str,
    mode: str,
    activated_by: str,
    evidence: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str = "",
    shadow_review_sha256: str = "",
    prompt_version: str = "v1",
    schema_version: str = "v1",
    unitization_version: str = UNITIZATION_VERSION,
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION,
    batch_concurrency: int = 1,
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
) -> dict[str, Any]:
    normalized_mode = str(mode or "").strip().upper()
    normalized_prefilter_mode = validate_prefilter_mode(
        prefilter_mode
    )
    if normalized_prefilter_mode == PREFILTER_MODE_ENABLED:
        gate = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode=normalized_prefilter_mode,
            attestation_id=prefilter_attestation_id,
            prompt_version=prefilter_prompt_version,
            schema_version=prefilter_schema_version,
            route_version=prefilter_route_version,
        )
        if gate["status"] != "PASS":
            raise ValueError(
                "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
                + ",".join(gate["blockers"])
            )
    decision = evaluate_activation(mode=mode, evidence=evidence)
    if normalized_mode == "LEGACY" and decision["status"] != "PASS":
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED:"
            + ",".join(decision["blockers"])
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        if normalized_mode != "LEGACY":
            persisted_evidence = load_persisted_activation_evidence(
                conn,
                eval_run_identity=eval_run_identity,
                shadow_batch_id=shadow_batch_id,
                shadow_review_sha256=shadow_review_sha256,
            )
            if (
                persisted_evidence["dataset_version"]
                != eval_dataset_version
                or persisted_evidence["dataset_sha256"]
                != eval_dataset_sha256
            ):
                raise ValueError(
                    "CHARTER_RULE_ROLLOUT_DATASET_IDENTITY_MISMATCH"
                )
            decision = evaluate_activation(
                mode=mode,
                evidence=persisted_evidence,
            )
            if decision["status"] != "PASS":
                raise ValueError(
                    "CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED:"
                    + ",".join(decision["blockers"])
                )
        current = conn.execute(
            """
            SELECT policy_version
            FROM charter_rule_extraction_rollout_policy
            WHERE status = 'ACTIVE'
            FOR UPDATE
            """
        ).fetchall()
        predecessor = ""
        if current:
            predecessor = str(select_active_policy(current)["policy_version"])
            conn.execute(
                """
                UPDATE charter_rule_extraction_rollout_policy
                SET status = 'SUPERSEDED'
                WHERE policy_version = %s AND status = 'ACTIVE'
                """,
                (predecessor,),
            )
        payload = _policy_payload(
            policy_version=policy_version,
            mode=mode,
            extraction_version=new_batch_versions(mode)["formal"],
            activated_by=activated_by,
            predecessor_policy_version=predecessor,
            eval_run_identity=eval_run_identity,
            eval_dataset_version=eval_dataset_version,
            eval_dataset_sha256=eval_dataset_sha256,
            shadow_batch_id=shadow_batch_id,
            shadow_review_sha256=shadow_review_sha256,
            prompt_version=prompt_version,
            schema_version=schema_version,
            unitization_version=unitization_version,
            hard_cue_inventory_version=hard_cue_inventory_version,
            batch_concurrency=batch_concurrency,
            prefilter_mode=prefilter_mode,
            prefilter_prompt_version=prefilter_prompt_version,
            prefilter_schema_version=prefilter_schema_version,
            prefilter_route_version=prefilter_route_version,
            prefilter_attestation_id=prefilter_attestation_id,
        )
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_rollout_policy (
                policy_version, mode, extraction_version,
                prompt_version, schema_version, unitization_version,
                hard_cue_inventory_version, batch_concurrency,
                prefilter_mode, prefilter_prompt_version,
                prefilter_schema_version, prefilter_route_version,
                prefilter_attestation_id,
                activated_by,
                eval_run_identity, eval_dataset_version,
                eval_dataset_sha256, shadow_batch_id,
                shadow_review_sha256, predecessor_policy_version,
                status
            ) VALUES (
                %(policy_version)s, %(mode)s, %(extraction_version)s,
                %(prompt_version)s, %(schema_version)s,
                %(unitization_version)s,
                %(hard_cue_inventory_version)s,
                %(batch_concurrency)s,
                %(prefilter_mode)s, %(prefilter_prompt_version)s,
                %(prefilter_schema_version)s,
                %(prefilter_route_version)s,
                %(prefilter_attestation_id)s,
                %(activated_by)s,
                %(eval_run_identity)s, %(eval_dataset_version)s,
                %(eval_dataset_sha256)s, %(shadow_batch_id)s,
                %(shadow_review_sha256)s, %(predecessor_policy_version)s,
                %(status)s
            )
            """,
            {
                **payload,
                "eval_run_identity": Jsonb(
                    payload["eval_run_identity"]
                ),
            },
        )
        conn.commit()
        return payload


def rollback_policy(
    *,
    previous_policy_version: str,
    policy_version: str,
    activated_by: str,
    reason: str,
) -> dict[str, Any]:
    if not reason.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_ROLLBACK_REASON_REQUIRED")
    return _policy_payload(
        policy_version=policy_version,
        mode="LEGACY",
        extraction_version="legacy-v1",
        activated_by=activated_by,
        predecessor_policy_version=previous_policy_version,
        eval_run_identity={
            "kind": "ROLLBACK",
            "reason": reason,
        },
        eval_dataset_version="rollback",
        eval_dataset_sha256="0" * 64,
        shadow_batch_id="",
        shadow_review_sha256="",
    )
