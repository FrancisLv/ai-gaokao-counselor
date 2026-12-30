"""候选人处置记录与用户侧资格状态的确定性投影。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
from typing import Any


STAGE_OUTSIDE_CURRENT_PLAN = "OUTSIDE_CURRENT_PLAN"
STAGE_ELIGIBILITY = "ELIGIBILITY"
STAGE_FINAL_RECOMMENDATION = "FINAL_RECOMMENDATION"
STAGE_RECOMMENDED = "RECOMMENDED"

REASON_OUTSIDE_CURRENT_PLAN = "OUTSIDE_CURRENT_PLAN"
REASON_ELIGIBILITY_NOT_MET = "ELIGIBILITY_HARD_REQUIREMENT_NOT_MET"
REASON_ELIGIBILITY_INFO_REQUIRED = "ELIGIBILITY_INFO_REQUIRED"
REASON_NOT_SELECTED_BY_ALLOCATION = "NOT_SELECTED_BY_ALLOCATION"

QUALIFICATION_STATUS_PASS = "PASS"
QUALIFICATION_STATUS_PASS_PARTIAL = "PASS_PARTIAL"
QUALIFICATION_STATUS_FAIL = "FAIL"
QUALIFICATION_STATUS_UNKNOWN = "UNKNOWN"
QUALIFICATION_STATUS_UNAVAILABLE = "UNAVAILABLE"

QUALIFICATION_STATUS_LABELS = {
    QUALIFICATION_STATUS_PASS: "未发现硬性限制",
    QUALIFICATION_STATUS_PASS_PARTIAL: "部分专业不满足硬性要求",
    QUALIFICATION_STATUS_FAIL: "不满足硬性要求",
    QUALIFICATION_STATUS_UNKNOWN: "需要补充信息",
    QUALIFICATION_STATUS_UNAVAILABLE: "无法核验",
}

_MISSING_RECOMMENDATION_PATTERN = re.compile(
    r"(?:为什么|为何|怎么).{0,30}"
    r"(?:没有|没能|没|不在|不含|不包含|未包含|"
    r"未进入|未能进入|未出现|未推荐|没推荐|看不到|遗漏|漏掉)"
    r".{0,18}(?:大学|学院|院校|专业组|推荐|报告)",
)
_UNIVERSITY_MENTION_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z]{2,30}(?:大学|学院)"
)

_PROFILE_FIELD_LABELS = {
    "aptitude.drawing_foundation": "绘画基础",
    "foreign_language": "外语语种",
    "physical_exam.color_discrimination": "颜色识别能力",
    "physical_exam.color_vision": "色觉",
    "physical_exam.corrected_vision_left_tenths": "左眼矫正视力",
    "physical_exam.corrected_vision_right_tenths": "右眼矫正视力",
    "physical_exam.hearing": "两耳听力",
    "physical_exam.height_cm": "身高",
    "physical_exam.speech": "口吃情况",
    "physical_exam.uncorrected_vision_left_tenths": "左眼裸眼视力",
    "physical_exam.uncorrected_vision_right_tenths": "右眼裸眼视力",
}
_PROFILE_VALUE_LABELS = {
    "aptitude.drawing_foundation": {
        "CONFIRMED": "具备",
        "NOT_CONFIRMED": "不具备",
    },
    "physical_exam.color_discrimination": {
        "NORMAL": "可准确识别",
        "IMPAIRED": "有颜色识别障碍",
    },
    "physical_exam.color_vision": {
        "NORMAL": "正常",
        "COLOR_WEAK": "色弱",
        "COLOR_BLIND": "色盲",
    },
    "physical_exam.hearing": {
        "NORMAL": "正常",
        "IMPAIRED": "有障碍",
    },
    "physical_exam.speech": {
        "NORMAL": "无口吃",
        "STUTTER": "有口吃",
    },
}


def normalize_major_group(value: Any) -> str:
    text = "".join(str(value or "").strip().split())
    return text.replace("（", "").replace("）", "").strip("()")


def candidate_identity(candidate: Mapping[str, Any]) -> tuple[str, str]:
    return (
        str(candidate.get("university_code") or "").strip(),
        normalize_major_group(candidate.get("major_group")),
    )


def candidate_ref(candidate: Mapping[str, Any]) -> str:
    university_code = str(
        candidate.get("university_code") or ""
    ).strip()
    major_group = str(
        candidate.get("major_group") or ""
    ).strip()
    if not university_code or not major_group:
        return ""
    return f"candidate:{university_code}|{major_group}"


def qualification_status_label(status: Any) -> str:
    return QUALIFICATION_STATUS_LABELS.get(
        str(status or "").strip().upper(),
        "无法核验",
    )


def qualification_failure_details(
    profile_fields: Mapping[str, Any],
    rules_by_key: Mapping[str, Mapping[str, Any]],
    rule_keys: Sequence[str],
) -> list[str]:
    """把确定性规则失败转换为用户能理解的要求与实际值对比。"""
    details: list[str] = []
    seen_keys: set[str] = set()
    for raw_key in rule_keys:
        key = str(raw_key or "").strip()
        if (
            not key
            or key in seen_keys
            or key.startswith("manual-exclusion:")
        ):
            continue
        seen_keys.add(key)
        rule = rules_by_key.get(key)
        if not isinstance(rule, Mapping):
            continue
        detail = _qualification_failure_detail(
            profile_fields,
            rule,
        )
        if detail and detail not in details:
            details.append(detail)
        if len(details) >= 3:
            break
    return details


def _qualification_failure_detail(
    profile_fields: Mapping[str, Any],
    rule: Mapping[str, Any],
) -> str:
    expression = rule.get("expression")
    if not isinstance(expression, Mapping):
        return ""
    if str(expression.get("op") or "").upper() != "NOT":
        return ""
    required = expression.get("child")
    if not isinstance(required, Mapping):
        return ""
    field_key = str(required.get("field") or "").strip()
    if not field_key:
        return ""
    actual = _profile_field_value(profile_fields, field_key)
    if actual is None:
        return ""
    operator = str(required.get("op") or "").upper()
    label = _profile_field_label(field_key)
    actual_text = _profile_value_text(field_key, actual)
    if operator in {"GTE", "LTE"}:
        expected = required.get("value")
        actual_number = _numeric_value(actual)
        expected_number = _numeric_value(expected)
        if actual_number is None or expected_number is None:
            return ""
        expected_text = _profile_value_text(field_key, expected)
        if operator == "GTE" and actual_number < expected_number:
            return (
                f"{label}为{actual_text}，"
                f"低于该专业组要求的最低{expected_text}"
            )
        if operator == "LTE" and actual_number > expected_number:
            return (
                f"{label}为{actual_text}，"
                f"高于该专业组要求的最高{expected_text}"
            )
        return ""
    if operator in {"EQ", "NEQ"}:
        expected = required.get("value")
        if expected is None:
            return ""
        matches = _normalized_scalar(actual) == _normalized_scalar(
            expected
        )
        if operator == "EQ" and not matches:
            expected_text = _profile_value_text(field_key, expected)
            return (
                f"{label}为{actual_text}，"
                f"不符合该专业组要求的{expected_text}"
            )
        if operator == "NEQ" and matches:
            return (
                f"{label}为{actual_text}，"
                "不符合该专业组对该项的限制"
            )
        return ""
    if operator == "IN":
        values = required.get("values")
        if not isinstance(values, Sequence) or isinstance(
            values,
            (str, bytes, bytearray),
        ):
            return ""
        allowed = [
            _normalized_scalar(item) for item in values
        ]
        if _normalized_scalar(actual) not in allowed:
            allowed_text = "、".join(
                _profile_value_text(field_key, item)
                for item in values
            )
            return (
                f"{label}为{actual_text}，"
                f"不在该专业组允许的范围内（{allowed_text}）"
            )
    return ""


def _profile_field_label(field_key: str) -> str:
    if field_key.startswith("single_subject_scores."):
        subject = field_key.removeprefix(
            "single_subject_scores."
        ).strip()
        if subject:
            return f"{subject}单科成绩"
    return _PROFILE_FIELD_LABELS.get(field_key, "相关信息")


def _profile_field_value(
    profile_fields: Mapping[str, Any],
    field_key: str,
) -> Any:
    field = profile_fields.get(field_key)
    if not isinstance(field, Mapping):
        return None
    if str(field.get("state") or "").upper() not in {
        "PROVIDED",
        "DEFAULT",
        "DERIVED",
    }:
        return None
    return field.get("value")


def _profile_value_text(field_key: str, value: Any) -> str:
    normalized = str(value or "").strip()
    mapped = _PROFILE_VALUE_LABELS.get(field_key, {}).get(
        normalized
    )
    if mapped:
        return mapped
    if field_key.startswith("single_subject_scores."):
        return f"{normalized}分"
    if field_key == "physical_exam.height_cm":
        return f"{normalized}厘米"
    return normalized


def _numeric_value(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalized_scalar(value: Any) -> str:
    return str(value).strip()


def pending_target_matches(
    candidate: Mapping[str, Any],
    target: Mapping[str, Any],
) -> bool:
    group = normalize_major_group(target.get("major_group"))
    if not group or normalize_major_group(
        candidate.get("major_group")
    ) != group:
        return False
    target_school_id = str(
        target.get("school_id") or ""
    ).strip()
    school_id = str(
        candidate.get("school_id") or ""
    ).strip()
    if target_school_id and school_id:
        return target_school_id == school_id
    target_code = str(
        target.get("university_code") or ""
    ).strip()
    code = str(candidate.get("university_code") or "").strip()
    if target_code and code:
        return target_code == code
    target_name = "".join(
        str(target.get("university_name") or "").split()
    )
    name = "".join(
        str(candidate.get("university_name") or "").split()
    )
    return bool(target_name and name and target_name == name)


def select_pending_target_row(
    candidates: Sequence[Mapping[str, Any]],
    target: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    """从候选中选出唯一的待核验目标，避免同名组被重复追加。"""
    matches = [
        candidate
        for candidate in candidates
        if isinstance(candidate, Mapping)
        and pending_target_matches(candidate, target)
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) <= 1:
        return None
    target_code = str(
        target.get("university_code") or ""
    ).strip()
    if not target_code:
        return None
    exact_code = [
        candidate
        for candidate in matches
        if str(
            candidate.get("university_code") or ""
        ).strip()
        == target_code
    ]
    return exact_code[0] if len(exact_code) == 1 else None


def _candidate_snapshot(candidate: Mapping[str, Any]) -> dict[str, Any]:
    majors = []
    for raw in candidate.get("majors") or ():
        if not isinstance(raw, Mapping):
            continue
        majors.append({
            "major_code": str(raw.get("major_code") or "").strip(),
            "major_name": str(raw.get("major_name") or "").strip(),
            "subject_req": str(
                raw.get("subject_req") or ""
            ).strip(),
            "in_current_plan": bool(
                raw.get("in_current_plan", True)
            ),
        })
    return {
        "candidate_ref": candidate_ref(candidate),
        "university_id": _int(candidate.get("university_id")),
        "university_code": str(
            candidate.get("university_code") or ""
        ).strip(),
        "university_name": str(
            candidate.get("university_name") or ""
        ).strip(),
        "major_group": str(
            candidate.get("major_group") or ""
        ).strip(),
        "school_id": str(candidate.get("school_id") or "").strip(),
        "in_current_plan": True,
        "majors": majors,
        "stage": str(candidate.get("stage") or "").strip(),
        "reason_codes": _string_list(
            candidate.get("reason_codes")
        ),
        "reason_details": _string_list(
            candidate.get("reason_details")
        ),
        "recommended": False,
        "final_rank": 0,
        "pending_target": False,
        "qualification_status": "",
        "qualification_reason_details": [],
    }


def build_candidate_dispositions(
    *,
    algorithm_dispositions: Sequence[Mapping[str, Any]],
    eligibility_groups: Sequence[Mapping[str, Any]],
    recommended_ranks: Mapping[tuple[str, str], int],
    pending_target: Mapping[str, Any] | None,
    scope: Mapping[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    by_identity: dict[tuple[str, str], int] = {}
    for raw in algorithm_dispositions:
        candidate = raw.get("candidate")
        if not isinstance(candidate, Mapping):
            continue
        payload = {
            **candidate,
            "stage": str(raw.get("stage") or "").strip(),
            "reason_codes": raw.get("reason_codes") or (),
            "reason_details": raw.get("reason_details") or (),
        }
        snapshot = _candidate_snapshot(payload)
        identity = candidate_identity(snapshot)
        by_identity[identity] = len(rows)
        rows.append(snapshot)

    target_identity: tuple[str, str] | None = None
    if isinstance(pending_target, Mapping) and pending_target:
        target_group = normalize_major_group(
            pending_target.get("major_group")
        )
        target_code = str(
            pending_target.get("university_code") or ""
        ).strip()
        target_name = "".join(
            str(
                pending_target.get("university_name") or ""
            ).split()
        )
        target_row = select_pending_target_row(
            rows,
            pending_target,
        )
        if target_row is not None:
            target_row["pending_target"] = True
            target_identity = candidate_identity(target_row)
        if target_identity is None:
            synthetic = _candidate_snapshot({
                "university_code": target_code,
                "university_name": str(
                    pending_target.get("university_name") or ""
                ).strip(),
                "major_group": str(
                    pending_target.get("major_group") or ""
                ).strip(),
                "school_id": str(
                    pending_target.get("school_id") or ""
                ).strip(),
                "majors": [],
                "stage": STAGE_OUTSIDE_CURRENT_PLAN,
                "reason_codes": [REASON_OUTSIDE_CURRENT_PLAN],
                "reason_details": [
                    _outside_plan_reason(scope)
                ],
            })
            synthetic["in_current_plan"] = False
            synthetic["qualification_status"] = (
                QUALIFICATION_STATUS_UNAVAILABLE
            )
            synthetic["pending_target"] = True
            target_identity = (
                target_code,
                target_group,
            )
            rows.append(synthetic)

    eligibility_by_identity = {
        _eligibility_identity(group): group
        for group in eligibility_groups
        if isinstance(group, Mapping)
    }
    for row in rows:
        identity = candidate_identity(row)
        qualification = eligibility_by_identity.get(identity)
        if qualification:
            status = str(
                qualification.get("status") or ""
            ).strip().upper()
            row["qualification_status"] = status
            row["qualification_reason_details"] = (
                _qualification_reason_details(
                    status,
                    qualification,
                )
            )

        rank = int(recommended_ranks.get(identity, 0))
        if rank > 0:
            row["recommended"] = True
            row["final_rank"] = rank
            row["stage"] = STAGE_RECOMMENDED
            row["reason_codes"] = []
            row["reason_details"] = []
            continue

        status = str(
            row.get("qualification_status") or ""
        ).strip().upper()
        if status in {
            QUALIFICATION_STATUS_FAIL,
            QUALIFICATION_STATUS_UNKNOWN,
        }:
            code = (
                REASON_ELIGIBILITY_NOT_MET
                if status == QUALIFICATION_STATUS_FAIL
                else REASON_ELIGIBILITY_INFO_REQUIRED
            )
            if not row["reason_codes"]:
                row["stage"] = STAGE_ELIGIBILITY
            _append_unique(
                row["reason_codes"],
                code,
            )
            for detail in row[
                "qualification_reason_details"
            ]:
                _append_unique(
                    row["reason_details"],
                    detail,
                )
            continue

        if (
            status in {
                QUALIFICATION_STATUS_PASS,
                QUALIFICATION_STATUS_PASS_PARTIAL,
            }
            and not row["reason_codes"]
        ):
            row["stage"] = STAGE_FINAL_RECOMMENDATION
            row["reason_codes"] = [
                REASON_NOT_SELECTED_BY_ALLOCATION
            ]
            row["reason_details"] = [
                "已通过资格核验，但综合你的偏好和冲稳保配比后，"
                "没有进入最终推荐名额"
            ]

    if target_identity is not None:
        for row in rows:
            if candidate_identity(row) == target_identity:
                row["pending_target"] = True
                break
    return rows


def formal_qualification_results(
    dispositions: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    visible = [
        row
        for row in dispositions
        if isinstance(row, Mapping)
        and (
            bool(row.get("recommended"))
            or bool(row.get("pending_target"))
        )
    ]
    visible.sort(
        key=lambda row: (
            0 if bool(row.get("pending_target")) else 1,
            (
                int(row.get("final_rank") or 0)
                if int(row.get("final_rank") or 0) > 0
                else 2**31 - 1
            ),
            str(row.get("university_code") or ""),
            normalize_major_group(row.get("major_group")),
        )
    )
    return [
        {
            "candidate_ref": str(
                row.get("candidate_ref") or ""
            ),
            "university_code": str(
                row.get("university_code") or ""
            ),
            "university_id": _int(row.get("university_id")),
            "university_name": str(
                row.get("university_name") or ""
            ),
            "major_group": str(
                row.get("major_group") or ""
            ),
            "school_id": str(row.get("school_id") or ""),
            "status": str(
                row.get("qualification_status") or ""
            ).strip().upper(),
            "reason_details": _string_list(
                row.get("qualification_reason_details")
            ),
            "recommended": bool(row.get("recommended")),
            "pending_target": bool(
                row.get("pending_target")
            ),
        }
        for row in visible
    ]


def find_target_disposition(
    dispositions: Sequence[Mapping[str, Any]],
    target: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    pending_rows = [
        row
        for row in dispositions
        if isinstance(row, Mapping)
        and bool(row.get("pending_target"))
    ]
    return select_pending_target_row(pending_rows, target)


def is_missing_recommendation_question(question: Any) -> bool:
    return bool(
        _MISSING_RECOMMENDATION_PATTERN.search(
            str(question or "").strip()
        )
    )


def resolve_disposition_question(
    question: Any,
    dispositions: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    text = str(question or "").strip()
    rows = [
        row
        for row in dispositions
        if isinstance(row, Mapping)
    ]
    known_names = {
        str(row.get("university_name") or "").strip()
        for row in rows
        if str(row.get("university_name") or "").strip()
    }
    mentioned_names = sorted(
        (
            name
            for name in known_names
            if name in text
        ),
        key=len,
        reverse=True,
    )
    normalized_group = normalize_major_group(
        unique_group_from_question(text)
    )
    if mentioned_names:
        candidates = [
            row
            for row in rows
            if str(row.get("university_name") or "").strip()
            in mentioned_names
        ]
    else:
        if _UNIVERSITY_MENTION_PATTERN.search(text):
            return {
                "status": "NOT_IN_PLAN",
                "rows": [],
            }
        candidates = rows

    if normalized_group:
        candidates = [
            row
            for row in candidates
            if (
                normalize_major_group(
                    row.get("major_group")
                )
                == normalized_group
            )
        ]

    if (mentioned_names or normalized_group) and not candidates:
        return {
            "status": "NOT_IN_PLAN",
            "rows": [],
        }
    if not candidates:
        return None
    if len(candidates) == 1:
        return {
            "status": "RESOLVED",
            "rows": candidates,
        }
    return {
        "status": "AMBIGUOUS",
        "rows": candidates,
    }


def missing_recommendation_projection(
    question: Any,
    dispositions: Sequence[Mapping[str, Any]],
    *,
    scope: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not is_missing_recommendation_question(question):
        return None
    resolved = resolve_disposition_question(
        question,
        dispositions,
    )
    if resolved is None:
        return {
            "status": "CLARIFICATION_REQUIRED",
            "answer": "请说明你想确认的学校名称或专业组代码。",
            "blocks": [{
                "kind": "SUMMARY",
                "text": "请说明你想确认的学校名称或专业组代码。",
                "fact_refs": [],
                "evidence_ids": [],
            }],
            "candidate_refs": [],
            "fact_refs": [],
            "citations": [],
            "limitations": [],
            "suggested_followups": [],
            "suggested_actions": [],
            "degraded": False,
            "degradation_reason": "",
        }
    if resolved["status"] == "NOT_IN_PLAN":
        summary = _outside_plan_reason(scope or {})
        return _missing_result_payload(
            status="ANSWERED",
            summary=summary,
            details=(),
            limitations=(
                "当前正式报告只能依据生成时绑定的报考范围和招生计划回答。",
            ),
            candidate_refs=(),
            actions=(),
        )
    rows = list(resolved["rows"])
    if resolved["status"] == "AMBIGUOUS":
        first = rows[0]
        school = str(
            first.get("university_name") or ""
        ).strip()
        has_recommended_group = any(
            bool(row.get("recommended"))
            for row in rows
        )
        labels = [
            f"{school} {str(row.get('major_group') or '').strip()}专业组"
            for row in rows
        ]
        return _missing_result_payload(
            status="CLARIFICATION_REQUIRED",
            summary=(
                f"{school}已出现在当前正式报告中，"
                "当前有多个专业组，请先明确要确认哪一个专业组。"
                if has_recommended_group
                else f"{school}在当前招生计划中有多个专业组，"
                "请先明确要确认哪一个专业组。"
            ),
            details=tuple(
                f"{index}. {label}"
                for index, label in enumerate(labels, start=1)
            ),
            limitations=(),
            candidate_refs=(),
            actions=(),
        )
    row = rows[0]
    label = _candidate_label(row)
    if bool(row.get("recommended")):
        summary = f"{label}已出现在当前正式报告中。"
    else:
        reasons = _string_list(row.get("reason_details"))
        if reasons:
            summary = f"{label}未进入本次推荐：{reasons[0]}"
            details = tuple(reasons[1:])
        elif row.get("qualification_status"):
            summary = (
                f"{label}未进入本次推荐："
                f"资格核验结果为"
                f"{qualification_status_label(row.get('qualification_status'))}。"
            )
            details = ()
        else:
            summary = (
                f"原正式报告没有记录{label}未进入本次推荐的明确原因，"
                "系统不能反推。"
            )
            details = ()
    qualification_status = str(
        row.get("qualification_status") or ""
    ).strip().upper()
    if (
        not bool(row.get("recommended"))
        and qualification_status
        and not summary.endswith(
            qualification_status_label(
                qualification_status
            )
            + "。"
        )
    ):
        details = (
            f"资格核验结果："
            f"{qualification_status_label(qualification_status)}。",
            *details,
        )
    actions = _actions_for_disposition(row)
    return _missing_result_payload(
        status="ANSWERED",
        summary=summary,
        details=details,
        limitations=(
            "仅依据当前正式报告的确定性记录解释，"
            "不代表学校或招生考试机构的最终审核结论。",
        ),
        candidate_refs=(
            (str(row.get("candidate_ref") or ""),)
            if bool(row.get("recommended"))
            and row.get("candidate_ref")
            else ()
        ),
        actions=actions,
    )


def qualification_guidance_projection(
    row: Mapping[str, Any],
    *,
    include_result: bool,
) -> dict[str, Any]:
    label = _candidate_label(row)
    status = str(
        row.get("qualification_status") or ""
    ).strip().upper()
    status_text = qualification_status_label(status)
    reasons = _string_list(
        row.get("qualification_reason_details")
    )
    summary = (
        f"当前正式报告对{label}的资格核验结果为：{status_text}。"
        if include_result
        else f"可以查看当前正式报告中{label}的资格核验结果。"
    )
    if include_result and reasons:
        summary += "；".join(reasons) + "。"
    actions = [_open_qualification_action(row)]
    return _missing_result_payload(
        status="ANSWERED",
        summary=summary,
        details=(),
        limitations=(
            "仅按当前填写信息核验，最终以学校和招生考试机构审核为准。",
        ),
        candidate_refs=(
            (str(row.get("candidate_ref") or ""),)
            if row.get("candidate_ref")
            else ()
        ),
        actions=actions,
    )


def new_report_fallback_projection(
    target: Mapping[str, Any] | None,
) -> dict[str, Any]:
    summary = (
        "原正式报告未保存该专业组的资格核验结果及未进入本次推荐原因，"
        "系统不能从旧报告反推。请新建一份正式报告核验。"
    )
    actions = [
        _action(
            action_target="START_FORMAL_REPORT",
            label="新建正式报告并核验",
            message_text="",
            target=target or {},
        )
    ]
    return _missing_result_payload(
        status="ANSWERED",
        summary=summary,
        details=(),
        limitations=(
            "历史正式报告保持不可变，不原地补写新的资格结果。",
        ),
        candidate_refs=(),
        actions=tuple(actions),
    )


def question_mentions_group(question: str, group: Any) -> bool:
    clean = normalize_major_group(group)
    if not clean:
        return False
    escaped = re.escape(clean)
    return (
        re.search(
            rf"(?<![0-9A-Za-z]){escaped}\s*(?:专业)?组",
            question,
            re.IGNORECASE,
        )
        is not None
        or re.search(
            rf"专业组\s*(?:[（(]?\s*{escaped}\s*[）)]?|"
            rf"{escaped}(?![0-9A-Za-z]))",
            question,
            re.IGNORECASE,
        )
        is not None
    )


def unique_group_from_question(question: str) -> str:
    matches = re.findall(
        r"(?:专业组\s*[（(]?\s*([0-9A-Za-z]{1,8})[）)]?|"
        r"[（(]?\s*([0-9A-Za-z]{1,8})\s*[）)]?\s*专业组)",
        question,
        re.IGNORECASE,
    )
    values = {
        value
        for pair in matches
        for value in pair
        if value
    }
    return next(iter(values)) if len(values) == 1 else ""


def target_from_missing_question(
    question: Any,
) -> dict[str, str] | None:
    text = str(question or "").strip()
    group = unique_group_from_question(text)
    if not group:
        return None
    for marker in (
        "未能进入",
        "未进入",
        "不包含",
        "未包含",
        "看不到",
        "没有",
        "缺少",
        "漏掉",
        "遗漏",
        "不含",
        "不在",
    ):
        if marker not in text:
            continue
        tail = text.split(marker, 1)[1]
        university_name = _extract_university_name(tail)
        if not university_name:
            university_name = _extract_university_name(text)
        if university_name:
            return {
                "university_code": "",
                "university_name": university_name,
                "major_group": group,
                "school_id": "",
            }
    return None


def _extract_university_name(text: Any) -> str:
    match = _UNIVERSITY_MENTION_PATTERN.search(
        str(text or "").strip()
    )
    if match is None:
        return ""
    name = match.group(0)
    for prefix in (
        "为什么",
        "为何",
        "怎么",
        "请问",
        "当前",
        "本次",
        "推荐报告里",
        "推荐报告中",
        "推荐里面",
        "推荐里",
        "推荐中",
        "推荐",
        "正式报告里",
        "正式报告中",
        "报告里面",
        "报告里",
        "报告中",
        "系统",
        "没有",
        "没能",
        "未能进入",
        "未进入",
        "不包含",
        "未包含",
        "看不到",
        "缺少",
        "遗漏",
        "漏掉",
        "不含",
        "不在",
        "没",
    ):
        while name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix):]
    return name


def _candidate_label(row: Mapping[str, Any]) -> str:
    university_name = str(
        row.get("university_name") or ""
    ).strip()
    major_group = str(
        row.get("major_group") or ""
    ).strip()
    return (
        f"{university_name} {major_group}专业组"
        if university_name and major_group
        else university_name or major_group or "该专业组"
    )


def _missing_result_payload(
    *,
    status: str,
    summary: str,
    details: Sequence[str],
    limitations: Sequence[str],
    candidate_refs: Sequence[str],
    actions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    blocks = [{
        "kind": "SUMMARY",
        "text": summary,
        "fact_refs": [],
        "evidence_ids": [],
    }]
    clean_details = [
        str(item).strip()
        for item in details
        if str(item).strip()
    ]
    if clean_details:
        blocks.append({
            "kind": "REASON",
            "text": "\n".join(clean_details),
            "fact_refs": [],
            "evidence_ids": [],
        })
    clean_limitations = [
        str(item).strip()
        for item in limitations
        if str(item).strip()
    ]
    for item in clean_limitations:
        blocks.append({
            "kind": "LIMITATION",
            "text": item,
            "fact_refs": [],
            "evidence_ids": [],
        })
    answer_parts = [
        summary,
        *clean_details,
        *clean_limitations,
    ]
    return {
        "status": status,
        "blocks": blocks,
        "answer": "\n".join(answer_parts),
        "candidate_refs": [
            ref for ref in candidate_refs if ref
        ],
        "fact_refs": [],
        "citations": [],
        "limitations": clean_limitations,
        "suggested_followups": [],
        "suggested_actions": [
            dict(item)
            for item in actions
            if isinstance(item, Mapping)
        ],
        "degraded": False,
        "degradation_reason": "",
    }


def _actions_for_disposition(
    row: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    codes = _string_list(row.get("reason_codes"))
    code = codes[0] if codes else ""
    label = _candidate_label(row)
    if code.startswith("PROFILE_"):
        return (
            _action(
                action_target="ADJUST_FILTERS",
                label="调整筛选条件",
                message_text="调整筛选条件：",
                target=row,
            ),
        )
    if code.startswith("SUBJECT_REQUIREMENT"):
        return (
            _action(
                action_target="VIEW_SUBJECT_REQUIREMENTS",
                label="查看选科要求",
                message_text=(
                    f"请说明{label}在当年招生计划中的选科要求"
                ),
                target=row,
            ),
        )
    if code == REASON_ELIGIBILITY_NOT_MET:
        return (
            _action(
                action_target="VIEW_ELIGIBILITY_REQUIREMENTS",
                label="查看资格要求",
                message_text=(
                    f"请说明{label}招生章程中的资格要求"
                ),
                target=row,
            ),
        )
    if code == REASON_ELIGIBILITY_INFO_REQUIRED:
        return (
            _action(
                action_target="SUPPLEMENT_ELIGIBILITY_INFO",
                label="补充信息",
                message_text="",
                target=row,
            ),
        )
    if code == REASON_NOT_SELECTED_BY_ALLOCATION:
        return (
            _action(
                action_target="ADJUST_PREFERENCES",
                label="调整偏好或风险偏好重新生成",
                message_text="我想调整偏好或风险偏好后重新生成方案",
                target=row,
            ),
        )
    return ()


def _open_qualification_action(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    return _action(
        action_target="OPEN_QUALIFICATION",
        label="查看该专业组资格核验",
        message_text="",
        target=row,
    )


def _action(
    *,
    action_target: str,
    label: str,
    message_text: str,
    target: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "kind": "HANDOFF_ELIGIBILITY_CHECK",
        "label": label,
        "message_text": message_text,
        "action_target": action_target,
        "target_university_code": str(
            target.get("university_code") or ""
        ).strip(),
        "target_university_name": str(
            target.get("university_name") or ""
        ).strip(),
        "target_major_group": str(
            target.get("major_group") or ""
        ).strip(),
        "target_school_id": str(
            target.get("school_id") or ""
        ).strip(),
    }


def _eligibility_identity(
    group: Mapping[str, Any],
) -> tuple[str, str]:
    raw_key = str(group.get("group_key") or "")
    university_code, separator, major_group = raw_key.partition("|")
    if not separator:
        return (university_code.strip(), "")
    return (
        university_code.strip(),
        normalize_major_group(major_group),
    )


def _qualification_reason_details(
    status: str,
    group: Mapping[str, Any],
) -> list[str]:
    if status == QUALIFICATION_STATUS_PASS:
        return []
    if status == QUALIFICATION_STATUS_PASS_PARTIAL:
        return ["部分专业不满足硬性资格要求"]
    if status == QUALIFICATION_STATUS_FAIL:
        details = _string_list(
            group.get("failure_details")
        )
        return details or [
            "按当前填写信息，不满足该专业组的硬性资格要求"
        ]
    if status == QUALIFICATION_STATUS_UNKNOWN:
        return ["仍有资格信息未填写或无法确认"]
    return ["缺少可用的规则或招生计划数据，无法核验"]


def _outside_plan_reason(scope: Mapping[str, Any]) -> str:
    province = str(scope.get("province") or "湖南").strip()
    year = str(scope.get("application_year") or "").strip()
    category = str(scope.get("category") or "").strip()
    batch = str(scope.get("batch") or "本科批").strip()
    prefix = "".join(part for part in (province, year) if part)
    suffix = "".join(part for part in (category, batch) if part)
    if prefix or suffix:
        return (
            f"当前 {prefix}{suffix} 招生计划中没有该专业组"
        )
    return "当前招生计划中没有该专业组"


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return list(dict.fromkeys(
        str(item).strip()
        for item in value
        if str(item).strip()
    ))


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
