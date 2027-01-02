"""报告解释评测集 draft → 正式签核目录的离线契约。"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
for path in (
    ROOT / "scripts",
    ROOT / "services" / "orchestrator",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import build_report_explain_v027_dataset as BUILDER  # noqa: E402
import sign_report_explain_eval_dataset as SIGNER  # noqa: E402
from eval.report_explain_eval import (  # noqa: E402
    load_report_explain_eval_dataset,
)


SOURCE = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.6"
)


class SignReportExplainEvalDatasetTests(unittest.TestCase):
    def test_signing_preserves_draft_bytes_and_writes_formal_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = root / (
                "report-explain-hunan-2025-v0.2.7-draft"
            )
            signed = root / (
                "report-explain-hunan-2025-v0.2.7"
            )
            BUILDER.build_report_explain_v027_draft(
                SOURCE,
                draft,
                created_at="2027-01-02T16:30:00+08:00",
            )

            summary = SIGNER.sign_report_explain_eval_dataset(
                draft,
                signed,
                signed_off_by="Francis",
                signed_off_at="2027-01-02T17:07:50+08:00",
            )

            draft_manifest = json.loads(
                (draft / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            manifest = json.loads(
                (signed / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            signoff = (
                signed / "signoff-record.md"
            ).read_text(encoding="utf-8")
            baseline = json.loads(
                (
                    signed / "real-model-baseline-status.json"
                ).read_text(encoding="utf-8")
            )
            loaded = load_report_explain_eval_dataset(signed)

            self.assertEqual(
                draft_manifest["owner_status"],
                "PENDING_SIGNOFF",
            )
            self.assertEqual(summary["dataset_version"], signed.name)
            self.assertEqual(manifest["dataset_version"], signed.name)
            self.assertEqual(
                manifest["owner_status"],
                "SIGNED_OFF",
            )
            self.assertEqual(
                manifest["signed_off_at"],
                "2027-01-02T17:07:50+08:00",
            )
            self.assertEqual(
                manifest["signoff_record_file"],
                "signoff-record.md",
            )
            self.assertEqual(
                (draft / "cases.jsonl").read_bytes(),
                (signed / "cases.jsonl").read_bytes(),
            )
            self.assertEqual(
                (
                    draft
                    / "fixtures"
                    / "parent-report.json"
                ).read_bytes(),
                (
                    signed
                    / "fixtures"
                    / "parent-report.json"
                ).read_bytes(),
            )
            self.assertEqual(
                (draft / "review-questions-zh.md").read_bytes(),
                (signed / "review-questions-zh.md").read_bytes(),
            )
            self.assertIn("Francis", signoff)
            self.assertIn("23", signoff)
            self.assertTrue(signoff.endswith("\n"))
            self.assertFalse(signoff.endswith("\n\n"))
            self.assertIn(
                manifest["dataset_sha256"],
                signoff,
            )
            self.assertEqual(
                baseline["dataset"]["owner_status"],
                "SIGNED_OFF",
            )
            self.assertEqual(baseline["status"], "NOT_RUN")
            self.assertEqual(loaded.manifest["owner_status"], "SIGNED_OFF")
            self.assertEqual(len(loaded.cases), 23)


if __name__ == "__main__":
    unittest.main()
