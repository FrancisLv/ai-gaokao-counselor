"""Build auditable v4-versus-v5 complete-clause context shadow reports."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from canonical_json import compact_json, jsonable, sha256_json
from charter_clause_context import (
    CLAUSE_CONTEXT_GROUPING_VERSION,
    build_clause_contexts,
)
from charter_clause_context_contract import (
    SOURCE_UNIT_EXTRACTION_VERSION_V5,
)
from charter_rule_source_units import RuleSourceUnit


SHADOW_REPORT_VERSION = "complete-clause-context-shadow-v1"
BASELINE_EXTRACTION_VERSION = "source-unit-v4"
COST_ESTIMATE_METHOD = "observed-llm-ledger-cost-v1"
SHADOW_COVERAGE_CATEGORIES = (
    "NO_ARTICLE_NUMBER",
    "ARTICLE_NUMBERED",
    "TABLE_OR_ATTACHMENT",
)
_ARTICLE_NUMBER = re.compile(
    r"第[零〇一二三四五六七八九十百千万两\d]+条"
)
_TABLE_OR_ATTACHMENT = re.compile(
    r"附件|附表|表格|招生计划表|专业目录"
)
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")


def build_clause_context_shadow_report(
    *,
    baseline: Mapping[str, Any],
    shadow: Mapping[str, Any],
) -> dict[str, Any]:
    baseline_snapshot = _snapshot(baseline, role="baseline")
    shadow_snapshot = _snapshot(shadow, role="shadow")
    if (
        baseline_snapshot["source_snapshot_sha256"]
        != shadow_snapshot["source_snapshot_sha256"]
    ):
        raise ValueError("CHARTER_RULE_SHADOW_SOURCE_MISMATCH")
    if baseline_snapshot["extraction_version"] != BASELINE_EXTRACTION_VERSION:
        raise ValueError("CHARTER_RULE_SHADOW_BASELINE_VERSION_INVALID")
    if (
        shadow_snapshot["extraction_version"]
        != SOURCE_UNIT_EXTRACTION_VERSION_V5
    ):
        raise ValueError("CHARTER_RULE_SHADOW_VERSION_PAIR_INVALID")
    baseline_unit_ids = {
        unit["unit_id"] for unit in baseline_snapshot["source_units"]
    }
    shadow_unit_ids = {
        unit["unit_id"] for unit in shadow_snapshot["source_units"]
    }
    if baseline_unit_ids != shadow_unit_ids:
        raise ValueError("CHARTER_RULE_SHADOW_UNIT_SET_MISMATCH")

    rule_diff = _collection_diff(
        baseline_snapshot["rules"],
        shadow_snapshot["rules"],
        identity_fn=_rule_identity,
        full_fn=_normalized_rule,
    )
    advisory_diff = _collection_diff(
        baseline_snapshot["advisories"],
        shadow_snapshot["advisories"],
        identity_fn=_advisory_identity,
        full_fn=_normalized_advisory,
    )
    coverage_changes = _coverage_changes(
        baseline_snapshot["coverage"],
        shadow_snapshot["coverage"],
    )
    document_coverage = _document_coverage(
        shadow_snapshot["source_units"]
    )
    clause_context_audit = _clause_context_audit(
        shadow_snapshot["source_units"],
        shadow_snapshot["checkpoints"].get("clause_contexts") or (),
        shadow_snapshot["checkpoints"].get(
            "fallback_contexts"
        )
        or (),
        persisted_contexts=(
            shadow_snapshot["checkpoints"].get(
                "persisted_clause_contexts"
            )
            or ()
        ),
        build_error=str(
            shadow_snapshot["checkpoints"].get(
                "clause_context_build_error"
            )
            or ""
        ),
        checkpoint_context_ids=(
            shadow_snapshot["checkpoints"].get(
                "clause_context_ids"
            )
            or ()
        ),
    )
    context_issues = list(clause_context_audit["issues"])
    critical_diffs = _with_diff_ids(
        _critical_diffs(
            rule_diff=rule_diff,
            advisory_diff=advisory_diff,
            coverage_changes=coverage_changes,
            context_issues=context_issues,
        )
    )
    critical_diffs.sort(
        key=lambda item: (
            str(item.get("diff_id") or ""),
            compact_json(item),
        )
    )
    diff = {
        "only_baseline_rules": rule_diff["only_baseline"],
        "only_shadow_rules": rule_diff["only_shadow"],
        "changed_rules": rule_diff["changed"],
        "only_baseline_advisories": advisory_diff["only_baseline"],
        "only_shadow_advisories": advisory_diff["only_shadow"],
        "changed_advisories": advisory_diff["changed"],
        "coverage_changes": coverage_changes,
        "context_coverage_issues": context_issues,
    }
    metrics = _report_metrics(baseline_snapshot, shadow_snapshot)
    metrics.update(
        {
            "document_count": len(document_coverage),
            "shadow_clause_context_count": clause_context_audit[
                "context_count"
            ],
            "covered_source_unit_count": clause_context_audit[
                "covered_unit_count"
            ],
        }
    )
    observed_categories = sorted(
        {
            category
            for item in document_coverage
            for category in item.get("categories") or ()
        }
    )
    missing_categories = [
        category
        for category in SHADOW_COVERAGE_CATEGORIES
        if category not in observed_categories
    ]
    return {
        "report_version": SHADOW_REPORT_VERSION,
        "baseline_batch_id": baseline_snapshot["batch_id"],
        "shadow_batch_id": shadow_snapshot["batch_id"],
        "baseline_status": baseline_snapshot["status"],
        "shadow_status": shadow_snapshot["status"],
        "baseline_version": baseline_snapshot["extraction_version"],
        "shadow_version": shadow_snapshot["extraction_version"],
        "baseline_prompt_version": baseline_snapshot[
            "prompt_version"
        ],
        "shadow_prompt_version": shadow_snapshot["prompt_version"],
        "baseline_schema_key": baseline_snapshot["schema_key"],
        "shadow_schema_key": shadow_snapshot["schema_key"],
        "baseline_schema_version": baseline_snapshot[
            "schema_version"
        ],
        "shadow_schema_version": shadow_snapshot[
            "schema_version"
        ],
        "source_snapshot_sha256": shadow_snapshot[
            "source_snapshot_sha256"
        ],
        "baseline_model_mode": baseline_snapshot["model_mode"],
        "baseline_quality_mode": baseline_snapshot[
            "quality_mode"
        ],
        "model_mode": shadow_snapshot["model_mode"],
        "quality_mode": shadow_snapshot["quality_mode"],
        "document_coverage": document_coverage,
        "coverage_categories": observed_categories,
        "required_coverage_categories": list(
            SHADOW_COVERAGE_CATEGORIES
        ),
        "missing_coverage_categories": missing_categories,
        "coverage_complete": not missing_categories,
        "clause_context_audit": clause_context_audit,
        "metrics": metrics,
        "cost_estimate_method": COST_ESTIMATE_METHOD,
        "diff": diff,
        "diff_sha256": sha256_json(diff),
        "critical_diffs": critical_diffs,
        "critical_diff_count": len(critical_diffs),
        "critical_diff_dispositions": [],
        "review_status": "PENDING_HUMAN_REVIEW",
    }


def finalize_clause_context_shadow_review(
    report: Mapping[str, Any],
    *,
    decisions: Sequence[Mapping[str, Any]],
    reviewed_by: str,
    reviewed_at: str = "",
) -> dict[str, Any]:
    """Attach explicit human review decisions without mutating the raw report."""
    reviewer = str(reviewed_by or "").strip()
    if not reviewer:
        raise ValueError("CHARTER_RULE_SHADOW_REVIEWER_REQUIRED")
    if str(report.get("report_version") or "") != SHADOW_REPORT_VERSION:
        raise ValueError(
            "CHARTER_RULE_SHADOW_REPORT_VERSION_INVALID"
        )
    blockers = _review_signoff_blockers(report)
    if blockers:
        raise ValueError(
            "CHARTER_RULE_SHADOW_SIGNOFF_BLOCKED:"
            + ",".join(blockers)
        )
    resolved_reviewed_at = (
        reviewed_at.strip()
        or datetime.now(timezone.utc).isoformat()
    )
    critical_diffs = {
        str(item.get("diff_id") or ""): dict(item)
        for item in report.get("critical_diffs") or ()
        if isinstance(item, Mapping)
    }
    raw_critical_diffs = list(report.get("critical_diffs") or ())
    if (
        "" in critical_diffs
        or len(critical_diffs) != len(raw_critical_diffs)
        or int(report.get("critical_diff_count") or -1)
        != len(critical_diffs)
    ):
        raise ValueError(
            "CHARTER_RULE_SHADOW_DIFF_SET_INVALID"
        )
    dispositions: dict[str, dict[str, Any]] = {}
    for raw_decision in decisions:
        if not isinstance(raw_decision, Mapping):
            raise ValueError(
                "CHARTER_RULE_SHADOW_DISPOSITION_INVALID"
            )
        diff_id = str(raw_decision.get("diff_id") or "").strip()
        decision = str(
            raw_decision.get("decision") or ""
        ).strip().upper()
        note = str(raw_decision.get("note") or "").strip()
        if diff_id not in critical_diffs:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_UNKNOWN:" + diff_id
            )
        if diff_id in dispositions:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_DUPLICATE:" + diff_id
            )
        if decision not in {"ACCEPTED", "RESOLVED"}:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_DECISION_INVALID:"
                + diff_id
            )
        if not note:
            raise ValueError(
                "CHARTER_RULE_SHADOW_DIFF_NOTE_REQUIRED:"
                + diff_id
            )
        dispositions[diff_id] = {
            "diff_id": diff_id,
            "kind": str(
                critical_diffs[diff_id].get("kind") or ""
            ),
            "decision": decision,
            "note": note,
            "reviewed_by": reviewer,
            "reviewed_at": resolved_reviewed_at,
        }
    missing = sorted(set(critical_diffs) - set(dispositions))
    if missing:
        raise ValueError(
            "CHARTER_RULE_SHADOW_DIFF_UNREVIEWED:"
            + ",".join(missing)
        )
    signed = dict(report)
    signed.update(
        {
            "critical_diff_dispositions": [
                dispositions[diff_id]
                for diff_id in sorted(dispositions)
            ],
            "review_status": "PASS",
            "reviewed_by": reviewer,
            "reviewed_at": resolved_reviewed_at,
        }
    )
    return signed


def load_batch_shadow_snapshot(
    dsn: str,
    batch_id: str,
) -> dict[str, Any]:
    normalized_batch_id = str(batch_id or "").strip()
    if not normalized_batch_id:
        raise ValueError("CHARTER_RULE_SHADOW_BATCH_ID_REQUIRED")
    with psycopg.connect(
        dsn,
        row_factory=dict_row,
    ) as conn:
        batch_row = conn.execute(
            """
            SELECT batch.batch_id::text,
                   batch.status,
                   batch.source_snapshot_sha256,
                   batch.model_id,
                   batch.prompt_template_version,
                   batch.response_schema_key,
                   batch.response_schema_version,
                   COALESCE(
                       batch.rollout_policy_version, ''
                   ) AS rollout_policy_version,
                   batch.created_at,
                   batch.completed_at,
                   COALESCE(policy.extraction_version, '') AS policy_extraction_version,
                   COALESCE(
                       (
                           SELECT checkpoint.extraction_version
                           FROM rule_extraction_batch_checkpoint checkpoint
                           WHERE checkpoint.batch_id = batch.batch_id
                           ORDER BY checkpoint.initial_batch_index
                           LIMIT 1
                       ),
                       ''
                   ) AS checkpoint_extraction_version
            FROM rule_extraction_batch batch
            LEFT JOIN charter_rule_extraction_rollout_policy policy
              ON policy.policy_version = batch.rollout_policy_version
            WHERE batch.batch_id = %s::uuid
            """,
            (normalized_batch_id,),
        ).fetchone()
        if batch_row is None:
            raise ValueError("CHARTER_RULE_SHADOW_BATCH_NOT_FOUND")
        extraction_version = str(
            batch_row["policy_extraction_version"]
            or batch_row["checkpoint_extraction_version"]
            or ""
        )
        unit_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT unit.unit_id,
                       unit.doc_id,
                       unit.revision_id::text,
                       unit.clause_group_id,
                       unit.ordinal,
                       unit.source_section,
                       unit.start_offset,
                       unit.end_offset,
                       unit.text_content,
                       unit.text_sha256,
                       unit.unit_type,
                       unit.unit_role,
                       COALESCE(disposition.disposition, '') AS disposition,
                       COALESCE(disposition.failure_code, '') AS failure_code
                FROM rule_source_unit unit
                LEFT JOIN rule_source_unit_disposition disposition
                  ON disposition.batch_id = unit.batch_id
                 AND disposition.unit_id = unit.unit_id
                WHERE unit.batch_id = %s::uuid
                ORDER BY unit.doc_id, unit.ordinal
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        rule_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT mapping.unit_id,
                       candidate.candidate_id::text,
                       candidate.normalized_rule,
                       candidate.clause_classification,
                       candidate.compile_status,
                       candidate.review_status
                FROM rule_source_unit_candidate mapping
                JOIN rule_extraction_candidate candidate
                  ON candidate.candidate_id = mapping.candidate_id
                WHERE mapping.batch_id = %s::uuid
                  AND mapping.active
                ORDER BY mapping.unit_id, candidate.candidate_id
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        advisory_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT advisory.advisory_id::text,
                       advisory.source_unit_id,
                       advisory.kind,
                       advisory.condition_text,
                       advisory.message,
                       advisory.scope_basis,
                       advisory.major_names,
                       advisory.audience_field,
                       advisory.audience_values,
                       advisory.review_status,
                       COALESCE(
                           jsonb_agg(
                               jsonb_build_object(
                                   'source_unit_id',
                                   evidence.source_unit_id,
                                   'quote', evidence.quote,
                                   'start_offset',
                                   evidence.start_offset,
                                   'end_offset',
                                   evidence.end_offset,
                                   'quote_sha256',
                                   evidence.quote_sha256,
                                   'role', evidence.evidence_role
                               )
                               ORDER BY evidence.ordinal
                           ) FILTER (
                               WHERE evidence.advisory_id IS NOT NULL
                           ),
                           '[]'::jsonb
                       ) AS evidence
                FROM eligibility_advisory advisory
                LEFT JOIN eligibility_advisory_evidence evidence
                  ON evidence.batch_id = advisory.batch_id
                 AND evidence.advisory_id = advisory.advisory_id
                WHERE advisory.batch_id = %s::uuid
                GROUP BY advisory.advisory_id
                ORDER BY advisory.advisory_id
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        checkpoint_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT source_revision_id::text,
                       clause_contexts,
                       clause_context_fallbacks
                FROM rule_extraction_batch_checkpoint
                WHERE batch_id = %s::uuid
                ORDER BY initial_batch_index
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        observation_context_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT DISTINCT clause_context_id
                FROM rule_extraction_prefilter_observation
                WHERE batch_id = %s::uuid
                  AND clause_context_id <> ''
                ORDER BY clause_context_id
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        revision_text_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT DISTINCT
                       unit.revision_id::text,
                       artifact.text_content
                FROM rule_source_unit unit
                JOIN charter_processing_artifact artifact
                  ON artifact.revision_id = unit.revision_id
                 AND artifact.artifact_kind = 'PARSED_TEXT'
                 AND artifact.artifact_id = 'parsed-text-v1'
                WHERE unit.batch_id = %s::uuid
                ORDER BY unit.revision_id
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
        call_rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT call.role,
                       COUNT(*)::bigint AS call_count,
                       COUNT(*) FILTER (
                           WHERE call.actual_cost_micro_usd IS NULL
                       )::bigint AS missing_cost_count,
                       COALESCE(
                           SUM(call.actual_cost_micro_usd), 0
                       )::bigint AS actual_cost_micro_usd
                FROM llm_logical_call call
                JOIN run ON run.run_id = call.run_id
                WHERE run.task_input->>'kind' = 'RULE_EXTRACT'
                  AND run.task_input->>'batch_id' = %s
                  AND call.role IN (
                      'rule_prefilter', 'rule_extract'
                  )
                GROUP BY call.role
                """,
                (normalized_batch_id,),
            ).fetchall()
        ]
    return _database_snapshot(
        batch_row=batch_row,
        extraction_version=extraction_version,
        unit_rows=unit_rows,
        rule_rows=rule_rows,
        advisory_rows=advisory_rows,
        checkpoint_rows=checkpoint_rows,
        observation_context_rows=observation_context_rows,
        call_rows=call_rows,
        revision_text_rows=revision_text_rows,
    )


