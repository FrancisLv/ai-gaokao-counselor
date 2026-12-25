"""版本化 release 准备、证据失败关闭、启用与回滚的真实库集成测试。"""
from __future__ import annotations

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
    activate_versioned_release,
    prepare_versioned_release,
    release_status,
    rollback_versioned_release,
)
from run_lifecycle_support import RunLifecyclePostgresTest  # noqa: E402
from test_versioned_release import (  # noqa: E402
    build_isolated_release_evidence,
)


class VersionedReleaseOperationIntegrationTests(
    RunLifecyclePostgresTest
):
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
                INSERT INTO llm_prompt_template (
                    release_id, prompt_template_key,
                    prompt_template_version, system_template,
                    user_template, template_sha256
                ) VALUES (
                    %s, 'm5b_report_explain_answer', 'v3',
                    'legacy system', 'legacy user', %s
                )
                """,
                (base_release_id, "a" * 64),
            )
        finally:
            await conn.close()
        return base_release_id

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
                          AND prompt_template_version = 'v3'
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
                release_status(self.dsn)["active_release_id"],
                target_release_id,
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
