"""Versioned charter rule-extraction golden set loader and evaluator."""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DATASET_VERSION = "charter-rule-extraction-v1"
SCHOOL_LEVEL_RULE_EXTRACTION = "SCHOOL_LEVEL_RULE_EXTRACTION"
LEGACY_FULL_RULE_CANDIDATE = "FULL_RULE_CANDIDATE"
EVALUATION_MODE_FIXTURE = "FIXTURE"
EVALUATION_MODE_REAL_MODEL = "REAL_MODEL"
EVALUATION_MODES = frozenset(
    {EVALUATION_MODE_FIXTURE, EVALUATION_MODE_REAL_MODEL}
)
MAPPING_INPUT_FIELDS = frozenset(
    {"categories", "provinces", "batches", "plan_rows"}
)
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
ORCHESTRATOR_DIR = ROOT / "services" / "orchestrator"
PB_DIR = ORCHESTRATOR_DIR / "pb"
for path in (PB_DIR, ORCHESTRATOR_DIR, SCRIPTS_DIR):
    if str(path) in sys.path:
        sys.path.remove(str(path))
    sys.path.insert(0, str(path))

from charter_rule_extraction import (  # noqa: E402
    SOURCE_UNIT_SCHEMA_KEY,
    CharterRuleExtractionPolicy,
    CharterRuleExtractionRequest,
    EnrollmentPlanSnapshot,
    ParsedCharter,
    RuleModelOutputMalformed,
    RuleModelOutputTruncated,
    RuleModelSchemaRejected,
    RuleModelTimeout,
    resolve_extraction_version,
)
from charter_clause_context_contract import (  # noqa: E402
    CLAUSE_CONTEXT_GROUPING_VERSION_V3,
    CLAUSE_CONTEXT_GROUPING_VERSIONS,
    clause_context_grouping_version_for,
    normalize_clause_context_max_input_chars,
    requires_complete_clause_contexts,
)
from charter_clause_context import build_clause_contexts  # noqa: E402
from charter_clause_context_fallback import (  # noqa: E402
    CONTEXT_SIZE_FALLBACK,
    CONTEXT_SIZE_PARENT_TOO_LARGE,
    CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE,
    CONTEXT_SIZE_UNSPLITTABLE,
)
from charter_rule_semantics import rule_identity_signature  # noqa: E402
from charter_rule_prefilter import (  # noqa: E402
    PREFILTER_MODE_DISABLED,
    PREFILTER_MODE_SHADOW,
)
from charter_rule_source_units import (  # noqa: E402
    HARD_CUE_INVENTORY_VERSION,
)
from canonical_json import sha256_json  # noqa: E402
from import_rule_extraction_candidates import (  # noqa: E402
    DEFAULT_PROFILE_FIELDS,
)
from province_adapter import load_province_adapter  # noqa: E402


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


DATASET_IDENTITY_REQUIRED_KEYS = (
    "dataset_version",
    "cases_sha256",
    "case_count",
    "document_count",
    "release_id",
    "required_coverage_tags",
    "extraction_versions",
    "prompt_version",
    "schema_version",
    "unitization_version",
    "hard_cue_inventory_version",
)
DATASET_IDENTITY_OPTIONAL_KEYS = (
    "partition_policy_version",
    "case_partitions",
    "evaluation_stage",
    "prompt_key",
    "schema_key",
    "prefilter_prompt_key",
    "prefilter_prompt_version",
    "prefilter_schema_key",
    "prefilter_schema_version",
    "prefilter_route_version",
    "prefilter_min_confidence",
)


def dataset_identity(manifest: dict[str, Any]) -> dict[str, Any]:
    identity = {
        key: manifest.get(key)
        for key in DATASET_IDENTITY_REQUIRED_KEYS
    }
    for key in DATASET_IDENTITY_OPTIONAL_KEYS:
        if key in manifest:
            identity[key] = manifest.get(key)
    if "clause_context_grouping_version" in manifest:
        identity["clause_context_grouping_version"] = manifest.get(
            "clause_context_grouping_version"
        )
    if "clause_context_max_input_chars" in manifest:
        identity["clause_context_max_input_chars"] = manifest.get(
            "clause_context_max_input_chars"
        )
    identity["thresholds"] = manifest.get("thresholds", {})
    return identity


def expected_dataset_sha256(manifest: dict[str, Any]) -> str:
    return sha256_json(dataset_identity(manifest))


def _clause_context_grouping_version(
    manifest: dict[str, Any],
    extraction_version: str,
) -> str:
    configured = str(
        manifest.get("clause_context_grouping_version") or ""
    ).strip()
    if (
        configured
        and configured not in CLAUSE_CONTEXT_GROUPING_VERSIONS
    ):
        raise ValueError(
            "CHARTER_RULE_GOLDEN_GROUPING_VERSION_INVALID"
        )
    if configured:
        return configured
    if requires_complete_clause_contexts(extraction_version):
        return clause_context_grouping_version_for(
            extraction_version
        )
    return ""


@dataclass(frozen=True)
class CharterRuleExtractionDataset:
    path: Path
    manifest: dict[str, Any]
    cases: tuple[dict[str, Any], ...]
    cases_sha256: str
    dataset_sha256: str


class ScriptedSourceUnitModel:
    def __init__(self, script: dict[str, Any]) -> None:
        self.script = script
        self.responses = script.get("units") or {}
        self.default = script.get("default") or {
            "disposition": "NOT_RELEVANT",
            "rules": [],
            "review_note": "与报考资格无关。",
        }
        self.failures = [
            dict(item)
            for item in script.get("injected_failures") or []
        ]
        self.requests = []

    def extract_units(self, request):
        self.requests.append(request)
        for injected in self.failures:
            if int(injected.get("times") or 0) <= 0:
                continue
            if len(request.units) < int(injected.get("min_units") or 0):
                continue
            injected["times"] = int(injected["times"]) - 1
            kind = str(injected.get("kind") or "")
            factory = {
                "schema_reject": RuleModelSchemaRejected,
                "timeout": RuleModelTimeout,
                "truncated": RuleModelOutputTruncated,
                "malformed": RuleModelOutputMalformed,
            }.get(kind)
            if factory is not None:
                raise factory(kind)
            if kind == "missing_unit":
                return self._response(request, omit_last=True)
            if kind == "duplicate_unit":
                response = self._response(request)
                response["units"].append(dict(response["units"][0]))
                return response
        return self._response(request)

    def _response(
        self,
        request,
        *,
        omit_last: bool = False,
    ) -> dict[str, Any]:
        units = []
        source_units = request.units[:-1] if omit_last else request.units
        for unit in source_units:
            selected = self.default
            for marker, response in self.responses.items():
                if marker in unit.text:
                    selected = response
                    break
            item = json.loads(json.dumps(selected))
            item["unit_id"] = unit.unit_id
            item = _replace_unit_placeholder(
                item,
                unit.unit_id,
                {
                    requested.text: requested.unit_id
                    for requested in request.units
                },
            )
            item.setdefault("rules", [])
            item.setdefault("review_note", "")
            units.append(item)
        return {"units": units}


class _RecordingRuleModel:
    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.requests: list[Any] = []

    def extract_units(self, request: Any) -> Mapping[str, Any]:
        self.requests.append(request)
        return self._inner.extract_units(request)

    def extract(self, request: Any) -> Mapping[str, Any]:
        return self._inner.extract(request)


