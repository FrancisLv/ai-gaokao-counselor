"""Process dependency-triggered major class definition recomputation jobs."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.rows import dict_row

import major_class_resolution
from major_class_resolution_store import (
    ensure_major_class_resolutions,
    requeue_rule_set_projections_for_major_classes,
)


DEFAULT_RECOMPUTE_WORKER = "major-class-recompute-worker"


def _canonical_class_names(values: Any) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        normalized = major_class_resolution.canonical_major_name(value)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return sorted(result)


def _load_recompute_class_names(
    conn,
    *,
    university_id: int,
    application_year: int,
    stored_names: Any,
) -> list[str]:
    names = _canonical_class_names(stored_names)
    if names:
        return names
    rows = conn.execute(
        """
        SELECT normalized_class_name
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
        ORDER BY normalized_class_name
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result = _canonical_class_names(
        [
            row["normalized_class_name"]
            for row in rows
        ]
    )
    if result:
        return result
    template_rows = conn.execute(
        """
        SELECT source_major_names, major_selectors
        FROM rule_template
        WHERE university_id = %s
          AND application_year = %s
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    for row in template_rows:
        for name in list(row["source_major_names"] or []) + list(
            row["major_selectors"] or []
        ):
            normalized = major_class_resolution.canonical_major_name(
                name
            )
            if normalized.endswith("类") and normalized not in result:
                result.append(normalized)
    return sorted(result)


def _load_recompute_source_revision(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> tuple[str, str]:
    row = conn.execute(
        """
        SELECT source_revision_id::text AS revision_id
        FROM rule_template
        WHERE university_id = %s
          AND application_year = %s
          AND source_revision_id IS NOT NULL
        ORDER BY created_at DESC, template_id DESC
        LIMIT 1
        """,
        (int(university_id), int(application_year)),
    ).fetchone()
    if row is None:
        row = conn.execute(
            """
            SELECT revision_id::text
            FROM charter_revision
            WHERE university_id = %s
              AND application_year = %s
              AND status NOT IN ('VOIDED', 'SUPERSEDED', 'FAILED')
            ORDER BY revision_number DESC, created_at DESC
            LIMIT 1
            """,
            (int(university_id), int(application_year)),
        ).fetchone()
    if row is None:
        raise ValueError("MAJOR_CLASS_RECOMPUTE_SOURCE_REVISION_REQUIRED")
    revision_id = str(row["revision_id"])
    artifact = conn.execute(
        """
        SELECT text_content
        FROM charter_processing_artifact
        WHERE revision_id = %s::uuid
          AND artifact_kind = 'PARSED_TEXT'
          AND artifact_id = 'parsed-text-v1'
        """,
        (revision_id,),
    ).fetchone()
    charter_text = (
        str(artifact["text_content"] or "")
        if artifact is not None
        else ""
    )
    return revision_id, charter_text


def _load_recompute_plan_rows(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT plan.province,
               plan.year,
               plan.category,
               plan.batch,
               plan.major_group,
               plan.major_code,
               plan.major_name,
               plan.plan_program_type,
               COALESCE(plan.tuition, catalog.tuition, 0) AS tuition,
               COALESCE(catalog.major_note, '') AS major_note,
               current.revision_id AS data_revision_id
        FROM enrollment_plan plan
        JOIN admission_data_current_revision current
          ON current.province = plan.province
         AND current.application_year = plan.year
         AND current.category = plan.category
         AND current.batch = plan.batch
        LEFT JOIN major catalog ON catalog.id = plan.major_id
        WHERE plan.university_id = %s
          AND plan.year = %s
        ORDER BY plan.province, plan.category, plan.batch,
                 plan.major_group, plan.major_code
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    return [dict(row) for row in rows]


def process_major_class_resolution_recompute_job(
    conn,
    *,
    job: Mapping[str, Any],
    worker_id: str = DEFAULT_RECOMPUTE_WORKER,
) -> dict[str, Any]:
    """Execute one claimed job inside the caller's transaction."""
    claimed_generation = int(job["generation"])
    conn.execute(
        """
        UPDATE major_class_resolution_recompute_job
        SET status = 'RUNNING',
            attempt_count = attempt_count + 1,
            started_at = COALESCE(started_at, clock_timestamp()),
            error_message = '',
            updated_at = clock_timestamp()
        WHERE job_id = %s::uuid
        """,
        (job["job_id"],),
    )
    class_names = _load_recompute_class_names(
        conn,
        university_id=int(job["university_id"]),
        application_year=int(job["application_year"]),
        stored_names=job["affected_class_names"],
    )
    if not class_names:
        raise ValueError("MAJOR_CLASS_RECOMPUTE_CLASSES_REQUIRED")
    source_revision_id, charter_text = _load_recompute_source_revision(
        conn,
        university_id=int(job["university_id"]),
        application_year=int(job["application_year"]),
    )
    plan_rows = _load_recompute_plan_rows(
        conn,
        university_id=int(job["university_id"]),
        application_year=int(job["application_year"]),
    )
    before_row = conn.execute(
        """
        SELECT COUNT(*)::int AS version_count
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
        """,
        (
            int(job["university_id"]),
            int(job["application_year"]),
        ),
    ).fetchone()
    ensure_major_class_resolutions(
        conn,
        university_id=int(job["university_id"]),
        application_year=int(job["application_year"]),
        source_revision_id=source_revision_id,
        charter_text=charter_text,
        class_names=class_names,
        plan_rows=plan_rows,
        created_by=worker_id,
        force_dependency_refresh=True,
    )
    after_row = conn.execute(
        """
        SELECT COUNT(*)::int AS version_count
        FROM major_class_resolution
        WHERE university_id = %s
          AND application_year = %s
        """,
        (
            int(job["university_id"]),
            int(job["application_year"]),
        ),
    ).fetchone()
    new_version_count = max(
        int(after_row["version_count"])
        - int(before_row["version_count"]),
        0,
    )
    requeued_count = requeue_rule_set_projections_for_major_classes(
        conn,
        university_id=int(job["university_id"]),
        application_year=int(job["application_year"]),
        class_names=class_names,
    )
    conn.execute(
        """
        UPDATE major_class_resolution_recompute_job
        SET status = CASE
                WHEN generation = %s THEN 'SUCCEEDED'
                ELSE 'QUEUED'
            END,
            new_version_count = %s,
            requeued_rule_set_count = %s,
            error_message = '',
            completed_at = CASE
                WHEN generation = %s THEN clock_timestamp()
                ELSE NULL
            END,
            updated_at = clock_timestamp()
        WHERE job_id = %s::uuid
        """,
        (
            claimed_generation,
            new_version_count,
            requeued_count,
            claimed_generation,
            job["job_id"],
        ),
    )
    return {
        "recompute_job_id": job["job_id"],
        "university_id": int(job["university_id"]),
        "application_year": int(job["application_year"]),
        "class_names": class_names,
        "new_version_count": new_version_count,
        "requeued_rule_set_count": requeued_count,
    }


def process_major_class_resolution_recompute_jobs_once(
    dsn: str,
    *,
    limit: int = 5,
    worker_id: str = DEFAULT_RECOMPUTE_WORKER,
) -> dict[str, Any]:
    processed: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    if limit <= 0:
        return {
            "processed": 0,
            "results": processed,
            "failures": failures,
        }
    for _ in range(limit):
        with psycopg.connect(
            dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            job = conn.execute(
                """
                SELECT job_id::text, university_id, application_year,
                       status, generation, attempt_count,
                       affected_class_names, affected_provinces,
                       requeued_rule_set_count, last_event_kind
                FROM major_class_resolution_recompute_job
                WHERE status = 'QUEUED'
                ORDER BY updated_at, created_at, job_id
                LIMIT 1
                FOR UPDATE SKIP LOCKED
                """
            ).fetchone()
            if job is None:
                conn.rollback()
                break
            claimed_generation = int(job["generation"])
            try:
                result = process_major_class_resolution_recompute_job(
                    conn,
                    job=job,
                    worker_id=worker_id,
                )
                conn.commit()
                processed.append(result)
            except Exception as error:
                conn.rollback()
                with psycopg.connect(
                    dsn,
                    row_factory=dict_row,
                    autocommit=False,
                ) as failure_conn:
                    failure_conn.execute(
                        """
                        UPDATE major_class_resolution_recompute_job
                        SET status = 'FAILED',
                            error_message = %s,
                            completed_at = clock_timestamp(),
                            updated_at = clock_timestamp()
                        WHERE job_id = %s::uuid
                          AND generation = %s
                        """,
                        (
                            str(error)[:1000],
                            job["job_id"],
                            claimed_generation,
                        ),
                    )
                    failure_conn.commit()
                failures.append(
                    {
                        "recompute_job_id": job["job_id"],
                        "university_id": int(job["university_id"]),
                        "application_year": int(
                            job["application_year"]
                        ),
                        "error": str(error),
                    }
                )
    return {
        "processed": len(processed),
        "results": processed,
        "failures": failures,
    }
