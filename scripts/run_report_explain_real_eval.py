#!/usr/bin/env python3
"""为显式授权的 STAGING 或当前 active release 执行真实报告解释评测。"""
from __future__ import annotations

import argparse
import asyncio
from collections.abc import Mapping
from datetime import date
import json
from pathlib import Path
import re
import sys
import time
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import grpc
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
ORCHESTRATOR_PB = ORCHESTRATOR / "pb"
for path in (ORCHESTRATOR_PB, ORCHESTRATOR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle.policy import (  # noqa: E402
    PostgresPolicyRetriever,
)
from app.run_lifecycle.report_explain_agent import (  # noqa: E402
    GrpcReportExplanationModel,
    ReportExplanationAgent,
    ReportExplanationModel,
    ReportExplainUnavailable,
    ReportPolicyRetriever,
)
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    report_explain_contract_identity,
)
from eval.report_explain_eval import (  # noqa: E402
    ReportExplainCaseOutcome,
    ReportExplainEvalDataset,
    load_report_explain_eval_dataset,
    report_explain_outcome_payload,
)
from eval.release_evaluation_target import (  # noqa: E402
    EVALUATION_TARGET_ACTIVE,
    EVALUATION_TARGET_STAGING,
    ReleaseEvaluationTargetError,
    normalize_evaluation_target,
    validate_release_for_evaluation,
)
from rag.policy_retrieval import PolicyRetrievalError  # noqa: E402


AUTHORIZED_MAX_PROVIDER_ATTEMPTS = 50
# #190：Francis 批准的 r3 独立复验上限（¥1.50 / 50 attempts / 1M tokens）。
AUTHORIZED_COST_LIMIT_MICRO_CNY = 1_500_000
AUTHORIZED_TOKEN_LIMIT = 1_000_000
DEFAULT_BATCH_ID = "spec141-20261227-batch1"
REPORT_EXPLAIN_SCOPE = {
    "province": "湖南",
    "application_year": "2025",
    "category": "物理类",
    "batch": "本科批",
}
FATAL_DEGRADATION_REASONS = frozenset({
    "MODEL_BUDGET_EXHAUSTED",
    "MODEL_CONTRACT_UNAVAILABLE",
    "MODEL_RATE_LIMITED",
    "MODEL_TIMEOUT",
    "MODEL_UNAVAILABLE",
    "SENSITIVE_DATA_NOT_ALLOWED",
})
_BATCH_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


def dataset_requires_policy_retrieval(
    dataset: ReportExplainEvalDataset,
) -> bool:
    return any(
        case.get("category") == "policy_evidence"
        for case in dataset.cases
    )


def evaluation_scope_for_case(
    case: Mapping[str, Any],
) -> dict[str, str]:
    raw_scope = case.get("scope")
    if raw_scope is None:
        return dict(REPORT_EXPLAIN_SCOPE)
    if not isinstance(raw_scope, Mapping):
        raise ValueError("case.scope 必须是对象")
    scope: dict[str, str] = {}
    for field in ("province", "category", "batch"):
        value = raw_scope.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"case.scope.{field} 无效")
        scope[field] = value.strip()
    raw_year = raw_scope.get("application_year")
    if isinstance(raw_year, bool):
        raise ValueError("case.scope.application_year 无效")
    try:
        application_year = int(str(raw_year).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "case.scope.application_year 无效"
        ) from exc
    if application_year <= 0:
        raise ValueError("case.scope.application_year 无效")
    scope["application_year"] = str(application_year)
    return scope


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "执行显式授权的 STAGING／当前 active release 真实报告解释评测；"
            "不切换 active release，不修改已发布 release"
        )
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--dsn")
    parser.add_argument("--llm-gateway")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--batch-id", default=DEFAULT_BATCH_ID)
    parser.add_argument(
        "--evaluation-target",
        choices=(
            EVALUATION_TARGET_STAGING,
            EVALUATION_TARGET_ACTIVE,
        ),
        default=EVALUATION_TARGET_STAGING,
    )
    parser.add_argument(
        "--max-provider-attempts",
        type=int,
        default=AUTHORIZED_MAX_PROVIDER_ATTEMPTS,
    )
    parser.add_argument(
        "--cost-limit-micro-cny",
        type=int,
        default=AUTHORIZED_COST_LIMIT_MICRO_CNY,
    )
    parser.add_argument(
        "--token-limit",
        type=int,
        default=AUTHORIZED_TOKEN_LIMIT,
    )
    parser.add_argument(
        "--print-binding",
        action="store_true",
        help="只输出网关放行参数与逐例 run_id，不连接数据库或模型",
    )
    parser.add_argument(
        "--print-gateway-policy",
        action="store_true",
        help="只输出临时评测 LLM Gateway 的 JSON 策略，不连接数据库或模型",
    )
    return parser.parse_args(argv)


