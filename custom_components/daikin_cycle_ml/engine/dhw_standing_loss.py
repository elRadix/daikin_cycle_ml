"""Read-only, source-specific cylinder cooling reference from genuine quiet windows.

The temperature probe is not a calorimeter; this is a comparative cooling
indicator, not a diagnosis or a measured heat loss. Tank temperature bands
are comparable; ambient temperature is deliberately not assumed. No result
from this module is used for scheduling, reserve, or heating control.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from itertools import pairwise
from statistics import median
from typing import Any

KEY = "dhw_standing_loss_v1"
WINDOW_S = 3 * 3600
SETTLE_S = 1800
MAX_GAP_S = 120
MIN_DAYS = 7
HIGH_DAYS = 3
RECOVERY_DAYS = 2
FRESH_S = 72 * 3600
BAND_K = 5
# A change must clear both a relative and a meaningful absolute threshold,
# plus the installation's own baseline variability.
MIN_EXCESS_KPH = 0.15
MIN_RECOVERY_KPH = 0.08
MIN_TANK_C, MAX_TANK_C = 30.0, 65.0
Point = tuple[float, float]


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def valid_temperature(value: Any) -> bool:
    v = number(value)
    return v is not None and MIN_TANK_C <= v <= MAX_TANK_C


def estimate(points: Sequence[Point]) -> dict[str, float] | None:
    """One bounded window. Reject gaps, rapid changes and curved mixing."""
    if len(points) < WINDOW_S // 60 * 0.9:
        return None
    start, end = points[0][0], points[-1][0]
    duration = end - start
    if not WINDOW_S <= duration <= WINDOW_S + MAX_GAP_S:
        return None
    if any(not valid_temperature(v) for _, v in points):
        return None
    if any(not 0 < b[0] - a[0] <= MAX_GAP_S for a, b in pairwise(points)):
        return None
    # A coarse 0.5 K sensor is normal. Larger falls or rises in a
    # quarter-hour are more suggestive of tapping, circulation or mixing.
    j = 0
    for i, (ts, v) in enumerate(points):
        while j < i and ts - points[j][0] > 900:
            j += 1
        if abs(v - points[j][1]) > 0.6:
            return None
    n = len(points)
    x = [(t - start) / 3600 for t, _ in points]
    mean_x = sum(x) / n
    mean_v = sum(v for _, v in points) / n
    slope = sum((h - mean_x) * (v - mean_v) for h, (_, v) in zip(x, points, strict=True))
    slope /= sum((h - mean_x) ** 2 for h in x)
    if slope > 0.1 or any(abs(v - (mean_v + slope * (h - mean_x))) > 0.6
                          for h, (_, v) in zip(x, points, strict=True)):
        return None
    # Band is a comparison of the mean tank temperature. Require the
    # complete window to fit in the band plus half a coarse probe step.
    band = math.floor(mean_v / BAND_K) * BAND_K
    if min(v for _, v in points) < band - 0.5 or max(v for _, v in points) > band + BAND_K + 0.5:
        return None
    return {"start": start, "end": end, "band": float(band), "mean_c": round(mean_v, 2),
            "k_per_h": round(max(0.0, -slope), 4)}


class QuietWindow:
    """Live report buffer; a restart or missed report never invents continuity."""

    def __init__(self) -> None:
        self.points: list[Point] = []
        self.ready_at = 0.0
        self.last_report = 0.0
        self.last_tick = 0.0
        self.reason = "settling"

    def reset(self, now: float, reason: str = "settling") -> None:
        self.points = []
        self.ready_at = now + SETTLE_S
        self.last_report = self.last_tick = 0.0
        self.reason = reason

    def observe(self, now: float, report: float | None, temp: float | None,
                quiet: bool) -> dict[str, float] | None:
        if (not quiet or not valid_temperature(temp) or report is None
                or not math.isfinite(report) or not 0 <= now - report <= MAX_GAP_S):
            self.reset(now, "not_quiet" if not quiet else "invalid_or_stale")
            return None
        if (not self.last_tick or now <= self.last_tick or now - self.last_tick > MAX_GAP_S
                or (self.last_report and report < self.last_report)):
            self.reset(now, "gap")
        self.last_tick = now
        if report <= self.last_report:
            # Never count the same source report a second time.
            self.reason = "duplicate_report"
            return None
        self.last_report = report
        # A regular poll cadence is not proof of regular observations. Use
        # the source timestamp for settling, gap detection and the fitted
        # cooling rate; never turn delayed telemetry into a fresh sample.
        if report < self.ready_at:
            self.reason = "settling"
            return None
        if self.points and report - self.points[-1][0] > MAX_GAP_S:
            self.reset(now, "gap")
            return None
        assert temp is not None
        self.points.append((report, float(temp)))
        if report - self.points[0][0] < WINDOW_S:
            self.reason = "collecting"
            return None
        points, self.points = self.points, []
        result = estimate(points)
        if result is None:
            self.reset(now, "mixed_or_unstable")
        else:
            self.reason = "accepted"
        return result


def blank(source: str) -> dict[str, Any]:
    return {"version": 1, "source": source, "bands": {}, "latest": None, "notified": []}


def restore(raw: Any, source: str) -> dict[str, Any]:
    """The reference of this source. A temporary route change keeps the last other one."""
    if not isinstance(raw, dict) or raw.get("source") == source:
        return _checked(raw, source)
    previous = raw.get("previous")
    kept = ({k: v for k, v in raw.items() if k != "previous"} if raw.get("bands") else previous)
    state = _checked(previous, source)
    if isinstance(kept, dict) and kept.get("bands") and kept.get("source") != source:
        return {**state, "previous": kept}
    return state


def _checked(raw: Any, source: str) -> dict[str, Any]:
    """Fail closed on mismatched or malformed state, without borrowing history."""
    if not isinstance(raw, dict) or raw.get("version") != 1 or raw.get("source") != source:
        return blank(source)
    bands, latest, notified = raw.get("bands"), raw.get("latest"), raw.get("notified")
    if (not isinstance(bands, dict) or not isinstance(notified, list)
            or len(notified) > 8 or not all(isinstance(s, str) for s in notified)
            or (latest is not None and (not isinstance(latest, str) or latest not in bands))):
        return blank(source)
    for k, band in bands.items():
        if k not in {str(n) for n in range(30, 66, BAND_K)} or not isinstance(band, dict):
            return blank(source)
        rows = band.get("training")
        if (not isinstance(rows, list) or not 1 <= len(rows) <= MIN_DAYS
                or not all(number(v) is not None and v >= 0 for v in rows)
                or number(band.get("training_h")) is None or number(band.get("window_h")) is None
                or number(band.get("last_ts")) is None
                or number(band.get("current")) is None
                or not isinstance(band.get("high"), int) or not isinstance(band.get("normal"), int)
                or not isinstance(band.get("active"), bool) or not isinstance(band.get("tested"), bool)
                or not isinstance(band.get("episode"), int)):
            return blank(source)
    return raw


def record(state: dict[str, Any], window: Mapping[str, float]) -> dict[str, Any]:
    """One independent UTC day per band, frozen reference; never learn from an excess."""
    end, rate, key = window["end"], window["k_per_h"], str(int(window["band"]))
    old = state["bands"].get(key)
    if old and int(end // 86400) <= int(old["last_ts"] // 86400):
        return state
    band: dict[str, Any] = dict(old) if old else {"training": [], "training_h": 0.0, "high": 0, "normal": 0, "active": False, "episode": 0, "tested": False}
    duration_h = (end - window["start"]) / 3600
    band.update(last_ts=end, current=rate, window_h=duration_h)
    if len(band["training"]) < MIN_DAYS:
        band["training"] = [*band["training"], rate]
        band["training_h"] += duration_h
    else:
        band["tested"] = True
        baseline = median(band["training"])
        mad = median(abs(v - baseline) for v in band["training"])
        high = baseline + max(MIN_EXCESS_KPH, baseline * 0.5, 3 * mad)
        low = baseline + max(MIN_RECOVERY_KPH, baseline * 0.25, 2 * mad)
        if end - old["last_ts"] > FRESH_S:
            band["high"] = band["normal"] = 0
            band["active"] = False
        if rate >= high:
            band["high"] += 1
            band["normal"] = 0
            if band["high"] >= HIGH_DAYS and not band["active"]:
                band["active"] = True
                band["episode"] += 1
        elif rate <= low:
            band["high"] = 0
            band["normal"] += 1
            if band["normal"] >= RECOVERY_DAYS:
                band["active"] = False
        else:
            band["high"] = band["normal"] = 0
    return {**state, "bands": {**state["bands"], key: band}, "latest": key}


def summary(state: Mapping[str, Any], now: float, litres: float) -> dict[str, Any]:
    key = state["latest"]
    out: dict[str, Any] = {"status": "learning", "need_days": MIN_DAYS,
                           "basis": "quiet_probe_temperature_band", "ambient_measured": False}
    if key is None:
        return out | {"days": 0}
    band = state["bands"][key]
    training = band["training"]
    out.update(days=len(training), baseline_hours=round(band["training_h"], 1), window_hours=round(band["window_h"], 1), band_low_c=int(key), band_high_c=int(key) + BAND_K,
               observed_at=band["last_ts"], current_k_per_h=band["current"],
               elevated_days=band["high"], need_elevated_days=HIGH_DAYS)
    if not 0 <= now - band["last_ts"] <= FRESH_S:
        out.pop("current_k_per_h", None)
        return out | {"status": "stale"}
    if len(training) < MIN_DAYS:
        return out
    baseline = float(median(training))
    out.update(baseline_k_per_h=round(baseline, 4),
               difference_k_per_h=round(band["current"] - baseline, 4) if band["tested"] else None,
               difference_pct=round((band["current"] - baseline) / baseline * 100, 1)
               if band["tested"] and baseline > 0 else None,
               baseline_kwh_day=round(baseline * litres * 4.186 / 3600 * 24, 2),
               current_kwh_day=round(band["current"] * litres * 4.186 / 3600 * 24, 2),
               status="ready" if not band["tested"] else "recovering" if band["active"] and not band["high"]
               else "elevated" if band["active"] else "watch" if band["high"] else "normal")
    return out


def episode(state: Mapping[str, Any], info: Mapping[str, Any]) -> str | None:
    if info.get("status") != "elevated" or info["elevated_days"] < HIGH_DAYS:
        return None
    key = state["latest"]
    ident = f"{key}:{state['bands'][key]['episode']}"
    return ident if ident not in state["notified"] else None


def claimed(state: Mapping[str, Any], ident: str) -> dict[str, Any]:
    """Retain the newest episode for this band (bounded persistent journal)."""
    band = ident.split(":", 1)[0]
    return {**state, "notified": [s for s in state["notified"] if s.split(":", 1)[0] != band] + [ident]}
