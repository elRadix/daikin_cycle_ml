"""Observed night comfort. Never used as a control input."""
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
    inside = [a[0] for a, b in pairwise(power) if a[1] > 0 and b[0] > start
              and (i := bisect_right(active_times, a[0]) - 1) >= 0 and defrost[i][1] == 1]
    return {"buh_steps_starting_in_defrost": len(inside) if defrost else None, "unit_interrupted": any(not math.isfinite(p[1]) for p in rows.get("unit", [])),
            "unit_delta": unit, "native_delta": native, "observed_starts": observed if edges else None,
            "confirmed_starts": observed if agree else None,
            "native_excess": native - observed if agree and native is not None else None,
            "buh_meter_kwh": energy, "buh_reported_power_kwh": integral,
            "buh_difference_kwh": round(integral - energy, 4) if integral is not None and energy is not None else None}


def analyse(rows: dict[str, Trace], start: float, end: float) -> Report:
    """Compare rooms on a common five-minute clock, without filling long gaps."""
    axis = list(range(int(start), int(end), 300))

    def grid(name: str, column: int = 1, age: int = 1200) -> list[float | None]:
        points = rows.get(name, [])
        times = [p[0] for p in points]
        values: list[float | None] = []
        for t in axis:
            i = bisect_right(times, t) - 1
            values.append(points[i][column] if i >= 0 and math.isfinite(points[i][column]) and t - times[i] <= age else None)
        return values

    rooms: list[Report] = []
    signals = {k: grid(k, age=86400) for k in ("defrost_active", "dhw_active", "heating_active", "offset", "trim")}
    water, speed = grid("lwt"), grid("rps")
    drops = [i for i in range(6, len(axis)) if signals["heating_active"][i] == 1
             and all(v == 0 for key in ("dhw_active", "defrost_active") for v in signals[key][i-6:i+1])
             and (w0 := water[i-6]) is not None and (w := water[i]) is not None and w0 - w >= 2
             and (s0 := speed[i-6]) is not None and (s := speed[i]) is not None and s0 - s >= 5]
    events = {key: [i for i in range(1, len(axis)) if signals[key][i] == 1 and signals[key][i-1] == 0]
              for key in ("defrost_active", "dhw_active")}
    events["modulation"] = [i for i in drops if i-1 not in drops]
    offsets = signals["offset"]
    events["trim_applied"] = [i for i in range(1, len(axis)) if offsets[i] is not None
                              and offsets[i-1] is not None and offsets[i] != offsets[i-1]]
    # A weaker, earlier signal must be assessed against later measured drops.
    warnings = [i for i in range(3, len(axis)) if signals["heating_active"][i] == 1
                and signals["dhw_active"][i] == signals["defrost_active"][i] == 0
                and (before := speed[i-3]) is not None and (current := speed[i]) is not None
                and before - current >= 6 and current <= 22]
    scored = [i for i in warnings if i+6 < len(axis) and i-1 not in warnings
              and None not in water[i-3:i+7] and None not in speed[i-3:i+7]]
    leads = [5.0 * (next_event - i) for i in scored
             if (next_event := next((j for j in events["modulation"] if i < j <= i+6), None)) is not None]
    for slot in range(12):
        if not rows.get(f"r{slot}"):
            continue
        temp, target, fan = grid(f"r{slot}"), grid(f"r{slot}", 2), grid(f"f{slot}", age=300)
        errors = [b-a if a is not None and b is not None else None for a, b in zip(temp, target)]
        valid = [e for e in errors if e is not None]
        high = [e for e, v in zip(errors, fan) if e is not None and v is not None and v >= 80]
        rates = [b-a for i, (a, b) in enumerate(zip(temp, temp[12:]))
                 if a is not None and b is not None and None not in temp[i:i+13]
                 and len(set(target[i:i+13])) == 1]
        impact = {}
        high_minutes = 5 * sum(x >= 1 for x in high)
        trim_pairs = [(abs(a), abs(b)) for i in events["trim_applied"] if i+12 < len(errors)
                      and (a := errors[i-1]) is not None and (b := errors[i+12]) is not None
                      and len(set(target[i-1:i+13])) == 1 and None not in errors[i-1:i+13]
                      and all(x == 0 for key in ("dhw_active", "defrost_active") for x in signals[key][i:i+13])]
        for kind, starts in events.items():
            samples = [max(window) - window[0] for i in starts if i+12 < len(errors)
                       and None not in errors[i-1:i+13] and len(set(target[i-1:i+13])) == 1
                       and (window := [v for v in errors[i-1:i+13] if v is not None])]
            impact[kind] = {**summary(samples), "predicted_loss_k": round(median(samples), 3) if len(samples) >= 3 else None}
        paired = [(x, y) for x, y in zip(errors, fan) if x is not None and y is not None]
        rooms.append({"mean_fan_pct": round(sum(y for _, y in paired) / len(paired), 1) if paired else None,
                      "fan_samples": len(paired),"slot": slot, "deficit_k": summary(valid), "high_fan_deficit_k": summary(high),
                      "warming_k_h": summary([v for v in rates if v > 0]),
                      "cooling_k_h": summary([v for v in rates if v < 0]),
                      "under_target_minutes": 5 * sum(x >= 0.5 for x in valid),
                      "trim_requested_while_cold": sum(e >= 0.5 and v > 0 for e, v in zip(errors, signals["trim"])
                                                       if e is not None and v is not None),
                      "high_fan_shortfall_minutes": high_minutes, "trim_error_reduction_k": summary([a-b for a,b in trim_pairs]),
                      "events": impact})
    outliers = []
    for row in rooms:
        peers = [r["deficit_k"]["median"] for r in rooms if r != row and r["deficit_k"]["n"] >= 12]
        if (len(peers) >= 2 and row["deficit_k"]["n"] >= 12 and row["deficit_k"]["median"] >= 1
                and median(peers) <= 0.4):
            outliers.append(row["slot"])
    risk = [k for k, starts in events.items() if starts and k in ("defrost_active", "dhw_active")
            and axis[-1] - axis[starts[-1]] < H]
    return {"modulation_warning": bool(axis and len(axis)-1 in warnings),
            "warnings_scored": len(scored), "lead_minutes": summary(leads),
            "offset_unchanged_during_drop": [len(set(offsets[i-6:i+1])) == 1 if None not in offsets[i-6:i+1] else None
                                               for i in events["modulation"][-12:]],
            "modulation_times": [axis[i] for i in events["modulation"][-12:]],
            "recent_disturbances": risk, "rooms": rooms, "local_shortfall": outliers, "event_counts": {k: len(v) for k,v in events.items()},
            "first_modulation_ts": axis[drops[0]] if drops else None, "control_authority": False}
