#!/usr/bin/env python3
"""非破坏性构建真实 2025 招生章程政策快照。

脚本只追加新的不可变文档、chunk set、chunk 与 STAGING 政策快照 release，
不会重置数据库、改写已发布 release 或按招生计划代码反查学校。
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Iterable

import psycopg
from psycopg import conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
for path in (ORCHESTRATOR,):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from eval.policy_snapshot import (  # noqa: E402
    POLICY_SNAPSHOT_DEFAULT_POOL_K,
    POLICY_SNAPSHOT_DEFAULT_TOP_K,
    POLICY_SNAPSHOT_RRF_K,
    POLICY_SNAPSHOT_SCHEMA_VERSION,
    normalize_policy_snapshot,
    policy_snapshot_sha256,
)
from rag.policy_snapshot_binding import (  # noqa: E402
    load_live_policy_snapshot,
)


EMBEDDING_MODEL = "BAAI/bge-large-zh-v1.5"
EMBEDDING_DIM = 1024
INDEX_VERSION = "idx_bge_large_zh_v1_5_2025_v1"
POLICY_YEAR = 2025
POLICY_AS_OF = "2025-11-19"
MAX_CHUNK_CHARS = 600
RELEVANCE_POLICY_VERSION = "m4a-relevance-v1"
MIN_VECTOR_SIMILARITY = 0.5
MIN_KEYWORD_SIMILARITY = 0.1
TOP_K = POLICY_SNAPSHOT_DEFAULT_TOP_K
POOL_K = POLICY_SNAPSHOT_DEFAULT_POOL_K

_REQUIRED_TARGET_TABLES = (
    "release",
    "policy_doc",
    "policy_chunk_set",
    "policy_chunk",
    "policy_applicability",
    "release_policy_doc",
    "release_policy_index",
    "release_policy_relevance",
    "release_policy_rerank",
    "release_component",
)


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def _safe_target_database(dsn: str) -> str:
    database = str(
        conninfo.conninfo_to_dict(dsn).get("dbname") or ""
    ).lower()
    if "test" not in database and "acceptance" not in database:
        raise RuntimeError(
            "拒绝写入数据库名未包含 test/acceptance 的 DSN"
        )
    return database


def _table_columns(conn, table: str) -> set[str]:
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
        """,
        (table,),
    ).fetchall()
    return {str(row["column_name"]) for row in rows}


def _optional_column(columns: set[str], name: str) -> str:
    return f"d.{name}" if name in columns else f"NULL AS {name}"


def _optional_chunk_column(
    columns: set[str],
    name: str,
) -> str:
    return f"c.{name}" if name in columns else f"NULL AS {name}"


def _load_source_documents(source) -> list[dict]:
    doc_columns = _table_columns(source, "policy_doc")
    required_doc = {
        "id",
        "title",
        "issuer",
        "effective_year",
        "region",
        "source_uri",
        "raw_path",
    }
    if not required_doc.issubset(doc_columns):
        raise RuntimeError("源库 policy_doc 缺少必要字段")

    doc_sql = f"""
        SELECT
            d.id,
            d.title,
            d.issuer,
            d.effective_year,
            d.region,
            d.source_uri,
            d.raw_path,
            {_optional_column(doc_columns, "school_id")},
            {_optional_column(doc_columns, "fetched_at")},
            {_optional_column(doc_columns, "content_sha256")},
            {_optional_column(doc_columns, "raw_storage_uri")}
        FROM policy_doc d
        WHERE d.raw_path IS NOT NULL
          AND btrim(d.raw_path) <> ''
          AND d.effective_year = %s
        ORDER BY d.id
    """
    return [
        dict(row)
        for row in source.execute(
            doc_sql,
            (POLICY_YEAR,),
        ).fetchall()
    ]


def _iter_source_chunks(source):
    chunk_columns = _table_columns(source, "policy_chunk")
    required_chunk = {
        "id",
        "doc_id",
        "section_path",
        "text",
        "embedding",
    }
    if not required_chunk.issubset(chunk_columns):
        raise RuntimeError("源库 policy_chunk 缺少必要字段")
    chunk_sql = f"""
        SELECT
            c.id,
            c.doc_id,
            c.section_path,
            c.text,
            c.embedding::text AS embedding_text,
            CASE
                WHEN c.embedding IS NULL THEN NULL
                ELSE vector_dims(c.embedding)
            END AS vector_dim,
            {_optional_chunk_column(chunk_columns, "char_start")},
            {_optional_chunk_column(chunk_columns, "char_end")}
        FROM policy_chunk c
        WHERE c.doc_id IS NOT NULL
        ORDER BY c.doc_id, c.id
    """
    with source.cursor(
        name="policy_snapshot_source_chunks",
        row_factory=dict_row,
    ) as cursor:
        cursor.itersize = 500
        cursor.execute(chunk_sql)
        for row in cursor:
            yield dict(row)


