"""C4: weather-normalized COP degradation analysis.

Pure helpers, no HA/coordinator dependencies. Input: cop_hourly rows
(dicts) + cycles rows (dicts). Output: analysis dicts ready for
DataSnapshot.

Marker: C4_COP_DEGRADATION_v1
"""
from __future__ import annotations

from math import isfinite
from typing import Any

from ..const import (
    DEGRADATION_CRITICAL_PCT,
    DEGRADATION_LWT_SHIFT_C,
    DEGRADATION_THRESHOLD_PCT,
    OUTDOOR_BINS,
)

SEVERITY_NONE = "none"
SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_CRITICAL = "critical"


def bin_for_outdoor(outdoor: float | None) -> str | None:
    """Return bin label for outdoor temp, or None if out of range."""
    if outdoor is None:
        return None
    for lo, hi, label in OUTDOOR_BINS:
        if lo <= outdoor < hi:
            return label
    return None


def weighted_mean(values: list[float], weights: list[float]) -> float | None:
    """Weighted mean; None if empty, mismatched, or zero total weight."""
    if not values or len(values) != len(weights):
        return None
    total_w = 0.0
    total_v = 0.0
    for v, w in zip(values, weights):
        if w <= 0:
            continue
        total_v += v * w
        total_w += w
    if total_w <= 0.0:
        return None
    return total_v / total_w


# The 30-day trend compares the recent COP with the COP the fit predicts
# for the recent weather. A fit that explains almost nothing of the COP
# (r2 0.03 on an ERLA11 with an external COP sensor) predicts the baseline
# mean whatever the weather, so colder recent days read as degradation.
TREND_MIN_R2 = 0.2

def weighted_linear_fit(
    xs: list[float], ys: list[float], ws: list[float],
) -> tuple[float, float, float] | None:
    """Weighted least-squares. Returns (slope, intercept, r2) or None.

    None if degenerate: n < 2, mismatched lengths, zero total weight,
    or zero x-variance.
    """
    n = len(xs)
    if n < 2 or n != len(ys) or n != len(ws):
        return None
    total_w = sum(w for w in ws if w > 0)
    if total_w <= 0.0:
        return None
    mean_x = sum(x * w for x, w in zip(xs, ws)) / total_w
    mean_y = sum(y * w for y, w in zip(ys, ws)) / total_w
    sxx = sum(w * (x - mean_x) ** 2 for x, w in zip(xs, ws))
    if sxx <= 0.0:
        return None
    sxy = sum(
        w * (x - mean_x) * (y - mean_y) for x, y, w in zip(xs, ys, ws)
    )
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    ss_res = sum(
        w * (y - (slope * x + intercept)) ** 2
        for x, y, w in zip(xs, ys, ws)
    )
    ss_tot = sum(w * (y - mean_y) ** 2 for y, w in zip(ys, ws))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0.0 else 0.0
    return slope, intercept, r2


def severity_for_pct(
    week_pct: float | None,
    *,
    threshold: float = DEGRADATION_THRESHOLD_PCT,
    critical: float = DEGRADATION_CRITICAL_PCT,
) -> str:
    """Map week_pct to base severity tier (before LWT downgrade)."""
    if week_pct is None:
        return SEVERITY_NONE
    if week_pct < critical:
        return SEVERITY_CRITICAL
    if week_pct < threshold:
        return SEVERITY_WARNING
    return SEVERITY_NONE


def downgrade_for_lwt(
    severity: str, lwt_shift: bool,
    *, shift_c: float = DEGRADATION_LWT_SHIFT_C,
) -> tuple[str, bool]:
    """Return (downgraded_severity, was_downgraded).

    Only downgrades critical->warning and warning->info when lwt_shift
    is True. none and info are unaffected. shift_c reserved for future
    graduated downgrade logic.
    """
    _ = shift_c
    if not lwt_shift:
        return severity, False
    if severity == SEVERITY_CRITICAL:
        return SEVERITY_WARNING, True
    if severity == SEVERITY_WARNING:
        return SEVERITY_INFO, True
    return severity, False


# A run longer than this keeps its clean hours: only the hours of its
# defrost / BUH events are dirty (prod-1 runs 19 h with one defrost; the
# whole-run rule dropped 157 of 168 hours and left the sensor invalid).
WHOLE_RUN_DIRTY_MAX_S = 3 * 3600.0
EVENT_RECOVERY_S = 900.0     # the hour after an event that ends late in an hour
EVENT_HOURS_KEEP_S = 40 * 86400.0