def _replace_unit_placeholder(
    value: Any,
    unit_id: str,
    unit_ids_by_text: dict[str, str] | None = None,
) -> Any:
    if isinstance(value, str):
        if value == "__UNIT__":
            return unit_id
        if value.startswith("__UNIT:") and value.endswith("__"):
            marker = value[len("__UNIT:") : -2]
            for text, matched_unit_id in (unit_ids_by_text or {}).items():
                if marker in text:
                    return matched_unit_id
        return value
    if isinstance(value, list):
        return [
            _replace_unit_placeholder(item, unit_id, unit_ids_by_text)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            key: _replace_unit_placeholder(
                item,
                unit_id,
                unit_ids_by_text,
            )
            for key, item in value.items()
        }
    return value


def load_dataset(path: Path | str) -> CharterRuleExtractionDataset:
    dataset_path = Path(path)
    manifest = json.loads(
        (dataset_path / "manifest.json").read_text(encoding="utf-8")
    )
    cases_path = dataset_path / str(manifest.get("cases_file") or "")
    cases_bytes = cases_path.read_bytes()
    cases = tuple(
        json.loads(line)
        for line in cases_bytes.decode("utf-8").splitlines()
        if line.strip()
    )
    cases_sha256 = _sha256_bytes(cases_bytes)
    if manifest.get("immutable") is not True:
        raise ValueError("CHARTER_RULE_GOLDEN_DATASET_NOT_IMMUTABLE")
    if manifest.get("cases_sha256") != cases_sha256:
        raise ValueError("CHARTER_RULE_GOLDEN_CASES_SHA256_MISMATCH")
    if int(manifest.get("case_count") or -1) != len(cases):
        raise ValueError("CHARTER_RULE_GOLDEN_CASE_COUNT_MISMATCH")
    document_count = len(
        {str(case.get("document_id") or "") for case in cases}
    )
    if int(manifest.get("document_count") or -1) != document_count:
        raise ValueError("CHARTER_RULE_GOLDEN_DOCUMENT_COUNT_MISMATCH")
    case_ids = [str(case.get("case_id") or "") for case in cases]
    if any(not case_id for case_id in case_ids):
        raise ValueError("CHARTER_RULE_GOLDEN_CASE_ID_MISSING")
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("CHARTER_RULE_GOLDEN_CASE_ID_DUPLICATE")
    for case in cases:
        if case.get("evaluation_modes") is not None:
            case_supports_evaluation_mode(
                case,
                EVALUATION_MODE_FIXTURE,
            )
    _validate_evaluation_stage(manifest, cases)
    manifest_versions = {
        str(version)
        for version in manifest.get("extraction_versions") or ()
        if str(version).strip()
    }
    configured_grouping_version = str(
        manifest.get("clause_context_grouping_version") or ""
    ).strip()
    if (
        configured_grouping_version
        and configured_grouping_version
        not in CLAUSE_CONTEXT_GROUPING_VERSIONS
    ):
        raise ValueError(
            "CHARTER_RULE_GOLDEN_GROUPING_VERSION_INVALID"
        )
    if manifest_versions:
        for case in cases:
            version = str(
                case.get("extraction_version")
                or _default_extraction_version(manifest)
            )
            if version not in manifest_versions:
                raise ValueError(
                    "CHARTER_RULE_GOLDEN_EXTRACTION_VERSION_MISMATCH"
                )
        if len(manifest_versions) == 1:
            only_version = next(iter(manifest_versions))
            expected_grouping_version = (
                clause_context_grouping_version_for(only_version)
                if requires_complete_clause_contexts(only_version)
                else ""
            )
            if (
                expected_grouping_version
                == CLAUSE_CONTEXT_GROUPING_VERSION_V3
                and configured_grouping_version
                != expected_grouping_version
            ) or (
                configured_grouping_version
                and configured_grouping_version
                != expected_grouping_version
            ):
                raise ValueError(
                    "CHARTER_RULE_GOLDEN_GROUPING_VERSION_MISMATCH"
                )
    partitions = {
        case_id: _case_partition(case, manifest)
        for case_id, case in zip(case_ids, cases, strict=True)
    }
    if any(
        partition not in {"DEBUG", "HOLDOUT"}
        for partition in partitions.values()
    ):
        raise ValueError("CHARTER_RULE_GOLDEN_PARTITION_INVALID")
    if manifest.get("owner_status") == "SIGNED_OFF" and not {
        "DEBUG",
        "HOLDOUT",
    }.issubset(set(partitions.values())):
        raise ValueError("CHARTER_RULE_GOLDEN_PARTITIONS_INCOMPLETE")
    expected_sha256 = expected_dataset_sha256(manifest)
    dataset_sha256 = str(manifest.get("dataset_sha256") or "")
    if dataset_sha256 != expected_sha256:
        raise ValueError("CHARTER_RULE_GOLDEN_DATASET_SHA256_MISMATCH")
    return CharterRuleExtractionDataset(
        path=dataset_path,
        manifest=manifest,
        cases=cases,
        cases_sha256=cases_sha256,
        dataset_sha256=dataset_sha256,
    )


def _validate_evaluation_stage(
    manifest: dict[str, Any],
    cases: tuple[dict[str, Any], ...],
) -> None:
    if (
        manifest.get("evaluation_stage")
        != SCHOOL_LEVEL_RULE_EXTRACTION
    ):
        return
    for case in cases:
        forbidden = sorted(MAPPING_INPUT_FIELDS.intersection(case))
        if forbidden:
            raise ValueError(
                "CHARTER_RULE_GOLDEN_MAPPING_INPUT_FORBIDDEN:"
                f"{case.get('case_id')}:"
                + ",".join(forbidden)
            )
        for rule in case.get("expected_rules") or ():
            rule_mapping_fields = [
                key
                for key in (
                    "expected_offers",
                    "expected_scope_status",
                )
                if key in rule
            ]
            if rule_mapping_fields:
                raise ValueError(
                    "CHARTER_RULE_GOLDEN_MAPPING_INPUT_FORBIDDEN:"
                    f"{case.get('case_id')}:"
                    + ",".join(rule_mapping_fields)
                )


def _case_partition(
    case: dict[str, Any],
    manifest: dict[str, Any],
) -> str:
    mapping = manifest.get("case_partitions")
    if isinstance(mapping, dict):
        configured = mapping.get(str(case.get("case_id") or ""))
        if configured:
            return str(configured).strip().upper()
    return str(case.get("partition") or "DEBUG").strip().upper()


def _default_extraction_version(manifest: dict[str, Any]) -> str:
    versions = [
        str(version)
        for version in manifest.get("extraction_versions") or ()
        if str(version).strip()
    ]
    if len(versions) == 1:
        return versions[0]
    return "source-unit-v1"


def case_supports_evaluation_mode(
    case: dict[str, Any],
    mode: str,
) -> bool:
    normalized_mode = str(mode or "").strip().upper()
    if normalized_mode not in EVALUATION_MODES:
        raise ValueError("CHARTER_RULE_GOLDEN_EVALUATION_MODE_INVALID")
    raw_modes = case.get("evaluation_modes")
    if raw_modes is None:
        return True
    if not isinstance(raw_modes, list) or not raw_modes:
        raise ValueError(
            "CHARTER_RULE_GOLDEN_EVALUATION_MODES_INVALID:"
            f"{case.get('case_id')}"
        )
    normalized_modes = {
        str(value or "").strip().upper() for value in raw_modes
    }
    if (
        "" in normalized_modes
        or any(value not in EVALUATION_MODES for value in normalized_modes)
        or len(normalized_modes) != len(raw_modes)
    ):
        raise ValueError(
            "CHARTER_RULE_GOLDEN_EVALUATION_MODES_INVALID:"
            f"{case.get('case_id')}"
        )
    return normalized_mode in normalized_modes


