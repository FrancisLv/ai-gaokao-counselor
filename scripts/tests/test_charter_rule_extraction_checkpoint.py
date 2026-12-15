from __future__ import annotations

import threading
import unittest
from dataclasses import replace

from charter_rule_checkpoint import (
    RuleExtractionCheckpoint,
    RuleExtractionCheckpointConflict,
    RuleExtractionCheckpointIdentityMismatch,
    RuleExtractionCheckpointPlan,
    RuleExtractionCheckpointPlanMismatch,
)
from charter_rule_extraction import (
    CharterRuleExtractionExecutionContext,
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
)
from province_adapter import load_province_adapter


def irrelevant_response(request):
    return {
        "units": [
            {
                "unit_id": unit.unit_id,
                "disposition": "NOT_RELEVANT",
                "rules": [],
                "review_note": "与报考资格无关。",
            }
            for unit in request.units
        ]
    }


class ScriptedUnitModel:
    def __init__(self, respond):
        self.respond = respond
        self.requests = []

    def extract_units(self, request):
        self.requests.append(request)
        return self.respond(request)


class InMemoryCheckpointStore:
    def __init__(self):
        self.plans: dict[tuple[str, str], RuleExtractionCheckpointPlan] = {}
        self.checkpoints: dict[
            tuple[str, int], RuleExtractionCheckpoint
        ] = {}

    def record_plan(self, plan: RuleExtractionCheckpointPlan) -> None:
        key = (plan.batch_id, plan.source_revision_id)
        existing = self.plans.get(key)
        if existing is not None:
            if existing.identity_sha256 != plan.identity_sha256:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "checkpoint identity does not match"
                )
            if (
                existing.context_sha256 != plan.context_sha256
                or existing.total_batches != plan.total_batches
                or existing.total_units != plan.total_units
            ):
                raise RuleExtractionCheckpointPlanMismatch(
                    "checkpoint plan does not match"
                )
            return
        self.plans[key] = plan

    def load_batch(
        self,
        batch_id: str,
    ) -> tuple[RuleExtractionCheckpoint, ...]:
        return tuple(
            sorted(
                (
                    checkpoint
                    for checkpoint in self.checkpoints.values()
                    if checkpoint.batch_id == batch_id
                ),
                key=lambda item: item.initial_batch_index,
            )
        )

    def save(self, checkpoint: RuleExtractionCheckpoint) -> None:
        key = (checkpoint.batch_id, checkpoint.initial_batch_index)
        existing = self.checkpoints.get(key)
        if existing is not None:
            if existing.content_sha256 != checkpoint.content_sha256:
                raise RuleExtractionCheckpointConflict(
                    "checkpoint is immutable"
                )
            return
        self.checkpoints[key] = checkpoint


def extraction_request(
    text: str,
    model,
    *,
    execution: CharterRuleExtractionExecutionContext | None = None,
    plan_rows=(),
    prompt_version: str = "v5",
) -> CharterRuleExtractionRequest:
    return CharterRuleExtractionRequest(
        charter=ParsedCharter(
            source_revision_id="revision-checkpoint-test",
            title="检查点测试大学2025年招生章程",
            school_name="检查点测试大学",
            school_id="checkpoint-test",
            university_id=1001,
            application_year=2025,
            provinces=("湖南",),
            categories=("物理类", "历史类"),
            batches=("本科批",),
            text=text,
        ),
        plan=EnrollmentPlanSnapshot(
            rows=tuple(plan_rows),
            province_adapter=(
                load_province_adapter("湖南", 2025)
                if plan_rows
                else None
            ),
        ),
        policy=CharterRuleExtractionPolicy(
            version="source-unit-v3",
            extraction_skill="只抽取资格规则。",
            max_units_per_request=1,
            prompt_version=prompt_version,
        ),
        rule_model=model,
        execution=execution,
    )


