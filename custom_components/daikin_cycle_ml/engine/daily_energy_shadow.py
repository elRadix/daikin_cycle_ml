"""Offline-only, frozen weather-normalized heating electricity drift (#831)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Any

from . import day_expect as de
from . import heat_loss as hl

MIN_CALIBRATION_DAYS = 10
MIN_EXPECTED_KWH = 2.0
MIN_SHIFT = 0.18
MIN_EXCESS_KWH = 1.5
PERSIST_DAYS = 3
MAX_EVAL_DAYS = 90


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


@dataclass(frozen=True)
class Day:
    date: str
    seconds: float
    modes: Mapping[str, Mapping[str, Any]]
    cofire: bool = False


def measurements(day: Day) -> tuple[dict[str, float] | None, str | None]:
    """Accept only finalized space-heating days with directly supported load."""
    all_row, heating = day.modes.get("all") or {}, day.modes.get("heating") or {}
    if day.cofire or any("boiler_heat_unattributed" in (r.get("checks") or ()) for r in day.modes.values()):
        return None, "combined_heat"
    if not all_row.get("finalised") or not heating.get("finalised"):
        return None, "missing_or_unfinalized"
    if not de.valid_row(heating):
        return None, "heating_checks"
    data = all_row.get("data") or {}
    heat_data = heating.get("data") or {}
    cooling = (day.modes.get("cooling") or {}).get("data") or {}
    if (_num(cooling.get("el_kwh")) or 0) >= de.MIN_COOLING_KWH or (_num(cooling.get("runtime_s")) or 0) > 0:
        return None, "mixed_mode"
    if day.seconds <= 0 or _num(data.get("day_len_s")) != day.seconds:
        return None, "ambiguous_day_bounds"
    measured = _num(heat_data.get("el_kwh"))
    if measured is None or measured <= 0:
        return None, "no_heating_electricity"
    if data.get("building_reconstructed") or (_num(data.get("indoor_s")) or 0) < hl.MIN_TEMP_COVERAGE * day.seconds:
        return None, "incomplete_measurement"
    minimum_s = hl.MIN_TEMP_COVERAGE * day.seconds
    configured_outdoor = _num(data.get("outdoor_building_mean")) is not None and (
        _num(data.get("outdoor_building_s")) or 0) >= minimum_s
    reference_outdoor = _num(data.get("outdoor_mean")) is not None and (
        _num(data.get("outdoor_reference_s")) or 0) >= minimum_s
    if not (configured_outdoor or reference_outdoor):
        return None, "incomplete_measurement"
    point, why = hl.day_point(de.fit_row(day.date, data, day.modes))
    return ({**point, "measured": measured}, None) if point is not None else (None, why)


def _supported_cop(cop: Mapping[str, Mapping[str, float]], outdoor: float) -> float | None:
    # No flat extension beyond the actual meter-backed band centres, and
    # no interpolation across an unobserved (more than one band) gap.
    centres = sorted(float(k) + de.BAND_K / 2 for k in cop)
    if len(centres) < 2:
        return None
    for lo, hi in zip(centres, centres[1:], strict=False):
        if lo <= outdoor <= hi and hi - lo <= de.BAND_K:
            return de.cop_at(cop, outdoor)
    return None


def residual(day: Day, fit: Mapping[str, Any], cop: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    point, reason = measurements(day)
    if point is None:
        return {"day": day.date, "reason": reason}
    support = fit.get("t_out_range")
    outdoor = point["t_out"]
    if not fit.get("published"):
        return {"day": day.date, "reason": "no_frozen_heat_model"}
    if not support or not support[0] <= outdoor <= support[1]:
        return {"day": day.date, "reason": "outside_weather_support"}
    expected_cop = _supported_cop(cop, outdoor)
    if not expected_cop:
        return {"day": day.date, "reason": "outside_cop_support"}
    if fit.get("solar_w") is not None and not point["sun_known"]:
        return {"day": day.date, "reason": "sun_missing"}
    heat = de.need_kwh(fit, point["t_in"], outdoor, point["sun"] * day.seconds / 3600, day.seconds)
    expected = heat / expected_cop if heat is not None else 0
    if expected < MIN_EXPECTED_KWH:
        return {"day": day.date, "reason": "low_expected_energy"}
    return {"day": day.date, "reason": None, "observed_kwh": point["measured"], "expected_kwh": expected,
            "residual": (point["measured"] - expected) / expected}


def judge(calibration: Sequence[Mapping[str, Any]], evaluation: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Detect same-sign residual runs; count only consecutive covered dates.

    A candidate means persistent model deviation, not an independently
    confirmed fault. The residual reference never learns evaluation days.
    """
    prior = [x for r in calibration if r.get("reason") is None and (x := _num(r.get("residual"))) is not None]
    result: dict[str, Any] = {"calibration_days": len(prior), "minimum_calibration_days": MIN_CALIBRATION_DAYS,
                              "basis": "frozen_space_heating", "rows": []}
    if len(prior) < MIN_CALIBRATION_DAYS:
        return {**result, "reason": "not_enough_calibration", "rows": [
            {**r, "status": "unscored", "streak": 0} for r in evaluation]}
    center = median(prior)
    threshold = max(MIN_SHIFT, 3 * 1.4826 * median(abs(x - center) for x in prior))
    previous: date | None = None
    direction = streak = 0
    rows = []
    for r in evaluation:
        d = date.fromisoformat(r["day"])
        if previous is None or d != previous + timedelta(days=1):
            direction = streak = 0
        previous = d
        delta = _num(r.get("residual")) if not r.get("reason") else None
        sign = 0
        if delta is not None:
            diff = delta - center
            if abs(diff) >= threshold and abs(diff * r["expected_kwh"]) >= MIN_EXCESS_KWH:
                sign = 1 if diff > 0 else -1
        streak = streak + 1 if sign and direction == sign else int(bool(sign))
        direction = sign
        rows.append({**r, "status": ("unscored" if delta is None else "normal" if not sign
                                     else "candidate" if streak >= PERSIST_DAYS else "watch"),
                     "direction": "high" if sign > 0 else "low" if sign < 0 else None, "streak": streak})
    return {**result, "reason": None, "reference_residual": center, "threshold": threshold, "rows": rows}