def _build_request(
    case: dict[str, Any],
    manifest: dict[str, Any],
    model: Any,
    *,
    prefilter_model=None,
    prefilter_policy: dict[str, Any] | None = None,
) -> CharterRuleExtractionRequest:
    school_level = (
        manifest.get("evaluation_stage")
        == SCHOOL_LEVEL_RULE_EXTRACTION
    )
    plan_rows = (
        ()
        if school_level
        else tuple(case.get("plan_rows") or ())
    )
    source_text = str(case.get("source_text") or "")
    extraction_version = str(
        case.get("extraction_version")
        or _default_extraction_version(manifest)
    )
    prompt_version = str(
        case.get("prompt_version") or manifest["prompt_version"]
    )
    schema_key = str(
        case.get("schema_key")
        or manifest.get("schema_key")
        or SOURCE_UNIT_SCHEMA_KEY
    )
    schema_version = str(
        case.get("schema_version") or manifest["schema_version"]
    )
    parse_structure = case.get("parse_structure")
    parse_structure_sha256 = ""
    if isinstance(parse_structure, dict):
        parse_structure_sha256 = sha256_json(parse_structure)
    prefilter = dict(prefilter_policy or {})
    return CharterRuleExtractionRequest(
        charter=ParsedCharter(
            source_revision_id=str(case["document_id"]),
            title=str(case.get("title") or "规则抽取 golden case"),
            school_name=str(case.get("school_name") or "测试大学"),
            school_id=str(case.get("school_id") or "golden-school"),
            university_id=int(case.get("university_id") or 1001),
            application_year=int(case.get("application_year") or 2025),
            provinces=(
                ()
                if school_level
                else tuple(case.get("provinces") or ("湖南",))
            ),
            categories=(
                ()
                if school_level
                else tuple(
                    case.get("categories") or ("物理类", "历史类")
                )
            ),
            batches=(
                ()
                if school_level
                else tuple(case.get("batches") or ("本科批",))
            ),
            text=source_text,
            parse_structure=parse_structure,
            parse_structure_sha256=parse_structure_sha256,
        ),
        plan=EnrollmentPlanSnapshot(
            rows=plan_rows,
            province_adapter=(
                None
                if school_level
                else load_province_adapter("湖南", 2025)
            ),
        ),
        policy=CharterRuleExtractionPolicy(
            version=extraction_version,
            extraction_skill="按规则来源单元完整提取，并给出逐字证据。",
            profile_fields=dict(DEFAULT_PROFILE_FIELDS),
            max_units_per_request=int(
                case.get("max_units_per_request") or 12
            ),
            clause_context_max_input_chars=(
                normalize_clause_context_max_input_chars(
                    case.get("clause_context_max_input_chars")
                    or manifest.get(
                        "clause_context_max_input_chars"
                    )
                )
            ),
            prompt_version=prompt_version,
            schema_key=schema_key,
            schema_version=schema_version,
            hard_cue_inventory_version=str(
                case.get("hard_cue_inventory_version")
                or manifest.get("hard_cue_inventory_version")
                or HARD_CUE_INVENTORY_VERSION
            ),
            prefilter_mode=str(
                prefilter.get("prefilter_mode")
                or PREFILTER_MODE_DISABLED
            ),
            prefilter_prompt_version=str(
                prefilter.get("prefilter_prompt_version") or ""
            ),
            prefilter_schema_version=str(
                prefilter.get("prefilter_schema_version") or ""
            ),
            prefilter_route_version=str(
                prefilter.get("prefilter_route_version") or ""
            ),
            prefilter_attestation_id=str(
                prefilter.get("prefilter_attestation_id") or ""
            ),
        ),
        rule_model=model,
        prefilter_model=prefilter_model,
    )


def _rule_signature(
    rule: dict[str, Any],
    source_unit_to_group: dict[str, str] | None = None,
) -> tuple[str, ...]:
    signature = rule_identity_signature(rule)
    if source_unit_to_group is None:
        return signature
    evidence_group = tuple(
        sorted(
            {
                source_unit_to_group.get(
                    str(item.get("source_unit_id") or ""),
                    "",
                )
                for item in rule.get("evidence") or ()
                if isinstance(item, dict)
                and source_unit_to_group.get(
                    str(item.get("source_unit_id") or "")
                )
            }
        )
    )
    return (*signature, evidence_group)


def _candidate_offers(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    compilation = candidate.get("scope_compilation")
    if not isinstance(compilation, dict):
        return []
    return [
        {
            "major_group": str(offer.get("major_group") or ""),
            "major_code": str(offer.get("major_code") or ""),
            "major_name": str(offer.get("major_name") or ""),
            "category": str(offer.get("category") or ""),
            "batch": str(offer.get("batch") or ""),
        }
        for offer in compilation.get("offers") or ()
        if isinstance(offer, dict)
    ]


def _expected_offers(rule: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            key: str(offer.get(key) or "")
            for key in (
                "category",
                "batch",
                "major_group",
                "major_code",
                "major_name",
            )
        }
        for offer in rule.get("expected_offers") or ()
        if isinstance(offer, dict)
    ]


def _normalized_offers(
    offers: list[dict[str, Any]],
) -> tuple[tuple[str, ...], ...]:
    return tuple(
        sorted(
            tuple(
                offer.get(key, "")
                for key in (
                    "category",
                    "batch",
                    "major_group",
                    "major_code",
                    "major_name",
                )
            )
            for offer in offers
        )
    )


def _evidence_matches(
    expected: dict[str, Any],
    actual: dict[str, Any],
    source_unit_text: str,
) -> bool:
    if str(expected.get("role") or "") != str(actual.get("role") or ""):
        return False
    if str(expected.get("quote") or "") != str(actual.get("quote") or ""):
        return False
    marker = str(expected.get("source_unit_text_contains") or "")
    if not marker or marker not in source_unit_text:
        return False
    if "start_offset" not in expected or "end_offset" not in expected:
        return False
    start_offset = int(expected["start_offset"])
    end_offset = int(expected["end_offset"])
    actual_start = actual.get("start_offset")
    actual_end = actual.get("end_offset")
    if (
        actual_start is None
        or actual_end is None
        or int(actual_start) != start_offset
        or int(actual_end) != end_offset
        or source_unit_text[start_offset:end_offset]
        != str(actual.get("quote") or "")
    ):
        return False
    expected_source = str(expected.get("source_text") or "")
    if expected_source and expected_source not in source_unit_text:
        return False
    return True


def _clause_context_report(
    context: Any,
    source_unit_by_id: dict[str, str],
) -> dict[str, Any]:
    return {
        "context_id": context.context_id,
        "grouping_version": context.grouping_version,
        "grouping_basis": context.grouping_basis,
        "source_section": context.source_section,
        "start": context.start,
        "end": context.end,
        "text_sha256": context.text_sha256,
        "members": [
            {
                "unit_id": member.unit_id,
                "ordinal": index,
                "text": source_unit_by_id.get(member.unit_id, ""),
                "text_sha256": member.text_sha256,
                "unit_type": member.unit_type,
                "unit_role": member.unit_role,
            }
            for index, member in enumerate(context.members)
        ],
    }


