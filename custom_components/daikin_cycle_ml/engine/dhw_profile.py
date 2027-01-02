"""#651 phase 2: the household's hot-water pattern, learned from the tank.

Pure (no Home Assistant imports).

Phase 2, learn the pattern:

- Every draw found in the tank series (``dhw_tank.draws``) is put in a
  30-min slot of its local weekday. A day counts only when the series
  covers most of it (``MIN_COVER``); a covered day without a single draw
  is an *away* day and is not learned from (holiday, weekend away), unless
  small uses show that someone was home: then it is a day of little use.
- Per weekday and slot: the weighted mean of the energy drawn (kWh), the
  chance of a draw (``p``) and the energy of a draw when there is one.
  Weeks weigh ``WEEK_DECAY`` per week of age over ``WEEKS`` weeks, so one
  odd week does not dominate.
- Confidence per slot from the days learned on that weekday; no profile
  (and no advice) before ``MIN_DAYS`` learned days (#645 advice-first).
"""
from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from itertools import pairwise
from typing import Any

from . import dhw_tank as tank

SLOT_S = 1800
SLOTS = 48
WEEKS = 8
WEEK_DECAY = 0.8
MIN_COVER = 0.8          # share of a day's minutes the series must cover
MIN_DAYS = 7
CONF = ((6, "high"), (3, "medium"), (0, "low"))
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

Day = tuple[str, int]    # (local date, weekday 0 = Monday)


def _conf(n: int) -> str:
    return next(c for lim, c in CONF if n >= lim)


def days_of(samples: Sequence[tuple[float, float, int]], day_of: Callable[[float], Day],
            step_s: int = 60, *, zone: dt.tzinfo = dt.UTC) -> dict[str, tuple[int, float]]:
    """Local date -> (weekday, share of the day the series covers)."""
    count: dict[str, list[Any]] = {}
    modern = False
    for ts, _t, flags in samples:
        d, wd = day_of(ts)
        c = count.setdefault(d, [wd, 0])
        modern |= bool(flags & tank.OBSERVED)
        if not modern or tank.observed(flags):
            c[1] += 1
    out: dict[str, tuple[int, float]] = {}
    for d, (wd, n) in count.items():
        first, end = _day_bounds(dt.date.fromisoformat(d), zone)
        out[d] = (int(wd), min(1.0, n * step_s / (end - first)))
    return out


def history_start(today: dt.date, zone: dt.tzinfo) -> float:
    """Start of the previous WEEKS * 7 complete local dates, including DST."""
    return _day_bounds(today - dt.timedelta(weeks=WEEKS), zone)[0]


def week_age(today: dt.date, day: str) -> int:
    """Yesterday through seven days ago are the newest completed week."""
    return ((today - dt.date.fromisoformat(day)).days - 1) // 7


def _day_bounds(day: dt.date, zone: dt.tzinfo) -> tuple[float, float]:
    first = dt.datetime.combine(day, dt.time(), zone).timestamp()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), zone).timestamp()
    return first, end


def _pattern(days: Sequence[tuple[str, float]], by_day: Mapping[str, Sequence[tuple[int, float]]]) -> dict[str, Any]:
    """Weighted draws per half hour over these days."""
    wsum = sum(w for _, w in days)
    slots: dict[int, list[float]] = {}               # slot -> [weighted kWh, weighted hits]
    for day, w in days:
        seen: dict[int, float] = {}
        for s, k in by_day.get(day, ()):
            seen[s] = seen.get(s, 0.0) + k
        for s, k in seen.items():
            acc = slots.setdefault(s, [0.0, 0.0])
            acc[0] += w * k
            acc[1] += w
    rows: list[dict[str, Any]] = [{"slot": s, "time": f"{s // 2:02d}:{(s % 2) * 30:02d}", "kwh": round(k / wsum, 2),
             "p": round(h / wsum, 2), "kwh_draw": round(k / h, 2)}
            for s, (k, h) in sorted(slots.items())]
    totals = sorted(sum(k for _, k in by_day.get(day, ())) for day, _ in days)
    return {"days": len(days), "confidence": _conf(len(days)),
            "kwh_day": round(sum(float(r["kwh"]) for r in rows), 2),
            "kwh_high": round(totals[math.ceil(0.75 * len(totals)) - 1], 2),      # enough for three of four such days
            "slots": rows}


