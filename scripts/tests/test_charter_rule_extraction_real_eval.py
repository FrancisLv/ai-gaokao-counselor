from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
REAL_MODULE_PATH = (
    ROOT / "scripts" / "charter_rule_extraction_real_eval.py"
)
CLI_PATH = ROOT / "scripts" / "run_charter_rule_extraction_eval.py"
DATASET_V04 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.4.0-draft"
)
DATASET_V05 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.0-draft"
)
DATASET_V051 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.5.1"
)
DATASET_V06 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.6.0"
)
DATASET_V07 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.7.0"
)
DATASET_V08 = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.8.0"
)
DATASET_V08_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.8.0-draft"
)
DATASET_V010_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.10.0-draft"
)
DATASET_V0101_DRAFT = (
    ROOT
    / "data"
    / "golden"
    / "charter-rule-extraction-hunan-2025-v0.10.1-draft"
)


def load_script(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class CharterRuleExtractionRealEvalTests(unittest.TestCase):
    def test_historical_eval_contract_uses_dataset_versions(self) -> None:
        real_module = load_script(
            "charter_rule_extraction_real_eval_historical_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_historical_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V051)

        contract = real_module._observed_limit_contract(dataset)

        self.assertEqual(contract["prompt_version"], "v5")
        self.assertEqual(
            contract["hard_cue_inventory_version"],
            "hard-cues-v4",
        )
        self.assertEqual(contract["schema_version"], "v1")
        self.assertEqual(
            contract["unitization_version"],
            "source-units-v5",
        )

    def test_real_eval_expects_v41_flash_as_main_model(self) -> None:
        real_module = load_script(
            "charter_rule_extraction_real_eval_model_identity",
            REAL_MODULE_PATH,
        )

        self.assertEqual(
            real_module.DEFAULT_PRIMARY_MODEL,
            "deepseek-flash",
        )
        self.assertEqual(
            real_module.DEFAULT_CONFIG_RELEASE_ID,
            "rel_charter_extract_2025_v27",
        )

    def test_real_eval_principal_matches_gateway_adapter_identity(
        self,
    ) -> None:
        real_module = load_script(
            "charter_rule_extraction_real_eval_principal",
            REAL_MODULE_PATH,
        )
        gateway_module = load_script(
            "extract_rule_candidates_for_real_eval_principal",
            ROOT / "scripts" / "extract_rule_candidates.py",
        )

        self.assertEqual(
            real_module.REAL_EVAL_PRINCIPAL_ID,
            gateway_module.PRINCIPAL,
        )

    def test_real_eval_run_holds_lease_for_background_scheduler(
        self,
    ) -> None:
        real_module = load_script(
            "charter_rule_extraction_real_eval_lease",
            REAL_MODULE_PATH,
        )
        calls: list[tuple[str, object]] = []

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def execute(self, sql, params=None):
                calls.append((str(sql), params))
                return self

            def commit(self):
                pass

        class DummyChannel:
            def unary_unary(self, *args, **kwargs):
                return lambda *call_args, **call_kwargs: None

            def unary_stream(self, *args, **kwargs):
                return lambda *call_args, **call_kwargs: None

            def close(self):
                pass

        runtime = real_module.RealEvaluationRuntime(
            dsn="postgresql://unused",
            llm_gateway="127.0.0.1:9001",
            config_release_id="rel-unused",
            limits=real_module.RealEvalLimits(),
            dataset=SimpleNamespace(
                manifest={"dataset_version": "test"},
                dataset_sha256="a" * 64,
            ),
        )
        with (
            mock.patch.object(
                real_module.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            mock.patch.object(
                real_module.grpc,
                "insecure_channel",
                return_value=DummyChannel(),
            ),
        ):
            runtime.start()
            runtime.finish(succeeded=True)
            runtime.close()

        insert_sql = next(
            sql
            for sql, _params in calls
            if "INSERT INTO run" in sql
        )
        finish_sql = next(
            sql
            for sql, _params in calls
            if "UPDATE run" in sql
        )
        self.assertIn("lease_owner", insert_sql)
        self.assertIn("lease_expires_at", insert_sql)
        self.assertIn(
            real_module.REAL_EVAL_LEASE_OWNER,
            str(
                next(
                    params
                    for sql, params in calls
                    if "INSERT INTO run" in sql
                )
            ),
        )
        self.assertIn("lease_owner = NULL", finish_sql)
        self.assertIn("lease_expires_at = NULL", finish_sql)

    def test_real_mode_requires_explicit_mode_and_complete_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            no_mode = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--dataset",
                    str(DATASET_V04),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(no_mode.returncode, 0)
            self.assertIn(
                "CHARTER_RULE_EVAL_REQUIRES_EXPLICIT_MODE",
                no_mode.stderr,
            )

            for missing in ("--dsn", "--llm-gateway", "--config-release-id"):
                args = [
                    sys.executable,
                    str(CLI_PATH),
                    "--execute-real",
                    "--dataset",
                    str(DATASET_V04),
                    "--output",
                    str(output),
                ]
                if missing != "--dsn":
                    args.extend(["--dsn", "postgresql://unused"])
                if missing != "--llm-gateway":
                    args.extend(["--llm-gateway", "127.0.0.1:19001"])
                if missing != "--config-release-id":
                    args.extend(
                        [
                            "--config-release-id",
                            "rel_charter_extract_2025_v22",
                        ]
                    )
                missing_run = subprocess.run(
                    args,
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                )
                self.assertNotEqual(missing_run.returncode, 0)
                self.assertIn(
                    "CHARTER_RULE_EVAL_REAL_CONFIG_REQUIRED",
                    missing_run.stderr,
                )
                self.assertFalse(output.exists())

    def test_real_evaluation_rejects_unsigned_v05_before_network(
        self,
    ) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_real_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V05)

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_SIGNED",
        ):
            module.validate_real_eval_dataset(dataset)

        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"
        module.validate_real_eval_dataset(
            replace(dataset, manifest=signed_manifest)
        )

    def test_signed_v06_passes_real_eval_contract_and_unsigned_is_rejected(
        self,
    ) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v06_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v06_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V06)

        module.validate_real_eval_dataset(dataset)

        unsigned_manifest = dict(dataset.manifest)
        unsigned_manifest["owner_status"] = "PENDING_SIGNOFF"
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_SIGNED",
        ):
            module.validate_real_eval_dataset(
                replace(dataset, manifest=unsigned_manifest)
            )
        contract = module._observed_limit_contract(dataset)
        self.assertEqual(contract["prompt_version"], "v11")
        self.assertEqual(
            contract["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            contract["prefilter_prompt_version"],
            "v3",
        )
        self.assertEqual(
            contract["prefilter_schema_key"],
            "m8_rule_prefilter_units_v2",
        )
        self.assertEqual(
            contract["prefilter_schema_version"],
            "v1",
        )

    def test_signed_v07_uses_prompt_v12_and_prefilter_v4_contract(
        self,
    ) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v07_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v07_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V07)

        module.validate_real_eval_dataset(dataset)

        unsigned_manifest = dict(dataset.manifest)
        unsigned_manifest["owner_status"] = "PENDING_SIGNOFF"
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_SIGNED",
        ):
            module.validate_real_eval_dataset(
                replace(dataset, manifest=unsigned_manifest)
            )

        contract = module._observed_limit_contract(dataset)
        self.assertEqual(contract["prompt_version"], "v12")
        self.assertEqual(
            contract["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            contract["prefilter_prompt_version"],
            "v4",
        )
        self.assertEqual(
            module.prefilter_shadow_policy(dataset)[
                "prefilter_prompt_version"
            ],
            "v4",
        )

    def test_real_evaluation_requires_school_level_v05_stage(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_stage",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_real_stage",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V04)
        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_EVALUATION_STAGE_INVALID",
        ):
            module.validate_real_eval_dataset(
                replace(dataset, manifest=signed_manifest)
            )

    def test_v08_uses_source_unit_v4_contract(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v08_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v08_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        draft = eval_module.load_dataset(DATASET_V08_DRAFT)

        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_SIGNED",
        ):
            module.validate_real_eval_dataset(draft)

        dataset = eval_module.load_dataset(DATASET_V08)
        module.validate_real_eval_dataset(dataset)

        contract = module._observed_limit_contract(dataset)
        self.assertEqual(
            contract["extraction_version"],
            "source-unit-v4",
        )
        self.assertEqual(contract["prompt_version"], "v13")
        self.assertEqual(
            contract["hard_cue_inventory_version"],
            "hard-cues-v5",
        )
        self.assertEqual(
            contract["prefilter_prompt_version"],
            "v4",
        )

    def test_v09_uses_complete_clause_context_contract(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v09_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v09_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        manifest = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.9.0"
            ),
            "owner_status": "SIGNED_OFF",
            "immutable": True,
            "evaluation_stage": "SCHOOL_LEVEL_RULE_EXTRACTION",
            "extraction_versions": ["source-unit-v5"],
            "prompt_version": "v14",
            "schema_key": "m8_rule_extract_units_v9",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "prefilter_prompt_version": "v5",
            "prefilter_schema_version": "v2",
            "prefilter_route_version": (
                "rule-prefilter-deepseek-flash-v1"
            ),
            "clause_context_max_input_chars": 12000,
            "case_partitions": {
                "case-debug": "DEBUG",
                "case-holdout": "HOLDOUT",
            },
        }
        dataset = SimpleNamespace(
            manifest=manifest,
            cases=(
                {"case_id": "case-debug"},
                {"case_id": "case-holdout"},
            ),
            dataset_sha256="a" * 64,
        )

        module.validate_real_eval_dataset(dataset)
        policy = module.prefilter_shadow_policy(dataset)
        self.assertEqual(policy["prefilter_prompt_version"], "v5")
        self.assertEqual(policy["prefilter_schema_version"], "v2")

        contract = module._observed_limit_contract(dataset)
        self.assertEqual(contract["extraction_version"], "source-unit-v5")
        self.assertEqual(contract["prompt_version"], "v14")
        self.assertEqual(
            contract["schema_key"],
            "m8_rule_extract_units_v9",
        )
        self.assertEqual(contract["schema_version"], "v1")
        self.assertEqual(contract["prefilter_prompt_version"], "v5")
        self.assertEqual(contract["prefilter_schema_version"], "v2")
        self.assertEqual(
            contract["clause_context_max_input_chars"],
            12000,
        )

        case = {
            "case_id": "case-debug",
            "document_id": "document-debug",
            "source_text": "第一章 总则\n第一条 外语要求\n英语专业限招英语语种考生。",
            "extraction_version": "source-unit-v5",
            "prompt_version": "v14",
            "source_snapshot_sha256": "a" * 64,
        }
        request = eval_module._build_request(
            case,
            manifest,
            model=object(),
            prefilter_policy=policy,
        )
        self.assertEqual(
            request.policy.schema_key,
            "m8_rule_extract_units_v9",
        )
        self.assertEqual(
            request.policy.clause_context_max_input_chars,
            12000,
        )
        self.assertEqual(
            eval_module.dataset_identity(manifest)[
                "clause_context_max_input_chars"
            ],
            12000,
        )

    def test_v010_uses_parent_child_context_v3_contract(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v010_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v010_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        manifest = {
            "dataset_version": (
                "charter-rule-extraction-hunan-2025-v0.10.0-draft"
            ),
            "owner_status": "SIGNED_OFF",
            "immutable": True,
            "evaluation_stage": "SCHOOL_LEVEL_RULE_EXTRACTION",
            "extraction_versions": ["source-unit-v6"],
            "prompt_version": "v15",
            "schema_key": "m8_rule_extract_units_v9",
            "schema_version": "v1",
            "unitization_version": "source-units-v5",
            "hard_cue_inventory_version": "hard-cues-v5",
            "prefilter_prompt_version": "v5",
            "prefilter_schema_version": "v2",
            "prefilter_route_version": (
                "rule-prefilter-deepseek-flash-v1"
            ),
            "clause_context_grouping_version": (
                "complete-clause-context-v3"
            ),
            "clause_context_max_input_chars": 12000,
            "case_partitions": {
                "case-debug": "DEBUG",
                "case-holdout": "HOLDOUT",
            },
        }
        dataset = SimpleNamespace(
            manifest=manifest,
            cases=(
                {"case_id": "case-debug"},
                {"case_id": "case-holdout"},
            ),
            dataset_sha256="a" * 64,
        )

        module.validate_real_eval_dataset(dataset)
        contract = module._observed_limit_contract(dataset)
        self.assertEqual(contract["extraction_version"], "source-unit-v6")
        self.assertEqual(contract["prompt_version"], "v15")
        self.assertEqual(
            contract["clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertEqual(
            eval_module.dataset_identity(manifest)[
                "clause_context_grouping_version"
            ],
            "complete-clause-context-v3",
        )

        missing_grouping = dict(manifest)
        del missing_grouping["clause_context_grouping_version"]
        with self.assertRaisesRegex(
            ValueError,
            "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
            "clause_context_grouping_version",
        ):
            module.validate_real_eval_dataset(
                SimpleNamespace(
                    manifest=missing_grouping,
                    cases=dataset.cases,
                    dataset_sha256="a" * 64,
                )
            )

    def test_v0101_real_contract_ignores_fixture_only_case(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_v0101_contract",
            REAL_MODULE_PATH,
        )
        eval_module = load_script(
            "charter_rule_extraction_eval_for_v0101_contract",
            ROOT / "scripts" / "charter_rule_extraction_eval.py",
        )
        dataset = eval_module.load_dataset(DATASET_V0101_DRAFT)
        signed_manifest = dict(dataset.manifest)
        signed_manifest["owner_status"] = "SIGNED_OFF"
        signed = replace(dataset, manifest=signed_manifest)

        module.validate_real_eval_dataset(signed)

        contract = module._observed_limit_contract(signed)
        self.assertEqual(contract["extraction_version"], "source-unit-v6")
        self.assertEqual(contract["prompt_version"], "v15")
        self.assertEqual(
            contract["clause_context_grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertFalse(
            eval_module.case_supports_evaluation_mode(
                next(
                    case
                    for case in signed.cases
                    if case["case_id"]
                    == "context-052-inheritance-conflict"
                ),
                "REAL_MODEL",
            )
        )
        self.assertTrue(
            eval_module.case_supports_evaluation_mode(
                next(
                    case
                    for case in signed.cases
                    if case["case_id"]
                    == "context-053-condition-reference"
                ),
                "REAL_MODEL",
            )
        )

    def test_budget_guard_fails_closed_on_attempt_cost_and_unknown(self) -> None:
        module = load_script(
            "charter_rule_extraction_real_eval_budget",
            REAL_MODULE_PATH,
        )
        limits = module.RealEvalLimits(
            provider_attempt_limit=100,
            cost_limit_cny=10.0,
            cny_per_usd=7.7,
            token_limit=5_000_000,
        )

        allowed = module.evaluate_budget_guard(
            provider_attempts=98,
            cost_micro_usd=0,
            unknown_cost_count=0,
            max_attempts_per_call=2,
            limits=limits,
        )
        attempt_stop = module.evaluate_budget_guard(
            provider_attempts=99,
            cost_micro_usd=0,
            unknown_cost_count=0,
            max_attempts_per_call=2,
            limits=limits,
        )
        cost_stop = module.evaluate_budget_guard(
            provider_attempts=0,
            cost_micro_usd=limits.cost_limit_micro_usd,
            unknown_cost_count=0,
            max_attempts_per_call=2,
            limits=limits,
        )
        unknown_stop = module.evaluate_budget_guard(
            provider_attempts=0,
            cost_micro_usd=0,
            unknown_cost_count=1,
            max_attempts_per_call=2,
            limits=limits,
        )

        self.assertTrue(allowed["allowed"])
        self.assertEqual(allowed["stop_reason"], "")
        for result, reason in (
            (attempt_stop, "PROVIDER_ATTEMPT_LIMIT"),
            (cost_stop, "COST_LIMIT"),
            (unknown_stop, "PARTIAL_UNKNOWN_COST"),
        ):
            self.assertFalse(result["allowed"])
            self.assertEqual(result["stop_reason"], reason)

    def test_fixture_cli_writes_v05_report_with_current_version(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--fixture",
                    "--dataset",
                    str(DATASET_V05),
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
            self.assertEqual(report["mode"], "FIXTURE")
            self.assertEqual(report["extraction_version"], "source-unit-v3")
            self.assertEqual(
                report["dataset_version"],
                "charter-rule-extraction-hunan-2025-v0.5.0-draft",
            )
            self.assertFalse(report["plan_binding_evaluated"])
            self.assertEqual(
                report["gate_status"],
                "BLOCKED_PENDING_SIGNOFF",
            )

    def test_fixture_cli_runs_signed_v06(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--fixture",
                    "--dataset",
                    str(DATASET_V06),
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
            self.assertEqual(report["mode"], "FIXTURE")
            self.assertEqual(
                report["dataset_version"],
                "charter-rule-extraction-hunan-2025-v0.6.0",
            )
            self.assertEqual(report["owner_status"], "SIGNED_OFF")
            self.assertEqual(report["gate_status"], "PASS")
            self.assertFalse(report["authoritative_quality"])
            self.assertEqual(report["failed_case_ids"], [])
            self.assertEqual(
                report["partition_case_counts"],
                {"DEBUG": 22, "HOLDOUT": 11},
            )
            self.assertEqual(
                report["dataset_identity"][
                    "prefilter_prompt_version"
                ],
                "v3",
            )
            self.assertEqual(
                report["dataset_identity"]["hard_cue_inventory_version"],
                "hard-cues-v5",
            )

    def test_fixture_cli_runs_signed_v07(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--fixture",
                    "--dataset",
                    str(DATASET_V07),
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
                "charter-rule-extraction-hunan-2025-v0.7.0",
            )
            self.assertEqual(report["owner_status"], "SIGNED_OFF")
            self.assertEqual(report["gate_status"], "PASS")
            self.assertFalse(report["authoritative_quality"])
            self.assertEqual(report["failed_case_ids"], [])
            self.assertEqual(
                report["partition_case_counts"],
                {"DEBUG": 24, "HOLDOUT": 13},
            )
            self.assertEqual(
                report["dataset_identity"]["prompt_version"],
                "v12",
            )
            self.assertEqual(
                report["dataset_identity"][
                    "prefilter_prompt_version"
                ],
                "v4",
            )

    def test_fixture_cli_runs_v08_without_failed_cases(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--fixture",
                    "--dataset",
                    str(DATASET_V08),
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
                "charter-rule-extraction-hunan-2025-v0.8.0",
            )
            self.assertEqual(report["owner_status"], "SIGNED_OFF")
            self.assertEqual(report["gate_status"], "PASS")
            self.assertEqual(report["failed_case_ids"], [])
            self.assertEqual(
                report["partition_case_counts"],
                {"DEBUG": 28, "HOLDOUT": 15},
            )
            self.assertEqual(
                report["extraction_version"],
                "source-unit-v4",
            )
            self.assertEqual(
                report["dataset_identity"]["prefilter_prompt_version"],
                "v4",
            )
            self.assertEqual(
                report["dataset_identity"]["prompt_version"],
                "v13",
            )

    def test_fixture_cli_runs_v0101_draft_without_failed_cases(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI_PATH),
                    "--fixture",
                    "--dataset",
                    str(DATASET_V0101_DRAFT),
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
                "charter-rule-extraction-hunan-2025-v0.10.1-draft",
            )
            self.assertEqual(
                report["owner_status"],
                "PENDING_SIGNOFF",
            )
            self.assertEqual(
                report["gate_status"],
                "BLOCKED_PENDING_SIGNOFF",
            )
            self.assertFalse(report["authoritative_quality"])
            self.assertEqual(report["failed_case_ids"], [])
            self.assertEqual(
                report["partition_case_counts"],
                {"DEBUG": 33, "HOLDOUT": 19},
            )
            self.assertEqual(report["evaluated_case_count"], 52)
            self.assertEqual(report["excluded_case_ids"], [])
            self.assertEqual(
                report["extraction_version"],
                "source-unit-v6",
            )
            self.assertEqual(
                report["clause_context_grouping_version"],
                "complete-clause-context-v3",
            )
            self.assertEqual(
                report["clause_context_summary"][
                    "size_fallback_count"
                ],
                0,
            )


if __name__ == "__main__":
    unittest.main()
