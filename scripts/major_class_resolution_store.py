"""Persistence helpers for evidence-backed major class resolutions."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from psycopg.types.json import Jsonb

import major_class_resolution


DEFAULT_CREATED_BY = "rule-extraction-service"


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def load_catalog_classes(
    conn,
    application_year: int,
) -> tuple[str, dict[str, str]]:
    version = conn.execute(
        """
        SELECT catalog_version
        FROM major_catalog_version
        WHERE effective_year <= %s
        ORDER BY effective_year DESC, created_at DESC
        LIMIT 1
        """,
        (int(application_year),),
    ).fetchone()
    if version is None:
        return "", {}
    catalog_version = str(version["catalog_version"])
    rows = conn.execute(
        """
        SELECT class_code, class_name
        FROM major_catalog_class
        WHERE catalog_version = %s
        ORDER BY class_code
        """,
        (catalog_version,),
    ).fetchall()
    return catalog_version, {
        str(row["class_code"]): str(row["class_name"])
        for row in rows
    }


def load_current_major_class_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> dict[str, major_class_resolution.MajorClassResolution]:
    rows = conn.execute(
        """
        SELECT DISTINCT ON (normalized_class_name)
               resolution_id::text, source_class_name,
               normalized_class_name, status,
               COALESCE(standard_class_code, '') AS standard_class_code,
               standard_class_name, member_major_names,
               evidence_summary, confirmed_by, resolution_scope_key
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
        ORDER BY normalized_class_name, version DESC
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result: dict[str, major_class_resolution.MajorClassResolution] = {}
    for row in rows:
        status = str(row["status"])
        if status == major_class_resolution.PROPOSED and str(
            row["confirmed_by"] or ""
        ):
            status = major_class_resolution.AUTO_VERIFIED
        item = major_class_resolution.MajorClassResolution(
            source_class_name=str(row["source_class_name"]),
            normalized_class_name=str(row["normalized_class_name"]),
            status=status,
            standard_class_code=str(row["standard_class_code"] or ""),
            standard_class_name=str(row["standard_class_name"] or ""),
            member_major_names=list(row["member_major_names"] or []),
            evidence_summary=str(row["evidence_summary"] or ""),
            resolution_id=str(row["resolution_id"]),
            resolution_scope_key=str(row["resolution_scope_key"] or ""),
        )
        result[item.normalized_class_name] = item
    return result


