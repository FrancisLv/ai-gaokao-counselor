"""Persistence helpers for evidence-backed major class resolutions."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

from psycopg.types.json import Jsonb

import major_class_resolution
from enrollment_plan_support import resolved_plan_program_type


DEFAULT_CREATED_BY = "rule-extraction-service"
CATALOG_MAJOR_TYPES = frozenset(
    {"BASIC", "SPECIAL", "STATE_CONTROLLED"}
)
DISCOVERY_URL_PATTERN = re.compile(
    r"https?://[^\s，。；、“”<>\"']+",
    re.IGNORECASE,
)
DISCOVERY_LINK_KEYWORDS = (
    "招生专业目录",
    "专业目录",
    "招生专业一览",
    "专业一览",
    "分省分专业",
    "分专业计划",
    "专业计划",
    "招生计划",
    "选科要求",
    "专业设置",
    "本科招生",
    "招生信息",
    "招生网",
    "附件",
)


def _catalog_field(
    value: Mapping[str, Any] | Any,
    key: str,
) -> Any:
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _normalize_catalog_major_type(
    raw_type: Any,
    major_code: str,
) -> str:
    value = str(raw_type or "").strip().upper()
    if not value:
        if major_code.endswith("K"):
            value = "STATE_CONTROLLED"
        elif major_code.endswith("T"):
            value = "SPECIAL"
        else:
            value = "BASIC"
    if value not in CATALOG_MAJOR_TYPES:
        raise ValueError("MAJOR_CATALOG_MAJOR_TYPE_INVALID")
    return value


def _normalized_catalog_classes(
    classes: Sequence[Mapping[str, Any] | Any],
    *,
    coverage_status: str,
) -> list[dict[str, Any]]:
    if not classes:
        raise ValueError("MAJOR_CATALOG_CLASSES_REQUIRED")
    result: list[dict[str, Any]] = []
    seen_class_codes: set[str] = set()
    seen_major_codes: set[str] = set()
    covered_types: set[str] = set()
    for class_order, raw_class in enumerate(classes, start=1):
        class_code = str(
            _catalog_field(raw_class, "class_code") or ""
        ).strip()
        class_name = str(
            _catalog_field(raw_class, "class_name") or ""
        ).strip()
        if not re.fullmatch(r"\d{4}", class_code):
            raise ValueError("MAJOR_CATALOG_CLASS_CODE_INVALID")
        if not class_name:
            raise ValueError("MAJOR_CATALOG_CLASS_NAME_REQUIRED")
        if class_code in seen_class_codes:
            raise ValueError("MAJOR_CATALOG_CLASS_CODE_DUPLICATE")
        seen_class_codes.add(class_code)
        raw_members = list(
            _catalog_field(raw_class, "members") or []
        )
        if not raw_members and coverage_status == "COMPLETE":
            raise ValueError("MAJOR_CATALOG_CLASS_MEMBERS_REQUIRED")
        members: list[dict[str, Any]] = []
        for member_order, raw_member in enumerate(raw_members, start=1):
            major_code = str(
                _catalog_field(raw_member, "major_code") or ""
            ).strip()
            major_name = str(
                _catalog_field(raw_member, "major_name") or ""
            ).strip()
            if not re.fullmatch(r"\d{6,7}[A-Z]{0,2}", major_code):
                raise ValueError("MAJOR_CATALOG_MAJOR_CODE_INVALID")
            if major_code[:4] != class_code:
                raise ValueError("MAJOR_CATALOG_MAJOR_CLASS_MISMATCH")
            if not major_name:
                raise ValueError("MAJOR_CATALOG_MAJOR_NAME_REQUIRED")
            if major_code in seen_major_codes:
                raise ValueError("MAJOR_CATALOG_MAJOR_CODE_DUPLICATE")
            seen_major_codes.add(major_code)
            major_type = _normalize_catalog_major_type(
                _catalog_field(raw_member, "major_type"),
                major_code,
            )
            covered_types.add(major_type)
            members.append(
                {
                    "major_code": major_code,
                    "major_name": major_name,
                    "major_type": major_type,
                    "member_order": member_order,
                }
            )
        result.append(
            {
                "class_code": class_code,
                "class_name": class_name,
                "class_order": class_order,
                "members": members,
            }
        )
    if (
        coverage_status == "COMPLETE"
        and covered_types != CATALOG_MAJOR_TYPES
    ):
        raise ValueError("MAJOR_CATALOG_MAJOR_TYPES_INCOMPLETE")
    return result


def normalize_major_catalog_import(
    *,
    catalog_version: str,
    effective_year: int,
    source_uri: str,
    coverage_status: str = "COMPLETE",
    classes: Sequence[Mapping[str, Any] | Any],
) -> dict[str, Any]:
    version = str(catalog_version or "").strip()
    source = str(source_uri or "").strip()
    coverage = str(coverage_status or "").strip().upper()
    year = int(effective_year or 0)
    if not version:
        raise ValueError("MAJOR_CATALOG_VERSION_REQUIRED")
    if year <= 0:
        raise ValueError("MAJOR_CATALOG_EFFECTIVE_YEAR_INVALID")
    if not source:
        raise ValueError("MAJOR_CATALOG_SOURCE_REQUIRED")
    if coverage not in {"PARTIAL", "COMPLETE"}:
        raise ValueError("MAJOR_CATALOG_COVERAGE_INVALID")
    normalized_classes = _normalized_catalog_classes(
        classes,
        coverage_status=coverage,
    )
    content_sha256 = _sha256_json(
        {
            "schema": "major-catalog-import-v1",
            "catalog_version": version,
            "effective_year": year,
            "source_uri": source,
            "coverage_status": coverage,
            "classes": normalized_classes,
        }
    )
    return {
        "catalog_version": version,
        "effective_year": year,
        "source_uri": source,
        "content_sha256": content_sha256,
        "coverage_status": coverage,
        "classes": normalized_classes,
    }


def import_major_catalog_version(
    conn,
    *,
    catalog_version: str,
    effective_year: int,
    source_uri: str,
    coverage_status: str = "COMPLETE",
    classes: Sequence[Mapping[str, Any] | Any],
) -> major_class_resolution.NationalCatalog:
    payload = normalize_major_catalog_import(
        catalog_version=catalog_version,
        effective_year=effective_year,
        source_uri=source_uri,
        coverage_status=coverage_status,
        classes=classes,
    )
    version = str(payload["catalog_version"])
    year = int(payload["effective_year"])
    source = str(payload["source_uri"])
    coverage = str(payload["coverage_status"])
    content_sha256 = str(payload["content_sha256"])
    normalized_classes = list(payload["classes"])
    if conn.execute(
        """
        SELECT 1
        FROM major_catalog_version
        WHERE catalog_version = %s
        """,
        (version,),
    ).fetchone():
        raise ValueError("MAJOR_CATALOG_VERSION_EXISTS")
    conn.execute(
        """
        INSERT INTO major_catalog_version (
            catalog_version, effective_year, source_uri,
            content_sha256, coverage_status, is_sealed
        ) VALUES (%s, %s, %s, %s, %s, FALSE)
        """,
        (version, year, source, content_sha256, coverage),
    )
    for class_item in normalized_classes:
        conn.execute(
            """
            INSERT INTO major_catalog_class (
                catalog_version, class_code, class_name, class_order
            ) VALUES (%s, %s, %s, %s)
            """,
            (
                version,
                class_item["class_code"],
                class_item["class_name"],
                class_item["class_order"],
            ),
        )
        for member in class_item["members"]:
            conn.execute(
                """
                INSERT INTO major_catalog_major (
                    catalog_version, class_code, major_code,
                    major_name, major_type, member_order
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    version,
                    class_item["class_code"],
                    member["major_code"],
                    member["major_name"],
                    member["major_type"],
                    member["member_order"],
                ),
            )
    conn.execute(
        """
        UPDATE major_catalog_version
        SET is_sealed = TRUE
        WHERE catalog_version = %s
          AND is_sealed = FALSE
        """,
        (version,),
    )
    _enqueue_major_catalog_dependency_changes(
        conn,
        catalog_version=version,
        content_sha256=content_sha256,
        effective_year=year,
        class_names=[
            str(item["class_name"])
            for item in normalized_classes
        ],
    )
    return load_national_catalog_version(conn, version)


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _canonical_plan_dependency_rows(
    plan_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in plan_rows:
        if not isinstance(row, Mapping):
            continue
        normalized.append(
            {
                "province": str(row.get("province") or "").strip(),
                "application_year": int(
                    row.get("year")
                    or row.get("application_year")
                    or 0
                ),
                "category": str(row.get("category") or "").strip(),
                "batch": str(row.get("batch") or "").strip(),
                "major_group": str(
                    row.get("major_group") or ""
                ).strip(),
                "major_code": str(
                    row.get("major_code") or ""
                ).strip(),
                "major_name": str(
                    row.get("major_name") or ""
                ).strip(),
                "plan_program_type": resolved_plan_program_type(row),
                "major_note": str(row.get("major_note") or "").strip(),
                "data_revision_id": str(
                    row.get("data_revision_id") or ""
                ).strip(),
            }
        )
    normalized.sort(
        key=lambda item: json.dumps(
            item,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    return normalized


def _resolution_dependency_record(
    *,
    university_id: int,
    definition_key: str,
    item: major_class_resolution.MajorClassResolution,
    evidence: Sequence[Mapping[str, Any]],
    catalog_version: str,
    catalog_content_sha256: str,
    plan_rows: Sequence[Mapping[str, Any]],
    base_payload: Mapping[str, Any] | None = None,
    decision: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    evidence_payload = [
        dict(entry)
        for entry in (evidence or item.evidence)
        if isinstance(entry, Mapping)
    ]
    evidence_sha256 = _sha256_json(evidence_payload)
    member_names = list(item.member_major_names)
    member_set_sha256 = _sha256_json(
        sorted(set(str(name) for name in member_names))
    )
    scope_payload = dict(item.definition_scope or {})
    scope_sha256 = _sha256_json(scope_payload)
    base_upstream = (
        dict(base_payload.get("upstream"))
        if isinstance(base_payload, Mapping)
        and isinstance(base_payload.get("upstream"), Mapping)
        else None
    )
    if base_upstream is not None:
        upstream = base_upstream
        plan_revision_ids = list(
            upstream.get("plan_revision_ids") or []
        )
        plan_snapshot_sha256 = str(
            upstream.get("plan_snapshot_sha256") or ""
        )
        official_snapshot_ids = list(
            upstream.get("official_snapshot_ids") or []
        )
        official_snapshot_sha256s = list(
            upstream.get("official_snapshot_sha256s") or []
        )
        official_run_ids = list(
            upstream.get("official_extraction_run_ids") or []
        )
        resolved_catalog_version = str(
            upstream.get("catalog_version") or catalog_version or ""
        )
        resolved_catalog_sha256 = str(
            upstream.get("catalog_content_sha256")
            or catalog_content_sha256
            or ""
        )
    else:
        plan_payload = _canonical_plan_dependency_rows(plan_rows)
        plan_revision_ids = sorted(
            {
                str(row["data_revision_id"])
                for row in plan_payload
                if row["data_revision_id"]
            }
        )
        plan_snapshot_sha256 = _sha256_json(plan_payload)
        snapshot_ids: set[str] = set()
        snapshot_hashes: set[str] = set()
        run_ids: set[str] = set()
        if item.source_snapshot_id:
            snapshot_ids.add(str(item.source_snapshot_id))
        if item.source_extraction_run_id:
            run_ids.add(str(item.source_extraction_run_id))
        for entry in evidence_payload:
            snapshot_id = str(
                entry.get("snapshot_id") or ""
            ).strip()
            content_sha256 = str(
                entry.get("content_sha256") or ""
            ).strip()
            run_id = str(entry.get("run_id") or "").strip()
            if snapshot_id:
                snapshot_ids.add(snapshot_id)
            if re.fullmatch(r"[0-9a-f]{64}", content_sha256):
                snapshot_hashes.add(content_sha256)
            if run_id:
                run_ids.add(run_id)
        official_snapshot_ids = sorted(snapshot_ids)
        official_snapshot_sha256s = sorted(snapshot_hashes)
        official_run_ids = sorted(run_ids)
        resolved_catalog_version = str(
            item.catalog_version or catalog_version or ""
        ).strip()
        resolved_catalog_sha256 = str(
            catalog_content_sha256 or ""
        ).strip()
        upstream = {
            "version": "major-class-definition-upstream-v1",
            "university_id": int(university_id),
            "definition_key": str(definition_key or ""),
            "normalized_class_name": str(
                item.normalized_class_name or ""
            ),
            "status": str(item.status or ""),
            "source_type": str(item.source_type or ""),
            "source_version": str(item.source_version or ""),
            "catalog_version": resolved_catalog_version,
            "catalog_content_sha256": resolved_catalog_sha256,
            "official_snapshot_ids": official_snapshot_ids,
            "official_snapshot_sha256s": official_snapshot_sha256s,
            "official_extraction_run_ids": official_run_ids,
            "plan_revision_ids": plan_revision_ids,
            "plan_snapshot_sha256": plan_snapshot_sha256,
            "definition_scope": scope_payload,
            "definition_scope_sha256": scope_sha256,
            "member_major_names": member_names,
            "member_set_sha256": member_set_sha256,
            "evidence_sha256": evidence_sha256,
        }
    if not re.fullmatch(r"[0-9a-f]{64}", plan_snapshot_sha256):
        plan_snapshot_sha256 = _sha256_json([])
    upstream_hash = _sha256_json(upstream)
    manual_payload: dict[str, Any] = {}
    if decision:
        manual_payload = {
            **dict(decision),
            "status": str(item.status or ""),
            "member_major_names": member_names,
            "member_set_sha256": member_set_sha256,
            "evidence_sha256": evidence_sha256,
            "definition_scope_sha256": scope_sha256,
        }
    decision_sha256 = (
        _sha256_json(manual_payload) if manual_payload else ""
    )
    dependency_sha256 = (
        upstream_hash
        if not decision_sha256
        else _sha256_json(
            {
                "upstream_sha256": upstream_hash,
                "decision_sha256": decision_sha256,
            }
        )
    )
    payload = {
        "version": "major-class-definition-dependency-v1",
        "upstream": upstream,
    }
    if (
        isinstance(base_payload, Mapping)
        and bool(base_payload.get("legacy_backfill"))
    ):
        payload["legacy_backfill"] = True
    if manual_payload:
        payload["manual"] = manual_payload
    return {
        "dependency_payload": payload,
        "dependency_sha256": dependency_sha256,
        "upstream_dependency_sha256": upstream_hash,
        "decision_sha256": decision_sha256,
        "catalog_version": resolved_catalog_version,
        "catalog_content_sha256": resolved_catalog_sha256,
        "official_snapshot_ids": official_snapshot_ids,
        "official_snapshot_sha256s": official_snapshot_sha256s,
        "official_extraction_run_ids": official_run_ids,
        "plan_revision_ids": plan_revision_ids,
        "plan_snapshot_sha256": plan_snapshot_sha256,
        "definition_scope": scope_payload,
        "definition_scope_sha256": scope_sha256,
        "member_major_names": member_names,
        "member_set_sha256": member_set_sha256,
        "evidence_sha256": evidence_sha256,
    }


def _persist_definition_dependency(
    conn,
    *,
    resolution_id: str,
    university_id: int,
    application_year: int,
    definition_key: str,
    item: major_class_resolution.MajorClassResolution,
    record: Mapping[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO major_class_definition_dependency (
            resolution_id, university_id, application_year,
            definition_key, normalized_class_name,
            definition_scope, definition_scope_sha256,
            catalog_version, catalog_content_sha256,
            official_snapshot_ids, official_snapshot_sha256s,
            official_extraction_run_ids,
            plan_revision_ids, plan_snapshot_sha256,
            member_major_names, member_set_sha256,
            evidence_sha256, upstream_dependency_sha256,
            decision_sha256, dependency_sha256,
            dependency_payload
        ) VALUES (
            %s::uuid, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s
        )
        ON CONFLICT (resolution_id) DO NOTHING
        """,
        (
            resolution_id,
            int(university_id),
            int(application_year),
            str(definition_key or ""),
            str(item.normalized_class_name or ""),
            Jsonb(dict(record["definition_scope"])),
            str(record["definition_scope_sha256"]),
            str(record["catalog_version"]),
            str(record["catalog_content_sha256"]),
            list(record["official_snapshot_ids"]),
            list(record["official_snapshot_sha256s"]),
            list(record["official_extraction_run_ids"]),
            list(record["plan_revision_ids"]),
            str(record["plan_snapshot_sha256"]),
            list(record["member_major_names"]),
            str(record["member_set_sha256"]),
            str(record["evidence_sha256"]),
            str(record["upstream_dependency_sha256"]),
            str(record["decision_sha256"]),
            str(record["dependency_sha256"]),
            Jsonb(record["dependency_payload"]),
        ),
    )


def load_national_catalog_version(
    conn,
    catalog_version: str,
) -> major_class_resolution.NationalCatalog:
    version = conn.execute(
        """
        SELECT catalog_version, effective_year, source_uri,
               content_sha256, coverage_status
        FROM major_catalog_version
        WHERE catalog_version = %s
        """,
        (catalog_version,),
    ).fetchone()
    if version is None:
        raise ValueError("MAJOR_CATALOG_VERSION_NOT_FOUND")
    class_rows = conn.execute(
        """
        SELECT class_code, class_name
        FROM major_catalog_class
        WHERE catalog_version = %s
        ORDER BY class_order, class_code
        """,
        (catalog_version,),
    ).fetchall()
    major_rows = conn.execute(
        """
        SELECT class_code, major_code, major_name,
               major_type, member_order
        FROM major_catalog_major
        WHERE catalog_version = %s
        ORDER BY class_code, member_order, major_code
        """,
        (catalog_version,),
    ).fetchall()
    members_by_class: dict[str, list[major_class_resolution.NationalCatalogMajor]] = {}
    for row in major_rows:
        members_by_class.setdefault(str(row["class_code"]), []).append(
            major_class_resolution.NationalCatalogMajor(
                major_code=str(row["major_code"]),
                major_name=str(row["major_name"]),
                major_type=str(row["major_type"]),
                member_order=int(row["member_order"]),
            )
        )
    return major_class_resolution.NationalCatalog(
        catalog_version=str(version["catalog_version"]),
        effective_year=int(version["effective_year"]),
        source_uri=str(version["source_uri"]),
        content_sha256=str(version["content_sha256"]),
        coverage_status=str(version["coverage_status"]),
        classes=tuple(
            major_class_resolution.NationalCatalogClass(
                class_code=str(row["class_code"]),
                class_name=str(row["class_name"]),
                members=tuple(
                    members_by_class.get(str(row["class_code"]), [])
                ),
            )
            for row in class_rows
        ),
    )


def load_national_catalog(
    conn,
    application_year: int,
) -> major_class_resolution.NationalCatalog | None:
    version = conn.execute(
        """
        SELECT catalog_version
        FROM major_catalog_version
        WHERE effective_year <= %s
          AND is_sealed
        ORDER BY effective_year DESC, created_at DESC, catalog_version DESC
        LIMIT 1
        """,
        (int(application_year),),
    ).fetchone()
    if version is None:
        return None
    return load_national_catalog_version(
        conn,
        str(version["catalog_version"]),
    )


def load_catalog_classes(
    conn,
    application_year: int,
) -> tuple[str, dict[str, str]]:
    catalog = load_national_catalog(conn, application_year)
    if catalog is None:
        return "", {}
    return catalog.catalog_version, {
        item.class_code: item.class_name for item in catalog.classes
    }


def load_current_major_class_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> dict[
    str,
    list[major_class_resolution.MajorClassResolution],
]:
    rows = conn.execute(
        """
        WITH ranked AS (
            SELECT resolution.*,
                   ROW_NUMBER() OVER (
                       PARTITION BY university_id,
                                    application_year,
                                    definition_key
                       ORDER BY version DESC, created_at DESC
                   ) AS current_rank
            FROM major_class_resolution resolution
            WHERE resolution.university_id = %s
              AND resolution.application_year = %s
        )
        SELECT resolution.resolution_id::text,
               resolution.source_class_name,
               resolution.normalized_class_name,
               resolution.status,
               COALESCE(resolution.standard_class_code, '')
                   AS standard_class_code,
               resolution.standard_class_name,
               resolution.member_major_names,
               resolution.member_majors,
               resolution.evidence,
               resolution.evidence_summary,
               resolution.confirmed_by,
               resolution.resolution_scope_key,
               COALESCE(resolution.catalog_version, '')
                   AS catalog_version,
               COALESCE(catalog.source_uri, '') AS catalog_source_uri,
               COALESCE(catalog.content_sha256, '')
                   AS catalog_content_sha256,
               COALESCE(catalog.coverage_status, '')
                   AS catalog_coverage_status,
               resolution.definition_key,
               resolution.definition_scope,
               resolution.source_type,
               resolution.source_version,
               resolution.input_sha256,
               COALESCE(resolution.source_snapshot_id::text, '')
                   AS source_snapshot_id,
               COALESCE(
                   resolution.source_extraction_run_id::text,
                   ''
               ) AS source_extraction_run_id,
               COALESCE(dependency.dependency_sha256::text, '')
                   AS dependency_sha256,
               COALESCE(
                   dependency.upstream_dependency_sha256::text,
                   ''
               ) AS upstream_dependency_sha256,
               COALESCE(
                   (
                       dependency.dependency_payload
                       ->>'legacy_backfill'
                   )::boolean,
                   FALSE
               ) AS dependency_legacy_backfill
        FROM ranked resolution
        LEFT JOIN major_catalog_version catalog
          ON catalog.catalog_version = resolution.catalog_version
        LEFT JOIN major_class_definition_dependency dependency
          ON dependency.resolution_id = resolution.resolution_id
        WHERE resolution.current_rank = 1
        ORDER BY resolution.normalized_class_name,
                 resolution.definition_key,
                 resolution.created_at
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result: dict[
        str,
        list[major_class_resolution.MajorClassResolution],
    ] = {}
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
            catalog_version=str(row["catalog_version"] or ""),
            catalog_source_uri=str(row["catalog_source_uri"] or ""),
            catalog_content_sha256=str(
                row["catalog_content_sha256"] or ""
            ),
            catalog_coverage_status=str(
                row["catalog_coverage_status"] or ""
            ),
            member_majors=[
                dict(member)
                for member in (row["member_majors"] or [])
                if isinstance(member, Mapping)
            ],
            definition_key=str(row["definition_key"] or ""),
            definition_scope=dict(row["definition_scope"] or {}),
            source_type=str(row["source_type"] or ""),
            source_version=str(row["source_version"] or ""),
            input_sha256=str(row["input_sha256"] or ""),
            source_snapshot_id=str(
                row["source_snapshot_id"] or ""
            ),
            source_extraction_run_id=str(
                row["source_extraction_run_id"] or ""
            ),
            dependency_sha256=str(
                row["dependency_sha256"] or ""
            ),
            upstream_dependency_sha256=str(
                row["upstream_dependency_sha256"] or ""
            ),
            dependency_legacy_backfill=bool(
                row["dependency_legacy_backfill"]
            ),
            evidence=[
                dict(item)
                for item in (row["evidence"] or [])
                if isinstance(item, Mapping)
            ],
        )
        result.setdefault(item.normalized_class_name, []).append(item)
    return result


def load_school_major_directory_candidates(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> list[major_class_resolution.SchoolDirectoryCandidate]:
    rows = conn.execute(
        """
        WITH active_snapshots AS (
            SELECT snapshot.*,
                   ROW_NUMBER() OVER (
                       PARTITION BY snapshot.university_id,
                                    snapshot.application_year,
                                    snapshot.source_url
                       ORDER BY snapshot.fetched_at DESC,
                                snapshot.created_at DESC,
                                snapshot.snapshot_id DESC
                   ) AS snapshot_rank
            FROM school_major_directory_snapshot snapshot
            WHERE snapshot.university_id = %s
              AND snapshot.application_year = %s
        ),
        ranked AS (
            SELECT run.run_id,
                   run.snapshot_id,
                   run.extraction_method,
                   run.parser_version,
                   run.candidates,
                   run.issues,
                   snapshot.source_url,
                   snapshot.source_version,
                   snapshot.content_sha256,
                   ROW_NUMBER() OVER (
                       PARTITION BY run.snapshot_id,
                                    run.extraction_method
                       ORDER BY run.created_at DESC,
                                run.run_id DESC
                   ) AS run_rank
            FROM school_major_directory_extraction_run run
            JOIN active_snapshots snapshot
              ON snapshot.snapshot_id = run.snapshot_id
            WHERE snapshot.snapshot_rank = 1
              AND run.status IN ('PARSED', 'NEEDS_REVIEW')
        )
        SELECT run_id::text,
               snapshot_id::text,
               extraction_method,
               parser_version,
               candidates,
               issues,
               source_url,
               source_version,
               content_sha256::text
        FROM ranked
        WHERE run_rank = 1
        ORDER BY snapshot_id,
                 extraction_method,
                 run_id
        """,
        (int(university_id), int(application_year)),
    ).fetchall()
    result: list[
        major_class_resolution.SchoolDirectoryCandidate
    ] = []
    for row in rows:
        run_issues = [
            dict(issue)
            for issue in (row["issues"] or [])
            if isinstance(issue, Mapping)
        ]
        for raw_candidate in row["candidates"] or []:
            if not isinstance(raw_candidate, Mapping):
                continue
            class_name = str(
                raw_candidate.get("class_name") or ""
            ).strip()
            normalized_class_name = str(
                raw_candidate.get("normalized_class_name") or ""
            ).strip()
            normalized_class_name = (
                major_class_resolution.canonical_major_name(
                    normalized_class_name or class_name
                )
            )
            if not normalized_class_name:
                continue
            members: list[
                major_class_resolution.SchoolDirectoryMember
            ] = []
            for raw_member in raw_candidate.get("members") or []:
                if not isinstance(raw_member, Mapping):
                    continue
                school_name = str(
                    raw_member.get("school_major_name") or ""
                ).strip()
                if not school_name:
                    continue
                members.append(
                    major_class_resolution.SchoolDirectoryMember(
                        national_major_code=str(
                            raw_member.get("national_major_code")
                            or ""
                        ).strip(),
                        school_major_name=school_name,
                        base_major_name=str(
                            raw_member.get("base_major_name") or ""
                        ).strip(),
                    )
                )
            candidate_issues = [
                issue
                for issue in run_issues
                if (
                    not str(issue.get("class_name") or "").strip()
                    or major_class_resolution.canonical_major_name(
                        issue.get("class_name")
                    )
                    == normalized_class_name
                )
            ]
            result.append(
                major_class_resolution.SchoolDirectoryCandidate(
                    snapshot_id=str(row["snapshot_id"]),
                    run_id=str(row["run_id"]),
                    source_url=str(row["source_url"] or ""),
                    source_version=str(
                        row["source_version"] or ""
                    ),
                    content_sha256=str(
                        row["content_sha256"] or ""
                    ),
                    parser_version=str(
                        row["parser_version"] or ""
                    ),
                    extraction_method=str(
                        row["extraction_method"] or ""
                    ),
                    class_name=class_name,
                    normalized_class_name=normalized_class_name,
                    complete=bool(
                        raw_candidate.get("complete")
                    ),
                    members=tuple(members),
                    evidence=tuple(
                        dict(item)
                        for item in (
                            raw_candidate.get("evidence") or []
                        )
                        if isinstance(item, Mapping)
                    ),
                    issues=tuple(candidate_issues),
                )
            )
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
    catalog_content_sha256: str = "",
    plan_rows: Sequence[Mapping[str, Any]] = (),
    base_dependency_payload: Mapping[str, Any] | None = None,
    decision: Mapping[str, Any] | None = None,
    definition_scope: Mapping[str, Any] | None = None,
    confirmed_by: str = "",
    decision_note: str = "",
    action: str = "GENERATED",
    idempotency_key: str = "",
) -> tuple[str, str]:
    definition_key = (
        str(item.definition_key or "").strip()
        or major_class_resolution.school_definition_key(
            university_id=university_id,
            application_year=application_year,
            normalized_class_name=item.normalized_class_name,
            definition_scope=definition_scope,
        )
    )
    version_row = conn.execute(
        """
        SELECT COALESCE(MAX(version), 0) + 1 AS next_version
        FROM major_class_resolution
        WHERE definition_key = %s
        """,
        (definition_key,),
    ).fetchone()
    version = int(version_row["next_version"])
    previous = conn.execute(
        """
        SELECT resolution_id::text
        FROM major_class_resolution
        WHERE definition_key = %s
        ORDER BY version DESC
        LIMIT 1
        """,
        (definition_key,),
    ).fetchone()
    evidence_payload = list(evidence or item.evidence)
    resolved_catalog_version = (
        str(item.catalog_version or "").strip() or None
        if str(item.standard_class_code or "").strip()
        else None
    )
    scope_payload = dict(item.definition_scope or definition_scope or {})
    member_majors_payload = [
        dict(member) for member in item.member_majors
    ]
    source_type = str(item.source_type or "LEGACY")
    source_version = str(
        item.source_version or catalog_version or ""
    )
    dependency_record = _resolution_dependency_record(
        university_id=university_id,
        definition_key=definition_key,
        item=item,
        evidence=evidence_payload,
        catalog_version=catalog_version,
        catalog_content_sha256=catalog_content_sha256,
        plan_rows=plan_rows,
        base_payload=base_dependency_payload,
        decision=decision,
    )
    input_sha256 = str(dependency_record["dependency_sha256"])
    row = conn.execute(
        """
        INSERT INTO major_class_resolution (
            university_id, application_year, source_revision_id,
            source_class_name, normalized_class_name, status,
            catalog_version, standard_class_code, standard_class_name,
            member_major_names, evidence, evidence_summary,
            evidence_sha256, resolution_scope_key, version,
            supersedes_resolution_id, created_by, confirmed_by,
            confirmed_at, decision_note, definition_key,
            definition_scope, member_majors, source_type,
            source_version, input_sha256,
            source_snapshot_id, source_extraction_run_id
        ) VALUES (
            %s, %s, %s::uuid, %s, %s, %s, %s, NULLIF(%s, ''),
            %s, %s, %s, %s, %s, %s, %s, NULLIF(%s, '')::uuid,
            %s, %s,
            CASE WHEN %s = '' THEN NULL ELSE clock_timestamp() END,
            %s, %s, %s, %s, %s, %s, %s,
            NULLIF(%s, '')::uuid, NULLIF(%s, '')::uuid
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
            definition_key,
            Jsonb(scope_payload),
            Jsonb(member_majors_payload),
            source_type,
            source_version,
            input_sha256,
            str(item.source_snapshot_id or "").strip(),
            str(item.source_extraction_run_id or "").strip(),
        ),
    ).fetchone()
    resolution_id = str(row["resolution_id"])
    _persist_definition_dependency(
        conn,
        resolution_id=resolution_id,
        university_id=university_id,
        application_year=application_year,
        definition_key=definition_key,
        item=item,
        record=dependency_record,
    )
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
    return resolution_id, input_sha256


def _normalized_discovery_url(value: Any) -> str:
    raw = str(value or "").strip().rstrip(
        ".,;:!?)]}，。；：！？）】"
    )
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        return ""
    if not parsed.hostname:
        return ""
    return parsed._replace(fragment="").geturl()


def _ordered_unique_strings(values: Sequence[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def major_category_discovery_source_candidates(
    conn,
    *,
    university_id: int,
    source_revision_id: str,
    charter_text: str,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    def append(url: Any, origin: str, explicit: bool) -> None:
        normalized = _normalized_discovery_url(url)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        candidates.append(
            {
                "url": normalized,
                "origin": origin,
                "explicit": explicit,
            }
        )

    text = str(charter_text or "")
    charter_link_count = 0
    for match in DISCOVERY_URL_PATTERN.finditer(text):
        if charter_link_count >= 12:
            break
        context_start = max(0, match.start() - 80)
        context_end = min(len(text), match.end() + 80)
        context = text[context_start:context_end]
        if not any(
            keyword in context
            for keyword in DISCOVERY_LINK_KEYWORDS
        ):
            continue
        append(match.group(0), "CHARTER_LINK", True)
        charter_link_count += 1

    revision_id = str(source_revision_id or "").strip()
    revision_urls: list[str] = []
    if revision_id:
        row = conn.execute(
            """
            SELECT COALESCE(source_uri, '') AS source_uri,
                   COALESCE(acquired_from_uri, '') AS acquired_from_uri
            FROM charter_revision
            WHERE revision_id = %s::uuid
            """,
            (revision_id,),
        ).fetchone()
        if row is not None:
            revision_urls = [
                str(row["source_uri"] or ""),
                str(row["acquired_from_uri"] or ""),
            ]
    for url in revision_urls:
        append(url, "CHARTER_SOURCE", False)

    university = conn.execute(
        """
        SELECT COALESCE(website, '') AS website
        FROM university
        WHERE id = %s
        """,
        (int(university_id),),
    ).fetchone()
    if university is not None:
        append(
            university["website"],
            "SCHOOL_WEBSITE",
            False,
        )
    return candidates


def _successful_school_directory_snapshot(
    conn,
    *,
    university_id: int,
    application_year: int,
) -> Mapping[str, Any] | None:
    return conn.execute(
        """
        SELECT snapshot.snapshot_id::text,
               run.run_id::text,
               snapshot.source_kind,
               run.candidates
        FROM school_major_directory_snapshot snapshot
        JOIN school_major_directory_extraction_run run
          ON run.snapshot_id = snapshot.snapshot_id
        WHERE snapshot.university_id = %s
          AND snapshot.application_year = %s
          AND run.status IN ('PARSED', 'NEEDS_REVIEW')
          AND jsonb_array_length(run.candidates) > 0
        ORDER BY snapshot.fetched_at DESC,
                 snapshot.created_at DESC,
                 run.created_at DESC,
                 run.run_id DESC
        LIMIT 1
        """,
        (int(university_id), int(application_year)),
    ).fetchone()


def _snapshot_resolves_any_target(
    snapshot: Mapping[str, Any],
    target_class_names: Sequence[str],
) -> bool:
    targets = {
        major_class_resolution.canonical_major_name(name)
        for name in target_class_names
    }
    for candidate in snapshot.get("candidates") or []:
        if not isinstance(candidate, Mapping) or not candidate.get(
            "complete"
        ):
            continue
        normalized = major_class_resolution.canonical_major_name(
            candidate.get("normalized_class_name")
            or candidate.get("class_name")
        )
        if normalized and normalized in targets:
            return True
    return False


def enqueue_major_category_discovery_job(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    trigger_class_names: Sequence[str],
    charter_text: str,
    created_by: str = DEFAULT_CREATED_BY,
) -> str | None:
    names = _ordered_unique_strings(
        [
            normalized
            for raw in trigger_class_names
            if (
                normalized := major_class_resolution.canonical_major_name(
                    raw
                )
            )
        ]
    )
    if not names:
        return None

    existing = conn.execute(
        """
        SELECT job_id::text, status, trigger_class_names,
               source_candidates, last_error_code,
               COALESCE(snapshot_id::text, '') AS snapshot_id
        FROM major_category_discovery_job
        WHERE university_id = %s
          AND application_year = %s
        FOR UPDATE
        """,
        (int(university_id), int(application_year)),
    ).fetchone()
    source_candidates = major_category_discovery_source_candidates(
        conn,
        university_id=university_id,
        source_revision_id=source_revision_id,
        charter_text=charter_text,
    )
    successful = _successful_school_directory_snapshot(
        conn,
        university_id=university_id,
        application_year=application_year,
    )
    if successful is not None:
        resolution_mode = (
            "MANUAL_UPLOAD"
            if str(successful["source_kind"] or "")
            == "MANUAL_UPLOAD"
            else "AUTO_DISCOVERY"
        )
        if _snapshot_resolves_any_target(successful, names):
            if (
                existing is not None
                and str(existing["status"]) != "RUNNING"
                and str(existing["status"]) != "SUCCEEDED"
            ):
                conn.execute(
                    """
                    UPDATE major_category_discovery_job
                    SET status = 'SUCCEEDED',
                        progress_stage = 'COMPLETED',
                        progress_detail = '复用已有成功的官方目录快照',
                        last_error_kind = '',
                        last_error_code = '',
                        error_message = '',
                        snapshot_id = %s::uuid,
                        extraction_run_id = %s::uuid,
                        resolution_mode = %s,
                        next_attempt_at = NULL,
                        lease_owner = '',
                        lease_epoch = lease_epoch + 1,
                        lease_expires_at = NULL,
                        heartbeat_at = NULL,
                        deadline_at = NULL,
                        completed_at = clock_timestamp(),
                        updated_by = %s,
                        updated_at = clock_timestamp()
                    WHERE job_id = %s::uuid
                    """,
                    (
                        str(successful["snapshot_id"]),
                        str(successful["run_id"]),
                        resolution_mode,
                        str(created_by or DEFAULT_CREATED_BY),
                        str(existing["job_id"]),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO major_category_discovery_job_event (
                        job_id, action, actor_id, note,
                        idempotency_key
                    ) VALUES (
                        %s::uuid, 'AUTO_SUCCEEDED', %s, %s, %s
                    )
                    ON CONFLICT (job_id, idempotency_key) DO NOTHING
                    """,
                    (
                        str(existing["job_id"]),
                        str(created_by or DEFAULT_CREATED_BY),
                        "复用已有成功的官方目录快照",
                        "reused:"
                        + str(successful["snapshot_id"])
                        + ":"
                        + str(successful["run_id"]),
                    ),
                )
            return str(existing["job_id"]) if existing is not None else None
        detail = (
            "已有成功官方目录快照未覆盖目标类别，需人工补充官方材料"
        )
        if existing is not None:
            if (
                str(existing["status"]) == "NEEDS_MATERIAL"
                and str(existing["last_error_code"])
                == "EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES"
                and str(existing["snapshot_id"])
                == str(successful["snapshot_id"])
            ):
                merged_names = _ordered_unique_strings(
                    [
                        *list(existing["trigger_class_names"] or []),
                        *names,
                    ]
                )
                if merged_names != list(
                    existing["trigger_class_names"] or []
                ):
                    conn.execute(
                        """
                        UPDATE major_category_discovery_job
                        SET trigger_class_names = %s,
                            updated_by = %s,
                            updated_at = clock_timestamp()
                        WHERE job_id = %s::uuid
                        """,
                        (
                            merged_names,
                            str(created_by or DEFAULT_CREATED_BY),
                            str(existing["job_id"]),
                        ),
                    )
                return str(existing["job_id"])
            if str(existing["status"]) not in {"RUNNING", "SUCCEEDED"}:
                conn.execute(
                    """
                    UPDATE major_category_discovery_job
                    SET status = 'NEEDS_MATERIAL',
                        progress_stage = 'NEEDS_MATERIAL',
                        progress_detail = %s,
                        last_error_kind = 'PARSE',
                        last_error_code =
                            'EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES',
                        error_message = %s,
                        snapshot_id = %s::uuid,
                        extraction_run_id = %s::uuid,
                        resolution_mode = %s,
                        result_json = %s,
                        next_attempt_at = NULL,
                        lease_owner = '',
                        lease_epoch = lease_epoch + 1,
                        lease_expires_at = NULL,
                        heartbeat_at = NULL,
                        deadline_at = NULL,
                        completed_at = clock_timestamp(),
                        updated_by = %s,
                        updated_at = clock_timestamp()
                    WHERE job_id = %s::uuid
                    """,
                    (
                        detail,
                        detail,
                        str(successful["snapshot_id"]),
                        str(successful["run_id"]),
                        resolution_mode,
                        Jsonb(
                            {
                                "reason": (
                                    "EXISTING_SNAPSHOT_MISSING_"
                                    "TARGET_CLASSES"
                                ),
                                "missing_target_classes": names,
                            }
                        ),
                        str(created_by or DEFAULT_CREATED_BY),
                        str(existing["job_id"]),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO major_category_discovery_job_event (
                        job_id, action, actor_id, note,
                        idempotency_key
                    ) VALUES (
                        %s::uuid, 'AUTO_NEEDS_MATERIAL', %s, %s, %s
                    )
                    ON CONFLICT (job_id, idempotency_key) DO NOTHING
                    """,
                    (
                        str(existing["job_id"]),
                        str(created_by or DEFAULT_CREATED_BY),
                        detail,
                        "existing-snapshot-missing:"
                        + str(existing["job_id"])
                        + ":"
                        + ",".join(names),
                    ),
                )
            return str(existing["job_id"])
        row = conn.execute(
            """
            INSERT INTO major_category_discovery_job (
                university_id, application_year, source_revision_id,
                trigger_class_names, status, progress_stage,
                progress_detail, source_candidates,
                last_error_kind, last_error_code, error_message,
                snapshot_id, extraction_run_id, resolution_mode,
                result_json, force_refresh, created_by, updated_by,
                completed_at
            ) VALUES (
                %s, %s, NULLIF(%s, '')::uuid,
                %s, 'NEEDS_MATERIAL', 'NEEDS_MATERIAL',
                %s, %s, 'PARSE',
                'EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES', %s,
                %s::uuid, %s::uuid, %s, %s, TRUE, %s, %s,
                clock_timestamp()
            )
            ON CONFLICT (university_id, application_year) DO NOTHING
            RETURNING job_id::text
            """,
            (
                int(university_id),
                int(application_year),
                str(source_revision_id or "").strip(),
                names,
                detail,
                Jsonb(source_candidates),
                detail,
                str(successful["snapshot_id"]),
                str(successful["run_id"]),
                resolution_mode,
                Jsonb(
                    {
                        "reason": (
                            "EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES"
                        ),
                        "missing_target_classes": names,
                    }
                ),
                str(created_by or DEFAULT_CREATED_BY),
                str(created_by or DEFAULT_CREATED_BY),
            ),
        ).fetchone()
        if row is None:
            repeated = conn.execute(
                """
                SELECT job_id::text
                FROM major_category_discovery_job
                WHERE university_id = %s
                  AND application_year = %s
                FOR UPDATE
                """,
                (int(university_id), int(application_year)),
            ).fetchone()
            return (
                str(repeated["job_id"])
                if repeated is not None
                else None
            )
        job_id = str(row["job_id"])
        conn.execute(
            """
            INSERT INTO major_category_discovery_job_event (
                job_id, action, actor_id, note, idempotency_key
            ) VALUES (
                %s::uuid, 'AUTO_NEEDS_MATERIAL', %s, %s, %s
            )
            ON CONFLICT (job_id, idempotency_key) DO NOTHING
            """,
            (
                job_id,
                str(created_by or DEFAULT_CREATED_BY),
                detail,
                "existing-snapshot-missing:"
                + job_id
                + ":"
                + ",".join(names),
            ),
        )
        return job_id

    if existing is not None:
        status = str(existing["status"])
        if status in {"QUEUED", "RETRY_WAIT"}:
            merged_names = _ordered_unique_strings(
                [
                    *list(existing["trigger_class_names"] or []),
                    *names,
                ]
            )
            existing_candidates = [
                dict(item)
                for item in (existing["source_candidates"] or [])
                if isinstance(item, Mapping)
            ]
            merged_candidates: list[dict[str, Any]] = []
            seen_urls: set[str] = set()
            for item in existing_candidates + source_candidates:
                url = _normalized_discovery_url(item.get("url"))
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                merged_candidates.append(
                    {
                        **item,
                        "url": url,
                    }
                )
            conn.execute(
                """
                UPDATE major_category_discovery_job
                SET trigger_class_names = %s,
                    source_candidates = %s,
                    updated_by = %s,
                    updated_at = clock_timestamp()
                WHERE job_id = %s::uuid
                """,
                (
                    merged_names,
                    Jsonb(merged_candidates),
                    str(created_by or DEFAULT_CREATED_BY),
                    str(existing["job_id"]),
                ),
            )
        return str(existing["job_id"])

    row = conn.execute(
        """
        INSERT INTO major_category_discovery_job (
            university_id, application_year, source_revision_id,
            trigger_class_names, source_candidates, created_by,
            updated_by
        ) VALUES (
            %s, %s, NULLIF(%s, '')::uuid,
            %s, %s, %s, %s
        )
        ON CONFLICT (university_id, application_year) DO NOTHING
        RETURNING job_id::text
        """,
        (
            int(university_id),
            int(application_year),
            str(source_revision_id or "").strip(),
            names,
            Jsonb(source_candidates),
            str(created_by or DEFAULT_CREATED_BY),
            str(created_by or DEFAULT_CREATED_BY),
        ),
    ).fetchone()
    if row is None:
        existing = conn.execute(
            """
            SELECT job_id::text
            FROM major_category_discovery_job
            WHERE university_id = %s
              AND application_year = %s
            FOR UPDATE
            """,
            (int(university_id), int(application_year)),
        ).fetchone()
        return str(existing["job_id"]) if existing is not None else None
    job_id = str(row["job_id"])
    conn.execute(
        """
        INSERT INTO major_category_discovery_job_event (
            job_id, action, actor_id, note, idempotency_key
        ) VALUES (
            %s::uuid, 'TRIGGERED', %s, %s, %s
        )
        ON CONFLICT (job_id, idempotency_key) DO NOTHING
        """,
        (
            job_id,
            str(created_by or DEFAULT_CREATED_BY),
            "UNRESOLVED 类别触发按需官方目录发现",
            "triggered:" + job_id,
        ),
    )
    return job_id


def ensure_major_class_resolutions(
    conn,
    *,
    university_id: int,
    application_year: int,
    source_revision_id: str,
    charter_text: str,
    class_names: Sequence[str],
    plan_rows: Sequence[Mapping[str, Any]] = (),
    created_by: str = DEFAULT_CREATED_BY,
    force_dependency_refresh: bool = False,
) -> dict[
    str,
    list[major_class_resolution.MajorClassResolution],
]:
    catalog = load_national_catalog(
        conn,
        application_year,
    )
    catalog_version = (
        catalog.catalog_version if catalog is not None else ""
    )
    school_rows = major_class_resolution.extract_school_major_rows(
        charter_text
    )
    current = load_current_major_class_resolutions(
        conn,
        university_id=university_id,
        application_year=application_year,
    )
    school_directory_candidates = (
        load_school_major_directory_candidates(
            conn,
            university_id=university_id,
            application_year=application_year,
        )
    )
    normalized_class_names = list(
        dict.fromkeys(
            name
            for raw_name in class_names
            if (
                name := major_class_resolution.canonical_major_name(
                    raw_name
                )
            )
        )
    )
    if not normalized_class_names:
        return current
    confirmed_definitions: dict[
        str,
        major_class_resolution.ConfirmedClassDefinition,
    ] = {}
    non_confirmed_sources = {
        major_class_resolution.SOURCE_NATIONAL_CATALOG,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_CANDIDATE,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_CONFLICT,
        major_class_resolution.SOURCE_PLAN_MEMBER_NOTE_AMBIGUOUS,
        major_class_resolution.SOURCE_LOCAL_NOTE_ONLY,
        "MANUAL_CONFIRMATION",
        major_class_resolution.SOURCE_SCHOOL_DIRECTORY,
        major_class_resolution.SOURCE_SCHOOL_DIRECTORY_CANDIDATE,
        major_class_resolution.SOURCE_SCHOOL_DIRECTORY_CONFLICT,
        major_class_resolution.SOURCE_SCHOOL_DIRECTORY_INCOMPLETE,
    }
    for name, items in current.items():
        # 旧模型曾把“查到专业类代码但成员为空”的记录标成 AUTO_VERIFIED。
        # 兼容迁移后必须让这类占位记录重新走完整目录/官方证据解析。
        global_school = [
            item
            for item in items
            if (
                not item.definition_scope
                and item.status
                == major_class_resolution.AUTO_VERIFIED
                and item.source_type not in non_confirmed_sources
                and bool(item.member_major_names)
            )
        ]
        if len(global_school) == 1:
            item = global_school[0]
            confirmed_definitions[name] = (
                major_class_resolution.ConfirmedClassDefinition(
                    member_major_names=item.member_major_names,
                    evidence_summary=item.evidence_summary,
                )
            )
    resolved = (
        major_class_resolution.resolve_school_major_class_definitions(
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            class_names=normalized_class_names,
            catalog=catalog,
            school_major_rows=school_rows,
            plan_rows=plan_rows,
            confirmed_definitions=confirmed_definitions,
            school_directory_candidates=school_directory_candidates,
        )
    )
    existing_by_key = {
        (name, item.definition_key): item
        for name, items in current.items()
        for item in items
        if item.definition_key
    }
    for class_name, items in resolved.items():
        for item in items:
            evidence = item.evidence or _evidence_for_resolution(
                source_revision_id=source_revision_id,
                member_names=item.member_major_names,
                school_major_rows=school_rows,
            )
            definition_key = (
                str(item.definition_key or "").strip()
                or major_class_resolution.school_definition_key(
                    university_id=university_id,
                    application_year=application_year,
                    normalized_class_name=class_name,
                    definition_scope=dict(
                        item.definition_scope or {}
                    ),
                )
            )
            key = (class_name, definition_key)
            existing = existing_by_key.get(key)
            dependency_record = _resolution_dependency_record(
                university_id=university_id,
                definition_key=definition_key,
                item=item,
                evidence=evidence,
                catalog_version=(
                    catalog.catalog_version
                    if catalog is not None
                    else catalog_version
                ),
                catalog_content_sha256=(
                    catalog.content_sha256
                    if catalog is not None
                    else ""
                ),
                plan_rows=plan_rows,
            )
            upstream_hash = str(
                dependency_record["upstream_dependency_sha256"]
            )
            if existing is not None:
                if (
                    existing.dependency_legacy_backfill
                    and not force_dependency_refresh
                ):
                    continue
                if existing.source_type == "MANUAL_CONFIRMATION":
                    if (
                        not existing.upstream_dependency_sha256
                        or existing.upstream_dependency_sha256
                        == upstream_hash
                    ):
                        continue
                elif (
                    existing.dependency_sha256
                    and existing.dependency_sha256 == upstream_hash
                ):
                    continue
                elif (
                    not existing.dependency_sha256
                    and existing.input_sha256
                    == item.input_sha256
                ):
                    continue
            resolution_id, dependency_sha256 = _insert_resolution(
                conn,
                university_id=university_id,
                application_year=application_year,
                source_revision_id=source_revision_id,
                item=item,
                catalog_version=catalog_version,
                catalog_content_sha256=(
                    catalog.content_sha256
                    if catalog is not None
                    else ""
                ),
                evidence=evidence,
                evidence_summary=item.evidence_summary,
                resolution_scope_key="",
                created_by=created_by,
                plan_rows=plan_rows,
            )
            stored = major_class_resolution.MajorClassResolution(
                **{
                    **item.__dict__,
                    "resolution_id": resolution_id,
                    "definition_key": definition_key,
                    "input_sha256": dependency_sha256,
                    "dependency_sha256": dependency_sha256,
                    "upstream_dependency_sha256": upstream_hash,
                    "dependency_legacy_backfill": False,
                }
            )
            if existing is not None:
                current[class_name] = [
                    current_item
                    for current_item in current.get(class_name, [])
                    if current_item.definition_key
                    != stored.definition_key
                ]
            current.setdefault(class_name, []).append(stored)
            existing_by_key[key] = stored
    unresolved_class_names = [
        name
        for name in normalized_class_names
        if any(
            item.status
            == major_class_resolution.UNRESOLVED
            for item in current.get(name, [])
        )
    ]
    if unresolved_class_names:
        enqueue_major_category_discovery_job(
            conn,
            university_id=university_id,
            application_year=application_year,
            source_revision_id=source_revision_id,
            trigger_class_names=unresolved_class_names,
            charter_text=charter_text,
            created_by=created_by,
        )
    return current


def enqueue_major_class_dependency_change(
    conn,
    *,
    university_id: int,
    application_year: int,
    change_kind: str,
    source_id: str,
    source_sha256: str,
    class_names: Sequence[str],
    provinces: Sequence[str] = (),
    payload: Mapping[str, Any] | None = None,
    idempotency_key: str,
) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT event_id::text,
               recompute_job_id::text,
               requeued_rule_set_count
        FROM enqueue_major_class_dependency_change(
            %s, %s, %s, %s, %s,
            %s::text[], %s::text[], %s, %s
        )
        """,
        (
            int(university_id),
            int(application_year),
            str(change_kind),
            str(source_id),
            str(source_sha256 or ""),
            list(class_names or []),
            list(provinces or []),
            Jsonb(dict(payload or {})),
            str(idempotency_key),
        ),
    ).fetchone()
    if row is None:
        raise ValueError("MAJOR_CLASS_DEPENDENCY_CHANGE_NOT_RECORDED")
    return {
        "event_id": str(row["event_id"]),
        "recompute_job_id": str(row["recompute_job_id"]),
        "requeued_rule_set_count": int(
            row["requeued_rule_set_count"] or 0
        ),
    }


def _enqueue_major_catalog_dependency_changes(
    conn,
    *,
    catalog_version: str,
    content_sha256: str,
    effective_year: int,
    class_names: Sequence[str],
) -> None:
    rows = conn.execute(
        """
        SELECT DISTINCT template.university_id,
               template.application_year,
               template.source_major_names,
               template.major_selectors
        FROM rule_template template
        JOIN rule_extraction_candidate candidate
          ON candidate.rule_template_id = template.template_id
        JOIN charter_rule_set_candidate member
          ON member.candidate_id = candidate.candidate_id
        WHERE template.application_year >= %s
        ORDER BY template.university_id, template.application_year
        """,
        (int(effective_year),),
    ).fetchall()
    affected: dict[tuple[int, int], set[str]] = {}
    for row in rows:
        names: set[str] = set()
        for value in list(row["source_major_names"] or []) + list(
            row["major_selectors"] or []
        ):
            canonical = major_class_resolution.canonical_major_name(
                value
            )
            if canonical.endswith("类"):
                names.add(canonical)
        if not names:
            continue
        key = (
            int(row["university_id"]),
            int(row["application_year"]),
        )
        affected.setdefault(key, set()).update(names)
    for (university_id, application_year), names in sorted(
        affected.items()
    ):
        enqueue_major_class_dependency_change(
            conn,
            university_id=university_id,
            application_year=application_year,
            change_kind="NATIONAL_CATALOG",
            source_id=str(catalog_version),
            source_sha256=str(content_sha256),
            class_names=sorted(names),
            provinces=[],
            payload={
                "catalog_version": str(catalog_version),
                "effective_year": int(effective_year),
                "catalog_class_names": list(class_names),
            },
            idempotency_key=(
                f"NATIONAL_CATALOG:{catalog_version}:"
                f"{university_id}:{application_year}"
            ),
        )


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
    definition_key = str(source["definition_key"] or "")
    if conn.execute(
        """
        SELECT 1
        FROM major_class_resolution
        WHERE definition_key = %s
          AND version > %s
        LIMIT 1
        """,
        (
            definition_key,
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
    source_members = {
        str(
            member.get("school_major_name")
            or member.get("national_major_name")
            or ""
        ): dict(member)
        for member in (source["member_majors"] or [])
        if isinstance(member, Mapping)
    }
    member_majors: list[dict[str, str]] = []
    for member_name in members:
        canonical_name = major_class_resolution.canonical_major_name(
            member_name
        )
        existing = source_members.get(canonical_name)
        if existing is not None:
            member_majors.append(
                {
                    **existing,
                    "school_major_name": canonical_name,
                }
            )
        else:
            member_majors.append(
                {
                    "national_major_code": "",
                    "national_major_name": canonical_name,
                    "school_major_name": canonical_name,
                    "base_major_name": (
                        major_class_resolution.base_major_name(
                            canonical_name
                        )
                    ),
                }
            )
    scope_value = scope_key or str(
        source["resolution_scope_key"] or ""
    )
    dependency_row = conn.execute(
        """
        SELECT dependency_payload
        FROM major_class_definition_dependency
        WHERE resolution_id = %s::uuid
        """,
        (resolution_id,),
    ).fetchone()
    base_dependency_payload = (
        dict(dependency_row["dependency_payload"])
        if dependency_row is not None
        and isinstance(
            dependency_row["dependency_payload"],
            Mapping,
        )
        else None
    )
    if base_dependency_payload is None:
        catalog_content_row = conn.execute(
            """
            SELECT COALESCE(content_sha256::text, '')
            FROM major_catalog_version
            WHERE catalog_version = %s
            """,
            (str(source["catalog_version"] or ""),),
        ).fetchone()
        catalog_content_sha256 = (
            str(catalog_content_row["content_sha256"] or "")
            if catalog_content_row is not None
            else ""
        )
        source_snapshot_ids = []
        source_run_ids = []
        if str(source.get("source_snapshot_id") or "").strip():
            source_snapshot_ids.append(
                str(source.get("source_snapshot_id"))
            )
        if str(source.get("source_extraction_run_id") or "").strip():
            source_run_ids.append(
                str(source.get("source_extraction_run_id"))
            )
        base_dependency_payload = {
            "version": "major-class-definition-dependency-v1",
            "upstream": {
                "version": "major-class-definition-upstream-v1",
                "university_id": int(source["university_id"]),
                "definition_key": definition_key,
                "normalized_class_name": str(
                    source["normalized_class_name"]
                ),
                "status": str(source["status"]),
                "source_type": str(source["source_type"]),
                "source_version": str(
                    source["source_version"] or ""
                ),
                "catalog_version": str(
                    source["catalog_version"] or ""
                ),
                "catalog_content_sha256": catalog_content_sha256,
                "official_snapshot_ids": source_snapshot_ids,
                "official_snapshot_sha256s": [],
                "official_extraction_run_ids": source_run_ids,
                "plan_revision_ids": [],
                "plan_snapshot_sha256": str(
                    source["input_sha256"]
                ),
                "definition_scope": dict(
                    source["definition_scope"] or {}
                ),
                "definition_scope_sha256": _sha256_json(
                    dict(source["definition_scope"] or {})
                ),
                "member_major_names": list(
                    source["member_major_names"] or []
                ),
                "member_set_sha256": _sha256_json(
                    sorted(
                        set(
                            str(name)
                            for name in (
                                source["member_major_names"] or []
                            )
                        )
                    )
                ),
                "evidence_sha256": str(
                    source["evidence_sha256"]
                ),
            },
        }
    decision_input_sha256 = _sha256_json(
        {
            "version": "major-class-decision-input-v1",
            "source_input_sha256": str(
                source["input_sha256"] or ""
            ),
            "status": status,
            "member_major_names": members,
            "scope_key": scope_value,
            "note": note.strip(),
        }
    )
    item = major_class_resolution.MajorClassResolution(
        source_class_name=str(source["source_class_name"]),
        normalized_class_name=str(source["normalized_class_name"]),
        status=status,
        standard_class_code=str(source["standard_class_code"] or ""),
        standard_class_name=str(source["standard_class_name"] or ""),
        member_major_names=members,
        evidence_summary=evidence_summary,
        catalog_version=str(source["catalog_version"] or ""),
        member_majors=member_majors,
        definition_key=definition_key,
        definition_scope=dict(source["definition_scope"] or {}),
        source_type="MANUAL_CONFIRMATION",
        source_version=str(source["source_version"] or ""),
        input_sha256=decision_input_sha256,
        source_snapshot_id=str(
            source.get("source_snapshot_id") or ""
        ),
        source_extraction_run_id=str(
            source.get("source_extraction_run_id") or ""
        ),
        evidence=evidence,
    )
    new_resolution_id, dependency_sha256 = _insert_resolution(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
        source_revision_id=str(source["source_revision_id"]),
        item=item,
        catalog_version=str(source["catalog_version"] or ""),
        catalog_content_sha256=str(
            (
                base_dependency_payload.get("upstream") or {}
            ).get("catalog_content_sha256")
            or ""
        ),
        evidence=evidence,
        evidence_summary=evidence_summary,
        resolution_scope_key=scope_value,
        created_by=actor_id,
        confirmed_by=actor_id,
        decision_note=note.strip(),
        definition_scope=dict(source["definition_scope"] or {}),
        base_dependency_payload=base_dependency_payload,
        decision={
            "action": action,
            "decision_note": note.strip(),
            "supersedes_resolution_id": resolution_id,
            "decision_input_sha256": decision_input_sha256,
        },
        action={
            "CONFIRM": "CONFIRMED",
            "ADJUST": "ADJUSTED",
            "NOT_OFFERED": "NOT_OFFERED_CONFIRMED",
            "DEFER": "DEFERRED",
        }[action],
        idempotency_key=idempotency_key,
    )
    enqueue_major_class_dependency_change(
        conn,
        university_id=int(source["university_id"]),
        application_year=int(source["application_year"]),
        change_kind="CATEGORY_DISPOSITION",
        source_id=new_resolution_id,
        source_sha256=dependency_sha256,
        class_names=[str(source["normalized_class_name"])],
        provinces=[],
        payload={
            "action": action,
            "decision_note": note.strip(),
            "supersedes_resolution_id": resolution_id,
            "member_major_names": members,
        },
        idempotency_key=f"CATEGORY_DISPOSITION:{new_resolution_id}",
    )
    return new_resolution_id


def requeue_rule_set_projections_for_major_class(
    conn,
    *,
    university_id: int,
    application_year: int,
    normalized_class_name: str,
) -> int:
    return requeue_rule_set_projections_for_major_classes(
        conn,
        university_id=university_id,
        application_year=application_year,
        class_names=[normalized_class_name],
    )


def requeue_rule_set_projections_for_major_classes(
    conn,
    *,
    university_id: int,
    application_year: int,
    class_names: Sequence[str],
) -> int:
    normalized_names = _ordered_unique_strings(
        [
            name
            for raw in class_names
            if (
                name := major_class_resolution.canonical_major_name(
                    raw
                )
            )
        ]
    )
    if not normalized_names:
        return 0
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
              template.source_major_names && %s::text[]
              OR template.major_selectors && %s::text[]
          )
        ORDER BY rule_set.rule_set_id
        """,
        (
            int(university_id),
            int(application_year),
            normalized_names,
            normalized_names,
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
            """,
            (str(row["rule_set_id"]),),
        )
    return len(rows)
