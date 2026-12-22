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
    RuleModelSchemaRejected,
    RuleModelTimeout,
    RuleModelUnavailable,
    resolve_extraction_version,
)
from charter_rule_prefilter import (
    PREFILTER_MODE_ENABLED,
    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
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


class ScriptedPrefilterModel:
    def __init__(self, respond):
        self.respond = respond
        self.requests = []

    def prefilter_units(self, request):
        self.requests.append(request)
        return self.respond(request)


class ConcurrencyObservingModel:
    def __init__(self, respond, *, sync_first: int = 0):
        self.respond = respond
        self.requests = []
        self._lock = threading.Lock()
        self._call_count = 0
        self._active = 0
        self.max_active = 0
        self._barrier = (
            threading.Barrier(sync_first) if sync_first > 1 else None
        )

    def extract_units(self, request):
        with self._lock:
            call_index = self._call_count
            self._call_count += 1
            self._active += 1
            self.max_active = max(self.max_active, self._active)
            self.requests.append(request)
        try:
            if (
                self._barrier is not None
                and call_index < self._barrier.parties
            ):
                try:
                    self._barrier.wait(timeout=2.0)
                except threading.BrokenBarrierError:
                    pass
            return self.respond(request)
        finally:
            with self._lock:
                self._active -= 1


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


class RecordingProgressReporter:
    def __init__(self):
        self.recoveries = []
        self._lock = threading.Lock()
        self.active_calls = 0
        self.max_active_calls = 0
        self.started_calls = 0
        self.finished_calls = 0

    def record_call_started(
        self,
        *,
        batch_id: str,
    ) -> None:
        del batch_id
        with self._lock:
            self.active_calls += 1
            self.started_calls += 1
            self.max_active_calls = max(
                self.max_active_calls,
                self.active_calls,
            )

    def record_call_finished(self, *, batch_id: str) -> None:
        del batch_id
        with self._lock:
            self.active_calls -= 1
            self.finished_calls += 1

    def record_recovery(
        self,
        *,
        batch_id: str,
        failure_code: str,
        failure_message: str,
    ) -> None:
        self.recoveries.append(
            {
                "batch_id": batch_id,
                "failure_code": failure_code,
                "failure_message": failure_message,
            }
        )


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
    def test_enabled_prefilter_observations_resume_from_checkpoint(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址位于长沙市。\n"
            "第二条 体检要求\n色盲不予录取。\n"
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-prefilter-checkpoint",
            model_id="deepseek-v4-pro",
            rollout_policy_version="policy-prefilter",
            checkpoint_store=store,
        )
        prefilter = ScriptedPrefilterModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": "NO_ELIGIBILITY_CONTENT",
                    }
                    for unit in request.units
                ]
            }
        )
        main = ScriptedUnitModel(irrelevant_response)
        request = extraction_request(
            text,
            main,
            execution=execution,
        )
        request = replace(
            request,
            prefilter_model=prefilter,
            policy=replace(
                request.policy,
                max_units_per_request=2,
                prefilter_mode=PREFILTER_MODE_ENABLED,
                prefilter_attestation_id="chre_prefilter_test",
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor

        first = extractor.extract(request)

        self.assertTrue(first.succeeded)
        self.assertEqual(len(prefilter.requests), 1)
        first_outcomes = {
            outcome.unit_id: outcome
            for outcome in first.unit_outcomes
        }
        skipped = [
            outcome.unit_id
            for outcome in first.unit_outcomes
            if outcome.disposition_source
            == PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
        ]
        self.assertEqual(len(skipped), 1)
        self.assertEqual(
            first_outcomes[skipped[0]].disposition,
            "NOT_RELEVANT",
        )
        self.assertTrue(
            store.load_batch("batch-prefilter-checkpoint")[0]
            .prefilter_observations
        )

        class FailingPrefilter:
            def __init__(self):
                self.requests = []

            def prefilter_units(self, request):
                self.requests.append(request)
                raise RuntimeError("must not be called on resume")

        resumed_prefilter = FailingPrefilter()
        resumed_main = ScriptedUnitModel(irrelevant_response)
        resumed_request = replace(
            request,
            rule_model=resumed_main,
            prefilter_model=resumed_prefilter,
        )

        resumed = extractor.extract(resumed_request)

        self.assertTrue(resumed.succeeded)
        self.assertEqual(resumed_prefilter.requests, [])
        self.assertEqual(resumed_main.requests, [])
        self.assertEqual(
            {
                outcome.unit_id: (
                    outcome.disposition,
                    outcome.disposition_source,
                )
                for outcome in resumed.unit_outcomes
            },
            {
                outcome.unit_id: (
                    outcome.disposition,
                    outcome.disposition_source,
                )
                for outcome in first.unit_outcomes
            },
        )

    def test_prefilter_repack_uses_independent_batch_and_original_context(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址位于长沙市。\n"
            "第二条 学校地址\n学校地址位于广州市。\n"
            "第三条 体检要求\n色盲不予录取。\n"
            "第四条 奖助政策\n学校设有奖学金。\n"
            "第五条 体检要求\n色弱不予录取。\n"
            "第六条 学校地址\n学校地址位于北京市。\n"
            "第七条 体检要求\n颜色识别异常不予录取。\n"
            "第八条 联系方式\n联系电话为12345678。\n"
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-prefilter-repack",
            model_id="deepseek-v4-pro",
            rollout_policy_version="policy-prefilter-repack",
            checkpoint_store=store,
        )
        prefilter = ScriptedPrefilterModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": "NO_ELIGIBILITY_CONTENT",
                    }
                    for unit in request.units
                ]
            }
        )
        main = ScriptedUnitModel(irrelevant_response)
        request = extraction_request(
            text,
            main,
            execution=execution,
        )
        request = replace(
            request,
            prefilter_model=prefilter,
            policy=replace(
                request.policy,
                max_units_per_request=2,
                prefilter_mode=PREFILTER_MODE_ENABLED,
                prefilter_attestation_id="chre_prefilter_repack",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor

        result = extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 1)
        safe_skipped = {
            outcome.unit_id
            for outcome in result.unit_outcomes
            if outcome.disposition_source
            == PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
        }
        self.assertGreaterEqual(len(safe_skipped), 4)
        self.assertEqual(
            len(prefilter.requests[0].units),
            len(safe_skipped),
        )
        main_unit_count = sum(
            len(model_request.units)
            for model_request in main.requests
        )
        self.assertGreaterEqual(main_unit_count, 3)
        self.assertEqual(
            len(main.requests),
            (main_unit_count + 1) // 2,
        )
        self.assertGreaterEqual(len(main.requests), 2)

        second_batch_first = main.requests[1].units[0]
        source_units = result.source_units.units
        source_index = next(
            index
            for index, unit in enumerate(source_units)
            if unit.unit_id == second_batch_first.unit_id
        )
        self.assertGreater(source_index, 0)
        preceding_unit = source_units[source_index - 1]
        self.assertIn(
            preceding_unit.text[:20],
            second_batch_first.context_text,
        )
        self.assertIn(preceding_unit.unit_id, safe_skipped)

        class FailingPrefilter:
            def __init__(self):
                self.requests = []

            def prefilter_units(self, request):
                self.requests.append(request)
                raise RuntimeError("must not be called on resume")

        resumed_prefilter = FailingPrefilter()
        resumed_main = ScriptedUnitModel(irrelevant_response)
        resumed = extractor.extract(
            replace(
                request,
                rule_model=resumed_main,
                prefilter_model=resumed_prefilter,
            )
        )
        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(resumed_prefilter.requests, [])
        self.assertEqual(resumed_main.requests, [])
        self.assertEqual(
            resumed.original_batch_count,
            result.original_batch_count,
        )

    def test_prefilter_retries_transient_failure_once(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址位于长沙市。\n"
            "第二条 体检要求\n色盲不予录取。\n"
        )

        class FlakyPrefilter:
            def __init__(self):
                self.requests = []

            def prefilter_units(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    raise RuleModelUnavailable(
                        "provider unavailable"
                    )
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "route": "SAFE_SKIP",
                            "confidence": 0.99,
                            "reason_code": (
                                "NO_ELIGIBILITY_CONTENT"
                            ),
                        }
                        for unit in request.units
                    ]
                }

        prefilter = FlakyPrefilter()
        request = extraction_request(
            text,
            ScriptedUnitModel(irrelevant_response),
        )
        request = replace(
            request,
            prefilter_model=prefilter,
            policy=replace(
                request.policy,
                prefilter_mode=PREFILTER_MODE_ENABLED,
                prefilter_attestation_id="chre_prefilter_retry",
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=True,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 2)
        self.assertEqual(
            [
                request.attempt_index
                for request in prefilter.requests
            ],
            [1, 2],
        )
        self.assertTrue(
            any(
                outcome.disposition_source
                == PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
                for outcome in result.unit_outcomes
            )
        )

    def test_bounded_concurrency_preserves_order_context_and_results(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话为12345678。\n"
            "第三条 办学层次\n学校为普通本科高校。\n"
            "第四条 学费标准\n学费以主管部门核定为准。\n"
        )

        serial_model = ConcurrencyObservingModel(irrelevant_response)
        serial_request = extraction_request(text, serial_model)
        serial_request = replace(
            serial_request,
            policy=replace(
                serial_request.policy,
                max_units_per_request=1,
                batch_concurrency=1,
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        serial = extractor.extract(serial_request)

        concurrent_model = ConcurrencyObservingModel(
            irrelevant_response,
            sync_first=2,
        )
        concurrent_request = replace(
            serial_request,
            rule_model=concurrent_model,
            policy=replace(
                serial_request.policy,
                batch_concurrency=2,
            ),
        )
        concurrent = extractor.extract(concurrent_request)

        self.assertTrue(serial.succeeded, serial.failure)
        self.assertTrue(concurrent.succeeded, concurrent.failure)
        self.assertEqual(concurrent_model.max_active, 2)
        self.assertEqual(
            concurrent.unit_outcomes,
            serial.unit_outcomes,
        )
        self.assertEqual(concurrent.candidates, serial.candidates)
        self.assertEqual(
            concurrent.rule_templates,
            serial.rule_templates,
        )
        self.assertEqual(
            concurrent.semantic_rules,
            serial.semantic_rules,
        )
        second_request = next(
            request
            for request in concurrent_model.requests
            if "第二条" in request.units[0].text
        )
        self.assertIn("第一条", second_request.units[0].context_text)

    def test_schema_split_reenters_shared_concurrent_queue(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n学校地址为长沙市。\n"
            "第二条 招生电话\n联系电话为12345678。\n"
        )

        class SplittingModel:
            def __init__(self):
                self.requests = []
                self._lock = threading.Lock()
                self._active = 0
                self.max_active = 0
                self._barrier = threading.Barrier(2)

            def extract_units(self, request):
                with self._lock:
                    self.requests.append(request)
                    self._active += 1
                    self.max_active = max(
                        self.max_active,
                        self._active,
                    )
                try:
                    if len(request.units) > 1:
                        raise RuleModelSchemaRejected(
                            "schema rejected"
                        )
                    self._barrier.wait(timeout=2.0)
                    return irrelevant_response(request)
                finally:
                    with self._lock:
                        self._active -= 1

        model = SplittingModel()
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=2,
                batch_concurrency=2,
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor

        result = extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(model.max_active, 2)

    def test_concurrent_recovery_shares_limit_with_checkpoints_and_progress(
        self,
    ) -> None:
        text = "\n".join(
            f"第{index}条 普通说明\n这是第{index}条学校说明。"
            for index in range(1, 7)
        ) + "\n"

        def make_responder():
            failed = False
            lock = threading.Lock()

            def respond(request):
                nonlocal failed
                if (
                    len(request.units) == 2
                    and "第1条" in request.units[0].text
                ):
                    with lock:
                        if not failed:
                            failed = True
                            raise RuleModelSchemaRejected(
                                "schema rejected"
                            )
                return irrelevant_response(request)

            return respond

        serial_model = ScriptedUnitModel(make_responder())
        serial_request = extraction_request(text, serial_model)
        serial_request = replace(
            serial_request,
            policy=replace(
                serial_request.policy,
                max_units_per_request=2,
                batch_concurrency=1,
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        serial = extractor.extract(serial_request)

        store = InMemoryCheckpointStore()
        reporter = RecordingProgressReporter()
        concurrent_model = ConcurrencyObservingModel(
            make_responder(),
            sync_first=2,
        )
        concurrent_request = replace(
            serial_request,
            rule_model=concurrent_model,
            policy=replace(
                serial_request.policy,
                batch_concurrency=2,
            ),
            execution=CharterRuleExtractionExecutionContext(
                batch_id="batch-concurrent-checkpoint",
                model_id="deepseek-v4-pro",
                checkpoint_store=store,
                progress_reporter=reporter,
            ),
        )
        concurrent = extractor.extract(concurrent_request)

        self.assertTrue(serial.succeeded, serial.failure)
        self.assertTrue(concurrent.succeeded, concurrent.failure)
        self.assertEqual(concurrent_model.max_active, 2)
        self.assertLessEqual(reporter.max_active_calls, 2)
        self.assertEqual(reporter.max_active_calls, 2)
        self.assertEqual(reporter.active_calls, 0)
        self.assertEqual(
            reporter.started_calls,
            reporter.finished_calls,
        )
        self.assertGreater(len(concurrent_model.requests), 3)
        self.assertEqual(
            concurrent.unit_outcomes,
            serial.unit_outcomes,
        )
        self.assertEqual(concurrent.candidates, serial.candidates)
        self.assertEqual(
            sorted(
                index
                for _batch_id, index in store.checkpoints
            ),
            [0, 1, 2],
        )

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


class CharterRuleFailureRecoveryTests(unittest.TestCase):
    def test_timeout_retries_same_batch_once_without_splitting(self) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
            "第三条 第三单元\n学校地址在长沙。\n"
        )
        call_count = 0

        def respond(request):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuleModelTimeout("deadline exceeded")
            return irrelevant_response(request)

        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=3,
                transport_retry_backoff_seconds=0.0,
                transport_retry_jitter_ratio=0.0,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            [len(model_request.units) for model_request in model.requests],
            [3, 3],
        )
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes],
            ["NOT_RELEVANT", "NOT_RELEVANT", "NOT_RELEVANT"],
        )
        self.assertEqual(
            [outcome.attempt_count for outcome in result.unit_outcomes],
            [2, 2, 2],
        )

    def test_transport_failure_after_retry_remains_retryable(self) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
            "第三条 第三单元\n学校地址在长沙。\n"
        )

        def respond(_request):
            raise RuleModelUnavailable("provider unavailable")

        store = InMemoryCheckpointStore()
        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=3,
                transport_retry_backoff_seconds=0.0,
                transport_retry_jitter_ratio=0.0,
            ),
            execution=CharterRuleExtractionExecutionContext(
                batch_id="batch-transport-retryable",
                model_id="deepseek-v4-pro",
                checkpoint_store=store,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertFalse(result.succeeded)
        self.assertIsNotNone(result.failure)
        self.assertEqual(
            result.failure.code,
            "RULE_MODEL_UNAVAILABLE",
        )
        self.assertEqual(result.unit_outcomes, ())
        self.assertEqual(result.candidates, ())
        self.assertEqual(
            [len(model_request.units) for model_request in model.requests],
            [3, 3],
        )
        self.assertEqual(
            store.load_batch("batch-transport-retryable"),
            (),
        )

    def test_singleton_schema_failure_gets_two_feedback_retries(self) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(_request):
            raise RuleModelSchemaRejected("schema rejected")

        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(len(result.unit_outcomes), 1)
        outcome = result.unit_outcomes[0]
        self.assertEqual(outcome.disposition, "UNSUPPORTED")
        self.assertEqual(
            outcome.failure_code,
            "RULE_MODEL_SCHEMA_REJECTED",
        )
        self.assertEqual(outcome.attempt_count, 3)
        self.assertEqual(model.requests[0].validation_feedback, "")
        self.assertTrue(model.requests[1].validation_feedback)
        self.assertTrue(model.requests[2].validation_feedback)

    def test_schema_enum_feedback_lists_allowed_profile_fields(self) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(_request):
            raise RuleModelSchemaRejected(
                "供应商输出不符合已注册 response schema "
                "[validation_path=$.units[0].rules[0]."
                "required_profile_fields[0]; issue=enum]"
            )

        model = ScriptedUnitModel(respond)
        request = extraction_request(
            text,
            model,
            prompt_version="v9",
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "foreign_language": {
                        "value_type": "STRING",
                        "allowed_values": [],
                    },
                    "household_province": {
                        "value_type": "STRING",
                        "allowed_values": [],
                    },
                    "single_subject_scores.英语": {
                        "value_type": "INT",
                        "allowed_values": [],
                    },
                },
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        feedback = model.requests[1].validation_feedback
        self.assertIn("foreign_language", feedback)
        self.assertIn("single_subject_scores.英语", feedback)
        self.assertNotIn("household_province", feedback)

    def test_exhausted_original_batch_does_not_block_next_batch(self) -> None:
        first_batch = "\n".join(
            f"第{index}条 第一批内容\n第一批第{index}个学校说明。"
            for index in range(1, 5)
        )
        second_batch = "\n".join(
            f"第{index}条 第二批内容\n第二批第{index}个学校说明。"
            for index in range(5, 9)
        )
        text = first_batch + "\n" + second_batch + "\n"

        def respond(request):
            if "第一批" in request.units[0].text:
                raise RuleModelSchemaRejected("schema rejected")
            return irrelevant_response(request)

        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=4,
                max_model_attempts=8,
                transport_retry_backoff_seconds=0.0,
                transport_retry_jitter_ratio=0.0,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 8)
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes[:4]],
            ["UNSUPPORTED"] * 4,
        )
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes[4:]],
            ["NOT_RELEVANT"] * 4,
        )
        self.assertTrue(
            any(
                "第二批" in request.units[0].text
                for request in model.requests
            )
        )

    def test_schema_split_reports_recovery_progress(self) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
        )
        call_count = 0

        def respond(request):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuleModelSchemaRejected("schema rejected")
            return irrelevant_response(request)

        reporter = RecordingProgressReporter()
        store = InMemoryCheckpointStore()
        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=2,
            ),
            execution=CharterRuleExtractionExecutionContext(
                batch_id="batch-progress-recovery",
                model_id="deepseek-v4-pro",
                checkpoint_store=store,
                progress_reporter=reporter,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            reporter.recoveries,
            [
                {
                    "batch_id": "batch-progress-recovery",
                    "failure_code": "RULE_MODEL_SCHEMA_REJECTED",
                    "failure_message": "schema rejected",
                }
            ],
        )
        checkpoint = store.load_batch("batch-progress-recovery")[0]
        self.assertEqual(checkpoint.attempt_count, 3)
        self.assertEqual(
            checkpoint.recovery_path[0]["kind"],
            "SCHEMA_SPLIT",
        )

    def test_job_attempt_limit_still_stops_further_batches(self) -> None:
        first_batch = "\n".join(
            f"第{index}条 第一批内容\n第一批第{index}个学校说明。"
            for index in range(1, 5)
        )
        second_batch = "\n".join(
            f"第{index}条 第二批内容\n第二批第{index}个学校说明。"
            for index in range(5, 9)
        )
        text = first_batch + "\n" + second_batch + "\n"

        def respond(request):
            if "第一批" in request.units[0].text:
                raise RuleModelSchemaRejected("schema rejected")
            return irrelevant_response(request)

        model = ScriptedUnitModel(respond)
        request = extraction_request(text, model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=4,
                max_model_attempts=7,
                transport_retry_backoff_seconds=0.0,
                transport_retry_jitter_ratio=0.0,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertFalse(
            any(
                "第二批" in model_request.units[0].text
                for model_request in model.requests
            )
        )
        self.assertEqual(
            [outcome.failure_code for outcome in result.unit_outcomes[4:]],
            ["RULE_MODEL_ATTEMPT_LIMIT"] * 4,
        )

    def test_infrastructure_failure_resumes_only_missing_batches(self) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
        )
        store = InMemoryCheckpointStore()
        first_calls = 0

        def fail_second_batch(request):
            nonlocal first_calls
            first_calls += 1
            if "第二单元" in request.units[0].text:
                raise RuleModelUnavailable("provider unavailable")
            return irrelevant_response(request)

        first_model = ScriptedUnitModel(fail_second_batch)
        request = extraction_request(text, first_model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=1,
                transport_retry_backoff_seconds=0.0,
                transport_retry_jitter_ratio=0.0,
            ),
            execution=CharterRuleExtractionExecutionContext(
                batch_id="batch-infrastructure-resume",
                model_id="deepseek-v4-pro",
                checkpoint_store=store,
            ),
        )
        extractor = resolve_extraction_version(
            "source-unit-v3"
        ).extractor

        failed = extractor.extract(request)

        self.assertFalse(failed.succeeded)
        self.assertEqual(
            failed.failure.code,
            "RULE_MODEL_UNAVAILABLE",
        )
        self.assertEqual(
            [
                item.initial_batch_index
                for item in store.load_batch(
                    "batch-infrastructure-resume"
                )
            ],
            [0],
        )

        resumed_model = ScriptedUnitModel(irrelevant_response)
        resumed = extractor.extract(
            replace(
                request,
                rule_model=resumed_model,
            )
        )

        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(
            [len(model_request.units) for model_request in resumed_model.requests],
            [1],
        )
        self.assertEqual(
            [
                item.initial_batch_index
                for item in store.load_batch(
                    "batch-infrastructure-resume"
                )
            ],
            [0, 1],
        )


if __name__ == "__main__":
    unittest.main()