def mark_event_hour(hours: set[int], now: float) -> bool:
    """Mark the hour of a defrost / BUH tick (and the next one when the
    recovery reaches it). Returns True when the set grew."""
    before = len(hours)
    hours.add(int(now // 3600))
    hours.add(int((now + EVENT_RECOVERY_S) // 3600))
    return len(hours) != before


def trim_event_hours(hours: set[int], now: float) -> set[int]:
    """The event hours of the last EVENT_HOURS_KEEP_S."""
    floor = int((now - EVENT_HOURS_KEEP_S) // 3600)
    return {h for h in hours if h >= floor}


def build_dirty_hours(
    cycles: list[dict[str, Any]],
    event_hours: set[int] | None = None,
    *,
    whole_run_max_s: float = WHOLE_RUN_DIRTY_MAX_S,
) -> set[int]:
    """Return set of hour-buckets that overlap BUH/defrost.

    A cycle with buh_used or defrost_used of at most ``whole_run_max_s``
    marks all hours between its start_ts and end_ts (inclusive) as dirty.
    end_ts falls back to start_ts + duration_s when None. A longer run
    marks only the hours its events were recorded in (``event_hours``);
    defrost samples are never stored, so its other hours are clean.
    """
    dirty: set[int] = set(event_hours or ())
    for c in cycles:
        if not (c.get("buh_used") or c.get("defrost_used")):
            continue
        start = c.get("start_ts")
        if start is None:
            continue
        end = c.get("end_ts")
        if end is None:
            dur = c.get("duration_s")
            if isinstance(dur, (int, float)) and dur > 0:
                end = float(start) + float(dur)
            else:
                end = start
        try:
            h0 = int(float(start) // 3600)
            h1 = int(float(end) // 3600)
            long_run = abs(float(end) - float(start)) > whole_run_max_s
        except (TypeError, ValueError):
            continue
        if long_run:
            continue
        if h1 < h0:
            h0, h1 = h1, h0
        for h in range(h0, h1 + 1):
            dirty.add(h)
    return dirty


def filter_dirty_hours(
    rows: list[dict[str, Any]], dirty: set[int],
) -> list[dict[str, Any]]:
    """Drop hourly rows whose hour-bucket is in dirty set."""
    return [r for r in rows if int(r.get("ts_hour", 0)) not in dirty]


def _evidence_bin(row: dict[str, Any]) -> str | None:
    """Outdoor band for an hour that can contribute to the COP comparison."""
    outdoor = row.get("outdoor_mean")
    cop = row.get("cop_mean")
    if outdoor is None or cop is None or not isfinite(float(cop)) or int(row.get("n_samples") or 0) <= 0:
        return None
    return bin_for_outdoor(float(outdoor))


def aggregate_by_bin(
    rows: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Aggregate hourly rows per outdoor bin.

    Returns {label: {hours, n_samples, cop_mean, lwt_mean}}.
    Rows without outdoor_mean, cop_mean, or n_samples>0 are skipped.
    """
    acc: dict[str, dict[str, float]] = {}
    for r in rows:
        label = _evidence_bin(r)
        if label is None:
            continue
        n = int(r["n_samples"])
        cop = float(r["cop_mean"])
        b = acc.setdefault(label, {
            "hours": 0.0, "n_samples": 0.0,
            "cop_sum": 0.0, "cop_w": 0.0,
            "lwt_sum": 0.0, "lwt_w": 0.0,
        })
        b["hours"] += 1
        b["n_samples"] += n
        b["cop_sum"] += cop * n
        b["cop_w"] += n
        lwt = r.get("lwt_mean")
        if lwt is not None and isfinite(float(lwt)):
            b["lwt_sum"] += float(lwt) * n
            b["lwt_w"] += n
    out: dict[str, dict[str, Any]] = {}
    for label, b in acc.items():
        out[label] = {
            "hours": int(b["hours"]),
            "n_samples": int(b["n_samples"]),
            "cop_mean": (
                b["cop_sum"] / b["cop_w"] if b["cop_w"] > 0 else None
            ),
            "lwt_mean": (
                b["lwt_sum"] / b["lwt_w"] if b["lwt_w"] > 0 else None
            ),
        }
    return out


def merge_bins(
    recent_bins: dict[str, dict[str, Any]],
    prev_bins: dict[str, dict[str, Any]],
    *, min_hours: int,
) -> list[dict[str, Any]]:
    """Return bins present in both windows with >= min_hours each.

    Bins ordered by OUTDOOR_BINS_ORDER. Each entry contains ratio and
    weight (min of hours_recent, hours_prev). Skips bins where prev
    cop_mean <= 0 (invalid baseline).
    """
    order = tuple(b[2] for b in OUTDOOR_BINS)
    used: list[dict[str, Any]] = []
    for label in order:
        r = recent_bins.get(label)
        p = prev_bins.get(label)
        if r is None or p is None:
            continue
        if r["hours"] < min_hours or p["hours"] < min_hours:
            continue
        cop_r = r["cop_mean"]
        cop_p = p["cop_mean"]
        if cop_r is None or cop_p is None or cop_p <= 0:
            continue
        used.append({
            "range": label,
            "hours_recent": int(r["hours"]),
            "hours_prev": int(p["hours"]),
            "cop_recent": float(cop_r),
            "cop_prev": float(cop_p),
            "ratio": float(cop_r) / float(cop_p),
            "weight": min(int(r["hours"]), int(p["hours"])),
        })
    return used

def _distinct_days(rows: list[dict[str, Any]]) -> int:
    """Count distinct UTC days present in hourly rows."""
    return len({int(r["ts_hour"]) // 24 for r in rows if "ts_hour" in r})


def _matched_lwt(
    merged: list[dict[str, Any]], recent_bins: dict[str, dict[str, Any]],
    prev_bins: dict[str, dict[str, Any]],
) -> tuple[float | None, float | None]:
    """Use the same weather weights on both sides, only where both have LWT."""
    recent, previous, weights = [], [], []
    for band in merged:
        label = band["range"]
        r, p = recent_bins[label]["lwt_mean"], prev_bins[label]["lwt_mean"]
        if r is not None and p is not None:
            recent.append(r)
            previous.append(p)
            weights.append(band["weight"])
    return weighted_mean(recent, weights), weighted_mean(previous, weights)


def _excluded_ratio(total: int, clean: int) -> float:
    return (total - clean) / total if total else 0.0


def _dynamic_min_samples(n_bins: int) -> int:
    """Sample floor based on bin coverage: fewer bins -> higher floor."""
    from ..const import (
        DEGRADATION_MIN_SAMPLES_1BIN,
        DEGRADATION_MIN_SAMPLES_2BIN,
        DEGRADATION_MIN_SAMPLES_3BIN,
    )
    if n_bins >= 3:
        return DEGRADATION_MIN_SAMPLES_3BIN
    if n_bins == 2:
        return DEGRADATION_MIN_SAMPLES_2BIN
    if n_bins == 1:
        return DEGRADATION_MIN_SAMPLES_1BIN
    return 0


def analyze_degradation(
    recent_rows: list[dict[str, Any]],
    prev_rows: list[dict[str, Any]],
    dirty_hours: set[int],
    *,
    window_days: int = 7,
    threshold: float = DEGRADATION_THRESHOLD_PCT,
    critical: float = DEGRADATION_CRITICAL_PCT,
    min_hours_per_bin: int = 6,
    min_days: int = 3,
    skew_max: float = 0.15,
    lwt_shift_c: float = DEGRADATION_LWT_SHIFT_C,
    now: float | None = None,
) -> dict[str, Any]:
    """Compute weather-normalized 7d-vs-7d degradation + severity.

    Steps: filter dirty hours -> aggregate per outdoor bin -> merge
    bins present in both windows -> weighted mean of ratios. Returns
    a dict ready for DataSnapshot / attrs.

    week_pct is None when no bins survive, either window has too few
    matched samples or days, or matched dirty-hour skew is excessive.
    Overall coverage remains separately visible. severity_raw reflects
    base tier; severity applies LWT downgrade.
    """
    recent_clean = filter_dirty_hours(recent_rows, dirty_hours)
    prev_clean = filter_dirty_hours(prev_rows, dirty_hours)

    recent_bins = aggregate_by_bin(recent_clean)
    prev_bins = aggregate_by_bin(prev_clean)
    merged = merge_bins(
        recent_bins, prev_bins, min_hours=min_hours_per_bin,
    )

    n_samples_recent = sum(
        int(r.get("n_samples") or 0) for r in recent_clean
    )
    n_samples_prev = sum(
        int(r.get("n_samples") or 0) for r in prev_clean
    )
    n_days_recent = _distinct_days(recent_clean)
    n_days_prev = _distinct_days(prev_clean)

    matched = {b["range"] for b in merged}
    matched_recent = [r for r in recent_clean if _evidence_bin(r) in matched]
    matched_prev = [r for r in prev_clean if _evidence_bin(r) in matched]
    matched_samples_recent = sum(int(r["n_samples"]) for r in matched_recent)
    matched_samples_prev = sum(int(r["n_samples"]) for r in matched_prev)
    matched_days_recent = _distinct_days(matched_recent)
    matched_days_prev = _distinct_days(matched_prev)

    n_bins_used = len(merged)
    dyn_min = _dynamic_min_samples(n_bins_used)

    week_pct: float | None = None
    if merged:
        total_w = sum(b["weight"] for b in merged)
        if total_w > 0:  # pragma: no cover
            ratio_mean = sum(
                b["ratio"] * b["weight"] for b in merged
            ) / total_w
            week_pct = (ratio_mean - 1.0) * 100.0

    # exclusion skew: asymmetry in dirty-hour contamination
    n_recent_all = len(recent_rows)
    n_prev_all = len(prev_rows)
    excluded_recent = n_recent_all - len(recent_clean)
    excluded_prev = n_prev_all - len(prev_clean)
    exclusion_skew = abs(_excluded_ratio(n_recent_all, len(recent_clean)) -
                         _excluded_ratio(n_prev_all, len(prev_clean)))
    matched_exclusion_skew = abs(
        _excluded_ratio(sum(_evidence_bin(r) in matched for r in recent_rows), len(matched_recent)) -
        _excluded_ratio(sum(_evidence_bin(r) in matched for r in prev_rows), len(matched_prev))
    )

    lwt_recent, lwt_prev = _matched_lwt(merged, recent_bins, prev_bins)
    lwt_shift_c_val = 0.0
    if lwt_recent is not None and lwt_prev is not None:
        lwt_shift_c_val = abs(lwt_recent - lwt_prev)
    lwt_shift_detected = lwt_shift_c_val > lwt_shift_c

    # validity gate
    valid = (
        week_pct is not None
        and min(matched_samples_recent, matched_samples_prev) >= dyn_min
        and min(matched_days_recent, matched_days_prev) >= min_days
        and matched_exclusion_skew < skew_max
    )

    severity_raw = severity_for_pct(
        week_pct if valid else None,
        threshold=threshold, critical=critical,
    )
    severity, downgraded = downgrade_for_lwt(
        severity_raw, lwt_shift_detected,
    )

    return {
        "mode": "heating",
        "window_days": window_days,
        "week_pct": week_pct if valid else None,
        "week_pct_raw": week_pct,
        "severity": severity,
        "severity_raw": severity_raw,
        "severity_downgraded": downgraded,
        "threshold_pct": threshold,
        "critical_pct": critical,
        "n_samples_recent": n_samples_recent,
        "n_samples_prev": n_samples_prev,
        "n_days_recent": n_days_recent,
        "n_days_prev": n_days_prev,
        "n_matched_samples_recent": matched_samples_recent,
        "n_matched_samples_prev": matched_samples_prev,
        "n_matched_days_recent": matched_days_recent,
        "n_matched_days_prev": matched_days_prev,
        "matched_exclusion_skew": matched_exclusion_skew,
        "n_bins_used": n_bins_used,
        "dynamic_min_samples": dyn_min,
        "bins_used": merged,
        "excluded_hours_recent": excluded_recent,
        "excluded_hours_prev": excluded_prev,
        "exclusion_skew": exclusion_skew,
        "lwt_mean_recent": lwt_recent,
        "lwt_mean_prev": lwt_prev,
        "lwt_shift_detected": lwt_shift_detected,
        "lwt_shift_c": lwt_shift_c_val,
        "valid": valid,
        "updated_ts": float(now) if now is not None else None,
    }

def _outdoor_spread(rows: list[dict[str, Any]]) -> float:
    """max - min outdoor_mean across rows with valid outdoor value."""
    vals = [
        float(r["outdoor_mean"])
        for r in rows
        if r.get("outdoor_mean") is not None
    ]
    if len(vals) < 2:
        return 0.0
    return max(vals) - min(vals)


def analyze_trend(
    baseline_rows: list[dict[str, Any]],
    recent_rows: list[dict[str, Any]],
    dirty_hours: set[int],
    *,
    window_days: int = 30,
    baseline_days: int = 30,
    recent_days: int = 7,
    threshold: float = DEGRADATION_THRESHOLD_PCT,
    critical: float = DEGRADATION_CRITICAL_PCT,
    min_hours_fit: int = 10,
    min_spread_c: float = 5.0,
    now: float | None = None,
) -> dict[str, Any]:
    """Regression-based 30d trend: COP ~ a + b * T_outdoor.

    Fits weighted least-squares on baseline window, then compares
    recent observed COP to the baseline-predicted COP at recent
    outdoor conditions. trend_pct is relative to predicted mean, so
    positive = better than expected, negative = degradation.
    """
    base_clean = filter_dirty_hours(baseline_rows, dirty_hours)
    recent_clean = filter_dirty_hours(recent_rows, dirty_hours)

    xs = [
        float(r["outdoor_mean"])
        for r in base_clean
        if r.get("outdoor_mean") is not None
        and r.get("cop_mean") is not None
        and (r.get("n_samples") or 0) > 0
    ]
    ys = [
        float(r["cop_mean"])
        for r in base_clean
        if r.get("outdoor_mean") is not None
        and r.get("cop_mean") is not None
        and (r.get("n_samples") or 0) > 0
    ]
    ws = [
        float(r["n_samples"])
        for r in base_clean
        if r.get("outdoor_mean") is not None
        and r.get("cop_mean") is not None
        and (r.get("n_samples") or 0) > 0
    ]

    n_hours_baseline = len(xs)
    n_hours_recent = len(recent_clean)
    spread = _outdoor_spread(base_clean)

    fit_result = None
    if (
        n_hours_baseline >= min_hours_fit
        and spread >= min_spread_c
    ):
        fit_result = weighted_linear_fit(xs, ys, ws)

    slope: float | None = None
    intercept: float | None = None
    r2: float | None = None
    trend_pct: float | None = None
    cop_predicted_recent: float | None = None
    cop_observed_recent: float | None = None
    valid = False

    if fit_result is not None:
        slope, intercept, r2 = fit_result
        pred_vals: list[float] = []
        obs_vals: list[float] = []
        pw: list[float] = []
        for r in recent_clean:
            out = r.get("outdoor_mean")
            cop = r.get("cop_mean")
            n = r.get("n_samples") or 0
            if out is None or cop is None or n <= 0:
                continue
            pred = slope * float(out) + intercept
            pred_vals.append(pred)
            obs_vals.append(float(cop))
            pw.append(float(n))
        if pred_vals and pw:
            cop_predicted_recent = weighted_mean(pred_vals, pw)
            cop_observed_recent = weighted_mean(obs_vals, pw)
            if (
                cop_predicted_recent is not None
                and cop_predicted_recent > 0.0
                and cop_observed_recent is not None
            ):
                trend_pct = (
                    (cop_observed_recent - cop_predicted_recent)
                    / cop_predicted_recent
                ) * 100.0
                valid = r2 >= TREND_MIN_R2

    severity = severity_for_pct(
        trend_pct if valid else None,
        threshold=threshold, critical=critical,
    )

    return {
        "mode": "heating",
        "window_days": window_days,
        "baseline_days": baseline_days,
        "recent_days": recent_days,
        "trend_30d": trend_pct if valid else None,
        "trend_30d_raw": trend_pct,
        "severity": severity,
        "threshold_pct": threshold,
        "critical_pct": critical,
        "n_hours_baseline": n_hours_baseline,
        "n_hours_recent": n_hours_recent,
        "outdoor_spread_baseline_c": spread,
        "fit_slope": slope,
        "fit_intercept": intercept,
        "fit_r2": r2,
        "cop_predicted_recent": cop_predicted_recent,
        "cop_observed_recent": cop_observed_recent,
        "valid": valid,
        "updated_ts": float(now) if now is not None else None,
    }
