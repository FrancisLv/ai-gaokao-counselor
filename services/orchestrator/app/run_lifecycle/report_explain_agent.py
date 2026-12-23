"""报告概览受控解释 Agent：白名单工具、有限轮次和事实槽位渲染。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import re
from typing import Any, Protocol, TypedDict
from uuid import UUID

import grpc
from google.protobuf.json_format import MessageToDict
from langgraph.graph import END, StateGraph

from api.common.v1 import common_pb2
from api.llmgw.v1 import llmgw_pb2, llmgw_pb2_grpc
from app.run_lifecycle.models import ReportExplanationCitationView
from app.run_lifecycle.report_explain_contract import (
    ALLOWED_TOOL_FOCUSES,
    ALLOWED_TOOL_NAMES,
    ANSWER_PROMPT_KEY,
    ANSWER_PROMPT_VERSION,
    ANSWER_SCHEMA_KEY,
    ANSWER_SCHEMA_VERSION,
    AVAILABLE_TOOLS_JSON,
    MAX_TOOL_CALLS,
    MAX_TOOL_CALLS_PER_ROUND,
    MAX_TOOL_ROUNDS,
    PLAN_PROMPT_KEY,
    PLAN_PROMPT_VERSION,
    PLAN_SCHEMA_KEY,
    PLAN_SCHEMA_VERSION,
    REPORT_EXPLAIN_ROLE,
    answer_schema,
    plan_schema,
)
from app.run_lifecycle.report_explanation import (
    build_deterministic_report_explanation,
    citation_view_from_payload,
)


_FACT_PLACEHOLDER = re.compile(r"\[\[fact:([A-Za-z0-9_.:-]+)\]\]")
_DIGIT = re.compile(r"[0-9０-９]")
_UNIVERSITY_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z]{2,30}(?:大学|学院)"
)
_GUARANTEE_PATTERNS = (
    "保证录取",
    "包录取",
    "一定录取",
    "必录取",
    "100%录取",
    "100％录取",
)
_ELIGIBILITY_ASSERTION_PATTERNS = (
    "可以报考",
    "可报考",
    "能够报考",
    "符合报考条件",
    "不能报考",
    "不可报考",
    "不予报考",
    "不符合报考条件",
    "资格通过",
    "资格合格",
    "资格不合格",
)
_MODEL_BLOCK_KINDS = frozenset({"SUMMARY", "REASON", "FACT"})
_MODEL_STATUSES = frozenset({
    "ANSWERED",
    "CLARIFICATION_REQUIRED",
    "INSUFFICIENT_EVIDENCE",
})
_MANDATORY_LIMITATION_FACTS = (
    "report.risk_notice",
    "report.no_admission_guarantee",
    "report.disclaimer",
)


class ReportExplainUnavailable(RuntimeError):
    """报告解释模型不可用或响应不满足注册契约。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class ReportExplainRejected(RuntimeError):
    """模型计划或回答越过报告解释的受控边界。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class ReportToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ReportToolPlan:
    action: str
    tool_calls: tuple[ReportToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportAnswerBlockDraft:
    kind: str
    text: str


@dataclass(frozen=True, slots=True)
class ReportAnswerDraft:
    status: str
    blocks: tuple[ReportAnswerBlockDraft, ...]
    limitations: tuple[str, ...]
    suggested_followups: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReportPlanRequest:
    principal_id: str
    session_id: str
    run_id: str
    release_id: str
    parent_result_version: str
    question: str
    round_no: int
    previous_tool_calls_json: str
    tool_results_json: str


@dataclass(frozen=True, slots=True)
class ReportAnswerRequest:
    principal_id: str
    session_id: str
    run_id: str
    release_id: str
    parent_result_version: str
    question: str
    facts_json: str


class ReportExplanationModel(Protocol):
    """唯一需要测试注入的报告解释模型 seam。"""

    async def plan(self, request: ReportPlanRequest) -> ReportToolPlan: ...

    async def answer(
        self,
        request: ReportAnswerRequest,
    ) -> ReportAnswerDraft: ...


@dataclass(frozen=True, slots=True)
class ReportOverviewFact:
    fact_id: str
    text: str
    evidence_ids: tuple[str, ...] = ()
    candidate_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportOverviewResult:
    facts: tuple[ReportOverviewFact, ...]
    citations: tuple[ReportExplanationCitationView, ...]
    forbidden_names: tuple[str, ...]

    @property
    def fact_map(self) -> dict[str, ReportOverviewFact]:
        return {fact.fact_id: fact for fact in self.facts}

    @property
    def citation_map(self) -> dict[str, ReportExplanationCitationView]:
        return {
            citation.evidence_id: citation
            for citation in self.citations
        }

    def facts_json(self) -> str:
        return json.dumps(
            [
                {"fact_id": fact.fact_id, "text": fact.text}
                for fact in self.facts
            ],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )


class ReportOverviewTool:
    """绑定当前正式报告的只读概览工具。"""

    def __init__(
        self,
        *,
        payload: Mapping[str, Any],
        scope: Mapping[str, str],
    ) -> None:
        self._result = _build_report_overview(payload, scope)

    def execute(self, call: ReportToolCall) -> ReportOverviewResult:
        if call.name not in ALLOWED_TOOL_NAMES:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if call.name != "get_report_overview":
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if not isinstance(call.arguments, Mapping):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if set(call.arguments) - {"focus"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        focus = call.arguments.get("focus", "GENERAL")
        if (
            not isinstance(focus, str)
            or focus not in ALLOWED_TOOL_FOCUSES
        ):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        return self._result


class GrpcReportExplanationModel:
    """只消费 LLMGateway 已注册 report_explain Prompt/Schema 的 adapter。"""

    def __init__(
        self,
        channel: grpc.aio.Channel,
        *,
        plan_max_tokens: int = 2048,
        answer_max_tokens: int = 4096,
        timeout_ms: int = 20000,
    ) -> None:
        if (
            plan_max_tokens <= 0
            or answer_max_tokens <= 0
            or timeout_ms <= 0
        ):
            raise ValueError("报告解释模型 token 与超时上限必须为正数")
        self._stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
        self._plan_max_tokens = plan_max_tokens
        self._answer_max_tokens = answer_max_tokens
        self._timeout_ms = timeout_ms

    async def plan(self, request: ReportPlanRequest) -> ReportToolPlan:
        response = await self._chat(
            llmgw_pb2.ChatRequest(
                trace=common_pb2.Trace(
                    trace_id=request.run_id,
                    session_id=request.session_id,
                    node="report-explain-plan",
                ),
                role=REPORT_EXPLAIN_ROLE,
                messages=(
                    llmgw_pb2.Msg(
                        role="user",
                        content=request.question,
                    ),
                ),
                json_schema=json.dumps(
                    plan_schema(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                temperature=0,
                max_tokens=self._plan_max_tokens,
                timeout_ms=self._timeout_ms,
                session_id=request.session_id,
                run_id=request.run_id,
                release_id=request.release_id,
                logical_call_id=(
                    f"report-explain:{request.run_id}:plan:"
                    f"{request.round_no}"
                ),
                prompt_template_key=PLAN_PROMPT_KEY,
                prompt_template_version=PLAN_PROMPT_VERSION,
                response_schema_key=PLAN_SCHEMA_KEY,
                response_schema_version=PLAN_SCHEMA_VERSION,
                data_classification="PRINCIPAL_DATA",
                data_class=llmgw_pb2.PRINCIPAL_DATA,
                prompt_variables={
                    "parent_result_version": (
                        request.parent_result_version
                    ),
                    "round_no": str(request.round_no),
                    "previous_tool_calls_json": (
                        request.previous_tool_calls_json
                    ),
                    "tool_results_json": request.tool_results_json,
                    "available_tools_json": AVAILABLE_TOOLS_JSON,
                },
            ),
            metadata=(("x-principal-id", request.principal_id),),
        )
        return _parse_plan_payload(_structured_payload(response))

    async def answer(
        self,
        request: ReportAnswerRequest,
    ) -> ReportAnswerDraft:
        response = await self._chat(
            llmgw_pb2.ChatRequest(
                trace=common_pb2.Trace(
                    trace_id=request.run_id,
                    session_id=request.session_id,
                    node="report-explain-answer",
                ),
                role=REPORT_EXPLAIN_ROLE,
                messages=(
                    llmgw_pb2.Msg(
                        role="user",
                        content=request.question,
                    ),
                ),
                json_schema=json.dumps(
                    answer_schema(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                temperature=0,
                max_tokens=self._answer_max_tokens,
                timeout_ms=self._timeout_ms,
                session_id=request.session_id,
                run_id=request.run_id,
                release_id=request.release_id,
                logical_call_id=(
                    f"report-explain:{request.run_id}:answer"
                ),
                prompt_template_key=ANSWER_PROMPT_KEY,
                prompt_template_version=ANSWER_PROMPT_VERSION,
                response_schema_key=ANSWER_SCHEMA_KEY,
                response_schema_version=ANSWER_SCHEMA_VERSION,
                data_classification="PRINCIPAL_DATA",
                data_class=llmgw_pb2.PRINCIPAL_DATA,
                prompt_variables={
                    "parent_result_version": (
                        request.parent_result_version
                    ),
                    "facts_json": request.facts_json,
                },
            ),
            metadata=(("x-principal-id", request.principal_id),),
        )
        return _parse_answer_payload(_structured_payload(response))

    async def _chat(self, request, *, metadata):
        try:
            return await self._stub.Chat(
                request,
                metadata=metadata,
                timeout=self._timeout_ms / 1000 + 1,
            )
        except grpc.aio.AioRpcError as exc:
            raise ReportExplainUnavailable(
                _grpc_error_reason(exc)
            ) from exc
        except TimeoutError as exc:
            raise ReportExplainUnavailable("MODEL_TIMEOUT") from exc


@dataclass(frozen=True, slots=True)
class ReportExplanationOutcome:
    payload: dict[str, Any]
    decision_rounds: int = 0
    tool_calls_used: int = 0


class _GraphState(TypedDict, total=False):
    decision_rounds: int
    tool_calls_used: int
    seen_tool_calls: tuple[str, ...]
    pending_calls: tuple[ReportToolCall, ...]
    previous_tool_calls: tuple[dict[str, Any], ...]
    overview: ReportOverviewResult | None
    failure_reason: str
    result_payload: dict[str, Any]


class ReportExplanationAgent:
    """单 Agent 子图：最多两轮规划，仅执行白名单只读工具。"""

    def __init__(
        self,
        model: ReportExplanationModel | None,
    ) -> None:
        self._model = model

    async def explain(
        self,
        *,
        result_version: UUID,
        parent_result_version: UUID,
        principal_id: str,
        session_id: UUID,
        run_id: UUID,
        release_id: str,
        question: str,
        parent_payload: Mapping[str, Any],
        scope: Mapping[str, str],
    ) -> ReportExplanationOutcome:
        fallback = lambda reason: build_deterministic_report_explanation(
            result_version=result_version,
            parent_result_version=parent_result_version,
            question=question,
            payload=parent_payload,
            degraded=True,
            degradation_reason=reason,
        )
        if self._model is None:
            return ReportExplanationOutcome(
                payload=fallback("REPORT_EXPLAIN_MODEL_DISABLED"),
            )

        overview_tool = ReportOverviewTool(
            payload=parent_payload,
            scope=scope,
        )
        model = self._model
        base_identity = {
            "principal_id": principal_id,
            "session_id": str(session_id),
            "run_id": str(run_id),
            "release_id": release_id,
            "parent_result_version": str(parent_result_version),
            "question": question,
        }

        async def plan_node(state: _GraphState) -> _GraphState:
            if state.get("failure_reason"):
                return {}
            round_no = int(state.get("decision_rounds", 0)) + 1
            if round_no > MAX_TOOL_ROUNDS:
                return {
                    "failure_reason": "TOOL_ROUND_LIMIT_EXCEEDED",
                    "pending_calls": (),
                }
            overview = state.get("overview")
            try:
                plan = await model.plan(
                    ReportPlanRequest(
                        **base_identity,
                        round_no=round_no,
                        previous_tool_calls_json=json.dumps(
                            list(state.get("previous_tool_calls", ())),
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                        tool_results_json=(
                            overview.facts_json()
                            if overview is not None
                            else "[]"
                        ),
                    )
                )
                calls = _validate_plan(
                    plan,
                    used_calls=int(state.get("tool_calls_used", 0)),
                    seen_calls=tuple(
                        state.get("seen_tool_calls", ())
                    ),
                )
            except ReportExplainUnavailable as exc:
                return {
                    "decision_rounds": round_no,
                    "failure_reason": exc.reason,
                    "pending_calls": (),
                }
            except ReportExplainRejected as exc:
                return {
                    "decision_rounds": round_no,
                    "failure_reason": exc.reason,
                    "pending_calls": (),
                }
            except TimeoutError:
                return {
                    "decision_rounds": round_no,
                    "failure_reason": "MODEL_TIMEOUT",
                    "pending_calls": (),
                }
            except Exception:
                return {
                    "decision_rounds": round_no,
                    "failure_reason": "MODEL_UNAVAILABLE",
                    "pending_calls": (),
                }
            return {
                "decision_rounds": round_no,
                "pending_calls": (
                    calls if plan.action == "CALL_TOOL" else ()
                ),
            }

        async def execute_tools_node(
            state: _GraphState,
        ) -> _GraphState:
            if state.get("failure_reason"):
                return {}
            calls = tuple(state.get("pending_calls", ()))
            overview = state.get("overview")
            previous = list(state.get("previous_tool_calls", ()))
            seen = list(state.get("seen_tool_calls", ()))
            try:
                for call in calls:
                    overview = overview_tool.execute(call)
                    previous.append(
                        {
                            "name": call.name,
                            "arguments": dict(call.arguments),
                        }
                    )
                    seen.append(_canonical_tool_call(call))
            except ReportExplainRejected as exc:
                return {
                    "failure_reason": exc.reason,
                    "pending_calls": (),
                }
            return {
                "overview": overview,
                "tool_calls_used": int(
                    state.get("tool_calls_used", 0)
                ) + len(calls),
                "seen_tool_calls": tuple(seen),
                "previous_tool_calls": tuple(previous),
                "pending_calls": (),
            }

        async def compose_answer_node(
            state: _GraphState,
        ) -> _GraphState:
            failure_reason = str(
                state.get("failure_reason") or ""
            ).strip()
            if failure_reason:
                return {"result_payload": fallback(failure_reason)}
            overview = state.get("overview")
            try:
                draft = await model.answer(
                    ReportAnswerRequest(
                        **base_identity,
                        facts_json=(
                            overview.facts_json()
                            if overview is not None
                            else "[]"
                        ),
                    )
                )
                payload = _render_model_answer(
                    draft=draft,
                    overview=overview,
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                )
            except ReportExplainUnavailable as exc:
                payload = fallback(exc.reason)
            except ReportExplainRejected as exc:
                payload = fallback(exc.reason)
            except TimeoutError:
                payload = fallback("MODEL_TIMEOUT")
            except Exception:
                payload = fallback("MODEL_UNAVAILABLE")
            return {"result_payload": payload}

        def route_after_plan(state: _GraphState) -> str:
            if state.get("failure_reason"):
                return "answer"
            if state.get("pending_calls"):
                return "tools"
            return "answer"

        def route_after_tools(state: _GraphState) -> str:
            if state.get("failure_reason"):
                return "answer"
            if int(state.get("decision_rounds", 0)) < MAX_TOOL_ROUNDS:
                return "plan"
            return "answer"

        graph = StateGraph(_GraphState)
        graph.add_node("plan", plan_node)
        graph.add_node("execute_tools", execute_tools_node)
        graph.add_node("compose_answer", compose_answer_node)
        graph.set_entry_point("plan")
        graph.add_conditional_edges(
            "plan",
            route_after_plan,
            {
                "tools": "execute_tools",
                "answer": "compose_answer",
            },
        )
        graph.add_conditional_edges(
            "execute_tools",
            route_after_tools,
            {
                "plan": "plan",
                "answer": "compose_answer",
            },
        )
        graph.add_edge("compose_answer", END)
        compiled = graph.compile()
        final_state = await compiled.ainvoke(
            {
                "decision_rounds": 0,
                "tool_calls_used": 0,
                "seen_tool_calls": (),
                "pending_calls": (),
                "previous_tool_calls": (),
                "overview": None,
                "failure_reason": "",
            },
            {"recursion_limit": 10},
        )
        payload = final_state.get("result_payload")
        if not isinstance(payload, dict):
            payload = fallback("REPORT_EXPLAIN_GRAPH_INVALID")
        return ReportExplanationOutcome(
            payload=payload,
            decision_rounds=int(
                final_state.get("decision_rounds", 0)
            ),
            tool_calls_used=int(
                final_state.get("tool_calls_used", 0)
            ),
        )


def _build_report_overview(
    payload: Mapping[str, Any],
    scope: Mapping[str, str],
) -> ReportOverviewResult:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    sections_by_key = {
        str(section.get("section_key") or ""): section
        for section in sections
    }
    candidates = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith(
            "candidate:"
        )
    ]
    citations: dict[str, ReportExplanationCitationView] = {}

    def section_evidence(
        section: Mapping[str, Any] | None,
    ) -> tuple[str, ...]:
        if section is None:
            return ()
        evidence_ids: list[str] = []
        for raw in _mapping_sequence(section.get("citations")):
            citation = citation_view_from_payload(raw)
            if citation is None:
                continue
            citations.setdefault(citation.evidence_id, citation)
            if citation.evidence_id not in evidence_ids:
                evidence_ids.append(citation.evidence_id)
        return tuple(evidence_ids)

    plan_section = sections_by_key.get("plan")
    risk_section = sections_by_key.get("risk")
    gaps_section = sections_by_key.get("data_gaps")
    plan_evidence = section_evidence(plan_section)
    risk_evidence = section_evidence(risk_section)
    gaps_evidence = section_evidence(gaps_section)

    candidate_evidence: list[str] = []
    candidate_refs: list[str] = []
    candidate_labels: list[str] = []
    candidate_names: list[str] = []
    tiers = {"冲": 0, "稳": 0, "保": 0}
    for index, section in enumerate(candidates, start=1):
        section_key = str(section.get("section_key") or "").strip()
        if section_key:
            candidate_refs.append(section_key)
        for evidence_id in section_evidence(section):
            if (
                evidence_id not in candidate_evidence
                and len(candidate_evidence) < 10
            ):
                candidate_evidence.append(evidence_id)
        name = _candidate_university_name(section)
        if name and name not in candidate_names:
            candidate_names.append(name)
        tier = _candidate_tier(section)
        if tier:
            tiers[tier] += 1
        group = str(section.get("major_group") or "").strip()
        rank_value = section.get("final_rank")
        rank = (
            rank_value
            if isinstance(rank_value, int)
            and not isinstance(rank_value, bool)
            and rank_value > 0
            else index
        )
        label = str(rank)
        if name:
            label += f". {name}"
        if group:
            label += f" {group}专业组"
        if tier:
            label += f"（{tier}档）"
        candidate_labels.append(label)

    scope_parts = [
        str(scope.get(key) or "").strip()
        for key in (
            "province",
            "application_year",
            "category",
            "batch",
        )
    ]
    scope_parts = [part for part in scope_parts if part]
    scope_text = (
        "报考范围：" + " ".join(scope_parts)
        if scope_parts
        else "当前正式报告范围"
    )
    plan_text = (
        str(plan_section.get("body") or "").strip()
        if plan_section is not None
        else ""
    ) or "当前报告未提供方案概况。"
    candidate_count = len(candidates)
    tier_summary = (
        f"冲档 {tiers['冲']} 个、稳档 {tiers['稳']} 个、"
        f"保档 {tiers['保']} 个"
    )
    shown_labels = candidate_labels[:12]
    extra_candidates = max(0, len(candidate_labels) - len(shown_labels))
    candidate_index_text = (
        "；".join(shown_labels)
        if shown_labels
        else "当前报告未列出候选索引。"
    )
    if extra_candidates:
        candidate_index_text += (
            f"；另有 {extra_candidates} 个候选未展开。"
        )
    candidate_names_text = (
        "、".join(candidate_names)
        if candidate_names
        else "当前报告未列出候选院校名称。"
    )
    unverified = [
        fact
        for fact in _string_tuple(report.get("unverified_facts"))
        if fact != "无。"
    ]
    data_gaps_text = (
        "；".join(unverified)
        if unverified
        else "当前报告未标记待核验数据。"
    )

    facts: list[ReportOverviewFact] = []

    def add_fact(
        fact_id: str,
        text: str,
        *,
        evidence_ids: Sequence[str] = (),
        refs: Sequence[str] = (),
    ) -> None:
        if text:
            facts.append(
                ReportOverviewFact(
                    fact_id=fact_id,
                    text=text,
                    evidence_ids=tuple(evidence_ids),
                    candidate_refs=tuple(refs),
                )
            )

    add_fact(
        "report.scope",
        scope_text,
    )
    add_fact(
        "report.plan_summary",
        plan_text,
        evidence_ids=plan_evidence[:3],
    )
    add_fact(
        "report.total_groups",
        f"{candidate_count} 个院校专业组",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.tier_summary",
        tier_summary,
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.rush_count",
        f"冲档 {tiers['冲']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.stable_count",
        f"稳档 {tiers['稳']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.safe_count",
        f"保档 {tiers['保']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.candidate_index",
        candidate_index_text,
        evidence_ids=candidate_evidence[:5],
        refs=candidate_refs,
    )
    add_fact(
        "report.candidate_names",
        candidate_names_text,
        evidence_ids=candidate_evidence[:5],
        refs=candidate_refs,
    )
    add_fact(
        "report.data_gaps",
        data_gaps_text,
        evidence_ids=gaps_evidence[:3],
    )
    for key in (
        "risk_notice",
        "no_admission_guarantee",
        "disclaimer",
    ):
        text = str(
            payload.get(key) or report.get(key) or ""
        ).strip()
        add_fact(
            f"report.{key}",
            text,
            evidence_ids=risk_evidence[:3],
        )

    used_evidence_ids = [
        evidence_id
        for fact in facts
        for evidence_id in fact.evidence_ids
    ]
    ordered_citations = tuple(
        citations[evidence_id]
        for evidence_id in _unique(used_evidence_ids)
        if evidence_id in citations
    )
    return ReportOverviewResult(
        facts=tuple(facts),
        citations=ordered_citations,
        forbidden_names=tuple(candidate_names),
    )


def _parse_plan_payload(payload: Any) -> ReportToolPlan:
    if not isinstance(payload, Mapping) or set(payload) != {
        "action",
        "tool_calls",
    }:
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    action = payload.get("action")
    raw_calls = payload.get("tool_calls")
    if (
        action not in {"CALL_TOOL", "READY_TO_ANSWER"}
        or not isinstance(raw_calls, Sequence)
        or isinstance(raw_calls, (str, bytes, bytearray))
    ):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    calls: list[ReportToolCall] = []
    for raw in raw_calls:
        if not isinstance(raw, Mapping) or set(raw) != {
            "name",
            "arguments",
        }:
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        name = raw.get("name")
        arguments = raw.get("arguments")
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(arguments, Mapping)
        ):
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        calls.append(
            ReportToolCall(
                name=name.strip(),
                arguments=dict(arguments),
            )
        )
    return ReportToolPlan(
        action=str(action),
        tool_calls=tuple(calls),
    )


def _parse_answer_payload(payload: Any) -> ReportAnswerDraft:
    required = {
        "status",
        "blocks",
        "limitations",
        "suggested_followups",
    }
    if not isinstance(payload, Mapping) or set(payload) != required:
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    status = payload.get("status")
    raw_blocks = payload.get("blocks")
    raw_limitations = payload.get("limitations")
    raw_followups = payload.get("suggested_followups")
    if (
        not isinstance(status, str)
        or not isinstance(raw_blocks, Sequence)
        or isinstance(raw_blocks, (str, bytes, bytearray))
        or not isinstance(raw_limitations, Sequence)
        or isinstance(raw_limitations, (str, bytes, bytearray))
        or not isinstance(raw_followups, Sequence)
        or isinstance(raw_followups, (str, bytes, bytearray))
    ):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    blocks: list[ReportAnswerBlockDraft] = []
    for raw in raw_blocks:
        if not isinstance(raw, Mapping) or set(raw) != {
            "kind",
            "text",
        }:
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        kind = raw.get("kind")
        text = raw.get("text")
        if not isinstance(kind, str) or not isinstance(text, str):
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        blocks.append(
            ReportAnswerBlockDraft(kind=kind, text=text)
        )
    if any(not isinstance(item, str) for item in raw_limitations):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    if any(not isinstance(item, str) for item in raw_followups):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    return ReportAnswerDraft(
        status=status,
        blocks=tuple(blocks),
        limitations=tuple(str(item) for item in raw_limitations),
        suggested_followups=tuple(
            str(item) for item in raw_followups
        ),
    )


def _structured_payload(response: Any) -> Mapping[str, Any]:
    if not response.HasField("structured_output"):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def _grpc_error_reason(exc: grpc.aio.AioRpcError) -> str:
    details = exc.details() or ""
    if any(
        code in details
        for code in (
            "ROLE_NOT_ALLOWED",
            "PROMPT_TEMPLATE_NOT_ALLOWED",
            "RESPONSE_SCHEMA_NOT_ALLOWED",
            "prompt template",
        )
    ):
        return "MODEL_CONTRACT_UNAVAILABLE"
    if exc.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
        return "MODEL_TIMEOUT"
    if exc.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
        return "MODEL_RATE_LIMITED"
    return "MODEL_UNAVAILABLE"


def _validate_plan(
    plan: ReportToolPlan,
    *,
    used_calls: int,
    seen_calls: tuple[str, ...],
) -> tuple[ReportToolCall, ...]:
    if not isinstance(plan.action, str) or plan.action not in {
        "CALL_TOOL",
        "READY_TO_ANSWER",
    }:
        raise ReportExplainRejected("TOOL_PLAN_INVALID")
    try:
        calls = tuple(plan.tool_calls)
    except TypeError as exc:
        raise ReportExplainRejected("TOOL_PLAN_INVALID") from exc
    if plan.action == "READY_TO_ANSWER":
        if calls:
            raise ReportExplainRejected("TOOL_PLAN_INVALID")
        return ()
    if not calls:
        raise ReportExplainRejected("TOOL_PLAN_INVALID")
    if len(calls) > MAX_TOOL_CALLS_PER_ROUND:
        raise ReportExplainRejected("TOOL_CALL_LIMIT_EXCEEDED")
    if used_calls + len(calls) > MAX_TOOL_CALLS:
        raise ReportExplainRejected("TOOL_CALL_LIMIT_EXCEEDED")
    seen = set(seen_calls)
    for call in calls:
        if not isinstance(call, ReportToolCall):
            raise ReportExplainRejected("TOOL_PLAN_INVALID")
        if call.name not in ALLOWED_TOOL_NAMES:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if not isinstance(call.arguments, Mapping):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if set(call.arguments) - {"focus"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if call.name == "get_report_overview":
            focus = call.arguments.get("focus", "GENERAL")
            if focus not in ALLOWED_TOOL_FOCUSES:
                raise ReportExplainRejected(
                    "TOOL_ARGUMENTS_INVALID"
                )
        canonical = _canonical_tool_call(call)
        if canonical in seen:
            raise ReportExplainRejected("DUPLICATE_TOOL_CALL")
        seen.add(canonical)
    return calls


def _canonical_tool_call(call: ReportToolCall) -> str:
    arguments = dict(call.arguments)
    if call.name == "get_report_overview":
        arguments["focus"] = arguments.get("focus", "GENERAL")
    try:
        return json.dumps(
            {"name": call.name, "arguments": arguments},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError) as exc:
        raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID") from exc


def _render_model_answer(
    *,
    draft: ReportAnswerDraft,
    overview: ReportOverviewResult | None,
    result_version: UUID,
    parent_result_version: UUID,
) -> dict[str, Any]:
    if draft.status not in _MODEL_STATUSES:
        raise ReportExplainRejected("MODEL_STATUS_INVALID")
    if not draft.blocks or len(draft.blocks) > 6:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    fact_map = overview.fact_map if overview is not None else {}
    citation_map = (
        overview.citation_map if overview is not None else {}
    )
    forbidden_names = (
        overview.forbidden_names if overview is not None else ()
    )
    used_facts: list[str] = []
    used_in_blocks: list[str] = []

    def render(raw: str, *, max_length: int) -> tuple[str, tuple[str, ...]]:
        text = raw.strip()
        if not text or len(text) > max_length:
            raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
        if _DIGIT.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTAINS_DIGITS"
            )
        if any(
            name and name in text for name in forbidden_names
        ):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTAINS_CANDIDATE_IDENTITY"
            )
        if any(pattern in text for pattern in _GUARANTEE_PATTERNS):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_GUARANTEE"
            )
        if any(
            pattern in text
            for pattern in _ELIGIBILITY_ASSERTION_PATTERNS
        ):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_ELIGIBILITY_CLAIM"
            )
        block_used: list[str] = []

        def replace(match: re.Match[str]) -> str:
            fact_id = match.group(1)
            fact = fact_map.get(fact_id)
            if fact is None:
                raise ReportExplainRejected("UNKNOWN_FACT_REF")
            if fact_id not in block_used:
                block_used.append(fact_id)
            if fact_id not in used_facts:
                used_facts.append(fact_id)
            return fact.text

        rendered = _FACT_PLACEHOLDER.sub(replace, text)
        if "{{" in rendered or "}}" in rendered:
            raise ReportExplainRejected(
                "MODEL_OUTPUT_TEMPLATE_INVALID"
            )
        if "[[" in rendered or "]]" in rendered:
            raise ReportExplainRejected(
                "MODEL_OUTPUT_TEMPLATE_INVALID"
            )
        return rendered, tuple(block_used)

    blocks: list[dict[str, Any]] = []
    has_summary = False
    for block in draft.blocks:
        if block.kind not in _MODEL_BLOCK_KINDS:
            raise ReportExplainRejected("MODEL_BLOCK_INVALID")
        if block.kind == "SUMMARY":
            has_summary = True
        rendered, block_used = render(block.text, max_length=500)
        for fact_id in block_used:
            if fact_id not in used_in_blocks:
                used_in_blocks.append(fact_id)
        evidence_ids = _evidence_ids_for_facts(
            block_used,
            fact_map,
        )
        blocks.append(
            {
                "kind": block.kind,
                "text": rendered,
                "fact_refs": list(block_used),
                "evidence_ids": evidence_ids,
            }
        )
    if not has_summary:
        raise ReportExplainRejected("MODEL_SUMMARY_REQUIRED")

    limitations: list[str] = []
    if len(draft.limitations) > 4:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    for raw in draft.limitations:
        rendered, _ = render(raw, max_length=300)
        if rendered not in limitations:
            limitations.append(rendered)

    suggested_followups: list[str] = []
    if len(draft.suggested_followups) > 4:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    for raw in draft.suggested_followups:
        rendered, _ = render(raw, max_length=120)
        if rendered not in suggested_followups:
            suggested_followups.append(rendered)

    if draft.status == "ANSWERED":
        if overview is None or not used_in_blocks:
            raise ReportExplainRejected("MODEL_WITHOUT_FACTS")

    if overview is not None:
        for fact_id in _MANDATORY_LIMITATION_FACTS:
            fact = fact_map.get(fact_id)
            if fact is None:
                continue
            if fact_id not in used_facts:
                used_facts.append(fact_id)
            if fact.text not in limitations:
                limitations.append(fact.text)

    candidate_refs: list[str] = []
    evidence_ids: list[str] = []
    for fact_id in used_facts:
        fact = fact_map.get(fact_id)
        if fact is None:
            continue
        for candidate_ref in fact.candidate_refs:
            if candidate_ref not in candidate_refs:
                candidate_refs.append(candidate_ref)
        for evidence_id in fact.evidence_ids:
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
    citations = [
        _citation_dict(citation_map[evidence_id])
        for evidence_id in evidence_ids
        if evidence_id in citation_map
    ]
    suggested_actions = (
        [
            {
                "kind": "REVISE_PLAN",
                "label": "调整当前方案",
                "message_text": "我想调整当前方案",
            }
        ]
        if draft.status == "ANSWERED"
        else []
    )
    answer_lines = [block["text"] for block in blocks]
    for limitation in limitations:
        if limitation not in answer_lines:
            answer_lines.append(limitation)
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": "\n".join(answer_lines),
        "status": draft.status,
        "blocks": blocks,
        "candidate_refs": candidate_refs,
        "fact_refs": used_facts,
        "citations": citations,
        "limitations": limitations,
        "suggested_followups": suggested_followups,
        "suggested_actions": suggested_actions,
        "degraded": False,
        "degradation_reason": "",
    }


def _evidence_ids_for_facts(
    fact_ids: Sequence[str],
    fact_map: Mapping[str, ReportOverviewFact],
) -> list[str]:
    evidence_ids: list[str] = []
    for fact_id in fact_ids:
        fact = fact_map.get(fact_id)
        if fact is None:
            continue
        for evidence_id in fact.evidence_ids:
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
    return evidence_ids


def _citation_dict(
    citation: ReportExplanationCitationView,
) -> dict[str, str]:
    return {
        "evidence_id": citation.evidence_id,
        "evidence_type": citation.evidence_type,
        "label": citation.label,
        "source_uri": citation.source_uri,
        "section_path": citation.section_path,
        "release_id": citation.release_id,
        "content_sha256": citation.content_sha256,
        "excerpt": citation.excerpt,
    }


def _candidate_university_name(
    section: Mapping[str, Any],
) -> str:
    name = str(section.get("university_name") or "").strip()
    if name:
        return name
    match = _UNIVERSITY_PATTERN.search(
        str(section.get("title") or "")
    )
    return match.group(0) if match is not None else ""


def _candidate_tier(section: Mapping[str, Any]) -> str:
    tier = str(section.get("strategy_tier") or "").strip()
    if tier in {"冲", "稳", "保"}:
        return tier
    match = re.search(
        r"策略分档[：:]\s*(冲|稳|保)",
        str(section.get("body") or ""),
    )
    return match.group(1) if match is not None else ""


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mapping_sequence(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return ()
    return tuple(
        _unique(
            str(item).strip()
            for item in value
            if isinstance(item, str) and item.strip()
        )
    )


def _unique(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
