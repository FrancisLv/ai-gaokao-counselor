"""Persistence helpers for academic-unit membership resolutions."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from psycopg.types.json import Jsonb

import academic_unit_resolution
from charter_rule_scope_contract import normalize_academic_unit_names


DEFAULT_CREATED_BY = "rule-extraction-worker"


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def load_current_academic_unit_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> dict[str, academic_unit_resolution.AcademicUnitResolution]:
    rows = conn.execute(
        """
        SELECT DISTINCT ON (normalized_unit_name)
               resolution_id::text, source_unit_name,
               normalized_unit_name, status, member_offerings,
               evidence_summary, evidence_sha256::text,
               plan_snapshot_sha256::text, version, confirmed_by
        FROM academic_unit_resolution
        WHERE university_id = %s
          AND application_year = %s
        ORDER BY normalized_unit_name, version DESC
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result: dict[
        str,
        academic_unit_resolution.AcademicUnitResolution,
    ] = {}
    for row in rows:
        item = academic_unit_resolution.AcademicUnitResolution(
            resolution_id=str(row["resolution_id"]),
            source_unit_name=str(row["source_unit_name"]),
            normalized_unit_name=str(row["normalized_unit_name"]),
            status=str(row["status"]),
            member_offerings=academic_unit_resolution
            .normalize_member_offerings(
                list(row["member_offerings"] or [])
            ),
            evidence_summary=str(row["evidence_summary"] or ""),
            evidence_sha256=str(row["evidence_sha256"] or ""),
            plan_snapshot_sha256=str(
                row["plan_snapshot_sha256"] or ""
            ),
            version=int(row["version"]),
            confirmed_by=str(row["confirmed_by"] or ""),
        )
        result[item.normalized_unit_name] = item
    return result


def _insert_resolution(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    source_unit_name: str,
    normalized_unit_name: str,
    status: str,
    member_offerings: Sequence[Mapping[str, str]],
    evidence: Sequence[Mapping[str, Any]],
    evidence_summary: str,
    evidence_sha256: str,
    plan_snapshot_sha256: str,
    created_by: str,
    confirmed_by: str = "",
    decision_note: str = "",
    action: str = "GENERATED",
) -> str:
    version_row = conn.execute(
        """
        SELECT COALESCE(MAX(version), 0) + 1 AS next_version
        FROM academic_unit_resolution
        WHERE university_id = %s
          AND application_year = %s
          AND normalized_unit_name = %s
        """,
        (
            int(university_id),
            int(application_year),
            normalized_unit_name,
        ),
    ).fetchone()
    previous = conn.execute(
        """
        SELECT resolution_id::text
        FROM academic_unit_resolution
        WHERE university_id = %s
          AND application_year = %s
          AND normalized_unit_name = %s
        ORDER BY version DESC
        LIMIT 1
        """,
        (
            int(university_id),
            int(application_year),
            normalized_unit_name,
        ),
    ).fetchone()
    version = int(version_row["next_version"])
    resolved = conn.execute(
        """
        INSERT INTO academic_unit_resolution (
            university_id, application_year, source_revision_id,
            source_unit_name, normalized_unit_name, status,
            member_offerings, evidence, evidence_summary,
            evidence_sha256, plan_snapshot_sha256, version,
            supersedes_resolution_id, created_by, confirmed_by,
            confirmed_at, decision_note
        ) VALUES (
            %s, %s, %s::uuid, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            NULLIF(%s, '')::uuid, %s, %s,
            CASE WHEN %s = '' THEN NULL ELSE clock_timestamp() END,
            %s
        )
        RETURNING resolution_id::text
        """,
        (
            int(university_id),
            int(application_year),
            source_revision_id,
            source_unit_name,
            normalized_unit_name,
            status,
            Jsonb(list(member_offerings)),
            Jsonb(list(evidence)),
            evidence_summary,
            evidence_sha256,
            plan_snapshot_sha256,
            version,
            str(previous["resolution_id"]) if previous else "",
            created_by,
            confirmed_by,
            confirmed_by,
            decision_note,
        ),
    ).fetchone()
    resolution_id = str(resolved["resolution_id"])
    conn.execute(
        """
        INSERT INTO academic_unit_resolution_event (
            resolution_id, action, actor_id, note, idempotency_key
        ) VALUES (%s::uuid, %s, %s, %s, %s)
        ON CONFLICT (resolution_id, idempotency_key) DO NOTHING
        """,
        (
            resolution_id,
            action,
            confirmed_by or created_by,
            decision_note,
            f"generated:{resolution_id}",
        ),
    )
    return resolution_id


