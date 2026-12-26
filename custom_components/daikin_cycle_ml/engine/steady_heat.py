"""Display-only steady space-heat demand, independent of thermal storage/controls."""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import day_expect as de
from . import day_plan as dp


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    return float(value) if math.isfinite(value) else None


def _measured_cop(bands: Mapping[str, Any], outside: float) -> float | None:
    """Use the measured band itself, never a COP extrapolation."""
    start = math.floor(outside / de.BAND_K) * de.BAND_K
    row = bands.get(str(int(start))) or {}
    cop = number(row.get("cop"))
    return cop if cop is not None and 1 <= cop <= 8 else None


def estimate(view: Mapping[str, Any], house: Mapping[str, Any], bands: Mapping[str, Any],
             prices: Sequence[tuple[float, float | None]], now: float,
             forecast_window: Callable[[float, float], float | None]) -> dict[str, Any] | None:
    """Estimate maintaining the current target; never claim recovery or savings.

    Use a published measured heat-loss fit, internal gains, complete weather
    windows, measured COP and independently verified tariffs. Solar and thermal
    inertia are not modeled: this is not a compressor schedule or comfort proof.
    """
    fit = house.get("fit") or {}
    ua, gains = number(fit.get("ua_w_k")), number(fit.get("gains_w"))
    target, actual = number(house.get("target_c")), number(house.get("room_c"))
    end = number(view.get("end"))
    if (view.get("house") is not None or not fit.get("published") or ua is None or ua <= 0
            or gains is None or target is None or actual is None or not 5 <= target <= 35
            or abs(actual - target) > 2 or end is None or end <= now):
        return None
    proof = view.get("price_evidence") or {}
    verified = set(proof.get("verified_price_ts") or [])
    heat, electric, cost = 0.0, 0.0, 0.0
    electric_ok, cost_ok = True, True
    cursor = now
    for row in view.get("price") or []:
        ts = float(row["ts"])
        start, stop = max(ts, now), min(ts + dp.H, end)
        if stop <= start:
            continue
        if start != cursor:
            break
        outside = number(forecast_window(start, stop))
        if outside is None or not -60 <= outside <= 60:
            break
        seconds = stop - start
        need = max(0.0, ua * (target - outside) - gains) * seconds / 3.6e6
        heat += need
        cursor = stop
        if need == 0:
            continue
        cop = _measured_cop(bands, outside)
        if cop is None:
            electric_ok = cost_ok = False
            continue
        el = need / cop
        electric += el
        rate = number(dp.step_mean(prices, start, stop, complete=True))
        if proof.get("status") != "confirmed" or ts not in verified or rate is None:
            cost_ok = False
        else:
            cost += el * rate
    if cursor <= now:
        return None
    return {"basis": "steady_heat_advice_only", "heat_kwh": round(heat, 2),
            "heating_el_kwh": round(electric, 2) if electric_ok else None,
            "cop": round(heat / electric, 2) if electric_ok and electric > 0 else None,
            "heating_cost": round(cost, 3) if cost_ok and electric_ok and proof.get("status") == "confirmed" else None,
            "hours": (cursor - now) / dp.H, "start": now, "end": cursor, "complete": cursor == end,
            "representative_room_c": target, "heat_loss_w_k": ua, "solar_gains_included": False}


def prospective_score(days: Mapping[str, Mapping[str, Any]], logs: Mapping[str, Any],
                      tz: dt.tzinfo) -> dict[str, Any]:
    """Score only finalised, energy-validated days with a prior-day log.

    Keep prospective weather forecasts separate from retrospective persistence
    and today's changing plan. Heat is space heating; electricity is the total
    covered by the existing forecast qualification (including hot water).
    """
    heat: list[tuple[float, float]] = []
    electric: list[tuple[float, float]] = []
    for key, modes in days.items():
        all_row, heating = modes.get("all") or {}, modes.get("heating") or {}
        expect = (all_row.get("data") or {}).get("expect") or {}
        log = logs.get(key) or {}
        date = dt.date.fromisoformat(key)
        made = number(log.get("made_ts"))
        before, end = dp.day_bounds(date - dt.timedelta(days=1), tz)
        if (not all_row.get("finalised") or not heating.get("finalised") or not de.valid_row(heating)
                or not de.valid_row(all_row) or made is None or not before <= made < end
                or expect.get("forecast_source") != "weather" or number(expect.get("forecast_error_pct")) is None):
            continue
        actual_heat = number((heating.get("data") or {}).get("th_kwh"))
        actual_el = number((all_row.get("data") or {}).get("el_kwh"))
        for pairs, pred_key, act_key, raw_key, measured in (
                (heat, "forecast_heat_kwh", "heat_kwh", "heat_kwh", actual_heat),
                (electric, "forecast_el_kwh", "el_kwh", "el_kwh", actual_el)):
            predicted, actual, raw = number(expect.get(pred_key)), number(expect.get(act_key)), number(log.get(raw_key))
            if (predicted is not None and actual is not None and raw is not None and measured is not None
                    and predicted == round(raw, 2) and actual == round(measured, 2) and min(actual, predicted) >= 0):
                pairs.append((predicted, actual))
    def score(pairs: list[tuple[float, float]], basis: str) -> dict[str, Any]:
        count = len(pairs)
        errors = [actual - predicted for predicted, actual in pairs]
        return {"basis": basis, "days": count,
                "predicted_kwh": round(sum(p for p, _ in pairs), 2) if count else None,
                "actual_kwh": round(sum(a for _, a in pairs), 2) if count else None,
                "mae_kwh": round(sum(map(abs, errors)) / count, 3) if count else None,
                "bias_kwh": round(sum(errors) / count, 3) if count else None}
    return {"heat": score(heat, "recorded_day_ahead_space_heat"),
            "electricity": score(electric, "recorded_day_ahead_total_electricity")}