def _expected_clause_context_matches(
    expected: dict[str, Any],
    actual: dict[str, Any],
) -> bool:
    for key in (
        "grouping_version",
        "grouping_basis",
        "source_section",
    ):
        if key in expected and str(expected.get(key) or "") != str(
            actual.get(key) or ""
        ):
            return False
    members = list(actual.get("members") or ())
    if (
        "member_count" in expected
        and len(members) != int(expected.get("member_count") or 0)
    ):
        return False
    markers = expected.get("member_text_contains")
    if markers is not None:
        if not isinstance(markers, list) or len(markers) != len(members):
            return False
        for marker, member in zip(markers, members, strict=True):
            if str(marker) not in str(member.get("text") or ""):
                return False
    return True


def _normalized_scope_item(
    item: dict[str, Any],
) -> dict[str, Any]:
    return {
        "relation": str(item.get("relation") or ""),
        "source_name": str(item.get("source_name") or ""),
        "inherits_from": str(item.get("inherits_from") or ""),
        "proposer": str(item.get("proposer") or ""),
        "resolved_rule_keys": sorted(
            str(value)
            for value in item.get("resolved_rule_keys") or ()
        ),
    }


def _expected_scope_items_match(
    expected_items: list[dict[str, Any]],
    actual_items: list[dict[str, Any]],
) -> bool:
    if len(expected_items) != len(actual_items):
        return False
    remaining = [
        _normalized_scope_item(item)
        for item in actual_items
        if isinstance(item, dict)
    ]
    for expected in expected_items:
        if not isinstance(expected, dict):
            return False
        match_index = next(
            (
                index
                for index, actual in enumerate(remaining)
                if all(
                    actual.get(key)
                    == (
                        sorted(
                            str(value)
                            for value in expected.get(key) or ()
                        )
                        if key == "resolved_rule_keys"
                        else str(expected.get(key) or "")
                    )
                    for key in expected
                    if key
                    in {
                        "relation",
                        "source_name",
                        "inherits_from",
                        "proposer",
                        "resolved_rule_keys",
                    }
                )
            ),
            None,
        )
        if match_index is None:
            return False
        remaining.pop(match_index)
    return not remaining


def _rule_report_summary(
    candidate: dict[str, Any],
) -> dict[str, Any]:
    rule = candidate.get("normalized_rule")
    rule = rule if isinstance(rule, dict) else {}
    return {
        "rule_key": str(rule.get("rule_key") or ""),
        "rule_type": str(rule.get("rule_type") or ""),
        "scope_basis": str(rule.get("scope_basis") or ""),
        "major_names": sorted(
            str(value) for value in rule.get("major_names") or ()
        ),
        "excluded_major_names": sorted(
            str(value)
            for value in rule.get("excluded_major_names") or ()
        ),
        "major_scope_items": [
            _normalized_scope_item(dict(item))
            for item in rule.get("major_scope_items") or ()
            if isinstance(item, dict)
        ],
        "evidence": [
            {
                "source_unit_id": str(
                    item.get("source_unit_id") or ""
                ),
                "role": str(item.get("role") or ""),
                "quote": str(item.get("quote") or ""),
                "start_offset": item.get("start_offset"),
                "end_offset": item.get("end_offset"),
            }
            for item in rule.get("evidence") or ()
            if isinstance(item, dict)
        ],
        "compile_status": str(
            candidate.get("compile_status") or ""
        ),
        "compile_reason": str(
            candidate.get("compile_reason") or ""
        ),
    }


