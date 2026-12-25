from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "run_charter_clause_context_shadow.py"
)
SPEC = importlib.util.spec_from_file_location(
    "run_charter_clause_context_shadow",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _shadow_policy(
    *,
    version: str,
    extraction_version: str,
    prompt_version: str,
    prefilter_prompt_version: str,
    prefilter_schema_version: str,
) -> dict:
    return {
        "policy_version": version,
        "mode": "SOURCE_UNIT",
        "status": "SUPERSEDED",
        "extraction_version": extraction_version,
        "prompt_version": prompt_version,
        "schema_version": "v1",
        "unitization_version": "source-units-v5",
        "hard_cue_inventory_version": "hard-cues-v5",
        "batch_concurrency": 4,
        "clause_context_max_input_chars": 12000,
        "model_id": "deepseek-flash",
        "extraction_skill_sha256": "a" * 64,
        "prefilter_mode": "SHADOW",
        "prefilter_prompt_version": prefilter_prompt_version,
        "prefilter_schema_version": prefilter_schema_version,
        "prefilter_route_version": (
            "rule-prefilter-deepseek-flash-v1"
        ),
        "prefilter_attestation_id": None,
        "prefilter_max_units_per_request": 32,
        "prefilter_repack_enabled": True,
    }


def _snapshot(
    *,
    batch_id: str,
    extraction_version: str,
) -> dict:
    prompt_version = (
        "v15"
        if extraction_version == "source-unit-v6"
        else "v14"
        if extraction_version == "source-unit-v5"
        else "v13"
    )
    schema_key = (
        "m8_rule_extract_units_v9"
        if extraction_version
        in {"source-unit-v5", "source-unit-v6"}
        else "m8_rule_extract_units_v8"
    )
    units = [
        {
            "unit_id": "rsu_a",
            "doc_id": "charter:no-number",
            "text": "13.航空服务艺术与管理专业报考条件",
            "unit_type": "PARAGRAPH",
            "source_section": "九、录取原则、规则及要求",
            "disposition": "RULE",
            "failure_code": "",
        },
        {
            "unit_id": "rsu_b",
            "doc_id": "charter:article",
            "text": "第十五条 英语专业限招英语语种考生。",
            "unit_type": "ARTICLE",
            "source_section": "第一章 录取规则 > 第十五条",
            "disposition": "RULE",
            "failure_code": "",
        },
        {
            "unit_id": "rsu_c",
            "doc_id": "charter:table",
            "text": "附件：招生专业目录",
            "unit_type": "TABLE_ROW",
            "source_section": "附件2 > 招生专业目录",
            "disposition": "NOT_RELEVANT",
            "failure_code": "",
        },
    ]
    if extraction_version == "source-unit-v5":
        contexts = [
            {
                "context_id": "rcc_" + str(index) * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [{"unit_id": unit["unit_id"]}],
            }
            for index, unit in enumerate(units, start=1)
        ]
    elif extraction_version == "source-unit-v6":
        contexts = [
            {
                "context_id": "rcc_" + "9" * 24,
                "grouping_version": "complete-clause-context-v3",
                "members": [
                    {"unit_id": unit["unit_id"]}
                    for unit in units
                ],
            }
        ]
    else:
        contexts = []
    return {
        "batch_id": batch_id,
        "status": "REVIEW_READY",
        "extraction_version": extraction_version,
        "prompt_version": prompt_version,
        "schema_key": schema_key,
        "schema_version": "v1",
        "config_release_id": "rel-test",
        "batch_model_id": "deepseek-flash",
        "main_model_ids": ["deepseek-flash"],
        "prefilter_model_ids": ["deepseek-flash"],
        "clause_context_max_input_chars": 12000,
        "model_mode": "REAL_MODEL",
        "quality_mode": "REAL_MODEL",
        "source_snapshot_sha256": "a" * 64,
        "source_units": units,
        "rules": [],
        "advisories": [],
        "coverage": {
            "summary": {"total_units": len(units)},
            "units": {
                unit["unit_id"]: {
                    "disposition": unit["disposition"],
                    "failure_code": "",
                    "candidate_count": 0,
                }
                for unit in units
            },
        },
        "checkpoints": {
            "clause_context_ids": [
                context["context_id"] for context in contexts
            ],
            "fallback_context_ids": [],
            "clause_contexts": contexts,
            "fallback_contexts": [],
        },
        "metrics": {
            "prefilter_call_count": 1,
            "main_model_call_count": 1,
            "elapsed_seconds": 1.0,
            "actual_cost_micro_usd": 100,
            "estimated_no_prefilter_main_cost_micro_usd": 120,
            "estimated_net_saving_micro_usd": 20,
            "cost_estimate_status": "AVAILABLE",
        },
    }


class RunCharterClauseContextShadowTests(unittest.TestCase):
    def test_policy_pair_requires_v4_baseline_and_v5_shadow(self) -> None:
        baseline = _shadow_policy(
            version="baseline-v4",
            extraction_version="source-unit-v4",
            prompt_version="v13",
            prefilter_prompt_version="v4",
            prefilter_schema_version="v1",
        )
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )

        MODULE.validate_clause_context_shadow_policy_pair(
            baseline_policy=baseline,
            shadow_policy=shadow,
        )

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID",
        ):
            MODULE.validate_clause_context_shadow_policy_pair(
                baseline_policy=shadow,
                shadow_policy=baseline,
            )
        same_version = dict(shadow, policy_version="baseline-v4")
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_POLICY_PAIR_MUST_DIFFER",
        ):
            MODULE.validate_clause_context_shadow_policy_pair(
                baseline_policy=baseline,
                shadow_policy=same_version,
            )

    def test_policy_pair_accepts_v5_baseline_and_v6_shadow(self) -> None:
        baseline = _shadow_policy(
            version="baseline-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        shadow = _shadow_policy(
            version="shadow-v6",
            extraction_version="source-unit-v6",
            prompt_version="v15",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )

        MODULE.validate_clause_context_shadow_policy_pair(
            baseline_policy=baseline,
            shadow_policy=shadow,
        )

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_BASELINE_VERSION_INVALID",
        ):
            MODULE.validate_clause_context_shadow_policy_pair(
                baseline_policy=shadow,
                shadow_policy=baseline,
            )

    def test_policy_pair_requires_same_model(self) -> None:
        baseline = _shadow_policy(
            version="baseline-v4",
            extraction_version="source-unit-v4",
            prompt_version="v13",
            prefilter_prompt_version="v4",
            prefilter_schema_version="v1",
        )
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        shadow["model_id"] = "deepseek-v4-pro"

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_MODEL_MISMATCH",
        ):
            MODULE.validate_clause_context_shadow_policy_pair(
                baseline_policy=baseline,
                shadow_policy=shadow,
            )

    def test_pair_runner_keeps_active_policy_and_builds_three_category_report(
        self,
    ) -> None:
        active = {
            "policy_version": "current-active",
            "mode": "SOURCE_UNIT",
            "status": "ACTIVE",
        }
        baseline = _shadow_policy(
            version="baseline-v4",
            extraction_version="source-unit-v4",
            prompt_version="v13",
            prefilter_prompt_version="v4",
            prefilter_schema_version="v1",
        )
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        policies = {
            "baseline-v4": baseline,
            "shadow-v5": shadow,
        }
        calls: list[str] = []

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                if "to_jsonb(policy) AS payload" in sql:
                    return Cursor({"payload": active})
                if "WHERE policy_version = %s" in sql:
                    return Cursor(policies[str(params[0])])
                raise AssertionError(sql)

        def batch_runner(_dsn, **kwargs):
            policy_version = kwargs["policy_version"]
            calls.append(policy_version)
            batch_id = (
                "00000000-0000-0000-0000-000000000001"
                if policy_version == "baseline-v4"
                else "00000000-0000-0000-0000-000000000002"
            )
            return {"batch_id": batch_id, "batch_ids": [batch_id]}

        def snapshot_loader(_dsn, batch_id):
            if batch_id.endswith("1"):
                return _snapshot(
                    batch_id=batch_id,
                    extraction_version="source-unit-v4",
                )
            return _snapshot(
                batch_id=batch_id,
                extraction_version="source-unit-v5",
            )

        report = MODULE.run_clause_context_shadow_pair(
            "postgresql://test",
            llm_gateway="127.0.0.1:9001",
            config_release_id="rel-test",
            import_id="charter_import_test",
            baseline_policy_version="baseline-v4",
            shadow_policy_version="shadow-v5",
            created_by="tester",
            batch_runner=batch_runner,
            snapshot_loader=snapshot_loader,
            connection_factory=lambda *_args, **_kwargs: Connection(),
        )

        self.assertEqual(calls, ["baseline-v4", "shadow-v5"])
        self.assertEqual(
            report["report_version"],
            "complete-clause-context-shadow-v1",
        )
        self.assertTrue(report["coverage_complete"])
        self.assertEqual(report["critical_diff_count"], 0)
        self.assertEqual(report["review_status"], "PENDING_HUMAN_REVIEW")

    def test_pair_runner_compares_v5_v2_with_v6_v3(
        self,
    ) -> None:
        active = {
            "policy_version": "current-active",
            "mode": "SOURCE_UNIT",
            "status": "ACTIVE",
        }
        baseline = _shadow_policy(
            version="baseline-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        shadow = _shadow_policy(
            version="shadow-v6",
            extraction_version="source-unit-v6",
            prompt_version="v15",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        policies = {
            "baseline-v5": baseline,
            "shadow-v6": shadow,
        }
        calls: list[str] = []

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                if "to_jsonb(policy) AS payload" in sql:
                    return Cursor({"payload": active})
                if "WHERE policy_version = %s" in sql:
                    return Cursor(policies[str(params[0])])
                raise AssertionError(sql)

        def batch_runner(_dsn, **kwargs):
            policy_version = kwargs["policy_version"]
            calls.append(policy_version)
            batch_id = (
                "00000000-0000-0000-0000-000000000011"
                if policy_version == "baseline-v5"
                else "00000000-0000-0000-0000-000000000012"
            )
            return {"batch_id": batch_id, "batch_ids": [batch_id]}

        def snapshot_loader(_dsn, batch_id):
            return _snapshot(
                batch_id=batch_id,
                extraction_version=(
                    "source-unit-v5"
                    if batch_id.endswith("11")
                    else "source-unit-v6"
                ),
            )

        report = MODULE.run_clause_context_shadow_pair(
            "postgresql://test",
            llm_gateway="127.0.0.1:9001",
            config_release_id="rel-test",
            import_id="charter_import_test",
            baseline_policy_version="baseline-v5",
            shadow_policy_version="shadow-v6",
            created_by="tester",
            batch_runner=batch_runner,
            snapshot_loader=snapshot_loader,
            connection_factory=lambda *_args, **_kwargs: Connection(),
        )

        self.assertEqual(
            calls,
            ["baseline-v5", "shadow-v6"],
        )
        self.assertEqual(
            report["report_version"],
            "complete-clause-context-shadow-v2",
        )
        self.assertEqual(
            report["baseline_clause_context_grouping_version"],
            "complete-clause-context-v2",
        )
        self.assertEqual(
            report["shadow_clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertTrue(
            report["baseline_clause_context_audit"]["valid"]
        )
        self.assertTrue(
            report["clause_context_audit"]["valid"]
        )
        self.assertIn(
            "CONTEXT_MEMBERSHIP_CHANGED",
            {
                item["kind"]
                for item in report["critical_diffs"]
            },
        )

    def test_pair_runner_fails_if_active_policy_changes(self) -> None:
        active = {
            "policy_version": "current-active",
            "mode": "SOURCE_UNIT",
            "status": "ACTIVE",
        }
        state = {"active": active}
        baseline = _shadow_policy(
            version="baseline-v4",
            extraction_version="source-unit-v4",
            prompt_version="v13",
            prefilter_prompt_version="v4",
            prefilter_schema_version="v1",
        )
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        policies = {
            "baseline-v4": baseline,
            "shadow-v5": shadow,
        }

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                if "to_jsonb(policy) AS payload" in sql:
                    return Cursor({"payload": state["active"]})
                if "WHERE policy_version = %s" in sql:
                    return Cursor(policies[str(params[0])])
                raise AssertionError(sql)

        def batch_runner(_dsn, **kwargs):
            state["active"] = {
                **active,
                "policy_version": "unexpected-active",
            }
            batch_id = (
                "00000000-0000-0000-0000-000000000001"
                if kwargs["policy_version"] == "baseline-v4"
                else "00000000-0000-0000-0000-000000000002"
            )
            return {"batch_id": batch_id, "batch_ids": [batch_id]}

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MUTATED",
        ):
            MODULE.run_clause_context_shadow_pair(
                "postgresql://test",
                llm_gateway="127.0.0.1:9001",
                config_release_id="rel-test",
                import_id="charter_import_test",
                baseline_policy_version="baseline-v4",
                shadow_policy_version="shadow-v5",
                created_by="tester",
                batch_runner=batch_runner,
                snapshot_loader=lambda *_args: _snapshot(
                    batch_id="unused",
                    extraction_version="source-unit-v5",
                ),
                connection_factory=lambda *_args, **_kwargs: Connection(),
            )

    def test_runner_can_reuse_existing_v4_baseline_batch(self) -> None:
        active = {
            "policy_version": "current-active",
            "mode": "SOURCE_UNIT",
            "status": "ACTIVE",
        }
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )
        calls: list[str] = []

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                if "to_jsonb(policy) AS payload" in sql:
                    return Cursor({"payload": active})
                if "WHERE policy_version = %s" in sql:
                    self.assert_shadow_version = str(params[0])
                    return Cursor(shadow)
                raise AssertionError(sql)

        baseline_batch_id = (
            "00000000-0000-0000-0000-000000000001"
        )
        shadow_batch_id = (
            "00000000-0000-0000-0000-000000000002"
        )

        def batch_runner(_dsn, **kwargs):
            calls.append(kwargs["policy_version"])
            return {
                "batch_id": shadow_batch_id,
                "batch_ids": [shadow_batch_id],
            }

        loaded_batch_ids: list[str] = []

        def snapshot_loader(_dsn, batch_id):
            loaded_batch_ids.append(batch_id)
            return _snapshot(
                batch_id=batch_id,
                extraction_version=(
                    "source-unit-v4"
                    if batch_id == baseline_batch_id
                    else "source-unit-v5"
                ),
            )

        report = MODULE.run_clause_context_shadow_pair(
            "postgresql://test",
            llm_gateway="127.0.0.1:9001",
            config_release_id="rel-test",
            import_id="shadow_import",
            baseline_batch_id=baseline_batch_id,
            shadow_policy_version="shadow-v5",
            created_by="tester",
            batch_runner=batch_runner,
            snapshot_loader=snapshot_loader,
            connection_factory=lambda *_args, **_kwargs: Connection(),
        )

        self.assertEqual(calls, ["shadow-v5"])
        self.assertEqual(
            loaded_batch_ids,
            [baseline_batch_id, shadow_batch_id],
        )
        self.assertEqual(
            report["baseline_batch_id"],
            baseline_batch_id,
        )
        self.assertEqual(
            report["shadow_batch_id"],
            shadow_batch_id,
        )

    def test_runner_stops_before_report_when_candidate_batch_fails(
        self,
    ) -> None:
        active = {
            "policy_version": "current-active",
            "mode": "SOURCE_UNIT",
            "status": "ACTIVE",
        }
        shadow = _shadow_policy(
            version="shadow-v5",
            extraction_version="source-unit-v5",
            prompt_version="v14",
            prefilter_prompt_version="v5",
            prefilter_schema_version="v2",
        )

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                if "to_jsonb(policy) AS payload" in sql:
                    return Cursor({"payload": active})
                if "WHERE policy_version = %s" in sql:
                    return Cursor(shadow)
                raise AssertionError(sql)

        baseline_batch_id = (
            "00000000-0000-0000-0000-000000000001"
        )
        loaded: list[str] = []

        def batch_runner(_dsn, **_kwargs):
            return {
                "batch_id": (
                    "00000000-0000-0000-0000-000000000002"
                ),
                "result": {
                    "failures": [
                        {
                            "code": "FAILED_PRECONDITION",
                            "message": "sensitive input",
                        }
                    ]
                },
            }

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_CANDIDATE_FAILED",
        ):
            MODULE.run_clause_context_shadow_pair(
                "postgresql://test",
                llm_gateway="127.0.0.1:9001",
                config_release_id="rel-test",
                import_id="shadow_import",
                baseline_batch_id=baseline_batch_id,
                shadow_policy_version="shadow-v5",
                created_by="tester",
                batch_runner=batch_runner,
                snapshot_loader=lambda _dsn, batch_id: (
                    loaded.append(batch_id)
                    or _snapshot(
                        batch_id=batch_id,
                        extraction_version="source-unit-v5",
                    )
                ),
                connection_factory=lambda *_args, **_kwargs: Connection(),
            )
        self.assertEqual(loaded, [])


if __name__ == "__main__":
    unittest.main()
