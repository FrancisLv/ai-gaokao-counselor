#!/usr/bin/env python3
"""显式发布、切换与回滚版本化概率/报告解释 release。"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
from pathlib import Path
import sys
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle.release_runtime import (  # noqa: E402
    CURRENT_RELEASE_RUNTIME_CONFIG,
    PROBABILITY_ALGORITHM_V2,
    RELEASE_FALLBACK_ORDER_SQL,
    RUNTIME_RELEASE_SWITCH_SELECTION_SQL,
    ReleaseRuntimeConfig,
    ReleaseRuntimeConfigError,
    resolve_release_runtime_config,
)
from app.run_lifecycle.historical_demo import (  # noqa: E402
    parse_historical_demo,
)
from app.run_lifecycle.models import RunLifecycleError  # noqa: E402
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    report_explain_prompt_contract,
)
from eval.eval_run import verify_eval_run  # noqa: E402
from eval.policy_snapshot import (  # noqa: E402
    POLICY_SNAPSHOT_DEFAULT_POOL_K,
    POLICY_SNAPSHOT_DEFAULT_TOP_K,
    PolicySnapshotError,
    parse_release_policy_snapshot,
)
from eval.versioned_release import (  # noqa: E402
    ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL,
    ACTIVATION_PROFILE_READONLY_INQUIRY,
    ACTIVATION_PROFILE_REPORT_EXPLAIN,
    ActivationEvidence,
    EvidenceRef,
    LEGACY_UNVERSIONED_EVIDENCE_PROFILE,
    VersionedReleaseEvidenceError,
    build_release_manifest,
    canonical_manifest_sha256,
    load_algorithm_golden_parameters,
    sha256_json,
    validate_agent_trajectory_activation_evidence,
    validate_activation_evidence,
    validate_algorithm_golden,
    validate_readonly_inquiry_activation_evidence,
    validate_release_manifest,
    versioned_release_id,
)
from rag.policy_snapshot_binding import (  # noqa: E402
    load_live_policy_snapshot,
    verify_release_policy_snapshot,
)
from versioned_release_content import (  # noqa: E402
    copy_release_configuration,
)
from versioned_release_contracts import (  # noqa: E402
    ensure_report_explain_contract,
    verify_contract_records,
)


DEFAULT_SCOPE = "default"
ROLLBACK_EVIDENCE_KIND = "ROLLBACK_DECISION"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    from versioned_release_cli import parse_args as _parse_args

    return _parse_args(argv)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _policy_as_of(value: date | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise VersionedReleaseEvidenceError(
            "policy_as_of must be an ISO-8601 date"
        ) from exc


def _manifest_policy_as_of(
    release_id: str,
    manifest: dict[str, Any],
) -> date | None:
    try:
        snapshot = parse_release_policy_snapshot(manifest)
    except PolicySnapshotError as exc:
        raise VersionedReleaseEvidenceError(
            "source release policy snapshot is invalid"
        ) from exc
    if snapshot is not None:
        return date.fromisoformat(snapshot["policy_as_of"])
    try:
        demo = parse_historical_demo(release_id, manifest)
    except RunLifecycleError as exc:
        raise VersionedReleaseEvidenceError(
            "source release manifest is invalid"
        ) from exc
    return demo.retrieval_as_of if demo is not None else None


def _has_policy_binding(conn, release_id: str) -> bool:
    row = conn.execute(
        """
        SELECT
            EXISTS (
                SELECT 1
                FROM release_policy_doc
                WHERE release_id = %s
            )
            OR EXISTS (
                SELECT 1
                FROM release_policy_index
                WHERE release_id = %s
            )
            OR EXISTS (
                SELECT 1
                FROM release_policy_relevance
                WHERE release_id = %s
            )
            OR EXISTS (
                SELECT 1
                FROM release_policy_rerank
                WHERE release_id = %s
            ) AS present
        """,
        (release_id, release_id, release_id, release_id),
    ).fetchone()
    return bool(row and row["present"])


def _advisory_lock(conn, scope: str = DEFAULT_SCOPE) -> None:
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        (f"runtime-release-operation|{scope}",),
    )


def _latest_switch_operation(conn) -> dict[str, Any] | None:
    return conn.execute(
        """
        SELECT operation_id, operation_type, release_id,
               previous_release_id, operator_id,
               probability_algorithm_version,
               probability_parameter_version,
               report_explain_contract_version,
               evidence_refs, evidence_bundle_sha256, created_at
        FROM runtime_release_operation
        WHERE scope = %s
          AND operation_type IN ('ACTIVATE', 'ROLLBACK')
        ORDER BY operation_id DESC
        LIMIT 1
        """,
        (DEFAULT_SCOPE,),
    ).fetchone()


def _current_active_release_id(
    conn,
) -> str | None:
    row = conn.execute(
        f"""
        SELECT r.release_id
        FROM release r
        WHERE r.release_id = COALESCE(
            {RUNTIME_RELEASE_SWITCH_SELECTION_SQL},
            (
                SELECT fallback.release_id
                FROM release fallback
                WHERE fallback.status = 'PUBLISHED'
                  AND fallback.revoked_at IS NULL
                ORDER BY {RELEASE_FALLBACK_ORDER_SQL}
                LIMIT 1
            )
        )
          AND r.status = 'PUBLISHED'
          AND r.revoked_at IS NULL
        LIMIT 1
        """
    ).fetchone()
    return str(row["release_id"]) if row is not None else None


def _verify_persisted_activation_eval(
    conn,
    *,
    release_id: str,
    eval_ref: EvidenceRef,
) -> None:
    identities: list[tuple[str, dict[str, Any]]] = [
        ("activation", dict(eval_ref.identity)),
    ]
    fault_identity = eval_ref.identity.get("fault_eval")
    if isinstance(fault_identity, dict):
        identities.append(("fault-injected", fault_identity))
    for label, identity in identities:
        row = conn.execute(
            """
            SELECT result_sha256, dataset_version, dataset_sha256,
                   release_id, git_sha, gate_status, payload
            FROM eval_run_record
            WHERE eval_run_id = %s
            """,
            (str(identity["eval_run_id"]),),
        ).fetchone()
        if row is None:
            raise VersionedReleaseEvidenceError(
                f"{label} evaluation is not persisted"
            )
        try:
            record = verify_eval_run(dict(row["payload"]))
        except ValueError as exc:
            raise VersionedReleaseEvidenceError(
                f"persisted {label} evaluation is invalid"
            ) from exc
        expected_release_id = (
            release_id
            if label == "activation"
            else str(identity["release_id"])
        )
        if (
            row["result_sha256"]
            != identity["result_sha256"]
            or record.result_sha256
            != identity["result_sha256"]
            or row["release_id"] != expected_release_id
            or row["dataset_version"]
            != identity["dataset_version"]
            or row["dataset_sha256"]
            != identity["dataset_sha256"]
            or row["git_sha"] != identity["git_sha"]
            or row["gate_status"] != "PASS"
        ):
            raise VersionedReleaseEvidenceError(
                f"persisted {label} evaluation identity mismatch"
            )


def _evidence_profile_from_refs(
    evidence_refs: Any,
) -> str | None:
    if not isinstance(evidence_refs, list):
        return None
    kinds = {
        str(item.get("kind") or "")
        for item in evidence_refs
        if isinstance(item, dict)
    }
    if "AGENT_TRAJECTORY_EVAL" in kinds:
        return ACTIVATION_PROFILE_AGENT_TRAJECTORY_EVAL
    if "READONLY_INQUIRY_EVAL" in kinds:
        return ACTIVATION_PROFILE_READONLY_INQUIRY
    if "REPORT_EXPLAIN_EVAL" in kinds:
        return ACTIVATION_PROFILE_REPORT_EXPLAIN
    return None


def _active_release_evidence_profile(
    conn,
    release_id: str,
) -> str:
    row = conn.execute(
        """
        SELECT evidence_refs
        FROM runtime_release_operation
        WHERE scope = %s
          AND operation_type = 'ACTIVATE'
          AND release_id = %s
        ORDER BY operation_id DESC
        LIMIT 1
        """,
        (DEFAULT_SCOPE, release_id),
    ).fetchone()
    if row is None:
        return LEGACY_UNVERSIONED_EVIDENCE_PROFILE
    return (
        _evidence_profile_from_refs(row["evidence_refs"])
        or LEGACY_UNVERSIONED_EVIDENCE_PROFILE
    )


def _activation_payload(
    activation: ActivationEvidence,
    *,
    operation_id: int | None = None,
) -> dict[str, Any]:
    return {
        "release_id": activation.release_id,
        "evidence_profile": activation.evidence_profile,
        "probability_algorithm_version": (
            activation.runtime.probability_algorithm_version
        ),
        "probability_parameter_version": (
            activation.runtime.probability_parameter_version
        ),
        "report_explain_contract_version": (
            activation.runtime.report_explain_contract_version
        ),
        "evidence_bundle_sha256": (
            activation.evidence_bundle_sha256
        ),
        "evidence_refs": [
            ref.payload() for ref in activation.refs
        ],
        **(
            {"operation_id": int(operation_id)}
            if operation_id is not None
            else {}
        ),
    }


def prepare_versioned_release(
    dsn: str,
    *,
    base_release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    parameter_version: str = (
        CURRENT_RELEASE_RUNTIME_CONFIG.probability_parameter_version
    ),
    report_explain_contract: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
    policy_as_of: date | str | None = None,
    policy_top_k: int | None = None,
    policy_pool_k: int | None = None,
    policy_source_release_id: str | None = None,
) -> dict[str, Any]:
    actor_value = actor.strip()
    if not actor_value:
        raise ValueError("actor is required")
    runtime = ReleaseRuntimeConfig(
        probability_algorithm_version=PROBABILITY_ALGORITHM_V2,
        probability_parameter_version=parameter_version.strip(),
        report_explain_contract_version=report_explain_contract.strip(),
        probability_parameters=load_algorithm_golden_parameters(
            algorithm_golden
        ),
    )
    # 复用严格解析器，确保参数与契约版本可被运行时消费。
    runtime = resolve_release_runtime_config({
        "runtime_config": runtime.manifest_payload(),
    })
    if (
        runtime.probability_algorithm_version
        != PROBABILITY_ALGORITHM_V2
        or runtime.report_explain_contract_version
        != CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ):
        raise VersionedReleaseEvidenceError(
            "new release requires weighted-hit-v2 and "
            + CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
        )
    golden = validate_algorithm_golden(
        algorithm_golden,
        runtime,
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _advisory_lock(conn)
        base = conn.execute(
            """
            SELECT status, manifest, manifest_sha256, revoked_at
            FROM release
            WHERE release_id = %s
            """,
            (base_release_id,),
        ).fetchone()
        if (
            base is None
            or base["status"] != "PUBLISHED"
            or base["revoked_at"] is not None
        ):
            raise VersionedReleaseEvidenceError(
                "base release must be published and active"
            )
        policy_release_id = (
            str(policy_source_release_id or "").strip()
            or base_release_id
        )
        if policy_release_id == base_release_id:
            policy_source_manifest = base["manifest"]
        else:
            policy_source = conn.execute(
                """
                SELECT status, manifest, revoked_at
                FROM release
                WHERE release_id = %s
                FOR SHARE
                """,
                (policy_release_id,),
            ).fetchone()
            if (
                policy_source is None
                or policy_source["status"] not in {
                    "STAGING",
                    "PUBLISHED",
                }
                or policy_source["revoked_at"] is not None
            ):
                raise VersionedReleaseEvidenceError(
                    "policy source release is unavailable"
                )
            policy_source_manifest = policy_source["manifest"]
        try:
            source_policy_snapshot = parse_release_policy_snapshot(
                policy_source_manifest
            )
        except PolicySnapshotError as exc:
            raise VersionedReleaseEvidenceError(
                "policy source snapshot is invalid"
            ) from exc
        if source_policy_snapshot is not None:
            try:
                verify_release_policy_snapshot(
                    conn,
                    policy_release_id,
                    policy_source_manifest,
                )
            except PolicySnapshotError as exc:
                raise VersionedReleaseEvidenceError(
                    "policy source snapshot does not match live "
                    "configuration"
                ) from exc
        has_policy = _has_policy_binding(conn, policy_release_id)
        policy_snapshot = None
        if (
            has_policy
            or source_policy_snapshot is not None
            or policy_release_id != base_release_id
            or policy_as_of is not None
        ):
            resolved_as_of = _policy_as_of(policy_as_of)
            if resolved_as_of is None:
                resolved_as_of = _manifest_policy_as_of(
                    policy_release_id,
                    policy_source_manifest,
                )
            if resolved_as_of is None:
                raise VersionedReleaseEvidenceError(
                    "policy_as_of is required for a policy snapshot"
                )
            resolved_top_k = (
                policy_top_k
                if policy_top_k is not None
                else (
                    source_policy_snapshot["top_k"]
                    if source_policy_snapshot is not None
                    else POLICY_SNAPSHOT_DEFAULT_TOP_K
                )
            )
            resolved_pool_k = (
                policy_pool_k
                if policy_pool_k is not None
                else (
                    source_policy_snapshot["pool_k"]
                    if source_policy_snapshot is not None
                    else max(
                        POLICY_SNAPSHOT_DEFAULT_POOL_K,
                        resolved_top_k,
                    )
                )
            )
            try:
                policy_snapshot = load_live_policy_snapshot(
                    conn,
                    policy_release_id,
                    policy_as_of=resolved_as_of,
                    top_k=resolved_top_k,
                    pool_k=resolved_pool_k,
                )
            except PolicySnapshotError as exc:
                raise VersionedReleaseEvidenceError(
                    "source policy snapshot is invalid"
                ) from exc
        manifest = build_release_manifest(
            base_release_id=base_release_id,
            base_manifest_sha256=base["manifest_sha256"],
            runtime=runtime,
            golden=golden,
            policy_snapshot=policy_snapshot,
        )
        manifest_sha256 = canonical_manifest_sha256(manifest)
        release_id = versioned_release_id(manifest)
        existing = conn.execute(
            """
            SELECT status, manifest, manifest_sha256
            FROM release
            WHERE release_id = %s
            FOR UPDATE
            """,
            (release_id,),
        ).fetchone()
        if existing is not None:
            if (
                canonical_manifest_sha256(existing["manifest"])
                != manifest_sha256
                or existing["manifest_sha256"] != manifest_sha256
                or existing["status"] == "REVOKED"
            ):
                raise VersionedReleaseEvidenceError(
                    "prepared release identity conflict"
                )
            replayed = True
        else:
            conn.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256
                ) VALUES (%s, 'STAGING', %s, %s)
                """,
                (
                    release_id,
                    Jsonb(manifest),
                    manifest_sha256,
                ),
            )
            replayed = False
        if not replayed:
            contract = report_explain_prompt_contract(
                runtime.report_explain_contract_version
            )
            copy_release_configuration(
                conn,
                base_release_id=base_release_id,
                target_release_id=release_id,
                actor=actor_value,
                policy_source_release_id=(
                    policy_release_id
                    if policy_release_id != base_release_id
                    else None
                ),
                excluded_prompt_identities=(
                    (
                        contract.plan_prompt_key,
                        contract.plan_prompt_version,
                    ),
                    (
                        contract.answer_prompt_key,
                        contract.answer_prompt_version,
                    ),
                ),
                excluded_schema_identities=(
                    (
                        contract.plan_schema_key,
                        contract.plan_schema_version,
                    ),
                    (
                        contract.answer_schema_key,
                        contract.answer_schema_version,
                    ),
                ),
            )
        ensure_report_explain_contract(
            conn,
            release_id=release_id,
            runtime=runtime,
        )
        try:
            verify_release_policy_snapshot(
                conn,
                release_id,
                manifest,
            )
        except PolicySnapshotError as exc:
            raise VersionedReleaseEvidenceError(
                "prepared release policy snapshot does not match live "
                "configuration"
            ) from exc
        conn.commit()
    return {
        "action": "PREPARE",
        "release_id": release_id,
        "status": "STAGING",
        "base_release_id": base_release_id,
        "operator_id": actor_value,
        "manifest_sha256": manifest_sha256,
        "policy_snapshot_sha256": manifest.get(
            "policy_snapshot_sha256"
        ),
        "runtime_config": runtime.manifest_payload(),
        "replayed": replayed,
    }


