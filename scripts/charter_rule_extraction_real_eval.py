"""Release-bound real-model evaluation for charter rule extraction."""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol
from uuid import uuid4

import grpc
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_rule_extraction import (  # noqa: E402
    SOURCE_UNIT_EXTRACTION_VERSION_V3,
    SOURCE_UNIT_EXTRACTION_VERSION_V4,
    SOURCE_UNIT_PROMPT_KEY,
    SOURCE_UNIT_PROMPT_VERSION,
    SOURCE_UNIT_PROMPT_VERSION_V12,
    SOURCE_UNIT_PROMPT_VERSION_V13,
    SOURCE_UNIT_SCHEMA_KEY,
    SOURCE_UNIT_SCHEMA_VERSION,
)
from charter_clause_context_contract import (  # noqa: E402
    CLAUSE_CONTEXT_GROUPING_VERSION_V2,
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    CLAUSE_CONTEXT_PROMPT_VERSION_V15,
    CLAUSE_CONTEXT_PROMPT_VERSION,
    CLAUSE_CONTEXT_SCHEMA_KEY,
    CLAUSE_CONTEXT_SCHEMA_VERSION,
    SOURCE_UNIT_EXTRACTION_VERSION_V6,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    clause_context_grouping_version_for,
    normalize_clause_context_max_input_chars,
)
from charter_rule_extraction_eval import (  # noqa: E402
    EVALUATION_MODE_REAL_MODEL,
    SCHOOL_LEVEL_RULE_EXTRACTION,
    CharterRuleExtractionDataset,
    case_supports_evaluation_mode,
    evaluate_dataset,
)
from charter_rule_prefilter import (  # noqa: E402
    PREFILTER_MODE_SHADOW,
    RULE_PREFILTER_PROMPT_KEY,
    RULE_PREFILTER_PROMPT_VERSION,
    RULE_PREFILTER_PROMPT_VERSION_V4,
    RULE_PREFILTER_PROMPT_VERSION_V5,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_KEY,
    RULE_PREFILTER_SCHEMA_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION_V2,
)
from charter_rule_source_units import (  # noqa: E402
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
)


DEFAULT_CONFIG_RELEASE_ID = "rel_charter_extract_2025_v27"
DEFAULT_PRIMARY_MODEL = "deepseek-flash"
DEFAULT_PREFILTER_MODEL = "deepseek-flash"
DEFAULT_PROVIDER_ATTEMPT_LIMIT = 100
DEFAULT_COST_LIMIT_CNY = 10.0
DEFAULT_CNY_PER_USD = 7.7
DEFAULT_TOKEN_LIMIT = 5_000_000
# extract_source_units/prefilter_source_units send this principal in
# x-principal-id; the isolated evaluation run must use the same identity.
REAL_EVAL_PRINCIPAL_ID = "rule-extract-service"
REAL_EVAL_LEASE_OWNER = "charter-rule-eval-runtime"

_DATASET_PROMPT_CONTRACTS = (
    (
        "charter-rule-extraction-hunan-2025-v0.5",
        SOURCE_UNIT_EXTRACTION_VERSION_V3,
        "v5",
        SOURCE_UNIT_SCHEMA_KEY,
        "hard-cues-v4",
        None,
        RULE_PREFILTER_SCHEMA_VERSION,
        False,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.6",
        SOURCE_UNIT_EXTRACTION_VERSION_V3,
        "v11",
        SOURCE_UNIT_SCHEMA_KEY,
        "hard-cues-v5",
        "v3",
        RULE_PREFILTER_SCHEMA_VERSION,
        False,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.7",
        SOURCE_UNIT_EXTRACTION_VERSION_V3,
        SOURCE_UNIT_PROMPT_VERSION_V12,
        SOURCE_UNIT_SCHEMA_KEY,
        "hard-cues-v5",
        RULE_PREFILTER_PROMPT_VERSION_V4,
        RULE_PREFILTER_SCHEMA_VERSION,
        False,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.8",
        SOURCE_UNIT_EXTRACTION_VERSION_V4,
        SOURCE_UNIT_PROMPT_VERSION_V13,
        SOURCE_UNIT_SCHEMA_KEY,
        "hard-cues-v5",
        RULE_PREFILTER_PROMPT_VERSION_V4,
        RULE_PREFILTER_SCHEMA_VERSION,
        False,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.9",
        SOURCE_UNIT_EXTRACTION_VERSION_V5,
        CLAUSE_CONTEXT_PROMPT_VERSION,
        CLAUSE_CONTEXT_SCHEMA_KEY,
        "hard-cues-v5",
        RULE_PREFILTER_PROMPT_VERSION_V5,
        RULE_PREFILTER_SCHEMA_VERSION_V2,
        True,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.10",
        SOURCE_UNIT_EXTRACTION_VERSION_V6,
        CLAUSE_CONTEXT_PROMPT_VERSION_V15,
        CLAUSE_CONTEXT_SCHEMA_KEY,
        "hard-cues-v5",
        RULE_PREFILTER_PROMPT_VERSION_V5,
        RULE_PREFILTER_SCHEMA_VERSION_V2,
        True,
    ),
)