def _same_proposal(
    current: academic_unit_resolution.AcademicUnitResolution,
    proposal: academic_unit_resolution.AcademicUnitProposal,
) -> bool:
    return (
        current.status in {
            proposal.status,
            academic_unit_resolution.AUTO_VERIFIED,
        }
        and current.member_offerings == proposal.member_offerings
        and current.evidence_sha256 == proposal.evidence_sha256
    )


def ensure_academic_unit_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    charter_text: str,
    unit_names: Sequence[str],
    plan_rows: Sequence[Mapping[str, Any]],
    created_by: str = DEFAULT_CREATED_BY,
) -> dict[str, academic_unit_resolution.AcademicUnitResolution]:
    normalized_names = normalize_academic_unit_names(unit_names)
    if not normalized_names:
        return load_current_academic_unit_resolutions(
            conn,
            university_id=university_id,
            application_year=application_year,
        )
    current = load_current_academic_unit_resolutions(
        conn,
        university_id=university_id,
        application_year=application_year,
    )
    plan_snapshot = (
        academic_unit_resolution.school_year_plan_snapshot_sha256(
            plan_rows
        )
    )
    for unit_name in normalized_names:
        proposal = (
            academic_unit_resolution.propose_academic_unit_resolution(
                source_revision_id=source_revision_id,
                unit_name=unit_name,
                charter_text=charter_text,
                plan_rows=plan_rows,
                plan_snapshot_sha256=plan_snapshot,
            )
        )
        existing = current.get(proposal.normalized_unit_name)
        if existing is not None:
            if existing.is_executable:
                if (
                    proposal.member_offerings
                    and proposal.member_offerings
                    == existing.member_offerings
                ):
                    continue
                # 已有确认映射遇到不同候选时必须重新确认，不能静默扩围。
                status = (
                    academic_unit_resolution.PROPOSED
                    if proposal.status
                    == academic_unit_resolution.AUTO_VERIFIED
                    else proposal.status
                )
            elif _same_proposal(existing, proposal):
                continue
            else:
                status = proposal.status
        else:
            status = proposal.status
        resolution_id = _insert_resolution(
            conn,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            source_unit_name=proposal.source_unit_name,
            normalized_unit_name=proposal.normalized_unit_name,
            status=status,
            member_offerings=proposal.member_offerings,
            evidence=proposal.evidence,
            evidence_summary=proposal.evidence_summary,
            evidence_sha256=proposal.evidence_sha256,
            plan_snapshot_sha256=proposal.plan_snapshot_sha256,
            created_by=created_by,
        )
        current[proposal.normalized_unit_name] = (
            academic_unit_resolution.AcademicUnitResolution(
                resolution_id=resolution_id,
                source_unit_name=proposal.source_unit_name,
                normalized_unit_name=proposal.normalized_unit_name,
                status=status,
                member_offerings=proposal.member_offerings,
                evidence_summary=proposal.evidence_summary,
                evidence_sha256=proposal.evidence_sha256,
                plan_snapshot_sha256=proposal.plan_snapshot_sha256,
                version=(existing.version + 1 if existing else 1),
            )
        )
    return current


