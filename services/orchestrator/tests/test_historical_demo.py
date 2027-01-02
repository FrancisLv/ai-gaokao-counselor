"""历史 release 锁定与配置门禁的离线测试；夹具不代表真实覆盖。"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.run_lifecycle.historical_demo import (
    parse_historical_demo,
    select_historical_release,
    select_parent_demo_release,
)
from app.run_lifecycle.models import RunLifecycleError
from app.run_lifecycle.policy import PostgresPolicyRetriever
from app.run_lifecycle.service import RunLifecycle
from run_lifecycle_support import RunLifecyclePostgresTest


class HistoricalPostgresTests(RunLifecyclePostgresTest):
    """仅在隔离 test 库构造合成候选，不创建规则审核或 FULL 证明。"""

    async def seed_demo(self, *, manifest=None, status="PUBLISHED", group="（101）"):
        from uuid import uuid4
        from psycopg.types.json import Jsonb

        release_id = f"rel-demo-test-{uuid4().hex}"
        conn = await self._connect()
        try:
            school = await (await conn.execute(
                """INSERT INTO university (name, province)
                   VALUES ('测试院校', '湖南') RETURNING id""",
            )).fetchone()
            value = demo_manifest() if manifest is None else manifest
            if value.get("historical_demo", {}).get("schools"):
                value["historical_demo"]["schools"][0]["university_id"] = school["id"]
            await conn.execute(
                """INSERT INTO release (release_id, status, manifest, manifest_sha256, published_at)
                   VALUES (%s, %s, %s, 'synthetic-test-only', NOW() - INTERVAL '1 day')""",
                (release_id, status, Jsonb(value)),
            )
            await conn.execute(
                """INSERT INTO release_scope (release_id, province, application_year, category, batch)
                   VALUES (%s, '湖南', 2025, '物理类', '本科批')""", (release_id,),
            )
            await conn.execute(
                """INSERT INTO enrollment_plan (
                       university_id, university_name, province, year,
                       category, batch, major_group, major_name, plan_count)
                   VALUES (%s, '测试院校', '湖南', 2025, '物理类', '本科批', %s, '物理学', 5)""",
                (school["id"], group),
            )
            await conn.execute(
                """
                SELECT ensure_admission_data_revision(
                    '湖南', 2025, '物理类', '本科批',
                    'HISTORICAL_DEMO_TEST'
                )
                """
            )
        finally:
            await conn.close()
        return release_id

    def command(self):
        from uuid import uuid4
        from app.run_lifecycle import StructuredProfileInput, SubmitRunCommand

        return SubmitRunCommand(
            principal_id="demo-test-owner", session_id=None, task_kind="GENERATE_PLAN",
            idempotency_key=str(uuid4()), input=StructuredProfileInput(
                province="湖南", application_year=2025, category="物理类",
                batch="本科批",
                score=580, subjects=("物理", "化学", "生物"),
            ),
        )

    async def test_frozen_release_and_confirmation_scope_survive_newer_publish(self):
        frozen = await self.seed_demo()
        latest = await self.seed_release(release_id="newer-normal-release")
        locked = RunLifecycle(self.dsn, historical_demo_release_id=frozen)
        self.addAsyncCleanup(locked.close)
        receipt = await locked.SubmitRun(self.command())
        await locked.run_due_work_once()
        view = await locked.GetRun(principal_id="demo-test-owner", run_id=receipt.run_id)
        self.assertEqual(view.release_id, frozen)
        self.assertEqual(view.current_interrupt.kind, "PROFILE_CONFIRM")
        demo = view.current_interrupt.payload["historical_demo"]
        self.assertEqual(demo["release_id"], frozen)
        self.assertEqual(demo["schools"][0]["major_groups"], ["（101）"])
        self.assertEqual(demo["history_years"], [2022, 2023, 2024])
        normal = RunLifecycle(self.dsn)
        self.addAsyncCleanup(normal.close)
        normal_receipt = await normal.SubmitRun(self.command())
        normal_view = await normal.GetRun(principal_id="demo-test-owner", run_id=normal_receipt.run_id)
        self.assertEqual(normal_view.release_id, latest)

    async def test_unavailable_release_rejects_without_persisting_run(self):
        await self.seed_release()
        staging = await self.seed_demo(status="STAGING")
        revoked = await self.seed_demo()
        await self.revoke_release(revoked)
        for release_id in (staging, revoked, "missing-demo"):
            lifecycle = RunLifecycle(self.dsn, historical_demo_release_id=release_id)
            self.addAsyncCleanup(lifecycle.close)
            with self.assertRaisesRegex(RunLifecycleError, "RELEASE_UNAVAILABLE"):
                await lifecycle.SubmitRun(self.command())
        conn = await self._connect()
        try:
            row = await (await conn.execute("SELECT COUNT(*) AS n FROM run")).fetchone()
            self.assertEqual(row["n"], 0)
        finally:
            await conn.close()

    async def test_manifest_and_physical_candidate_mismatches_fail_closed(self):
        await self.seed_release()
        invalid = await self.seed_demo(manifest={"kind": "HISTORICAL_DEMO"})
        outside = await self.seed_demo(group="范围外组")
        for release_id, reason in (
            (invalid, "HISTORICAL_DEMO_MANIFEST_INVALID"),
            (outside, "HISTORICAL_DEMO_SCOPE_MISMATCH"),
        ):
            lifecycle = RunLifecycle(self.dsn, historical_demo_release_id=release_id)
            self.addAsyncCleanup(lifecycle.close)
            with self.assertRaisesRegex(RunLifecycleError, reason):
                await lifecycle.SubmitRun(self.command())


def demo_manifest():
    return {
        "kind": "HISTORICAL_DEMO",
        "historical_demo": {
            "schema_version": 1,
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
            "history_years": [2022, 2023, 2024],
            "rank_population_scope": "FULL_PROVINCE",
            "retrieval_as_of": "2025-06-30",
            "source_release_ids": ["rel-test-source"],
            "schools": [
                {"university_id": 1, "name": "测试院校", "major_groups": ["（101）"]},
            ],
        },
    }


def selection_connection(*, status="PUBLISHED", revoked_at=None, plans=None, scopes=None):
    if plans is None:
        plans = [{
            "university_id": 1, "university_name": "测试院校", "major_group": "（101）",
            "province": "湖南", "category": "物理类", "batch": "本科批",
        }]
    if scopes is None:
        scopes = [{"province": "湖南", "application_year": 2025,
                   "category": "物理类", "batch": "本科批"}]
    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=[
        SimpleNamespace(fetchone=AsyncMock(return_value={
            "status": status, "revoked_at": revoked_at, "manifest": demo_manifest(),
        })),
        SimpleNamespace(fetchall=AsyncMock(return_value=scopes)),
        SimpleNamespace(fetchall=AsyncMock(return_value=plans)),
    ])
    return conn


class HistoricalManifestTests(unittest.TestCase):
    def test_legacy_manifest_has_no_demo(self):
        self.assertIsNone(parse_historical_demo("legacy", {"components": {}}))

    def test_scope_is_explicit_and_payload_is_detached(self):
        manifest = demo_manifest()
        demo = parse_historical_demo("demo", manifest)
        self.assertEqual(demo.retrieval_as_of, date(2025, 6, 30))
        payload = demo.payload()
        self.assertEqual(payload["history_years"], [2022, 2023, 2024])
        self.assertIn("限定院校范围", payload["notice"])
        self.assertIn("不得用于当前年度", payload["notice"])
        payload["schools"].clear()
        self.assertEqual(len(demo.payload()["schools"]), 1)
        self.assertEqual(manifest, demo_manifest())

    def test_invalid_or_incomplete_manifests_fail_closed(self):
        for key, value in (
            ("application_year", 2026), ("schema_version", True),
            ("history_years", [2023, 2024, 2025]), ("category", "历史类"),
            ("province", "湖北"), ("batch", "专科批"),
            ("rank_population_scope", "SCHOOL_SUBSET"),
            ("retrieval_as_of", "2026-01-01"), ("retrieval_as_of", "not-a-date"),
            ("schools", []), ("schools", [None]), ("source_release_ids", []),
            ("source_release_ids", ["demo"]), ("source_release_ids", [1]),
        ):
            with self.subTest(key=key, value=value):
                manifest = demo_manifest()
                manifest["historical_demo"][key] = value
                with self.assertRaisesRegex(RunLifecycleError, "HISTORICAL_DEMO_MANIFEST_INVALID"):
                    parse_historical_demo("demo", manifest)
        with self.assertRaises(RunLifecycleError):
            parse_historical_demo("demo", {"historical_demo": {}})
        with self.assertRaises(RunLifecycleError):
            parse_historical_demo("demo", {"kind": "HISTORICAL_DEMO"})

    def test_duplicate_schools_and_groups_are_rejected(self):
        manifest = demo_manifest()
        manifest["historical_demo"]["schools"] *= 2
        with self.assertRaises(RunLifecycleError):
            parse_historical_demo("demo", manifest)
        manifest = demo_manifest()
        manifest["historical_demo"]["schools"][0]["major_groups"] *= 2
        with self.assertRaises(RunLifecycleError):
            parse_historical_demo("demo", manifest)


class HistoricalWireTests(unittest.TestCase):
    def test_interrupt_snapshot_and_sse_have_identical_scope(self):
        from api.orchestrator.v1 import orchestrator_pb2 as pb
        from google.protobuf.json_format import MessageToDict
        from app.run_lifecycle.wire import populate_interrupt, populate_interrupt_from_event

        payload = {"historical_demo": parse_historical_demo("demo", demo_manifest()).payload()}
        args = dict(interrupt_id="interrupt", kind="PROFILE_CONFIRM", state="OPEN",
                    question_key="confirm", payload_version=1, payload=payload)
        snapshot, event = pb.InterruptView(), pb.InterruptView()
        populate_interrupt(snapshot, **args)
        populate_interrupt_from_event(event, args)
        self.assertEqual(snapshot, event)
        json = MessageToDict(snapshot)["historicalDemo"]
        self.assertEqual(json["schools"][0]["universityId"], "1")
        self.assertEqual(json["releaseId"], "demo")
        self.assertEqual(json["retrievalAsOf"], "2025-06-30")

    def test_formal_report_accepts_typed_historical_scope(self):
        from api.orchestrator.v1 import orchestrator_pb2 as pb
        from google.protobuf.json_format import ParseDict

        report = ParseDict({"historical_demo": parse_historical_demo(
            "demo", demo_manifest()).payload()}, pb.FormalReport())
        self.assertEqual(report.historical_demo.release_id, "demo")
        self.assertIn("限定院校范围", report.historical_demo.notice)


class HistoricalSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_configured_release_not_latest(self):
        conn = selection_connection()
        lifecycle = RunLifecycle("unused", historical_demo_release_id="frozen")
        self.assertEqual(await lifecycle._select_active_release(conn), "frozen")
        self.assertEqual(conn.execute.call_args_list[0].args[1], ("frozen",))
        self.assertTrue(all("ORDER BY published_at" not in c.args[0]
                            for c in conn.execute.call_args_list))

    async def test_missing_revoked_or_staging_never_falls_back(self):
        for status, revoked in (("STAGING", None), ("REVOKED", None),
                                ("PUBLISHED", "revoked")):
            with self.subTest(status=status, revoked=revoked):
                conn = selection_connection(status=status, revoked_at=revoked)
                with self.assertRaisesRegex(RunLifecycleError, "RELEASE_UNAVAILABLE"):
                    await select_historical_release(conn, "frozen")
                self.assertEqual(conn.execute.call_count, 1)
        conn = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(
            fetchone=AsyncMock(return_value=None))))
        with self.assertRaisesRegex(RunLifecycleError, "RELEASE_UNAVAILABLE"):
            await select_historical_release(conn, "missing")

    async def test_no_config_keeps_legacy_selection(self):
        conn = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(
            fetchone=AsyncMock(return_value={"release_id": "latest"}))))
        lifecycle = RunLifecycle("unused")
        self.assertEqual(await lifecycle._select_active_release(conn), "latest")
        self.assertIn("ORDER BY published_at DESC", conn.execute.call_args.args[0])

    async def test_empty_or_extra_scope_and_candidates_fail_closed(self):
        for kwargs in (
            {"scopes": []}, {"plans": []},
            {"scopes": [{"province": "湖南", "application_year": 2025,
                         "category": "历史类", "batch": "本科批"}]},
            {"plans": [{"university_id": 2, "university_name": "范围外院校",
                        "major_group": "（101）", "province": "湖南",
                        "category": "物理类", "batch": "本科批"}]},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(RunLifecycleError, "HISTORICAL_DEMO_SCOPE_MISMATCH"):
                    await select_historical_release(selection_connection(**kwargs), "frozen")

    async def test_parent_binding_uses_server_release_and_identity(self):
        conn = MagicMock(execute=AsyncMock(return_value=SimpleNamespace(
            fetchone=AsyncMock(return_value={"release_id": "parent", "manifest": demo_manifest()}))))
        with patch("app.run_lifecycle.historical_demo.select_historical_release",
                   new=AsyncMock(return_value="parent")) as select:
            actual = await select_parent_demo_release(
                conn, principal_id="owner", session_id="session", parent_result_version="result")
        self.assertEqual(actual, "parent")
        select.assert_awaited_once_with(conn, "parent")
        self.assertEqual(conn.execute.call_args.args[1], ("result", "owner", "session"))


class HistoricalRetrievalTests(unittest.TestCase):
    def test_manifest_time_wins_over_process_config(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"manifest": demo_manifest()}
        query = SimpleNamespace(release_id="demo", mode="keyword")
        with patch("app.run_lifecycle.policy.psycopg.connect", return_value=conn) as connect, patch(
            "app.run_lifecycle.policy.RetrievePolicy"
        ) as retrieve:
            PostgresPolicyRetriever("unused", as_of=date(2026, 1, 1))._retrieve_sync(query)
        self.assertEqual(retrieve.call_args.kwargs["today"](), date(2025, 6, 30))
        self.assertNotIn("autocommit", connect.call_args.kwargs)
        conn.execute.assert_any_call(
            "SET TRANSACTION ISOLATION LEVEL "
            "REPEATABLE READ, READ ONLY"
        )
        retrieve.return_value.retrieve_in_read_only_transaction.assert_called_once_with(
            query
        )
        conn.close.assert_called_once()

    def test_ordinary_release_keeps_configured_time(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"manifest": {}}
        with patch("app.run_lifecycle.policy.psycopg.connect", return_value=conn), patch(
            "app.run_lifecycle.policy.RetrievePolicy"
        ) as retrieve:
            PostgresPolicyRetriever("unused", as_of=date(2025, 7, 1))._retrieve_sync(
                SimpleNamespace(release_id="legacy", mode="keyword"))
        self.assertEqual(retrieve.call_args.kwargs["today"](), date(2025, 7, 1))

    def test_bad_manifest_does_not_query_evidence(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {
            "manifest": {"kind": "HISTORICAL_DEMO"}}
        from rag.policy_retrieval import PolicyRetrievalError
        with patch("app.run_lifecycle.policy.psycopg.connect", return_value=conn), patch(
            "app.run_lifecycle.policy.RetrievePolicy"
        ) as retrieve:
            with self.assertRaises(PolicyRetrievalError):
                PostgresPolicyRetriever("unused")._retrieve_sync(
                    SimpleNamespace(release_id="bad", mode="keyword"))
        retrieve.assert_not_called()
        conn.close.assert_called_once()

    def test_evaluation_retriever_passes_staging_and_strict_vector_contract(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"manifest": {}}
        query = SimpleNamespace(release_id="rel-eval", mode="hybrid")
        retriever = PostgresPolicyRetriever(
            "unused",
            evaluation_release_id="rel-eval",
        )
        retriever._embedder = SimpleNamespace(
            model_name="BAAI/bge-large-zh-v1.5",
            dim=1024,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ), patch("app.run_lifecycle.policy.RetrievePolicy") as retrieve:
            retriever._retrieve_sync(query)

        self.assertEqual(
            retrieve.call_args.kwargs["evaluation_release_id"],
            "rel-eval",
        )
        self.assertTrue(
            retrieve.call_args.kwargs["fail_on_vector_unavailable"]
        )
        retrieve.return_value.retrieve_in_read_only_transaction.assert_called_once_with(
            query
        )

    def test_strict_retriever_rejects_missing_embedding_before_database(self):
        from rag.policy_retrieval import PolicyRetrievalError

        retriever = PostgresPolicyRetriever(
            "unused",
            strict_embedding=True,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect"
        ) as connect:
            with self.assertRaises(PolicyRetrievalError) as raised:
                retriever._retrieve_sync(
                    SimpleNamespace(
                        release_id="rel-eval",
                        mode="hybrid",
                    )
                )

        self.assertEqual(
            raised.exception.reason,
            "VECTOR_UNAVAILABLE",
        )
        connect.assert_not_called()

    def test_evaluation_preflight_loads_snapshot_bound_embedding(self):
        from test_policy_snapshot import sample_policy_snapshot

        snapshot = sample_policy_snapshot()
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {
            "status": "STAGING",
            "revoked_at": None,
            "manifest": {},
        }
        embedder = SimpleNamespace(
            model_name=snapshot["embedding_model"],
            dim=snapshot["embedding_dim"],
        )
        retriever = PostgresPolicyRetriever(
            "unused",
            evaluation_release_id="rel-eval",
            strict_embedding=True,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ), patch(
            "app.run_lifecycle.policy.verify_release_policy_snapshot",
            return_value=snapshot,
        ), patch(
            "rag.embedder.Embedder",
            return_value=embedder,
        ) as embedder_cls:
            actual = retriever.preflight_evaluation("rel-eval")

        self.assertEqual(actual, snapshot)
        embedder_cls.assert_called_once_with(
            model_name=snapshot["embedding_model"]
        )
        self.assertEqual(
            retriever._embedding_model,
            snapshot["embedding_model"],
        )
        self.assertIs(retriever._embedder, embedder)

    def test_evaluation_preflight_accepts_only_current_active_release_when_requested(self):
        from rag.policy_retrieval import PolicyRetrievalError
        from test_policy_snapshot import sample_policy_snapshot

        snapshot = sample_policy_snapshot()
        embedder = SimpleNamespace(
            model_name=snapshot["embedding_model"],
            dim=snapshot["embedding_dim"],
        )
        conn = MagicMock()
        def execute(sql, _params=()):
            if "runtime_release_operation" in sql:
                row = {"release_id": "rel-eval"}
            elif "FROM release" in sql:
                row = {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "manifest": {},
                }
            else:
                row = None
            return MagicMock(
                fetchone=MagicMock(return_value=row)
            )

        conn.execute.side_effect = execute
        retriever = PostgresPolicyRetriever(
            "unused",
            evaluation_release_id="rel-eval",
            evaluation_target="active",
            strict_embedding=True,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ), patch(
            "app.run_lifecycle.policy.verify_release_policy_snapshot",
            return_value=snapshot,
        ), patch(
            "rag.embedder.Embedder",
            return_value=embedder,
        ):
            actual = retriever.preflight_evaluation("rel-eval")

        self.assertEqual(actual, snapshot)

        def execute_other_active(sql, _params=()):
            if "runtime_release_operation" in sql:
                row = {"release_id": "rel-other-active"}
            elif "FROM release" in sql:
                row = {
                    "status": "PUBLISHED",
                    "revoked_at": None,
                    "manifest": {},
                }
            else:
                row = None
            return MagicMock(
                fetchone=MagicMock(return_value=row)
            )

        conn.execute.side_effect = execute_other_active
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ):
            with self.assertRaises(PolicyRetrievalError) as raised:
                retriever.preflight_evaluation("rel-eval")

        self.assertEqual(
            raised.exception.reason,
            "RELEASE_UNAVAILABLE",
        )

    def test_staging_evaluation_preflight_rejects_published_release(self):
        from rag.policy_retrieval import PolicyRetrievalError

        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {
            "status": "PUBLISHED",
            "revoked_at": None,
            "manifest": {},
        }
        retriever = PostgresPolicyRetriever(
            "unused",
            evaluation_release_id="rel-eval",
            strict_embedding=True,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ):
            with self.assertRaises(PolicyRetrievalError) as raised:
                retriever.preflight_evaluation("rel-eval")

        self.assertEqual(
            raised.exception.reason,
            "RELEASE_UNAVAILABLE",
        )

    def test_evaluation_preflight_fails_closed_without_snapshot_or_embedding(self):
        from rag.policy_retrieval import PolicyRetrievalError
        from test_policy_snapshot import sample_policy_snapshot

        snapshot = sample_policy_snapshot()
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {
            "status": "STAGING",
            "revoked_at": None,
            "manifest": {},
        }
        retriever = PostgresPolicyRetriever(
            "unused",
            evaluation_release_id="rel-eval",
            strict_embedding=True,
        )
        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ), patch(
            "app.run_lifecycle.policy.verify_release_policy_snapshot",
            return_value=None,
        ):
            with self.assertRaises(PolicyRetrievalError) as missing:
                retriever.preflight_evaluation("rel-eval")
        self.assertEqual(
            missing.exception.reason,
            "RETRIEVAL_CONFIG_MISMATCH",
        )

        with patch(
            "app.run_lifecycle.policy.psycopg.connect",
            return_value=conn,
        ), patch(
            "app.run_lifecycle.policy.verify_release_policy_snapshot",
            return_value=snapshot,
        ), patch(
            "rag.embedder.Embedder",
            side_effect=RuntimeError("embedding unavailable"),
        ):
            with self.assertRaises(PolicyRetrievalError) as unavailable:
                retriever.preflight_evaluation("rel-eval")
        self.assertEqual(
            unavailable.exception.reason,
            "VECTOR_UNAVAILABLE",
        )
