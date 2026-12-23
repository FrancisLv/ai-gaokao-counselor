from __future__ import annotations

import hashlib
import unittest
from dataclasses import replace

from charter_rule_extraction import (
    CharterRuleExtractionExecutionContext,
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
)
from charter_rule_checkpoint import (
    RuleExtractionCheckpointConflict,
    RuleExtractionCheckpointPlanMismatch,
)
from charter_rule_source_units import (
    RuleSourceUnit,
    RuleSourceUnitSet,
)


def _unit(
    unit_id: str,
    text: str,
    *,
    start: int,
    clause_group_id: str,
    section: str,
    unit_type: str,
) -> RuleSourceUnit:
    return RuleSourceUnit(
        unit_id=unit_id,
        clause_group_id=clause_group_id,
        source_section=section,
        start=start,
        end=start + len(text),
        text=text,
        text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        unit_type=unit_type,
    )


class ScriptedClauseContextModel:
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
                    "advisories": [],
                    "review_note": "模型判断无需规则。",
                }
                for unit in request.units
            ]
        }


class InvalidUnitSetModel(ScriptedClauseContextModel):
    def __init__(self, mode: str):
        super().__init__()
        self.mode = mode

    def extract_units(self, request):
        self.requests.append(request)
        if self.mode == "missing":
            return {"units": []}
        if self.mode == "duplicate":
            repeated = {
                "unit_id": request.units[0].unit_id,
                "disposition": "NOT_RELEVANT",
                "rules": [],
                "advisories": [],
                "review_note": "重复结果。",
            }
            return {"units": [repeated, repeated]}
        if self.mode == "unknown":
            return {
                "units": [
                    {
                        "unit_id": "rsu_unknown",
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "advisories": [],
                        "review_note": "未知结果。",
                    }
                ]
            }
        locked = next(
            member.unit_id
            for context in request.clause_contexts
            for member in context.members
            if member.state == "LOCKED"
        )
        return {
            "units": [
                {
                    "unit_id": locked,
                    "disposition": "NOT_RELEVANT",
                    "rules": [],
                    "advisories": [],
                    "review_note": "错误返回锁定成员。",
                }
            ]
        }


def _request_for_units(
    text: str,
    units: tuple[RuleSourceUnit, ...],
    model,
    *,
    extraction_version: str = "source-unit-v5",
    prompt_version: str = "v14",
    schema_key: str = "m8_rule_extract_units_v9",
    max_units_per_request: int = 12,
    batch_concurrency: int = 1,
    execution=None,
) -> CharterRuleExtractionRequest:
    return CharterRuleExtractionRequest(
        charter=ParsedCharter(
            source_revision_id="revision-clause-context",
            title="上下文测试大学2025年招生章程",
            school_name="上下文测试大学",
            school_id="context-test",
            university_id=1001,
            application_year=2025,
            provinces=("湖南",),
            categories=("物理类", "历史类"),
            batches=("本科批",),
            text=text,
        ),
        plan=EnrollmentPlanSnapshot(rows=(), province_adapter=None),
        policy=CharterRuleExtractionPolicy(
            version=extraction_version,
            max_units_per_request=max_units_per_request,
            batch_concurrency=batch_concurrency,
            prompt_key="m8_rule_extract_units",
            prompt_version=prompt_version,
            schema_key=schema_key,
            schema_version="v1",
        ),
        rule_model=model,
        source_units=RuleSourceUnitSet(
            revision_id="revision-clause-context",
            unitization_version="source-units-v5",
            units=units,
        ),
        execution=execution,
    )