def _activate_versioned_release(
    dsn: str,
    *,
    release_id: str,
    actor: str,
    evidence_loader,
    dry_run: bool = False,
) -> dict[str, Any]:
    actor_value = actor.strip()
    if not actor_value:
        raise ValueError("actor is required")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        if not dry_run:
            _advisory_lock(conn)
        release_query = """
            SELECT status, manifest, manifest_sha256, revoked_at
            FROM release
            WHERE release_id = %s
        """
        if not dry_run:
            release_query += " FOR UPDATE"
        release = conn.execute(
            release_query,
            (release_id,),
        ).fetchone()
        if release is None or release["revoked_at"] is not None:
            raise VersionedReleaseEvidenceError(
                "target release is missing or revoked"
            )
        if release["status"] not in {"STAGING", "PUBLISHED"}:
            raise VersionedReleaseEvidenceError(
                "target release status cannot be activated"
            )
        try:
            runtime = resolve_release_runtime_config(
                release["manifest"]
            )
        except ReleaseRuntimeConfigError as exc:
            raise VersionedReleaseEvidenceError(
                "target release runtime config is invalid"
            ) from exc
        activation = evidence_loader(
            release_id=release_id,
            runtime=runtime,
        )
        validate_release_manifest(
            release["manifest"],
            release_id=release_id,
            manifest_sha256=release["manifest_sha256"],
            activation=activation,
        )
        readonly_contract = next(
            (
                dict(ref.identity["contract"])
                for ref in activation.refs
                if ref.kind in {
                    "READONLY_INQUIRY_EVAL",
                    "AGENT_TRAJECTORY_EVAL",
                }
            ),
            None,
        )
        verify_contract_records(
            conn,
            release_id=release_id,
            runtime=runtime,
            readonly_inquiry_contract=readonly_contract,
        )
        try:
            verify_release_policy_snapshot(
                conn,
                release_id,
                release["manifest"],
            )
        except PolicySnapshotError as exc:
            raise VersionedReleaseEvidenceError(
                "target release policy snapshot does not match live "
                "configuration"
            ) from exc
        eval_ref = next(
            ref
            for ref in activation.refs
            if ref.kind in {
                "REPORT_EXPLAIN_EVAL",
                "READONLY_INQUIRY_EVAL",
                "AGENT_TRAJECTORY_EVAL",
            }
        )
        _verify_persisted_activation_eval(
            conn,
            release_id=release_id,
            eval_ref=eval_ref,
        )
        existing = conn.execute(
            """
            SELECT operation_id
            FROM runtime_release_operation
            WHERE scope = %s
              AND operation_type = 'ACTIVATE'
              AND release_id = %s
              AND evidence_bundle_sha256 = %s
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                activation.evidence_bundle_sha256,
            ),
        ).fetchone()
        if existing is not None:
            latest = _latest_switch_operation(conn)
            if (
                latest is not None
                and latest["operation_id"]
                == existing["operation_id"]
            ):
                if dry_run:
                    conn.rollback()
                    return {
                        **_activation_payload(
                            activation,
                            operation_id=existing[
                                "operation_id"
                            ],
                        ),
                        "action": "VALIDATE",
                        "operator_id": actor_value,
                        "dry_run": True,
                        "would_apply": False,
                        "replayed": True,
                    }
                conn.commit()
                return {
                    **_activation_payload(
                        activation,
                        operation_id=existing["operation_id"],
                    ),
                    "action": "ACTIVATE",
                    "operator_id": actor_value,
                    "replayed": True,
                }
            raise VersionedReleaseEvidenceError(
                "activation evidence is stale and cannot overwrite a newer switch"
            )

        previous_release_id = _current_active_release_id(conn)
        if dry_run:
            conn.rollback()
            return {
                **_activation_payload(activation),
                "action": "VALIDATE",
                "operator_id": actor_value,
                "previous_release_id": previous_release_id,
                "dry_run": True,
                "would_apply": True,
                "replayed": False,
            }
        evidence_refs = Jsonb([
            ref.payload() for ref in activation.refs
        ])
        conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'PUBLISH', %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (
                scope, operation_type, release_id,
                evidence_bundle_sha256
            ) DO NOTHING
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                previous_release_id,
                actor_value,
                runtime.probability_algorithm_version,
                runtime.probability_parameter_version,
                runtime.report_explain_contract_version,
                evidence_refs,
                activation.evidence_bundle_sha256,
            ),
        )
        conn.execute(
            """
            UPDATE release
            SET status = 'PUBLISHED',
                published_at = COALESCE(published_at, clock_timestamp())
            WHERE release_id = %s
              AND status = 'STAGING'
            """,
            (release_id,),
        )
        inserted = conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'ACTIVATE', %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (
                scope, operation_type, release_id,
                evidence_bundle_sha256
            ) DO NOTHING
            RETURNING operation_id
            """,
            (
                DEFAULT_SCOPE,
                release_id,
                previous_release_id,
                actor_value,
                runtime.probability_algorithm_version,
                runtime.probability_parameter_version,
                runtime.report_explain_contract_version,
                evidence_refs,
                activation.evidence_bundle_sha256,
            ),
        ).fetchone()
        if inserted is None:
            raise VersionedReleaseEvidenceError(
                "activation was concurrently recorded"
            )
        conn.commit()
    return {
        **_activation_payload(
            activation,
            operation_id=inserted["operation_id"],
        ),
        "action": "ACTIVATE",
        "operator_id": actor_value,
        "previous_release_id": previous_release_id,
        "replayed": False,
    }


