#!/usr/bin/env python3
"""非破坏性构建真实 2025 招生章程政策快照。

脚本只追加新的不可变文档、chunk set、chunk 与 STAGING 政策快照 release，
不会重置数据库、改写已发布 release 或按招生计划代码反查学校。
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Iterable
import unicodedata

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
from rag.embedder import Embedder  # noqa: E402
from rag.etl import _split_long_text  # noqa: E402
from rag.policy_retrieval import (  # noqa: E402
    POLICY_RELEVANCE_ANCHOR_GATE_VERSION,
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
CHUNKER_VERSION = "policy-snapshot-chunk-v3-semantic-600"
RELEVANCE_POLICY_VERSION = POLICY_RELEVANCE_ANCHOR_GATE_VERSION
MIN_VECTOR_SIMILARITY = 0.5
MIN_KEYWORD_SIMILARITY = 0.1
TOP_K = POLICY_SNAPSHOT_DEFAULT_TOP_K
POOL_K = POLICY_SNAPSHOT_DEFAULT_POOL_K

SKIP_REASONS = (
    "INVALID_DOCUMENT_METADATA",
    "MISSING_CONTENT_SHA256",
    "MISSING_SOURCE_URI",
    "MISSING_SCHOOL_ID",
    "AMBIGUOUS_SCHOOL_ID",
    "NO_USABLE_CHUNKS",
)

# 源库少数章程把页面标题类型拼进 issuer（如“北京大学普通”“深圳大学夏季普通高考”）。
# 只剥离这份关闭清单中的尾部类型词，再对院校规范全称做精确匹配；不做短名、相似度
# 或任意前缀猜测。
_ISSUER_TITLE_SUFFIXES = tuple(sorted({
    "普通",
    "普通本专科",
    "普通高考",
    "夏季高考",
    "夏季普通高考",
    "普通全日制",
    "全日制普通",
    "全日制普通本专科",
    "普招",
    "本科生",
    "本科、高职(专科)",
    "本、预科",
}, key=len, reverse=True))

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
_NUMBERED_POLICY_LINE_RE = re.compile(
    r"^\s*(?:\d+[、.．]|[一二三四五六七八九十]+[、.．])"
)
_PARAGRAPH_RE = re.compile(r"[^\n]*(?:\n|$)")
_SHORT_CLOSING_CLAUSE_CHARS = 80


@dataclass(frozen=True, slots=True)
class _SourceMaterial:
    content_sha256: str
    school_id: str
    raw_storage_uri: str
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class _SourceMaterialResolution:
    material: _SourceMaterial | None = None
    skip_reason: str | None = None


@dataclass(frozen=True, slots=True)
class _PreparedDocument:
    snapshot_document: dict[str, Any]
    database_document: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _DocumentPreparation:
    prepared: _PreparedDocument | None = None
    skip_reason: str | None = None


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


def _normalized_school_name(value: Any) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or ""))
    return "".join(normalized.split()).strip()


def _load_school_identities(source) -> dict[str, tuple[str, ...]]:
    table_exists = source.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = current_schema()
          AND table_name = 'university'
        """
    ).fetchone()
    if table_exists is None:
        return {}
    rows = source.execute(
        """
        SELECT school_id, name
        FROM university
        WHERE school_id IS NOT NULL
          AND btrim(school_id) <> ''
          AND name IS NOT NULL
          AND btrim(name) <> ''
        ORDER BY school_id, name
        """
    ).fetchall()
    identities: dict[str, set[str]] = {}
    for row in rows:
        normalized = _normalized_school_name(row["name"])
        school_id = str(row["school_id"]).strip()
        if normalized and school_id:
            identities.setdefault(normalized, set()).add(school_id)
    return {
        name: tuple(sorted(school_ids))
        for name, school_ids in identities.items()
    }


def _resolve_school_id(
    *,
    row: dict[str, Any],
    sidecar: dict[str, Any],
    school_identities: dict[str, tuple[str, ...]],
) -> tuple[str, str | None]:
    explicit = str(
        row.get("school_id")
        or sidecar.get("school_id")
        or ""
    ).strip()
    if explicit:
        return explicit, None
    issuer = _normalized_school_name(row.get("issuer"))
    matches = school_identities.get(issuer, ())
    stripped_core = issuer
    if not matches:
        for suffix in _ISSUER_TITLE_SUFFIXES:
            if issuer.endswith(suffix) and len(issuer) > len(suffix):
                stripped_core = issuer[:-len(suffix)]
                matches = school_identities.get(stripped_core, ())
                break
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return "", "AMBIGUOUS_SCHOOL_ID"
    related_ids = {
        school_id
        for name, school_ids in school_identities.items()
        if name.startswith(stripped_core)
        for school_id in school_ids
    }
    if len(related_ids) > 1:
        return "", "AMBIGUOUS_SCHOOL_ID"
    return "", "MISSING_SCHOOL_ID"


def _format_embedding(values) -> str:
    embedding = [float(value) for value in values]
    if (
        len(embedding) != EMBEDDING_DIM
        or not all(math.isfinite(value) for value in embedding)
    ):
        raise RuntimeError(
            "生成的 BGE embedding 维度或数值无效"
        )
    return "[" + ",".join(
        f"{value:.6f}" for value in embedding
    ) + "]"