class InMemoryCheckpointStore:
    def __init__(self):
        self.plans = {}
        self.checkpoints = {}

    def record_plan(self, plan) -> None:
        key = (plan.batch_id, plan.source_revision_id)
        existing = self.plans.get(key)
        if existing is not None:
            if (
                existing.identity_sha256 != plan.identity_sha256
                or existing.context_sha256 != plan.context_sha256
                or existing.total_batches != plan.total_batches
                or existing.total_units != plan.total_units
            ):
                raise RuleExtractionCheckpointPlanMismatch(
                    "plan mismatch"
                )
            return
        self.plans[key] = plan

    def load_batch(self, batch_id: str):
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

    def save(self, checkpoint) -> None:
        key = (checkpoint.batch_id, checkpoint.initial_batch_index)
        existing = self.checkpoints.get(key)
        if existing is not None:
            if existing.content_sha256 != checkpoint.content_sha256:
                raise RuleExtractionCheckpointConflict(
                    "checkpoint mismatch"
                )
            return
        self.checkpoints[key] = checkpoint


class CompleteClauseContextExtractionTests(unittest.TestCase):
    def test_v5_main_request_keeps_locked_members_read_only(self) -> None:
        lines = [
            "第十三条 专业要求",
            "（1）仅招收填报英语专业志愿的考生。",
            "（2）英语专业只招收英语语种考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 专业要求"
        first_start = 0
        second_start = len(lines[0]) + 1
        third_start = second_start + len(lines[1]) + 1
        source_units = (
            _unit(
                "rsu_title",
                lines[0],
                start=first_start,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_locked",
                lines[1],
                start=second_start,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_open",
                lines[2],
                start=third_start,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )
        model = ScriptedClauseContextModel()
        request = CharterRuleExtractionRequest(
            charter=ParsedCharter(
                source_revision_id="revision-clause-context",
                title="上下文测试大学2025年招生章程",
                school_name="上下文测试大学",
                school_id="context-test",
                university_id=1001,
                application_year=2025,
                provinces=("湖南",),
                categories=("物理类", "历史类"),
                batches=("本科批",),
                text=text,
            ),
            plan=EnrollmentPlanSnapshot(rows=(), province_adapter=None),
            policy=CharterRuleExtractionPolicy(
                version="source-unit-v5",
                prompt_key="m8_rule_extract_units",
                prompt_version="v14",
                schema_key="m8_rule_extract_units_v9",
                schema_version="v1",
            ),
            rule_model=model,
            source_units=RuleSourceUnitSet(
                revision_id="revision-clause-context",
                unitization_version="source-units-v5",
                units=source_units,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        model_request = model.requests[0]
        self.assertEqual(
            [unit.unit_id for unit in model_request.units],
            ["rsu_title", "rsu_open"],
        )
        self.assertEqual(len(model_request.clause_contexts), 1)
        context = model_request.clause_contexts[0]
        self.assertEqual(
            context.grouping_version,
            "complete-clause-context-v1",
        )
        self.assertEqual(context.text, text)
        self.assertEqual(
            [member.unit_id for member in context.members],
            ["rsu_title", "rsu_locked", "rsu_open"],
        )
        self.assertEqual(
            [member.state for member in context.members],
            ["OPEN", "LOCKED", "OPEN"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_title", "rsu_locked", "rsu_open"],
        )
        locked_outcome = result.unit_outcomes[1]
        self.assertEqual(locked_outcome.disposition, "NOT_RELEVANT")
        self.assertIn("填报", locked_outcome.review_note)

    def test_v5_keeps_each_context_atomic_across_requests(self) -> None:
        lines = [
            "第十三条 甲项要求",
            "（1）甲项说明。",
            "第十四条 乙项要求",
            "（1）乙项说明。",
            "第十五条 丙项要求",
            "（1）丙项说明一。",
            "（2）丙项说明二。",
            "（3）丙项说明三。",
            "（4）丙项说明四。",
        ]
        text = "\n".join(lines)
        groups = (
            "rsg_first",
            "rsg_first",
            "rsg_second",
            "rsg_second",
            "rsg_third",
            "rsg_third",
            "rsg_third",
            "rsg_third",
            "rsg_third",
        )
        section = "九、录取原则、规则及要求"
        units = []
        start = 0
        for index, (line, group_id) in enumerate(zip(lines, groups)):
            units.append(
                _unit(
                    f"rsu_{index + 1}",
                    line,
                    start=start,
                    clause_group_id=group_id,
                    section=section,
                    unit_type=(
                        "ARTICLE"
                        if line[:2] in {"十三", "十四", "十五"}
                        or line.startswith("第")
                        else "ITEM"
                    ),
                )
            )
            start += len(line) + 1
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            tuple(units),
            model,
            max_units_per_request=3,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            [len(item.units) for item in model.requests],
            [2, 2, 5],
        )
        self.assertEqual(
            [len(item.clause_contexts) for item in model.requests],
            [1, 1, 1],
        )
        self.assertEqual(
            [
                len(item.clause_contexts[0].members)
                for item in model.requests
            ],
            [2, 2, 5],
        )

    def test_v5_single_context_over_schema_batch_limit_owns_request(
        self,
    ) -> None:
        lines = ["第十三条 大列表要求"] + [
            f"（{index}）第 {index} 项要求。"
            for index in range(1, 34)
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = []
        start = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_{index + 1}",
                    line,
                    start=start,
                    clause_group_id="rsg_large_clause",
                    section=section,
                    unit_type="ARTICLE" if index == 0 else "ITEM",
                )
            )
            start += len(line) + 1
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            tuple(units),
            model,
            max_units_per_request=12,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(len(model.requests[0].units), 34)
        self.assertEqual(
            len(model.requests[0].clause_contexts[0].members),
            34,
        )
        self.assertEqual(len(result.unit_outcomes), 34)

    def test_v5_rejects_invalid_model_member_sets(self) -> None:
        lines = [
            "第十三条 专业要求",
            "（1）仅招收填报英语专业志愿的考生。",
            "（2）英语专业只招收英语语种考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 专业要求"
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_locked",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_open",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )

        expected_codes = {
            "missing": "RULE_UNIT_MISSING",
            "duplicate": "RULE_UNIT_DUPLICATE",
            "unknown": "RULE_UNIT_UNKNOWN",
            "locked": "RULE_UNIT_LOCKED",
        }
        for mode in expected_codes:
            with self.subTest(mode=mode):
                model = InvalidUnitSetModel(mode)
                result = resolve_extraction_version(
                    "source-unit-v5"
                ).extractor.extract(
                    _request_for_units(text, units, model)
                )

                self.assertIsNone(result.failure)
                self.assertEqual(result.candidates, ())
                outcomes = {
                    outcome.unit_id: outcome
                    for outcome in result.unit_outcomes
                }
                self.assertEqual(
                    outcomes["rsu_locked"].disposition,
                    "NOT_RELEVANT",
                )
                self.assertEqual(
                    outcomes["rsu_title"].disposition,
                    "UNSUPPORTED",
                )
                self.assertEqual(
                    outcomes["rsu_title"].failure_code,
                    expected_codes[mode],
                )
                self.assertEqual(
                    outcomes["rsu_open"].disposition,
                    "UNSUPPORTED",
                )
                self.assertEqual(
                    outcomes["rsu_open"].failure_code,
                    expected_codes[mode],
                )

    def test_v5_checkpoint_preserves_context_and_resumes_grouping(
        self,
    ) -> None:
        lines = [
            "第十三条 专业要求",
            "（1）仅招收填报英语专业志愿的考生。",
            "（2）化学专业不招收色盲考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 专业要求"
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_locked",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_open",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-clause-context",
            model_id="model-clause-context",
            checkpoint_store=store,
        )
        first_model = ScriptedClauseContextModel()
        first = _request_for_units(
            text,
            units,
            first_model,
            max_units_per_request=2,
            execution=execution,
        )

        first_result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(first)

        self.assertTrue(first_result.succeeded, first_result.failure)
        self.assertEqual(len(first_model.requests), 1)
        self.assertEqual(len(first_model.requests[0].units), 2)
        checkpoints = store.load_batch("batch-clause-context")
        self.assertEqual(len(checkpoints), 1)
        checkpoint = checkpoints[0]
        self.assertTrue(hasattr(checkpoint, "clause_contexts"))
        self.assertEqual(len(checkpoint.clause_contexts), 1)
        saved_context = checkpoint.clause_contexts[0]
        self.assertEqual(
            saved_context["context_id"],
            first_model.requests[0].clause_contexts[0].context_id,
        )
        self.assertEqual(
            saved_context["grouping_version"],
            "complete-clause-context-v1",
        )
        self.assertEqual(
            [
                member["unit_id"]
                for member in saved_context["members"]
            ],
            ["rsu_title", "rsu_locked", "rsu_open"],
        )
        self.assertEqual(
            [
                member["state"]
                for member in saved_context["members"]
            ],
            ["OPEN", "LOCKED", "OPEN"],
        )

        second_model = ScriptedClauseContextModel()
        resumed = _request_for_units(
            text,
            units,
            second_model,
            max_units_per_request=2,
            execution=execution,
        )
        second_result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(resumed)

        self.assertTrue(second_result.succeeded, second_result.failure)
        self.assertEqual(second_model.requests, [])
        self.assertEqual(
            [outcome.unit_id for outcome in second_result.unit_outcomes],
            ["rsu_title", "rsu_locked", "rsu_open"],
        )

    def test_v5_retry_keeps_unrequested_open_members_open(
        self,
    ) -> None:
        lines = [
            "第十三条 专业要求",
            "（1）第一项要求。",
            "（2）第二项要求。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 专业要求"
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_open_one",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_open_two",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )

        class PartialThenCompleteModel:
            def __init__(self) -> None:
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                if len(self.requests) == 1:
                    return {
                        "units": [
                            {
                                "unit_id": "rsu_title",
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "引导语。",
                            },
                            {
                                "unit_id": "rsu_open_one",
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "第一项。",
                            },
                            {
                                "unit_id": "rsu_open_two",
                                "disposition": "INVALID",
                                "rules": [],
                                "advisories": [],
                                "review_note": "结构错误。",
                            },
                        ]
                    }
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "advisories": [],
                            "review_note": "重试成功。",
                        }
                        for unit in request.units
                    ]
                }

        model = PartialThenCompleteModel()
        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(text, units, model)
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(
            [unit.unit_id for unit in model.requests[1].units],
            ["rsu_open_two"],
        )
        retry_context = model.requests[1].clause_contexts[0]
        self.assertEqual(
            [member.unit_id for member in retry_context.members],
            ["rsu_title", "rsu_open_one", "rsu_open_two"],
        )
        self.assertEqual(
            [member.state for member in retry_context.members],
            ["OPEN", "OPEN", "OPEN"],
        )

    def test_v5_concurrent_batches_keep_complete_contexts(self) -> None:
        lines = [
            "第十三条 甲项要求",
            "（1）甲项说明。",
            "第十四条 乙项要求",
            "（1）乙项说明。",
            "第十五条 丙项要求",
            "（1）丙项说明一。",
            "（2）丙项说明二。",
            "（3）丙项说明三。",
            "（4）丙项说明四。",
        ]
        text = "\n".join(lines)
        groups = (
            "rsg_first",
            "rsg_first",
            "rsg_second",
            "rsg_second",
            "rsg_third",
            "rsg_third",
            "rsg_third",
            "rsg_third",
            "rsg_third",
        )
        section = "九、录取原则、规则及要求"
        units = []
        start = 0
        for index, (line, group_id) in enumerate(zip(lines, groups)):
            units.append(
                _unit(
                    f"rsu_{index + 1}",
                    line,
                    start=start,
                    clause_group_id=group_id,
                    section=section,
                    unit_type="ARTICLE" if line.startswith("第") else "ITEM",
                )
            )
            start += len(line) + 1
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            tuple(units),
            model,
            max_units_per_request=3,
            batch_concurrency=2,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), len(units))
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(
            sorted(
                len(item.clause_contexts[0].members)
                for item in model.requests
            ),
            [2, 2, 5],
        )
        for item in model.requests:
            self.assertEqual(len(item.clause_contexts), 1)
            self.assertEqual(
                sorted(unit.unit_id for unit in item.units),
                sorted(
                    member.unit_id
                    for member in item.clause_contexts[0].members
                ),
            )

    def test_v5_open_member_accepts_semantic_requirement_rule(
        self,
    ) -> None:
        lines = [
            "第十三条 英语专业要求",
            "（1）英语专业只招收英语语种考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 英语专业要求"
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_english",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )

        class SemanticModel:
            def __init__(self):
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                outputs = []
                for unit in request.units:
                    if "英语专业只招收" not in unit.text:
                        outputs.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "引导语。",
                            }
                        )
                        continue
                    outputs.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": "english-only",
                                    "rule_type": "SUBJECT_REQUIREMENT",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "major_scope_items": [
                                        {
                                            "relation": "DIRECT",
                                            "source_name": "英语",
                                            "evidence": [
                                                {
                                                    "source_unit_id": (
                                                        unit.unit_id
                                                    ),
                                                    "quote": unit.text,
                                                }
                                            ],
                                        }
                                    ],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["英语"],
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_RESTRICTED"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": unit.unit_id,
                                            "quote": unit.text,
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": unit.unit_id,
                                            "quote": unit.text,
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            ],
                            "advisories": [],
                            "review_note": "英语语种要求。",
                        }
                    )
                return {"units": outputs}

        model = SemanticModel()
        request = _request_for_units(text, units, model)

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            result.candidates[0]["source_unit_id"],
            "rsu_english",
        )
        self.assertEqual(
            result.candidates[0]["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
        )

    def test_v5_rejects_evidence_from_another_clause_context(
        self,
    ) -> None:
        lines = [
            "第十三条 英语专业要求",
            "（1）英语专业只招收英语语种考生。",
            "第十四条 化学专业要求",
            "（1）化学专业不招收色盲考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = (
            _unit(
                "rsu_english_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_english",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_chem_title",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_clause_14",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_chem",
                lines[3],
                start=(
                    len(lines[0])
                    + len(lines[1])
                    + len(lines[2])
                    + 3
                ),
                clause_group_id="rsg_clause_14",
                section=section,
                unit_type="ITEM",
            ),
        )

        class CrossContextEvidenceModel:
            def extract_units(self, request):
                outputs = []
                for unit in request.units:
                    if unit.unit_id != "rsu_english":
                        outputs.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "非规则内容。",
                            }
                        )
                        continue
                    outputs.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": "english-only",
                                    "rule_type": "SUBJECT_REQUIREMENT",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "major_scope_items": [
                                        {
                                            "relation": "DIRECT",
                                            "source_name": "英语",
                                            "evidence": [
                                                {
                                                    "source_unit_id": (
                                                        "rsu_english"
                                                    ),
                                                    "quote": lines[1],
                                                }
                                            ],
                                        }
                                    ],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["英语"],
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_RESTRICTED"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": "rsu_chem",
                                            "quote": lines[3],
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": "rsu_english",
                                            "quote": lines[1],
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            ],
                            "advisories": [],
                            "review_note": "英语语种要求。",
                        }
                    )
                return {"units": outputs}

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                CrossContextEvidenceModel(),
            )
        )

        self.assertFalse(
            any(
                candidate.get("source_unit_id") == "rsu_english"
                for candidate in result.candidates
            )
        )
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        self.assertEqual(
            outcomes["rsu_english"].disposition,
            "UNSUPPORTED",
        )
        self.assertEqual(
            outcomes["rsu_english"].failure_code,
            "RULE_UNIT_UNKNOWN",
        )

    def test_v5_accepts_evidence_from_open_member_in_same_context(
        self,
    ) -> None:
        lines = [
            "第十三条 英语专业要求",
            "（1）英语专业只招收英语语种考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = (
            _unit(
                "rsu_english_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_english",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )

        class SameContextEvidenceModel:
            def extract_units(self, request):
                outputs = []
                for unit in request.units:
                    if unit.unit_id != "rsu_english":
                        outputs.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "条款标题。",
                            }
                        )
                        continue
                    outputs.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": "english-only",
                                    "rule_type": "SUBJECT_REQUIREMENT",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "major_scope_items": [
                                        {
                                            "relation": "DIRECT",
                                            "source_name": "英语",
                                            "evidence": [
                                                {
                                                    "source_unit_id": (
                                                        "rsu_english"
                                                    ),
                                                    "quote": lines[1],
                                                }
                                            ],
                                        }
                                    ],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["英语"],
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_RESTRICTED"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": (
                                                "rsu_english_title"
                                            ),
                                            "quote": lines[0],
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": (
                                                "rsu_english"
                                            ),
                                            "quote": lines[1],
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            ],
                            "advisories": [],
                            "review_note": "同条款证据。",
                        }
                    )
                return {"units": outputs}

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                SameContextEvidenceModel(),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        english = [
            candidate
            for candidate in result.candidates
            if candidate.get("source_unit_id") == "rsu_english"
        ]
        self.assertEqual(len(english), 1)

    def test_v4_request_keeps_existing_unit_batch_contract(self) -> None:
        lines = [
            "第十三条 专业要求",
            "（1）仅招收填报英语专业志愿的考生。",
            "（2）英语专业只招收英语语种考生。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 专业要求"
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_locked",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
            _unit(
                "rsu_open",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_clause_13",
                section=section,
                unit_type="ITEM",
            ),
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            extraction_version="source-unit-v4",
            prompt_version="v13",
            schema_key="m8_rule_extract_units_v8",
        )

        result = resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(model.requests[0].clause_contexts, ())
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_title", "rsu_open"],
        )

    def test_v5_reextraction_fails_closed_until_context_reextract_ticket(
        self,
    ) -> None:
        text = "第十三条 英语专业要求\n（1）英语专业只招收英语语种考生。"
        units = (
            _unit(
                "rsu_title",
                "第十三条 英语专业要求",
                start=0,
                clause_group_id="rsg_clause_13",
                section="九、录取原则",
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_open",
                "（1）英语专业只招收英语语种考生。",
                start=12,
                clause_group_id="rsg_clause_13",
                section="九、录取原则",
                unit_type="ITEM",
            ),
        )
        model = ScriptedClauseContextModel()
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertIsNotNone(result.failure)
        self.assertEqual(
            result.failure.code,
            "RULE_SOURCE_UNIT_CONTEXT_REEXTRACTION_UNSUPPORTED",
        )
        self.assertEqual(model.requests, [])

    def test_v5_rejects_mismatched_context_prompt_and_schema(
        self,
    ) -> None:
        text = "第十三条 专业说明。"
        units = (
            _unit(
                "rsu_only",
                text,
                start=0,
                clause_group_id="rsg_clause_13",
                section="九、录取原则",
                unit_type="ARTICLE",
            ),
        )
        for prompt_version, schema_key in (
            ("v13", "m8_rule_extract_units_v9"),
            ("v14", "m8_rule_extract_units_v8"),
        ):
            with self.subTest(
                prompt_version=prompt_version,
                schema_key=schema_key,
            ):
                model = ScriptedClauseContextModel()
                request = _request_for_units(
                    text,
                    units,
                    model,
                    prompt_version=prompt_version,
                    schema_key=schema_key,
                )
                with self.assertRaisesRegex(
                    ValueError,
                    "SOURCE_UNIT_CONTEXT_CONTRACT_MISMATCH",
                ):
                    resolve_extraction_version(
                        "source-unit-v5"
                    ).extractor.extract(request)
                self.assertEqual(model.requests, [])


if __name__ == "__main__":
    unittest.main()