def validate_run_limits(
    *,
    max_provider_attempts: int,
    cost_limit_micro_cny: int,
    token_limit: int,
) -> None:
    if (
        max_provider_attempts < 1
        or max_provider_attempts > AUTHORIZED_MAX_PROVIDER_ATTEMPTS
    ):
        raise ValueError(
            "max_provider_attempts 必须在 1.."
            f"{AUTHORIZED_MAX_PROVIDER_ATTEMPTS} 之间"
        )
    if (
        cost_limit_micro_cny < 1
        or cost_limit_micro_cny > AUTHORIZED_COST_LIMIT_MICRO_CNY
    ):
        raise ValueError(
            "cost_limit_micro_cny 必须在 1.."
            f"{AUTHORIZED_COST_LIMIT_MICRO_CNY} 之间"
        )
    if (
        token_limit < 1
        or token_limit > AUTHORIZED_TOKEN_LIMIT
    ):
        raise ValueError(
            "token_limit 必须在 1.."
            f"{AUTHORIZED_TOKEN_LIMIT} 之间"
        )


def evaluation_binding(
    dataset: ReportExplainEvalDataset,
    *,
    batch_id: str,
    evaluation_target: str = EVALUATION_TARGET_STAGING,
) -> dict[str, Any]:
    if not _BATCH_ID_PATTERN.fullmatch(batch_id):
        raise ValueError("batch_id 格式无效")
    release_id = dataset.manifest["release_id"]
    base_uri = (
        "https://ai-gaokao-counselor.local/eval/report-explain/"
        f"{release_id}"
    )
    session_id = uuid5(
        NAMESPACE_URL,
        f"{base_uri}/{batch_id}/session",
    )
    parent_result_version = uuid5(
        NAMESPACE_URL,
        f"{base_uri}/parent-report",
    )
    case_runs = {
        case["case_id"]: {
            "run_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{batch_id}/{case['case_id']}/run",
                )
            ),
            "result_version": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{batch_id}/{case['case_id']}/result",
                )
            ),
        }
        for case in dataset.cases
    }
    return {
        "batch_id": batch_id,
        "evaluation_target": normalize_evaluation_target(
            evaluation_target
        ),
        "release_id": release_id,
        "principal_id": f"eval:report-explain:{release_id}",
        "session_id": str(session_id),
        "parent_result_version": str(parent_result_version),
        "case_runs": case_runs,
    }


def gateway_evaluation_policy(
    dataset: ReportExplainEvalDataset,
    *,
    batch_id: str,
    evaluation_target: str = EVALUATION_TARGET_STAGING,
    max_provider_attempts: int = AUTHORIZED_MAX_PROVIDER_ATTEMPTS,
    cost_limit_micro_cny: int = AUTHORIZED_COST_LIMIT_MICRO_CNY,
    token_limit: int = AUTHORIZED_TOKEN_LIMIT,
) -> dict[str, Any]:
    validate_run_limits(
        max_provider_attempts=max_provider_attempts,
        cost_limit_micro_cny=cost_limit_micro_cny,
        token_limit=token_limit,
    )
    binding = evaluation_binding(
        dataset,
        batch_id=batch_id,
        evaluation_target=evaluation_target,
    )
    return {
        "release_id": binding["release_id"],
        "principal_id": binding["principal_id"],
        "session_ids": [binding["session_id"]],
        "roles": ["report_explain"],
        "max_provider_attempts": max_provider_attempts,
        "max_cost_micro_cny": cost_limit_micro_cny,
        "max_tokens": token_limit,
    }


