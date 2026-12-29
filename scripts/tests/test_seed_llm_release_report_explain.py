from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
SCRIPT = SCRIPT_DIR / "seed_llm_release.py"
SPEC = importlib.util.spec_from_file_location(
    "seed_llm_release_report_explain",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

from app.run_lifecycle import report_explain_contract as CONTRACT


class ReportExplainSeedTests(unittest.TestCase):
    def test_contract_loader_does_not_require_orchestrator_package(self) -> None:
        loaded = MODULE.load_report_explain_contract()

        self.assertEqual(
            loaded.PLAN_PROMPT_KEY,
            "m5b_report_explain_plan",
        )
        self.assertEqual(
            loaded.ANSWER_PROMPT_KEY,
            "m5b_report_explain_answer",
        )

    def test_plan_contract_whitelists_report_explain_tools(self) -> None:
        schema = CONTRACT.plan_schema()
        tool_schema = schema["properties"]["tool_calls"]["items"]

        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            set(schema["properties"]["action"]["enum"]),
            {"CALL_TOOL", "READY_TO_ANSWER"},
        )
        self.assertEqual(
            tool_schema["properties"]["name"]["enum"],
            [
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "search_bound_policy",
                "get_evidence_detail",
            ],
        )
        self.assertEqual(
            set(
                tool_schema["properties"]["arguments"]["properties"][
                    "focus"
                ]["enum"]
            ),
            set(CONTRACT.ALLOWED_TOOL_FOCUSES),
        )
        self.assertIn(
            "candidate_ref",
            tool_schema["properties"]["arguments"]["properties"],
        )
        self.assertIn(
            "query_text",
            tool_schema["properties"]["arguments"]["properties"],
        )
        evidence_ids = tool_schema["properties"]["arguments"][
            "properties"
        ]["evidence_ids"]
        self.assertEqual(evidence_ids["minItems"], 1)
        self.assertEqual(evidence_ids["maxItems"], 3)
        self.assertEqual(CONTRACT.MAX_POLICY_EVIDENCE, 5)
        self.assertEqual(CONTRACT.MAX_EVIDENCE_DETAIL, 3)
        self.assertEqual(CONTRACT.PLAN_PROMPT_VERSION, "v4")
        self.assertEqual(CONTRACT.PLAN_SCHEMA_VERSION, "v3")
        self.assertEqual(CONTRACT.ANSWER_PROMPT_VERSION, "v4")
        self.assertIn(
            "conversation_context_json",
            CONTRACT.PLAN_USER,
        )
        self.assertIn(
            "conversation_context_json",
            CONTRACT.ANSWER_USER,
        )
        self.assertIn(
            "answer_skeleton_json",
            CONTRACT.ANSWER_USER,
        )
        self.assertIn(
            "candidate_context_json",
            CONTRACT.PLAN_USER,
        )
        self.assertEqual(CONTRACT.MAX_TOOL_ROUNDS, 2)
        self.assertEqual(CONTRACT.MAX_TOOL_CALLS, 6)

    def test_answer_contract_uses_fact_placeholders(self) -> None:
        schema = CONTRACT.answer_schema()
        block_schema = schema["properties"]["blocks"]["items"]

        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            set(schema["properties"]["status"]["enum"]),
            {
                "ANSWERED",
                "CLARIFICATION_REQUIRED",
                "INSUFFICIENT_EVIDENCE",
            },
        )
        self.assertEqual(
            set(block_schema["properties"]["kind"]["enum"]),
            {"SUMMARY", "REASON", "FACT"},
        )
        self.assertIn("[[fact:<fact_id>]]", CONTRACT.ANSWER_SYSTEM)
        self.assertIn("不得直接输出阿拉伯或全角数字", CONTRACT.ANSWER_SYSTEM)
        self.assertIn("不得承诺录取", CONTRACT.ANSWER_SYSTEM)

    def test_report_explain_route_allows_minimized_principal_data(self) -> None:
        route = MODULE.report_explain_route_definition()

        self.assertEqual(route[0], "report_explain")
        self.assertEqual(
            route[1],
            MODULE.REPORT_EXPLAIN_ROUTE_VERSION,
        )
        self.assertEqual(route[2], "deepseek-v4-pro")
        self.assertEqual(route[3], ["deepseek-flash"])
        self.assertEqual(route[4], 4096)
        self.assertEqual(route[5], 20_000)
        self.assertEqual(route[6], 2)
        self.assertEqual(
            route[7],
            ("PUBLIC_DATA", "PRINCIPAL_DATA"),
        )

    def test_intent_contract_allows_optional_policy_scope_proposal(self) -> None:
        schema = MODULE.intent_schema()

        self.assertEqual(MODULE.INTENT_PROMPT_VERSION, "v7")
        self.assertEqual(MODULE.INTENT_SCHEMA_VERSION, "v6")
        self.assertNotIn(
            "policy_scope_proposal",
            schema["required"],
        )
        self.assertEqual(
            schema["properties"]["policy_scope_proposal"]["enum"],
            [
                "SCHOOL_WIDE_ENUMERATION",
                "MAJOR_GROUP",
                "NAMED_MAJOR",
                "TARGETED_POLICY",
                "UNKNOWN",
            ],
        )
        self.assertIn(
            "最终模式、范围、release 和工具由服务端裁决",
            MODULE.INTENT_SYSTEM,
        )
        self.assertIn(
            "不能指定学校、release、工具或证据范围",
            MODULE.INTENT_SYSTEM,
        )


if __name__ == "__main__":
    unittest.main()
