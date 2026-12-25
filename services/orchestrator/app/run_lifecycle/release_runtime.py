"""按不可变 release manifest 解析算法与报告解释契约版本。"""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Mapping

from app.run_lifecycle.report_explain_contract import (
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    LEGACY_REPORT_EXPLAIN_CONTRACT_VERSION,
    report_explain_prompt_contract,
)


PROBABILITY_ALGORITHM_V1 = "weighted-hit-v1"
PROBABILITY_ALGORITHM_V2 = "weighted-hit-v2"
_SUPPORTED_ALGORITHMS = frozenset({
    PROBABILITY_ALGORITHM_V1,
    PROBABILITY_ALGORITHM_V2,
})
_RUNTIME_CONFIG_FIELDS = frozenset({
    "probability_algorithm_version",
    "probability_parameter_version",
    "report_explain_contract_version",
})


class ReleaseRuntimeConfigError(ValueError):
    """release manifest 中的运行时版本配置不完整或不受支持。"""

    reason = "RELEASE_RUNTIME_CONFIG_INVALID"


@dataclass(frozen=True, slots=True)
class ReleaseRuntimeConfig:
    probability_algorithm_version: str
    probability_parameter_version: str
    report_explain_contract_version: str

    def manifest_payload(self) -> dict[str, str]:
        return {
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


LEGACY_RELEASE_RUNTIME_CONFIG = ReleaseRuntimeConfig(
    probability_algorithm_version=PROBABILITY_ALGORITHM_V1,
    probability_parameter_version="",
    report_explain_contract_version=(
        LEGACY_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
)

CURRENT_RELEASE_RUNTIME_CONFIG = ReleaseRuntimeConfig(
    probability_algorithm_version=PROBABILITY_ALGORITHM_V2,
    probability_parameter_version="weighted-hit-v2-defaults",
    report_explain_contract_version=(
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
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
    if set(raw) != _RUNTIME_CONFIG_FIELDS:
        raise ReleaseRuntimeConfigError(
            "runtime_config must contain all version fields"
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
    if algorithm == PROBABILITY_ALGORITHM_V1 and parameter:
        raise ReleaseRuntimeConfigError(
            "legacy probability algorithm cannot bind parameters"
        )
    if algorithm == PROBABILITY_ALGORITHM_V2 and not parameter:
        raise ReleaseRuntimeConfigError(
            "weighted-hit-v2 requires probability_parameter_version"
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
    )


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
