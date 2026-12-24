from __future__ import annotations

import hashlib
import importlib.util
import sys
import unittest
from pathlib import Path

from charter_clause_context_shadow_contract import (
    shadow_report_contract_blockers,
)


SCRIPT = Path(__file__).resolve().parents[1] / "charter_clause_context_shadow.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_clause_context_shadow",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def _snapshot(
    *,
    batch_id: str,
    extraction_version: str,
    rules: list[dict],
    advisories: list[dict] | None = None,
    dispositions: dict[str, str] | None = None,
    context_count: int = 0,
    source_units: list[dict] | None = None,
    clause_contexts: list[dict] | None = None,
) -> dict:
    dispositions = dispositions or {
        "rsu_a": "RULE",
        "rsu_b": "NOT_RELEVANT",
    }
    units = source_units or [
        {
            "unit_id": unit_id,
            "doc_id": "charter:doc-1",
            "disposition": disposition,
            "failure_code": "",
        }
        for unit_id, disposition in sorted(dispositions.items())
    ]
    context_ids = (
        [
            str(context.get("context_id") or "")
            for context in clause_contexts or ()
            if str(context.get("context_id") or "")
        ]
        if clause_contexts is not None
        else [
            f"rcc_{index:024x}"
            for index in range(context_count)
        ]
    )
    return {
        "batch_id": batch_id,
        "status": "REVIEW_READY",
        "extraction_version": extraction_version,
        "prompt_version": (
            "v15"
            if extraction_version == "source-unit-v6"
            else "v14"
            if extraction_version == "source-unit-v5"
            else "v13"
        ),
        "schema_key": (
            "m8_rule_extract_units_v9"
            if extraction_version
            in {"source-unit-v5", "source-unit-v6"}
            else "m8_rule_extract_units_v8"
        ),
        "schema_version": "v1",
        "config_release_id": "rel-test",
        "batch_model_id": "deepseek-flash",
        "main_model_ids": ["deepseek-flash"],
        "prefilter_model_ids": [],
        "clause_context_max_input_chars": 12000,
        "model_mode": "REAL_MODEL",
        "quality_mode": "REAL_MODEL",
        "source_snapshot_sha256": "a" * 64,
        "source_units": units,
        "rules": rules,
        "advisories": advisories or [],
        "coverage": {
            "summary": {
                "total_units": len(units),
                "disposed_units": len(units),
                "rule_units": sum(
                    unit.get("disposition") == "RULE"
                    for unit in units
                ),
                "unsupported_units": sum(
                    unit.get("disposition") == "UNSUPPORTED"
                    for unit in units
                ),
            },
            "units": {
                str(unit["unit_id"]): {
                    "disposition": unit.get("disposition"),
                    "failure_code": unit.get("failure_code", ""),
                    "candidate_count": 1
                    if unit.get("disposition") == "RULE"
                    else 0,
                }
                for unit in units
            },
        },
        "checkpoints": {
            "clause_context_ids": context_ids,
            "fallback_context_ids": [],
            "clause_contexts": list(clause_contexts or ()),
            "fallback_contexts": [],
        },
        "metrics": {
            "prefilter_call_count": 0,
            "main_model_call_count": 1,
            "elapsed_seconds": 1.5,
            "actual_cost_micro_usd": 100,
            "estimated_no_prefilter_main_cost_micro_usd": 120,
        },
    }


def _rule(quote: str = "英语专业限招英语语种考生。") -> dict:
    return {
        "rule_type": "SUBJECT_REQUIREMENT",
        "scope_basis": "NAMED_MAJORS",
        "major_names": ["英语"],
        "major_scope_items": [
            {
                "relation": "DIRECT",
                "source_name": "英语",
            }
        ],
        "special_plan_names": [],
        "academic_unit_names": [],
        "applicable_provinces": [],
        "expression": {
            "op": "NEQ",
            "field": "foreign_language",
            "value": "英语",
        },
        "evidence": [
            {
                "source_unit_id": "rsu_a",
                "quote": quote,
                "role": "CONDITION",
            }
        ],
    }


