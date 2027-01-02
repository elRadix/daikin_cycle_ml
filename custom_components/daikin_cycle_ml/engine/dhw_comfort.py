"""Read-only, estimated DHW reserve and comfort-first planning."""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any

from . import dhw_profile as profile
from . import dhw_stock
from . import dhw_tank as tank
from .dhw_schedule import LEGIONELLA_DAYS

FRESH_S = 300.0
SCHEDULE_FRESH_S = 6 * 3600.0
MIN_PATTERN_DAYS = 3
ROUTINE_PROBABILITY = 0.5
QUIET_KWH = 0.5             # washing hands
QUIET_PROBABILITY = 0.25   # a run may wait with a low tank only if even an occasional draw is not expected
MIN_USE_C = dhw_stock.MIN_USE_C
HOUR_S = 3600.0
MAX_LOOK_S = 8 * 24 * HOUR_S  # #1820: a weekly schedule; two runs can be more than a day apart
BUFFER_KWH = 1.0   # leave some margin for a draw outside the learnt routine
MIN_GAIN_K = 5.0   # a reheat that adds less is not worth a start
MIN_LEVEL_SPAN_K = 5.0  # smaller ranges near shower temperature are not meaningful
MAX_LEVEL_CAP_C = 60.0  # do not treat disinfection temperatures as a reserve ceiling
USABLE_SHARE = dhw_stock.USABLE_SHARE


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _civil(day: dt.date, seconds: int, zone: dt.tzinfo) -> float | None:
    if not 0 <= seconds < 86400:
        return None
    # Match the timeline: first occurrence on fall-back; no fictional run
    # when a wall-clock time does not exist on spring-forward.
    wall = dt.datetime.combine(day, dt.time()) + dt.timedelta(seconds=seconds)
    stamp = wall.replace(tzinfo=zone, fold=0).timestamp()
    return stamp if dt.datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == wall else None


def _date_range(now: float, end: float, tz: dt.tzinfo) -> list[dt.date]:
    first = dt.datetime.fromtimestamp(now, tz).date()
    last = dt.datetime.fromtimestamp(end, tz).date()
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def hygiene_clear(schedule: Mapping[str, Any], start: float, end: float, zone: dt.tzinfo) -> bool:
    """Keep local disinfection windows clear, including the previous night's run.

    Reserve the start every day when the operation day is unavailable. Allow
    extra time for heat-up and recovery. Device clearance is still mandatory.
    """
    info = schedule.get("legionella") or {}
    recurring = info.get("scheduled") or {}
    enabled = recurring.get("enabled")
    if info.get("status") == "off":
        # Off only describes the timer. Require independent recent heat evidence.
        last = _num(info.get("last_hot_ts"))
        return enabled in (0, "0", "off") and last is not None and last <= start and end - last <= LEGIONELLA_DAYS * 86400
    if info.get("status") != "ok":
        return False
    if not recurring:
        # A recent hot reading does not identify the next disinfection window.
        return False
    hour = _num(recurring.get("start_hour"))
    minutes = _num(recurring.get("duration_min"))
    if (enabled not in (1, "1", "on") or hour is None or not 0 <= hour < 24
            or minutes is None or not 0 < minutes <= 360):
        return False
    weekday = _num(recurring.get("interval"))
    for day in _date_range(start - 12 * HOUR_S, end + HOUR_S, zone):
        if weekday in range(1, 8) and day.isoweekday() != weekday:
            continue
        wall = dt.datetime.combine(day, dt.time()) + dt.timedelta(hours=hour)
        # Cover both folds, and both possible bounds of a skipped wall time.
        for fold in (0, 1):
            at = wall.replace(tzinfo=zone, fold=fold).timestamp()
            if start <= at + minutes * 60 + 2 * HOUR_S and end >= at - HOUR_S:
                return False
    return True


def _schedule(now: float, tz: dt.tzinfo, schedule: Mapping[str, Any]) -> float | None:
    made = _num(schedule.get("ts"))
    if (made is None or not 0 <= now - made <= SCHEDULE_FRESH_S
            or (schedule.get("current") or {}).get("enabled") is False):
        return None
    found: list[float] = []
    for day in _date_range(now, now + MAX_LOOK_S, tz):
        wd = profile.WEEKDAYS[day.weekday()]
        for row in schedule.get("reheats") or ():
            sec = _num(row.get("time_s"))
            if sec is not None and row.get("weekday") in ("daily", wd):
                ts = _civil(day, int(sec), tz)
                if ts is not None and now <= ts <= now + MAX_LOOK_S:
                    found.append(ts)
    return min(found, default=None)


