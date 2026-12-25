"""面向用户的整数百分比格式。"""
from __future__ import annotations

import math


def round_whole_percent(value: float) -> int:
    """按前端 Math.round 的正数语义四舍五入为整数百分点。"""
    return int(math.floor(value * 100.0 + 0.5))


def format_whole_percent(value: float) -> str:
    return f"{round_whole_percent(value)}%"
