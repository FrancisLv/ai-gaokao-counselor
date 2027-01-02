"""RetrievePolicy 外部行为测试：默认不依赖真实数据库或模型。"""
from __future__ import annotations

import unittest
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, datetime, timezone
import hashlib
import os
from pathlib import Path
import threading
import time
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from rag.policy_retrieval import (
    ApplicabilityScope,
    POLICY_RELEVANCE_ANCHOR_GATE_VERSION,
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    RetrievePolicy,
)

TEST_DSN = os.getenv("ORCHESTRATOR_TEST_DSN")
ROOT = Path(__file__).resolve().parents[3]


class FakeCursor:
    def __init__(self, responses, policy_binding=None):
        self._responses = iter(responses)
        self._policy_binding = policy_binding
        self._current = None
        self.sql = ()
        self.params = ()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.sql = (*self.sql, sql)
        self.params = (*self.params, params)
        normalized = " ".join(sql.split())
        if normalized.startswith(
            (
                "SET TRANSACTION ",
                "SELECT NULL::vector <=>",
                "SELECT set_config(",
            )
        ):
            self._current = {}
        elif (
            self._policy_binding is not None
            and "WITH release_config AS (" in normalized
        ):
            self._current = dict(self._policy_binding)
        else:
            self._current = next(self._responses)
        if (
            isinstance(self._current, dict)
            and "status" in self._current
            and "revoked_at" in self._current
        ):
            self._current.setdefault("rrf_k", 60)
        if isinstance(self._current, BaseException):
            raise self._current

    def fetchone(self):
        return self._current if isinstance(self._current, Mapping) else None

    def fetchall(self):
        return self._current if isinstance(self._current, list) else []


