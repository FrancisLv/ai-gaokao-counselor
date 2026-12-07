"""Persist deterministic rule-source-unit coverage for one charter revision."""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable
from uuid import NAMESPACE_URL, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from charter_rule_source_units import (
    HardCueInventory,
    RuleSourceUnitSet,
    build_coverage_plan,
    build_outcome_coverage_plan,
)


SOURCE_UNIT_CONTRACT_VERSION = "SOURCE_UNIT_COVERAGE_V1"
DERIVED_DISPOSITION_SOURCE = "LEGACY_CHUNK_CANDIDATE_EXACT_MATCH"
MODEL_DISPOSITION_SOURCE = "MODEL_SOURCE_UNIT_V1"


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
            SELECT release_id, source_snapshot_sha256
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
                unsupported_units, no_rule_explained_units,
                candidate_count
            ) VALUES (
                %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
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


def persist_source_unit_extraction(
    dsn: str,
    *,
    batch_id: str,
    result: Any,
    finalize: Callable[[Any], None] | None = None,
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
            SELECT source_snapshot_sha256
            FROM rule_extraction_batch
            WHERE batch_id = %s::uuid
            """,
            (batch_id,),
        ).fetchone()
        if batch is None:
            raise ValueError("RULE_EXTRACTION_BATCH_NOT_FOUND")
        doc_id = f"charter:{result.source_units.revision_id}"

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

        candidate_ids_by_unit: dict[str, list[str]] = {}
        candidate_ids_by_ref: dict[str, str] = {}
        candidate_priority_by_ref: dict[str, int] = {}
        candidate_count = 0
        for unit in result.source_units.units:
            outcome = outcomes_by_unit[unit.unit_id]
            conn.execute(
                """
                INSERT INTO rule_source_unit_disposition (
                    batch_id, unit_id, disposition, disposition_source,
                    rationale, decided_by, extraction_version,
                    failure_code, failure_message, attempt_count, split_depth
                ) VALUES (
                    %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (batch_id, unit_id) DO UPDATE SET
                    disposition = EXCLUDED.disposition,
                    disposition_source = EXCLUDED.disposition_source,
                    rationale = EXCLUDED.rationale,
                    decided_by = EXCLUDED.decided_by,
                    extraction_version = EXCLUDED.extraction_version,
                    failure_code = EXCLUDED.failure_code,
                    failure_message = EXCLUDED.failure_message,
                    attempt_count = EXCLUDED.attempt_count,
                    split_depth = EXCLUDED.split_depth
                """,
                (
                    batch_id,
                    unit.unit_id,
                    outcome.disposition,
                    MODEL_DISPOSITION_SOURCE,
                    outcome.review_note,
                    "rule-extraction-worker",
                    result.extraction_version,
                    outcome.failure_code,
                    outcome.failure_message,
                    outcome.attempt_count,
                    outcome.split_depth,
                ),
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
                unsupported_units, no_rule_explained_units,
                candidate_count
            ) VALUES (
                %s::uuid, %s, %s::uuid, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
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
                disposition_counts["UNSUPPORTED"],
                disposition_counts["NO_RULE_EXPLAINED"],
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


def _exception_candidate(unit, revision_id: str, outcome) -> dict[str, Any]:
    return {
        "doc_id": f"charter:{revision_id}",
        "chunk_id": f"charter:{revision_id}:{unit.unit_id}",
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
        conn.execute(
            """
            INSERT INTO rule_source_unit_candidate (
                batch_id, unit_id, candidate_id
            ) VALUES (%s::uuid, %s, %s::uuid)
            ON CONFLICT DO NOTHING
            """,
            (batch_id, unit_id, candidate_id),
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
) -> None:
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
        if (
            not representative_id
            or not template_id
            or len(member_ids) != int(group["merged_candidate_count"])
        ):
            raise ValueError("RULE_SEMANTIC_GROUP_INCOMPLETE")
        conn.execute(
            """
            INSERT INTO rule_extraction_semantic_rule (
                batch_id, semantic_rule_id, doc_id,
                semantic_identity_sha256, canonical_expression,
                canonical_major_scope, evidence_group,
                evidence_group_sha256, university_id, application_year,
                rule_type, representative_candidate_id,
                representative_rule_template_id, source_priority,
                merged_candidate_count, merged_evidence_count
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s::uuid, %s, %s, %s, %s
            )
            """,
            (
                batch_id,
                group["semantic_rule_id"],
                doc_id,
                group["semantic_identity_sha256"],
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
                    source_priority, ordinal
                ) VALUES (%s::uuid, %s, %s::uuid, %s, %s)
                """,
                (
                    batch_id,
                    group["semantic_rule_id"],
                    candidate_id,
                    candidate_priority,
                    ordinal,
                ),
            )
