"""#1530: size the draws by the heat the next reheat put back.

One sensor halfway up a stratified tank sees when water is drawn, not how
much: a small draw barely moves it, a large one leaves it in cold water
while the top is still hot. Between two full reheats the tank ends equally
mixed, so the heat measured in between is what was drawn plus what was lost:

    drawn = heat in + stored at the first end - stored at the second end - loss

The draws found in that period share that heat, so their times stay as
measured. A period without a detected draw, with a heater, an
unmeasured run or an implausible factor keeps the sensor's own sizes.

#1614: a hand wash or a dish wash moves the sensor less than a draw has to.
When the heat is far more than the detected draws explain, the half hours in
which the tank fell faster than its standing loss are uses as well.

#1668: cold water comes in below, so the sensor stays in hot water until about
half the tank is used. A shower in that first half moves it a kelvin or two,
whatever its size; the shower that brings the cold layer to the sensor got the
heat of both. The first half is therefore shared by the falls before the cold
layer, each counted up to ``HOT_K``, and only the rest by the falls after it.
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

from . import dhw_tank as tank

FULL_WITHIN_K = 5.0            # a reheat this close to the warmest one mixes the whole tank
MAX_PERIOD_S = 3 * 86400
FACTOR = (0.3, 5.0)            # outside this the balance itself is not credible
MISSED = 2.0                   # above this the sensor missed uses
SLOT_S = 1800
SMALL_K = 0.25                 # a fall per half hour on top of the standing loss
FRONT_K = 8.0                  # this far below a full tank the cold layer has reached the sensor
HOT_K = 2.0                    # a larger fall before that is the layer coming near, not more water
END_AGE_S = 2 * tank.STEP_S


def first_observation(samples: Sequence[tank.Sample]) -> float:
    """Before the first modern marker, preserve explicitly historical estimates."""
    return next((ts for ts, _, f in samples if f & tank.OBSERVED), float("inf"))


def calibration_samples(samples: Sequence[tank.Sample]) -> list[tank.Sample]:
    """Use genuine modern rows; retain older, explicitly historical estimates."""
    since = first_observation(samples)
    return [s for s in samples if s[0] < since or tank.observed(s[2])]


def ends(
    samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]],
) -> list[tuple[Mapping[str, Any], float | None]]:
    """The tank temperature each run ended with; None without a fresh sample."""
    out: list[tuple[Mapping[str, Any], float | None]] = []
    for run in runs:
        end = float(run["end_ts"])
        i = bisect_right(samples, end, key=lambda s: s[0]) - 1
        fresh = i >= 0 and end - samples[i][0] <= END_AGE_S
        out.append((run, samples[i][1] if fresh else None))
    return out


def _covered(samples: Sequence[tank.Sample], start: float, end: float) -> bool:
    """No hole in which a draw could have been missed."""
    a = bisect_right(samples, start, key=lambda s: s[0])
    b = bisect_right(samples, end, key=lambda s: s[0])
    window = samples[a:b]
    times = [start, *(s[0] for s in window), end]
    if not all(y - x <= tank.GAP_S for x, y in pairwise(times)):
        return False
    # Missing or held observations around a possible stall are not evidence
    # of a draw, nor proof that all the heat went into earlier draws. Block
    # attribution when two genuine reports bracket a long, slow-rise gap.
    # A sparse but steadily rising trace still supports the historical heat
    # balance; the during-reheat detector independently requires continuity.
    run: list[tank.Sample] = []
    for row in [*window, (0.0, 0.0, 0)]:
        if row[2] & tank.HEATING:
            run.append(row)
            continue
        reports = [(ts, temp) for ts, temp, f in run if f & tank.OBSERVED and not f & tank.HOURLY]
        if any(t2 - t1 >= tank.STALL_S and (v2 - v1) / (t2 - t1) * 60 < tank.RISE_K_MIN
               for (t1, v1), (t2, v2) in pairwise(reports)):
            return False
        run = []
    return True


def _small(samples: Sequence[tank.Sample], start: float, end: float, draws: Sequence[Mapping[str, Any]],
           loss_kph: float, litres: float) -> list[dict[str, Any]]:
    """The half hours outside the draws in which the tank fell faster than by standing."""
    busy = tank.busy_ranges((d["ts"] - tank.STEP_S, d["end_ts"] + tank.STEP_S) for d in draws)
    since = first_observation(samples)
    slots: dict[int, list[float]] = {}
    prev: tank.Sample | None = None
    a = bisect_right(samples, start, key=lambda s: s[0])
    last_defrost = float("-inf")
    for row in samples[a:bisect_right(samples, end, key=lambda s: s[0])]:
        ts, temp, flags = row
        if flags & tank.DEFROSTING:
            last_defrost = ts
        if (ts - start <= tank.SETTLE_S or flags & tank.HEATING or ts - last_defrost < tank.SETTLE_S
                or tank.in_busy_ranges(busy, ts) or (ts >= since and not tank.observed(flags))):
            prev = None
            continue
        if prev is not None and ts - prev[0] <= (tank.OBSERVED_GAP_S if ts >= since else tank.GAP_S):
            fall = prev[1] - temp - loss_kph * (ts - prev[0]) / 3600
            slot = slots.setdefault(int(ts // SLOT_S), [prev[0], ts, 0.0])
            slot[1], slot[2] = ts, slot[2] + fall
        prev = row
    return [{"ts": first, "onset_ts": first, "end_ts": last, "k": round(k, 1), "kwh": tank.kwh(k, litres), "small": True}
            for first, last, k in slots.values() if k >= SMALL_K]


def weak_use_candidates(samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]],
                        loss_kph: float | None, day_start: float) -> list[dict[str, float]]:
    """Diagnostic-only windows of a weak, unusually fast high-temperature fall.

    No quantity or shower count follows from this: stratification, mixing and
    sensor steps can mimic small uses. These windows must never enter learning
    or reserve calculations; two of them only prove that someone is home
    (``someone_home``). Only continuous direct observations qualify.
    """
    if loss_kph is None:
        return []
    out: list[dict[str, float]] = []
    busy = tank.busy_ranges((d["ts"] - tank.STEP_S, d["end_ts"] + tank.LAG_S) for d in draws)
    window: list[tuple[float, float]] = []
    last_heat = last_defrost = float("-inf")
    for ts, temp, flags in samples:
        if flags & tank.HEATING and not flags & tank.DEFROSTING:
            last_heat = ts
        if flags & tank.DEFROSTING:
            last_defrost = ts
        if (ts < day_start or not tank.observed(flags) or flags & tank.HEATING
                or temp < 45.0 or ts - max(last_heat, last_defrost) < tank.SETTLE_S or not 0 <= ts - last_heat <= 86400
                or tank.in_busy_ranges(busy, ts)):
            window = []
            continue
        if window and ts - window[-1][0] > tank.OBSERVED_GAP_S:
            window = []
        window = [(a, v) for a, v in window if ts - a <= SLOT_S]
        window.append((ts, temp))
        start, top = window[0]
        duration = ts - start
        fall = top - temp
        if (duration < 900 or not max(0.35, 3 * loss_kph * duration / 3600) <= fall < tank.MIN_DRAW_K
                or sum(a[1] > b[1] for a, b in pairwise(window)) < 2):
            continue
        if out and start <= out[-1]["end_ts"]:
            out[-1]["end_ts"] = ts
            out[-1]["fall_k"] = max(out[-1]["fall_k"], round(fall, 2))
        else:
            out.append({"start_ts": start, "end_ts": ts, "fall_k": round(fall, 2)})
    return out[-48:]  # bounded diagnostic for the selected local day


def someone_home(samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]],
                 loss_kph: float | None, since: float) -> bool:
    """#1735: a day of only washbasins draws too little for a detected draw, but someone is home."""
    # shortcut: one fall can be the tank settling after a reheat, so two are needed; a flow meter would settle it.
    return len(weak_use_candidates(samples, draws, loss_kph, since)) >= 2