def _evidence_for_resolution(
    *,
    source_revision_id: str,
    member_names: Sequence[str],
    school_major_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    wanted = set(member_names)
    return [
        {
            "source_revision_id": source_revision_id,
            "major_code": str(row.get("major_code") or ""),
            "major_name": str(row.get("major_name") or ""),
            "college": str(row.get("college") or ""),
        }
        for row in school_major_rows
        if str(row.get("major_name") or "") in wanted
    ]


def _insert_resolution(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    item: major_class_resolution.MajorClassResolution,
    catalog_version: str,
    evidence: Sequence[Mapping[str, Any]],
    evidence_summary: str,
    resolution_scope_key: str,
    created_by: str,
    confirmed_by: str = "",
    decision_note: str = "",
    action: str = "GENERATED",
    idempotency_key: str = "",
) -> str:
    version_row = conn.execute(
        """
        SELECT COALESCE(MAX(version), 0) + 1 AS next_version
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
          AND normalized_class_name = %s
        """,
        (
            int(university_id),
            int(application_year),
            item.normalized_class_name,
        ),
    ).fetchone()
    version = int(version_row["next_version"])
    previous = conn.execute(
        """
        SELECT resolution_id::text
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
          AND normalized_class_name = %s
        ORDER BY version DESC
        LIMIT 1
        """,
        (
            int(university_id),
            int(application_year),
            item.normalized_class_name,
        ),
    ).fetchone()
    evidence_payload = list(evidence)
    resolved_catalog_version = (
        catalog_version
        if str(item.standard_class_code or "").strip()
        else None
    )
    row = conn.execute(
        """
        INSERT INTO major_class_resolution (
            university_id, application_year, source_revision_id,
            source_class_name, normalized_class_name, status,
            catalog_version, standard_class_code, standard_class_name,
            member_major_names, evidence, evidence_summary,
            evidence_sha256, resolution_scope_key, version,
            supersedes_resolution_id, created_by, confirmed_by,
            confirmed_at, decision_note
        ) VALUES (
            %s, %s, %s::uuid, %s, %s, %s, %s, NULLIF(%s, ''),
            %s, %s, %s, %s, %s, %s, %s, NULLIF(%s, '')::uuid,
            %s, %s,
            CASE WHEN %s = '' THEN NULL ELSE clock_timestamp() END,
            %s
        )
        RETURNING resolution_id::text
        """,
        (
            int(university_id),
            int(application_year),
            source_revision_id,
            item.source_class_name,
            item.normalized_class_name,
            item.status,
            resolved_catalog_version,
            item.standard_class_code,
            item.standard_class_name,
            list(item.member_major_names),
            Jsonb(evidence_payload),
            evidence_summary,
            _sha256_json(evidence_payload),
            resolution_scope_key,
            version,
            str(previous["resolution_id"]) if previous else "",
            created_by,
            confirmed_by,
            confirmed_by,
            decision_note,
        ),
    ).fetchone()
    resolution_id = str(row["resolution_id"])
    conn.execute(
        """
        INSERT INTO major_class_resolution_event (
            resolution_id, action, actor_id, note, idempotency_key
        ) VALUES (%s::uuid, %s, %s, %s, %s)
        ON CONFLICT (resolution_id, idempotency_key) DO NOTHING
        """,
        (
            resolution_id,
            action,
            confirmed_by or created_by,
            decision_note,
            idempotency_key or f"generated:{resolution_id}",
        ),
    )
    return resolution_id


def ensure_major_class_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    charter_text: str,
    class_names: Sequence[str],
    created_by: str = DEFAULT_CREATED_BY,
) -> dict[str, major_class_resolution.MajorClassResolution]:
    catalog_version, catalog_classes = load_catalog_classes(
        conn,
        application_year,
    )
    school_rows = major_class_resolution.extract_school_major_rows(
        charter_text
    )
    current = load_current_major_class_resolutions(
        conn,
        university_id=university_id,
        application_year=application_year,
    )
    missing_names = [
        name
        for name in class_names
        if major_class_resolution.canonical_major_name(name) not in current
    ]
    if not missing_names:
        return current
    confirmed_definitions = {
        name: major_class_resolution.ConfirmedClassDefinition(
            member_major_names=item.member_major_names,
            evidence_summary=item.evidence_summary,
        )
        for name, item in current.items()
        if item.status == major_class_resolution.AUTO_VERIFIED
    }
    resolved = major_class_resolution.resolve_major_classes(
        class_names=missing_names,
        school_major_rows=school_rows,
        catalog_classes=catalog_classes,
        confirmed_definitions=confirmed_definitions,
    )
    for item in resolved.values():
        evidence = _evidence_for_resolution(
            source_revision_id=source_revision_id,
            member_names=item.member_major_names,
            school_major_rows=school_rows,
        )
        resolution_id = _insert_resolution(
            conn,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            item=item,
            catalog_version=catalog_version,
            evidence=evidence,
            evidence_summary=item.evidence_summary,
            resolution_scope_key="",
            created_by=created_by,
        )
        current[item.normalized_class_name] = (
            major_class_resolution.MajorClassResolution(
                **{
                    **item.__dict__,
                    "resolution_id": resolution_id,
                }
            )
        )
    return current


