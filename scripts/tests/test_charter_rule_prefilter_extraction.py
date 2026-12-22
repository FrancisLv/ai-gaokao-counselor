from __future__ import annotations

import importlib.util
import sys
import threading
import unittest
from dataclasses import replace
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

EXTRACTION_PATH = SCRIPT_DIR / "charter_rule_extraction.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_prefilter_extraction",
    EXTRACTION_PATH,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

from charter_rule_prefilter import (  # noqa: E402
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_ENABLED,
    PREFILTER_MODE_SHADOW,
    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
)
from charter_rule_source_units import (  # noqa: E402
    UNITIZATION_VERSION,
    HardCueInventory,
    RuleSourceUnit,
    RuleSourceUnitSet,
    inventory_hard_cues,
    sha256_text,
)


def make_unit(unit_id: str, text: str, *, role: str = "BODY"):
    return RuleSourceUnit(
        unit_id=unit_id,
        clause_group_id="rsg_000000000000000000000001",
        source_section="第一章 总则",
        start=0,
        end=len(text),
        text=text,
        text_sha256=sha256_text(text),
        unit_type="ARTICLE",
        unit_role=role,
    )


class ScriptedMainModel:
    def __init__(self):
        self.requests = []

    def extract_units(self, request):
        self.requests.append(request)
        return {
            "units": [
                {
                    "unit_id": unit.unit_id,
                    "disposition": "NOT_RELEVANT",
                    "rules": [],
                    "review_note": "与资格规则无关。",
                }
                for unit in request.units
            ]
        }


class ScriptedPrefilterModel:
    def __init__(self, response_factory):
        self.response_factory = response_factory
        self.requests = []

    def prefilter_units(self, request):
        self.requests.append(request)
        return self.response_factory(request)


class RecordingProgressReporter:
    def __init__(self):
        self._lock = threading.Lock()
        self.active_calls = 0
        self.max_active_calls = 0
        self.started_calls = 0
        self.finished_calls = 0

    def record_call_started(self, *, batch_id: str) -> None:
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
        del batch_id, failure_code, failure_message


def route_response(route: str, confidence: float = 0.99):
    return lambda request: {
        "units": [
            {
                "unit_id": unit.unit_id,
                "route": route,
                "confidence": confidence,
                "reason_code": "NO_ELIGIBILITY_CONTENT",
            }
            for unit in request.units
        ]
    }


def build_request(
    units,
    *,
    main_model,
    prefilter_model=None,
    prefilter_mode: str = PREFILTER_MODE_SHADOW,
):
    return MODULE.CharterRuleExtractionRequest(
        charter=MODULE.ParsedCharter(
            source_revision_id="revision-prefilter",
            title="预筛测试大学2025年招生章程",
            school_name="预筛测试大学",
            school_id="prefilter-test",
            university_id=1001,
            application_year=2025,
            provinces=("湖南",),
            categories=("物理类", "历史类"),
            batches=("本科批",),
            text="\n".join(unit.text for unit in units),
        ),
        plan=MODULE.EnrollmentPlanSnapshot(rows=()),
        policy=MODULE.CharterRuleExtractionPolicy(
            version="source-unit-v3",
            extraction_skill="只抽取资格规则。",
            prefilter_mode=prefilter_mode,
            batch_concurrency=1,
        ),
        rule_model=main_model,
        prefilter_model=prefilter_model,
        source_units=RuleSourceUnitSet(
            revision_id="revision-prefilter",
            unitization_version=UNITIZATION_VERSION,
            units=tuple(units),
        ),
        hard_cue_inventory=inventory_hard_cues(tuple(units)),
    )


