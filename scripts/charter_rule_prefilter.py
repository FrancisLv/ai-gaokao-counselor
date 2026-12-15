"""Versioned lightweight prefilter contract for rule source units."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


RULE_PREFILTER_ROLE = "rule_prefilter"
RULE_PREFILTER_PROMPT_KEY = "m8_rule_prefilter_units"
RULE_PREFILTER_PROMPT_VERSION = "v1"
RULE_PREFILTER_SCHEMA_KEY = "m8_rule_prefilter_units_v1"
RULE_PREFILTER_SCHEMA_VERSION = "v1"
RULE_PREFILTER_ROUTE_VERSION = "rule-prefilter-deepseek-flash-v1"
RULE_PREFILTER_VERSION = (
    f"{RULE_PREFILTER_PROMPT_KEY}@{RULE_PREFILTER_PROMPT_VERSION}/"
    f"{RULE_PREFILTER_SCHEMA_KEY}@{RULE_PREFILTER_SCHEMA_VERSION}/"
    f"{RULE_PREFILTER_ROUTE_VERSION}"
)

PREFILTER_MODE_DISABLED = "DISABLED"
PREFILTER_MODE_SHADOW = "SHADOW"
PREFILTER_MODE_ENABLED = "ENABLED"
PREFILTER_SAFE_SKIP_DISPOSITION_SOURCE = "PREFILTER_SAFE_SKIP_V1"
PREFILTER_MODES = {
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_SHADOW,
    PREFILTER_MODE_ENABLED,
}

PREFILTER_MIN_CONFIDENCE = 0.90
PREFILTER_ROUTES = {"EXTRACT", "SAFE_SKIP"}

_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_CONTEXT_DEPENDENCY = re.compile(
    r"上述|该专业|本专业|相关专业|以下专业|同一专业组|"
    r"前款|前述|除外|例外"
)
_V1_SCOPE_BOUNDARY = re.compile(
    r"艺术类|体育类|国家专项|地方专项|高校专项|强基计划|"
    r"综合评价|保送|高水平|预科|职高对口"
)
_AMBIGUITY = re.compile(
    r"原则上|一般|通常|另行通知|等专业|具体以"
)


def validate_prefilter_mode(value: Any) -> str:
    mode = str(value or PREFILTER_MODE_DISABLED).strip().upper()
    if mode not in PREFILTER_MODES:
        raise ValueError("RULE_PREFILTER_MODE_INVALID")
    return mode


@dataclass(frozen=True)
class RulePrefilterUnitInput:
    unit_id: str
    rule_group_id: str
    section_path: str
    unit_type: str
    unit_role: str
    text: str
    text_sha256: str
    context_text: str
    hard_cue_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class RulePrefilterBatchRequest:
    request_id: str
    attempt_index: int
    source_snapshot_sha256: str
    school_name: str
    application_year: int
    units: tuple[RulePrefilterUnitInput, ...]
    prompt_key: str = RULE_PREFILTER_PROMPT_KEY
    prompt_version: str = RULE_PREFILTER_PROMPT_VERSION
    schema_key: str = RULE_PREFILTER_SCHEMA_KEY
    schema_version: str = RULE_PREFILTER_SCHEMA_VERSION
    route_version: str = RULE_PREFILTER_ROUTE_VERSION


@dataclass(frozen=True)
class RulePrefilterDecision:
    unit_id: str
    route: str
    confidence: float
    reason_code: str


class RulePrefilterModelAdapter:
    def prefilter_units(
        self,
        request: RulePrefilterBatchRequest,
    ) -> Mapping[str, Any]:
        raise NotImplementedError


def deterministic_force_main_reason(
    unit: RulePrefilterUnitInput,
) -> str:
    if unit.hard_cue_kinds:
        return "HARD_CUE"
    if unit.unit_role != "BODY":
        return "CONTEXT_DEPENDENCY"
    if _CONTEXT_DEPENDENCY.search(unit.text):
        return "CONTEXT_DEPENDENCY"
    if _V1_SCOPE_BOUNDARY.search(unit.text):
        return "V1_SCOPE_BOUNDARY"
    if _AMBIGUITY.search(unit.text):
        return "AMBIGUITY"
    return ""


def validate_prefilter_response(
    request: RulePrefilterBatchRequest,
    response: Mapping[str, Any],
) -> tuple[RulePrefilterDecision, ...]:
    raw_units = response.get("units")
    if not isinstance(raw_units, list):
        raise ValueError("RULE_PREFILTER_UNITS_INVALID")
    expected_ids = {
        unit.unit_id for unit in request.units
    }
    by_id: dict[str, RulePrefilterDecision] = {}
    for raw in raw_units:
        if not isinstance(raw, Mapping):
            raise ValueError("RULE_PREFILTER_UNIT_INVALID")
        unit_id = str(raw.get("unit_id") or "")
        if unit_id in by_id:
            raise ValueError(
                "RULE_PREFILTER_UNIT_SET_MISMATCH"
            )
        route = str(raw.get("route") or "")
        if route not in PREFILTER_ROUTES:
            raise ValueError(
                "RULE_PREFILTER_ROUTE_INVALID"
            )
        try:
            confidence = float(raw.get("confidence"))
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "RULE_PREFILTER_CONFIDENCE_INVALID"
            ) from exc
        if not 0.0 <= confidence <= 1.0:
            raise ValueError(
                "RULE_PREFILTER_CONFIDENCE_INVALID"
            )
        reason_code = str(raw.get("reason_code") or "").strip()
        if not reason_code:
            raise ValueError(
                "RULE_PREFILTER_REASON_CODE_MISSING"
            )
        by_id[unit_id] = RulePrefilterDecision(
            unit_id=unit_id,
            route=route,
            confidence=confidence,
            reason_code=reason_code,
        )
    if set(by_id) != expected_ids:
        raise ValueError(
            "RULE_PREFILTER_UNIT_SET_MISMATCH"
        )
    return tuple(by_id[unit.unit_id] for unit in request.units)


def shadow_prefilter_observation(
    unit: RulePrefilterUnitInput,
    decision: RulePrefilterDecision | None,
    *,
    prefilter_mode: str,
    prefilter_attestation_id: str = "",
) -> dict[str, Any]:
    if prefilter_mode not in PREFILTER_MODES:
        raise ValueError("RULE_PREFILTER_MODE_INVALID")
    forced_reason = deterministic_force_main_reason(unit)
    proposed_route = decision.route if decision is not None else ""
    confidence = decision.confidence if decision is not None else None
    reason_code = decision.reason_code if decision is not None else ""
    safe_skip_eligible = False
    effective_route = "EXTRACT"
    effective_reason = forced_reason
    if decision is None:
        effective_reason = forced_reason or "PREFILTER_UNAVAILABLE"
    elif not forced_reason and proposed_route == "SAFE_SKIP":
        if confidence is not None and confidence < PREFILTER_MIN_CONFIDENCE:
            effective_reason = "LOW_CONFIDENCE"
        else:
            safe_skip_eligible = True
            if prefilter_mode == PREFILTER_MODE_ENABLED:
                if prefilter_attestation_id.strip():
                    effective_route = "SAFE_SKIP"
                    effective_reason = ""
                else:
                    effective_reason = (
                        "PREFILTER_ATTESTATION_MISSING"
                    )
            else:
                effective_reason = "SHADOW_MODE"
    elif not forced_reason and proposed_route == "EXTRACT":
        effective_reason = "MODEL_ROUTE_EXTRACT"
    return {
        "unit_id": unit.unit_id,
        "prefilter_mode": prefilter_mode,
        "prefilter_version": RULE_PREFILTER_VERSION,
        "prefilter_attestation_id": (
            prefilter_attestation_id.strip()
            if prefilter_mode == PREFILTER_MODE_ENABLED
            else ""
        ),
        "proposed_route": proposed_route,
        "effective_route": effective_route,
        "confidence": confidence,
        "reason_code": reason_code,
        "safe_skip_eligible": safe_skip_eligible,
        "forced_main_reason": effective_reason,
    }


def evaluate_prefilter_activation(
    report: Mapping[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []
    if report.get("gate_status") != "PASS":
        blockers.append("EXTRACTION_QUALITY_GATE_NOT_PASSED")
    dataset_version = str(report.get("dataset_version") or "")
    dataset_sha256 = str(report.get("dataset_sha256") or "")
    snapshot_sha256 = str(
        report.get("source_snapshot_sha256") or ""
    )
    identity = report.get("prefilter_identity")
    if (
        not dataset_version
        or not _HEX_64.fullmatch(dataset_sha256)
        or not _HEX_64.fullmatch(snapshot_sha256)
        or not isinstance(identity, Mapping)
        or not identity.get("prompt_version")
        or not identity.get("schema_version")
        or not identity.get("route_version")
    ):
        blockers.append("PREFILTER_REPORT_IDENTITY_INCOMPLETE")
    prefilter = report.get("prefilter")
    if not isinstance(prefilter, Mapping):
        prefilter = {}
    if prefilter.get("zero_miss") is not True:
        blockers.append("PREFILTER_ZERO_MISS_NOT_PROVEN")
    if prefilter.get("shadow_consistent") is not True:
        blockers.append("PREFILTER_SHADOW_NOT_CONSISTENT")
    if int(prefilter.get("proposed_safe_skip_count") or 0) <= 0:
        blockers.append("PREFILTER_SAFE_SKIP_NOT_EVALUATED")
    if int(prefilter.get("false_safe_skip_count") or 0) != 0:
        blockers.append("PREFILTER_FALSE_SAFE_SKIP")
    if int(prefilter.get("missed_rule_count") or 0) != 0:
        blockers.append("PREFILTER_HARD_RULE_MISSED")
    if int(prefilter.get("missed_evidence_count") or 0) != 0:
        blockers.append("PREFILTER_EVIDENCE_MISSED")
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": sorted(set(blockers)),
    }


def sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _jsonable(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def persist_prefilter_attestation(
    dsn: str,
    *,
    report: Mapping[str, Any],
    verified_by: str,
) -> dict[str, Any]:
    if not verified_by.strip():
        raise ValueError("RULE_PREFILTER_VERIFIER_REQUIRED")
    report_value = _jsonable(dict(report))
    identity = report_value.get("prefilter_identity")
    if not isinstance(identity, Mapping):
        raise ValueError("RULE_PREFILTER_IDENTITY_MISSING")
    prompt_version = str(
        identity.get("prompt_version") or ""
    )
    schema_version = str(
        identity.get("schema_version") or ""
    )
    route_version = str(
        identity.get("route_version") or ""
    )
    if not prompt_version or not schema_version or not route_version:
        raise ValueError("RULE_PREFILTER_IDENTITY_MISSING")
    dataset_version = str(
        report_value.get("dataset_version") or ""
    )
    dataset_sha256 = str(
        report_value.get("dataset_sha256") or ""
    )
    source_snapshot_sha256 = str(
        report_value.get("source_snapshot_sha256") or ""
    )
    if (
        not dataset_version
        or not _HEX_64.fullmatch(dataset_sha256)
        or not _HEX_64.fullmatch(source_snapshot_sha256)
    ):
        raise ValueError(
            "RULE_PREFILTER_REPORT_IDENTITY_INVALID"
        )
    prefilter = report_value.get("prefilter")
    if not isinstance(prefilter, Mapping):
        prefilter = {}
    decision = evaluate_prefilter_activation(report_value)
    gate_status = (
        "PASS"
        if decision["status"] == "PASS"
        else "BLOCKED"
    )
    report_sha256 = sha256_json(report_value)
    attestation_id = (
        "chre_prefilter_" + report_sha256[:24]
    )
    prefilter_version = (
        f"{RULE_PREFILTER_PROMPT_KEY}@{prompt_version}/"
        f"{RULE_PREFILTER_SCHEMA_KEY}@{schema_version}/"
        f"{route_version}"
    )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_prefilter_attestation (
                attestation_id, prefilter_version, prompt_version,
                schema_version, route_version, dataset_version,
                dataset_sha256, source_snapshot_sha256,
                report_sha256, zero_miss, shadow_consistent,
                false_safe_skip_count, missed_rule_count,
                missed_evidence_count, gate_status, report,
                verified_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (attestation_id) DO NOTHING
            """,
            (
                attestation_id,
                prefilter_version,
                prompt_version,
                schema_version,
                route_version,
                dataset_version,
                dataset_sha256,
                source_snapshot_sha256,
                report_sha256,
                bool(prefilter.get("zero_miss")),
                bool(prefilter.get("shadow_consistent")),
                int(
                    prefilter.get("false_safe_skip_count")
                    or 0
                ),
                int(prefilter.get("missed_rule_count") or 0),
                int(
                    prefilter.get("missed_evidence_count")
                    or 0
                ),
                gate_status,
                Jsonb(report_value),
                verified_by,
            ),
        )
        row = conn.execute(
            """
            SELECT *
            FROM charter_rule_extraction_prefilter_attestation
            WHERE attestation_id = %s
            """,
            (attestation_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError(
            "RULE_PREFILTER_ATTESTATION_PERSIST_FAILED"
        )
    result = _jsonable(dict(row))
    if result.get("report_sha256") != report_sha256:
        raise ValueError(
            "RULE_PREFILTER_ATTESTATION_CONFLICT"
        )
    return result


def validate_prefilter_policy_activation(
    dsn: str,
    *,
    prefilter_mode: str,
    attestation_id: str = "",
    prompt_version: str = RULE_PREFILTER_PROMPT_VERSION,
    schema_version: str = RULE_PREFILTER_SCHEMA_VERSION,
    route_version: str = RULE_PREFILTER_ROUTE_VERSION,
) -> dict[str, Any]:
    mode = validate_prefilter_mode(prefilter_mode)
    if mode != PREFILTER_MODE_ENABLED:
        return {
            "status": "PASS",
            "blockers": [],
            "attestation_id": "",
        }
    if not attestation_id.strip():
        return {
            "status": "BLOCKED",
            "blockers": ["PREFILTER_ATTESTATION_MISSING"],
            "attestation_id": "",
        }
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
    ) as conn:
        row = conn.execute(
            """
            SELECT attestation_id, prompt_version, schema_version,
                   route_version, gate_status, report
            FROM charter_rule_extraction_prefilter_attestation
            WHERE attestation_id = %s
            """,
            (attestation_id,),
        ).fetchone()
    if row is None:
        return {
            "status": "BLOCKED",
            "blockers": ["PREFILTER_ATTESTATION_NOT_FOUND"],
            "attestation_id": attestation_id,
        }
    blockers: list[str] = []
    if (
        str(row["prompt_version"]) != prompt_version
        or str(row["schema_version"]) != schema_version
        or str(row["route_version"]) != route_version
    ):
        blockers.append("PREFILTER_IDENTITY_MISMATCH")
    if row["gate_status"] != "PASS":
        blockers.append("PREFILTER_ATTESTATION_BLOCKED")
    report = row["report"]
    if isinstance(report, str):
        report = json.loads(report)
    if not isinstance(report, Mapping):
        blockers.append("PREFILTER_REPORT_MISSING")
    else:
        blockers.extend(
            evaluate_prefilter_activation(report)["blockers"]
        )
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": sorted(set(blockers)),
        "attestation_id": attestation_id,
    }


