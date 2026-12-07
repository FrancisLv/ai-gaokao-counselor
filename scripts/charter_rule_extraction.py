"""Deep seam for extracting review candidates from a parsed charter."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from rag.etl import DocMeta, split_charter

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from charter_physical_rules import derive_physical_restriction_candidates
from charter_rule_source_units import (
    HardCueInventory,
    RuleSourceUnitSet,
    enumerate_rule_source_units,
    inventory_hard_cues,
)
from charter_rule_templates import (
    derive_candidate_rule_template,
    derive_physical_rule_templates,
)
from extract_rule_candidates import candidate_rows
from import_rule_extraction_candidates import validate_candidate

LEGACY_EXTRACTION_VERSION = "legacy-v1"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ParsedCharter:
    source_revision_id: str
    title: str
    school_name: str
    school_id: str
    university_id: int
    application_year: int
    provinces: tuple[str, ...]
    categories: tuple[str, ...]
    batches: tuple[str, ...]
    text: str

    @property
    def document_id(self) -> str:
        return f"charter:{self.source_revision_id}"


@dataclass(frozen=True)
class EnrollmentPlanSnapshot:
    rows: tuple[Mapping[str, Any], ...]
    binding_deferred_reason: str = ""
    province_adapter: Any | None = None


@dataclass(frozen=True)
class CharterRuleExtractionPolicy:
    version: str
    extraction_skill: str = ""
    profile_fields: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class RuleModelRequest:
    chunk_id: str
    school_name: str
    application_year: int
    section_path: str
    context_text: str
    source_text: str
    source_sha256: str
    profile_fields: Mapping[str, Mapping[str, Any]]
    candidate_plan_text: str
    extraction_skill: str


class RuleModelAdapter(Protocol):
    def extract(self, request: RuleModelRequest) -> Mapping[str, Any]:
        ...


class RuleModelSchemaRejected(Exception):
    pass


@dataclass(frozen=True)
class CharterRuleExtractionFailure:
    code: str
    message: str
    cause: Exception | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class CharterRuleExtractionResult:
    source_revision_id: str
    extraction_version: str
    source_snapshot_sha256: str
    source_units: RuleSourceUnitSet
    hard_cue_inventory: HardCueInventory
    chunk_count: int
    candidates: tuple[dict[str, Any], ...]
    rule_templates: tuple[dict[str, Any], ...] = ()
    failure: CharterRuleExtractionFailure | None = None

    @property
    def succeeded(self) -> bool:
        return self.failure is None


@dataclass(frozen=True)
class CharterRuleExtractionRequest:
    charter: ParsedCharter
    plan: EnrollmentPlanSnapshot
    policy: CharterRuleExtractionPolicy
    rule_model: RuleModelAdapter


class CharterRuleExtraction(Protocol):
    def extract(
        self,
        request: CharterRuleExtractionRequest,
    ) -> CharterRuleExtractionResult:
        ...


@dataclass(frozen=True)
class SelectedCharterRuleExtraction:
    extraction_version: str
    extractor: CharterRuleExtraction


def resolve_extraction_version(
    requested_version: str | None,
) -> SelectedCharterRuleExtraction:
    version = str(requested_version or "").strip() or LEGACY_EXTRACTION_VERSION
    if version == LEGACY_EXTRACTION_VERSION:
        return SelectedCharterRuleExtraction(
            extraction_version=version,
            extractor=LegacyCharterRuleExtraction(),
        )
    raise ValueError(
        f"UNSUPPORTED_CHARTER_RULE_EXTRACTION_VERSION:{version}"
    )


def charter_chunks(
    text: str,
    *,
    max_chars: int = 600,
) -> list[dict[str, str]]:
    previous_context = ""
    result = []
    for chunk in split_charter(
        text,
        DocMeta(),
        max_chunk_len=max_chars,
        min_chunk_len=min(300, max_chars),
    ):
        current_text = chunk.text.strip()
        if not current_text:
            continue
        section_path = chunk.section_path.strip()
        result.append(
            {
                "text": current_text,
                "section_path": section_path,
                "context_text": previous_context,
            }
        )
        previous_context = (
            f"{section_path}\n{current_text}".strip()
            if section_path
            else current_text
        )[:max_chars]
    return result


def extraction_chunks(
    charter: ParsedCharter,
    chunks: list[dict[str, str]],
) -> list[dict[str, Any]]:
    rows = []
    for index, chunk in enumerate(chunks):
        text = chunk["text"]
        rows.append(
            {
                "chunk_id": f"{charter.document_id}:c{index:04d}",
                "doc_id": charter.document_id,
                "source_revision_id": charter.source_revision_id,
                "section_path": chunk.get("section_path") or "",
                "text": text,
                "context_text": chunk.get("context_text") or "",
                "text_sha256": sha256_text(text),
                "title": charter.title,
                "issuer": charter.school_name,
                "school_id": charter.school_id,
                "university_id": charter.university_id,
                "province": (
                    charter.provinces[0]
                    if len(charter.provinces) == 1
                    else ""
                ),
                "batch": (
                    charter.batches[0]
                    if len(charter.batches) == 1
                    else ""
                ),
                "document_type": "charter",
                "application_year": charter.application_year,
            }
        )
    return rows


def source_snapshot_sha256(rows: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        for key in (
            "doc_id",
            "chunk_id",
            "text_sha256",
            "section_path",
            "context_text",
            "text",
        ):
            digest.update(str(row.get(key) or "").encode("utf-8"))
            digest.update(b"\0")
    return digest.hexdigest()


def _candidate_plan_text(rows: tuple[Mapping[str, Any], ...]) -> str:
    return "\n".join(
        [
            "科类|批次|专业组|专业代码|专业名称|专业备注",
            *(
                "|".join(
                    (
                        str(row.get("category") or ""),
                        str(row.get("batch") or ""),
                        str(row.get("major_group") or ""),
                        str(row.get("major_code") or ""),
                        str(row.get("major_name") or ""),
                        str(row.get("major_note") or ""),
                    )
                )
                for row in rows
            ),
        ]
    )


def apply_explicit_major_scope(
    candidates: list[dict[str, Any]],
    *,
    source_text: str,
    plan_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not plan_rows:
        return candidates
    languages = ("英语", "日语", "俄语", "德语", "法语", "西班牙语")
    score_sentence = next(
        (
            sentence
            for sentence in re.split(r"[；。]", source_text)
            if "外语成绩不低于" in sentence
            and "中外合作办学" in sentence
        ),
        "",
    )
    score_rows = [
        row
        for row in plan_rows
        if "中外合作办学" in str(row.get("major_note") or "")
        and str(row.get("major_name") or "") in score_sentence
    ]
    language_groups: list[tuple[set[str], set[str], str]] = []
    for sentence in re.split(r"[；。]", source_text):
        if "限招" not in sentence or "语种考生" not in sentence:
            continue
        match = re.search(r"(.+?)(?:专业)?限招(.+?)语种考生", sentence)
        if not match:
            continue
        names_text = re.sub(
            r"^\s*第[一二三四五六七八九十百]+条\s*",
            "",
            match.group(1),
        )
        names = {
            str(row.get("major_name") or "")
            for row in plan_rows
            if str(row.get("major_name") or "") in names_text
        }
        allowed = {language for language in languages if language in match.group(2)}
        if names and allowed:
            language_groups.append((names, allowed, sentence.strip()))

    for candidate in candidates:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        scope = rule.get("scope")
        if not isinstance(scope, dict):
            continue
        fields = rule.get("required_profile_fields")
        if not isinstance(fields, list):
            continue
        selected: list[dict[str, Any]] = []
        evidence_text = ""
        if "single_subject_scores.英语" in fields:
            selected = score_rows
            evidence_text = score_sentence
        elif fields == ["foreign_language"]:
            allowed = _rule_allowed_languages(rule.get("expression"))
            for names, group_allowed, sentence in language_groups:
                if allowed == group_allowed:
                    evidence_text = sentence
                    selected.extend(
                        row
                        for row in plan_rows
                        if str(row.get("major_name") or "") in names
                    )
        codes = sorted(
            {
                str(row.get("major_code") or "").strip()
                for row in selected
                if str(row.get("major_code") or "").strip()
            },
            key=lambda code: (len(code), code),
        )
        if codes:
            scope["major_codes"] = codes
            scope.pop("major_code", None)
            scope.pop("major_group", None)
        elif selected == [] and (
            "single_subject_scores.英语" in fields
            or (
                fields == ["foreign_language"]
                and _rule_allowed_languages(rule.get("expression"))
            )
        ):
            candidate["compile_status"] = "NEEDS_REVIEW"
            candidate["compile_reason"] = (
                "EXPLICIT_RULE_MAJOR_PLAN_NOT_FOUND: "
                "原文专业名称无法映射到当前湖南招生计划"
            )
        if not evidence_text:
            evidence_text = _rule_support_sentence(source_text, rule)
        if evidence_text:
            rule["evidence_text"] = evidence_text.strip()
    return candidates


def _rule_allowed_languages(expression: Any) -> set[str]:
    if not isinstance(expression, dict):
        return set()
    if expression.get("field") == "foreign_language":
        if expression.get("op") == "NEQ" and isinstance(
            expression.get("value"),
            str,
        ):
            return {expression["value"]}
    child = expression.get("child")
    if expression.get("op") == "NOT" and isinstance(child, dict):
        if child.get("field") == "foreign_language" and child.get("op") == "IN":
            values = child.get("values")
            if isinstance(values, list):
                return {
                    value for value in values if isinstance(value, str)
                }
    return set()


def _rule_support_sentence(source_text: str, rule: dict[str, Any]) -> str:
    field = ""
    expression = rule.get("expression")
    if isinstance(expression, dict):
        field = str(expression.get("field") or "")
        if expression.get("op") == "NOT" and isinstance(
            expression.get("child"),
            dict,
        ):
            field = str(expression["child"].get("field") or field)
    if field.startswith("single_subject_scores."):
        for sentence in re.split(r"[；。]", source_text):
            if ("成绩" in sentence or "分" in sentence) and "英语" in sentence:
                return sentence
    if field == "foreign_language":
        for sentence in re.split(r"[；。]", source_text):
            if "语种" in sentence and "限招" in sentence:
                return sentence
    expression_values = _expression_string_values(expression)
    for sentence in re.split(r"[；。]", source_text):
        if any(value in sentence for value in expression_values):
            return sentence
    return ""


def _expression_string_values(expression: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(expression, str):
        return result
    if isinstance(expression, list):
        for item in expression:
            result.update(_expression_string_values(item))
        return result
    if not isinstance(expression, dict):
        return result
    value = expression.get("value")
    if isinstance(value, str):
        result.add(value)
    values = expression.get("values")
    if isinstance(values, list):
        result.update(item for item in values if isinstance(item, str))
    child = expression.get("child")
    if child is not None:
        result.update(_expression_string_values(child))
    return result


def prefer_deterministic_physical_candidates(
    rows: list[dict[str, Any]],
    deterministic: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    deterministic_keys = set()
    for candidate in deterministic:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            continue
        deterministic_keys.add(
            (
                str(rule.get("rule_type") or ""),
                str(expression.get("field") or ""),
                _json_value(expression.get("value")),
            )
        )
    kept = []
    for candidate in rows:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            kept.append(candidate)
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            kept.append(candidate)
            continue
        key = (
            str(rule.get("rule_type") or ""),
            str(expression.get("field") or ""),
            _json_value(expression.get("value")),
        )
        if key not in deterministic_keys:
            kept.append(candidate)
    kept.extend(deterministic)
    return kept


def _json_value(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
    )


def _attach_physical_template_ids(
    candidates: list[dict[str, Any]],
    templates: list[dict[str, Any]],
) -> None:
    template_by_condition = {
        template["condition"]: template["template_id"]
        for template in templates
    }
    value_to_condition = {
        "COLOR_WEAK": "color_weak",
        "COLOR_BLIND": "color_blind",
        "IMPAIRED": "color_discrimination",
    }
    for candidate in candidates:
        rule = candidate.get("normalized_rule")
        if not isinstance(rule, dict):
            continue
        expression = rule.get("expression")
        if not isinstance(expression, dict):
            continue
        condition = value_to_condition.get(str(expression.get("value") or ""))
        if condition is not None:
            candidate["rule_template_id"] = template_by_condition.get(
                condition
            )


class LegacyCharterRuleExtraction:
    def extract(
        self,
        request: CharterRuleExtractionRequest,
    ) -> CharterRuleExtractionResult:
        chunks = charter_chunks(request.charter.text)
        chunk_rows = extraction_chunks(request.charter, chunks)
        snapshot = source_snapshot_sha256(chunk_rows)
        source_units = enumerate_rule_source_units(
            revision_id=request.charter.source_revision_id,
            text=request.charter.text,
        )
        cue_inventory = inventory_hard_cues(source_units.units)
        if not chunk_rows:
            return CharterRuleExtractionResult(
                source_revision_id=request.charter.source_revision_id,
                extraction_version=request.policy.version,
                source_snapshot_sha256=snapshot,
                source_units=source_units,
                hard_cue_inventory=cue_inventory,
                chunk_count=0,
                candidates=(),
                failure=CharterRuleExtractionFailure(
                    code="PARSED_TEXT_EMPTY",
                    message="PARSED_TEXT_EMPTY",
                ),
            )
        candidate_plan_text = _candidate_plan_text(request.plan.rows)
        candidates: list[dict[str, Any]] = []
        templates: dict[str, dict[str, Any]] = {}
        try:
            for chunk in chunk_rows:
                try:
                    output = request.rule_model.extract(
                        RuleModelRequest(
                            chunk_id=chunk["chunk_id"],
                            school_name=request.charter.school_name,
                            application_year=request.charter.application_year,
                            section_path=chunk["section_path"],
                            context_text=chunk["context_text"],
                            source_text=chunk["text"],
                            source_sha256=chunk["text_sha256"],
                            profile_fields=request.policy.profile_fields,
                            candidate_plan_text=candidate_plan_text,
                            extraction_skill=request.policy.extraction_skill,
                        )
                    )
                except RuleModelSchemaRejected as exc:
                    output = {
                        "clause_classification": "UNSUPPORTED",
                        "rules": [],
                    }
                    chunk_candidates = [
                        validate_candidate(
                            {
                                "doc_id": chunk["doc_id"],
                                "chunk_id": chunk["chunk_id"],
                                "source_section": chunk["section_path"],
                                "source_text": chunk["text"],
                                "clause_classification": "UNSUPPORTED",
                                "normalized_rule": None,
                                "compile_status": "NEEDS_REVIEW",
                                "compile_reason": (
                                    "RULE_EXTRACT_SCHEMA_REJECTED: "
                                    + str(exc)[:1000]
                                ),
                            },
                            profile_fields=dict(
                                request.policy.profile_fields
                            ),
                        )
                    ]
                else:
                    chunk_candidates = candidate_rows(
                        chunk,
                        dict(output),
                        profile_fields=dict(request.policy.profile_fields),
                        plan_rows=[dict(row) for row in request.plan.rows],
                    )
                    chunk_candidates = apply_explicit_major_scope(
                        chunk_candidates,
                        source_text=chunk["text"],
                        plan_rows=[dict(row) for row in request.plan.rows],
                    )

                physical_candidates = derive_physical_restriction_candidates(
                    chunk=chunk,
                    plan_rows=[dict(row) for row in request.plan.rows],
                    province_adapter=request.plan.province_adapter,
                )
                physical_templates = derive_physical_rule_templates(chunk)
                for template in physical_templates:
                    templates[template["template_id"]] = template
                _attach_physical_template_ids(
                    physical_candidates,
                    physical_templates,
                )
                for candidate in chunk_candidates:
                    normalized_rule = candidate.get("normalized_rule")
                    if not isinstance(normalized_rule, dict):
                        continue
                    template = derive_candidate_rule_template(
                        chunk,
                        normalized_rule,
                        [dict(row) for row in request.plan.rows],
                    )
                    if template is None:
                        continue
                    templates[template["template_id"]] = template
                    candidate["rule_template_id"] = template["template_id"]
                candidates.extend(
                    prefer_deterministic_physical_candidates(
                        chunk_candidates,
                        physical_candidates,
                    )
                )
        except Exception as exc:
            return CharterRuleExtractionResult(
                source_revision_id=request.charter.source_revision_id,
                extraction_version=request.policy.version,
                source_snapshot_sha256=snapshot,
                source_units=source_units,
                hard_cue_inventory=cue_inventory,
                chunk_count=len(chunk_rows),
                candidates=tuple(candidates),
                rule_templates=tuple(templates.values()),
                failure=CharterRuleExtractionFailure(
                    code="RULE_MODEL_FAILED",
                    message=str(exc),
                    cause=exc,
                ),
            )
        return CharterRuleExtractionResult(
            source_revision_id=request.charter.source_revision_id,
            extraction_version=request.policy.version,
            source_snapshot_sha256=snapshot,
            source_units=source_units,
            hard_cue_inventory=cue_inventory,
            chunk_count=len(chunk_rows),
            candidates=tuple(candidates),
            rule_templates=tuple(templates.values()),
        )
