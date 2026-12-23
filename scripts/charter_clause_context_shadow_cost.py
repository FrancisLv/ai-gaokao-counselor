"""Token-ledger cost estimation for complete-clause shadow batches."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def estimate_prefilter_baseline_cost(
    *,
    call_rows: Sequence[Mapping[str, Any]],
    price_rows: Sequence[Mapping[str, Any]],
    prefilter_observation_rows: Sequence[Mapping[str, Any]],
) -> tuple[int | None, str, str]:
    """Estimate the no-prefilter main-model baseline from observed tokens."""
    observations = list(prefilter_observation_rows)
    if not observations:
        return None, "UNAVAILABLE", "PREFILTER_OBSERVATIONS_MISSING"

    safe_skip_count = 0
    for row in observations:
        route = str(row.get("effective_route") or "").strip().upper()
        if route == "SAFE_SKIP":
            safe_skip_count += 1
        elif route != "EXTRACT":
            if row.get("safe_skip_eligible") is not True:
                return None, "UNAVAILABLE", "PREFILTER_ROUTE_MISSING"
            safe_skip_count += 1

    stage_count = len(observations)
    main_processed_count = stage_count - safe_skip_count
    if main_processed_count <= 0:
        return None, "UNAVAILABLE", "NO_MAIN_MODEL_PROCESSED_UNITS"

    main_rows = [
        row
        for row in call_rows
        if str(row.get("role") or "") == "rule_extract"
    ]
    if not main_rows:
        return None, "UNAVAILABLE", "MAIN_CALL_LEDGER_MISSING"
    if any(
        int(row.get("missing_token_count") or 0) > 0
        for row in main_rows
    ):
        return None, "UNAVAILABLE", "MAIN_TOKEN_USAGE_MISSING"

    exact_prices: dict[
        tuple[str, str, str], tuple[int, int]
    ] = {}
    model_prices: dict[tuple[str, str], set[tuple[int, int]]] = {}
    for row in price_rows:
        role = str(row.get("role") or "")
        model_id = str(row.get("model_id") or "")
        price_table_version = str(
            row.get("price_table_version") or ""
        )
        input_price = int(
            row.get("input_micro_usd_per_million_tokens") or 0
        )
        output_price = int(
            row.get("output_micro_usd_per_million_tokens") or 0
        )
        if not role or not model_id or input_price < 0 or output_price < 0:
            continue
        price = (input_price, output_price)
        if price_table_version:
            exact_prices[(role, model_id, price_table_version)] = price
        model_prices.setdefault((role, model_id), set()).add(price)

    weighted_usage = 0
    total_tokens = 0
    for row in main_rows:
        model_id = str(row.get("model_id") or "")
        price_table_version = str(
            row.get("price_table_version") or ""
        )
        price = (
            exact_prices.get(
                ("rule_extract", model_id, price_table_version)
            )
            if price_table_version
            else None
        )
        if price is None:
            candidates = model_prices.get(
                ("rule_extract", model_id),
                set(),
            )
            if len(candidates) != 1:
                return None, "UNAVAILABLE", "PRICE_TABLE_MISSING"
            price = next(iter(candidates))
        input_tokens = int(row.get("input_tokens") or 0)
        output_tokens = int(row.get("output_tokens") or 0)
        total_tokens += input_tokens + output_tokens
        weighted_usage += (
            input_tokens * price[0] + output_tokens * price[1]
        )
    if total_tokens <= 0:
        return None, "UNAVAILABLE", "MAIN_TOKEN_USAGE_MISSING"

    denominator = main_processed_count * 1_000_000
    numerator = weighted_usage * stage_count
    estimated = (numerator + denominator - 1) // denominator
    return estimated, "AVAILABLE", ""
