from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "charter_rule_extraction_eval.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_extraction_eval",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

from charter_rule_prefilter import (  # noqa: E402
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION,
    evaluate_prefilter_activation,
)

DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.2.0-draft"
)
DATASET_V03 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.3.0-draft"
)
DATASET_V04 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.4.0-draft"
)
DATASET_V05 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.0-draft"
)
DATASET_V051 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.1-draft"
)
DATASET_V051_SIGNED = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.1"
)
DATASET_V06 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.6.0"
)
DATASET_V07 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.7.0"
)
DATASET_V07_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.7.0-draft"
)
DATASET_V08 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.8.0"
)
DATASET_V08_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.8.0-draft"
)
DATASET_V09 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.9.0"
)
DATASET_V010_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.10.0-draft"
)
DATASET_V0101_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.10.1-draft"
)
DATASET_V0101 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.10.1"
)
SHADOW_SCRIPT = ROOT / "scripts" / "charter_rule_extraction_shadow.py"
SHADOW_SNAPSHOT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-shadow-xiangtan-2025-v0.1.0"
    / "snapshot.json"
)


class AlwaysSafeSkip:
    def prefilter_units(self, request):
        return {
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "route": "SAFE_SKIP",
                    "confidence": 0.99,
                    "reason_code": "NO_ELIGIBILITY_CONTENT",
                }
                for unit in request.units
            ]
        }


