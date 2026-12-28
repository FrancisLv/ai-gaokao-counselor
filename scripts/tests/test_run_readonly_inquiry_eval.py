from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "services" / "orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from eval.readonly_inquiry_eval import (  # noqa: E402
    PHASE1_DATASET,
    PHASE2_DATASET,
    PHASE3_DATASET,
    build_contract_stub_outcomes,
    load_readonly_inquiry_eval_dataset,
    readonly_inquiry_outcome_payload,
)


CLI = ROOT / "scripts" / "run_readonly_inquiry_eval.py"
GOLDEN = ROOT / "data" / "golden"


class ReadonlyInquiryEvalCliTests(unittest.TestCase):
    def _run_fixture_cli(
        self,
        output: Path,
        *,
        dataset: str,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(CLI),
                "--dataset",
                str(GOLDEN / dataset),
                "--fixture",
                "--output",
                str(output),
                "--environment",
                "offline-cli-test",
                "--hardware-profile",
                "python-unittest",
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )

    def test_three_phase_contract_cli_outputs_blocked_contract_only(self):
        expected_counts = {
            PHASE1_DATASET: 10,
            PHASE2_DATASET: 35,
            PHASE3_DATASET: 45,
        }
        with tempfile.TemporaryDirectory() as directory:
            for dataset, count in expected_counts.items():
                with self.subTest(dataset=dataset):
                    output = Path(directory) / f"{dataset}.json"
                    completed = self._run_fixture_cli(
                        output,
                        dataset=dataset,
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
                        payload["schema_version"],
                        "readonly-inquiry-eval-run-v1",
                    )
                    self.assertEqual(
                        payload["dataset"]["version"],
                        dataset,
                    )
                    self.assertEqual(
                        payload["metrics"]["case_count"],
                        count,
                    )
                    self.assertEqual(
                        payload["hard_gate_status"],
                        "PASS",
                    )
                    self.assertEqual(
                        payload["release_gate_status"],
                        "BLOCKED_CONTRACT_ONLY",
                    )
                    self.assertEqual(
                        payload["gate_status"],
                        "BLOCKED_CONTRACT_ONLY",
                    )
                    self.assertFalse(
                        payload["authoritative_quality"]
                    )

    def test_repeated_fixture_is_idempotent_but_mutation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "phase3.json"
            first = self._run_fixture_cli(
                output,
                dataset=PHASE3_DATASET,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            original = output.read_bytes()
            second = self._run_fixture_cli(
                output,
                dataset=PHASE3_DATASET,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(output.read_bytes(), original)

            tampered = json.loads(
                output.read_text(encoding="utf-8")
            )
            tampered["metrics"]["case_count"] = 0
            output.write_text(
                json.dumps(tampered),
                encoding="utf-8",
            )
            third = self._run_fixture_cli(
                output,
                dataset=PHASE3_DATASET,
            )
            self.assertNotEqual(third.returncode, 0)
            self.assertIn(
                "refusing to overwrite immutable",
                third.stderr,
            )

    def test_stub_outcomes_cannot_be_relabelled_as_real_model(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcomes = build_contract_stub_outcomes(dataset)
        with tempfile.TemporaryDirectory() as directory:
            outcomes_path = Path(directory) / "outcomes.jsonl"
            outcomes_path.write_text(
                "\n".join(
                    json.dumps(
                        readonly_inquiry_outcome_payload(
                            outcomes[case["case_id"]]
                        ),
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    for case in dataset.cases
                )
                + "\n",
                encoding="utf-8",
            )
            output = Path(directory) / "real-attempt.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--dataset",
                    str(GOLDEN / PHASE3_DATASET),
                    "--outcomes",
                    str(outcomes_path),
                    "--output",
                    str(output),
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
                payload["release_gate_status"],
                "BLOCKED_PENDING_REAL_EXECUTION",
            )
            self.assertEqual(
                payload["metrics"][
                    "protocol_mode_mismatch_count"
                ],
                len(dataset.cases),
            )


if __name__ == "__main__":
    unittest.main()
