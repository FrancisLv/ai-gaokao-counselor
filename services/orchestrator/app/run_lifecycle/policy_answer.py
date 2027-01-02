"""独立政策问答的受控执行与结果投影。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
import json
from time import perf_counter
from typing import Any
from uuid import UUID

from app.run_lifecycle.models import (
    PolicyAnswerView,
    ReportExplanationActionView,
    ReportExplanationBlockView,
)
from app.run_lifecycle.major_catalog import (
    MajorCatalog,
    MajorCatalogSnapshot,
    MajorCatalogUnavailable,
)
from app.run_lifecycle.readonly_inquiry import (
    EFFECTIVE_MODE_POLICY_QA,
    READONLY_INQUIRY_ANSWER_SCHEMA_VERSION,
    ReadonlyInquiryResolution,
)
from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_VALUES,
    resolve_policy_scope_decision,
)
from app.run_lifecycle.policy_answer_presenter import (
    DEFAULT_POLICY_ANSWER_PRESENTER,
    PolicyAnswerPresenter,
    PolicyAnswerRenderContext,
)
from app.run_lifecycle.policy_answer_routing import (
    POLICY_ANSWER_MODE_DETERMINISTIC,
    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK,
    POLICY_ANSWER_MODE_LLM_ASSISTED,
    POLICY_ANSWER_MODE_VALUES,
    POLICY_ANSWER_ROUTING_VERSION,
    PolicyAnswerModeDecision,
    PolicyAnswerModeInput,
    decide_policy_answer_mode,
    policy_scope_target_is_complete,
)
from app.run_lifecycle.report_explain_agent import (
    POLICY_SEARCH_TOOL_NAME,
    CandidateResolution,
    ReportAnswerRequest,
    ReportEvidenceRegistry,
    ReportExplanationModel,
    ReportExplainRejected,
    ReportExplainUnavailable,
    ReportFactBundle,
    ReportOverviewFact,
    ReportPolicyRetriever,
    ReportPolicyTool,
    ReportToolCall,
    ReportToolTrace,
    _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON,
    _POLICY_CHARTER_SCOPE_LIMITATION,
    _POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT,
    _POLICY_NO_EVIDENCE_SUMMARY,
    _POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION,
    _POLICY_UNAVAILABLE_SUMMARY,
    _clean_major_group,
    _complete_school_wide_policy_payload,
    _deterministic_policy_fact_count,
    _deterministic_policy_answer_payload,
    _elapsed_ms,
    _policy_trace_status,
    _policy_cross_year_reuse_boundary_question,
    _policy_model_fact_bundle,
    _policy_question_major_group,
    _trace_evidence_ids,
    _validated_policy_scope,
)
from app.run_lifecycle.report_explain_contract import (
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
)
from rag.policy_retrieval import sanitize_policy_search_query


POLICY_ANSWER_STATUS_ANSWERED = "ANSWERED"
POLICY_ANSWER_STATUS_PARTIAL = "PARTIAL_ANSWERED"
POLICY_ANSWER_STATUS_INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
POLICY_ANSWER_STATUSES = frozenset({
    POLICY_ANSWER_STATUS_ANSWERED,
    POLICY_ANSWER_STATUS_PARTIAL,
    POLICY_ANSWER_STATUS_INSUFFICIENT,
    "HANDOFF_REQUIRED",
    "OUT_OF_SCOPE",
    "REFUSED",
    "FAILED",
})
POLICY_ANSWER_BLOCK_KINDS = frozenset({
    "POLICY_EXPLANATION",
    "STRUCTURED_FACT",
    "BOUNDARY_NOTICE",
})
_MODEL_BLOCK_KIND_MAP = {
    "SUMMARY": "POLICY_EXPLANATION",
    "REASON": "POLICY_EXPLANATION",
    "FACT": "POLICY_EXPLANATION",
}
_UNKNOWN_PARENT_VERSION = UUID(int=0)


def _policy_answer_bundle_with_candidate_identity(
    bundle: ReportFactBundle,
    *,
    resolution: ReadonlyInquiryResolution,
    school_name: str = "",
) -> ReportFactBundle:
    """给已命中的政策事实补充确定性解析出的候选身份。"""
    if not any(
        fact.fact_id.startswith("policy.evidence.")
        for fact in bundle.facts
    ):
        return bundle
    name = str(
        resolution.resolved_university_name or school_name or ""
    ).strip()
    group = _clean_major_group(
        resolution.resolved_major_group
    )
    university_code = str(
        resolution.resolved_university_code or ""
    ).strip()
    parts = [
        part
        for part in (
            name,
            f"{group}专业组" if group else "",
        )
        if part
    ]
    if not parts:
        return bundle
    identity = " ".join(parts)
    if university_code:
        identity += f"（院校代码 {university_code}）"
    if not any(character.isdigit() for character in identity):
        return bundle
    fact_id = "candidate.policy.identity"
    if any(fact.fact_id == fact_id for fact in bundle.facts):
        return bundle
    candidate_ref = str(
        resolution.resolved_candidate_ref or ""
    ).strip()
    identity_fact = ReportOverviewFact(
        fact_id=fact_id,
        text=identity,
        candidate_refs=(
            (candidate_ref,)
            if candidate_ref.startswith("candidate:")
            else ()
        ),
    )
    return bundle.merged_with(
        ReportFactBundle(
            facts=(identity_fact,),
            citations=(),
            forbidden_names=(),
        )
    )


def _policy_answer_mode_decision(
    *,
    resolution: ReadonlyInquiryResolution,
    policy_scope_kind: str,
    query_text: str,
    retrieval_status: str,
    retrieval_degraded: bool,
    bundle: ReportFactBundle,
    deterministic_payload_available: bool,
) -> PolicyAnswerModeDecision:
    policy_fact_count = _deterministic_policy_fact_count(
        bundle,
        query_text=query_text,
    )
    target_scope_complete = policy_scope_target_is_complete(
        policy_scope_kind=policy_scope_kind,
        resolved_major_group=resolution.resolved_major_group,
        deterministic_policy_scope=(
            resolution.deterministic_policy_scope
        ),
    )
    scope_complete = bool(
        resolution.clarification is None
        and resolution.resolved_school_id
        and target_scope_complete
    )
    return decide_policy_answer_mode(
        PolicyAnswerModeInput(
            routing_decision_source=resolution.decision_source,
            policy_scope_kind=policy_scope_kind,
            policy_scope_decision_source=(
                resolution.policy_scope_decision_source
            ),
            query_text=query_text,
            retrieval_status=retrieval_status,
            retrieval_degraded=retrieval_degraded,
            scope_complete=scope_complete,
            policy_fact_count=policy_fact_count,
            deterministic_payload_available=(
                deterministic_payload_available
            ),
        )
    )


@dataclass(frozen=True, slots=True)
class PolicyAnswerOutcome:
    payload: dict[str, Any]
    tool_calls_used: int = 1
    tool_trace: tuple[ReportToolTrace, ...] = ()


class PolicyAnswerAgent:
    """执行单学校单年份的绑定政策检索与受控回答。

    确定性检索先于回答模型执行；无证据时不调用模型。最多使用一次检索
    和一次回答模型调用，严格处于两轮/六次工具上限内。
    """

    def __init__(
        self,
        model: ReportExplanationModel | None,
        *,
        policy_retriever: ReportPolicyRetriever | None,
        major_catalog: MajorCatalog | None = None,
        policy_answer_presenter: (
            PolicyAnswerPresenter | None
        ) = None,
    ) -> None:
        self._model = model
        self._policy_retriever = policy_retriever
        self._major_catalog = major_catalog
        self._policy_answer_presenter = (
            policy_answer_presenter
            or DEFAULT_POLICY_ANSWER_PRESENTER
        )

    async def answer(
        self,
        *,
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
    ) -> PolicyAnswerOutcome:
        if (
            resolution.effective_mode != EFFECTIVE_MODE_POLICY_QA
            or not resolution.policy_required
        ):
            raise ValueError("POLICY_ANSWER_MODE_INVALID")
        if resolution.clarification is not None:
            raise ValueError("POLICY_ANSWER_CLARIFICATION_UNRESOLVED")
        if not resolution.resolved_school_id:
            raise ValueError("POLICY_ANSWER_SCHOOL_REQUIRED")
        scope = _validated_policy_scope(dict(resolution.scope))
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
        candidate_resolution = CandidateResolution(
            status="RESOLVED",
            candidate_ref="",
            candidate_labels=(
                (school_name.strip(),)
                if school_name.strip()
                else ()
            ),
            school_id=resolution.resolved_school_id,
        )
        registry = ReportEvidenceRegistry(
            release_id=release_id,
            payload={},
        )
        policy_tool = ReportPolicyTool(
            retriever=self._policy_retriever,
            principal_id=principal_id,
            release_id=release_id,
            scope=dict(resolution.scope),
            resolution=candidate_resolution,
            applicable_as_of=applicable_as_of,
            registry=registry,
            candidate_major_group=_policy_question_major_group(
                query_text
            ),
            bound_query_text=query_text,
            policy_scope_kind=policy_scope_kind,
        )
        call = ReportToolCall(
            name=POLICY_SEARCH_TOOL_NAME,
            arguments={"query_text": query_text.strip()[:500]},
        )
        started = perf_counter()
        outcome = await policy_tool.search(call)
        trace_status, trace_error = _policy_trace_status(outcome)
        trace = ReportToolTrace(
            tool_name=POLICY_SEARCH_TOOL_NAME,
            candidate_ref="",
            status=trace_status,
            duration_ms=_elapsed_ms(started),
            evidence_ids=_trace_evidence_ids(outcome.bundle),
            error_code=trace_error,
            arguments={
                "query_text": sanitize_policy_search_query(
                    query_text
                ),
            },
            decision_round=0,
            query_origin="USER_ORIGINAL",
        )
        if _policy_cross_year_reuse_boundary_question(query_text):
            rendered = {
                "result_version": str(result_version),
                "result_kind": "EXPLAIN_RESULT",
                "parent_result_version": str(
                    _UNKNOWN_PARENT_VERSION
                ),
                "answer": _POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT,
                "status": "ANSWERED",
                "blocks": [{
                    "kind": "SUMMARY",
                    "text": _POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT,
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
            payload = _apply_eligibility_action_target(
                _policy_answer_from_rendered(
                    rendered=rendered,
                    result_version=result_version,
                    run_id=run_id,
                    status=POLICY_ANSWER_STATUS_ANSWERED,
                    degraded=False,
                    degradation_reason="",
                    answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
                    policy_scope_kind=policy_scope_kind,
                    routing_reason="CROSS_YEAR_REUSE_BOUNDARY",
                    personal_eligibility_requested=(
                        resolution.personal_eligibility_requested
                    ),
                ),
                resolution,
            )
            return PolicyAnswerOutcome(
                payload=payload,
                tool_calls_used=1,
                tool_trace=(trace,),
            )

        if outcome.status != "FOUND":
            payload = _insufficient_policy_answer(
                result_version=result_version,
                run_id=run_id,
                status=outcome.status,
                failure_reason=outcome.failure_reason,
                degraded_reason=outcome.degraded_reason,
                limitation=outcome.limitation,
                answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
                policy_scope_kind=policy_scope_kind,
                routing_reason=(
                    outcome.failure_reason
                    or (
                        "NO_POLICY_EVIDENCE"
                        if outcome.status == "NO_EVIDENCE"
                        else outcome.status
                    )
                ),
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
            )
            payload = _apply_eligibility_action_target(
                payload,
                resolution,
            )
            return PolicyAnswerOutcome(
                payload=payload,
                tool_calls_used=1,
                tool_trace=(trace,),
            )

        bundle = _policy_answer_bundle_with_candidate_identity(
            outcome.bundle,
            resolution=resolution,
            school_name=school_name,
        )
        if not bundle.facts:
            payload = _insufficient_policy_answer(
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
            payload = _apply_eligibility_action_target(
                payload,
                resolution,
            )
            return PolicyAnswerOutcome(
                payload=payload,
                tool_calls_used=1,
                tool_trace=(trace,),
            )

        deterministic_candidate = _deterministic_policy_answer_payload(
            result_version=result_version,
            parent_result_version=_UNKNOWN_PARENT_VERSION,
            fact_bundle=bundle,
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
        mode_decision = _policy_answer_mode_decision(
            resolution=resolution,
            policy_scope_kind=policy_scope_kind,
            query_text=query_text,
            retrieval_status=outcome.status,
            retrieval_degraded=bool(
                outcome.degraded_reason or outcome.truncated
            ),
            bundle=bundle,
            deterministic_payload_available=(
                deterministic_candidate is not None
            ),
        )
        if (
            mode_decision.answer_mode
            == POLICY_ANSWER_MODE_DETERMINISTIC
        ):
            payload = _policy_answer_from_rendered(
                rendered=deterministic_candidate,
                result_version=result_version,
                run_id=run_id,
                status=POLICY_ANSWER_STATUS_ANSWERED,
                degraded=False,
                degradation_reason="",
                answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
                policy_scope_kind=policy_scope_kind,
                routing_reason=mode_decision.reason_code,
                personal_eligibility_requested=(
                    resolution.personal_eligibility_requested
                ),
            )
            payload = _apply_eligibility_action_target(
                payload,
                resolution,
            )
            return PolicyAnswerOutcome(
                payload=payload,
                tool_calls_used=1,
                tool_trace=(trace,),
            )

        failure_reason = ""
        model_bundle = _policy_model_fact_bundle(
            bundle,
            query_text=query_text,
            policy_scope_kind=policy_scope_kind,
        )
        if model_bundle is None:
            model_bundle = bundle
        required_policy_fact_ids = (
            tuple(
                fact.fact_id
                for fact in bundle.facts
                if fact.fact_id.startswith(
                    "policy.evidence."
                )
            )
            if policy_scope_kind
            == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
            else ()
        )
        major_catalog_snapshot: (
            MajorCatalogSnapshot | None
        ) = None
        if self._model is None:
            failure_reason = "READONLY_MODEL_NOT_CONFIGURED"
        elif self._major_catalog is not None:
            try:
                major_catalog_snapshot = (
                    await self._major_catalog.snapshot(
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
        if self._model is not None and not failure_reason:
            render_context = PolicyAnswerRenderContext(
                result_version=result_version,
                parent_result_version=(
                    _UNKNOWN_PARENT_VERSION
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
                answer_result = await self._policy_answer_presenter.answer(
                    model=self._model,
                    request=ReportAnswerRequest(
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
                    ),
                    fact_bundle=model_bundle,
                    context=render_context,
                )
                if answer_result.failure_reason:
                    if (
                        answer_result.failure_reason
                        != _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
                    ):
                        raise ReportExplainRejected(
                            answer_result.failure_reason
                        )
                    rendered = (
                        self._policy_answer_presenter.present(
                            draft=answer_result.draft,
                            fact_bundle=model_bundle,
                            context=replace(
                                render_context,
                                required_policy_fact_ids=(),
                            ),
                        )
                    )
                    rendered = _complete_school_wide_policy_payload(
                        rendered=rendered,
                        fact_bundle=bundle,
                        required_policy_fact_ids=(
                            required_policy_fact_ids
                        ),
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
                            _complete_school_wide_policy_payload(
                                rendered=rendered,
                                fact_bundle=bundle,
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
                        for fact in bundle.facts
                        if fact.fact_id.startswith(
                            "policy.evidence."
                        )
                    }
                    rendered_fact_ids = {
                        str(fact_id)
                        for block in rendered.get("blocks", ())
                        if isinstance(block, Mapping)
                        for fact_id in block.get("fact_refs", ())
                    }
                    if not required_fact_ids.issubset(
                        rendered_fact_ids
                    ):
                        raise ReportExplainRejected(
                            "MODEL_OUTPUT_POLICY_SCOPE_INCOMPLETE"
                        )
                if outcome.degraded_reason:
                    payload = _policy_answer_from_rendered(
                        rendered=rendered,
                        result_version=result_version,
                        run_id=run_id,
                        status=POLICY_ANSWER_STATUS_PARTIAL,
                        degraded=True,
                        degradation_reason=outcome.degraded_reason,
                        answer_mode=POLICY_ANSWER_MODE_LLM_ASSISTED,
                        policy_scope_kind=policy_scope_kind,
                        routing_reason=mode_decision.reason_code,
                        personal_eligibility_requested=(
                            resolution.personal_eligibility_requested
                        ),
                    )
                else:
                    payload = _policy_answer_from_rendered(
                        rendered=rendered,
                        result_version=result_version,
                        run_id=run_id,
                        status=POLICY_ANSWER_STATUS_ANSWERED,
                        degraded=False,
                        degradation_reason="",
                        answer_mode=POLICY_ANSWER_MODE_LLM_ASSISTED,
                        policy_scope_kind=policy_scope_kind,
                        routing_reason=mode_decision.reason_code,
                        personal_eligibility_requested=(
                            resolution.personal_eligibility_requested
                        ),
                    )
                payload = _apply_eligibility_action_target(
                    payload,
                    resolution,
                )
                return PolicyAnswerOutcome(
                    payload=payload,
                    tool_calls_used=1,
                    tool_trace=(trace,),
                )
            except ReportExplainUnavailable as exc:
                failure_reason = exc.reason or "MODEL_UNAVAILABLE"
            except TimeoutError:
                failure_reason = "MODEL_TIMEOUT"
            except Exception as exc:
                failure_reason = (
                    str(getattr(exc, "reason", "") or "").strip()
                    or type(exc).__name__
                )

        if deterministic_candidate is None:
            payload = _insufficient_policy_answer(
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
            payload = _policy_answer_from_rendered(
                rendered=deterministic_candidate,
                result_version=result_version,
                run_id=run_id,
                status=(
                    POLICY_ANSWER_STATUS_PARTIAL
                    if outcome.degraded_reason
                    else POLICY_ANSWER_STATUS_ANSWERED
                ),
                degraded=bool(failure_reason or outcome.degraded_reason),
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
        payload = _apply_eligibility_action_target(
            payload,
            resolution,
        )
        return PolicyAnswerOutcome(
            payload=payload,
            tool_calls_used=1,
            tool_trace=(trace,),
        )

    async def answer_durable(
        self,
        *,
        dsn: str,
        execution,
        lease,
        result_version: UUID | None = None,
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
    ) -> PolicyAnswerOutcome:
        """新 DURABLE run 的三节点持久化入口。"""
        from app.run_lifecycle.policy_answer_durable import (
            run_durable_policy_answer,
        )

        durable_result_version = (
            result_version
            if result_version is not None
            else execution.result_version
        )
        if durable_result_version != execution.result_version:
            raise ValueError(
                "durable result_version must match execution"
            )
        return await run_durable_policy_answer(
            dsn=dsn,
            execution=execution,
            lease=lease,
            model=self._model,
            policy_retriever=self._policy_retriever,
            major_catalog=self._major_catalog,
            policy_answer_presenter=(
                self._policy_answer_presenter
            ),
            result_version=durable_result_version,
            run_id=run_id,
            principal_id=principal_id,
            session_id=session_id,
            release_id=release_id,
            query_text=query_text,
            resolution=resolution,
            school_name=school_name,
            applicable_as_of=applicable_as_of,
            conversation_context=conversation_context,
            report_explain_contract_version=(
                report_explain_contract_version
            ),
        )


def _policy_answer_from_rendered(
    *,
    rendered: Mapping[str, Any],
    result_version: UUID,
    run_id: UUID,
    status: str,
    degraded: bool,
    degradation_reason: str,
    answer_mode: str,
    policy_scope_kind: str = "",
    routing_reason: str = "",
    personal_eligibility_requested: bool = False,
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    for raw in rendered.get("blocks", ()):
        if not isinstance(raw, Mapping):
            continue
        raw_kind = str(raw.get("kind") or "").strip()
        kind = _MODEL_BLOCK_KIND_MAP.get(raw_kind, raw_kind)
        text = str(raw.get("text") or "").strip()
        if kind not in POLICY_ANSWER_BLOCK_KINDS or not text:
            continue
        blocks.append({
            "kind": kind,
            "text": text,
            "fact_refs": _string_list(raw.get("fact_refs")),
            "evidence_ids": _string_list(raw.get("evidence_ids")),
        })
    if not any(
        block["kind"] == "BOUNDARY_NOTICE"
        for block in blocks
    ):
        blocks.append({
            "kind": "BOUNDARY_NOTICE",
            "text": _POLICY_CHARTER_SCOPE_LIMITATION,
            "fact_refs": [],
            "evidence_ids": [],
        })
    limitations = _string_list(rendered.get("limitations"))
    answer = "\n".join(block["text"] for block in blocks)
    for limitation in limitations:
        if limitation not in answer:
            answer += f"\n{limitation}"
    return {
        "result_version": str(result_version),
        "result_kind": "POLICY_ANSWER",
        "run_id": str(run_id),
        "effective_mode": EFFECTIVE_MODE_POLICY_QA,
        "schema_version": READONLY_INQUIRY_ANSWER_SCHEMA_VERSION,
        "status": status,
        "blocks": blocks,
        "candidate_refs": [],
        "fact_refs": _string_list(rendered.get("fact_refs")),
        "citations": [
            dict(item)
            for item in rendered.get("citations", ())
            if isinstance(item, Mapping)
        ],
        "limitations": limitations,
        "suggested_followups": _string_list(
            rendered.get("suggested_followups")
        ),
        "suggested_actions": (
            [_eligibility_guidance_action()]
            if personal_eligibility_requested
            else []
        ),
        "degraded": bool(degraded),
        "degradation_reason": degradation_reason if degraded else "",
        "answer_mode": answer_mode,
        "routing_version": POLICY_ANSWER_ROUTING_VERSION,
        "routing_reason": routing_reason or answer_mode,
        "policy_scope_kind": policy_scope_kind,
        "answer": answer,
    }


def _insufficient_policy_answer(
    *,
    result_version: UUID,
    run_id: UUID,
    status: str,
    failure_reason: str,
    degraded_reason: str,
    limitation: str,
    personal_eligibility_requested: bool,
    answer_mode: str = POLICY_ANSWER_MODE_DETERMINISTIC,
    policy_scope_kind: str = "",
    routing_reason: str = "",
) -> dict[str, Any]:
    degraded = bool(failure_reason or degraded_reason) or status not in {
        "NO_EVIDENCE",
        "INSUFFICIENT_EVIDENCE",
    }
    if status in {"SCOPE_MISMATCH", "UNSUPPORTED_SCOPE"}:
        summary = (
            "现有招生章程与当前查询范围不完全匹配，"
            "因此暂时不能确认相关要求，也不能据此认为没有限制。"
        )
    elif degraded or failure_reason:
        summary = _POLICY_UNAVAILABLE_SUMMARY
    else:
        summary = _POLICY_NO_EVIDENCE_SUMMARY
    limitations = []
    if (
        limitation
        and not (
            failure_reason == "POLICY_RETRIEVAL_UNAVAILABLE"
            and limitation
            == _POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION
        )
    ):
        limitations.append(limitation)
    if not personal_eligibility_requested:
        limitations.append(_POLICY_CHARTER_SCOPE_LIMITATION)
    else:
        limitations.append(
            "这里只说明学校招生章程中的通用要求，"
            "不判断个人是否符合报考条件；个人资格需在正式报告中核验。"
        )
    answer = "\n".join((summary, *limitations))
    return {
        "result_version": str(result_version),
        "result_kind": "POLICY_ANSWER",
        "run_id": str(run_id),
        "effective_mode": EFFECTIVE_MODE_POLICY_QA,
        "schema_version": READONLY_INQUIRY_ANSWER_SCHEMA_VERSION,
        "status": "INSUFFICIENT_EVIDENCE",
        "blocks": [{
            "kind": "BOUNDARY_NOTICE",
            "text": summary,
            "fact_refs": [],
            "evidence_ids": [],
        }],
        "candidate_refs": [],
        "fact_refs": [],
        "citations": [],
        "limitations": list(dict.fromkeys(limitations)),
        "suggested_followups": [],
        "suggested_actions": (
            [_eligibility_guidance_action()]
            if personal_eligibility_requested
            else []
        ),
        "degraded": degraded,
        "degradation_reason": (
            degraded_reason
            or failure_reason
            or ("READONLY_POLICY_NO_EVIDENCE" if not degraded else "")
        ),
        "answer_mode": answer_mode,
        "routing_version": POLICY_ANSWER_ROUTING_VERSION,
        "routing_reason": routing_reason or answer_mode,
        "policy_scope_kind": policy_scope_kind,
        "answer": answer,
    }


def _eligibility_guidance_action(
    *,
    action_target: str = "START_FORMAL_REPORT",
    label: str = "生成正式报告并核验资格",
    university_code: str = "",
    university_name: str = "",
    major_group: str = "",
    school_id: str = "",
) -> dict[str, str]:
    return {
        "kind": "HANDOFF_ELIGIBILITY_CHECK",
        "label": label,
        "message_text": "",
        "action_target": action_target,
        "target_university_code": university_code,
        "target_university_name": university_name,
        "target_major_group": major_group,
        "target_school_id": school_id,
    }


def _apply_eligibility_action_target(
    payload: Mapping[str, Any],
    resolution: ReadonlyInquiryResolution,
) -> dict[str, Any]:
    if not resolution.personal_eligibility_requested:
        return dict(payload)
    has_existing_report_candidate = bool(
        resolution.parent_result_version
        and resolution.resolved_candidate_ref
        and resolution.resolved_major_group
    )
    action = _eligibility_guidance_action(
        action_target=(
            "OPEN_QUALIFICATION"
            if has_existing_report_candidate
            else "START_FORMAL_REPORT"
        ),
        label=(
            "查看该专业组资格核验"
            if has_existing_report_candidate
            else "生成正式报告并核验资格"
        ),
        university_code=resolution.resolved_university_code,
        university_name=resolution.resolved_university_name,
        major_group=resolution.resolved_major_group,
        school_id=resolution.resolved_school_id,
    )
    actions = [
        dict(item)
        for item in payload.get("suggested_actions", ())
        if isinstance(item, Mapping)
        and str(item.get("kind") or "")
        != "HANDOFF_ELIGIBILITY_CHECK"
    ]
    actions.append(action)
    return {
        **dict(payload),
        "suggested_actions": actions,
    }


def normalize_policy_answer_view(
    *,
    result_version: UUID,
    run_id: UUID,
    payload: Mapping[str, Any] | None,
) -> PolicyAnswerView:
    raw = payload if isinstance(payload, Mapping) else {}
    answer = str(raw.get("answer") or "").strip()
    status = str(raw.get("status") or "").strip()
    degraded = bool(raw.get("degraded", False))
    degradation_reason = str(raw.get("degradation_reason") or "").strip()
    answer_mode = str(raw.get("answer_mode") or "").strip().upper()
    if answer_mode not in POLICY_ANSWER_MODE_VALUES:
        answer_mode = ""
    if status not in POLICY_ANSWER_STATUSES:
        status = (
            POLICY_ANSWER_STATUS_ANSWERED
            if answer
            else POLICY_ANSWER_STATUS_INSUFFICIENT
        )
        degraded = True
        degradation_reason = (
            degradation_reason or "INVALID_POLICY_ANSWER_PAYLOAD"
        )

    blocks: list[ReportExplanationBlockView] = []
    for item in _mapping_sequence(raw.get("blocks")):
        kind = str(item.get("kind") or "").strip()
        text = str(item.get("text") or "").strip()
        if kind not in POLICY_ANSWER_BLOCK_KINDS or not text:
            continue
        blocks.append(
            ReportExplanationBlockView(
                kind=kind,
                text=text,
                fact_refs=_string_tuple(item.get("fact_refs")),
                evidence_ids=_string_tuple(item.get("evidence_ids")),
            )
        )
    if not blocks and answer:
        blocks.append(
            ReportExplanationBlockView(
                kind="BOUNDARY_NOTICE",
                text=answer,
            )
        )
    if not answer and blocks:
        answer = "\n".join(block.text for block in blocks)
    if (
        status
        in {
            POLICY_ANSWER_STATUS_ANSWERED,
            POLICY_ANSWER_STATUS_PARTIAL,
        }
        and not blocks
    ):
        status = POLICY_ANSWER_STATUS_INSUFFICIENT
        degraded = True
        degradation_reason = (
            degradation_reason or "EMPTY_POLICY_ANSWER"
        )

    actions: list[ReportExplanationActionView] = []
    for item in _mapping_sequence(raw.get("suggested_actions")):
        kind = str(item.get("kind") or "").strip()
        label = str(item.get("label") or "").strip()
        if not kind or not label:
            continue
        expires_at = _parse_datetime(item.get("expires_at"))
        handoff_id = str(item.get("handoff_id") or "").strip()
        if kind == "HANDOFF_REVISE_PLAN" and not handoff_id:
            continue
        actions.append(
            ReportExplanationActionView(
                kind=kind,
                label=label,
                message_text=str(item.get("message_text") or "").strip(),
                handoff_id=(
                    handoff_id
                    if kind == "HANDOFF_REVISE_PLAN"
                    else ""
                ),
                expires_at=(
                    expires_at
                    if kind == "HANDOFF_REVISE_PLAN"
                    else None
                ),
                action_target=str(
                    item.get("action_target") or ""
                ).strip(),
                target_university_code=str(
                    item.get("target_university_code") or ""
                ).strip(),
                target_university_name=str(
                    item.get("target_university_name") or ""
                ).strip(),
                target_major_group=str(
                    item.get("target_major_group") or ""
                ).strip(),
                target_school_id=str(
                    item.get("target_school_id") or ""
                ).strip(),
            )
        )

    return PolicyAnswerView(
        result_version=result_version,
        run_id=run_id,
        effective_mode=str(
            raw.get("effective_mode") or EFFECTIVE_MODE_POLICY_QA
        ),
        schema_version=str(
            raw.get("schema_version")
            or READONLY_INQUIRY_ANSWER_SCHEMA_VERSION
        ),
        status=status,
        blocks=tuple(blocks),
        candidate_refs=_string_tuple(raw.get("candidate_refs")),
        limitations=_string_tuple(raw.get("limitations")),
        suggested_followups=_string_tuple(
            raw.get("suggested_followups")
        ),
        suggested_actions=tuple(actions),
        degraded=degraded,
        degradation_reason=degradation_reason,
        answer=answer,
        answer_mode=answer_mode,
    )


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return list(dict.fromkeys(
        str(item).strip()
        for item in value
        if isinstance(item, str) and item.strip()
    ))


def _string_tuple(value: Any) -> tuple[str, ...]:
    return tuple(_string_list(value))


def _mapping_sequence(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
