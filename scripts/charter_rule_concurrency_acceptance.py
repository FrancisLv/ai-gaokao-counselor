"""Persist and enforce serial-vs-concurrent rule extraction acceptance."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping, Sequence
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from charter_rule_extraction_concurrency import (
    validate_batch_concurrency,
)


ACCEPTANCE_VERSION = "concurrency-acceptance-v1"
DEFAULT_PERFORMANCE_TARGET_MS = 240_000

_VOLATILE_KEYS = {
    "batch_id",
    "candidate_id",
    "completed_at",
    "created_at",
    "decided_at",
    "evidence_id",
    "representative_candidate_id",
    "representative_rule_template_id",
    "reviewed_at",
    "rule_binding_id",
    "rule_template_id",
    "updated_at",
    "verified_at",
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _jsonable(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    return value


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            _jsonable(value),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def _clean_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _clean_json(item)
            for key, item in value.items()
            if str(key) not in _VOLATILE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_clean_json(item) for item in value]
    return _jsonable(value)


def _clean_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return _clean_json(dict(row))


def _stable_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (_clean_row(row) for row in rows),
        key=lambda row: json.dumps(
            row,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ),
    )


def _parse_batch_id(value: str) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise ValueError("CHARTER_RULE_BATCH_ID_INVALID") from exc


def load_batch(conn, batch_id: str) -> dict[str, Any]:
    batch_id = _parse_batch_id(batch_id)
    row = conn.execute(
        """
        SELECT batch_id::text, release_id,
               btrim(source_snapshot_sha256::text) AS source_snapshot_sha256,
               status, prompt_template_key, prompt_template_version,
               response_schema_key, response_schema_version, model_id,
               extraction_contract_version, rollout_policy_version,
               rollout_role, batch_concurrency, created_at, completed_at
        FROM rule_extraction_batch
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchone()
    if row is None:
        raise ValueError("CHARTER_RULE_BATCH_NOT_FOUND:" + batch_id)
    result = dict(row)
    result["batch_id"] = str(result["batch_id"])
    result["source_snapshot_sha256"] = str(
        result["source_snapshot_sha256"]
    ).strip()
    result["batch_concurrency"] = int(result["batch_concurrency"])
    return result