class CharterRulePrefilterExtractionTests(unittest.TestCase):
    def _extract(self, request):
        return MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

    def test_shadow_v3_observes_all_unresolved_units(self) -> None:
        strong = make_unit(
            "rsu_000000000000000000000001",
            "色盲考生不予录取。",
        )
        hint = make_unit(
            "rsu_000000000000000000000002",
            "颁发毕业证书。",
        )
        plain = make_unit(
            "rsu_000000000000000000000003",
            "学校地址位于长沙市。",
        )
        units = [strong, hint, plain]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_SHADOW,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_prompt_version="v3",
                hard_cue_inventory_version="hard-cues-v5",
            ),
            hard_cue_inventory=inventory_hard_cues(
                tuple(units),
                version="hard-cues-v5",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            {
                unit.unit_id
                for call in prefilter.requests
                for unit in call.units
            },
            {unit.unit_id for unit in units},
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        self.assertEqual(
            observations[strong.unit_id]["proposed_route"],
            "SAFE_SKIP",
        )
        self.assertEqual(
            observations[strong.unit_id]["effective_route"],
            "EXTRACT",
        )
        self.assertEqual(
            observations[strong.unit_id]["effective_reason"],
            "HARD_CUE",
        )
        self.assertEqual(
            observations[hint.unit_id]["effective_reason"],
            "SHADOW_MODE",
        )
        self.assertEqual(
            observations[plain.unit_id]["effective_reason"],
            "SHADOW_MODE",
        )

    def test_enabled_v3_bypasses_only_blocking_and_structural_units(
        self,
    ) -> None:
        strong = make_unit(
            "rsu_000000000000000000000011",
            "色盲考生不予录取。",
        )
        hint = make_unit(
            "rsu_000000000000000000000012",
            "颁发毕业证书。",
        )
        plain = make_unit(
            "rsu_000000000000000000000013",
            "学校地址位于长沙市。",
        )
        units = [strong, hint, plain]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_v3",
                prefilter_prompt_version="v3",
                hard_cue_inventory_version="hard-cues-v5",
            ),
            hard_cue_inventory=inventory_hard_cues(
                tuple(units),
                version="hard-cues-v5",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            {
                unit.unit_id
                for call in prefilter.requests
                for unit in call.units
            },
            {hint.unit_id, plain.unit_id},
        )
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {strong.unit_id},
        )
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        self.assertEqual(
            outcomes[strong.unit_id].disposition,
            "NOT_RELEVANT",
        )
        self.assertNotEqual(
            outcomes[strong.unit_id].disposition_source,
            PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
        )
        for unit in (hint, plain):
            self.assertEqual(
                outcomes[unit.unit_id].disposition_source,
                PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
            )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        self.assertEqual(
            observations[strong.unit_id]["proposed_route"],
            "",
        )
        self.assertEqual(
            observations[strong.unit_id]["effective_route"],
            "EXTRACT",
        )
        self.assertEqual(
            observations[strong.unit_id]["effective_reason"],
            "HARD_CUE",
        )
        for unit in (hint, plain):
            self.assertEqual(
                observations[unit.unit_id]["effective_route"],
                "SAFE_SKIP",
            )

    def test_enabled_v3_keeps_structural_guards_out_of_prefilter(
        self,
    ) -> None:
        context = make_unit(
            "rsu_000000000000000000000021",
            "上述专业仅限英语语种考生。",
        )
        non_body = make_unit(
            "rsu_000000000000000000000022",
            "招生专业目录",
            role="HEADING",
        )
        v1_boundary = make_unit(
            "rsu_000000000000000000000023",
            "艺术类专业按综合成绩录取。",
        )
        ambiguity = make_unit(
            "rsu_000000000000000000000024",
            "原则上建议考生另行确认。",
        )
        plain = make_unit(
            "rsu_000000000000000000000025",
            "学校地址位于长沙市。",
        )
        units = [
            context,
            non_body,
            v1_boundary,
            ambiguity,
            plain,
        ]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_v3",
                prefilter_prompt_version="v3",
                hard_cue_inventory_version="hard-cues-v5",
            ),
            hard_cue_inventory=inventory_hard_cues(
                tuple(units),
                version="hard-cues-v5",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            {
                unit.unit_id
                for call in prefilter.requests
                for unit in call.units
            },
            {plain.unit_id},
        )
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {
                context.unit_id,
                non_body.unit_id,
                v1_boundary.unit_id,
                ambiguity.unit_id,
            },
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        expected_reasons = {
            context.unit_id: "CONTEXT_DEPENDENCY",
            non_body.unit_id: "CONTEXT_DEPENDENCY",
            v1_boundary.unit_id: "V1_SCOPE_BOUNDARY",
            ambiguity.unit_id: "AMBIGUITY",
        }
        for unit_id, expected_reason in expected_reasons.items():
            self.assertEqual(
                observations[unit_id]["effective_route"],
                "EXTRACT",
            )
            self.assertEqual(
                observations[unit_id]["effective_reason"],
                expected_reason,
            )
        self.assertEqual(
            observations[plain.unit_id]["effective_route"],
            "SAFE_SKIP",
        )

    def test_enabled_v3_upgrades_hint_only_with_explicit_restriction(
        self,
    ) -> None:
        graduate_restriction = make_unit(
            "rsu_000000000000000000000031",
            "仅限应届毕业生报考。",
        )
        gender_restriction = make_unit(
            "rsu_000000000000000000000032",
            "只招男生。",
        )
        graduate_hint = make_unit(
            "rsu_000000000000000000000033",
            "颁发毕业证书。",
        )
        gender_hint = make_unit(
            "rsu_000000000000000000000034",
            "无男女生比例限制。",
        )
        special_plan_hint = make_unit(
            "rsu_000000000000000000000035",
            "中外合作办学项目培养安排。",
        )
        units = [
            graduate_restriction,
            gender_restriction,
            graduate_hint,
            gender_hint,
            special_plan_hint,
        ]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_v3",
                prefilter_prompt_version="v3",
                hard_cue_inventory_version="hard-cues-v5",
            ),
            hard_cue_inventory=inventory_hard_cues(
                tuple(units),
                version="hard-cues-v5",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            {
                unit.unit_id
                for call in prefilter.requests
                for unit in call.units
            },
            {
                graduate_hint.unit_id,
                gender_hint.unit_id,
                special_plan_hint.unit_id,
            },
        )
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {
                graduate_restriction.unit_id,
                gender_restriction.unit_id,
            },
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        for unit in (graduate_restriction, gender_restriction):
            self.assertEqual(
                observations[unit.unit_id]["effective_reason"],
                "HARD_CUE",
            )
        for unit in (graduate_hint, gender_hint, special_plan_hint):
            self.assertEqual(
                observations[unit.unit_id]["effective_route"],
                "SAFE_SKIP",
            )

    def test_enabled_v4_keeps_legacy_hard_cue_behavior(self) -> None:
        hint = make_unit(
            "rsu_000000000000000000000041",
            "颁发毕业证书。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [hint],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_v2",
                prefilter_prompt_version="v2",
                hard_cue_inventory_version="hard-cues-v4",
            ),
            hard_cue_inventory=inventory_hard_cues(
                (hint,),
                version="hard-cues-v4",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(prefilter.requests, [])
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {hint.unit_id},
        )
        self.assertEqual(
            result.prefilter_observations[0]["effective_reason"],
            "HARD_CUE",
        )

    def test_shadow_v4_keeps_hard_cue_units_out_of_prefilter(self) -> None:
        hard = make_unit(
            "rsu_000000000000000000000042",
            "英语专业限招英语语种考生。",
        )
        ordinary = make_unit(
            "rsu_000000000000000000000043",
            "学校地址位于长沙市。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [hard, ordinary],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_SHADOW,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_prompt_version="v2",
                hard_cue_inventory_version="hard-cues-v4",
            ),
            hard_cue_inventory=inventory_hard_cues(
                (hard, ordinary),
                version="hard-cues-v4",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            {
                unit.unit_id
                for call in prefilter.requests
                for unit in call.units
            },
            {ordinary.unit_id},
        )
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {hard.unit_id, ordinary.unit_id},
        )

    def test_disabled_prefilter_never_calls_prefilter(self) -> None:
        units = [
            make_unit(
                "rsu_000000000000000000000001",
                "学校地址位于长沙市。",
            ),
            make_unit(
                "rsu_000000000000000000000002",
                "色盲不予录取。",
            ),
        ]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_DISABLED,
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(prefilter.requests, [])
        self.assertEqual(result.prefilter_observations, ())
        main_unit_ids = {
            unit.unit_id
            for request in main.requests
            for unit in request.units
        }
        self.assertEqual(
            main_unit_ids,
            {unit.unit_id for unit in units},
        )

    def test_prefilter_calls_use_task_budget_and_progress(self) -> None:
        units = [
            make_unit(
                f"rsu_{index:024x}",
                f"第{index}条 学校地址位于长沙市。",
            )
            for index in range(1, 5)
        ]
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        reporter = RecordingProgressReporter()
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_SHADOW,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=2,
            ),
            execution=MODULE.CharterRuleExtractionExecutionContext(
                batch_id="batch-prefilter-progress",
                model_id="deepseek-v4-pro",
                progress_reporter=reporter,
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(prefilter.requests), 1)
        self.assertEqual(len(main.requests), 2)
        self.assertEqual(
            reporter.started_calls,
            len(prefilter.requests) + len(main.requests),
        )
        self.assertEqual(
            reporter.finished_calls,
            reporter.started_calls,
        )
        self.assertEqual(reporter.active_calls, 0)

    def test_failed_prefilter_does_not_consume_main_recovery_budget(
        self,
    ) -> None:
        unit = make_unit(
            "rsu_000000000000000000000001",
            "学校地址位于长沙市。",
        )

        class FlakyMainModel:
            def __init__(self):
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    raise MODULE.RuleModelSchemaRejected(
                        "first response rejected"
                    )
                return {
                    "units": [
                        {
                            "unit_id": item.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "与资格规则无关。",
                        }
                        for item in request.units
                    ]
                }

        class FailingPrefilterModel:
            def __init__(self):
                self.requests = []

            def prefilter_units(self, request):
                self.requests.append(request)
                raise RuntimeError("ROLE_NOT_ALLOWED")

        main = FlakyMainModel()
        prefilter = FailingPrefilterModel()
        request = build_request(
            [unit],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_SHADOW,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                model_attempt_min_headroom=0,
                model_attempt_headroom_ratio=0.0,
                max_singleton_attempts=2,
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 1)
        self.assertEqual(len(main.requests), 2)
        self.assertEqual(result.unit_outcomes[0].disposition, "NOT_RELEVANT")
        self.assertEqual(
            result.prefilter_observations[0]["effective_reason"],
            "PREFILTER_UNAVAILABLE",
        )

    def test_prefilter_reason_mismatch_retries_only_affected_unit(
        self,
    ) -> None:
        units = [
            make_unit(
                "rsu_000000000000000000000001",
                "学校地址位于长沙市。",
            ),
            make_unit(
                "rsu_000000000000000000000002",
                "学校联系电话为12345678。",
            ),
            make_unit(
                "rsu_000000000000000000000003",
                "学校设有奖学金。",
            ),
        ]
        main = ScriptedMainModel()

        def respond(request):
            wrong_unit_id = None
            if request.attempt_index == 1:
                wrong_unit_id = request.units[0].unit_id
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": (
                            "HARD_CUE"
                            if unit.unit_id == wrong_unit_id
                            else "NO_ELIGIBILITY_CONTENT"
                        ),
                    }
                    for unit in request.units
                ]
            }

        prefilter = ScriptedPrefilterModel(respond)
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=2,
                prefilter_attestation_id=(
                    "chre_prefilter_reason_retry"
                ),
                prefilter_max_units_per_request=32,
                prefilter_repack_enabled=False,
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 2)
        self.assertEqual(
            [request.attempt_index for request in prefilter.requests],
            [1, 2],
        )
        self.assertEqual(
            [len(request.units) for request in prefilter.requests],
            [3, 1],
        )
        self.assertEqual(
            prefilter.requests[1].units[0].unit_id,
            prefilter.requests[0].units[0].unit_id,
        )
        self.assertEqual(main.requests, [])
        self.assertTrue(
            all(
                observation["effective_route"] == "SAFE_SKIP"
                for observation in result.prefilter_observations
            )
        )

    def test_prefilter_reason_mismatch_falls_back_when_retry_is_invalid(
        self,
    ) -> None:
        units = [
            make_unit(
                "rsu_000000000000000000000011",
                "学校地址位于长沙市。",
            ),
            make_unit(
                "rsu_000000000000000000000012",
                "学校联系电话为12345678。",
            ),
        ]
        main = ScriptedMainModel()

        def respond(request):
            wrong_unit_id = request.units[0].unit_id
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": (
                            "HARD_CUE"
                            if unit.unit_id == wrong_unit_id
                            else "NO_ELIGIBILITY_CONTENT"
                        ),
                    }
                    for unit in request.units
                ]
            }

        prefilter = ScriptedPrefilterModel(respond)
        request = build_request(
            units,
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id=(
                    "chre_prefilter_reason_retry"
                ),
                prefilter_max_units_per_request=32,
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 2)
        self.assertEqual(prefilter.requests[1].attempt_index, 2)
        self.assertEqual(len(prefilter.requests[1].units), 1)
        main_unit_ids = {
            unit.unit_id
            for request in main.requests
            for unit in request.units
        }
        self.assertEqual(
            main_unit_ids,
            {prefilter.requests[1].units[0].unit_id},
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        fallback_id = prefilter.requests[1].units[0].unit_id
        self.assertEqual(
            observations[fallback_id]["effective_route"],
            "EXTRACT",
        )
        self.assertEqual(
            observations[fallback_id]["effective_reason"],
            "PREFILTER_REASON_CODE_MISMATCH",
        )

    def test_reason_retry_does_not_consume_main_recovery_budget(
        self,
    ) -> None:
        unit = make_unit(
            "rsu_000000000000000000000021",
            "学校地址位于长沙市。",
        )

        class FlakyMainModel:
            def __init__(self):
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    raise MODULE.RuleModelSchemaRejected(
                        "first response rejected"
                    )
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "与资格规则无关。",
                        }
                    ]
                }

        def respond(request):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "route": "SAFE_SKIP",
                        "confidence": 0.99,
                        "reason_code": "HARD_CUE",
                    }
                ]
            }

        main = FlakyMainModel()
        prefilter = ScriptedPrefilterModel(respond)
        request = build_request(
            [unit],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=1,
                model_attempt_min_headroom=1,
                model_attempt_headroom_ratio=0.0,
                max_singleton_attempts=2,
                prefilter_attestation_id=(
                    "chre_prefilter_reason_retry"
                ),
                prefilter_max_units_per_request=32,
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter.requests), 2)
        self.assertEqual(
            [request.attempt_index for request in prefilter.requests],
            [1, 2],
        )
        self.assertEqual(len(main.requests), 2)
        self.assertEqual(result.unit_outcomes[0].disposition, "NOT_RELEVANT")

    def test_shadow_records_safe_skip_but_still_sends_all_to_main(
        self,
    ) -> None:
        ordinary = make_unit(
            "rsu_000000000000000000000001",
            "学校地址位于长沙市。",
        )
        hard = make_unit(
            "rsu_000000000000000000000002",
            "色盲不予录取。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [ordinary, hard],
            main_model=main,
            prefilter_model=prefilter,
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(prefilter.requests), 1)
        self.assertEqual(
            {unit.unit_id for unit in prefilter.requests[0].units},
            {ordinary.unit_id, hard.unit_id},
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        self.assertEqual(
            observations[ordinary.unit_id]["proposed_route"],
            "SAFE_SKIP",
        )
        self.assertEqual(
            observations[ordinary.unit_id]["effective_route"],
            "EXTRACT",
        )
        self.assertTrue(
            observations[ordinary.unit_id]["safe_skip_eligible"]
        )
        self.assertEqual(
            observations[hard.unit_id]["effective_reason"],
            "HARD_CUE",
        )
        self.assertEqual(
            observations[hard.unit_id]["proposed_route"],
            "SAFE_SKIP",
        )
        self.assertEqual(
            observations[hard.unit_id]["effective_route"],
            "EXTRACT",
        )
        main_unit_ids = {
            unit.unit_id
            for request in main.requests
            for unit in request.units
        }
        self.assertEqual(
            main_unit_ids,
            {ordinary.unit_id, hard.unit_id},
        )

    def test_shadow_uses_configured_identity_and_previous_context(
        self,
    ) -> None:
        first = make_unit(
            "rsu_000000000000000000000001",
            "第一条 学校地址位于长沙市。",
        )
        second = make_unit(
            "rsu_000000000000000000000002",
            "第二条 联系方式为招生办公室。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [first, second],
            main_model=main,
            prefilter_model=prefilter,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_prompt_version="custom-prompt-v2",
                prefilter_schema_version="custom-schema-v3",
                prefilter_route_version="custom-route-v4",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(
            prefilter.requests[0].units[1].context_text,
            first.text[:600],
        )
        self.assertEqual(
            result.prefilter_observations[0]["prefilter_version"],
            "m8_rule_prefilter_units@custom-prompt-v2/"
            "m8_rule_prefilter_units_v2@custom-schema-v3/"
            "custom-route-v4",
        )

    def test_context_ambiguity_and_low_confidence_force_main(
        self,
    ) -> None:
        context = make_unit(
            "rsu_000000000000000000000001",
            "上述专业仅限英语语种考生。",
        )
        ambiguous = make_unit(
            "rsu_000000000000000000000002",
            "原则上建议考生另行确认。",
        )
        low_confidence = make_unit(
            "rsu_000000000000000000000003",
            "学校联系电话为12345678。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP", confidence=0.4)
        )
        request = build_request(
            [context, ambiguous, low_confidence],
            main_model=main,
            prefilter_model=prefilter,
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(prefilter.requests), 1)
        self.assertEqual(
            {unit.unit_id for unit in prefilter.requests[0].units},
            {
                context.unit_id,
                ambiguous.unit_id,
                low_confidence.unit_id,
            },
        )
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        self.assertEqual(
            observations[context.unit_id]["effective_reason"],
            "CONTEXT_DEPENDENCY",
        )
        self.assertEqual(
            observations[ambiguous.unit_id]["effective_reason"],
            "AMBIGUITY",
        )
        self.assertEqual(
            observations[low_confidence.unit_id][
                "effective_reason"
            ],
            "LOW_CONFIDENCE",
        )
        self.assertFalse(
            observations[low_confidence.unit_id][
                "safe_skip_eligible"
            ]
        )

    def test_prefilter_failure_falls_back_without_failing_extraction(
        self,
    ) -> None:
        ordinary = make_unit(
            "rsu_000000000000000000000001",
            "学校地址位于长沙市。",
        )
        main = ScriptedMainModel()

        def fail(_request):
            raise RuntimeError("prefilter unavailable")

        prefilter = ScriptedPrefilterModel(fail)
        request = build_request(
            [ordinary],
            main_model=main,
            prefilter_model=prefilter,
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(main.requests), 1)
        observation = result.prefilter_observations[0]
        self.assertEqual(observation["effective_route"], "EXTRACT")
        self.assertFalse(observation["safe_skip_eligible"])
        self.assertEqual(
            observation["effective_reason"],
            "PREFILTER_UNAVAILABLE",
        )

    def test_enabled_prefilter_skips_only_gated_safe_units(
        self,
    ) -> None:
        ordinary = make_unit(
            "rsu_000000000000000000000001",
            "学校地址位于长沙市。",
        )
        hard = make_unit(
            "rsu_000000000000000000000002",
            "色盲不予录取。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [ordinary, hard],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_test",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        main_unit_ids = {
            unit.unit_id
            for batch in main.requests
            for unit in batch.units
        }
        self.assertEqual(main_unit_ids, {hard.unit_id})
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        skipped = outcomes[ordinary.unit_id]
        self.assertEqual(skipped.disposition, "NOT_RELEVANT")
        self.assertEqual(
            skipped.disposition_source,
            PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
        )
        self.assertEqual(skipped.rules, ())
        self.assertEqual(skipped.evidence, ())
        observations = {
            item["unit_id"]: item
            for item in result.prefilter_observations
        }
        self.assertEqual(
            observations[ordinary.unit_id]["effective_route"],
            "SAFE_SKIP",
        )
        self.assertEqual(
            observations[ordinary.unit_id][
                "prefilter_attestation_id"
            ],
            "chre_prefilter_test",
        )
        self.assertEqual(
            observations[hard.unit_id]["effective_route"],
            "EXTRACT",
        )

    def test_enabled_prefilter_fails_closed_without_proof_or_model(
        self,
    ) -> None:
        ordinary = make_unit(
            "rsu_000000000000000000000001",
            "学校地址位于长沙市。",
        )
        main = ScriptedMainModel()
        prefilter = ScriptedPrefilterModel(
            route_response("SAFE_SKIP")
        )
        request = build_request(
            [ordinary],
            main_model=main,
            prefilter_model=prefilter,
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )

        without_proof = self._extract(request)
        self.assertTrue(without_proof.succeeded)
        self.assertEqual(
            {
                unit.unit_id
                for batch in main.requests
                for unit in batch.units
            },
            {ordinary.unit_id},
        )
        self.assertEqual(
            without_proof.prefilter_observations[0][
                "effective_route"
            ],
            "EXTRACT",
        )
        self.assertEqual(
            without_proof.prefilter_observations[0][
                "effective_reason"
            ],
            "PREFILTER_ATTESTATION_MISSING",
        )

        main_after_failure = ScriptedMainModel()

        def fail(_request):
            raise RuntimeError("prefilter unavailable")

        proof_request = replace(
            request,
            rule_model=main_after_failure,
            prefilter_model=ScriptedPrefilterModel(fail),
            policy=replace(
                request.policy,
                prefilter_attestation_id="chre_prefilter_test",
            ),
        )
        after_failure = self._extract(proof_request)
        self.assertTrue(after_failure.succeeded)
        self.assertEqual(
            {
                unit.unit_id
                for batch in main_after_failure.requests
                for unit in batch.units
            },
            {ordinary.unit_id},
        )
        self.assertEqual(
            after_failure.prefilter_observations[0][
                "effective_route"
            ],
            "EXTRACT",
        )
        self.assertEqual(
            after_failure.prefilter_observations[0][
                "effective_reason"
            ],
            "PREFILTER_UNAVAILABLE",
        )

    def test_enabled_prefilter_reduces_main_model_calls(self) -> None:
        units = [
            make_unit(
                "rsu_000000000000000000000001",
                "学校地址位于长沙市。",
            ),
            make_unit(
                "rsu_000000000000000000000002",
                "招生咨询电话为12345678。",
            ),
        ]
        main = ScriptedMainModel()
        request = build_request(
            units,
            main_model=main,
            prefilter_model=ScriptedPrefilterModel(
                route_response("SAFE_SKIP")
            ),
            prefilter_mode=PREFILTER_MODE_ENABLED,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                max_units_per_request=1,
                prefilter_attestation_id="chre_prefilter_test",
            ),
        )

        result = self._extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(main.requests, [])
        self.assertEqual(
            {
                outcome.disposition for outcome in result.unit_outcomes
            },
            {"NOT_RELEVANT"},
        )


if __name__ == "__main__":
    unittest.main()
