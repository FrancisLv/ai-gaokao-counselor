from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from province_adapter import load_province_adapter
from rule_projection import project_rule_template


SCRIPT = Path(__file__).resolve().parents[1] / "charter_rule_extraction.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_source_unit_extraction",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ScriptedUnitModel:
    def __init__(self, respond):
        self.respond = respond
        self.requests = []

    def extract_units(self, request):
        self.requests.append(request)
        return self.respond(request)


def source_unit_request(
    text: str,
    model,
    *,
    extraction_version: str = "source-unit-v1",
    max_units_per_request: int = 12,
    plan_rows=None,
    unit_ids=(),
    parse_structure=None,
    parse_structure_sha256="",
    prompt_version: str = "v4",
    schema_key: str = "m8_rule_extract_units_v3",
):
    return MODULE.CharterRuleExtractionRequest(
        charter=MODULE.ParsedCharter(
            source_revision_id="revision-source-unit",
            title="来源单元测试大学2025年招生章程",
            school_name="来源单元测试大学",
            school_id="source-unit-test",
            university_id=1001,
            application_year=2025,
            provinces=("湖南",),
            categories=("物理类", "历史类"),
            batches=("本科批",),
            text=text,
            parse_structure=parse_structure,
            parse_structure_sha256=parse_structure_sha256,
        ),
        plan=MODULE.EnrollmentPlanSnapshot(
            rows=plan_rows or (
                {
                    "province": "湖南",
                    "year": 2025,
                    "category": "历史类",
                    "batch": "本科批",
                    "major_group": "（01）",
                    "major_code": "11",
                    "major_name": "英语",
                    "major_note": "",
                },
            ),
            province_adapter=load_province_adapter("湖南", 2025),
        ),
        policy=MODULE.CharterRuleExtractionPolicy(
            version=extraction_version,
            extraction_skill="明确限报表述形成硬规则。",
            max_units_per_request=max_units_per_request,
            prompt_version=prompt_version,
            schema_key=schema_key,
        ),
        rule_model=model,
        unit_ids=tuple(unit_ids),
    )


def semantic_rule_output(
    unit,
    *,
    major_names,
    requirement,
    required_profile_fields,
    rule_key="semantic-rule",
    rule_type="PHYSICAL_RESTRICTION",
    reason_code="SEMANTIC_RULE",
):
    return {
        "units": [
            {
                "unit_id": unit.unit_id,
                "disposition": "RULE",
                "rules": [
                    {
                        "rule_key": rule_key,
                        "rule_type": rule_type,
                        "scope_basis": "NAMED_MAJORS",
                        "major_names": list(major_names),
                        "major_scope_items": [
                            {
                                "relation": "DIRECT",
                                "source_name": name,
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                    }
                                ],
                            }
                            for name in major_names
                        ],
                        "required_profile_fields": list(
                            required_profile_fields
                        ),
                        "requirement": requirement,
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
                "review_note": "语义规则测试。",
            }
        ]
    }


