from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "charter_rule_source_units.py"
SPEC = importlib.util.spec_from_file_location(
    "charter_rule_source_units",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterRuleSourceUnitTests(unittest.TestCase):
    def test_conventional_numbered_clause_groups_are_scoped_by_section(
        self,
    ) -> None:
        text = (
            "一、总则\n"
            "1.学校严格执行招生规定。\n"
            "二、录取规则\n"
            "1.学校按投档成绩择优录取。\n"
            "（1）普通类按分数优先录取。\n"
        )

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            section: list[str],
            *,
            role: str = "BODY",
        ) -> dict:
            start = text.index(value)
            article = section[-1] if section[-1] == "1." else ""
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

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "6"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    "pblk_general_heading",
                    0,
                    "一、总则",
                    ["一、总则"],
                    role="CONTEXT",
                ),
                block(
                    "pblk_general_clause",
                    1,
                    "1.学校严格执行招生规定。",
                    ["一、总则", "1."],
                ),
                block(
                    "pblk_admission_heading",
                    2,
                    "二、录取规则",
                    ["二、录取规则"],
                    role="CONTEXT",
                ),
                block(
                    "pblk_admission_clause",
                    3,
                    "1.学校按投档成绩择优录取。",
                    ["二、录取规则", "1."],
                ),
                block(
                    "pblk_admission_item",
                    4,
                    "（1）普通类按分数优先录取。",
                    ["二、录取规则", "1."],
                ),
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-conventional-numbering",
            text=text,
            structure=structure,
        )

        units = {unit.structure_block_id: unit for unit in result.units}
        self.assertEqual(len(units), 3)
        self.assertEqual(
            units["pblk_general_clause"].source_section,
            "一、总则 > 1.",
        )
        self.assertEqual(
            units["pblk_admission_clause"].clause_group_id,
            units["pblk_admission_item"].clause_group_id,
        )
        self.assertNotEqual(
            units["pblk_general_clause"].clause_group_id,
            units["pblk_admission_clause"].clause_group_id,
        )

    def test_conventional_subsections_keep_same_article_number_separate(
        self,
    ) -> None:
        first = "1.严重心脏病、心肌病、高血压病。"
        second = "1.轻度色觉异常（俗称色弱）不能录取。"
        text = (
            "十、考生体检要求\n"
            "（一）患有下列疾病者，学校不予录取\n"
            f"{first}\n"
            "（二）患有下列疾病者，学校有关专业不予录取\n"
            f"{second}\n"
        )

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            section: list[str],
        ) -> dict:
            start = text.index(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": "BODY",
                "section_path": section,
                "article_label": "1.",
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "8"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    "pblk_first",
                    0,
                    first,
                    [
                        "十、考生体检要求",
                        "（一）患有下列疾病者，学校不予录取",
                        "1.",
                    ],
                ),
                block(
                    "pblk_second",
                    1,
                    second,
                    [
                        "十、考生体检要求",
                        "（二）患有下列疾病者，学校有关专业不予录取",
                        "1.",
                    ],
                ),
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-conventional-subsections",
            text=text,
            structure=structure,
        )

        units = {unit.structure_block_id: unit for unit in result.units}
        self.assertEqual(len(units), 2)
        self.assertNotEqual(
            units["pblk_first"].clause_group_id,
            units["pblk_second"].clause_group_id,
        )
        self.assertEqual(
            units["pblk_first"].source_section,
            "十、考生体检要求 > （一）患有下列疾病者，学校不予录取 > 1.",
        )
        self.assertEqual(
            units["pblk_second"].source_section,
            "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取 > 1.",
        )

    def test_enumerates_stable_articles_and_items_without_context_bleed(
        self,
    ) -> None:
        text = (
            "第一章 总则\n"
            "第一条 为规范招生工作，制定本章程。\n"
            "第二章 录取规则\n"
            "第十七条 外语语种\n"
            "（一）报考英语专业的考生，外语语种限招英语。\n"
            "（二）建议色弱考生慎重报考。\n"
            "第十八条 定向就业生\n"
            "学校只录取填报定向就业专业志愿的应届高中毕业生。\n"
        )

        first = MODULE.enumerate_rule_source_units(
            revision_id="revision-1",
            text=text,
        )
        second = MODULE.enumerate_rule_source_units(
            revision_id="revision-1",
            text=text,
        )

        self.assertEqual(
            [unit.unit_id for unit in first.units],
            [unit.unit_id for unit in second.units],
        )
        self.assertEqual(
            [unit.clause_group_id for unit in first.units],
            [unit.clause_group_id for unit in second.units],
        )
        self.assertIn("ARTICLE", {unit.unit_type for unit in first.units})
        self.assertIn("ITEM", {unit.unit_type for unit in first.units})
        self.assertNotIn(
            "第一章 总则",
            {unit.text.strip() for unit in first.units},
        )

        items = [
            unit
            for unit in first.units
            if unit.source_section.startswith("第二章 录取规则 > 第十七条")
            and unit.unit_type == "ITEM"
        ]
        self.assertEqual(len(items), 2)
        self.assertEqual(
            {unit.clause_group_id for unit in items},
            {items[0].clause_group_id},
        )
        self.assertTrue(items[0].unit_id.startswith("rsu_"))
        self.assertTrue(items[0].clause_group_id.startswith("rsg_"))
        self.assertTrue(items[0].text_sha256)
        for unit in first.units:
            self.assertEqual(text[unit.start : unit.end], unit.text)
            self.assertEqual(
                MODULE.sha256_text(unit.text),
                unit.text_sha256,
            )
        self.assertNotIn("第一条", items[0].text)
        self.assertNotIn("第十八条", items[1].text)

    def test_numbered_table_rows_are_distinct_units(self) -> None:
        text = (
            "第十九条 招生计划表\n"
            "专业组 | 专业代码 | 专业名称\n"
            "（01） | 11 | 英语\n"
            "（02） | 12 | 商务英语\n"
        )

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-table",
            text=text,
        )

        table_rows = [
            unit for unit in result.units if unit.unit_type == "TABLE_ROW"
        ]
        self.assertEqual(len(table_rows), 3)
        self.assertEqual(
            len({unit.unit_id for unit in table_rows}),
            len(table_rows),
        )
        self.assertTrue(all(unit.clause_group_id for unit in table_rows))

    def test_structure_blocks_drive_units_and_preserve_lineage(self) -> None:
        text = "\n".join(
            (
                "第一章 总则",
                "第一条 外语要求\n英语专业限招英语语种考生。",
                "（一）建议色弱考生慎重报考。",
                "专业 | 要求",
                "英语 | 色盲限报",
                "专业 | 体检",
                "英语 | 视力要求",
            )
        )

        def block(
            block_id: str,
            ordinal: int,
            kind: str,
            value: str,
            *,
            article: str = "",
            table_id: str = "",
            row_index: int = 0,
            header: bool = False,
        ) -> dict:
            start = text.index(value)
            result = {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": kind,
                "role": "BODY",
                "section_path": ["第一章 总则", article] if article else ["第一章 总则"],
                "article_label": article,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(text[: start + len(value)].encode("utf-8")),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }
            if table_id:
                result["table"] = {
                    "table_id": table_id,
                    "row_index": row_index,
                    "header": header,
                    "cells": [],
                }
            return result

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "HTML",
            "parser": {"name": "charter-html", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block("pblk_heading", 0, "HEADING", "第一章 总则"),
                block(
                    "pblk_article",
                    1,
                    "PARAGRAPH",
                    "第一条 外语要求\n英语专业限招英语语种考生。",
                    article="第一条 外语要求",
                ),
                block(
                    "pblk_item",
                    2,
                    "LIST_ITEM",
                    "（一）建议色弱考生慎重报考。",
                    article="第一条 外语要求",
                ),
                block(
                    "pblk_table_ok_1",
                    3,
                    "TABLE_ROW",
                    "专业 | 要求",
                    article="第一条 外语要求",
                    table_id="table_ok",
                    row_index=0,
                    header=True,
                ),
                block(
                    "pblk_table_ok_2",
                    4,
                    "TABLE_ROW",
                    "英语 | 色盲限报",
                    article="第一条 外语要求",
                    table_id="table_ok",
                    row_index=1,
                ),
                block(
                    "pblk_table_bad_1",
                    5,
                    "TABLE_ROW",
                    "专业 | 体检",
                    article="第一条 外语要求",
                    table_id="table_bad",
                    row_index=0,
                    header=True,
                ),
                block(
                    "pblk_table_bad_2",
                    6,
                    "TABLE_ROW",
                    "英语 | 视力要求",
                    article="第一条 外语要求",
                    table_id="table_bad",
                    row_index=1,
                ),
            ],
            "furniture": [
                {
                    "kind": "TOC",
                    "text": "目录 | 第一条 ........ 1",
                    "text_sha256": MODULE.sha256_text("目录 | 第一条 ........ 1"),
                    "pages": [1],
                    "locators": [{"page": 1}],
                }
            ],
            "diagnostics": [
                {
                    "diagnostic_id": "diag_bad_table",
                    "code": "TABLE_RELATION_LOST",
                    "severity": "WARNING",
                    "policy_version": "charter-parse-quality-v1",
                    "details": {
                        "reason": "ROW_INCOMPLETE",
                        "table_id": "table_bad",
                    },
                    "locators": [{"page": 1}],
                    "quote": "英语 | 视力要求",
                    "start_utf8": 0,
                    "end_utf8": 0,
                }
            ],
            "quality_status": "WARNING",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-structured",
            text=text,
            structure=structure,
            structure_sha256="c" * 64,
        )

        self.assertEqual(
            [unit.structure_block_id for unit in result.units],
            [
                "pblk_article",
                "pblk_item",
                "pblk_table_ok_1",
                "pblk_table_ok_2",
                "pblk_table_bad_1",
                "pblk_table_bad_2",
            ],
        )
        self.assertEqual(
            [unit.unit_type for unit in result.units],
            [
                "ARTICLE",
                "ITEM",
                "TABLE_ROW",
                "TABLE_ROW",
                "PARAGRAPH",
                "PARAGRAPH",
            ],
        )
        self.assertEqual(
            {unit.clause_group_id for unit in result.units[:4]}.__len__(),
            1,
        )
        self.assertEqual(result.parse_structure_sha256, "c" * 64)
        self.assertIn("TABLE_RELATION_LOST", result.quality_codes)
        self.assertNotIn(
            "目录 | 第一条 ........ 1",
            {unit.text for unit in result.units},
        )
        for unit in result.units:
            self.assertEqual(text[unit.start : unit.end], unit.text)

    def test_structure_context_is_excluded_and_articles_have_distinct_groups(
        self,
    ) -> None:
        text = (
            "第二章 录取规则\n"
            "本章规则适用于后续条款。\n"
            "第十七条 外语语种\n"
            "英语专业限招英语语种考生。\n"
            "第十八条 体检要求\n"
            "色弱考生不得报考农学专业。\n"
        )

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            *,
            role: str,
            article: str,
            section: list[str],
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

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "HTML",
            "parser": {"name": "charter-html", "version": "3"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    "pblk_chapter",
                    0,
                    "第二章 录取规则",
                    role="CONTEXT",
                    article="",
                    section=["第二章 录取规则"],
                ),
                block(
                    "pblk_intro",
                    1,
                    "本章规则适用于后续条款。",
                    role="CONTEXT",
                    article="",
                    section=["第二章 录取规则"],
                ),
                block(
                    "pblk_article_17",
                    2,
                    "第十七条 外语语种",
                    role="CONTEXT",
                    article="第十七条 外语语种",
                    section=["第二章 录取规则", "第十七条 外语语种"],
                ),
                block(
                    "pblk_body_17",
                    3,
                    "英语专业限招英语语种考生。",
                    role="BODY",
                    article="第十七条 外语语种",
                    section=["第二章 录取规则", "第十七条 外语语种"],
                ),
                block(
                    "pblk_article_18",
                    4,
                    "第十八条 体检要求",
                    role="CONTEXT",
                    article="第十八条 体检要求",
                    section=["第二章 录取规则", "第十八条 体检要求"],
                ),
                block(
                    "pblk_body_18",
                    5,
                    "色弱考生不得报考农学专业。",
                    role="BODY",
                    article="第十八条 体检要求",
                    section=["第二章 录取规则", "第十八条 体检要求"],
                ),
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-context",
            text=text,
            structure=structure,
        )

        self.assertEqual(
            [unit.structure_block_id for unit in result.units],
            ["pblk_body_17", "pblk_body_18"],
        )
        first, second = result.units
        self.assertEqual(
            first.source_section,
            "第二章 录取规则 > 第十七条 外语语种",
        )
        self.assertEqual(
            second.source_section,
            "第二章 录取规则 > 第十八条 体检要求",
        )
        self.assertNotEqual(
            first.clause_group_id,
            second.clause_group_id,
        )

    def test_isolated_context_article_is_kept_as_full_clause(self) -> None:
        text = (
            "第一章 总则\n"
            "第一条 根据法律法规制定本章程。\n"
            "第二条 学校全称：测试大学\n"
            "办学地点：湖南省长沙市。\n"
        )

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            *,
            role: str,
            article: str,
        ) -> dict:
            start = text.index(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": role,
                "section_path": ["第一章 总则", article],
                "article_label": article,
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    "pblk_article_1",
                    0,
                    "第一条 根据法律法规制定本章程。",
                    role="CONTEXT",
                    article="第一条 根据法律法规制定本章程。",
                ),
                block(
                    "pblk_article_2",
                    1,
                    "第二条 学校全称：测试大学",
                    role="CONTEXT",
                    article="第二条 学校全称：测试大学",
                ),
                block(
                    "pblk_body_2",
                    2,
                    "办学地点：湖南省长沙市。",
                    role="BODY",
                    article="第二条 学校全称：测试大学",
                ),
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-isolated-context",
            text=text,
            structure=structure,
        )

        self.assertEqual(
            [unit.structure_block_id for unit in result.units],
            ["pblk_article_1", "pblk_body_2"],
        )
        self.assertEqual(
            [unit.text for unit in result.units],
            [
                "第一条 根据法律法规制定本章程。",
                "办学地点：湖南省长沙市。",
            ],
        )

    def test_hard_cue_inventory_is_versioned_and_does_not_classify_units(
        self,
    ) -> None:
        text = (
            "第一章 录取规则\n"
            "第八条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第九条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
            "第十条 体检提醒\n"
            "建议色弱考生慎重报考。\n"
        )
        units = MODULE.enumerate_rule_source_units(
            revision_id="revision-cues",
            text=text,
        )

        inventory = MODULE.inventory_hard_cues(units.units)
        hits_by_unit: dict[str, set[str]] = {}
        for hit in inventory.hits:
            hits_by_unit.setdefault(hit.unit_id, set()).add(hit.cue_kind)

        self.assertEqual(inventory.version, "hard-cues-v5")
        self.assertIn("LIMITED_ENROLLMENT", hits_by_unit[units.units[0].unit_id])
        self.assertIn("PHYSICAL_EXAM", hits_by_unit[units.units[2].unit_id])
        self.assertNotIn(units.units[1].unit_id, hits_by_unit)
        self.assertEqual(
            {unit.unit_type for unit in units.units},
            {"ARTICLE"},
        )

    def test_hard_cues_v5_records_blocking_and_hint_strength(self) -> None:
        cases = (
            (
                "色盲考生不予录取。",
                "PHYSICAL_EXAM",
                MODULE.HARD_CUE_STRENGTH_BLOCKING,
            ),
            (
                "颁发毕业证书。",
                "GRADUATE_STATUS",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "无男女生比例限制。",
                "GENDER",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "只招男生。",
                "GENDER",
                MODULE.HARD_CUE_STRENGTH_BLOCKING,
            ),
            (
                "仅限应届毕业生报考。",
                "GRADUATE_STATUS",
                MODULE.HARD_CUE_STRENGTH_BLOCKING,
            ),
            (
                "只招收本科毕业生。",
                "GRADUATE_STATUS",
                MODULE.HARD_CUE_STRENGTH_BLOCKING,
            ),
            (
                "应届毕业生须完成毕业论文。",
                "GRADUATE_STATUS",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "不服从专业调剂作退档处理。",
                "LIMITED_ENROLLMENT",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "入学后统一组织体检复查。",
                "PHYSICAL_EXAM",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "中外合作办学项目培养安排。",
                "SPECIAL_PLAN",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "专项计划须规范招生管理。",
                "SPECIAL_PLAN",
                MODULE.HARD_CUE_STRENGTH_HINT,
            ),
            (
                "中外合作办学专业只招英语语种考生。",
                "SPECIAL_PLAN",
                MODULE.HARD_CUE_STRENGTH_BLOCKING,
            ),
        )
        for text, cue_kind, expected in cases:
            with self.subTest(text=text):
                unit = MODULE.RuleSourceUnit(
                    unit_id="rsu_000000000000000000000001",
                    clause_group_id="rsg_000000000000000000000001",
                    source_section="第一章 总则",
                    start=0,
                    end=len(text),
                    text=text,
                    text_sha256=MODULE.sha256_text(text),
                    unit_type="ARTICLE",
                )
                inventory = MODULE.inventory_hard_cues(
                    [unit],
                    version="hard-cues-v5",
                )
                matching = [
                    hit.strength
                    for hit in inventory.hits
                    if hit.cue_kind == cue_kind
                ]
                self.assertIn(expected, matching)

    def test_hard_cues_v4_keeps_all_hits_blocking(self) -> None:
        text = "颁发毕业证书。"
        unit = MODULE.RuleSourceUnit(
            unit_id="rsu_000000000000000000000001",
            clause_group_id="rsg_000000000000000000000001",
            source_section="第一章 总则",
            start=0,
            end=len(text),
            text=text,
            text_sha256=MODULE.sha256_text(text),
            unit_type="ARTICLE",
        )

        inventory = MODULE.inventory_hard_cues(
            [unit],
            version="hard-cues-v4",
        )

        self.assertTrue(inventory.hits)
        self.assertEqual(
            {hit.strength for hit in inventory.hits},
            {MODULE.HARD_CUE_STRENGTH_BLOCKING},
        )

    def test_coverage_plan_keeps_zero_candidate_units_unresolved(self) -> None:
        text = (
            "第一章 录取规则\n"
            "第八条 外语要求\n"
            "英语专业限招英语语种考生。\n"
            "第九条 学校地址\n"
            "学校地址为湖南省长沙市。\n"
        )
        unit_set = MODULE.enumerate_rule_source_units(
            revision_id="revision-coverage",
            text=text,
        )
        inventory = MODULE.inventory_hard_cues(unit_set.units)
        candidates = [
            {
                "candidate_id": "candidate-1",
                "doc_id": "revision-coverage",
                "source_text": unit_set.units[0].text,
                "clause_classification": "HARD_REQUIREMENT",
            }
        ]

        ledger = MODULE.build_coverage_plan(
            unit_set,
            inventory,
            candidates,
        )

        self.assertEqual(
            [item.disposition for item in ledger.units],
            ["RULE", ""],
        )
        self.assertEqual(ledger.units[0].candidate_ids, ("candidate-1",))
        self.assertEqual(ledger.summary.total_units, 2)
        self.assertEqual(ledger.summary.hard_cue_units, 1)
        self.assertEqual(ledger.summary.disposed_units, 1)
        self.assertEqual(ledger.summary.unresolved_units, 1)
        self.assertEqual(
            ledger.summary.unresolved_zero_candidate_units,
            1,
        )
        rebuilt = MODULE.build_coverage_plan(
            unit_set,
            inventory,
            candidates,
        )
        self.assertEqual(
            ledger.unit_snapshot_sha256,
            rebuilt.unit_snapshot_sha256,
        )
        self.assertEqual(ledger.ledger_sha256, rebuilt.ledger_sha256)
        self.assertEqual(len(ledger.ledger_sha256), 64)

    def test_plain_text_table_cells_are_one_article_unit(self) -> None:
        article = (
            "第十三条 学校2025年招生专业（类）如下表，"
            "高考综合改革省份的考生须符合专业选考科目要求。"
        )
        text = (
            "第四章 招生专业（类）录取要求\n"
            f"{article}\n"
            "序号\n"
            "学院名称\n"
            "招生专业目录\n"
            "学制\n"
            "1\n"
            "林学院\n"
            "林学类（含林学、森林保护、经济林）\n"
            "4年\n"
            "2\n"
            "林学院\n"
            "智慧林业\n"
            "4年\n"
        )

        cursor = 0

        def block(
            block_id: str,
            ordinal: int,
            value: str,
            *,
            role: str = "BODY",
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

        values = [
            "序号",
            "学院名称",
            "招生专业目录",
            "学制",
            "1",
            "林学院",
            "林学类（含林学、森林保护、经济林）",
            "4年",
            "2",
            "林学院",
            "智慧林业",
            "4年",
        ]
        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    "pblk_context",
                    0,
                    article,
                    role="CONTEXT",
                ),
                *[
                    block(
                        f"pblk_cell_{index}",
                        index + 1,
                        value,
                    )
                    for index, value in enumerate(values)
                ],
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-plain-table",
            text=text,
            structure=structure,
            structure_sha256="d" * 64,
        )
        self.assertFalse(
            any(
                unit.source_section.endswith(article)
                for unit in result.units
            )
        )
        self.assertGreater(
            result.excluded_plan_backed_subject_units,
            0,
        )

    def test_standalone_plain_text_subject_table_is_not_a_rule_source(self) -> None:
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

        values = text.splitlines()
        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "2"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(f"pblk_{index}", index, value)
                for index, value in enumerate(values)
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-standalone-table",
            text=text,
            structure=structure,
            structure_sha256="e" * 64,
        )
        self.assertFalse(
            any(unit.unit_type == "TABLE_ROW" for unit in result.units)
        )
        self.assertFalse(
            any("采矿工程" in unit.text for unit in result.units)
        )
        self.assertFalse(
            any("选考科目要求" in unit.text for unit in result.units)
        )

    def test_attachment_table_keeps_supported_note_and_drops_vocational_rows(self) -> None:
        text = (
            "第七章 联系方式\n"
            "第三十三条 学校招生联系方式\n"
            "招生咨询电话：0000-00000000\n"
            "附件\n"
            "专业\n"
            "高考综合改革省市的选科要求\n"
            "非高考改革省市的文理科要求等\n"
            "学制（年）\n"
            "学费标准（元）\n"
            "备注\n"
            "动物科学\n"
            "物理+化学\n"
            "理科\n"
            "4\n"
            "3600\n"
            "\n"
            "动物科学\n"
            "职高对口\n"
            "养殖类\n"
            "4\n"
            "3600\n"
            "只招湖南考生\n"
            "职高对口\n"
            "电子电工类\n"
            "4\n"
            "3600\n"
            "只招湖南考生\n"
            "教育学\n"
            "不提科目要求\n"
            "文/理科\n"
            "4\n"
            "4000\n"
            "只招湖南考生\n"
        )
        article = "第三十三条 学校招生联系方式"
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

        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "3"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(f"pblk_{index}", index, value)
                for index, value in enumerate(text.splitlines())
                if value
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-attachment-table",
            text=text,
            structure=structure,
            structure_sha256="f" * 64,
        )
        table_rows = [
            unit
            for unit in result.units
            if unit.unit_type == "TABLE_ROW"
        ]

        self.assertEqual(len(table_rows), 1)
        self.assertIn("教育学", table_rows[0].text)
        self.assertIn("只招湖南考生", table_rows[0].text)
        self.assertNotIn("职高对口", table_rows[0].text)
        self.assertNotIn("动物科学", table_rows[0].text)

    def test_narrative_attachment_hard_cues_are_not_dropped_as_context(self) -> None:
        text = (
            "第七章 联系方式\n"
            "第三十一条 学校招生联系方式\n"
            "招生咨询电话：0000-00000000\n"
            "附件2：\n"
            "二、患有下列疾病者，学校以下专业可不予录取\n"
            "1.轻度色觉异常（俗称色弱）不能录取的专业：化学、应用化学。\n"
            "2.色觉异常Ⅱ度（俗称色盲）不能录取的专业：除色弱专业外，还包括动画。\n"
            "3.不能准确识别红、黄、绿、蓝、紫各种颜色者不能录取的专业：除上述专业外，还包括会计学。\n"
            "三、患有下列疾病不宜就读的专业\n"
            "1.任何一眼矫正到4.8镜片度数大于400度的，不宜就读测控技术与仪器专业。\n"
        )
        cursor = 0

        def block(block_id: str, ordinal: int, value: str, role: str) -> dict:
            nonlocal cursor
            start = text.index(value, cursor)
            cursor = start + len(value)
            return {
                "block_id": block_id,
                "ordinal": ordinal,
                "kind": "PARAGRAPH",
                "role": role,
                "section_path": [
                    "第七章 联系方式",
                    "第三十一条 学校招生联系方式",
                ],
                "article_label": (
                    "第三十一条 学校招生联系方式"
                    if role == "BODY"
                    else ""
                ),
                "text": value,
                "start_utf8": len(text[:start].encode("utf-8")),
                "end_utf8": len(
                    text[: start + len(value)].encode("utf-8")
                ),
                "text_sha256": MODULE.sha256_text(value),
                "locator": {},
            }

        values = text.rstrip("\n").splitlines()
        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "4"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": [
                block(
                    f"pblk_{index}",
                    index,
                    value,
                    "BODY" if index == 1 else "CONTEXT",
                )
                for index, value in enumerate(values)
            ],
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-narrative-attachment",
            text=text,
            structure=structure,
            structure_sha256="a" * 64,
        )

        unit_text = "\n".join(unit.text for unit in result.units)
        self.assertIn("俗称色弱", unit_text)
        self.assertIn("俗称色盲", unit_text)
        self.assertIn("不能准确识别红、黄、绿、蓝、紫", unit_text)
        self.assertIn("不宜就读测控技术与仪器", unit_text)

    def test_semicolon_scoped_requirements_become_separate_units(self) -> None:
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
        blocks = [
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
                "role": "CONTEXT",
                "section_path": ["第四章 招生专业及录取要求", article],
                "article_label": article,
                "text": article,
                "start_utf8": len("第四章 招生专业及录取要求\n".encode()),
                "end_utf8": len("第四章 招生专业及录取要求\n".encode())
                + len(article.encode()),
                "text_sha256": MODULE.sha256_text(article),
                "locator": {},
            },
        ]
        structure = {
            "schema_version": "parsed-structure-v1",
            "format": "TXT",
            "parser": {"name": "charter-txt", "version": "3"},
            "quality_policy_version": "charter-parse-quality-v1",
            "canonical_text_sha256": MODULE.sha256_text(text),
            "blocks": blocks,
            "furniture": [],
            "diagnostics": [],
            "quality_status": "PASS",
        }

        result = MODULE.enumerate_rule_source_units(
            revision_id="revision-semicolon-requirements",
            text=text,
            structure=structure,
            structure_sha256="a" * 64,
        )

        self.assertEqual(result.unitization_version, "source-units-v5")
        self.assertEqual(len(result.units), 3)
        self.assertIn("英语语种", result.units[0].text)
        self.assertIn("绘画基础", result.units[1].text)
        self.assertIn("慎重填报", result.units[2].text)
        self.assertEqual(
            len({unit.clause_group_id for unit in result.units}),
            1,
        )
        for unit in result.units:
            self.assertEqual(text[unit.start : unit.end], unit.text)

    def test_plan_backed_subject_requirement_is_not_a_hard_cue(self) -> None:
        text = (
            "第一条 选科要求\n"
            "专业名称：采矿工程\n"
            "选考科目要求：物理，化学（2门科目考生均须选考方可报考）\n"
        )
        units = MODULE.enumerate_rule_source_units(
            revision_id="revision-subject-cue",
            text=text,
        )

        inventory = MODULE.inventory_hard_cues(units.units)
        self.assertFalse(units.units)
        self.assertFalse(
            any(
                hit.cue_kind == "SUBJECT_REQUIREMENT"
                for hit in inventory.hits
            )
        )


if __name__ == "__main__":
    unittest.main()
