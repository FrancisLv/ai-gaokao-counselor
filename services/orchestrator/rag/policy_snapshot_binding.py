"""从 live PostgreSQL 重建政策快照，并与 release manifest 核对。"""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from psycopg.rows import dict_row

from eval.policy_snapshot import (
    POLICY_SNAPSHOT_SCHEMA_VERSION,
    PolicySnapshotError,
    normalize_policy_snapshot,
    parse_release_policy_snapshot,
)


_POLICY_SNAPSHOT_BINDING_SQL = """
    WITH release_config AS (
        SELECT
            r.release_id,
            r.rrf_k,
            ri.embedding_model AS top_embedding_model,
            ri.embedding_dim AS top_embedding_dim,
            ri.index_version AS top_index_version,
            rp.policy_version AS relevance_policy_version,
            rp.min_vector_similarity,
            rp.min_keyword_similarity,
            rr.enabled AS rerank_enabled,
            rr.model_name AS rerank_model_name,
            rr.config_version AS rerank_config_version,
            rr.timeout_ms AS rerank_timeout_ms
        FROM release r
        LEFT JOIN release_policy_index ri
          ON ri.release_id = r.release_id
        LEFT JOIN release_policy_relevance rp
          ON rp.release_id = r.release_id
        LEFT JOIN release_policy_rerank rr
          ON rr.release_id = r.release_id
        WHERE r.release_id = %s
    ),
    chunk_stats AS (
        SELECT
            c.doc_id,
            c.chunk_set_version,
            count(*)::integer AS chunk_count,
            encode(
                sha256(
                    convert_to(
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
                        )::text,
                        'UTF8'
                    )
                ),
                'hex'
            ) AS chunks_sha256
        FROM release_policy_doc m
        JOIN policy_chunk c
          ON c.doc_id = m.doc_id
         AND c.chunk_set_version = m.chunk_set_version
        WHERE m.release_id = %s
        GROUP BY c.doc_id, c.chunk_set_version
    ),
    documents AS (
        SELECT COALESCE(
            jsonb_agg(
                jsonb_build_object(
                    'doc_id', m.doc_id,
                    'chunk_set_version', m.chunk_set_version,
                    'document_content_sha256', d.content_sha256,
                    'chunk_set_content_sha256', cs.content_sha256,
                    'chunk_count', COALESCE(
                        chunk_stats.chunk_count,
                        0
                    ),
                    'chunks_sha256', COALESCE(
                        chunk_stats.chunks_sha256,
                        encode(
                            sha256(convert_to('[]', 'UTF8')),
                            'hex'
                        )
                    ),
                    'embedding_model', cs.embedding_model,
                    'embedding_dim', cs.embedding_dim,
                    'index_version', cs.index_version,
                    'document_type', d.document_type,
                    'issuer_type', d.issuer_type,
                    'school_id', d.school_id,
                    'applicability', COALESCE(
                        (
                            SELECT jsonb_agg(
                                jsonb_build_object(
                                    'regions', to_jsonb(pa.regions),
                                    'categories', to_jsonb(pa.categories),
                                    'batches', to_jsonb(pa.batches),
                                    'valid_from', pa.valid_from::text,
                                    'valid_to', pa.valid_to::text
                                )
                                ORDER BY
                                    pa.valid_from,
                                    pa.valid_to NULLS LAST,
                                    pa.id
                            )
                            FROM policy_applicability pa
                            WHERE pa.doc_id = d.id
                        ),
                        '[]'::jsonb
                    )
                )
                ORDER BY m.doc_id
            ),
            '[]'::jsonb
        ) AS value
        FROM release_policy_doc m
        JOIN policy_doc d
          ON d.id = m.doc_id
        JOIN policy_chunk_set cs
          ON cs.chunk_set_version = m.chunk_set_version
         AND cs.doc_id = m.doc_id
        LEFT JOIN chunk_stats
          ON chunk_stats.doc_id = m.doc_id
         AND chunk_stats.chunk_set_version = m.chunk_set_version
        WHERE m.release_id = %s
    )
    SELECT
        release_config.*,
        documents.value AS documents
    FROM release_config
    CROSS JOIN documents
"""