def _patterns(model: Mapping[str, Any], similar: Mapping[str, Any] | None) -> list[Mapping[str, Any]] | None:
    """The pattern of this weekday, with that of similar days while it rests on too few days."""
    if (_num(model.get("days")) or 0) >= MIN_PATTERN_DAYS:
        return [model]
    if not model.get("days") or not similar or (_num(similar.get("days")) or 0) < MIN_PATTERN_DAYS:
        return None
    return [model, similar]


def _routine(model: Mapping[str, Any], similar: Mapping[str, Any] | None,
             at_least: float = ROUTINE_PROBABILITY, expected: bool = False) -> dict[int, float] | None:
    """Recurring draws of this weekday: half-hour slot and full event energy.

    #1548: with one or two observed days, add the routine of similar days and
    keep the larger draw. Every draw seen on half of those few days counts, so
    this asks for more hot water rather than less. ``expected``: all use, weighed by how often it happens."""
    parts = _patterns(model, similar)
    if parts is None:
        return None
    out: dict[int, float] = {}
    for part in parts:
        if not part.get("slots"):
            return None
        for row in part["slots"]:
            slot, amount, probability = _num(row.get("slot")), _num(row.get("kwh_draw")), _num(row.get("p"))
            if slot is None or amount is None or amount <= 0 or probability is None:
                return None
            if expected:
                amount *= probability
            # Use full event energy for recurring draws, not probability-
            # weighted showers. Rare draws are covered by the separate margin.
            if probability >= at_least:
                out[int(slot)] = max(amount, out.get(int(slot), 0.0))
    return out


def _draws(now: float, end: float, tz: dt.tzinfo, learned: Mapping[str, Any],
           at_least: float = ROUTINE_PROBABILITY, expected: bool = False) -> tuple[list[tuple[float, float]], int] | None:
    out = []
    quiet_days = 0
    for day in _date_range(now, end, tz):
        if _civil(day, 0, tz) == end:
            continue
        weekday = profile.WEEKDAYS[day.weekday()]
        model = (learned.get("weekdays") or {}).get(weekday) or {}
        quiet = (_num((learned.get("quiet_weekdays") or {}).get(weekday)) or 0) >= MIN_PATTERN_DAYS
        if quiet and not model:
            quiet_days += 1
            continue
        routine = _routine(model, (learned.get("similar") or {}).get("weekend" if day.weekday() >= 5 else "workday"), at_least, expected)
        if not learned.get("ready") or routine is None:
            return None
        for slot, amount in routine.items():
            ts = _civil(day, int(slot) * profile.SLOT_S, tz)
            # Ignore fully elapsed slots; an ongoing slot may still draw.
            if ts is not None and ts + profile.SLOT_S > now and ts < end:
                out.append((max(now, ts), amount))
    return sorted(out), quiet_days


def use_between(start: float, end: float, tz: dt.tzinfo, learned: Mapping[str, Any]) -> tuple[float, float] | None:
    """kWh normally used between two moments, at whatever time of the day, and how much more a busy day takes."""
    found = _draws(start, end, tz, learned, 0.0, expected=True)
    if found is None:
        return None
    more = 0.0
    for day in _date_range(start, end, tz):
        if _civil(day, 0, tz) == end:
            continue                    # the window ends at midnight: nothing of this day is in it
        model = (learned.get("weekdays") or {}).get(profile.WEEKDAYS[day.weekday()]) or {}
        parts = _patterns(model, (learned.get("similar") or {}).get("weekend" if day.weekday() >= 5 else "workday")) or []
        more = max([more, *((_num(p.get("kwh_high")) or 0.0) - (_num(p.get("kwh_day")) or 0.0) for p in parts)])
    return sum(kwh for _, kwh in found[0]), more


def quiet(start: float, end: float, tz: dt.tzinfo, learned: Mapping[str, Any]) -> bool:
    """#1612: the learned pattern is known here and expects no hot-water use worth naming."""
    found = _draws(start, end, tz, learned, QUIET_PROBABILITY)
    return found is not None and sum(kwh for _, kwh in found[0]) <= QUIET_KWH


