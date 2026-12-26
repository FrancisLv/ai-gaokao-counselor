"""Release 绑定政策快照的纯身份与失败关闭测试。"""
from __future__ import annotations

from copy import deepcopy
import unittest


def sample_policy_snapshot() -> dict:
    return {
        "schema_version": "release-policy-snapshot-v1",
        "policy_as_of": "2025-11-19",
        "embedding_model": "BAAI/bge-large-zh-v1.5",
        "embedding_dim": 1024,
        "index_version": "idx-v1",
        "relevance": {
            "policy_version": "m4a-relevance-v1",
            "min_vector_similarity": 0.5,
            "min_keyword_similarity": 0.1,
        },
        "rerank": {
            "enabled": False,
            "model_name": None,
            "config_version": None,
            "timeout_ms": None,
        },
        "rrf_k": 60,
        "top_k": 5,
        "pool_k": 20,
        "documents": [
            {
                "doc_id": "doc-b",
                "chunk_set_version": "chunks-b",
                "document_content_sha256": "b" * 64,
                "chunk_set_content_sha256": "b" * 64,
                "chunk_count": 1,
                "chunks_sha256": "c" * 64,
                "embedding_model": "BAAI/bge-large-zh-v1.5",
                "embedding_dim": 1024,
                "index_version": "idx-v1",
                "document_type": "charter",
                "issuer_type": "university",
                "school_id": "30",
                "applicability": [
                    {
                        "regions": ["全国"],
                        "categories": ["不限"],
                        "batches": ["不限"],
                        "valid_from": "2025-01-01",
                        "valid_to": "2025-12-31",
                    }
                ],
            },
            {
                "doc_id": "doc-a",
                "chunk_set_version": "chunks-a",
                "document_content_sha256": "a" * 64,
                "chunk_set_content_sha256": "a" * 64,
                "chunk_count": 1,
                "chunks_sha256": "d" * 64,
                "embedding_model": "BAAI/bge-large-zh-v1.5",
                "embedding_dim": 1024,
                "index_version": "idx-v1",
                "document_type": "charter",
                "issuer_type": "university",
                "school_id": "1001",
                "applicability": [
                    {
                        "regions": ["湖南"],
                        "categories": ["物理类", "历史类"],
                        "batches": ["本科批"],
                        "valid_from": "2025-01-01",
                        "valid_to": None,
                    }
                ],
            },
        ],
    }


class PolicySnapshotIdentityTests(unittest.TestCase):
    def test_normalization_is_canonical_and_hash_is_reproducible(self):
        from eval.policy_snapshot import (
            normalize_policy_snapshot,
            policy_snapshot_sha256,
        )

        first = sample_policy_snapshot()
        second = deepcopy(first)
        second["documents"].reverse()
        second["documents"][0]["applicability"][0]["categories"].reverse()

        normalized_first = normalize_policy_snapshot(first)
        normalized_second = normalize_policy_snapshot(second)

        self.assertEqual(normalized_first, normalized_second)
        self.assertEqual(
            [item["doc_id"] for item in normalized_first["documents"]],
            ["doc-a", "doc-b"],
        )
        self.assertEqual(
            normalized_first["documents"][0]["applicability"][0][
                "categories"
            ],
            ["历史类", "物理类"],
        )
        self.assertEqual(
            policy_snapshot_sha256(first),
            policy_snapshot_sha256(second),
        )

    def test_policy_time_and_retrieval_config_change_the_digest(self):
        from eval.policy_snapshot import policy_snapshot_sha256

        baseline = policy_snapshot_sha256(sample_policy_snapshot())
        mutations = (
            ("2025-11-20",),
            (None, 0.51),
            (None, None, 6),
            (None, None, None, 21),
        )
        for index, values in enumerate(mutations):
            with self.subTest(index=index):
                snapshot = sample_policy_snapshot()
                if values[0] is not None:
                    snapshot["policy_as_of"] = values[0]
                elif len(values) == 2 and values[1] is not None:
                    snapshot["relevance"][
                        "min_vector_similarity"
                    ] = values[1]
                elif len(values) == 3 and values[2] is not None:
                    snapshot["top_k"] = values[2]
                else:
                    snapshot["pool_k"] = values[3]
                self.assertNotEqual(
                    policy_snapshot_sha256(snapshot),
                    baseline,
                )

    def test_manifest_snapshot_must_match_its_recorded_digest(self):
        from eval.policy_snapshot import (
            PolicySnapshotError,
            parse_release_policy_snapshot,
            policy_snapshot_sha256,
        )

        snapshot = sample_policy_snapshot()
        digest = policy_snapshot_sha256(snapshot)
        manifest = {
            "policy_snapshot": snapshot,
            "policy_snapshot_sha256": digest,
        }
        parsed = parse_release_policy_snapshot(manifest)
        self.assertEqual(parsed["policy_as_of"], "2025-11-19")

        manifest["policy_snapshot"]["top_k"] = 6
        with self.assertRaises(PolicySnapshotError):
            parse_release_policy_snapshot(manifest)

    def test_missing_or_partial_manifest_snapshot_fails_closed(self):
        from eval.policy_snapshot import (
            PolicySnapshotError,
            parse_release_policy_snapshot,
        )

        self.assertIsNone(parse_release_policy_snapshot({}))
        for manifest in (
            {"policy_snapshot_sha256": "a" * 64},
            {"policy_snapshot": sample_policy_snapshot()},
        ):
            with self.subTest(manifest=manifest):
                with self.assertRaises(PolicySnapshotError):
                    parse_release_policy_snapshot(manifest)


if __name__ == "__main__":
    unittest.main()
