from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "import_rule_extraction_candidates.py"
)
SCRIPT_DIR = str(SCRIPT_PATH.parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
SPEC = importlib.util.spec_from_file_location(
    "import_rule_extraction_candidates",
    SCRIPT_PATH,
)
assert SPEC is not None and SPEC.loader is not None
imported = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = imported
SPEC.loader.exec_module(imported)

text_sha256 = imported.text_sha256
validate_batch = imported.validate_batch
validate_candidate = imported.validate_candidate


def candidate(**overrides):
    value = {
        "doc_id": "doc-1",
        "chunk_id": "chunk-1",
        "source_text": "英语专业只招英语语种考生。",
        "clause_classification": "HARD_REQUIREMENT",
        "normalized_rule": {
            "rule_key": "foreign-language-only",
            "rule_type": "OTHER_HARD",
            "scope": {},
            "required_profile_fields": ["foreign_language"],
            "expression": {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
            "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
        },
    }
    value.update(overrides)
    return value


class RuleExtractionImportTests(unittest.TestCase):
    def test_foreign_language_score_source_alignment_is_language_neutral(
        self,
    ) -> None:
        generic_rule = {
            "required_profile_fields": ["single_subject_scores.外语"],
            "expression": {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.外语",
                    "value": 120,
                },
            },
        }
        english_rule = {
            "required_profile_fields": ["single_subject_scores.英语"],
            "expression": {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.英语",
                    "value": 120,
                },
            },
        }
        source = "外培计划专业外语单科成绩不得低于120分。"

        self.assertEqual(
            imported.validate_source_alignment(generic_rule, source),
            [],
        )
        self.assertTrue(
            imported.validate_source_alignment(english_rule, source)
        )

    def test_academic_unit_scope_requires_unit_names_and_empty_majors(
        self,
    ) -> None:
        unit_name = "北京工业大学北京-都柏林国际学院"
        value = candidate(
            source_text=f"{unit_name}录取考生的外语单科成绩不得低于110分。",
        )
        value["normalized_rule"].update(
            {
                "scope_basis": "NAMED_ACADEMIC_UNITS",
                "major_names": [],
                "special_plan_names": [],
                "academic_unit_names": [unit_name],
            }
        )

        parsed = validate_candidate(value)
        self.assertIn(parsed["compile_status"], {"PENDING", "VALID"})

        value["normalized_rule"]["major_names"] = ["电子信息工程"]
        rejected = validate_candidate(value)
        self.assertEqual(rejected["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "NAMED_ACADEMIC_UNITS requires empty major_names",
            rejected["compile_reason"],
        )

    def test_academic_unit_scope_must_be_quoted_by_source(self) -> None:
        value = candidate(
            source_text="录取考生的外语单科成绩不得低于110分。",
        )
        value["normalized_rule"].update(
            {
                "scope_basis": "NAMED_ACADEMIC_UNITS",
                "major_names": [],
                "special_plan_names": [],
                "academic_unit_names": [
                    "北京工业大学北京-都柏林国际学院"
                ],
            }
        )

        rejected = validate_candidate(value)

        self.assertEqual(rejected["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "source text does not mention this academic unit",
            rejected["compile_reason"],
        )

    def test_academic_unit_names_are_rejected_outside_their_scope(
        self,
    ) -> None:
        value = candidate(
            source_text="北京工业大学北京-都柏林国际学院录取要求。",
        )
        value["normalized_rule"].update(
            {
                "scope_basis": "NAMED_MAJORS",
                "major_names": ["电子信息工程"],
                "academic_unit_names": [
                    "北京工业大学北京-都柏林国际学院"
                ],
            }
        )

        rejected = validate_candidate(value)

        self.assertEqual(rejected["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "academic_unit_names requires scope_basis=NAMED_ACADEMIC_UNITS",
            rejected["compile_reason"],
        )

    def test_audit_finding_index_is_preserved_for_disposition(self) -> None:
        candidate_value = validate_candidate(
            {
                "chunk_id": "chunk-1",
                "source_section": "录取规则",
                "source_text": "色盲考生不得报考农学。",
                "clause_classification": "UNSUPPORTED",
                "normalized_rule": None,
                "compile_status": "NEEDS_REVIEW",
                "compile_reason": "OMISSION_AUDIT_WRONG_FIELD: 原因",
                "requires_manual_review": True,
                "audit_finding_index": 2,
            },
            profile_fields=imported.DEFAULT_PROFILE_FIELDS,
            plan_rows=[],
        )

        self.assertEqual(candidate_value["audit_finding_index"], 2)

    def test_candidate_hash_is_derived_from_source(self):
        parsed = validate_candidate(candidate())
        self.assertEqual(
            parsed["source_sha256"],
            text_sha256(parsed["source_text"]),
        )

    def test_hard_requirement_requires_a_rule_draft(self):
        with self.assertRaisesRegex(ValueError, "normalized_rule"):
            validate_candidate(candidate(normalized_rule=None))

    def test_unknown_profile_field_is_kept_for_review_but_not_compiled(self):
        value = candidate()
        value["normalized_rule"]["required_profile_fields"] = [
            "gaokao_subject_scores"
        ]
        value["normalized_rule"]["expression"] = {
            "op": "GTE",
            "field": "gaokao_subject_scores",
            "value": 120,
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("profile catalog", parsed["compile_reason"])

    def test_invalid_expression_envelope_is_needs_review(self):
        value = candidate()
        value["normalized_rule"]["required_profile_fields"] = [
            "foreign_language"
        ]
        value["normalized_rule"]["expression"] = {
            "type": "AND",
            "operands": [
                {
                    "field": "foreign_language",
                    "value": "英语",
                }
            ],
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("operator is required", parsed["compile_reason"])

    def test_major_name_in_major_code_is_needs_review(self):
        value = candidate()
        value["normalized_rule"]["scope"] = {
            "major_code": "临床医学（中外合作办学）"
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("plan code", parsed["compile_reason"])

    def test_valid_single_subject_rule_remains_pending(self):
        value = candidate(
            source_text="英语单科成绩不低于120分。"
        )
        value["normalized_rule"] = {
            "rule_key": "english-single-subject-120",
            "rule_type": "SINGLE_SUBJECT_MIN",
            "scope": {
                "province": "湖南",
                "application_year": 2025,
                "batch": "本科批",
                "university_id": 1001,
            },
            "required_profile_fields": ["single_subject_scores.英语"],
            "expression": {
                "op": "GTE",
                "field": "single_subject_scores.英语",
                "value": 120,
            },
            "reason_code": "SINGLE_SUBJECT_ENGLISH_BELOW_MIN",
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "PENDING")
        self.assertEqual(parsed["compile_reason"], "")

    def test_subject_match_requires_subjects_and_category_fields(self):
        value = candidate(
            source_text=(
                "选考科目要求："
                "物理，化学（2门科目考生均须选考方可报考）"
            ),
        )
        value["normalized_rule"].update(
            {
                "rule_type": "SUBJECT_REQUIREMENT",
                "required_profile_fields": ["subjects"],
                "expression": {
                    "op": "NOT",
                    "child": {
                        "op": "SUBJECT_MATCH",
                        "subject_req": "首选物理，再选化学",
                    },
                },
            }
        )

        rejected = validate_candidate(value)

        self.assertEqual(rejected["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "required_profile_fields must exactly match",
            rejected["compile_reason"],
        )

        value["normalized_rule"]["required_profile_fields"] = [
            "subjects",
            "category",
        ]
        accepted = validate_candidate(value)
        self.assertIn(
            accepted["compile_status"],
            {"PENDING", "VALID"},
        )

    def test_integral_float_from_protobuf_json_is_normalized(self):
        value = candidate(
            source_text="英语单科成绩不低于120分。"
        )
        value["normalized_rule"] = {
            "rule_key": "english-single-subject-120",
            "rule_type": "SINGLE_SUBJECT_MIN",
            "scope": {
                "application_year": 2025.0,
                "university_id": 1001.0,
            },
            "required_profile_fields": ["single_subject_scores.英语"],
            "expression": {
                "op": "GTE",
                "field": "single_subject_scores.英语",
                "value": 120.0,
            },
            "reason_code": "SINGLE_SUBJECT_ENGLISH_BELOW_MIN",
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "PENDING")
        self.assertEqual(
            parsed["normalized_rule"]["scope"]["application_year"],
            2025,
        )
        self.assertEqual(
            parsed["normalized_rule"]["expression"]["value"],
            120,
        )

    def test_major_name_in_major_group_is_needs_review(self):
        value = candidate()
        value["normalized_rule"]["scope"] = {
            "major_group": "船舶与海洋工程(中外合作办学项目)"
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("plan group code", parsed["compile_reason"])

    def test_scope_codes_must_exist_in_the_current_plan(self):
        value = candidate()
        value["normalized_rule"]["scope"] = {
            "category": "物理类",
            "batch": "本科批",
            "major_group": "（102）",
            "major_code": "9",
        }
        parsed = validate_candidate(
            value,
            plan_rows=[
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（101）",
                    "major_code": "1",
                    "major_name": "英语",
                }
            ],
        )
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("does not match the 2025 plan", parsed["compile_reason"])

    def test_plan_group_parentheses_are_canonicalized(self):
        value = candidate()
        value["normalized_rule"]["scope"] = {
            "category": "物理类",
            "batch": "本科批",
            "major_group": "105",
            "major_code": "21",
        }
        parsed = validate_candidate(
            value,
            plan_rows=[
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（105）",
                    "major_code": "21",
                    "major_name": "商务英语",
                }
            ],
        )
        self.assertEqual(parsed["compile_status"], "PENDING")
        self.assertEqual(
            parsed["normalized_rule"]["scope"]["major_group"],
            "（105）",
        )

    def test_scope_can_bind_a_rule_to_multiple_plan_majors(self):
        value = candidate(
            source_text="色弱考生不能录取到农学、园艺。",
        )
        value["normalized_rule"] = {
            "rule_key": "color-weak-multiple-majors",
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": {
                "category": "物理类",
                "batch": "本科批",
                "major_group": "103",
                "major_codes": ["16", "18"],
            },
            "required_profile_fields": ["physical_exam.color_vision"],
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_vision",
                "value": "COLOR_WEAK",
            },
            "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
        }
        parsed = validate_candidate(
            value,
            plan_rows=[
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（103）",
                    "major_code": "16",
                    "major_name": "农学",
                },
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（103）",
                    "major_code": "18",
                    "major_name": "园艺",
                },
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（103）",
                    "major_code": "19",
                    "major_name": "植物保护",
                },
            ],
        )
        self.assertEqual(parsed["compile_status"], "PENDING")
        self.assertEqual(
            parsed["normalized_rule"]["scope"]["major_codes"],
            ["16", "18"],
        )

    def test_scope_rejects_unknown_or_duplicate_major_codes(self):
        value = candidate()
        value["normalized_rule"]["scope"] = {
            "category": "物理类",
            "batch": "本科批",
            "major_codes": ["16", "16", "99"],
        }
        parsed = validate_candidate(
            value,
            plan_rows=[
                {
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（103）",
                    "major_code": "16",
                    "major_name": "农学",
                }
            ],
        )
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("unique", parsed["compile_reason"])
        self.assertIn("do not match", parsed["compile_reason"])

    def test_scope_field_is_not_allowed_as_applicant_fact(self):
        value = candidate()
        value["normalized_rule"]["required_profile_fields"] = [
            "application_year"
        ]
        value["normalized_rule"]["expression"] = {
            "op": "GTE",
            "field": "application_year",
            "value": 2003,
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("profile catalog", parsed["compile_reason"])

    def test_source_must_support_the_referenced_fact_type(self):
        value = candidate(
            source_text="报考人员应为未婚。",
        )
        value["normalized_rule"] = {
            "rule_key": "graduate-status-misuse",
            "rule_type": "OTHER_HARD",
            "scope": {},
            "required_profile_fields": ["graduate_status"],
            "expression": {
                "op": "EQ",
                "field": "graduate_status",
                "value": "PREVIOUS",
            },
            "reason_code": "MARITAL_STATUS",
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "source text does not contain this fact type",
            parsed["compile_reason"],
        )

    def test_drawing_foundation_requires_source_support(self):
        value = candidate(
            source_text="报考风景园林专业的考生，需要有绘画基础。",
        )
        value["normalized_rule"] = {
            "rule_key": "drawing-foundation",
            "rule_type": "OTHER_HARD",
            "scope": {},
            "required_profile_fields": ["aptitude.drawing_foundation"],
            "expression": {
                "op": "NEQ",
                "field": "aptitude.drawing_foundation",
                "value": "CONFIRMED",
            },
            "reason_code": "DRAWING_FOUNDATION_REQUIRED",
        }
        self.assertIn(
            validate_candidate(value)["compile_status"],
            {"PENDING", "VALID"},
        )

        value["source_text"] = "报考风景园林专业的考生，应慎重填报。"
        rejected = validate_candidate(value)
        self.assertEqual(rejected["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "aptitude.drawing_foundation: "
            "source text does not contain this fact type",
            rejected["compile_reason"],
        )

    def test_positive_color_recognition_supports_discrimination_fact(
        self,
    ) -> None:
        source = (
            "交通运输（中外合作办学）专业要求无色盲，"
            "能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色。"
        )
        rule = {
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_discrimination",
                "value": "IMPAIRED",
            }
        }

        self.assertEqual(
            imported.validate_source_alignment(rule, source),
            [],
        )

    def test_single_colour_recognition_is_not_color_weak(self):
        value = candidate(
            source_text="会计学不招收单色识别不全的考生。",
        )
        value["normalized_rule"] = {
            "rule_key": "accounting-color-vision",
            "rule_type": "PHYSICAL_RESTRICTION",
            "scope": {},
            "required_profile_fields": ["physical_exam.color_vision"],
            "expression": {
                "op": "EQ",
                "field": "physical_exam.color_vision",
                "value": "COLOR_WEAK",
            },
            "reason_code": "COLOR_VISION_RESTRICTION",
        }
        parsed = validate_candidate(value)
        self.assertEqual(parsed["compile_status"], "NEEDS_REVIEW")
        self.assertIn("单色识别不全", parsed["compile_reason"])

    def test_advisory_clause_does_not_require_a_rule(self):
        parsed = validate_candidate(
            candidate(
                clause_classification="ADVISORY",
                normalized_rule=None,
            )
        )
        self.assertIsNone(parsed["normalized_rule"])

    def test_batch_requires_snapshot_and_registered_model_identity(self):
        parsed = validate_batch(
            {
                "source_snapshot_sha256": "a" * 64,
                "batch": {
                    "prompt_template_key": "m8_rule_extract",
                    "prompt_template_version": "v1",
                    "response_schema_key": "m8_rule_extract_v1",
                    "response_schema_version": "v1",
                    "model_id": "deepseek-v4-pro",
                },
                "candidates": [candidate()],
            }
        )
        self.assertEqual(len(parsed["candidates"]), 1)


if __name__ == "__main__":
    unittest.main()
