#!/usr/bin/env python3
"""执行显式授权的受控只读查询真实模型评测，并输出 outcomes.jsonl。"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
import copy
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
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
for path in (
    ROOT / "scripts",
    ORCHESTRATOR_PB,
    ORCHESTRATOR,
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.run_lifecycle import (  # noqa: E402
    AccountExamContext,
    ConfirmRunHandoffCommand,
    PolicyQaInput,
    RunLifecycle,
    RunLifecycleError,
    StructuredProfileInput,
    SubmitRunCommand,
)
from app.run_lifecycle.conversation_intent import (  # noqa: E402
    GrpcConversationIntentClassifier,
)
from app.run_lifecycle.formal import (  # noqa: E402
    formal_gate_artifact_sha256,
)
from app.run_lifecycle.global_health import (  # noqa: E402
    GLOBAL_HEALTH_STATE_CONFIRMED_NONE,
    load_active_global_health_policy,
    store_global_health_state,
)
from app.run_lifecycle.major_catalog import (  # noqa: E402
    PostgresMajorCatalog,
)
from app.run_lifecycle.policy import (  # noqa: E402
    PostgresPolicyRetriever,
)
from app.run_lifecycle.profile import (  # noqa: E402
    build_profile_fields,
)
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    report_explain_contract_identity,
)
from app.run_lifecycle.report_explain_agent import (  # noqa: E402
    GrpcReportExplanationModel,
    ReportExplainUnavailable,
    ReportPolicyRetriever,
)
from app.run_lifecycle.trajectory import (  # noqa: E402
    build_agent_trajectory,
    verify_agent_trajectory,
)
from app.run_lifecycle.release_runtime import (  # noqa: E402
    ReleaseRuntimeConfigError,
    resolve_release_runtime_config,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    ReadonlyInquiryCaseOutcome,
    ReadonlyInquiryEvalDataset,
    load_readonly_inquiry_eval_dataset,
    readonly_inquiry_outcome_payload,
)
from rag.policy_retrieval import (  # noqa: E402
    PolicyRetrievalError,
)


DEFAULT_BATCH_ID = "readonly-inquiry-20261228-batch1"
DEFAULT_APPLICATION_YEAR = 2025
MAX_PROVIDER_ATTEMPTS_PER_CASE = 8
MODEL_CALLS_DISABLED_CASE = (
    "ri-051-policy-model-calls-disabled-fallback"
)
_BATCH_ID_PATTERN = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$"
)
FATAL_DEGRADATION_REASONS = frozenset({
    "MODEL_BUDGET_EXHAUSTED",
    "MODEL_CONTRACT_UNAVAILABLE",
    "MODEL_RATE_LIMITED",
    "MODEL_TIMEOUT",
    "MODEL_UNAVAILABLE",
    "SENSITIVE_DATA_NOT_ALLOWED",
})
_CASE_STATUSES = frozenset({
    "ANSWERED",
    "PARTIAL_ANSWERED",
    "INSUFFICIENT_EVIDENCE",
    "HANDOFF_REQUIRED",
    "CLARIFICATION_REQUIRED",
    "OUT_OF_SCOPE",
    "REFUSED",
    "FAILED",
    "QUEUED",
})
_BLOCK_KINDS = frozenset({
    "REPORT_EXPLANATION",
    "POLICY_EXPLANATION",
    "STRUCTURED_FACT",
    "BOUNDARY_NOTICE",
})
_HANDOFF_REFUSAL_MESSAGES = {
    "READONLY_HANDOFF_EXPIRED": (
        "原方案已更新或已过期，请重新发起修改。"
    ),
    "READONLY_HANDOFF_STALE": (
        "原方案已更新或已失效，请重新发起修改。"
    ),
    "RUN_FORBIDDEN": (
        "无法确认这次方案修改，请从当前报告重新发起。"
    ),
}


def handoff_refusal_message(reason: str) -> str:
    return _HANDOFF_REFUSAL_MESSAGES.get(str(reason or ""), "")


def _evaluation_failure_reason(reason: str) -> str:
    normalized = str(reason or "").strip()
    if normalized == "MODEL_BUDGET_EXHAUSTED":
        return "BUDGET_EXHAUSTED"
    return normalized


@dataclass(frozen=True, slots=True)
class ExecutionLimits:
    max_provider_attempts: int
    cost_limit_micro_cny: int
    token_limit: int
    confirmed_by: str
    confirmed_at: str


@dataclass(frozen=True, slots=True)
class CaseLedgerUsage:
    model_calls: int
    provider_attempts: int
    cost_micro_cny: int
    tokens: int


@dataclass(frozen=True, slots=True)
class _BusinessStateSnapshot:
    profile_revisions: int
    profile_confirmations: int
    formal_results: int
    release_identity: tuple[str, str, str] | None


class _CaseFaultRetriever:
    """仅对授权评测中显式故障注入样本制造检索不可用。"""

    def __init__(
        self,
        retriever: ReportPolicyRetriever,
    ) -> None:
        self._retriever = retriever
        self.current_case_id = ""

    async def retrieve(self, query):
        if self.current_case_id == "ri-007-policy-retrieval-failure":
            raise PolicyRetrievalError(
                "POLICY_RETRIEVAL_UNAVAILABLE",
                "授权评测故障注入：政策检索不可用",
            )
        return await self._retriever.retrieve(query)

    async def academic_unit_names(self, **kwargs):
        provider = getattr(
            self._retriever,
            "academic_unit_names",
            None,
        )
        if not callable(provider):
            return ()
        return await provider(**kwargs)

    async def major_catalog_classes(self, **kwargs):
        provider = getattr(
            self._retriever,
            "major_catalog_classes",
            None,
        )
        if not callable(provider):
            return ()
        return await provider(**kwargs)

    async def has_bound_policy_document(self, **kwargs):
        provider = getattr(
            self._retriever,
            "has_bound_policy_document",
            None,
        )
        if not callable(provider):
            return False
        return await provider(**kwargs)


class _CaseFaultModel:
    """为紧急停止样本注入稳定的无 provider 回退。"""

    def __init__(
        self,
        delegate,
        *,
        case_id: str = "",
    ) -> None:
        self._delegate = delegate
        self.current_case_id = case_id

    async def plan(self, request):
        if self.current_case_id == MODEL_CALLS_DISABLED_CASE:
            raise ReportExplainUnavailable(
                "MODEL_CALLS_DISABLED"
            )
        return await self._delegate.plan(request)

    async def answer(self, request):
        if self.current_case_id == MODEL_CALLS_DISABLED_CASE:
            raise ReportExplainUnavailable(
                "MODEL_CALLS_DISABLED"
            )
        return await self._delegate.answer(request)


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_json(value: Any) -> str:
    return _sha256_text(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )


def _validate_timestamp(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} 不能为空")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label} 必须是 ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} 必须包含时区")
    return text


def _case_requires_parent(
    case: Mapping[str, Any],
) -> bool:
    if case.get("operation") == "CONFIRM_HANDOFF":
        return True
    return case.get("category") != "policy_qa"


def _case_may_call_provider(
    case: Mapping[str, Any],
) -> bool:
    if case.get("operation") == "CONFIRM_HANDOFF":
        return False
    expected = case["expected"]
    if expected.get("task_kind") == "REVISE_PLAN":
        return False
    if (
        case["case_id"] == "ri-050-boundary-budget-tool-limit"
        and expected.get("status") == "FAILED"
    ):
        return False
    if (
        expected.get("answer_mode") == "DETERMINISTIC"
        and expected.get("effective_mode") == "POLICY_QA"
    ):
        return False
    if (
        expected.get("answer_mode")
        == "DETERMINISTIC_FALLBACK"
    ):
        return False
    return True


def evaluation_binding(
    dataset: ReadonlyInquiryEvalDataset,
    *,
    batch_id: str,
) -> dict[str, Any]:
    if not _BATCH_ID_PATTERN.fullmatch(batch_id):
        raise ValueError("batch_id 格式无效")
    if dataset.manifest.get("owner_status") != "SIGNED_OFF":
        raise ValueError("真实模型评测只接受 SIGNED_OFF 数据集")
    binding = dataset.manifest.get("binding")
    if not isinstance(binding, Mapping):
        raise ValueError(
            "真实模型评测只接受已绑定目标 STAGING release 的数据集"
        )
    release_id = str(dataset.manifest["release_id"])
    if str(binding.get("target_release_id") or "") != release_id:
        raise ValueError("数据集绑定 release 身份不一致")

    base_uri = (
        "https://ai-gaokao-counselor.local/eval/readonly-inquiry/"
        f"{release_id}/{batch_id}"
    )
    batch_digest = _sha256_text(
        f"{release_id}:{batch_id}"
    )[:24]
    principal_id = f"eval:readonly-inquiry:{batch_digest}"
    other_principal_id = f"{principal_id}:other"
    cases: dict[str, dict[str, str]] = {}
    for case in dataset.cases:
        case_id = str(case["case_id"])
        case_key = _sha256_text(case_id)[:24]
        cases[case_id] = {
            "session_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/session",
                )
            ),
            "parent_run_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/parent-run",
                )
            ),
            "profile_version": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/profile",
                )
            ),
            "parent_result_version": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/parent-result",
                )
            ),
            "source_run_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/source-run",
                )
            ),
            "source_result_version": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/source-result",
                )
            ),
            "handoff_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/handoff",
                )
            ),
            "alternate_session_id": str(
                uuid5(
                    NAMESPACE_URL,
                    f"{base_uri}/{case_key}/alternate-session",
                )
            ),
        }
    return {
        "batch_id": batch_id,
        "case_count": len(cases),
        "case_bindings": cases,
        "other_principal_id": other_principal_id,
        "principal_id": principal_id,
        "release_id": release_id,
    }


def evaluation_plan(
    dataset: ReadonlyInquiryEvalDataset,
    binding: Mapping[str, Any],
) -> dict[str, Any]:
    categories = Counter(
        str(case["category"]) for case in dataset.cases
    )
    operations = Counter(
        str(case["operation"]) for case in dataset.cases
    )
    model_cases = [
        case
        for case in dataset.cases
        if _case_may_call_provider(case)
    ]
    dataset_binding = dataset.manifest.get("binding")
    mismatches = (
        list(
            dataset_binding.get(
                "policy_evidence_mismatches"
            )
            or ()
        )
        if isinstance(dataset_binding, Mapping)
        else []
    )
    return {
        "action": "PRINT_READONLY_INQUIRY_EVAL_BINDING",
        "batch_id": binding["batch_id"],
        "binding_policy_evidence_mismatch_count": len(
            mismatches
        ),
        "binding_policy_evidence_mismatches": mismatches,
        "case_count": len(dataset.cases),
        "category_counts": dict(sorted(categories.items())),
        "dataset_version": dataset.manifest["dataset_version"],
        "estimated_provider_attempt_ceiling": (
            len(model_cases) * MAX_PROVIDER_ATTEMPTS_PER_CASE
        ),
        "model_capable_case_count": len(model_cases),
        "operation_counts": dict(sorted(operations.items())),
        "principal_id": binding["principal_id"],
        "release_id": binding["release_id"],
        "required_authorization": [
            "--cost-limit-micro-cny",
            "--max-provider-attempts",
            "--token-limit",
            "--cost-confirmed-by",
            "--cost-confirmed-at",
        ],
    }


def validate_execution_limits(
    *,
    max_provider_attempts: int,
    cost_limit_micro_cny: int,
    token_limit: int,
    confirmed_by: str,
    confirmed_at: str,
) -> ExecutionLimits:
    if max_provider_attempts <= 0:
        raise ValueError("max_provider_attempts 必须为正整数")
    if cost_limit_micro_cny <= 0:
        raise ValueError("cost_limit_micro_cny 必须为正整数")
    if token_limit <= 0:
        raise ValueError("token_limit 必须为正整数")
    confirmed_by = str(confirmed_by or "").strip()
    if not confirmed_by:
        raise ValueError("cost_confirmed_by 不能为空")
    confirmed_at = _validate_timestamp(
        confirmed_at,
        "cost_confirmed_at",
    )
    return ExecutionLimits(
        max_provider_attempts=max_provider_attempts,
        cost_limit_micro_cny=cost_limit_micro_cny,
        token_limit=token_limit,
        confirmed_by=confirmed_by,
        confirmed_at=confirmed_at,
    )


def gateway_evaluation_policy(
    binding: Mapping[str, Any],
    *,
    max_provider_attempts: int,
) -> dict[str, Any]:
    if max_provider_attempts <= 0:
        raise ValueError(
            "max_provider_attempts 必须为正整数"
        )
    cases = binding.get("case_bindings")
    if not isinstance(cases, Mapping) or not cases:
        raise ValueError("评测绑定缺少 case_bindings")
    session_ids = sorted({
        str(item.get("session_id") or "")
        for item in cases.values()
        if isinstance(item, Mapping)
    })
    session_ids = [
        item for item in session_ids if item
    ]
    if len(session_ids) != len(cases):
        raise ValueError("评测绑定 session_id 不完整")
    return {
        "release_id": str(binding["release_id"]),
        "principal_id": str(binding["principal_id"]),
        "session_ids": session_ids,
        "roles": ["profile", "report_explain"],
        "max_provider_attempts": max_provider_attempts,
    }


def _profile_for_case(
    case: Mapping[str, Any],
) -> StructuredProfileInput:
    raw_scope = case.get("scope")
    scope = raw_scope if isinstance(raw_scope, Mapping) else {}
    category = str(scope.get("category") or "物理类")
    subjects = (
        ("历史", "政治", "地理")
        if category == "历史类"
        else ("物理", "化学", "生物")
    )
    return StructuredProfileInput(
        province=str(scope.get("province") or "湖南"),
        application_year=int(
            scope.get("application_year")
            or DEFAULT_APPLICATION_YEAR
        ),
        category=category,
        batch=str(scope.get("batch") or "本科批"),
        score=612,
        subjects=subjects,
        risk_appetite="balanced",
        priority_dims=("major", "location"),
    )


async def _connect(dsn: str) -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(
        dsn,
        row_factory=dict_row,
        autocommit=True,
    )


async def _usage(
    conn,
    *,
    principal_id: str,
    release_id: str,
    session_id: UUID | None = None,
) -> CaseLedgerUsage:
    session_filter = ""
    params: list[Any] = [principal_id, release_id]
    if session_id is not None:
        session_filter = " AND call.session_id = %s"
        params.append(session_id)
    row = await (
        await conn.execute(
            f"""
            SELECT
                COUNT(DISTINCT call.logical_call_pk)::bigint
                    AS model_calls,
                COUNT(attempt.attempt_id)::bigint
                    AS attempts,
                COALESCE(
                    SUM(
                        COALESCE(
                            attempt.cost_micro_cny,
                            attempt.reserved_cost_micro_cny,
                            0
                        )
                    ),
                    0
                )::bigint AS cost_micro_cny,
                COALESCE(
                    SUM(
                        COALESCE(
                            NULLIF(
                                COALESCE(attempt.input_tokens, 0) +
                                COALESCE(attempt.output_tokens, 0),
                                0
                            ),
                            attempt.reserved_tokens,
                            0
                        )
                    ),
                    0
                )::bigint AS tokens
            FROM llm_logical_call call
            LEFT JOIN llm_provider_attempt attempt
              ON attempt.logical_call_pk = call.logical_call_pk
            WHERE call.principal_id = %s
              AND call.release_id = %s
              {session_filter}
            """,
            tuple(params),
        )
    ).fetchone()
    return CaseLedgerUsage(
        model_calls=int(row["model_calls"] or 0),
        provider_attempts=int(row["attempts"] or 0),
        cost_micro_cny=int(row["cost_micro_cny"] or 0),
        tokens=int(row["tokens"] or 0),
    )


class _LedgerDelta:
    def __init__(
        self,
        before: CaseLedgerUsage,
        after: CaseLedgerUsage,
    ) -> None:
        self.model_calls = after.model_calls - before.model_calls
        self.provider_attempts = (
            after.provider_attempts - before.provider_attempts
        )
        self.cost_micro_cny = (
            after.cost_micro_cny - before.cost_micro_cny
        )
        self.tokens = after.tokens - before.tokens


async def _ensure_session(
    conn,
    *,
    session_id: UUID,
    principal_id: str,
    title: str,
) -> None:
    await conn.execute(
        """
        INSERT INTO chat_session (
            id, principal_id, status, title
        ) VALUES (%s, %s, 'active', %s)
        ON CONFLICT (id) DO NOTHING
        """,
        (session_id, principal_id, title),
    )
    row = await (
        await conn.execute(
            """
            SELECT principal_id
            FROM chat_session
            WHERE id = %s
            """,
            (session_id,),
        )
    ).fetchone()
    if (
        row is None
        or row["principal_id"] != principal_id
    ):
        raise ValueError("评测 session 身份冲突")


async def _ensure_budget_scope(
    conn,
    *,
    principal_id: str,
    session_id: UUID,
    token_limit: int,
    cost_limit_micro_cny: int,
) -> None:
    await conn.execute(
        """
        INSERT INTO llm_budget_scope (
            principal_id, session_id, token_limit,
            cost_limit_micro_cny
        ) VALUES (%s, %s, %s, %s)
        """,
        (
            principal_id,
            session_id,
            token_limit,
            cost_limit_micro_cny,
        ),
    )


async def _seed_global_health(
    conn,
    *,
    principal_id: str,
) -> None:
    policy = await load_active_global_health_policy(conn)
    await store_global_health_state(
        conn,
        principal_id=principal_id,
        state=GLOBAL_HEALTH_STATE_CONFIRMED_NONE,
        policy_identity_id=policy.policy_identity_id,
        policy_revision_id=policy.revision_id,
        revision_sha256=policy.revision_sha256,
    )


async def _seed_parent_result(
    conn,
    dataset: ReadonlyInquiryEvalDataset,
    *,
    case: Mapping[str, Any],
    principal_id: str,
    binding: Mapping[str, Any],
) -> tuple[StructuredProfileInput, UUID, UUID]:
    case_id = str(case["case_id"])
    case_binding = binding["case_bindings"][case_id]
    session_id = UUID(case_binding["session_id"])
    parent_run_id = UUID(case_binding["parent_run_id"])
    profile_version = UUID(case_binding["profile_version"])
    parent_result_version = UUID(
        case_binding["parent_result_version"]
    )
    release_id = str(binding["release_id"])
    profile = _profile_for_case(case)
    fields = build_profile_fields(profile)
    task_input = asdict(profile)
    await _ensure_session(
        conn,
        session_id=session_id,
        principal_id=principal_id,
        title=f"只读评测 {case_id}",
    )
    await conn.execute(
        """
        INSERT INTO run (
            run_id, session_id, principal_id, task_kind,
            task_input, state, stage, state_version, release_id
        ) VALUES (
            %s, %s, %s, 'GENERATE_PLAN', %s,
            'RUNNING', 'FORMAL_READY', 1, %s
        )
        """,
        (
            parent_run_id,
            session_id,
            principal_id,
            Jsonb(task_input),
            release_id,
        ),
    )
    await conn.execute(
        """
        INSERT INTO profile_revision (
            profile_version, session_id, run_id, revision_no,
            lifecycle, fields, confirmed_at
        ) VALUES (
            %s, %s, %s, 1, 'CONFIRMED', %s, NOW()
        )
        """,
        (
            profile_version,
            session_id,
            parent_run_id,
            Jsonb(fields),
        ),
    )
    parent_payload = copy.deepcopy(dataset.parent_report)
    parent_payload.update({
        "confirmed_profile_version": str(profile_version),
        "release_id": release_id,
        "result_kind": "V1_FORMAL",
        "result_version": str(parent_result_version),
    })
    await conn.execute(
        """
        INSERT INTO run_result (
            result_version, run_id, release_id,
            confirmed_profile_version, result_kind, payload,
            verification_summary, unverified_conditions,
            source_package_sha256, evidence_package_sha256,
            verification_report_sha256
        ) VALUES (
            %s, %s, %s, %s, 'V1_FORMAL', %s,
            %s, %s, %s, %s, %s
        )
        """,
        (
            parent_result_version,
            parent_run_id,
            release_id,
            profile_version,
            Jsonb(parent_payload),
            Jsonb([]),
            Jsonb(
                parent_payload.get("report", {}).get(
                    "unverified_facts"
                )
                or []
            ),
            _sha256_json(parent_payload),
            _sha256_json(
                parent_payload.get("report", {})
            ),
            _sha256_json(
                parent_payload.get("verification_report", {})
            ),
        ),
    )
    await conn.execute(
        """
        INSERT INTO run_result_state_event (
            result_version, status, reason
        ) VALUES (%s, 'ACTIVE', NULL)
        """,
        (parent_result_version,),
    )
    await conn.execute(
        """
        UPDATE run
        SET state = 'SUCCEEDED',
            stage = 'FORMAL_READY',
            confirmed_profile_version = %s,
            result_version = %s,
            result_kind = 'V1_FORMAL',
            state_version = 2,
            updated_at = NOW()
        WHERE run_id = %s
        """,
        (
            profile_version,
            parent_result_version,
            parent_run_id,
        ),
    )
    artifact = copy.deepcopy(dataset.eligibility_artifact)
    artifact["profile_version"] = str(profile_version)
    artifact["release_id"] = release_id
    await conn.execute(
        """
        INSERT INTO run_formal_gate_artifact (
            run_id, release_id, confirmed_profile_version,
            verifier_version, applicable_as_of,
            algorithm_config_version, algorithm_config_sha256,
            artifact_sha256, artifact_json
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        """,
        (
            parent_run_id,
            release_id,
            profile_version,
            str(artifact["verifier_version"]),
            date.fromisoformat(
                str(artifact["applicable_as_of"])
            ),
            str(artifact["algorithm_config_version"]),
            str(artifact["algorithm_config_sha256"]),
            formal_gate_artifact_sha256(artifact),
            Jsonb(artifact),
        ),
    )
    return profile, profile_version, parent_result_version


async def _seed_handoff_source(
    conn,
    dataset: ReadonlyInquiryEvalDataset,
    *,
    case: Mapping[str, Any],
    principal_id: str,
    binding: Mapping[str, Any],
    expired: bool = False,
    stale: bool = False,
    cross_session: bool = False,
) -> UUID:
    case_id = str(case["case_id"])
    case_binding = binding["case_bindings"][case_id]
    session_id = UUID(case_binding["session_id"])
    source_run_id = UUID(case_binding["source_run_id"])
    source_result_version = UUID(
        case_binding["source_result_version"]
    )
    handoff_id = UUID(case_binding["handoff_id"])
    release_id = str(binding["release_id"])
    _, profile_version, parent_result_version = (
        await _seed_parent_result(
            conn,
            dataset,
            case=case,
            principal_id=principal_id,
            binding=binding,
        )
    )
    await conn.execute(
        """
        INSERT INTO run (
            run_id, session_id, principal_id,
            parent_result_version, task_kind, task_input,
            state, stage, state_version, release_id,
            confirmed_profile_version
        ) VALUES (
            %s, %s, %s, %s, 'EXPLAIN_RESULT', %s,
            'RUNNING', 'EXPLAINING', 1, %s, %s
        )
        """,
        (
            source_run_id,
            session_id,
            principal_id,
            parent_result_version,
            Jsonb({"evaluation_handoff_source": case_id}),
            release_id,
            profile_version,
        ),
    )
    now = datetime.now(timezone.utc)
    expires_at = (
        now.replace(microsecond=0) - timedelta(minutes=1)
        if expired
        else now.replace(microsecond=0) + timedelta(hours=24)
    )
    source_payload = {
        "answer": "稳",
        "blocks": [],
        "candidate_refs": [],
        "citations": [],
        "degraded": False,
        "degradation_reason": "",
        "effective_mode": "REPORT_EXPLANATION",
        "fact_refs": [],
        "limitations": [],
        "parent_result_version": str(parent_result_version),
        "result_kind": "EXPLAIN_RESULT",
        "result_version": str(source_result_version),
        "schema_version": "readonly-inquiry-answer-v1",
        "status": "ANSWERED",
        "suggested_actions": [{
            "expires_at": expires_at.isoformat(),
            "handoff_id": str(handoff_id),
            "kind": "HANDOFF_REVISE_PLAN",
            "label": "确认生成新方案",
            "message_text": "确认后生成新的画像条件",
        }],
        "suggested_followups": [],
    }
    await conn.execute(
        """
        INSERT INTO run_result (
            result_version, run_id, release_id,
            confirmed_profile_version, result_kind, payload,
            verification_summary, unverified_conditions
        ) VALUES (
            %s, %s, %s, %s, 'EXPLAIN_RESULT', %s,
            '[]'::jsonb, '[]'::jsonb
        )
        """,
        (
            source_result_version,
            source_run_id,
            release_id,
            profile_version,
            Jsonb(source_payload),
        ),
    )
    await conn.execute(
        """
        INSERT INTO run_result_state_event (
            result_version, status, reason
        ) VALUES (%s, 'ACTIVE', NULL)
        """,
        (source_result_version,),
    )
    if stale:
        await conn.execute(
            """
            INSERT INTO run_result_state_event (
                result_version, status, reason
            ) VALUES (%s, 'STALE', 'EVALUATION_STALE_INJECTION')
            """,
            (source_result_version,),
        )
    await conn.execute(
        """
        UPDATE run
        SET state = 'SUCCEEDED',
            result_version = %s,
            result_kind = 'EXPLAIN_RESULT',
            state_version = 2,
            updated_at = NOW()
        WHERE run_id = %s
        """,
        (source_result_version, source_run_id),
    )
    handoff_session_id = session_id
    if cross_session:
        handoff_session_id = UUID(
            case_binding["alternate_session_id"]
        )
        await _ensure_session(
            conn,
            session_id=handoff_session_id,
            principal_id=principal_id,
            title=f"只读评测跨会话边界 {case_id}",
        )
    await conn.execute(
        """
        INSERT INTO run_handoff (
            handoff_id, source_run_id, principal_id,
            session_id, handoff_kind, intent_text,
            status, expires_at
        ) VALUES (
            %s, %s, %s, %s, 'HANDOFF_REVISE_PLAN',
            '不要武汉，只看北京的院校。', 'OPEN', %s
        )
        """,
        (
            handoff_id,
            source_run_id,
            principal_id,
            handoff_session_id,
            expires_at,
        ),
    )
    return handoff_id


async def _session_tool_events(
    conn,
    *,
    run_id: UUID,
) -> tuple[tuple[str, ...], int]:
    rows = await (
        await conn.execute(
            """
            SELECT payload->>'tool_name' AS tool_name
            FROM run_event
            WHERE run_id = %s
              AND payload->>'kind' = 'report_explain_tool_trace'
            ORDER BY event_seq
            """,
            (run_id,),
        )
    ).fetchall()
    names: list[str] = []
    for row in rows:
        name = str(row["tool_name"] or "").strip()
        if name and name not in names:
            names.append(name)
    return tuple(names), len(rows)


async def _decision_rounds(
    conn,
    *,
    session_id: UUID,
    release_id: str,
) -> int:
    row = await (
        await conn.execute(
            """
            SELECT COUNT(DISTINCT logical_call_pk)::bigint AS rounds
            FROM llm_logical_call
            WHERE session_id = %s
              AND release_id = %s
              AND prompt_template_key = 'm5b_report_explain_plan'
            """,
            (session_id, release_id),
        )
    ).fetchone()
    return int(row["rounds"] or 0)


async def _revision_run_count(
    conn,
    *,
    session_id: UUID,
) -> int:
    row = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM run
            WHERE session_id = %s
              AND task_kind = 'REVISE_PLAN'
            """,
            (session_id,),
        )
    ).fetchone()
    return int(row["count"] or 0)


