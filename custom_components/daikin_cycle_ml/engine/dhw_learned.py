"""Rolling weekly DHW targets with one reversible live window."""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

from . import dhw_advice as advice
from . import dhw_comfort as comfort
from . import dhw_extra as extra
from . import dhw_schedule as schedule_model
from . import dhw_stock
from . import weather_forecast as weather

HOUR = 3600
# #2043: how much reserve the user wants. "optimal" is what DCM does without a choice.
PROFILES = ("saver", "optimal", "plenty")
SAVER_MAX_C = 50.0
PLENTY = 1.5
num = comfort._num


def _starts(now: float, end: float, zone: dt.tzinfo, schedule: Mapping[str, Any]) -> list[float]:
    """Resolve real local start times, including the next day's first reheat."""
    starts = set()
    for day in comfort._date_range(now, end, zone):
        for row in schedule["reheats"]:
            if row["weekday"] in ("daily", schedule_model.WEEKDAYS[day.weekday()]):
                stamp = comfort._civil(day, row["time_s"], zone)
                if stamp is not None and now <= stamp <= end:
                    starts.add(stamp)
    return sorted(starts)


def _target(needed: float, reserve: float, stock: dhw_stock.Stock, loss: float, hours: float,
            comfort_profile: str | None = None) -> float:
    lost = loss * advice.kwh_per_k(stock.litres) * hours
    target = max(advice.MIN_TANK_C, math.ceil(stock.target_c(needed + reserve + lost)))
    return min(SAVER_MAX_C, target) if comfort_profile == "saver" else target


def _reserve(needed: float, busy: float, learned: float, comfort_profile: str | None) -> float:
    reserve = max(comfort.BUFFER_KWH, advice.RESERVE * needed)
    if comfort_profile == "saver":
        return reserve                  # nothing extra for a busy day
    return max(reserve, busy, learned) * (PLENTY if comfort_profile == "plenty" else 1.0)


def _week(anchor: float, zone: dt.tzinfo, schedule: Mapping[str, Any], profile: Mapping[str, Any],
          stock: dhw_stock.Stock, loss: float, maximum: float, comfort_profile: str | None = None) -> list[dict[str, Any]]:
    """One local week of reheat obligations. None keeps the original Daikin block.

    Compute across midnight and the week boundary, including the first
    following start as a delimiter. Future rows never authorize a write.
    """
    end = (dt.datetime.fromtimestamp(anchor, zone) + dt.timedelta(days=7)).timestamp()
    starts = _starts(anchor, end + 25 * HOUR, zone, schedule)
    result: list[dict[str, Any]] = []
    for index, start in enumerate(starts):
        if start >= end:
            break
        # A planned disinfection is no heating yet: it can start late, take long or fail. So the run must last beyond it.
        until = starts[index + 1] if index + 1 < len(starts) else None
        local = dt.datetime.fromtimestamp(start, zone)
        row: dict[str, Any] = dict(reheat_ts=start, until_ts=until, target_c=None,
                                   reheat_day=schedule_model.WEEKDAYS[local.weekday()], reheat=local.strftime("%H:%M"))
        result.append(row)
        if until is None or until - start > 25 * HOUR or not comfort.hygiene_clear(schedule, start, start + HOUR, zone):
            continue
        pattern, use = comfort._draws(start, until, zone, profile), comfort.use_between(start, until, zone, profile)
        if pattern is None or use is None:
            continue
        # All use counts, also showers that never come at the same time. A fixed first draw is only needed to move the run.
        needed, busy = use
        reserve = _reserve(needed, busy, profile.get("adaptive_reserve_kwh", 0.0), comfort_profile)
        target = _target(needed, reserve, stock, loss, (until - start) / HOUR, comfort_profile)
        if target > min(60, maximum):
            # More than one tank holds: the best that the heat pump reaches by itself. None as target: the run is not moved.
            row.update(short=True, best_c=float(math.floor(min(60, maximum))))
            continue
        first = pattern[0][0][0] if pattern[0] else None
        row.update(target_c=target, draw_ts=first if first is not None and first >= start + HOUR else None,
                   demand_kwh=needed, reserve_kwh=reserve)
    return result


def _cost(start: float, energy: float, prices: Sequence[Mapping[str, Any]],
          spare: Mapping[float, float], export_rate: float | None = None) -> tuple[float | None, float]:
    """Conservatively credit only PV covering the entire hour after battery load."""
    tariff = comfort._price_at(prices, start, start + HOUR)
    bucket = max((ts for ts in spare if ts <= start), default=-math.inf)
    power = spare.get(bucket, 0) if bucket + HOUR > start else 0
    if bucket < start:
        power = min(power, spare.get(bucket + HOUR, 0))
    solar = min(energy, power / extra.SOLAR_MARGIN)
    # Missing feed-in compensation cannot establish a monetary PV saving.
    credit = solar * (tariff - export_rate) if export_rate is not None and tariff is not None else 0
    return (None if tariff is None else energy * tariff - credit), solar