def _split_snapshot_text(
    text: str,
    max_chars: int = MAX_CHUNK_CHARS,
) -> tuple[str, ...]:
    """按段落和编号子项边界拆分超长快照分块，保持条款上下文完整。"""
    if len(text) <= max_chars:
        return (text,)
    paragraphs = [
        match
        for match in _PARAGRAPH_RE.finditer(text)
        if match.end() > match.start()
    ]
    if len(paragraphs) <= 1:
        return tuple(_split_long_text(text, max_chars))

    groups: list[tuple[int, int]] = []
    current_start: int | None = None
    current_end = 0
    current_has_numbered = False
    for paragraph in paragraphs:
        stripped = paragraph.group().strip()
        is_numbered = bool(
            _NUMBERED_POLICY_LINE_RE.match(stripped)
        )
        if current_start is None:
            current_start = paragraph.start()
            current_end = paragraph.end()
            current_has_numbered = is_numbered
            continue
        if is_numbered:
            current_end = paragraph.end()
            current_has_numbered = True
            continue
        if (
            current_has_numbered
            and len(stripped) <= _SHORT_CLOSING_CLAUSE_CHARS
        ):
            current_end = paragraph.end()
            current_has_numbered = False
            continue
        groups.append((current_start, current_end))
        current_start = paragraph.start()
        current_end = paragraph.end()
        current_has_numbered = False
    if current_start is not None:
        groups.append((current_start, current_end))

    atomic_parts: list[str] = []
    for start, end in groups:
        part = text[start:end]
        if len(part) <= max_chars:
            atomic_parts.append(part)
        else:
            atomic_parts.extend(_split_long_text(part, max_chars))

    chunks: list[str] = []
    buffer = ""
    for part in atomic_parts:
        if not buffer:
            buffer = part
        elif len(buffer) + len(part) <= max_chars:
            buffer += part
        else:
            chunks.append(buffer)
            buffer = part
    if buffer:
        chunks.append(buffer)
    if (
        "".join(chunks) != text
        or any(not part or len(part) > max_chars for part in chunks)
    ):
        return tuple(_split_long_text(text, max_chars))
    return tuple(chunks)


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
    *,
    school_identities: dict[str, tuple[str, ...]],
) -> _SourceMaterialResolution:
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
        return _SourceMaterialResolution(
            skip_reason="MISSING_CONTENT_SHA256",
        )
    sidecar = _read_sidecar(raw_path)
    source_uri = str(
        row.get("source_uri") or sidecar.get("url") or ""
    ).strip()
    if not source_uri:
        return _SourceMaterialResolution(
            skip_reason="MISSING_SOURCE_URI",
        )
    school_id, skip_reason = _resolve_school_id(
        row=row,
        sidecar=sidecar,
        school_identities=school_identities,
    )
    if skip_reason is not None:
        return _SourceMaterialResolution(skip_reason=skip_reason)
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
    return _SourceMaterialResolution(
        material=_SourceMaterial(
            content_sha256=content_sha256,
            school_id=school_id,
            raw_storage_uri=raw_storage_uri,
            fetched_at=fetched_at,
        ),
    )