_DATASET_GROUPING_CONTRACTS = (
    (
        "charter-rule-extraction-hunan-2025-v0.9",
        CLAUSE_CONTEXT_GROUPING_VERSION_V2,
    ),
    (
        "charter-rule-extraction-hunan-2025-v0.10",
        CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    ),
)


@dataclass(frozen=True)
class RealEvalLimits:
    provider_attempt_limit: int = DEFAULT_PROVIDER_ATTEMPT_LIMIT
    cost_limit_cny: float = DEFAULT_COST_LIMIT_CNY
    cny_per_usd: float = DEFAULT_CNY_PER_USD
    token_limit: int = DEFAULT_TOKEN_LIMIT

    def validate(self) -> None:
        if self.provider_attempt_limit <= 0:
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_ATTEMPT_LIMIT_INVALID"
            )
        if (
            not math.isfinite(self.cost_limit_cny)
            or self.cost_limit_cny <= 0
        ):
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_COST_LIMIT_INVALID"
            )
        if (
            not math.isfinite(self.cny_per_usd)
            or self.cny_per_usd <= 0
        ):
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_EXCHANGE_RATE_INVALID"
            )
        if self.token_limit <= 0:
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_TOKEN_LIMIT_INVALID"
            )

    @property
    def cost_limit_micro_usd(self) -> int:
        self.validate()
        return int(
            self.cost_limit_cny / self.cny_per_usd * 1_000_000
        )


class EvaluationBudgetExceeded(BaseException):
    """Escape extractor recovery loops when the external budget is reached."""

    def __init__(self, stop_reason: str) -> None:
        self.stop_reason = stop_reason
        super().__init__(stop_reason)


class RealEvaluationBudgetStop(Exception):
    def __init__(
        self,
        *,
        stop_reason: str,
        budget: Mapping[str, Any],
        run_id: str,
        session_id: str,
        model_identity: Mapping[str, Any],
    ) -> None:
        self.stop_reason = stop_reason
        self.budget = dict(budget)
        self.run_id = run_id
        self.session_id = session_id
        self.model_identity = dict(model_identity)
        super().__init__(stop_reason)


def evaluate_budget_guard(
    *,
    provider_attempts: int,
    cost_micro_usd: int,
    unknown_cost_count: int,
    max_attempts_per_call: int,
    limits: RealEvalLimits,
) -> dict[str, Any]:
    limits.validate()
    stop_reason = ""
    if unknown_cost_count > 0:
        stop_reason = "PARTIAL_UNKNOWN_COST"
    elif cost_micro_usd >= limits.cost_limit_micro_usd:
        stop_reason = "COST_LIMIT"
    elif (
        provider_attempts + max(1, max_attempts_per_call)
        > limits.provider_attempt_limit
    ):
        stop_reason = "PROVIDER_ATTEMPT_LIMIT"
    return {
        "allowed": not stop_reason,
        "stop_reason": stop_reason,
        "provider_attempts": provider_attempts,
        "cost_micro_usd": cost_micro_usd,
        "unknown_cost_count": unknown_cost_count,
    }