class CharterRuleExtractionEvalDatasetTests(unittest.TestCase):
    @staticmethod
    def _prefilter_policy():
        return {
            "prefilter_mode": "SHADOW",
            "prefilter_prompt_version": (
                RULE_PREFILTER_PROMPT_VERSION
            ),
            "prefilter_schema_version": (
                RULE_PREFILTER_SCHEMA_VERSION
            ),
            "prefilter_route_version": (
                RULE_PREFILTER_ROUTE_VERSION
            ),
        }

    def test_checked_in_dataset_is_immutable_and_has_required_coverage(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)

        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        tags = {
            tag
            for case in dataset.cases
            for tag in case.get("tags", [])
        }
        self.assertTrue(
            set(dataset.manifest["required_coverage_tags"]) <= tags
        )
        self.assertEqual(
            dataset.manifest["case_count"],
            len(dataset.cases),
        )

    def test_fixture_evaluation_reports_rule_quality_and_blocks_unsigned_gate(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)

        report = MODULE.evaluate_dataset(dataset)

        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["hard_precision"], 1.0)
        self.assertEqual(report["metrics"]["scope_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["evidence_span_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["high_risk_recall"], 1.0)
        self.assertIn("OTHER_HARD", report["metrics_by_rule_type"])
        self.assertIn(
            "PHYSICAL_RESTRICTION",
            report["metrics_by_rule_type"],
        )
        self.assertIn("TXT", report["metrics_by_document_format"])
        self.assertIn("HTML", report["metrics_by_document_format"])
        self.assertEqual(
            report["partition_case_counts"],
            {"DEBUG": len(dataset.cases)},
        )
        self.assertEqual(report["gate_status"], "BLOCKED_PENDING_SIGNOFF")
        self.assertEqual(report["failed_case_ids"], [])

    def test_v03_golden_rejects_llm_color_blind_misread_with_deterministic_rule(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V03)
        case = next(
            item
            for item in dataset.cases
            if item["case_id"]
            == "rule-019-color-discrimination-vs-color-blind"
        )
        self.assertEqual(
            case["extraction_version"],
            "source-unit-v3",
        )
        self.assertEqual(case["prompt_version"], "v5")

        report = MODULE.evaluate_dataset(dataset)

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(
            report["metrics"]["evidence_span_accuracy"],
            1.0,
        )
        case_result = next(
            item
            for item in report["case_results"]
            if item["case_id"] == case["case_id"]
        )
        self.assertEqual(case_result["failures"], [])
        self.assertEqual(case_result["matched_count"], 1)
        self.assertEqual(case_result["predicted_count"], 1)

    def test_v04_golden_uses_current_contract_and_balanced_partitions(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V04)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.4.0-draft",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertEqual(manifest["extraction_versions"], ["source-unit-v3"])
        self.assertEqual(manifest["prompt_version"], "v5")
        self.assertEqual(manifest["schema_version"], "v1")
        self.assertEqual(
            manifest["unitization_version"],
            "source-units-v5",
        )
        self.assertEqual(
            manifest["hard_cue_inventory_version"],
            "hard-cues-v4",
        )
        self.assertEqual(manifest["case_count"], 22)
        self.assertEqual(
            set(manifest["case_partitions"].values()),
            {"DEBUG", "HOLDOUT"},
        )
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in manifest["case_partitions"].values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 15, "HOLDOUT": 7},
        )
        self.assertTrue(
            all(
                case.get("extraction_version") in (None, "source-unit-v3")
                for case in dataset.cases
            )
        )
        partition_by_case = manifest["case_partitions"]
        for partition in ("DEBUG", "HOLDOUT"):
            tags = {
                tag
                for case in dataset.cases
                if partition_by_case.get(case["case_id"]) == partition
                for tag in case.get("tags", [])
            }
            self.assertTrue(
                {
                    "prefilter_safe_skip_candidate",
                    "prefilter_hard_cue_protection",
                    "prefilter_advisory_protection",
                }
                & tags
            )

    def test_v04_fixture_evaluation_proves_prefilter_zero_miss(
        self,
    ) -> None:
        seen_texts: list[str] = []

        class MarkerPrefilter:
            def prefilter_units(self, request):
                seen_texts.extend(unit.text for unit in request.units)
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "route": (
                                "SAFE_SKIP"
                                if "食堂" in unit.text
                                else "EXTRACT"
                            ),
                            "confidence": 0.99,
                            "reason_code": (
                                "NO_ELIGIBILITY_CONTENT"
                                if "食堂" in unit.text
                                else "ELIGIBILITY_CONTENT"
                            ),
                        }
                        for unit in request.units
                    ]
                }

        dataset = MODULE.load_dataset(DATASET_V04)

        report = MODULE.evaluate_dataset(
            dataset,
            prefilter_model_factory=lambda _case: MarkerPrefilter(),
            prefilter_policy=self._prefilter_policy(),
        )

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["hard_precision"], 1.0)
        self.assertEqual(report["metrics"]["high_risk_recall"], 1.0)
        self.assertEqual(report["gate_status"], "BLOCKED_PENDING_SIGNOFF")
        self.assertGreater(
            report["prefilter"]["proposed_safe_skip_count"],
            0,
        )
        self.assertTrue(report["prefilter"]["zero_miss"])
        self.assertTrue(report["prefilter"]["shadow_consistent"])
        self.assertTrue(
            any("食堂" in text for text in seen_texts)
        )
        self.assertTrue(
            any("英语授课" in text for text in seen_texts)
        )
        self.assertFalse(
            any("色盲" in text for text in seen_texts)
        )

    def test_v05_golden_is_school_level_and_plan_independent(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V05)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.5.0-draft",
        )
        self.assertEqual(
            manifest["evaluation_stage"],
            "SCHOOL_LEVEL_RULE_EXTRACTION",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertEqual(manifest["extraction_versions"], ["source-unit-v3"])
        self.assertEqual(manifest["case_count"], 21)
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in manifest["case_partitions"].values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 14, "HOLDOUT": 7},
        )
        self.assertNotIn(
            "code_collision",
            manifest["required_coverage_tags"],
        )
        for case in dataset.cases:
            self.assertTrue(
                {"categories", "provinces", "batches", "plan_rows"}.isdisjoint(
                    case
                )
            )
            for rule in case.get("expected_rules") or ():
                self.assertNotIn("expected_offers", rule)
                self.assertNotIn("expected_scope_status", rule)

    def test_v05_fixture_evaluation_has_no_plan_in_model_requests(
        self,
    ) -> None:
        seen_rule_requests = []
        seen_prefilter_units = []

        class CapturingRuleModel:
            def __init__(self, script):
                self.inner = MODULE.ScriptedSourceUnitModel(script)

            def extract_units(self, request):
                seen_rule_requests.append(request)
                return self.inner.extract_units(request)

        class MarkerPrefilter:
            def prefilter_units(self, request):
                seen_prefilter_units.extend(request.units)
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "route": (
                                "SAFE_SKIP"
                                if "食堂" in unit.text
                                else "EXTRACT"
                            ),
                            "confidence": 0.99,
                            "reason_code": (
                                "NO_ELIGIBILITY_CONTENT"
                                if "食堂" in unit.text
                                else "ELIGIBILITY_CONTENT"
                            ),
                        }
                        for unit in request.units
                    ]
                }

        dataset = MODULE.load_dataset(DATASET_V05)
        report = MODULE.evaluate_dataset(
            dataset,
            rule_model_factory=lambda case: CapturingRuleModel(
                case.get("scripted_model_responses") or {}
            ),
            prefilter_model_factory=lambda _case: MarkerPrefilter(),
            prefilter_policy=self._prefilter_policy(),
        )

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["hard_precision"], 1.0)
        self.assertEqual(report["metrics"]["high_risk_recall"], 1.0)
        self.assertEqual(
            report["evaluation_stage"],
            "SCHOOL_LEVEL_RULE_EXTRACTION",
        )
        self.assertFalse(report["plan_binding_evaluated"])
        self.assertEqual(report["scope_metric_basis"], "SOURCE_SCOPE")
        self.assertTrue(report["prefilter"]["zero_miss"])
        self.assertTrue(seen_rule_requests)
        self.assertTrue(
            all(
                request.candidate_plan_text == ""
                for request in seen_rule_requests
            )
        )
        self.assertTrue(
            all(
                "physical_exam.color_vision" in request.profile_fields
                and "single_subject_scores.英语"
                in request.profile_fields
                for request in seen_rule_requests
            )
        )
        self.assertTrue(seen_prefilter_units)
        self.assertTrue(
            all(
                not hasattr(unit, "category")
                and not hasattr(unit, "plan_rows")
                for unit in seen_prefilter_units
            )
        )

    def test_v05_loader_rejects_plan_bound_inputs(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V05)
        leaked_cases = [dict(case) for case in dataset.cases]
        leaked_cases[0]["plan_rows"] = [
            {
                "province": "湖南",
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "11",
                "major_name": "英语",
            }
        ]
        cases_bytes = (
            "\n".join(
                json.dumps(
                    case,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                for case in leaked_cases
            )
            + "\n"
        ).encode("utf-8")
        manifest = dict(dataset.manifest)
        manifest["cases_sha256"] = hashlib.sha256(
            cases_bytes
        ).hexdigest()
        manifest["dataset_sha256"] = MODULE.expected_dataset_sha256(
            manifest
        )

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "cases.jsonl").write_bytes(cases_bytes)
            (target / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "CHARTER_RULE_GOLDEN_MAPPING_INPUT_FORBIDDEN",
            ):
                MODULE.load_dataset(target)

    def test_v051_aligns_rule_types_and_approved_review_corrections(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V051)
        by_id = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.5.1-draft",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(len(dataset.cases), 21)

        rule_007 = by_id["rule-007-unscoped-all"]
        self.assertEqual(
            rule_007["expected_rules"][0]["rule_type"],
            "GENDER_RESTRICTION",
        )
        self.assertEqual(
            rule_007["expected_rules"][0]["expected_evidence"][0][
                "role"
            ],
            "CONDITION",
        )
        self.assertNotIn(
            "不符合者",
            rule_007["scripted_model_responses"]["units"],
        )

        rule_012 = by_id["rule-012-gender-graduate-advisory"]
        dispositions = {
            item["text_contains"]: item["disposition"]
            for item in rule_012["expected_units"]
        }
        self.assertEqual(dispositions["男生身高"], "ADVISORY")
        self.assertEqual(dispositions["往届生"], "NOT_RELEVANT")

        rule_013 = by_id["rule-013-special-plan"]
        self.assertEqual(
            rule_013["expected_rules"][0]["scope_basis"],
            "NAMED_MAJORS",
        )
        self.assertEqual(
            rule_013["expected_rules"][0]["rule_type"],
            "SUBJECT_REQUIREMENT",
        )

        expected_types = {
            "foreign_language": "SUBJECT_REQUIREMENT",
            "gender": "GENDER_RESTRICTION",
        }
        for case in dataset.cases:
            for rule in case.get("expected_rules") or ():
                expression = rule["normalized_expression"]
                field = str(
                    expression.get("field")
                    or (expression.get("child") or {}).get(
                        "field"
                    )
                    or ""
                )
                expected_type = expected_types.get(field)
                if field.startswith("single_subject_scores."):
                    expected_type = "SINGLE_SUBJECT_MIN"
                elif field.startswith("physical_exam."):
                    expected_type = "PHYSICAL_RESTRICTION"
                if expected_type is not None:
                    self.assertEqual(
                        rule["rule_type"],
                        expected_type,
                        msg=case["case_id"],
                    )

    def test_v051_fixture_evaluation_passes_with_consistent_labels(
        self,
    ) -> None:
        class MarkerPrefilter:
            def prefilter_units(self, request):
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "route": (
                                "SAFE_SKIP"
                                if "食堂" in unit.text
                                else "EXTRACT"
                            ),
                            "confidence": 0.99,
                            "reason_code": (
                                "NO_ELIGIBILITY_CONTENT"
                                if "食堂" in unit.text
                                else "ELIGIBILITY_CONTENT"
                            ),
                        }
                        for unit in request.units
                    ]
                }

        dataset = MODULE.load_dataset(DATASET_V051)
        report = MODULE.evaluate_dataset(
            dataset,
            prefilter_model_factory=lambda _case: MarkerPrefilter(),
            prefilter_policy=self._prefilter_policy(),
        )

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["hard_precision"], 1.0)
        self.assertEqual(report["metrics"]["high_risk_recall"], 1.0)
        self.assertTrue(report["prefilter"]["zero_miss"])
        self.assertEqual(
            report["gate_status"],
            "BLOCKED_PENDING_SIGNOFF",
        )

    def test_v051_signed_dataset_remains_unchanged(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V051_SIGNED)

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.5.1",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(
            dataset.cases_sha256,
            "956ce2a8a9a38c56db3503668a1d165fff9c2ad5b9f1d3f871a619d8f810d395",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "97407d4f4ede15fb85c4f60275c015683d60ee61583d09c6ac47d28a4d4f497e",
        )

    def test_v06_signed_dataset_declares_prefilter_v3_identity_and_coverage(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V06)
        manifest = dataset.manifest
        cases_by_id = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.6.0",
        )
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertTrue(manifest.get("signed_off_at"))
        self.assertTrue(manifest["immutable"])
        self.assertEqual(
            dataset.cases_sha256,
            "e3ece21e6a988e132f539b758fb216649e2f3e1d0a35549a194e2e2b6d15a4d0",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d",
        )
        self.assertEqual(manifest["case_count"], 33)
        self.assertEqual(manifest["document_count"], 33)
        self.assertEqual(
            manifest["evaluation_stage"],
            "SCHOOL_LEVEL_RULE_EXTRACTION",
        )
        self.assertEqual(
            manifest["prompt_key"],
            "m8_rule_extract_units",
        )
        self.assertEqual(manifest["prompt_version"], "v11")
        self.assertEqual(
            manifest["schema_key"],
            "m8_rule_extract_units_v8",
        )
        self.assertEqual(manifest["schema_version"], "v1")
        self.assertEqual(
            manifest["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            manifest["prefilter_prompt_key"],
            "m8_rule_prefilter_units",
        )
        self.assertEqual(
            manifest["prefilter_prompt_version"],
            "v3",
        )
        self.assertEqual(
            manifest["prefilter_schema_key"],
            "m8_rule_prefilter_units_v2",
        )
        self.assertEqual(
            manifest["prefilter_schema_version"],
            "v1",
        )
        self.assertEqual(
            manifest["prefilter_route_version"],
            "rule-prefilter-deepseek-flash-v1",
        )
        self.assertEqual(manifest["prefilter_min_confidence"], 0.9)

        identity = MODULE.dataset_identity(manifest)
        for key in MODULE.DATASET_IDENTITY_OPTIONAL_KEYS:
            self.assertEqual(identity[key], manifest[key], msg=key)

        partitions = manifest["case_partitions"]
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in partitions.values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 22, "HOLDOUT": 11},
        )
        required_new_ids = {
            "prefilter-023-graduation-certificate-notice",
            "prefilter-024-admission-plan-drafting",
            "prefilter-025-admission-system",
            "prefilter-026-transfer-process",
            "prefilter-027-cooperation-program-intro",
            "prefilter-028-post-enrollment-health-recheck",
            "prefilter-029-ambiguous-principle-conservative",
            "prefilter-030-color-vision-restriction",
            "prefilter-031-gender-restriction",
            "prefilter-032-graduate-status-restriction",
            "prefilter-033-single-subject-score-threshold",
            "prefilter-034-language-advisory-protected",
        }
        self.assertTrue(required_new_ids <= set(cases_by_id))

        tags = {
            tag
            for case in dataset.cases
            for tag in case.get("tags", [])
        }
        self.assertTrue(
            set(manifest["required_coverage_tags"]) <= tags
        )
        self.assertTrue(
            {
                "prefilter_explanatory_safe_skip",
                "prefilter_ambiguous_conservative_extract",
                "prefilter_color_vision_protection",
                "prefilter_gender_restriction_protection",
                "prefilter_graduate_status_protection",
                "prefilter_single_subject_score_protection",
                "prefilter_language_advisory_protection",
            }
            <= tags
        )

        for case_id in required_new_ids:
            case = cases_by_id[case_id]
            self.assertTrue(case.get("source_text"))
            self.assertTrue(case.get("expected_units"))
            self.assertEqual(
                {"categories", "provinces", "batches", "plan_rows"}
                & set(case),
                set(),
            )
            self.assertIn(partitions[case_id], {"DEBUG", "HOLDOUT"})
            self.assertIn(
                case.get("criticality"),
                {"NORMAL", "CRITICAL"},
            )

        language_case = cases_by_id[
            "prefilter-034-language-advisory-protected"
        ]
        self.assertEqual(
            language_case["expected_units"],
            [
                {
                    "text_contains": "英语授课",
                    "disposition": "ADVISORY",
                }
            ],
        )
        self.assertEqual(language_case["expected_rules"], [])
        advisory_response = language_case[
            "scripted_model_responses"
        ]["units"]["英语授课"]
        self.assertEqual(
            advisory_response["disposition"],
            "ADVISORY",
        )
        self.assertEqual(
            advisory_response["advisories"][0]["kind"],
            "LANGUAGE",
        )
        graduate_case = cases_by_id[
            "prefilter-032-graduate-status-restriction"
        ]
        self.assertEqual(
            {
                item["text_contains"]
                for item in graduate_case["expected_units"]
            },
            {
                "临床医学专业只招收普通高中应届毕业生",
                "护理学专业只招收普通高中往届毕业生",
            },
        )

    def test_v07_signed_dataset_declares_special_plan_contract_and_coverage(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V07)
        manifest = dataset.manifest
        cases_by_id = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.7.0",
        )
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertTrue(manifest.get("signed_off_at"))
        self.assertTrue(manifest["immutable"])
        self.assertEqual(
            dataset.cases_sha256,
            "eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "406c3ea4aaeb323b8500341621a016d9ea1c9933bf6bd3a8e7a922e9e93e6ae6",
        )
        self.assertEqual(manifest["case_count"], 37)
        self.assertEqual(manifest["document_count"], 37)
        self.assertEqual(manifest["prompt_version"], "v12")
        self.assertEqual(manifest["prefilter_prompt_version"], "v4")
        self.assertEqual(
            manifest["hard_cue_inventory_version"],
            "hard-cues-v5",
        )

        identity = MODULE.dataset_identity(manifest)
        for key in MODULE.DATASET_IDENTITY_OPTIONAL_KEYS:
            self.assertEqual(identity[key], manifest[key], msg=key)

        partitions = manifest["case_partitions"]
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in partitions.values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 24, "HOLDOUT": 13},
        )
        required_new_ids = {
            "prefilter-035-special-plan-program-description",
            "prefilter-036-special-plan-local-teacher-program",
            "prefilter-037-special-plan-post-admission-agreement",
            "prefilter-038-special-plan-v1-scope-boundary",
        }
        self.assertTrue(required_new_ids <= set(cases_by_id))
        for case_id in (
            "prefilter-035-special-plan-program-description",
            "prefilter-036-special-plan-local-teacher-program",
            "prefilter-037-special-plan-post-admission-agreement",
        ):
            case = cases_by_id[case_id]
            self.assertEqual(
                [unit["disposition"] for unit in case["expected_units"]],
                ["NOT_RELEVANT"],
            )
            self.assertEqual(case["expected_rules"], [])

        boundary_case = cases_by_id[
            "prefilter-038-special-plan-v1-scope-boundary"
        ]
        self.assertEqual(
            boundary_case["expected_units"][0]["disposition"],
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(boundary_case["expected_rules"], [])
        self.assertEqual(
            partitions[
                "prefilter-038-special-plan-v1-scope-boundary"
            ],
            "HOLDOUT",
        )

        tags = {
            tag
            for case in dataset.cases
            for tag in case.get("tags", [])
        }
        self.assertTrue(
            set(manifest["required_coverage_tags"]) <= tags
        )
        self.assertTrue(
            {
                "prefilter_special_plan_program_description",
                "prefilter_special_plan_employment_notice",
                "prefilter_special_plan_obligation_notice",
                "prefilter_special_plan_v1_scope_boundary",
            }
            <= tags
        )

    def test_v07_draft_remains_unsigned_and_unchanged(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V07_DRAFT)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.7.0-draft",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertNotIn("signed_off_at", manifest)
        self.assertEqual(
            dataset.cases_sha256,
            "eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "9d4420af4fff88e1a959677ea8d394542623ac8385611f87a31c3e6e52c4d33a",
        )

    def test_v08_signed_declares_v4_scope_contract_and_cases(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V08)
        manifest = dataset.manifest
        cases_by_id = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.8.0",
        )
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertTrue(manifest["immutable"])
        self.assertTrue(manifest.get("signed_off_at"))
        self.assertEqual(
            dataset.cases_sha256,
            "b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "12eedd5f8184dc2623ed1f62a7aca0d178a79cb5858ef141ff2e42c3b6984134",
        )
        self.assertEqual(manifest["case_count"], 43)
        self.assertEqual(manifest["document_count"], 43)
        self.assertEqual(
            manifest["extraction_versions"],
            ["source-unit-v4"],
        )
        self.assertEqual(manifest["prompt_version"], "v13")
        self.assertEqual(
            manifest["prefilter_prompt_version"],
            "v4",
        )
        self.assertEqual(
            manifest["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in manifest["case_partitions"].values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 28, "HOLDOUT": 15},
        )

        for case_id in (
            "prefilter-035-special-plan-program-description",
            "prefilter-036-special-plan-local-teacher-program",
            "prefilter-037-special-plan-post-admission-agreement",
            "v1-scope-040-art-program-restrictions",
            "v1-scope-041-sports-special-admission",
        ):
            self.assertEqual(
                {
                    item["disposition"]
                    for item in cases_by_id[case_id]["expected_units"]
                },
                {"OUT_OF_V1_SCOPE"},
            )

        mixed_article = cases_by_id[
            "v1-scope-039-mixed-art-article"
        ]
        self.assertEqual(
            [
                item["disposition"]
                for item in mixed_article["expected_units"]
            ],
            [
                "NOT_RELEVANT",
                "OUT_OF_V1_SCOPE",
                "RULE",
                "OUT_OF_V1_SCOPE",
            ],
        )
        self.assertEqual(
            cases_by_id["v1-scope-042-ordinary-art-named-majors"][
                "expected_units"
            ][0]["disposition"],
            "NOT_RELEVANT",
        )
        mixed_rule = cases_by_id[
            "v1-scope-043-filter-art-from-mixed-rule"
        ]
        self.assertEqual(
            mixed_rule["expected_rules"][0]["major_names"],
            ["软件工程"],
        )
        post_admission = cases_by_id[
            "v1-scope-044-post-admission-language-advisories"
        ]
        self.assertEqual(
            [
                item["disposition"]
                for item in post_admission["expected_units"]
            ],
            ["NOT_RELEVANT", "ADVISORY", "ADVISORY"],
        )
        self.assertEqual(post_admission["expected_rules"], [])

        tags = {
            tag
            for case in dataset.cases
            for tag in case.get("tags", [])
        }
        self.assertTrue(
            set(manifest["required_coverage_tags"]) <= tags
        )

    def test_v08_draft_remains_unsigned_and_unchanged(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V08_DRAFT)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.8.0-draft",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertTrue(manifest["immutable"])
        self.assertNotIn("signed_off_at", manifest)
        self.assertEqual(
            dataset.cases_sha256,
            "b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "ae2648597d15a53550300fe001ecbcc6debbdc42a45afbf6bd0409a59819df4a",
        )

    def test_v06_signed_fixture_safe_skips_explanatory_content_and_protects_strong_limits(
        self,
    ) -> None:
        safe_markers = (
            "颁发毕业证书",
            "编制分省分专业招生计划",
            "招生工作领导小组",
            "服从专业调剂",
            "合作举办中外合作办学项目",
            "统一组织体检复查",
        )
        protected_markers = (
            "原则上",
            "色弱考生不能录取",
            "航海技术专业只招男生",
            "临床医学专业只招收普通高中应届毕业生",
            "护理学专业只招收普通高中往届毕业生",
            "软件工程专业英语单科成绩不低于120分",
            "英语授课",
        )
        seen_prefilter_texts: list[str] = []
        seen_rule_texts: list[str] = []

        class V3PrefilterFixture:
            def prefilter_units(self, request):
                seen_prefilter_texts.extend(
                    unit.text for unit in request.units
                )
                units = []
                for unit in request.units:
                    safe = any(
                        marker in unit.text
                        for marker in safe_markers
                    )
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "route": (
                                "SAFE_SKIP"
                                if safe
                                else "EXTRACT"
                            ),
                            "confidence": 0.99,
                            "reason_code": (
                                "NO_ELIGIBILITY_CONTENT"
                                if safe
                                else "ELIGIBILITY_CONTENT"
                            ),
                        }
                    )
                return {"units": units}

        class CapturingRuleModel:
            def __init__(self, script):
                self.inner = MODULE.ScriptedSourceUnitModel(script)

            def extract_units(self, request):
                seen_rule_texts.extend(
                    unit.text for unit in request.units
                )
                return self.inner.extract_units(request)

        dataset = MODULE.load_dataset(DATASET_V06)
        enabled_policy = {
            "prefilter_mode": "ENABLED",
            "prefilter_prompt_version": (
                RULE_PREFILTER_PROMPT_VERSION
            ),
            "prefilter_schema_version": (
                RULE_PREFILTER_SCHEMA_VERSION
            ),
            "prefilter_route_version": (
                RULE_PREFILTER_ROUTE_VERSION
            ),
            "prefilter_attestation_id": (
                "fixture:v0.6.0-prefilter-attestation"
            ),
        }
        report = MODULE.evaluate_dataset(
            dataset,
            rule_model_factory=lambda case: CapturingRuleModel(
                case.get("scripted_model_responses") or {}
            ),
            prefilter_model_factory=lambda _case: V3PrefilterFixture(),
            prefilter_policy=enabled_policy,
        )

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["metrics"]["high_risk_recall"], 1.0)
        self.assertEqual(report["gate_status"], "PASS")
        self.assertTrue(report["prefilter"]["zero_miss"])
        self.assertEqual(
            report["prefilter"]["false_safe_skip_count"],
            0,
        )
        self.assertEqual(
            report["prefilter"]["missed_rule_count"],
            0,
        )
        self.assertEqual(
            report["prefilter"]["missed_evidence_count"],
            0,
        )
        self.assertEqual(
            report["prefilter"]["proposed_safe_skip_count"],
            len(safe_markers),
        )

        for marker in safe_markers:
            self.assertTrue(
                any(marker in text for text in seen_prefilter_texts),
                msg=marker,
            )
            self.assertFalse(
                any(marker in text for text in seen_rule_texts),
                msg=marker,
            )
        for marker in protected_markers:
            self.assertTrue(
                any(marker in text for text in seen_rule_texts),
                msg=marker,
            )
        for marker in protected_markers[:-1]:
            self.assertFalse(
                any(marker in text for text in seen_prefilter_texts),
                msg=marker,
            )
        self.assertTrue(
            any("英语授课" in text for text in seen_prefilter_texts)
        )

        shadow_report = MODULE.evaluate_dataset(
            dataset,
            prefilter_model_factory=lambda _case: AlwaysSafeSkip(),
            prefilter_policy=self._prefilter_policy(),
        )
        self.assertFalse(shadow_report["prefilter"]["zero_miss"])
        self.assertGreaterEqual(
            shadow_report["prefilter"]["false_safe_skip_count"],
            5,
        )
        false_skip_cases = {
            result["case_id"]
            for result in shadow_report["case_results"]
            if result.get("prefilter")
            and result["prefilter"]["false_safe_skip_count"] > 0
        }
        self.assertTrue(
            {
                "prefilter-030-color-vision-restriction",
                "prefilter-031-gender-restriction",
                "prefilter-032-graduate-status-restriction",
                "prefilter-033-single-subject-score-threshold",
                "prefilter-034-language-advisory-protected",
            }
            <= false_skip_cases
        )

    def test_evaluate_dataset_accepts_injected_rule_model_factory(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)
        seen: list[str] = []

        def factory(case):
            seen.append(str(case["case_id"]))
            return MODULE.ScriptedSourceUnitModel(
                case.get("scripted_model_responses") or {}
            )

        report = MODULE.evaluate_dataset(
            dataset,
            rule_model_factory=factory,
        )

        self.assertEqual(seen, [case["case_id"] for case in dataset.cases])
        self.assertEqual(report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(report["failed_case_ids"], [])

    def test_evidence_requires_explicit_source_unit_and_offsets(self) -> None:
        dataset = MODULE.load_dataset(DATASET)
        case = dict(dataset.cases[0])
        expected_rules = [dict(rule) for rule in case["expected_rules"]]
        evidence = [
            dict(item) for item in expected_rules[0]["expected_evidence"]
        ]
        evidence[0].update(
            {
                "source_unit_text_contains": "英语专业限招英语语种考生。",
                "start_offset": 0,
                "end_offset": 13,
            }
        )
        expected_rules[0]["expected_evidence"] = evidence
        case["expected_rules"] = expected_rules
        broken = replace(dataset, cases=(case,))

        report = MODULE.evaluate_dataset(broken)

        self.assertLess(report["metrics"]["evidence_span_accuracy"], 1.0)
        self.assertIn(
            "EVIDENCE_MISMATCH",
            {
                failure["kind"]
                for failure in report["case_results"][0]["failures"]
            },
        )

    def test_duplicate_identity_includes_evidence_rule_group(self) -> None:
        rule = {
            "rule_type": "OTHER_HARD",
            "expression": {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
            "scope_basis": "NAMED_MAJORS",
            "major_names": ["英语"],
            "evidence": [
                {
                    "source_unit_id": "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    "quote": "英语专业限招英语语种考生。",
                }
            ],
        }
        first = MODULE._rule_signature(
            rule,
            {
                "rsu_aaaaaaaaaaaaaaaaaaaaaaaa": (
                    "rsg_aaaaaaaaaaaaaaaaaaaaaaaa"
                )
            },
        )
        second = MODULE._rule_signature(
            rule,
            {
                "rsu_aaaaaaaaaaaaaaaaaaaaaaaa": (
                    "rsg_bbbbbbbbbbbbbbbbbbbbbbbb"
                )
            },
        )

        self.assertNotEqual(first, second)

    def test_signed_high_risk_set_passes_but_scope_expansion_fails_closed(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET)
        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"
        signed_manifest["partition_policy_version"] = (
            "debug-holdout-v1"
        )
        signed_manifest["case_partitions"] = {
            str(dataset.cases[0]["case_id"]): "DEBUG",
            str(dataset.cases[1]["case_id"]): "HOLDOUT",
        }
        signed_manifest["thresholds"] = {
            "hard_recall_min": 1.0,
            "hard_precision_min": 1.0,
            "scope_accuracy_min": 1.0,
            "evidence_span_accuracy_min": 1.0,
            "schema_recovery_rate_min": 1.0,
            "unit_closure_rate_min": 1.0,
            "duplicate_rate_max": 0.0,
        }
        signed = replace(dataset, manifest=signed_manifest)

        signed_report = MODULE.evaluate_dataset(signed)
        self.assertEqual(signed_report["gate_status"], "PASS")
        self.assertEqual(
            set(signed_report["metrics_by_partition"]),
            {"DEBUG", "HOLDOUT"},
        )
        self.assertEqual(
            signed_report["partition_case_counts"],
            {"DEBUG": len(dataset.cases) - 1, "HOLDOUT": 1},
        )

        unsafe_case = dict(dataset.cases[0])
        unsafe_case["forbidden_major_names"] = ["英语"]
        unsafe = replace(signed, cases=(unsafe_case,))
        report = MODULE.evaluate_dataset(unsafe)

        self.assertEqual(
            report["metrics"]["unsafe_scope_expansion_count"],
            1,
        )
        self.assertEqual(report["gate_status"], "FAILED_QUALITY")

    def test_prefilter_evaluation_uses_existing_golden_gate_and_zero_miss(
        self,
    ) -> None:
        class ConservativePrefilter:
            def prefilter_units(self, request):
                units = []
                for unit in request.units:
                    extract = any(
                        marker in unit.text
                        for marker in ("仅限", "语种", "须为")
                    )
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "route": (
                                "EXTRACT"
                                if extract
                                else "SAFE_SKIP"
                            ),
                            "confidence": 0.99,
                            "reason_code": (
                                "ELIGIBILITY_CONTENT"
                                if extract
                                else "NO_ELIGIBILITY_CONTENT"
                            ),
                        }
                    )
                return {"units": units}

        dataset = MODULE.load_dataset(DATASET)
        unsafe = MODULE.evaluate_dataset(
            dataset,
            prefilter_model_factory=lambda _case: AlwaysSafeSkip(),
            prefilter_policy=self._prefilter_policy(),
        )
        self.assertFalse(unsafe["prefilter"]["zero_miss"])
        self.assertGreater(
            unsafe["prefilter"]["false_safe_skip_count"],
            0,
        )
        self.assertEqual(
            evaluate_prefilter_activation(unsafe)["status"],
            "BLOCKED",
        )

        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"
        signed_manifest["partition_policy_version"] = (
            "debug-holdout-v1"
        )
        signed_manifest["case_partitions"] = {
            str(dataset.cases[0]["case_id"]): "DEBUG",
            str(dataset.cases[1]["case_id"]): "HOLDOUT",
        }
        signed_manifest["thresholds"] = {
            "hard_recall_min": 1.0,
            "hard_precision_min": 1.0,
            "scope_accuracy_min": 1.0,
            "evidence_span_accuracy_min": 1.0,
            "schema_recovery_rate_min": 1.0,
            "unit_closure_rate_min": 1.0,
            "duplicate_rate_max": 0.0,
        }
        signed = replace(dataset, manifest=signed_manifest)
        safe_report = MODULE.evaluate_dataset(
            signed,
            prefilter_model_factory=lambda _case: (
                ConservativePrefilter()
            ),
            prefilter_policy=self._prefilter_policy(),
        )

        self.assertEqual(safe_report["gate_status"], "PASS")
        self.assertGreater(
            safe_report["prefilter"][
                "proposed_safe_skip_count"
            ],
            0,
        )
        self.assertTrue(
            safe_report["prefilter"]["zero_miss"]
        )
        self.assertTrue(
            safe_report["prefilter"]["shadow_consistent"]
        )
        self.assertEqual(
            evaluate_prefilter_activation(
                safe_report
            )["status"],
            "PASS",
        )

    def test_shadow_comparison_is_isolated_and_lists_failure_units(
        self,
    ) -> None:
        spec = importlib.util.spec_from_file_location(
            "charter_rule_extraction_shadow",
            SHADOW_SCRIPT,
        )
        assert spec and spec.loader
        shadow = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = shadow
        spec.loader.exec_module(shadow)

        report = shadow.run_shadow(SHADOW_SNAPSHOT)

        self.assertEqual(report["batch_kind"], "SHADOW")
        self.assertFalse(report["formal_state_mutated"])
        self.assertEqual(report["review_status"], "PENDING_HUMAN_REVIEW")
        self.assertTrue(report["diff"]["only_new"])
        self.assertEqual(report["new_failure_units"], [])
        self.assertEqual(
            report["source_snapshot"]["source_baseline"],
            "data/golden/baselines/retrieval-hunan-2025-v0.4.0-draft.vector.real-pending-signoff.json",
        )

    def test_v010_draft_inherits_v09_and_remains_immutable(
        self,
    ) -> None:
        signed_v09 = MODULE.load_dataset(DATASET_V09)
        draft_v010 = MODULE.load_dataset(DATASET_V010_DRAFT)
        manifest = draft_v010.manifest

        self.assertEqual(
            signed_v09.dataset_sha256,
            "b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779",
        )
        self.assertEqual(
            signed_v09.cases_sha256,
            "75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94",
        )
        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.10.0-draft",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertTrue(manifest["immutable"])
        self.assertNotEqual(
            draft_v010.dataset_sha256,
            signed_v09.dataset_sha256,
        )
        self.assertNotEqual(
            draft_v010.cases_sha256,
            signed_v09.cases_sha256,
        )
        self.assertEqual(manifest["case_count"], 51)
        self.assertEqual(manifest["document_count"], 51)
        self.assertEqual(
            manifest["extraction_versions"],
            ["source-unit-v6"],
        )
        self.assertEqual(manifest["prompt_version"], "v15")
        self.assertEqual(
            manifest["clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertEqual(
            manifest["clause_context_max_input_chars"],
            12000,
        )
        self.assertEqual(
            manifest["prefilter_prompt_version"],
            "v5",
        )
        self.assertEqual(
            manifest["prefilter_schema_version"],
            "v2",
        )
        self.assertEqual(
            manifest["required_coverage_tags"][-8:],
            [
                "parent_child_context",
                "nested_parent_child_items",
                "sibling_parent_isolation",
                "numbering_gap_stop",
                "table_context_boundary",
                "explicit_color_rule_inheritance",
                "model_unsupported_deterministic_recovery",
                "scope_relationship_conflict",
            ],
        )
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in manifest[
                        "case_partitions"
                    ].values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 32, "HOLDOUT": 19},
        )
        self.assertTrue(
            all(
                case["extraction_version"] == "source-unit-v6"
                and case["prompt_version"] == "v15"
                for case in draft_v010.cases
            )
        )

        signed_by_id = {
            case["case_id"]: case for case in signed_v09.cases
        }
        draft_by_id = {
            case["case_id"]: case for case in draft_v010.cases
        }
        self.assertTrue(set(signed_by_id) <= set(draft_by_id))
        for case_id, signed_case in signed_by_id.items():
            inherited = dict(draft_by_id[case_id])
            inherited.pop("extraction_version")
            inherited.pop("prompt_version")
            original = dict(signed_case)
            original.pop("extraction_version")
            original.pop("prompt_version")
            self.assertEqual(inherited, original, msg=case_id)

    def test_v0101_draft_separates_fixture_conflict_from_real_case(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V0101_DRAFT)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.10.1-draft",
        )
        self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertTrue(manifest["immutable"])
        self.assertEqual(manifest["case_count"], 52)
        self.assertEqual(manifest["document_count"], 52)
        self.assertEqual(
            {
                partition: sum(
                    value == partition
                    for value in manifest[
                        "case_partitions"
                    ].values()
                )
                for partition in ("DEBUG", "HOLDOUT")
            },
            {"DEBUG": 33, "HOLDOUT": 19},
        )
        by_id = {
            case["case_id"]: case for case in dataset.cases
        }
        conflict = by_id["context-052-inheritance-conflict"]
        condition = by_id["context-053-condition-reference"]
        self.assertEqual(
            conflict["evaluation_modes"],
            ["FIXTURE"],
        )
        self.assertIn(
            "上述第 1 条所列专业",
            conflict["source_text"],
        )
        self.assertEqual(
            condition["evaluation_modes"],
            ["FIXTURE", "REAL_MODEL"],
        )
        self.assertEqual(
            [
                rule["major_names"]
                for rule in condition["expected_rules"]
            ],
            [["英语"], ["商务英语"], ["翻译"]],
        )

        fixture_report = MODULE.evaluate_dataset(dataset)
        self.assertEqual(fixture_report["gate_status"], "BLOCKED_PENDING_SIGNOFF")
        self.assertEqual(fixture_report["failed_case_ids"], [])
        self.assertEqual(
            fixture_report["evaluated_case_count"],
            52,
        )
        self.assertEqual(
            fixture_report["metrics"]["unit_closure_rate"],
            1.0,
        )

        real_report = MODULE.evaluate_dataset(
            dataset,
            evaluation_mode="REAL_MODEL",
        )
        self.assertEqual(
            real_report["gate_status"],
            "BLOCKED_PENDING_SIGNOFF",
        )
        self.assertEqual(real_report["failed_case_ids"], [])
        self.assertEqual(
            real_report["excluded_case_ids"],
            ["context-052-inheritance-conflict"],
        )
        self.assertEqual(
            real_report["evaluated_case_count"],
            51,
        )
        self.assertEqual(
            real_report["partition_case_counts"],
            {"DEBUG": 32, "HOLDOUT": 19},
        )
        self.assertIn(
            "context-053-condition-reference",
            {
                result["case_id"]
                for result in real_report["case_results"]
            },
        )

    def test_v0101_signed_dataset_passes_fixture_and_real_modes(
        self,
    ) -> None:
        dataset = MODULE.load_dataset(DATASET_V0101)
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "charter-rule-extraction-hunan-2025-v0.10.1",
        )
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertTrue(manifest["immutable"])
        self.assertEqual(manifest["case_count"], 52)
        self.assertEqual(
            dataset.cases_sha256,
            "289fa3e106526d44129c6027d44cd839fc1182d01d1867042f7d80ffd10bc576",
        )
        self.assertEqual(
            dataset.dataset_sha256,
            "c8dcedd5f7205636d803b07298a8ad25135d843dea4abb24b0dc6c7303ce2b57",
        )

        fixture_report = MODULE.evaluate_dataset(dataset)
        self.assertEqual(fixture_report["gate_status"], "PASS")
        self.assertEqual(fixture_report["failed_case_ids"], [])
        self.assertEqual(fixture_report["evaluated_case_count"], 52)
        self.assertEqual(
            fixture_report["partition_case_counts"],
            {"DEBUG": 33, "HOLDOUT": 19},
        )

        real_report = MODULE.evaluate_dataset(
            dataset,
            evaluation_mode="REAL_MODEL",
        )
        self.assertEqual(real_report["gate_status"], "PASS")
        self.assertEqual(real_report["failed_case_ids"], [])
        self.assertEqual(real_report["evaluated_case_count"], 51)
        self.assertEqual(
            real_report["excluded_case_ids"],
            ["context-052-inheritance-conflict"],
        )
        self.assertEqual(
            real_report["partition_case_counts"],
            {"DEBUG": 32, "HOLDOUT": 19},
        )
        self.assertEqual(real_report["metrics"]["hard_recall"], 1.0)
        self.assertEqual(real_report["metrics"]["unit_closure_rate"], 1.0)

    def test_evaluation_mode_filters_scripted_only_cases(self) -> None:
        dataset = MODULE.load_dataset(DATASET_V010_DRAFT)
        cases = [dict(case) for case in dataset.cases]
        fixture_only_id = str(cases[0]["case_id"])
        real_model_id = str(cases[1]["case_id"])
        cases[0]["evaluation_modes"] = ["FIXTURE"]
        cases[1]["evaluation_modes"] = [
            "FIXTURE",
            "REAL_MODEL",
        ]

        report = MODULE.evaluate_dataset(
            replace(dataset, cases=tuple(cases)),
            evaluation_mode="REAL_MODEL",
        )

        self.assertEqual(
            report["evaluation_mode"],
            "REAL_MODEL",
        )
        self.assertEqual(
            report["excluded_case_ids"],
            [fixture_only_id],
        )
        self.assertEqual(
            report["evaluated_case_count"],
            len(cases) - 1,
        )
        self.assertEqual(
            report["case_results"][0]["case_id"],
            real_model_id,
        )
        self.assertNotIn(
            fixture_only_id,
            {
                result["case_id"]
                for result in report["case_results"]
            },
        )

    def test_v010_records_and_checks_parent_child_context_mapping(
        self,
    ) -> None:
        lines = (
            "十、体检要求",
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.英语专业限招英语语种考生。",
            "2.商务英语专业限招英语语种考生。",
        )
        source_text = "\n".join(lines)
        cursor = 0
        blocks = []
        sections = (
            ("十、体检要求",),
            ("十、体检要求", "（二）患有下列疾病者，学校有关专业不予录取"),
            (
                "十、体检要求",
                "（二）患有下列疾病者，学校有关专业不予录取",
                "1.",
            ),
            (
                "十、体检要求",
                "（二）患有下列疾病者，学校有关专业不予录取",
                "2.",
            ),
        )
        for index, (line, section_path) in enumerate(
            zip(lines, sections, strict=True)
        ):
            start = cursor
            end = start + len(line)
            cursor = end + 1
            block = {
                "block_id": f"ctx-block-{index}",
                "ordinal": index,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "text": line,
                "start_utf8": len(source_text[:start].encode("utf-8")),
                "end_utf8": len(source_text[:end].encode("utf-8")),
                "section_path": list(section_path),
            }
            if index >= 2:
                block["article_label"] = f"{index - 1}."
            blocks.append(block)
        case = {
            "case_id": "context-parent-child",
            "document_id": "context-parent-child-document",
            "source_text": source_text,
            "parse_structure": {
                "quality_policy_version": "parsed-structure-v1",
                "diagnostics": [],
                "blocks": blocks,
            },
            "expected_unit_count": 4,
            "expected_units": [
                {
                    "text_contains": "（二）患有下列疾病者",
                    "disposition": "NOT_RELEVANT",
                },
                {
                    "text_contains": "英语专业限招",
                    "disposition": "NOT_RELEVANT",
                },
            ],
            "expected_rules": [],
            "scripted_model_responses": {
                "default": {
                    "disposition": "NOT_RELEVANT",
                    "rules": [],
                    "review_note": "测试父子上下文。",
                }
            },
            "expected_clause_context_count": 2,
            "expected_clause_contexts": [
                {
                    "grouping_version": "complete-clause-context-v3",
                    "grouping_basis": "PARENT_CHILD_ITEMS",
                    "member_text_contains": [
                        "（二）患有下列疾病者",
                        "1.英语专业限招",
                        "2.商务英语专业限招",
                    ],
                }
            ],
            "criticality": "NORMAL",
            "extraction_version": "source-unit-v6",
            "prompt_version": "v15",
            "schema_version": "v1",
        }
        manifest = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.10.0-draft"
            ),
            "evaluation_stage": "SCHOOL_LEVEL_RULE_EXTRACTION",
            "extraction_versions": ["source-unit-v6"],
            "prompt_version": "v15",
            "schema_key": "m8_rule_extract_units_v9",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "clause_context_grouping_version": (
                "complete-clause-context-v3"
            ),
            "clause_context_max_input_chars": 12000,
        }

        result = MODULE._evaluate_case(case, manifest)

        self.assertEqual(result["failures"], [])
        self.assertEqual(
            result["clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertEqual(result["clause_context_count"], 2)
        self.assertEqual(
            result["clause_contexts"][0]["grouping_basis"],
            "SINGLETON",
        )
        self.assertEqual(
            [
                member["text"]
                for member in result["clause_contexts"][1]["members"]
            ],
            list(lines[1:]),
        )

        mismatch = json.loads(json.dumps(case))
        mismatch["expected_clause_contexts"][0][
            "member_text_contains"
        ] = [
            "（二）患有下列疾病者",
            "2.商务英语专业限招",
            "1.英语专业限招",
        ]
        mismatch_result = MODULE._evaluate_case(mismatch, manifest)
        self.assertIn(
            "CLAUSE_CONTEXT_MISMATCH",
            {
                failure["kind"]
                for failure in mismatch_result["failures"]
            },
        )

    def test_v010_reports_actual_context_size_fallback_routing(
        self,
    ) -> None:
        parent = "（二）患有下列疾病者，学校有关专业不予录取"
        lines = (
            parent,
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "化学类、生物科学类。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括地理科学。",
        )
        source_text = "\n".join(lines)
        cursor = 0
        blocks = []
        sections = (
            ("十、考生体检要求", parent),
            ("十、考生体检要求", parent, "1."),
            ("十、考生体检要求", parent, "2."),
        )
        for index, (line, section_path) in enumerate(
            zip(lines, sections, strict=True)
        ):
            start = cursor
            end = start + len(line)
            cursor = end + 1
            block = {
                "block_id": f"fallback-block-{index}",
                "ordinal": index,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "text": line,
                "start_utf8": len(source_text[:start].encode("utf-8")),
                "end_utf8": len(source_text[:end].encode("utf-8")),
                "section_path": list(section_path),
            }
            if index > 0:
                block["article_label"] = f"{index}."
            blocks.append(block)
        case = {
            "case_id": "context-fallback-failure",
            "document_id": "context-fallback-failure-document",
            "source_text": source_text,
            "parse_structure": {
                "quality_policy_version": "parsed-structure-v1",
                "diagnostics": [],
                "blocks": blocks,
            },
            "expected_unit_count": 3,
            "expected_units": [],
            "expected_rules": [],
            "scripted_model_responses": {
                "default": {
                    "disposition": "NOT_RELEVANT",
                    "rules": [],
                    "review_note": "测试 fallback 报告。",
                }
            },
            "criticality": "NORMAL",
            "extraction_version": "source-unit-v6",
            "prompt_version": "v15",
            "schema_version": "v1",
        }
        manifest = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.10.0-draft"
            ),
            "evaluation_stage": "SCHOOL_LEVEL_RULE_EXTRACTION",
            "extraction_versions": ["source-unit-v6"],
            "prompt_version": "v15",
            "schema_key": "m8_rule_extract_units_v9",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "clause_context_grouping_version": (
                "complete-clause-context-v3"
            ),
            "clause_context_max_input_chars": 20,
        }

        result = MODULE._evaluate_case(case, manifest)

        self.assertEqual(result["clause_context_count"], 1)
        self.assertEqual(
            result["clause_context_size_fallback_count"],
            0,
        )
        self.assertEqual(
            result["clause_context_size_fallback_request_count"],
            0,
        )
        self.assertEqual(
            result["clause_context_size_fallback_failure_count"],
            3,
        )

    def test_v010_counts_actual_fallback_segments_and_requests(
        self,
    ) -> None:
        parent = "（二）患有下列疾病者，学校有关专业不予录取"
        lines = (
            parent,
            "1.英语专业限招英语语种考生，并且须完成学校组织的英语口试。",
            "2.商务英语专业限招英语语种考生，并且须完成学校组织的英语口试。",
        )
        source_text = "\n".join(lines)
        cursor = 0
        blocks = []
        sections = (
            ("十、考生体检要求", parent),
            ("十、考生体检要求", parent, "1."),
            ("十、考生体检要求", parent, "2."),
        )
        for index, (line, section_path) in enumerate(
            zip(lines, sections, strict=True)
        ):
            start = cursor
            end = start + len(line)
            cursor = end + 1
            block = {
                "block_id": f"fallback-split-block-{index}",
                "ordinal": index,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "text": line,
                "start_utf8": len(source_text[:start].encode("utf-8")),
                "end_utf8": len(source_text[:end].encode("utf-8")),
                "section_path": list(section_path),
            }
            if index > 0:
                block["article_label"] = f"{index}."
            blocks.append(block)
        case = {
            "case_id": "context-fallback-split",
            "document_id": "context-fallback-split-document",
            "source_text": source_text,
            "parse_structure": {
                "quality_policy_version": "parsed-structure-v1",
                "diagnostics": [],
                "blocks": blocks,
            },
            "expected_unit_count": 3,
            "expected_units": [],
            "expected_rules": [],
            "scripted_model_responses": {
                "default": {
                    "disposition": "NOT_RELEVANT",
                    "rules": [],
                    "review_note": "测试实际 fallback 片段。",
                }
            },
            "criticality": "NORMAL",
            "extraction_version": "source-unit-v6",
            "prompt_version": "v15",
            "schema_version": "v1",
        }
        manifest = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.10.0-draft"
            ),
            "evaluation_stage": "SCHOOL_LEVEL_RULE_EXTRACTION",
            "extraction_versions": ["source-unit-v6"],
            "prompt_version": "v15",
            "schema_key": "m8_rule_extract_units_v9",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "clause_context_grouping_version": (
                "complete-clause-context-v3"
            ),
            "clause_context_max_input_chars": 60,
        }

        result = MODULE._evaluate_case(case, manifest)

        self.assertEqual(result["failures"], [])
        self.assertEqual(result["clause_context_count"], 1)
        self.assertEqual(result["clause_context_oversized_count"], 1)
        self.assertEqual(
            result["clause_context_size_fallback_count"],
            1,
        )
        self.assertEqual(
            result["clause_context_size_fallback_request_count"],
            3,
        )
        self.assertEqual(
            result["clause_context_size_fallback_failure_count"],
            0,
        )


if __name__ == "__main__":
    unittest.main()
