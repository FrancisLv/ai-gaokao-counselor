"""候选资格事实的确定性补问规划。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

BACKFILL_ASK_KIND = "BACKFILL_ASK"
MAX_ELIGIBILITY_BACKFILL_ROUNDS = 6


@dataclass(frozen=True, slots=True)
class BackfillFieldSpec:
    value_type: str
    label: str
    options: tuple[tuple[str, str], ...] = ()
    minimum: int | None = None
    maximum: int | None = None


_SUBJECTS = (
    "语文",
    "数学",
    "英语",
    "物理",
    "历史",
    "化学",
    "生物",
    "思想政治",
    "地理",
    "外语",
)

BACKFILL_FIELD_SPECS: dict[str, BackfillFieldSpec] = {
    "aptitude.drawing_foundation": BackfillFieldSpec(
        "ENUM",
        "绘画基础",
        (
            ("CONFIRMED", "具备"),
            ("NOT_CONFIRMED", "不具备"),
        ),
    ),
    "physical_exam.color_vision": BackfillFieldSpec(
        "ENUM",
        "色觉",
        (
            ("NORMAL", "正常"),
            ("COLOR_WEAK", "色弱"),
            ("COLOR_BLIND", "色盲"),
        ),
    ),
    "physical_exam.color_discrimination": BackfillFieldSpec(
        "ENUM",
        "颜色识别能力",
        (("NORMAL", "可准确识别"), ("IMPAIRED", "有颜色识别障碍")),
    ),
    "physical_exam.height_cm": BackfillFieldSpec(
        "INT",
        "身高（厘米）",
        minimum=100,
        maximum=250,
    ),
    "physical_exam.uncorrected_vision_left_tenths": BackfillFieldSpec(
        "VISION",
        "左眼裸眼视力",
        minimum=30,
        maximum=60,
    ),
    "physical_exam.uncorrected_vision_right_tenths": BackfillFieldSpec(
        "VISION",
        "右眼裸眼视力",
        minimum=30,
        maximum=60,
    ),
    "physical_exam.corrected_vision_left_tenths": BackfillFieldSpec(
        "VISION",
        "左眼矫正视力",
        minimum=30,
        maximum=60,
    ),
    "physical_exam.corrected_vision_right_tenths": BackfillFieldSpec(
        "VISION",
        "右眼矫正视力",
        minimum=30,
        maximum=60,
    ),
    "physical_exam.hearing": BackfillFieldSpec(
        "ENUM",
        "两耳听力",
        (("NORMAL", "正常"), ("IMPAIRED", "有障碍")),
    ),
    "physical_exam.speech": BackfillFieldSpec(
        "ENUM",
        "口吃情况",
        (("NORMAL", "无口吃"), ("STUTTER", "有口吃")),
    ),
    "foreign_language": BackfillFieldSpec("STRING", "外语语种"),
    **{
        f"single_subject_scores.{subject}": BackfillFieldSpec(
            "INT",
            f"{subject}单科成绩",
            minimum=0,
            maximum=150,
        )
        for subject in _SUBJECTS
    },
}


def collect_missing_eligibility_fields(
    eligibility: Any,
) -> tuple[tuple[str, ...], int]:
    """从算法结果提取可补问字段及受影响专业组数。"""
    fields: set[str] = set()
    affected_groups: set[str] = set()
    for group in eligibility.groups:
        group_affected = False
        for major in group.majors:
            missing = tuple(
                str(field)
                for field in major.missing_fields
                if str(field).strip()
            )
            if not missing:
                continue
            fields.update(missing)
            group_affected = True
        if group_affected:
            affected_groups.add(str(group.group_key))
    return tuple(sorted(fields)), len(affected_groups)


def build_backfill_prompt(
    *,
    missing_fields: Iterable[str],
    profile_fields: dict[str, dict[str, Any]],
    ask_round: int,
    affected_group_count: int,
) -> dict[str, Any] | None:
    """只请求尚未明确拒绝或标记未知的可建模字段。"""
    if ask_round >= MAX_ELIGIBILITY_BACKFILL_ROUNDS:
        return None
    requested = []
    for field_key in sorted(set(missing_fields)):
        if field_key not in BACKFILL_FIELD_SPECS:
            continue
        current = profile_fields.get(field_key) or {}
        if current.get("state") in {"UNKNOWN", "DECLINED"}:
            continue
        requested.append(field_key)
    if not requested:
        return None
    return {
        "fields": {
            field_key: {
                "state": "UNKNOWN",
                "source": "ELIGIBILITY_RULE",
                "value": None,
            }
            for field_key in requested
        },
        "findings": [
            {
                "code": "ELIGIBILITY_REQUIRED_FACTS",
                "field_keys": requested,
                "blocking": True,
                "message_key": "profile.backfill.eligibility",
            }
        ],
        "affected_group_count": max(0, int(affected_group_count)),
        "backfill_round": ask_round + 1,
    }
