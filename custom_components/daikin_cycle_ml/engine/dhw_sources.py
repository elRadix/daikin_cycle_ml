"""Which power heated the tank: own solar, the battery or the grid, minute by minute.

The energy meters count kWh. The energy between two readings is spread evenly over
the time between them, so a meter that steps 0.1 kWh still gives the power of a slot.
A step after a long silence belongs to its last half hour. A meter that does not change
used nothing; a meter without a reading is unknown, and so is all that depends on it.
The heat pump gets the same mix as the whole house, or solar first when the user chose
that (``solar_share``): a division over the sources, not a measurement.
Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

SLOT_S = 300.0
SPREAD_S = 1800.0
MISSING_S = 900.0           # a restart of Home Assistant leaves a gap this short
RESET = 0.9                 # a counter that falls below this part of its value started again
NAMES = ("hp", "solar", "import", "export", "b_in", "b_out")

Steps = list[tuple[float, float, float]]          # (from, to, kWh)


def steps(points: Sequence[tuple[float, float | None]]) -> Steps:
    """The energy between the readings of one meter; an outage is spread over its whole gap."""
    out: Steps = []
    last: tuple[float, float] | None = None
    gap: float | None = None
    for ts, value in points:
        if value is None:
            gap = ts if gap is None else gap
            continue
        if last is not None and ts > last[0]:
            used = value - last[1] if value >= last[1] else value if value < last[1] * RESET else 0.0
            if used > 0:
                out.append((max(last[0], (ts if gap is None else gap) - SPREAD_S), ts, used))
        last, gap = (ts, value), None
    return out


def covers(points: Sequence[tuple[float, float | None]], start: float, end: float) -> bool:
    """The meter gave readings from start to end. A value that stays the same is a reading; an outage is not."""
    missing, known, at = 0.0, False, start
    for ts, value in [*points, (end, None)]:
        if ts > at:
            missing += 0.0 if known else min(ts, end) - at
            at = min(ts, end)
        known = value is not None
    return end > start and missing < end - start and missing <= MISSING_S


def between(found: Steps, a: float, b: float) -> float:
    return sum(kwh * (min(b, t1) - max(a, t0)) / (t1 - t0) for t0, t1, kwh in found if t1 > a and t0 < b)


def split(row: Mapping[str, float], *, first: bool) -> tuple[float, float, float]:
    """(direct solar, battery, grid) kWh of the heat pump in one slot."""
    hp = row["hp"]
    kept = max(0.0, row["solar"] - row["export"])
    charge = min(row["b_in"], kept)
    sun, battery = kept - charge, row["b_out"]
    if first:
        direct = min(hp, sun)
        stored = min(hp - direct, battery)
        return direct, stored, hp - direct - stored
    grid = max(0.0, row["import"] - (row["b_in"] - charge))
    house = sun + battery + grid
    if house <= 0:
        return 0.0, 0.0, hp
    return hp * sun / house, hp * battery / house, hp * grid / house


def run(found: Mapping[str, Steps], start: float, end: float, *, first: bool, unknown: Collection[str] = ()) -> dict[str, Any] | None:
    """The kWh of one run, slot by slot; None while the heat pump meter shows nothing.
    ``unknown`` names the meters without readings: what they would tell stays None."""
    total = {"hp": 0.0, "solar": 0.0, "direct": 0.0, "battery": 0.0, "grid": 0.0}
    ts = start
    while ts < end:
        to = min(end, ts + SLOT_S)
        row = {name: between(found.get(name, []), ts, to) for name in NAMES}
        parts = split(row, first=first)
        for name, kwh in zip(total, (row["hp"], row["solar"], *parts), strict=True):
            total[name] += kwh
        ts = to
    if total["hp"] <= 0 or "hp" in unknown:
        return None
    lost = {"solar"} & set(unknown)
    if set(unknown) - ({"import"} if first else set()):
        lost |= {"direct", "battery", "grid"}
    return {"start_ts": start, "end_ts": end, "kwh": {name: None if name in lost else round(kwh, 2) for name, kwh in total.items()}}
