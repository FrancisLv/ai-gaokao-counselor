"""独立政策问答的持久化图、工具复用与恢复入口。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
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
    AGENT_GRAPH_POLICY_ANSWER,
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
from app.run_lifecycle.policy_answer_presenter import (
    DEFAULT_POLICY_ANSWER_PRESENTER,
    PolicyAnswerPresenter,
    PolicyAnswerRenderContext,
)
from app.run_lifecycle import policy_answer as pa
from app.run_lifecycle import report_explain_agent as rea
from app.run_lifecycle.policy_answer_routing import (
    POLICY_ANSWER_MODE_DETERMINISTIC,
    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK,
    POLICY_ANSWER_MODE_LLM_ASSISTED,
)
from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_VALUES,
    resolve_policy_scope_decision,
)
from app.run_lifecycle.readonly_inquiry import (
    EFFECTIVE_MODE_POLICY_QA,
    ReadonlyInquiryResolution,
)
from app.observability import (
    emit_agent_tool_span,
    trace_agent_node,
)
from app.run_lifecycle.report_explain_contract import (
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
)
from app.run_lifecycle.report_explain_durable import (
    decode_fact_bundle,
    decode_tool_trace,
    encode_fact_bundle,
    encode_tool_trace,
)
from rag.policy_retrieval import sanitize_policy_search_query


_POLICY_RESULT_KIND = "policy_search_outcome"


class _DurablePolicyAnswerState(TypedDict, total=False):
    schema_version: str
    prepared: bool
    search_outcome: dict[str, Any] | None
    tool_trace: dict[str, Any] | None
    result_payload: dict[str, Any] | None
    node_duration_samples: list[dict[str, Any]]


class _DurablePolicyToolLedger:
    """把确定性政策检索绑定到执行账本，恢复时直接重放终态。"""

    def __init__(
        self,
        *,
        dsn: str,
        execution: AgentExecutionRecord,
        lease: RunLeaseFence,
        release_id: str,
        principal_id: str,
        run_id: str,
        policy_tool: rea.ReportPolicyTool,
    ) -> None:
        self._dsn = dsn
        self._execution = execution
        self._lease = lease
        self._release_id = release_id
        self._principal_id = principal_id
        self._run_id = run_id
        self._policy_tool = policy_tool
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

    async def search(
        self,
        *,
        call: rea.ReportToolCall,
        query_text: str,
    ) -> tuple[
        rea._PolicySearchOutcome | None,
        rea.ReportToolTrace | None,
        str,
    ]:
        tool = self._registry.require_executable(call.name)
        request = ToolOperationRequest(
            agent_execution_id=(
                self._execution.agent_execution_id
            ),
            node_name="prepare",
            decision_round=0,
            call_ordinal=0,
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
        if should_execute:
            started_ns = time_ns()
            started = perf_counter()
            try:
                outcome = await self._policy_tool.search(call)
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
                trace_status, trace_error = (
                    rea._policy_trace_status(outcome)
                )
                trace = rea.ReportToolTrace(
                    tool_name=rea._trace_tool_name(call.name),
                    candidate_ref="",
                    status=trace_status,
                    duration_ms=rea._elapsed_ms(started),
                    evidence_ids=rea._trace_evidence_ids(
                        outcome.bundle
                    ),
                    error_code=trace_error,
                    arguments={
                        "query_text": (
                            sanitize_policy_search_query(
                                query_text
                            )
                        ),
                    },
                    decision_round=0,
                    query_origin="USER_ORIGINAL",
                )
                status = "SUCCEEDED"
                error_code = ""
                payload = {
                    "result_kind": _POLICY_RESULT_KIND,
                    "status": outcome.status,
                    "bundle": encode_fact_bundle(
                        outcome.bundle
                    ),
                    "limitation": outcome.limitation,
                    "failure_reason": (
                        outcome.failure_reason
                    ),
                    "degraded_reason": (
                        outcome.degraded_reason
                    ),
                    "trace": encode_tool_trace(trace),
                }
            async with await AsyncConnection.connect(
                self._dsn,
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
            ) as conn:
                completed = (
                    await self._repository
                    .finish_tool_operation(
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
                error_code=str(
                    completed.error_code or ""
                ),
                start_time_ns=started_ns,
                arguments=dict(request.arguments),
                principal_id=self._principal_id,
                run_id=self._run_id,
                query_origin="USER_ORIGINAL",
            )
        else:
            completed = operation
        return self._decode_operation(completed)

    @staticmethod
    def _decode_operation(
        operation,
    ) -> tuple[
        rea._PolicySearchOutcome | None,
        rea.ReportToolTrace | None,
        str,
    ]:
        if operation.status != "SUCCEEDED":
            return (
                None,
                None,
                str(
                    operation.error_code
                    or "TOOL_EXECUTION_FAILED"
                ),
            )
        payload = operation.result_payload
        if not isinstance(payload, Mapping):
            raise AgentExecutionError(
                "TOOL_RESULT_INVALID",
                "policy search result is missing",
            )
        bundle = decode_fact_bundle(payload.get("bundle"))
        outcome = rea._PolicySearchOutcome(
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
        )
        raw_trace = payload.get("trace")
        trace = (
            decode_tool_trace(raw_trace)
            if isinstance(raw_trace, Mapping)
            else None
        )
        return outcome, trace, ""


def _initial_state() -> _DurablePolicyAnswerState:
    return {
        "schema_version": AGENT_STATE_SCHEMA_VERSION,
        "prepared": False,
        "search_outcome": None,
        "tool_trace": None,
        "result_payload": None,
        "node_duration_samples": [],
    }


def _json_object(
    payload: Mapping[str, Any],
    *,
    label: str,
) -> dict[str, Any]:
    try:
        normalized = json.loads(
            json.dumps(
                dict(payload),
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
                allow_nan=False,
            )
        )
    except (TypeError, ValueError) as exc:
        raise AgentExecutionError(
            "AGENT_STATE_INVALID",
            f"{label} must be JSON serializable",
        ) from exc
    if not isinstance(normalized, dict):
        raise AgentExecutionError(
            "AGENT_STATE_INVALID",
            f"{label} must be a JSON object",
        )
    return normalized


async def run_durable_policy_answer(
    *,
    dsn: str,
    execution: AgentExecutionRecord,
    lease: RunLeaseFence,
    model: rea.ReportExplanationModel | None,
    policy_retriever: rea.ReportPolicyRetriever | None,
    major_catalog: MajorCatalog | None = None,
    result_version: UUID,
    run_id: UUID,
    principal_id: str,
    session_id: UUID,
    release_id: str,
    query_text: str,
    resolution: ReadonlyInquiryResolution,
    school_name: str = "",
    applicable_as_of: date | None = None,
    conversation_context: Mapping[str, Any] | None = None,
    report_explain_contract_version: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
    policy_answer_presenter: (
        PolicyAnswerPresenter | None
    ) = None,
) -> pa.PolicyAnswerOutcome:
    """在官方 checkpoint 上执行 prepare -> compose_answer -> finalize。"""
    presenter = (
        policy_answer_presenter
        or DEFAULT_POLICY_ANSWER_PRESENTER
    )
    validate_agent_execution_identity(
        execution,
        graph_name=AGENT_GRAPH_POLICY_ANSWER,
        graph_version=AGENT_GRAPH_VERSION_V1,
        state_schema_version=AGENT_STATE_SCHEMA_VERSION,
    )
    if result_version != execution.result_version:
        raise ValueError(
            "durable result_version must match execution"
        )
    if (
        resolution.effective_mode != EFFECTIVE_MODE_POLICY_QA
        or not resolution.policy_required
    ):
        raise ValueError("POLICY_ANSWER_MODE_INVALID")
    if resolution.clarification is not None:
        raise ValueError(
            "POLICY_ANSWER_CLARIFICATION_UNRESOLVED"
        )
    if not resolution.resolved_school_id:
        raise ValueError("POLICY_ANSWER_SCHOOL_REQUIRED")
    scope = rea._validated_policy_scope(dict(resolution.scope))
    if scope is None:
        raise ValueError("POLICY_ANSWER_SCOPE_INVALID")
    policy_scope_kind = (
        str(resolution.policy_scope_kind or "")
        .strip()
        .upper()
    )
    if policy_scope_kind not in POLICY_SCOPE_VALUES:
        policy_scope_kind = (
            resolve_policy_scope_decision(
                query_text,
                resolved_candidate_ref=(
                    resolution.resolved_candidate_ref
                ),
            ).final_kind
        )
    candidate_resolution = rea.CandidateResolution(
        status="RESOLVED",
        candidate_ref="",
        candidate_labels=(
            (school_name.strip(),)
            if school_name.strip()
            else ()
        ),
        school_id=resolution.resolved_school_id,
    )
    registry = rea.ReportEvidenceRegistry(
        release_id=release_id,
        payload={},
    )
    policy_tool = rea.ReportPolicyTool(
        retriever=policy_retriever,
        principal_id=principal_id,
        release_id=release_id,
        scope=dict(resolution.scope),
        resolution=candidate_resolution,
        applicable_as_of=applicable_as_of,
        registry=registry,
        candidate_major_group=rea._policy_question_major_group(
            query_text
        ),
        bound_query_text=query_text,
        policy_scope_kind=policy_scope_kind,
    )
    tools = _DurablePolicyToolLedger(
        dsn=dsn,
        execution=execution,
        lease=lease,
        release_id=release_id,
        principal_id=principal_id,
        run_id=str(run_id),
        policy_tool=policy_tool,
    )
    call = rea.ReportToolCall(
        name=rea.POLICY_SEARCH_TOOL_NAME,
        arguments={
            "query_text": query_text.strip()[:500],
        },
    )

    @trace_agent_node(
        AGENT_GRAPH_POLICY_ANSWER,
        "prepare",
    )
    async def prepare_node(
        state: _DurablePolicyAnswerState,
    ) -> _DurablePolicyAnswerState:
        await tools.assert_active()
        outcome, trace, error_code = await tools.search(
            call=call,
            query_text=query_text,
        )
        if outcome is None:
            return {
                "prepared": True,
                "search_outcome": None,
                "tool_trace": None,
                "result_payload": _json_object(
                    pa._insufficient_policy_answer(
                        result_version=result_version,
                        run_id=run_id,
                        status="UNAVAILABLE",
                        failure_reason=error_code,
                        degraded_reason="",
                        limitation="",
                        personal_eligibility_requested=(
                            resolution
                            .personal_eligibility_requested
                        ),
                        policy_scope_kind=policy_scope_kind,
                        routing_reason=error_code,
                    ),
                    label="policy answer payload",
                ),
            }
        policy_bundle = (
            pa._policy_answer_bundle_with_candidate_identity(
                outcome.bundle,
                resolution=resolution,
                school_name=school_name,
            )
        )
        return {
            "prepared": True,
            "search_outcome": _json_object(
                {
                    "status": outcome.status,
                    "bundle": encode_fact_bundle(
                        policy_bundle
                    ),
                    "limitation": outcome.limitation,
                    "failure_reason": (
                        outcome.failure_reason
                    ),
                    "degraded_reason": (
                        outcome.degraded_reason
                    ),
                },
                label="policy search outcome",
            ),
            "tool_trace": (
                encode_tool_trace(trace)
                if trace is not None
                else None
            ),
        }

    @trace_agent_node(
        AGENT_GRAPH_POLICY_ANSWER,
        "compose_answer",
    )
    async def compose_answer_node(
        state: _DurablePolicyAnswerState,
    ) -> _DurablePolicyAnswerState:
        await tools.assert_active()
        if state.get("result_payload") is not None:
            return {}
        raw_outcome = state.get("search_outcome")
        if not isinstance(raw_outcome, Mapping):
            return {
                "result_payload": _json_object(
                    pa._insufficient_policy_answer(
                        result_version=result_version,
                        run_id=run_id,
                        status="UNAVAILABLE",
                        failure_reason=(
                            "POLICY_SEARCH_RESULT_MISSING"
                        ),
                        degraded_reason="",
                        limitation="",
                        personal_eligibility_requested=(
                            resolution
                            .personal_eligibility_requested
                        ),
                        policy_scope_kind=policy_scope_kind,
                        routing_reason=(
                            "POLICY_SEARCH_RESULT_MISSING"
                        ),
                    ),
                    label="policy answer payload",
                )
            }
        bundle = decode_fact_bundle(
            raw_outcome.get("bundle")
        )
        outcome = rea._PolicySearchOutcome(
            status=str(raw_outcome.get("status") or ""),
            bundle=bundle
            or rea.ReportFactBundle((), (), ()),
            limitation=str(
                raw_outcome.get("limitation") or ""
            ),
            failure_reason=str(
                raw_outcome.get("failure_reason") or ""
            ),
            degraded_reason=str(
                raw_outcome.get("degraded_reason") or ""
            ),
        )
        if rea._policy_cross_year_reuse_boundary_question(
            query_text
        ):
            rendered = {
                "result_version": str(result_version),
                "result_kind": "EXPLAIN_RESULT",
                "parent_result_version": str(
                    pa._UNKNOWN_PARENT_VERSION
                ),
                "answer": (
                    rea._POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT
                ),
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": (
                        rea._POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT
                    ),
                    "fact_refs": [],
                    "evidence_ids": [],
                }],
                "candidate_refs": [],
                "fact_refs": [],
                "citations": [],
                "limitations": [],
                "suggested_followups": [],
                "suggested_actions": [],
                "degraded": False,
                "degradation_reason": "",
            }
            payload = (
                pa._apply_eligibility_action_target(
                    pa._policy_answer_from_rendered(
                        rendered=rendered,
                        result_version=result_version,
                        run_id=run_id,
                        status=(
                            pa.POLICY_ANSWER_STATUS_ANSWERED
                        ),
                        degraded=False,
                        degradation_reason="",
                        answer_mode=(
                            POLICY_ANSWER_MODE_DETERMINISTIC
                        ),
                        policy_scope_kind=policy_scope_kind,
                        routing_reason=(
                            "CROSS_YEAR_REUSE_BOUNDARY"
                        ),
                        personal_eligibility_requested=(
                            resolution
                            .personal_eligibility_requested
                        ),
                    ),
                    resolution,
                )
            )
            return {
                "result_payload": _json_object(
                    payload,
                    label="policy answer payload",
                )
            }
        if outcome.status != "FOUND":
            payload = pa._insufficient_policy_answer(
                result_version=result_version,
                run_id=run_id,
                status=outcome.status,
                failure_reason=outcome.failure_reason,
                degraded_reason=outcome.degraded_reason,
                limitation=outcome.limitation,
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
                policy_scope_kind=policy_scope_kind,
                routing_reason=(
                    outcome.failure_reason
                    or (
                        "NO_POLICY_EVIDENCE"
                        if outcome.status == "NO_EVIDENCE"
                        else outcome.status
                    )
                ),
            )
            payload = pa._apply_eligibility_action_target(
                payload,
                resolution,
            )
            return {
                "result_payload": _json_object(
                    payload,
                    label="policy answer payload",
                )
            }
        if not outcome.bundle.facts:
            payload = pa._insufficient_policy_answer(
                result_version=result_version,
                run_id=run_id,
                status="SCOPE_MISMATCH",
                failure_reason="POLICY_EVIDENCE_REQUIRED",
                degraded_reason=outcome.degraded_reason,
                limitation=outcome.limitation,
                answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
                policy_scope_kind=policy_scope_kind,
                routing_reason="POLICY_EVIDENCE_REQUIRED",
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
            )
            payload = pa._apply_eligibility_action_target(
                payload,
                resolution,
            )
            return {
                "result_payload": _json_object(
                    payload,
                    label="policy answer payload",
                )
            }

        deterministic_candidate = (
            rea._deterministic_policy_answer_payload(
                result_version=result_version,
                parent_result_version=(
                    pa._UNKNOWN_PARENT_VERSION
                ),
                fact_bundle=outcome.bundle,
                resolution=candidate_resolution,
                failure_reason="",
                query_text=query_text,
                extra_limitations=(
                    (outcome.limitation,)
                    if outcome.limitation
                    else ()
                ),
                degraded=False,
                policy_scope_kind=policy_scope_kind,
                remove_classification_labels=True,
            )
        )
        mode_decision = pa._policy_answer_mode_decision(
            resolution=resolution,
            policy_scope_kind=policy_scope_kind,
            query_text=query_text,
            retrieval_status=outcome.status,
            retrieval_degraded=bool(
                outcome.degraded_reason or outcome.truncated
            ),
            bundle=outcome.bundle,
            deterministic_payload_available=(
                deterministic_candidate is not None
            ),
        )
        if (
            mode_decision.answer_mode
            == POLICY_ANSWER_MODE_DETERMINISTIC
        ):
            payload = pa._apply_eligibility_action_target(
                pa._policy_answer_from_rendered(
                    rendered=deterministic_candidate,
                    result_version=result_version,
                    run_id=run_id,
                    status=pa.POLICY_ANSWER_STATUS_ANSWERED,
                    degraded=False,
                    degradation_reason="",
                    answer_mode=(
                        POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=policy_scope_kind,
                    routing_reason=mode_decision.reason_code,
                    personal_eligibility_requested=(
                        resolution.personal_eligibility_requested
                    ),
                ),
                resolution,
            )
            return {
                "result_payload": _json_object(
                    payload,
                    label="policy answer payload",
                )
            }

        failure_reason = ""
        model_bundle = rea._policy_model_fact_bundle(
            outcome.bundle,
            query_text=query_text,
            policy_scope_kind=policy_scope_kind,
        )
        if model_bundle is None:
            model_bundle = outcome.bundle
        required_policy_fact_ids = (
            tuple(
                fact.fact_id
                for fact in outcome.bundle.facts
                if fact.fact_id.startswith(
                    "policy.evidence."
                )
            )
            if policy_scope_kind
            == rea.POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
            else ()
        )
        if model is None:
            failure_reason = (
                "READONLY_MODEL_NOT_CONFIGURED"
            )
        major_catalog_snapshot: (
            MajorCatalogSnapshot | None
        ) = None
        if model is not None and major_catalog is not None:
            try:
                major_catalog_snapshot = (
                    await major_catalog.snapshot(
                        int(scope.application_year or 0)
                    )
                )
            except (
                MajorCatalogUnavailable,
                TypeError,
                ValueError,
            ):
                failure_reason = (
                    "MAJOR_CATALOG_UNAVAILABLE"
                )
        if model is not None and not failure_reason:
            render_context = PolicyAnswerRenderContext(
                result_version=result_version,
                parent_result_version=(
                    pa._UNKNOWN_PARENT_VERSION
                ),
                question_text=query_text,
                policy_scope_kind=policy_scope_kind,
                required_policy_fact_ids=(
                    required_policy_fact_ids
                ),
                allow_fact_only_policy_answer=True,
                extra_limitations=(
                    (outcome.limitation,)
                    if outcome.limitation
                    else ()
                ),
                remove_classification_labels=True,
                major_catalog=major_catalog_snapshot,
            )
            try:
                answer_result = await presenter.answer(
                    model=model,
                    request=rea.ReportAnswerRequest(
                        principal_id=principal_id,
                        session_id=str(session_id),
                        run_id=str(run_id),
                        release_id=release_id,
                        parent_result_version="",
                        question=query_text,
                        facts_json=model_bundle.facts_json(),
                        conversation_context_json=json.dumps(
                            dict(conversation_context or {}),
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                        report_explain_contract_version=(
                            report_explain_contract_version
                        ),
                        agent_execution_id=str(
                            execution.agent_execution_id
                        ),
                    ),
                    fact_bundle=model_bundle,
                    context=render_context,
                )
                if answer_result.failure_reason:
                    if (
                        answer_result.failure_reason
                        != rea._REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
                    ):
                        raise rea.ReportExplainRejected(
                            answer_result.failure_reason
                        )
                    rendered = presenter.present(
                        draft=answer_result.draft,
                        fact_bundle=model_bundle,
                        context=replace(
                            render_context,
                            required_policy_fact_ids=(),
                        ),
                    )
                    rendered = (
                        rea._complete_school_wide_policy_payload(
                            rendered=rendered,
                            fact_bundle=outcome.bundle,
                            required_policy_fact_ids=(
                                required_policy_fact_ids
                            ),
                        )
                    )
                else:
                    rendered = answer_result.payload
                    if rendered is None:
                        raise AssertionError(
                            "valid policy answer missing payload"
                        )
                    if (
                        policy_scope_kind
                        == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
                    ):
                        rendered = (
                            rea._complete_school_wide_policy_payload(
                                rendered=rendered,
                                fact_bundle=outcome.bundle,
                                required_policy_fact_ids=(
                                    required_policy_fact_ids
                                ),
                            )
                        )
                if (
                    policy_scope_kind
                    == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
                ):
                    required_fact_ids = {
                        fact.fact_id
                        for fact in outcome.bundle.facts
                        if fact.fact_id.startswith(
                            "policy.evidence."
                        )
                    }
                    rendered_fact_ids = {
                        str(fact_id)
                        for block in rendered.get(
                            "blocks", ()
                        )
                        if isinstance(block, Mapping)
                        for fact_id in block.get(
                            "fact_refs", ()
                        )
                    }
                    if not required_fact_ids.issubset(
                        rendered_fact_ids
                    ):
                        raise rea.ReportExplainRejected(
                            "MODEL_OUTPUT_POLICY_SCOPE_INCOMPLETE"
                        )
                if outcome.degraded_reason:
                    payload = (
                        pa._policy_answer_from_rendered(
                            rendered=rendered,
                            result_version=result_version,
                            run_id=run_id,
                            status=(
                                pa.POLICY_ANSWER_STATUS_PARTIAL
                            ),
                            degraded=True,
                            degradation_reason=(
                                outcome.degraded_reason
                            ),
                            answer_mode=(
                                POLICY_ANSWER_MODE_LLM_ASSISTED
                            ),
                            policy_scope_kind=policy_scope_kind,
                            routing_reason=(
                                mode_decision.reason_code
                            ),
                            personal_eligibility_requested=(
                                resolution
                                .personal_eligibility_requested
                            ),
                        )
                    )
                else:
                    payload = (
                        pa._policy_answer_from_rendered(
                            rendered=rendered,
                            result_version=result_version,
                            run_id=run_id,
                            status=(
                                pa.POLICY_ANSWER_STATUS_ANSWERED
                            ),
                            degraded=False,
                            degradation_reason="",
                            answer_mode=(
                                POLICY_ANSWER_MODE_LLM_ASSISTED
                            ),
                            policy_scope_kind=policy_scope_kind,
                            routing_reason=(
                                mode_decision.reason_code
                            ),
                            personal_eligibility_requested=(
                                resolution
                                .personal_eligibility_requested
                            ),
                        )
                    )
                payload = (
                    pa._apply_eligibility_action_target(
                        payload,
                        resolution,
                    )
                )
                return {
                    "result_payload": _json_object(
                        payload,
                        label="policy answer payload",
                    )
                }
            except AgentCallInProgress:
                raise
            except rea.ReportExplainUnavailable as exc:
                if (
                    exc.reason == AGENT_CALL_IN_PROGRESS
                ):
                    raise AgentCallInProgress(
                        AGENT_CALL_IN_PROGRESS
                    ) from exc
                failure_reason = (
                    exc.reason or "MODEL_UNAVAILABLE"
                )
            except TimeoutError:
                failure_reason = "MODEL_TIMEOUT"
            except Exception as exc:
                failure_reason = (
                    str(
                        getattr(exc, "reason", "")
                        or ""
                    ).strip()
                    or type(exc).__name__
                )

        if deterministic_candidate is None:
            payload = pa._insufficient_policy_answer(
                result_version=result_version,
                run_id=run_id,
                status="INSUFFICIENT_EVIDENCE",
                failure_reason=failure_reason,
                degraded_reason=outcome.degraded_reason,
                limitation=outcome.limitation,
                answer_mode=(
                    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                ),
                policy_scope_kind=policy_scope_kind,
                routing_reason=(
                    failure_reason
                    or outcome.degraded_reason
                    or "POLICY_DETERMINISTIC_FALLBACK"
                ),
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
            )
        else:
            payload = pa._policy_answer_from_rendered(
                rendered=deterministic_candidate,
                result_version=result_version,
                run_id=run_id,
                status=(
                    pa.POLICY_ANSWER_STATUS_PARTIAL
                    if outcome.degraded_reason
                    else pa.POLICY_ANSWER_STATUS_ANSWERED
                ),
                degraded=bool(
                    failure_reason
                    or outcome.degraded_reason
                ),
                degradation_reason=(
                    outcome.degraded_reason
                    or failure_reason
                    or "POLICY_DETERMINISTIC_FALLBACK"
                ),
                answer_mode=(
                    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                ),
                policy_scope_kind=policy_scope_kind,
                routing_reason=(
                    failure_reason
                    or outcome.degraded_reason
                    or "POLICY_DETERMINISTIC_FALLBACK"
                ),
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
            )
        payload = pa._apply_eligibility_action_target(
            payload,
            resolution,
        )
        return {
            "result_payload": _json_object(
                payload,
                label="policy answer payload",
            )
        }

    @trace_agent_node(
        AGENT_GRAPH_POLICY_ANSWER,
        "finalize",
    )
    async def finalize_node(
        state: _DurablePolicyAnswerState,
    ) -> _DurablePolicyAnswerState:
        await tools.assert_active()
        payload = state.get("result_payload")
        if not isinstance(payload, Mapping):
            payload = pa._insufficient_policy_answer(
                result_version=result_version,
                run_id=run_id,
                status="INSUFFICIENT_EVIDENCE",
                failure_reason=(
                    "POLICY_ANSWER_GRAPH_INVALID"
                ),
                degraded_reason="",
                limitation="",
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
                policy_scope_kind=policy_scope_kind,
                routing_reason="POLICY_ANSWER_GRAPH_INVALID",
            )
        return {
            "result_payload": _json_object(
                payload,
                label="policy answer payload",
            )
        }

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
        graph = StateGraph(_DurablePolicyAnswerState)
        graph.add_node("prepare", prepare_node)
        graph.add_node("compose_answer", compose_answer_node)
        graph.add_node("finalize", finalize_node)
        graph.set_entry_point("prepare")
        graph.add_edge("prepare", "compose_answer")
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
            if (
                str(
                    snapshot.values.get(
                        "schema_version"
                    )
                    or ""
                )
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
            "durable policy graph has no final payload",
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
    raw_trace = final_state.get("tool_trace")
    trace = (
        decode_tool_trace(raw_trace)
        if isinstance(raw_trace, Mapping)
        else None
    )
    return pa.PolicyAnswerOutcome(
        payload=dict(payload),
        tool_calls_used=1,
        tool_trace=(
            (trace,) if trace is not None else ()
        ),
    )