def _database_snapshot(
    *,
    batch_row: Mapping[str, Any],
    extraction_version: str,
    unit_rows: Sequence[Mapping[str, Any]],
    rule_rows: Sequence[Mapping[str, Any]],
    advisory_rows: Sequence[Mapping[str, Any]],
    checkpoint_rows: Sequence[Mapping[str, Any]],
    observation_context_rows: Sequence[Mapping[str, Any]],
    call_rows: Sequence[Mapping[str, Any]],
    revision_text_rows: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    context_ids = {
        str(row.get("clause_context_id") or "")
        for row in observation_context_rows
        if str(row.get("clause_context_id") or "").strip()
    }
    fallback_context_ids: set[str] = set()
    persisted_clause_contexts: list[dict[str, Any]] = []
    fallback_contexts: list[dict[str, Any]] = []
    for row in checkpoint_rows:
        revision_id = str(row.get("source_revision_id") or "")
        for context in row.get("clause_contexts") or ():
            if not isinstance(context, Mapping):
                continue
            context_value = dict(context)
            if revision_id and "source_revision_id" not in context_value:
                context_value["source_revision_id"] = revision_id
            persisted_clause_contexts.append(context_value)
            context_id = str(context.get("context_id") or "").strip()
            if context_id:
                context_ids.add(context_id)
        for fallback in row.get("clause_context_fallbacks") or ():
            if not isinstance(fallback, Mapping):
                continue
            fallback_value = dict(fallback)
            if revision_id and "source_revision_id" not in fallback_value:
                fallback_value["source_revision_id"] = revision_id
            fallback_contexts.append(fallback_value)
            if (
                str(fallback.get("fallback_reason") or "")
                != "CONTEXT_SIZE_FALLBACK"
            ):
                continue
            context_id = str(fallback.get("context_id") or "").strip()
            if context_id:
                fallback_context_ids.add(context_id)
                context_ids.add(context_id)
    unit_dispositions = {
        str(row["unit_id"]): {
            "disposition": str(row.get("disposition") or ""),
            "failure_code": str(row.get("failure_code") or ""),
        }
        for row in unit_rows
    }
    deterministic_clause_contexts: list[dict[str, Any]] = []
    clause_context_build_error = ""
    if (
        extraction_version
        == SOURCE_UNIT_EXTRACTION_VERSION_V5
    ):
        try:
            deterministic_clause_contexts = (
                _build_deterministic_clause_contexts(
                    unit_rows=unit_rows,
                    revision_text_rows=revision_text_rows,
                )
            )
            for context in deterministic_clause_contexts:
                context_id = str(
                    context.get("context_id") or ""
                ).strip()
                if context_id:
                    context_ids.add(context_id)
        except ValueError as exc:
            clause_context_build_error = str(exc)
    candidate_counts: dict[str, int] = {}
    rules: list[dict[str, Any]] = []
    for row in rule_rows:
        unit_id = str(
            row.get("unit_id")
            or _candidate_source_unit_id(row)
            or ""
        )
        if unit_id:
            candidate_counts[unit_id] = (
                candidate_counts.get(unit_id, 0) + 1
            )
        normalized_rule = row.get("normalized_rule")
        if isinstance(normalized_rule, Mapping):
            rule = dict(normalized_rule)
            if "source_unit_id" not in rule and unit_id:
                rule["source_unit_id"] = unit_id
            rules.append(rule)
    coverage_units = {
        unit_id: {
            "disposition": value["disposition"],
            "failure_code": value["failure_code"],
            "candidate_count": candidate_counts.get(unit_id, 0),
        }
        for unit_id, value in unit_dispositions.items()
    }
    summary = {
        "total_units": len(unit_rows),
        "disposed_units": sum(
            bool(value["disposition"])
            for value in unit_dispositions.values()
        ),
        "rule_units": sum(
            value["disposition"] == "RULE"
            for value in unit_dispositions.values()
        ),
        "advisory_units": sum(
            value["disposition"] == "ADVISORY"
            for value in unit_dispositions.values()
        ),
        "not_relevant_units": sum(
            value["disposition"] == "NOT_RELEVANT"
            for value in unit_dispositions.values()
        ),
        "unsupported_units": sum(
            value["disposition"] == "UNSUPPORTED"
            for value in unit_dispositions.values()
        ),
        "no_rule_explained_units": sum(
            value["disposition"] == "NO_RULE_EXPLAINED"
            for value in unit_dispositions.values()
        ),
    }
    prefilter_calls = 0
    main_calls = 0
    prefilter_cost = 0
    main_cost = 0
    missing_cost = 0
    for row in call_rows:
        role = str(row.get("role") or "")
        count = int(row.get("call_count") or 0)
        role_cost = int(row.get("actual_cost_micro_usd") or 0)
        if role == "rule_prefilter":
            prefilter_calls += count
            prefilter_cost += role_cost
        elif role == "rule_extract":
            main_calls += count
            main_cost += role_cost
        missing_cost += int(row.get("missing_cost_count") or 0)
    billing_complete = (
        missing_cost == 0 and (main_calls + prefilter_calls) > 0
    )
    actual_cost = (
        prefilter_cost + main_cost if billing_complete else None
    )
    has_real_calls = (main_calls + prefilter_calls) > 0
    model_mode = (
        "REAL_MODEL"
        if str(batch_row.get("model_id") or "").strip()
        and has_real_calls
        else "UNKNOWN"
    )
    elapsed_seconds = 0.0
    if batch_row.get("created_at") and batch_row.get("completed_at"):
        elapsed_seconds = max(
            0.0,
            (
                batch_row["completed_at"]
                - batch_row["created_at"]
            ).total_seconds(),
        )
    return {
        "batch_id": str(batch_row["batch_id"]),
        "status": str(batch_row["status"]),
        "extraction_version": extraction_version,
        "prompt_version": str(
            batch_row.get("prompt_template_version") or ""
        ),
        "schema_key": str(
            batch_row.get("response_schema_key") or ""
        ),
        "schema_version": str(
            batch_row.get("response_schema_version") or ""
        ),
        "rollout_policy_version": str(
            batch_row.get("rollout_policy_version") or ""
        ),
        "model_mode": model_mode,
        "quality_mode": (
            "REAL_MODEL" if model_mode == "REAL_MODEL" else "UNKNOWN"
        ),
        "source_snapshot_sha256": str(
            batch_row["source_snapshot_sha256"]
        ),
        "source_units": [
            {
                "unit_id": str(row["unit_id"]),
                "doc_id": str(row.get("doc_id") or ""),
                "revision_id": str(
                    row.get("revision_id") or ""
                ),
                "clause_group_id": str(
                    row.get("clause_group_id") or ""
                ),
                "ordinal": int(row.get("ordinal") or 0),
                "source_section": str(
                    row.get("source_section") or ""
                ),
                "start_offset": int(
                    row.get("start_offset") or 0
                ),
                "end_offset": int(row.get("end_offset") or 0),
                "text": str(row.get("text_content") or ""),
                "text_sha256": str(
                    row.get("text_sha256") or ""
                ),
                "unit_type": str(row.get("unit_type") or ""),
                "unit_role": str(row.get("unit_role") or ""),
                "disposition": str(row.get("disposition") or ""),
                "failure_code": str(row.get("failure_code") or ""),
            }
            for row in unit_rows
        ],
        "rules": rules,
        "advisories": [
            {
                **dict(row),
                "major_names": list(row.get("major_names") or ()),
                "audience_values": list(
                    row.get("audience_values") or ()
                ),
                "evidence": list(row.get("evidence") or ()),
            }
            for row in advisory_rows
        ],
        "coverage": {
            "summary": summary,
            "units": coverage_units,
        },
        "checkpoints": {
            "clause_context_ids": sorted(context_ids),
            "fallback_context_ids": sorted(fallback_context_ids),
            "clause_contexts": deterministic_clause_contexts,
            "persisted_clause_contexts": (
                persisted_clause_contexts
            ),
            "fallback_contexts": fallback_contexts,
            "clause_context_build_error": (
                clause_context_build_error
            ),
        },
        "metrics": {
            "prefilter_call_count": prefilter_calls,
            "main_model_call_count": main_calls,
            "elapsed_seconds": elapsed_seconds,
            "actual_cost_micro_usd": actual_cost,
            "prefilter_actual_cost_micro_usd": (
                prefilter_cost if billing_complete else None
            ),
            "main_actual_cost_micro_usd": (
                main_cost if billing_complete else None
            ),
            "missing_cost_count": missing_cost,
            "billing_complete": billing_complete,
            "estimated_no_prefilter_main_cost_micro_usd": None,
            "estimated_net_saving_micro_usd": None,
        },
    }


def _candidate_source_unit_id(
    row: Mapping[str, Any],
) -> str:
    normalized = row.get("normalized_rule")
    if not isinstance(normalized, Mapping):
        return ""
    value = str(normalized.get("source_unit_id") or "")
    return value


def _snapshot(
    value: Mapping[str, Any],
    *,
    role: str,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(
            f"CHARTER_RULE_SHADOW_{role.upper()}_INVALID"
        )
    units = [
        dict(item)
        for item in value.get("source_units") or ()
        if isinstance(item, Mapping)
    ]
    if any(not str(unit.get("unit_id") or "") for unit in units):
        raise ValueError(
            f"CHARTER_RULE_SHADOW_{role.upper()}_UNIT_ID_MISSING"
        )
    return {
        "batch_id": str(value.get("batch_id") or ""),
        "status": str(value.get("status") or ""),
        "extraction_version": str(
            value.get("extraction_version") or ""
        ),
        "prompt_version": str(value.get("prompt_version") or ""),
        "schema_key": str(value.get("schema_key") or ""),
        "schema_version": str(value.get("schema_version") or ""),
        "model_mode": str(value.get("model_mode") or "UNKNOWN"),
        "quality_mode": str(value.get("quality_mode") or "UNKNOWN"),
        "source_snapshot_sha256": str(
            value.get("source_snapshot_sha256") or ""
        ),
        "source_units": units,
        "rules": [
            dict(rule)
            for rule in value.get("rules") or ()
            if isinstance(rule, Mapping)
        ],
        "advisories": [
            dict(advisory)
            for advisory in value.get("advisories") or ()
            if isinstance(advisory, Mapping)
        ],
        "coverage": (
            dict(value.get("coverage"))
            if isinstance(value.get("coverage"), Mapping)
            else {}
        ),
        "checkpoints": (
            dict(value.get("checkpoints"))
            if isinstance(value.get("checkpoints"), Mapping)
            else {}
        ),
        "metrics": (
            dict(value.get("metrics"))
            if isinstance(value.get("metrics"), Mapping)
            else {}
        ),
    }


def _normalized_rule(rule: Mapping[str, Any]) -> dict[str, Any]:
    value = jsonable(dict(rule))
    if not isinstance(value, dict):
        return {"value": value}
    return value


def _rule_identity(
    rule: Mapping[str, Any],
) -> dict[str, Any]:
    expression = rule.get("expression")
    if expression is None:
        expression = rule.get("normalized_expression")
    scope_items = []
    for item in rule.get("major_scope_items") or ():
        if not isinstance(item, Mapping):
            continue
        scope_items.append(
            {
                "relation": str(item.get("relation") or ""),
                "source_name": str(item.get("source_name") or ""),
                "inherits_from": str(item.get("inherits_from") or ""),
            }
        )
    scope_items.sort(key=compact_json)
    return {
        "rule_type": str(rule.get("rule_type") or ""),
        "expression": jsonable(expression),
        "scope_basis": str(rule.get("scope_basis") or ""),
        "major_names": sorted(
            str(name) for name in rule.get("major_names") or ()
        ),
        "special_plan_names": sorted(
            str(name) for name in rule.get("special_plan_names") or ()
        ),
        "academic_unit_names": sorted(
            str(name) for name in rule.get("academic_unit_names") or ()
        ),
        "applicable_provinces": sorted(
            str(name) for name in rule.get("applicable_provinces") or ()
        ),
        "major_scope_items": scope_items,
    }


def _normalized_advisory(
    advisory: Mapping[str, Any],
) -> dict[str, Any]:
    evidence = []
    for item in advisory.get("evidence") or ():
        if not isinstance(item, Mapping):
            continue
        evidence.append(
            {
                "source_unit_id": str(
                    item.get("source_unit_id") or ""
                ),
                "quote": str(item.get("quote") or ""),
                "start_offset": int(
                    item.get("start_offset") or 0
                ),
                "end_offset": int(item.get("end_offset") or 0),
                "quote_sha256": str(
                    item.get("quote_sha256") or ""
                ),
                "role": str(
                    item.get("role") or item.get("evidence_role")
                    or ""
                ),
            }
        )
    evidence.sort(key=compact_json)
    return {
        "source_unit_id": str(
            advisory.get("source_unit_id") or ""
        ),
        "kind": str(advisory.get("kind") or ""),
        "condition_text": str(
            advisory.get("condition_text") or ""
        ),
        "message": str(advisory.get("message") or ""),
        "scope_basis": str(
            advisory.get("scope_basis") or ""
        ),
        "major_names": sorted(
            str(name)
            for name in advisory.get("major_names") or ()
        ),
        "audience_field": str(
            advisory.get("audience_field") or ""
        ),
        "audience_values": sorted(
            str(name)
            for name in advisory.get("audience_values") or ()
        ),
        "evidence": evidence,
    }


def _advisory_identity(
    advisory: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "kind": str(advisory.get("kind") or ""),
        "condition_text": str(advisory.get("condition_text") or ""),
        "message": str(advisory.get("message") or ""),
        "scope_basis": str(advisory.get("scope_basis") or ""),
        "major_names": sorted(
            str(name) for name in advisory.get("major_names") or ()
        ),
        "audience_field": str(advisory.get("audience_field") or ""),
        "audience_values": sorted(
            str(name) for name in advisory.get("audience_values") or ()
        ),
    }


def _collection_diff(
    baseline: Sequence[Mapping[str, Any]],
    shadow: Sequence[Mapping[str, Any]],
    *,
    identity_fn,
    full_fn,
) -> dict[str, list[dict[str, Any]]]:
    before = _group_by_identity(baseline, identity_fn, full_fn)
    after = _group_by_identity(shadow, identity_fn, full_fn)
    only_baseline = []
    only_shadow = []
    changed = []
    for identity_hash in sorted(set(before) | set(after)):
        before_group = before.get(identity_hash)
        after_group = after.get(identity_hash)
        if before_group is None:
            identity = after[identity_hash]["identity"]
            for full in after[identity_hash]["items"]:
                only_shadow.append(
                    {"identity": identity, "value": full}
                )
            continue
        if after_group is None:
            identity = before[identity_hash]["identity"]
            for full in before[identity_hash]["items"]:
                only_baseline.append(
                    {"identity": identity, "value": full}
                )
            continue
        before_items = before[identity_hash]["items"]
        after_items = after[identity_hash]["items"]
        if before_items != after_items:
            changed.append(
                {
                    "identity": before[identity_hash]["identity"],
                    "baseline": before_items,
                    "shadow": after_items,
                }
            )
    return {
        "only_baseline": only_baseline,
        "only_shadow": only_shadow,
        "changed": changed,
    }


def _group_by_identity(
    values: Sequence[Mapping[str, Any]],
    identity_fn,
    full_fn,
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for value in values:
        identity = jsonable(identity_fn(value))
        identity_hash = sha256_json(identity)
        entry = grouped.setdefault(
            identity_hash,
            {"identity": identity, "items": []},
        )
        entry["items"].append(jsonable(full_fn(value)))
    for entry in grouped.values():
        entry["items"].sort(key=compact_json)
    return grouped


def _coverage_changes(
    baseline: Mapping[str, Any],
    shadow: Mapping[str, Any],
) -> list[dict[str, Any]]:
    baseline_units = {
        str(unit_id): dict(value)
        for unit_id, value in (
            (baseline.get("units") or {}).items()
            if isinstance(baseline.get("units"), Mapping)
            else ()
        )
        if isinstance(value, Mapping)
    }
    shadow_units = {
        str(unit_id): dict(value)
        for unit_id, value in (
            (shadow.get("units") or {}).items()
            if isinstance(shadow.get("units"), Mapping)
            else ()
        )
        if isinstance(value, Mapping)
    }
    changes = []
    for unit_id in sorted(set(baseline_units) | set(shadow_units)):
        before = jsonable(baseline_units.get(unit_id, {}))
        after = jsonable(shadow_units.get(unit_id, {}))
        if before != after:
            changes.append(
                {
                    "unit_id": unit_id,
                    "baseline": before,
                    "shadow": after,
                }
            )
    return changes


def _critical_diffs(
    *,
    rule_diff: Mapping[str, Sequence[Mapping[str, Any]]],
    advisory_diff: Mapping[str, Sequence[Mapping[str, Any]]],
    coverage_changes: Sequence[Mapping[str, Any]],
    context_issues: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    for key, kind in (
        ("only_baseline", "RULE_MISSING_IN_SHADOW"),
        ("only_shadow", "RULE_ADDED_IN_SHADOW"),
        ("changed", "RULE_CHANGED"),
    ):
        for item in rule_diff.get(key) or ():
            diffs.append({"kind": kind, **dict(item)})
    for key, kind in (
        ("only_baseline", "ADVISORY_MISSING_IN_SHADOW"),
        ("only_shadow", "ADVISORY_ADDED_IN_SHADOW"),
        ("changed", "ADVISORY_CHANGED"),
    ):
        for item in advisory_diff.get(key) or ():
            diffs.append({"kind": kind, **dict(item)})
    for change in coverage_changes:
        diffs.append(
            {"kind": "COVERAGE_CHANGED", **dict(change)}
        )
    for issue in context_issues:
        diffs.append(
            {"kind": "CONTEXT_COVERAGE_INVALID", **dict(issue)}
        )
    return diffs


def _with_diff_ids(
    diffs: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    result = []
    seen: set[str] = set()
    for diff in diffs:
        item = jsonable(dict(diff))
        diff_id = sha256_json(item)
        if diff_id in seen:
            continue
        seen.add(diff_id)
        result.append({"diff_id": diff_id, **item})
    return result


def _build_deterministic_clause_contexts(
    *,
    unit_rows: Sequence[Mapping[str, Any]],
    revision_text_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    text_by_revision = {
        str(row.get("revision_id") or ""): str(
            row.get("text_content") or ""
        )
        for row in revision_text_rows
        if str(row.get("revision_id") or "")
    }
    units_by_revision: dict[str, list[RuleSourceUnit]] = {}
    for row in unit_rows:
        revision_id = str(row.get("revision_id") or "")
        if not revision_id:
            raise ValueError(
                "CHARTER_RULE_SHADOW_UNIT_REVISION_MISSING:"
                + str(row.get("unit_id") or "")
            )
        units_by_revision.setdefault(revision_id, []).append(
            RuleSourceUnit(
                unit_id=str(row["unit_id"]),
                clause_group_id=str(
                    row.get("clause_group_id") or ""
                ),
                source_section=str(
                    row.get("source_section") or ""
                ),
                start=int(row.get("start_offset") or 0),
                end=int(row.get("end_offset") or 0),
                text=str(row.get("text_content") or ""),
                text_sha256=str(row.get("text_sha256") or ""),
                unit_type=str(row.get("unit_type") or ""),
                unit_role=str(
                    row.get("unit_role") or "BODY"
                ),
            )
        )
    contexts: list[dict[str, Any]] = []
    for revision_id in sorted(units_by_revision):
        if revision_id not in text_by_revision:
            raise ValueError(
                "CHARTER_RULE_SHADOW_PARSED_TEXT_MISSING:"
                + revision_id
            )
        built = build_clause_contexts(
            revision_id=revision_id,
            full_text=text_by_revision[revision_id],
            units=units_by_revision[revision_id],
        )
        for context in built:
            contexts.append(
                {
                    "context_id": context.context_id,
                    "grouping_version": context.grouping_version,
                    "grouping_basis": context.grouping_basis,
                    "source_revision_id": revision_id,
                    "section_path": context.source_section,
                    "start": context.start,
                    "end": context.end,
                    "text_sha256": context.text_sha256,
                    "lead_unit_id": context.lead_unit_id,
                    "members": [
                        {
                            "unit_id": member.unit_id,
                            "start": member.start,
                            "end": member.end,
                            "relative_start": (
                                member.relative_start
                            ),
                            "relative_end": member.relative_end,
                            "unit_type": member.unit_type,
                            "unit_role": member.unit_role,
                            "text_sha256": member.text_sha256,
                        }
                        for member in context.members
                    ],
                }
            )
    contexts.sort(
        key=lambda item: (
            str(item.get("source_revision_id") or ""),
            int(item.get("start") or 0),
            str(item.get("context_id") or ""),
        )
    )
    return contexts


def _document_coverage(
    units: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    by_document: dict[str, list[Mapping[str, Any]]] = {}
    for unit in units:
        doc_id = str(unit.get("doc_id") or "")
        if not doc_id:
            continue
        by_document.setdefault(doc_id, []).append(unit)
    documents = []
    for doc_id, doc_units in sorted(by_document.items()):
        article_number_count = sum(
            bool(
                _ARTICLE_NUMBER.search(
                    str(unit.get("text") or "")
                    + "\n"
                    + str(unit.get("source_section") or "")
                )
            )
            for unit in doc_units
        )
        table_unit_count = sum(
            str(unit.get("unit_type") or "") == "TABLE_ROW"
            or bool(
                _TABLE_OR_ATTACHMENT.search(
                    str(unit.get("source_section") or "")
                    + "\n"
                    + str(unit.get("text") or "")
                )
            )
            for unit in doc_units
        )
        categories = [
            (
                "ARTICLE_NUMBERED"
                if article_number_count
                else "NO_ARTICLE_NUMBER"
            )
        ]
        if table_unit_count:
            categories.append("TABLE_OR_ATTACHMENT")
        documents.append(
            {
                "doc_id": doc_id,
                "source_unit_count": len(doc_units),
                "article_number_count": article_number_count,
                "table_or_attachment_unit_count": (
                    table_unit_count
                ),
                "categories": sorted(categories),
            }
        )
    return documents


def _clause_context_audit(
    units: Sequence[Mapping[str, Any]],
    contexts: Sequence[Mapping[str, Any]],
    fallback_contexts: Sequence[Mapping[str, Any]],
    *,
    persisted_contexts: Sequence[Mapping[str, Any]] = (),
    build_error: str = "",
    checkpoint_context_ids: Sequence[Any] = (),
) -> dict[str, Any]:
    source_unit_ids = {
        str(unit.get("unit_id") or "")
        for unit in units
        if str(unit.get("unit_id") or "")
    }
    context_map: dict[str, dict[str, Any]] = {}
    unit_to_contexts: dict[str, set[str]] = {}
    issues: list[dict[str, Any]] = []
    missing_context_id_count = 0
    unknown_grouping_count = 0
    if build_error:
        issues.append(
            {
                "issue": "CLAUSE_CONTEXT_BUILD_FAILED",
                "message": build_error,
            }
        )
    for context in contexts:
        if not isinstance(context, Mapping):
            continue
        context_id = str(context.get("context_id") or "").strip()
        if not context_id:
            missing_context_id_count += 1
            continue
        grouping_version = str(
            context.get("grouping_version") or ""
        )
        if grouping_version != CLAUSE_CONTEXT_GROUPING_VERSION:
            unknown_grouping_count += 1
        entry = context_map.setdefault(
            context_id,
            {
                "context_id": context_id,
                "grouping_versions": set(),
                "source_revision_ids": set(),
                "member_unit_ids": set(),
                "fragment_count": 0,
                "fallback_reasons": set(),
            },
        )
        entry["fragment_count"] += 1
        if grouping_version:
            entry["grouping_versions"].add(grouping_version)
        revision_id = str(
            context.get("source_revision_id") or ""
        )
        if revision_id:
            entry["source_revision_ids"].add(revision_id)
        fallback_reason = str(
            context.get("fallback_reason") or ""
        )
        if fallback_reason:
            entry["fallback_reasons"].add(fallback_reason)
        for member in context.get("members") or ():
            if not isinstance(member, Mapping):
                continue
            unit_id = str(member.get("unit_id") or "").strip()
            if not unit_id:
                continue
            entry["member_unit_ids"].add(unit_id)
            unit_to_contexts.setdefault(unit_id, set()).add(
                context_id
            )
    known_context_ids = set(context_map)
    known_context_ids.update(
        str(context_id)
        for context_id in checkpoint_context_ids
        if str(context_id or "").strip()
    )
    fallback_ids = {
        str(item.get("context_id") or "")
        for item in fallback_contexts
        if isinstance(item, Mapping)
        and str(item.get("fallback_reason") or "")
        == "CONTEXT_SIZE_FALLBACK"
        and str(item.get("context_id") or "").strip()
    }
    covered_unit_ids = set(unit_to_contexts)
    uncovered_unit_ids = sorted(source_unit_ids - covered_unit_ids)
    duplicate_assignment_unit_ids = sorted(
        unit_id
        for unit_id, assigned_contexts in unit_to_contexts.items()
        if len(assigned_contexts) > 1
    )
    unknown_member_unit_ids = sorted(
        covered_unit_ids - source_unit_ids
    )
    mapping_available = bool(contexts)
    if mapping_available:
        if missing_context_id_count:
            issues.append(
                {
                    "issue": "CONTEXT_ID_MISSING",
                    "count": missing_context_id_count,
                }
            )
        if unknown_grouping_count:
            issues.append(
                {
                    "issue": "GROUPING_VERSION_INVALID",
                    "count": unknown_grouping_count,
                }
            )
        if uncovered_unit_ids:
            issues.append(
                {
                    "issue": "SOURCE_UNIT_NOT_IN_CONTEXT",
                    "unit_ids": uncovered_unit_ids,
                }
            )
        if duplicate_assignment_unit_ids:
            issues.append(
                {
                    "issue": "SOURCE_UNIT_IN_MULTIPLE_CONTEXTS",
                    "unit_ids": duplicate_assignment_unit_ids,
                }
            )
        if unknown_member_unit_ids:
            issues.append(
                {
                    "issue": "CONTEXT_MEMBER_NOT_IN_BATCH",
                    "unit_ids": unknown_member_unit_ids,
                }
            )
    persisted_mismatch_context_ids = sorted(
        {
            persisted_context_id
            for persisted_context_id, member_ids in (
                _persisted_context_mismatches(
                    persisted_contexts=persisted_contexts,
                    deterministic_unit_contexts=unit_to_contexts,
                )
            )
        }
    )
    if persisted_mismatch_context_ids:
        issues.append(
            {
                "issue": "PERSISTED_CONTEXT_MISMATCH",
                "context_ids": persisted_mismatch_context_ids,
            }
        )
    serialized_contexts = []
    for context_id in sorted(context_map):
        entry = context_map[context_id]
        serialized_contexts.append(
            {
                "context_id": context_id,
                "grouping_versions": sorted(
                    entry["grouping_versions"]
                ),
                "source_revision_ids": sorted(
                    entry["source_revision_ids"]
                ),
                "member_unit_ids": sorted(
                    entry["member_unit_ids"]
                ),
                "member_count": len(entry["member_unit_ids"]),
                "fragment_count": entry["fragment_count"],
                "fallback_reasons": sorted(
                    entry["fallback_reasons"]
                ),
            }
        )
    return {
        "mapping_available": mapping_available,
        "valid": not issues,
        "context_count": len(known_context_ids),
        "source_unit_count": len(source_unit_ids),
        "covered_unit_count": len(
            covered_unit_ids & source_unit_ids
        ),
        "uncovered_unit_ids": uncovered_unit_ids,
        "duplicate_assignment_unit_ids": (
            duplicate_assignment_unit_ids
        ),
        "unknown_member_unit_ids": unknown_member_unit_ids,
        "fallback_context_ids": sorted(fallback_ids),
        "contexts": serialized_contexts,
        "persisted_context_count": len(
            {
                str(context.get("context_id") or "")
                for context in persisted_contexts
                if isinstance(context, Mapping)
                and str(context.get("context_id") or "")
            }
        ),
        "issues": issues,
    }


def _persisted_context_mismatches(
    *,
    persisted_contexts: Sequence[Mapping[str, Any]],
    deterministic_unit_contexts: Mapping[str, set[str]],
) -> list[tuple[str, tuple[str, ...]]]:
    mismatches: list[tuple[str, tuple[str, ...]]] = []
    for context in persisted_contexts:
        if not isinstance(context, Mapping):
            continue
        context_id = str(
            context.get("context_id") or ""
        ).strip()
        member_ids = tuple(
            sorted(
                {
                    str(member.get("unit_id") or "")
                    for member in context.get("members") or ()
                    if isinstance(member, Mapping)
                    and str(member.get("unit_id") or "")
                }
            )
        )
        expected_ids: set[str] = set()
        invalid_members = False
        for unit_id in member_ids:
            assigned = deterministic_unit_contexts.get(unit_id) or set()
            if len(assigned) != 1:
                invalid_members = True
                continue
            expected_ids.add(next(iter(assigned)))
        if (
            not context_id
            or not member_ids
            or invalid_members
            or len(expected_ids) != 1
            or context_id not in expected_ids
        ):
            mismatches.append((context_id, member_ids))
    return mismatches


def _review_signoff_blockers(
    report: Mapping[str, Any],
) -> list[str]:
    blockers: list[str] = []
    if report.get("baseline_version") != BASELINE_EXTRACTION_VERSION:
        blockers.append("BASELINE_VERSION_INVALID")
    if report.get("shadow_version") != SOURCE_UNIT_EXTRACTION_VERSION_V5:
        blockers.append("SHADOW_VERSION_INVALID")
    if (
        str(report.get("baseline_model_mode") or "")
        != "REAL_MODEL"
        or str(report.get("model_mode") or "") != "REAL_MODEL"
    ):
        blockers.append("SHADOW_MODEL_NOT_REAL")
    if bool(report.get("coverage_complete")) is not True:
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
    audit = report.get("clause_context_audit")
    if not isinstance(audit, Mapping):
        blockers.append("CLAUSE_CONTEXT_AUDIT_MISSING")
    else:
        if audit.get("mapping_available") is not True:
            blockers.append("CLAUSE_CONTEXT_MAPPING_MISSING")
        if audit.get("valid") is not True:
            blockers.append("CLAUSE_CONTEXT_COVERAGE_INVALID")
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
    return sorted(set(blockers))


def _report_metrics(
    baseline: Mapping[str, Any],
    shadow: Mapping[str, Any],
) -> dict[str, Any]:
    units = shadow["source_units"]
    source_unit_count = len(units)
    failure_count = sum(
        str(unit.get("disposition") or "") == "UNSUPPORTED"
        or bool(str(unit.get("failure_code") or "").strip())
        for unit in units
    )
    baseline_metrics = baseline["metrics"]
    shadow_metrics = shadow["metrics"]
    prefilter_calls = int(
        shadow_metrics.get("prefilter_call_count") or 0
    )
    main_calls = int(
        shadow_metrics.get("main_model_call_count") or 0
    )
    actual_cost = shadow_metrics.get("actual_cost_micro_usd")
    prefilter_actual_cost = shadow_metrics.get(
        "prefilter_actual_cost_micro_usd"
    )
    main_actual_cost = shadow_metrics.get(
        "main_actual_cost_micro_usd"
    )
    estimated_no_prefilter = shadow_metrics.get(
        "estimated_no_prefilter_main_cost_micro_usd"
    )
    estimated_saving = shadow_metrics.get(
        "estimated_net_saving_micro_usd"
    )
    if (
        estimated_saving is None
        and actual_cost is not None
        and estimated_no_prefilter is not None
    ):
        estimated_saving = (
            int(estimated_no_prefilter) - int(actual_cost)
        )
    shadow_checkpoints = shadow["checkpoints"]
    context_ids = shadow_checkpoints.get("clause_context_ids") or ()
    fallback_context_ids = (
        shadow_checkpoints.get("fallback_context_ids") or ()
    )
    return {
        "baseline_source_unit_count": len(
            baseline["source_units"]
        ),
        "shadow_source_unit_count": source_unit_count,
        "source_unit_count": source_unit_count,
        "shadow_clause_context_count": len(set(context_ids)),
        "baseline_prefilter_call_count": int(
            baseline_metrics.get("prefilter_call_count") or 0
        ),
        "shadow_prefilter_call_count": prefilter_calls,
        "prefilter_call_count": prefilter_calls,
        "baseline_main_model_call_count": int(
            baseline_metrics.get("main_model_call_count") or 0
        ),
        "shadow_main_model_call_count": main_calls,
        "main_model_call_count": main_calls,
        "baseline_failure_count": sum(
            str(unit.get("disposition") or "") == "UNSUPPORTED"
            or bool(str(unit.get("failure_code") or "").strip())
            for unit in baseline["source_units"]
        ),
        "shadow_failure_count": failure_count,
        "failure_count": failure_count,
        "failure_rate": (
            round(failure_count / source_unit_count, 6)
            if source_unit_count
            else 0.0
        ),
        "baseline_elapsed_seconds": float(
            baseline_metrics.get("elapsed_seconds") or 0.0
        ),
        "shadow_elapsed_seconds": float(
            shadow_metrics.get("elapsed_seconds") or 0.0
        ),
        "elapsed_seconds": float(
            shadow_metrics.get("elapsed_seconds") or 0.0
        ),
        "size_fallback_count": len(set(fallback_context_ids)),
        "baseline_actual_cost_micro_usd": baseline_metrics.get(
            "actual_cost_micro_usd"
        ),
        "baseline_prefilter_actual_cost_micro_usd": (
            baseline_metrics.get("prefilter_actual_cost_micro_usd")
        ),
        "baseline_main_actual_cost_micro_usd": (
            baseline_metrics.get("main_actual_cost_micro_usd")
        ),
        "shadow_prefilter_actual_cost_micro_usd": (
            prefilter_actual_cost
        ),
        "shadow_main_actual_cost_micro_usd": main_actual_cost,
        "shadow_actual_cost_micro_usd": actual_cost,
        "actual_cost_micro_usd": actual_cost,
        "estimated_cost_micro_usd": actual_cost,
        "cost_estimate_status": (
            "OBSERVED_LEDGER"
            if actual_cost is not None
            else "UNAVAILABLE"
        ),
        "estimated_no_prefilter_main_cost_micro_usd": (
            estimated_no_prefilter
        ),
        "estimated_net_saving_micro_usd": estimated_saving,
    }