def home_days(samples: Sequence[tank.Sample], draws: Sequence[dict[str, Any]],
              bounds: Mapping[str, tuple[float, float]]) -> set[str]:
    """#1820: the dates in ``bounds`` (their first and last moment) without a draw but with small uses."""
    loss = tank.standing_loss(samples, draws)
    out = set()
    for day, (first, end) in bounds.items():
        if loss and not any(first <= (d.get("onset_ts") or d["ts"]) < end for d in draws):
            # the day before too: a fall only counts after a known reheat
            a, b = (bisect_left(samples, at, key=lambda s: s[0]) for at in (first - 86400, end))
            if someone_home(samples[a:b], draws, loss["k_per_h"], first):
                out.add(day)
    return out


def _shares(mine: Sequence[Mapping[str, Any]], samples: Sequence[tank.Sample], start: float, top: float,
            loss_kph: float) -> list[tuple[float, float]]:
    """Each draw's fall (K) before and after the cold layer reached the sensor."""
    out = []
    for d in mine:
        temp, flags = samples[bisect_right(samples, d["ts"], key=lambda s: s[0]) - 1][1:]
        level = top - loss_kph * (d["ts"] - start) / 3600 - FRONT_K
        hot = 0.0 if flags & tank.HEATING else min(d["k"], max(0.0, temp - level))
        out.append((hot, d["k"] - hot))
    return out


