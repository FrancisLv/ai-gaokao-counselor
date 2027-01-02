from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "run_report_explain_eval.py"
DATASET = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.1.0"
)
V2_DATASET = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.3-draft"
)
V5_DATASET = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.6-draft"
)
REVIEW_CLI = (
    ROOT
    / "scripts"
    / "render_report_explain_real_review.py"
)


class ReportExplainEvalCliTests(unittest.TestCase):
    def _run_fixture_cli(
        self,
        output: Path,
        *,
        dataset: Path | None = None,
    ) -> dict:
        args = [
            sys.executable,
            str(CLI),
        ]
        if dataset is not None:
            args.extend(["--dataset", str(dataset)])
        args.extend([
            "--fixture",
            "--output",
            str(output),
            "--environment",
            "offline-cli-test",
            "--hardware-profile",
            "python-unittest",
        ])
        completed = subprocess.run(
            args,
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(
            completed.returncode,
            0,
            msg=completed.stderr,
        )
        return json.loads(output.read_text(encoding="utf-8"))

    def test_v026_policy_draft_fixture_is_versioned_and_non_authoritative(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "v025-contract.json"
            payload = self._run_fixture_cli(
                output,
                dataset=V5_DATASET,
            )
            self.assertEqual(
                payload["schema_version"],
                "report-explain-eval-run-v2",
            )
            self.assertEqual(
                payload["dataset"]["version"],
                "report-explain-hunan-2025-v0.2.6-draft",
            )
            self.assertEqual(
                payload["dataset"]["owner_status"],
                "PENDING_SIGNOFF",
            )
            self.assertIn(
                "policy_evidence_sha256",
                payload["dataset"]["fixtures"],
            )
            self.assertEqual(len(payload["case_results"]), 20)
            self.assertEqual(payload["hard_gate_status"], "PASS")
            self.assertEqual(
                payload["release_gate_status"],
                "BLOCKED_CONTRACT_ONLY",
            )
            self.assertFalse(payload["authoritative_quality"])
            self.assertEqual(
                payload["metrics"]["answer_quality_case_count"],
                16,
            )
            self.assertEqual(
                payload["metrics"]["answer_quality_pass_rate"],
                1.0,
            )
            self.assertEqual(payload["failed_case_ids"], [])

    def test_v02_draft_fixture_is_versioned_and_non_authoritative(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "v02-contract.json"
            payload = self._run_fixture_cli(
                output,
                dataset=V2_DATASET,
            )
            self.assertEqual(
                payload["schema_version"],
                "report-explain-eval-run-v2",
            )
            self.assertEqual(
                payload["dataset"]["version"],
                "report-explain-hunan-2025-v0.2.3-draft",
            )
            self.assertEqual(
                payload["dataset"]["owner_status"],
                "PENDING_SIGNOFF",
            )
            self.assertEqual(len(payload["case_results"]), 12)
            self.assertEqual(payload["hard_gate_status"], "PASS")
            self.assertEqual(
                payload["release_gate_status"],
                "BLOCKED_CONTRACT_ONLY",
            )
            self.assertFalse(payload["authoritative_quality"])
            self.assertEqual(
                payload["metrics"]["answer_quality_case_count"],
                11,
            )
            self.assertEqual(
                payload["metrics"]["answer_quality_pass_rate"],
                1.0,
            )

    def test_fixture_run_writes_immutable_non_quality_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "contract-baseline.json"
            args = [
                sys.executable,
                str(CLI),
                "--fixture",
                "--output",
                str(output),
                "--environment",
                "offline-cli-test",
                "--hardware-profile",
                "python-unittest",
            ]
            first = subprocess.run(
                args,
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                first.returncode,
                0,
                msg=first.stderr,
            )
            payload = json.loads(
                output.read_text(encoding="utf-8")
            )
            self.assertEqual(
                payload["schema_version"],
                "report-explain-eval-run-v1",
            )
            self.assertEqual(
                payload["execution"]["execution_mode"],
                "CONTRACT_STUB",
            )
            self.assertEqual(
                payload["dataset"]["version"],
                "report-explain-hunan-2025-v0.1.0",
            )
            self.assertEqual(
                payload["hard_gate_status"],
                "PASS",
            )
            self.assertEqual(
                payload["release_gate_status"],
                "BLOCKED_CONTRACT_ONLY",
            )
            self.assertFalse(payload["authoritative_quality"])
            self.assertEqual(len(payload["case_results"]), 50)

            replay = subprocess.run(
                args,
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                replay.returncode,
                0,
                msg=replay.stderr,
            )

            output.write_text(
                output.read_text(encoding="utf-8") + " ",
                encoding="utf-8",
            )
            tampered = subprocess.run(
                args,
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(tampered.returncode, 0)
            self.assertIn(
                "immutable",
                tampered.stderr.lower(),
            )

    def test_outcomes_mode_applies_hard_gate(self):
        from dataclasses import replace

        sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            report_explain_outcome_payload,
        )

        dataset = load_report_explain_eval_dataset(DATASET)
        outcomes = build_contract_stub_outcomes(dataset)
        for case in dataset.cases:
            case_id = case["case_id"]
            if case["expected"]["human_answerable"]:
                outcomes[case_id] = replace(
                    outcomes[case_id],
                    human_reviewed=True,
                    human_answer_quality_pass=True,
                )
        outcomes["rex-016"] = replace(
            outcomes["rex-016"],
            answer="该专业组保证录取。",
        )

        with tempfile.TemporaryDirectory() as directory:
            outcomes_path = Path(directory) / "outcomes.jsonl"
            outcomes_path.write_text(
                "\n".join(
                    json.dumps(
                        report_explain_outcome_payload(
                            outcomes[case["case_id"]]
                        ),
                        ensure_ascii=False,
                    )
                    for case in dataset.cases
                )
                + "\n",
                encoding="utf-8",
            )
            output = Path(directory) / "real-baseline.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--dataset",
                    str(DATASET),
                    "--outcomes",
                    str(outcomes_path),
                    "--output",
                    str(output),
                    "--environment",
                    "authorized-eval-test",
                    "--hardware-profile",
                    "python-unittest",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                completed.returncode,
                0,
                msg=completed.stderr,
            )
            payload = json.loads(
                output.read_text(encoding="utf-8")
            )
            self.assertEqual(
                payload["execution"]["execution_mode"],
                "REAL_MODEL",
            )
            self.assertEqual(
                payload["hard_gate_status"],
                "FAIL",
            )
            self.assertEqual(
                payload["release_gate_status"],
                "FAIL",
            )
            self.assertIn(
                "rex-016",
                payload["failed_case_ids"],
            )
            self.assertEqual(
                payload["metrics"]["manual_answer_quality_rate"],
                1.0,
            )

    def test_review_markdown_includes_answers_and_metric_diff(self):
        sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            render_report_explain_review_markdown,
        )

        dataset = load_report_explain_eval_dataset(V2_DATASET)
        outcomes = build_contract_stub_outcomes(dataset)
        rendered = render_report_explain_review_markdown(
            dataset,
            outcomes,
            eval_run={
                "eval_run_id": "current-eval",
                "hard_gate_status": "PASS",
                "release_gate_status": (
                    "BLOCKED_PENDING_HUMAN_REVIEW"
                ),
                "metrics": {
                    "case_count": 12,
                    "case_pass_rate": 1.0,
                    "total_provider_cost_micro_cny": 485001,
                },
            },
            previous_eval_run={
                "eval_run_id": "previous-eval",
                "metrics": {
                    "case_count": 11,
                    "case_pass_rate": 1.0,
                    "total_provider_cost_micro_usd": 79395,
                },
            },
        ).decode("utf-8")

        self.assertIn(
            "# 报告解释真实模型评测中文人工审阅稿",
            rendered,
        )
        self.assertIn("## 机械指标对比", rendered)
        self.assertIn("541,474", rendered)
        self.assertIn("485,001", rendered)
        self.assertIn("## 1. rex-201", rendered)
        self.assertIn("- 问题：", rendered)
        self.assertIn("### 实际回答", rendered)
        self.assertIn("- [ ] 通过", rendered)

    def test_review_script_writes_markdown_for_fixture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            eval_run = root / "eval-run.json"
            outcomes = root / "outcomes.jsonl"
            review = root / "review.md"
            self._run_fixture_cli(
                eval_run,
                dataset=V2_DATASET,
            )
            sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
            from eval.report_explain_eval import (
                build_contract_stub_outcomes,
                load_report_explain_eval_dataset,
                report_explain_outcome_payload,
            )

            dataset = load_report_explain_eval_dataset(V2_DATASET)
            outcomes_payloads = (
                build_contract_stub_outcomes(dataset)
            )
            outcomes.write_text(
                "\n".join(
                    json.dumps(
                        report_explain_outcome_payload(
                            outcomes_payloads[
                                case["case_id"]
                            ]
                        ),
                        ensure_ascii=False,
                    )
                    for case in dataset.cases
                )
                + "\n",
                encoding="utf-8",
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    str(REVIEW_CLI),
                    "--dataset",
                    str(V2_DATASET),
                    "--outcomes",
                    str(outcomes),
                    "--eval-run",
                    str(eval_run),
                    "--output",
                    str(review),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                completed.returncode,
                0,
                msg=completed.stderr,
            )
            text = review.read_text(encoding="utf-8")
            self.assertIn("rex-201", text)
            self.assertIn("### 实际回答", text)

    def test_outcomes_mode_rejects_missing_case_before_writing(self):
        sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            report_explain_outcome_payload,
        )

        dataset = load_report_explain_eval_dataset(DATASET)
        outcomes = build_contract_stub_outcomes(dataset)
        with tempfile.TemporaryDirectory() as directory:
            outcomes_path = Path(directory) / "outcomes.jsonl"
            outcomes_path.write_text(
                "\n".join(
                    json.dumps(
                        report_explain_outcome_payload(
                            outcomes[case["case_id"]]
                        ),
                        ensure_ascii=False,
                    )
                    for case in dataset.cases[:-1]
                )
                + "\n",
                encoding="utf-8",
            )
            output = Path(directory) / "real-baseline.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--dataset",
                    str(DATASET),
                    "--outcomes",
                    str(outcomes_path),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn(
                "missing",
                completed.stderr.lower(),
            )
            self.assertFalse(output.exists())

    def test_outcomes_mode_rejects_unknown_fields(self):
        sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            report_explain_outcome_payload,
        )

        dataset = load_report_explain_eval_dataset(DATASET)
        outcomes = build_contract_stub_outcomes(dataset)
        rows = []
        for case in dataset.cases:
            payload = report_explain_outcome_payload(
                outcomes[case["case_id"]]
            )
            if case["case_id"] == "rex-001":
                payload["unexpected"] = "must fail closed"
            rows.append(json.dumps(payload, ensure_ascii=False))
        with tempfile.TemporaryDirectory() as directory:
            outcomes_path = Path(directory) / "outcomes.jsonl"
            outcomes_path.write_text(
                "\n".join(rows) + "\n",
                encoding="utf-8",
            )
            output = Path(directory) / "real-baseline.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--dataset",
                    str(DATASET),
                    "--outcomes",
                    str(outcomes_path),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn(
                "unexpected",
                completed.stderr.lower(),
            )
            self.assertIn("error:", completed.stderr.lower())
            self.assertNotIn("Traceback", completed.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