def activate_prefilter_policy(
    dsn: str,
    *,
    policy_version: str,
    prefilter_mode: str,
    activated_by: str,
    attestation_id: str = "",
    prompt_version: str = RULE_PREFILTER_PROMPT_VERSION,
    schema_version: str = RULE_PREFILTER_SCHEMA_VERSION,
    route_version: str = RULE_PREFILTER_ROUTE_VERSION,
) -> dict[str, Any]:
    mode = validate_prefilter_mode(prefilter_mode)
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_IDENTITY_MISSING"
        )
    if mode == PREFILTER_MODE_ENABLED:
        gate = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode=mode,
            attestation_id=attestation_id,
            prompt_version=prompt_version,
            schema_version=schema_version,
            route_version=route_version,
        )
        if gate["status"] != "PASS":
            raise ValueError(
                "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
                + ",".join(gate["blockers"])
            )
    resolved_prompt_version = (
        prompt_version
        if mode in (
            PREFILTER_MODE_SHADOW,
            PREFILTER_MODE_ENABLED,
        )
        else ""
    )
    resolved_schema_version = (
        schema_version
        if mode in (
            PREFILTER_MODE_SHADOW,
            PREFILTER_MODE_ENABLED,
        )
        else ""
    )
    resolved_route_version = (
        route_version
        if mode in (
            PREFILTER_MODE_SHADOW,
            PREFILTER_MODE_ENABLED,
        )
        else ""
    )
    resolved_attestation_id = (
        attestation_id.strip()
        if mode == PREFILTER_MODE_ENABLED
        else None
    )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        active = conn.execute(
            """
            SELECT policy_version, mode, extraction_version,
                   prompt_version, schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   eval_run_identity, eval_dataset_version,
                   eval_dataset_sha256, shadow_batch_id,
                   shadow_review_sha256
            FROM charter_rule_extraction_rollout_policy
            WHERE status = 'ACTIVE'
            FOR UPDATE
            """
        ).fetchone()
        if active is None:
            raise ValueError(
                "CHARTER_RULE_PREFILTER_BASE_POLICY_MISSING"
            )
        if active["mode"] != "SOURCE_UNIT":
            raise ValueError(
                "CHARTER_RULE_PREFILTER_REQUIRES_SOURCE_UNIT"
            )
        duplicate = conn.execute(
            """
            SELECT 1
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        if duplicate is not None:
            raise ValueError(
                "CHARTER_RULE_PREFILTER_POLICY_ALREADY_EXISTS"
            )
        conn.execute(
            """
            UPDATE charter_rule_extraction_rollout_policy
            SET status = 'SUPERSEDED'
            WHERE policy_version = %s
              AND status = 'ACTIVE'
            """,
            (active["policy_version"],),
        )
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_rollout_policy (
                policy_version, mode, extraction_version,
                prompt_version, schema_version, unitization_version,
                hard_cue_inventory_version, batch_concurrency,
                prefilter_mode, prefilter_prompt_version,
                prefilter_schema_version, prefilter_route_version,
                prefilter_attestation_id,
                activated_by, eval_run_identity,
                eval_dataset_version, eval_dataset_sha256,
                shadow_batch_id, shadow_review_sha256,
                predecessor_policy_version, status
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, 'ACTIVE'
            )
            """,
            (
                policy_version,
                active["mode"],
                active["extraction_version"],
                active["prompt_version"],
                active["schema_version"],
                active["unitization_version"],
                active["hard_cue_inventory_version"],
                int(active["batch_concurrency"]),
                mode,
                resolved_prompt_version,
                resolved_schema_version,
                resolved_route_version,
                resolved_attestation_id,
                activated_by,
                Jsonb(active["eval_run_identity"]),
                active["eval_dataset_version"],
                active["eval_dataset_sha256"],
                active["shadow_batch_id"],
                active["shadow_review_sha256"],
                active["policy_version"],
            ),
        )
        row = conn.execute(
            """
            SELECT policy_version, mode, extraction_version,
                   prompt_version, schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   prefilter_mode, prefilter_prompt_version,
                   prefilter_schema_version, prefilter_route_version,
                   prefilter_attestation_id,
                   predecessor_policy_version, status
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        conn.commit()
        return _jsonable(dict(row))
