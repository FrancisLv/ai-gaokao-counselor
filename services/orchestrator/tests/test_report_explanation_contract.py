"""报告解释结果的结构化状态和旧文本兼容投影。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import unittest
from uuid import uuid4


class ReportExplanationContractTests(unittest.TestCase):
    def test_prompt_contract_versions_keep_legacy_answer_v2_separate(self):
        from app.run_lifecycle.report_explain_contract import (
            report_explain_contract_identity,
        )

        legacy = report_explain_contract_identity(
            "report-explain-v1"
        )
        current = report_explain_contract_identity(
            "report-explain-v2"
        )

        self.assertEqual(legacy["answer_prompt_version"], "v2")
        self.assertEqual(current["answer_prompt_version"], "v3")
        self.assertEqual(
            legacy["plan_prompt_version"],
            current["plan_prompt_version"],
        )

    def test_legacy_contract_does_not_enable_new_tier_skeleton(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.1-draft"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
        question = "为什么北京工业大学（203）专业组属于稳档？"
        result_version = uuid4()
        parent_version = uuid4()
        common = {
            "result_version": result_version,
            "parent_result_version": parent_version,
            "principal_id": "principal",
            "session_id": uuid4(),
            "run_id": uuid4(),
            "release_id": payload["release_id"],
            "question": question,
            "parent_payload": payload,
            "scope": {
                "province": "湖南",
                "application_year": "2025",
                "category": "物理类",
                "batch": "本科批",
            },
        }

        legacy = asyncio.run(
            ReportExplanationAgent(None).explain(
                **common,
                report_explain_contract_version="report-explain-v1",
            )
        )
        current = asyncio.run(
            ReportExplanationAgent(None).explain(
                **common,
                report_explain_contract_version="report-explain-v2",
            )
        )

        self.assertTrue(legacy.payload["degraded"])
        self.assertEqual(
            legacy.payload["degradation_reason"],
            "REPORT_EXPLAIN_MODEL_DISABLED",
        )
        self.assertFalse(current.payload.get("degraded", False))
        self.assertTrue(
            any(
                fact_id.endswith(".tier_conclusion")
                for fact_id in current.payload.get("fact_refs", ())
            )
        )

    def test_tier_explanation_omits_internal_probability_mechanics(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportExplanationAgent,
        )

        root = Path(__file__).resolve().parents[3]
        payload = json.loads(
            (
                root
                / "data"
                / "golden"
                / "report-explain-hunan-2025-v0.2.1-draft"
                / "fixtures"
                / "parent-report.json"
            ).read_text(encoding="utf-8")
        )
        cases = (
            (
                "为什么北京工业大学（203）专业组属于稳档？",
                "北京工业大学",
            ),
            (
                "为什么南京大学01专业组历史估计概率99%仍只属于稳档？",
                "南京大学",
            ),
        )
        for question, university in cases:
            with self.subTest(university=university):
                result = asyncio.run(
                    ReportExplanationAgent(None).explain(
                        result_version=uuid4(),
                        parent_result_version=uuid4(),
                        principal_id="principal",
                        session_id=uuid4(),
                        run_id=uuid4(),
                        release_id=payload["release_id"],
                        question=question,
                        parent_payload=payload,
                        scope={
                            "province": "湖南",
                            "application_year": "2025",
                            "category": "物理类",
                            "batch": "本科批",
                        },
                        report_explain_contract_version=(
                            "report-explain-v2"
                        ),
                    )
                )
                answer = result.payload["answer"]

                self.assertIn("冲档20%–50%", answer)
                self.assertIn("稳档50%–80%", answer)
                self.assertIn("保档≥80%", answer)
                self.assertIn("历史估计概率99%", answer)
                self.assertIn("估计可信度", answer)
                self.assertIn("不保证录取", answer)
                for forbidden in (
                    "命中强度",
                    "时效权重",
                    "加权平均",
                    "原始概率",
                    "1%–99%",
                    "映射置信度",
                    "0.59",
                ):
                    self.assertNotIn(forbidden, answer)
                self.assertEqual(
                    answer.count("冲档20%–50%"),
                    1,
                )

    def test_normalizes_supported_statuses_and_degradation(self):
        from app.run_lifecycle.report_explanation import (
            REPORT_EXPLANATION_STATUSES,
            normalize_report_explanation_view,
        )

        parent_version = uuid4()
        for status in sorted(REPORT_EXPLANATION_STATUSES):
            result_version = uuid4()
            view = normalize_report_explanation_view(
                result_version=result_version,
                parent_result_version=parent_version,
                payload={
                    "status": status,
                    "blocks": [
                        {
                            "kind": "SUMMARY",
                            "text": f"{status} 说明",
                        }
                    ],
                    "degraded": status == "DECLINED",
                    "degradation_reason": (
                        "MODEL_UNAVAILABLE"
                        if status == "DECLINED"
                        else ""
                    ),
                    "answer": f"{status} 说明",
                },
            )

            self.assertEqual(view.status, status)
            self.assertEqual(view.blocks[0].text, f"{status} 说明")
            self.assertEqual(
                view.degraded,
                status == "DECLINED",
            )
            if status == "DECLINED":
                self.assertEqual(
                    view.degradation_reason,
                    "MODEL_UNAVAILABLE",
                )

    def test_legacy_text_only_payload_remains_a_summary_block(self):
        from app.run_lifecycle.report_explanation import (
            normalize_report_explanation_view,
        )

        result_version = uuid4()
        parent_version = uuid4()
        view = normalize_report_explanation_view(
            result_version=result_version,
            parent_result_version=parent_version,
            payload={"answer": "升级前的纯文本解释。"},
        )

        self.assertEqual(view.status, "ANSWERED")
        self.assertEqual(len(view.blocks), 1)
        self.assertEqual(view.blocks[0].kind, "SUMMARY")
        self.assertEqual(view.blocks[0].text, "升级前的纯文本解释。")
        self.assertEqual(view.answer, "升级前的纯文本解释。")


if __name__ == "__main__":
    unittest.main()
