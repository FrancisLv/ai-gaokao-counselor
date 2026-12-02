import importlib.util
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "process_charter_extractions.py"
SPEC = importlib.util.spec_from_file_location(
    "process_charter_extractions",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CharterExtractionWorkerTests(unittest.TestCase):
    def test_loads_active_major_alias_resolutions_for_binding(self) -> None:
        class FakeConnection:
            def execute(self, _query, _params):
                return self

            def fetchall(self):
                return [("生物科学(师范)", "生物科学")]

        aliases = MODULE.load_binding_alias_resolutions(
            FakeConnection(),
            release_id="release-hunan",
            province="湖南",
            application_year=2025,
        )

        self.assertEqual(aliases, {"生物科学(师范)": "生物科学"})

    def test_rule_audit_findings_are_preserved_for_review(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "status": "COMPLETE",
                        "findings": [
                            {
                                "kind": "MISSING_REQUIREMENT",
                                "source_quote": "色盲考生不得报考农学。",
                                "reason": "抽取结果遗漏该限制。",
                            }
                        ],
                        "review_note": "发现遗漏",
                    }
                )

        stub = FakeStub()
        result = MODULE.audit_extraction(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            chunk={
                "chunk_id": "chunk-1",
                "text": "色盲考生不得报考农学。",
                "text_sha256": "a" * 64,
            },
            extraction_output={"clause_classification": "NOT_RELEVANT", "rules": []},
            profile_fields={},
            candidate_plan_text="",
        )

        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["review_note"], "发现遗漏")
        self.assertEqual(stub.request.timeout_ms, 0)

    def test_rule_extract_uses_server_configured_timeout(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "clause_classification": "NOT_RELEVANT",
                        "rules": [],
                    }
                )

        stub = FakeStub()
        result = MODULE.extract_clause(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            chunk={
                "chunk_id": "chunk-1",
                "text": "第一章 总则。",
                "text_sha256": "a" * 64,
            },
            profile_fields={},
            candidate_plan_text="",
        )

        self.assertEqual(result["clause_classification"], "NOT_RELEVANT")
        self.assertEqual(stub.request.timeout_ms, 0)

    def test_worker_rejects_config_release_without_audit_role(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CONFIG_RELEASE_MISSING_ROLES:rule_audit",
        ):
            MODULE.validate_worker_roles({"rule_extract"})

    def test_audit_findings_force_rules_in_the_chunk_to_manual_review(self) -> None:
        candidates = [
            {
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": {"rule_key": "color-rule"},
                "compile_status": "PENDING",
                "compile_reason": "",
            }
        ]
        reviewed = MODULE.apply_omission_audit_to_candidates(
            candidates,
            [
                {
                    "kind": "WRONG_FIELD",
                    "source_quote": "不能准确识别红黄蓝绿紫",
                    "reason": "颜色识别能力不能映射为色盲",
                }
            ],
        )
        self.assertEqual(reviewed[0]["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(reviewed[0]["requires_manual_review"])
        self.assertIn(
            "OMISSION_AUDIT_WRONG_FIELD",
            reviewed[0]["compile_reason"],
        )

    def test_deterministic_physical_rules_replace_llm_duplicates(self) -> None:
        llm_rule = {
            "clause_classification": "HARD_REQUIREMENT",
            "normalized_rule": {
                "rule_type": "PHYSICAL_RESTRICTION",
                "expression": {
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
            },
        }
        info = {"clause_classification": "NOT_RELEVANT", "normalized_rule": None}
        deterministic = {
            "clause_classification": "HARD_REQUIREMENT",
            "normalized_rule": {
                "rule_type": "PHYSICAL_RESTRICTION",
                "expression": {
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
                "scope": {"major_codes": ["16"]},
            },
        }
        got = MODULE.prefer_deterministic_physical_candidates(
            [llm_rule, info],
            [deterministic],
        )
        self.assertEqual(len(got), 2)
        self.assertIs(got[0], info)
        self.assertIs(got[1], deterministic)

    def test_gateway_transport_failure_marks_outstanding_item_failed(self) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.UNAVAILABLE

            def details(self):
                return "gateway unavailable"

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则",
        }
        mark_failed = Mock()
        with (
            patch.object(MODULE.psycopg, "connect", return_value=FakeConnection()),
            patch.object(MODULE, "chunk_text", return_value=["第一章 总则"]),
            patch.object(MODULE, "extraction_chunks", return_value=[{"chunk_id": "c1"}]),
            patch.object(MODULE, "source_snapshot_sha256", return_value="a" * 64),
            patch.object(MODULE, "ensure_import_release", return_value="target-release"),
            patch.object(MODULE, "load_profile_fields", return_value={"field": {}}),
            patch.object(MODULE, "load_candidate_plan", return_value=([], "plan")),
            patch.object(
                MODULE,
                "create_batch",
                return_value=("batch-id", "session-id", "run-id"),
            ),
            patch.object(MODULE, "extract_clause", side_effect=FakeRpcError()),
            patch.object(MODULE, "finish_internal_run"),
            patch.object(MODULE, "complete_extraction_batch"),
            patch.object(MODULE, "mark_failed", mark_failed),
        ):
            with self.assertRaises(FakeRpcError):
                MODULE.process_charter_batch(
                    "postgresql://test",
                    [item],
                    stub=object(),
                    config_release_id="config-release",
                    created_by="worker",
                    model_id="deepseek-v4-pro",
                )

        mark_failed.assert_called_once()
        self.assertEqual(mark_failed.call_args.kwargs["item"], item)
        self.assertIn(
            "EXTRACTION_ABORTED",
            mark_failed.call_args.kwargs["error"],
        )

    def test_watch_loop_keeps_polling_until_stopped(self) -> None:
        calls: list[int] = []
        stop_event = threading.Event()

        def process_once() -> dict[str, int]:
            calls.append(len(calls) + 1)
            if len(calls) == 2:
                stop_event.set()
            return {"processed": 0}

        MODULE.run_watch_loop(
            process_once,
            poll_interval=0,
            stop_event=stop_event,
            wait=lambda _: None,
        )

        self.assertEqual(calls, [1, 2])

    def test_chunk_text_keeps_content_and_respects_limit(self) -> None:
        text = "\n".join(
            [
                "第一章 总则",
                "第一条 " + "甲" * 320,
                "第二条 " + "乙" * 320,
            ]
        )
        chunks = MODULE.chunk_text(text, max_chars=300)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertTrue(all(len(chunk) <= 300 for chunk in chunks))
        self.assertIn("第一章 总则", chunks[0])
        self.assertEqual("".join(chunks).count("甲"), 320)
        self.assertEqual("".join(chunks).count("乙"), 320)

    def test_schema_rejection_is_retained_as_manual_review_candidate(self) -> None:
        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.FAILED_PRECONDITION

            def details(self):
                return "供应商输出不符合已注册 response schema"

        error = FakeRpcError()
        self.assertTrue(MODULE.is_rule_extract_schema_rejection(error))
        chunk = {
            "doc_id": "doc-1",
            "chunk_id": "chunk-1",
            "section_path": "",
            "text": "色盲考生不得报考该专业。",
        }
        candidate = MODULE.schema_rejection_candidate(
            chunk,
            error,
            None,
        )
        self.assertEqual(candidate["clause_classification"], "UNSUPPORTED")
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "RULE_EXTRACT_SCHEMA_REJECTED",
            candidate["compile_reason"],
        )
        self.assertEqual(candidate["source_text"], chunk["text"])


if __name__ == "__main__":
    unittest.main()