class CharterClauseContextShadowTests(unittest.TestCase):
    def test_compares_v4_and_v5_reports_with_required_metrics(self) -> None:
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[_rule()],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[_rule()],
            context_count=1,
        )
        shadow["metrics"].update(
            {
                "prefilter_call_count": 1,
                "main_model_call_count": 2,
                "elapsed_seconds": 2.0,
                "actual_cost_micro_usd": 140,
                "estimated_no_prefilter_main_cost_micro_usd": 180,
            }
        )
        baseline["metrics"]["prefilter_call_count"] = 1
        baseline["prefilter_model_ids"] = ["deepseek-flash"]
        shadow["prefilter_model_ids"] = ["deepseek-flash"]

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertEqual(
            report["report_version"],
            "complete-clause-context-shadow-v1",
        )
        self.assertEqual(report["baseline_version"], "source-unit-v4")
        self.assertEqual(report["shadow_version"], "source-unit-v5")
        self.assertEqual(report["critical_diffs"], [])
        metrics = report["metrics"]
        self.assertEqual(metrics["shadow_clause_context_count"], 1)
        self.assertEqual(metrics["source_unit_count"], 2)
        self.assertEqual(metrics["prefilter_call_count"], 1)
        self.assertEqual(metrics["main_model_call_count"], 2)
        self.assertEqual(metrics["failure_count"], 0)
        self.assertEqual(metrics["failure_rate"], 0.0)
        self.assertEqual(metrics["elapsed_seconds"], 2.0)
        self.assertEqual(metrics["size_fallback_count"], 0)
        self.assertEqual(metrics["actual_cost_micro_usd"], 140)
        self.assertEqual(metrics["estimated_net_saving_micro_usd"], 40)
        self.assertEqual(len(report["diff_sha256"]), 64)
        self.assertEqual(report["baseline_config_release_id"], "rel-test")
        self.assertEqual(report["shadow_config_release_id"], "rel-test")
        self.assertEqual(
            report["baseline_main_model_ids"],
            ["deepseek-flash"],
        )
        self.assertEqual(
            report["shadow_main_model_ids"],
            ["deepseek-flash"],
        )

    def test_compares_v5_v2_with_v6_v3_context_membership(self) -> None:
        texts = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业：化学类、生物科学类。",
            "2.色觉异常II度（俗称色盲）不能录取的专业：除同轻度色觉异常外，还包括地理科学。",
            "3.不能准确识别颜色者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外，还包括计算机科学与技术。",
        )
        source_units = [
            {
                "unit_id": f"rsu_context_{index}",
                "doc_id": "charter:context-doc",
                "text": text,
                "unit_type": "ARTICLE" if index else "PARAGRAPH",
                "source_section": (
                    "十、体检要求 > （二）患有下列疾病者"
                    if index == 0
                    else f"十、体检要求 > （二）患有下列疾病者 > {index}."
                ),
                "disposition": "RULE",
                "failure_code": "",
            }
            for index, text in enumerate(texts)
        ]
        baseline_contexts = [
            {
                "context_id": "rcc_" + str(index) * 24,
                "grouping_version": "complete-clause-context-v2",
                "grouping_basis": "SINGLETON",
                "members": [{"unit_id": unit["unit_id"]}],
            }
            for index, unit in enumerate(source_units, start=1)
        ]
        shadow_contexts = [
            {
                "context_id": "rcc_" + "9" * 24,
                "grouping_version": "complete-clause-context-v3",
                "grouping_basis": "PARENT_CHILD_ITEMS",
                "members": [
                    {"unit_id": unit["unit_id"]}
                    for unit in source_units
                ],
            }
        ]
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v5",
            rules=[_rule()],
            source_units=source_units,
            clause_contexts=baseline_contexts,
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v6",
            rules=[_rule()],
            source_units=source_units,
            clause_contexts=shadow_contexts,
        )
        shadow["checkpoints"]["fallback_context_ids"] = [
            "rcc_" + "f" * 24
        ]
        shadow["checkpoints"]["fallback_contexts"] = [
            {
                "context_id": "rcc_" + "f" * 24,
                "fallback_reason": "CONTEXT_SIZE_FALLBACK",
            }
        ]
        for snapshot in (baseline, shadow):
            snapshot["source_units"][1]["disposition"] = "UNSUPPORTED"
            snapshot["source_units"][1][
                "failure_code"
            ] = "RULE_MODEL_UNSUPPORTED"
            snapshot["coverage"]["units"][
                "rsu_context_1"
            ].update(
                {
                    "disposition": "UNSUPPORTED",
                    "failure_code": "RULE_MODEL_UNSUPPORTED",
                }
            )

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertEqual(
            report["report_version"],
            "complete-clause-context-shadow-v2",
        )
        self.assertEqual(report["baseline_version"], "source-unit-v5")
        self.assertEqual(report["shadow_version"], "source-unit-v6")
        self.assertEqual(
            report["baseline_clause_context_grouping_version"],
            "complete-clause-context-v2",
        )
        self.assertEqual(
            report["shadow_clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertTrue(report["clause_context_audit"]["valid"])
        self.assertTrue(
            report["baseline_clause_context_audit"]["valid"]
        )
        self.assertEqual(
            report["clause_context_audit"]["contexts"][0][
                "member_unit_ids"
            ],
            [f"rsu_context_{index}" for index in range(4)],
        )
        changes = report["diff"]["context_mapping_changes"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(
            changes[0]["reason"],
            "CONTEXT_COUNT_CHANGED",
        )
        self.assertEqual(
            changes[0]["baseline_context_ids"],
            [context["context_id"] for context in baseline_contexts],
        )
        self.assertEqual(
            changes[0]["shadow_context_ids"],
            [shadow_contexts[0]["context_id"]],
        )
        self.assertEqual(
            changes[0]["baseline_member_unit_ids"],
            [f"rsu_context_{index}" for index in range(4)],
        )
        self.assertEqual(
            changes[0]["shadow_member_unit_ids"],
            [f"rsu_context_{index}" for index in range(4)],
        )
        self.assertIn(
            "CONTEXT_MEMBERSHIP_CHANGED",
            {
                item["kind"] for item in report["critical_diffs"]
            },
        )
        self.assertEqual(
            report["metrics"]["size_fallback_count"],
            1,
        )
        self.assertEqual(
            report["metrics"]["failure_count"],
            1,
        )
        self.assertEqual(
            [
                item["unit_id"]
                for item in report["shadow_failure_units"]
            ],
            ["rsu_context_1"],
        )
        self.assertEqual(
            len(report["shadow_source_unit_coverage"]),
            4,
        )
        self.assertEqual(
            len(report["shadow_rule_inventory"]),
            1,
        )
        inventory_rule = report["shadow_rule_inventory"][0]
        self.assertEqual(
            inventory_rule["major_names"],
            ["英语"],
        )
        self.assertTrue(inventory_rule["evidence"])
        self.assertTrue(inventory_rule["major_scope_items"])
        self.assertEqual(
            shadow_report_contract_blockers(
                report,
                enforce_quality_gates=False,
            ),
            [],
        )

    def test_rejects_mismatched_model_or_config_release(self) -> None:
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[_rule()],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[_rule()],
            context_count=1,
        )
        different_release = dict(
            shadow,
            config_release_id="rel-other",
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_CONFIG_RELEASE_MISMATCH",
        ):
            MODULE.build_clause_context_shadow_report(
                baseline=baseline,
                shadow=different_release,
            )

        different_model = dict(
            shadow,
            main_model_ids=["deepseek-v4-pro"],
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_MODEL_MISMATCH",
        ):
            MODULE.build_clause_context_shadow_report(
                baseline=baseline,
                shadow=different_model,
            )

    def test_rejects_mismatched_prompt_schema_contracts(self) -> None:
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            context_count=1,
        )
        bad_baseline = dict(baseline, prompt_version="v12")
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_PROMPT_SCHEMA_MISMATCH",
        ):
            MODULE.build_clause_context_shadow_report(
                baseline=bad_baseline,
                shadow=shadow,
            )
        bad_shadow = dict(
            shadow,
            schema_key="m8_rule_extract_units_v8",
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_PROMPT_SCHEMA_MISMATCH",
        ):
            MODULE.build_clause_context_shadow_report(
                baseline=baseline,
                shadow=bad_shadow,
            )

    def test_body_keywords_do_not_fake_structured_coverage(self) -> None:
        source_units = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:body-keywords",
                "text": "第十二条提到的招生计划表仅作说明。",
                "unit_type": "PARAGRAPH",
                "source_section": "招生章程",
                "disposition": "NOT_RELEVANT",
                "failure_code": "",
            }
        ]
        contexts = [
            {
                "context_id": "rcc_" + "1" * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [{"unit_id": "rsu_a"}],
            }
        ]
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
            source_units=source_units,
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            source_units=source_units,
            clause_contexts=contexts,
        )

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertEqual(
            report["coverage_categories"],
            ["NO_ARTICLE_NUMBER"],
        )
        self.assertFalse(report["coverage_complete"])

    def test_reports_missing_changed_evidence_and_coverage_differences(self) -> None:
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[_rule()],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[_rule("英语专业仅限英语语种。")],
            dispositions={
                "rsu_a": "RULE",
                "rsu_b": "UNSUPPORTED",
            },
            context_count=1,
        )
        shadow["metrics"]["main_model_call_count"] = 2

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        diff = report["diff"]
        self.assertEqual(len(diff["changed_rules"]), 1)
        self.assertEqual(
            diff["changed_rules"][0]["identity"]["rule_type"],
            "SUBJECT_REQUIREMENT",
        )
        self.assertEqual(len(diff["coverage_changes"]), 1)
        self.assertEqual(
            diff["coverage_changes"][0]["unit_id"],
            "rsu_b",
        )
        self.assertEqual(report["critical_diff_count"], 2)
        self.assertEqual(report["review_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(report["metrics"]["failure_count"], 1)
        self.assertEqual(report["metrics"]["failure_rate"], 0.5)

    def test_identical_advisories_ignore_batch_local_ids(self) -> None:
        advisory = {
            "advisory_id": "00000000-0000-0000-0000-000000000001",
            "source_unit_id": "rsu_a",
            "kind": "HEALTH",
            "condition_text": "色盲",
            "message": "色盲慎报",
            "scope_basis": "NAMED_MAJORS",
            "major_names": ["化学"],
            "audience_field": None,
            "audience_values": [],
            "evidence": [
                {
                    "source_unit_id": "rsu_a",
                    "quote": "色盲慎报",
                    "start_offset": 0,
                    "end_offset": 4,
                    "quote_sha256": "1" * 64,
                    "role": "CONDITION",
                }
            ],
        }
        shadow_advisory = {
            **advisory,
            "advisory_id": (
                "00000000-0000-0000-0000-000000000002"
            ),
        }
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
            advisories=[advisory],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            advisories=[shadow_advisory],
            context_count=1,
        )

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertEqual(report["diff"]["changed_advisories"], [])
        self.assertEqual(report["critical_diffs"], [])

    def test_documents_contexts_and_complete_coverage_categories(self) -> None:
        source_units = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:baoding",
                "text": "13.航空服务艺术与管理专业报考条件",
                "unit_type": "PARAGRAPH",
                "source_section": "报考条件",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_b",
                "doc_id": "charter:baoding",
                "text": "（1）男生身高175厘米～185厘米",
                "unit_type": "ITEM",
                "source_section": "报考条件",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_c",
                "doc_id": "charter:ordinary",
                "text": "第十五条 英语专业限招英语语种考生。",
                "unit_type": "ARTICLE",
                "source_section": "第一章 录取规则 > 第十五条",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_d",
                "doc_id": "charter:table",
                "text": "附件：招生专业目录",
                "unit_type": "TABLE_ROW",
                "source_section": "附件",
                "disposition": "NOT_RELEVANT",
                "failure_code": "",
            },
        ]
        clause_contexts = [
            {
                "context_id": "rcc_" + "1" * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [
                    {"unit_id": "rsu_a"},
                    {"unit_id": "rsu_b"},
                ],
            },
            {
                "context_id": "rcc_" + "2" * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [{"unit_id": "rsu_c"}],
            },
            {
                "context_id": "rcc_" + "3" * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [{"unit_id": "rsu_d"}],
            },
        ]
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
            source_units=[
                {**unit, "disposition": unit["disposition"]}
                for unit in source_units
            ],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            source_units=source_units,
            clause_contexts=clause_contexts,
        )

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertTrue(report["coverage_complete"])
        self.assertEqual(
            set(report["coverage_categories"]),
            set(MODULE.SHADOW_COVERAGE_CATEGORIES),
        )
        audit = report["clause_context_audit"]
        self.assertTrue(audit["mapping_available"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["context_count"], 3)
        self.assertEqual(audit["covered_unit_count"], 4)
        self.assertEqual(audit["contexts"][0]["member_count"], 2)
        self.assertEqual(report["critical_diffs"], [])

    def test_context_mapping_gaps_block_signoff_and_create_critical_diff(
        self,
    ) -> None:
        source_units = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:doc-1",
                "text": "13.报考条件",
                "unit_type": "PARAGRAPH",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_b",
                "doc_id": "charter:doc-1",
                "text": "（1）视力要求",
                "unit_type": "ITEM",
                "disposition": "RULE",
                "failure_code": "",
            },
        ]
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            source_units=source_units,
            clause_contexts=[
                {
                    "context_id": "rcc_" + "1" * 24,
                    "grouping_version": "complete-clause-context-v2",
                    "members": [{"unit_id": "rsu_a"}],
                }
            ],
        )
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
            source_units=source_units,
        )

        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )

        self.assertFalse(report["clause_context_audit"]["valid"])
        self.assertEqual(
            report["clause_context_audit"]["uncovered_unit_ids"],
            ["rsu_b"],
        )
        self.assertEqual(
            report["critical_diffs"][0]["kind"],
            "CONTEXT_COVERAGE_INVALID",
        )
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_SIGNOFF_BLOCKED:"
            "CLAUSE_CONTEXT_COVERAGE_INVALID",
        ):
            MODULE.finalize_clause_context_shadow_review(
                report,
                decisions=[],
                reviewed_by="Francis",
            )

    def test_human_signoff_requires_one_decision_per_critical_diff(
        self,
    ) -> None:
        source_units = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:no-number",
                "text": "13.航空服务艺术与管理专业报考条件",
                "unit_type": "PARAGRAPH",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_b",
                "doc_id": "charter:article",
                "text": "第十五条 英语专业限招英语语种考生。",
                "unit_type": "ARTICLE",
                "source_section": "第一章 > 第十五条",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_c",
                "doc_id": "charter:attachment",
                "text": "附件：招生专业目录",
                "unit_type": "TABLE_ROW",
                "source_section": "附件",
                "disposition": "NOT_RELEVANT",
                "failure_code": "",
            },
        ]
        clause_contexts = [
            {
                "context_id": "rcc_" + str(index) * 24,
                "grouping_version": "complete-clause-context-v2",
                "members": [{"unit_id": unit["unit_id"]}],
            }
            for index, unit in enumerate(source_units, start=1)
        ]
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[_rule()],
            source_units=source_units,
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
            source_units=source_units,
            clause_contexts=clause_contexts,
        )
        report = MODULE.build_clause_context_shadow_report(
            baseline=baseline,
            shadow=shadow,
        )
        diff_id = report["critical_diffs"][0]["diff_id"]

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_DIFF_UNREVIEWED",
        ):
            MODULE.finalize_clause_context_shadow_review(
                report,
                decisions=[],
                reviewed_by="Francis",
            )

        signed = MODULE.finalize_clause_context_shadow_review(
            report,
            decisions=[
                {
                    "diff_id": diff_id,
                    "decision": "RESOLVED",
                    "note": "确认 v5 不抽取该规则，符合预期。",
                }
            ],
            reviewed_by="Francis",
            reviewed_at="2026-12-23T01:00:00+00:00",
        )

        self.assertEqual(report["review_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(signed["review_status"], "PASS")
        self.assertEqual(len(signed["critical_diff_dispositions"]), 1)
        self.assertEqual(
            signed["critical_diff_dispositions"][0]["diff_id"],
            diff_id,
        )

    def test_rejects_snapshots_with_different_source_identity(self) -> None:
        baseline = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000001",
            extraction_version="source-unit-v4",
            rules=[],
        )
        shadow = _snapshot(
            batch_id="00000000-0000-0000-0000-000000000002",
            extraction_version="source-unit-v5",
            rules=[],
        )
        shadow["source_snapshot_sha256"] = "b" * 64

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_SHADOW_SOURCE_MISMATCH",
        ):
            MODULE.build_clause_context_shadow_report(
                baseline=baseline,
                shadow=shadow,
            )

    def test_database_snapshot_rebuilds_all_locked_contexts(self) -> None:
        full_text = "第一条 规则\n（1）条件\n（2）条件"
        article = "第一条 规则"
        item_one = "（1）条件"
        item_two = "（2）条件"
        article_start = full_text.index(article)
        item_one_start = full_text.index(item_one)
        item_two_start = full_text.index(item_two)
        article_sha = hashlib.sha256(article.encode("utf-8")).hexdigest()
        item_one_sha = hashlib.sha256(
            item_one.encode("utf-8")
        ).hexdigest()
        item_two_sha = hashlib.sha256(
            item_two.encode("utf-8")
        ).hexdigest()
        group_id = "rsg_" + "1" * 24
        revision_id = "00000000-0000-0000-0000-000000000010"
        unit_rows = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:doc-1",
                "revision_id": revision_id,
                "clause_group_id": group_id,
                "ordinal": 0,
                "source_section": "第一条",
                "start_offset": article_start,
                "end_offset": article_start + len(article),
                "text_content": article,
                "text_sha256": article_sha,
                "unit_type": "ARTICLE",
                "unit_role": "BODY",
                "disposition": "OUT_OF_V1_SCOPE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_b",
                "doc_id": "charter:doc-1",
                "revision_id": revision_id,
                "clause_group_id": group_id,
                "ordinal": 1,
                "source_section": "第一条",
                "start_offset": item_one_start,
                "end_offset": item_one_start + len(item_one),
                "text_content": item_one,
                "text_sha256": item_one_sha,
                "unit_type": "ITEM",
                "unit_role": "BODY",
                "disposition": "OUT_OF_V1_SCOPE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_c",
                "doc_id": "charter:doc-1",
                "revision_id": revision_id,
                "clause_group_id": group_id,
                "ordinal": 2,
                "source_section": "第一条",
                "start_offset": item_two_start,
                "end_offset": item_two_start + len(item_two),
                "text_content": item_two,
                "text_sha256": item_two_sha,
                "unit_type": "ITEM",
                "unit_role": "BODY",
                "disposition": "OUT_OF_V1_SCOPE",
                "failure_code": "",
            },
        ]
        snapshot = MODULE._database_snapshot(
            batch_row={
                "batch_id": "00000000-0000-0000-0000-000000000020",
                "status": "REVIEW_READY",
                "source_snapshot_sha256": "a" * 64,
                "model_id": "deepseek-flash",
                "prompt_template_version": "v14",
                "response_schema_key": "m8_rule_extract_units_v9",
                "response_schema_version": "v1",
                "rollout_policy_version": "v5-shadow",
                "created_at": None,
                "completed_at": None,
            },
            extraction_version="source-unit-v5",
            unit_rows=unit_rows,
            rule_rows=[],
            advisory_rows=[],
            checkpoint_rows=[],
            observation_context_rows=[],
            call_rows=[],
            revision_text_rows=[
                {
                    "revision_id": revision_id,
                    "text_content": full_text,
                }
            ],
        )

        contexts = snapshot["checkpoints"]["clause_contexts"]
        self.assertEqual(len(contexts), 1)
        self.assertEqual(
            {
                member["unit_id"]
                for member in contexts[0]["members"]
            },
            {"rsu_a", "rsu_b", "rsu_c"},
        )
        audit = MODULE._clause_context_audit(
            snapshot["source_units"],
            contexts,
            [],
        )
        self.assertTrue(audit["mapping_available"])
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["context_count"], 1)
        self.assertEqual(audit["covered_unit_count"], 3)

    def test_v6_database_snapshot_rebuilds_parent_child_v3_context(
        self,
    ) -> None:
        parent = "（二）患有下列疾病者，学校有关专业不予录取"
        item_one = "1.色弱不能录取化学类。"
        item_two = "2.色盲不能录取地理科学。"
        full_text = "\n".join((parent, item_one, item_two))
        parent_start = full_text.index(parent)
        item_one_start = full_text.index(item_one)
        item_two_start = full_text.index(item_two)
        revision_id = "00000000-0000-0000-0000-000000000031"
        unit_rows = [
            {
                "unit_id": unit["unit_id"],
                "doc_id": "charter:v6-context",
                "revision_id": revision_id,
                "clause_group_id": f"rsg_{unit['unit_id']}",
                "ordinal": index,
                "source_section": unit["source_section"],
                "start_offset": unit["start"],
                "end_offset": unit["end"],
                "text_content": unit["text"],
                "text_sha256": hashlib.sha256(
                    unit["text"].encode("utf-8")
                ).hexdigest(),
                "unit_type": unit["unit_type"],
                "unit_role": "BODY",
                "disposition": "RULE",
                "failure_code": "",
            }
            for index, unit in enumerate(
                (
                    {
                        "unit_id": "rsu_parent",
                        "text": parent,
                        "source_section": "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取",
                        "start": parent_start,
                        "end": parent_start + len(parent),
                        "unit_type": "PARAGRAPH",
                    },
                    {
                        "unit_id": "rsu_one",
                        "text": item_one,
                        "source_section": "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取 > 1.",
                        "start": item_one_start,
                        "end": item_one_start + len(item_one),
                        "unit_type": "ARTICLE",
                    },
                    {
                        "unit_id": "rsu_two",
                        "text": item_two,
                        "source_section": "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取 > 2.",
                        "start": item_two_start,
                        "end": item_two_start + len(item_two),
                        "unit_type": "ARTICLE",
                    },
                )
            )
        ]
        snapshot = MODULE._database_snapshot(
            batch_row={
                "batch_id": "00000000-0000-0000-0000-000000000032",
                "status": "REVIEW_READY",
                "source_snapshot_sha256": "a" * 64,
                "model_id": "deepseek-flash",
                "prompt_template_version": "v15",
                "response_schema_key": "m8_rule_extract_units_v9",
                "response_schema_version": "v1",
                "rollout_policy_version": "v6-shadow",
                "clause_context_max_input_chars": 12000,
                "created_at": None,
                "completed_at": None,
            },
            extraction_version="source-unit-v6",
            unit_rows=unit_rows,
            rule_rows=[],
            advisory_rows=[],
            checkpoint_rows=[],
            observation_context_rows=[],
            call_rows=[],
            revision_text_rows=[
                {
                    "revision_id": revision_id,
                    "text_content": full_text,
                }
            ],
        )

        contexts = snapshot["checkpoints"]["clause_contexts"]
        self.assertEqual(
            snapshot["clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertEqual(len(contexts), 1)
        self.assertEqual(
            contexts[0]["grouping_basis"],
            "PARENT_CHILD_ITEMS",
        )
        self.assertEqual(
            [
                member["unit_id"]
                for member in contexts[0]["members"]
            ],
            ["rsu_parent", "rsu_one", "rsu_two"],
        )
        audit = MODULE._clause_context_audit(
            snapshot["source_units"],
            contexts,
            [],
            expected_grouping_version=(
                "complete-clause-context-v3"
            ),
        )
        self.assertTrue(audit["valid"])

    def test_database_snapshot_estimates_prefilter_baseline_from_ledger(
        self,
    ) -> None:
        unit_rows = [
            {
                "unit_id": "rsu_a",
                "doc_id": "charter:doc-1",
                "revision_id": "00000000-0000-0000-0000-000000000010",
                "clause_group_id": "rsg_a",
                "ordinal": 0,
                "source_section": "招生章程",
                "start_offset": 0,
                "end_offset": 6,
                "text_content": "原始条款内容",
                "text_sha256": "a" * 64,
                "unit_type": "PARAGRAPH",
                "unit_role": "BODY",
                "disposition": "RULE",
                "failure_code": "",
            },
            {
                "unit_id": "rsu_b",
                "doc_id": "charter:doc-1",
                "revision_id": "00000000-0000-0000-0000-000000000010",
                "clause_group_id": "rsg_b",
                "ordinal": 1,
                "source_section": "招生章程",
                "start_offset": 7,
                "end_offset": 13,
                "text_content": "无关说明内容",
                "text_sha256": "b" * 64,
                "unit_type": "PARAGRAPH",
                "unit_role": "BODY",
                "disposition": "NOT_RELEVANT",
                "failure_code": "",
            },
        ]
        snapshot = MODULE._database_snapshot(
            batch_row={
                "batch_id": "00000000-0000-0000-0000-000000000020",
                "status": "REVIEW_READY",
                "source_snapshot_sha256": "a" * 64,
                "model_id": "deepseek-flash",
                "prompt_template_version": "v14",
                "response_schema_key": "m8_rule_extract_units_v9",
                "response_schema_version": "v1",
                "rollout_policy_version": "v5-shadow",
                "created_at": None,
                "completed_at": None,
            },
            extraction_version="source-unit-v5",
            unit_rows=unit_rows,
            rule_rows=[],
            advisory_rows=[],
            checkpoint_rows=[],
            observation_context_rows=[],
            prefilter_observation_rows=[
                {
                    "unit_id": "rsu_a",
                    "effective_route": "EXTRACT",
                    "safe_skip_eligible": False,
                },
                {
                    "unit_id": "rsu_b",
                    "effective_route": "SAFE_SKIP",
                    "safe_skip_eligible": True,
                },
            ],
            call_rows=[
                {
                    "config_release_id": "rel-test",
                    "role": "rule_prefilter",
                    "model_id": "deepseek-flash",
                    "call_count": 2,
                    "input_tokens": 500,
                    "output_tokens": 100,
                    "missing_token_count": 0,
                    "actual_cost_micro_usd": 100,
                    "missing_cost_count": 0,
                },
                {
                    "config_release_id": "rel-test",
                    "role": "rule_extract",
                    "model_id": "deepseek-flash",
                    "call_count": 1,
                    "input_tokens": 1000,
                    "output_tokens": 500,
                    "missing_token_count": 0,
                    "actual_cost_micro_usd": 1500,
                    "missing_cost_count": 0,
                },
            ],
            price_rows=[
                {
                    "role": "rule_extract",
                    "model_id": "deepseek-flash",
                    "price_table_version": "price-v1",
                    "input_micro_usd_per_million_tokens": 1_000_000,
                    "output_micro_usd_per_million_tokens": 1_000_000,
                }
            ],
            revision_text_rows=[
                {
                    "revision_id": "00000000-0000-0000-0000-000000000010",
                    "text_content": "原始条款内容\n无关说明内容",
                }
            ],
        )

        metrics = snapshot["metrics"]
        self.assertEqual(metrics["prefilter_call_count"], 2)
        self.assertEqual(metrics["main_model_call_count"], 1)
        self.assertEqual(
            metrics["estimated_no_prefilter_main_cost_micro_usd"],
            3000,
        )
        self.assertEqual(
            metrics["estimated_net_saving_micro_usd"],
            1400,
        )
        self.assertEqual(metrics["cost_estimate_status"], "AVAILABLE")
        self.assertEqual(snapshot["config_release_id"], "rel-test")
        self.assertEqual(
            snapshot["main_model_ids"],
            ["deepseek-flash"],
        )

    def test_database_snapshot_marks_cost_estimate_unavailable_without_prices(
        self,
    ) -> None:
        snapshot = MODULE._database_snapshot(
            batch_row={
                "batch_id": "00000000-0000-0000-0000-000000000020",
                "status": "REVIEW_READY",
                "source_snapshot_sha256": "a" * 64,
                "model_id": "deepseek-flash",
                "prompt_template_version": "v14",
                "response_schema_key": "m8_rule_extract_units_v9",
                "response_schema_version": "v1",
                "rollout_policy_version": "v5-shadow",
                "created_at": None,
                "completed_at": None,
            },
            extraction_version="source-unit-v5",
            unit_rows=[],
            rule_rows=[],
            advisory_rows=[],
            checkpoint_rows=[],
            observation_context_rows=[],
            prefilter_observation_rows=[],
            call_rows=[],
            price_rows=[],
            revision_text_rows=[],
        )

        self.assertIsNone(
            snapshot["metrics"][
                "estimated_no_prefilter_main_cost_micro_usd"
            ]
        )
        self.assertEqual(
            snapshot["metrics"]["cost_estimate_status"],
            "UNAVAILABLE",
        )