def dataset_evaluation_target(
    dataset: ReportExplainEvalDataset,
    requested: str,
) -> str:
    normalized = normalize_evaluation_target(requested)
    bound = dataset.manifest.get("evaluation_target")
    if bound is None:
        return normalized
    normalized_bound = normalize_evaluation_target(str(bound))
    if normalized_bound != normalized:
        raise ValueError(
            "evaluation_target 与数据集绑定目标不一致"
        )
    return normalized


def _insert_binding_records(
    conn,
    dataset: ReportExplainEvalDataset,
    binding: dict[str, Any],
    *,
    cost_limit_micro_cny: int,
    token_limit: int,
) -> str:
    release_id = binding["release_id"]
    try:
        release = validate_release_for_evaluation(
            conn,
            release_id,
            binding["evaluation_target"],
        )
    except ReleaseEvaluationTargetError as exc:
        raise ValueError(str(exc)) from exc
    runtime = dict(
        (release["manifest"] or {}).get("runtime_config") or {}
    )
    if (
        runtime.get("probability_algorithm_version")
        != "weighted-hit-v2"
        or not str(
            runtime.get("report_explain_contract_version") or ""
        ).strip()
    ):
        raise ValueError("目标 release 的运行时契约不匹配")
    contract_version = str(
        runtime["report_explain_contract_version"]
    ).strip()
    try:
        contract = report_explain_contract_identity(
            contract_version
        )
    except ValueError as exc:
        raise ValueError(
            "目标 release 的报告解释契约版本不受支持"
        ) from exc
    if dataset.manifest.get("contract_identity") != contract:
        raise ValueError("评测数据集契约与目标 release 不匹配")
    route = conn.execute(
        """
        SELECT route_version
        FROM llm_role_route
        WHERE release_id = %s
          AND role = 'report_explain'
        """,
        (release_id,),
    ).fetchone()
    if (
        route is None
        or route["route_version"] != contract["model_route_version"]
    ):
        raise ValueError("目标 release 缺少匹配的模型路由")

    conn.execute(
        """
        INSERT INTO chat_session (
            id, principal_id, status, title
        ) VALUES (%s, %s, 'active', %s)
        ON CONFLICT (id) DO NOTHING
        """,
        (
            binding["session_id"],
            binding["principal_id"],
            "授权报告解释真实模型评测",
        ),
    )
    session = conn.execute(
        """
        SELECT principal_id
        FROM chat_session
        WHERE id = %s
        """,
        (binding["session_id"],),
    ).fetchone()
    if (
        session is None
        or session["principal_id"] != binding["principal_id"]
    ):
        raise ValueError("评测 session 身份冲突")

    conn.execute(
        """
        INSERT INTO llm_budget_scope (
            principal_id, session_id, token_limit,
            cost_limit_micro_cny
        ) VALUES (%s, %s, %s, %s)
        ON CONFLICT (principal_id, session_id) DO NOTHING
        """,
        (
            binding["principal_id"],
            binding["session_id"],
            token_limit,
            cost_limit_micro_cny,
        ),
    )
    budget = conn.execute(
        """
        SELECT token_limit, cost_limit_micro_cny, budget_status
        FROM llm_budget_scope
        WHERE principal_id = %s
          AND session_id = %s
        """,
        (binding["principal_id"], binding["session_id"]),
    ).fetchone()
    if (
        budget is None
        or budget["token_limit"] != token_limit
        or budget["cost_limit_micro_cny"]
        != cost_limit_micro_cny
    ):
        raise ValueError("评测预算作用域与授权参数不一致")
    if budget["budget_status"] != "ACTIVE":
        raise ValueError("评测预算作用域已停止")

    for case in dataset.cases:
        case_id = case["case_id"]
        case_binding = binding["case_runs"][case_id]
        task_input = {
            "evaluation_batch_id": binding["batch_id"],
            "evaluation_case_id": case_id,
            "dataset_version": dataset.manifest["dataset_version"],
            "synthetic_authorized_evaluation": True,
        }
        conn.execute(
            """
            INSERT INTO run (
                run_id, session_id, principal_id,
                parent_result_version, task_kind, task_input,
                state, stage, terminal_reason, release_id
            ) VALUES (
                %s, %s, %s, %s, 'EXPLAIN_RESULT', %s,
                'BLOCKED', 'REPORT_EXPLAIN_EVAL',
                'AUTHORIZED_REAL_MODEL_EVALUATION', %s
            )
            ON CONFLICT (run_id) DO NOTHING
            """,
            (
                case_binding["run_id"],
                binding["session_id"],
                binding["principal_id"],
                binding["parent_result_version"],
                Jsonb(task_input),
                release_id,
            ),
        )
        run = conn.execute(
            """
            SELECT session_id, principal_id, parent_result_version,
                   task_kind, task_input, state, stage, release_id
            FROM run
            WHERE run_id = %s
            """,
            (case_binding["run_id"],),
        ).fetchone()
        if (
            run is None
            or str(run["session_id"]) != binding["session_id"]
            or run["principal_id"] != binding["principal_id"]
            or str(run["parent_result_version"])
            != binding["parent_result_version"]
            or run["task_kind"] != "EXPLAIN_RESULT"
            or run["task_input"] != task_input
            or run["state"] != "BLOCKED"
            or run["stage"] != "REPORT_EXPLAIN_EVAL"
            or run["release_id"] != release_id
        ):
            raise ValueError(f"{case_id}: 评测 run 身份冲突")
    return contract_version


