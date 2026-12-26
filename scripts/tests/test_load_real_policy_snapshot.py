"""真实 2025 招生章程政策快照的非破坏性装载集成测试。"""
from __future__ import annotations

import asyncio
from datetime import date
import json
from pathlib import Path
import sys
import tempfile

import psycopg
from psycopg.rows import dict_row


ROOT = Path(__file__).resolve().parents[2]
for path in (
    ROOT / "scripts",
    ROOT / "services" / "orchestrator" / "tests",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from load_real_policy_snapshot import (  # noqa: E402
    EMBEDDING_DIM,
    load_real_policy_snapshot,
)
from run_lifecycle_support import RunLifecyclePostgresTest  # noqa: E402


class LoadRealPolicySnapshotIntegrationTests(
    RunLifecyclePostgresTest
):
    async def test_non_destructive_snapshot_load_is_idempotent_and_retrievable(self):
        from rag.policy_retrieval import (
            ApplicabilityScope,
            PolicyRetrievalQuery,
            RetrievePolicy,
        )

        existing_release_id = await self.seed_release(
            release_id="rel-existing-non-destructive",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_path = root / "charter.txt"
            text = "第一条 学生可以申请转专业。"
            raw_path.write_text(text, encoding="utf-8")
            raw_path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "school_id": "30",
                        "url": "https://example.invalid/bju",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            vector = "[" + ",".join(
                ["0"] * (EMBEDDING_DIM - 1) + ["1"]
            ) + "]"
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    INSERT INTO policy_doc (
                        id, title, issuer, effective_year, region,
                        source_uri, raw_path
                    ) VALUES (
                        'source-real-2025',
                        '北京工业大学2025年招生章程',
                        '北京工业大学', 2025, '湖南',
                        'https://example.invalid/bju',
                        %s
                    )
                    """,
                    (str(raw_path),),
                )
                await conn.execute(
                    """
                    INSERT INTO policy_chunk (
                        id, doc_id, section_path, text, embedding
                    ) VALUES (
                        'source-real-chunk', 'source-real-2025',
                        '第二章 > 转专业', %s, %s::vector
                    )
                    """,
                    (text, vector),
                )
            finally:
                await conn.close()

            first = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )
            second = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )

            conn = await self._connect()
            try:
                existing = await (
                    await conn.execute(
                        """
                        SELECT status
                        FROM release
                        WHERE release_id = %s
                        """,
                        (existing_release_id,),
                    )
                ).fetchone()
                source_doc = await (
                    await conn.execute(
                        """
                        SELECT raw_path
                        FROM policy_doc
                        WHERE id = 'source-real-2025'
                        """
                    )
                ).fetchone()
                snapshot_docs = await (
                    await conn.execute(
                        """
                        SELECT count(*) AS count
                        FROM policy_doc
                        WHERE issuer = '北京工业大学'
                        """
                    )
                ).fetchone()
            finally:
                await conn.close()
            self.assertEqual(existing["status"], "PUBLISHED")
            self.assertEqual(source_doc["raw_path"], str(raw_path))
            self.assertEqual(snapshot_docs["count"], 2)
            self.assertEqual(first["release_id"], second["release_id"])
            self.assertTrue(second["replayed"])
            self.assertEqual(first["status"], "STAGING")
            self.assertEqual(first["document_count"], 1)
            self.assertEqual(first["chunk_count"], 1)
            self.assertRegex(
                first["policy_snapshot_sha256"],
                r"^[0-9a-f]{64}$",
            )
            # 政策快照源 release 独立保持 STAGING；这里仅模拟它被
            # prepare/activate 绑定到正式 release 后的在线读取路径。
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release
                    SET status = 'PUBLISHED',
                        published_at = NOW()
                    WHERE release_id = %s
                    """,
                    (first["release_id"],),
                )
            finally:
                await conn.close()

            def retrieve():
                connection = psycopg.connect(
                    self.dsn,
                    row_factory=dict_row,
                )
                try:
                    return RetrievePolicy(
                        connection,
                        today=lambda: date(2026, 12, 26),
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
                            release_id=first["release_id"],
                            mode="keyword",
                            school_ids=("30",),
                        )
                    )
                finally:
                    connection.close()

            result = await asyncio.to_thread(retrieve)
            self.assertEqual(result.status, "FOUND")
            self.assertEqual(result.evidence[0].document.school_id, "30")
            self.assertEqual(result.evidence[0].document.excerpt, text)
            self.assertEqual(
                result.evidence[0].document.chunk_set_version[:3],
                "cs_",
            )


if __name__ == "__main__":
    import unittest
    unittest.main()