def load_academic_unit_not_offered_confirmations(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> set[tuple[str, str, str]]:
    rows = conn.execute(
        """
        SELECT confirmation.normalized_unit_name,
               confirmation.province,
               confirmation.data_revision_id
        FROM academic_unit_not_offered_confirmation confirmation
        JOIN admission_data_current_revision current
          ON current.revision_id = confirmation.data_revision_id
         AND current.province = confirmation.province
         AND current.application_year =
             confirmation.application_year
        WHERE confirmation.university_id = %s
          AND confirmation.application_year = %s
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    return {
        (
            str(row["normalized_unit_name"]),
            str(row["province"]),
            str(row["data_revision_id"]),
        )
        for row in rows
    }


def _plan_offerings_for_validation(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> dict[tuple[str, str], dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT plan.major_name, plan.plan_program_type,
               plan.major_group, plan.tuition,
               COALESCE(catalog.major_note, '') AS major_note
        FROM enrollment_plan plan
        LEFT JOIN major catalog ON catalog.id = plan.major_id
        WHERE plan.university_id = %s
          AND plan.year = %s
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        offering = academic_unit_resolution.member_offering_from_row(
            {
                **dict(row),
                "major_note": row["major_note"],
            }
        )
        key = (
            offering["major_name"],
            offering["plan_program_type"],
        )
        result[key] = offering
    return result


def _requeue_academic_unit_projection_jobs(
    conn,
    *,
    university_id: int,
    application_year: int,
    normalized_unit_name: str,
) -> None:
    conn.execute(
        """
        INSERT INTO charter_rule_projection_job (rule_set_id)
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
          AND %s = ANY(template.academic_unit_names)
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
            lease_epoch =
                charter_rule_projection_job.lease_epoch + 1
        WHERE charter_rule_projection_job.status IN (
            'SUCCEEDED',
            'FAILED'
        )
        """,
        (
            int(university_id),
            int(application_year),
            normalized_unit_name,
        ),
    )


def decide_academic_unit_resolution(
    conn,
    *,
    resolution_id: str,
    action: str,
    member_offerings: Sequence[Mapping[str, Any]],
    province: str,
    note: str,
    actor_id: str,
    idempotency_key: str,
) -> tuple[str, str]:
    action = str(action or "").strip().upper()
    if action not in {"CONFIRM", "ADJUST", "NOT_OFFERED"}:
        raise ValueError("INVALID_ACADEMIC_UNIT_ACTION")
    note = str(note or "").strip()
    if action == "CONFIRM" and not note:
        note = "确认学院专业集合推荐映射"
    if not note:
        raise ValueError("ACADEMIC_UNIT_NOTE_REQUIRED")
    if not str(idempotency_key or "").strip():
        raise ValueError("IDEMPOTENCY_KEY_REQUIRED")
    source = conn.execute(
        """
        SELECT *
        FROM academic_unit_resolution
        WHERE resolution_id = %s::uuid
        FOR UPDATE
        """,
        (resolution_id,),
    ).fetchone()
    if source is None:
        raise LookupError("ACADEMIC_UNIT_RESOLUTION_NOT_FOUND")
    has_newer = conn.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM academic_unit_resolution
            WHERE university_id = %s
              AND application_year = %s
              AND normalized_unit_name = %s
              AND version > %s
        )
        """,
        (
            source["university_id"],
            source["application_year"],
            source["normalized_unit_name"],
            source["version"],
        ),
    ).fetchone()["exists"]
    if has_newer:
        raise ValueError("ACADEMIC_UNIT_RESOLUTION_STALE")

    if action == "NOT_OFFERED":
        province = str(province or "").strip()
        if not province:
            raise ValueError("ACADEMIC_UNIT_PROVINCE_REQUIRED")
        source_members = (
            academic_unit_resolution.normalize_member_offerings(
                list(source["member_offerings"] or [])
            )
        )
        if source_members:
            province_rows = conn.execute(
                """
                SELECT plan.major_name, plan.plan_program_type
                FROM enrollment_plan plan
                WHERE plan.university_id = %s
                  AND plan.year = %s
                  AND plan.province = %s
                """,
                (
                    source["university_id"],
                    source["application_year"],
                    province,
                ),
            ).fetchall()
            if any(
                academic_unit_resolution.offering_matches_row(
                    offering,
                    {
                        "major_name": row["major_name"],
                        "plan_program_type": row["plan_program_type"],
                    },
                )
                for row in province_rows
                for offering in source_members
            ):
                raise ValueError(
                    "ACADEMIC_UNIT_OFFERED_IN_PROVINCE"
                )
        revisions = conn.execute(
            """
            SELECT DISTINCT current.revision_id
            FROM admission_data_current_revision current
            JOIN enrollment_plan plan
              ON plan.province = current.province
             AND plan.year = current.application_year
             AND plan.category = current.category
             AND plan.batch = current.batch
             AND plan.university_id = %s
            WHERE current.province = %s
              AND current.application_year = %s
            """,
            (
                source["university_id"],
                province,
                source["application_year"],
            ),
        ).fetchall()
        if not revisions:
            raise ValueError("ACADEMIC_UNIT_PROVINCE_NOT_FOUND")
        for row in revisions:
            conn.execute(
                """
                INSERT INTO academic_unit_not_offered_confirmation (
                    university_id, application_year, normalized_unit_name,
                    province, data_revision_id, rationale,
                    confirmed_by, idempotency_key
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (
                    university_id, application_year, normalized_unit_name,
                    province, data_revision_id
                ) DO NOTHING
                """,
                (
                    source["university_id"],
                    source["application_year"],
                    source["normalized_unit_name"],
                    province,
                    row["revision_id"],
                    note,
                    actor_id,
                    idempotency_key,
                ),
            )
        conn.execute(
            """
            INSERT INTO academic_unit_resolution_event (
                resolution_id, action, actor_id, note, idempotency_key
            ) VALUES (%s::uuid, 'NOT_OFFERED_CONFIRMED', %s, %s, %s)
            ON CONFLICT (resolution_id, idempotency_key) DO NOTHING
            """,
            (
                resolution_id,
                actor_id,
                f"{province}: {note}",
                idempotency_key,
            ),
        )
        _requeue_academic_unit_projection_jobs(
            conn,
            university_id=int(source["university_id"]),
            application_year=int(source["application_year"]),
            normalized_unit_name=str(source["normalized_unit_name"]),
        )
        return resolution_id, province

    available = _plan_offerings_for_validation(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
    )
    if action == "CONFIRM":
        members = academic_unit_resolution.normalize_member_offerings(
            list(source["member_offerings"] or [])
        )
    else:
        members = academic_unit_resolution.normalize_member_offerings(
            member_offerings
        )
    if not members:
        raise ValueError("ACADEMIC_UNIT_MEMBERS_REQUIRED")
    invalid = [
        offering
        for offering in members
        if (
            offering["major_name"],
            offering["plan_program_type"],
        )
        not in available
    ]
    if invalid:
        raise ValueError("ACADEMIC_UNIT_MEMBER_NOT_IN_PLAN")
    new_resolution_id = _insert_resolution(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
        source_revision_id=str(source["source_revision_id"]),
        source_unit_name=str(source["source_unit_name"]),
        normalized_unit_name=str(source["normalized_unit_name"]),
        status=academic_unit_resolution.CONFIRMED,
        member_offerings=members,
        evidence=list(source["evidence"] or []),
        evidence_summary=str(source["evidence_summary"] or ""),
        evidence_sha256=str(source["evidence_sha256"]),
        plan_snapshot_sha256=str(source["plan_snapshot_sha256"]),
        created_by=actor_id,
        confirmed_by=actor_id,
        decision_note=note,
        action="CONFIRMED" if action == "CONFIRM" else "ADJUSTED",
    )
    _requeue_academic_unit_projection_jobs(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
        normalized_unit_name=str(source["normalized_unit_name"]),
    )
    return new_resolution_id, ""