def _price_at(rows: Sequence[Mapping[str, Any]], start: float, end: float) -> float | None:
    if end <= start:
        return None
    cursor, total = start, 0.0
    # Weighted only over completely quoted time, with no interpolation over
    # an unknown slot. The upstream hourly rows are already ordered.
    for r in rows:
        at = _num(r.get("ts"))
        if at is None or at + HOUR_S <= cursor:
            continue
        if at > cursor or (price := _num(r.get("v"))) is None:
            return None
        through = min(end, at + HOUR_S)
        total += (through - cursor) * price
        cursor = through
        if cursor == end:
            return total / (end - start)
    return None


def _optimize(now: float, native: float, kwh_k: float, loss: float, target: float, temp: float,
              schedule: Mapping[str, Any], prices: Sequence[Mapping[str, Any]],
              draws: Sequence[tuple[float, float]], max_target: float) -> tuple[float, str, float] | None:
    """Compare equal delivered comfort at the native time; never move it."""
    b = (schedule.get("boost_plan") or {}).get("boost") or {}
    start, end = _num(b.get("start_ts")), _num(b.get("end_ts"))
    if start is None or end is None or not now <= start < end <= native or _num(b.get("reheat_ts")) != native:
        return None
    cop, base_cop = _num(b.get("cop")), _num(b.get("reheat_cop"))
    if cop is None or base_cop is None or not (1 <= cop <= 8 and 1 <= base_cop <= 8):
        return None
    # We cannot assert equivalent delivery if a predicted draw can overlap
    # the proposed run or consume part of its preheated water.
    if any(start <= ts < native for ts, _ in draws):
        return None
    drawn_k = sum(used for _, used in draws) / kwh_k
    predicted_early = temp - drawn_k - loss * (start - now) / HOUR_S
    predicted_native = temp - drawn_k - loss * (native - now) / HOUR_S
    # Conservatively assume standby loss from the start of the early run.
    # Round upwards so the rendered target still covers the compensation.
    compensated = math.ceil((target + loss * (native - start) / HOUR_S) * 10) / 10
    if compensated > max_target:
        return None
    use_early = kwh_k * max(0.0, compensated - predicted_early) / cop
    use_normal = kwh_k * max(0.0, target - predicted_native) / base_cop
    if use_normal <= 0 or use_early >= use_normal - 0.1:
        return None
    early, normal = _price_at(prices, start, end), _price_at(prices, native, native + end - start)
    if early is None or normal is None or use_early * early >= use_normal * normal - 0.01:
        return None
    return start, "price" if early < normal else "warmer", compensated


def _reserve_level(temp: float, hp_max_c: float | None) -> str | None:
    """Relative usable heat, not physical liquid fill."""
    if hp_max_c is None or not MIN_USE_C + MIN_LEVEL_SPAN_K <= hp_max_c <= MAX_LEVEL_CAP_C:
        return None
    share = max(0.0, temp - MIN_USE_C) / (hp_max_c - MIN_USE_C)
    return _band(share)


def _band(share: float) -> str:
    return "low" if share < 1 / 3 else "medium" if share < 2 / 3 else "high"


def runs_short(now: float, reserve_kwh: float, loss_per_s: float, draws: Sequence[tuple[float, float]],
               native: float) -> tuple[float, float] | None:
    """When the reserve runs out before the regular reheat, and the moment that use is over."""
    if reserve_kwh < 0:
        return now, now     # already short, also when the tank loses no measurable heat
    remaining, at = reserve_kwh, now
    for ts, used in [*draws, (native, 0.0)]:
        cost = (ts - at) * loss_per_s
        if cost > remaining:
            until = at + remaining / loss_per_s
            return until, until
        if used > remaining - cost:
            return ts, ts + profile.SLOT_S
        remaining -= cost + used
        at = ts
    return None