def _dataset_prompt_contract(
    manifest: Mapping[str, Any],
) -> tuple[str, str, str, str, str, str, bool]:
    dataset_version = str(manifest.get("dataset_version") or "")
    for (
        prefix,
        extraction_version,
        prompt_version,
        schema_key,
        hard_cue_version,
        prefilter_prompt_version,
        prefilter_schema_version,
        requires_clause_context_limit,
    ) in _DATASET_PROMPT_CONTRACTS:
        if dataset_version.startswith(prefix):
            return (
                extraction_version,
                prompt_version,
                schema_key,
                hard_cue_version,
                prefilter_prompt_version or "",
                prefilter_schema_version,
                requires_clause_context_limit,
            )
    return (
        SOURCE_UNIT_EXTRACTION_VERSION_V3,
        SOURCE_UNIT_PROMPT_VERSION,
        SOURCE_UNIT_SCHEMA_KEY,
        HARD_CUE_INVENTORY_VERSION,
        RULE_PREFILTER_PROMPT_VERSION,
        RULE_PREFILTER_SCHEMA_VERSION,
        False,
    )


def _dataset_grouping_contract(
    manifest: Mapping[str, Any],
) -> str:
    dataset_version = str(manifest.get("dataset_version") or "")
    for prefix, grouping_version in _DATASET_GROUPING_CONTRACTS:
        if dataset_version.startswith(prefix):
            return grouping_version
    return ""


def prefilter_shadow_policy(
    dataset: CharterRuleExtractionDataset | None = None,
) -> dict[str, str]:
    prompt_version = RULE_PREFILTER_PROMPT_VERSION
    schema_version = RULE_PREFILTER_SCHEMA_VERSION
    if dataset is not None:
        prompt_version = str(
            dataset.manifest.get("prefilter_prompt_version")
            or prompt_version
        )
        schema_version = str(
            dataset.manifest.get("prefilter_schema_version")
            or schema_version
        )
    return {
        "prefilter_mode": PREFILTER_MODE_SHADOW,
        "prefilter_prompt_version": prompt_version,
        "prefilter_schema_version": schema_version,
        "prefilter_route_version": RULE_PREFILTER_ROUTE_VERSION,
    }


def validate_real_eval_dataset(
    dataset: CharterRuleExtractionDataset,
) -> None:
    manifest = dataset.manifest
    if manifest.get("owner_status") != "SIGNED_OFF":
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_SIGNED"
        )
    if (
        manifest.get("evaluation_stage")
        != SCHOOL_LEVEL_RULE_EXTRACTION
    ):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_EVALUATION_STAGE_INVALID"
        )
    if manifest.get("immutable") is not True:
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_DATASET_NOT_IMMUTABLE"
        )
    (
        expected_extraction_version,
        expected_prompt_version,
        expected_schema_key,
        expected_hard_cue_version,
        expected_prefilter_prompt_version,
        expected_prefilter_schema_version,
        requires_clause_context_limit,
    ) = _dataset_prompt_contract(manifest)
    expected_versions = {
        "extraction_versions": [expected_extraction_version],
        "schema_key": expected_schema_key,
        "schema_version": SOURCE_UNIT_SCHEMA_VERSION,
        "unitization_version": UNITIZATION_VERSION,
        "hard_cue_inventory_version": expected_hard_cue_version,
    }
    for key, expected in expected_versions.items():
        actual = manifest.get(key)
        if key == "schema_key" and actual in (None, ""):
            actual = SOURCE_UNIT_SCHEMA_KEY
        if actual != expected:
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
                f"{key}"
            )
    if (
        str(manifest.get("prompt_version") or "")
        != expected_prompt_version
    ):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:prompt_version"
        )
    if (
        expected_prefilter_prompt_version
        and str(manifest.get("prefilter_prompt_version") or "")
        != expected_prefilter_prompt_version
    ):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
            "prefilter_prompt_version"
        )
    if (
        str(
            manifest.get("prefilter_schema_version")
            or RULE_PREFILTER_SCHEMA_VERSION
        )
        != expected_prefilter_schema_version
    ):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
            "prefilter_schema_version"
        )
    if requires_clause_context_limit:
        if manifest.get("clause_context_max_input_chars") in (
            None,
            "",
        ):
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
                "clause_context_max_input_chars"
            )
        normalize_clause_context_max_input_chars(
            manifest.get("clause_context_max_input_chars"),
            error_code=(
                "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
                "clause_context_max_input_chars"
            ),
        )
    expected_grouping_version = _dataset_grouping_contract(manifest)
    actual_grouping_version = str(
        manifest.get("clause_context_grouping_version") or ""
    ).strip()
    if expected_grouping_version == CLAUSE_CONTEXT_GROUPING_VERSION_V3:
        if actual_grouping_version != expected_grouping_version:
            raise ValueError(
                "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
                "clause_context_grouping_version"
            )
    elif (
        actual_grouping_version
        and actual_grouping_version != expected_grouping_version
    ):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_CONTRACT_MISMATCH:"
            "clause_context_grouping_version"
        )
    partition_counts = {
        str(partition): sum(
            (
                manifest.get("case_partitions") or {}
            ).get(case["case_id"]) == partition
            for case in dataset.cases
            if case_supports_evaluation_mode(
                case,
                EVALUATION_MODE_REAL_MODEL,
            )
        )
        for partition in ("DEBUG", "HOLDOUT")
    }
    if any(count <= 0 for count in partition_counts.values()):
        raise ValueError(
            "CHARTER_RULE_EVAL_REAL_PARTITIONS_INCOMPLETE"
        )


