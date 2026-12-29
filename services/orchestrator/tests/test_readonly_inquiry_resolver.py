"""受控只读查询统一裁决模块的外部行为测试。"""
from __future__ import annotations

from types import SimpleNamespace
import unittest


class ReadonlyInquiryResolverTests(unittest.TestCase):
    def _context(self, **overrides):
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlySchool,
            ReadonlyScopeOption,
            TrustedReadonlyContext,
        )

        values = {
            "principal_id": "principal-readonly",
            "session_id": None,
            "release_id": "rel-readonly",
            "supported_application_year": 2025,
            "supported_provinces": ("湖南",),
            "supported_categories": ("物理类", "历史类", "不限"),
            "supported_batches": ("本科批", "不限"),
            "schools": (
                ReadonlySchool(
                    school_id="30",
                    name="北京工业大学",
                    aliases=("北工大",),
                ),
                ReadonlySchool(
                    school_id="1001",
                    name="湖南测试大学",
                ),
            ),
            "policy_scope_options_by_school": {
                "30": (
                    ReadonlyScopeOption(
                        province="湖南",
                        category="不限",
                        batch="不限",
                    ),
                ),
            },
        }
        values.update(overrides)
        return TrustedReadonlyContext(**values)

    def test_policy_query_with_school_and_year_resolves_without_report_tools(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学 203 专业组有哪些资格限制？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="readonly-policy-resolve",
            ),
            self._context(),
        )

        self.assertEqual(resolution.effective_mode, "POLICY_QA")
        self.assertTrue(resolution.policy_required)
        self.assertEqual(resolution.resolved_school_id, "30")
        self.assertEqual(resolution.scope["application_year"], 2025)
        self.assertEqual(resolution.scope["province"], "湖南")
        self.assertEqual(resolution.scope["category"], "不限")
        self.assertEqual(resolution.scope["batch"], "不限")
        self.assertEqual(
            resolution.authorized_tools,
            ("search_bound_policy", "get_evidence_detail"),
        )
        self.assertIsNone(resolution.clarification)

    def test_school_wide_admission_rules_scope_is_deterministic(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些录取规则？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="school-wide-admission-rules",
            ),
            self._context(),
        )

        self.assertEqual(
            resolution.policy_scope_kind,
            "SCHOOL_WIDE_ENUMERATION",
        )
        self.assertEqual(
            resolution.policy_scope_decision_source,
            "DETERMINISTIC",
        )

    def test_school_wide_model_proposal_cannot_override_explicit_group(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学 203 专业组有哪些录取规则？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="group-scope-hard-boundary",
            ),
            self._context(
                proposed_capabilities={
                    "policy_scope_proposal": (
                        "SCHOOL_WIDE_ENUMERATION"
                    ),
                },
            ),
        )

        self.assertEqual(resolution.policy_scope_kind, "MAJOR_GROUP")
        self.assertEqual(
            resolution.policy_scope_decision_source,
            "DETERMINISTIC_OVERRIDE",
        )

    def test_school_wide_question_overrides_inherited_candidate_scope(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些录取规则？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="school-wide-overrides-context",
            ),
            self._context(
                candidate_resolution={
                    "status": "RESOLVED",
                    "candidate_ref": "candidate:1111|203",
                    "school_id": "30",
                },
                proposed_capabilities={
                    "policy_scope_proposal": "MAJOR_GROUP",
                },
            ),
        )

        self.assertEqual(
            resolution.policy_scope_kind,
            "SCHOOL_WIDE_ENUMERATION",
        )
        self.assertEqual(
            resolution.policy_scope_decision_source,
            "DETERMINISTIC_OVERRIDE",
        )

    def test_policy_scope_boundaries_keep_targeted_and_pronoun_queries_narrow(self):
        from app.run_lifecycle.policy_scope import infer_policy_scope

        self.assertEqual(
            infer_policy_scope(
                "北京工业大学招生章程对专业录取有哪些规则？"
            ),
            ("SCHOOL_WIDE_ENUMERATION", True),
        )
        self.assertEqual(
            infer_policy_scope(
                "北京工业大学招生章程对录取体检标准有什么规定？"
            ),
            ("TARGETED_POLICY", True),
        )
        self.assertEqual(
            infer_policy_scope(
                "北京工业大学招生章程对艺术类专业有哪些录取规则？"
            ),
            ("TARGETED_POLICY", True),
        )
        self.assertEqual(
            infer_policy_scope(
                "它有哪些录取规则？",
                resolved_candidate_ref="candidate:1111|203",
            ),
            ("MAJOR_GROUP", True),
        )

    def test_model_scope_proposal_is_validated_for_ambiguous_query(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程有哪些要求？",
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                    school_ids=("30",),
                ),
                idempotency_key="ambiguous-scope-model-proposal",
            ),
            self._context(
                proposed_capabilities={
                    "policy_scope_proposal": (
                        "SCHOOL_WIDE_ENUMERATION"
                    ),
                },
            ),
        )

        self.assertEqual(
            resolution.deterministic_policy_scope,
            "UNKNOWN",
        )
        self.assertEqual(
            resolution.policy_scope_kind,
            "SCHOOL_WIDE_ENUMERATION",
        )
        self.assertEqual(
            resolution.policy_scope_decision_source,
            "MODEL_PROPOSAL_VALIDATED",
        )

    def test_school_name_and_year_are_resolved_from_question_text(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                    province="",
                    application_year=None,
                    category="",
                    batch="",
                ),
                idempotency_key="readonly-text-resolve",
            ),
            self._context(),
        )

        self.assertEqual(resolution.resolved_school_id, "30")
        self.assertEqual(resolution.scope["application_year"], 2025)
        self.assertIsNone(resolution.clarification)

    def test_missing_year_creates_a_clarification_without_tools(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学招生章程对色弱有什么限制？",
                    province="",
                    application_year=None,
                    category="",
                    batch="",
                ),
                idempotency_key="readonly-missing-year",
            ),
            self._context(),
        )

        self.assertEqual(resolution.effective_mode, "POLICY_QA")
        self.assertIsNotNone(resolution.clarification)
        self.assertEqual(
            resolution.clarification["reason_code"],
            "READONLY_APPLICABLE_SCOPE_REQUIRED",
        )
        self.assertIn(
            "application_year",
            resolution.clarification["missing_fields"],
        )
        self.assertEqual(
            resolution.clarification["missing_fields"],
            ["application_year"],
        )
        self.assertEqual(resolution.authorized_tools, ())

    def test_general_policy_rules_do_not_ask_optional_scope(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
            ReadonlyScopeOption,
        )

        context = self._context(
            policy_scope_options_by_school={
                "30": (
                    ReadonlyScopeOption(
                        province="湖南",
                        category="物理类",
                        batch="本科批",
                        application_year=2025,
                    ),
                    ReadonlyScopeOption(
                        province="湖南",
                        category="历史类",
                        batch="本科批",
                        application_year=2025,
                    ),
                ),
            },
        )
        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text=(
                        "北京工业大学 2025 年招生章程"
                        "有哪些录取规则？"
                    ),
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                ),
                idempotency_key="readonly-general-rules",
            ),
            context,
        )

        self.assertIsNone(resolution.clarification)
        self.assertEqual(resolution.scope["province"], "湖南")
        self.assertEqual(resolution.scope["category"], "不限")
        self.assertEqual(resolution.scope["batch"], "本科批")
        self.assertEqual(
            resolution.authorized_tools,
            ("search_bound_policy", "get_evidence_detail"),
        )

    def test_multiple_provinces_ask_only_the_missing_province(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
            ReadonlyScopeOption,
        )

        context = self._context(
            supported_provinces=("湖南", "湖北"),
            policy_scope_options_by_school={
                "30": (
                    ReadonlyScopeOption(
                        province="湖南",
                        category="不限",
                        batch="本科批",
                        application_year=2025,
                    ),
                    ReadonlyScopeOption(
                        province="湖北",
                        category="不限",
                        batch="本科批",
                        application_year=2025,
                    ),
                ),
            },
        )
        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text=(
                        "北京工业大学 2025 年招生章程"
                        "有哪些录取规则？"
                    ),
                    province="",
                    application_year=2025,
                    category="",
                    batch="",
                ),
                idempotency_key="readonly-province-only-clarify",
            ),
            context,
        )

        self.assertIsNotNone(resolution.clarification)
        self.assertEqual(
            resolution.clarification["missing_fields"],
            ["province"],
        )
        self.assertEqual(len(resolution.clarification["options"]), 2)
        self.assertEqual(resolution.authorized_tools, ())

    def test_multiple_schools_are_not_silently_combined(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text=(
                        "北京工业大学和湖南测试大学2025年"
                        "招生章程各有什么限制？"
                    ),
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                ),
                idempotency_key="readonly-multi-school",
            ),
            self._context(),
        )

        self.assertEqual(
            resolution.clarification["reason_code"],
            "READONLY_MULTI_SUBJECT_UNSUPPORTED",
        )
        self.assertEqual(resolution.authorized_tools, ())

    def test_same_name_schools_require_disambiguation(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
            ReadonlySchool,
        )

        context = self._context(
            schools=(
                ReadonlySchool(school_id="30", name="北京工业大学"),
                ReadonlySchool(school_id="31", name="北京工业大学"),
            ),
        )
        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="北京工业大学2025年招生章程是什么？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                ),
                idempotency_key="readonly-ambiguous-school",
            ),
            context,
        )

        self.assertEqual(
            resolution.clarification["reason_code"],
            "READONLY_SCHOOL_AMBIGUOUS",
        )
        self.assertEqual(resolution.authorized_tools, ())

    def test_client_and_model_proposals_cannot_expand_policy_tools(self):
        from app.run_lifecycle import PolicyQaInput
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        command = SimpleNamespace(
            principal_id="principal-readonly",
            session_id=None,
            task_kind="POLICY_QA",
            input=PolicyQaInput(
                query_text="北京工业大学2025年招生章程对色弱有什么限制？",
                province="湖南",
                application_year=2025,
                category="不限",
                batch="不限",
                school_ids=("30",),
            ),
            idempotency_key="readonly-injected-fields",
            effective_mode="REPORT_EXPLANATION",
            authorized_tools=(
                "get_report_overview",
                "get_candidate_explanation_bundle",
            ),
            release_id="rel-client-forged",
        )
        resolution = ReadonlyInquiryResolver().resolve(
            command,
            self._context(
                proposed_capabilities={
                    "report_fact_required": True,
                    "authorized_tools": [
                        "get_report_overview",
                        "search_bound_policy",
                    ],
                    "release_id": "rel-model-forged",
                },
            ),
        )

        self.assertEqual(resolution.effective_mode, "POLICY_QA")
        self.assertEqual(
            resolution.authorized_tools,
            ("search_bound_policy", "get_evidence_detail"),
        )
        self.assertNotIn("get_report_overview", resolution.authorized_tools)
        self.assertNotIn("release_id", resolution.as_dict())

    def test_policy_keywords_force_policy_retrieval_for_report_question(self):
        from app.run_lifecycle import StructuredProfileInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="EXPLAIN_RESULT",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                ),
                idempotency_key="readonly-forced-policy",
                parent_result_version=None,
                user_message="北京工业大学203专业组为什么属于稳档，体检要求是什么？",
            ),
            self._context(
                proposed_capabilities={
                    "policy_required": False,
                },
            ),
        )

        self.assertTrue(resolution.policy_required)
        self.assertEqual(resolution.effective_mode, "MIXED_READONLY")
        self.assertIn("search_bound_policy", resolution.authorized_tools)
        self.assertIn(
            "get_candidate_explanation_bundle",
            resolution.authorized_tools,
        )

    def test_report_session_policy_only_question_routes_to_policy_qa(self):
        from app.run_lifecycle import StructuredProfileInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="EXPLAIN_RESULT",
                input=StructuredProfileInput(
                    province="湖南",
                    application_year=2025,
                    category="物理类",
                    batch="本科批",
                ),
                idempotency_key="readonly-policy-only-after-report",
                user_message="中南大学03专业组有哪些资格限制？",
            ),
            self._context(
                candidate_resolution={
                    "status": "RESOLVED",
                    "candidate_ref": "candidate:1001|03",
                    "school_id": "1001",
                    "candidate_labels": ("中南大学 03专业组",),
                },
            ),
        )

        self.assertEqual(resolution.effective_mode, "POLICY_QA")
        self.assertEqual(resolution.resolved_school_id, "1001")
        self.assertEqual(
            resolution.resolved_candidate_ref,
            "candidate:1001|03",
        )
        self.assertEqual(
            resolution.authorized_tools,
            ("search_bound_policy", "get_evidence_detail"),
        )

    def test_report_question_with_policy_requirement_is_mixed(self):
        from app.run_lifecycle import StructuredProfileInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="EXPLAIN_RESULT",
                input=StructuredProfileInput(),
                idempotency_key="readonly-mixed",
                user_message=(
                    "为什么北京工业大学203专业组属于稳档，"
                    "同时有哪些资格限制？"
                ),
            ),
            self._context(
                candidate_resolution={
                    "status": "RESOLVED",
                    "candidate_ref": "candidate:30|203",
                    "school_id": "30",
                },
            ),
        )

        self.assertEqual(resolution.effective_mode, "MIXED_READONLY")
        self.assertEqual(
            resolution.authorized_tools,
            (
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "search_bound_policy",
                "get_evidence_detail",
            ),
        )

    def test_ambiguous_candidate_returns_clarification_but_no_tools(self):
        from app.run_lifecycle import StructuredProfileInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="EXPLAIN_RESULT",
                input=StructuredProfileInput(),
                idempotency_key="readonly-ambiguous-candidate",
                user_message="这个专业组为什么属于稳档，有哪些资格限制？",
            ),
            self._context(
                candidate_resolution={
                    "status": "AMBIGUOUS",
                    "candidate_refs": (
                        "candidate:30|101",
                        "candidate:30|203",
                    ),
                    "candidate_labels": (
                        "北京工业大学 101专业组",
                        "北京工业大学 203专业组",
                    ),
                },
            ),
        )

        self.assertEqual(
            resolution.clarification["reason_code"],
            "READONLY_CANDIDATE_AMBIGUOUS",
        )
        self.assertEqual(len(resolution.clarification["options"]), 2)
        self.assertEqual(resolution.authorized_tools, ())

    def test_personal_eligibility_wording_is_detected_without_granting_tools(self):
        from app.run_lifecycle import PolicyQaInput, SubmitRunCommand
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        resolution = ReadonlyInquiryResolver().resolve(
            SubmitRunCommand(
                principal_id="principal-readonly",
                session_id=None,
                task_kind="POLICY_QA",
                input=PolicyQaInput(
                    query_text="我能不能报考北京工业大学203专业组？2025年招生章程有什么要求？",
                    province="湖南",
                    application_year=2025,
                    category="不限",
                    batch="不限",
                    school_ids=("30",),
                ),
                idempotency_key="readonly-personal-eligibility",
            ),
            self._context(),
        )

        self.assertTrue(resolution.personal_eligibility_requested)
        self.assertTrue(resolution.eligibility_guidance)
        self.assertEqual(resolution.handoff_kind, "")
        self.assertEqual(
            resolution.authorized_tools,
            ("search_bound_policy", "get_evidence_detail"),
        )

    def test_mixed_modification_handoff_is_server_decided_without_forged_actions(self):
        from app.run_lifecycle import StructuredProfileInput
        from app.run_lifecycle.readonly_inquiry import (
            ReadonlyInquiryResolver,
        )

        command = SimpleNamespace(
            principal_id="principal-readonly",
            session_id=None,
            task_kind="EXPLAIN_RESULT",
            input=StructuredProfileInput(),
            idempotency_key="readonly-mixed-handoff",
            parent_result_version="result-parent",
            user_message=(
                "为什么北京工业大学203专业组属于稳档，"
                "我能不能报考、有哪些资格限制，同时不要武汉？"
            ),
            effective_mode="POLICY_QA",
            handoff_kind="HANDOFF_CLIENT_FORGED",
            handoff_id="forged-handoff",
            suggested_actions=[
                {
                    "kind": "HANDOFF_REVISE_PLAN",
                    "handoff_id": "forged-handoff",
                }
            ],
        )
        resolution = ReadonlyInquiryResolver().resolve(
            command,
            self._context(
                candidate_resolution={
                    "status": "RESOLVED",
                    "candidate_ref": "candidate:30|203",
                    "school_id": "30",
                },
                proposed_capabilities={
                    "handoff_kind": "HANDOFF_MODEL_FORGED",
                    "handoff_id": "model-forged",
                    "profile_patch": {"excluded_cities": ["武汉"]},
                },
            ),
        )

        self.assertEqual(resolution.effective_mode, "MIXED_READONLY")
        self.assertEqual(
            resolution.handoff_kind,
            "HANDOFF_REVISE_PLAN",
        )
        self.assertTrue(resolution.eligibility_guidance)
        self.assertEqual(
            resolution.authorized_tools,
            (
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "search_bound_policy",
                "get_evidence_detail",
            ),
        )
        as_dict = resolution.as_dict()
        self.assertNotIn("handoff_id", as_dict)
        self.assertEqual(
            as_dict["handoff_kind"],
            "HANDOFF_REVISE_PLAN",
        )


if __name__ == "__main__":
    unittest.main()