def choose(*, now: float, zone: dt.tzinfo, water: Mapping[str, Any], profile: Mapping[str, Any],
           schedule: Mapping[str, Any], forecast: Mapping[str, Any], prices: Sequence[Mapping[str, Any]],
           spare: Mapping[float, float], previous: Mapping[str, Any], week: list[dict[str, Any]] | None = None,
           export_rate: float | None = None, comfort_profile: str | None = None) -> dict[str, Any] | None:
    """Compare native time and earlier hours before the next routine draw."""
    plan = water["comfort_plan"]
    current = schedule.get("current") or {}
    stamp = num(schedule.get("ts"))
    wx = num(forecast.get("ok_ts"))
    model = schedule.get("learned_cop") or {}
    loss = num(water.get("standing_loss_k_per_h"))
    maximum = num(water.get("hp_max_tank_c"))
    temp = num(plan.get("tank_c"))
    power = num(schedule.get("learned_kw"))
    if (not profile.get("ready") or water.get("pause_reason") or schedule.get("source") != "schedule"
            or current.get("enabled") is not True or not schedule.get("reheats")
            or any(row.get("schedule") != current.get("id") for row in schedule["reheats"])
            or not comfort.hygiene_clear(schedule, now, now + HOUR, zone)
            or stamp is None or not 0 <= now - stamp <= comfort.SCHEDULE_FRESH_S
            or wx is None or not 0 <= now - wx <= weather.STALE_S or not model or not forecast.get("rows")
            or temp is None or maximum is None or power is None or power <= 0
            or loss is None or not 0 <= loss <= 2 or plan.get("reason") == "disinfection_guard"):
        return None
    # A cached forecast is never permission to start. Reprice the just-opened
    # hour using current observations. Once running, only allow matching
    # readback to maintain an existing journal entry.
    anchor = now
    hold = False
    if (previous and previous["start_ts"] <= now < previous["end_ts"]
            and previous["schedule"] == schedule["reheats"] and previous["target_c"] <= maximum
            and 0 <= now - previous["as_of"] <= 120):
        if (previous.get("hold_only") or plan.get("heating") is not False
                or plan.get("status") != "enough" or now - previous["start_ts"] > 120):
            hold = True
        else:
            anchor = previous["start_ts"]
    cap = advice.kwh_per_k(water["litres"])
    stock = dhw_stock.of(water["litres"], water.get("stock"))
    rows = _week(anchor, zone, schedule, profile, stock, loss, maximum, comfort_profile)
    if week is not None:
        week.extend(rows)
    if hold:
        return {**previous, "as_of": now, "hold_only": True, "later_block": None}
    if (plan.get("status") != "enough" or plan.get("heating") is not False
            or not rows or rows[0]["target_c"] is None or rows[0]["draw_ts"] is None):
        return None
    first = rows[0]
    native, until = first["reheat_ts"], first["until_ts"]
    if native > now + 24 * HOUR or not comfort.hygiene_clear(schedule, now, native + HOUR, zone):
        return None
    pattern = comfort._draws(now, native, zone, profile)
    if pattern is None:
        return None
    draws = pattern[0]
    before = sum(used for _, used in draws)
    needed, reserve = first["demand_kwh"], first["reserve_kwh"]
    options: list[dict[str, Any]] = []
    for start in [native, *range(math.ceil(anchor / HOUR) * HOUR, int(native - HOUR) + 1, HOUR)]:
        if start != native and any(start <= at < native for at, _ in draws):
            continue
        outdoor = weather.t_at(forecast["rows"], start + HOUR / 2)
        if outdoor is None or not model["t_min"] <= outdoor <= model["t_max"]:
            continue
        cop = schedule_model.cop_at(model, outdoor)
        target = first["target_c"] if start == native else _target(
            needed, reserve, stock, loss, (until - start) / HOUR, comfort_profile)
        heat = cap * (target - temp + loss * max(0, start - now) / HOUR) + before
        if not (1 <= cop <= 8 and target <= min(60, maximum) and 0 < heat <= power):
            continue
        energy = heat / cop
        cost, solar = _cost(start, energy, prices, spare, export_rate)
        options.append(dict(start_ts=start, end_ts=start + HOUR, target_c=target, cop=round(cop, 2),
                            estimated_kwh=round(energy, 3), solar_kwh=round(solar, 3), cost=cost))
    if not options or options[0]["start_ts"] != native:
        return None
    base = options[0]
    # Do not reward missing tariffs, negative prices for extra consumption,
    # or less efficient shifts solely because more PV is forecast.
    eligible = [base]
    for option in options[1:]:
        if option["estimated_kwh"] > base["estimated_kwh"]:
            continue
        if (base["cost"] is not None and option["cost"] is not None
                and option["cost"] <= base["cost"] - 0.01):
            eligible.append(option)
    best = min(eligible, key=lambda x: (x["cost"], x["estimated_kwh"]))
    reason = "schedule" if best is base else "solar" if best["solar_kwh"] > base["solar_kwh"] else (
        "cop" if best["estimated_kwh"] < base["estimated_kwh"] else "price")
    return {**best, "reheat_day": first["reheat_day"], "reheat": first["reheat"],
            "as_of": now, "reason": reason, "schedule": schedule["reheats"],
            "reheat_ts": native, "draw_ts": first["draw_ts"], "demand_kwh": round(needed, 2),
            "reserve_kwh": round(reserve, 2), "compared": len(options),
            "saving_kwh": round(base["estimated_kwh"] - best["estimated_kwh"], 3),
            "saving_cost": None if base["cost"] is None else round(base["cost"] - best["cost"], 3)}