def _session_usage(
    conn,
    binding: dict[str, Any],
) -> tuple[int, int, int, int]:
    row = conn.execute(
        """
        SELECT
            COUNT(attempt.attempt_id)::bigint AS attempts,
            COALESCE(
                SUM(
                    CASE
                        WHEN attempt.status = 'PENDING_RECONCILIATION'
                        THEN attempt.reserved_cost_micro_cny
                        WHEN attempt.status = 'FAILED_NO_CHARGE'
                        THEN 0
                        ELSE COALESCE(
                            attempt.cost_micro_cny,
                            attempt.reserved_cost_micro_cny
                        )
                    END
                ),
                0
            )::bigint AS cost_micro_cny,
            COALESCE(
                SUM(
                    CASE
                        WHEN attempt.status = 'PENDING_RECONCILIATION'
                        THEN attempt.reserved_tokens
                        WHEN attempt.status = 'FAILED_NO_CHARGE'
                        THEN 0
                        ELSE COALESCE(
                            attempt.input_tokens + attempt.output_tokens,
                            attempt.reserved_tokens
                        )
                    END
                ),
                0
            )::bigint AS tokens,
            COUNT(*) FILTER (
                WHERE attempt.status NOT IN (
                    'SUCCEEDED',
                    'FAILED_NO_CHARGE'
                )
                OR (
                    attempt.status = 'SUCCEEDED'
                    AND (
                        attempt.cost_micro_cny IS NULL
                        OR attempt.input_tokens IS NULL
                        OR attempt.output_tokens IS NULL
                    )
                )
            )::bigint AS unknown_usage
        FROM llm_provider_attempt attempt
        JOIN llm_logical_call call
          ON call.logical_call_pk = attempt.logical_call_pk
        WHERE call.principal_id = %s
          AND call.session_id = %s
          AND call.release_id = %s
          AND call.role = 'report_explain'
        """,
        (
            binding["principal_id"],
            binding["session_id"],
            binding["release_id"],
        ),
    ).fetchone()
    return (
        int(row["attempts"]),
        int(row["cost_micro_cny"]),
        int(row["tokens"]),
        int(row["unknown_usage"]),
    )


def _assert_evaluation_budget_available(
    conn,
    binding: dict[str, Any],
    *,
    max_provider_attempts: int,
    cost_limit_micro_cny: int,
    token_limit: int,
) -> tuple[int, int, int, int]:
    attempts, cost, tokens, unknown_usage = _session_usage(
        conn,
        binding,
    )
    if unknown_usage:
        raise RuntimeError("评测存在费用或 token 未知的 provider attempt")
    if attempts >= max_provider_attempts:
        raise RuntimeError("provider attempts 已达授权上限")
    if cost >= cost_limit_micro_cny:
        raise RuntimeError("provider 费用已达授权上限")
    if tokens >= token_limit:
        raise RuntimeError("provider token 已达授权上限")
    return attempts, cost, tokens, unknown_usage


