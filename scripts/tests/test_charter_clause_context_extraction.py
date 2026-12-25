from __future__ import annotations

import hashlib
import threading
import unittest
from copy import deepcopy
from dataclasses import replace

from charter_rule_extraction import (
    CharterRuleExtractionExecutionContext,
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    DETERMINISTIC_CLAUSE_CONTEXT_LEAD_IN_DISPOSITION_SOURCE,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    RuleModelClauseContextInput,
    RuleModelClauseContextMemberInput,
    RuleModelSchemaRejected,
    resolve_extraction_version,
)
from charter_clause_context import build_clause_contexts
from charter_rule_checkpoint import (
    RuleExtractionCheckpointConflict,
    RuleExtractionCheckpointPlanMismatch,
)
from charter_rule_prefilter import (
    PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
)
from charter_rule_source_units import (
    inventory_hard_cues,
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


def _units_from_lines(
    lines: list[str],
    group_ids: list[str],
    section: str,
    *,
    unit_types: list[str] | None = None,
) -> tuple[RuleSourceUnit, ...]:
    units = []
    start = 0
    for index, (line, group_id) in enumerate(zip(lines, group_ids)):
        unit_type = (
            unit_types[index]
            if unit_types is not None
            else ("ARTICLE" if index == 0 else "ITEM")
        )
        units.append(
            _unit(
                f"rsu_{index + 1}",
                line,
                start=start,
                clause_group_id=group_id,
                section=section,
                unit_type=unit_type,
            )
        )
        start += len(line) + 1
    return tuple(units)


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


class NoCallClauseContextModel:
    def extract_units(self, request):
        raise AssertionError(
            "resumed fallback batch must not call the model"
        )


class ScriptedContextPrefilterModel:
    def __init__(self, response_factory):
        self.response_factory = response_factory
        self.requests = []

    def prefilter_units(self, request):
        self.requests.append(request)
        return self.response_factory(request)


class FailingContextPrefilterModel:
    def __init__(self):
        self.requests = []

    def prefilter_units(self, request):
        self.requests.append(request)
        raise ValueError("prefilter unavailable")


def context_route_response(route: str, confidence: float = 0.99):
    return lambda request: {
        "contexts": [
            {
                "context_id": context.context_id,
                "route": route,
                "confidence": confidence,
                "reason_code": (
                    "NO_ELIGIBILITY_CONTENT"
                    if route == "SAFE_SKIP"
                    else "ELIGIBILITY_CONTENT"
                ),
            }
            for context in request.clause_contexts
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
    clause_context_max_input_chars: int = 12000,
    batch_concurrency: int = 1,
    execution=None,
    prefilter_mode: str = "DISABLED",
    prefilter_model=None,
    prefilter_prompt_version: str = "v5",
    prefilter_schema_version: str = "v2",
    prefilter_attestation_id: str = "",
    prefilter_max_units_per_request: int = 12,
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
            clause_context_max_input_chars=(
                clause_context_max_input_chars
            ),
            batch_concurrency=batch_concurrency,
            prompt_key="m8_rule_extract_units",
            prompt_version=prompt_version,
            schema_key=schema_key,
            schema_version="v1",
            prefilter_mode=prefilter_mode,
            prefilter_prompt_version=prefilter_prompt_version,
            prefilter_schema_version=prefilter_schema_version,
            prefilter_attestation_id=prefilter_attestation_id,
            prefilter_max_units_per_request=(
                prefilter_max_units_per_request
            ),
        ),
        rule_model=model,
        prefilter_model=prefilter_model,
        source_units=RuleSourceUnitSet(
            revision_id="revision-clause-context",
            unitization_version="source-units-v5",
            units=units,
        ),
        hard_cue_inventory=inventory_hard_cues(units),
        execution=execution,
    )


def _frozen_clause_context(
    text: str,
    units: tuple[RuleSourceUnit, ...],
    *,
    grouping_version: str = "complete-clause-context-v2",
) -> RuleModelClauseContextInput:
    context = build_clause_contexts(
        revision_id="revision-clause-context",
        full_text=text,
        units=units,
        grouping_version=grouping_version,
    )[0]
    units_by_id = {unit.unit_id: unit for unit in units}
    return RuleModelClauseContextInput(
        context_id=context.context_id,
        grouping_version=context.grouping_version,
        grouping_basis=context.grouping_basis,
        section_path=context.source_section,
        start=context.start,
        end=context.end,
        text=context.text,
        text_sha256=context.text_sha256,
        lead_unit_id=context.lead_unit_id,
        members=tuple(
            RuleModelClauseContextMemberInput(
                unit_id=member.unit_id,
                state="OPEN",
                start=member.start,
                end=member.end,
                relative_start=member.relative_start,
                relative_end=member.relative_end,
                unit_type=member.unit_type,
                unit_role=member.unit_role,
                text=units_by_id[member.unit_id].text,
                text_sha256=units_by_id[
                    member.unit_id
                ].text_sha256,
            )
            for member in context.members
        ),
    )


def _subject_rule_unit_result(
    unit: RuleSourceUnit,
    *,
    rule_key: str,
    major_names: list[str],
    scope_items: list[dict],
    review_note: str,
) -> dict:
    return {
        "unit_id": unit.unit_id,
        "disposition": "RULE",
        "rules": [
            {
                "rule_key": rule_key,
                "rule_type": "SUBJECT_REQUIREMENT",
                "scope_basis": "NAMED_MAJORS",
                "major_names": major_names,
                "major_scope_items": [
                    {
                        **item,
                        "evidence": [
                            {
                                "source_unit_id": unit.unit_id,
                                "quote": unit.text,
                                "role": "MAJOR_SCOPE",
                            }
                        ],
                    }
                    for item in scope_items
                ],
                "required_profile_fields": ["foreign_language"],
                "requirement": {
                    "kind": "ALLOWED_VALUES",
                    "field": "foreign_language",
                    "values": ["英语"],
                },
                "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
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
        "review_note": review_note,
    }


def _subject_reference_fixture():
    lines = (
        "（二）外语语种要求",
        "1.英语专业限招英语语种考生。",
        "2.商务英语专业执行上述第 1 条所列专业语种要求；"
        "除翻译专业外。",
    )
    parent = "十、录取要求 > （二）外语语种要求"
    units = []
    cursor = 0
    for index, line in enumerate(lines):
        units.append(
            _unit(
                (
                    "rsu_subject_parent"
                    if index == 0
                    else "rsu_subject_base"
                    if index == 1
                    else "rsu_subject_dependent"
                ),
                line,
                start=cursor,
                clause_group_id=f"rsg_subject_{index}",
                section=(
                    parent
                    if index == 0
                    else f"{parent} > {index}."
                ),
                unit_type=(
                    "PARAGRAPH" if index == 0 else "ARTICLE"
                ),
            )
        )
        cursor += len(line) + 1
    return "\n".join(lines), tuple(units)


def _frozen_subject_base_candidate(text, units):
    parent, base, dependent = units

    class BaseOnlyModel:
        def extract_units(self, request):
            results = []
            for unit in request.units:
                if unit.unit_id == base.unit_id:
                    results.append(
                        _subject_rule_unit_result(
                            unit,
                            rule_key="frozen-subject-base",
                            major_names=["英语"],
                            scope_items=[
                                {
                                    "relation": "DIRECT",
                                    "source_name": "英语",
                                }
                            ],
                            review_note="冻结上下文的已审核兄弟规则。",
                        )
                    )
                    continue
                results.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "advisories": [],
                        "review_note": (
                            "父标题。"
                            if unit.unit_id == parent.unit_id
                            else "等待重抽。"
                        ),
                    }
                )
            return {"units": results}

    result = resolve_extraction_version(
        "source-unit-v6"
    ).extractor.extract(
        _request_for_units(
            text,
            units,
            BaseOnlyModel(),
            extraction_version="source-unit-v6",
            prompt_version="v15",
        )
    )
    if not result.succeeded:
        raise AssertionError(result.failure)
    candidate = next(
        item
        for item in result.candidates
        if item["normalized_rule"]["rule_key"]
        == "frozen-subject-base"
    )
    return deepcopy(candidate)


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
    def test_v6_groups_parent_heading_with_continuous_numbered_items(
        self,
    ) -> None:
        lines = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业：化学类、"
            "生物科学类；应用心理学、学前教育、特殊教育、体育教育等专业。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括美术学、绘画、"
            "地理科学等专业。",
            "3.不能准确识别红、黄、绿、兰、紫各种颜色中任何一种"
            "颜色的导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括投资学等专业。",
        )
        parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        text = "\n".join(lines)
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_parent_child_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_parent_child_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        model = ScriptedClauseContextModel()

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                max_units_per_request=2,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        request = model.requests[0]
        self.assertEqual(len(request.clause_contexts), 1)
        context = request.clause_contexts[0]
        self.assertEqual(
            context.grouping_version,
            "complete-clause-context-v3",
        )
        self.assertEqual(context.grouping_basis, "PARENT_CHILD_ITEMS")
        self.assertEqual(
            [member.unit_id for member in context.members],
            [unit.unit_id for unit in units],
        )
        self.assertEqual(
            [unit.unit_id for unit in request.units],
            [unit.unit_id for unit in units],
        )
        self.assertTrue(
            all(
                member.state == "OPEN"
                for member in context.members
            )
        )
        replay_model = ScriptedClauseContextModel()
        replay = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                replay_model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                max_units_per_request=2,
            )
        )
        self.assertTrue(replay.succeeded, replay.failure)
        self.assertEqual(
            replay_model.requests[0].clause_contexts[0].context_id,
            context.context_id,
        )

    def test_v6_keeps_sibling_parent_contexts_separate_under_chapter(
        self,
    ) -> None:
        chapter = "十、考生体检要求"
        first_parent = (
            "十、考生体检要求 > "
            "（一）患有下列疾病者，学校不予录取"
        )
        second_parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        specs = (
            (
                "rsu_chapter",
                chapter,
                chapter,
                "rsg_chapter",
                "PARAGRAPH",
            ),
            (
                "rsu_first_parent",
                "（一）患有下列疾病者，学校不予录取",
                first_parent,
                "rsg_first_parent",
                "PARAGRAPH",
            ),
            (
                "rsu_first_one",
                "1.严重心脏病。",
                f"{first_parent} > 1.",
                "rsg_first_one",
                "ARTICLE",
            ),
            (
                "rsu_first_two",
                "2.结核病除下列情况外不予录取。",
                f"{first_parent} > 2.",
                "rsg_first_two",
                "ARTICLE",
            ),
            (
                "rsu_first_two_nested",
                "（1）淋巴腺结核已临床治愈无症状者。",
                f"{first_parent} > 2.",
                "rsg_first_two",
                "ARTICLE",
            ),
            (
                "rsu_second_parent",
                "（二）患有下列疾病者，学校有关专业不予录取",
                second_parent,
                "rsg_second_parent",
                "PARAGRAPH",
            ),
            (
                "rsu_second_one",
                "1.轻度色觉异常不能录取化学类。",
                f"{second_parent} > 1.",
                "rsg_second_one",
                "ARTICLE",
            ),
            (
                "rsu_second_two",
                "2.色盲不能录取化学类。",
                f"{second_parent} > 2.",
                "rsg_second_two",
                "ARTICLE",
            ),
        )
        units = []
        cursor = 0
        for unit_id, text, section, group_id, unit_type in specs:
            units.append(
                _unit(
                    unit_id,
                    text,
                    start=cursor,
                    clause_group_id=group_id,
                    section=section,
                    unit_type=unit_type,
                )
            )
            cursor += len(text) + 1
        model = ScriptedClauseContextModel()

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(spec[1] for spec in specs),
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        contexts_by_lead = {
            context.lead_unit_id: context
            for context in model.requests[0].clause_contexts
        }
        self.assertEqual(
            [
                member.unit_id
                for member in contexts_by_lead[
                    "rsu_first_parent"
                ].members
            ],
            [
                "rsu_first_parent",
                "rsu_first_one",
                "rsu_first_two",
                "rsu_first_two_nested",
            ],
        )
        self.assertEqual(
            [
                member.unit_id
                for member in contexts_by_lead[
                    "rsu_second_parent"
                ].members
            ],
            [
                "rsu_second_parent",
                "rsu_second_one",
                "rsu_second_two",
            ],
        )
        self.assertNotIn(
            "rsu_chapter",
            {
                member.unit_id
                for context in contexts_by_lead.values()
                if context.grouping_basis
                == "PARENT_CHILD_ITEMS"
                for member in context.members
            },
        )
        self.assertCountEqual(
            [
                member.unit_id
                for context in model.requests[0].clause_contexts
                for member in context.members
            ],
            [unit.unit_id for unit in units],
        )

    def test_v6_includes_independent_nested_items_and_continuations(
        self,
    ) -> None:
        parent = "十、考生体检要求 > （二）患有下列疾病者"
        specifications = (
            (
                "rsu_nested_item_one",
                "1.色弱不能录取化学类。",
                f"{parent} > 1.",
                "rsg_nested_item_one",
                "ARTICLE",
            ),
            (
                "rsu_nested_item_two",
                "2.色盲不能录取化学类。",
                f"{parent} > 2.",
                "rsg_nested_item_two",
                "ARTICLE",
            ),
            (
                "rsu_nested_child_one",
                "（1）美术学专业不予录取。",
                f"{parent} > 2. > （1）",
                "rsg_nested_child_one",
                "ITEM",
            ),
            (
                "rsu_nested_child_two",
                "（2）绘画专业不予录取。",
                f"{parent} > 2. > （2）",
                "rsg_nested_child_two",
                "ITEM",
            ),
            (
                "rsu_nested_continuation",
                "相关专业以当年招生计划为准。",
                f"{parent} > 2.",
                "rsg_nested_continuation",
                "PARAGRAPH",
            ),
            (
                "rsu_nested_item_three",
                "3.颜色识别异常不能录取投资学。",
                f"{parent} > 3.",
                "rsg_nested_item_three",
                "ARTICLE",
            ),
        )
        units = []
        cursor = 0
        for unit_id, text, section, group_id, unit_type in specifications:
            units.append(
                _unit(
                    unit_id,
                    text,
                    start=cursor,
                    clause_group_id=group_id,
                    section=section,
                    unit_type=unit_type,
                )
            )
            cursor += len(text) + 1
        model = ScriptedClauseContextModel()

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(item[1] for item in specifications),
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        contexts = model.requests[0].clause_contexts
        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0].grouping_basis, "PARENT_CHILD_ITEMS")
        self.assertEqual(
            [member.unit_id for member in contexts[0].members],
            [unit.unit_id for unit in units],
        )

    def test_v6_groups_parent_heading_with_single_numbered_child(
        self,
    ) -> None:
        parent = "十、考生体检要求 > （二）患有下列疾病者"
        text = "（二）患有下列疾病者\n1.色弱不能录取化学类。"
        units = (
            _unit(
                "rsu_single_parent",
                "（二）患有下列疾病者",
                start=0,
                clause_group_id="rsg_single_parent",
                section=parent,
                unit_type="PARAGRAPH",
            ),
            _unit(
                "rsu_single_child",
                "1.色弱不能录取化学类。",
                start=len("（二）患有下列疾病者\n"),
                clause_group_id="rsg_single_child",
                section=f"{parent} > 1.",
                unit_type="ARTICLE",
            ),
        )

        contexts = build_clause_contexts(
            revision_id="revision-single-child",
            full_text=text,
            units=units,
            grouping_version="complete-clause-context-v3",
        )

        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0].grouping_basis, "PARENT_CHILD_ITEMS")
        self.assertEqual(
            [member.unit_id for member in contexts[0].members],
            ["rsu_single_parent", "rsu_single_child"],
        )

    def test_v6_color_rules_share_context_and_close_inherited_scopes(
        self,
    ) -> None:
        lines = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "化学类、生物科学类；应用心理学、学前教育、特殊教育、"
            "体育教育等专业。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括美术学、绘画、"
            "地理科学等专业。",
            "3.不能准确识别红、黄、绿、兰、紫各种颜色中任何一种"
            "颜色的导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括投资学等专业。不能准确在显示器上识别红、黄、绿、"
            "兰、紫各颜色中任何一种颜色的数码、字母者不能录取到"
            "计算机科学与技术等专业。",
        )
        parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_color_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_color_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1

        class UnsupportedColorModel:
            def __init__(self) -> None:
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": (
                                "NOT_RELEVANT"
                                if unit.unit_id == "rsu_color_0"
                                else "UNSUPPORTED"
                            ),
                            "rules": [],
                            "advisories": [],
                            "review_note": (
                                "父标题无独立规则。"
                                if unit.unit_id == "rsu_color_0"
                                else "模型认为画像字段无法表达颜色识别条件。"
                            ),
                        }
                        for unit in request.units
                    ]
                }

        model = UnsupportedColorModel()
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-v6-color-closure",
            model_id="deepseek-flash",
            checkpoint_store=store,
        )
        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                execution=execution,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        context = model.requests[0].clause_contexts[0]
        self.assertEqual(
            context.grouping_version,
            "complete-clause-context-v3",
        )
        self.assertEqual(
            [member.unit_id for member in context.members],
            [unit.unit_id for unit in units],
        )

        rules_by_value = {}
        for candidate in result.candidates:
            expression = (
                candidate.get("normalized_rule") or {}
            ).get("expression") or {}
            value = str(expression.get("value") or "")
            if value:
                rules_by_value.setdefault(value, []).append(candidate)
        self.assertEqual(
            set(rules_by_value),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        self.assertTrue(
            all(len(items) == 1 for items in rules_by_value.values())
        )
        weak = rules_by_value["COLOR_WEAK"][0]
        blind = rules_by_value["COLOR_BLIND"][0]
        impaired = rules_by_value["IMPAIRED"][0]
        self.assertEqual(weak["source_unit_id"], "rsu_color_1")
        self.assertEqual(blind["source_unit_id"], "rsu_color_2")
        self.assertEqual(impaired["source_unit_id"], "rsu_color_3")

        weak_rule = weak["normalized_rule"]
        blind_rule = blind["normalized_rule"]
        impaired_rule = impaired["normalized_rule"]
        weak_names = {
            "化学类",
            "生物科学类",
            "应用心理学",
            "学前教育",
            "特殊教育",
            "体育教育",
        }
        self.assertEqual(set(weak_rule["major_names"]), weak_names)
        self.assertEqual(
            set(blind_rule["major_names"]),
            weak_names | {"地理科学"},
        )
        self.assertEqual(
            set(impaired_rule["major_names"]),
            weak_names
            | {"地理科学", "投资学", "计算机科学与技术"},
        )
        impaired_items = {
            item["source_name"]: item
            for item in impaired_rule["major_scope_items"]
        }
        self.assertEqual(
            impaired_items["化学类"]["relation"],
            "INHERITED",
        )
        self.assertEqual(
            impaired_items["化学类"]["resolved_rule_keys"],
            [weak_rule["rule_key"]],
        )
        self.assertEqual(
            impaired_items["地理科学"]["resolved_rule_keys"],
            [blind_rule["rule_key"]],
        )
        self.assertEqual(
            impaired_items["投资学"]["relation"],
            "DIRECT",
        )

        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        for unit_id in (
            "rsu_color_1",
            "rsu_color_2",
            "rsu_color_3",
        ):
            outcome = outcomes[unit_id]
            self.assertEqual(outcome.disposition, "RULE")
            self.assertEqual(
                outcome.disposition_source,
                "deterministic-physical-rule-v1",
            )
            self.assertTrue(
                any(
                    event.get("kind")
                    == "DETERMINISTIC_PHYSICAL_RULE_RECOVERY"
                    and event.get("model_disposition")
                    == "UNSUPPORTED"
                    for event in outcome.normalization_events
                )
            )

        checkpoints = store.load_batch(execution.batch_id)
        raw_outcomes = {
            item["unit_id"]: item
            for checkpoint in checkpoints
            for item in checkpoint.outcomes
        }
        self.assertEqual(
            raw_outcomes["rsu_color_3"]["disposition"],
            "UNSUPPORTED",
        )
        self.assertEqual(
            raw_outcomes["rsu_color_3"]["failure_code"],
            "RULE_MODEL_UNSUPPORTED",
        )

    def test_v6_well_formed_color_model_and_deterministic_scope_agree(
        self,
    ) -> None:
        lines = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "化学类、生物科学类；应用心理学、学前教育、特殊教育、"
            "体育教育等专业。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括美术学、绘画、"
            "地理科学等专业。",
            "3.不能准确识别红、黄、绿、兰、紫各种颜色中任何一种"
            "颜色的导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括投资学等专业。不能准确在显示器上识别红、黄、绿、"
            "兰、紫各颜色中任何一种颜色的数码、字母者不能录取到"
            "计算机科学与技术等专业。",
        )
        parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_color_model_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_color_model_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1

        weak_names = [
            "化学类",
            "生物科学类",
            "应用心理学",
            "学前教育",
            "特殊教育",
            "体育教育",
        ]

        def physical_rule(
            unit,
            *,
            rule_key,
            value,
            reason_code,
            items,
        ):
            field = (
                "physical_exam.color_discrimination"
                if value == "IMPAIRED"
                else "physical_exam.color_vision"
            )
            return {
                "unit_id": unit.unit_id,
                "disposition": "RULE",
                "rules": [
                    {
                        "rule_key": rule_key,
                        "rule_type": "PHYSICAL_RESTRICTION",
                        "scope_basis": "NAMED_MAJORS",
                        "major_names": [
                            name
                            for _relation, name, _reference in items
                        ],
                        "major_scope_items": [
                            {
                                "relation": relation,
                                "source_name": name,
                                **(
                                    {"inherits_from": reference}
                                    if reference
                                    else {}
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    }
                                ],
                            }
                            for relation, name, reference in items
                        ],
                        "required_profile_fields": [field],
                        "requirement": {
                            "kind": "FORBIDDEN_VALUES",
                            "field": field,
                            "values": [value],
                        },
                        "reason_code": reason_code,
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
                "review_note": "模型正确返回颜色规则与继承关系。",
            }

        class CorrectColorModel:
            def extract_units(self, request):
                results = []
                for unit in request.units:
                    if unit.unit_id.endswith("_0"):
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                    elif unit.unit_id.endswith("_1"):
                        results.append(
                            physical_rule(
                                unit,
                                rule_key="model-color-weak",
                                value="COLOR_WEAK",
                                reason_code=(
                                    "COLOR_WEAK_RESTRICTED_MAJOR"
                                ),
                                items=[
                                    ("DIRECT", name, "")
                                    for name in weak_names
                                ],
                            )
                        )
                    elif unit.unit_id.endswith("_2"):
                        results.append(
                            physical_rule(
                                unit,
                                rule_key="model-color-blind",
                                value="COLOR_BLIND",
                                reason_code=(
                                    "COLOR_BLIND_RESTRICTED_MAJOR"
                                ),
                                items=[
                                    (
                                        "INHERITED",
                                        name,
                                        "同轻度色觉异常列出专业",
                                    )
                                    for name in weak_names
                                ]
                                + [
                                    ("DIRECT", name, "")
                                    for name in (
                                        "美术学",
                                        "绘画",
                                        "地理科学",
                                    )
                                ],
                            )
                        )
                    else:
                        inherited = [
                            (
                                "INHERITED",
                                name,
                                (
                                    "同轻度色觉异常、"
                                    "色觉异常II度两类列出专业"
                                ),
                            )
                            for name in (
                                *weak_names,
                                "美术学",
                                "绘画",
                                "地理科学",
                            )
                        ]
                        results.append(
                            physical_rule(
                                unit,
                                rule_key="model-color-discrimination",
                                value="IMPAIRED",
                                reason_code=(
                                    "COLOR_DISCRIMINATION_"
                                    "RESTRICTED_MAJOR"
                                ),
                                items=inherited
                                + [
                                    ("DIRECT", "投资学", ""),
                                    (
                                        "DIRECT",
                                        "计算机科学与技术",
                                        "",
                                    ),
                                ],
                            )
                        )
                return {"units": results}

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                tuple(units),
                CorrectColorModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 3)
        by_value = {
            candidate["normalized_rule"]["expression"]["value"]:
            candidate
            for candidate in result.candidates
        }
        self.assertEqual(
            set(by_value),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        for candidate in by_value.values():
            self.assertEqual(candidate["compile_status"], "VALID")
            self.assertFalse(candidate["requires_manual_review"])
        blind = by_value["COLOR_BLIND"]["normalized_rule"]
        impaired = by_value["IMPAIRED"]["normalized_rule"]
        self.assertEqual(
            set(blind["major_names"]),
            set(weak_names) | {"地理科学"},
        )
        self.assertEqual(
            set(impaired["major_names"]),
            set(weak_names)
            | {"地理科学", "投资学", "计算机科学与技术"},
        )
        by_name = {
            item["source_name"]: item
            for item in impaired["major_scope_items"]
        }
        self.assertEqual(
            by_name["化学类"]["resolved_rule_keys"],
            ["charter_color_weak_1001_2025"],
        )
        self.assertEqual(
            by_name["地理科学"]["resolved_rule_keys"],
            ["charter_color_blind_1001_2025"],
        )
        self.assertTrue(
            all(
                event.get("kind")
                != "DETERMINISTIC_PHYSICAL_RULE_RECOVERY"
                for outcome in result.unit_outcomes
                for event in outcome.normalization_events
            )
        )

    def test_v6_color_inheritance_stays_unique_with_plan_rows(
        self,
    ) -> None:
        lines = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "化学类、生物科学类；应用心理学、学前教育、"
            "特殊教育、体育教育等专业。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括美术学、绘画、"
            "地理科学等专业。",
            "3.不能准确识别红、黄、绿、兰、紫各种颜色中任何一种"
            "颜色的导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括投资学等专业。",
        )
        parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_color_plan_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_color_plan_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        units = tuple(units)

        class UnsupportedColorModel:
            def extract_units(self, request):
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": (
                                "NOT_RELEVANT"
                                if unit.unit_id
                                == "rsu_color_plan_0"
                                else "UNSUPPORTED"
                            ),
                            "rules": [],
                            "advisories": [],
                            "review_note": "由确定性体检规则恢复。",
                        }
                        for unit in request.units
                    ]
                }

        plan_rows = []
        for category, rows in (
            (
                "历史类",
                (
                    ("1", "化学类"),
                    ("3", "地理科学"),
                    ("5", "投资学"),
                ),
            ),
            (
                "物理类",
                (
                    ("2", "化学类"),
                    ("4", "地理科学"),
                    ("6", "投资学"),
                ),
            ),
        ):
            for code, name in rows:
                plan_rows.append(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": category,
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": code,
                        "major_name": name,
                        "major_note": "",
                    }
                )
        request = _request_for_units(
            "\n".join(lines),
            units,
            UnsupportedColorModel(),
            extraction_version="source-unit-v6",
            prompt_version="v15",
        )
        request = replace(
            request,
            plan=EnrollmentPlanSnapshot(
                rows=tuple(plan_rows),
                province_adapter=None,
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        by_value = {}
        for candidate in result.candidates:
            rule = candidate["normalized_rule"]
            expression = rule.get("expression") or {}
            value = str(expression.get("value") or "")
            if value:
                by_value.setdefault(value, []).append(candidate)
        self.assertEqual(
            {key: len(value) for key, value in by_value.items()},
            {
                "COLOR_WEAK": 1,
                "COLOR_BLIND": 1,
                "IMPAIRED": 1,
            },
            {
                key: [
                    candidate["normalized_rule"]["rule_key"]
                    for candidate in value
                ]
                for key, value in by_value.items()
            },
        )
        for candidates in by_value.values():
            self.assertEqual(candidates[0]["compile_status"], "VALID")
        weak_key = by_value["COLOR_WEAK"][0]["normalized_rule"][
            "rule_key"
        ]
        blind_key = by_value["COLOR_BLIND"][0]["normalized_rule"][
            "rule_key"
        ]
        self.assertEqual(weak_key, "charter_color_weak_1001_2025")
        self.assertEqual(blind_key, "charter_color_blind_1001_2025")
        impaired = by_value["IMPAIRED"][0]["normalized_rule"]
        by_name = {
            item["source_name"]: item
            for item in impaired["major_scope_items"]
        }
        self.assertEqual(
            set(by_name["化学类"]["resolved_rule_keys"]),
            {weak_key},
        )
        self.assertEqual(
            set(by_name["地理科学"]["resolved_rule_keys"]),
            {blind_key},
        )

    def test_v6_closes_explicit_reference_to_final_sibling_scope(
        self,
    ) -> None:
        lines = (
            "（二）外语语种要求",
            "1.英语专业限招英语语种考生。",
            "2.商务英语专业也执行上述第 1 条所列专业语种要求。",
        )
        parent = "十、录取要求 > （二）外语语种要求"
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    (
                        "rsu_parent"
                        if index == 0
                        else "rsu_base"
                        if index == 1
                        else "rsu_dependent"
                    ),
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_scope_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1

        def model_rule(unit, rule_key, major_name):
            return {
                "unit_id": unit.unit_id,
                "disposition": "RULE",
                "rules": [
                    {
                        "rule_key": rule_key,
                        "rule_type": "SUBJECT_REQUIREMENT",
                        "scope_basis": "NAMED_MAJORS",
                        "major_names": [major_name],
                        "major_scope_items": [
                            {
                                "relation": "DIRECT",
                                "source_name": major_name,
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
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
                        "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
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
                "review_note": "模型只列出了本条直接专业。",
            }

        class ExplicitReferenceModel:
            def extract_units(self, request):
                results = []
                for unit in request.units:
                    if unit.unit_id == "rsu_parent":
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                    elif unit.unit_id == "rsu_base":
                        results.append(
                            model_rule(
                                unit,
                                "base-english-only",
                                "英语",
                            )
                        )
                    else:
                        results.append(
                            model_rule(
                                unit,
                                "business-english-inherited",
                                "商务英语",
                            )
                        )
                return {"units": results}

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                tuple(units),
                ExplicitReferenceModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        rules_by_key = {
            candidate["normalized_rule"]["rule_key"]: candidate
            for candidate in result.candidates
        }
        base = rules_by_key["base-english-only"]["normalized_rule"]
        dependent = rules_by_key[
            "business-english-inherited"
        ]["normalized_rule"]
        self.assertEqual(base["major_names"], ["英语"])
        self.assertEqual(
            set(dependent["major_names"]),
            {"英语", "商务英语"},
        )
        inherited = next(
            item
            for item in dependent["major_scope_items"]
            if item["source_name"] == "英语"
        )
        direct = next(
            item
            for item in dependent["major_scope_items"]
            if item["source_name"] == "商务英语"
        )
        self.assertEqual(direct["relation"], "DIRECT")
        self.assertEqual(inherited["relation"], "INHERITED")
        self.assertEqual(inherited["proposer"], "DETERMINISTIC")
        self.assertEqual(
            inherited["resolved_rule_keys"],
            ["base-english-only"],
        )
        self.assertIn(
            inherited["inherits_from"],
            {"上述第 1 条所列专业", "前述"},
        )
        self.assertTrue(
            any(
                evidence.get("source_unit_id") == "rsu_dependent"
                and evidence.get("quote")
                == inherited["inherits_from"]
                for evidence in inherited["evidence"]
            )
        )

    def test_v6_keeps_well_formed_model_inheritance_without_duplicates(
        self,
    ) -> None:
        text, units = _subject_reference_fixture()
        parent, base, dependent = units

        class CorrectInheritanceModel:
            def extract_units(self, request):
                results = []
                for unit in request.units:
                    if unit.unit_id == parent.unit_id:
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                    elif unit.unit_id == base.unit_id:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="model-base-english",
                                major_names=["英语"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "英语",
                                    }
                                ],
                                review_note="模型列出直接专业。",
                            )
                        )
                    else:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="model-inherited-business",
                                major_names=["英语", "商务英语"],
                                scope_items=[
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "英语",
                                        "inherits_from": "上述第 1 条所列专业",
                                    },
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "商务英语",
                                    },
                                    {
                                        "relation": "EXCLUDED",
                                        "source_name": "翻译",
                                    },
                                ],
                                review_note="模型返回直接与继承范围。",
                            )
                        )
                return {"units": results}

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                CorrectInheritanceModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        dependent = next(
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["rule_key"]
            == "model-inherited-business"
        )
        dependent_rule = dependent["normalized_rule"]
        self.assertEqual(dependent["compile_status"], "VALID")
        self.assertFalse(dependent["requires_manual_review"])
        self.assertEqual(
            set(dependent_rule["major_names"]),
            {"英语", "商务英语"},
        )
        self.assertEqual(len(dependent_rule["major_scope_items"]), 3)
        inherited = next(
            item
            for item in dependent_rule["major_scope_items"]
            if item["source_name"] == "英语"
        )
        excluded = next(
            item
            for item in dependent_rule["major_scope_items"]
            if item["source_name"] == "翻译"
        )
        self.assertEqual(inherited["relation"], "INHERITED")
        self.assertEqual(inherited["proposer"], "HYBRID")
        self.assertEqual(
            inherited["resolved_rule_keys"],
            ["model-base-english"],
        )
        self.assertTrue(
            any(
                evidence.get("source_unit_id")
                == dependent["source_unit_id"]
                and evidence.get("quote") == "上述第 1 条所列专业"
                for evidence in inherited["evidence"]
            )
        )
        self.assertTrue(
            any(
                evidence.get("source_unit_id")
                == dependent["source_unit_id"]
                and evidence.get("quote") == "上述第 1 条所列专业"
                for evidence in dependent_rule["evidence"]
            )
        )
        self.assertEqual(excluded["relation"], "EXCLUDED")
        self.assertEqual(excluded["proposer"], "LLM")
        self.assertTrue(excluded["evidence"])
        self.assertNotIn("翻译", dependent_rule["major_names"])

    def test_v6_rejects_model_inheritance_not_backed_by_its_reference(
        self,
    ) -> None:
        lines = (
            "（二）外语语种要求",
            "1.英语专业限招英语语种考生。",
            "2.商务英语专业执行上述第 1 条所列专业语种要求。",
            "3.翻译专业限招英语语种考生。",
        )
        parent = "十、录取要求 > （二）外语语种要求"
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_wrong_reference_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_wrong_reference_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        units = tuple(units)

        class WrongInheritanceModel:
            def extract_units(self, request):
                results = []
                for unit in request.units:
                    index = int(unit.unit_id.rsplit("_", 1)[-1])
                    if index == 0:
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                    elif index == 1:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="wrong-reference-base",
                                major_names=["英语"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "英语",
                                    }
                                ],
                                review_note="直接专业。",
                            )
                        )
                    elif index == 2:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="wrong-reference-dependent",
                                major_names=["翻译", "商务英语"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "商务英语",
                                    },
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "翻译",
                                        "inherits_from": "上述第 1 条所列专业",
                                    },
                                ],
                                review_note="错误地把翻译标为继承。",
                            )
                        )
                    else:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="wrong-reference-translation",
                                major_names=["翻译"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "翻译",
                                    }
                                ],
                                review_note="翻译由本条直接规定。",
                            )
                        )
                return {"units": results}

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                units,
                WrongInheritanceModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        dependent = next(
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["rule_key"]
            == "wrong-reference-dependent"
        )
        self.assertEqual(dependent["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(dependent["requires_manual_review"])
        self.assertIn(
            "SCOPE_RELATION_CONFLICT",
            dependent["compile_reason"],
        )
        self.assertEqual(
            dependent["normalized_rule"]["major_names"],
            ["商务英语", "翻译"],
        )

    def test_v6_condition_reference_does_not_inherit_target_scope(
        self,
    ) -> None:
        lines = (
            "（二）外语语种要求",
            "1.英语专业限招英语语种考生。",
            "2.商务英语专业继续执行上述第 1 条要求。",
            "3.翻译专业限招英语语种考生。",
        )
        parent = "十、录取要求 > （二）外语语种要求"
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_condition_ref_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_condition_ref_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        units = tuple(units)

        class ConditionOnlyReferenceModel:
            def extract_units(self, request):
                results = []
                for unit in request.units:
                    index = int(unit.unit_id.rsplit("_", 1)[-1])
                    if index == 0:
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                    elif index == 1:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="condition-base-english",
                                major_names=["英语专业"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "英语专业",
                                    }
                                ],
                                review_note="英语语种规则。",
                            )
                        )
                    elif index == 2:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="condition-business-english",
                                major_names=["商务英语专业"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "商务英语专业",
                                    },
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "英语专业",
                                        "inherits_from": (
                                            "继续执行上述第 1 条要求"
                                        ),
                                    },
                                ],
                                review_note=(
                                    "模型误把条件继承写成专业范围继承。"
                                ),
                            )
                        )
                    else:
                        results.append(
                            _subject_rule_unit_result(
                                unit,
                                rule_key="condition-translation",
                                major_names=["翻译专业"],
                                scope_items=[
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "翻译专业",
                                    }
                                ],
                                review_note="翻译语种规则。",
                            )
                        )
                return {"units": results}

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                units,
                ConditionOnlyReferenceModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        outcome = next(
            item
            for item in result.unit_outcomes
            if item.unit_id == "rsu_condition_ref_2"
        )
        self.assertEqual(
            outcome.disposition,
            "RULE",
            outcome.failure_message,
        )
        self.assertEqual(len(outcome.rules), 1, outcome)
        self.assertEqual(
            outcome.rules[0]["rule_key"],
            "condition-business-english",
            outcome.rules,
        )
        dependent = next(
            (
                candidate
                for candidate in result.candidates
                if candidate["normalized_rule"]["rule_key"]
                == "condition-business-english"
            ),
            None,
        )
        self.assertIsNotNone(
            dependent,
            [
                candidate["normalized_rule"]
                for candidate in result.candidates
            ],
        )
        rule = dependent["normalized_rule"]
        self.assertEqual(dependent["compile_status"], "VALID")
        self.assertEqual(rule["major_names"], ["商务英语"])
        self.assertEqual(
            [
                item["relation"]
                for item in rule["major_scope_items"]
            ],
            ["DIRECT"],
        )
        self.assertTrue(
            any(
                event.get("kind")
                == "INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED"
                for event in outcome.normalization_events
            )
        )

    def test_v6_unresolved_and_cyclic_inheritance_need_review(
        self,
    ) -> None:
        def extract_with_direct_rules(
            lines: tuple[str, ...],
            rule_majors: tuple[tuple[str, str], ...],
        ):
            parent = "十、录取要求 > （二）外语语种要求"
            units = []
            cursor = 0
            for index, line in enumerate(lines):
                units.append(
                    _unit(
                        (
                            "rsu_parent"
                            if index == 0
                            else f"rsu_item_{index}"
                        ),
                        line,
                        start=cursor,
                        clause_group_id=f"rsg_edge_{index}",
                        section=(
                            parent
                            if index == 0
                            else f"{parent} > {index}."
                        ),
                        unit_type=(
                            "PARAGRAPH" if index == 0 else "ARTICLE"
                        ),
                    )
                )
                cursor += len(line) + 1

            class DirectScopeModel:
                def extract_units(self, request):
                    results = []
                    for unit in request.units:
                        if unit.unit_id == "rsu_parent":
                            results.append(
                                {
                                    "unit_id": unit.unit_id,
                                    "disposition": "NOT_RELEVANT",
                                    "rules": [],
                                    "advisories": [],
                                    "review_note": "父标题。",
                                }
                            )
                            continue
                        index = int(unit.unit_id.rsplit("_", 1)[-1])
                        rule_key, major_name = rule_majors[index - 1]
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "RULE",
                                "rules": [
                                    {
                                        "rule_key": rule_key,
                                        "rule_type": (
                                            "SUBJECT_REQUIREMENT"
                                        ),
                                        "scope_basis": "NAMED_MAJORS",
                                        "major_names": [major_name],
                                        "major_scope_items": [
                                            {
                                                "relation": "DIRECT",
                                                "source_name": major_name,
                                                "evidence": [
                                                    {
                                                        "source_unit_id": (
                                                            unit.unit_id
                                                        ),
                                                        "quote": unit.text,
                                                        "role": (
                                                            "MAJOR_SCOPE"
                                                        ),
                                                    }
                                                ],
                                            }
                                        ],
                                        "required_profile_fields": [
                                            "foreign_language"
                                        ],
                                        "requirement": {
                                            "kind": "ALLOWED_VALUES",
                                            "field": (
                                                "foreign_language"
                                            ),
                                            "values": ["英语"],
                                        },
                                        "reason_code": (
                                            "FOREIGN_LANGUAGE_MISMATCH"
                                        ),
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                                "role": "CONDITION",
                                            },
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                                "role": "MAJOR_SCOPE",
                                            },
                                        ],
                                    }
                                ],
                                "review_note": "模型只返回直接专业。",
                            }
                        )
                    return {"units": results}

            result = resolve_extraction_version(
                "source-unit-v6"
            ).extractor.extract(
                _request_for_units(
                    "\n".join(lines),
                    tuple(units),
                    DirectScopeModel(),
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                )
            )
            self.assertTrue(result.succeeded, result.failure)
            return {
                candidate["normalized_rule"]["rule_key"]: candidate
                for candidate in result.candidates
            }

        missing = extract_with_direct_rules(
            (
                "（二）外语语种要求",
                "1.英语专业限招英语语种考生，并执行上述第 9 条所列专业要求。",
                "2.商务英语专业限招英语语种考生。",
            ),
            (
                ("missing-target", "英语"),
                ("direct-business-english", "商务英语"),
            ),
        )
        self.assertEqual(
            missing["missing-target"]["compile_status"],
            "NEEDS_REVIEW",
        )
        self.assertTrue(
            missing["missing-target"]["requires_manual_review"]
        )
        self.assertIn(
            "INHERITED_TARGET_MISSING",
            missing["missing-target"]["compile_reason"],
        )

        cyclic = extract_with_direct_rules(
            (
                "（二）外语语种要求",
                "1.英语专业限招英语语种考生，并执行上述第 2 条所列专业要求。",
                "2.商务英语专业限招英语语种考生，并执行上述第 1 条所列专业要求。",
            ),
            (
                ("cycle-one", "英语"),
                ("cycle-two", "商务英语"),
            ),
        )
        for rule_key in ("cycle-one", "cycle-two"):
            self.assertEqual(
                cyclic[rule_key]["compile_status"],
                "NEEDS_REVIEW",
            )
            self.assertTrue(
                cyclic[rule_key]["requires_manual_review"]
            )
            self.assertIn(
                "INHERITANCE_CYCLE",
                cyclic[rule_key]["compile_reason"],
            )

    def test_v6_ambiguous_conflicting_and_cross_context_references_need_review(
        self,
    ) -> None:
        def extract_case(
            lines: tuple[str, ...],
            responses: dict[
                int,
                list[tuple[str, str, str]],
            ],
            *,
            parent: str,
        ):
            units = []
            cursor = 0
            for index, line in enumerate(lines):
                units.append(
                    _unit(
                        (
                            "rsu_parent"
                            if index == 0
                            else f"rsu_item_{index}"
                        ),
                        line,
                        start=cursor,
                        clause_group_id=f"rsg_case_{index}",
                        section=(
                            parent
                            if index == 0
                            else f"{parent} > {index}."
                        ),
                        unit_type=(
                            "PARAGRAPH" if index == 0 else "ARTICLE"
                        ),
                    )
                )
                cursor += len(line) + 1

            class MultiRuleModel:
                def extract_units(self, request):
                    result = []
                    for unit in request.units:
                        if unit.unit_id == "rsu_parent":
                            result.append(
                                {
                                    "unit_id": unit.unit_id,
                                    "disposition": "NOT_RELEVANT",
                                    "rules": [],
                                    "advisories": [],
                                    "review_note": "父标题。",
                                }
                            )
                            continue
                        index = int(unit.unit_id.rsplit("_", 1)[-1])
                        rules = []
                        for rule_key, major_name, relation in responses[
                            index
                        ]:
                            rules.append(
                                {
                                    "rule_key": rule_key,
                                    "rule_type": "SUBJECT_REQUIREMENT",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": [major_name],
                                    "major_scope_items": [
                                        {
                                            "relation": relation,
                                            "source_name": major_name,
                                            **(
                                                {"inherits_from": "上述第 1 条"}
                                                if relation == "INHERITED"
                                                else {}
                                            ),
                                            "evidence": [
                                                {
                                                    "source_unit_id": (
                                                        unit.unit_id
                                                    ),
                                                    "quote": unit.text,
                                                    "role": "MAJOR_SCOPE",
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
                                        "FOREIGN_LANGUAGE_MISMATCH"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": (
                                                unit.unit_id
                                            ),
                                            "quote": unit.text,
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": (
                                                unit.unit_id
                                            ),
                                            "quote": unit.text,
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            )
                        result.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "RULE",
                                "rules": rules,
                                "review_note": "模型返回直接规则。",
                            }
                        )
                    return {"units": result}

            extracted = resolve_extraction_version(
                "source-unit-v6"
            ).extractor.extract(
                _request_for_units(
                    "\n".join(lines),
                    tuple(units),
                    MultiRuleModel(),
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                )
            )
            self.assertTrue(extracted.succeeded, extracted.failure)
            return {
                candidate["normalized_rule"]["rule_key"]: candidate
                for candidate in extracted.candidates
            }

        ambiguous = extract_case(
            (
                "（二）外语语种要求",
                "1.英语、翻译专业限招英语语种考生。",
                "2.商务英语专业限招英语语种考生，并执行上述第 1 条所列专业要求。",
            ),
            {
                1: [
                    ("ambiguous-base-one", "英语", "DIRECT"),
                    ("ambiguous-base-two", "翻译", "DIRECT"),
                ],
                2: [
                    (
                        "ambiguous-dependent",
                        "商务英语",
                        "DIRECT",
                    )
                ],
            },
            parent="十、录取要求 > （二）外语语种要求",
        )
        self.assertEqual(
            ambiguous["ambiguous-dependent"]["compile_status"],
            "NEEDS_REVIEW",
        )
        self.assertIn(
            "INHERITED_TARGET_AMBIGUOUS",
            ambiguous["ambiguous-dependent"]["compile_reason"],
        )

        conflict = extract_case(
            (
                "（二）外语语种要求",
                "1.英语专业限招英语语种考生。",
                "2.英语、商务英语专业执行上述第 1 条所列专业语种要求。",
            ),
            {
                1: [("conflict-base", "英语", "DIRECT")],
                2: [("conflict-dependent", "英语", "DIRECT")],
            },
            parent="十、录取要求 > （二）外语语种要求",
        )
        self.assertEqual(
            conflict["conflict-dependent"]["compile_status"],
            "NEEDS_REVIEW",
        )
        self.assertIn(
            "SCOPE_RELATION_CONFLICT",
            conflict["conflict-dependent"]["compile_reason"],
        )

        cross_context = extract_case(
            (
                "（二）外语语种要求",
                "1.商务英语专业限招英语语种考生，并执行前述所列专业要求。",
            ),
            {
                1: [
                    (
                        "cross-context-dependent",
                        "商务英语",
                        "DIRECT",
                    )
                ],
            },
            parent="十、录取要求 > （二）外语语种要求",
        )
        self.assertEqual(
            cross_context["cross-context-dependent"][
                "compile_status"
            ],
            "NEEDS_REVIEW",
        )
        self.assertIn(
            "INHERITED_TARGET_MISSING",
            cross_context["cross-context-dependent"][
                "compile_reason"
            ],
        )

    def test_v6_parent_child_stop_conditions_and_missing_heading(
        self,
    ) -> None:
        def extract_contexts(
            specs: tuple[
                tuple[str, str, str, str],
                ...,
            ],
        ):
            units = []
            cursor = 0
            for unit_id, text, section, unit_type in specs:
                units.append(
                    _unit(
                        unit_id,
                        text,
                        start=cursor,
                        clause_group_id=f"rsg_{unit_id}",
                        section=section,
                        unit_type=unit_type,
                    )
                )
                cursor += len(text) + 1
            model = ScriptedClauseContextModel()
            result = resolve_extraction_version(
                "source-unit-v6"
            ).extractor.extract(
                _request_for_units(
                    "\n".join(spec[1] for spec in specs),
                    tuple(units),
                    model,
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                )
            )
            self.assertTrue(result.succeeded, result.failure)
            self.assertEqual(len(model.requests), 1)
            return model.requests[0].clause_contexts

        without_heading = extract_contexts(
            (
                ("rsu_1", "1.甲条件。", "十、要求 > （二） > 1.", "ARTICLE"),
                ("rsu_2", "2.乙条件。", "十、要求 > （二） > 2.", "ARTICLE"),
            )
        )
        self.assertEqual(len(without_heading), 1)
        self.assertEqual(
            without_heading[0].grouping_basis,
            "PARENT_CHILD_ITEMS",
        )
        self.assertEqual(
            [member.unit_id for member in without_heading[0].members],
            ["rsu_1", "rsu_2"],
        )

        gap = extract_contexts(
            (
                ("rsu_gap_1", "1.甲条件。", "十、要求 > （三） > 1.", "ARTICLE"),
                ("rsu_gap_2", "2.乙条件。", "十、要求 > （三） > 2.", "ARTICLE"),
                ("rsu_gap_4", "4.乙条件。", "十、要求 > （三） > 4.", "ARTICLE"),
            )
        )
        self.assertEqual(
            [
                [member.unit_id for member in context.members]
                for context in gap
            ],
            [["rsu_gap_1", "rsu_gap_2"], ["rsu_gap_4"]],
        )
        self.assertEqual(
            [context.grouping_basis for context in gap],
            ["PARENT_CHILD_ITEMS", "SINGLETON"],
        )

        mixed_style = extract_contexts(
            (
                ("rsu_style_1", "1.甲条件。", "十、要求 > （四） > 1.", "ARTICLE"),
                ("rsu_style_2", "（2）乙条件。", "十、要求 > （四） > （2）", "ARTICLE"),
            )
        )
        self.assertEqual(
            [context.grouping_basis for context in mixed_style],
            ["SINGLETON", "SINGLETON"],
        )

        table_boundary = extract_contexts(
            (
                ("rsu_table_1", "1.甲条件。", "十、要求 > （五） > 1.", "ARTICLE"),
                ("rsu_table_row", "专业 | 条件", "十、要求 > （五）", "TABLE_ROW"),
                ("rsu_table_2", "2.乙条件。", "十、要求 > （五） > 2.", "ARTICLE"),
            )
        )
        self.assertNotIn(
            "PARENT_CHILD_ITEMS",
            {context.grouping_basis for context in table_boundary},
        )
        self.assertEqual(
            [
                member.unit_id
                for context in table_boundary
                for member in context.members
                if member.unit_id == "rsu_table_row"
            ],
            ["rsu_table_row"],
        )

    def test_v6_prefilter_and_main_model_share_frozen_context(
        self,
    ) -> None:
        lines = (
            "（二）学校有关专业要求",
            "1.甲条件。",
            "2.乙条件。",
            "3.丙条件。",
        )
        parent = "十、考生要求 > （二）学校有关专业要求"
        text = "\n".join(lines)
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_v6_context_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_v6_context_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        main_model = ScriptedClauseContextModel()
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("EXTRACT")
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-v6-prefilter-context",
            model_id="deepseek-flash",
            checkpoint_store=store,
        )

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                main_model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                prefilter_mode="ENABLED",
                prefilter_model=prefilter_model,
                prefilter_attestation_id="prefilter-proof",
                execution=execution,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 1)
        self.assertEqual(len(main_model.requests), 1)
        prefilter_context = (
            prefilter_model.requests[0].clause_contexts[0]
        )
        main_context = main_model.requests[0].clause_contexts[0]
        self.assertEqual(
            prefilter_context.context_id,
            main_context.context_id,
        )
        self.assertEqual(
            prefilter_context.grouping_version,
            "complete-clause-context-v3",
        )
        self.assertEqual(
            main_context.grouping_version,
            "complete-clause-context-v3",
        )
        self.assertEqual(
            [member.unit_id for member in prefilter_context.members],
            [member.unit_id for member in main_context.members],
        )
        self.assertEqual(len(result.prefilter_observations), 4)
        self.assertTrue(
            all(
                observation["clause_context_id"]
                == main_context.context_id
                and observation["clause_context_grouping_version"]
                == "complete-clause-context-v3"
                for observation in result.prefilter_observations
            )
        )
        checkpoints = store.load_batch("batch-v6-prefilter-context")
        self.assertEqual(len(checkpoints), 1)
        saved_context = checkpoints[0].clause_contexts[0]
        self.assertEqual(
            saved_context["context_id"],
            main_context.context_id,
        )
        self.assertEqual(
            saved_context["grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertTrue(
            all(
                observation["clause_context_id"]
                == main_context.context_id
                and observation[
                    "clause_context_grouping_version"
                ]
                == "complete-clause-context-v3"
                for observation in checkpoints[0]
                .prefilter_observations
            )
        )

        resumed_prefilter = FailingContextPrefilterModel()
        resumed_main = ScriptedClauseContextModel()
        resumed = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                resumed_main,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                prefilter_mode="ENABLED",
                prefilter_model=resumed_prefilter,
                prefilter_attestation_id="prefilter-proof",
                execution=execution,
            )
        )

        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(resumed_prefilter.requests, [])
        self.assertEqual(resumed_main.requests, [])
        self.assertEqual(
            {
                observation["clause_context_grouping_version"]
                for observation in resumed.prefilter_observations
            },
            {"complete-clause-context-v3"},
        )

    def test_v6_checkpoint_preserves_parent_child_context_identity(
        self,
    ) -> None:
        lines = (
            "（二）学校有关专业要求",
            "1.甲条件。",
            "2.乙条件。",
        )
        parent = "十、考生要求 > （二）学校有关专业要求"
        text = "\n".join(lines)
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_v6_checkpoint_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_v6_checkpoint_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        store = InMemoryCheckpointStore()
        model = ScriptedClauseContextModel()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-v6-parent-child",
            model_id="deepseek-flash",
            checkpoint_store=store,
        )

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                execution=execution,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        model_context = model.requests[0].clause_contexts[0]
        checkpoints = store.load_batch("batch-v6-parent-child")
        self.assertEqual(len(checkpoints), 1)
        saved_context = checkpoints[0].clause_contexts[0]
        self.assertEqual(
            saved_context["grouping_version"],
            "complete-clause-context-v3",
        )
        self.assertEqual(
            saved_context["grouping_basis"],
            "PARENT_CHILD_ITEMS",
        )
        self.assertEqual(
            saved_context["context_id"],
            model_context.context_id,
        )
        self.assertEqual(
            [
                member["unit_id"]
                for member in saved_context["members"]
            ],
            [unit.unit_id for unit in units],
        )

    def test_v6_size_fallback_preserves_parent_child_context(
        self,
    ) -> None:
        lines = (
            "（二）学校有关专业要求",
            "1.第一项要求需要核对身体健康情况。",
            "2.第二项要求需要核对身体健康情况。",
            "3.第三项要求需要核对身体健康情况。",
        )
        parent = "十、考生要求 > （二）学校有关专业要求"
        text = "\n".join(lines)
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_v6_fallback_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_v6_fallback_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        model = ScriptedClauseContextModel()

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                clause_context_max_input_chars=max_input_chars,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        contexts = [
            request.clause_contexts[0]
            for request in model.requests
        ]
        self.assertEqual(len(contexts), 4)
        self.assertEqual(
            {context.grouping_version for context in contexts},
            {"complete-clause-context-v3"},
        )
        self.assertEqual(
            {context.context_id for context in contexts},
            {contexts[0].context_id},
        )
        parent_request = model.requests[0]
        self.assertIsNone(contexts[0].split_index)
        self.assertEqual(
            contexts[0].owned_member_ids,
            ("rsu_v6_fallback_0",),
        )
        self.assertEqual(
            [unit.unit_id for unit in parent_request.units],
            ["rsu_v6_fallback_0"],
        )
        child_requests = model.requests[1:]
        for request, context in zip(
            child_requests,
            contexts[1:],
            strict=True,
        ):
            self.assertEqual(
                context.fallback_reason,
                "CONTEXT_SIZE_FALLBACK",
            )
            self.assertIn(
                "rsu_v6_fallback_0",
                context.parent_member_ids,
            )
            self.assertNotIn(
                "rsu_v6_fallback_0",
                [unit.unit_id for unit in request.units],
            )

    def test_v6_size_fallback_still_closes_full_context_inheritance(
        self,
    ) -> None:
        lines = (
            "（二）外语语种要求",
            "1.英语专业限招英语语种考生。",
            "2.商务英语专业执行上述第 1 条所列专业语种要求。",
        )
        parent = "十、录取要求 > （二）外语语种要求"
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    (
                        "rsu_fallback_parent"
                        if index == 0
                        else f"rsu_fallback_item_{index}"
                    ),
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_fallback_scope_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        max_input_chars = max(
            len(lines[0]) + 1 + len(lines[1]),
            len(lines[0]) + 1 + len(lines[2]),
        )

        class FallbackInheritanceModel:
            def __init__(self) -> None:
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                results = []
                for unit in request.units:
                    if unit.unit_id == "rsu_fallback_parent":
                        results.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "advisories": [],
                                "review_note": "父标题。",
                            }
                        )
                        continue
                    rule_key, major_name = (
                        ("fallback-base-english", "英语")
                        if unit.unit_id
                        == "rsu_fallback_item_1"
                        else (
                            "fallback-dependent-english",
                            "商务英语",
                        )
                    )
                    results.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": rule_key,
                                    "rule_type": "SUBJECT_REQUIREMENT",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": [major_name],
                                    "major_scope_items": [
                                        {
                                            "relation": "DIRECT",
                                            "source_name": major_name,
                                            "evidence": [
                                                {
                                                    "source_unit_id": (
                                                        unit.unit_id
                                                    ),
                                                    "quote": unit.text,
                                                    "role": "MAJOR_SCOPE",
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
                                        "FOREIGN_LANGUAGE_MISMATCH"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": (
                                                unit.unit_id
                                            ),
                                            "quote": unit.text,
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": (
                                                unit.unit_id
                                            ),
                                            "quote": unit.text,
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            ],
                            "review_note": "片段中的直接规则。",
                        }
                    )
                return {"units": results}

        model = FallbackInheritanceModel()
        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                "\n".join(lines),
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
                clause_context_max_input_chars=max_input_chars,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertGreater(len(model.requests), 1)
        dependent = next(
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["rule_key"]
            == "fallback-dependent-english"
        )
        self.assertEqual(
            set(dependent["normalized_rule"]["major_names"]),
            {"英语", "商务英语"},
        )
        inherited = next(
            item
            for item in dependent["normalized_rule"][
                "major_scope_items"
            ]
            if item["source_name"] == "英语"
        )
        self.assertEqual(inherited["relation"], "INHERITED")
        self.assertEqual(
            inherited["resolved_rule_keys"],
            ["fallback-base-english"],
        )

    def test_v6_reextraction_uses_frozen_parent_child_context(
        self,
    ) -> None:
        lines = (
            "（二）学校有关专业要求",
            "1.甲条件。",
            "2.乙条件。",
        )
        parent = "十、考生要求 > （二）学校有关专业要求"
        text = "\n".join(lines)
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_v6_reextract_{index}",
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_v6_reextract_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        frozen = _frozen_clause_context(
            text,
            tuple(units),
            grouping_version="complete-clause-context-v3",
        )
        model = ScriptedClauseContextModel()
        request = replace(
            _request_for_units(
                text,
                tuple(units),
                model,
                extraction_version="source-unit-v6",
                prompt_version="v15",
            ),
            unit_ids=("rsu_v6_reextract_2",),
            frozen_clause_contexts=(frozen,),
        )

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        captured = model.requests[0].clause_contexts[0]
        self.assertEqual(
            captured.grouping_version,
            "complete-clause-context-v3",
        )
        self.assertEqual(
            [member.unit_id for member in captured.members],
            [unit.unit_id for unit in units],
        )
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_v6_reextract_2"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_v6_reextract_2"],
        )

    def test_v6_reextraction_uses_frozen_context_sibling_scope(
        self,
    ) -> None:
        text, units = _subject_reference_fixture()
        _parent, _base, dependent = units
        frozen = _frozen_clause_context(
            text,
            units,
            grouping_version="complete-clause-context-v3",
        )
        base_candidate = _frozen_subject_base_candidate(text, units)
        original_base = deepcopy(base_candidate)

        class DirectDependentModel:
            def __init__(self) -> None:
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                return {
                    "units": [
                        _subject_rule_unit_result(
                            unit,
                            rule_key="reextracted-dependent",
                            major_names=["商务英语"],
                            scope_items=[
                                {
                                    "relation": "DIRECT",
                                    "source_name": "商务英语",
                                }
                            ],
                            review_note="模型只返回本条直接专业。",
                        )
                        for unit in request.units
                    ]
                }

        model = DirectDependentModel()
        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            replace(
                _request_for_units(
                    text,
                    units,
                    model,
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                ),
                unit_ids=(dependent.unit_id,),
                frozen_clause_contexts=(frozen,),
                frozen_clause_context_candidates=(base_candidate,),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            [dependent.unit_id],
        )
        rule = result.candidates[0]["normalized_rule"]
        self.assertEqual(
            set(rule["major_names"]),
            {"英语", "商务英语"},
        )
        inherited = next(
            item
            for item in rule["major_scope_items"]
            if item["source_name"] == "英语"
        )
        self.assertEqual(inherited["relation"], "INHERITED")
        self.assertEqual(
            inherited["resolved_rule_keys"],
            ["frozen-subject-base"],
        )
        self.assertEqual(base_candidate, original_base)

    def test_v6_reextraction_fails_closed_when_sibling_evidence_missing(
        self,
    ) -> None:
        text, units = _subject_reference_fixture()
        _parent, _base, dependent = units
        frozen = _frozen_clause_context(
            text,
            units,
            grouping_version="complete-clause-context-v3",
        )
        base_candidate = _frozen_subject_base_candidate(text, units)
        base_candidate["normalized_rule"]["major_scope_items"] = []

        class DirectDependentModel:
            def extract_units(self, request):
                return {
                    "units": [
                        _subject_rule_unit_result(
                            unit,
                            rule_key="missing-evidence-dependent",
                            major_names=["商务英语"],
                            scope_items=[
                                {
                                    "relation": "DIRECT",
                                    "source_name": "商务英语",
                                }
                            ],
                            review_note="模型只返回本条直接专业。",
                        )
                        for unit in request.units
                    ]
                }

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            replace(
                _request_for_units(
                    text,
                    units,
                    DirectDependentModel(),
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                ),
                unit_ids=(dependent.unit_id,),
                frozen_clause_contexts=(frozen,),
                frozen_clause_context_candidates=(base_candidate,),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(candidate["requires_manual_review"])
        self.assertIn(
            "INHERITED_SCOPE_EVIDENCE_MISSING",
            candidate["compile_reason"],
        )

    def test_v6_reextraction_recovers_color_rule_from_frozen_siblings(
        self,
    ) -> None:
        lines = (
            "（二）患有下列疾病者，学校有关专业不予录取",
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "化学类、生物科学类等专业。",
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常列出专业外，还包括地理科学等专业。",
        )
        parent = (
            "十、考生体检要求 > "
            "（二）患有下列疾病者，学校有关专业不予录取"
        )
        units = []
        cursor = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    (
                        "rsu_color_reextract_parent"
                        if index == 0
                        else f"rsu_color_reextract_{index}"
                    ),
                    line,
                    start=cursor,
                    clause_group_id=f"rsg_color_reextract_{index}",
                    section=(
                        parent
                        if index == 0
                        else f"{parent} > {index}."
                    ),
                    unit_type=(
                        "PARAGRAPH" if index == 0 else "ARTICLE"
                    ),
                )
            )
            cursor += len(line) + 1
        units = tuple(units)
        _parent, weak_unit, blind_unit = units

        class UnsupportedColorModel:
            def extract_units(self, request):
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": (
                                "NOT_RELEVANT"
                                if unit.unit_id
                                == "rsu_color_reextract_parent"
                                else "UNSUPPORTED"
                            ),
                            "rules": [],
                            "advisories": [],
                            "review_note": "模型未返回颜色限制。",
                        }
                        for unit in request.units
                    ]
                }

        text = "\n".join(lines)
        initial = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                UnsupportedColorModel(),
                extraction_version="source-unit-v6",
                prompt_version="v15",
            )
        )
        self.assertTrue(initial.succeeded, initial.failure)
        weak_candidate = deepcopy(
            next(
                candidate
                for candidate in initial.candidates
                if candidate["source_unit_id"]
                == weak_unit.unit_id
            )
        )
        frozen = _frozen_clause_context(
            text,
            units,
            grouping_version="complete-clause-context-v3",
        )

        result = resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            replace(
                _request_for_units(
                    text,
                    units,
                    UnsupportedColorModel(),
                    extraction_version="source-unit-v6",
                    prompt_version="v15",
                ),
                unit_ids=(blind_unit.unit_id,),
                frozen_clause_contexts=(frozen,),
                frozen_clause_context_candidates=(weak_candidate,),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        rule = candidate["normalized_rule"]
        self.assertEqual(rule["expression"]["value"], "COLOR_BLIND")
        self.assertEqual(
            set(rule["major_names"]),
            {"化学类", "生物科学类", "地理科学"},
        )
        inherited = next(
            item
            for item in rule["major_scope_items"]
            if item["source_name"] == "化学类"
        )
        self.assertEqual(inherited["relation"], "INHERITED")
        self.assertEqual(
            inherited["resolved_rule_keys"],
            [weak_candidate["normalized_rule"]["rule_key"]],
        )
        outcome = result.unit_outcomes[0]
        self.assertEqual(outcome.disposition, "RULE")
        self.assertEqual(
            outcome.disposition_source,
            "deterministic-physical-rule-v1",
        )

    def test_v5_structural_lead_in_failure_becomes_context_only(
        self,
    ) -> None:
        lines = [
            "5.身体健康状况要求参照有关规定执行。"
            "患有下列疾病者，学校有关专业不予录取：",
            "（1）第一项要求。",
            "（2）第二项要求。",
        ]
        text = "\n".join(lines)
        section = "五、录取规则及要求 > 5."
        units = _units_from_lines(
            lines,
            ["rsg_health", "rsg_health", "rsg_health"],
            section,
            unit_types=["ARTICLE", "ARTICLE", "ARTICLE"],
        )

        class OmitLeadInModel:
            def __init__(self) -> None:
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
                            "review_note": "仅返回具体子项。",
                        }
                        for unit in request.units
                        if not unit.text.endswith("：")
                    ]
                }

        for concurrency in (1, 4):
            with self.subTest(concurrency=concurrency):
                model = OmitLeadInModel()
                result = resolve_extraction_version(
                    "source-unit-v5"
                ).extractor.extract(
                    _request_for_units(
                        text,
                        units,
                        model,
                        batch_concurrency=concurrency,
                    )
                )

                self.assertTrue(result.succeeded, result.failure)
                lead_in = next(
                    outcome
                    for outcome in result.unit_outcomes
                    if outcome.unit_id == "rsu_1"
                )
                self.assertEqual(
                    lead_in.disposition,
                    "NOT_RELEVANT",
                )
                self.assertEqual(
                    lead_in.disposition_source,
                    DETERMINISTIC_CLAUSE_CONTEXT_LEAD_IN_DISPOSITION_SOURCE,
                )
                self.assertEqual(lead_in.failure_code, "")
                self.assertTrue(
                    any(
                        event.get("kind") == "CLAUSE_CONTEXT_LEAD_IN"
                        for event in lead_in.normalization_events
                    )
                )

    def test_v5_size_fallback_keeps_parent_read_only_in_child_fragments(
        self,
    ) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对身体健康情况。",
            "（2）第二项要求需要核对身体健康情况。",
            "（3）第三项要求需要核对身体健康情况。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        model = ScriptedClauseContextModel()

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                model,
                clause_context_max_input_chars=max_input_chars,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        parent_requests = [
            request
            for request in model.requests
            if request.clause_contexts[0].split_index is None
        ]
        child_requests = [
            request
            for request in model.requests
            if request.clause_contexts[0].split_index is not None
        ]
        self.assertEqual(len(parent_requests), 1)
        parent_context = parent_requests[0].clause_contexts[0]
        self.assertEqual(
            parent_context.fallback_reason,
            "CONTEXT_SIZE_FALLBACK",
        )
        self.assertEqual(parent_context.owned_member_ids, ("rsu_1",))
        self.assertEqual(
            [unit.unit_id for unit in parent_requests[0].units],
            ["rsu_1"],
        )
        self.assertEqual(parent_context.text, lines[0])
        self.assertEqual(len(child_requests), 3)
        for request in child_requests:
            context = request.clause_contexts[0]
            self.assertEqual(
                context.parent_member_ids,
                ("rsu_1",),
            )
            self.assertNotIn("rsu_1", context.owned_member_ids)
            self.assertNotIn(
                "rsu_1",
                [unit.unit_id for unit in request.units],
            )
            self.assertIn("rsu_1", [m.unit_id for m in context.members])

    def test_v5_size_fallback_failures_persist_and_resume_without_model(
        self,
    ) -> None:
        lines = [
            "第十三条 " + ("父级说明" * 12),
            "（1）较短要求。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-size-failure",
            model_id="model-size-failure",
            checkpoint_store=store,
        )
        first = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                NoCallClauseContextModel(),
                clause_context_max_input_chars=12,
                execution=execution,
            )
        )

        self.assertTrue(first.succeeded, first.failure)
        self.assertEqual(len(store.checkpoints), 1)
        checkpoint = next(iter(store.checkpoints.values()))
        self.assertEqual(len(checkpoint.clause_context_fallbacks), 1)
        fallback = checkpoint.clause_context_fallbacks[0]
        self.assertEqual(
            fallback["fallback_reason"],
            "CONTEXT_SIZE_FALLBACK",
        )
        self.assertEqual(
            fallback["original_context_length"],
            len(text),
        )
        self.assertEqual(
            fallback["failures"][0]["failure_code"],
            "CONTEXT_SIZE_PARENT_TOO_LARGE",
        )
        self.assertEqual(
            fallback["failures"][0]["owned_member_ids"],
            ["rsu_1", "rsu_2"],
        )

        resumed = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                NoCallClauseContextModel(),
                clause_context_max_input_chars=12,
                execution=execution,
            )
        )

        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(resumed.unit_outcomes, first.unit_outcomes)
        self.assertEqual(len(store.checkpoints), 1)

    def test_v5_partial_size_failure_is_persisted_in_checkpoint(
        self,
    ) -> None:
        oversized = "（1）" + ("超长要求" * 12) + "。"
        lines = [
            "第十三条 条款标题。",
            oversized,
            "（2）较短要求。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 条款标题"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[2])
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-partial-size-failure",
            model_id="model-partial-size-failure",
            checkpoint_store=store,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                ScriptedClauseContextModel(),
                clause_context_max_input_chars=max_input_chars,
                execution=execution,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        failures = [
            failure
            for checkpoint in store.checkpoints.values()
            for fallback in checkpoint.clause_context_fallbacks
            for failure in fallback["failures"]
        ]
        self.assertTrue(
            any(
                failure["failure_code"]
                == "CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE"
                and failure["owned_member_ids"] == ["rsu_2"]
                for failure in failures
            )
        )

    def test_v5_context_over_input_limit_splits_on_member_boundaries(
        self,
    ) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对身体健康情况。",
            "（2）第二项要求需要核对身体健康情况。",
            "（3）第三项要求需要核对身体健康情况。",
            "（4）第四项要求需要核对身体健康情况。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            clause_context_max_input_chars=max_input_chars,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 5)
        context_ids = {
            ctx.context_id
            for item in model.requests
            for ctx in item.clause_contexts
        }
        self.assertEqual(len(context_ids), 1)
        parent_request = model.requests[0]
        self.assertEqual(len(parent_request.clause_contexts), 1)
        parent_context = parent_request.clause_contexts[0]
        self.assertIsNone(parent_context.split_index)
        self.assertEqual(
            parent_context.fallback_reason,
            "CONTEXT_SIZE_FALLBACK",
        )
        self.assertEqual(
            parent_context.owned_member_ids,
            ("rsu_1",),
        )
        self.assertEqual(parent_context.text, lines[0])
        for index, item in enumerate(model.requests[1:]):
            self.assertEqual(len(item.clause_contexts), 1)
            context = item.clause_contexts[0]
            self.assertEqual(context.split_index, index)
            self.assertEqual(context.split_count, 4)
            self.assertEqual(
                context.fallback_reason,
                "CONTEXT_SIZE_FALLBACK",
            )
            self.assertLessEqual(
                len(context.text),
                max_input_chars,
            )
            self.assertIn(lines[0], context.text)
            self.assertEqual(
                context.parent_member_ids,
                ("rsu_1",),
            )
            self.assertEqual(
                context.members[0].unit_id,
                "rsu_1",
            )
            self.assertNotIn(
                "rsu_1",
                [unit.unit_id for unit in item.units],
            )
            self.assertEqual(
                context.owned_member_ids,
                (f"rsu_{index + 2}",),
            )
        self.assertEqual(
            [unit.unit_id for unit in result.unit_outcomes],
            [f"rsu_{index + 1}" for index in range(5)],
        )

    def test_v5_oversized_context_skips_prefilter_and_falls_back_to_main(
        self,
    ) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对。",
            "（2）第二项要求需要核对。",
            "（3）第三项要求需要核对。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("SAFE_SKIP")
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            prefilter_mode="SHADOW",
            prefilter_model=prefilter_model,
            clause_context_max_input_chars=max_input_chars,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(prefilter_model.requests, [])
        self.assertEqual(len(model.requests), 4)
        self.assertTrue(
            all(
                observation["effective_route"] == "EXTRACT"
                and observation["effective_reason"]
                == "CONTEXT_SIZE_FALLBACK"
                for observation in result.prefilter_observations
            )
        )
        self.assertFalse(
            any(
                observation["effective_route"] == "SAFE_SKIP"
                for observation in result.prefilter_observations
            )
        )

    def test_v5_unsplittable_source_unit_fails_without_slicing_text(
        self,
    ) -> None:
        oversized = "（1）" + ("超长要求" * 12) + "。"
        lines = [
            "第十三条 条款标题。",
            oversized,
            "（2）较短要求。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 条款标题"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[2])
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            clause_context_max_input_chars=max_input_chars,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(
            [
                [unit.unit_id for unit in item.units]
                for item in model.requests
            ],
            [["rsu_1"], ["rsu_3"]],
        )
        self.assertFalse(
            any(
                "rsu_2" in unit.unit_id
                for request_item in model.requests
                for unit in request_item.units
            )
        )
        outcome = {
            item.unit_id: item for item in result.unit_outcomes
        }["rsu_2"]
        self.assertEqual(outcome.disposition, "UNSUPPORTED")
        self.assertEqual(
            outcome.failure_code,
            "CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE",
        )
        self.assertTrue(outcome.review_note)

    def test_v5_too_large_parent_context_fails_closed(self) -> None:
        lines = [
            "第十三条 " + ("父级说明" * 12),
            "（1）较短要求。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            clause_context_max_input_chars=12,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(
            [
                (outcome.unit_id, outcome.failure_code)
                for outcome in result.unit_outcomes
            ],
            [
                ("rsu_1", "CONTEXT_SIZE_PARENT_TOO_LARGE"),
                ("rsu_2", "CONTEXT_SIZE_PARENT_TOO_LARGE"),
            ],
        )

    def test_v5_size_fallback_checkpoint_resumes_without_regrouping(
        self,
    ) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对身体健康情况。",
            "（2）第二项要求需要核对身体健康情况。",
            "（3）第三项要求需要核对身体健康情况。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-size-fallback",
            model_id="model-size-fallback",
            checkpoint_store=store,
        )
        first_model = ScriptedClauseContextModel()
        first_request = _request_for_units(
            text,
            units,
            first_model,
            clause_context_max_input_chars=max_input_chars,
            execution=execution,
        )
        first = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(first_request)

        self.assertTrue(first.succeeded, first.failure)
        self.assertEqual(len(first_model.requests), 4)
        self.assertEqual(len(store.checkpoints), 4)
        for checkpoint in store.checkpoints.values():
            saved = checkpoint.clause_contexts[0]
            self.assertEqual(
                saved["fallback_reason"],
                "CONTEXT_SIZE_FALLBACK",
            )
            self.assertEqual(
                saved["original_context_length"],
                len(text),
            )
            self.assertIn("split_index", saved)
            self.assertIn("owned_member_ids", saved)
            self.assertIn("parent_member_ids", saved)
            self.assertEqual(
                len(checkpoint.clause_context_fallbacks),
                1,
            )
            self.assertTrue(
                any(
                    entry.get("kind")
                    == "CONTEXT_BATCH_BUDGET_EXPANSION"
                    for entry in checkpoint.recovery_path
                )
            )

        resumed = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                NoCallClauseContextModel(),
                clause_context_max_input_chars=max_input_chars,
                execution=execution,
            )
        )

        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(
            [outcome.unit_id for outcome in resumed.unit_outcomes],
            [outcome.unit_id for outcome in first.unit_outcomes],
        )
        self.assertEqual(
            [outcome.disposition for outcome in resumed.unit_outcomes],
            [outcome.disposition for outcome in first.unit_outcomes],
        )

    def test_v5_normal_contexts_respect_character_budget_without_split(
        self,
    ) -> None:
        lines = [
            "第十三条 甲要求如下：",
            "（1）甲项要求需要核对。",
            "第十四条 乙要求如下：",
            "（1）乙项要求需要核对。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        groups = ["rsg_a", "rsg_a", "rsg_b", "rsg_b"]
        units = _units_from_lines(lines, groups, section)
        first_context = "\n".join(lines[:2])
        second_context = "\n".join(lines[2:])
        max_input_chars = max(
            len(first_context),
            len(second_context),
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            clause_context_max_input_chars=max_input_chars,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(
            [
                item.clause_contexts[0].text
                for item in model.requests
            ],
            [first_context, second_context],
        )
        self.assertTrue(
            all(
                item.clause_contexts[0].split_index is None
                and item.clause_contexts[0].fallback_reason == ""
                for item in model.requests
            )
        )

    def test_v5_prefilter_respects_character_budget_without_splitting(
        self,
    ) -> None:
        lines = [
            "第十三条 甲要求如下：",
            "（1）甲项要求需要核对。",
            "第十四条 乙要求如下：",
            "（1）乙项要求需要核对。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        groups = ["rsg_a", "rsg_a", "rsg_b", "rsg_b"]
        units = _units_from_lines(lines, groups, section)
        first_context = "\n".join(lines[:2])
        second_context = "\n".join(lines[2:])
        max_input_chars = max(
            len(first_context),
            len(second_context),
        )
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("EXTRACT")
        )
        model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            model,
            prefilter_mode="SHADOW",
            prefilter_model=prefilter_model,
            clause_context_max_input_chars=max_input_chars,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 2)
        self.assertEqual(
            [
                len(request_item.clause_contexts)
                for request_item in prefilter_model.requests
            ],
            [1, 1],
        )
        self.assertEqual(
            [
                request_item.clause_contexts[0].text
                for request_item in prefilter_model.requests
            ],
            [first_context, second_context],
        )

    def test_v5_size_fallback_is_concurrency_equivalent(self) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对身体健康情况。",
            "（2）第二项要求需要核对身体健康情况。",
            "（3）第三项要求需要核对身体健康情况。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        serial_model = ScriptedClauseContextModel()
        serial = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                serial_model,
                clause_context_max_input_chars=max_input_chars,
                batch_concurrency=1,
            )
        )
        concurrent_model = ScriptedClauseContextModel()
        concurrent = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                concurrent_model,
                clause_context_max_input_chars=max_input_chars,
                batch_concurrency=2,
            )
        )

        self.assertTrue(serial.succeeded, serial.failure)
        self.assertTrue(concurrent.succeeded, concurrent.failure)
        self.assertEqual(serial.unit_outcomes, concurrent.unit_outcomes)
        self.assertEqual(serial.candidates, concurrent.candidates)

    def test_v5_size_fallback_interrupt_resumes_remaining_segments(
        self,
    ) -> None:
        lines = [
            "第十三条 超长条款要求如下：",
            "（1）第一项要求需要核对身体健康情况。",
            "（2）第二项要求需要核对身体健康情况。",
            "（3）第三项要求需要核对身体健康情况。",
            "（4）第四项要求需要核对身体健康情况。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 超长条款要求"
        units = _units_from_lines(
            lines,
            ["rsg_long_clause"] * len(lines),
            section,
        )
        max_input_chars = (
            len(lines[0]) + 1 + len(lines[1])
        )
        store = InMemoryCheckpointStore()
        stop_event = threading.Event()

        class StopAfterFirstModel(ScriptedClauseContextModel):
            def extract_units(self, request):
                response = super().extract_units(request)
                stop_event.set()
                return response

        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-size-interrupt",
            model_id="model-size-interrupt",
            checkpoint_store=store,
            stop_event=stop_event,
        )
        first_model = StopAfterFirstModel()
        first = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                first_model,
                clause_context_max_input_chars=max_input_chars,
                execution=execution,
            )
        )

        self.assertTrue(first.interrupted)
        self.assertEqual(len(first_model.requests), 1)
        self.assertEqual(len(store.checkpoints), 1)

        resumed_model = ScriptedClauseContextModel()
        resumed = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            _request_for_units(
                text,
                units,
                resumed_model,
                clause_context_max_input_chars=max_input_chars,
                execution=replace(
                    execution,
                    stop_event=threading.Event(),
                ),
            )
        )

        self.assertTrue(resumed.succeeded, resumed.failure)
        self.assertEqual(len(resumed_model.requests), 4)
        self.assertEqual(len(store.checkpoints), 5)
        self.assertEqual(
            [outcome.unit_id for outcome in resumed.unit_outcomes],
            [f"rsu_{index + 1}" for index in range(5)],
        )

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
            "complete-clause-context-v2",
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
            "complete-clause-context-v2",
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

    def test_v5_reextraction_uses_frozen_full_context_for_target(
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
        prefilter = FailingContextPrefilterModel()
        frozen = _frozen_clause_context(text, units)
        request = replace(
            _request_for_units(
                text,
                units,
                model,
                prefilter_model=prefilter,
                prefilter_mode="ENABLED",
            ),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(frozen,),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(prefilter.requests, [])
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_open"],
        )
        self.assertEqual(len(model.requests[0].clause_contexts), 1)
        self.assertEqual(
            [
                member.unit_id
                for member in model.requests[0].clause_contexts[0].members
            ],
            ["rsu_title", "rsu_open"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_open"],
        )

    def test_v5_reextraction_reuses_normal_schema_recovery(self) -> None:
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

        class RecoverableModel(ScriptedClauseContextModel):
            def extract_units(self, request):
                if not self.requests:
                    self.requests.append(request)
                    raise RuleModelSchemaRejected(
                        "missing review_note"
                    )
                return super().extract_units(request)

        model = RecoverableModel()
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(
                _frozen_clause_context(text, units),
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 2)
        self.assertTrue(
            model.requests[1].validation_feedback
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_open"],
        )

    def test_v5_reextraction_can_update_whole_frozen_clause_group(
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
            unit_ids=("rsu_title", "rsu_open"),
            frozen_clause_contexts=(
                _frozen_clause_context(text, units),
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_title", "rsu_open"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_title", "rsu_open"],
        )

    def test_v5_reextraction_rejects_locked_target(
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
        frozen = _frozen_clause_context(text, units)
        frozen = replace(
            frozen,
            members=tuple(
                replace(member, state="LOCKED")
                if member.unit_id == "rsu_open"
                else member
                for member in frozen.members
            ),
        )
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(frozen,),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertIsNotNone(result.failure)
        self.assertEqual(
            result.failure.code,
            "REEXTRACTION_TARGET_LOCKED:rsu_open",
        )
        self.assertEqual(model.requests, [])

    def test_v5_reextraction_rejects_unrequested_sibling_output(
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

        class SiblingOutputModel:
            def __init__(self) -> None:
                self.requests = []

            def extract_units(self, request):
                self.requests.append(request)
                return {
                    "units": [
                        {
                            "unit_id": "rsu_open",
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "advisories": [],
                            "review_note": "目标处置。",
                        },
                        {
                            "unit_id": "rsu_title",
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "advisories": [],
                            "review_note": "错误修改兄弟成员。",
                        },
                    ]
                }

        model = SiblingOutputModel()
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(
                _frozen_clause_context(text, units),
            ),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertIsNotNone(result.failure)
        self.assertEqual(result.failure.code, "RULE_UNIT_UNKNOWN")
        self.assertEqual(len(model.requests), 1)

    def test_v5_reextraction_rejects_locked_member_output(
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
        model = InvalidUnitSetModel("locked")
        frozen = _frozen_clause_context(text, units)
        frozen = replace(
            frozen,
            members=tuple(
                replace(member, state="LOCKED")
                if member.unit_id == "rsu_title"
                else member
                for member in frozen.members
            ),
        )
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(frozen,),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertIsNotNone(result.failure)
        self.assertEqual(result.failure.code, "RULE_UNIT_LOCKED")
        self.assertEqual(len(model.requests), 1)

    def test_v5_reextraction_reuses_frozen_fallback_segment(
        self,
    ) -> None:
        title = "第十三条 航空服务艺术与管理专业报考条件"
        item = "（1）视力无色盲、色弱；"
        text = f"{title}\n{item}"
        item_start = len(title) + 1
        units = (
            _unit(
                "rsu_title",
                title,
                start=0,
                clause_group_id="rsg_clause_13",
                section="九、录取原则",
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_open",
                item,
                start=item_start,
                clause_group_id="rsg_clause_13",
                section="九、录取原则",
                unit_type="ITEM",
            ),
        )
        base_context = _frozen_clause_context(text, units)
        frozen = replace(
            base_context,
            fallback_reason="CONTEXT_SIZE_FALLBACK",
            split_index=0,
            split_count=2,
            parent_member_ids=("rsu_title",),
            owned_member_ids=("rsu_open",),
            original_context_length=len(text),
            original_context_text_sha256=base_context.text_sha256,
        )
        model = ScriptedClauseContextModel()
        request = replace(
            _request_for_units(text, units, model),
            unit_ids=("rsu_open",),
            frozen_clause_contexts=(frozen,),
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        context = model.requests[0].clause_contexts[0]
        self.assertEqual(context.fallback_reason, "CONTEXT_SIZE_FALLBACK")
        self.assertEqual(context.split_index, 0)
        self.assertEqual(
            [member.unit_id for member in context.members],
            ["rsu_title", "rsu_open"],
        )
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_open"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_open"],
        )

    def test_v4_reextraction_keeps_unit_only_contract(self) -> None:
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
            _request_for_units(
                text,
                units,
                model,
                extraction_version="source-unit-v4",
                prompt_version="v13",
                schema_key="m8_rule_extract_units_v8",
            ),
            unit_ids=("rsu_open",),
        )

        result = resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests[0].clause_contexts, ())
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            ["rsu_open"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            ["rsu_open"],
        )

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

    def test_v5_context_prefilter_safe_skips_all_open_members_in_context(
        self,
    ) -> None:
        lines = [
            "第十三条 办学条件",
            "（1）学校图书馆馆藏丰富，阅览环境良好。",
            "（2）学校教学设施完善，学习氛围浓厚。",
            "（3）艺术类考生须参加专业统考。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 办学条件"
        units = _units_from_lines(
            lines,
            ["rsg_clause_13"] * len(lines),
            section,
        )
        main_model = ScriptedClauseContextModel()
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("SAFE_SKIP")
        )
        request = _request_for_units(
            text,
            units,
            main_model,
            prefilter_mode="ENABLED",
            prefilter_model=prefilter_model,
            prefilter_attestation_id="prefilter-proof",
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 1)
        prefilter_request = prefilter_model.requests[0]
        self.assertEqual(prefilter_request.units, ())
        self.assertEqual(len(prefilter_request.clause_contexts), 1)
        self.assertEqual(
            [
                member.state
                for member in prefilter_request.clause_contexts[0].members
            ],
            ["OPEN", "OPEN", "OPEN", "LOCKED"],
        )
        self.assertEqual(main_model.requests, [])
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        self.assertEqual(
            outcomes["rsu_4"].disposition,
            "OUT_OF_V1_SCOPE",
        )
        for unit_id in ("rsu_1", "rsu_2", "rsu_3"):
            self.assertEqual(
                outcomes[unit_id].disposition,
                "NOT_RELEVANT",
            )
            self.assertEqual(
                outcomes[unit_id].disposition_source,
                PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
            )
        context_id = prefilter_request.clause_contexts[0].context_id
        self.assertEqual(len(result.prefilter_observations), 3)
        self.assertEqual(
            {
                observation["unit_id"]
                for observation in result.prefilter_observations
            },
            {"rsu_1", "rsu_2", "rsu_3"},
        )
        self.assertTrue(
            all(
                observation["clause_context_id"] == context_id
                and observation["effective_route"] == "SAFE_SKIP"
                and observation["prefilter_attestation_id"]
                == "prefilter-proof"
                for observation in result.prefilter_observations
            )
        )

    def test_v5_context_prefilter_locked_blocking_cue_forces_main(
        self,
    ) -> None:
        lines = [
            "第十三条 艺术类招生",
            "（1）艺术类专业只招应届高中毕业生。",
            "（2）学校图书馆馆藏丰富，阅览环境良好。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 艺术类招生"
        units = _units_from_lines(
            lines,
            ["rsg_clause_13"] * len(lines),
            section,
        )
        main_model = ScriptedClauseContextModel()
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("SAFE_SKIP")
        )
        request = _request_for_units(
            text,
            units,
            main_model,
            prefilter_mode="ENABLED",
            prefilter_model=prefilter_model,
            prefilter_attestation_id="prefilter-proof",
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(prefilter_model.requests, [])
        self.assertEqual(len(main_model.requests), 1)
        self.assertEqual(
            [unit.unit_id for unit in main_model.requests[0].units],
            ["rsu_3"],
        )
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        self.assertEqual(
            outcomes["rsu_1"].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(
            outcomes["rsu_2"].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertNotEqual(
            outcomes["rsu_3"].disposition_source,
            PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE,
        )
        observation = next(
            item
            for item in result.prefilter_observations
            if item["unit_id"] == "rsu_3"
        )
        self.assertEqual(observation["effective_route"], "EXTRACT")
        self.assertEqual(observation["effective_reason"], "HARD_CUE")
        self.assertFalse(observation["safe_skip_eligible"])

    def test_v5_context_prefilter_forces_main_for_cue_or_locked_advisory(
        self,
    ) -> None:
        lines = [
            "第十四条 身体条件",
            "（1）色盲考生不得报考本校。",
            "第十五条 报考提醒",
            "（1）色弱考生不宜就读农学、园艺专业。",
            "（2）学校联系方式见招生网。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        units = _units_from_lines(
            lines,
            [
                "rsg_clause_14",
                "rsg_clause_14",
                "rsg_clause_15",
                "rsg_clause_15",
                "rsg_clause_15",
            ],
            section,
        )
        main_model = ScriptedClauseContextModel()
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("SAFE_SKIP")
        )
        request = _request_for_units(
            text,
            units,
            main_model,
            prefilter_mode="SHADOW",
            prefilter_model=prefilter_model,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 1)
        self.assertEqual(
            len(prefilter_model.requests[0].clause_contexts),
            2,
        )
        self.assertEqual(len(main_model.requests), 1)
        self.assertEqual(
            [unit.unit_id for unit in main_model.requests[0].units],
            ["rsu_1", "rsu_2", "rsu_3", "rsu_5"],
        )
        outcomes = {
            outcome.unit_id: outcome
            for outcome in result.unit_outcomes
        }
        self.assertEqual(outcomes["rsu_4"].disposition, "ADVISORY")
        self.assertEqual(
            outcomes["rsu_1"].disposition_source,
            "",
        )
        observations = {
            observation["unit_id"]: observation
            for observation in result.prefilter_observations
        }
        self.assertEqual(
            set(observations),
            {"rsu_1", "rsu_2", "rsu_3", "rsu_5"},
        )
        self.assertEqual(
            observations["rsu_1"]["effective_reason"],
            "HARD_CUE",
        )
        self.assertEqual(
            observations["rsu_2"]["effective_reason"],
            "HARD_CUE",
        )
        self.assertEqual(
            observations["rsu_3"]["effective_reason"],
            "LOCKED_RULE_OR_ADVISORY",
        )
        self.assertTrue(
            all(
                observation["effective_route"] == "EXTRACT"
                and not observation["safe_skip_eligible"]
                for observation in observations.values()
            )
        )

    def test_v5_context_prefilter_fails_closed_to_main_when_not_eligible(
        self,
    ) -> None:
        lines = [
            "第十三条 学校介绍",
            "（1）学校现有多个本科专业。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 学校介绍"
        units = _units_from_lines(
            lines,
            ["rsg_clause_13", "rsg_clause_13"],
            section,
        )
        cases = (
            (
                "low confidence",
                "ENABLED",
                "prefilter-proof",
                ScriptedContextPrefilterModel(
                    context_route_response(
                        "SAFE_SKIP",
                        confidence=0.5,
                    )
                ),
                "LOW_CONFIDENCE",
                False,
            ),
            (
                "missing attestation",
                "ENABLED",
                "",
                ScriptedContextPrefilterModel(
                    context_route_response("SAFE_SKIP")
                ),
                "PREFILTER_ATTESTATION_MISSING",
                True,
            ),
            (
                "shadow mode",
                "SHADOW",
                "",
                ScriptedContextPrefilterModel(
                    context_route_response("SAFE_SKIP")
                ),
                "SHADOW_MODE",
                True,
            ),
            (
                "prefilter failure",
                "ENABLED",
                "prefilter-proof",
                FailingContextPrefilterModel(),
                "PREFILTER_UNAVAILABLE",
                False,
            ),
            (
                "missing prefilter model",
                "ENABLED",
                "prefilter-proof",
                None,
                "PREFILTER_UNAVAILABLE",
                False,
            ),
        )
        for (
            name,
            mode,
            attestation_id,
            prefilter_model,
            expected_reason,
            expected_safe_skip_eligible,
        ) in cases:
            with self.subTest(name=name):
                main_model = ScriptedClauseContextModel()
                request = _request_for_units(
                    text,
                    units,
                    main_model,
                    prefilter_mode=mode,
                    prefilter_model=prefilter_model,
                    prefilter_attestation_id=attestation_id,
                )

                result = resolve_extraction_version(
                    "source-unit-v5"
                ).extractor.extract(request)

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(len(main_model.requests), 1)
                self.assertTrue(
                    all(
                        outcome.disposition_source
                        != PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
                        for outcome in result.unit_outcomes
                    )
                )
                observations = result.prefilter_observations
                self.assertEqual(len(observations), 2)
                self.assertTrue(
                    all(
                        observation["effective_route"] == "EXTRACT"
                        and observation["safe_skip_eligible"]
                        == expected_safe_skip_eligible
                        and observation["effective_reason"]
                        == expected_reason
                        for observation in observations
                    )
                )

    def test_v5_context_prefilter_reason_mismatch_retries_whole_context(
        self,
    ) -> None:
        lines = [
            "第十三条 学校介绍",
            "（1）学校现有多个本科专业。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 学校介绍"
        units = _units_from_lines(
            lines,
            ["rsg_clause_13", "rsg_clause_13"],
            section,
        )

        class ReasonRetryPrefilter:
            def __init__(self):
                self.requests = []

            def prefilter_units(self, request):
                self.requests.append(request)
                reason_code = (
                    "ELIGIBILITY_CONTENT"
                    if len(self.requests) == 1
                    else "NO_ELIGIBILITY_CONTENT"
                )
                return {
                    "contexts": [
                        {
                            "context_id": context.context_id,
                            "route": "SAFE_SKIP",
                            "confidence": 0.99,
                            "reason_code": reason_code,
                        }
                        for context in request.clause_contexts
                    ]
                }

        prefilter_model = ReasonRetryPrefilter()
        main_model = ScriptedClauseContextModel()
        request = _request_for_units(
            text,
            units,
            main_model,
            prefilter_mode="ENABLED",
            prefilter_model=prefilter_model,
            prefilter_attestation_id="prefilter-proof",
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 2)
        self.assertEqual(
            len(prefilter_model.requests[1].clause_contexts),
            1,
        )
        self.assertEqual(
            len(
                prefilter_model.requests[1]
                .clause_contexts[0]
                .members
            ),
            2,
        )
        self.assertEqual(main_model.requests, [])
        self.assertTrue(
            all(
                outcome.disposition == "NOT_RELEVANT"
                and outcome.disposition_source
                == PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE
                for outcome in result.unit_outcomes
            )
        )

    def test_v5_prefilter_batches_whole_contexts_without_splitting(
        self,
    ) -> None:
        lines = [
            "第十三条 学校介绍",
            "（1）学校位于长沙市。",
            "（2）学校环境优美。",
            "第十四条 办学条件",
            "（1）学校图书馆藏书丰富。",
            "（2）学校教学设施完善。",
            "第十五条 校园生活",
            "（1）学校社团活动丰富。",
            "（2）学校住宿条件良好。",
            "（3）学校体育设施齐全。",
            "（4）学校食堂服务周到。",
            "（5）学生课余活动多样。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求"
        group_ids = (
            ["rsg_clause_13"] * 3
            + ["rsg_clause_14"] * 3
            + ["rsg_clause_15"] * 6
        )
        units = _units_from_lines(lines, group_ids, section)
        prefilter_model = ScriptedContextPrefilterModel(
            context_route_response("EXTRACT")
        )
        request = _request_for_units(
            text,
            units,
            ScriptedClauseContextModel(),
            prefilter_mode="SHADOW",
            prefilter_model=prefilter_model,
            prefilter_max_units_per_request=3,
        )

        result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(prefilter_model.requests), 3)
        self.assertEqual(
            [
                [len(context.members) for context in request.clause_contexts]
                for request in prefilter_model.requests
            ],
            [[3], [3], [6]],
        )
        self.assertTrue(
            all(
                request.units == ()
                for request in prefilter_model.requests
            )
        )

    def test_v5_prefilter_checkpoint_resume_reuses_context_decision(
        self,
    ) -> None:
        lines = [
            "第十三条 学校介绍",
            "（1）学校现有多个本科专业。",
        ]
        text = "\n".join(lines)
        section = "九、录取原则、规则及要求 > 第十三条 学校介绍"
        units = _units_from_lines(
            lines,
            ["rsg_clause_13", "rsg_clause_13"],
            section,
        )
        store = InMemoryCheckpointStore()
        execution = CharterRuleExtractionExecutionContext(
            batch_id="batch-context-prefilter",
            model_id="model-context-prefilter",
            checkpoint_store=store,
        )
        first_prefilter = ScriptedContextPrefilterModel(
            context_route_response("SAFE_SKIP")
        )
        first_main = ScriptedClauseContextModel()
        first_request = _request_for_units(
            text,
            units,
            first_main,
            execution=execution,
            prefilter_mode="SHADOW",
            prefilter_model=first_prefilter,
        )

        first_result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(first_request)

        self.assertTrue(first_result.succeeded, first_result.failure)
        self.assertEqual(len(first_prefilter.requests), 1)
        self.assertEqual(len(first_main.requests), 1)
        checkpoints = store.load_batch("batch-context-prefilter")
        self.assertEqual(len(checkpoints), 1)
        self.assertTrue(
            all(
                observation["clause_context_id"]
                == first_prefilter.requests[0].clause_contexts[0].context_id
                for observation in first_result.prefilter_observations
            )
        )
        self.assertEqual(
            [
                dict(observation)
                for observation in checkpoints[0].prefilter_observations
            ],
            [
                dict(observation)
                for observation in first_result.prefilter_observations
            ],
        )
        self.assertTrue(
            all(
                observation.get("observed_at")
                for observation in first_result.prefilter_observations
            )
        )
        first_observed_at = {
            observation["observed_at"]
            for observation in first_result.prefilter_observations
        }
        self.assertEqual(len(first_observed_at), 1)

        second_prefilter = FailingContextPrefilterModel()
        second_main = ScriptedClauseContextModel()
        second_request = _request_for_units(
            text,
            units,
            second_main,
            execution=execution,
            prefilter_mode="SHADOW",
            prefilter_model=second_prefilter,
        )
        second_result = resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(second_request)

        self.assertTrue(second_result.succeeded, second_result.failure)
        self.assertEqual(second_prefilter.requests, [])
        self.assertEqual(second_main.requests, [])
        self.assertEqual(
            second_result.prefilter_observations,
            first_result.prefilter_observations,
        )
        self.assertEqual(
            {
                observation["observed_at"]
                for observation in second_result.prefilter_observations
            },
            first_observed_at,
        )


if __name__ == "__main__":
    unittest.main()
