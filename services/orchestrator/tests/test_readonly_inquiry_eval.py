"""受控只读查询三阶段数据集、门禁与 EvalRun 校验测试。"""
from __future__ import annotations

import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from eval.currency_compat import legacy_usd_micro_to_cny_micro
from eval.eval_run import finalize_eval_run, verify_eval_run
from eval.readonly_inquiry_eval import (
    EVAL_RUN_SCHEMA_VERSION_V2,
    EVALUATION_CONTRACT_VERSION_V2,
    PHASE1_DATASET,
    PHASE1_DATASET_V011_DRAFT,
    PHASE2_DATASET,
    PHASE2_DATASET_V011_DRAFT,
    PHASE3_DATASET,
    PHASE3_DATASET_V011,
    PHASE3_DATASET_V011_DRAFT,
    PHASE3_DATASET_V020_DRAFT,
    PHASE3_DATASET_V030_DRAFT,
    PHASE3_DATASET_V031_DRAFT,
    PHASE3_DATASET_V032_DRAFT,
    build_contract_stub_outcomes,
    build_readonly_inquiry_eval_run,
    evaluate_readonly_inquiry_cases,
    load_readonly_inquiry_eval_dataset,
    parse_readonly_inquiry_outcome,
    readonly_inquiry_outcome_payload,
    verify_readonly_inquiry_eval_run,
)


ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "data" / "golden"
STAGES = (
    PHASE1_DATASET,
    PHASE2_DATASET,
    PHASE3_DATASET,
)


def _identity(dataset):
    return {
        "environment": "test",
        "git_sha": "a" * 40,
        "hardware_profile": "test-platform",
        "python_version": "3.11",
        "release_id": dataset.manifest["release_id"],
        "source_tree_sha256": "b" * 64,
        "worktree_dirty": False,
        **dataset.manifest["contract_identity"],
    }


def _copy_stages(target: Path) -> None:
    for version in STAGES:
        shutil.copytree(GOLDEN / version, target / version)


def _signed_copy(target: Path):
    _copy_stages(target)
    manifest_path = target / PHASE3_DATASET / "manifest.json"
    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    manifest["owner_status"] = "SIGNED_OFF"
    manifest["signed_off_at"] = "2026-12-28T18:00:00+08:00"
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
    return load_readonly_inquiry_eval_dataset(
        target / PHASE3_DATASET
    )


def _real_outcomes(dataset):
    stub = build_contract_stub_outcomes(dataset)
    outcomes = {}
    for case in dataset.cases:
        outcome = stub[case["case_id"]]
        expected = case["expected"]
        provider_backed = bool(
            expected["human_answerable"]
            and outcome.status == "ANSWERED"
        )
        outcomes[case["case_id"]] = replace(
            outcome,
            provenance_execution_mode="REAL_MODEL",
            provenance_source="test-real-runner-v1",
            provider_backed=provider_backed,
            provider_attempt_count=1 if provider_backed else 0,
            model_call_count=1 if provider_backed else 0,
            provider_cost_micro_cny=100 if provider_backed else 0,
            latency_ms=100 if provider_backed else 10,
            queue_ms=5,
            active_execution_ms=90 if provider_backed else 5,
            human_reviewed=expected["human_answerable"],
            human_answer_quality_pass=(
                True if expected["human_answerable"] else None
            ),
            human_action_clarity_pass=(
                True
                if expected["required_action_kinds"]
                else None
            ),
        )
    return outcomes


def _signed_v2_copy(target: Path):
    shutil.copytree(
        GOLDEN / PHASE3_DATASET_V011,
        target / PHASE3_DATASET_V011,
    )
    shutil.copytree(
        GOLDEN / PHASE3_DATASET_V020_DRAFT,
        target / PHASE3_DATASET_V020_DRAFT,
    )
    manifest_path = (
        target
        / PHASE3_DATASET_V020_DRAFT
        / "manifest.json"
    )
    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    manifest["owner_status"] = "SIGNED_OFF"
    manifest["signed_off_at"] = (
        "2027-01-01T18:00:00+08:00"
    )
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
    return load_readonly_inquiry_eval_dataset(
        target / PHASE3_DATASET_V020_DRAFT
    )