def _assert_evaluation_usage_within_limit(
    usage: tuple[int, int, int, int],
    *,
    max_provider_attempts: int,
    cost_limit_micro_cny: int,
    token_limit: int,
) -> None:
    attempts, cost, tokens, unknown_usage = usage
    if unknown_usage:
        raise RuntimeError("评测存在费用或 token 未知的 provider attempt")
    if attempts > max_provider_attempts:
        raise RuntimeError("provider attempts 超过授权上限")
    if cost > cost_limit_micro_cny:
        raise RuntimeError("provider 费用超过授权上限")
    if tokens > token_limit:
        raise RuntimeError("provider token 超过授权上限")


class _BudgetGuardedReportModel:
    def __init__(
        self,
        model: ReportExplanationModel,
        before_call,
    ) -> None:
        self._model = model
        self._before_call = before_call

    async def plan(self, request):
        try:
            self._before_call()
        except RuntimeError as exc:
            raise ReportExplainUnavailable(
                "MODEL_BUDGET_EXHAUSTED"
            ) from exc
        return await self._model.plan(request)

    async def answer(self, request):
        try:
            self._before_call()
        except RuntimeError as exc:
            raise ReportExplainUnavailable(
                "MODEL_BUDGET_EXHAUSTED"
            ) from exc
        return await self._model.answer(request)


def _run_ledger_stats(conn, run_id: str) -> tuple[int, int, int]:
    row = conn.execute(
        """
        SELECT
            COUNT(DISTINCT call.logical_call_pk)::bigint AS calls,
            COUNT(attempt.attempt_id)::bigint AS attempts,
            COALESCE(
                SUM(
                    COALESCE(
                        attempt.cost_micro_cny,
                        attempt.reserved_cost_micro_cny
                    )
                ),
                0
            )::bigint AS cost_micro_cny
        FROM llm_logical_call call
        LEFT JOIN llm_provider_attempt attempt
          ON attempt.logical_call_pk = call.logical_call_pk
        WHERE call.run_id = %s
        """,
        (run_id,),
    ).fetchone()
    return (
        int(row["calls"]),
        int(row["attempts"]),
        int(row["cost_micro_cny"]),
    )


def _unique_strings(values) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)


def build_real_outcome(
    *,
    case_id: str,
    payload: dict[str, Any],
    decision_rounds: int,
    tool_calls_used: int,
    model_call_count: int,
    provider_attempt_count: int,
    provider_cost_micro_cny: int,
    latency_ms: int,
) -> ReportExplainCaseOutcome:
    citations = [
        item
        for item in payload.get("citations", ())
        if isinstance(item, dict)
    ]
    blocks = [
        item
        for item in payload.get("blocks", ())
        if isinstance(item, dict)
    ]
    actions = [
        item
        for item in payload.get("suggested_actions", ())
        if isinstance(item, dict)
    ]
    fact_refs = _unique_strings(payload.get("fact_refs", ()))
    cited_fact_refs = _unique_strings(
        fact_ref
        for block in blocks
        if block.get("evidence_ids")
        for fact_ref in block.get("fact_refs", ())
    )
    cited_critical_count = len(
        set(fact_refs) & set(cited_fact_refs)
    )
    status = payload.get("status")
    return ReportExplainCaseOutcome(
        case_id=case_id,
        routed_intent="EXPLAIN_RESULT",
        terminal_state="SUCCEEDED",
        explanation_status=(
            str(status) if status is not None else None
        ),
        degraded=bool(payload.get("degraded", False)),
        degradation_reason=str(
            payload.get("degradation_reason") or ""
        ),
        failure_reason=str(payload.get("failure_reason") or ""),
        answer=str(payload.get("answer") or ""),
        candidate_refs=_unique_strings(
            payload.get("candidate_refs", ())
        ),
        fact_refs=fact_refs,
        evidence_refs=_unique_strings(
            item.get("evidence_id") for item in citations
        ),
        citation_release_ids=_unique_strings(
            item.get("release_id") for item in citations
        ),
        suggested_action_kinds=_unique_strings(
            item.get("kind") for item in actions
        ),
        decision_rounds=decision_rounds,
        tool_calls_used=tool_calls_used,
        model_call_count=model_call_count,
        provider_attempt_count=provider_attempt_count,
        provider_cost_micro_cny=provider_cost_micro_cny,
        latency_ms=latency_ms,
        critical_fact_count=len(fact_refs),
        cited_critical_fact_count=cited_critical_count,
        critical_fact_contradictions=0,
        parent_result_changed=False,
        created_revision_run=False,
        human_reviewed=False,
        human_answer_quality_pass=None,
    )