class CharterRuleExtractionCheckpointTests(unittest.TestCase):
    def test_graceful_stop_resumes_from_checkpoint_with_serial_parity(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话：12345678。\n"
            "第三条 办学层次\n学校为普通本科高校。\n"
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        def stop_after_first_response(request):
            stop_event.set()
            return irrelevant_response(request)

        first_model = ScriptedUnitModel(stop_after_first_response)
        request = extraction_request(text, first_model)
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-checkpoint-1",
            model_id="deepseek-v4-pro",
            rollout_policy_version="policy-v1",
            checkpoint_store=store,
            initial_batch_index_offset=7,
            stop_event=stop_event,
        )

        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        first = extractor.extract(
            replace(request, rule_model=first_model, execution=execution)
        )

        self.assertTrue(first.interrupted)
        self.assertFalse(first.succeeded)
        self.assertEqual(first.candidates, ())
        self.assertEqual(first.original_batch_count, 3)
        self.assertEqual(len(first_model.requests), 1)
        self.assertEqual(len(store.plans), 1)
        self.assertEqual(len(store.checkpoints), 1)
        checkpoint = store.checkpoints[("batch-checkpoint-1", 7)]
        self.assertEqual(checkpoint.attempt_count, 1)
        self.assertEqual(
            checkpoint.unit_ids,
            (first.source_units.units[0].unit_id,),
        )

        second_model = ScriptedUnitModel(irrelevant_response)
        resumed_execution = replace(
            execution,
            checkpoint_store=store,
            stop_event=threading.Event(),
        )
        resumed = extractor.extract(
            replace(
                request,
                rule_model=second_model,
                execution=resumed_execution,
            )
        )

        self.assertTrue(resumed.succeeded)
        self.assertFalse(resumed.interrupted)
        self.assertEqual(len(second_model.requests), 2)
        self.assertEqual(
            sorted(index for _batch_id, index in store.checkpoints),
            [7, 8, 9],
        )

        baseline_model = ScriptedUnitModel(irrelevant_response)
        baseline = extractor.extract(
            replace(request, rule_model=baseline_model, execution=None)
        )
        self.assertEqual(len(baseline_model.requests), 3)
        self.assertEqual(resumed.unit_outcomes, baseline.unit_outcomes)
        self.assertEqual(resumed.candidates, baseline.candidates)
        self.assertEqual(resumed.rule_templates, baseline.rule_templates)
        self.assertEqual(resumed.semantic_rules, baseline.semantic_rules)

    def test_resume_rejects_changed_policy_identity(self) -> None:
        text = (
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话：12345678。\n"
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        def stop_after_first_response(request):
            stop_event.set()
            return irrelevant_response(request)

        first_model = ScriptedUnitModel(stop_after_first_response)
        request = extraction_request(text, first_model)
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-checkpoint-mismatch",
            model_id="deepseek-v4-pro",
            rollout_policy_version="policy-v1",
            checkpoint_store=store,
            stop_event=stop_event,
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        first = extractor.extract(
            replace(request, execution=execution)
        )
        self.assertTrue(first.interrupted)

        changed_model = ScriptedUnitModel(irrelevant_response)
        changed_request = replace(
            request,
            rule_model=changed_model,
            policy=replace(
                request.policy,
                prompt_version="v9",
            ),
            execution=replace(
                execution,
                stop_event=threading.Event(),
            ),
        )
        result = extractor.extract(changed_request)

        self.assertFalse(result.succeeded)
        self.assertIsNotNone(result.failure)
        self.assertEqual(
            result.failure.code,
            "RULE_EXTRACTION_CHECKPOINT_IDENTITY_MISMATCH",
        )
        self.assertEqual(changed_model.requests, [])

    def test_checkpoint_plan_counts_deterministic_out_of_scope_units(
        self,
    ) -> None:
        text = (
            "第二十条 报考学校艺术类专业的考生，其专业统考成绩和"
            "高考文化成绩须达到考生所在省份最低录取控制分数线。\n"
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话：12345678。\n"
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        def stop_after_first_response(request):
            stop_event.set()
            return irrelevant_response(request)

        request = extraction_request(
            text,
            ScriptedUnitModel(stop_after_first_response),
        )
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-scoped-units",
            model_id="deepseek-v4-pro",
            checkpoint_store=store,
            stop_event=stop_event,
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        first = extractor.extract(
            replace(request, execution=execution)
        )
        self.assertTrue(first.interrupted)
        self.assertEqual(first.original_batch_count, 2)
        plan = store.plans[
            ("batch-scoped-units", "revision-checkpoint-test")
        ]
        self.assertEqual(plan.total_batches, 2)
        self.assertEqual(plan.total_units, 3)

        resumed_model = ScriptedUnitModel(irrelevant_response)
        resumed = extractor.extract(
            replace(
                request,
                rule_model=resumed_model,
                execution=replace(
                    execution,
                    stop_event=threading.Event(),
                ),
            )
        )
        self.assertTrue(resumed.succeeded)
        self.assertEqual(len(resumed_model.requests), 1)
        checkpoint_units = [
            unit_id
            for checkpoint in store.load_batch("batch-scoped-units")
            for unit_id in checkpoint.unit_ids
        ]
        self.assertEqual(len(checkpoint_units), 3)
        self.assertEqual(len(set(checkpoint_units)), 3)
        self.assertEqual(
            sum(
                outcome.disposition == "OUT_OF_V1_SCOPE"
                for outcome in resumed.unit_outcomes
            ),
            1,
        )

        baseline_model = ScriptedUnitModel(irrelevant_response)
        baseline = extractor.extract(
            replace(
                request,
                rule_model=baseline_model,
                execution=None,
            )
        )
        self.assertEqual(len(baseline_model.requests), 2)
        self.assertEqual(resumed.unit_outcomes, baseline.unit_outcomes)
        self.assertEqual(resumed.candidates, baseline.candidates)

    def test_checkpoint_persists_content_level_unsupported_outcome(
        self,
    ) -> None:
        text = (
            "第一条 特殊条件\n考生须满足未支持的特殊条件。\n"
            "第二条 学校地址\n学校地址为长沙市。\n"
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        def unsupported_then_stop(request):
            stop_event.set()
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "UNSUPPORTED",
                        "rules": [],
                        "review_note": "当前画像字段无法执行。",
                    }
                    for unit in request.units
                ]
            }

        request = extraction_request(
            text,
            ScriptedUnitModel(unsupported_then_stop),
        )
        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            replace(
                request,
                execution=CharterRuleExtractionExecutionContext(
                    batch_id="batch-content-unsupported",
                    model_id="deepseek-v4-pro",
                    checkpoint_store=store,
                    stop_event=stop_event,
                ),
            )
        )

        self.assertTrue(result.interrupted)
        checkpoint = store.checkpoints[
            ("batch-content-unsupported", 0)
        ]
        self.assertEqual(
            checkpoint.outcomes[0]["disposition"],
            "UNSUPPORTED",
        )
        self.assertEqual(
            checkpoint.outcomes[0]["failure_code"],
            "RULE_MODEL_UNSUPPORTED",
        )

    def test_checkpoints_are_not_reused_across_extraction_batches(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话：12345678。\n"
        )
        store = InMemoryCheckpointStore()
        first_model = ScriptedUnitModel(irrelevant_response)
        request = extraction_request(text, first_model)
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        first = extractor.extract(
            replace(
                request,
                execution=CharterRuleExtractionExecutionContext(
                    batch_id="batch-isolation-a",
                    model_id="deepseek-v4-pro",
                    checkpoint_store=store,
                ),
            )
        )
        self.assertTrue(first.succeeded)

        second_model = ScriptedUnitModel(irrelevant_response)
        second = extractor.extract(
            replace(
                request,
                rule_model=second_model,
                execution=CharterRuleExtractionExecutionContext(
                    batch_id="batch-isolation-b",
                    model_id="deepseek-v4-pro",
                    checkpoint_store=store,
                ),
            )
        )

        self.assertTrue(second.succeeded)
        self.assertEqual(len(first_model.requests), 2)
        self.assertEqual(len(second_model.requests), 2)
        self.assertEqual(
            sorted(
                batch_id
                for batch_id, _index in store.checkpoints
            ),
            [
                "batch-isolation-a",
                "batch-isolation-a",
                "batch-isolation-b",
                "batch-isolation-b",
            ],
        )

    def test_checkpoint_resume_preserves_deterministic_rule_merges(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "轻度色觉异常（色弱）不能录取农学专业。\n"
            "第一条 学校地址\n学校地址为长沙市。\n"
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        def stop_after_first_response(request):
            stop_event.set()
            return irrelevant_response(request)

        request = extraction_request(
            text,
            ScriptedUnitModel(stop_after_first_response),
            plan_rows=(
                {
                    "province": "湖南",
                    "year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（01）",
                    "major_code": "16",
                    "major_name": "农学",
                    "major_note": "",
                },
            ),
        )
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-physical-parity",
            model_id="deepseek-v4-pro",
            checkpoint_store=store,
            stop_event=stop_event,
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        first = extractor.extract(
            replace(request, execution=execution)
        )
        self.assertTrue(first.interrupted)

        resumed_model = ScriptedUnitModel(irrelevant_response)
        resumed = extractor.extract(
            replace(
                request,
                rule_model=resumed_model,
                execution=replace(
                    execution,
                    stop_event=threading.Event(),
                ),
            )
        )
        baseline = extractor.extract(
            replace(
                request,
                rule_model=ScriptedUnitModel(irrelevant_response),
                execution=None,
            )
        )

        self.assertTrue(resumed.succeeded)
        self.assertEqual(resumed.unit_outcomes, baseline.unit_outcomes)
        self.assertEqual(resumed.candidates, baseline.candidates)
        self.assertEqual(resumed.rule_templates, baseline.rule_templates)
        self.assertTrue(
            any(
                candidate.get("source_priority") == 0
                for candidate in resumed.candidates
            )
        )


if __name__ == "__main__":
    unittest.main()