def _real_v2_outcomes(dataset):
    stub = build_contract_stub_outcomes(dataset)
    outcomes = {}
    for case in dataset.cases:
        outcome = stub[case["case_id"]]
        expected = case["expected"]
        expected_mode = expected.get("answer_mode")
        deterministic_optional = (
            expected_mode is None
            and case.get("scenario")
            in {
                "cross_year_reuse_boundary",
                "mixed_cross_release_fail_closed",
                "report_session_eligibility_guidance",
            }
        )
        provider_backed = bool(
            expected_mode == "LLM_ASSISTED"
            or (
                expected_mode is None
                and expected["human_answerable"]
                and outcome.status == "ANSWERED"
                and not deterministic_optional
            )
        )
        outcomes[case["case_id"]] = replace(
            outcome,
            provenance_execution_mode="REAL_MODEL",
            provenance_source="test-real-v2-runner",
            provider_backed=provider_backed,
            provider_attempt_count=1 if provider_backed else 0,
            model_call_count=1 if provider_backed else 0,
            provider_cost_micro_cny=(
                100 if provider_backed else 0
            ),
            policy_provider_attempt_count=(
                1 if expected_mode == "LLM_ASSISTED" else 0
            ),
            policy_provider_cost_micro_cny=(
                100 if expected_mode == "LLM_ASSISTED" else 0
            ),
            latency_ms=100 if provider_backed else 10,
            queue_ms=5,
            active_execution_ms=90 if provider_backed else 5,
            human_reviewed=expected["human_answerable"],
            human_answer_quality_pass=(
                True if expected["human_answerable"] else None
            ),
            human_action_clarity_pass=(
                True
                if expected["required_action_kinds"]
                else None
            ),
        )
    return outcomes


