"""Versioned rollout policy for charter rule extraction."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from canonical_json import jsonable, sha256_json
from charter_clause_context_contract import (
    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
    CLAUSE_CONTEXT_GROUPING_VERSION_V2,
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    CLAUSE_CONTEXT_PROMPT_VERSION_V14,
    CLAUSE_CONTEXT_SCHEMA_KEY,
    CLAUSE_CONTEXT_SCHEMA_VERSION,
    COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    SOURCE_UNIT_EXTRACTION_VERSION_V6,
    clause_context_grouping_version_for,
    clause_context_prompt_version_for,
    normalize_clause_context_max_input_chars,
)
from charter_clause_context_shadow_contract import (
    SHADOW_COVERAGE_CATEGORIES,
    SHADOW_REPORT_VERSIONS,
    shadow_report_version_for,
    shadow_identity_contract_blockers,
    validate_shadow_report_contract,
)
from charter_rule_extraction import (
    SOURCE_UNIT_PROMPT_VERSION_V13,
)
from charter_rule_source_units import (
    HARD_CUE_INVENTORY_VERSION,
    UNITIZATION_VERSION,
)
from charter_rule_extraction_concurrency import validate_batch_concurrency
from charter_rule_policy_store import (
    SOURCE_UNIT_ACTIVATION_EXTRACTION_VERSIONS,
    insert_policy_row,
    load_active_policy_row,
    load_policy_row,
    supersede_active_policy,
)
from charter_rule_rollout_evidence import (
    verify_persisted_eval_attestation,
    verify_persisted_shadow_attestation,
)
from charter_rule_prefilter import (
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_ENABLED,
    RULE_PREFILTER_PROMPT_VERSION_V4,
    RULE_PREFILTER_PROMPT_VERSION_V5,
    RULE_PREFILTER_ROUTE_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION,
    RULE_PREFILTER_SCHEMA_VERSION_V2,
    validate_prefilter_policy_activation,
    validate_prefilter_mode,
)


ROLLOUT_MODES = ("LEGACY", "SHADOW", "SOURCE_UNIT")
SOURCE_UNIT_V4_ROLLBACK_EXTRACTION_VERSION = "source-unit-v4"
SOURCE_UNIT_V4_PROMPT_VERSION = SOURCE_UNIT_PROMPT_VERSION_V13
SOURCE_UNIT_V5_ROLLBACK_EXTRACTION_VERSION = "source-unit-v5"
SOURCE_UNIT_V5_ROLLBACK_PROMPT_VERSION = (
    CLAUSE_CONTEXT_PROMPT_VERSION_V14
)
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")


def _sha256_json(value: Any) -> str:
    return sha256_json(jsonable(value))


def _valid_extraction_skill_sha256(value: Any) -> bool:
    normalized = str(value or "").strip()
    return (
        bool(_HEX_64.fullmatch(normalized))
        and normalized != "0" * 64
    )


def new_batch_versions(mode: str) -> dict[str, str]:
    normalized = str(mode or "").strip().upper()
    if normalized == "LEGACY":
        return {"formal": "legacy-v1", "shadow": ""}
    if normalized == "SHADOW":
        return {"formal": "legacy-v1", "shadow": "source-unit-v3"}
    if normalized == "SOURCE_UNIT":
        return {"formal": "source-unit-v3", "shadow": ""}
    raise ValueError(
        f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{normalized}"
    )


def persist_eval_attestation(
    dsn: str,
    *,
    report: Mapping[str, Any],
    persisted_by: str,
) -> dict[str, Any]:
    report_value = dict(report)
    report_sha256 = _sha256_json(report_value)
    attestation_id = f"chre_eval_{report_sha256[:24]}"
    gate_status = str(report_value.get("gate_status") or "")
    if gate_status not in {
        "PASS",
        "FAILED_QUALITY",
        "BLOCKED_PENDING_SIGNOFF",
    }:
        raise ValueError("CHARTER_RULE_EVAL_GATE_STATUS_INVALID")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_eval_attestation (
                eval_attestation_id, report_sha256, dataset_version,
                dataset_sha256, owner_status, gate_status, report,
                persisted_by
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (eval_attestation_id) DO NOTHING
            """,
            (
                attestation_id,
                report_sha256,
                str(report_value.get("dataset_version") or ""),
                str(report_value.get("dataset_sha256") or ""),
                str(report_value.get("owner_status") or ""),
                gate_status,
                Jsonb(report_value),
                persisted_by,
            ),
        )
        row = conn.execute(
            """
            SELECT eval_attestation_id, report_sha256, dataset_version,
                   dataset_sha256, owner_status, gate_status, report
            FROM charter_rule_extraction_eval_attestation
            WHERE eval_attestation_id = %s
            """,
            (attestation_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_PERSIST_FAILED")
    result = dict(row)
    if result["report_sha256"] != report_sha256:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_CONFLICT")
    return result


def persist_shadow_attestation(
    dsn: str,
    *,
    batch_id: str,
    report: Mapping[str, Any],
    reviewed_by: str,
    review_status: str,
    real_batch: bool,
) -> dict[str, Any]:
    report_value = dict(report)
    if report_value.get("report_version") in SHADOW_REPORT_VERSIONS:
        if str(review_status or "").upper() == "PASS":
            if (
                real_batch is not True
                or str(report_value.get("model_mode") or "")
                != "REAL_MODEL"
            ):
                raise ValueError(
                    "CHARTER_RULE_SHADOW_ATTESTATION_NOT_REAL_BATCH"
                )
            try:
                validate_shadow_report_contract(
                    report_value,
                    require_signed=True,
                    error_prefix=(
                        "CHARTER_RULE_SHADOW_ATTESTATION"
                    ),
                )
            except ValueError as exc:
                raise ValueError(
                    "CHARTER_RULE_SHADOW_ATTESTATION_SIGNOFF_INVALID"
                ) from exc
    report_sha256 = _sha256_json(report_value)
    review_id = f"chre_shadow_{report_sha256[:24]}"
    dispositions = list(
        report_value.get("critical_diff_dispositions") or ()
    )
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute(
            """
            INSERT INTO charter_rule_extraction_shadow_attestation (
                shadow_review_id, batch_id, report_sha256, diff_sha256,
                source_snapshot_sha256, model_mode, real_batch,
                review_status, critical_diff_dispositions, report,
                reviewed_by
            ) VALUES (
                %s, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (shadow_review_id) DO NOTHING
            """,
            (
                review_id,
                batch_id,
                report_sha256,
                str(report_value.get("diff_sha256") or ""),
                str(report_value.get("source_snapshot_sha256") or ""),
                str(report_value.get("model_mode") or ""),
                real_batch,
                review_status,
                Jsonb(dispositions),
                Jsonb(report_value),
                reviewed_by,
            ),
        )
        row = conn.execute(
            """
            SELECT shadow_review_id, batch_id::text, report_sha256,
                   diff_sha256, model_mode, real_batch, review_status,
                   critical_diff_dispositions, report
            FROM charter_rule_extraction_shadow_attestation
            WHERE shadow_review_id = %s
            """,
            (review_id,),
        ).fetchone()
        conn.commit()
    if row is None:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_PERSIST_FAILED")
    result = dict(row)
    if result["report_sha256"] != report_sha256:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_CONFLICT")
    return result


def _normalized_unique_strings(
    values: Any,
) -> list[str]:
    return sorted(
        {
            str(value).strip()
            for value in values or ()
            if value is not None and str(value).strip()
        }
    )


def _model_identity_role(
    model_identity: Mapping[str, Any],
    role: str,
) -> tuple[str, list[str]]:
    section = model_identity.get(role)
    section_value = section if isinstance(section, Mapping) else {}
    configured = str(
        section_value.get("configured_model")
        or (
            model_identity.get("configured_model")
            if role == "main"
            else ""
        )
        or ""
    ).strip()
    fallback = _normalized_unique_strings(
        section_value.get("fallback_models")
    )
    return configured, fallback


def _explicit_clause_context_input_limit(
    value: Any,
) -> int:
    if value in (None, ""):
        raise ValueError
    return normalize_clause_context_max_input_chars(value)


def _eval_dataset_clause_blockers(
    evidence: Mapping[str, Any],
    extraction_version: str,
) -> tuple[list[str], int | None]:
    blockers: list[str] = []
    if evidence.get("eval_gate_status") != "PASS":
        blockers.append("COMPLETE_CONTEXT_EVAL_NOT_PASSED")
    dataset_identity = evidence.get("dataset_identity")
    if not isinstance(dataset_identity, Mapping):
        dataset_identity = {}
    extraction_versions = [
        str(value)
        for value in dataset_identity.get("extraction_versions")
        or ()
        if str(value).strip()
    ]
    if extraction_versions != [extraction_version]:
        blockers.append(
            "COMPLETE_CONTEXT_EVAL_EXTRACTION_VERSION_INVALID"
        )
    expected_identity = {
        "prompt_version": clause_context_prompt_version_for(
            extraction_version
        ),
        "schema_key": CLAUSE_CONTEXT_SCHEMA_KEY,
        "schema_version": CLAUSE_CONTEXT_SCHEMA_VERSION,
        "unitization_version": UNITIZATION_VERSION,
        "hard_cue_inventory_version": HARD_CUE_INVENTORY_VERSION,
        "prefilter_prompt_version": RULE_PREFILTER_PROMPT_VERSION_V5,
        "prefilter_schema_version": RULE_PREFILTER_SCHEMA_VERSION_V2,
    }
    if extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6:
        expected_identity["clause_context_grouping_version"] = (
            clause_context_grouping_version_for(extraction_version)
        )
        if (
            str(evidence.get("dataset_version") or "")
            != "charter-rule-extraction-hunan-2025-v0.10.0"
        ):
            blockers.append(
                "COMPLETE_CONTEXT_EVAL_DATASET_VERSION_INVALID"
            )
    for key, expected in expected_identity.items():
        if str(dataset_identity.get(key) or "") != expected:
            blockers.append(
                "COMPLETE_CONTEXT_EVAL_IDENTITY_MISMATCH:"
                + key
            )

    dataset_input_limit: int | None = None
    context_input_limit = dataset_identity.get(
        "clause_context_max_input_chars"
    )
    try:
        dataset_input_limit = _explicit_clause_context_input_limit(
            context_input_limit
        )
    except ValueError:
        blockers.append(
            "COMPLETE_CONTEXT_EVAL_INPUT_LIMIT_INVALID"
        )
    return blockers, dataset_input_limit


def _candidate_policy_clause_blockers(
    evidence: Mapping[str, Any],
    extraction_version: str,
) -> tuple[list[str], int | None, dict[str, str]]:
    blockers: list[str] = []
    candidate_input_limit: int | None = None
    raw_candidate_limit = evidence.get(
        "candidate_clause_context_max_input_chars"
    )
    try:
        candidate_input_limit = _explicit_clause_context_input_limit(
            raw_candidate_limit
        )
    except ValueError:
        blockers.append(
            "COMPLETE_CONTEXT_POLICY_INPUT_LIMIT_MISMATCH"
        )

    candidate_contract = {
        "extraction_version": str(
            evidence.get("candidate_extraction_version") or ""
        ),
        "prompt_version": str(
            evidence.get("candidate_prompt_version") or ""
        ),
        "schema_key": str(
            evidence.get("candidate_schema_key") or ""
        ),
        "schema_version": str(
            evidence.get("candidate_schema_version") or ""
        ),
        "unitization_version": str(
            evidence.get("candidate_unitization_version") or ""
        ),
        "hard_cue_inventory_version": str(
            evidence.get("candidate_hard_cue_inventory_version")
            or ""
        ),
    }
    if (
        candidate_contract["extraction_version"]
        != extraction_version
        or candidate_contract["prompt_version"]
        != clause_context_prompt_version_for(extraction_version)
        or candidate_contract["schema_key"]
        != CLAUSE_CONTEXT_SCHEMA_KEY
        or candidate_contract["schema_version"]
        != CLAUSE_CONTEXT_SCHEMA_VERSION
        or candidate_contract["unitization_version"]
        != UNITIZATION_VERSION
        or candidate_contract["hard_cue_inventory_version"]
        != HARD_CUE_INVENTORY_VERSION
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_PROMPT_SCHEMA_MISMATCH"
        )
    if (
        extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        and str(
            evidence.get(
                "candidate_clause_context_grouping_version"
            )
            or ""
        )
        != clause_context_grouping_version_for(extraction_version)
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_GROUPING_VERSION_MISMATCH"
        )
    if (
        extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        and not _valid_extraction_skill_sha256(
            evidence.get("candidate_extraction_skill_sha256")
        )
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SKILL_IDENTITY_INVALID"
        )

    candidate_prefilter_mode = evidence.get(
        "candidate_prefilter_mode",
        evidence.get("policy_prefilter_mode"),
    )
    candidate_prefilter_prompt = evidence.get(
        "candidate_prefilter_prompt_version",
        evidence.get("policy_prefilter_prompt_version"),
    )
    candidate_prefilter_schema = evidence.get(
        "candidate_prefilter_schema_version",
        evidence.get("policy_prefilter_schema_version"),
    )
    candidate_prefilter_route = evidence.get(
        "candidate_prefilter_route_version",
        evidence.get("policy_prefilter_route_version"),
    )
    if (
        evidence.get("policy_prefilter_mode")
        != PREFILTER_MODE_ENABLED
        or candidate_prefilter_mode != PREFILTER_MODE_ENABLED
    ):
        blockers.append("COMPLETE_CONTEXT_PREFILTER_NOT_ENABLED")
    if (
        evidence.get("policy_prefilter_prompt_version")
        != RULE_PREFILTER_PROMPT_VERSION_V5
        or evidence.get("policy_prefilter_schema_version")
        != RULE_PREFILTER_SCHEMA_VERSION_V2
        or evidence.get("policy_prefilter_route_version")
        != RULE_PREFILTER_ROUTE_VERSION
        or candidate_prefilter_prompt
        != RULE_PREFILTER_PROMPT_VERSION_V5
        or candidate_prefilter_schema
        != RULE_PREFILTER_SCHEMA_VERSION_V2
        or candidate_prefilter_route != RULE_PREFILTER_ROUTE_VERSION
    ):
        blockers.append(
            "COMPLETE_CONTEXT_PREFILTER_VERSION_INVALID"
        )
    if evidence.get("prefilter_activation_status") != "PASS":
        blockers.append(
            "COMPLETE_CONTEXT_PREFILTER_PROOF_NOT_PASSED"
        )
    if not str(
        evidence.get("prefilter_attestation_id") or ""
    ).strip():
        blockers.append(
            "COMPLETE_CONTEXT_PREFILTER_ATTESTATION_MISSING"
        )
    return blockers, candidate_input_limit, candidate_contract


def _shadow_identity_clause_blockers(
    evidence: Mapping[str, Any],
    extraction_version: str,
) -> list[str]:
    blockers: list[str] = []
    if (
        evidence.get("shadow_report_version")
        != shadow_report_version_for(extraction_version)
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_REPORT_VERSION_INVALID")

    expected_pair = (
        (
            SOURCE_UNIT_EXTRACTION_VERSION_V5,
            SOURCE_UNIT_EXTRACTION_VERSION_V6,
        )
        if extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        else (
            SOURCE_UNIT_V4_ROLLBACK_EXTRACTION_VERSION,
            SOURCE_UNIT_EXTRACTION_VERSION_V5,
        )
    )
    if (
        str(evidence.get("shadow_baseline_version") or ""),
        str(evidence.get("shadow_extraction_version") or ""),
    ) != expected_pair:
        blockers.append("COMPLETE_CONTEXT_SHADOW_VERSION_PAIR_INVALID")

    shadow_identity_blockers = shadow_identity_contract_blockers(
        baseline_version=evidence.get("shadow_baseline_version"),
        shadow_version=evidence.get("shadow_extraction_version"),
        baseline_prompt_version=evidence.get(
            "shadow_baseline_prompt_version"
        ),
        shadow_prompt_version=evidence.get(
            "shadow_prompt_version"
        ),
        baseline_schema_key=evidence.get(
            "shadow_baseline_schema_key"
        ),
        shadow_schema_key=evidence.get("shadow_schema_key"),
        baseline_schema_version=evidence.get(
            "shadow_baseline_schema_version"
        ),
        shadow_schema_version=evidence.get(
            "shadow_schema_version"
        ),
        baseline_main_model_ids=evidence.get(
            "shadow_baseline_main_model_ids"
        ),
        shadow_main_model_ids=evidence.get(
            "shadow_main_model_ids"
        ),
        baseline_prefilter_model_ids=evidence.get(
            "shadow_baseline_prefilter_model_ids"
        ),
        shadow_prefilter_model_ids=evidence.get(
            "shadow_prefilter_model_ids"
        ),
        baseline_config_release_id=evidence.get(
            "shadow_baseline_config_release_id"
        ),
        shadow_config_release_id=evidence.get(
            "shadow_config_release_id"
        ),
        clause_context_max_input_chars=(
            evidence.get("shadow_clause_context_max_input_chars")
        ),
        baseline_model_mode=evidence.get(
            "shadow_baseline_model_mode"
        ),
        shadow_model_mode=evidence.get("shadow_model_mode"),
        baseline_quality_mode=evidence.get(
            "shadow_baseline_quality_mode"
        ),
        shadow_quality_mode=evidence.get(
            "shadow_quality_mode"
        ),
    )
    if (
        "BASELINE_VERSION_INVALID" in shadow_identity_blockers
        or "SHADOW_VERSION_INVALID" in shadow_identity_blockers
        or "SHADOW_VERSION_PAIR_INVALID" in shadow_identity_blockers
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_VERSION_PAIR_INVALID")
    if "PROMPT_SCHEMA_MISMATCH" in shadow_identity_blockers:
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_PROMPT_SCHEMA_MISMATCH"
        )
    if "CONFIG_RELEASE_MISMATCH" in shadow_identity_blockers:
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_CONFIG_RELEASE_MISMATCH"
        )
    if (
        "MODEL_IDENTITY_MISSING" in shadow_identity_blockers
        or "MODEL_MISMATCH" in shadow_identity_blockers
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_MODEL_MISMATCH")
    if (
        extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        and (
            str(
                evidence.get(
                    "shadow_baseline_clause_context_grouping_version"
                )
                or ""
            )
            != CLAUSE_CONTEXT_GROUPING_VERSION_V2
            or str(
                evidence.get(
                    "shadow_clause_context_grouping_version"
                )
                or ""
            )
            != CLAUSE_CONTEXT_GROUPING_VERSION_V3
        )
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_GROUPING_VERSION_MISMATCH"
        )
    return blockers


def _shadow_model_evidence_blockers(
    evidence: Mapping[str, Any],
    candidate_contract: Mapping[str, str],
) -> list[str]:
    blockers: list[str] = []
    model_identity = evidence.get("model_identity")
    model_identity_value = (
        model_identity if isinstance(model_identity, Mapping) else {}
    )
    eval_config_release = str(
        model_identity_value.get("config_release_id") or ""
    ).strip()
    shadow_baseline_release = str(
        evidence.get("shadow_baseline_config_release_id") or ""
    ).strip()
    shadow_release = str(
        evidence.get("shadow_config_release_id") or ""
    ).strip()
    candidate_release = str(
        evidence.get("candidate_config_release_id") or ""
    ).strip()
    if (
        not candidate_release
        or not eval_config_release
        or eval_config_release != shadow_baseline_release
        or eval_config_release != shadow_release
        or candidate_release != eval_config_release
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_CONFIG_RELEASE_MISMATCH"
        )

    candidate_model_id = str(
        evidence.get("candidate_model_id") or ""
    ).strip()
    configured_main, fallback_main = _model_identity_role(
        model_identity_value,
        "main",
    )
    configured_prefilter, fallback_prefilter = (
        _model_identity_role(model_identity_value, "prefilter")
    )
    allowed_main_models = set(
        _normalized_unique_strings(
            [configured_main, *fallback_main]
        )
    )
    allowed_prefilter_models = set(
        _normalized_unique_strings(
            [configured_prefilter, *fallback_prefilter]
        )
    )
    shadow_main_models = _normalized_unique_strings(
        evidence.get("shadow_main_model_ids")
    )
    shadow_prefilter_models = _normalized_unique_strings(
        evidence.get("shadow_prefilter_model_ids")
    )
    observed_models = _normalized_unique_strings(
        model_identity_value.get("observed_models")
    )
    allowed_observed_models = (
        allowed_main_models | allowed_prefilter_models
    )
    if (
        not candidate_model_id
        or not configured_main
        or candidate_model_id != configured_main
        or candidate_model_id not in shadow_main_models
        or not set(shadow_main_models).issubset(allowed_main_models)
        or not observed_models
        or not set(observed_models).issubset(
            allowed_observed_models
        )
        or candidate_model_id not in observed_models
        or not configured_prefilter
        or not shadow_prefilter_models
        or not set(shadow_prefilter_models).issubset(
            allowed_prefilter_models
        )
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_MODEL_MISMATCH")

    if (
        candidate_contract["prompt_version"]
        != str(evidence.get("shadow_prompt_version") or "")
        or candidate_contract["schema_key"]
        != str(evidence.get("shadow_schema_key") or "")
        or candidate_contract["schema_version"]
        != str(evidence.get("shadow_schema_version") or "")
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_PROMPT_SCHEMA_MISMATCH"
        )
    return blockers


def _valid_clause_context_audit(value: Any) -> bool:
    audit = value if isinstance(value, Mapping) else {}
    context_count = int(audit.get("context_count") or 0)
    source_unit_count = int(audit.get("source_unit_count") or 0)
    covered_unit_count = int(
        audit.get("covered_unit_count") or 0
    )
    return (
        audit.get("mapping_available") is True
        and audit.get("valid") is True
        and context_count > 0
        and source_unit_count > 0
        and covered_unit_count == source_unit_count
        and not audit.get("uncovered_unit_ids")
        and not audit.get("duplicate_assignment_unit_ids")
    )


def _shadow_quality_clause_blockers(
    evidence: Mapping[str, Any],
    extraction_version: str,
) -> list[str]:
    blockers: list[str] = []
    if (
        evidence.get("shadow_baseline_model_mode")
        != "REAL_MODEL"
        or evidence.get("shadow_baseline_quality_mode")
        != "REAL_MODEL"
        or evidence.get("shadow_model_mode") != "REAL_MODEL"
        or evidence.get("shadow_quality_mode") != "REAL_MODEL"
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_NOT_REAL_MODEL")
    if evidence.get("shadow_coverage_complete") is not True:
        blockers.append("COMPLETE_CONTEXT_SHADOW_COVERAGE_INCOMPLETE")
    if not _HEX_64.fullmatch(
        str(evidence.get("shadow_source_snapshot_sha256") or "")
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_SOURCE_SNAPSHOT_INVALID"
        )
    observed_categories = {
        str(value)
        for value in evidence.get("shadow_coverage_categories") or ()
        if str(value).strip()
    }
    if not set(SHADOW_COVERAGE_CATEGORIES).issubset(
        observed_categories
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_CATEGORIES_INCOMPLETE")
    if (
        evidence.get("shadow_baseline_status") != "REVIEW_READY"
        or evidence.get("shadow_batch_status") != "REVIEW_READY"
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_BATCH_NOT_READY")
    if not _valid_clause_context_audit(
        evidence.get("shadow_clause_context_audit")
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_CONTEXT_AUDIT_INVALID")
    if (
        extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        and not _valid_clause_context_audit(
            evidence.get("shadow_baseline_clause_context_audit")
        )
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_BASELINE_AUDIT_INVALID"
        )
    shadow_failure_count = evidence.get("shadow_failure_count")
    if (
        isinstance(shadow_failure_count, bool)
        or not isinstance(shadow_failure_count, int)
        or shadow_failure_count != 0
    ):
        blockers.append("COMPLETE_CONTEXT_SHADOW_EXTRACTION_FAILED")
    critical_count = evidence.get("shadow_critical_diff_count")
    if (
        isinstance(critical_count, bool)
        or not isinstance(critical_count, int)
        or critical_count < 0
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_DIFF_COUNT_INVALID"
        )
        critical_count = -1
    raw_dispositions = list(
        evidence.get("critical_diff_dispositions") or ()
    )
    dispositions = [
        item for item in raw_dispositions if isinstance(item, Mapping)
    ]
    disposition_ids = {
        str(item.get("diff_id") or "")
        for item in dispositions
        if str(item.get("diff_id") or "")
        and str(item.get("decision") or "").upper()
        in {"ACCEPTED", "RESOLVED"}
    }
    if (
        critical_count < 0
        or len(raw_dispositions) != critical_count
        or len(dispositions) != critical_count
        or len(disposition_ids) != critical_count
    ):
        blockers.append(
            "COMPLETE_CONTEXT_SHADOW_DIFFS_UNREVIEWED"
        )
    return blockers


def _complete_clause_context_activation_blockers(
    evidence: Mapping[str, Any],
    extraction_version: str,
) -> list[str]:
    blockers: list[str] = []
    eval_blockers, dataset_input_limit = (
        _eval_dataset_clause_blockers(evidence, extraction_version)
    )
    blockers.extend(eval_blockers)
    (
        candidate_blockers,
        candidate_input_limit,
        candidate_contract,
    ) = _candidate_policy_clause_blockers(
        evidence,
        extraction_version,
    )
    blockers.extend(candidate_blockers)

    shadow_input_limit: int | None = None
    try:
        shadow_input_limit = _explicit_clause_context_input_limit(
            evidence.get("shadow_clause_context_max_input_chars")
        )
    except ValueError:
        blockers.append(
            "COMPLETE_CONTEXT_POLICY_INPUT_LIMIT_MISMATCH"
        )
    if (
        dataset_input_limit is not None
        and candidate_input_limit is not None
        and shadow_input_limit is not None
        and len(
            {
                dataset_input_limit,
                candidate_input_limit,
                shadow_input_limit,
            }
        )
        != 1
    ):
        blockers.append(
            "COMPLETE_CONTEXT_POLICY_INPUT_LIMIT_MISMATCH"
        )

    blockers.extend(
        _shadow_identity_clause_blockers(
            evidence,
            extraction_version,
        )
    )
    blockers.extend(
        _shadow_model_evidence_blockers(
            evidence,
            candidate_contract,
        )
    )
    blockers.extend(
        _shadow_quality_clause_blockers(
            evidence,
            extraction_version,
        )
    )
    return blockers


def evaluate_activation(
    *,
    mode: str,
    evidence: Mapping[str, Any],
    extraction_version: str = "",
) -> dict[str, Any]:
    normalized_mode = str(mode or "").strip().upper()
    if normalized_mode not in ROLLOUT_MODES:
        raise ValueError(
            "UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:"
            f"{normalized_mode}"
        )
    blockers = []
    if normalized_mode != "LEGACY":
        if evidence.get("evidence_source") != "PERSISTED_ATTESTATION":
            blockers.append("ACTIVATION_EVIDENCE_NOT_PERSISTED")
        if evidence.get("eval_gate_status") not in (None, "PASS"):
            blockers.append("EVAL_GATE_NOT_PASSED")
        if evidence.get("dataset_owner_status") != "SIGNED_OFF":
            blockers.append("GOLDEN_SET_NOT_SIGNED")
        if evidence.get("quality_mode") != "REAL_MODEL":
            blockers.append("QUALITY_EVIDENCE_NOT_REAL_MODEL")
        if evidence.get("authoritative_quality") is not True:
            blockers.append("QUALITY_EVIDENCE_NOT_AUTHORITATIVE")
        model_identity = evidence.get("model_identity")
        if not isinstance(model_identity, Mapping) or not model_identity:
            blockers.append("REAL_MODEL_IDENTITY_MISSING")
        partition_counts = evidence.get("partition_case_counts")
        if (
            not isinstance(partition_counts, Mapping)
            or int(partition_counts.get("DEBUG") or 0) <= 0
            or int(partition_counts.get("HOLDOUT") or 0) <= 0
        ):
            blockers.append("PARTITION_COVERAGE_INCOMPLETE")
        if float(evidence.get("high_risk_recall") or 0) < 1.0:
            blockers.append("HIGH_RISK_RECALL_INCOMPLETE")
        if int(evidence.get("unsafe_scope_expansion_count") or 0) != 0:
            blockers.append("UNSAFE_SCOPE_EXPANSION")
        if int(evidence.get("unlocatable_evidence_count") or 0) != 0:
            blockers.append("UNLOCATABLE_EVIDENCE")
        if int(evidence.get("unresolved_unit_count") or 0) != 0:
            blockers.append("UNRESOLVED_UNITS")
        if evidence.get("critical_failed_case_ids"):
            blockers.append("CRITICAL_GOLDEN_CASE_FAILED")
        if evidence.get("shadow_review_status") != "PASS":
            blockers.append("SHADOW_REVIEW_NOT_PASSED")
        if not str(evidence.get("shadow_batch_id") or "").strip():
            blockers.append("SHADOW_BATCH_MISSING")
        unresolved_dispositions = [
            item
            for item in evidence.get("critical_diff_dispositions") or ()
            if str(item.get("decision") or "").upper()
            not in {"ACCEPTED", "RESOLVED"}
        ]
        if unresolved_dispositions:
            blockers.append("CRITICAL_SHADOW_DIFF_UNRESOLVED")
        if evidence.get("rollback_drill_status") != "PASS":
            blockers.append("ROLLBACK_DRILL_NOT_PASSED")
        if (
            normalized_mode == "SOURCE_UNIT"
            and str(extraction_version or "").strip()
            in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
        ):
            blockers.extend(
                _complete_clause_context_activation_blockers(
                    evidence,
                    str(extraction_version).strip(),
                )
            )
    return {
        "status": "PASS" if not blockers else "BLOCKED",
        "blockers": sorted(set(blockers)),
        "mode": normalized_mode,
        "new_batches": new_batch_versions(normalized_mode),
    }


def select_active_policy(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if not rows:
        raise ValueError("CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING")
    if len(rows) != 1:
        raise ValueError("CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_AMBIGUOUS")
    return dict(rows[0])


@dataclass(frozen=True)
class NewBatchSelection:
    policy_version: str
    mode: str
    extraction_version: str
    shadow_extraction_version: str
    prompt_version: str = ""
    schema_version: str = ""
    unitization_version: str = ""
    hard_cue_inventory_version: str = ""
    model_id: str = ""
    extraction_skill_sha256: str = "0" * 64
    rollout_role: str = "CONTROL"
    batch_concurrency: int = 1
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    )
    prefilter_mode: str = PREFILTER_MODE_DISABLED
    prefilter_prompt_version: str = ""
    prefilter_schema_version: str = ""
    prefilter_route_version: str = ""
    prefilter_attestation_id: str = ""
    prefilter_max_units_per_request: int = 12
    prefilter_repack_enabled: bool = False


def select_new_batch_version(
    policy: Mapping[str, Any],
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection:
    version = str(policy.get("policy_version") or "")
    if (
        requested_policy_version
        and version != requested_policy_version
    ):
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISMATCH:"
            f"{requested_policy_version}:{version}"
        )
    mode = str(policy.get("mode") or "")
    fallback = new_batch_versions(mode)
    recorded_extraction_version = str(
        policy.get("extraction_version") or ""
    ).strip()
    extraction_version = recorded_extraction_version or fallback["formal"]
    if mode.strip().upper() == "LEGACY":
        extraction_version = fallback["formal"]
    shadow_extraction_version = fallback["shadow"]
    if shadow_extraction_version and recorded_extraction_version:
        shadow_extraction_version = recorded_extraction_version
    prefilter_mode = validate_prefilter_mode(
        policy.get("prefilter_mode", PREFILTER_MODE_DISABLED)
    )
    prefilter_prompt_version = str(
        policy.get("prefilter_prompt_version") or ""
    )
    prefilter_schema_version = str(
        policy.get("prefilter_schema_version") or ""
    )
    prefilter_route_version = str(
        policy.get("prefilter_route_version") or ""
    )
    prefilter_attestation_id = str(
        policy.get("prefilter_attestation_id") or ""
    )
    raw_prefilter_max_units = policy.get(
        "prefilter_max_units_per_request",
        12,
    )
    prefilter_max_units_per_request = int(
        12
        if raw_prefilter_max_units in (None, "")
        else raw_prefilter_max_units
    )
    if not 1 <= prefilter_max_units_per_request <= 64:
        raise ValueError(
            "CHARTER_RULE_PREFILTER_MAX_UNITS_INVALID"
        )
    clause_context_max_input_chars = (
        normalize_clause_context_max_input_chars(
            policy.get(
                "clause_context_max_input_chars",
                CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
            ),
            error_code=(
                "CHARTER_RULE_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
            ),
        )
    )
    prefilter_repack_enabled = bool(
        policy.get("prefilter_repack_enabled", False)
    )
    if prefilter_mode != PREFILTER_MODE_DISABLED and not (
        prefilter_prompt_version
        and prefilter_schema_version
        and prefilter_route_version
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_VERSION_MISSING"
        )
    return NewBatchSelection(
        policy_version=version,
        mode=mode,
        extraction_version=extraction_version,
        shadow_extraction_version=shadow_extraction_version,
        prompt_version=str(policy.get("prompt_version") or ""),
        schema_version=str(policy.get("schema_version") or ""),
        unitization_version=str(
            policy.get("unitization_version") or ""
        ),
        hard_cue_inventory_version=str(
            policy.get("hard_cue_inventory_version") or ""
        ),
        model_id=str(policy.get("model_id") or ""),
        extraction_skill_sha256=str(
            policy.get("extraction_skill_sha256") or "0" * 64
        ),
        batch_concurrency=validate_batch_concurrency(
            policy.get("batch_concurrency", 1)
        ),
        clause_context_max_input_chars=(
            clause_context_max_input_chars
        ),
        prefilter_mode=prefilter_mode,
        prefilter_prompt_version=prefilter_prompt_version,
        prefilter_schema_version=prefilter_schema_version,
        prefilter_route_version=prefilter_route_version,
        prefilter_attestation_id=(
            prefilter_attestation_id
            if prefilter_mode == PREFILTER_MODE_ENABLED
            else ""
        ),
        prefilter_max_units_per_request=(
            prefilter_max_units_per_request
        ),
        prefilter_repack_enabled=prefilter_repack_enabled,
    )


def load_active_policy(conn) -> dict[str, Any]:
    policy = load_active_policy_row(conn)
    if policy is None:
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING"
        )
    return policy


def load_persisted_activation_evidence(
    conn,
    *,
    eval_run_identity: Mapping[str, Any],
    shadow_batch_id: str,
    shadow_review_sha256: str,
) -> dict[str, Any]:
    eval_attestation_id = str(
        eval_run_identity.get("eval_attestation_id") or ""
    )
    if not eval_attestation_id:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_ID_REQUIRED")
    eval_row = conn.execute(
        """
        SELECT eval_attestation_id, report_sha256, dataset_version,
               dataset_sha256, owner_status, gate_status, report
        FROM charter_rule_extraction_eval_attestation
        WHERE eval_attestation_id = %s
        """,
        (eval_attestation_id,),
    ).fetchone()
    if eval_row is None:
        raise ValueError("CHARTER_RULE_EVAL_ATTESTATION_NOT_FOUND")
    shadow_row = conn.execute(
        """
        SELECT shadow_review_id, batch_id::text, report_sha256,
               diff_sha256, source_snapshot_sha256, model_mode,
               real_batch, review_status,
               critical_diff_dispositions, report
        FROM charter_rule_extraction_shadow_attestation
        WHERE batch_id = %s::uuid AND report_sha256 = %s
        """,
        (shadow_batch_id, shadow_review_sha256),
    ).fetchone()
    if shadow_row is None:
        raise ValueError("CHARTER_RULE_SHADOW_ATTESTATION_NOT_FOUND")
    return {
        **verify_persisted_eval_attestation(
            dict(eval_row),
            eval_run_identity,
        ),
        **verify_persisted_shadow_attestation(
            dict(shadow_row),
            shadow_batch_id=shadow_batch_id,
            shadow_review_sha256=shadow_review_sha256,
        ),
    }


def resolve_worker_policy(
    conn,
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection:
    policy = load_active_policy(conn)
    return select_new_batch_version(
        policy,
        requested_policy_version=requested_policy_version,
    )


def resolve_optional_worker_policy(
    conn,
    *,
    requested_policy_version: str = "",
) -> NewBatchSelection | None:
    if requested_policy_version:
        return resolve_worker_policy(
            conn,
            requested_policy_version=requested_policy_version,
        )
    try:
        policy = load_active_policy(conn)
    except ValueError as exc:
        if str(exc) != "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING":
            raise
        return None
    return select_new_batch_version(policy)


def _policy_payload(
    *,
    policy_version: str,
    mode: str,
    extraction_version: str,
    activated_by: str,
    predecessor_policy_version: str,
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str,
    shadow_review_sha256: str,
    prompt_version: str = "v1",
    schema_version: str = "v1",
    unitization_version: str = UNITIZATION_VERSION,
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION,
    batch_concurrency: int = 1,
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    ),
    model_id: str = "",
    extraction_skill_sha256: str = "0" * 64,
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
    prefilter_max_units_per_request: int = 12,
    prefilter_repack_enabled: bool = False,
) -> dict[str, Any]:
    if mode not in ROLLOUT_MODES:
        raise ValueError(
            f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_ROLLOUT_MODE:{mode}"
        )
    if not policy_version.strip() or not activated_by.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_IDENTITY_MISSING")
    validated_concurrency = validate_batch_concurrency(
        batch_concurrency
    )
    normalized_prefilter_mode = validate_prefilter_mode(
        prefilter_mode
    )
    if not 1 <= prefilter_max_units_per_request <= 64:
        raise ValueError(
            "CHARTER_RULE_PREFILTER_MAX_UNITS_INVALID"
        )
    normalized_clause_context_max_input_chars = (
        normalize_clause_context_max_input_chars(
            clause_context_max_input_chars,
            error_code=(
                "CHARTER_RULE_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
            ),
        )
    )
    if normalized_prefilter_mode != PREFILTER_MODE_DISABLED and not (
        prefilter_prompt_version
        and prefilter_schema_version
        and prefilter_route_version
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_POLICY_VERSION_MISSING"
        )
    if (
        normalized_prefilter_mode == PREFILTER_MODE_ENABLED
        and not prefilter_attestation_id.strip()
    ):
        raise ValueError(
            "CHARTER_RULE_PREFILTER_ATTESTATION_ID_MISSING"
        )
    return {
        "policy_version": policy_version,
        "mode": mode,
        "extraction_version": extraction_version,
        "prompt_version": prompt_version,
        "schema_version": schema_version,
        "unitization_version": unitization_version,
        "hard_cue_inventory_version": hard_cue_inventory_version,
        "batch_concurrency": validated_concurrency,
        "clause_context_max_input_chars": (
            normalized_clause_context_max_input_chars
        ),
        "model_id": model_id,
        "extraction_skill_sha256": extraction_skill_sha256,
        "prefilter_mode": normalized_prefilter_mode,
        "prefilter_prompt_version": prefilter_prompt_version,
        "prefilter_schema_version": prefilter_schema_version,
        "prefilter_route_version": prefilter_route_version,
        "prefilter_attestation_id": (
            prefilter_attestation_id.strip()
            if normalized_prefilter_mode == PREFILTER_MODE_ENABLED
            else None
        ),
        "prefilter_max_units_per_request": int(
            prefilter_max_units_per_request
        ),
        "prefilter_repack_enabled": bool(
            prefilter_repack_enabled
        ),
        "activated_by": activated_by,
        "eval_run_identity": dict(eval_run_identity),
        "eval_dataset_version": eval_dataset_version,
        "eval_dataset_sha256": eval_dataset_sha256,
        "shadow_batch_id": shadow_batch_id or None,
        "shadow_review_sha256": shadow_review_sha256 or "0" * 64,
        "predecessor_policy_version": (
            predecessor_policy_version or None
        ),
        "status": "ACTIVE",
    }


def _validate_complete_clause_context_policy_request(
    *,
    mode: str,
    extraction_version: str,
    prompt_version: str,
    schema_version: str,
    unitization_version: str,
    hard_cue_inventory_version: str,
    model_id: str,
    extraction_skill_sha256: str,
    prefilter_mode: str,
    prefilter_prompt_version: str,
    prefilter_schema_version: str,
    prefilter_route_version: str,
    prefilter_attestation_id: str,
) -> None:
    if (
        mode != "SOURCE_UNIT"
        or extraction_version
        not in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
    ):
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_POLICY_VERSION_INVALID"
        )
    if (
        prompt_version
        != clause_context_prompt_version_for(extraction_version)
        or schema_version != CLAUSE_CONTEXT_SCHEMA_VERSION
        or unitization_version != UNITIZATION_VERSION
        or hard_cue_inventory_version
        != HARD_CUE_INVENTORY_VERSION
    ):
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_POLICY_CONTRACT_INVALID"
        )
    if not str(model_id or "").strip():
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_MODEL_ID_MISSING"
        )
    if (
        extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6
        and not _valid_extraction_skill_sha256(
            extraction_skill_sha256
        )
    ):
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_SKILL_IDENTITY_INVALID"
        )
    if prefilter_mode != PREFILTER_MODE_ENABLED:
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_PREFILTER_NOT_ENABLED"
        )
    if (
        prefilter_prompt_version
        != RULE_PREFILTER_PROMPT_VERSION_V5
        or prefilter_schema_version
        != RULE_PREFILTER_SCHEMA_VERSION_V2
        or prefilter_route_version
        != RULE_PREFILTER_ROUTE_VERSION
    ):
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_PREFILTER_CONTRACT_INVALID"
        )
    if not str(prefilter_attestation_id or "").strip():
        raise ValueError(
            "CHARTER_RULE_COMPLETE_CONTEXT_PREFILTER_PROOF_MISSING"
        )


def _prefilter_gate_evidence(
    *,
    prefilter_mode: str,
    prefilter_prompt_version: str,
    prefilter_schema_version: str,
    prefilter_route_version: str,
    prefilter_attestation_id: str,
    prefilter_activation_status: str,
) -> dict[str, Any]:
    return {
        "policy_prefilter_mode": prefilter_mode,
        "policy_prefilter_prompt_version": (
            prefilter_prompt_version
        ),
        "policy_prefilter_schema_version": (
            prefilter_schema_version
        ),
        "policy_prefilter_route_version": prefilter_route_version,
        "prefilter_attestation_id": prefilter_attestation_id,
        "prefilter_activation_status": (
            prefilter_activation_status
        ),
    }


def _candidate_clause_context_evidence(
    *,
    extraction_version: str,
    prompt_version: str,
    schema_version: str,
    unitization_version: str,
    hard_cue_inventory_version: str,
    clause_context_max_input_chars: int,
    model_id: str,
    extraction_skill_sha256: str,
    prefilter_mode: str,
    prefilter_prompt_version: str,
    prefilter_schema_version: str,
    prefilter_route_version: str,
    prefilter_attestation_id: str,
    config_release_id: str = "",
) -> dict[str, Any]:
    candidate = {
        "candidate_extraction_version": extraction_version,
        "candidate_prompt_version": prompt_version,
        "candidate_schema_key": (
            CLAUSE_CONTEXT_SCHEMA_KEY
            if extraction_version
            in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
            else ""
        ),
        "candidate_schema_version": schema_version,
        "candidate_clause_context_grouping_version": (
            clause_context_grouping_version_for(extraction_version)
            if extraction_version
            in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
            else ""
        ),
        "candidate_unitization_version": unitization_version,
        "candidate_hard_cue_inventory_version": (
            hard_cue_inventory_version
        ),
        "candidate_clause_context_max_input_chars": int(
            clause_context_max_input_chars
        ),
        "candidate_model_id": str(model_id or "").strip(),
        "candidate_extraction_skill_sha256": str(
            extraction_skill_sha256 or ""
        ).strip(),
        "candidate_prefilter_mode": prefilter_mode,
        "candidate_prefilter_prompt_version": (
            prefilter_prompt_version
        ),
        "candidate_prefilter_schema_version": (
            prefilter_schema_version
        ),
        "candidate_prefilter_route_version": (
            prefilter_route_version
        ),
        "candidate_prefilter_attestation_id": (
            prefilter_attestation_id
        ),
    }
    if str(config_release_id or "").strip():
        candidate["candidate_config_release_id"] = str(
            config_release_id
        ).strip()
    return candidate


def _prepare_activation_policy_context(
    dsn: str,
    *,
    mode: str,
    extraction_version: str = "",
    evidence: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
    prompt_version: str = "v1",
    schema_version: str = "v1",
    unitization_version: str = UNITIZATION_VERSION,
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION,
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    ),
    model_id: str = "",
    extraction_skill_sha256: str = "0" * 64,
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
) -> dict[str, Any]:
    normalized_mode = str(mode or "").strip().upper()
    normalized_prefilter_mode = validate_prefilter_mode(
        prefilter_mode
    )
    normalized_clause_context_max_input_chars = (
        normalize_clause_context_max_input_chars(
            clause_context_max_input_chars,
            error_code=(
                "CHARTER_RULE_CLAUSE_CONTEXT_MAX_INPUT_INVALID"
            ),
        )
    )
    requested_extraction_version = str(
        extraction_version or ""
    ).strip()
    resolved_extraction_version = (
        requested_extraction_version
        or new_batch_versions(normalized_mode)["formal"]
    )
    if normalized_mode == "SOURCE_UNIT":
        if (
            resolved_extraction_version
            not in SOURCE_UNIT_ACTIVATION_EXTRACTION_VERSIONS
        ):
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_EXTRACTION_VERSION_INVALID"
            )
    elif requested_extraction_version:
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_EXTRACTION_VERSION_NOT_APPLICABLE"
        )
    is_complete_clause_context = (
        normalized_mode == "SOURCE_UNIT"
        and resolved_extraction_version
        in COMPLETE_CLAUSE_CONTEXT_EXTRACTION_VERSIONS
    )
    if is_complete_clause_context:
        _validate_complete_clause_context_policy_request(
            mode=normalized_mode,
            extraction_version=resolved_extraction_version,
            prompt_version=prompt_version,
            schema_version=schema_version,
            unitization_version=unitization_version,
            hard_cue_inventory_version=hard_cue_inventory_version,
            model_id=model_id,
            extraction_skill_sha256=extraction_skill_sha256,
            prefilter_mode=normalized_prefilter_mode,
            prefilter_prompt_version=prefilter_prompt_version,
            prefilter_schema_version=prefilter_schema_version,
            prefilter_route_version=prefilter_route_version,
            prefilter_attestation_id=prefilter_attestation_id,
        )
    prefilter_activation_status = "NOT_REQUIRED"
    if normalized_prefilter_mode == PREFILTER_MODE_ENABLED:
        validation_kwargs: dict[str, Any] = {}
        if is_complete_clause_context:
            validation_kwargs[
                "hard_cue_inventory_version"
            ] = hard_cue_inventory_version
            validation_kwargs["extraction_version"] = (
                resolved_extraction_version
            )
        gate = validate_prefilter_policy_activation(
            dsn,
            prefilter_mode=normalized_prefilter_mode,
            attestation_id=prefilter_attestation_id,
            prompt_version=prefilter_prompt_version,
            schema_version=prefilter_schema_version,
            route_version=prefilter_route_version,
            **validation_kwargs,
        )
        if gate["status"] != "PASS":
            raise ValueError(
                "CHARTER_RULE_PREFILTER_ACTIVATION_BLOCKED:"
                + ",".join(gate["blockers"])
            )
        prefilter_activation_status = str(gate["status"])
    candidate_evidence = _candidate_clause_context_evidence(
        extraction_version=resolved_extraction_version,
        prompt_version=prompt_version,
        schema_version=schema_version,
        unitization_version=unitization_version,
        hard_cue_inventory_version=hard_cue_inventory_version,
        clause_context_max_input_chars=(
            normalized_clause_context_max_input_chars
        ),
        model_id=model_id,
        extraction_skill_sha256=extraction_skill_sha256,
        prefilter_mode=normalized_prefilter_mode,
        prefilter_prompt_version=prefilter_prompt_version,
        prefilter_schema_version=prefilter_schema_version,
        prefilter_route_version=prefilter_route_version,
        prefilter_attestation_id=prefilter_attestation_id,
        config_release_id=str(
            eval_run_identity.get("config_release_id") or ""
        ),
    )
    candidate_evidence.update(
        _prefilter_gate_evidence(
            prefilter_mode=normalized_prefilter_mode,
            prefilter_prompt_version=prefilter_prompt_version,
            prefilter_schema_version=prefilter_schema_version,
            prefilter_route_version=prefilter_route_version,
            prefilter_attestation_id=prefilter_attestation_id,
            prefilter_activation_status=(
                prefilter_activation_status
            ),
        )
    )
    activation_evidence = {
        **dict(evidence),
        **candidate_evidence,
    }
    decision = evaluate_activation(
        mode=mode,
        evidence=activation_evidence,
        extraction_version=resolved_extraction_version,
    )
    if normalized_mode == "LEGACY" and decision["status"] != "PASS":
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED:"
            + ",".join(decision["blockers"])
        )
    return {
        "normalized_mode": normalized_mode,
        "normalized_prefilter_mode": normalized_prefilter_mode,
        "resolved_extraction_version": resolved_extraction_version,
        "candidate_evidence": candidate_evidence,
    }


