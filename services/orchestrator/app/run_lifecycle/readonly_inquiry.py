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
    r"(?:不要|排除|去掉|删除|筛掉|过滤掉|只看|只想|只要|仅限|"
    r"改成|换成|再加|增加|减少|不想报|不报|不想去|不想学)"
)
_POLICY_OPTIONAL_SCOPE_FIELDS = ("province", "category", "batch")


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

        deterministic_policy = (
            task_kind == "POLICY_QA"
            or question_requires_policy_evidence(cleaned_query)
        )
        report_fact_required = task_kind == "EXPLAIN_RESULT"
        proposals = context.proposed_capabilities
        model_used = False
        if isinstance(proposals, Mapping):
            if proposals.get("policy_required") is True:
                deterministic_policy = True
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
        elif task_kind == "EXPLAIN_RESULT":
            policy_required = deterministic_policy
            effective_mode = (
                EFFECTIVE_MODE_MIXED_READONLY
                if policy_required
                else EFFECTIVE_MODE_REPORT_EXPLANATION
            )
        elif deterministic_policy:
            effective_mode = EFFECTIVE_MODE_POLICY_QA
            policy_required = True
            report_fact_required = False
        else:
            effective_mode = EFFECTIVE_MODE_REPORT_EXPLANATION
            policy_required = False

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
        scope: dict[str, Any] = {
            "application_year": 0,
            "province": "",
            "category": "",
            "batch": "",
        }
        clarification: dict[str, Any] | None = None

        if task_kind == "POLICY_QA":
            (
                resolved_school_id,
                scope,
                clarification,
            ) = self._resolve_policy_scope(
                command=command,
                input_value=input_value,
                query_text=cleaned_query,
                context=context,
            )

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
            resolved_candidate_ref="",
            resolved_school_id=resolved_school_id,
            scope=scope,
            clarification=clarification,
            handoff_kind="",
            eligibility_guidance=False,
            authorized_tools=tools,
            decision_source=source,
        )

    def _resolve_policy_scope(
        self,
        *,
        command: Any,
        input_value: Any,
        query_text: str,
        context: TrustedReadonlyContext,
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

        missing_scope = [
            key
            for key in _POLICY_OPTIONAL_SCOPE_FIELDS
            if not scope[key]
        ]
        if not missing_scope:
            return school_id, scope, None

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

        options = [
            {
                "option_id": _opaque_option_id(
                    "scope",
                    f"{item.province}|{item.category}|{item.batch}",
                ),
                "label": (
                    f"{item.province} · {item.category} · {item.batch}"
                ),
            }
            for item in candidates
        ]
        return (
            school_id,
            scope,
            _clarification(
                reason_code="READONLY_APPLICABLE_SCOPE_REQUIRED",
                missing_fields=missing_scope,
                options=options,
            ),
        )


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
