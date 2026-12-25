"""Persist deterministic rule-source-unit coverage for one charter revision."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from canonical_json import sha256_json
from charter_rule_source_units import (
    HardCueInventory,
    RuleSourceUnit,
    RuleSourceUnitSet,
    build_coverage_plan,
    build_outcome_coverage_plan,
    sha256_text,
)


SOURCE_UNIT_CONTRACT_VERSION = "SOURCE_UNIT_COVERAGE_V1"
DERIVED_DISPOSITION_SOURCE = "LEGACY_CHUNK_CANDIDATE_EXACT_MATCH"
MODEL_DISPOSITION_SOURCE = "MODEL_SOURCE_UNIT_V1"
REEXTRACTION_DISPOSITION_SOURCE = "MODEL_SOURCE_UNIT_REEXTRACT_V1"
SOURCE_UNIT_REEXTRACT_CONTRACT_VERSION = "SOURCE_UNIT_REEXTRACT_V1"


def semantic_group_summary(
    members: list[Mapping[str, Any]],
    *,
    preferred_candidate_id: str = "",
) -> dict[str, Any] | None:
    if not members:
        return None
    ordered = sorted(
        members,
        key=lambda item: (
            int(item.get("source_priority", 1)),
            int(item.get("ordinal", 0)),
            str(item.get("candidate_id") or ""),
        ),
    )
    minimum_priority = int(
        ordered[0].get("source_priority", 1)
    )
    representative = next(
        (
            item
            for item in ordered
            if str(item.get("candidate_id") or "")
            == preferred_candidate_id
            and int(item.get("source_priority", 1))
            == minimum_priority
        ),
        ordered[0],
    )
    evidence_count = sum(
        max(0, int(item.get("evidence_count", 0)))
        for item in ordered
    )
    if evidence_count < 1:
        raise ValueError("RULE_SEMANTIC_GROUP_EVIDENCE_MISSING")
    return {
        "representative_candidate_id": str(
            representative.get("candidate_id") or ""
        ),
        "representative_rule_template_id": (
            str(representative.get("rule_template_id") or "")
            or None
        ),
        "source_priority": minimum_priority,
        "merged_candidate_count": len(ordered),
        "merged_evidence_count": evidence_count,
    }


def _write_disposition_revision(
    conn,
    *,
    batch_id: str,
    unit_id: str,
    outcome: Any,
    disposition_source: str,
    decided_by: str,
    extraction_version: str,
    job_id: str | None = None,
) -> int:
    current = conn.execute(
        """
        SELECT revision
        FROM rule_source_unit_disposition
        WHERE batch_id = %s::uuid AND unit_id = %s
        FOR UPDATE
        """,
        (batch_id, unit_id),
    ).fetchone()
    revision = int(current["revision"] or 0) + 1 if current else 1
    conn.execute(
        """
        INSERT INTO rule_source_unit_disposition_revision (
            batch_id, unit_id, revision, disposition, disposition_source,
            rationale, decided_by, decided_at, extraction_version,
            failure_code, failure_message, attempt_count, split_depth, job_id
        )
        SELECT %s::uuid, %s, %s, %s, %s, %s, %s, clock_timestamp(),
               %s, %s, %s, %s, %s, %s::uuid
        """,
        (
            batch_id,
            unit_id,
            revision,
            outcome.disposition,
            disposition_source,
            outcome.review_note,
            decided_by,
            extraction_version,
            outcome.failure_code,
            outcome.failure_message,
            outcome.attempt_count,
            outcome.split_depth,
            job_id,
        ),
    )
    conn.execute(
        """
        INSERT INTO rule_source_unit_disposition (
            batch_id, unit_id, disposition, disposition_source,
            rationale, decided_by, extraction_version,
            failure_code, failure_message, attempt_count, split_depth,
            revision
        ) VALUES (
            %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (batch_id, unit_id) DO UPDATE SET
            disposition = EXCLUDED.disposition,
            disposition_source = EXCLUDED.disposition_source,
            rationale = EXCLUDED.rationale,
            decided_by = EXCLUDED.decided_by,
            decided_at = clock_timestamp(),
            extraction_version = EXCLUDED.extraction_version,
            failure_code = EXCLUDED.failure_code,
            failure_message = EXCLUDED.failure_message,
            attempt_count = EXCLUDED.attempt_count,
            split_depth = EXCLUDED.split_depth,
            revision = EXCLUDED.revision
        """,
        (
            batch_id,
            unit_id,
            outcome.disposition,
            disposition_source,
            outcome.review_note,
            decided_by,
            extraction_version,
            outcome.failure_code,
            outcome.failure_message,
            outcome.attempt_count,
            outcome.split_depth,
            revision,
        ),
    )
    return revision


def _insert_current_mapping(
    conn,
    *,
    batch_id: str,
    unit_id: str,
    candidate_id: str,
) -> None:
    generation = int(
        conn.execute(
            """
            SELECT COALESCE(MAX(generation), 0) + 1 AS generation
            FROM rule_source_unit_candidate
            WHERE batch_id = %s::uuid AND unit_id = %s
            """,
            (batch_id, unit_id),
        ).fetchone()["generation"]
    )
    conn.execute(
        """
        INSERT INTO rule_source_unit_candidate (
            batch_id, unit_id, candidate_id, active, generation
        ) VALUES (%s::uuid, %s, %s::uuid, TRUE, %s)
        ON CONFLICT (batch_id, unit_id, candidate_id) DO UPDATE SET
            active = TRUE,
            generation = GREATEST(
                rule_source_unit_candidate.generation,
                EXCLUDED.generation
            ),
            retired_job_id = NULL,
            retired_at = NULL
        """,
        (batch_id, unit_id, candidate_id, generation),
    )


def _persist_eligibility_advisory(
    conn,
    *,
    batch_id: str,
    doc_id: str,
    revision_id: str,
    unit: RuleSourceUnit,
    advisory: dict[str, Any],
) -> None:
    advisory_key = str(advisory["advisory_key"])
    advisory_id = uuid5(
        NAMESPACE_URL,
        f"{batch_id}:{unit.unit_id}:{advisory_key}",
    )
    content_sha256 = sha256_json(
        {
            "advisory_key": advisory_key,
            "source_unit_id": unit.unit_id,
            "kind": advisory["kind"],
            "condition_text": advisory["condition_text"],
            "message": advisory["message"],
            "severity": advisory["severity"],
            "scope_basis": advisory["scope_basis"],
            "major_names": list(advisory["major_names"]),
            "audience_field": advisory.get("audience_field") or None,
            "audience_values": list(advisory.get("audience_values") or ()),
            "evidence": [
                {
                    "source_unit_id": evidence["source_unit_id"],
                    "quote": evidence["quote"],
                    "start_offset": evidence["start_offset"],
                    "end_offset": evidence["end_offset"],
                    "quote_sha256": evidence["quote_sha256"],
                    "source_unit_sha256": evidence[
                        "source_unit_sha256"
                    ],
                    "role": evidence["role"],
                }
                for evidence in advisory["evidence"]
            ],
        }
    )
    conn.execute(
        """
        INSERT INTO eligibility_advisory (
            advisory_id, batch_id, doc_id, revision_id, source_unit_id,
            advisory_key, kind, condition_text, message, severity,
            scope_basis, major_names, audience_field, audience_values,
            content_sha256
        ) VALUES (
            %s::uuid, %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s
        )
        ON CONFLICT (batch_id, source_unit_id, advisory_key) DO NOTHING
        """,
        (
            str(advisory_id),
            batch_id,
            doc_id,
            revision_id,
            unit.unit_id,
            advisory_key,
            advisory["kind"],
            advisory["condition_text"],
            advisory["message"],
            advisory["severity"],
            advisory["scope_basis"],
            list(advisory["major_names"]),
            advisory.get("audience_field") or None,
            list(advisory.get("audience_values") or ()),
            content_sha256,
        ),
    )
    for ordinal, evidence in enumerate(advisory["evidence"]):
        conn.execute(
            """
            INSERT INTO eligibility_advisory_evidence (
                batch_id, advisory_id, ordinal, source_unit_id, quote,
                start_offset, end_offset, quote_sha256,
                source_unit_sha256, evidence_role
            ) VALUES (
                %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (batch_id, advisory_id, ordinal) DO NOTHING
            """,
            (
                batch_id,
                str(advisory_id),
                ordinal,
                evidence["source_unit_id"],
                evidence["quote"],
                evidence["start_offset"],
                evidence["end_offset"],
                evidence["quote_sha256"],
                evidence["source_unit_sha256"],
                evidence["role"],
            ),
        )


def _persist_global_health_prerequisite(
    conn,
    *,
    batch_id: str,
    doc_id: str,
    revision_id: str,
    unit: RuleSourceUnit,
    prerequisite: dict[str, Any],
) -> None:
    prerequisite_key = str(prerequisite.get("prerequisite_key") or "")
    prerequisite_id = uuid5(
        NAMESPACE_URL,
        f"{batch_id}:{prerequisite_key}",
    )
    review_status = str(prerequisite.get("review_status") or "")
    reviewed = review_status in {
        "VERIFIED",
        "APPROVED_SCHOOL_SPECIFIC",
        "REJECTED",
    }
    scope_kind = str(
        prerequisite.get("scope_kind")
        or (
            "NATIONAL_BASELINE"
            if review_status == "VERIFIED"
            else "UNRESOLVED"
        )
    )
    review_rationale = str(
        prerequisite.get("review_rationale") or ""
    )
    reviewed_by = (
        "deterministic-policy-match"
        if review_status == "VERIFIED"
        else ""
    )
    conn.execute(
        """
        INSERT INTO global_health_prerequisite (
            prerequisite_id, batch_id, doc_id, revision_id,
            prerequisite_key, source_text, source_text_sha256,
            policy_identity_id, policy_revision_id, policy_clause_id,
            revision_sha256, clause_sha256,
            match_method, match_error_code, match_error_message,
            scope_kind, review_rationale,
            review_status, reviewed_by, reviewed_at
        ) VALUES (
            %s::uuid, %s::uuid, %s, %s::uuid,
            %s, %s, %s,
            %s, %s, %s,
            %s, %s,
            %s, %s, %s,
            %s, %s,
            %s, %s,
            CASE WHEN %s THEN clock_timestamp() ELSE NULL END
        )
        ON CONFLICT (batch_id, prerequisite_key) DO UPDATE SET
            source_text = EXCLUDED.source_text,
            source_text_sha256 = EXCLUDED.source_text_sha256,
            policy_identity_id = EXCLUDED.policy_identity_id,
            policy_revision_id = EXCLUDED.policy_revision_id,
            policy_clause_id = EXCLUDED.policy_clause_id,
            revision_sha256 = EXCLUDED.revision_sha256,
            clause_sha256 = EXCLUDED.clause_sha256,
            match_method = EXCLUDED.match_method,
            match_error_code = EXCLUDED.match_error_code,
            match_error_message = EXCLUDED.match_error_message,
            scope_kind = EXCLUDED.scope_kind,
            review_rationale = EXCLUDED.review_rationale,
            review_status = EXCLUDED.review_status,
            reviewed_by = EXCLUDED.reviewed_by,
            reviewed_at = EXCLUDED.reviewed_at
        """,
        (
            str(prerequisite_id),
            batch_id,
            doc_id,
            revision_id,
            prerequisite_key,
            str(prerequisite.get("source_text") or unit.text),
            str(
                prerequisite.get("source_text_sha256")
                or unit.text_sha256
            ),
            str(prerequisite.get("policy_identity_id") or "") or None,
            str(prerequisite.get("policy_revision_id") or "") or None,
            str(prerequisite.get("policy_clause_id") or "") or None,
            str(prerequisite.get("revision_sha256") or "") or None,
            str(prerequisite.get("clause_sha256") or "") or None,
            str(prerequisite.get("match_method") or "UNRESOLVED"),
            str(prerequisite.get("match_error_code") or ""),
            str(prerequisite.get("match_error_message") or ""),
            scope_kind,
            review_rationale,
            review_status,
            reviewed_by,
            reviewed,
        ),
    )
    conn.execute(
        """
        INSERT INTO global_health_prerequisite_source_unit (
            batch_id, prerequisite_id, unit_id
        ) VALUES (%s::uuid, %s::uuid, %s)
        ON CONFLICT DO NOTHING
        """,
        (batch_id, str(prerequisite_id), unit.unit_id),
    )
    for ordinal, evidence in enumerate(
        prerequisite.get("evidence") or ()
    ):
        if not isinstance(evidence, Mapping):
            continue
        conn.execute(
            """
            INSERT INTO global_health_prerequisite_evidence (
                batch_id, prerequisite_id, ordinal, source_unit_id,
                quote, start_offset, end_offset, quote_sha256,
                source_unit_sha256, evidence_role
            ) VALUES (
                %s::uuid, %s::uuid, %s, %s,
                %s, %s, %s, %s,
                %s, %s
            )
            ON CONFLICT (batch_id, prerequisite_id, ordinal) DO UPDATE SET
                source_unit_id = EXCLUDED.source_unit_id,
                quote = EXCLUDED.quote,
                start_offset = EXCLUDED.start_offset,
                end_offset = EXCLUDED.end_offset,
                quote_sha256 = EXCLUDED.quote_sha256,
                source_unit_sha256 = EXCLUDED.source_unit_sha256,
                evidence_role = EXCLUDED.evidence_role
            """,
            (
                batch_id,
                str(prerequisite_id),
                ordinal,
                str(evidence.get("source_unit_id") or unit.unit_id),
                str(evidence.get("quote") or unit.text),
                int(evidence.get("start_offset") or 0),
                int(
                    evidence.get("end_offset")
                    or len(unit.text)
                ),
                str(
                    evidence.get("quote_sha256")
                    or sha256_text(unit.text)
                ),
                str(
                    evidence.get("source_unit_sha256")
                    or unit.text_sha256
                ),
                str(evidence.get("role") or "SOURCE_UNIT"),
            ),
        )


def _remove_global_health_prerequisites_for_unit(
    conn,
    *,
    batch_id: str,
    unit_id: str,
) -> None:
    conn.execute(
        """
        DELETE FROM global_health_prerequisite_evidence
        WHERE batch_id = %s::uuid AND source_unit_id = %s
        """,
        (batch_id, unit_id),
    )
    conn.execute(
        """
        DELETE FROM global_health_prerequisite_source_unit
        WHERE batch_id = %s::uuid AND unit_id = %s
        """,
        (batch_id, unit_id),
    )
    conn.execute(
        """
        DELETE FROM global_health_prerequisite prerequisite
        WHERE prerequisite.batch_id = %s::uuid
          AND NOT EXISTS (
              SELECT 1
              FROM global_health_prerequisite_source_unit link
              WHERE link.batch_id = prerequisite.batch_id
                AND link.prerequisite_id =
                    prerequisite.prerequisite_id
          )
        """,
        (batch_id,),
    )


def persist_rule_source_coverage(
    dsn: str,
    *,
    batch_id: str,
    unit_set: RuleSourceUnitSet,
    cue_inventory: HardCueInventory,
) -> None:
    if not unit_set.units:
        raise ValueError("RULE_SOURCE_UNITS_EMPTY")
    doc_id = f"charter:{unit_set.revision_id}"
    hard_cue_kinds_by_unit: dict[str, list[str]] = {}
    for hit in cue_inventory.hits:
        kinds = hard_cue_kinds_by_unit.setdefault(hit.unit_id, [])
        if hit.cue_kind not in kinds:
            kinds.append(hit.cue_kind)

    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        batch = conn.execute(
            """
            SELECT source_snapshot_sha256
            FROM rule_extraction_batch
            WHERE batch_id = %s::uuid
            """,
            (batch_id,),
        ).fetchone()
        if batch is None:
            raise ValueError("RULE_EXTRACTION_BATCH_NOT_FOUND")
        candidates = conn.execute(
            """
            SELECT candidate_id::text, doc_id, source_text,
                   clause_classification
            FROM rule_extraction_candidate
            WHERE batch_id = %s::uuid AND doc_id = %s
            ORDER BY created_at, candidate_id
            """,
            (batch_id, doc_id),
        ).fetchall()
        plan = build_coverage_plan(
            unit_set,
            cue_inventory,
            [dict(candidate) for candidate in candidates],
        )

        for ordinal, covered in enumerate(plan.units):
            unit = covered.unit
            kinds = hard_cue_kinds_by_unit.get(unit.unit_id, [])
            conn.execute(
                """
                INSERT INTO rule_source_unit (
                    batch_id, doc_id, revision_id, unit_id,
                    clause_group_id, ordinal, source_section,
                    start_offset, end_offset, text_content, text_sha256,
                    unit_type, unit_role, hard_cue, hard_cue_kinds,
                    unitization_version, hard_cue_inventory_version,
                    structure_block_id, parse_structure_sha256,
                    quality_policy_version
                ) VALUES (
                    %s::uuid, %s, %s::uuid, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                ON CONFLICT (batch_id, unit_id) DO NOTHING
                """,
                (
                    batch_id,
                    doc_id,
                    unit_set.revision_id,
                    unit.unit_id,
                    unit.clause_group_id,
                    ordinal,
                    unit.source_section,
                    unit.start,
                    unit.end,
                    unit.text,
                    unit.text_sha256,
                    unit.unit_type,
                    unit.unit_role,
                    bool(kinds),
                    kinds,
                    unit_set.unitization_version,
                    cue_inventory.version,
                    unit.structure_block_id,
                    unit_set.parse_structure_sha256 or None,
                    unit_set.quality_policy_version,
                ),
            )
            if covered.disposition:
                conn.execute(
                    """
                    INSERT INTO rule_source_unit_disposition (
                        batch_id, unit_id, disposition,
                        disposition_source, rationale, decided_by
                    ) VALUES (%s::uuid, %s, %s, %s, %s, %s)
                    ON CONFLICT (batch_id, unit_id) DO NOTHING
                    """,
                    (
                        batch_id,
                        unit.unit_id,
                        covered.disposition,
                        DERIVED_DISPOSITION_SOURCE,
                        "",
                        "rule-extraction-worker",
                    ),
                )
            for candidate_id in covered.candidate_ids:
                conn.execute(
                    """
                    INSERT INTO rule_source_unit_candidate (
                        batch_id, unit_id, candidate_id
                    ) VALUES (%s::uuid, %s, %s::uuid)
                    ON CONFLICT DO NOTHING
                    """,
                    (batch_id, unit.unit_id, candidate_id),
                )

        disposition_counts = Counter(
            item.disposition for item in plan.units if item.disposition
        )
        conn.execute(
            """
            INSERT INTO rule_extraction_coverage (
                batch_id, doc_id, revision_id,
                extraction_contract_version, unitization_version,
                hard_cue_inventory_version, source_snapshot_sha256,
                unit_snapshot_sha256, ledger_sha256,
                total_units, hard_cue_units, disposed_units,
                unresolved_units, unresolved_zero_candidate_units,
                rule_units, advisory_units, not_relevant_units,
                out_of_v1_scope_units, unsupported_units,
                no_rule_explained_units,
                candidate_count
            ) VALUES (
                %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (batch_id, doc_id) DO NOTHING
            """,
            (
                batch_id,
                doc_id,
                unit_set.revision_id,
                SOURCE_UNIT_CONTRACT_VERSION,
                unit_set.unitization_version,
                cue_inventory.version,
                batch["source_snapshot_sha256"],
                plan.unit_snapshot_sha256,
                plan.ledger_sha256,
                plan.summary.total_units,
                plan.summary.hard_cue_units,
                plan.summary.disposed_units,
                plan.summary.unresolved_units,
                plan.summary.unresolved_zero_candidate_units,
                disposition_counts["RULE"],
                disposition_counts["ADVISORY"],
                disposition_counts["NOT_RELEVANT"],
                disposition_counts["OUT_OF_V1_SCOPE"],
                disposition_counts["UNSUPPORTED"],
                disposition_counts["NO_RULE_EXPLAINED"],
                len(candidates),
            ),
        )
        conn.execute(
            """
            UPDATE rule_extraction_batch
            SET extraction_contract_version = %s
            WHERE batch_id = %s::uuid
              AND extraction_contract_version = 'LEGACY_CHUNK_V1'
            """,
            (SOURCE_UNIT_CONTRACT_VERSION, batch_id),
        )
        conn.commit()


def _insert_rule_template(
    conn,
    template: dict[str, Any],
    *,
    created_by: str,
) -> None:
    conn.execute(
        """
        INSERT INTO rule_template (
            template_id, university_id, application_year,
            source_revision_id, source_chunk_id, source_sha256,
            rule_key, rule_type, expression,
            required_profile_fields, reason_code, major_selectors,
            special_plan_names, v1_scope_exclusions,
            academic_unit_names,
            source_scope_basis, source_major_names,
            excluded_major_selectors, all_majors_explicit,
            source_scope_evidence, applicability_mode,
            applicable_provinces, excluded_provinces, created_by
        ) VALUES (
            %s, %s, %s, %s::uuid, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (template_id) DO NOTHING
        """,
        (
            template["template_id"],
            template["university_id"],
            template["application_year"],
            template["source_revision_id"] or None,
            template["source_chunk_id"],
            template["source_sha256"],
            template["rule_key"],
            template["rule_type"],
            Jsonb(template["expression"]),
            Jsonb(template["required_profile_fields"]),
            template["reason_code"],
            template["major_names"],
            template.get("special_plan_names") or [],
            Jsonb(template.get("v1_scope_exclusions") or []),
            template.get("academic_unit_names") or [],
            template.get(
                "source_scope_basis",
                template.get("scope_basis", ""),
            ),
            template.get("source_major_names")
            or template.get("major_names")
            or [],
            template.get("excluded_major_selectors") or [],
            bool(template.get("all_majors_explicit")),
            Jsonb(template.get("source_scope_evidence") or []),
            template.get(
                "applicability_mode",
                "ALL_PLAN_PROVINCES",
            ),
            template.get("applicable_provinces") or [],
            template.get("excluded_provinces") or [],
            created_by,
        ),
    )


def _require_persisted_templates(
    conn,
    candidates: Sequence[Mapping[str, Any]],
    *,
    error_code: str = "RULE_TEMPLATE_MISSING",
) -> None:
    referenced = {
        str(candidate.get("rule_template_id") or "")
        for candidate in candidates
        if candidate.get("rule_template_id")
    }
    if not referenced:
        return
    persisted = {
        str(row["template_id"])
        for row in conn.execute(
            """
            SELECT template_id
            FROM rule_template
            WHERE template_id = ANY(%s::text[])
            """,
            (sorted(referenced),),
        ).fetchall()
    }
    missing = referenced - persisted
    if missing:
        raise ValueError(
            error_code + ":" + ",".join(sorted(missing))
        )


def persist_source_unit_extraction(
    dsn: str,
    *,
    batch_id: str,
    result: Any,
    finalize: Callable[[Any], None] | None = None,
    created_by: str = "rule-extraction-worker",
) -> None:
    if not result.unit_outcomes:
        raise ValueError("RULE_SOURCE_UNIT_OUTCOMES_EMPTY")
    outcomes_by_unit = {
        outcome.unit_id: outcome
        for outcome in result.unit_outcomes
    }
    if len(outcomes_by_unit) != len(result.source_units.units):
        raise ValueError("RULE_SOURCE_UNIT_OUTCOME_COUNT_MISMATCH")
    hard_cue_kinds_by_unit: dict[str, list[str]] = {}
    for hit in result.hard_cue_inventory.hits:
        kinds = hard_cue_kinds_by_unit.setdefault(hit.unit_id, [])
        if hit.cue_kind not in kinds:
            kinds.append(hit.cue_kind)
    candidates_by_unit: dict[str, list[dict[str, Any]]] = {}
    for candidate in result.candidates:
        unit_id = str(candidate.get("source_unit_id") or "")
        if unit_id:
            candidates_by_unit.setdefault(unit_id, []).append(
                dict(candidate)
            )

    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        batch = conn.execute(
            """
            SELECT source_snapshot_sha256,
                   COALESCE(rollout_policy_version, '')
                       AS rollout_policy_version
            FROM rule_extraction_batch
            WHERE batch_id = %s::uuid
            """,
            (batch_id,),
        ).fetchone()
        if batch is None:
            raise ValueError("RULE_EXTRACTION_BATCH_NOT_FOUND")
        doc_id = f"charter:{result.source_units.revision_id}"
        for template in getattr(result, "rule_templates", ()):
            _insert_rule_template(
                conn,
                dict(template),
                created_by=created_by,
            )
        _require_persisted_templates(conn, result.candidates)

        # 先写完整单元集，再写候选与证据，保证跨单元证据的复合外键可解析。
        for ordinal, unit in enumerate(result.source_units.units):
            kinds = hard_cue_kinds_by_unit.get(unit.unit_id, [])
            conn.execute(
                """
                INSERT INTO rule_source_unit (
                    batch_id, doc_id, revision_id, unit_id,
                    clause_group_id, ordinal, source_section,
                    start_offset, end_offset, text_content, text_sha256,
                    unit_type, unit_role, hard_cue, hard_cue_kinds,
                    unitization_version, hard_cue_inventory_version,
                    structure_block_id, parse_structure_sha256,
                    quality_policy_version
                ) VALUES (
                    %s::uuid, %s, %s::uuid, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                ON CONFLICT (batch_id, unit_id) DO NOTHING
                """,
                (
                    batch_id,
                    doc_id,
                    result.source_units.revision_id,
                    unit.unit_id,
                    unit.clause_group_id,
                    ordinal,
                    unit.source_section,
                    unit.start,
                    unit.end,
                    unit.text,
                    unit.text_sha256,
                    unit.unit_type,
                    unit.unit_role,
                    bool(kinds),
                    kinds,
                    result.source_units.unitization_version,
                    result.hard_cue_inventory.version,
                    unit.structure_block_id,
                    result.source_units.parse_structure_sha256 or None,
                    result.source_units.quality_policy_version,
                ),
            )

        known_unit_ids = {
            unit.unit_id for unit in result.source_units.units
        }
        prefilter_observations = [
            dict(item)
            for item in getattr(
                result,
                "prefilter_observations",
                (),
            )
            if isinstance(item, Mapping)
        ]
        for observation in prefilter_observations:
            unit_id = str(observation.get("unit_id") or "")
            if unit_id not in known_unit_ids:
                raise ValueError(
                    "RULE_PREFILTER_OBSERVATION_UNIT_UNKNOWN:"
                    + unit_id
                )
            prefilter_attestation_id = str(
                observation.get("prefilter_attestation_id") or ""
            ).strip() or None
            conn.execute(
                """
                INSERT INTO rule_extraction_prefilter_observation (
                    batch_id, unit_id, prefilter_policy_version,
                    prefilter_mode, prefilter_version,
                    prefilter_attestation_id,
                    proposed_route, effective_route, confidence,
                    reason_code, safe_skip_eligible,
                    effective_reason,
                    clause_context_id,
                    clause_context_grouping_version,
                    clause_context_text_sha256,
                    observed_at
                ) VALUES (
                    %s::uuid, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (batch_id, unit_id) DO NOTHING
                """,
                (
                    batch_id,
                    unit_id,
                    str(
                        batch.get("rollout_policy_version")
                        or ""
                    ),
                    str(
                        observation.get("prefilter_mode")
                        or "DISABLED"
                    ),
                    str(
                        observation.get("prefilter_version")
                        or ""
                    ),
                    prefilter_attestation_id,
                    str(
                        observation.get("proposed_route")
                        or ""
                    ),
                    str(
                        observation.get("effective_route")
                        or "EXTRACT"
                    ),
                    observation.get("confidence"),
                    str(observation.get("reason_code") or ""),
                    bool(
                        observation.get("safe_skip_eligible")
                    ),
                    str(
                        observation.get("effective_reason")
                        or ""
                    ),
                    str(
                        observation.get("clause_context_id")
                        or ""
                    ),
                    str(
                        observation.get(
                            "clause_context_grouping_version"
                        )
                        or ""
                    ),
                    (
                        str(
                            observation.get(
                                "clause_context_text_sha256"
                            )
                            or ""
                        ).strip()
                        or None
                    ),
                    (
                        observation.get("observed_at")
                        or datetime.now(timezone.utc)
                    ),
                ),
            )

        candidate_ids_by_unit: dict[str, list[str]] = {}
        candidate_ids_by_ref: dict[str, str] = {}
        candidate_priority_by_ref: dict[str, int] = {}
        candidate_count = 0
        for unit in result.source_units.units:
            outcome = outcomes_by_unit[unit.unit_id]
            _write_disposition_revision(
                conn,
                batch_id=batch_id,
                unit_id=unit.unit_id,
                outcome=outcome,
                disposition_source=(
                    getattr(outcome, "disposition_source", "")
                    or MODEL_DISPOSITION_SOURCE
                ),
                decided_by="rule-extraction-worker",
                extraction_version=result.extraction_version,
            )
            for prerequisite in getattr(
                outcome,
                "global_health_prerequisites",
                (),
            ):
                _persist_global_health_prerequisite(
                    conn,
                    batch_id=batch_id,
                    doc_id=doc_id,
                    revision_id=result.source_units.revision_id,
                    unit=unit,
                    prerequisite=dict(prerequisite),
                )
            if outcome.advisories:
                for advisory in outcome.advisories:
                    _persist_eligibility_advisory(
                        conn,
                        batch_id=batch_id,
                        doc_id=doc_id,
                        revision_id=result.source_units.revision_id,
                        unit=unit,
                        advisory=dict(advisory),
                    )
            unit_candidates = candidates_by_unit.get(unit.unit_id, [])
            if not unit_candidates and outcome.disposition == "UNSUPPORTED":
                unit_candidates = [
                    _exception_candidate(
                        unit=unit,
                        revision_id=result.source_units.revision_id,
                        outcome=outcome,
                    )
                ]
            candidate_ids: list[str] = []
            for candidate in unit_candidates:
                candidate_id = _insert_candidate(
                    conn,
                    batch_id=batch_id,
                    candidate=candidate,
                )
                candidate_ref = str(
                    candidate.get("semantic_candidate_ref") or ""
                )
                if candidate_ref:
                    candidate_ids_by_ref[candidate_ref] = candidate_id
                    candidate_priority_by_ref[candidate_ref] = int(
                        candidate.get("source_priority", 1)
                    )
                candidate["candidate_id"] = candidate_id
                _insert_scope_compilation(
                    conn,
                    batch_id=batch_id,
                    candidate_id=candidate_id,
                    candidate=candidate,
                )
                candidate_ids.append(candidate_id)
                _persist_rule_evidence(
                    conn,
                    batch_id=batch_id,
                    candidate_id=candidate_id,
                    candidate=candidate,
                    primary_unit_id=unit.unit_id,
                )
                candidate_count += 1
            candidate_ids_by_unit[unit.unit_id] = candidate_ids

        _persist_semantic_groups(
            conn,
            batch_id=batch_id,
            doc_id=doc_id,
            groups=getattr(result, "semantic_rules", ()),
            candidate_ids_by_ref=candidate_ids_by_ref,
            candidate_priority_by_ref=candidate_priority_by_ref,
        )

        plan = build_outcome_coverage_plan(
            result.source_units,
            result.hard_cue_inventory,
            {
                outcome.unit_id: outcome.disposition
                for outcome in result.unit_outcomes
            },
            candidate_ids_by_unit,
        )
        disposition_counts = Counter(
            outcome.disposition for outcome in result.unit_outcomes
        )
        conn.execute(
            """
            INSERT INTO rule_extraction_coverage (
                batch_id, doc_id, revision_id,
                extraction_contract_version, unitization_version,
                hard_cue_inventory_version, source_snapshot_sha256,
                unit_snapshot_sha256, ledger_sha256,
                total_units, hard_cue_units, disposed_units,
                unresolved_units, unresolved_zero_candidate_units,
                rule_units, advisory_units, not_relevant_units,
                out_of_v1_scope_units, unsupported_units,
                no_rule_explained_units,
                global_health_prerequisite_units,
                candidate_count
            ) VALUES (
                %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (batch_id, doc_id) DO NOTHING
            """,
            (
                batch_id,
                doc_id,
                result.source_units.revision_id,
                SOURCE_UNIT_CONTRACT_VERSION,
                result.source_units.unitization_version,
                result.hard_cue_inventory.version,
                result.source_snapshot_sha256,
                plan.unit_snapshot_sha256,
                plan.ledger_sha256,
                plan.summary.total_units,
                plan.summary.hard_cue_units,
                plan.summary.disposed_units,
                plan.summary.unresolved_units,
                plan.summary.unresolved_zero_candidate_units,
                disposition_counts["RULE"],
                disposition_counts["ADVISORY"],
                disposition_counts["NOT_RELEVANT"],
                disposition_counts["OUT_OF_V1_SCOPE"],
                disposition_counts["UNSUPPORTED"],
                disposition_counts["NO_RULE_EXPLAINED"],
                disposition_counts["GLOBAL_HEALTH_PREREQUISITE"],
                candidate_count,
            ),
        )
        conn.execute(
            """
            UPDATE rule_extraction_batch
            SET extraction_contract_version = %s
            WHERE batch_id = %s::uuid
            """,
            (SOURCE_UNIT_CONTRACT_VERSION, batch_id),
        )
        if finalize is not None:
            finalize(conn)
        conn.commit()


def persist_source_unit_reextraction(
    dsn: str,
    *,
    job: dict[str, Any],
    result: Any,
    requested_unit_ids: tuple[str, ...],
    success_payload: dict[str, Any],
    experience: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not result.succeeded:
        raise ValueError(
            getattr(result.failure, "code", "")
            or "REEXTRACTION_PIPELINE_FAILED"
        )
    requested = tuple(requested_unit_ids)
    if not requested or len(set(requested)) != len(requested):
        raise ValueError("REEXTRACTION_REQUESTED_UNITS_INVALID")
    requested_set = set(requested)
    outcome_by_unit = {
        outcome.unit_id: outcome
        for outcome in result.unit_outcomes
    }
    if set(outcome_by_unit) != requested_set:
        raise ValueError("REEXTRACTION_OUTCOME_UNIT_SET_MISMATCH")
    unit_by_id = {
        unit.unit_id: unit
        for unit in result.source_units.units
    }
    if any(unit_id not in unit_by_id for unit_id in requested):
        raise ValueError("REEXTRACTION_REQUESTED_UNIT_UNKNOWN")
    candidates_by_unit: dict[str, list[dict[str, Any]]] = {}
    for candidate in result.candidates:
        unit_id = str(candidate.get("source_unit_id") or "")
        if unit_id not in requested_set:
            raise ValueError("REEXTRACTION_CANDIDATE_UNIT_OUT_OF_SCOPE")
        candidates_by_unit.setdefault(unit_id, []).append(dict(candidate))

    doc_id = f"charter:{result.source_units.revision_id}"
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        job_row = conn.execute(
            """
            SELECT job.job_id::text, job.status,
                   job.source_snapshot_sha256, job.unit_snapshot_sha256,
                   job.reextraction_contract_version,
                   job.lease_owner, job.lease_epoch,
                   feedback.batch_id::text, feedback.doc_id,
                   feedback.feedback_kind, feedback.reviewed_by
            FROM rule_reextraction_job job
            JOIN rule_extraction_feedback feedback
              ON feedback.feedback_id = job.feedback_id
            WHERE job.job_id = %s::uuid
            FOR UPDATE OF job
            """,
            (job["job_id"],),
        ).fetchone()
        if (
            job_row is None
            or job_row["status"] != "RUNNING"
            or job_row["batch_id"] != str(job["batch_id"])
            or job_row["doc_id"] != doc_id
            or job_row["reextraction_contract_version"]
            != SOURCE_UNIT_REEXTRACT_CONTRACT_VERSION
        ):
            raise ValueError("REEXTRACTION_SOURCE_SNAPSHOT_MISMATCH")
        expected_owner = str(
            job.get("lease_owner") or job_row["lease_owner"]
        )
        expected_epoch = int(
            job.get("lease_epoch", job_row["lease_epoch"])
        )
        frozen_unit_ids = tuple(
            row["unit_id"]
            for row in conn.execute(
                """
                SELECT unit_id
                FROM rule_reextraction_job_unit
                WHERE job_id = %s::uuid
                ORDER BY original_ordinal
                """,
                (job["job_id"],),
            ).fetchall()
        )
        frozen_unit_set = set(frozen_unit_ids)
        if not requested_set.issubset(frozen_unit_set):
            raise ValueError("REEXTRACTION_JOB_UNIT_SET_MISMATCH")

        result_templates = tuple(
            dict(template)
            for template in getattr(result, "rule_templates", ())
        )
        for template in result_templates:
            _insert_rule_template(
                conn,
                template,
                created_by=job_row["reviewed_by"],
            )
        _require_persisted_templates(
            conn,
            result.candidates,
            error_code="REEXTRACTION_RULE_TEMPLATE_MISSING",
        )

        retired_members = conn.execute(
            """
            SELECT DISTINCT mapped.candidate_id::text,
                            member.semantic_rule_id,
                            semantic.representative_candidate_id::text
                                AS previous_representative_id
            FROM rule_source_unit_candidate mapped
            JOIN rule_extraction_semantic_member member
              ON member.batch_id = mapped.batch_id
             AND member.candidate_id = mapped.candidate_id
             AND member.active
            JOIN rule_extraction_semantic_rule semantic
              ON semantic.batch_id = member.batch_id
             AND semantic.semantic_rule_id = member.semantic_rule_id
             AND semantic.status = 'CURRENT'
            WHERE mapped.batch_id = %s::uuid
              AND mapped.active
              AND mapped.unit_id = ANY(%s::text[])
            """,
            (job["batch_id"], list(requested)),
        ).fetchall()
        retired_candidate_ids = sorted(
            {
                str(row["candidate_id"])
                for row in retired_members
            }
        )
        old_groups = {
            str(row["semantic_rule_id"])
            for row in retired_members
        }
        previous_representatives = {
            str(row["semantic_rule_id"]): str(
                row["previous_representative_id"] or ""
            )
            for row in retired_members
        }
        conn.execute(
            """
            UPDATE rule_source_unit_candidate
            SET active = FALSE,
                retired_job_id = %s::uuid,
                retired_at = clock_timestamp()
            WHERE batch_id = %s::uuid
              AND unit_id = ANY(%s::text[])
              AND active
            """,
            (job["job_id"], job["batch_id"], list(requested)),
        )
        if retired_candidate_ids:
            conn.execute(
                """
                UPDATE rule_extraction_semantic_member
                SET active = FALSE,
                    retired_job_id = %s::uuid,
                    retired_at = clock_timestamp()
                WHERE batch_id = %s::uuid
                  AND candidate_id = ANY(%s::uuid[])
                  AND active
                """,
                (
                    job["job_id"],
                    job["batch_id"],
                    retired_candidate_ids,
                ),
            )

        candidate_ids_by_ref: dict[str, str] = {}
        candidate_priority_by_ref: dict[str, int] = {}
        inserted_candidate_ids: list[str] = []
        for unit_id in requested:
            unit = unit_by_id[unit_id]
            outcome = outcome_by_unit[unit_id]
            _write_disposition_revision(
                conn,
                batch_id=job["batch_id"],
                unit_id=unit_id,
                outcome=outcome,
                disposition_source=(
                    getattr(outcome, "disposition_source", "")
                    or REEXTRACTION_DISPOSITION_SOURCE
                ),
                decided_by=job_row["reviewed_by"],
                extraction_version=result.extraction_version,
                job_id=job["job_id"],
            )
            _remove_global_health_prerequisites_for_unit(
                conn,
                batch_id=job["batch_id"],
                unit_id=unit_id,
            )
            for prerequisite in getattr(
                outcome,
                "global_health_prerequisites",
                (),
            ):
                _persist_global_health_prerequisite(
                    conn,
                    batch_id=job["batch_id"],
                    doc_id=doc_id,
                    revision_id=result.source_units.revision_id,
                    unit=unit,
                    prerequisite=dict(prerequisite),
                )
            if outcome.advisories:
                for advisory in outcome.advisories:
                    _persist_eligibility_advisory(
                        conn,
                        batch_id=job["batch_id"],
                        doc_id=doc_id,
                        revision_id=result.source_units.revision_id,
                        unit=unit,
                        advisory=dict(advisory),
                    )
            unit_candidates = candidates_by_unit.get(unit_id, [])
            if not unit_candidates and outcome.disposition == "UNSUPPORTED":
                unit_candidates = [
                    _exception_candidate(
                        unit=unit,
                        revision_id=result.source_units.revision_id,
                        outcome=outcome,
                    )
                ]
            for candidate in unit_candidates:
                candidate_id = _insert_candidate(
                    conn,
                    batch_id=job["batch_id"],
                    candidate=candidate,
                )
                candidate_ref = str(
                    candidate.get("semantic_candidate_ref") or ""
                )
                if candidate_ref:
                    candidate_ids_by_ref[candidate_ref] = candidate_id
                    candidate_priority_by_ref[candidate_ref] = int(
                        candidate.get("source_priority", 1)
                    )
                candidate["candidate_id"] = candidate_id
                _insert_scope_compilation(
                    conn,
                    batch_id=job["batch_id"],
                    candidate_id=candidate_id,
                    candidate=candidate,
                )
                _persist_rule_evidence(
                    conn,
                    batch_id=job["batch_id"],
                    candidate_id=candidate_id,
                    candidate=candidate,
                    primary_unit_id=unit_id,
                )
                inserted_candidate_ids.append(candidate_id)

        persisted_semantic_groups = _persist_semantic_groups(
            conn,
            batch_id=job["batch_id"],
            doc_id=doc_id,
            groups=getattr(result, "semantic_rules", ()),
            candidate_ids_by_ref=candidate_ids_by_ref,
            candidate_priority_by_ref=candidate_priority_by_ref,
            retired_job_id=job["job_id"],
        )
        _reconcile_semantic_groups(
            conn,
            batch_id=job["batch_id"],
            semantic_rule_ids=(
                old_groups | persisted_semantic_groups
            ),
            preferred_candidates=previous_representatives,
            retired_job_id=job["job_id"],
        )

        current_dispositions = {
            str(row["unit_id"]): str(row["disposition"])
            for row in conn.execute(
                """
                SELECT unit_id, disposition
                FROM rule_source_unit_disposition
                WHERE batch_id = %s::uuid
                """,
                (job["batch_id"],),
            ).fetchall()
        }
        current_candidate_ids: dict[str, list[str]] = {}
        candidate_count = 0
        for row in conn.execute(
            """
            SELECT mapped.unit_id, mapped.candidate_id::text
            FROM rule_source_unit_candidate mapped
            LEFT JOIN rule_extraction_semantic_member member
              ON member.batch_id = mapped.batch_id
             AND member.candidate_id = mapped.candidate_id
             AND member.active
            LEFT JOIN rule_extraction_semantic_rule semantic
              ON semantic.batch_id = member.batch_id
             AND semantic.semantic_rule_id = member.semantic_rule_id
             AND semantic.status = 'CURRENT'
            WHERE mapped.batch_id = %s::uuid
              AND mapped.active
              AND (
                  member.candidate_id IS NULL
                  OR semantic.representative_candidate_id =
                     mapped.candidate_id
              )
            ORDER BY mapped.unit_id, mapped.candidate_id
            """,
            (job["batch_id"],),
        ).fetchall():
            unit_id = str(row["unit_id"])
            current_candidate_ids.setdefault(unit_id, []).append(
                str(row["candidate_id"])
            )
            candidate_count += 1

        plan = build_outcome_coverage_plan(
            result.source_units,
            result.hard_cue_inventory,
            current_dispositions,
            current_candidate_ids,
        )
        if plan.unit_snapshot_sha256 != job_row["unit_snapshot_sha256"]:
            raise ValueError("REEXTRACTION_UNIT_SNAPSHOT_MISMATCH")
        disposition_counts = Counter(current_dispositions.values())
        conn.execute(
            """
            UPDATE rule_extraction_coverage
            SET extraction_contract_version = %s,
                unitization_version = %s,
                hard_cue_inventory_version = %s,
                source_snapshot_sha256 = %s,
                unit_snapshot_sha256 = %s,
                ledger_sha256 = %s,
                total_units = %s,
                hard_cue_units = %s,
                disposed_units = %s,
                unresolved_units = %s,
                unresolved_zero_candidate_units = %s,
                rule_units = %s,
                advisory_units = %s,
                not_relevant_units = %s,
                out_of_v1_scope_units = %s,
                unsupported_units = %s,
                no_rule_explained_units = %s,
                global_health_prerequisite_units = %s,
                candidate_count = %s
            WHERE batch_id = %s::uuid AND doc_id = %s
            """,
            (
                SOURCE_UNIT_CONTRACT_VERSION,
                result.source_units.unitization_version,
                result.hard_cue_inventory.version,
                result.source_snapshot_sha256,
                plan.unit_snapshot_sha256,
                plan.ledger_sha256,
                plan.summary.total_units,
                plan.summary.hard_cue_units,
                plan.summary.disposed_units,
                plan.summary.unresolved_units,
                plan.summary.unresolved_zero_candidate_units,
                disposition_counts["RULE"],
                disposition_counts["ADVISORY"],
                disposition_counts["NOT_RELEVANT"],
                disposition_counts["OUT_OF_V1_SCOPE"],
                disposition_counts["UNSUPPORTED"],
                disposition_counts["NO_RULE_EXPLAINED"],
                disposition_counts["GLOBAL_HEALTH_PREREQUISITE"],
                candidate_count,
                job["batch_id"],
                doc_id,
            ),
        )

        result_json = {
            **success_payload,
            "candidate_ids": inserted_candidate_ids,
            "rule_template_ids": sorted(
                str(template["template_id"])
                for template in result_templates
            ),
            "requested_unit_ids": list(frozen_unit_ids),
            "updated_unit_ids": list(requested),
            "reextraction_contract_version": (
                SOURCE_UNIT_REEXTRACT_CONTRACT_VERSION
            ),
            "ledger_sha256": plan.ledger_sha256,
        }
        if experience is not None:
            skill_version_id = experience.get("skill_version_id") or None
            skill_content = str(experience.get("skill_content") or "")
            if skill_version_id:
                conn.execute(
                    """
                    INSERT INTO rule_extraction_skill_version (
                        skill_version_id, parent_skill_version_id, status,
                        content, content_sha256, created_by
                    ) VALUES (%s, %s, 'DRAFT', %s, %s, %s)
                    ON CONFLICT (skill_version_id) DO NOTHING
                    """,
                    (
                        skill_version_id,
                        job["skill_version_id"],
                        skill_content,
                        sha256_text(skill_content),
                        experience["created_by"],
                    ),
                )
                result_json["skill_draft_version_id"] = skill_version_id
            conn.execute(
                """
                INSERT INTO rule_extraction_experience (
                    feedback_id, skill_draft_version_id,
                    source_skill_version_id, principle_text,
                    outcome_json, created_by
                ) VALUES (
                    %s::uuid, %s, %s, %s, %s, %s
                )
                ON CONFLICT (feedback_id) DO NOTHING
                """,
                (
                    job["feedback_id"],
                    skill_version_id,
                    job["skill_version_id"],
                    experience["principle_text"],
                    Jsonb(success_payload),
                    experience["created_by"],
                ),
            )
        completed = conn.execute(
            """
            UPDATE rule_reextraction_job
            SET status = 'SUCCEEDED',
                result_json = %s,
                error_message = '',
                completed_at = clock_timestamp(),
                lease_owner = '',
                lease_expires_at = NULL,
                heartbeat_at = NULL
            WHERE job_id = %s::uuid
              AND status = 'RUNNING'
              AND lease_owner = %s
              AND lease_epoch = %s
            RETURNING job_id::text
            """,
            (
                Jsonb(result_json),
                job["job_id"],
                expected_owner,
                expected_epoch,
            ),
        ).fetchone()
        if completed is None:
            conn.rollback()
            raise ValueError("LEASE_LOST")
        conn.execute(
            """
            INSERT INTO rule_extraction_document_review (
                batch_id, doc_id, status
            ) VALUES (%s::uuid, %s, 'IN_REVIEW')
            ON CONFLICT (batch_id, doc_id) DO UPDATE SET
                status = 'IN_REVIEW',
                completed_by = NULL,
                completed_at = NULL,
                updated_at = clock_timestamp()
            """,
            (job["batch_id"], doc_id),
        )
        conn.execute(
            """
            UPDATE rule_review_plan
            SET status = 'STALE',
                revision = revision + 1,
                updated_at = clock_timestamp()
            WHERE batch_id = %s::uuid AND status <> 'STALE'
            """,
            (job["batch_id"],),
        )
        conn.execute(
            """
            UPDATE charter_rule_set
            SET status = 'STALE',
                updated_at = clock_timestamp()
            WHERE batch_id = %s::uuid
              AND doc_id = %s
              AND status <> 'STALE'
            """,
            (job["batch_id"], doc_id),
        )
        conn.commit()
    return result_json


def _exception_candidate(unit, revision_id: str, outcome) -> dict[str, Any]:
    return {
        "doc_id": f"charter:{revision_id}",
        "source_unit_id": unit.unit_id,
        "source_section": unit.source_section,
        "source_text": unit.text,
        "source_sha256": unit.text_sha256,
        "clause_classification": "UNSUPPORTED",
        "normalized_rule": None,
        "compile_status": "NEEDS_REVIEW",
        "compile_reason": (
            f"{outcome.failure_code or 'RULE_MODEL_UNSUPPORTED'}: "
            f"{outcome.failure_message or outcome.review_note}"
        )[:2000],
        "requires_manual_review": True,
        "rule_template_id": None,
        "rule_binding_id": None,
        "mapping_summary": {},
        "audit_finding_index": None,
    }


def _persist_rule_evidence(
    conn,
    *,
    batch_id: str,
    candidate_id: str,
    candidate: dict[str, Any],
    primary_unit_id: str,
) -> None:
    normalized_rule = candidate.get("normalized_rule")
    raw_evidence = (
        normalized_rule.get("evidence")
        if isinstance(normalized_rule, dict)
        else None
    )
    evidence_items = raw_evidence if isinstance(raw_evidence, list) else []
    linked_unit_ids = [primary_unit_id]
    for evidence in evidence_items:
        if not isinstance(evidence, dict):
            continue
        source_unit_id = str(evidence.get("source_unit_id") or "")
        if not source_unit_id:
            continue
        if source_unit_id not in linked_unit_ids:
            linked_unit_ids.append(source_unit_id)
    for unit_id in linked_unit_ids:
        _insert_current_mapping(
            conn,
            batch_id=batch_id,
            unit_id=unit_id,
            candidate_id=candidate_id,
        )
    for ordinal, evidence in enumerate(evidence_items):
        if not isinstance(evidence, dict):
            continue
        identity = (
            f"{batch_id}:{candidate_id}:{ordinal}:"
            f"{evidence.get('source_unit_id', '')}:"
            f"{evidence.get('start_offset', '')}:"
            f"{evidence.get('end_offset', '')}:"
            f"{evidence.get('role', '')}"
        )
        evidence_id = f"ev_{uuid5(NAMESPACE_URL, identity).hex}"
        conn.execute(
            """
            INSERT INTO rule_evidence (
                batch_id, candidate_id, evidence_id, source_unit_id,
                quote, start_offset, end_offset, quote_sha256,
                source_unit_sha256, evidence_role, ordinal
            ) VALUES (
                %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (batch_id, candidate_id, ordinal) DO NOTHING
            """,
            (
                batch_id,
                candidate_id,
                evidence_id,
                evidence["source_unit_id"],
                evidence["quote"],
                evidence["start_offset"],
                evidence["end_offset"],
                evidence["quote_sha256"],
                evidence["source_unit_sha256"],
                evidence["role"],
                ordinal,
            ),
        )


def _insert_candidate(conn, *, batch_id: str, candidate: dict[str, Any]) -> str:
    return str(
        conn.execute(
            """
            INSERT INTO rule_extraction_candidate (
                batch_id, doc_id, chunk_id, source_section,
                source_text, source_sha256, clause_classification,
                normalized_rule, compile_status, compile_reason,
                requires_manual_review, rule_template_id,
                rule_binding_id, mapping_summary, audit_finding_index
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
            RETURNING candidate_id::text
            """,
            (
                batch_id,
                candidate.get("doc_id"),
                candidate.get("chunk_id"),
                candidate.get("source_section") or "",
                candidate["source_text"],
                candidate["source_sha256"],
                candidate["clause_classification"],
                (
                    Jsonb(candidate["normalized_rule"])
                    if candidate.get("normalized_rule") is not None
                    else None
                ),
                candidate["compile_status"],
                candidate.get("compile_reason") or "",
                bool(candidate.get("requires_manual_review")),
                candidate.get("rule_template_id"),
                candidate.get("rule_binding_id"),
                Jsonb(candidate.get("mapping_summary") or {}),
                candidate.get("audit_finding_index"),
            ),
        ).fetchone()["candidate_id"]
    )


def _insert_scope_compilation(
    conn,
    *,
    batch_id: str,
    candidate_id: str,
    candidate: dict[str, Any],
) -> None:
    compilation = candidate.get("scope_compilation")
    if not isinstance(compilation, dict):
        return
    conn.execute(
        """
        INSERT INTO rule_major_scope_compilation (
            batch_id, candidate_id, scope_basis, source_major_names,
            compiled_scope_status, compiled_offers, matches,
            missing_major_names, ambiguous_major_names, diagnostics,
            adapter_version, adapter_sha256, plan_snapshot_sha256,
            dependency_sha256
        ) VALUES (
            %s::uuid, %s::uuid, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (candidate_id) DO NOTHING
        """,
        (
            batch_id,
            candidate_id,
            compilation.get("scope_basis") or "UNKNOWN",
            compilation.get("source_major_names") or [],
            compilation.get("status") or "INVALID",
            Jsonb(compilation.get("offers") or []),
            Jsonb(compilation.get("matches") or []),
            compilation.get("missing_major_names") or [],
            compilation.get("ambiguous_major_names") or [],
            Jsonb(compilation.get("diagnostics") or []),
            compilation.get("adapter_version") or "",
            compilation.get("adapter_sha256") or "",
            compilation.get("plan_snapshot_sha256") or "",
            compilation.get("dependency_sha256") or "",
        ),
    )


def _persist_semantic_groups(
    conn,
    *,
    batch_id: str,
    doc_id: str,
    groups,
    candidate_ids_by_ref: dict[str, str],
    candidate_priority_by_ref: dict[str, int],
    retired_job_id: str | None = None,
) -> set[str]:
    persisted_semantic_rule_ids: set[str] = set()
    for group in groups:
        member_refs = [
            str(ref)
            for ref in group.get("merged_candidate_refs") or []
            if ref in candidate_ids_by_ref
        ]
        member_ids = [
            candidate_ids_by_ref[ref] for ref in member_refs
        ]
        representative_id = candidate_ids_by_ref.get(
            str(group.get("representative_candidate_ref") or "")
        )
        template_id = str(
            group.get("representative_rule_template_id") or ""
        )
        semantic_identity_version = str(
            group.get("semantic_identity_version")
            or "semantic-rules-v1"
        )
        if (
            not representative_id
            or len(member_ids) != int(group["merged_candidate_count"])
        ):
            raise ValueError("RULE_SEMANTIC_GROUP_INCOMPLETE")
        existing = conn.execute(
            """
            SELECT semantic_rule_id
            FROM rule_extraction_semantic_rule
            WHERE batch_id = %s::uuid
              AND doc_id = %s
              AND semantic_identity_sha256 = %s
            FOR UPDATE
            """,
            (
                batch_id,
                doc_id,
                group["semantic_identity_sha256"],
            ),
        ).fetchone()
        persisted_semantic_rule_id = str(group["semantic_rule_id"])
        if existing:
            persisted_semantic_rule_id = str(existing["semantic_rule_id"])
            conn.execute(
                """
                UPDATE rule_extraction_semantic_rule
                SET canonical_expression = %s,
                    canonical_major_scope = %s,
                    semantic_identity_version = %s,
                    evidence_group = %s,
                    evidence_group_sha256 = %s,
                    university_id = %s,
                    application_year = %s,
                    rule_type = %s,
                    representative_candidate_id = %s::uuid,
                    representative_rule_template_id = %s,
                    source_priority = %s,
                    merged_candidate_count = %s,
                    merged_evidence_count = %s,
                    status = 'CURRENT',
                    retired_job_id = NULL,
                    retired_at = NULL
                WHERE batch_id = %s::uuid
                  AND semantic_rule_id = %s
                """,
                (
                    Jsonb(group["canonical_expression"]),
                    Jsonb(group["canonical_major_scope"]),
                    semantic_identity_version,
                    group["evidence_group"],
                    group["evidence_group_sha256"],
                    int(group["university_id"]),
                    int(group["application_year"]),
                    group["rule_type"],
                    representative_id,
                    template_id,
                    int(group["source_priority"]),
                    int(group["merged_candidate_count"]),
                    int(group["merged_evidence_count"]),
                    batch_id,
                    persisted_semantic_rule_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO rule_extraction_semantic_rule (
                    batch_id, semantic_rule_id, doc_id,
                    semantic_identity_sha256, semantic_identity_version,
                    canonical_expression,
                    canonical_major_scope, evidence_group,
                    evidence_group_sha256, university_id, application_year,
                    rule_type, representative_candidate_id,
                    representative_rule_template_id, source_priority,
                    merged_candidate_count, merged_evidence_count
                ) VALUES (
                    %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s::uuid, %s, %s, %s, %s
                )
                """,
                (
                    batch_id,
                    persisted_semantic_rule_id,
                    doc_id,
                    group["semantic_identity_sha256"],
                    semantic_identity_version,
                    Jsonb(group["canonical_expression"]),
                    Jsonb(group["canonical_major_scope"]),
                    group["evidence_group"],
                    group["evidence_group_sha256"],
                    int(group["university_id"]),
                    int(group["application_year"]),
                    group["rule_type"],
                    representative_id,
                    template_id,
                    int(group["source_priority"]),
                    int(group["merged_candidate_count"]),
                    int(group["merged_evidence_count"]),
                ),
            )
        ordinal_offset = 0
        if existing and retired_job_id:
            existing_ordinals = conn.execute(
                """
                SELECT COALESCE(MAX(ordinal) + 1, 0)::int
                    AS next_ordinal
                FROM rule_extraction_semantic_member
                WHERE batch_id = %s::uuid
                  AND semantic_rule_id = %s
                  AND active
                """,
                (batch_id, persisted_semantic_rule_id),
            ).fetchone()
            ordinal_offset = int(
                existing_ordinals["next_ordinal"] or 0
            )
        for ordinal, (member_ref, candidate_id) in enumerate(
            zip(member_refs, member_ids)
        ):
            candidate_priority = candidate_priority_by_ref.get(
                member_ref,
                1,
            )
            conn.execute(
                """
                INSERT INTO rule_extraction_semantic_member (
                    batch_id, semantic_rule_id, candidate_id,
                    source_priority, ordinal, active
                ) VALUES (%s::uuid, %s, %s::uuid, %s, %s, TRUE)
                ON CONFLICT (batch_id, candidate_id) DO UPDATE SET
                    semantic_rule_id = EXCLUDED.semantic_rule_id,
                    source_priority = EXCLUDED.source_priority,
                    ordinal = EXCLUDED.ordinal,
                    active = TRUE,
                    retired_job_id = NULL,
                    retired_at = NULL
                """,
                (
                    batch_id,
                    persisted_semantic_rule_id,
                    candidate_id,
                    candidate_priority,
                    ordinal + ordinal_offset,
                ),
            )
        persisted_semantic_rule_ids.add(
            persisted_semantic_rule_id
        )
    return persisted_semantic_rule_ids


def _reconcile_semantic_groups(
    conn,
    *,
    batch_id: str,
    semantic_rule_ids: set[str],
    preferred_candidates: Mapping[str, str] | None = None,
    retired_job_id: str,
) -> None:
    for semantic_rule_id in sorted(semantic_rule_ids):
        rule = conn.execute(
            """
            SELECT representative_candidate_id::text
            FROM rule_extraction_semantic_rule
            WHERE batch_id = %s::uuid
              AND semantic_rule_id = %s
            FOR UPDATE
            """,
            (batch_id, semantic_rule_id),
        ).fetchone()
        if rule is None:
            continue
        members = [
            dict(row)
            for row in conn.execute(
                """
                SELECT member.candidate_id::text,
                       member.source_priority,
                       member.ordinal,
                       candidate.rule_template_id,
                       CASE
                           WHEN jsonb_typeof(
                               candidate.normalized_rule -> 'evidence'
                           ) = 'array'
                           THEN jsonb_array_length(
                               candidate.normalized_rule -> 'evidence'
                           )
                           ELSE 0
                       END AS evidence_count
                FROM rule_extraction_semantic_member member
                JOIN rule_extraction_candidate candidate
                  ON candidate.batch_id = member.batch_id
                 AND candidate.candidate_id = member.candidate_id
                WHERE member.batch_id = %s::uuid
                  AND member.semantic_rule_id = %s
                  AND member.active
                ORDER BY member.source_priority,
                         member.ordinal,
                         member.candidate_id
                """,
                (batch_id, semantic_rule_id),
            ).fetchall()
        ]
        summary = semantic_group_summary(
            members,
            preferred_candidate_id=(
                (preferred_candidates or {}).get(
                    semantic_rule_id,
                    "",
                )
                or str(rule["representative_candidate_id"] or "")
            ),
        )
        if summary is None:
            conn.execute(
                """
                UPDATE rule_extraction_semantic_rule
                SET status = 'RETIRED',
                    retired_job_id = %s::uuid,
                    retired_at = clock_timestamp()
                WHERE batch_id = %s::uuid
                  AND semantic_rule_id = %s
                """,
                (
                    retired_job_id,
                    batch_id,
                    semantic_rule_id,
                ),
            )
            continue
        conn.execute(
            """
            UPDATE rule_extraction_semantic_rule
            SET representative_candidate_id = %s::uuid,
                representative_rule_template_id = %s,
                source_priority = %s,
                merged_candidate_count = %s,
                merged_evidence_count = %s,
                status = 'CURRENT',
                retired_job_id = NULL,
                retired_at = NULL
            WHERE batch_id = %s::uuid
              AND semantic_rule_id = %s
            """,
            (
                summary["representative_candidate_id"],
                summary["representative_rule_template_id"],
                summary["source_priority"],
                summary["merged_candidate_count"],
                summary["merged_evidence_count"],
                batch_id,
                semantic_rule_id,
            ),
        )