def _read_sidecar(raw_path: Path) -> dict[str, Any]:
    metadata_path = raw_path.with_suffix(".json")
    if not metadata_path.is_file():
        return {}
    try:
        value = json.loads(
            metadata_path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _valid_sha256(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) == 64 and set(text) != {"0"}:
        try:
            int(text, 16)
        except ValueError:
            return ""
        return text.lower() if text == text.lower() else ""
    return ""


def _source_material(
    row: dict[str, Any],
) -> tuple[str, str, str, datetime] | None:
    raw_path_value = str(row.get("raw_path") or "").strip()
    raw_path = Path(raw_path_value)
    raw_bytes = None
    if raw_path.is_file():
        try:
            raw_bytes = raw_path.read_bytes()
        except OSError:
            raw_bytes = None
    content_sha256 = (
        _sha256_bytes(raw_bytes)
        if raw_bytes is not None
        else _valid_sha256(row.get("content_sha256"))
    )
    if not content_sha256:
        return None
    sidecar = _read_sidecar(raw_path)
    school_id = str(
        row.get("school_id")
        or sidecar.get("school_id")
        or ""
    ).strip()
    source_uri = str(
        row.get("source_uri") or sidecar.get("url") or ""
    ).strip()
    if not school_id or not source_uri:
        return None
    fetched_at = row.get("fetched_at")
    if not isinstance(fetched_at, datetime):
        if raw_path.is_file():
            fetched_at = datetime.fromtimestamp(
                raw_path.stat().st_mtime,
                tz=timezone.utc,
            )
        else:
            fetched_at = datetime(
                2025,
                1,
                1,
                tzinfo=timezone.utc,
            )
    raw_storage_uri = str(
        row.get("raw_storage_uri") or ""
    ).strip() or raw_path.resolve().as_uri()
    return (
        content_sha256,
        school_id,
        raw_storage_uri,
        fetched_at,
    )


def _prepare_document(
    row: dict,
    source_chunks: list[dict],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    source_doc_id = str(row.get("id") or "").strip()
    title = str(row.get("title") or "").strip()
    issuer = str(row.get("issuer") or "").strip()
    material = _source_material(row)
    if (
        not source_doc_id
        or not title
        or not issuer
        or material is None
    ):
        return None
    (
        content_sha256,
        school_id,
        raw_storage_uri,
        fetched_at,
    ) = material
    usable_chunks = []
    for chunk in source_chunks:
        text = str(chunk.get("text") or "")
        if not 1 <= len(text) <= MAX_CHUNK_CHARS:
            continue
        if (
            chunk.get("vector_dim") != EMBEDDING_DIM
            or not str(chunk.get("embedding_text") or "").strip()
        ):
            raise RuntimeError(
                "源库存在与 BGE embedding 维度不匹配的分块："
                f"doc_id={source_doc_id}, chunk_id={chunk.get('id')}"
            )
        usable_chunks.append(chunk)
    if not usable_chunks:
        return None

    snapshot_doc_id = "real2025_" + _sha256_text(
        "|".join((
            source_doc_id,
            content_sha256,
            EMBEDDING_MODEL,
            INDEX_VERSION,
        ))
    )[:24]
    chunk_set_version = "cs_" + _sha256_text(
        "|".join((
            snapshot_doc_id,
            content_sha256,
            EMBEDDING_MODEL,
            INDEX_VERSION,
        ))
    )[:24]
    applicability = [{
        "regions": ["全国"],
        "categories": ["不限"],
        "batches": ["不限"],
        "valid_from": f"{POLICY_YEAR}-01-01",
        "valid_to": f"{POLICY_YEAR}-12-31",
    }]
    snapshot_document = {
        "doc_id": snapshot_doc_id,
        "chunk_set_version": chunk_set_version,
        "document_content_sha256": content_sha256,
        "chunk_set_content_sha256": content_sha256,
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dim": EMBEDDING_DIM,
        "index_version": INDEX_VERSION,
        "document_type": "charter",
        "issuer_type": "university",
        "school_id": school_id,
        "applicability": applicability,
    }
    chunks = []
    for chunk in usable_chunks:
        text = str(chunk["text"])
        char_start = chunk.get("char_start")
        char_end = chunk.get("char_end")
        if not (
            isinstance(char_start, int)
            and not isinstance(char_start, bool)
            and isinstance(char_end, int)
            and not isinstance(char_end, bool)
            and char_start >= 0
            and char_end - char_start == len(text)
        ):
            char_start = None
            char_end = None
        chunks.append({
            "id": snapshot_doc_id
            + ":"
            + _sha256_text(str(chunk["id"]))[:20],
            "doc_id": snapshot_doc_id,
            "chunk_set_version": chunk_set_version,
            "section_path": str(
                chunk.get("section_path") or "正文"
            ),
            "text": text,
            "text_sha256": _sha256_text(text),
            "char_start": char_start,
            "char_end": char_end,
            "embedding_text": str(chunk["embedding_text"]),
        })
    database_document = {
        "doc_id": snapshot_doc_id,
        "title": title,
        "issuer": issuer,
        "school_id": school_id,
        "content_sha256": content_sha256,
        "source_uri": str(
            row.get("source_uri")
            or _read_sidecar(
                Path(str(row["raw_path"]))
            ).get("url")
            or ""
        ).strip(),
        "raw_storage_uri": raw_storage_uri,
        "fetched_at": fetched_at,
        "chunk_set_version": chunk_set_version,
        "chunks": chunks,
        "applicability": applicability,
    }
    return snapshot_document, database_document


def _chunk_set_stats(
    conn,
    *,
    doc_id: str,
    chunk_set_version: str,
) -> tuple[int, str]:
    row = conn.execute(
        """
        SELECT
            count(*)::integer AS chunk_count,
            encode(
                sha256(
                    convert_to(
                        COALESCE(
                            jsonb_agg(
                                jsonb_build_array(
                                    c.id,
                                    c.text_sha256,
                                    c.section_path,
                                    c.char_start,
                                    c.char_end,
                                    c.embedding_model,
                                    c.embedding_dim,
                                    c.index_version
                                )
                                ORDER BY c.id
                            ),
                            '[]'::jsonb
                        )::text,
                        'UTF8'
                    )
                ),
                'hex'
            ) AS chunks_sha256
        FROM policy_chunk c
        WHERE c.doc_id = %s
          AND c.chunk_set_version = %s
        """,
        (doc_id, chunk_set_version),
    ).fetchone()
    if row is None:
        raise RuntimeError(
            f"无法读取政策分块集合身份：{doc_id}"
        )
    return int(row["chunk_count"]), str(row["chunks_sha256"])


def _insert_policy_documents(conn, documents: Iterable[dict]) -> None:
    for document in documents:
        doc_id = document["doc_id"]
        conn.execute(
            """
            INSERT INTO policy_doc (
                id, title, issuer, effective_year, region, source_uri,
                raw_storage_uri, document_type, issuer_type, issuer_id,
                school_id, fetched_at, content_sha256
            ) VALUES (
                %s, %s, %s, %s, '全国', %s,
                %s, 'charter', 'university', %s,
                %s, %s, %s
            )
            ON CONFLICT (id) DO NOTHING
            """,
            (
                doc_id,
                document["title"],
                document["issuer"],
                POLICY_YEAR,
                document["source_uri"],
                document["raw_storage_uri"],
                document["school_id"],
                document["school_id"],
                document["fetched_at"],
                document["content_sha256"],
            ),
        )
        existing_doc = conn.execute(
            """
            SELECT content_sha256, school_id, document_type,
                   issuer_type, source_uri, raw_storage_uri
            FROM policy_doc
            WHERE id = %s
            """,
            (doc_id,),
        ).fetchone()
        if (
            existing_doc is None
            or existing_doc["content_sha256"]
            != document["content_sha256"]
            or existing_doc["school_id"] != document["school_id"]
            or existing_doc["document_type"] != "charter"
            or existing_doc["issuer_type"] != "university"
            or existing_doc["source_uri"] != document["source_uri"]
            or existing_doc["raw_storage_uri"]
            != document["raw_storage_uri"]
        ):
            raise RuntimeError(
                f"已有政策文档与快照身份冲突：{doc_id}"
            )
        conn.execute(
            """
            INSERT INTO policy_chunk_set (
                chunk_set_version, doc_id, content_sha256,
                embedding_model, embedding_dim, index_version
            ) VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (chunk_set_version) DO NOTHING
            """,
            (
                document["chunk_set_version"],
                doc_id,
                document["content_sha256"],
                EMBEDDING_MODEL,
                EMBEDDING_DIM,
                INDEX_VERSION,
            ),
        )
        existing_set = conn.execute(
            """
            SELECT doc_id, content_sha256, embedding_model,
                   embedding_dim, index_version
            FROM policy_chunk_set
            WHERE chunk_set_version = %s
            """,
            (document["chunk_set_version"],),
        ).fetchone()
        if (
            existing_set is None
            or existing_set["doc_id"] != doc_id
            or existing_set["content_sha256"]
            != document["content_sha256"]
            or existing_set["embedding_model"] != EMBEDDING_MODEL
            or existing_set["embedding_dim"] != EMBEDDING_DIM
            or existing_set["index_version"] != INDEX_VERSION
        ):
            raise RuntimeError(
                f"已有 chunk set 与快照身份冲突：{doc_id}"
            )
        for applicability in document["applicability"]:
            exists = conn.execute(
                """
                SELECT 1
                FROM policy_applicability
                WHERE doc_id = %s
                  AND regions = %s
                  AND categories = %s
                  AND batches = %s
                  AND valid_from = %s
                  AND valid_to IS NOT DISTINCT FROM %s
                LIMIT 1
                """,
                (
                    doc_id,
                    applicability["regions"],
                    applicability["categories"],
                    applicability["batches"],
                    applicability["valid_from"],
                    applicability["valid_to"],
                ),
            ).fetchone()
            if exists is None:
                conn.execute(
                    """
                    INSERT INTO policy_applicability (
                        doc_id, regions, categories, batches,
                        valid_from, valid_to
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        doc_id,
                        applicability["regions"],
                        applicability["categories"],
                        applicability["batches"],
                        applicability["valid_from"],
                        applicability["valid_to"],
                    ),
                )
        chunk_rows = [
            (
                chunk["id"],
                doc_id,
                document["chunk_set_version"],
                chunk["section_path"],
                chunk["text"],
                chunk["text_sha256"],
                chunk["char_start"],
                chunk["char_end"],
                chunk["embedding_text"],
                EMBEDDING_MODEL,
                EMBEDDING_DIM,
                INDEX_VERSION,
            )
            for chunk in document["chunks"]
        ]
        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO policy_chunk (
                    id, doc_id, chunk_set_version, section_path,
                    text, text_sha256, char_start, char_end,
                    embedding, embedding_model, embedding_dim,
                    index_version
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s::vector, %s, %s, %s
                )
                ON CONFLICT (id) DO NOTHING
                """,
                chunk_rows,
            )
        existing_chunks = conn.execute(
            """
            SELECT id, doc_id, chunk_set_version, text_sha256,
                   embedding_model, embedding_dim, index_version
            FROM policy_chunk
            WHERE doc_id = %s
              AND chunk_set_version = %s
            ORDER BY id
            """,
            (doc_id, document["chunk_set_version"]),
        ).fetchall()
        existing_by_id = {
            str(row["id"]): row for row in existing_chunks
        }
        if len(existing_by_id) != len(document["chunks"]):
            raise RuntimeError(
                f"已有政策分块数量与快照身份冲突：{doc_id}"
            )
        for chunk in document["chunks"]:
            existing_chunk = existing_by_id.get(chunk["id"])
            if (
                existing_chunk is None
                or existing_chunk["doc_id"] != doc_id
                or existing_chunk["chunk_set_version"]
                != document["chunk_set_version"]
                or existing_chunk["text_sha256"]
                != chunk["text_sha256"]
                or existing_chunk["embedding_model"]
                != EMBEDDING_MODEL
                or existing_chunk["embedding_dim"] != EMBEDDING_DIM
                or existing_chunk["index_version"] != INDEX_VERSION
            ):
                raise RuntimeError(
                    f"已有政策分块与快照身份冲突：{chunk['id']}"
                )


def load_real_policy_snapshot(
    *,
    source_dsn: str,
    target_dsn: str,
    policy_as_of: date | str = POLICY_AS_OF,
) -> dict[str, Any]:
    """构建并装载独立的 STAGING 政策快照 release。"""
    _safe_target_database(target_dsn)
    as_of = (
        policy_as_of.isoformat()
        if isinstance(policy_as_of, date)
        else str(policy_as_of).strip()
    )
    source = psycopg.connect(
        source_dsn,
        row_factory=dict_row,
        autocommit=False,
    )
    target = psycopg.connect(
        target_dsn,
        row_factory=dict_row,
    )
    try:
        required = target.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = current_schema()
              AND table_name = ANY(%s)
            """,
            (list(_REQUIRED_TARGET_TABLES),),
        ).fetchall()
        if {
            str(row["table_name"]) for row in required
        } != set(_REQUIRED_TARGET_TABLES):
            raise RuntimeError("目标库缺少政策快照所需表，拒绝重置或补建")
        source_docs = _load_source_documents(source)
        docs_by_id = {
            str(row.get("id") or "").strip(): row
            for row in source_docs
        }
        snapshot_documents: list[dict[str, Any]] = []
        database_documents: list[dict[str, Any]] = []
        skipped_documents = 0
        total_chunks = 0
        processed_source_ids: set[str] = set()
        current_doc_id = ""
        current_chunks: list[dict] = []

        def consume_source_document() -> None:
            nonlocal skipped_documents, total_chunks
            if not current_doc_id:
                return
            processed_source_ids.add(current_doc_id)
            row = docs_by_id.get(current_doc_id)
            if row is None:
                return
            prepared = _prepare_document(row, current_chunks)
            if prepared is None:
                skipped_documents += 1
                return
            snapshot_document, database_document = prepared
            _insert_policy_documents(target, (database_document,))
            (
                snapshot_document["chunk_count"],
                snapshot_document["chunks_sha256"],
            ) = _chunk_set_stats(
                target,
                doc_id=database_document["doc_id"],
                chunk_set_version=database_document[
                    "chunk_set_version"
                ],
            )
            snapshot_documents.append(snapshot_document)
            database_documents.append({
                "doc_id": database_document["doc_id"],
                "chunk_set_version": database_document[
                    "chunk_set_version"
                ],
            })
            total_chunks += len(database_document["chunks"])

        for chunk in _iter_source_chunks(source):
            doc_id = str(chunk.get("doc_id") or "").strip()
            if doc_id != current_doc_id:
                consume_source_document()
                current_doc_id = doc_id
                current_chunks = []
            current_chunks.append(chunk)
        consume_source_document()
        skipped_documents += sum(
            source_doc_id not in processed_source_ids
            for source_doc_id in docs_by_id
        )
        if not snapshot_documents:
            raise RuntimeError(
                "未找到可装载的有效真实 2025 招生章程"
            )
        snapshot = normalize_policy_snapshot({
            "schema_version": POLICY_SNAPSHOT_SCHEMA_VERSION,
            "policy_as_of": as_of,
            "embedding_model": EMBEDDING_MODEL,
            "embedding_dim": EMBEDDING_DIM,
            "index_version": INDEX_VERSION,
            "relevance": {
                "policy_version": RELEVANCE_POLICY_VERSION,
                "min_vector_similarity": MIN_VECTOR_SIMILARITY,
                "min_keyword_similarity": MIN_KEYWORD_SIMILARITY,
            },
            "rerank": {
                "enabled": False,
                "model_name": None,
                "config_version": None,
                "timeout_ms": None,
            },
            "rrf_k": POLICY_SNAPSHOT_RRF_K,
            "top_k": TOP_K,
            "pool_k": POOL_K,
            "documents": snapshot_documents,
        })
        snapshot_sha256 = policy_snapshot_sha256(snapshot)
        manifest = {
            "schema_version": "policy-snapshot-source-v1",
            "kind": "POLICY_SNAPSHOT_SOURCE",
            "source_dataset": "docs/charters/2025",
            "policy_year": POLICY_YEAR,
            "policy_snapshot": snapshot,
            "policy_snapshot_sha256": snapshot_sha256,
            "document_count": len(snapshot_documents),
            "chunk_count": total_chunks,
        }
        manifest_sha256 = _sha256_text(json.dumps(
            manifest,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ))
        release_id = (
            "rel_policy_snapshot_" + manifest_sha256[:24]
        )
        existing = target.execute(
            """
            SELECT status, manifest, manifest_sha256, revoked_at
            FROM release
            WHERE release_id = %s
            FOR UPDATE
            """,
            (release_id,),
        ).fetchone()
        if existing is not None:
            existing_manifest_sha256 = _sha256_text(json.dumps(
                existing["manifest"],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ))
            if (
                existing["status"] == "REVOKED"
                or existing["revoked_at"] is not None
                or existing["manifest_sha256"] != manifest_sha256
                or existing_manifest_sha256 != manifest_sha256
            ):
                raise RuntimeError(
                    "政策快照 release 已存在但身份不一致"
                )
            replayed = True
        else:
            target.execute(
                """
                INSERT INTO release (
                    release_id, status, manifest, manifest_sha256, rrf_k
                ) VALUES (%s, 'STAGING', %s, %s, %s)
                """,
                (
                    release_id,
                    Jsonb(manifest),
                    manifest_sha256,
                    POLICY_SNAPSHOT_RRF_K,
                ),
            )
            replayed = False

        target.execute(
            """
            INSERT INTO release_policy_index (
                release_id, embedding_model, embedding_dim, index_version
            ) VALUES (%s, %s, %s, %s)
            ON CONFLICT (release_id) DO NOTHING
            """,
            (
                release_id,
                EMBEDDING_MODEL,
                EMBEDDING_DIM,
                INDEX_VERSION,
            ),
        )
        target.execute(
            """
            INSERT INTO release_policy_relevance (
                release_id, policy_version,
                min_vector_similarity, min_keyword_similarity
            ) VALUES (%s, %s, %s, %s)
            ON CONFLICT (release_id) DO NOTHING
            """,
            (
                release_id,
                RELEVANCE_POLICY_VERSION,
                MIN_VECTOR_SIMILARITY,
                MIN_KEYWORD_SIMILARITY,
            ),
        )
        target.execute(
            """
            INSERT INTO release_policy_rerank (
                release_id, enabled, model_name,
                config_version, timeout_ms
            ) VALUES (%s, FALSE, NULL, NULL, NULL)
            ON CONFLICT (release_id) DO NOTHING
            """,
            (release_id,),
        )
        for document in database_documents:
            target.execute(
                """
                INSERT INTO release_policy_doc (
                    release_id, doc_id, chunk_set_version
                ) VALUES (%s, %s, %s)
                ON CONFLICT (release_id, doc_id) DO NOTHING
                """,
                (
                    release_id,
                    document["doc_id"],
                    document["chunk_set_version"],
                ),
            )
        target.execute(
            """
            INSERT INTO release_component (
                release_id, component_type, dataset_key,
                component_version, content_sha256
            ) VALUES
                (%s, 'policy_documents', 'policy-2025', %s, %s),
                (%s, 'policy_embedding_index',
                 'bge-large-zh-v1.5', %s, %s),
                (%s, 'policy_relevance', 'm4a-relevance', %s, %s)
            ON CONFLICT (release_id, component_type, dataset_key)
            DO NOTHING
            """,
            (
                release_id,
                snapshot_sha256,
                snapshot_sha256,
                release_id,
                INDEX_VERSION,
                _sha256_text(
                    f"{EMBEDDING_MODEL}:{EMBEDDING_DIM}:{INDEX_VERSION}"
                ),
                release_id,
                RELEVANCE_POLICY_VERSION,
                _sha256_text(
                    f"{RELEVANCE_POLICY_VERSION}:"
                    f"{MIN_VECTOR_SIMILARITY}:"
                    f"{MIN_KEYWORD_SIMILARITY}"
                ),
            ),
        )
        live = load_live_policy_snapshot(
            target,
            release_id,
            policy_as_of=as_of,
            top_k=TOP_K,
            pool_k=POOL_K,
        )
        if live != snapshot:
            raise RuntimeError(
                "装载后的 live 政策配置与快照不一致"
            )
        target.commit()
    except Exception:
        target.rollback()
        raise
    finally:
        source.close()
        target.close()

    return {
        "action": "LOAD_POLICY_SNAPSHOT",
        "release_id": release_id,
        "status": "STAGING",
        "policy_snapshot_sha256": snapshot_sha256,
        "policy_as_of": as_of,
        "document_count": len(snapshot_documents),
        "chunk_count": total_chunks,
        "skipped_documents": skipped_documents,
        "replayed": replayed,
        "active_release_modified": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "非破坏性构建真实 2025 招生章程政策快照 STAGING release"
        )
    )
    parser.add_argument(
        "--source-dsn",
        default=(
            "postgresql://francis@localhost:5432/"
            "ai_gaokao_counselor"
        ),
    )
    parser.add_argument(
        "--target-dsn",
        default=(
            "postgresql://francis@localhost:5432/"
            "ai_gaokao_ticket2_test"
        ),
    )
    parser.add_argument(
        "--policy-as-of",
        default=POLICY_AS_OF,
    )
    args = parser.parse_args(argv)
    result = load_real_policy_snapshot(
        source_dsn=args.source_dsn,
        target_dsn=args.target_dsn,
        policy_as_of=args.policy_as_of,
    )
    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
