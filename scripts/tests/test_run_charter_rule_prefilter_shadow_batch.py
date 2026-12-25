from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "run_charter_rule_prefilter_shadow_batch.py"
)
SPEC = importlib.util.spec_from_file_location(
    "run_charter_rule_prefilter_shadow_batch",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class _Cursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _ShadowConnection:
    def __init__(
        self,
        *,
        locked: bool = True,
        release_status: str | None = "PUBLISHED",
        policy=None,
        active_policies=None,
    ) -> None:
        self.locked = locked
        self.release_status = release_status
        self.policy = policy
        self.active_policies = list(active_policies or ())
        self.active_calls = 0
        self.queries = []
        self.unlock_params = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, params=None):
        self.queries.append((query, params))
        if "pg_try_advisory_lock" in query:
            return _Cursor({"locked": self.locked})
        if "pg_advisory_unlock" in query:
            self.unlock_params.append(params)
            return _Cursor({"pg_advisory_unlock": True})
        if "FROM release" in query:
            return _Cursor(
                None
                if self.release_status is None
                else {"status": self.release_status}
            )
        if "WHERE policy.status = 'ACTIVE'" in query:
            if self.active_calls >= len(self.active_policies):
                return _Cursor(None)
            active = self.active_policies[self.active_calls]
            self.active_calls += 1
            return _Cursor(
                None if active is None else {"payload": active}
            )
        if (
            "FROM charter_rule_extraction_rollout_policy" in query
            and "WHERE policy_version = %s" in query
        ):
            return _Cursor(self.policy)
        raise AssertionError(f"unexpected query: {query}")


class _FakeChannel:
    def unary_unary(self, *_args, **_kwargs):
        return None

    def stream_stream(self, *_args, **_kwargs):
        return None

    def unary_stream(self, *_args, **_kwargs):
        return None

    def stream_unary(self, *_args, **_kwargs):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _run_isolated(
    connection,
    *,
    process_batch,
    import_loader,
):
    return MODULE.run_isolated_shadow_batch(
        "postgresql://test",
        llm_gateway="127.0.0.1:9001",
        config_release_id="rel_charter_extract_2025_v28",
        import_id="charter_import_4614179d17345d0f",
        policy_version=(
            "rule_extract_2025_c4_prefilter_v3_shadow_20261222"
        ),
        created_by="prefilter-v3-shadow",
        process_batch_fn=process_batch,
        connection_factory=lambda *_args, **_kwargs: connection,
        channel_factory=lambda *_args, **_kwargs: _FakeChannel(),
        import_loader=import_loader,
    )


def isolated_shadow_policy(**overrides):
    policy = {
        "policy_version": (
            "rule_extract_2025_c4_prefilter_v3_shadow_20261222"
        ),
        "status": "SUPERSEDED",
        "mode": "SOURCE_UNIT",
        "extraction_version": "source-unit-v3",
        "prompt_version": "v11",
        "schema_version": "v1",
        "unitization_version": "source-units-v5",
        "hard_cue_inventory_version": "hard-cues-v5",
        "model_id": "deepseek-flash",
        "extraction_skill_sha256": "a" * 64,
        "batch_concurrency": 4,
        "clause_context_max_input_chars": 12000,
        "prefilter_mode": "SHADOW",
        "prefilter_prompt_version": "v3",
        "prefilter_schema_version": "v1",
        "prefilter_route_version": (
            "rule-prefilter-deepseek-flash-v1"
        ),
        "prefilter_attestation_id": "",
        "prefilter_max_units_per_request": 32,
        "prefilter_repack_enabled": True,
    }
    policy.update(overrides)
    return policy


