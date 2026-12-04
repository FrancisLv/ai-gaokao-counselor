from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import rule_binding_suggestions


class RuleBindingSuggestionTests(unittest.TestCase):
    def test_suggestion_is_limited_to_plan_rows(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return rule_binding_suggestions.llmgw_pb2.ChatResponse(
                    structured_output={
                        "suggestions": [
                            {
                                "source_major_name": "植物生产类",
                                "target_major_name": "农学",
                                "target_major_group": "01",
                                "target_major_code": "16",
                                "rationale": "计划备注包含农学方向。",
                            },
                            {
                                "source_major_name": "植物保护",
                                "target_major_name": "植物保护",
                                "target_major_group": "01",
                                "target_major_code": "99",
                                "rationale": "代码不在招生计划中。",
                            },
                        ]
                    }
                )

        stub = FakeStub()
        suggestions = rule_binding_suggestions.suggest_binding_aliases(
            stub,
            config_release_id="config-release",
            session_id="session-1",
            run_id="run-1",
            binding={
                "binding_id": "binding-1",
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
            },
            clusters=[
                {
                    "cluster_id": "cluster-1",
                    "kind": "AMBIGUOUS_MAJOR",
                    "source_major_name": "植物生产类",
                },
                {
                    "cluster_id": "cluster-2",
                    "kind": "MISSING_MAJOR",
                    "source_major_name": "植物保护",
                },
            ],
            plan_rows=[
                {
                    "major_group": "01",
                    "major_code": "16",
                    "major_name": "农学",
                    "major_note": "包含农学、园艺",
                }
            ],
        )

        self.assertEqual(len(suggestions), 1)
        self.assertEqual(suggestions[0]["target_major_code"], "16")
        self.assertEqual(stub.request.role, "rule_binding_suggest")
        self.assertEqual(stub.request.temperature, 0)
        self.assertIn(
            "植物生产类",
            stub.request.prompt_variables["source_major_names"],
        )
        self.assertEqual(stub.metadata, (("x-principal-id", "rule-extract-service"),))


if __name__ == "__main__":
    unittest.main()
