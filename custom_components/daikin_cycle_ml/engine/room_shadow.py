"""Read-only room diagnostics. No output is a command or qualification."""
from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from statistics import median
from typing import Any

from . import cooldown as cd

H = 3600
# Every non-closed state remains excluded. Higher values have stronger evidence.
CONTACT_CLOSED, CONTACT_MISSING, CONTACT_UNCERTAIN, CONTACT_OPEN = range(4)


def inspect_window(points: list[tuple[float, float]], outdoor: Callable[[float], float | None],
                   heating: bool = False) -> tuple[str, dict[str, Any] | None]:
    """Apply the existing night filters before fitting, and require continuity."""
    if len(points) < cd.MIN_POINTS:
        return "short", None
    if any(b[0] - a[0] > H for a, b in pairwise(points)):
        return "gap", None
    sign = 1 if heating else -1
    if any(sign * (b[1] - a[1]) < -cd.MAX_RISE_K for a, b in pairwise(points)):
        return "disturbed", None
    if sign * (points[-1][1] - points[0][1]) < cd.MIN_DROP_K:
        return "small_change", None
    outside = [outdoor(t) for t, _ in points]
    if None in outside:
        return "outdoor_missing", None
    avg = sum(v for v in outside if v is not None) / len(outside)
    if min(v for _, v in points) - avg < cd.MIN_DT_K:
        return "small_delta", None
    if not heating and cd.fit_tau(points, avg) is None:
        return "implausible", None
    return "usable", {"start": points[0][0], "points": points, "t_out": avg}


def _ventilation_reason(ventilation: dict[float, int], points: list[tuple[float, float]]) -> str:
    evidence = {ventilation.get(t, CONTACT_MISSING) for t, _ in points}
    if CONTACT_OPEN in evidence:
        return "ventilation"
    if CONTACT_UNCERTAIN in evidence:
        return "ventilation_state_unknown"
    return "ventilation_history_missing" if evidence - {CONTACT_CLOSED} else ""


