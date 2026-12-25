"""RunLifecycle PostgreSQL 集成测试夹具。

仅在显式提供可写测试库时运行；库名必须包含 ``test``，避免误清业务数据库。
测试断言通过 RunLifecycle seam，数据库操作只负责建 schema 和准备不可变 release。
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


TEST_DSN = os.getenv("ORCHESTRATOR_TEST_DSN")
ROOT = Path(__file__).resolve().parents[3]
SHARED_POLICY_SEED_SCRIPT = ROOT / "scripts" / "seed_shared_policy_asset.py"
NATIONAL_PHYSICAL_EXAM_GUIDANCE_ASSET = (
    ROOT / "data" / "policies" / "national-physical-exam-guidance-2003.json"
)
BASE_SESSION_DDL = """
CREATE TABLE IF NOT EXISTS chat_session (
    id UUID PRIMARY KEY,
    user_id VARCHAR(100),
    profile JSONB,
    status VARCHAR(20) DEFAULT 'active',
    current_node VARCHAR(50),
    token_budget INTEGER DEFAULT 50000,
    token_used INTEGER DEFAULT 0,
    call_budget INTEGER DEFAULT 30,
    call_used INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    expired_at TIMESTAMPTZ
)
"""


@unittest.skipUnless(TEST_DSN, "ORCHESTRATOR_TEST_DSN 未设置")
class RunLifecyclePostgresTest(unittest.IsolatedAsyncioTestCase):
    dsn = TEST_DSN or ""
    auto_confirm_global_health = True

    async def asyncSetUp(self) -> None:
        await self._reset_schema()

    async def _connect(self):
        return await psycopg.AsyncConnection.connect(
            self.dsn,
            row_factory=dict_row,
            autocommit=True,
        )

    async def _reset_schema(self) -> None:
        conn = await self._connect()
        try:
            database = (await (await conn.execute("SELECT current_database() AS name")).fetchone())["name"]
            if "test" not in database.lower():
                self.fail(f"拒绝清理非测试数据库: {database}")
            await conn.execute("DROP SCHEMA public CASCADE")
            await conn.execute("CREATE SCHEMA public")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            await self._apply_sql_file(conn, "migrations/00_schema.sql")
            await self._apply_sql_file(conn, "migrations/07_policy_chunk_trgm.sql")
            await conn.execute(
                "DROP INDEX IF EXISTS idx_llm_call_log_logical_call"
            )
            await conn.execute(
                """
                DROP FUNCTION IF EXISTS reject_llm_prompt_template_mutation() CASCADE;
                DROP FUNCTION IF EXISTS reject_llm_response_schema_mutation() CASCADE;
                DROP FUNCTION IF EXISTS invalidate_llm_result_cache_on_release_revoke() CASCADE;
                DROP FUNCTION IF EXISTS reject_eval_run_record_mutation() CASCADE;
                DROP FUNCTION IF EXISTS reject_release_gate_security_record_mutation() CASCADE;
                DROP FUNCTION IF EXISTS reject_region_preset_catalog_mutation() CASCADE;
                DROP FUNCTION IF EXISTS require_rule_coverage_attestation() CASCADE;
                """
            )
            await conn.execute(
                """
                DROP TABLE IF EXISTS
                    release_gate_security_record,
                    eval_run_record,
                    data_lifecycle_restore_replay,
                    data_lifecycle_restore_state,
                    data_retention_ledger,
                    data_retention_sweep,
                    data_retention_policy,
                    llm_attempt_reconciliation,
                    llm_provider_attempt,
                    llm_logical_call,
                    llm_budget_scope,
                    llm_result_cache,
                    llm_role_route,
                    llm_model_allowlist,
                    llm_price_entry,
                    llm_price_table,
                    llm_prompt_template,
                    llm_response_schema,
                    principal_deletion_ledger,
                    principal_deletion_tombstone,
                    principal_deletion_request,
                    principal_data_state,
                    run_formal_gate_artifact,
                    run_result_state_event,
                    run_verification_report,
                    run_evidence_package,
                    consent_record,
                    rule_extraction_candidate,
                    rule_coverage_attestation,
                    rule_extraction_batch,
                    eligibility_profile_field_template,
                    eligibility_profile_field,
                    rule_coverage,
                    rule_version,
                    wishlist_deletion,
                    wishlist_draft_version,
                    run_result,
                    admission_group_lineage,
                    chat_message,
                    run_interrupt,
                    profile_confirmation,
                    profile_revision,
                    run_event,
                    run_command_receipt,
                    run,
                    release_scope,
                    region_preset_catalog,
                    release,
                    chat_session,
                    checkpoint_writes,
                    checkpoint_blobs,
                    checkpoints,
                    checkpoint_migrations
                CASCADE
                """
            )
            await conn.execute(BASE_SESSION_DDL)
            migration = ROOT / "migrations" / "08_release_and_run_foundation.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "09_profile_run_lifecycle.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "10_run_leases.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "11_algorithm_preview_results.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "12_run_view_fields.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            has_release_dimension = await (
                await conn.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'university'
                          AND column_name = 'release_id'
                    ) AS present
                    """
                )
            ).fetchone()
            if has_release_dimension and has_release_dimension["present"]:
                pass
            else:
                migration = ROOT / "migrations" / "13_release_data_dimensions.sql"
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    statement = statement.strip()
                    if statement:
                        await conn.execute(statement)
            migration = ROOT / "migrations" / "14_default_release_scope.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            for filename in (
                "15_policy_retrieval_release_scope.sql",
                "16_policy_vector_release_identity.sql",
                "17_policy_rerank_release_identity.sql",
            ):
                await self._apply_sql_file(
                    conn,
                    f"migrations/{filename}",
                )
            migration = ROOT / "migrations" / "18_policy_retrieval_config_identity.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "19_policy_evidence_results.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "20_policy_relevance_policy.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "21_eligibility_rules.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "22_rule_lifecycle.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "23_rule_expression_contract.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "24_eligibility_profile_fields.sql"
            for statement in migration.read_text(encoding="utf-8").split(";"):
                statement = statement.strip()
                if statement:
                    await conn.execute(statement)
            migration = ROOT / "migrations" / "25_rule_coverage_contract.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "26_release_bound_profile_fields.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "27_formal_evidence_results.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "28_authoritative_formal_gate.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            for filename in (
                "29_llm_gateway_chat.sql",
                "30_llm_budget_overrun.sql",
                "31_llm_attempt_limit.sql",
                "32_llm_prompt_schema_registry.sql",
                "33_llm_attempt_reconciliation.sql",
                "34_llm_data_classification.sql",
                "35_llm_result_cache.sql",
            ):
                migration = ROOT / "migrations" / filename
                await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "36_principal_data_deletion.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "37_consent_record.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "38_data_retention.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "39_backup_restore_deletion_replay.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "40_immutable_eval_run.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "41_release_gate_security_attestation.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "42_conversation_history.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "43_admission_group_lineage.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "44_macro_region_catalog.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "45_wishlist_draft_versions.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "46_stale_major_identity_results.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "47_stale_probability_boundary_results.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "48_stale_probability_critical_band_results.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "50_wishlist_deletion.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "55_wishlist_draft_risk.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "56_eligibility_backfill_and_rule_extraction.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "57_rule_extraction_candidate_promotion.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            migration = ROOT / "migrations" / "63_ensure_wishlist_draft_risk.sql"
            await conn.execute(migration.read_text(encoding="utf-8"))
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS release_component (
                    release_id TEXT NOT NULL REFERENCES release(release_id),
                    component_type TEXT NOT NULL,
                    dataset_key TEXT NOT NULL,
                    component_version TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    PRIMARY KEY (release_id, component_type, dataset_key)
                )
                """
            )
            for migration in sorted(
                (ROOT / "migrations").glob("*.sql"),
                key=lambda path: (
                    int(path.name.split("_", 1)[0]),
                    path.name,
                ),
            ):
                number = int(migration.name.split("_", 1)[0])
                if number < 49 or number in {50, 55, 56, 57, 63}:
                    continue
                try:
                    await conn.execute(
                        migration.read_text(encoding="utf-8")
                    )
                except Exception as exc:
                    raise RuntimeError(
                        f"migration failed: {migration.name}"
                    ) from exc
            for category in ("物理类", "历史类"):
                await conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '湖南', 2025, %s, '本科批',
                        'ORCHESTRATOR_TEST'
                    )
                    """,
                    (category,),
                )
            await self.seed_global_health_policy()
            if self.auto_confirm_global_health:
                # 非 #103 的生命周期套件只验证既有流程，测试前置条件等价于
                # 主体此前已完成“没有严重疾病范围”的健康前置确认。
                await conn.execute(
                    """
                    CREATE OR REPLACE FUNCTION
                        run_lifecycle_test_confirm_global_health()
                    RETURNS TRIGGER
                    LANGUAGE plpgsql
                    AS $$
                    DECLARE
                        v_revision_id TEXT;
                        v_revision_sha256 CHAR(64);
                    BEGIN
                        SELECT revision.id,
                               revision.content_sha256
                        INTO v_revision_id, v_revision_sha256
                        FROM policy_doc revision
                        JOIN shared_policy_document document
                          ON document.policy_identity_id =
                             revision.policy_identity_id
                        WHERE document.policy_identity_id =
                              'national_physical_exam_guidance_2003'
                          AND revision.review_status = 'ACTIVE'
                        LIMIT 1;
                        IF v_revision_id IS NOT NULL THEN
                            INSERT INTO
                                principal_global_health_prerequisite_state (
                                    principal_id, state, question_version,
                                    policy_identity_id,
                                    policy_revision_id,
                                    revision_sha256
                                )
                            VALUES (
                                NEW.principal_id,
                                'CONFIRMED_NONE',
                                'global-health-v1',
                                'national_physical_exam_guidance_2003',
                                v_revision_id,
                                v_revision_sha256
                            )
                            ON CONFLICT (principal_id) DO NOTHING;
                        END IF;
                        RETURN NEW;
                    END
                    $$
                    """
                )
                await conn.execute(
                    """
                    CREATE TRIGGER
                        trg_run_lifecycle_test_confirm_global_health
                    AFTER INSERT ON run
                    FOR EACH ROW
                    EXECUTE FUNCTION
                        run_lifecycle_test_confirm_global_health()
                    """
                )
        finally:
            await conn.close()

    async def _apply_sql_file(self, conn, relative_path: str) -> None:
        sql = (ROOT / relative_path).read_text(encoding="utf-8")
        await conn.execute(sql)

    async def reset_to_fresh_schema(
        self,
        *,
        apply_formal_result_migration: bool = True,
    ) -> None:
        conn = await self._connect()
        try:
            database = (await (await conn.execute("SELECT current_database() AS name")).fetchone())["name"]
            if "test" not in database.lower():
                self.fail(f"拒绝清理非测试数据库: {database}")
            await conn.execute("DROP SCHEMA public CASCADE")
            await conn.execute("CREATE SCHEMA public")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            await self._apply_sql_file(conn, "migrations/00_schema.sql")
            await self._apply_sql_file(conn, "migrations/07_policy_chunk_trgm.sql")
            await self._apply_sql_file(conn, "migrations/08_release_and_run_foundation.sql")
            await self._apply_sql_file(conn, "migrations/09_profile_run_lifecycle.sql")
            await self._apply_sql_file(conn, "migrations/10_run_leases.sql")
            await self._apply_sql_file(conn, "migrations/11_algorithm_preview_results.sql")
            await self._apply_sql_file(conn, "migrations/12_run_view_fields.sql")
            await self._apply_sql_file(conn, "migrations/13_release_data_dimensions.sql")
            await self._apply_sql_file(conn, "migrations/14_default_release_scope.sql")
            await self._apply_sql_file(conn, "migrations/15_policy_retrieval_release_scope.sql")
            await self._apply_sql_file(conn, "migrations/16_policy_vector_release_identity.sql")
            await self._apply_sql_file(conn, "migrations/17_policy_rerank_release_identity.sql")
            await self._apply_sql_file(conn, "migrations/18_policy_retrieval_config_identity.sql")
            await self._apply_sql_file(conn, "migrations/19_policy_evidence_results.sql")
            await self._apply_sql_file(conn, "migrations/20_policy_relevance_policy.sql")
            await self._apply_sql_file(conn, "migrations/21_eligibility_rules.sql")
            await self._apply_sql_file(conn, "migrations/22_rule_lifecycle.sql")
            await self._apply_sql_file(conn, "migrations/23_rule_expression_contract.sql")
            await self._apply_sql_file(conn, "migrations/24_eligibility_profile_fields.sql")
            await self._apply_sql_file(conn, "migrations/25_rule_coverage_contract.sql")
            await self._apply_sql_file(conn, "migrations/26_release_bound_profile_fields.sql")
            await self._apply_sql_file(
                conn,
                "migrations/27_formal_evidence_results.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/28_authoritative_formal_gate.sql",
            )
            for filename in (
                "29_llm_gateway_chat.sql",
                "30_llm_budget_overrun.sql",
                "31_llm_attempt_limit.sql",
                "32_llm_prompt_schema_registry.sql",
                "33_llm_attempt_reconciliation.sql",
                "34_llm_data_classification.sql",
                "35_llm_result_cache.sql",
            ):
                await self._apply_sql_file(
                    conn,
                    f"migrations/{filename}",
                )
            await self._apply_sql_file(
                conn,
                "migrations/36_principal_data_deletion.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/37_consent_record.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/38_data_retention.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/39_backup_restore_deletion_replay.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/40_immutable_eval_run.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/41_release_gate_security_attestation.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/42_conversation_history.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/43_admission_group_lineage.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/44_macro_region_catalog.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/45_wishlist_draft_versions.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/46_stale_major_identity_results.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/47_stale_probability_boundary_results.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/48_stale_probability_critical_band_results.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/50_wishlist_deletion.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/55_wishlist_draft_risk.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/56_eligibility_backfill_and_rule_extraction.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/57_rule_extraction_candidate_promotion.sql",
            )
            await self._apply_sql_file(
                conn,
                "migrations/63_ensure_wishlist_draft_risk.sql",
            )
            for migration in sorted(
                (ROOT / "migrations").glob("*.sql"),
                key=lambda path: (
                    int(path.name.split("_", 1)[0]),
                    path.name,
                ),
            ):
                number = int(migration.name.split("_", 1)[0])
                if number < 49 or number in {50, 55, 56, 57, 63}:
                    continue
                try:
                    await conn.execute(
                        migration.read_text(encoding="utf-8")
                    )
                except Exception as exc:
                    raise RuntimeError(
                        f"migration failed: {migration.name}"
                    ) from exc
            for category in ("物理类", "历史类"):
                await conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '湖南', 2025, %s, '本科批',
                        'ORCHESTRATOR_TEST'
                    )
                    """,
                    (category,),
                )
        finally:
            await conn.close()

    async def seed_release(
        self,
        *,
        status: str = "PUBLISHED",
        release_id: str | None = None,
        manifest: dict | None = None,
    ) -> str:
        from psycopg.types.json import Jsonb

        value = release_id or (
            "rel_legacy_v1" if status == "PUBLISHED" else f"rel-{uuid4().hex}"
        )
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO release (release_id, status, manifest, manifest_sha256, published_at)
                VALUES (%s, %s, %s, %s, CASE WHEN %s = 'PUBLISHED' THEN NOW() ELSE NULL END)
                ON CONFLICT (release_id) DO UPDATE
                SET status = EXCLUDED.status,
                    published_at = COALESCE(EXCLUDED.published_at, release.published_at)
                """,
                (
                    value,
                    status,
                    Jsonb(manifest or {"components": {}}),
                    "test-sha256",
                    status,
                ),
            )
            if status == "PUBLISHED":
                await conn.execute(
                    """
                    INSERT INTO release_scope (
                        release_id, province, application_year, category, batch
                    )
                    VALUES (%s, '湖南', 2025, '物理类', '本科批')
                    ON CONFLICT DO NOTHING
                    """,
                    (value,),
                )
                await conn.execute(
                    "SELECT ensure_region_preset_catalog(%s)",
                    (value,),
                )
                await conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '湖南', 2025, '物理类', '本科批',
                        'ORCHESTRATOR_TEST'
                    )
                    """
                )
                await conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        '湖南', 2025, '历史类', '本科批',
                        'ORCHESTRATOR_TEST'
                    )
                    """
                )
        finally:
            await conn.close()
        return value

    async def seed_global_health_policy(self):
        spec = importlib.util.spec_from_file_location(
            "run_lifecycle_test_shared_policy_asset",
            SHARED_POLICY_SEED_SCRIPT,
        )
        if spec is None or spec.loader is None:
            self.fail("无法加载共享政策种子脚本")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        draft = module.build_policy_draft(
            module.load_asset(NATIONAL_PHYSICAL_EXAM_GUIDANCE_ASSET)
        )
        seeded = await asyncio.to_thread(
            module.seed_policy,
            self.dsn,
            draft,
            activate=True,
            reviewed_by="run-lifecycle-test",
        )
        return draft, seeded

    async def seed_admission_scope(
        self,
        *,
        province: str,
        application_year: int = 2025,
        category: str = "物理类",
        batch: str = "本科批",
    ) -> str:
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT ensure_admission_data_revision(
                        %s, %s, %s, %s, 'ORCHESTRATOR_TEST'
                    ) AS revision_id
                    """,
                    (
                        province,
                        application_year,
                        category,
                        batch,
                    ),
                )
            ).fetchone()
            return str(row["revision_id"])
        finally:
            await conn.close()

    async def age_events_outside_retention(self, run_id) -> None:
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE run_event
                SET occurred_at = NOW() - INTERVAL '8 days'
                WHERE run_id = %s
                """,
                (run_id,),
            )
        finally:
            await conn.close()

    async def seed_consent(
        self,
        *,
        principal_id: str,
        purpose: str = "SENSITIVE_ELIGIBILITY_EVALUATION",
        data_classes=("SENSITIVE_ELIGIBILITY_DATA",),
        policy_version: str = "m5b-consent-v1",
        revoked: bool = False,
        guardian_ack_recorded: bool = False,
    ):
        consent_id = uuid4()
        conn = await self._connect()
        try:
            await conn.execute(
                """
                INSERT INTO consent_record (
                    consent_id, principal_id, purpose, data_classes,
                    policy_version, granted_at, revoked_at,
                    guardian_ack_recorded
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    NOW() - INTERVAL '1 minute',
                    CASE WHEN %s THEN NOW() ELSE NULL END,
                    %s
                )
                """,
                (
                    consent_id,
                    principal_id,
                    purpose,
                    list(data_classes),
                    policy_version,
                    revoked,
                    guardian_ack_recorded,
                ),
            )
        finally:
            await conn.close()
        return consent_id

    async def revoke_release(self, release_id: str) -> None:
        conn = await self._connect()
        try:
            await conn.execute(
                """
                UPDATE release
                SET status = 'REVOKED', revoked_at = NOW()
                WHERE release_id = %s
                """,
                (release_id,),
            )
        finally:
            await conn.close()

