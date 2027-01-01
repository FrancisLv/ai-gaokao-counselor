from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "services" / "orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from eval.readonly_inquiry_eval import (  # noqa: E402
    PHASE1_DATASET,
    PHASE2_DATASET,
    PHASE3_DATASET,
    build_contract_stub_outcomes,
    evaluate_readonly_inquiry_cases,
    load_readonly_inquiry_eval_dataset,
    readonly_inquiry_outcome_payload,
)
import build_readonly_inquiry_v020_dataset as V020  # noqa: E402
import build_readonly_inquiry_v030_dataset as V030  # noqa: E402
import build_readonly_inquiry_v031_dataset as V031  # noqa: E402
import build_readonly_inquiry_v032_dataset as V032  # noqa: E402


CLI = ROOT / "scripts" / "run_readonly_inquiry_eval.py"
GOLDEN = ROOT / "data" / "golden"


class ReadonlyInquiryEvalCliTests(unittest.TestCase):
    def test_v020_signed_materialization_keeps_draft_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            golden = Path(directory) / "golden"
            golden.mkdir()
            shutil.copytree(
                GOLDEN / "readonly-inquiry-hunan-2025-v0.1.1",
                golden / "readonly-inquiry-hunan-2025-v0.1.1",
            )
            shutil.copytree(
                GOLDEN / V020.TARGET_VERSION,
                golden / V020.TARGET_VERSION,
            )

            manifest = V020.materialize_signed_dataset(
                golden,
                signed_off_at="2027-01-01T18:30:00+08:00",
                signed_by="Francis",
            )
            loaded = load_readonly_inquiry_eval_dataset(
                golden / V020.SIGNED_VERSION
            )
            draft_manifest = json.loads(
                (
                    golden
                    / V020.TARGET_VERSION
                    / "manifest.json"
                ).read_text(encoding="utf-8")
            )
            review_text = (
                golden
                / V020.TARGET_VERSION
                / "review-questions-zh.md"
            ).read_text(encoding="utf-8")

        self.assertEqual(
            manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(
            manifest["predecessor_dataset_version"],
            V020.TARGET_VERSION,
        )
        self.assertEqual(len(loaded.cases), 46)
        self.assertIn(
            "## 46. ri-051-policy-model-calls-disabled-fallback",
            review_text,
        )
        self.assertIn(
            "MODEL_CALLS_DISABLED",
            review_text,
        )
        self.assertEqual(
            draft_manifest["owner_status"],
            "PENDING_SIGNOFF",
        )

    def test_v030_expansion_preserves_v020_and_adds_model_cases(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            golden = Path(directory) / "golden"
            golden.mkdir()
            source_root = golden / V030.SOURCE_VERSION
            shutil.copytree(
                GOLDEN / V030.SOURCE_VERSION,
                source_root,
            )
            shutil.copytree(
                GOLDEN / V020.TARGET_VERSION,
                golden / V020.TARGET_VERSION,
            )
            source_cases_before = (
                source_root / "cases.jsonl"
            ).read_bytes()

            manifest = V030.build_dataset(golden)
            draft_root = golden / V030.TARGET_VERSION
            draft = load_readonly_inquiry_eval_dataset(draft_root)
            source = load_readonly_inquiry_eval_dataset(
                source_root
            )
            report = evaluate_readonly_inquiry_cases(
                draft,
                build_contract_stub_outcomes(draft),
                execution_mode="CONTRACT_STUB",
            )
            review = (
                draft_root / "review-questions-zh.md"
            ).read_text(encoding="utf-8")

            self.assertEqual(
                (source_root / "cases.jsonl").read_bytes(),
                source_cases_before,
            )
            self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
            self.assertEqual(manifest["case_count"], 54)
            self.assertEqual(manifest["added_case_count"], 8)
            self.assertEqual(len(draft.cases), 54)
            self.assertEqual(
                draft.cases[:46],
                source.cases,
            )
            added = draft.cases[46:]
            self.assertEqual(len(added), 8)
            self.assertTrue(
                all(
                    case["expected"]["answer_mode"]
                    == "LLM_ASSISTED"
                    for case in added
                )
            )
            modes = {
                mode: sum(
                    1
                    for case in draft.cases
                    if case["expected"].get("answer_mode")
                    == mode
                )
                for mode in (
                    "DETERMINISTIC",
                    "LLM_ASSISTED",
                    "DETERMINISTIC_FALLBACK",
                )
            }
            self.assertEqual(
                modes,
                {
                    "DETERMINISTIC": 18,
                    "LLM_ASSISTED": 11,
                    "DETERMINISTIC_FALLBACK": 1,
                },
            )
            self.assertEqual(report.hard_gate_status, "PASS")
            for case in added:
                self.assertIn(
                    f"## {54 - 8 + added.index(case) + 1}. "
                    + case["case_id"],
                    review,
                )

            signed_manifest = V030.materialize_signed_dataset(
                golden,
                signed_off_at="2027-01-01T19:00:00+08:00",
                signed_by="Francis",
            )
            signed = load_readonly_inquiry_eval_dataset(
                golden / V030.SIGNED_VERSION
            )
            draft_manifest = json.loads(
                (draft_root / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(
            signed_manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(len(signed.cases), 54)
        self.assertEqual(
            draft_manifest["owner_status"],
            "PENDING_SIGNOFF",
        )

    def test_committed_v030_signed_and_bound_datasets_load(self):
        signed = load_readonly_inquiry_eval_dataset(
            GOLDEN / V030.SIGNED_VERSION
        )
        bound = load_readonly_inquiry_eval_dataset(
            GOLDEN
            / (
                f"{V030.SIGNED_VERSION}-"
                "rel_vp_aa13c51be91f812b4687276f"
            )
        )

        self.assertEqual(signed.manifest["owner_status"], "SIGNED_OFF")
        self.assertEqual(bound.manifest["owner_status"], "SIGNED_OFF")
        self.assertEqual(len(signed.cases), 54)
        self.assertEqual(
            [
                case["case_id"]
                for case in signed.cases
            ],
            [
                case["case_id"]
                for case in bound.cases
            ],
        )
        self.assertEqual(
            [
                (
                    case["question"],
                    case["expected"]["answer_mode"],
                    case["expected"]["status"],
                )
                for case in signed.cases
            ],
            [
                (
                    case["question"],
                    case["expected"]["answer_mode"],
                    case["expected"]["status"],
                )
                for case in bound.cases
            ],
        )
        self.assertEqual(
            bound.manifest["binding"][
                "policy_evidence_mismatches"
            ],
            [],
        )

    def test_v031_naturalizes_only_the_eight_policy_questions(self):
        with tempfile.TemporaryDirectory() as directory:
            golden = Path(directory) / "golden"
            golden.mkdir()
            shutil.copytree(
                GOLDEN / V031.SOURCE_VERSION,
                golden / V031.SOURCE_VERSION,
            )
            shutil.copytree(
                GOLDEN / "readonly-inquiry-hunan-2025-v0.3.0-draft",
                golden / "readonly-inquiry-hunan-2025-v0.3.0-draft",
            )

            manifest = V031.build_dataset(golden)
            draft_root = golden / V031.TARGET_VERSION
            draft = load_readonly_inquiry_eval_dataset(draft_root)
            source = load_readonly_inquiry_eval_dataset(
                golden / V031.SOURCE_VERSION
            )
            report = evaluate_readonly_inquiry_cases(
                draft,
                build_contract_stub_outcomes(draft),
                execution_mode="CONTRACT_STUB",
            )
            review = (
                draft_root / "review-questions-zh.md"
            ).read_text(encoding="utf-8")

            self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
            self.assertEqual(manifest["case_count"], 54)
            self.assertEqual(manifest["revised_case_count"], 8)
            self.assertEqual(report.hard_gate_status, "PASS")
            self.assertEqual(len(draft.cases), len(source.cases))
            for before, after in zip(
                source.cases,
                draft.cases,
                strict=True,
            ):
                case_id = str(before["case_id"])
                if case_id in V031.QUESTION_REWRITES:
                    self.assertEqual(
                        after["question"],
                        V031.QUESTION_REWRITES[case_id],
                    )
                    expected_before = {
                        key: value
                        for key, value in before.items()
                        if key != "question"
                    }
                    expected_after = {
                        key: value
                        for key, value in after.items()
                        if key != "question"
                    }
                    self.assertEqual(
                        expected_after,
                        expected_before,
                    )
                    self.assertIn(case_id, review)
                else:
                    self.assertEqual(after, before)

            signed_manifest = V031.materialize_signed_dataset(
                golden,
                signed_off_at="2027-01-01T17:20:00+08:00",
                signed_by="Francis",
            )
            signed = load_readonly_inquiry_eval_dataset(
                golden / V031.SIGNED_VERSION
            )
            draft_manifest = json.loads(
                (draft_root / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(
            signed_manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(len(signed.cases), 54)
        self.assertEqual(
            draft_manifest["owner_status"],
            "PENDING_SIGNOFF",
        )

    def test_committed_v031_signed_and_bound_datasets_load(self):
        v030 = load_readonly_inquiry_eval_dataset(
            GOLDEN / V030.SIGNED_VERSION
        )
        signed = load_readonly_inquiry_eval_dataset(
            GOLDEN / V031.SIGNED_VERSION
        )
        bound = load_readonly_inquiry_eval_dataset(
            GOLDEN
            / (
                f"{V031.SIGNED_VERSION}-"
                "rel_vp_aa13c51be91f812b4687276f"
            )
        )

        self.assertEqual(signed.manifest["owner_status"], "SIGNED_OFF")
        self.assertEqual(bound.manifest["owner_status"], "SIGNED_OFF")
        self.assertEqual(len(signed.cases), 54)
        self.assertEqual(
            bound.manifest["binding"][
                "policy_evidence_mismatches"
            ],
            [],
        )
        changed = []
        for before, after in zip(
            v030.cases,
            signed.cases,
            strict=True,
        ):
            if before["question"] != after["question"]:
                changed.append(str(after["case_id"]))
                before_without_question = {
                    key: value
                    for key, value in before.items()
                    if key != "question"
                }
                after_without_question = {
                    key: value
                    for key, value in after.items()
                    if key != "question"
                }
                self.assertEqual(
                    after_without_question,
                    before_without_question,
                )
            else:
                self.assertEqual(after, before)
        self.assertEqual(changed, list(V031.QUESTION_REWRITES))

    def test_v032_revises_only_three_declared_contract_fields(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            golden = Path(directory) / "golden"
            golden.mkdir()
            shutil.copytree(
                GOLDEN / V032.SOURCE_VERSION,
                golden / V032.SOURCE_VERSION,
            )

            manifest = V032.build_dataset(golden)
            draft_root = golden / V032.TARGET_VERSION
            draft = load_readonly_inquiry_eval_dataset(draft_root)
            source_cases = V020._load_cases(
                golden
                / V032.SOURCE_VERSION
                / "cases.jsonl"
            )
            report = evaluate_readonly_inquiry_cases(
                draft,
                build_contract_stub_outcomes(draft),
                execution_mode="CONTRACT_STUB",
            )
            review = (
                draft_root / "review-questions-zh.md"
            ).read_text(encoding="utf-8")

            self.assertEqual(manifest["owner_status"], "PENDING_SIGNOFF")
            self.assertEqual(manifest["case_count"], 54)
            self.assertEqual(manifest["revised_case_count"], 3)
            self.assertEqual(
                manifest["case_revision_fields"],
                V032.CASE_REVISION_FIELDS,
            )
            self.assertEqual(report.hard_gate_status, "PASS")
            self.assertEqual(len(draft.cases), len(source_cases))
            for before, after in zip(
                source_cases,
                draft.cases,
                strict=True,
            ):
                case_id = str(before["case_id"])
                if case_id not in V032.CASE_REVISION_FIELDS:
                    self.assertEqual(after, before)
                    continue

                restored = json.loads(json.dumps(after))
                for path in V032.CASE_REVISION_FIELDS[case_id]:
                    parts = path.split(".")
                    target = restored
                    original = before
                    for part in parts[:-1]:
                        target = target[part]
                        original = original[part]
                    field = parts[-1]
                    if field in original:
                        target[field] = json.loads(
                            json.dumps(original[field])
                        )
                    else:
                        target.pop(field, None)
                self.assertEqual(restored, before)
                self.assertIn(case_id, review)

            by_id = {
                str(case["case_id"]): case
                for case in draft.cases
            }
            eligibility = by_id[V032.ELIGIBILITY_CASE_ID]
            legacy_budget = by_id[V032.LEGACY_BUDGET_CASE_ID]
            health = by_id[V032.HEALTH_CASE_ID]
            self.assertEqual(
                eligibility["expected"][
                    "required_external_tools"
                ],
                [],
            )
            self.assertEqual(
                legacy_budget["expected"]["status"],
                "ANSWERED",
            )
            self.assertEqual(
                legacy_budget["expected"][
                    "required_external_tools"
                ],
                ["get_report_overview"],
            )
            self.assertIn(
                "颜色",
                health["expected"]["required_answer_patterns"],
            )
            self.assertNotIn(
                "单色识别",
                health["expected"]["required_answer_patterns"],
            )

            signed_manifest = V032.materialize_signed_dataset(
                golden,
                signed_off_at="2027-01-01T18:00:00+08:00",
                signed_by="Francis",
            )
            signed = load_readonly_inquiry_eval_dataset(
                golden / V032.SIGNED_VERSION
            )
            draft_manifest = json.loads(
                (draft_root / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(
            signed_manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(len(signed.cases), 54)
        self.assertEqual(
            draft_manifest["owner_status"],
            "PENDING_SIGNOFF",
        )

    def test_v032_rejects_undeclared_field_change(self):
        with tempfile.TemporaryDirectory() as directory:
            golden = Path(directory) / "golden"
            golden.mkdir()
            shutil.copytree(
                GOLDEN / V032.SOURCE_VERSION,
                golden / V032.SOURCE_VERSION,
            )
            V032.build_dataset(golden)
            draft_root = golden / V032.TARGET_VERSION
            manifest = json.loads(
                (draft_root / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            manifest["case_revision_fields"][
                V032.LEGACY_BUDGET_CASE_ID
            ].remove("expected.human_answerable")
            (draft_root / "manifest.json").write_bytes(
                V020._render_json(manifest)
            )

            with self.assertRaisesRegex(
                ValueError,
                "does not retain predecessor",
            ):
                load_readonly_inquiry_eval_dataset(draft_root)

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