def analyse(runs: list[tuple[float, float, float | None]], room: dict[float, float],
            outside: dict[float, float], tz: dt.tzinfo, now: float, ua: float | None, gains: float | None,
            step: int = H, ventilation: dict[float, int] | None = None,
            sun: set[float] | None = None) -> dict[str, Any]:
    """Only dark-hour proxies. Unknown ventilation is explicitly labelled."""
    def outdoor(t: float) -> float | None:
        return outside.get(t - t % step)
    counts: Counter[str] = Counter()
    spans = []
    windows = []
    evaluation: list[dict[str, Any]] = []
    warm = []
    buckets: dict[dt.date, list[tuple[float, float]]] = {}
    for t, v in sorted(room.items()):
        if not (math.isfinite(v) and 5 <= v <= 40 and t + step <= now):
            continue
        local = dt.datetime.fromtimestamp(t, tz)
        if cd.NIGHT_TO <= local.hour < cd.NIGHT_FROM:
            continue
        night = (local - dt.timedelta(hours=cd.NIGHT_TO)).date()
        buckets.setdefault(night, []).append((t, v))

    def measure(start: float, end: float, kw: float | None = None) -> None:
        if end - start < cd.MIN_OFF_H * H:
            spans.append((int(start), "short_span"))
            counts["short_span"] += 1
            return
        first = dt.datetime.fromtimestamp(start, tz).date() - dt.timedelta(days=1)
        last = dt.datetime.fromtimestamp(end, tz).date()
        found = False
        while first <= last:
            pts = [(t, v) for t, v in buckets.get(first, ())
                   if t >= start + cd.SETTLE_H * H and t + step <= end]
            first += dt.timedelta(days=1)
            if not pts:
                continue
            found = True
            if sun and any(t in sun for t, _ in pts):
                reason, w = "sunlight", None
            elif ventilation is not None and (excluded := _ventilation_reason(ventilation, pts)):
                reason, w = excluded, None
            elif any(b[0] - a[0] != step for a, b in pairwise(pts)):
                reason, w = "gap", None
            else:
                reason, w = inspect_window(pts, outdoor, kw is not None)
            if w and kw is None:
                windows.append(w)
            elif w and ua and gains is not None and kw is not None:
                temp = sum(v for _, v in pts) / len(pts)
                net = kw + (gains - ua * (temp - w["t_out"])) / 1000
                cap = net * (pts[-1][0] - pts[0][0]) / H / (pts[-1][1] - pts[0][1])
                if 0.1 <= cap <= 1000:
                    warm.append((pts[0][0], cap))
                else:
                    reason = "energy_balance"
            elif w:
                reason = "heat_loss_missing"
            counts[reason] += 1
            spans.append((int(pts[0][0]), reason))
        if not found:
            counts["no_night_data"] += 1
            spans.append((int(start), "no_night_data"))

    for a, b in cd.off_spans([(a, b) for a, b, _ in runs]):
        measure(a, b)
        # Longer dark intervals can validate a 12 h forecast without
        # broadening the local 21:00-07:00 model training window.
        if sun is not None and b - a >= 13 * H:
            start = math.ceil((a + cd.SETTLE_H * H) / step) * step
            points: list[tuple[float, float]] = []
            for stamp in range(start, min(int(b), start + 48 * H), step):
                t = float(stamp)
                if (t + step > b or t in sun or t not in outside or t not in room
                        or not 5 <= room[t] <= 40 or (ventilation is not None and ventilation.get(t) != CONTACT_CLOSED)):
                    points.clear()
                    continue
                points.append((t, room[t]))
                if t - points[0][0] == 12 * H:
                    evaluation.append({"start": points[0][0], "points": points})
                    break
    for a, b, kw in runs:
        if kw and math.isfinite(kw) and kw > 0:
            measure(a, b, kw)
    results = {}
    for days in (60, 180, 365):
        cutoff = now - days * 86400
        subset = [w for w in windows if w["start"] >= cutoff]
        model = cd.learn(subset, ua, tz, gains)
        heating = [c for t, c in warm if t >= cutoff]
        cold = model.get("capacity_kwh_k")
        hot = median(heating) if len(heating) >= 3 else None
        results[str(days)] = dict(nights=model["nights"], heating_runs=len(heating),
                                  cooling_capacity=cold, heating_capacity=hot,
                                  difference_pct=round(100 * abs(hot / cold - 1), 1) if cold and hot else None)
    return dict(validation=holdout(windows, ua, gains, tz, step, evaluation, outside), periods=results, reasons=dict(counts), recent=sorted(spans)[-20:],
                window_contacts_bound=ventilation is not None, step_s=step)


def holdout(windows: list[dict[str, Any]], ua: float | None, gains: float | None,
            tz: dt.tzinfo, step: int, evaluation: list[dict[str, Any]],
            outside: dict[float, float]) -> dict[str, Any]:
    """Check cooling forecasts against later, unseen nights with measured weather."""
    errors: dict[float, list[float]] = {h: [] for h in (1, 3, 6, 12)}
    if ua and gains is not None:
        ordered = sorted(windows, key=lambda w: w["start"])
        for current in [*ordered, *evaluation]:
            past = [w for w in ordered if w["points"][-1][0] <= current["start"] - 12 * H]
            fit = cd.learn(past, ua, tz, gains)
            capacity = fit.get("capacity_kwh_k")
            if not capacity:
                continue
            points = current["points"]
            predicted = points[0][1]
            for t, actual in points[1:]:
                predicted += (gains - ua * (predicted - outside[t - step])) * step / (1000 * H * capacity)
                horizon = (t - points[0][0]) / H
                if horizon in errors and (horizon == 12) == ("t_out" not in current):
                    errors[horizon].append(abs(predicted - actual))
    return {str(h): {"n": len(values), "mae_c": round(sum(values) / len(values), 3) if values else None}
            for h, values in errors.items()}
