"""按不可变 release manifest 解析算法与报告解释契约版本。"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any, Mapping

from app.run_lifecycle.report_explain_contract import (
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    LEGACY_REPORT_EXPLAIN_CONTRACT_VERSION,
    report_explain_prompt_contract,
)


PROBABILITY_ALGORITHM_V1 = "weighted-hit-v1"
PROBABILITY_ALGORITHM_V2 = "weighted-hit-v2"
PROBABILITY_PARAMETER_V2_DEFAULT = "weighted-hit-v2-defaults"
_SUPPORTED_ALGORITHMS = frozenset({
    PROBABILITY_ALGORITHM_V1,
    PROBABILITY_ALGORITHM_V2,
})
_RUNTIME_CONFIG_FIELDS = frozenset({
    "probability_algorithm_version",
    "probability_parameter_version",
    "report_explain_contract_version",
})
_RUNTIME_CONFIG_PARAMETER_FIELDS = frozenset({
    "window_years",
    "decay_factor",
    "critical_margin",
    "hit_strength_band_width",
    "rush_threshold",
    "stable_threshold",
    "safe_threshold",
    "min_mapping_confidence",
    "min_safe_guard_years",
    "high_confidence_years",
})
_INTEGER_PARAMETER_FIELDS = frozenset({
    "window_years",
    "min_safe_guard_years",
    "high_confidence_years",
})
DEFAULT_PROBABILITY_PARAMETERS = {
    "window_years": 3,
    "decay_factor": 0.7,
    "critical_margin": 0.002,
    "hit_strength_band_width": 0.02,
    "rush_threshold": 0.2,
    "stable_threshold": 0.5,
    "safe_threshold": 0.8,
    "min_mapping_confidence": 0.6,
    "min_safe_guard_years": 2,
    "high_confidence_years": 3,
}

# Shared SQL fragments keep the active-release selection rule identical between
# RunLifecycle and the operational release manager.
RUNTIME_RELEASE_SWITCH_SELECTION_SQL = """(
    SELECT operation.release_id
    FROM runtime_release_operation operation
    WHERE operation.scope = 'default'
      AND operation.operation_type IN ('ACTIVATE', 'ROLLBACK')
    ORDER BY operation.operation_id DESC
    LIMIT 1
)"""
RELEASE_FALLBACK_ORDER_SQL = (
    "published_at DESC NULLS LAST, "
    "created_at DESC, release_id DESC"
)


class ReleaseRuntimeConfigError(ValueError):
    """release manifest 中的运行时版本配置不完整或不受支持。"""

    reason = "RELEASE_RUNTIME_CONFIG_INVALID"


@dataclass(frozen=True, slots=True)
class ReleaseRuntimeConfig:
    probability_algorithm_version: str
    probability_parameter_version: str
    report_explain_contract_version: str
    probability_parameters: Mapping[str, Any] | None = None

    def manifest_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "probability_algorithm_version": (
                self.probability_algorithm_version
            ),
            "probability_parameter_version": (
                self.probability_parameter_version
            ),
            "report_explain_contract_version": (
                self.report_explain_contract_version
            ),
        }
        if self.probability_parameters is not None:
            payload["probability_parameters"] = dict(
                self.probability_parameters
            )
        return payload


LEGACY_RELEASE_RUNTIME_CONFIG = ReleaseRuntimeConfig(
    probability_algorithm_version=PROBABILITY_ALGORITHM_V1,
    probability_parameter_version="",
    report_explain_contract_version=(
        LEGACY_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
)

CURRENT_RELEASE_RUNTIME_CONFIG = ReleaseRuntimeConfig(
    probability_algorithm_version=PROBABILITY_ALGORITHM_V2,
    probability_parameter_version=PROBABILITY_PARAMETER_V2_DEFAULT,
    report_explain_contract_version=(
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
    probability_parameters=dict(DEFAULT_PROBABILITY_PARAMETERS),
)


def resolve_release_runtime_config(
    manifest: Mapping[str, Any] | str,
) -> ReleaseRuntimeConfig:
    if isinstance(manifest, str):
        try:
            manifest = json.loads(manifest)
        except json.JSONDecodeError as exc:
            raise ReleaseRuntimeConfigError(
                "release manifest is not valid JSON"
            ) from exc
    if not isinstance(manifest, Mapping):
        raise ReleaseRuntimeConfigError(
            "release manifest must be a JSON object"
        )
    raw = manifest.get("runtime_config")
    if raw is None:
        return LEGACY_RELEASE_RUNTIME_CONFIG
    if not isinstance(raw, Mapping):
        raise ReleaseRuntimeConfigError(
            "runtime_config must be a JSON object"
        )
    algorithm = str(
        raw.get("probability_algorithm_version") or ""
    ).strip()
    parameter = str(
        raw.get("probability_parameter_version") or ""
    ).strip()
    contract_version = str(
        raw.get("report_explain_contract_version") or ""
    ).strip()
    if algorithm not in _SUPPORTED_ALGORITHMS:
        raise ReleaseRuntimeConfigError(
            "unsupported probability_algorithm_version"
        )
    expected_fields = set(_RUNTIME_CONFIG_FIELDS)
    if algorithm == PROBABILITY_ALGORITHM_V2:
        expected_fields.add("probability_parameters")
    if set(raw) != expected_fields:
        raise ReleaseRuntimeConfigError(
            "runtime_config must contain all version fields"
        )
    if algorithm == PROBABILITY_ALGORITHM_V1 and parameter:
        raise ReleaseRuntimeConfigError(
            "legacy probability algorithm cannot bind parameters"
        )
    if algorithm == PROBABILITY_ALGORITHM_V2 and not parameter:
        raise ReleaseRuntimeConfigError(
            "weighted-hit-v2 requires probability_parameter_version"
        )
    probability_parameters = None
    if algorithm == PROBABILITY_ALGORITHM_V2:
        probability_parameters = normalize_probability_parameters(
            raw.get("probability_parameters")
        )
        if (
            parameter == PROBABILITY_PARAMETER_V2_DEFAULT
            and probability_parameters
            != DEFAULT_PROBABILITY_PARAMETERS
        ):
            raise ReleaseRuntimeConfigError(
                "weighted-hit-v2-defaults must bind the default parameters"
            )
    try:
        report_explain_prompt_contract(contract_version)
    except ValueError as exc:
        raise ReleaseRuntimeConfigError(
            "unsupported report_explain_contract_version"
        ) from exc
    return ReleaseRuntimeConfig(
        probability_algorithm_version=algorithm,
        probability_parameter_version=parameter,
        report_explain_contract_version=contract_version,
        probability_parameters=probability_parameters,
    )


def normalize_probability_parameters(
    raw: Any,
) -> dict[str, int | float]:
    if not isinstance(raw, Mapping):
        raise ReleaseRuntimeConfigError(
            "probability_parameters must be a JSON object"
        )
    if set(raw) != _RUNTIME_CONFIG_PARAMETER_FIELDS:
        raise ReleaseRuntimeConfigError(
            "probability_parameters must contain all parameter fields"
        )
    normalized: dict[str, int | float] = {}
    for field in sorted(_RUNTIME_CONFIG_PARAMETER_FIELDS):
        value = raw[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ReleaseRuntimeConfigError(
                f"probability_parameters.{field} must be numeric"
            )
        if not math.isfinite(float(value)):
            raise ReleaseRuntimeConfigError(
                f"probability_parameters.{field} must be finite"
            )
        if field in _INTEGER_PARAMETER_FIELDS:
            if isinstance(value, float) and not value.is_integer():
                raise ReleaseRuntimeConfigError(
                    f"probability_parameters.{field} must be an integer"
                )
            normalized[field] = int(value)
        else:
            normalized[field] = float(value)
    if normalized["window_years"] != 3:
        raise ReleaseRuntimeConfigError(
            "probability_parameters.window_years must be 3"
        )
    if normalized["decay_factor"] != 0.7:
        raise ReleaseRuntimeConfigError(
            "probability_parameters.decay_factor must be 0.7"
        )
    if not (
        0 < normalized["rush_threshold"]
        < normalized["stable_threshold"]
        < normalized["safe_threshold"]
        < 1
    ):
        raise ReleaseRuntimeConfigError(
            "probability_parameters thresholds are invalid"
        )
    if normalized["critical_margin"] <= 0 or (
        normalized["hit_strength_band_width"]
        <= normalized["critical_margin"]
    ):
        raise ReleaseRuntimeConfigError(
            "probability_parameters hit-strength curve is invalid"
        )
    if not 0 < normalized["min_mapping_confidence"] <= 1:
        raise ReleaseRuntimeConfigError(
            "probability_parameters.min_mapping_confidence is invalid"
        )
    if not (
        1
        <= normalized["min_safe_guard_years"]
        <= normalized["high_confidence_years"]
        <= normalized["window_years"]
    ):
        raise ReleaseRuntimeConfigError(
            "probability_parameters confidence gates are invalid"
        )
    return normalized


async def load_release_runtime_config(
    conn,
    release_id: str,
) -> ReleaseRuntimeConfig:
    row = await (
        await conn.execute(
            """
            SELECT manifest
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        )
    ).fetchone()
    if row is None:
        raise ReleaseRuntimeConfigError("release not found")
    return resolve_release_runtime_config(row["manifest"])