def _verify_persisted_activation(
    conn,
    *,
    mode: str,
    extraction_version: str,
    candidate_evidence: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str,
    shadow_review_sha256: str,
) -> None:
    if extraction_version == SOURCE_UNIT_EXTRACTION_VERSION_V6:
        expected_skill_sha256 = str(
            candidate_evidence.get(
                "candidate_extraction_skill_sha256"
            )
            or ""
        ).strip()
        skill_rows = conn.execute(
            """
            SELECT content_sha256
            FROM rule_extraction_skill_version
            WHERE status = 'PUBLISHED'
            """
        ).fetchall()
        published_skill_hashes = [
            str(row.get("content_sha256") or "").strip()
            for row in skill_rows
        ]
        if (
            len(published_skill_hashes) != 1
            or published_skill_hashes[0] != expected_skill_sha256
        ):
            raise ValueError(
                "CHARTER_RULE_COMPLETE_CONTEXT_SKILL_IDENTITY_MISMATCH"
            )
    persisted_evidence = load_persisted_activation_evidence(
        conn,
        eval_run_identity=eval_run_identity,
        shadow_batch_id=shadow_batch_id,
        shadow_review_sha256=shadow_review_sha256,
    )
    combined_evidence = {
        **persisted_evidence,
        **dict(candidate_evidence),
    }
    if (
        combined_evidence["dataset_version"]
        != eval_dataset_version
        or combined_evidence["dataset_sha256"]
        != eval_dataset_sha256
    ):
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_DATASET_IDENTITY_MISMATCH"
        )
    decision = evaluate_activation(
        mode=mode,
        evidence=combined_evidence,
        extraction_version=extraction_version,
    )
    if decision["status"] != "PASS":
        raise ValueError(
            "CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED:"
            + ",".join(decision["blockers"])
        )


