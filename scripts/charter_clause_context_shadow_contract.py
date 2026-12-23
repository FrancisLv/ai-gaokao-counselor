"""Shared contract validation for complete-clause context shadow evidence."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from canonical_json import jsonable, sha256_json
from charter_clause_context_contract import (
    BASELINE_EXTRACTION_VERSION_V4,
    BASELINE_PROMPT_VERSION,
    BASELINE_SCHEMA_KEY,
    BASELINE_SCHEMA_VERSION,
    CLAUSE_CONTEXT_PROMPT_VERSION,
    CLAUSE_CONTEXT_SCHEMA_KEY,
    CLAUSE_CONTEXT_SCHEMA_VERSION,
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
    normalize_clause_context_max_input_chars,
)


SHADOW_REPORT_VERSION = "complete-clause-context-shadow-v1"
BASELINE_EXTRACTION_VERSION = BASELINE_EXTRACTION_VERSION_V4
COST_ESTIMATE_METHOD = "llm-ledger-token-price-v1"
SHADOW_COVERAGE_CATEGORIES = (
    "NO_ARTICLE_NUMBER",
    "ARTICLE_NUMBERED",
    "TABLE_OR_ATTACHMENT",
)
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")


def _normalized_model_ids(values: Sequence[Any] | None) -> list[str]:
    return sorted(
        {
            str(value).strip()
            for value in values or ()
            if value is not None and str(value).strip()
        }
    )


def _normalized_input_limit(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return normalize_clause_context_max_input_chars(
            value,
            error_code="SHADOW_INPUT_LIMIT_INVALID",
        )
    except ValueError:
        return None


def shadow_identity_contract_blockers(
    *,
    baseline_version: Any,
    shadow_version: Any,
    baseline_prompt_version: Any,
    shadow_prompt_version: Any,
    baseline_schema_key: Any,
    shadow_schema_key: Any,
    baseline_schema_version: Any,
    shadow_schema_version: Any,
    baseline_main_model_ids: Sequence[Any] | None,
    shadow_main_model_ids: Sequence[Any] | None,
    baseline_prefilter_model_ids: Sequence[Any] | None,
    shadow_prefilter_model_ids: Sequence[Any] | None,
    baseline_config_release_id: Any,
    shadow_config_release_id: Any,
    clause_context_max_input_chars: Any,
    baseline_model_mode: Any,
    shadow_model_mode: Any,
    baseline_quality_mode: Any,
    shadow_quality_mode: Any,
) -> list[str]:
    """Return canonical blockers shared by report, attestation, and rollout."""
    blockers: list[str] = []
    if (
        str(baseline_version or "")
        != BASELINE_EXTRACTION_VERSION_V4
    ):
        blockers.append("BASELINE_VERSION_INVALID")
    if str(shadow_version or "") != SOURCE_UNIT_EXTRACTION_VERSION_V5:
        blockers.append("SHADOW_VERSION_INVALID")
    if (
        str(baseline_prompt_version or "")
        != BASELINE_PROMPT_VERSION
        or str(baseline_schema_key or "") != BASELINE_SCHEMA_KEY
        or str(baseline_schema_version or "")
        != BASELINE_SCHEMA_VERSION
        or str(shadow_prompt_version or "")
        != CLAUSE_CONTEXT_PROMPT_VERSION
        or str(shadow_schema_key or "") != CLAUSE_CONTEXT_SCHEMA_KEY
        or str(shadow_schema_version or "")
        != CLAUSE_CONTEXT_SCHEMA_VERSION
    ):
        blockers.append("PROMPT_SCHEMA_MISMATCH")

    baseline_release = str(baseline_config_release_id or "").strip()
    shadow_release = str(shadow_config_release_id or "").strip()
    if (
        not baseline_release
        or not shadow_release
        or baseline_release != shadow_release
    ):
        blockers.append("CONFIG_RELEASE_MISMATCH")

    baseline_main = _normalized_model_ids(baseline_main_model_ids)
    shadow_main = _normalized_model_ids(shadow_main_model_ids)
    baseline_prefilter = _normalized_model_ids(
        baseline_prefilter_model_ids
    )
    shadow_prefilter = _normalized_model_ids(shadow_prefilter_model_ids)
    if (
        str(baseline_model_mode or "") != "REAL_MODEL"
        or str(shadow_model_mode or "") != "REAL_MODEL"
        or str(baseline_quality_mode or "") != "REAL_MODEL"
        or str(shadow_quality_mode or "") != "REAL_MODEL"
        or not baseline_main
        or not shadow_main
    ):
        blockers.append("MODEL_IDENTITY_MISSING")
    elif baseline_main != shadow_main:
        blockers.append("MODEL_MISMATCH")

    if baseline_prefilter or shadow_prefilter:
        if (
            not baseline_prefilter
            or not shadow_prefilter
            or baseline_prefilter != shadow_prefilter
        ):
            blockers.append("MODEL_MISMATCH")

    if _normalized_input_limit(clause_context_max_input_chars) is None:
        blockers.append("INPUT_LIMIT_INVALID")
    return sorted(set(blockers))


def shadow_report_contract_blockers(
    report: Mapping[str, Any],
    *,
    enforce_quality_gates: bool = True,
) -> list[str]:
    """Validate an unsigned or signed shadow report as an immutable contract."""
    blockers: list[str] = []
    if (
        str(report.get("report_version") or "")
        != SHADOW_REPORT_VERSION
    ):
        blockers.append("SHADOW_REPORT_VERSION_INVALID")
    blockers.extend(
        shadow_identity_contract_blockers(
            baseline_version=report.get("baseline_version"),
            shadow_version=report.get("shadow_version"),
            baseline_prompt_version=report.get(
                "baseline_prompt_version"
            ),
            shadow_prompt_version=report.get(
                "shadow_prompt_version"
            ),
            baseline_schema_key=report.get("baseline_schema_key"),
            shadow_schema_key=report.get("shadow_schema_key"),
            baseline_schema_version=report.get(
                "baseline_schema_version"
            ),
            shadow_schema_version=report.get(
                "shadow_schema_version"
            ),
            baseline_main_model_ids=report.get(
                "baseline_main_model_ids"
            ),
            shadow_main_model_ids=report.get(
                "shadow_main_model_ids"
            ),
            baseline_prefilter_model_ids=report.get(
                "baseline_prefilter_model_ids"
            ),
            shadow_prefilter_model_ids=report.get(
                "shadow_prefilter_model_ids"
            ),
            baseline_config_release_id=report.get(
                "baseline_config_release_id"
            ),
            shadow_config_release_id=report.get(
                "shadow_config_release_id"
            ),
            clause_context_max_input_chars=report.get(
                "shadow_clause_context_max_input_chars"
            ),
            baseline_model_mode=report.get(
                "baseline_model_mode"
            ),
            shadow_model_mode=report.get("model_mode"),
            baseline_quality_mode=report.get(
                "baseline_quality_mode"
            ),
            shadow_quality_mode=report.get("quality_mode"),
        )
    )
    model_blockers = set(blockers)
    if "MODEL_IDENTITY_MISSING" in model_blockers:
        blockers.append("SHADOW_MODEL_NOT_REAL")
    if enforce_quality_gates:
        if (
            bool(report.get("coverage_complete")) is not True
            or not set(SHADOW_COVERAGE_CATEGORIES).issubset(
                {
                    str(value)
                    for value in report.get("coverage_categories") or ()
                    if str(value).strip()
                }
            )
        ):
            blockers.append("SHADOW_COVERAGE_INCOMPLETE")
        if (
            str(report.get("baseline_status") or "")
            != "REVIEW_READY"
            or str(report.get("shadow_status") or "")
            != "REVIEW_READY"
        ):
            blockers.append("SHADOW_BATCH_NOT_REVIEW_READY")
    if not _HEX_64.fullmatch(
        str(report.get("source_snapshot_sha256") or "")
    ):
        blockers.append("SHADOW_SOURCE_SNAPSHOT_INVALID")

    diff_sha256 = str(report.get("diff_sha256") or "")
    if (
        not _HEX_64.fullmatch(diff_sha256)
        or sha256_json(jsonable(report.get("diff") or {}))
        != diff_sha256
    ):
        blockers.append("SHADOW_DIFF_HASH_INVALID")

    if enforce_quality_gates:
        audit = report.get("clause_context_audit")
        if not isinstance(audit, Mapping):
            blockers.append("CLAUSE_CONTEXT_AUDIT_MISSING")
        else:
            if audit.get("mapping_available") is not True:
                blockers.append("CLAUSE_CONTEXT_MAPPING_MISSING")
            source_count = int(audit.get("source_unit_count") or 0)
            context_count = int(audit.get("context_count") or 0)
            covered_count = int(
                audit.get("covered_unit_count") or 0
            )
            if (
                audit.get("valid") is not True
                or source_count <= 0
                or context_count <= 0
                or covered_count != source_count
                or audit.get("uncovered_unit_ids")
                or audit.get("duplicate_assignment_unit_ids")
            ):
                blockers.append(
                    "CLAUSE_CONTEXT_COVERAGE_INVALID"
                )

        metrics = report.get("metrics")
        if isinstance(metrics, Mapping):
            failure_count = metrics.get("failure_count")
            if (
                isinstance(failure_count, bool)
                or not isinstance(failure_count, int)
                or failure_count != 0
            ):
                blockers.append("SHADOW_EXTRACTION_FAILED")
        else:
            blockers.append("SHADOW_METRICS_MISSING")

    raw_diffs = list(report.get("critical_diffs") or ())
    critical_ids = {
        str(item.get("diff_id") or "")
        for item in raw_diffs
        if isinstance(item, Mapping)
    }
    if (
        "" in critical_ids
        or len(critical_ids) != len(raw_diffs)
        or int(report.get("critical_diff_count") or -1)
        != len(critical_ids)
    ):
        blockers.append("SHADOW_DIFF_SET_INVALID")
    blockers.extend(
        _signed_review_blockers(
            report,
            critical_ids=critical_ids,
            require_signed=(
                str(report.get("review_status") or "") == "PASS"
            ),
        )
    )
    return sorted(set(blockers))


def validate_shadow_report_contract(
    report: Mapping[str, Any],
    *,
    require_signed: bool = False,
    enforce_quality_gates: bool = True,
    error_prefix: str = "CHARTER_RULE_SHADOW_REPORT_INVALID",
) -> None:
    blockers = shadow_report_contract_blockers(
        report,
        enforce_quality_gates=enforce_quality_gates,
    )
    if (
        require_signed
        and str(report.get("review_status") or "") != "PASS"
    ):
        blockers.append("SHADOW_REVIEW_NOT_SIGNED")
    blockers = sorted(set(blockers))
    if blockers:
        raise ValueError(
            f"{error_prefix}:{','.join(blockers)}"
        )


def _signed_review_blockers(
    report: Mapping[str, Any],
    *,
    critical_ids: set[str],
    require_signed: bool,
) -> list[str]:
    blockers: list[str] = []
    review_status = str(report.get("review_status") or "")
    signed = review_status == "PASS"
    if require_signed and not signed:
        blockers.append("SHADOW_REVIEW_NOT_SIGNED")
    if not signed:
        if report.get("critical_diff_dispositions"):
            blockers.append("SHADOW_REVIEW_DISPOSITIONS_UNEXPECTED")
        return blockers
    if not str(report.get("reviewed_by") or "").strip():
        blockers.append("SHADOW_REVIEWER_MISSING")
    dispositions = list(
        report.get("critical_diff_dispositions") or ()
    )
    disposition_ids = {
        str(item.get("diff_id") or "")
        for item in dispositions
        if isinstance(item, Mapping)
        and str(item.get("decision") or "").upper()
        in {"ACCEPTED", "RESOLVED"}
    }
    if (
        len(dispositions) != len(critical_ids)
        or disposition_ids != critical_ids
        or any(
            not isinstance(item, Mapping)
            or not str(item.get("note") or "").strip()
            or not str(item.get("reviewed_by") or "").strip()
            for item in dispositions
        )
    ):
        blockers.append("SHADOW_REVIEW_DIFFS_UNREVIEWED")
    return blockers
