from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "charter_rule_prefilter.py"
)
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_prefilter",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def prefilter_input(
    *,
    unit_id: str = "rsu_000000000000000000000001",
    text: str = "学校地址位于长沙市。",
    unit_role: str = "BODY",
    blocking_cue_kinds: tuple[str, ...] = (),
):
    return MODULE.RulePrefilterUnitInput(
        unit_id=unit_id,
        rule_group_id="rsg_000000000000000000000001",
        section_path="第一章 总则",
        unit_type="ARTICLE",
        unit_role=unit_role,
        text=text,
        text_sha256="a" * 64,
        context_text="",
        blocking_cue_kinds=blocking_cue_kinds,
    )


def prefilter_context_input():
    return MODULE.RulePrefilterClauseContextInput(
        context_id="rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
        grouping_version="complete-clause-context-v2",
        section_path="九、录取原则、规则及要求 > 第十三条 专业要求",
        start=0,
        end=42,
        text="第十三条专业要求\n（1）说明\n（2）条件",
        text_sha256="c" * 64,
        members=(
            MODULE.RulePrefilterClauseContextMemberInput(
                unit_id="rsu_000000000000000000000001",
                state="OPEN",
                start=0,
                end=9,
                relative_start=0,
                relative_end=9,
                unit_type="ARTICLE",
                unit_role="BODY",
                text="第十三条专业要求",
                text_sha256="a" * 64,
                blocking_cue_kinds=(),
            ),
            MODULE.RulePrefilterClauseContextMemberInput(
                unit_id="rsu_000000000000000000000002",
                state="OPEN",
                start=10,
                end=18,
                relative_start=10,
                relative_end=18,
                unit_type="ITEM",
                unit_role="BODY",
                text="（1）说明",
                text_sha256="b" * 64,
                blocking_cue_kinds=(),
            ),
            MODULE.RulePrefilterClauseContextMemberInput(
                unit_id="rsu_000000000000000000000003",
                state="LOCKED",
                start=19,
                end=26,
                relative_start=19,
                relative_end=26,
                unit_type="ITEM",
                unit_role="BODY",
                text="（2）条件",
                text_sha256="d" * 64,
                blocking_cue_kinds=(),
            ),
        ),
    )