def _insert_activated_policy(
    conn,
    *,
    policy_version: str,
    mode: str,
    extraction_version: str,
    activated_by: str,
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str,
    shadow_review_sha256: str,
    prompt_version: str,
    schema_version: str,
    unitization_version: str,
    hard_cue_inventory_version: str,
    batch_concurrency: int,
    clause_context_max_input_chars: int,
    model_id: str,
    extraction_skill_sha256: str,
    prefilter_mode: str,
    prefilter_prompt_version: str,
    prefilter_schema_version: str,
    prefilter_route_version: str,
    prefilter_attestation_id: str,
    prefilter_max_units_per_request: int,
    prefilter_repack_enabled: bool,
) -> dict[str, Any]:
    current = load_active_policy_row(conn, for_update=True)
    predecessor = str(current["policy_version"]) if current else ""
    if current:
        supersede_active_policy(conn, predecessor)
    payload = _policy_payload(
        policy_version=policy_version,
        mode=mode,
        extraction_version=extraction_version,
        activated_by=activated_by,
        predecessor_policy_version=predecessor,
        eval_run_identity=eval_run_identity,
        eval_dataset_version=eval_dataset_version,
        eval_dataset_sha256=eval_dataset_sha256,
        shadow_batch_id=shadow_batch_id,
        shadow_review_sha256=shadow_review_sha256,
        prompt_version=prompt_version,
        schema_version=schema_version,
        unitization_version=unitization_version,
        hard_cue_inventory_version=hard_cue_inventory_version,
        batch_concurrency=batch_concurrency,
        clause_context_max_input_chars=clause_context_max_input_chars,
        model_id=model_id,
        extraction_skill_sha256=extraction_skill_sha256,
        prefilter_mode=prefilter_mode,
        prefilter_prompt_version=prefilter_prompt_version,
        prefilter_schema_version=prefilter_schema_version,
        prefilter_route_version=prefilter_route_version,
        prefilter_attestation_id=prefilter_attestation_id,
        prefilter_max_units_per_request=(
            prefilter_max_units_per_request
        ),
        prefilter_repack_enabled=prefilter_repack_enabled,
    )
    insert_policy_row(conn, payload)
    conn.commit()
    return payload


