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


class FakeBatchEmbedder:
    model_name = "BAAI/bge-large-zh-v1.5"
    dim = EMBEDDING_DIM

    def __init__(self):
        self.calls: list[list[str]] = []

    def encode(self, texts):
        items = list(texts)
        self.calls.append(items)
        return [
            [
                1.0 if index == 0 else 0.0
                for index in range(self.dim)
            ]
            for _ in items
        ]


class IdentitylessBatchEmbedder:
    def encode(self, texts):
        return [
            [
                1.0 if index == 0 else 0.0
                for index in range(EMBEDDING_DIM)
            ]
            for _ in list(texts)
        ]


class LoadRealPolicySnapshotIntegrationTests(
    RunLifecyclePostgresTest
):
    async def _seed_source_document(
        self,
        *,
        doc_id: str,
        title: str,
        issuer: str,
        raw_path: Path,
        text: str,
        school_id: str | None = None,
        source_uri: str = "https://example.invalid/charter",
        insert_chunk: bool = True,
    ) -> None:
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
                    %s, %s, %s, 2025, '湖南', %s, %s
                )
                """,
                (
                    doc_id,
                    title,
                    issuer,
                    source_uri,
                    str(raw_path),
                ),
            )
            if insert_chunk:
                await conn.execute(
                    """
                    INSERT INTO policy_chunk (
                        id, doc_id, section_path, text, embedding,
                        char_start, char_end
                    ) VALUES (
                        %s, %s, '第二章 > 转专业', %s, %s::vector,
                        0, %s
                    )
                    """,
                    (
                        f"{doc_id}-chunk",
                        doc_id,
                        text,
                        vector,
                        len(text),
                    ),
                )
        finally:
            await conn.close()
        if school_id is not None:
            raw_path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "school_id": school_id,
                        "url": source_uri,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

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
            await self._seed_source_document(
                doc_id="source-real-2025",
                title="北京工业大学2025年招生章程",
                issuer="北京工业大学",
                raw_path=raw_path,
                text=text,
                school_id="30",
                source_uri="https://example.invalid/bju",
            )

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
                snapshot_release = await (
                    await conn.execute(
                        """
                        SELECT manifest
                        FROM release
                        WHERE release_id = %s
                        """,
                        (first["release_id"],),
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
            self.assertEqual(first["split_source_chunk_count"], 0)
            self.assertEqual(first["generated_embedding_count"], 0)
            self.assertEqual(first["reused_embedding_count"], 1)
            self.assertEqual(first["skip_reasons"]["NO_USABLE_CHUNKS"], 0)
            self.assertEqual(
                snapshot_release["manifest"]["policy_snapshot"][
                    "relevance"
                ]["policy_version"],
                "m4a-relevance-v2-anchors",
            )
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

    async def test_long_source_chunk_is_split_without_loss_and_only_parts_are_embedded(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_path = root / "charter.txt"
            text = "甲" * 591 + "\n第二条 重点条款。"
            self.assertGreater(len(text), 600)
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
                        'source-long-2025',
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
                        id, doc_id, section_path, text, embedding,
                        char_start, char_end
                    ) VALUES (
                        'source-long-chunk', 'source-long-2025',
                        '第二章 > 转专业', %s, %s::vector, 0, %s
                    )
                    """,
                    (text, vector, len(text)),
                )
            finally:
                await conn.close()

            embedder = FakeBatchEmbedder()
            first = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
                embedder=embedder,
            )
            conn = await self._connect()
            try:
                first_ids = [
                    row["id"]
                    for row in await (
                        await conn.execute(
                            """
                            SELECT c.id
                            FROM policy_chunk c
                            JOIN policy_doc d ON d.id = c.doc_id
                            WHERE d.id LIKE 'real2025_%'
                            ORDER BY c.char_start
                            """
                        )
                    ).fetchall()
                ]
            finally:
                await conn.close()
            second = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
                embedder=embedder,
            )

            conn = await self._connect()
            try:
                snapshot_doc = await (
                    await conn.execute(
                        """
                        SELECT id, school_id
                        FROM policy_doc
                        WHERE id LIKE 'real2025_%'
                        """
                    )
                ).fetchone()
                chunks = await (
                    await conn.execute(
                        """
                        SELECT id, text, char_start, char_end,
                               embedding IS NULL AS embedding_missing
                        FROM policy_chunk
                        WHERE doc_id = %s
                        ORDER BY char_start
                        """,
                        (snapshot_doc["id"],),
                    )
                ).fetchall()
            finally:
                await conn.close()

            self.assertEqual(first["document_count"], 1)
            self.assertEqual(first["chunk_count"], 2)
            self.assertEqual(first["split_source_chunk_count"], 1)
            self.assertEqual(first["generated_embedding_count"], 2)
            self.assertEqual(first["reused_embedding_count"], 0)
            self.assertTrue(second["replayed"])
            self.assertEqual(first["release_id"], second["release_id"])
            self.assertEqual(snapshot_doc["school_id"], "30")
            self.assertEqual(len(chunks), 2)
            self.assertEqual("".join(row["text"] for row in chunks), text)
            first_end = text.index("\n") + 1
            self.assertEqual(
                [(row["char_start"], row["char_end"]) for row in chunks],
                [
                    (0, first_end),
                    (first_end, len(text)),
                ],
            )
            self.assertTrue(
                all(len(row["text"]) <= 600 for row in chunks)
            )
            self.assertTrue(
                all(not row["embedding_missing"] for row in chunks)
            )
            self.assertEqual(len(embedder.calls), 2)
            self.assertTrue(
                all(len(call) == 2 for call in embedder.calls)
            )
            self.assertEqual(
                [chunk["id"] for chunk in chunks],
                first_ids,
            )

    async def test_long_chunk_keeps_numbered_policy_clauses_together(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_path = root / "湖南农业大学.txt"
            text = (
                "【第四章 招生专业（类）及录取要求】\n"
                "学校2025年招生专业详细信息见附表。\n"
                "报考英语专业的考生，必须为英语语种；报考风景园林专业的考生，"
                "需要有绘画基础；学校非语言类专业不限制外语语种，但学校仅以"
                "英语作为基础外语安排教学，非英语语种的考生应慎重填报。"
                "中外合作办学项目按国家及生源地省级招办关于中外合作办学项目的"
                "政策录取，只录取填报有学校中外合作办学专业志愿的考生。\n"
                "学校各类别、各专业不限男女比例。\n"
                "往届生的录取按照各省（自治区、直辖市）的普通高考招生主管部门"
                "的有关规定办理。\n"
                "考生的身体健康状况以高考招生体检表记载的信息为准，按教育部、"
                "原卫生部、中国残疾人联合会颁布的《普通高等学校招生体检工作指导"
                "意见》（教学〔2003〕3号）及有关补充规定执行。学校从对考生负责、"
                "维护考生利益的原则出发，做如下补充说明：\n"
                "1、考生患有《指导意见》第一条中列出的六大类疾病，所有专业请"
                "谨慎填报。\n"
                "2、色盲、色弱谨慎填报的专业：生物工程、动物科学、动物医学、"
                "应用心理学、生态学、食品科学与工程（含中外合作办学）、农学、"
                "园艺、植物保护、茶学、农业资源与环境、水产养殖学、材料化学、"
                "环境工程、体育教育、视觉传达设计、环境设计、产品设计。\n"
                "3、不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、"
                "按键、信号灯、几何图形者谨慎填报的专业：除色盲、色弱列出专业外，"
                "还包括工商管理、会计学、市场营销、行政管理、劳动与社会保障、"
                "经济学、农林经济管理（含中外合作办学）、农村区域发展。不能准确"
                "在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种颜色的数码、"
                "字母者谨慎填报的专业：计算机科学与技术、智能科学与技术、"
                "数据与大数据技术。\n"
                "学校原则上不予录取健康状况不符合相关专业录取要求的考生。"
            )
            self.assertGreater(len(text), 600)
            raw_path.write_text(text, encoding="utf-8")
            await self._seed_source_document(
                doc_id="source-health-context",
                title="湖南农业大学2025年普通高校招生章程",
                issuer="湖南农业大学",
                raw_path=raw_path,
                text=text,
                school_id="392",
                source_uri="https://example.invalid/hunau",
            )

            result = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
                embedder=FakeBatchEmbedder(),
            )
            conn = await self._connect()
            try:
                snapshot_doc = await (
                    await conn.execute(
                        """
                        SELECT id
                        FROM policy_doc
                        WHERE id LIKE 'real2025_%'
                        """
                    )
                ).fetchone()
                chunks = await (
                    await conn.execute(
                        """
                        SELECT text
                        FROM policy_chunk
                        WHERE doc_id = %s
                        ORDER BY char_start
                        """,
                        (snapshot_doc["id"],),
                    )
                ).fetchall()
            finally:
                await conn.close()

            self.assertEqual(result["chunk_count"], 2)
            self.assertEqual("".join(row["text"] for row in chunks), text)
            health_chunks = [
                row["text"]
                for row in chunks
                if "健康状况不符合相关专业录取要求" in row["text"]
            ]
            self.assertEqual(len(health_chunks), 1)
            health_chunk = health_chunks[0]
            for phrase in (
                "普通高等学校招生体检工作指导意见",
                "六大类疾病",
                "色盲、色弱谨慎填报的专业",
                "计算机科学与技术",
                "学校原则上不予录取",
            ):
                self.assertIn(phrase, health_chunk)
            self.assertNotIn("报考英语专业", health_chunk)
            self.assertLessEqual(len(health_chunk), 600)

    async def test_injected_embedder_must_declare_its_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_path = root / "long.txt"
            text = "甲" * 601
            raw_path.write_text(text, encoding="utf-8")
            await self._seed_source_document(
                doc_id="source-identityless-embedder",
                title="身份缺失测试大学2025年招生章程",
                issuer="身份缺失测试大学",
                raw_path=raw_path,
                text=text,
                school_id="9880",
                source_uri="https://example.invalid/identityless",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "embedding 模型身份",
            ):
                await asyncio.to_thread(
                    load_real_policy_snapshot,
                    source_dsn=self.dsn,
                    target_dsn=self.dsn,
                    policy_as_of=date(2025, 11, 19),
                    embedder=IdentitylessBatchEmbedder(),
                )

    async def test_school_identity_mapping_requires_exact_unique_university_name(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    INSERT INTO university (school_id, name, province)
                    VALUES
                        ('9850', '唯一测试大学', '湖南'),
                        ('9851', '歧义大学', '湖南'),
                        ('9852', '歧义 大学', '湖南')
                    """
                )
            finally:
                await conn.close()

            unique_path = root / "unique.txt"
            unique_text = "第一条 唯一测试大学条款。"
            unique_path.write_text(unique_text, encoding="utf-8")
            unique_path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "url": "https://example.invalid/unique",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-unique-school",
                title="唯一测试大学2025年招生章程",
                issuer="唯一 测试大学",
                raw_path=unique_path,
                text=unique_text,
                source_uri="https://example.invalid/unique",
            )

            ambiguous_path = root / "ambiguous.txt"
            ambiguous_text = "第一条 歧义大学条款。"
            ambiguous_path.write_text(ambiguous_text, encoding="utf-8")
            ambiguous_path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "url": "https://example.invalid/ambiguous",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-ambiguous-school",
                title="歧义大学2025年招生章程",
                issuer="歧义大学",
                raw_path=ambiguous_path,
                text=ambiguous_text,
                source_uri="https://example.invalid/ambiguous",
            )

            missing_path = root / "missing.txt"
            missing_text = "第一条 缺失学校身份条款。"
            missing_path.write_text(missing_text, encoding="utf-8")
            missing_path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "url": "https://example.invalid/missing",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-missing-school",
                title="未收录大学2025年招生章程",
                issuer="未收录大学",
                raw_path=missing_path,
                text=missing_text,
                source_uri="https://example.invalid/missing",
            )

            result = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )

            conn = await self._connect()
            try:
                snapshot_docs = await (
                    await conn.execute(
                        """
                        SELECT school_id
                        FROM policy_doc
                        WHERE id LIKE 'real2025_%'
                        ORDER BY school_id
                        """
                    )
                ).fetchall()
            finally:
                await conn.close()

            self.assertEqual(result["document_count"], 1)
            self.assertEqual(
                [row["school_id"] for row in snapshot_docs],
                ["9850"],
            )
            self.assertEqual(
                result["skip_reasons"]["AMBIGUOUS_SCHOOL_ID"],
                1,
            )
            self.assertEqual(
                result["skip_reasons"]["MISSING_SCHOOL_ID"],
                1,
            )

    async def test_suffixless_multi_campus_name_is_audited_as_ambiguous(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    INSERT INTO university (school_id, name, province)
                    VALUES
                        ('9870', '华北电力大学（北京）', '北京'),
                        ('9871', '华北电力大学（保定）', '河北')
                    """
                )
            finally:
                await conn.close()

            raw_path = root / "huadian.txt"
            raw_path.write_text(
                "第一条 多校区歧义条款。",
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-suffixless-ambiguous",
                title="华北电力大学2025年招生章程",
                issuer="华北电力大学",
                raw_path=raw_path,
                text="第一条 多校区歧义条款。",
                source_uri="https://example.invalid/huadian",
            )
            valid_path = root / "valid.txt"
            valid_text = "第一条 有效章程条款。"
            valid_path.write_text(valid_text, encoding="utf-8")
            await self._seed_source_document(
                doc_id="source-valid-for-ambiguity",
                title="有效测试大学2025年招生章程",
                issuer="有效测试大学",
                raw_path=valid_path,
                text=valid_text,
                school_id="9872",
                source_uri="https://example.invalid/valid",
            )

            result = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )

            self.assertEqual(result["document_count"], 1)
            self.assertEqual(
                result["skip_reasons"]["AMBIGUOUS_SCHOOL_ID"],
                1,
            )
            self.assertEqual(
                result["skip_reasons"]["MISSING_SCHOOL_ID"],
                0,
            )

    async def test_school_identity_mapping_strips_only_known_title_suffixes(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    INSERT INTO university (school_id, name, province)
                    VALUES
                        ('9860', '后缀测试大学', '湖南'),
                        ('9861', '多校区大学（北京）', '北京'),
                        ('9862', '多校区大学（保定）', '河北')
                    """
                )
            finally:
                await conn.close()

            valid_path = root / "suffix-valid.txt"
            valid_text = "第一条 后缀匹配有效。"
            valid_path.write_text(valid_text, encoding="utf-8")
            valid_path.with_suffix(".json").write_text(
                json.dumps(
                    {"url": "https://example.invalid/suffix-valid"},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-suffix-valid",
                title="后缀测试大学2025年招生章程",
                issuer="后缀测试大学夏季普通高考",
                raw_path=valid_path,
                text=valid_text,
                source_uri="https://example.invalid/suffix-valid",
            )

            ambiguous_path = root / "suffix-ambiguous.txt"
            ambiguous_text = "第一条 多校区歧义。"
            ambiguous_path.write_text(
                ambiguous_text,
                encoding="utf-8",
            )
            ambiguous_path.with_suffix(".json").write_text(
                json.dumps(
                    {"url": "https://example.invalid/suffix-ambiguous"},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-suffix-ambiguous",
                title="多校区大学2025年招生章程",
                issuer="多校区大学普通",
                raw_path=ambiguous_path,
                text=ambiguous_text,
                source_uri="https://example.invalid/suffix-ambiguous",
            )

            result = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )

            conn = await self._connect()
            try:
                snapshot_docs = await (
                    await conn.execute(
                        """
                        SELECT school_id
                        FROM policy_doc
                        WHERE id LIKE 'real2025_%'
                        """
                    )
                ).fetchall()
            finally:
                await conn.close()

            self.assertEqual(result["document_count"], 1)
            self.assertEqual(
                [row["school_id"] for row in snapshot_docs],
                ["9860"],
            )
            self.assertEqual(
                result["skip_reasons"]["AMBIGUOUS_SCHOOL_ID"],
                1,
            )

    async def test_snapshot_audit_counts_missing_uri_content_and_empty_documents(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            valid_path = root / "valid.txt"
            valid_path.write_text("第一条 有效条款。", encoding="utf-8")
            await self._seed_source_document(
                doc_id="source-valid-audit",
                title="有效大学2025年招生章程",
                issuer="有效大学",
                raw_path=valid_path,
                text="第一条 有效条款。",
                school_id="9201",
            )

            missing_uri_path = root / "missing-uri.txt"
            missing_uri_path.write_text(
                "第一条 缺少来源。",
                encoding="utf-8",
            )
            missing_uri_path.with_suffix(".json").write_text(
                json.dumps(
                    {"school_id": "9202"},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            await self._seed_source_document(
                doc_id="source-missing-uri",
                title="缺来源大学2025年招生章程",
                issuer="缺来源大学",
                raw_path=missing_uri_path,
                text="第一条 缺少来源。",
                source_uri="",
            )

            missing_content_path = root / "missing-content.txt"
            await self._seed_source_document(
                doc_id="source-missing-content",
                title="缺内容大学2025年招生章程",
                issuer="缺内容大学",
                raw_path=missing_content_path,
                text="第一条 缺少内容。",
                source_uri="https://example.invalid/missing-content",
            )

            empty_path = root / "no-chunks.txt"
            empty_path.write_text("第一条 没有分块。", encoding="utf-8")
            await self._seed_source_document(
                doc_id="source-no-chunks",
                title="空分块大学2025年招生章程",
                issuer="空分块大学",
                raw_path=empty_path,
                text="第一条 没有分块。",
                school_id="9203",
                insert_chunk=False,
            )

            result = await asyncio.to_thread(
                load_real_policy_snapshot,
                source_dsn=self.dsn,
                target_dsn=self.dsn,
                policy_as_of=date(2025, 11, 19),
            )

            self.assertEqual(result["document_count"], 1)
            self.assertEqual(result["skip_reasons"]["MISSING_SOURCE_URI"], 1)
            self.assertEqual(
                result["skip_reasons"]["MISSING_CONTENT_SHA256"],
                1,
            )
            self.assertEqual(result["skip_reasons"]["NO_USABLE_CHUNKS"], 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