def _observed_limit_contract(
    dataset: CharterRuleExtractionDataset,
) -> dict[str, Any]:
    manifest = dataset.manifest
    extraction_versions = [
        str(version)
        for version in manifest.get("extraction_versions") or ()
        if str(version).strip()
    ]
    extraction_version = (
        extraction_versions[0]
        if len(extraction_versions) == 1
        else SOURCE_UNIT_EXTRACTION_VERSION_V3
    )
    grouping_version = str(
        manifest.get("clause_context_grouping_version") or ""
    ).strip()
    if (
        not grouping_version
        and extraction_version
        in {
            SOURCE_UNIT_EXTRACTION_VERSION_V5,
            SOURCE_UNIT_EXTRACTION_VERSION_V6,
        }
    ):
        grouping_version = clause_context_grouping_version_for(
            extraction_version
        )
    return {
        "extraction_version": extraction_version,
        "prompt_key": SOURCE_UNIT_PROMPT_KEY,
        "prompt_version": str(
            manifest.get("prompt_version")
            or SOURCE_UNIT_PROMPT_VERSION
        ),
        "schema_key": str(
            manifest.get("schema_key") or SOURCE_UNIT_SCHEMA_KEY
        ),
        "schema_version": str(
            manifest.get("schema_version")
            or SOURCE_UNIT_SCHEMA_VERSION
        ),
        "unitization_version": str(
            manifest.get("unitization_version") or UNITIZATION_VERSION
        ),
        "hard_cue_inventory_version": str(
            manifest.get("hard_cue_inventory_version")
            or HARD_CUE_INVENTORY_VERSION
        ),
        "prefilter_prompt_key": RULE_PREFILTER_PROMPT_KEY,
        "prefilter_prompt_version": str(
            manifest.get("prefilter_prompt_version")
            or RULE_PREFILTER_PROMPT_VERSION
        ),
        "prefilter_schema_key": RULE_PREFILTER_SCHEMA_KEY,
        "prefilter_schema_version": str(
            manifest.get("prefilter_schema_version")
            or RULE_PREFILTER_SCHEMA_VERSION
        ),
        "prefilter_route_version": RULE_PREFILTER_ROUTE_VERSION,
        "clause_context_max_input_chars": (
            normalize_clause_context_max_input_chars(
                manifest.get("clause_context_max_input_chars")
            )
        ),
        "clause_context_grouping_version": grouping_version,
    }


class _BudgetedAdapter(Protocol):
    def extract_units(self, request) -> Mapping[str, Any]:
        ...

    def prefilter_units(self, request) -> Mapping[str, Any]:
        ...


class _BudgetGuardedAdapter:
    def __init__(self, inner: Any, before_call) -> None:
        self._inner = inner
        self._before_call = before_call

    def extract_units(self, request) -> Mapping[str, Any]:
        self._before_call()
        return self._inner.extract_units(request)

    def prefilter_units(self, request) -> Mapping[str, Any]:
        self._before_call()
        return self._inner.prefilter_units(request)