def activate_rollout_policy(
    dsn: str,
    *,
    policy_version: str,
    mode: str,
    extraction_version: str = "",
    activated_by: str,
    evidence: Mapping[str, Any],
    eval_run_identity: Mapping[str, Any],
    eval_dataset_version: str,
    eval_dataset_sha256: str,
    shadow_batch_id: str = "",
    shadow_review_sha256: str = "",
    prompt_version: str = "v1",
    schema_version: str = "v1",
    unitization_version: str = UNITIZATION_VERSION,
    hard_cue_inventory_version: str = HARD_CUE_INVENTORY_VERSION,
    batch_concurrency: int = 1,
    clause_context_max_input_chars: int = (
        CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
    ),
    model_id: str = "",
    extraction_skill_sha256: str = "0" * 64,
    prefilter_mode: str = PREFILTER_MODE_DISABLED,
    prefilter_prompt_version: str = "",
    prefilter_schema_version: str = "",
    prefilter_route_version: str = "",
    prefilter_attestation_id: str = "",
    prefilter_max_units_per_request: int = 12,
    prefilter_repack_enabled: bool = False,
) -> dict[str, Any]:
    context = _prepare_activation_policy_context(
        dsn,
        mode=mode,
        extraction_version=extraction_version,
        evidence=evidence,
        eval_run_identity=eval_run_identity,
        prompt_version=prompt_version,
        schema_version=schema_version,
        unitization_version=unitization_version,
        hard_cue_inventory_version=hard_cue_inventory_version,
        clause_context_max_input_chars=(
            clause_context_max_input_chars
        ),
        model_id=model_id,
        extraction_skill_sha256=extraction_skill_sha256,
        prefilter_mode=prefilter_mode,
        prefilter_prompt_version=prefilter_prompt_version,
        prefilter_schema_version=prefilter_schema_version,
        prefilter_route_version=prefilter_route_version,
        prefilter_attestation_id=prefilter_attestation_id,
    )
    normalized_mode = str(context["normalized_mode"])
    resolved_extraction_version = str(
        context["resolved_extraction_version"]
    )
    candidate_evidence = dict(context["candidate_evidence"])
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        if normalized_mode != "LEGACY":
            _verify_persisted_activation(
                conn,
                mode=mode,
                extraction_version=resolved_extraction_version,
                candidate_evidence=candidate_evidence,
                eval_run_identity=eval_run_identity,
                eval_dataset_version=eval_dataset_version,
                eval_dataset_sha256=eval_dataset_sha256,
                shadow_batch_id=shadow_batch_id,
                shadow_review_sha256=shadow_review_sha256,
            )
        return _insert_activated_policy(
            conn,
            policy_version=policy_version,
            mode=mode,
            extraction_version=resolved_extraction_version,
            activated_by=activated_by,
            eval_run_identity=eval_run_identity,
            eval_dataset_version=eval_dataset_version,
            eval_dataset_sha256=eval_dataset_sha256,
            shadow_batch_id=shadow_batch_id,
            shadow_review_sha256=shadow_review_sha256,
            prompt_version=prompt_version,
            schema_version=schema_version,
            unitization_version=unitization_version,
            hard_cue_inventory_version=hard_cue_inventory_version,
            batch_concurrency=batch_concurrency,
            clause_context_max_input_chars=(
                clause_context_max_input_chars
            ),
            model_id=model_id,
            extraction_skill_sha256=extraction_skill_sha256,
            prefilter_mode=prefilter_mode,
            prefilter_prompt_version=prefilter_prompt_version,
            prefilter_schema_version=prefilter_schema_version,
            prefilter_route_version=prefilter_route_version,
            prefilter_attestation_id=prefilter_attestation_id,
            prefilter_max_units_per_request=(
                prefilter_max_units_per_request
            ),
            prefilter_repack_enabled=prefilter_repack_enabled,
        )


