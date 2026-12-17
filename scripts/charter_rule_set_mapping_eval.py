"""Versioned golden evaluator for province rule-set mapping."""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canonical_json import sha256_json  # noqa: E402
from rule_projection import project_rule_template  # noqa: E402


PROVINCE_RULE_SET_MAPPING = "PROVINCE_RULE_SET_MAPPING"
_BINDING_COMPARE_FIELDS = (
    "province",
    "category",
    "batch",
    "status",
    "quality_status",
    "matched_major_codes",
    "matched_major_names",
    "missing_major_names",
    "ambiguous_major_names",
    "blocking_reason",
    "matched_offers",
)


def dataset_identity(manifest: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "dataset_version": manifest.get("dataset_version"),
        "cases_sha256": manifest.get("cases_sha256"),
        "case_count": manifest.get("case_count"),
        "release_id": manifest.get("release_id"),
        "required_coverage_tags": manifest.get(
            "required_coverage_tags"
        ),
        "evaluation_stage": manifest.get("evaluation_stage"),
        "thresholds": manifest.get("thresholds", {}),
    }


def expected_dataset_sha256(manifest: Mapping[str, Any]) -> str:
    return sha256_json(dataset_identity(manifest))


@dataclass(frozen=True)
class CharterRuleSetMappingDataset:
    path: Path
    manifest: dict[str, Any]
    cases: tuple[dict[str, Any], ...]
    cases_sha256: str
    dataset_sha256: str


def load_mapping_dataset(
    path: Path | str,
) -> CharterRuleSetMappingDataset:
    dataset_path = Path(path)
    manifest = json.loads(
        (dataset_path / "manifest.json").read_text(encoding="utf-8")
    )
    cases_bytes = (
        dataset_path / str(manifest.get("cases_file") or "")
    ).read_bytes()
    cases = tuple(
        json.loads(line)
        for line in cases_bytes.decode("utf-8").splitlines()
        if line.strip()
    )
    if manifest.get("immutable") is not True:
        raise ValueError("RULE_SET_MAPPING_DATASET_NOT_IMMUTABLE")
    cases_sha256 = hashlib.sha256(cases_bytes).hexdigest()
    if manifest.get("cases_sha256") != cases_sha256:
        raise ValueError("RULE_SET_MAPPING_CASES_SHA256_MISMATCH")
    if int(manifest.get("case_count") or -1) != len(cases):
        raise ValueError("RULE_SET_MAPPING_CASE_COUNT_MISMATCH")
    if (
        manifest.get("evaluation_stage")
        != PROVINCE_RULE_SET_MAPPING
    ):
        raise ValueError("RULE_SET_MAPPING_EVALUATION_STAGE_INVALID")
    case_ids = [str(case.get("case_id") or "") for case in cases]
    if any(not case_id for case_id in case_ids):
        raise ValueError("RULE_SET_MAPPING_CASE_ID_MISSING")
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("RULE_SET_MAPPING_CASE_ID_DUPLICATE")
    for case in cases:
        if "source_text" in case:
            raise ValueError(
                "RULE_SET_MAPPING_EXTRACTION_INPUT_FORBIDDEN:"
                + str(case.get("case_id") or "")
            )
        if not isinstance(case.get("template"), dict):
            raise ValueError(
                "RULE_SET_MAPPING_TEMPLATE_MISSING:"
                + str(case.get("case_id") or "")
            )
        if not isinstance(case.get("plan_rows"), list) or not case[
            "plan_rows"
        ]:
            raise ValueError(
                "RULE_SET_MAPPING_PLAN_ROWS_MISSING:"
                + str(case.get("case_id") or "")
            )
    dataset_sha256 = str(manifest.get("dataset_sha256") or "")
    if dataset_sha256 != expected_dataset_sha256(manifest):
        raise ValueError(
            "RULE_SET_MAPPING_DATASET_SHA256_MISMATCH"
        )
    return CharterRuleSetMappingDataset(
        path=dataset_path,
        manifest=manifest,
        cases=cases,
        cases_sha256=cases_sha256,
        dataset_sha256=dataset_sha256,
    )


def _sorted_strings(values: Any) -> list[str]:
    return sorted(
        {
            str(value)
            for value in values or ()
            if str(value)
        }
    )


def _normalized_offers(values: Any) -> list[dict[str, str]]:
    offers = [
        {
            "major_group": str(item.get("major_group") or ""),
            "major_code": str(item.get("major_code") or ""),
            "major_name": str(item.get("major_name") or ""),
        }
        for item in values or ()
        if isinstance(item, Mapping)
    ]
    return sorted(
        offers,
        key=lambda item: (
            item["major_group"],
            item["major_code"],
            item["major_name"],
        ),
    )


