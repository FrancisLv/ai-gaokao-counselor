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

        self.assertEqual(inventory.version, "hard-cues-v1")
        self.assertIn("LIMITED_ENROLLMENT", hits_by_unit[units.units[0].unit_id])
        self.assertIn("PHYSICAL_EXAM", hits_by_unit[units.units[2].unit_id])
        self.assertNotIn(units.units[1].unit_id, hits_by_unit)
        self.assertEqual(
            {unit.unit_type for unit in units.units},
            {"ARTICLE"},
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


if __name__ == "__main__":
    unittest.main()