def reconcile(draws: Sequence[dict[str, Any]], samples: Sequence[tank.Sample], runs: Sequence[Mapping[str, Any]],
              litres: float, loss_kwh_day: float | None) -> list[dict[str, Any]]:
    """``draws`` with the energy corrected where a full period allows it."""
    out = [dict(d) for d in draws]
    if loss_kwh_day is None:
        return out
    found = ends(calibration_samples(samples), runs)
    known = [t for _, t in found if t is not None]
    if not known:
        return out
    # A disinfection run is hotter than an ordinary one: compare with the median.
    usual = sorted(known)[len(known) // 2]
    full = [i for i, (_, t) in enumerate(found) if t is not None and t >= usual - FULL_WITHIN_K]
    for a, b in pairwise(full):
        first, second = float(found[a][0]["end_ts"]), float(found[b][0]["end_ts"])
        heat = [found[i][0].get("kwh") for i in range(a + 1, b + 1)]
        plain = all(found[i][0].get("compressor_only") for i in range(a + 1, b + 1))
        mine = [d for d in out if first <= d["onset_ts"] < second]
        seen = sum(d["kwh"] for d in mine)
        if (not plain or any(k is None or k <= 0 for k in heat)
                or second - first > MAX_PERIOD_S or not _covered(samples, first, second)):
            continue
        stored = tank.kwh(float(found[a][1] or 0) - float(found[b][1] or 0), litres)
        drawn = sum(float(k or 0) for k in heat) + stored - loss_kwh_day * (second - first) / 86400
        top, kph = float(found[a][1] or 0), loss_kwh_day / tank.kwh(1.0, litres) / 24
        half = tank.kwh(top - tank.MAINS_C, litres) / 2
        front = min((d["ts"] for d, (_, cold) in zip(mine, _shares(mine, samples, first, top, kph), strict=True)
                     if cold > 0 and drawn > half), default=first)
        small = [d for d in _small(samples, first, second, mine, kph, litres)
                 if drawn > MISSED * seen or d["ts"] < front]
        mine += small
        seen += sum(d["kwh"] for d in small)
        if seen <= 0 or drawn < FACTOR[0] * seen or drawn > max(FACTOR[1] * seen, half):
            continue
        shares = _shares(mine, samples, first, top, kph)
        # Without a cold layer at the sensor, or with less than half a tank drawn, one rate fits all.
        split = drawn > half and all(sum(x) > 0 for x in zip(*shares, strict=True))
        if split:
            shares = [(min(above, HOT_K), below) for above, below in shares]
        hot, cold = (sum(x) for x in zip(*shares, strict=True))
        for d, (above, below) in zip(mine, shares, strict=True):
            energy = (half * above / hot + (drawn - half) * below / cold if split
                      else drawn * (above + below) / (hot + cold))
            # The later reheat is new evidence, not information available at
            # the original draw time. Preserve its provisional estimate for an
            # as-of replay. A recovered small use was not previously detected.
            d.update(reconciled_at=second, inferred_kwh=None if d.get("small") else d["kwh"],
                     kwh=round(energy, 2), litres_40=round(tank.litres_40(energy)), measured=True)
        out += small
    return sorted(out, key=lambda d: d["ts"])