def _normalize_binding(binding: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "province": str(binding.get("province") or ""),
        "category": str(binding.get("category") or ""),
        "batch": str(binding.get("batch") or ""),
        "status": str(binding.get("status") or ""),
        "quality_status": str(
            binding.get("quality_status") or ""
        ),
        "matched_major_codes": _sorted_strings(
            binding.get("matched_major_codes")
        ),
        "matched_major_names": _sorted_strings(
            binding.get("matched_major_names")
        ),
        "missing_major_names": _sorted_strings(
            binding.get("missing_major_names")
        ),
        "ambiguous_major_names": _sorted_strings(
            binding.get("ambiguous_major_names")
        ),
        "blocking_reason": str(
            binding.get("blocking_reason") or ""
        ),
        "matched_offers": _normalized_offers(
            binding.get("matched_offers")
        ),
    }


def _binding_sort_key(binding: Mapping[str, Any]) -> tuple[str, str, str]:
    return (
        str(binding.get("province") or ""),
        str(binding.get("category") or ""),
        str(binding.get("batch") or ""),
    )


def _evaluate_mapping_case(
    case: Mapping[str, Any],
    manifest: Mapping[str, Any],
) -> dict[str, Any]:
    rule_set_id = str(
        case.get("rule_set_id")
        or manifest.get("rule_set_id")
        or ""
    )
    result = project_rule_template(
        dict(case["template"]),
        rule_set_id=rule_set_id,
        plan_rows=[dict(row) for row in case["plan_rows"]],
    )
    actual_bindings = sorted(
        (
            _normalize_binding(binding)
            for binding in result.get("bindings") or ()
        ),
        key=_binding_sort_key,
    )
    expected = case.get("expected") or {}
    expected_bindings = sorted(
        (
            {
                field: (
                    _normalized_offers(
                        binding.get(field)
                    )
                    if field == "matched_offers"
                    else _sorted_strings(binding.get(field))
                    if field
                    in {
                        "matched_major_codes",
                        "matched_major_names",
                        "missing_major_names",
                        "ambiguous_major_names",
                    }
                    else str(binding.get(field) or "")
                )
                for field in _BINDING_COMPARE_FIELDS
            }
            for binding in expected.get("bindings") or ()
        ),
        key=_binding_sort_key,
    )
    failures: list[dict[str, Any]] = []
    if actual_bindings != expected_bindings:
        failures.append(
            {
                "kind": "BINDINGS_MISMATCH",
                "expected": expected_bindings,
                "actual": actual_bindings,
            }
        )
    expected_deferred = list(expected.get("deferred") or ())
    actual_deferred = list(result.get("deferred") or ())
    if actual_deferred != expected_deferred:
        failures.append(
            {
                "kind": "DEFERRED_MISMATCH",
                "expected": expected_deferred,
                "actual": actual_deferred,
            }
        )
    return {
        "case_id": str(case["case_id"]),
        "description": str(case.get("description") or ""),
        "binding_count": len(actual_bindings),
        "bindings": actual_bindings,
        "deferred": actual_deferred,
        "failures": failures,
        "passed": not failures,
    }


def evaluate_mapping_dataset(
    dataset: CharterRuleSetMappingDataset,
) -> dict[str, Any]:
    case_results = [
        _evaluate_mapping_case(case, dataset.manifest)
        for case in dataset.cases
    ]
    failed_case_ids = [
        result["case_id"]
        for result in case_results
        if not result["passed"]
    ]
    pass_rate = (
        1.0
        if not case_results
        else (
            len(case_results) - len(failed_case_ids)
        )
        / len(case_results)
    )
    threshold = float(
        (dataset.manifest.get("thresholds") or {}).get(
            "case_pass_rate_min",
            1.0,
        )
    )
    if failed_case_ids or pass_rate < threshold:
        gate_status = "FAILED_QUALITY"
    elif dataset.manifest.get("owner_status") != "SIGNED_OFF":
        gate_status = "BLOCKED_PENDING_SIGNOFF"
    else:
        gate_status = "PASS"
    return {
        "dataset_version": dataset.manifest["dataset_version"],
        "dataset_sha256": dataset.dataset_sha256,
        "cases_sha256": dataset.cases_sha256,
        "dataset_identity": dataset_identity(dataset.manifest),
        "owner_status": dataset.manifest.get("owner_status"),
        "evaluation_stage": PROVINCE_RULE_SET_MAPPING,
        "metrics": {
            "case_count": len(case_results),
            "passed_case_count": (
                len(case_results) - len(failed_case_ids)
            ),
            "case_pass_rate": pass_rate,
        },
        "case_results": case_results,
        "failed_case_ids": failed_case_ids,
        "threshold_failures": (
            ["case_pass_rate"]
            if pass_rate < threshold
            else []
        ),
        "gate_status": gate_status,
    }
