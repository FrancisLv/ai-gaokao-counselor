"""Versioned lightweight prefilter contract for rule source units."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from canonical_json import jsonable, sha256_json as canonical_sha256_json
from charter_rule_policy_store import (
    SOURCE_UNIT_ACTIVATION_EXTRACTION_VERSIONS,
    insert_policy_row,
    load_active_policy_row,
    policy_payload_from_active,
    supersede_active_policy,
)
from charter_rule_rollout_evidence import (
    verify_persisted_prefilter_evidence,
)
from charter_rule_source_units import supports_graded_hard_cues

RULE_PREFILTER_ROLE = "rule_prefilter"
RULE_PREFILTER_PROMPT_KEY = "m8_rule_prefilter_units"
RULE_PREFILTER_PROMPT_VERSION = "v3"
RULE_PREFILTER_PROMPT_VERSION_V4 = "v4"
RULE_PREFILTER_PROMPT_VERSION_V5 = "v5"
PREFILTER_GRADED_HARD_CUE_PROMPT_VERSIONS = frozenset(
    {"v3", "v4", "v5"}
)
RULE_PREFILTER_SCHEMA_KEY = "m8_rule_prefilter_units_v2"
RULE_PREFILTER_SCHEMA_VERSION = "v1"
RULE_PREFILTER_SCHEMA_VERSION_V2 = "v2"
RULE_PREFILTER_ROUTE_VERSION = "rule-prefilter-deepseek-flash-v1"
RULE_PREFILTER_VERSION = (
    f"{RULE_PREFILTER_PROMPT_KEY}@{RULE_PREFILTER_PROMPT_VERSION}/"
    f"{RULE_PREFILTER_SCHEMA_KEY}@{RULE_PREFILTER_SCHEMA_VERSION}/"
    f"{RULE_PREFILTER_ROUTE_VERSION}"
)
RULE_PREFILTER_CONTEXT_VERSION = (
    f"{RULE_PREFILTER_PROMPT_KEY}@{RULE_PREFILTER_PROMPT_VERSION_V5}/"
    f"{RULE_PREFILTER_SCHEMA_KEY}@{RULE_PREFILTER_SCHEMA_VERSION_V2}/"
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
PREFILTER_SAFE_SKIP_REASON_CODE = "NO_ELIGIBILITY_CONTENT"
PREFILTER_REASON_CODE_MISMATCH = "PREFILTER_REASON_CODE_MISMATCH"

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


def prefilter_uses_graded_hard_cues(
    *,
    prompt_version: str,
    hard_cue_inventory_version: str,
) -> bool:
    return (
        prompt_version in PREFILTER_GRADED_HARD_CUE_PROMPT_VERSIONS
        and supports_graded_hard_cues(hard_cue_inventory_version)
    )


def context_prefilter_contract_matches(
    *,
    prompt_version: str,
    schema_version: str,
) -> bool:
    return (
        str(prompt_version or "").strip()
        == RULE_PREFILTER_PROMPT_VERSION_V5
        and str(schema_version or "").strip()
        == RULE_PREFILTER_SCHEMA_VERSION_V2
    )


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
    blocking_cue_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class RulePrefilterClauseContextMemberInput:
    unit_id: str
    state: str
    start: int
    end: int
    relative_start: int
    relative_end: int
    unit_type: str
    unit_role: str
    text: str
    text_sha256: str
    blocking_cue_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class RulePrefilterClauseContextInput:
    context_id: str
    grouping_version: str
    section_path: str
    start: int
    end: int
    text: str
    text_sha256: str
    members: tuple[RulePrefilterClauseContextMemberInput, ...]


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
    clause_contexts: tuple[RulePrefilterClauseContextInput, ...] = ()


@dataclass(frozen=True)
class RulePrefilterDecision:
    unit_id: str
    route: str
    confidence: float
    reason_code: str


@dataclass(frozen=True)
class RulePrefilterContextDecision:
    context_id: str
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
    if unit.blocking_cue_kinds:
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


def validate_prefilter_context_response(
    request: RulePrefilterBatchRequest,
    response: Mapping[str, Any],
) -> tuple[RulePrefilterContextDecision, ...]:
    raw_contexts = response.get("contexts")
    if not isinstance(raw_contexts, list):
        raise ValueError("RULE_PREFILTER_CONTEXTS_INVALID")
    expected_ids = {
        context.context_id for context in request.clause_contexts
    }
    by_id: dict[str, RulePrefilterContextDecision] = {}
    for raw in raw_contexts:
        if not isinstance(raw, Mapping):
            raise ValueError(
                "RULE_PREFILTER_CONTEXT_INVALID"
            )
        context_id = str(raw.get("context_id") or "")
        if (
            not context_id
            or context_id in by_id
            or context_id not in expected_ids
        ):
            raise ValueError(
                "RULE_PREFILTER_CONTEXT_SET_MISMATCH"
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
        by_id[context_id] = RulePrefilterContextDecision(
            context_id=context_id,
            route=route,
            confidence=confidence,
            reason_code=reason_code,
        )
    if set(by_id) != expected_ids:
        raise ValueError(
            "RULE_PREFILTER_CONTEXT_SET_MISMATCH"
        )
    return tuple(
        by_id[context.context_id]
        for context in request.clause_contexts
    )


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
        if reason_code != PREFILTER_SAFE_SKIP_REASON_CODE:
            effective_reason = PREFILTER_REASON_CODE_MISMATCH
        elif confidence is not None and confidence < PREFILTER_MIN_CONFIDENCE:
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
        "effective_reason": effective_reason,
    }


def shadow_prefilter_context_observations(
    context: RulePrefilterClauseContextInput,
    decision: RulePrefilterContextDecision | None,
    *,
    forced_reason: str = "",
    prefilter_mode: str,
    prefilter_attestation_id: str = "",
    prefilter_version: str = RULE_PREFILTER_CONTEXT_VERSION,
) -> tuple[dict[str, Any], ...]:
    if prefilter_mode not in PREFILTER_MODES:
        raise ValueError("RULE_PREFILTER_MODE_INVALID")
    proposed_route = decision.route if decision is not None else ""
    confidence = decision.confidence if decision is not None else None
    reason_code = decision.reason_code if decision is not None else ""
    safe_skip_eligible = False
    effective_route = "EXTRACT"
    effective_reason = forced_reason
    if decision is None:
        effective_reason = forced_reason or "PREFILTER_UNAVAILABLE"
    elif forced_reason:
        effective_reason = forced_reason
    elif proposed_route == "SAFE_SKIP":
        if reason_code != PREFILTER_SAFE_SKIP_REASON_CODE:
            effective_reason = PREFILTER_REASON_CODE_MISMATCH
        elif confidence is not None and confidence < PREFILTER_MIN_CONFIDENCE:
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
    elif proposed_route == "EXTRACT":
        effective_reason = "MODEL_ROUTE_EXTRACT"
    base = {
        "clause_context_id": context.context_id,
        "clause_context_grouping_version": (
            context.grouping_version
        ),
        "clause_context_text_sha256": context.text_sha256,
        "prefilter_mode": prefilter_mode,
        "prefilter_version": prefilter_version,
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
        "effective_reason": effective_reason,
    }
    return tuple(
        {
            **base,
            "unit_id": member.unit_id,
        }
        for member in context.members
        if member.state == "OPEN"
    )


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
    return canonical_sha256_json(jsonable(value))


def _jsonable(value: Any) -> Any:
    return jsonable(value)


@dataclass(frozen=True)
class _PrefilterActivationEvidence:
    prefilter_attestation_id: str
    eval_attestation_id: str
    eval_report_sha256: str
    eval_dataset_version: str
    eval_dataset_sha256: str
    shadow_review_id: str
    shadow_batch_id: str
    shadow_review_sha256: str
    hard_cue_inventory_version: str
    extraction_versions: tuple[str, ...]
    extraction_prompt_version: str

    def binding_complete(self) -> bool:
        return bool(
            self.eval_attestation_id
            and self.eval_report_sha256
            and self.shadow_batch_id
            and self.shadow_review_sha256
        )

    def policy_overrides(self) -> dict[str, Any]:
        return {
            "hard_cue_inventory_version": (
                self.hard_cue_inventory_version
            ),
            "eval_dataset_version": self.eval_dataset_version,
            "eval_dataset_sha256": self.eval_dataset_sha256,
            "shadow_batch_id": self.shadow_batch_id,
            "shadow_review_sha256": self.shadow_review_sha256,
            "eval_run_identity": {
                "kind": "PREFILTER_POLICY_ACTIVATION",
                "prefilter_attestation_id": (
                    self.prefilter_attestation_id
                ),
                "eval_attestation_id": self.eval_attestation_id,
                "report_sha256": self.eval_report_sha256,
                "shadow_review_id": self.shadow_review_id,
                "shadow_batch_id": self.shadow_batch_id,
                "shadow_review_sha256": self.shadow_review_sha256,
                "hard_cue_inventory_version": (
                    self.hard_cue_inventory_version
                ),
            },
        }


def _resolve_prefilter_activation_evidence(
    conn,
    *,
    attestation_id: str,
    prompt_version: str,
    schema_version: str,
    route_version: str,
    hard_cue_inventory_version: str = "",
) -> tuple[list[str], _PrefilterActivationEvidence | None]:
    resolved_attestation_id = attestation_id.strip()
    if not resolved_attestation_id:
        return ["PREFILTER_ATTESTATION_MISSING"], None
    row = conn.execute(
        """
        SELECT attestation_id, prompt_version, schema_version,
               route_version, prefilter_version,
               dataset_version, dataset_sha256,
               source_snapshot_sha256, gate_status,
               eval_attestation_id, shadow_review_id, report
        FROM charter_rule_extraction_prefilter_attestation
        WHERE attestation_id = %s
        """,
        (resolved_attestation_id,),
    ).fetchone()
    if row is None:
        return ["PREFILTER_ATTESTATION_NOT_FOUND"], None

    blockers: list[str] = []
    if (
        str(row["prompt_version"]) != prompt_version
        or str(row["schema_version"]) != schema_version
        or str(row["route_version"]) != route_version
    ):
        blockers.append("PREFILTER_IDENTITY_MISMATCH")
    if row["gate_status"] != "PASS":
        blockers.append("PREFILTER_ATTESTATION_BLOCKED")
    expected_prefilter_version = (
        f"{RULE_PREFILTER_PROMPT_KEY}@{prompt_version}/"
        f"{RULE_PREFILTER_SCHEMA_KEY}@{schema_version}/"
        f"{route_version}"
    )
    if str(row["prefilter_version"]) != expected_prefilter_version:
        blockers.append("PREFILTER_VERSION_MISMATCH")

    evidence: _PrefilterActivationEvidence | None = None
    if (
        not row["eval_attestation_id"]
        or not row["shadow_review_id"]
    ):
        blockers.append("PREFILTER_EXISTING_EVIDENCE_MISSING")
    else:
        verification = verify_persisted_prefilter_evidence(
            conn,
            eval_attestation_id=str(row["eval_attestation_id"]),
            shadow_review_id=str(row["shadow_review_id"]),
            prompt_version=prompt_version,
            schema_version=schema_version,
            route_version=route_version,
        )
        blockers.extend(verification["blockers"])
        data = verification["data"]
        if data and (
            str(data.get("dataset_version") or "")
            != str(row["dataset_version"] or "")
            or str(data.get("dataset_sha256") or "")
            != str(row["dataset_sha256"] or "")
            or str(data.get("source_snapshot_sha256") or "")
            != str(row["source_snapshot_sha256"] or "")
        ):
            blockers.append("PREFILTER_EVIDENCE_IDENTITY_MISMATCH")
        eval_evidence = (
            data.get("eval_evidence")
            if isinstance(data, Mapping)
            else None
        )
        shadow_evidence = (
            data.get("shadow_evidence")
            if isinstance(data, Mapping)
            else None
        )
        eval_mapping = (
            eval_evidence
            if isinstance(eval_evidence, Mapping)
            else {}
        )
        eval_identity = eval_mapping.get("dataset_identity")
        eval_identity_mapping = (
            eval_identity
            if isinstance(eval_identity, Mapping)
            else {}
        )
        shadow_mapping = (
            shadow_evidence
            if isinstance(shadow_evidence, Mapping)
            else {}
        )
        proof_hard_cue = str(
            eval_mapping.get("hard_cue_inventory_version") or ""
        )
        expected_hard_cue = hard_cue_inventory_version.strip()
        if expected_hard_cue and proof_hard_cue != expected_hard_cue:
            blockers.append(
                "PREFILTER_HARD_CUE_VERSION_MISMATCH"
            )
        if data:
            evidence = _PrefilterActivationEvidence(
                prefilter_attestation_id=resolved_attestation_id,
                eval_attestation_id=str(
                    eval_mapping.get("eval_attestation_id") or ""
                ),
                eval_report_sha256=str(
                    eval_mapping.get("eval_report_sha256") or ""
                ),
                eval_dataset_version=str(
                    eval_mapping.get("dataset_version") or ""
                ),
                eval_dataset_sha256=str(
                    eval_mapping.get("dataset_sha256") or ""
                ),
                shadow_review_id=str(
                    shadow_mapping.get("shadow_review_id") or ""
                ),
                shadow_batch_id=str(
                    shadow_mapping.get("shadow_batch_id") or ""
                ),
                shadow_review_sha256=str(
                    shadow_mapping.get("shadow_review_sha256") or ""
                ),
                hard_cue_inventory_version=proof_hard_cue,
                extraction_versions=tuple(
                    str(value)
                    for value in (
                        eval_identity_mapping.get(
                            "extraction_versions"
                        )
                        or ()
                    )
                    if str(value).strip()
                ),
                extraction_prompt_version=str(
                    eval_mapping.get("prompt_version")
                    or eval_identity_mapping.get("prompt_version")
                    or ""
                ),
            )

    report = row["report"]
    if isinstance(report, str):
        report = json.loads(report)
    if not isinstance(report, Mapping):
        blockers.append("PREFILTER_REPORT_MISSING")
    elif str(report.get("gate_status") or "") != "PASS":
        blockers.append("PREFILTER_ATTESTATION_BLOCKED")
    return sorted(set(blockers)), evidence


def persist_prefilter_attestation(
    dsn: str,
    *,
    eval_attestation_id: str,
    shadow_review_id: str,
    verified_by: str,
    prompt_version: str = RULE_PREFILTER_PROMPT_VERSION,
    schema_version: str = RULE_PREFILTER_SCHEMA_VERSION,
    route_version: str = RULE_PREFILTER_ROUTE_VERSION,
) -> dict[str, Any]:
    if not verified_by.strip():
        raise ValueError("RULE_PREFILTER_VERIFIER_REQUIRED")
    if (
        not eval_attestation_id.strip()
        or not shadow_review_id.strip()
    ):
        raise ValueError("RULE_PREFILTER_EXISTING_EVIDENCE_REQUIRED")
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        verification = verify_persisted_prefilter_evidence(
            conn,
            eval_attestation_id=eval_attestation_id.strip(),
            shadow_review_id=shadow_review_id.strip(),
            prompt_version=prompt_version,
            schema_version=schema_version,
            route_version=route_version,
        )
        data = verification["data"]
        if not data:
            raise ValueError(
                "RULE_PREFILTER_EXISTING_EVIDENCE_NOT_FOUND"
            )
        prefilter = dict(data.get("prefilter") or {})
        prompt_version = str(
            data.get("prompt_version") or prompt_version
        )
        schema_version = str(
            data.get("schema_version") or schema_version
        )
        route_version = str(
            data.get("route_version") or route_version
        )
        dataset_version = str(
            data.get("dataset_version") or ""
        )
        dataset_sha256 = str(
            data.get("dataset_sha256") or ""
        )
        source_snapshot_sha256 = str(
            data.get("source_snapshot_sha256") or ""
        )
        if (
            not dataset_version
            or not _HEX_64.fullmatch(dataset_sha256)
            or not _HEX_64.fullmatch(source_snapshot_sha256)
        ):
            raise ValueError(
                "RULE_PREFILTER_EXISTING_EVIDENCE_IDENTITY_INVALID"
            )
        gate_status = (
            "PASS"
            if verification["status"] == "PASS"
            else "BLOCKED"
        )
        report_value = {
            "acceptance_version": "prefilter-attestation-v1",
            "gate_status": gate_status,
            "blockers": verification["blockers"],
            "dataset_version": dataset_version,
            "dataset_sha256": dataset_sha256,
            "source_snapshot_sha256": source_snapshot_sha256,
            "prefilter_identity": {
                "prompt_version": prompt_version,
                "schema_version": schema_version,
                "route_version": route_version,
            },
            "prefilter": prefilter,
            "evidence": {
                "eval_attestation_id": eval_attestation_id.strip(),
                "shadow_review_id": shadow_review_id.strip(),
                "eval_report_sha256": str(
                    data.get("eval_evidence", {}).get(
                        "eval_report_sha256"
                    )
                    or ""
                ),
                "shadow_review_sha256": str(
                    data.get("shadow_evidence", {}).get(
                        "shadow_review_sha256"
                    )
                    or ""
                ),
            },
        }
        report_sha256 = sha256_json(report_value)
        attestation_id = (
            "chre_prefilter_" + report_sha256[:24]
        )
        prefilter_version = (
            f"{RULE_PREFILTER_PROMPT_KEY}@{prompt_version}/"
            f"{RULE_PREFILTER_SCHEMA_KEY}@{schema_version}/"
            f"{route_version}"
        )
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_prefilter_attestation (
                attestation_id, prefilter_version, prompt_version,
                schema_version, route_version, dataset_version,
                dataset_sha256, source_snapshot_sha256,
                report_sha256, zero_miss, shadow_consistent,
                false_safe_skip_count, missed_rule_count,
                missed_evidence_count, gate_status, report,
                verified_by, eval_attestation_id, shadow_review_id
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s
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
                eval_attestation_id.strip(),
                shadow_review_id.strip(),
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
    hard_cue_inventory_version: str = "",
) -> dict[str, Any]:
    mode = validate_prefilter_mode(prefilter_mode)
    if mode != PREFILTER_MODE_ENABLED:
        return {
            "status": "PASS",
            "blockers": [],
            "attestation_id": "",
        }
    resolved_attestation_id = attestation_id.strip()
    if not resolved_attestation_id:
        return {
            "status": "BLOCKED",
            "blockers": ["PREFILTER_ATTESTATION_MISSING"],
            "attestation_id": "",
        }
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
    ) as conn:
        blockers, _evidence = _resolve_prefilter_activation_evidence(
            conn,
            attestation_id=resolved_attestation_id,
            prompt_version=prompt_version,
            schema_version=schema_version,
            route_version=route_version,
            hard_cue_inventory_version=(
                hard_cue_inventory_version
            ),
        )
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": blockers,
        "attestation_id": resolved_attestation_id,
    }


def activate_prefilter_policy(
    dsn: str,
    *,
    policy_version: str,
    prefilter_mode: str,
    activated_by: str,
    extraction_version: str = "",
    extraction_prompt_version: str = "",
    attestation_id: str = "",
    prompt_version: str = RULE_PREFILTER_PROMPT_VERSION,
    schema_version: str = RULE_PREFILTER_SCHEMA_VERSION,
    route_version: str = RULE_PREFILTER_ROUTE_VERSION,
    prefilter_max_units_per_request: int | None = None,
    prefilter_repack_enabled: bool | None = None,
    hard_cue_inventory_version: str = "",
) -> dict[str, Any]:
    mode = validate_prefilter_mode(prefilter_mode)
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_IDENTITY_MISSING"
        )
    resolved_extraction_version = str(
        extraction_version or ""
    ).strip()
    resolved_extraction_prompt_version = str(
        extraction_prompt_version or ""
    ).strip()
    if (
        resolved_extraction_version
        and resolved_extraction_version
        not in SOURCE_UNIT_ACTIVATION_EXTRACTION_VERSIONS
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_EXTRACTION_VERSION_INVALID"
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
    if (
        prefilter_max_units_per_request is not None
        and not 1 <= prefilter_max_units_per_request <= 64
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_MAX_UNITS_INVALID"
        )
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        proof_overrides: dict[str, Any] = {}
        activation_evidence: _PrefilterActivationEvidence | None = None
        if mode == PREFILTER_MODE_ENABLED:
            blockers, evidence = (
                _resolve_prefilter_activation_evidence(
                    conn,
                    attestation_id=attestation_id.strip(),
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    route_version=route_version,
                    hard_cue_inventory_version=(
                        hard_cue_inventory_version
                    ),
                )
            )
            if "PREFILTER_ATTESTATION_NOT_FOUND" in blockers:
                raise ValueError(
                    "CHARTER_RULE_PREFILTER_ATTESTATION_NOT_FOUND"
                )
            if blockers:
                raise ValueError(
                    "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
                    + ",".join(blockers)
                )
            if evidence is None:
                raise ValueError(
                    "CHARTER_RULE_PREFILTER_ATTESTATION_NOT_FOUND"
                )
            if not evidence.hard_cue_inventory_version:
                raise ValueError(
                    "CHARTER_RULE_PREFILTER_PROOF_HARD_CUE_MISSING"
                )
            if not evidence.binding_complete():
                raise ValueError(
                    "CHARTER_RULE_PREFILTER_BINDING_INCOMPLETE"
                )
            activation_evidence = evidence
            if resolved_extraction_version:
                if (
                    resolved_extraction_version
                    not in evidence.extraction_versions
                ):
                    raise ValueError(
                        "CHARTER_RULE_PREFILTER_EXTRACTION_VERSION_MISMATCH"
                    )
            if resolved_extraction_prompt_version:
                if (
                    resolved_extraction_prompt_version
                    != evidence.extraction_prompt_version
                ):
                    raise ValueError(
                        "CHARTER_RULE_PREFILTER_"
                        "EXTRACTION_PROMPT_VERSION_MISMATCH"
                    )
            proof_overrides = evidence.policy_overrides()
        active = load_active_policy_row(conn, for_update=True)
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
        supersede_active_policy(conn, str(active["policy_version"]))
        overrides: dict[str, Any] = dict(proof_overrides)
        if resolved_extraction_version:
            overrides["extraction_version"] = (
                resolved_extraction_version
            )
        resolved_prompt_override = (
            resolved_extraction_prompt_version
            or (
                activation_evidence.extraction_prompt_version
                if (
                    activation_evidence is not None
                    and resolved_extraction_version
                )
                else ""
            )
        )
        if resolved_prompt_override:
            overrides["prompt_version"] = resolved_prompt_override
        if prefilter_max_units_per_request is not None:
            overrides["prefilter_max_units_per_request"] = int(
                prefilter_max_units_per_request
            )
        if prefilter_repack_enabled is not None:
            overrides["prefilter_repack_enabled"] = bool(
                prefilter_repack_enabled
            )
        payload = policy_payload_from_active(
            active,
            policy_version=policy_version,
            activated_by=activated_by,
            prefilter_mode=mode,
            prefilter_prompt_version=resolved_prompt_version,
            prefilter_schema_version=resolved_schema_version,
            prefilter_route_version=resolved_route_version,
            prefilter_attestation_id=resolved_attestation_id,
            **overrides,
        )
        insert_policy_row(conn, payload)
        row = conn.execute(
            """
            SELECT policy_version, mode, extraction_version,
                   prompt_version, schema_version, unitization_version,
                   hard_cue_inventory_version, batch_concurrency,
                   model_id, extraction_skill_sha256,
                   prefilter_mode, prefilter_prompt_version,
                   prefilter_schema_version, prefilter_route_version,
                   prefilter_attestation_id,
                   prefilter_max_units_per_request,
                   prefilter_repack_enabled,
                   predecessor_policy_version, status,
                   eval_run_identity, eval_dataset_version,
                   eval_dataset_sha256, shadow_batch_id,
                   shadow_review_sha256
            FROM charter_rule_extraction_rollout_policy
            WHERE policy_version = %s
            """,
            (policy_version,),
        ).fetchone()
        conn.commit()
        return _jsonable(dict(row))
