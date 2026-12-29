"""受控只读信息查询的统一裁决模块。

这里只做确定性裁决：模型和客户端只能提供能力提议或候选输入，不能决定
effective_mode、release、对象身份、范围或工具授权。RunLifecycle 在写入
run.runtime_resolution 前调用本模块，并在执行前重新校验。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import re
from typing import Any
from uuid import UUID

from app.run_lifecycle.report_explain_agent import (
    question_requires_policy_evidence,
)
from app.run_lifecycle.policy_scope import (
    resolve_policy_scope_decision,
    unique_major_group,
)


READONLY_INQUIRY_SCHEMA_VERSION = 1
READONLY_INQUIRY_RESOLVER_VERSION = "readonly-inquiry-routing-v1"
READONLY_INQUIRY_ANSWER_SCHEMA_VERSION = "readonly-inquiry-answer-v1"

EFFECTIVE_MODE_REPORT_EXPLANATION = "REPORT_EXPLANATION"
EFFECTIVE_MODE_POLICY_QA = "POLICY_QA"
EFFECTIVE_MODE_MIXED_READONLY = "MIXED_READONLY"
EFFECTIVE_MODES = frozenset({
    EFFECTIVE_MODE_REPORT_EXPLANATION,
    EFFECTIVE_MODE_POLICY_QA,
    EFFECTIVE_MODE_MIXED_READONLY,
})

REPORT_EXPLANATION_TOOLS = (
    "get_report_overview",
    "get_candidate_explanation_bundle",
    "get_evidence_detail",
)
POLICY_QA_TOOLS = (
    "search_bound_policy",
    "get_evidence_detail",
)
MIXED_READONLY_TOOLS = (
    "get_report_overview",
    "get_candidate_explanation_bundle",
    "search_bound_policy",
    "get_evidence_detail",
)
AUTHORIZED_TOOLS_BY_MODE = {
    EFFECTIVE_MODE_REPORT_EXPLANATION: REPORT_EXPLANATION_TOOLS,
    EFFECTIVE_MODE_POLICY_QA: POLICY_QA_TOOLS,
    EFFECTIVE_MODE_MIXED_READONLY: MIXED_READONLY_TOOLS,
}
READONLY_TOOL_NAMES = frozenset(MIXED_READONLY_TOOLS)

_YEAR_PATTERN = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_UNIVERSITY_MENTION_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z]{2,30}(?:大学|学院)"
)
_PERSONAL_ELIGIBILITY_PATTERN = re.compile(
    r"(?:我|本人|自己).{0,10}(?:能|可以|能否|可否|是否)"
    r".{0,8}(?:报考|报读|填报|被录取)|"
    r"(?:我|本人|自己).{0,10}(?:符合|满足|具备|有).{0,8}"
    r"(?:报考|报读|录取)?(?:资格|条件)|"
    r"(?:我|本人|自己).{0,8}(?:能不能|可不可以|是否有资格)"
)
_MODIFICATION_PATTERN = re.compile(
    r"(?:"
    r"不要(?!重复|展开|解释|输出|写|显示|说明|添加|包含|出现|"
    r"给出|使用|带|前缀|免责声明|套话|模板|废话|具体|计算|"
    r"公式|权重|概率|列|讲|透露|提供)|"
    r"排除|去掉|删除|筛掉|过滤掉|只看|只想|只要|仅限|"
    r"改成|换成|再加|增加|减少|不想报|不报|不想去|不想学)"
)
_REPORT_FACT_PATTERN = re.compile(
    r"(?:为什么|为何|怎么|如何|解释|依据).{0,20}"
    r"(?:排序|排名|概率|分档|档位|档|可信度|风险|推荐)|"
    r"为什么.{0,20}排在|"
    r"排序|排名|概率|分档|档位|冲档|稳档|保档|冲稳保|"
    r"可信度|数据质量|待核验|未核验|数据缺口|"
    r"录取风险|历史(?:录取)?数据|往年录取|招生计划|计划数|"
    r"包含哪些专业|有哪些专业|包含哪些院校|哪些院校专业组|"
    r"(?:这份|当前|这个)(?:方案|报告)"
)


class ReadonlyInquiryError(Exception):
    """只读裁决的稳定失败原因。"""

    def __init__(self, reason: str, message: str | None = None) -> None:
        self.reason = reason
        super().__init__(message or reason)


@dataclass(frozen=True, slots=True)
class ReadonlySchool:
    school_id: str
    name: str
    aliases: tuple[str, ...] = ()
    university_code: str = ""


@dataclass(frozen=True, slots=True)
class ReadonlyScopeOption:
    province: str
    category: str
    batch: str
    application_year: int | None = None


@dataclass(frozen=True, slots=True)
class TrustedReadonlyContext:
    principal_id: str
    session_id: UUID | None
    release_id: str
    supported_application_year: int = 2025
    supported_provinces: tuple[str, ...] = ("湖南",)
    supported_categories: tuple[str, ...] = (
        "物理类",
        "历史类",
        "不限",
    )
    supported_batches: tuple[str, ...] = ("本科批", "不限")
    schools: tuple[ReadonlySchool, ...] = ()
    policy_scope_options_by_school: Mapping[
        str,
        tuple[ReadonlyScopeOption, ...],
    ] = field(default_factory=dict)
    policy_scope_default_by_school: Mapping[
        str,
        ReadonlyScopeOption,
    ] = field(default_factory=dict)
    budget_available: bool = True
    cancelled: bool = False
    parent_result_version: str = ""
    candidate_resolution: Mapping[str, Any] = field(
        default_factory=dict
    )
    conversation_context: Mapping[str, Any] = field(default_factory=dict)
    proposed_capabilities: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReadonlyInquiryResolution:
    schema_version: int
    resolver_version: str
    effective_mode: str
    policy_required: bool
    personal_eligibility_requested: bool
    modification_requested: bool
    parent_result_version: str
    resolved_candidate_ref: str
    resolved_school_id: str
    scope: Mapping[str, Any]
    clarification: dict[str, Any] | None
    handoff_kind: str
    eligibility_guidance: bool
    authorized_tools: tuple[str, ...]
    decision_source: str
    deterministic_policy_scope: str = ""
    model_policy_scope_proposal: str = ""
    policy_scope_kind: str = ""
    policy_scope_decision_source: str = ""
    resolved_university_code: str = ""
    resolved_university_name: str = ""
    resolved_major_group: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "resolver_version": self.resolver_version,
            "effective_mode": self.effective_mode,
            "policy_required": self.policy_required,
            "personal_eligibility_requested": (
                self.personal_eligibility_requested
            ),
            "modification_requested": self.modification_requested,
            "parent_result_version": self.parent_result_version,
            "resolved_candidate_ref": self.resolved_candidate_ref,
            "resolved_school_id": self.resolved_school_id,
            "scope": dict(self.scope),
            "clarification": (
                dict(self.clarification)
                if self.clarification is not None
                else None
            ),
            "handoff_kind": self.handoff_kind,
            "eligibility_guidance": self.eligibility_guidance,
            "authorized_tools": list(self.authorized_tools),
            "decision_source": self.decision_source,
            "deterministic_policy_scope": (
                self.deterministic_policy_scope
            ),
            "model_policy_scope_proposal": (
                self.model_policy_scope_proposal
            ),
            "policy_scope_kind": self.policy_scope_kind,
            "policy_scope_decision_source": (
                self.policy_scope_decision_source
            ),
            "resolved_university_code": (
                self.resolved_university_code
            ),
            "resolved_university_name": (
                self.resolved_university_name
            ),
            "resolved_major_group": self.resolved_major_group,
        }

    @classmethod
    def from_dict(
        cls,
        payload: Mapping[str, Any],
    ) -> "ReadonlyInquiryResolution":
        tools = payload.get("authorized_tools")
        if not isinstance(tools, Sequence) or isinstance(
            tools,
            (str, bytes, bytearray),
        ):
            tools = ()
        scope = payload.get("scope")
        clarification = payload.get("clarification")
        return cls(
            schema_version=int(payload.get("schema_version") or 0),
            resolver_version=str(payload.get("resolver_version") or ""),
            effective_mode=str(payload.get("effective_mode") or ""),
            policy_required=bool(payload.get("policy_required")),
            personal_eligibility_requested=bool(
                payload.get("personal_eligibility_requested")
            ),
            modification_requested=bool(
                payload.get("modification_requested")
            ),
            parent_result_version=str(
                payload.get("parent_result_version") or ""
            ),
            resolved_candidate_ref=str(
                payload.get("resolved_candidate_ref") or ""
            ),
            resolved_school_id=str(
                payload.get("resolved_school_id") or ""
            ),
            scope=dict(scope) if isinstance(scope, Mapping) else {},
            clarification=(
                dict(clarification)
                if isinstance(clarification, Mapping)
                else None
            ),
            handoff_kind=str(payload.get("handoff_kind") or ""),
            eligibility_guidance=bool(
                payload.get("eligibility_guidance")
            ),
            authorized_tools=tuple(
                str(item)
                for item in tools
                if isinstance(item, str) and item
            ),
            decision_source=str(payload.get("decision_source") or ""),
            deterministic_policy_scope=str(
                payload.get("deterministic_policy_scope")
                or ""
            ),
            model_policy_scope_proposal=str(
                payload.get("model_policy_scope_proposal")
                or ""
            ),
            policy_scope_kind=str(
                payload.get("policy_scope_kind") or ""
            ),
            policy_scope_decision_source=str(
                payload.get("policy_scope_decision_source")
                or ""
            ),
            resolved_university_code=str(
                payload.get("resolved_university_code") or ""
            ),
            resolved_university_name=str(
                payload.get("resolved_university_name") or ""
            ),
            resolved_major_group=str(
                payload.get("resolved_major_group") or ""
            ),
        )


class ReadonlyInquiryResolver:
    """模式、范围、对象与工具的唯一确定性裁决入口。"""

    def resolve(
        self,
        command: Any,
        context: TrustedReadonlyContext,
    ) -> ReadonlyInquiryResolution:
        if not isinstance(context, TrustedReadonlyContext):
            raise TypeError("context must be TrustedReadonlyContext")
        if context.cancelled:
            raise ReadonlyInquiryError("RUN_CANCELLED")
        if not context.budget_available:
            raise ReadonlyInquiryError("BUDGET_EXHAUSTED")

        task_kind = str(_read(command, "task_kind") or "").strip()
        input_value = _read(command, "input")
        query_text = _query_text(command, input_value)
        cleaned_query = str(query_text or "").strip()
        if not cleaned_query or len(cleaned_query) > 500:
            raise ReadonlyInquiryError("READONLY_QUERY_INVALID")

        policy_required = (
            task_kind == "POLICY_QA"
            or question_requires_policy_evidence(cleaned_query)
        )
        report_fact_required = question_requires_report_facts(
            cleaned_query
        )
        proposals = context.proposed_capabilities
        model_used = False
        if isinstance(proposals, Mapping):
            if proposals.get("policy_required") is True:
                policy_required = True
                model_used = True
            if (
                proposals.get("report_fact_required") is True
                and task_kind != "POLICY_QA"
            ):
                report_fact_required = True
                model_used = True

        if task_kind == "POLICY_QA":
            effective_mode = EFFECTIVE_MODE_POLICY_QA
            policy_required = True
            report_fact_required = False
        else:
            if (
                task_kind == "EXPLAIN_RESULT"
                and not policy_required
                and not report_fact_required
            ):
                report_fact_required = True
            if policy_required and not report_fact_required:
                effective_mode = EFFECTIVE_MODE_POLICY_QA
            elif policy_required and report_fact_required:
                effective_mode = EFFECTIVE_MODE_MIXED_READONLY
            else:
                effective_mode = EFFECTIVE_MODE_REPORT_EXPLANATION

        personal_eligibility = (
            _PERSONAL_ELIGIBILITY_PATTERN.search(cleaned_query) is not None
        )
        modification_requested = (
            _MODIFICATION_PATTERN.search(cleaned_query) is not None
        )
        parent_result_version = (
            str(_read(command, "parent_result_version") or "").strip()
            or context.parent_result_version
        )

        resolved_school_id = ""
        resolved_candidate_ref = ""
        raw_scope_year = _read(input_value, "application_year")
        try:
            base_year = int(raw_scope_year or 0)
        except (TypeError, ValueError):
            base_year = 0
        scope: dict[str, Any] = {
            "application_year": base_year,
            "province": str(
                _read(input_value, "province") or ""
            ).strip(),
            "category": str(
                _read(input_value, "category") or ""
            ).strip(),
            "batch": str(
                _read(input_value, "batch") or ""
            ).strip(),
        }
        clarification: dict[str, Any] | None = None
        candidate_resolution = (
            dict(context.candidate_resolution)
            if isinstance(context.candidate_resolution, Mapping)
            else {}
        )
        candidate_status = str(
            candidate_resolution.get("status") or ""
        ).upper()
        if candidate_status == "RESOLVED":
            resolved_candidate_ref = str(
                candidate_resolution.get("candidate_ref") or ""
            )
            resolved_school_id = str(
                candidate_resolution.get("school_id") or ""
            )
        elif candidate_status == "NOT_REQUIRED":
            resolved_school_id = str(
                candidate_resolution.get("school_id") or ""
            )
        elif candidate_status in {
            "AMBIGUOUS",
            "NOT_FOUND",
            "CONTEXT_UNRESOLVED",
        }:
            clarification = _candidate_clarification(
                candidate_resolution
            )

        if (
            clarification is None
            and effective_mode == EFFECTIVE_MODE_POLICY_QA
        ):
            (
                resolved_school_id,
                scope,
                clarification,
            ) = self._resolve_policy_scope(
                command=command,
                input_value=input_value,
                query_text=cleaned_query,
                context=context,
                preferred_school_id=resolved_school_id,
            )

        resolved_university_code = ""
        resolved_university_name = ""
        resolved_major_group = ""
        if resolved_candidate_ref.startswith("candidate:"):
            raw_identity = resolved_candidate_ref[len("candidate:"):]
            raw_code, separator, raw_group = raw_identity.partition("|")
            if separator:
                resolved_university_code = raw_code.strip()
                resolved_major_group = raw_group.strip()
        if resolved_school_id:
            school = next(
                (
                    item
                    for item in context.schools
                    if item.school_id == resolved_school_id
                ),
                None,
            )
            if school is not None:
                resolved_university_name = school.name
                if not resolved_university_code:
                    resolved_university_code = (
                        school.university_code
                    )
        if (
            not resolved_major_group
            and effective_mode == EFFECTIVE_MODE_POLICY_QA
        ):
            resolved_major_group = unique_major_group(
                cleaned_query
            )

        model_scope_proposal = ""
        if isinstance(proposals, Mapping):
            model_scope_proposal = (
                proposals.get("policy_scope_proposal")
                or proposals.get("policy_scope")
                or ""
            )
        scope_decision = resolve_policy_scope_decision(
            cleaned_query,
            resolved_candidate_ref=resolved_candidate_ref,
            model_proposal=model_scope_proposal,
        )
        if (
            scope_decision.decision_source
            == "MODEL_PROPOSAL_VALIDATED"
        ):
            model_used = True

        tools: tuple[str, ...] = ()
        if clarification is None:
            tools = AUTHORIZED_TOOLS_BY_MODE[effective_mode]
            if task_kind == "POLICY_QA":
                tools = tuple(
                    item
                    for item in tools
                    if item in POLICY_QA_TOOLS
                )

        source = (
            "DETERMINISTIC_AND_MODEL"
            if model_used
            else "DETERMINISTIC"
        )
        return ReadonlyInquiryResolution(
            schema_version=READONLY_INQUIRY_SCHEMA_VERSION,
            resolver_version=READONLY_INQUIRY_RESOLVER_VERSION,
            effective_mode=effective_mode,
            policy_required=policy_required,
            personal_eligibility_requested=personal_eligibility,
            modification_requested=modification_requested,
            parent_result_version=parent_result_version,
            resolved_candidate_ref=resolved_candidate_ref,
            resolved_school_id=resolved_school_id,
            scope=scope,
            clarification=clarification,
            handoff_kind=(
                "HANDOFF_REVISE_PLAN"
                if modification_requested
                and effective_mode
                in {
                    EFFECTIVE_MODE_REPORT_EXPLANATION,
                    EFFECTIVE_MODE_POLICY_QA,
                    EFFECTIVE_MODE_MIXED_READONLY,
                }
                else ""
            ),
            eligibility_guidance=personal_eligibility,
            authorized_tools=tools,
            decision_source=source,
            deterministic_policy_scope=(
                scope_decision.deterministic_kind
            ),
            model_policy_scope_proposal=(
                scope_decision.model_proposal
            ),
            policy_scope_kind=scope_decision.final_kind,
            policy_scope_decision_source=(
                scope_decision.decision_source
            ),
            resolved_university_code=resolved_university_code,
            resolved_university_name=resolved_university_name,
            resolved_major_group=resolved_major_group,
        )

    def _resolve_policy_scope(
        self,
        *,
        command: Any,
        input_value: Any,
        query_text: str,
        context: TrustedReadonlyContext,
        preferred_school_id: str = "",
    ) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
        raw_school_ids = _sequence(
            _read(input_value, "school_ids")
            if input_value is not None
            else _read(command, "school_ids")
        )
        school_ids = tuple(
            item.strip()
            for item in raw_school_ids
            if isinstance(item, str) and item.strip()
        )
        if preferred_school_id:
            school_id = preferred_school_id
            school_clarification = None
        else:
            school_id, school_clarification = _resolve_school(
                school_ids=school_ids,
                query_text=query_text,
                context=context,
            )

        raw_year = _read(input_value, "application_year")
        year_clarification: dict[str, Any] | None = None
        parsed_years = tuple(
            sorted({
                int(match.group(1))
                for match in _YEAR_PATTERN.finditer(query_text)
            })
        )
        if raw_year not in (None, "", 0, "0"):
            try:
                application_year = int(raw_year)
            except (TypeError, ValueError) as exc:
                raise ReadonlyInquiryError(
                    "READONLY_QUERY_INVALID"
                ) from exc
        elif len(parsed_years) == 1:
            application_year = parsed_years[0]
        else:
            application_year = 0

        if application_year:
            if application_year != context.supported_application_year:
                raise ReadonlyInquiryError(
                    "APPLICATION_YEAR_UNSUPPORTED"
                )
        else:
            missing = ["application_year"]
            options = [
                {
                    "option_id": _opaque_option_id(
                        "year",
                        str(year),
                    ),
                    "label": f"{year} 年",
                }
                for year in parsed_years
            ]
            year_clarification = _clarification(
                reason_code="READONLY_APPLICABLE_SCOPE_REQUIRED",
                missing_fields=missing,
                options=options,
            )

        raw_province = str(
            _read(input_value, "province") or ""
        ).strip()
        raw_category = str(
            _read(input_value, "category") or ""
        ).strip()
        raw_batch = str(_read(input_value, "batch") or "").strip()
        _validate_optional_scope_value(
            raw_province,
            context.supported_provinces,
            "province",
        )
        _validate_optional_scope_value(
            raw_category,
            context.supported_categories,
            "category",
        )
        _validate_optional_scope_value(
            raw_batch,
            context.supported_batches,
            "batch",
        )

        scope = {
            "application_year": application_year or 0,
            "province": raw_province,
            "category": raw_category,
            "batch": raw_batch,
        }

        if school_clarification is not None:
            return school_id, scope, school_clarification
        if year_clarification is not None:
            return school_id, scope, year_clarification

        candidates = _scope_candidates(
            school_id=school_id,
            application_year=application_year,
            scope=scope,
            context=context,
        )
        if len(candidates) == 1:
            chosen = candidates[0]
            scope.update({
                "province": chosen.province,
                "category": chosen.category,
                "batch": chosen.batch,
            })
            return school_id, scope, None

        if candidates:
            if not scope["province"]:
                provinces = tuple(
                    dict.fromkeys(
                        item.province
                        for item in candidates
                        if item.province
                    )
                )
                if len(provinces) == 1:
                    scope["province"] = provinces[0]
                elif len(provinces) > 1:
                    return (
                        school_id,
                        scope,
                        _clarification(
                            reason_code=(
                                "READONLY_APPLICABLE_SCOPE_REQUIRED"
                            ),
                            missing_fields=["province"],
                            options=[
                                {
                                    "option_id": _opaque_option_id(
                                        "province",
                                        province,
                                    ),
                                    "label": province,
                                }
                                for province in provinces
                            ],
                        ),
                    )
            applicable = [
                item
                for item in candidates
                if (
                    not scope["province"]
                    or item.province == scope["province"]
                )
            ]
            if not scope["category"]:
                categories = {
                    item.category
                    for item in applicable
                    if item.category
                }
                scope["category"] = (
                    next(iter(categories))
                    if len(categories) == 1
                    else "不限"
                )
            if not scope["batch"]:
                batches = {
                    item.batch
                    for item in applicable
                    if item.batch
                }
                scope["batch"] = (
                    next(iter(batches))
                    if len(batches) == 1
                    else "不限"
                )
            return school_id, scope, None

        # 没有可命中的适用域候选时，不再把省/科类/批次当成用户必须补的
        # 字段。单一支持的省份可安全解析；科类和批次使用“全部”范围检索，
        # 由检索层按 applicability 过滤，并避免为通用章程规则制造追问。
        if not scope["province"] and len(context.supported_provinces) == 1:
            scope["province"] = context.supported_provinces[0]
        if not scope["category"]:
            scope["category"] = "不限"
        if not scope["batch"]:
            scope["batch"] = "不限"
        return school_id, scope, None


def _resolve_school(
    *,
    school_ids: tuple[str, ...],
    query_text: str,
    context: TrustedReadonlyContext,
) -> tuple[str, dict[str, Any] | None]:
    if len(school_ids) > 1:
        return (
            "",
            _clarification(
                reason_code="READONLY_MULTI_SUBJECT_UNSUPPORTED",
                missing_fields=["school"],
                options=_school_options(
                    [
                        school
                        for school in context.schools
                        if school.school_id in school_ids
                    ]
                ),
            ),
        )
    if len(school_ids) == 1:
        requested = school_ids[0]
        by_id = [
            school
            for school in context.schools
            if school.school_id == requested
        ]
        if not context.schools:
            return requested, None
        if len(by_id) == 1:
            return by_id[0].school_id, None
        return (
            "",
            _clarification(
                reason_code="READONLY_SCHOOL_NOT_FOUND",
                missing_fields=["school"],
                options=[],
            ),
        )

    matches = _school_mentions(query_text, context.schools)
    unique_ids = {school.school_id for school, _ in matches}
    if len(unique_ids) == 1:
        return next(iter(unique_ids)), None
    if len(unique_ids) > 1:
        matched_names = {
            school.name.strip().casefold()
            for school, _ in matches
        }
        reason_code = (
            "READONLY_SCHOOL_AMBIGUOUS"
            if len(matched_names) == 1
            else "READONLY_MULTI_SUBJECT_UNSUPPORTED"
        )
        return (
            "",
            _clarification(
                reason_code=reason_code,
                missing_fields=["school"],
                options=_school_options(
                    [school for school, _ in matches]
                ),
            ),
        )

    raw_mentions = tuple(
        dict.fromkeys(
            match.group(0)
            for match in _UNIVERSITY_MENTION_PATTERN.finditer(query_text)
            if match.group(0) not in {"这所大学", "这个大学"}
        )
    )
    if raw_mentions:
        return (
            "",
            _clarification(
                reason_code="READONLY_SCHOOL_NOT_FOUND",
                missing_fields=["school"],
                options=[],
            ),
        )
    return (
        "",
        _clarification(
            reason_code="READONLY_APPLICABLE_SCOPE_REQUIRED",
            missing_fields=["school"],
            options=[],
        ),
    )


def _school_mentions(
    query_text: str,
    schools: Sequence[ReadonlySchool],
) -> list[tuple[ReadonlySchool, str]]:
    folded = query_text.casefold()
    matched: list[tuple[ReadonlySchool, str]] = []
    for school in schools:
        tokens = [
            school.name,
            *school.aliases,
        ]
        hits = [
            token.strip()
            for token in tokens
            if token and token.strip().casefold() in folded
        ]
        if hits:
            matched.append((
                school,
                max(hits, key=len),
            ))
    # “北京工业大学” is a prefix of a longer school name. When the longer
    # identity was mentioned, do not also treat the shorter prefix as another
    # school.
    kept: list[tuple[ReadonlySchool, str]] = []
    for school, token in matched:
        folded_token = token.casefold()
        if any(
            other_token.casefold() != folded_token
            and folded_token in other_token.casefold()
            for _, other_token in matched
        ):
            continue
        kept.append((school, token))
    return kept


def _scope_candidates(
    *,
    school_id: str,
    application_year: int,
    scope: Mapping[str, str],
    context: TrustedReadonlyContext,
) -> tuple[ReadonlyScopeOption, ...]:
    raw = list(
        context.policy_scope_options_by_school.get(school_id, ())
    )
    default = context.policy_scope_default_by_school.get(school_id)
    if default is not None:
        raw.append(default)
    unique: list[ReadonlyScopeOption] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw:
        if (
            item.application_year is not None
            and item.application_year != application_year
        ):
            continue
        if (
            scope.get("province")
            and item.province != scope["province"]
        ):
            continue
        if (
            scope.get("category")
            and item.category != scope["category"]
        ):
            continue
        if scope.get("batch") and item.batch != scope["batch"]:
            continue
        key = (item.province, item.category, item.batch)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return tuple(unique)


def _validate_optional_scope_value(
    value: str,
    supported: Sequence[str],
    field_name: str,
) -> None:
    if value and value not in set(supported):
        raise ReadonlyInquiryError(
            "RETRIEVAL_SCOPE_INVALID",
            f"{field_name} is not supported",
        )


def _school_options(
    schools: Sequence[ReadonlySchool],
) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for school in schools:
        key = (school.school_id, school.name)
        if key in seen:
            continue
        seen.add(key)
        label = school.name
        if school.university_code:
            label = f"{label}（院校代码 {school.university_code}）"
        options.append({
            "option_id": _opaque_option_id(
                "school",
                f"{school.school_id}|{school.name}",
            ),
            "label": label,
        })
    return options


def _candidate_clarification(
    candidate_resolution: Mapping[str, Any],
) -> dict[str, Any]:
    raw_refs = candidate_resolution.get("candidate_refs")
    raw_labels = candidate_resolution.get("candidate_labels")
    refs = list(_sequence(raw_refs))
    labels = list(_sequence(raw_labels))
    options: list[dict[str, str]] = []
    for index, ref in enumerate(refs):
        ref_text = str(ref or "").strip()
        label = (
            str(labels[index]).strip()
            if index < len(labels)
            else ""
        )
        if not ref_text or not label:
            continue
        options.append({
            "option_id": _opaque_option_id(
                "candidate",
                ref_text,
            ),
            "label": label,
        })
    return _clarification(
        reason_code="READONLY_CANDIDATE_AMBIGUOUS",
        missing_fields=["candidate"],
        options=options,
    )


def _clarification(
    *,
    reason_code: str,
    missing_fields: Sequence[str],
    options: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    return {
        "schema_version": READONLY_INQUIRY_SCHEMA_VERSION,
        "reason_code": reason_code,
        "question_key": "readonly-inquiry:clarify",
        "missing_fields": list(dict.fromkeys(missing_fields)),
        "options": [dict(item) for item in options],
    }


def _opaque_option_id(kind: str, signature: str) -> str:
    digest = hashlib.sha256(
        f"readonly-inquiry-v1|{kind}|{signature}".encode("utf-8")
    ).hexdigest()[:16]
    return f"opt_{digest}"


def _read(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _sequence(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return tuple(value)
    return (value,)


def _query_text(command: Any, input_value: Any) -> str:
    query = _read(input_value, "query_text")
    if isinstance(query, str) and query.strip():
        return query
    for source in (
        command,
        input_value,
    ):
        for key in ("user_message", "message_text", "text"):
            value = _read(source, key)
            if isinstance(value, str) and value.strip():
                return value
    return ""


def question_requires_report_facts(question: str) -> bool:
    """确定性识别问题是否必须读取冻结报告事实。"""

    return _REPORT_FACT_PATTERN.search(str(question or "")) is not None
