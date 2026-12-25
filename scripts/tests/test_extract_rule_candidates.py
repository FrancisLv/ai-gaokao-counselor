from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "extract_rule_candidates.py"
)
SPEC = importlib.util.spec_from_file_location(
    "extract_rule_candidates",
    SCRIPT_PATH,
)
assert SPEC is not None and SPEC.loader is not None
extractor = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = extractor
SPEC.loader.exec_module(extractor)


class RuleExtractionRunnerTests(unittest.TestCase):
    def test_context_prefilter_request_serializes_clause_contexts(
        self,
    ):
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                return extractor.llmgw_pb2.ChatResponse(
                    structured_output={"contexts": []},
                )

        stub = FakeStub()
        context = SimpleNamespace(
            context_id="rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
            grouping_version="complete-clause-context-v2",
            section_path="九、录取原则 > 第十三条",
            start=0,
            end=20,
            text="第十三条 专业要求\n（1）说明。",
            text_sha256="a" * 64,
            members=(
                SimpleNamespace(
                    unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    state="OPEN",
                    start=0,
                    end=9,
                    relative_start=0,
                    relative_end=9,
                    unit_type="ARTICLE",
                    unit_role="BODY",
                    text="第十三条 专业要求",
                    text_sha256="b" * 64,
                    blocking_cue_kinds=(),
                ),
                SimpleNamespace(
                    unit_id="rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
                    state="LOCKED",
                    start=10,
                    end=20,
                    relative_start=10,
                    relative_end=20,
                    unit_type="ITEM",
                    unit_role="BODY",
                    text="（1）说明。",
                    text_sha256="c" * 64,
                    blocking_cue_kinds=("PHYSICAL_EXAM",),
                ),
            ),
        )
        request = SimpleNamespace(
            request_id="prefilter-context-request",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(),
            clause_contexts=(context,),
            prompt_key="m8_rule_prefilter_units",
            prompt_version="v5",
            schema_key="m8_rule_prefilter_units_v2",
            schema_version="v2",
        )

        extractor.prefilter_source_units(
            stub,
            batch_id="batch-id",
            config_release_id="release-id",
            session_id="session-id",
            run_id="run-id",
            request=request,
        )

        serialized = json.loads(
            stub.request.prompt_variables["clause_contexts_json"]
        )
        self.assertEqual(len(serialized), 1)
        self.assertEqual(
            serialized[0]["context_id"],
            "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
        )
        self.assertEqual(
            [member["state"] for member in serialized[0]["members"]],
            ["OPEN", "LOCKED"],
        )
        self.assertEqual(
            serialized[0]["members"][1]["blocking_cue_kinds"],
            ["PHYSICAL_EXAM"],
        )
        self.assertNotIn("units_json", stub.request.prompt_variables)
        self.assertEqual(stub.request.prompt_template_version, "v5")
        self.assertEqual(
            stub.request.response_schema_version,
            "v2",
        )

    def test_source_unit_request_serializes_complete_clause_contexts(
        self,
    ):
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                return extractor.llmgw_pb2.ChatResponse(
                    structured_output={"units": []},
                )

        stub = FakeStub()
        context = SimpleNamespace(
            context_id="rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
            grouping_version="complete-clause-context-v2",
            grouping_basis="CLAUSE_GROUP",
            section_path="九、录取原则 > 第十三条",
            start=0,
            end=20,
            text="第十三条 专业要求\n（1）化学专业限报。",
            text_sha256="a" * 64,
            lead_unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
            members=(
                SimpleNamespace(
                    unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    start=0,
                    end=9,
                    relative_start=0,
                    relative_end=9,
                    unit_type="ARTICLE",
                    unit_role="BODY",
                    state="OPEN",
                    text="第十三条 专业要求",
                    text_sha256="b" * 64,
                ),
                SimpleNamespace(
                    unit_id="rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
                    start=10,
                    end=20,
                    relative_start=10,
                    relative_end=20,
                    unit_type="ITEM",
                    unit_role="BODY",
                    state="OPEN",
                    text="（1）化学专业限报。",
                    text_sha256="c" * 64,
                ),
                SimpleNamespace(
                    unit_id="rsu_cccccccccccccccccccccccc",
                    start=21,
                    end=30,
                    relative_start=21,
                    relative_end=30,
                    unit_type="ITEM",
                    unit_role="BODY",
                    state="LOCKED",
                    text="（2）计算机专业限报。",
                    text_sha256="d" * 64,
                ),
            ),
        )
        requested_unit = SimpleNamespace(
            unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
            rule_group_id="rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
            section_path="九、录取原则 > 第十三条",
            unit_type="ARTICLE",
            text="第十三条 专业要求",
            text_sha256="b" * 64,
            context_text="",
        )
        request = SimpleNamespace(
            request_id="request-with-context",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(requested_unit,),
            clause_contexts=(context,),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
            feedback_context="",
            validation_feedback="",
            prompt_key="m8_rule_extract_units",
            prompt_version="v14",
            schema_key="m8_rule_extract_units_v9",
            schema_version="v1",
            max_tokens=8192,
        )

        extractor.extract_source_units(
            stub,
            batch_id="batch-id",
            config_release_id="release-id",
            session_id="session-id",
            run_id="run-id",
            request=request,
        )

        serialized = json.loads(
            stub.request.prompt_variables["clause_contexts_json"]
        )
        self.assertEqual(len(serialized), 1)
        self.assertEqual(
            serialized[0]["context_id"],
            "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
        )
        self.assertEqual(
            serialized[0]["grouping_version"],
            "complete-clause-context-v2",
        )
        self.assertEqual(
            [member["state"] for member in serialized[0]["members"]],
            ["OPEN", "OPEN", "LOCKED"],
        )
        self.assertEqual(
            [
                member["requested"]
                for member in serialized[0]["members"]
            ],
            [True, False, False],
        )
        self.assertEqual(
            serialized[0]["members"][0]["text"],
            "第十三条 专业要求",
        )

    def test_source_unit_request_serializes_fallback_context_metadata(
        self,
    ):
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                return extractor.llmgw_pb2.ChatResponse(
                    structured_output={"units": []},
                )

        stub = FakeStub()
        context = SimpleNamespace(
            context_id="rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
            grouping_version="complete-clause-context-v2",
            grouping_basis="CLAUSE_GROUP",
            section_path="九、录取原则 > 第十三条",
            start=10,
            end=80,
            text="第十三条 专业要求\n（3）化学专业限报。",
            text_sha256="a" * 64,
            lead_unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
            split_index=1,
            split_count=3,
            fallback_reason="CONTEXT_SIZE_FALLBACK",
            original_context_length=200,
            original_context_text_sha256="e" * 64,
            parent_member_ids=("rsu_aaaaaaaaaaaaaaaaaaaaaaaa",),
            owned_member_ids=("rsu_cccccccccccccccccccccccc",),
            members=(
                SimpleNamespace(
                    unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    start=10,
                    end=20,
                    relative_start=0,
                    relative_end=10,
                    unit_type="ARTICLE",
                    unit_role="BODY",
                    state="OPEN",
                    text="第十三条 专业要求",
                    text_sha256="b" * 64,
                ),
                SimpleNamespace(
                    unit_id="rsu_cccccccccccccccccccccccc",
                    start=21,
                    end=80,
                    relative_start=11,
                    relative_end=70,
                    unit_type="ITEM",
                    unit_role="BODY",
                    state="OPEN",
                    text="（3）化学专业限报。",
                    text_sha256="d" * 64,
                ),
            ),
        )
        requested_unit = SimpleNamespace(
            unit_id="rsu_cccccccccccccccccccccccc",
            rule_group_id="rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
            section_path="九、录取原则 > 第十三条",
            unit_type="ITEM",
            text="（3）化学专业限报。",
            text_sha256="d" * 64,
            context_text="",
        )
        request = SimpleNamespace(
            request_id="fallback-context-request",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(requested_unit,),
            clause_contexts=(context,),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
            feedback_context="",
            validation_feedback="",
            prompt_key="m8_rule_extract_units",
            prompt_version="v14",
            schema_key="m8_rule_extract_units_v9",
            schema_version="v1",
            max_tokens=8192,
        )

        extractor.extract_source_units(
            stub,
            batch_id="batch-id",
            config_release_id="release-id",
            session_id="session-id",
            run_id="run-id",
            request=request,
        )

        serialized = json.loads(
            stub.request.prompt_variables["clause_contexts_json"]
        )[0]
        self.assertEqual(
            serialized["context_id"],
            "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
        )
        self.assertEqual(serialized["split_index"], 1)
        self.assertEqual(serialized["split_count"], 3)
        self.assertEqual(
            serialized["fallback_reason"],
            "CONTEXT_SIZE_FALLBACK",
        )
        self.assertEqual(serialized["original_context_length"], 200)
        self.assertEqual(
            serialized["original_context_text_sha256"],
            "e" * 64,
        )
        self.assertEqual(
            serialized["parent_member_ids"],
            ["rsu_aaaaaaaaaaaaaaaaaaaaaaaa"],
        )
        self.assertEqual(
            serialized["owned_member_ids"],
            ["rsu_cccccccccccccccccccccccc"],
        )
        self.assertEqual(
            [
                member["requested"]
                for member in serialized["members"]
            ],
            [False, True],
        )

    def test_source_unit_prompt_profile_fields_match_registered_schema(
        self,
    ):
        from import_rule_extraction_candidates import DEFAULT_PROFILE_FIELDS

        seed_path = Path(__file__).resolve().parents[1] / "seed_llm_release.py"
        seed_spec = importlib.util.spec_from_file_location(
            "seed_llm_release_profile_field_contract",
            seed_path,
        )
        assert seed_spec is not None and seed_spec.loader is not None
        seed_module = importlib.util.module_from_spec(seed_spec)
        sys.modules[seed_spec.name] = seed_module
        seed_spec.loader.exec_module(seed_module)

        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                return extractor.llmgw_pb2.ChatResponse(
                    structured_output={"units": []},
                )

        stub = FakeStub()
        request = SimpleNamespace(
            request_id="request-digest",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(),
            profile_fields=DEFAULT_PROFILE_FIELDS,
            candidate_plan_text="",
            extraction_skill="",
            feedback_context="",
            validation_feedback="",
            prompt_key=seed_module.RULE_EXTRACT_UNITS_PROMPT_KEY,
            prompt_version=(
                seed_module.RULE_EXTRACT_UNITS_PROMPT_VERSION
            ),
            schema_key=seed_module.RULE_EXTRACT_UNITS_SCHEMA_KEY,
            schema_version="v1",
            max_tokens=8192,
        )
        extractor.extract_source_units(
            stub,
            batch_id="batch-id",
            config_release_id="release-id",
            session_id="session-id",
            run_id="run-id",
            request=request,
        )

        prompt_fields = stub.request.prompt_variables["profile_fields"]
        prompt_keys = {
            entry.split(":", 1)[0]
            for entry in prompt_fields.split("; ")
        }
        schema = seed_module.rule_extract_units_schema()
        schema_keys = set(
            schema["properties"]["units"]["items"]["properties"]["rules"][
                "items"
            ]["properties"]["required_profile_fields"]["items"]["enum"]
        )
        self.assertEqual(prompt_keys, schema_keys)
        for excluded in (
            "household_province",
            "school_registration_province",
            "subjects",
        ):
            self.assertNotIn(excluded, prompt_keys)

    def test_source_snapshot_is_stable_and_content_sensitive(self):
        rows = [
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "text_sha256": "a" * 64,
                "text": "英语专业只招英语语种考生。",
            }
        ]
        first = extractor.source_snapshot_sha256(rows)
        second = extractor.source_snapshot_sha256(rows)
        rows[0]["text"] = "色盲考生不得报考。"
        third = extractor.source_snapshot_sha256(rows)
        self.assertEqual(first, second)
        self.assertNotEqual(first, third)
        rows[0]["text"] = "英语专业只招英语语种考生。"
        rows[0]["section_path"] = "第二章 录取规则 > 第五条"
        fourth = extractor.source_snapshot_sha256(rows)
        self.assertNotEqual(first, fourth)

    def test_advisory_output_is_not_promoted_to_a_hard_rule(self):
        rows = extractor.candidate_rows(
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "section_path": "体检要求",
                "text": "色觉异常考生慎重报考。",
            },
            {
                "clause_classification": "ADVISORY",
                "rules": [
                    {
                        "rule_key": "should-not-be-used",
                    }
                ],
                "review_note": "建议性表述",
            },
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["clause_classification"], "ADVISORY")
        self.assertIsNone(rows[0]["normalized_rule"])

    def test_unmapped_hard_requirement_is_retained_for_manual_review(self):
        rows = extractor.candidate_rows(
            {
                "doc_id": "doc-1",
                "chunk_id": "chunk-1",
                "section_path": "",
                "text": "色盲考生不得报考农学。",
            },
            {
                "clause_classification": "HARD_REQUIREMENT",
                "rules": [],
                "review_note": "专业代码无法唯一映射",
            },
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["clause_classification"], "UNSUPPORTED")
        self.assertEqual(rows[0]["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(rows[0]["requires_manual_review"])
        self.assertIn("HARD_REQUIREMENT_UNMAPPED", rows[0]["compile_reason"])

    def test_source_units_forward_feedback_and_classify_finish_length(
        self,
    ):
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return extractor.llmgw_pb2.ChatResponse(
                    finish_reason="length",
                    usage=extractor.llmgw_pb2.Usage(
                        output_tokens=8192,
                    ),
                )

        stub = FakeStub()
        request = SimpleNamespace(
            request_id="request-digest",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
            feedback_context="",
            validation_feedback="上次输出缺少必需字段。",
            prompt_key="m8_rule_extract_units",
            prompt_version="v7",
            schema_key="m8_rule_extract_units_v4",
            schema_version="v1",
            max_tokens=8192,
        )

        with self.assertRaisesRegex(
            ValueError,
            "RULE_MODEL_OUTPUT_TRUNCATED.*output_tokens=8192",
        ):
            extractor.extract_source_units(
                stub,
                batch_id="batch-id",
                config_release_id="release-id",
                session_id="session-id",
                run_id="run-id",
                request=request,
            )

        self.assertEqual(stub.request.max_tokens, 8192)
        self.assertEqual(
            stub.request.prompt_variables["validation_feedback"],
            "上次输出缺少必需字段。",
        )


if __name__ == "__main__":
    unittest.main()