def activate_versioned_release(
    dsn: str,
    *,
    release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    report_explain_eval: str | Path,
    real_model_baseline: str | Path,
    human_signoff: str | Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    def _load_evidence(
        *,
        release_id: str,
        runtime: ReleaseRuntimeConfig,
    ) -> ActivationEvidence:
        return validate_activation_evidence(
            release_id=release_id,
            runtime=runtime,
            algorithm_golden=algorithm_golden,
            distribution_gate=distribution_gate,
            report_explain_eval=report_explain_eval,
            real_model_baseline=real_model_baseline,
            human_signoff=human_signoff,
        )
    return _activate_versioned_release(
        dsn,
        release_id=release_id,
        actor=actor,
        evidence_loader=_load_evidence,
        dry_run=dry_run,
    )


def activate_readonly_inquiry_release(
    dsn: str,
    *,
    release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    readonly_inquiry_eval: str | Path,
    human_signoff: str | Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    def _load_evidence(
        *,
        release_id: str,
        runtime: ReleaseRuntimeConfig,
    ) -> ActivationEvidence:
        return validate_readonly_inquiry_activation_evidence(
            release_id=release_id,
            runtime=runtime,
            algorithm_golden=algorithm_golden,
            distribution_gate=distribution_gate,
            readonly_inquiry_eval=readonly_inquiry_eval,
            human_signoff=human_signoff,
        )

    return _activate_versioned_release(
        dsn,
        release_id=release_id,
        actor=actor,
        evidence_loader=_load_evidence,
        dry_run=dry_run,
    )


def activate_agent_trajectory_release(
    dsn: str,
    *,
    release_id: str,
    actor: str,
    algorithm_golden: str | Path,
    distribution_gate: str | Path,
    agent_trajectory_eval: str | Path,
    agent_trajectory_signoff: str | Path,
    fault_injected_eval: str | Path,
    baseline_eval: str | Path,
    baseline_signoff: str | Path,
    baseline_diff: str | Path,
    human_signoff: str | Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    def _load_evidence(
        *,
        release_id: str,
        runtime: ReleaseRuntimeConfig,
    ) -> ActivationEvidence:
        return validate_agent_trajectory_activation_evidence(
            release_id=release_id,
            runtime=runtime,
            algorithm_golden=algorithm_golden,
            distribution_gate=distribution_gate,
            agent_trajectory_eval=agent_trajectory_eval,
            agent_trajectory_signoff=(
                agent_trajectory_signoff
            ),
            fault_injected_eval=fault_injected_eval,
            baseline_eval=baseline_eval,
            baseline_signoff=baseline_signoff,
            baseline_diff=baseline_diff,
            human_signoff=human_signoff,
        )

    return _activate_versioned_release(
        dsn,
        release_id=release_id,
        actor=actor,
        evidence_loader=_load_evidence,
        dry_run=dry_run,
    )


def rollback_versioned_release(
    dsn: str,
    *,
    actor: str,
    reason: str,
    to_release_id: str | None = None,
    evidence_path: str | Path | None = None,
) -> dict[str, Any]:
    actor_value = actor.strip()
    reason_value = reason.strip()
    if not actor_value or not reason_value:
        raise ValueError("actor and reason are required")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _advisory_lock(conn)
        current = _latest_switch_operation(conn)
        if current is None:
            raise VersionedReleaseEvidenceError(
                "no active version switch exists to roll back"
            )
        from_release_id = str(current["release_id"])
        target_release_id = (
            str(to_release_id).strip()
            if to_release_id
            else str(current["previous_release_id"] or "").strip()
        )
        if (
            not target_release_id
            or target_release_id == from_release_id
        ):
            raise VersionedReleaseEvidenceError(
                "rollback target must differ from active release"
            )
        target = conn.execute(
            """
            SELECT status, manifest, revoked_at
            FROM release
            WHERE release_id = %s
            """,
            (target_release_id,),
        ).fetchone()
        if (
            target is None
            or target["status"] != "PUBLISHED"
            or target["revoked_at"] is not None
        ):
            raise VersionedReleaseEvidenceError(
                "rollback target is missing, revoked or unpublished"
            )
        try:
            target_runtime = resolve_release_runtime_config(
                target["manifest"]
            )
        except ReleaseRuntimeConfigError as exc:
            raise VersionedReleaseEvidenceError(
                "rollback target runtime config is invalid"
            ) from exc
        try:
            verify_release_policy_snapshot(
                conn,
                target_release_id,
                target["manifest"],
                require_snapshot_when_configured=False,
            )
        except PolicySnapshotError as exc:
            raise VersionedReleaseEvidenceError(
                "rollback target policy snapshot does not match live "
                "configuration"
            ) from exc
        refs = [{
            "kind": ROLLBACK_EVIDENCE_KIND,
            "artifact_id": (
                f"rollback:{from_release_id}:{target_release_id}"
            ),
            "sha256": current["evidence_bundle_sha256"],
            "identity": {
                "reason": reason_value,
                "from_release_id": from_release_id,
                "to_release_id": target_release_id,
                "from_operation_id": int(current["operation_id"]),
                "from_evidence_bundle_sha256": (
                    current["evidence_bundle_sha256"]
                ),
                "operator_id": actor_value,
            },
        }]
        if evidence_path is not None:
            path = Path(evidence_path)
            refs.append({
                "kind": "ROLLBACK_EVIDENCE",
                "artifact_id": path.name,
                "sha256": _sha256_file(path),
                "identity": {
                    "reason": reason_value,
                    "from_release_id": from_release_id,
                    "to_release_id": target_release_id,
                },
            })
        bundle_sha256 = sha256_json(refs)
        existing = conn.execute(
            """
            SELECT operation_id
            FROM runtime_release_operation
            WHERE scope = %s
              AND operation_type = 'ROLLBACK'
              AND release_id = %s
              AND evidence_bundle_sha256 = %s
            """,
            (
                DEFAULT_SCOPE,
                target_release_id,
                bundle_sha256,
            ),
        ).fetchone()
        if existing is not None:
            latest = _latest_switch_operation(conn)
            if (
                latest is not None
                and latest["operation_id"]
                == existing["operation_id"]
            ):
                conn.commit()
                return {
                    "action": "ROLLBACK",
                    "release_id": target_release_id,
                    "previous_release_id": from_release_id,
                    "operator_id": actor_value,
                    "reason": reason_value,
                    "evidence_bundle_sha256": bundle_sha256,
                    "operation_id": int(existing["operation_id"]),
                    "replayed": True,
                }
            raise VersionedReleaseEvidenceError(
                "rollback evidence is stale"
            )
        inserted = conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id,
                previous_release_id, operator_id,
                probability_algorithm_version,
                probability_parameter_version,
                report_explain_contract_version,
                evidence_refs, evidence_bundle_sha256
            ) VALUES (
                %s, 'ROLLBACK', %s, %s, %s, %s, %s, %s, %s, %s
            )
            RETURNING operation_id
            """,
            (
                DEFAULT_SCOPE,
                target_release_id,
                from_release_id,
                actor_value,
                target_runtime.probability_algorithm_version,
                target_runtime.probability_parameter_version,
                target_runtime.report_explain_contract_version,
                Jsonb(refs),
                bundle_sha256,
            ),
        ).fetchone()
        conn.commit()
    return {
        "action": "ROLLBACK",
        "release_id": target_release_id,
        "previous_release_id": from_release_id,
        "operator_id": actor_value,
        "reason": reason_value,
        "evidence_bundle_sha256": bundle_sha256,
        "operation_id": int(inserted["operation_id"]),
        "replayed": False,
    }


def release_status(dsn: str) -> dict[str, Any]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        current = _latest_switch_operation(conn)
        release_id = _current_active_release_id(conn)
        if release_id is None:
            return {
                "active_release_id": None,
                "evidence_profile": None,
            }
        evidence_profile = _active_release_evidence_profile(
            conn,
            release_id,
        )
        release = conn.execute(
            """
            SELECT status, manifest
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        ).fetchone()
    runtime = resolve_release_runtime_config(release["manifest"])
    return {
        "active_release_id": release_id,
        "release_status": release["status"],
        "evidence_profile": evidence_profile,
        "runtime_config": runtime.manifest_payload(),
        "policy_snapshot_sha256": release["manifest"].get(
            "policy_snapshot_sha256"
        ),
        "latest_switch": (
            {
                "operation_id": int(current["operation_id"]),
                "operation_type": current["operation_type"],
                "operator_id": current["operator_id"],
                "evidence_bundle_sha256": (
                    current["evidence_bundle_sha256"]
                ),
                "created_at": current["created_at"].isoformat(),
            }
            if current is not None
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    from versioned_release_cli import main as _main

    return _main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
