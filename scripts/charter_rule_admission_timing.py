"""Deterministic separation of admission-stage rules from post-admission notices."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from charter_rule_v1_scope import named_scope_tokens


ADMISSION_TIMING_POLICY_VERSION = "admission-timing-v1"
POST_ADMISSION_LANGUAGE_ADVISORY_DISPOSITION_SOURCE = (
    "DETERMINISTIC_POST_ADMISSION_LANGUAGE_ADVISORY_V1"
)

_ADMISSION_STAGE_RE = re.compile(
    r"报考|招收|招录|投档|进档|退档|不予录取|不能录取|"
    r"不得录取|不得报考|限招|只招|仅招|限报|录取资格|录取条件"
)
_POST_ADMISSION_PHASE_RE = re.compile(
    r"大?类专业?分流时|专业分流时|入学后|入校后|在校期间|转专业时"
)
_LANGUAGE_NOTICE_RE = re.compile(
    r"语种须为英语|外语?语种(?:须|必须|仅限)为?英语|"
    r"仅限英语|限英语|英语授课|英文教材|"
    r"公共(?:基础)?外语|双语教学|全英文"
)
_SCHOOL_WIDE_LANGUAGE_RE = re.compile(
    r"(?:学校|全校)[^，。；]{0,24}(?:公共(?:基础)?外语|大学外语)"
)
_ALL_MAJORS_PUBLIC_COURSE_LANGUAGE_NOTICE_RE = re.compile(
    r"(?:只|仅|均)?开设[^，,。；;]{0,8}(?:英语|外语)公共课|"
    r"(?:大学|公共|基础)?外语(?:公共)?课|"
    r"(?:英语|外语)教学"
)
_ALL_MAJORS_SCOPE_RE = re.compile(
    r"(?:我校|学校|全校)?各专业(?:[（(]类[）)])?|"
    r"(?:新生|考生)?入学后"
)


@dataclass(frozen=True)
class PostAdmissionLanguageNotice:
    scope_basis: str
    major_names: tuple[str, ...]
    condition_text: str
    reason: str


def detect_post_admission_language_notice(
    text: Any,
    *,
    include_all_majors_public_course: bool = False,
) -> PostAdmissionLanguageNotice | None:
    normalized = unicodedata.normalize(
        "NFKC",
        str(text or ""),
    ).strip()
    if not normalized:
        return None
    if _ADMISSION_STAGE_RE.search(normalized):
        return None
    language_notice = bool(_LANGUAGE_NOTICE_RE.search(normalized))
    if include_all_majors_public_course:
        language_notice = language_notice or bool(
            _ALL_MAJORS_PUBLIC_COURSE_LANGUAGE_NOTICE_RE.search(
                normalized
            )
        )
    if not language_notice:
        return None
    school_wide = bool(_SCHOOL_WIDE_LANGUAGE_RE.search(normalized))
    if include_all_majors_public_course:
        school_wide = school_wide or bool(
            _ALL_MAJORS_SCOPE_RE.search(normalized)
        )
    if school_wide:
        return PostAdmissionLanguageNotice(
            scope_basis="ALL_MAJORS_EXPLICIT",
            major_names=(),
            condition_text=normalized,
            reason="校内公共基础外语教学安排",
        )
    if not _POST_ADMISSION_PHASE_RE.search(normalized):
        return None
    major_names = named_scope_tokens(normalized)
    if not major_names:
        return None
    return PostAdmissionLanguageNotice(
        scope_basis="NAMED_MAJORS",
        major_names=major_names,
        condition_text=normalized,
        reason="录取后专业分流语种要求",
    )
