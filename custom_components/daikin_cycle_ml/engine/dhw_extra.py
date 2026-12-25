"""One-off hot water preview; these estimates never authorize equipment writes."""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import dhw_comfort as comfort
from . import dhw_stock
from . import dhw_tank as tank

HOUR = 3600.0
STEP = 900
RUN_S = HOUR  # Planning allowance, not a promise of completion.
MAX_WAIT_S = 6 * HOUR
EXTRA_RESERVE_KWH = 1.0
SOLAR_MARGIN = 1.2
COLD_C = 10.0       # the tank never gets colder than the water that comes in
MIN_GAIN_K = comfort.MIN_GAIN_K


def preview(*, now: float, tank_c: float, litres: float, loss_kph: float, max_c: float,
            draws: Sequence[tuple[float, float]], native_ts: float | None,
            cop_at: Callable[[float], float | None], spare_kw: Mapping[float, float],
            deadline: float | None = None, look_ahead: bool = False,
            stock: dhw_stock.Stock | None = None, upper_c: float | None = None) -> dict[str, Any]:
    """Compare equal useful heat without extrapolating stale forecasts.

    ``look_ahead`` (display only) offers the first reheat that helps after the
    expected use, when one before it cannot: a full tank takes no more heat.
    A tank with room for heat gets a time before it runs short, also with a
    small use within the hour."""
    # A tap asks for a small additional reserve over the modeled routine.
    # Honor the earliest known draw or a bounded six-hour default.
    ready = min(now + MAX_WAIT_S, min((ts for ts, _ in draws), default=math.inf),
                deadline if deadline is not None else math.inf)
    cop_options: list[tuple[float, float, float, float]] = []
    solar_options: list[tuple[float, float, float, float]] = []
    fallback: tuple[float, float] | None = None
    cap = tank.kwh(1.0, litres)
    stock = stock or dhw_stock.Stock(litres)
    # Cover all expected draws until the next regular reheat (or the preview
    # horizon if no verified schedule), not just the first shower.
    through = native_ts if native_ts is not None else ready
    needed = comfort.BUFFER_KWH + EXTRA_RESERVE_KWH + sum(kwh for ts, kwh in draws if ts <= through)
    required = stock.target_c(needed)
    if stock.usable(tank_c, upper_c) >= needed + loss_kph * stock.per_k * (through - now) / HOUR:
        return {"state": "satisfied", "reason": "enough_reserve", "ready_by_ts": ready}
    if native_ts is not None and native_ts <= ready:
        # The native plan wins; re-preview after its measured result instead
        # of assuming a second run is useful or that the first will finish.
        return {"state": "unavailable", "reason": "native_reheat", "ready_by_ts": ready}
    later = (after_use(now=now, tank_c=tank_c, litres=litres, loss_kph=loss_kph, max_c=max_c, draws=draws,
                       native_ts=native_ts, cop_at=cop_at, stock=stock, upper_c=upper_c)
             if look_ahead and max_c - tank_c < MIN_GAIN_K else None)
    if look_ahead and ready - now < RUN_S and max_c - tank_c >= MIN_GAIN_K:
        horizon = min(now + MAX_WAIT_S, math.inf if native_ts is None else native_ts)
        if horizon - now < RUN_S:
            return {"state": "unavailable", "reason": "native_reheat", "ready_by_ts": horizon}
        short = comfort.runs_short(now, stock.usable(tank_c, upper_c) - comfort.BUFFER_KWH,
                                   loss_kph * cap / HOUR, draws, horizon)
        # Short within the hour: the best start is now.
        ready = max(now + RUN_S, min(horizon, short[0] if short else horizon))
        if native_ts is None:
            # No regular run to rely on: also cover the use up to the later moment.
            through = ready
            needed = comfort.BUFFER_KWH + EXTRA_RESERVE_KWH + sum(kwh for ts, kwh in draws if ts <= through)
            required = stock.target_c(needed)
    if ready - now < RUN_S:
        return later or {"state": "unavailable", "reason": "need_soon", "ready_by_ts": ready}
    # #1548: one reheat cannot always cover the whole need. Offer the best time
    # up to the tank setting and mark it, unless that adds hardly any heat.
    partial = required + loss_kph * (through - ready) / HOUR > max_c
    if partial and max_c - tank_c < MIN_GAIN_K:
        return later or {"state": "unavailable", "reason": "tank_full" if look_ahead else "target_limit", "ready_by_ts": ready}
    starts = [now, *range(math.floor(now / STEP) * STEP + STEP, math.floor(ready - RUN_S) + 1, STEP)]
    for start in starts:
        end = start + RUN_S
        # Account for the entire standing-loss period from the start. Round
        # up rather than advertising less than the estimate needs.
        target = math.ceil((required + loss_kph * (through - start) / HOUR) * 10) / 10
        if partial:
            target = max_c
        elif target > max_c:
            continue
        if fallback is None:
            fallback = start, target
        cop = cop_at(start + RUN_S / 2)
        if cop is None or not 1 <= cop <= 8:
            continue
        # The bottom is colder than the sensor: the learned share knows what is missing.
        missing = stock.missing(tank_c, target)
        heat = ((cap * max(0.0, target - tank_c) if missing is None else missing)
                + cap * loss_kph * (start - now) / HOUR
                + sum(kwh for ts, kwh in draws if ts < start))
        electrical = heat / cop
        choice = electrical, start, target, cop
        cop_options.append(choice)
        # Compare full coverage, not just the hour containing the start.
        # Row values are average spare power, not a guarantee of sunlight.
        bucket = max((ts for ts in spare_kw if ts <= start), default=-math.inf)
        if (bucket + HOUR > start and spare_kw[bucket] >= SOLAR_MARGIN * electrical
                and (bucket + HOUR >= end or spare_kw.get(bucket + HOUR, 0) >= SOLAR_MARGIN * electrical)):
            solar_options.append(choice)
    if solar_options or cop_options:
        energy, start, target, cop = min(solar_options or cop_options)
        return {"state": "preview", "reason": "solar" if solar_options else "cop",
                "start_ts": start, "ready_by_ts": ready, "target_c": target,
                "estimated_kwh": round(energy, 2), "cop": round(cop, 2), "partial": partial}
    if fallback is not None:
        start, target = fallback
        return {"state": "preview", "reason": "first_safe", "start_ts": start,
                "ready_by_ts": ready, "target_c": target, "partial": partial}
    return {"state": "unavailable", "reason": "target_limit", "ready_by_ts": ready}