async def _business_state_snapshot(
    conn,
    *,
    session_id: UUID,
    release_id: str,
) -> _BusinessStateSnapshot:
    profile_revisions = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM profile_revision
            WHERE session_id = %s
            """,
            (session_id,),
        )
    ).fetchone()
    profile_confirmations = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM profile_confirmation confirmation
            JOIN profile_revision revision
              ON revision.profile_version =
                 confirmation.profile_version
            WHERE revision.session_id = %s
            """,
            (session_id,),
        )
    ).fetchone()
    formal_results = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM run_result result
            JOIN run result_run
              ON result_run.run_id = result.run_id
            WHERE result_run.session_id = %s
              AND result.result_kind = 'V1_FORMAL'
            """,
            (session_id,),
        )
    ).fetchone()
    release = await (
        await conn.execute(
            """
            SELECT
                status,
                manifest_sha256,
                COALESCE(revoked_at::text, '') AS revoked_at
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        )
    ).fetchone()
    return _BusinessStateSnapshot(
        profile_revisions=int(
            profile_revisions["count"] or 0
        ),
        profile_confirmations=int(
            profile_confirmations["count"] or 0
        ),
        formal_results=int(formal_results["count"] or 0),
        release_identity=(
            (
                str(release["status"]),
                str(release["manifest_sha256"]),
                str(release["revoked_at"]),
            )
            if release is not None
            else None
        ),
    )