def _prepare_document(
    row: dict,
    source_chunks: list[dict],
    *,
    school_identities: dict[str, tuple[str, ...]],
) -> _DocumentPreparation:
    source_doc_id = str(row.get("id") or "").strip()
    title = str(row.get("title") or "").strip()
    issuer = str(row.get("issuer") or "").strip()
    if not source_doc_id or not title or not issuer:
        return _DocumentPreparation(
            skip_reason="INVALID_DOCUMENT_METADATA",
        )
    material_resolution = _source_material(
        row,
        school_identities=school_identities,
    )
    material = material_resolution.material
    if material is None:
        return _DocumentPreparation(
            skip_reason=material_resolution.skip_reason,
        )
    content_sha256 = material.content_sha256
    school_id = material.school_id
    raw_storage_uri = material.raw_storage_uri
    fetched_at = material.fetched_at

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
            CHUNKER_VERSION,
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
    for chunk in source_chunks:
        source_chunk_id = str(chunk.get("id") or "").strip()
        text = str(chunk.get("text") or "")
        if not source_chunk_id or not text:
            continue
        if len(text) > MAX_CHUNK_CHARS:
            parts = _split_snapshot_text(
                text,
                MAX_CHUNK_CHARS,
            )
            if (
                not parts
                or "".join(parts) != text
                or any(
                    not 1 <= len(part) <= MAX_CHUNK_CHARS
                    for part in parts
                )
            ):
                raise RuntimeError(
                    "源分块无损拆分失败："
                    f"doc_id={source_doc_id}, "
                    f"chunk_id={source_chunk_id}"
                )
            reused_embedding = False
        else:
            parts = (text,)
            if (
                chunk.get("vector_dim") != EMBEDDING_DIM
                or not str(
                    chunk.get("embedding_text") or ""
                ).strip()
            ):
                raise RuntimeError(
                    "源库存在与 BGE embedding 维度不匹配的分块："
                    f"doc_id={source_doc_id}, "
                    f"chunk_id={chunk.get('id')}"
                )
            reused_embedding = True

        source_char_start = chunk.get("char_start")
        source_char_end = chunk.get("char_end")
        valid_source_offsets = (
            isinstance(source_char_start, int)
            and not isinstance(source_char_start, bool)
            and isinstance(source_char_end, int)
            and not isinstance(source_char_end, bool)
            and source_char_start >= 0
            and source_char_end - source_char_start == len(text)
        )
        offset = 0
        for part_index, part in enumerate(parts):
            if valid_source_offsets:
                char_start = source_char_start + offset
                char_end = char_start + len(part)
            else:
                char_start = None
                char_end = None
            offset += len(part)
            chunk_identity = "|".join((
                chunk_set_version,
                source_chunk_id,
                str(part_index),
                part,
            ))
            chunks.append({
                "id": snapshot_doc_id
                + ":"
                + _sha256_text(chunk_identity)[:20],
                "doc_id": snapshot_doc_id,
                "chunk_set_version": chunk_set_version,
                "section_path": str(
                    chunk.get("section_path") or "正文"
                ),
                "text": part,
                "text_sha256": _sha256_text(part),
                "char_start": char_start,
                "char_end": char_end,
                "embedding_text": (
                    str(chunk["embedding_text"])
                    if reused_embedding
                    else None
                ),
                "source_chunk_id": source_chunk_id,
                "split_source_chunk": len(parts) > 1,
            })
    if not chunks:
        return _DocumentPreparation(skip_reason="NO_USABLE_CHUNKS")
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
    return _DocumentPreparation(
        prepared=_PreparedDocument(
            snapshot_document=snapshot_document,
            database_document=database_document,
        ),
    )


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
    embedder=None,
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
        school_identities = _load_school_identities(source)
        docs_by_id = {
            str(row.get("id") or "").strip(): row
            for row in source_docs
        }
        prepared_documents: list[_PreparedDocument] = []
        skip_reasons = {reason: 0 for reason in SKIP_REASONS}
        snapshot_documents: list[dict[str, Any]] = []
        database_documents: list[dict[str, Any]] = []
        total_chunks = 0
        processed_source_ids: set[str] = set()
        current_doc_id = ""
        current_chunks: list[dict] = []

        def consume_source_document() -> None:
            if not current_doc_id:
                return
            processed_source_ids.add(current_doc_id)
            row = docs_by_id.get(current_doc_id)
            if row is None:
                return
            preparation = _prepare_document(
                row,
                current_chunks,
                school_identities=school_identities,
            )
            if preparation.prepared is None:
                reason = (
                    preparation.skip_reason
                    or "INVALID_DOCUMENT_METADATA"
                )
                skip_reasons[reason] = (
                    skip_reasons.get(reason, 0) + 1
                )
                return
            prepared_documents.append(preparation.prepared)

        for chunk in _iter_source_chunks(source):
            doc_id = str(chunk.get("doc_id") or "").strip()
            if doc_id != current_doc_id:
                consume_source_document()
                current_doc_id = doc_id
                current_chunks = []
            current_chunks.append(chunk)
        consume_source_document()
        skip_reasons["NO_USABLE_CHUNKS"] += sum(
            source_doc_id not in processed_source_ids
            for source_doc_id in docs_by_id
        )

        pending_chunks = [
            chunk
            for prepared in prepared_documents
            for chunk in prepared.database_document["chunks"]
            if chunk["embedding_text"] is None
        ]
        if pending_chunks:
            active_embedder = embedder
            if active_embedder is None:
                active_embedder = Embedder(EMBEDDING_MODEL)
            model_name = getattr(
                active_embedder,
                "model_name",
                None,
            )
            dim = getattr(active_embedder, "dim", None)
            if model_name != EMBEDDING_MODEL or dim != EMBEDDING_DIM:
                raise RuntimeError(
                    "拆分分块 embedding 模型身份不匹配："
                    f"model={model_name}, dim={dim}"
                )
            embeddings = list(active_embedder.encode(
                [chunk["text"] for chunk in pending_chunks]
            ))
            if len(embeddings) != len(pending_chunks):
                raise RuntimeError(
                    "拆分分块 embedding 返回数量不一致"
                )
            for chunk, embedding in zip(
                pending_chunks,
                embeddings,
                strict=True,
            ):
                chunk["embedding_text"] = _format_embedding(embedding)

        split_source_chunk_count = 0
        for prepared in prepared_documents:
            snapshot_document = prepared.snapshot_document
            database_document = prepared.database_document
            split_source_chunk_count += len({
                chunk["source_chunk_id"]
                for chunk in database_document["chunks"]
                if chunk["split_source_chunk"]
            })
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
        "skipped_documents": sum(skip_reasons.values()),
        "skip_reasons": skip_reasons,
        "split_source_chunk_count": split_source_chunk_count,
        "generated_embedding_count": len(pending_chunks),
        "reused_embedding_count": (
            total_chunks - len(pending_chunks)
        ),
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