def rollback_policy(
    *,
    previous_policy_version: str,
    policy_version: str,
    activated_by: str,
    reason: str,
) -> dict[str, Any]:
    if not reason.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_ROLLBACK_REASON_REQUIRED")
    return _policy_payload(
        policy_version=policy_version,
        mode="LEGACY",
        extraction_version="legacy-v1",
        activated_by=activated_by,
        predecessor_policy_version=previous_policy_version,
        eval_run_identity={
            "kind": "ROLLBACK",
            "reason": reason,
        },
        eval_dataset_version="rollback",
        eval_dataset_sha256="0" * 64,
        shadow_batch_id="",
        shadow_review_sha256="",
    )


def rollback_to_source_unit_v4_policy(
    *,
    previous_policy_version: str,
    policy_version: str,
    activated_by: str,
    reason: str,
    source_policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if not reason.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_ROLLBACK_REASON_REQUIRED")
    overrides: dict[str, Any] = {}
    if source_policy is not None:
        source = dict(source_policy)
        if (
            str(source.get("mode") or "") != "SOURCE_UNIT"
            or str(source.get("extraction_version") or "")
            != SOURCE_UNIT_V4_ROLLBACK_EXTRACTION_VERSION
        ):
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_V4_ROLLBACK_SOURCE_INVALID"
            )
        for key in (
            "prompt_version",
            "schema_version",
            "unitization_version",
            "hard_cue_inventory_version",
            "batch_concurrency",
            "clause_context_max_input_chars",
            "model_id",
            "extraction_skill_sha256",
            "prefilter_mode",
            "prefilter_prompt_version",
            "prefilter_schema_version",
            "prefilter_route_version",
            "prefilter_attestation_id",
            "prefilter_max_units_per_request",
            "prefilter_repack_enabled",
        ):
            if key in source:
                overrides[key] = source[key]
    else:
        overrides.update(
            {
                "prompt_version": (
                    SOURCE_UNIT_V4_PROMPT_VERSION
                ),
                "schema_version": "v1",
                "unitization_version": UNITIZATION_VERSION,
                "hard_cue_inventory_version": (
                    HARD_CUE_INVENTORY_VERSION
                ),
                "batch_concurrency": 1,
                "clause_context_max_input_chars": (
                    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
                ),
                "model_id": "",
                "extraction_skill_sha256": "0" * 64,
                "prefilter_mode": PREFILTER_MODE_DISABLED,
                "prefilter_prompt_version": "",
                "prefilter_schema_version": "",
                "prefilter_route_version": "",
                "prefilter_attestation_id": "",
                "prefilter_max_units_per_request": 12,
                "prefilter_repack_enabled": False,
            }
        )
    return _policy_payload(
        policy_version=policy_version,
        mode="SOURCE_UNIT",
        extraction_version=(
            SOURCE_UNIT_V4_ROLLBACK_EXTRACTION_VERSION
        ),
        activated_by=activated_by,
        predecessor_policy_version=previous_policy_version,
        eval_run_identity={
            "kind": "ROLLBACK_TO_SOURCE_UNIT_V4",
            "reason": reason,
            "target_extraction_version": (
                SOURCE_UNIT_V4_ROLLBACK_EXTRACTION_VERSION
            ),
            "source_policy_version": (
                str(source_policy.get("policy_version") or "")
                if source_policy is not None
                else ""
            ),
        },
        eval_dataset_version="rollback",
        eval_dataset_sha256="0" * 64,
        shadow_batch_id="",
        shadow_review_sha256="",
        **overrides,
    )