class FakeConnection:
    def __init__(self, *responses):
        items = list(responses)
        release = next(
            (
                dict(item)
                for item in items
                if isinstance(item, Mapping)
                and "status" in item
                and "revoked_at" in item
            ),
            {"status": "PUBLISHED", "revoked_at": None},
        )
        identity = next(
            (
                item
                for item in items
                if isinstance(item, Mapping)
                and {
                    "embedding_model",
                    "embedding_dim",
                    "index_version",
                }.issubset(item)
            ),
            {
                "embedding_model": "deterministic-test",
                "embedding_dim": 1024,
                "index_version": "idx-v1",
            },
        )
        snapshot = {
            "schema_version": "release-policy-snapshot-v1",
            "policy_as_of": "2025-11-19",
            "embedding_model": identity["embedding_model"],
            "embedding_dim": identity["embedding_dim"],
            "index_version": identity["index_version"],
            "relevance": (
                {
                    "policy_version": release.get(
                        "relevance_policy_version"
                    ),
                    "min_vector_similarity": release.get(
                        "min_vector_similarity"
                    ),
                    "min_keyword_similarity": release.get(
                        "min_keyword_similarity"
                    ),
                }
                if any(
                    release.get(key) is not None
                    for key in (
                        "relevance_policy_version",
                        "min_vector_similarity",
                        "min_keyword_similarity",
                    )
                )
                else None
            ),
            "rerank": (
                {
                    "enabled": release.get("rerank_enabled"),
                    "model_name": release.get("rerank_model"),
                    "config_version": release.get(
                        "rerank_config_version"
                    ),
                    "timeout_ms": release.get("rerank_timeout_ms"),
                }
                if release.get("rerank_enabled") is not None
                else None
            ),
            "rrf_k": release.get("rrf_k", 60),
            "top_k": 5,
            "pool_k": 20,
            "documents": [],
        }
        from eval.policy_snapshot import policy_snapshot_sha256

        try:
            digest = policy_snapshot_sha256(snapshot)
        except ValueError:
            import hashlib
            import json

            digest = hashlib.sha256(
                json.dumps(
                    snapshot,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
        manifest = release.get("manifest")
        if manifest is None:
            release["manifest"] = {
                "policy_snapshot": snapshot,
                "policy_snapshot_sha256": digest,
            }
        for index, item in enumerate(items):
            if (
                isinstance(item, Mapping)
                and "status" in item
                and "revoked_at" in item
            ):
                items[index] = release
                break
        policy_binding = {
            "release_id": "rel-test",
            "rrf_k": snapshot["rrf_k"],
            "top_embedding_model": snapshot["embedding_model"],
            "top_embedding_dim": snapshot["embedding_dim"],
            "top_index_version": snapshot["index_version"],
            "relevance_policy_version": (
                snapshot["relevance"] or {}
            ).get("policy_version"),
            "min_vector_similarity": (
                snapshot["relevance"] or {}
            ).get("min_vector_similarity"),
            "min_keyword_similarity": (
                snapshot["relevance"] or {}
            ).get("min_keyword_similarity"),
            "rerank_enabled": (
                snapshot["rerank"] or {}
            ).get("enabled"),
            "rerank_model_name": (
                snapshot["rerank"] or {}
            ).get("model_name"),
            "rerank_config_version": (
                snapshot["rerank"] or {}
            ).get("config_version"),
            "rerank_timeout_ms": (
                snapshot["rerank"] or {}
            ).get("timeout_ms"),
            "documents": [],
        }
        self.cursor_obj = FakeCursor(items, policy_binding)

    def cursor(self, row_factory=None):
        return self.cursor_obj

    def transaction(self):
        return nullcontext()


class DeterministicEmbedder:
    def __init__(self, model_name="deterministic-test", dim=1024, vector=None):
        self.model_name = model_name
        self.dim = dim
        self.vector = list(vector or [0.0] * dim)
        self.calls = 0

    def encode_single(self, text):
        self.calls += 1
        return list(self.vector)


class FailingEmbedder(DeterministicEmbedder):
    def encode_single(self, text):
        self.calls += 1
        raise RuntimeError("deterministic embedding outage")


class DeterministicReranker:
    model_name = "deterministic-reranker"
    config_version = "rerank-config-v1"

    def __init__(self, order=None):
        self.order = order
        self.calls = []

    def rerank(self, query_text, candidates):
        inputs = tuple(candidates)
        self.calls.append((query_text, inputs))
        if callable(self.order):
            return self.order(inputs)
        if self.order is not None:
            return list(self.order)
        return [chunk_id for chunk_id, _text in reversed(inputs)]


class SlowReranker(DeterministicReranker):
    def rerank(self, query_text, candidates):
        self.calls.append((query_text, tuple(candidates)))
        time.sleep(0.05)
        return [chunk_id for chunk_id, _text in reversed(candidates)]


class UnavailableReranker:
    model_name = "deterministic-reranker"
    config_version = "rerank-config-v1"


class PolicyRetrievalTests(unittest.TestCase):
    def query(self, **changes) -> PolicyRetrievalQuery:
        values = {
            "principal_id": "principal-test",
            "query_text": "转专业政策",
            "scope": ApplicabilityScope(
                province="湖南",
                application_year=2025,
                category="物理类",
                batch="本科批",
            ),
            "release_id": "rel-test",
            "mode": "keyword",
        }
        values.update(changes)
        return PolicyRetrievalQuery(**values)

    def evidence_row(self, chunk_id: str) -> dict:
        text = f"{chunk_id}：学生可以申请转专业。"
        return {
            "chunk_id": chunk_id,
            "doc_id": f"doc-{chunk_id}",
            "section_path": "第二章 > 转专业",
            "text": text,
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "char_start": 0,
            "char_end": len(text),
            "chunk_set_version": f"{chunk_id}-chunks",
            "title": "湖南测试大学2025年招生章程",
            "document_type": "charter",
            "issuer": "湖南测试大学",
            "issuer_type": "university",
            "issuer_id": "school-1001",
            "school_id": "1001",
            "source_uri": "https://example.invalid/charter",
            "raw_storage_uri": "s3://bucket/charter.txt",
            "fetched_at": datetime(
                2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc
            ),
            "content_sha256": "a" * 64,
            "regions": ["湖南"],
            "categories": ["物理类"],
            "batches": ["本科批"],
            "valid_from": date(2025, 1, 1),
            "valid_to": date(2025, 12, 31),
            "candidate_count": 2,
        }

    def evidence_row_with_text(
        self,
        chunk_id: str,
        text: str,
    ) -> dict:
        row = self.evidence_row(chunk_id)
        row["text"] = text
        row["text_sha256"] = hashlib.sha256(
            text.encode("utf-8")
        ).hexdigest()
        row["char_end"] = len(text)
        return row

    def hybrid_connection(
        self,
        *,
        rerank_enabled=None,
        rerank_model=None,
        rerank_config_version=None,
        rerank_timeout_ms=None,
        relevance_policy_version=None,
        min_vector_similarity=None,
        min_keyword_similarity=None,
        vector_rows=None,
        keyword_rows=None,
    ):
        release = {"status": "PUBLISHED", "revoked_at": None}
        if rerank_enabled is not None:
            release.update(
                {
                    "rerank_enabled": rerank_enabled,
                    "rerank_model": rerank_model,
                    "rerank_config_version": rerank_config_version,
                    "rerank_timeout_ms": rerank_timeout_ms,
                }
            )
        if relevance_policy_version is not None:
            release.update(
                {
                    "relevance_policy_version": relevance_policy_version,
                    "min_vector_similarity": min_vector_similarity,
                    "min_keyword_similarity": min_keyword_similarity,
                }
            )
        return FakeConnection(
            release,
            {
                "embedding_model": "deterministic-test",
                "embedding_dim": 1024,
                "index_version": "idx-v1",
            },
            [],
            list(vector_rows or ()),
            list(keyword_rows or ()),
        )

    def test_unpublished_release_is_unavailable(self):
        result = RetrievePolicy(
            FakeConnection({"status": "STAGING", "revoked_at": None})
        ).retrieve(self.query())

        self.assertEqual(result.status, "RELEASE_UNAVAILABLE")
        self.assertEqual(result.release_id, "rel-test")
        self.assertEqual(result.evidence, ())

    def test_explicit_evaluation_release_can_read_staging_snapshot(self):
        row = self.evidence_row("chunk-staging")
        result = RetrievePolicy(
            FakeConnection(
                {"status": "STAGING", "revoked_at": None},
                [row],
            ),
            today=lambda: date(2025, 11, 19),
            evaluation_release_id="rel-test",
        ).retrieve(self.query(mode="keyword"))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(result.release_id, "rel-test")
        self.assertEqual(
            result.evidence[0].document.chunk_id,
            "chunk-staging",
        )

    def test_staging_allowance_does_not_apply_to_other_releases(self):
        result = RetrievePolicy(
            FakeConnection({"status": "STAGING", "revoked_at": None}),
            evaluation_release_id="other-release",
        ).retrieve(self.query())

        self.assertEqual(result.status, "RELEASE_UNAVAILABLE")
        self.assertEqual(result.evidence, ())

    def test_strict_evaluation_does_not_degrade_vector_failure_to_keyword(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                    [],
                ),
                embedder=FailingEmbedder(),
                today=lambda: date(2025, 11, 19),
                fail_on_vector_unavailable=True,
            ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            raised.exception.reason,
            "VECTOR_UNAVAILABLE",
        )

    def test_evaluation_release_enables_strict_vector_contract(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "STAGING", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                    [],
                ),
                embedder=FailingEmbedder(),
                today=lambda: date(2025, 11, 19),
                evaluation_release_id="rel-test",
            ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            raised.exception.reason,
            "VECTOR_UNAVAILABLE",
        )

    def test_database_failure_before_release_validation_is_a_technical_failure(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    psycopg.OperationalError("deterministic database outage")
                )
            ).retrieve(self.query())

        self.assertEqual(raised.exception.reason, "RETRIEVAL_UNAVAILABLE")

    def test_keyword_query_failure_is_a_technical_failure(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    psycopg.OperationalError("deterministic keyword outage"),
                )
            ).retrieve(self.query())

        self.assertEqual(raised.exception.reason, "KEYWORD_UNAVAILABLE")

    def test_missing_or_unsupported_scope_is_rejected_without_defaults(self):
        published = {"status": "PUBLISHED", "revoked_at": None}
        cases = (
            ApplicabilityScope("湖南", None, "物理类", "本科批"),
            ApplicabilityScope("湖北", 2025, "物理类", "本科批"),
            ApplicabilityScope("湖南", 2025, "艺术类", "本科批"),
            ApplicabilityScope("湖南", 2025, "物理类", "专科批"),
        )
        for scope in cases:
            with self.subTest(scope=scope):
                result = RetrievePolicy(FakeConnection(published)).retrieve(
                    self.query(scope=scope)
                )
                self.assertEqual(result.status, "UNSUPPORTED_SCOPE")
                self.assertEqual(result.evidence, ())

    def test_vector_mode_returns_the_same_stable_document_evidence(self):
        row = {
            "chunk_id": "chunk-a",
            "doc_id": "doc-a",
            "section_path": "第二章 > 转专业",
            "text": "第一条 学生可以申请转专业。",
            "text_sha256": "74c7043699be90ad02a14a796532109e54f9d3eb936dde9a24e41cea6acc1eea",
            "char_start": 100,
            "char_end": 114,
            "chunk_set_version": "chunkset-a",
            "title": "湖南测试大学2025年招生章程",
            "document_type": "charter",
            "issuer": "湖南测试大学",
            "issuer_type": "university",
            "issuer_id": "school-1001",
            "school_id": "1001",
            "source_uri": "https://example.invalid/charter",
            "raw_storage_uri": "s3://bucket/charter.txt",
            "fetched_at": datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            "content_sha256": "a" * 64,
            "regions": ["湖南"],
            "categories": ["物理类"],
            "batches": ["本科批"],
            "valid_from": date(2025, 1, 1),
            "valid_to": date(2025, 12, 31),
            "vector_distance": 0.1,
            "candidate_count": 1,
        }
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [row],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="vector"))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(result.release_id, "rel-test")
        self.assertEqual(
            [item.evidence_id for item in result.evidence],
            [
                "evidence_1cdc6455cab9c62515557ed6763c1607fa27c79b4fbb2ec7a6c8eaf41c21da37"
            ],
        )
        self.assertEqual(result.evidence[0].document.excerpt, row["text"])
        self.assertEqual(result.diagnostics.vector_candidates, 1)
        self.assertEqual(result.diagnostics.keyword_candidates, 0)

    def test_vector_top_k_is_an_upper_bound_after_relevance_filtering(self):
        strong = self.evidence_row("chunk-strong")
        strong["vector_distance"] = 0.1
        weak = self.evidence_row("chunk-weak")
        weak["vector_distance"] = 0.8
        result = RetrievePolicy(
            FakeConnection(
                {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "relevance_policy_version": "relevance-v1",
                    "min_vector_similarity": 0.5,
                    "min_keyword_similarity": 0.1,
                },
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [strong, weak],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="vector", top_k=5))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-strong"],
        )
        self.assertEqual(result.diagnostics.relevance_filtered_candidates, 1)
        self.assertEqual(
            result.diagnostics.relevance_policy_version,
            "relevance-v1",
        )

    def test_keyword_relevance_filtering_discards_weak_similarity_matches(self):
        strong = self.evidence_row("chunk-strong")
        strong["keyword_similarity"] = 0.7
        weak = self.evidence_row("chunk-weak")
        weak["keyword_similarity"] = 0.05
        result = RetrievePolicy(
            FakeConnection(
                {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "relevance_policy_version": "relevance-v1",
                    "min_vector_similarity": 0.5,
                    "min_keyword_similarity": 0.1,
                },
                [strong, weak],
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="keyword", top_k=5))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-strong"],
        )
        self.assertEqual(result.diagnostics.relevance_filtered_candidates, 1)

    def test_invalid_relevance_policy_is_a_config_mismatch(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {
                        "status": "PUBLISHED",
                        "revoked_at": None,
                        "relevance_policy_version": "relevance-v1",
                        "min_vector_similarity": -0.1,
                        "min_keyword_similarity": 0.1,
                    }
                )
            ).retrieve(self.query(mode="keyword"))

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_vector_relevance_filtering_can_result_in_no_evidence(self):
        weak_one = self.evidence_row("chunk-weak-1")
        weak_one["vector_distance"] = 0.8
        weak_two = self.evidence_row("chunk-weak-2")
        weak_two["vector_distance"] = 0.9
        result = RetrievePolicy(
            FakeConnection(
                {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "relevance_policy_version": "relevance-v1",
                    "min_vector_similarity": 0.5,
                    "min_keyword_similarity": 0.1,
                },
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [weak_one, weak_two],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="vector", top_k=5))

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(result.diagnostics.vector_candidates, 2)
        self.assertEqual(result.diagnostics.relevance_filtered_candidates, 2)
        self.assertEqual(
            result.diagnostics.relevance_policy_version,
            "relevance-v1",
        )

    def test_hybrid_filters_each_channel_before_rrf(self):
        vector_strong = self.evidence_row("chunk-vector-strong")
        vector_strong["vector_distance"] = 0.1
        vector_weak = self.evidence_row("chunk-vector-weak")
        vector_weak["vector_distance"] = 0.8
        keyword_weak = self.evidence_row("chunk-keyword-weak")
        keyword_weak["keyword_similarity"] = 0.05
        result = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version="relevance-v1",
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[vector_strong, vector_weak],
                keyword_rows=[keyword_weak],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid", top_k=5))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-vector-strong"],
        )
        self.assertEqual(result.diagnostics.relevance_filtered_candidates, 2)
        self.assertEqual(
            result.diagnostics.relevance_policy_version,
            "relevance-v1",
        )

    def test_section_path_keywords_reach_both_hybrid_channels(self):
        row = self.evidence_row("chunk-admission")
        row["section_path"] = "第四章 录取 > 第十四条"
        row["vector_distance"] = 0.1
        row["keyword_similarity"] = 0.8
        connection = self.hybrid_connection(
            vector_rows=[row],
            keyword_rows=[row],
        )
        result = RetrievePolicy(
            connection,
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                mode="hybrid",
                section_path_keywords=("录取", "录取规则"),
            )
        )

        self.assertEqual(result.status, "FOUND")
        filtered_calls = [
            (sql, params)
            for sql, params in zip(
                connection.cursor_obj.sql,
                connection.cursor_obj.params,
            )
            if "c.section_path ILIKE" in sql
        ]
        self.assertEqual(len(filtered_calls), 2)
        for sql, params in filtered_calls:
            self.assertIn(
                "unnest(%(section_path_keywords)s::text[])",
                sql,
            )
            self.assertEqual(
                params["section_path_keywords"],
                ["录取", "录取规则"],
            )

    def test_explicit_height_bmi_query_without_supporting_clause_is_no_evidence(
        self,
    ):
        general = self.evidence_row_with_text(
            "chunk-general",
            "专业录取的特殊要求和限制条件。",
        )
        general["vector_distance"] = 0.35
        result = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version=(
                    POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                ),
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[general],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text=(
                    "北京工业大学 203专业组对身高和BMI有什么资格限制？"
                ),
                mode="hybrid",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(
            result.diagnostics.relevance_filtered_candidates,
            1,
        )

    def test_explicit_policy_constraint_groups_allow_split_evidence_but_require_all(
        self,
    ):
        vision = self.evidence_row_with_text(
            "chunk-vision",
            "不接收色盲色弱考生就读。",
        )
        vision["vector_distance"] = 0.1
        health = self.evidence_row_with_text(
            "chunk-health",
            "录取考生须参加统一体检。",
        )
        health["vector_distance"] = 0.2

        found = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version=(
                    POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                ),
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[vision, health],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text="该专业组对体检和色觉有什么限制？",
                mode="hybrid",
                top_k=5,
            )
        )
        missing_group = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version=(
                    POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                ),
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[vision],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text="该专业组对体检和色觉有什么限制？",
                mode="hybrid",
                top_k=5,
            )
        )

        self.assertEqual(found.status, "FOUND")
        self.assertEqual(
            {item.document.chunk_id for item in found.evidence},
            {"chunk-vision", "chunk-health"},
        )
        self.assertEqual(missing_group.status, "NO_EVIDENCE")
        self.assertEqual(
            missing_group.diagnostics.relevance_filtered_candidates,
            1,
        )

    def test_policy_constraint_anchors_match_documented_language_synonyms(
        self,
    ):
        language_score = self.evidence_row_with_text(
            "chunk-language-score",
            "该学院录取考生的外语单科高考成绩不得低于110分。",
        )
        language_score["keyword_similarity"] = 0.6
        result = RetrievePolicy(
            FakeConnection(
                {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "relevance_policy_version": (
                        POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                    ),
                    "min_vector_similarity": 0.5,
                    "min_keyword_similarity": 0.1,
                },
                [language_score],
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text="英语单科成绩 110 分是什么要求？",
                mode="keyword",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-language-score"],
        )

    def test_color_vision_anchor_accepts_colour_identification_clause(self):
        colour_identification = self.evidence_row_with_text(
            "chunk-colour",
            "不能准确在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种"
            "颜色的数码、字母者谨慎填报；健康状况不符合者原则上不予录取。",
        )
        colour_identification["vector_distance"] = 0.1
        result = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version=(
                    POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                ),
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[colour_identification],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text=(
                    "湖南农业大学 112专业组对色盲、色弱或健康状况"
                    "有哪些限制？"
                ),
                mode="hybrid",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-colour"],
        )

    def test_generic_qualification_question_does_not_enable_anchor_filter(self):
        general = self.evidence_row_with_text(
            "chunk-general-qualification",
            "专业录取的特殊要求和限制条件。",
        )
        general["vector_distance"] = 0.1
        result = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version=(
                    POLICY_RELEVANCE_ANCHOR_GATE_VERSION
                ),
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[general],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text="北京工业大学 203专业组有哪些资格限制？",
                mode="hybrid",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-general-qualification"],
        )
        self.assertEqual(
            result.diagnostics.relevance_filtered_candidates,
            0,
        )

    def test_relevance_v1_release_keeps_anchor_gate_disabled(self):
        general = self.evidence_row_with_text(
            "chunk-v1-general",
            "专业录取的特殊要求和限制条件。",
        )
        general["vector_distance"] = 0.35

        result = RetrievePolicy(
            self.hybrid_connection(
                relevance_policy_version="m4a-relevance-v1",
                min_vector_similarity=0.5,
                min_keyword_similarity=0.1,
                vector_rows=[general],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            self.query(
                query_text=(
                    "北京工业大学 203专业组对身高和BMI有什么资格限制？"
                ),
                mode="hybrid",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-v1-general"],
        )
        self.assertEqual(
            result.diagnostics.relevance_filtered_candidates,
            0,
        )

    def test_vector_mode_rejects_a_chunk_set_outside_the_release_index_identity(self):
        embedder = DeterministicEmbedder()
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                    [
                        {
                            "chunk_set_version": "chunkset-a",
                            "embedding_model": "deterministic-test",
                            "embedding_dim": 1024,
                            "index_version": "idx-v2",
                        }
                    ],
                ),
                embedder=embedder,
            ).retrieve(self.query(mode="vector"))

        self.assertEqual(raised.exception.reason, "INDEX_MODEL_MISMATCH")
        self.assertEqual(embedder.calls, 0)

    def test_vector_model_failure_is_a_technical_fault_not_no_evidence(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                    [],
                ),
                embedder=FailingEmbedder(),
            ).retrieve(self.query(mode="vector"))

        self.assertEqual(raised.exception.reason, "VECTOR_UNAVAILABLE")

    def test_vector_query_failure_is_a_technical_fault_not_no_evidence(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                    [],
                    psycopg.OperationalError("deterministic vector query outage"),
                ),
                embedder=DeterministicEmbedder(),
            ).retrieve(self.query(mode="vector"))

        self.assertEqual(raised.exception.reason, "VECTOR_UNAVAILABLE")

    def test_vector_without_an_embedder_is_unavailable_not_a_model_mismatch(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    {
                        "embedding_model": "deterministic-test",
                        "embedding_dim": 1024,
                        "index_version": "idx-v1",
                    },
                )
            ).retrieve(self.query(mode="vector"))

        self.assertEqual(raised.exception.reason, "VECTOR_UNAVAILABLE")

    def test_vector_rejects_a_query_model_or_dimension_that_differs_from_release(self):
        for embedder in (
            DeterministicEmbedder(model_name="other-model"),
            DeterministicEmbedder(dim=3, vector=[1.0, 0.0, 0.0]),
        ):
            with self.subTest(embedder=embedder):
                with self.assertRaises(PolicyRetrievalError) as raised:
                    RetrievePolicy(
                        FakeConnection(
                            {"status": "PUBLISHED", "revoked_at": None},
                            {
                                "embedding_model": "deterministic-test",
                                "embedding_dim": 1024,
                                "index_version": "idx-v1",
                            },
                        ),
                        embedder=embedder,
                    ).retrieve(self.query(mode="vector"))

                self.assertEqual(
                    raised.exception.reason,
                    "INDEX_MODEL_MISMATCH",
                )
                self.assertEqual(embedder.calls, 0)

    def test_no_keyword_candidate_is_no_evidence(self):
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                [],
            )
        ).retrieve(self.query())

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(result.diagnostics.keyword_candidates, 0)

    def test_hybrid_uses_one_based_rrf_with_stable_chunk_tiebreak(self):
        dual_rank_one_and_two = self.evidence_row("chunk-b")
        vector_only_rank_two = self.evidence_row("chunk-a")
        keyword_only_rank_one = self.evidence_row("chunk-c")
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [dual_rank_one_and_two, vector_only_rank_two],
                [keyword_only_rank_one, dual_rank_one_and_two],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "FOUND")
        # b=1/61+1/62, c=1/61, a=1/62.
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-b", "chunk-c", "chunk-a"],
        )
        self.assertEqual(result.diagnostics.vector_candidates, 2)
        self.assertEqual(result.diagnostics.keyword_candidates, 2)
        self.assertIsNone(result.diagnostics.degraded_reason)

    def test_hybrid_rerank_reorders_only_the_rrf_pool_and_reports_identity(self):
        dual_rank_one_and_two = self.evidence_row("chunk-b")
        vector_only_rank_two = self.evidence_row("chunk-a")
        keyword_only_rank_one = self.evidence_row("chunk-c")
        baseline = RetrievePolicy(
            self.hybrid_connection(
                vector_rows=[dual_rank_one_and_two, vector_only_rank_two],
                keyword_rows=[keyword_only_rank_one, dual_rank_one_and_two],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid", top_k=3))
        reranker = DeterministicReranker()
        result = RetrievePolicy(
            FakeConnection(
                {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "rerank_enabled": True,
                    "rerank_model": "deterministic-reranker",
                    "rerank_config_version": "rerank-config-v1",
                    "rerank_timeout_ms": 100,
                },
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [dual_rank_one_and_two, vector_only_rank_two],
                [keyword_only_rank_one, dual_rank_one_and_two],
            ),
            embedder=DeterministicEmbedder(),
            reranker=reranker,
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid", top_k=3))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-a", "chunk-c", "chunk-b"],
        )
        self.assertEqual(
            reranker.calls[0][1],
            (
                ("chunk-b", dual_rank_one_and_two["text"]),
                ("chunk-c", keyword_only_rank_one["text"]),
                ("chunk-a", vector_only_rank_two["text"]),
            ),
        )
        baseline_identity = {
            item.document.chunk_id: (
                item.evidence_id,
                item.content_sha256,
                item.document.excerpt,
                item.document.char_start,
                item.document.char_end,
                item.document.applicability,
            )
            for item in baseline.evidence
        }
        reranked_identity = {
            item.document.chunk_id: (
                item.evidence_id,
                item.content_sha256,
                item.document.excerpt,
                item.document.char_start,
                item.document.char_end,
                item.document.applicability,
            )
            for item in result.evidence
        }
        self.assertEqual(reranked_identity, baseline_identity)
        self.assertTrue(result.diagnostics.rerank_enabled)
        self.assertEqual(
            result.diagnostics.rerank_model,
            "deterministic-reranker",
        )
        self.assertEqual(
            result.diagnostics.rerank_config_version,
            "rerank-config-v1",
        )
        self.assertEqual(result.diagnostics.rerank_timeout_ms, 100)
        self.assertIsNone(result.diagnostics.degraded_reason)

    def test_hybrid_rerank_is_off_unless_release_explicitly_enables_it(self):
        dual = self.evidence_row("chunk-b")
        vector_only = self.evidence_row("chunk-a")
        keyword_only = self.evidence_row("chunk-c")
        reranker = DeterministicReranker()

        for rerank_enabled in (None, False):
            with self.subTest(rerank_enabled=rerank_enabled):
                result = RetrievePolicy(
                    self.hybrid_connection(
                        rerank_enabled=rerank_enabled,
                        rerank_model=(
                            "deterministic-reranker"
                            if rerank_enabled is False
                            else None
                        ),
                        rerank_config_version=(
                            "rerank-config-v1"
                            if rerank_enabled is False
                            else None
                        ),
                        rerank_timeout_ms=(
                            100 if rerank_enabled is False else None
                        ),
                        vector_rows=[dual, vector_only],
                        keyword_rows=[keyword_only, dual],
                    ),
                    embedder=DeterministicEmbedder(),
                    reranker=reranker,
                    today=lambda: date(2025, 11, 19),
                ).retrieve(self.query(mode="hybrid"))

                self.assertEqual(result.status, "FOUND")
                self.assertEqual(
                    [item.document.chunk_id for item in result.evidence],
                    ["chunk-b", "chunk-c", "chunk-a"],
                )
                self.assertFalse(result.diagnostics.rerank_enabled)
                self.assertIsNone(result.diagnostics.degraded_reason)
        self.assertEqual(reranker.calls, [])

    def test_hybrid_rerank_timeout_preserves_the_complete_rrf_evidence(self):
        dual = self.evidence_row("chunk-b")
        vector_only = self.evidence_row("chunk-a")
        keyword_only = self.evidence_row("chunk-c")
        baseline = RetrievePolicy(
            self.hybrid_connection(
                vector_rows=[dual, vector_only],
                keyword_rows=[keyword_only, dual],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))
        result = RetrievePolicy(
            self.hybrid_connection(
                rerank_enabled=True,
                rerank_model="deterministic-reranker",
                rerank_config_version="rerank-config-v1",
                rerank_timeout_ms=5,
                vector_rows=[dual, vector_only],
                keyword_rows=[keyword_only, dual],
            ),
            embedder=DeterministicEmbedder(),
            reranker=SlowReranker(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-b", "chunk-c", "chunk-a"],
        )
        self.assertEqual(
            [item.evidence_id for item in result.evidence],
            [item.evidence_id for item in baseline.evidence],
        )
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "RERANK_TIMEOUT",
        )

    def test_hybrid_rerank_failure_preserves_the_complete_rrf_evidence(self):
        dual = self.evidence_row("chunk-b")
        vector_only = self.evidence_row("chunk-a")
        keyword_only = self.evidence_row("chunk-c")

        def fail(_inputs):
            raise RuntimeError("deterministic rerank outage")

        result = RetrievePolicy(
            self.hybrid_connection(
                rerank_enabled=True,
                rerank_model="deterministic-reranker",
                rerank_config_version="rerank-config-v1",
                rerank_timeout_ms=100,
                vector_rows=[dual, vector_only],
                keyword_rows=[keyword_only, dual],
            ),
            embedder=DeterministicEmbedder(),
            reranker=DeterministicReranker(order=fail),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-b", "chunk-c", "chunk-a"],
        )
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "RERANK_FAILED",
        )

    def test_invalid_rerank_orders_are_rejected_without_partial_application(self):
        dual = self.evidence_row("chunk-b")
        vector_only = self.evidence_row("chunk-a")
        keyword_only = self.evidence_row("chunk-c")
        rrf_ids = ["chunk-b", "chunk-c", "chunk-a"]
        baseline = RetrievePolicy(
            self.hybrid_connection(
                vector_rows=[dual, vector_only],
                keyword_rows=[keyword_only, dual],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))
        invalid_orders = {
            "duplicate": ["chunk-b", "chunk-b", "chunk-a"],
            "unknown": ["chunk-outside", "chunk-c", "chunk-a"],
            "missing": ["chunk-b", "chunk-c"],
        }

        for label, invalid_order in invalid_orders.items():
            with self.subTest(label=label):
                result = RetrievePolicy(
                    self.hybrid_connection(
                        rerank_enabled=True,
                        rerank_model="deterministic-reranker",
                        rerank_config_version="rerank-config-v1",
                        rerank_timeout_ms=100,
                        vector_rows=[dual, vector_only],
                        keyword_rows=[keyword_only, dual],
                    ),
                    embedder=DeterministicEmbedder(),
                    reranker=DeterministicReranker(order=invalid_order),
                    today=lambda: date(2025, 11, 19),
                ).retrieve(self.query(mode="hybrid"))

                self.assertEqual(
                    [item.document.chunk_id for item in result.evidence],
                    rrf_ids,
                )
                self.assertEqual(
                    [item.evidence_id for item in result.evidence],
                    [item.evidence_id for item in baseline.evidence],
                )
                self.assertEqual(
                    result.diagnostics.degraded_reason,
                    "RERANK_INVALID_OUTPUT",
                )

    def test_hybrid_rerank_identity_mismatch_uses_rrf_without_calling_model(self):
        dual = self.evidence_row("chunk-b")
        reranker = DeterministicReranker()
        result = RetrievePolicy(
            self.hybrid_connection(
                rerank_enabled=True,
                rerank_model="different-reranker",
                rerank_config_version="rerank-config-v1",
                rerank_timeout_ms=100,
                vector_rows=[dual],
                keyword_rows=[dual],
            ),
            embedder=DeterministicEmbedder(),
            reranker=reranker,
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-b"],
        )
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "RERANK_UNAVAILABLE",
        )
        self.assertEqual(reranker.calls, [])

    def test_hybrid_rerank_adapter_without_callable_falls_back_to_rrf(self):
        dual = self.evidence_row("chunk-b")
        result = RetrievePolicy(
            self.hybrid_connection(
                rerank_enabled=True,
                rerank_model="deterministic-reranker",
                rerank_config_version="rerank-config-v1",
                rerank_timeout_ms=100,
                vector_rows=[dual],
                keyword_rows=[dual],
            ),
            embedder=DeterministicEmbedder(),
            reranker=UnavailableReranker(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-b"],
        )
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "RERANK_UNAVAILABLE",
        )

    def test_enabled_rerank_does_not_invoke_on_an_empty_rrf_pool(self):
        reranker = DeterministicReranker()
        result = RetrievePolicy(
            self.hybrid_connection(
                rerank_enabled=True,
                rerank_model="deterministic-reranker",
                rerank_config_version="rerank-config-v1",
                rerank_timeout_ms=100,
            ),
            embedder=DeterministicEmbedder(),
            reranker=reranker,
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertTrue(result.diagnostics.rerank_enabled)
        self.assertIsNone(result.diagnostics.degraded_reason)
        self.assertEqual(reranker.calls, [])

    def test_hybrid_equal_single_channel_scores_break_ties_by_chunk_id(self):
        vector_only_chunk_b = self.evidence_row("chunk-b")
        keyword_only_chunk_a = self.evidence_row("chunk-a")
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [vector_only_chunk_b],
                [keyword_only_chunk_a],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "FOUND")
        # Both channels contribute exactly 1/(60+1); chunk_id breaks the tie.
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-a", "chunk-b"],
        )

    def test_hybrid_vector_failure_degrades_to_same_scope_keyword_route(self):
        keyword_row = self.evidence_row("chunk-keyword")
        keyword_row["candidate_count"] = 1
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                psycopg.OperationalError("deterministic vector outage"),
                [keyword_row],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-keyword"],
        )
        self.assertEqual(result.diagnostics.vector_candidates, 0)
        self.assertEqual(result.diagnostics.keyword_candidates, 1)
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "VECTOR_UNAVAILABLE",
        )

    def test_hybrid_keyword_failure_degrades_to_same_scope_vector_route(self):
        vector_row = self.evidence_row("chunk-vector")
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [vector_row],
                psycopg.OperationalError("deterministic keyword outage"),
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-vector"],
        )
        self.assertEqual(result.diagnostics.vector_candidates, 1)
        self.assertEqual(result.diagnostics.keyword_candidates, 0)
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "KEYWORD_UNAVAILABLE",
        )

    def test_hybrid_both_channel_failures_are_a_technical_failure(self):
        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                FakeConnection(
                    {"status": "PUBLISHED", "revoked_at": None},
                    psycopg.OperationalError("deterministic vector outage"),
                    psycopg.OperationalError("deterministic keyword outage"),
                ),
                embedder=DeterministicEmbedder(),
                today=lambda: date(2025, 11, 19),
            ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_UNAVAILABLE",
        )

    def test_hybrid_failed_route_plus_successful_empty_route_is_no_evidence(self):
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [],
                psycopg.OperationalError("deterministic keyword outage"),
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(result.diagnostics.vector_candidates, 0)
        self.assertEqual(result.diagnostics.keyword_candidates, 0)
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "KEYWORD_UNAVAILABLE",
        )

    def test_hybrid_returns_valid_evidence_when_only_one_route_has_hits(self):
        for vector_rows, keyword_rows, expected_chunk in (
            ([self.evidence_row("chunk-vector")], [], "chunk-vector"),
            ([], [self.evidence_row("chunk-keyword")], "chunk-keyword"),
        ):
            with self.subTest(expected_chunk=expected_chunk):
                result = RetrievePolicy(
                    FakeConnection(
                        {"status": "PUBLISHED", "revoked_at": None},
                        {
                            "embedding_model": "deterministic-test",
                            "embedding_dim": 1024,
                            "index_version": "idx-v1",
                        },
                        [],
                        vector_rows,
                        keyword_rows,
                    ),
                    embedder=DeterministicEmbedder(),
                    today=lambda: date(2025, 11, 19),
                ).retrieve(self.query(mode="hybrid"))

                self.assertEqual(result.status, "FOUND")
                self.assertEqual(
                    [item.document.chunk_id for item in result.evidence],
                    [expected_chunk],
                )

    def test_hybrid_returns_no_evidence_only_when_both_routes_have_zero_hits(self):
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                {
                    "embedding_model": "deterministic-test",
                    "embedding_dim": 1024,
                    "index_version": "idx-v1",
                },
                [],
                [],
                [],
            ),
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query(mode="hybrid"))

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(result.diagnostics.vector_candidates, 0)
        self.assertEqual(result.diagnostics.keyword_candidates, 0)

    def test_chunk_is_mapped_to_stable_release_bound_document_evidence(self):
        row = {
            "chunk_id": "chunk-a",
            "doc_id": "doc-a",
            "section_path": "第二章 > 转专业",
            "text": "第一条 学生可以申请转专业。",
            "text_sha256": "74c7043699be90ad02a14a796532109e54f9d3eb936dde9a24e41cea6acc1eea",
            "char_start": 100,
            "char_end": 114,
            "chunk_set_version": "chunkset-a",
            "title": "湖南测试大学2025年招生章程",
            "document_type": "charter",
            "issuer": "湖南测试大学",
            "issuer_type": "university",
            "issuer_id": "school-1001",
            "school_id": "1001",
            "source_uri": "https://example.invalid/charter",
            "raw_storage_uri": "s3://bucket/charter.txt",
            "fetched_at": datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            "content_sha256": "a" * 64,
            "regions": ["湖南"],
            "categories": ["物理类"],
            "batches": ["本科批"],
            "valid_from": date(2025, 1, 1),
            "valid_to": date(2025, 12, 31),
            "keyword_similarity": 0.9,
            "candidate_count": 1,
        }
        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                [row],
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query())

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(result.release_id, "rel-test")
        self.assertEqual(len(result.evidence), 1)
        reference = result.evidence[0]
        self.assertEqual(reference.evidence_id, "evidence_1cdc6455cab9c62515557ed6763c1607fa27c79b4fbb2ec7a6c8eaf41c21da37")
        self.assertEqual(reference.content_sha256, row["text_sha256"])
        self.assertEqual(reference.release_id, "rel-test")
        document = reference.document
        self.assertEqual(document.doc_id, "doc-a")
        self.assertEqual(document.chunk_id, "chunk-a")
        self.assertEqual(document.title, row["title"])
        self.assertEqual(document.issuer, row["issuer"])
        self.assertEqual(document.source_uri, row["source_uri"])
        self.assertEqual(document.raw_storage_uri, row["raw_storage_uri"])
        self.assertEqual(document.excerpt, row["text"])
        self.assertEqual(document.excerpt_sha256, row["text_sha256"])
        self.assertEqual((document.char_start, document.char_end), (100, 114))
        self.assertEqual(document.release_id, "rel-test")
        self.assertEqual(document.applicability.regions, ("湖南",))
        self.assertEqual(result.diagnostics.keyword_candidates, 1)

    def test_unprojectable_candidate_is_no_evidence(self):
        invalid_row = self.evidence_row("chunk-invalid")
        invalid_row["source_uri"] = None

        result = RetrievePolicy(
            FakeConnection(
                {"status": "PUBLISHED", "revoked_at": None},
                [invalid_row],
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(self.query())

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())

    def test_postgres_retriever_loads_academic_unit_scope_hints(self):
        from unittest.mock import patch

        from app.run_lifecycle.policy import (
            PostgresPolicyRetriever,
        )

        class Result:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        class Connection:
            def __init__(self):
                self.calls = []
                self.closed = False

            def execute(self, sql, params=None):
                self.calls.append((sql, params))
                if sql.strip().startswith("SET TRANSACTION"):
                    return Result([])
                return Result([
                    {
                        "academic_unit_name": (
                            "北京工业大学北京-都柏林国际学院"
                        ),
                    },
                ])

            def transaction(self):
                return nullcontext()

            def close(self):
                self.closed = True

        conn = Connection()
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ):
            names = PostgresPolicyRetriever(
                "postgresql://unused"
            )._academic_unit_names_sync(
                school_id="30",
                scope=ApplicabilityScope(
                    "湖南",
                    2025,
                    "物理类",
                    "本科批",
                ),
                major_group="（203）",
                major_names=("电子信息工程", "软件工程"),
            )

        self.assertEqual(
            names,
            ("北京工业大学北京-都柏林国际学院",),
        )
        self.assertTrue(conn.closed)
        query = next(
            sql
            for sql, _params in conn.calls
            if "rule_template_plan_binding" in sql
        )
        params = next(
            params
            for sql, params in conn.calls
            if "rule_template_plan_binding" in sql
        )
        self.assertIn("binding.status = 'COMPLETE'", query)
        self.assertEqual(params[:7], (
            "30",
            "湖南",
            2025,
            "物理类",
            "物理类",
            "本科批",
            "本科批",
        ))
        self.assertEqual(params[7], "203")
        self.assertEqual(
            params[8],
            ["电子信息工程", "软件工程"],
        )

    def test_postgres_retriever_wildcards_unknown_batch_for_scope_hints(self):
        from unittest.mock import patch

        from app.run_lifecycle.policy import (
            PostgresPolicyRetriever,
        )

        class Result:
            def fetchall(self):
                return [{
                    "academic_unit_name": (
                        "北京工业大学北京-都柏林国际学院"
                    ),
                }]

        class Connection:
            def __init__(self):
                self.calls = []
                self.closed = False

            def execute(self, sql, params=None):
                self.calls.append((sql, params))
                return Result()

            def transaction(self):
                return nullcontext()

            def close(self):
                self.closed = True

        conn = Connection()
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ):
            names = PostgresPolicyRetriever(
                "postgresql://unused"
            )._academic_unit_names_sync(
                school_id="30",
                scope=ApplicabilityScope(
                    "湖南",
                    2025,
                    "物理类",
                    "不限",
                ),
                major_group="203",
                major_names=(),
            )

        self.assertEqual(
            names,
            ("北京工业大学北京-都柏林国际学院",),
        )
        query, params = next(
            (sql, params)
            for sql, params in conn.calls
            if "rule_template_plan_binding" in sql
        )
        self.assertIn(
            "(%s = '不限' OR binding.batch = %s)",
            " ".join(query.split()),
        )
        self.assertIn("binding.category = %s", query)
        self.assertEqual(params.count("不限"), 2)
        self.assertEqual(params[5:7], ("不限", "不限"))

    def test_postgres_retriever_loads_major_catalog_classes(self):
        from unittest.mock import patch

        from app.run_lifecycle.policy import (
            PostgresPolicyRetriever,
        )

        class Result:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        class Connection:
            def __init__(self):
                self.calls = []
                self.closed = False

            def execute(self, sql, params=None):
                self.calls.append((sql, params))
                if sql.strip().startswith("SET TRANSACTION"):
                    return Result([])
                return Result([
                    {
                        "major_name": "临床医学",
                        "class_code": "1002",
                        "class_name": "临床医学类",
                    },
                    {
                        "major_name": "药学",
                        "class_code": "1007",
                        "class_name": "药学类",
                    },
                ])

            def transaction(self):
                return nullcontext()

            def close(self):
                self.closed = True

        conn = Connection()
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ):
            classes = PostgresPolicyRetriever(
                "postgresql://unused"
            )._major_catalog_classes_sync(
                application_year=2025,
                major_names=("临床医学", "药学"),
            )

        self.assertEqual(
            classes,
            (
                {
                    "major_name": "临床医学",
                    "class_code": "1002",
                    "class_name": "临床医学类",
                },
                {
                    "major_name": "药学",
                    "class_code": "1007",
                    "class_name": "药学类",
                },
            ),
        )
        self.assertTrue(conn.closed)
        sql, params = next(
            (sql, params)
            for sql, params in conn.calls
            if "major_catalog_major" in sql
        )
        self.assertIn("major_catalog_version", sql)
        self.assertIn("version.is_sealed", sql)
        self.assertEqual(params, (
            ["临床医学", "药学"],
            2025,
        ))


