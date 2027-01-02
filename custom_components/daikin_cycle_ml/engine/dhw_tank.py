"""#651 phase 1: what the hot-water tank tells from its temperature alone.

Pure functions over a series of tank samples ``(ts, temp_c, flags)`` at a
fixed step (``STEP_S``). ``flags`` bit 0 = the heat pump heats the tank
(3-way valve on hot water), bit 1 = an electric heater runs as well.

- **Draws:** R5T sits mid-height in a stratified tank, so a shower shows
  as a fall of a few kelvin that keeps going for a while after the tap
  closes. A draw starts when the temperature falls ``ONSET_K`` below the
  highest value of the last ``REF_WINDOW_S`` outside a reheat (standing
  loss never falls that fast) and ends when no new low came for ``LAG_S``
  or a reheat starts. Its size is the fall from that reference to the
  lowest value. A fall that levels off for ``LEVEL_S`` and then goes on is
  a second draw (#1530: two showers a quarter of an hour apart).
- **Draws during a reheat (#1658):** the tank stops rising for ``STALL_S``
  after it rose at ``RISE_K_MIN`` or more, and then goes on. The size is the
  rise that did not come. A cold start, a defrost and the end of a run do not count.
- **Standing loss:** the slope of quiet stretches (no reheat, no draw,
  ``SETTLE_S`` after a reheat) of at least ``QUIET_MIN_S``, as K/h,
  weighted by their length.
- **Heat-pump maximum:** the highest temperature a reheat without the
  electric heater reached.

Energy uses the tank volume: 1 K in L litres = L x 4.186 / 3600 kWh.
Litres at 40 °C are the shower water that energy makes from 10 °C mains.
No Home Assistant import (engine rule).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Sequence
from typing import Any

STEP_S = 60
HEATING = 1
HEATER = 2
OBSERVED = 4  # live matched tank report, never a recorder hold or legacy row
UNREPORTED_S = 600    # #1570: longest stretch of a run without a matching tank report
HOLIDAY = 8  # Onecta holiday active on this local date
HOURLY = 16  # #1614: rebuilt from an hourly statistic, never a live reading
DEFROSTING = 32  # the heat pump takes heat from the tank
HEATER_OFF_PROVEN = 64  # #2042: a live reheat with every electric heater known to be off
HEATER_UNKNOWN = 128  # #2042: a reheat without that proof; older rows have neither
ONSET_K = 1.0           # fall below the recent maximum that starts a draw
MIN_DRAW_K = 1.0        # smaller falls are noise or ESPAltherma's 0.5 K steps
REF_WINDOW_S = 1800     # the reference: highest value of the last 30 min
LAG_S = 1200            # a draw ends 20 min after its last new low
LEVEL_S = 600           # level this long inside a fall: the tap was closed
LEVEL_K = 0.2           # level = at most this much lower
SETTLE_S = 1800         # stratification settles after a reheat
POST_HEAT_S = 600       # no draw starts in the first 10 min after a reheat
QUIET_MIN_S = 3 * 3600  # shortest stretch used for the standing loss
STALL_S = 720           # a tank that is heated and does not rise this long: water is used
FLICKER_K = 0.15        # one step of the sensor is no rise
PACE_S, PACE_MIN_S = 900, 600   # the rise before it, over 15 min and at least 10
RISE_K_MIN = 0.15       # slower than this the tank still mixes, as at the start of a run
GAP_S = 900             # a hole in the series longer than this splits it
OBSERVED_GAP_S = 2 * STEP_S  # consecutive genuine tank reports, not a held value
KWH_PER_K_L = 4.186 / 3600.0
SHOWER_C, MAINS_C = 40.0, 10.0
DEFAULT_LITRES = 180

Sample = tuple[float, float, int]


def observed(flags: int) -> bool:
    """A direct tank report, never a reconstructed hourly value."""
    return bool(flags & OBSERVED and not flags & HOURLY)


def kwh(k: float, litres: float) -> float:
    return k * litres * KWH_PER_K_L


def litres_40(kwh_: float) -> float:
    return kwh_ / (KWH_PER_K_L * (SHOWER_C - MAINS_C))


def _split(points: Sequence[tuple[float, float]]) -> list[tuple[int, int]]:
    """Index ranges of the separate draws in one continuous fall. Only a level
    stretch with a real fall on both sides splits it, so the steps of a coarse
    sensor never cut one draw into pieces too small to count."""
    out: list[tuple[int, int]] = []
    start = i = 0
    last = min(v for _, v in points)
    while i < len(points):
        j = i
        while j + 1 < len(points) and points[i][1] - points[j + 1][1] <= LEVEL_K:
            j += 1
        if (points[j][0] - points[i][0] >= LEVEL_S and points[start][1] - points[i][1] >= MIN_DRAW_K
                and points[j][1] - last >= MIN_DRAW_K):
            out.append((start, i))
            start = i = j
        i += 1
    return [*out, (start, len(points) - 1)]


def draws(samples: Sequence[Sample], litres: float) -> list[dict[str, Any]]:
    """Every draw in ``samples`` (sorted by time)."""
    out: list[dict[str, Any]] = []
    recent: list[tuple[float, float]] = []      # (ts, temp) outside reheats
    cur: dict[str, Any] | None = None
    prev_ts: float | None = None
    last_heat = float("-inf")
    modern = False

    def close() -> None:
        nonlocal cur
        if cur is not None and cur["ref"] - cur["low"] >= MIN_DRAW_K:
            points = [p for p in cur["points"] if p[0] <= cur["low_ts"]]
            for a, b in _split(points):
                top = points[a][1]
                low, end = min((v, t) for t, v in points[a:b + 1])
                k = round(top - low, 1)
                e = kwh(k, litres)
                onset = next((t for t, v in points[a:b + 1] if top - v >= ONSET_K), end)
                out.append({"ts": points[a][0], "onset_ts": onset, "end_ts": end, "k": k,
                            "kwh": round(e, 2), "litres_40": round(litres_40(e))})
        cur = None

    for ts, temp, flags in samples:
        # Preserve historical estimates before genuine reporting began, but
        # never let a held/rebuilt point establish or extend a modern draw.
        actual = observed(flags)
        if flags & OBSERVED and not modern:
            close()
            recent = []
            prev_ts = None
            modern = True
        if flags & (HEATING | DEFROSTING):
            close()
            recent = []
            last_heat = ts
            prev_ts = None
            continue
        if modern and not actual:
            continue
        # A modern draw needs a short onset gap; once genuine onset exists,
        # preserve its envelope across minor outages rather than split one use.
        max_gap = OBSERVED_GAP_S if modern and cur is None else GAP_S
        if prev_ts is not None and ts - prev_ts > max_gap:
            close()
            recent = []
        prev_ts = ts
        if cur is not None:
            cur["points"].append((ts, temp))
            if temp < cur["low"]:
                cur["low"], cur["low_ts"] = temp, ts
            elif ts - cur["low_ts"] >= LAG_S:
                close()
                recent = [(ts, temp)]
            continue
        if ts - last_heat < POST_HEAT_S:     # the top of the tank still mixes
            recent = [(ts, temp)]
            continue
        recent = [(t, v) for t, v in recent if ts - t <= REF_WINDOW_S]
        ref = max((v for _, v in recent), default=None)
        recent.append((ts, temp))
        if ref is not None and ref - temp >= ONSET_K:
            start = max(t for t, v in recent if v == ref)
            cur = {"ts": start, "ref": ref, "low": temp, "low_ts": ts,
                   "points": [p for p in recent if p[0] >= start]}
    close()
    return sorted([*out, *_reheat_draws(samples, litres)], key=lambda d: d["ts"])


def _reheat_draws(samples: Sequence[Sample], litres: float) -> list[dict[str, Any]]:
    """The draws while the heat pump heats the tank (#1658)."""
    out: list[dict[str, Any]] = []
    run: list[Sample] = []
    top = first = 0             # index of the highest value, and where the steady rise began
    pace = 0.0                  # K per minute
    for row in samples:
        ts, temp, flags = row
        # A low-variation minute is evidence only if the tank actually
        # reported it. Missing/held samples cannot lengthen a stall.
        if not flags & HEATING or flags & (HOURLY | DEFROSTING) or (run and ts - run[-1][0] > OBSERVED_GAP_S):
            run = []
        if not flags & HEATING or flags & (HOURLY | DEFROSTING) or not flags & OBSERVED:
            continue
        run.append(row)
        if len(run) == 1:
            top, first, pace = 0, 0, 0.0
            continue
        if temp <= run[top][1] + FLICKER_K:
            continue
        since, high = run[top][0], run[top][1]
        still = run[top:-1]
        begin = next(i for i in range(first, top + 1) if since - run[i][0] <= PACE_S)
        if since - run[begin][0] >= PACE_MIN_S:
            pace = (high - run[begin][1]) / (since - run[begin][0]) * 60
        if ts - since >= STALL_S:
            if pace >= RISE_K_MIN:
                k = round(pace * (ts - since) / 60, 1)
                low_ts = min(still, key=lambda p: p[1])[0]
                e = kwh(k, litres)
                out.append({"ts": since, "onset_ts": since, "end_ts": low_ts, "k": k,
                            "kwh": round(e, 2), "litres_40": round(litres_40(e))})
            first = len(run) - 1
        top = len(run) - 1
    return out


def _slope_kph(pts: Sequence[tuple[float, float]]) -> float:
    n = len(pts)
    mt = sum(t for t, _ in pts) / n
    mv = sum(v for _, v in pts) / n
    den = sum((t - mt) ** 2 for t, _ in pts)
    return sum((t - mt) * (v - mv) for t, v in pts) / den * 3600.0


def busy_ranges(intervals: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """Union of inclusive busy intervals, for repeated membership checks."""
    merged: list[tuple[float, float]] = []
    for first, last in sorted((a, b) for a, b in intervals if a <= b):
        if merged and first <= merged[-1][1]:
            previous, end = merged[-1]
            merged[-1] = (previous, max(end, last))
        else:
            merged.append((first, last))
    return merged


def in_busy_ranges(ranges: Sequence[tuple[float, float]], ts: float) -> bool:
    """Membership in a sorted, disjoint inclusive union."""
    i = bisect_right(ranges, ts, key=lambda bounds: bounds[0]) - 1
    return i >= 0 and ts <= ranges[i][1]


def quiet_stretches(samples: Sequence[Sample], found: Iterable[dict[str, Any]]) -> list[list[tuple[float, float]]]:
    """Stretches without a reheat or a draw, after the tank settled."""
    busy = busy_ranges((d["ts"] - STEP_S, d["end_ts"] + LAG_S) for d in found)
    out: list[list[tuple[float, float]]] = []
    run: list[tuple[float, float]] = []
    last_heat: float | None = None
    prev_ts: float | None = None
    modern = False
    for ts, temp, flags in samples:
        new_mode = bool(flags & OBSERVED) and not modern
        modern |= bool(flags & OBSERVED)
        # Reheats and reversals invalidate the thermal cooling reference,
        # even when the tank report itself is missing.
        heating = bool(flags & (HEATING | DEFROSTING))
        if heating:
            last_heat = ts
        actual = not modern or observed(flags)
        split = new_mode or (prev_ts is not None and ts - prev_ts > (OBSERVED_GAP_S if modern else GAP_S))
        if actual:
            prev_ts = ts
        blocked = heating or in_busy_ranges(busy, ts) or (last_heat is not None and ts - last_heat < SETTLE_S)
        if split or blocked:
            if run:
                out.append(run)
            run = []
        # Historical holds preceding direct observations retain the old
        # estimator; a modern hold may never establish a cooling slope.
        if actual and not blocked and (modern or not split):
            run.append((ts, temp))
    if run:
        out.append(run)
    return [r for r in out if r[-1][0] - r[0][0] >= QUIET_MIN_S]


def standing_loss(samples: Sequence[Sample], found: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """Mean fall of the quiet stretches in K/h and the tank's mean
    temperature over them; None without one stretch of ``QUIET_MIN_S``."""
    runs = quiet_stretches(samples, found)
    if not runs:
        return None
    w = [r[-1][0] - r[0][0] for r in runs]
    k_h = sum(max(0.0, -_slope_kph(r)) * wi for r, wi in zip(runs, w, strict=True)) / sum(w)
    mean_c = sum(sum(v for _, v in r) / len(r) * wi for r, wi in zip(runs, w, strict=True)) / sum(w)
    return {"k_per_h": round(k_h, 3), "tank_mean_c": round(mean_c, 1), "hours": round(sum(w) / 3600.0, 1)}


def may_heat_to(usage: dict[str, Any], goal: float, own: float) -> bool:
    """#2042: above the setting of the user only as far as the heat pump was proven to reach by itself."""
    return goal <= max(own, usage.get("hp_max_proven_tank_c") or 0.0)


def hp_max(samples: Sequence[Sample], *, proven: bool = False) -> float | None:
    """Highest temperature a reheat reached without the electric heater.

    ``proven`` (#2042): only reheats that were seen from start to end with the electric heater known to be off. Rows
    from before that was recorded say neither; they count once a later reheat shows that this installation reads it.
    """
    best: float | None = None
    top: float | None = None
    earlier: float | None = None
    previous = 0.0
    off = old = True
    for ts, temp, flags in [*samples, (0.0, 0.0, 0)]:
        if flags & HEATING:
            gap = top is not None and not 0 < ts - previous <= OBSERVED_GAP_S
            if flags & HEATER or proven and (gap or not observed(flags)):
                off = old = False
            off = off and (not proven or bool(flags & HEATER_OFF_PROVEN))
            old = old and proven and not flags & (HEATER_OFF_PROVEN | HEATER_UNKNOWN)
            top, previous = temp if top is None else max(top, temp), ts
            continue
        if top is not None and off:
            best = max(top, best or top, earlier or top)
        elif top is not None and old:
            earlier = max(top, earlier or top)
        top, off, old = None, True, True
    return best


def reheats(samples: Sequence[Sample]) -> int:
    n, on = 0, False
    for _ts, _temp, flags in samples:
        if flags & HEATING and not on:
            n += 1
        on = bool(flags & HEATING)
    return n


def observed_reheats(samples: Sequence[Sample], day_start: float, now: float, *,
                     all_events: bool = False) -> list[dict[str, float | bool]]:
    """Bounded observed DHW activity, without filling gaps or using Recorder holds.
    #1570: a few minutes of heating without a matching tank report stay in the run."""
    events: list[dict[str, float | bool]] = []
    last: float | None = None                    # last minute of heating
    for ts, _temp, flags in samples:
        if not day_start <= ts <= now:
            continue
        if not flags & HEATING:
            last = None
            continue
        if not observed(flags) or flags & DEFROSTING:
            if last is not None and ts - last <= 2 * STEP_S and ts - events[-1]["last_ts"] <= UNREPORTED_S:
                last = ts
            else:
                last = None
            continue
        auxiliary = bool(flags & HEATER)
        if last is None or ts - last > 2 * STEP_S or auxiliary != events[-1]["auxiliary"]:
            events.append({"first_ts": ts, "last_ts": ts, "auxiliary": auxiliary})
        else:
            events[-1]["last_ts"] = ts
        last = ts
    return events if all_events else events[-6:]


def last_observed_reheat(samples: Sequence[Sample], since: float, before: float) -> dict[str, float | bool] | None:
    """Find the last observed heating segment in the earlier, ordered cache.

    Search backwards instead of rebuilding a week's timeline on every publish.
    Starting at the nearest interruption preserves the existing segmentation
    rules, including auxiliary-heater changes and unreported tank samples.
    This is activity evidence, not proof of a completed reheat.
    """
    lower = bisect_left(samples, since, key=lambda row: row[0])
    upper = bisect_left(samples, before, key=lambda row: row[0])
    for i in range(upper - 1, lower - 1, -1):
        if not observed(samples[i][2]) or samples[i][2] & (HEATING | DEFROSTING) != HEATING:
            continue
        start = i
        while start > lower and samples[start - 1][2] & HEATING and samples[start][0] - samples[start - 1][0] <= 2 * STEP_S:
            start -= 1
        return observed_reheats(samples[start:i + 1], since, samples[i][0])[-1]
    return None


def usage(samples: Sequence[Sample], litres: float, day_start: float, *, week_start: float,
          size: Callable[[list[dict[str, Any]], float], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Today (from ``day_start``) and the standing loss over the week.

    ``size`` gives the draws the heat a later reheat measured (#1585). A draw
    without that is provisional: the sensor sees that water was drawn, not how much."""
    week = [s for s in samples if s[0] >= week_start]
    found = draws(week, litres)
    loss = standing_loss(week, found)
    loss_kw = kwh(loss["k_per_h"], litres) if loss else None
    seen = round(sum(d["kwh"] for d in found if d["onset_ts"] >= day_start), 2)
    if size is not None and loss_kw is not None:
        found = size(found, loss_kw * 24.0)
    today = [d for d in found if d["onset_ts"] >= day_start]
    today_s = [s for s in week if s[0] >= day_start]
    drawn = round(sum(d["kwh"] for d in today), 2)
    return {
        "kwh_drawn": drawn,
        # An energy meter may not run backwards when a draw turns out smaller.
        "kwh_counter": max(drawn, seen),
        "draws_provisional": sum(not d.get("measured") for d in today) if size is not None else 0,
        "draws_today": len(today),
        "litres_40_today": sum(d["litres_40"] for d in today),
        "draws": today,
        "draws_week": len(found),
        "last_draw_ts": found[-1]["onset_ts"] if found else None,
        "kwh_drawn_week": round(sum(d["kwh"] for d in found), 2),
        "reheats_today": reheats(today_s),
        "standing_loss_k_per_h": loss["k_per_h"] if loss else None,
        "standing_loss_kwh_day": round(loss_kw * 24.0, 2) if loss_kw is not None else None,
        "standing_loss_tank_c": loss["tank_mean_c"] if loss else None,
        "standing_loss_hours": loss["hours"] if loss else 0.0,
        "hp_max_tank_c": hp_max(week),
        "hp_max_proven_tank_c": hp_max(week, proven=True),     # #2042: only this allows more than the own setting
        "tank_c": week[-1][1] if week else None,
        "litres": litres,
    }