def decide_major_class_resolution(
    conn,
    *,
    resolution_id: str,
    action: str,
    member_major_names: Sequence[str],
    note: str,
    scope_key: str,
    actor_id: str,
    idempotency_key: str,
) -> str:
    source = conn.execute(
        """
        SELECT *
        FROM major_class_resolution
        WHERE resolution_id = %s::uuid
        FOR UPDATE
        """,
        (resolution_id,),
    ).fetchone()
    if source is None:
        raise ValueError("MAJOR_CLASS_RESOLUTION_NOT_FOUND")
    if conn.execute(
        """
        SELECT 1
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
          AND normalized_class_name = %s
          AND version > %s
        LIMIT 1
        """,
        (
            source["university_id"],
            source["application_year"],
            source["normalized_class_name"],
            source["version"],
        ),
    ).fetchone():
        raise ValueError("MAJOR_CLASS_RESOLUTION_STALE")
    status = {
        "CONFIRM": major_class_resolution.AUTO_VERIFIED,
        "ADJUST": major_class_resolution.AUTO_VERIFIED,
        "NOT_OFFERED": major_class_resolution.CONFIRMED_NOT_OFFERED,
        "DEFER": major_class_resolution.DEFERRED,
    }.get(action)
    if status is None:
        raise ValueError("MAJOR_CLASS_RESOLUTION_ACTION_INVALID")
    if action in {"ADJUST", "NOT_OFFERED", "DEFER"} and not note.strip():
        raise ValueError("MAJOR_CLASS_RESOLUTION_NOTE_REQUIRED")
    members = list(
        member_major_names or source["member_major_names"] or []
    )
    evidence = list(source["evidence"] or [])
    evidence_summary = (
        note.strip()
        or str(source["evidence_summary"] or "")
    )
    item = major_class_resolution.MajorClassResolution(
        source_class_name=str(source["source_class_name"]),
        normalized_class_name=str(source["normalized_class_name"]),
        status=status,
        standard_class_code=str(source["standard_class_code"] or ""),
        standard_class_name=str(source["standard_class_name"] or ""),
        member_major_names=members,
        evidence_summary=evidence_summary,
    )
    new_resolution_id = _insert_resolution(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
        source_revision_id=str(source["source_revision_id"]),
        item=item,
        catalog_version=str(source["catalog_version"] or ""),
        evidence=evidence,
        evidence_summary=evidence_summary,
        resolution_scope_key=scope_key or str(
            source["resolution_scope_key"] or ""
        ),
        created_by=actor_id,
        confirmed_by=actor_id,
        decision_note=note.strip(),
        action={
            "CONFIRM": "CONFIRMED",
            "ADJUST": "ADJUSTED",
            "NOT_OFFERED": "NOT_OFFERED_CONFIRMED",
            "DEFER": "DEFERRED",
        }[action],
        idempotency_key=idempotency_key,
    )
    return new_resolution_id


def requeue_rule_set_projections_for_major_class(
    conn,
    *,
    university_id: int,
    application_year: int,
    normalized_class_name: str,
) -> int:
    rows = conn.execute(
        """
        SELECT DISTINCT rule_set.rule_set_id
        FROM charter_rule_set rule_set
        JOIN charter_rule_set_candidate member
          ON member.rule_set_id = rule_set.rule_set_id
        JOIN rule_extraction_candidate candidate
          ON candidate.candidate_id = member.candidate_id
        JOIN rule_template template
          ON template.template_id = candidate.rule_template_id
        WHERE template.university_id = %s
          AND template.application_year = %s
          AND (
              %s = ANY(template.source_major_names)
              OR %s = ANY(template.major_selectors)
          )
        ORDER BY rule_set.rule_set_id
        """,
        (
            int(university_id),
            int(application_year),
            normalized_class_name,
            normalized_class_name,
        ),
    ).fetchall()
    for row in rows:
        conn.execute(
            """
            INSERT INTO charter_rule_projection_job (rule_set_id)
            VALUES (%s::uuid)
            ON CONFLICT (rule_set_id) DO UPDATE SET
                status = 'QUEUED',
                attempt_count = 0,
                result_json = '{}'::jsonb,
                error_message = '',
                started_at = NULL,
                completed_at = NULL,
                deadline_at = NULL,
                created_at = clock_timestamp(),
                lease_owner = '',
                lease_expires_at = NULL,
                heartbeat_at = NULL,
                lease_epoch = charter_rule_projection_job.lease_epoch + 1
            WHERE charter_rule_projection_job.status IN (
                'SUCCEEDED',
                'FAILED'
            )
            """,
            (str(row["rule_set_id"]),),
        )
    return len(rows)
