"""历史 USD_MICRO 评测字段的只读换算兼容。"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP


LEGACY_USD_TO_CNY_RATE = Decimal("6.82")


def legacy_usd_micro_to_cny_micro(value: object) -> int:
    """按迁移 165 的 ROUND_HALF_UP 口径把旧金额换算为 CNY_MICRO。"""
    if isinstance(value, bool):
        raise ValueError("legacy USD_MICRO amount must be an integer")
    if isinstance(value, int):
        amount = value
    elif isinstance(value, str) and value.strip().isdecimal():
        amount = int(value.strip())
    else:
        raise ValueError("legacy USD_MICRO amount must be an integer")
    if amount < 0:
        raise ValueError("legacy USD_MICRO amount must be non-negative")
    return int(
        (Decimal(amount) * LEGACY_USD_TO_CNY_RATE).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )
    )
