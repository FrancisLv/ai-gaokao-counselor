"""Release 绑定政策快照的规范化、内容哈希与 manifest 校验。"""
from __future__ import annotations

from datetime import date
import hashlib
import json
import math
import re
from typing import Any, Mapping


POLICY_SNAPSHOT_SCHEMA_VERSION = "release-policy-snapshot-v1"
POLICY_SNAPSHOT_RRF_K = 60
POLICY_SNAPSHOT_DEFAULT_TOP_K = 5
POLICY_SNAPSHOT_DEFAULT_POOL_K = 20
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class PolicySnapshotError(ValueError):
    """政策快照缺失、形状非法或内容哈希不一致。"""

    reason = "POLICY_SNAPSHOT_INVALID"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise PolicySnapshotError(message)


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{label} must be an object")
    return value


def _text(value: Any, label: str) -> str:
    _require(isinstance(value, str), f"{label} must be text")
    cleaned = value.strip()
    _require(bool(cleaned), f"{label} is required")
    return cleaned


def _optional_text(value: Any, label: str) -> str | None:
    if value is None:
        return None
    _require(isinstance(value, str), f"{label} must be text or null")
    cleaned = value.strip()
    return cleaned or None


def _sha256(value: Any, label: str) -> str:
    text = _text(value, label)
    _require(
        bool(_SHA256.fullmatch(text)),
        f"{label} must be 64 lowercase hex characters",
    )
    return text


def _iso_date(value: Any, label: str) -> str:
    text = _text(value, label)
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise PolicySnapshotError(
            f"{label} must be an ISO-8601 date"
        ) from exc
    return parsed.isoformat()