class RealEvaluationRuntime:
    def __init__(
        self,
        *,
        dsn: str,
        llm_gateway: str,
        config_release_id: str,
        limits: RealEvalLimits,
        dataset: CharterRuleExtractionDataset,
    ) -> None:
        limits.validate()
        self.dsn = dsn
        self.llm_gateway = llm_gateway
        self.config_release_id = config_release_id
        self.limits = limits
        self.dataset = dataset
        self.session_id = ""
        self.run_id = ""
        self._channel = None
        self._stub = None
        self._routes: dict[str, dict[str, Any]] = {}
        self._providers: dict[str, str] = {}
        self._prompt_status: dict[str, str] = {}
        self._schema_status: dict[str, str] = {}
        self._finished = False

    def prepare(self) -> None:
        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            release = conn.execute(
                """
                SELECT status, revoked_at
                FROM release
                WHERE release_id = %s
                """,
                (self.config_release_id,),
            ).fetchone()
            if (
                release is None
                or release["status"] != "PUBLISHED"
                or release["revoked_at"] is not None
            ):
                raise ValueError(
                    "CHARTER_RULE_EVAL_REAL_RELEASE_NOT_PUBLISHED"
                )
            routes = conn.execute(
                """
                SELECT role, route_version, primary_model_id,
                       fallback_model_ids, max_attempts
                FROM llm_role_route
                WHERE release_id = %s
                  AND role = ANY(%s)
                """,
                (
                    self.config_release_id,
                    ["rule_extract", "rule_prefilter"],
                ),
            ).fetchall()
            self._routes = {
                str(row["role"]): dict(row) for row in routes
            }
            self._require_route(
                "rule_extract",
                primary_model=DEFAULT_PRIMARY_MODEL,
            )
            self._require_route(
                "rule_prefilter",
                primary_model=DEFAULT_PREFILTER_MODEL,
                route_version=RULE_PREFILTER_ROUTE_VERSION,
            )
            prompts = conn.execute(
                """
                SELECT prompt_template_key, prompt_template_version,
                       status
                FROM llm_prompt_template
                WHERE release_id = %s
                  AND status = 'ACTIVE'
                """,
                (self.config_release_id,),
            ).fetchall()
            self._prompt_status = {
                (
                    f"{row['prompt_template_key']}@"
                    f"{row['prompt_template_version']}"
                ): str(row["status"])
                for row in prompts
            }
            for key, version in (
                (
                    SOURCE_UNIT_PROMPT_KEY,
                    str(
                        self.dataset.manifest.get("prompt_version")
                        or SOURCE_UNIT_PROMPT_VERSION
                    ),
                ),
                (
                    RULE_PREFILTER_PROMPT_KEY,
                    str(
                        self.dataset.manifest.get(
                            "prefilter_prompt_version"
                        )
                        or RULE_PREFILTER_PROMPT_VERSION
                    ),
                ),
            ):
                if self._prompt_status.get(f"{key}@{version}") != "ACTIVE":
                    raise ValueError(
                        "CHARTER_RULE_EVAL_REAL_PROMPT_MISSING:"
                        f"{key}@{version}"
                    )
            schemas = conn.execute(
                """
                SELECT response_schema_key, response_schema_version,
                       status
                FROM llm_response_schema
                WHERE release_id = %s
                  AND status = 'ACTIVE'
                """,
                (self.config_release_id,),
            ).fetchall()
            self._schema_status = {
                (
                    f"{row['response_schema_key']}@"
                    f"{row['response_schema_version']}"
                ): str(row["status"])
                for row in schemas
            }
            for key, version in (
                (
                    str(
                        self.dataset.manifest.get("schema_key")
                        or SOURCE_UNIT_SCHEMA_KEY
                    ),
                    str(
                        self.dataset.manifest.get("schema_version")
                        or SOURCE_UNIT_SCHEMA_VERSION
                    ),
                ),
                (
                    RULE_PREFILTER_SCHEMA_KEY,
                    str(
                        self.dataset.manifest.get(
                            "prefilter_schema_version"
                        )
                        or RULE_PREFILTER_SCHEMA_VERSION
                    ),
                ),
            ):
                if self._schema_status.get(f"{key}@{version}") != "ACTIVE":
                    raise ValueError(
                        "CHARTER_RULE_EVAL_REAL_SCHEMA_MISSING:"
                        f"{key}@{version}"
                    )
            allowlist = conn.execute(
                """
                SELECT model_id, provider, enabled
                FROM llm_model_allowlist
                WHERE release_id = %s
                  AND model_id = ANY(%s)
                """,
                (
                    self.config_release_id,
                    [
                        DEFAULT_PRIMARY_MODEL,
                        DEFAULT_PREFILTER_MODEL,
                    ],
                ),
            ).fetchall()
            self._providers = {
                str(row["model_id"]): str(row["provider"])
                for row in allowlist
                if row["enabled"]
            }
            for model_id in (
                DEFAULT_PRIMARY_MODEL,
                DEFAULT_PREFILTER_MODEL,
            ):
                if model_id not in self._providers:
                    raise ValueError(
                        "CHARTER_RULE_EVAL_REAL_MODEL_NOT_ALLOWED:"
                        f"{model_id}"
                    )

    def _require_route(
        self,
        role: str,
        *,
        primary_model: str,
        route_version: str = "",
    ) -> None:
        route = self._routes.get(role)
        if route is None:
            raise ValueError(
                f"CHARTER_RULE_EVAL_REAL_ROUTE_MISSING:{role}"
            )
        if str(route.get("primary_model_id") or "") != primary_model:
            raise ValueError(
                f"CHARTER_RULE_EVAL_REAL_ROUTE_MODEL_MISMATCH:{role}"
            )
        if route_version and (
            str(route.get("route_version") or "") != route_version
        ):
            raise ValueError(
                f"CHARTER_RULE_EVAL_REAL_ROUTE_VERSION_MISMATCH:{role}"
            )

    def start(self) -> None:
        self.session_id = str(uuid4())
        self.run_id = str(uuid4())
        with psycopg.connect(
            self.dsn,
            autocommit=False,
        ) as conn:
            conn.execute(
                """
                INSERT INTO chat_session (
                    id, user_id, principal_id, status, current_node,
                    created_at, updated_at
                ) VALUES (
                    %s, %s, %s, 'active', 'CHARTER_RULE_EVAL',
                    NOW(), NOW()
                )
                """,
                (
                    self.session_id,
                    REAL_EVAL_PRINCIPAL_ID,
                    REAL_EVAL_PRINCIPAL_ID,
                ),
            )
            conn.execute(
                """
                INSERT INTO run (
                    run_id, session_id, principal_id, task_kind,
                    task_input, state, stage, release_id,
                    active_execution_started_at, lease_owner,
                    lease_expires_at
                ) VALUES (
                    %s, %s, %s, 'POLICY_QA', %s,
                    'RUNNING', 'CHARTER_RULE_EVAL', %s, NOW(),
                    %s, NOW() + INTERVAL '6 hours'
                )
                """,
                (
                    self.run_id,
                    self.session_id,
                    REAL_EVAL_PRINCIPAL_ID,
                    Jsonb(
                        {
                            "kind": "CHARTER_RULE_EVAL",
                            "dataset_version": self.dataset.manifest[
                                "dataset_version"
                            ],
                            "dataset_sha256": self.dataset.dataset_sha256,
                        }
                    ),
                    self.config_release_id,
                    REAL_EVAL_LEASE_OWNER,
                ),
            )
            conn.execute(
                """
                INSERT INTO llm_budget_scope (
                    principal_id, session_id, token_limit,
                    cost_limit_micro_usd
                ) VALUES (%s, %s, %s, %s)
                """,
                (
                    REAL_EVAL_PRINCIPAL_ID,
                    self.session_id,
                    self.limits.token_limit,
                    self.limits.cost_limit_micro_usd,
                ),
            )
            conn.commit()
        self._channel = grpc.insecure_channel(self.llm_gateway)
        from api.llmgw.v1 import llmgw_pb2_grpc

        self._stub = llmgw_pb2_grpc.LLMGatewayStub(self._channel)

    def model_adapter(self) -> _BudgetedAdapter:
        if self._stub is None:
            raise RuntimeError(
                "CHARTER_RULE_EVAL_REAL_RUNTIME_NOT_STARTED"
            )
        from process_charter_extractions import GatewayRuleModelAdapter

        inner = GatewayRuleModelAdapter(
            self._stub,
            batch_id=f"charter-rule-eval:{self.run_id}",
            config_release_id=self.config_release_id,
            session_id=self.session_id,
            run_id=self.run_id,
        )
        return _BudgetGuardedAdapter(inner, self._ensure_budget)

    def _max_attempts_per_call(self) -> int:
        return max(
            1,
            max(
                int(route.get("max_attempts") or 1)
                for route in self._routes.values()
            ),
        )

    def budget_state(self) -> dict[str, Any]:
        with psycopg.connect(
            self.dsn,
            row_factory=dict_row,
        ) as conn:
            cost = conn.execute(
                """
                SELECT
                    COALESCE(SUM(
                        COALESCE(
                            actual_cost_micro_usd,
                            reserved_cost_micro_usd
                        )
                    ), 0) AS cost_micro_usd,
                    COUNT(*) FILTER (
                        WHERE status = 'PARTIAL_UNKNOWN'
                    ) AS unknown_cost_count,
                    COUNT(*) AS logical_call_count
                FROM llm_logical_call
                WHERE run_id = %s
                """,
                (self.run_id,),
            ).fetchone()
            attempts = conn.execute(
                """
                SELECT COUNT(*) AS provider_attempts
                FROM llm_provider_attempt attempt
                JOIN llm_logical_call call
                  ON call.logical_call_pk = attempt.logical_call_pk
                WHERE call.run_id = %s
                """,
                (self.run_id,),
            ).fetchone()
            models = conn.execute(
                """
                SELECT DISTINCT attempt.model_id
                FROM llm_provider_attempt attempt
                JOIN llm_logical_call call
                  ON call.logical_call_pk = attempt.logical_call_pk
                WHERE call.run_id = %s
                ORDER BY attempt.model_id
                """,
                (self.run_id,),
            ).fetchall()
        return {
            "provider_attempts": int(
                attempts["provider_attempts"] if attempts else 0
            ),
            "cost_micro_usd": int(
                cost["cost_micro_usd"] if cost else 0
            ),
            "unknown_cost_count": int(
                cost["unknown_cost_count"] if cost else 0
            ),
            "logical_call_count": int(
                cost["logical_call_count"] if cost else 0
            ),
            "observed_models": [
                str(row["model_id"]) for row in models
            ],
        }

    def _ensure_budget(self) -> None:
        state = self.budget_state()
        decision = evaluate_budget_guard(
            provider_attempts=state["provider_attempts"],
            cost_micro_usd=state["cost_micro_usd"],
            unknown_cost_count=state["unknown_cost_count"],
            max_attempts_per_call=self._max_attempts_per_call(),
            limits=self.limits,
        )
        if not decision["allowed"]:
            raise EvaluationBudgetExceeded(
                str(decision["stop_reason"])
            )

    def budget_report(self) -> dict[str, Any]:
        state = self.budget_state()
        return {
            **state,
            "provider_attempt_limit": (
                self.limits.provider_attempt_limit
            ),
            "cost_limit_cny": self.limits.cost_limit_cny,
            "cny_per_usd": self.limits.cny_per_usd,
            "cost_limit_micro_usd": self.limits.cost_limit_micro_usd,
            "cost_cny_at_acceptance_rate": round(
                state["cost_micro_usd"]
                / 1_000_000
                * self.limits.cny_per_usd,
                4,
            ),
            "token_limit": self.limits.token_limit,
        }

    def model_identity(self) -> dict[str, Any]:
        state = self.budget_state()
        main_route = self._routes["rule_extract"]
        prefilter_route = self._routes["rule_prefilter"]
        return {
            "evaluation_engine": "charter-rule-extraction-real-eval-v1",
            "config_release_id": self.config_release_id,
            "main": {
                "role": "rule_extract",
                "route_version": str(main_route["route_version"]),
                "configured_model": str(
                    main_route["primary_model_id"]
                ),
                "fallback_models": list(
                    main_route.get("fallback_model_ids") or ()
                ),
            },
            "prefilter": {
                "role": "rule_prefilter",
                "route_version": str(
                    prefilter_route["route_version"]
                ),
                "configured_model": str(
                    prefilter_route["primary_model_id"]
                ),
                "fallback_models": list(
                    prefilter_route.get("fallback_model_ids") or ()
                ),
            },
            "providers": dict(self._providers),
            "observed_models": list(state["observed_models"]),
            "contract": _observed_limit_contract(self.dataset),
        }

    def finish(
        self,
        *,
        succeeded: bool,
        stage: str | None = None,
        reason: str = "",
    ) -> None:
        if not self.run_id or self._finished:
            return
        self._finished = True
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute(
                """
                UPDATE run
                SET state = %s,
                    stage = %s,
                    terminal_reason = NULLIF(%s, ''),
                    active_execution_started_at = NULL,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    updated_at = NOW()
                WHERE run_id = %s
                """,
                (
                    "SUCCEEDED" if succeeded else "FAILED",
                    stage
                    or (
                        "CHARTER_RULE_EVAL_COMPLETE"
                        if succeeded
                        else "CHARTER_RULE_EVAL_FAILED"
                    ),
                    reason,
                    self.run_id,
                ),
            )

    def close(self) -> None:
        if self._channel is not None:
            self._channel.close()
            self._channel = None
        self._stub = None

    def __enter__(self) -> "RealEvaluationRuntime":
        self.prepare()
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if not self._finished:
            self.finish(succeeded=exc is None)
        self.close()