def _group_by(
    rows: Sequence[Mapping[str, Any]],
    key: str,
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = dict(row)
        grouped.setdefault(str(item[key]), []).append(item)
    return grouped


_CANDIDATE_RULE_KEYS = (
    "rule_type",
    "expression",
    "requirement",
    "scope",
    "scope_basis",
    "major_names",
    "excluded_major_names",
    "major_scope_items",
    "major_scope_status",
    "required_profile_fields",
    "evidence",
)

_TEMPLATE_KEYS = (
    "university_id",
    "application_year",
    "source_revision_id",
    "source_sha256",
    "rule_type",
    "expression",
    "required_profile_fields",
    "major_selectors",
    "applicability_mode",
    "applicable_provinces",
    "excluded_provinces",
    "source_scope_basis",
    "source_major_names",
    "excluded_major_selectors",
    "all_majors_explicit",
    "source_scope_evidence",
)


def _semantic_template(
    row: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if row is None:
        return None
    cleaned = _clean_row(row)
    return {
        key: cleaned.get(key)
        for key in _TEMPLATE_KEYS
        if key in cleaned
    }


def _semantic_candidate(
    row: Mapping[str, Any],
    *,
    template: Mapping[str, Any] | None,
    evidence: Sequence[Mapping[str, Any]],
    compilations: Sequence[Mapping[str, Any]],
    source_unit_ids: Sequence[str],
) -> dict[str, Any]:
    normalized = _clean_json(row.get("normalized_rule") or {})
    return {
        "doc_id": row.get("doc_id"),
        "chunk_id": row.get("chunk_id"),
        "source_section": row.get("source_section"),
        "source_text": row.get("source_text"),
        "source_sha256": row.get("source_sha256"),
        "clause_classification": row.get("clause_classification"),
        "compile_status": row.get("compile_status"),
        "requires_manual_review": row.get(
            "requires_manual_review"
        ),
        "normalized_rule": {
            key: normalized.get(key)
            for key in _CANDIDATE_RULE_KEYS
            if key in normalized
        },
        "template": _semantic_template(template),
        "evidence": _stable_rows(evidence),
        "major_scope_compilation": _stable_rows(compilations),
        "source_unit_ids": sorted(str(unit) for unit in source_unit_ids),
    }


def _batch_snapshot(conn, batch_id: str) -> dict[str, Any]:
    batch_id = _parse_batch_id(batch_id)
    source_units = conn.execute(
        """
        SELECT doc_id, revision_id::text, unit_id, clause_group_id,
               ordinal, source_section, start_offset, end_offset,
               text_sha256, unit_type, unit_role, unitization_version,
               hard_cue_inventory_version, hard_cue, hard_cue_kinds
        FROM rule_source_unit
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    dispositions = conn.execute(
        """
        SELECT unit_id, disposition, disposition_source,
               extraction_version, failure_code
        FROM rule_source_unit_disposition
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    coverage = conn.execute(
        """
        SELECT doc_id, revision_id::text, extraction_contract_version,
               unitization_version, hard_cue_inventory_version,
               btrim(source_snapshot_sha256::text) AS source_snapshot_sha256,
               btrim(unit_snapshot_sha256::text) AS unit_snapshot_sha256,
               total_units, hard_cue_units, disposed_units,
               unresolved_units, unresolved_zero_candidate_units,
               rule_units, advisory_units, not_relevant_units,
               out_of_v1_scope_units, unsupported_units,
               no_rule_explained_units, manual_exclusion_units
        FROM rule_extraction_coverage
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    checkpoint_rows = conn.execute(
        """
        SELECT initial_batch_index, source_revision_id::text,
               extraction_version,
               btrim(source_snapshot_sha256::text) AS source_snapshot_sha256,
               prompt_key, prompt_version, schema_key, schema_version,
               model_id,
               btrim(extraction_skill_sha256::text) AS extraction_skill_sha256,
               rollout_policy_version, unitization_version,
               hard_cue_inventory_version, max_units_per_request,
               btrim(context_sha256::text) AS context_sha256,
               unit_ids
        FROM rule_extraction_batch_checkpoint
        WHERE batch_id = %s::uuid
        ORDER BY initial_batch_index
        """,
        (batch_id,),
    ).fetchall()

    candidate_rows = conn.execute(
        """
        SELECT candidate_id::text, doc_id, chunk_id, source_section,
               source_text, btrim(source_sha256::text) AS source_sha256,
               clause_classification, normalized_rule, compile_status,
               compile_reason, review_status, requires_manual_review,
               mapping_summary, audit_finding_index, rule_template_id
        FROM rule_extraction_candidate
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    evidence_rows = conn.execute(
        """
        SELECT candidate_id::text, source_unit_id, quote,
               start_offset, end_offset,
               btrim(quote_sha256::text) AS quote_sha256,
               btrim(source_unit_sha256::text) AS source_unit_sha256,
               evidence_role, ordinal
        FROM rule_evidence
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    compilation_rows = conn.execute(
        """
        SELECT candidate_id::text, scope_basis, source_major_names,
               compiled_scope_status, compiled_offers, matches,
               missing_major_names, ambiguous_major_names, diagnostics,
               adapter_version,
               btrim(adapter_sha256::text) AS adapter_sha256,
               btrim(plan_snapshot_sha256::text) AS plan_snapshot_sha256,
               btrim(dependency_sha256::text) AS dependency_sha256
        FROM rule_major_scope_compilation
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    source_candidate_rows = conn.execute(
        """
        SELECT unit_id, candidate_id::text
        FROM rule_source_unit_candidate
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    template_rows = conn.execute(
        """
        SELECT template.*
        FROM rule_template template
        WHERE template.template_id IN (
            SELECT candidate.rule_template_id
            FROM rule_extraction_candidate candidate
            WHERE candidate.batch_id = %s::uuid
              AND candidate.rule_template_id IS NOT NULL
        )
        """,
        (batch_id,),
    ).fetchall()
    semantic_rule_rows = conn.execute(
        """
        SELECT semantic_rule_id, doc_id,
               btrim(semantic_identity_sha256::text)
                   AS semantic_identity_sha256,
               canonical_expression, canonical_major_scope,
               evidence_group,
               btrim(evidence_group_sha256::text) AS evidence_group_sha256,
               university_id, application_year, rule_type,
               representative_candidate_id::text,
               source_priority, merged_candidate_count,
               merged_evidence_count, status
        FROM rule_extraction_semantic_rule
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    semantic_member_rows = conn.execute(
        """
        SELECT semantic_rule_id, candidate_id::text, source_priority,
               ordinal, active
        FROM rule_extraction_semantic_member
        WHERE batch_id = %s::uuid
          AND active = TRUE
        """,
        (batch_id,),
    ).fetchall()
    advisory_rows = conn.execute(
        """
        SELECT source_unit_id, kind, severity, scope_basis,
               major_names, audience_field, audience_values
        FROM eligibility_advisory
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()

    evidence_by_candidate = _group_by(evidence_rows, "candidate_id")
    compilation_by_candidate = _group_by(
        compilation_rows,
        "candidate_id",
    )
    units_by_candidate: dict[str, list[str]] = {}
    for row in source_candidate_rows:
        units_by_candidate.setdefault(
            str(row["candidate_id"]),
            [],
        ).append(str(row["unit_id"]))
    template_by_id = {
        str(row["template_id"]): dict(row)
        for row in template_rows
    }
    representative_candidate_ids = {
        str(row["representative_candidate_id"])
        for row in semantic_rule_rows
        if row["representative_candidate_id"]
    }

    candidates: list[dict[str, Any]] = []
    candidate_key_by_id: dict[str, str] = {}
    for raw in candidate_rows:
        candidate_id = str(raw["candidate_id"])
        row = dict(raw)
        template_id = str(row.pop("rule_template_id") or "")
        payload = _semantic_candidate(
            row,
            template=template_by_id.get(template_id),
            evidence=evidence_by_candidate.get(candidate_id, ()),
            compilations=compilation_by_candidate.get(
                candidate_id,
                (),
            ),
            source_unit_ids=units_by_candidate.get(candidate_id, ()),
        )
        key = _sha256_json(payload)
        candidate_key_by_id[candidate_id] = key
        if candidate_id in representative_candidate_ids:
            candidates.append(
                {"semantic_key": key, "payload": payload}
            )

    members_by_rule: dict[str, list[str]] = {}
    for row in semantic_member_rows:
        candidate_key = candidate_key_by_id.get(
            str(row["candidate_id"])
        )
        if candidate_key is not None:
            members_by_rule.setdefault(
                str(row["semantic_rule_id"]),
                [],
            ).append(candidate_key)

    semantic_rules: list[dict[str, Any]] = []
    for raw in semantic_rule_rows:
        row = dict(raw)
        semantic_rule_id = str(row.pop("semantic_rule_id"))
        representative_id = str(
            row.pop("representative_candidate_id") or ""
        )
        payload = {
            **_clean_row(row),
            "representative_candidate_key": candidate_key_by_id.get(
                representative_id,
                "",
            ),
            "member_candidate_keys": sorted(
                members_by_rule.get(semantic_rule_id, ())
            ),
        }
        semantic_rules.append(
            {
                "semantic_key": _sha256_json(payload),
                "payload": payload,
            }
        )

    checkpoints: list[dict[str, Any]] = []
    for row in checkpoint_rows:
        checkpoint = dict(row)
        checkpoint["identity"] = {
            key: checkpoint.pop(key)
            for key in (
                "extraction_version",
                "source_snapshot_sha256",
                "prompt_key",
                "prompt_version",
                "schema_key",
                "schema_version",
                "model_id",
                "extraction_skill_sha256",
                "rollout_policy_version",
                "unitization_version",
                "hard_cue_inventory_version",
                "max_units_per_request",
            )
        }
        checkpoints.append(checkpoint)

    return {
        "source_units": _stable_rows(source_units),
        "dispositions": _stable_rows(dispositions),
        "coverage": _stable_rows(coverage),
        "advisories": _stable_rows(advisory_rows),
        "checkpoints": sorted(
            checkpoints,
            key=lambda row: int(row["initial_batch_index"]),
        ),
        "candidates": sorted(
            candidates,
            key=lambda row: (
                row["semantic_key"],
                json.dumps(
                    row["payload"],
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ),
            ),
        ),
        "semantic_rules": sorted(
            semantic_rules,
            key=lambda row: (
                row["semantic_key"],
                json.dumps(
                    row["payload"],
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ),
            ),
        ),
    }


def _batch_metrics(conn, batch: Mapping[str, Any]) -> dict[str, int]:
    batch_id = str(batch["batch_id"])
    checkpoints = conn.execute(
        """
        SELECT attempt_count, recovery_path
        FROM rule_extraction_batch_checkpoint
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    progress_row = conn.execute(
        """
        SELECT recovery_count
        FROM rule_extraction_batch_progress
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchone()
    permanent_failures = conn.execute(
        """
        SELECT COUNT(*)::int AS count
        FROM rule_source_unit_disposition
        WHERE batch_id = %s::uuid
          AND disposition = 'UNSUPPORTED'
          AND failure_code <> ''
        """,
        (batch_id,),
    ).fetchone()["count"]
    started_at = batch.get("created_at")
    completed_at = batch.get("completed_at")
    elapsed_ms = 0
    if isinstance(started_at, datetime) and isinstance(
        completed_at,
        datetime,
    ):
        elapsed_ms = max(
            0,
            int(
                (completed_at - started_at).total_seconds()
                * 1000
            ),
        )
    recovery_events = sum(
        len(row["recovery_path"] or ())
        for row in checkpoints
    )
    progress_recovery_count = (
        int(progress_row["recovery_count"])
        if progress_row is not None
        else 0
    )
    return {
        "elapsed_ms": elapsed_ms,
        "call_count": sum(
            int(row["attempt_count"] or 0)
            for row in checkpoints
        ),
        "recovery_count": max(
            recovery_events,
            progress_recovery_count,
        ),
        "permanent_failure_count": int(permanent_failures or 0),
    }


def evaluate_concurrency_acceptance(
    *,
    semantic_equal: bool,
    concurrent_elapsed_ms: int,
    performance_target_ms: int,
    serial_permanent_failure_count: int,
    concurrent_permanent_failure_count: int,
) -> dict[str, Any]:
    blockers: list[str] = []
    if not semantic_equal:
        blockers.append("SEMANTIC_RESULTS_DIFFER")
    if (
        concurrent_permanent_failure_count
        > serial_permanent_failure_count
    ):
        blockers.append("NEW_PERMANENT_FAILURE")
    if concurrent_elapsed_ms > performance_target_ms:
        blockers.append("PERFORMANCE_TARGET_EXCEEDED")
    return {
        "status": "PASS" if not blockers else "FAIL",
        "blockers": sorted(set(blockers)),
    }


def persist_concurrency_acceptance(
    dsn: str,
    *,
    serial_batch_id: str,
    concurrent_batch_id: str,
    performance_target_ms: int = DEFAULT_PERFORMANCE_TARGET_MS,
    verified_by: str,
) -> dict[str, Any]:
    if performance_target_ms <= 0:
        raise ValueError(
            "CHARTER_RULE_CONCURRENCY_TARGET_INVALID"
        )
    if not verified_by.strip():
        raise ValueError(
            "CHARTER_RULE_CONCURRENCY_VERIFIER_REQUIRED"
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        serial_batch = load_batch(conn, serial_batch_id)
        concurrent_batch = load_batch(conn, concurrent_batch_id)
        blockers: list[str] = []
        if serial_batch["status"] != "REVIEW_READY":
            blockers.append("SERIAL_BATCH_NOT_REVIEW_READY")
        if concurrent_batch["status"] != "REVIEW_READY":
            blockers.append("CONCURRENT_BATCH_NOT_REVIEW_READY")
        if serial_batch["batch_concurrency"] != 1:
            blockers.append("SERIAL_CONCURRENCY_NOT_ONE")
        concurrent_concurrency = validate_batch_concurrency(
            concurrent_batch["batch_concurrency"]
        )
        if concurrent_concurrency <= 1:
            blockers.append("CONCURRENT_CONCURRENCY_NOT_GREATER_THAN_ONE")
        for key in (
            "source_snapshot_sha256",
            "prompt_template_key",
            "prompt_template_version",
            "response_schema_key",
            "response_schema_version",
            "model_id",
            "extraction_contract_version",
        ):
            if serial_batch[key] != concurrent_batch[key]:
                blockers.append("BATCH_IDENTITY_MISMATCH:" + key)

        serial_snapshot = _batch_snapshot(
            conn,
            serial_batch["batch_id"],
        )
        concurrent_snapshot = _batch_snapshot(
            conn,
            concurrent_batch["batch_id"],
        )
        section_names = sorted(serial_snapshot)
        section_hashes = {
            name: {
                "serial": _sha256_json(serial_snapshot[name]),
                "concurrent": _sha256_json(
                    concurrent_snapshot[name]
                ),
            }
            for name in section_names
        }
        mismatched_sections = [
            name
            for name in section_names
            if serial_snapshot[name] != concurrent_snapshot[name]
        ]
        if mismatched_sections:
            blockers.append("SEMANTIC_SNAPSHOT_MISMATCH")
        if not serial_snapshot["checkpoints"]:
            blockers.append("SERIAL_CHECKPOINTS_MISSING")
        if not concurrent_snapshot["checkpoints"]:
            blockers.append("CONCURRENT_CHECKPOINTS_MISSING")

        serial_metrics = _batch_metrics(conn, serial_batch)
        concurrent_metrics = _batch_metrics(
            conn,
            concurrent_batch,
        )
        semantic_equal = (
            serial_snapshot == concurrent_snapshot
            and not any(
                blocker.startswith("BATCH_IDENTITY_MISMATCH:")
                for blocker in blockers
            )
        )
        decision = evaluate_concurrency_acceptance(
            semantic_equal=semantic_equal,
            concurrent_elapsed_ms=concurrent_metrics["elapsed_ms"],
            performance_target_ms=performance_target_ms,
            serial_permanent_failure_count=serial_metrics[
                "permanent_failure_count"
            ],
            concurrent_permanent_failure_count=concurrent_metrics[
                "permanent_failure_count"
            ],
        )
        blockers.extend(decision["blockers"])
        status = "PASS" if not blockers else "FAIL"
        report = {
            "acceptance_version": ACCEPTANCE_VERSION,
            "source_snapshot_sha256": serial_batch[
                "source_snapshot_sha256"
            ],
            "serial": {
                "batch_id": serial_batch["batch_id"],
                "batch_concurrency": serial_batch[
                    "batch_concurrency"
                ],
                **serial_metrics,
                "semantic_sha256": _sha256_json(serial_snapshot),
            },
            "concurrent": {
                "batch_id": concurrent_batch["batch_id"],
                "batch_concurrency": concurrent_batch[
                    "batch_concurrency"
                ],
                **concurrent_metrics,
                "semantic_sha256": _sha256_json(
                    concurrent_snapshot
                ),
            },
            "comparison": {
                "semantic_equal": semantic_equal,
                "sections": section_hashes,
                "mismatched_sections": mismatched_sections,
            },
            "performance_target_ms": performance_target_ms,
            "blockers": sorted(set(blockers)),
            "status": status,
        }
        report_sha256 = _sha256_json(report)
        acceptance_id = "chre_concurrency_" + report_sha256[:24]
        existing = conn.execute(
            """
            SELECT *
            FROM charter_rule_extraction_concurrency_acceptance
            WHERE serial_batch_id = %s::uuid
              AND concurrent_batch_id = %s::uuid
            """,
            (serial_batch["batch_id"], concurrent_batch["batch_id"]),
        ).fetchone()
        if existing is not None:
            if str(existing["semantic_report_sha256"]).strip() != report_sha256:
                raise ValueError(
                    "CHARTER_RULE_CONCURRENCY_ACCEPTANCE_CONFLICT"
                )
            return _jsonable(dict(existing))
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_concurrency_acceptance (
                acceptance_id, serial_batch_id, concurrent_batch_id,
                source_snapshot_sha256, serial_concurrency,
                concurrent_concurrency, performance_target_ms,
                serial_elapsed_ms, concurrent_elapsed_ms,
                serial_call_count, concurrent_call_count,
                concurrent_recovery_count,
                serial_permanent_failure_count,
                concurrent_permanent_failure_count,
                semantic_equal, semantic_report_sha256,
                acceptance_status, report, verified_by
            ) VALUES (
                %s, %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                acceptance_id,
                serial_batch["batch_id"],
                concurrent_batch["batch_id"],
                serial_batch["source_snapshot_sha256"],
                serial_batch["batch_concurrency"],
                concurrent_batch["batch_concurrency"],
                performance_target_ms,
                serial_metrics["elapsed_ms"],
                concurrent_metrics["elapsed_ms"],
                serial_metrics["call_count"],
                concurrent_metrics["call_count"],
                concurrent_metrics["recovery_count"],
                serial_metrics["permanent_failure_count"],
                concurrent_metrics["permanent_failure_count"],
                semantic_equal,
                report_sha256,
                status,
                Jsonb(report),
                verified_by,
            ),
        )
        row = conn.execute(
            """
            SELECT *
            FROM charter_rule_extraction_concurrency_acceptance
            WHERE acceptance_id = %s
            """,
            (acceptance_id,),
        ).fetchone()
        conn.commit()
        return _jsonable(dict(row))


def _checkpoint_policy_identity(
    conn,
    batch_id: str,
) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT DISTINCT extraction_version, prompt_key,
               prompt_version, schema_key, schema_version,
               unitization_version, hard_cue_inventory_version
        FROM rule_extraction_batch_checkpoint
        WHERE batch_id = %s::uuid
        """,
        (batch_id,),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError(
            "CHARTER_RULE_CONCURRENCY_CHECKPOINT_IDENTITY_INVALID"
        )
    return dict(rows[0])


def activate_batch_concurrency_policy(
    dsn: str,
    *,
    acceptance_id: str,
    policy_version: str,
    activated_by: str,
) -> dict[str, Any]:
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError(
            "CHARTER_RULE_CONCURRENCY_POLICY_IDENTITY_MISSING"
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        acceptance = conn.execute(
            """
            SELECT *
            FROM charter_rule_extraction_concurrency_acceptance
            WHERE acceptance_id = %s
            """,
            (acceptance_id,),
        ).fetchone()
        if acceptance is None:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_ACCEPTANCE_NOT_FOUND"
            )
        if acceptance["acceptance_status"] != "PASS":
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_ACCEPTANCE_NOT_PASSED"
            )
        serial_batch = load_batch(
            conn,
            str(acceptance["serial_batch_id"]),
        )
        concurrent_batch = load_batch(
            conn,
            str(acceptance["concurrent_batch_id"]),
        )
        if (
            serial_batch["batch_concurrency"]
            != int(acceptance["serial_concurrency"])
            or concurrent_batch["batch_concurrency"]
            != int(acceptance["concurrent_concurrency"])
        ):
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_BATCH_CONSISTENCY_FAILED"
            )
        identity = _checkpoint_policy_identity(
            conn,
            serial_batch["batch_id"],
        )
        concurrent_identity = _checkpoint_policy_identity(
            conn,
            concurrent_batch["batch_id"],
        )
        if identity != concurrent_identity:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_EXTRACTION_IDENTITY_MISMATCH"
            )
        extraction_version = str(identity["extraction_version"])
        if not extraction_version.startswith("source-unit-"):
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_REQUIRES_SOURCE_UNIT"
            )
        existing_policy = conn.execute(
            """
            SELECT policy_version, extraction_version, prompt_version,
                   schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   prefilter_mode, prefilter_prompt_version,
                   prefilter_schema_version, prefilter_route_version,
                   prefilter_attestation_id
            FROM charter_rule_extraction_rollout_policy
            WHERE status = 'ACTIVE'
            FOR UPDATE
            """
        ).fetchone()
        if existing_policy is not None:
            for key in (
                "extraction_version",
                "prompt_version",
                "schema_version",
                "unitization_version",
                "hard_cue_inventory_version",
            ):
                if existing_policy[key] != identity[key]:
                    raise ValueError(
                        "CHARTER_RULE_CONCURRENCY_POLICY_CONTRACT_CHANGED:"
                        + key
                    )
        duplicate = conn.execute(
            """
            SELECT 1
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        if duplicate is not None:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_POLICY_ALREADY_EXISTS"
            )
        predecessor = (
            str(existing_policy["policy_version"])
            if existing_policy is not None
            else ""
        )
        if existing_policy is not None:
            conn.execute(
                """
                UPDATE charter_rule_extraction_rollout_policy
                SET status = 'SUPERSEDED'
                WHERE policy_version = %s
                  AND status = 'ACTIVE'
                """,
                (predecessor,),
            )
        eval_identity = {
            "kind": "CONCURRENCY_ACCEPTANCE",
            "acceptance_id": acceptance_id,
            "serial_batch_id": serial_batch["batch_id"],
            "concurrent_batch_id": concurrent_batch["batch_id"],
            "performance_target_ms": int(
                acceptance["performance_target_ms"]
            ),
            "semantic_report_sha256": str(
                acceptance["semantic_report_sha256"]
            ),
        }
        prefilter_mode = (
            str(existing_policy["prefilter_mode"])
            if existing_policy is not None
            else "DISABLED"
        )
        prefilter_prompt_version = (
            str(existing_policy["prefilter_prompt_version"])
            if existing_policy is not None
            else ""
        )
        prefilter_schema_version = (
            str(existing_policy["prefilter_schema_version"])
            if existing_policy is not None
            else ""
        )
        prefilter_route_version = (
            str(existing_policy["prefilter_route_version"])
            if existing_policy is not None
            else ""
        )
        prefilter_attestation_id = (
            existing_policy["prefilter_attestation_id"]
            if existing_policy is not None
            else None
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
                activated_by, eval_run_identity,
                eval_dataset_version, eval_dataset_sha256,
                shadow_batch_id, shadow_review_sha256,
                predecessor_policy_version, status
            ) VALUES (
                %s, 'SOURCE_UNIT', %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s::uuid, %s, NULLIF(%s, ''), 'ACTIVE'
            )
            """,
            (
                policy_version,
                identity["extraction_version"],
                identity["prompt_version"],
                identity["schema_version"],
                identity["unitization_version"],
                identity["hard_cue_inventory_version"],
                int(acceptance["concurrent_concurrency"]),
                prefilter_mode,
                prefilter_prompt_version,
                prefilter_schema_version,
                prefilter_route_version,
                prefilter_attestation_id,
                activated_by,
                Jsonb(eval_identity),
                "concurrency-acceptance:"
                + str(acceptance_id),
                str(acceptance["semantic_report_sha256"]),
                concurrent_batch["batch_id"],
                str(acceptance["semantic_report_sha256"]),
                predecessor,
            ),
        )
        row = conn.execute(
            """
            SELECT policy_version, mode, extraction_version,
                   prompt_version, schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   prefilter_mode, prefilter_prompt_version,
                   prefilter_schema_version, prefilter_route_version,
                   prefilter_attestation_id,
                   predecessor_policy_version, status
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        conn.commit()
        return _jsonable(dict(row))


def activate_serial_concurrency_rollback(
    dsn: str,
    *,
    policy_version: str,
    activated_by: str,
    reason: str,
) -> dict[str, Any]:
    if (
        not policy_version.strip()
        or not activated_by.strip()
        or not reason.strip()
    ):
        raise ValueError(
            "CHARTER_RULE_CONCURRENCY_ROLLBACK_IDENTITY_MISSING"
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        active = conn.execute(
            """
            SELECT *
            FROM charter_rule_extraction_rollout_policy
            WHERE status = 'ACTIVE'
            FOR UPDATE
            """
        ).fetchone()
        if active is None:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_ACTIVE_POLICY_MISSING"
            )
        if int(active["batch_concurrency"]) <= 1:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_ALREADY_SERIAL"
            )
        duplicate = conn.execute(
            """
            SELECT 1
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        if duplicate is not None:
            raise ValueError(
                "CHARTER_RULE_CONCURRENCY_POLICY_ALREADY_EXISTS"
            )
        conn.execute(
            """
            UPDATE charter_rule_extraction_rollout_policy
            SET status = 'SUPERSEDED'
            WHERE policy_version = %s
              AND status = 'ACTIVE'
            """,
            (active["policy_version"],),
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
                activated_by, eval_run_identity,
                eval_dataset_version, eval_dataset_sha256,
                shadow_batch_id, shadow_review_sha256,
                predecessor_policy_version, status
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, 1,
                %s, %s, %s, %s, %s,
                %s, %s, 'concurrency-rollback', %s,
                NULL, %s, %s, 'ACTIVE'
            )
            """,
            (
                policy_version,
                active["mode"],
                active["extraction_version"],
                active["prompt_version"],
                active["schema_version"],
                active["unitization_version"],
                active["hard_cue_inventory_version"],
                active["prefilter_mode"],
                active["prefilter_prompt_version"],
                active["prefilter_schema_version"],
                active["prefilter_route_version"],
                active["prefilter_attestation_id"],
                activated_by,
                Jsonb(
                    {
                        "kind": "CONCURRENCY_ROLLBACK",
                        "predecessor_policy_version": str(
                            active["policy_version"]
                        ),
                        "reason": reason,
                    }
                ),
                "0" * 64,
                "0" * 64,
                str(active["policy_version"]),
            ),
        )
        row = conn.execute(
            """
            SELECT policy_version, mode, extraction_version,
                   prompt_version, schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   prefilter_mode, prefilter_prompt_version,
                   prefilter_schema_version, prefilter_route_version,
                   prefilter_attestation_id,
                   predecessor_policy_version, status
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        conn.commit()
        return _jsonable(dict(row))