def _optional_iso_date(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _iso_date(value, label)


def _positive_int(value: Any, label: str) -> int:
    _require(
        isinstance(value, int)
        and not isinstance(value, bool)
        and value > 0,
        f"{label} must be a positive integer",
    )
    return value


def _ratio(value: Any, label: str) -> float:
    _require(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and 0 <= float(value) <= 1,
        f"{label} must be between 0 and 1",
    )
    return float(value)


def _string_list(value: Any, label: str) -> list[str]:
    _require(isinstance(value, list), f"{label} must be an array")
    cleaned = sorted({
        _text(item, f"{label} item")
        for item in value
    })
    _require(bool(cleaned), f"{label} must not be empty")
    return cleaned


def _normalize_applicability(
    value: Any,
    label: str,
) -> list[dict[str, Any]]:
    _require(isinstance(value, list), f"{label} must be an array")
    normalized = []
    for index, raw in enumerate(value):
        item = _mapping(raw, f"{label}[{index}]")
        valid_from = _iso_date(
            item.get("valid_from"),
            f"{label}[{index}].valid_from",
        )
        valid_to = _optional_iso_date(
            item.get("valid_to"),
            f"{label}[{index}].valid_to",
        )
        _require(
            valid_to is None or valid_to >= valid_from,
            f"{label}[{index}] valid_to precedes valid_from",
        )
        normalized.append({
            "regions": _string_list(
                item.get("regions"),
                f"{label}[{index}].regions",
            ),
            "categories": _string_list(
                item.get("categories"),
                f"{label}[{index}].categories",
            ),
            "batches": _string_list(
                item.get("batches"),
                f"{label}[{index}].batches",
            ),
            "valid_from": valid_from,
            "valid_to": valid_to,
        })
    return sorted(
        normalized,
        key=lambda item: (
            tuple(item["regions"]),
            tuple(item["categories"]),
            tuple(item["batches"]),
            item["valid_from"],
            item["valid_to"] or "",
        ),
    )


def _normalize_document(
    value: Any,
    *,
    label: str,
    embedding_model: str,
    embedding_dim: int,
    index_version: str,
) -> dict[str, Any]:
    item = _mapping(value, label)
    document_sha = _sha256(
        item.get("document_content_sha256"),
        f"{label}.document_content_sha256",
    )
    chunk_set_sha = _sha256(
        item.get("chunk_set_content_sha256"),
        f"{label}.chunk_set_content_sha256",
    )
    chunks_sha256 = _sha256(
        item.get("chunks_sha256"),
        f"{label}.chunks_sha256",
    )
    _require(
        document_sha == chunk_set_sha,
        f"{label} document and chunk-set content hashes differ",
    )
    doc_embedding_model = _text(
        item.get("embedding_model"),
        f"{label}.embedding_model",
    )
    doc_embedding_dim = _positive_int(
        item.get("embedding_dim"),
        f"{label}.embedding_dim",
    )
    doc_index_version = _text(
        item.get("index_version"),
        f"{label}.index_version",
    )
    _require(
        doc_embedding_model == embedding_model
        and doc_embedding_dim == embedding_dim
        and doc_index_version == index_version,
        f"{label} embedding identity differs from snapshot",
    )
    return {
        "doc_id": _text(item.get("doc_id"), f"{label}.doc_id"),
        "chunk_set_version": _text(
            item.get("chunk_set_version"),
            f"{label}.chunk_set_version",
        ),
        "document_content_sha256": document_sha,
        "chunk_set_content_sha256": chunk_set_sha,
        "chunk_count": _positive_int(
            item.get("chunk_count"),
            f"{label}.chunk_count",
        ),
        "chunks_sha256": chunks_sha256,
        "embedding_model": doc_embedding_model,
        "embedding_dim": doc_embedding_dim,
        "index_version": doc_index_version,
        "document_type": _optional_text(
            item.get("document_type"),
            f"{label}.document_type",
        ),
        "issuer_type": _optional_text(
            item.get("issuer_type"),
            f"{label}.issuer_type",
        ),
        "school_id": _optional_text(
            item.get("school_id"),
            f"{label}.school_id",
        ),
        "applicability": _normalize_applicability(
            item.get("applicability"),
            f"{label}.applicability",
        ),
    }


def _normalize_relevance(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _mapping(value, "policy_snapshot.relevance")
    return {
        "policy_version": _text(
            item.get("policy_version"),
            "policy_snapshot.relevance.policy_version",
        ),
        "min_vector_similarity": _ratio(
            item.get("min_vector_similarity"),
            "policy_snapshot.relevance.min_vector_similarity",
        ),
        "min_keyword_similarity": _ratio(
            item.get("min_keyword_similarity"),
            "policy_snapshot.relevance.min_keyword_similarity",
        ),
    }


def _normalize_rerank(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _mapping(value, "policy_snapshot.rerank")
    enabled = item.get("enabled")
    _require(
        isinstance(enabled, bool),
        "policy_snapshot.rerank.enabled must be boolean",
    )
    model_name = _optional_text(
        item.get("model_name"),
        "policy_snapshot.rerank.model_name",
    )
    config_version = _optional_text(
        item.get("config_version"),
        "policy_snapshot.rerank.config_version",
    )
    timeout_ms = item.get("timeout_ms")
    if timeout_ms is not None:
        timeout_ms = _positive_int(
            timeout_ms,
            "policy_snapshot.rerank.timeout_ms",
        )
    if enabled:
        _require(
            model_name is not None
            and config_version is not None
            and timeout_ms is not None,
            "enabled rerank requires model, config version and timeout",
        )
    return {
        "enabled": enabled,
        "model_name": model_name,
        "config_version": config_version,
        "timeout_ms": timeout_ms,
    }


def normalize_policy_snapshot(
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """返回仅含已校验字段、排序稳定的政策快照。"""
    item = _mapping(payload, "policy_snapshot")
    _require(
        item.get("schema_version") == POLICY_SNAPSHOT_SCHEMA_VERSION,
        "policy snapshot schema_version is unsupported",
    )
    embedding_model = _text(
        item.get("embedding_model"),
        "policy_snapshot.embedding_model",
    )
    embedding_dim = _positive_int(
        item.get("embedding_dim"),
        "policy_snapshot.embedding_dim",
    )
    index_version = _text(
        item.get("index_version"),
        "policy_snapshot.index_version",
    )
    top_k = _positive_int(
        item.get("top_k"),
        "policy_snapshot.top_k",
    )
    pool_k = _positive_int(
        item.get("pool_k"),
        "policy_snapshot.pool_k",
    )
    _require(
        pool_k >= top_k,
        "policy_snapshot.pool_k must be at least top_k",
    )
    rrf_k = _positive_int(
        item.get("rrf_k"),
        "policy_snapshot.rrf_k",
    )
    _require(
        rrf_k == POLICY_SNAPSHOT_RRF_K,
        "policy_snapshot.rrf_k does not match the runtime contract",
    )
    raw_documents = item.get("documents")
    _require(
        isinstance(raw_documents, list),
        "policy_snapshot.documents must be an array",
    )
    documents = [
        _normalize_document(
            raw,
            label=f"policy_snapshot.documents[{index}]",
            embedding_model=embedding_model,
            embedding_dim=embedding_dim,
            index_version=index_version,
        )
        for index, raw in enumerate(raw_documents)
    ]
    documents.sort(key=lambda document: document["doc_id"])
    doc_ids = [document["doc_id"] for document in documents]
    _require(
        len(set(doc_ids)) == len(doc_ids),
        "policy_snapshot.documents contains duplicate doc_id",
    )
    return {
        "schema_version": POLICY_SNAPSHOT_SCHEMA_VERSION,
        "policy_as_of": _iso_date(
            item.get("policy_as_of"),
            "policy_snapshot.policy_as_of",
        ),
        "embedding_model": embedding_model,
        "embedding_dim": embedding_dim,
        "index_version": index_version,
        "relevance": _normalize_relevance(item.get("relevance")),
        "rerank": _normalize_rerank(item.get("rerank")),
        "rrf_k": rrf_k,
        "top_k": top_k,
        "pool_k": pool_k,
        "documents": documents,
    }


def policy_snapshot_sha256(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        normalize_policy_snapshot(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def parse_release_policy_snapshot(
    manifest: Any,
) -> dict[str, Any] | None:
    """兼容无政策快照的旧 release；出现任一快照字段时要求成对且一致。"""
    item = _mapping(manifest, "release manifest")
    has_snapshot = "policy_snapshot" in item
    has_digest = "policy_snapshot_sha256" in item
    if not has_snapshot and not has_digest:
        return None
    _require(
        has_snapshot and has_digest,
        "release policy snapshot and digest must be present together",
    )
    snapshot = normalize_policy_snapshot(item["policy_snapshot"])
    digest = _sha256(
        item["policy_snapshot_sha256"],
        "release manifest policy_snapshot_sha256",
    )
    _require(
        digest == policy_snapshot_sha256(snapshot),
        "release policy snapshot digest does not match its content",
    )
    return snapshot
