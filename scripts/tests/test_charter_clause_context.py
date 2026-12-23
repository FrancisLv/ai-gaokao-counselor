from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from charter_clause_context import build_clause_contexts
from charter_rule_source_units import RuleSourceUnit


PARITY_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "testdata"
    / "charter_clause_context_parity.json"
)


def _unit(
    unit_id: str,
    text: str,
    *,
    start: int,
    clause_group_id: str = "",
    section: str = "九、录取原则、规则及要求",
    unit_type: str = "PARAGRAPH",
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


class CharterClauseContextTests(unittest.TestCase):
    def test_shared_cross_language_identity_fixtures(self) -> None:
        fixture = json.loads(
            PARITY_FIXTURE.read_text(encoding="utf-8")
        )
        for case in fixture["cases"]:
            with self.subTest(case=case["name"]):
                full_text = case["full_text"]
                cursor = 0
                units = []
                for spec in case["units"]:
                    start = full_text.index(spec["text"], cursor)
                    units.append(
                        _unit(
                            spec["unit_id"],
                            spec["text"],
                            start=start,
                            clause_group_id=spec["clause_group_id"],
                            section=spec["source_section"],
                            unit_type=spec["unit_type"],
                        )
                    )
                    cursor = start + len(spec["text"])
                contexts = build_clause_contexts(
                    revision_id=case["revision_id"],
                    full_text=full_text,
                    units=tuple(units),
                )
                self.assertEqual(
                    [
                        {
                            "context_id": context.context_id,
                            "grouping_basis": context.grouping_basis,
                            "lead_unit_id": context.lead_unit_id,
                            "start": context.start,
                            "end": context.end,
                            "member_ids": [
                                member.unit_id
                                for member in context.members
                            ],
                        }
                        for context in contexts
                    ],
                    case["contexts"],
                )

    def test_groups_lead_in_and_numbered_items_with_cross_language_identity(
        self,
    ) -> None:
        lines = [
            "航空服务艺术与管理专业要求如下：",
            "（1）身体健康；",
            "（2）无色盲色弱。",
        ]
        text = "\n".join(lines)
        units = (
            _unit("rsu_u1", lines[0], start=0, unit_type="ARTICLE"),
            _unit("rsu_u2", lines[1], start=17, unit_type="ITEM"),
            _unit("rsu_u3", lines[2], start=26, unit_type="ITEM"),
        )

        contexts = build_clause_contexts(
            revision_id="revision-parity",
            full_text=text,
            units=units,
        )

        self.assertEqual(len(contexts), 1)
        context = contexts[0]
        self.assertEqual(context.context_id, "rcc_c04257059528abaf0d82376f")
        self.assertEqual(
            context.grouping_version,
            "complete-clause-context-v2",
        )
        self.assertEqual(context.grouping_basis, "LEAD_IN_ITEMS")
        self.assertEqual(context.start, 0)
        self.assertEqual(context.end, 35)
        self.assertEqual(context.text, text)
        self.assertEqual(context.lead_unit_id, "rsu_u1")
        self.assertEqual(
            [member.unit_id for member in context.members],
            ["rsu_u1", "rsu_u2", "rsu_u3"],
        )
        self.assertEqual(
            [
                (
                    member.start,
                    member.end,
                    member.relative_start,
                    member.relative_end,
                )
                for member in context.members
            ],
            [
                (0, 16, 0, 16),
                (17, 25, 17, 25),
                (26, 35, 26, 35),
            ],
        )

    def test_groups_legacy_baoding_clause_and_keeps_tables_separate(
        self,
    ) -> None:
        lines = [
            "13.航空服务艺术与管理专业报考条件航空服务艺术与管理专业要求如下：",
            "（1）男生身高175厘米～185厘米。",
            "（2）视力无色弱、色盲。",
        ]
        text = "\n".join(lines)
        units = (
            _unit(
                "rsu_title",
                lines[0],
                start=0,
                clause_group_id="rsg_unique_title",
                section="招生章程",
                unit_type="PARAGRAPH",
            ),
            _unit(
                "rsu_item_1",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_unique_1",
                section="招生章程",
                unit_type="PARAGRAPH",
            ),
            _unit(
                "rsu_item_2",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_unique_2",
                section="招生章程",
                unit_type="PARAGRAPH",
            ),
            _unit(
                "rsu_table_1",
                "专业 | 体检",
                start=len(text) + 1,
                clause_group_id="rsg_table",
                section="招生章程",
                unit_type="TABLE_ROW",
            ),
            _unit(
                "rsu_table_2",
                "英语 | 色盲限报",
                start=len(text) + 1 + len("专业 | 体检") + 1,
                clause_group_id="rsg_table",
                section="招生章程",
                unit_type="TABLE_ROW",
            ),
        )
        full_text = (
            text
            + "\n专业 | 体检\n英语 | 色盲限报"
        )

        contexts = build_clause_contexts(
            revision_id="revision-legacy-baoding",
            full_text=full_text,
            units=units,
        )

        self.assertEqual(len(contexts), 3)
        self.assertEqual(
            [member.unit_id for member in contexts[0].members],
            ["rsu_title", "rsu_item_1", "rsu_item_2"],
        )
        self.assertEqual(contexts[0].grouping_basis, "LEAD_IN_ITEMS")
        self.assertEqual(contexts[0].text, text)
        self.assertEqual(
            [context.grouping_basis for context in contexts[1:]],
            ["TABLE_ROW", "TABLE_ROW"],
        )
        self.assertEqual(
            [len(context.members) for context in contexts[1:]],
            [1, 1],
        )

    def test_keeps_continuations_between_items_but_not_after_the_last_item(
        self,
    ) -> None:
        lines = [
            "专业身体要求如下：",
            "（1）身高不低于175厘米；",
            "身体条件以当年体检表为准。",
            "（2）视力无色盲、色弱。",
            "其他说明段落。",
        ]
        text = "\n".join(lines)
        units = []
        start = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_{index + 1}",
                    line,
                    start=start,
                    clause_group_id=f"rsg_unique_{index + 1}",
                    unit_type="PARAGRAPH",
                )
            )
            start += len(line) + 1

        contexts = build_clause_contexts(
            revision_id="revision-continuation",
            full_text=text,
            units=units,
        )

        self.assertEqual(len(contexts), 2)
        self.assertEqual(
            [member.unit_id for member in contexts[0].members],
            ["rsu_1", "rsu_2", "rsu_3", "rsu_4"],
        )
        self.assertEqual(
            [member.unit_id for member in contexts[1].members],
            ["rsu_5"],
        )

    def test_keeps_duplicate_numbering_in_different_sections_separate(
        self,
    ) -> None:
        full_text = "一、总则\n1.总则要求。\n二、录取\n1.录取要求。"
        units = (
            _unit(
                "rsu_first",
                "1.总则要求。",
                start=full_text.index("1.总则要求。"),
                clause_group_id="rsg_same",
                section="一、总则 > 1.",
                unit_type="ARTICLE",
            ),
            _unit(
                "rsu_second",
                "1.录取要求。",
                start=full_text.index("1.录取要求。"),
                clause_group_id="rsg_same",
                section="二、录取 > 1.",
                unit_type="ARTICLE",
            ),
        )

        contexts = build_clause_contexts(
            revision_id="revision-sections",
            full_text=full_text,
            units=units,
        )

        self.assertEqual(len(contexts), 2)
        self.assertEqual(
            [context.source_section for context in contexts],
            ["一、总则 > 1.", "二、录取 > 1."],
        )
        self.assertNotEqual(
            contexts[0].context_id,
            contexts[1].context_id,
        )

    def test_groups_unnumbered_paragraphs_in_leaf_section(self) -> None:
        lines = (
            "通讯地址：河北省保定市莲池区七一东路3027号",
            "邮政编码：071000",
            "咨询电话：0312-5972065（招生办）",
        )
        text = "\n".join(lines)
        units = []
        start = 0
        for index, line in enumerate(lines):
            units.append(
                _unit(
                    f"rsu_contact_{index + 1}",
                    line,
                    start=start,
                    clause_group_id=f"rsg_contact_{index + 1}",
                    section="十三、联系方式",
                )
            )
            start += len(line) + 1

        contexts = build_clause_contexts(
            revision_id="revision-contact",
            full_text=text,
            units=tuple(units),
        )

        self.assertEqual(len(contexts), 1)
        context = contexts[0]
        self.assertEqual(
            context.grouping_version,
            "complete-clause-context-v2",
        )
        self.assertEqual(context.grouping_basis, "SECTION_GROUP")
        self.assertEqual(context.source_section, "十三、联系方式")
        self.assertEqual(context.text, text)
        self.assertEqual(
            [member.unit_id for member in context.members],
            [unit.unit_id for unit in units],
        )

    def test_does_not_group_parent_section_paragraphs_with_children(
        self,
    ) -> None:
        lines = (
            "十、考生体检要求",
            "录取考生体检要求要符合有关补充规定。",
            "补充说明。",
            "1.严重心脏病。",
        )
        text = "\n".join(lines)
        units = (
            _unit(
                "rsu_parent_1",
                lines[1],
                start=len(lines[0]) + 1,
                clause_group_id="rsg_parent_1",
                section="十、考生体检要求",
            ),
            _unit(
                "rsu_parent_2",
                lines[2],
                start=len(lines[0]) + len(lines[1]) + 2,
                clause_group_id="rsg_parent_2",
                section="十、考生体检要求",
            ),
            _unit(
                "rsu_child",
                lines[3],
                start=len(lines[0]) + len(lines[1]) + len(lines[2]) + 3,
                clause_group_id="rsg_child",
                section="十、考生体检要求 > 1.",
                unit_type="ARTICLE",
            ),
        )

        contexts = build_clause_contexts(
            revision_id="revision-parent-with-children",
            full_text=text,
            units=units,
        )

        self.assertEqual(len(contexts), 3)
        self.assertFalse(
            any(
                context.grouping_basis == "SECTION_GROUP"
                for context in contexts
            )
        )


if __name__ == "__main__":
    unittest.main()
