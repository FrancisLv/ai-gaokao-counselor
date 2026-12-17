"""共享政策从审核快照进入正式报告的多章程端到端验收。"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from app.run_lifecycle import (
    ConfirmProfileAnswer,
    ResumeRunCommand,
    RunLifecycle,
    StructuredProfileInput,
    SubmitRunCommand,
)
from app.run_lifecycle.worker import RunLifecycleWorker
from test_run_lifecycle_algorithm_preview import FakeAlgoClient


ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from seed_shared_policy_asset import (  # noqa: E402
    build_policy_draft,
    load_asset,
    seed_policy,
)


TEST_DSN = os.getenv("SHARED_POLICY_TEST_DSN", "").strip()
ASSET = (
    ROOT
    / "data"
    / "policies"
    / "national-physical-exam-guidance-2003.json"
)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class SharedPolicyReportEndToEndTests(unittest.IsolatedAsyncioTestCase):
    dsn = TEST_DSN

    async def asyncSetUp(self) -> None:
        if not TEST_DSN:
            self.skipTest("SHARED_POLICY_TEST_DSN 未设置")
        self.conn = await psycopg.AsyncConnection.connect(
            TEST_DSN,
            row_factory=dict_row,
            autocommit=True,
        )
        self.addAsyncCleanup(self.conn.close)
        database = (
            await (
                await self.conn.execute(
                    "SELECT current_database() AS name"
                )
            ).fetchone()
        )["name"]
        if "test" not in database.lower():
            self.fail(f"拒绝清理非测试数据库: {database}")
        await self._install_full_schema()

    async def _install_full_schema(self) -> None:
        await self.conn.execute("DROP SCHEMA public CASCADE")
        await self.conn.execute("CREATE SCHEMA public")
        await self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await self.conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        migrations = sorted(
            (ROOT / "migrations").glob("*.sql"),
            key=lambda path: int(path.name.split("_", 1)[0]),
        )
        for migration in migrations:
            await self.conn.execute(
                migration.read_text(encoding="utf-8")
            )

    async def _seed_reported_policy_reference(
        self,
        *,
        release_id: str,
        university_code: str,
        university_name: str,
        doc_id: str,
        revision_id: UUID,
        batch_id: UUID,
        advisory_id: UUID,
        unit_id: str,
        clause_group_id: str,
        advisory_key: str,
        source_text: str,
        message: str,
        scope_basis: str,
    ) -> None:
        university = await (
            await self.conn.execute(
                """
                INSERT INTO university (
                    school_id, enrollment_code, name, province,
                    city
                ) VALUES (%s, %s, %s, '湖南', '长沙市')
                RETURNING id
                """,
                (
                    f"school-{university_code}",
                    university_code,
                    university_name,
                ),
            )
        ).fetchone()
        charter = await (
            await self.conn.execute(
                """
                INSERT INTO charter_identity (
                    charter_id, university_id, application_year, document_type
                ) VALUES (%s, %s, 2025, 'charter')
                RETURNING charter_id
                """,
                (uuid4(), university["id"]),
            )
        ).fetchone()
        await self.conn.execute(
            """
            INSERT INTO charter_revision (
                revision_id, charter_id, revision_number, university_id,
                school_id, application_year, document_type, title,
                provinces, categories, batches, acquired_at, acquired_method,
                effective_from, file_uri, file_sha256, file_size, media_type,
                provenance_status, status, created_by
            ) VALUES (
                %s, %s, 1, %s, %s, 2025, 'charter', %s,
                ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'],
                NOW(), 'integration-test', DATE '2025-01-01',
                %s, %s, 1, 'text/plain', 'SOURCE_DECLARED',
                'PUBLISHED', 'integration-test'
            )
            """,
            (
                revision_id,
                charter["charter_id"],
                university["id"],
                university_code,
                f"{university_name}2025年本科招生章程",
                f"fixture://{revision_id}",
                _sha(source_text),
            ),
        )
        await self.conn.execute(
            """
            INSERT INTO rule_extraction_batch (
                batch_id, source_snapshot_sha256, status,
                prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version,
                model_id, created_by, extraction_contract_version
            ) VALUES (
                %s, %s, 'IMPORTED',
                'shared-policy-e2e', 'v1',
                'shared-policy-e2e', 'v1',
                'test-model', 'integration-test',
                'SOURCE_UNIT_COVERAGE_V1'
            )
            """,
            (batch_id, _sha(f"snapshot:{batch_id}")),
        )
        await self.conn.execute(
            """
            INSERT INTO rule_source_unit (
                batch_id, doc_id, revision_id, unit_id, clause_group_id,
                ordinal, source_section, start_offset, end_offset,
                text_content, text_sha256, unit_type, unit_role,
                hard_cue, hard_cue_kinds, unitization_version,
                hard_cue_inventory_version
            ) VALUES (
                %s, %s, %s, %s, %s, 0, '体检提醒',
                0, %s, %s, %s, 'ARTICLE', 'BODY', TRUE,
                ARRAY['ADVISORY'], 'source-unit-v1', 'hard-cue-v1'
            )
            """,
            (
                batch_id,
                doc_id,
                revision_id,
                unit_id,
                clause_group_id,
                len(source_text),
                source_text,
                _sha(source_text),
            ),
        )
        await self.conn.execute(
            """
            INSERT INTO eligibility_advisory (
                advisory_id, batch_id, doc_id, revision_id, source_unit_id,
                advisory_key, kind, condition_text, message, severity,
                scope_basis, major_names, review_status, reviewed_by,
                reviewed_at, review_note, content_sha256
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, 'HEALTH', '患有《指导意见》第一条列出的疾病',
                %s, 'CAUTION', %s, ARRAY[]::TEXT[],
                'APPROVED', 'integration-reviewer', NOW(),
                '集成测试已核对学校提醒', %s
            )
            """,
            (
                advisory_id,
                batch_id,
                doc_id,
                revision_id,
                unit_id,
                advisory_key,
                message,
                scope_basis,
                _sha(message),
            ),
        )
        await self.conn.execute(
            """
            INSERT INTO eligibility_advisory_evidence (
                batch_id, advisory_id, ordinal, source_unit_id,
                quote, start_offset, end_offset, quote_sha256,
                source_unit_sha256, evidence_role
            ) VALUES (
                %s, %s, 0, %s, %s, 0, %s, %s, %s, 'CONDITION'
            )
            """,
            (
                batch_id,
                advisory_id,
                unit_id,
                source_text,
                len(source_text),
                _sha(source_text),
                _sha(source_text),
            ),
        )
        rule_set_id = uuid4()
        await self.conn.execute(
            "SET LOCAL session_replication_role = replica"
        )
        try:
            await self.conn.execute(
                """
                INSERT INTO charter_rule_set (
                    rule_set_id, batch_id, doc_id, revision, status,
                    selected_provinces, rule_count, rules_sha256,
                    source_snapshot_sha256, approved_by, approved_at,
                    error_message, created_at, updated_at, advisory_count
                ) VALUES (
                    %s, %s, %s, 1, 'PUBLISHED', ARRAY['湖南'], 1,
                    %s, %s, 'integration-reviewer', NOW(), '',
                    NOW(), NOW(), 1
                )
                """,
                (
                    rule_set_id,
                    batch_id,
                    doc_id,
                    _sha(f"rules:{batch_id}"),
                    _sha(f"snapshot:{batch_id}"),
                ),
            )
            await self.conn.execute(
                """
                INSERT INTO charter_rule_set_advisory (
                    rule_set_id, advisory_id, batch_id
                ) VALUES (%s, %s, %s)
                """,
                (rule_set_id, advisory_id, batch_id),
            )
            await self.conn.execute(
                """
                INSERT INTO release_charter_rule_set (
                    release_id, rule_set_id
                ) VALUES (%s, %s::uuid)
                """,
                (release_id, rule_set_id),
            )
        finally:
            await self.conn.execute(
                "SET LOCAL session_replication_role = origin"
            )

    async def _seed_release(self) -> str:
        release_id = "rel_shared_policy_e2e"
        await self.conn.execute(
            """
            INSERT INTO release (
                release_id, status, manifest, manifest_sha256, published_at
            ) VALUES (%s, 'PUBLISHED', '{}'::jsonb, %s, NOW())
            """,
            (release_id, _sha("shared-policy-e2e")),
        )
        await self.conn.execute(
            """
            INSERT INTO release_scope (
                release_id, province, application_year, category, batch
            ) VALUES (%s, '湖南', 2025, '物理类', '本科批')
            """,
            (release_id,),
        )
        await self.conn.execute(
            "SELECT ensure_region_preset_catalog(%s)",
            (release_id,),
        )
        for category in ("物理类", "历史类"):
            await self.conn.execute(
                """
                SELECT ensure_admission_data_revision(
                    '湖南', 2025, %s, '本科批',
                    'SHARED_POLICY_TEST'
                )
                """,
                (category,),
            )
        return release_id

    async def _confirm_and_complete(
        self,
        lifecycle: RunLifecycle,
        *,
        idempotency_key: str,
    ):
        submitted = await lifecycle.SubmitRun(
            SubmitRunCommand(
                principal_id="shared-policy-principal",
                session_id=None,
                task_kind="GENERATE_PLAN",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                    score=600,
                    subjects=("物理", "化学", "生物"),
                ),
                idempotency_key=idempotency_key,
            )
        )
        waiting = await self._wait_for_interrupt(
            lifecycle,
            submitted.run_id,
        )
        await lifecycle.ResumeRun(
            ResumeRunCommand(
                principal_id="shared-policy-principal",
                run_id=submitted.run_id,
                interrupt_id=waiting.current_interrupt.interrupt_id,
                expected_state_version=waiting.state_version,
                profile_version=UUID(
                    waiting.current_interrupt.payload["profile_version"]
                ),
                answer=ConfirmProfileAnswer(),
                idempotency_key=f"{idempotency_key}-confirm",
            )
        )
        return await self._wait_for_terminal(lifecycle, submitted.run_id)

    async def _wait_for_interrupt(
        self,
        lifecycle: RunLifecycle,
        run_id: str,
    ):
        for _ in range(400):
            view = await lifecycle.GetRun(
                principal_id="shared-policy-principal",
                run_id=run_id,
            )
            if (
                view.state == "WAITING_HITL"
                and view.current_interrupt is not None
            ):
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not expose a profile interrupt")

    async def _wait_for_terminal(
        self,
        lifecycle: RunLifecycle,
        run_id: str,
    ):
        for _ in range(400):
            view = await lifecycle.GetRun(
                principal_id="shared-policy-principal",
                run_id=run_id,
            )
            if view.state in {
                "EXPIRED",
                "SUCCEEDED",
                "FAILED",
                "CANCELLED",
            }:
                return view
            await asyncio.sleep(0.01)
        self.fail("run did not reach a terminal state")

    async def test_two_charters_reuse_policy_revision_and_reports_stay_isolated(
        self,
    ) -> None:
        release_id = await self._seed_release()
        raw = copy.deepcopy(load_asset(ASSET))
        draft = build_policy_draft(raw)
        first_policy = seed_policy(
            TEST_DSN,
            draft,
            activate=True,
            reviewed_by="shared-policy-reviewer",
        )
        second_policy = seed_policy(
            TEST_DSN,
            draft,
            activate=True,
            reviewed_by="shared-policy-reviewer",
        )
        self.assertEqual(first_policy, second_policy)
        clause_one = next(
            clause
            for clause in draft.clauses
            if clause.clause_path == "article-1"
        )
        clause_three_five = next(
            clause
            for clause in draft.clauses
            if clause.clause_path == "article-3/item-5"
        )

        hunan_agri_revision = uuid4()
        hunan_agri_batch = uuid4()
        hunan_agri_advisory = uuid4()
        hunan_agri_text = (
            "第十六条 考生患有《指导意见》第一条中列出的六大类疾病，"
            "所有专业请谨慎填报。"
        )
        await self._seed_reported_policy_reference(
            release_id=release_id,
            university_code="U001",
            university_name="湖南农业大学",
            doc_id=f"charter:{hunan_agri_revision}",
            revision_id=hunan_agri_revision,
            batch_id=hunan_agri_batch,
            advisory_id=hunan_agri_advisory,
            unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
            clause_group_id="rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
            advisory_key="advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
            source_text=hunan_agri_text,
            message="患有六大类疾病的考生请谨慎填报。",
            scope_basis="ALL_MAJORS_EXPLICIT",
        )

        second_revision = uuid4()
        second_batch = uuid4()
        second_advisory = uuid4()
        second_text = (
            "第三十条 按教学〔2003〕3号第三条第5项执行，"
            "相关专业请谨慎填报。"
        )
        await self._seed_reported_policy_reference(
            release_id=release_id,
            university_code="U002",
            university_name="第二验收大学",
            doc_id=f"charter:{second_revision}",
            revision_id=second_revision,
            batch_id=second_batch,
            advisory_id=second_advisory,
            unit_id="rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
            clause_group_id="rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
            advisory_key="advisory_bbbbbbbbbbbbbbbbbbbbbbbb",
            source_text=second_text,
            message="学校要求按体检指导意见相关条款审慎填报。",
            scope_basis="POLICY_SCOPED",
        )

        for advisory_id, clause in (
            (hunan_agri_advisory, clause_one),
            (second_advisory, clause_three_five),
        ):
            await self.conn.execute(
                """
                INSERT INTO eligibility_advisory_policy_reference (
                    policy_reference_id, advisory_id, policy_identity_id,
                    policy_revision_id, policy_clause_id, match_method,
                    review_status, reviewed_by, reviewed_at,
                    revision_sha256, clause_sha256
                ) VALUES (
                    %s, %s, %s, %s, %s, 'DETERMINISTIC_ALIAS',
                    'APPROVED', 'integration-reviewer', NOW(), %s, %s
                )
                """,
                (
                    uuid4(),
                    advisory_id,
                    draft.policy_key,
                    draft.revision_id,
                    clause.clause_id,
                    draft.revision_sha256,
                    clause.content_sha256,
                ),
            )
        with self.assertRaises(psycopg.errors.CheckViolation):
            await self.conn.execute(
                """
                UPDATE eligibility_advisory_policy_reference
                SET clause_sha256 = %s
                WHERE advisory_id = %s
                """,
                (_sha("tampered-policy-reference"), hunan_agri_advisory),
            )

        fake = FakeAlgoClient()
        lifecycle = RunLifecycle(
            TEST_DSN,
            auto_profile=True,
            worker_owner="shared-policy-e2e-worker",
            algo_client=fake,
        )
        self.addAsyncCleanup(lifecycle.close)
        worker = RunLifecycleWorker(lifecycle, poll_interval=0.01)
        await worker.start()
        self.addAsyncCleanup(worker.stop)

        first = await self._confirm_and_complete(
            lifecycle,
            idempotency_key="shared-policy-first",
        )
        self.assertEqual(first.state, "SUCCEEDED")
        first_report = first.formal_result.report
        first_advisories = next(
            section
            for section in first_report["sections"]
            if section["section_key"] == "advisories"
        )["advisories"]
        self.assertEqual(len(first_advisories), 1)
        self.assertEqual(
            first_advisories[0]["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )
        self.assertEqual(
            first_advisories[0]["policy_references"][0]["clause_path"],
            "article-1",
        )
        self.assertIn(
            "严重心脏病",
            first_advisories[0]["policy_references"][0]["clause_text"],
        )
        first_package = await (
            await self.conn.execute(
                """
                SELECT package_json
                FROM run_evidence_package
                WHERE result_version = %s
                """,
                (first.formal_result.result_version,),
            )
        ).fetchone()
        self.assertEqual(
            first_package["package_json"]["policy_references"][0][
                "clause_path"
            ],
            "article-1",
        )

        fake.candidate.candidate.university_code = "U002"
        fake.candidate.candidate.university_name = "第二验收大学"
        second = await self._confirm_and_complete(
            lifecycle,
            idempotency_key="shared-policy-second",
        )
        self.assertEqual(second.state, "SUCCEEDED")
        second_report = second.formal_result.report
        second_advisories = next(
            section
            for section in second_report["sections"]
            if section["section_key"] == "advisories"
        )["advisories"]
        self.assertEqual(len(second_advisories), 1)
        self.assertEqual(
            second_advisories[0]["scope_basis"],
            "POLICY_SCOPED",
        )
        second_reference = second_advisories[0]["policy_references"][0]
        first_reference = first_advisories[0]["policy_references"][0]
        self.assertEqual(
            second_reference["clause_path"],
            "article-3/item-5",
        )
        self.assertEqual(
            first_reference["revision_id"],
            second_reference["revision_id"],
        )
        self.assertNotEqual(
            first_reference["clause_id"],
            second_reference["clause_id"],
        )
        self.assertIn("镜片度数大于800度", second_reference["clause_text"])

        first_candidate = next(
            section
            for section in first_report["sections"]
            if section["section_key"] == "candidate:U001|01"
        )
        second_candidate = next(
            section
            for section in second_report["sections"]
            if section["section_key"] == "candidate:U002|01"
        )
        for field in (
            "probability",
            "final_rank",
            "strategy_tier",
            "utility_score",
            "plan_count",
        ):
            self.assertEqual(first_candidate[field], second_candidate[field])
        self.assertEqual(
            first_candidate["majors"][0]["selectable"],
            second_candidate["majors"][0]["selectable"],
        )

        original_report = json.dumps(first_report, sort_keys=True)
        changed = copy.deepcopy(raw)
        changed["policy_key"] = draft.policy_key
        changed["revision_label"] = "moe-2026-12-13"
        changed["document"]["sections"][0]["items"][0]["text"] += "（更新）"
        changed_draft = build_policy_draft(changed)
        changed_policy = seed_policy(
            TEST_DSN,
            changed_draft,
            activate=True,
            reviewed_by="shared-policy-reviewer",
        )
        self.assertNotEqual(
            changed_policy["policy_revision_id"],
            first_policy["policy_revision_id"],
        )
        reread = await lifecycle.GetRun(
            principal_id="shared-policy-principal",
            run_id=first.run_id,
        )
        self.assertEqual(
            json.dumps(reread.formal_result.report, sort_keys=True),
            original_report,
        )


if __name__ == "__main__":
    unittest.main()