def run_real_evaluation(
    dataset: CharterRuleExtractionDataset,
    *,
    dsn: str,
    llm_gateway: str,
    config_release_id: str,
    limits: RealEvalLimits,
) -> dict[str, Any]:
    validate_real_eval_dataset(dataset)
    runtime = RealEvaluationRuntime(
        dsn=dsn,
        llm_gateway=llm_gateway,
        config_release_id=config_release_id,
        limits=limits,
        dataset=dataset,
    )
    try:
        runtime.prepare()
        runtime.start()
        adapter = runtime.model_adapter()
        report = evaluate_dataset(
            dataset,
            rule_model_factory=lambda _case: adapter,
            prefilter_model_factory=lambda _case: adapter,
            prefilter_policy=prefilter_shadow_policy(dataset),
            evaluation_mode=EVALUATION_MODE_REAL_MODEL,
        )
        budget = runtime.budget_report()
        identity = runtime.model_identity()
        authoritative = (
            budget["unknown_cost_count"] == 0
            and budget["logical_call_count"] > 0
            and bool(budget["observed_models"])
            and budget["provider_attempts"]
            <= limits.provider_attempt_limit
            and budget["cost_micro_usd"]
            <= limits.cost_limit_micro_usd
        )
        report.update(
            {
                "mode": "REAL_MODEL",
                "quality_mode": "REAL_MODEL",
                "authoritative_quality": authoritative,
                "execution_status": "COMPLETED",
                "release_id": config_release_id,
                "dataset_release_id": dataset.manifest.get(
                    "release_id"
                ),
                "run_id": runtime.run_id,
                "session_id": runtime.session_id,
                "model_identity": identity,
                "budget": budget,
                "notice": (
                    "真实模型评测报告未自动落证明，也未激活预筛；"
                    "需人工审阅并按 rollout 门禁单独持久化。"
                ),
            }
        )
        if not authoritative:
            report["gate_status"] = "FAILED_QUALITY"
            report.setdefault("threshold_failures", []).append(
                "real_model_execution_incomplete"
            )
        runtime.finish(succeeded=True)
        return report
    except EvaluationBudgetExceeded as error:
        budget = runtime.budget_report()
        identity = runtime.model_identity()
        runtime.finish(
            succeeded=False,
            stage="CHARTER_RULE_EVAL_BUDGET_STOP",
            reason=error.stop_reason,
        )
        raise RealEvaluationBudgetStop(
            stop_reason=error.stop_reason,
            budget=budget,
            run_id=runtime.run_id,
            session_id=runtime.session_id,
            model_identity=identity,
        ) from None
    except BaseException as error:
        runtime.finish(
            succeeded=False,
            reason=f"{type(error).__name__}: {error}"[:1000],
        )
        raise
    finally:
        runtime.close()