def plan(*, now: float, tz: dt.tzinfo, has_tank: bool, tank_c: float | None, tank_ts: float | None,
         litres: float | None, loss_kph: float | None, setpoint_c: float | None, hp_max_c: float | None,
         learned: Mapping[str, Any], schedule: Mapping[str, Any],
         prices: Sequence[Mapping[str, Any]] = (), weather_fresh: bool = False,
         displayed_setpoint_c: float | None = None,
         stock: dhw_stock.Stock | None = None, upper_c: float | None = None) -> dict[str, Any]:
    native = _schedule(now, tz, schedule)
    safe_target = setpoint_c if setpoint_c is not None and MIN_USE_C <= setpoint_c <= 60 else None
    out: dict[str, Any] = {
        "status": "unavailable", "estimated": True, "until_ts": None, "next": None,
        "as_of": now, "mode": "advice", "freshness_s": FRESH_S, "tank_sample_ts": tank_ts,
        "reserve_kwh": None, "reserve_level": None, "tank_c": None, "coverage": None, "reason": "no_tank",
        "schedule_source": schedule.get("source") if native is not None else None,
    }
    if not has_tank:
        return out
    if native is not None and schedule.get("source") == "schedule" and (schedule.get("current") or {}).get("enabled") is not False:
        display_target = displayed_setpoint_c if displayed_setpoint_c is not None and 0 <= displayed_setpoint_c <= 90 else safe_target
        out["scheduled_reheat"] = {"start_ts": native, "target_c": display_target, "as_of": schedule["ts"]}

    def level(temp: float) -> str | None:
        if stock is None or stock.share is None or _reserve_level(temp, hp_max_c) is None:
            return _reserve_level(temp, hp_max_c)
        full = stock.per_k * (float(hp_max_c or 0) - stock.base_c)
        return _band(stock.usable(temp, upper_c) / full)

    if tank_c is not None and 0 <= tank_c <= 90 and tank_ts is not None and 0 < tank_ts <= now:
        out["last_observation"] = {
            "temp_c": round(tank_c, 1), "ts": tank_ts,
            "reserve_level": level(tank_c) if litres is not None and 30 <= litres <= 1000 else None,
        }
    if native is not None:
        out["next"] = {"start_ts": native, "target_c": safe_target, "reason": "fallback"}
    if tank_c is None or not 0 <= tank_c <= 90 or tank_ts is None or not 0 <= now - tank_ts <= FRESH_S:
        return {**out, "reason": "tank_stale"}
    out["tank_c"] = round(tank_c, 1)  # measured; independent of the reserve model
    if litres is None or not 30 <= litres <= 1000:
        return {**out, "status": "learning", "reason": "tank_size_unknown"}
    cap = tank.kwh(1.0, litres)
    stock = stock or dhw_stock.Stock(litres)
    reserve = stock.usable(tank_c, upper_c)
    out["reserve_kwh"] = round(reserve, 1)
    out["reserve_level"] = level(tank_c)
    if reserve < BUFFER_KWH:
        return {**out, "status": "low", "reason": "reserve_low",
                "next": {"start_ts": now, "target_c": safe_target, "reason": "reserve"}}
    if native is None:
        return {**out, "status": "learning", "reason": "no_schedule"}
    if loss_kph is None or not 0 <= loss_kph <= 2:
        return {**out, "status": "learning", "reason": "model_incomplete"}
    pattern = _draws(now, native, tz, learned)
    if pattern is None:
        return {**out, "status": "learning", "reason": "learning_pattern"}
    draws, quiet_days = pattern
    out["coverage"] = {"source": "weekday_observed_draws", "draw_count": len(draws),
                       "observed_quiet_days": quiet_days,
                       "draw_kwh": round(sum(kwh for _, kwh in draws), 1),
                       "schedule_source": schedule.get("source"), "buffer_kwh": BUFFER_KWH}
    short = runs_short(now, reserve - BUFFER_KWH, loss_kph * cap / HOUR_S, draws, native)
    if short:
        until, over = short
        step = {"start_ts": now, "target_c": safe_target, "reason": "reserve"}
        if safe_target is not None and tank_c > safe_target - MIN_GAIN_K:
            # The tank is (almost) at its setting: heating now adds nothing.
            # It helps after the use that empties it, else at the regular time.
            step = (dict(step, start_ts=over, reason="after_use") if over + HOUR_S <= native
                    else dict(step, start_ts=native, reason="schedule"))
        return {**out, "status": "low", "reason": "reserve_low", "until_ts": until, "next": step}
    out.update(status="enough", until_ts=native, reason="reserve_sufficient",
               next={"start_ts": native, "target_c": safe_target, "reason": "schedule"})
    if not hygiene_clear(schedule, now, native + HOUR_S, tz):
        return {**out, "reason": "disinfection_guard"}
    if (weather_fresh and schedule.get("source") == "schedule" and safe_target is not None
            and hp_max_c is not None and safe_target <= hp_max_c):
        option = _optimize(now, native, cap, loss_kph, safe_target, tank_c, schedule, prices, draws,
                           min(hp_max_c, 60.0))
        if option:
            out["next"] = {"start_ts": option[0], "target_c": option[2], "reason": option[1]}
    return out