class CharterRulePrefilterContractTests(unittest.TestCase):
    def test_v4_uses_graded_hard_cue_routing(self) -> None:
        self.assertTrue(
            MODULE.prefilter_uses_graded_hard_cues(
                prompt_version="v4",
                hard_cue_inventory_version="hard-cues-v5",
            )
        )
        self.assertTrue(
            MODULE.prefilter_uses_graded_hard_cues(
                prompt_version="v5",
                hard_cue_inventory_version="hard-cues-v5",
            )
        )

    def test_context_response_requires_exactly_one_route_per_context(
        self,
    ) -> None:
        context = prefilter_context_input()
        request = MODULE.RulePrefilterBatchRequest(
            request_id="req-context",
            attempt_index=1,
            source_snapshot_sha256="b" * 64,
            school_name="测试大学",
            application_year=2025,
            units=(),
            clause_contexts=(context,),
            prompt_key=MODULE.RULE_PREFILTER_PROMPT_KEY,
            prompt_version=MODULE.RULE_PREFILTER_PROMPT_VERSION_V5,
            schema_key=MODULE.RULE_PREFILTER_SCHEMA_KEY,
            schema_version=MODULE.RULE_PREFILTER_SCHEMA_VERSION_V2,
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        valid = {
            "contexts": [
                {
                    "context_id": context.context_id,
                    "route": "SAFE_SKIP",
                    "confidence": 0.99,
                    "reason_code": "NO_ELIGIBILITY_CONTENT",
                }
            ]
        }

        decisions = MODULE.validate_prefilter_context_response(
            request,
            valid,
        )

        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].context_id, context.context_id)
        self.assertEqual(decisions[0].route, "SAFE_SKIP")
        with self.assertRaisesRegex(
            ValueError,
            "RULE_PREFILTER_CONTEXT_SET_MISMATCH",
        ):
            MODULE.validate_prefilter_context_response(
                request,
                {"contexts": []},
            )
        with self.assertRaisesRegex(
            ValueError,
            "RULE_PREFILTER_CONTEXT_SET_MISMATCH",
        ):
            MODULE.validate_prefilter_context_response(
                request,
                {
                    "contexts": [
                        valid["contexts"][0],
                        valid["contexts"][0],
                    ]
                },
            )

    def test_context_shadow_observes_only_open_members_and_gates_skip(
        self,
    ) -> None:
        context = prefilter_context_input()
        decision = MODULE.RulePrefilterContextDecision(
            context_id=context.context_id,
            route="SAFE_SKIP",
            confidence=0.99,
            reason_code="NO_ELIGIBILITY_CONTENT",
        )

        shadow = MODULE.shadow_prefilter_context_observations(
            context,
            decision,
            prefilter_mode="SHADOW",
        )
        self.assertEqual(
            [item["unit_id"] for item in shadow],
            [
                "rsu_000000000000000000000001",
                "rsu_000000000000000000000002",
            ],
        )
        self.assertTrue(
            all(
                item["clause_context_id"] == context.context_id
                and item["clause_context_grouping_version"]
                == "complete-clause-context-v2"
                and item["clause_context_text_sha256"]
                == context.text_sha256
                and item["effective_route"] == "EXTRACT"
                and item["safe_skip_eligible"]
                for item in shadow
            )
        )
        self.assertTrue(shadow[0]["observed_at"])
        self.assertEqual(
            {item["observed_at"] for item in shadow},
            {shadow[0]["observed_at"]},
        )

        enabled = MODULE.shadow_prefilter_context_observations(
            context,
            decision,
            prefilter_mode="ENABLED",
            prefilter_attestation_id="prefilter-proof",
        )
        self.assertTrue(
            all(
                item["effective_route"] == "SAFE_SKIP"
                and item["prefilter_attestation_id"]
                == "prefilter-proof"
                for item in enabled
            )
        )

        forced = MODULE.shadow_prefilter_context_observations(
            context,
            decision,
            forced_reason="HARD_CUE",
            prefilter_mode="ENABLED",
            prefilter_attestation_id="prefilter-proof",
        )
        self.assertTrue(
            all(
                item["effective_route"] == "EXTRACT"
                and not item["safe_skip_eligible"]
                and item["effective_reason"] == "HARD_CUE"
                for item in forced
            )
        )
        self.assertFalse(
            MODULE.prefilter_uses_graded_hard_cues(
                prompt_version="v2",
                hard_cue_inventory_version="hard-cues-v5",
            )
        )

    def _persisted_prefilter_evidence(
        self,
        *,
        owner_status: str = "SIGNED_OFF",
        model_mode: str = "GOVERNED_MODEL",
    ):
        eval_report = {
            "dataset_version": "golden-prefilter-test",
            "dataset_sha256": "d" * 64,
            "owner_status": owner_status,
            "gate_status": "PASS",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "model_route": "deepseek-v4-pro",
                "release_id": "rel-test",
            },
            "partition_case_counts": {
                "DEBUG": 2,
                "HOLDOUT": 2,
            },
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
            "rollback_drill_status": "PASS",
            "dataset_identity": {
                "prompt_version": "v5",
                "schema_version": "v1",
                "unitization_version": "source-units-v5",
                "hard_cue_inventory_version": "hard-cues-v4",
            },
            "prefilter_identity": {
                "prompt_version": MODULE.RULE_PREFILTER_PROMPT_VERSION,
                "schema_version": MODULE.RULE_PREFILTER_SCHEMA_VERSION,
                "route_version": MODULE.RULE_PREFILTER_ROUTE_VERSION,
            },
            "prefilter": {
                "proposed_safe_skip_count": 3,
                "false_safe_skip_count": 0,
                "missed_rule_count": 0,
                "missed_evidence_count": 0,
                "zero_miss": True,
                "shadow_consistent": True,
            },
        }
        eval_sha = MODULE.sha256_json(eval_report)
        shadow_report = {"diff_sha256": "b" * 64}
        shadow_sha = MODULE.sha256_json(shadow_report)
        eval_row = {
            "eval_attestation_id": "eval-1",
            "report_sha256": eval_sha,
            "dataset_version": "golden-prefilter-test",
            "dataset_sha256": "d" * 64,
            "owner_status": owner_status,
            "gate_status": "PASS",
            "report": eval_report,
        }
        shadow_row = {
            "shadow_review_id": "shadow-1",
            "batch_id": "batch-1",
            "report_sha256": shadow_sha,
            "diff_sha256": "b" * 64,
            "source_snapshot_sha256": "e" * 64,
            "model_mode": model_mode,
            "real_batch": True,
            "review_status": "PASS",
            "critical_diff_dispositions": [],
            "report": shadow_report,
        }

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def execute(self, query, _params=None):
                if "charter_rule_extraction_eval_attestation" in query:
                    return Cursor(eval_row)
                return Cursor(shadow_row)

        return Connection(), eval_row, shadow_row

    def test_prefilter_evidence_requires_signed_golden_and_real_shadow(
        self,
    ) -> None:
        connection, _eval_row, _shadow_row = (
            self._persisted_prefilter_evidence()
        )

        valid = MODULE.verify_persisted_prefilter_evidence(
            connection,
            eval_attestation_id="eval-1",
            shadow_review_id="shadow-1",
            prompt_version=MODULE.RULE_PREFILTER_PROMPT_VERSION,
            schema_version=MODULE.RULE_PREFILTER_SCHEMA_VERSION,
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )

        self.assertEqual(valid["status"], "PASS")
        self.assertEqual(valid["blockers"], [])

        unsigned_connection, _eval, _shadow = (
            self._persisted_prefilter_evidence(
                owner_status="PENDING_SIGNOFF"
            )
        )
        unsigned = MODULE.verify_persisted_prefilter_evidence(
            unsigned_connection,
            eval_attestation_id="eval-1",
            shadow_review_id="shadow-1",
            prompt_version=MODULE.RULE_PREFILTER_PROMPT_VERSION,
            schema_version=MODULE.RULE_PREFILTER_SCHEMA_VERSION,
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(unsigned["status"], "BLOCKED")
        self.assertIn("GOLDEN_SET_NOT_SIGNED", unsigned["blockers"])

        fixture_connection, _eval, _shadow = (
            self._persisted_prefilter_evidence(
                model_mode="SCRIPTED_FIXTURE"
            )
        )
        fixture = MODULE.verify_persisted_prefilter_evidence(
            fixture_connection,
            eval_attestation_id="eval-1",
            shadow_review_id="shadow-1",
            prompt_version=MODULE.RULE_PREFILTER_PROMPT_VERSION,
            schema_version=MODULE.RULE_PREFILTER_SCHEMA_VERSION,
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(fixture["status"], "BLOCKED")
        self.assertIn(
            "CHARTER_RULE_SHADOW_ATTESTATION_MODEL_NOT_REAL",
            fixture["blockers"],
        )

    def test_v5_prefilter_evidence_requires_complete_clause_shadow(
        self,
    ) -> None:
        eval_report = {
            "dataset_version": "charter-rule-extraction-v0.9.0",
            "dataset_sha256": "d" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "config_release_id": "rel-test",
                "configured_model": "deepseek-flash",
            },
            "partition_case_counts": {
                "DEBUG": 2,
                "HOLDOUT": 2,
            },
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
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
            "prefilter_identity": {
                "prompt_version": "v5",
                "schema_version": "v2",
                "route_version": MODULE.RULE_PREFILTER_ROUTE_VERSION,
            },
            "prefilter": {
                "proposed_safe_skip_count": 8,
                "false_safe_skip_count": 0,
                "missed_rule_count": 0,
                "missed_evidence_count": 0,
                "zero_miss": True,
                "shadow_consistent": True,
            },
        }
        shadow_report = {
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
            "source_snapshot_sha256": "e" * 64,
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
                "context_count": 5,
                "source_unit_count": 12,
                "covered_unit_count": 12,
                "uncovered_unit_ids": [],
                "duplicate_assignment_unit_ids": [],
            },
            "metrics": {"failure_count": 0},
            "diff_sha256": "b" * 64,
            "critical_diffs": [{"diff_id": "f" * 64}],
            "critical_diff_count": 1,
            "critical_diff_dispositions": [
                {
                    "diff_id": "f" * 64,
                    "decision": "ACCEPTED",
                    "note": "人工确认可接受",
                    "reviewed_by": "Francis",
                }
            ],
            "review_status": "PASS",
            "reviewed_by": "Francis",
        }
        shadow_report["diff"] = {
            "fixture": "complete-clause-context-shadow"
        }
        shadow_report["diff_sha256"] = MODULE.sha256_json(
            shadow_report["diff"]
        )
        eval_sha = MODULE.sha256_json(eval_report)
        shadow_sha = MODULE.sha256_json(shadow_report)
        eval_row = {
            "eval_attestation_id": "eval-v5",
            "report_sha256": eval_sha,
            "dataset_version": eval_report["dataset_version"],
            "dataset_sha256": "d" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "report": eval_report,
        }
        shadow_row = {
            "shadow_review_id": "shadow-v5",
            "batch_id": "batch-v5",
            "report_sha256": shadow_sha,
            "diff_sha256": shadow_report["diff_sha256"],
            "source_snapshot_sha256": "e" * 64,
            "model_mode": "REAL_MODEL",
            "real_batch": True,
            "review_status": "PASS",
            "critical_diff_dispositions": (
                shadow_report["critical_diff_dispositions"]
            ),
            "report": shadow_report,
        }

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def execute(self, query, _params=None):
                if "charter_rule_extraction_eval_attestation" in query:
                    return Cursor(eval_row)
                return Cursor(shadow_row)

        valid = MODULE.verify_persisted_prefilter_evidence(
            Connection(),
            eval_attestation_id="eval-v5",
            shadow_review_id="shadow-v5",
            prompt_version="v5",
            schema_version="v2",
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(valid["status"], "PASS")
        self.assertEqual(valid["blockers"], [])

        incomplete_report = dict(
            shadow_report,
            coverage_complete=False,
        )
        incomplete_sha = MODULE.sha256_json(incomplete_report)
        incomplete_shadow = {
            **shadow_row,
            "report_sha256": incomplete_sha,
            "report": incomplete_report,
        }

        class IncompleteConnection:
            def execute(self, query, _params=None):
                if "charter_rule_extraction_eval_attestation" in query:
                    return Cursor(eval_row)
                return Cursor(incomplete_shadow)

        incomplete = MODULE.verify_persisted_prefilter_evidence(
            IncompleteConnection(),
            eval_attestation_id="eval-v5",
            shadow_review_id="shadow-v5",
            prompt_version="v5",
            schema_version="v2",
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(incomplete["status"], "BLOCKED")
        self.assertIn(
            "PREFILTER_SHADOW_COVERAGE_INCOMPLETE",
            incomplete["blockers"],
        )

    def test_v6_prefilter_evidence_requires_v3_shadow_and_audits(
        self,
    ) -> None:
        audit = {
            "mapping_available": True,
            "valid": True,
            "context_count": 5,
            "source_unit_count": 12,
            "covered_unit_count": 12,
            "uncovered_unit_ids": [],
            "duplicate_assignment_unit_ids": [],
        }
        eval_report = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.10.1"
            ),
            "dataset_sha256": "d" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "quality_mode": "REAL_MODEL",
            "authoritative_quality": True,
            "model_identity": {
                "config_release_id": "rel-test",
                "configured_model": "deepseek-flash",
            },
            "partition_case_counts": {
                "DEBUG": 30,
                "HOLDOUT": 20,
            },
            "metrics": {
                "high_risk_recall": 1.0,
                "unsafe_scope_expansion_count": 0,
                "unlocatable_evidence_count": 0,
                "unresolved_unit_count": 0,
            },
            "critical_failed_case_ids": [],
            "rollback_drill_status": "PASS",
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
            "prefilter_identity": {
                "prompt_version": "v5",
                "schema_version": "v2",
                "route_version": MODULE.RULE_PREFILTER_ROUTE_VERSION,
            },
            "prefilter": {
                "proposed_safe_skip_count": 8,
                "false_safe_skip_count": 0,
                "missed_rule_count": 0,
                "missed_evidence_count": 0,
                "zero_miss": True,
                "shadow_consistent": True,
            },
        }
        shadow_report = {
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
            "source_snapshot_sha256": "e" * 64,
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
            "baseline_clause_context_audit": audit,
            "clause_context_audit": audit,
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
        shadow_report["diff_sha256"] = MODULE.sha256_json(
            shadow_report["diff"]
        )
        eval_sha = MODULE.sha256_json(eval_report)
        shadow_sha = MODULE.sha256_json(shadow_report)
        eval_row = {
            "eval_attestation_id": "eval-v6",
            "report_sha256": eval_sha,
            "dataset_version": eval_report["dataset_version"],
            "dataset_sha256": "d" * 64,
            "owner_status": "SIGNED_OFF",
            "gate_status": "PASS",
            "report": eval_report,
        }
        shadow_row = {
            "shadow_review_id": "shadow-v6",
            "batch_id": "batch-v6",
            "report_sha256": shadow_sha,
            "diff_sha256": shadow_report["diff_sha256"],
            "source_snapshot_sha256": "e" * 64,
            "model_mode": "REAL_MODEL",
            "real_batch": True,
            "review_status": "PASS",
            "critical_diff_dispositions": (
                shadow_report["critical_diff_dispositions"]
            ),
            "report": shadow_report,
        }

        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class Connection:
            def __init__(self, current_shadow_row):
                self.current_shadow_row = current_shadow_row

            def execute(self, query, _params=None):
                if "charter_rule_extraction_eval_attestation" in query:
                    return Cursor(eval_row)
                return Cursor(self.current_shadow_row)

        valid = MODULE.verify_persisted_prefilter_evidence(
            Connection(shadow_row),
            eval_attestation_id="eval-v6",
            shadow_review_id="shadow-v6",
            prompt_version="v5",
            schema_version="v2",
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(valid["status"], "PASS")
        self.assertEqual(valid["blockers"], [])

        missing_v6_identity = MODULE.verify_persisted_prefilter_evidence(
            Connection(shadow_row),
            eval_attestation_id="eval-v6",
            shadow_review_id="shadow-v6",
            prompt_version="v5",
            schema_version="v2",
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
            extraction_version="source-unit-v5",
        )
        self.assertEqual(
            missing_v6_identity["status"],
            "BLOCKED",
        )
        self.assertIn(
            "PREFILTER_EVAL_EXTRACTION_VERSION_MISMATCH",
            missing_v6_identity["blockers"],
        )

        invalid_baseline_report = dict(
            shadow_report,
            baseline_clause_context_audit={
                **audit,
                "covered_unit_count": 11,
            },
        )
        invalid_baseline_sha = MODULE.sha256_json(
            invalid_baseline_report
        )
        invalid_baseline_row = {
            **shadow_row,
            "report_sha256": invalid_baseline_sha,
            "report": invalid_baseline_report,
        }
        invalid_baseline = (
            MODULE.verify_persisted_prefilter_evidence(
                Connection(invalid_baseline_row),
                eval_attestation_id="eval-v6",
                shadow_review_id="shadow-v6",
                prompt_version="v5",
                schema_version="v2",
                route_version=(
                    MODULE.RULE_PREFILTER_ROUTE_VERSION
                ),
            )
        )
        self.assertEqual(
            invalid_baseline["status"],
            "BLOCKED",
        )
        self.assertIn(
            "PREFILTER_SHADOW_BASELINE_AUDIT_INVALID",
            invalid_baseline["blockers"],
        )

        old_shadow_report = dict(
            shadow_report,
            report_version="complete-clause-context-shadow-v1",
        )
        old_shadow_sha = MODULE.sha256_json(old_shadow_report)
        old_shadow_row = {
            **shadow_row,
            "report_sha256": old_shadow_sha,
            "report": old_shadow_report,
        }
        blocked = MODULE.verify_persisted_prefilter_evidence(
            Connection(old_shadow_row),
            eval_attestation_id="eval-v6",
            shadow_review_id="shadow-v6",
            prompt_version="v5",
            schema_version="v2",
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertTrue(
            any(
                "SHADOW_REPORT_VERSION_INVALID" in item
                for item in blocked["blockers"]
            )
        )

    def test_response_requires_exactly_one_route_per_request_unit(
        self,
    ) -> None:
        request = MODULE.RulePrefilterBatchRequest(
            request_id="req-1",
            attempt_index=1,
            source_snapshot_sha256="b" * 64,
            school_name="测试大学",
            application_year=2025,
            units=(prefilter_input(),),
            prompt_key=MODULE.RULE_PREFILTER_PROMPT_KEY,
            prompt_version=MODULE.RULE_PREFILTER_PROMPT_VERSION,
            schema_key=MODULE.RULE_PREFILTER_SCHEMA_KEY,
            schema_version=MODULE.RULE_PREFILTER_SCHEMA_VERSION,
            route_version=MODULE.RULE_PREFILTER_ROUTE_VERSION,
        )
        valid = {
            "units": [
                {
                    "unit_id": "rsu_000000000000000000000001",
                    "route": "SAFE_SKIP",
                    "confidence": 0.99,
                    "reason_code": "NO_ELIGIBILITY_CONTENT",
                }
            ]
        }

        decisions = MODULE.validate_prefilter_response(request, valid)

        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].route, "SAFE_SKIP")
        with self.assertRaisesRegex(
            ValueError,
            "RULE_PREFILTER_UNIT_SET_MISMATCH",
        ):
            MODULE.validate_prefilter_response(
                request,
                {"units": []},
            )
        with self.assertRaisesRegex(
            ValueError,
            "RULE_PREFILTER_ROUTE_INVALID",
        ):
            MODULE.validate_prefilter_response(
                request,
                {
                    "units": [
                        {
                            "unit_id": "rsu_000000000000000000000001",
                            "route": "RULE",
                            "confidence": 0.99,
                            "reason_code": "BAD",
                        }
                    ]
                },
            )

    def test_deterministic_guards_force_main_extraction(self) -> None:
        cases = (
            (
                prefilter_input(blocking_cue_kinds=("PHYSICAL",)),
                "HARD_CUE",
            ),
            (
                prefilter_input(
                    text="上述专业仅限英语语种考生。",
                ),
                "CONTEXT_DEPENDENCY",
            ),
            (
                prefilter_input(unit_role="MAJOR_LIST"),
                "CONTEXT_DEPENDENCY",
            ),
            (
                prefilter_input(text="艺术类专业按综合成绩录取。"),
                "V1_SCOPE_BOUNDARY",
            ),
            (
                prefilter_input(text="原则上建议色弱考生谨慎报考。"),
                "AMBIGUITY",
            ),
        )
        for unit, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(
                    MODULE.deterministic_force_main_reason(unit),
                    expected,
                )

        self.assertEqual(
            MODULE.deterministic_force_main_reason(
                prefilter_input()
            ),
            "",
        )

    def test_shadow_observation_never_skips_main_extraction(self) -> None:
        unit = prefilter_input()
        decision = MODULE.RulePrefilterDecision(
            unit_id=unit.unit_id,
            route="SAFE_SKIP",
            confidence=0.99,
            reason_code="NO_ELIGIBILITY_CONTENT",
        )

        observation = MODULE.shadow_prefilter_observation(
            unit,
            decision,
            prefilter_mode="SHADOW",
        )

        self.assertEqual(observation["proposed_route"], "SAFE_SKIP")
        self.assertEqual(observation["effective_route"], "EXTRACT")
        self.assertTrue(observation["safe_skip_eligible"])
        self.assertEqual(observation["effective_reason"], "SHADOW_MODE")

    def test_enabled_observation_requires_attestation_for_safe_skip(
        self,
    ) -> None:
        unit = prefilter_input()
        decision = MODULE.RulePrefilterDecision(
            unit_id=unit.unit_id,
            route="SAFE_SKIP",
            confidence=0.99,
            reason_code="NO_ELIGIBILITY_CONTENT",
        )

        enabled = MODULE.shadow_prefilter_observation(
            unit,
            decision,
            prefilter_mode="ENABLED",
            prefilter_attestation_id="chre_prefilter_abc",
        )
        missing_proof = MODULE.shadow_prefilter_observation(
            unit,
            decision,
            prefilter_mode="ENABLED",
        )
        hard = MODULE.shadow_prefilter_observation(
            prefilter_input(blocking_cue_kinds=("PHYSICAL",)),
            decision,
            prefilter_mode="ENABLED",
            prefilter_attestation_id="chre_prefilter_abc",
        )

        self.assertEqual(enabled["effective_route"], "SAFE_SKIP")
        self.assertTrue(enabled["safe_skip_eligible"])
        self.assertEqual(missing_proof["effective_route"], "EXTRACT")
        self.assertEqual(
            missing_proof["effective_reason"],
            "PREFILTER_ATTESTATION_MISSING",
        )
        self.assertEqual(hard["effective_route"], "EXTRACT")
        self.assertEqual(hard["effective_reason"], "HARD_CUE")

    def test_safe_skip_reason_mismatch_downgrades_to_main(self) -> None:
        unit = prefilter_input()
        observation = MODULE.shadow_prefilter_observation(
            unit,
            MODULE.RulePrefilterDecision(
                unit_id=unit.unit_id,
                route="SAFE_SKIP",
                confidence=0.99,
                reason_code="HARD_CUE",
            ),
            prefilter_mode="ENABLED",
            prefilter_attestation_id="chre_prefilter_abc",
        )

        self.assertEqual(
            observation["proposed_route"],
            "SAFE_SKIP",
        )
        self.assertEqual(
            observation["effective_route"],
            "EXTRACT",
        )
        self.assertFalse(observation["safe_skip_eligible"])
        self.assertEqual(
            observation["effective_reason"],
            "PREFILTER_REASON_CODE_MISMATCH",
        )

    def test_activation_validates_prefilter_batch_size(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_PREFILTER_MAX_UNITS_INVALID",
        ):
            MODULE.activate_prefilter_policy(
                "postgresql://unused",
                policy_version="prefilter-invalid-batch",
                prefilter_mode="DISABLED",
                activated_by="prefilter-test",
                prefilter_max_units_per_request=65,
            )

    def test_activation_rejects_unknown_extraction_version(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_PREFILTER_EXTRACTION_VERSION_INVALID",
        ):
            MODULE.activate_prefilter_policy(
                "postgresql://unused",
                policy_version="prefilter-invalid-extraction",
                prefilter_mode="DISABLED",
                activated_by="prefilter-test",
                extraction_version="source-unit-v99",
            )

    def test_low_confidence_and_forced_units_fall_back_to_main(self) -> None:
        low_unit = prefilter_input()
        low = MODULE.shadow_prefilter_observation(
            low_unit,
            MODULE.RulePrefilterDecision(
                unit_id=low_unit.unit_id,
                route="SAFE_SKIP",
                confidence=0.4,
                reason_code="NO_ELIGIBILITY_CONTENT",
            ),
            prefilter_mode="SHADOW",
        )

        self.assertEqual(low["effective_route"], "EXTRACT")
        self.assertFalse(low["safe_skip_eligible"])
        self.assertEqual(low["effective_reason"], "LOW_CONFIDENCE")

        hard_unit = prefilter_input(
            blocking_cue_kinds=("PHYSICAL",)
        )
        hard = MODULE.shadow_prefilter_observation(
            hard_unit,
            None,
            prefilter_mode="SHADOW",
        )
        self.assertEqual(hard["effective_route"], "EXTRACT")
        self.assertFalse(hard["safe_skip_eligible"])
        self.assertEqual(hard["effective_reason"], "HARD_CUE")

    def test_activation_gate_requires_existing_quality_and_zero_miss(
        self,
    ) -> None:
        report = {
            "gate_status": "PASS",
            "dataset_version": "golden-v1",
            "dataset_sha256": "c" * 64,
            "source_snapshot_sha256": "d" * 64,
            "prefilter_identity": {
                "prompt_version": "v1",
                "schema_version": "v1",
                "route_version": "rule-prefilter-deepseek-flash-v1",
            },
            "prefilter": {
                "proposed_safe_skip_count": 3,
                "zero_miss": True,
                "shadow_consistent": True,
                "false_safe_skip_count": 0,
                "missed_rule_count": 0,
                "missed_evidence_count": 0,
            },
        }

        allowed = MODULE.evaluate_prefilter_activation(report)

        self.assertEqual(allowed["status"], "PASS")
        self.assertEqual(allowed["blockers"], [])

        blocked_report = {
            **report,
            "gate_status": "BLOCKED_PENDING_SIGNOFF",
            "prefilter": {
                **report["prefilter"],
                "proposed_safe_skip_count": 3,
                "zero_miss": False,
                "shadow_consistent": False,
                "false_safe_skip_count": 1,
                "missed_rule_count": 1,
                "missed_evidence_count": 1,
            },
        }
        blocked = MODULE.evaluate_prefilter_activation(
            blocked_report
        )

        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual(
            set(blocked["blockers"]),
            {
                "EXTRACTION_QUALITY_GATE_NOT_PASSED",
                "PREFILTER_FALSE_SAFE_SKIP",
                "PREFILTER_HARD_RULE_MISSED",
                "PREFILTER_EVIDENCE_MISSED",
                "PREFILTER_ZERO_MISS_NOT_PROVEN",
                "PREFILTER_SHADOW_NOT_CONSISTENT",
            },
        )


if __name__ == "__main__":
    unittest.main()