def rollback_to_source_unit_v5_policy(
    *,
    previous_policy_version: str,
    policy_version: str,
    activated_by: str,
    reason: str,
    source_policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if not reason.strip():
        raise ValueError("CHARTER_RULE_ROLLOUT_ROLLBACK_REASON_REQUIRED")
    overrides: dict[str, Any] = {}
    if source_policy is not None:
        source = dict(source_policy)
        if (
            str(source.get("mode") or "") != "SOURCE_UNIT"
            or str(source.get("extraction_version") or "")
            != SOURCE_UNIT_V5_ROLLBACK_EXTRACTION_VERSION
        ):
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_V5_ROLLBACK_SOURCE_INVALID"
            )
        for key in (
            "prompt_version",
            "schema_version",
            "unitization_version",
            "hard_cue_inventory_version",
            "batch_concurrency",
            "clause_context_max_input_chars",
            "model_id",
            "extraction_skill_sha256",
            "prefilter_mode",
            "prefilter_prompt_version",
            "prefilter_schema_version",
            "prefilter_route_version",
            "prefilter_attestation_id",
            "prefilter_max_units_per_request",
            "prefilter_repack_enabled",
        ):
            if key in source:
                overrides[key] = source[key]
    else:
        overrides.update(
            {
                "prompt_version": (
                    SOURCE_UNIT_V5_ROLLBACK_PROMPT_VERSION
                ),
                "schema_version": CLAUSE_CONTEXT_SCHEMA_VERSION,
                "unitization_version": UNITIZATION_VERSION,
                "hard_cue_inventory_version": (
                    HARD_CUE_INVENTORY_VERSION
                ),
                "batch_concurrency": 1,
                "clause_context_max_input_chars": (
                    CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT
                ),
                "model_id": "",
                "extraction_skill_sha256": "0" * 64,
                "prefilter_mode": PREFILTER_MODE_DISABLED,
                "prefilter_prompt_version": "",
                "prefilter_schema_version": "",
                "prefilter_route_version": "",
                "prefilter_attestation_id": "",
                "prefilter_max_units_per_request": 12,
                "prefilter_repack_enabled": False,
            }
        )
    return _policy_payload(
        policy_version=policy_version,
        mode="SOURCE_UNIT",
        extraction_version=(
            SOURCE_UNIT_V5_ROLLBACK_EXTRACTION_VERSION
        ),
        activated_by=activated_by,
        predecessor_policy_version=previous_policy_version,
        eval_run_identity={
            "kind": "ROLLBACK_TO_SOURCE_UNIT_V5",
            "reason": reason,
            "target_extraction_version": (
                SOURCE_UNIT_V5_ROLLBACK_EXTRACTION_VERSION
            ),
            "source_policy_version": (
                str(source_policy.get("policy_version") or "")
                if source_policy is not None
                else ""
            ),
        },
        eval_dataset_version="rollback",
        eval_dataset_sha256="0" * 64,
        shadow_batch_id="",
        shadow_review_sha256="",
        **overrides,
    )