def profile(draws: Sequence[Mapping[str, Any]], covered: Mapping[str, tuple[int, float]],
            day_of: Callable[[float], Day], slot_of: Callable[[float], int], *, today: str,
            week_of: Callable[[str], int], home: Collection[str] = ()) -> dict[str, Any]:
    """The weekly profile from ``draws`` over the covered days.

    ``home``: dates without a draw on which small uses were seen (#1820).

    ``week_of(date)`` is the age of a date in whole weeks (0 = this week);
    ``today`` is excluded (still open)."""
    by_day: dict[str, list[tuple[int, float]]] = {}
    for d in draws:          # the onset: the reference of a 0.5 K series can be an hour older
        at = float(d.get("onset_ts") or d["ts"])
        by_day.setdefault(day_of(at)[0], []).append((slot_of(at), float(d["kwh"])))
    learned: list[tuple[str, int, float]] = []          # (date, weekday, weight)
    away: list[str] = []
    for day, (wd, share) in sorted(covered.items()):
        age = week_of(day)
        if day >= today or share < MIN_COVER or age >= WEEKS:      # ISO dates: today and later are open
            continue
        if not by_day.get(day) and day not in home:
            away.append(day)
            continue
        learned.append((day, wd, WEEK_DECAY ** age))
    ready = len(learned) >= MIN_DAYS
    out: dict[str, Any] = {"days": len(learned), "away_days": away[-14:], "ready": ready,
                           "reason": None if ready else ("no_draws" if away and not learned else "few_days"),
                           "weekdays": {}}
    for wd in range(7):
        days = [(day, w) for day, d_wd, w in learned if d_wd == wd]
        if any(day in by_day for day, _ in days):       # no pattern without a draw
            out["weekdays"][WEEKDAYS[wd]] = _pattern(days, by_day)
    # #1548: a weekday needs three weeks before it stands on its own. Until then
    # the planner also uses the other days of the same kind.
    out["similar"] = {kind: _pattern(days, by_day) for kind, weekend in (("workday", False), ("weekend", True))
                      if (days := [(day, w) for day, wd, w in learned if (wd >= 5) is weekend])
                      and any(day in by_day for day, _ in days)}
    return out


def quiet_weekdays(
    samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]], today: dt.date, zone: dt.tzinfo,
) -> dict[str, int]:
    """Repeat no-draw days with near-complete, explicitly observed telemetry.

    Legacy/interpolated days are not positive evidence. Mixed weekdays are
    never deemed quiet; a single known draw even on a partial day is enough
    to leave the quiet classification unproven.
    """
    oldest = today - dt.timedelta(weeks=WEEKS)
    by_day: dict[dt.date, set[float]] = {}
    for ts, _temp, flags in samples:
        day = dt.datetime.fromtimestamp(ts, zone).date()
        if oldest <= day < today and tank.observed(flags):
            by_day.setdefault(day, set()).add(ts)
    contradicted: set[int] = set()
    for draw in draws:
        onset = float(draw.get("onset_ts") or draw["ts"])
        first = max(oldest, dt.datetime.fromtimestamp(onset, zone).date())
        last = min(today - dt.timedelta(days=1), dt.datetime.fromtimestamp(draw.get("end_ts", onset), zone).date())
        # A use crossing midnight contradicts both weekdays, even if its
        # inferred event is booked entirely on the onset day.
        contradicted.update((first + dt.timedelta(days=i)).weekday() for i in range((last - first).days + 1))
    quiet: Counter[str] = Counter()
    for day, samples_at in by_day.items():
        if day.weekday() in contradicted:
            continue
        first_ts, end = _day_bounds(day, zone)
        times = [first_ts, *sorted(samples_at), end]
        if len(samples_at) * tank.STEP_S < 0.98 * (end - first_ts):
            continue
        if any(b - a > 2 * tank.STEP_S for a, b in pairwise(times)):
            continue
        quiet[WEEKDAYS[day.weekday()]] += 1
    return dict(quiet)


def absent(samples: Sequence[tank.Sample], last_draw: float | None, now: float) -> bool:
    """A rolling quiet day needs actual observations, including both ends."""
    start = now - 86400
    if last_draw is not None and last_draw >= start:
        return False
    observed = [ts for ts, _, flags in samples if start <= ts <= now and tank.observed(flags)]
    return (len(observed) >= MIN_COVER * 86400 / tank.STEP_S
            and observed[0] <= start + tank.STEP_S and now - observed[-1] <= 2 * tank.STEP_S
            and all(b - a <= tank.GAP_S for a, b in pairwise(observed)))