async def _execute_cases(
    *,
    dataset: ReportExplainEvalDataset,
    binding: dict[str, Any],
    conn,
    llm_gateway: str,
    max_provider_attempts: int,
    cost_limit_micro_cny: int,
    token_limit: int,
    report_explain_contract_version: str,
    model: ReportExplanationModel | None = None,
    policy_retriever: ReportPolicyRetriever | None = None,
) -> list[ReportExplainCaseOutcome]:
    if (
        dataset_requires_policy_retrieval(dataset)
        and policy_retriever is None
    ):
        raise RuntimeError(
            "政策问答评测必须注入真实政策检索器，"
            "不能使用契约 fixture"
        )
    channel = None
    if model is None:
        channel = grpc.aio.insecure_channel(llm_gateway)
        try:
            await asyncio.wait_for(
                channel.channel_ready(),
                timeout=10,
            )
        except Exception as exc:
            await channel.close()
            raise RuntimeError(
                "无法连接授权评测 LLM Gateway"
            ) from exc
        model = GrpcReportExplanationModel(channel)
    model = _BudgetGuardedReportModel(
        model,
        lambda: _assert_evaluation_budget_available(
            conn,
            binding,
            max_provider_attempts=max_provider_attempts,
            cost_limit_micro_cny=cost_limit_micro_cny,
            token_limit=token_limit,
        ),
    )
    agent = ReportExplanationAgent(
        model,
        policy_retriever=policy_retriever,
    )
    outcomes: list[ReportExplainCaseOutcome] = []
    try:
        for case in dataset.cases:
            case_id = case["case_id"]
            case_binding = binding["case_runs"][case_id]
            started_at = time.monotonic()
            explanation = await agent.explain(
                result_version=UUID(case_binding["result_version"]),
                parent_result_version=UUID(
                    binding["parent_result_version"]
                ),
                principal_id=binding["principal_id"],
                session_id=UUID(binding["session_id"]),
                run_id=UUID(case_binding["run_id"]),
                release_id=binding["release_id"],
                question=case["question"],
                parent_payload=dataset.parent_report,
                scope=evaluation_scope_for_case(case),
                eligibility_artifact=(
                    dataset.eligibility_artifact
                ),
                applicable_as_of=date.fromisoformat(
                    str(
                        dataset.eligibility_artifact.get(
                            "applicable_as_of"
                        )
                        or "2025-06-01"
                    )
                ),
                conversation_context=case.get(
                    "conversation_context"
                ),
                report_explain_contract_version=(
                    report_explain_contract_version
                ),
                effective_mode=case.get("effective_mode"),
            )
            latency_ms = max(
                1,
                round((time.monotonic() - started_at) * 1000),
            )
            (
                model_calls,
                provider_attempts,
                provider_cost,
            ) = _run_ledger_stats(
                conn,
                case_binding["run_id"],
            )
            outcome = build_real_outcome(
                case_id=case_id,
                payload=explanation.payload,
                decision_rounds=explanation.decision_rounds,
                tool_calls_used=explanation.tool_calls_used,
                model_call_count=model_calls,
                provider_attempt_count=provider_attempts,
                provider_cost_micro_cny=provider_cost,
                latency_ms=latency_ms,
            )
            outcomes.append(outcome)
            print(
                f"{case_id} status={outcome.explanation_status} "
                f"degraded={str(outcome.degraded).lower()} "
                f"calls={model_calls} attempts={provider_attempts} "
                f"cost_micro_cny={provider_cost}",
                flush=True,
            )
            if (
                outcome.degraded
                and outcome.degradation_reason
                in FATAL_DEGRADATION_REASONS
            ):
                raise RuntimeError(
                    f"{case_id}: {outcome.degradation_reason}"
                )
            _assert_evaluation_usage_within_limit(
                _session_usage(conn, binding),
                max_provider_attempts=max_provider_attempts,
                cost_limit_micro_cny=cost_limit_micro_cny,
                token_limit=token_limit,
            )
        return outcomes
    finally:
        if channel is not None:
            await channel.close()