@unittest.skipUnless(TEST_DSN, "ORCHESTRATOR_TEST_DSN 未设置")
class PolicyRetrievalPostgresTests(unittest.TestCase):
    dsn = TEST_DSN or ""

    def setUp(self):
        self.schema = "policy_retrieval_" + uuid4().hex
        self.conn = psycopg.connect(
            self.dsn,
            row_factory=dict_row,
            autocommit=True,
        )
        self.conn.execute(f'CREATE SCHEMA "{self.schema}"')
        self.conn.execute(f'SET search_path TO "{self.schema}", public')
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
        for migration in (
            "migrations/00_schema.sql",
            "migrations/07_policy_chunk_trgm.sql",
            "migrations/08_release_and_run_foundation.sql",
            "migrations/15_policy_retrieval_release_scope.sql",
            "migrations/16_policy_vector_release_identity.sql",
            "migrations/17_policy_rerank_release_identity.sql",
            "migrations/18_policy_retrieval_config_identity.sql",
            "migrations/20_policy_relevance_policy.sql",
        ):
            self._apply_sql_file(migration)

    def tearDown(self):
        try:
            self.conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')
        finally:
            self.conn.close()

    def _apply_sql_file(self, relative_path):
        sql = (ROOT / relative_path).read_text(encoding="utf-8")
        for statement in sql.split(";"):
            statement = statement.strip()
            if statement:
                self.conn.execute(statement)

    def _seed_release_with_two_chunk_sets(self):
        release_id = "rel-policy-test"
        self.conn.execute(
            """
            INSERT INTO release (release_id, status, manifest, manifest_sha256, published_at)
            VALUES (%s, 'PUBLISHED', '{}'::jsonb, %s, NOW())
            """,
            (release_id, "1" * 64),
        )
        document_sha256 = hashlib.sha256(b"document").hexdigest()
        self.conn.execute(
            """
            INSERT INTO policy_doc (
                id, title, issuer, effective_year, region, source_uri, raw_storage_uri,
                document_type, issuer_type, issuer_id, school_id, fetched_at,
                content_sha256
            )
            VALUES (
                'doc-a', '湖南测试大学2025年招生章程', '湖南测试大学', 2025,
                '湖南', 'https://example.invalid/charter', 's3://bucket/charter.txt',
                'charter', 'university', 'school-1001', '1001', NOW(),
                %s
            )
            """,
            (document_sha256,),
        )
        for chunk_set_version in ("chunkset-old", "chunkset-current"):
            self.conn.execute(
                """
                INSERT INTO policy_chunk_set (
                    chunk_set_version, doc_id, content_sha256, embedding_model,
                    embedding_dim, index_version
                )
                VALUES (%s, 'doc-a', %s, 'deterministic-test', 1024, 'idx-v1')
                """,
                (chunk_set_version, document_sha256),
            )
        for chunk_set_version, chunk_id, text in (
            ("chunkset-old", "chunk-old", "旧分块：学生可以申请转专业。"),
            ("chunkset-current", "chunk-current", "现行分块：学生可以申请转专业。"),
        ):
            self.conn.execute(
                """
                INSERT INTO policy_chunk (
                    id, doc_id, chunk_set_version, section_path, text, text_sha256,
                    char_start, char_end, embedding_model, embedding_dim, index_version
                )
                VALUES (
                    %s, 'doc-a', %s, '第二章 > 转专业', %s, %s,
                    0, %s, 'deterministic-test', 1024, 'idx-v1'
                )
                """,
                (
                    chunk_id,
                    chunk_set_version,
                    text,
                    hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    len(text),
                ),
            )
        self.conn.execute(
            """
            INSERT INTO policy_applicability (
                doc_id, regions, categories, batches, valid_from, valid_to
            )
            VALUES ('doc-a', ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'], DATE '2025-01-01', DATE '2025-12-31')
            """
        )
        self.conn.execute(
            """
            INSERT INTO release_policy_doc (release_id, doc_id, chunk_set_version)
            VALUES (%s, 'doc-a', 'chunkset-current')
            """,
            (release_id,),
        )
        self._seed_release_policy_index(release_id)
        self._bind_policy_snapshot(release_id)
        return release_id

    def _bind_policy_snapshot(
        self,
        release_id,
        *,
        policy_as_of=date(2025, 11, 19),
        top_k=5,
        pool_k=20,
    ):
        from evidence.canonical import sha256_payload
        from eval.policy_snapshot import policy_snapshot_sha256
        from rag.policy_snapshot_binding import (
            load_live_policy_snapshot,
        )

        snapshot = load_live_policy_snapshot(
            self.conn,
            release_id,
            policy_as_of=policy_as_of,
            top_k=top_k,
            pool_k=pool_k,
        )
        manifest = {
            "policy_snapshot": snapshot,
            "policy_snapshot_sha256": policy_snapshot_sha256(
                snapshot
            ),
        }
        self.conn.execute(
            """
            UPDATE release
            SET manifest = %s,
                manifest_sha256 = %s
            WHERE release_id = %s
            """,
            (
                Jsonb(manifest),
                sha256_payload(manifest),
                release_id,
            ),
        )
        return snapshot

    def _seed_release(self, release_id="rel-filter-test"):
        self.conn.execute(
            """
            INSERT INTO release (release_id, status, manifest, manifest_sha256, published_at)
            VALUES (%s, 'PUBLISHED', '{}'::jsonb, %s, NOW())
            """,
            (release_id, "2" * 64),
        )
        self._seed_release_policy_index(release_id)
        return release_id

    def _seed_release_policy_index(
        self,
        release_id,
        *,
        embedding_model="deterministic-test",
        embedding_dim=1024,
        index_version="idx-v1",
    ):
        self.conn.execute(
            """
            INSERT INTO release_policy_index (
                release_id, embedding_model, embedding_dim, index_version
            )
            VALUES (%s, %s, %s, %s)
            """,
            (release_id, embedding_model, embedding_dim, index_version),
        )
        if self.conn.execute(
            "SELECT 1 FROM release WHERE release_id = %s",
            (release_id,),
        ).fetchone() is not None:
            self._bind_policy_snapshot(release_id)

    def _seed_release_rerank(
        self,
        release_id,
        *,
        enabled=True,
        model_name="deterministic-reranker",
        config_version="rerank-config-v1",
        timeout_ms=100,
    ):
        self.conn.execute(
            """
            INSERT INTO release_policy_rerank (
                release_id, enabled, model_name, config_version, timeout_ms
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            (release_id, enabled, model_name, config_version, timeout_ms),
        )
        self._bind_policy_snapshot(release_id)

    def _seed_release_relevance(
        self,
        release_id,
        *,
        policy_version="relevance-v1",
        min_vector_similarity=0.5,
        min_keyword_similarity=0.1,
    ):
        self.conn.execute(
            """
            INSERT INTO release_policy_relevance (
                release_id, policy_version,
                min_vector_similarity, min_keyword_similarity
            )
            VALUES (%s, %s, %s, %s)
            """,
            (
                release_id,
                policy_version,
                min_vector_similarity,
                min_keyword_similarity,
            ),
        )
        self._bind_policy_snapshot(release_id)

    @staticmethod
    def _vector_literal(axis=0, dim=1024):
        values = ["0"] * dim
        values[axis] = "1"
        return "[" + ",".join(values) + "]"

    def _seed_policy_document(
        self,
        release_id,
        doc_id,
        *,
        text="学生可以申请转专业。",
        school_id="1001",
        document_type="charter",
        issuer_type="university",
        regions=("湖南",),
        categories=("物理类",),
        batches=("本科批",),
        valid_from="2025-01-01",
        valid_to="2025-12-31",
        with_applicability=True,
        embedding_axis=0,
        section_path="第二章 > 转专业",
    ):
        content_sha256 = hashlib.sha256(doc_id.encode("utf-8")).hexdigest()
        chunk_set_version = f"{doc_id}-chunks"
        chunk_id = f"{doc_id}-chunk"
        self.conn.execute(
            """
            INSERT INTO policy_doc (
                id, title, issuer, effective_year, region, source_uri, raw_storage_uri,
                document_type, issuer_type, issuer_id, school_id, fetched_at,
                content_sha256
            )
            VALUES (
                %s, %s, '湖南测试大学', 2025, '湖南',
                %s, 's3://bucket/charter.txt', %s, %s, %s, %s, NOW(), %s
            )
            """,
            (
                doc_id,
                f"{doc_id} 标题",
                f"https://example.invalid/{doc_id}",
                document_type,
                issuer_type,
                f"issuer-{doc_id}",
                school_id,
                content_sha256,
            ),
        )
        self.conn.execute(
            """
            INSERT INTO policy_chunk_set (
                chunk_set_version, doc_id, content_sha256, embedding_model,
                embedding_dim, index_version
            )
            VALUES (%s, %s, %s, 'deterministic-test', 1024, 'idx-v1')
            """,
            (chunk_set_version, doc_id, content_sha256),
        )
        self.conn.execute(
            """
            INSERT INTO policy_chunk (
                id, doc_id, chunk_set_version, section_path, text, text_sha256,
                char_start, char_end, embedding, embedding_model, embedding_dim,
                index_version
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                0, %s, %s::vector, 'deterministic-test', 1024, 'idx-v1'
            )
            """,
            (
                chunk_id,
                doc_id,
                chunk_set_version,
                section_path,
                text,
                hashlib.sha256(text.encode("utf-8")).hexdigest(),
                len(text),
                self._vector_literal(embedding_axis),
            ),
        )
        if with_applicability:
            self.conn.execute(
                """
                INSERT INTO policy_applicability (
                    doc_id, regions, categories, batches, valid_from, valid_to
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    doc_id,
                    list(regions),
                    list(categories),
                    list(batches),
                    valid_from,
                    valid_to,
                ),
            )
        self.conn.execute(
            """
            INSERT INTO release_policy_doc (release_id, doc_id, chunk_set_version)
            VALUES (%s, %s, %s)
            """,
            (release_id, doc_id, chunk_set_version),
        )
        self._bind_policy_snapshot(release_id)

    def test_section_path_keywords_filter_both_database_channels(self):
        release_id = self._seed_release("rel-section-filter-test")
        self._seed_policy_document(
            release_id,
            "doc-outside-admission",
            text="录取规则：本段位于非录取章节。",
            section_path="第二章 > 转专业",
        )
        self._seed_policy_document(
            release_id,
            "doc-admission-rules",
            text="录取规则：按投档成绩择优录取。",
            section_path="第四章 录取 > 第十四条",
        )
        service = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(
                vector=[1.0] + [0.0] * 1023
            ),
            today=lambda: date(2025, 11, 19),
        )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="录取规则",
            scope=ApplicabilityScope(
                "湖南", 2025, "物理类", "本科批"
            ),
            release_id=release_id,
            mode="hybrid",
            school_ids=("1001",),
            top_k=5,
            pool_k=20,
            section_path_keywords=("录取", "录取规则"),
        )

        filtered = service.retrieve(query)
        unfiltered = service.retrieve(
            replace(query, section_path_keywords=())
        )

        self.assertEqual(filtered.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in filtered.evidence],
            ["doc-admission-rules"],
        )
        self.assertEqual(unfiltered.status, "FOUND")
        self.assertEqual(
            {item.document.doc_id for item in unfiltered.evidence},
            {"doc-outside-admission", "doc-admission-rules"},
        )

    def test_release_reads_only_its_mapped_chunk_set(self):
        release_id = self._seed_release_with_two_chunk_sets()
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="keyword",
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(query)

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in result.evidence],
            ["chunk-current"],
        )

    def test_release_without_policy_snapshot_fails_closed(self):
        release_id = self._seed_release("rel-missing-policy-snapshot")
        self._seed_policy_document(release_id, "doc-no-snapshot")
        self.conn.execute(
            """
            UPDATE release
            SET manifest = '{}'::jsonb
            WHERE release_id = %s
            """,
            (release_id,),
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="keyword",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_explicit_evaluation_release_reads_staging_snapshot(self):
        release_id = self._seed_release("rel-eval-staging")
        self._seed_policy_document(
            release_id,
            "doc-eval-staging",
            text="北京工业大学外语单科不得低于110分。",
            school_id="30",
        )
        self.conn.execute(
            """
            UPDATE release
            SET status = 'STAGING', published_at = NULL
            WHERE release_id = %s
            """,
            (release_id,),
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
            evaluation_release_id=release_id,
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-eval",
                query_text="外语单科",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
                school_ids=("30",),
                document_types=("charter",),
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(result.release_id, release_id)
        self.assertEqual(
            result.evidence[0].document.school_id,
            "30",
        )

    def test_evaluation_preflight_verifies_real_staging_snapshot(self):
        from unittest.mock import patch

        from app.run_lifecycle.policy import (
            PostgresPolicyRetriever,
        )

        release_id = self._seed_release(
            "rel-eval-preflight-staging"
        )
        self._seed_policy_document(
            release_id,
            "doc-eval-preflight",
            text="北京工业大学外语单科不得低于110分。",
            school_id="30",
        )
        self.conn.execute(
            """
            UPDATE release
            SET status = 'STAGING', published_at = NULL
            WHERE release_id = %s
            """,
            (release_id,),
        )
        scoped_dsn = psycopg.conninfo.make_conninfo(
            self.dsn,
            options=f"-c search_path={self.schema},public",
        )
        retriever = PostgresPolicyRetriever(
            scoped_dsn,
            evaluation_release_id=release_id,
            strict_embedding=True,
        )
        with patch(
            "rag.embedder.Embedder",
            return_value=DeterministicEmbedder(),
        ):
            snapshot = retriever.preflight_evaluation(
                release_id
            )

        self.assertEqual(
            snapshot["embedding_model"],
            "deterministic-test",
        )
        self.assertEqual(
            [item["doc_id"] for item in snapshot["documents"]],
            ["doc-eval-preflight"],
        )
        result = retriever._retrieve_sync(
            PolicyRetrievalQuery(
                principal_id="principal-eval",
                query_text="外语单科",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
                school_ids=("30",),
                document_types=("charter",),
            )
        )
        self.assertEqual(result.status, "FOUND")

    def test_evaluation_preflight_verifies_current_active_release(self):
        from unittest.mock import patch

        from app.run_lifecycle.policy import (
            PostgresPolicyRetriever,
        )

        release_id = self._seed_release(
            "rel-eval-preflight-active"
        )
        self._seed_policy_document(
            release_id,
            "doc-eval-active",
            text="北京工业大学外语单科不得低于110分。",
            school_id="30",
        )
        self._bind_policy_snapshot(
            release_id,
            policy_as_of=date(2025, 11, 19),
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runtime_release_operation (
                operation_id BIGINT GENERATED ALWAYS AS IDENTITY
                    PRIMARY KEY,
                scope TEXT NOT NULL DEFAULT 'default',
                operation_type TEXT NOT NULL,
                release_id TEXT NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            UPDATE release
            SET status = 'PUBLISHED',
                published_at = NOW() - INTERVAL '1 day'
            WHERE release_id = %s
            """,
            (release_id,),
        )
        self.conn.execute(
            """
            INSERT INTO runtime_release_operation (
                scope, operation_type, release_id
            ) VALUES (
                'default', 'ACTIVATE', %s
            )
            """,
            (release_id,),
        )
        scoped_dsn = psycopg.conninfo.make_conninfo(
            self.dsn,
            options=f"-c search_path={self.schema},public",
        )
        retriever = PostgresPolicyRetriever(
            scoped_dsn,
            evaluation_release_id=release_id,
            evaluation_target="active",
            strict_embedding=True,
        )
        with patch(
            "rag.embedder.Embedder",
            return_value=DeterministicEmbedder(),
        ):
            snapshot = retriever.preflight_evaluation(
                release_id
            )

        self.assertEqual(
            snapshot["embedding_model"],
            "deterministic-test",
        )
        self.assertEqual(
            [item["doc_id"] for item in snapshot["documents"]],
            ["doc-eval-active"],
        )

    def test_policy_snapshot_time_overrides_runtime_clock(self):
        release_id = self._seed_release("rel-snapshot-time")
        self._seed_policy_document(release_id, "doc-snapshot-time")
        self._bind_policy_snapshot(
            release_id,
            policy_as_of=date(2025, 11, 19),
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2026, 12, 26),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-snapshot-time"],
        )

    def test_cross_year_query_does_not_reuse_policy_snapshot_evidence(self):
        release_id = self._seed_release("rel-snapshot-cross-year")
        self._seed_policy_document(
            release_id,
            "doc-2025-only",
            valid_from="2025-01-01",
            valid_to="2025-12-31",
        )
        self._bind_policy_snapshot(
            release_id,
            policy_as_of=date(2025, 11, 19),
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope(
                    "湖南", 2026, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
            )
        )

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())

    def test_query_limits_are_capped_by_policy_snapshot(self):
        release_id = self._seed_release("rel-snapshot-limits")
        for index in range(5):
            self._seed_policy_document(
                release_id,
                f"doc-snapshot-limit-{index}",
                embedding_axis=0,
            )
        self._bind_policy_snapshot(
            release_id,
            top_k=2,
            pool_k=3,
        )

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="vector",
                top_k=5,
                pool_k=10,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(len(result.evidence), 2)
        self.assertEqual(result.diagnostics.vector_candidates, 3)

    def test_live_index_mutation_breaks_policy_snapshot_binding(self):
        release_id = self._seed_release("rel-snapshot-live-index")
        self._seed_policy_document(release_id, "doc-snapshot-live-index")
        self._bind_policy_snapshot(release_id)
        self.conn.execute(
            """
            UPDATE release_policy_index
            SET index_version = 'idx-v2'
            WHERE release_id = %s
            """,
            (release_id,),
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="keyword",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_live_chunk_set_mutation_breaks_policy_snapshot_binding(self):
        release_id = self._seed_release("rel-snapshot-live-chunks")
        self._seed_policy_document(
            release_id,
            "doc-snapshot-live-chunks",
        )
        self._bind_policy_snapshot(release_id)
        self.conn.execute(
            """
            UPDATE policy_chunk
            SET section_path = '第四章 > 已改写'
            WHERE id = 'doc-snapshot-live-chunks-chunk'
            """
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="keyword",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_tampered_manifest_snapshot_digest_fails_closed(self):
        release_id = self._seed_release("rel-snapshot-digest")
        self._seed_policy_document(release_id, "doc-snapshot-digest")
        self._bind_policy_snapshot(release_id)
        self.conn.execute(
            """
            UPDATE release
            SET manifest = jsonb_set(
                manifest,
                '{policy_snapshot_sha256}',
                to_jsonb(%s::text),
                true
            )
            WHERE release_id = %s
            """,
            ("0" * 64, release_id),
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="keyword",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_release_and_candidates_share_one_snapshot(self):
        release_id = self._seed_release("rel-snapshot-test")
        self._seed_policy_document(release_id, "doc-before")
        barrier = threading.Barrier(2)
        results = []
        errors = []
        worker_name = "policy-snapshot-worker-" + uuid4().hex

        def retrieve():
            try:
                conn = psycopg.connect(
                    self.dsn,
                    row_factory=dict_row,
                    autocommit=True,
                    application_name=worker_name,
                )
                try:
                    conn.execute(
                        f'SET search_path TO "{self.schema}", public'
                    )
                    barrier.wait()
                    results.append(
                        RetrievePolicy(
                            conn,
                            today=lambda: date(2025, 11, 19),
                        ).retrieve(
                            PolicyRetrievalQuery(
                                principal_id="principal-test",
                                query_text="转专业",
                                scope=ApplicabilityScope(
                                    "湖南",
                                    2025,
                                    "物理类",
                                    "本科批",
                                ),
                                release_id=release_id,
                                mode="keyword",
                            )
                        )
                    )
                finally:
                    conn.close()
            except Exception as exc:
                errors.append(exc)

        writer = psycopg.connect(self.dsn, row_factory=dict_row)
        try:
            writer.execute(f'SET search_path TO "{self.schema}", public')
            writer.execute(
                "LOCK TABLE policy_applicability IN ACCESS EXCLUSIVE MODE"
            )
            thread = threading.Thread(target=retrieve)
            thread.start()
            barrier.wait()
            for _ in range(200):
                waiting = self.conn.execute(
                    """
                    SELECT wait_event_type
                    FROM pg_stat_activity
                    WHERE application_name = %s
                    """,
                    (worker_name,),
                ).fetchone()
                if waiting is not None and waiting["wait_event_type"] == "Lock":
                    break
                time.sleep(0.01)
            else:
                self.fail("retrieval did not reach the locked candidate query")

            text = "学生可以申请转专业。"
            document_sha256 = hashlib.sha256(b"doc-during").hexdigest()
            writer.execute(
                """
                INSERT INTO policy_doc (
                    id, title, issuer, effective_year, region, source_uri,
                    raw_storage_uri, document_type, issuer_type, issuer_id,
                    school_id, fetched_at, content_sha256
                )
                VALUES (
                    'doc-during', 'doc-during 标题', '湖南测试大学', 2025,
                    '湖南', 'https://example.invalid/doc-during',
                    's3://bucket/doc-during', 'charter', 'university',
                    'issuer-doc-during', '1001', NOW(), %s
                )
                """,
                (document_sha256,),
            )
            writer.execute(
                """
                INSERT INTO policy_chunk_set (
                    chunk_set_version, doc_id, content_sha256,
                    embedding_model, embedding_dim, index_version
                )
                VALUES (
                    'doc-during-chunks', 'doc-during', %s,
                    'deterministic-test', 1024, 'idx-v1'
                )
                """,
                (document_sha256,),
            )
            writer.execute(
                """
                INSERT INTO policy_chunk (
                    id, doc_id, chunk_set_version, section_path, text,
                    text_sha256, char_start, char_end, embedding_model,
                    embedding_dim, index_version
                )
                VALUES (
                    'doc-during-chunk', 'doc-during', 'doc-during-chunks',
                    '第二章 > 转专业', %s, %s, 0, %s,
                    'deterministic-test', 1024, 'idx-v1'
                )
                """,
                (
                    text,
                    hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    len(text),
                ),
            )
            writer.execute(
                """
                INSERT INTO policy_applicability (
                    doc_id, regions, categories, batches, valid_from, valid_to
                )
                VALUES (
                    'doc-during', ARRAY['湖南'], ARRAY['物理类'],
                    ARRAY['本科批'], DATE '2025-01-01', DATE '2025-12-31'
                )
                """
            )
            writer.execute(
                """
                INSERT INTO release_policy_doc (
                    release_id, doc_id, chunk_set_version
                )
                VALUES (%s, 'doc-during', 'doc-during-chunks')
                """,
                (release_id,),
            )
            writer.commit()
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        finally:
            writer.rollback()
            writer.close()

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 1)
        self.assertEqual(
            [item.document.doc_id for item in results[0].evidence],
            ["doc-before"],
        )

    def test_release_mapping_rejects_a_chunk_set_owned_by_another_document(self):
        release_id = self._seed_release("rel-cross-document-test")
        self._seed_policy_document(release_id, "doc-a")
        self._seed_policy_document(release_id, "doc-b")

        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    UPDATE release_policy_doc
                    SET chunk_set_version = 'doc-b-chunks'
                    WHERE release_id = %s AND doc_id = 'doc-a'
                    """,
                    (release_id,),
                )

    def test_chunk_set_hash_must_match_the_document_content(self):
        release_id = self._seed_release("rel-chunk-content-hash-test")
        self._seed_policy_document(release_id, "doc-hash-mismatch")
        self.conn.execute(
            """
            UPDATE policy_chunk_set
            SET content_sha256 = %s
            WHERE doc_id = 'doc-hash-mismatch'
            """,
            ("f" * 64,),
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="keyword",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_release_retrieval_config_rejects_a_non_contract_rrf_k(self):
        release_id = self._seed_release("rel-invalid-rrf-identity")

        with self.assertRaises(psycopg.errors.CheckViolation):
            with self.conn.transaction():
                self.conn.execute(
                    """
                    UPDATE release
                    SET rrf_k = 61
                    WHERE release_id = %s
                    """,
                    (release_id,),
                )

    def test_hard_filters_exclude_wrong_province_category_batch_school_year_and_type(self):
        release_id = self._seed_release()
        for doc_id, changes in (
            ("doc-match", {}),
            ("doc-wrong-province", {"regions": ("湖北",)}),
            ("doc-wrong-category", {"categories": ("历史类",)}),
            ("doc-wrong-batch", {"batches": ("专科批",)}),
            ("doc-wrong-school", {"school_id": "2002"}),
            ("doc-wrong-type", {"document_type": "policy"}),
            ("doc-expired", {"valid_from": "2024-01-01", "valid_to": "2024-12-31"}),
            ("doc-no-applicability", {"with_applicability": False}),
        ):
            self._seed_policy_document(release_id, doc_id, **changes)

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="keyword",
                school_ids=("1001",),
                document_types=("charter",),
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-match"],
        )

    def test_school_filter_keeps_national_and_provincial_policies(self):
        release_id = self._seed_release("rel-national-school-filter-test")
        self._seed_policy_document(
            release_id,
            "doc-national-policy",
            document_type="policy",
            issuer_type="national",
            regions=("全国",),
            school_id=None,
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="keyword",
                school_ids=("1001",),
                document_types=("policy",),
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-national-policy"],
        )

    def test_mislabeled_university_document_still_requires_school_identity(self):
        release_id = self._seed_release("rel-mislabeled-university-test")
        self._seed_policy_document(
            release_id,
            "doc-mislabeled-university",
            document_type="charter",
            issuer_type="provincial",
            school_id=None,
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="keyword",
                school_ids=("1001",),
                document_types=("charter",),
            )
        )

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())

    def test_vector_mode_hard_filters_before_ranking_high_similarity_decoys(self):
        release_id = self._seed_release("rel-vector-scope-test")
        for doc_id, changes in (
            ("doc-match", {"embedding_axis": 1}),
            ("doc-wrong-province", {"regions": ("湖北",)}),
            ("doc-wrong-category", {"categories": ("历史类",)}),
            ("doc-wrong-batch", {"batches": ("专科批",)}),
            ("doc-wrong-school", {"school_id": "2002"}),
            ("doc-wrong-type", {"document_type": "policy"}),
            (
                "doc-expired",
                {"valid_from": "2024-01-01", "valid_to": "2024-12-31"},
            ),
        ):
            self._seed_policy_document(release_id, doc_id, **changes)

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="vector",
                school_ids=("1001",),
                document_types=("charter",),
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-match"],
        )

    def test_vector_mode_uses_release_relevance_policy_before_top_k(self):
        release_id = self._seed_release("rel-vector-relevance-test")
        self._seed_release_relevance(release_id)
        self._seed_policy_document(
            release_id,
            "doc-strong",
            embedding_axis=0,
        )
        self._seed_policy_document(
            release_id,
            "doc-weak",
            embedding_axis=1,
        )
        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业政策",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="vector",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-strong"],
        )
        self.assertEqual(
            result.diagnostics.relevance_policy_version,
            "relevance-v1",
        )
        self.assertEqual(
            result.diagnostics.relevance_filtered_candidates,
            1,
        )
        self.assertEqual(result.diagnostics.vector_candidates, 2)

    def test_policy_constraint_anchor_gate_runs_in_postgresql_retrieval(self):
        release_id = self._seed_release("rel-constraint-anchor-test")
        self._seed_release_relevance(
            release_id,
            policy_version=POLICY_RELEVANCE_ANCHOR_GATE_VERSION,
        )
        for doc_id, text in (
            (
                "doc-general-restriction",
                "专业录取的特殊要求和限制条件。",
            ),
            (
                "doc-height-only",
                "报考该专业组须符合章程规定的身高要求。",
            ),
            (
                "doc-height-bmi",
                "报考该专业组须符合章程规定的身高及BMI要求。",
            ),
        ):
            self._seed_policy_document(
                release_id,
                doc_id,
                text=text,
                embedding_axis=0,
            )

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(
                vector=[1.0] + [0.0] * 1023
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text=(
                    "北京工业大学 203专业组对身高和BMI有什么资格限制？"
                ),
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="vector",
                top_k=5,
            )
        )
        cross_year = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(
                vector=[1.0] + [0.0] * 1023
            ),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text=(
                    "2026年北京工业大学 203专业组对身高和BMI"
                    "有什么资格限制？"
                ),
                scope=ApplicabilityScope(
                    "湖南", 2026, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="vector",
                top_k=5,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            {item.document.doc_id for item in result.evidence},
            {"doc-height-bmi", "doc-height-only"},
        )
        self.assertEqual(
            result.diagnostics.relevance_filtered_candidates,
            1,
        )
        self.assertEqual(cross_year.status, "NO_EVIDENCE")

    def test_hybrid_uses_the_same_hard_filter_base_for_both_routes(self):
        release_id = self._seed_release("rel-hybrid-scope-test")
        for doc_id, changes in (
            (
                "doc-a-in-scope-vector-only",
                {"text": "完全无关规定。", "embedding_axis": 0},
            ),
            (
                "doc-b-in-scope-keyword-only",
                {"text": "学生可以申请转专业。", "embedding_axis": 1},
            ),
            (
                "doc-z-in-scope-dual",
                {"text": "学生可以申请转专业。", "embedding_axis": 0},
            ),
            (
                "doc-wrong-province",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "regions": ("湖北",),
                },
            ),
            (
                "doc-wrong-category",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "categories": ("历史类",),
                },
            ),
            (
                "doc-wrong-batch",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "batches": ("专科批",),
                },
            ),
            (
                "doc-wrong-school",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "school_id": "2002",
                },
            ),
            (
                "doc-wrong-type",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "document_type": "policy",
                },
            ),
            (
                "doc-expired",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "valid_from": "2024-01-01",
                    "valid_to": "2024-12-31",
                },
            ),
            (
                "doc-no-applicability",
                {
                    "text": "学生可以申请转专业。",
                    "embedding_axis": 0,
                    "with_applicability": False,
                },
            ),
        ):
            self._seed_policy_document(release_id, doc_id, **changes)

        service = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="hybrid",
            school_ids=("1001",),
            document_types=("charter",),
        )
        result = service.retrieve(query)
        repeated = service.retrieve(query)

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            [
                "doc-b-in-scope-keyword-only",
                "doc-z-in-scope-dual",
                "doc-a-in-scope-vector-only",
            ],
        )
        self.assertEqual(result.diagnostics.vector_candidates, 3)
        self.assertEqual(result.diagnostics.keyword_candidates, 2)
        self.assertIsNone(result.diagnostics.degraded_reason)
        self.assertEqual(
            [item.evidence_id for item in result.evidence],
            [item.evidence_id for item in repeated.evidence],
        )

    def test_hybrid_rerank_uses_release_config_and_only_reorders_rrf_pool(self):
        release_id = self._seed_release("rel-hybrid-rerank-test")
        self._seed_policy_document(release_id, "doc-a", embedding_axis=0)
        self._seed_policy_document(release_id, "doc-b", embedding_axis=1)
        self._seed_policy_document(
            release_id,
            "doc-wrong-province",
            regions=("湖北",),
            embedding_axis=0,
        )
        self._seed_release_rerank(release_id)
        reranker = DeterministicReranker()
        service = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            reranker=reranker,
            today=lambda: date(2025, 11, 19),
        )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="hybrid",
        )

        first = service.retrieve(query)
        second = service.retrieve(query)

        self.assertEqual(first.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in first.evidence],
            ["doc-b-chunk", "doc-a-chunk"],
        )
        self.assertEqual(
            [item.evidence_id for item in first.evidence],
            [item.evidence_id for item in second.evidence],
        )
        self.assertEqual(
            [chunk_id for chunk_id, _text in reranker.calls[0][1]],
            ["doc-a-chunk", "doc-b-chunk"],
        )
        self.assertTrue(first.diagnostics.rerank_enabled)
        self.assertEqual(
            first.diagnostics.rerank_model,
            "deterministic-reranker",
        )
        self.assertEqual(
            first.diagnostics.rerank_config_version,
            "rerank-config-v1",
        )
        self.assertEqual(first.diagnostics.rerank_timeout_ms, 100)
        self.assertIsNone(first.diagnostics.degraded_reason)

    def test_hybrid_without_embedding_model_degrades_to_keyword_evidence(self):
        release_id = self._seed_release("rel-hybrid-degraded-test")
        self._seed_policy_document(release_id, "doc-keyword")

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="hybrid",
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-keyword"],
        )
        self.assertEqual(result.diagnostics.vector_candidates, 0)
        self.assertEqual(result.diagnostics.keyword_candidates, 1)
        self.assertEqual(
            result.diagnostics.degraded_reason,
            "VECTOR_UNAVAILABLE",
        )

    def test_filtered_vector_behavior_returns_expected_evidence(self):
        release_id = self._seed_release("rel-vector-hnsw-plan-test")
        for doc_id, changes in (
            ("doc-match", {"embedding_axis": 0}),
            ("doc-in-scope", {"embedding_axis": 1}),
            ("doc-wrong-province", {"regions": ("湖北",)}),
            ("doc-wrong-category", {"categories": ("历史类",)}),
            ("doc-wrong-school", {"school_id": "2002"}),
        ):
            self._seed_policy_document(release_id, doc_id, **changes)

        service = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="vector",
            school_ids=("1001",),
            top_k=2,
            pool_k=2,
        )
        result = service.retrieve(query)

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-match", "doc-in-scope"],
        )

    def test_filtered_ann_storage_contract_uses_hnsw_cosine_order(self):
        release_id = self._seed_release("rel-vector-hnsw-plan-test")
        for doc_id, changes in (
            ("doc-match", {"embedding_axis": 0}),
            ("doc-in-scope", {"embedding_axis": 1}),
            ("doc-wrong-province", {"regions": ("湖北",)}),
            ("doc-wrong-category", {"categories": ("历史类",)}),
            ("doc-wrong-school", {"school_id": "2002"}),
        ):
            self._seed_policy_document(release_id, doc_id, **changes)
        service = RetrievePolicy(self.conn)
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="vector",
            school_ids=("1001",),
            top_k=2,
            pool_k=2,
        )

        vector_sql, vector_params = service._vector_query(
            query,
            self._vector_literal(axis=0),
            {
                "embedding_model": "deterministic-test",
                "embedding_dim": 1024,
                "index_version": "idx-v1",
            },
        )

        with self.conn.transaction():
            self.conn.execute("SET LOCAL enable_seqscan = off")
            self.conn.execute("SET LOCAL enable_sort = off")
            self.conn.execute("SET LOCAL hnsw.iterative_scan = 'strict_order'")
            explained = self.conn.execute(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "
                + vector_sql,
                vector_params,
            ).fetchone()

        plan = explained["QUERY PLAN"][0]["Plan"]
        nodes = []

        def visit(node):
            nodes.append(node)
            for child in node.get("Plans", ()):
                visit(child)

        visit(plan)
        self.assertTrue(
            any(
                node.get("Relation Name") == "policy_chunk"
                and node.get("Index Name") == "idx_chunk_embedding"
                and any(
                    "<=>" in item
                    for item in (
                        (node["Order By"],)
                        if isinstance(node.get("Order By"), str)
                        else node.get("Order By", ())
                    )
                )
                for node in nodes
            ),
            plan,
        )

    def test_filtered_ann_does_not_starve_on_cross_scope_decoys(self):
        release_id = self._seed_release("rel-vector-filtered-ann-test")
        for index in range(60):
            self._seed_policy_document(
                release_id,
                f"doc-decoy-{index:02d}",
                regions=("湖北",),
                embedding_axis=0,
            )
        self._seed_policy_document(
            release_id,
            "doc-in-scope",
            embedding_axis=1,
        )

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="vector",
                top_k=1,
                pool_k=1,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-in-scope"],
        )

    def test_vector_mode_rejects_a_chunk_with_a_different_index_identity(self):
        release_id = self._seed_release("rel-vector-chunk-mismatch-test")
        self._seed_policy_document(release_id, "doc-mismatch")
        self.conn.execute(
            """
            UPDATE policy_chunk
            SET embedding_model = 'other-model'
            WHERE id = 'doc-mismatch-chunk'
            """
        )

        with self.assertRaises(PolicyRetrievalError) as raised:
            RetrievePolicy(
                self.conn,
                embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
                today=lambda: date(2025, 11, 19),
            ).retrieve(
                PolicyRetrievalQuery(
                    principal_id="principal-test",
                    query_text="转专业",
                    scope=ApplicabilityScope(
                        "湖南", 2025, "物理类", "本科批"
                    ),
                    release_id=release_id,
                    mode="vector",
                )
            )

        self.assertEqual(
            raised.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

    def test_vector_mode_rejects_the_embedder_actual_output_dimension(self):
        release_id = self._seed_release("rel-vector-output-dimension-test")
        self._seed_policy_document(release_id, "doc-output-dimension")

        for mode in ("vector", "hybrid"):
            with self.subTest(mode=mode):
                with self.assertRaises(PolicyRetrievalError) as raised:
                    RetrievePolicy(
                        self.conn,
                        embedder=DeterministicEmbedder(
                            dim=1024,
                            vector=[1.0, 0.0, 0.0],
                        ),
                        today=lambda: date(2025, 11, 19),
                    ).retrieve(
                        PolicyRetrievalQuery(
                            principal_id="principal-test",
                            query_text="转专业",
                            scope=ApplicabilityScope(
                                "湖南", 2025, "物理类", "本科批"
                            ),
                            release_id=release_id,
                            mode=mode,
                        )
                    )

                self.assertEqual(
                    raised.exception.reason,
                    "INDEX_MODEL_MISMATCH",
                )

    def test_vector_mode_returns_repeatable_evidence_with_stable_tiebreak(self):
        release_id = self._seed_release("rel-vector-deterministic-test")
        for doc_id in ("doc-b", "doc-a"):
            self._seed_policy_document(
                release_id,
                doc_id,
                text="学生可以申请转专业。",
                embedding_axis=0,
            )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="vector",
        )
        service = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        )

        first = service.retrieve(query)
        second = service.retrieve(query)

        self.assertEqual(first.status, "FOUND")
        self.assertEqual(
            [item.document.chunk_id for item in first.evidence],
            ["doc-a-chunk", "doc-b-chunk"],
        )
        self.assertEqual(
            [item.evidence_id for item in first.evidence],
            [item.evidence_id for item in second.evidence],
        )
        self.assertEqual(first.evidence[0].release_id, release_id)
        self.assertEqual(first.evidence[0].document.release_id, release_id)
        self.assertEqual(
            first.evidence[0].content_sha256,
            first.evidence[0].document.excerpt_sha256,
        )

    def test_vector_mode_returns_no_evidence_after_a_successful_empty_search(self):
        release_id = self._seed_release("rel-vector-empty-test")

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="vector",
            )
        )

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())
        self.assertEqual(result.diagnostics.vector_candidates, 0)

    def test_vector_candidate_pool_excludes_unprojectable_chunks_before_ranking(self):
        release_id = self._seed_release("rel-vector-invalid-candidate-test")
        self._seed_policy_document(
            release_id,
            "doc-invalid",
            embedding_axis=0,
        )
        self._seed_policy_document(
            release_id,
            "doc-valid",
            embedding_axis=1,
        )
        self.conn.execute(
            """
            UPDATE policy_doc
            SET source_uri = NULL
            WHERE id = 'doc-invalid'
            """
        )

        result = RetrievePolicy(
            self.conn,
            embedder=DeterministicEmbedder(vector=[1.0] + [0.0] * 1023),
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="vector",
                top_k=1,
                pool_k=1,
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-valid"],
        )

    def test_national_and_long_term_policies_match_without_equal_year_filter(self):
        release_id = self._seed_release("rel-long-term-test")
        self._seed_policy_document(
            release_id,
            "doc-national",
            school_id=None,
            document_type="policy",
            issuer_type="national",
            regions=("全国",),
            categories=("不限",),
            batches=("不限",),
            valid_from="2020-01-01",
            valid_to=None,
        )
        self._seed_policy_document(
            release_id,
            "doc-province",
            school_id=None,
            document_type="policy",
            issuer_type="provincial",
            regions=("湖南",),
            categories=("不限",),
            batches=("不限",),
            valid_from="2020-01-01",
            valid_to=None,
        )
        self._seed_policy_document(
            release_id,
            "doc-expired",
            school_id=None,
            document_type="policy",
            regions=("全国",),
            categories=("不限",),
            batches=("不限",),
            valid_from="2020-01-01",
            valid_to="2024-12-31",
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="keyword",
                school_ids=("1001",),
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            [item.document.doc_id for item in result.evidence],
            ["doc-national", "doc-province"],
        )

    def test_all_unprojectable_candidates_are_no_evidence(self):
        release_id = self._seed_release("rel-invalid-evidence-test")
        self._seed_policy_document(release_id, "doc-invalid")
        self.conn.execute(
            """
            UPDATE policy_chunk
            SET text_sha256 = %s, char_start = 0, char_end = 1
            WHERE id = 'doc-invalid-chunk'
            """,
            ("0" * 64,),
        )
        self._bind_policy_snapshot(release_id)

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
            )
        )

        self.assertEqual(
            result.status,
            "NO_EVIDENCE",
        )
        self.assertEqual(result.evidence, ())

    def test_university_document_without_school_identity_is_no_evidence(self):
        release_id = self._seed_release("rel-missing-school-identity-test")
        self._seed_policy_document(
            release_id,
            "doc-invalid-school",
            school_id=None,
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="转专业",
                scope=ApplicabilityScope(
                    "湖南", 2025, "物理类", "本科批"
                ),
                release_id=release_id,
                mode="keyword",
            )
        )

        self.assertEqual(result.status, "NO_EVIDENCE")
        self.assertEqual(result.evidence, ())

    def test_keyword_percent_and_underscore_are_literal_not_wildcards(self):
        release_id = self._seed_release("rel-keyword-escaping-test")
        self._seed_policy_document(
            release_id,
            "doc-percent",
            text="奖学金比例A%B政策。",
        )
        self._seed_policy_document(
            release_id,
            "doc-percent-decoy",
            text="奖学金比例AxyzB政策。",
        )
        self._seed_policy_document(
            release_id,
            "doc-underscore",
            text="字段A_B规定。",
        )
        self._seed_policy_document(
            release_id,
            "doc-underscore-decoy",
            text="字段AXB规定。",
        )

        result = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        ).retrieve(
            PolicyRetrievalQuery(
                principal_id="principal-test",
                query_text="A%B A_B",
                scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
                release_id=release_id,
                mode="keyword",
            )
        )

        self.assertEqual(result.status, "FOUND")
        self.assertEqual(
            {item.document.doc_id for item in result.evidence},
            {"doc-percent", "doc-underscore"},
        )

    def test_missing_staging_and_revoked_releases_are_unavailable(self):
        self.conn.execute(
            """
            INSERT INTO release (release_id, status, manifest, manifest_sha256)
            VALUES ('rel-staging', 'STAGING', '{}'::jsonb, %s)
            """,
            ("3" * 64,),
        )
        self.conn.execute(
            """
            INSERT INTO release (
                release_id, status, manifest, manifest_sha256, published_at, revoked_at
            )
            VALUES ('rel-revoked', 'REVOKED', '{}'::jsonb, %s, NOW(), NOW())
            """,
            ("4" * 64,),
        )

        for release_id in ("rel-missing", "rel-staging", "rel-revoked"):
            with self.subTest(release_id=release_id):
                result = RetrievePolicy(self.conn).retrieve(
                    PolicyRetrievalQuery(
                        principal_id="principal-test",
                        query_text="转专业",
                        scope=ApplicabilityScope(
                            "湖南", 2025, "物理类", "本科批"
                        ),
                        release_id=release_id,
                        mode="keyword",
                    )
                )
                self.assertEqual(result.status, "RELEASE_UNAVAILABLE")
                self.assertEqual(result.evidence, ())

    def test_repeated_query_has_stable_order_and_evidence_ids(self):
        release_id = self._seed_release("rel-deterministic-test")
        for doc_id in ("doc-b", "doc-a"):
            self._seed_policy_document(
                release_id,
                doc_id,
                text="学生可以申请转专业。",
            )
        query = PolicyRetrievalQuery(
            principal_id="principal-test",
            query_text="转专业",
            scope=ApplicabilityScope("湖南", 2025, "物理类", "本科批"),
            release_id=release_id,
            mode="keyword",
        )
        service = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        )

        first = service.retrieve(query)
        second = service.retrieve(query)

        self.assertEqual(
            [item.evidence_id for item in first.evidence],
            [item.evidence_id for item in second.evidence],
        )
        self.assertEqual(
            [item.document.doc_id for item in first.evidence],
            ["doc-a", "doc-b"],
        )


if __name__ == "__main__":
    unittest.main()
