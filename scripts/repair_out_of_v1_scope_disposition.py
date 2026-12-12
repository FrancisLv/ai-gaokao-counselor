"""Append deterministic out-of-V1 dispositions for existing source units."""
from __future__ import annotations

import argparse
from collections import Counter
import json

import psycopg
from psycopg.rows import dict_row

from canonical_json import sha256_json
from charter_rule_extraction import _out_of_v1_scope_reason


REPAIR_SOURCE = "DETERMINISTIC_SCOPE_POINTER_REPAIR_V1"
REPAIR_ACTOR = "scope-pointer-repair"


def _repairable_units(conn, batch_id: str, doc_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT unit.unit_id, unit.source_section, unit.text_content,
               unit.hard_cue_kinds, current.disposition,
               current.revision, current.extraction_version
        FROM rule_source_unit unit
        JOIN rule_source_unit_disposition current
          ON current.batch_id = unit.batch_id
         AND current.unit_id = unit.unit_id
        WHERE unit.batch_id = %s::uuid
          AND unit.doc_id = %s
          AND current.disposition = 'UNSUPPORTED'
        ORDER BY unit.ordinal
        """,
        (batch_id, doc_id),
    ).fetchall()
    result = []
    for row in rows:
        reason = _out_of_v1_scope_reason(
            str(row["text_content"]),
            tuple(row["hard_cue_kinds"] or ()),
        )
        if reason:
            result.append({**row, "repair_reason": reason})
    return result


def _recalculate_coverage(conn, batch_id: str, doc_id: str) -> dict:
    coverage = conn.execute(
        """
        SELECT unit_snapshot_sha256, hard_cue_inventory_version
        FROM rule_extraction_coverage
        WHERE batch_id = %s::uuid AND doc_id = %s
        FOR UPDATE
        """,
        (batch_id, doc_id),
    ).fetchone()
    if coverage is None:
        raise ValueError("RULE_EXTRACTION_COVERAGE_NOT_FOUND")
    units = conn.execute(
        """
        SELECT unit.unit_id, unit.hard_cue,
               COALESCE(current.disposition, '') AS disposition
        FROM rule_source_unit unit
        LEFT JOIN rule_source_unit_disposition current
          ON current.batch_id = unit.batch_id
         AND current.unit_id = unit.unit_id
        WHERE unit.batch_id = %s::uuid AND unit.doc_id = %s
        ORDER BY unit.ordinal
        """,
        (batch_id, doc_id),
    ).fetchall()
    candidates_by_unit: dict[str, list[str]] = {}
    for row in conn.execute(
        """
        SELECT unit_id, candidate_id::text
        FROM rule_source_unit_candidate
        WHERE batch_id = %s::uuid AND active
        ORDER BY unit_id, candidate_id
        """,
        (batch_id,),
    ).fetchall():
        candidates_by_unit.setdefault(str(row["unit_id"]), []).append(
            str(row["candidate_id"])
        )
    dispositions = {
        str(row["unit_id"]): str(row["disposition"]) for row in units
    }
    counts = Counter(dispositions.values())
    summary = {
        "total_units": len(units),
        "hard_cue_units": sum(1 for row in units if row["hard_cue"]),
        "disposed_units": sum(
            1 for disposition in dispositions.values() if disposition
        ),
        "unresolved_units": sum(
            1 for disposition in dispositions.values() if not disposition
        ),
        "unresolved_zero_candidate_units": sum(
            1
            for row in units
            if not row["disposition"]
            and not candidates_by_unit.get(str(row["unit_id"]))
        ),
    }
    ledger_sha256 = sha256_json(
        {
            "unit_snapshot_sha256": coverage["unit_snapshot_sha256"],
            "hard_cue_inventory_version": coverage[
                "hard_cue_inventory_version"
            ],
            "summary": summary,
            "units": [
                {
                    "unit_id": str(row["unit_id"]),
                    "disposition": str(row["disposition"]),
                    "candidate_ids": candidates_by_unit.get(
                        str(row["unit_id"]),
                        [],
                    ),
                }
                for row in units
            ],
        }
    )
    candidate_count = sum(
        len(values) for values in candidates_by_unit.values()
    )
    conn.execute(
        """
        UPDATE rule_extraction_coverage
        SET ledger_sha256 = %s,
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
            candidate_count = %s
        WHERE batch_id = %s::uuid AND doc_id = %s
        """,
        (
            ledger_sha256,
            summary["total_units"],
            summary["hard_cue_units"],
            summary["disposed_units"],
            summary["unresolved_units"],
            summary["unresolved_zero_candidate_units"],
            counts["RULE"],
            counts["ADVISORY"],
            counts["NOT_RELEVANT"],
            counts["OUT_OF_V1_SCOPE"],
            counts["UNSUPPORTED"],
            counts["NO_RULE_EXPLAINED"],
            candidate_count,
            batch_id,
            doc_id,
        ),
    )
    return {
        "ledger_sha256": ledger_sha256,
        "out_of_v1_scope_units": counts["OUT_OF_V1_SCOPE"],
        "unsupported_units": counts["UNSUPPORTED"],
        "candidate_count": candidate_count,
    }


def repair(
    dsn: str,
    *,
    batch_id: str,
    doc_id: str,
    apply: bool,
) -> dict:
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        with conn.transaction():
            units = _repairable_units(conn, batch_id, doc_id)
            preview = {
                "batch_id": batch_id,
                "doc_id": doc_id,
                "repairable_units": [
                    {
                        "unit_id": row["unit_id"],
                        "source_section": row["source_section"],
                        "reason": row["repair_reason"],
                    }
                    for row in units
                ],
            }
            if not apply:
                return {**preview, "applied": False}
            for row in units:
                revision = int(row["revision"]) + 1
                conn.execute(
                    """
                    INSERT INTO rule_source_unit_disposition_revision (
                        batch_id, unit_id, revision, disposition,
                        disposition_source, rationale, decided_by,
                        decided_at, extraction_version, failure_code,
                        failure_message, attempt_count, split_depth
                    ) VALUES (
                        %s::uuid, %s, %s, 'OUT_OF_V1_SCOPE',
                        %s, %s, %s, clock_timestamp(), %s,
                        '', '', 0, 0
                    )
                    """,
                    (
                        batch_id,
                        row["unit_id"],
                        revision,
                        REPAIR_SOURCE,
                        row["repair_reason"],
                        REPAIR_ACTOR,
                        row["extraction_version"],
                    ),
                )
                conn.execute(
                    """
                    UPDATE rule_source_unit_disposition
                    SET disposition = 'OUT_OF_V1_SCOPE',
                        disposition_source = %s,
                        rationale = %s,
                        decided_by = %s,
                        decided_at = clock_timestamp(),
                        failure_code = '',
                        failure_message = '',
                        attempt_count = 0,
                        split_depth = 0,
                        revision = %s
                    WHERE batch_id = %s::uuid AND unit_id = %s
                    """,
                    (
                        REPAIR_SOURCE,
                        row["repair_reason"],
                        REPAIR_ACTOR,
                        revision,
                        batch_id,
                        row["unit_id"],
                    ),
                )
            coverage = _recalculate_coverage(conn, batch_id, doc_id)
            return {
                **preview,
                "applied": True,
                "coverage": coverage,
            }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--apply", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = repair(
        args.dsn,
        batch_id=args.batch_id,
        doc_id=args.doc_id,
        apply=args.apply,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
