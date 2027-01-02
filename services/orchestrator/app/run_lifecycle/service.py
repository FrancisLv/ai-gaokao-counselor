from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
import os
import re
from time import time_ns
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, AsyncIterator, Protocol
from uuid import UUID, uuid4

import grpc
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
import psycopg
from google.protobuf.json_format import MessageToDict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from api.algo.v1 import algo_pb2
from api.common.v1 import common_pb2
from app.run_lifecycle.algo import AlgoClient, grpc_error_reason
from app.run_lifecycle.agent_checkpoint import (
    AgentLeaseHeartbeat,
    FencedAgentCheckpointSaver,
    agent_lease_heartbeat,
)
from app.run_lifecycle.agent_execution import (
    AGENT_CALL_IN_PROGRESS,
    AGENT_CHECKPOINT_MISSING,
    AGENT_EXECUTION_MODE_DURABLE,
    AGENT_GRAPH_VERSION_V1,
    AGENT_STATE_SCHEMA_VERSION,
    AgentCallInProgress,
    AgentExecutionError,
    AgentExecutionRecord,
    agent_call_in_progress_delay_ms,
    agent_execution_input_sha256,
    agent_execution_input_payload,
    agent_execution_mode_for_task,
    agent_graph_name_for_task,
    sha256_json_value,
    validate_agent_execution_identity,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
)
from app.run_lifecycle.backfill import (
    BACKFILL_FIELD_SPECS,
    BACKFILL_ASK_KIND,
    build_backfill_prompt,
    collect_missing_eligibility_fields,
)
from app.run_lifecycle.consent import (
    CONSENT_DATA_CLASS,
    CONSENT_POLICY_VERSION,
    CONSENT_PURPOSE,
    redact_sensitive_profile_fields,
    require_sensitive_consent,
)
from app.run_lifecycle.conversation_intent import (
    ConversationIntentClassifier,
    ConversationIntentRequest,
)
from app.run_lifecycle.inquiry_guard import (
    INQUIRY_WRITE_GUARD_EVENT,
    detect_inquiry_write_guard,
)
from app.run_lifecycle.events import append_event
from app.run_lifecycle.intake import (
    IntakeParser, IntakeRequest, default_fields, form_required, parse_intake, validate_text,
)
from app.run_lifecycle.intake_state import issues_from_view
from app.run_lifecycle.major_catalog import MajorCatalog
from app.run_lifecycle.historical_demo import (
    load_historical_demo,
    select_historical_release,
    select_parent_demo_release,
)
from app.run_lifecycle.formal import (
    FormalPublication,
    FormalResultView,
    PublishFormalResultCommand,
    canonical_payload,
    canonical_source_package,
    formal_gate_artifact,
    formal_gate_artifact_sha256,
    payload_sha256,
    retained_package,
    verification_report_payload,
)
from app.run_lifecycle.global_health import (
    GLOBAL_HEALTH_INTERRUPT_KIND,
    GLOBAL_HEALTH_POLICY_UNAVAILABLE,
    GLOBAL_HEALTH_QUESTION_KEY,
    GLOBAL_HEALTH_QUESTION_VERSION,
    GLOBAL_HEALTH_STATE_CONFIRMED_NONE,
    GLOBAL_HEALTH_STATE_STOPPED,
    GLOBAL_HEALTH_STATE_UNCONFIRMED,
    GLOBAL_HEALTH_STOPPED_REASON,
    GlobalHealthPolicyUnavailable,
    GlobalHealthPolicyView,
    GlobalHealthPrerequisiteView,
    build_global_health_question,
    clear_global_health_state,
    global_health_content_block_reason,
    global_health_state_lock_key,
    load_active_global_health_policy,
    load_global_health_prerequisite_view,
    load_global_health_state,
    load_global_health_transition_target,
    normalize_global_health_answer,
    store_global_health_transition,
    store_global_health_state,
)
from app.run_lifecycle.macro_region import (
    MACRO_REGION_SCOPE_UNRESOLVED,
    PROVINCES,
    MacroRegionError,
    RegionCatalog,
    clarification_payload,
    detect_macro_region,
    load_region_catalog,
    mentions_macro_region,
    validate_region_answer,
)
from app.run_lifecycle.models import (
    AccountExamContext,
    AlgorithmPreviewPayload,
    AnswerFields,
    ChatMessage,
    ChatMessageInput,
    ChatSessionSummary,
    ChatSessionView,
    ConfirmRunHandoffCommand,
    ConfirmProfileAnswer,
    ConversationSubmission,
    CancelRunCommand,
    DeclineFieldsAnswer,
    EligibilityCheckTarget,
    GlobalHealthPrerequisiteAnswer,
    InterruptView,
    NaturalLanguageInput,
    NaturalLanguageAnswer,
    PolicyAnswerView,
    PolicyQaInput,
    RegionAnswer,
    ReportExplanationView,
    RejectOrEditProfileAnswer,
    ResumeRunCommand,
    ResultReference,
    RunEvent,
    RunHandoffConfirmation,
    RunLifecycleError,
    RunReceipt,
    RunView,
    SessionRunSummary,
    StructuredProfileInput,
    SubmitRunCommand,
    WishlistDraft,
    WishlistDraftReadResult,
    WishlistDeletionReceipt,
    WishlistDraftGroup,
    WishlistDraftRisk,
    WishlistDraftRiskPreview,
    WishlistHistoryReadResult,
    WishlistListReadResult,
    WishlistSummary,
)
from app.run_lifecycle.candidate_disposition import (
    build_candidate_dispositions,
    find_target_disposition,
    formal_qualification_results,
    is_missing_recommendation_question,
    missing_recommendation_projection,
    new_report_fallback_projection,
    normalize_major_group,
    qualification_failure_details,
    qualification_guidance_projection,
    qualification_status_label,
    resolve_disposition_question,
    select_pending_target_row,
    target_from_missing_question,
)
from app.run_lifecycle.eligibility_result import (
    ELIGIBILITY_RESULT_SCHEMA_VERSION,
    normalize_eligibility_result_view,
)
from app.run_lifecycle.profile import ProfileRuntime, build_profile_fields
from app.run_lifecycle.profile_graph import build_profile_graph
from app.run_lifecycle.report import (
    ReportEligibilityAdvisory,
    ReportPolicyReference,
    ReportNarrativeRequest,
    ReportNarrativeRewriteRequired,
    ReportNarrativeUnavailable,
    ReportNarrativeViolation,
    ReportNarrativeWriter,
    apply_report_fallback,
    apply_report_narrative,
    build_formal_report,
    filter_stripped_report_claims,
)
from app.run_lifecycle.release_runtime import (
    PROBABILITY_ALGORITHM_V1,
    PROBABILITY_ALGORITHM_V2,
    RELEASE_FALLBACK_ORDER_SQL,
    RUNTIME_RELEASE_SWITCH_SELECTION_SQL,
    ReleaseRuntimeConfigError,
    load_release_runtime_config,
)
from app.run_lifecycle.report_explanation import (
    build_deterministic_report_explanation,
    normalize_report_explanation_view,
)
from app.run_lifecycle.policy_answer import (
    PolicyAnswerAgent,
    normalize_policy_answer_view,
)
from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    resolve_policy_scope_decision,
)
from app.run_lifecycle.readonly_inquiry import (
    AUTHORIZED_TOOLS_BY_MODE,
    EFFECTIVE_MODE_MIXED_READONLY,
    EFFECTIVE_MODE_POLICY_QA,
    EFFECTIVE_MODE_REPORT_EXPLANATION,
    READONLY_INQUIRY_RESOLVER_VERSION,
    READONLY_INQUIRY_SCHEMA_VERSION,
    READONLY_INQUIRY_ANSWER_SCHEMA_VERSION,
    ReadonlyInquiryError,
    ReadonlyInquiryResolution,
    ReadonlyInquiryResolver,
    ReadonlySchool,
    ReadonlyScopeOption,
    TrustedReadonlyContext,
    question_requires_report_facts,
)
from app.run_lifecycle.report_explain_agent import (
    ReportExplanationAgent,
    ReportExplanationModel,
    ReportToolTrace,
    READONLY_CANDIDATE_AMBIGUOUS_COPY,
    apply_supported_followups,
    build_initial_report_followups,
    _project_readonly_explanation_payload,
    _resolve_candidate_question,
    policy_answer_observability_attributes,
    question_refers_to_previous_report_context,
    question_requires_policy_evidence,
)
from app.observability import (
    capture_run_trace_context,
    current_run_attempt_span_id,
    emit_policy_answer_span,
    mark_current_run_attempt_error,
    mark_span_error,
    mark_span_success,
    observed_span,
    observe_run_publish,
    observed_run_publish_transaction,
    record_committed_run_publish,
    run_attempt_span,
)
from app import observability_metrics as runtime_metrics
from evidence import (
    DerivedEvidenceRecomputer,
    EntailmentVerifier,
    EvidencePackage,
    QualificationCoverage,
    QualificationGroup,
    QualificationMajor,
    QualificationSummary,
    StructuredEvidenceAuthority,
    VerificationReport,
    VerificationScope,
    VerifyPackage,
)
from evidence.canonical import sha256_payload
from rag.policy_retrieval import (
    ApplicabilityScope,
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
)

ALGO_BUSINESS_ERROR_REASONS = frozenset({
    "INVALID_SUBJECTS",
    "SCORE_ABOVE_MAX",
    "SCORE_BELOW_CONTROL_LINE",
    "NO_RELIABLE_DATA",
})

DRAFT_HIGH_SLIP_RATE = 0.35
_UNSUPPORTED_ADMISSION_SCOPE_PATTERN = (
    r"(?:国家专项|地方专项|高校专项|专项计划|"
    r"艺术类|体育类|定向就业|定向培养|定向招生|定向类|"
    r"优师计划|公费师范生|教师专项计划|订单定向)"
)
_UNSUPPORTED_SPECIAL_PLAN_PATTERN = re.compile(
    r"(?:只|仅|只要|必须|限定|考虑|想报|想读|要看)"
    r".{0,12}" + _UNSUPPORTED_ADMISSION_SCOPE_PATTERN
    + r"|" + _UNSUPPORTED_ADMISSION_SCOPE_PATTERN +
    r".{0,12}(?:志愿|方案|推荐|填报|可以|能报|是否|资格|怎么|吗)"
)
_ACCEPT_REGULAR_PLAN_PATTERN = re.compile(
    r"(改看|只看|换成|改为).{0,6}普通(?:本科)?计划"
    r"|普通(?:本科)?计划(?:也可以|可以|继续)"
)
_NEGATED_SPECIAL_PLAN_PATTERN = re.compile(
    r"(不用|不需要|不要|排除|不考虑|不看|不报)"
    r".{0,8}" + _UNSUPPORTED_ADMISSION_SCOPE_PATTERN
)


def _requests_unsupported_special_plan(text: str) -> bool:
    return (
        _UNSUPPORTED_SPECIAL_PLAN_PATTERN.search(text) is not None
        and _NEGATED_SPECIAL_PLAN_PATTERN.search(text) is None
    )


def _eligibility_result_status_name(status: Any) -> str:
    try:
        status_code = int(status)
    except (TypeError, ValueError):
        return "UNKNOWN"
    return {
        algo_pb2.EligibilityResultStatus
        .ELIGIBILITY_RESULT_STATUS_COMPLETE: "COMPLETE",
        algo_pb2.EligibilityResultStatus
        .ELIGIBILITY_RESULT_STATUS_PARTIAL: "PARTIAL",
        algo_pb2.EligibilityResultStatus
        .ELIGIBILITY_RESULT_STATUS_BLOCKED: "BLOCKED",
    }.get(status_code, "UNKNOWN")


def _record_policy_answer_result_metrics(
    payload: Mapping[str, Any],
) -> None:
    attributes = policy_answer_observability_attributes(payload)
    mode = str(attributes.get("answer_mode") or "").strip()
    if not mode:
        for raw in payload.get("blocks") or ():
            if not isinstance(raw, Mapping):
                continue
            if str(raw.get("kind") or "") != "POLICY_EXPLANATION":
                continue
            candidate = str(
                raw.get("answer_mode") or ""
            ).strip().upper()
            if candidate:
                mode = candidate
                break
    if not mode:
        return
    status = str(payload.get("status") or "").strip().upper()
    runtime_metrics.record_policy_answer(mode, status)


def _require_estimate_prob_identity(
    estimate,
    source_candidates,
    release_runtime,
    *,
    report_year: int,
) -> None:
    expected_algorithm = (
        release_runtime.probability_algorithm_version
    )
    expected_parameter = (
        release_runtime.probability_parameter_version
    )
    if expected_algorithm == PROBABILITY_ALGORITHM_V1:
        allowed_versions = {"", PROBABILITY_ALGORITHM_V1}
        if (
            estimate.basis.probability_algorithm_version
            not in allowed_versions
            or estimate.basis.probability_parameter_version != ""
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "EstimateProb 返回算法版本与 release 绑定不一致",
            )
        for item in source_candidates:
            if (
                item.prob.probability_algorithm_version
                not in allowed_versions
                or item.prob.probability_parameter_version != ""
            ):
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "候选概率版本与 release 绑定不一致",
                )
        return
    if expected_algorithm != PROBABILITY_ALGORITHM_V2:
        raise RunLifecycleError(
            "VALIDATION_FAILED",
            "release 绑定了不支持的算法版本",
        )
    parameters = release_runtime.probability_parameters
    if not isinstance(parameters, Mapping):
        raise RunLifecycleError(
            "VALIDATION_FAILED",
            "release 未绑定概率参数身份",
        )
    if (
        estimate.basis.probability_algorithm_version
        != PROBABILITY_ALGORITHM_V2
        or estimate.basis.probability_parameter_version
        != expected_parameter
    ):
        raise RunLifecycleError(
            "VALIDATION_FAILED",
            "EstimateProb 返回算法版本与 release 绑定不一致",
        )
    for item in source_candidates:
        if (
            item.prob.probability_algorithm_version
            != PROBABILITY_ALGORITHM_V2
            or item.prob.probability_parameter_version
            != expected_parameter
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "候选概率版本与 release 绑定不一致",
            )
        if not item.prob.HasField("probability_basis"):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "候选缺少概率依据",
            )
        basis = item.prob.probability_basis
        if (
            basis.window_years != parameters.get("window_years")
            or basis.min_safe_guard_years
            != parameters.get("min_safe_guard_years")
            or basis.high_confidence_years
            != parameters.get("high_confidence_years")
            or basis.report_year != report_year
            or not _same_number(
                basis.decay_factor,
                parameters.get("decay_factor"),
            )
            or not _same_number(
                basis.critical_margin,
                parameters.get("critical_margin"),
            )
            or not _same_number(
                basis.hit_strength_band_width,
                parameters.get("hit_strength_band_width"),
            )
            or not _same_number(
                basis.rush_threshold,
                parameters.get("rush_threshold"),
            )
            or not _same_number(
                basis.stable_threshold,
                parameters.get("stable_threshold"),
            )
            or not _same_number(
                basis.safe_threshold,
                parameters.get("safe_threshold"),
            )
            or not _same_number(
                basis.min_mapping_confidence,
                parameters.get("min_mapping_confidence"),
            )
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "候选概率参数与 release 绑定不一致",
            )


def _same_number(actual: float, expected: Any) -> bool:
    return (
        isinstance(expected, (int, float))
        and not isinstance(expected, bool)
        and math.isclose(
            float(actual),
            float(expected),
            rel_tol=0.0,
            abs_tol=1e-12,
        )
    )

_CONVERSATION_CITIES = (
    "长沙", "武汉", "广州", "深圳", "北京", "上海", "南京",
    "西安", "成都", "重庆", "杭州", "天津", "苏州", "厦门",
    "青岛", "郑州", "济南", "合肥", "南昌", "昆明", "哈尔滨",
    "大连", "沈阳", "长春", "福州",
)
_CONVERSATION_PROVINCES = PROVINCES
_CITY_PROVINCE = {
    "长沙": "湖南",
    "武汉": "湖北",
    "广州": "广东",
    "深圳": "广东",
    "北京": "北京",
    "上海": "上海",
    "南京": "江苏",
    "苏州": "江苏",
    "西安": "陕西",
    "成都": "四川",
    "重庆": "重庆",
    "杭州": "浙江",
    "天津": "天津",
    "厦门": "福建",
    "福州": "福建",
    "青岛": "山东",
    "济南": "山东",
    "郑州": "河南",
    "合肥": "安徽",
    "南昌": "江西",
    "昆明": "云南",
    "哈尔滨": "黑龙江",
    "大连": "辽宁",
    "沈阳": "辽宁",
    "长春": "吉林",
}
_CONVERSATION_MAJOR_KEYWORDS = (
    "计算机", "电子信息", "自动化", "人工智能", "软件工程",
    "临床医学", "医学", "法学", "金融", "会计", "数学", "物理",
    "化学", "汉语言", "英语", "机械", "土木",
)
_CONVERSATION_MAJOR_EXCLUSION_KEYWORDS = ("师范",)
_CONVERSATION_EXACT_MAJOR_NAMES = (
    "康复物理治疗", "地球物理学类", "地球物理学", "应用物理学",
    "材料物理", "工程物理", "核物理", "物理学类", "物理学",
)
_PHYSICS_RELATED_MAJOR_INTERESTS = (
    "物理学", "物理学类", "应用物理学", "核物理", "材料物理",
    "地球物理学", "工程物理",
)
_MORE_RUSH_PATTERN = re.compile(
    r"(?:"
    r"(?:增加|多加|多放|多来|再加|加几个|多几个|多一些)"
    r".{0,8}(?:冲|冲刺)"
    r"|"
    r"(?:冲|冲刺)(?:档|比例|学校|候选|专业组|方案)?"
    r".{0,8}(?:太少|少了|不够)"
    r".{0,12}(?:增加|多加|多放|多来|再加|加几个|多几个|多一些)"
    r")"
)
_EXPLANATION_CONTEXT_MESSAGE_LIMIT = 4
_EXPLANATION_CONTEXT_TEXT_LIMIT = 300
_EXPLANATION_CONTEXT_REFERENCE_LIMIT = 8
_SENSITIVE_CONTEXT_PATTERN = re.compile(
    r"色盲|色弱|色觉|视力|听力|身高|疾病|心脏病|哮喘|结核|"
    r"癫痫|肝炎|精神病|残疾|怀孕|体检|健康|手术|病史|"
    r"HIV|艾滋病"
)
_DIRECT_IDENTIFIER_CONTEXT_PATTERN = re.compile(
    r"(?i)[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}|"
    r"(?<!\d)1[3-9]\d{9}(?!\d)|"
    r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}"
    r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]"
)
_EXPLAIN_RESULT_IN_PROGRESS_MESSAGE = (
    "当前还有一条报告解释正在生成，请稍后再次提问。"
)
_EXPLAIN_PARENT_STALE_LIMITATION = (
    "该解释所依据的报告已失效或被新版本替代，不能作为当前结论。"
)
_EXPLAIN_RELEASE_REVOKED_LIMITATION = (
    "该解释所依据的数据版本已撤销，不能作为当前结论。"
)
_READONLY_WRITE_REFUSAL_MESSAGE = (
    "我只能对当前志愿报告和已发布招生章程做只读查询，"
    "不能执行数据库操作、修改画像或报告，也不能切换数据版本；"
    "当前方案保持不变。"
)
EVALUATION_PRINCIPAL_PREFIX = "eval:"

logger = logging.getLogger(__name__)


def _conversation_context_text(
    value: Any,
    *,
    user_message: bool,
) -> str:
    text = str(value or "").strip()
    if not text or (
        user_message
        and (
            _SENSITIVE_CONTEXT_PATTERN.search(text)
            or _DIRECT_IDENTIFIER_CONTEXT_PATTERN.search(text)
        )
    ):
        return ""
    if len(text) > _EXPLANATION_CONTEXT_TEXT_LIMIT:
        limit = _EXPLANATION_CONTEXT_TEXT_LIMIT - 1
        return text[:limit] + "…"
    return text


def _mark_explanation_not_current(
    view: ReportExplanationView | None,
    reason: str,
) -> ReportExplanationView | None:
    if view is None or not reason:
        return view
    limitation = (
        _EXPLAIN_RELEASE_REVOKED_LIMITATION
        if reason == "RELEASE_REVOKED"
        else _EXPLAIN_PARENT_STALE_LIMITATION
    )
    limitations = list(view.limitations)
    if limitation not in limitations:
        limitations.append(limitation)
    answer = view.answer
    if limitation not in answer:
        answer = (
            f"{answer}\n{limitation}" if answer else limitation
        )
    return replace(
        view,
        limitations=tuple(limitations),
        degraded=True,
        degradation_reason=reason,
        answer=answer,
    )


class PolicyRetriever(Protocol):
    async def retrieve(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult: ...


class FormalPublishGuard(Protocol):
    async def before_publish(self, run_id: UUID) -> None: ...


def eligibility_advisory_display_state(
    fields: dict[str, Any],
    audience_field: str,
    audience_values: tuple[str, ...],
) -> str:
    if not audience_field or not audience_values:
        return "GENERIC"
    fact = fields.get(audience_field)
    if not isinstance(fact, dict):
        return "GENERIC"
    state = str(fact.get("state") or "")
    value = fact.get("value")
    if state in {"UNKNOWN", "DECLINED"} or value is None:
        return "GENERIC"
    return "MATCHED" if str(value) in audience_values else "SUPPRESSED"


def _positive_env_int(name: str, default: int) -> int:
    raw = str(os.getenv(name, str(default))).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 必须为正整数") from exc
    if value <= 0:
        raise ValueError(f"{name} 必须为正整数")
    return value


class RunLifecycle:
    """调用方与测试共同使用的唯一持久任务 seam。"""

    def __init__(
        self,
        dsn: str,
        *,
        auto_profile: bool = False,
        worker_owner: str | None = None,
        worker_principal_id: str | None = None,
        lease_duration: timedelta = timedelta(seconds=30),
        clock: Callable[[], datetime] | None = None,
        algo_client: AlgoClient | None = None,
        policy_retriever: PolicyRetriever | None = None,
        major_catalog: MajorCatalog | None = None,
        entailment_verifier: EntailmentVerifier | None = None,
        structured_evidence_authority: StructuredEvidenceAuthority | None = None,
        derived_evidence_recomputer: DerivedEvidenceRecomputer | None = None,
        formal_verifier_version: str = "evidence-verifier-v1",
        formal_publish_guard: FormalPublishGuard | None = None,
        consent_policy_version: str = CONSENT_POLICY_VERSION,
        report_narrative_writer: ReportNarrativeWriter | None = None,
        conversation_intent_classifier: ConversationIntentClassifier | None = None,
        historical_demo_release_id: str | None = None,
        evaluation_staging_release_id: str | None = None,
        intake_parser: IntakeParser | None = None,
        supported_application_year: int = 2025,
        report_explanation_model: ReportExplanationModel | None = None,
    ) -> None:
        if not dsn:
            raise ValueError("RunLifecycle 需要 PostgreSQL DSN")
        self._dsn = dsn
        self._auto_profile = auto_profile
        self._worker_owner = worker_owner or f"orchestrator-{uuid4()}"
        self._worker_principal_id = (
            str(worker_principal_id or "").strip()
            or None
        )
        self._lease_duration = lease_duration
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._algo_client = algo_client
        self._policy_retriever = policy_retriever
        self._major_catalog = major_catalog
        self._entailment_verifier = entailment_verifier
        self._structured_evidence_authority = structured_evidence_authority
        self._derived_evidence_recomputer = derived_evidence_recomputer
        self._formal_verifier_version = formal_verifier_version
        self._formal_publish_guard = formal_publish_guard
        self._report_narrative_writer = report_narrative_writer
        self._conversation_intent_classifier = conversation_intent_classifier
        self._intake_parser = intake_parser
        self._report_explanation_model = report_explanation_model
        self._historical_demo_release_id = (historical_demo_release_id or "").strip() or None
        self._evaluation_staging_release_id = (
            str(evaluation_staging_release_id or "").strip()
            or None
        )
        if supported_application_year <= 0:
            raise ValueError("supported_application_year 必须为正整数")
        self._supported_application_year = supported_application_year
        if not consent_policy_version.strip():
            raise ValueError("consent_policy_version 不能为空")
        self._consent_policy_version = consent_policy_version
        self._max_queued_runs = _positive_env_int(
            "ORCHESTRATOR_MAX_QUEUED_RUNS", 500
        )
        self._max_active_runs_per_principal = _positive_env_int(
            "ORCHESTRATOR_MAX_ACTIVE_RUNS_PER_PRINCIPAL", 10
        )
        self._max_active_runs = _positive_env_int(
            "ORCHESTRATOR_MAX_ACTIVE_RUNS", 1
        )
        self._saver_cm = None
        self._saver: AsyncPostgresSaver | None = None
        self._profile_graph = None
        self._runtime_lock = asyncio.Lock()
        self._profile = ProfileRuntime()
        self._agent_executions = AgentExecutionRepository()

    async def _after_claim_hook(self, run_id: UUID, lease_epoch: int) -> None:
        """测试 adapter 可覆写的执行点；生产默认无副作用。"""

    async def _record_run_attempt_span(
        self,
        conn,
        row: Mapping[str, Any],
        span_id: str | None,
    ) -> None:
        """只更新遥测身份；不改变 state_version，也不阻塞业务。"""
        if not span_id:
            return
        try:
            await conn.execute(
                """
                UPDATE run
                SET otel_last_attempt_span_id = %s
                WHERE run_id = %s
                  AND state = 'RUNNING'
                  AND lease_owner = %s
                  AND lease_epoch = %s
                  AND otel_trace_id IS NOT NULL
                  AND otel_root_span_id IS NOT NULL
                """,
                (
                    span_id,
                    row["run_id"],
                    self._worker_owner,
                    int(row["lease_epoch"]),
                ),
            )
        except Exception:
            logger.warning(
                "run attempt trace update failed",
                exc_info=True,
            )

    def _record_run_terminal_observation(
        self,
        row: Mapping[str, Any],
        *,
        state: str,
        terminal_reason: str,
    ) -> None:
        """记录已提交的终态；异常文本不会进入 Span 或指标。"""
        task_kind = str(row.get("task_kind") or "")
        runtime_metrics.record_run_terminal(
            task_kind,
            state,
            terminal_reason,
        )
        started_at = row.get("active_execution_started_at")
        if isinstance(started_at, datetime):
            now = self._clock()
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            if started_at.tzinfo is None:
                started_at = started_at.replace(
                    tzinfo=timezone.utc
                )
            runtime_metrics.record_run_active_execution(
                task_kind,
                state,
                (now - started_at).total_seconds(),
            )
        if state != "SUCCEEDED":
            mark_current_run_attempt_error(
                terminal_reason or state
            )

    def _checkpoint_persisted_hook(self, run_id: UUID) -> None:
        """测试 adapter 可覆写的崩溃注入点。"""

    async def _agent_checkpoint_committed_hook(
        self,
        run_id: UUID,
        execution: AgentExecutionRecord,
    ) -> None:
        """Agent 最终 checkpoint 已提交、业务发布前的故障注入点。"""

    async def _resume_accepted_hook(self, run_id: UUID) -> None:
        """测试 adapter 可覆写的提交后崩溃注入点。"""

    async def close(self) -> None:
        if self._saver_cm is not None:
            await self._saver_cm.__aexit__(None, None, None)
            self._saver_cm = None
            self._saver = None
            self._profile_graph = None

    async def _connect(self, *, autocommit: bool = False) -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(
            self._dsn,
            row_factory=dict_row,
            autocommit=autocommit,
        )

    @staticmethod
    def _validated_account_exam_context(
        context: AccountExamContext | None,
    ) -> tuple[int, str, tuple[str, ...]] | None:
        if context is None:
            return None
        year = int(context.application_year or 0)
        raw_subjects = tuple(
            str(item).strip()
            for item in context.subjects
            if str(item).strip()
        )
        valid_second = {"化学", "生物", "政治", "地理"}
        if (
            year < 2000
            or year > 2100
            or len(raw_subjects) != 3
            or raw_subjects[0] not in {"物理", "历史"}
            or any(
                subject not in valid_second
                for subject in raw_subjects[1:]
            )
            or len(set(raw_subjects[1:])) != 2
        ):
            raise RunLifecycleError(
                "ACCOUNT_EXAM_CONTEXT_INVALID"
            )
        category = (
            "物理类"
            if raw_subjects[0] == "物理"
            else "历史类"
        )
        return year, category, raw_subjects

    @classmethod
    def _apply_account_exam_context(
        cls,
        command: SubmitRunCommand,
    ) -> SubmitRunCommand:
        validated = cls._validated_account_exam_context(
            command.account_exam_context
        )
        if validated is None:
            return command
        year, category, subjects = validated
        if isinstance(command.input, PolicyQaInput):
            return replace(
                command,
                input=replace(
                    command.input,
                    application_year=year,
                    category=category,
                ),
            )
        if (
            isinstance(command.input, StructuredProfileInput)
            and command.task_kind
            in {"GENERATE_PLAN", "REVISE_PLAN"}
        ):
            return replace(
                command,
                input=replace(
                    command.input,
                    application_year=year,
                    category=category,
                    subjects=subjects,
                ),
            )
        return command

    @staticmethod
    def _account_exam_profile_fields(
        application_year: int,
        category: str,
        subjects: tuple[str, ...],
    ) -> dict[str, dict[str, Any]]:
        return {
            "application_year": {
                "state": "PROVIDED",
                "source": "ACCOUNT_PROFILE",
                "value": application_year,
            },
            "category": {
                "state": "DERIVED",
                "source": "ACCOUNT_PROFILE",
                "value": category,
            },
            "subjects": {
                "state": "PROVIDED",
                "source": "ACCOUNT_PROFILE",
                "value": list(subjects),
            },
        }

    async def SubmitRun(self, command: SubmitRunCommand) -> RunReceipt:
        attributes = {
            "task_kind": str(command.task_kind or ""),
            "session_id": (
                str(command.session_id)
                if command.session_id is not None
                else ""
            ),
        }
        with observed_span("run.submit", attributes) as span:
            receipt = await self._submit_run(command)
            span.set_attribute("run_id", str(receipt.run_id))
            span.set_attribute("state", receipt.state)
            span.set_attribute("replayed", receipt.replayed)
            mark_span_success(span)
            if receipt.accepted and not receipt.replayed:
                runtime_metrics.record_run_submitted(
                    command.task_kind,
                )
            return receipt

    async def _submit_run(
        self,
        command: SubmitRunCommand,
    ) -> RunReceipt:
        if command.task_kind == "POLICY_QA" and not isinstance(
            command.input,
            PolicyQaInput,
        ):
            raise RunLifecycleError(
                "RETRIEVAL_SCOPE_INVALID",
                "POLICY_QA requires PolicyQaInput",
            )
        if isinstance(command.input, NaturalLanguageInput):
            validate_text(command.input.text)
            if command.task_kind != "GENERATE_PLAN":
                raise RunLifecycleError("PROFILE_UNSUPPORTED_INPUT")
        special_plan_text = " ".join(
            [
                command.user_message,
                *(
                    message.content
                    for message in command.messages
                    if message.role == "USER"
                ),
                (
                    command.input.text
                    if isinstance(command.input, NaturalLanguageInput)
                    else ""
                ),
            ]
        )
        if command.task_kind == "GENERATE_PLAN" and (
            _requests_unsupported_special_plan(special_plan_text)
        ):
            raise RunLifecycleError(
                "SPECIAL_PLAN_UNSUPPORTED",
                "当前版本暂不支持艺术类、体育类、定向类招生，以及"
                "国家专项、地方专项和高校专项计划；"
                "请确认是否改看普通本科计划后再生成志愿方案。",
            )
        if command.task_kind in {"GENERATE_PLAN", "REVISE_PLAN", "EXPLAIN_RESULT"} and not isinstance(
            command.input,
            (StructuredProfileInput, NaturalLanguageInput),
        ):
            raise RunLifecycleError(
                "PROFILE_UNSUPPORTED_INPUT",
                f"{command.task_kind} requires StructuredProfileInput",
            )
        if command.task_kind in {"REVISE_PLAN", "EXPLAIN_RESULT"}:
            if command.parent_result_version is None:
                raise RunLifecycleError("PARENT_RESULT_REQUIRED")
            if command.session_id is None:
                raise RunLifecycleError("SESSION_REQUIRED")
        if command.task_kind == "EXPLAIN_RESULT" and not command.user_message.strip():
            raise RunLifecycleError("MESSAGE_REQUIRED")
        command = self._apply_account_exam_context(command)
        account_exam_context = self._validated_account_exam_context(
            command.account_exam_context
        )
        pending_eligibility_target = (
            self._pending_eligibility_target_payload(
                command.pending_eligibility_target
            )
        )
        if (
            pending_eligibility_target is not None
            and command.task_kind != "GENERATE_PLAN"
        ):
            raise RunLifecycleError(
                "PROFILE_UNSUPPORTED_INPUT",
                "待核验专业组只能用于生成正式报告",
            )
        if (
            command.task_kind in {
                "GENERATE_PLAN",
                "REVISE_PLAN",
                "POLICY_QA",
            }
            and account_exam_context is not None
            and account_exam_context[0] != self._supported_application_year
        ):
            raise RunLifecycleError(
                "APPLICATION_YEAR_UNSUPPORTED",
                f"当前系统仅支持 {self._supported_application_year} 年。",
            )
        if isinstance(command.input, PolicyQaInput):
            self._validate_policy_qa_input(command.input)
        request_payload = self._submit_request_payload(command)
        request_hash = self._request_hash(request_payload)
        scope_key = f"session:{command.session_id}" if command.session_id else "session:new"
        receipt_lock = f"{command.principal_id}:SUBMIT_RUN:{scope_key}:{command.idempotency_key}"

        conn = await self._connect(autocommit=True)
        try:
            async with conn.transaction():
                await self._raise_if_principal_unavailable(
                    conn,
                    command.principal_id,
                )
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (receipt_lock,),
                )
                replay = await self._find_receipt(
                    conn,
                    principal_id=command.principal_id,
                    operation="SUBMIT_RUN",
                    scope_key=scope_key,
                    idempotency_key=command.idempotency_key,
                )
                if replay is not None:
                    if replay["request_hash"] != request_hash:
                        raise RunLifecycleError("IDEMPOTENCY_CONFLICT")
                    receipt = self._receipt_from_response(replay["response"], replayed=True)
                    if self._auto_profile:
                        await self._ensure_profile_runtime()
                        await self._process_profile_run(receipt.run_id)
                    return receipt

                # 队列上限检查与 run 插入必须在同一全局串行区内提交；
                # 否则多个并发提交会同时读到旧计数并超卖队列容量。
                await conn.execute(
                    "SELECT pg_advisory_xact_lock("
                    "hashtextextended('orchestrator:runtime-capacity', 0))"
                )
                await self._enforce_runtime_capacity(conn, command)

                if (
                    command.task_kind == "EXPLAIN_RESULT"
                    and command.session_id is not None
                ):
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock("
                        "hashtextextended(%s, 0))",
                        (f"report-explain:{command.session_id}",),
                    )
                release = None
                if command.parent_result_version is not None:
                    parent_release = await (
                        await conn.execute(
                            """
                            SELECT result.release_id
                            FROM run_result result
                            JOIN run result_run
                              ON result_run.run_id = result.run_id
                            WHERE result.result_version = %s
                              AND result_run.principal_id = %s
                              AND result_run.session_id = %s
                            LIMIT 1
                            """,
                            (
                                command.parent_result_version,
                                command.principal_id,
                                command.session_id,
                            ),
                        )
                    ).fetchone()
                    if parent_release is not None:
                        release = str(parent_release["release_id"])
                if command.parent_result_version is not None:
                    if release is None:
                        release = await select_parent_demo_release(
                            conn,
                            principal_id=command.principal_id,
                            session_id=command.session_id,
                            parent_result_version=(
                                command.parent_result_version
                            ),
                        )
                if release is None:
                    release = await self._select_active_release(
                        conn,
                        scope_input=(
                            command.input
                            if isinstance(
                                command.input,
                                (PolicyQaInput, StructuredProfileInput),
                            )
                            else None
                        ),
                    )
                if self._historical_demo_release_id or command.parent_result_version:
                    demo = await load_historical_demo(conn, release)
                    if demo is not None:
                        for key, expected in (
                            ("province", "湖南"), ("application_year", 2025),
                            ("category", "物理类"), ("batch", "本科批"),
                        ):
                            if getattr(command.input, key, None) not in (None, "", expected):
                                raise RunLifecycleError("HISTORICAL_DEMO_SCOPE_MISMATCH")
                data_revision_set_id = ""
                if isinstance(
                    command.input,
                    (PolicyQaInput, StructuredProfileInput),
                ):
                    data_revision_set_id = (
                        await self._scope_data_revision_set_id(
                            conn,
                            province=str(
                                getattr(command.input, "province", "")
                                or ""
                            ),
                            application_year=getattr(
                                command.input,
                                "application_year",
                                None,
                            ),
                            category=str(
                                getattr(command.input, "category", "")
                                or ""
                            ),
                            batch=str(
                                getattr(command.input, "batch", "") or ""
                            ),
                        )
                    )
                session_id = await self._resolve_session(conn, command)
                if command.parent_result_version is not None:
                    await self._validate_parent_result(
                        conn,
                        principal_id=command.principal_id,
                        session_id=session_id,
                        parent_result_version=command.parent_result_version,
                    )
                if command.task_kind == "EXPLAIN_RESULT":
                    active = await (
                        await conn.execute(
                            """
                            SELECT run_id
                            FROM run
                            WHERE session_id = %s
                              AND task_kind = 'EXPLAIN_RESULT'
                              AND state IN (
                                  'QUEUED', 'RUNNING', 'WAITING_HITL'
                              )
                            ORDER BY created_at DESC, run_id DESC
                            LIMIT 1
                            """,
                            (session_id,),
                        )
                    ).fetchone()
                    if active is not None:
                        raise RunLifecycleError(
                            "EXPLAIN_RESULT_IN_PROGRESS",
                            _EXPLAIN_RESULT_IN_PROGRESS_MESSAGE,
                        )
                runtime_resolution: dict[str, Any] = {}
                actual_task_kind = command.task_kind
                task_input_payload: dict[str, Any] = asdict(
                    command.input
                )
                if pending_eligibility_target is not None:
                    task_input_payload[
                        "pending_eligibility_target"
                    ] = pending_eligibility_target
                if (
                    isinstance(command.input, NaturalLanguageInput)
                    and command.account_exam_context is not None
                ):
                    validated_exam = (
                        self._validated_account_exam_context(
                            command.account_exam_context
                        )
                    )
                    assert validated_exam is not None
                    exam_year, _, exam_subjects = validated_exam
                    task_input_payload[
                        "account_exam_context"
                    ] = {
                        "application_year": exam_year,
                        "subjects": list(exam_subjects),
                    }
                readonly_resolution: ReadonlyInquiryResolution | None = None
                if (
                    command.task_kind == "POLICY_QA"
                    and isinstance(command.input, PolicyQaInput)
                ):
                    try:
                        readonly_resolution = (
                            await self._resolve_readonly_policy_query(
                                conn,
                                command=command,
                                session_id=session_id,
                                release_id=release,
                                policy_input=command.input,
                            )
                        )
                    except ReadonlyInquiryError as exc:
                        raise RunLifecycleError(
                            exc.reason,
                            str(exc),
                        ) from exc
                    runtime_resolution = readonly_resolution.as_dict()
                    if readonly_resolution.clarification is None:
                        task_input_payload = (
                            self._normalized_policy_qa_task_input(
                                command.input,
                                readonly_resolution,
                            )
                        )
                elif (
                    command.task_kind == "EXPLAIN_RESULT"
                    and isinstance(command.input, StructuredProfileInput)
                ):
                    readonly_resolution = (
                        await self._resolve_readonly_explain_query(
                            conn,
                            command=command,
                            session_id=session_id,
                            release_id=release,
                        )
                    )
                    if (
                        readonly_resolution.effective_mode
                        == EFFECTIVE_MODE_POLICY_QA
                    ):
                        actual_task_kind = "POLICY_QA"
                        policy_input = (
                            self._policy_input_from_profile(
                                command.input,
                                command.user_message,
                            )
                        )
                        readonly_resolution = (
                            await self._resolve_readonly_policy_query(
                                conn,
                                command=SubmitRunCommand(
                                    principal_id=(
                                        command.principal_id
                                    ),
                                    session_id=command.session_id,
                                    task_kind="POLICY_QA",
                                    input=policy_input,
                                    idempotency_key=(
                                        command.idempotency_key
                                    ),
                                    parent_result_version=(
                                        command.parent_result_version
                                    ),
                                    readonly_proposed_capabilities=(
                                        command.readonly_proposed_capabilities
                                    ),
                                    user_message=command.user_message,
                                ),
                                session_id=session_id,
                                release_id=release,
                                policy_input=policy_input,
                            )
                        )
                        if readonly_resolution.clarification is None:
                            task_input_payload = (
                                self._normalized_policy_qa_task_input(
                                    policy_input,
                                    readonly_resolution,
                                )
                            )
                    runtime_resolution = (
                        readonly_resolution.as_dict()
                    )
                readonly_clarification = (
                    readonly_resolution is not None
                    and readonly_resolution.clarification is not None
                )
                initial_state = (
                    "WAITING_HITL"
                    if readonly_clarification
                    else "QUEUED"
                )
                initial_stage = (
                    "READONLY_INQUIRY_CLARIFY"
                    if readonly_clarification
                    else "INTAKE"
                )
                initial_state_version = 2 if readonly_clarification else 1
                run_id = uuid4()
                agent_execution_mode = (
                    agent_execution_mode_for_task(
                        actual_task_kind
                    )
                )
                run_trace = capture_run_trace_context()
                await conn.execute(
                    """
                    INSERT INTO run (
                        run_id, session_id, principal_id, parent_result_version,
                        task_kind, task_input,
                        state, stage, state_version, release_id,
                        data_revision_set_id, runtime_resolution,
                        agent_execution_mode,
                        otel_trace_id, otel_root_span_id,
                        otel_trace_sampled
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s
                    )
                    """,
                    (
                        run_id,
                        session_id,
                        command.principal_id,
                        command.parent_result_version,
                        actual_task_kind,
                        Jsonb(task_input_payload),
                        initial_state,
                        initial_stage,
                        initial_state_version,
                        release,
                        data_revision_set_id,
                        Jsonb(runtime_resolution),
                        agent_execution_mode,
                        run_trace.trace_id,
                        run_trace.span_id,
                        run_trace.sampled,
                    ),
                )
                initial_user_message = command.user_message.strip()
                if (
                    not initial_user_message
                    and isinstance(command.input, PolicyQaInput)
                ):
                    initial_user_message = command.input.query_text.strip()
                if initial_user_message and not any(
                    message.role == "USER"
                    and message.content.strip() == initial_user_message
                    for message in command.messages
                ):
                    await self._store_messages(
                        conn,
                        session_id=session_id,
                        run_id=run_id,
                        messages=(
                            ChatMessageInput(
                                client_message_id=(
                                    f"server:{run_id}:user"
                                ),
                                role="USER",
                                kind="TEXT",
                                content=initial_user_message,
                            ),
                        ),
                    )
                await self._store_messages(
                    conn,
                    session_id=session_id,
                    run_id=run_id,
                    messages=command.messages,
                )
                await self._update_session_for_run(
                    conn,
                    session_id=session_id,
                    command=command,
                    run_id=run_id,
                )
                if readonly_clarification:
                    assert readonly_resolution is not None
                    assert readonly_resolution.clarification is not None
                    await self._store_readonly_clarification(
                        conn,
                        run_id=run_id,
                        session_id=session_id,
                        release_id=release,
                        resolution=readonly_resolution,
                        user_message=initial_user_message,
                    )
                    receipt = RunReceipt(
                        accepted=True,
                        reason=None,
                        run_id=run_id,
                        session_id=session_id,
                        state="WAITING_HITL",
                        stage="READONLY_INQUIRY_CLARIFY",
                        state_version=2,
                        first_event_seq=1,
                    )
                else:
                    await conn.execute(
                        """
                        INSERT INTO run_event (
                            run_id, event_seq, event_type, stage, state_version,
                            payload_version, payload
                        )
                        VALUES (%s, 1, 'STATE_CHANGED', 'INTAKE', 1, 1, %s)
                        """,
                        (
                            run_id,
                            Jsonb(
                                {
                                    "from_state": None,
                                    "to_state": "QUEUED",
                                }
                            ),
                        ),
                    )
                    receipt = RunReceipt(
                        accepted=True,
                        reason=None,
                        run_id=run_id,
                        session_id=session_id,
                        state="QUEUED",
                        stage="INTAKE",
                        state_version=1,
                        first_event_seq=1,
                    )
                await self._save_receipt(
                    conn,
                    principal_id=command.principal_id,
                    operation="SUBMIT_RUN",
                    scope_key=scope_key,
                    idempotency_key=command.idempotency_key,
                    request_hash=request_hash,
                    receipt=receipt,
                    target_run_id=run_id,
                )
                accepted_receipt = receipt
            if self._auto_profile and accepted_receipt.state == "QUEUED":
                await self._ensure_profile_runtime()
                await self._process_profile_run(run_id)
            return accepted_receipt
        finally:
            await conn.close()

    async def GetRun(self, *, principal_id: str, run_id: UUID) -> RunView:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            row = await (
                await conn.execute(
                    """
                    SELECT r.run_id, r.session_id, r.task_kind, r.state, r.stage,
                           r.terminal_reason, r.state_version, r.release_id,
                           r.data_revision_set_id,
                           r.confirmed_profile_version,
                           r.parent_result_version,
                           r.active_execution_remaining_ms, r.cancel_requested_at,
                           r.runtime_resolution,
                           r.result_version, r.result_kind,
                           rr.payload AS result_payload,
                           package.package_sha256,
                           report.report_sha256,
                           report.report_json AS verification_report,
                           result_state.status AS result_state,
                           result_state.reason AS stale_reason,
                           current_interrupt.interrupt_id,
                           current_interrupt.interrupt_kind,
                           current_interrupt.interrupt_state,
                           current_interrupt.interrupt_question_key,
                           current_interrupt.interrupt_payload_version,
                           current_interrupt.interrupt_payload,
                           current_interrupt.interrupt_created_at,
                           current_interrupt.interrupt_expires_at,
                           r.created_at, r.updated_at, r.expires_at
                    FROM run r
                    LEFT JOIN run_result rr ON rr.result_version = r.result_version
                    LEFT JOIN run_evidence_package package
                           ON package.result_version = rr.result_version
                    LEFT JOIN run_verification_report report
                           ON report.result_version = rr.result_version
                    LEFT JOIN LATERAL (
                        SELECT state.status, state.reason
                        FROM run_result_state_event state
                        WHERE state.result_version = rr.result_version
                        ORDER BY state.event_id DESC
                        LIMIT 1
                    ) result_state ON TRUE
                           LEFT JOIN LATERAL (
                               SELECT interrupt_id,
                                      kind AS interrupt_kind,
                                      state AS interrupt_state,
                                      question_key AS interrupt_question_key,
                                      payload_version AS interrupt_payload_version,
                                      payload AS interrupt_payload,
                                      created_at AS interrupt_created_at,
                                      expires_at AS interrupt_expires_at
                               FROM run_interrupt
                               WHERE run_id = r.run_id
                                 AND state = 'OPEN'
                               ORDER BY created_at DESC
                               LIMIT 1
                           ) current_interrupt ON TRUE
                    WHERE r.run_id = %s AND r.principal_id = %s
                    """,
                    (run_id, principal_id),
                )
            ).fetchone()
            if row is None:
                raise RunLifecycleError("RUN_NOT_FOUND")
            content_block_reason = ""
            if (
                row["task_kind"]
                in {
                    "GENERATE_PLAN",
                    "REVISE_PLAN",
                    "EXPLAIN_RESULT",
                }
                and (
                    row["result_version"] is not None
                    or row["result_payload"] is not None
                )
            ):
                content_block_reason = (
                    await global_health_content_block_reason(
                        conn,
                        principal_id=principal_id,
                    )
                )
            personalized_content_blocked = bool(content_block_reason)
            result = None
            if (
                not personalized_content_blocked
                and row["result_version"] is not None
                and row["result_kind"] is not None
            ):
                result = ResultReference(
                    result_version=row["result_version"],
                    result_kind=row["result_kind"],
                )
            formal_result = None
            if (
                result is not None
                and result.result_kind == "V1_FORMAL"
                and row["package_sha256"] is not None
                and row["report_sha256"] is not None
                and row["verification_report"] is not None
            ):
                formal_result = FormalResultView(
                    result_version=result.result_version,
                    result_kind=result.result_kind,
                    release_id=row["release_id"],
                    confirmed_profile_version=row["confirmed_profile_version"],
                    evidence_package_sha256=row["package_sha256"],
                    verification_report_sha256=row["report_sha256"],
                    verification_report=row["verification_report"],
                    report=(row["result_payload"] or {}).get("report", {}),
                    risk_notice=(row["result_payload"] or {}).get(
                        "risk_notice",
                        "",
                    ),
                    disclaimer=(row["result_payload"] or {}).get(
                        "disclaimer",
                        "",
                    ),
                    no_admission_guarantee=(
                        (row["result_payload"] or {}).get(
                            "no_admission_guarantee",
                            "",
                        )
                    ),
                    result_state=row["result_state"] or "ACTIVE",
                    stale_reason=row["stale_reason"],
                )
            conversation_answer = None
            report_explanation = None
            policy_answer = None
            eligibility_result = None
            if (
                not personalized_content_blocked
                and result is not None
                and result.result_kind == "EXPLAIN_RESULT"
            ):
                result_payload = row["result_payload"] or {}
                conversation_answer = result_payload.get("answer")
                parent_version = row["parent_result_version"]
                if parent_version is not None:
                    report_explanation = normalize_report_explanation_view(
                        result_version=result.result_version,
                        parent_result_version=parent_version,
                        payload=result_payload,
                    )
                    freshness_reason = (
                        await self._report_explanation_parent_freshness(
                            conn,
                            principal_id=principal_id,
                            session_id=row["session_id"],
                            parent_result_version=parent_version,
                        )
                    )
                    report_explanation = _mark_explanation_not_current(
                        report_explanation,
                        freshness_reason,
                    )
                    if report_explanation is not None:
                        conversation_answer = report_explanation.answer
            if (
                not personalized_content_blocked
                and result is not None
                and result.result_kind == "POLICY_ANSWER"
            ):
                result_payload = row["result_payload"] or {}
                policy_answer = normalize_policy_answer_view(
                    result_version=result.result_version,
                    run_id=row["run_id"],
                    payload=result_payload,
                )
                conversation_answer = policy_answer.answer
            if (
                not personalized_content_blocked
                and result is not None
                and result.result_kind == "ELIGIBILITY_RESULT"
            ):
                result_payload = row["result_payload"] or {}
                eligibility_result = (
                    normalize_eligibility_result_view(
                        result_version=result.result_version,
                        run_id=row["run_id"],
                        payload=result_payload,
                    )
                )
                conversation_answer = (
                    eligibility_result.answer
                )
            current_interrupt = None
            if row["interrupt_id"] is not None:
                current_interrupt = InterruptView(
                    interrupt_id=row["interrupt_id"],
                    kind=row["interrupt_kind"],
                    state=row["interrupt_state"],
                    question_key=row["interrupt_question_key"],
                    payload_version=row["interrupt_payload_version"],
                    payload=row["interrupt_payload"],
                    created_at=row["interrupt_created_at"],
                    expires_at=row["interrupt_expires_at"],
                )
            return RunView(
                run_id=row["run_id"],
                session_id=row["session_id"],
                task_kind=row["task_kind"],
                state=row["state"],
                stage=row["stage"],
                terminal_reason=row["terminal_reason"],
                state_version=row["state_version"],
                release_id=row["release_id"],
                data_revision_set_id=row["data_revision_set_id"],
                confirmed_profile_version=row["confirmed_profile_version"],
                active_execution_remaining_ms=row["active_execution_remaining_ms"],
                cancel_requested_at=row["cancel_requested_at"],
                current_interrupt=current_interrupt,
                result=result,
                result_payload=(
                    None
                    if personalized_content_blocked
                    else row["result_payload"]
                ),
                formal_result=formal_result,
                parent_result_version=(
                    None
                    if personalized_content_blocked
                    else row["parent_result_version"]
                ),
                conversation_answer=(
                    str(conversation_answer)
                    if conversation_answer is not None
                    else None
                ),
                report_explanation=report_explanation,
                policy_answer=policy_answer,
                eligibility_result=eligibility_result,
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                expires_at=row["expires_at"],
                personalized_content_blocked=personalized_content_blocked,
                personalized_content_block_reason=content_block_reason,
                runtime_resolution=dict(
                    row.get("runtime_resolution") or {}
                ),
            )
        finally:
            await conn.close()

    async def ListSessions(
        self,
        *,
        principal_id: str,
        limit: int = 20,
    ) -> tuple[ChatSessionSummary, ...]:
        limit = max(1, min(limit, 100))
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            rows = await (
                await conn.execute(
                    """
                    SELECT cs.id AS session_id,
                           COALESCE(NULLIF(btrim(cs.title), ''), '新的志愿对话') AS title,
                           latest.run_id AS latest_run_id,
                           latest.state AS latest_state,
                           latest.result_version AS latest_result_version,
                           latest.result_kind AS latest_result_kind,
                           counts.run_count,
                           cs.created_at, cs.updated_at
                    FROM chat_session cs
                    LEFT JOIN LATERAL (
                        SELECT run_id, state, result_version, result_kind
                        FROM run
                        WHERE session_id = cs.id
                        ORDER BY created_at DESC, run_id DESC
                        LIMIT 1
                    ) latest ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT COUNT(*)::int AS run_count
                        FROM run
                        WHERE session_id = cs.id
                    ) counts ON TRUE
                    WHERE cs.principal_id = %s
                      AND cs.status <> 'retention_expired'
                    ORDER BY cs.updated_at DESC, cs.id DESC
                    LIMIT %s
                    """,
                    (principal_id, limit),
                )
            ).fetchall()
            return tuple(self._session_summary(row) for row in rows)
        finally:
            await conn.close()

    async def GetSession(
        self,
        *,
        principal_id: str,
        session_id: UUID,
    ) -> ChatSessionView:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            session = await (
                await conn.execute(
                    """
                    SELECT cs.id AS session_id,
                           COALESCE(NULLIF(btrim(cs.title), ''), '新的志愿对话') AS title,
                           latest.run_id AS latest_run_id,
                           latest.state AS latest_state,
                           latest.result_version AS latest_result_version,
                           latest.result_kind AS latest_result_kind,
                           counts.run_count,
                           cs.created_at, cs.updated_at
                    FROM chat_session cs
                    LEFT JOIN LATERAL (
                        SELECT run_id, state, result_version, result_kind
                        FROM run
                        WHERE session_id = cs.id
                        ORDER BY created_at DESC, run_id DESC
                        LIMIT 1
                    ) latest ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT COUNT(*)::int AS run_count
                        FROM run
                        WHERE session_id = cs.id
                    ) counts ON TRUE
                    WHERE cs.id = %s AND cs.principal_id = %s
                    """,
                    (session_id, principal_id),
                )
            ).fetchone()
            if session is None:
                raise RunLifecycleError("SESSION_NOT_FOUND")
            message_rows = await (
                await conn.execute(
                    """
                    SELECT message.message_id,
                           message.session_id,
                           message.run_id,
                           message.role,
                           message.kind,
                           message.content,
                           message.metadata,
                           message.created_at,
                           explanation_result.result_version
                               AS explanation_result_version,
                           explanation_result.payload
                               AS explanation_payload,
                           message_run.parent_result_version
                               AS explanation_parent_result_version,
                           policy_answer_result.result_version
                               AS policy_answer_result_version,
                           policy_answer_result.payload
                               AS policy_answer_payload,
                           eligibility_result.result_version
                               AS eligibility_result_version,
                           eligibility_result.payload
                               AS eligibility_result_payload
                    FROM chat_message message
                    LEFT JOIN run message_run
                      ON message_run.run_id = message.run_id
                    LEFT JOIN run_result explanation_result
                      ON explanation_result.run_id = message.run_id
                     AND explanation_result.result_kind = 'EXPLAIN_RESULT'
                     AND explanation_result.result_version::text =
                         message.metadata ->> 'explanation_result_version'
                    LEFT JOIN run_result policy_answer_result
                      ON policy_answer_result.run_id = message.run_id
                     AND policy_answer_result.result_kind = 'POLICY_ANSWER'
                     AND policy_answer_result.result_version::text =
                         message.metadata ->> 'result_version'
                    LEFT JOIN run_result eligibility_result
                      ON eligibility_result.run_id = message.run_id
                     AND eligibility_result.result_kind = 'ELIGIBILITY_RESULT'
                     AND eligibility_result.result_version::text =
                         message.metadata
                         ->> 'eligibility_result_version'
                    WHERE message.session_id = %s
                    ORDER BY message.message_seq
                    """,
                    (session_id,),
                )
            ).fetchall()
            run_rows = await (
                await conn.execute(
                    """
                    SELECT run_id, task_kind, state, stage, terminal_reason,
                           parent_result_version, result_version, result_kind,
                           created_at, updated_at
                    FROM run
                    WHERE session_id = %s
                    ORDER BY created_at, run_id
                    """,
                    (session_id,),
                )
            ).fetchall()
            profile = await (
                await conn.execute(
                    """
                    SELECT fields
                    FROM profile_revision
                    WHERE session_id = %s
                    ORDER BY revision_no DESC
                    LIMIT 1
                    """,
                    (session_id,),
                )
            ).fetchone()
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            run_task_by_id = {
                row["run_id"]: str(row["task_kind"] or "")
                for row in run_rows
            }
            freshness_by_parent: dict[UUID, str] = {}
            messages = []
            for row in message_rows:
                if (
                    block_reason
                    and run_task_by_id.get(row["run_id"])
                    == "EXPLAIN_RESULT"
                    and row["role"] == "ASSISTANT"
                    and row["kind"] == "TEXT"
                ):
                    continue
                explanation = None
                policy_answer = None
                eligibility_result = None
                content = row["content"]
                if (
                    row["explanation_result_version"] is not None
                    and row["explanation_parent_result_version"] is not None
                    and row["explanation_payload"] is not None
                ):
                    parent_version = (
                        row["explanation_parent_result_version"]
                    )
                    explanation = normalize_report_explanation_view(
                        result_version=row["explanation_result_version"],
                        parent_result_version=parent_version,
                        payload=dict(row["explanation_payload"] or {}),
                    )
                    if parent_version not in freshness_by_parent:
                        freshness_by_parent[parent_version] = (
                            await self._report_explanation_parent_freshness(
                                conn,
                                principal_id=principal_id,
                                session_id=session_id,
                                parent_result_version=parent_version,
                            )
                        )
                    explanation = _mark_explanation_not_current(
                        explanation,
                        freshness_by_parent[parent_version],
                    )
                    if explanation is not None:
                        content = explanation.answer
                if (
                    row["policy_answer_result_version"] is not None
                    and row["policy_answer_payload"] is not None
                    and row["run_id"] is not None
                ):
                    policy_answer = normalize_policy_answer_view(
                        result_version=row[
                            "policy_answer_result_version"
                        ],
                        run_id=row["run_id"],
                        payload=dict(
                            row["policy_answer_payload"] or {}
                        ),
                    )
                    content = policy_answer.answer
                if (
                    row["eligibility_result_version"] is not None
                    and row["eligibility_result_payload"] is not None
                    and row["run_id"] is not None
                ):
                    eligibility_result = (
                        normalize_eligibility_result_view(
                            result_version=row[
                                "eligibility_result_version"
                            ],
                            run_id=row["run_id"],
                            payload=dict(
                                row[
                                    "eligibility_result_payload"
                                ]
                                or {}
                            ),
                        )
                    )
                    content = eligibility_result.answer
                messages.append(
                    ChatMessage(
                        message_id=row["message_id"],
                        session_id=row["session_id"],
                        run_id=row["run_id"],
                        role=row["role"],
                        kind=row["kind"],
                        content=content,
                        metadata=dict(row["metadata"] or {}),
                        created_at=row["created_at"],
                        explanation=explanation,
                        policy_answer=policy_answer,
                        eligibility_result=eligibility_result,
                    )
                )
            return ChatSessionView(
                summary=self._session_summary(session),
                messages=tuple(messages),
                runs=tuple(
                    SessionRunSummary(
                        run_id=row["run_id"],
                        task_kind=row["task_kind"],
                        state=row["state"],
                        stage=row["stage"],
                        terminal_reason=row["terminal_reason"],
                        parent_result_version=row["parent_result_version"],
                        result_version=row["result_version"],
                        result_kind=row["result_kind"],
                        created_at=row["created_at"],
                        updated_at=row["updated_at"],
                    )
                    for row in run_rows
                ),
                profile_fields=(
                    dict(profile["fields"]) if profile is not None else {}
                ),
            )
        finally:
            await conn.close()

    async def GetWishlistDraft(
        self,
        *,
        principal_id: str,
        result_version: UUID,
    ) -> WishlistDraftReadResult:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                return WishlistDraftReadResult(
                    draft=None,
                    personalized_content_blocked=True,
                    personalized_content_block_reason=block_reason,
                )
            result_owner = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM run_result rr
                    JOIN run r ON r.run_id = rr.run_id
                    WHERE rr.result_version = %s
                      AND rr.result_kind = 'V1_FORMAL'
                      AND r.principal_id = %s
                    """,
                    (result_version, principal_id),
                )
            ).fetchone()
            if result_owner is None:
                raise RunLifecycleError("RESULT_NOT_FOUND")
            row = await (
                await conn.execute(
                    """
                    SELECT draft.draft_version_id, draft.result_version,
                           draft.run_id, draft.release_id, draft.draft_version,
                           draft.selections, draft.risk_summary,
                           draft.session_id, draft.created_at,
                           result.payload AS result_payload
                    FROM wishlist_draft_version AS draft
                    JOIN run_result AS result
                      ON result.result_version = draft.result_version
                    WHERE draft.principal_id = %s
                      AND draft.result_version = %s
                    ORDER BY draft.draft_version DESC
                    LIMIT 1
                    """,
                    (principal_id, result_version),
                )
            ).fetchone()
            if row is None:
                return WishlistDraftReadResult(draft=None)
            draft = self._wishlist_draft_from_row(row)
            if draft.risk is not None or not row.get("result_payload"):
                return WishlistDraftReadResult(draft=draft)
            try:
                risk = await self._summarize_draft_risk(
                    row["result_payload"],
                    draft.groups,
                    release_id=draft.release_id,
                    session_id=row["session_id"],
                )
            except RunLifecycleError as exc:
                log.warning(
                    "无法为历史草稿重算风险摘要: %s",
                    exc.reason,
                )
                return WishlistDraftReadResult(draft=draft)
            return WishlistDraftReadResult(
                draft=replace(draft, risk=risk)
            )
        finally:
            await conn.close()

    async def ListWishlists(
        self,
        *,
        principal_id: str,
        limit: int = 20,
        offset: int = 0,
        status_filter: str = "",
    ) -> WishlistListReadResult:
        if limit < 1 or limit > 100 or offset < 0:
            raise RunLifecycleError("DRAFT_COMMAND_INVALID")
        normalized_filter = status_filter.strip().upper()
        if normalized_filter not in {"", "CURRENT", "SUPERSEDED", "STALE"}:
            raise RunLifecycleError("DRAFT_COMMAND_INVALID")
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                return WishlistListReadResult(
                    wishlists=(),
                    personalized_content_blocked=True,
                    personalized_content_block_reason=block_reason,
                )
            rows = await (
                await conn.execute(
                    """
                    WITH latest AS (
                        SELECT DISTINCT ON (draft.result_version)
                               draft.draft_version_id,
                               draft.result_version,
                               draft.run_id,
                               draft.release_id,
                               draft.draft_version,
                               draft.selections,
                               draft.created_at
                        FROM wishlist_draft_version AS draft
                        WHERE draft.principal_id = %s
                        ORDER BY draft.result_version, draft.draft_version DESC
                    ),
                    classified AS (
                        SELECT latest.*,
                               run.session_id,
                               run.task_input,
                               COALESCE(result_state.status, 'ACTIVE') AS result_state,
                               result_state.reason AS result_state_reason,
                               release.status AS release_status,
                               successor.run_id AS successor_run_id,
                               CASE
                                   WHEN COALESCE(result_state.status, 'ACTIVE') = 'STALE'
                                        OR release.status <> 'PUBLISHED'
                                   THEN 'STALE'
                                   WHEN successor.run_id IS NOT NULL
                                   THEN 'SUPERSEDED'
                                   ELSE 'CURRENT'
                               END AS status
                        FROM latest
                        JOIN run ON run.run_id = latest.run_id
                        JOIN release ON release.release_id = latest.release_id
                        LEFT JOIN LATERAL (
                            SELECT state.status, state.reason
                            FROM run_result_state_event AS state
                            WHERE state.result_version = latest.result_version
                            ORDER BY state.event_id DESC
                            LIMIT 1
                        ) AS result_state ON TRUE
                        LEFT JOIN LATERAL (
                            SELECT child.run_id
                            FROM run AS child
                            JOIN run_result AS child_result
                              ON child_result.run_id = child.run_id
                             AND child_result.result_kind = 'V1_FORMAL'
                            WHERE child.session_id = run.session_id
                              AND child.task_kind = 'REVISE_PLAN'
                              AND child.parent_result_version = latest.result_version
                              AND child.state = 'SUCCEEDED'
                            ORDER BY child.created_at, child.run_id
                            LIMIT 1
                        ) AS successor ON TRUE
                    )
                    SELECT *
                    FROM classified
                    WHERE (%s = '' OR status = %s)
                    ORDER BY created_at DESC, result_version
                    LIMIT %s OFFSET %s
                    """,
                    (principal_id, normalized_filter, normalized_filter, limit, offset),
                )
            ).fetchall()
        finally:
            await conn.close()
        items: list[WishlistSummary] = []
        for row in rows:
            task_input = row["task_input"] or {}
            application_year = int(task_input.get("application_year") or 0)
            category = str(task_input.get("category") or "")
            batch = str(task_input.get("batch") or "")
            stale_reason = row["result_state_reason"]
            if row["status"] == "STALE" and not stale_reason:
                stale_reason = "RELEASE_REVOKED"
            title_parts = [
                str(application_year) if application_year else "",
                category,
                batch,
                "志愿表",
            ]
            items.append(
                WishlistSummary(
                    draft_version_id=row["draft_version_id"],
                    result_version=row["result_version"],
                    run_id=row["run_id"],
                    release_id=row["release_id"],
                    draft_version=int(row["draft_version"]),
                    title=" ".join(value for value in title_parts if value),
                    application_year=application_year,
                    category=category,
                    batch=batch,
                    group_count=len(row["selections"]),
                    major_count=sum(
                        len(group.get("major_codes") or ())
                        for group in row["selections"]
                    ),
                    status=row["status"],
                    stale_reason=stale_reason,
                    successor_run_id=row["successor_run_id"],
                    saved_at=row["created_at"],
                )
            )
        return WishlistListReadResult(wishlists=tuple(items))

    async def SaveWishlistDraft(
        self,
        *,
        principal_id: str,
        result_version: UUID,
        expected_version: int,
        idempotency_key: str,
        groups: tuple[WishlistDraftGroup, ...],
    ) -> WishlistDraft:
        if not idempotency_key.strip() or expected_version < 0:
            raise RunLifecycleError("DRAFT_COMMAND_INVALID")
        normalized = self._normalize_draft_groups(groups)
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                raise RunLifecycleError(block_reason)
            async with conn.transaction():
                await (
                    await conn.execute(
                        """
                        SELECT pg_advisory_xact_lock(hashtext(%s))
                        """,
                        (f"{principal_id}|{result_version}",),
                    )
                ).fetchone()
                result_row = await (
                    await conn.execute(
                        """
                        SELECT rr.run_id, rr.release_id, r.session_id, rr.payload,
                               rel.status AS release_status,
                               result_state.status AS result_state
                        FROM run_result rr
                        JOIN run r ON r.run_id = rr.run_id
                        JOIN release rel ON rel.release_id = rr.release_id
                        LEFT JOIN LATERAL (
                            SELECT state.status
                            FROM run_result_state_event state
                            WHERE state.result_version = rr.result_version
                            ORDER BY state.event_id DESC
                            LIMIT 1
                        ) result_state ON TRUE
                        WHERE rr.result_version = %s
                          AND rr.result_kind = 'V1_FORMAL'
                          AND r.principal_id = %s
                        """,
                        (result_version, principal_id),
                    )
                ).fetchone()
                if result_row is None:
                    raise RunLifecycleError("RESULT_NOT_FOUND")
                if result_row["release_status"] != "PUBLISHED":
                    raise RunLifecycleError("RELEASE_REVOKED")
                if result_row["result_state"] == "STALE":
                    raise RunLifecycleError("RESULT_STALE")
                validated = self._validate_draft_selections(
                    result_row["payload"],
                    normalized,
                )
                request_sha256 = sha256_payload(
                    {
                        "result_version": str(result_version),
                        "groups": [
                            {
                                "university_code": group.university_code,
                                "major_group": group.major_group,
                                "major_codes": list(group.major_codes),
                            }
                            for group in validated
                        ],
                    }
                )
                replayed = await (
                    await conn.execute(
                        """
                        SELECT draft_version_id, result_version, run_id,
                               release_id, draft_version, selections,
                               risk_summary, request_sha256, created_at
                        FROM wishlist_draft_version
                        WHERE principal_id = %s
                          AND result_version = %s
                          AND idempotency_key = %s
                        """,
                        (
                            principal_id,
                            result_version,
                            idempotency_key,
                        ),
                    )
                ).fetchone()
                if replayed is not None:
                    if replayed["request_sha256"] != request_sha256:
                        raise RunLifecycleError("IDEMPOTENCY_CONFLICT")
                    return self._wishlist_draft_from_row(replayed)
                latest = await (
                    await conn.execute(
                        """
                        SELECT draft_version_id, result_version, run_id,
                               release_id, draft_version, selections,
                               risk_summary, idempotency_key, request_sha256,
                               created_at
                        FROM wishlist_draft_version
                        WHERE principal_id = %s AND result_version = %s
                        ORDER BY draft_version DESC
                        LIMIT 1
                        """,
                        (principal_id, result_version),
                    )
                ).fetchone()
                current_version = (
                    int(latest["draft_version"]) if latest is not None else 0
                )
                if current_version != expected_version:
                    raise RunLifecycleError(
                        "DRAFT_VERSION_CONFLICT",
                        f"current draft version is {current_version}",
                    )
                risk = await self._summarize_draft_risk(
                    result_row["payload"],
                    validated,
                    release_id=result_row["release_id"],
                    session_id=result_row["session_id"],
                )
                draft_version_id = uuid4()
                draft_version = current_version + 1
                row = await (
                    await conn.execute(
                        """
                        INSERT INTO wishlist_draft_version (
                            draft_version_id, principal_id, session_id,
                            run_id, result_version, release_id,
                            draft_version, selections, risk_summary,
                            idempotency_key, request_sha256
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING draft_version_id, result_version, run_id,
                                  release_id, draft_version, selections,
                                  risk_summary, created_at
                        """,
                        (
                            draft_version_id,
                            principal_id,
                            result_row["session_id"],
                            result_row["run_id"],
                            result_version,
                            result_row["release_id"],
                            draft_version,
                            Jsonb([
                                {
                                    "university_code": group.university_code,
                                    "major_group": group.major_group,
                                    "major_codes": list(group.major_codes),
                                }
                                for group in validated
                            ]),
                            Jsonb(self._draft_risk_payload(risk)),
                            idempotency_key,
                            request_sha256,
                        ),
                    )
                ).fetchone()
                return self._wishlist_draft_from_row(row)
        finally:
            await conn.close()

    async def PreviewWishlistDraftRisk(
        self,
        *,
        principal_id: str,
        result_version: UUID,
        groups: tuple[WishlistDraftGroup, ...],
    ) -> WishlistDraftRiskPreview:
        normalized = self._normalize_draft_groups(groups)
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                raise RunLifecycleError(block_reason)
            result_row = await (
                await conn.execute(
                    """
                    SELECT rr.run_id, rr.release_id, r.session_id, rr.payload,
                           rel.status AS release_status,
                           result_state.status AS result_state
                    FROM run_result rr
                    JOIN run r ON r.run_id = rr.run_id
                    JOIN release rel ON rel.release_id = rr.release_id
                    LEFT JOIN LATERAL (
                        SELECT state.status
                        FROM run_result_state_event state
                        WHERE state.result_version = rr.result_version
                        ORDER BY state.event_id DESC
                        LIMIT 1
                    ) result_state ON TRUE
                    WHERE rr.result_version = %s
                      AND rr.result_kind = 'V1_FORMAL'
                      AND r.principal_id = %s
                    """,
                    (result_version, principal_id),
                )
            ).fetchone()
        finally:
            await conn.close()
        if result_row is None:
            raise RunLifecycleError("RESULT_NOT_FOUND")
        if result_row["release_status"] != "PUBLISHED":
            raise RunLifecycleError("RELEASE_REVOKED")
        if result_row["result_state"] == "STALE":
            raise RunLifecycleError("RESULT_STALE")
        validated = self._validate_draft_selections(
            result_row["payload"],
            normalized,
        )
        risk = await self._summarize_draft_risk(
            result_row["payload"],
            validated,
            release_id=result_row["release_id"],
            session_id=result_row["session_id"],
        )
        warnings = []
        if not risk.safe_guard_ok:
            warnings.append("SAFE_GUARD_SHORTFALL")
        if risk.slip_rate >= DRAFT_HIGH_SLIP_RATE:
            warnings.append("HIGH_SLIP_RATE")
        return WishlistDraftRiskPreview(
            risk=risk,
            requires_confirmation=bool(warnings),
            warning_codes=tuple(warnings),
        )

    async def ListWishlistHistory(
        self,
        *,
        principal_id: str,
        result_version: UUID,
    ) -> WishlistHistoryReadResult:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                return WishlistHistoryReadResult(
                    drafts=(),
                    personalized_content_blocked=True,
                    personalized_content_block_reason=block_reason,
                )
            rows = await (
                await conn.execute(
                    """
                    SELECT draft.draft_version_id, draft.result_version,
                           draft.run_id, draft.release_id, draft.draft_version,
                           draft.selections, draft.risk_summary,
                           draft.created_at
                    FROM wishlist_draft_version AS draft
                    JOIN run AS run ON run.run_id = draft.run_id
                    WHERE draft.principal_id = %s
                      AND draft.result_version = %s
                      AND run.principal_id = %s
                    ORDER BY draft.draft_version DESC
                    """,
                    (principal_id, result_version, principal_id),
                )
            ).fetchall()
        finally:
            await conn.close()
        if not rows:
            raise RunLifecycleError("RESULT_NOT_FOUND")
        return WishlistHistoryReadResult(
            drafts=tuple(
                self._wishlist_draft_from_row(row) for row in rows
            )
        )

    async def RestoreWishlistDraftVersion(
        self,
        *,
        principal_id: str,
        result_version: UUID,
        draft_version: int,
        idempotency_key: str,
    ) -> WishlistDraft:
        if draft_version < 1 or not idempotency_key.strip():
            raise RunLifecycleError("DRAFT_COMMAND_INVALID")
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            block_reason = await global_health_content_block_reason(
                conn,
                principal_id=principal_id,
            )
            if block_reason:
                raise RunLifecycleError(block_reason)
            source = await (
                await conn.execute(
                    """
                    SELECT draft.draft_version_id, draft.result_version,
                           draft.run_id, draft.release_id, draft.draft_version,
                           draft.selections, draft.risk_summary,
                           draft.created_at
                    FROM wishlist_draft_version AS draft
                    JOIN run AS run ON run.run_id = draft.run_id
                    WHERE draft.principal_id = %s
                      AND draft.result_version = %s
                      AND draft.draft_version = %s
                      AND run.principal_id = %s
                    """,
                    (
                        principal_id,
                        result_version,
                        draft_version,
                        principal_id,
                    ),
                )
            ).fetchone()
            latest = await (
                await conn.execute(
                    """
                    SELECT draft_version
                    FROM wishlist_draft_version
                    WHERE principal_id = %s AND result_version = %s
                    ORDER BY draft_version DESC
                    LIMIT 1
                    """,
                    (principal_id, result_version),
                )
            ).fetchone()
        finally:
            await conn.close()
        if source is None:
            raise RunLifecycleError("RESULT_NOT_FOUND")
        source_draft = self._wishlist_draft_from_row(source)
        return await self.SaveWishlistDraft(
            principal_id=principal_id,
            result_version=result_version,
            expected_version=(
                int(latest["draft_version"]) if latest is not None else 0
            ),
            idempotency_key=idempotency_key,
            groups=source_draft.groups,
        )

    async def DeleteWishlist(
        self,
        *,
        principal_id: str,
        result_version: UUID,
        request_id: str,
    ) -> WishlistDeletionReceipt:
        if not request_id.strip():
            raise RunLifecycleError("DRAFT_COMMAND_INVALID")
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"wishlist-delete:{principal_id}:{result_version}",),
                )
                existing = await (
                    await conn.execute(
                        """
                        SELECT request_id
                        FROM wishlist_deletion
                        WHERE principal_id = %s AND result_version = %s
                        """,
                        (principal_id, result_version),
                    )
                ).fetchone()
                if existing is not None:
                    return WishlistDeletionReceipt(
                        deleted=True,
                        request_id=existing["request_id"],
                    )
                owner = await (
                    await conn.execute(
                        """
                        SELECT rr.run_id
                        FROM run_result AS rr
                        JOIN run AS run ON run.run_id = rr.run_id
                        WHERE rr.result_version = %s
                          AND rr.result_kind = 'V1_FORMAL'
                          AND run.principal_id = %s
                        """,
                        (result_version, principal_id),
                    )
                ).fetchone()
                if owner is None:
                    raise RunLifecycleError("RESULT_NOT_FOUND")
                await conn.execute(
                    """
                    INSERT INTO wishlist_deletion (
                        principal_id, result_version, run_id, request_id
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (principal_id, result_version, owner["run_id"], request_id),
                )
                await conn.execute(
                    """
                    DELETE FROM wishlist_draft_version
                    WHERE principal_id = %s AND result_version = %s
                    """,
                    (principal_id, result_version),
                )
                return WishlistDeletionReceipt(
                    deleted=True,
                    request_id=request_id,
                )
        finally:
            await conn.close()

    async def RevokeSensitiveConsent(self, *, principal_id: str) -> int:
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            result = await conn.execute(
                """
                UPDATE consent_record
                SET revoked_at = COALESCE(revoked_at, NOW())
                WHERE principal_id = %s
                  AND purpose = 'SENSITIVE_ELIGIBILITY_EVALUATION'
                  AND revoked_at IS NULL
                """,
                (principal_id,),
            )
            return result.rowcount
        finally:
            await conn.close()

    async def GetGlobalHealthPrerequisiteState(
        self,
        *,
        principal_id: str,
    ) -> GlobalHealthPrerequisiteView:
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(
                conn,
                principal_id,
            )
            return await load_global_health_prerequisite_view(
                conn,
                principal_id=principal_id,
            )
        finally:
            await conn.close()

    async def SubmitGlobalHealthPrerequisiteAnswer(
        self,
        *,
        principal_id: str,
        answer: str,
        idempotency_key: str,
    ) -> GlobalHealthPrerequisiteView:
        if not str(idempotency_key or "").strip():
            raise RunLifecycleError("IDEMPOTENCY_KEY_REQUIRED")
        try:
            desired_state = normalize_global_health_answer(
                answer,
                allow_clear=True,
            )
        except ValueError as exc:
            raise RunLifecycleError(
                "GLOBAL_HEALTH_ANSWER_INVALID"
            ) from exc
        conn = await self._connect()
        try:
            async with conn.transaction():
                await conn.execute(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtextextended(%s, 0)
                    )
                    """,
                    (global_health_state_lock_key(principal_id),),
                )
                await self._raise_if_principal_unavailable(
                    conn,
                    principal_id,
                )
                previous_target = (
                    await load_global_health_transition_target(
                        conn,
                        principal_id=principal_id,
                        idempotency_key=idempotency_key.strip(),
                    )
                )
                if previous_target is not None:
                    if previous_target != desired_state:
                        raise RunLifecycleError(
                            "GLOBAL_HEALTH_STATE_CONFLICT"
                        )
                    return (
                        await load_global_health_prerequisite_view(
                            conn,
                            principal_id=principal_id,
                        )
                    )
                existing = await load_global_health_state(
                    conn,
                    principal_id=principal_id,
                )
                if desired_state == GLOBAL_HEALTH_STATE_UNCONFIRMED:
                    await clear_global_health_state(
                        conn,
                        principal_id=principal_id,
                    )
                    await store_global_health_transition(
                        conn,
                        principal_id=principal_id,
                        idempotency_key=idempotency_key.strip(),
                        target_state=desired_state,
                    )
                    return (
                        await load_global_health_prerequisite_view(
                            conn,
                            principal_id=principal_id,
                        )
                    )
                try:
                    policy = await load_active_global_health_policy(
                        conn
                    )
                except GlobalHealthPolicyUnavailable as exc:
                    if existing is None:
                        raise RunLifecycleError(
                            GLOBAL_HEALTH_POLICY_UNAVAILABLE
                        ) from exc
                    policy_identity_id = (
                        existing.policy_identity_id
                    )
                    policy_revision_id = (
                        existing.policy_revision_id
                    )
                    revision_sha256 = existing.revision_sha256
                    question_version = existing.question_version
                else:
                    policy_identity_id = policy.policy_identity_id
                    policy_revision_id = policy.revision_id
                    revision_sha256 = policy.revision_sha256
                    question_version = GLOBAL_HEALTH_QUESTION_VERSION
                await store_global_health_state(
                    conn,
                    principal_id=principal_id,
                    state=desired_state,
                    policy_identity_id=policy_identity_id,
                    policy_revision_id=policy_revision_id,
                    revision_sha256=revision_sha256,
                    question_version=question_version,
                )
                await store_global_health_transition(
                    conn,
                    principal_id=principal_id,
                    idempotency_key=idempotency_key.strip(),
                    target_state=desired_state,
                    policy_identity_id=policy_identity_id,
                    policy_revision_id=policy_revision_id,
                    revision_sha256=revision_sha256,
                    question_version=question_version,
                )
                return (
                    await load_global_health_prerequisite_view(
                        conn,
                        principal_id=principal_id,
                    )
                )
        finally:
            await conn.close()

    async def GrantSensitiveConsent(self, *, principal_id: str) -> str:
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            active = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM consent_record
                    WHERE principal_id = %s
                      AND purpose = %s
                      AND policy_version = %s
                      AND %s = ANY(data_classes)
                      AND revoked_at IS NULL
                    LIMIT 1
                    """,
                    (
                        principal_id,
                        CONSENT_PURPOSE,
                        self._consent_policy_version,
                        CONSENT_DATA_CLASS,
                    ),
                )
            ).fetchone()
            if active is None:
                await conn.execute(
                    """
                    INSERT INTO consent_record (
                        consent_id, principal_id, purpose, data_classes,
                        policy_version, granted_at, guardian_ack_recorded
                    ) VALUES (%s, %s, %s, %s, %s, NOW(), FALSE)
                    """,
                    (
                        uuid4(),
                        principal_id,
                        CONSENT_PURPOSE,
                        [CONSENT_DATA_CLASS],
                        self._consent_policy_version,
                    ),
                )
            return self._consent_policy_version
        finally:
            await conn.close()

    @staticmethod
    def _normalize_draft_groups(
        groups: tuple[WishlistDraftGroup, ...],
    ) -> tuple[WishlistDraftGroup, ...]:
        if not 1 <= len(groups) <= 45:
            raise RunLifecycleError("DRAFT_SELECTION_INVALID")
        normalized = []
        seen_groups: set[tuple[str, str]] = set()
        for group in groups:
            university_code = group.university_code.strip()
            major_group = group.major_group.strip()
            major_codes = tuple(code.strip() for code in group.major_codes)
            if (
                not university_code
                or not major_group
                or not 1 <= len(major_codes) <= 6
                or any(not code for code in major_codes)
                or len(set(major_codes)) != len(major_codes)
            ):
                raise RunLifecycleError("DRAFT_SELECTION_INVALID")
            identity = (university_code, major_group)
            if identity in seen_groups:
                raise RunLifecycleError("DRAFT_SELECTION_INVALID")
            seen_groups.add(identity)
            normalized.append(WishlistDraftGroup(
                university_code=university_code,
                major_group=major_group,
                major_codes=major_codes,
            ))
        return tuple(normalized)

    @staticmethod
    def _validate_draft_selections(
        result_payload: dict[str, Any],
        groups: tuple[WishlistDraftGroup, ...],
    ) -> tuple[WishlistDraftGroup, ...]:
        sections = (
            (result_payload or {}).get("report", {}).get("sections", ())
        )
        candidate_groups: dict[tuple[str, str], dict[str, Any]] = {}
        for section in sections:
            if not str(section.get("section_key", "")).startswith("candidate:"):
                continue
            university_code = str(section.get("university_code") or "")
            major_group = str(section.get("major_group") or "")
            if not university_code or not major_group:
                raise RunLifecycleError("REPORT_STRUCTURED_MAJORS_MISSING")
            identity = (university_code, major_group)
            majors = {
                str(major.get("major_code") or ""): major
                for major in section.get("majors", ())
            }
            if not majors:
                raise RunLifecycleError("REPORT_STRUCTURED_MAJORS_MISSING")
            candidate_groups[identity] = {
                "final_rank": int(section.get("final_rank") or 0),
                "majors": majors,
                "university_name": str(
                    section.get("university_name") or ""
                ),
            }
        if not candidate_groups:
            raise RunLifecycleError("REPORT_STRUCTURED_MAJORS_MISSING")
        validated = []
        for group in groups:
            identity = (group.university_code, group.major_group)
            candidate = candidate_groups.get(identity)
            if candidate is None:
                raise RunLifecycleError("DRAFT_SELECTION_INVALID")
            for code in group.major_codes:
                major = candidate["majors"].get(code)
                if (
                    major is None
                    or not bool(major.get("selectable", False))
                ):
                    raise RunLifecycleError("DRAFT_SELECTION_INVALID")
            validated.append(group)
        return tuple(validated)

    async def _summarize_draft_risk(
        self,
        result_payload: dict[str, Any],
        groups: tuple[WishlistDraftGroup, ...],
        *,
        release_id: str,
        session_id: UUID,
    ) -> WishlistDraftRisk:
        if self._algo_client is None:
            raise RunLifecycleError(
                "DEPENDENCY_UNAVAILABLE",
                "svc-algo 不可用，无法计算草稿风险",
            )
        risk_groups = self._draft_risk_groups(result_payload, groups)
        request = algo_pb2.SummarizeWishlistDraftRequest(
            trace=common_pb2.Trace(
                trace_id=release_id,
                session_id=str(session_id),
                node="wishlist_draft_risk",
            ),
            release_id=release_id,
            groups=risk_groups,
        )
        try:
            reply = await self._algo_client.SummarizeWishlistDraft(request)
        except grpc.RpcError as exc:
            reason = grpc_error_reason(exc)
            if reason == "INVALID_CANDIDATE":
                raise RunLifecycleError(
                    "DRAFT_SELECTION_INVALID",
                    "草稿风险输入非法",
                ) from exc
            raise RunLifecycleError(
                "DEPENDENCY_UNAVAILABLE",
                f"svc-algo 不可用: {exc.code().name}",
            ) from exc
        if not reply.HasField("summary"):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "svc-algo 未返回草稿风险摘要",
            )
        summary = reply.summary
        if summary.group_count != len(groups):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "草稿风险摘要组数不一致",
            )
        if (
            min(
                summary.rush_count,
                summary.stable_count,
                summary.safe_tier_count,
                summary.safe_guard_count,
                summary.safe_guard_target,
            )
            < 0
            or not 0 <= summary.slip_rate <= 1
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "草稿风险摘要数值非法",
            )
        expected = None
        if summary.HasField("expected_satisfaction"):
            expected = float(summary.expected_satisfaction)
            if not 0 <= expected <= 1:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "草稿期望满意度非法",
                )
        return WishlistDraftRisk(
            group_count=summary.group_count,
            rush_count=summary.rush_count,
            stable_count=summary.stable_count,
            safe_tier_count=summary.safe_tier_count,
            safe_guard_count=summary.safe_guard_count,
            safe_guard_target=summary.safe_guard_target,
            safe_guard_ok=bool(summary.safe_guard_ok),
            slip_rate=float(summary.slip_rate),
            expected_satisfaction=expected,
        )

    @staticmethod
    def _draft_risk_groups(
        result_payload: dict[str, Any],
        groups: tuple[WishlistDraftGroup, ...],
    ) -> list[Any]:
        sections = (
            (result_payload or {}).get("report", {}).get("sections", ())
        )
        by_identity: dict[tuple[str, str], dict[str, Any]] = {}
        for section in sections:
            if not str(section.get("section_key", "")).startswith("candidate:"):
                continue
            identity = (
                str(section.get("university_code") or ""),
                str(section.get("major_group") or ""),
            )
            by_identity[identity] = section
        result = []
        for group in groups:
            section = by_identity.get(
                (group.university_code, group.major_group)
            )
            if section is None:
                raise RunLifecycleError("DRAFT_SELECTION_INVALID")
            probability = section.get("probability")
            category = str(section.get("strategy_tier") or "")
            if (
                not isinstance(probability, (int, float))
                or isinstance(probability, bool)
                or not 0.01 <= float(probability) <= 0.99
                or category not in {"冲", "稳", "保"}
            ):
                raise RunLifecycleError(
                    "REPORT_STRUCTURED_MAJORS_MISSING",
                )
            item = algo_pb2.DraftGroupRiskInput(
                university_code=group.university_code,
                major_group=group.major_group,
                probability=float(probability),
                category=category,
            )
            utility = section.get("utility_score")
            if utility is not None:
                if (
                    not isinstance(utility, (int, float))
                    or isinstance(utility, bool)
                    or not 0 <= float(utility) <= 1
                ):
                    raise RunLifecycleError("REPORT_STRUCTURED_MAJORS_MISSING")
                item.utility_score = float(utility)
            result.append(item)
        return result

    @staticmethod
    def _draft_risk_payload(risk: WishlistDraftRisk) -> dict[str, Any]:
        return {
            "group_count": risk.group_count,
            "rush_count": risk.rush_count,
            "stable_count": risk.stable_count,
            "safe_tier_count": risk.safe_tier_count,
            "safe_guard_count": risk.safe_guard_count,
            "safe_guard_target": risk.safe_guard_target,
            "safe_guard_ok": risk.safe_guard_ok,
            "slip_rate": risk.slip_rate,
            "expected_satisfaction": risk.expected_satisfaction,
        }

    @staticmethod
    def _draft_risk_from_dict(value: Any) -> WishlistDraftRisk | None:
        if not isinstance(value, dict):
            return None
        count_fields = (
            "group_count",
            "rush_count",
            "stable_count",
            "safe_tier_count",
            "safe_guard_count",
            "safe_guard_target",
        )
        counts = {}
        for field in count_fields:
            raw = value.get(field)
            if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0:
                return None
            counts[field] = raw
        slip_rate = value.get("slip_rate")
        if (
            not isinstance(slip_rate, (int, float))
            or isinstance(slip_rate, bool)
            or not 0 <= float(slip_rate) <= 1
            or not isinstance(value.get("safe_guard_ok"), bool)
        ):
            return None
        expected = value.get("expected_satisfaction")
        if expected is not None and (
            not isinstance(expected, (int, float))
            or isinstance(expected, bool)
            or not 0 <= float(expected) <= 1
        ):
            return None
        return WishlistDraftRisk(
            **counts,
            safe_guard_ok=value["safe_guard_ok"],
            slip_rate=float(slip_rate),
            expected_satisfaction=(
                float(expected) if expected is not None else None
            ),
        )

    @staticmethod
    def _wishlist_draft_from_row(row: dict[str, Any]) -> WishlistDraft:
        groups = tuple(
            WishlistDraftGroup(
                university_code=str(item.get("university_code") or ""),
                major_group=str(item.get("major_group") or ""),
                major_codes=tuple(
                    str(code)
                    for code in item.get("major_codes", ())
                ),
            )
            for item in row["selections"]
        )
        return WishlistDraft(
            draft_version_id=row["draft_version_id"],
            result_version=row["result_version"],
            run_id=row["run_id"],
            release_id=row["release_id"],
            draft_version=int(row["draft_version"]),
            groups=groups,
            created_at=row["created_at"],
            risk=RunLifecycle._draft_risk_from_dict(
                row.get("risk_summary")
            ),
        )

    async def SubmitConversationMessage(
        self,
        *,
        principal_id: str,
        session_id: UUID,
        profile: StructuredProfileInput,
        parent_result_version: UUID,
        message_text: str,
        idempotency_key: str,
        region_answer: RegionAnswer | None = None,
    ) -> ConversationSubmission:
        text = message_text.strip()
        if not text:
            raise RunLifecycleError("MESSAGE_REQUIRED")
        safety_message = self._safety_response(text)
        if safety_message is not None:
            return await self._conversation_only_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                status="safety_support",
                assistant_message=safety_message,
            )
        if _requests_unsupported_special_plan(text):
            return await self._conversation_only_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                status="out_of_scope",
                assistant_message=(
                    "当前版本暂不支持艺术类、体育类、定向类招生，以及"
                    "国家专项、地方专项和高校专项计划，"
                    "不会生成包含这些招生类型或专项计划的志愿方案。"
                    "这表示系统暂未覆盖，不代表你不具备专项报考资格。"
                    "如果你愿意改看普通本科计划，请回复“改看普通本科计划”。"
                ),
            )
        if _ACCEPT_REGULAR_PLAN_PATTERN.search(text):
            return await self._conversation_only_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                status="clarification_resolved",
                assistant_message=(
                    "可以按普通本科计划继续。请直接补充你希望保留的"
                    "专业、城市、学校层次或冲稳保条件。"
                ),
            )
        write_guard_signal = detect_inquiry_write_guard(text)
        if (
            write_guard_signal.detected
            and region_answer is None
        ):
            has_valid_subquestion = (
                self._conversation_decision(text)
                in {"EXPLAIN_RESULT", "REVISE_PLAN"}
                or question_requires_report_facts(text)
                or question_requires_policy_evidence(text)
            )
            guard_decision = (
                "ALLOW_VALID_SUBQUESTION"
                if has_valid_subquestion
                else "REFUSED"
            )
            logger.warning(
                "security_event=%s principal_id=%s session_id=%s "
                "decision=%s reason_codes=%s",
                INQUIRY_WRITE_GUARD_EVENT,
                principal_id,
                session_id,
                guard_decision,
                ",".join(write_guard_signal.reason_codes),
            )
            if not has_valid_subquestion:
                return await self._conversation_only_response(
                    principal_id=principal_id,
                    session_id=session_id,
                    message_text=text,
                    idempotency_key=idempotency_key,
                    status="refused",
                    assistant_message=_READONLY_WRITE_REFUSAL_MESSAGE,
                    intent_decision="REFUSED",
                )
        # 客户端画像仅作旧协议兼容占位；修订和解释始终从父结果的确认版本取基线。
        profile = await self._parent_result_profile(
            principal_id=principal_id,
            session_id=session_id,
            parent_result_version=parent_result_version,
        )
        active_region = await self._active_region_clarification(
            principal_id=principal_id,
            session_id=session_id,
        )
        if active_region is None and region_answer is None:
            active_report_clarification = (
                await self._active_report_explanation_clarification(
                    principal_id=principal_id,
                    session_id=session_id,
                )
            )
            if active_report_clarification is not None:
                can_resume = (
                    active_report_clarification[
                        "parent_result_version"
                    ]
                    == parent_result_version
                    and active_report_clarification["expires_at"]
                    > self._clock()
                    and self._conversation_decision(text)
                    == "CLARIFY"
                )
                if can_resume:
                    receipt = await self.ResumeRun(
                        ResumeRunCommand(
                            principal_id=principal_id,
                            run_id=active_report_clarification[
                                "run_id"
                            ],
                            interrupt_id=(
                                active_report_clarification[
                                    "interrupt_id"
                                ]
                            ),
                            expected_state_version=(
                                active_report_clarification[
                                    "state_version"
                                ]
                            ),
                            profile_version=None,
                            answer=NaturalLanguageAnswer(
                                text=text,
                            ),
                            idempotency_key=idempotency_key,
                        )
                    )
                    return ConversationSubmission(
                        session_id=receipt.session_id,
                        run_id=receipt.run_id,
                        task_kind="EXPLAIN_RESULT",
                        status="accepted",
                        assistant_message=(
                            "正在核对当前报告事实并检索关联证据。"
                        ),
                    )
                await self.CancelRun(
                    CancelRunCommand(
                        principal_id=principal_id,
                        run_id=active_report_clarification[
                            "run_id"
                        ],
                        idempotency_key=idempotency_key,
                    )
                )
        region_resolution_metadata: dict[str, Any] | None = None
        if region_answer is not None:
            if active_region is None:
                raise RunLifecycleError("REGION_CLARIFICATION_NOT_FOUND")
            clarification = active_region["clarification"]
            if region_answer.clarification_id != clarification["clarification_id"]:
                raise RunLifecycleError("REGION_CLARIFICATION_CONFLICT")
            parent_context = await self._parent_result_context(
                principal_id=principal_id,
                session_id=session_id,
                parent_result_version=parent_result_version,
            )
            if parent_context is None:
                raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
            release_id = parent_context[0]
            catalog = await self._region_catalog(release_id)
            try:
                provinces = validate_region_answer(
                    catalog=catalog,
                    catalog_version=region_answer.catalog_version,
                    provinces=region_answer.provinces,
                    preset_ids=region_answer.preset_ids,
                    cancel_region_restriction=(
                        region_answer.cancel_region_restriction
                    ),
                )
            except MacroRegionError as exc:
                if exc.reason == "REGION_ANSWER_INVALID":
                    return await self._region_clarification_response(
                        principal_id=principal_id,
                        session_id=session_id,
                        message_text=text,
                        idempotency_key=idempotency_key,
                        clarification=clarification,
                        assistant_message=(
                            "我没能确认这次省份选择。请重新选择具体省份；"
                            "如果确实不想继续追问，请明确选择“取消该地域限制”。"
                        ),
                    )
                raise RunLifecycleError(exc.reason) from exc
            region_resolution_metadata = {
                "region_clarification_id": clarification["clarification_id"],
                "selected_preset_ids": list(region_answer.preset_ids),
                "region_catalog_version": catalog.version,
                "resolved_provinces": list(provinces),
            }
            if region_answer.cancel_region_restriction:
                return await self._conversation_only_response(
                    principal_id=principal_id,
                    session_id=session_id,
                    message_text=text,
                    idempotency_key=idempotency_key,
                    status="clarification_resolved",
                    assistant_message=(
                        "已取消这次地域限制；当前方案保持不变。"
                        "你可以继续提出其他筛选条件。"
                    ),
                    user_metadata={
                        "resolves_region_clarification_id": (
                            clarification["clarification_id"]
                        ),
                        **region_resolution_metadata,
                    },
                )
            revised_profile = self._apply_resolved_region_to_profile(
                profile,
                operation=clarification["operation"],
                provinces=provinces,
            )
            decision = "REVISE_PLAN"
        elif active_region is not None:
            clarification = active_region["clarification"]
            if self._cancels_region_restriction(text):
                return await self._conversation_only_response(
                    principal_id=principal_id,
                    session_id=session_id,
                    message_text=text,
                    idempotency_key=idempotency_key,
                    status="clarification_resolved",
                    assistant_message=(
                        "已取消这次地域限制；当前方案保持不变。"
                        "你可以继续提出其他筛选条件。"
                    ),
                    user_metadata={
                        "resolves_region_clarification_id": (
                            clarification["clarification_id"]
                        )
                    },
                )
            return await self._region_clarification_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                clarification=clarification,
                assistant_message=(
                    "还需要先确认具体省份：你不想去哪些省份？"
                    "可以多选省份，也可以使用上方的大区快捷组。"
                ),
            )
        else:
            macro_region = detect_macro_region(text)
            if macro_region is not None:
                parent_context = await self._parent_result_context(
                    principal_id=principal_id,
                    session_id=session_id,
                    parent_result_version=parent_result_version,
                )
                if parent_context is None:
                    raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
                catalog = await self._region_catalog(parent_context[0])
                clarification = clarification_payload(
                    clarification_id=str(uuid4()),
                    expression=macro_region,
                    catalog=catalog,
                )
                return await self._region_clarification_response(
                    principal_id=principal_id,
                    session_id=session_id,
                    message_text=text,
                    idempotency_key=idempotency_key,
                    clarification=clarification,
                    assistant_message=self._region_question(macro_region.term),
                )
            revised_profile = profile
        decision = (
            "REVISE_PLAN"
            if region_answer is not None
            else self._conversation_decision(text)
        )
        if (
            decision == "REVISE_PLAN"
            and region_answer is None
            and (
                question_requires_policy_evidence(text)
                or question_requires_report_facts(text)
            )
        ):
            # 同一句里既问只读事实又要求改方案时，先完成只读回答，
            # 修改动作只能通过结果里的 HANDOFF_REVISE_PLAN 交接。
            decision = "EXPLAIN_RESULT"
        more_rush_requested = self._requests_more_rush(text)
        llm_patch: dict[str, Any] | None = None
        intent_degraded_reason: str | None = None
        intent = None
        readonly_proposed_capabilities: dict[str, Any] = {}
        if region_answer is not None:
            more_rush_requested = False
        if decision == "REVISE_PLAN":
            if region_answer is None:
                revised_profile = self._apply_conversation_constraints(
                    profile,
                    text,
                )
            if more_rush_requested:
                revised_profile = replace(
                    revised_profile,
                    risk_appetite="aggressive",
                    allocation_request="MORE_RUSH",
                )
            if revised_profile == profile:
                decision = "CLARIFY"

        if decision == "CLARIFY" and self._conversation_intent_classifier is not None:
            parent_context = await self._parent_result_context(
                principal_id=principal_id,
                session_id=session_id,
                parent_result_version=parent_result_version,
            )
            if parent_context:
                (
                    release_id,
                    parent_run_id,
                    rush_count,
                    stable_count,
                    safe_count,
                ) = parent_context
                try:
                    intent = (
                        await self._conversation_intent_classifier.classify(
                            ConversationIntentRequest(
                                principal_id=principal_id,
                                session_id=str(session_id),
                                run_id=str(parent_run_id),
                                request_id=idempotency_key,
                                parent_result_version=str(
                                    parent_result_version
                                ),
                                release_id=release_id,
                                message_text=text,
                                risk_appetite=(
                                    profile.risk_appetite or "balanced"
                                ),
                                rush_count=rush_count,
                                stable_count=stable_count,
                                safe_count=safe_count,
                            )
                        )
                    )
                except Exception as exc:
                    intent = None
                    intent_degraded_reason = "LLM_UNAVAILABLE"
                    logger.warning(
                        "conversation intent deterministic fallback: %s",
                        type(exc).__name__,
                    )
                if intent is not None:
                    decision = intent.decision
                    if intent.requires_report_facts:
                        readonly_proposed_capabilities[
                            "report_fact_required"
                        ] = True
                    if intent.requires_policy_evidence:
                        readonly_proposed_capabilities[
                            "policy_required"
                        ] = True
                    if intent.policy_scope_proposal:
                        readonly_proposed_capabilities[
                            "policy_scope_proposal"
                        ] = intent.policy_scope_proposal
                    if (
                        decision in {"CLARIFY", "EXPLAIN_RESULT"}
                        and readonly_proposed_capabilities
                    ):
                        decision = "EXPLAIN_RESULT"
                    if decision == "REVISE_PLAN" and (
                        readonly_proposed_capabilities
                        or question_requires_policy_evidence(text)
                        or question_requires_report_facts(text)
                    ):
                        # 模型补充的只读能力与只读事实必须和修改意图取
                        # 保守并集；先回答只读问题，修改只能走服务端交接。
                        decision = "EXPLAIN_RESULT"
                    if decision == "REVISE_PLAN":
                        llm_patch = intent.patch
                        try:
                            revised_profile = self._apply_conversation_patch(
                                profile,
                                llm_patch,
                            )
                        except RunLifecycleError:
                            decision = "CLARIFY"
                            intent_degraded_reason = "LLM_OUTPUT_REJECTED"
                        else:
                            if revised_profile == profile:
                                decision = "CLARIFY"
                                intent_degraded_reason = (
                                    "LLM_NO_PROFILE_PATCH"
                                )

        if decision in {"CLARIFY", "OFF_TOPIC", "OUT_OF_SCOPE"}:
            off_topic_scope = (
                f"当前范围：{profile.province} "
                f"{profile.application_year or ''} "
                f"{profile.batch or ''}。"
                if profile.province
                else ""
            )
            assistant_message, status = {
                "CLARIFY": (
                    "你是想解释当前报告中的排序和概率，还是按冲稳保比例、"
                    "城市、专业、学校层次等条件重新生成一版方案？",
                    "clarification_required",
                ),
                "OFF_TOPIC": (
                    off_topic_scope
                    + "我主要负责高考志愿规划、院校专业和"
                    "报告解释，不能可靠回答这个问题。你可以继续问录取规则、"
                    "专业方向，或让我调整当前志愿方案。",
                    "off_topic",
                ),
                "OUT_OF_SCOPE": (
                    f"当前仅支持 {self._supported_application_year} 年"
                    "已有完整数据的高考志愿规划；其他年份、升学类型或"
                    "艺术体育等范围还不能可靠处理。请先确认报考省份是否"
                    "已有可用数据，或调整当前方案。",
                    "out_of_scope",
                ),
            }[decision]
            return await self._conversation_only_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                status=status,
                assistant_message=assistant_message,
                intent_degraded_reason=intent_degraded_reason,
                intent_decision=decision,
            )

        run_input: StructuredProfileInput | PolicyQaInput = revised_profile
        readonly_resolution: ReadonlyInquiryResolution | None = None
        if (
            decision == "EXPLAIN_RESULT"
            and region_answer is None
        ):
            readonly_resolution = (
                await self._resolve_conversation_readonly(
                    principal_id=principal_id,
                    session_id=session_id,
                    profile=profile,
                    parent_result_version=parent_result_version,
                    message_text=text,
                    proposed_capabilities=(
                        readonly_proposed_capabilities
                        or None
                    ),
                )
            )
            if (
                readonly_resolution.effective_mode
                == EFFECTIVE_MODE_POLICY_QA
            ):
                decision = "POLICY_QA"
                run_input = self._policy_input_from_profile(
                    profile,
                    text,
                )

        if (
            decision == "REVISE_PLAN"
            and revised_profile.risk_appetite == "aggressive"
            and profile.risk_appetite != "aggressive"
        ):
            revised_profile = replace(
                revised_profile,
                allocation_request="MORE_RUSH",
            )

        if decision != "REVISE_PLAN":
            assistant_message = (
                "正在核对学校招生章程。"
                if decision == "POLICY_QA"
                else "正在核对当前报告事实并检索关联证据。"
            )
        elif more_rush_requested:
            assistant_message = (
                "已收到增加冲档请求，正在核验是否还有可用冲档候选。"
                "请确认更新后的画像。"
            )
        else:
            assistant_message = (
                "已收到筛选条件，正在重新计算方案。请确认更新后的画像。"
            )
        try:
            receipt = await self.SubmitRun(
                SubmitRunCommand(
                    principal_id=principal_id,
                    session_id=session_id,
                    task_kind=decision,
                    input=run_input,
                    idempotency_key=idempotency_key,
                    parent_result_version=parent_result_version,
                    readonly_proposed_capabilities=(
                        readonly_proposed_capabilities
                        or None
                    ),
                    messages=(
                        *(
                            (
                                ChatMessageInput(
                                    client_message_id=(
                                        f"conversation:{idempotency_key}:user-region"
                                    ),
                                    role="USER",
                                    kind="TEXT",
                                    content=text,
                                    metadata=region_resolution_metadata,
                                ),
                            )
                            if region_resolution_metadata
                            else ()
                        ),
                        ChatMessageInput(
                            client_message_id=(
                                f"conversation:{idempotency_key}:assistant"
                            ),
                            role="ASSISTANT",
                            kind=(
                                "PROGRESS"
                                if decision
                                in {
                                    "EXPLAIN_RESULT",
                                    "POLICY_QA",
                                }
                                else "TEXT"
                            ),
                            content=assistant_message,
                            metadata=(
                                {
                                    "region_clarification_resolved": True,
                                    **region_resolution_metadata,
                                }
                                if region_resolution_metadata
                                else None
                            ),
                        ),
                    ),
                    user_message=text,
                )
            )
        except RunLifecycleError as exc:
            if exc.reason != "EXPLAIN_RESULT_IN_PROGRESS":
                raise
            return await self._conversation_only_response(
                principal_id=principal_id,
                session_id=session_id,
                message_text=text,
                idempotency_key=idempotency_key,
                status="explanation_in_progress",
                assistant_message=_EXPLAIN_RESULT_IN_PROGRESS_MESSAGE,
            )
        return ConversationSubmission(
            session_id=receipt.session_id,
            run_id=receipt.run_id,
            task_kind=decision,
            status=(
                "interrupted"
                if receipt.state == "WAITING_HITL"
                else "accepted"
            ),
            assistant_message=assistant_message,
        )

    async def _conversation_only_response(
        self,
        *,
        principal_id: str,
        session_id: UUID,
        message_text: str,
        idempotency_key: str,
        status: str,
        assistant_message: str,
        intent_degraded_reason: str | None = None,
        intent_decision: str | None = None,
        user_metadata: dict[str, Any] | None = None,
        assistant_metadata: dict[str, Any] | None = None,
        region_clarification: dict[str, Any] | None = None,
    ) -> ConversationSubmission:
        conn = await self._connect()
        try:
            async with conn.transaction():
                await self._raise_if_principal_unavailable(conn, principal_id)
                session = await (
                    await conn.execute(
                        """
                        SELECT id FROM chat_session
                        WHERE id = %s AND principal_id = %s
                        """,
                        (session_id, principal_id),
                    )
                ).fetchone()
                if session is None:
                    raise RunLifecycleError("RUN_FORBIDDEN")
                metadata = {}
                if intent_degraded_reason:
                    metadata.update(
                        {
                            "generation_mode": "DETERMINISTIC_FALLBACK",
                            "degradation_reason": intent_degraded_reason,
                        }
                    )
                if intent_decision:
                    metadata["intent_decision"] = intent_decision
                metadata.update(assistant_metadata or {})
                await self._store_messages(
                    conn,
                    session_id=session_id,
                    run_id=None,
                    messages=(
                        ChatMessageInput(
                            client_message_id=(
                                f"conversation:{idempotency_key}:user"
                            ),
                            role="USER",
                            kind="TEXT",
                            content=message_text,
                            metadata=user_metadata,
                        ),
                        ChatMessageInput(
                            client_message_id=(
                                f"conversation:{idempotency_key}:assistant"
                            ),
                            role="ASSISTANT",
                            kind="TEXT",
                            content=assistant_message,
                            metadata=metadata or None,
                        ),
                    ),
                )
                await conn.execute(
                    "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                    (session_id,),
                )
        finally:
            await conn.close()
        return ConversationSubmission(
            session_id=session_id,
            run_id=None,
            task_kind=None,
            status=status,
            assistant_message=assistant_message,
            region_clarification=region_clarification,
        )

    async def _region_clarification_response(
        self,
        *,
        principal_id: str,
        session_id: UUID,
        message_text: str,
        idempotency_key: str,
        clarification: dict[str, Any],
        assistant_message: str,
    ) -> ConversationSubmission:
        return await self._conversation_only_response(
            principal_id=principal_id,
            session_id=session_id,
            message_text=message_text,
            idempotency_key=idempotency_key,
            status="clarification_required",
            assistant_message=assistant_message,
            intent_decision="CLARIFY",
            assistant_metadata={
                "clarification_kind": "SELECT_PROVINCES",
                "reason_code": MACRO_REGION_SCOPE_UNRESOLVED,
                "region_clarification": clarification,
            },
            region_clarification=clarification,
        )

    async def _region_catalog(self, release_id: str) -> RegionCatalog:
        conn = await self._connect()
        try:
            return await load_region_catalog(conn, release_id)
        except MacroRegionError as exc:
            raise RunLifecycleError(exc.reason) from exc
        finally:
            await conn.close()

    async def _unresolved_run_macro_region(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        fields: dict[str, Any],
    ) -> tuple[Any, RegionCatalog] | None:
        required = (fields.get("preferences.required_provinces") or {}).get(
            "value"
        ) or ()
        excluded = (fields.get("preferences.excluded_provinces") or {}).get(
            "value"
        ) or ()
        if required or excluded:
            return None
        handled = await (
            await conn.execute(
                """
                SELECT 1
                FROM run_interrupt
                WHERE run_id = %s
                  AND applied_at IS NOT NULL
                  AND answer_payload ->> 'type' = 'SELECT_PROVINCES'
                LIMIT 1
                """,
                (run_id,),
            )
        ).fetchone()
        if handled is not None:
            return None
        rows = await (
            await conn.execute(
                """
                SELECT content
                FROM chat_message
                WHERE run_id = %s AND role = 'USER'
                ORDER BY message_seq
                """,
                (run_id,),
            )
        ).fetchall()
        expression = next(
            (
                detected
                for detected in (
                    detect_macro_region(str(row["content"])) for row in rows
                )
                if detected is not None
            ),
            None,
        )
        if expression is None:
            return None
        release = await (
            await conn.execute(
                "SELECT release_id FROM run WHERE run_id = %s",
                (run_id,),
            )
        ).fetchone()
        if release is None:
            raise RunLifecycleError("RUN_NOT_FOUND")
        try:
            catalog = await load_region_catalog(conn, release["release_id"])
        except MacroRegionError as exc:
            raise RunLifecycleError(exc.reason) from exc
        return expression, catalog

    async def _active_report_explanation_clarification(
        self,
        *,
        principal_id: str,
        session_id: UUID,
    ) -> dict[str, Any] | None:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(
                conn,
                principal_id,
            )
            row = await (
                await conn.execute(
                    """
                    SELECT run.run_id,
                           run.state_version,
                           run.parent_result_version,
                           interrupt.interrupt_id,
                           interrupt.expires_at
                    FROM run
                    JOIN run_interrupt interrupt
                      ON interrupt.run_id = run.run_id
                    WHERE run.session_id = %s
                      AND run.principal_id = %s
                      AND run.task_kind = 'EXPLAIN_RESULT'
                      AND run.state = 'WAITING_HITL'
                      AND interrupt.kind = 'READONLY_INQUIRY_CLARIFY'
                      AND interrupt.state = 'OPEN'
                    ORDER BY run.updated_at DESC,
                             interrupt.created_at DESC
                    LIMIT 1
                    """,
                    (session_id, principal_id),
                )
            ).fetchone()
            if row is None:
                return None
            return {
                "run_id": row["run_id"],
                "state_version": int(
                    row["state_version"]
                ),
                "parent_result_version": row[
                    "parent_result_version"
                ],
                "interrupt_id": row["interrupt_id"],
                "expires_at": row["expires_at"],
            }
        finally:
            await conn.close()

    async def _active_region_clarification(
        self,
        *,
        principal_id: str,
        session_id: UUID,
    ) -> dict[str, Any] | None:
        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            row = await (
                await conn.execute(
                    """
                    SELECT message_seq,
                           metadata -> 'region_clarification'
                               AS region_clarification
                    FROM chat_message
                    WHERE session_id = %s
                      AND role = 'ASSISTANT'
                      AND metadata ? 'region_clarification'
                    ORDER BY message_seq DESC
                    LIMIT 1
                    """,
                    (session_id,),
                )
            ).fetchone()
            if row is None:
                return None
            clarification = row["region_clarification"]
            if not isinstance(clarification, dict):
                return None
            clarification_id = clarification.get("clarification_id")
            if not isinstance(clarification_id, str) or not clarification_id:
                return None
            resolved = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM chat_message
                    WHERE session_id = %s
                      AND role = 'USER'
                      AND message_seq > %s
                      AND metadata ->> 'resolves_region_clarification_id' = %s
                    LIMIT 1
                    """,
                    (session_id, row["message_seq"], clarification_id),
                )
            ).fetchone()
            if resolved is not None:
                return None
            consumed = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM run_interrupt interrupt
                    JOIN run ON run.run_id = interrupt.run_id
                    WHERE run.session_id = %s
                      AND interrupt.state = 'CONSUMED'
                      AND interrupt.applied_at IS NOT NULL
                      AND interrupt.answer_payload ->> 'clarification_id' = %s
                    LIMIT 1
                    """,
                    (session_id, clarification_id),
                )
            ).fetchone()
            if consumed is not None:
                return None
            return {
                "message_seq": row["message_seq"],
                "clarification": clarification,
            }
        finally:
            await conn.close()

    @staticmethod
    def _region_question(term: str) -> str:
        return (
            f"“{term}”的覆盖范围并不唯一。你说的具体范围包括哪些省份？"
            "请多选省份，或选择一个会明确展开省份的快捷组；"
            "确认后我才会把它作为地域筛选条件。"
        )

    @staticmethod
    def _cancels_region_restriction(text: str) -> bool:
        return re.search(
            r"(先不管这个|取消.{0,6}(?:地域|地区|省份).{0,4}限制|"
            r"不限(?:地域|地区|省份)|这个限制不要了)",
            text,
        ) is not None

    @staticmethod
    def _apply_resolved_region_to_profile(
        profile: StructuredProfileInput,
        *,
        operation: str,
        provinces: tuple[str, ...],
    ) -> StructuredProfileInput:
        selected = set(provinces)
        required = set(profile.required_provinces)
        excluded = set(profile.excluded_provinces)
        if operation == "exclude":
            excluded.update(selected)
            required.difference_update(selected)
        elif operation == "require":
            required.update(selected)
            excluded.difference_update(selected)
        elif operation == "withdraw":
            required.difference_update(selected)
            excluded.difference_update(selected)
        else:
            raise RunLifecycleError("REGION_ANSWER_INVALID")
        preferred_cities = tuple(
            city
            for city in profile.preferred_cities
            if _CITY_PROVINCE.get(city) not in excluded
        )
        required_cities = tuple(
            city
            for city in profile.required_cities
            if _CITY_PROVINCE.get(city) not in excluded
        )
        return replace(
            profile,
            required_provinces=tuple(
                value for value in _CONVERSATION_PROVINCES if value in required
            ),
            excluded_provinces=tuple(
                value for value in _CONVERSATION_PROVINCES if value in excluded
            ),
            preferred_cities=preferred_cities,
            required_cities=required_cities,
            excluded_cities=tuple(
                city
                for city in profile.excluded_cities
                if city not in required_cities
            ),
        )

    @staticmethod
    def _profile_from_fields(fields: dict[str, Any]) -> StructuredProfileInput:
        def value(key: str, default: Any) -> Any:
            field = fields.get(key) or {}
            if field.get("state") in {"UNKNOWN", "DECLINED"}:
                return default
            return field.get("value", default)

        def values(key: str) -> tuple[str, ...]:
            raw = value(key, ())
            return tuple(str(item) for item in (raw or ()))

        return StructuredProfileInput(
            province=str(value("province", "")),
            application_year=value("application_year", None),
            category=str(value("category", "")),
            batch=str(value("batch", "")),
            score=value("score", None),
            subjects=values("subjects"),
            rank=value("rank", None),
            risk_appetite=str(value("preferences.risk_appetite", "")),
            priority_dims=values("preferences.priority_dims"),
            interests=values("preferences.major_interests"),
            preferred_cities=values("preferences.preferred_cities"),
            preferred_tiers=values("preferences.preferred_tiers"),
            required_provinces=values("preferences.required_provinces"),
            excluded_provinces=values("preferences.excluded_provinces"),
            required_cities=values("preferences.required_cities"),
            excluded_cities=values("preferences.excluded_cities"),
            required_tiers=values("preferences.required_tiers"),
            required_major_keywords=values(
                "preferences.required_major_keywords"
            ),
            required_major_names=values("preferences.required_major_names"),
            excluded_major_keywords=values(
                "preferences.excluded_major_keywords"
            ),
            excluded_major_names=values(
                "preferences.excluded_major_names"
            ),
            excluded_universities=values(
                "preferences.excluded_universities"
            ),
        )

    @staticmethod
    def _safety_response(text: str) -> str | None:
        if not re.search(
            r"(自杀|轻生|不想活|结束生命|伤害自己|伤害他人|"
            r"杀人|有生命危险|活不下去)",
            text,
        ):
            return None
        return (
            "听起来你现在可能处在很危险的状态。请先确保自己安全，"
            "立即联系身边可信赖的人，并联系当地急救或心理援助。"
            "在中国大陆可拨打 120 或 110。你可以告诉我现在是否安全、"
            "身边是否有人；志愿填报问题可以稍后再处理。"
        )

    @staticmethod
    def _session_summary(row: dict[str, Any]) -> ChatSessionSummary:
        return ChatSessionSummary(
            session_id=row["session_id"],
            title=row["title"],
            latest_run_id=row["latest_run_id"],
            latest_state=row["latest_state"] or "EMPTY",
            latest_result_version=row["latest_result_version"],
            latest_result_kind=row["latest_result_kind"],
            run_count=int(row["run_count"] or 0),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _conversation_decision(text: str) -> str:
        action = re.search(
            r"(不要|排除|去掉|删除|只看|只想|想看|只学|只读|只要|仅限|只考虑|优先|喜欢|"
            r"想学|想读|想报|感兴趣|更稳|保守|冲刺|改成|换成|再加|增加|减少|筛选|过滤|"
            r"不想去|不想在|不想学|不想读|不想报|不去|不学|不报|"
            r"也可以|能接受|接受|可以考虑)",
            text,
        )
        if action is not None:
            return "REVISE_PLAN"
        if is_missing_recommendation_question(text):
            return "EXPLAIN_RESULT"
        if question_requires_policy_evidence(text):
            return "EXPLAIN_RESULT"
        asks_question = re.search(
            r"(为什么|怎么|如何|解释|依据|排名|概率|风险|限制|"
            r"什么|哪些|哪个|是否|能不能|可以吗|吗[？?]?|"
            r"呢[？?]?|[？?])",
            text,
        )
        refers_to_report = re.search(
            r"(当前|这份|这个方案|报告|排序|排名|概率|风险|保底|"
            r"冲档|稳档|推荐|学校|专业组|结果|排在|放在|"
            r"这所学校|这所大学)",
            text,
        )
        if asks_question is not None and (
            refers_to_report is not None
            or question_refers_to_previous_report_context(text)
        ):
            return "EXPLAIN_RESULT"
        return "CLARIFY"

    @staticmethod
    def _requests_more_rush(text: str) -> bool:
        return _MORE_RUSH_PATTERN.search(text) is not None

    async def _parent_result_profile(
        self, *, principal_id: str, session_id: UUID, parent_result_version: UUID,
    ) -> StructuredProfileInput:
        conn = await self._connect()
        try:
            return await self._parent_result_profile_with_conn(
                conn,
                principal_id=principal_id,
                session_id=session_id,
                parent_result_version=parent_result_version,
            )
        finally:
            await conn.close()

    async def _parent_result_profile_with_conn(
        self,
        conn,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
    ) -> StructuredProfileInput:
        row = await (await conn.execute(
            """
            SELECT pr.fields
            FROM run r
            JOIN chat_session cs ON cs.id = r.session_id
            JOIN run_result rr ON rr.run_id = r.run_id
                AND rr.result_version = r.result_version
            JOIN profile_revision pr ON pr.profile_version = rr.confirmed_profile_version
                AND pr.run_id = r.run_id AND pr.session_id = r.session_id
            WHERE rr.result_version = %s AND r.session_id = %s
                AND cs.principal_id = %s AND r.principal_id = %s
                AND r.state = 'SUCCEEDED' AND rr.result_kind = 'V1_FORMAL'
                AND pr.lifecycle = 'CONFIRMED'
            """,
            (
                parent_result_version,
                session_id,
                principal_id,
                principal_id,
            ),
        )).fetchone()
        if row is None:
            raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
        fields = row["fields"]
        base = self._profile_from_fields(fields)
        # 敏感资格保持本地受控事实；不发送给意图分类器，后续仍执行 consent 门禁。
        return replace(base, conditional_fields={
            key: dict(value) for key, value in fields.items()
            if key not in {"province", "application_year", "category", "batch", "score", "subjects", "rank"}
            and not key.startswith("preferences.")
        })

    async def _parent_result_context(
        self,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
    ) -> tuple[str, UUID, int, int, int] | None:
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT r.release_id, r.run_id, rr.payload
                    FROM run r
                    JOIN chat_session cs ON cs.id = r.session_id
                    JOIN run_result rr
                      ON rr.run_id = r.run_id
                     AND rr.result_version = r.result_version
                    WHERE r.result_version = %s
                      AND r.session_id = %s
                      AND cs.principal_id = %s
                      AND r.result_kind = 'V1_FORMAL'
                      AND r.state = 'SUCCEEDED'
                    """,
                    (parent_result_version, session_id, principal_id),
                )
            ).fetchone()
        finally:
            await conn.close()
        if row is None:
            return None
        rush_count, stable_count, safe_count = (
            self._conversation_tier_counts(row["payload"])
        )
        return (
            str(row["release_id"]),
            row["run_id"],
            rush_count,
            stable_count,
            safe_count,
        )

    @staticmethod
    def _conversation_tier_counts(payload: dict[str, Any]) -> tuple[int, int, int]:
        counts = {"冲": 0, "稳": 0, "保": 0}
        report = payload.get("report")
        sections = report.get("sections", ()) if isinstance(report, dict) else ()
        for section in sections:
            if not isinstance(section, dict):
                continue
            if not str(section.get("section_key") or "").startswith(
                "candidate:"
            ):
                continue
            match = re.search(
                r"策略分档[：:]\s*(冲|稳|保)",
                str(section.get("body") or ""),
            )
            if match is not None:
                counts[match.group(1)] += 1
        return counts["冲"], counts["稳"], counts["保"]

    @classmethod
    async def _formal_tier_counts(
        cls,
        conn,
        result_version: UUID,
    ) -> tuple[int, int, int] | None:
        row = await (
            await conn.execute(
                """
                SELECT payload
                FROM run_result
                WHERE result_version = %s AND result_kind = 'V1_FORMAL'
                """,
                (result_version,),
            )
        ).fetchone()
        if row is None:
            return None
        return cls._conversation_tier_counts(row["payload"])

    @staticmethod
    def _apply_conversation_patch(
        profile: StructuredProfileInput,
        patch: dict[str, Any],
    ) -> StructuredProfileInput:
        allowed = {
            "score",
            "risk_appetite",
            "preferred_cities",
            "required_cities",
            "excluded_cities",
            "required_provinces",
            "excluded_provinces",
            "required_tiers",
            "major_interests",
            "required_major_keywords",
            "required_major_names",
            "excluded_major_keywords",
            "excluded_major_names",
            "excluded_universities",
        }
        if set(patch) - allowed:
            raise RunLifecycleError("CONVERSATION_PATCH_INVALID")

        def string_list(
            key: str,
            current: tuple[str, ...],
            *,
            allowed_values: frozenset[str] | None = None,
        ) -> tuple[str, ...]:
            if key not in patch:
                return current
            value = patch[key]
            if (
                not isinstance(value, list)
                or len(value) > 20
                or not all(
                    isinstance(item, str)
                    and item.strip()
                    and len(item.strip()) <= 100
                    and re.search(r"[\x00-\x1f]", item) is None
                    for item in value
                )
            ):
                raise RunLifecycleError("CONVERSATION_PATCH_INVALID")
            normalized = tuple(dict.fromkeys(item.strip() for item in value))
            if allowed_values is not None and any(
                item not in allowed_values for item in normalized
            ):
                raise RunLifecycleError("CONVERSATION_PATCH_INVALID")
            return normalized

        score = profile.score
        if "score" in patch:
            value = patch["score"]
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
                or value > 750
            ):
                raise RunLifecycleError("CONVERSATION_PATCH_INVALID")
            score = value

        risk = profile.risk_appetite
        if "risk_appetite" in patch:
            value = patch["risk_appetite"]
            if value not in {"conservative", "balanced", "aggressive"}:
                raise RunLifecycleError("CONVERSATION_PATCH_INVALID")
            risk = value

        preferred_cities = string_list(
            "preferred_cities",
            profile.preferred_cities,
            allowed_values=frozenset(_CONVERSATION_CITIES),
        )
        required_cities = string_list(
            "required_cities",
            profile.required_cities,
            allowed_values=frozenset(_CONVERSATION_CITIES),
        )
        excluded_cities = string_list(
            "excluded_cities",
            profile.excluded_cities,
            allowed_values=frozenset(_CONVERSATION_CITIES),
        )
        required_provinces = string_list(
            "required_provinces",
            profile.required_provinces,
            allowed_values=frozenset(_CONVERSATION_PROVINCES),
        )
        excluded_provinces = string_list(
            "excluded_provinces",
            profile.excluded_provinces,
            allowed_values=frozenset(_CONVERSATION_PROVINCES),
        )
        required_tiers = string_list(
            "required_tiers",
            profile.required_tiers,
            allowed_values=frozenset({"985", "211", "双一流"}),
        )
        major_interests = string_list(
            "major_interests",
            profile.interests,
        )
        required_majors = string_list(
            "required_major_keywords",
            profile.required_major_keywords,
        )
        required_major_names = string_list(
            "required_major_names",
            profile.required_major_names,
        )
        excluded_majors = string_list(
            "excluded_major_keywords",
            profile.excluded_major_keywords,
        )
        excluded_major_names = string_list(
            "excluded_major_names",
            profile.excluded_major_names,
        )
        excluded_universities = string_list(
            "excluded_universities",
            profile.excluded_universities,
        )

        if set(required_cities) & set(excluded_cities):
            raise RunLifecycleError("CONVERSATION_PATCH_CONFLICT")
        if set(required_provinces) & set(excluded_provinces):
            raise RunLifecycleError("CONVERSATION_PATCH_CONFLICT")

        preferred_cities = tuple(
            city for city in preferred_cities if city not in excluded_cities
        )
        required_cities = tuple(
            city for city in required_cities if city not in excluded_cities
        )
        required_provinces = tuple(
            province
            for province in required_provinces
            if province not in excluded_provinces
        )
        preferred_cities = tuple(
            city
            for city in preferred_cities
            if _CITY_PROVINCE.get(city) not in excluded_provinces
        )
        required_cities = tuple(
            city
            for city in required_cities
            if _CITY_PROVINCE.get(city) not in excluded_provinces
        )
        return replace(
            profile,
            score=score,
            risk_appetite=risk,
            preferred_cities=preferred_cities,
            required_cities=required_cities,
            excluded_cities=excluded_cities,
            required_provinces=required_provinces,
            excluded_provinces=excluded_provinces,
            required_tiers=required_tiers,
            interests=major_interests,
            required_major_keywords=required_majors,
            required_major_names=required_major_names,
            excluded_major_keywords=excluded_majors,
            excluded_major_names=excluded_major_names,
            excluded_universities=excluded_universities,
        )

    @classmethod
    def _apply_conversation_constraints(
        cls,
        profile: StructuredProfileInput,
        text: str,
    ) -> StructuredProfileInput:
        cities = _CONVERSATION_CITIES
        majors = _CONVERSATION_MAJOR_KEYWORDS
        required_cities = list(profile.required_cities)
        excluded_cities = list(profile.excluded_cities)
        required_provinces = list(profile.required_provinces)
        excluded_provinces = list(profile.excluded_provinces)
        preferred_cities = list(profile.preferred_cities)
        interests = list(profile.interests)
        required_majors = list(profile.required_major_keywords)
        required_major_names = list(profile.required_major_names)
        excluded_majors = list(profile.excluded_major_keywords)
        excluded_major_names = list(profile.excluded_major_names)
        excluded_universities = list(profile.excluded_universities)
        preferred_tiers = list(profile.preferred_tiers)
        required_tiers = list(profile.required_tiers)
        risk = profile.risk_appetite

        for province in _CONVERSATION_PROVINCES:
            if province in _CONVERSATION_CITIES and not re.search(
                rf"{re.escape(province)}(?:省|市|地区)",
                text,
            ):
                continue
            if not re.search(
                rf"(不要|排除|去掉|不去|不考虑|不想去|不想在)"
                rf"\s*{re.escape(province)}(?:省|市|自治区|地区)?",
                text,
            ):
                if not re.search(
                    rf"{re.escape(province)}(?:省|市|自治区|地区)?"
                    r".{0,8}(太远|不想去|不去|不考虑|排除)",
                    text,
                ):
                    continue
            excluded_provinces = cls._append_unique(
                excluded_provinces,
                province,
            )
            required_provinces = [
                value for value in required_provinces if value != province
            ]
            preferred_cities = [
                city
                for city in preferred_cities
                if _CITY_PROVINCE.get(city) != province
            ]
            required_cities = [
                city
                for city in required_cities
                if _CITY_PROVINCE.get(city) != province
            ]
        for province in _CONVERSATION_PROVINCES:
            if re.search(
                rf"{re.escape(province)}(?:省|自治区|地区)?"
                r".{0,8}(也可以|能接受|可以考虑)",
                text,
            ):
                excluded_provinces = [
                    value for value in excluded_provinces if value != province
                ]
        for province in _CONVERSATION_PROVINCES:
            if not re.search(
                rf"(只看|只要|仅限|只考虑|必须(?:在|去))"
                rf"\s*{re.escape(province)}(?:省|自治区|地区)?",
                text,
            ):
                continue
            required_provinces = cls._append_unique(
                required_provinces,
                province,
            )
            excluded_provinces = [
                value for value in excluded_provinces if value != province
            ]

        for city in cities:
            if not re.search(
                rf"(不要|排除|去掉|不去|不考虑|不想去|不想在)"
                rf"\s*{re.escape(city)}",
                text,
            ):
                if not re.search(
                    rf"{re.escape(city)}.{{0,8}}"
                    r"(太远|不想去|不去|不考虑|排除)",
                    text,
                ):
                    continue
            excluded_cities = cls._append_unique(excluded_cities, city)
            preferred_cities = [value for value in preferred_cities if value != city]
            required_cities = [value for value in required_cities if value != city]
        for city in cities:
            if re.search(
                rf"{re.escape(city)}.{{0,8}}(也可以|能接受|可以考虑)",
                text,
            ):
                excluded_cities = [
                    value for value in excluded_cities if value != city
                ]
                preferred_cities = cls._append_unique(
                    preferred_cities,
                    city,
                )
        for city in cities:
            if not re.search(
                rf"(只看|只要|仅限|只考虑|必须(?:在|去))\s*{re.escape(city)}",
                text,
            ):
                continue
            required_cities = cls._append_unique(required_cities, city)
            preferred_cities = cls._append_unique(preferred_cities, city)
            excluded_cities = [value for value in excluded_cities if value != city]
        for city in cities:
            if city in text and not any(
                city in values
                for values in (
                    required_cities,
                    excluded_cities,
                )
            ):
                if re.search(r"(优先|想去|喜欢|倾向)", text):
                    preferred_cities = cls._append_unique(
                        preferred_cities,
                        city,
                    )

        exact_majors = _CONVERSATION_EXACT_MAJOR_NAMES
        matched_exact_majors = []
        for major in exact_majors:
            if re.search(
                rf"(不要|排除|去掉|不考虑|不想学|不想读|不想报|"
                rf"不学|不报)\s*(?:任何)?{re.escape(major)}(?:专业)?",
                text,
            ):
                excluded_major_names = cls._append_unique(
                    excluded_major_names,
                    major,
                )
                matched_exact_majors.append(major)
                interests = [value for value in interests if value != major]
                required_majors = [
                    value for value in required_majors if value != major
                ]
            elif re.search(
                rf"(?:只看|只想|想看|只学|只读|只要|仅限|只考虑)\s*"
                rf"(?:本科专业)?{re.escape(major)}(?:专业)?",
                text,
            ):
                required_major_names = cls._append_unique(
                    required_major_names,
                    major,
                )
                interests = cls._append_unique(interests, major)
                matched_exact_majors.append(major)
            elif re.search(
                rf"(?:想学|想读|想报|喜欢|感兴趣|兴趣|优先)\s*"
                rf"(?:本科专业)?{re.escape(major)}(?:专业)?",
                text,
            ):
                interests = cls._append_unique(interests, major)
                matched_exact_majors.append(major)

        if "物理学" in interests and re.search(
            r"(?:也|可以)?接受\s*(?:物理)?相关专业",
            text,
        ):
            for major in _PHYSICS_RELATED_MAJOR_INTERESTS:
                interests = cls._append_unique(interests, major)

        for major in majors:
            if any(major in exact for exact in matched_exact_majors):
                continue
            if re.search(
                rf"(不要|排除|去掉|不考虑|不想学|不想读|不想报|"
                rf"不学|不报)\s*{re.escape(major)}",
                text,
            ):
                excluded_majors = cls._append_unique(excluded_majors, major)
                interests = [value for value in interests if value != major]
                required_majors = [
                    value for value in required_majors if value != major
                ]
            elif major in text and re.search(
                r"(只看|只要|仅限|只考虑|只想)",
                text,
            ):
                required_majors = cls._append_unique(required_majors, major)
                interests = cls._append_unique(interests, major)
                excluded_majors = [
                    value for value in excluded_majors if value != major
                ]
            elif major in text and re.search(r"(喜欢|想学|优先|兴趣)", text):
                interests = cls._append_unique(interests, major)

        for keyword in _CONVERSATION_MAJOR_EXCLUSION_KEYWORDS:
            if re.search(
                rf"(不要|排除|去掉|不考虑|不想学|不想读|不想报|"
                rf"不学|不报)\s*(?:任何)?{re.escape(keyword)}(?:类|专业)?",
                text,
            ):
                excluded_majors = cls._append_unique(
                    excluded_majors,
                    keyword,
                )
                interests = [
                    value
                    for value in interests
                    if keyword not in value
                ]
                required_majors = [
                    value
                    for value in required_majors
                    if keyword not in value
                ]

        if "物理" in interests:
            interests = [
                "物理学" if value == "物理" else value
                for value in interests
            ]
        if "物理" in required_majors:
            required_majors = [
                value for value in required_majors if value != "物理"
            ]
            required_major_names = cls._append_unique(
                required_major_names,
                "物理学",
            )
            interests = cls._append_unique(interests, "物理学")

        for tier in ("985", "211", "双一流"):
            if tier not in text:
                continue
            if re.search(rf"(只看|只要|仅限|只考虑)\s*{tier}", text):
                required_tiers = cls._append_unique(required_tiers, tier)
            if tier not in required_tiers:
                preferred_tiers = cls._append_unique(preferred_tiers, tier)

        for match in re.finditer(
            r"(?:不要|排除|去掉|不考虑)"
            r"([\u4e00-\u9fff]{2,30}(?:大学|学院))",
            text,
        ):
            excluded_universities = cls._append_unique(
                excluded_universities,
                match.group(1),
            )

        if re.search(r"(更稳|稳妥|保守|保底)", text):
            risk = "conservative"
        elif re.search(r"(冲刺|激进|冲一冲)", text):
            risk = "aggressive"
        elif re.search(r"(均衡|平衡)", text):
            risk = "balanced"

        score_match = re.search(
            r"(?:改成|变为|换成|分数是)\s*(\d{3})\s*分",
            text,
        )
        score = profile.score
        if score_match is not None:
            candidate_score = int(score_match.group(1))
            if 0 <= candidate_score <= 750:
                score = candidate_score

        return replace(
            profile,
            score=score,
            risk_appetite=risk,
            preferred_cities=tuple(preferred_cities),
            required_cities=tuple(required_cities),
            excluded_cities=tuple(excluded_cities),
            required_provinces=tuple(required_provinces),
            excluded_provinces=tuple(excluded_provinces),
            interests=tuple(interests),
            preferred_tiers=tuple(preferred_tiers),
            required_tiers=tuple(required_tiers),
            required_major_keywords=tuple(required_majors),
            required_major_names=tuple(required_major_names),
            excluded_major_keywords=tuple(excluded_majors),
            excluded_major_names=tuple(excluded_major_names),
            excluded_universities=tuple(excluded_universities),
        )

    @staticmethod
    def _append_unique(values: list[str], value: str) -> list[str]:
        if value not in values:
            return [*values, value]
        return values

    @staticmethod
    async def _raise_if_principal_unavailable(
        conn: psycopg.AsyncConnection,
        principal_id: str,
    ) -> None:
        restore = await (
            await conn.execute(
                """
                SELECT status
                FROM data_lifecycle_restore_state
                WHERE restore_key = 'SERVICE'
                """
            )
        ).fetchone()
        if restore is not None and restore["status"] != "OPEN":
            raise RunLifecycleError("RESTORE_IN_PROGRESS")
        row = await (
            await conn.execute(
                """
                SELECT status
                FROM principal_data_state
                WHERE principal_id = %s
                """,
                (principal_id,),
            )
        ).fetchone()
        if row is None:
            return
        if row["status"] == "DELETION_PENDING":
            raise RunLifecycleError("DELETION_IN_PROGRESS")
        if row["status"] == "DELETED":
            raise RunLifecycleError("PRINCIPAL_DELETED")

    async def GetRetrievalRunBinding(
        self,
        *,
        principal_id: str,
        run_id: UUID,
        mode: str = "hybrid",
        top_k: int = 5,
        pool_k: int = 20,
    ):
        """从持久 run 的权威记录构造在线检索 binding。

        scope、principal、release、学校与文档类型只读取持久 run/任务记录；
        调用方只能提供检索通道和 top/pool。
        """
        from graph.nodes.retrieve import (
            ConfirmedProfileScope,
            RetrievalRunBinding,
        )
        from rag.policy_retrieval import ApplicabilityScope

        conn = await self._connect()
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            row = await (
                await conn.execute(
                    """
                    SELECT run_id, principal_id, task_kind, task_input,
                           release_id, confirmed_profile_version
                    FROM run
                    WHERE run_id = %s AND principal_id = %s
                    """,
                    (run_id, principal_id),
                )
            ).fetchone()
            if row is None:
                raise RunLifecycleError("RUN_NOT_FOUND")

            confirmed_profile = None
            task_scope = None
            task_input = dict(row["task_input"])
            school_ids = self._trusted_string_tuple(
                task_input.get("school_ids", ()),
                "school_ids",
            )
            document_types = self._trusted_string_tuple(
                task_input.get("document_types", ()),
                "document_types",
            )
            if row["task_kind"] == "POLICY_QA":
                required = (
                    task_input.get("province"),
                    task_input.get("application_year"),
                    task_input.get("category"),
                    task_input.get("batch"),
                )
                if any(value in (None, "") for value in required):
                    raise RunLifecycleError("RETRIEVAL_SCOPE_REQUIRED")
                task_scope = ApplicabilityScope(
                    province=str(required[0]),
                    application_year=int(required[1]),
                    category=str(required[2]),
                    batch=str(required[3]),
                )
            else:
                profile_version = row["confirmed_profile_version"]
                if profile_version is None:
                    raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
                profile = await (
                    await conn.execute(
                        """
                        SELECT fields
                        FROM profile_revision
                        WHERE profile_version = %s
                          AND lifecycle = 'CONFIRMED'
                        """,
                        (profile_version,),
                    )
                ).fetchone()
                if profile is None:
                    raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
                fields = profile["fields"]
                required = (
                    fields.get("province", {}).get("value"),
                    fields.get("application_year", {}).get("value"),
                    fields.get("category", {}).get("value"),
                    fields.get("batch", {}).get("value"),
                )
                if any(value in (None, "") for value in required):
                    raise RunLifecycleError("RETRIEVAL_SCOPE_REQUIRED")
                confirmed_profile = ConfirmedProfileScope(
                    profile_version=str(profile_version),
                    province=str(required[0]),
                    application_year=int(required[1]),
                    category=str(required[2]),
                    batch=str(required[3]),
                )
            return RetrievalRunBinding(
                principal_id=row["principal_id"],
                run_id=str(row["run_id"]),
                release_id=row["release_id"],
                task_kind=row["task_kind"],
                confirmed_profile=confirmed_profile,
                task_scope=task_scope,
                school_ids=school_ids,
                document_types=document_types,
                mode=mode,
                top_k=top_k,
                pool_k=pool_k,
            )
        finally:
            await conn.close()

    async def PublishFormalResult(
        self,
        command: PublishFormalResultCommand,
    ) -> FormalPublication:
        """消费 VerifyPackage 结论并原子发布不可变 V1_FORMAL 结果。"""
        publish_started_ns = time_ns()
        try:
            result_version = UUID(command.package.result_version)
            profile_version = UUID(command.package.profile_version)
        except (TypeError, ValueError) as exc:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "正式结果版本或 Profile 版本非法",
            ) from exc

        source_package_sha256 = payload_sha256(
            canonical_source_package(command.package)
        )
        conn = await self._connect()
        try:
            existing = await self._find_formal_publication(
                conn,
                principal_id=command.principal_id,
                run_id=command.run_id,
                result_version=result_version,
            )
        finally:
            await conn.close()
        if existing is not None:
            return self._replayed_formal_publication(
                existing,
                source_package_sha256=source_package_sha256,
            )

        artifact = await self._load_formal_gate_artifact(
            principal_id=command.principal_id,
            run_id=command.run_id,
        )
        self._require_formal_gate_artifact_match(
            package=command.package,
            artifact=artifact,
        )
        report = VerifyPackage(
            command.package,
            entailment_verifier=self._entailment_verifier,
            structured_authority=self._structured_evidence_authority,
            derived_recomputer=self._derived_evidence_recomputer,
        )
        if self._formal_publish_guard is not None:
            await self._formal_publish_guard.before_publish(
                command.run_id
            )
        if report.status == "BLOCKED":
            return await self._fail_blocked_formal_package(
                command,
                report=report,
                result_version=result_version,
            )

        published_package = canonical_source_package(
            retained_package(command.package, report)
        )
        package_sha256 = payload_sha256(published_package)
        report_payload = verification_report_payload(report)
        report_sha256 = payload_sha256(report)
        published_report = filter_stripped_report_claims(
            command.report or {},
            report.stripped_claim_ids,
        )
        notice_texts = {
            notice.notice_type: notice.normalized_text
            for notice in command.package.gate_context.required_notices
        }
        result_summary = {
            "result_version": str(result_version),
            "result_kind": "V1_FORMAL",
            "release_id": command.package.release_id,
            "confirmed_profile_version": str(profile_version),
            "evidence_package_sha256": package_sha256,
            "verification_report_sha256": report_sha256,
            "verification_report": report_payload,
            "report": published_report,
            "risk_notice": notice_texts["RISK_NOTICE"],
            "disclaimer": notice_texts["DISCLAIMER"],
            "no_admission_guarantee": notice_texts[
                "NO_ADMISSION_GUARANTEE"
            ],
            "result_state": "ACTIVE",
            "stale_reason": None,
            "candidate_dispositions": list(
                command.candidate_dispositions or ()
            ),
        }
        package_scope = command.package.scope
        initial_followups = await build_initial_report_followups(
            parent_payload=result_summary,
            release_id=command.package.release_id,
            scope={
                "province": str(package_scope.province),
                "application_year": str(
                    package_scope.application_year
                ),
                "category": str(package_scope.category),
                "batch": str(package_scope.batch),
            },
            policy_retriever=self._policy_retriever,
        )

        conn = await self._connect()
        try:
            async with conn.transaction():
                run = await (
                    await conn.execute(
                        """
                        SELECT run_id, session_id, task_kind,
                               state, stage, state_version,
                               release_id, confirmed_profile_version,
                               data_revision_set_id,
                               lease_owner, lease_epoch, cancel_requested_at,
                               active_execution_remaining_ms,
                               active_execution_started_at
                        FROM run
                        WHERE run_id = %s AND principal_id = %s
                        FOR UPDATE
                        """,
                        (command.run_id, command.principal_id),
                    )
                ).fetchone()
                if run is None:
                    raise RunLifecycleError("RUN_NOT_FOUND")
                package_scope = command.package.scope
                current_revision_set_id = (
                    await self._scope_data_revision_set_id(
                        conn,
                        province=str(package_scope.province),
                        application_year=package_scope.application_year,
                        category=str(package_scope.category),
                        batch=str(package_scope.batch),
                    )
                )
                stored_revision_set_id = str(
                    run["data_revision_set_id"] or ""
                )
                if not current_revision_set_id:
                    raise RunLifecycleError(
                        "RELEASE_SCOPE_UNAVAILABLE",
                        "当前没有可用于正式发布的招生数据范围",
                    )
                if (
                    stored_revision_set_id
                    and stored_revision_set_id
                    != current_revision_set_id
                ):
                    await self._mark_run_data_revision_stale(
                        conn,
                        run_id=command.run_id,
                        stored_revision_set_id=stored_revision_set_id,
                        current_revision_set_id=current_revision_set_id,
                    )
                    return FormalPublication(
                        accepted=False,
                        reason="ADMISSION_DATA_REVISION_CHANGED",
                        run_id=command.run_id,
                        result_version=result_version,
                        result_kind=None,
                        verification_status=report.status,
                        evidence_package_sha256="",
                        verification_report_sha256=report_sha256,
                        stripped_claim_ids=(),
                    )
                if not stored_revision_set_id:
                    await conn.execute(
                        """
                        UPDATE run
                        SET data_revision_set_id = %s,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND data_revision_set_id = ''
                        """,
                        (current_revision_set_id, command.run_id),
                    )
                remaining = run["active_execution_remaining_ms"]
                if run["active_execution_started_at"] is not None:
                    remaining = max(
                        0,
                        remaining
                        - int(
                            (
                                self._clock()
                                - run["active_execution_started_at"]
                            ).total_seconds()
                            * 1000
                        ),
                    )
                if remaining <= 0:
                    raise RunLifecycleError(
                        "EXECUTION_TIMEOUT",
                        "主动执行额度在正式发布前耗尽",
                    )

                concurrent = await self._find_formal_publication(
                    conn,
                    principal_id=command.principal_id,
                    run_id=command.run_id,
                    result_version=result_version,
                )
                if concurrent is not None:
                    return self._replayed_formal_publication(
                        concurrent,
                        source_package_sha256=source_package_sha256,
                    )

                if (
                    run["state"] == "RUNNING"
                    and run["lease_owner"] == self._worker_owner
                    and run["lease_epoch"] == command.expected_lease_epoch
                    and run["cancel_requested_at"] is not None
                ):
                    cancelled_version = run["state_version"] + 1
                    cancelled = await (
                        await conn.execute(
                            """
                            UPDATE run
                            SET state = 'CANCELLED',
                                terminal_reason = 'CANCELLED_BY_USER',
                                state_version = %s,
                                lease_owner = NULL,
                                lease_expires_at = NULL,
                                active_execution_started_at = NULL,
                                updated_at = NOW()
                            WHERE run_id = %s
                              AND state = 'RUNNING'
                              AND state_version = %s
                              AND lease_owner = %s
                              AND lease_epoch = %s
                              AND cancel_requested_at IS NOT NULL
                            RETURNING run_id
                            """,
                            (
                                cancelled_version,
                                command.run_id,
                                run["state_version"],
                                self._worker_owner,
                                command.expected_lease_epoch,
                            ),
                        )
                    ).fetchone()
                    if cancelled is None:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    await append_event(
                        conn,
                        run_id=command.run_id,
                        event_type="STATE_CHANGED",
                        stage=run["stage"],
                        state_version=cancelled_version,
                        payload={
                            "from_state": "RUNNING",
                            "to_state": "CANCELLED",
                            "terminal_reason": "CANCELLED_BY_USER",
                        },
                    )
                    return FormalPublication(
                        accepted=False,
                        reason="CANCELLED",
                        run_id=command.run_id,
                        result_version=result_version,
                        result_kind=None,
                        verification_status=report.status,
                        evidence_package_sha256="",
                        verification_report_sha256=report_sha256,
                        stripped_claim_ids=(),
                    )

                try:
                    await self._require_formal_publish_binding(
                        conn,
                        command=command,
                        run=run,
                        profile_version=profile_version,
                    )
                except RunLifecycleError as exc:
                    if exc.reason != "RELEASE_REVOKED":
                        raise
                    failed_version = run["state_version"] + 1
                    failed = await (
                        await conn.execute(
                            """
                            UPDATE run
                            SET state = 'FAILED',
                                stage = 'PUBLISH_BLOCKED',
                                terminal_reason = 'RELEASE_REVOKED',
                                state_version = %s,
                                lease_owner = NULL,
                                lease_expires_at = NULL,
                                active_execution_started_at = NULL,
                                updated_at = NOW()
                            WHERE run_id = %s
                              AND state = 'RUNNING'
                              AND state_version = %s
                              AND lease_owner = %s
                              AND lease_epoch = %s
                            RETURNING run_id
                            """,
                            (
                                failed_version,
                                command.run_id,
                                run["state_version"],
                                self._worker_owner,
                                command.expected_lease_epoch,
                            ),
                        )
                    ).fetchone()
                    if failed is None:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    await append_event(
                        conn,
                        run_id=command.run_id,
                        event_type="ERROR",
                        stage="PUBLISH_BLOCKED",
                        state_version=failed_version,
                        payload={
                            "code": "RELEASE_REVOKED",
                            "message": "绑定 release 已撤销，正式结果不得发布",
                            "retryable": False,
                        },
                    )
                    return FormalPublication(
                        accepted=False,
                        reason="RELEASE_REVOKED",
                        run_id=command.run_id,
                        result_version=result_version,
                        result_kind=None,
                        verification_status=report.status,
                        evidence_package_sha256="",
                        verification_report_sha256=report_sha256,
                        stripped_claim_ids=(),
                    )
                demo = await load_historical_demo(conn, run["release_id"])
                if demo is not None:
                    # 由服务端绑定版本生成，客户端／模型不能替换历史范围标记。
                    result_summary["historical_demo"] = demo.payload()
                    published_report["historical_demo"] = demo.payload()
                next_version = run["state_version"] + 1
                result_summary["data_revision_set_id"] = (
                    current_revision_set_id
                )
                inserted_result = await (
                    await conn.execute(
                        """
                        INSERT INTO run_result (
                            result_version, run_id, release_id,
                            confirmed_profile_version, result_kind, payload,
                            verification_summary, unverified_conditions,
                            source_package_sha256, evidence_package_sha256,
                            verification_report_sha256,
                            data_revision_set_id
                        )
                        VALUES (
                            %s, %s, %s, %s, 'V1_FORMAL',
                            %s, %s, %s, %s, %s, %s, %s
                        )
                        ON CONFLICT DO NOTHING
                        RETURNING result_version
                        """,
                        (
                            result_version,
                            command.run_id,
                            command.package.release_id,
                            profile_version,
                            Jsonb(result_summary),
                            Jsonb(report_payload),
                            Jsonb(list(report.blocking_reasons)),
                            source_package_sha256,
                            package_sha256,
                            report_sha256,
                            current_revision_set_id,
                        ),
                    )
                ).fetchone()
                if inserted_result is None:
                    raise RunLifecycleError("RESULT_VERSION_CONFLICT")
                await conn.execute(
                    """
                    INSERT INTO run_evidence_package (
                        result_version, run_id, release_id,
                        confirmed_profile_version, result_kind,
                        source_package_sha256, package_sha256, package_json,
                        data_revision_set_id
                    )
                    VALUES (
                        %s, %s, %s, %s, 'V1_FORMAL',
                        %s, %s, %s, %s
                    )
                    """,
                    (
                        result_version,
                        command.run_id,
                        command.package.release_id,
                        profile_version,
                        source_package_sha256,
                        package_sha256,
                        Jsonb(canonical_payload(published_package)),
                        current_revision_set_id,
                    ),
                )
                await conn.execute(
                    """
                    INSERT INTO run_verification_report (
                        result_version, run_id, status, report_sha256,
                        report_json, stripped_claim_ids
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        result_version,
                        command.run_id,
                        report.status,
                        report_sha256,
                        Jsonb(report_payload),
                        Jsonb(list(report.stripped_claim_ids)),
                    ),
                )
                await conn.execute(
                    """
                    INSERT INTO run_result_state_event (
                        result_version, status, reason
                    )
                    VALUES (%s, 'ACTIVE', NULL)
                    """,
                    (result_version,),
                )
                updated = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'SUCCEEDED',
                            stage = 'FORMAL_READY',
                            terminal_reason = NULL,
                            state_version = %s,
                            result_version = %s,
                            result_kind = 'V1_FORMAL',
                            lease_owner = NULL,
                            lease_expires_at = NULL,
                            active_execution_started_at = NULL,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'RUNNING'
                          AND state_version = %s
                          AND lease_owner = %s
                          AND lease_epoch = %s
                          AND release_id = %s
                          AND confirmed_profile_version = %s
                          AND cancel_requested_at IS NULL
                        RETURNING run_id
                        """,
                        (
                            next_version,
                            result_version,
                            command.run_id,
                            command.expected_state_version,
                            self._worker_owner,
                            command.expected_lease_epoch,
                            command.package.release_id,
                            profile_version,
                        ),
                    )
                ).fetchone()
                if updated is None:
                    raise RunLifecycleError("RUN_STATE_CONFLICT")
                await append_event(
                    conn,
                    run_id=command.run_id,
                    event_type="STATE_CHANGED",
                    stage="FORMAL_READY",
                    state_version=next_version,
                    payload={
                        "from_state": "RUNNING",
                        "to_state": "SUCCEEDED",
                    },
                )
                await append_event(
                    conn,
                    run_id=command.run_id,
                    event_type="RESULT",
                    stage="FORMAL_READY",
                    state_version=next_version,
                    payload={
                        "result_version": str(result_version),
                        "result_kind": "V1_FORMAL",
                        "formal_result": result_summary,
                    },
                    payload_version=3,
                )
                await self._store_messages(
                    conn,
                    session_id=run["session_id"],
                    run_id=command.run_id,
                    messages=(
                        ChatMessageInput(
                            client_message_id=(
                                f"server:{command.run_id}:formal-ready"
                            ),
                            role="ASSISTANT",
                            kind="RESULT",
                            content=(
                                "正式推荐方案已生成。你可以继续询问报告依据，"
                                "或按城市、专业、学校层次和风险偏好调整筛选条件。"
                            ),
                            metadata={
                                "initial_followups": initial_followups,
                            },
                        ),
                    ),
                )
                await conn.execute(
                    "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                    (run["session_id"],),
                )
        finally:
            await conn.close()

        record_committed_run_publish(
            run,
            task_kind=str(run.get("task_kind") or ""),
            start_time_ns=publish_started_ns,
        )
        return FormalPublication(
            accepted=True,
            reason=None,
            run_id=command.run_id,
            result_version=result_version,
            result_kind="V1_FORMAL",
            verification_status=report.status,
            evidence_package_sha256=package_sha256,
            verification_report_sha256=report_sha256,
            stripped_claim_ids=report.stripped_claim_ids,
        )

    async def _load_formal_gate_artifact(
        self,
        *,
        principal_id: str,
        run_id: UUID,
    ) -> dict[str, Any]:
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT artifact.artifact_sha256, artifact.artifact_json
                    FROM run_formal_gate_artifact artifact
                    JOIN run ON run.run_id = artifact.run_id
                    WHERE artifact.run_id = %s
                      AND run.principal_id = %s
                    """,
                    (run_id, principal_id),
                )
            ).fetchone()
        finally:
            await conn.close()
        if row is None:
            raise RunLifecycleError("FORMAL_GATE_ARTIFACT_MISSING")
        artifact = row["artifact_json"]
        if row["artifact_sha256"] != formal_gate_artifact_sha256(artifact):
            raise RunLifecycleError("FORMAL_GATE_ARTIFACT_MISMATCH")
        return artifact

    @staticmethod
    def _require_formal_gate_artifact_match(
        *,
        package: EvidencePackage,
        artifact: dict[str, Any],
    ) -> None:
        context = package.gate_context
        if context is None:
            raise RunLifecycleError("FORMAL_GATE_CONTEXT_MISSING")
        if artifact["release_id"] != package.release_id:
            raise RunLifecycleError("RELEASE_MISMATCH")
        if artifact["profile_version"] != package.profile_version:
            raise RunLifecycleError("PROFILE_VERSION_MISMATCH")
        if artifact["verifier_version"] != context.verifier_version:
            raise RunLifecycleError("VERIFIER_VERSION_MISMATCH")
        if artifact["applicable_as_of"] != context.applicable_as_of.isoformat():
            raise RunLifecycleError("APPLICABLE_DATE_MISMATCH")
        if (
            artifact["algorithm_config_version"]
            != context.algorithm_config_version
            or artifact["algorithm_config_sha256"]
            != context.algorithm_config_sha256
        ):
            raise RunLifecycleError("ALGORITHM_CONFIG_MISMATCH")
        if (
            artifact["qualification"]
            != canonical_payload(context.qualification)
        ):
            raise RunLifecycleError("QUALIFICATION_ARTIFACT_MISMATCH")

    async def _require_formal_publish_binding(
        self,
        conn,
        *,
        command: PublishFormalResultCommand,
        run: dict[str, Any],
        profile_version: UUID,
    ) -> None:
        if (
            run["state"] != "RUNNING"
            or run["state_version"] != command.expected_state_version
            or run["lease_owner"] != self._worker_owner
            or run["lease_epoch"] != command.expected_lease_epoch
            or run["cancel_requested_at"] is not None
        ):
            raise RunLifecycleError("RUN_STATE_CONFLICT")
        if run["release_id"] != command.package.release_id:
            raise RunLifecycleError("RELEASE_MISMATCH")
        if run["confirmed_profile_version"] != profile_version:
            raise RunLifecycleError("PROFILE_VERSION_MISMATCH")
        profile = await (
            await conn.execute(
                """
                SELECT revision.lifecycle, confirmation.confirmation_id
                FROM profile_revision revision
                JOIN profile_confirmation confirmation
                  ON confirmation.profile_version = revision.profile_version
                WHERE revision.profile_version = %s
                """,
                (profile_version,),
            )
        ).fetchone()
        if profile is None or profile["lifecycle"] != "CONFIRMED":
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        release = await (
            await conn.execute(
                """
                SELECT status, revoked_at
                FROM release
                WHERE release_id = %s
                FOR SHARE
                """,
                (command.package.release_id,),
            )
        ).fetchone()
        if (
            release is None
            or release["status"] != "PUBLISHED"
            or release["revoked_at"] is not None
        ):
            raise RunLifecycleError("RELEASE_REVOKED")

    async def _find_formal_publication(
        self,
        conn,
        *,
        principal_id: str,
        run_id: UUID,
        result_version: UUID,
    ) -> dict[str, Any] | None:
        return await (
            await conn.execute(
                """
                SELECT result.result_version, result.run_id, result.release_id,
                       result.confirmed_profile_version, result.result_kind,
                       result.source_package_sha256,
                       package.package_sha256,
                       report.report_sha256, report.status,
                       report.stripped_claim_ids,
                       run.state
                FROM run_result result
                JOIN run ON run.run_id = result.run_id
                JOIN run_evidence_package package
                  ON package.result_version = result.result_version
                JOIN run_verification_report report
                  ON report.result_version = result.result_version
                WHERE result.result_version = %s
                  AND result.run_id = %s
                  AND run.principal_id = %s
                """,
                (result_version, run_id, principal_id),
            )
        ).fetchone()

    def _replayed_formal_publication(
        self,
        row: dict[str, Any],
        *,
        source_package_sha256: str,
    ) -> FormalPublication:
        if (
            row["state"] != "SUCCEEDED"
            or row["source_package_sha256"] != source_package_sha256
        ):
            raise RunLifecycleError("RESULT_VERSION_CONFLICT")
        return FormalPublication(
            accepted=True,
            reason=None,
            run_id=row["run_id"],
            result_version=row["result_version"],
            result_kind=row["result_kind"],
            verification_status=row["status"],
            evidence_package_sha256=row["package_sha256"],
            verification_report_sha256=row["report_sha256"],
            stripped_claim_ids=tuple(row["stripped_claim_ids"]),
            replayed=True,
        )

    async def _fail_blocked_formal_package(
        self,
        command: PublishFormalResultCommand,
        *,
        report: VerificationReport,
        result_version: UUID,
    ) -> FormalPublication:
        report_payload = verification_report_payload(report)
        conn = await self._connect()
        try:
            async with conn.transaction():
                run = await (
                    await conn.execute(
                        """
                        SELECT run_id, state, stage, state_version, release_id,
                               confirmed_profile_version, lease_owner,
                               lease_epoch, cancel_requested_at
                        FROM run
                        WHERE run_id = %s AND principal_id = %s
                        FOR UPDATE
                        """,
                        (command.run_id, command.principal_id),
                    )
                ).fetchone()
                if run is None:
                    raise RunLifecycleError("RUN_NOT_FOUND")
                if (
                    run["state"] != "RUNNING"
                    or run["state_version"] != command.expected_state_version
                    or run["lease_owner"] != self._worker_owner
                    or run["lease_epoch"] != command.expected_lease_epoch
                    or run["release_id"] != command.package.release_id
                    or (
                        run["confirmed_profile_version"] is not None
                        and str(run["confirmed_profile_version"])
                        != str(command.package.profile_version)
                    )
                ):
                    raise RunLifecycleError("RUN_STATE_CONFLICT")
                if run["cancel_requested_at"] is not None:
                    raise RunLifecycleError("RUN_STATE_CONFLICT")
                next_version = run["state_version"] + 1
                failed = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'FAILED',
                            stage = 'VERIFICATION_BLOCKED',
                            terminal_reason = 'VALIDATION_FAILED',
                            state_version = %s,
                            lease_owner = NULL,
                            lease_expires_at = NULL,
                            active_execution_started_at = NULL,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'RUNNING'
                          AND state_version = %s
                          AND lease_owner = %s
                          AND lease_epoch = %s
                          AND cancel_requested_at IS NULL
                        RETURNING run_id
                        """,
                        (
                            next_version,
                            command.run_id,
                            command.expected_state_version,
                            self._worker_owner,
                            command.expected_lease_epoch,
                        ),
                    )
                ).fetchone()
                if failed is None:
                    raise RunLifecycleError("RUN_STATE_CONFLICT")
                await append_event(
                    conn,
                    run_id=command.run_id,
                    event_type="ERROR",
                    stage="VERIFICATION_BLOCKED",
                    state_version=next_version,
                    payload={
                        "code": "VALIDATION_FAILED",
                        "message": "正式证据包未通过发布门禁",
                        "retryable": False,
                        "verification_report": report_payload,
                    },
                    payload_version=2,
                )
        finally:
            await conn.close()
        return FormalPublication(
            accepted=False,
            reason="VALIDATION_FAILED",
            run_id=command.run_id,
            result_version=result_version,
            result_kind=None,
            verification_status="BLOCKED",
            evidence_package_sha256="",
            verification_report_sha256=payload_sha256(report),
            stripped_claim_ids=(),
        )

    @staticmethod
    def _trusted_string_tuple(value, field: str) -> tuple[str, ...]:
        if value is None:
            return ()
        if not isinstance(value, (list, tuple)) or not all(
            isinstance(item, str) and item
            for item in value
        ):
            raise RunLifecycleError(
                "RETRIEVAL_SCOPE_INVALID",
                f"{field} must be a list of non-empty strings",
            )
        return tuple(value)

    async def _expire_due_hitl(self, *, principal_id: str, run_id: UUID) -> bool:
        conn = await self._connect()
        try:
            async with conn.transaction():
                run = await (
                    await conn.execute(
                        """
                        SELECT run_id, state, stage, state_version,
                               active_execution_remaining_ms,
                               task_kind
                        FROM run
                        WHERE run_id = %s AND principal_id = %s
                        FOR UPDATE
                        """,
                        (run_id, principal_id),
                    )
                ).fetchone()
                if run is None or run["state"] != "WAITING_HITL":
                    return False
                interrupt = await (
                    await conn.execute(
                        """
                        SELECT interrupt_id, expires_at
                        FROM run_interrupt
                        WHERE run_id = %s AND state = 'OPEN'
                        ORDER BY created_at DESC
                        LIMIT 1
                        FOR UPDATE
                        """,
                        (run_id,),
                    )
                ).fetchone()
                if interrupt is None or interrupt["expires_at"] > self._clock():
                    return False
                next_version = run["state_version"] + 1
                await conn.execute(
                    """
                    UPDATE run_interrupt
                    SET state = 'EXPIRED'
                    WHERE interrupt_id = %s AND state = 'OPEN'
                    """,
                    (interrupt["interrupt_id"],),
                )
                expired = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'EXPIRED',
                            terminal_reason = 'HITL_TIMEOUT',
                            state_version = %s,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'WAITING_HITL'
                          AND state_version = %s
                        RETURNING run_id
                        """,
                        (next_version, run_id, run["state_version"]),
                    )
                ).fetchone()
                if expired is None:
                    return False
                next_seq = await self._next_event_seq(conn, run_id)
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type, stage, state_version,
                        payload_version, payload
                    )
                    VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                    """,
                    (
                        run_id,
                        next_seq,
                        run["stage"],
                        next_version,
                        Jsonb(
                            {
                                "from_state": "WAITING_HITL",
                                "to_state": "EXPIRED",
                                "terminal_reason": "HITL_TIMEOUT",
                            }
                        ),
                    ),
                )
                self._record_run_terminal_observation(
                    run,
                    state="EXPIRED",
                    terminal_reason="HITL_TIMEOUT",
                )
                return True
        finally:
            await conn.close()

    async def _run_due_work_once(self) -> None:
        """内部 scheduler adapter 的单次扫描；不是公开 seam。"""
        now = self._clock()
        if self._worker_principal_id is not None:
            run_principal_filter = "principal_id = %s"
            hitl_principal_filter = "r.principal_id = %s"
            principal_params: tuple[str, ...] = (
                self._worker_principal_id,
            )
        else:
            run_principal_filter = "principal_id NOT LIKE %s"
            hitl_principal_filter = "r.principal_id NOT LIKE %s"
            principal_params = (
                f"{EVALUATION_PRINCIPAL_PREFIX}%",
            )
        conn = await self._connect()
        try:
            runnable = await (
                await conn.execute(
                    f"""
                    SELECT run_id, task_kind, state, stage,
                           otel_trace_id, otel_root_span_id,
                           otel_last_attempt_span_id,
                           otel_trace_sampled
                    FROM run
                    WHERE ((
                        state = 'QUEUED'
                    ) OR (
                        state = 'RUNNING'
                        AND (
                            lease_expires_at IS NULL
                            OR lease_expires_at <= %s
                        )
                    ))
                      AND {run_principal_filter}
                    ORDER BY created_at, run_id
                    LIMIT %s
                    """,
                    (now, *principal_params, self._max_active_runs),
                )
            ).fetchall()
            expired_hitl = await (
                await conn.execute(
                    f"""
                    SELECT r.run_id, r.principal_id
                    FROM run r
                    JOIN run_interrupt i ON i.run_id = r.run_id
                    WHERE r.state = 'WAITING_HITL'
                      AND i.state = 'OPEN'
                      AND i.expires_at <= %s
                      AND {hitl_principal_filter}
                    ORDER BY i.expires_at, r.run_id
                    LIMIT 20
                    """,
                    (now, *principal_params),
                )
            ).fetchall()
        finally:
            await conn.close()

        for row in runnable:
            async with run_attempt_span(
                row,
                recovery_expected=(
                    str(row.get("state") or "").strip().upper()
                    == "RUNNING"
                ),
            ):
                await self._process_profile_run_in_attempt(
                    row["run_id"]
                )
        for row in expired_hitl:
            await self._expire_due_hitl(
                principal_id=row["principal_id"],
                run_id=row["run_id"],
            )

    async def run_due_work_once(self) -> None:
        """内部 worker scheduler 的公开协作方法；仍由 RunLifecycle 掌握状态机。"""
        await self._run_due_work_once()

    async def _enforce_runtime_capacity(
        self,
        conn,
        command: SubmitRunCommand,
    ) -> None:
        queued = await (
            await conn.execute(
                "SELECT count(*)::int FROM run WHERE state = 'QUEUED'"
            )
        ).fetchone()
        if queued is not None and int(queued["count"]) >= self._max_queued_runs:
            runtime_metrics.record_run_queue_rejection(
                command.task_kind,
                "GLOBAL_QUEUE_FULL",
            )
            raise RunLifecycleError(
                "CAPACITY_EXCEEDED",
                "当前排队任务已满，请稍后重试。",
            )
        active = await (
            await conn.execute(
                """
                SELECT count(*)::int
                FROM run
                WHERE principal_id = %s
                  AND state IN ('QUEUED', 'RUNNING')
                """,
                (command.principal_id,),
            )
        ).fetchone()
        if (
            active is not None
            and int(active["count"]) >= self._max_active_runs_per_principal
        ):
            runtime_metrics.record_run_queue_rejection(
                command.task_kind,
                "PRINCIPAL_ACTIVE_LIMIT",
            )
            raise RunLifecycleError(
                "CAPACITY_EXCEEDED",
                "当前账号的进行中任务过多，请稍后重试。",
            )

    async def ResumeRun(self, command: ResumeRunCommand) -> RunReceipt:
        if await self._expire_due_hitl(
            principal_id=command.principal_id,
            run_id=command.run_id,
        ):
            raise RunLifecycleError("INTERRUPT_EXPIRED")
        answer_payload = self._resume_answer_payload(command)
        request_hash = self._request_hash(
            {
                "run_id": str(command.run_id),
                "interrupt_id": str(command.interrupt_id),
                "expected_state_version": command.expected_state_version,
                "profile_version": (
                    str(command.profile_version) if command.profile_version else None
                ),
                "answer": answer_payload,
            }
        )
        scope_key = f"run:{command.run_id}"
        receipt_lock = (
            f"{command.principal_id}:RESUME_RUN:{scope_key}:{command.idempotency_key}"
        )

        conn = await self._connect()
        try:
            async with conn.transaction():
                await self._raise_if_principal_unavailable(
                    conn,
                    command.principal_id,
                )
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (receipt_lock,),
                )
                replay = await self._find_receipt(
                    conn,
                    principal_id=command.principal_id,
                    operation="RESUME_RUN",
                    scope_key=scope_key,
                    idempotency_key=command.idempotency_key,
                )
                if replay is not None:
                    if replay["request_hash"] != request_hash:
                        raise RunLifecycleError("IDEMPOTENCY_CONFLICT")
                    receipt = self._receipt_from_response(replay["response"], replayed=True)
                    accepted_receipt = receipt
                else:
                    run = await (
                        await conn.execute(
                            """
                            SELECT run_id, session_id, task_kind,
                                   state, stage, state_version,
                                   release_id, working_profile_version,
                                   parent_result_version, task_input,
                                   runtime_resolution
                            FROM run
                            WHERE run_id = %s AND principal_id = %s
                            FOR UPDATE
                            """,
                            (command.run_id, command.principal_id),
                        )
                    ).fetchone()
                    if run is None:
                        raise RunLifecycleError("RUN_NOT_FOUND")
                    if run["state"] in {
                        "EXPIRED",
                        "BLOCKED",
                        "SUCCEEDED",
                        "FAILED",
                        "CANCELLED",
                    }:
                        raise RunLifecycleError("RUN_ALREADY_TERMINAL")
                    if run["state"] != "WAITING_HITL":
                        existing_interrupt = await (
                            await conn.execute(
                                """
                                SELECT state
                                FROM run_interrupt
                                WHERE interrupt_id = %s AND run_id = %s
                                """,
                                (command.interrupt_id, command.run_id),
                            )
                        ).fetchone()
                        if (
                            existing_interrupt is not None
                            and existing_interrupt["state"] != "OPEN"
                        ):
                            raise RunLifecycleError("INTERRUPT_CONSUMED")
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    if run["state_version"] != command.expected_state_version:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")

                    interrupt = await (
                        await conn.execute(
                            """
                            SELECT interrupt_id, kind, state, payload, expires_at
                            FROM run_interrupt
                            WHERE interrupt_id = %s AND run_id = %s
                            FOR UPDATE
                            """,
                            (command.interrupt_id, command.run_id),
                        )
                    ).fetchone()
                    if interrupt is None:
                        raise RunLifecycleError("INTERRUPT_NOT_FOUND")
                    if interrupt["state"] != "OPEN":
                        raise RunLifecycleError("INTERRUPT_CONSUMED")
                    if interrupt["expires_at"] <= self._clock():
                        raise RunLifecycleError("INTERRUPT_EXPIRED")

                    release = await (
                        await conn.execute(
                            """
                            SELECT status, revoked_at
                            FROM release
                            WHERE release_id = %s
                            """,
                            (run["release_id"],),
                        )
                    ).fetchone()
                    if (
                        release is None
                        or release["status"] == "REVOKED"
                        or release["revoked_at"] is not None
                    ):
                        raise RunLifecycleError("RELEASE_REVOKED")

                    if isinstance(command.answer, NaturalLanguageAnswer) and (
                        interrupt["kind"]
                        not in {
                            "INTAKE_ASK",
                            "PROFILE_CONFIRM",
                            "READONLY_INQUIRY_CLARIFY",
                        }
                        or interrupt["payload"].get("region_clarification")
                    ):
                        raise RunLifecycleError("NATURAL_LANGUAGE_ANSWER_NOT_ALLOWED")
                    if isinstance(command.answer, ConfirmProfileAnswer) and interrupt["kind"] != "PROFILE_CONFIRM":
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    if (
                        isinstance(
                            command.answer,
                            GlobalHealthPrerequisiteAnswer,
                        )
                        and interrupt["kind"]
                        != GLOBAL_HEALTH_INTERRUPT_KIND
                    ):
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    interrupt_version = interrupt["payload"].get("profile_version")
                    is_readonly_clarification = (
                        interrupt["kind"]
                        == "READONLY_INQUIRY_CLARIFY"
                    )
                    readonly_task_input: dict[str, Any] | None = None
                    readonly_runtime_resolution: dict[str, Any] | None = None
                    if is_readonly_clarification:
                        if not isinstance(
                            command.answer,
                            (NaturalLanguageAnswer, AnswerFields),
                        ):
                            raise RunLifecycleError(
                                "RUN_STATE_CONFLICT"
                            )
                        if command.profile_version is not None:
                            raise RunLifecycleError(
                                "PROFILE_VERSION_CONFLICT"
                            )
                        if run["task_kind"] == "POLICY_QA":
                            existing_input = PolicyQaInput(
                                **dict(run["task_input"] or {})
                            )
                            merged_input = (
                                await self._merge_readonly_clarification_answer(
                                    conn,
                                    existing=existing_input,
                                    interrupt_payload=dict(
                                        interrupt["payload"] or {}
                                    ),
                                    answer=command.answer,
                                    release_id=run["release_id"],
                                    session_id=run["session_id"],
                                    principal_id=command.principal_id,
                                )
                            )
                            resolution = (
                                await self._resolve_readonly_policy_query(
                                    conn,
                                    command=SubmitRunCommand(
                                        principal_id=command.principal_id,
                                        session_id=run["session_id"],
                                        task_kind="POLICY_QA",
                                        input=merged_input,
                                        idempotency_key=(
                                            command.idempotency_key
                                        ),
                                        user_message=(
                                            merged_input.query_text
                                        ),
                                    ),
                                    session_id=run["session_id"],
                                    release_id=run["release_id"],
                                    policy_input=merged_input,
                                )
                            )
                            if resolution.clarification is not None:
                                raise RunLifecycleError(
                                    str(
                                        resolution.clarification.get(
                                            "reason_code"
                                        )
                                        or (
                                            "READONLY_APPLICABLE_"
                                            "SCOPE_REQUIRED"
                                        )
                                    ),
                                    self._readonly_clarification_question(
                                        resolution.clarification
                                    ),
                                )
                            readonly_task_input = (
                                self._normalized_policy_qa_task_input(
                                    merged_input,
                                    resolution,
                                )
                            )
                            readonly_runtime_resolution = (
                                resolution.as_dict()
                            )
                        elif run["task_kind"] == "EXPLAIN_RESULT":
                            candidate_ref, school_id = (
                                await self._merge_explain_candidate_clarification(
                                    conn,
                                    parent_result_version=run[
                                        "parent_result_version"
                                    ],
                                    interrupt_payload=dict(
                                        interrupt["payload"] or {}
                                    ),
                                    answer=command.answer,
                                    principal_id=command.principal_id,
                                    session_id=run["session_id"],
                                )
                            )
                            updated_resolution = dict(
                                run["runtime_resolution"] or {}
                            )
                            updated_resolution[
                                "clarification"
                            ] = None
                            updated_resolution[
                                "resolved_candidate_ref"
                            ] = candidate_ref
                            updated_resolution[
                                "resolved_school_id"
                            ] = school_id
                            updated_resolution[
                                "authorized_tools"
                            ] = list(
                                AUTHORIZED_TOOLS_BY_MODE[
                                    str(
                                        updated_resolution.get(
                                            "effective_mode"
                                        )
                                        or ""
                                    )
                                ]
                            )
                            readonly_runtime_resolution = (
                                updated_resolution
                            )
                        else:
                            raise RunLifecycleError(
                                "RUN_STATE_CONFLICT"
                            )
                    elif interrupt["kind"] == "PROFILE_CONFIRM":
                        if not isinstance(
                            command.answer,
                            (ConfirmProfileAnswer, RejectOrEditProfileAnswer, NaturalLanguageAnswer),
                        ):
                            raise RunLifecycleError("RUN_STATE_CONFLICT")
                        if (
                            command.profile_version is None
                            or str(command.profile_version) != interrupt_version
                            or command.profile_version != run["working_profile_version"]
                        ):
                            raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
                    elif (
                        interrupt["kind"]
                        == GLOBAL_HEALTH_INTERRUPT_KIND
                    ):
                        if not isinstance(
                            command.answer,
                            GlobalHealthPrerequisiteAnswer,
                        ):
                            raise RunLifecycleError(
                                "RUN_STATE_CONFLICT"
                            )
                        if (
                            command.profile_version is not None
                            and interrupt_version
                            and str(command.profile_version)
                            != str(interrupt_version)
                        ):
                            raise RunLifecycleError(
                                "PROFILE_VERSION_CONFLICT"
                            )
                    elif not is_readonly_clarification:
                        if (
                            command.profile_version is None
                            or command.profile_version != run["working_profile_version"]
                        ):
                            raise RunLifecycleError("PROFILE_VERSION_CONFLICT")

                    is_global_health_interrupt = (
                        interrupt["kind"]
                        == GLOBAL_HEALTH_INTERRUPT_KIND
                    )
                    command_id = uuid4()
                    next_version = run["state_version"] + 1
                    next_seq = await self._next_event_seq(conn, run["run_id"])
                    target_state = "QUEUED"
                    target_stage = run["stage"]
                    terminal_reason = None
                    if is_readonly_clarification:
                        target_stage = (
                            "EXPLAINING"
                            if run["task_kind"] == "EXPLAIN_RESULT"
                            else "READONLY_INQUIRY_QUEUED"
                        )
                    if is_global_health_interrupt:
                        await conn.execute(
                            """
                            SELECT pg_advisory_xact_lock(
                                hashtextextended(%s, 0)
                            )
                            """,
                            (
                                global_health_state_lock_key(
                                    command.principal_id
                                ),
                            ),
                        )
                        health_state = str(
                            answer_payload.get("state") or ""
                        )
                        if health_state not in {
                            GLOBAL_HEALTH_STATE_CONFIRMED_NONE,
                            GLOBAL_HEALTH_STATE_STOPPED,
                        }:
                            raise RunLifecycleError(
                                "GLOBAL_HEALTH_ANSWER_INVALID"
                            )
                        existing_health = await (
                            await conn.execute(
                                """
                                SELECT state
                                FROM principal_global_health_prerequisite_state
                                WHERE principal_id = %s
                                FOR UPDATE
                                """,
                                (command.principal_id,),
                            )
                        ).fetchone()
                        if (
                            existing_health is not None
                            and existing_health["state"] != health_state
                        ):
                            raise RunLifecycleError(
                                "GLOBAL_HEALTH_STATE_CONFLICT"
                            )
                        global_payload = (
                            interrupt["payload"].get(
                                "global_health_prerequisite"
                            )
                            or {}
                        )
                        question_payload = (
                            global_payload.get("question") or {}
                        )
                        policy_payload = (
                            question_payload.get("policy") or {}
                        )
                        policy_identity_id = str(
                            policy_payload.get(
                                "policy_identity_id"
                            )
                            or ""
                        )
                        policy_revision_id = str(
                            policy_payload.get("revision_id") or ""
                        )
                        revision_sha256 = str(
                            policy_payload.get("revision_sha256")
                            or ""
                        )
                        question_version = str(
                            question_payload.get("question_version")
                            or global_payload.get("question_version")
                            or GLOBAL_HEALTH_QUESTION_VERSION
                        )
                        if not (
                            policy_identity_id
                            and policy_revision_id
                            and revision_sha256
                        ):
                            raise RunLifecycleError(
                                GLOBAL_HEALTH_POLICY_UNAVAILABLE
                            )
                        await store_global_health_state(
                            conn,
                            principal_id=command.principal_id,
                            state=health_state,
                            policy_identity_id=policy_identity_id,
                            policy_revision_id=policy_revision_id,
                            revision_sha256=revision_sha256,
                            question_version=question_version,
                        )
                        if (
                            health_state
                            == GLOBAL_HEALTH_STATE_STOPPED
                        ):
                            target_state = "BLOCKED"
                            target_stage = "GLOBAL_HEALTH_STOPPED"
                            terminal_reason = (
                                GLOBAL_HEALTH_STOPPED_REASON
                            )
                        else:
                            target_stage = "GLOBAL_HEALTH_CONFIRMED"
                    await conn.execute(
                        """
                        UPDATE run_interrupt
                        SET state = 'CONSUMED',
                            consumed_by_command_id = %s,
                            answer_payload = %s,
                            applied_at = CASE
                                WHEN %s THEN NOW()
                                ELSE applied_at
                            END
                        WHERE interrupt_id = %s
                          AND state = 'OPEN'
                        """,
                        (
                            command_id,
                            Jsonb(answer_payload),
                            is_global_health_interrupt,
                            command.interrupt_id,
                        ),
                    )
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = %s,
                            stage = %s,
                            terminal_reason = %s,
                            state_version = %s,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'WAITING_HITL'
                          AND state_version = %s
                        """,
                        (
                            target_state,
                            target_stage,
                            terminal_reason,
                            next_version,
                            run["run_id"],
                            run["state_version"],
                        ),
                    )
                    if is_readonly_clarification:
                        if run["task_kind"] == "POLICY_QA":
                            await conn.execute(
                                """
                                UPDATE run
                                SET task_input = %s,
                                    runtime_resolution = %s,
                                    updated_at = NOW()
                                WHERE run_id = %s
                                """,
                                (
                                    Jsonb(readonly_task_input or {}),
                                    Jsonb(
                                        readonly_runtime_resolution
                                        or {}
                                    ),
                                    run["run_id"],
                                ),
                            )
                        else:
                            await conn.execute(
                                """
                                UPDATE run
                                SET runtime_resolution = %s,
                                    updated_at = NOW()
                                WHERE run_id = %s
                                """,
                                (
                                    Jsonb(
                                        readonly_runtime_resolution
                                        or {}
                                    ),
                                    run["run_id"],
                                ),
                            )
                    await conn.execute(
                        """
                        INSERT INTO run_event (
                            run_id, event_seq, event_type, stage, state_version,
                            payload_version, payload
                        )
                        VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                        """,
                        (
                            run["run_id"],
                            next_seq,
                            target_stage,
                            next_version,
                            Jsonb(
                                {
                                    "from_state": "WAITING_HITL",
                                    "to_state": target_state,
                                    "interrupt_id": str(command.interrupt_id),
                                    **(
                                        {
                                            "terminal_reason": (
                                                terminal_reason
                                            )
                                        }
                                        if terminal_reason
                                        else {}
                                    ),
                                }
                            ),
                        ),
                    )
                    accepted_receipt = RunReceipt(
                        accepted=True,
                        reason=None,
                        run_id=run["run_id"],
                        session_id=run["session_id"],
                        state=target_state,
                        stage=target_stage,
                        state_version=next_version,
                        first_event_seq=next_seq,
                    )
                    await self._save_receipt(
                        conn,
                        principal_id=command.principal_id,
                        operation="RESUME_RUN",
                        scope_key=scope_key,
                        idempotency_key=command.idempotency_key,
                        request_hash=request_hash,
                        receipt=accepted_receipt,
                        target_run_id=run["run_id"],
                    )
                    await self._store_messages(
                        conn,
                        session_id=run["session_id"],
                        run_id=run["run_id"],
                        messages=(
                            ChatMessageInput(
                                client_message_id=(
                                    f"server:{run['run_id']}:"
                                    f"{command.interrupt_id}:user"
                                ),
                                role="USER",
                                kind="TEXT",
                                content=(
                                    command.answer.text
                                    if isinstance(command.answer, NaturalLanguageAnswer)
                                    else (
                                        "选择当前报告中的候选专业组"
                                        if run["task_kind"]
                                        == "EXPLAIN_RESULT"
                                        else "补充招生章程查询范围"
                                    )
                                    if is_readonly_clarification
                                    else "提交健康前置确认"
                                    if isinstance(
                                        command.answer,
                                        GlobalHealthPrerequisiteAnswer,
                                    )
                                    else "确认画像" if isinstance(command.answer, ConfirmProfileAnswer)
                                    else "修改或补充画像信息"
                                ),
                                metadata=(
                                    {
                                        "readonly_inquiry_clarification_answer": True
                                    }
                                    if is_readonly_clarification
                                    else None
                                ),
                            ),
                            ChatMessageInput(
                                client_message_id=(
                                    f"server:{run['run_id']}:"
                                    f"{command.interrupt_id}:assistant"
                                ),
                                role="ASSISTANT",
                                kind="TEXT",
                                content=(
                                    (
                                        "已明确当前报告中的候选专业组，正在继续核对解释。"
                                        if run["task_kind"]
                                        == "EXPLAIN_RESULT"
                                        else "已补充查询范围，正在核对招生章程。"
                                    )
                                    if is_readonly_clarification
                                    else (
                                        "健康前置确认处于停止推荐状态，"
                                        "本次不会生成个性化推荐。"
                                        if target_state == "BLOCKED"
                                        else "健康前置确认已通过，"
                                        "将继续核验招生计划与资格规则。"
                                    )
                                    if isinstance(
                                        command.answer,
                                        GlobalHealthPrerequisiteAnswer,
                                    )
                                    else (
                                        "已确认画像，正在核验招生计划与资格规则。"
                                        if isinstance(command.answer, ConfirmProfileAnswer)
                                        else "已受理补充信息，处理完成后仍需确认画像。"
                                    )
                                ),
                            ),
                        ),
                    )
                    await conn.execute(
                        "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                        (run["session_id"],),
                    )
            if self._auto_profile:
                if (
                    accepted_receipt.accepted
                    and accepted_receipt.state == "QUEUED"
                ):
                    await self._resume_accepted_hook(command.run_id)
                    await self._process_profile_run(command.run_id)
            return accepted_receipt
        finally:
            await conn.close()

    async def ConfirmRunHandoff(
        self,
        command: ConfirmRunHandoffCommand,
    ) -> RunHandoffConfirmation:
        if not command.idempotency_key.strip():
            raise RunLifecycleError("IDEMPOTENCY_KEY_REQUIRED")
        conn = await self._connect()
        expired = False
        stale = False
        new_run_id: UUID | None = None
        try:
            async with conn.transaction():
                await self._raise_if_principal_unavailable(
                    conn,
                    command.principal_id,
                )
                await conn.execute(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtextextended(%s, 0)
                    )
                    """,
                    (f"run-handoff:{command.handoff_id}",),
                )
                row = await (
                    await conn.execute(
                        """
                        SELECT handoff.handoff_id,
                               handoff.source_run_id,
                               handoff.principal_id,
                               handoff.session_id,
                               handoff.handoff_kind,
                               handoff.intent_text,
                               handoff.status,
                               handoff.expires_at,
                               handoff.consumed_by_run_id,
                               source_run.task_kind AS source_task_kind,
                               source_run.state AS source_state,
                               source_run.result_version
                                   AS source_result_version,
                               source_run.result_kind
                                   AS source_result_kind,
                               source_run.parent_result_version
                                   AS source_parent_result_version,
                               source_run.release_id
                                   AS source_release_id,
                               source_run.data_revision_set_id
                                   AS source_data_revision_set_id,
                               source_run.principal_id
                                   AS source_principal_id,
                               source_run.session_id
                                   AS source_session_id,
                               release.status AS release_status,
                               release.revoked_at AS release_revoked_at
                        FROM run_handoff handoff
                        JOIN run source_run
                          ON source_run.run_id = handoff.source_run_id
                        JOIN release
                          ON release.release_id = source_run.release_id
                        WHERE handoff.handoff_id = %s
                        FOR UPDATE OF handoff
                        """,
                        (command.handoff_id,),
                    )
                ).fetchone()
                if row is None:
                    raise RunLifecycleError(
                        "READONLY_HANDOFF_NOT_FOUND"
                    )
                if row["principal_id"] != command.principal_id:
                    raise RunLifecycleError("RUN_FORBIDDEN")
                if row["status"] == "CONSUMED":
                    existing = await (
                        await conn.execute(
                            """
                            SELECT task_kind, state
                            FROM run
                            WHERE run_id = %s
                            """,
                            (row["consumed_by_run_id"],),
                        )
                    ).fetchone()
                    if existing is None:
                        raise RunLifecycleError(
                            "READONLY_HANDOFF_STALE"
                        )
                    return RunHandoffConfirmation(
                        handoff_id=row["handoff_id"],
                        session_id=row["session_id"],
                        run_id=row["consumed_by_run_id"],
                        task_kind=existing["task_kind"],
                        status=str(existing["state"]),
                        replayed=True,
                    )
                if row["status"] == "EXPIRED":
                    raise RunLifecycleError(
                        "READONLY_HANDOFF_EXPIRED"
                    )
                if row["status"] == "CANCELLED":
                    raise RunLifecycleError(
                        "READONLY_HANDOFF_CANCELLED"
                    )
                if row["status"] != "OPEN":
                    raise RunLifecycleError(
                        "READONLY_HANDOFF_STALE"
                    )
                if row["expires_at"] <= self._clock():
                    await conn.execute(
                        """
                        UPDATE run_handoff
                        SET status = 'EXPIRED'
                        WHERE handoff_id = %s
                          AND status = 'OPEN'
                        """,
                        (row["handoff_id"],),
                    )
                    expired = True
                else:
                    stale_reason = (
                        await self._run_handoff_source_stale_reason(
                            conn,
                            row,
                        )
                    )
                    if stale_reason:
                        await conn.execute(
                            """
                            UPDATE run_handoff
                            SET status = 'STALE'
                            WHERE handoff_id = %s
                              AND status = 'OPEN'
                            """,
                            (row["handoff_id"],),
                        )
                        stale = True
                    else:
                        parent_version = row[
                            "source_parent_result_version"
                        ]
                        parent_profile = (
                            await self._parent_result_profile_with_conn(
                                conn,
                                principal_id=command.principal_id,
                                session_id=row["session_id"],
                                parent_result_version=parent_version,
                            )
                        )
                        intent_text = str(
                            row["intent_text"] or ""
                        ).strip()
                        revised_profile = (
                            self._apply_conversation_constraints(
                                parent_profile,
                                intent_text,
                            )
                        )
                        if self._requests_more_rush(intent_text):
                            revised_profile = replace(
                                revised_profile,
                                risk_appetite="aggressive",
                                allocation_request="MORE_RUSH",
                            )
                        data_revision_set_id = (
                            await self._scope_data_revision_set_id(
                                conn,
                                province=revised_profile.province,
                                application_year=(
                                    revised_profile.application_year
                                ),
                                category=revised_profile.category,
                                batch=(
                                    revised_profile.batch or ""
                                ),
                            )
                        )
                        if not data_revision_set_id:
                            data_revision_set_id = str(
                                row[
                                    "source_data_revision_set_id"
                                ]
                                or ""
                            )
                        new_run_id = uuid4()
                        await conn.execute(
                            """
                            INSERT INTO run (
                                run_id, session_id, principal_id,
                                parent_result_version, task_kind,
                                task_input, state, stage, state_version,
                                release_id, data_revision_set_id
                            )
                            VALUES (
                                %s, %s, %s, %s, 'REVISE_PLAN',
                                %s, 'QUEUED', 'INTAKE', 1, %s, %s
                            )
                            """,
                            (
                                new_run_id,
                                row["session_id"],
                                command.principal_id,
                                parent_version,
                                Jsonb(asdict(revised_profile)),
                                row["source_release_id"],
                                data_revision_set_id,
                            ),
                        )
                        await conn.execute(
                            """
                            INSERT INTO run_event (
                                run_id, event_seq, event_type,
                                stage, state_version, payload_version,
                                payload
                            )
                            VALUES (
                                %s, 1, 'STATE_CHANGED', 'INTAKE',
                                1, 1, %s
                            )
                            """,
                            (
                                new_run_id,
                                Jsonb(
                                    {
                                        "from_state": None,
                                        "to_state": "QUEUED",
                                        "source": (
                                            "HANDOFF_REVISE_PLAN"
                                        ),
                                        "handoff_id": str(
                                            row["handoff_id"]
                                        ),
                                    }
                                ),
                            ),
                        )
                        synthetic_command = SubmitRunCommand(
                            principal_id=command.principal_id,
                            session_id=row["session_id"],
                            task_kind="REVISE_PLAN",
                            input=revised_profile,
                            idempotency_key=(
                                command.idempotency_key
                            ),
                            parent_result_version=parent_version,
                            user_message=intent_text,
                        )
                        await self._update_session_for_run(
                            conn,
                            session_id=row["session_id"],
                            command=synthetic_command,
                            run_id=new_run_id,
                        )
                        await self._store_messages(
                            conn,
                            session_id=row["session_id"],
                            run_id=new_run_id,
                            messages=(
                                ChatMessageInput(
                                    client_message_id=(
                                        f"server:{new_run_id}:handoff"
                                    ),
                                    role="ASSISTANT",
                                    kind="PROGRESS",
                                    content=(
                                        "已确认调整当前方案，"
                                        "正在整理新的画像条件。"
                                    ),
                                    metadata={
                                        "source": (
                                            "HANDOFF_REVISE_PLAN"
                                        ),
                                        "handoff_id": str(
                                            row["handoff_id"]
                                        ),
                                    },
                                ),
                            ),
                        )
                        await conn.execute(
                            """
                            UPDATE run_handoff
                            SET status = 'CONSUMED',
                                consumed_by_run_id = %s,
                                consumed_at = NOW()
                            WHERE handoff_id = %s
                              AND status = 'OPEN'
                            """,
                            (new_run_id, row["handoff_id"]),
                        )
            if expired:
                raise RunLifecycleError(
                    "READONLY_HANDOFF_EXPIRED"
                )
            if stale:
                raise RunLifecycleError(
                    "READONLY_HANDOFF_STALE"
                )
            if new_run_id is None:
                raise RunLifecycleError(
                    "READONLY_HANDOFF_STALE"
                )
            if self._auto_profile:
                await self._ensure_profile_runtime()
                await self._process_profile_run(new_run_id)
            return RunHandoffConfirmation(
                handoff_id=command.handoff_id,
                session_id=row["session_id"],
                run_id=new_run_id,
                task_kind="REVISE_PLAN",
                status="QUEUED",
                replayed=False,
            )
        finally:
            await conn.close()

    async def _run_handoff_source_stale_reason(
        self,
        conn,
        row: dict[str, Any],
    ) -> str:
        if (
            row["source_principal_id"] != row["principal_id"]
            or row["source_session_id"] != row["session_id"]
            or row["source_task_kind"]
            not in {"EXPLAIN_RESULT", "POLICY_QA"}
            or row["source_state"] != "SUCCEEDED"
            or row["source_result_version"] is None
            or row["source_result_kind"]
            not in {"EXPLAIN_RESULT", "POLICY_ANSWER"}
        ):
            return "SOURCE_RESULT_STALE"
        release_ready = (
            row["release_status"] == "PUBLISHED"
            or (
                row["release_status"] == "STAGING"
                and row["source_release_id"]
                == self._evaluation_staging_release_id
            )
        )
        if (
            not release_ready
            or row["release_revoked_at"] is not None
        ):
            return "RELEASE_REVOKED"
        source_result = await (
            await conn.execute(
                """
                SELECT payload
                FROM run_result
                WHERE result_version = %s
                  AND run_id = %s
                  AND release_id = %s
                  AND result_kind = %s
                """,
                (
                    row["source_result_version"],
                    row["source_run_id"],
                    row["source_release_id"],
                    row["source_result_kind"],
                ),
            )
        ).fetchone()
        if source_result is None:
            return "SOURCE_RESULT_STALE"
        source_payload = source_result["payload"]
        suggested_actions = (
            source_payload.get("suggested_actions", ())
            if isinstance(source_payload, Mapping)
            else ()
        )
        if not any(
            isinstance(action, Mapping)
            and str(action.get("kind") or "")
            == "HANDOFF_REVISE_PLAN"
            and str(action.get("handoff_id") or "")
            == str(row["handoff_id"])
            for action in suggested_actions
        ):
            return "SOURCE_RESULT_STALE"
        result_state = await (
            await conn.execute(
                """
                SELECT status
                FROM run_result_state_event
                WHERE result_version = %s
                ORDER BY event_id DESC
                LIMIT 1
                """,
                (row["source_result_version"],),
            )
        ).fetchone()
        if (
            result_state is not None
            and result_state["status"] != "ACTIVE"
        ):
            return "SOURCE_RESULT_STALE"
        parent_version = row["source_parent_result_version"]
        if parent_version is None:
            return "PARENT_RESULT_REQUIRED"
        return await self._report_explanation_parent_freshness(
            conn,
            principal_id=row["principal_id"],
            session_id=row["session_id"],
            parent_result_version=parent_version,
        )

    async def _ensure_profile_runtime(self) -> None:
        async with self._runtime_lock:
            if self._saver is not None:
                return
            self._saver_cm = AsyncPostgresSaver.from_conn_string(self._dsn)
            self._saver = await self._saver_cm.__aenter__()
            await self._saver.setup()
            self._profile_graph = build_profile_graph(
                self._saver,
                self._algorithm_preview_for_graph,
            )

    @asynccontextmanager
    async def _agent_checkpoint_saver(
        self,
        *,
        agent_execution_id: UUID,
        lease: RunLeaseFence,
    ) -> AsyncIterator[FencedAgentCheckpointSaver]:
        async with FencedAgentCheckpointSaver.from_execution(
            self._dsn,
            agent_execution_id=agent_execution_id,
            lease=lease,
        ) as saver:
            yield saver

    @asynccontextmanager
    async def _agent_heartbeat(
        self,
        *,
        run_id: UUID,
        lease: RunLeaseFence,
    ) -> AsyncIterator[AgentLeaseHeartbeat]:
        async with agent_lease_heartbeat(
            self._dsn,
            run_id=run_id,
            lease=lease,
            lease_duration=self._lease_duration,
        ) as heartbeat:
            yield heartbeat

    async def _claim_run(self, conn, run_id: UUID) -> dict[str, Any] | None:
        with observed_span(
            "run.claim",
            {"run_id": str(run_id)},
        ) as span:
            row = await self._claim_run_impl(conn, run_id)
            if row is None:
                span.set_attribute("claimed", False)
                mark_span_success(span)
                return None
            task_kind = str(row.get("task_kind") or "")
            span.set_attribute("claimed", True)
            span.set_attribute("task_kind", task_kind)
            span.set_attribute(
                "lease_epoch",
                int(row.get("lease_epoch") or 0),
            )
            recovered = bool(row.get("_otel_recovery"))
            span.set_attribute("recovered", recovered)
            queue_wait = row.get("_otel_queue_wait_seconds")
            if queue_wait is not None:
                runtime_metrics.record_run_queue_wait(
                    task_kind,
                    float(queue_wait),
                )
            if recovered:
                execution = row.get("agent_execution")
                graph_name = (
                    str(
                        getattr(
                            execution,
                            "graph_name",
                            "",
                        )
                        or ""
                    )
                    if bool(
                        row.get("agent_execution_resumed")
                    )
                    else "run_lifecycle"
                )
                runtime_metrics.record_agent_recovery(
                    graph_name or "run_lifecycle",
                    "WORKER_TAKEOVER",
                )
            mark_span_success(span)
            return row

    async def _claim_run_impl(
        self,
        conn,
        run_id: UUID,
    ) -> dict[str, Any] | None:
        """取得执行权；租约未过期的其他 owner 不会被抢占。"""
        now = self._clock()
        async with conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended('orchestrator:runtime-active', 0))"
            )
            row = await (
                await conn.execute(
                    """
                    SELECT run_id, session_id, principal_id, task_kind,
                           parent_result_version,
                           task_input, state, stage,
                           state_version, release_id, working_profile_version,
                           confirmed_profile_version, lease_owner, lease_epoch,
                           data_revision_set_id,
                           runtime_resolution,
                           agent_execution_mode,
                           otel_trace_id, otel_root_span_id,
                           otel_last_attempt_span_id,
                           otel_trace_sampled,
                           lease_expires_at, active_execution_remaining_ms,
                           active_execution_started_at,
                           cancel_requested_at, created_at
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (run_id,),
                )
            ).fetchone()
            if row is None or row["state"] not in {"QUEUED", "RUNNING"}:
                return None
            if (
                row["state"] == "QUEUED"
                and row["confirmed_profile_version"] is not None
                and self._algo_client is None
            ):
                return None
            original_state = str(row["state"])
            original_lease_owner = row["lease_owner"]
            durable_agent = (
                row["agent_execution_mode"]
                == AGENT_EXECUTION_MODE_DURABLE
            )
            if original_state == "RUNNING":
                expires_at = row["lease_expires_at"]
                if expires_at is not None and expires_at > now:
                    return None
                remaining = row["active_execution_remaining_ms"]
                started_at = row["active_execution_started_at"]
                if started_at is not None:
                    elapsed_ms = max(0, int((now - started_at).total_seconds() * 1000))
                    remaining = max(0, remaining - elapsed_ms)
                if remaining <= 0:
                    return await self._expire_claimed_run(
                        conn,
                        row,
                        state_version=row["state_version"] + 1,
                        terminal_reason="EXECUTION_TIMEOUT",
                    )
            else:
                remaining = row["active_execution_remaining_ms"]
            active = await (
                await conn.execute(
                    """
                    SELECT count(*)::int
                    FROM run
                    WHERE state = 'RUNNING'
                      AND run_id <> %s
                      AND (
                          lease_expires_at IS NULL
                          OR lease_expires_at > %s
                      )
                    """,
                    (run_id, now),
                )
            ).fetchone()
            if (
                active is not None
                and int(active["count"]) >= self._max_active_runs
            ):
                return None

            durable_reclaim = (
                durable_agent and original_state == "RUNNING"
            )
            next_version = (
                row["state_version"]
                if durable_reclaim
                else row["state_version"] + 1
            )
            next_epoch = row["lease_epoch"] + 1
            next_expiry = now + self._lease_duration
            claimed = await (
                await conn.execute(
                        """
                    UPDATE run
                    SET state = 'RUNNING',
                        state_version = %s,
                        lease_owner = %s,
                        lease_epoch = %s,
                        lease_expires_at = %s,
                        active_execution_remaining_ms = %s,
                        active_execution_started_at = %s,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = %s
                      AND state_version = %s
                      AND lease_epoch = %s
                    RETURNING run_id, session_id, principal_id, task_kind,
                              parent_result_version,
                              task_input, state, stage,
                              state_version, release_id, working_profile_version,
                              confirmed_profile_version, lease_owner, lease_epoch,
                              data_revision_set_id,
                              runtime_resolution,
                              agent_execution_mode,
                              otel_trace_id, otel_root_span_id,
                              otel_last_attempt_span_id,
                              otel_trace_sampled,
                              lease_expires_at, active_execution_remaining_ms,
                              active_execution_started_at, created_at
                    """,
                    (
                        next_version,
                        self._worker_owner,
                        next_epoch,
                        next_expiry,
                        remaining,
                        now,
                        run_id,
                        row["state"],
                        row["state_version"],
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if claimed is None:
                return None
            lease = RunLeaseFence(
                self._worker_owner,
                next_epoch,
            )
            agent_execution: AgentExecutionRecord | None = None
            agent_execution_resumed = False
            if (
                durable_agent
                and row["cancel_requested_at"] is None
            ):
                try:
                    graph_name = agent_graph_name_for_task(
                        str(claimed["task_kind"] or "")
                    )
                    input_payload = agent_execution_input_payload(
                        claimed
                    )
                    input_sha256 = agent_execution_input_sha256(
                        input_payload
                    )
                    if durable_reclaim:
                        agent_execution = (
                            await self._agent_executions
                            .load_latest_execution(
                                conn,
                                run_id=run_id,
                                graph_name=graph_name,
                            )
                        )
                        if agent_execution is None:
                            raise AgentExecutionError(
                                AGENT_CHECKPOINT_MISSING,
                                "durable agent execution record is missing",
                            )
                        validate_agent_execution_identity(
                            agent_execution,
                            graph_name=graph_name,
                            graph_version=AGENT_GRAPH_VERSION_V1,
                            state_schema_version=(
                                AGENT_STATE_SCHEMA_VERSION
                            ),
                            input_sha256=input_sha256,
                        )
                        if original_lease_owner is not None:
                            agent_execution = (
                                await self._agent_executions
                                .record_resume(
                                    conn,
                                    agent_execution_id=(
                                        agent_execution
                                        .agent_execution_id
                                    ),
                                    lease=lease,
                                )
                            )
                            agent_execution_resumed = True
                    else:
                        (
                            agent_execution,
                            _,
                        ) = await self._agent_executions.create_or_load_execution(
                            conn,
                            run_id=run_id,
                            graph_name=graph_name,
                            graph_version=AGENT_GRAPH_VERSION_V1,
                            state_schema_version=(
                                AGENT_STATE_SCHEMA_VERSION
                            ),
                            input_payload=input_payload,
                            lease=lease,
                        )
                except AgentExecutionError as exc:
                    await self._park_claim(
                        conn,
                        claimed,
                        target_state="FAILED",
                        stage=str(claimed["stage"]),
                        terminal_reason=exc.reason,
                        error_message=str(exc),
                    )
                    return None

            emit_state_changed = not durable_reclaim
            next_seq = await self._next_event_seq(conn, run_id)
            if emit_state_changed:
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type,
                        stage, state_version,
                        payload_version, payload
                    )
                    VALUES (
                        %s, %s, 'STATE_CHANGED',
                        %s, %s, 1, %s
                    )
                    """,
                    (
                        run_id,
                        next_seq,
                        claimed["stage"],
                        next_version,
                        Jsonb(
                            {
                                "from_state": original_state,
                                "to_state": "RUNNING",
                                "lease_owner": (
                                    self._worker_owner
                                ),
                                "lease_epoch": next_epoch,
                            }
                        ),
                    ),
                )
                next_seq += 1
            if (
                agent_execution_resumed
                and agent_execution is not None
            ):
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type,
                        stage, state_version,
                        payload_version, payload
                    )
                    VALUES (
                        %s, %s, 'PROGRESS',
                        %s, %s, 1, %s
                    )
                    """,
                    (
                        run_id,
                        next_seq,
                        claimed["stage"],
                        next_version,
                        Jsonb(
                            {
                                "kind": (
                                    "agent_execution_recovery"
                                ),
                                "schema_version": 1,
                                "reason": "WORKER_TAKEOVER",
                                "resume_count": (
                                    agent_execution.resume_count
                                ),
                            }
                        ),
                    ),
                )
            result = dict(claimed)
            if agent_execution is not None:
                result["agent_execution"] = agent_execution
                result["agent_execution_resumed"] = (
                    agent_execution_resumed
                )
            result["_otel_recovery"] = (
                original_state == "RUNNING"
            )
            if original_state == "QUEUED" and next_epoch == 1:
                created_at = claimed["created_at"]
                if created_at.tzinfo is None:
                    created_at = created_at.replace(
                        tzinfo=timezone.utc
                    )
                observed_now = now
                if observed_now.tzinfo is None:
                    observed_now = observed_now.replace(
                        tzinfo=timezone.utc
                    )
                result["_otel_queue_wait_seconds"] = max(
                    0.0,
                    (
                        observed_now - created_at
                    ).total_seconds(),
                )
            return result

    async def _expire_claimed_run(
        self,
        conn,
        row,
        *,
        state_version: int,
        terminal_reason: str,
    ):
        await conn.execute(
            """
            UPDATE run
            SET state = 'FAILED',
                terminal_reason = %s,
                state_version = %s,
                lease_owner = NULL,
                lease_expires_at = NULL,
                active_execution_started_at = NULL,
                updated_at = NOW()
            WHERE run_id = %s
              AND state = %s
              AND state_version = %s
              AND lease_epoch = %s
            """,
            (
                terminal_reason,
                state_version,
                row["run_id"],
                row["state"],
                row["state_version"],
                row["lease_epoch"],
            ),
        )
        next_seq = await self._next_event_seq(conn, row["run_id"])
        await conn.execute(
            """
            INSERT INTO run_event (
                run_id, event_seq, event_type, stage, state_version,
                payload_version, payload
            )
            VALUES (%s, %s, 'ERROR', %s, %s, 1, %s)
            """,
            (
                row["run_id"],
                next_seq,
                row["stage"],
                state_version,
                Jsonb({"terminal_reason": terminal_reason}),
            ),
        )
        self._record_run_terminal_observation(
            row,
            state="FAILED",
            terminal_reason=terminal_reason,
        )
        return None

    async def _park_claim(
        self,
        conn,
        row,
        *,
        target_state: str,
        stage: str,
        terminal_reason: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any] | None:
        """释放当前 lease；仅当前 owner/epoch 可以提交。"""
        now = self._clock()
        remaining = row["active_execution_remaining_ms"]
        started_at = row["active_execution_started_at"]
        if started_at is not None:
            elapsed_ms = max(0, int((now - started_at).total_seconds() * 1000))
            remaining = max(0, remaining - elapsed_ms)
        next_version = row["state_version"] + 1
        parked = await (
            await conn.execute(
                """
                UPDATE run
                SET state = %s,
                    stage = %s,
                    terminal_reason = %s,
                    state_version = %s,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    active_execution_remaining_ms = %s,
                    active_execution_started_at = NULL,
                    updated_at = NOW()
                WHERE run_id = %s
                  AND state = 'RUNNING'
                  AND state_version = %s
                  AND lease_owner = %s
                  AND lease_epoch = %s
                RETURNING run_id, session_id, principal_id, task_input, state, stage,
                          state_version, release_id, working_profile_version,
                          confirmed_profile_version, lease_owner, lease_epoch,
                          lease_expires_at, active_execution_remaining_ms,
                          active_execution_started_at
                """,
                (
                    target_state,
                    stage,
                    terminal_reason,
                    next_version,
                    remaining,
                    row["run_id"],
                    row["state_version"],
                    self._worker_owner,
                    row["lease_epoch"],
                ),
            )
        ).fetchone()
        if parked is None:
            raise RunLifecycleError("RUN_STATE_CONFLICT")
        await append_event(
            conn,
            run_id=row["run_id"],
            event_type=(
                "ERROR"
                if target_state in {"FAILED", "EXPIRED"}
                else "STATE_CHANGED"
            ),
            stage=stage,
            state_version=next_version,
            payload={
                "from_state": "RUNNING",
                "to_state": target_state,
                "terminal_reason": terminal_reason,
                **({"message": error_message} if error_message else {}),
            },
        )
        self._record_run_terminal_observation(
            row,
            state=target_state,
            terminal_reason=terminal_reason or target_state,
        )
        return dict(parked)

    async def _consume_active_budget(
        self,
        conn,
        row: dict[str, Any],
    ) -> dict[str, Any] | None:
        now = self._clock()
        started_at = row["active_execution_started_at"]
        remaining = row["active_execution_remaining_ms"]
        if started_at is not None:
            remaining = max(
                0,
                remaining - int((now - started_at).total_seconds() * 1000),
            )
        if remaining <= 0:
            next_version = row["state_version"] + 1
            async with conn.transaction():
                failed = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'FAILED',
                            terminal_reason = 'EXECUTION_TIMEOUT',
                            state_version = %s,
                            active_execution_remaining_ms = 0,
                            lease_owner = NULL,
                            lease_expires_at = NULL,
                            active_execution_started_at = NULL,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'RUNNING'
                          AND state_version = %s
                          AND lease_owner = %s
                          AND lease_epoch = %s
                        RETURNING run_id
                        """,
                        (
                            next_version,
                            row["run_id"],
                            row["state_version"],
                            self._worker_owner,
                            row["lease_epoch"],
                        ),
                    )
                ).fetchone()
                if failed is None:
                    return None
                await append_event(
                    conn,
                    run_id=row["run_id"],
                    event_type="ERROR",
                    stage=row["stage"],
                    state_version=next_version,
                    payload={
                        "code": "EXECUTION_TIMEOUT",
                        "message": "主动执行额度已耗尽",
                        "retryable": False,
                    },
                )
            self._record_run_terminal_observation(
                row,
                state="FAILED",
                terminal_reason="EXECUTION_TIMEOUT",
            )
            return None

        async with conn.transaction():
            updated = await (
                await conn.execute(
                        """
                    UPDATE run
                    SET active_execution_remaining_ms = %s,
                        active_execution_started_at = %s,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        remaining,
                        now,
                        row["run_id"],
                        row["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
        if updated is None:
            return None
        consumed = dict(row)
        consumed["active_execution_remaining_ms"] = remaining
        consumed["active_execution_started_at"] = now
        return consumed

    async def _defer_agent_call_in_progress(
        self,
        conn,
        row: dict[str, Any],
        *,
        delay_ms: int | None = None,
    ) -> dict[str, Any] | None:
        """按有界退避释放 lease，等待原 LLM 逻辑调用结算后再领取。"""
        if await self._stop_if_cancelled(conn, row):
            return None
        now = self._clock()
        started_at = row.get("active_execution_started_at")
        remaining = int(
            row.get("active_execution_remaining_ms") or 0
        )
        if started_at is not None:
            remaining = max(
                0,
                remaining
                - int((now - started_at).total_seconds() * 1000),
            )
        if remaining <= 0:
            next_version = int(row["state_version"]) + 1
            async with conn.transaction():
                return await self._expire_claimed_run(
                    conn,
                    row,
                    state_version=next_version,
                    terminal_reason="EXECUTION_TIMEOUT",
                )
        backoff_ms = (
            int(delay_ms)
            if delay_ms is not None
            else agent_call_in_progress_delay_ms(
                int(row["lease_epoch"])
            )
        )
        if backoff_ms <= 0:
            raise ValueError("delay_ms must be positive")
        retry_at = now + timedelta(milliseconds=backoff_ms)
        async with conn.transaction():
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET lease_owner = NULL,
                        lease_expires_at = %s,
                        active_execution_remaining_ms = %s,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                      AND cancel_requested_at IS NULL
                    RETURNING run_id, session_id, principal_id,
                              task_kind, parent_result_version,
                              task_input, state, stage,
                              state_version, release_id,
                              working_profile_version,
                              confirmed_profile_version,
                              data_revision_set_id,
                              runtime_resolution,
                              agent_execution_mode,
                              otel_trace_id, otel_root_span_id,
                              otel_last_attempt_span_id,
                              otel_trace_sampled,
                              lease_owner, lease_epoch,
                              lease_expires_at,
                              active_execution_remaining_ms,
                              active_execution_started_at,
                              created_at
                    """,
                    (
                        retry_at,
                        remaining,
                        row["run_id"],
                        row["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
        if updated is None:
            return None
        mark_current_run_attempt_error("CALL_IN_PROGRESS")
        return dict(updated)

    async def _stop_if_cancelled(self, conn, row: dict[str, Any]) -> bool:
        current = await (
            await conn.execute(
                """
                SELECT state, state_version, lease_owner, lease_epoch,
                       cancel_requested_at
                FROM run
                WHERE run_id = %s
                """,
                (row["run_id"],),
            )
        ).fetchone()
        if current is None or current["cancel_requested_at"] is None:
            return False
        if (
            current["state"] != "RUNNING"
            or current["lease_owner"] != self._worker_owner
            or current["lease_epoch"] != row["lease_epoch"]
        ):
            return False
        next_version = current["state_version"] + 1
        async with conn.transaction():
            stopped = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'CANCELLED',
                        terminal_reason = 'CANCELLED_BY_USER',
                        state_version = %s,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if stopped is None:
                return False
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage=row["stage"],
                state_version=next_version,
                payload={
                    "from_state": "RUNNING",
                    "to_state": "CANCELLED",
                    "terminal_reason": "CANCELLED_BY_USER",
                },
            )
        self._record_run_terminal_observation(
            row,
            state="CANCELLED",
            terminal_reason="CANCELLED_BY_USER",
        )
        return True

    async def _process_policy_qa(
        self,
        conn,
        row: dict[str, Any],
    ) -> None:
        try:
            input_data = dict(row["task_input"])
            policy_input = PolicyQaInput(
                query_text=str(input_data.get("query_text") or ""),
                province=str(input_data.get("province") or ""),
                application_year=input_data.get("application_year"),
                category=str(input_data.get("category") or ""),
                batch=str(input_data.get("batch") or ""),
                school_ids=tuple(input_data.get("school_ids") or ()),
                document_types=tuple(input_data.get("document_types") or ()),
                mode=str(input_data.get("mode") or "hybrid"),
            )
            self._validate_policy_qa_input(policy_input)
            resolution = self._validated_runtime_resolution(
                row.get("runtime_resolution")
            )
        except RunLifecycleError as exc:
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage="RETRIEVING",
                terminal_reason=exc.reason,
                error_message=str(exc),
            )
            return
        try:
            release_runtime = await load_release_runtime_config(
                conn,
                row["release_id"],
            )
        except ReleaseRuntimeConfigError as exc:
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage="RETRIEVING",
                terminal_reason=ReleaseRuntimeConfigError.reason,
                error_message=str(exc),
            )
            return
        school_name = await self._readonly_school_name(
            conn,
            release_id=row["release_id"],
            school_id=resolution.resolved_school_id,
        )
        durable_execution = row.get("agent_execution")
        durable_agent = (
            row.get("agent_execution_mode")
            == AGENT_EXECUTION_MODE_DURABLE
        )
        if durable_agent and not isinstance(
            durable_execution,
            AgentExecutionRecord,
        ):
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage="RETRIEVING",
                terminal_reason=AGENT_CHECKPOINT_MISSING,
                error_message=(
                    "durable policy execution record is missing"
                ),
            )
            return
        durable_lease = (
            RunLeaseFence(
                self._worker_owner,
                int(row["lease_epoch"]),
            )
            if durable_agent
            else None
        )
        result_version = (
            durable_execution.result_version
            if durable_agent
            else uuid4()
        )
        policy_answer_started_ns = time_ns()
        agent = PolicyAnswerAgent(
            self._report_explanation_model,
            policy_retriever=self._policy_retriever,
            major_catalog=self._major_catalog,
        )
        try:
            answer_kwargs = {
                "result_version": result_version,
                "run_id": row["run_id"],
                "principal_id": row["principal_id"],
                "session_id": row["session_id"],
                "release_id": row["release_id"],
                "query_text": policy_input.query_text,
                "resolution": resolution,
                "school_name": school_name,
                "applicable_as_of": None,
                "conversation_context": None,
                "report_explain_contract_version": (
                    release_runtime.report_explain_contract_version
                ),
            }
            if durable_agent:
                assert durable_execution is not None
                assert durable_lease is not None
                outcome = await agent.answer_durable(
                    dsn=self._dsn,
                    execution=durable_execution,
                    lease=durable_lease,
                    **answer_kwargs,
                )
            else:
                outcome = await agent.answer(
                    **answer_kwargs,
                )
        except AgentCallInProgress:
            raise
        except RunLifecycleError as exc:
            if durable_agent:
                raise
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage="RETRIEVING",
                terminal_reason=exc.reason,
                error_message=str(exc),
            )
            return
        except Exception as exc:
            logger.warning(
                "policy answer agent failed: %s",
                type(exc).__name__,
            )
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage="RETRIEVING",
                terminal_reason="READONLY_POLICY_ANSWER_FAILED",
            )
            return
        policy_trace_attributes = (
            policy_answer_observability_attributes(
                outcome.payload
            )
        )
        if policy_trace_attributes:
            emit_policy_answer_span(
                start_time_ns=policy_answer_started_ns,
                attributes=policy_trace_attributes,
            )
        await self._record_readonly_tool_traces(
            conn,
            run_id=row["run_id"],
            state_version=row["state_version"],
            principal_id=row["principal_id"],
            traces=outcome.tool_trace,
            dedupe=durable_agent,
        )
        if durable_agent:
            assert durable_execution is not None
            assert durable_lease is not None
            await self._agent_executions.mark_completed(
                conn,
                agent_execution_id=(
                    durable_execution.agent_execution_id
                ),
                result_sha256=sha256_json_value(
                    outcome.payload,
                    label="policy answer result",
                ),
                lease=durable_lease,
            )
            await self._agent_checkpoint_committed_hook(
                row["run_id"],
                durable_execution,
            )
        await self._publish_policy_answer(
            conn,
            row=row,
            result_version=result_version,
            payload=outcome.payload,
            handoff_kind=(
                resolution.handoff_kind
                if row.get("parent_result_version") is not None
                else ""
            ),
            handoff_intent_text=policy_input.query_text,
        )

    @staticmethod
    def _validated_runtime_resolution(
        raw: Any,
    ) -> ReadonlyInquiryResolution:
        if not isinstance(raw, Mapping) or not raw:
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        resolution = ReadonlyInquiryResolution.from_dict(raw)
        if (
            resolution.schema_version
            != READONLY_INQUIRY_SCHEMA_VERSION
            or resolution.resolver_version
            != READONLY_INQUIRY_RESOLVER_VERSION
        ):
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        if (
            resolution.effective_mode != "POLICY_QA"
            or not resolution.policy_required
            or resolution.clarification is not None
        ):
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        allowed = {
            "search_bound_policy",
            "get_evidence_detail",
        }
        if not set(resolution.authorized_tools).issubset(allowed):
            raise RunLifecycleError("READONLY_TOOL_NOT_AUTHORIZED")
        if "search_bound_policy" not in resolution.authorized_tools:
            raise RunLifecycleError("READONLY_TOOL_NOT_AUTHORIZED")
        if not resolution.resolved_school_id:
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        return resolution

    @staticmethod
    def _validated_explain_runtime_resolution(
        raw: Any,
    ) -> ReadonlyInquiryResolution:
        if not isinstance(raw, Mapping) or not raw:
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        resolution = ReadonlyInquiryResolution.from_dict(raw)
        if (
            resolution.schema_version
            != READONLY_INQUIRY_SCHEMA_VERSION
            or resolution.resolver_version
            != READONLY_INQUIRY_RESOLVER_VERSION
        ):
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        if (
            resolution.effective_mode
            not in {
                EFFECTIVE_MODE_REPORT_EXPLANATION,
                EFFECTIVE_MODE_MIXED_READONLY,
            }
            or resolution.clarification is not None
        ):
            raise RunLifecycleError(
                "READONLY_RUNTIME_RESOLUTION_INVALID"
            )
        if (
            resolution.effective_mode
            == EFFECTIVE_MODE_REPORT_EXPLANATION
        ):
            allowed = {
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "get_evidence_detail",
            }
            if resolution.policy_required:
                raise RunLifecycleError(
                    "READONLY_RUNTIME_RESOLUTION_INVALID"
                )
        else:
            allowed = {
                "get_report_overview",
                "get_candidate_explanation_bundle",
                "search_bound_policy",
                "get_evidence_detail",
            }
            if (
                not resolution.policy_required
                or "search_bound_policy"
                not in resolution.authorized_tools
            ):
                raise RunLifecycleError(
                    "READONLY_RUNTIME_RESOLUTION_INVALID"
                )
        if not set(resolution.authorized_tools).issubset(allowed):
            raise RunLifecycleError("READONLY_TOOL_NOT_AUTHORIZED")
        return resolution

    async def _readonly_school_name(
        self,
        conn,
        *,
        release_id: str,
        school_id: str,
    ) -> str:
        if not school_id:
            return ""
        row = await (
            await conn.execute(
                """
                SELECT COALESCE(
                    (
                        SELECT university.name
                        FROM university
                        WHERE university.school_id = %s
                        ORDER BY university.id DESC
                        LIMIT 1
                    ),
                    (
                        SELECT docs.issuer
                        FROM release_policy_doc mapping
                        JOIN policy_doc docs
                          ON docs.id = mapping.doc_id
                        WHERE mapping.release_id = %s
                          AND docs.school_id = %s
                          AND btrim(COALESCE(docs.issuer, '')) <> ''
                        ORDER BY docs.id
                        LIMIT 1
                    ),
                    ''
                ) AS name
                """,
                (
                    school_id,
                    release_id,
                    school_id,
                ),
            )
        ).fetchone()
        return str(row["name"] or "").strip() if row else ""

    async def _record_readonly_tool_traces(
        self,
        conn,
        *,
        run_id: UUID,
        state_version: int,
        principal_id: str,
        traces: tuple[ReportToolTrace, ...] = (),
        dedupe: bool = False,
    ) -> None:
        if not traces:
            return
        async with conn.transaction():
            for step_no, trace in enumerate(traces, start=1):
                if dedupe:
                    existing = await (
                        await conn.execute(
                            """
                            SELECT 1
                            FROM run_event
                            WHERE run_id = %s
                              AND event_type = 'PROGRESS'
                              AND payload ->> 'kind'
                                  = 'report_explain_tool_trace'
                              AND payload ->> 'step_no' = %s
                            LIMIT 1
                            """,
                            (run_id, str(step_no)),
                        )
                    ).fetchone()
                    if existing is not None:
                        continue
                await append_event(
                    conn,
                    run_id=run_id,
                    event_type="PROGRESS",
                    stage="RETRIEVING",
                    state_version=state_version,
                    payload=trace.event_payload(
                        principal_id=principal_id,
                        run_id=str(run_id),
                        step_no=step_no,
                    ),
                )

    @observe_run_publish()
    async def _publish_eligibility_result(
        self,
        conn,
        *,
        row: dict[str, Any],
        candidate_dispositions: Sequence[Mapping[str, Any]],
        pending_target: Mapping[str, Any],
    ) -> None:
        result_version = uuid4()
        qualification_results = formal_qualification_results(
            candidate_dispositions
        )
        target_row = next(
            (
                item
                for item in candidate_dispositions
                if isinstance(item, Mapping)
                and bool(item.get("pending_target"))
            ),
            None,
        )
        target_label = "你询问的专业组"
        target_reason = ""
        if target_row is not None:
            target_label = (
                f"{str(target_row.get('university_name') or '').strip()} "
                f"{str(target_row.get('major_group') or '').strip()}"
                "专业组"
            ).strip()
            target_status = str(
                target_row.get("qualification_status") or ""
            ).strip().upper()
            target_reason = (
                qualification_status_label(target_status)
                if target_status
                else "无法核验"
            )
            target_details = [
                str(item).strip()
                for item in target_row.get(
                    "qualification_reason_details"
                )
                or ()
                if str(item).strip()
            ]
            if target_details:
                target_reason += "：" + "；".join(target_details)
        summary = (
            "本次未能生成正式报告：当前推荐候选均未通过资格核验。"
            f"{target_label}的资格核验结果：{target_reason}。"
            if target_reason
            else (
                "本次未能生成正式报告：当前推荐候选均未通过资格核验，"
                f"{target_label}也未能完成核验。"
            )
        )
        boundary = (
            "仅核验你点名的该专业组，不代表正式报告的推荐候选结论；"
            "最终以学校和招生考试机构审核为准。"
        )
        payload = {
            "result_version": str(result_version),
            "result_kind": "ELIGIBILITY_RESULT",
            "run_id": str(row["run_id"]),
            "status": "NO_FORMAL_REPORT",
            "answer": f"{summary}\n{boundary}",
            "qualification_results": qualification_results,
            "suggested_actions": [],
            "degraded": False,
            "degradation_reason": "",
            "schema_version": ELIGIBILITY_RESULT_SCHEMA_VERSION,
        }
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT state, state_version, lease_owner, lease_epoch,
                           cancel_requested_at, expires_at,
                           data_revision_set_id
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
                or current["cancel_requested_at"] is not None
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            next_version = current["state_version"] + 1
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, %s, %s, 'ELIGIBILITY_RESULT',
                    %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    row["run_id"],
                    row["release_id"],
                    row["confirmed_profile_version"],
                    Jsonb(payload),
                    Jsonb([]),
                    Jsonb([]),
                    current["data_revision_set_id"],
                ),
            )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'SUCCEEDED',
                        stage = 'ELIGIBILITY_READY',
                        terminal_reason = NULL,
                        state_version = %s,
                        result_version = %s,
                        result_kind = 'ELIGIBILITY_RESULT',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        result_version,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="ELIGIBILITY_READY",
                state_version=next_version,
                payload={
                    "from_state": "RUNNING",
                    "to_state": "SUCCEEDED",
                },
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="RESULT",
                stage="ELIGIBILITY_READY",
                state_version=next_version,
                payload={
                    "result_version": str(result_version),
                    "result_kind": "ELIGIBILITY_RESULT",
                    "eligibility_result": payload,
                },
                payload_version=1,
            )
            await self._store_messages(
                conn,
                session_id=row["session_id"],
                run_id=row["run_id"],
                messages=(
                    ChatMessageInput(
                        client_message_id=(
                            f"server:{row['run_id']}:"
                            "eligibility-result"
                        ),
                        role="ASSISTANT",
                        kind="RESULT",
                        content=str(payload["answer"]),
                        metadata={
                            "eligibility_result_version": (
                                str(result_version)
                            )
                        },
                    ),
                ),
            )
            await conn.execute(
                "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                (row["session_id"],),
            )

    @observe_run_publish()
    async def _publish_policy_answer(
        self,
        conn,
        *,
        row: dict[str, Any],
        result_version: UUID,
        payload: dict[str, Any],
        handoff_kind: str = "",
        handoff_intent_text: str = "",
    ) -> None:
        payload = self._sanitize_suggested_actions(payload)
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT run.state, run.state_version,
                           run.lease_owner, run.lease_epoch,
                           run.release_id,
                           run.data_revision_set_id,
                           run.cancel_requested_at,
                           run.expires_at,
                           release.status AS release_status,
                           release.revoked_at AS release_revoked_at
                    FROM run
                    JOIN release
                      ON release.release_id = run.release_id
                    WHERE run.run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
                or current["release_id"] != row["release_id"]
                or current["cancel_requested_at"] is not None
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            if (
                current["release_status"] not in {
                    "PUBLISHED",
                    "STAGING",
                }
                or current["release_revoked_at"] is not None
            ):
                raise RunLifecycleError("RELEASE_REVOKED")
            next_version = current["state_version"] + 1
            if handoff_kind == "HANDOFF_REVISE_PLAN":
                handoff_id, handoff_expires_at = (
                    await self._ensure_run_handoff(
                        conn,
                        source_run_id=row["run_id"],
                        principal_id=row["principal_id"],
                        session_id=row["session_id"],
                        handoff_kind=handoff_kind,
                        intent_text=handoff_intent_text,
                        expires_at=current["expires_at"],
                    )
                )
                payload = self._with_handoff_action(
                    payload,
                    handoff_id=handoff_id,
                    expires_at=handoff_expires_at,
                )
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, %s, NULL, 'POLICY_ANSWER',
                    %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    row["run_id"],
                    row["release_id"],
                    Jsonb(payload),
                    Jsonb([]),
                    Jsonb([]),
                    current["data_revision_set_id"],
                ),
            )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'SUCCEEDED',
                        stage = 'POLICY_ANSWER_READY',
                        terminal_reason = NULL,
                        state_version = %s,
                        result_version = %s,
                        result_kind = 'POLICY_ANSWER',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        result_version,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="POLICY_ANSWER_READY",
                state_version=next_version,
                payload={
                    "from_state": "RUNNING",
                    "to_state": "SUCCEEDED",
                },
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="RESULT",
                stage="POLICY_ANSWER_READY",
                state_version=next_version,
                payload={
                    "result_version": str(result_version),
                    "result_kind": "POLICY_ANSWER",
                    "policy_answer": payload,
                },
                payload_version=1,
            )
            await self._store_messages(
                conn,
                session_id=row["session_id"],
                run_id=row["run_id"],
                messages=(
                    ChatMessageInput(
                        client_message_id=(
                            f"server:{row['run_id']}:policy-answer"
                        ),
                        role="ASSISTANT",
                        kind="TEXT",
                        content=str(payload.get("answer") or ""),
                        metadata={
                            "result_kind": "POLICY_ANSWER",
                            "result_version": str(result_version),
                        },
                    ),
                ),
            )
            await conn.execute(
                "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                (row["session_id"],),
            )
        _record_policy_answer_result_metrics(payload)

    @observe_run_publish()
    async def _publish_policy_evidence(
        self,
        conn,
        *,
        row: dict[str, Any],
        result: PolicyRetrievalResult,
    ) -> None:
        result_version = uuid4()
        payload = {
            "result_version": str(result_version),
            "result_kind": "POLICY_EVIDENCE",
            "run_id": str(row["run_id"]),
            "release_id": result.release_id,
            "retrieval_status": result.status,
            "degraded_reason": result.diagnostics.degraded_reason,
            "vector_candidates": result.diagnostics.vector_candidates,
            "keyword_candidates": result.diagnostics.keyword_candidates,
            "rerank_enabled": result.diagnostics.rerank_enabled,
            "rerank_model": result.diagnostics.rerank_model,
            "rerank_config_version": (
                result.diagnostics.rerank_config_version
            ),
            "rerank_timeout_ms": result.diagnostics.rerank_timeout_ms,
            "relevance_filtered_candidates": (
                result.diagnostics.relevance_filtered_candidates
            ),
            "relevance_policy_version": (
                result.diagnostics.relevance_policy_version
            ),
            "evidence": [
                {
                    "evidence_id": item.evidence_id,
                    "evidence_type": item.evidence_type,
                    "content_sha256": item.content_sha256,
                    "created_at": item.created_at.isoformat(),
                    "producer_version": item.producer_version,
                    "doc_id": item.document.doc_id,
                    "chunk_id": item.document.chunk_id,
                    "title": item.document.title,
                    "document_type": item.document.document_type,
                    "issuer": item.document.issuer,
                    "source_uri": item.document.source_uri,
                    "fetched_at": item.document.fetched_at.isoformat(),
                    "section_path": item.document.section_path,
                    "excerpt": item.document.excerpt,
                    "excerpt_sha256": item.document.excerpt_sha256,
                    "char_start": item.document.char_start,
                    "char_end": item.document.char_end,
                    "regions": list(item.document.applicability.regions),
                    "categories": list(item.document.applicability.categories),
                    "batches": list(item.document.applicability.batches),
                    "valid_from": (
                        item.document.applicability.valid_from.isoformat()
                    ),
                    "valid_to": (
                        item.document.applicability.valid_to.isoformat()
                        if item.document.applicability.valid_to is not None
                        else None
                    ),
                    "release_id": item.release_id,
                }
                for item in result.evidence
            ],
        }
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT state, state_version, lease_owner, lease_epoch,
                           release_id, data_revision_set_id,
                           cancel_requested_at
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
                or current["release_id"] != result.release_id
                or current["cancel_requested_at"] is not None
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            next_version = current["state_version"] + 1
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, %s, NULL, 'POLICY_EVIDENCE',
                    %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    row["run_id"],
                    result.release_id,
                    Jsonb(payload),
                    Jsonb([]),
                    Jsonb([]),
                    current["data_revision_set_id"],
                ),
            )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'SUCCEEDED',
                        stage = 'EVIDENCE_READY',
                        terminal_reason = NULL,
                        state_version = %s,
                        result_version = %s,
                        result_kind = 'POLICY_EVIDENCE',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        result_version,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="EVIDENCE_READY",
                state_version=next_version,
                payload={"from_state": "RUNNING", "to_state": "SUCCEEDED"},
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="RESULT",
                stage="EVIDENCE_READY",
                state_version=next_version,
                payload={
                    "result_version": str(result_version),
                    "result_kind": "POLICY_EVIDENCE",
                    "retrieval": payload,
                },
                payload_version=1,
            )

    async def _eligibility_backfill_prompt(
        self,
        conn,
        *,
        row: dict[str, Any],
        eligibility,
        profile_version,
        fields: dict[str, dict[str, Any]],
    ) -> dict[str, Any] | None:
        missing, affected_groups = collect_missing_eligibility_fields(
            eligibility
        )
        if not missing:
            return None
        count_row = await (
            await conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM run_interrupt
                WHERE run_id = %s
                  AND kind IN ('INTAKE_ASK', 'BACKFILL_ASK')
                """,
                (row["run_id"],),
            )
        ).fetchone()
        ask_round = int(count_row["count"] if count_row is not None else 0)
        prompt = build_backfill_prompt(
            missing_fields=missing,
            profile_fields=fields,
            ask_round=ask_round,
            affected_group_count=affected_groups,
        )
        if prompt is None:
            return None
        prompt["profile_version"] = str(profile_version)
        return prompt

    async def _park_eligibility_backfill(
        self,
        conn,
        row: dict[str, Any],
        payload: dict[str, Any],
    ) -> None:
        config = {"configurable": {"thread_id": str(row["run_id"])}}
        checkpoint = await self._saver.aget_tuple(config)
        if checkpoint is None or checkpoint.checkpoint.get("id") is None:
            raise RunLifecycleError(
                "INTERNAL_ERROR",
                "资格补问缺少 durable checkpoint",
            )
        interrupt_id = uuid4()
        created_at = self._clock()
        expires_at = created_at + timedelta(minutes=30)
        prompt = {
            "kind": BACKFILL_ASK_KIND,
            "question_key": "profile.backfill.eligibility",
            "profile_version": str(payload["profile_version"]),
            "fields": payload.get("fields") or {},
            "findings": payload.get("findings") or [],
            "affected_group_count": int(
                payload.get("affected_group_count") or 0
            ),
            "backfill_round": int(payload.get("backfill_round") or 1),
        }
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT state, state_version, lease_owner, lease_epoch,
                           active_execution_remaining_ms,
                           active_execution_started_at
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await conn.execute(
                """
                INSERT INTO run_interrupt (
                    interrupt_id, run_id, kind, state, question_key,
                    payload_version, payload, answer_schema_version,
                    checkpoint_id, expires_at
                )
                VALUES (%s, %s, %s, 'OPEN', %s, 1, %s, 1, %s, %s)
                """,
                (
                    interrupt_id,
                    row["run_id"],
                    BACKFILL_ASK_KIND,
                    prompt["question_key"],
                    Jsonb(prompt),
                    checkpoint.checkpoint["id"],
                    expires_at,
                ),
            )
            next_version = current["state_version"] + 1
            now = self._clock()
            remaining = current["active_execution_remaining_ms"]
            if current["active_execution_started_at"] is not None:
                remaining = max(
                    0,
                    remaining
                    - int(
                        (
                            now
                            - current["active_execution_started_at"]
                        ).total_seconds()
                        * 1000
                    ),
                )
            parked = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'WAITING_HITL',
                        stage = 'ELIGIBILITY_BACKFILL',
                        state_version = %s,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_remaining_ms = %s,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        remaining,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if parked is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="ELIGIBILITY_BACKFILL",
                state_version=next_version,
                payload={
                    "from_state": "RUNNING",
                    "to_state": "WAITING_HITL",
                },
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="INTERRUPT",
                stage="ELIGIBILITY_BACKFILL",
                state_version=next_version,
                payload={
                    "interrupt_id": str(interrupt_id),
                    "kind": BACKFILL_ASK_KIND,
                    "state": "OPEN",
                    "question_key": prompt["question_key"],
                    "payload_version": 1,
                    "payload": prompt,
                    "created_at": created_at.isoformat(),
                    "expires_at": expires_at.isoformat(),
                },
            )
            await self._store_messages(
                conn,
                session_id=row["session_id"],
                run_id=row["run_id"],
                messages=(
                    ChatMessageInput(
                        client_message_id=(
                            f"server:{row['run_id']}:"
                            f"{interrupt_id}:backfill"
                        ),
                        role="ASSISTANT",
                        kind="TEXT",
                        content=(
                            "部分候选专业组有明确的选科、体检、单科成绩或"
                            "外语语种要求，需要你补充相关信息后才能继续核验。"
                            "不提供的信息会按“无法确认”处理，不会视为符合要求。"
                        ),
                    ),
                ),
            )
            await conn.execute(
                "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                (row["session_id"],),
            )

    async def _load_report_eligibility_advisories(
        self,
        conn,
        *,
        release_id: str,
        fields: dict[str, Any],
    ) -> tuple[ReportEligibilityAdvisory, ...]:
        table_check = await (
            await conn.execute(
                """
                SELECT to_regclass(
                    'public.eligibility_advisory_binding'
                ) IS NOT NULL AS present
                """
            )
        ).fetchone()
        if not table_check or not table_check["present"]:
            return ()
        rows = await (
            await conn.execute(
                """
                SELECT advisory.advisory_id::text,
                       advisory.advisory_key,
                       advisory.kind,
                       advisory.condition_text,
                       advisory.message,
                       advisory.severity,
                       advisory.source_unit_id,
                       advisory.scope_basis,
                       advisory.audience_field,
                       advisory.audience_values,
                       advisory.content_sha256,
                       charter.university_id,
                       COALESCE(binding.major_group, '') AS major_group,
                       COALESCE(binding.major_code, '') AS major_code,
                       COALESCE(binding.major_name, '') AS major_name,
                       COALESCE(evidence.quote, '') AS evidence_quote,
                       school.enrollment_code AS university_code,
                       COALESCE(policy.references, '[]'::jsonb)
                           AS policy_references
                FROM release_charter_rule_set release_rule_set
                JOIN charter_rule_set ruleset
                  ON ruleset.rule_set_id =
                     release_rule_set.rule_set_id
                JOIN charter_rule_set_advisory member
                  ON member.rule_set_id = ruleset.rule_set_id
                JOIN eligibility_advisory advisory
                  ON advisory.advisory_id = member.advisory_id
                 AND advisory.review_status = 'APPROVED'
                JOIN charter_revision charter
                  ON ruleset.doc_id = 'charter:' || charter.revision_id::text
                JOIN university school
                  ON school.id = charter.university_id
                JOIN admission_data_current_revision current
                  ON current.province = %s
                 AND current.application_year = %s
                 AND current.category = %s
                 AND current.batch = %s
                LEFT JOIN eligibility_advisory_binding binding
                  ON binding.rule_set_id = ruleset.rule_set_id
                 AND binding.advisory_id = advisory.advisory_id
                 AND binding.data_revision_id = current.revision_id
                 AND binding.province = current.province
                 AND binding.application_year =
                     current.application_year
                 AND binding.category = current.category
                 AND binding.batch = current.batch
                LEFT JOIN LATERAL (
                    SELECT quote
                    FROM eligibility_advisory_evidence evidence
                    WHERE evidence.batch_id = advisory.batch_id
                      AND evidence.advisory_id = advisory.advisory_id
                    ORDER BY evidence.ordinal
                    LIMIT 1
                ) evidence ON TRUE
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(
                               jsonb_build_object(
                                   'policy_reference_id',
                                       reference.policy_reference_id::text,
                                   'policy_identity_id',
                                       reference.policy_identity_id,
                                   'policy_title',
                                       document.canonical_title,
                                   'document_number',
                                       document.document_number,
                                   'issuers', document.issuers,
                                   'revision_id',
                                       reference.policy_revision_id,
                                   'revision_label',
                                       revision.revision_label,
                                   'clause_id',
                                       reference.policy_clause_id,
                                   'clause_path', clause.clause_path,
                                   'clause_heading', clause.heading,
                                   'clause_text', clause.text,
                                   'official_url', revision.official_url,
                                   'user_facing_url',
                                       revision.user_facing_url,
                                   'backup_url', revision.backup_url,
                                   'revision_sha256',
                                       reference.revision_sha256::text,
                                   'clause_sha256',
                                       reference.clause_sha256::text
                               )
                               ORDER BY document.canonical_title,
                                        clause.clause_path
                           ) AS references
                    FROM eligibility_advisory_policy_reference reference
                    JOIN shared_policy_document document
                      ON document.policy_identity_id =
                         reference.policy_identity_id
                    JOIN policy_doc revision
                      ON revision.id = reference.policy_revision_id
                     AND revision.policy_identity_id =
                         reference.policy_identity_id
                    JOIN shared_policy_clause clause
                      ON clause.policy_clause_id =
                         reference.policy_clause_id
                     AND clause.policy_revision_id =
                         reference.policy_revision_id
                    WHERE reference.advisory_id = advisory.advisory_id
                      AND reference.review_status = 'APPROVED'
                ) policy ON TRUE
                WHERE release_rule_set.release_id = %s
                  AND ruleset.status = 'PUBLISHED'
                  AND (
                      advisory.scope_basis IN (
                          'ALL_MAJORS_EXPLICIT',
                          'POLICY_SCOPED'
                      )
                      OR binding.advisory_binding_id IS NOT NULL
                  )
                ORDER BY advisory.advisory_id, binding.major_group,
                         binding.major_code
                """,
                (
                    str(fields["province"]["value"]),
                    int(fields["application_year"]["value"]),
                    str(fields["category"]["value"]),
                    str(fields["batch"]["value"]),
                    release_id,
                ),
            )
        ).fetchall()
        result = []
        seen = set()
        for row in rows:
            audience_field = str(row["audience_field"] or "")
            audience_values = tuple(row["audience_values"] or ())
            display_state = eligibility_advisory_display_state(
                fields,
                audience_field,
                audience_values,
            )
            key = (
                str(row["advisory_id"]),
                str(row["major_group"]),
                str(row["major_code"]),
            )
            if key in seen:
                continue
            seen.add(key)
            policy_references = []
            for item in row["policy_references"] or ():
                user_facing_url = str(item.get("user_facing_url") or "")
                backup_url = str(item.get("backup_url") or "")
                if user_facing_url.startswith("https://"):
                    official_view_url = user_facing_url
                    link_state = "PRIMARY"
                elif backup_url.startswith("https://"):
                    official_view_url = backup_url
                    link_state = "BACKUP"
                else:
                    official_view_url = ""
                    link_state = "UNAVAILABLE"
                policy_references.append(
                    ReportPolicyReference(
                        policy_reference_id=str(
                            item["policy_reference_id"]
                        ),
                        policy_identity_id=str(item["policy_identity_id"]),
                        policy_title=str(item["policy_title"]),
                        document_number=str(item["document_number"]),
                        issuers=tuple(
                            str(issuer) for issuer in item.get("issuers") or ()
                        ),
                        revision_id=str(item["revision_id"]),
                        revision_label=str(item.get("revision_label") or ""),
                        clause_id=str(item["clause_id"]),
                        clause_path=str(item["clause_path"]),
                        clause_heading=str(
                            item.get("clause_heading") or ""
                        ),
                        clause_text=str(item["clause_text"]),
                        official_url=str(item.get("official_url") or ""),
                        official_view_url=official_view_url,
                        backup_url=backup_url,
                        link_state=link_state,
                        revision_sha256=str(item["revision_sha256"]),
                        clause_sha256=str(item["clause_sha256"]),
                    )
                )
            result.append(
                ReportEligibilityAdvisory(
                    advisory_id=str(row["advisory_id"]),
                    advisory_key=str(row["advisory_key"]),
                    kind=str(row["kind"]),
                    label="体检提醒",
                    condition_text=str(row["condition_text"]),
                    message=str(row["message"]),
                    severity=str(row["severity"]),
                    source_unit_id=str(row["source_unit_id"]),
                    evidence_quote=str(row["evidence_quote"] or ""),
                    scope_basis=str(row["scope_basis"]),
                    major_group=str(row["major_group"]),
                    major_code=str(row["major_code"]),
                    major_name=str(row["major_name"]),
                    display_state=display_state,
                    content_sha256=str(row["content_sha256"]),
                    policy_references=tuple(policy_references),
                    university_code=str(row["university_code"] or ""),
                    university_id=int(row["university_id"] or 0),
                )
            )
        return tuple(result)

    async def _process_algorithm_preview(self, conn, row: dict[str, Any]) -> None:
        revision = await (
            await conn.execute(
                """
                SELECT fields
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (row["confirmed_profile_version"],),
            )
        ).fetchone()
        if revision is None:
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        await self._ensure_run_admission_revision(
            conn,
            row,
            fields=revision["fields"],
        )
        config = {"configurable": {"thread_id": str(row["run_id"])}}
        snapshot = await self._profile_graph.aget_state(config)
        pending = self._pending_interrupt(snapshot)
        pending_value = getattr(pending, "value", None) if pending is not None else None
        if (
            isinstance(pending_value, dict)
            and pending_value.get("kind") == "INTERNAL_ALGORITHM_PREVIEW"
        ):
            await self._profile_graph.ainvoke(
                Command(
                    resume={
                        "type": "START_ALGORITHM_PREVIEW",
                        "run_id": str(row["run_id"]),
                    }
                ),
                config,
            )
            snapshot = await self._profile_graph.aget_state(config)
        preview = snapshot.values.get("preview")
        if preview is None:
            preview = await self._build_algorithm_preview(conn, row)
        if preview.get("eligibility_result_published"):
            return
        await self._attach_stable_school_identities(conn, preview)
        if preview.get("backfill_required"):
            await self._park_eligibility_backfill(conn, row, preview)
            return
        revision = await (
            await conn.execute(
                """
                SELECT fields
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (row["confirmed_profile_version"],),
            )
        ).fetchone()
        if revision is None:
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        await self._ensure_run_admission_revision(
            conn,
            row,
            fields=revision["fields"],
        )
        await require_sensitive_consent(
            conn,
            principal_id=row["principal_id"],
            fields=revision["fields"],
            policy_version=self._consent_policy_version,
        )
        artifact = await self._load_formal_gate_artifact(
            principal_id=row["principal_id"],
            run_id=row["run_id"],
        )
        profile = await (
            await conn.execute(
                """
                SELECT lifecycle, fields
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (row["confirmed_profile_version"],),
            )
        ).fetchone()
        if profile is None or profile["lifecycle"] != "CONFIRMED":
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        fields = profile["fields"]
        eligibility_advisories = (
            await self._load_report_eligibility_advisories(
                conn,
                release_id=artifact["release_id"],
                fields=fields,
            )
        )
        try:
            package, report_payload = build_formal_report(
                preview=preview,
                artifact=artifact,
                scope=VerificationScope(
                    province=str(fields["province"]["value"]),
                    application_year=int(fields["application_year"]["value"]),
                    category=str(fields["category"]["value"]),
                    batch=str(fields["batch"]["value"]),
                    school_id=None,
                ),
                applicable_as_of=row["created_at"].date(),
                created_at=row["created_at"],
                eligibility_advisories=eligibility_advisories,
            )
            if self._report_narrative_writer is not None:
                narrative_request = ReportNarrativeRequest(
                    principal_id=row["principal_id"],
                    session_id=str(row["session_id"]),
                    run_id=str(row["run_id"]),
                    release_id=artifact["release_id"],
                    profile_version=artifact["profile_version"],
                    result_version=preview["result_version"],
                    candidate_count=len(
                        preview["wishlist"]["candidates"]
                    ),
                    scope_label=(
                        f"{fields['province']['value']}"
                        f"{fields['category']['value']}"
                    ),
                    forbidden_fragments=self._report_forbidden_fragments(
                        preview
                    ),
                )
                for rewrite_attempt in range(2):
                    try:
                        narrative = await self._report_narrative_writer.compose(
                            narrative_request
                        )
                        package, report_payload = apply_report_narrative(
                            package=package,
                            report=report_payload,
                            request=narrative_request,
                            narrative=narrative,
                        )
                        break
                    except ReportNarrativeViolation as exc:
                        logger.warning(
                            "report narrative rejected: %s",
                            exc,
                        )
                        raise RunLifecycleError(
                            "VALIDATION_FAILED",
                            f"报告叙事越过确定性事实边界: {exc}",
                        ) from exc
                    except ReportNarrativeUnavailable as exc:
                        report_payload = apply_report_fallback(
                            report_payload,
                            reason=exc.reason,
                        )
                        break
                    except ReportNarrativeRewriteRequired as exc:
                        if rewrite_attempt == 1:
                            report_payload = apply_report_fallback(
                                report_payload,
                                reason=exc.reason,
                            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "正式报告输入不完整或无法规范化",
            ) from exc
        publication = await self.PublishFormalResult(
            PublishFormalResultCommand(
                principal_id=row["principal_id"],
                run_id=row["run_id"],
                expected_state_version=row["state_version"],
                expected_lease_epoch=row["lease_epoch"],
                package=package,
                report=report_payload,
                candidate_dispositions=(
                    preview.get("candidate_dispositions")
                    if isinstance(
                        preview.get("candidate_dispositions"),
                        list,
                    )
                    else None
                ),
            )
        )
        if not publication.accepted:
            return

    @staticmethod
    def _report_forbidden_fragments(
        preview: dict[str, Any],
    ) -> tuple[str, ...]:
        fragments: set[str] = set()
        for item in preview["wishlist"]["candidates"]:
            candidate = item["cwp"]["candidate"]
            for value in (
                candidate.get("university_name"),
                candidate.get("university_code"),
                candidate.get("major_group"),
            ):
                if value:
                    fragments.add(str(value))
            identity = (
                f"{candidate.get('university_code', '')}|"
                f"{candidate.get('major_group', '')}"
            )
            if identity.strip("|"):
                fragments.add(identity)
            for major in candidate.get("majors", ()):
                for value in (
                    major.get("major_name"),
                    major.get("major_code"),
                ):
                    if value:
                        fragments.add(str(value))
        return tuple(sorted(fragments))

    async def _algorithm_preview_for_graph(
        self,
        run_id: str,
    ) -> AlgorithmPreviewPayload:
        conn = await self._connect(autocommit=True)
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run_id, session_id, principal_id, parent_result_version,
                           task_kind, task_input, state, stage, state_version,
                           release_id, working_profile_version,
                           confirmed_profile_version, lease_owner, lease_epoch,
                           data_revision_set_id,
                           lease_expires_at, active_execution_remaining_ms,
                           active_execution_started_at, created_at
                    FROM run
                    WHERE run_id = %s
                    """,
                    (UUID(run_id),),
                )
            ).fetchone()
            if row is None or row["state"] != "RUNNING":
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            return await self._build_algorithm_preview(conn, row)
        finally:
            await conn.close()

    async def _build_algorithm_preview(
        self,
        conn,
        row: dict[str, Any],
    ) -> AlgorithmPreviewPayload:
        profile_version = row["confirmed_profile_version"]
        revision = await (
            await conn.execute(
                """
                SELECT fields, lifecycle
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (profile_version,),
            )
        ).fetchone()
        if revision is None:
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        await self._ensure_run_admission_revision(
            conn,
            row,
            fields=revision["fields"],
        )
        await require_sensitive_consent(
            conn,
            principal_id=row["principal_id"],
            fields=revision["fields"],
            policy_version=self._consent_policy_version,
        )
        algo_input = self._profile.ToAlgoInput(
            profile_version=profile_version,
            lifecycle=revision["lifecycle"],
            fields=revision["fields"],
        )
        trace = common_pb2.Trace(
            trace_id=str(row["run_id"]),
            session_id=str(row["session_id"]),
            node="algorithm_preview",
        )
        user_profile = algo_pb2.UserProfile(**algo_input["profile"])
        release_id = row["release_id"]
        try:
            release_runtime = await load_release_runtime_config(
                conn,
                release_id,
            )
        except ReleaseRuntimeConfigError as exc:
            raise RunLifecycleError(
                ReleaseRuntimeConfigError.reason,
                str(exc),
            ) from exc

        try:
            rank = await self._algo_client.RankConvert(
                algo_pb2.RankConvertRequest(
                    trace=trace,
                    province=algo_input["province"],
                    year=algo_input["year"],
                    category=algo_input["category"],
                    score=algo_input["score"],
                    release_id=release_id,
                )
            )
            estimate = await self._algo_client.EstimateProb(
                algo_pb2.EstimateProbRequest(
                    trace=trace,
                    province=algo_input["province"],
                    year=algo_input["year"],
                    category=algo_input["category"],
                    batch=algo_input["batch"],
                    score=algo_input["score"],
                    subjects=algo_input["subjects"],
                    profile=user_profile,
                    release_id=release_id,
                    probability_algorithm_version=(
                        release_runtime.probability_algorithm_version
                    ),
                    probability_parameter_version=(
                        release_runtime.probability_parameter_version
                    ),
                )
            )
            source_candidates = [
                *estimate.rush_candidates,
                *estimate.stable_candidates,
                *estimate.safe_candidates,
            ]
            if not estimate.HasField("basis"):
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "EstimateProb 缺少 AuditBasis",
                )
            if rank.rank <= 0 or estimate.basis.user_rank != rank.rank:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "位次与 AuditBasis 不一致",
                )
            _require_estimate_prob_identity(
                estimate,
                source_candidates,
                release_runtime,
                report_year=int(algo_input["year"]),
            )
            pending_target = (
                self._pending_eligibility_target_from_row(row)
            )
            algorithm_dispositions = (
                self._algorithm_disposition_payloads(
                    estimate,
                    source_candidates,
                )
            )
            await self._attach_disposition_school_ids(
                conn,
                algorithm_dispositions,
            )
            target_candidate = (
                self._target_candidate_from_estimate(
                    estimate,
                    source_candidates,
                    algorithm_dispositions,
                    pending_target,
                )
            )
            if (
                not source_candidates
                and target_candidate is None
            ):
                raise RunLifecycleError(
                    "NO_RELIABLE_DATA",
                    "算法未返回可用候选",
                )
            source_by_identity: dict[tuple[str, str], float] = {}
            for item in source_candidates:
                identity = self._candidate_identity(item)
                if identity in source_by_identity:
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "EstimateProb 返回重复候选",
                    )
                source_by_identity[identity] = item.prob.probability
            evaluation_candidates = list(source_candidates)
            if target_candidate is not None:
                # 待核验目标来自候选处置快照，可能没有概率；
                # 资格评估只依赖稳定身份与计划内专业。
                target_identity = self._eligibility_group_key(
                    algo_pb2.CandidateWithProb(
                        candidate=target_candidate
                    )
                )
                if target_identity not in {
                    f"{code}|{group}"
                    for code, group in source_by_identity
                }:
                    evaluation_candidates.append(
                        algo_pb2.CandidateWithProb(
                            candidate=target_candidate
                        )
                    )
            eligibility_fact_dicts = self._profile.ToEligibilityFacts(
                lifecycle=revision["lifecycle"],
                fields=revision["fields"],
            )
            eligibility = await self._algo_client.EvaluateEligibility(
                algo_pb2.EvaluateEligibilityRequest(
                    trace=trace,
                    release_id=release_id,
                    confirmed_profile_version=str(profile_version),
                    profile_lifecycle=(
                        algo_pb2.EligibilityProfileLifecycle
                        .ELIGIBILITY_PROFILE_LIFECYCLE_CONFIRMED
                    ),
                    scope=algo_pb2.EligibilityScope(
                        province=algo_input["province"],
                        application_year=int(algo_input["year"]),
                        category=algo_input["category"],
                        batch=algo_input["batch"],
                    ),
                    profile_facts=[
                        self._eligibility_profile_fact(fact)
                        for fact in eligibility_fact_dicts
                    ],
                    profile_snapshot_sha256=self._eligibility_profile_snapshot_sha256(
                        str(profile_version),
                        eligibility_fact_dicts,
                    ),
                    candidate_groups=self._eligibility_candidate_groups(
                        evaluation_candidates
                    ),
                )
            )
            eligibility_status = _eligibility_result_status_name(
                eligibility.status
            )
            eligibility_task_kind = str(
                row.get("task_kind") or "other"
            ).strip() or "other"
            await conn.execute(
                """
                INSERT INTO run_eligibility_gate_result (
                    run_id,
                    task_kind,
                    status
                )
                VALUES (%s, %s, %s)
                """,
                (
                    row["run_id"],
                    eligibility_task_kind,
                    eligibility_status,
                ),
            )
            runtime_metrics.record_eligibility_gate_result(
                eligibility_task_kind,
                eligibility_status,
            )
            backfill = await self._eligibility_backfill_prompt(
                conn,
                row=row,
                eligibility=eligibility,
                profile_version=profile_version,
                fields=revision["fields"],
            )
            if backfill is not None:
                return {
                    "backfill_required": True,
                    **backfill,
                    "profile_version": str(profile_version),
                }
            eligibility_gate = self._validate_eligibility_result(
                eligibility,
                source_candidates=evaluation_candidates,
                allow_no_eligible=(
                    pending_target is not None
                ),
            )
            eligibility_group_payloads = (
                await self._eligibility_disposition_groups(
                    conn,
                    release_id=release_id,
                    eligibility=eligibility,
                    profile_fields=revision["fields"],
                )
            )
            eligible_identities = set(
                eligibility_gate["eligible_group_keys"]
            )
            eligible_candidates = [
                item
                for item in source_candidates
                if self._eligibility_group_key(item) in eligible_identities
            ]
            if eligible_candidates:
                await self._record_formal_gate_artifact(
                    conn,
                    row=row,
                    qualification=(
                        self._formal_qualification_summary(
                            eligibility
                        )
                    ),
                )
            if not eligible_candidates:
                if pending_target is not None:
                    candidate_dispositions = (
                        build_candidate_dispositions(
                            algorithm_dispositions=(
                                algorithm_dispositions
                            ),
                            eligibility_groups=(
                                eligibility_group_payloads
                            ),
                            recommended_ranks={},
                            pending_target=pending_target,
                            scope={
                                "province": algo_input[
                                    "province"
                                ],
                                "application_year": (
                                    algo_input["year"]
                                ),
                                "category": algo_input[
                                    "category"
                                ],
                                "batch": algo_input["batch"],
                            },
                        )
                    )
                    await self._attach_disposition_school_ids(
                        conn,
                        candidate_dispositions,
                        pending_target=pending_target,
                    )
                    await self._publish_eligibility_result(
                        conn,
                        row=row,
                        candidate_dispositions=(
                            candidate_dispositions
                        ),
                        pending_target=pending_target,
                    )
                    return {
                        "eligibility_result_published": True
                    }
                raise RunLifecycleError(
                    "NO_RELIABLE_DATA",
                    "全部候选均未通过结构化资格规则",
                )
            optimized = await self._algo_client.OptimizeWishlist(
                algo_pb2.OptimizeWishlistRequest(
                    trace=trace,
                    candidates=eligible_candidates,
                    profile=user_profile,
                    release_id=release_id,
                )
            )
        except grpc.RpcError as exc:
            reason = grpc_error_reason(exc)
            if reason in ALGO_BUSINESS_ERROR_REASONS:
                message = exc.details().strip() if hasattr(exc, "details") else ""
                raise RunLifecycleError(reason, message or reason) from exc
            raise RunLifecycleError(
                "DEPENDENCY_UNAVAILABLE",
                f"svc-algo 不可用: {exc.code().name}",
            ) from exc

        if not optimized.HasField("wishlist") or not optimized.wishlist.candidates:
            raise RunLifecycleError("NO_RELIABLE_DATA", "算法未返回可用志愿表")

        optimized_identities: set[tuple[str, str]] = set()
        for item in optimized.wishlist.candidates:
            identity = self._candidate_identity(item.cwp)
            if (
                identity in optimized_identities
                or identity not in source_by_identity
                or self._eligibility_group_key(item.cwp)
                not in eligible_identities
                or source_by_identity[identity] != item.cwp.prob.probability
            ):
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "优化引入新候选、重复候选或改写概率",
                )
            optimized_identities.add(identity)

        self._apply_major_eligibility_to_wishlist(
            optimized.wishlist,
            eligibility,
        )
        candidate_dispositions = build_candidate_dispositions(
            algorithm_dispositions=algorithm_dispositions,
            eligibility_groups=eligibility_group_payloads,
            recommended_ranks=self._recommended_rank_map(
                optimized
            ),
            pending_target=pending_target,
            scope={
                "province": algo_input["province"],
                "application_year": algo_input["year"],
                "category": algo_input["category"],
                "batch": algo_input["batch"],
            },
        )
        await self._attach_disposition_school_ids(
            conn,
            candidate_dispositions,
            pending_target=pending_target,
        )

        input_data = dict(row["task_input"])
        if (
            row["task_kind"] == "REVISE_PLAN"
            and input_data.get("allocation_request") == "MORE_RUSH"
        ):
            parent_counts = await self._formal_tier_counts(
                conn,
                row["parent_result_version"],
            )
            if parent_counts is None:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "冲档修订缺少父报告分档摘要",
                )
            parent_rush_count = parent_counts[0]
            revised_rush_count = optimized.wishlist.report.rush_count
            if revised_rush_count <= parent_rush_count:
                raise RunLifecycleError(
                    "TARGET_ALLOCATION_UNSATISFIED",
                    (
                        f"当前仅 {estimate.rush_total} 个冲档候选，"
                        f"新版仍为 {revised_rush_count} 个；"
                        "无法在现有硬约束下继续增加冲档"
                    ),
                )

        allocation_warning = ""
        if (
            algo_input["profile"].get("risk_appetite") == "aggressive"
            and optimized.wishlist.report.rush_count >= estimate.rush_total
        ):
            allocation_warning = (
                f"当前冲档候选仅 {estimate.rush_total} 个，"
                "且已全部纳入最终志愿表；无法继续增加冲档。"
            )

        result_version = uuid4()
        preview = self._algorithm_preview_payload(
            result_version=result_version,
            row=row,
            rank=rank,
            estimate=estimate,
            eligibility=eligibility,
            eligibility_gate=eligibility_gate,
            eligible_candidates=eligible_candidates,
            optimized=optimized,
            allocation_warning=allocation_warning,
        )
        preview["candidate_dispositions"] = candidate_dispositions
        await self._attach_stable_school_identities(conn, preview)
        return preview

    @staticmethod
    async def _attach_stable_school_identities(
        conn,
        preview: dict[str, Any],
    ) -> None:
        """在正式预览生成时固化 university_id -> school_id，不回查招生代码。"""
        wishlist = preview.get("wishlist")
        if not isinstance(wishlist, dict):
            return
        candidates = wishlist.get("candidates")
        if not isinstance(candidates, list):
            return
        items = []
        university_ids: set[int] = set()
        for item in candidates:
            if not isinstance(item, dict):
                continue
            cwp = item.get("cwp")
            candidate = (
                cwp.get("candidate")
                if isinstance(cwp, dict)
                else None
            )
            if not isinstance(candidate, dict):
                continue
            university_id = candidate.get("university_id")
            if (
                isinstance(university_id, int)
                and not isinstance(university_id, bool)
                and university_id > 0
            ):
                items.append((candidate, university_id))
                university_ids.add(university_id)
        if not university_ids:
            return
        rows = await (
            await conn.execute(
                """
                SELECT id, school_id
                FROM university
                WHERE id = ANY(%s)
                ORDER BY id
                """,
                (sorted(university_ids),),
            )
        ).fetchall()
        school_by_university = {
            int(row["id"]): str(row["school_id"] or "").strip()
            for row in rows
        }
        for candidate, university_id in items:
            candidate["school_id"] = school_by_university.get(
                university_id,
                "",
            )

    @staticmethod
    def _apply_major_eligibility_to_wishlist(wishlist, eligibility) -> None:
        group_status = {
            group.group_key: {
                major.major_code: major
                for major in group.majors
            }
            for group in eligibility.groups
        }
        status_names = {
            algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS:
                "PASS",
            algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_FAIL:
                "FAIL",
            algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN:
                "UNKNOWN",
            algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_NOT_APPLICABLE:
                "NOT_APPLICABLE",
            algo_pb2.MajorEligibilityStatus
            .MAJOR_ELIGIBILITY_STATUS_MISSING_REQUIRED_FACT:
                "MISSING_REQUIRED_FACT",
        }
        for item in wishlist.candidates:
            candidate = item.cwp.candidate
            key = f"{candidate.university_code}|{candidate.major_group}"
            majors_by_code = group_status.get(key)
            if majors_by_code is None:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "优化志愿组缺少专业资格结果",
                )
            initial_recommendation = {}
            for major in candidate.majors:
                result = majors_by_code.get(major.major_code)
                if result is None:
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "优化专业缺少资格结果",
                    )
                status = status_names.get(result.status, "UNKNOWN")
                initial_recommendation[major.major_code] = (
                    major.recommended,
                    major.recommendation_rank,
                )
                major.recommended = False
                major.recommendation_rank = 0
                major.selectable = status == "PASS"
                if status == "PASS":
                    major.unavailable_reason = ""
                else:
                    reasons = tuple(result.failure_rule_keys) + tuple(
                        result.unknown_reasons
                    ) + tuple(result.missing_fields)
                    detail = "、".join(reason for reason in reasons if reason)
                    major.unavailable_reason = (
                        f"{status}：{detail}" if detail else status
                    )

            eligible = []
            for major in candidate.majors:
                result = majors_by_code[major.major_code]
                status = status_names.get(result.status, "UNKNOWN")
                if status != "PASS":
                    continue
                was_recommended, original_rank = initial_recommendation[
                    major.major_code
                ]
                eligible.append((
                    0 if was_recommended else 1,
                    original_rank or 2**31 - 1,
                    major.major_code,
                    major,
                ))
            eligible.sort(key=lambda item: item[:3])
            for rank, (_, _, _, major) in enumerate(eligible[:6], start=1):
                major.recommended = True
                major.recommendation_rank = rank

    async def _record_formal_gate_artifact(
        self,
        conn,
        *,
        row: dict[str, Any],
        qualification: QualificationSummary,
    ) -> None:
        release = await (
            await conn.execute(
                """
                SELECT manifest_sha256
                FROM release
                WHERE release_id = %s
                """,
                (row["release_id"],),
            )
        ).fetchone()
        if release is None:
            raise RunLifecycleError("RELEASE_UNAVAILABLE")
        algorithm_config_sha256 = sha256_payload(
            {
                "release_id": row["release_id"],
                "manifest_sha256": release["manifest_sha256"],
            }
        )
        artifact = formal_gate_artifact(
            release_id=row["release_id"],
            profile_version=str(row["confirmed_profile_version"]),
            verifier_version=self._formal_verifier_version,
            applicable_as_of=row["created_at"].date(),
            algorithm_config_version=row["release_id"],
            algorithm_config_sha256=algorithm_config_sha256,
            qualification=qualification,
        )
        artifact_sha256 = formal_gate_artifact_sha256(artifact)
        inserted = await (
            await conn.execute(
                """
                INSERT INTO run_formal_gate_artifact (
                    run_id, release_id, confirmed_profile_version,
                    verifier_version, applicable_as_of,
                    algorithm_config_version, algorithm_config_sha256,
                    artifact_sha256, artifact_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO NOTHING
                RETURNING run_id
                """,
                (
                    row["run_id"],
                    row["release_id"],
                    row["confirmed_profile_version"],
                    artifact["verifier_version"],
                    artifact["applicable_as_of"],
                    artifact["algorithm_config_version"],
                    artifact["algorithm_config_sha256"],
                    artifact_sha256,
                    Jsonb(artifact),
                ),
            )
        ).fetchone()
        if inserted is not None:
            return
        existing = await (
            await conn.execute(
                """
                SELECT artifact_sha256
                FROM run_formal_gate_artifact
                WHERE run_id = %s
                """,
                (row["run_id"],),
            )
        ).fetchone()
        if (
            existing is None
            or existing["artifact_sha256"] != artifact_sha256
        ):
            raise RunLifecycleError("FORMAL_GATE_ARTIFACT_CONFLICT")

    @classmethod
    def _formal_qualification_summary(cls, eligibility):
        def status_name(enum_type, prefix, value):
            return enum_type.Name(value).removeprefix(prefix)

        coverage = tuple(
            sorted(
                (
                    (
                        declaration.rule_type,
                        status_name(
                            algo_pb2.RuleCoverageStatus,
                            "RULE_COVERAGE_STATUS_",
                            declaration.status,
                        ),
                    )
                    for declaration in eligibility.coverage
                ),
                key=lambda item: item[0],
            )
        )
        eligible_statuses = {
            algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS,
            algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS_PARTIAL,
        }
        groups = []
        for group in eligibility.groups:
            if group.status not in eligible_statuses:
                continue
            majors = tuple(
                sorted(
                    (
                        (
                            major.major_code,
                            status_name(
                                algo_pb2.MajorEligibilityStatus,
                                "MAJOR_ELIGIBILITY_STATUS_",
                                major.status,
                            ),
                        )
                        for major in group.majors
                    ),
                    key=lambda item: item[0],
                )
            )
            restricted_codes = tuple(
                code
                for code, status in majors
                if status in {"FAIL", "NOT_APPLICABLE"}
            )
            groups.append(
                (
                    group.group_key,
                    status_name(
                        algo_pb2.GroupEligibilityStatus,
                        "GROUP_ELIGIBILITY_STATUS_",
                        group.status,
                    ),
                    majors,
                    tuple(
                        f"受限专业：{code}"
                        for code in restricted_codes
                    ),
                )
            )
        original_status = status_name(
            algo_pb2.EligibilityResultStatus,
            "ELIGIBILITY_RESULT_STATUS_",
            eligibility.status,
        )
        # UNKNOWN / MISSING_REQUIRED_FACT groups have already been removed
        # from the optimized candidate set. The formal artifact covers only
        # retained PASS / PASS_PARTIAL groups, so their qualification is
        # complete even when the estimate-wide evaluation was PARTIAL.
        formal_status = (
            "COMPLETE"
            if groups and eligibility.diagnostics.conflict_count == 0
            else original_status
        )
        return QualificationSummary(
            status=formal_status,
            coverage=tuple(
                QualificationCoverage(
                    rule_type=rule_type,
                    status=status,
                )
                for rule_type, status in coverage
            ),
            groups=tuple(
                QualificationGroup(
                    group_key=group_key,
                    status=status,
                    majors=tuple(
                        QualificationMajor(
                            major_code=code,
                            status=major_status,
                        )
                        for code, major_status in majors
                    ),
                    restrictions=restrictions,
                )
                for group_key, status, majors, restrictions in sorted(
                    groups,
                    key=lambda item: item[0],
                )
            ),
            conflict_count=eligibility.diagnostics.conflict_count,
            unknown_count=0,
        )

    @staticmethod
    def _candidate_identity(candidate) -> tuple[str, str]:
        if not candidate.HasField("candidate") or not candidate.HasField("prob"):
            raise RunLifecycleError("VALIDATION_FAILED", "候选缺少身份或概率")
        identity = (
            candidate.candidate.university_code,
            candidate.candidate.major_group,
        )
        probability = candidate.prob.probability
        if (
            not all(identity)
            or not math.isfinite(probability)
            or not 0.01 <= probability <= 0.99
        ):
            raise RunLifecycleError("VALIDATION_FAILED", "候选身份或概率非法")
        return identity

    @staticmethod
    def _eligibility_group_key(candidate) -> str:
        if not candidate.HasField("candidate"):
            raise RunLifecycleError("VALIDATION_FAILED", "候选缺少身份")
        identity = (
            candidate.candidate.university_code,
            candidate.candidate.major_group,
        )
        if not all(identity):
            raise RunLifecycleError("VALIDATION_FAILED", "候选身份不完整")
        return "|".join(identity)

    @staticmethod
    def _eligibility_profile_fact(fact: dict[str, Any]):
        state_name = "ELIGIBILITY_PROFILE_FIELD_STATE_" + str(fact["state"])
        try:
            state = algo_pb2.EligibilityProfileFieldState.Value(state_name)
        except ValueError as exc:
            raise RunLifecycleError(
                "PROFILE_INVALID_VALUE",
                f"资格字段状态非法: {fact['state']}",
            ) from exc
        converted = algo_pb2.EligibilityProfileFact(
            field_key=str(fact["field_key"]),
            state=state,
        )
        value = fact.get("value")
        if isinstance(value, list):
            converted.string_values.extend(value)
        elif isinstance(value, int) and not isinstance(value, bool):
            converted.int_value = value
        elif isinstance(value, str):
            converted.string_value = value
        elif value is not None:
            raise RunLifecycleError(
                "PROFILE_INVALID_VALUE",
                f"资格字段值类型非法: {fact['field_key']}",
            )
        return converted

    @staticmethod
    def _eligibility_profile_snapshot_sha256(
        profile_version: str,
        facts: list[dict[str, Any]],
    ) -> str:
        def encode(value: str) -> str:
            return base64.urlsafe_b64encode(value.encode("utf-8")).decode(
                "ascii"
            ).rstrip("=")

        lines = []
        for fact in facts:
            value = fact.get("value")
            string_values: list[str] = []
            string_value = ""
            int_value = 0
            if isinstance(value, list):
                string_values = [str(item) for item in value]
            elif isinstance(value, int) and not isinstance(value, bool):
                int_value = value
            elif isinstance(value, str):
                string_value = value
            lines.append(
                "|".join(
                    [
                        encode(str(fact["field_key"])),
                        str(fact["state"]),
                        encode(string_value),
                        str(int_value),
                        ",".join(encode(item) for item in string_values),
                    ]
                )
            )
        lines.sort()
        payload = encode(profile_version) + "\n" + "\n".join(lines) + "\n"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _eligibility_candidate_groups(candidates):
        groups = []
        for item in candidates:
            candidate = item.candidate
            if not candidate.majors:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格评估候选缺少专业明细",
                )
            seen_major_codes: set[str] = set()
            majors = []
            for major in candidate.majors:
                if not major.major_code or major.major_code in seen_major_codes:
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "资格评估专业身份为空或重复",
                    )
                seen_major_codes.add(major.major_code)
                majors.append(
                    algo_pb2.EligibilityCandidateMajor(
                        major_code=major.major_code,
                        major_name=major.major_name,
                        subject_requirement=major.subject_req,
                        in_current_plan=major.in_current_plan,
                    )
                )
            groups.append(
                algo_pb2.EligibilityCandidateGroup(
                    university_id=candidate.university_id,
                    university_code=candidate.university_code,
                    university_name=candidate.university_name,
                    major_group=candidate.major_group,
                    majors=sorted(majors, key=lambda major: major.major_code),
                )
            )
        return groups

    @staticmethod
    def _pending_eligibility_target_from_row(
        row: Mapping[str, Any],
    ) -> dict[str, str] | None:
        task_input = row.get("task_input")
        if not isinstance(task_input, Mapping):
            return None
        raw = task_input.get("pending_eligibility_target")
        if not isinstance(raw, Mapping):
            return None
        university_code = str(
            raw.get("university_code") or ""
        ).strip()
        university_name = str(
            raw.get("university_name") or ""
        ).strip()
        major_group = str(raw.get("major_group") or "").strip()
        school_id = str(raw.get("school_id") or "").strip()
        if not major_group or not (
            university_code
            or university_name
            or school_id
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "待核验专业组身份不完整",
            )
        return {
            "university_code": university_code,
            "university_name": university_name,
            "major_group": major_group,
            "school_id": school_id,
        }

    @staticmethod
    def _candidate_snapshot(candidate) -> dict[str, Any]:
        return {
            "university_id": int(candidate.university_id or 0),
            "university_code": str(
                candidate.university_code or ""
            ).strip(),
            "university_name": str(
                candidate.university_name or ""
            ).strip(),
            "major_group": str(
                candidate.major_group or ""
            ).strip(),
            "majors": [
                {
                    "major_code": str(
                        major.major_code or ""
                    ).strip(),
                    "major_name": str(
                        major.major_name or ""
                    ).strip(),
                    "subject_req": str(
                        major.subject_req or ""
                    ).strip(),
                    "in_current_plan": bool(
                        major.in_current_plan
                    ),
                }
                for major in candidate.majors
            ],
        }

    @classmethod
    def _algorithm_disposition_payloads(
        cls,
        estimate,
        source_candidates,
    ) -> list[dict[str, Any]]:
        payloads = [
            {
                "candidate": cls._candidate_snapshot(
                    item.candidate
                ),
                "stage": str(item.stage or "").strip(),
                "reason_codes": list(item.reason_codes),
                "reason_details": list(item.reason_details),
            }
            for item in estimate.candidate_dispositions
        ]
        if payloads:
            return payloads
        # 兼容旧版 svc-algo：至少保留实际进入概率候选池的组。
        return [
            {
                "candidate": cls._candidate_snapshot(
                    item.candidate
                ),
                "stage": "CANDIDATE_POOL",
                "reason_codes": [],
                "reason_details": [],
            }
            for item in source_candidates
        ]

    @classmethod
    def _target_candidate_from_estimate(
        cls,
        estimate,
        source_candidates,
        algorithm_dispositions,
        target: Mapping[str, Any] | None,
    ):
        if not target:
            return None
        snapshots = [
            item.get("candidate")
            for item in algorithm_dispositions
            if isinstance(item, Mapping)
            and isinstance(item.get("candidate"), Mapping)
        ]
        selected = select_pending_target_row(
            snapshots,
            target,
        )
        if selected is None:
            return None
        selected_code = str(
            selected.get("university_code") or ""
        ).strip()
        selected_group = normalize_major_group(
            selected.get("major_group")
        )
        for item in estimate.candidate_dispositions:
            candidate = cls._candidate_snapshot(
                item.candidate
            )
            if (
                str(
                    candidate.get("university_code") or ""
                ).strip()
                == selected_code
                and normalize_major_group(
                    candidate.get("major_group")
                )
                == selected_group
            ):
                return item.candidate
        for item in source_candidates:
            candidate = cls._candidate_snapshot(
                item.candidate
            )
            if (
                str(
                    candidate.get("university_code") or ""
                ).strip()
                == selected_code
                and normalize_major_group(
                    candidate.get("major_group")
                )
                == selected_group
            ):
                return item.candidate
        return None

    @staticmethod
    async def _eligibility_disposition_groups(
        conn,
        *,
        release_id: str,
        eligibility,
        profile_fields: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        def status_name(enum_type, prefix, value):
            return enum_type.Name(value).removeprefix(prefix)

        failure_rule_keys = sorted({
            str(rule_key).strip()
            for group in eligibility.groups
            for major in group.majors
            for rule_key in major.failure_rule_keys
            if str(rule_key).strip()
            and not str(rule_key).startswith(
                "manual-exclusion:"
            )
        })
        rules_by_key: dict[str, dict[str, Any]] = {}
        ambiguous_keys: set[str] = set()
        if failure_rule_keys:
            rows = await (
                await conn.execute(
                    """
                    SELECT rule_key, version, rule_type,
                           expression, reason_code
                    FROM rule_version
                    WHERE release_id = %s
                      AND rule_key = ANY(%s)
                      AND review_status = 'PUBLISHED'
                      AND revoked_at IS NULL
                    ORDER BY rule_key, version DESC
                    """,
                    (release_id, failure_rule_keys),
                )
            ).fetchall()
            signatures: dict[str, tuple[str, str]] = {}
            for row in rows:
                key = str(row["rule_key"] or "").strip()
                if not key:
                    continue
                expression = row["expression"]
                if isinstance(expression, str):
                    try:
                        expression = json.loads(expression)
                    except json.JSONDecodeError:
                        continue
                if not isinstance(expression, Mapping):
                    continue
                signature = (
                    json.dumps(
                        expression,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    str(row["reason_code"] or ""),
                )
                if key in rules_by_key:
                    if signatures[key] != signature:
                        ambiguous_keys.add(key)
                    continue
                rules_by_key[key] = {
                    "rule_type": str(row["rule_type"] or ""),
                    "expression": expression,
                    "reason_code": str(
                        row["reason_code"] or ""
                    ),
                }
                signatures[key] = signature
            for key in ambiguous_keys:
                rules_by_key.pop(key, None)

        groups = []
        for group in eligibility.groups:
            failure_details = qualification_failure_details(
                profile_fields,
                rules_by_key,
                [
                    str(rule_key)
                    for major in group.majors
                    for rule_key in major.failure_rule_keys
                ],
            )
            groups.append({
                "group_key": group.group_key,
                "status": status_name(
                    algo_pb2.GroupEligibilityStatus,
                    "GROUP_ELIGIBILITY_STATUS_",
                    group.status,
                ),
                "majors": [
                    {
                        "major_code": major.major_code,
                        "status": status_name(
                            algo_pb2.MajorEligibilityStatus,
                            "MAJOR_ELIGIBILITY_STATUS_",
                            major.status,
                        ),
                        "failure_rule_keys": list(
                            major.failure_rule_keys
                        ),
                        "unknown_reasons": list(
                            major.unknown_reasons
                        ),
                        "missing_fields": list(
                            major.missing_fields
                        ),
                    }
                    for major in group.majors
                ],
                "failure_details": failure_details,
            })
        return groups

    @staticmethod
    def _recommended_rank_map(optimized) -> dict[tuple[str, str], int]:
        return {
            (
                str(item.cwp.candidate.university_code or "").strip(),
                normalize_major_group(
                    item.cwp.candidate.major_group
                ),
            ): int(item.final_rank or 0)
            for item in optimized.wishlist.candidates
        }

    @staticmethod
    async def _attach_disposition_school_ids(
        conn,
        dispositions: list[dict[str, Any]],
        *,
        pending_target: Mapping[str, Any] | None = None,
    ) -> None:
        def candidate_payload(
            item: Mapping[str, Any],
        ) -> dict[str, Any] | None:
            nested = item.get("candidate")
            if isinstance(nested, dict):
                return nested
            return item if isinstance(item, dict) else None

        candidates = [
            candidate
            for item in dispositions
            if isinstance(item, Mapping)
            for candidate in (candidate_payload(item),)
            if candidate is not None
        ]
        university_ids = sorted({
            int(candidate.get("university_id") or 0)
            for candidate in candidates
            if int(candidate.get("university_id") or 0) > 0
        })
        if university_ids:
            rows = await (
                await conn.execute(
                    """
                    SELECT id, school_id
                    FROM university
                    WHERE id = ANY(%s)
                    ORDER BY id
                    """,
                    (university_ids,),
                )
            ).fetchall()
            school_by_id = {
                int(row["id"]): str(
                    row["school_id"] or ""
                ).strip()
                for row in rows
            }
            for candidate in candidates:
                candidate["school_id"] = school_by_id.get(
                    int(candidate.get("university_id") or 0),
                    str(candidate.get("school_id") or ""),
                )
        if pending_target:
            target_school_id = str(
                pending_target.get("school_id") or ""
            ).strip()
            if target_school_id:
                for item in dispositions:
                    if not isinstance(item, Mapping):
                        continue
                    candidate = candidate_payload(item)
                    if (
                        bool(item.get("pending_target"))
                        and candidate is not None
                        and not candidate.get("school_id")
                    ):
                        candidate["school_id"] = target_school_id

    @classmethod
    def _validate_eligibility_result(
        cls,
        eligibility,
        *,
        source_candidates,
        allow_no_eligible: bool = False,
    ) -> dict[str, Any]:
        status = eligibility.status
        blocked = (
            algo_pb2.EligibilityResultStatus
            .ELIGIBILITY_RESULT_STATUS_BLOCKED
        )
        complete = (
            algo_pb2.EligibilityResultStatus
            .ELIGIBILITY_RESULT_STATUS_COMPLETE
        )
        partial = (
            algo_pb2.EligibilityResultStatus
            .ELIGIBILITY_RESULT_STATUS_PARTIAL
        )
        if status == blocked:
            reasons = {
                reason
                for group in eligibility.groups
                for major in group.majors
                for reason in major.unknown_reasons
            }
            if "RELEASE_REVOKED" in reasons:
                raise RunLifecycleError("RELEASE_REVOKED")
            detail = ",".join(sorted(reasons)) or "资格规则返回阻断"
            raise RunLifecycleError("VALIDATION_FAILED", detail)
        if status not in {complete, partial}:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "资格评估返回未定义状态",
            )
        if not eligibility.groups:
            raise RunLifecycleError(
                "NO_RELIABLE_DATA",
                "资格评估未返回候选组",
            )

        source_major_codes: dict[str, set[str]] = {}
        for item in source_candidates:
            key = cls._eligibility_group_key(item)
            source_major_codes[key] = {
                major.major_code for major in item.candidate.majors
            }
        source_keys = set(source_major_codes)

        result_by_key = {}
        for group in eligibility.groups:
            if not group.group_key or group.group_key in result_by_key:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格结果包含空或重复候选组",
                )
            if group.group_key not in source_keys:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格结果引入未估计候选组",
                )
            major_codes = [major.major_code for major in group.majors]
            if (
                not major_codes
                or any(not code for code in major_codes)
                or len(major_codes) != len(set(major_codes))
                or set(major_codes) != source_major_codes[group.group_key]
            ):
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格结果专业身份与估计候选不一致",
                )
            if any(
                major.status
                not in {
                    algo_pb2.MajorEligibilityStatus
                    .MAJOR_ELIGIBILITY_STATUS_PASS,
                    algo_pb2.MajorEligibilityStatus
                    .MAJOR_ELIGIBILITY_STATUS_FAIL,
                    algo_pb2.MajorEligibilityStatus
                    .MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
                    algo_pb2.MajorEligibilityStatus
                    .MAJOR_ELIGIBILITY_STATUS_NOT_APPLICABLE,
                    algo_pb2.MajorEligibilityStatus
                    .MAJOR_ELIGIBILITY_STATUS_MISSING_REQUIRED_FACT,
                }
                for major in group.majors
            ):
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格结果包含未定义专业状态",
                )
            result_by_key[group.group_key] = group
        if set(result_by_key) != source_keys:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "资格结果遗漏估计候选组",
            )

        pass_status = algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_PASS
        unknown_major_statuses = {
            algo_pb2.MajorEligibilityStatus.MAJOR_ELIGIBILITY_STATUS_UNKNOWN,
            algo_pb2.MajorEligibilityStatus
            .MAJOR_ELIGIBILITY_STATUS_MISSING_REQUIRED_FACT,
        }
        group_pass = algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_PASS
        group_partial = (
            algo_pb2.GroupEligibilityStatus
            .GROUP_ELIGIBILITY_STATUS_PASS_PARTIAL
        )
        group_fail = algo_pb2.GroupEligibilityStatus.GROUP_ELIGIBILITY_STATUS_FAIL
        group_unknown = (
            algo_pb2.GroupEligibilityStatus
            .GROUP_ELIGIBILITY_STATUS_UNKNOWN
        )
        eligible_keys = []
        restricted_keys = []
        unknown_keys = []
        failed_keys = []
        has_unknown_or_missing = False
        for key, group in result_by_key.items():
            major_statuses = [major.status for major in group.majors]
            group_has_unknown = any(
                status in unknown_major_statuses for status in major_statuses
            )
            has_unknown_or_missing = has_unknown_or_missing or group_has_unknown
            if group.status == group_pass:
                if any(status != pass_status for status in major_statuses):
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "PASS 组包含非 PASS 专业",
                    )
                eligible_keys.append(key)
            elif group.status == group_partial:
                if (
                    pass_status not in major_statuses
                    or group_has_unknown
                    or any(
                        status
                        not in {
                            pass_status,
                            algo_pb2.MajorEligibilityStatus
                            .MAJOR_ELIGIBILITY_STATUS_NOT_APPLICABLE,
                        }
                        for status in major_statuses
                    )
                ):
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "PASS_PARTIAL 组状态不合法",
                    )
                eligible_keys.append(key)
                restricted_keys.append(key)
            elif group.status == group_fail:
                if group_has_unknown or any(
                    status
                    not in {
                        pass_status,
                        algo_pb2.MajorEligibilityStatus
                        .MAJOR_ELIGIBILITY_STATUS_FAIL,
                        algo_pb2.MajorEligibilityStatus
                        .MAJOR_ELIGIBILITY_STATUS_NOT_APPLICABLE,
                    }
                    for status in major_statuses
                ):
                    raise RunLifecycleError(
                        "VALIDATION_FAILED",
                        "FAIL 组状态不合法",
                    )
                failed_keys.append(key)
            elif group.status == group_unknown:
                unknown_keys.append(key)
            else:
                raise RunLifecycleError(
                    "VALIDATION_FAILED",
                    "资格结果包含未定义组状态",
                )

        if status == complete and (
            unknown_keys or has_unknown_or_missing
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "COMPLETE 资格结果仍包含 UNKNOWN",
            )
        if status == complete and eligibility.diagnostics.unknown_count != 0:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "COMPLETE 资格诊断仍包含 UNKNOWN",
            )
        if status == partial and eligibility.diagnostics.unknown_count == 0:
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "PARTIAL 资格结果缺少 UNKNOWN 诊断",
            )
        coverage_full = bool(eligibility.coverage) and all(
            declaration.status
            == algo_pb2.RuleCoverageStatus.RULE_COVERAGE_STATUS_FULL
            for declaration in eligibility.coverage
        )
        if not eligible_keys and not allow_no_eligible:
            coverage_blocked = any(
                "RULE_COVERAGE_MISSING" in major.unknown_reasons
                for key in unknown_keys
                for major in result_by_key[key].majors
            )
            if coverage_blocked:
                raise RunLifecycleError(
                    "RULE_COVERAGE_BLOCKED",
                    "没有通过资格的候选组：缺少适用的资格规则覆盖",
                )
            raise RunLifecycleError(
                "NO_RELIABLE_DATA",
                "没有通过资格的候选组",
            )
        return {
            "formal_eligibility_ready": coverage_full,
            "eligible_group_keys": sorted(eligible_keys),
            "restricted_group_keys": sorted(restricted_keys),
            "unknown_group_keys": sorted(unknown_keys),
            "failed_group_keys": sorted(failed_keys),
        }

    @staticmethod
    def _algorithm_preview_payload(
        *,
        result_version: UUID,
        row: dict[str, Any],
        rank,
        estimate,
        eligibility,
        eligibility_gate,
        eligible_candidates,
        optimized,
        allocation_warning,
    ) -> dict[str, Any]:
        message_options = {
            "preserving_proto_field_name": True,
            "use_integers_for_enums": True,
        }
        verification_summary = [
            {
                "key": "confirmed_profile",
                "status": "CHECKED",
                "detail": str(row["confirmed_profile_version"]),
            },
            {
                "key": "release_binding",
                "status": "CHECKED",
                "detail": row["release_id"],
            },
            {
                "key": "rank_audit_basis",
                "status": "CHECKED",
                "detail": f"{rank.rank}/{estimate.basis.user_rank}",
            },
            {
                "key": "candidate_identity_and_probability",
                "status": "CHECKED",
                "detail": "候选与概率由 svc-algo 原样返回",
            },
            {
                "key": "eligibility",
                "status": "CHECKED",
                "detail": (
                    "OptimizeWishlist 仅接收 EvaluateEligibility "
                    "PASS / PASS_PARTIAL 候选组"
                ),
            },
        ]
        unverified_conditions = [
            {
                "code": "CURRENT_YEAR_PLAN_IDENTITY",
                "message": "尚未完整核验当年招生计划身份与组成员变化",
            },
            {
                "code": "ONLINE_RAG_EVIDENCE",
                "message": "未执行在线政策检索与文档证据校验",
            },
            {
                "code": "THREE_CLASS_EVIDENCE_VERIFICATION",
                "message": "未执行三类证据事实校验",
            },
            {
                "code": "LLM_GATEWAY",
                "message": "未接入真实 LLM Gateway",
            },
            {"code": "STRATEGY", "message": "未启用 Strategy"},
            {"code": "CRITIC", "message": "未启用 Critic"},
            {
                "code": "FORMAL_REPORT",
                "message": "未生成或验证正式报告",
            },
        ]
        return {
            "result_version": str(result_version),
            "run_id": str(row["run_id"]),
            "release_id": row["release_id"],
            "confirmed_profile_version": str(row["confirmed_profile_version"]),
            "rank": rank.rank,
            "percentile": rank.percentile,
            "rush_candidates": [
                MessageToDict(item, **message_options)
                for item in estimate.rush_candidates
            ],
            "stable_candidates": [
                MessageToDict(item, **message_options)
                for item in estimate.stable_candidates
            ],
            "safe_candidates": [
                MessageToDict(item, **message_options)
                for item in estimate.safe_candidates
            ],
            "rush_total": estimate.rush_total,
            "stable_total": estimate.stable_total,
            "safe_total": estimate.safe_total,
            "audit_basis": MessageToDict(estimate.basis, **message_options),
            "eligibility": MessageToDict(eligibility, **message_options),
            "eligibility_gate": eligibility_gate,
            "kept_candidates": [
                MessageToDict(item, **message_options)
                for item in eligible_candidates
            ],
            "rejected_candidates": [],
            "wishlist": MessageToDict(optimized.wishlist, **message_options),
            "algorithm_method": estimate.basis.method,
            "algorithm_config_version": row["release_id"],
            "data_revision_set_id": row.get(
                "data_revision_set_id",
                "",
            ),
            "verification_summary": verification_summary,
            "unverified_conditions": unverified_conditions,
            "allocation_warning": allocation_warning,
            "risk_notice": (
                "本结果为内部受控算法预览，仅用于验证确定性算法闭环与可审计输出。"
            ),
            "disclaimer": (
                "结果仅供决策参考，不构成录取保证；不得作为正式志愿方案。"
            ),
            "internal_controlled_only": True,
            "formal_recommendation": False,
            "result_kind": "ALGORITHM_PREVIEW",
        }

    @observe_run_publish()
    async def _publish_algorithm_preview(
        self,
        conn,
        *,
        row: dict[str, Any],
        preview: dict[str, Any],
    ) -> None:
        result_version = UUID(preview["result_version"])
        now = self._clock()
        revision = await (
            await conn.execute(
                """
                SELECT fields
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (row["confirmed_profile_version"],),
            )
        ).fetchone()
        if revision is None:
            raise RunLifecycleError("PROFILE_NOT_CONFIRMED")
        await self._ensure_run_admission_revision(
            conn,
            row,
            fields=revision["fields"],
        )
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT state, state_version, lease_owner, lease_epoch,
                           release_id, confirmed_profile_version,
                           data_revision_set_id,
                           active_execution_remaining_ms,
                           active_execution_started_at, cancel_requested_at
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
                or current["confirmed_profile_version"]
                != row["confirmed_profile_version"]
                or current["data_revision_set_id"]
                != row["data_revision_set_id"]
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            if current["cancel_requested_at"] is not None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            release = await (
                await conn.execute(
                    """
                    SELECT status, revoked_at
                    FROM release
                    WHERE release_id = %s
                    FOR SHARE
                    """,
                    (current["release_id"],),
                )
            ).fetchone()
            if (
                release is None
                or release["status"] == "REVOKED"
                or release["revoked_at"] is not None
            ):
                raise RunLifecycleError("RELEASE_REVOKED")

            remaining = current["active_execution_remaining_ms"]
            if current["active_execution_started_at"] is not None:
                remaining = max(
                    0,
                    remaining
                    - int(
                        (
                            now - current["active_execution_started_at"]
                        ).total_seconds()
                        * 1000
                    ),
                )
            if remaining <= 0:
                raise RunLifecycleError(
                    "EXECUTION_TIMEOUT",
                    "主动执行额度在发布前耗尽",
                )
            next_version = current["state_version"] + 1
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, %s, %s, 'ALGORITHM_PREVIEW',
                    %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    row["run_id"],
                    current["release_id"],
                    current["confirmed_profile_version"],
                    Jsonb(preview),
                    Jsonb(preview["verification_summary"]),
                    Jsonb(preview["unverified_conditions"]),
                    current["data_revision_set_id"],
                ),
            )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'SUCCEEDED',
                        stage = 'PREVIEW_READY',
                        terminal_reason = NULL,
                        state_version = %s,
                        result_version = %s,
                        result_kind = 'ALGORITHM_PREVIEW',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_remaining_ms = %s,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        result_version,
                        remaining,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="PREVIEW_READY",
                state_version=next_version,
                payload={"from_state": "RUNNING", "to_state": "SUCCEEDED"},
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="RESULT",
                stage="PREVIEW_READY",
                state_version=next_version,
                payload={
                    "result_version": str(result_version),
                    "result_kind": "ALGORITHM_PREVIEW",
                    "preview": preview,
                },
                payload_version=2,
            )

    async def _parse_intake_text(self, conn, run, *, text, fields, call_suffix):
        from app.run_lifecycle.backfill import MAX_ELIGIBILITY_BACKFILL_ROUNDS

        rounds = await (await conn.execute(
            "SELECT COUNT(*) AS count FROM run_interrupt WHERE run_id = %s AND kind = 'INTAKE_ASK'",
            (run["run_id"],),
        )).fetchone()
        if int(rounds["count"]) >= MAX_ELIGIBILITY_BACKFILL_ROUNDS:
            return form_required("INTAKE_ASK_LIMIT")
        pending = run["task_input"].get("_intake") or {}
        return await parse_intake(conn, self._intake_parser, IntakeRequest(
            principal_id=run["principal_id"], session_id=str(run["session_id"]),
            run_id=str(run["run_id"]), release_id=run["release_id"],
            logical_call_id=f"profile-intake:{run['run_id']}:{call_suffix}",
            text=text, fields=fields,
            pending_issues=issues_from_view(pending),
        ))

    async def _enforce_global_health_gate(
        self,
        conn,
        row: dict[str, Any],
        *,
        profile_version: UUID | None,
    ) -> bool:
        record = await load_global_health_state(
            conn,
            principal_id=str(row["principal_id"]),
        )
        state = (
            record.state
            if record is not None
            else GLOBAL_HEALTH_STATE_UNCONFIRMED
        )
        if state == GLOBAL_HEALTH_STATE_STOPPED:
            await self._park_claim(
                conn,
                row,
                target_state="BLOCKED",
                stage="GLOBAL_HEALTH_STOPPED",
                terminal_reason=GLOBAL_HEALTH_STOPPED_REASON,
                error_message=(
                    "健康前置确认处于停止推荐状态，"
                    "不会继续检索候选或调用推荐算法。"
                ),
            )
            return False
        try:
            policy = await load_active_global_health_policy(conn)
        except GlobalHealthPolicyUnavailable:
            await self._park_claim(
                conn,
                row,
                target_state="FAILED",
                stage=GLOBAL_HEALTH_POLICY_UNAVAILABLE,
                terminal_reason=GLOBAL_HEALTH_POLICY_UNAVAILABLE,
                error_message=(
                    "当前没有可用且已审核的全国体检政策基线，"
                    "无法完成健康前置核验。"
                ),
            )
            return False
        if state == GLOBAL_HEALTH_STATE_CONFIRMED_NONE:
            return True
        await self._open_global_health_interrupt(
            conn,
            row,
            policy=policy,
            profile_version=profile_version,
        )
        return False

    async def _open_global_health_interrupt(
        self,
        conn,
        row: dict[str, Any],
        *,
        policy: GlobalHealthPolicyView,
        profile_version: UUID | None,
    ) -> None:
        question = build_global_health_question(policy)
        view = GlobalHealthPrerequisiteView(
            state=GLOBAL_HEALTH_STATE_UNCONFIRMED,
            question_version=GLOBAL_HEALTH_QUESTION_VERSION,
            policy_available=True,
            unavailable_reason="",
            question=question,
        )
        prompt = {
            "kind": GLOBAL_HEALTH_INTERRUPT_KIND,
            "question_key": GLOBAL_HEALTH_QUESTION_KEY,
            "question_version": GLOBAL_HEALTH_QUESTION_VERSION,
            "profile_version": (
                str(profile_version) if profile_version else ""
            ),
            "global_health_prerequisite": view.to_dict(),
        }
        interrupt_id = uuid4()
        prompt_time = self._clock()
        expires_at = prompt_time + timedelta(minutes=30)
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT state, state_version, lease_owner, lease_epoch,
                           active_execution_remaining_ms,
                           active_execution_started_at
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
            ):
                return
            await conn.execute(
                """
                INSERT INTO run_interrupt (
                    interrupt_id, run_id, kind, state, question_key,
                    payload_version, payload, answer_schema_version,
                    checkpoint_id, expires_at
                )
                VALUES (
                    %s, %s, %s, 'OPEN', %s,
                    1, %s, 1, 'global-health-gate', %s
                )
                """,
                (
                    interrupt_id,
                    row["run_id"],
                    GLOBAL_HEALTH_INTERRUPT_KIND,
                    GLOBAL_HEALTH_QUESTION_KEY,
                    Jsonb(prompt),
                    expires_at,
                ),
            )
            next_version = current["state_version"] + 1
            now = self._clock()
            remaining = current["active_execution_remaining_ms"]
            started_at = current["active_execution_started_at"]
            if started_at is not None:
                remaining = max(
                    0,
                    remaining
                    - int((now - started_at).total_seconds() * 1000),
                )
            parked = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'WAITING_HITL',
                        stage = %s,
                        state_version = %s,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_remaining_ms = %s,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        GLOBAL_HEALTH_INTERRUPT_KIND,
                        next_version,
                        remaining,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if parked is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            next_seq = await self._next_event_seq(
                conn,
                row["run_id"],
            )
            await conn.execute(
                """
                INSERT INTO run_event (
                    run_id, event_seq, event_type, stage, state_version,
                    payload_version, payload
                )
                VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                """,
                (
                    row["run_id"],
                    next_seq,
                    GLOBAL_HEALTH_INTERRUPT_KIND,
                    next_version,
                    Jsonb(
                        {
                            "from_state": "RUNNING",
                            "to_state": "WAITING_HITL",
                        }
                    ),
                ),
            )
            next_seq += 1
            await conn.execute(
                """
                INSERT INTO run_event (
                    run_id, event_seq, event_type, stage, state_version,
                    payload_version, payload
                )
                VALUES (%s, %s, 'INTERRUPT', %s, %s, 1, %s)
                """,
                (
                    row["run_id"],
                    next_seq,
                    GLOBAL_HEALTH_INTERRUPT_KIND,
                    next_version,
                    Jsonb(
                        {
                            "interrupt_id": str(interrupt_id),
                            "kind": GLOBAL_HEALTH_INTERRUPT_KIND,
                            "state": "OPEN",
                            "question_key": GLOBAL_HEALTH_QUESTION_KEY,
                            "payload_version": 1,
                            "payload": prompt,
                            "created_at": prompt_time.isoformat(),
                            "expires_at": expires_at.isoformat(),
                        }
                    ),
                ),
            )
            await self._store_messages(
                conn,
                session_id=row["session_id"],
                run_id=row["run_id"],
                messages=(
                    ChatMessageInput(
                        client_message_id=(
                            f"server:{row['run_id']}:"
                            f"{interrupt_id}:health"
                        ),
                        role="ASSISTANT",
                        kind="PROGRESS",
                        content=(
                            "基础画像已确认。继续生成个性化推荐前，"
                            "请先完成健康前置确认。"
                        ),
                    ),
                ),
            )
            await conn.execute(
                "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                (row["session_id"],),
            )

    async def _process_profile_run(self, run_id: UUID) -> None:
        """为所有执行入口建立 attempt Span，并复用已固化的 Trace 身份。"""
        conn = await self._connect()
        try:
            row = await (
                await conn.execute(
                    """
                    SELECT run_id, task_kind, state, stage,
                           otel_trace_id, otel_root_span_id,
                           otel_last_attempt_span_id,
                           otel_trace_sampled
                    FROM run
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
            ).fetchone()
        finally:
            await conn.close()
        if row is None:
            return
        async with run_attempt_span(
            row,
            recovery_expected=(
                str(row.get("state") or "").strip().upper()
                == "RUNNING"
            ),
        ):
            await self._process_profile_run_in_attempt(run_id)

    async def _process_profile_run_in_attempt(
        self,
        run_id: UUID,
    ) -> None:
        await self._ensure_profile_runtime()
        conn = await self._connect(autocommit=True)
        try:
            row = await self._claim_run(conn, run_id)
            if row is None:
                return
            await self._record_run_attempt_span(
                conn,
                row,
                current_run_attempt_span_id(str(run_id)),
            )
            await self._after_claim_hook(run_id, row["lease_epoch"])
            if await self._stop_if_cancelled(conn, row):
                return
            row = await self._consume_active_budget(conn, row)
            if row is None:
                return
            if row["task_kind"] == "POLICY_QA":
                try:
                    execution = row.get("agent_execution")
                    if execution is not None:
                        lease = RunLeaseFence(
                            self._worker_owner,
                            int(row["lease_epoch"]),
                        )
                        async with self._agent_heartbeat(
                            run_id=row["run_id"],
                            lease=lease,
                        ):
                            await self._process_policy_qa(
                                conn,
                                row,
                            )
                    else:
                        await self._process_policy_qa(
                            conn,
                            row,
                        )
                except AgentCallInProgress:
                    await self._defer_agent_call_in_progress(
                        conn,
                        row,
                    )
                    return
                except RunLifecycleError as exc:
                    if exc.reason == "RUN_STATE_CONFLICT":
                        if await self._stop_if_cancelled(
                            conn,
                            row,
                        ):
                            return
                    await self._park_claim(
                        conn,
                        row,
                        target_state="FAILED",
                        stage="RETRIEVING",
                        terminal_reason=exc.reason,
                        error_message=str(exc),
                    )
                return
            if row["task_kind"] == "EXPLAIN_RESULT":
                if not await self._enforce_global_health_gate(
                    conn,
                    row,
                    profile_version=None,
                ):
                    return
                try:
                    execution = row.get("agent_execution")
                    if execution is not None:
                        lease = RunLeaseFence(
                            self._worker_owner,
                            int(row["lease_epoch"]),
                        )
                        async with self._agent_heartbeat(
                            run_id=row["run_id"],
                            lease=lease,
                        ):
                            await self._process_explain_result(
                                conn,
                                row,
                            )
                    else:
                        await self._process_explain_result(
                            conn,
                            row,
                        )
                except AgentCallInProgress:
                    await self._defer_agent_call_in_progress(
                        conn,
                        row,
                    )
                    return
                except RunLifecycleError as exc:
                    if exc.reason == "RUN_STATE_CONFLICT":
                        if await self._stop_if_cancelled(conn, row):
                            return
                    await self._park_claim(
                        conn,
                        row,
                        target_state="FAILED",
                        stage="EXPLAINING",
                        terminal_reason=exc.reason,
                        error_message=str(exc),
                    )
                return
            if await self._apply_consumed_interrupt(conn, row):
                return
            if row["confirmed_profile_version"] is not None:
                if not await self._enforce_global_health_gate(
                    conn,
                    row,
                    profile_version=row[
                        "confirmed_profile_version"
                    ],
                ):
                    return
                try:
                    await self._process_algorithm_preview(conn, row)
                except RunLifecycleError as exc:
                    if exc.reason == "ADMISSION_DATA_REVISION_CHANGED":
                        return
                    if exc.reason == "RUN_STATE_CONFLICT":
                        if await self._stop_if_cancelled(conn, row):
                            return
                    if exc.reason not in {
                        "VALIDATION_FAILED",
                        "DEPENDENCY_UNAVAILABLE",
                        "PROFILE_NOT_CONFIRMED",
                        "RELEASE_REVOKED",
                        "NO_RELIABLE_DATA",
                        "RULE_COVERAGE_BLOCKED",
                        "TARGET_ALLOCATION_UNSATISFIED",
                        "BUDGET_EXHAUSTED",
                        "EXECUTION_TIMEOUT",
                        "CONSENT_REQUIRED",
                        "CONSENT_REVOKED",
                        "SENSITIVE_DATA_NOT_ALLOWED",
                    } | ALGO_BUSINESS_ERROR_REASONS:
                        raise
                    await self._park_claim(
                        conn,
                        row,
                        target_state="FAILED",
                        stage=row["stage"],
                        terminal_reason=exc.reason,
                        error_message=str(exc),
                    )
                return

            if row["working_profile_version"] is None:
                input_data = dict(row["task_input"])
                if input_data.get("input_kind") == "NATURAL_LANGUAGE":
                    exam_context = (
                        self._validated_account_exam_context(
                            AccountExamContext(
                                application_year=int(
                                    input_data[
                                        "account_exam_context"
                                    ][
                                        "application_year"
                                    ]
                                ),
                                subjects=tuple(
                                    input_data[
                                        "account_exam_context"
                                    ]["subjects"]
                                ),
                            )
                        )
                        if input_data.get(
                            "account_exam_context"
                        )
                        else None
                    )
                    fields = default_fields(
                        exam_context[0]
                        if exam_context is not None
                        else self._supported_application_year
                    )
                    if exam_context is not None:
                        fields.update(
                            self._account_exam_profile_fields(
                                *exam_context
                            )
                        )
                    outcome = await self._parse_intake_text(
                        conn, row, text=input_data["text"], fields=fields, call_suffix="initial",
                    )
                    fields.update(outcome.patch)
                    if exam_context is not None:
                        fields.update(
                            self._account_exam_profile_fields(
                                *exam_context
                            )
                        )
                    input_data["_intake"] = outcome.view
                else:
                    input_data["subjects"] = tuple(input_data.get("subjects") or ())
                    profile_input = StructuredProfileInput(
                        **{
                            key: value
                            for key, value in input_data.items()
                            if key
                            != "pending_eligibility_target"
                        }
                    )
                    fields = build_profile_fields(profile_input)
                async with conn.transaction():
                    revision = await self._profile.CreateDraft(
                        conn,
                        session_id=row["session_id"],
                        run_id=row["run_id"],
                        fields=fields,
                    )
                    next_version = row["state_version"] + 1
                    revision_owner = await (
                        await conn.execute(
                        """
                        UPDATE run
                        SET working_profile_version = %s,
                            task_input = %s,
                            state_version = %s,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'RUNNING'
                          AND state_version = %s
                          AND lease_owner = %s
                          AND lease_epoch = %s
                        RETURNING run_id
                        """,
                        (
                            revision["profile_version"],
                            Jsonb(input_data),
                            next_version,
                            run_id,
                            row["state_version"],
                            self._worker_owner,
                            row["lease_epoch"],
                        ),
                        )
                    ).fetchone()
                    if revision_owner is None:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    next_seq = await self._next_event_seq(conn, run_id)
                    await conn.execute(
                        """
                        INSERT INTO run_event (
                            run_id, event_seq, event_type, stage, state_version,
                            payload_version, payload
                        )
                        VALUES (%s, %s, 'PROGRESS', %s, %s, 1, %s)
                        """,
                        (
                            run_id,
                            next_seq,
                            "INTAKE",
                            next_version,
                            Jsonb(
                                {
                                    "profile_version": str(revision["profile_version"]),
                                    "readiness": "VALIDATING",
                                }
                            ),
                        ),
                    )
                row["state_version"] = next_version
                row["task_input"] = input_data
                row["working_profile_version"] = revision["profile_version"]
                validation = await self._profile.Validate(
                    conn,
                    release_id=row["release_id"],
                    fields=fields,
                    supported_application_year=self._supported_application_year,
                )
            else:
                revision_row = await (
                    await conn.execute(
                        """
                        SELECT profile_version, fields, lifecycle
                        FROM profile_revision
                        WHERE profile_version = %s
                        """,
                        (row["working_profile_version"],),
                    )
                ).fetchone()
                if revision_row is None:
                    raise RunLifecycleError("INTERNAL_ERROR", "working profile revision 不存在")
                validation = await self._profile.Validate(
                    conn,
                    release_id=row["release_id"],
                    fields=revision_row["fields"],
                    supported_application_year=self._supported_application_year,
                )
                revision = revision_row

            macro_region = await self._unresolved_run_macro_region(
                conn,
                run_id=run_id,
                fields=validation.fields,
            )
            if macro_region is not None:
                expression, catalog = macro_region
                clarification = clarification_payload(
                    clarification_id=str(uuid4()),
                    expression=expression,
                    catalog=catalog,
                )
                kind = "INTAKE_ASK"
                prompt = {
                    "kind": kind,
                    "question_key": "profile.region.select_provinces",
                    "profile_version": str(revision["profile_version"]),
                    "fields": redact_sensitive_profile_fields(
                        validation.fields
                    ),
                    "findings": list(validation.findings),
                    "clarification_kind": "SELECT_PROVINCES",
                    "reason_code": MACRO_REGION_SCOPE_UNRESOLVED,
                    "region_clarification": clarification,
                }
            else:
                kind = (
                    "PROFILE_CONFIRM"
                    if validation.readiness == "READY_FOR_CONFIRMATION"
                    else "INTAKE_ASK"
                )
                prompt = {
                    "kind": kind,
                    "question_key": (
                        "profile.confirm"
                        if kind == "PROFILE_CONFIRM"
                        else "profile.input.required"
                    ),
                    "profile_version": str(revision["profile_version"]),
                    "fields": redact_sensitive_profile_fields(
                        validation.fields
                    ),
                    "findings": list(validation.findings),
                }
            intake_view = row["task_input"].get("_intake")
            if intake_view:
                prompt["intake_parse"] = intake_view
                if intake_view["status"] != "PARSED":
                    kind = "INTAKE_ASK"
                    prompt["kind"] = kind
                    prompt["question_key"] = "profile.intake.clarify"
            demo = await load_historical_demo(conn, row["release_id"])
            if demo is not None:
                prompt["historical_demo"] = demo.payload()
            config = {"configurable": {"thread_id": str(run_id)}}
            snapshot = await self._profile_graph.aget_state(config)
            pending_interrupt = self._pending_interrupt(snapshot)
            if pending_interrupt is None:
                await self._profile_graph.ainvoke(
                    {"run_id": str(run_id), "prompt": prompt},
                    config,
                )
                snapshot = await self._profile_graph.aget_state(config)
                pending_interrupt = self._pending_interrupt(snapshot)
            if pending_interrupt is None:
                raise RunLifecycleError("INTERNAL_ERROR", "官方 saver 未产生 interrupt")

            checkpoint = await self._saver.aget_tuple(config)
            if checkpoint is None or checkpoint.checkpoint.get("id") is None:
                raise RunLifecycleError("INTERNAL_ERROR", "interrupt 缺少 durable checkpoint")
            checkpoint_id = checkpoint.checkpoint["id"]
            self._checkpoint_persisted_hook(run_id)
            interrupt_id = uuid4()
            prompt_time = self._clock()
            expires_at = prompt_time + timedelta(minutes=30)
            async with conn.transaction():
                current = await (
                    await conn.execute(
                        """
                        SELECT state, state_version, lease_owner, lease_epoch,
                               active_execution_remaining_ms,
                               active_execution_started_at
                        FROM run
                        WHERE run_id = %s
                        FOR UPDATE
                        """,
                        (run_id,),
                    )
                ).fetchone()
                if (
                    current is None
                    or current["state"] != "RUNNING"
                    or current["lease_owner"] != self._worker_owner
                    or current["lease_epoch"] != row["lease_epoch"]
                ):
                    return
                await conn.execute(
                    """
                    INSERT INTO run_interrupt (
                        interrupt_id, run_id, kind, state, question_key,
                        payload_version, payload, answer_schema_version,
                        checkpoint_id, expires_at
                    )
                    VALUES (%s, %s, %s, 'OPEN', %s, 1, %s, 1, %s, %s)
                    """,
                    (
                        interrupt_id,
                        run_id,
                        kind,
                        prompt["question_key"],
                        Jsonb(prompt),
                        checkpoint_id,
                        expires_at,
                    ),
                )
                next_version = current["state_version"] + 1
                now = self._clock()
                remaining = current["active_execution_remaining_ms"]
                started_at = current["active_execution_started_at"]
                if started_at is not None:
                    remaining = max(
                        0,
                        remaining - int((now - started_at).total_seconds() * 1000),
                    )
                parked = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'WAITING_HITL',
                            stage = %s,
                            state_version = %s,
                            lease_owner = NULL,
                            lease_expires_at = NULL,
                            active_execution_remaining_ms = %s,
                            active_execution_started_at = NULL,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND state = 'RUNNING'
                          AND state_version = %s
                          AND lease_owner = %s
                          AND lease_epoch = %s
                        RETURNING run_id
                        """,
                        (
                            kind,
                            next_version,
                            remaining,
                            run_id,
                            current["state_version"],
                            self._worker_owner,
                            row["lease_epoch"],
                        ),
                    )
                ).fetchone()
                if parked is None:
                    raise RunLifecycleError("RUN_STATE_CONFLICT")
                next_seq = await self._next_event_seq(conn, run_id)
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type, stage, state_version,
                        payload_version, payload
                    )
                    VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                    """,
                    (
                        run_id,
                        next_seq,
                        kind,
                        next_version,
                        Jsonb({"from_state": "RUNNING", "to_state": "WAITING_HITL"}),
                    ),
                )
                next_seq += 1
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type, stage, state_version,
                        payload_version, payload
                    )
                    VALUES (%s, %s, 'INTERRUPT', %s, %s, 1, %s)
                    """,
                    (
                        run_id,
                        next_seq,
                        kind,
                        next_version,
                        Jsonb(
                            {
                                "interrupt_id": str(interrupt_id),
                                "kind": kind,
                                "state": "OPEN",
                                "question_key": prompt["question_key"],
                                "payload_version": 1,
                                "payload": prompt,
                                "created_at": prompt_time.isoformat(),
                                "expires_at": expires_at.isoformat(),
                            }
                        ),
                    ),
                )
                if kind == "PROFILE_CONFIRM":
                    await self._store_messages(
                        conn,
                        session_id=row["session_id"],
                        run_id=run_id,
                        messages=(
                            ChatMessageInput(
                                client_message_id=(
                                    f"server:{run_id}:{interrupt_id}:prompt"
                                ),
                                role="ASSISTANT",
                                kind="PROGRESS",
                                content=(
                                    "画像已整理完成。请确认下面的信息，"
                                    "确认后我会继续核验招生要求并生成正式报告。"
                                ),
                            ),
                        ),
                    )
                elif prompt.get("clarification_kind") == "SELECT_PROVINCES":
                    term = str(
                        (prompt.get("region_clarification") or {}).get(
                            "term"
                        )
                        or "这个地域范围"
                    )
                    await self._store_messages(
                        conn,
                        session_id=row["session_id"],
                        run_id=run_id,
                        messages=(
                            ChatMessageInput(
                                client_message_id=(
                                    f"server:{run_id}:{interrupt_id}:region"
                                ),
                                role="ASSISTANT",
                                kind="TEXT",
                                content=self._region_question(term),
                                metadata={
                                    "clarification_kind": "SELECT_PROVINCES",
                                    "reason_code": MACRO_REGION_SCOPE_UNRESOLVED,
                                    "region_clarification": prompt[
                                        "region_clarification"
                                    ],
                                },
                            ),
                        ),
                    )
                await conn.execute(
                    "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                    (row["session_id"],),
                )
        finally:
            await conn.close()

    async def _process_explain_result(
        self,
        conn,
        row: dict[str, Any],
    ) -> None:
        parent_result_version = row.get("parent_result_version")
        if parent_result_version is None:
            raise RunLifecycleError("PARENT_RESULT_REQUIRED")
        parent = await (
            await conn.execute(
                """
                SELECT rr.result_version, rr.run_id, rr.result_kind,
                       rr.release_id AS parent_release_id,
                       rr.payload, rr.confirmed_profile_version,
                       rr.data_revision_set_id,
                       r.session_id, r.principal_id,
                       gate.artifact_json AS eligibility_artifact,
                       gate.release_id AS gate_release_id,
                       gate.applicable_as_of AS gate_applicable_as_of,
                       gate.confirmed_profile_version
                           AS gate_profile_version
                FROM run_result rr
                JOIN run r ON r.run_id = rr.run_id
                LEFT JOIN run_formal_gate_artifact gate
                       ON gate.run_id = rr.run_id
                WHERE rr.result_version = %s
                """,
                (parent_result_version,),
            )
        ).fetchone()
        if parent is None:
            raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
        if (
            parent["session_id"] != row["session_id"]
            or parent["principal_id"] != row["principal_id"]
        ):
            raise RunLifecycleError("PARENT_RESULT_FORBIDDEN")
        if parent["result_kind"] != "V1_FORMAL":
            raise RunLifecycleError("PARENT_RESULT_INVALID")
        if parent["parent_release_id"] != row["release_id"]:
            raise RunLifecycleError(
                "PARENT_RESULT_RELEASE_MISMATCH"
            )
        freshness_reason = (
            await self._report_explanation_parent_freshness(
                conn,
                principal_id=row["principal_id"],
                session_id=row["session_id"],
                parent_result_version=parent_result_version,
            )
        )
        if freshness_reason:
            raise RunLifecycleError(freshness_reason)

        question_row = await (
            await conn.execute(
                """
                SELECT content
                FROM chat_message
                WHERE run_id = %s AND role = 'USER'
                  AND NOT COALESCE(
                      (
                          metadata
                          ->> 'readonly_inquiry_clarification_answer'
                      )::boolean,
                      FALSE
                  )
                ORDER BY created_at DESC, message_id DESC
                LIMIT 1
                """,
                (row["run_id"],),
            )
        ).fetchone()
        question = str(
            question_row["content"] if question_row is not None else ""
        ).strip()
        runtime_raw = dict(row.get("runtime_resolution") or {})
        explain_resolution: ReadonlyInquiryResolution | None = None
        validated_resolution: dict[str, Any] | None = None
        if runtime_raw:
            explain_resolution = (
                self._validated_explain_runtime_resolution(
                    runtime_raw
                )
            )
            validated_resolution = explain_resolution.as_dict()
            explain_effective_mode = (
                explain_resolution.effective_mode
            )
            resolved_candidate_ref = (
                explain_resolution.resolved_candidate_ref
            )
            handoff_kind = explain_resolution.handoff_kind
            eligibility_guidance = (
                explain_resolution.eligibility_guidance
            )
        else:
            explain_effective_mode = (
                EFFECTIVE_MODE_MIXED_READONLY
                if question_requires_policy_evidence(question)
                else EFFECTIVE_MODE_REPORT_EXPLANATION
            )
            resolved_candidate_ref = ""
            handoff_kind = ""
            eligibility_guidance = False
        conversation_context = (
            await self._report_explanation_conversation_context(
                conn,
                principal_id=row["principal_id"],
                session_id=row["session_id"],
                parent_result_version=parent_result_version,
                current_run_id=row["run_id"],
                before=row["created_at"],
            )
        )
        durable_execution = row.get("agent_execution")
        durable_agent = (
            row.get("agent_execution_mode")
            == AGENT_EXECUTION_MODE_DURABLE
        )
        if durable_agent and not isinstance(
            durable_execution,
            AgentExecutionRecord,
        ):
            raise RunLifecycleError(
                AGENT_CHECKPOINT_MISSING,
                "durable agent execution record is missing",
            )
        durable_lease = (
            RunLeaseFence(
                self._worker_owner,
                int(row["lease_epoch"]),
            )
            if durable_agent
            else None
        )
        result_version = (
            durable_execution.result_version
            if durable_agent
            else uuid4()
        )
        parent_payload = dict(parent["payload"] or {})
        candidate_dispositions = parent_payload.pop(
            "candidate_dispositions",
            None,
        )
        eligibility_artifact = None
        applicable_as_of = None
        if (
            parent["eligibility_artifact"] is not None
            and parent["gate_release_id"] == row["release_id"]
            and parent["gate_profile_version"]
            == parent["confirmed_profile_version"]
            and str(
                parent["eligibility_artifact"].get("release_id")
                or ""
            )
            == row["release_id"]
            and str(
                parent["eligibility_artifact"].get("profile_version")
                or ""
            )
            == str(parent["confirmed_profile_version"])
        ):
            eligibility_artifact = dict(
                parent["eligibility_artifact"]
            )
        if (
            parent["gate_applicable_as_of"] is not None
            and parent["gate_release_id"] == row["release_id"]
            and parent["gate_profile_version"]
            == parent["confirmed_profile_version"]
        ):
            applicable_as_of = parent["gate_applicable_as_of"]
        try:
            release_runtime = await load_release_runtime_config(
                conn,
                row["release_id"],
            )
        except ReleaseRuntimeConfigError as exc:
            raise RunLifecycleError(
                ReleaseRuntimeConfigError.reason,
                str(exc),
            ) from exc
        scope = await self._report_explanation_scope(
            conn,
            parent["confirmed_profile_version"],
        )
        dispositions = candidate_dispositions
        if not isinstance(dispositions, list) and isinstance(
            eligibility_artifact,
            Mapping,
        ):
            dispositions = eligibility_artifact.get(
                "candidate_dispositions"
            )
        if not isinstance(dispositions, list):
            dispositions = None
        direct_projection: dict[str, Any] | None = None
        if is_missing_recommendation_question(question):
            if dispositions is not None:
                direct_projection = (
                    missing_recommendation_projection(
                        question,
                        dispositions,
                        scope=scope,
                    )
                )
            if direct_projection is None:
                direct_projection = (
                    new_report_fallback_projection(
                        target_from_missing_question(question)
                    )
                )
        elif (
            eligibility_guidance
            and explain_effective_mode
            == EFFECTIVE_MODE_REPORT_EXPLANATION
            and not question_requires_report_facts(question)
        ):
            target_row = self._disposition_for_guidance(
                dispositions,
                resolved_candidate_ref=resolved_candidate_ref,
                question=question,
            )
            if (
                target_row is not None
                and target_row.get("qualification_status")
            ):
                direct_projection = (
                    qualification_guidance_projection(
                        target_row,
                        include_result=True,
                    )
                )
            else:
                guidance_candidate_ref = str(
                    (
                        target_row.get("candidate_ref")
                        if target_row is not None
                        else resolved_candidate_ref
                    )
                    or ""
                ).strip()
                if not guidance_candidate_ref:
                    guidance_candidate_ref = (
                        _resolve_candidate_question(
                            question,
                            parent_payload,
                        ).candidate_ref
                    )
                direct_projection = (
                    self._with_eligibility_guidance_action(
                        self._with_eligibility_guidance_answer({
                            "status": "ANSWERED",
                            "answer": "",
                            "blocks": [],
                            "candidate_refs": (
                                [guidance_candidate_ref]
                                if guidance_candidate_ref
                                else []
                            ),
                            "fact_refs": [],
                            "citations": [],
                            "limitations": [],
                            "suggested_followups": [],
                            "suggested_actions": [],
                        }),
                        resolution=explain_resolution,
                    )
                )
        direct_explain = direct_projection is not None
        report_answer_started_ns = time_ns()
        agent = ReportExplanationAgent(
            self._report_explanation_model,
            policy_retriever=self._policy_retriever,
            major_catalog=self._major_catalog,
        )
        outcome = None
        if direct_projection is not None:
            result_payload = (
                self._direct_disposition_explanation(
                    direct_projection,
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    effective_mode=explain_effective_mode,
                )
            )
            if durable_agent:
                assert durable_execution is not None
                assert durable_lease is not None
                outcome = await agent.explain_durable(
                    dsn=self._dsn,
                    execution=durable_execution,
                    lease=durable_lease,
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    principal_id=row["principal_id"],
                    session_id=row["session_id"],
                    run_id=row["run_id"],
                    release_id=row["release_id"],
                    question=question,
                    parent_payload=parent_payload,
                    scope=scope,
                    eligibility_artifact=(
                        eligibility_artifact
                    ),
                    applicable_as_of=applicable_as_of,
                    conversation_context=(
                        conversation_context
                    ),
                    report_explain_contract_version=(
                        release_runtime
                        .report_explain_contract_version
                    ),
                    effective_mode=explain_effective_mode,
                    resolved_candidate_ref=(
                        resolved_candidate_ref
                    ),
                    validated_resolution=validated_resolution,
                    precomputed_payload=result_payload,
                )
                result_payload = outcome.payload
        else:
            explain_kwargs = {
                "result_version": result_version,
                "parent_result_version": parent_result_version,
                "principal_id": row["principal_id"],
                "session_id": row["session_id"],
                "run_id": row["run_id"],
                "release_id": row["release_id"],
                "question": question,
                "parent_payload": parent_payload,
                "scope": scope,
                "eligibility_artifact": eligibility_artifact,
                "applicable_as_of": applicable_as_of,
                "conversation_context": conversation_context,
                "report_explain_contract_version": (
                    release_runtime.report_explain_contract_version
                ),
                "effective_mode": explain_effective_mode,
                "resolved_candidate_ref": resolved_candidate_ref,
                "validated_resolution": validated_resolution,
            }
            if durable_agent:
                assert durable_execution is not None
                assert durable_lease is not None
                outcome = await agent.explain_durable(
                    dsn=self._dsn,
                    execution=durable_execution,
                    lease=durable_lease,
                    **explain_kwargs,
                )
            else:
                try:
                    outcome = await agent.explain(
                        **explain_kwargs,
                    )
                except Exception as exc:
                    logger.warning(
                        "report explanation agent failed: %s",
                        type(exc).__name__,
                    )
                    result_payload = (
                        build_deterministic_report_explanation(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=question,
                            payload=parent_payload,
                            degraded=True,
                            degradation_reason=(
                                "REPORT_EXPLAIN_INTERNAL_ERROR"
                            ),
                        )
                    )
                    result_payload = (
                        _project_readonly_explanation_payload(
                            result_payload,
                            effective_mode=explain_effective_mode,
                            parent_payload=parent_payload,
                            question=question,
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            eligibility_artifact=(
                                eligibility_artifact
                            ),
                            resolved_candidate_ref=(
                                resolved_candidate_ref
                            ),
                            report_explain_contract_version=(
                                release_runtime
                                .report_explain_contract_version
                            ),
                        )
                    )
                    result_payload = await apply_supported_followups(
                        result_payload,
                        parent_payload=parent_payload,
                        question=question,
                        conversation_context=(
                            conversation_context
                        ),
                        release_id=row["release_id"],
                        scope=scope,
                        policy_retriever=self._policy_retriever,
                    )
                    outcome = None
                else:
                    result_payload = None
            if outcome is not None:
                if not durable_agent:
                    await self._record_report_explanation_tool_traces(
                        conn,
                        run_id=row["run_id"],
                        state_version=row["state_version"],
                        principal_id=row["principal_id"],
                        traces=outcome.tool_trace,
                    )
                result_payload = outcome.payload

        if durable_agent:
            assert durable_execution is not None
            assert durable_lease is not None
            if outcome is None:
                raise RunLifecycleError(
                    "REPORT_EXPLAIN_GRAPH_INVALID"
                )
            await self._record_report_explanation_tool_traces(
                conn,
                run_id=row["run_id"],
                state_version=row["state_version"],
                principal_id=row["principal_id"],
                traces=outcome.tool_trace,
                dedupe=True,
            )
            await self._agent_executions.mark_completed(
                conn,
                agent_execution_id=(
                    durable_execution.agent_execution_id
                ),
                result_sha256=sha256_json_value(
                    outcome.payload,
                    label="report explanation result",
                ),
                lease=durable_lease,
            )
            await self._agent_checkpoint_committed_hook(
                row["run_id"],
                durable_execution,
            )
        result_payload = {
            **result_payload,
            "report_explain_contract_version": (
                release_runtime.report_explain_contract_version
            ),
        }
        result_payload = self._sanitize_suggested_actions(
            result_payload
        )
        if eligibility_guidance and not direct_explain:
            target_row = self._disposition_for_guidance(
                dispositions,
                resolved_candidate_ref=resolved_candidate_ref,
                question=question,
            )
            if target_row is not None:
                result_payload = (
                    self._with_qualification_result_block(
                        result_payload,
                        target_row,
                    )
                )
            result_payload = self._with_eligibility_guidance_action(
                result_payload,
                resolution=explain_resolution,
                target_row=target_row,
            )
        policy_trace_attributes = (
            policy_answer_observability_attributes(
                result_payload
            )
        )
        if policy_trace_attributes:
            emit_policy_answer_span(
                start_time_ns=report_answer_started_ns,
                attributes=policy_trace_attributes,
            )
        answer = str(result_payload.get("answer") or "")
        degradation_reason = (
            str(
                result_payload.get(
                    "degradation_reason"
                )
                or "DEGRADED"
            )
            if bool(result_payload.get("degraded"))
            else ""
        )

        async with observed_run_publish_transaction(
            conn,
            row,
            degradation_reason=degradation_reason,
        ):
            current = await (
                await conn.execute(
                    """
                    SELECT run.state, run.state_version,
                           run.lease_owner, run.lease_epoch,
                           run.cancel_requested_at, run.expires_at,
                           release.status AS release_status,
                           release.revoked_at AS release_revoked_at
                    FROM run
                    JOIN release
                      ON release.release_id = run.release_id
                    WHERE run.run_id = %s
                    FOR UPDATE
                    """,
                    (row["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != row["lease_epoch"]
                or current["cancel_requested_at"] is not None
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            if (
                current["release_status"] not in {
                    "PUBLISHED",
                    "STAGING",
                }
                or current["release_revoked_at"] is not None
            ):
                raise RunLifecycleError("RELEASE_REVOKED")
            freshness_reason = (
                await self._report_explanation_parent_freshness(
                    conn,
                    principal_id=row["principal_id"],
                    session_id=row["session_id"],
                    parent_result_version=parent_result_version,
                )
            )
            if freshness_reason:
                raise RunLifecycleError(freshness_reason)
            next_version = current["state_version"] + 1
            if (
                handoff_kind == "HANDOFF_REVISE_PLAN"
                and row.get("parent_result_version") is not None
            ):
                handoff_id, handoff_expires_at = (
                    await self._ensure_run_handoff(
                        conn,
                        source_run_id=row["run_id"],
                        principal_id=row["principal_id"],
                        session_id=row["session_id"],
                        handoff_kind=handoff_kind,
                        intent_text=question,
                        expires_at=current["expires_at"],
                    )
                )
                result_payload = self._with_handoff_action(
                    result_payload,
                    handoff_id=handoff_id,
                    expires_at=handoff_expires_at,
                )
            await conn.execute(
                """
                INSERT INTO run_result (
                    result_version, run_id, release_id,
                    confirmed_profile_version, result_kind, payload,
                    verification_summary, unverified_conditions,
                    data_revision_set_id
                )
                VALUES (
                    %s, %s, %s, %s, 'EXPLAIN_RESULT',
                    %s, %s, %s, %s
                )
                """,
                (
                    result_version,
                    row["run_id"],
                    row["release_id"],
                    parent["confirmed_profile_version"],
                    Jsonb(result_payload),
                    Jsonb([]),
                    Jsonb([]),
                    parent["data_revision_set_id"],
                ),
            )
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'SUCCEEDED',
                        stage = 'EXPLAIN_READY',
                        terminal_reason = NULL,
                        state_version = %s,
                        confirmed_profile_version = %s,
                        result_version = %s,
                        result_kind = 'EXPLAIN_RESULT',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state = 'RUNNING'
                      AND state_version = %s
                      AND lease_owner = %s
                      AND lease_epoch = %s
                    RETURNING run_id
                    """,
                    (
                        next_version,
                        parent["confirmed_profile_version"],
                        result_version,
                        row["run_id"],
                        current["state_version"],
                        self._worker_owner,
                        row["lease_epoch"],
                    ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="STATE_CHANGED",
                stage="EXPLAIN_READY",
                state_version=next_version,
                payload={"from_state": "RUNNING", "to_state": "SUCCEEDED"},
            )
            await append_event(
                conn,
                run_id=row["run_id"],
                event_type="RESULT",
                stage="EXPLAIN_READY",
                state_version=next_version,
                payload={
                    "result_version": str(result_version),
                    "result_kind": "EXPLAIN_RESULT",
                    "explanation": result_payload,
                },
                payload_version=1,
            )
            await self._store_messages(
                conn,
                session_id=row["session_id"],
                run_id=row["run_id"],
                messages=(
                    ChatMessageInput(
                        client_message_id=f"server:{row['run_id']}:explain",
                        role="ASSISTANT",
                        kind="TEXT",
                        content=answer,
                        metadata={
                            "explanation_result_version": str(result_version),
                        },
                    ),
                ),
            )
            await conn.execute(
                "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                (row["session_id"],),
            )
        _record_policy_answer_result_metrics(result_payload)

    async def _record_report_explanation_tool_traces(
        self,
        conn,
        *,
        run_id: UUID,
        state_version: int,
        principal_id: str,
        traces: tuple[ReportToolTrace, ...] = (),
        dedupe: bool = False,
    ) -> None:
        if not traces:
            return
        async with conn.transaction():
            for step_no, trace in enumerate(traces, start=1):
                if dedupe:
                    existing = await (
                        await conn.execute(
                            """
                            SELECT 1
                            FROM run_event
                            WHERE run_id = %s
                              AND event_type = 'PROGRESS'
                              AND payload ->> 'kind'
                                  = 'report_explain_tool_trace'
                              AND payload ->> 'step_no' = %s
                            LIMIT 1
                            """,
                            (run_id, str(step_no)),
                        )
                    ).fetchone()
                    if existing is not None:
                        continue
                await append_event(
                    conn,
                    run_id=run_id,
                    event_type="PROGRESS",
                    stage="EXPLAINING",
                    state_version=state_version,
                    payload=trace.event_payload(
                        principal_id=principal_id,
                        run_id=str(run_id),
                        step_no=step_no,
                    ),
                )

    async def _report_explanation_parent_freshness(
        self,
        conn,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
    ) -> str:
        row = await (
            await conn.execute(
                """
                SELECT release.release_id AS release_id,
                       release.status AS release_status,
                       release.revoked_at AS release_revoked_at,
                       result_state.status AS result_state,
                       EXISTS (
                           SELECT 1
                           FROM run newer_run
                           JOIN run_result newer_result
                             ON newer_result.run_id = newer_run.run_id
                            AND newer_result.result_version =
                                newer_run.result_version
                           WHERE newer_run.session_id =
                                     parent_run.session_id
                             AND newer_result.result_kind = 'V1_FORMAL'
                             AND newer_run.state = 'SUCCEEDED'
                             AND (
                                 newer_run.created_at,
                                 newer_run.run_id
                             ) > (
                                 parent_run.created_at,
                                 parent_run.run_id
                             )
                       ) AS superseded
                FROM run parent_run
                JOIN run_result parent_result
                  ON parent_result.run_id = parent_run.run_id
                 AND parent_result.result_version = %s
                JOIN release release
                  ON release.release_id = parent_result.release_id
                LEFT JOIN LATERAL (
                    SELECT status
                    FROM run_result_state_event event
                    WHERE event.result_version =
                          parent_result.result_version
                    ORDER BY event.event_id DESC
                    LIMIT 1
                ) result_state ON TRUE
                WHERE parent_run.principal_id = %s
                  AND parent_run.session_id = %s
                LIMIT 1
                """,
                (
                    parent_result_version,
                    principal_id,
                    session_id,
                ),
            )
        ).fetchone()
        if row is None:
            return "PARENT_RESULT_STALE"
        release_ready = (
            row["release_status"] == "PUBLISHED"
            or (
                row["release_status"] == "STAGING"
                and row["release_id"]
                == self._evaluation_staging_release_id
            )
        )
        if (
            not release_ready
            or row["release_revoked_at"] is not None
        ):
            return "RELEASE_REVOKED"
        if (
            row["result_state"] not in (None, "ACTIVE")
            or bool(row["superseded"])
        ):
            return "PARENT_RESULT_STALE"
        return ""

    async def _report_explanation_conversation_context(
        self,
        conn,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
        current_run_id: UUID,
        before: datetime,
    ) -> dict[str, Any]:
        previous = await (
            await conn.execute(
                """
                SELECT rr.result_version, rr.payload
                FROM run r
                JOIN run_result rr
                  ON rr.run_id = r.run_id
                 AND rr.result_version = r.result_version
                WHERE r.session_id = %s
                  AND r.principal_id = %s
                  AND r.parent_result_version = %s
                  AND r.task_kind = 'EXPLAIN_RESULT'
                  AND r.state = 'SUCCEEDED'
                  AND r.run_id <> %s
                  AND r.created_at <= %s
                ORDER BY r.created_at DESC, r.run_id DESC
                LIMIT 1
                """,
                (
                    session_id,
                    principal_id,
                    parent_result_version,
                    current_run_id,
                    before,
                ),
            )
        ).fetchone()
        candidate_refs: list[str] = []
        evidence_ids: list[str] = []
        if previous is not None:
            view = normalize_report_explanation_view(
                result_version=previous["result_version"],
                parent_result_version=parent_result_version,
                payload=dict(previous["payload"] or {}),
            )
            candidate_refs = list(
                view.candidate_refs[
                    :_EXPLANATION_CONTEXT_REFERENCE_LIMIT
                ]
            )
            for block in view.blocks:
                for evidence_id in block.evidence_ids:
                    if (
                        evidence_id
                        and evidence_id not in evidence_ids
                        and len(evidence_ids)
                        < _EXPLANATION_CONTEXT_REFERENCE_LIMIT
                    ):
                        evidence_ids.append(evidence_id)
            for citation in view.citations:
                if (
                    citation.evidence_id
                    and citation.evidence_id not in evidence_ids
                    and len(evidence_ids)
                    < _EXPLANATION_CONTEXT_REFERENCE_LIMIT
                ):
                    evidence_ids.append(citation.evidence_id)
        recent_rows = await (
            await conn.execute(
                """
                SELECT message.role, message.content
                FROM chat_message message
                JOIN run message_run
                  ON message_run.run_id = message.run_id
                JOIN run_result message_result
                  ON message_result.run_id = message_run.run_id
                 AND message_result.result_version
                     = message_run.result_version
                WHERE message.session_id = %s
                  AND message_run.principal_id = %s
                  AND message_run.parent_result_version = %s
                  AND message_run.task_kind = 'EXPLAIN_RESULT'
                  AND message_run.state = 'SUCCEEDED'
                  AND message_run.run_id <> %s
                  AND message_run.created_at <= %s
                  AND message.kind = 'TEXT'
                  AND NOT COALESCE(
                      (
                          message.metadata
                          ->> 'readonly_inquiry_clarification_answer'
                      )::boolean,
                      FALSE
                  )
                  AND (
                      message.role = 'USER'
                      OR (
                          message.role = 'ASSISTANT'
                          AND message.metadata
                              ? 'explanation_result_version'
                          AND COALESCE(
                                  message_result.payload->>'status',
                                  ''
                              ) <> 'INSUFFICIENT_EVIDENCE'
                          AND COALESCE(
                                  (
                                      message_result.payload->>'degraded'
                                  )::boolean,
                                  FALSE
                              ) = FALSE
                      )
                  )
                ORDER BY message.message_seq DESC
                LIMIT %s
                """,
                (
                    session_id,
                    principal_id,
                    parent_result_version,
                    current_run_id,
                    before,
                    _EXPLANATION_CONTEXT_MESSAGE_LIMIT,
                ),
            )
        ).fetchall()
        recent_messages: list[dict[str, str]] = []
        for message in reversed(recent_rows):
            role = str(message["role"]).upper()
            text = _conversation_context_text(
                message["content"],
                user_message=role == "USER",
            )
            if not text:
                continue
            recent_messages.append(
                {
                    "role": role,
                    "text": text,
                }
            )
        asked_rows = await (
            await conn.execute(
                """
                SELECT message.content
                FROM chat_message message
                JOIN run message_run
                  ON message_run.run_id = message.run_id
                WHERE message.session_id = %s
                  AND message_run.principal_id = %s
                  AND message_run.parent_result_version = %s
                  AND message_run.task_kind = 'EXPLAIN_RESULT'
                  AND message_run.state = 'SUCCEEDED'
                  AND message_run.run_id <> %s
                  AND message_run.created_at <= %s
                  AND message.role = 'USER'
                  AND message.kind = 'TEXT'
                  AND NOT COALESCE(
                      (
                          message.metadata
                          ->> 'readonly_inquiry_clarification_answer'
                      )::boolean,
                      FALSE
                  )
                ORDER BY message.message_seq DESC
                LIMIT 50
                """,
                (
                    session_id,
                    principal_id,
                    parent_result_version,
                    current_run_id,
                    before,
                ),
            )
        ).fetchall()
        asked_questions: list[str] = []
        for message in asked_rows:
            text = str(message["content"] or "").strip()
            if text and text not in asked_questions:
                asked_questions.append(text)
        return {
            "recent_messages": recent_messages,
            "previous_explanation": {
                "candidate_refs": candidate_refs,
                "evidence_ids": evidence_ids,
            },
            "asked_questions": asked_questions,
        }

    async def _report_explanation_scope(
        self,
        conn,
        profile_version: UUID | None,
    ) -> dict[str, str]:
        if profile_version is None:
            return {}
        row = await (
            await conn.execute(
                """
                SELECT fields
                FROM profile_revision
                WHERE profile_version = %s
                """,
                (profile_version,),
            )
        ).fetchone()
        if row is None:
            return {}
        fields = dict(row["fields"] or {})
        scope: dict[str, str] = {}
        for key in (
            "province",
            "application_year",
            "category",
            "batch",
        ):
            entry = fields.get(key)
            if not isinstance(entry, dict):
                continue
            value = entry.get("value")
            if value is not None and str(value).strip():
                scope[key] = str(value).strip()
        return scope

    @staticmethod
    def _pending_interrupt(snapshot):
        for task in snapshot.tasks:
            if task.interrupts:
                return task.interrupts[0]
        return None

    async def _apply_consumed_interrupt(self, conn, run) -> bool:
        interrupt = await (
            await conn.execute(
                """
                SELECT interrupt_id, kind, payload, answer_payload
                FROM run_interrupt
                WHERE run_id = %s
                  AND state = 'CONSUMED'
                  AND applied_at IS NULL
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (run["run_id"],),
            )
        ).fetchone()
        if interrupt is None:
            return False

        config = {"configurable": {"thread_id": str(run["run_id"])}}
        snapshot = await self._profile_graph.aget_state(config)
        pending = self._pending_interrupt(snapshot)
        if pending is not None:
            await self._profile_graph.ainvoke(
                Command(resume=interrupt["answer_payload"]),
                config,
            )
            snapshot = await self._profile_graph.aget_state(config)
            pending = self._pending_interrupt(snapshot)
            pending_value = getattr(pending, "value", None) if pending is not None else None
            if (
                pending is not None
                and not (
                    isinstance(pending_value, dict)
                    and pending_value.get("kind") == "INTERNAL_ALGORITHM_PREVIEW"
                )
            ):
                raise RunLifecycleError("INTERNAL_ERROR", "官方 saver 未消费 interrupt")

        answer = interrupt["answer_payload"]
        if answer.get("type") == "NATURAL_LANGUAGE":
            base = await (await conn.execute(
                "SELECT fields FROM profile_revision WHERE profile_version = %s",
                (run["working_profile_version"],),
            )).fetchone()
            if base is None:
                raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
            outcome = await self._parse_intake_text(
                conn, run, text=answer["text"], fields=base["fields"],
                call_suffix=str(interrupt["interrupt_id"]),
            )
            answer = {"type": "ANSWER_FIELDS", "fields": outcome.patch, "_intake": outcome.view}
        if answer.get("type") != "CONFIRM_PROFILE":
            await self._apply_profile_answer_and_create_revision(
                conn,
                run=run,
                interrupt=interrupt,
                answer=answer,
            )
            return False
        profile_version = UUID(answer["profile_version"])
        async with conn.transaction():
            run_row = await (
                await conn.execute(
                    """
                    SELECT run_id, session_id, state, stage, state_version,
                           release_id, working_profile_version, lease_owner,
                           lease_epoch
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (run["run_id"],),
                )
            ).fetchone()
            if (
                run_row is None
                or run_row["state"] != "RUNNING"
                or run_row["lease_owner"] != self._worker_owner
                or run_row["lease_epoch"] != run["lease_epoch"]
            ):
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            if run_row["working_profile_version"] != profile_version:
                raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
            release = await (
                await conn.execute(
                    """
                    SELECT status, revoked_at
                    FROM release
                    WHERE release_id = %s
                    """,
                    (run_row["release_id"],),
                )
            ).fetchone()
            if (
                release is None
                or release["status"] == "REVOKED"
                or release["revoked_at"] is not None
            ):
                raise RunLifecycleError("RELEASE_REVOKED")
            revision = await (
                await conn.execute(
                    """
                    SELECT fields
                    FROM profile_revision
                    WHERE profile_version = %s AND lifecycle = 'DRAFT'
                    FOR UPDATE
                    """,
                    (profile_version,),
                )
            ).fetchone()
            if revision is None:
                raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
            validation = await self._profile.Validate(
                conn,
                release_id=run_row["release_id"],
                fields=revision["fields"],
                supported_application_year=self._supported_application_year,
            )
            if validation.readiness != "READY_FOR_CONFIRMATION":
                raise RunLifecycleError("PROFILE_VERSION_CONFLICT")

            await self._profile.Confirm(
                conn,
                profile_version=profile_version,
                actor=run["principal_id"],
                session_id=run_row["session_id"],
            )
            next_version = run_row["state_version"] + 1
            await conn.execute(
                """
                UPDATE run
                SET state = 'QUEUED',
                    confirmed_profile_version = %s,
                    stage = 'PROFILE_CONFIRMED',
                    state_version = %s,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    active_execution_remaining_ms = %s,
                    active_execution_started_at = NULL,
                    updated_at = NOW()
                WHERE run_id = %s
                  AND state = 'RUNNING'
                  AND state_version = %s
                  AND lease_owner = %s
                  AND lease_epoch = %s
                """,
                (
                    profile_version,
                    next_version,
                    max(
                        0,
                        run["active_execution_remaining_ms"]
                        - int(
                            (
                                self._clock() - run["active_execution_started_at"]
                            ).total_seconds()
                            * 1000
                        ),
                    ),
                    run_row["run_id"],
                    run_row["state_version"],
                    self._worker_owner,
                    run["lease_epoch"],
                ),
            )
            next_seq = await self._next_event_seq(conn, run_row["run_id"])
            await conn.execute(
                """
                INSERT INTO run_event (
                    run_id, event_seq, event_type, stage, state_version,
                    payload_version, payload
                )
                VALUES (%s, %s, 'STATE_CHANGED', 'PROFILE_CONFIRMED', %s, 1, %s)
                """,
                (
                    run_row["run_id"],
                    next_seq,
                    next_version,
                    Jsonb(
                        {
                            "from_state": "RUNNING",
                            "to_state": "QUEUED",
                            "profile_version": str(profile_version),
                        }
                    ),
                ),
            )
            await conn.execute(
                """
                UPDATE run_interrupt
                SET applied_at = NOW()
                WHERE interrupt_id = %s
                """,
                (interrupt["interrupt_id"],),
            )
        return True

    @staticmethod
    def _resume_answer_payload(command: ResumeRunCommand) -> dict[str, Any]:
        answer = command.answer
        if isinstance(answer, NaturalLanguageAnswer):
            validate_text(answer.text)
            return {"type": "NATURAL_LANGUAGE", "schema_version": 1, "text": answer.text}
        if isinstance(answer, ConfirmProfileAnswer):
            return {
                "type": "CONFIRM_PROFILE",
                "profile_version": (
                    str(command.profile_version) if command.profile_version else None
                ),
            }
        if isinstance(answer, AnswerFields):
            return {"type": "ANSWER_FIELDS", "fields": answer.fields}
        if isinstance(answer, RejectOrEditProfileAnswer):
            return {"type": "REJECT_OR_EDIT_PROFILE", "patch": answer.patch}
        if isinstance(answer, DeclineFieldsAnswer):
            return {"type": "DECLINE_FIELDS", "field_keys": list(answer.field_keys)}
        if isinstance(answer, RegionAnswer):
            return {
                "type": "SELECT_PROVINCES",
                "clarification_id": answer.clarification_id,
                "provinces": list(answer.provinces),
                "selected_preset_ids": list(answer.preset_ids),
                "region_catalog_version": answer.catalog_version,
                "cancel_region_restriction": (
                    answer.cancel_region_restriction
                ),
            }
        if isinstance(answer, GlobalHealthPrerequisiteAnswer):
            try:
                state = normalize_global_health_answer(answer.answer)
            except ValueError as exc:
                raise RunLifecycleError(
                    "GLOBAL_HEALTH_ANSWER_INVALID"
                ) from exc
            return {
                "type": "GLOBAL_HEALTH_PREREQUISITE",
                "state": state,
            }
        raise RunLifecycleError("RUN_STATE_CONFLICT")

    async def _apply_profile_answer_and_create_revision(
        self,
        conn,
        *,
        run,
        interrupt,
        answer: dict[str, Any],
    ) -> None:
        base_version = run["working_profile_version"]
        async with conn.transaction():
            current = await (
                await conn.execute(
                    """
                    SELECT run_id, session_id, working_profile_version, state_version,
                           state, lease_owner, lease_epoch
                    FROM run
                    WHERE run_id = %s
                    FOR UPDATE
                    """,
                    (run["run_id"],),
                )
            ).fetchone()
            if (
                current is None
                or current["working_profile_version"] != base_version
                or current["state"] != "RUNNING"
                or current["lease_owner"] != self._worker_owner
                or current["lease_epoch"] != run["lease_epoch"]
            ):
                raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
            patch = {}
            if answer["type"] in {"ANSWER_FIELDS", "REJECT_OR_EDIT_PROFILE"}:
                patch = answer.get("fields") or answer.get("patch") or {}
            elif answer["type"] == "DECLINE_FIELDS":
                for key in answer["field_keys"]:
                    patch[key] = {
                        "state": "DECLINED",
                        "source": "USER_FORM",
                        "value": None,
                    }
            elif answer["type"] == "SELECT_PROVINCES":
                clarification = interrupt["payload"].get(
                    "region_clarification"
                ) or {}
                if (
                    answer.get("clarification_id")
                    != clarification.get("clarification_id")
                ):
                    raise RunLifecycleError("REGION_CLARIFICATION_CONFLICT")
                catalog = await self._region_catalog(run["release_id"])
                try:
                    provinces = validate_region_answer(
                        catalog=catalog,
                        catalog_version=str(
                            answer.get("region_catalog_version") or ""
                        ),
                        provinces=tuple(answer.get("provinces") or ()),
                        preset_ids=tuple(
                            answer.get("selected_preset_ids") or ()
                        ),
                        cancel_region_restriction=bool(
                            answer.get("cancel_region_restriction")
                        ),
                    )
                except MacroRegionError as exc:
                    raise RunLifecycleError(exc.reason) from exc
                if answer.get("cancel_region_restriction"):
                    patch = {}
                else:
                    current_revision = await (
                        await conn.execute(
                            """
                            SELECT fields
                            FROM profile_revision
                            WHERE profile_version = %s
                            """,
                            (base_version,),
                        )
                    ).fetchone()
                    if current_revision is None:
                        raise RunLifecycleError("PROFILE_VERSION_CONFLICT")
                    current_profile = self._profile_from_fields(
                        current_revision["fields"]
                    )
                    resolved = self._apply_resolved_region_to_profile(
                        current_profile,
                        operation=str(clarification.get("operation") or ""),
                        provinces=provinces,
                    )
                    patch = {
                        "preferences.required_provinces": {
                            "state": "PROVIDED",
                            "source": "USER_FORM",
                            "value": list(resolved.required_provinces),
                        },
                        "preferences.excluded_provinces": {
                            "state": "PROVIDED",
                            "source": "USER_FORM",
                            "value": list(resolved.excluded_provinces),
                        },
                        "preferences.preferred_cities": {
                            "state": "PROVIDED",
                            "source": "USER_FORM",
                            "value": list(resolved.preferred_cities),
                        },
                        "preferences.required_cities": {
                            "state": "PROVIDED",
                            "source": "USER_FORM",
                            "value": list(resolved.required_cities),
                        },
                    }
            else:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            patch = self._normalize_user_profile_patch(patch)
            task_input = dict(run["task_input"])
            if "_intake" in answer:
                task_input["_intake"] = answer["_intake"]
                for field in patch.values():
                    field["source"] = "USER_TEXT"
            elif {"province", "application_year", "category", "batch", "score", "subjects"} <= set(patch):
                # 显式完整表单取代本轮语义采集；部分修改不得遗忘尚未解答的约束。
                task_input.pop("_intake", None)

            new_revision = await self._profile.ApplyPatch(
                conn,
                session_id=current["session_id"],
                run_id=current["run_id"],
                base_profile_version=base_version,
                patch=patch,
                idempotency_key=answer.get("interrupt_id"),
            )
            next_version = current["state_version"] + 1
            updated = await (
                await conn.execute(
                """
                UPDATE run
                SET working_profile_version = %s,
                    task_input = %s,
                    confirmed_profile_version = NULL,
                    stage = 'INTAKE',
                    state_version = %s,
                    updated_at = NOW()
                WHERE run_id = %s
                  AND state = 'RUNNING'
                  AND state_version = %s
                  AND lease_owner = %s
                  AND lease_epoch = %s
                RETURNING run_id
                """,
                (
                    new_revision["profile_version"],
                    Jsonb(task_input),
                    next_version,
                    current["run_id"],
                    current["state_version"],
                    self._worker_owner,
                    run["lease_epoch"],
                ),
                )
            ).fetchone()
            if updated is None:
                raise RunLifecycleError("RUN_STATE_CONFLICT")
            next_seq = await self._next_event_seq(conn, current["run_id"])
            await conn.execute(
                """
                INSERT INTO run_event (
                    run_id, event_seq, event_type, stage, state_version,
                    payload_version, payload
                )
                VALUES (%s, %s, 'PROGRESS', 'INTAKE', %s, 1, %s)
                """,
                (
                    current["run_id"],
                    next_seq,
                    next_version,
                    Jsonb(
                        {
                            "profile_version": str(new_revision["profile_version"]),
                            "based_on": str(base_version),
                        }
                    ),
                ),
            )
            await conn.execute(
                "UPDATE run_interrupt SET applied_at = NOW() WHERE interrupt_id = %s",
                (interrupt["interrupt_id"],),
            )
        run["working_profile_version"] = new_revision["profile_version"]
        run["confirmed_profile_version"] = None
        run["state_version"] = next_version
        run["stage"] = "INTAKE"
        run["task_input"] = task_input

    @staticmethod
    def _normalize_user_profile_patch(
        patch: dict[str, dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        derived_fields = {"rank", "percentile", "batch_control_line"}
        normalized: dict[str, dict[str, Any]] = {}
        for key, field in patch.items():
            if key in derived_fields:
                raise RunLifecycleError("PROFILE_INVALID_VALUE")
            state = field.get("state")
            if state not in {"PROVIDED", "UNKNOWN", "DECLINED"}:
                raise RunLifecycleError("PROFILE_INVALID_VALUE")
            value = field.get("value")
            if state in {"UNKNOWN", "DECLINED"}:
                value = None
            elif value is None:
                raise RunLifecycleError("PROFILE_INVALID_VALUE")
            spec = BACKFILL_FIELD_SPECS.get(key)
            if spec is not None and state == "PROVIDED":
                if spec.value_type in {"INT", "VISION"}:
                    minimum = spec.minimum
                    maximum = spec.maximum
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, int)
                        or (minimum is not None and value < minimum)
                        or (maximum is not None and value > maximum)
                    ):
                        raise RunLifecycleError("PROFILE_INVALID_VALUE")
                elif spec.value_type == "ENUM":
                    allowed = {item[0] for item in spec.options}
                    if not isinstance(value, str) or value not in allowed:
                        raise RunLifecycleError("PROFILE_INVALID_VALUE")
                elif (
                    not isinstance(value, str)
                    or not value.strip()
                    or len(value.strip()) > 32
                ):
                    raise RunLifecycleError("PROFILE_INVALID_VALUE")
            normalized[key] = {
                "state": state,
                "source": "USER_FORM",
                "value": value,
            }
        return normalized

    async def CancelRun(self, command: CancelRunCommand) -> RunReceipt:
        scope_key = f"run:{command.run_id}"
        request_hash = self._request_hash(
            {
                "run_id": str(command.run_id),
                "operation": "CANCEL_RUN",
            }
        )
        receipt_lock = f"{command.principal_id}:CANCEL_RUN:{scope_key}:{command.idempotency_key}"

        conn = await self._connect()
        try:
            async with conn.transaction():
                await self._raise_if_principal_unavailable(
                    conn,
                    command.principal_id,
                )
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (receipt_lock,),
                )
                replay = await self._find_receipt(
                    conn,
                    principal_id=command.principal_id,
                    operation="CANCEL_RUN",
                    scope_key=scope_key,
                    idempotency_key=command.idempotency_key,
                )
                if replay is not None:
                    if replay["request_hash"] != request_hash:
                        raise RunLifecycleError("IDEMPOTENCY_CONFLICT")
                    return self._receipt_from_response(replay["response"], replayed=True)

                row = await (
                    await conn.execute(
                        """
                        SELECT run_id, session_id, task_kind, state, stage,
                               state_version,
                               cancel_requested_at
                        FROM run
                        WHERE run_id = %s AND principal_id = %s
                        FOR UPDATE
                        """,
                        (command.run_id, command.principal_id),
                    )
                ).fetchone()
                if row is None:
                    raise RunLifecycleError("RUN_NOT_FOUND")

                if row["state"] in {
                    "EXPIRED",
                    "BLOCKED",
                    "SUCCEEDED",
                    "FAILED",
                    "CANCELLED",
                }:
                    receipt = RunReceipt(
                        accepted=False,
                        reason="RUN_ALREADY_TERMINAL",
                        run_id=row["run_id"],
                        session_id=row["session_id"],
                        state=row["state"],
                        stage=row["stage"],
                        state_version=row["state_version"],
                        first_event_seq=0,
                    )
                    await self._save_receipt(
                        conn,
                        principal_id=command.principal_id,
                        operation="CANCEL_RUN",
                        scope_key=scope_key,
                        idempotency_key=command.idempotency_key,
                        request_hash=request_hash,
                        receipt=receipt,
                        target_run_id=command.run_id,
                    )
                    return receipt

                if row["state"] == "RUNNING":
                    next_version = row["state_version"] + 1
                    next_seq = await self._next_event_seq(conn, command.run_id)
                    requested_at = row["cancel_requested_at"] or self._clock()
                    updated = await (
                        await conn.execute(
                            """
                            UPDATE run
                            SET cancel_requested_at = COALESCE(cancel_requested_at, %s),
                                state_version = %s,
                                updated_at = NOW()
                            WHERE run_id = %s
                              AND principal_id = %s
                              AND state = 'RUNNING'
                              AND state_version = %s
                            RETURNING run_id, session_id, state, stage, state_version
                            """,
                            (
                                requested_at,
                                next_version,
                                command.run_id,
                                command.principal_id,
                                row["state_version"],
                            ),
                        )
                    ).fetchone()
                    if updated is None:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    await conn.execute(
                        """
                        INSERT INTO run_event (
                            run_id, event_seq, event_type, stage, state_version,
                            payload_version, payload
                        )
                        VALUES (%s, %s, 'PROGRESS', %s, %s, 1, %s)
                        """,
                        (
                            command.run_id,
                            next_seq,
                            updated["stage"],
                            updated["state_version"],
                            Jsonb(
                                {
                                    "cancel_requested_at": requested_at.isoformat(),
                                    "state": "RUNNING",
                                }
                            ),
                        ),
                    )
                    receipt = RunReceipt(
                        accepted=True,
                        reason=None,
                        run_id=updated["run_id"],
                        session_id=updated["session_id"],
                        state=updated["state"],
                        stage=updated["stage"],
                        state_version=updated["state_version"],
                        first_event_seq=next_seq,
                    )
                    await self._save_receipt(
                        conn,
                        principal_id=command.principal_id,
                        operation="CANCEL_RUN",
                        scope_key=scope_key,
                        idempotency_key=command.idempotency_key,
                        request_hash=request_hash,
                        receipt=receipt,
                        target_run_id=command.run_id,
                    )
                    return receipt

                if row["state"] == "WAITING_HITL":
                    next_version = row["state_version"] + 1
                    await conn.execute(
                        """
                        UPDATE run_interrupt
                        SET state = 'CANCELLED'
                        WHERE run_id = %s AND state = 'OPEN'
                        """,
                        (command.run_id,),
                    )
                    updated = await (
                        await conn.execute(
                            """
                            UPDATE run
                            SET state = 'CANCELLED',
                                terminal_reason = 'CANCELLED_BY_USER',
                                state_version = %s,
                                updated_at = NOW()
                            WHERE run_id = %s
                              AND principal_id = %s
                              AND state = 'WAITING_HITL'
                              AND state_version = %s
                            RETURNING run_id, session_id, state, stage, state_version
                            """,
                            (
                                next_version,
                                command.run_id,
                                command.principal_id,
                                row["state_version"],
                            ),
                        )
                    ).fetchone()
                    if updated is None:
                        raise RunLifecycleError("RUN_STATE_CONFLICT")
                    next_seq = await self._next_event_seq(conn, command.run_id)
                    await conn.execute(
                        """
                        INSERT INTO run_event (
                            run_id, event_seq, event_type, stage, state_version,
                            payload_version, payload
                        )
                        VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                        """,
                        (
                            command.run_id,
                            next_seq,
                            updated["stage"],
                            updated["state_version"],
                            Jsonb(
                                {
                                    "from_state": "WAITING_HITL",
                                    "to_state": "CANCELLED",
                                }
                            ),
                        ),
                    )
                    receipt = RunReceipt(
                        accepted=True,
                        reason=None,
                        run_id=updated["run_id"],
                        session_id=updated["session_id"],
                        state=updated["state"],
                        stage=updated["stage"],
                        state_version=updated["state_version"],
                        first_event_seq=next_seq,
                    )
                    await self._save_receipt(
                        conn,
                        principal_id=command.principal_id,
                        operation="CANCEL_RUN",
                        scope_key=scope_key,
                        idempotency_key=command.idempotency_key,
                        request_hash=request_hash,
                        receipt=receipt,
                        target_run_id=command.run_id,
                    )
                    self._record_run_terminal_observation(
                        row,
                        state="CANCELLED",
                        terminal_reason="CANCELLED_BY_USER",
                    )
                    return receipt

                if row["state"] != "QUEUED":
                    raise RunLifecycleError("RUN_STATE_CONFLICT")

                next_version = row["state_version"] + 1
                updated = await (
                    await conn.execute(
                        """
                        UPDATE run
                        SET state = 'CANCELLED',
                            terminal_reason = 'CANCELLED_BY_USER',
                            state_version = %s,
                            updated_at = NOW()
                        WHERE run_id = %s
                          AND principal_id = %s
                          AND state = 'QUEUED'
                          AND state_version = %s
                        RETURNING run_id, session_id, state, stage, state_version
                        """,
                        (
                            next_version,
                            command.run_id,
                            command.principal_id,
                            row["state_version"],
                        ),
                    )
                ).fetchone()
                if updated is None:
                    raise RunLifecycleError("RUN_STATE_CONFLICT")

                next_seq = await self._next_event_seq(conn, command.run_id)
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type, stage, state_version,
                        payload_version, payload
                    )
                    VALUES (%s, %s, 'STATE_CHANGED', %s, %s, 1, %s)
                    """,
                    (
                        command.run_id,
                        next_seq,
                        updated["stage"],
                        updated["state_version"],
                        Jsonb({"from_state": "QUEUED", "to_state": "CANCELLED"}),
                    ),
                )
                receipt = RunReceipt(
                    accepted=True,
                    reason=None,
                    run_id=updated["run_id"],
                    session_id=updated["session_id"],
                    state=updated["state"],
                    stage=updated["stage"],
                    state_version=updated["state_version"],
                    first_event_seq=next_seq,
                )
                await self._save_receipt(
                    conn,
                    principal_id=command.principal_id,
                    operation="CANCEL_RUN",
                    scope_key=scope_key,
                    idempotency_key=command.idempotency_key,
                    request_hash=request_hash,
                    receipt=receipt,
                    target_run_id=command.run_id,
                )
                self._record_run_terminal_observation(
                    row,
                    state="CANCELLED",
                    terminal_reason="CANCELLED_BY_USER",
                )
                return receipt
        finally:
            await conn.close()

    async def WatchRun(
        self,
        *,
        principal_id: str,
        run_id: UUID,
        after_event_seq: int,
        poll_interval: float = 0.25,
    ) -> AsyncIterator[RunEvent]:
        conn = await self._connect(autocommit=True)
        try:
            await self._raise_if_principal_unavailable(conn, principal_id)
            owned = await (
                await conn.execute(
                    "SELECT 1 FROM run WHERE run_id = %s AND principal_id = %s",
                    (run_id, principal_id),
                )
            ).fetchone()
            if owned is None:
                raise RunLifecycleError("RUN_NOT_FOUND")

            expired = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM run_event
                    WHERE run_id = %s
                      AND event_seq > %s
                      AND occurred_at < NOW() - INTERVAL '7 days'
                    LIMIT 1
                    """,
                    (run_id, after_event_seq),
                )
            ).fetchone()
            if expired is not None:
                raise RunLifecycleError("EVENT_CURSOR_EXPIRED")

            cursor = after_event_seq
            while True:
                rows = await (
                    await conn.execute(
                        """
                        SELECT run_id, event_seq, event_type, stage, state_version,
                               occurred_at, payload_version, payload
                        FROM run_event
                        WHERE run_id = %s AND event_seq > %s
                        ORDER BY event_seq
                        """,
                        (run_id, cursor),
                    )
                ).fetchall()
                if rows:
                    for row in rows:
                        cursor = row["event_seq"]
                        yield RunEvent(
                            run_id=row["run_id"],
                            event_seq=row["event_seq"],
                            type=row["event_type"],
                            stage=row["stage"],
                            state_version=row["state_version"],
                            occurred_at=row["occurred_at"],
                            payload_version=row["payload_version"],
                            payload=row["payload"],
                        )
                    continue
                await asyncio.sleep(poll_interval)
        finally:
            await conn.close()

    async def _scope_data_revision_set_id(
        self,
        conn: psycopg.AsyncConnection,
        *,
        province: str,
        application_year: Any,
        category: str,
        batch: str,
    ) -> str:
        province = str(province or "").strip()
        category = str(category or "").strip()
        batch = str(batch or "").strip()
        try:
            year = int(application_year)
        except (TypeError, ValueError):
            return ""
        if not province or not category or not batch or year <= 0:
            return ""
        current = await (
            await conn.execute(
                """
                SELECT revision_id
                FROM admission_data_current_revision
                WHERE province = %s
                  AND application_year = %s
                  AND category = %s
                  AND batch = %s
                """,
                (province, year, category, batch),
            )
        ).fetchone()
        if current is None:
            return ""
        revision_set = await (
            await conn.execute(
                """
                SELECT admission_data_province_revision_set_id(
                    %s, %s
                ) AS revision_set_id
                """,
                (province, year),
            )
        ).fetchone()
        return str(revision_set["revision_set_id"] or "") if revision_set else ""

    @staticmethod
    def _validate_policy_qa_input(policy: PolicyQaInput) -> None:
        query_text = policy.query_text.strip()
        if not query_text:
            raise RunLifecycleError("RETRIEVAL_QUERY_REQUIRED")
        if len(query_text) > 500:
            raise RunLifecycleError("READONLY_QUERY_INVALID")
        if policy.document_types and (
            tuple(policy.document_types) != ("charter",)
        ):
            raise RunLifecycleError(
                "READONLY_QUERY_INVALID",
                "document_types 仅支持 charter",
            )
        if any(
            not isinstance(school_id, str)
            or not school_id.strip()
            for school_id in policy.school_ids
        ):
            raise RunLifecycleError("RETRIEVAL_SCOPE_INVALID")
        raw_year = policy.application_year
        if raw_year not in (None, 0):
            if int(raw_year) <= 0:
                raise RunLifecycleError("RETRIEVAL_SCOPE_INVALID")

    async def _resolve_readonly_policy_query(
        self,
        conn: psycopg.AsyncConnection,
        *,
        command: SubmitRunCommand,
        session_id: UUID,
        release_id: str,
        policy_input: PolicyQaInput,
    ) -> ReadonlyInquiryResolution:
        if (
            policy_input.application_year not in (None, 0)
            and int(policy_input.application_year)
            != self._supported_application_year
        ):
            raise RunLifecycleError("APPLICATION_YEAR_UNSUPPORTED")
        if policy_input.province and (
            policy_input.province
            not in {"湖南"}
        ):
            raise RunLifecycleError(
                "RETRIEVAL_SCOPE_INVALID",
                "当前仅支持湖南政策适用域",
            )
        if (
            policy_input.category
            and policy_input.category
            not in {"物理类", "历史类", "不限"}
        ):
            raise RunLifecycleError(
                "RETRIEVAL_SCOPE_INVALID",
                "科类不受支持",
            )
        if policy_input.batch and policy_input.batch not in {
            "本科批",
            "不限",
        }:
            raise RunLifecycleError(
                "RETRIEVAL_SCOPE_INVALID",
                "批次不受支持",
            )
        context = await self._readonly_trusted_context(
            conn,
            principal_id=command.principal_id,
            session_id=session_id,
            release_id=release_id,
        )
        proposed = (
            dict(command.readonly_proposed_capabilities)
            if isinstance(
                command.readonly_proposed_capabilities,
                Mapping,
            )
            else {}
        )
        if command.parent_result_version is not None:
            candidate_resolution = (
                await self._readonly_parent_candidate_resolution(
                    conn,
                    principal_id=command.principal_id,
                    session_id=session_id,
                    parent_result_version=(
                        command.parent_result_version
                    ),
                    query_text=policy_input.query_text,
                    policy_only=True,
                    model_scope_proposal=proposed.get(
                        "policy_scope_proposal",
                        "",
                    ),
                )
            )
            context = replace(
                context,
                candidate_resolution=candidate_resolution,
            )
        context = replace(
            context,
            proposed_capabilities=proposed,
        )
        if policy_input.school_ids:
            defaults = dict(
                context.policy_scope_default_by_school
            )
            changed = False
            for school_id in policy_input.school_ids:
                school_id = str(school_id or "").strip()
                if (
                    school_id
                    and not context.policy_scope_options_by_school.get(
                        school_id
                    )
                    and school_id not in defaults
                ):
                    defaults[school_id] = ReadonlyScopeOption(
                        province="湖南",
                        category="不限",
                        batch="不限",
                        application_year=(
                            context.supported_application_year
                        ),
                    )
                    changed = True
            if changed:
                context = replace(
                    context,
                    policy_scope_default_by_school=defaults,
                )
        try:
            return ReadonlyInquiryResolver().resolve(
                command,
                context,
            )
        except ReadonlyInquiryError as exc:
            raise RunLifecycleError(exc.reason, str(exc)) from exc

    async def _resolve_readonly_explain_query(
        self,
        conn: psycopg.AsyncConnection,
        *,
        command: SubmitRunCommand,
        session_id: UUID,
        release_id: str,
    ) -> ReadonlyInquiryResolution:
        context = await self._readonly_trusted_context(
            conn,
            principal_id=command.principal_id,
            session_id=session_id,
            release_id=release_id,
        )
        proposed = (
            dict(command.readonly_proposed_capabilities)
            if isinstance(
                command.readonly_proposed_capabilities,
                Mapping,
            )
            else {}
        )
        candidate_resolution = {}
        if (
            command.parent_result_version is not None
            and (
                question_requires_policy_evidence(
                    command.user_message
                )
                or proposed.get("policy_required") is True
            )
        ):
            candidate_resolution = (
                await self._readonly_parent_candidate_resolution(
                    conn,
                    principal_id=command.principal_id,
                    session_id=session_id,
                    parent_result_version=(
                        command.parent_result_version
                    ),
                    query_text=command.user_message,
                    policy_only=False,
                    model_scope_proposal=proposed.get(
                        "policy_scope_proposal",
                        "",
                    ),
                )
            )
        context = replace(
            context,
            candidate_resolution=candidate_resolution,
            proposed_capabilities=proposed,
        )
        try:
            return ReadonlyInquiryResolver().resolve(
                command,
                context,
            )
        except ReadonlyInquiryError as exc:
            raise RunLifecycleError(exc.reason, str(exc)) from exc

    async def _readonly_parent_candidate_resolution(
        self,
        conn: psycopg.AsyncConnection,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
        query_text: str,
        policy_only: bool,
        model_scope_proposal: object = "",
    ) -> dict[str, Any]:
        explicit_candidate_context = (
            "专业组" in query_text
            or question_refers_to_previous_report_context(
                query_text
            )
        )
        parent = await (
            await conn.execute(
                """
                SELECT result.payload
                FROM run_result result
                JOIN run result_run
                  ON result_run.run_id = result.run_id
                WHERE result.result_version = %s
                  AND result_run.principal_id = %s
                  AND result_run.session_id = %s
                  AND result.result_kind = 'V1_FORMAL'
                LIMIT 1
                """,
                (
                    parent_result_version,
                    principal_id,
                    session_id,
                ),
            )
        ).fetchone()
        if parent is None:
            return {}
        conversation_context = (
            await self._report_explanation_conversation_context(
                conn,
                principal_id=principal_id,
                session_id=session_id,
                parent_result_version=parent_result_version,
                current_run_id=UUID(int=0),
                before=self._clock() + timedelta(seconds=1),
            )
        )
        previous = conversation_context.get(
            "previous_explanation"
        ) or {}
        previous_refs = tuple(
            item
            for item in previous.get("candidate_refs", ())
            if isinstance(item, str) and item
        )
        resolution = _resolve_candidate_question(
            query_text,
            dict(parent["payload"] or {}),
            previous_candidate_refs=previous_refs,
        )
        scope_decision = resolve_policy_scope_decision(
            query_text,
            model_proposal=model_scope_proposal,
        )
        if (
            scope_decision.final_kind
            == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
        ):
            return {
                "status": "NOT_REQUIRED",
                "school_id": resolution.school_id,
            }
        if (
            policy_only
            and not explicit_candidate_context
            and resolution.status
            in {"NOT_FOUND", "CONTEXT_UNRESOLVED"}
        ):
            return {"status": "NOT_REQUIRED"}
        return {
            "status": resolution.status,
            "candidate_ref": resolution.candidate_ref,
            "candidate_refs": list(resolution.candidate_refs),
            "candidate_labels": list(resolution.candidate_labels),
            "university_code": resolution.university_code,
            "school_id": resolution.school_id,
            "reason_code": resolution.reason_code,
        }

    async def _resolve_conversation_readonly(
        self,
        *,
        principal_id: str,
        session_id: UUID,
        profile: StructuredProfileInput,
        parent_result_version: UUID,
        message_text: str,
        proposed_capabilities: Mapping[str, Any] | None = None,
    ) -> ReadonlyInquiryResolution:
        parent_context = await self._parent_result_context(
            principal_id=principal_id,
            session_id=session_id,
            parent_result_version=parent_result_version,
        )
        if parent_context is None:
            raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
        release_id = parent_context[0]
        command = SubmitRunCommand(
            principal_id=principal_id,
            session_id=session_id,
            task_kind="EXPLAIN_RESULT",
            input=profile,
            idempotency_key="conversation-readonly-resolution",
            parent_result_version=parent_result_version,
            user_message=message_text,
            readonly_proposed_capabilities=(
                dict(proposed_capabilities)
                if proposed_capabilities
                else None
            ),
        )
        conn = await self._connect()
        try:
            return await self._resolve_readonly_explain_query(
                conn,
                command=command,
                session_id=session_id,
                release_id=release_id,
            )
        finally:
            await conn.close()

    async def _readonly_trusted_context(
        self,
        conn: psycopg.AsyncConnection,
        *,
        principal_id: str,
        session_id: UUID,
        release_id: str,
    ) -> TrustedReadonlyContext:
        policy_schools = await (
            await conn.execute(
                """
                SELECT DISTINCT
                       docs.school_id,
                       btrim(COALESCE(docs.issuer, '')) AS issuer
                FROM release_policy_doc mapping
                JOIN policy_doc docs
                  ON docs.id = mapping.doc_id
                WHERE mapping.release_id = %s
                  AND docs.school_id IS NOT NULL
                  AND btrim(docs.school_id) <> ''
                """,
                (release_id,),
            )
        ).fetchall()
        university_rows = await (
            await conn.execute(
                """
                SELECT school_id,
                       name,
                       COALESCE(enrollment_code, '') AS enrollment_code
                FROM university
                WHERE school_id IS NOT NULL
                  AND btrim(school_id) <> ''
                ORDER BY school_id
                """
            )
        ).fetchall()
        schools_by_id: dict[str, ReadonlySchool] = {}
        for row in university_rows:
            school_id = str(row["school_id"]).strip()
            name = str(row["name"] or "").strip()
            if not school_id or not name:
                continue
            schools_by_id[school_id] = ReadonlySchool(
                school_id=school_id,
                name=name,
                university_code=str(
                    row["enrollment_code"] or ""
                ).strip(),
            )
        for row in policy_schools:
            school_id = str(row["school_id"] or "").strip()
            issuer = str(row["issuer"] or "").strip()
            if (
                school_id
                and school_id not in schools_by_id
                and issuer
            ):
                schools_by_id[school_id] = ReadonlySchool(
                    school_id=school_id,
                    name=issuer,
                )

        applicability_rows = await (
            await conn.execute(
                """
                SELECT docs.school_id,
                       applicability.regions,
                       applicability.categories,
                       applicability.batches
                FROM release_policy_doc mapping
                JOIN policy_doc docs
                  ON docs.id = mapping.doc_id
                JOIN policy_applicability applicability
                  ON applicability.doc_id = docs.id
                WHERE mapping.release_id = %s
                  AND docs.school_id IS NOT NULL
                  AND btrim(docs.school_id) <> ''
                  AND docs.document_type = 'charter'
                  AND EXTRACT(
                          YEAR FROM applicability.valid_from
                      ) <= %s
                  AND (
                      applicability.valid_to IS NULL
                      OR EXTRACT(
                          YEAR FROM applicability.valid_to
                      ) >= %s
                  )
                """,
                (
                    release_id,
                    self._supported_application_year,
                    self._supported_application_year,
                ),
            )
        ).fetchall()
        supported_provinces = ("湖南",)
        supported_categories = ("物理类", "历史类", "不限")
        supported_batches = ("本科批", "不限")
        options_by_school: dict[
            str,
            tuple[ReadonlyScopeOption, ...],
        ] = {}
        for row in applicability_rows:
            school_id = str(row["school_id"] or "").strip()
            if not school_id:
                continue
            regions = set(row["regions"] or ())
            categories = set(row["categories"] or ())
            batches = set(row["batches"] or ())
            provinces = (
                supported_provinces
                if "全国" in regions
                else tuple(
                    item
                    for item in supported_provinces
                    if item in regions
                )
            )
            categories_allowed = (
                ("不限",)
                if "不限" in categories
                else tuple(
                    item
                    for item in supported_categories
                    if item != "不限" and item in categories
                )
            )
            batches_allowed = (
                ("不限",)
                if "不限" in batches
                else tuple(
                    item
                    for item in supported_batches
                    if item != "不限" and item in batches
                )
            )
            current = list(options_by_school.get(school_id, ()))
            seen = {
                (
                    item.province,
                    item.category,
                    item.batch,
                    item.application_year,
                )
                for item in current
            }
            for province in provinces:
                for category in categories_allowed:
                    for batch in batches_allowed:
                        key = (
                            province,
                            category,
                            batch,
                            self._supported_application_year,
                        )
                        if key in seen:
                            continue
                        seen.add(key)
                        current.append(
                            ReadonlyScopeOption(
                                province=province,
                                category=category,
                                batch=batch,
                                application_year=(
                                    self._supported_application_year
                                ),
                            )
                        )
            options_by_school[school_id] = tuple(current)

        defaults: dict[str, ReadonlyScopeOption] = {}
        for school_id in schools_by_id:
            if not options_by_school.get(school_id):
                defaults[school_id] = ReadonlyScopeOption(
                    province="湖南",
                    category="不限",
                    batch="不限",
                    application_year=self._supported_application_year,
                )
        return TrustedReadonlyContext(
            principal_id=principal_id,
            session_id=session_id,
            release_id=release_id,
            supported_application_year=(
                self._supported_application_year
            ),
            supported_provinces=supported_provinces,
            supported_categories=supported_categories,
            supported_batches=supported_batches,
            schools=tuple(schools_by_id.values()),
            policy_scope_options_by_school=options_by_school,
            policy_scope_default_by_school=defaults,
        )

    @staticmethod
    def _normalized_policy_qa_task_input(
        policy_input: PolicyQaInput,
        resolution: ReadonlyInquiryResolution,
    ) -> dict[str, Any]:
        scope = resolution.scope
        return {
            "query_text": policy_input.query_text.strip(),
            "province": str(scope.get("province") or ""),
            "application_year": (
                int(scope["application_year"])
                if scope.get("application_year")
                else None
            ),
            "category": str(scope.get("category") or ""),
            "batch": str(scope.get("batch") or ""),
            "school_ids": (
                (resolution.resolved_school_id,)
                if resolution.resolved_school_id
                else tuple(policy_input.school_ids)
            ),
            "document_types": (
                tuple(policy_input.document_types)
                or ("charter",)
            ),
            "mode": policy_input.mode or "hybrid",
        }

    @staticmethod
    def _policy_input_from_profile(
        profile: StructuredProfileInput,
        query_text: str,
    ) -> PolicyQaInput:
        return PolicyQaInput(
            query_text=query_text.strip(),
            province=profile.province.strip(),
            application_year=(
                profile.application_year
                if profile.application_year not in (None, 0)
                else None
            ),
            category=profile.category.strip(),
            batch=(profile.batch or "").strip(),
            school_ids=(),
            document_types=("charter",),
            mode="hybrid",
        )

    async def _store_readonly_clarification(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        session_id: UUID,
        release_id: str,
        resolution: ReadonlyInquiryResolution,
        user_message: str,
    ) -> None:
        clarification = resolution.clarification or {}
        question = self._readonly_clarification_question(clarification)
        interrupt_id = uuid4()
        now = self._clock()
        expires_at = now + timedelta(minutes=30)
        payload = {
            "schema_version": READONLY_INQUIRY_SCHEMA_VERSION,
            "resolver_version": READONLY_INQUIRY_RESOLVER_VERSION,
            **clarification,
            "clarification": clarification,
            "question": question,
            "release_id": release_id,
        }
        await conn.execute(
            """
            INSERT INTO run_interrupt (
                interrupt_id, run_id, kind, state, question_key,
                payload_version, payload, answer_schema_version,
                checkpoint_id, created_at, expires_at
            )
            VALUES (
                %s, %s, 'READONLY_INQUIRY_CLARIFY', 'OPEN', %s,
                1, %s, 1, 'readonly-inquiry-clarify', %s, %s
            )
            """,
            (
                interrupt_id,
                run_id,
                str(
                    clarification.get("question_key")
                    or "readonly-inquiry:clarify"
                ),
                Jsonb(payload),
                now,
                expires_at,
            ),
        )
        await conn.execute(
            """
            INSERT INTO run_event (
                run_id, event_seq, event_type, stage, state_version,
                payload_version, payload
            )
            VALUES (%s, 1, 'STATE_CHANGED', 'READONLY_INQUIRY_CLARIFY',
                    2, 1, %s)
            """,
            (
                run_id,
                Jsonb(
                    {
                        "from_state": None,
                        "to_state": "WAITING_HITL",
                        "reason_code": clarification.get("reason_code"),
                    }
                ),
            ),
        )
        await conn.execute(
            """
            INSERT INTO run_event (
                run_id, event_seq, event_type, stage, state_version,
                payload_version, payload
            )
            VALUES (%s, 2, 'INTERRUPT', 'READONLY_INQUIRY_CLARIFY',
                    2, 1, %s)
            """,
            (
                run_id,
                Jsonb(
                    {
                        "interrupt_id": str(interrupt_id),
                        "kind": "READONLY_INQUIRY_CLARIFY",
                        "state": "OPEN",
                        "question_key": str(
                            clarification.get("question_key")
                            or "readonly-inquiry:clarify"
                        ),
                        "payload_version": 1,
                        "payload": payload,
                        "created_at": now.isoformat(),
                        "expires_at": expires_at.isoformat(),
                    }
                ),
            ),
        )
        await self._store_messages(
            conn,
            session_id=session_id,
            run_id=run_id,
            messages=(
                ChatMessageInput(
                    client_message_id=(
                        f"server:{run_id}:{interrupt_id}:readonly"
                    ),
                    role="ASSISTANT",
                    kind="PROGRESS",
                    content=question,
                    metadata={
                        "interrupt_kind": (
                            "READONLY_INQUIRY_CLARIFY"
                        ),
                        "reason_code": str(
                            clarification.get("reason_code") or ""
                        ),
                    },
                ),
            ),
        )
        await conn.execute(
            "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
            (session_id,),
        )

    @staticmethod
    def _readonly_clarification_question(
        clarification: Mapping[str, Any],
    ) -> str:
        reason_code = str(
            clarification.get("reason_code") or ""
        )
        if reason_code == "READONLY_MULTI_SUBJECT_UNSUPPORTED":
            return "当前一次只支持查询一个学校的招生章程，请明确你要查询哪一所学校。"
        if reason_code == "READONLY_SCHOOL_AMBIGUOUS":
            return "找到了多个同名学校，请选择你要查询的学校或补充院校代码。"
        if reason_code == "READONLY_CANDIDATE_AMBIGUOUS":
            return READONLY_CANDIDATE_AMBIGUOUS_COPY
        if reason_code == "READONLY_SCHOOL_NOT_FOUND":
            return "暂时无法确认你提到的学校，请补充学校全称或院校代码。"
        missing = [
            str(item)
            for item in clarification.get("missing_fields", ())
            if isinstance(item, str)
        ]
        labels = {
            "school": "学校",
            "application_year": "报考年份",
            "province": "高考省份",
            "category": "科类",
            "batch": "批次",
        }
        need = "、".join(
            labels.get(item, item) for item in missing
        )
        return (
            f"为了准确核对招生章程，请补充{need}。"
            if need
            else "请补充查询学校、报考年份或必要范围。"
        )

    async def _merge_readonly_clarification_answer(
        self,
        conn: psycopg.AsyncConnection,
        *,
        existing: PolicyQaInput,
        interrupt_payload: Mapping[str, Any],
        answer: NaturalLanguageAnswer | AnswerFields,
        release_id: str,
        session_id: UUID,
        principal_id: str,
    ) -> PolicyQaInput:
        context = await self._readonly_trusted_context(
            conn,
            principal_id=principal_id,
            session_id=session_id,
            release_id=release_id,
        )
        text = ""
        fields: Mapping[str, Any] = {}
        if isinstance(answer, NaturalLanguageAnswer):
            text = answer.text.strip()
        elif isinstance(answer, AnswerFields):
            fields = answer.fields

        def field_value(key: str) -> Any:
            raw = fields.get(key)
            if isinstance(raw, Mapping):
                return raw.get("value")
            return raw

        option_labels: list[str] = []
        raw_options = interrupt_payload.get("options")
        if isinstance(raw_options, Sequence) and not isinstance(
            raw_options,
            (str, bytes, bytearray),
        ):
            for raw in raw_options:
                if not isinstance(raw, Mapping):
                    continue
                option_id = str(raw.get("option_id") or "").strip()
                label = str(raw.get("label") or "").strip()
                if not label:
                    continue
                if (
                    option_id
                    and (
                        text == option_id
                        or option_id in text
                    )
                ) or label in text:
                    option_labels.append(label)
        parse_text = " ".join((text, *option_labels)).strip()

        school_ids: tuple[str, ...] = tuple(existing.school_ids)
        raw_school_ids = field_value("school_ids")
        if isinstance(raw_school_ids, (list, tuple)):
            candidates = tuple(
                str(item).strip()
                for item in raw_school_ids
                if str(item).strip()
            )
            if candidates:
                school_ids = candidates
        raw_school_id = str(
            field_value("school_id")
            or field_value("school")
            or ""
        ).strip()
        if len(school_ids) != 1 and raw_school_id:
            by_id = [
                school.school_id
                for school in context.schools
                if school.school_id == raw_school_id
            ]
            if by_id:
                school_ids = (by_id[0],)
            else:
                matched_ids = {
                    school.school_id
                    for school in context.schools
                    if (
                        school.name in raw_school_id
                        or raw_school_id in school.name
                        or any(
                            alias in raw_school_id
                            for alias in school.aliases
                        )
                    )
                }
                if len(matched_ids) == 1:
                    school_ids = (next(iter(matched_ids)),)
        if len(school_ids) != 1 and parse_text:
            matched_ids = {
                school.school_id
                for school in context.schools
                if (
                    school.school_id in parse_text
                    or school.name in parse_text
                    or any(
                        alias and alias in parse_text
                        for alias in school.aliases
                    )
                )
            }
            if len(matched_ids) == 1:
                school_ids = (next(iter(matched_ids)),)

        application_year = existing.application_year
        raw_year = field_value("application_year")
        if raw_year not in (None, "", 0):
            try:
                application_year = int(raw_year)
            except (TypeError, ValueError) as exc:
                raise RunLifecycleError(
                    "READONLY_QUERY_INVALID"
                ) from exc
        elif parse_text:
            years = {
                int(match)
                for match in re.findall(
                    r"(?<!\d)((?:19|20)\d{2})(?!\d)",
                    parse_text,
                )
            }
            if len(years) == 1:
                application_year = next(iter(years))

        province = existing.province
        category = existing.category
        batch = existing.batch
        for option_label in option_labels:
            parts = [
                item.strip()
                for item in option_label.split("·")
            ]
            if len(parts) == 3:
                province = province or parts[0]
                category = category or parts[1]
                batch = batch or parts[2]
        for field_name, supported in (
            ("province", ("湖南",)),
            ("category", ("物理类", "历史类", "不限")),
            ("batch", ("本科批", "不限")),
        ):
            raw_value = str(field_value(field_name) or "").strip()
            if raw_value in supported:
                if field_name == "province":
                    province = raw_value
                elif field_name == "category":
                    category = raw_value
                else:
                    batch = raw_value
                continue
            if parse_text:
                hit = next(
                    (
                        item
                        for item in supported
                        if item in parse_text
                    ),
                    "",
                )
                if hit:
                    if field_name == "province":
                        province = province or hit
                    elif field_name == "category":
                        category = category or hit
                    else:
                        batch = batch or hit

        return replace(
            existing,
            province=province,
            application_year=application_year,
            category=category,
            batch=batch,
            school_ids=school_ids,
        )

    async def _merge_explain_candidate_clarification(
        self,
        conn: psycopg.AsyncConnection,
        *,
        parent_result_version: UUID | None,
        interrupt_payload: Mapping[str, Any],
        answer: NaturalLanguageAnswer | AnswerFields,
        principal_id: str,
        session_id: UUID,
    ) -> tuple[str, str]:
        if parent_result_version is None:
            raise RunLifecycleError("PARENT_RESULT_REQUIRED")
        if isinstance(answer, NaturalLanguageAnswer):
            text = answer.text.strip()
        else:
            text = " ".join(
                str(
                    raw.get("value")
                    if isinstance(raw, Mapping)
                    else raw
                ).strip()
                for raw in answer.fields.values()
                if (
                    raw is not None
                    and str(
                        raw.get("value")
                        if isinstance(raw, Mapping)
                        else raw
                    ).strip()
                )
            ).strip()
        if not text:
            raise RunLifecycleError("READONLY_QUERY_INVALID")

        raw_options = interrupt_payload.get("options")
        if isinstance(raw_options, Sequence) and not isinstance(
            raw_options,
            (str, bytes, bytearray),
        ):
            for raw in raw_options:
                if not isinstance(raw, Mapping):
                    continue
                option_id = str(
                    raw.get("option_id") or ""
                ).strip()
                label = str(raw.get("label") or "").strip()
                if option_id and label and option_id in text:
                    text = text.replace(option_id, label)

        parent = await (
            await conn.execute(
                """
                SELECT result.payload
                FROM run_result result
                JOIN run result_run
                  ON result_run.run_id = result.run_id
                WHERE result.result_version = %s
                  AND result_run.principal_id = %s
                  AND result_run.session_id = %s
                  AND result.result_kind = 'V1_FORMAL'
                LIMIT 1
                """,
                (
                    parent_result_version,
                    principal_id,
                    session_id,
                ),
            )
        ).fetchone()
        if parent is None:
            raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
        resolution = _resolve_candidate_question(
            text,
            dict(parent["payload"] or {}),
        )
        if resolution.status != "RESOLVED":
            raise RunLifecycleError(
                "READONLY_CANDIDATE_AMBIGUOUS",
                READONLY_CANDIDATE_AMBIGUOUS_COPY,
            )
        return resolution.candidate_ref, resolution.school_id

    async def _ensure_run_handoff(
        self,
        conn: psycopg.AsyncConnection,
        *,
        source_run_id: UUID,
        principal_id: str,
        session_id: UUID,
        handoff_kind: str,
        intent_text: str,
        expires_at: datetime,
    ) -> tuple[UUID, datetime]:
        handoff_id = uuid4()
        inserted = await (
            await conn.execute(
                """
                INSERT INTO run_handoff (
                    handoff_id, source_run_id, principal_id,
                    session_id, handoff_kind, intent_text,
                    status, expires_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    'OPEN', %s
                )
                ON CONFLICT DO NOTHING
                RETURNING handoff_id, expires_at
                """,
                (
                    handoff_id,
                    source_run_id,
                    principal_id,
                    session_id,
                    handoff_kind,
                    intent_text,
                    expires_at,
                ),
            )
        ).fetchone()
        if inserted is not None:
            return inserted["handoff_id"], inserted["expires_at"]
        existing = await (
            await conn.execute(
                """
                SELECT handoff_id, expires_at
                FROM run_handoff
                WHERE source_run_id = %s
                  AND handoff_kind = %s
                  AND status = 'OPEN'
                LIMIT 1
                """,
                (source_run_id, handoff_kind),
            )
        ).fetchone()
        if existing is None:
            raise RunLifecycleError("READONLY_HANDOFF_CREATE_FAILED")
        return existing["handoff_id"], existing["expires_at"]

    @staticmethod
    def _sanitize_suggested_actions(
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        actions = [
            {
                key: value
                for key, value in item.items()
                if key not in {"handoff_id", "expires_at"}
            }
            for item in payload.get("suggested_actions", ())
            if isinstance(item, Mapping)
            and str(item.get("kind") or "")
            != "HANDOFF_REVISE_PLAN"
        ]
        return {
            **dict(payload),
            "suggested_actions": actions,
        }

    @staticmethod
    def _with_handoff_action(
        payload: Mapping[str, Any],
        *,
        handoff_id: UUID,
        expires_at: datetime,
    ) -> dict[str, Any]:
        sanitized = RunLifecycle._sanitize_suggested_actions(payload)
        actions = [
            dict(item)
            for item in sanitized.get("suggested_actions", ())
            if str(item.get("kind") or "") != "REVISE_PLAN"
        ]
        actions.append({
            "kind": "HANDOFF_REVISE_PLAN",
            "label": "确认调整方案",
            "message_text": "",
            "handoff_id": str(handoff_id),
            "expires_at": expires_at.isoformat(),
        })
        return {
            **sanitized,
            "suggested_actions": actions,
        }

    @staticmethod
    def _with_eligibility_guidance_answer(
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        sanitized = RunLifecycle._sanitize_suggested_actions(payload)
        guidance = (
            "个人报考资格不能在报告解释中直接判断，"
            "也不能代替资格结论；请在正式方案中按当前高考"
            "年份对应的招生规则核验。"
        )
        return {
            **sanitized,
            "answer": guidance,
            "blocks": [{
                "kind": "REPORT_EXPLANATION",
                "text": guidance,
                "fact_refs": [],
                "evidence_ids": [],
            }],
            "fact_refs": [],
            "citations": [],
            "limitations": [],
            "suggested_followups": [],
            "suggested_actions": [],
        }

    @staticmethod
    def _with_eligibility_guidance_action(
        payload: Mapping[str, Any],
        *,
        resolution: ReadonlyInquiryResolution | None = None,
        target_row: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        sanitized = RunLifecycle._sanitize_suggested_actions(payload)
        actions = [
            dict(item)
            for item in sanitized.get("suggested_actions", ())
            if str(item.get("kind") or "")
            != "HANDOFF_ELIGIBILITY_CHECK"
        ]
        if target_row is not None:
            has_result = bool(
                target_row.get("qualification_status")
            )
            actions.append({
                "kind": "HANDOFF_ELIGIBILITY_CHECK",
                "label": (
                    "查看该专业组资格核验"
                    if has_result
                    else "生成正式报告并核验资格"
                ),
                "message_text": "",
                "action_target": (
                    "OPEN_QUALIFICATION"
                    if has_result
                    else "START_FORMAL_REPORT"
                ),
                "target_university_code": str(
                    target_row.get("university_code") or ""
                ).strip(),
                "target_university_name": str(
                    target_row.get("university_name") or ""
                ).strip(),
                "target_major_group": str(
                    target_row.get("major_group") or ""
                ).strip(),
                "target_school_id": str(
                    target_row.get("school_id") or ""
                ).strip(),
            })
            return {
                **sanitized,
                "suggested_actions": actions,
            }
        if resolution is not None:
            actions.append({
                "kind": "HANDOFF_ELIGIBILITY_CHECK",
                "label": "生成正式报告并核验资格",
                "message_text": "",
                "action_target": "START_FORMAL_REPORT",
                "target_university_code": (
                    resolution.resolved_university_code
                ),
                "target_university_name": (
                    resolution.resolved_university_name
                ),
                "target_major_group": (
                    resolution.resolved_major_group
                ),
                "target_school_id": (
                    resolution.resolved_school_id
                ),
            })
            return {
                **sanitized,
                "suggested_actions": actions,
            }
        actions.append({
            "kind": "HANDOFF_ELIGIBILITY_CHECK",
            "label": "生成正式报告并核验资格",
            "message_text": "",
            "action_target": "START_FORMAL_REPORT",
        })
        return {
            **sanitized,
            "suggested_actions": actions,
        }

    @staticmethod
    def _disposition_target_from_resolution(
        resolution: ReadonlyInquiryResolution | None,
    ) -> dict[str, str] | None:
        if resolution is None:
            return None
        target = {
            "university_code": (
                resolution.resolved_university_code
            ),
            "university_name": (
                resolution.resolved_university_name
            ),
            "major_group": resolution.resolved_major_group,
            "school_id": resolution.resolved_school_id,
        }
        if target["major_group"] and (
            target["university_code"]
            or target["university_name"]
            or target["school_id"]
        ):
            return target
        return None

    @staticmethod
    def _disposition_for_guidance(
        dispositions: Sequence[Mapping[str, Any]] | None,
        *,
        resolved_candidate_ref: str,
        question: str,
    ) -> Mapping[str, Any] | None:
        if not isinstance(dispositions, Sequence):
            return None
        if resolved_candidate_ref:
            for row in dispositions:
                if (
                    isinstance(row, Mapping)
                    and str(row.get("candidate_ref") or "")
                    == resolved_candidate_ref
                ):
                    return row
        resolved = resolve_disposition_question(
            question,
            dispositions,
        )
        if (
            resolved is not None
            and resolved.get("status") == "RESOLVED"
        ):
            rows = resolved.get("rows") or ()
            if rows:
                return rows[0]
        return None

    @staticmethod
    def _direct_disposition_explanation(
        projection: Mapping[str, Any],
        *,
        result_version: UUID,
        parent_result_version: UUID,
        effective_mode: str,
    ) -> dict[str, Any]:
        return {
            **dict(projection),
            "result_version": str(result_version),
            "result_kind": "EXPLAIN_RESULT",
            "parent_result_version": str(
                parent_result_version
            ),
            "effective_mode": effective_mode,
            "schema_version": (
                READONLY_INQUIRY_ANSWER_SCHEMA_VERSION
            ),
        }

    @staticmethod
    def _with_qualification_result_block(
        payload: Mapping[str, Any],
        target_row: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        if target_row is None:
            return dict(payload)
        status = qualification_status_label(
            target_row.get("qualification_status")
        )
        label = (
            f"{str(target_row.get('university_name') or '').strip()} "
            f"{str(target_row.get('major_group') or '').strip()}专业组"
        ).strip()
        text = (
            f"{label}的资格核验结果：{status}。"
            "仅按当前填写信息核验，最终以学校和招生考试机构审核为准。"
        )
        blocks = [
            dict(item)
            for item in payload.get("blocks", ())
            if isinstance(item, Mapping)
        ]
        if not any(
            str(item.get("kind") or "") == "STRUCTURED_FACT"
            and text in str(item.get("text") or "")
            for item in blocks
        ):
            blocks.append({
                "kind": "STRUCTURED_FACT",
                "text": text,
                "fact_refs": [],
                "evidence_ids": [],
            })
        answer = str(payload.get("answer") or "").strip()
        if text not in answer:
            answer = f"{answer}\n{text}".strip()
        return {
            **dict(payload),
            "blocks": blocks,
            "answer": answer,
        }

    async def _ensure_run_admission_revision(
        self,
        conn: psycopg.AsyncConnection,
        row: dict[str, Any],
        *,
        fields: dict[str, Any],
    ) -> str:
        def value(key: str) -> Any:
            item = fields.get(key) or {}
            return item.get("value") if isinstance(item, dict) else item

        current = await self._scope_data_revision_set_id(
            conn,
            province=str(value("province") or ""),
            application_year=value("application_year"),
            category=str(value("category") or ""),
            batch=str(value("batch") or ""),
        )
        if not current:
            raise RunLifecycleError(
                "RELEASE_SCOPE_UNAVAILABLE",
                "当前没有可用的招生数据范围",
            )
        stored = str(row.get("data_revision_set_id") or "")
        if stored and stored != current:
            await self._mark_run_data_revision_stale(
                conn,
                run_id=row["run_id"],
                stored_revision_set_id=stored,
                current_revision_set_id=current,
            )
            raise RunLifecycleError(
                "ADMISSION_DATA_REVISION_CHANGED",
                "招生数据已更新，本次运行结果已失效，请重新发起。",
            )
        if not stored:
            await conn.execute(
                """
                UPDATE run
                SET data_revision_set_id = %s,
                    updated_at = NOW()
                WHERE run_id = %s
                  AND data_revision_set_id = ''
                """,
                (current, row["run_id"]),
            )
            row["data_revision_set_id"] = current
        return current

    async def _mark_run_data_revision_stale(
        self,
        conn: psycopg.AsyncConnection,
        *,
        run_id: UUID,
        stored_revision_set_id: str,
        current_revision_set_id: str,
    ) -> None:
        async with conn.transaction():
            updated = await (
                await conn.execute(
                    """
                    UPDATE run
                    SET state = 'STALE',
                        stage = 'DATA_REVISION_STALE',
                        terminal_reason = 'ADMISSION_DATA_REVISION_CHANGED',
                        state_version = state_version + 1,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        active_execution_started_at = NULL,
                        updated_at = NOW()
                    WHERE run_id = %s
                      AND state IN ('QUEUED', 'RUNNING', 'WAITING_HITL')
                    RETURNING task_kind, state_version
                    """,
                    (run_id,),
                )
            ).fetchone()
            if updated is not None:
                next_seq = await self._next_event_seq(conn, run_id)
                await conn.execute(
                    """
                    INSERT INTO run_event (
                        run_id, event_seq, event_type, stage, state_version,
                        payload_version, payload
                    ) VALUES (%s, %s, 'STATE_CHANGED',
                              'DATA_REVISION_STALE', %s, 1, %s)
                    """,
                    (
                        run_id,
                        next_seq,
                        updated["state_version"],
                        Jsonb(
                            {
                                "from_state": "RUNNING",
                                "to_state": "STALE",
                                "reason": (
                                    "ADMISSION_DATA_REVISION_CHANGED"
                                ),
                                "stored_data_revision_set_id": (
                                    stored_revision_set_id
                                ),
                                "current_data_revision_set_id": (
                                    current_revision_set_id
                                ),
                            }
                        ),
                    ),
                )
                await conn.execute(
                    """
                    INSERT INTO run_result_state_event (
                        result_version, status, reason
                    )
                    SELECT result_version, 'STALE',
                           'ADMISSION_DATA_REVISION_CHANGED'
                    FROM run_result
                    WHERE run_id = %s
                      AND COALESCE((
                          SELECT event.status
                          FROM run_result_state_event event
                          WHERE event.result_version =
                                run_result.result_version
                          ORDER BY event.event_id DESC
                          LIMIT 1
                      ), 'ACTIVE') <> 'STALE'
                    """,
                    (run_id,),
                )
        if updated is not None:
            self._record_run_terminal_observation(
                updated,
                state="STALE",
                terminal_reason=(
                    "ADMISSION_DATA_REVISION_CHANGED"
                ),
            )

    async def _select_active_release(
        self,
        conn: psycopg.AsyncConnection,
        *,
        scope_input: PolicyQaInput | StructuredProfileInput | None = None,
    ) -> str:
        if self._evaluation_staging_release_id:
            row = await (
                await conn.execute(
                    """
                    SELECT release_id
                    FROM release
                    WHERE release_id = %s
                      AND status = 'STAGING'
                      AND revoked_at IS NULL
                    """,
                    (self._evaluation_staging_release_id,),
                )
            ).fetchone()
            if row is None:
                raise RunLifecycleError(
                    "RELEASE_UNAVAILABLE",
                    "评测目标 STAGING release 不存在或已撤销",
                )
            return str(row["release_id"])
        if self._historical_demo_release_id:
            return await select_historical_release(conn, self._historical_demo_release_id)
        province = ""
        category = ""
        batch = ""
        application_year: int | None = None
        if scope_input is not None:
            province = str(getattr(scope_input, "province", "") or "").strip()
            category = str(getattr(scope_input, "category", "") or "").strip()
            batch = str(getattr(scope_input, "batch", "") or "").strip() or "不限"
            raw_year = getattr(scope_input, "application_year", None)
            application_year = (
                int(raw_year) if raw_year not in (None, "") else None
            )
        scope_complete = bool(
            province and category and application_year is not None
        )
        if (
            scope_complete
            and application_year != self._supported_application_year
        ):
            raise RunLifecycleError(
                "APPLICATION_YEAR_UNSUPPORTED",
                f"当前系统仅支持 {self._supported_application_year} 年。",
            )
        if scope_complete:
            current_data = await (
                await conn.execute(
                    """
                    SELECT revision_id
                    FROM admission_data_current_revision
                    WHERE province = %s
                      AND application_year = %s
                      AND (%s = '不限' OR category = %s)
                      AND (%s = '不限' OR batch = %s)
                    LIMIT 1
                    """,
                    (
                        province,
                        application_year,
                        category,
                        category,
                        batch,
                        batch,
                    ),
                )
            ).fetchone()
            if current_data is None:
                any_active_release = await (
                    await conn.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM release
                            WHERE status = 'PUBLISHED'
                              AND revoked_at IS NULL
                        ) AS present
                        """
                    )
                ).fetchone()
                if not any_active_release or not any_active_release[
                    "present"
                ]:
                    raise RunLifecycleError("RELEASE_UNAVAILABLE")
                raise RunLifecycleError(
                    "RELEASE_SCOPE_UNAVAILABLE",
                    (
                        f"当前没有{province} {application_year}年"
                        f"{category} {batch}的有效招生数据"
                    ),
                )
        scope_params = (
            scope_complete,
            province,
            application_year,
            category,
            category,
            batch,
            batch,
        )
        row = await (
            await conn.execute(
                f"""
                SELECT r.release_id
                FROM release r
                WHERE r.release_id = COALESCE(
                    {RUNTIME_RELEASE_SWITCH_SELECTION_SQL},
                    (
                        SELECT fallback.release_id
                        FROM release fallback
                        WHERE fallback.status = 'PUBLISHED'
                          AND fallback.revoked_at IS NULL
                          AND (
                              %s = FALSE
                              OR EXISTS (
                                  SELECT 1
                                  FROM release_scope fallback_scope
                                  WHERE fallback_scope.release_id =
                                        fallback.release_id
                                    AND fallback_scope.province = %s
                                    AND fallback_scope.application_year = %s
                                    AND (
                                        %s = '不限'
                                        OR fallback_scope.category = %s
                                    )
                                    AND (
                                        %s = '不限'
                                        OR fallback_scope.batch = %s
                                    )
                              )
                          )
                        ORDER BY {RELEASE_FALLBACK_ORDER_SQL}
                        LIMIT 1
                    )
                )
                  AND r.status = 'PUBLISHED'
                  AND r.revoked_at IS NULL
                  AND (
                      %s = FALSE
                      OR EXISTS (
                          SELECT 1
                          FROM release_scope s
                          WHERE s.release_id = r.release_id
                            AND s.province = %s
                            AND s.application_year = %s
                            AND (
                                %s = '不限'
                                OR s.category = %s
                            )
                            AND (
                                %s = '不限'
                                OR s.batch = %s
                            )
                      )
                  )
                LIMIT 1
                FOR SHARE
                """,
                (*scope_params, *scope_params),
            )
        ).fetchone()
        if row is None:
            if scope_complete:
                existence = await (
                    await conn.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1
                            FROM release
                            WHERE status = 'PUBLISHED'
                              AND revoked_at IS NULL
                        )"""
                    )
                ).fetchone()
                if existence and existence["exists"]:
                    raise RunLifecycleError(
                        "RELEASE_SCOPE_UNAVAILABLE",
                        (
                            f"当前没有可用于{province} {application_year}年"
                            f"{category} {batch}的已发布数据版本"
                        ),
                    )
            raise RunLifecycleError("RELEASE_UNAVAILABLE")
        if isinstance(scope_input, PolicyQaInput) and (
            province
            or category
            or batch != "不限"
            or application_year is not None
        ):
            scope_exists = await (
                await conn.execute(
                    """
                    SELECT 1
                    FROM release_scope scope
                    WHERE scope.release_id = %s
                      AND (%s = '' OR scope.province = %s)
                      AND (
                          %s = 0
                          OR scope.application_year = %s
                      )
                      AND (
                          %s = ''
                          OR %s = '不限'
                          OR scope.category = %s
                      )
                      AND (
                          %s = '不限'
                          OR %s = '不限'
                          OR scope.batch = %s
                      )
                    LIMIT 1
                    """,
                    (
                        row["release_id"],
                        province,
                        province,
                        application_year or 0,
                        application_year or 0,
                        category,
                        category,
                        category,
                        batch,
                        batch,
                        batch,
                    ),
                )
            ).fetchone()
            if scope_exists is None:
                raise RunLifecycleError(
                    "RELEASE_SCOPE_UNAVAILABLE",
                    "当前没有可用于该政策查询范围的已发布数据版本",
                )
        return row["release_id"]

    async def _resolve_session(self, conn: psycopg.AsyncConnection, command: SubmitRunCommand) -> UUID:
        if command.session_id is not None:
            row = await (
                await conn.execute(
                    """
                    SELECT id, principal_id
                    FROM chat_session
                    WHERE id = %s
                    FOR SHARE
                    """,
                    (command.session_id,),
                )
            ).fetchone()
            if row is None or row["principal_id"] != command.principal_id:
                raise RunLifecycleError("RUN_FORBIDDEN")
            return row["id"]

        session_id = uuid4()
        await conn.execute(
            """
            INSERT INTO chat_session (id, user_id, principal_id, status, current_node)
            VALUES (%s, %s, %s, 'active', 'INTAKE')
            """,
            (session_id, command.principal_id, command.principal_id),
        )
        return session_id

    async def _validate_parent_result(
        self,
        conn: psycopg.AsyncConnection,
        *,
        principal_id: str,
        session_id: UUID,
        parent_result_version: UUID,
    ) -> None:
        row = await (
            await conn.execute(
                """
                SELECT r.run_id, r.session_id, r.principal_id,
                       rr.result_kind,
                       release.release_id AS release_id,
                       release.status AS release_status,
                       release.revoked_at AS release_revoked_at,
                       state.status AS result_state,
                       EXISTS (
                           SELECT 1
                           FROM run newer_run
                           JOIN run_result newer_result
                             ON newer_result.run_id = newer_run.run_id
                            AND newer_result.result_version =
                                newer_run.result_version
                           WHERE newer_run.session_id = r.session_id
                             AND newer_result.result_kind = 'V1_FORMAL'
                             AND newer_run.state = 'SUCCEEDED'
                             AND (
                                 newer_run.created_at,
                                 newer_run.run_id
                             ) > (
                                 r.created_at,
                                 r.run_id
                             )
                       ) AS superseded
                FROM run r
                JOIN run_result rr ON rr.run_id = r.run_id
                JOIN release release
                  ON release.release_id = rr.release_id
                LEFT JOIN LATERAL (
                    SELECT status
                    FROM run_result_state_event event
                    WHERE event.result_version = rr.result_version
                    ORDER BY event.event_id DESC
                    LIMIT 1
                ) state ON TRUE
                WHERE rr.result_version = %s
                """,
                (parent_result_version,),
            )
        ).fetchone()
        if row is None:
            raise RunLifecycleError("PARENT_RESULT_NOT_FOUND")
        if (
            row["principal_id"] != principal_id
            or row["session_id"] != session_id
        ):
            raise RunLifecycleError("PARENT_RESULT_FORBIDDEN")
        if row["result_kind"] != "V1_FORMAL":
            raise RunLifecycleError("PARENT_RESULT_INVALID")
        release_ready = (
            row["release_status"] == "PUBLISHED"
            or (
                row["release_status"] == "STAGING"
                and row["release_id"]
                == self._evaluation_staging_release_id
            )
        )
        if (
            not release_ready
            or row["release_revoked_at"] is not None
        ):
            raise RunLifecycleError("RELEASE_REVOKED")
        if (
            row["result_state"] not in (None, "ACTIVE")
            or bool(row["superseded"])
        ):
            raise RunLifecycleError("PARENT_RESULT_STALE")

    async def _store_messages(
        self,
        conn: psycopg.AsyncConnection,
        *,
        session_id: UUID,
        run_id: UUID | None,
        messages: tuple[ChatMessageInput, ...],
    ) -> None:
        for message in messages:
            client_message_id = message.client_message_id.strip()
            role = message.role.strip().upper()
            kind = message.kind.strip().upper() or "TEXT"
            content = message.content.strip()
            if (
                not client_message_id
                or len(client_message_id) > 200
                or role not in {"USER", "ASSISTANT", "SYSTEM"}
                or kind not in {"TEXT", "PROGRESS", "RESULT", "ERROR"}
                or not content
                or len(content) > 8000
            ):
                raise RunLifecycleError("CHAT_MESSAGE_INVALID")
            await conn.execute(
                """
                INSERT INTO chat_message (
                    message_id, session_id, run_id, client_message_id,
                    role, kind, content, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (session_id, client_message_id) DO NOTHING
                """,
                (
                    uuid4(),
                    session_id,
                    run_id,
                    client_message_id,
                    role,
                    kind,
                    content,
                    Jsonb(message.metadata or {}),
                ),
            )

    async def _update_session_for_run(
        self,
        conn: psycopg.AsyncConnection,
        *,
        session_id: UUID,
        command: SubmitRunCommand,
        run_id: UUID,
    ) -> None:
        title = None
        if isinstance(command.input, StructuredProfileInput):
            category = command.input.category.strip()
            score = command.input.score
            if category and score is not None:
                title = f"{category} {score} 分志愿方案"
        elif isinstance(command.input, PolicyQaInput):
            query_text = command.input.query_text.strip()
            if query_text:
                title = query_text[:40]
        await conn.execute(
            """
            UPDATE chat_session
            SET title = CASE
                    WHEN title IS NULL OR btrim(title) = ''
                    THEN COALESCE(%s, '新的志愿对话')
                    ELSE title
                END,
                current_node = 'INTAKE',
                updated_at = NOW()
            WHERE id = %s
            """,
            (title, session_id),
        )
        await conn.execute(
            "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
            (session_id,),
        )

    async def _find_receipt(
        self,
        conn: psycopg.AsyncConnection,
        *,
        principal_id: str,
        operation: str,
        scope_key: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        return await (
            await conn.execute(
                """
                SELECT request_hash, response
                FROM run_command_receipt
                WHERE principal_id = %s
                  AND operation = %s
                  AND scope_key = %s
                  AND idempotency_key = %s
                  AND expires_at > NOW()
                """,
                (principal_id, operation, scope_key, idempotency_key),
            )
        ).fetchone()

    async def _next_event_seq(self, conn: psycopg.AsyncConnection, run_id: UUID) -> int:
        row = await (
            await conn.execute(
                "SELECT COALESCE(MAX(event_seq), 0) + 1 AS next_seq FROM run_event WHERE run_id = %s",
                (run_id,),
            )
        ).fetchone()
        return row["next_seq"]

    async def _save_receipt(
        self,
        conn: psycopg.AsyncConnection,
        *,
        principal_id: str,
        operation: str,
        scope_key: str,
        idempotency_key: str,
        request_hash: str,
        receipt: RunReceipt,
        target_run_id: UUID,
    ) -> None:
        response = {
            "accepted": receipt.accepted,
            "reason": receipt.reason,
            "run_id": str(receipt.run_id) if receipt.run_id else None,
            "session_id": str(receipt.session_id),
            "state": receipt.state,
            "stage": receipt.stage,
            "state_version": receipt.state_version,
            "first_event_seq": receipt.first_event_seq,
            "replayed": False,
        }
        await conn.execute(
            """
            INSERT INTO run_command_receipt (
                receipt_id, principal_id, operation, scope_key, idempotency_key,
                request_hash, response, target_run_id, expires_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                uuid4(),
                principal_id,
                operation,
                scope_key,
                idempotency_key,
                request_hash,
                Jsonb(response),
                target_run_id,
                datetime.now(timezone.utc) + timedelta(days=7),
            ),
        )

    def _receipt_from_response(self, response: dict[str, Any], *, replayed: bool) -> RunReceipt:
        return RunReceipt(
            accepted=response["accepted"],
            reason=response["reason"],
            run_id=UUID(response["run_id"]) if response["run_id"] else None,
            session_id=UUID(response["session_id"]),
            state=response["state"],
            stage=response["stage"],
            state_version=response["state_version"],
            first_event_seq=response["first_event_seq"],
            replayed=replayed,
        )

    @staticmethod
    def _submit_request_payload(command: SubmitRunCommand) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "session_id": str(command.session_id) if command.session_id else None,
            "task_kind": command.task_kind,
            "input": asdict(command.input),
            "parent_result_version": (
                str(command.parent_result_version)
                if command.parent_result_version
                else None
            ),
            "messages": [asdict(message) for message in command.messages],
            "user_message": command.user_message,
        }
        if command.account_exam_context is not None:
            payload["account_exam_context"] = asdict(
                command.account_exam_context
            )
        pending_target = (
            RunLifecycle._pending_eligibility_target_payload(
                command.pending_eligibility_target
            )
        )
        if pending_target is not None:
            payload["pending_eligibility_target"] = pending_target
        if command.readonly_proposed_capabilities is not None:
            payload["readonly_proposed_capabilities"] = dict(
                command.readonly_proposed_capabilities
            )
        return payload

    @staticmethod
    def _pending_eligibility_target_payload(
        target: EligibilityCheckTarget | None,
    ) -> dict[str, str] | None:
        if target is None:
            return None
        university_code = str(
            target.university_code or ""
        ).strip()
        university_name = str(
            target.university_name or ""
        ).strip()
        major_group = str(target.major_group or "").strip()
        school_id = str(target.school_id or "").strip()
        if not major_group or not (
            university_code
            or university_name
            or school_id
        ):
            raise RunLifecycleError(
                "VALIDATION_FAILED",
                "待核验专业组身份不完整",
            )
        return {
            "university_code": university_code,
            "university_name": university_name,
            "major_group": major_group,
            "school_id": school_id,
        }

    @staticmethod
    def _request_hash(payload: dict[str, Any]) -> str:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
