from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "charter_rule_set_mapping_eval.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_set_mapping_eval",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

DATASET = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-set-mapping-hunan-2025-v0.1.0-draft"
)
CLI = ROOT / "scripts" / "run_charter_rule_set_mapping_eval.py"


class CharterRuleSetMappingEvalTests(unittest.TestCase):
    def test_mapping_dataset_is_immutable_and_separate_from_extraction(
        self,
    ) -> None:
        dataset = MODULE.load_mapping_dataset(DATASET)

        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["evaluation_stage"],
            "PROVINCE_RULE_SET_MAPPING",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(len(dataset.cases), 4)
        self.assertTrue(
            all(
                case.get("plan_rows")
                and "source_text" not in case
                for case in dataset.cases
            )
        )

    def test_mapping_fixture_covers_code_collision_missing_and_group_ambiguity(
        self,
    ) -> None:
        dataset = MODULE.load_mapping_dataset(DATASET)

        report = MODULE.evaluate_mapping_dataset(dataset)

        self.assertEqual(report["failed_case_ids"], [])
        self.assertEqual(report["metrics"]["case_pass_rate"], 1.0)
        self.assertEqual(
            report["gate_status"],
            "BLOCKED_PENDING_SIGNOFF",
        )
        by_id = {
            item["case_id"]: item for item in report["case_results"]
        }
        self.assertEqual(
            by_id["mapping-001-same-code-across-categories"][
                "binding_count"
            ],
            2,
        )
        self.assertEqual(
            by_id["mapping-003-major-group-ambiguous"][
                "bindings"
            ][0]["status"],
            "NO_MATCH",
        )

    def test_mapping_cli_writes_immutable_dataset_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "mapping-report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--dataset",
                    str(DATASET),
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
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(
                report["dataset_version"],
                "charter-rule-set-mapping-hunan-2025-v0.1.0-draft",
            )
            self.assertEqual(
                report["gate_status"],
                "BLOCKED_PENDING_SIGNOFF",
            )


if __name__ == "__main__":
    unittest.main()
