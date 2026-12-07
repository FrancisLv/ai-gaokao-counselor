"""Persist deterministic rule-source-unit coverage for one charter revision."""
from __future__ import annotations

from collections import Counter

import psycopg
from psycopg.rows import dict_row

from charter_rule_source_units import (
    HardCueInventory,
    RuleSourceUnitSet,
    build_coverage_plan,
)


SOURCE_UNIT_CONTRACT_VERSION = "SOURCE_UNIT_COVERAGE_V1"
DERIVED_DISPOSITION_SOURCE = "LEGACY_CHUNK_CANDIDATE_EXACT_MATCH"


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
                    unitization_version, hard_cue_inventory_version
                ) VALUES (
                    %s::uuid, %s, %s::uuid, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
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