def later_block(*, now: float, zone: dt.tzinfo, water: Mapping[str, Any], schedule: Mapping[str, Any],
                forecast: Mapping[str, Any], prices: Sequence[Mapping[str, Any]], spare: Mapping[float, float],
                export_rate: float | None, window: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compare later starts for the existing Onecta block, preserving its duration and temperature."""
    plan = water["comfort_plan"]
    start, draw = window["reheat_ts"], window["draw_ts"]
    local = dt.datetime.fromtimestamp(start, zone)
    weekday = schedule_model.WEEKDAYS[local.weekday()]
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    # The schedule writer uses seconds from local midnight. Never shift on a clock-change day.
    if ((midnight + dt.timedelta(days=1)).timestamp() - midnight.timestamp() != 86400
            or schedule["current"].get("read_only")
            or not now < start == window["start_ts"] or draw < start + 2 * HOUR
            or plan.get("status") != "enough" or (plan.get("coverage") or {}).get("draw_count") != 0):
        return None
    rows = (schedule["current"].get("days") or {}).get(weekday, [])
    index = next((i for i, row in enumerate(rows) if row["time"] == local.strftime("%H:%M")), -1)
    if index < 0 or index + 1 >= len(rows):
        return None
    action = rows[index]["action"]
    target = num((plan.get("scheduled_reheat") or {}).get("target_c") if action == "comfort" else action)
    end = schedule_model.time_s(rows[index + 1]["time"])
    if (target is None or not window["target_c"] <= target <= min(60, water["hp_max_tank_c"])
            or end is None or end - (start - midnight.timestamp()) < HOUR
            or rows[index + 1]["action"] not in ("turn_off", "off", "eco")):
        return None
    cap = advice.kwh_per_k(water["litres"])
    loss = water["standing_loss_k_per_h"]
    model = schedule["learned_cop"]
    options = []
    # Keep a 30-minute margin after the one-hour heating allowance.
    for offset in range(0, min(4 * HOUR, int(draw - start - 1.5 * HOUR)) + 1, 1800):
        at = start + offset
        if not comfort.hygiene_clear(schedule, now, midnight.timestamp() + end + offset, zone):
            break
        if end + offset >= 86400 or (index + 2 < len(rows) and
                end + offset >= (schedule_model.time_s(rows[index + 2]["time"]) or 0)):
            break
        outdoor = weather.t_at(forecast["rows"], at + HOUR / 2)
        losses = cap * loss * (at - now) / HOUR
        heat = cap * (target - plan["tank_c"]) + losses
        if (outdoor is None or not model["t_min"] <= outdoor <= model["t_max"]
                or plan["reserve_kwh"] - losses < comfort.BUFFER_KWH + 0.1
                or not 0 < heat <= schedule["learned_kw"]):
            continue
        cop = schedule_model.cop_at(model, outdoor)
        if not 1 <= cop <= 8:
            continue
        energy = heat / cop
        cost, _ = _cost(at, energy, prices, spare, export_rate)
        if cost is not None:
            options.append((cost, energy, at))
    if not options or options[0][2] != start:
        return None
    cost, energy, _ = options[0]
    # At equal tariffs and COP, postponing a hot hold can reduce standby loss.
    # Do not credit any such unmeasured savings.
    viable = [x for x in options[1:] if x[0] <= cost and x[1] <= energy]
    if not viable:
        return None
    price, use, selected = min(viable, key=lambda x: (x[0], x[1], -x[2]))
    return dict(start_ts=selected, reheat_ts=start, weekday=weekday, target_c=target,
                saving_cost=round(cost - price, 3), saving_kwh=round(energy - use, 3))
