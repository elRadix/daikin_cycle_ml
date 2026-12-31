"""Comparison-only daily energy shortfall reserve research (#1996, #1519)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, TypeGuard, cast

from .dhw_comfort import BUFFER_KWH

MIN_DAYS = 21
PERCENTILE = .9
MAX_RESEARCH_KWH = 1000.  # reject corrupted/unbounded inputs, never clamp an equipment setting
KEY = "risk_shadow_kwh"


def finite(value: Any) -> TypeGuard[int | float]:
    """Reject nonnumeric, boolean, nonfinite and unrepresentable values."""
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def energy(value: Any) -> TypeGuard[int | float]:
    return bool(finite(value) and 0 <= value <= MAX_RESEARCH_KWH)


def cutoff_valid(row: Mapping[str, Any]) -> bool:
    cutoff, issued = row.get("observation_cutoff"), row.get("issued")
    return bool(finite(cutoff) and finite(issued) and cutoff <= issued)


def paired(row: Mapping[str, Any]) -> bool:
    """The signed shortage must refer to the identical official incumbent."""
    if row.get("status") != "scored" or row.get("pair_status") != "scored" or not cutoff_valid(row):
        return False
    score = row["pair_scores"]["incumbent"]
    return bool(list(score) == list(row["score"]) and finite(score[3]) and abs(score[3]) <= MAX_RESEARCH_KWH)


def eligible(row: Mapping[str, Any], generation: int, source_since: float | None) -> bool:
    cutoff = row.get("observation_cutoff")
    return bool(row["generation"] == generation and paired(row)
                and (source_since is None or cast(float, cutoff) >= source_since))


def valid(row: Mapping[str, Any]) -> bool:
    """Only a bounded pre-horizon pair or its valid scored outcome qualifies."""
    proposed, incumbent = row.get(KEY), row.get("reserve_kwh")
    return bool(energy(proposed) and energy(incumbent) and proposed >= max(BUFFER_KWH, incumbent)
                and cutoff_valid(row) and (row["status"] in ("draft", "pending") and "pair_forecasts" in row
                    and row["pair_forecasts"]["incumbent"] == row["forecast"] or paired(row)))


def candidate(rows: Sequence[Mapping[str, Any]], generation: int, incumbent: Any,
              source_since: float | None = None) -> float | None:
    """Fit only already mature paired evidence, with the original reserve as floor."""
    if not energy(incumbent):
        return None
    errors = sorted(max(0., float(row["pair_scores"]["incumbent"][3])) for row in rows
                    if eligible(row, generation, source_since))
    if len(errors) < MIN_DAYS:
        return None
    return max(BUFFER_KWH, float(incumbent), errors[math.ceil(PERCENTILE * len(errors)) - 1])


def summarize(rows: Sequence[Mapping[str, Any]], generation: int, source_since: float | None) -> dict[str, Any]:
    """Aggregate only frozen pre-horizon candidates on the same mature outcomes."""
    qualified = [row for row in rows if eligible(row, generation, source_since)]
    tested = [row for row in qualified if valid(row)]
    return {"mode": "comparison_only", "basis": "prospective_reconciled_daily_energy_shortfall",
            "historical_paired_days": len(qualified), "minimum_training_days": MIN_DAYS,
            "percentile": PERCENTILE, "evaluated_days": len(tested),
            "incumbent_shortfall_days": sum(row["pair_scores"]["incumbent"][3] > row["reserve_kwh"] for row in tested),
            "candidate_shortfall_days": sum(row["pair_scores"]["incumbent"][3] > row[KEY] for row in tested),
            "mean_extra_reserve_kwh": round(sum(row[KEY] - row["reserve_kwh"] for row in tested) / len(tested), 3) if tested else None}