class RunCharterRulePrefilterShadowBatchTests(unittest.TestCase):
    def test_accepts_non_active_v3_shadow_policy(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy()
        )

        self.assertEqual(
            selection.policy_version,
            "rule_extract_2025_c4_prefilter_v3_shadow_20261222",
        )
        self.assertEqual(selection.mode, "SOURCE_UNIT")
        self.assertEqual(selection.prefilter_mode, "SHADOW")
        self.assertEqual(selection.prefilter_prompt_version, "v3")
        self.assertEqual(
            selection.hard_cue_inventory_version,
            "hard-cues-v5",
        )
        self.assertEqual(selection.prefilter_max_units_per_request, 32)
        self.assertEqual(
            selection.clause_context_max_input_chars,
            12000,
        )
        self.assertTrue(selection.prefilter_repack_enabled)

    def test_accepts_non_active_v4_shadow_policy(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy(
                policy_version=(
                    "rule_extract_2025_c4_prefilter_v4_shadow_20261222"
                ),
                prompt_version="v12",
                prefilter_prompt_version="v4",
            )
        )

        self.assertEqual(selection.prompt_version, "v12")
        self.assertEqual(selection.prefilter_prompt_version, "v4")
        self.assertEqual(selection.prefilter_mode, "SHADOW")

    def test_accepts_v4_extraction_scope_policy(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy(
                extraction_version="source-unit-v4",
                prompt_version="v12",
                prefilter_prompt_version="v4",
            )
        )

        self.assertEqual(selection.extraction_version, "source-unit-v4")
        self.assertEqual(selection.prefilter_prompt_version, "v4")

    def test_accepts_v4_extraction_with_prompt_v13(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy(
                extraction_version="source-unit-v4",
                prompt_version="v13",
                prefilter_prompt_version="v4",
            )
        )

        self.assertEqual(selection.extraction_version, "source-unit-v4")
        self.assertEqual(selection.prompt_version, "v13")
        self.assertEqual(selection.prefilter_prompt_version, "v4")

    def test_accepts_non_active_v5_context_shadow_policy(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy(
                policy_version=(
                    "rule_extract_2025_c4_v5_context_shadow_20261223"
                ),
                extraction_version="source-unit-v5",
                prompt_version="v14",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                clause_context_max_input_chars=12000,
            )
        )

        self.assertEqual(selection.extraction_version, "source-unit-v5")
        self.assertEqual(selection.prompt_version, "v14")
        self.assertEqual(selection.prefilter_prompt_version, "v5")
        self.assertEqual(selection.prefilter_schema_version, "v2")
        self.assertEqual(
            selection.clause_context_max_input_chars,
            12000,
        )

    def test_accepts_non_active_v6_parent_child_shadow_policy(self) -> None:
        selection = MODULE.validate_isolated_shadow_policy(
            isolated_shadow_policy(
                policy_version=(
                    "rule_extract_2025_c4_v6_context_shadow_20261224"
                ),
                extraction_version="source-unit-v6",
                prompt_version="v15",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                clause_context_max_input_chars=12000,
            )
        )

        self.assertEqual(
            selection.extraction_version,
            "source-unit-v6",
        )
        self.assertEqual(selection.prompt_version, "v15")
        self.assertEqual(selection.prefilter_prompt_version, "v5")
        self.assertEqual(selection.prefilter_schema_version, "v2")

    def test_rejects_v6_shadow_with_prompt_v14(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(
                    extraction_version="source-unit-v6",
                    prompt_version="v14",
                    prefilter_prompt_version="v5",
                    prefilter_schema_version="v2",
                )
            )

    def test_rejects_v5_shadow_with_legacy_prefilter_schema(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(
                    extraction_version="source-unit-v5",
                    prompt_version="v14",
                    prefilter_prompt_version="v5",
                    prefilter_schema_version="v1",
                )
            )

    def test_rejects_mixed_prompt_and_prefilter_versions(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(
                    prompt_version="v12",
                    prefilter_prompt_version="v3",
                )
            )

    def test_rejects_active_policy(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_POLICY_MUST_NOT_BE_ACTIVE",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(status="ACTIVE")
            )

    def test_rejects_enabled_prefilter_policy(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_PREFILTER_MODE_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(prefilter_mode="ENABLED")
            )

    def test_rejects_stale_prefilter_prompt(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_PREFILTER_PROMPT_VERSION_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(
                    prefilter_prompt_version="v2"
                )
            )

    def test_rejects_stale_hard_cues(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_HARD_CUE_VERSION_INVALID",
        ):
            MODULE.validate_isolated_shadow_policy(
                isolated_shadow_policy(
                    hard_cue_inventory_version="hard-cues-v4"
                )
            )

    def test_builds_explicit_batch_arguments(self) -> None:
        arguments = MODULE.build_isolated_shadow_batch_arguments(
            isolated_shadow_policy(),
            config_release_id="rel_charter_extract_2025_v28",
            created_by="prefilter-v3-shadow",
        )

        self.assertEqual(
            arguments["config_release_id"],
            "rel_charter_extract_2025_v28",
        )
        self.assertEqual(
            arguments["created_by"],
            "prefilter-v3-shadow",
        )
        self.assertEqual(
            arguments["rollout_policy_version"],
            "rule_extract_2025_c4_prefilter_v3_shadow_20261222",
        )
        self.assertEqual(arguments["rollout_role"], "CONTROL")
        self.assertEqual(arguments["model_id"], "deepseek-flash")
        self.assertEqual(arguments["extraction_version"], "source-unit-v3")
        self.assertEqual(arguments["prompt_version"], "v11")
        self.assertEqual(arguments["schema_version"], "v1")
        self.assertEqual(
            arguments["unitization_version"],
            "source-units-v5",
        )
        self.assertEqual(
            arguments["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(arguments["prefilter_mode"], "SHADOW")
        self.assertEqual(arguments["prefilter_prompt_version"], "v3")
        self.assertEqual(arguments["prefilter_schema_version"], "v1")
        self.assertEqual(
            arguments["prefilter_route_version"],
            "rule-prefilter-deepseek-flash-v1",
        )
        self.assertEqual(arguments["prefilter_attestation_id"], "")
        self.assertEqual(
            arguments["prefilter_max_units_per_request"],
            32,
        )
        self.assertTrue(arguments["prefilter_repack_enabled"])
        self.assertEqual(arguments["batch_concurrency"], 4)
        self.assertEqual(
            arguments["clause_context_max_input_chars"],
            12000,
        )

    def test_builds_v5_context_shadow_batch_arguments(self) -> None:
        arguments = MODULE.build_isolated_shadow_batch_arguments(
            isolated_shadow_policy(
                policy_version=(
                    "rule_extract_2025_c4_v5_context_shadow_20261223"
                ),
                extraction_version="source-unit-v5",
                prompt_version="v14",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                clause_context_max_input_chars=9600,
            ),
            config_release_id="rel_charter_extract_2025_v31",
            created_by="context-v5-shadow",
        )

        self.assertEqual(arguments["extraction_version"], "source-unit-v5")
        self.assertEqual(arguments["prompt_version"], "v14")
        self.assertEqual(arguments["schema_version"], "v1")
        self.assertEqual(arguments["prefilter_prompt_version"], "v5")
        self.assertEqual(arguments["prefilter_schema_version"], "v2")
        self.assertEqual(
            arguments["clause_context_max_input_chars"],
            9600,
        )

    def test_builds_v4_shadow_batch_arguments(self) -> None:
        arguments = MODULE.build_isolated_shadow_batch_arguments(
            isolated_shadow_policy(
                policy_version=(
                    "rule_extract_2025_c4_prefilter_v4_shadow_20261222"
                ),
                prompt_version="v12",
                prefilter_prompt_version="v4",
            ),
            config_release_id="rel_charter_extract_2025_v29",
            created_by="prefilter-v4-shadow",
        )

        self.assertEqual(arguments["prompt_version"], "v12")
        self.assertEqual(arguments["prefilter_prompt_version"], "v4")
        self.assertEqual(
            arguments["config_release_id"],
            "rel_charter_extract_2025_v29",
        )

    def test_detects_active_policy_change(self) -> None:
        MODULE.ensure_active_policy_unchanged(
            {
                "policy_version": "active-v2",
                "status": "ACTIVE",
            },
            {
                "policy_version": "active-v2",
                "status": "ACTIVE",
            },
        )

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MUTATED",
        ):
            MODULE.ensure_active_policy_unchanged(
                {
                    "policy_version": "active-v2",
                    "status": "ACTIVE",
                },
                {
                    "policy_version": "shadow-v3",
                    "status": "ACTIVE",
                },
            )

    def test_requires_existing_active_policy_snapshot(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MISSING",
        ):
            MODULE.ensure_active_policy_unchanged(None, None)

    def test_rejects_config_release_identity_mismatch(self) -> None:
        policy = isolated_shadow_policy(
            eval_run_identity={
                "config_release_id": "rel_charter_extract_2025_v27"
            }
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_CONFIG_RELEASE_MISMATCH",
        ):
            MODULE.build_isolated_shadow_batch_arguments(
                policy,
                config_release_id="rel_charter_extract_2025_v28",
                created_by="prefilter-v3-shadow",
            )

    def test_lock_contention_uses_shared_worker_lock_before_loading(
        self,
    ) -> None:
        import process_charter_extractions as extraction_worker

        connection = _ShadowConnection(locked=False)
        process_batch = Mock()
        import_loader = Mock()

        with self.assertRaisesRegex(
            RuntimeError,
            "EXTRACTION_ALREADY_RUNNING",
        ):
            MODULE.run_isolated_shadow_batch(
                "postgresql://test",
                llm_gateway="127.0.0.1:9001",
                config_release_id="rel_charter_extract_2025_v28",
                import_id="charter_import_4614179d17345d0f",
                policy_version=(
                    "rule_extract_2025_c4_prefilter_v3_shadow_20261222"
                ),
                created_by="prefilter-v3-shadow",
                process_batch_fn=process_batch,
                connection_factory=lambda *_args, **_kwargs: connection,
                channel_factory=lambda *_args, **_kwargs: None,
                import_loader=import_loader,
            )

        lock_name = extraction_worker.EXTRACTION_PENDING_LOCK_NAME
        self.assertEqual(connection.queries[0][1], (lock_name,))
        process_batch.assert_not_called()
        import_loader.assert_not_called()

    def test_missing_active_policy_stops_before_processing(self) -> None:
        import process_charter_extractions as extraction_worker

        connection = _ShadowConnection(
            active_policies=[None],
            policy=isolated_shadow_policy(
                eval_run_identity={
                    "config_release_id": (
                        "rel_charter_extract_2025_v28"
                    )
                }
            ),
        )
        process_batch = Mock(
            return_value={
                "processed": 1,
                "results": [
                    {"rule_extraction_batch_id": "batch-1"}
                ],
                "failures": [],
            }
        )
        import_loader = Mock(
            return_value=[{"import_id": "import-1"}]
        )

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MISSING",
        ):
            MODULE.run_isolated_shadow_batch(
                "postgresql://test",
                llm_gateway="127.0.0.1:9001",
                config_release_id="rel_charter_extract_2025_v28",
                import_id="charter_import_4614179d17345d0f",
                policy_version=(
                    "rule_extract_2025_c4_prefilter_v3_shadow_20261222"
                ),
                created_by="prefilter-v3-shadow",
                process_batch_fn=process_batch,
                connection_factory=lambda *_args, **_kwargs: connection,
                channel_factory=lambda *_args, **_kwargs: _FakeChannel(),
                import_loader=import_loader,
            )

        process_batch.assert_not_called()
        import_loader.assert_not_called()
        self.assertEqual(
            connection.unlock_params,
            [
                (
                    extraction_worker.EXTRACTION_PENDING_LOCK_NAME,
                )
            ],
        )

    def test_unpublished_release_stops_before_processing_and_unlocks(
        self,
    ) -> None:
        import process_charter_extractions as extraction_worker

        connection = _ShadowConnection(release_status="STAGING")
        process_batch = Mock()
        import_loader = Mock()

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_CONFIG_RELEASE_NOT_PUBLISHED",
        ):
            _run_isolated(
                connection,
                process_batch=process_batch,
                import_loader=import_loader,
            )

        process_batch.assert_not_called()
        import_loader.assert_not_called()
        self.assertEqual(
            connection.unlock_params,
            [
                (
                    extraction_worker.EXTRACTION_PENDING_LOCK_NAME,
                )
            ],
        )

    def test_processing_failure_releases_lock(self) -> None:
        import process_charter_extractions as extraction_worker

        active = {
            "policy_version": "active-v2",
            "status": "ACTIVE",
        }
        connection = _ShadowConnection(
            active_policies=[active, active],
            policy=isolated_shadow_policy(),
        )
        process_batch = Mock(side_effect=RuntimeError("provider-down"))
        import_loader = Mock(
            return_value=[{"import_id": "import-1"}]
        )

        with self.assertRaisesRegex(RuntimeError, "provider-down"):
            _run_isolated(
                connection,
                process_batch=process_batch,
                import_loader=import_loader,
            )

        process_batch.assert_called_once()
        self.assertEqual(
            connection.unlock_params,
            [
                (
                    extraction_worker.EXTRACTION_PENDING_LOCK_NAME,
                )
            ],
        )

    def test_active_policy_mutation_fails_and_releases_lock(
        self,
    ) -> None:
        import process_charter_extractions as extraction_worker

        before = {
            "policy_version": "active-v2",
            "status": "ACTIVE",
        }
        after = {
            "policy_version": "shadow-v3",
            "status": "ACTIVE",
        }
        connection = _ShadowConnection(
            active_policies=[before, after],
            policy=isolated_shadow_policy(),
        )
        process_batch = Mock(
            return_value={
                "processed": 1,
                "results": [
                    {"rule_extraction_batch_id": "batch-1"}
                ],
                "failures": [],
            }
        )
        import_loader = Mock(
            return_value=[{"import_id": "import-1"}]
        )

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ACTIVE_POLICY_MUTATED",
        ):
            _run_isolated(
                connection,
                process_batch=process_batch,
                import_loader=import_loader,
            )

        process_batch.assert_called_once()
        self.assertEqual(
            connection.unlock_params,
            [
                (
                    extraction_worker.EXTRACTION_PENDING_LOCK_NAME,
                )
            ],
        )

    def test_successful_isolated_run_returns_batch_and_unlocks(
        self,
    ) -> None:
        import process_charter_extractions as extraction_worker

        active = {
            "policy_version": "active-v2",
            "status": "ACTIVE",
        }
        policy = isolated_shadow_policy(
            eval_run_identity={
                "config_release_id": "rel_charter_extract_2025_v28"
            }
        )
        connection = _ShadowConnection(
            active_policies=[active, active],
            policy=policy,
        )
        process_batch = Mock(
            return_value={
                "processed": 1,
                "results": [
                    {"rule_extraction_batch_id": "batch-1"}
                ],
                "failures": [],
            }
        )
        import_loader = Mock(
            return_value=[{"import_id": "import-1"}]
        )

        summary = _run_isolated(
            connection,
            process_batch=process_batch,
            import_loader=import_loader,
        )

        self.assertEqual(summary["batch_id"], "batch-1")
        self.assertEqual(summary["batch_ids"], ["batch-1"])
        self.assertEqual(
            summary["active_policy_before"],
            active,
        )
        self.assertEqual(
            summary["active_policy_after"],
            active,
        )
        process_batch.assert_called_once()
        arguments = process_batch.call_args.kwargs
        self.assertEqual(
            arguments["config_release_id"],
            "rel_charter_extract_2025_v28",
        )
        self.assertEqual(
            arguments["rollout_policy_version"],
            policy["policy_version"],
        )
        self.assertEqual(arguments["prefilter_mode"], "SHADOW")
        self.assertEqual(arguments["prefilter_prompt_version"], "v3")
        self.assertEqual(arguments["prefilter_max_units_per_request"], 32)
        self.assertTrue(arguments["prefilter_repack_enabled"])
        self.assertEqual(
            connection.unlock_params,
            [
                (
                    extraction_worker.EXTRACTION_PENDING_LOCK_NAME,
                )
            ],
        )

    def test_policy_store_loads_policy_by_version(self) -> None:
        from charter_rule_policy_store import load_policy_row

        policy = isolated_shadow_policy(
            eval_run_identity={
                "config_release_id": "rel_charter_extract_2025_v28"
            }
        )
        connection = _ShadowConnection(policy=policy)

        loaded = load_policy_row(
            connection,
            policy["policy_version"],
        )

        self.assertEqual(loaded, policy)
        self.assertIn(
            "WHERE policy_version = %s",
            connection.queries[0][0],
        )
        self.assertEqual(
            connection.queries[0][1],
            (policy["policy_version"],),
        )


if __name__ == "__main__":
    unittest.main()