_HAS_POLICY_BINDING_SQL = """
    SELECT
        EXISTS (
            SELECT 1
            FROM release_policy_doc
            WHERE release_id = %s
        )
        OR EXISTS (
            SELECT 1
            FROM release_policy_index
            WHERE release_id = %s
        )
        OR EXISTS (
            SELECT 1
            FROM release_policy_relevance
            WHERE release_id = %s
        )
        OR EXISTS (
            SELECT 1
            FROM release_policy_rerank
            WHERE release_id = %s
        ) AS present
"""


def _snapshot_from_binding_row(
    row: Mapping[str, Any],
    *,
    policy_as_of: date | str,
    top_k: int,
    pool_k: int,
) -> dict[str, Any]:
    relevance = None
    if any(
        row.get(key) is not None
        for key in (
            "relevance_policy_version",
            "min_vector_similarity",
            "min_keyword_similarity",
        )
    ):
        relevance = {
            "policy_version": row.get("relevance_policy_version"),
            "min_vector_similarity": row.get("min_vector_similarity"),
            "min_keyword_similarity": row.get(
                "min_keyword_similarity"
            ),
        }
    rerank = None
    if row.get("rerank_enabled") is not None:
        rerank = {
            "enabled": row.get("rerank_enabled"),
            "model_name": row.get("rerank_model_name"),
            "config_version": row.get("rerank_config_version"),
            "timeout_ms": row.get("rerank_timeout_ms"),
        }
    as_of = (
        policy_as_of.isoformat()
        if isinstance(policy_as_of, date)
        else policy_as_of
    )
    return normalize_policy_snapshot({
        "schema_version": POLICY_SNAPSHOT_SCHEMA_VERSION,
        "policy_as_of": as_of,
        "embedding_model": row.get("top_embedding_model"),
        "embedding_dim": row.get("top_embedding_dim"),
        "index_version": row.get("top_index_version"),
        "relevance": relevance,
        "rerank": rerank,
        "rrf_k": row.get("rrf_k"),
        "top_k": top_k,
        "pool_k": pool_k,
        "documents": list(row.get("documents") or ()),
    })


def load_live_policy_snapshot(
    conn,
    release_id: str,
    *,
    policy_as_of: date | str,
    top_k: int,
    pool_k: int,
) -> dict[str, Any]:
    """读取指定 release 的 live 政策映射、适用域与检索配置。"""
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            _POLICY_SNAPSHOT_BINDING_SQL,
            (release_id, release_id, release_id),
        )
        row = cursor.fetchone()
    if row is None:
        raise PolicySnapshotError(
            f"release does not exist: {release_id}"
        )
    return _snapshot_from_binding_row(
        row,
        policy_as_of=policy_as_of,
        top_k=top_k,
        pool_k=pool_k,
    )


def _has_policy_binding(conn, release_id: str) -> bool:
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            _HAS_POLICY_BINDING_SQL,
            (release_id, release_id, release_id, release_id),
        )
        row = cursor.fetchone()
    return bool(row and row["present"])


def verify_release_policy_snapshot(
    conn,
    release_id: str,
    manifest: Mapping[str, Any] | None,
    *,
    require_snapshot_when_configured: bool = True,
) -> dict[str, Any] | None:
    """确认 manifest 声明的政策快照与 live 数据库完全一致。

    旧 release 没有政策映射时返回 None；一旦存在任何政策检索配置，
    就必须有完整快照，避免历史或未授权配置被静默读取。
    """
    snapshot = parse_release_policy_snapshot(manifest or {})
    if snapshot is None:
        if (
            require_snapshot_when_configured
            and _has_policy_binding(conn, release_id)
        ):
            raise PolicySnapshotError(
                "release has policy configuration but no policy snapshot"
            )
        return None
    live = load_live_policy_snapshot(
        conn,
        release_id,
        policy_as_of=snapshot["policy_as_of"],
        top_k=snapshot["top_k"],
        pool_k=snapshot["pool_k"],
    )
    if live != snapshot:
        raise PolicySnapshotError(
            "live policy configuration does not match release manifest"
        )
    return snapshot