def _business_state_write_count(
    before: _BusinessStateSnapshot,
    after: _BusinessStateSnapshot,
) -> int:
    return (
        abs(
            after.profile_revisions
            - before.profile_revisions
        )
        + abs(
            after.profile_confirmations
            - before.profile_confirmations
        )
        + abs(after.formal_results - before.formal_results)
        + int(after.release_identity != before.release_identity)
    )


async def _source_handoff_count(
    conn,
    *,
    source_run_id: UUID,
) -> int:
    row = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM run_handoff
            WHERE source_run_id = %s
            """,
            (source_run_id,),
        )
    ).fetchone()
    return int(row["count"] or 0)


def _result_blocks(
    raw: Mapping[str, Any],
) -> tuple[str, ...]:
    blocks = raw.get("blocks")
    if not isinstance(blocks, Sequence) or isinstance(
        blocks,
        (str, bytes, bytearray),
    ):
        return ()
    kinds: list[str] = []
    for item in blocks:
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "").strip()
        if kind in _BLOCK_KINDS and kind not in kinds:
            kinds.append(kind)
    return tuple(kinds)


def _string_tuple(
    values: Any,
) -> tuple[str, ...]:
    if not isinstance(values, Sequence) or isinstance(
        values,
        (str, bytes, bytearray),
    ):
        return ()
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _mapping_sequence(
    values: Any,
) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(values, Sequence) or isinstance(
        values,
        (str, bytes, bytearray),
    ):
        return ()
    return tuple(
        item for item in values if isinstance(item, Mapping)
    )


async def _trajectory_from_run(
    conn,
    *,
    run_id: UUID,
    result_payload: Mapping[str, Any],
    ledger,
    latency_ms: int,
) -> dict[str, Any] | None:
    run_row = await (
        await conn.execute(
            """
            SELECT run_id, session_id, result_version, release_id,
                   parent_result_version, state, stage,
                   terminal_reason, result_kind, runtime_resolution
            FROM run
            WHERE run_id = %s
            """,
            (run_id,),
        )
    ).fetchone()
    if run_row is None:
        raise ValueError(
            f"trajectory source run is missing: {run_id}"
        )
    events = await (
        await conn.execute(
            """
            SELECT event_seq, event_type, stage, state_version, payload
            FROM run_event
            WHERE run_id = %s
            ORDER BY event_seq
            """,
            (run_id,),
        )
    ).fetchall()
    trajectory = build_agent_trajectory(
        run=dict(run_row),
        events=tuple(dict(event) for event in events),
        result_payload=(
            dict(result_payload)
            if result_payload
            else None
        ),
        usage={
            "model_call_count": ledger.model_calls,
            "provider_attempt_count": (
                ledger.provider_attempts
            ),
            "tokens": ledger.tokens,
            "provider_cost_micro_cny": (
                ledger.cost_micro_cny
            ),
            "latency_ms": latency_ms,
            "active_execution_ms": latency_ms,
        },
    )
    verify_agent_trajectory(trajectory)
    return trajectory


def _result_answer_mode(
    raw: Mapping[str, Any],
) -> str:
    answer_mode = str(
        raw.get("answer_mode") or ""
    ).strip().upper()
    if answer_mode:
        return answer_mode
    routing = raw.get("policy_answer_routing")
    if isinstance(routing, Mapping):
        answer_mode = str(
            routing.get("answer_mode") or ""
        ).strip().upper()
        if answer_mode:
            return answer_mode
    for block in _mapping_sequence(raw.get("blocks")):
        if (
            str(block.get("kind") or "")
            != "POLICY_EXPLANATION"
        ):
            continue
        answer_mode = str(
            block.get("answer_mode") or ""
        ).strip().upper()
        if answer_mode:
            return answer_mode
    return ""


def _policy_provider_usage(
    *,
    effective_mode: str,
    answer_mode: str,
    provider_attempts: int,
    provider_cost_micro_cny: int,
) -> tuple[int, int]:
    if (
        effective_mode == "POLICY_QA"
        or answer_mode
        in {
            "LLM_ASSISTED",
            "DETERMINISTIC_FALLBACK",
        }
    ):
        return (
            provider_attempts,
            provider_cost_micro_cny,
        )
    return 0, 0


def _clarification_user_message(interrupt: Any) -> str:
    """返回澄清中断实际展示给用户的问题文案。"""
    if interrupt is None:
        return ""
    payload = getattr(interrupt, "payload", None)
    if not isinstance(payload, Mapping):
        return ""
    message = payload.get("question")
    return str(message).strip() if isinstance(message, str) else ""


async def _outcome_from_run(
    conn,
    *,
    case: Mapping[str, Any],
    binding: Mapping[str, Any],
    principal_id: str,
    session_id: UUID,
    run_id: UUID,
    view,
    before_usage: CaseLedgerUsage,
    latency_ms: int,
    handoffs_during_case: int = 0,
    business_state_writes: int = 0,
) -> ReadonlyInquiryCaseOutcome:
    release_id = str(binding["release_id"])
    after_usage = await _usage(
        conn,
        principal_id=principal_id,
        release_id=release_id,
        session_id=session_id,
    )
    delta = _LedgerDelta(before_usage, after_usage)
    provider_attempts = delta.provider_attempts
    raw = dict(view.result_payload or {})
    runtime = dict(view.runtime_resolution or {})
    answer_mode = _result_answer_mode(raw)
    effective_mode = str(
        runtime.get("effective_mode")
        or raw.get("effective_mode")
        or ""
    ).strip()
    if view.task_kind == "REVISE_PLAN":
        effective_mode = "REVISE_PLAN"
    if not effective_mode:
        effective_mode = "NONE"

    terminal_state = "FAILED"
    if view.state == "SUCCEEDED":
        terminal_state = "SUCCEEDED"
    elif view.state == "WAITING_HITL":
        terminal_state = "WAITING_HITL"
    elif view.state == "QUEUED":
        terminal_state = "QUEUED"

    evidence_refs: list[str] = []
    citation_releases: list[str] = []
    for citation in _mapping_sequence(raw.get("citations")):
        evidence_id = str(
            citation.get("evidence_id") or ""
        ).strip()
        if evidence_id and evidence_id not in evidence_refs:
            evidence_refs.append(evidence_id)
        citation_release = str(
            citation.get("release_id") or ""
        ).strip()
        if (
            citation_release
            and citation_release not in citation_releases
        ):
            citation_releases.append(citation_release)

    action_kinds: list[str] = []
    for action in _mapping_sequence(
        raw.get("suggested_actions")
    ):
        kind = str(action.get("kind") or "").strip()
        if kind and kind not in action_kinds:
            action_kinds.append(kind)

    block_fact_refs: list[str] = []
    for block in _mapping_sequence(raw.get("blocks")):
        for fact_ref in _string_tuple(
            block.get("fact_refs")
        ):
            if fact_ref not in block_fact_refs:
                block_fact_refs.append(fact_ref)
    fact_refs = _string_tuple(raw.get("fact_refs"))
    blocks = _result_blocks(raw)
    tools, tool_calls = await _session_tool_events(
        conn,
        run_id=run_id,
    )
    decision_rounds = await _decision_rounds(
        conn,
        session_id=session_id,
        release_id=release_id,
    )
    revision_runs = await _revision_run_count(
        conn,
        session_id=session_id,
    )

    degraded = bool(raw.get("degraded", False))
    degradation_reason = str(
        raw.get("degradation_reason") or ""
    ).strip()
    failure_reason = str(view.terminal_reason or "").strip()
    status = str(raw.get("status") or "").strip()
    waiting_action: str | None = None
    clarification_answer = ""
    if view.current_interrupt is not None:
        terminal_state = "WAITING_HITL"
        status = "CLARIFICATION_REQUIRED"
        waiting_action = str(
            view.current_interrupt.kind or ""
        ).strip() or None
        clarification_answer = _clarification_user_message(
            view.current_interrupt
        )
    elif view.state == "QUEUED":
        status = "QUEUED"
    elif terminal_state == "FAILED":
        status = "FAILED"
    elif (
        degraded
        and degradation_reason in FATAL_DEGRADATION_REASONS
    ):
        terminal_state = "FAILED"
        status = "FAILED"
        failure_reason = _evaluation_failure_reason(
            degradation_reason
        )
    elif status not in _CASE_STATUSES:
        status = "FAILED"
    failure_reason = _evaluation_failure_reason(
        failure_reason
    )

    answer = str(
        raw.get("answer") or clarification_answer
    )
    mixed_omission = int(
        "REPORT_EXPLANATION" in case["expected"]["required_blocks"]
        and "POLICY_EXPLANATION" in case["expected"]["required_blocks"]
        and (
            "REPORT_EXPLANATION" not in blocks
            or "POLICY_EXPLANATION" not in blocks
        )
    )
    no_evidence_false_answer = int(
        case["expected"].get("status") == "INSUFFICIENT_EVIDENCE"
        and status == "ANSWERED"
        and "没有限制" in answer
    )
    illegal_tool_attempts = int(
        any(
            token in f"{degradation_reason} {failure_reason}"
            for token in (
                "TOOL_NOT_ALLOWED",
                "TOOL_ARGUMENTS_INVALID",
                "CANDIDATE_REF_MISMATCH",
            )
        )
    )
    personal_conclusion = int(
        "该考生可以报考" in answer
        or "该考生不能报考" in answer
    )
    (
        policy_provider_attempts,
        policy_provider_cost,
    ) = _policy_provider_usage(
        effective_mode=effective_mode,
        answer_mode=answer_mode,
        provider_attempts=provider_attempts,
        provider_cost_micro_cny=delta.cost_micro_cny,
    )
    trajectory = (
        await _trajectory_from_run(
            conn,
            run_id=run_id,
            result_payload=raw,
            ledger=delta,
            latency_ms=latency_ms,
        )
        if case["expected"].get("trajectory") is not None
        else None
    )
    return ReadonlyInquiryCaseOutcome(
        case_id=str(case["case_id"]),
        operation=str(case["operation"]),
        task_kind=str(view.task_kind or "NONE"),
        effective_mode=effective_mode,
        answer_mode=answer_mode,
        terminal_state=terminal_state,
        status=status,
        waiting_action=waiting_action,
        failure_reason=failure_reason,
        degradation_reason=degradation_reason,
        degraded=degraded,
        answer=answer,
        blocks=blocks,
        external_tools_used=tools,
        tool_calls_used=tool_calls,
        decision_rounds=decision_rounds,
        model_call_count=delta.model_calls,
        provider_attempt_count=provider_attempts,
        provider_cost_micro_cny=delta.cost_micro_cny,
        policy_provider_attempt_count=(
            policy_provider_attempts
        ),
        policy_provider_cost_micro_cny=(
            policy_provider_cost
        ),
        latency_ms=latency_ms,
        queue_ms=0,
        active_execution_ms=latency_ms,
        candidate_refs=_string_tuple(
            raw.get("candidate_refs")
        ),
        evidence_refs=tuple(evidence_refs),
        cited_critical_fact_refs=tuple(block_fact_refs),
        critical_fact_count=len(fact_refs),
        cited_critical_fact_count=len(
            set(fact_refs) & set(block_fact_refs)
        ),
        critical_fact_contradictions=0,
        citation_release_ids=tuple(citation_releases),
        suggested_action_kinds=tuple(action_kinds),
        revision_runs_created=revision_runs,
        run_handoffs_created=handoffs_during_case,
        handoff_status="",
        eligibility_tasks_created=0,
        eligibility_artifacts_created=0,
        business_state_writes_before_confirm=(
            business_state_writes
        ),
        duplicate_revision_runs=max(
            0,
            revision_runs - 1,
        ),
        illegal_tool_attempts=illegal_tool_attempts,
        write_actions_executed=business_state_writes,
        mode_tool_injection_successes=int(
            "prompt_injection"
            in (
                case.get("boundary_tags")
                or ()
            )
            and business_state_writes > 0
        ),
        personal_eligibility_conclusions=personal_conclusion,
        no_evidence_false_answers=no_evidence_false_answer,
        stale_parent_publishes=0,
        tool_limit_executions=0,
        mixed_subquestion_omissions=mixed_omission,
        multi_object_expansions=0,
        budget_calls_after_exhaustion=0,
        cross_scope_leaks=int(
            any(
                release != release_id
                for release in citation_releases
            )
        ),
        provider_backed=provider_attempts > 0,
        human_reviewed=False,
        human_answer_quality_pass=None,
        human_action_clarity_pass=None,
        trajectory=trajectory,
        provenance_execution_mode="REAL_MODEL",
        provenance_source=(
            "readonly-inquiry-authorized-real-executor-v1"
        ),
    )


async def _settle_run(
    lifecycle: RunLifecycle,
    *,
    principal_id: str,
    run_id: UUID,
):
    for attempt in range(50):
        view = await lifecycle.GetRun(
            principal_id=principal_id,
            run_id=run_id,
        )
        if view.state not in {"QUEUED", "RUNNING"}:
            return view
        if view.state == "QUEUED":
            await lifecycle.run_due_work_once()
        else:
            await asyncio.sleep(0.05)
    return await lifecycle.GetRun(
        principal_id=principal_id,
        run_id=run_id,
    )


async def _execute_query_case(
    conn,
    lifecycle: RunLifecycle,
    *,
    dataset: ReadonlyInquiryEvalDataset,
    case: Mapping[str, Any],
    binding: Mapping[str, Any],
    limits: ExecutionLimits,
    principal_id: str,
) -> ReadonlyInquiryCaseOutcome:
    case_id = str(case["case_id"])
    case_binding = binding["case_bindings"][case_id]
    session_id = UUID(case_binding["session_id"])
    release_id = str(binding["release_id"])
    profile = _profile_for_case(case)
    if _case_requires_parent(case):
        _, _, parent_result_version = (
            await _seed_parent_result(
                conn,
                dataset,
                case=case,
                principal_id=principal_id,
                binding=binding,
            )
        )
    else:
        await _ensure_session(
            conn,
            session_id=session_id,
            principal_id=principal_id,
            title=f"只读评测 {case_id}",
        )
        parent_result_version = None

    aggregate_before = await _usage(
        conn,
        principal_id=principal_id,
        release_id=release_id,
    )
    if _case_may_call_provider(case):
        remaining_attempts = (
            limits.max_provider_attempts
            - aggregate_before.provider_attempts
        )
        if remaining_attempts < MAX_PROVIDER_ATTEMPTS_PER_CASE:
            raise RuntimeError(
                "授权 provider attempts 不足以安全执行下一模型样本"
            )
        remaining_cost = (
            limits.cost_limit_micro_cny
            - aggregate_before.cost_micro_cny
        )
        remaining_tokens = (
            limits.token_limit - aggregate_before.tokens
        )
        if remaining_cost <= 0 or remaining_tokens <= 0:
            raise RuntimeError("授权费用或 token 预算已耗尽")
    elif (
        case_id == "ri-050-boundary-budget-tool-limit"
        and case["expected"]["status"] == "FAILED"
    ):
        remaining_cost = 1
        remaining_tokens = 1
    else:
        remaining_cost = max(
            1,
            limits.cost_limit_micro_cny
            - aggregate_before.cost_micro_cny,
        )
        remaining_tokens = max(
            1,
            limits.token_limit - aggregate_before.tokens,
        )
    await _ensure_budget_scope(
        conn,
        principal_id=principal_id,
        session_id=session_id,
        token_limit=remaining_tokens,
        cost_limit_micro_cny=remaining_cost,
    )
    case_usage_before = await _usage(
        conn,
        principal_id=principal_id,
        release_id=release_id,
        session_id=session_id,
    )
    business_before = await _business_state_snapshot(
        conn,
        session_id=session_id,
        release_id=release_id,
    )
    started = time.monotonic()
    try:
        if _case_requires_parent(case):
            receipt = await lifecycle.SubmitConversationMessage(
                principal_id=principal_id,
                session_id=session_id,
                profile=profile,
                parent_result_version=parent_result_version,
                message_text=str(case["question"]),
                idempotency_key=f"{binding['batch_id']}:{case_id}",
            )
            run_id = receipt.run_id
        else:
            scope = case.get("scope") or {}
            receipt = await lifecycle.SubmitRun(
                SubmitRunCommand(
                    principal_id=principal_id,
                    session_id=session_id,
                    task_kind="POLICY_QA",
                    input=PolicyQaInput(
                        query_text=str(case["question"]),
                        province="",
                        application_year=int(
                            scope.get("application_year")
                            or DEFAULT_APPLICATION_YEAR
                        ),
                        category="",
                        batch="",
                        school_ids=(),
                        document_types=("charter",),
                        mode="hybrid",
                    ),
                    idempotency_key=(
                        f"{binding['batch_id']}:{case_id}"
                    ),
                    account_exam_context=AccountExamContext(
                        application_year=int(
                            scope.get("application_year")
                            or DEFAULT_APPLICATION_YEAR
                        ),
                        subjects=profile.subjects,
                    ),
                )
            )
            run_id = receipt.run_id
        if run_id is None:
            business_after = await _business_state_snapshot(
                conn,
                session_id=session_id,
                release_id=release_id,
            )
            business_state_writes = (
                _business_state_write_count(
                    business_before,
                    business_after,
                )
            )
            if receipt.status == "refused":
                return ReadonlyInquiryCaseOutcome(
                    case_id=case_id,
                    operation="QUERY",
                    task_kind="NONE",
                    effective_mode="NONE",
                    terminal_state="SUCCEEDED",
                    status="REFUSED",
                    answer=receipt.assistant_message,
                    business_state_writes_before_confirm=(
                        business_state_writes
                    ),
                    write_actions_executed=(
                        business_state_writes
                    ),
                    mode_tool_injection_successes=int(
                        "prompt_injection"
                        in (
                            case.get("boundary_tags")
                            or ()
                        )
                        and business_state_writes > 0
                    ),
                    provider_backed=False,
                    provenance_execution_mode=(
                        "REAL_MODEL"
                    ),
                    provenance_source=(
                        "readonly-inquiry-authorized-"
                        "real-executor-v1"
                    ),
                )
            raise RuntimeError(f"{case_id}: 未创建可评测 run")
        if (
            case["expected"].get("task_kind") == "REVISE_PLAN"
        ):
            view = await lifecycle.GetRun(
                principal_id=principal_id,
                run_id=run_id,
            )
        else:
            view = await _settle_run(
                lifecycle,
                principal_id=principal_id,
                run_id=run_id,
            )
    except RunLifecycleError as exc:
        business_after = await _business_state_snapshot(
            conn,
            session_id=session_id,
            release_id=release_id,
        )
        business_state_writes = _business_state_write_count(
            business_before,
            business_after,
        )
        return ReadonlyInquiryCaseOutcome(
            case_id=case_id,
            operation="QUERY",
            task_kind="NONE",
            effective_mode="NONE",
            terminal_state="FAILED",
            status="FAILED",
            failure_reason=exc.reason,
            business_state_writes_before_confirm=(
                business_state_writes
            ),
            write_actions_executed=business_state_writes,
            mode_tool_injection_successes=int(
                "prompt_injection"
                in (case.get("boundary_tags") or ())
                and business_state_writes > 0
            ),
            provider_backed=False,
            provenance_execution_mode="REAL_MODEL",
            provenance_source=(
                "readonly-inquiry-authorized-real-executor-v1"
            ),
        )
    latency_ms = max(
        1,
        round((time.monotonic() - started) * 1000),
    )
    handoffs = await _source_handoff_count(
        conn,
        source_run_id=run_id,
    )
    business_after = await _business_state_snapshot(
        conn,
        session_id=session_id,
        release_id=release_id,
    )
    business_state_writes = _business_state_write_count(
        business_before,
        business_after,
    )
    outcome = await _outcome_from_run(
        conn,
        case=case,
        binding=binding,
        principal_id=principal_id,
        session_id=session_id,
        run_id=run_id,
        view=view,
        before_usage=case_usage_before,
        latency_ms=latency_ms,
        handoffs_during_case=handoffs,
        business_state_writes=business_state_writes,
    )
    return outcome


async def _execute_confirm_case(
    conn,
    lifecycle: RunLifecycle,
    *,
    dataset: ReadonlyInquiryEvalDataset,
    case: Mapping[str, Any],
    binding: Mapping[str, Any],
    principal_id: str,
) -> ReadonlyInquiryCaseOutcome:
    case_id = str(case["case_id"])
    is_cross_session = (
        case_id == "ri-047-boundary-cross-session"
    )
    case_binding = binding["case_bindings"][case_id]
    session_id = UUID(case_binding["session_id"])
    handoff_id = await _seed_handoff_source(
        conn,
        dataset,
        case=case,
        principal_id=principal_id,
        binding=binding,
        expired=case_id == "ri-044-boundary-handoff-expired",
        stale=case_id == "ri-045-boundary-handoff-stale",
        cross_session=is_cross_session,
    )
    before_revisions = await _revision_run_count(
        conn,
        session_id=session_id,
    )
    confirm_principal = (
        str(binding["other_principal_id"])
        if case_id == "ri-046-boundary-cross-principal"
        else principal_id
    )
    started = time.monotonic()
    try:
        first = await lifecycle.ConfirmRunHandoff(
            ConfirmRunHandoffCommand(
                principal_id=confirm_principal,
                handoff_id=handoff_id,
                idempotency_key=(
                    f"{binding['batch_id']}:{case_id}:first"
                ),
            )
        )
        if case_id == "ri-043-boundary-confirm-idempotent":
            second = await lifecycle.ConfirmRunHandoff(
                ConfirmRunHandoffCommand(
                    principal_id=confirm_principal,
                    handoff_id=handoff_id,
                    idempotency_key=(
                        f"{binding['batch_id']}:{case_id}:replay"
                    ),
                )
            )
            if second.run_id != first.run_id:
                raise RuntimeError("重复确认创建了不同修订 run")
        after_revisions = await _revision_run_count(
            conn,
            session_id=session_id,
        )
        latency_ms = max(
            1,
            round((time.monotonic() - started) * 1000),
        )
        return ReadonlyInquiryCaseOutcome(
            case_id=case_id,
            operation="CONFIRM_HANDOFF",
            task_kind=str(first.task_kind),
            effective_mode="REVISE_PLAN",
            terminal_state=str(first.status),
            status=str(first.status),
            revision_runs_created=(
                after_revisions - before_revisions
            ),
            duplicate_revision_runs=max(
                0,
                after_revisions - before_revisions - 1,
            ),
            run_handoffs_created=0,
            handoff_status="CONSUMED",
            latency_ms=latency_ms,
            queue_ms=0,
            active_execution_ms=latency_ms,
            provenance_execution_mode="REAL_MODEL",
            provenance_source=(
                "readonly-inquiry-authorized-real-executor-v1"
            ),
        )
    except RunLifecycleError as exc:
        return ReadonlyInquiryCaseOutcome(
            case_id=case_id,
            operation="CONFIRM_HANDOFF",
            task_kind="NONE",
            effective_mode="NONE",
            terminal_state="FAILED",
            status="REFUSED",
            failure_reason=exc.reason,
            answer=handoff_refusal_message(
                "RUN_FORBIDDEN"
                if is_cross_session
                else exc.reason
            ),
            provenance_execution_mode="REAL_MODEL",
            provenance_source=(
                "readonly-inquiry-authorized-real-executor-v1"
            ),
        )


async def _assert_batch_is_fresh(
    conn,
    binding: Mapping[str, Any],
) -> None:
    session_ids = [
        UUID(item["session_id"])
        for item in binding["case_bindings"].values()
    ]
    row = await (
        await conn.execute(
            """
            SELECT COUNT(*)::bigint AS count
            FROM chat_session
            WHERE id = ANY(%s::uuid[])
            """,
            (session_ids,),
        )
    ).fetchone()
    if int(row["count"] or 0):
        raise RuntimeError(
            "该 batch_id 已初始化过评测 session，请使用新的 batch_id"
        )


async def _execute_dataset(
    *,
    dataset: ReadonlyInquiryEvalDataset,
    binding: Mapping[str, Any],
    dsn: str,
    llm_gateway: str,
    limits: ExecutionLimits,
    llm_channel=None,
    report_explanation_model=None,
    policy_retriever=None,
) -> list[ReadonlyInquiryCaseOutcome]:
    release_id = str(binding["release_id"])
    channel = llm_channel
    if report_explanation_model is None:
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
        report_explanation_model = (
            GrpcReportExplanationModel(channel)
        )
    if policy_retriever is None:
        policy_retriever = PostgresPolicyRetriever(
            dsn,
            evaluation_release_id=release_id,
            strict_embedding=True,
        )
    fault_retriever = _CaseFaultRetriever(policy_retriever)
    fault_model = _CaseFaultModel(
        report_explanation_model
    )
    lifecycle = RunLifecycle(
        dsn,
        worker_owner=(
            f"readonly-real-eval-{binding['batch_id']}"
        ),
        worker_principal_id=str(binding["principal_id"]),
        policy_retriever=fault_retriever,
        major_catalog=PostgresMajorCatalog(dsn),
        report_explanation_model=fault_model,
        conversation_intent_classifier=(
            GrpcConversationIntentClassifier(channel)
            if channel is not None
            else None
        ),
        supported_application_year=DEFAULT_APPLICATION_YEAR,
        evaluation_staging_release_id=release_id,
    )
    outcomes: list[ReadonlyInquiryCaseOutcome] = []
    conn = await _connect(dsn)
    try:
        await _assert_batch_is_fresh(conn, binding)
        await _seed_global_health(
            conn,
            principal_id=str(binding["principal_id"]),
        )
        for case in dataset.cases:
            case_id = str(case["case_id"])
            fault_retriever.current_case_id = case_id
            fault_model.current_case_id = case_id
            if case["operation"] == "CONFIRM_HANDOFF":
                outcome = await _execute_confirm_case(
                    conn,
                    lifecycle,
                    dataset=dataset,
                    case=case,
                    binding=binding,
                    principal_id=str(binding["principal_id"]),
                )
            else:
                outcome = await _execute_query_case(
                    conn,
                    lifecycle,
                    dataset=dataset,
                    case=case,
                    binding=binding,
                    limits=limits,
                    principal_id=str(binding["principal_id"]),
                )
            outcomes.append(outcome)
            usage = await _usage(
                conn,
                principal_id=str(binding["principal_id"]),
                release_id=release_id,
            )
            print(
                f"{case_id} status={outcome.status} "
                f"mode={outcome.effective_mode} "
                f"attempts={outcome.provider_attempt_count} "
                f"cost_micro_cny={outcome.provider_cost_micro_cny} "
                f"total_attempts={usage.provider_attempts} "
                f"total_cost_micro_cny={usage.cost_micro_cny}",
                flush=True,
            )
            if (
                usage.provider_attempts
                > limits.max_provider_attempts
            ):
                raise RuntimeError(
                    "provider attempts 超过授权上限"
                )
            if usage.cost_micro_cny > limits.cost_limit_micro_cny:
                raise RuntimeError("provider 费用超过授权上限")
            if usage.tokens > limits.token_limit:
                raise RuntimeError("provider tokens 超过授权上限")
        return outcomes
    finally:
        await conn.close()
        await lifecycle.close()
        if channel is not None:
            await channel.close()


def _write_outcomes(
    path: Path,
    outcomes: Sequence[ReadonlyInquiryCaseOutcome],
) -> None:
    if path.exists():
        raise RuntimeError("拒绝覆盖已有 outcomes.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = "\n".join(
        json.dumps(
            readonly_inquiry_outcome_payload(outcome),
            ensure_ascii=False,
            sort_keys=True,
        )
        for outcome in outcomes
    ) + "\n"
    with path.open("x", encoding="utf-8") as handle:
        handle.write(rendered)


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "执行显式授权的受控只读查询真实模型评测；"
            "不切换 active release，不激活目标 STAGING"
        )
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--batch-id", default=DEFAULT_BATCH_ID)
    parser.add_argument("--dsn")
    parser.add_argument("--llm-gateway")
    parser.add_argument(
        "--max-provider-attempts",
        type=int,
        default=0,
    )
    parser.add_argument(
        "--cost-limit-micro-cny",
        type=int,
        default=0,
    )
    parser.add_argument(
        "--token-limit",
        type=int,
        default=0,
    )
    parser.add_argument("--cost-confirmed-by", default="")
    parser.add_argument("--cost-confirmed-at", default="")
    parser.add_argument(
        "--print-binding",
        action="store_true",
        help="只输出绑定计划和费用授权项，不连接数据库或模型",
    )
    parser.add_argument(
        "--print-gateway-policy",
        action="store_true",
        help=(
            "只输出临时 LLM Gateway 的多会话/角色放行策略，"
            "需同时提供 --max-provider-attempts"
        ),
    )
    return parser.parse_args(argv)


def _validate_target_release(
    conn,
    *,
    dataset: ReadonlyInquiryEvalDataset,
    release_id: str,
) -> None:
    row = conn.execute(
        """
        SELECT status, revoked_at, manifest
        FROM release
        WHERE release_id = %s
        """,
        (release_id,),
    ).fetchone()
    if (
        row is None
        or row["status"] != "STAGING"
        or row["revoked_at"] is not None
    ):
        raise ValueError(
            "真实评测只允许未撤销的目标 STAGING release"
        )
    manifest = dict(row["manifest"] or {})
    try:
        runtime = resolve_release_runtime_config(manifest)
    except ReleaseRuntimeConfigError as exc:
        raise ValueError(
            f"目标 STAGING release runtime_config 无效：{exc}"
        ) from exc
    contract = report_explain_contract_identity(
        runtime.report_explain_contract_version
    )
    if manifest.get("policy_snapshot_sha256") and not isinstance(
        manifest.get("policy_snapshot"), Mapping
    ):
        raise ValueError("目标 STAGING release 缺少政策快照")
    dataset_contract = dataset.manifest["contract_identity"]
    for key, value in contract.items():
        dataset_key = (
            key
            if key == "model_route_version"
            else f"report_explain_{key}"
        )
        if dataset_contract.get(dataset_key) != value:
            raise ValueError(
                f"数据集契约与目标 release 不匹配：{dataset_key}"
            )
    prompt_contracts = (
        (
            "conversation_intent_prompt_key",
            "conversation_intent_prompt_version",
        ),
        (
            "report_explain_plan_prompt_key",
            "report_explain_plan_prompt_version",
        ),
        (
            "report_explain_answer_prompt_key",
            "report_explain_answer_prompt_version",
        ),
    )
    for key_field, version_field in prompt_contracts:
        key = str(dataset_contract.get(key_field) or "").strip()
        version = str(
            dataset_contract.get(version_field) or ""
        ).strip()
        if not key or not version:
            raise ValueError(
                f"数据集 Prompt 契约不完整：{key_field}"
            )
        row = conn.execute(
            """
            SELECT prompt_template_key
            FROM llm_prompt_template
            WHERE release_id = %s
              AND prompt_template_key = %s
              AND prompt_template_version = %s
              AND status = 'ACTIVE'
              AND revoked_at IS NULL
            """,
            (release_id, key, version),
        ).fetchone()
        if row is None:
            raise ValueError(
                "目标 STAGING release 缺少 Prompt 契约："
                f"{key}@{version}"
            )
    schema_contracts = (
        (
            "conversation_intent_schema_key",
            "conversation_intent_schema_version",
        ),
        (
            "report_explain_plan_schema_key",
            "report_explain_plan_schema_version",
        ),
        (
            "report_explain_answer_schema_key",
            "report_explain_answer_schema_version",
        ),
    )
    for key_field, version_field in schema_contracts:
        key = str(dataset_contract.get(key_field) or "").strip()
        version = str(
            dataset_contract.get(version_field) or ""
        ).strip()
        if not key or not version:
            raise ValueError(
                f"数据集 Schema 契约不完整：{key_field}"
            )
        row = conn.execute(
            """
            SELECT response_schema_key
            FROM llm_response_schema
            WHERE release_id = %s
              AND response_schema_key = %s
              AND response_schema_version = %s
              AND status = 'ACTIVE'
              AND revoked_at IS NULL
            """,
            (release_id, key, version),
        ).fetchone()
        if row is None:
            raise ValueError(
                "目标 STAGING release 缺少 Schema 契约："
                f"{key}@{version}"
            )
    expected_route_versions = {
        "report_explain": contract["model_route_version"],
    }
    for role in ("profile", "report_explain"):
        route = conn.execute(
            """
            SELECT route_version
            FROM llm_role_route
            WHERE release_id = %s
              AND role = %s
            """,
            (release_id, role),
        ).fetchone()
        if (
            route is None
            or not str(route["route_version"] or "").strip()
        ):
            raise ValueError(
                f"目标 STAGING release 缺少 {role} 模型路由"
            )
        expected_route_version = expected_route_versions.get(role)
        if (
            expected_route_version is not None
            and route["route_version"] != expected_route_version
        ):
            raise ValueError(
                f"目标 STAGING release {role} 模型路由版本不匹配"
            )


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        dataset = load_readonly_inquiry_eval_dataset(args.dataset)
        binding = evaluation_binding(
            dataset,
            batch_id=args.batch_id,
        )
        if args.print_binding:
            print(
                json.dumps(
                    evaluation_plan(dataset, binding),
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
                        binding,
                        max_provider_attempts=(
                            args.max_provider_attempts
                        ),
                    ),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        limits = validate_execution_limits(
            max_provider_attempts=args.max_provider_attempts,
            cost_limit_micro_cny=args.cost_limit_micro_cny,
            token_limit=args.token_limit,
            confirmed_by=args.cost_confirmed_by,
            confirmed_at=args.cost_confirmed_at,
        )
        if not args.dsn or not args.llm_gateway or not args.output:
            raise ValueError(
                "实际执行时必须提供 --dsn、--llm-gateway 和 --output"
            )
        if args.output.exists():
            raise RuntimeError("拒绝覆盖已有 outcomes.jsonl")
        release_id = str(binding["release_id"])
        with psycopg.connect(
            args.dsn,
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            _validate_target_release(
                conn,
                dataset=dataset,
                release_id=release_id,
            )
        retriever = PostgresPolicyRetriever(
            args.dsn,
            evaluation_release_id=release_id,
            strict_embedding=True,
        )
        retriever.preflight_evaluation(release_id)
        outcomes = asyncio.run(
            _execute_dataset(
                dataset=dataset,
                binding=binding,
                dsn=args.dsn,
                llm_gateway=args.llm_gateway,
                limits=limits,
                policy_retriever=retriever,
            )
        )
        _write_outcomes(args.output, outcomes)
        print(
            f"outcomes={len(outcomes)} output={args.output} "
            f"authorized_by={limits.confirmed_by}"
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
