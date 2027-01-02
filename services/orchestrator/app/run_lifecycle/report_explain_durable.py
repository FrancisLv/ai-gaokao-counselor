"""报告解释 Agent 的持久化图、工具账本与恢复入口。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
import json
from time import perf_counter, time_ns
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, StateGraph
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.run_lifecycle.agent_checkpoint import (
    FencedAgentCheckpointSaver,
)
from app.run_lifecycle.agent_execution import (
    AGENT_CALL_IN_PROGRESS,
    AGENT_CHECKPOINT_INCOMPATIBLE,
    AGENT_CHECKPOINT_MISSING,
    AGENT_GRAPH_REPORT_EXPLANATION,
    AGENT_GRAPH_VERSION_V1,
    AGENT_STATE_SCHEMA_VERSION,
    AgentCallInProgress,
    AgentExecutionError,
    AgentExecutionRecord,
    ToolOperationRequest,
    default_agent_tool_registry,
    validate_agent_execution_identity,
)
from app.run_lifecycle.agent_execution_store import (
    AgentExecutionRepository,
    RunLeaseFence,
    persist_agent_node_duration_samples,
)
from app.run_lifecycle.major_catalog import (
    MajorCatalog,
    MajorCatalogSnapshot,
    MajorCatalogUnavailable,
)
from app.run_lifecycle.models import ReportExplanationCitationView
from app.run_lifecycle.policy_answer_presenter import (
    DEFAULT_POLICY_ANSWER_PRESENTER,
    PolicyAnswerPresenter,
    PolicyAnswerRenderContext,
)
from app.run_lifecycle.policy_scope import POLICY_SCOPE_TARGETED_POLICY
from app.run_lifecycle import report_explain_agent as rea
from app.run_lifecycle.report_explain_contract import (
    ALLOWED_TOOL_NAMES,
    CANDIDATE_TOOL_NAME,
    EVIDENCE_DETAIL_TOOL_NAME,
    MAX_TOOL_CALLS,
    MAX_TOOL_ROUNDS,
    OVERVIEW_TOOL_NAME,
    POLICY_SEARCH_TOOL_NAME,
    report_explain_prompt_contract,
)
from app.observability import (
    emit_agent_tool_span,
    trace_agent_node,
)
from rag.policy_retrieval import sanitize_policy_search_query


_TOOL_RESULT_BUNDLE = "report_fact_bundle"
_TOOL_RESULT_POLICY = "policy_search_outcome"


class _DurableReportState(TypedDict, total=False):
    schema_version: str
    prepared: bool
    decision_rounds: int
    tool_calls_used: int
    seen_tool_calls: list[str]
    pending_calls: list[dict[str, Any]]
    previous_tool_calls: list[dict[str, Any]]
    fact_bundle: dict[str, Any] | None
    candidate_bundle_used: bool
    policy_search_attempted: bool
    policy_presearch_completed: bool
    policy_evidence_found: bool
    policy_retrieval_degraded: bool
    policy_failure_reason: str
    policy_limitations: list[str]
    tool_traces: list[dict[str, Any]]
    planner_failure_reason: str
    failure_reason: str
    result_payload: dict[str, Any] | None
    node_duration_samples: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class _LedgerToolResult:
    status: str
    error_code: str
    bundle: rea.ReportFactBundle | None = None
    policy: rea._PolicySearchOutcome | None = None


def encode_fact_bundle(
    bundle: rea.ReportFactBundle,
) -> dict[str, Any]:
    return {
        "facts": [
            {
                "fact_id": fact.fact_id,
                "text": fact.text,
                "evidence_ids": list(fact.evidence_ids),
                "candidate_refs": list(fact.candidate_refs),
            }
            for fact in bundle.facts
        ],
        "citations": [
            {
                "evidence_id": citation.evidence_id,
                "evidence_type": citation.evidence_type,
                "label": citation.label,
                "source_uri": citation.source_uri,
                "section_path": citation.section_path,
                "release_id": citation.release_id,
                "content_sha256": citation.content_sha256,
                "excerpt": citation.excerpt,
                "applicable_candidate_refs": list(
                    citation.applicable_candidate_refs
                ),
                "applicable_candidate_labels": list(
                    citation.applicable_candidate_labels
                ),
            }
            for citation in bundle.citations
        ],
        "forbidden_names": list(bundle.forbidden_names),
        "candidate_major_names": list(
            bundle.candidate_major_names
        ),
    }


def decode_fact_bundle(
    payload: Mapping[str, Any] | None,
) -> rea.ReportFactBundle | None:
    if not isinstance(payload, Mapping):
        return None
    facts: list[rea.ReportOverviewFact] = []
    for raw in payload.get("facts") or ():
        if not isinstance(raw, Mapping):
            continue
        facts.append(
            rea.ReportOverviewFact(
                fact_id=str(raw.get("fact_id") or ""),
                text=str(raw.get("text") or ""),
                evidence_ids=tuple(
                    str(item)
                    for item in raw.get("evidence_ids") or ()
                ),
                candidate_refs=tuple(
                    str(item)
                    for item in raw.get("candidate_refs") or ()
                ),
            )
        )
    citations: list[ReportExplanationCitationView] = []
    for raw in payload.get("citations") or ():
        if not isinstance(raw, Mapping):
            continue
        citations.append(
            ReportExplanationCitationView(
                evidence_id=str(
                    raw.get("evidence_id") or ""
                ),
                evidence_type=str(
                    raw.get("evidence_type") or ""
                ),
                label=str(raw.get("label") or ""),
                source_uri=str(raw.get("source_uri") or ""),
                section_path=str(
                    raw.get("section_path") or ""
                ),
                release_id=str(raw.get("release_id") or ""),
                content_sha256=str(
                    raw.get("content_sha256") or ""
                ),
                excerpt=str(raw.get("excerpt") or ""),
                applicable_candidate_refs=tuple(
                    str(item)
                    for item in (
                        raw.get("applicable_candidate_refs") or ()
                    )
                ),
                applicable_candidate_labels=tuple(
                    str(item)
                    for item in (
                        raw.get("applicable_candidate_labels")
                        or ()
                    )
                ),
            )
        )
    return rea.ReportFactBundle(
        facts=tuple(facts),
        citations=tuple(citations),
        forbidden_names=tuple(
            str(item)
            for item in payload.get("forbidden_names") or ()
        ),
        candidate_major_names=tuple(
            str(item)
            for item in (
                payload.get("candidate_major_names") or ()
            )
        ),
    )


def encode_tool_trace(
    trace: rea.ReportToolTrace,
) -> dict[str, Any]:
    return {
        "tool_name": trace.tool_name,
        "candidate_ref": trace.candidate_ref,
        "status": trace.status,
        "duration_ms": trace.duration_ms,
        "evidence_ids": list(trace.evidence_ids),
        "error_code": trace.error_code,
        "arguments": dict(trace.arguments),
        "step_no": trace.step_no,
        "decision_round": trace.decision_round,
        "action": trace.action,
        "actor": trace.actor,
        "query_origin": trace.query_origin,
        "recovery_of": trace.recovery_of,
    }


def decode_tool_trace(
    payload: Mapping[str, Any],
) -> rea.ReportToolTrace:
    arguments = payload.get("arguments")
    return rea.ReportToolTrace(
        tool_name=str(payload.get("tool_name") or ""),
        candidate_ref=str(
            payload.get("candidate_ref") or ""
        ),
        status=str(payload.get("status") or ""),
        duration_ms=int(payload.get("duration_ms") or 0),
        evidence_ids=tuple(
            str(item)
            for item in payload.get("evidence_ids") or ()
        ),
        error_code=str(payload.get("error_code") or ""),
        arguments=(
            dict(arguments)
            if isinstance(arguments, Mapping)
            else {}
        ),
        step_no=int(payload.get("step_no") or 0),
        decision_round=int(
            payload.get("decision_round") or 0
        ),
        action=str(payload.get("action") or ""),
        actor=str(payload.get("actor") or "RUNTIME"),
        query_origin=str(
            payload.get("query_origin") or ""
        ),
        recovery_of=str(payload.get("recovery_of") or ""),
    )


def _encode_call(
    call: rea.ReportToolCall,
) -> dict[str, Any]:
    return {
        "name": call.name,
        "arguments": dict(call.arguments),
    }


def _decode_call(
    payload: Mapping[str, Any],
) -> rea.ReportToolCall:
    arguments = payload.get("arguments")
    return rea.ReportToolCall(
        name=str(payload.get("name") or ""),
        arguments=(
            dict(arguments)
            if isinstance(arguments, Mapping)
            else {}
        ),
    )


class _DurableReportToolLedger:
    """把报告工具调用和终态结果绑定到统一工具操作账本。"""

    def __init__(
        self,
        *,
        dsn: str,
        execution: AgentExecutionRecord,
        lease: RunLeaseFence,
        release_id: str,
        principal_id: str,
        run_id: str,
        overview_tool: rea.ReportOverviewTool,
        candidate_tool: rea.ReportCandidateTool,
        policy_tool: rea.ReportPolicyTool,
        evidence_tool: rea.ReportEvidenceTool,
    ) -> None:
        self._dsn = dsn
        self._execution = execution
        self._lease = lease
        self._release_id = release_id
        self._principal_id = principal_id
        self._run_id = run_id
        self._overview_tool = overview_tool
        self._candidate_tool = candidate_tool
        self._policy_tool = policy_tool
        self._evidence_tool = evidence_tool
        self._registry = default_agent_tool_registry()
        self._repository = AgentExecutionRepository()

    async def assert_active(self) -> None:
        async with await AsyncConnection.connect(
            self._dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            await self._repository.assert_active(
                conn,
                agent_execution_id=(
                    self._execution.agent_execution_id
                ),
                lease=self._lease,
            )

    async def assert_lease(self) -> None:
        async with await AsyncConnection.connect(
            self._dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            await self._repository.assert_lease(
                conn,
                agent_execution_id=(
                    self._execution.agent_execution_id
                ),
                lease=self._lease,
            )

    async def execute_bundle(
        self,
        *,
        node_name: str,
        decision_round: int,
        call_ordinal: int,
        call: rea.ReportToolCall,
    ) -> _LedgerToolResult:
        async def run() -> Mapping[str, Any]:
            if call.name == OVERVIEW_TOOL_NAME:
                bundle = self._overview_tool.execute(call)
            elif call.name == CANDIDATE_TOOL_NAME:
                bundle = self._candidate_tool.execute(call)
            elif call.name == EVIDENCE_DETAIL_TOOL_NAME:
                bundle = self._evidence_tool.execute(call)
            else:
                raise rea.ReportExplainRejected(
                    "TOOL_NOT_ALLOWED"
                )
            return {
                "result_kind": _TOOL_RESULT_BUNDLE,
                "bundle": encode_fact_bundle(bundle),
            }

        return await self._execute_ledger(
            node_name=node_name,
            decision_round=decision_round,
            call_ordinal=call_ordinal,
            call=call,
            runner=run,
        )

    async def execute_policy(
        self,
        *,
        node_name: str,
        decision_round: int,
        call_ordinal: int,
        call: rea.ReportToolCall,
    ) -> _LedgerToolResult:
        async def run() -> Mapping[str, Any]:
            outcome = await self._policy_tool.search(call)
            return {
                "result_kind": _TOOL_RESULT_POLICY,
                "status": outcome.status,
                "bundle": encode_fact_bundle(outcome.bundle),
                "limitation": outcome.limitation,
                "failure_reason": outcome.failure_reason,
                "degraded_reason": outcome.degraded_reason,
            }

        return await self._execute_ledger(
            node_name=node_name,
            decision_round=decision_round,
            call_ordinal=call_ordinal,
            call=call,
            runner=run,
        )

    async def _execute_ledger(
        self,
        *,
        node_name: str,
        decision_round: int,
        call_ordinal: int,
        call: rea.ReportToolCall,
        runner,
    ) -> _LedgerToolResult:
        tool = self._registry.require_executable(call.name)
        request = ToolOperationRequest(
            agent_execution_id=(
                self._execution.agent_execution_id
            ),
            node_name=node_name,
            decision_round=decision_round,
            call_ordinal=call_ordinal,
            tool=tool,
            release_id=self._release_id,
            arguments=dict(call.arguments),
        )
        async with await AsyncConnection.connect(
            self._dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            operation, should_execute = (
                await self._repository.start_tool_operation(
                    conn,
                    request=request,
                    lease=self._lease,
                )
            )
        if not should_execute:
            return self._decode_operation(operation)

        started_ns = time_ns()
        try:
            payload = await runner()
        except rea.ReportExplainRejected as exc:
            status = "REJECTED"
            error_code = exc.reason
            payload = None
        except AgentExecutionError:
            raise
        except Exception:
            status = "FAILED"
            error_code = "TOOL_EXECUTION_FAILED"
            payload = None
        else:
            status = "SUCCEEDED"
            error_code = ""

        async with await AsyncConnection.connect(
            self._dsn,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            completed = (
                await self._repository.finish_tool_operation(
                    conn,
                    request=request,
                    lease=self._lease,
                    status=status,
                    result_payload=payload,
                    error_code=error_code,
                )
            )
        emit_agent_tool_span(
            tool_name=request.tool.tool_name,
            effect_class=request.tool.effect_class,
            status=completed.status,
            error_code=str(completed.error_code or ""),
            start_time_ns=started_ns,
            arguments=dict(request.arguments),
            principal_id=self._principal_id,
            run_id=self._run_id,
            query_origin=(
                "DETERMINISTIC_BOUND"
                if call.name == POLICY_SEARCH_TOOL_NAME
                else ""
            ),
        )
        return self._decode_operation(completed)

    def _decode_operation(
        self,
        operation,
    ) -> _LedgerToolResult:
        payload = operation.result_payload
        if operation.status != "SUCCEEDED":
            return _LedgerToolResult(
                status=operation.status,
                error_code=str(operation.error_code or ""),
            )
        if not isinstance(payload, Mapping):
            raise AgentExecutionError(
                "TOOL_RESULT_INVALID",
                "succeeded tool operation has no payload",
            )
        bundle = decode_fact_bundle(payload.get("bundle"))
        if payload.get("result_kind") == _TOOL_RESULT_POLICY:
            return _LedgerToolResult(
                status=operation.status,
                error_code="",
                policy=rea._PolicySearchOutcome(
                    status=str(payload.get("status") or ""),
                    bundle=bundle
                    or rea.ReportFactBundle((), (), ()),
                    limitation=str(
                        payload.get("limitation") or ""
                    ),
                    failure_reason=str(
                        payload.get("failure_reason") or ""
                    ),
                    degraded_reason=str(
                        payload.get("degraded_reason") or ""
                    ),
                ),
            )
        return _LedgerToolResult(
            status=operation.status,
            error_code="",
            bundle=bundle,
        )


def _initial_state() -> _DurableReportState:
    return {
        "schema_version": AGENT_STATE_SCHEMA_VERSION,
        "prepared": False,
        "decision_rounds": 0,
        "tool_calls_used": 0,
        "seen_tool_calls": [],
        "pending_calls": [],
        "previous_tool_calls": [],
        "fact_bundle": None,
        "candidate_bundle_used": False,
        "policy_search_attempted": False,
        "policy_presearch_completed": False,
        "policy_evidence_found": False,
        "policy_failure_reason": "",
        "policy_limitations": [],
        "tool_traces": [],
        "planner_failure_reason": "",
        "failure_reason": "",
        "result_payload": None,
        "node_duration_samples": [],
    }


def _state_traces(
    state: Mapping[str, Any],
) -> list[rea.ReportToolTrace]:
    return [
        decode_tool_trace(item)
        for item in state.get("tool_traces") or ()
        if isinstance(item, Mapping)
    ]


def _state_calls(
    state: Mapping[str, Any],
    key: str,
) -> tuple[rea.ReportToolCall, ...]:
    return tuple(
        _decode_call(item)
        for item in state.get(key) or ()
        if isinstance(item, Mapping)
    )


def _state_fact_bundle(
    state: Mapping[str, Any],
) -> rea.ReportFactBundle | None:
    raw = state.get("fact_bundle")
    return decode_fact_bundle(raw) if isinstance(raw, Mapping) else None


def _candidate_resolution_context(
    *,
    parent_payload: Mapping[str, Any],
    question: str,
    conversation_memory: rea.ReportConversationContext,
    resolved_candidate_ref: str,
) -> rea.CandidateResolution:
    resolution = rea._resolve_candidate_question(
        question,
        parent_payload,
        previous_candidate_refs=(
            conversation_memory.previous_candidate_refs
        ),
    )
    if resolved_candidate_ref:
        resolution = rea._candidate_resolution_for_ref(
            parent_payload,
            resolved_candidate_ref,
        )
    return resolution


async def run_durable_report_explanation(
    *,
    dsn: str,
    execution: AgentExecutionRecord,
    lease: RunLeaseFence,
    model: rea.ReportExplanationModel | None,
    policy_retriever: rea.ReportPolicyRetriever | None,
    result_version: UUID,
    parent_result_version: UUID,
    principal_id: str,
    session_id: UUID,
    run_id: UUID,
    release_id: str,
    question: str,
    parent_payload: Mapping[str, Any],
    scope: Mapping[str, str],
    eligibility_artifact: Mapping[str, Any] | None = None,
    applicable_as_of: date | None = None,
    conversation_context: Mapping[str, Any] | None = None,
    report_explain_contract_version: str = (
        rea.CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
    effective_mode: str | None = None,
    resolved_candidate_ref: str = "",
    validated_resolution: Mapping[str, Any] | None = None,
    precomputed_payload: Mapping[str, Any] | None = None,
    major_catalog: MajorCatalog | None = None,
    policy_answer_presenter: (
        PolicyAnswerPresenter | None
    ) = None,
) -> rea.ReportExplanationOutcome:
    """在官方 PostgreSQL checkpoint 上运行五节点报告解释图。"""
    presenter = (
        policy_answer_presenter
        or DEFAULT_POLICY_ANSWER_PRESENTER
    )
    validate_agent_execution_identity(
        execution,
        graph_name=AGENT_GRAPH_REPORT_EXPLANATION,
        graph_version=AGENT_GRAPH_VERSION_V1,
        state_schema_version=AGENT_STATE_SCHEMA_VERSION,
    )
    if effective_mode not in {
        None,
        rea.REPORT_EXPLANATION_EFFECTIVE_MODE,
        rea.MIXED_READONLY_EFFECTIVE_MODE,
    }:
        raise rea.ReportExplainRejected(
            "READONLY_EXPLANATION_MODE_INVALID"
        )
    contract = report_explain_prompt_contract(
        report_explain_contract_version
    )
    conversation_memory = rea._normalize_conversation_context(
        conversation_context
    )
    conversation_context_json = conversation_memory.to_json()
    if effective_mode is None:
        policy_question_required = (
            rea.question_requires_policy_evidence(question)
        )
        authorized_tools = ALLOWED_TOOL_NAMES
    else:
        policy_question_required = (
            effective_mode == rea.MIXED_READONLY_EFFECTIVE_MODE
        )
        authorized_tools = (
            rea._MIXED_READONLY_ALLOWED_TOOLS
            if policy_question_required
            else rea._REPORT_EXPLANATION_ALLOWED_TOOLS
        )
    candidate_resolution = _candidate_resolution_context(
        parent_payload=parent_payload,
        question=question,
        conversation_memory=conversation_memory,
        resolved_candidate_ref=resolved_candidate_ref,
    )
    (
        _report_policy_routing_source,
        report_policy_scope_kind,
        _report_policy_scope_source,
        _report_deterministic_scope,
        _report_scope_complete,
    ) = rea._policy_routing_context(
        question=question,
        candidate_resolution=candidate_resolution,
        validated_resolution=validated_resolution,
    )
    tier_skeleton = (
        rea._build_tier_explanation_skeleton(
            result_version=result_version,
            parent_result_version=parent_result_version,
            payload=parent_payload,
            candidate_ref=candidate_resolution.candidate_ref,
            eligibility_artifact=eligibility_artifact,
            question=question,
            explains_safe_guard_basis=(
                contract.explains_safe_guard_basis
            ),
        )
        if (
            candidate_resolution.status == "RESOLVED"
            and not policy_question_required
            and contract.supports_tier_basis_skeleton
            and rea._tier_explanation_requested(question)
        )
        else None
    )
    registry = rea.ReportEvidenceRegistry(
        release_id=release_id,
        payload=parent_payload,
    )
    overview_tool = rea.ReportOverviewTool(
        payload=parent_payload,
        scope=scope,
    )
    candidate_tool = rea.ReportCandidateTool(
        payload=parent_payload,
        eligibility_artifact=eligibility_artifact,
        explains_safe_guard_basis=(
            contract.explains_safe_guard_basis
        ),
    )
    (
        candidate_major_names,
        candidate_major_group,
        candidate_academic_unit_names,
    ) = rea._candidate_policy_scope_context(
        parent_payload,
        candidate_resolution.candidate_ref,
    )
    policy_tool = rea.ReportPolicyTool(
        retriever=policy_retriever,
        principal_id=principal_id,
        release_id=release_id,
        scope=scope,
        resolution=candidate_resolution,
        applicable_as_of=applicable_as_of,
        registry=registry,
        candidate_major_names=candidate_major_names,
        candidate_major_group=candidate_major_group,
        candidate_academic_unit_names=(
            candidate_academic_unit_names
        ),
        bound_query_text=question,
        policy_scope_kind=POLICY_SCOPE_TARGETED_POLICY,
    )
    tools = _DurableReportToolLedger(
        dsn=dsn,
        execution=execution,
        lease=lease,
        release_id=release_id,
        principal_id=principal_id,
        run_id=str(run_id),
        overview_tool=overview_tool,
        candidate_tool=candidate_tool,
        policy_tool=policy_tool,
        evidence_tool=rea.ReportEvidenceTool(registry),
    )
    fallback = lambda reason: (
        rea.build_deterministic_report_explanation(
            result_version=result_version,
            parent_result_version=parent_result_version,
            question=question,
            payload=parent_payload,
            degraded=True,
            degradation_reason=reason,
        )
    )

    def trace_call_arguments(
        call: rea.ReportToolCall,
    ) -> tuple[dict[str, Any], str]:
        if call.name == POLICY_SEARCH_TOOL_NAME:
            return (
                {
                    "query_text": sanitize_policy_search_query(
                        question
                    ),
                },
                "DETERMINISTIC_BOUND",
            )
        return dict(call.arguments), ""

    async def execute_tool(
        *,
        node_name: str,
        decision_round: int,
        call_ordinal: int,
        call: rea.ReportToolCall,
    ) -> _LedgerToolResult:
        await tools.assert_active()
        if call.name == POLICY_SEARCH_TOOL_NAME:
            return await tools.execute_policy(
                node_name=node_name,
                decision_round=decision_round,
                call_ordinal=call_ordinal,
                call=call,
            )
        return await tools.execute_bundle(
            node_name=node_name,
            decision_round=decision_round,
            call_ordinal=call_ordinal,
            call=call,
        )

    def success_trace(
        *,
        call: rea.ReportToolCall,
        result: _LedgerToolResult,
        duration_ms: int,
        decision_round: int,
    ) -> rea.ReportToolTrace:
        arguments, query_origin = trace_call_arguments(call)
        if call.name == POLICY_SEARCH_TOOL_NAME and result.policy:
            status, error = rea._policy_trace_status(
                result.policy
            )
        else:
            status, error = "OK", ""
        bundle = (
            result.policy.bundle
            if call.name == POLICY_SEARCH_TOOL_NAME
            and result.policy is not None
            else result.bundle
        )
        return rea.ReportToolTrace(
            tool_name=rea._trace_tool_name(call.name),
            candidate_ref=rea._trace_candidate_ref(
                candidate_resolution
            ),
            status=status,
            duration_ms=duration_ms,
            evidence_ids=rea._trace_evidence_ids(bundle),
            error_code=error,
            arguments=arguments,
            decision_round=decision_round,
            query_origin=query_origin,
        )

    @trace_agent_node(
        AGENT_GRAPH_REPORT_EXPLANATION,
        "prepare",
    )
    async def prepare_node(
        state: _DurableReportState,
    ) -> _DurableReportState:
        await tools.assert_active()
        if precomputed_payload is not None:
            return {
                "prepared": True,
                "result_payload": dict(precomputed_payload),
            }
        if rea._PLAN_GROUP_LIST_QUESTION_PATTERN.search(
            question
        ):
            plan_group_list = (
                rea._build_plan_group_list_explanation(
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    payload=parent_payload,
                )
            )
            if plan_group_list is not None:
                return {
                    "prepared": True,
                    "result_payload": plan_group_list,
                }
        if candidate_resolution.status in {
            "AMBIGUOUS",
            "NOT_FOUND",
            "CONTEXT_UNRESOLVED",
        }:
            return {
                "prepared": True,
                "result_payload": (
                    rea._candidate_clarification_payload(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        resolution=candidate_resolution,
                    )
                ),
            }
        risk_explanation = (
            rea._build_candidate_risk_explanation(
                result_version=result_version,
                parent_result_version=parent_result_version,
                payload=parent_payload,
                candidate_ref=(
                    candidate_resolution.candidate_ref
                ),
                eligibility_artifact=eligibility_artifact,
                explains_safe_guard_basis=(
                    contract.explains_safe_guard_basis
                ),
            )
            if (
                tier_skeleton is None
                and not policy_question_required
                and candidate_resolution.status == "RESOLVED"
                and contract.explains_safe_guard_basis
                and rea._CANDIDATE_RISK_QUESTION_PATTERN.search(
                    question
                )
                is not None
            )
            else None
        )
        if risk_explanation is not None:
            return {
                "prepared": True,
                "result_payload": risk_explanation,
            }
        if (
            policy_question_required
            and candidate_resolution.status != "RESOLVED"
        ):
            return {
                "prepared": True,
                "result_payload": rea._policy_clarification_payload(
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                ),
            }

        if (
            policy_question_required
            and candidate_resolution.status == "RESOLVED"
            and rea._policy_cross_year_reuse_boundary_question(
                question
            )
        ):
            calls = (
                (
                    0,
                    rea.ReportToolCall(
                        name=OVERVIEW_TOOL_NAME,
                        arguments={},
                    ),
                ),
                (
                    1,
                    rea.ReportToolCall(
                        name=CANDIDATE_TOOL_NAME,
                        arguments={
                            "candidate_ref": (
                                candidate_resolution.candidate_ref
                            )
                        },
                    ),
                ),
                (
                    2,
                    rea.ReportToolCall(
                        name=POLICY_SEARCH_TOOL_NAME,
                        arguments={
                            "query_text": question.strip()[:500]
                        },
                    ),
                ),
            )
            traces = []
            for ordinal, call in calls:
                started = perf_counter()
                result = await execute_tool(
                    node_name="prepare",
                    decision_round=0,
                    call_ordinal=ordinal,
                    call=call,
                )
                if result.status != "SUCCEEDED":
                    return {
                        "prepared": True,
                        "failure_reason": (
                            result.error_code
                            or "TOOL_EXECUTION_FAILED"
                        ),
                    }
                traces.append(
                    success_trace(
                        call=call,
                        result=result,
                        duration_ms=(
                            rea._elapsed_ms(started)
                            if call.name
                            == POLICY_SEARCH_TOOL_NAME
                            else 0
                        ),
                        decision_round=0,
                    )
                )
            boundary_payload = (
                rea._deterministic_policy_answer_payload(
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    fact_bundle=None,
                    resolution=candidate_resolution,
                    failure_reason="",
                    query_text=question,
                    degraded=False,
                    remove_classification_labels=(
                        effective_mode
                        == rea.MIXED_READONLY_EFFECTIVE_MODE
                    ),
                )
            )
            if boundary_payload is not None:
                boundary_payload = rea._with_report_policy_routing(
                    boundary_payload,
                    answer_mode=(
                        rea.POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code="CROSS_YEAR_REUSE_BOUNDARY",
                    mark_all_policy_blocks=True,
                )
            return {
                "prepared": True,
                "tool_calls_used": 3,
                "tool_traces": [
                    encode_tool_trace(trace)
                    for trace in traces
                ],
                "result_payload": (
                    boundary_payload
                    if boundary_payload is not None
                    else fallback("REPORT_EXPLAIN_GRAPH_INVALID")
                ),
            }

        initial_bundle: rea.ReportFactBundle | None = None
        initial_traces: list[rea.ReportToolTrace] = []
        initial_seen: list[str] = []
        initial_previous: list[dict[str, Any]] = []
        initial_policy_limitations: list[str] = []
        initial_policy_retrieval_degraded = False
        policy_attempted = False
        policy_found = False
        policy_failure_reason = ""
        if (
            model is not None
            and policy_question_required
            and candidate_resolution.status == "RESOLVED"
        ):
            policy_call = rea.ReportToolCall(
                name=POLICY_SEARCH_TOOL_NAME,
                arguments={
                    "query_text": question.strip()[:500],
                },
            )
            started = perf_counter()
            result = await execute_tool(
                node_name="prepare",
                decision_round=0,
                call_ordinal=0,
                call=policy_call,
            )
            if result.status != "SUCCEEDED":
                return {
                    "prepared": True,
                    "tool_calls_used": 1,
                    "failure_reason": (
                        result.error_code
                        or "TOOL_EXECUTION_FAILED"
                    ),
                }
            policy_outcome = result.policy
            if policy_outcome is None:
                return {
                    "prepared": True,
                    "failure_reason": "POLICY_TOOL_RESULT_INVALID",
                }
            trace = success_trace(
                call=policy_call,
                result=result,
                duration_ms=rea._elapsed_ms(started),
                decision_round=0,
            )
            if policy_outcome.status != "FOUND":
                overview_call = rea.ReportToolCall(
                    name=OVERVIEW_TOOL_NAME,
                    arguments={},
                )
                candidate_call = rea.ReportToolCall(
                    name=CANDIDATE_TOOL_NAME,
                    arguments={
                        "candidate_ref": (
                            candidate_resolution.candidate_ref
                        )
                    },
                )
                overview_result = await execute_tool(
                    node_name="prepare",
                    decision_round=0,
                    call_ordinal=1,
                    call=overview_call,
                )
                candidate_result = await execute_tool(
                    node_name="prepare",
                    decision_round=0,
                    call_ordinal=2,
                    call=candidate_call,
                )
                report_traces = [
                    rea.ReportToolTrace(
                        tool_name=rea._trace_tool_name(
                            OVERVIEW_TOOL_NAME
                        ),
                        candidate_ref=rea._trace_candidate_ref(
                            candidate_resolution
                        ),
                        status="OK",
                        duration_ms=0,
                        evidence_ids=rea._trace_evidence_ids(
                            overview_result.bundle
                        ),
                        arguments={"focus": "GENERAL"},
                    )
                ]
                if candidate_result.status == "SUCCEEDED":
                    report_traces.append(
                        rea.ReportToolTrace(
                            tool_name=rea._trace_tool_name(
                                CANDIDATE_TOOL_NAME
                            ),
                            candidate_ref=(
                                rea._trace_candidate_ref(
                                    candidate_resolution
                                )
                            ),
                            status="OK",
                            duration_ms=0,
                            evidence_ids=(
                                rea._trace_evidence_ids(
                                    candidate_result.bundle
                                )
                            ),
                            arguments={
                                "candidate_ref": (
                                    candidate_resolution
                                    .candidate_ref
                                )
                            },
                        )
                    )
                insufficient = rea._policy_insufficient_evidence_payload(
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    candidate_ref=(
                        candidate_resolution.candidate_ref
                    ),
                    failure_reason=(
                        policy_outcome.failure_reason
                        if policy_outcome.status
                        != "NO_EVIDENCE"
                        else ""
                    ),
                    limitations=(
                        (policy_outcome.limitation,)
                        if policy_outcome.limitation
                        else ()
                    ),
                )
                insufficient = rea._with_report_policy_routing(
                    insufficient,
                    answer_mode=(
                        rea.POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code=(
                        policy_outcome.failure_reason
                        or (
                            "NO_POLICY_EVIDENCE"
                            if policy_outcome.status
                            == "NO_EVIDENCE"
                            else policy_outcome.status
                        )
                    ),
                )
                return {
                    "prepared": True,
                    "tool_calls_used": len(report_traces) + 1,
                    "tool_traces": [
                        encode_tool_trace(item)
                        for item in (*report_traces, trace)
                    ],
                    "result_payload": insufficient,
                }
            initial_traces.append(trace)
            initial_bundle = policy_outcome.bundle
            initial_seen.append(
                rea._canonical_tool_call(policy_call)
            )
            initial_previous.append(
                {
                    "name": POLICY_SEARCH_TOOL_NAME,
                    "arguments": {
                        "query_text": (
                            sanitize_policy_search_query(
                                question
                            )
                        ),
                    },
                }
            )
            if policy_outcome.limitation:
                initial_policy_limitations.append(
                    policy_outcome.limitation
                )
            policy_attempted = True
            policy_found = True
            initial_policy_retrieval_degraded = bool(
                policy_outcome.degraded_reason
                or policy_outcome.truncated
            )

        if model is None:
            if tier_skeleton is not None:
                return {
                    "prepared": True,
                    "result_payload": tier_skeleton.payload,
                }
            if policy_question_required:
                candidate_call = rea.ReportToolCall(
                    name=CANDIDATE_TOOL_NAME,
                    arguments={
                        "candidate_ref": (
                            candidate_resolution.candidate_ref
                        )
                    },
                )
                policy_call = rea.ReportToolCall(
                    name=POLICY_SEARCH_TOOL_NAME,
                    arguments={
                        "query_text": question.strip()[:500],
                    },
                )
                candidate_result = await execute_tool(
                    node_name="prepare",
                    decision_round=0,
                    call_ordinal=0,
                    call=candidate_call,
                )
                policy_result = await execute_tool(
                    node_name="prepare",
                    decision_round=0,
                    call_ordinal=1,
                    call=policy_call,
                )
                if (
                    candidate_result.status != "SUCCEEDED"
                    or policy_result.status != "SUCCEEDED"
                    or policy_result.policy is None
                ):
                    return {
                        "prepared": True,
                        "failure_reason": (
                            policy_result.error_code
                            or "TOOL_EXECUTION_FAILED"
                        ),
                    }
                candidate_bundle = (
                    candidate_result.bundle
                    or rea.ReportFactBundle((), (), ())
                )
                policy_outcome = policy_result.policy
                fact_bundle = candidate_bundle.merged_with(
                    policy_outcome.bundle
                )
                policy_trace_status, policy_trace_error = (
                    rea._policy_trace_status(policy_outcome)
                )
                trail = (
                    rea.ReportToolTrace(
                        tool_name=rea._trace_tool_name(
                            candidate_call.name
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        status="OK",
                        duration_ms=0,
                        evidence_ids=rea._trace_evidence_ids(
                            candidate_bundle
                        ),
                        arguments={
                            "candidate_ref": (
                                candidate_resolution.candidate_ref
                            )
                        },
                    ),
                    rea.ReportToolTrace(
                        tool_name=rea._trace_tool_name(
                            policy_call.name
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        status=policy_trace_status,
                        duration_ms=0,
                        evidence_ids=rea._trace_evidence_ids(
                            policy_outcome.bundle
                        ),
                        error_code=policy_trace_error,
                        arguments={
                            "query_text": (
                                sanitize_policy_search_query(
                                    question
                                )
                            )
                        },
                        query_origin="DETERMINISTIC_BOUND",
                    ),
                )
                if policy_outcome.status == "FOUND":
                    policy_subanswer = (
                        rea._prepare_report_policy_subanswer(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=question,
                            candidate_resolution=(
                                candidate_resolution
                            ),
                            policy_bundle=fact_bundle,
                            retrieval_status="FOUND",
                            retrieval_degraded=bool(
                                policy_outcome.degraded_reason
                                or policy_outcome.truncated
                            ),
                            effective_mode=effective_mode,
                            validated_resolution=(
                                validated_resolution
                            ),
                            extra_limitations=(
                                (policy_outcome.limitation,)
                                if policy_outcome.limitation
                                else ()
                            ),
                        )
                    )
                    deterministic = (
                        policy_subanswer.deterministic_payload
                    )
                    if deterministic is not None:
                        if (
                            effective_mode
                            == rea.MIXED_READONLY_EFFECTIVE_MODE
                        ):
                            deterministic = (
                                rea._merge_report_and_policy_payloads(
                                    rea._report_failure_payload(
                                        result_version=result_version,
                                        parent_result_version=(
                                            parent_result_version
                                        ),
                                        question=question,
                                        parent_payload=parent_payload,
                                        candidate_resolution=(
                                            candidate_resolution
                                        ),
                                        eligibility_artifact=(
                                            eligibility_artifact
                                        ),
                                        contract=contract,
                                        reason=(
                                            "REPORT_EXPLAIN_MODEL_DISABLED"
                                        ),
                                    ),
                                    deterministic,
                                )
                            )
                        return {
                            "prepared": True,
                            "tool_calls_used": 2,
                            "tool_traces": [
                                encode_tool_trace(item)
                                for item in trail
                            ],
                            "result_payload": deterministic,
                        }
                    deterministic_fallback = (
                        rea._deterministic_policy_answer_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            fact_bundle=fact_bundle,
                            resolution=candidate_resolution,
                            failure_reason=(
                                "REPORT_EXPLAIN_MODEL_DISABLED"
                            ),
                            query_text=(
                                policy_subanswer
                                .policy_focus_text
                            ),
                            extra_limitations=(
                                (policy_outcome.limitation,)
                                if policy_outcome.limitation
                                else ()
                            ),
                            degraded=True,
                            policy_scope_kind=(
                                policy_subanswer
                                .policy_scope_kind
                            ),
                            remove_classification_labels=(
                                effective_mode
                                == rea.MIXED_READONLY_EFFECTIVE_MODE
                            ),
                        )
                    )
                    if deterministic_fallback is not None:
                        deterministic_fallback = (
                            rea._with_report_policy_routing(
                                deterministic_fallback,
                                answer_mode=(
                                    rea.POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                                ),
                                policy_scope_kind=(
                                    policy_subanswer
                                    .policy_scope_kind
                                ),
                                reason_code=(
                                    "REPORT_EXPLAIN_MODEL_DISABLED"
                                ),
                                mark_all_policy_blocks=True,
                            )
                        )
                        if (
                            effective_mode
                            == rea.MIXED_READONLY_EFFECTIVE_MODE
                        ):
                            deterministic_fallback = (
                                rea._merge_report_and_policy_payloads(
                                    rea._report_failure_payload(
                                        result_version=result_version,
                                        parent_result_version=(
                                            parent_result_version
                                        ),
                                        question=question,
                                        parent_payload=parent_payload,
                                        candidate_resolution=(
                                            candidate_resolution
                                        ),
                                        eligibility_artifact=(
                                            eligibility_artifact
                                        ),
                                        contract=contract,
                                        reason=(
                                            "REPORT_EXPLAIN_MODEL_DISABLED"
                                        ),
                                    ),
                                    deterministic_fallback,
                                )
                            )
                        return {
                            "prepared": True,
                            "tool_calls_used": 2,
                            "tool_traces": [
                                encode_tool_trace(item)
                                for item in trail
                            ],
                            "result_payload": (
                                deterministic_fallback
                            ),
                        }
                insufficient = (
                    rea._policy_insufficient_evidence_payload(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        failure_reason=(
                            policy_outcome.failure_reason
                            if policy_outcome.status
                            != "NO_EVIDENCE"
                            else ""
                        ),
                        limitations=(
                            (policy_outcome.limitation,)
                            if policy_outcome.limitation
                            else ()
                        ),
                    )
                )
                insufficient = rea._with_report_policy_routing(
                    insufficient,
                    answer_mode=(
                        rea.POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code=(
                        policy_outcome.failure_reason
                        or "NO_POLICY_EVIDENCE"
                    ),
                )
                return {
                    "prepared": True,
                    "tool_calls_used": 2,
                    "tool_traces": [
                        encode_tool_trace(item)
                        for item in trail
                    ],
                    "result_payload": insufficient,
                }
            return {
                "prepared": True,
                "result_payload": fallback(
                    "REPORT_EXPLAIN_MODEL_DISABLED"
                ),
            }

        return {
            "prepared": True,
            "fact_bundle": (
                encode_fact_bundle(initial_bundle)
                if initial_bundle is not None
                else None
            ),
            "tool_traces": [
                encode_tool_trace(item)
                for item in initial_traces
            ],
            "seen_tool_calls": initial_seen,
            "previous_tool_calls": initial_previous,
            "policy_search_attempted": policy_attempted,
            "policy_presearch_completed": policy_attempted,
            "policy_evidence_found": policy_found,
            "policy_retrieval_degraded": (
                initial_policy_retrieval_degraded
            ),
            "policy_failure_reason": (
                policy_failure_reason
            ),
            "policy_limitations": initial_policy_limitations,
        }

    def recover_policy_after_planner_failure(
        state: _DurableReportState,
        reason: str,
    ) -> _DurableReportState | None:
        if not policy_question_required:
            return None
        forced_calls = rea._forced_policy_calls_for_state(
            state,
            question=question,
            resolution=candidate_resolution,
        )
        if not forced_calls:
            return None
        return {
            "decision_rounds": MAX_TOOL_ROUNDS,
            "planner_failure_reason": reason,
            "failure_reason": "",
            "pending_calls": [
                _encode_call(call) for call in forced_calls
            ],
        }

    @trace_agent_node(
        AGENT_GRAPH_REPORT_EXPLANATION,
        "plan",
    )
    async def plan_node(
        state: _DurableReportState,
    ) -> _DurableReportState:
        await tools.assert_active()
        if state.get("failure_reason"):
            return {}
        round_no = int(state.get("decision_rounds", 0)) + 1
        if round_no > MAX_TOOL_ROUNDS:
            return {
                "failure_reason": "TOOL_ROUND_LIMIT_EXCEEDED",
                "pending_calls": [],
            }
        bundle = _state_fact_bundle(state)
        traces = _state_traces(state)
        plan: rea.ReportToolPlan | None = None
        try:
            if model is None:
                raise RuntimeError("durable model is missing")
            plan = await model.plan(
                rea.ReportPlanRequest(
                    principal_id=principal_id,
                    session_id=str(session_id),
                    run_id=str(run_id),
                    release_id=release_id,
                    parent_result_version=str(
                        parent_result_version
                    ),
                    question=question,
                    round_no=round_no,
                    previous_tool_calls_json=json.dumps(
                        list(
                            state.get(
                                "previous_tool_calls", []
                            )
                        ),
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    tool_results_json=(
                        bundle.planning_json()
                        if bundle is not None
                        else "[]"
                    ),
                    candidate_context_json=(
                        candidate_resolution.context_json()
                    ),
                    conversation_context_json=(
                        conversation_context_json
                    ),
                    report_explain_contract_version=(
                        contract.contract_version
                    ),
                    agent_execution_id=str(
                        execution.agent_execution_id
                    ),
                )
            )
            (
                plan,
                ignored_policy_calls,
            ) = rea._strip_satisfied_policy_search_call(
                plan,
                policy_presearch_completed=bool(
                    state.get(
                        "policy_presearch_completed",
                        False,
                    )
                ),
            )
            if ignored_policy_calls:
                traces.extend(
                    rea._rejected_plan_traces(
                        rea.ReportToolPlan(
                            action="CALL_TOOL",
                            tool_calls=ignored_policy_calls,
                        ),
                        candidate_resolution,
                        "DUPLICATE_TOOL_CALL",
                        decision_round=round_no,
                    )
                )
            had_only_satisfied_policy_call = bool(
                ignored_policy_calls
            ) and not bool(
                plan.tool_calls if plan is not None else ()
            )
            calls = rea._validate_plan(
                plan,
                used_calls=int(
                    state.get("tool_calls_used", 0)
                ),
                seen_calls=tuple(
                    state.get("seen_tool_calls", ())
                ),
                resolution=candidate_resolution,
                allowed_tool_names=frozenset(
                    authorized_tools
                ),
            )
            (
                candidate_bundle_used,
                policy_search_attempted,
                used_calls,
            ) = rea._policy_tool_progress(state)
            calls = rea._include_required_policy_calls(
                calls,
                question=question,
                resolution=candidate_resolution,
                candidate_bundle_used=(
                    candidate_bundle_used
                ),
                policy_search_attempted=(
                    policy_search_attempted
                ),
                used_calls=used_calls,
            )
        except AgentCallInProgress:
            raise
        except rea.ReportExplainUnavailable as exc:
            if exc.reason == AGENT_CALL_IN_PROGRESS:
                raise AgentCallInProgress(
                    AGENT_CALL_IN_PROGRESS
                ) from exc
            recovered = (
                recover_policy_after_planner_failure(
                    state,
                    exc.reason,
                )
            )
            if recovered is not None:
                return recovered
            return {
                "decision_rounds": round_no,
                "failure_reason": exc.reason,
                "pending_calls": [],
            }
        except rea.ReportExplainRejected as exc:
            traces.extend(
                rea._rejected_plan_traces(
                    plan,
                    candidate_resolution,
                    exc.reason,
                    decision_round=round_no,
                )
            )
            encoded = [
                encode_tool_trace(item) for item in traces
            ]
            if (
                exc.reason == "DUPLICATE_TOOL_CALL"
                and policy_question_required
            ):
                forced_calls = (
                    rea._forced_policy_calls_for_state(
                        state,
                        question=question,
                        resolution=candidate_resolution,
                    )
                )
                return {
                    "decision_rounds": (
                        MAX_TOOL_ROUNDS
                        if forced_calls
                        else round_no
                    ),
                    "failure_reason": "",
                    "pending_calls": [
                        _encode_call(call)
                        for call in forced_calls
                    ],
                    "tool_traces": encoded,
                }
            recovered = recover_policy_after_planner_failure(
                state,
                exc.reason,
            )
            if recovered is not None:
                return {
                    **recovered,
                    "tool_traces": encoded,
                }
            return {
                "decision_rounds": round_no,
                "failure_reason": exc.reason,
                "pending_calls": [],
                "tool_traces": encoded,
            }
        except TimeoutError:
            recovered = recover_policy_after_planner_failure(
                state,
                "MODEL_TIMEOUT",
            )
            if recovered is not None:
                return recovered
            return {
                "decision_rounds": round_no,
                "failure_reason": "MODEL_TIMEOUT",
                "pending_calls": [],
            }
        except Exception:
            recovered = recover_policy_after_planner_failure(
                state,
                "MODEL_UNAVAILABLE",
            )
            if recovered is not None:
                return recovered
            return {
                "decision_rounds": round_no,
                "failure_reason": "MODEL_UNAVAILABLE",
                "pending_calls": [],
            }
        return {
            "decision_rounds": (
                MAX_TOOL_ROUNDS
                if had_only_satisfied_policy_call
                else round_no
            ),
            "pending_calls": [
                _encode_call(call) for call in calls
            ],
            "tool_traces": [
                encode_tool_trace(item)
                for item in traces
            ],
        }

    @trace_agent_node(
        AGENT_GRAPH_REPORT_EXPLANATION,
        "execute_tools",
    )
    async def execute_tools_node(
        state: _DurableReportState,
    ) -> _DurableReportState:
        await tools.assert_active()
        if state.get("failure_reason"):
            return {}
        calls = _state_calls(state, "pending_calls")
        bundle = _state_fact_bundle(state)
        candidate_bundle_used = bool(
            state.get("candidate_bundle_used", False)
        )
        policy_search_attempted = bool(
            state.get("policy_search_attempted", False)
        )
        policy_evidence_found = bool(
            state.get("policy_evidence_found", False)
        )
        policy_retrieval_degraded = bool(
            state.get(
                "policy_retrieval_degraded",
                False,
            )
        )
        policy_failure_reason = str(
            state.get("policy_failure_reason") or ""
        )
        limitations = list(
            state.get("policy_limitations", ())
        )
        previous = list(
            state.get("previous_tool_calls", ())
        )
        seen = list(state.get("seen_tool_calls", ()))
        traces = _state_traces(state)
        decision_round = int(
            state.get("decision_rounds") or 0
        )
        for ordinal, call in enumerate(calls):
            started = perf_counter()
            arguments, query_origin = trace_call_arguments(call)
            result = await execute_tool(
                node_name="execute_tools",
                decision_round=decision_round,
                call_ordinal=ordinal,
                call=call,
            )
            if result.status == "REJECTED":
                traces.append(
                    rea.ReportToolTrace(
                        tool_name=rea._trace_tool_name(
                            call.name
                        ),
                        candidate_ref=(
                            rea._trace_candidate_ref(
                                candidate_resolution
                            )
                        ),
                        status="REJECTED",
                        duration_ms=rea._elapsed_ms(started),
                        evidence_ids=(),
                        error_code=result.error_code,
                        arguments=dict(call.arguments),
                        decision_round=decision_round,
                        actor="RUNTIME",
                        query_origin=(
                            "MODEL_REWRITE"
                            if call.name
                            == POLICY_SEARCH_TOOL_NAME
                            else ""
                        ),
                    )
                )
                return {
                    "failure_reason": result.error_code,
                    "pending_calls": [],
                    "tool_traces": [
                        encode_tool_trace(item)
                        for item in traces
                    ],
                }
            if result.status != "SUCCEEDED":
                traces.append(
                    rea.ReportToolTrace(
                        tool_name=rea._trace_tool_name(
                            call.name
                        ),
                        candidate_ref=(
                            rea._trace_candidate_ref(
                                candidate_resolution
                            )
                        ),
                        status="ERROR",
                        duration_ms=rea._elapsed_ms(started),
                        evidence_ids=(),
                        error_code=(
                            result.error_code
                            or "TOOL_EXECUTION_FAILED"
                        ),
                        arguments=arguments,
                        decision_round=decision_round,
                        query_origin=query_origin,
                    )
                )
                return {
                    "failure_reason": "TOOL_EXECUTION_FAILED",
                    "pending_calls": [],
                    "tool_traces": [
                        encode_tool_trace(item)
                        for item in traces
                    ],
                }
            trace = success_trace(
                call=call,
                result=result,
                duration_ms=rea._elapsed_ms(started),
                decision_round=decision_round,
            )
            traces.append(trace)
            if call.name == POLICY_SEARCH_TOOL_NAME:
                outcome = result.policy
                if outcome is None:
                    return {
                        "failure_reason": (
                            "POLICY_TOOL_RESULT_INVALID"
                        ),
                        "pending_calls": [],
                        "tool_traces": [
                            encode_tool_trace(item)
                            for item in traces
                        ],
                    }
                policy_search_attempted = True
                if outcome.status == "FOUND":
                    policy_evidence_found = True
                    policy_failure_reason = ""
                    policy_retrieval_degraded = bool(
                        outcome.degraded_reason
                        or outcome.truncated
                    )
                else:
                    policy_failure_reason = (
                        outcome.failure_reason
                        or policy_failure_reason
                    )
                    policy_retrieval_degraded = bool(
                        outcome.degraded_reason
                        or outcome.truncated
                    )
                if (
                    outcome.limitation
                    and outcome.limitation not in limitations
                ):
                    limitations.append(outcome.limitation)
                result_bundle = outcome.bundle
            else:
                if call.name == CANDIDATE_TOOL_NAME:
                    candidate_bundle_used = True
                result_bundle = (
                    result.bundle
                    or rea.ReportFactBundle((), (), ())
                )
            bundle = (
                result_bundle
                if bundle is None
                else bundle.merged_with(result_bundle)
            )
            previous.append(
                {
                    "name": call.name,
                    "arguments": dict(call.arguments),
                }
            )
            seen.append(rea._canonical_tool_call(call))
        return {
            "fact_bundle": (
                encode_fact_bundle(bundle)
                if bundle is not None
                else None
            ),
            "candidate_bundle_used": candidate_bundle_used,
            "policy_search_attempted": (
                policy_search_attempted
            ),
            "policy_evidence_found": policy_evidence_found,
            "policy_retrieval_degraded": (
                policy_retrieval_degraded
            ),
            "policy_failure_reason": policy_failure_reason,
            "policy_limitations": limitations,
            "tool_calls_used": int(
                state.get("tool_calls_used", 0)
            )
            + len(calls),
            "seen_tool_calls": seen,
            "previous_tool_calls": previous,
            "pending_calls": [],
            "tool_traces": [
                encode_tool_trace(item) for item in traces
            ],
        }

    @trace_agent_node(
        AGENT_GRAPH_REPORT_EXPLANATION,
        "compose_answer",
    )
    async def compose_answer_node(
        state: _DurableReportState,
    ) -> _DurableReportState:
        await tools.assert_active()
        traces = _state_traces(state)
        tool_calls_used = int(
            state.get("tool_calls_used", 0)
        )
        bundle = _state_fact_bundle(state)
        if (
            not state.get("failure_reason")
            and (
                candidate_resolution.status == "RESOLVED"
                or tier_skeleton is not None
            )
        ):
            used_tools = {trace.tool_name for trace in traces}
            overview_name = rea._trace_tool_name(
                OVERVIEW_TOOL_NAME
            )
            ordinal = 0
            if (
                overview_name not in used_tools
                and tool_calls_used < MAX_TOOL_CALLS
            ):
                call = rea.ReportToolCall(
                    name=OVERVIEW_TOOL_NAME,
                    arguments={"focus": "GENERAL"},
                )
                started = perf_counter()
                result = await execute_tool(
                    node_name="compose_answer",
                    decision_round=int(
                        state.get("decision_rounds") or 0
                    ),
                    call_ordinal=ordinal,
                    call=call,
                )
                ordinal += 1
                if result.status == "SUCCEEDED":
                    traces.append(
                        rea.ReportToolTrace(
                            tool_name=overview_name,
                            candidate_ref=(
                                rea._trace_candidate_ref(
                                    candidate_resolution
                                )
                            ),
                            status="OK",
                            duration_ms=rea._elapsed_ms(
                                started
                            ),
                            evidence_ids=(
                                rea._trace_evidence_ids(
                                    result.bundle
                                )
                            ),
                            arguments=dict(call.arguments),
                            decision_round=int(
                                state.get(
                                    "decision_rounds"
                                )
                                or 0
                            ),
                        )
                    )
                    result_bundle = (
                        result.bundle
                        or rea.ReportFactBundle((), (), ())
                    )
                    bundle = (
                        result_bundle
                        if bundle is None
                        else bundle.merged_with(result_bundle)
                    )
                    tool_calls_used += 1
                    used_tools.add(overview_name)
            candidate_name = rea._trace_tool_name(
                CANDIDATE_TOOL_NAME
            )
            if (
                candidate_resolution.status == "RESOLVED"
                and candidate_name not in used_tools
                and tool_calls_used < MAX_TOOL_CALLS
            ):
                call = rea.ReportToolCall(
                    name=CANDIDATE_TOOL_NAME,
                    arguments={
                        "candidate_ref": (
                            candidate_resolution.candidate_ref
                        )
                    },
                )
                started = perf_counter()
                result = await execute_tool(
                    node_name="compose_answer",
                    decision_round=int(
                        state.get("decision_rounds") or 0
                    ),
                    call_ordinal=ordinal,
                    call=call,
                )
                if result.status == "SUCCEEDED":
                    traces.append(
                        rea.ReportToolTrace(
                            tool_name=candidate_name,
                            candidate_ref=(
                                rea._trace_candidate_ref(
                                    candidate_resolution
                                )
                            ),
                            status="OK",
                            duration_ms=rea._elapsed_ms(
                                started
                            ),
                            evidence_ids=(
                                rea._trace_evidence_ids(
                                    result.bundle
                                )
                            ),
                            arguments=dict(call.arguments),
                            decision_round=int(
                                state.get(
                                    "decision_rounds"
                                )
                                or 0
                            ),
                        )
                    )
                    result_bundle = (
                        result.bundle
                        or rea.ReportFactBundle((), (), ())
                    )
                    bundle = (
                        result_bundle
                        if bundle is None
                        else bundle.merged_with(result_bundle)
                    )
                    tool_calls_used += 1
                    used_tools.add(candidate_name)

        policy_attempted = bool(
            state.get("policy_search_attempted", False)
        )
        policy_found = bool(
            state.get("policy_evidence_found", False)
        )
        policy_subanswer = (
            rea._prepare_report_policy_subanswer(
                result_version=result_version,
                parent_result_version=parent_result_version,
                question=question,
                candidate_resolution=candidate_resolution,
                policy_bundle=bundle,
                retrieval_status="FOUND",
                retrieval_degraded=bool(
                    state.get(
                        "policy_retrieval_degraded",
                        False,
                    )
                ),
                effective_mode=effective_mode,
                validated_resolution=validated_resolution,
                extra_limitations=tuple(
                    state.get("policy_limitations", ())
                ),
            )
            if policy_found
            else None
        )
        deterministic_policy_payload = (
            policy_subanswer.deterministic_payload
            if policy_subanswer is not None
            else None
        )
        policy_major_catalog: (
            MajorCatalogSnapshot | None
        ) = None
        policy_catalog_failure = ""
        if (
            policy_attempted
            and policy_found
            and deterministic_policy_payload is None
            and major_catalog is not None
        ):
            try:
                policy_year = int(
                    scope.get("application_year") or 0
                )
                policy_major_catalog = (
                    await major_catalog.snapshot(policy_year)
                )
            except (
                MajorCatalogUnavailable,
                TypeError,
                ValueError,
            ):
                policy_catalog_failure = (
                    "MAJOR_CATALOG_UNAVAILABLE"
                )

        def failed_payload(reason: str) -> dict[str, Any]:
            if state.get("policy_evidence_found"):
                if deterministic_policy_payload is not None:
                    return rea._merge_report_and_policy_payloads(
                        rea._report_failure_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=question,
                            parent_payload=parent_payload,
                            candidate_resolution=(
                                candidate_resolution
                            ),
                            eligibility_artifact=(
                                eligibility_artifact
                            ),
                            contract=contract,
                            reason=reason,
                        ),
                        deterministic_policy_payload,
                    )
                deterministic = (
                    rea._deterministic_policy_answer_payload(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        fact_bundle=bundle,
                        resolution=candidate_resolution,
                        failure_reason=reason,
                        query_text=(
                            policy_subanswer.policy_focus_text
                            if policy_subanswer is not None
                            else question
                        ),
                        extra_limitations=tuple(
                            state.get(
                                "policy_limitations", ()
                            )
                        ),
                        degraded=True,
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else rea.POLICY_SCOPE_TARGETED_POLICY
                        ),
                        remove_classification_labels=(
                            effective_mode
                            == rea.MIXED_READONLY_EFFECTIVE_MODE
                        ),
                    )
                )
                if deterministic is not None:
                    deterministic = rea._with_report_policy_routing(
                        deterministic,
                        answer_mode=(
                            rea.POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                        ),
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else rea.POLICY_SCOPE_TARGETED_POLICY
                        ),
                        reason_code=reason,
                        mark_all_policy_blocks=True,
                    )
                    if (
                        effective_mode
                        == rea.MIXED_READONLY_EFFECTIVE_MODE
                    ):
                        return rea._merge_report_and_policy_payloads(
                            rea._report_failure_payload(
                                result_version=result_version,
                                parent_result_version=(
                                    parent_result_version
                                ),
                                question=question,
                                parent_payload=parent_payload,
                                candidate_resolution=(
                                    candidate_resolution
                                ),
                                eligibility_artifact=(
                                    eligibility_artifact
                                ),
                                contract=contract,
                                reason=reason,
                            ),
                            deterministic,
                        )
                    return deterministic
            if tier_skeleton is not None:
                if reason in {
                    "MODEL_BUDGET_EXHAUSTED",
                    "TOOL_ROUND_LIMIT_EXCEEDED",
                    "TOOL_CALL_LIMIT_EXCEEDED",
                    "READONLY_TOOL_LIMIT_EXCEEDED",
                }:
                    return {
                        **tier_skeleton.payload,
                        "degraded": True,
                        "degradation_reason": reason,
                    }
                return tier_skeleton.payload
            if (
                policy_question_required
                or state.get("policy_search_attempted")
            ):
                insufficient = rea._policy_insufficient_evidence_payload(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                    candidate_ref=(
                        candidate_resolution.candidate_ref
                        if candidate_resolution.status == "RESOLVED"
                        else ""
                    ),
                    failure_reason=reason,
                    limitations=tuple(
                        state.get("policy_limitations", ())
                    ),
                )
                return rea._with_report_policy_routing(
                    insufficient,
                    answer_mode=(
                        rea.POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        policy_subanswer.policy_scope_kind
                        if policy_subanswer is not None
                        else report_policy_scope_kind
                    ),
                    reason_code=(
                        reason or "POLICY_EVIDENCE_REQUIRED"
                    ),
                )
            return fallback(reason)

        failure_reason = str(
            state.get("failure_reason") or ""
        ).strip()
        if failure_reason:
            payload = failed_payload(failure_reason)
        elif policy_catalog_failure:
            payload = failed_payload(
                policy_catalog_failure
            )
        else:
            planner_failure = str(
                state.get("planner_failure_reason") or ""
            ).strip()
            if (
                planner_failure
                and state.get("policy_evidence_found")
            ):
                payload = failed_payload(planner_failure)
            elif policy_question_required and not policy_attempted:
                payload = failed_payload(
                    "POLICY_SEARCH_REQUIRED"
                )
            elif policy_attempted and not policy_found:
                payload = failed_payload(
                    str(
                        state.get(
                            "policy_failure_reason"
                        )
                        or ""
                    ).strip()
                )
            elif (
                candidate_resolution.status == "RESOLVED"
                and not state.get("candidate_bundle_used")
            ):
                payload = failed_payload(
                    "CANDIDATE_BUNDLE_REQUIRED"
                )
            else:
                answer_bundle = bundle
                if (
                    deterministic_policy_payload is not None
                    and effective_mode
                    == rea.MIXED_READONLY_EFFECTIVE_MODE
                ):
                    report_question = (
                        policy_subanswer.report_focus_text
                        if (
                            policy_subanswer is not None
                            and policy_subanswer.report_focus_text
                        )
                        else question
                    )
                    report_payload = (
                        rea._deterministic_mixed_report_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=report_question,
                            parent_payload=parent_payload,
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                                if candidate_resolution.status
                                == "RESOLVED"
                                else ""
                            ),
                            eligibility_artifact=(
                                eligibility_artifact
                            ),
                            contract=contract,
                        )
                    )
                    payload = (
                        rea._merge_report_and_policy_payloads(
                            report_payload,
                            deterministic_policy_payload,
                        )
                    )
                    return {
                        "fact_bundle": (
                            encode_fact_bundle(bundle)
                            if bundle is not None
                            else None
                        ),
                        "result_payload": payload,
                        "tool_calls_used": tool_calls_used,
                        "tool_traces": [
                            encode_tool_trace(item)
                            for item in traces
                        ],
                    }
                if tier_skeleton is not None:
                    answer_bundle = rea.ReportFactBundle(
                        facts=tier_skeleton.facts,
                        citations=tier_skeleton.citations,
                        forbidden_names=(
                            bundle.forbidden_names
                            if bundle is not None
                            else ()
                        ),
                    )
                if (
                    tier_skeleton is not None
                    and not tier_skeleton.basis_recorded
                ):
                    payload = tier_skeleton.payload
                else:
                    try:
                        if model is None:
                            raise rea.ReportExplainUnavailable(
                                "MODEL_UNAVAILABLE"
                            )
                        if (
                            effective_mode
                            == rea.MIXED_READONLY_EFFECTIVE_MODE
                            and policy_subanswer is not None
                            and deterministic_policy_payload is None
                        ):
                            policy_only_bundle = (
                                rea._policy_model_fact_bundle(
                                    rea._policy_evidence_only_fact_bundle(
                                        answer_bundle
                                    ),
                                    query_text=(
                                        policy_subanswer
                                        .policy_focus_text
                                    ),
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                    ),
                                )
                            )
                            if (
                                policy_only_bundle is None
                                or not policy_only_bundle.facts
                            ):
                                raise rea.ReportExplainRejected(
                                    "POLICY_EVIDENCE_REQUIRED"
                                )
                            report_question = (
                                policy_subanswer
                                .report_focus_text
                                or question
                            )
                            report_payload = (
                                rea._deterministic_mixed_report_payload(
                                    result_version=result_version,
                                    parent_result_version=(
                                        parent_result_version
                                    ),
                                    question=report_question,
                                    parent_payload=parent_payload,
                                    candidate_ref=(
                                        candidate_resolution
                                        .candidate_ref
                                        if candidate_resolution.status
                                        == "RESOLVED"
                                        else ""
                                    ),
                                    eligibility_artifact=(
                                        eligibility_artifact
                                    ),
                                    contract=contract,
                                )
                            )
                            policy_context = PolicyAnswerRenderContext(
                                result_version=result_version,
                                parent_result_version=(
                                    parent_result_version
                                ),
                                question_text=(
                                    policy_subanswer
                                    .policy_focus_text
                                ),
                                policy_scope_kind=(
                                    policy_subanswer
                                    .policy_scope_kind
                                ),
                                allow_fact_only_policy_answer=True,
                                extra_limitations=tuple(
                                    state.get(
                                        "policy_limitations",
                                        (),
                                    )
                                ),
                                major_catalog=(
                                    policy_major_catalog
                                ),
                                remove_classification_labels=(
                                    effective_mode
                                    == rea.MIXED_READONLY_EFFECTIVE_MODE
                                ),
                            )
                            answer_result = await presenter.answer(
                                model=model,
                                request=rea.ReportAnswerRequest(
                                    principal_id=principal_id,
                                    session_id=str(session_id),
                                    run_id=str(run_id),
                                    release_id=release_id,
                                    parent_result_version=str(
                                        parent_result_version
                                    ),
                                    question=(
                                        policy_subanswer
                                        .policy_focus_text
                                    ),
                                    facts_json=(
                                        policy_only_bundle
                                        .facts_json()
                                    ),
                                    conversation_context_json=(
                                        conversation_context_json
                                    ),
                                    answer_skeleton_json="[]",
                                    report_explain_contract_version=(
                                        contract.contract_version
                                    ),
                                    agent_execution_id=str(
                                        execution
                                        .agent_execution_id
                                    ),
                                ),
                                fact_bundle=policy_only_bundle,
                                context=policy_context,
                            )
                            if answer_result.failure_reason:
                                raise rea.ReportExplainRejected(
                                    answer_result.failure_reason
                                )
                            if answer_result.payload is None:
                                raise AssertionError(
                                    "valid policy answer missing payload"
                                )
                            policy_payload = (
                                rea._with_report_policy_routing(
                                    answer_result.payload,
                                    answer_mode=(
                                        rea.POLICY_ANSWER_MODE_LLM_ASSISTED
                                    ),
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                    ),
                                    reason_code=(
                                        policy_subanswer
                                        .mode_decision.reason_code
                                    ),
                                    mark_all_policy_blocks=True,
                                )
                            )
                            payload = (
                                rea._merge_report_and_policy_payloads(
                                    report_payload,
                                    policy_payload,
                                )
                            )
                            return {
                                "fact_bundle": (
                                    encode_fact_bundle(bundle)
                                    if bundle is not None
                                    else None
                                ),
                                "tool_calls_used": tool_calls_used,
                                "tool_traces": [
                                    encode_tool_trace(item)
                                    for item in traces
                                ],
                                "result_payload": payload,
                            }
                        deterministic_policy_mode = bool(
                            deterministic_policy_payload
                            is not None
                        )
                        if deterministic_policy_mode:
                            answer_fact_bundle = (
                                rea._report_only_fact_bundle(
                                    answer_bundle
                                )
                            )
                        else:
                            policy_model_query = (
                                policy_subanswer.policy_focus_text
                                if policy_subanswer is not None
                                else question
                            )
                            answer_fact_bundle = (
                                rea._policy_model_fact_bundle(
                                    rea._policy_answer_fact_bundle(
                                        answer_bundle
                                    ),
                                    query_text=policy_model_query,
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                        if policy_subanswer is not None
                                        else rea
                                        .POLICY_SCOPE_TARGETED_POLICY
                                    ),
                                )
                                if policy_attempted
                                and answer_bundle is not None
                                else answer_bundle
                            )
                        model_question = (
                            policy_subanswer.report_focus_text
                            if (
                                deterministic_policy_mode
                                and policy_subanswer is not None
                                and policy_subanswer
                                .report_focus_text
                            )
                            else question
                        )
                        answer_request = rea.ReportAnswerRequest(
                            principal_id=principal_id,
                            session_id=str(session_id),
                            run_id=str(run_id),
                            release_id=release_id,
                            parent_result_version=str(
                                parent_result_version
                            ),
                            question=model_question,
                            facts_json=(
                                answer_fact_bundle.facts_json()
                                if answer_fact_bundle is not None
                                else "[]"
                            ),
                            conversation_context_json=(
                                conversation_context_json
                            ),
                            answer_skeleton_json=(
                                rea._tier_skeleton_json(
                                    tier_skeleton
                                )
                                if tier_skeleton is not None
                                else "[]"
                            ),
                            report_explain_contract_version=(
                                contract.contract_version
                            ),
                            agent_execution_id=str(
                                execution.agent_execution_id
                            ),
                        )
                        allowed_fact_ids = (
                            tuple(tier_skeleton.required_fact_ids)
                            if tier_skeleton is not None
                            else None
                        )
                        prepare_draft = lambda draft: (
                            rea
                            ._without_candidate_eligibility_policy_blocks(
                                draft,
                                answer_bundle,
                            )
                            if policy_attempted
                            else draft
                        )
                        requires_policy_answer = (
                            policy_attempted
                            and not deterministic_policy_mode
                        )
                        if requires_policy_answer:
                            if model is None:
                                raise rea.ReportExplainRejected(
                                    "MODEL_UNAVAILABLE"
                                )
                            policy_context = (
                                PolicyAnswerRenderContext(
                                    result_version=(
                                        result_version
                                    ),
                                    parent_result_version=(
                                        parent_result_version
                                    ),
                                    question_text=question,
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                        if policy_subanswer
                                        is not None
                                        else rea
                                        .POLICY_SCOPE_TARGETED_POLICY
                                    ),
                                    required_fact_prefix=(
                                        rea._candidate_fact_prefix(
                                            candidate_resolution
                                            .candidate_ref
                                        )
                                        if candidate_resolution
                                        .status == "RESOLVED"
                                        else None
                                    ),
                                    allow_fact_only_policy_answer=(
                                        effective_mode
                                        != rea.MIXED_READONLY_EFFECTIVE_MODE
                                    ),
                                    remove_classification_labels=(
                                        effective_mode
                                        == rea.MIXED_READONLY_EFFECTIVE_MODE
                                    ),
                                    extra_limitations=tuple(
                                        state.get(
                                            "policy_limitations",
                                            (),
                                        )
                                    ),
                                    major_catalog=(
                                        policy_major_catalog
                                    ),
                                    tier_skeleton=(
                                        tier_skeleton
                                    ),
                                )
                            )
                            answer_result = await presenter.answer(
                                model=model,
                                request=answer_request,
                                fact_bundle=answer_fact_bundle,
                                context=policy_context,
                                allowed_fact_ids=allowed_fact_ids,
                                prepare_draft=prepare_draft,
                            )
                        else:
                            answer_result = await (
                                rea._answer_and_render_model_answer(
                                    model=model,
                                    request=answer_request,
                                    fact_bundle=(
                                        answer_fact_bundle
                                    ),
                                    allowed_fact_ids=(
                                        allowed_fact_ids
                                    ),
                                    prepare_draft=prepare_draft,
                                    render_answer=lambda prepared: (
                                        rea._render_model_answer(
                                            draft=prepared,
                                            fact_bundle=(
                                                answer_fact_bundle
                                            ),
                                            result_version=(
                                                result_version
                                            ),
                                            parent_result_version=(
                                                parent_result_version
                                            ),
                                            question_text=question,
                                            required_fact_prefix=(
                                                rea._candidate_fact_prefix(
                                                    candidate_resolution
                                                    .candidate_ref
                                                )
                                                if candidate_resolution
                                                .status
                                                == "RESOLVED"
                                                else None
                                            ),
                                            require_policy_evidence=(
                                                False
                                            ),
                                            allow_fact_only_policy_answer=(
                                                False
                                            ),
                                            allow_fact_only_report_answer=(
                                                not policy_attempted
                                                and rea
                                                ._DIRECT_MAJOR_LIST_QUESTION_PATTERN
                                                .search(question)
                                                is not None
                                            ),
                                            remove_classification_labels=(
                                                effective_mode
                                                == rea.MIXED_READONLY_EFFECTIVE_MODE
                                            ),
                                            extra_limitations=tuple(
                                                state.get(
                                                    "policy_limitations",
                                                    (),
                                                )
                                            ),
                                            tier_skeleton=(
                                                tier_skeleton
                                            ),
                                        )
                                    ),
                                )
                            )
                        policy_draft = answer_result.draft
                        if answer_result.failure_reason:
                            recovered_fact_id = (
                                rea._recoverable_policy_fact_id(
                                    draft=policy_draft,
                                    fact_bundle=(
                                        answer_fact_bundle
                                    ),
                                    failure_reason=(
                                        answer_result
                                        .failure_reason
                                    ),
                                )
                                if policy_attempted
                                else ""
                            )
                            can_recover = (
                                policy_attempted
                                and policy_found
                                and (
                                    bool(recovered_fact_id)
                                    or answer_result.failure_reason
                                    in rea._POLICY_STATUS_RECOVERY_REASONS
                                )
                            )
                            recovered = (
                                rea._deterministic_policy_answer_payload(
                                    result_version=(
                                        result_version
                                    ),
                                    parent_result_version=(
                                        parent_result_version
                                    ),
                                    fact_bundle=(
                                        answer_fact_bundle
                                    ),
                                    resolution=(
                                        candidate_resolution
                                    ),
                                    failure_reason=(
                                        answer_result
                                        .failure_reason
                                    ),
                                    query_text=(
                                        policy_subanswer
                                        .policy_focus_text
                                        if policy_subanswer
                                        is not None
                                        else question
                                    ),
                                    extra_limitations=tuple(
                                        state.get(
                                            "policy_limitations",
                                            (),
                                        )
                                    ),
                                    selected_fact_id=(
                                        recovered_fact_id
                                    ),
                                    degraded=True,
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                        if policy_subanswer
                                        is not None
                                        else rea.POLICY_SCOPE_TARGETED_POLICY
                                    ),
                                    remove_classification_labels=(
                                        effective_mode
                                        == rea.MIXED_READONLY_EFFECTIVE_MODE
                                    ),
                                )
                                if can_recover
                                else None
                            )
                            if recovered is None:
                                raise rea.ReportExplainRejected(
                                    answer_result.failure_reason
                                )
                            recovered = (
                                rea._with_report_policy_routing(
                                    recovered,
                                    answer_mode=(
                                        rea.POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                                    ),
                                    policy_scope_kind=(
                                        policy_subanswer
                                        .policy_scope_kind
                                        if policy_subanswer
                                        is not None
                                        else rea.POLICY_SCOPE_TARGETED_POLICY
                                    ),
                                    reason_code=(
                                        answer_result
                                        .failure_reason
                                    ),
                                    mark_all_policy_blocks=True,
                                )
                            )
                            if (
                                effective_mode
                                == rea.MIXED_READONLY_EFFECTIVE_MODE
                            ):
                                payload = (
                                    rea._merge_report_and_policy_payloads(
                                        rea._report_failure_payload(
                                            result_version=(
                                                result_version
                                            ),
                                            parent_result_version=(
                                                parent_result_version
                                            ),
                                            question=question,
                                            parent_payload=(
                                                parent_payload
                                            ),
                                            candidate_resolution=(
                                                candidate_resolution
                                            ),
                                            eligibility_artifact=(
                                                eligibility_artifact
                                            ),
                                            contract=contract,
                                            reason=(
                                                answer_result
                                                .failure_reason
                                            ),
                                        ),
                                        recovered,
                                    )
                                )
                            else:
                                payload = recovered
                        else:
                            if answer_result.payload is None:
                                raise AssertionError(
                                    "valid model answer missing payload"
                                )
                            payload = answer_result.payload
                            if (
                                deterministic_policy_payload
                                is not None
                            ):
                                payload = (
                                    rea._merge_report_and_policy_payloads(
                                        payload,
                                        deterministic_policy_payload,
                                    )
                                )
                            elif policy_subanswer is not None:
                                payload = (
                                    rea._with_report_policy_routing(
                                        payload,
                                        answer_mode=(
                                            rea.POLICY_ANSWER_MODE_LLM_ASSISTED
                                        ),
                                        policy_scope_kind=(
                                            policy_subanswer
                                            .policy_scope_kind
                                        ),
                                        reason_code=(
                                            policy_subanswer
                                            .mode_decision
                                            .reason_code
                                        ),
                                    )
                                )
                    except AgentCallInProgress:
                        raise
                    except rea.ReportExplainUnavailable as exc:
                        if (
                            exc.reason
                            == AGENT_CALL_IN_PROGRESS
                        ):
                            raise AgentCallInProgress(
                                AGENT_CALL_IN_PROGRESS
                            ) from exc
                        payload = failed_payload(exc.reason)
                    except rea.ReportExplainRejected as exc:
                        payload = failed_payload(exc.reason)
                    except TimeoutError:
                        payload = failed_payload(
                            "MODEL_TIMEOUT"
                        )
                    except Exception:
                        payload = failed_payload(
                            "MODEL_UNAVAILABLE"
                        )
        return {
            "fact_bundle": (
                encode_fact_bundle(bundle)
                if bundle is not None
                else None
            ),
            "tool_calls_used": tool_calls_used,
            "tool_traces": [
                encode_tool_trace(item) for item in traces
            ],
            "result_payload": payload,
        }

    @trace_agent_node(
        AGENT_GRAPH_REPORT_EXPLANATION,
        "finalize",
    )
    async def finalize_node(
        state: _DurableReportState,
    ) -> _DurableReportState:
        await tools.assert_active()
        payload = state.get("result_payload")
        if not isinstance(payload, Mapping):
            payload = fallback(
                "REPORT_EXPLAIN_GRAPH_INVALID"
            )
        projected = dict(payload)
        if (
            effective_mode is not None
            and precomputed_payload is None
        ):
            projected = (
                rea._project_readonly_explanation_payload(
                    projected,
                    effective_mode=effective_mode,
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
                        contract.contract_version
                    ),
                )
            )
        projected[
            "report_explain_contract_version"
        ] = contract.contract_version
        if precomputed_payload is None:
            projected = await rea.apply_supported_followups(
                projected,
                parent_payload=parent_payload,
                question=question,
                conversation_context=conversation_context,
                release_id=release_id,
                scope=scope,
                policy_retriever=policy_retriever,
            )
        try:
            normalized_payload = json.loads(
                json.dumps(
                    projected,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                    allow_nan=False,
                )
            )
        except (TypeError, ValueError) as exc:
            raise AgentExecutionError(
                "AGENT_STATE_INVALID",
                "final report payload must be JSON serializable",
            ) from exc
        return {"result_payload": normalized_payload}

    def route_after_prepare(
        state: _DurableReportState,
    ) -> str:
        if state.get("result_payload") is not None:
            return "finalize"
        if state.get("failure_reason"):
            return "compose_answer"
        return "plan"

    def route_after_plan(
        state: _DurableReportState,
    ) -> str:
        if state.get("failure_reason"):
            return "compose_answer"
        if state.get("pending_calls"):
            return "execute_tools"
        return "compose_answer"

    def route_after_tools(
        state: _DurableReportState,
    ) -> str:
        if state.get("failure_reason"):
            return "compose_answer"
        if (
            tier_skeleton is not None
            and state.get("candidate_bundle_used")
        ):
            return "compose_answer"
        if int(state.get("decision_rounds", 0)) < MAX_TOOL_ROUNDS:
            return "plan"
        return "compose_answer"

    config = {
        "configurable": {
            "thread_id": execution.checkpoint_thread_id,
        }
    }
    async with FencedAgentCheckpointSaver.from_execution(
        dsn,
        agent_execution_id=execution.agent_execution_id,
        lease=lease,
    ) as saver:
        await saver.setup()
        graph = StateGraph(_DurableReportState)
        graph.add_node("prepare", prepare_node)
        graph.add_node("plan", plan_node)
        graph.add_node("execute_tools", execute_tools_node)
        graph.add_node(
            "compose_answer",
            compose_answer_node,
        )
        graph.add_node("finalize", finalize_node)
        graph.set_entry_point("prepare")
        graph.add_conditional_edges(
            "prepare",
            route_after_prepare,
            {
                "plan": "plan",
                "compose_answer": "compose_answer",
                "finalize": "finalize",
            },
        )
        graph.add_conditional_edges(
            "plan",
            route_after_plan,
            {
                "execute_tools": "execute_tools",
                "compose_answer": "compose_answer",
            },
        )
        graph.add_conditional_edges(
            "execute_tools",
            route_after_tools,
            {
                "plan": "plan",
                "compose_answer": "compose_answer",
            },
        )
        graph.add_edge("compose_answer", "finalize")
        graph.add_edge("finalize", END)
        compiled = graph.compile(
            checkpointer=saver,
            name=execution.graph_name,
        )
        try:
            snapshot = await compiled.aget_state(config)
        except AgentExecutionError:
            raise
        except Exception as exc:
            raise AgentExecutionError(
                AGENT_CHECKPOINT_MISSING,
                "agent checkpoint could not be loaded",
            ) from exc
        has_checkpoint = bool(
            snapshot
            and isinstance(snapshot.values, Mapping)
            and snapshot.values.get("schema_version")
        )
        if (
            not has_checkpoint
            and execution.status != "COMPLETED"
        ):
            async with await AsyncConnection.connect(
                dsn,
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
            ) as conn:
                has_operations = (
                    await AgentExecutionRepository()
                    .has_tool_operations(
                        conn,
                        agent_execution_id=(
                            execution.agent_execution_id
                        ),
                    )
                )
            if has_operations:
                raise AgentExecutionError(
                    AGENT_CHECKPOINT_MISSING,
                    "tool operations exist without a checkpoint",
                )
        if has_checkpoint:
            schema_version = str(
                snapshot.values.get("schema_version") or ""
            )
            if (
                schema_version
                != AGENT_STATE_SCHEMA_VERSION
            ):
                raise AgentExecutionError(
                    AGENT_CHECKPOINT_INCOMPATIBLE,
                    "checkpoint state schema is incompatible",
                )
            if snapshot.next:
                final_state = await compiled.ainvoke(
                    None,
                    config,
                )
            else:
                final_state = dict(snapshot.values)
        else:
            if execution.status == "COMPLETED":
                raise AgentExecutionError(
                    AGENT_CHECKPOINT_MISSING,
                    "completed execution has no checkpoint",
                )
            final_state = await compiled.ainvoke(
                _initial_state(),
                config,
            )
    payload = final_state.get("result_payload")
    if not isinstance(payload, Mapping):
        raise AgentExecutionError(
            "AGENT_STATE_INVALID",
            "durable report graph has no final payload",
        )
    if execution.status == "COMPLETED":
        await tools.assert_lease()
    else:
        await tools.assert_active()
    duration_samples = final_state.get(
        "node_duration_samples"
    )
    await persist_agent_node_duration_samples(
        dsn,
        run_id=run_id,
        agent_execution_id=execution.agent_execution_id,
        graph_name=execution.graph_name,
        samples=(
            duration_samples
            if isinstance(duration_samples, list)
            else ()
        ),
    )
    traces = tuple(
        decode_tool_trace(item)
        for item in final_state.get("tool_traces") or ()
        if isinstance(item, Mapping)
    )
    return rea.ReportExplanationOutcome(
        payload=dict(payload),
        decision_rounds=int(
            final_state.get("decision_rounds", 0)
        ),
        tool_calls_used=int(
            final_state.get("tool_calls_used", 0)
        ),
        tool_trace=traces,
    )
