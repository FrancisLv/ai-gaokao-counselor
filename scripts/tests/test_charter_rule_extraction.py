from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "charter_rule_extraction.py"
SPEC = importlib.util.spec_from_file_location("charter_rule_extraction", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

PROCESS_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "process_charter_extractions.py"
)
PROCESS_SPEC = importlib.util.spec_from_file_location(
    "process_charter_extractions_reference",
    PROCESS_SCRIPT,
)
assert PROCESS_SPEC and PROCESS_SPEC.loader
PROCESS = importlib.util.module_from_spec(PROCESS_SPEC)
sys.modules[PROCESS_SPEC.name] = PROCESS
PROCESS_SPEC.loader.exec_module(PROCESS)

FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "charter_import_sample"
    / "acceptance-charter.txt"
)


class ScriptedRuleModel:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []

    def extract(self, request):
        self.requests.append(request)
        response = self.responses[request.legacy_chunk_id]
        if isinstance(response, Exception):
            raise response
        return response


class CharterRuleExtractionTests(unittest.TestCase):
    def test_extraction_version_defaults_to_legacy_and_fails_closed(
        self,
    ) -> None:
        self.assertEqual(
            MODULE.resolve_extraction_version("").extraction_version,
            "legacy-v1",
        )
        with self.assertRaisesRegex(
            ValueError,
            "UNSUPPORTED_CHARTER_RULE_EXTRACTION_VERSION:future-v9",
        ):
            MODULE.resolve_extraction_version("future-v9")

    def test_existing_charter_fixture_returns_complete_candidates(self) -> None:
        model = ScriptedRuleModel(
            {
                "charter:00000000-0000-0000-0000-000000000001:c0000": {
                    "clause_classification": "HARD_REQUIREMENT",
                    "rules": [
                        {
                            "rule_key": "english-single-subject-120",
                            "rule_type": "SINGLE_SUBJECT_MIN",
                            "scope": {},
                            "required_profile_fields": [
                                "single_subject_scores.英语"
                            ],
                            "expression": {
                                "op": "GTE",
                                "field": "single_subject_scores.英语",
                                "value": 120,
                            },
                            "reason_code": "SINGLE_SUBJECT_SCORE_TOO_LOW",
                        }
                    ],
                    "review_note": "英语专业有单科成绩要求。",
                }
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id="00000000-0000-0000-0000-000000000001",
                title="验收测试大学2025年普通本科招生章程",
                school_name="验收测试大学",
                school_id="31",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类", "历史类"),
                batches=("本科批",),
                text=FIXTURE.read_text(encoding="utf-8"),
            ),
            plan=MODULE.EnrollmentPlanSnapshot(rows=()),
            policy=MODULE.CharterRuleExtractionPolicy(
                version="legacy-v1",
                extraction_skill="明确单科分数门槛形成硬规则。",
            ),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertTrue(result.succeeded)
        self.assertIsNone(result.failure)
        self.assertEqual(result.parsed_chunk_count, 1)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            result.candidates[0]["normalized_rule"]["rule_key"],
            "english-single-subject-120",
        )
        self.assertEqual(len(result.rule_templates), 1)
        self.assertEqual(
            result.candidates[0]["rule_template_id"],
            result.rule_templates[0]["template_id"],
        )
        self.assertEqual(
            model.requests[0].profile_fields,
            request.policy.profile_fields,
        )
        self.assertEqual(
            result.source_units.revision_id,
            request.charter.source_revision_id,
        )
        self.assertGreater(len(result.source_units.units), 0)
        self.assertEqual(
            result.hard_cue_inventory.version,
            "hard-cues-v3",
        )
        self.assertTrue(
            all(
                unit.text == request.charter.text[unit.start : unit.end]
                for unit in result.source_units.units
            )
        )

    def test_existing_fixture_is_equivalent_to_the_legacy_path(self) -> None:
        fixture_text = FIXTURE.read_text(encoding="utf-8")
        item = {
            "import_id": "charter_import_fixture",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "title": "验收测试大学2025年普通本科招生章程",
            "school_name": "验收测试大学",
            "university_id": 1001,
            "application_year": 2025,
            "provinces": ["湖南"],
            "categories": ["物理类", "历史类"],
            "batches": ["本科批"],
            "text_content": fixture_text,
        }
        output = {
            "clause_classification": "HARD_REQUIREMENT",
            "rules": [
                {
                    "rule_key": "english-single-subject-120",
                    "rule_type": "SINGLE_SUBJECT_MIN",
                    "scope": {},
                    "required_profile_fields": [
                        "single_subject_scores.英语"
                    ],
                    "expression": {
                        "op": "GTE",
                        "field": "single_subject_scores.英语",
                        "value": 120,
                    },
                    "reason_code": "SINGLE_SUBJECT_SCORE_TOO_LOW",
                }
            ],
            "review_note": "英语专业有单科成绩要求。",
        }
        chunks = PROCESS.charter_chunks(fixture_text)
        chunk_rows = PROCESS.extraction_chunks(item, chunks)
        old_candidates = PROCESS.candidate_rows(
            chunk_rows[0],
            output,
            profile_fields={},
            plan_rows=[],
        )
        old_candidates = PROCESS.apply_explicit_major_scope(
            old_candidates,
            source_text=chunk_rows[0]["text"],
            plan_rows=[],
        )
        old_templates = PROCESS.derive_physical_rule_templates(chunk_rows[0])
        PROCESS.attach_rule_template_bindings(
            old_candidates,
            old_templates,
            [],
        )
        for candidate in old_candidates:
            normalized_rule = candidate.get("normalized_rule")
            if not isinstance(normalized_rule, dict):
                continue
            template = PROCESS.derive_candidate_rule_template(
                chunk_rows[0],
                normalized_rule,
                [],
            )
            if template is not None:
                old_templates.append(template)
                candidate["rule_template_id"] = template["template_id"]
        old_candidates = PROCESS.prefer_deterministic_physical_candidates(
            old_candidates,
            PROCESS.derive_physical_restriction_candidates(
                chunk=chunk_rows[0],
                plan_rows=[],
            ),
        )
        model = ScriptedRuleModel(
            {
                chunk_rows[0]["chunk_id"]: output,
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id=item["revision_id"],
                title=item["title"],
                school_name=item["school_name"],
                school_id=str(item["university_id"]),
                university_id=item["university_id"],
                application_year=item["application_year"],
                provinces=tuple(item["provinces"]),
                categories=tuple(item["categories"]),
                batches=tuple(item["batches"]),
                text=fixture_text,
            ),
            plan=MODULE.EnrollmentPlanSnapshot(rows=()),
            policy=MODULE.CharterRuleExtractionPolicy(version="legacy-v1"),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertTrue(result.succeeded)
        compared_fields = (
            "doc_id",
            "chunk_id",
            "source_section",
            "source_text",
            "clause_classification",
            "normalized_rule",
            "compile_status",
            "compile_reason",
            "requires_manual_review",
            "rule_template_id",
        )
        self.assertEqual(
            [
                {key: candidate[key] for key in compared_fields}
                for candidate in result.candidates
            ],
            [
                {key: candidate[key] for key in compared_fields}
                for candidate in old_candidates
            ],
        )
        self.assertEqual(
            {
                template["template_id"]
                for template in result.rule_templates
            },
            {
                template["template_id"]
                for template in old_templates
            },
        )

    def test_schema_rejection_is_preserved_as_manual_review_candidate(
        self,
    ) -> None:
        model = ScriptedRuleModel(
            {
                "charter:00000000-0000-0000-0000-000000000001:c0000": (
                    MODULE.RuleModelSchemaRejected(
                        "供应商输出不符合已注册 response schema"
                    )
                )
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id="00000000-0000-0000-0000-000000000001",
                title="验收测试大学2025年普通本科招生章程",
                school_name="验收测试大学",
                school_id="31",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类", "历史类"),
                batches=("本科批",),
                text=FIXTURE.read_text(encoding="utf-8"),
            ),
            plan=MODULE.EnrollmentPlanSnapshot(rows=()),
            policy=MODULE.CharterRuleExtractionPolicy(version="legacy-v1"),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["clause_classification"], "UNSUPPORTED")
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "RULE_EXTRACT_SCHEMA_REJECTED",
            candidate["compile_reason"],
        )

    def test_model_failure_returns_a_complete_failed_result(self) -> None:
        failure = RuntimeError("gateway unavailable")
        model = ScriptedRuleModel(
            {
                "charter:00000000-0000-0000-0000-000000000001:c0000": (
                    failure
                )
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id="00000000-0000-0000-0000-000000000001",
                title="验收测试大学2025年普通本科招生章程",
                school_name="验收测试大学",
                school_id="31",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类", "历史类"),
                batches=("本科批",),
                text=FIXTURE.read_text(encoding="utf-8"),
            ),
            plan=MODULE.EnrollmentPlanSnapshot(rows=()),
            policy=MODULE.CharterRuleExtractionPolicy(version="legacy-v1"),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertFalse(result.succeeded)
        self.assertEqual(result.failure.code, "RULE_MODEL_FAILED")
        self.assertEqual(result.failure.message, "gateway unavailable")
        self.assertIs(result.failure.cause, failure)
        self.assertEqual(result.parsed_chunk_count, 1)

    def test_deterministic_physical_rule_replaces_model_duplicate(
        self,
    ) -> None:
        text = (
            "第一章 体检要求\n"
            "1.轻度色觉异常(俗称色弱)不能录取的专业："
            "农学等专业。"
        )
        rule = {
            "rule_key": "model-color-weak",
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": {
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "university_id": 1001,
                "major_codes": ["16"],
            },
            "required_profile_fields": [
                "physical_exam.color_vision"
            ],
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_vision",
                "value": "COLOR_WEAK",
            },
            "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
        }
        model = ScriptedRuleModel(
            {
                "charter:00000000-0000-0000-0000-000000000001:c0000": {
                    "clause_classification": "HARD_REQUIREMENT",
                    "rules": [rule],
                }
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id="00000000-0000-0000-0000-000000000001",
                title="验收测试大学2025年普通本科招生章程",
                school_name="验收测试大学",
                school_id="31",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类",),
                batches=("本科批",),
                text=text,
            ),
            plan=MODULE.EnrollmentPlanSnapshot(
                rows=(
                    {
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "16",
                        "major_name": "农学",
                        "major_note": "",
                    },
                )
            ),
            policy=MODULE.CharterRuleExtractionPolicy(version="legacy-v1"),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertTrue(result.succeeded)
        weak_candidates = [
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["expression"]["value"]
            == "COLOR_WEAK"
        ]
        self.assertEqual(len(weak_candidates), 1)
        self.assertEqual(
            weak_candidates[0]["normalized_rule"]["scope"]["major_codes"],
            ["16"],
        )
        self.assertNotIn(
            "model-color-weak",
            {
                candidate["normalized_rule"]["rule_key"]
                for candidate in result.candidates
            },
        )
        self.assertGreaterEqual(len(result.rule_templates), 1)
        self.assertEqual(
            weak_candidates[0]["rule_template_id"],
            next(
                template["template_id"]
                for template in result.rule_templates
                if template["condition"] == "color_weak"
            ),
        )

    def test_deterministic_physical_rule_keeps_different_model_scope(
        self,
    ) -> None:
        base_rule = {
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": {
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "university_id": 1001,
            },
            "required_profile_fields": [
                "physical_exam.color_vision"
            ],
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_vision",
                "value": "COLOR_WEAK",
            },
            "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
        }
        model_rule = MODULE.validate_candidate(
            {
                "doc_id": "charter:revision",
                "chunk_id": "chunk-1",
                "source_section": "第一章 > 第一条",
                "source_text": "色弱考生不得报考园林。",
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": {
                    **base_rule,
                    "rule_key": "model-color-weak",
                    "scope": {
                        **base_rule["scope"],
                        "major_codes": ["17"],
                    },
                },
                "compile_status": "VALID",
            }
        )
        deterministic_rule = MODULE.validate_candidate(
            {
                "doc_id": "charter:revision",
                "chunk_id": "chunk-1",
                "source_section": "第一章 > 第一条",
                "source_text": "色弱考生不得报考园林。",
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": {
                    **base_rule,
                    "rule_key": "physical-color-weak",
                    "scope": {
                        **base_rule["scope"],
                        "major_codes": ["16"],
                    },
                },
                "compile_status": "VALID",
            }
        )
        deterministic_rule["source_priority"] = 0

        result = MODULE.prefer_deterministic_physical_candidates(
            [model_rule],
            [deterministic_rule],
        )

        self.assertEqual(len(result), 2)
        self.assertEqual(
            {
                tuple(
                    candidate["normalized_rule"]["scope"]["major_codes"]
                )
                for candidate in result
            },
            {("16",), ("17",)},
        )

    def test_explicit_foreign_language_scope_uses_exact_plan_names(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第十条 英语专业限招英语语种考生。"
        )
        model = ScriptedRuleModel(
            {
                "charter:00000000-0000-0000-0000-000000000001:c0000": {
                    "clause_classification": "HARD_REQUIREMENT",
                    "rules": [
                        {
                            "rule_key": "english-only",
                            "rule_type": "OTHER_HARD",
                            "scope": {},
                            "required_profile_fields": [
                                "foreign_language"
                            ],
                            "expression": {
                                "op": "NEQ",
                                "field": "foreign_language",
                                "value": "英语",
                            },
                            "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
                        }
                    ],
                }
            }
        )
        request = MODULE.CharterRuleExtractionRequest(
            charter=MODULE.ParsedCharter(
                source_revision_id="00000000-0000-0000-0000-000000000001",
                title="验收测试大学2025年普通本科招生章程",
                school_name="验收测试大学",
                school_id="31",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("历史类",),
                batches=("本科批",),
                text=text,
            ),
            plan=MODULE.EnrollmentPlanSnapshot(
                rows=(
                    {
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "英语",
                        "major_note": "",
                    },
                    {
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "12",
                        "major_name": "商务英语",
                        "major_note": "",
                    },
                )
            ),
            policy=MODULE.CharterRuleExtractionPolicy(version="legacy-v1"),
            rule_model=model,
        )

        result = MODULE.LegacyCharterRuleExtraction().extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(
            result.candidates[0]["normalized_rule"]["scope"]["major_codes"],
            ["11"],
        )
        self.assertIn(
            "英语专业限招英语语种考生",
            result.candidates[0]["normalized_rule"]["evidence_text"],
        )


if __name__ == "__main__":
    unittest.main()
