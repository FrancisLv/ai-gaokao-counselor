"""报告解释结果的结构化状态和旧文本兼容投影。"""
from __future__ import annotations

import unittest
from uuid import uuid4


class ReportExplanationContractTests(unittest.TestCase):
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
