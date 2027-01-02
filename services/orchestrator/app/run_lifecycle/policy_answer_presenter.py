"""政策回答唯一的绑定、校验与呈现入口。"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from app.run_lifecycle.major_catalog import MajorCatalogSnapshot


if TYPE_CHECKING:
    from app.run_lifecycle.report_explain_agent import (
        ReportAnswerDraft,
        ReportAnswerRequest,
        ReportExplanationModel,
        ReportFactBundle,
        TierExplanationSkeleton,
    )


@dataclass(frozen=True, slots=True)
class PolicyAnswerRenderContext:
    """政策回答呈现所需的最小确定性上下文。"""

    result_version: UUID
    parent_result_version: UUID
    question_text: str = ""
    required_fact_prefix: str | None = None
    required_policy_fact_ids: Sequence[str] = ()
    allow_fact_only_policy_answer: bool = True
    extra_limitations: Sequence[str] = ()
    remove_classification_labels: bool = False
    major_catalog: MajorCatalogSnapshot | None = None
    tier_skeleton: TierExplanationSkeleton | None = None


@dataclass(frozen=True, slots=True)
class PolicyAnswerPresentationResult:
    """模型作答后经 Presenter 处理的结果。"""

    payload: dict[str, Any] | None
    draft: ReportAnswerDraft
    failure_reason: str = ""


class PolicyAnswerPresenter:
    """统一政策回答的绑定、数字修复、安全门禁与用户文案。"""

    def present(
        self,
        *,
        draft: ReportAnswerDraft,
        fact_bundle: ReportFactBundle | None,
        context: PolicyAnswerRenderContext,
    ) -> dict[str, Any]:
        """把模型草稿转换为可发布的受控政策回答。"""
        from app.run_lifecycle.report_explain_agent import (
            _render_model_answer,
        )

        return _render_model_answer(
            draft=draft,
            fact_bundle=fact_bundle,
            result_version=context.result_version,
            parent_result_version=(
                context.parent_result_version
            ),
            question_text=context.question_text,
            required_fact_prefix=context.required_fact_prefix,
            required_policy_fact_ids=(
                context.required_policy_fact_ids
            ),
            require_policy_evidence=True,
            allow_fact_only_policy_answer=(
                context.allow_fact_only_policy_answer
            ),
            extra_limitations=context.extra_limitations,
            tier_skeleton=context.tier_skeleton,
            remove_classification_labels=(
                context.remove_classification_labels
            ),
            major_catalog=context.major_catalog,
        )

    def present_recorded(
        self,
        *,
        draft: ReportAnswerDraft,
        fact_bundle: ReportFactBundle | None,
        context: PolicyAnswerRenderContext,
    ) -> dict[str, Any]:
        """离线重放单条已录响应；只做确定性绑定修复，不重问模型。"""
        from app.run_lifecycle.report_explain_agent import (
            _bind_policy_model_fact_blocks,
            _bind_report_answer_fact_references,
            ReportExplainRejected,
        )

        try:
            return self.present(
                draft=draft,
                fact_bundle=fact_bundle,
                context=context,
            )
        except ReportExplainRejected as exc:
            if exc.reason != "MODEL_OUTPUT_CONTAINS_DIGITS":
                raise

        policy_prepared = _bind_policy_model_fact_blocks(
            draft=draft,
            fact_bundle=fact_bundle,
        )
        try:
            return self.present(
                draft=policy_prepared,
                fact_bundle=fact_bundle,
                context=context,
            )
        except ReportExplainRejected as exc:
            if exc.reason != "MODEL_OUTPUT_CONTAINS_DIGITS":
                raise

        repaired = _bind_report_answer_fact_references(
            draft=policy_prepared,
            fact_bundle=fact_bundle,
        )
        return self.present(
            draft=repaired,
            fact_bundle=fact_bundle,
            context=context,
        )

    async def answer(
        self,
        *,
        model: ReportExplanationModel,
        request: ReportAnswerRequest,
        fact_bundle: ReportFactBundle | None,
        context: PolicyAnswerRenderContext,
        allowed_fact_ids: Sequence[str] | None = None,
        prepare_draft: Callable[
            [ReportAnswerDraft],
            ReportAnswerDraft,
        ] | None = None,
    ) -> PolicyAnswerPresentationResult:
        """调用模型一次，并通过同一 Presenter 处理重试与最终呈现。"""
        from app.run_lifecycle.report_explain_agent import (
            _answer_and_render_model_answer,
        )

        prepared_input = (
            prepare_draft
            or (lambda draft: draft)
        )
        result = await _answer_and_render_model_answer(
            model=model,
            request=request,
            fact_bundle=fact_bundle,
            allowed_fact_ids=allowed_fact_ids,
            prepare_draft=prepared_input,
            render_answer=lambda draft: self.present(
                draft=draft,
                fact_bundle=fact_bundle,
                context=context,
            ),
        )
        return PolicyAnswerPresentationResult(
            payload=result.payload,
            draft=result.draft,
            failure_reason=result.failure_reason,
        )


DEFAULT_POLICY_ANSWER_PRESENTER = PolicyAnswerPresenter()


__all__ = (
    "DEFAULT_POLICY_ANSWER_PRESENTER",
    "PolicyAnswerPresentationResult",
    "PolicyAnswerPresenter",
    "PolicyAnswerRenderContext",
)
