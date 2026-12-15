"""Run isolated old-vs-new charter extraction over one immutable snapshot."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from charter_rule_extraction import (
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    resolve_extraction_version,
)
from charter_rule_extraction_eval import (
    ScriptedSourceUnitModel,
    _rule_signature,
)
from province_adapter import load_province_adapter


class ScriptedLegacyModel:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response

    def extract(self, _request):
        return json.loads(json.dumps(self.response))


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def _request(
    snapshot: dict[str, Any],
    *,
    version: str,
    model: Any,
) -> CharterRuleExtractionRequest:
    return CharterRuleExtractionRequest(
        charter=ParsedCharter(
            source_revision_id=str(snapshot["source_revision_id"]),
            title=str(snapshot["title"]),
            school_name=str(snapshot["school_name"]),
            school_id=str(snapshot["school_id"]),
            university_id=int(snapshot["university_id"]),
            application_year=int(snapshot["application_year"]),
            provinces=tuple(snapshot["provinces"]),
            categories=tuple(snapshot["categories"]),
            batches=tuple(snapshot["batches"]),
            text=str(snapshot["source_text"]),
        ),
        plan=EnrollmentPlanSnapshot(
            rows=tuple(snapshot.get("plan_rows") or ()),
            province_adapter=load_province_adapter("湖南", 2025),
        ),
        policy=CharterRuleExtractionPolicy(
            version=version,
            extraction_skill="按规则来源单元完整提取，并给出逐字证据。",
            prompt_version="v4",
            schema_key="m8_rule_extract_units_v3",
        ),
        rule_model=model,
    )


def _rules(result) -> list[dict[str, Any]]:
    return [
        dict(candidate["normalized_rule"])
        for candidate in result.candidates
        if isinstance(candidate.get("normalized_rule"), dict)
        and (
            not candidate.get("semantic_rule_id")
            or candidate.get("semantic_representative")
        )
    ]


def _scope(result, signature, unit_to_group):
    for candidate in result.candidates:
        if (
            isinstance(candidate.get("normalized_rule"), dict)
            and _rule_signature(
                candidate["normalized_rule"],
                unit_to_group,
            )
            == signature
            and (
                not candidate.get("semantic_rule_id")
                or candidate.get("semantic_representative")
            )
        ):
            compilation = candidate.get("scope_compilation") or {}
            return {
                "status": str(compilation.get("status") or ""),
                "offers": list(compilation.get("offers") or ()),
                "compile_status": candidate.get("compile_status"),
                "compile_reason": candidate.get("compile_reason"),
            }
    return {"status": "", "offers": []}


def _evidence(result, signature, unit_to_group):
    for candidate in result.candidates:
        if (
            isinstance(candidate.get("normalized_rule"), dict)
            and _rule_signature(
                candidate["normalized_rule"],
                unit_to_group,
            )
            == signature
            and (
                not candidate.get("semantic_rule_id")
                or candidate.get("semantic_representative")
            )
        ):
            return list(
                candidate["normalized_rule"].get("evidence") or ()
            )
    return []


def _diff(old_result, new_result) -> dict[str, Any]:
    old_rules = _rules(old_result)
    new_rules = _rules(new_result)
    old_unit_to_group = {
        unit.unit_id: unit.clause_group_id
        for unit in old_result.source_units.units
    }
    new_unit_to_group = {
        unit.unit_id: unit.clause_group_id
        for unit in new_result.source_units.units
    }
    old_by_signature = {
        _rule_signature(rule, old_unit_to_group): rule
        for rule in old_rules
    }
    new_by_signature = {
        _rule_signature(rule, new_unit_to_group): rule
        for rule in new_rules
    }
    only_old = [
        old_by_signature[signature]
        for signature in sorted(set(old_by_signature) - set(new_by_signature))
    ]
    only_new = [
        new_by_signature[signature]
        for signature in sorted(set(new_by_signature) - set(old_by_signature))
    ]
    scope_changes = []
    evidence_changes = []
    for signature in sorted(set(old_by_signature) & set(new_by_signature)):
        old_scope = _scope(old_result, signature, old_unit_to_group)
        new_scope = _scope(new_result, signature, new_unit_to_group)
        if old_scope["offers"] != new_scope["offers"]:
            scope_changes.append(
                {"rule": new_by_signature[signature], "old": old_scope, "new": new_scope}
            )
        old_evidence = _evidence(
            old_result,
            signature,
            old_unit_to_group,
        )
        new_evidence = _evidence(
            new_result,
            signature,
            new_unit_to_group,
        )
        if old_evidence != new_evidence:
            evidence_changes.append(
                {
                    "rule": new_by_signature[signature],
                    "old": old_evidence,
                    "new": new_evidence,
                }
            )
    return {
        "only_old": only_old,
        "only_new": only_new,
        "expression_changes": [],
        "scope_changes": scope_changes,
        "evidence_changes": evidence_changes,
    }


def run_shadow(snapshot_path: Path | str) -> dict[str, Any]:
    path = Path(snapshot_path)
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    old_result = resolve_extraction_version("legacy-v1").extractor.extract(
        _request(
            snapshot,
            version="legacy-v1",
            model=ScriptedLegacyModel(snapshot["legacy_response"]),
        )
    )
    new_result = resolve_extraction_version(
        "source-unit-v1"
    ).extractor.extract(
        _request(
            snapshot,
            version="source-unit-v1",
            model=ScriptedSourceUnitModel(snapshot["source_unit_model"]),
        )
    )
    new_failure_units = [
        {
            "unit_id": outcome.unit_id,
            "disposition": outcome.disposition,
            "failure_code": outcome.failure_code,
            "failure_message": outcome.failure_message,
            "review_note": outcome.review_note,
        }
        for outcome in new_result.unit_outcomes
        if outcome.disposition == "UNSUPPORTED"
        or outcome.failure_code
    ]
    old_failure_candidates = [
        {
            "candidate_id": candidate.get("candidate_id"),
            "compile_status": candidate.get("compile_status"),
            "compile_reason": candidate.get("compile_reason"),
            "clause_classification": candidate.get(
                "clause_classification"
            ),
        }
        for candidate in old_result.candidates
        if candidate.get("compile_status") not in {"VALID", "PENDING"}
    ]
    diff = _diff(old_result, new_result)
    return {
        "batch_kind": "SHADOW",
        "quality_mode": "FIXTURE",
        "formal_state_mutated": False,
        "formal_batches_modified": [],
        "releases_modified": [],
        "review_status": "PENDING_HUMAN_REVIEW",
        "source_snapshot": {
            key: snapshot[key]
            for key in (
                "snapshot_version",
                "source_baseline",
                "source_release_id",
                "source_document_id",
                "source_chunk_id",
                "source_revision_id",
            )
        },
        "source_snapshot_sha256": hashlib.sha256(
            str(snapshot["source_text"]).encode("utf-8")
        ).hexdigest(),
        "model_mode": "SCRIPTED_FIXTURE",
        "old_version": old_result.extraction_version,
        "new_version": new_result.extraction_version,
        "diff": diff,
        "diff_sha256": _sha256_json(diff),
        "old": {
            "succeeded": old_result.succeeded,
            "rule_count": len(_rules(old_result)),
            "candidate_count": len(old_result.candidates),
            "source_snapshot_sha256": old_result.source_snapshot_sha256,
            "failure": (
                {
                    "code": old_result.failure.code,
                    "message": old_result.failure.message,
                }
                if old_result.failure
                else None
            ),
        },
        "new": {
            "succeeded": new_result.succeeded,
            "rule_count": len(_rules(new_result)),
            "candidate_count": len(new_result.candidates),
            "source_snapshot_sha256": new_result.source_snapshot_sha256,
            "unit_count": new_result.source_unit_count,
            "unit_outcomes": [
                {
                    "unit_id": outcome.unit_id,
                    "disposition": outcome.disposition,
                    "failure_code": outcome.failure_code,
                    "failure_message": outcome.failure_message,
                }
                for outcome in new_result.unit_outcomes
            ],
            "parse_quality_codes": list(
                new_result.source_units.quality_codes
            ),
            "failure": (
                {
                    "code": new_result.failure.code,
                    "message": new_result.failure.message,
                }
                if new_result.failure
                else None
            ),
        },
        "new_failure_units": new_failure_units,
        "old_failure_candidates": old_failure_candidates,
        "notice": (
            "该影子报告使用真实章程快照和脚本化模型边界替身；"
            "不写正式批次、规则集或 release，也不替代真实模型与人工差异核对。"
        ),
    }
