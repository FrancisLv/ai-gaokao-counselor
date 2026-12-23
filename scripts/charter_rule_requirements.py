"""Compile domain admission requirements into fail-on-match expressions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from import_rule_extraction_candidates import DEFAULT_PROFILE_FIELDS
from charter_clause_context_contract import CLAUSE_CONTEXT_SCHEMA_KEY


REQUIREMENT_COMPILER_VERSION = "admission-requirement-v1"
SUPPORTED_FOREIGN_LANGUAGES = frozenset(
    ("英语", "日语", "俄语", "德语", "法语", "西班牙语")
)
CONTROLLED_REQUIREMENT_FIELDS = frozenset(
    {
        "aptitude.drawing_foundation",
        "foreign_language",
        "gender",
        "graduate_status",
        "physical_exam.color_vision",
        "physical_exam.color_discrimination",
        "physical_exam.hearing",
        "physical_exam.speech",
        "physical_exam.height_cm",
        "physical_exam.uncorrected_vision_left_tenths",
        "physical_exam.uncorrected_vision_right_tenths",
        "physical_exam.corrected_vision_left_tenths",
        "physical_exam.corrected_vision_right_tenths",
    }
)
SINGLE_SUBJECT_SCORE_PREFIX = "single_subject_scores."
CONTROLLED_REQUIREMENT_SCHEMA_KEYS = frozenset(
    {
        "m8_rule_extract_units_v4",
        "m8_rule_extract_units_v5",
        "m8_rule_extract_units_v6",
        "m8_rule_extract_units_v7",
        "m8_rule_extract_units_v8",
        CLAUSE_CONTEXT_SCHEMA_KEY,
    }
)


def controlled_requirement_profile_fields(
    profile_fields: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    source = DEFAULT_PROFILE_FIELDS if profile_fields is None else profile_fields
    return {
        field: dict(definition)
        for field, definition in source.items()
        if (
            field in CONTROLLED_REQUIREMENT_FIELDS
            or field.startswith(SINGLE_SUBJECT_SCORE_PREFIX)
        )
    }


_SINGLE_SUBJECT_EVIDENCE_TERMS: dict[str, tuple[str, ...]] = {
    "外语": ("外语", "日语", "俄语", "德语", "法语", "西班牙语"),
    "英语": ("英语",),
}
_UNRESTRICTED_MARKERS = ("不限定", "不限", "不受限制", "无限制")
_VALUE_EVIDENCE_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "aptitude.drawing_foundation": {
        "CONFIRMED": ("绘画基础", "具备绘画基础"),
        "NOT_CONFIRMED": ("绘画基础",),
    },
    "gender": {
        "MALE": ("男性", "男生", "只招男", "仅招男", "限招男"),
        "FEMALE": ("女性", "女生", "只招女", "仅招女", "限招女"),
    },
    "graduate_status": {
        "FRESH": ("应届",),
        "PREVIOUS": ("往届",),
    },
    "physical_exam.color_vision": {
        "NORMAL": ("色觉正常", "无色盲", "无色弱"),
        "COLOR_WEAK": ("色弱", "轻度色觉异常"),
        "COLOR_BLIND": ("色盲", "色觉异常II度", "色觉异常Ⅱ度"),
    },
    "physical_exam.color_discrimination": {
        "NORMAL": ("颜色识别正常", "色觉正常"),
        "IMPAIRED": (
            "不能准确识别",
            "识别颜色",
            "颜色识别",
            "单色识别不全",
            "单色识别",
        ),
    },
    "physical_exam.hearing": {
        "NORMAL": ("听力正常", "两耳听力正常"),
        "IMPAIRED": ("听力障碍", "听力受损", "听力不正常", "耳聋"),
    },
    "physical_exam.speech": {
        "NORMAL": ("无口吃", "语言表达正常"),
        "STUTTER": ("口吃",),
    },
}


class RequirementCompilationError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class CompiledRequirement:
    expression: dict[str, Any]
    required_fields: tuple[str, ...]
    semantic_compilation: dict[str, Any]


def compile_admission_requirement(
    requirement: Any,
    profile_fields: Mapping[str, Mapping[str, Any]] | None = None,
) -> CompiledRequirement:
    if not isinstance(requirement, Mapping):
        raise RequirementCompilationError(
            ["requirement must be an object"]
        )
    kind = str(requirement.get("kind") or "")
    if kind in {"ALL", "ANY"}:
        if set(requirement) != {"kind", "requirements"}:
            raise RequirementCompilationError(
                [f"{kind}: only kind and requirements are allowed"]
            )
        raw_children = requirement.get("requirements")
        if (
            not isinstance(raw_children, list)
            or len(raw_children) < 2
            or len(raw_children) > 16
        ):
            raise RequirementCompilationError(
                [f"{kind}: requirements must contain 2 to 16 items"]
            )
        children = [
            compile_admission_requirement(child, profile_fields)
            for child in raw_children
        ]
        fields = tuple(
            sorted(
                {
                    field
                    for child in children
                    for field in child.required_fields
                }
            )
        )
        return CompiledRequirement(
            expression=_combine_expressions(
                "OR" if kind == "ALL" else "AND",
                [child.expression for child in children],
            ),
            required_fields=fields,
            semantic_compilation={
                "version": REQUIREMENT_COMPILER_VERSION,
                "kind": kind,
                "direction": "REJECT_REQUIREMENT_VIOLATION",
            },
        )
    field = str(requirement.get("field") or "")
    if (
        kind == "ALLOWED_VALUES"
        and set(requirement) == {"kind", "field", "values"}
        and _is_controlled_field(field, profile_fields)
    ):
        values = _validated_values(
            field,
            requirement.get("values"),
            profile_fields,
        )
        if len(values) == 1:
            expression: dict[str, Any] = {
                "op": "NEQ",
                "field": field,
                "value": values[0],
            }
        else:
            expression = {
                "op": "NOT",
                "child": {
                    "op": "IN",
                    "field": field,
                    "values": list(values),
                },
            }
        return CompiledRequirement(
            expression=expression,
            required_fields=(field,),
            semantic_compilation={
                "version": REQUIREMENT_COMPILER_VERSION,
                "kind": kind,
                "direction": "REJECT_REQUIREMENT_VIOLATION",
            },
        )
    if (
        kind == "FORBIDDEN_VALUES"
        and set(requirement) == {"kind", "field", "values"}
        and _is_controlled_field(field, profile_fields)
    ):
        values = _validated_values(
            field,
            requirement.get("values"),
            profile_fields,
        )
        if len(values) == 1:
            expression = {
                "op": "EQ",
                "field": field,
                "value": values[0],
            }
        else:
            expression = {
                "op": "IN",
                "field": field,
                "values": list(values),
            }
        return CompiledRequirement(
            expression=expression,
            required_fields=(field,),
            semantic_compilation={
                "version": REQUIREMENT_COMPILER_VERSION,
                "kind": kind,
                "direction": "REJECT_REQUIREMENT_VIOLATION",
            },
        )
    if (
        kind in {"MIN_VALUE", "MAX_VALUE"}
        and set(requirement) == {"kind", "field", "value"}
        and _is_controlled_field(field, profile_fields)
    ):
        threshold = _validated_int_value(
            field,
            requirement.get("value"),
            profile_fields,
        )
        expression = {
            "op": "NOT",
            "child": {
                "op": "GTE" if kind == "MIN_VALUE" else "LTE",
                "field": field,
                "value": threshold,
            },
        }
        return CompiledRequirement(
            expression=expression,
            required_fields=(field,),
            semantic_compilation={
                "version": REQUIREMENT_COMPILER_VERSION,
                "kind": kind,
                "direction": "REJECT_REQUIREMENT_VIOLATION",
            },
        )
    raise RequirementCompilationError(
        ["requirement cannot be compiled"]
    )


def validate_requirement_evidence(
    requirement: Any,
    evidence_text: str,
) -> list[str]:
    errors: list[str] = []
    text = str(evidence_text or "")
    _collect_requirement_evidence_errors(
        requirement,
        text,
        errors,
    )
    if any(marker in text for marker in _UNRESTRICTED_MARKERS):
        errors.append(
            "evidence contains unrestricted wording; resolve its scope "
            "before auto-applying the requirement"
        )
    return list(dict.fromkeys(errors))


def _collect_requirement_evidence_errors(
    requirement: Any,
    text: str,
    errors: list[str],
) -> None:
    if not isinstance(requirement, Mapping):
        errors.append("requirement must be an object")
        return
    kind = str(requirement.get("kind") or "")
    if kind in {"ALL", "ANY"}:
        raw_children = requirement.get("requirements")
        if not isinstance(raw_children, list):
            errors.append(f"{kind}: requirements must be an array")
            return
        for child in raw_children:
            _collect_requirement_evidence_errors(child, text, errors)
        return
    field = str(requirement.get("field") or "")
    if kind in {"ALLOWED_VALUES", "FORBIDDEN_VALUES"}:
        raw_values = requirement.get("values")
        if not isinstance(raw_values, list):
            errors.append(f"{field}: values must be an array")
            return
        for value in raw_values:
            aliases = _value_evidence_aliases(field, value)
            if not any(alias in text for alias in aliases):
                errors.append(
                    f"{field}: value {value!r} is not present in evidence"
                )
        return
    if kind in {"MIN_VALUE", "MAX_VALUE"}:
        value = requirement.get("value")
        if str(value) not in text:
            errors.append(
                f"{field}: numeric threshold {value!r} is not present in "
                "evidence"
            )
        if field.startswith(SINGLE_SUBJECT_SCORE_PREFIX):
            subject = field[len(SINGLE_SUBJECT_SCORE_PREFIX):]
            subject_terms = _SINGLE_SUBJECT_EVIDENCE_TERMS.get(
                subject,
                (subject,),
            )
            if not any(term in text for term in subject_terms):
                errors.append(
                    f"{field}: evidence does not identify the "
                    f"{subject} score subject"
                )
        return
    errors.append(f"{field}: unsupported requirement kind {kind!r}")


def _value_evidence_aliases(field: str, value: Any) -> tuple[str, ...]:
    explicit = _VALUE_EVIDENCE_ALIASES.get(field, {}).get(str(value))
    if explicit:
        return explicit
    return (str(value),)


def _combine_expressions(
    operator: str,
    expressions: list[dict[str, Any]],
) -> dict[str, Any]:
    combined = expressions[0]
    for right in expressions[1:]:
        combined = {
            "op": operator,
            "left": combined,
            "right": right,
        }
    return combined


def _validated_values(
    field: str,
    raw: Any,
    profile_fields: Mapping[str, Mapping[str, Any]] | None,
) -> tuple[str, ...]:
    if (
        not isinstance(raw, list)
        or not raw
        or len(raw) > 32
        or any(
            not isinstance(item, str) or not item.strip()
            for item in raw
        )
    ):
        raise RequirementCompilationError(
            [f"{field}: values must be a non-empty string array"]
        )
    values = [item.strip() for item in raw]
    if len(set(values)) != len(values):
        raise RequirementCompilationError(
            [f"{field}: values must be unique"]
        )
    definition = _field_definition(field, profile_fields)
    if str(definition.get("value_type") or "") != "STRING":
        raise RequirementCompilationError(
            [f"{field}: allowed/forbidden values require a STRING field"]
        )
    allowed_values = [
        str(value)
        for value in definition.get("allowed_values") or ()
    ]
    if allowed_values:
        invalid = [
            value for value in values if value not in allowed_values
        ]
    elif field == "foreign_language":
        invalid = [
            value
            for value in values
            if value not in SUPPORTED_FOREIGN_LANGUAGES
        ]
    else:
        invalid = []
    if invalid:
        raise RequirementCompilationError(
            [
                f"{field}: unsupported values: "
                + ", ".join(sorted(invalid))
            ]
        )
    return tuple(sorted(values))


def _field_definition(
    field: str,
    profile_fields: Mapping[str, Mapping[str, Any]] | None,
) -> Mapping[str, Any]:
    catalog: dict[str, Mapping[str, Any]] = dict(DEFAULT_PROFILE_FIELDS)
    if profile_fields:
        catalog.update(profile_fields)
    return catalog.get(field, {})


def _validated_int_value(
    field: str,
    raw: Any,
    profile_fields: Mapping[str, Mapping[str, Any]] | None,
) -> int:
    definition = _field_definition(field, profile_fields)
    if str(definition.get("value_type") or "") != "INT":
        raise RequirementCompilationError(
            [f"{field}: numeric requirements require an INT field"]
        )
    if (
        not isinstance(raw, int)
        or isinstance(raw, bool)
        or raw < 0
        or raw > 1_000_000
    ):
        raise RequirementCompilationError(
            [f"{field}: value must be an integer from 0 to 1000000"]
        )
    return raw


def _is_controlled_field(
    field: str,
    profile_fields: Mapping[str, Mapping[str, Any]] | None,
) -> bool:
    catalog: dict[str, Mapping[str, Any]] = dict(DEFAULT_PROFILE_FIELDS)
    if profile_fields:
        catalog.update(profile_fields)
    if field not in catalog:
        return False
    if field in CONTROLLED_REQUIREMENT_FIELDS:
        return True
    return field.startswith(SINGLE_SUBJECT_SCORE_PREFIX)