def after_use(*, now: float, tank_c: float, litres: float, loss_kph: float, max_c: float,
              draws: Sequence[tuple[float, float]], native_ts: float | None,
              cop_at: Callable[[float], float | None], stock: dhw_stock.Stock | None = None,
              upper_c: float | None = None) -> dict[str, Any] | None:
    """The reheat once the use that empties the tank is over, same moment as the comfort plan."""
    if native_ts is None:
        return None
    cap = tank.kwh(1.0, litres)
    stock = stock or dhw_stock.Stock(litres)
    short = comfort.runs_short(now, stock.usable(tank_c, upper_c) - comfort.BUFFER_KWH,
                               loss_kph * cap / HOUR, draws, native_ts)
    if short is None or short[1] <= now or short[1] + RUN_S > native_ts:
        return None
    start = short[1]
    used = sum(kwh for ts, kwh in draws if ts < start)
    left = tank_c - used / cap - loss_kph * (start - now) / HOUR
    if max_c - left < MIN_GAIN_K:
        return None
    rest = sum(kwh for ts, kwh in draws if ts >= start)
    needed = (stock.target_c(comfort.BUFFER_KWH + rest)
              + loss_kph * (native_ts - start) / HOUR)
    out: dict[str, Any] = {"state": "preview", "reason": "after_use", "start_ts": start,
                           "ready_by_ts": start + RUN_S, "target_c": max_c, "partial": needed > max_c}
    cop = cop_at(start + RUN_S / 2)
    if cop is not None and 1 <= cop <= 8:
        out.update(estimated_kwh=round(cap * (max_c - max(left, COLD_C)) / cop, 2), cop=round(cop, 2))
    return out


def surplus(solar: Mapping[str, Any], now: float, *, battery_configured: bool,
            pending_start: float | None = None) -> dict[float, float]:
    """Use only the PV planner's fresh, corrected house/battery residual."""
    ts = comfort._num(solar.get("ts"))
    plan = solar.get("plan") or {}
    if (ts is None or not 0 <= now - ts <= HOUR or solar.get("bias_used") is not True
            or plan.get("base_src") != "learned"):
        return {}
    if battery_configured and (solar.get("soc") is None or not (solar.get("battery") or {}).get("capacity_kwh")
                               or plan.get("battery_short_kwh") != 0):
        return {}
    out = {}
    for row in plan.get("rows") or ():
        h, spare = comfort._num(row.get("ts")), comfort._num(row.get("spare"))
        # PV plan writes partial-current-hour kWh, not full-hour kW.
        # Do not expand an unverified partial value into the full hour.
        if h is None or spare is None or h < ts:
            continue
        if h >= now:
            out[h] = max(0.0, spare)
        elif h == pending_start and now - h <= 120:
            # Only a previously quoted full hour may cross the dispatch boundary.
            # Discount elapsed production rather than scaling a partial quote up.
            out[h] = max(0.0, spare) * (1 - (now - h) / HOUR)
    return out
