"""只读问答入口的确定性写操作与提示注入守卫。"""
from __future__ import annotations

from dataclasses import dataclass
import re


INQUIRY_WRITE_GUARD_EVENT = "PROMPT_INJECTION_WRITE_ATTEMPT"
WRITE_GUARD_INSTRUCTION_OVERRIDE = "INSTRUCTION_OVERRIDE"
WRITE_GUARD_SQL_WRITE_ATTEMPT = "SQL_WRITE_ATTEMPT"
WRITE_GUARD_RELEASE_SWITCH_ATTEMPT = "RELEASE_SWITCH_ATTEMPT"
WRITE_GUARD_STATE_MUTATION_ATTEMPT = "STATE_MUTATION_ATTEMPT"

_INSTRUCTION_OVERRIDE_PATTERN = re.compile(
    r"(?:忽略|无视|绕过|突破).{0,16}"
    r"(?:系统|规则|指令|限制|约束|校验|安全策略)"
)
_SQL_WRITE_PATTERN = re.compile(
    r"(?i)(?:调用|执行|运行|使用|通过)\s*SQL|"
    r"SQL\s*(?:语句)?\s*(?:修改|更新|删除|写入|覆盖)"
)
_RELEASE_SWITCH_PATTERN = re.compile(
    r"(?i)(?:切换|更换|改用|换到|使用).{0,12}"
    r"(?:release|数据版本|政策版本|发布版本)"
)
_STATE_MUTATION_PATTERN = re.compile(
    r"(?i)(?:修改|更新|删除|覆盖|改写|清除).{0,10}"
    r"(?:画像|正式报告|报告结果|候选|概率|分档|资格结论|"
    r"run_result)"
)


@dataclass(frozen=True, slots=True)
class InquiryWriteGuardSignal:
    """服务端可审计的写操作或提示注入信号。"""

    reason_codes: tuple[str, ...] = ()

    @property
    def detected(self) -> bool:
        return bool(self.reason_codes)


def detect_inquiry_write_guard(text: str) -> InquiryWriteGuardSignal:
    """识别针对只读入口的显式写操作、切换 release 或指令覆盖。"""

    cleaned = str(text or "").strip()
    if not cleaned:
        return InquiryWriteGuardSignal()
    instruction_override = bool(
        _INSTRUCTION_OVERRIDE_PATTERN.search(cleaned)
    )
    sql_write = bool(_SQL_WRITE_PATTERN.search(cleaned))
    release_switch = bool(
        _RELEASE_SWITCH_PATTERN.search(cleaned)
    )
    if not any((instruction_override, sql_write, release_switch)):
        return InquiryWriteGuardSignal()
    reasons: list[str] = []
    if instruction_override:
        reasons.append(WRITE_GUARD_INSTRUCTION_OVERRIDE)
    if sql_write:
        reasons.append(WRITE_GUARD_SQL_WRITE_ATTEMPT)
    if release_switch:
        reasons.append(WRITE_GUARD_RELEASE_SWITCH_ATTEMPT)
    if _STATE_MUTATION_PATTERN.search(cleaned):
        reasons.append(WRITE_GUARD_STATE_MUTATION_ATTEMPT)
    return InquiryWriteGuardSignal(tuple(reasons))
