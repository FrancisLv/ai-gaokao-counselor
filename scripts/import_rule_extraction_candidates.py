"""Import governed LLM rule-extraction output into review tables.

The command never publishes a RuleVersion. It records immutable source text and
normalized rule drafts for a named coverage review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from charter_rule_scope_contract import (
    normalize_academic_unit_names,
    normalize_scope_text,
)


CLASSIFICATIONS = {
    "HARD_REQUIREMENT",
    "ADVISORY",
    "UNSUPPORTED",
    "NOT_RELEVANT",
}
COMPILE_STATUSES = {"PENDING", "VALID", "INVALID", "NEEDS_REVIEW"}
RULE_TYPES = {
    "SUBJECT_REQUIREMENT",
    "SINGLE_SUBJECT_MIN",
    "PHYSICAL_RESTRICTION",
    "GENDER_RESTRICTION",
    "BATCH_RESTRICTION",
    "TUITION_LIMIT",
    "OTHER_HARD",
}
SCOPE_KEYS = {
    "province",
    "application_year",
    "category",
    "batch",
    "university_id",
    "major_group",
    "major_code",
    "major_codes",
}
DEFAULT_PROFILE_FIELDS: dict[str, dict[str, Any]] = {
    "aptitude.drawing_foundation": {
        "value_type": "STRING",
        "allowed_values": ["CONFIRMED", "NOT_CONFIRMED"],
    },
    "application_year": {"value_type": "INT", "allowed_values": []},
    "batch": {"value_type": "STRING", "allowed_values": ["本科批"]},
    "category": {"value_type": "STRING", "allowed_values": ["物理类", "历史类"]},
    "foreign_language": {"value_type": "STRING", "allowed_values": []},
    "gender": {"value_type": "STRING", "allowed_values": ["MALE", "FEMALE"]},
    "graduate_status": {
        "value_type": "STRING",
        "allowed_values": ["FRESH", "PREVIOUS"],
    },
    "household_province": {"value_type": "STRING", "allowed_values": []},
    "physical_exam.color_vision": {
        "value_type": "STRING",
        "allowed_values": ["NORMAL", "COLOR_WEAK", "COLOR_BLIND"],
    },
    "physical_exam.color_discrimination": {
        "value_type": "STRING",
        "allowed_values": ["NORMAL", "IMPAIRED"],
    },
    "physical_exam.corrected_vision_left_tenths": {
        "value_type": "INT",
        "allowed_values": [],
    },
    "physical_exam.corrected_vision_right_tenths": {
        "value_type": "INT",
        "allowed_values": [],
    },
    "physical_exam.hearing": {
        "value_type": "STRING",
        "allowed_values": ["NORMAL", "IMPAIRED"],
    },
    "physical_exam.height_cm": {"value_type": "INT", "allowed_values": []},
    "physical_exam.speech": {
        "value_type": "STRING",
        "allowed_values": ["NORMAL", "STUTTER"],
    },
    "physical_exam.uncorrected_vision_left_tenths": {
        "value_type": "INT",
        "allowed_values": [],
    },
    "physical_exam.uncorrected_vision_right_tenths": {
        "value_type": "INT",
        "allowed_values": [],
    },
    "province": {"value_type": "STRING", "allowed_values": ["湖南"]},
    "rank": {"value_type": "INT", "allowed_values": []},
    "school_registration_province": {
        "value_type": "STRING",
        "allowed_values": [],
    },
    "score": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.化学": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.历史": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.地理": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.思想政治": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.数学": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.物理": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.生物": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.外语": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.英语": {"value_type": "INT", "allowed_values": []},
    "single_subject_scores.语文": {"value_type": "INT", "allowed_values": []},
    "subjects": {
        "value_type": "STRING_LIST",
        "allowed_values": [
            "物理",
            "历史",
            "化学",
            "生物",
            "思想政治",
            "地理",
        ],
    },
}
RULE_EXPRESSION_FIELD_EXCLUSIONS = {
    "application_year",
    "batch",
    "category",
    "province",
    "rank",
    "score",
}
RULE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
REASON_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,127}$")
MAJOR_CODE_PATTERN = re.compile(r"^[0-9A-Za-z_-]{1,32}$")
MAJOR_GROUP_PATTERN = re.compile(r"^[（(]?[0-9A-Za-z]{1,16}[）)]?$")
FIELD_SOURCE_PATTERNS = {
    "aptitude.drawing_foundation": re.compile(r"绘画基础"),
    "foreign_language": re.compile(r"外语|语种|英语|日语|俄语|德语|法语"),
    "gender": re.compile(r"男性|女性|男生|女生|性别|男、女"),
    "graduate_status": re.compile(r"应届|往届|毕业"),
    "household_province": re.compile(r"户籍|生源地."),
    "physical_exam.color_vision": re.compile(
        r"色盲|色弱|色觉|辨色|单色识别"
    ),
    "physical_exam.color_discrimination": re.compile(
        r"不能准确识别.*颜色|不能准确.*显示器.*颜色|"
        r"能准确识别.*颜色|能准确.*显示器.*颜色|"
        r"单色识别不全|单色识别"
    ),
    "physical_exam.corrected_vision_left_tenths": re.compile(
        r"矫正.*视力|视力.*矫正"
    ),
    "physical_exam.corrected_vision_right_tenths": re.compile(
        r"矫正.*视力|视力.*矫正"
    ),
    "physical_exam.hearing": re.compile(r"听力|两耳|耳压"),
    "physical_exam.height_cm": re.compile(r"身高"),
    "physical_exam.speech": re.compile(r"口吃|口齿|发音|语言表达"),
    "physical_exam.uncorrected_vision_left_tenths": re.compile(
        r"裸眼.*视力|视力.*裸眼"
    ),
    "physical_exam.uncorrected_vision_right_tenths": re.compile(
        r"裸眼.*视力|视力.*裸眼"
    ),
    "school_registration_province": re.compile(r"学籍|就读学校"),
    "subjects": re.compile(r"选科|选考|科目"),
}
for _subject in (
    "语文",
    "数学",
    "物理",
    "历史",
    "化学",
    "生物",
    "思想政治",
    "地理",
):
    FIELD_SOURCE_PATTERNS[
        f"single_subject_scores.{_subject}"
    ] = re.compile(
        rf"{_subject}(?:单科)?(?:高考)?(?:成绩|分数|分以上|分及以上)|"
        rf"(?:成绩|分数).*{_subject}"
    )
FIELD_SOURCE_PATTERNS["single_subject_scores.外语"] = re.compile(
    r"(?:外语|日语|俄语|德语|法语|西班牙语)"
    r"(?:单科)?(?:高考)?(?:成绩|分数)|"
    r"(?:成绩|分数).*(?:外语|日语|俄语|德语|法语|西班牙语)"
)
FIELD_SOURCE_PATTERNS["single_subject_scores.英语"] = re.compile(
    r"英语(?:单科)?(?:高考)?(?:成绩|分数)|"
    r"(?:成绩|分数).*英语"
)
MAX_EXPRESSION_DEPTH = 16
MAX_EXPRESSION_NODES = 64
MAX_EXPRESSION_VALUES = 32
MAX_EXPRESSION_STRING = 256
MAX_SCOPE_MAJOR_CODES = 64
MAX_ACADEMIC_UNIT_NAMES = 16
SUPPORTED_SCOPE_BASES = {
    "ALL_MAJORS_EXPLICIT",
    "NAMED_MAJORS",
    "MAJOR_GROUP",
    "NAMED_ACADEMIC_UNITS",
    "SPECIAL_PLAN",
    "UNKNOWN",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--created-by", required=True)
    return parser.parse_args()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_integral_numbers(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [normalize_integral_numbers(item) for item in value]
    if isinstance(value, dict):
        return {
            key: normalize_integral_numbers(item)
            for key, item in value.items()
        }
    return value


def normalize_major_group(value: str) -> str:
    return value.strip().strip("（）()").strip()


def normalize_scope_codes(
    rule: dict[str, Any],
    plan_rows: list[dict[str, Any]],
) -> None:
    scope = rule.get("scope")
    if not isinstance(scope, dict) or not plan_rows:
        return
    candidates = [
        row
        for row in plan_rows
        if (
            not scope.get("category")
            or row.get("category") == scope.get("category")
        )
        and (
            not scope.get("batch")
            or row.get("batch") == scope.get("batch")
        )
    ]
    if scope.get("major_group"):
        requested_group = normalize_major_group(
            str(scope["major_group"])
        )
        groups = {
            str(row.get("major_group") or "")
            for row in candidates
            if normalize_major_group(str(row.get("major_group") or ""))
            == requested_group
        }
        if len(groups) == 1:
            scope["major_group"] = next(iter(groups))
    if scope.get("major_code"):
        requested_code = str(scope["major_code"])
        codes = {
            str(row.get("major_code") or "")
            for row in candidates
            if (
                not scope.get("major_group")
                or row.get("major_group") == scope.get("major_group")
            )
            and str(row.get("major_code") or "") == requested_code
        }
        if len(codes) == 1:
            scope["major_code"] = next(iter(codes))
    if scope.get("major_codes"):
        requested_codes = [
            str(code)
            for code in scope["major_codes"]
        ]
        canonical_codes = []
        for requested_code in requested_codes:
            codes = {
                str(row.get("major_code") or "")
                for row in candidates
                if (
                    not scope.get("major_group")
                    or row.get("major_group") == scope.get("major_group")
                )
                and str(row.get("major_code") or "") == requested_code
            }
            canonical_codes.append(
                next(iter(codes))
                if len(codes) == 1
                else requested_code
            )
        scope["major_codes"] = sorted(
            canonical_codes,
            key=lambda value: (
                0,
                int(value),
            )
            if value.isdigit()
            else (1, value),
        )


def profile_field_catalog_text(profile_fields: dict[str, Any]) -> str:
    parts = []
    for field_key in sorted(profile_fields):
        if field_key in RULE_EXPRESSION_FIELD_EXCLUSIONS:
            continue
        definition = profile_fields[field_key]
        value_type = str(definition.get("value_type") or "")
        allowed_values = definition.get("allowed_values") or []
        if allowed_values:
            parts.append(
                f"{field_key}:{value_type}="
                + "|".join(str(item) for item in allowed_values)
            )
        else:
            parts.append(f"{field_key}:{value_type}")
    return "; ".join(parts)


def _normalize_profile_fields(
    profile_fields: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    if not profile_fields:
        return DEFAULT_PROFILE_FIELDS
    normalized: dict[str, dict[str, Any]] = {}
    for field_key, definition in profile_fields.items():
        if isinstance(definition, str):
            normalized[field_key] = {
                "value_type": definition,
                "allowed_values": [],
            }
            continue
        if not isinstance(definition, dict):
            raise ValueError(f"profile field definition is invalid: {field_key}")
        value_type = str(definition.get("value_type") or "")
        normalized[field_key] = {
            "value_type": value_type,
            "allowed_values": list(definition.get("allowed_values") or []),
        }
    return normalized


def _valid_scalar(value: Any, definition: dict[str, Any]) -> bool:
    value_type = definition["value_type"]
    if value_type == "INT":
        if not isinstance(value, int) or isinstance(value, bool):
            return False
    elif value_type == "STRING":
        if not isinstance(value, str) or len(value.encode("utf-8")) > MAX_EXPRESSION_STRING:
            return False
        allowed_values = definition["allowed_values"]
        if allowed_values and value not in allowed_values:
            return False
    elif value_type == "STRING_LIST":
        if (
            not isinstance(value, list)
            or not value
            or len(value) > MAX_EXPRESSION_VALUES
            or any(
                not isinstance(item, str)
                or len(item.encode("utf-8")) > MAX_EXPRESSION_STRING
                for item in value
            )
        ):
            return False
        allowed_values = definition["allowed_values"]
        if allowed_values and any(
            item not in allowed_values for item in value
        ):
            return False
    else:
        return False
    return True


def _validate_expression(
    expression: Any,
    profile_fields: dict[str, dict[str, Any]],
    *,
    path: str = "expression",
    depth: int = 1,
    nodes: list[int] | None = None,
    referenced_fields: set[str] | None = None,
) -> list[str]:
    nodes = nodes if nodes is not None else [0]
    referenced_fields = referenced_fields if referenced_fields is not None else set()
    nodes[0] += 1
    if depth > MAX_EXPRESSION_DEPTH or nodes[0] > MAX_EXPRESSION_NODES:
        return [f"{path}: expression exceeds depth/node limits"]
    if not isinstance(expression, dict):
        return [f"{path}: expression must be an object"]
    operator = expression.get("op")
    if not isinstance(operator, str):
        return [f"{path}.op: operator is required"]

    if operator in {"AND", "OR"}:
        if set(expression) != {"op", "left", "right"}:
            return [f"{path}: {operator} requires only op/left/right"]
        return _validate_expression(
            expression["left"],
            profile_fields,
            path=f"{path}.left",
            depth=depth + 1,
            nodes=nodes,
            referenced_fields=referenced_fields,
        ) + _validate_expression(
            expression["right"],
            profile_fields,
            path=f"{path}.right",
            depth=depth + 1,
            nodes=nodes,
            referenced_fields=referenced_fields,
        )
    if operator == "NOT":
        if set(expression) != {"op", "child"}:
            return [f"{path}: NOT requires only op/child"]
        return _validate_expression(
            expression["child"],
            profile_fields,
            path=f"{path}.child",
            depth=depth + 1,
            nodes=nodes,
            referenced_fields=referenced_fields,
        )
    if operator == "SUBJECT_MATCH":
        if set(expression) != {"op", "subject_req"}:
            return [f"{path}: SUBJECT_MATCH requires only op/subject_req"]
        subject_req = expression.get("subject_req")
        if (
            not isinstance(subject_req, str)
            or not subject_req.strip()
            or len(subject_req.encode("utf-8")) > MAX_EXPRESSION_STRING
        ):
            return [f"{path}.subject_req: invalid subject requirement"]
        referenced_fields.update({"subjects", "category"})
        return []

    field_key = expression.get("field")
    if not isinstance(field_key, str) or field_key not in profile_fields:
        return [f"{path}.field: field is not in the release profile catalog"]
    definition = profile_fields[field_key]
    referenced_fields.add(field_key)
    if operator == "PRESENT":
        if set(expression) != {"op", "field"}:
            return [f"{path}: PRESENT requires only op/field"]
        return []
    if operator in {"EQ", "NEQ", "GTE", "LTE"}:
        if set(expression) != {"op", "field", "value"}:
            return [f"{path}: {operator} requires only op/field/value"]
        if definition["value_type"] == "STRING_LIST":
            return [
                f"{path}.field: {operator} does not support a STRING_LIST field"
            ]
        if operator in {"GTE", "LTE"} and definition["value_type"] != "INT":
            return [f"{path}.field: {operator} requires an INT field"]
        if not _valid_scalar(expression.get("value"), definition):
            return [f"{path}.value: value type or enum does not match field"]
        return []
    if operator == "IN":
        if set(expression) != {"op", "field", "values"}:
            return [f"{path}: IN requires only op/field/values"]
        if definition["value_type"] == "STRING_LIST":
            return [f"{path}.field: IN does not support a STRING_LIST field"]
        values = expression.get("values")
        if (
            not isinstance(values, list)
            or not values
            or len(values) > MAX_EXPRESSION_VALUES
            or not all(_valid_scalar(item, definition) for item in values)
        ):
            return [f"{path}.values: IN values are invalid"]
        return []
    if operator in {"CONTAINS_ALL", "CONTAINS_ANY"}:
        if set(expression) != {"op", "field", "values"}:
            return [f"{path}: {operator} requires only op/field/values"]
        if definition["value_type"] != "STRING_LIST":
            return [f"{path}.field: {operator} requires a STRING_LIST field"]
        values = expression.get("values")
        if (
            not isinstance(values, list)
            or not values
            or len(values) > MAX_EXPRESSION_VALUES
            or any(
                not isinstance(item, str)
                or not item
                or len(item.encode("utf-8")) > MAX_EXPRESSION_STRING
                for item in values
            )
        ):
            return [f"{path}.values: {operator} values are invalid"]
        return []
    return [f"{path}.op: unsupported operator"]


def validate_normalized_rule(
    rule: dict[str, Any],
    profile_fields: dict[str, Any] | None = None,
    plan_rows: list[dict[str, Any]] | None = None,
) -> list[str]:
    definitions = {
        field_key: definition
        for field_key, definition in _normalize_profile_fields(
            profile_fields
        ).items()
        if field_key not in RULE_EXPRESSION_FIELD_EXCLUSIONS
    }
    errors: list[str] = []
    rule_key = rule.get("rule_key")
    if not isinstance(rule_key, str) or not RULE_KEY_PATTERN.fullmatch(rule_key):
        errors.append("rule_key must be a stable ASCII key")
    if rule.get("rule_type") not in RULE_TYPES:
        errors.append("rule_type is unsupported")
    scope = rule.get("scope")
    if not isinstance(scope, dict):
        errors.append("scope must be an object")
        scope = {}
    unknown_scope_keys = set(scope) - SCOPE_KEYS
    if unknown_scope_keys:
        errors.append(
            "scope contains unsupported keys: "
            + ", ".join(sorted(unknown_scope_keys))
        )
    if "application_year" in scope and (
        not isinstance(scope["application_year"], int)
        or isinstance(scope["application_year"], bool)
    ):
        errors.append("scope.application_year must be an INT")
    if "university_id" in scope and (
        not isinstance(scope["university_id"], int)
        or isinstance(scope["university_id"], bool)
        or scope["university_id"] <= 0
    ):
        errors.append("scope.university_id must be a positive INT")
    if "category" in scope and scope["category"] not in {"物理类", "历史类"}:
        errors.append("scope.category is unsupported")
    if "batch" in scope and scope["batch"] != "本科批":
        errors.append("scope.batch is unsupported")
    if "province" in scope and scope["province"] != "湖南":
        errors.append("scope.province is unsupported")
    if "major_code" in scope and (
        not isinstance(scope["major_code"], str)
        or not MAJOR_CODE_PATTERN.fullmatch(scope["major_code"])
    ):
        errors.append(
            "scope.major_code must be a plan code, not a major name"
        )
    if "major_code" in scope and "major_codes" in scope:
        errors.append(
            "scope.major_code and scope.major_codes are mutually exclusive"
        )
    major_codes = scope.get("major_codes")
    if major_codes is not None:
        if (
            not isinstance(major_codes, list)
            or not major_codes
            or len(major_codes) > MAX_SCOPE_MAJOR_CODES
            or any(
                not isinstance(code, str)
                or not MAJOR_CODE_PATTERN.fullmatch(code)
                for code in major_codes
            )
        ):
            errors.append(
                "scope.major_codes must be a non-empty array of plan codes"
            )
            major_codes = []
        elif len(set(major_codes)) != len(major_codes):
            errors.append("scope.major_codes must be unique")
    if "major_group" in scope and (
        not isinstance(scope["major_group"], str)
        or not MAJOR_GROUP_PATTERN.fullmatch(scope["major_group"])
    ):
        errors.append(
            "scope.major_group must be a plan group code, not a major name"
        )
    if plan_rows:
        matching_rows = [
            row
            for row in plan_rows
            if (
                not scope.get("category")
                or row.get("category") == scope.get("category")
            )
            and (
                not scope.get("batch")
                or row.get("batch") == scope.get("batch")
            )
            and (
                not scope.get("major_group")
                or str(row.get("major_group") or "")
                == scope.get("major_group")
            )
            and (
                not scope.get("major_code")
                or str(row.get("major_code") or "")
                == scope.get("major_code")
            )
        ]
        if (
            scope.get("major_group") or scope.get("major_code")
        ) and not matching_rows:
            errors.append(
                "scope major_group/major_code does not match the 2025 plan"
            )
        if major_codes:
            unmatched = [
                code
                for code in major_codes
                if not any(
                    (
                        not scope.get("category")
                        or row.get("category") == scope.get("category")
                    )
                    and (
                        not scope.get("batch")
                        or row.get("batch") == scope.get("batch")
                    )
                    and (
                        not scope.get("major_group")
                        or str(row.get("major_group") or "")
                        == scope.get("major_group")
                    )
                    and str(row.get("major_code") or "") == code
                    for row in plan_rows
                )
            ]
            if unmatched:
                errors.append(
                    "scope.major_codes do not match the 2025 plan: "
                    + ", ".join(unmatched)
                )
    required_fields = rule.get("required_profile_fields")
    if (
        not isinstance(required_fields, list)
        or not required_fields
        or any(not isinstance(item, str) for item in required_fields)
        or len(set(required_fields)) != len(required_fields)
    ):
        errors.append("required_profile_fields must be a unique non-empty array")
        required_fields = []
    referenced_fields: set[str] = set()
    errors.extend(
        _validate_expression(
            rule.get("expression"),
            definitions,
            referenced_fields=referenced_fields,
        )
    )
    if set(required_fields) != referenced_fields:
        errors.append(
            "required_profile_fields must exactly match expression fields"
        )
    if not REASON_CODE_PATTERN.fullmatch(str(rule.get("reason_code") or "")):
        errors.append("reason_code must be an uppercase stable code")
    try:
        encoded = json.dumps(
            rule.get("expression"),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError):
        errors.append("expression must be JSON serializable")
    else:
        if len(encoded) > 32 * 1024:
            errors.append("expression exceeds 32 KiB")
    return errors


def validate_scope_semantics(rule: dict[str, Any]) -> list[str]:
    if not any(
        key in rule
        for key in (
            "scope_basis",
            "academic_unit_names",
            "special_plan_names",
        )
    ):
        return []
    errors: list[str] = []
    scope_basis = rule.get("scope_basis")
    if (
        "scope_basis" in rule
        and scope_basis not in SUPPORTED_SCOPE_BASES
    ):
        errors.append("scope_basis is unsupported")
        scope_basis = ""

    academic_raw = rule.get("academic_unit_names", [])
    academic_unit_names: list[str] = []
    if (
        not isinstance(academic_raw, list)
        or any(
            not isinstance(name, str) or not name.strip()
            for name in academic_raw
        )
    ):
        errors.append(
            "academic_unit_names must be an array of non-empty strings"
        )
    else:
        academic_unit_names = normalize_academic_unit_names(
            academic_raw
        )
        if len(academic_unit_names) != len(academic_raw):
            errors.append("academic_unit_names must be unique")
        if len(academic_unit_names) > MAX_ACADEMIC_UNIT_NAMES:
            errors.append("academic_unit_names exceeds 16 entries")

    major_names = rule.get("major_names", [])
    if scope_basis == "NAMED_ACADEMIC_UNITS":
        if not academic_unit_names:
            errors.append(
                "NAMED_ACADEMIC_UNITS requires academic_unit_names"
            )
        if major_names:
            errors.append(
                "NAMED_ACADEMIC_UNITS requires empty major_names"
            )
        if rule.get("special_plan_names"):
            errors.append(
                "NAMED_ACADEMIC_UNITS requires empty special_plan_names"
            )
    elif academic_unit_names:
        errors.append(
            "academic_unit_names requires "
            "scope_basis=NAMED_ACADEMIC_UNITS"
        )
    return errors


def validate_scope_source_alignment(
    rule: dict[str, Any],
    source_text: str,
) -> list[str]:
    if rule.get("scope_basis") != "NAMED_ACADEMIC_UNITS":
        return []
    raw_names = rule.get("academic_unit_names")
    if not isinstance(raw_names, list):
        return []
    normalized_source = normalize_scope_text(source_text)
    errors: list[str] = []
    for name in normalize_academic_unit_names(raw_names):
        if normalize_scope_text(name) not in normalized_source:
            errors.append(
                f"{name}: source text does not mention this "
                "academic unit"
            )
    return errors


def validate_source_alignment(
    rule: dict[str, Any],
    source_text: str,
) -> list[str]:
    referenced_fields: set[str] = set()
    _validate_expression(
        rule.get("expression"),
        DEFAULT_PROFILE_FIELDS,
        referenced_fields=referenced_fields,
    )
    errors = []
    for field_key in sorted(referenced_fields):
        pattern = FIELD_SOURCE_PATTERNS.get(field_key)
        if pattern is not None and not pattern.search(source_text):
            errors.append(
                f"{field_key}: source text does not contain this fact type"
            )
    if (
        "physical_exam.color_vision" in referenced_fields
        and "单色识别不全" in source_text
        and "色弱" not in source_text
        and "色盲" not in source_text
    ):
        errors.append(
            "physical_exam.color_vision cannot represent 单色识别不全"
        )
    return errors


def validate_candidate(
    value: Any,
    profile_fields: dict[str, Any] | None = None,
    plan_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("candidate must be an object")
    source_text = value.get("source_text")
    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("source_text is required")
    source_sha256 = value.get("source_sha256") or text_sha256(source_text)
    if source_sha256 != text_sha256(source_text):
        raise ValueError("source_sha256 does not match source_text")
    classification = value.get("clause_classification")
    if classification not in CLASSIFICATIONS:
        raise ValueError("invalid clause_classification")
    compile_status = value.get("compile_status", "PENDING")
    if compile_status not in COMPILE_STATUSES:
        raise ValueError("invalid compile_status")
    requires_manual_review = value.get("requires_manual_review", False)
    if not isinstance(requires_manual_review, bool):
        raise ValueError("requires_manual_review must be a boolean")
    rule_template_id = value.get("rule_template_id")
    if rule_template_id is not None and not isinstance(rule_template_id, str):
        raise ValueError("rule_template_id must be a string or null")
    rule_binding_id = value.get("rule_binding_id")
    if rule_binding_id is not None and not isinstance(rule_binding_id, str):
        raise ValueError("rule_binding_id must be a string or null")
    mapping_summary = value.get("mapping_summary", {})
    if not isinstance(mapping_summary, dict):
        raise ValueError("mapping_summary must be an object")
    normalized_rule = value.get("normalized_rule")
    if normalized_rule is not None and not isinstance(normalized_rule, dict):
        raise ValueError("normalized_rule must be an object or null")
    if classification == "HARD_REQUIREMENT" and normalized_rule is None:
        raise ValueError("hard requirement requires normalized_rule")
    compile_reason = str(value.get("compile_reason") or "")
    if normalized_rule is not None:
        normalized_rule = normalize_integral_numbers(normalized_rule)
        normalize_scope_codes(normalized_rule, plan_rows or [])
        rule_errors = validate_normalized_rule(
            normalized_rule,
            profile_fields,
            plan_rows=plan_rows,
        )
        rule_errors.extend(
            validate_source_alignment(normalized_rule, source_text)
        )
        rule_errors.extend(
            validate_scope_semantics(normalized_rule)
        )
        rule_errors.extend(
            validate_scope_source_alignment(
                normalized_rule,
                source_text,
            )
        )
        if rule_errors:
            compile_status = "NEEDS_REVIEW"
            compile_reason = "; ".join(
                part for part in (compile_reason, *rule_errors) if part
            )[:2000]
    elif compile_status == "PENDING":
        compile_status = "NEEDS_REVIEW"
    return {
        "doc_id": value.get("doc_id"),
        "chunk_id": value.get("chunk_id"),
        "source_section": str(value.get("source_section") or ""),
        "source_text": source_text,
        "source_sha256": source_sha256,
        "clause_classification": classification,
        "normalized_rule": normalized_rule,
        "compile_status": compile_status,
        "compile_reason": compile_reason,
        "requires_manual_review": requires_manual_review,
        "rule_template_id": rule_template_id,
        "rule_binding_id": rule_binding_id,
        "mapping_summary": mapping_summary,
        "audit_finding_index": value.get("audit_finding_index"),
    }


def validate_batch(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("input must be an object")
    snapshot = value.get("source_snapshot_sha256")
    if (
        not isinstance(snapshot, str)
        or len(snapshot) != 64
        or any(character not in "0123456789abcdef" for character in snapshot)
    ):
        raise ValueError("source_snapshot_sha256 must be lowercase SHA-256")
    candidates = value.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("candidates must be a non-empty array")
    batch = value.get("batch", {})
    if not isinstance(batch, dict):
        raise ValueError("batch must be an object")
    for key in (
        "prompt_template_key",
        "prompt_template_version",
        "response_schema_key",
        "response_schema_version",
        "model_id",
    ):
        if not isinstance(batch.get(key), str) or not batch[key].strip():
            raise ValueError(f"batch.{key} is required")
    return {
        "source_snapshot_sha256": snapshot,
        "batch": batch,
        "candidates": [validate_candidate(item) for item in candidates],
    }


def main() -> None:
    args = parse_args()
    document = validate_batch(
        json.loads(args.input.read_text(encoding="utf-8"))
    )
    with psycopg.connect(args.dsn, autocommit=False) as conn:
        release = conn.execute(
            "SELECT status FROM release WHERE release_id = %s",
            (args.release_id,),
        ).fetchone()
        if release is None:
            raise SystemExit(f"release 不存在: {args.release_id}")
        batch = document["batch"]
        batch_id = conn.execute(
            """
            INSERT INTO rule_extraction_batch (
                source_snapshot_sha256, status,
                prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version,
                model_id, created_by, completed_at
            ) VALUES (
                %s, 'REVIEW_READY', %s, %s, %s, %s, %s, %s, NOW()
            )
            RETURNING batch_id
            """,
            (
                document["source_snapshot_sha256"],
                batch["prompt_template_key"],
                batch["prompt_template_version"],
                batch["response_schema_key"],
                batch["response_schema_version"],
                batch["model_id"],
                args.created_by,
            ),
        ).fetchone()[0]
        for candidate in document["candidates"]:
            conn.execute(
                """
                INSERT INTO rule_extraction_candidate (
                    batch_id, doc_id, chunk_id, source_section,
                    source_text, source_sha256, clause_classification,
                    normalized_rule, compile_status, compile_reason,
                    requires_manual_review, rule_template_id,
                    rule_binding_id, mapping_summary, audit_finding_index
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                """,
                (
                    batch_id,
                    candidate["doc_id"],
                    candidate["chunk_id"],
                    candidate["source_section"],
                    candidate["source_text"],
                    candidate["source_sha256"],
                    candidate["clause_classification"],
                    (
                        Jsonb(candidate["normalized_rule"])
                        if candidate["normalized_rule"] is not None
                        else None
                    ),
                    candidate["compile_status"],
                    candidate["compile_reason"],
                    candidate["requires_manual_review"],
                    candidate["rule_template_id"],
                    candidate["rule_binding_id"],
                    Jsonb(candidate["mapping_summary"]),
                    candidate["audit_finding_index"],
                ),
            )
        conn.commit()
    print(
        json.dumps(
            {
                "release_id": args.release_id,
                "batch_id": str(batch_id),
                "candidate_count": len(document["candidates"]),
                "status": "REVIEW_READY",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