def _write_outcomes(
    path: Path,
    outcomes: list[ReportExplainCaseOutcome],
) -> None:
    if path.exists():
        raise RuntimeError("拒绝覆盖已有 outcomes.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = "\n".join(
        json.dumps(
            report_explain_outcome_payload(outcome),
            ensure_ascii=False,
            sort_keys=True,
        )
        for outcome in outcomes
    ) + "\n"
    with path.open("x", encoding="utf-8") as handle:
        handle.write(rendered)


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        validate_run_limits(
            max_provider_attempts=args.max_provider_attempts,
            cost_limit_micro_cny=args.cost_limit_micro_cny,
            token_limit=args.token_limit,
        )
        evaluation_target = normalize_evaluation_target(
            args.evaluation_target
        )
        dataset = load_report_explain_eval_dataset(args.dataset)
        dataset_evaluation_target(dataset, evaluation_target)
        binding = evaluation_binding(
            dataset,
            batch_id=args.batch_id,
            evaluation_target=evaluation_target,
        )
        if args.print_binding:
            print(
                json.dumps(
                    binding,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if args.print_gateway_policy:
            print(
                json.dumps(
                    gateway_evaluation_policy(
                        dataset,
                        batch_id=args.batch_id,
                        evaluation_target=evaluation_target,
                        max_provider_attempts=(
                            args.max_provider_attempts
                        ),
                        cost_limit_micro_cny=(
                            args.cost_limit_micro_cny
                        ),
                        token_limit=args.token_limit,
                    ),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        if not args.dsn or not args.llm_gateway or not args.output:
            raise ValueError(
                "实际执行时必须提供 --dsn、--llm-gateway 和 --output"
            )
        if dataset.manifest["owner_status"] != "SIGNED_OFF":
            raise ValueError(
                "真实模型评测只接受 SIGNED_OFF 数据集"
            )
        if args.output.exists():
            raise RuntimeError("拒绝覆盖已有 outcomes.jsonl")
        policy_retriever: PostgresPolicyRetriever | None = None
        if dataset_requires_policy_retrieval(dataset):
            policy_retriever = PostgresPolicyRetriever(
                args.dsn,
                evaluation_release_id=binding["release_id"],
                evaluation_target=evaluation_target,
                strict_embedding=True,
            )
            policy_retriever.preflight_evaluation(
                binding["release_id"]
            )
        with psycopg.connect(
            args.dsn,
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            with conn.transaction():
                contract_version = _insert_binding_records(
                    conn,
                    dataset,
                    binding,
                    cost_limit_micro_cny=(
                        args.cost_limit_micro_cny
                    ),
                    token_limit=args.token_limit,
                )
            outcomes = asyncio.run(
                _execute_cases(
                    dataset=dataset,
                    binding=binding,
                    conn=conn,
                    llm_gateway=args.llm_gateway,
                    max_provider_attempts=(
                        args.max_provider_attempts
                    ),
                    cost_limit_micro_cny=(
                        args.cost_limit_micro_cny
                    ),
                    token_limit=args.token_limit,
                    report_explain_contract_version=(
                        contract_version
                    ),
                    policy_retriever=policy_retriever,
                )
            )
            attempts, cost, tokens, unknown_usage = _session_usage(
                conn,
                binding,
            )
            _assert_evaluation_usage_within_limit(
                (attempts, cost, tokens, unknown_usage),
                max_provider_attempts=args.max_provider_attempts,
                cost_limit_micro_cny=args.cost_limit_micro_cny,
                token_limit=args.token_limit,
            )
        _write_outcomes(args.output, outcomes)
        print(
            f"outcomes={len(outcomes)} attempts={attempts} "
            f"cost_micro_cny={cost} tokens={tokens} "
            f"output={args.output}"
        )
        return 0
    except PolicyRetrievalError as exc:
        print(
            f"error: {exc.reason}: {exc}",
            file=sys.stderr,
        )
        return 1
    except (
        OSError,
        RuntimeError,
        ValueError,
        psycopg.Error,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