def activate_rollback_to_source_unit_v4_policy(
    dsn: str,
    *,
    policy_version: str,
    activated_by: str,
    reason: str,
    source_policy_version: str = "",
) -> dict[str, Any]:
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        current = load_active_policy_row(conn, for_update=True)
        if current is None:
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING"
            )
        source_policy = None
        if str(source_policy_version or "").strip():
            source_policy = load_policy_row(
                conn,
                str(source_policy_version).strip(),
            )
            if source_policy is None:
                raise ValueError(
                    "CHARTER_RULE_ROLLOUT_V4_ROLLBACK_SOURCE_MISSING"
                )
        existing = load_policy_row(conn, policy_version)
        if existing is not None:
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_POLICY_ALREADY_EXISTS"
            )
        payload = rollback_to_source_unit_v4_policy(
            previous_policy_version=str(
                current["policy_version"]
            ),
            policy_version=policy_version,
            activated_by=activated_by,
            reason=reason,
            source_policy=source_policy,
        )
        supersede_active_policy(
            conn,
            str(current["policy_version"]),
        )
        insert_policy_row(conn, payload)
        conn.commit()
        return payload


def activate_rollback_to_source_unit_v5_policy(
    dsn: str,
    *,
    policy_version: str,
    activated_by: str,
    reason: str,
    source_policy_version: str = "",
) -> dict[str, Any]:
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
        autocommit=False,
    ) as conn:
        current = load_active_policy_row(conn, for_update=True)
        if current is None:
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_ACTIVE_POLICY_MISSING"
            )
        source_policy = None
        if str(source_policy_version or "").strip():
            source_policy = load_policy_row(
                conn,
                str(source_policy_version).strip(),
            )
            if source_policy is None:
                raise ValueError(
                    "CHARTER_RULE_ROLLOUT_V5_ROLLBACK_SOURCE_MISSING"
                )
        existing = load_policy_row(conn, policy_version)
        if existing is not None:
            raise ValueError(
                "CHARTER_RULE_ROLLOUT_POLICY_ALREADY_EXISTS"
            )
        payload = rollback_to_source_unit_v5_policy(
            previous_policy_version=str(
                current["policy_version"]
            ),
            policy_version=policy_version,
            activated_by=activated_by,
            reason=reason,
            source_policy=source_policy,
        )
        supersede_active_policy(
            conn,
            str(current["policy_version"]),
        )
        insert_policy_row(conn, payload)
        conn.commit()
        return payload
