"""版本化 release 准备、证据失败关闭、启用与回滚的真实库集成测试。"""
from __future__ import annotations

import asyncio
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
from uuid import uuid4

from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR_TESTS = ROOT / "services" / "orchestrator" / "tests"
for path in (
    ROOT / "scripts",
    ORCHESTRATOR_TESTS,
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from manage_versioned_release import (  # noqa: E402
    activate_agent_trajectory_release,
    activate_readonly_inquiry_release,
    activate_versioned_release,
    prepare_versioned_release,
    release_status,
    rollback_versioned_release,
)
from run_lifecycle_support import RunLifecyclePostgresTest  # noqa: E402
from test_versioned_release import (  # noqa: E402
    build_isolated_agent_trajectory_release_evidence,
    build_isolated_readonly_release_evidence,
    build_isolated_release_evidence,
)


class VersionedReleaseOperationIntegrationTests(
    RunLifecyclePostgresTest
):
    async def _seed_policy_binding(
        self,
        release_id: str,
        *,
        doc_suffix: str,
        index_version: str = "idx-v1",
    ) -> str:
        doc_id = f"doc-{doc_suffix}"
        chunk_set_version = f"chunks-{doc_suffix}"
        chunk_id = f"chunk-{doc_suffix}"
        text = "学生可以申请转专业。"
        content_sha256 = hashlib.sha256(
            doc_id.encode("utf-8")
        ).hexdigest()
        vector = "[" + ",".join(["0"] * 1023 + ["1"]) + "]"
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO policy_doc (
                    id, title, issuer, effective_year, region,
                    source_uri, raw_storage_uri, document_type,
                    issuer_type, issuer_id, school_id, fetched_at,
                    content_sha256
                ) VALUES (
                    %s, %s, '湖南测试大学', 2025, '湖南',
                    %s, 's3://bucket/charter.txt', 'charter',
                    'university', 'school-1001', '1001', NOW(), %s
                )
                """,
                (
                    doc_id,
                    f"{doc_id} 2025年招生章程",
                    f"https://example.invalid/{doc_id}",
                    content_sha256,
                ),
            )
            await conn.execute(
                """
                INSERT INTO policy_chunk_set (
                    chunk_set_version, doc_id, content_sha256,
                    embedding_model, embedding_dim, index_version
                ) VALUES (
                    %s, %s, %s,
                    'deterministic-test', 1024, %s
                )
                """,
                (
                    chunk_set_version,
                    doc_id,
                    content_sha256,
                    index_version,
                ),
            )
            await conn.execute(
                """
                INSERT INTO policy_chunk (
                    id, doc_id, chunk_set_version, section_path,
                    text, text_sha256, char_start, char_end,
                    embedding, embedding_model, embedding_dim,
                    index_version
                ) VALUES (
                    %s, %s, %s, '第二章 > 转专业',
                    %s, %s, 0, %s, %s::vector,
                    'deterministic-test', 1024, %s
                )
                """,
                (
                    chunk_id,
                    doc_id,
                    chunk_set_version,
                    text,
                    hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    len(text),
                    vector,
                    index_version,
                ),
            )
            await conn.execute(
                """
                INSERT INTO policy_applicability (
                    doc_id, regions, categories, batches,
                    valid_from, valid_to
                ) VALUES (
                    %s, ARRAY['湖南'], ARRAY['物理类'],
                    ARRAY['本科批'],
                    DATE '2025-01-01', DATE '2025-12-31'
                )
                """,
                (doc_id,),
            )
            await conn.execute(
                """
                INSERT INTO release_policy_doc (
                    release_id, doc_id, chunk_set_version
                ) VALUES (%s, %s, %s)
                """,
                (release_id, doc_id, chunk_set_version),
            )
            await conn.execute(
                """
                INSERT INTO release_policy_index (
                    release_id, embedding_model, embedding_dim,
                    index_version
                ) VALUES (
                    %s, 'deterministic-test', 1024, %s
                )
                """,
                (release_id, index_version),
            )
            await conn.execute(
                """
                INSERT INTO release_policy_relevance (
                    release_id, policy_version,
                    min_vector_similarity, min_keyword_similarity
                ) VALUES (
                    %s, 'relevance-v1', 0.5, 0.1
                )
                """,
                (release_id,),
            )
            await conn.execute(
                """
                INSERT INTO release_policy_rerank (
                    release_id, enabled, model_name,
                    config_version, timeout_ms
                ) VALUES (%s, FALSE, NULL, NULL, NULL)
                """,
                (release_id,),
            )
        finally:
            await conn.close()
        return doc_id

    async def _seed_base_llm_release(
        self,
        *,
        status: str = "PUBLISHED",
        release_id: str = "rel-versioned-base",
    ) -> str:
        base_release_id = await self.seed_release(
            status=status,
            release_id=release_id,
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO llm_price_table (
                    price_table_version, effective_at, published_at
                ) VALUES ('test-price-v1', NOW(), NOW())
                ON CONFLICT DO NOTHING
                """
            )
            await conn.execute(
                """
                INSERT INTO llm_role_route (
                    release_id, role, route_version,
                    primary_model_id, fallback_model_ids,
                    max_output_tokens, timeout_ms, max_attempts,
                    price_table_version, requires_response_schema,
                    allowed_data_classes, allow_result_cache
                ) VALUES (
                    %s, 'report_explain',
                    'report-explain-deepseek-v1',
                    'deepseek-v4-pro', ARRAY['deepseek-flash'],
                    4096, 20000, 2, 'test-price-v1', TRUE,
                    ARRAY['PUBLIC_DATA', 'PRINCIPAL_DATA'], FALSE
                )
                """,
                (base_release_id,),
            )
            await conn.execute(
                """
                INSERT INTO llm_role_route (
                    release_id, role, route_version,
                    primary_model_id, fallback_model_ids,
                    max_output_tokens, timeout_ms, max_attempts,
                    price_table_version, requires_response_schema,
                    allowed_data_classes, allow_result_cache
                ) VALUES (
                    %s, 'profile',
                    'profile-intent-deepseek-v1',
                    'deepseek-v4-pro', ARRAY['deepseek-flash'],
                    4096, 20000, 2, 'test-price-v1', TRUE,
                    ARRAY['PUBLIC_DATA', 'PRINCIPAL_DATA'], FALSE
                )
                """,
                (base_release_id,),
            )
            await conn.execute(
                """
                INSERT INTO llm_prompt_template (
                    release_id, prompt_template_key,
                    prompt_template_version, system_template,
                    user_template, template_sha256
                ) VALUES (
                    %s, 'm5b_report_explain_answer', 'v4',
                    'legacy system', 'legacy user', %s
                )
                """,
                (base_release_id, "a" * 64),
            )
            await conn.execute(
                """
                INSERT INTO llm_prompt_template (
                    release_id, prompt_template_key,
                    prompt_template_version, system_template,
                    user_template, template_sha256
                ) VALUES (
                    %s, 'm5b_conversation_intent', 'v7',
                    'intent system', 'intent user', %s
                )
                """,
                (base_release_id, "b" * 64),
            )
            await conn.execute(
                """
                INSERT INTO llm_response_schema (
                    release_id, response_schema_key,
                    response_schema_version, schema_json,
                    schema_sha256
                ) VALUES (
                    %s, 'm5b_conversation_intent_v1', 'v6',
                    '{"type":"object"}'::jsonb, %s
                )
                """,
                (base_release_id, "c" * 64),
            )
        finally:
            await conn.close()
        return base_release_id

    async def _activate_with_isolated_evidence(
        self,
        *,
        root: Path,
        release_id: str,
        golden_dir: Path,
    ) -> dict:
        evidence = await self._persist_isolated_release_evidence(
            root=root,
            release_id=release_id,
            golden_dir=golden_dir,
        )
        return activate_versioned_release(
            self.dsn,
            release_id=release_id,
            actor="Francis-test",
            **evidence,
        )

    async def _persist_isolated_release_evidence(
        self,
        *,
        root: Path,
        release_id: str,
        golden_dir: Path,
    ) -> dict[str, Path]:
        from eval.eval_run import persist_eval_run

        evidence = build_isolated_release_evidence(
            root,
            release_id=release_id,
            golden_dir=golden_dir,
        )
        eval_payload = json.loads(
            evidence["report_explain_eval"].read_text(
                encoding="utf-8"
            )
        )
        await persist_eval_run(self.dsn, eval_payload)
        return evidence

    async def _persist_isolated_readonly_release_evidence(
        self,
        *,
        root: Path,
        release_id: str,
        golden_dir: Path,
    ) -> dict[str, Path]:
        from eval.eval_run import persist_eval_run

        evidence = build_isolated_readonly_release_evidence(
            root,
            release_id=release_id,
            golden_dir=golden_dir,
        )
        eval_payload = json.loads(
            evidence["readonly_inquiry_eval"].read_text(
                encoding="utf-8"
            )
        )
        await persist_eval_run(self.dsn, eval_payload)
        return evidence

    async def _persist_isolated_agent_release_evidence(
        self,
        *,
        root: Path,
        release_id: str,
        golden_dir: Path,
        agent_git_sha: str,
        persist_fault: bool = True,
    ) -> dict[str, Path]:
        from eval.eval_run import persist_eval_run

        evidence = (
            build_isolated_agent_trajectory_release_evidence(
                root,
                release_id=release_id,
                golden_dir=golden_dir,
                agent_git_sha=agent_git_sha,
            )
        )
        keys = ["agent_trajectory_eval"]
        if persist_fault:
            keys.append("fault_injected_eval")
        for key in keys:
            payload = json.loads(
                evidence[key].read_text(encoding="utf-8")
            )
            await persist_eval_run(self.dsn, payload)
        return evidence

    async def test_prepare_fail_closed_activate_and_rollback(self):
        from eval.eval_run import persist_eval_run

        base_release_id = await self._seed_base_llm_release()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["dataset_version"] = golden_dir.name
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
            )
            target_release_id = prepared["release_id"]
            conn = await self._connect()
            try:
                prompts = await (
                    await conn.execute(
                        """
                        SELECT release_id, system_template,
                               template_sha256
                        FROM llm_prompt_template
                        WHERE prompt_template_key =
                              'm5b_report_explain_answer'
                          AND prompt_template_version = 'v4'
                          AND release_id = ANY(%s)
                        ORDER BY release_id
                        """,
                        ([base_release_id, target_release_id],),
                    )
                ).fetchall()
            finally:
                await conn.close()
            by_release = {
                row["release_id"]: row for row in prompts
            }
            self.assertEqual(
                by_release[base_release_id]["system_template"],
                "legacy system",
            )
            self.assertEqual(
                by_release[base_release_id]["template_sha256"],
                "a" * 64,
            )
            self.assertNotEqual(
                by_release[target_release_id]["system_template"],
                "legacy system",
            )
            evidence = build_isolated_release_evidence(
                root,
                release_id=target_release_id,
                golden_dir=golden_dir,
            )
            eval_payload = json.loads(
                evidence["report_explain_eval"].read_text(
                    encoding="utf-8"
                )
            )
            await persist_eval_run(self.dsn, eval_payload)

            baseline_path = evidence["real_model_baseline"]
            valid_baseline = baseline_path.read_bytes()
            baseline = json.loads(valid_baseline)
            baseline["status"] = "NOT_RUN"
            baseline_path.write_text(
                json.dumps(
                    baseline,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                activate_versioned_release(
                    self.dsn,
                    release_id=target_release_id,
                    actor="Francis-test",
                    **evidence,
                )
            self.assertEqual(
                release_status(self.dsn)["active_release_id"],
                base_release_id,
            )

            baseline_path.write_bytes(valid_baseline)
            activated = activate_versioned_release(
                self.dsn,
                release_id=target_release_id,
                actor="Francis-test",
                **evidence,
            )
            self.assertEqual(
                activated["release_id"],
                target_release_id,
            )
            self.assertEqual(
                activated["evidence_profile"],
                "REPORT_EXPLAIN",
            )
            self.assertEqual(
                release_status(self.dsn)["active_release_id"],
                target_release_id,
            )
            self.assertEqual(
                release_status(self.dsn)["evidence_profile"],
                "REPORT_EXPLAIN",
            )

            rolled_back = rollback_versioned_release(
                self.dsn,
                actor="Francis-test",
                reason="integration rollback drill",
            )
            self.assertEqual(
                rolled_back["release_id"],
                base_release_id,
            )
            active = release_status(self.dsn)
            self.assertEqual(
                active["active_release_id"],
                base_release_id,
            )
            self.assertEqual(
                active["runtime_config"][
                    "probability_algorithm_version"
                ],
                "weighted-hit-v1",
            )
            self.assertEqual(
                active["runtime_config"][
                    "report_explain_contract_version"
                ],
                "report-explain-v1",
            )
            conn = await self._connect()
            try:
                rows = await (
                    await conn.execute(
                        """
                        SELECT operation_type, release_id
                        FROM runtime_release_operation
                        WHERE scope = 'default'
                        ORDER BY operation_id
                        """
                    )
                ).fetchall()
            finally:
                await conn.close()
            self.assertEqual(
                [
                    (row["operation_type"], row["release_id"])
                    for row in rows
                ],
                [
                    ("PUBLISH", target_release_id),
                    ("ACTIVATE", target_release_id),
                    ("ROLLBACK", base_release_id),
                ],
            )

    async def test_readonly_inquiry_activate_and_rollback(self):
        base_release_id = await self._seed_base_llm_release(
            release_id="rel-readonly-base",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["dataset_version"] = golden_dir.name
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
            )
            target_release_id = prepared["release_id"]
            evidence = (
                await self._persist_isolated_readonly_release_evidence(
                    root=root,
                    release_id=target_release_id,
                    golden_dir=golden_dir,
                )
            )
            activated = activate_readonly_inquiry_release(
                self.dsn,
                release_id=target_release_id,
                actor="Francis-test",
                **evidence,
            )

            self.assertEqual(
                activated["evidence_profile"],
                "READONLY_INQUIRY",
            )
            self.assertEqual(
                release_status(self.dsn)["active_release_id"],
                target_release_id,
            )
            self.assertEqual(
                release_status(self.dsn)["evidence_profile"],
                "READONLY_INQUIRY",
            )
            self.assertIn(
                "READONLY_INQUIRY_EVAL",
                {
                    ref["kind"]
                    for ref in activated["evidence_refs"]
                },
            )

            rolled_back = rollback_versioned_release(
                self.dsn,
                actor="Francis-test",
                reason="readonly activation rollback drill",
            )
            self.assertEqual(
                rolled_back["release_id"],
                base_release_id,
            )

    async def test_agent_trajectory_activate_dry_run_and_rollback(self):
        base_release_id = await self._seed_base_llm_release(
            release_id="rel-agent-trajectory-base",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["dataset_version"] = golden_dir.name
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
            )
            target_release_id = prepared["release_id"]
            evidence = (
                await self._persist_isolated_agent_release_evidence(
                    root=root,
                    release_id=target_release_id,
                    golden_dir=golden_dir,
                    agent_git_sha="b" * 40,
                    persist_fault=False,
                )
            )
            with self.assertRaisesRegex(
                ValueError,
                "fault-injected evaluation is not persisted",
            ):
                activate_agent_trajectory_release(
                    self.dsn,
                    release_id=target_release_id,
                    actor="Francis-test",
                    dry_run=True,
                    **evidence,
                )
            from eval.eval_run import persist_eval_run

            fault_payload = json.loads(
                evidence["fault_injected_eval"].read_text(
                    encoding="utf-8"
                )
            )
            await persist_eval_run(self.dsn, fault_payload)

            dry_run = activate_agent_trajectory_release(
                self.dsn,
                release_id=target_release_id,
                actor="Francis-test",
                dry_run=True,
                **evidence,
            )
            self.assertEqual(dry_run["action"], "VALIDATE")
            self.assertTrue(dry_run["dry_run"])
            self.assertTrue(dry_run["would_apply"])
            self.assertEqual(
                dry_run["evidence_profile"],
                "AGENT_TRAJECTORY_EVAL",
            )
            self.assertEqual(
                release_status(self.dsn)["active_release_id"],
                base_release_id,
            )
            conn = await self._connect()
            try:
                target_status = await (
                    await conn.execute(
                        """
                        SELECT status
                        FROM release
                        WHERE release_id = %s
                        """,
                        (target_release_id,),
                    )
                ).fetchone()
            finally:
                await conn.close()
            self.assertEqual(target_status["status"], "STAGING")

            activated = activate_agent_trajectory_release(
                self.dsn,
                release_id=target_release_id,
                actor="Francis-test",
                **evidence,
            )
            self.assertEqual(
                activated["evidence_profile"],
                "AGENT_TRAJECTORY_EVAL",
            )
            self.assertIn(
                "AGENT_TRAJECTORY_EVAL",
                {
                    ref["kind"]
                    for ref in activated["evidence_refs"]
                },
            )
            active = release_status(self.dsn)
            self.assertEqual(
                active["active_release_id"],
                target_release_id,
            )
            self.assertEqual(
                active["evidence_profile"],
                "AGENT_TRAJECTORY_EVAL",
            )

            replayed = activate_agent_trajectory_release(
                self.dsn,
                release_id=target_release_id,
                actor="Francis-test",
                dry_run=True,
                **evidence,
            )
            self.assertTrue(replayed["replayed"])
            self.assertFalse(replayed["would_apply"])
            self.assertEqual(
                replayed["evidence_profile"],
                "AGENT_TRAJECTORY_EVAL",
            )

            rolled_back = rollback_versioned_release(
                self.dsn,
                actor="Francis-test",
                reason="agent trajectory rollback drill",
            )
            self.assertEqual(
                rolled_back["release_id"],
                base_release_id,
            )
            rolled_back_status = release_status(self.dsn)
            self.assertEqual(
                rolled_back_status["active_release_id"],
                base_release_id,
            )
            self.assertEqual(
                rolled_back_status["evidence_profile"],
                "LEGACY_UNVERSIONED",
            )

    async def test_policy_snapshot_prepare_activate_and_rollback(self):
        from eval.policy_snapshot import policy_snapshot_sha256

        base_release_id = await self._seed_base_llm_release(
            release_id="rel-policy-snapshot-base",
        )
        doc_id = await self._seed_policy_binding(
            base_release_id,
            doc_suffix="policy-snapshot",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["dataset_version"] = golden_dir.name
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared_a = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
                policy_as_of="2025-11-19",
            )
            release_a = prepared_a["release_id"]
            self.assertRegex(
                prepared_a["policy_snapshot_sha256"],
                r"^[0-9a-f]{64}$",
            )
            activation_a_root = root / "activation-a"
            activation_a_root.mkdir()
            evidence_a = await self._persist_isolated_release_evidence(
                root=activation_a_root,
                release_id=release_a,
                golden_dir=golden_dir,
            )
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release_policy_index
                    SET index_version = 'idx-v2'
                    WHERE release_id = %s
                    """,
                    (release_a,),
                )
            finally:
                await conn.close()
            with self.assertRaises(ValueError):
                activate_versioned_release(
                    self.dsn,
                    release_id=release_a,
                    actor="Francis-test",
                    **evidence_a,
                )
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release_policy_index
                    SET index_version = 'idx-v1'
                    WHERE release_id = %s
                    """,
                    (release_a,),
                )
            finally:
                await conn.close()
            activate_versioned_release(
                self.dsn,
                release_id=release_a,
                actor="Francis-test",
                **evidence_a,
            )

            prepared_b = prepare_versioned_release(
                self.dsn,
                base_release_id=release_a,
                actor="Francis-test",
                algorithm_golden=golden_dir,
                policy_top_k=6,
                policy_pool_k=20,
            )
            release_b = prepared_b["release_id"]
            self.assertNotEqual(release_a, release_b)
            conn = await self._connect()
            try:
                snapshot_a = (
                    await (
                        await conn.execute(
                            """
                            SELECT manifest
                            FROM release
                            WHERE release_id = %s
                            """,
                            (release_a,),
                        )
                    ).fetchone()
                )["manifest"]["policy_snapshot"]
                snapshot_b = (
                    await (
                        await conn.execute(
                            """
                            SELECT manifest
                            FROM release
                            WHERE release_id = %s
                            """,
                            (release_b,),
                        )
                    ).fetchone()
                )["manifest"]["policy_snapshot"]
            finally:
                await conn.close()
            self.assertEqual(snapshot_a["top_k"], 5)
            self.assertEqual(snapshot_b["top_k"], 6)
            self.assertEqual(
                snapshot_b["policy_as_of"],
                "2025-11-19",
            )
            activation_b_root = root / "activation-b"
            activation_b_root.mkdir()
            await self._activate_with_isolated_evidence(
                root=activation_b_root,
                release_id=release_b,
                golden_dir=golden_dir,
            )

            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release_policy_index
                    SET index_version = 'idx-v2'
                    WHERE release_id = %s
                    """,
                    (release_a,),
                )
            finally:
                await conn.close()
            with self.assertRaises(ValueError):
                rollback_versioned_release(
                    self.dsn,
                    actor="Francis-test",
                    reason="tampered policy target",
                    to_release_id=release_a,
                )

            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE release_policy_index
                    SET index_version = 'idx-v1'
                    WHERE release_id = %s
                    """,
                    (release_a,),
                )
            finally:
                await conn.close()
            rolled_back = rollback_versioned_release(
                self.dsn,
                actor="Francis-test",
                reason="policy snapshot rollback drill",
                to_release_id=release_a,
            )
            self.assertEqual(rolled_back["release_id"], release_a)
            self.assertEqual(
                release_status(self.dsn)["active_release_id"],
                release_a,
            )

            from psycopg.rows import dict_row as sync_dict_row
            import psycopg
            from rag.policy_retrieval import (
                ApplicabilityScope,
                PolicyRetrievalQuery,
                RetrievePolicy,
            )

            def retrieve_old_report_policy():
                connection = psycopg.connect(
                    self.dsn,
                    row_factory=sync_dict_row,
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
                            release_id=release_a,
                            mode="keyword",
                            school_ids=("1001",),
                        )
                    )
                finally:
                    connection.close()

            result = await asyncio.to_thread(
                retrieve_old_report_policy
            )
            self.assertEqual(result.status, "FOUND")
            self.assertEqual(
                [item.document.doc_id for item in result.evidence],
                [doc_id],
            )
            self.assertEqual(
                snapshot_a["policy_as_of"],
                "2025-11-19",
            )
            self.assertEqual(
                prepared_a["policy_snapshot_sha256"],
                policy_snapshot_sha256(snapshot_a),
            )

    async def test_prepare_binds_a_separate_staging_policy_snapshot_source(self):
        base_release_id = await self._seed_base_llm_release(
            release_id="rel-policy-source-base",
        )
        source_release_id = await self.seed_release(
            status="STAGING",
            release_id="rel-policy-snapshot-source",
        )
        await self._seed_policy_binding(
            source_release_id,
            doc_suffix="separate-policy-source",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            golden_manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            golden_manifest["dataset_version"] = golden_dir.name
            golden_manifest["owner_status"] = "SIGNED_OFF"
            golden_manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    golden_manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
                policy_source_release_id=source_release_id,
                policy_as_of="2025-11-19",
            )

        self.assertRegex(
            prepared["policy_snapshot_sha256"],
            r"^[0-9a-f]{64}$",
        )
        conn = await self._connect()
        try:
            target_doc = await (
                await conn.execute(
                    """
                    SELECT doc_id
                    FROM release_policy_doc
                    WHERE release_id = %s
                    """,
                    (prepared["release_id"],),
                )
            ).fetchone()
            base_doc = await (
                await conn.execute(
                    """
                    SELECT doc_id
                    FROM release_policy_doc
                    WHERE release_id = %s
                    """,
                    (base_release_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        self.assertEqual(
            target_doc["doc_id"],
            "doc-separate-policy-source",
        )
        self.assertIsNone(base_doc)

    async def test_prepare_carries_published_rule_and_province_activation(self):
        base_release_id = await self._seed_base_llm_release(
            status="STAGING",
            release_id="rel-versioned-rule-base",
        )
        batch_id = uuid4()
        initial_scope = {
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
        }
        conn = await self._connect()
        try:
            data_revision_set_id = (
                await (
                    await conn.execute(
                        """
                        SELECT admission_data_province_revision_set_id(
                            '湖南', 2025
                        ) AS value
                        """
                    )
                ).fetchone()
            )["value"]
            await conn.execute(
                """
                INSERT INTO rule_extraction_batch (
                    batch_id, source_snapshot_sha256,
                    prompt_template_key, prompt_template_version,
                    response_schema_key, response_schema_version,
                    model_id, created_by
                ) VALUES (
                    %s, %s, 'test', 'v1', 'test', 'v1',
                    'test-model', 'Francis-test'
                )
                """,
                (batch_id, "a" * 64),
            )
            await conn.execute(
                """
                INSERT INTO rule_coverage (
                    release_id, rule_type, scope, status,
                    covered_data_sources, notes
                ) VALUES (
                    %s, 'OTHER_HARD', %s, 'FULL',
                    '["integration-rule-fixture"]'::jsonb,
                    'test coverage'
                )
                """,
                (base_release_id, Jsonb(initial_scope)),
            )
            await conn.execute(
                """
                INSERT INTO rule_coverage_attestation (
                    release_id, rule_type, scope, batch_id,
                    source_snapshot_sha256, reviewed_by, notes
                ) VALUES (
                    %s, 'OTHER_HARD', %s, %s, %s,
                    'Francis-test', 'test attestation'
                )
                """,
                (
                    base_release_id,
                    Jsonb(initial_scope),
                    batch_id,
                    "b" * 64,
                ),
            )
            await conn.execute(
                """
                INSERT INTO rule_version (
                    rule_id, version, rule_key, rule_type, scope,
                    required_profile_fields, expression,
                    outcome_when_true, reason_code, review_status,
                    valid_from, valid_to, release_id,
                    source_evidence, created_by, expression_version
                ) VALUES (
                    'rule-carry-test', 1, 'rule_carry_test',
                    'OTHER_HARD', %s, '[]'::jsonb, '{}'::jsonb,
                    'FAIL', 'RULE_CARRY_TEST', 'DRAFT',
                    NOW() - INTERVAL '1 day', NULL, %s, %s,
                    'Francis-test', 1
                )
                """,
                (
                    Jsonb(initial_scope),
                    base_release_id,
                    Jsonb([{
                        "evidence_id": "ev-rule-carry",
                        "release_id": base_release_id,
                    }]),
                ),
            )
            await conn.execute(
                """
                UPDATE rule_version
                SET review_status = 'REVIEWED',
                    reviewed_by = 'Francis-test',
                    reviewed_at = NOW()
                WHERE rule_id = 'rule-carry-test'
                  AND version = 1
                """
            )
            await conn.execute(
                """
                UPDATE rule_version
                SET review_status = 'PUBLISHED',
                    published_by = 'Francis-test',
                    published_at = NOW()
                WHERE rule_id = 'rule-carry-test'
                  AND version = 1
                """
            )
            manifest = {
                "version": "release-province-activation-v1",
                "release_id": base_release_id,
                "data_revision_set_id": data_revision_set_id,
                "province": "湖南",
                "application_year": 2025,
                "rule_set_ids": ["rs-carry-test"],
                "rule_version_keys": ["rule-carry-test@1"],
                "execution_snapshot_sha256s": [
                    "rs-carry-test=" + "c" * 64
                ],
            }
            await conn.execute(
                """
                INSERT INTO rule_province_activation (
                    release_id, province, application_year, status,
                    adapter_version, adapter_sha256,
                    plan_snapshot_sha256, manifest_sha256, manifest,
                    rule_set_ids, rule_version_keys,
                    execution_snapshot_sha256s, data_revision_set_id,
                    activated_by, activation_reason, activated_at
                ) VALUES (
                    %s, '湖南', 2025, 'ACTIVE',
                    'test-adapter-v1', %s, %s, %s, %s,
                    ARRAY['rs-carry-test'],
                    ARRAY['rule-carry-test@1'],
                    ARRAY[%s], %s, 'Francis-test',
                    'integration seed', NOW()
                )
                """,
                (
                    base_release_id,
                    "d" * 64,
                    "e" * 64,
                    "f" * 64,
                    Jsonb(manifest),
                    "rs-carry-test=" + "c" * 64,
                    data_revision_set_id,
                ),
            )
        finally:
            await conn.close()
        await self.seed_release(
            status="PUBLISHED",
            release_id=base_release_id,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            golden_dir = (
                root / "history-probability-hunan-2025-v0.1.1"
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "history-probability-hunan-2025-v0.1.1-draft",
                golden_dir,
            )
            manifest_path = golden_dir / "manifest.json"
            golden_manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            golden_manifest["dataset_version"] = golden_dir.name
            golden_manifest["owner_status"] = "SIGNED_OFF"
            golden_manifest["signed_off_at"] = (
                "2026-12-25T18:00:00+08:00"
            )
            manifest_path.write_text(
                json.dumps(
                    golden_manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            prepared = prepare_versioned_release(
                self.dsn,
                base_release_id=base_release_id,
                actor="Francis-test",
                algorithm_golden=golden_dir,
            )

        conn = await self._connect()
        try:
            copied_rule = await (
                await conn.execute(
                    """
                    SELECT version, review_status, source_evidence
                    FROM rule_version
                    WHERE release_id = %s
                      AND rule_id = 'rule-carry-test'
                    """,
                    (prepared["release_id"],),
                )
            ).fetchone()
            activation = await (
                await conn.execute(
                    """
                    SELECT manifest, rule_version_keys
                    FROM rule_province_activation
                    WHERE release_id = %s
                      AND province = '湖南'
                      AND application_year = 2025
                    """,
                    (prepared["release_id"],),
                )
            ).fetchone()
        finally:
            await conn.close()

        self.assertEqual(copied_rule["version"], 2)
        self.assertEqual(copied_rule["review_status"], "PUBLISHED")
        self.assertEqual(
            copied_rule["source_evidence"][0]["release_id"],
            prepared["release_id"],
        )
        self.assertEqual(
            activation["rule_version_keys"],
            ["rule-carry-test@2"],
        )
        self.assertEqual(
            activation["manifest"]["release_id"],
            prepared["release_id"],
        )


if __name__ == "__main__":
    import unittest
    unittest.main()