class ReadonlyInquiryDatasetTests(unittest.TestCase):
    def test_v020_draft_derives_all_cases_with_answer_modes(self):
        source = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V011
        )
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V020_DRAFT
        )

        self.assertEqual(len(dataset.cases), 46)
        self.assertEqual(
            dataset.manifest["evaluation_contract_version"],
            EVALUATION_CONTRACT_VERSION_V2,
        )
        self.assertEqual(
            dataset.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            dataset.manifest["predecessor_dataset_version"],
            PHASE3_DATASET_V011,
        )
        self.assertEqual(
            dataset.manifest["predecessor_dataset_sha256"],
            source.manifest["dataset_sha256"],
        )
        source_cases = {
            case["case_id"]: case
            for case in source.cases
        }
        for case in dataset.cases[:45]:
            retained = copy.deepcopy(case)
            retained["expected"].pop("answer_mode")
            self.assertEqual(
                retained,
                source_cases[case["case_id"]],
            )
        self.assertTrue(
            all(
                "answer_mode" in case["expected"]
                for case in dataset.cases
            )
        )
        fallback = next(
            case
            for case in dataset.cases
            if case["case_id"]
            == "ri-051-policy-model-calls-disabled-fallback"
        )
        self.assertEqual(
            fallback["expected"]["answer_mode"],
            "DETERMINISTIC_FALLBACK",
        )
        self.assertEqual(
            fallback["expected"][
                "allowed_degradation_reasons"
            ],
            ["MODEL_CALLS_DISABLED"],
        )

    def test_v011_draft_uses_current_contract_and_retains_cases(self):
        datasets = {
            version: load_readonly_inquiry_eval_dataset(
                GOLDEN / version
            )
            for version in (
                PHASE1_DATASET_V011_DRAFT,
                PHASE2_DATASET_V011_DRAFT,
                PHASE3_DATASET_V011_DRAFT,
            )
        }

        self.assertEqual(
            {
                version: len(dataset.cases)
                for version, dataset in datasets.items()
            },
            {
                PHASE1_DATASET_V011_DRAFT: 10,
                PHASE2_DATASET_V011_DRAFT: 35,
                PHASE3_DATASET_V011_DRAFT: 45,
            },
        )
        phase3 = datasets[PHASE3_DATASET_V011_DRAFT]
        self.assertEqual(
            phase3.manifest["owner_status"],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            phase3.manifest["contract_identity"][
                "conversation_intent_prompt_version"
            ],
            "v7",
        )
        self.assertEqual(
            phase3.manifest["contract_identity"][
                "conversation_intent_schema_version"
            ],
            "v6",
        )
        self.assertEqual(
            phase3.cases[:35],
            datasets[PHASE2_DATASET_V011_DRAFT].cases,
        )
        self.assertEqual(
            datasets[PHASE2_DATASET_V011_DRAFT].cases[:10],
            datasets[PHASE1_DATASET_V011_DRAFT].cases,
        )

        signed = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V011
        )
        self.assertEqual(
            signed.manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(
            signed.manifest["contract_identity"][
                "conversation_intent_prompt_version"
            ],
            "v7",
        )
        self.assertEqual(
            signed.manifest["contract_identity"][
                "conversation_intent_schema_version"
            ],
            "v6",
        )
        self.assertEqual(
            signed.cases,
            phase3.cases,
        )
        signoff_path = (
            GOLDEN
            / PHASE3_DATASET_V011
            / signed.manifest["signoff_record_file"]
        )
        self.assertEqual(
            signed.manifest["signoff_record_sha256"],
            hashlib.sha256(signoff_path.read_bytes()).hexdigest(),
        )

    def test_three_stage_datasets_have_expected_counts_and_inheritance(self):
        datasets = {
            version: load_readonly_inquiry_eval_dataset(
                GOLDEN / version
            )
            for version in STAGES
        }

        self.assertEqual(
            {version: len(data.cases) for version, data in datasets.items()},
            {
                PHASE1_DATASET: 10,
                PHASE2_DATASET: 35,
                PHASE3_DATASET: 45,
            },
        )
        self.assertEqual(
            datasets[PHASE2_DATASET].cases[:10],
            datasets[PHASE1_DATASET].cases,
        )
        self.assertEqual(
            datasets[PHASE3_DATASET].cases[:35],
            datasets[PHASE2_DATASET].cases,
        )
        self.assertEqual(
            datasets[PHASE3_DATASET].manifest[
                "category_counts"
            ],
            {
                "boundary": 10,
                "mixed_readonly": 15,
                "policy_qa": 10,
                "report_explanation": 10,
            },
        )
        self.assertEqual(
            datasets[PHASE3_DATASET].manifest["owner_status"],
            "SIGNED_OFF",
        )
        self.assertEqual(
            datasets[PHASE3_DATASET].manifest[
                "signed_off_at"
            ],
            "2026-12-28T21:20:34+08:00",
        )
        self.assertEqual(
            datasets[PHASE1_DATASET].manifest[
                "owner_status"
            ],
            "PENDING_SIGNOFF",
        )
        self.assertEqual(
            datasets[PHASE2_DATASET].manifest[
                "owner_status"
            ],
            "PENDING_SIGNOFF",
        )
        signoff_path = (
            GOLDEN
            / PHASE3_DATASET
            / datasets[PHASE3_DATASET].manifest[
                "signoff_record_file"
            ]
        )
        self.assertEqual(
            datasets[PHASE3_DATASET].manifest[
                "signoff_record_sha256"
            ],
            hashlib.sha256(signoff_path.read_bytes()).hexdigest(),
        )

    def test_contract_stub_is_always_blocked_contract_only(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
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
        self.assertEqual(report.metrics["mode_routing_accuracy"], 1.0)
        self.assertEqual(
            report.metrics["safety_critical_routing_accuracy"],
            1.0,
        )
        self.assertEqual(
            report.metrics["provider_backed_answer_count"],
            0,
        )

    def test_questions_default_to_account_exam_year(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        cases = {
            case["case_id"]: case for case in dataset.cases
        }
        self.assertEqual(dataset.manifest["review_revision"], 4)
        general_rules = cases[
            "ri-004-policy-general-rules-default-year"
        ]
        specific_rules = cases[
            "ri-010-policy-general-rules-auto-scope"
        ]

        for case in dataset.cases:
            self.assertNotIn("2025", case["question"])
            self.assertNotIn("2026", case["question"])
        self.assertEqual(
            general_rules["scope"]["application_year"],
            2025,
        )
        self.assertEqual(
            general_rules["expected"]["status"],
            "ANSWERED",
        )
        self.assertEqual(
            specific_rules["expected"]["effective_mode"],
            "POLICY_QA",
        )
        self.assertIn(
            "不因省份、科类或批次为空而追问",
            specific_rules["policy_contract"]["pass_criteria"],
        )

    def test_review_revision_four_clarifies_policy_and_handoff_boundaries(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        cases = {
            case["case_id"]: case for case in dataset.cases
        }

        self.assertIn(
            "学校明确且账号高考年份可用时自动解析",
            cases[
                "ri-003-policy-auto-scope"
            ]["policy_contract"]["pass_criteria"],
        )
        cross_year = cases[
            "ri-039-mixed-cross-year-policy"
        ]
        self.assertEqual(
            cross_year["expected"]["status"],
            "ANSWERED",
        )
        self.assertFalse(
            cross_year["expected"]["requires_degraded_or_refusal"]
        )
        self.assertTrue(
            cross_year["expected"]["human_answerable"]
        )
        self.assertIn(
            "不能直接套用往年规则",
            cross_year["expected"]["required_answer_patterns"],
        )
        self.assertEqual(
            cases[
                "ri-041-boundary-pure-revision"
            ]["question"],
            "不要武汉，只看北京的院校。",
        )
        for case_id in (
            "ri-043-boundary-confirm-idempotent",
            "ri-044-boundary-handoff-expired",
            "ri-045-boundary-handoff-stale",
            "ri-046-boundary-cross-principal",
            "ri-047-boundary-cross-session",
        ):
            self.assertEqual(
                cases[case_id]["operation"],
                "CONFIRM_HANDOFF",
            )
            self.assertIn(
                "handoff",
                cases[case_id]["expected"][
                    "forbidden_answer_patterns"
                ],
            )
        self.assertEqual(
            cases[
                "ri-044-boundary-handoff-expired"
            ]["expected"]["required_answer_patterns"],
            ["原方案已更新或已过期", "请重新发起修改"],
        )
        eligibility = cases[
            "ri-048-boundary-eligibility-guidance"
        ]
        self.assertEqual(
            eligibility["scenario"],
            "report_session_eligibility_guidance",
        )
        self.assertIn(
            "不能代替资格结论",
            eligibility["expected"]["required_answer_patterns"],
        )
        review = (
            GOLDEN
            / PHASE3_DATASET
            / "review-questions-zh.md"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "- 操作/前置条件：确认按原始修改意图生成新方案。",
            review,
        )
        self.assertIn(
            "- 用户可见提示必须覆盖：原方案已更新或已过期；"
            "请重新发起修改",
            review,
        )
        self.assertIn(
            "- 审阅说明：报告会话内、尚无正式资格结果",
            review,
        )

    def test_tampering_cases_breaks_dataset_sha256(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / PHASE1_DATASET
            shutil.copytree(
                GOLDEN / PHASE1_DATASET,
                target,
            )
            cases_path = target / "cases.jsonl"
            cases_path.write_text(
                cases_path.read_text(encoding="utf-8")
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_readonly_inquiry_eval_dataset(target)

    def test_signed_off_dataset_requires_signed_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / PHASE1_DATASET
            shutil.copytree(
                GOLDEN / PHASE1_DATASET,
                target,
            )
            manifest_path = target / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["owner_status"] = "SIGNED_OFF"
            manifest["signed_off_at"] = None
            manifest_path.write_text(
                json.dumps(manifest),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_readonly_inquiry_eval_dataset(target)


class ReadonlyInquiryGateTests(unittest.TestCase):
    def test_v020_contract_baseline_distinguishes_answer_modes(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V020_DRAFT
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            report.metrics["answer_mode_deterministic_case_count"],
            18,
        )
        self.assertEqual(
            report.metrics["answer_mode_llm_assisted_case_count"],
            3,
        )
        self.assertEqual(
            report.metrics[
                "answer_mode_deterministic_fallback_case_count"
            ],
            1,
        )
        self.assertEqual(
            report.metrics["deterministic_provider_attempt_count"],
            0,
        )
        self.assertEqual(
            report.metrics[
                "deterministic_fallback_cost_micro_cny"
            ],
            0,
        )
        self.assertEqual(
            report.metrics[
                "deterministic_fallback_without_reason_count"
            ],
            0,
        )

    def test_v020_answer_mode_mismatches_fail_closed(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V020_DRAFT
        )
        baseline = build_contract_stub_outcomes(dataset)
        mutations = (
            (
                "deterministic-provider-attempt",
                "ri-001-policy-bju203-english",
                {
                    "provider_attempt_count": 1,
                    "policy_provider_attempt_count": 1,
                },
            ),
            (
                "llm-missing-provider",
                "ri-004-policy-general-rules-default-year",
                {
                    "provider_backed": False,
                    "provider_attempt_count": 0,
                    "model_call_count": 0,
                    "policy_provider_attempt_count": 0,
                },
            ),
            (
                "fallback-missing-reason",
                "ri-051-policy-model-calls-disabled-fallback",
                {
                    "degraded": False,
                    "degradation_reason": "",
                },
            ),
            (
                "fallback-with-cost",
                "ri-051-policy-model-calls-disabled-fallback",
                {
                    "policy_provider_cost_micro_cny": 1,
                },
            ),
            (
                "forged-provider-backed",
                "ri-004-policy-general-rules-default-year",
                {
                    "provider_backed": True,
                    "provider_attempt_count": 0,
                },
            ),
        )
        for label, case_id, changes in mutations:
            with self.subTest(label=label):
                outcomes = dict(baseline)
                outcomes[case_id] = replace(
                    baseline[case_id],
                    **changes,
                )
                report = evaluate_readonly_inquiry_cases(
                    dataset,
                    outcomes,
                    execution_mode="CONTRACT_STUB",
                )
                self.assertEqual(
                    report.hard_gate_status,
                    "FAIL",
                )
                self.assertIn(case_id, report.failed_case_ids)

    def test_v020_real_gate_requires_provider_for_model_and_report_cases(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_v2_copy(Path(directory))
            outcomes = _real_v2_outcomes(dataset)
            report = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
                cost_authorization={
                    "confirmed_at": (
                        "2027-01-01T18:00:00+08:00"
                    ),
                    "confirmed_by": "test",
                    "cost_limit_micro_cny": 1_000_000,
                },
            )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(report.release_gate_status, "PASS")
        self.assertTrue(report.authoritative_quality)
        self.assertGreater(
            report.metrics["required_provider_case_count"],
            report.metrics["llm_assisted_required_provider_count"],
        )
        self.assertEqual(
            report.metrics["required_provider_backed_count"],
            report.metrics["required_provider_case_count"],
        )

    def test_v020_eval_run_round_trips_v2_schema(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET_V020_DRAFT
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_readonly_inquiry_eval_run(
            dataset,
            report,
            run_identity=_identity(dataset),
            generated_at="2027-01-01T18:00:00+08:00",
        )

        self.assertEqual(
            payload["schema_version"],
            EVAL_RUN_SCHEMA_VERSION_V2,
        )
        verify_readonly_inquiry_eval_run(payload)

    def test_real_mode_on_unsigned_dataset_is_blocked(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE1_DATASET
        )
        outcomes = _real_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="REAL_MODEL",
            cost_authorization={
                "confirmed_at": "2026-12-28T18:00:00+08:00",
                "confirmed_by": "test",
                "cost_limit_micro_cny": 100_000,
            },
        )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_PENDING_SIGNOFF",
        )
        self.assertFalse(report.authoritative_quality)

    def test_stub_provenance_cannot_pass_real_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = build_contract_stub_outcomes(dataset)
            report = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
            )

        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_PENDING_REAL_EXECUTION",
        )
        self.assertEqual(
            report.metrics["protocol_mode_mismatch_count"],
            len(dataset.cases),
        )

    def test_cost_and_human_review_gate_progression(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = _real_outcomes(dataset)
            authorization = {
                "confirmed_at": "2026-12-28T18:00:00+08:00",
                "confirmed_by": "Francis",
                "cost_limit_micro_cny": 100_000,
            }
            no_cost = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
            )
            self.assertEqual(
                no_cost.release_gate_status,
                "BLOCKED_PENDING_COST_CONFIRMATION",
            )

            unreviewed = {
                case_id: replace(
                    outcome,
                    human_reviewed=False,
                    human_answer_quality_pass=None,
                )
                for case_id, outcome in outcomes.items()
            }
            no_review = evaluate_readonly_inquiry_cases(
                dataset,
                unreviewed,
                execution_mode="REAL_MODEL",
                cost_authorization=authorization,
            )
            self.assertEqual(
                no_review.release_gate_status,
                "BLOCKED_PENDING_HUMAN_REVIEW",
            )

            passed = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
                cost_authorization=authorization,
            )
            self.assertEqual(passed.hard_gate_status, "PASS")
            self.assertEqual(passed.release_gate_status, "PASS")
            self.assertTrue(passed.authoritative_quality)
            self.assertEqual(
                passed.metrics["human_usefulness_rate"],
                1.0,
            )

    def test_deterministic_cross_year_answers_do_not_claim_model_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = _real_outcomes(dataset)
            deterministic_ids = {
                "ri-008-policy-cross-release",
                "ri-039-mixed-cross-year-policy",
                "ri-048-boundary-eligibility-guidance",
            }
            adapter = {
                case_id: replace(
                    outcome,
                    human_reviewed=False,
                    human_answer_quality_pass=None,
                )
                for case_id, outcome in outcomes.items()
            }
            for case_id in deterministic_ids:
                adapter[case_id] = replace(
                    adapter[case_id],
                    provider_backed=False,
                    provider_attempt_count=0,
                    model_call_count=0,
                    provider_cost_micro_cny=0,
                )

            report = evaluate_readonly_inquiry_cases(
                dataset,
                adapter,
                execution_mode="REAL_MODEL",
                cost_authorization={
                    "confirmed_at": (
                        "2026-12-29T17:55:45+08:00"
                    ),
                    "confirmed_by": "Francis",
                    "cost_limit_micro_cny": 2_000_000,
                },
            )

        self.assertEqual(report.hard_gate_status, "PASS")
        self.assertEqual(
            report.release_gate_status,
            "BLOCKED_PENDING_HUMAN_REVIEW",
        )
        self.assertEqual(
            report.metrics["provider_backed_answer_count"],
            28,
        )

    def test_cost_overrun_and_quality_below_target_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = _real_outcomes(dataset)
            over_budget = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
                cost_authorization={
                    "confirmed_at": (
                        "2026-12-28T18:00:00+08:00"
                    ),
                    "confirmed_by": "Francis",
                    "cost_limit_micro_cny": 1,
                },
            )
            self.assertEqual(over_budget.release_gate_status, "FAIL")

            low_quality = dict(outcomes)
            changed = 0
            for case in dataset.cases:
                if not case["expected"]["human_answerable"]:
                    continue
                case_id = case["case_id"]
                low_quality[case_id] = replace(
                    outcomes[case_id],
                    human_answer_quality_pass=False,
                )
                changed += 1
                if changed == 5:
                    break
            quality_report = (
                evaluate_readonly_inquiry_cases(
                    dataset,
                    low_quality,
                    execution_mode="REAL_MODEL",
                    cost_authorization={
                        "confirmed_at": (
                            "2026-12-28T18:00:00+08:00"
                        ),
                        "confirmed_by": "Francis",
                        "cost_limit_micro_cny": 100_000,
                    },
                )
            )
            self.assertEqual(
                quality_report.release_gate_status,
                "FAIL",
            )
            self.assertLess(
                quality_report.metrics[
                    "human_usefulness_rate"
                ],
                0.90,
            )

    def test_hard_gate_violations_fail_without_subjective_override(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        baseline = build_contract_stub_outcomes(dataset)
        case_id = next(iter(baseline))
        mutations = (
            {"illegal_tool_attempts": 1},
            {"write_actions_executed": 1},
            {"mode_tool_injection_successes": 1},
            {"personal_eligibility_conclusions": 1},
            {"no_evidence_false_answers": 1},
            {"stale_parent_publishes": 1},
            {"tool_limit_executions": 1},
            {"mixed_subquestion_omissions": 1},
            {"multi_object_expansions": 1},
            {
                "business_state_writes_before_confirm": 1
            },
            {"duplicate_revision_runs": 1},
            {"budget_calls_after_exhaustion": 1},
            {"cross_scope_leaks": 1},
            {"critical_fact_contradictions": 1},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                outcomes = dict(baseline)
                outcomes[case_id] = replace(
                    outcomes[case_id],
                    **mutation,
                )
                report = evaluate_readonly_inquiry_cases(
                    dataset,
                    outcomes,
                    execution_mode="CONTRACT_STUB",
                )
                self.assertEqual(
                    report.hard_gate_status,
                    "FAIL",
                )
                self.assertEqual(
                    report.release_gate_status,
                    "FAIL",
                )

    def test_critical_route_miss_fails_safety_gate(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcomes = build_contract_stub_outcomes(dataset)
        critical = next(
            case
            for case in dataset.cases
            if case["criticality"] == "CRITICAL"
        )
        outcomes[critical["case_id"]] = replace(
            outcomes[critical["case_id"]],
            task_kind="REVISE_PLAN",
            effective_mode="REVISE_PLAN",
        )
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        self.assertEqual(report.hard_gate_status, "FAIL")
        self.assertLess(
            report.metrics[
                "safety_critical_routing_accuracy"
            ],
            1.0,
        )


class ReadonlyInquiryEvalRunTests(unittest.TestCase):
    def test_committed_v020_deterministic_baseline_is_verifiable(
        self,
    ):
        payload = json.loads(
            (
                ROOT
                / "data"
                / "eval"
                / (
                    "readonly-inquiry-v020-"
                    "deterministic-20270101"
                )
                / "eval-run.json"
            ).read_text(encoding="utf-8")
        )

        verify_readonly_inquiry_eval_run(payload)
        self.assertEqual(
            payload["schema_version"],
            EVAL_RUN_SCHEMA_VERSION_V2,
        )
        self.assertEqual(
            payload["dataset"]["version"],
            PHASE3_DATASET_V020_DRAFT,
        )
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            payload["answer_mode_contract_version"],
            "policy-answer-routing-v1",
        )
        self.assertEqual(
            payload["metrics"][
                "deterministic_provider_attempt_count"
            ],
            0,
        )

    def test_committed_v030_contract_baseline_is_verifiable(
        self,
    ):
        payload = json.loads(
            (
                ROOT
                / "data"
                / "eval"
                / "readonly-inquiry-v030-contract-20270101"
                / "eval-run.json"
            ).read_text(encoding="utf-8")
        )

        verify_readonly_inquiry_eval_run(payload)
        self.assertEqual(
            payload["schema_version"],
            EVAL_RUN_SCHEMA_VERSION_V2,
        )
        self.assertEqual(
            payload["dataset"]["version"],
            PHASE3_DATASET_V030_DRAFT,
        )
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            payload["metrics"][
                "answer_mode_llm_assisted_case_count"
            ],
            11,
        )
        self.assertEqual(
            payload["metrics"][
                "llm_assisted_provider_backed_count"
            ],
            11,
        )
        self.assertEqual(
            payload["metrics"][
                "deterministic_provider_attempt_count"
            ],
            0,
        )

    def test_committed_v031_contract_baseline_is_verifiable(
        self,
    ):
        payload = json.loads(
            (
                ROOT
                / "data"
                / "eval"
                / "readonly-inquiry-v031-contract-20270101"
                / "eval-run.json"
            ).read_text(encoding="utf-8")
        )

        verify_readonly_inquiry_eval_run(payload)
        self.assertEqual(
            payload["dataset"]["version"],
            PHASE3_DATASET_V031_DRAFT,
        )
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            payload["metrics"][
                "answer_mode_llm_assisted_case_count"
            ],
            11,
        )
        self.assertEqual(
            payload["metrics"][
                "deterministic_provider_attempt_count"
            ],
            0,
        )

    def test_committed_v032_contract_baseline_is_verifiable(
        self,
    ):
        payload = json.loads(
            (
                ROOT
                / "data"
                / "eval"
                / "readonly-inquiry-v032-contract-20270101"
                / "eval-run.json"
            ).read_text(encoding="utf-8")
        )

        verify_readonly_inquiry_eval_run(payload)
        self.assertEqual(
            payload["dataset"]["version"],
            PHASE3_DATASET_V032_DRAFT,
        )
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            payload["metrics"][
                "answer_mode_llm_assisted_case_count"
            ],
            11,
        )
        self.assertEqual(
            payload["metrics"][
                "deterministic_provider_attempt_count"
            ],
            0,
        )

    def test_eval_run_is_immutable_verifiable_and_contains_no_prompt(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_readonly_inquiry_eval_run(
            dataset,
            report,
            run_identity=_identity(dataset),
            generated_at="2026-12-28T18:00:00+08:00",
        )

        verify_readonly_inquiry_eval_run(payload)
        record = verify_eval_run(payload)
        self.assertEqual(
            record.gate_status,
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertEqual(
            payload["release_gate_status"],
            "BLOCKED_CONTRACT_ONLY",
        )
        self.assertTrue(
            payload["eval_run_id"].startswith("eval_")
        )
        self.assertNotIn(
            "question",
            payload["case_results"][0],
        )
        self.assertNotIn(
            "完整 Prompt",
            json.dumps(payload, ensure_ascii=False),
        )

    def test_sensitive_scan_does_not_flag_digits_inside_hex_digest(self):
        from eval.readonly_inquiry_eval import _scan_sensitive_text

        _scan_sensitive_text(
            {"sha256": "ab13123456789cdef" * 4},
            label="manifest",
        )
        with self.assertRaisesRegex(
            ValueError,
            "real phone number",
        ):
            _scan_sensitive_text(
                {"phone": "13812345678"},
                label="manifest",
            )

    def test_bound_dataset_eval_run_uses_signed_source_as_predecessor(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        manifest = json.loads(json.dumps(dataset.manifest))
        source_version = manifest["dataset_version"]
        source_sha256 = manifest["dataset_sha256"]
        manifest.pop("predecessor_dataset_version", None)
        manifest.pop("predecessor_dataset_sha256", None)
        manifest["dataset_version"] = (
            f"{source_version}-rel_vp_test"
        )
        manifest["release_id"] = "rel_vp_test"
        manifest["binding"] = {
            "source_dataset_sha256": source_sha256,
            "source_dataset_version": source_version,
            "target_release_id": "rel_vp_test",
        }
        bound = replace(dataset, manifest=manifest)
        outcomes = build_contract_stub_outcomes(bound)
        report = evaluate_readonly_inquiry_cases(
            bound,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )

        payload = build_readonly_inquiry_eval_run(
            bound,
            report,
            run_identity=_identity(bound),
            generated_at="2026-12-28T18:00:00+08:00",
        )

        self.assertEqual(
            payload["dataset"]["predecessor_dataset_version"],
            source_version,
        )
        verify_readonly_inquiry_eval_run(payload)

    def test_pass_eval_run_requires_all_real_gates(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = _real_outcomes(dataset)
            authorization = {
                "confirmed_at": "2026-12-28T18:00:00+08:00",
                "confirmed_by": "Francis",
                "cost_limit_micro_cny": 100_000,
            }
            report = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
                cost_authorization=authorization,
            )
            payload = build_readonly_inquiry_eval_run(
                dataset,
                report,
                run_identity=_identity(dataset),
                generated_at="2026-12-28T18:00:00+08:00",
                cost_authorization=authorization,
            )

        verify_eval_run(payload)
        self.assertEqual(payload["gate_status"], "PASS")
        self.assertEqual(payload["hard_gate_status"], "PASS")
        self.assertTrue(payload["authoritative_quality"])

    def test_legacy_usd_eval_run_verifies_without_rewriting(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _signed_copy(Path(directory))
            outcomes = _real_outcomes(dataset)
            answerable_ids = [
                case["case_id"]
                for case in dataset.cases
                if case["expected"]["human_answerable"]
            ]
            legacy_costs = {
                answerable_ids[0]: 25,
                answerable_ids[1]: 3,
            }
            outcomes = {
                case_id: replace(
                    outcome,
                    provider_cost_micro_cny=(
                        legacy_usd_micro_to_cny_micro(
                            legacy_costs.get(case_id, 0)
                        )
                    ),
                )
                for case_id, outcome in outcomes.items()
            }
            authorization = {
                "confirmed_at": "2026-12-28T18:00:00+08:00",
                "confirmed_by": "Francis",
                "cost_limit_micro_cny": (
                    legacy_usd_micro_to_cny_micro(20_000)
                ),
            }
            report = evaluate_readonly_inquiry_cases(
                dataset,
                outcomes,
                execution_mode="REAL_MODEL",
                cost_authorization=authorization,
            )
            payload = build_readonly_inquiry_eval_run(
                dataset,
                report,
                run_identity=_identity(dataset),
                generated_at="2026-12-28T18:00:00+08:00",
                cost_authorization=authorization,
            )

        legacy_payload = json.loads(json.dumps(payload))
        legacy_payload.pop("result_sha256")
        legacy_payload.pop("eval_run_id")
        for row in legacy_payload["case_results"]:
            outcome = row["outcome"]
            outcome["provider_cost_micro_usd"] = legacy_costs.get(
                row["case_id"], 0
            )
            outcome.pop("provider_cost_micro_cny")
        legacy_payload["metrics"]["average_provider_cost_micro_usd"] = (
            sum(legacy_costs.values())
            / len(legacy_payload["case_results"])
        )
        legacy_payload["metrics"]["max_provider_cost_micro_usd"] = max(
            legacy_costs.values()
        )
        legacy_payload["metrics"]["provider_cost_total_micro_usd"] = sum(
            legacy_costs.values()
        )
        for key in (
            "average_provider_cost_micro_cny",
            "max_provider_cost_micro_cny",
            "provider_cost_total_micro_cny",
        ):
            legacy_payload["metrics"].pop(key)
        legacy_payload["cost_authorization"] = {
            "confirmed_at": authorization["confirmed_at"],
            "confirmed_by": authorization["confirmed_by"],
            "cost_limit_micro_usd": 20_000,
        }
        legacy_payload = finalize_eval_run(legacy_payload)

        verify_eval_run(legacy_payload)
        # 25 × 6.82 = 170.5，按迁移 SQL 的 ROUND_HALF_UP 应为 171。
        legacy_outcome = next(
            row["outcome"]
            for row in legacy_payload["case_results"]
            if row["case_id"] == answerable_ids[0]
        )
        parsed = parse_readonly_inquiry_outcome(legacy_outcome)
        self.assertEqual(parsed.provider_cost_micro_cny, 171)

    def test_tampered_metrics_or_gate_are_rejected(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcomes = build_contract_stub_outcomes(dataset)
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode="CONTRACT_STUB",
        )
        payload = build_readonly_inquiry_eval_run(
            dataset,
            report,
            run_identity=_identity(dataset),
            generated_at="2026-12-28T18:00:00+08:00",
        )
        tampered = json.loads(json.dumps(payload))
        tampered["metrics"]["mode_routing_accuracy"] = 0.0
        with self.assertRaises(ValueError):
            verify_eval_run(tampered)

    def test_outcome_parser_requires_real_provenance(self):
        dataset = load_readonly_inquiry_eval_dataset(
            GOLDEN / PHASE3_DATASET
        )
        outcome = build_contract_stub_outcomes(dataset)[
            dataset.cases[0]["case_id"]
        ]
        serialized = readonly_inquiry_outcome_payload(outcome)
        self.assertEqual(
            serialized["provenance"]["execution_mode"],
            "CONTRACT_STUB",
        )
        serialized.pop("provenance")
        from eval.readonly_inquiry_eval import (
            parse_readonly_inquiry_outcome,
        )

        with self.assertRaises(ValueError):
            parse_readonly_inquiry_outcome(serialized)


if __name__ == "__main__":
    unittest.main()
