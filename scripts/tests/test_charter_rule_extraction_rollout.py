from __future__ import annotations

import importlib.util
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "charter_rule_extraction_rollout.py"
)
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_extraction_rollout",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterRuleExtractionRolloutTests(unittest.TestCase):
    @staticmethod
    def _sha256_json(value):
        return hashlib.sha256(
            json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def _complete_v5_evidence() -> dict:
        return {
            "evidence_source": "PERSISTED_ATTESTATION",
            "eval_gate_status": "PASS",
            "dataset_owner_status": "SIGNED_OFF",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "config_release_id": "rel-test",
                "main": {
                    "configured_model": "deepseek-flash",
                    "fallback_models": [],
                },
                "prefilter": {
                    "configured_model": "deepseek-flash",
                    "fallback_models": [],
                },
                "observed_models": ["deepseek-flash"],
            },
            "partition_case_counts": {
                "DEBUG": 30,
                "HOLDOUT": 20,
            },
            "high_risk_recall": 1.0,
            "unsafe_scope_expansion_count": 0,
            "unlocatable_evidence_count": 0,
            "unresolved_unit_count": 0,
            "critical_failed_case_ids": [],
            "shadow_review_status": "PASS",
            "shadow_batch_id": (
                "00000000-0000-0000-0000-000000000001"
            ),
            "critical_diff_dispositions": [
                {
                    "diff_id": "f" * 64,
                    "decision": "ACCEPTED",
                    "note": "人工确认差异可接受",
                    "reviewed_by": "Francis",
                }
            ],
            "rollback_drill_status": "PASS",
            "dataset_identity": {
                "extraction_versions": ["source-unit-v5"],
                "prompt_version": "v14",
                "schema_key": "m8_rule_extract_units_v9",
                "schema_version": "v1",
                "unitization_version": "source-units-v5",
                "hard_cue_inventory_version": "hard-cues-v5",
                "prefilter_prompt_version": "v5",
                "prefilter_schema_version": "v2",
                "clause_context_max_input_chars": 12000,
            },
            "policy_prefilter_mode": "ENABLED",
            "policy_prefilter_prompt_version": "v5",
            "policy_prefilter_schema_version": "v2",
            "policy_prefilter_route_version": (
                "rule-prefilter-deepseek-flash-v1"
            ),
            "prefilter_attestation_id": "chre_prefilter_v5",
            "prefilter_activation_status": "PASS",
            "shadow_report_version": (
                "complete-clause-context-shadow-v1"
            ),
            "shadow_baseline_version": "source-unit-v4",
            "shadow_extraction_version": "source-unit-v5",
            "shadow_model_mode": "REAL_MODEL",
            "shadow_baseline_model_mode": "REAL_MODEL",
            "shadow_baseline_quality_mode": "REAL_MODEL",
            "shadow_quality_mode": "REAL_MODEL",
            "shadow_source_snapshot_sha256": "c" * 64,
            "shadow_coverage_complete": True,
            "shadow_coverage_categories": [
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
                "TABLE_OR_ATTACHMENT",
            ],
            "shadow_required_coverage_categories": [
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
                "TABLE_OR_ATTACHMENT",
            ],
            "shadow_baseline_status": "REVIEW_READY",
            "shadow_batch_status": "REVIEW_READY",
            "shadow_baseline_prompt_version": "v13",
            "shadow_baseline_schema_key": (
                "m8_rule_extract_units_v8"
            ),
            "shadow_baseline_schema_version": "v1",
            "shadow_prompt_version": "v14",
            "shadow_schema_key": "m8_rule_extract_units_v9",
            "shadow_schema_version": "v1",
            "shadow_baseline_main_model_ids": ["deepseek-flash"],
            "shadow_main_model_ids": ["deepseek-flash"],
            "shadow_baseline_prefilter_model_ids": [
                "deepseek-flash"
            ],
            "shadow_prefilter_model_ids": ["deepseek-flash"],
            "shadow_baseline_config_release_id": "rel-test",
            "shadow_config_release_id": "rel-test",
            "shadow_clause_context_max_input_chars": 12000,
            "shadow_clause_context_audit": {
                "mapping_available": True,
                "valid": True,
                "context_count": 40,
                "source_unit_count": 80,
                "covered_unit_count": 80,
                "uncovered_unit_ids": [],
                "duplicate_assignment_unit_ids": [],
            },
            "shadow_failure_count": 0,
            "shadow_critical_diff_count": 1,
            "candidate_extraction_version": "source-unit-v5",
            "candidate_prompt_version": "v14",
            "candidate_schema_key": "m8_rule_extract_units_v9",
            "candidate_schema_version": "v1",
            "candidate_unitization_version": "source-units-v5",
            "candidate_hard_cue_inventory_version": "hard-cues-v5",
            "candidate_clause_context_max_input_chars": 12000,
            "candidate_model_id": "deepseek-flash",
            "candidate_config_release_id": "rel-test",
        }

    @classmethod
    def _complete_v6_evidence(cls) -> dict:
        evidence = cls._complete_v5_evidence()
        valid_audit = {
            "mapping_available": True,
            "valid": True,
            "context_count": 40,
            "source_unit_count": 80,
            "covered_unit_count": 80,
            "uncovered_unit_ids": [],
            "duplicate_assignment_unit_ids": [],
        }
        evidence.update(
            {
                "dataset_version": (
                    "charter-rule-extraction-hunan-2025-v0.10.0"
                ),
                "dataset_identity": {
                    "extraction_versions": ["source-unit-v6"],
                    "prompt_version": "v15",
                    "schema_key": "m8_rule_extract_units_v9",
                    "schema_version": "v1",
                    "unitization_version": "source-units-v5",
                    "hard_cue_inventory_version": "hard-cues-v5",
                    "prefilter_prompt_version": "v5",
                    "prefilter_schema_version": "v2",
                    "clause_context_grouping_version": (
                        "complete-clause-context-v3"
                    ),
                    "clause_context_max_input_chars": 12000,
                },
                "shadow_report_version": (
                    "complete-clause-context-shadow-v2"
                ),
                "shadow_baseline_version": "source-unit-v5",
                "shadow_extraction_version": "source-unit-v6",
                "shadow_baseline_prompt_version": "v14",
                "shadow_baseline_schema_key": (
                    "m8_rule_extract_units_v9"
                ),
                "shadow_baseline_schema_version": "v1",
                "shadow_prompt_version": "v15",
                "shadow_baseline_clause_context_grouping_version": (
                    "complete-clause-context-v2"
                ),
                "shadow_clause_context_grouping_version": (
                    "complete-clause-context-v3"
                ),
                "shadow_baseline_clause_context_audit": valid_audit,
                "shadow_clause_context_audit": valid_audit,
                "candidate_extraction_version": "source-unit-v6",
                "candidate_prompt_version": "v15",
                "candidate_clause_context_grouping_version": (
                    "complete-clause-context-v3"
                ),
                "candidate_extraction_skill_sha256": "d" * 64,
            }
        )
        return evidence

    def test_modes_select_versions_without_mutating_historical_batches(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.new_batch_versions("LEGACY"),
            {"formal": "legacy-v1", "shadow": ""},
        )
        self.assertEqual(
            MODULE.new_batch_versions("SHADOW"),
            {"formal": "legacy-v1", "shadow": "source-unit-v3"},
        )
        self.assertEqual(
            MODULE.new_batch_versions("SOURCE_UNIT"),
            {"formal": "source-unit-v3", "shadow": ""},
        )
        with self.assertRaisesRegex(
            ValueError,
            "UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE",
        ):
            MODULE.new_batch_versions("FUTURE")

    def test_activation_accepts_only_registered_source_unit_versions(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_ROLLOUT_EXTRACTION_VERSION_INVALID",
        ):
            MODULE.activate_rollout_policy(
                "postgresql://unused",
                policy_version="rollout-invalid-version",
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v99",
                activated_by="Francis",
                evidence={},
                eval_run_identity={"kind": "TEST"},
                eval_dataset_version="test",
                eval_dataset_sha256="0" * 64,
            )

    def test_activation_gate_requires_signed_shadow_and_rollback_evidence(
        self,
    ) -> None:
        evidence = {
            "evidence_source": "PERSISTED_ATTESTATION",
            "dataset_owner_status": "SIGNED_OFF",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "model_route": "deepseek-v4-pro",
                "release_id": "config-release",
            },
            "partition_case_counts": {
                "DEBUG": 12,
                "HOLDOUT": 6,
            },
            "high_risk_recall": 1.0,
            "unsafe_scope_expansion_count": 0,
            "unlocatable_evidence_count": 0,
            "unresolved_unit_count": 0,
            "critical_failed_case_ids": [],
            "shadow_review_status": "PASS",
            "shadow_batch_id": "00000000-0000-0000-0000-000000000001",
            "critical_diff_dispositions": [],
            "rollback_drill_status": "PASS",
        }

        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=evidence,
        )

        self.assertEqual(decision["status"], "PASS")
        self.assertEqual(decision["blockers"], [])

        unsafe = dict(evidence)
        unsafe["dataset_owner_status"] = "PENDING_SIGNOFF"
        unsafe["high_risk_recall"] = 0.5
        unsafe["unsafe_scope_expansion_count"] = 1
        rejected = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=unsafe,
        )

        self.assertEqual(rejected["status"], "BLOCKED")
        self.assertEqual(
            set(rejected["blockers"]),
            {
                "GOLDEN_SET_NOT_SIGNED",
                "HIGH_RISK_RECALL_INCOMPLETE",
                "UNSAFE_SCOPE_EXPANSION",
            },
        )

    def test_v5_activation_requires_complete_context_and_prefilter_proofs(
        self,
    ) -> None:
        evidence = self._complete_v5_evidence()

        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=evidence,
            extraction_version="source-unit-v5",
        )

        self.assertEqual(decision["status"], "PASS")
        self.assertEqual(decision["blockers"], [])

        missing_category = dict(
            evidence,
            shadow_coverage_categories=[
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
            ],
        )
        blocked_category = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=missing_category,
            extraction_version="source-unit-v5",
        )
        self.assertEqual(blocked_category["status"], "BLOCKED")
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_CATEGORIES_INCOMPLETE",
            blocked_category["blockers"],
        )

        blocked_audit = dict(
            evidence,
            shadow_clause_context_audit={
                **evidence["shadow_clause_context_audit"],
                "covered_unit_count": 79,
            },
        )
        decision_audit = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=blocked_audit,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_CONTEXT_AUDIT_INVALID",
            decision_audit["blockers"],
        )

        blocked_review = dict(
            evidence,
            critical_diff_dispositions=[],
        )
        decision_review = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=blocked_review,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_DIFFS_UNREVIEWED",
            decision_review["blockers"],
        )

        blocked_prefilter = dict(
            evidence,
            prefilter_activation_status="BLOCKED",
        )
        decision_prefilter = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=blocked_prefilter,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_PREFILTER_PROOF_NOT_PASSED",
            decision_prefilter["blockers"],
        )

    def test_v5_activation_rejects_contract_and_model_mismatches(
        self,
    ) -> None:
        evidence = self._complete_v5_evidence()

        limit_mismatch = dict(
            evidence,
            candidate_clause_context_max_input_chars=11999,
        )
        decision_limit = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=limit_mismatch,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_POLICY_INPUT_LIMIT_MISMATCH",
            decision_limit["blockers"],
        )

        prompt_mismatch = dict(
            evidence,
            shadow_prompt_version="v13",
        )
        decision_prompt = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=prompt_mismatch,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_PROMPT_SCHEMA_MISMATCH",
            decision_prompt["blockers"],
        )

        model_mismatch = dict(
            evidence,
            shadow_main_model_ids=["deepseek-v4-pro"],
        )
        decision_model = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=model_mismatch,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_MODEL_MISMATCH",
            decision_model["blockers"],
        )

        release_mismatch = dict(
            evidence,
            shadow_config_release_id="rel-other",
        )
        decision_release = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=release_mismatch,
            extraction_version="source-unit-v5",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_CONFIG_RELEASE_MISMATCH",
            decision_release["blockers"],
        )

    def test_v6_activation_requires_v010_eval_v3_shadow_and_audits(
        self,
    ) -> None:
        evidence = self._complete_v6_evidence()

        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=evidence,
            extraction_version="source-unit-v6",
        )
        self.assertEqual(decision["status"], "PASS")
        self.assertEqual(decision["blockers"], [])

        wrong_dataset = dict(
            evidence,
            dataset_version=(
                "charter-rule-extraction-hunan-2025-v0.9.0"
            ),
        )
        blocked_dataset = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=wrong_dataset,
            extraction_version="source-unit-v6",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_EVAL_DATASET_VERSION_INVALID",
            blocked_dataset["blockers"],
        )

        wrong_shadow_version = dict(
            evidence,
            shadow_report_version=(
                "complete-clause-context-shadow-v1"
            ),
        )
        blocked_shadow_version = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=wrong_shadow_version,
            extraction_version="source-unit-v6",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_REPORT_VERSION_INVALID",
            blocked_shadow_version["blockers"],
        )

        wrong_grouping = dict(
            evidence,
            shadow_clause_context_grouping_version=(
                "complete-clause-context-v2"
            ),
        )
        blocked_grouping = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=wrong_grouping,
            extraction_version="source-unit-v6",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_GROUPING_VERSION_MISMATCH",
            blocked_grouping["blockers"],
        )

        invalid_baseline_audit = dict(
            evidence,
            shadow_baseline_clause_context_audit={
                **evidence["shadow_baseline_clause_context_audit"],
                "covered_unit_count": 79,
            },
        )
        blocked_baseline_audit = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=invalid_baseline_audit,
            extraction_version="source-unit-v6",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SHADOW_BASELINE_AUDIT_INVALID",
            blocked_baseline_audit["blockers"],
        )

        invalid_skill = dict(
            evidence,
            candidate_extraction_skill_sha256="0" * 64,
        )
        blocked_skill = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence=invalid_skill,
            extraction_version="source-unit-v6",
        )
        self.assertIn(
            "COMPLETE_CONTEXT_SKILL_IDENTITY_INVALID",
            blocked_skill["blockers"],
        )

        gate_cases = (
            (
                {"eval_gate_status": "FAILED_QUALITY"},
                "COMPLETE_CONTEXT_EVAL_NOT_PASSED",
            ),
            (
                {"shadow_review_status": "FAIL"},
                "SHADOW_REVIEW_NOT_PASSED",
            ),
            (
                {"prefilter_activation_status": "BLOCKED"},
                "COMPLETE_CONTEXT_PREFILTER_PROOF_NOT_PASSED",
            ),
            (
                {"rollback_drill_status": "FAIL"},
                "ROLLBACK_DRILL_NOT_PASSED",
            ),
        )
        for changes, expected_blocker in gate_cases:
            with self.subTest(expected_blocker=expected_blocker):
                blocked = MODULE.evaluate_activation(
                    mode="SOURCE_UNIT",
                    evidence={**evidence, **changes},
                    extraction_version="source-unit-v6",
                )
                self.assertEqual(blocked["status"], "BLOCKED")
                self.assertIn(
                    expected_blocker,
                    blocked["blockers"],
                )

    def test_v5_policy_activation_rejects_unproven_prefilter(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_COMPLETE_CONTEXT_PREFILTER_NOT_ENABLED",
        ):
            MODULE.activate_rollout_policy(
                "postgresql://unused",
                policy_version="rollout-v5-no-prefilter",
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v5",
                activated_by="Francis",
                evidence={},
                eval_run_identity={"kind": "TEST"},
                eval_dataset_version="v0.9.0",
                eval_dataset_sha256="a" * 64,
                prompt_version="v14",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                model_id="deepseek-flash",
                prefilter_mode="DISABLED",
                clause_context_max_input_chars=12000,
            )

    def test_v6_policy_activation_requires_published_skill_identity(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_COMPLETE_CONTEXT_SKILL_IDENTITY_INVALID",
        ):
            MODULE.activate_rollout_policy(
                "postgresql://unused",
                policy_version="rollout-v6-missing-skill",
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v6",
                activated_by="Francis",
                evidence={},
                eval_run_identity={"kind": "TEST"},
                eval_dataset_version=(
                    "charter-rule-extraction-hunan-2025-v0.10.0"
                ),
                eval_dataset_sha256="a" * 64,
                prompt_version="v15",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                model_id="deepseek-flash",
                extraction_skill_sha256="0" * 64,
                prefilter_mode="ENABLED",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                prefilter_route_version=(
                    "rule-prefilter-deepseek-flash-v1"
                ),
                prefilter_attestation_id="chre_prefilter_v6",
                clause_context_max_input_chars=12000,
            )

    def test_v6_activation_rejects_unpublished_skill_identity(
        self,
    ) -> None:
        evidence = self._complete_v6_evidence()
        evidence["dataset_sha256"] = "a" * 64

        class Cursor:
            def fetchall(self):
                return [{"content_sha256": "e" * 64}]

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, _sql, _params=None):
                return Cursor()

        with (
            patch.object(
                MODULE,
                "validate_prefilter_policy_activation",
                return_value={"status": "PASS", "blockers": []},
            ),
            patch.object(
                MODULE,
                "load_persisted_activation_evidence",
                return_value=evidence,
            ),
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=Connection(),
            ),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "CHARTER_RULE_COMPLETE_CONTEXT_SKILL_IDENTITY_MISMATCH",
            ):
                MODULE.activate_rollout_policy(
                    "postgresql://unused",
                    policy_version="v6-skill-mismatch",
                    mode="SOURCE_UNIT",
                    extraction_version="source-unit-v6",
                    activated_by="Francis",
                    evidence=evidence,
                    eval_run_identity={
                        "eval_attestation_id": "eval-v6",
                        "report_sha256": "b" * 64,
                        "config_release_id": "rel-test",
                    },
                    eval_dataset_version=(
                        "charter-rule-extraction-hunan-2025-v0.10.0"
                    ),
                    eval_dataset_sha256="a" * 64,
                    shadow_batch_id=(
                        "00000000-0000-0000-0000-000000000001"
                    ),
                    shadow_review_sha256="c" * 64,
                    prompt_version="v15",
                    schema_version="v1",
                    unitization_version="source-units-v5",
                    hard_cue_inventory_version="hard-cues-v5",
                    clause_context_max_input_chars=12000,
                    model_id="deepseek-flash",
                    extraction_skill_sha256="d" * 64,
                    prefilter_mode="ENABLED",
                    prefilter_prompt_version="v5",
                    prefilter_schema_version="v2",
                    prefilter_route_version=(
                        "rule-prefilter-deepseek-flash-v1"
                    ),
                    prefilter_attestation_id="chre_prefilter_v6",
                )

    def test_v5_policy_activation_writes_only_after_persisted_gate(
        self,
    ) -> None:
        evidence = self._complete_v5_evidence()
        evidence.update(
            {
                "dataset_version": "charter-rule-extraction-v0.9.0",
                "dataset_sha256": "a" * 64,
            }
        )
        persisted = dict(evidence)

        class Cursor:
            def fetchall(self):
                return [
                    {
                        "policy_version": "current-v4-active",
                        "status": "ACTIVE",
                    }
                ]

        class Connection:
            def __init__(self):
                self.executed = []
                self.commits = 0

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                self.executed.append((sql, params))
                return Cursor()

            def commit(self):
                self.commits += 1

        connection = Connection()
        with (
            patch.object(
                MODULE,
                "validate_prefilter_policy_activation",
                return_value={"status": "PASS", "blockers": []},
            ),
            patch.object(
                MODULE,
                "load_persisted_activation_evidence",
                return_value=persisted,
            ),
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=connection,
            ),
            patch.object(
                MODULE,
                "insert_policy_row",
                return_value={},
            ) as insert_mock,
        ):
            payload = MODULE.activate_rollout_policy(
                "postgresql://unused",
                policy_version="v5-enabled",
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v5",
                activated_by="Francis",
                evidence=evidence,
                eval_run_identity={
                    "eval_attestation_id": "eval-v5",
                    "report_sha256": "b" * 64,
                    "config_release_id": "rel-test",
                },
                eval_dataset_version=(
                    "charter-rule-extraction-v0.9.0"
                ),
                eval_dataset_sha256="a" * 64,
                shadow_batch_id=(
                    "00000000-0000-0000-0000-000000000001"
                ),
                shadow_review_sha256="c" * 64,
                prompt_version="v14",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                clause_context_max_input_chars=12000,
                model_id="deepseek-flash",
                extraction_skill_sha256="d" * 64,
                prefilter_mode="ENABLED",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                prefilter_route_version=(
                    "rule-prefilter-deepseek-flash-v1"
                ),
                prefilter_attestation_id="chre_prefilter_v5",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            )

        self.assertEqual(payload["policy_version"], "v5-enabled")
        self.assertEqual(
            payload["extraction_version"],
            "source-unit-v5",
        )
        self.assertEqual(payload["prefilter_mode"], "ENABLED")
        self.assertEqual(
            payload["predecessor_policy_version"],
            "current-v4-active",
        )
        insert_mock.assert_called_once()
        self.assertEqual(connection.commits, 1)

    def test_v6_policy_activation_writes_only_after_persisted_gate(
        self,
    ) -> None:
        evidence = self._complete_v6_evidence()
        evidence.update(
            {
                "dataset_version": (
                    "charter-rule-extraction-hunan-2025-v0.10.0"
                ),
                "dataset_sha256": "a" * 64,
            }
        )
        persisted = dict(evidence)

        class Cursor:
            def __init__(self, rows=()):
                self.rows = list(rows)

            def fetchall(self):
                return list(self.rows)

        class Connection:
            def __init__(self):
                self.executed = []
                self.commits = 0

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, sql, params=None):
                self.executed.append((sql, params))
                if "rule_extraction_skill_version" in sql:
                    return Cursor(
                        [{"content_sha256": "d" * 64}]
                    )
                return Cursor(
                    [
                        {
                            "policy_version": (
                                "current-v5-active"
                            ),
                            "status": "ACTIVE",
                        }
                    ]
                )

            def commit(self):
                self.commits += 1

        connection = Connection()
        with (
            patch.object(
                MODULE,
                "validate_prefilter_policy_activation",
                return_value={
                    "status": "PASS",
                    "blockers": [],
                },
            ) as prefilter_gate,
            patch.object(
                MODULE,
                "load_persisted_activation_evidence",
                return_value=persisted,
            ),
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=connection,
            ),
            patch.object(
                MODULE,
                "insert_policy_row",
                return_value={},
            ) as insert_mock,
        ):
            payload = MODULE.activate_rollout_policy(
                "postgresql://unused",
                policy_version="v6-enabled",
                mode="SOURCE_UNIT",
                extraction_version="source-unit-v6",
                activated_by="Francis",
                evidence=evidence,
                eval_run_identity={
                    "eval_attestation_id": "eval-v6",
                    "report_sha256": "b" * 64,
                    "config_release_id": "rel-test",
                },
                eval_dataset_version=(
                    "charter-rule-extraction-hunan-2025-v0.10.0"
                ),
                eval_dataset_sha256="a" * 64,
                shadow_batch_id=(
                    "00000000-0000-0000-0000-000000000001"
                ),
                shadow_review_sha256="c" * 64,
                prompt_version="v15",
                schema_version="v1",
                unitization_version="source-units-v5",
                hard_cue_inventory_version="hard-cues-v5",
                clause_context_max_input_chars=12000,
                model_id="deepseek-flash",
                extraction_skill_sha256="d" * 64,
                prefilter_mode="ENABLED",
                prefilter_prompt_version="v5",
                prefilter_schema_version="v2",
                prefilter_route_version=(
                    "rule-prefilter-deepseek-flash-v1"
                ),
                prefilter_attestation_id="chre_prefilter_v6",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            )

        self.assertEqual(payload["policy_version"], "v6-enabled")
        self.assertEqual(
            payload["extraction_version"],
            "source-unit-v6",
        )
        self.assertEqual(payload["prompt_version"], "v15")
        self.assertEqual(payload["schema_version"], "v1")
        self.assertEqual(
            payload["extraction_skill_sha256"],
            "d" * 64,
        )
        self.assertEqual(payload["prefilter_mode"], "ENABLED")
        self.assertEqual(
            payload["predecessor_policy_version"],
            "current-v5-active",
        )
        self.assertEqual(
            prefilter_gate.call_args.kwargs["extraction_version"],
            "source-unit-v6",
        )
        insert_mock.assert_called_once()
        self.assertEqual(connection.commits, 1)

    def test_rollback_is_a_new_legacy_policy_version(self) -> None:
        policy = MODULE.rollback_policy(
            previous_policy_version="rollout-2",
            policy_version="rollout-3",
            activated_by="Francis",
            reason="回退演练",
        )

        self.assertEqual(policy["mode"], "LEGACY")
        self.assertEqual(policy["policy_version"], "rollout-3")
        self.assertEqual(policy["predecessor_policy_version"], "rollout-2")
        self.assertEqual(policy["status"], "ACTIVE")
        self.assertEqual(policy["batch_concurrency"], 1)

    def test_v5_rollback_creates_new_source_unit_v4_policy(self) -> None:
        source_policy = {
            "policy_version": "v4-active-before-v5",
            "mode": "SOURCE_UNIT",
            "extraction_version": "source-unit-v4",
            "prompt_version": "v13",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "batch_concurrency": 4,
            "clause_context_max_input_chars": 12000,
            "model_id": "deepseek-flash",
            "extraction_skill_sha256": "b" * 64,
            "prefilter_mode": "ENABLED",
            "prefilter_prompt_version": "v4",
            "prefilter_schema_version": "v1",
            "prefilter_route_version": (
                "rule-prefilter-deepseek-flash-v1"
            ),
            "prefilter_attestation_id": "chre_prefilter_v4",
            "prefilter_max_units_per_request": 32,
            "prefilter_repack_enabled": True,
        }

        policy = MODULE.rollback_to_source_unit_v4_policy(
            previous_policy_version="v5-active",
            policy_version="rollback-v5-to-v4",
            activated_by="Francis",
            reason="v5 影子或线上异常，切回已证明的 v4",
            source_policy=source_policy,
        )

        self.assertEqual(policy["mode"], "SOURCE_UNIT")
        self.assertEqual(
            policy["extraction_version"],
            "source-unit-v4",
        )
        self.assertEqual(policy["prompt_version"], "v13")
        self.assertEqual(policy["schema_version"], "v1")
        self.assertEqual(policy["prefilter_mode"], "ENABLED")
        self.assertEqual(
            policy["prefilter_attestation_id"],
            "chre_prefilter_v4",
        )
        self.assertEqual(
            policy["predecessor_policy_version"],
            "v5-active",
        )
        self.assertEqual(policy["status"], "ACTIVE")
        self.assertEqual(
            policy["eval_run_identity"]["kind"],
            "ROLLBACK_TO_SOURCE_UNIT_V4",
        )

        safe_default = MODULE.rollback_to_source_unit_v4_policy(
            previous_policy_version="v5-active",
            policy_version="rollback-v5-to-v4-safe",
            activated_by="Francis",
            reason="使用安全默认配置回退 v4",
        )
        self.assertEqual(safe_default["mode"], "SOURCE_UNIT")
        self.assertEqual(
            safe_default["extraction_version"],
            "source-unit-v4",
        )
        self.assertEqual(
            safe_default["prefilter_mode"],
            "DISABLED",
        )

    def test_v6_rollback_creates_new_source_unit_v5_policy(self) -> None:
        source_policy = {
            "policy_version": "v5-active-before-v6",
            "mode": "SOURCE_UNIT",
            "extraction_version": "source-unit-v5",
            "prompt_version": "v14",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "batch_concurrency": 4,
            "clause_context_max_input_chars": 12000,
            "model_id": "deepseek-flash",
            "extraction_skill_sha256": "b" * 64,
            "prefilter_mode": "ENABLED",
            "prefilter_prompt_version": "v5",
            "prefilter_schema_version": "v2",
            "prefilter_route_version": (
                "rule-prefilter-deepseek-flash-v1"
            ),
            "prefilter_attestation_id": "chre_prefilter_v5",
            "prefilter_max_units_per_request": 32,
            "prefilter_repack_enabled": True,
        }

        policy = MODULE.rollback_to_source_unit_v5_policy(
            previous_policy_version="v6-active",
            policy_version="rollback-v6-to-v5",
            activated_by="Francis",
            reason="v6 上下文边界异常，切回已证明的 v5",
            source_policy=source_policy,
        )

        self.assertEqual(policy["mode"], "SOURCE_UNIT")
        self.assertEqual(policy["extraction_version"], "source-unit-v5")
        self.assertEqual(policy["prompt_version"], "v14")
        self.assertEqual(policy["schema_version"], "v1")
        self.assertEqual(policy["prefilter_mode"], "ENABLED")
        self.assertEqual(
            policy["prefilter_attestation_id"],
            "chre_prefilter_v5",
        )
        self.assertEqual(
            policy["predecessor_policy_version"],
            "v6-active",
        )
        self.assertEqual(
            policy["eval_run_identity"]["kind"],
            "ROLLBACK_TO_SOURCE_UNIT_V5",
        )

        safe_default = MODULE.rollback_to_source_unit_v5_policy(
            previous_policy_version="v6-active",
            policy_version="rollback-v6-to-v5-safe",
            activated_by="Francis",
            reason="使用安全默认配置回退 v5",
        )
        self.assertEqual(safe_default["mode"], "SOURCE_UNIT")
        self.assertEqual(
            safe_default["extraction_version"],
            "source-unit-v5",
        )
        self.assertEqual(safe_default["prompt_version"], "v14")
        self.assertEqual(safe_default["prefilter_mode"], "DISABLED")

    def test_activation_persists_batch_concurrency(self) -> None:
        class Cursor:
            def __init__(self, rows=()):
                self.rows = list(rows)

            def fetchall(self):
                return list(self.rows)

        class Connection:
            def __init__(self):
                self.executed = []

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, query, params=None):
                self.executed.append((query, params))
                return Cursor()

            def commit(self):
                return None

        connection = Connection()
        with patch.object(
            MODULE.psycopg,
            "connect",
            return_value=connection,
        ):
            policy = MODULE.activate_rollout_policy(
                "postgresql://test",
                policy_version="rollout-concurrent",
                mode="LEGACY",
                activated_by="Francis",
                evidence={},
                eval_run_identity={"kind": "TEST"},
                eval_dataset_version="test",
                eval_dataset_sha256="0" * 64,
                batch_concurrency=4,
                clause_context_max_input_chars=6400,
            )

        self.assertEqual(policy["batch_concurrency"], 4)
        self.assertEqual(
            policy["clause_context_max_input_chars"],
            6400,
        )
        self.assertEqual(
            connection.executed[-1][1]["batch_concurrency"],
            4,
        )
        self.assertEqual(
            connection.executed[-1][1][
                "clause_context_max_input_chars"
            ],
            6400,
        )

    def test_policy_batch_concurrency_defaults_to_serial_and_validates_range(
        self,
    ) -> None:
        default_selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-default-concurrency",
                "mode": "SOURCE_UNIT",
            }
        )
        concurrent_selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-concurrent",
                "mode": "SOURCE_UNIT",
                "batch_concurrency": 4,
            }
        )

        self.assertEqual(default_selection.batch_concurrency, 1)
        self.assertEqual(concurrent_selection.batch_concurrency, 4)
        for invalid in (0, 9, "four"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(
                    ValueError,
                    "CHARTER_RULE_EXTRACTION_BATCH_CONCURRENCY_INVALID",
                ):
                    MODULE.select_new_batch_version(
                        {
                            "policy_version": "rollout-invalid",
                            "mode": "SOURCE_UNIT",
                            "batch_concurrency": invalid,
                        }
                    )

    def test_policy_clause_context_input_limit_defaults_and_validates(
        self,
    ) -> None:
        default_selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-context-default",
                "mode": "SOURCE_UNIT",
            }
        )
        configured = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-context-configured",
                "mode": "SOURCE_UNIT",
                "clause_context_max_input_chars": 6400,
            }
        )

        self.assertEqual(
            default_selection.clause_context_max_input_chars,
            12000,
        )
        self.assertEqual(
            configured.clause_context_max_input_chars,
            6400,
        )
        for invalid in (0, -1, "large"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(
                    ValueError,
                    "CHARTER_RULE_CLAUSE_CONTEXT_MAX_INPUT_INVALID",
                ):
                    MODULE.select_new_batch_version(
                        {
                            "policy_version": "rollout-context-invalid",
                            "mode": "SOURCE_UNIT",
                            "clause_context_max_input_chars": invalid,
                        }
                    )
        migration = (
            Path(__file__).resolve().parents[2]
            / "migrations"
            / "151_clause_context_input_limit.sql"
        ).read_text(encoding="utf-8")
        self.assertIn(
            f"DEFAULT {MODULE.CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT}",
            migration,
        )

    def test_policy_prefilter_batch_and_repack_defaults_and_validation(
        self,
    ) -> None:
        default_selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-prefilter-default",
                "mode": "SOURCE_UNIT",
            }
        )
        optimized_selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-prefilter-optimized",
                "mode": "SOURCE_UNIT",
                "prefilter_mode": "ENABLED",
                "prefilter_prompt_version": "v2",
                "prefilter_schema_version": "v1",
                "prefilter_route_version": (
                    "rule-prefilter-deepseek-flash-v1"
                ),
                "prefilter_attestation_id": "proof",
                "prefilter_max_units_per_request": 32,
                "prefilter_repack_enabled": True,
            }
        )

        self.assertEqual(
            default_selection.prefilter_max_units_per_request,
            12,
        )
        self.assertFalse(
            default_selection.prefilter_repack_enabled
        )
        self.assertEqual(
            optimized_selection.prefilter_max_units_per_request,
            32,
        )
        self.assertTrue(
            optimized_selection.prefilter_repack_enabled
        )
        for invalid in (0, 65):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(
                    ValueError,
                    "CHARTER_RULE_PREFILTER_MAX_UNITS_INVALID",
                ):
                    MODULE.select_new_batch_version(
                        {
                            "policy_version": "rollout-invalid",
                            "mode": "SOURCE_UNIT",
                            "prefilter_max_units_per_request": (
                                invalid
                            ),
                        }
                    )

    def test_multiple_active_policies_fail_closed(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_AMBIGUOUS",
        ):
            MODULE.select_active_policy(
                [
                    {"policy_version": "rollout-1"},
                    {"policy_version": "rollout-2"},
                ]
            )

    def test_worker_reads_active_shadow_policy_for_new_batches(self) -> None:
        class Connection:
            def execute(self, _query):
                return self

            def fetchall(self):
                return [
                    {
                        "policy_version": "rollout-2",
                        "mode": "SHADOW",
                        "status": "ACTIVE",
                        "batch_concurrency": 4,
                    }
                ]

        selection = MODULE.resolve_worker_policy(
            Connection(),
            requested_policy_version="rollout-2",
        )

        self.assertEqual(selection.policy_version, "rollout-2")
        self.assertEqual(selection.extraction_version, "legacy-v1")
        self.assertEqual(
            selection.shadow_extraction_version,
            "source-unit-v3",
        )
        self.assertEqual(selection.batch_concurrency, 4)

    def test_worker_auto_uses_current_active_policy(self) -> None:
        class Connection:
            def execute(self, _query):
                return self

            def fetchall(self):
                return [
                    {
                        "policy_version": "rollout-auto",
                        "mode": "SOURCE_UNIT",
                        "status": "ACTIVE",
                        "batch_concurrency": 4,
                    }
                ]

        selection = MODULE.resolve_optional_worker_policy(
            Connection()
        )

        self.assertIsNotNone(selection)
        assert selection is not None
        self.assertEqual(selection.policy_version, "rollout-auto")
        self.assertEqual(selection.batch_concurrency, 4)

    def test_worker_keeps_serial_default_without_active_policy(
        self,
    ) -> None:
        class Connection:
            def execute(self, _query):
                return self

            def fetchall(self):
                return []

        self.assertIsNone(
            MODULE.resolve_optional_worker_policy(Connection())
        )

    def test_worker_selection_uses_every_version_recorded_by_policy(
        self,
    ) -> None:
        selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-versioned",
                "mode": "SOURCE_UNIT",
                "extraction_version": "source-unit-v1",
                "prompt_version": "units-prompt-v7",
                "schema_version": "units-schema-v9",
                "unitization_version": "source-units-v11",
                "hard_cue_inventory_version": "hard-cues-v13",
                "batch_concurrency": 4,
            },
            requested_policy_version="rollout-versioned",
        )

        self.assertEqual(selection.extraction_version, "source-unit-v1")
        self.assertEqual(selection.prompt_version, "units-prompt-v7")
        self.assertEqual(selection.schema_version, "units-schema-v9")
        self.assertEqual(selection.unitization_version, "source-units-v11")
        self.assertEqual(
            selection.hard_cue_inventory_version,
            "hard-cues-v13",
        )
        self.assertEqual(selection.batch_concurrency, 4)

    def test_worker_selection_reads_prefilter_shadow_versions(
        self,
    ) -> None:
        selection = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-prefilter",
                "mode": "SOURCE_UNIT",
                "prefilter_mode": "SHADOW",
                "prefilter_prompt_version": "v1",
                "prefilter_schema_version": "v1",
                "prefilter_route_version": (
                    "rule-prefilter-deepseek-flash-v1"
                ),
            },
            requested_policy_version="rollout-prefilter",
        )

        self.assertEqual(selection.prefilter_mode, "SHADOW")
        self.assertEqual(
            selection.prefilter_prompt_version,
            "v1",
        )
        self.assertEqual(
            selection.prefilter_route_version,
            "rule-prefilter-deepseek-flash-v1",
        )
        enabled = MODULE.select_new_batch_version(
            {
                "policy_version": "rollout-enabled",
                "mode": "SOURCE_UNIT",
                "prefilter_mode": "ENABLED",
                "prefilter_prompt_version": "v1",
                "prefilter_schema_version": "v1",
                "prefilter_route_version": (
                    "rule-prefilter-deepseek-flash-v1"
                ),
                "prefilter_attestation_id": "chre_prefilter_test",
            },
            requested_policy_version="rollout-enabled",
        )
        self.assertEqual(enabled.prefilter_mode, "ENABLED")
        self.assertEqual(
            enabled.prefilter_attestation_id,
            "chre_prefilter_test",
        )

    def test_prefilter_policy_rejects_missing_versions(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_PREFILTER_POLICY_VERSION_MISSING",
        ):
            MODULE.select_new_batch_version(
                {
                    "policy_version": "rollout-prefilter-broken",
                    "mode": "SOURCE_UNIT",
                    "prefilter_mode": "SHADOW",
                }
            )

    def test_safe_skip_activation_is_blocked_without_proof(self) -> None:
        with patch.object(
            MODULE,
            "validate_prefilter_policy_activation",
            return_value={
                "status": "BLOCKED",
                "blockers": [
                    "PREFILTER_ATTESTATION_MISSING"
                ],
            },
        ):
            with self.assertRaisesRegex(
                ValueError,
                "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
                "PREFILTER_ATTESTATION_MISSING",
            ):
                MODULE.activate_rollout_policy(
                    "postgresql://test",
                    policy_version="rollout-safe-skip",
                    mode="SOURCE_UNIT",
                    activated_by="Francis",
                    evidence={},
                    eval_run_identity={},
                    eval_dataset_version="dataset",
                    eval_dataset_sha256="a" * 64,
                    prefilter_mode="ENABLED",
                    prefilter_prompt_version="v1",
                    prefilter_schema_version="v1",
                    prefilter_route_version=(
                        "rule-prefilter-deepseek-flash-v1"
                    ),
                )

    def test_activation_rejects_caller_supplied_pass_without_attestation(
        self,
    ) -> None:
        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence={
                "dataset_owner_status": "SIGNED_OFF",
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
                "critical_failed_case_ids": [],
                "shadow_review_status": "PASS",
                "shadow_batch_id": "shadow-batch",
                "rollback_drill_status": "PASS",
            },
        )

        self.assertEqual(decision["status"], "BLOCKED")
        self.assertIn(
            "ACTIVATION_EVIDENCE_NOT_PERSISTED",
            decision["blockers"],
        )

    def test_activation_rejects_fixture_as_authoritative_quality(
        self,
    ) -> None:
        decision = MODULE.evaluate_activation(
            mode="SOURCE_UNIT",
            evidence={
                "evidence_source": "PERSISTED_ATTESTATION",
                "dataset_owner_status": "SIGNED_OFF",
                "eval_gate_status": "PASS",
                "quality_mode": "FIXTURE",
                "authoritative_quality": False,
                "model_identity": {},
                "partition_case_counts": {
                    "DEBUG": 18,
                    "HOLDOUT": 0,
                },
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
                "critical_failed_case_ids": [],
                "shadow_review_status": "PASS",
                "shadow_batch_id": "shadow-batch",
                "critical_diff_dispositions": [],
                "rollback_drill_status": "PASS",
            },
        )

        self.assertEqual(decision["status"], "BLOCKED")
        self.assertEqual(
            set(decision["blockers"]),
            {
                "QUALITY_EVIDENCE_NOT_REAL_MODEL",
                "QUALITY_EVIDENCE_NOT_AUTHORITATIVE",
                "REAL_MODEL_IDENTITY_MISSING",
                "PARTITION_COVERAGE_INCOMPLETE",
            },
        )

    def test_persisted_eval_and_real_shadow_attestations_are_hashed(
        self,
    ) -> None:
        report = {
            "dataset_version": "golden-v2",
            "dataset_sha256": "a" * 64,
            "owner_status": "SIGNED_OFF",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "model_route": "deepseek-v4-pro",
                "release_id": "config-release",
            },
            "partition_case_counts": {
                "DEBUG": 12,
                "HOLDOUT": 6,
            },
            "gate_status": "PASS",
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
            "dataset_identity": {
                "prompt_version": "v1",
                "schema_version": "v1",
                "unitization_version": "source-units-v1",
                "hard_cue_inventory_version": "hard-cues-v1",
            },
        }
        eval_sha = self._sha256_json(report)
        eval_evidence = MODULE.verify_persisted_eval_attestation(
            {
                "eval_attestation_id": "eval-1",
                "report_sha256": eval_sha,
                "dataset_version": "golden-v2",
                "dataset_sha256": "a" * 64,
                "owner_status": "SIGNED_OFF",
                "gate_status": "PASS",
                "report": report,
            },
            {
                "eval_attestation_id": "eval-1",
                "report_sha256": eval_sha,
            },
        )
        self.assertEqual(eval_evidence["dataset_owner_status"], "SIGNED_OFF")
        self.assertEqual(eval_evidence["quality_mode"], "REAL_MODEL")
        self.assertTrue(eval_evidence["authoritative_quality"])

        shadow_report = {
            "batch_kind": "SHADOW",
            "model_mode": "GOVERNED_MODEL",
            "diff_sha256": "b" * 64,
            "critical_diff_dispositions": [],
        }
        shadow_sha = self._sha256_json(shadow_report)
        shadow_evidence = MODULE.verify_persisted_shadow_attestation(
            {
                "shadow_review_id": "shadow-review-1",
                "batch_id": "shadow-batch",
                "report_sha256": shadow_sha,
                "diff_sha256": "b" * 64,
                "model_mode": "GOVERNED_MODEL",
                "real_batch": True,
                "review_status": "PASS",
                "critical_diff_dispositions": [],
                "report": shadow_report,
            },
            shadow_batch_id="shadow-batch",
            shadow_review_sha256=shadow_sha,
        )
        self.assertEqual(shadow_evidence["shadow_review_status"], "PASS")
        self.assertEqual(
            shadow_evidence["evidence_source"],
            "PERSISTED_ATTESTATION",
        )

    def test_v5_shadow_attestation_verifies_signed_complete_report(
        self,
    ) -> None:
        report = {
            "report_version": "complete-clause-context-shadow-v1",
            "baseline_version": "source-unit-v4",
            "shadow_version": "source-unit-v5",
            "baseline_prompt_version": "v13",
            "baseline_schema_key": "m8_rule_extract_units_v8",
            "baseline_schema_version": "v1",
            "shadow_prompt_version": "v14",
            "shadow_schema_key": "m8_rule_extract_units_v9",
            "shadow_schema_version": "v1",
            "baseline_config_release_id": "rel-test",
            "shadow_config_release_id": "rel-test",
            "baseline_main_model_ids": ["deepseek-flash"],
            "shadow_main_model_ids": ["deepseek-flash"],
            "baseline_prefilter_model_ids": ["deepseek-flash"],
            "shadow_prefilter_model_ids": ["deepseek-flash"],
            "shadow_clause_context_max_input_chars": 12000,
            "source_snapshot_sha256": "c" * 64,
            "baseline_model_mode": "REAL_MODEL",
            "baseline_quality_mode": "REAL_MODEL",
            "model_mode": "REAL_MODEL",
            "quality_mode": "REAL_MODEL",
            "baseline_status": "REVIEW_READY",
            "shadow_status": "REVIEW_READY",
            "coverage_complete": True,
            "coverage_categories": [
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
                "TABLE_OR_ATTACHMENT",
            ],
            "required_coverage_categories": [
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
                "TABLE_OR_ATTACHMENT",
            ],
            "clause_context_audit": {
                "mapping_available": True,
                "valid": True,
                "context_count": 12,
                "source_unit_count": 20,
                "covered_unit_count": 20,
            },
            "metrics": {"failure_count": 0},
            "diff_sha256": "d" * 64,
            "critical_diffs": [{"diff_id": "e" * 64}],
            "critical_diff_count": 1,
            "critical_diff_dispositions": [
                {
                    "diff_id": "e" * 64,
                    "decision": "RESOLVED",
                    "note": "人工确认修复",
                    "reviewed_by": "Francis",
                }
            ],
            "review_status": "PASS",
            "reviewed_by": "Francis",
        }
        report["diff"] = {
            "fixture": "complete-clause-context-shadow"
        }
        report["diff_sha256"] = self._sha256_json(report["diff"])
        report_sha = self._sha256_json(report)

        evidence = MODULE.verify_persisted_shadow_attestation(
            {
                "shadow_review_id": "shadow-v5",
                "batch_id": "shadow-batch",
                "report_sha256": report_sha,
                "diff_sha256": report["diff_sha256"],
                "source_snapshot_sha256": "c" * 64,
                "model_mode": "REAL_MODEL",
                "real_batch": True,
                "review_status": "PASS",
                "critical_diff_dispositions": (
                    report["critical_diff_dispositions"]
                ),
                "report": report,
            },
            shadow_batch_id="shadow-batch",
            shadow_review_sha256=report_sha,
        )

        self.assertEqual(
            evidence["shadow_report_version"],
            "complete-clause-context-shadow-v1",
        )
        self.assertTrue(evidence["shadow_coverage_complete"])
        self.assertTrue(
            evidence["shadow_clause_context_audit"]["valid"]
        )
        self.assertEqual(
            evidence["shadow_main_model_ids"],
            ["deepseek-flash"],
        )
        self.assertEqual(
            evidence["shadow_config_release_id"],
            "rel-test",
        )
        self.assertEqual(
            evidence["shadow_clause_context_max_input_chars"],
            12000,
        )

        mismatched_report = dict(
            report,
            shadow_main_model_ids=["deepseek-v4-pro"],
        )
        mismatched_sha = self._sha256_json(mismatched_report)
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_ATTESTATION:.*MODEL_MISMATCH",
        ):
            MODULE.verify_persisted_shadow_attestation(
                {
                    "shadow_review_id": "shadow-v5",
                    "batch_id": "shadow-batch",
                    "report_sha256": mismatched_sha,
                    "diff_sha256": report["diff_sha256"],
                    "source_snapshot_sha256": "c" * 64,
                    "model_mode": "REAL_MODEL",
                    "real_batch": True,
                    "review_status": "PASS",
                    "critical_diff_dispositions": (
                        report["critical_diff_dispositions"]
                    ),
                    "report": mismatched_report,
                },
                shadow_batch_id="shadow-batch",
                shadow_review_sha256=mismatched_sha,
            )

    def test_v6_shadow_attestation_verifies_v2_grouping_and_audits(
        self,
    ) -> None:
        audit = {
            "mapping_available": True,
            "valid": True,
            "context_count": 12,
            "source_unit_count": 20,
            "covered_unit_count": 20,
            "uncovered_unit_ids": [],
            "duplicate_assignment_unit_ids": [],
        }
        report = {
            "report_version": "complete-clause-context-shadow-v2",
            "baseline_version": "source-unit-v5",
            "shadow_version": "source-unit-v6",
            "baseline_prompt_version": "v14",
            "baseline_schema_key": "m8_rule_extract_units_v9",
            "baseline_schema_version": "v1",
            "shadow_prompt_version": "v15",
            "shadow_schema_key": "m8_rule_extract_units_v9",
            "shadow_schema_version": "v1",
            "baseline_clause_context_grouping_version": (
                "complete-clause-context-v2"
            ),
            "shadow_clause_context_grouping_version": (
                "complete-clause-context-v3"
            ),
            "baseline_config_release_id": "rel-test",
            "shadow_config_release_id": "rel-test",
            "baseline_main_model_ids": ["deepseek-flash"],
            "shadow_main_model_ids": ["deepseek-flash"],
            "baseline_prefilter_model_ids": ["deepseek-flash"],
            "shadow_prefilter_model_ids": ["deepseek-flash"],
            "shadow_clause_context_max_input_chars": 12000,
            "source_snapshot_sha256": "c" * 64,
            "baseline_model_mode": "REAL_MODEL",
            "baseline_quality_mode": "REAL_MODEL",
            "model_mode": "REAL_MODEL",
            "quality_mode": "REAL_MODEL",
            "baseline_status": "REVIEW_READY",
            "shadow_status": "REVIEW_READY",
            "coverage_complete": True,
            "coverage_categories": [
                "NO_ARTICLE_NUMBER",
                "ARTICLE_NUMBERED",
                "TABLE_OR_ATTACHMENT",
            ],
            "clause_context_audit": audit,
            "baseline_clause_context_audit": audit,
            "metrics": {"failure_count": 0},
            "diff": {"context_mapping_changes": []},
            "critical_diffs": [
                {
                    "diff_id": "f" * 64,
                    "kind": "CONTEXT_MEMBERSHIP_CHANGED",
                }
            ],
            "critical_diff_count": 1,
            "critical_diff_dispositions": [
                {
                    "diff_id": "f" * 64,
                    "decision": "ACCEPTED",
                    "note": "人工确认父子上下文差异",
                    "reviewed_by": "Francis",
                }
            ],
            "review_status": "PASS",
            "reviewed_by": "Francis",
        }
        report["diff_sha256"] = self._sha256_json(report["diff"])
        report_sha = self._sha256_json(report)

        evidence = MODULE.verify_persisted_shadow_attestation(
            {
                "shadow_review_id": "shadow-v6",
                "batch_id": "shadow-batch",
                "report_sha256": report_sha,
                "diff_sha256": report["diff_sha256"],
                "source_snapshot_sha256": "c" * 64,
                "model_mode": "REAL_MODEL",
                "real_batch": True,
                "review_status": "PASS",
                "critical_diff_dispositions": (
                    report["critical_diff_dispositions"]
                ),
                "report": report,
            },
            shadow_batch_id="shadow-batch",
            shadow_review_sha256=report_sha,
        )

        self.assertEqual(
            evidence["shadow_report_version"],
            "complete-clause-context-shadow-v2",
        )
        self.assertEqual(
            evidence[
                "shadow_baseline_clause_context_grouping_version"
            ],
            "complete-clause-context-v2",
        )
        self.assertEqual(
            evidence["shadow_clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertTrue(
            evidence["shadow_baseline_clause_context_audit"]["valid"]
        )


if __name__ == "__main__":
    unittest.main()
