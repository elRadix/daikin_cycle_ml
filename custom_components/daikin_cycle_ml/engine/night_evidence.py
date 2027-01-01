"""Heat pump observations. Never used as a control input."""
from __future__ import annotations

import math
from bisect import bisect_right
from itertools import pairwise
from statistics import median
from typing import Any

H = 3600
Trace = list[tuple[float, ...]]
Report = dict[str, Any]


def summary(values: list[float]) -> Report:
    return {"n": len(values), "median": round(median(values), 3) if values else None}


def reconcile(rows: dict[str, Trace], start: float, end: float) -> Report:
    """Compare bounded counter deltas. A reset invalidates that source."""
    def delta(key: str) -> float | None:
        series = rows.get(key, [])
        if key == "unit" and series:
            # Drop a transient unavailable state only when the counter
            # resumes unchanged within 60 seconds of the outage.
            clean: Trace = []
            gap = None
            for stamp, value in series:
                if not math.isfinite(value):
                    gap = stamp if gap is None else gap
                    continue
                if gap is not None and (not clean or stamp - gap > 60 or clean[-1][1] != value):
                    return None
                clean.append((stamp, value))
                gap = None
            series = clean if gap is None else []
        if key in ("compressor_starts_today", "buh_kwh"):
            series = [p for p in series if p[0] >= start]
        # A nonzero first daily observation is not evidence of a reset.
        # Do not publish an exact daily-start comparison without a zero anchor.
        if key == "compressor_starts_today" and series and series[0][1] != 0:
            return None
        if (len(series) < 2 or any(not math.isfinite(p[1]) for p in series) or series[0][0] > start + (300 if key != "unit" and series[0][1] == 0 else 0) or series[-1][0] > end
                or any(b[1] < a[1] for a, b in pairwise(series))):
            return None
        return series[-1][1] - series[0][1]

    unit = delta("unit")
    edges = rows.get("compressor_running", [])
    observed = sum(a[1] == 0 and b[1] == 1 for a, b in pairwise(edges))
    native = delta("compressor_starts_today")
    agree = bool(edges and all(p[1] in (0, 1) for p in edges) and edges[0][0] <= start and observed == unit)
    power = rows.get("buh_w", [])
    energy = delta("buh_kwh")
    integral = None
    if power and all(p[1] >= 0 for p in power) and power[0][0] <= start and power[-1][1] == 0:
        integral = round(sum((b[0] - max(a[0], start)) * a[1] for a, b in pairwise(power)
                             if b[0] > start) / (1000 * H), 4)
    defrost = rows.get("defrost_active", [])
    active_times = [p[0] for p in defrost]
    # A stage change or repeated power sample is not a new heater start.
    inside = sum(
        1 for previous, current in pairwise(power)
        if previous[1] == 0 and current[1] > 0 and start <= current[0] <= end
        and (i := bisect_right(active_times, current[0]) - 1) >= 0 and defrost[i][1] == 1
    )
    return {"buh_steps_starting_in_defrost": inside if defrost else None, "unit_interrupted": any(not math.isfinite(p[1]) for p in rows.get("unit", [])),
            "unit_delta": unit, "native_delta": native, "observed_starts": observed if edges else None,
            "confirmed_starts": observed if agree else None,
            "native_excess": native - observed if agree and native is not None else None,
            "buh_meter_kwh": energy, "buh_reported_power_kwh": integral,
            "buh_difference_kwh": round(integral - energy, 4) if integral is not None and energy is not None else None}


def analyse(rows: dict[str, Trace], start: float, end: float) -> Report:
    """Compare equipment signals on a common five-minute clock, without filling long gaps."""
    axis = list(range(int(start), int(end), 300))

    def grid(name: str, column: int = 1, age: int = 1200) -> list[float | None]:
        points = rows.get(name, [])
        times = [p[0] for p in points]
        values: list[float | None] = []
        for t in axis:
            i = bisect_right(times, t) - 1
            values.append(points[i][column] if i >= 0 and math.isfinite(points[i][column]) and t - times[i] <= age else None)
        return values

    signals = {k: grid(k, age=86400) for k in ("defrost_active", "dhw_active", "heating_active", "offset")}
    # Count observed rising edges, including multiple cycles in one grid interval.
    modes = ("defrost_active", "dhw_active")
    starts = {key: [b[0] for a, b in pairwise(rows.get(key, []))
                    if a[1] == 0 and b[1] == 1 and start <= b[0] < end] for key in modes}
    # Unknown states also invalidate a window, but never count as a start.
    blocked = sorted(p[0] for key in modes for p in rows.get(key, []) if p[1] != 0)

    def clear(first: int, last: int, until: float | None = None) -> bool:
        stop = axis[last] if until is None else until
        return (all(v == 0 for key in modes for v in signals[key][first:last+1])
                and bisect_right(blocked, axis[first]) == bisect_right(blocked, stop))

    events: dict[str, list[int]] = {}
    water, speed = grid("lwt"), grid("rps")
    drops = [i for i in range(6, len(axis)) if signals["heating_active"][i] == 1
             and clear(i-6, i)
             and (w0 := water[i-6]) is not None and (w := water[i]) is not None and w0 - w >= 2
             and (s0 := speed[i-6]) is not None and (s := speed[i]) is not None and s0 - s >= 5]
    events["modulation"] = [i for i in drops if i-1 not in drops]
    offsets = signals["offset"]
    events["offset_change"] = [i for i in range(1, len(axis)) if offsets[i] is not None
                              and offsets[i-1] is not None and offsets[i] != offsets[i-1]]
    # A weaker, earlier signal must be assessed against later measured drops.
    warnings = [i for i in range(3, len(axis)) if signals["heating_active"][i] == 1
                and clear(i-3, i)
                and (before := speed[i-3]) is not None and (current := speed[i]) is not None
                and before - current >= 6 and current <= 22]
    scored = [i for i in warnings if i+6 < len(axis) and i-1 not in warnings and clear(i, i+6)
              and None not in water[i-3:i+7] and None not in speed[i-3:i+7]]
    leads = [5.0 * (next_event - i) for i in scored
             if (next_event := next((j for j in events["modulation"] if i < j <= i+6), None)) is not None]
    risk = [key for key, times in starts.items() if times and end - times[-1] < H]
    counts = {key: len(times) for key, times in starts.items()}
    counts.update({key: len(indices) for key, indices in events.items()})
    return {"modulation_warning": bool(axis and len(axis)-1 in warnings and clear(len(axis)-1, len(axis)-1, end)),
            "warnings_scored": len(scored), "lead_minutes": summary(leads),
            "offset_unchanged_during_drop": [len(set(offsets[i-6:i+1])) == 1 if None not in offsets[i-6:i+1] else None
                                               for i in events["modulation"][-12:]],
            "modulation_times": [axis[i] for i in events["modulation"][-12:]],
            "recent_disturbances": risk, "event_counts": counts,
            "first_modulation_ts": axis[drops[0]] if drops else None, "control_authority": False}
