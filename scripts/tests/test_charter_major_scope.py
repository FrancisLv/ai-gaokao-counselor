from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from charter_major_scope import compile_major_scope
from province_adapter import load_province_adapter


def plan_row(
    *,
    category: str = "物理类",
    group: str = "（01）",
    code: str = "11",
    name: str,
    note: str = "",
    program_type: str = "NORMAL",
) -> dict:
    return {
        "province": "湖南",
        "year": 2025,
        "category": category,
        "batch": "本科批",
        "major_group": group,
        "major_code": code,
        "major_name": name,
        "major_note": note,
        "plan_program_type": program_type,
    }


class CharterMajorScopeTests(unittest.TestCase):
    def test_special_plan_scope_compiles_without_plan_matching(
        self,
    ) -> None:
        result = compile_major_scope(
            scope_basis="SPECIAL_PLAN",
            major_names=(),
            special_plan_names=("外培计划",),
            applicable_provinces=("北京",),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "在京招生的“外培计划”专业",
                },
                {
                    "role": "APPLICABILITY",
                    "quote": "在京招生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=(plan_row(code="16", name="农学"),),
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(result["offers"], [])
        self.assertEqual(
            result["special_plan_names"],
            ["外培计划"],
        )
        self.assertEqual(result["applicable_provinces"], ["北京"])
        self.assertEqual(
            result["diagnostics"][0]["code"],
            "SPECIAL_PLAN_DEFERRED_TO_PROJECTION",
        )

    def test_special_plan_rows_do_not_enter_rule_scope(self) -> None:
        rows = (
            plan_row(group="（105）", code="11", name="英语"),
            plan_row(
                group="（315）",
                code="11",
                name="英语",
                note="（国家专项）",
                program_type="NATIONAL_SPECIAL",
            ),
        )

        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("英语",),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "英语专业限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(
            [
                (offer["major_group"], offer["major_code"])
                for offer in result["offers"]
            ],
            [("（105）", "11")],
        )

    def test_approved_alias_and_explicit_contained_major_are_matched(
        self,
    ) -> None:
        adapter = replace(
            load_province_adapter("湖南", 2025),
            major_name_aliases={"商英": "商务英语"},
        )
        rows = (
            plan_row(group="（01）", code="12", name="商务英语"),
            plan_row(
                group="（02）",
                code="37",
                name="环境科学与工程类",
                note="（包含专业:生态学、环境工程）",
            ),
        )

        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("商英", "生态学"),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "商英、生态学专业限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=adapter,
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(
            [
                (match["source_major_name"], match["match_kind"])
                for match in result["matches"]
            ],
            [("商英", "ALIAS"), ("生态学", "CONTAINED")],
        )
        self.assertEqual(
            [offer["major_name"] for offer in result["offers"]],
            ["商务英语", "环境科学与工程类"],
        )

    def test_business_english_never_matches_english(self) -> None:
        rows = (
            plan_row(code="11", name="英语"),
            plan_row(
                group="（02）",
                code="12",
                name="商务英语",
            ),
        )

        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("商务英语",),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "商务英语专业限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(
            [
                (
                    offer["major_group"],
                    offer["major_code"],
                    offer["major_name"],
                )
                for offer in result["offers"]
            ],
            [("（02）", "12", "商务英语")],
        )

    def test_compiled_scope_preserves_complete_plan_identity(self) -> None:
        rows = (
            plan_row(group="（02）", code="16", name="农学"),
            plan_row(
                category="历史类",
                group="（03）",
                code="16",
                name="法学",
            ),
        )

        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("农学", "法学"),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "农学、法学专业限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(
            [
                (
                    offer["province"],
                    offer["application_year"],
                    offer["category"],
                    offer["batch"],
                    offer["major_group"],
                    offer["major_code"],
                    offer["major_name"],
                )
                for offer in result["offers"]
            ],
            [
                (
                    "湖南",
                    2025,
                    "历史类",
                    "本科批",
                    "（03）",
                    "16",
                    "法学",
                ),
                (
                    "湖南",
                    2025,
                    "物理类",
                    "本科批",
                    "（02）",
                    "16",
                    "农学",
                ),
            ],
        )

    def test_group_collision_without_disambiguation_fails_closed(self) -> None:
        rows = (
            plan_row(
                category="物理类",
                group="（01）",
                code="16",
                name="农学",
            ),
            plan_row(
                category="历史类",
                group="（01）",
                code="16",
                name="法学",
            ),
        )

        result = compile_major_scope(
            scope_basis="MAJOR_GROUP",
            major_names=(),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "第01专业组",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "batch": "本科批",
                    "major_group": "（01）",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "AMBIGUOUS")
        self.assertEqual(result["offers"], [])
        self.assertEqual(result["ambiguous_major_names"], [])
        self.assertEqual(
            result["diagnostics"][0]["code"],
            "AMBIGUOUS_GROUP_CONTEXT",
        )

    def test_major_group_uses_category_batch_and_group_context(self) -> None:
        rows = (
            plan_row(
                category="物理类",
                group="（01）",
                code="16",
                name="农学",
            ),
            plan_row(
                category="物理类",
                group="（01）",
                code="18",
                name="园艺",
            ),
            plan_row(
                category="历史类",
                group="（01）",
                code="16",
                name="法学",
            ),
        )

        result = compile_major_scope(
            scope_basis="MAJOR_GROUP",
            major_names=(),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "第01专业组限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                    "major_group": "（01）",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(
            [
                (
                    offer["category"],
                    offer["major_group"],
                    offer["major_code"],
                )
                for offer in result["offers"]
            ],
            [("物理类", "（01）", "16"), ("物理类", "（01）", "18")],
        )

    def test_explicit_all_majors_evidence_enables_full_scope(self) -> None:
        rows = (
            plan_row(group="（01）", code="11", name="英语"),
            plan_row(group="（02）", code="12", name="商务英语"),
        )

        result = compile_major_scope(
            scope_basis="ALL_MAJORS_EXPLICIT",
            major_names=(),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "本章程规则适用于学校当年招生的所有专业",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "ALL_MAJORS")
        self.assertEqual(
            [
                (offer["major_group"], offer["major_code"])
                for offer in result["offers"]
            ],
            [("（01）", "11"), ("（02）", "12")],
        )

    def test_explicit_all_majors_scope_subtracts_exception_evidence(
        self,
    ) -> None:
        rows = (
            plan_row(group="（01）", code="16", name="农学"),
            plan_row(
                group="（02）",
                code="20",
                name="计算机科学与技术",
            ),
            plan_row(
                group="（03）",
                code="21",
                name="计算机科学与技术（中外合作办学）",
                note="（中外合作办学）",
            ),
        )

        result = compile_major_scope(
            scope_basis="ALL_MAJORS_EXPLICIT",
            major_names=(),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "学校当年招生的所有专业均适用本要求",
                },
                {
                    "role": "EXCEPTION",
                    "quote": "中外合作办学专业除外",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "ALL_MAJORS")
        self.assertEqual(
            [offer["major_code"] for offer in result["offers"]],
            ["16", "20"],
        )
        self.assertEqual(
            result["diagnostics"][0]["code"],
            "ALL_MAJORS_EXCEPTIONS_APPLIED",
        )

    def test_explicit_all_majors_complement_uses_exact_exclusions(
        self,
    ) -> None:
        rows = (
            plan_row(code="11", name="英语"),
            plan_row(code="12", name="健康服务与管理"),
            plan_row(
                code="13",
                name="健康服务与管理（中外合作办学）",
                note="（中外合作办学）",
            ),
            plan_row(
                code="14",
                name="计算机科学与技术（中外合作办学）",
                note="（中外合作办学）",
            ),
        )
        result = compile_major_scope(
            scope_basis="ALL_MAJORS_EXPLICIT",
            major_names=(),
            excluded_major_names=(
                "健康服务与管理（中外合作办学）",
            ),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": (
                        "除健康服务与管理（中外合作办学）等专业外，"
                        "其余专业均不接收色盲色弱考生就读。"
                    ),
                },
                {
                    "role": "EXCEPTION",
                    "quote": (
                        "除健康服务与管理（中外合作办学）等专业外，"
                        "其余专业均不接收色盲色弱考生就读。"
                    ),
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=rows,
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "ALL_MAJORS")
        self.assertEqual(
            [offer["major_code"] for offer in result["offers"]],
            ["11", "12", "14"],
        )
        self.assertEqual(
            result["diagnostics"][0]["code"],
            "ALL_MAJORS_EXCEPTIONS_APPLIED",
        )
        self.assertEqual(
            result["diagnostics"][0]["exception_reasons"],
            ["健康服务与管理（中外合作办学）"],
        )

    def test_partial_scope_keeps_only_majors_present_in_current_plan(self) -> None:
        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("农学", "园林"),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "农学、园林专业限招英语语种考生",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=(plan_row(code="16", name="农学"),),
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(
            [offer["major_name"] for offer in result["offers"]],
            ["农学"],
        )
        self.assertEqual(result["missing_major_names"], ["园林"])

    def test_named_scope_subtracts_evidence_backed_exclusion(self) -> None:
        result = compile_major_scope(
            scope_basis="NAMED_MAJORS",
            major_names=("应用化学", "化学工程与工艺"),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "应用化学、化学工程与工艺专业。",
                },
                {
                    "role": "EXCEPTION",
                    "quote": "化学工程与工艺专业除外。",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=(
                plan_row(group="（01）", code="21", name="应用化学"),
                plan_row(
                    group="（01）",
                    code="22",
                    name="化学工程与工艺",
                ),
            ),
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "COMPILED")
        self.assertEqual(
            [offer["major_name"] for offer in result["offers"]],
            ["应用化学"],
        )
        self.assertEqual(
            [offer["major_name"] for offer in result["diagnostics"][-1][
                "excluded_offers"
            ]],
            ["化学工程与工艺"],
        )

    def test_unknown_scope_never_compiles_even_when_names_are_present(self) -> None:
        result = compile_major_scope(
            scope_basis="UNKNOWN",
            major_names=("农学",),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "相关专业",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=(plan_row(code="16", name="农学"),),
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertEqual(result["offers"], [])

    def test_scope_compilation_is_deterministic_across_plan_order(self) -> None:
        rows = [
            plan_row(group="（02）", code="12", name="商务英语"),
            plan_row(group="（01）", code="11", name="英语"),
        ]
        arguments = {
            "scope_basis": "NAMED_MAJORS",
            "major_names": ("英语", "商务英语"),
            "evidence": (
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "英语、商务英语专业限招英语语种考生",
                },
            ),
            "allowed_contexts": (
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            "province_adapter": load_province_adapter("湖南", 2025),
        }

        first = compile_major_scope(plan_rows=rows, **arguments)
        second = compile_major_scope(plan_rows=list(reversed(rows)), **arguments)

        self.assertEqual(first, second)

    def test_negated_all_majors_evidence_is_not_explicit_confirmation(
        self,
    ) -> None:
        result = compile_major_scope(
            scope_basis="ALL_MAJORS_EXPLICIT",
            major_names=(),
            evidence=(
                {
                    "role": "MAJOR_SCOPE",
                    "quote": "本规则不适用于全部专业",
                },
            ),
            allowed_contexts=(
                {
                    "province": "湖南",
                    "application_year": 2025,
                    "category": "物理类",
                    "batch": "本科批",
                },
            ),
            plan_rows=(plan_row(code="16", name="农学"),),
            province_adapter=load_province_adapter("湖南", 2025),
        )

        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertEqual(result["offers"], [])


if __name__ == "__main__":
    unittest.main()
