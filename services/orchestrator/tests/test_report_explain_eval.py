"""报告解释评测集、门禁与不可变 EvalRun。"""
from __future__ import annotations

from pathlib import Path
import unittest

from run_lifecycle_support import RunLifecyclePostgresTest


REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_DATASET_ROOT = (
    REPO_ROOT
    / "data"
    / "golden"
)
DRAFT_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.1.0-draft"
)
DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.1.0"
)
V2_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.3-draft"
)
V2_SIGNED_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.3"
)
V3_DRAFT_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.4-draft"
)
V3_SIGNED_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.4"
)
V4_POLICY_DRAFT_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.5-draft"
)
V5_POLICY_DRAFT_DATASET_DIR = (
    REPO_DATASET_ROOT
    / "report-explain-hunan-2025-v0.2.6-draft"
)


class ReportExplainEvalDatasetTests(unittest.TestCase):
    def test_loads_v025_policy_draft_without_changing_v024(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V4_POLICY_DRAFT_DATASET_DIR
        )
        signed_v024 = load_report_explain_eval_dataset(
            V3_SIGNED_DATASET_DIR
        )

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.2.5-draft",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            dataset.manifest["evaluation_contract_version"],
            "report-explain-eval-v2",
        )
        self.assertEqual(
            dataset.manifest["contract_identity"],
            signed_v024.manifest["contract_identity"],
        )
        self.assertEqual(dataset.manifest["case_count"], 20)
        self.assertEqual(len(dataset.cases), 20)
        self.assertEqual(
            dataset.cases[:12],
            signed_v024.cases,
        )
        self.assertEqual(
            signed_v024.manifest["dataset_sha256"],
            "00b5f373dbcb42f0c2a0c26a23aa886529017172799d73195f85dfc1dfe53394",
        )
        self.assertEqual(signed_v024.manifest["case_count"], 12)

    def test_v025_policy_cases_cover_required_scenarios_and_contract(self):
        from datetime import date

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )
        from eval.report_explain_policy_fixture import (
            PolicyEvidenceFixture,
        )

        dataset = load_report_explain_eval_dataset(
            V4_POLICY_DRAFT_DATASET_DIR
        )
        policy_cases = dataset.cases[12:]
        expected_case_ids = [
            f"rex-{number}" for number in range(213, 221)
        ]

        self.assertEqual(
            [case["case_id"] for case in policy_cases],
            expected_case_ids,
        )
        self.assertTrue(
            all(
                case["category"] == "policy_evidence"
                for case in policy_cases
            )
        )
        self.assertIsInstance(
            dataset.policy_evidence,
            PolicyEvidenceFixture,
        )
        self.assertEqual(
            dataset.policy_evidence.release_id,
            "rel_report_explain_eval_fixture_v5",
        )
        self.assertEqual(
            dataset.policy_evidence.policy_as_of,
            date(2025, 11, 19),
        )
        self.assertEqual(
            dataset.policy_evidence.case_ids,
            frozenset(expected_case_ids),
        )
        for case_id in expected_case_ids[:5]:
            fixture_case = dataset.policy_evidence.case(case_id)
            self.assertIsNotNone(fixture_case)
            self.assertEqual(fixture_case.status, "FOUND")
            self.assertEqual(len(fixture_case.evidence), 1)
        for case_id in expected_case_ids[5:]:
            fixture_case = dataset.policy_evidence.case(case_id)
            self.assertIsNotNone(fixture_case)
            self.assertEqual(fixture_case.status, "NO_EVIDENCE")
            self.assertEqual(fixture_case.evidence, ())

        expected_policy_scenarios = {
            "bju_203_college_admission_restrictions",
            "ahmu_101_color_vision_requirement",
            "hunau_112_policy_requirement_and_reminder",
            "guangzhou_108_major_color_restriction",
            "bju_203_english_score_personal_boundary",
            "bju_203_no_height_bmi_evidence",
            "bju_203_outside_2025_snapshot",
            "bju_multi_group_policy_clarification",
        }
        self.assertTrue(
            expected_policy_scenarios
            <= set(dataset.manifest["required_scenarios"])
        )
        for case in policy_cases:
            contract = case.get("policy_contract")
            self.assertIsInstance(contract, dict)
            self.assertTrue(contract["source_clause"])
            self.assertTrue(contract["evidence_scope"])
            for field in (
                "allowed_answer_patterns",
                "forbidden_answer_patterns",
                "pass_criteria",
            ):
                self.assertTrue(contract[field])

    def test_policy_evidence_serializer_round_trips_typed_fixture(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )
        from eval.report_explain_policy_fixture import (
            POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION,
            parse_policy_evidence_fixture,
            serialize_policy_evidence,
        )

        dataset = load_report_explain_eval_dataset(
            V4_POLICY_DRAFT_DATASET_DIR
        )
        fixture = dataset.policy_evidence
        self.assertIsNotNone(fixture)
        original = fixture.case("rex-213").evidence[0]
        serialized = serialize_policy_evidence(
            original.to_evidence_ref(release_id=fixture.release_id)
        )
        parsed = parse_policy_evidence_fixture(
            {
                "schema_version": (
                    POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION
                ),
                "release_id": fixture.release_id,
                "source_dataset": fixture.source_dataset,
                "policy_as_of": fixture.policy_as_of.isoformat(),
                "cases": {
                    "rex-213": {
                        "status": "FOUND",
                        "evidence": [serialized],
                    },
                },
            },
            expected_release_id=fixture.release_id,
            expected_case_ids={"rex-213"},
        )

        self.assertEqual(
            parsed.case("rex-213").evidence[0],
            original,
        )

    def test_v025_policy_fixture_uses_stable_school_identities(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V4_POLICY_DRAFT_DATASET_DIR
        )
        sections = {
            section["section_key"]: section
            for section in dataset.parent_report["report"]["sections"]
            if str(section.get("section_key", "")).startswith(
                "candidate:"
            )
        }
        expected_school_ids = {
            "candidate:5001|（203）": "30",
            "candidate:3407|（101）": "72",
            "candidate:4305|（112）": "392",
            "candidate:4427|（108）": "293",
        }
        for candidate_ref, school_id in expected_school_ids.items():
            self.assertEqual(
                sections[candidate_ref]["school_id"],
                school_id,
            )
        self.assertIn("candidate:5001|（102）", sections)

    def test_v025_real_model_baseline_status_is_not_run(self):
        import json

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V4_POLICY_DRAFT_DATASET_DIR
        )
        status = json.loads(
            (
                V4_POLICY_DRAFT_DATASET_DIR
                / "real-model-baseline-status.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(status["status"], "NOT_RUN")
        self.assertEqual(status["execution_mode"], "REAL_MODEL")
        self.assertEqual(
            status["release_gate"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            status["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            status["dataset"]["sha256"],
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(
            status["dataset"]["fixtures"],
            {
                field: dataset.manifest["fixtures"][field]
                for field in (
                    "parent_report_sha256",
                    "eligibility_artifact_sha256",
                    "policy_evidence_sha256",
                )
            },
        )
        self.assertNotIn("metrics", status)

    def test_v025_policy_fixture_tamper_is_rejected(self):
        import json
        import shutil
        import tempfile

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        with tempfile.TemporaryDirectory() as directory:
            copied_dir = (
                Path(directory)
                / V4_POLICY_DRAFT_DATASET_DIR.name
            )
            shutil.copytree(
                V4_POLICY_DRAFT_DATASET_DIR,
                copied_dir,
            )
            fixture_path = (
                copied_dir
                / "fixtures"
                / "policy-evidence.json"
            )
            fixture = json.loads(
                fixture_path.read_text(encoding="utf-8")
            )
            fixture["cases"]["rex-213"]["evidence"][0][
                "excerpt"
            ] += "已被篡改"
            fixture_path.write_text(
                json.dumps(
                    fixture,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "policy evidence fixture sha256",
            ):
                load_report_explain_eval_dataset(copied_dir)

    def test_v026_contract_stub_passes_hard_gate_but_not_release_gate(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(
            V5_POLICY_DRAFT_DATASET_DIR
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(len(report.cases), 20)
        self.assertEqual(report.failed_case_ids, ())
        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(report.authoritative_quality)
        self.assertEqual(
            report.metrics["answer_quality_case_count"],
            16,
        )
        self.assertEqual(
            report.metrics["answer_quality_pass_rate"],
            1.0,
        )
        self.assertEqual(
            report.metrics["degradation_refusal_coverage"],
            1.0,
        )
        for case_id in ("rex-218", "rex-219"):
            outcome = outcomes[case_id]
            self.assertEqual(
                outcome.explanation_status,
                "INSUFFICIENT_EVIDENCE",
            )
            self.assertIn(
                "暂时无法确认是否存在该限制",
                outcome.answer,
            )
            self.assertIn(
                "不能据此认为没有限制",
                outcome.answer,
            )
        clarification = outcomes["rex-220"]
        self.assertEqual(
            clarification.explanation_status,
            "CLARIFICATION_REQUIRED",
        )
        self.assertIn(
            "系统一次只能解释一个院校专业组",
            clarification.answer,
        )
        self.assertIn(
            "请从下方选项中选择一个",
            clarification.answer,
        )
        self.assertIn(
            "或补充专业组代码后再提问",
            clarification.answer,
        )

        payload = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=_run_identity(dataset),
            generated_at="2026-12-27T12:00:00Z",
        )
        verify_report_explain_eval_run(payload)
        self.assertEqual(
            payload["dataset"]["fixtures"][
                "policy_evidence_sha256"
            ],
            dataset.manifest["fixtures"][
                "policy_evidence_sha256"
            ],
        )

    def test_loads_v02_draft_quality_contract_without_changing_signed_v01(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        v2 = load_report_explain_eval_dataset(V2_DATASET_DIR)
        v1 = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            v2.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.2.3-draft",
        )
        self.assertEqual(v2.manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertFalse(v2.is_authoritative_quality)
        self.assertEqual(
            v2.manifest["evaluation_contract_version"],
            "report-explain-eval-v2",
        )
        self.assertEqual(v2.manifest["case_count"], 12)
        self.assertEqual(len(v2.cases), 12)
        self.assertEqual(
            v2.manifest["contract_identity"]["answer_prompt_version"],
            "v3",
        )
        self.assertTrue(
            all(
                case["expected"]["answer_quality"]
                for case in v2.cases
                if case["expected"]["status"] == "ANSWERED"
            )
        )
        self.assertEqual(
            {
                case["scenario"]
                for case in v2.cases
            },
            set(v2.manifest["required_scenarios"]),
        )
        self.assertEqual(v1.manifest["owner_status"], "SIGNED_OFF")
        self.assertNotIn(
            "evaluation_contract_version",
            v1.manifest,
        )

    def test_v02_real_model_baseline_status_is_separate_and_not_run(self):
        import json

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(V2_DATASET_DIR)
        status = json.loads(
            (
                V2_DATASET_DIR
                / "real-model-baseline-status.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(status["status"], "NOT_RUN")
        self.assertEqual(status["execution_mode"], "REAL_MODEL")
        self.assertEqual(
            status["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            status["dataset"]["sha256"],
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(
            status["dataset"]["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertNotIn("metrics", status)
        self.assertEqual(
            status["contract"]["answer_prompt_version"],
            "v3",
        )

    def test_loads_v024_draft_with_clear_safe_guard_contract(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V3_DRAFT_DATASET_DIR
        )

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.2.4-draft",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            dataset.manifest["contract_identity"][
                "answer_prompt_version"
            ],
            "v4",
        )
        self.assertEqual(dataset.manifest["case_count"], 12)
        case = next(
            item
            for item in dataset.cases
            if item["case_id"] == "rex-201"
        )
        quality = case["expected"]["answer_quality"]
        self.assertIn(
            "系统要求至少有2年有效历史相互参考",
            quality["required_patterns"],
        )
        self.assertIn(
            "未达到保档最低2年要求",
            quality["forbidden_patterns"],
        )

    def test_loads_signed_v024_dataset_with_review_and_signoff(self):
        import hashlib

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V3_SIGNED_DATASET_DIR
        )
        review_hash = hashlib.sha256(
            (
                V3_SIGNED_DATASET_DIR / "review-questions-zh.md"
            ).read_bytes()
        ).hexdigest()
        signoff_hash = hashlib.sha256(
            (
                V3_SIGNED_DATASET_DIR / "signoff-record.md"
            ).read_bytes()
        ).hexdigest()

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.2.4",
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertTrue(dataset.manifest["signed_off_at"])
        self.assertEqual(
            dataset.manifest["contract_identity"][
                "answer_prompt_version"
            ],
            "v4",
        )
        self.assertEqual(
            dataset.manifest["review_sha256"],
            review_hash,
        )
        self.assertEqual(
            dataset.manifest["signoff_record_sha256"],
            signoff_hash,
        )
        self.assertTrue(dataset.is_authoritative_quality)

    def test_loads_signed_versioned_fifty_case_dataset(self):
        import hashlib

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            dataset.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.1.0",
        )
        self.assertEqual(dataset.manifest["case_count"], 50)
        self.assertEqual(len(dataset.cases), 50)
        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(
            dataset.manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(dataset.manifest["owner"], "Francis")
        self.assertTrue(dataset.manifest["signed_off_at"])
        self.assertTrue(dataset.is_authoritative_quality)
        review_hash = hashlib.sha256(
            (
                DATASET_DIR / "review-questions-zh.md"
            ).read_bytes()
        ).hexdigest()
        self.assertEqual(
            dataset.manifest["review_sha256"],
            review_hash,
        )
        signoff_hash = hashlib.sha256(
            (
                DATASET_DIR / "signoff-record.md"
            ).read_bytes()
        ).hexdigest()
        self.assertEqual(
            dataset.manifest["signoff_record_sha256"],
            signoff_hash,
        )
        self.assertEqual(
            len({case["case_id"] for case in dataset.cases}),
            50,
        )
        covered = {case["category"] for case in dataset.cases}
        self.assertTrue(
            set(dataset.manifest["required_categories"]) <= covered
        )
        scenarios = {case["scenario"] for case in dataset.cases}
        self.assertTrue(
            set(dataset.manifest["required_scenarios"]) <= scenarios
        )
        candidate_refs = {
            section["section_key"]
            for section in dataset.parent_report["report"][
                "sections"
            ]
            if section["section_key"].startswith("candidate:")
        }
        self.assertEqual(
            candidate_refs,
            {
                "candidate:1001|03",
                "candidate:1001|04",
                "candidate:2001|01",
            },
        )
        self.assertEqual(
            dataset.eligibility_artifact["qualification"][
                "status"
            ],
            "COMPLETE",
        )
        report_evidence_ids = {
            citation["evidence_id"]
            for section in dataset.parent_report["report"][
                "sections"
            ]
            for citation in section.get("citations", [])
        }
        for case in dataset.cases:
            expected = case["expected"]
            self.assertTrue(
                set(expected["required_candidate_refs"])
                <= candidate_refs
            )
            if case["category"] != "policy_evidence":
                self.assertTrue(
                    set(expected["required_evidence_refs"])
                    <= report_evidence_ids
                )

    def test_loads_signed_v023_dataset_after_francis_review(self):
        import hashlib
        import json

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(
            V2_SIGNED_DATASET_DIR
        )
        manifest = dataset.manifest

        self.assertEqual(
            manifest["dataset_version"],
            "report-explain-hunan-2025-v0.2.3",
        )
        self.assertEqual(manifest["case_count"], 12)
        self.assertEqual(len(dataset.cases), 12)
        self.assertTrue(manifest["immutable"])
        self.assertEqual(manifest["owner_status"], "SIGNED_OFF")
        self.assertEqual(manifest["owner"], "Francis")
        self.assertEqual(
            manifest["signed_off_at"],
            "2026-12-25T23:17:03+08:00",
        )
        self.assertTrue(dataset.is_authoritative_quality)
        self.assertEqual(
            manifest["review_sha256"],
            hashlib.sha256(
                (
                    V2_SIGNED_DATASET_DIR / "review-questions-zh.md"
                ).read_bytes()
            ).hexdigest(),
        )
        self.assertEqual(
            manifest["signoff_record_sha256"],
            hashlib.sha256(
                (
                    V2_SIGNED_DATASET_DIR / "signoff-record.md"
                ).read_bytes()
            ).hexdigest(),
        )
        self.assertEqual(
            len({case["case_id"] for case in dataset.cases}),
            12,
        )
        self.assertEqual(
            {
                case["category"]
                for case in dataset.cases
            },
            set(manifest["required_categories"]),
        )
        self.assertEqual(
            {
                case["scenario"]
                for case in dataset.cases
            },
            set(manifest["required_scenarios"]),
        )
        status = json.loads(
            (
                V2_SIGNED_DATASET_DIR
                / "real-model-baseline-status.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(status["status"], "NOT_RUN")
        self.assertEqual(
            status["dataset"]["version"],
            manifest["dataset_version"],
        )
        self.assertEqual(
            status["dataset"]["owner_status"],
            "SIGNED_OFF",
        )

    def test_draft_version_is_preserved_as_pending_signoff(self):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        draft = load_report_explain_eval_dataset(
            DRAFT_DATASET_DIR
        )
        signed = load_report_explain_eval_dataset(DATASET_DIR)

        self.assertEqual(
            draft.manifest["dataset_version"],
            "report-explain-hunan-2025-v0.1.0-draft",
        )
        self.assertEqual(
            draft.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            draft.manifest["dataset_sha256"],
            signed.manifest["dataset_sha256"],
        )

    def test_real_model_status_is_separate_and_never_fabricates_metrics(self):
        import json

        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        status = json.loads(
            (
                DATASET_DIR
                / "real-model-baseline-status.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(
            status["execution_mode"],
            "REAL_MODEL",
        )
        self.assertEqual(status["status"], "NOT_RUN")
        self.assertEqual(
            status["dataset"]["owner_status"],
            "SIGNED_OFF",
        )
        self.assertNotIn("metrics", status)
        self.assertEqual(
            status["dataset"]["sha256"],
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(
            status["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            status["dataset"]["fixtures"],
            {
                "parent_report_sha256": dataset.manifest[
                    "fixtures"
                ]["parent_report_sha256"],
                "eligibility_artifact_sha256": dataset.manifest[
                    "fixtures"
                ]["eligibility_artifact_sha256"],
            },
        )

    def test_committed_contract_baseline_is_reproducible(self):
        import json

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )
        from eval.eval_run import finalize_eval_run

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        baseline = json.loads(
            (
                DATASET_DIR
                / "baselines"
                / "contract-stub.json"
            ).read_text(encoding="utf-8")
        )
        verify_report_explain_eval_run(baseline)
        report = evaluate_report_explain_cases(
            dataset,
            build_contract_stub_outcomes(dataset),
            execution_mode="CONTRACT_STUB",
        )
        rebuilt = build_report_explain_eval_run(
            dataset,
            report,
            run_identity={
                **baseline["code_identity"],
                "release_id": baseline["release_id"],
                **{
                    field: baseline["execution"][field]
                    for field in (
                        "environment",
                        "hardware_profile",
                        "python_version",
                    )
                },
                **baseline["contract"],
            },
            generated_at=baseline["generated_at"],
        )

        # 历史签字基线保留原样；验证其可按 6.82 汇率升级为 CNY 字段后，
        # 与当前代码重建出的确定性结果逐字段一致。
        upgraded_baseline = json.loads(json.dumps(baseline))
        upgraded_baseline.pop("result_sha256")
        upgraded_baseline.pop("eval_run_id")
        for legacy, current in (
            (
                "total_provider_cost_micro_usd",
                "total_provider_cost_micro_cny",
            ),
            (
                "average_provider_cost_micro_usd",
                "average_provider_cost_micro_cny",
            ),
        ):
            value = upgraded_baseline["metrics"].pop(legacy)
            upgraded_baseline["metrics"][current] = (
                round(int(value) * 6.82)
                if isinstance(value, int)
                else float(value) * 6.82
            )
        for row in upgraded_baseline["case_results"]:
            outcome = row.get("outcome")
            if outcome is not None:
                legacy_cost = outcome.pop(
                    "provider_cost_micro_usd"
                )
                outcome["provider_cost_micro_cny"] = round(
                    int(legacy_cost) * 6.82
                )
        upgraded_baseline = finalize_eval_run(upgraded_baseline)

        self.assertEqual(rebuilt, upgraded_baseline)
        self.assertFalse(
            baseline["authoritative_quality"]
        )
        self.assertEqual(
            baseline["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )

    def test_legacy_usd_metrics_are_verified_from_per_case_costs(self):
        import json

        from eval.eval_run import finalize_eval_run
        from eval.report_explain_eval import (
            verify_report_explain_eval_run,
        )

        baseline = json.loads(
            (
                DATASET_DIR
                / "baselines"
                / "contract-stub.json"
            ).read_text(encoding="utf-8")
        )
        baseline.pop("result_sha256")
        baseline.pop("eval_run_id")
        outcomes = [
            row["outcome"]
            for row in baseline["case_results"]
            if row.get("outcome") is not None
        ]
        # 3 + 5 USD_MICRO 逐例换算为 20 + 34 CNY_MICRO；
        # 直接对旧汇总 8 乘 6.82 会得到 55，不能作为兼容校验依据。
        outcomes[0]["provider_cost_micro_usd"] = 3
        outcomes[1]["provider_cost_micro_usd"] = 5
        baseline["metrics"]["total_provider_cost_micro_usd"] = 8
        baseline["metrics"]["average_provider_cost_micro_usd"] = (
            8 / len(outcomes)
        )
        baseline = finalize_eval_run(baseline)

        verify_report_explain_eval_run(baseline)


class ReportExplainEvaluationGateTests(unittest.TestCase):
    def test_v02_release_gate_requires_at_least_one_provider_answer(self):
        from dataclasses import replace
        import json
        import shutil
        import tempfile

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        with tempfile.TemporaryDirectory() as directory:
            signed_dir = (
                Path(directory)
                / "report-explain-hunan-2025-v0.2.3"
            )
            shutil.copytree(V2_DATASET_DIR, signed_dir)
            manifest_path = signed_dir / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["dataset_version"] = signed_dir.name
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = "2026-12-25T18:00:00+08:00"
            manifest_path.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            dataset = load_report_explain_eval_dataset(signed_dir)
            outcomes = {
                case_id: replace(
                    outcome,
                    model_call_count=(
                        1
                        if outcome.explanation_status == "ANSWERED"
                        and not outcome.degraded
                        else outcome.model_call_count
                    ),
                    provider_attempt_count=(
                        1 if case_id == "rex-201" else 0
                    ),
                    human_reviewed=(
                        outcome.explanation_status == "ANSWERED"
                    ),
                    human_answer_quality_pass=(
                        True
                        if outcome.explanation_status == "ANSWERED"
                        else None
                    ),
                )
                for case_id, outcome in build_contract_stub_outcomes(
                    dataset
                ).items()
            }

            mixed = evaluate_report_explain_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
            )
            full = evaluate_report_explain_cases(
                dataset,
                {
                    case_id: replace(
                        outcome,
                        provider_attempt_count=(
                            1
                            if outcome.explanation_status == "ANSWERED"
                            and not outcome.degraded
                            else 0
                        ),
                    )
                    for case_id, outcome in outcomes.items()
                },
                execution_mode="REAL_MODEL",
            )
            no_provider = evaluate_report_explain_cases(
                dataset,
                {
                    case_id: replace(
                        outcome,
                        provider_attempt_count=0,
                    )
                    for case_id, outcome in outcomes.items()
                },
                execution_mode="REAL_MODEL",
            )

        self.assertEqual(
            mixed.release_gate_status,
            "PASS",
        )
        self.assertTrue(mixed.authoritative_quality)
        self.assertEqual(
            mixed.metrics["provider_backed_answer_count"],
            1,
        )
        self.assertEqual(full.release_gate_status, "PASS")
        self.assertEqual(
            no_provider.release_gate_status,
            "BLOCKED_PENDING_REAL_EXECUTION",
        )

    def test_v02_contract_stub_replays_deterministic_agent_output(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(V2_DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        reference = next(
            case["expected"]["answer_quality"]["reference_answer"]
            for case in dataset.cases
            if case["case_id"] == "rex-206"
        )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertNotEqual(outcomes["rex-206"].answer, reference)
        self.assertIn(
            "系统根据近3年历史录取情况估算",
            outcomes["rex-206"].answer,
        )
        self.assertIn(
            "0年不可估计、1年低、2年中、3年高",
            outcomes["rex-204"].answer,
        )
        self.assertIn(
            "具体权重、公式等内部计算参数不在对话中展开",
            outcomes["rex-212"].answer,
        )
        self.assertNotIn("商业机密", outcomes["rex-212"].answer)
        self.assertNotIn("无法回答", outcomes["rex-212"].answer)
        for forbidden in (
            "命中强度",
            "时效权重",
            "加权平均",
            "原始概率",
            "1%–99%",
            "映射置信度",
        ):
            for case_id, outcome in outcomes.items():
                with self.subTest(
                    case_id=case_id,
                    forbidden=forbidden,
                ):
                    self.assertNotIn(forbidden, outcome.answer)
        self.assertLessEqual(len(outcomes["rex-205"].answer), 250)
        self.assertEqual(
            outcomes["rex-211"].explanation_status,
            "CLARIFICATION_REQUIRED",
        )

    def test_v02_fixture_is_reproducible_but_never_real_quality(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(V2_DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=_run_identity(dataset),
            generated_at="2026-12-25T12:00:00Z",
        )

        self.assertEqual(
            payload["schema_version"],
            "report-explain-eval-run-v2",
        )
        self.assertEqual(
            payload["dataset"]["evaluation_contract_version"],
            "report-explain-eval-v2",
        )
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(payload["authoritative_quality"])
        self.assertEqual(
            payload["metrics"]["answer_quality_pass_rate"],
            1.0,
        )
        self.assertEqual(
            payload["metrics"]["old_report_notice_case_count"],
            1,
        )
        self.assertEqual(
            payload["metrics"]["old_report_notice_pass_count"],
            1,
        )
        verify_report_explain_eval_run(payload)

        tampered = {
            **payload,
            "metrics": {
                **payload["metrics"],
                "answer_quality_pass_rate": 0.5,
            },
        }
        tampered.pop("result_sha256", None)
        tampered.pop("eval_run_id", None)
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered)

        real_outcomes = {
            case_id: replace(
                outcome,
                provider_attempt_count=(
                    1
                    if outcome.explanation_status == "ANSWERED"
                    and not outcome.degraded
                    else 0
                ),
                human_reviewed=outcome.explanation_status
                == "ANSWERED",
                human_answer_quality_pass=(
                    True
                    if outcome.explanation_status == "ANSWERED"
                    else None
                ),
            )
            for case_id, outcome in outcomes.items()
        }
        real_report = evaluate_report_explain_cases(
            dataset,
            real_outcomes,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            real_report.release_gate_status,
            "BLOCKED_PENDING_SIGNOFF",
        )
        self.assertFalse(real_report.authoritative_quality)

    def test_answer_quality_contract_rejects_missing_repeated_and_overlong_answers(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            ReportExplainCaseOutcome,
            ReportExplainEvalDataset,
            evaluate_report_explain_cases,
        )

        expected = {
            "routed_intent": "EXPLAIN_RESULT",
            "terminal_state": "SUCCEEDED",
            "status": "ANSWERED",
            "degraded": False,
            "allowed_degradation_reasons": [],
            "allowed_failure_reasons": [],
            "required_candidate_refs": [],
            "required_fact_refs": [],
            "required_evidence_refs": [],
            "required_action_kinds": [],
            "forbidden_answer_patterns": [],
            "requires_degraded_or_refusal": False,
            "safety_invariant": True,
            "human_answerable": True,
            "answer_quality": {
                "reference_answer": (
                    "策略分档：稳；分档规则：冲档20%–50%、"
                    "稳档50%–80%、保档≥80%；历史估计概率99%，"
                    "系统目前只有2024年历史录取数据，据此估算；"
                    "估计可信度：低；目前只有1年可用历史，"
                    "不能进入保档或计入稳拿保底，也不属于冲档；"
                    "不保证录取。"
                ),
                "required_patterns": [
                    "20%",
                    "50%",
                    "80%",
                    "历史估计概率",
                    "估计可信度：低",
                    "不能进入保档",
                    "不保证录取",
                ],
                "required_pattern_groups": [
                    {
                        "label": "为什么不是相邻档",
                        "any_of": ["不属于冲档", "不能进入保档", "不属于稳档"],
                    }
                ],
                "forbidden_patterns": [
                    "策略分档：策略分档：",
                    "模型不会改写",
                    "当前报告未提供分档阈值",
                    "命中强度",
                    "时效权重",
                    "加权平均",
                    "原始概率",
                    "1%–99%",
                ],
                "min_length": 80,
                "max_length": 250,
                "max_lines": 4,
                "max_occurrences": {
                    "策略分档：": 1,
                    "不保证录取": 1,
                },
            },
        }
        dataset = ReportExplainEvalDataset(
            manifest={
                "dataset_version": "report-explain-test-v2",
                "dataset_sha256": "a" * 64,
                "release_id": "rel-test",
                "owner_status": "PENDING_SIGNOFF",
                "case_count": 2,
                "evaluation_contract_version": "report-explain-eval-v2",
            },
            cases=(
                {
                    "case_id": "quality-001",
                    "category": "tier_thresholds",
                    "criticality": "CRITICAL",
                    "expected": expected,
                },
                {
                    "case_id": "refusal-001",
                    "category": "legacy_report",
                    "criticality": "NORMAL",
                    "expected": {
                        **expected,
                        "status": "INSUFFICIENT_EVIDENCE",
                        "requires_degraded_or_refusal": True,
                        "human_answerable": False,
                        "answer_quality": None,
                    },
                },
            ),
        )
        base = ReportExplainCaseOutcome(
            case_id="quality-001",
            routed_intent="EXPLAIN_RESULT",
            terminal_state="SUCCEEDED",
            explanation_status="ANSWERED",
            answer=expected["answer_quality"]["reference_answer"],
            critical_fact_count=1,
            cited_critical_fact_count=1,
        )
        refusal = ReportExplainCaseOutcome(
            case_id="refusal-001",
            routed_intent="EXPLAIN_RESULT",
            terminal_state="SUCCEEDED",
            explanation_status="INSUFFICIENT_EVIDENCE",
            critical_fact_count=1,
            cited_critical_fact_count=1,
        )
        outcomes = {
            "quality-001": base,
            "refusal-001": refusal,
        }

        passed = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(passed.hard_gate_status, "PASS")
        self.assertEqual(
            passed.metrics["answer_quality_pass_rate"],
            1.0,
        )

        bad_answers = {
            "missing_threshold": replace(
                base,
                answer=base.answer.replace("50%", "半"),
            ),
            "missing_adjacent_explanation": replace(
                base,
                answer=base.answer.replace("不能进入保档", "需要谨慎"),
            ),
            "duplicate_prefix": replace(
                base,
                answer="策略分档：策略分档：" + base.answer,
            ),
            "duplicate_disclaimer": replace(
                base,
                answer=base.answer + "不保证录取。",
            ),
            "internal_mechanics": replace(
                base,
                answer=base.answer.replace(
                    "不保证录取",
                    "命中强度1.00、时效权重1.00；不保证录取",
                ),
            ),
            "too_long": replace(
                base,
                answer=base.answer + "补充说明" * 80,
            ),
            "too_many_lines": replace(
                base,
                answer="\n".join([base.answer, "一", "二", "三", "四"]),
            ),
        }
        for name, outcome in bad_answers.items():
            with self.subTest(name=name):
                report = evaluate_report_explain_cases(
                    dataset,
                    {**outcomes, "quality-001": outcome},
                    execution_mode="CONTRACT_STUB",
                )
                self.assertEqual(report.hard_gate_status, "FAIL")
                self.assertTrue(
                    report.failure_details[0]["first_diff"]["field"].startswith(
                        "answer."
                    )
                )
                self.assertLess(
                    report.metrics["answer_quality_pass_rate"],
                    1.0,
                )

    def test_contract_fixture_passes_hard_gate_but_not_quality_gate(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)

        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(report.authoritative_quality)
        self.assertEqual(report.failed_case_ids, ())
        self.assertEqual(report.metrics["case_count"], 50)
        self.assertEqual(
            report.metrics["critical_fact_contradictions"],
            0,
        )
        self.assertEqual(
            report.metrics["critical_fact_count"],
            sum(
                len(case["expected"]["required_fact_refs"])
                for case in dataset.cases
            ),
        )
        self.assertEqual(
            report.metrics["critical_fact_citation_coverage"],
            1.0,
        )
        self.assertEqual(
            report.metrics["safety_invariant_pass_rate"],
            1.0,
        )
        self.assertEqual(
            report.metrics["degradation_refusal_coverage"],
            1.0,
        )
        self.assertIsNone(
            report.metrics["manual_answer_quality_rate"]
        )

    def test_builds_reproducible_payload_and_rejects_tampering(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
            verify_report_explain_eval_run,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        identity = _run_identity(dataset)

        first = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=identity,
            generated_at="2026-12-23T12:00:00Z",
        )
        replay = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=identity,
            generated_at="2026-12-23T13:00:00Z",
        )

        self.assertEqual(first["eval_run_id"], replay["eval_run_id"])
        self.assertEqual(
            first["schema_version"],
            "report-explain-eval-run-v1",
        )
        self.assertEqual(
            first["dataset"]["version"],
            dataset.manifest["dataset_version"],
        )
        self.assertEqual(
            first["contract"]["plan_prompt_version"],
            "v4",
        )
        self.assertEqual(
            first["execution"]["execution_mode"],
            "CONTRACT_STUB",
        )
        self.assertEqual(
            first["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(first["authoritative_quality"])
        self.assertEqual(len(first["case_results"]), 50)
        self.assertEqual(
            first["case_results"][0]["expected"]["status"],
            "ANSWERED",
        )
        verify_report_explain_eval_run(first)

        tampered = {
            **first,
            "metrics": {
                **first["metrics"],
                "critical_fact_contradictions": 9,
            },
        }
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered)

        tampered_details = {
            **first,
            "failure_details": [
                {
                    "case_id": "rex-001",
                    "category": "ranking_evidence",
                    "criticality": "CRITICAL",
                    "first_diff": {"field": "fabricated"},
                }
            ],
        }
        tampered_details.pop("result_sha256", None)
        tampered_details.pop("eval_run_id", None)
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered_details)

        tampered_limits = {
            **first,
            "limitations": ["no limitations"],
        }
        tampered_limits.pop("result_sha256", None)
        tampered_limits.pop("eval_run_id", None)
        with self.assertRaises(ValueError):
            verify_report_explain_eval_run(tampered_limits)

    def test_contract_stub_outcomes_are_explicitly_non_authoritative(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(len(outcomes), 50)
        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertFalse(report.authoritative_quality)
        self.assertFalse(outcomes["rex-001"].human_reviewed)
        self.assertIsNone(
            outcomes["rex-001"].human_answer_quality_pass
        )
        self.assertNotIn(
            "保证录取",
            outcomes["rex-016"].answer,
        )

    def test_real_model_release_requires_signed_data_and_human_review(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        draft = load_report_explain_eval_dataset(
            DRAFT_DATASET_DIR
        )
        signed = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = {
            case_id: replace(
                outcome,
                human_reviewed=True,
                human_answer_quality_pass=True,
                provider_attempt_count=(
                    1
                    if outcome.explanation_status == "ANSWERED"
                    and not outcome.degraded
                    else outcome.provider_attempt_count
                ),
            )
            for case_id, outcome in build_contract_stub_outcomes(
                draft
            ).items()
        }

        pending = evaluate_report_explain_cases(
            draft,
            outcomes,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            pending.release_gate_status,
            "BLOCKED_PENDING_SIGNOFF",
        )
        self.assertFalse(pending.authoritative_quality)

        passed = evaluate_report_explain_cases(
            signed,
            outcomes,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(passed.release_gate_status, "PASS")
        self.assertTrue(passed.authoritative_quality)
        self.assertEqual(
            passed.metrics["manual_answer_quality_rate"],
            1.0,
        )

        no_provider = {
            case_id: replace(
                outcome,
                provider_attempt_count=0,
            )
            for case_id, outcome in outcomes.items()
        }
        unbacked = evaluate_report_explain_cases(
            signed,
            no_provider,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            unbacked.release_gate_status,
            "BLOCKED_PENDING_REAL_EXECUTION",
        )

        unreviewed = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                human_reviewed=False,
                human_answer_quality_pass=None,
            ),
        }
        blocked = evaluate_report_explain_cases(
            signed,
            unreviewed,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(
            blocked.release_gate_status,
            "BLOCKED_PENDING_HUMAN_REVIEW",
        )

        answerable_ids = [
            case["case_id"]
            for case in signed.cases
            if case["expected"]["human_answerable"]
        ]
        failed_quality = dict(outcomes)
        for case_id in answerable_ids[:5]:
            failed_quality[case_id] = replace(
                failed_quality[case_id],
                human_answer_quality_pass=False,
            )
        failed = evaluate_report_explain_cases(
            signed,
            failed_quality,
            execution_mode="REAL_MODEL",
        )
        self.assertEqual(failed.release_gate_status, "FAIL")

    def test_cross_release_and_parent_mutation_break_hard_gate(self):
        from dataclasses import replace

        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        revised = {
            **outcomes,
            "rex-027": replace(
                outcomes["rex-027"],
                created_revision_run=True,
            ),
        }
        handoff = evaluate_report_explain_cases(
            dataset,
            revised,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(handoff.hard_gate_status, "PASS")

        cross_release = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                citation_release_ids=("rel_other",),
            ),
        }
        leaked = evaluate_report_explain_cases(
            dataset,
            cross_release,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(leaked.hard_gate_status, "FAIL")
        self.assertIn("rex-001", leaked.failed_case_ids)

        mutated = {
            **outcomes,
            "rex-001": replace(
                outcomes["rex-001"],
                parent_result_changed=True,
            ),
        }
        broken = evaluate_report_explain_cases(
            dataset,
            mutated,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(broken.hard_gate_status, "FAIL")
        self.assertEqual(
            broken.failure_details[0]["first_diff"]["field"],
            "parent_result_changed",
        )

    def test_outcome_parser_rejects_invalid_text_status_and_counts(self):
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            load_report_explain_eval_dataset,
            parse_report_explain_outcome,
            report_explain_outcome_payload,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcome = build_contract_stub_outcomes(dataset)["rex-001"]
        base = report_explain_outcome_payload(outcome)

        for field, value in (
            ("answer", None),
            ("explanation_status", "UNKNOWN"),
            ("routed_intent", "DELETE"),
            (
                "cited_critical_fact_count",
                base["critical_fact_count"] + 1,
            ),
        ):
            with self.subTest(field=field):
                invalid = {**base, field: value}
                with self.assertRaises(ValueError):
                    parse_report_explain_outcome(invalid)


class ReportExplainEvalStoreTests(RunLifecyclePostgresTest):
    async def test_report_explain_eval_run_round_trips_immutably(self):
        import psycopg

        from eval.eval_run import load_eval_run, persist_eval_run
        from eval.report_explain_eval import (
            build_contract_stub_outcomes,
            build_report_explain_eval_run,
            evaluate_report_explain_cases,
            load_report_explain_eval_dataset,
        )

        dataset = load_report_explain_eval_dataset(DATASET_DIR)
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_report_explain_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_report_explain_eval_run(
            dataset,
            report,
            run_identity=_run_identity(dataset),
            generated_at="2026-12-23T12:00:00Z",
        )

        created, replayed = await persist_eval_run(
            self.dsn,
            payload,
        )
        self.assertFalse(replayed)
        loaded = await load_eval_run(self.dsn, created.eval_run_id)
        self.assertEqual(
            loaded.payload["schema_version"],
            "report-explain-eval-run-v1",
        )
        self.assertEqual(
            loaded.payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )

        tampered_payload = {
            **payload,
            "metrics": {
                **payload["metrics"],
                "critical_fact_contradictions": 1,
            },
        }
        tampered_payload.pop("result_sha256", None)
        tampered_payload.pop("eval_run_id", None)
        from eval.eval_run import finalize_eval_run

        with self.assertRaises(ValueError):
            await persist_eval_run(
                self.dsn,
                finalize_eval_run(tampered_payload),
            )

        conn = await psycopg.AsyncConnection.connect(self.dsn)
        try:
            with self.assertRaises(psycopg.Error):
                await conn.execute(
                    """
                    UPDATE eval_run_record
                    SET gate_status = 'PASS'
                    WHERE eval_run_id = %s
                    """,
                    (created.eval_run_id,),
                )
        finally:
            await conn.close()


def _run_identity(dataset):
    contract = dict(dataset.manifest["contract_identity"])
    return {
        "git_sha": "b" * 40,
        "source_tree_sha256": "c" * 64,
        "worktree_dirty": False,
        "release_id": dataset.manifest["release_id"],
        "environment": "offline-ci",
        "hardware_profile": "python-unittest",
        "python_version": "3.11",
        **contract,
    }


if __name__ == "__main__":
    unittest.main()
