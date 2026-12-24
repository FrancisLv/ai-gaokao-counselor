import importlib.util
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace


SCRIPT = Path(__file__).resolve().parents[1] / "process_charter_extractions.py"
SPEC = importlib.util.spec_from_file_location(
    "process_charter_extractions",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CharterExtractionWorkerTests(unittest.TestCase):
    def test_reextraction_target_selection_keeps_locked_members_read_only(
        self,
    ) -> None:
        frozen_contexts = (
            SimpleNamespace(
                members=(
                    SimpleNamespace(
                        unit_id="rsu_open",
                        state="OPEN",
                    ),
                    SimpleNamespace(
                        unit_id="rsu_locked",
                        state="LOCKED",
                    ),
                )
            ),
        )

        mutable, locked = MODULE.select_reextraction_targets(
            requested_unit_ids=("rsu_open", "rsu_locked"),
            frozen_contexts=frozen_contexts,
        )

        self.assertEqual(mutable, ("rsu_open",))
        self.assertEqual(locked, ("rsu_locked",))

    def test_reextraction_target_selection_rejects_all_locked_group(
        self,
    ) -> None:
        frozen_contexts = (
            SimpleNamespace(
                members=(
                    SimpleNamespace(
                        unit_id="rsu_locked",
                        state="LOCKED",
                    ),
                )
            ),
        )

        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_TARGET_LOCKED:rsu_locked",
        ):
            MODULE.select_reextraction_targets(
                requested_unit_ids=("rsu_locked",),
                frozen_contexts=frozen_contexts,
            )

    def test_reextraction_target_selection_rejects_missing_context(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_CONTEXT_SNAPSHOT_MISSING:rsu_missing",
        ):
            MODULE.select_reextraction_targets(
                requested_unit_ids=("rsu_missing",),
                frozen_contexts=(),
            )

    def test_reextraction_loads_frozen_clause_context_for_target_only(
        self,
    ) -> None:
        title = "第十三条 英语专业要求"
        item_one = "（1）英语专业只招收英语语种考生。"
        item_two = "（2）其他专业不限外语语种。"
        text = f"{title}\n{item_one}\n{item_two}"
        units = (
            MODULE.RuleSourceUnit(
                unit_id="rsu_title",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=0,
                end=len(title),
                text=title,
                text_sha256=MODULE.sha256_text(title),
                unit_type="ARTICLE",
                unit_role="BODY",
            ),
            MODULE.RuleSourceUnit(
                unit_id="rsu_item_one",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=len(title) + 1,
                end=len(title) + 1 + len(item_one),
                text=item_one,
                text_sha256=MODULE.sha256_text(item_one),
                unit_type="ITEM",
                unit_role="BODY",
            ),
            MODULE.RuleSourceUnit(
                unit_id="rsu_item_two",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=len(title) + 1 + len(item_one) + 1,
                end=len(text),
                text=item_two,
                text_sha256=MODULE.sha256_text(item_two),
                unit_type="ITEM",
                unit_role="BODY",
            ),
        )
        context_row = {
            "context_id": "rcc_frozen_context",
            "grouping_version": "complete-clause-context-v2",
            "grouping_basis": "CLAUSE_GROUP",
            "section_path": "九、录取原则",
            "start": 0,
            "end": len(text),
            "text_sha256": MODULE.sha256_text(text),
            "lead_unit_id": "rsu_title",
            "members": [
                {
                    "unit_id": unit.unit_id,
                    "start": unit.start,
                    "end": unit.end,
                    "relative_start": unit.start,
                    "relative_end": unit.end,
                    "unit_type": unit.unit_type,
                    "unit_role": unit.unit_role,
                    "state": "OPEN",
                    "text_sha256": unit.text_sha256,
                }
                for unit in units
            ],
        }
        checkpoints = (
            SimpleNamespace(
                initial_batch_index=0,
                source_revision_id="revision-1",
                clause_contexts=(context_row,),
                clause_context_fallbacks=(),
            ),
            SimpleNamespace(
                initial_batch_index=1,
                source_revision_id="revision-other",
                clause_contexts=(
                    {
                        **context_row,
                        "context_id": "rcc_other_revision",
                    },
                ),
                clause_context_fallbacks=(),
            ),
        )

        contexts = MODULE.reextraction_clause_context_inputs(
            checkpoints,
            revision_id="revision-1",
            full_text=text,
            units=units,
            requested_unit_ids=("rsu_item_one",),
        )

        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0].context_id, "rcc_frozen_context")
        self.assertEqual(
            [member.unit_id for member in contexts[0].members],
            ["rsu_title", "rsu_item_one", "rsu_item_two"],
        )
        self.assertEqual(contexts[0].text, text)

    def test_reextraction_loads_read_only_context_sibling_candidates(
        self,
    ) -> None:
        title = "（二）外语语种要求"
        base = "1.英语专业限招英语语种考生。"
        dependent = "2.商务英语专业执行上述第 1 条要求。"
        text = f"{title}\n{base}\n{dependent}"
        units = tuple(
            MODULE.RuleSourceUnit(
                unit_id=unit_id,
                clause_group_id=f"rsg_{unit_id}",
                source_section="十、录取要求",
                start=offset,
                end=offset + len(value),
                text=value,
                text_sha256=MODULE.sha256_text(value),
                unit_type="ARTICLE",
                unit_role="BODY",
            )
            for unit_id, value, offset in (
                ("rsu_title", title, 0),
                ("rsu_base", base, len(title) + 1),
                (
                    "rsu_dependent",
                    dependent,
                    len(title) + 1 + len(base) + 1,
                ),
            )
        )
        contexts = (
            SimpleNamespace(
                grouping_version="complete-clause-context-v3",
                members=tuple(
                    SimpleNamespace(unit_id=unit.unit_id)
                    for unit in units
                )
            ),
        )
        normalized_rule = {
            "rule_key": "base-english",
            "major_names": ["英语"],
            "major_scope_items": [],
        }
        rows = [
            {
                "mapped_unit_id": "rsu_dependent",
                "candidate_id": "candidate-target",
                "source_text": dependent,
                "source_sha256": MODULE.sha256_text(dependent),
                "normalized_rule": {"rule_key": "target"},
            },
            {
                "mapped_unit_id": "rsu_base",
                "candidate_id": "candidate-base",
                "doc_id": "charter:revision",
                "chunk_id": None,
                "source_section": "十、录取要求 > 1.",
                "source_text": base,
                "source_sha256": MODULE.sha256_text(base),
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": normalized_rule,
                "compile_status": "VALID",
                "compile_reason": "",
                "requires_manual_review": False,
            },
            {
                "mapped_unit_id": "rsu_base",
                "candidate_id": "candidate-base",
                "source_text": base,
                "source_sha256": MODULE.sha256_text(base),
                "normalized_rule": normalized_rule,
            },
            {
                "mapped_unit_id": "rsu_title",
                "candidate_id": "candidate-evidence-mapping",
                "source_text": base,
                "source_sha256": MODULE.sha256_text(base),
                "normalized_rule": {"rule_key": "evidence-mapping"},
            },
        ]

        class FakeConnection:
            def __init__(self) -> None:
                self.params = None

            def execute(self, _query, params):
                self.params = params
                return SimpleNamespace(
                    fetchall=lambda: rows
                )

        conn = FakeConnection()
        candidates = MODULE.load_reextraction_context_candidates(
            conn,
            job={"batch_id": "batch-reextract"},
            unit_set=MODULE.RuleSourceUnitSet(
                revision_id="revision",
                unitization_version="source-units-v5",
                units=units,
            ),
            frozen_contexts=contexts,
            excluded_unit_ids=("rsu_dependent",),
        )

        self.assertEqual(
            conn.params[1],
            ["rsu_base", "rsu_title"],
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["source_unit_id"],
            "rsu_base",
        )
        self.assertEqual(
            candidates[0]["normalized_rule"]["rule_key"],
            "base-english",
        )
        candidates[0]["normalized_rule"]["major_names"].append(
            "翻译"
        )
        self.assertEqual(normalized_rule["major_names"], ["英语"])

    def test_reextraction_selects_frozen_fallback_segment_by_owner(
        self,
    ) -> None:
        title = "第十三条 航空服务艺术与管理专业报考条件"
        item = "（1）视力无色盲、色弱；"
        other = "（2）身高符合要求。"
        text = f"{title}\n{item}\n{other}"
        units = (
            MODULE.RuleSourceUnit(
                unit_id="rsu_title",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=0,
                end=len(title),
                text=title,
                text_sha256=MODULE.sha256_text(title),
                unit_type="ARTICLE",
                unit_role="BODY",
            ),
            MODULE.RuleSourceUnit(
                unit_id="rsu_item_one",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=len(title) + 1,
                end=len(title) + 1 + len(item),
                text=item,
                text_sha256=MODULE.sha256_text(item),
                unit_type="ITEM",
                unit_role="BODY",
            ),
            MODULE.RuleSourceUnit(
                unit_id="rsu_item_two",
                clause_group_id="rsg_clause_13",
                source_section="九、录取原则",
                start=len(title) + 1 + len(item) + 1,
                end=len(text),
                text=other,
                text_sha256=MODULE.sha256_text(other),
                unit_type="ITEM",
                unit_role="BODY",
            ),
        )
        segment_text = f"{title}\n{item}"
        segment_row = {
            "context_id": "rcc_fallback_context",
            "grouping_version": "complete-clause-context-v2",
            "grouping_basis": "LEAD_IN_ITEMS",
            "section_path": "九、录取原则",
            "start": 0,
            "end": len(text),
            "text_sha256": MODULE.sha256_text(segment_text),
            "lead_unit_id": "rsu_title",
            "split_index": 0,
            "split_count": 2,
            "fallback_reason": "CONTEXT_SIZE_FALLBACK",
            "original_context_length": len(text),
            "original_context_text_sha256": MODULE.sha256_text(text),
            "parent_member_ids": ["rsu_title"],
            "owned_member_ids": ["rsu_item_one"],
            "members": [
                {
                    "unit_id": "rsu_title",
                    "start": 0,
                    "end": len(title),
                    "relative_start": 0,
                    "relative_end": len(title),
                    "unit_type": "ARTICLE",
                    "unit_role": "BODY",
                    "state": "OPEN",
                    "text_sha256": MODULE.sha256_text(title),
                },
                {
                    "unit_id": "rsu_item_one",
                    "start": len(title) + 1,
                    "end": len(title) + 1 + len(item),
                    "relative_start": len(title) + 1,
                    "relative_end": len(segment_text),
                    "unit_type": "ITEM",
                    "unit_role": "BODY",
                    "state": "OPEN",
                    "text_sha256": MODULE.sha256_text(item),
                },
            ],
        }
        parent_row = {
            "context_id": "rcc_fallback_context",
            "grouping_version": "complete-clause-context-v2",
            "grouping_basis": "LEAD_IN_ITEMS",
            "section_path": "九、录取原则",
            "start": 0,
            "end": len(text),
            "text_sha256": MODULE.sha256_text(title),
            "lead_unit_id": "rsu_title",
            "split_index": None,
            "split_count": 2,
            "fallback_reason": "CONTEXT_SIZE_FALLBACK",
            "original_context_length": len(text),
            "original_context_text_sha256": MODULE.sha256_text(text),
            "parent_member_ids": ["rsu_title"],
            "owned_member_ids": ["rsu_title"],
            "members": [
                {
                    "unit_id": "rsu_title",
                    "start": 0,
                    "end": len(title),
                    "relative_start": 0,
                    "relative_end": len(title),
                    "unit_type": "ARTICLE",
                    "unit_role": "BODY",
                    "state": "OPEN",
                    "text_sha256": MODULE.sha256_text(title),
                }
            ],
        }
        checkpoint = SimpleNamespace(
            initial_batch_index=0,
            source_revision_id="revision-1",
            clause_contexts=(segment_row, parent_row),
            clause_context_fallbacks=(),
        )

        contexts = MODULE.reextraction_clause_context_inputs(
            (checkpoint,),
            revision_id="revision-1",
            full_text=text,
            units=units,
            requested_unit_ids=("rsu_item_one",),
        )

        self.assertEqual(len(contexts), 1)
        self.assertEqual(contexts[0].split_index, 0)
        self.assertEqual(
            contexts[0].owned_member_ids,
            ("rsu_item_one",),
        )
        self.assertEqual(
            contexts[0].parent_member_ids,
            ("rsu_title",),
        )
        self.assertEqual(contexts[0].text, segment_text)

    def test_worker_defaults_main_model_to_v41_flash(self) -> None:
        with patch(
            "sys.argv",
            [
                "process_charter_extractions.py",
                "--dsn",
                "postgresql://unused",
                "--config-release-id",
                "rel-test",
                "--created-by",
                "test",
            ],
        ):
            args = MODULE.parse_args()

        self.assertEqual(args.model_id, "deepseek-flash")

    def test_template_major_class_names_keeps_category_plan_rows(self) -> None:
        result = MODULE.template_major_class_names(
            {
                "source_major_names": [
                    "材料类",
                    "计算机类",
                    "会计学",
                ],
                "major_names": [
                    "材料类",
                    "计算机类",
                    "会计学",
                ],
            },
            [
                {
                    "major_name": "材料类",
                    "major_note": "（包含专业:材料科学与工程、材料物理）",
                },
                {"major_name": "设计艺术类", "major_note": ""},
                {"major_name": "会计学"},
            ],
        )

        self.assertEqual(result, ["材料类", "计算机类"])
        self.assertTrue(
            MODULE.major_class_needs_resolution(
                class_name="设计艺术类",
                plan_rows=[
                    {
                        "major_name": "设计艺术类",
                        "major_note": "（可参加某学院选拔）",
                    }
                ],
            )
        )

    def test_explicit_language_and_score_rules_bind_plan_major_codes(self) -> None:
        source = (
            "第十五条 会计学、金融学、电子信息工程、林学四个中外合作办学专业，"
            "只录取填报该类志愿的考生，要求外语成绩不低于100分。"
            "第十六条 英语、翻译专业限招英语语种考生；日语专业限招英语、日语语种考生；"
            "俄语限招英语、俄语语种考生；其它专业不限外语语种。"
        )
        plan_rows = [
            {"category": "历史类", "major_group": "（105）", "major_code": "8",
             "major_name": "翻译", "major_note": "（外语要求:英语）"},
            {"category": "历史类", "major_group": "（105）", "major_code": "9",
             "major_name": "俄语", "major_note": "（外语要求:英语,俄语）"},
            {"category": "历史类", "major_group": "（105）", "major_code": "10",
             "major_name": "日语", "major_note": "（外语要求:英语,日语）"},
            {"category": "历史类", "major_group": "（105）", "major_code": "11",
             "major_name": "英语", "major_note": "（外语要求:英语）"},
            {"category": "历史类", "major_group": "（204）", "major_code": "86",
             "major_name": "金融学", "major_note": "中外合作办学"},
            {"category": "历史类", "major_group": "（204）", "major_code": "87",
             "major_name": "会计学", "major_note": "中外合作办学"},
            {"category": "物理类", "major_group": "（109）", "major_code": "23",
             "major_name": "翻译", "major_note": "（外语要求:英语）"},
            {"category": "物理类", "major_group": "（109）", "major_code": "24",
             "major_name": "俄语", "major_note": "（外语要求:英语,俄语）"},
            {"category": "物理类", "major_group": "（109）", "major_code": "25",
             "major_name": "日语", "major_note": "（外语要求:英语,日语）"},
            {"category": "物理类", "major_group": "（109）", "major_code": "26",
             "major_name": "英语", "major_note": "（外语要求:英语）"},
            {"category": "物理类", "major_group": "（208）", "major_code": "88",
             "major_name": "金融学", "major_note": "中外合作办学"},
            {"category": "物理类", "major_group": "（208）", "major_code": "89",
             "major_name": "会计学", "major_note": "中外合作办学"},
            {"category": "物理类", "major_group": "（210）", "major_code": "90",
             "major_name": "林学", "major_note": "中外合作办学"},
            {"category": "物理类", "major_group": "（210）", "major_code": "91",
             "major_name": "电子信息工程", "major_note": "中外合作办学"},
        ]
        candidates = [
            {
                "source_text": source,
                "compile_status": "PENDING",
                "normalized_rule": {
                    "rule_key": "sino_foreign_coop_foreign_lang_min_100",
                    "required_profile_fields": ["single_subject_scores.外语"],
                    "expression": {
                        "op": "LTE",
                        "field": "single_subject_scores.外语",
                        "value": 99,
                    },
                    "scope": {
                        "province": "湖南",
                        "application_year": 2025,
                        "major_codes": ["999"],
                    },
                },
            },
            {
                "source_text": source,
                "compile_status": "PENDING",
                "normalized_rule": {
                    "rule_key": "english_translation_foreign_lang_restriction",
                    "required_profile_fields": ["foreign_language"],
                    "expression": {
                        "op": "NEQ", "field": "foreign_language", "value": "英语",
                    },
                    "scope": {"province": "湖南", "application_year": 2025},
                },
            },
            {
                "source_text": source,
                "compile_status": "PENDING",
                "normalized_rule": {
                    "rule_key": "japanese_foreign_lang_restriction",
                    "required_profile_fields": ["foreign_language"],
                    "expression": {
                        "op": "NOT",
                        "child": {
                            "op": "IN",
                            "field": "foreign_language",
                            "values": ["英语", "日语"],
                        },
                    },
                    "scope": {
                        "province": "湖南",
                        "application_year": 2025,
                        "major_codes": ["9", "24"],
                    },
                },
            },
            {
                "source_text": source,
                "compile_status": "PENDING",
                "normalized_rule": {
                    "rule_key": "russian_foreign_lang_restriction",
                    "required_profile_fields": ["foreign_language"],
                    "expression": {
                        "op": "NOT",
                        "child": {
                            "op": "IN",
                            "field": "foreign_language",
                            "values": ["英语", "俄语"],
                        },
                    },
                    "scope": {
                        "province": "湖南",
                        "application_year": 2025,
                        "major_codes": ["10", "25"],
                    },
                },
            },
        ]

        rows = MODULE.apply_explicit_major_scope(
            candidates,
            source_text=source,
            plan_rows=plan_rows,
        )

        self.assertEqual(
            set(rows[0]["normalized_rule"]["scope"]["major_codes"]),
            {"86", "87", "88", "89", "90", "91"},
        )
        self.assertEqual(
            set(rows[1]["normalized_rule"]["scope"]["major_codes"]),
            {"8", "11", "23", "26"},
        )
        self.assertEqual(
            set(rows[2]["normalized_rule"]["scope"]["major_codes"]),
            {"10", "25"},
        )
        self.assertEqual(
            set(rows[3]["normalized_rule"]["scope"]["major_codes"]),
            {"9", "24"},
        )
        self.assertIn(
            "外语成绩不低于100分",
            rows[0]["normalized_rule"]["evidence_text"],
        )
        self.assertIn(
            "英语、翻译专业限招英语",
            rows[1]["normalized_rule"]["evidence_text"],
        )
        self.assertIn(
            "日语专业限招英语、日语",
            rows[2]["normalized_rule"]["evidence_text"],
        )
        self.assertIn(
            "俄语限招英语、俄语",
            rows[3]["normalized_rule"]["evidence_text"],
        )

    def test_projection_adapter_reuses_resolved_major_aliases(self) -> None:
        class AliasConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, *_):
                return self

            def fetchall(self):
                return [
                    {
                        "source_major_name": "农学",
                        "target_major_name": "农学(师范)",
                    }
                ]

        base_adapter = MODULE.load_province_adapter("湖南", 2025)
        with (
            patch.object(
                MODULE,
                "load_province_adapter",
                return_value=base_adapter,
            ),
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=AliasConnection(),
            ),
        ):
            loader = MODULE.projection_adapter_loader("postgresql://test")
            adapter = loader("湖南", 2025)

        self.assertEqual(adapter.normalize_major_name("农学"), "农学(师范)")

    def test_projection_persistence_placeholder_counts_match(self) -> None:
        class RecordingConnection:
            def __init__(self):
                self.calls = []

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, query, params):
                self.calls.append((query, params))
                return self

            def fetchone(self):
                return ("binding-id",)

            def commit(self):
                return None

        template_conn = RecordingConnection()
        binding_conn = RecordingConnection()
        template = {
            "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
            "condition": "color_weak",
            "university_id": 2578,
            "application_year": 2025,
            "source_revision_id": "00000000-0000-0000-0000-000000000001",
            "source_chunk_id": "chunk-1",
            "source_sha256": "a" * 64,
            "rule_key": "color-weak",
            "rule_type": "PHYSICAL_RESTRICTION",
            "expression": {"op": "EQ", "field": "physical_exam.color_vision"},
            "required_profile_fields": ["physical_exam.color_vision"],
            "reason_code": "COLOR_WEAK_RESTRICTED_MAJOR",
            "major_names": ["农学"],
        }
        binding = {
            "template_id": template["template_id"],
            "condition": "color_weak",
            "rule_set_id": "00000000-0000-0000-0000-000000000010",
            "data_revision_id": "adr_000000000000000000000001",
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
            "status": "COMPLETE",
            "matched_offers": [],
            "missing_major_names": [],
            "ambiguous_major_names": [],
            "missing_reason": "",
            "ambiguous_reason": "",
            "adapter_version": "hunan-2025-v1",
            "adapter_sha256": "b" * 64,
            "plan_snapshot_sha256": "c" * 64,
            "dependency_sha256": "d" * 64,
            "projection_sha256": "e" * 64,
            "quality_status": "HIGH_RISK",
            "sample_status": "NOT_REQUIRED",
            "exception_clusters": [],
        }
        with patch.object(
            MODULE.psycopg,
            "connect",
            side_effect=[template_conn, binding_conn],
        ):
            MODULE.persist_rule_template(
                "postgresql://test",
                template,
                created_by="worker",
            )
            MODULE.persist_rule_template_binding(
                "postgresql://test",
                binding,
            )

        for query, params in [
            *template_conn.calls,
            *binding_conn.calls,
        ]:
            self.assertEqual(query.count("%s"), len(params))

    def test_attaches_template_binding_for_candidate_province(self) -> None:
        candidates = [
            {
                "normalized_rule": {
                    "expression": {"value": "COLOR_WEAK"},
                    "scope": {
                        "province": province,
                        "category": "物理类",
                    },
                }
            }
            for province in ("湖南", "安徽")
        ]
        templates = [
            {
                "condition": "color_weak",
                "template_id": "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
            }
        ]
        bindings = [
            {
                "condition": "color_weak",
                "province": "湖南",
                "category": "物理类",
                "binding_id": "binding-hunan",
                "status": "COMPLETE",
                "source_major_count": 1,
                "matched_major_codes": ["16"],
                "missing_major_names": [],
                "ambiguous_major_names": [],
                "missing_reason": "",
                "ambiguous_reason": "",
                "adapter_version": "hunan-2025-v1",
                "adapter_sha256": "a" * 64,
                "exception_clusters": [],
            },
            {
                "condition": "color_weak",
                "province": "安徽",
                "category": "物理类",
                "binding_id": "binding-anhui",
                "status": "COMPLETE",
                "source_major_count": 1,
                "matched_major_codes": ["16"],
                "missing_major_names": [],
                "ambiguous_major_names": [],
                "missing_reason": "",
                "ambiguous_reason": "",
                "adapter_version": "anhui-2025-v1",
                "adapter_sha256": "b" * 64,
                "exception_clusters": [],
            },
        ]

        MODULE.attach_rule_template_bindings(
            candidates,
            templates,
            bindings,
        )

        self.assertEqual(candidates[0]["rule_binding_id"], "binding-hunan")
        self.assertEqual(candidates[1]["rule_binding_id"], "binding-anhui")

    def test_missing_province_adapter_defers_binding(self) -> None:
        adapter, deferred_reason = MODULE._province_adapter_for_prepared(
            {
                "item": {
                    "provinces": ["安徽"],
                    "application_year": 2025,
                },
                "chunk_rows": [{}],
            }
        )

        self.assertIsNone(adapter)
        self.assertEqual(
            deferred_reason,
            "PROVINCE_BINDING_DEFERRED:安徽:2025",
        )

    def test_projected_candidate_backfill_binds_rule_set_to_both_keys(
        self,
    ) -> None:
        calls = []

        class RecordingConnection:
            def execute(self, query, params):
                calls.append((query, params))

        MODULE.backfill_projected_candidate_bindings(
            RecordingConnection(),
            "rule-set-id",
        )

        self.assertEqual(len(calls), 1)
        query, params = calls[0]
        self.assertEqual(query.count("%s"), len(params))
        self.assertEqual(params, ("rule-set-id", "rule-set-id"))
        self.assertIn("member.rule_set_id = %s::uuid", query)
        self.assertIn("binding.rule_set_id = %s::uuid", query)

    def test_invalid_province_adapter_still_fails_closed(self) -> None:
        with patch.object(
            MODULE,
            "load_province_adapter",
            side_effect=ValueError("PROVINCE_ADAPTER_IDENTITY_MISMATCH:安徽:2025"),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "PROVINCE_ADAPTER_IDENTITY_MISMATCH",
            ):
                MODULE._province_adapter_for_prepared(
                    {
                        "item": {
                            "provinces": ["安徽"],
                            "application_year": 2025,
                        },
                        "chunk_rows": [{}],
                    }
                )

    def test_loads_published_extraction_skill_from_mapping_row(self) -> None:
        class FakeConnection:
            def execute(self, _query):
                return self

            def fetchone(self):
                return {"content": "规则抽取 Skill v5"}

        skill = MODULE.load_published_extraction_skill(FakeConnection())

        self.assertEqual(skill, "规则抽取 Skill v5")

    def test_loads_active_major_alias_resolutions_for_binding(self) -> None:
        class FakeConnection:
            def execute(self, _query, _params):
                return self

            def fetchall(self):
                return [("生物科学(师范)", "生物科学")]

        aliases = MODULE.load_binding_alias_resolutions(
            FakeConnection(),
            province="湖南",
            application_year=2025,
        )

        self.assertEqual(aliases, {"生物科学(师范)": "生物科学"})

    def test_rule_audit_findings_are_preserved_for_review(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "status": "COMPLETE",
                        "findings": [
                            {
                                "kind": "MISSING_REQUIREMENT",
                                "source_quote": "色盲考生不得报考农学。",
                                "reason": "抽取结果遗漏该限制。",
                            }
                        ],
                        "review_note": "发现遗漏",
                    }
                )

        stub = FakeStub()
        result = MODULE.audit_extraction(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            chunk={
                "chunk_id": "chunk-1",
                "text": "色盲考生不得报考农学。",
                "context_text": "第四条 农学专业介绍。",
                "text_sha256": "a" * 64,
            },
            extraction_output={"clause_classification": "NOT_RELEVANT", "rules": []},
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="规则抽取 Skill v1",
        )

        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertEqual(len(result["findings"]), 1)
        self.assertEqual(result["review_note"], "发现遗漏")
        self.assertEqual(stub.request.timeout_ms, 0)
        self.assertEqual(
            stub.request.prompt_variables["context_text"],
            "第四条 农学专业介绍。",
        )
        self.assertEqual(
            stub.request.prompt_variables["extraction_skill"],
            "规则抽取 Skill v1",
        )

    def test_rule_audit_cannot_quote_previous_clause_as_current_evidence(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "status": "COMPLETE",
                        "findings": [
                            {
                                "kind": "MISSING_REQUIREMENT",
                                "source_quote": "上一篇条款才有英语限制。",
                                "reason": "审计误把上文当作当前证据。",
                            }
                        ],
                        "review_note": "",
                    }
                )

        result = MODULE.audit_extraction(
            FakeStub(),
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            chunk={
                "chunk_id": "chunk-1",
                "text": "当前条款只规定复查程序。",
                "context_text": "上一篇条款才有英语限制。",
                "text_sha256": "a" * 64,
            },
            extraction_output={
                "clause_classification": "NOT_RELEVANT",
                "rules": [],
            },
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="规则抽取 Skill v1",
        )

        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["findings"], [])
        self.assertIn("审计引用不在当前条款原文内", result["review_note"])

    def test_rule_extract_uses_server_configured_timeout(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "clause_classification": "NOT_RELEVANT",
                        "rules": [],
                    }
                )

        stub = FakeStub()
        result = MODULE.extract_clause(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            chunk={
                "chunk_id": "chunk-1",
                "text": "第一章 总则。",
                "context_text": "上文条款。",
                "text_sha256": "a" * 64,
            },
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="规则抽取 Skill v1",
        )

        self.assertEqual(result["clause_classification"], "NOT_RELEVANT")
        self.assertEqual(stub.request.timeout_ms, 0)
        self.assertEqual(
            stub.request.prompt_variables["context_text"],
            "上文条款。",
        )
        self.assertEqual(
            stub.request.prompt_variables["extraction_skill"],
            "规则抽取 Skill v1",
        )

    def test_worker_rejects_config_release_without_binding_suggestion_role(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CONFIG_RELEASE_MISSING_ROLES:rule_binding_suggest",
        ):
            MODULE.validate_worker_roles({"rule_extract"})

    def test_worker_rejects_config_release_with_stale_prompt_versions(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "CONFIG_RELEASE_MISSING_PROMPTS:m8_rule_extract@v9",
        ):
            MODULE.validate_worker_prompts(
                {
                    (
                        MODULE.RULE_AUDIT_PROMPT_KEY,
                        MODULE.RULE_AUDIT_PROMPT_VERSION,
                    )
                }
            )

    def test_worker_accepts_current_prompt_and_schema_versions(self) -> None:
        MODULE.validate_worker_prompts(set(MODULE.REQUIRED_WORKER_PROMPTS))
        MODULE.validate_worker_schemas(set(MODULE.REQUIRED_WORKER_SCHEMAS))

    def test_worker_accepts_v5_unit_prompts_during_rollout_upgrade(
        self,
    ) -> None:
        prompts = set(MODULE.REQUIRED_WORKER_PROMPTS)
        prompts.discard(
            (
                MODULE.SOURCE_UNIT_PROMPT_KEY,
                MODULE.SOURCE_UNIT_PROMPT_VERSION,
            )
        )
        prompts.discard(
            (
                MODULE.SOURCE_UNIT_REEXTRACT_PROMPT_KEY,
                MODULE.SOURCE_UNIT_REEXTRACT_PROMPT_VERSION,
            )
        )
        prompts.add((MODULE.SOURCE_UNIT_PROMPT_KEY, "v5"))
        prompts.add(
            (MODULE.SOURCE_UNIT_REEXTRACT_PROMPT_KEY, "v5")
        )

        MODULE.validate_worker_prompts(prompts)

    def test_reextraction_builds_draft_skill_without_overwriting_published(self) -> None:
        principle, draft, changed = MODULE.build_skill_draft(
            "# 已发布 Skill\n- 原规则",
            job={
                "feedback_kind": "WRONG_RULE",
                "reason_label": "这只是建议或提醒",
                "review_note": "慎重报考只是提醒，不应形成硬规则。",
                "clause_text": "建议色弱考生慎重报考。",
            },
            candidate_count=0,
            output={
                "clause_classification": "ADVISORY",
                "review_note": "无硬规则",
            },
            rows=[],
        )

        self.assertIn("建议、慎重、提醒", principle)
        self.assertTrue(changed)
        self.assertTrue(draft.startswith("# 已发布 Skill"))
        self.assertIn("审核经验原则", draft)

    def test_skill_draft_deduplicates_an_existing_principle(self) -> None:
        principle, draft, changed = MODULE.build_skill_draft(
            "## 审核经验原则\n- 原文使用建议、慎重、提醒等非禁止性表述时，不应形成会产生 FAIL 的硬性资格规则。",
            job={
                "feedback_kind": "WRONG_RULE",
                "reason_label": "这只是建议或提醒",
                "review_note": "重复原则不应再次写入。",
                "clause_text": "建议色弱考生慎重报考。",
            },
            candidate_count=0,
            output={
                "clause_classification": "ADVISORY",
                "review_note": "无硬规则",
            },
            rows=[],
        )

        self.assertFalse(changed)
        self.assertNotIn("重复原则不应再次写入", draft)

    def test_reextraction_prompt_uses_bound_skill_and_review_feedback(self) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "clause_classification": "NOT_RELEVANT",
                        "rules": [],
                    }
                )

        stub = FakeStub()
        result = MODULE.reextract_clause(
            stub,
            job={
                "job_id": "00000000-0000-0000-0000-000000000004",
                "school_name": "测试大学",
                "application_year": 2025,
                "clause_section": "第二章 > 第十条",
                "feedback_kind": "WRONG_RULE",
                "reason_label": "这只是建议或提醒",
                "review_note": "慎重报考不是硬规则。",
                "skill_content": "只有明确限报表述才形成规则。",
                "original_rule": '{"rule_type":"OTHER_HARD"}',
                "clause_start": 20,
                "clause_end": 40,
                "clause_text": "建议色弱考生慎重报考。",
                "full_text": "第一章 总则\n建议色弱考生慎重报考。",
            },
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            profile_fields={},
            candidate_plan_text="",
        )

        self.assertEqual(result["clause_classification"], "NOT_RELEVANT")
        self.assertEqual(
            stub.request.prompt_template_key,
            MODULE.RULE_REEXTRACT_PROMPT_KEY,
        )
        self.assertEqual(
            stub.request.prompt_variables["extraction_skill"],
            "只有明确限报表述才形成规则。",
        )
        self.assertEqual(
            stub.request.prompt_variables["review_note"],
            "慎重报考不是硬规则。",
        )

    def test_reextraction_restores_excluded_plan_backed_subject_units(
        self,
    ) -> None:
        text = (
            "第一章 总则\n"
            "第一条 学校地址\n学校地址在长沙。\n"
            "第二条 招生专业选科要求\n首选物理，再选化学。\n"
        )
        original = MODULE.enumerate_rule_source_units(
            revision_id="00000000-0000-0000-0000-000000000001",
            text=text,
            unitization_version="source-units-v5",
        )
        self.assertEqual(original.excluded_plan_backed_subject_units, 1)
        unit_rows = [
            {
                "unit_id": unit.unit_id,
                "clause_group_id": unit.clause_group_id,
                "source_section": unit.source_section,
                "start_offset": unit.start,
                "end_offset": unit.end,
                "text_content": unit.text,
                "text_sha256": unit.text_sha256,
                "unit_type": unit.unit_type,
                "unit_role": unit.unit_role,
                "structure_block_id": unit.structure_block_id,
                "parse_structure_sha256": "",
                "quality_policy_version": "",
            }
            for unit in original.units
        ]

        restored = MODULE._restore_reextraction_unit_set(
            job={
                "full_text": text,
                "revision_id": original.revision_id,
                "unitization_version": original.unitization_version,
            },
            unit_set=replace(
                original,
                excluded_plan_backed_subject_units=0,
            ),
            unit_rows=unit_rows,
            parse_structure={},
        )

        self.assertEqual(
            restored.excluded_plan_backed_subject_units,
            1,
        )
        self.assertEqual(
            MODULE.build_outcome_coverage_plan(
                restored,
                MODULE.inventory_hard_cues(
                    restored.units,
                    version=MODULE.HARD_CUE_INVENTORY_VERSION,
                ),
                {},
                {},
            ).unit_snapshot_sha256,
            MODULE.build_outcome_coverage_plan(
                original,
                MODULE.inventory_hard_cues(
                    original.units,
                    version=MODULE.HARD_CUE_INVENTORY_VERSION,
                ),
                {},
                {},
            ).unit_snapshot_sha256,
        )

    def test_missing_rule_reextraction_requires_a_valid_rule_candidate(
        self,
    ) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(disposition="NOT_RELEVANT"),
            ),
            candidates=(),
            failure=None,
        )
        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_FEEDBACK_UNRESOLVED",
        ):
            MODULE.validate_reextraction_outcome(
                {"feedback_kind": "MISSING_RULE"},
                result,
            )

    def test_wrong_rule_reextraction_can_resolve_as_advisory(self) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(disposition="ADVISORY"),
            ),
            candidates=(),
            failure=None,
        )

        MODULE.validate_reextraction_outcome(
            {"feedback_kind": "WRONG_RULE"},
            result,
        )

    def test_missing_advisory_reextraction_accepts_structured_advisory(
        self,
    ) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(
                    disposition="ADVISORY",
                    advisories=(
                        {
                            "kind": "HEALTH",
                            "condition_text": "色盲、色弱",
                        },
                    ),
                ),
            ),
            candidates=(),
            failure=None,
        )

        MODULE.validate_reextraction_outcome(
            {"feedback_kind": "MISSING_ADVISORY"},
            result,
        )

    def test_missing_advisory_reextraction_requires_structured_advisory(
        self,
    ) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(
                    disposition="NOT_RELEVANT",
                    advisories=(),
                ),
            ),
            candidates=(),
            failure=None,
        )
        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_FEEDBACK_UNRESOLVED",
        ):
            MODULE.validate_reextraction_outcome(
                {"feedback_kind": "MISSING_ADVISORY"},
                result,
            )

    def test_missing_rule_reextraction_accepts_rule_with_unsupported_sibling(
        self,
    ) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(disposition="RULE", advisories=()),
                SimpleNamespace(disposition="UNSUPPORTED", advisories=()),
            ),
            candidates=(
                {
                    "clause_classification": "HARD_REQUIREMENT",
                    "compile_status": "VALID",
                    "requires_manual_review": False,
                    "normalized_rule": {"rule_key": "english-only"},
                },
            ),
            failure=None,
        )

        MODULE.validate_reextraction_outcome(
            {"feedback_kind": "MISSING_RULE"},
            result,
        )

    def test_source_unit_reextraction_rejects_unsupported_outcome(
        self,
    ) -> None:
        result = SimpleNamespace(
            succeeded=True,
            unit_outcomes=(
                SimpleNamespace(disposition="UNSUPPORTED"),
            ),
            candidates=(),
            failure=None,
        )
        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_FEEDBACK_UNRESOLVED",
        ):
            MODULE.validate_reextraction_outcome(
                {"feedback_kind": "WRONG_RULE"},
                result,
            )

    def test_source_unit_reextraction_uses_bound_extraction_version(
        self,
    ) -> None:
        selected = MODULE.resolve_source_unit_reextraction(
            "source-unit-v4"
        )

        self.assertEqual(
            selected.extraction_version,
            "source-unit-v4",
        )
        with self.assertRaisesRegex(
            ValueError,
            "REEXTRACTION_EXTRACTION_VERSION_UNSUPPORTED",
        ):
            MODULE.resolve_source_unit_reextraction("legacy-v1")

    def test_audit_findings_force_rules_in_the_chunk_to_manual_review(self) -> None:
        candidates = [
            {
                "clause_classification": "HARD_REQUIREMENT",
                "normalized_rule": {"rule_key": "color-rule"},
                "compile_status": "PENDING",
                "compile_reason": "",
            }
        ]
        reviewed = MODULE.apply_omission_audit_to_candidates(
            candidates,
            [
                {
                    "kind": "WRONG_FIELD",
                    "source_quote": "不能准确识别红黄蓝绿紫",
                    "reason": "颜色识别能力不能映射为色盲",
                }
            ],
        )
        self.assertEqual(reviewed[0]["compile_status"], "NEEDS_REVIEW")
        self.assertTrue(reviewed[0]["requires_manual_review"])
        self.assertIn(
            "OMISSION_AUDIT_WRONG_FIELD",
            reviewed[0]["compile_reason"],
        )

    def test_deterministic_physical_rules_replace_llm_duplicates(self) -> None:
        llm_rule = {
            "clause_classification": "HARD_REQUIREMENT",
            "normalized_rule": {
                "rule_type": "PHYSICAL_RESTRICTION",
                "expression": {
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
                "scope": {"major_codes": ["16"]},
            },
        }
        info = {"clause_classification": "NOT_RELEVANT", "normalized_rule": None}
        llm_duplicate_without_scope = {
            "clause_classification": "HARD_REQUIREMENT",
            "normalized_rule": {
                "rule_type": "PHYSICAL_RESTRICTION",
                "expression": {
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
                "scope": {"province": "湖南"},
            },
        }
        deterministic = {
            "clause_classification": "HARD_REQUIREMENT",
            "normalized_rule": {
                "rule_type": "PHYSICAL_RESTRICTION",
                "expression": {
                    "field": "physical_exam.color_vision",
                    "value": "COLOR_WEAK",
                },
                "scope": {"major_codes": ["16"]},
            },
        }
        got = MODULE.prefer_deterministic_physical_candidates(
            [llm_duplicate_without_scope, llm_rule, info],
            [deterministic],
        )
        self.assertEqual(len(got), 2)
        self.assertIs(got[0], info)
        self.assertIs(got[1], deterministic)

    def test_pre_batch_failure_marks_item_failed(self) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则",
        }
        mark_failed = Mock()
        with (
            patch.object(MODULE.psycopg, "connect", return_value=FakeConnection()),
            patch.object(MODULE, "chunk_text", return_value=["第一章 总则"]),
            patch.object(
                MODULE,
                "extraction_chunks",
                return_value=[{"chunk_id": "c1"}],
            ),
            patch.object(
                MODULE,
                "source_snapshot_sha256",
                return_value="a" * 64,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                side_effect=KeyError(0),
            ),
            patch.object(MODULE, "mark_failed", mark_failed),
        ):
            with self.assertRaises(KeyError):
                MODULE.process_charter_batch(
                    "postgresql://test",
                    [item],
                    stub=object(),
                    config_release_id="config-release",
                    created_by="worker",
                    model_id="deepseek-v4-pro",
                )

        mark_failed.assert_called_once()
        self.assertEqual(mark_failed.call_args.kwargs["item"], item)
        self.assertIn(
            "EXTRACTION_ABORTED",
            mark_failed.call_args.kwargs["error"],
        )

    def test_pre_batch_database_failure_remains_retryable(self) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一条 学校地址为长沙市。",
        }
        mark_failed = Mock()
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_extraction_version",
                return_value=SimpleNamespace(
                    extraction_version="source-unit-v3",
                    extractor=object(),
                ),
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                side_effect=MODULE.psycopg.OperationalError(
                    "database unavailable"
                ),
            ),
            patch.object(MODULE, "mark_failed", mark_failed),
        ):
            result = MODULE.process_charter_batch(
                "postgresql://test",
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-v4-pro",
                extraction_version="source-unit-v3",
            )

        self.assertTrue(result["retryable_failure"])
        self.assertTrue(result["failures"][0]["retryable"])
        mark_failed.assert_not_called()

    def test_unknown_extraction_version_fails_before_polling_database(
        self,
    ) -> None:
        args = MODULE.argparse.Namespace(
            dsn="postgresql://test",
            extraction_version="future-v9",
        )
        connect = Mock(side_effect=AssertionError("must not connect"))
        with patch.object(MODULE.psycopg, "connect", connect):
            with self.assertRaisesRegex(
                ValueError,
                "UNSUPPORTED_CHARTER_RULE_EXTRACTION_VERSION:future-v9",
            ):
                MODULE.process_pending_once(args)

        connect.assert_not_called()

    def test_gateway_transport_failure_marks_outstanding_item_failed(self) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.UNAVAILABLE

            def details(self):
                return "gateway unavailable"

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则",
        }
        mark_failed = Mock()
        with (
            patch.object(MODULE.psycopg, "connect", return_value=FakeConnection()),
            patch.object(MODULE, "chunk_text", return_value=["第一章 总则"]),
            patch.object(MODULE, "extraction_chunks", return_value=[{"chunk_id": "c1"}]),
            patch.object(MODULE, "source_snapshot_sha256", return_value="a" * 64),
            patch.object(MODULE, "load_profile_fields", return_value={"field": {}}),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(MODULE, "load_candidate_plan", return_value=([], "plan")),
            patch.object(
                MODULE,
                "create_batch",
                return_value=("batch-id", "session-id", "run-id"),
            ),
            patch.object(MODULE, "extract_clause", side_effect=FakeRpcError()),
            patch.object(MODULE, "finish_internal_run"),
            patch.object(MODULE, "complete_extraction_batch"),
            patch.object(MODULE, "mark_failed", mark_failed),
        ):
            with self.assertRaises(FakeRpcError):
                MODULE.process_charter_batch(
                    "postgresql://test",
                    [item],
                    stub=object(),
                    config_release_id="config-release",
                    created_by="worker",
                    model_id="deepseek-v4-pro",
                )

        mark_failed.assert_called_once()
        self.assertEqual(mark_failed.call_args.kwargs["item"], item)
        self.assertIn(
            "EXTRACTION_ABORTED",
            mark_failed.call_args.kwargs["error"],
        )

    def test_watch_loop_keeps_polling_until_stopped(self) -> None:
        calls: list[int] = []
        stop_event = threading.Event()

        def process_once() -> dict[str, int]:
            calls.append(len(calls) + 1)
            if len(calls) == 2:
                stop_event.set()
            return {"processed": 0}

        MODULE.run_watch_loop(
            process_once,
            poll_interval=0,
            stop_event=stop_event,
            wait=lambda _: None,
        )

        self.assertEqual(calls, [1, 2])

    def test_worker_round_limits_initial_extraction_to_protect_followups(
        self,
    ) -> None:
        args = SimpleNamespace(
            limit=9,
            reprocess_import_id="",
            gateway="unused",
        )
        process_once = Mock(
            return_value={
                "processed": 0,
                "results": [],
                "failures": [],
            }
        )
        projection = Mock(
            return_value={"processed": 0, "results": [], "failures": []}
        )
        reextraction = Mock(
            return_value={"processed": 0, "results": [], "failures": []}
        )
        with patch.object(
            MODULE,
            "process_pending_once",
            process_once,
        ), patch.object(
            MODULE,
            "process_charter_rule_projection_jobs_once",
            projection,
        ), patch.object(
            MODULE,
            "process_reextraction_jobs_once",
            reextraction,
        ), patch.object(MODULE.grpc, "insecure_channel"):
            MODULE.process_worker_once(args)

        self.assertEqual(process_once.call_args.args[0].limit, 1)
        self.assertEqual(args.limit, 9)
        projection.assert_called_once()
        reextraction.assert_called_once()

    def test_chunk_text_keeps_content_and_respects_limit(self) -> None:
        text = "\n".join(
            [
                "第一章 总则",
                "第一条 " + "甲" * 320,
                "第二条 " + "乙" * 320,
            ]
        )
        chunks = MODULE.chunk_text(text, max_chars=300)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertTrue(all(len(chunk) <= 300 for chunk in chunks))
        self.assertIn("第一章 总则", chunks[0])
        self.assertEqual("".join(chunks).count("甲"), 320)
        self.assertEqual("".join(chunks).count("乙"), 320)

    def test_charter_chunks_keep_clause_path_and_previous_context(self) -> None:
        text = "\n".join(
            [
                "第一章 总则",
                "第一条 为规范招生工作，制定本章程。",
                "第二章 录取规则",
                "第五条 报考英语专业的考生，本专业只招收英语语种考生。",
                "第六条 其他专业不限语种。",
            ]
        )

        chunks = MODULE.charter_chunks(text)

        self.assertEqual(len(chunks), 2)
        self.assertEqual(
            chunks[1]["section_path"],
            "第二章 录取规则 > 第五条~第六条",
        )
        self.assertIn("本专业只招收英语语种考生", chunks[1]["text"])
        self.assertIn("第一条", chunks[1]["context_text"])
        self.assertIn("为规范招生工作", chunks[1]["context_text"])
        self.assertEqual(chunks[0]["context_text"], "")

    def test_extraction_chunks_carry_section_and_context(self) -> None:
        item = {
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "title": "测试大学章程",
            "school_name": "测试大学",
            "university_id": 1001,
            "provinces": ["湖南"],
            "batches": ["本科批"],
            "application_year": 2025,
        }
        rows = MODULE.extraction_chunks(
            item,
            [
                {
                    "text": "第五条 本专业只招英语语种考生。",
                    "section_path": "第二章 录取规则 > 第五条",
                    "context_text": "第四条 英语专业……",
                }
            ],
        )

        self.assertEqual(
            rows[0]["section_path"],
            "第二章 录取规则 > 第五条",
        )
        self.assertEqual(rows[0]["context_text"], "第四条 英语专业……")
        self.assertEqual(rows[0]["text_sha256"], MODULE.sha256_text(rows[0]["text"]))

    def test_schema_rejection_is_retained_as_manual_review_candidate(self) -> None:
        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.FAILED_PRECONDITION

            def details(self):
                return "供应商输出不符合已注册 response schema"

        error = FakeRpcError()
        self.assertTrue(MODULE.is_rule_extract_schema_rejection(error))
        chunk = {
            "doc_id": "doc-1",
            "chunk_id": "chunk-1",
            "section_path": "",
            "text": "色盲考生不得报考该专业。",
        }
        candidate = MODULE.schema_rejection_candidate(
            chunk,
            error,
            None,
        )
        self.assertEqual(candidate["clause_classification"], "UNSUPPORTED")
        self.assertEqual(candidate["compile_status"], "NEEDS_REVIEW")
        self.assertIn(
            "RULE_EXTRACT_SCHEMA_REJECTED",
            candidate["compile_reason"],
        )
        self.assertEqual(candidate["source_text"], chunk["text"])

    def test_schema_rejection_parses_safe_invalid_unit_ids(self) -> None:
        message, invalid_ids = MODULE.schema_rejection_message(
            "供应商输出不符合已注册 response schema "
            "[validation_path=$.units[1].required_profile_fields; "
            "issue=minItems] "
            "[invalid_unit_ids=rsu_111111111111111111111111,"
            "rsu_222222222222222222222222]"
        )

        self.assertEqual(
            message,
            "供应商输出不符合已注册 response schema "
            "[validation_path=$.units[1].required_profile_fields; "
            "issue=minItems]",
        )
        self.assertEqual(
            invalid_ids,
            (
                "rsu_111111111111111111111111",
                "rsu_222222222222222222222222",
            ),
        )

    def test_gateway_model_adapter_maps_schema_rejection_to_seam_error(
        self,
    ) -> None:
        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.FAILED_PRECONDITION

            def details(self):
                return "供应商输出不符合已注册 response schema"

        adapter = MODULE.GatewayRuleModelAdapter(
            object(),
            batch_id="batch-id",
            config_release_id="config-release",
            session_id="session-id",
            run_id="run-id",
        )
        request = MODULE.RuleModelRequest(
            legacy_chunk_id="chunk-1",
            school_name="测试大学",
            application_year=2025,
            section_path="第二章 > 第十条",
            context_text="",
            source_text="英语专业限招英语语种考生。",
            source_sha256="a" * 64,
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
        )
        with patch.object(
            MODULE,
            "extract_clause",
            side_effect=FakeRpcError(),
        ):
            with self.assertRaisesRegex(
                MODULE.RuleModelSchemaRejected,
                "response schema",
            ):
                adapter.extract(request)

    def test_source_unit_extraction_uses_registered_contract_and_attempt_id(
        self,
    ) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "units": [
                            {
                                "unit_id": "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                                "disposition": "NOT_RELEVANT",
                                "rules": [],
                                "review_note": "与报考资格无关。",
                            }
                        ]
                    }
                )

        request = MODULE.RuleModelBatchRequest(
            request_id="request-digest",
            attempt_index=2,
            source_snapshot_sha256="a" * 64,
            school_name="测试大学",
            application_year=2025,
            units=(
                SimpleNamespace(
                    unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    rule_group_id="rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
                    section_path="第一章 > 第一条",
                    unit_type="ARTICLE",
                    text="第一条 学校地址。",
                    text_sha256="b" * 64,
                    context_text="",
                ),
            ),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="规则抽取 Skill v1",
            prompt_key="m8_rule_extract_units",
            prompt_version="v1",
            schema_key="m8_rule_extract_units_v1",
            schema_version="v1",
            validation_feedback="上次输出缺少必需字段。",
            max_tokens=16384,
        )
        stub = FakeStub()

        result = MODULE.extract_source_units(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            request=request,
        )

        self.assertEqual(result["units"][0]["disposition"], "NOT_RELEVANT")
        self.assertEqual(
            stub.request.prompt_template_key,
            "m8_rule_extract_units",
        )
        self.assertEqual(
            stub.request.response_schema_key,
            "m8_rule_extract_units_v1",
        )
        self.assertIn(
            "request-digest:2",
            stub.request.logical_call_id,
        )
        self.assertIn(
            '"unit_id":"rsu_aaaaaaaaaaaaaaaaaaaaaaaa"',
            stub.request.prompt_variables["units_json"],
        )
        self.assertEqual(stub.request.max_tokens, 16384)
        self.assertEqual(
            stub.request.prompt_variables["validation_feedback"],
            "上次输出缺少必需字段。",
        )

    def test_source_unit_adapter_maps_gateway_truncation_and_limit_rejection(
        self,
    ) -> None:
        class TruncatedRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.FAILED_PRECONDITION

            def details(self):
                return (
                    "模型输出达到长度上限，未形成完整结构化结果 "
                    "[finish_reason=length; output_tokens=8192; "
                    "max_output_tokens=8192]"
                )

        class LimitRejectedRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.INVALID_ARGUMENT

            def details(self):
                return "供应商拒绝请求参数且确认未计费"

        adapter = MODULE.GatewayRuleModelAdapter(
            object(),
            batch_id="batch-id",
            config_release_id="config-release",
            session_id="session-id",
            run_id="run-id",
        )
        request = MODULE.RuleModelBatchRequest(
            request_id="request-digest",
            attempt_index=1,
            source_snapshot_sha256="a" * 64,
            school_name="测试大学",
            application_year=2025,
            units=(),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
            prompt_key="m8_rule_extract_units",
            prompt_version="v7",
            schema_key="m8_rule_extract_units_v4",
            schema_version="v1",
        )
        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=TruncatedRpcError(),
        ):
            with self.assertRaisesRegex(
                MODULE.RuleModelOutputTruncated,
                "output_tokens=8192",
            ):
                adapter.extract_units(request)
        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=LimitRejectedRpcError(),
        ):
            with self.assertRaises(MODULE.RuleModelOutputLimitUnavailable):
                adapter.extract_units(replace(request, max_tokens=16384))

    def test_prefilter_adapter_uses_independent_route_and_contract(
        self,
    ) -> None:
        class FakeStub:
            def Chat(self, request, metadata):
                self.request = request
                self.metadata = metadata
                return MODULE.llmgw_pb2.ChatResponse(
                    structured_output={
                        "units": [
                            {
                                "unit_id": "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                                "route": "EXTRACT",
                                "confidence": 0.99,
                                "reason_code": "ELIGIBILITY_CONTENT",
                            }
                        ]
                    }
                )

        request = SimpleNamespace(
            request_id="prefilter-request",
            attempt_index=1,
            school_name="测试大学",
            application_year=2025,
            units=(
                SimpleNamespace(
                    unit_id="rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
                    rule_group_id="rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
                    section_path="第一章 > 第一条",
                    unit_type="ARTICLE",
                    unit_role="BODY",
                    text="学校地址位于长沙市。",
                    text_sha256="b" * 64,
                    context_text="第一条 学校简介。",
                    blocking_cue_kinds=(
                        "PHYSICAL_EXAM",
                    ),
                    hard_cue_strength="BLOCKING",
                ),
            ),
            prompt_key="m8_rule_prefilter_units",
            prompt_version="v1",
            schema_key="m8_rule_prefilter_units_v1",
            schema_version="v1",
            route_version="rule-prefilter-deepseek-flash-v1",
        )
        stub = FakeStub()

        result = MODULE.prefilter_source_units(
            stub,
            batch_id="00000000-0000-0000-0000-000000000001",
            config_release_id="config-release",
            session_id="00000000-0000-0000-0000-000000000002",
            run_id="00000000-0000-0000-0000-000000000003",
            request=request,
        )

        self.assertEqual(result["units"][0]["route"], "EXTRACT")
        self.assertEqual(stub.request.role, "rule_prefilter")
        self.assertEqual(
            stub.request.prompt_template_key,
            "m8_rule_prefilter_units",
        )
        self.assertEqual(
            stub.request.response_schema_key,
            "m8_rule_prefilter_units_v1",
        )
        self.assertEqual(stub.request.max_tokens, 2048)
        self.assertIn(
            "rule-prefilter-units:",
            stub.request.logical_call_id,
        )
        self.assertNotIn(
            "rules",
            stub.request.prompt_variables["units_json"],
        )
        self.assertNotIn(
            "hard_cue",
            stub.request.prompt_variables["units_json"],
        )
        self.assertNotIn(
            "blocking_cue",
            stub.request.prompt_variables["units_json"],
        )
        self.assertNotIn(
            "BLOCKING",
            stub.request.prompt_variables["units_json"],
        )
        self.assertNotIn(
            "HINT",
            stub.request.prompt_variables["units_json"],
        )
        self.assertIn(
            '"context_text":"第一条 学校简介。"',
            stub.request.prompt_variables["units_json"],
        )

    def test_source_unit_adapter_maps_timeout_and_truncation(self) -> None:
        class FakeRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.DEADLINE_EXCEEDED

            def details(self):
                return "deadline exceeded"

        adapter = MODULE.GatewayRuleModelAdapter(
            object(),
            batch_id="batch-id",
            config_release_id="config-release",
            session_id="session-id",
            run_id="run-id",
        )
        request = MODULE.RuleModelBatchRequest(
            request_id="request-digest",
            attempt_index=1,
            source_snapshot_sha256="a" * 64,
            school_name="测试大学",
            application_year=2025,
            units=(),
            profile_fields={},
            candidate_plan_text="",
            extraction_skill="",
            prompt_key="m8_rule_extract_units",
            prompt_version="v1",
            schema_key="m8_rule_extract_units_v1",
            schema_version="v1",
        )
        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=FakeRpcError(),
        ):
            with self.assertRaises(MODULE.RuleModelTimeout):
                adapter.extract_units(request)
        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=ValueError("RULE_MODEL_OUTPUT_TRUNCATED"),
        ):
            with self.assertRaises(MODULE.RuleModelOutputTruncated):
                adapter.extract_units(request)

        class UnavailableRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.UNAVAILABLE

            def details(self):
                return "供应商请求中断"

        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=UnavailableRpcError(),
        ):
            with self.assertRaises(MODULE.RuleModelUnavailable):
                adapter.extract_units(request)

        class RateLimitedRpcError(MODULE.grpc.RpcError):
            def code(self):
                return MODULE.grpc.StatusCode.RESOURCE_EXHAUSTED

            def details(self):
                return "rate limited"

        with patch.object(
            MODULE,
            "extract_source_units",
            side_effect=RateLimitedRpcError(),
        ):
            with self.assertRaises(MODULE.RuleModelRateLimited):
                adapter.extract_units(request)

    def test_source_unit_worker_resumes_same_batch_and_stops_cleanly(
        self,
    ) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeExtractor:
            def __init__(self):
                self.requests = []

            def extract(self, request):
                self.requests.append(request)
                return SimpleNamespace(interrupted=True)

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则\n第一条 学校地址为长沙市。",
        }
        extractor = FakeExtractor()
        selected = SimpleNamespace(
            extraction_version="source-unit-v3",
            extractor=extractor,
        )
        stop_event = threading.Event()
        create_batch = Mock(
            side_effect=AssertionError("resume must not create a batch")
        )
        find_resumable = Mock(
            return_value=(
                "existing-batch",
                "existing-session",
                "existing-run",
            )
        )
        finish_run = Mock()
        complete_batch = Mock()
        persist = Mock()
        progress_reporter = Mock()
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_extraction_version",
                return_value=selected,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(
                MODULE,
                "_province_adapter_for_prepared",
                return_value=(None, ""),
            ),
            patch.object(
                MODULE,
                "load_candidate_plan",
                return_value=([], ""),
            ),
            patch.object(
                MODULE,
                "find_resumable_extraction_batch",
                find_resumable,
            ),
            patch.object(MODULE, "create_batch", create_batch),
            patch.object(
                MODULE,
                "persist_source_unit_extraction",
                persist,
            ),
            patch.object(
                MODULE,
                "PostgresRuleExtractionProgressReporter",
                return_value=progress_reporter,
            ),
            patch.object(MODULE, "finish_internal_run", finish_run),
            patch.object(
                MODULE,
                "complete_extraction_batch",
                complete_batch,
            ),
        ):
            result = MODULE.process_charter_batch(
                "postgresql://test",
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-v4-pro",
                extraction_version="source-unit-v3",
                rollout_policy_version="policy-v1",
                batch_concurrency=4,
                stop_event=stop_event,
            )

        self.assertTrue(result["interrupted"])
        self.assertEqual(
            result["rule_extraction_batch_id"],
            "existing-batch",
        )
        create_batch.assert_not_called()
        persist.assert_not_called()
        finish_run.assert_not_called()
        complete_batch.assert_not_called()
        self.assertEqual(len(extractor.requests), 1)
        execution = extractor.requests[0].execution
        self.assertIsNotNone(execution)
        self.assertEqual(execution.batch_id, "existing-batch")
        self.assertEqual(execution.model_id, "deepseek-v4-pro")
        self.assertEqual(
            execution.rollout_policy_version,
            "policy-v1",
        )
        self.assertEqual(
            extractor.requests[0].policy.batch_concurrency,
            4,
        )
        self.assertIs(execution.stop_event, stop_event)
        self.assertIsNotNone(execution.checkpoint_store)
        progress_reporter.record_running.assert_called_once_with(
            batch_id="existing-batch"
        )

    def test_worker_defaults_v5_to_complete_clause_context_contract(
        self,
    ) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeExtractor:
            def __init__(self):
                self.requests = []

            def extract(self, request):
                self.requests.append(request)
                return SimpleNamespace(interrupted=True)

        extractor = FakeExtractor()
        selected = SimpleNamespace(
            extraction_version="source-unit-v5",
            extractor=extractor,
        )
        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则\n第一条 学校地址为长沙市。",
        }
        find_resumable = Mock(
            return_value=(
                "existing-batch",
                "existing-session",
                "existing-run",
            )
        )
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_extraction_version",
                return_value=selected,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(
                MODULE,
                "_province_adapter_for_prepared",
                return_value=(None, ""),
            ),
            patch.object(
                MODULE,
                "load_candidate_plan",
                return_value=([], ""),
            ),
            patch.object(
                MODULE,
                "find_resumable_extraction_batch",
                find_resumable,
            ),
            patch.object(
                MODULE,
                "PostgresRuleExtractionProgressReporter",
                return_value=Mock(),
            ),
        ):
            result = MODULE.process_charter_batch(
                "postgresql://test",
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-flash",
                extraction_version="source-unit-v5",
                rollout_policy_version="policy-v5",
                prefilter_mode="SHADOW",
            )

        self.assertTrue(result["interrupted"])
        self.assertEqual(len(extractor.requests), 1)
        policy = extractor.requests[0].policy
        self.assertEqual(policy.prompt_version, "v14")
        self.assertEqual(
            policy.schema_key,
            "m8_rule_extract_units_v9",
        )
        self.assertEqual(policy.schema_version, "v1")
        self.assertEqual(policy.prefilter_mode, "SHADOW")
        self.assertEqual(policy.prefilter_prompt_version, "v5")
        self.assertEqual(policy.prefilter_schema_version, "v2")
        self.assertEqual(
            policy.clause_context_max_input_chars,
            12000,
        )
        self.assertEqual(
            find_resumable.call_args.kwargs["prompt_version"],
            "v14",
        )
        self.assertEqual(
            find_resumable.call_args.kwargs["schema_key"],
            "m8_rule_extract_units_v9",
        )

    def test_worker_defaults_v6_to_parent_child_context_contract(
        self,
    ) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeExtractor:
            def __init__(self):
                self.requests = []

            def extract(self, request):
                self.requests.append(request)
                return SimpleNamespace(interrupted=True)

        extractor = FakeExtractor()
        selected = SimpleNamespace(
            extraction_version="source-unit-v6",
            extractor=extractor,
        )
        item = {
            "import_id": "charter_import_bbbbbbbbbbbbbbbb",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000002",
            "text_content": "第一章 总则\n第一条 学校地址为长沙市。",
        }
        find_resumable = Mock(
            return_value=(
                "existing-v6-batch",
                "existing-session",
                "existing-run",
            )
        )
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_extraction_version",
                return_value=selected,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(
                MODULE,
                "_province_adapter_for_prepared",
                return_value=(None, ""),
            ),
            patch.object(
                MODULE,
                "load_candidate_plan",
                return_value=([], ""),
            ),
            patch.object(
                MODULE,
                "find_resumable_extraction_batch",
                find_resumable,
            ),
            patch.object(
                MODULE,
                "PostgresRuleExtractionProgressReporter",
                return_value=Mock(),
            ),
        ):
            result = MODULE.process_charter_batch(
                "postgresql://test",
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-flash",
                extraction_version="source-unit-v6",
                rollout_policy_version="policy-v6",
                prefilter_mode="SHADOW",
            )

        self.assertTrue(result["interrupted"])
        self.assertEqual(len(extractor.requests), 1)
        policy = extractor.requests[0].policy
        self.assertEqual(policy.version, "source-unit-v6")
        self.assertEqual(policy.prompt_version, "v15")
        self.assertEqual(
            policy.schema_key,
            "m8_rule_extract_units_v9",
        )
        self.assertEqual(policy.schema_version, "v1")
        self.assertEqual(policy.prefilter_mode, "SHADOW")
        self.assertEqual(policy.prefilter_prompt_version, "v5")
        self.assertEqual(policy.prefilter_schema_version, "v2")
        self.assertEqual(
            policy.clause_context_max_input_chars,
            12000,
        )
        self.assertEqual(
            find_resumable.call_args.kwargs["prompt_version"],
            "v15",
        )
        self.assertEqual(
            find_resumable.call_args.kwargs["schema_key"],
            "m8_rule_extract_units_v9",
        )

    def test_worker_rejects_mismatched_v5_prefilter_contract(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "RULE_PREFILTER_CONTEXT_CONTRACT_MISMATCH",
        ):
            MODULE.process_charter_batch(
                "postgresql://test",
                [],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-flash",
                extraction_version="source-unit-v5",
                prefilter_mode="SHADOW",
                prefilter_prompt_version="v4",
            )

    def test_worker_rejects_mismatched_v5_context_prompt_version(
        self,
    ) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "SOURCE_UNIT_CONTEXT_CONTRACT_MISMATCH",
        ):
            MODULE.process_charter_batch(
                "postgresql://test",
                [],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-flash",
                extraction_version="source-unit-v5",
                prompt_version="v13",
            )

    def test_worker_passes_active_policy_concurrency_to_batch(self) -> None:
        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, query, _params=None):
                if "pg_try_advisory_lock" in query:
                    return Cursor({"locked": True})
                if "pg_advisory_unlock" in query:
                    return Cursor({"pg_advisory_unlock": True})
                raise AssertionError(query)

        args = SimpleNamespace(
            dsn="postgresql://test",
            extraction_version="source-unit-v3",
            rollout_policy_version="policy-v2",
            reprocess_import_id="",
            limit=1,
            gateway="127.0.0.1:9001",
            config_release_id="config-release",
            created_by="worker",
            model_id="deepseek-v4-pro",
        )
        selection = SimpleNamespace(
            policy_version="policy-v2",
            extraction_version="source-unit-v3",
            rollout_role="CONTROL",
            batch_concurrency=4,
            clause_context_max_input_chars=6400,
            prompt_version="v5",
            schema_version="v1",
            unitization_version="source-units-v5",
            hard_cue_inventory_version="hard-cues-v1",
            prefilter_mode="ENABLED",
            prefilter_prompt_version="v2",
            prefilter_schema_version="v1",
            prefilter_route_version=(
                "rule-prefilter-deepseek-flash-v1"
            ),
            prefilter_attestation_id="prefilter-proof",
            prefilter_max_units_per_request=32,
            prefilter_repack_enabled=True,
        )
        pending = [{"revision_id": "revision-1"}]
        process_batch = Mock(
            return_value={
                "processed": 1,
                "results": [],
                "failures": [],
            }
        )
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_worker_policy",
                return_value=selection,
            ),
            patch.object(
                MODULE,
                "load_pending",
                return_value=pending,
            ),
            patch.object(
                MODULE,
                "process_charter_batch",
                process_batch,
            ),
        ):
            result = MODULE.process_pending_once(args)

        self.assertEqual(result["processed"], 1)
        self.assertEqual(
            process_batch.call_args.kwargs["batch_concurrency"],
            4,
        )
        self.assertEqual(
            process_batch.call_args.kwargs[
                "clause_context_max_input_chars"
            ],
            6400,
        )
        self.assertEqual(
            process_batch.call_args.kwargs[
                "prefilter_max_units_per_request"
            ],
            32,
        )
        self.assertTrue(
            process_batch.call_args.kwargs[
                "prefilter_repack_enabled"
            ]
        )

    def test_worker_uses_active_policy_without_cli_policy_version(
        self,
    ) -> None:
        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, query, _params=None):
                if "pg_try_advisory_lock" in query:
                    return Cursor({"locked": True})
                if "pg_advisory_unlock" in query:
                    return Cursor({"pg_advisory_unlock": True})
                raise AssertionError(query)

        args = SimpleNamespace(
            dsn="postgresql://test",
            extraction_version="source-unit-v3",
            rollout_policy_version="",
            reprocess_import_id="",
            limit=1,
            gateway="127.0.0.1:9001",
            config_release_id="config-release",
            created_by="worker",
            model_id="deepseek-v4-pro",
        )
        selection = SimpleNamespace(
            policy_version="policy-active",
            extraction_version="source-unit-v3",
            rollout_role="CONTROL",
            batch_concurrency=4,
            prefilter_mode="SHADOW",
            prefilter_prompt_version="v1",
            prefilter_schema_version="v1",
            prefilter_route_version=(
                "rule-prefilter-deepseek-flash-v1"
            ),
            prompt_version="v5",
            schema_version="v1",
            unitization_version="source-units-v5",
            hard_cue_inventory_version="hard-cues-v1",
        )
        process_batch = Mock(
            return_value={
                "processed": 1,
                "results": [],
                "failures": [],
            }
        )
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_optional_worker_policy",
                return_value=selection,
            ) as resolve,
            patch.object(
                MODULE,
                "load_pending",
                return_value=[{"revision_id": "revision-1"}],
            ),
            patch.object(
                MODULE,
                "process_charter_batch",
                process_batch,
            ),
        ):
            result = MODULE.process_pending_once(args)

        self.assertEqual(result["processed"], 1)
        resolve.assert_called_once()
        self.assertEqual(
            process_batch.call_args.kwargs["batch_concurrency"],
            4,
        )
        self.assertEqual(
            process_batch.call_args.kwargs["rollout_policy_version"],
            "policy-active",
        )
        self.assertEqual(
            process_batch.call_args.kwargs["prefilter_mode"],
            "SHADOW",
        )
        self.assertEqual(
            process_batch.call_args.kwargs[
                "prefilter_route_version"
            ],
            "rule-prefilter-deepseek-flash-v1",
        )

    def test_worker_rejects_policy_model_mismatch(self) -> None:
        class Cursor:
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def execute(self, query, _params=None):
                if "pg_try_advisory_lock" in query:
                    return Cursor({"locked": True})
                if "pg_advisory_unlock" in query:
                    return Cursor({"pg_advisory_unlock": True})
                raise AssertionError(query)

        args = SimpleNamespace(
            dsn="postgresql://test",
            extraction_version="source-unit-v3",
            rollout_policy_version="",
            reprocess_import_id="",
            limit=1,
            gateway="127.0.0.1:9001",
            config_release_id="config-release",
            created_by="worker",
            model_id="deepseek-v4-pro",
        )
        selection = SimpleNamespace(
            policy_version="policy-active",
            extraction_version="source-unit-v3",
            rollout_role="CONTROL",
            batch_concurrency=4,
            model_id="other-model",
            extraction_skill_sha256="a" * 64,
            prompt_version="v5",
            schema_version="v1",
            unitization_version="source-units-v5",
            hard_cue_inventory_version="hard-cues-v1",
            prefilter_mode="DISABLED",
        )
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_optional_worker_policy",
                return_value=selection,
            ),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "RULE_EXTRACTION_POLICY_MODEL_MISMATCH",
            ):
                MODULE.process_pending_once(args)

    def test_batch_rejects_policy_skill_mismatch(self) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一条 学校地址\n学校地址为长沙市。",
        }
        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "chunk_text",
                return_value=["第一条 学校地址"],
            ),
            patch.object(
                MODULE,
                "extraction_chunks",
                return_value=[{"chunk_id": "chunk-1"}],
            ),
            patch.object(
                MODULE,
                "parsed_charter_snapshot_sha256",
                return_value="d" * 64,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="实际抽取 Skill",
            ),
            patch.object(MODULE, "mark_failed"),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "RULE_EXTRACTION_POLICY_SKILL_MISMATCH",
            ):
                MODULE.process_charter_batch(
                    "postgresql://test",
                    [item],
                    stub=object(),
                    config_release_id="config-release",
                    created_by="worker",
                    model_id="deepseek-v4-pro",
                    extraction_version="source-unit-v3",
                    expected_extraction_skill_sha256="e" * 64,
                )

    def test_source_unit_infrastructure_failure_remains_retryable(
        self,
    ) -> None:
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def commit(self):
                return None

        class FakeExtractor:
            def extract(self, _request):
                return SimpleNamespace(
                    interrupted=False,
                    failure=SimpleNamespace(
                        code="RULE_MODEL_UNAVAILABLE",
                        message="provider unavailable",
                        cause=MODULE.RuleModelUnavailable(
                            "provider unavailable"
                        ),
                    ),
                )

        item = {
            "import_id": "charter_import_aaaaaaaaaaaaaaaa",
            "item_index": 0,
            "revision_id": "00000000-0000-0000-0000-000000000001",
            "text_content": "第一章 总则\n第一条 学校地址为长沙市。",
        }
        selected = SimpleNamespace(
            extraction_version="source-unit-v3",
            extractor=FakeExtractor(),
        )
        progress_reporter = Mock()
        mark_failed = Mock()
        finish_run = Mock()
        complete_batch = Mock()

        with (
            patch.object(
                MODULE.psycopg,
                "connect",
                return_value=FakeConnection(),
            ),
            patch.object(
                MODULE,
                "resolve_extraction_version",
                return_value=selected,
            ),
            patch.object(
                MODULE,
                "load_profile_fields",
                return_value={"field": {"value_type": "STRING"}},
            ),
            patch.object(
                MODULE,
                "load_published_extraction_skill",
                return_value="规则抽取 Skill v1",
            ),
            patch.object(
                MODULE,
                "_province_adapter_for_prepared",
                return_value=(None, ""),
            ),
            patch.object(
                MODULE,
                "load_candidate_plan",
                return_value=([], ""),
            ),
            patch.object(
                MODULE,
                "find_resumable_extraction_batch",
                return_value=(
                    "existing-batch",
                    "existing-session",
                    "existing-run",
                ),
            ),
            patch.object(MODULE, "create_batch"),
            patch.object(
                MODULE,
                "PostgresRuleExtractionProgressReporter",
                return_value=progress_reporter,
            ),
            patch.object(MODULE, "mark_failed", mark_failed),
            patch.object(MODULE, "finish_internal_run", finish_run),
            patch.object(
                MODULE,
                "complete_extraction_batch",
                complete_batch,
            ),
        ):
            result = MODULE.process_charter_batch(
                "postgresql://test",
                [item],
                stub=object(),
                config_release_id="config-release",
                created_by="worker",
                model_id="deepseek-v4-pro",
                extraction_version="source-unit-v3",
                rollout_policy_version="policy-v1",
            )

        self.assertTrue(result["retryable_failure"])
        self.assertEqual(
            result["rule_extraction_batch_id"],
            "existing-batch",
        )
        self.assertEqual(
            result["failures"][0]["code"],
            "RULE_MODEL_UNAVAILABLE",
        )
        self.assertTrue(result["failures"][0]["retryable"])
        progress_reporter.record_infrastructure_failure.assert_called_once_with(
            batch_id="existing-batch",
            failure_code="RULE_MODEL_UNAVAILABLE",
            failure_message="provider unavailable",
        )
        mark_failed.assert_not_called()
        finish_run.assert_not_called()
        complete_batch.assert_not_called()

    def test_worker_skips_followup_jobs_after_stop_request(self) -> None:
        args = SimpleNamespace(
            gateway="127.0.0.1:9001",
            reprocess_import_id="",
            limit=0,
            dsn="postgresql://test",
        )
        stop_event = threading.Event()
        stop_event.set()
        pending = Mock(
            return_value={
                "processed": 0,
                "results": [],
                "failures": [],
                "interrupted": True,
            }
        )
        projection = Mock(
            side_effect=AssertionError("projection must not start")
        )
        reextraction = Mock(
            side_effect=AssertionError("reextraction must not start")
        )
        with (
            patch.object(
                MODULE,
                "process_pending_once",
                pending,
            ),
            patch.object(
                MODULE,
                "process_charter_rule_projection_jobs_once",
                projection,
            ),
            patch.object(
                MODULE,
                "process_reextraction_jobs_once",
                reextraction,
            ),
        ):
            result = MODULE.process_worker_once(
                args,
                stop_event=stop_event,
            )

        self.assertTrue(result["interrupted"])
        pending.assert_called_once()
        self.assertIs(
            pending.call_args.kwargs["stop_event"],
            stop_event,
        )
        projection.assert_not_called()
        reextraction.assert_not_called()


if __name__ == "__main__":
    unittest.main()
