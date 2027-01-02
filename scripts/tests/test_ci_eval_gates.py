from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CI_SCRIPTS = ROOT / "scripts" / "ci"
if str(CI_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CI_SCRIPTS))

from check_signed_eval_datasets import (  # noqa: E402
    main as check_manifests,
)
from verify_offline_eval_outputs import (  # noqa: E402
    EXPECTED,
    verify_output,
)


class OfflineEvalGateTests(unittest.TestCase):
    def test_repository_manifests_are_signed(self):
        self.assertEqual(check_manifests(), 0)

    def test_signed_contract_outputs_pass(self):
        self.assertEqual(
            EXPECTED["python"]["report-explain.json"],
            "report-explain-hunan-2025-v0.2.7",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for filename, version in EXPECTED["python"].items():
                (root / filename).write_text(
                    json.dumps({
                        "dataset": {
                            "version": version,
                            "owner_status": "SIGNED_OFF",
                        },
                        "execution": {
                            "execution_mode": "CONTRACT_STUB",
                        },
                        "hard_gate_status": "PASS",
                        "authoritative_quality": False,
                    }),
                    encoding="utf-8",
                )
            for filename, version in EXPECTED["python"].items():
                self.assertEqual(
                    verify_output(root / filename, version),
                    [],
                )

    def test_failed_gate_draft_and_fake_authority_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.json"
            path.write_text(
                json.dumps({
                    "dataset": {
                        "version": "report-explain-v0.0.0-draft",
                        "owner_status": "PENDING_SIGNOFF",
                    },
                    "execution": {
                        "execution_mode": "FIXTURE",
                    },
                    "hard_gate_status": "FAIL",
                    "authoritative_quality": True,
                }),
                encoding="utf-8",
            )
            problems = verify_output(
                path,
                EXPECTED["python"]["report-explain.json"],
            )
            joined = "\n".join(problems)
            self.assertIn("owner_status", joined)
            self.assertIn("draft", joined)
            self.assertIn("hard gate", joined)
            self.assertIn("fixture output cannot claim", joined)


if __name__ == "__main__":
    unittest.main()