def _evaluate_case(
    case: dict[str, Any],
    manifest: dict[str, Any],
    *,
    rule_model_factory=None,
    prefilter_model_factory=None,
    prefilter_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_model = (
        rule_model_factory(case)
        if rule_model_factory is not None
        else ScriptedSourceUnitModel(
            case.get("scripted_model_responses") or {}
        )
    )
    model = _RecordingRuleModel(raw_model)
    prefilter_model = (
        prefilter_model_factory(case)
        if prefilter_model_factory is not None
        else None
    )
    extraction_version = str(
        case.get("extraction_version")
        or _default_extraction_version(manifest)
    )
    request = _build_request(
        case,
        manifest,
        model,
        prefilter_model=prefilter_model,
        prefilter_policy=prefilter_policy,
    )
    result = resolve_extraction_version(
        extraction_version
    ).extractor.extract(request)
    fallback_context_ids: set[str] = set()
    fallback_request_identities: set[tuple[str, int | None]] = set()
    for model_request in model.requests:
        for context in getattr(
            model_request,
            "clause_contexts",
            (),
        ) or ():
            if (
                str(getattr(context, "fallback_reason", "") or "")
                != CONTEXT_SIZE_FALLBACK
            ):
                continue
            context_id = str(
                getattr(context, "context_id", "") or ""
            ).strip()
            if not context_id:
                continue
            fallback_context_ids.add(context_id)
            fallback_request_identities.add(
                (
                    context_id,
                    getattr(context, "split_index", None),
                )
            )
    size_fallback_failure_codes = {
        CONTEXT_SIZE_PARENT_TOO_LARGE,
        CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE,
        CONTEXT_SIZE_UNSPLITTABLE,
    }
    clause_context_size_fallback_failure_count = sum(
        str(outcome.failure_code or "") in size_fallback_failure_codes
        for outcome in result.unit_outcomes
    )
    source_unit_by_id = {
        unit.unit_id: unit.text for unit in result.source_units.units
    }
    source_unit_to_group = {
        unit.unit_id: unit.clause_group_id
        for unit in result.source_units.units
    }
    outcome_by_id = {
        outcome.unit_id: outcome for outcome in result.unit_outcomes
    }
    grouping_version = _clause_context_grouping_version(
        manifest,
        extraction_version,
    )
    built_clause_contexts = ()
    clause_context_reports: list[dict[str, Any]] = []
    clause_context_build_error = ""
    if requires_complete_clause_contexts(extraction_version):
        try:
            built_clause_contexts = build_clause_contexts(
                revision_id=result.source_revision_id,
                full_text=str(case.get("source_text") or ""),
                units=result.source_units.units,
                grouping_version=grouping_version,
            )
            clause_context_reports = [
                _clause_context_report(context, source_unit_by_id)
                for context in built_clause_contexts
            ]
        except ValueError as error:
            clause_context_build_error = str(error)
    failures = []
    if clause_context_build_error:
        failures.append(
            {
                "kind": "CLAUSE_CONTEXT_BUILD_FAILED",
                "message": clause_context_build_error,
            }
        )
    if result.failure is not None:
        failures.append(
            {
                "kind": "EXTRACTION_FAILED",
                "code": result.failure.code,
                "message": result.failure.message,
            }
        )
    expected_failure = str(case.get("expected_failure_code") or "")
    if expected_failure and (
        result.failure is None or result.failure.code != expected_failure
    ):
        failures.append(
            {
                "kind": "FAILURE_CODE_MISMATCH",
                "expected": expected_failure,
                "actual": result.failure.code if result.failure else "",
            }
        )
    expected_unit_count = case.get("expected_unit_count")
    if (
        expected_unit_count is not None
        and int(expected_unit_count) != len(result.unit_outcomes)
    ):
        failures.append(
            {
                "kind": "UNIT_COUNT_MISMATCH",
                "expected": int(expected_unit_count),
                "actual": len(result.unit_outcomes),
            }
        )
    expected_quality_codes = set(case.get("expected_quality_codes") or ())
    if expected_quality_codes != set(result.source_units.quality_codes):
        failures.append(
            {
                "kind": "PARSE_QUALITY_MISMATCH",
                "expected": sorted(expected_quality_codes),
                "actual": list(result.source_units.quality_codes),
            }
        )
    for expected_unit in case.get("expected_units") or ():
        marker = str(expected_unit.get("text_contains") or "")
        expected_disposition = str(
            expected_unit.get("disposition") or ""
        )
        matched_outcomes = [
            outcome
            for unit_id, outcome in outcome_by_id.items()
            if not marker or marker in source_unit_by_id.get(unit_id, "")
        ]
        if not matched_outcomes or any(
            outcome.disposition != expected_disposition
            for outcome in matched_outcomes
        ):
            failures.append(
                {
                    "kind": "UNIT_DISPOSITION",
                    "expected": expected_unit,
                    "actual": [
                        {
                            "unit_id": outcome.unit_id,
                            "disposition": outcome.disposition,
                        }
                        for outcome in matched_outcomes
                    ],
                }
            )
    expected_contexts = list(
        case.get("expected_clause_contexts") or ()
    )
    unmatched_contexts = list(clause_context_reports)
    for expected_context in expected_contexts:
        match_index = next(
            (
                index
                for index, actual_context in enumerate(
                    unmatched_contexts
                )
                if _expected_clause_context_matches(
                    expected_context,
                    actual_context,
                )
            ),
            None,
        )
        if match_index is None:
            failures.append(
                {
                    "kind": "CLAUSE_CONTEXT_MISMATCH",
                    "expected": expected_context,
                    "actual": clause_context_reports,
                }
            )
            continue
        unmatched_contexts.pop(match_index)
    expected_context_count = case.get(
        "expected_clause_context_count"
    )
    if (
        expected_context_count is not None
        and int(expected_context_count)
        != len(clause_context_reports)
    ):
        failures.append(
            {
                "kind": "CLAUSE_CONTEXT_COUNT_MISMATCH",
                "expected": int(expected_context_count),
                "actual": len(clause_context_reports),
            }
        )

    predicted = [
        candidate
        for candidate in result.candidates
        if isinstance(candidate.get("normalized_rule"), dict)
        and (
            not candidate.get("semantic_rule_id")
            or candidate.get("semantic_representative")
        )
    ]
    expected_rules = [
        dict(rule) for rule in case.get("expected_rules") or ()
    ]
    unmatched_predicted = list(range(len(predicted)))
    matched: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for expected_rule in expected_rules:
        signature = _rule_signature(expected_rule)
        match_index = next(
            (
                index
                for index in unmatched_predicted
                if _rule_signature(predicted[index]["normalized_rule"])
                == signature
            ),
            None,
        )
        if match_index is None:
            failures.append(
                {
                    "kind": "RULE_MISSING",
                    "expected": expected_rule,
                }
            )
            continue
        unmatched_predicted.remove(match_index)
        matched.append((expected_rule, predicted[match_index]))

    for index in unmatched_predicted:
        failures.append(
            {
                "kind": "RULE_EXTRA",
                "actual": predicted[index].get("normalized_rule"),
            }
        )

    expected_by_type: dict[str, int] = {}
    matched_by_type: dict[str, int] = {}
    predicted_by_type: dict[str, int] = {}
    scope_by_type: dict[str, int] = {}
    evidence_by_type: dict[str, int] = {}
    for expected_rule in expected_rules:
        rule_type = str(expected_rule.get("rule_type") or "")
        expected_by_type[rule_type] = (
            expected_by_type.get(rule_type, 0) + 1
        )
    for candidate in predicted:
        rule_type = str(
            candidate["normalized_rule"].get("rule_type") or ""
        )
        predicted_by_type[rule_type] = (
            predicted_by_type.get(rule_type, 0) + 1
        )
    scope_matches = 0
    evidence_matches = 0
    high_risk_expected = sum(
        1
        for expected_rule in expected_rules
        if str(expected_rule.get("risk_class") or "") == "HIGH"
        or str(case.get("criticality") or "") == "CRITICAL"
    )
    high_risk_matched = 0
    unsafe_expansion_count = 0
    for expected_rule, candidate in matched:
        scope_compilation = candidate.get("scope_compilation") or {}
        expected_scope_status = str(
            expected_rule.get("expected_scope_status") or ""
        )
        scope_status_matches = (
            not expected_scope_status
            or str(scope_compilation.get("status") or "")
            == expected_scope_status
        )
        offers_match = (
            "expected_offers" not in expected_rule
            or _normalized_offers(
                _expected_offers(expected_rule)
            )
            == _normalized_offers(_candidate_offers(candidate))
        )
        if scope_status_matches and offers_match:
            scope_matches += 1
            rule_type = str(expected_rule.get("rule_type") or "")
            scope_by_type[rule_type] = scope_by_type.get(rule_type, 0) + 1
        else:
            failures.append(
                {
                    "kind": "SCOPE_MISMATCH",
                    "expected_status": expected_scope_status,
                    "actual_status": str(
                        scope_compilation.get("status") or ""
                    ),
                    "expected": _expected_offers(expected_rule),
                    "actual": _candidate_offers(candidate),
                }
            )
        actual_evidence = (
            candidate["normalized_rule"].get("evidence") or []
        )
        required_evidence = expected_rule.get("expected_evidence") or []
        evidence_ok = len(actual_evidence) >= len(required_evidence)
        for expected_evidence_item in required_evidence:
            matching_evidence = [
                item
                for item in actual_evidence
                if _evidence_matches(
                    expected_evidence_item,
                    item,
                    source_unit_by_id.get(
                        str(item.get("source_unit_id") or ""),
                        "",
                    ),
                )
            ]
            if not matching_evidence:
                evidence_ok = False
                failures.append(
                    {
                        "kind": "EVIDENCE_MISMATCH",
                        "expected": expected_evidence_item,
                    }
                )
        if evidence_ok:
            evidence_matches += 1
            rule_type = str(expected_rule.get("rule_type") or "")
            evidence_by_type[rule_type] = (
                evidence_by_type.get(rule_type, 0) + 1
            )
        expected_compile_status = str(
            expected_rule.get("expected_compile_status") or ""
        )
        if (
            expected_compile_status
            and str(candidate.get("compile_status") or "")
            != expected_compile_status
        ):
            failures.append(
                {
                    "kind": "COMPILE_STATUS_MISMATCH",
                    "expected": expected_compile_status,
                    "actual": str(
                        candidate.get("compile_status") or ""
                    ),
                }
            )
        expected_compile_reasons = list(
            expected_rule.get(
                "expected_compile_reason_contains"
            )
            or ()
        )
        compile_reason = str(
            candidate.get("compile_reason") or ""
        )
        for required_reason in expected_compile_reasons:
            if str(required_reason) not in compile_reason:
                failures.append(
                    {
                        "kind": "COMPILE_REASON_MISMATCH",
                        "expected_contains": str(required_reason),
                        "actual": compile_reason,
                    }
                )
        if "expected_scope_items" in expected_rule:
            if not _expected_scope_items_match(
                list(expected_rule.get("expected_scope_items") or ()),
                list(
                    candidate["normalized_rule"].get(
                        "major_scope_items"
                    )
                    or ()
                ),
            ):
                failures.append(
                    {
                        "kind": "SCOPE_ITEMS_MISMATCH",
                        "expected": expected_rule.get(
                            "expected_scope_items"
                        ),
                        "actual": candidate[
                            "normalized_rule"
                        ].get("major_scope_items"),
                    }
                )
        rule_type = str(expected_rule.get("rule_type") or "")
        matched_by_type[rule_type] = matched_by_type.get(rule_type, 0) + 1
        if (
            str(expected_rule.get("risk_class") or "") == "HIGH"
            or str(case.get("criticality") or "") == "CRITICAL"
        ):
            high_risk_matched += 1

    for candidate in predicted:
        rule = candidate.get("normalized_rule") or {}
        if (
            str(rule.get("scope_basis") or "") == "ALL_MAJORS_EXPLICIT"
            and not any(
                str(expected.get("scope_basis") or "")
                == "ALL_MAJORS_EXPLICIT"
                for expected in expected_rules
            )
        ):
            unsafe_expansion_count += 1
        forbidden = {
            str(name) for name in case.get("forbidden_major_names") or ()
        }
        expanded = forbidden & {
            str(offer.get("major_name") or "")
            for offer in _candidate_offers(candidate)
        }
        if expanded:
            unsafe_expansion_count += 1
            failures.append(
                {
                    "kind": "UNSAFE_SCOPE_EXPANSION",
                    "major_names": sorted(expanded),
                }
            )

    predicted_signatures = [
        _rule_signature(
            candidate["normalized_rule"],
            source_unit_to_group,
        )
        for candidate in predicted
    ]
    duplicate_count = len(predicted_signatures) - len(
        set(predicted_signatures)
    )
    injected = bool(
        (case.get("scripted_model_responses") or {}).get(
            "injected_failures"
        )
    )
    unit_closed = bool(result.unit_outcomes) and all(
        outcome.disposition != "UNSUPPORTED"
        for outcome in result.unit_outcomes
    )
    observations = list(
        getattr(result, "prefilter_observations", ())
    )
    prefilter_summary = None
    if observations:
        proposed_safe_skips = {
            str(item.get("unit_id") or "")
            for item in observations
            if item.get("proposed_route") == "SAFE_SKIP"
        }
        rule_unit_ids = {
            outcome.unit_id
            for outcome in result.unit_outcomes
            if outcome.disposition in {"RULE", "ADVISORY"}
            or outcome.rules
            or outcome.advisories
        }
        evidence_unit_ids: set[str] = set()
        for candidate in result.candidates:
            if candidate.get("source_unit_id"):
                evidence_unit_ids.add(
                    str(candidate["source_unit_id"])
                )
            normalized = candidate.get("normalized_rule")
            if not isinstance(normalized, dict):
                continue
            for evidence in normalized.get("evidence") or ():
                if isinstance(evidence, dict) and evidence.get(
                    "source_unit_id"
                ):
                    evidence_unit_ids.add(
                        str(evidence["source_unit_id"])
                    )
        missed_rules = sorted(
            proposed_safe_skips & rule_unit_ids
        )
        missed_evidence = sorted(
            proposed_safe_skips & evidence_unit_ids
        )
        false_skips = sorted(
            set(missed_rules) | set(missed_evidence)
        )
        route_counts: dict[str, int] = {}
        for item in observations:
            route = str(
                item.get("proposed_route") or "BYPASSED"
            )
            route_counts[route] = route_counts.get(route, 0) + 1
        prefilter_summary = {
            "route_counts": route_counts,
            "proposed_safe_skip_count": len(
                proposed_safe_skips
            ),
            "true_safe_skip_count": (
                len(proposed_safe_skips) - len(false_skips)
            ),
            "false_safe_skip_count": len(false_skips),
            "false_safe_skip_unit_ids": false_skips,
            "missed_rule_count": len(missed_rules),
            "missed_rule_unit_ids": missed_rules,
            "missed_evidence_count": len(missed_evidence),
            "missed_evidence_unit_ids": missed_evidence,
            "zero_miss": not false_skips,
            "shadow_consistent": not false_skips,
        }
    candidate_counts_by_unit: dict[str, int] = {}
    for candidate in result.candidates:
        unit_id = str(candidate.get("source_unit_id") or "")
        if not unit_id:
            normalized = candidate.get("normalized_rule")
            if isinstance(normalized, dict):
                unit_id = str(
                    normalized.get("source_unit_id") or ""
                )
        if unit_id:
            candidate_counts_by_unit[unit_id] = (
                candidate_counts_by_unit.get(unit_id, 0) + 1
            )
    source_unit_coverage = []
    for ordinal, unit in enumerate(result.source_units.units):
        outcome = outcome_by_id.get(unit.unit_id)
        source_unit_coverage.append(
            {
                "ordinal": ordinal,
                "unit_id": unit.unit_id,
                "unit_type": unit.unit_type,
                "unit_role": unit.unit_role,
                "source_section": unit.source_section,
                "text_sha256": unit.text_sha256,
                "disposition": (
                    outcome.disposition if outcome else ""
                ),
                "failure_code": (
                    outcome.failure_code if outcome else ""
                ),
                "failure_message": (
                    outcome.failure_message if outcome else ""
                ),
                "disposition_source": (
                    outcome.disposition_source if outcome else ""
                ),
                "candidate_count": candidate_counts_by_unit.get(
                    unit.unit_id,
                    0,
                ),
            }
        )
    failure_units = [
        item
        for item in source_unit_coverage
        if item["disposition"] == "UNSUPPORTED"
        or item["failure_code"]
    ]
    return {
        "case_id": str(case["case_id"]),
        "partition": _case_partition(case, manifest),
        "document_format": str(case.get("document_format") or ""),
        "rule_types": sorted(
            {
                str(rule.get("rule_type") or "")
                for rule in expected_rules
            }
        ),
        "expected_hard_count": len(expected_rules),
        "predicted_count": len(predicted),
        "matched_count": len(matched),
        "expected_by_type": expected_by_type,
        "matched_by_type": matched_by_type,
        "predicted_by_type": predicted_by_type,
        "scope_by_type": scope_by_type,
        "evidence_by_type": evidence_by_type,
        "high_risk_expected_count": high_risk_expected,
        "high_risk_matched_count": high_risk_matched,
        "plan_binding_evaluated": any(
            "expected_offers" in rule
            or "expected_scope_status" in rule
            for rule in expected_rules
        ),
        "scope_matches": scope_matches,
        "evidence_matches": evidence_matches,
        "duplicate_count": duplicate_count,
        "injected_recovery": injected,
        "recovered": injected and not failures and unit_closed,
        "unit_count": len(result.unit_outcomes),
        "closed_unit_count": sum(
            outcome.disposition != "UNSUPPORTED"
            for outcome in result.unit_outcomes
        ),
        "unsafe_scope_expansion_count": unsafe_expansion_count,
        "failures": failures,
        "criticality": str(case.get("criticality") or "NORMAL"),
        "prefilter": prefilter_summary,
        "clause_context_grouping_version": grouping_version,
        "clause_context_count": len(clause_context_reports),
        "clause_context_oversized_count": sum(
            len(context.text)
            > request.policy.clause_context_max_input_chars
            for context in built_clause_contexts
        ),
        "clause_context_size_fallback_count": len(
            fallback_context_ids
        ),
        "clause_context_size_fallback_request_count": len(
            fallback_request_identities
        ),
        "clause_context_size_fallback_failure_count": (
            clause_context_size_fallback_failure_count
        ),
        "clause_contexts": clause_context_reports,
        "source_unit_coverage": source_unit_coverage,
        "failure_units": failure_units,
        "rules": [
            _rule_report_summary(candidate)
            for candidate in predicted
        ],
    }


def _ratio(numerator: int, denominator: int) -> float:
    return 1.0 if denominator == 0 else numerator / denominator


def _metrics_by_rule_type(
    results: list[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    return {
        rule_type: {
            "hard_recall": _ratio(
                sum(
                    result["matched_by_type"].get(rule_type, 0)
                    for result in results
                ),
                sum(
                    result["expected_by_type"].get(rule_type, 0)
                    for result in results
                ),
            ),
            "hard_precision": _ratio(
                sum(
                    result["matched_by_type"].get(rule_type, 0)
                    for result in results
                ),
                sum(
                    result["predicted_by_type"].get(rule_type, 0)
                    for result in results
                ),
            ),
            "scope_accuracy": _ratio(
                sum(
                    result["scope_by_type"].get(rule_type, 0)
                    for result in results
                ),
                sum(
                    result["matched_by_type"].get(rule_type, 0)
                    for result in results
                ),
            ),
            "evidence_span_accuracy": _ratio(
                sum(
                    result["evidence_by_type"].get(rule_type, 0)
                    for result in results
                ),
                sum(
                    result["matched_by_type"].get(rule_type, 0)
                    for result in results
                ),
            ),
        }
        for rule_type in {
            rule_type
            for result in results
            for rule_type in (
                set(result["expected_by_type"])
                | set(result["predicted_by_type"])
            )
        }
    }


def _metrics_by_document_format(
    results: list[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    return {
        document_format: {
            "hard_recall": _ratio(
                sum(result["matched_count"] for result in group),
                sum(result["expected_hard_count"] for result in group),
            ),
            "hard_precision": _ratio(
                sum(result["matched_count"] for result in group),
                sum(result["predicted_count"] for result in group),
            ),
            "scope_accuracy": _ratio(
                sum(result["scope_matches"] for result in group),
                sum(result["matched_count"] for result in group),
            ),
            "evidence_span_accuracy": _ratio(
                sum(result["evidence_matches"] for result in group),
                sum(result["matched_count"] for result in group),
            ),
        }
        for document_format, group in sorted(
            {
                value: [
                    result
                    for result in results
                    if result["document_format"] == value
                ]
                for value in {
                    result["document_format"] for result in results
                }
            }.items()
        )
    }


def _metrics_by_partition(
    results: list[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    return {
        partition: {
            "case_count": len(group),
            "hard_recall": _ratio(
                sum(result["matched_count"] for result in group),
                sum(result["expected_hard_count"] for result in group),
            ),
            "hard_precision": _ratio(
                sum(result["matched_count"] for result in group),
                sum(result["predicted_count"] for result in group),
            ),
            "scope_accuracy": _ratio(
                sum(result["scope_matches"] for result in group),
                sum(result["matched_count"] for result in group),
            ),
            "evidence_span_accuracy": _ratio(
                sum(result["evidence_matches"] for result in group),
                sum(result["matched_count"] for result in group),
            ),
            "high_risk_recall": _ratio(
                sum(
                    result["high_risk_matched_count"]
                    for result in group
                ),
                sum(
                    result["high_risk_expected_count"]
                    for result in group
                ),
            ),
        }
        for partition, group in sorted(
            {
                partition: [
                    result
                    for result in results
                    if result["partition"] == partition
                ]
                for partition in {
                    result["partition"] for result in results
                }
            }.items()
        )
    }


def _threshold_failures(
    metrics: dict[str, Any],
    thresholds: dict[str, Any],
) -> list[str]:
    failures = []
    for key, minimum in (
        ("hard_recall", thresholds.get("hard_recall_min")),
        ("hard_precision", thresholds.get("hard_precision_min")),
        ("scope_accuracy", thresholds.get("scope_accuracy_min")),
        (
            "evidence_span_accuracy",
            thresholds.get("evidence_span_accuracy_min"),
        ),
        ("schema_recovery_rate", thresholds.get("schema_recovery_rate_min")),
        ("unit_closure_rate", thresholds.get("unit_closure_rate_min")),
        (
            "high_risk_recall",
            thresholds.get("high_risk_rule_recall_min"),
        ),
    ):
        if minimum is not None and float(metrics[key]) < float(minimum):
            failures.append(key)
    maximum_duplicate = thresholds.get("duplicate_rate_max")
    if (
        maximum_duplicate is not None
        and float(metrics["duplicate_rate"]) > float(maximum_duplicate)
    ):
        failures.append("duplicate_rate")
    for key, maximum in (
        (
            "unsafe_scope_expansion_count",
            thresholds.get("unsafe_scope_expansion_count_max"),
        ),
        (
            "unlocatable_evidence_count",
            thresholds.get("unlocatable_evidence_count_max"),
        ),
        (
            "unresolved_unit_count",
            thresholds.get("unresolved_unit_count_max"),
        ),
    ):
        if maximum is not None and int(metrics[key]) > int(maximum):
            failures.append(key)
    return failures


def evaluate_dataset(
    dataset: CharterRuleExtractionDataset,
    *,
    rule_model_factory=None,
    prefilter_model_factory=None,
    prefilter_policy: dict[str, Any] | None = None,
    evaluation_mode: str | None = None,
) -> dict[str, Any]:
    normalized_evaluation_mode = (
        str(evaluation_mode or "").strip().upper()
        if evaluation_mode is not None
        else ""
    )
    if (
        normalized_evaluation_mode
        and normalized_evaluation_mode not in EVALUATION_MODES
    ):
        raise ValueError("CHARTER_RULE_GOLDEN_EVALUATION_MODE_INVALID")
    evaluated_cases = tuple(
        case
        for case in dataset.cases
        if not normalized_evaluation_mode
        or case_supports_evaluation_mode(
            case,
            normalized_evaluation_mode,
        )
    )
    evaluated_case_identities = {
        id(case) for case in evaluated_cases
    }
    excluded_case_ids = [
        str(case.get("case_id") or "")
        for case in dataset.cases
        if id(case) not in evaluated_case_identities
    ]
    case_results = [
        _evaluate_case(
            case,
            dataset.manifest,
            rule_model_factory=rule_model_factory,
            prefilter_model_factory=prefilter_model_factory,
            prefilter_policy=prefilter_policy,
        )
        for case in evaluated_cases
    ]
    expected_hard = sum(
        result["expected_hard_count"] for result in case_results
    )
    matched = sum(result["matched_count"] for result in case_results)
    predicted = sum(result["predicted_count"] for result in case_results)
    scope_matches = sum(
        result["scope_matches"] for result in case_results
    )
    evidence_matches = sum(
        result["evidence_matches"] for result in case_results
    )
    duplicate_count = sum(
        result["duplicate_count"] for result in case_results
    )
    recovery_cases = [
        result for result in case_results if result["injected_recovery"]
    ]
    unit_count = sum(result["unit_count"] for result in case_results)
    closed_units = sum(result["closed_unit_count"] for result in case_results)
    high_risk_expected = sum(
        result["high_risk_expected_count"] for result in case_results
    )
    high_risk_matched = sum(
        result["high_risk_matched_count"] for result in case_results
    )
    clause_context_count = sum(
        int(result.get("clause_context_count") or 0)
        for result in case_results
    )
    clause_context_size_fallback_count = sum(
        int(
            result.get(
                "clause_context_size_fallback_count"
            )
            or 0
        )
        for result in case_results
    )
    clause_context_size_fallback_request_count = sum(
        int(
            result.get(
                "clause_context_size_fallback_request_count"
            )
            or 0
        )
        for result in case_results
    )
    clause_context_size_fallback_failure_count = sum(
        int(
            result.get(
                "clause_context_size_fallback_failure_count"
            )
            or 0
        )
        for result in case_results
    )
    clause_context_oversized_count = sum(
        int(result.get("clause_context_oversized_count") or 0)
        for result in case_results
    )
    clause_context_grouping_versions = sorted(
        {
            str(
                result.get(
                    "clause_context_grouping_version"
                )
                or ""
            )
            for result in case_results
            if str(
                result.get(
                    "clause_context_grouping_version"
                )
                or ""
            )
        }
    )
    clause_context_grouping_version = str(
        dataset.manifest.get(
            "clause_context_grouping_version"
        )
        or (
            clause_context_grouping_versions[0]
            if len(clause_context_grouping_versions) == 1
            else ""
        )
    )
    metrics = {
        "hard_recall": _ratio(matched, expected_hard),
        "hard_precision": _ratio(matched, predicted),
        "scope_accuracy": _ratio(scope_matches, matched),
        "evidence_span_accuracy": _ratio(evidence_matches, matched),
        "duplicate_rate": _ratio(duplicate_count, predicted),
        "schema_recovery_rate": _ratio(
            sum(result["recovered"] for result in recovery_cases),
            len(recovery_cases),
        ),
        "unit_closure_rate": _ratio(closed_units, unit_count),
        "high_risk_recall": _ratio(
            high_risk_matched,
            high_risk_expected,
        ),
        "unsafe_scope_expansion_count": sum(
            result["unsafe_scope_expansion_count"]
            for result in case_results
        ),
        "unlocatable_evidence_count": sum(
            failure["kind"] == "EVIDENCE_MISMATCH"
            for result in case_results
            for failure in result["failures"]
        ),
        "unresolved_unit_count": unit_count - closed_units,
        "clause_context_count": clause_context_count,
        "clause_context_size_fallback_count": (
            clause_context_size_fallback_count
        ),
        "clause_context_size_fallback_request_count": (
            clause_context_size_fallback_request_count
        ),
        "clause_context_size_fallback_failure_count": (
            clause_context_size_fallback_failure_count
        ),
        "clause_context_oversized_count": (
            clause_context_oversized_count
        ),
    }
    failed_case_ids = [
        result["case_id"]
        for result in case_results
        if result["failures"]
    ]
    critical_failures = [
        result["case_id"]
        for result in case_results
        if result["failures"] and result["criticality"] == "CRITICAL"
    ]
    safety_failure = bool(
        metrics["high_risk_recall"] < 1.0
        or metrics["unsafe_scope_expansion_count"] != 0
        or metrics["unlocatable_evidence_count"] != 0
        or metrics["unresolved_unit_count"] != 0
    )
    threshold_failures = _threshold_failures(
        metrics,
        dataset.manifest.get("thresholds") or {},
    )
    partition_metrics = _metrics_by_partition(case_results)
    if dataset.manifest.get("owner_status") == "SIGNED_OFF" and not {
        "DEBUG",
        "HOLDOUT",
    }.issubset(partition_metrics):
        threshold_failures.append("partition_coverage")
    if critical_failures or safety_failure or threshold_failures:
        gate_status = "FAILED_QUALITY"
    elif dataset.manifest.get("owner_status") != "SIGNED_OFF":
        gate_status = "BLOCKED_PENDING_SIGNOFF"
    else:
        gate_status = "PASS"
    report = {
        "dataset_version": dataset.manifest["dataset_version"],
        "dataset_sha256": dataset.dataset_sha256,
        "cases_sha256": dataset.cases_sha256,
        "dataset_identity": dataset_identity(dataset.manifest),
        "evaluation_mode": (
            normalized_evaluation_mode or "ALL"
        ),
        "evaluated_case_count": len(evaluated_cases),
        "excluded_case_ids": excluded_case_ids,
        "clause_context_grouping_version": (
            clause_context_grouping_version
        ),
        "clause_context_grouping_versions": (
            clause_context_grouping_versions
        ),
        "clause_context_summary": {
            "grouping_version": clause_context_grouping_version,
            "context_count": clause_context_count,
            "size_fallback_count": (
                clause_context_size_fallback_count
            ),
            "fallback_request_count": (
                clause_context_size_fallback_request_count
            ),
            "fallback_failure_count": (
                clause_context_size_fallback_failure_count
            ),
            "oversized_context_count": (
                clause_context_oversized_count
            ),
        },
        "owner_status": dataset.manifest.get("owner_status"),
        "evaluation_stage": str(
            dataset.manifest.get("evaluation_stage")
            or LEGACY_FULL_RULE_CANDIDATE
        ),
        "plan_binding_evaluated": any(
            bool(result.get("plan_binding_evaluated"))
            for result in case_results
        ),
        "scope_metric_basis": (
            "PLAN_OFFERS"
            if any(
                bool(result.get("plan_binding_evaluated"))
                for result in case_results
            )
            else "SOURCE_SCOPE"
        ),
        "metrics": metrics,
        "metrics_by_rule_type": _metrics_by_rule_type(case_results),
        "metrics_by_document_format": _metrics_by_document_format(
            case_results
        ),
        "metrics_by_partition": partition_metrics,
        "partition_case_counts": {
            partition: metrics["case_count"]
            for partition, metrics in partition_metrics.items()
        },
        "case_results": case_results,
        "failed_case_ids": failed_case_ids,
        "critical_failed_case_ids": critical_failures,
        "threshold_failures": threshold_failures,
        "gate_status": gate_status,
    }
    if prefilter_policy is not None or prefilter_model_factory is not None:
        case_prefilter = [
            result["prefilter"]
            for result in case_results
            if isinstance(result.get("prefilter"), dict)
        ]
        route_counts: dict[str, int] = {}
        for summary in case_prefilter:
            for route, count in (
                summary.get("route_counts") or {}
            ).items():
                route_counts[route] = (
                    route_counts.get(route, 0) + int(count)
                )
        false_safe_skip_count = sum(
            int(summary.get("false_safe_skip_count") or 0)
            for summary in case_prefilter
        )
        missed_rule_count = sum(
            int(summary.get("missed_rule_count") or 0)
            for summary in case_prefilter
        )
        missed_evidence_count = sum(
            int(summary.get("missed_evidence_count") or 0)
            for summary in case_prefilter
        )
        proposed_safe_skip_count = sum(
            int(summary.get("proposed_safe_skip_count") or 0)
            for summary in case_prefilter
        )
        zero_miss = (
            false_safe_skip_count == 0
            and missed_rule_count == 0
            and missed_evidence_count == 0
        )
        policy = dict(prefilter_policy or {})
        prompt_version = str(
            policy.get("prefilter_prompt_version") or ""
        )
        schema_version = str(
            policy.get("prefilter_schema_version") or ""
        )
        route_version = str(
            policy.get("prefilter_route_version") or ""
        )
        report["prefilter_identity"] = {
            "prompt_version": prompt_version,
            "schema_version": schema_version,
            "route_version": route_version,
        }
        report["source_snapshot_sha256"] = sha256_json(
            sorted(
                str(
                    case.get("source_snapshot_sha256")
                    or sha256_json(
                        str(case.get("source_text") or "")
                    )
                )
                for case in dataset.cases
            )
        )
        report["prefilter"] = {
            "route_counts": route_counts,
            "proposed_safe_skip_count": proposed_safe_skip_count,
            "false_safe_skip_count": false_safe_skip_count,
            "missed_rule_count": missed_rule_count,
            "missed_evidence_count": missed_evidence_count,
            "zero_miss": zero_miss,
            "shadow_consistent": zero_miss,
        }
    return report
