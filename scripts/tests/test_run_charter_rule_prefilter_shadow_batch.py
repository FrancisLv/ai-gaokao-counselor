from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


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
        self.assertTrue(selection.prefilter_repack_enabled)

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


if __name__ == "__main__":
    unittest.main()
