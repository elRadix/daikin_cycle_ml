"""Does each weekday have the right hot-water runs?

Two questions, answered from what really happened, never from one odd day:

- Did the tank run cold while water was still being used, before the next run?
  Then an extra run fits just before that.
- Would the water that was left when a run started have lasted until the run after
  it? Then that run can go.

A shortage only counts when the tank had been heated as far as it is now: with a
higher target the same day may no longer run short.
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from . import dhw_balance as balance
from . import dhw_tank as tank
from .dhw_schedule import WEEKDAYS
from .dhw_stock import MIN_RUN_S, Stock

COLD_C = 38.0              # upper sensor: no warm shower any more
COLD_LOW_C = 35.0          # only a sensor halfway: below this hardly any warm water is left
LEAD_S = 3600.0            # a use this close to the next run is no reason for another run
FALL_K = 1.5               # the upper sensor falls this much in an hour: water is used
SAME_TARGET_K = 2.0
MAX_GAP_S = 3 * 86400.0
LAST = 4                   # the last four times of a weekday
SHORT_SEEN, SHORT_PART = 2, 0.6
SPARE_SEEN = 3
SPARE_KWH = 0.5            # must be left over as well
NEAR_S = 2 * 3600          # a run belongs to a scheduled time this close to it
BEFORE_S = 9000            # the extra run starts 2.5 hours before the water was missed
EVENING_S = 22 * 3600      # for the next morning: the evening before
NOON_S = 12 * 3600

Point = tuple[float, float]


def _local(ts: float, zone: dt.tzinfo) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts, zone)


def _seconds(when: dt.datetime) -> int:
    return when.hour * 3600 + when.minute * 60


def _slot(hit: float, zone: dt.tzinfo) -> tuple[dt.date, int]:
    """The day and the time an extra run would have helped."""
    when = _local(hit, zone)
    at = _seconds(when)
    if at < NOON_S:
        return when.date() - dt.timedelta(days=1), EVENING_S
    return when.date(), min(EVENING_S, (at - BEFORE_S) // 1800 * 1800)


def _missed(start: float, end: float, upper: Sequence[Point], samples: Sequence[tank.Sample],
            draws: Sequence[Mapping[str, Any]]) -> float | None:
    """When water was used after the tank had run cold; None when that did not happen."""
    above = [p for p in upper if start + tank.SETTLE_S <= p[0] < end]
    if len(above) * 3 * 3600 >= end - start - tank.SETTLE_S:
        out = next((ts for ts, temp in above if temp < COLD_C), None)
        uses = [b[0] for a, b in zip(above, above[1:], strict=False) if a[1] - b[1] >= FALL_K]
    else:
        out = next((s[0] for s in samples if start + tank.SETTLE_S <= s[0] < end and s[1] < COLD_LOW_C), None)
        uses = []
    if out is None:
        return None
    uses += [float(d["onset_ts"]) for d in draws]
    return min((ts for ts in uses if out < ts <= end - LEAD_S), default=None)


def learn(samples: Sequence[tank.Sample], draws: Sequence[Mapping[str, Any]], runs: Sequence[Mapping[str, Any]],
          upper: Sequence[Point], stock: Stock | None, loss_kph: float | None, zone: dt.tzinfo) -> dict[str, Any]:
    """What happened between the runs: ``gaps`` (ran cold or not) and ``spare`` (water left at the start of a run)."""
    away = {_local(s[0], zone).date() for s in samples if s[2] & tank.HOLIDAY}
    samples = [s for s in balance.calibration_samples(samples) if not s[2] & tank.HOURLY]
    real = [(r, end_c) for r, end_c in balance.ends(samples, runs) if float(r["end_ts"]) - float(r["start_ts"]) >= MIN_RUN_S]
    gaps: list[dict[str, Any]] = []
    spare: list[dict[str, Any]] = []
    temps = {int(s[0]) // tank.STEP_S: s[1] for s in samples}
    for (a, end_c), (b, _) in zip(real, real[1:], strict=False):
        start, stop = float(a["end_ts"]), float(b["start_ts"])
        if (not 0 < stop - start <= MAX_GAP_S or not balance._covered(samples, start, stop)
                or any(_local(start, zone).date() <= day <= _local(stop, zone).date() for day in away)):
            continue
        mine = [d for d in draws if start <= d["onset_ts"] < stop]
        hit = _missed(start, stop, upper, samples, mine)
        day, at = _slot(hit, zone) if hit is not None else (_local(start, zone).date(), None)
        gaps.append({"day": day, "from": start, "to": stop, "end_c": end_c, "hit": hit, "at": at})
        begin = float(a["start_ts"])
        start_c = temps.get(int(begin) // tank.STEP_S)
        if stock is None or loss_kph is None or start_c is None:
            continue
        top = next((t for ts, t in reversed(upper) if begin - 5400 <= ts <= begin), None)
        used = sum(float(d["kwh"]) for d in draws if begin <= d["onset_ts"] < stop)
        need = used + loss_kph * (stop - begin) / 3600 * stock.per_k + SPARE_KWH
        when = _local(begin, zone)
        spare.append({"day": when.date(), "at": _seconds(when), "enough": stock.usable(start_c, top) >= need})
    return {"gaps": gaps, "spare": spare}


def _adds(gaps: Sequence[Mapping[str, Any]], weekday: int, target_c: float | None) -> dict[str, Any] | None:
    """How often this weekday needed an extra run, at the present target and before it."""
    days: dict[dt.date, list[Mapping[str, Any]]] = {}
    for gap in gaps:
        if gap["day"].weekday() == weekday:
            days.setdefault(gap["day"], []).append(gap)
    rows: list[tuple[bool, bool, Any]] = []
    for day in sorted(days)[-LAST:]:
        short = [g for g in days[day] if g["hit"] is not None]
        # Enough water with a cooler tank is enough now as well. A shortage then says nothing about now.
        cooler = bool(short) and target_c is not None and all(
            g["end_c"] is None or g["end_c"] < target_c - SAME_TARGET_K for g in short)
        rows.append((bool(short), cooler, short[0]["at"] if short else None))
    short_rows = [r for r in rows if r[0]]
    if not short_rows:
        return None
    times = sorted(r[2] for r in short_rows)
    now = [r for r in rows if not r[1]]

    def often(found: list[Any], of: list[Any]) -> bool:
        return len(found) >= SHORT_SEEN and len(found) >= SHORT_PART * len(of)

    if often([r for r in now if r[0]], now):
        state, found, of = "add", [r for r in now if r[0]], now
    elif often(short_rows, rows):
        state, found, of = "watch", short_rows, rows
    else:
        return None
    return {"kind": state, "time_s": times[(len(times) - 1) // 2], "times": len(found), "of": len(of)}


def _covers(items: Sequence[Mapping[str, Any]], weekday: str, at: int) -> bool:
    """A scheduled run already does what the extra run would do."""
    return any(i["weekday"] in (weekday, "daily") and abs(i["time_s"] - at) <= 3 * 3600 for i in items)


def judge(facts: Mapping[str, Any] | None, items: Sequence[Mapping[str, Any]], *, target_c: float | None,
          may_drop: bool) -> list[dict[str, Any]]:
    """One row per weekday: its runs and at most one proposal."""
    facts = facts or {"gaps": [], "spare": []}
    rows: list[dict[str, Any]] = [{"weekday": name, "runs": sorted({i["time_s"] for i in items if i["weekday"] in (name, "daily")}),
             "eco": sorted({i["time_s"] for i in items if i.get("eco") and i["weekday"] == name}),
             "advice": None} for name in WEEKDAYS]
    for index, row in enumerate(rows):
        found = _adds(facts["gaps"], index, target_c)
        if found and not _covers(items, row["weekday"], found["time_s"]):
            row["advice"] = found
    if not may_drop:
        return rows
    order = [(i, at) for i, row in enumerate(rows) for at in row["runs"]]
    dropped: set[int] = set()
    for n, (index, at) in enumerate(order):
        # The proof of a run rests on the runs next to it: never propose to drop two in a row.
        if len(order) < 3 or rows[index]["advice"] or {(n - 1) % len(order), (n + 1) % len(order)} & dropped:
            continue
        seen = [s for s in facts["spare"] if s["day"].weekday() == index and abs(s["at"] - at) <= NEAR_S][-LAST:]
        if len(seen) >= SPARE_SEEN and all(s["enough"] for s in seen):
            rows[index]["advice"] = {"kind": "remove", "time_s": at, "times": len(seen), "of": len(seen)}
            dropped.add(n)
    return rows