class SourceUnitCharterRuleExtractionTests(unittest.TestCase):
    def test_exact_serious_disease_clause_becomes_global_health_prerequisite(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "全局健康前置条款必须由确定性代码识别，不应调用模型。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(result.candidates, ())
        self.assertEqual(len(result.unit_outcomes), 1)
        outcome = result.unit_outcomes[0]
        self.assertEqual(
            outcome.disposition,
            "GLOBAL_HEALTH_PREREQUISITE",
        )
        self.assertEqual(outcome.rules, ())
        self.assertEqual(outcome.advisories, ())
        self.assertEqual(len(outcome.global_health_prerequisites), 1)
        prerequisite = outcome.global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["policy_identity_id"],
            "national_physical_exam_guidance_2003",
        )
        self.assertEqual(
            prerequisite["policy_clause_path"],
            "article-1/item-1",
        )
        self.assertEqual(prerequisite["review_status"], "VERIFIED")
        self.assertEqual(
            prerequisite["match_method"],
            "DETERMINISTIC_EXACT_CLAUSE_TEXT",
        )
        self.assertEqual(
            prerequisite["revision_sha256"],
            "d1ad11b08bcce7b56e29618a62f55ba36e84eb2978f2198b84943308fa96b445",
        )
        self.assertEqual(len(prerequisite["clause_sha256"]), 64)
        self.assertEqual(
            prerequisite["evidence"][0]["quote"],
            text.strip(),
        )

    def test_complete_serious_disease_copy_matches_article_level_clause(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校不予录取："
            "1．严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。"
            "2．重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。"
            "3．严重的血液、内分泌及代谢系统疾病、风湿性疾病。"
            "4．重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。"
            "5．慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。"
            "6．结核病除下列情况外我校不予录取。"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "完整抄录的国家体检政策第一条不应调用模型。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        prerequisite = result.unit_outcomes[
            0
        ].global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["policy_clause_path"],
            "article-1",
        )
        self.assertEqual(
            prerequisite["review_status"],
            "VERIFIED",
        )

    def test_modified_serious_disease_clause_stays_pending_review(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病、严重心肌病、高血压病。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "未精确匹配的严重疾病条款也不应交给模型猜测政策条款。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        outcome = result.unit_outcomes[0]
        self.assertEqual(
            outcome.disposition,
            "GLOBAL_HEALTH_PREREQUISITE",
        )
        prerequisite = outcome.global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["match_method"],
            "UNRESOLVED",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_TEXT_MISMATCH",
        )
        self.assertEqual(prerequisite["policy_clause_id"], "")

    def test_global_health_prerequisite_is_pending_without_active_policy(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "缺少共享政策时应保留阻断状态，不应交给模型补政策正文。"
            )
        )
        request = source_unit_request(text, model)

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        prerequisite = result.unit_outcomes[
            0
        ].global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_UNAVAILABLE",
        )
        self.assertEqual(prerequisite["policy_identity_id"], "")

    def test_ambiguous_global_health_policy_match_stays_pending(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
        )
        catalog = MODULE.load_shared_policy_catalog_from_asset(
            Path(__file__).resolve().parents[2]
            / "data"
            / "policies"
            / "national-physical-exam-guidance-2003.json"
        )
        first = next(
            item
            for item in catalog
            if item.clause_path == "article-1/item-1"
        )
        duplicate = replace(
            first,
            policy_identity_id="another_physical_exam_guidance",
            policy_title="另一份体检指导意见",
            document_number="教学〔2099〕1号",
            aliases=("另一份指导意见",),
            revision_id="policy_revision_another_guidance",
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "多份共享政策同时匹配时不应自动验证或交给模型猜测。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(*catalog, duplicate),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        prerequisite = result.unit_outcomes[
            0
        ].global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_AMBIGUOUS",
        )
        self.assertEqual(prerequisite["policy_clause_id"], "")

    def test_multiple_exact_serious_disease_items_stay_pending(
        self,
    ) -> None:
        text = (
            "第一条 健康要求\n"
            "患有下列疾病者，学校可以不予录取："
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "多个严重疾病子项无法唯一映射到单一政策条款时不得自动验证。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        prerequisite = result.unit_outcomes[
            0
        ].global_health_prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_AMBIGUOUS",
        )
        self.assertEqual(prerequisite["policy_clause_id"], "")

    def test_same_clause_group_inherits_policy_and_merges_serious_disease_list(
        self,
    ) -> None:
        text = (
            "第一章 体检要求\n"
            "第一条 专业培养对身体及健康状况的要求\n"
            "考生身体健康状况要求参照《普通高等学校招生体检工作"
            "指导意见》及有关补充规定执行。\n"
            "一、患有下列疾病者，学校可以不予录取\n"
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
            "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。\n"
            "4、重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。\n"
            "5、慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。\n"
            "6、结核病除下列情况外可以不予录取。\n"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；\n"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；\n"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "同组前置政策引用已明确，严重疾病清单不应调用模型。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertGreater(len(result.source_units.units), 1)
        self.assertTrue(
            all(
                outcome.disposition == "GLOBAL_HEALTH_PREREQUISITE"
                for outcome in result.unit_outcomes
            )
        )
        prerequisites = [
            prerequisite
            for outcome in result.unit_outcomes
            for prerequisite in outcome.global_health_prerequisites
        ]
        self.assertEqual(len(prerequisites), len(result.source_units.units))
        self.assertEqual(
            {item["prerequisite_key"] for item in prerequisites},
            {prerequisites[0]["prerequisite_key"]},
        )
        merged = prerequisites[0]
        self.assertEqual(merged["review_status"], "VERIFIED")
        self.assertEqual(merged["scope_kind"], "NATIONAL_BASELINE")
        self.assertEqual(merged["match_method"], "DETERMINISTIC_GROUP_EXACT_TEXT")
        self.assertEqual(merged["policy_clause_path"], "article-1")
        self.assertEqual(
            set(merged["source_unit_ids"]),
            {unit.unit_id for unit in result.source_units.units},
        )
        self.assertEqual(
            len(merged["evidence"]),
            len(result.source_units.units),
        )
        self.assertEqual(result.candidates, ())

    def test_conventional_serious_disease_group_reconciles_model_unsupported(
        self,
    ) -> None:
        intro = (
            "录取考生体检要求要符合教育部《普通高等学校招生体检工作"
            "指导意见》及相关补充规定。"
        )
        heading = "（一）患有下列疾病者，学校不予录取"
        items = (
            "1.严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。",
            "2.重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。",
            "3.严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
            "4.重症或难治性癫痫或其他神经系统疾病;严重精神病未治愈、"
            "精神活性物质滥用和依赖。",
            "5.慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。",
            "6.结核病除下列情况外不予录取。",
        )
        exceptions = (
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；",
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；",
            "（3）淋巴腺结核已临床治愈无症状者。",
        )
        top = "十、考生体检要求"
        text = "\n".join((top, intro, heading, *items, *exceptions))

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            section: list[str],
            *,
            role: str = "BODY",
            article: str = "",
        ) -> dict:
            start = text.index(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": role,
                "section_path": section,
                "article_label": article,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        blocks = [
            block(
                "pblk_top",
                0,
                top,
                ["十、考生体检要求"],
                role="CONTEXT",
            ),
            block(
                "pblk_intro",
                1,
                intro,
                ["十、考生体检要求"],
            ),
            block(
                "pblk_disease_heading",
                2,
                heading,
                [
                    "十、考生体检要求",
                    "（一）患有下列疾病者，学校不予录取",
                ],
                role="CONTEXT",
            ),
        ]
        for index, item in enumerate(items, start=1):
            blocks.append(
                block(
                    f"pblk_disease_{index}",
                    len(blocks),
                    item,
                    [
                        "十、考生体检要求",
                        "（一）患有下列疾病者，学校不予录取",
                        f"{index}.",
                    ],
                    article=f"{index}.",
                )
            )
        for index, exception in enumerate(exceptions, start=1):
            blocks.append(
                block(
                    f"pblk_exception_{index}",
                    len(blocks),
                    exception,
                    [
                        "十、考生体检要求",
                        "（一）患有下列疾病者，学校不予录取",
                        "6.",
                    ],
                    article="6.",
                )
            )
        parse_structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "8"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": blocks,
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        unsupported_texts = {
            intro,
            heading,
            *items,
            *exceptions,
        }

        def respond(request):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": (
                            "UNSUPPORTED"
                            if unit.text in unsupported_texts
                            else "NOT_RELEVANT"
                        ),
                        "rules": [],
                        "review_note": (
                            "原文属于硬性健康资格限制，但受控画像字段"
                            "无法表达疾病情况。"
                            if unit.text in unsupported_texts
                            else "不形成普通规则。"
                        ),
                    }
                    for unit in request.units
                ]
            }

        model = ScriptedUnitModel(respond)
        request = replace(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v4",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V13,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
                parse_structure=parse_structure,
                parse_structure_sha256="f" * 64,
            ),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertTrue(model.requests)
        self.assertEqual(result.candidates, ())
        sent_texts = {
            unit.text
            for model_request in model.requests
            for unit in model_request.units
        }
        self.assertNotIn(intro, sent_texts)
        self.assertNotIn(heading, sent_texts)
        self.assertFalse(
            any(
                outcome.disposition == "UNSUPPORTED"
                for outcome in result.unit_outcomes
            )
        )
        structural_outcomes = {
            unit.text: outcome
            for unit, outcome in zip(
                result.source_units.units,
                result.unit_outcomes,
                strict=True,
            )
            if unit.text in {intro, heading}
        }
        self.assertEqual(
            {
                text: outcome.disposition
                for text, outcome in structural_outcomes.items()
            },
            {
                intro: "NOT_RELEVANT",
                heading: "NOT_RELEVANT",
            },
        )
        grouped = [
            (unit, outcome)
            for unit, outcome in zip(
                result.source_units.units,
                result.unit_outcomes,
                strict=True,
            )
            if unit.text in items or unit.text in exceptions
        ]
        self.assertEqual(len(grouped), len(items) + len(exceptions))
        self.assertTrue(
            all(
                outcome.disposition == "GLOBAL_HEALTH_PREREQUISITE"
                for _, outcome in grouped
            )
        )
        prerequisites = [
            outcome.global_health_prerequisites[0]
            for _, outcome in grouped
        ]
        self.assertEqual(
            {item["prerequisite_key"] for item in prerequisites},
            {prerequisites[0]["prerequisite_key"]},
        )
        self.assertEqual(
            prerequisites[0]["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisites[0]["match_error_code"],
            "GLOBAL_HEALTH_POLICY_TEXT_MISMATCH",
        )
        not_relevant_model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型判断不属于规则。",
                    }
                    for unit in request.units
                ]
            }
        )
        not_relevant_result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(
            replace(request, rule_model=not_relevant_model)
        )
        self.assertTrue(
            not_relevant_result.succeeded,
            not_relevant_result.failure,
        )
        self.assertFalse(
            any(
                outcome.disposition
                == "GLOBAL_HEALTH_PREREQUISITE"
                for outcome in not_relevant_result.unit_outcomes
            )
        )

    def test_standalone_global_health_policy_reference_is_not_closed(
        self,
    ) -> None:
        intro = (
            "录取考生体检要求要符合教育部《普通高等学校招生体检工作"
            "指导意见》及相关补充规定。"
        )
        text = f"十、考生体检要求\n{intro}"
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "UNSUPPORTED",
                        "rules": [],
                        "review_note": "缺少具体疾病清单，需人工确认。",
                    }
                    for unit in request.units
                ]
            }
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        sent_texts = {
            unit.text
            for model_request in model.requests
            for unit in model_request.units
        }
        self.assertIn(intro, sent_texts)
        intro_outcome = next(
            outcome
            for unit, outcome in zip(
                result.source_units.units,
                result.unit_outcomes,
                strict=True,
            )
            if unit.text == intro
        )
        self.assertEqual(
            intro_outcome.disposition,
            "UNSUPPORTED",
        )

    def test_model_unsupported_health_structure_is_reconciled(
        self,
    ) -> None:
        top = "十、考生体检要求"
        intro = (
            "录取考生体检要求要符合教育部《普通高等学校招生体检工作"
            "指导意见》及相关补充规定。"
        )
        heading = "（一）患有下列疾病者，学校不予录取"
        items = (
            "1.严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。",
            "2.重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。",
        )
        text = "\n".join((top, intro, heading, *items))

        def unit(unit_id: str, section: str, value: str):
            start = text.index(value)
            return MODULE.RuleSourceUnit(
                unit_id=unit_id,
                clause_group_id=f"group_{unit_id}",
                source_section=section,
                start=start,
                end=start + len(value),
                text=value,
                text_sha256=MODULE.sha256_text(value),
                unit_type="ARTICLE",
            )

        subsection = f"{top} > {heading}"
        units = (
            unit("unit_intro", top, intro),
            unit("unit_heading", subsection, heading),
            unit("unit_item_1", f"{subsection} > 1.", items[0]),
            unit("unit_item_2", f"{subsection} > 2.", items[1]),
        )
        request = replace(
            source_unit_request(
                text,
                ScriptedUnitModel(lambda request: self.fail("不应调用模型")),
            ),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )
        extractor = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor

        outcomes, candidates = (
            extractor._reconcile_model_global_health_scope_outcomes(
                request=request,
                units=units,
                outcomes=[],
                candidates=[],
                scoped_outcomes={},
                original_outcomes={},
                model_unsupported_unit_ids={
                    item.unit_id for item in units
                },
            )
        )

        by_id = {outcome.unit_id: outcome for outcome in outcomes}
        self.assertEqual(candidates, [])
        self.assertEqual(
            by_id["unit_intro"].disposition,
            "NOT_RELEVANT",
        )
        self.assertEqual(
            by_id["unit_heading"].disposition,
            "NOT_RELEVANT",
        )
        self.assertEqual(
            by_id["unit_item_1"].disposition,
            "GLOBAL_HEALTH_PREREQUISITE",
        )
        self.assertEqual(
            by_id["unit_item_2"].disposition,
            "GLOBAL_HEALTH_PREREQUISITE",
        )
        self.assertEqual(
            by_id["unit_item_1"].global_health_prerequisites[0][
                "prerequisite_key"
            ],
            by_id["unit_item_2"].global_health_prerequisites[0][
                "prerequisite_key"
            ],
        )

    def test_professional_health_section_does_not_trigger_global_gate(
        self,
    ) -> None:
        catalog = MODULE.load_shared_policy_catalog_from_asset(
            Path(__file__).resolve().parents[2]
            / "data"
            / "policies"
            / "national-physical-exam-guidance-2003.json"
        )
        match = MODULE.match_global_health_prerequisite_group(
            (
                "录取考生体检要求要符合教育部《普通高等学校招生体检"
                "工作指导意见》及相关补充规定。",
                "（二）患有下列疾病者，学校有关专业不予录取",
                "1.轻度色觉异常（俗称色弱）不能录取的专业："
                "化学类、生物科学类。",
                "2.色觉异常II度（俗称色盲）不能录取的专业："
                "美术学、绘画。",
            ),
            catalog,
        )
        self.assertFalse(match.detected)

    def test_incomplete_policy_name_keeps_whole_clause_group_pending_review(
        self,
    ) -> None:
        text = (
            "第一条 专业培养对身体及健康状况的要求\n"
            "考生身体健康状况要求参照《指导意见》及有关补充规定执行。\n"
            "一、患有下列疾病者，学校可以不予录取\n"
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
            "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。\n"
            "4、重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。\n"
            "5、慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。\n"
            "6、结核病除下列情况外可以不予录取。\n"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；\n"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；\n"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "政策名称不完整时不能自动确认，也不能交给模型猜测。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(result.candidates, ())
        self.assertTrue(
            all(
                outcome.disposition == "GLOBAL_HEALTH_PREREQUISITE"
                for outcome in result.unit_outcomes
            )
        )
        prerequisites = [
            prerequisite
            for outcome in result.unit_outcomes
            for prerequisite in outcome.global_health_prerequisites
        ]
        self.assertEqual(
            {item["prerequisite_key"] for item in prerequisites},
            {prerequisites[0]["prerequisite_key"]},
        )
        prerequisite = prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_REFERENCE_INCOMPLETE",
        )
        self.assertEqual(
            prerequisite["scope_kind"],
            "UNRESOLVED",
        )
        self.assertEqual(
            len(prerequisite["source_unit_ids"]),
            len(result.source_units.units),
        )

    def test_school_custom_serious_disease_stays_school_specific_pending(
        self,
    ) -> None:
        text = (
            "第一条 专业培养对身体及健康状况的要求\n"
            "考生身体健康状况要求参照《普通高等学校招生体检工作"
            "指导意见》及有关补充规定执行。\n"
            "一、患有下列疾病者，学校可以不予录取\n"
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
            "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。\n"
            "4、重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。\n"
            "5、慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。\n"
            "6、结核病除下列情况外可以不予录取。\n"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；\n"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；\n"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
            "7、本校自行认定的其他不适合录取的严重疾病。\n"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "学校自定义疾病不能自动归入全国健康基线，也不能交给模型猜测。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(result.candidates, ())
        self.assertTrue(
            all(
                outcome.disposition == "GLOBAL_HEALTH_PREREQUISITE"
                for outcome in result.unit_outcomes
            )
        )
        prerequisites = [
            prerequisite
            for outcome in result.unit_outcomes
            for prerequisite in outcome.global_health_prerequisites
        ]
        self.assertEqual(
            {item["prerequisite_key"] for item in prerequisites},
            {prerequisites[0]["prerequisite_key"]},
        )
        prerequisite = prerequisites[0]
        self.assertEqual(
            prerequisite["review_status"],
            "PENDING_REVIEW",
        )
        self.assertEqual(
            prerequisite["scope_kind"],
            "SCHOOL_SPECIFIC",
        )
        self.assertEqual(
            prerequisite["match_error_code"],
            "GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC",
        )

    def test_cross_article_contextual_reference_does_not_inherit(
        self,
    ) -> None:
        disease_list = (
            "一、患有下列疾病者，学校可以不予录取\n"
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
            "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。\n"
            "4、重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。\n"
            "5、慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。\n"
            "6、结核病除下列情况外可以不予录取。\n"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；\n"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；\n"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
        )
        text = (
            "第一章 体检要求\n"
            "第十一条 身体健康状况\n"
            "考生身体健康状况要求参照《普通高等学校招生体检工作"
            "指导意见》及有关补充规定执行。\n"
            f"{disease_list}"
            "第十二条 另一项健康要求\n"
            "考生继续参照上述体检指导意见执行。\n"
            f"{disease_list}"
        )
        model = ScriptedUnitModel(
            lambda request: self.fail(
                "跨条款的上下文指代不能继承政策引用，也不应交给模型猜测。"
            )
        )
        request = replace(
            source_unit_request(text, model),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(result.candidates, ())
        prerequisites = {
            outcome.global_health_prerequisites[0]["prerequisite_key"]:
            outcome.global_health_prerequisites[0]
            for outcome in result.unit_outcomes
            if outcome.global_health_prerequisites
        }
        self.assertEqual(len(prerequisites), 2)
        verified = [
            prerequisite
            for prerequisite in prerequisites.values()
            if prerequisite["review_status"] == "VERIFIED"
        ]
        pending = [
            prerequisite
            for prerequisite in prerequisites.values()
            if prerequisite["review_status"] == "PENDING_REVIEW"
        ]
        self.assertEqual(len(verified), 1)
        self.assertEqual(len(pending), 1)
        self.assertEqual(
            pending[0]["match_error_code"],
            "GLOBAL_HEALTH_POLICY_REFERENCE_INCOMPLETE",
        )
        self.assertTrue(
            set(verified[0]["source_unit_ids"]).isdisjoint(
                pending[0]["source_unit_ids"]
            )
        )

    def test_baicheng_article_11_merges_baseline_and_keeps_color_rules(
        self,
    ) -> None:
        text = (
            "第十一条  专业培养对身体及健康状况的要求\n"
            "考生身体健康状况要求参照教育部、原卫生部、中国残疾人联合会"
            "制定的《普通高等学校招生体检工作指导意见》及有关补充规定执行。\n"
            "一、患有下列疾病者，学校不予录取\n"
            "1、严重心脏病（先天性心脏病经手术治愈，或房室间隔缺损"
            "分流量少，动脉导管未闭返流血量少，经二级以上医院专科检查"
            "确定无需手术者除外）、心肌病、高血压病。\n"
            "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。\n"
            "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。\n"
            "4、重症或难治性癫痫或其他神经系统疾病；严重精神病未治愈、"
            "精神活性物质滥用和依赖。\n"
            "5、慢性肝炎病人并且肝功能不正常者"
            "（肝炎病原携带者但肝功能正常者除外）。\n"
            "6、结核病除下列情况外可以不予录取。\n"
            "（1）原发型肺结核、浸润性肺结核已硬结稳定；"
            "结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；\n"
            "（2）一切肺外结核（肾结核、骨结核、腹膜结核等）、"
            "血行性播散型肺结核治愈后一年以上未复发，经二级以上医院"
            "（或结核病防治所）专科检查无变化者；\n"
            "（3）淋巴腺结核已临床治愈无症状者。\n"
            "二、患有下列疾病者，有关专业不予录取\n"
            "1、轻度色觉异常（俗称色弱）不能录取的专业："
            "化学、应用化学、生物科学、生物技术、学前教育、体育教育；\n"
            "2、色觉异常Ⅱ度（俗称色盲）不能录取的专业，"
            "除同轻度色觉异常外，还包括：美术学、地理科学；\n"
            "3、不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业；"
            "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，"
            "还包括：计算机科学与技术专业。\n"
        )
        model_calls: list[tuple[str, ...]] = []

        class Model:
            def extract_units(self, request):
                model_calls.append(
                    tuple(unit.text for unit in request.units)
                )
                return {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "由确定性体检规则兜底。",
                        }
                        for unit in request.units
                    ]
                }

        request = replace(
            source_unit_request(text, Model()),
            plan=MODULE.EnrollmentPlanSnapshot(rows=()),
            shared_policy_catalog=(
                MODULE.load_shared_policy_catalog_from_asset(
                    Path(__file__).resolve().parents[2]
                    / "data"
                    / "policies"
                    / "national-physical-exam-guidance-2003.json"
                )
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertTrue(model_calls)
        self.assertFalse(
            any(
                "严重心脏病" in text
                for request_units in model_calls
                for text in request_units
            )
        )
        global_outcomes = [
            outcome
            for outcome in result.unit_outcomes
            if outcome.disposition == "GLOBAL_HEALTH_PREREQUISITE"
        ]
        self.assertEqual(len(global_outcomes), 10)
        prerequisites = {
            outcome.global_health_prerequisites[0]["prerequisite_key"]:
            outcome.global_health_prerequisites[0]
            for outcome in global_outcomes
        }
        self.assertEqual(len(prerequisites), 1)
        prerequisite = next(iter(prerequisites.values()))
        self.assertEqual(
            prerequisite["review_status"],
            "VERIFIED",
        )
        self.assertEqual(
            prerequisite["scope_kind"],
            "NATIONAL_BASELINE",
        )
        self.assertEqual(
            prerequisite["policy_clause_path"],
            "article-1",
        )
        self.assertEqual(
            set(prerequisite["source_unit_ids"]),
            {outcome.unit_id for outcome in global_outcomes},
        )
        global_unit_ids = {
            outcome.unit_id for outcome in global_outcomes
        }
        self.assertTrue(
            all(
                str(candidate.get("source_unit_id") or "")
                not in global_unit_ids
                for candidate in result.candidates
            )
        )
        color_rules = {
            (
                str(
                    (
                        (candidate.get("normalized_rule") or {}).get(
                            "expression"
                        )
                        or {}
                    ).get("field")
                    or ""
                ),
                str(
                    (
                        (candidate.get("normalized_rule") or {}).get(
                            "expression"
                        )
                        or {}
                    ).get("value")
                    or ""
                ),
            )
            for candidate in result.candidates
        }
        self.assertIn(
            ("physical_exam.color_vision", "COLOR_WEAK"),
            color_rules,
        )
        self.assertIn(
            ("physical_exam.color_vision", "COLOR_BLIND"),
            color_rules,
        )
        self.assertIn(
            ("physical_exam.color_discrimination", "IMPAIRED"),
            color_rules,
        )

    def test_default_policy_uses_semantic_requirement_contract(self) -> None:
        policy = MODULE.CharterRuleExtractionPolicy(
            version="source-unit-v3"
        )

        self.assertEqual(policy.prompt_version, "v11")
        self.assertEqual(
            policy.schema_key,
            "m8_rule_extract_units_v8",
        )
        self.assertEqual(
            MODULE.SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
            "v12",
        )
        self.assertEqual(policy.max_output_tokens, 8192)
        self.assertEqual(
            policy.truncation_retry_max_output_tokens,
            16384,
        )
        self.assertEqual(policy.max_validation_feedback_retries, 2)

    def test_attempt_budget_adds_recovery_headroom_from_batch_count(
        self,
    ) -> None:
        policy = MODULE.CharterRuleExtractionPolicy(
            version="source-unit-v1",
            max_units_per_request=12,
        )
        self.assertEqual(
            MODULE.source_unit_model_attempt_limit(policy, 764),
            84,
        )
        self.assertEqual(
            MODULE.source_unit_model_attempt_limit(policy, 24),
            14,
        )
        self.assertEqual(
            MODULE.source_unit_batch_attempt_limit(policy, 12),
            11,
        )

    def test_extractor_uses_policy_unitization_and_hard_cue_versions(
        self,
    ) -> None:
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "版本测试。",
                    }
                    for unit in request.units
                ]
            }
        )
        request = source_unit_request("第一条 学校地址\n长沙。\n", model)
        request = replace(
            request,
            policy=replace(
                request.policy,
                unitization_version="source-units-v9",
                hard_cue_inventory_version="hard-cues-v7",
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertEqual(
            result.source_units.unitization_version,
            "source-units-v9",
        )
        self.assertEqual(
            result.hard_cue_inventory.version,
            "hard-cues-v7",
        )

    def test_extraction_scope_only_sends_requested_units_to_the_model(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第二条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
        )
        all_units = MODULE.enumerate_rule_source_units(
            revision_id="revision-source-unit",
            text=text,
        ).units
        requested_unit = next(
            unit for unit in all_units if "英语专业" in unit.text
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "测试指定单元范围。",
                    }
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                unit_ids=(requested_unit.unit_id,),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(
            [unit.unit_id for unit in model.requests[0].units],
            [requested_unit.unit_id],
        )
        self.assertEqual(
            [unit.unit_id for unit in result.source_units.units],
            [unit.unit_id for unit in all_units],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            [requested_unit.unit_id],
        )

    def test_same_semantics_in_one_clause_group_merges_evidence(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "（一）英语专业限招英语语种考生。\n"
            "（二）英语专业仅招收英语语种考生。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "英语专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "章节标题不是规则。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": f"english-{unit.unit_id}",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "SUPPORT",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "明确英语语种限制。",
                    }
                )
            return {"units": units}

        request = source_unit_request(text, ScriptedUnitModel(respond))
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(len(result.semantic_rules), 1)
        group = result.semantic_rules[0]
        self.assertEqual(group["merged_candidate_count"], 2)
        self.assertEqual(group["merged_evidence_count"], 4)
        self.assertEqual(len(result.rule_templates), 1)
        self.assertEqual(
            {
                candidate["semantic_rule_id"]
                for candidate in result.candidates
            },
            {group["semantic_rule_id"]},
        )
        self.assertEqual(
            sum(
                bool(candidate["semantic_representative"])
                for candidate in result.candidates
            ),
            1,
        )
        self.assertEqual(
            group["representative_rule_template_id"],
            result.rule_templates[0]["template_id"],
        )

    def test_same_condition_with_different_compiled_scope_stays_split(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "（一）英语专业限招英语语种考生。\n"
            "（二）商务英语专业限招英语语种考生。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "章节标题不是规则。",
                        }
                    )
                    continue
                major_name = (
                    "商务英语" if "商务英语" in unit.text else "英语"
                )
                rule_key = (
                    "business-english-language"
                    if major_name == "商务英语"
                    else "english-language"
                )
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": rule_key,
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [major_name],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "SUPPORT",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "明确专业语种限制。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "英语",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（02）",
                        "major_code": "12",
                        "major_name": "商务英语",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 2)
        self.assertEqual(
            len(result.semantic_rules),
            2,
            [
                {
                    "compile_status": candidate["compile_status"],
                    "compile_reason": candidate["compile_reason"],
                    "scope_status": (
                        candidate.get("scope_compilation") or {}
                    ).get("status"),
                }
                for candidate in result.candidates
            ],
        )
        self.assertEqual(len(result.rule_templates), 2)
        self.assertEqual(
            {
                tuple(
                    (
                        offer["major_group"],
                        offer["major_code"],
                        offer["major_name"],
                    )
                    for offer in group["canonical_major_scope"][
                        "compiled_offers"
                    ]
                )
                for group in result.semantic_rules
            },
            {
                (("（01）", "11", "英语"),),
                (("（02）", "12", "商务英语"),),
            },
        )

    def test_model_supplied_major_codes_are_rejected(self) -> None:
        text = "第一条 外语要求\n商务英语专业限招英语语种考生。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "business-english-language",
                                "rule_type": "OTHER_HARD",
                                "scope": {
                                    "major_group": "（02）",
                                    "major_code": "12",
                                },
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["商务英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    }
                                ],
                            }
                        ],
                        "review_note": "模型越权给出计划代码。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(result.candidates, ())
        self.assertEqual(result.unit_outcomes[0].disposition, "UNSUPPORTED")
        self.assertEqual(
            result.unit_outcomes[0].failure_code,
            "RULE_MODEL_OUTPUT_MALFORMED",
        )
        self.assertEqual(
            [len(request.units) for request in model.requests],
            [1, 1, 1],
        )

    def test_provider_interruption_is_retryable_infrastructure_failure(
        self,
    ) -> None:
        text = (
            "第一条 学校地址\n长沙市。\n"
            "第二条 招生电话\n联系电话：12345678。\n"
        )
        call_count = 0

        def respond(request):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return {
                    "units": [
                        {
                            "unit_id": request.units[0].unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "已完成。",
                        }
                    ]
                }
            raise MODULE.RuleModelUnavailable("供应商请求中断")

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                max_units_per_request=1,
            )
        )

        self.assertFalse(result.succeeded)
        self.assertIsNotNone(result.failure)
        self.assertEqual(
            result.failure.code,
            "RULE_MODEL_UNAVAILABLE",
        )
        self.assertIsInstance(
            result.failure.cause,
            MODULE.RuleModelUnavailable,
        )
        self.assertEqual(result.unit_outcomes, ())
        self.assertEqual(result.candidates, ())
        self.assertEqual(
            [len(request.units) for request in model.requests],
            [1, 1, 1],
        )

    def test_schema_retry_can_use_headroom_beyond_normal_batch_count(
        self,
    ) -> None:
        text = "\n".join(
            f"第{index}条 说明\n这是第{index}条说明。"
            for index in range(1, 66)
        )
        call_count = 0
        schema_failed = False

        def respond(request):
            nonlocal call_count, schema_failed
            call_count += 1
            if call_count == 60 and not schema_failed:
                schema_failed = True
                raise MODULE.RuleModelSchemaRejected("schema rejected")
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "一般说明。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                max_units_per_request=1,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 65)
        self.assertEqual(call_count, 66)
        self.assertFalse(
            any(
                outcome.failure_code == "RULE_MODEL_ATTEMPT_LIMIT"
                for outcome in result.unit_outcomes
            )
        )

    def test_schema_failure_uses_bounded_validation_feedback_retries(
        self,
    ) -> None:
        text = (
            "第一条 正常说明\n学校地址在长沙。\n"
            "第二条 坏规则\n某项尚不受支持的资格要求。\n"
            "第三条 正常说明\n学校地址在广州。\n"
        )
        bad_singleton_calls = 0

        def respond(request):
            nonlocal bad_singleton_calls
            if len(request.units) > 1:
                raise MODULE.RuleModelSchemaRejected(
                    "same schema failure"
                )
            if "坏规则" in request.units[0].text:
                bad_singleton_calls += 1
                raise MODULE.RuleModelSchemaRejected(
                    "same schema failure"
                )
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "一般说明。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model)
        )

        self.assertTrue(result.succeeded, result.failure)
        failed = next(
            outcome
            for outcome in result.unit_outcomes
            if outcome.failure_code == "RULE_MODEL_SCHEMA_REJECTED"
        )
        self.assertEqual(failed.disposition, "UNSUPPORTED")
        self.assertEqual(bad_singleton_calls, 3)
        feedback_requests = [
            request
            for request in model.requests
            if request.validation_feedback
        ]
        self.assertEqual(len(feedback_requests), 2)
        self.assertTrue(
            all(
                "same schema failure" in request.validation_feedback
                for request in feedback_requests
            )
        )

    def test_repeated_ambiguous_evidence_stops_after_bounded_feedback(
        self,
    ) -> None:
        text = (
            "第一条 正常说明\n学校地址在长沙。\n"
            "第二条 坏证据\n某条证据无法唯一定位。\n"
            "第三条 正常说明\n学校地址在广州。\n"
        )
        bad_singleton_calls = 0

        def respond(request):
            nonlocal bad_singleton_calls
            if len(request.units) > 1:
                raise MODULE.RuleEvidenceAmbiguous(
                    "same evidence failure"
                )
            if "坏证据" in request.units[0].text:
                bad_singleton_calls += 1
                raise MODULE.RuleEvidenceAmbiguous(
                    "same evidence failure"
                )
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "一般说明。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model)
        )

        self.assertTrue(result.succeeded, result.failure)
        failed = next(
            outcome
            for outcome in result.unit_outcomes
            if outcome.failure_code == "EVIDENCE_QUOTE_AMBIGUOUS"
        )
        self.assertEqual(failed.disposition, "UNSUPPORTED")
        self.assertEqual(bad_singleton_calls, 3)
        feedback_requests = [
            request
            for request in model.requests
            if (
                len(request.units) == 1
                and "坏证据" in request.units[0].text
                and request.validation_feedback
            )
        ]
        self.assertEqual(len(feedback_requests), 2)
        self.assertTrue(
            all(
                "证据引用无法在来源单元中唯一定位"
                in request.validation_feedback
                for request in feedback_requests
            )
        )

    def test_schema_failure_isolates_reported_unit_without_binary_split(
        self,
    ) -> None:
        text = (
            "第一条 正常说明\n学校地址在长沙。\n"
            "第二条 坏规则\n某项尚不受支持的资格要求。\n"
            "第三条 正常说明\n学校地址在广州。\n"
        )

        def respond(request):
            bad = next(
                (
                    unit
                    for unit in request.units
                    if "坏规则" in unit.text
                ),
                None,
            )
            if bad is not None:
                raise MODULE.RuleModelSchemaRejected(
                    "供应商输出不符合已注册 response schema",
                    invalid_unit_ids=(bad.unit_id,),
                )
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "一般说明。",
                    }
                    for unit in request.units
                ]
            }

        for concurrency in (1, 2):
            with self.subTest(concurrency=concurrency):
                model = ScriptedUnitModel(respond)
                request = source_unit_request(text, model)
                request = replace(
                    request,
                    policy=replace(
                        request.policy,
                        batch_concurrency=concurrency,
                    ),
                )
                result = MODULE.resolve_extraction_version(
                    "source-unit-v1"
                ).extractor.extract(request)

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(
                    [
                        len(model_request.units)
                        for model_request in model.requests
                    ],
                    [3, 2, 1, 1],
                )
                failed = next(
                    outcome
                    for outcome in result.unit_outcomes
                    if outcome.failure_code
                    == "RULE_MODEL_SCHEMA_REJECTED"
                )
                self.assertEqual(
                    {
                        outcome.disposition
                        for outcome in result.unit_outcomes
                        if outcome.unit_id != failed.unit_id
                    },
                    {"NOT_RELEVANT"},
                )
                self.assertIn("坏规则", next(
                    unit.text
                    for unit in result.source_units.units
                    if unit.unit_id == failed.unit_id
                ))

    def test_school_level_model_request_does_not_receive_plan_context(
        self,
    ) -> None:
        text = "第一条 外语要求\n商务英语专业限招英语语种考生。\n"

        def respond(request):
            self.assertEqual(request.candidate_plan_text, "")
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "business-english-language",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["商务英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "MAJOR_SCOPE",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "SUPPORT",
                                    }
                                ],
                            }
                        ],
                        "review_note": "明确商务英语。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "英语",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（02）",
                        "major_code": "12",
                        "major_name": "商务英语",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（03）",
                        "major_code": "13",
                        "major_name": "计算机科学与技术",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            len(result.candidates),
            1,
            (result.unit_outcomes, result.failure),
        )
        candidate = result.candidates[0]
        compilation = candidate["scope_compilation"]
        self.assertEqual(compilation["status"], "COMPILED")
        self.assertEqual(
            [
                (
                    offer["category"],
                    offer["batch"],
                    offer["major_group"],
                    offer["major_code"],
                    offer["major_name"],
                )
                for offer in compilation["offers"]
            ],
            [("历史类", "本科批", "（02）", "12", "商务英语")],
        )
        self.assertNotIn(
            "major_codes",
            candidate["normalized_rule"].get("scope", {}),
        )
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        self.assertTrue(candidate.get("rule_template_id"))
        self.assertEqual(len(result.rule_templates), 1)
        self.assertEqual(
            result.rule_templates[0]["major_names"],
            ["商务英语"],
        )
        self.assertEqual(
            candidate["rule_template_id"],
            result.rule_templates[0]["template_id"],
        )

    def test_empty_scope_without_all_major_evidence_needs_review(self) -> None:
        text = "第一条 资格要求\n不符合者不予录取。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "unscoped-hard-rule",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "required_profile_fields": ["gender"],
                                "expression": {
                                    "op": "EQ",
                                    "field": "gender",
                                    "value": "FEMALE",
                                },
                                "reason_code": "GENDER_RESTRICTION",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "不符合者不予录取。",
                                        "role": "SUPPORT",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "不符合者不予录取。",
                                        "role": "MAJOR_SCOPE",
                                    }
                                ],
                            }
                        ],
                        "review_note": "模型省略了专业范围。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(
            candidate["scope_compilation"]["status"],
            "NEEDS_REVIEW",
        )
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(candidate["requires_manual_review"])
        self.assertIn(
            "ALL_MAJORS_EVIDENCE_REQUIRED",
            candidate["compile_reason"],
        )
        self.assertEqual(len(result.rule_templates), 1)
        self.assertEqual(result.rule_templates[0]["major_names"], [])
        self.assertEqual(
            candidate["rule_template_id"],
            result.rule_templates[0]["template_id"],
        )

    def test_complete_batch_returns_exactly_one_disposition_per_requested_unit(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第二条 体检提醒\n"
            "建议色弱考生慎重报考。\n"
            "第三条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
        )

        def respond(request):
            hard, advisory, irrelevant = request.units
            return {
                "units": [
                    {
                        "unit_id": hard.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-language-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": "FOREIGN_LANGUAGE_MISMATCH",
                                "evidence": [
                                    {
                                        "source_unit_id": hard.unit_id,
                                        "quote": "英语专业限招英语语种考生。",
                                        "role": "SUPPORT",
                                    },
                                    {
                                        "source_unit_id": hard.unit_id,
                                        "quote": "英语专业限招英语语种考生。",
                                        "role": "MAJOR_SCOPE",
                                    }
                                ],
                            }
                        ],
                        "review_note": "明确限招英语语种。",
                    },
                    {
                        "unit_id": advisory.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "review_note": "仅为提醒，不形成硬规则。",
                    },
                    {
                        "unit_id": irrelevant.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "学校地址与资格无关。",
                    },
                ]
            }

        model = ScriptedUnitModel(respond)
        request = source_unit_request(text, model)

        selected = MODULE.resolve_extraction_version("source-unit-v1")
        result = selected.extractor.extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(result.extraction_version, "source-unit-v1")
        self.assertEqual(result.source_unit_count, 3)
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes],
            ["RULE", "ADVISORY", "NOT_RELEVANT"],
        )
        self.assertEqual(
            [outcome.unit_id for outcome in result.unit_outcomes],
            [unit.unit_id for unit in model.requests[0].units],
        )
        self.assertEqual([len(outcome.rules) for outcome in result.unit_outcomes], [1, 0, 0])
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            result.candidates[0]["source_unit_id"],
            result.unit_outcomes[0].unit_id,
        )
        self.assertNotIn("chunk_id", result.candidates[0])
        self.assertFalse(hasattr(result, "chunk_count"))

    def test_advisory_unit_returns_structured_risk_advisories(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 体检提醒\n"
            "色盲、色弱谨慎填报的专业：农学、园艺。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": "色盲、色弱",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["农学", "园艺"],
                                "audience_field": (
                                    "physical_exam.color_vision"
                                ),
                                "audience_values": [
                                    "COLOR_WEAK",
                                    "COLOR_BLIND",
                                ],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "色盲、色弱谨慎填报的专业："
                                            "农学、园艺。"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "色盲、色弱谨慎填报的专业："
                                            "农学、园艺。"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    }
                                ],
                            }
                        ],
                        "review_note": "学校体检提醒。",
                    }
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "physical_exam.color_vision": {
                        "value_type": "STRING",
                        "allowed_values": [
                            "NORMAL",
                            "COLOR_WEAK",
                            "COLOR_BLIND",
                        ],
                    },
                },
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(advisory["kind"], "HEALTH")
        self.assertEqual(advisory["severity"], "CAUTION")
        self.assertEqual(
            advisory["message"],
            "色盲、色弱考生请谨慎填报。",
        )
        self.assertEqual(advisory["major_names"], ["农学", "园艺"])
        self.assertTrue(advisory["advisory_key"].startswith("advisory_"))
        self.assertEqual(result.candidates, ())

    def test_named_advisory_rebuilds_incomplete_major_scope_evidence(
        self,
    ) -> None:
        raw_major_names = [
            "生物工程",
            "动物科学",
            "动物医学",
            "应用心理学",
            "生态学",
            "食品科学与工程（含中外合作办学）",
            "农学",
            "园艺",
            "植物保护",
            "茶学",
            "农业资源与环境",
            "水产养殖学",
            "材料化学",
            "环境工程",
            "体育教育",
            "视觉传达设计",
            "环境设计",
            "产品设计",
        ]
        text = (
            "第一章 招生专业及录取要求\n"
            "第十六条 体检提醒\n"
            "2、色盲、色弱谨慎填报的专业："
            + "、".join(raw_major_names)
            + "。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "谨慎填报" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "advisories": [],
                            "review_note": "章节标题。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": "色盲、色弱",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": list(raw_major_names),
                                "audience_field": (
                                    "physical_exam.color_vision"
                                ),
                                "audience_values": [
                                    "COLOR_WEAK",
                                    "COLOR_BLIND",
                                ],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "生物工程、动物科学",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "学校体检提醒。",
                    }
                )
            return {
                "units": units,
            }

        model = ScriptedUnitModel(respond)
        request = source_unit_request(
            text,
            model,
            extraction_version="source-unit-v3",
            prompt_version="v5",
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "physical_exam.color_vision": {
                        "value_type": "STRING",
                        "allowed_values": [
                            "NORMAL",
                            "COLOR_WEAK",
                            "COLOR_BLIND",
                        ],
                    },
                },
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        outcome = next(
            outcome
            for outcome in result.unit_outcomes
            if outcome.disposition == "ADVISORY"
        )
        self.assertEqual(outcome.disposition, "ADVISORY")
        advisory = outcome.advisories[0]
        self.assertEqual(
            advisory["major_names"],
            [
                *raw_major_names[:5],
                "食品科学与工程",
                *raw_major_names[6:],
            ],
        )
        scope_evidence = next(
            item
            for item in advisory["evidence"]
            if item["role"] == "MAJOR_SCOPE"
        )
        source_unit = next(
            unit
            for unit in model.requests[0].units
            if "谨慎填报" in unit.text
        )
        self.assertEqual(
            scope_evidence["quote"],
            source_unit.text[
                scope_evidence["start_offset"]:
                scope_evidence["end_offset"]
            ],
        )
        for name in raw_major_names:
            self.assertIn(name, scope_evidence["quote"])
        self.assertEqual(len(model.requests), 1)

    def test_partial_batch_reuses_valid_unit_and_isolates_bad_advisory(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 学校地址\n"
            "学校地址在长沙。\n"
            "第二条 体检提醒\n"
            "色盲、色弱谨慎填报的专业：农学、园艺。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "谨慎填报" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "advisories": [],
                            "review_note": "地址与资格无关。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": "色盲、色弱",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["农学", "不存在的专业"],
                                "audience_field": (
                                    "physical_exam.color_vision"
                                ),
                                "audience_values": [
                                    "COLOR_WEAK",
                                    "COLOR_BLIND",
                                ],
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
                        "review_note": "体检提醒。",
                    }
                )
            return {"units": units}

        for concurrency in (1, 2):
            with self.subTest(concurrency=concurrency):
                model = ScriptedUnitModel(respond)
                request = source_unit_request(
                    text,
                    model,
                    extraction_version="source-unit-v3",
                    prompt_version="v5",
                )
                request = replace(
                    request,
                    policy=replace(
                        request.policy,
                        batch_concurrency=concurrency,
                        profile_fields={
                            "physical_exam.color_vision": {
                                "value_type": "STRING",
                                "allowed_values": [
                                    "NORMAL",
                                    "COLOR_WEAK",
                                    "COLOR_BLIND",
                                ],
                            },
                        },
                    ),
                )

                result = MODULE.resolve_extraction_version(
                    "source-unit-v3"
                ).extractor.extract(request)

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(
                    [len(item.units) for item in model.requests],
                    [2, 1, 1],
                )
                outcomes = {
                    outcome.unit_id: outcome
                    for outcome in result.unit_outcomes
                }
                good = next(
                    outcome
                    for outcome in outcomes.values()
                    if outcome.disposition == "NOT_RELEVANT"
                )
                failed = next(
                    outcome
                    for outcome in outcomes.values()
                    if outcome.unit_id != good.unit_id
                )
                self.assertEqual(failed.disposition, "UNSUPPORTED")
                self.assertEqual(
                    failed.failure_code,
                    "RULE_MODEL_OUTPUT_MALFORMED",
                )
                self.assertIn("不存在的专业", failed.failure_message)
                self.assertIn(failed.unit_id, failed.failure_message)

    def test_rule_and_language_advisory_can_coexist_in_one_unit(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语语种要求\n"
            "英语专业只招收外语语种为英语的考生。"
            "计算机科学与技术专业入学后部分课程采用英文教材和英语授课，"
            "外语语种为非英语的考生请慎重报考。\n"
        )

        def respond(request):
            unit = request.units[0]
            hard_quote = "英语专业只招收外语语种为英语的考生。"
            advisory_quote = (
                "计算机科学与技术专业入学后部分课程采用英文教材和英语授课，"
                "外语语种为非英语的考生请慎重报考。"
            )
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english_major_language",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "requirement": {
                                    "kind": "ALLOWED_VALUES",
                                    "field": "foreign_language",
                                    "values": ["英语"],
                                },
                                "reason_code": "FOREIGN_LANGUAGE_REQUIREMENT",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": hard_quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": hard_quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": (
                                    "外语语种为非英语的考生请慎重报考"
                                ),
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["计算机科学与技术"],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": advisory_quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": advisory_quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": (
                            "同一条款同时包含英语专业硬规则和英文授课提醒。"
                        ),
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(len(result.unit_outcomes), 1)
        outcome = result.unit_outcomes[0]
        self.assertEqual(outcome.disposition, "RULE")
        self.assertEqual(len(outcome.rules), 1)
        self.assertEqual(len(outcome.advisories), 1)
        self.assertEqual(outcome.advisories[0]["kind"], "LANGUAGE")
        self.assertEqual(
            outcome.advisories[0]["major_names"],
            ["计算机科学与技术"],
        )

    def test_valid_unit_survives_malformed_sibling_in_same_batch(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
            "第二条 外语要求\n"
            "英语专业只招收外语语种为英语的考生。\n"
        )

        def respond(request):
            return {
                "units": [
                    (
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "学校地址与资格无关。",
                        }
                        if "学校地址" in unit.text
                        else {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [],
                            "review_note": "格式错误的规则单元。",
                        }
                    )
                    for unit in request.units
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            policy=replace(request.policy, max_split_depth=0),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        outcomes = {
            outcome.unit_id: outcome for outcome in result.unit_outcomes
        }
        self.assertEqual(len(outcomes), 2)
        valid = next(
            outcome
            for outcome in outcomes.values()
            if outcome.disposition == "NOT_RELEVANT"
        )
        invalid = next(
            outcome
            for outcome in outcomes.values()
            if outcome.unit_id != valid.unit_id
        )
        self.assertEqual(invalid.disposition, "UNSUPPORTED")
        self.assertEqual(
            invalid.failure_code,
            "RULE_MODEL_OUTPUT_MALFORMED",
        )

    def test_advisory_scope_inherits_previous_named_major_set(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 体检提醒\n"
            "2、色盲、色弱谨慎填报的专业：农学、园艺。\n"
            "3、不能准确识别指定颜色者谨慎填报的专业："
            "除色盲、色弱列出专业外，还包括工商管理、会计学。\n"
        )

        def respond(request):
            return {
                "units": [
                    (
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "章节标题。",
                        }
                        if "谨慎填报" not in unit.text
                        else {
                            "unit_id": unit.unit_id,
                            "disposition": "ADVISORY",
                            "rules": [],
                            "advisories": [
                                {
                                    "kind": "HEALTH",
                                    "condition_text": (
                                        "不能准确识别指定颜色者谨慎填报的"
                                        "专业：除色盲、色弱列出专业外，"
                                        "还包括工商管理、会计学"
                                    ),
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["工商管理", "会计学"],
                                    "audience_field": (
                                        "physical_exam.color_discrimination"
                                    ),
                                    "audience_values": ["IMPAIRED"],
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
                            "review_note": "体检提醒。",
                        }
                        if "除色盲" in unit.text
                        else {
                            "unit_id": unit.unit_id,
                            "disposition": "ADVISORY",
                            "rules": [],
                            "advisories": [
                                {
                                    "kind": "HEALTH",
                                    "condition_text": "色盲、色弱",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["农学", "园艺"],
                                    "audience_field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "audience_values": [
                                        "COLOR_WEAK",
                                        "COLOR_BLIND",
                                    ],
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
                            "review_note": "体检提醒。",
                        }
                    )
                    for unit in request.units
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "physical_exam.color_vision": {
                        "value_type": "STRING",
                        "allowed_values": [
                            "NORMAL",
                            "COLOR_WEAK",
                            "COLOR_BLIND",
                        ],
                    },
                    "physical_exam.color_discrimination": {
                        "value_type": "STRING",
                        "allowed_values": ["NORMAL", "IMPAIRED"],
                    },
                },
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        advisory_units = [
            unit
            for unit in result.source_units.units
            if "谨慎填报" in unit.text
        ]
        inherited = next(
            outcome
            for outcome in result.unit_outcomes
            if outcome.unit_id == advisory_units[1].unit_id
        ).advisories[0]
        self.assertEqual(
            inherited["major_names"],
            ["农学", "园艺", "工商管理", "会计学"],
        )
        self.assertEqual(
            {
                evidence["source_unit_id"]
                for evidence in inherited["evidence"]
            },
            {
                advisory_units[0].unit_id,
                advisory_units[1].unit_id,
            },
        )

    def test_advisory_inheritance_does_not_leak_between_same_unit_rules(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 体检提醒\n"
            "2、色盲、色弱谨慎填报的专业：农学、园艺。\n"
            "3、不能准确识别指定颜色者谨慎填报的专业："
            "除色盲、色弱列出专业外，还包括工商管理、会计学。"
            "不能准确在显示器上识别颜色数码者谨慎填报的专业："
            "计算机科学与技术、智能科学与技术。\n"
        )

        def respond(request):
            return {
                "units": [
                    (
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": (
                            [
                                {
                                    "kind": "HEALTH",
                                    "condition_text": "色盲、色弱",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["农学", "园艺"],
                                    "audience_field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "audience_values": [
                                        "COLOR_WEAK",
                                        "COLOR_BLIND",
                                    ],
                                    "evidence": [
                                        {
                                            "source_unit_id": unit.unit_id,
                                            "quote": "色盲、色弱谨慎填报的专业：农学、园艺。",
                                            "role": "CONDITION",
                                        },
                                        {
                                            "source_unit_id": unit.unit_id,
                                            "quote": "色盲、色弱谨慎填报的专业：农学、园艺。",
                                            "role": "MAJOR_SCOPE",
                                        },
                                    ],
                                }
                            ]
                            if "2、" in unit.text
                            else [
                                {
                                    "kind": "HEALTH",
                                    "condition_text": (
                                        "不能准确识别指定颜色者谨慎填报的"
                                        "专业：除色盲、色弱列出专业外，"
                                        "还包括工商管理、会计学"
                                    ),
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": [
                                        "工商管理",
                                        "会计学",
                                    ],
                                    "audience_field": (
                                        "physical_exam.color_discrimination"
                                    ),
                                    "audience_values": ["IMPAIRED"],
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
                                        }
                                    ],
                                },
                                {
                                    "kind": "HEALTH",
                                    "condition_text": (
                                        "不能准确在显示器上识别颜色数码"
                                    ),
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": [
                                        "计算机科学与技术",
                                        "智能科学与技术",
                                    ],
                                    "audience_field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "audience_values": [
                                        "COLOR_WEAK",
                                        "COLOR_BLIND",
                                    ],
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
                                        }
                                    ],
                                },
                            ]
                        ),
                        "review_note": "体检提醒。",
                    }
                    if "谨慎填报" in unit.text
                    else {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "章节标题。",
                    }
                    )
                    for unit in request.units
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "physical_exam.color_vision": {
                        "value_type": "STRING",
                        "allowed_values": [
                            "NORMAL",
                            "COLOR_WEAK",
                            "COLOR_BLIND",
                        ],
                    },
                    "physical_exam.color_discrimination": {
                        "value_type": "STRING",
                        "allowed_values": ["NORMAL", "IMPAIRED"],
                    },
                },
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        advisory_outcome = next(
            outcome
            for outcome in result.unit_outcomes
            if len(outcome.advisories) == 2
        )
        inherited, independent = advisory_outcome.advisories
        self.assertEqual(
            inherited["major_names"],
            ["农学", "园艺", "工商管理", "会计学"],
        )
        self.assertEqual(
            independent["major_names"],
            ["计算机科学与技术", "智能科学与技术"],
        )
        self.assertEqual(
            independent["audience_field"],
            "physical_exam.color_discrimination",
        )

    def test_advisory_major_aliases_are_canonicalized_after_source_validation(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 体检提醒\n"
            "3、不能准确识别指定颜色者谨慎填报的专业："
            "数据与大数据技术、食品科学与工程（含中外合作办学）。\n"
        )

        def respond(request):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": (
                            "ADVISORY"
                            if "谨慎填报" in unit.text
                            else "NOT_RELEVANT"
                        ),
                        "rules": [],
                        "advisories": (
                            [
                                {
                                    "kind": "HEALTH",
                                    "condition_text": "不能准确识别指定颜色",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": [
                                        "数据与大数据技术",
                                        "食品科学与工程（含中外合作办学）",
                                    ],
                                    "audience_field": (
                                        "physical_exam.color_discrimination"
                                    ),
                                    "audience_values": ["IMPAIRED"],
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
                            ]
                            if "谨慎填报" in unit.text
                            else []
                        ),
                        "review_note": "体检提醒。",
                    }
                    for unit in request.units
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "physical_exam.color_discrimination": {
                        "value_type": "STRING",
                        "allowed_values": ["NORMAL", "IMPAIRED"],
                    }
                },
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        advisory = next(
            advisory
            for outcome in result.unit_outcomes
            for advisory in outcome.advisories
        )
        self.assertEqual(
            advisory["major_names"],
            ["数据科学与大数据技术", "食品科学与工程"],
        )
        self.assertIn(
            "数据与大数据技术",
            advisory["evidence"][1]["quote"],
        )

    def test_named_major_advisory_survives_deferred_province_binding(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语授课提醒\n"
            "交通运输类部分课程采用英语授课，"
            "非英语考生慎重报考。\n"
        )

        def respond(request):
            unit = request.units[0]
            quote = unit.text
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "LANGUAGE",
                                "condition_text": "非英语考生慎重报考",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["交通运输类"],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "外语授课提醒。",
                    }
                ]
            }

        request = source_unit_request(text, ScriptedUnitModel(respond))
        request = replace(
            request,
            charter=replace(request.charter, provinces=("广东",)),
            plan=replace(
                request.plan,
                rows=(),
                province_adapter=None,
                binding_deferred_reason=(
                    "PROVINCE_BINDING_DEFERRED:广东:2025"
                ),
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        advisory = next(
            advisory
            for outcome in result.unit_outcomes
            for advisory in outcome.advisories
        )
        self.assertEqual(advisory["major_names"], ["交通运输类"])

    def test_unscoped_health_enforcement_is_not_reclassified_as_irrelevant(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第十六条 体检要求\n"
            "学校原则上不予录取健康状况不符合相关专业录取要求的考生。\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型误判为无关。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        outcome = next(
            outcome
            for outcome in result.unit_outcomes
            if "健康状况不符合" in next(
                unit.text
                for unit in result.source_units.units
                if unit.unit_id == outcome.unit_id
            )
        )
        self.assertEqual(outcome.disposition, "UNSUPPORTED")
        self.assertEqual(outcome.failure_code, "RULE_MODEL_UNSUPPORTED")
        self.assertEqual(
            outcome.disposition_source,
            "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT",
        )
        self.assertIn("未明确可执行条件与专业范围", outcome.review_note)
        self.assertEqual(outcome.advisories, ())

    def test_missing_unit_triggers_ordered_binary_retry_and_recovers_all_units(
        self,
    ) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
            "第三条 第三单元\n学校地址在长沙。\n"
        )

        def response_for(units):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "与报考资格无关。",
                    }
                    for unit in units
                ]
            }

        def respond(request):
            if len(request.units) == 3:
                return response_for(request.units[:-1])
            return response_for(request.units)

        model = ScriptedUnitModel(respond)
        selected = MODULE.resolve_extraction_version("source-unit-v1")

        result = selected.extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        self.assertEqual(result.source_unit_count, 3)
        self.assertEqual(
            [len(request.units) for request in model.requests],
            [3, 2, 1],
        )
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes],
            ["NOT_RELEVANT", "NOT_RELEVANT", "NOT_RELEVANT"],
        )
        self.assertEqual(
            [request.units[0].unit_id for request in model.requests[1:]],
            [
                result.source_units.units[0].unit_id,
                result.source_units.units[2].unit_id,
            ],
        )

    def test_duplicate_or_unknown_unit_invalidates_the_whole_response(
        self,
    ) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
            "第三条 第三单元\n学校地址在长沙。\n"
        )

        def valid_response(units):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "与报考资格无关。",
                    }
                    for unit in units
                ]
            }

        for mismatch in ("duplicate", "unknown"):
            with self.subTest(mismatch=mismatch):
                def respond(request):
                    if len(request.units) < 3:
                        return valid_response(request.units)
                    response = valid_response(request.units)
                    if mismatch == "duplicate":
                        response["units"].append(
                            dict(response["units"][0])
                        )
                    else:
                        response["units"].append(
                            {
                                "unit_id": "rsu_ffffffffffffffffffffffff",
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "review_note": "请求外单元。",
                            }
                        )
                    return response

                model = ScriptedUnitModel(respond)
                result = MODULE.resolve_extraction_version(
                    "source-unit-v1"
                ).extractor.extract(source_unit_request(text, model))

                self.assertTrue(result.succeeded)
                self.assertEqual(result.source_unit_count, 3)
                self.assertEqual(len(result.unit_outcomes), 3)
                self.assertEqual(
                    [len(request.units) for request in model.requests],
                    [3, 2, 1],
                )

    def test_unrecoverable_singleton_becomes_precise_stable_exception(
        self,
    ) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(_request):
            raise MODULE.RuleModelSchemaRejected("schema rejected")

        model = ScriptedUnitModel(respond)
        request = source_unit_request(text, model)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded)
        self.assertEqual(len(result.unit_outcomes), 1)
        outcome = result.unit_outcomes[0]
        self.assertEqual(
            outcome.unit_id,
            result.source_units.units[0].unit_id,
        )
        self.assertEqual(outcome.disposition, "UNSUPPORTED")
        self.assertEqual(outcome.failure_code, "RULE_MODEL_SCHEMA_REJECTED")
        self.assertEqual(outcome.attempt_count, 3)
        self.assertEqual(outcome.split_depth, 0)
        self.assertEqual(outcome.rules, ())
        self.assertEqual(result.candidates, ())

    def test_special_admission_types_are_out_of_v1_scope(self) -> None:
        text = (
            "第一条 英语专业要求\n"
            "英语专业限招英语语种考生。\n"
            "第二条 艺术类招生\n"
            "凡报考学校艺术类专业的考生，需参加生源省艺术类专业联考及高考。\n"
            "第三条 体育类招生\n"
            "凡报考学校体育类专业的考生，需参加生源省体育类专业联考及高考。\n"
            "第四条 高水平运动员招生\n"
            "凡报考学校高水平运动员的考生，应参加统一测试并在阳光高考平台公示。\n"
        )

        def respond(request):
            return {
                "units": [
                    _rule_output(unit)
                    for unit in request.units
                ]
            }

        def _rule_output(unit):
            english = "英语专业" in unit.text
            major_name = "英语" if english else (
                "艺术类专业" if "艺术类" in unit.text else "体育类专业"
            )
            expression = (
                {
                    "op": "NEQ",
                    "field": "foreign_language",
                    "value": "英语",
                }
                if english
                else {
                    "op": "NOT",
                    "child": {
                        "op": "CONTAINS_ALL",
                        "field": "subjects",
                        "values": [f"{major_name}联考"],
                    },
                }
            )
            return {
                "unit_id": unit.unit_id,
                "disposition": "RULE",
                "rules": [
                    {
                        "rule_key": (
                            "english-only"
                            if english
                            else "out-of-scope-must-not-survive"
                        ),
                        "rule_type": (
                            "OTHER_HARD"
                            if english
                            else "SUBJECT_REQUIREMENT"
                        ),
                        "scope_basis": "NAMED_MAJORS",
                        "major_names": [major_name],
                        "required_profile_fields": (
                            ["foreign_language"]
                            if english
                            else ["subjects", "category"]
                        ),
                        "expression": expression,
                        "reason_code": (
                            "FOREIGN_LANGUAGE_MISMATCH"
                            if english
                            else "SPECIAL_EXAM_REQUIRED"
                        ),
                        "evidence": [
                            {
                                "source_unit_id": unit.unit_id,
                                "quote": unit.text.split("\n", 1)[1],
                                "role": "CONDITION",
                            },
                            {
                                "source_unit_id": unit.unit_id,
                                "quote": unit.text.split("\n", 1)[1],
                                "role": "MAJOR_SCOPE",
                            },
                        ],
                    }
                ],
                "review_note": (
                    "英语专业外语语种要求。"
                    if english
                    else "测试模型错误地把特殊类型招生写成规则。"
                ),
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes],
            [
                "RULE",
                "OUT_OF_V1_SCOPE",
                "OUT_OF_V1_SCOPE",
                "OUT_OF_V1_SCOPE",
            ],
        )
        self.assertEqual(
            [
                outcome.failure_code
                for outcome in result.unit_outcomes
            ],
            ["", "", "", ""],
        )
        self.assertEqual(
            [candidate["normalized_rule"]["major_names"] for candidate in result.candidates],
            [["英语"]],
        )
        requested_texts = [
            unit.text
            for request in model.requests
            for unit in request.units
        ]
        self.assertEqual(len(requested_texts), 1)
        self.assertIn("英语专业限招英语语种考生", requested_texts[0])

    def test_public_funded_teacher_plan_skips_model_as_out_of_scope(
        self,
    ) -> None:
        text = (
            "第十六条 通过广东省公费定向培养粤东粤西粤北地区中小学教师"
            "专项计划招生录取至学校的定向培养考生，单独院校专业组招生。"
            "毕业后由培养计划来源地教育行政部门派遣到定向县（市、区）"
            "定向服务单位任教不少于6年。\n"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertIn(
            "公费定向",
            result.unit_outcomes[0].review_note,
        )
        self.assertEqual(model.requests, [])

    def test_province_limited_public_funded_and_you_shi_plans_skip_model(
        self,
    ) -> None:
        text = (
            "第五章 录取说明\n"
            "第十二条 省属公费师范生和优师计划专业只招收吉林省考生。"
            "分配定向就业地区时，在各专业预录取的考生中，"
            "按投档分从高到低的顺序，在定向就业地区计划数内由考生"
            "自行选择，额满为止。\n"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version="v9",
                schema_key="m8_rule_extract_units_v6",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertIn("优师计划", result.unit_outcomes[0].review_note)
        self.assertEqual(result.candidates, ())
        self.assertEqual(model.requests, [])

    def test_high_level_sports_team_skips_model_as_out_of_scope(
        self,
    ) -> None:
        text = (
            "第二十五条 高水平运动队考生，体育专业全国统测成绩入围，"
            "高考文化课成绩达到生源省份普通类本科批次录取控制分数线"
            "的80%，根据招生计划按体育专业全国统测成绩择优录取至"
            "体育教育专业。更多详情见学校招生简章。\n"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertIn(
            "高水平运动队",
            result.unit_outcomes[0].review_note,
        )
        self.assertEqual(model.requests, [])

    def test_application_preference_only_rule_skips_model_as_not_relevant(
        self,
    ) -> None:
        text = (
            "第二十六条 特殊教育（师范）专业仅招收有填报该专业志愿的"
            "考生。\n"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "NOT_RELEVANT",
        )
        self.assertIn(
            "填报该专业志愿",
            result.unit_outcomes[0].review_note,
        )
        self.assertEqual(model.requests, [])

    def test_special_admission_referral_types_are_out_of_v1_scope(
        self,
    ) -> None:
        text = (
            "第五章 录取原则\n"
            "第四条 定向就业及预科招生\n"
            "定向就业生、内地新疆高中班、内地西藏班和少数民族预科生等录取"
            "按教育部有关规定及学校制定的具体招生办法执行。其中，"
            "录取为定向就业生的考生须签署定向就业协议书。\n"
        )

        class MustNotCallModel:
            def extract_units(self, request):
                raise AssertionError(
                    f"deterministic out-of-scope unit reached model: {request}"
                )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, MustNotCallModel())
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )

    def test_single_line_color_rules_keep_all_conditions(self) -> None:
        text = (
            "第一条 体检要求。轻度色觉异常（俗称色弱）不予录取的专业，"
            "包含化学等专业。色觉异常II度（俗称色盲）不予录取的专业，"
            "除同轻度色觉异常外，还包含环境设计等专业。"
            "不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业，"
            "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，"
            "还包括金融学等专业。不能准确在显示器上识别红、黄、绿、蓝、紫"
            "各颜色中任何一种颜色的数码、字母者不能录取到"
            "计算机科学与技术等专业。"
        )
        plan_rows = [
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "major_code": code,
                "major_name": name,
                "major_note": "",
            }
            for code, name in (
                ("1", "化学"),
                ("2", "环境设计"),
                ("3", "金融学"),
                ("4", "计算机科学与技术"),
            )
        ]

        def respond(request):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型未识别，交由确定性体检规则补齐。",
                    }
                    for unit in request.units
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        by_value = {
            candidate["normalized_rule"]["expression"]["value"]: candidate
            for candidate in result.candidates
        }
        self.assertEqual(
            set(by_value),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        self.assertEqual(
            by_value["COLOR_BLIND"]["normalized_rule"]["major_names"],
            ["化学", "环境设计"],
        )
        self.assertIn(
            "金融学",
            by_value["IMPAIRED"]["normalized_rule"]["major_names"],
        )

    def test_deterministic_physical_unit_skips_failed_singleton_retry(
        self,
    ) -> None:
        text = (
            "第一条 体检要求。轻度色觉异常（俗称色弱）不予录取的专业，"
            "包含化学等专业。色觉异常II度（俗称色盲）不予录取的专业，"
            "除同轻度色觉异常外，还包含环境设计等专业。"
            "不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业，"
            "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，"
            "还包括金融学等专业。"
        )
        plan_rows = [
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（105）",
                "major_code": code,
                "major_name": name,
                "major_note": "",
            }
            for code, name in (
                ("1", "化学"),
                ("2", "环境设计"),
                ("3", "金融学"),
            )
        ]

        class AlwaysRejectedModel:
            def __init__(self):
                self.requests = 0

            def extract_units(self, request):
                self.requests += 1
                raise MODULE.RuleModelSchemaRejected(
                    "structured output truncated"
                )

        model = AlwaysRejectedModel()
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, 1)
        self.assertEqual(
            {
                candidate["normalized_rule"]["expression"]["value"]
                for candidate in result.candidates
            },
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )

    def test_art_special_admission_provincial_exam_score_skips_model(
        self,
    ) -> None:
        text = (
            "第二十条 报考学校艺术类专业的考生，其专业统考成绩和高考文化成绩"
            "须达到考生所在省份最低录取控制分数线，按综合成绩从高到低录取。"
            "综合成绩=高考文化成绩（含政策性加分）×30%+专业统考成绩×70%，"
            "最终结果保留1位小数。\n"
        )

        def respond(request):
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "UNSUPPORTED",
                        "rules": [],
                        "review_note": "模型不应收到艺术类特殊招生条款。",
                    }
                    for unit in request.units
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(result.unit_outcomes[0].failure_code, "")
        self.assertEqual(result.candidates, ())
        self.assertEqual(model.requests, [])

    def test_design_art_major_restriction_is_not_art_special_admission(
        self,
    ) -> None:
        text = (
            "第一条 体检要求\n"
            "色盲不能录取设计艺术类专业。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-blind-design-art",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["设计艺术类"],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "value": "COLOR_BLIND",
                                },
                                "reason_code": (
                                    "COLOR_BLIND_RESTRICTED_MAJOR"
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
                        "review_note": "普通专业体检限制。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "RULE",
        )
        self.assertEqual(len(result.candidates), 1)

    def test_special_admission_pointer_clause_skips_the_model(self) -> None:
        text = (
            "第四章 招生专业及录取要求\n"
            "第二十条 国家专项计划、地方专项计划、湖南省内公费定向师范生、"
            "运动训练、足球运动、保送录取优秀运动员、港澳台考生及台湾学测"
            "招生相关事宜以当年教育部相关文件要求及相关招生简章为准。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "UNSUPPORTED",
                        "rules": [],
                        "review_note": "该条没有具体资格要求。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(result.unit_outcomes[0].failure_code, "")
        self.assertEqual(result.candidates, ())
        self.assertEqual(model.requests, [])

    def test_special_admission_pointer_does_not_hide_an_ordinary_rule(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第二十一条 国家专项计划相关事宜以当年教育部文件为准。"
            "报考英语专业的考生，外语成绩不低于100分。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "UNSUPPORTED",
                        "rules": [],
                        "review_note": "由测试替身确认模型仍会收到普通规则。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "UNSUPPORTED",
        )

    def test_all_major_advisory_keeps_explicit_school_scope(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 体检提醒\n"
            "患有《指导意见》第一条六大类疾病的考生，所有专业请谨慎填报。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": "六大类疾病",
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "患有《指导意见》第一条六大类"
                                            "疾病的考生，所有专业请谨慎填报。"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "患有《指导意见》第一条六大类"
                                            "疾病的考生，所有专业请谨慎填报。"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "校级体检提醒。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(
            advisory["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )
        self.assertEqual(advisory["major_names"], [])
        self.assertIsNone(advisory["audience_field"])
        self.assertEqual(result.candidates, ())

    def test_v5_all_category_health_advisory_accepts_explicit_scope(
        self,
    ) -> None:
        quote = (
            "各类专业的体检要求严格遵照《普通高等学校招生体检工作"
            "指导意见》等有关要求执行。"
        )
        text = "第五条 " + quote + "\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": quote,
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "全校体检政策提醒。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v5",
                prompt_version="v14",
                schema_key="m8_rule_extract_units_v9",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(
            advisory["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )

    def test_school_wide_language_advisory_accepts_explicit_school_scope(
        self,
    ) -> None:
        text = (
            "第二十七条 学校公共外语必修课为英语，新生入学后修读的外语"
            "仅限英语，请非英语语种考生慎重报考。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": unit.text,
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "全校外语培养提醒。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(advisory["kind"], "LANGUAGE")
        self.assertEqual(
            advisory["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )
        self.assertEqual(advisory["major_names"], [])
        self.assertEqual(
            [item["role"] for item in advisory["evidence"]],
            ["CONDITION", "MAJOR_SCOPE"],
        )

    def test_my_school_public_language_advisory_accepts_explicit_scope(
        self,
    ) -> None:
        quote = "我校公共外语为英语，非英语语种考生谨慎报考。"
        text = (
            "第十五条 英语专业只招收外语语种为英语的考生。"
            + quote
            + "\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "LANGUAGE",
                                "condition_text": quote,
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "全校公共外语提醒。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v5",
                prompt_version="v14",
                schema_key="m8_rule_extract_units_v9",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(
            advisory["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )

    def test_non_foreign_major_language_teaching_accepts_explicit_scope(
        self,
    ) -> None:
        quote = (
            "本校非外语语言类专业大学外语教学原则上只提供英语教学"
            "（不含中外合作办学招生专业）。"
        )
        text = (
            "第十五条 英语、翻译专业仅招收英语语种考生，"
            + quote
            + "\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "LANGUAGE",
                                "condition_text": quote,
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": quote,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "全校大学外语教学提醒。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v5"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v5",
                prompt_version="v14",
                schema_key="m8_rule_extract_units_v9",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        advisory = result.unit_outcomes[0].advisories[0]
        self.assertEqual(
            advisory["scope_basis"],
            "ALL_MAJORS_EXPLICIT",
        )

    def test_evidence_quote_disambiguates_complete_list_items(self) -> None:
        text = (
            "第三十条 外语要求\n"
            "限招英语语种考生的专业：人文地理与城乡规划、城乡规划、"
            "化学、化学工程与工艺。\n"
        )
        major_names = [
            "人文地理与城乡规划",
            "城乡规划",
            "化学",
            "化学工程与工艺",
        ]

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "overlapping-major-names",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": major_names,
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": name,
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": name,
                                            }
                                        ],
                                    }
                                    for name in major_names
                                ],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "限招英语语种考生的专业",
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "人文地理与城乡规划、城乡规划、"
                                            "化学、化学工程与工艺"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "专业清单包含重叠名称。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        rule = result.candidates[0]["normalized_rule"]
        scope_items = {
            item["source_name"]: item
            for item in rule["major_scope_items"]
        }
        unit_text = next(
            unit.text
            for unit in result.source_units.units
            if "人文地理与城乡规划" in unit.text
        )
        self.assertEqual(
            scope_items["城乡规划"]["evidence"][0]["start_offset"],
            unit_text.index("、城乡规划、") + 1,
        )
        self.assertEqual(
            scope_items["化学"]["evidence"][0]["start_offset"],
            unit_text.index("、化学、") + 1,
        )

    def test_lens_degree_soft_rule_becomes_advisory_without_model(
        self,
    ) -> None:
        text = (
            "第三十条 4.任何一眼矫正到4.8镜片度数大于800度的，"
            "不宜就读地理科学、人文地理与城乡规划、地理信息科学专业。\n"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        outcome = result.unit_outcomes[0]
        self.assertEqual(outcome.disposition, "ADVISORY")
        advisory = outcome.advisories[0]
        self.assertEqual(advisory["kind"], "HEALTH")
        self.assertEqual(
            advisory["condition_text"],
            "任何一眼矫正到4.8镜片度数大于800度",
        )
        self.assertEqual(
            advisory["major_names"],
            [
                "地理科学",
                "人文地理与城乡规划",
                "地理信息科学",
            ],
        )
        self.assertEqual(advisory["scope_basis"], "NAMED_MAJORS")
        self.assertIsNone(advisory["audience_field"])
        self.assertEqual(advisory["audience_values"], [])

    def test_policy_scoped_health_advisory_requires_no_major_scope(
        self,
    ) -> None:
        text = (
            "第六章 附则\n"
            "第三十条 考生的身体健康状况以高考招生体检表记载的信息为准，"
            "录取考生的体检标准按照《普通高等学校招生体检工作指导意见》"
            "及有关补充规定执行。\n"
            "1.考生患有《指导意见》第一条中列出的六大类疾病、"
            "第三条第1、2、3、4、5、6、7、8中列出相关疾病或问题，"
            "谨慎填报相关专业。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "谨慎填报相关专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "章节上下文。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "ADVISORY",
                        "rules": [],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": (
                                    "患有《指导意见》第一条六大类疾病或"
                                    "第三条第1—8项相关疾病"
                                ),
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "audience_field": None,
                                "audience_values": [],
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "考生患有《指导意见》第一条中"
                                            "列出的六大类疾病、第三条第1、2、"
                                            "3、4、5、6、7、8中列出相关疾病"
                                            "或问题"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "谨慎填报相关专业",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "政策条款范围内的体检提醒。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        advisory = next(
            advisory
            for outcome in result.unit_outcomes
            for advisory in outcome.advisories
        )
        self.assertEqual(advisory["scope_basis"], "POLICY_SCOPED")
        self.assertEqual(advisory["major_names"], [])
        self.assertEqual(
            [
                evidence["role"]
                for evidence in advisory["evidence"]
            ],
            ["CONDITION", "SUPPORT"],
        )

    def test_schema_and_truncation_recover_by_smaller_requests(
        self,
    ) -> None:
        text = (
            "第一条 第一单元\n学校地址在长沙。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
            "第三条 第三单元\n学校地址在长沙。\n"
        )
        errors = (
            MODULE.RuleModelSchemaRejected("schema rejected"),
            MODULE.RuleModelOutputTruncated("finish_reason=length"),
        )

        for error in errors:
            with self.subTest(error=type(error).__name__):
                def respond(request):
                    if len(request.units) == 3:
                        raise error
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

                model = ScriptedUnitModel(respond)
                result = MODULE.resolve_extraction_version(
                    "source-unit-v1"
                ).extractor.extract(source_unit_request(text, model))

                self.assertTrue(result.succeeded)
                self.assertEqual(
                    [len(request.units) for request in model.requests],
                    [3, 2, 1],
                )
                self.assertEqual(
                    [outcome.disposition for outcome in result.unit_outcomes],
                    ["NOT_RELEVANT", "NOT_RELEVANT", "NOT_RELEVANT"],
                )

    def test_twenty_five_numbered_items_each_get_a_terminal_outcome(
        self,
    ) -> None:
        items = "".join(
            f"（{index}）第{index}项与报考资格无关。\n"
            for index in range(1, 26)
        )
        text = f"第一条 长目录\n{items}"

        def respond(request):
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

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                max_units_per_request=12,
            )
        )

        item_units = [
            unit
            for unit in result.source_units.units
            if unit.unit_type == "ITEM"
        ]
        self.assertEqual(len(item_units), 25)
        self.assertEqual(result.source_unit_count, len(result.unit_outcomes))
        self.assertEqual(
            {outcome.unit_id for outcome in result.unit_outcomes},
            {unit.unit_id for unit in result.source_units.units},
        )
        self.assertEqual(
            [len(request.units) for request in model.requests],
            [12, 12, 2],
        )

    def test_context_continues_across_transport_batches(self) -> None:
        text = (
            "第一条 适用条件\n仅限中外合作办学专业。\n"
            "第二条 专业范围\n商务英语专业。\n"
            "第三条 外语要求\n考生外语语种须为英语。\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "上下文测试。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                max_units_per_request=2,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual([len(request.units) for request in model.requests], [2, 1])
        second_request_context = model.requests[1].units[0].context_text
        self.assertIn("第二条 专业范围", second_request_context)
        self.assertIn("商务英语专业。", second_request_context)

    def test_evidence_quote_must_resolve_inside_its_own_unit(self) -> None:
        text = (
            "第一条 第一单元\n英语专业限招英语语种考生。\n"
            "第二条 第二单元\n学校地址在长沙。\n"
        )

        def respond(request):
            if len(request.units) == 2:
                first, second = request.units
                return {
                    "units": [
                        {
                            "unit_id": first.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": "english-language-only",
                                    "rule_type": "OTHER_HARD",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "expression": {
                                        "op": "NEQ",
                                        "field": "foreign_language",
                                        "value": "英语",
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_MISMATCH"
                                    ),
                                    "evidence": [
                                        {
                                            "source_unit_id": first.unit_id,
                                            "quote": second.text,
                                            "role": "SUPPORT",
                                        }
                                    ],
                                }
                            ],
                            "review_note": "证据测试。",
                        },
                        {
                            "unit_id": second.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "与报考资格无关。",
                        },
                    ]
                }
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "与报考资格无关。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        self.assertEqual(
            [len(request.units) for request in model.requests],
            [2, 1],
        )
        self.assertEqual(
            [outcome.disposition for outcome in result.unit_outcomes],
            ["NOT_RELEVANT", "NOT_RELEVANT"],
        )

    def test_evidence_offsets_and_hashes_are_derived_in_code_points(
        self,
    ) -> None:
        text = "第一条 体检要求\n😀色盲考生不得报考。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-blind",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "UNKNOWN",
                                "major_names": [],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "physical_exam.color_vision",
                                    "value": "COLOR_BLIND",
                                },
                                "reason_code": "COLOR_BLIND_NOT_ELIGIBLE",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "😀色盲考生不得报考。",
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "明确限制色盲考生。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        unit = result.source_units.units[0]
        evidence = result.candidates[0]["normalized_rule"]["evidence"][0]
        self.assertEqual(evidence["source_unit_id"], unit.unit_id)
        self.assertEqual(evidence["start_offset"], 9)
        self.assertEqual(evidence["end_offset"], 19)
        self.assertEqual(
            unit.text[evidence["start_offset"] : evidence["end_offset"]],
            evidence["quote"],
        )
        self.assertEqual(
            evidence["quote_sha256"],
            "cf5f51aa945f8043dca3656298ab479df39c28dc1a9b883e192c87fea1ae2fbb",
        )
        self.assertEqual(
            evidence["source_unit_sha256"],
            unit.text_sha256,
        )
        self.assertEqual(evidence["role"], "CONDITION")

    def test_ambiguous_evidence_quote_retries_with_feedback_then_fails_closed(
        self,
    ) -> None:
        text = "第一条 重复表述\n不得报考。学校再次强调不得报考。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "ambiguous",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "UNKNOWN",
                                "major_names": [],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": "AMBIGUOUS_QUOTE",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "不得报考。",
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "证据位置不唯一。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        self.assertEqual(result.candidates, ())
        self.assertEqual(len(result.unit_outcomes), 1)
        self.assertEqual(
            result.unit_outcomes[0].failure_code,
            "EVIDENCE_QUOTE_AMBIGUOUS",
        )
        self.assertEqual(len(model.requests), 3)
        feedback_requests = [
            request
            for request in model.requests
            if request.validation_feedback
        ]
        self.assertEqual(len(feedback_requests), 2)
        self.assertTrue(
            all(
                "EVIDENCE_QUOTE_AMBIGUOUS" in request.validation_feedback
                and "不得猜测、改写原文"
                in request.validation_feedback
                for request in feedback_requests
            )
        )

    def test_ambiguous_scope_quote_uses_unique_rule_scope_anchor(
        self,
    ) -> None:
        text = (
            "2.根据专业特点，交通运输类、生物医学工程、生物技术等专业"
            "色盲考生限报，化学生物学、生物医学工程（化生医工交叉双学士"
            "学位）等专业色盲、色弱考生限报。"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-blind-list",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["生物医学工程"],
                                "academic_unit_names": [],
                                "special_plan_names": [],
                                "applicable_provinces": [],
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "生物医学工程",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": "生物医学工程",
                                            }
                                        ],
                                    }
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "requirement": {
                                    "kind": "FORBIDDEN_VALUES",
                                    "field": "physical_exam.color_vision",
                                    "values": ["COLOR_BLIND"],
                                },
                                "reason_code": "COLOR_BLIND_RESTRICTED",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "交通运输类、生物医学工程、"
                                            "生物技术等专业色盲考生限报"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "交通运输类、生物医学工程、"
                                            "生物技术"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "色盲考生限报。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        rule = result.candidates[0]["normalized_rule"]
        scope_evidence = rule["major_scope_items"][0]["evidence"][0]
        first_occurrence = text.index("生物医学工程")
        self.assertEqual(scope_evidence["start_offset"], first_occurrence)
        self.assertEqual(scope_evidence["quote"], "生物医学工程")
        self.assertEqual(
            text[
                scope_evidence["start_offset"] :
                scope_evidence["end_offset"]
            ],
            "生物医学工程",
        )
        self.assertEqual(len(model.requests), 1)

    def test_ambiguous_unit_isolated_with_targeted_feedback(
        self,
    ) -> None:
        text = (
            "第一条 正常说明\n学校地址在长沙。\n"
            "第二条 坏证据\n不得报考。学校再次强调不得报考。\n"
            "第三条 正常说明\n学校地址在广州。\n"
        )
        bad_calls = 0
        feedback_messages: list[str] = []

        def respond(request):
            nonlocal bad_calls
            if request.validation_feedback:
                feedback_messages.append(request.validation_feedback)
            units = []
            for unit in request.units:
                if "坏证据" in unit.text:
                    bad_calls += 1
                    if request.validation_feedback:
                        units.append(
                            {
                                "unit_id": unit.unit_id,
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "review_note": (
                                    "按反馈改写后确认不属于资格规则。"
                                ),
                            }
                        )
                        continue
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "RULE",
                            "rules": [
                                {
                                    "rule_key": "ambiguous",
                                    "rule_type": "OTHER_HARD",
                                    "scope_basis": "UNKNOWN",
                                    "major_names": [],
                                    "academic_unit_names": [],
                                    "special_plan_names": [],
                                    "applicable_provinces": [],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["英语"],
                                    },
                                    "reason_code": "AMBIGUOUS_QUOTE",
                                    "evidence": [
                                        {
                                            "source_unit_id": (
                                                unit.unit_id
                                            ),
                                            "quote": "不得报考。",
                                            "role": "CONDITION",
                                        }
                                    ],
                                }
                            ],
                            "review_note": "证据位置不唯一。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "地址说明不属于资格规则。",
                    }
                )
            return {"units": units}

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(bad_calls, 2)
        self.assertEqual(len(feedback_messages), 1)
        self.assertIn(
            "证据引用无法在来源单元中唯一定位",
            feedback_messages[0],
        )
        self.assertIn(
            "扩展为能唯一定位该事实的更长原文片段",
            feedback_messages[0],
        )
        self.assertTrue(
            all(
                outcome.failure_code == ""
                for outcome in result.unit_outcomes
            )
        )

    def test_evidence_quote_keeps_immediate_terminal_punctuation(
        self,
    ) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-language",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "UNKNOWN",
                                "major_names": [],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "英语专业限招英语语种考生"
                                        ),
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "明确语种限制。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        evidence = result.candidates[0]["normalized_rule"]["evidence"][0]
        self.assertEqual(
            evidence["quote"],
            "英语专业限招英语语种考生。",
        )
        self.assertEqual(
            evidence["end_offset"] - evidence["start_offset"],
            len(evidence["quote"]),
        )
        self.assertEqual(
            result.source_units.units[0].text[
                evidence["start_offset"] : evidence["end_offset"]
            ],
            evidence["quote"],
        )

    def test_evidence_quote_strips_clause_item_prefix(self) -> None:
        text = (
            "第一条 外语要求\n"
            "（一）英语专业限招英语语种考生。\n"
        )

        def respond(request):
            target = next(
                unit
                for unit in request.units
                if "英语专业限招英语语种考生" in unit.text
            )
            units = []
            for unit in request.units:
                if unit.unit_id != target.unit_id:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非独立规则。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-language",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "UNKNOWN",
                                "major_names": [],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "（一）英语专业限招英语语种考生。"
                                        ),
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "明确语种限制。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        evidence = result.candidates[0]["normalized_rule"]["evidence"][0]
        self.assertEqual(
            evidence["quote"],
            "英语专业限招英语语种考生。",
        )
        self.assertEqual(evidence["start_offset"], 3)
        evidence_unit = next(
            unit
            for unit in result.source_units.units
            if "英语专业限招英语语种考生" in unit.text
        )
        self.assertEqual(
            evidence_unit.text[
                evidence["start_offset"] : evidence["end_offset"]
            ],
            evidence["quote"],
        )

    def test_rule_can_reference_evidence_from_multiple_units(self) -> None:
        text = (
            "第一条 专业范围\n仅限商务英语专业。\n"
            "第二条 外语要求\n外语语种要求为英语。\n"
        )

        def respond(request):
            scope_unit, condition_unit = request.units
            return {
                "units": [
                    {
                        "unit_id": scope_unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "business-english-language",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["商务英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "BUSINESS_ENGLISH_LANGUAGE"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": (
                                            condition_unit.unit_id
                                        ),
                                        "quote": "外语语种要求为英语。",
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": scope_unit.unit_id,
                                        "quote": "仅限商务英语专业。",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "专业范围与条件分属两个条款。",
                    },
                    {
                        "unit_id": condition_unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "本单元已由跨单元规则引用。",
                    },
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        evidence = result.candidates[0]["normalized_rule"]["evidence"]
        self.assertEqual(
            [item["source_unit_id"] for item in evidence],
            [
                result.source_units.units[1].unit_id,
                result.source_units.units[0].unit_id,
            ],
        )
        self.assertEqual(
            [item["role"] for item in evidence],
            ["CONDITION", "MAJOR_SCOPE"],
        )

    def test_single_rule_group_recovers_structural_exception_evidence(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 范围与例外\n"
            "（一）仅限商务英语专业。\n"
            "（二）考生外语语种须为英语。\n"
            "（三）中外合作办学项目除外。\n"
        )

        def respond(request):
            scope_unit = next(
                unit
                for unit in request.units
                if "仅限商务英语专业" in unit.text
            )
            condition_unit = next(
                unit
                for unit in request.units
                if "考生外语语种须为英语" in unit.text
            )
            units = []
            for unit in request.units:
                if unit.unit_id != condition_unit.unit_id:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非独立条件。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "business-english-language",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["商务英语"],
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
                                        "source_unit_id": unit.unit_id,
                                        "quote": "考生外语语种须为英语。",
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": scope_unit.unit_id,
                                        "quote": "仅限商务英语专业。",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "条件与范围分属不同项。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        evidence = result.candidates[0]["normalized_rule"]["evidence"]
        exception_evidence = [
            item for item in evidence if item["role"] == "EXCEPTION"
        ]
        self.assertEqual(len(exception_evidence), 1)
        self.assertEqual(
            exception_evidence[0]["quote"],
            "中外合作办学项目除外。",
        )
        exception_unit = next(
            unit
            for unit in result.source_units.units
            if "中外合作办学项目除外" in unit.text
        )
        self.assertEqual(
            exception_evidence[0]["source_unit_id"],
            exception_unit.unit_id,
        )
        self.assertEqual(exception_evidence[0]["start_offset"], 3)
        self.assertEqual(exception_evidence[0]["end_offset"], 14)

    def test_named_major_scope_requires_major_scope_evidence(self) -> None:
        text = "第一条 外语要求\n商务英语专业限招英语语种考生。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "business-english",
                                "rule_type": "OTHER_HARD",
                                "scope": {},
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["商务英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "BUSINESS_ENGLISH_LANGUAGE"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "商务英语专业限招英语语种考生。"
                                        ),
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "缺少专业范围证据。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        self.assertEqual(result.candidates, ())
        self.assertEqual(
            result.unit_outcomes[0].failure_code,
            "RULE_MODEL_OUTPUT_MALFORMED",
        )

    def test_recovered_rule_uses_deterministic_profile_field_validation(
        self,
    ) -> None:
        text = "第一条 婚姻条件\n婚姻状况须符合特殊要求。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "marital-status",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "UNKNOWN",
                                "major_names": [],
                                "required_profile_fields": [
                                    "marital_status"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "marital_status",
                                    "value": "SINGLE",
                                },
                                "reason_code": "MARITAL_STATUS_INVALID",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "SUPPORT",
                                    }
                                ],
                            }
                        ],
                        "review_note": "模型提出目录外字段。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(source_unit_request(text, model))

        self.assertTrue(result.succeeded)
        self.assertEqual(result.unit_outcomes[0].disposition, "RULE")
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            result.candidates[0]["compile_status"],
            "NEEDS_REVIEW",
        )
        self.assertIn(
            "field",
            result.candidates[0]["compile_reason"],
        )

    def test_source_unit_path_keeps_deterministic_physical_safety_rule(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "轻度色觉异常（色弱）不能录取农学专业。\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽。",
                    }
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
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
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(result.unit_outcomes[0].disposition, "RULE")
        physical = [
            candidate
            for candidate in result.candidates
            if candidate.get("source_priority") == 0
            and candidate.get("normalized_rule", {}).get("expression", {}).get(
                "value"
            )
            == "COLOR_WEAK"
        ]
        self.assertEqual(len(physical), 1)
        candidate = physical[0]
        self.assertEqual(
            candidate["source_unit_id"],
            result.source_units.units[0].unit_id,
        )
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["major_scope_status"],
            "DETERMINISTIC_ONLY",
        )
        evidence = candidate["normalized_rule"]["evidence"]
        self.assertTrue(evidence)
        self.assertTrue(
            all(
                item["source_unit_id"] == candidate["source_unit_id"]
                for item in evidence
            )
        )
        self.assertIn(
            "轻度色觉异常（色弱）不能录取农学专业。",
            {item["quote"] for item in evidence},
        )

    def test_plan_backed_subject_table_generates_no_charter_rule(
        self,
    ) -> None:
        article = (
            "第十三条 学校2025年招生专业（类）如下表，"
            "高考综合改革省份的考生须符合专业选考科目要求。"
        )
        text = (
            "第四章 招生专业（类）录取要求\n"
            f"{article}\n"
            "| 序号 | 学院名称 | 招生专业目录（大类含专业名称） | "
            "学制 | 学费（元/年） | 选考科目要求（改革省） | "
            "科类（非改革省） |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| 1 | 材料学院 | 木材科学与工程 | 4年 | 5900 | "
            "物理+化学 | 理工 |\n"
            "| 2 | 土木学院 | 工程管理 | 4年 | 5900 | 物理 | 理工 |\n"
            "| 3 | 经管学院 | 会计学 | 4年 | 5000 | "
            "不提科目要求 | 文史/理工 |\n"
            "| 4 | 园林学院 | 园林 | 4年 | 3600 | 生物 | 文史/理工 |\n"
        )
        cursor = 0

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            *,
            role: str,
        ) -> dict:
            nonlocal cursor
            start = text.index(value, cursor)
            cursor = start + len(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": role,
                "section_path": ["第四章 招生专业（类）录取要求", article],
                "article_label": article,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        table_lines = [
            line
            for line in text.splitlines()
            if line.startswith("|")
        ]
        parse_structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                *[
                    block(
                        f"pblk_table_{index}",
                        index,
                        line,
                        role="BODY",
                    )
                    for index, line in enumerate(table_lines)
                ],
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽选科要求。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "木材科学与工程",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（02）",
                        "major_code": "12",
                        "major_name": "工程管理",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（03）",
                        "major_code": "13",
                        "major_name": "会计学",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "历史类",
                        "batch": "本科批",
                        "major_group": "（04）",
                        "major_code": "14",
                        "major_name": "园林",
                        "major_note": "",
                    },
                ),
                parse_structure=parse_structure,
                parse_structure_sha256="e" * 64,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(result.candidates, ())
        self.assertEqual(result.source_unit_count, 0)
        self.assertGreater(
            result.source_units.excluded_plan_backed_subject_units,
            0,
        )
        self.assertFalse(
            any(
                "SUBJECT_MATCH"
                in json.dumps(
                    candidate.get("normalized_rule") or {},
                    ensure_ascii=False,
                )
                for candidate in result.candidates
            )
        )
        self.assertFalse(
            any(
                unit.unit_type == "TABLE_ROW"
                for unit in result.source_units.units
            )
        )

    def test_standalone_plain_text_subject_table_is_delegated_to_plan(
        self,
    ) -> None:
        text = (
            "第七章 联系方式\n"
            "第三十五条 学校招生联系方式\n"
            "招生咨询电话：0000-00000000\n"
            "湖南科技大学2025年普通本科招生专业一览表\n"
            "序号\n"
            "专业名称\n"
            "学制（年）\n"
            "学费标准（元/年）\n"
            "高考改革省份选考科目要求\n"
            "非改革省份文理科要求\n"
            "1\n"
            "采矿工程\n"
            "4\n"
            "3600\n"
            "物理，化学（2门科目考生均须选考方可报考）\n"
            "理工\n"
            "2\n"
            "安全工程\n"
            "4\n"
            "5900\n"
            "物理，化学（2门科目考生均须选考方可报考）\n"
            "理工\n"
            "3\n"
            "建筑学\n"
            "5\n"
            "5900\n"
            "物理（1门科目考生必须选考方可报考）\n"
            "理工\n"
        )
        article = "第三十五条 学校招生联系方式"
        cursor = 0

        def block(block_id: str, ordinal: int, value: str) -> dict:
            nonlocal cursor
            start = text.index(value, cursor)
            cursor = start + len(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "section_path": ["第七章 联系方式", article],
                "article_label": article,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        parse_structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(f"pblk_{index}", index, value)
                for index, value in enumerate(text.splitlines())
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型把单格选科文本判为无关。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "采矿工程",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "12",
                        "major_name": "安全工程",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "13",
                        "major_name": "建筑学",
                        "major_note": "",
                    },
                ),
                parse_structure=parse_structure,
                parse_structure_sha256="f" * 64,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(result.candidates, ())
        self.assertFalse(
            any(
                unit.unit_type == "TABLE_ROW"
                or "采矿工程" in unit.text
                or "选考科目要求" in unit.text
                for unit in result.source_units.units
            )
        )

    def test_subject_match_is_dropped_but_foreign_language_rule_is_kept(
        self,
    ) -> None:
        text = (
            "第十六条 资格要求\n"
            "英语专业限招英语语种考生；物理类专业均须选考物理和化学。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-only",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": "LANGUAGE_MISMATCH",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "英语专业限招英语语种考生",
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "英语专业",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            },
                            {
                                "rule_key": "physics-chemistry",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["物理学"],
                                "required_profile_fields": [
                                    "subjects",
                                    "category",
                                ],
                                "expression": {
                                    "op": "NOT",
                                    "child": {
                                        "op": "SUBJECT_MATCH",
                                        "subject_req": "首选物理，再选化学",
                                    },
                                },
                                "reason_code": (
                                    "SUBJECT_REQUIREMENT_MISMATCH"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "物理类专业均须选考物理和化学"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "物理学",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            },
                        ],
                        "review_note": "模型提出两类要求。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "英语",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "12",
                        "major_name": "物理学",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        rule = result.candidates[0]["normalized_rule"]
        self.assertEqual(rule["rule_key"], "english-only")
        self.assertEqual(rule["expression"]["field"], "foreign_language")
        self.assertNotIn(
            "SUBJECT_MATCH",
            json.dumps(
                [candidate["normalized_rule"] for candidate in result.candidates],
                ensure_ascii=False,
            ),
        )

    def test_drawing_foundation_requirement_becomes_other_hard_rule(
        self,
    ) -> None:
        text = (
            "第四章 招生专业及录取要求\n"
            "第十三条 报考英语专业的考生，必须为英语语种；"
            "报考风景园林专业的考生，需要有绘画基础；"
            "非英语语种的考生应慎重填报。\n"
        )
        article = (
            "第十三条 报考英语专业的考生，必须为英语语种；"
            "报考风景园林专业的考生，需要有绘画基础；"
            "非英语语种的考生应慎重填报。"
        )
        parse_structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "3"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                {
                    "block_id": "pblk_chapter",
                    "ordinal": 0,
                    "kind": "PARAGRAPH",
                    "role": "CONTEXT",
                    "section_path": ["第四章 招生专业及录取要求"],
                    "article_label": "",
                    "text": "第四章 招生专业及录取要求",
                    "start_utf8": 0,
                    "end_utf8": len("第四章 招生专业及录取要求".encode()),
                    "text_sha256": MODULE.sha256_text(
                        "第四章 招生专业及录取要求"
                    ),
                    "locator": {},
                },
                {
                    "block_id": "pblk_article",
                    "ordinal": 1,
                    "kind": "PARAGRAPH",
                    "role": "BODY",
                    "section_path": ["第四章 招生专业及录取要求", article],
                    "article_label": article,
                    "text": article,
                    "start_utf8": len(
                        "第四章 招生专业及录取要求\n".encode()
                    ),
                    "end_utf8": len(
                        "第四章 招生专业及录取要求\n".encode()
                    )
                    + len(article.encode()),
                    "text_sha256": MODULE.sha256_text(article),
                    "locator": {},
                },
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽绘画基础要求。",
                    }
                    for unit in request.units
                ]
            }
        )
        request = source_unit_request(
            text,
            model,
            plan_rows=(
                {
                    "province": "湖南",
                    "year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（01）",
                    "major_code": "11",
                    "major_name": "风景园林",
                    "major_note": "",
                },
            ),
            parse_structure=parse_structure,
            parse_structure_sha256="b" * 64,
        )
        profile_fields = dict(request.policy.profile_fields)
        profile_fields["aptitude.drawing_foundation"] = {
            "value_type": "STRING",
            "allowed_values": ["CONFIRMED", "NOT_CONFIRMED"],
        }
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields=profile_fields,
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        candidates = [
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"].get("reason_code")
            == "DRAWING_FOUNDATION_REQUIRED"
        ]
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(
            candidate["normalized_rule"]["rule_type"],
            "OTHER_HARD",
        )
        self.assertEqual(
            candidate["normalized_rule"]["major_names"],
            ["风景园林"],
        )
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "aptitude.drawing_foundation",
                "value": "CONFIRMED",
            },
        )
        self.assertEqual(
            candidate["normalized_rule"]["required_profile_fields"],
            ["aptitude.drawing_foundation"],
        )
        self.assertEqual(candidate["compile_status"], "VALID")

    def test_major_group_rule_compiles_and_can_produce_template(self) -> None:
        text = "第五条 专业组要求\n第01专业组限招英语语种考生。\n"

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "group-01-language",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "MAJOR_GROUP",
                                "major_names": [],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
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
                        "review_note": "明确第01专业组语种要求。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "11",
                        "major_name": "英语",
                        "major_note": "",
                    },
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（02）",
                        "major_code": "12",
                        "major_name": "商务英语",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            [
                offer["major_code"]
                for offer in candidate["scope_compilation"]["offers"]
            ],
            ["11"],
        )
        self.assertEqual(len(result.rule_templates), 1)
        self.assertEqual(result.rule_templates[0]["major_names"], ["英语"])
        self.assertEqual(
            candidate["rule_template_id"],
            result.rule_templates[0]["template_id"],
        )

    def test_semantic_language_requirement_compiles_to_reject_other_languages(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第十九条 报考学校英语专业的考生限其参加全国统考的外语语种为英语，"
            "报考其他专业的考生，不限定外语语种。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "报考学校英语专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非资格限制。",
                        }
                    )
                    continue
                sentence = (
                    "报考学校英语专业的考生限其参加全国统考的外语语种为英语"
                )
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": (
                                    "english_major_foreign_language_requirement"
                                ),
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "requirement": {
                                    "kind": "ALLOWED_VALUES",
                                    "field": "foreign_language",
                                    "values": ["英语"],
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_REQUIREMENT"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": sentence,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": sentence,
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "英语专业要求英语语种。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
        )
        self.assertEqual(
            candidate["normalized_rule"]["requirement"],
            {
                "kind": "ALLOWED_VALUES",
                "field": "foreign_language",
                "values": ["英语"],
            },
        )

    def test_uncompilable_semantic_requirement_requires_manual_review(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第十九条 报考学校英语专业的考生限其参加全国统考的外语语种为英语。\n"
        )

        def respond(request):
            unit = request.units[-1]
            return {
                "units": [
                    {
                        "unit_id": item.unit_id,
                        "disposition": (
                            "RULE"
                            if item.unit_id == unit.unit_id
                            else "NOT_RELEVANT"
                        ),
                        "rules": (
                            [
                                {
                                    "rule_key": (
                                        "english_major_foreign_language"
                                    ),
                                    "rule_type": "OTHER_HARD",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["火星语"],
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_REQUIREMENT"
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
                            ]
                            if item.unit_id == unit.unit_id
                            else []
                        ),
                        "review_note": "测试不可编译语义值。",
                    }
                    for item in request.units
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(candidate["requires_manual_review"])
        self.assertNotIn(
            "expression",
            candidate["normalized_rule"],
        )
        self.assertEqual(
            candidate["normalized_rule"]["requirement_compilation"][
                "status"
            ],
            "NEEDS_REVIEW",
        )
        self.assertEqual(result.rule_templates, ())

    def test_unrestricted_evidence_wording_requires_manual_review(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第十九条 报考学校英语专业的考生限其参加全国统考的外语语种为英语，"
            "报考其他专业的考生，不限定外语语种。\n"
        )

        def respond(request):
            unit = request.units[-1]
            return {
                "units": [
                    {
                        "unit_id": item.unit_id,
                        "disposition": (
                            "RULE"
                            if item.unit_id == unit.unit_id
                            else "NOT_RELEVANT"
                        ),
                        "rules": (
                            [
                                {
                                    "rule_key": "english-only",
                                    "rule_type": "OTHER_HARD",
                                    "scope_basis": "NAMED_MAJORS",
                                    "major_names": ["英语"],
                                    "required_profile_fields": [
                                        "foreign_language"
                                    ],
                                    "requirement": {
                                        "kind": "ALLOWED_VALUES",
                                        "field": "foreign_language",
                                        "values": ["英语"],
                                    },
                                    "reason_code": (
                                        "FOREIGN_LANGUAGE_REQUIREMENT"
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
                            ]
                            if item.unit_id == unit.unit_id
                            else []
                        ),
                        "review_note": "测试证据同时包含不限定表述。",
                    }
                    for item in request.units
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(
            result.candidates[0]["compile_status"],
            "NEEDS_REVIEW",
        )
        self.assertNotIn(
            "expression",
            result.candidates[0]["normalized_rule"],
        )
        self.assertEqual(result.rule_templates, ())

    def test_requirement_contract_rejects_model_supplied_expression(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第十九条 报考学校英语专业的考生限其参加全国统考的外语语种为英语。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "报考学校英语专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非资格限制。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_REQUIREMENT"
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
                        "review_note": "测试错误携带最终表达式。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(result.candidates, ())
        self.assertIn(
            "RULE_MODEL_OUTPUT_MALFORMED",
            {
                outcome.failure_code
                for outcome in result.unit_outcomes
            },
        )

    def test_only_language_clause_compiles_model_expression_direction(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 外语要求\n"
            "英语专业只招英语语种考生。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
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
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "foreign_language",
                "value": "英语",
            },
        )

    def test_single_subject_minimum_compiles_to_reject_below_threshold(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 英语成绩要求\n"
            "英语专业英语成绩不低于120分。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-score",
                                "rule_type": "SINGLE_SUBJECT_MIN",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "single_subject_scores.英语"
                                ],
                                "expression": {
                                    "op": "GTE",
                                    "field": (
                                        "single_subject_scores.英语"
                                    ),
                                    "value": 120,
                                },
                                "reason_code": (
                                    "ENGLISH_SCORE_BELOW_MINIMUM"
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
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.英语",
                    "value": 120,
                },
            },
        )

    def test_semantic_requirement_normalizes_integral_float_before_compiling(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 英语成绩要求\n"
            "英语专业英语成绩不低于120分。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "english-score-float",
                                "rule_type": "SINGLE_SUBJECT_MIN",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
                                "required_profile_fields": [
                                    "single_subject_scores.英语"
                                ],
                                "requirement": {
                                    "kind": "MIN_VALUE",
                                    "field": (
                                        "single_subject_scores.英语"
                                    ),
                                    "value": 120.0,
                                },
                                "reason_code": (
                                    "ENGLISH_SCORE_BELOW_MINIMUM"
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
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        self.assertEqual(
            candidate["normalized_rule"]["requirement_compilation"],
            {"status": "COMPILED", "errors": []},
        )
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.英语",
                    "value": 120,
                },
            },
        )

    def test_only_female_clause_compiles_to_reject_other_genders(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 性别要求\n"
            "护理学专业只招女生。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "nursing-female-only",
                                "rule_type": "GENDER_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["护理学"],
                                "required_profile_fields": ["gender"],
                                "expression": {
                                    "op": "EQ",
                                    "field": "gender",
                                    "value": "FEMALE",
                                },
                                "reason_code": "GENDER_MISMATCH",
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
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "21",
                        "major_name": "护理学",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "gender",
                "value": "FEMALE",
            },
        )

    def test_only_fresh_graduates_compiles_to_reject_previous_graduates(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第一条 毕业状态要求\n"
            "临床医学专业只招应届毕业生。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "clinical-fresh-only",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["临床医学"],
                                "required_profile_fields": [
                                    "graduate_status"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "graduate_status",
                                    "value": "FRESH",
                                },
                                "reason_code": "GRADUATE_STATUS_MISMATCH",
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
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "31",
                        "major_name": "临床医学",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "NEQ",
                "field": "graduate_status",
                "value": "FRESH",
            },
        )

    def test_physical_major_list_continues_after_a_line_break(
        self,
    ) -> None:
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "41",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "42",
                "major_name": "生物科学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "43",
                "major_name": "计算机科学与技术",
                "major_note": "",
            },
        )

        def extract(text: str):
            model = ScriptedUnitModel(
                lambda request: {
                    "units": [
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "模型漏抽，由确定性体检规则兜底。",
                        }
                        for unit in request.units
                    ]
                }
            )
            result = MODULE.resolve_extraction_version(
                "source-unit-v1"
            ).extractor.extract(
                source_unit_request(
                    text,
                    model,
                    plan_rows=plan_rows,
                )
            )
            self.assertTrue(result.succeeded, result.failure)
            candidates = [
                candidate
                for candidate in result.candidates
                if candidate.get("normalized_rule", {}).get("expression", {}).get(
                    "value"
                )
                == "COLOR_WEAK"
            ]
            self.assertEqual(len(candidates), 1)
            return candidates[0]["normalized_rule"]["scope"]["major_codes"]

        same_line = extract(
            "第一条 体检要求\n"
            "色弱不能录取的专业：化学、生物科学等专业。\n"
        )
        split_line = extract(
            "第一条 体检要求\n"
            "色弱不能录取的专业：\n"
            "化学、生物科学等专业。\n"
        )

        self.assertEqual(same_line, ["41", "42"])
        self.assertEqual(split_line, same_line)

    def test_long_physical_major_list_keeps_every_continuation_line(
        self,
    ) -> None:
        names = [f"专业{index}" for index in range(1, 13)]
        plan_rows = tuple(
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": str(50 + index),
                "major_name": name,
                "major_note": "",
            }
            for index, name in enumerate(names, start=1)
        )
        continuation = "\n".join(
            f"{name}、"
            for name in names[:-1]
        ) + f"\n{names[-1]}等专业。"
        text = (
            "第一条 体检要求\n"
            "色弱不能录取的专业：\n"
            f"{continuation}\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性体检规则兜底。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model, plan_rows=plan_rows)
        )

        self.assertTrue(result.succeeded, result.failure)
        candidates = [
            candidate
            for candidate in result.candidates
            if candidate.get("normalized_rule", {}).get("expression", {}).get(
                "value"
            )
            == "COLOR_WEAK"
        ]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["normalized_rule"]["scope"]["major_codes"],
            [str(50 + index) for index in range(1, 13)],
        )

    def test_physical_list_does_not_inherit_without_an_explicit_reference(
        self,
    ) -> None:
        text = (
            "第一条 体检要求\n"
            "色弱不能录取的专业：\n"
            "化学等专业。\n"
            "色盲不能录取计算机科学与技术专业。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "61",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "62",
                "major_name": "计算机科学与技术",
                "major_note": "",
            },
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性体检规则兜底。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model, plan_rows=plan_rows)
        )

        self.assertTrue(result.succeeded, result.failure)
        scopes = {
            candidate["normalized_rule"]["expression"]["value"]: candidate[
                "normalized_rule"
            ]["scope"]["major_codes"]
            for candidate in result.candidates
        }
        self.assertEqual(scopes["COLOR_WEAK"], ["61"])
        self.assertEqual(scopes["COLOR_BLIND"], ["62"])

    def test_attachment_color_rules_inherit_across_separate_units(self) -> None:
        text = (
            "第七章 联系方式\n"
            "第三十一条 学校招生联系方式\n"
            "附件2：\n"
            "二、患有下列疾病者，学校以下专业可不予录取\n"
            "1.轻度色觉异常（俗称色弱）不能录取的专业：化学等专业。\n"
            "2.色觉异常Ⅱ度（俗称色盲）不能录取的专业：除同轻度色觉异常外，还包括动画等专业。\n"
            "3.不能准确识别红、黄、绿、蓝、紫各种颜色者不能录取的专业："
            "除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，还包括会计学等专业。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "71",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "72",
                "major_name": "动画",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（03）",
                "major_code": "73",
                "major_name": "会计学",
                "major_note": "",
            },
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性体检规则兜底。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model, plan_rows=plan_rows)
        )

        self.assertTrue(result.succeeded, result.failure)
        scopes = {
            candidate["normalized_rule"]["expression"]["value"]: candidate[
                "normalized_rule"
            ]["scope"]["major_codes"]
            for candidate in result.candidates
            if candidate.get("source_priority") == 0
        }
        self.assertEqual(scopes["COLOR_WEAK"], ["71"])
        self.assertEqual(scopes["COLOR_BLIND"], ["71", "72"])
        self.assertEqual(
            scopes["IMPAIRED"],
            ["71", "72", "73"],
        )

    def test_numbered_color_siblings_inherit_complete_prior_scopes(
        self,
    ) -> None:
        texts = (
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
        parent = "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取"
        units = []
        cursor = 0
        for index, text in enumerate(texts, start=1):
            start = cursor
            end = start + len(text)
            cursor = end + 1
            units.append(
                MODULE.RuleSourceUnit(
                    unit_id=f"rsu_color_{index}",
                    clause_group_id=f"rsg_color_{index}",
                    source_section=f"{parent} > {index}.",
                    start=start,
                    end=end,
                    text=text,
                    text_sha256=MODULE.sha256_text(text),
                    unit_type="PARAGRAPH",
                )
            )
        request = source_unit_request(
            "\n".join(texts),
            ScriptedUnitModel(
                lambda _request: self.fail("model must not be called")
            ),
            extraction_version="source-unit-v5",
            prompt_version="v14",
            schema_key="m8_rule_extract_units_v9",
        )
        request = replace(
            request,
            plan=MODULE.EnrollmentPlanSnapshot(
                rows=(),
                province_adapter=None,
            ),
        )
        extractor = MODULE.resolve_extraction_version(
            "source-unit-v5"
        ).extractor
        deterministic = [
            candidate
            for unit in units
            for candidate in extractor._deterministic_physical_candidates(
                request,
                unit,
                tuple(units),
            )
        ]
        by_value = {
            candidate["normalized_rule"]["expression"][
                "value"
            ]: candidate["normalized_rule"]
            for candidate in deterministic
        }
        self.assertEqual(
            by_value["COLOR_WEAK"]["major_names"],
            [
                "化学类",
                "生物科学类",
                "应用心理学",
                "学前教育",
                "特殊教育",
                "体育教育",
            ],
        )
        discriminated = next(
            candidate
            for candidate in deterministic
            if candidate["normalized_rule"]["expression"]["value"]
            == "IMPAIRED"
        )
        merged = MODULE.physical.hybridize_physical_scope_candidates(
            [],
            [discriminated],
            plan_rows=None,
            province_adapter=None,
            inheritance_targets=deterministic,
            defer_plan_binding=True,
        )
        self.assertEqual(len(merged), 1)
        scope_items = merged[0]["normalized_rule"]["major_scope_items"]
        direct = {
            item["source_name"]
            for item in scope_items
            if item["relation"] == "DIRECT"
        }
        inherited = {
            item["source_name"]: item
            for item in scope_items
            if item["relation"] == "INHERITED"
        }
        self.assertEqual(
            direct,
            {"投资学", "计算机科学与技术"},
        )
        self.assertTrue(
            {
                "化学类",
                "生物科学类",
                "应用心理学",
                "学前教育",
                "特殊教育",
                "体育教育",
                "地理科学",
            }.issubset(inherited)
        )
        self.assertEqual(
            inherited["化学类"]["resolved_rule_keys"],
            [by_value["COLOR_WEAK"]["rule_key"]],
        )
        self.assertEqual(
            inherited["地理科学"]["resolved_rule_keys"],
            [by_value["COLOR_BLIND"]["rule_key"]],
        )

    def test_hybrid_scope_validates_llm_proposal_and_resolves_inheritance(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "1.轻度色觉异常（俗称色弱）不能录取的专业：化学。\n"
            "2.色觉异常II度（俗称色盲）不能录取的专业："
            "除同轻度色觉异常外，还包括动画、交通运输类。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "61",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "62",
                "major_name": "动画",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "63",
                "major_name": "交通运输类",
                "major_note": "",
            },
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "色盲" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-blind-hybrid",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [
                                    "化学",
                                    "动画",
                                    "交通运输类",
                                ],
                                "major_scope_items": [
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "化学",
                                        "inherits_from": "同轻度色觉异常",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "动画",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "交通运输类",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "value": "COLOR_BLIND",
                                },
                                "reason_code": (
                                    "COLOR_BLIND_RESTRICTED_MAJOR"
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
                        "review_note": "",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        color_blind = next(
            candidate
            for candidate in result.candidates
            if (
                candidate.get("normalized_rule") or {}
            ).get("expression", {}).get("value")
            == "COLOR_BLIND"
        )
        rule = color_blind["normalized_rule"]
        self.assertEqual(
            rule["scope"]["major_codes"],
            ["61", "62", "63"],
        )
        self.assertEqual(
            rule["major_scope_status"],
            "EXACT_MATCH",
            color_blind,
        )
        scope_items = {
            item["source_name"]: item
            for item in rule["major_scope_items"]
        }
        self.assertEqual(
            scope_items["交通运输类"]["proposer"],
            "HYBRID",
        )
        self.assertEqual(
            scope_items["化学"]["relation"],
            "INHERITED",
        )
        self.assertTrue(
            scope_items["化学"]["resolved_rule_keys"]
        )
        self.assertEqual(color_blind["compile_status"], "VALID")

    def test_v7_normalizes_unique_inherited_scope_reference(
        self,
    ) -> None:
        text = (
            "第十条 外语语种要求\n"
            "英语专业、商务英语专业限招英语语种考生；"
            "除同商务英语专业外，翻译专业也须满足上述英语语种要求。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "翻译专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "标题或非独立条件。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "foreign-language-inherited",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [
                                    "英语",
                                    "商务英语",
                                    "翻译",
                                ],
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
                                    },
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "商务英语",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "翻译",
                                        "inherits_from": "商务英语专业",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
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
                                    "FOREIGN_LANGUAGE_REQUIREMENT"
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
                        "review_note": "外语语种限制。",
                    }
                )
            return {"units": units}

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        outcome = next(
            item
            for item in result.unit_outcomes
            if item.normalization_events
        )
        self.assertEqual(
            outcome.normalization_events,
            (
                {
                    "kind": (
                        "INHERITED_SCOPE_REFERENCE_CUE_EXPANSION"
                    ),
                    "field": (
                        "rules[0].major_scope_items[2].inherits_from"
                    ),
                    "source_unit_ids": [outcome.unit_id],
                    "source_name": "翻译",
                    "original": "商务英语专业",
                    "normalized": "同商务英语专业",
                },
            ),
        )
        candidate = next(
            item
            for item in result.candidates
            if item["normalized_rule"].get("rule_key")
            == "foreign-language-inherited"
        )
        inherited = next(
            item
            for item in candidate["normalized_rule"][
                "major_scope_items"
            ]
            if item["source_name"] == "翻译"
        )
        self.assertEqual(
            inherited["inherits_from"],
            "同商务英语专业",
        )
        self.assertNotIn(
            "normalization_events",
            candidate["normalized_rule"],
        )
        self.assertNotIn("normalization", inherited)
        extractor = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor
        restored = extractor._outcome_from_checkpoint(
            extractor._outcome_to_checkpoint_dict(outcome)
        )
        self.assertEqual(
            restored.normalization_events,
            outcome.normalization_events,
        )

    def test_v7_rejects_invented_inherited_reference_with_field_feedback(
        self,
    ) -> None:
        text = (
            "第十条 外语语种要求\n"
            "英语专业、商务英语专业限招英语语种考生；"
            "除同商务英语专业外，翻译专业也须满足上述英语语种要求。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "翻译专业" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "标题或非独立条件。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "foreign-language-invalid",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语", "翻译"],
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
                                    },
                                    {
                                        "relation": "INHERITED",
                                        "source_name": "翻译",
                                        "inherits_from": "上述第1条",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                            }
                                        ],
                                    },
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
                                    "FOREIGN_LANGUAGE_REQUIREMENT"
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
                        "review_note": "故意使用不可核验的继承引用。",
                    }
                )
            return {"units": units}

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        failed = next(
            item
            for item in result.unit_outcomes
            if item.failure_code == "RULE_MODEL_OUTPUT_MALFORMED"
        )
        self.assertEqual(failed.disposition, "UNSUPPORTED")
        feedback = next(
            request.validation_feedback
            for request in model.requests
            if request.validation_feedback
        )
        self.assertIn(
            "rules[0].major_scope_items[1].inherits_from",
            feedback,
        )
        self.assertIn("当前来源单元原文", feedback)
        self.assertIn("同商务英语专业", feedback)
        self.assertIn("错误代码：RULE_MODEL_OUTPUT_MALFORMED", feedback)

    def test_one_school_physical_rule_covers_multiple_categories(self) -> None:
        text = (
            "第二十四条 体检要求\n"
            "不能准确识别红、黄、绿、蓝、紫各种颜色者不能录取的专业："
            "化学、会计学等专业。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "81",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "历史类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "82",
                "major_name": "会计学",
                "major_note": "",
            },
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性体检规则兜底。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, model, plan_rows=plan_rows)
        )

        self.assertTrue(result.succeeded, result.failure)
        representatives = [
            candidate
            for candidate in result.candidates
            if candidate.get("semantic_representative")
            and candidate.get("normalized_rule", {})
            .get("expression", {})
            .get("value")
            == "IMPAIRED"
        ]
        self.assertEqual(len(representatives), 1)
        template = next(
            item
            for item in result.rule_templates
            if item["template_id"]
            == representatives[0]["rule_template_id"]
        )
        self.assertEqual(set(template["major_names"]), {"化学", "会计学"})

        v2_result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v2",
                plan_rows=plan_rows,
            )
        )
        self.assertTrue(v2_result.succeeded, v2_result.failure)
        v2_representatives = [
            candidate
            for candidate in v2_result.candidates
            if candidate.get("semantic_representative")
            and candidate.get("normalized_rule", {})
            .get("expression", {})
            .get("value")
            == "IMPAIRED"
        ]
        self.assertEqual(len(v2_representatives), 1)
        v2_template = next(
            item
            for item in v2_result.rule_templates
            if item["template_id"]
            == v2_representatives[0]["rule_template_id"]
        )
        self.assertEqual(
            v2_template["rule_key"],
            "charter_color_discrimination_1001_2025",
        )
        self.assertEqual(
            v2_template["condition"],
            "charter_color_discrimination_1001_2025",
        )
        self.assertEqual(set(v2_template["major_names"]), {"化学", "会计学"})

    def test_conflicting_llm_color_blind_rule_yields_to_deterministic_color_discrimination(
        self,
    ) -> None:
        text = (
            "第五章 录取规则\n"
            "第二十四条 体检要求\n"
            "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的"
            "导线、按键、信号灯、几何图形者不能录取的专业："
            "除同轻度色觉异常、色觉异常II度两类列出专业外，"
            "还包括计算机科学与技术。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "91",
                "major_name": "计算机科学与技术",
                "major_note": "",
            },
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "不能准确识别" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非体检限制。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": (
                                    "computer_color_blind_restriction"
                                ),
                                "rule_type": (
                                    "PHYSICAL_RESTRICTION"
                                ),
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [
                                    "计算机科学与技术"
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "requirement": {
                                    "kind": "FORBIDDEN_VALUES",
                                    "field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "values": ["COLOR_BLIND"],
                                },
                                "reason_code": (
                                    "COLOR_BLIND_RESTRICTED_MAJOR"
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
                                        "quote": (
                                            "计算机科学与技术"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "模型误把颜色识别异常当作色盲。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                prompt_version="v5",
                schema_key="m8_rule_extract_units_v4",
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        conflicting = [
            candidate
            for candidate in result.candidates
            if (
                candidate.get("normalized_rule") or {}
            ).get("requirement", {}).get("field")
            == "physical_exam.color_vision"
            and (
                candidate.get("normalized_rule") or {}
            ).get("requirement", {}).get("values")
            == ["COLOR_BLIND"]
        ]
        self.assertEqual(conflicting, [])
        deterministic = [
            candidate
            for candidate in result.candidates
            if (
                candidate.get("normalized_rule") or {}
            ).get("expression")
            == {
                "op": "EQ",
                "field": "physical_exam.color_discrimination",
                "value": "IMPAIRED",
            }
        ]
        self.assertEqual(len(deterministic), 1)
        self.assertEqual(
            deterministic[0]["compile_status"],
            "VALID",
        )

    def test_review_needed_physical_rule_groups_categories_by_source_semantics(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "不能准确识别红、黄、绿、蓝、紫各种颜色者不能录取的专业："
            "化学、会计学、设计艺术类。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "81",
                "major_name": "化学",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "历史类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "82",
                "major_name": "会计学",
                "major_note": "",
            },
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性体检规则兜底。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v2",
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        physical = [
            candidate
            for candidate in result.candidates
            if candidate.get("normalized_rule", {})
            .get("expression", {})
            .get("value")
            == "IMPAIRED"
        ]
        self.assertEqual(len(physical), 2)
        self.assertTrue(
            all(not candidate["requires_manual_review"] for candidate in physical)
        )
        self.assertTrue(
            all(candidate["compile_status"] == "VALID" for candidate in physical)
        )
        self.assertEqual(
            {
                candidate["normalized_rule"]["rule_key"]
                for candidate in physical
            },
            {"charter_color_discrimination_1001_2025"},
        )
        for candidate in physical:
            self.assertEqual(
                candidate["normalized_rule"]["scope"],
                {
                    "university_id": 1001,
                    "application_year": 2025,
                },
            )
        self.assertEqual(
            {
                offer["category"]
                for candidate in physical
                for offer in candidate["scope_compilation"]["offers"]
            },
            {"历史类", "物理类"},
        )
        self.assertEqual(len(result.semantic_rules), 1)
        group = result.semantic_rules[0]
        self.assertEqual(
            group["semantic_identity_version"],
            "semantic-rules-v2",
        )
        self.assertEqual(group["merged_candidate_count"], 2)
        self.assertEqual(
            {
                candidate["semantic_rule_id"]
                for candidate in physical
            },
            {group["semantic_rule_id"]},
        )
        self.assertEqual(
            sum(
                bool(candidate.get("semantic_representative"))
                for candidate in physical
            ),
            1,
        )
        representative = next(
            candidate
            for candidate in physical
            if candidate.get("semantic_representative")
        )
        self.assertEqual(
            representative["normalized_rule"]["major_names"],
            ["化学", "会计学", "设计艺术类"],
        )
        template = next(
            item
            for item in result.rule_templates
            if item["template_id"]
            == representative["rule_template_id"]
        )
        self.assertEqual(
            template["source_major_names"],
            ["化学", "会计学", "设计艺术类"],
        )
        self.assertEqual(
            template["major_names"],
            ["化学", "会计学", "设计艺术类"],
        )

    def test_school_level_canonicalization_rewrites_inherited_rule_keys(
        self,
    ) -> None:
        category_suffix = "_" + MODULE.sha256_text("物理类")[:8]
        candidate = {
            "normalized_rule": {
                "rule_key": (
                    "charter_color_weak_2423_2025" + category_suffix
                ),
                "scope": {
                    "province": "湖南",
                    "category": "物理类",
                    "batch": "本科批",
                    "university_id": 2423,
                    "application_year": 2025,
                },
                "major_scope_items": [
                    {
                        "relation": "INHERITED",
                        "source_name": "化学",
                        "resolved_rule_keys": [
                            (
                                "charter_color_blind_2423_2025"
                                + category_suffix
                            ),
                            "external_rule_key",
                        ],
                    }
                ],
            }
        }

        normalized = MODULE.canonicalize_v2_rule_scope(candidate)
        rule = normalized["normalized_rule"]

        self.assertEqual(
            rule["rule_key"],
            "charter_color_weak_2423_2025",
        )
        self.assertEqual(
            rule["major_scope_items"][0]["resolved_rule_keys"],
            ["charter_color_blind_2423_2025", "external_rule_key"],
        )
        self.assertEqual(
            rule["scope"],
            {"university_id": 2423, "application_year": 2025},
        )

    def test_v2_keeps_rule_valid_when_no_current_plan_major_matches(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "轻度色觉异常（俗称色弱）不能录取设计艺术类专业。\n"
        )
        plan_rows = (
            {
                "province": "湖南",
                "year": 2025,
                "category": "历史类",
                "batch": "本科批",
                "major_group": "（01）",
                "major_code": "11",
                "major_name": "法学",
                "major_note": "",
            },
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-weak-design-art",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["设计艺术类"],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "physical_exam.color_vision",
                                    "value": "COLOR_WEAK",
                                },
                                "reason_code": "COLOR_WEAK_RESTRICTION",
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
                        "review_note": "明确色弱限制。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v2"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v2",
                plan_rows=plan_rows,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        self.assertEqual(candidate["normalized_rule"]["scope"], {
            "university_id": 1001,
            "application_year": 2025,
        })
        self.assertEqual(
            candidate["scope_compilation"]["offers"],
            [],
        )

    def test_school_level_semantic_rule_ignores_deferred_province_binding(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "不招色盲的专业：美术学、城乡规划。\n"
        )

        def respond(request):
            return semantic_rule_output(
                request.units[0],
                major_names=["美术学", "城乡规划"],
                requirement={
                    "kind": "FORBIDDEN_VALUES",
                    "field": "physical_exam.color_vision",
                    "values": ["COLOR_BLIND"],
                },
                required_profile_fields=[
                    "physical_exam.color_vision"
                ],
                rule_key="guangdong-color-blind",
                reason_code="COLOR_BLIND_RESTRICTED",
            )

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version="v6",
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        request = replace(
            request,
            charter=replace(request.charter, provinces=("广东",)),
            plan=MODULE.EnrollmentPlanSnapshot(
                rows=(),
                province_adapter=None,
                binding_deferred_reason=(
                    "PROVINCE_BINDING_DEFERRED:广东:2025"
                ),
            ),
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        self.assertTrue(candidate.get("rule_template_id"))
        self.assertEqual(len(result.rule_templates), 1)
        self.assertNotIn(
            "province",
            candidate["normalized_rule"]["scope"],
        )

    def test_semantic_color_discrimination_accepts_single_color_text(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "不招单色识别不全者的专业：计算机科学与技术。\n"
        )

        def respond(request):
            return semantic_rule_output(
                request.units[0],
                major_names=["计算机科学与技术"],
                requirement={
                    "kind": "FORBIDDEN_VALUES",
                    "field": "physical_exam.color_discrimination",
                    "values": ["IMPAIRED"],
                },
                required_profile_fields=[
                    "physical_exam.color_discrimination"
                ],
                rule_key="single-color-impaired",
                reason_code="COLOR_DISCRIMINATION_IMPAIRED",
            )

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version="v6",
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(
            candidate["normalized_rule"]["expression"],
            {
                "op": "EQ",
                "field": "physical_exam.color_discrimination",
                "value": "IMPAIRED",
            },
        )
        self.assertEqual(len(result.rule_templates), 1)

    def test_semantic_required_fields_are_derived_from_requirement(
        self,
    ) -> None:
        text = (
            "第二十四条 体检要求\n"
            "不招色盲色弱的专业：化学。\n"
        )

        def respond(request):
            return semantic_rule_output(
                request.units[0],
                major_names=["化学"],
                requirement={
                    "kind": "ALL",
                    "requirements": [
                        {
                            "kind": "FORBIDDEN_VALUES",
                            "field": "physical_exam.color_vision",
                            "values": ["COLOR_BLIND"],
                        },
                        {
                            "kind": "FORBIDDEN_VALUES",
                            "field": "physical_exam.color_vision",
                            "values": ["COLOR_WEAK"],
                        },
                    ],
                },
                required_profile_fields=[
                    "physical_exam.color_vision",
                    "physical_exam.color_discrimination",
                ],
                rule_key="color-blind-or-weak",
                reason_code="COLOR_VISION_RESTRICTED",
            )

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version="v6",
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        self.assertEqual(
            candidate["normalized_rule"]["required_profile_fields"],
            ["physical_exam.color_vision"],
        )
        self.assertEqual(len(result.rule_templates), 1)

    def test_named_art_subject_score_is_out_of_v1_scope(self) -> None:
        text = (
            "其中播音与主持艺术专业在广东省招生要求术科成绩"
            "不低于230分。"
        )
        model = ScriptedUnitModel(
            lambda _request: self.fail("model must not be called")
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version="v6",
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(model.requests, [])
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertIn(
            "艺术",
            result.unit_outcomes[0].review_note,
        )

    def test_v3_merges_llm_and_deterministic_major_name_variants(
        self,
    ) -> None:
        text = (
            "第二十七条 体检要求\n"
            "1.轻度色觉异常（俗称色弱）不能录取的专业："
            "应用化学、化学生物学、化学工程与工艺、生物工程、"
            "食品科学与工程、轻化工程、环境工程、设计艺术类专业；\n"
        )
        major_names = [
            "应用化学",
            "化学生物学",
            "化学工程与工艺",
            "生物工程",
            "食品科学与工程",
            "轻化工程",
            "环境工程",
            "设计艺术类专业",
        ]

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "color-weak",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": major_names,
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": name,
                                        "proposer": "LLM",
                                        "evidence": [
                                            {
                                                "source_unit_id": unit.unit_id,
                                                "quote": name,
                                                "role": "MAJOR_SCOPE",
                                            }
                                        ],
                                    }
                                    for name in major_names
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "expression": {
                                    "op": "EQ",
                                    "field": "physical_exam.color_vision",
                                    "value": "COLOR_WEAK",
                                },
                                "reason_code": "COLOR_WEAK_RESTRICTION",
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
                        "review_note": "明确色弱限制。",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v3",
                plan_rows=(
                    {
                        "province": "湖南",
                        "year": 2025,
                        "category": "物理类",
                        "batch": "本科批",
                        "major_group": "（01）",
                        "major_code": "81",
                        "major_name": "化学工程与工艺",
                        "major_note": "",
                    },
                ),
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        candidate = next(
            item
            for item in result.candidates
            if item.get("normalized_rule", {})
            .get("rule_key")
            == "charter_color_weak_1001_2025"
        )
        rule = candidate["normalized_rule"]
        self.assertEqual(rule["major_names"].count("设计艺术类"), 1)
        self.assertNotIn("设计艺术类专业", rule["major_names"])
        design_items = [
            item
            for item in rule["major_scope_items"]
            if item["source_name"] == "设计艺术类"
        ]
        self.assertEqual(len(design_items), 1)
        self.assertEqual(design_items[0]["proposer"], "HYBRID")
        self.assertEqual(
            design_items[0]["observed_names"],
            ["设计艺术类", "设计艺术类专业"],
        )

    def test_all_majors_exception_survives_template_reprojection(
        self,
    ) -> None:
        text = (
            "第一条 适用范围\n"
            "学校当年招生的所有专业均要求外语语种为英语，"
            "中外合作办学专业除外。\n"
        )
        province_adapter = load_province_adapter("湖南", 2025)
        original_plan = (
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
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（02）",
                "major_code": "20",
                "major_name": "计算机科学与技术",
                "major_note": "",
            },
            {
                "province": "湖南",
                "year": 2025,
                "category": "物理类",
                "batch": "本科批",
                "major_group": "（03）",
                "major_code": "21",
                "major_name": "计算机科学与技术（中外合作办学）",
                "major_note": "（中外合作办学）",
            },
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "all-majors-except-cooperative",
                                "rule_type": "OTHER_HARD",
                                "scope_basis": "ALL_MAJORS_EXPLICIT",
                                "major_names": [],
                                "required_profile_fields": [
                                    "foreign_language"
                                ],
                                "expression": {
                                    "op": "NEQ",
                                    "field": "foreign_language",
                                    "value": "英语",
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_MISMATCH"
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
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "中外合作办学专业除外。",
                                        "role": "EXCEPTION",
                                    },
                                ],
                            }
                        ],
                        "review_note": "",
                    }
                ]
            }

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                plan_rows=original_plan,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1, result.unit_outcomes)
        self.assertEqual(
            result.candidates[0]["compile_status"],
            "VALID",
            result.candidates[0],
        )
        self.assertEqual(len(result.rule_templates), 1)
        template = result.rule_templates[0]
        self.assertEqual(template["major_names"], [])
        self.assertEqual(
            template["excluded_major_selectors"],
            ["EXCEPTION_MARKER:中外合作办学"],
        )
        projection = project_rule_template(
            template,
            rule_set_id="rule-set-new-plan",
            data_revision_id="revision-new-plan",
            plan_rows=[
                *original_plan,
                {
                    "province": "湖南",
                    "year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（04）",
                    "major_code": "22",
                    "major_name": "软件工程（中外合作办学）",
                    "major_note": "（中外合作办学）",
                },
            ],
            adapter_loader=lambda province, year: province_adapter,
        )

        self.assertEqual(len(projection["bindings"]), 1)
        self.assertEqual(
            projection["bindings"][0]["matched_major_codes"],
            ["16", "20"],
        )

    def test_special_plan_keeps_plan_name_out_of_major_names(self) -> None:
        text = (
            "第一条 国际交流\n"
            "报考外培计划的考生，外语语种须为英语。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "special-plan-english",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "SPECIAL_PLAN",
                                "major_names": [],
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "外培计划",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": "外培计划",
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
                                "reason_code": "SPECIAL_PLAN_LANGUAGE",
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "外培计划",
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "特殊计划英语语种要求。",
                    }
                ]
            }

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version="v7",
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        request = replace(
            request,
            policy=replace(
                request.policy,
                profile_fields={
                    "foreign_language": {
                        "value_type": "STRING",
                        "allowed_values": ["英语", "非英语"],
                    }
                },
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1, result.unit_outcomes)
        rule = result.candidates[0]["normalized_rule"]
        self.assertEqual(rule["scope_basis"], "SPECIAL_PLAN")
        self.assertEqual(rule["major_names"], [])
        self.assertEqual(rule["major_scope_items"][0]["source_name"], "外培计划")

    def test_special_plan_scope_and_foreign_language_score_are_structured(
        self,
    ) -> None:
        text = (
            "第一条 录取规则\n"
            "4.在京招生的“外培计划”专业，"
            "外语单科成绩不得低于120分（满分150分）。\n"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "special-plan-foreign-score",
                                "rule_type": "SINGLE_SUBJECT_MIN",
                                "scope_basis": "SPECIAL_PLAN",
                                "major_names": [],
                                "special_plan_names": ["外培计划"],
                                "applicable_provinces": ["北京"],
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "外培计划",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": "外培计划",
                                            }
                                        ],
                                    }
                                ],
                                "required_profile_fields": [
                                    "single_subject_scores.外语"
                                ],
                                "requirement": {
                                    "kind": "MIN_VALUE",
                                    "field": "single_subject_scores.外语",
                                    "value": 120,
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_SCORE_MIN"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": unit.text,
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "“外培计划”专业",
                                        "role": "MAJOR_SCOPE",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": "在京招生",
                                        "role": "APPLICABILITY",
                                    },
                                ],
                            }
                        ],
                        "review_note": "北京外培计划规则。",
                    }
                ]
            }

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version="v8",
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        rule = candidate["normalized_rule"]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertFalse(candidate["requires_manual_review"])
        self.assertEqual(rule["major_names"], [])
        self.assertEqual(rule["special_plan_names"], ["外培计划"])
        self.assertEqual(rule["applicable_provinces"], ["北京"])
        self.assertEqual(
            rule["expression"],
            {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.外语",
                    "value": 120,
                },
            },
        )
        self.assertEqual(
            candidate["scope_compilation"]["status"],
            "COMPILED",
        )
        self.assertEqual(
            candidate["scope_compilation"]["diagnostics"][0]["code"],
            "SPECIAL_PLAN_DEFERRED_TO_PROJECTION",
        )
        template = result.rule_templates[0]
        self.assertEqual(template["major_names"], [])
        self.assertEqual(template["special_plan_names"], ["外培计划"])
        self.assertEqual(template["applicable_provinces"], ["北京"])
        self.assertEqual(
            template["applicability_mode"],
            "LISTED_PROVINCES",
        )
        projection = project_rule_template(
            template,
            rule_set_id="rule-set-hunan",
            data_revision_id="revision-hunan",
            plan_rows=request.plan.rows,
            selected_provinces=["湖南"],
        )
        self.assertEqual(projection["bindings"], [])

    def test_academic_unit_scope_keeps_hard_rule_from_mixed_clause(
        self,
    ) -> None:
        text = (
            "1.北京工业大学北京-都柏林国际学院只录取有该学院专业志愿的考生，"
            "无该学院专业志愿者不予调剂；该学院录取考生的外语单科高考成绩"
            "不得低于110分（满分150分）。"
        )

        def respond(request):
            unit = request.units[0]
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": (
                                    "dublin-college-foreign-score"
                                ),
                                "rule_type": "SINGLE_SUBJECT_MIN",
                                "scope_basis": "NAMED_ACADEMIC_UNITS",
                                "major_names": [],
                                "academic_unit_names": [
                                    "北京工业大学北京-都柏林国际学院"
                                ],
                                "applicable_provinces": [],
                                "special_plan_names": [],
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": (
                                            "北京工业大学北京-都柏林"
                                            "国际学院"
                                        ),
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": (
                                                    "北京工业大学北京-"
                                                    "都柏林国际学院"
                                                ),
                                            }
                                        ],
                                    }
                                ],
                                "required_profile_fields": [
                                    "single_subject_scores.外语"
                                ],
                                "requirement": {
                                    "kind": "MIN_VALUE",
                                    "field": "single_subject_scores.外语",
                                    "value": 110,
                                },
                                "reason_code": (
                                    "FOREIGN_LANGUAGE_SCORE_MIN"
                                ),
                                "evidence": [
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "该学院录取考生的外语单科"
                                            "高考成绩不得低于110分"
                                            "（满分150分）。"
                                        ),
                                        "role": "CONDITION",
                                    },
                                    {
                                        "source_unit_id": unit.unit_id,
                                        "quote": (
                                            "北京工业大学北京-都柏林"
                                            "国际学院"
                                        ),
                                        "role": "MAJOR_SCOPE",
                                    },
                                ],
                            }
                        ],
                        "review_note": "只保留单科成绩硬规则。",
                    }
                ]
            }

        request = source_unit_request(
            text,
            ScriptedUnitModel(respond),
            extraction_version="source-unit-v3",
            prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        candidate = result.candidates[0]
        rule = candidate["normalized_rule"]
        self.assertEqual(candidate["compile_status"], "VALID")
        self.assertEqual(rule["scope_basis"], "NAMED_ACADEMIC_UNITS")
        self.assertEqual(
            rule["academic_unit_names"],
            ["北京工业大学北京-都柏林国际学院"],
        )
        self.assertEqual(rule["major_names"], [])
        self.assertEqual(
            rule["expression"],
            {
                "op": "NOT",
                "child": {
                    "op": "GTE",
                    "field": "single_subject_scores.外语",
                    "value": 110,
                },
            },
        )
        self.assertEqual(
            candidate["scope_compilation"]["diagnostics"][0]["code"],
            "ACADEMIC_UNIT_DEFERRED_TO_PROJECTION",
        )
        template = result.rule_templates[0]
        self.assertEqual(
            template["source_scope_basis"],
            "NAMED_ACADEMIC_UNITS",
        )
        self.assertEqual(
            template["academic_unit_names"],
            ["北京工业大学北京-都柏林国际学院"],
        )
        self.assertEqual(template["major_names"], [])

    def test_singleton_truncation_retries_once_with_16384_tokens(self) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(request):
            if request.max_tokens == MODULE.RULE_EXTRACT_DEFAULT_MAX_OUTPUT_TOKENS:
                raise MODULE.RuleModelOutputTruncated(
                    "finish_reason=length; output_tokens=8192; "
                    "max_output_tokens=8192"
                )
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "提高输出上限后完整返回。",
                    }
                ]
            }

        for concurrency in (1, 2):
            with self.subTest(concurrency=concurrency):
                model = ScriptedUnitModel(respond)
                request = source_unit_request(text, model)
                request = replace(
                    request,
                    policy=replace(
                        request.policy,
                        batch_concurrency=concurrency,
                    ),
                )
                result = MODULE.resolve_extraction_version(
                    "source-unit-v1"
                ).extractor.extract(request)

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(
                    [item.max_tokens for item in model.requests],
                    [8192, 16384],
                )
                self.assertEqual(
                    result.unit_outcomes[0].disposition,
                    "NOT_RELEVANT",
                )

    def test_truncation_retry_falls_back_to_compressed_8192_request(
        self,
    ) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"

        def respond(request):
            if request.max_tokens == 16384:
                raise MODULE.RuleModelOutputLimitUnavailable(
                    "供应商拒绝请求参数且确认未计费"
                )
            if not request.validation_feedback:
                raise MODULE.RuleModelOutputTruncated(
                    "finish_reason=length; output_tokens=8192; "
                    "max_output_tokens=8192"
                )
            return {
                "units": [
                    {
                        "unit_id": request.units[0].unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "压缩说明后完整返回。",
                    }
                ]
            }

        for concurrency in (1, 2):
            with self.subTest(concurrency=concurrency):
                model = ScriptedUnitModel(respond)
                request = source_unit_request(text, model)
                request = replace(
                    request,
                    policy=replace(
                        request.policy,
                        batch_concurrency=concurrency,
                    ),
                )
                result = MODULE.resolve_extraction_version(
                    "source-unit-v1"
                ).extractor.extract(request)

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(len(model.requests), 3)
                self.assertEqual(
                    [item.max_tokens for item in model.requests],
                    [8192, 16384, 8192],
                )
                self.assertIn(
                    "16384",
                    model.requests[2].validation_feedback,
                )
                outcome = result.unit_outcomes[0]
                self.assertEqual(outcome.disposition, "NOT_RELEVANT")
                self.assertEqual(outcome.attempt_count, 3)

    def test_truncation_retry_stops_after_compression_retry(self) -> None:
        text = "第一条 外语要求\n英语专业限招英语语种考生。\n"
        requests = []

        def respond(request):
            requests.append(request)
            if request.max_tokens == 16384:
                raise MODULE.RuleModelOutputLimitUnavailable(
                    "供应商拒绝请求参数且确认未计费"
                )
            raise MODULE.RuleModelOutputTruncated(
                "finish_reason=length; output_tokens=8192; "
                "max_output_tokens=8192"
            )

        result = MODULE.resolve_extraction_version(
            "source-unit-v1"
        ).extractor.extract(
            source_unit_request(text, ScriptedUnitModel(respond))
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(
            [item.max_tokens for item in requests],
            [8192, 16384, 8192],
        )
        outcome = result.unit_outcomes[0]
        self.assertEqual(outcome.disposition, "UNSUPPORTED")
        self.assertEqual(
            outcome.failure_code,
            "RULE_MODEL_OUTPUT_TRUNCATED",
        )
        self.assertEqual(outcome.attempt_count, 3)

    def test_v4_skips_pure_directed_art_and_sports_units_before_model(
        self,
    ) -> None:
        cases = (
            (
                "第六条 小学教育（全科教师）专业纳入重庆市农村小学"
                "全科教师定向培养计划，在本科提前批次录取。",
                "定向培养计划",
            ),
            (
                "1.音乐学、音乐表演专业发声器官及呼吸器官无疾病。",
                "音乐学",
            ),
            (
                "3.美术学、绘画、视觉传达设计、环境设计、服装与服饰"
                "设计、数字媒体艺术、影视摄影与制作不招收色盲考生。",
                "视觉传达设计",
            ),
            (
                "第十二条 音乐表演专业仅招收声乐、钢琴、二胡方向的"
                "考生。",
                "音乐表演",
            ),
            (
                "第十三条 舞蹈学、舞蹈表演专业只招收中国舞舞种。",
                "中国舞",
            ),
            (
                "第五条 体育类招生\n报考学校体育类专业的考生，需参加"
                "生源省体育类专业统考。",
                "体育类",
            ),
        )

        for text, marker in cases:
            with self.subTest(marker=marker):
                model = ScriptedUnitModel(
                    lambda _request: self.fail(
                        "V1 范围外单元不应调用模型"
                    )
                )
                result = MODULE.resolve_extraction_version(
                    "source-unit-v4"
                ).extractor.extract(
                    source_unit_request(
                        text,
                        model,
                        extraction_version="source-unit-v4",
                        prompt_version=(
                            MODULE.SOURCE_UNIT_PROMPT_VERSION_V13
                        ),
                        schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
                    )
                )

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(model.requests, [])
                self.assertEqual(len(result.unit_outcomes), 1)
                outcome = result.unit_outcomes[0]
                self.assertEqual(
                    outcome.disposition,
                    "OUT_OF_V1_SCOPE",
                )
                self.assertEqual(outcome.failure_code, "")
                self.assertIn(
                    "V1_ADMISSION_SCOPE_EXCLUSION",
                    {
                        event.get("kind")
                        for event in outcome.normalization_events
                    },
                )

    def test_v4_mixed_article_skips_art_items_but_keeps_ordinary_rule(
        self,
    ) -> None:
        text = (
            "第四章 报考条件\n"
            "第十一条 考生身体条件须符合《普通高等学校招生体检工作"
            "指导意见》要求，学校部分专业报考条件如下：\n"
            "1.音乐学、音乐表演专业发声器官及呼吸器官无疾病。\n"
            "2.化学、材料类、生物科学、生物技术专业不招收色弱、"
            "色盲考生。\n"
            "3.美术学、绘画、视觉传达设计、环境设计、服装与服饰"
            "设计、数字媒体艺术、影视摄影与制作不招收色盲考生。\n"
            "第十二条 音乐表演专业仅招收钢琴、二胡方向的考生。\n"
            "第十三条 舞蹈学、舞蹈表演专业只招收中国舞舞种。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "化学、材料类" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "模型不抽取。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "ordinary-color-vision",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [
                                    "化学",
                                    "材料类",
                                    "生物科学",
                                    "生物技术",
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision"
                                ],
                                "requirement": {
                                    "kind": "FORBIDDEN_VALUES",
                                    "field": (
                                        "physical_exam.color_vision"
                                    ),
                                    "values": [
                                        "COLOR_WEAK",
                                        "COLOR_BLIND",
                                    ],
                                },
                                "reason_code": (
                                    "COLOR_VISION_RESTRICTED_MAJOR"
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
                        "review_note": "普通专业色觉限制。",
                    }
                )
            return {"units": units}

        model = ScriptedUnitModel(respond)
        request = source_unit_request(
            text,
            model,
            extraction_version="source-unit-v4",
            prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V12,
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        request = replace(
            request,
            plan=MODULE.EnrollmentPlanSnapshot(
                rows=(),
                province_adapter=None,
            ),
        )
        result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(request)

        self.assertTrue(result.succeeded, result.failure)
        outcomes_by_text = {
            unit.text: outcome
            for unit, outcome in zip(
                result.source_units.units,
                result.unit_outcomes,
                strict=True,
            )
        }
        music_health = outcomes_by_text[
            next(
                text
                for text in outcomes_by_text
                if "发声器官" in text
            )
        ]
        ordinary_vision = outcomes_by_text[
            next(
                text
                for text in outcomes_by_text
                if "化学、材料类" in text
            )
        ]
        art_vision = outcomes_by_text[
            next(
                text
                for text in outcomes_by_text
                if "美术学、绘画" in text
            )
        ]
        music_direction = outcomes_by_text[
            next(
                text
                for text in outcomes_by_text
                if "音乐表演专业仅招收" in text
            )
        ]
        dance = outcomes_by_text[
            next(
                text
                for text in outcomes_by_text
                if "中国舞舞种" in text
            )
        ]

        self.assertEqual(
            music_health.disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(
            art_vision.disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(
            music_direction.disposition,
            "OUT_OF_V1_SCOPE",
        )
        self.assertEqual(dance.disposition, "OUT_OF_V1_SCOPE")
        self.assertEqual(ordinary_vision.disposition, "RULE")
        self.assertEqual(
            sorted(
                rule["expression"]["value"]
                for rule in ordinary_vision.rules
            ),
            ["COLOR_BLIND", "COLOR_WEAK"],
        )
        for rule in ordinary_vision.rules:
            self.assertEqual(
                {
                    (
                        evidence["quote"],
                        evidence["start_offset"],
                        evidence["end_offset"],
                    )
                    for evidence in rule["evidence"]
                },
                {
                    (
                        "化学、材料类、生物科学、生物技术专业"
                        "不招收色弱、色盲考生。",
                        2,
                        31,
                    )
                },
            )
        requested_text = "\n".join(
            unit.text
            for request in model.requests
            for unit in request.units
        )
        self.assertNotIn("发声器官", requested_text)
        self.assertNotIn("美术学、绘画", requested_text)
        self.assertNotIn("中国舞舞种", requested_text)

    def test_v4_baoding_art_children_inherit_parent_scope(self) -> None:
        paragraphs = (
            (
                "11.音乐学[器乐]本科专业只招小提琴、钢琴器种考生；"
                "音乐教育[器乐主项]本科专业只招钢琴、琵琶器种考生。"
            ),
            (
                "13.航空服务艺术与管理专业报考条件"
                "航空服务艺术与管理为校企合作专业，考生身体要求以当年"
                "高考体检表为准，相关要求如下："
            ),
            "（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；",
            (
                "（3）五官端正、身材匀称、肤色健康，无“X”形腿、"
                "“O”形腿，无骨关节疾病或畸形；"
            ),
            (
                "（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、"
                "无自残型疤痕；"
            ),
            "（5）无精神病史，肝功能正常，无各类慢性疾病；",
            "14.英语专业只招英语语种考生。",
        )
        text = "\n\n".join(paragraphs)

        def respond(request):
            self.assertEqual(len(request.units), 1)
            unit = request.units[0]
            self.assertIn("14.英语专业", unit.text)
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "baoding-english-language",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": ["英语"],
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
                        "review_note": "普通英语语种要求。",
                    }
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v4",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V13,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        outcomes_by_text = {
            unit.text: outcome
            for unit, outcome in zip(
                result.source_units.units,
                result.unit_outcomes,
                strict=True,
            )
        }
        for marker in (
            "音乐学[器乐]",
            "航空服务艺术与管理专业报考条件",
            "男生身高175",
            "五官端正",
            "身体裸露部位",
            "无精神病史",
        ):
            outcome = outcomes_by_text[
                next(
                    unit_text
                    for unit_text in outcomes_by_text
                    if marker in unit_text
                )
            ]
            self.assertEqual(
                outcome.disposition,
                "OUT_OF_V1_SCOPE",
                msg=marker,
            )
            self.assertEqual(outcome.rules, ())
            self.assertEqual(outcome.advisories, ())

        ordinary = outcomes_by_text[
            next(
                unit_text
                for unit_text in outcomes_by_text
                if "14.英语专业" in unit_text
            )
        ]
        self.assertEqual(ordinary.disposition, "RULE")

    def test_v4_post_extraction_scope_fallback_converts_unsupported(
        self,
    ) -> None:
        parent_text = (
            "13.航空服务艺术与管理专业报考条件"
            "航空服务艺术与管理为校企合作专业，考生身体要求以当年"
            "高考体检表为准，相关要求如下："
        )
        child_text = (
            "（1）男生身高175厘米～185厘米；"
            "女生身高163厘米～175厘米；"
        )
        parent = MODULE.RuleSourceUnit(
            unit_id="rsu_scope_parent",
            clause_group_id="rsg_scope_parent",
            source_section="招生章程",
            start=0,
            end=len(parent_text),
            text=parent_text,
            text_sha256=MODULE.sha256_text(parent_text),
            unit_type="PARAGRAPH",
        )
        child = MODULE.RuleSourceUnit(
            unit_id="rsu_scope_child",
            clause_group_id="rsg_scope_child",
            source_section="招生章程",
            start=len(parent_text) + 2,
            end=len(parent_text) + 2 + len(child_text),
            text=child_text,
            text_sha256=MODULE.sha256_text(child_text),
            unit_type="PARAGRAPH",
        )
        request = source_unit_request(
            parent_text + "\n\n" + child_text,
            ScriptedUnitModel(
                lambda _request: self.fail("fallback 测试不应调用模型")
            ),
            extraction_version="source-unit-v4",
            prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V13,
            schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
        )
        outcome = MODULE.RuleUnitOutcome(
            unit_id=child.unit_id,
            disposition="UNSUPPORTED",
            rules=(),
            evidence=(),
            review_note="受控画像字段无法表达",
            failure_code="RULE_MODEL_UNSUPPORTED",
            failure_message="受控画像字段无法表达",
            attempt_count=1,
        )
        extractor = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor

        filtered_outcomes, filtered_candidates = (
            extractor._filter_v1_excluded_rule_scopes(
                request,
                (parent, child),
                [outcome],
                [],
            )
        )

        self.assertEqual(filtered_candidates, [])
        self.assertEqual(len(filtered_outcomes), 1)
        filtered = filtered_outcomes[0]
        self.assertEqual(filtered.disposition, "OUT_OF_V1_SCOPE")
        self.assertEqual(filtered.failure_code, "")
        self.assertEqual(filtered.failure_message, "")
        self.assertEqual(
            filtered.disposition_source,
            MODULE.V1_ADMISSION_SCOPE_POLICY_VERSION_V2,
        )
        event = filtered.normalization_events[-1]
        self.assertEqual(
            event["kind"],
            MODULE.V1_SCOPE_EXCLUSION_NORMALIZATION_EVENT,
        )
        self.assertEqual(
            event["stage"],
            "POST_EXTRACTION_FALLBACK",
        )
        self.assertEqual(
            event["scope_context_unit_id"],
            parent.unit_id,
        )

    def test_v4_filters_art_scope_from_mixed_extracted_rule(self) -> None:
        text = (
            "第一条 外语要求\n"
            "软件工程、视觉传达设计专业外语语种限英语。\n"
        )

        def respond(request):
            units = []
            for unit in request.units:
                if "软件工程" not in unit.text:
                    units.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "标题或引导语。",
                        }
                    )
                    continue
                units.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "software-and-visual-english",
                                "rule_type": "SUBJECT_REQUIREMENT",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": [
                                    "软件工程",
                                    "视觉传达设计",
                                ],
                                "major_scope_items": [
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "软件工程",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                                "role": "MAJOR_SCOPE",
                                            }
                                        ],
                                    },
                                    {
                                        "relation": "DIRECT",
                                        "source_name": "视觉传达设计",
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    unit.unit_id
                                                ),
                                                "quote": unit.text,
                                                "role": "MAJOR_SCOPE",
                                            }
                                        ],
                                    },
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
                                    "FOREIGN_LANGUAGE_REQUIREMENT"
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
                        "review_note": "外语语种限制。",
                    }
                )
            return {"units": units}

        result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v4",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V12,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(result.candidates), 1)
        rule = result.candidates[0]["normalized_rule"]
        self.assertEqual(rule["major_names"], ["软件工程"])
        self.assertEqual(
            rule["v1_scope_exclusions"],
            [
                {
                    "major_names": ["视觉传达设计"],
                    "reason_code": (
                        MODULE.OUT_OF_V1_ART_SPECIAL
                    ),
                    "policy_version": (
                        MODULE.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                    ),
                    "art_special_major_roster_version": (
                        MODULE.ART_SPECIAL_MAJOR_ROSTER_VERSION
                    ),
                }
            ],
        )
        self.assertEqual(rule["excluded_major_names"], [])
        self.assertEqual(
            [
                item["source_name"]
                for item in rule["major_scope_items"]
            ],
            ["软件工程"],
        )
        template = next(
            item
            for item in result.rule_templates
            if item["template_id"]
            == result.candidates[0]["rule_template_id"]
        )
        self.assertEqual(
            template["v1_scope_exclusions"],
            rule["v1_scope_exclusions"],
        )
        self.assertEqual(
            template["excluded_major_selectors"],
            [],
        )
        rule_outcome = next(
            outcome
            for outcome in result.unit_outcomes
            if outcome.disposition == "RULE"
        )
        self.assertTrue(
            any(
                event.get("kind")
                == "V1_ADMISSION_SCOPE_EXCLUSION"
                for event in rule_outcome.normalization_events
            )
        )
        self.assertEqual(
            rule_outcome.normalization_events[-1][
                "removed_scope_names"
            ],
            ["视觉传达设计"],
        )
        self.assertEqual(
            rule_outcome.normalization_events[-1][
                "reason_code"
            ],
            MODULE.OUT_OF_V1_ART_SPECIAL,
        )

    def test_v4_post_admission_language_notices_skip_model(
        self,
    ) -> None:
        cases = (
            (
                "（二）外国语言文学类中的翻译专业，在大类专业分流时"
                "考生语种须为英语。",
                "NAMED_MAJORS",
                ["翻译"],
            ),
            (
                "（三）学校以英语作为公共基础外语安排教学。",
                "ALL_MAJORS_EXPLICIT",
                [],
            ),
        )

        for text, expected_scope, expected_majors in cases:
            with self.subTest(scope=expected_scope):
                model = ScriptedUnitModel(
                    lambda _request: self.fail(
                        "录取后语言安排不应调用主模型"
                    )
                )
                result = MODULE.resolve_extraction_version(
                    "source-unit-v4"
                ).extractor.extract(
                    source_unit_request(
                        text,
                        model,
                        extraction_version="source-unit-v4",
                        prompt_version=(
                            MODULE.SOURCE_UNIT_PROMPT_VERSION_V13
                        ),
                        schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
                    )
                )

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(model.requests, [])
                self.assertEqual(result.candidates, ())
                self.assertEqual(len(result.unit_outcomes), 1)
                outcome = result.unit_outcomes[0]
                self.assertEqual(outcome.disposition, "ADVISORY")
                self.assertEqual(len(outcome.advisories), 1)
                advisory = outcome.advisories[0]
                self.assertEqual(advisory["kind"], "LANGUAGE")
                self.assertEqual(
                    advisory["scope_basis"],
                    expected_scope,
                )
                self.assertEqual(
                    advisory["major_names"],
                    expected_majors,
                )
                self.assertEqual(
                    outcome.disposition_source,
                    MODULE.POST_ADMISSION_LANGUAGE_ADVISORY_DISPOSITION_SOURCE,
                )

    def test_v5_all_majors_english_public_course_skips_model(
        self,
    ) -> None:
        for text in (
            "第三十四条 我校各专业（类）不限制语种，"
            "但只开设英语公共课。",
            "第十七条 为了便于组织教学，考生入学后外语公共课及"
            "相关专业课程将全部采用英语教学，请非英语语种考生慎报。",
        ):
            with self.subTest(text=text[:20]):
                model = ScriptedUnitModel(
                    lambda _request: self.fail(
                        "v5 全校英语教学提醒不应调用主模型"
                    )
                )

                result = MODULE.resolve_extraction_version(
                    "source-unit-v5"
                ).extractor.extract(
                    source_unit_request(
                        text,
                        model,
                        extraction_version="source-unit-v5",
                        prompt_version="v14",
                        schema_key="m8_rule_extract_units_v9",
                    )
                )

                self.assertTrue(result.succeeded, result.failure)
                self.assertEqual(model.requests, [])
                self.assertEqual(len(result.unit_outcomes), 1)
                outcome = result.unit_outcomes[0]
                self.assertEqual(outcome.disposition, "ADVISORY")
                self.assertEqual(
                    outcome.disposition_source,
                    MODULE.POST_ADMISSION_LANGUAGE_ADVISORY_DISPOSITION_SOURCE,
                )
                self.assertEqual(
                    outcome.advisories[0]["scope_basis"],
                    "ALL_MAJORS_EXPLICIT",
                )

    def test_v4_article_nineteen_keeps_five_advisories_without_rules(
        self,
    ) -> None:
        text = (
            "第十九条 根据专业特点、行业需求和培养目标：\n"
            "（一）报考师范专业的考生，还应参考相关省市教师资格认定的"
            "体检标准，如身体健康状况不符合相关要求的，建议谨慎报考；"
            "口吃的考生建议谨慎报考师范类专业；考生因身体受限不宜就读"
            "的专业，建议谨慎报考。\n"
            "（二）外国语言文学类中的翻译专业，在大类专业分流时"
            "考生语种须为英语。\n"
            "（三）学校以英语作为公共基础外语安排教学。"
        )

        def respond(request):
            request_texts = [unit.text for unit in request.units]
            self.assertEqual(len(request_texts), 1)
            self.assertIn("根据专业特点", request_texts[0])
            self.assertNotIn("口吃", request_texts[0])
            self.assertNotIn("大专业分流", request_texts[0])
            self.assertNotIn("公共基础外语", request_texts[0])
            return {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "引导语不形成资格规则。",
                    }
                    for unit in request.units
                ]
            }

        model = ScriptedUnitModel(respond)
        result = MODULE.resolve_extraction_version(
            "source-unit-v4"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v4",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V13,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(result.candidates, ())
        self.assertNotIn(
            "UNSUPPORTED",
            {outcome.disposition for outcome in result.unit_outcomes},
        )
        self.assertNotIn(
            "RULE",
            {outcome.disposition for outcome in result.unit_outcomes},
        )
        advisories = [
            advisory
            for outcome in result.unit_outcomes
            for advisory in outcome.advisories
        ]
        self.assertEqual(len(advisories), 5)
        self.assertEqual(
            {
                kind: sum(
                    advisory["kind"] == kind
                    for advisory in advisories
                )
                for kind in ("HEALTH", "LANGUAGE")
            },
            {"HEALTH": 3, "LANGUAGE": 2},
        )
        health_advisories = [
            advisory
            for advisory in advisories
            if advisory["kind"] == "HEALTH"
        ]
        self.assertEqual(
            [
                advisory["scope_basis"]
                for advisory in health_advisories
            ],
            ["NAMED_MAJORS", "NAMED_MAJORS", "POLICY_SCOPED"],
        )
        self.assertEqual(
            [
                advisory["major_names"]
                for advisory in health_advisories
            ],
            [["师范专业"], ["师范类专业"], []],
        )

    def test_anhui_medical_explicit_all_major_complement_is_normalized(
        self,
    ) -> None:
        article = (
            "第十六条 学校2025年招生专业中除公共事业管理、"
            "健康服务与管理、健康服务与管理（中外合作办学）、"
            "法学、养老服务管理、大数据管理与应用、知识产权、"
            "运动康复、医疗保险等专业外，其余专业均不接收"
            "色盲色弱考生就读。听力受限、斜视、嗅觉迟钝、"
            "口吃等需慎报医学类专业，其它体检项目参照"
            "《普通高等学校招生体检工作指导意见》"
            "（教学〔2003〕3号）及有关补充规定执行。"
            "新生入学后，将进行体检复查。"
        )
        text = f"{article}\n"
        model_excluded_major_names = [
            "公共事业管理",
            "健康服务与管理",
            "健康服务与管理（中外合作办学）",
            "法学",
            "养老服务管理",
            "大数据管理与应用",
            "知识产权",
            "运动康复",
            "医疗保险",
        ]
        excluded_major_names = [
            "公共事业管理",
            "健康服务与管理",
            "健康服务与管理(中外合作办学)",
            "法学",
            "养老服务管理",
            "大数据管理与应用",
            "知识产权",
            "运动康复",
            "医疗保险",
        ]
        condition_quote = (
            "除公共事业管理、健康服务与管理、"
            "健康服务与管理（中外合作办学）、法学、养老服务管理、"
            "大数据管理与应用、知识产权、运动康复、医疗保险等"
            "专业外，其余专业均不接收色盲色弱考生就读。"
        )
        advisory_quote = (
            "听力受限、斜视、嗅觉迟钝、口吃等需慎报医学类专业"
        )

        def respond(request):
            source_unit = next(
                unit
                for unit in request.units
                if "色盲色弱" in unit.text
            )
            self.assertIn(condition_quote, source_unit.text)
            self.assertIn(advisory_quote, source_unit.text)
            outputs = []
            for unit in request.units:
                if unit.unit_id != source_unit.unit_id:
                    outputs.append(
                        {
                            "unit_id": unit.unit_id,
                            "disposition": "NOT_RELEVANT",
                            "rules": [],
                            "review_note": "非体检规则正文。",
                        }
                    )
                    continue
                outputs.append(
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "RULE",
                        "rules": [
                            {
                                "rule_key": "anhui-color-restriction",
                                "rule_type": "PHYSICAL_RESTRICTION",
                                "scope_basis": "NAMED_MAJORS",
                                "major_names": model_excluded_major_names,
                                "major_scope_items": [
                                    {
                                        "relation": "EXCLUDED",
                                        "source_name": major_name,
                                        "evidence": [
                                            {
                                                "source_unit_id": (
                                                    source_unit.unit_id
                                                ),
                                                "quote": condition_quote,
                                            }
                                        ],
                                    }
                                    for major_name in (
                                        model_excluded_major_names
                                    )
                                ],
                                "required_profile_fields": [
                                    "physical_exam.color_vision",
                                    "physical_exam.color_discrimination",
                                ],
                                "requirement": {
                                    "kind": "ANY",
                                    "requirements": [
                                        {
                                            "kind": "FORBIDDEN_VALUES",
                                            "field": (
                                                "physical_exam."
                                                "color_vision"
                                            ),
                                            "values": [
                                                "COLOR_WEAK",
                                                "COLOR_BLIND",
                                            ],
                                        },
                                        {
                                            "kind": "FORBIDDEN_VALUES",
                                            "field": (
                                                "physical_exam."
                                                "color_discrimination"
                                            ),
                                            "values": ["IMPAIRED"],
                                        },
                                    ],
                                },
                                "reason_code": "COLOR_VISION_RESTRICTED",
                                "evidence": [
                                    {
                                        "source_unit_id": (
                                            source_unit.unit_id
                                        ),
                                        "quote": condition_quote,
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "advisories": [
                            {
                                "kind": "HEALTH",
                                "condition_text": advisory_quote,
                                "scope_basis": "POLICY_SCOPED",
                                "major_names": [],
                                "evidence": [
                                    {
                                        "source_unit_id": (
                                            source_unit.unit_id
                                        ),
                                        "quote": advisory_quote,
                                        "role": "CONDITION",
                                    }
                                ],
                            }
                        ],
                        "review_note": "色盲色弱硬限制与慎报医学提醒。",
                    }
                )
            return {"units": outputs}

        result = MODULE.resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            source_unit_request(
                text,
                ScriptedUnitModel(respond),
                extraction_version="source-unit-v6",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V15,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY_V9,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertNotIn(
            "UNSUPPORTED",
            {outcome.disposition for outcome in result.unit_outcomes},
        )
        candidates = [
            candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["rule_type"]
            == "PHYSICAL_RESTRICTION"
        ]
        self.assertEqual(len(candidates), 2)
        self.assertEqual(
            {
                candidate["normalized_rule"]["requirement"]["values"][0]
                for candidate in candidates
            },
            {"COLOR_WEAK", "COLOR_BLIND"},
        )
        for candidate in candidates:
            self.assertEqual(
                candidate["compile_status"],
                "VALID",
                msg=json.dumps(candidate, ensure_ascii=False, indent=2),
            )
            rule = candidate["normalized_rule"]
            self.assertEqual(rule["scope_basis"], "ALL_MAJORS_EXPLICIT")
            self.assertEqual(rule["major_names"], [])
            self.assertEqual(
                rule["excluded_major_names"],
                excluded_major_names,
            )
            self.assertEqual(
                [
                    item["relation"]
                    for item in rule["major_scope_items"]
                ],
                ["ALL_MAJORS", *(["EXCLUDED"] * 9)],
            )
            self.assertEqual(
                rule["required_profile_fields"],
                ["physical_exam.color_vision"],
            )
            self.assertNotIn(
                "physical_exam.color_discrimination",
                json.dumps(rule["requirement"], ensure_ascii=False),
            )
            template = next(
                item
                for item in result.rule_templates
                if item["template_id"]
                == candidate["rule_template_id"]
            )
            self.assertEqual(
                template["excluded_major_selectors"],
                sorted(
                    {
                        "EXCEPTION_MAJOR:"
                        + MODULE.physical._normalized_name(name)
                        for name in excluded_major_names
                    }
                ),
            )
            self.assertNotIn(
                "EXCEPTION_MARKER:中外合作办学",
                template["excluded_major_selectors"],
            )
            self.assertNotIn(
                "EXCEPTION_MAJOR:医疗保险等",
                template["excluded_major_selectors"],
            )

        advisories = [
            advisory
            for outcome in result.unit_outcomes
            for advisory in outcome.advisories
            if advisory["kind"] == "HEALTH"
        ]
        self.assertEqual(len(advisories), 1)
        self.assertEqual(advisories[0]["scope_basis"], "NAMED_MAJORS")
        self.assertEqual(advisories[0]["major_names"], ["医学类专业"])

    def test_v3_preserves_previous_directed_scope_behavior(self) -> None:
        text = (
            "第六条 小学教育（全科教师）专业纳入重庆市农村小学"
            "全科教师定向培养计划。\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "旧版本由模型处置。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v3"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v3",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "NOT_RELEVANT",
        )

    def test_v6_extracts_bjtu_article_18_required_color_rules(
        self,
    ) -> None:
        text = (
            "第十八条 体检标准参照执行教育部、原卫生部、中国残疾人"
            "联合会制定的《普通高等学校招生体检工作指导意见》（简称"
            "“指导意见”）及有关补充规定，对指导意见中第一条列出的"
            "六类疾病者不予录取；所有艺术类专业、交通运输（中外合作办学）"
            "专业要求无色盲，能准确识别红、黄、绿、蓝、紫各种颜色中"
            "任何一种颜色的导线、按键、信号灯、几何图形；纳米材料与技术"
            "（中外合作办学）、环境工程（中外合作办学）专业要求无色盲"
            "色弱，能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色"
            "的导线、按键、信号灯、几何图形。\n"
        )
        model = ScriptedUnitModel(
            lambda request: {
                "units": [
                    {
                        "unit_id": unit.unit_id,
                        "disposition": "NOT_RELEVANT",
                        "rules": [],
                        "review_note": "模型漏抽，由确定性色觉规则恢复。",
                    }
                    for unit in request.units
                ]
            }
        )

        result = MODULE.resolve_extraction_version(
            "source-unit-v6"
        ).extractor.extract(
            source_unit_request(
                text,
                model,
                extraction_version="source-unit-v6",
                prompt_version=MODULE.SOURCE_UNIT_PROMPT_VERSION_V15,
                schema_key=MODULE.SOURCE_UNIT_SCHEMA_KEY_V9,
            )
        )

        self.assertTrue(result.succeeded, result.failure)
        self.assertEqual(len(model.requests), 1)
        self.assertTrue(
            any("第十八条" in unit.text for unit in model.requests[0].units)
        )
        self.assertEqual(
            result.unit_outcomes[0].disposition,
            "RULE",
        )
        candidates = {
            candidate["normalized_rule"]["expression"]["value"]: candidate
            for candidate in result.candidates
            if candidate["normalized_rule"]["rule_type"]
            == "PHYSICAL_RESTRICTION"
        }
        self.assertEqual(
            set(candidates),
            {"COLOR_WEAK", "COLOR_BLIND", "IMPAIRED"},
        )
        for candidate in candidates.values():
            self.assertEqual(
                candidate["compile_status"],
                "VALID",
                msg=json.dumps(
                    candidate,
                    ensure_ascii=False,
                    indent=2,
                ),
            )
            self.assertNotIn(
                "INHERITED_TARGET_MISSING",
                str(candidate.get("compile_reason") or ""),
            )
        self.assertEqual(
            candidates["COLOR_WEAK"]["normalized_rule"]["major_names"],
            [
                "纳米材料与技术(中外合作办学)",
                "环境工程(中外合作办学)",
            ],
        )
        expected_names = [
            "交通运输(中外合作办学)",
            "纳米材料与技术(中外合作办学)",
            "环境工程(中外合作办学)",
        ]
        for value in ("COLOR_BLIND", "IMPAIRED"):
            candidate = candidates[value]
            rule = candidate["normalized_rule"]
            self.assertEqual(rule["major_names"], expected_names)
            self.assertNotIn("艺术类", rule["major_names"])
            self.assertEqual(
                rule["v1_scope_exclusions"],
                [
                    {
                        "major_names": ["艺术类"],
                        "reason_code": MODULE.OUT_OF_V1_ART_SPECIAL,
                        "policy_version": (
                            MODULE.V1_ADMISSION_SCOPE_POLICY_VERSION_V2
                        ),
                        "art_special_major_roster_version": (
                            MODULE.ART_SPECIAL_MAJOR_ROSTER_VERSION
                        ),
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()
