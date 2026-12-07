"""Versioned rollout policy for charter rule extraction."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ROLLOUT_MODES = ("LEGACY", "SHADOW", "SOURCE_UNIT")


def new_batch_versions(mode: str) -> dict[str, str]:
    normalized = str(mode or "").strip().upper()
    if normalized == "LEGACY":
        return {"formal": "legacy-v1", "shadow": ""}
    if normalized == "SHADOW":
        return {"formal": "legacy-v1", "shadow": "source-unit-v1"}
    if normalized == "SOURCE_UNIT":
        return {"formal": "source-unit-v1", "shadow": ""}
    raise ValueError(
        f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{normalized}"
    )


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
        if evidence.get("dataset_owner_status") != "SIGNED_OFF":
            blockers.append("GOLDEN_SET_NOT_SIGNED")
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
    rollout_role: str = "CONTROL"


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
    versions = new_batch_versions(mode)
    return NewBatchSelection(
        policy_version=version,
        mode=mode,
        extraction_version=versions["formal"],
        shadow_extraction_version=versions["shadow"],
    )


def load_active_policy(conn) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT policy_version, mode, extraction_version,
               prompt_version, schema_version, unitization_version,
               hard_cue_inventory_version, effective_from, activated_by,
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
    unitization_version: str = "source-units-v1",
    hard_cue_inventory_version: str = "hard-cues-v1",
) -> dict[str, Any]:
    if mode not in ROLLOUT_MODES:
        raise ValueError(
            f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{mode}"
        )
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_IDENTITY_MISSING")
    return {
        "policy_version": policy_version,
        "mode": mode,
        "extraction_version": extraction_version,
        "prompt_version": prompt_version,
        "schema_version": schema_version,
        "unitization_version": unitization_version,
        "hard_cue_inventory_version": hard_cue_inventory_version,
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
) -> dict[str, Any]:
    decision = evaluate_activation(mode=mode, evidence=evidence)
    if decision["status"] != "PASS":
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED:"
            + ",".join(decision["blockers"])
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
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
        )
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_rollout_policy (
                policy_version, mode, extraction_version,
                prompt_version, schema_version, unitization_version,
                hard_cue_inventory_version, activated_by,
                eval_run_identity, eval_dataset_version,
                eval_dataset_sha256, shadow_batch_id,
                shadow_review_sha256, predecessor_policy_version,
                status
            ) VALUES (
                %(policy_version)s, %(mode)s, %(extraction_version)s,
                %(prompt_version)s, %(schema_version)s,
                %(unitization_version)s,
                %(hard_cue_inventory_version)s, %(activated_by)s,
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
