"""Chronological ML v3 P2 space-heating holdout; no runtime or equipment changes."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import sqlite3
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from typing import Any, TypeGuard

from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine.delayed_house_plan import Physics, State, advance
from custom_components.daikin_cycle_ml.engine.heat_model import house_next

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/db/epra12eav3_20261206.sql.gz"
SUPPORTED_EMITTERS = frozenset({"underfloor", "radiators", "fan_coils"})
FORECAST_MAX_AGE_S = 3 * 3600
ROOM_MAX_AGE_S = 180
MIN_MATCHES = 3
WEATHER_RADIUS_K = 2.0
MATCHED_DAYS = 28
NATIVE_COP_LOOKBACK_DAYS = 60
HOUR_S = 3600


@dataclass(frozen=True)
class Origin:
    ts: float
    model_made_ts: float
    training_through_ts: float
    room_c: float
    room_ts: float
    target_c: float
    ua_w_k: float
    capacity_kwh_k: float
    gains_kw: float
    emitter: str
    outdoor_support_c: tuple[float, float]
    delay_h: float | None
    pending_kw: tuple[float, float] | None
    pending_ts: float | None
    delay_validated: bool
    mode: str = "heating"


@dataclass(frozen=True)
class Slot:
    start_ts: float
    end_ts: float
    issued_ts: float
    outdoor_c: float
    planned_heat_kw: float


@dataclass(frozen=True)
class Outcome:
    end_ts: float
    room_c: float | None
    delivered_heat_kw: float | None
    phase: str


@dataclass(frozen=True)
class Prediction:
    end_ts: float
    hours: float
    planned_heat_kw: float
    immediate_c: float
    delayed_low_c: float | None
    delayed_high_c: float | None


def _in(value: Any, lo: float, hi: float) -> TypeGuard[float]:
    return type(value) in (int, float) and lo <= value <= hi


def _fallback(origin: Origin, slots: Sequence[Slot]) -> str | None:
    if origin.emitter not in SUPPORTED_EMITTERS:
        return "unsupported_emitter"
    if (origin.delay_validated is not True or not _in(origin.delay_h, .5, 8)
            or origin.pending_kw is None or origin.pending_ts != origin.ts):
        return "missing_validated_delay_or_warm_start"
    lo, hi = origin.pending_kw
    if not _in(lo, 0, 100) or not _in(hi, lo, 100):
        return "invalid_warm_start"
    low, high = origin.outdoor_support_c
    if not all(_in(s.outdoor_c, low, high) for s in slots):
        return "outside_learned_weather"
    return None


def predict(origin: Origin, slots: Sequence[Slot]) -> tuple[list[Prediction], str | None]:
    """Freeze both paths before outcomes are supplied. Predict the same scheduled heat."""
    if (origin.mode not in ("heating", "idle") or not 0 <= origin.ts - origin.room_ts <= ROOM_MAX_AGE_S
            or not origin.training_through_ts <= origin.model_made_ts <= origin.ts
            or not _in(origin.room_c, 5, 35) or not _in(origin.target_c, 5, 35)
            or not _in(origin.ua_w_k, 10, 3000) or not _in(origin.capacity_kwh_k, .5, 100)
            or not _in(origin.gains_kw, 0, 25)):
        return [], "missing_decision_inputs"
    at = origin.ts
    for s in slots:
        if (s.start_ts != at or not 30 <= s.end_ts - s.start_ts <= HOUR_S
                or not 0 <= origin.ts - s.issued_ts <= FORECAST_MAX_AGE_S
                or not _in(s.outdoor_c, -60, 45) or not _in(s.planned_heat_kw, 0, 100)):
            return [], "missing_stale_or_noncontiguous_forecast"
        at = s.end_ts
    if not slots:
        return [], "no_horizon"
    reason = _fallback(origin, slots)
    room = origin.room_c
    pending = origin.pending_kw if reason is None else None
    states = [State(room, q) for q in pending] if pending is not None else []
    output = []
    for s in slots:
        h = (s.end_ts - s.start_ts) / HOUR_S
        room = house_next(room, heat_kwh=s.planned_heat_kw * h, outdoor_c=s.outdoor_c,
                          ua_w_k=origin.ua_w_k, capacity_kwh_k=origin.capacity_kwh_k,
                          gains_kw=origin.gains_kw, dt_h=h)
        if states:
            assert origin.delay_h is not None
            phy = Physics(h, origin.delay_h, origin.ua_w_k / 1000, origin.capacity_kwh_k)
            states = [advance(st, phy, s.planned_heat_kw, s.outdoor_c, origin.gains_kw)[0] for st in states]
        output.append(Prediction(s.end_ts, h, s.planned_heat_kw, room,
                                 states[0].room_c if states else None, states[-1].room_c if states else None))
    return output, reason


def _score(predictions: Sequence[Prediction], actual: Sequence[Outcome],
           target_c: float) -> tuple[list[dict[str, float]], Counter[str], Counter[str]]:
    """Score only where measured delivery follows the archived schedule."""
    by_end = {row.end_ts: row for row in actual}
    if len(by_end) != len(actual):
        raise ValueError("ambiguous outcome timestamps")
    misses: Counter[str] = Counter()
    missed_seconds: Counter[str] = Counter()

    def miss(reason: str, excluded: Sequence[Prediction]) -> None:
        misses[reason] += len(excluded)
        missed_seconds[reason] += sum(pred.hours * HOUR_S for pred in excluded)

    paired = []
    for i, pred in enumerate(predictions):
        row = by_end.get(pred.end_ts)
        if (row is None or row.phase not in ("space_heat", "idle")
                or not _in(row.delivered_heat_kw, 0, 100)
                or (row.phase == "idle" and row.delivered_heat_kw != 0)):
            # An unknown or confounded heat path also contaminates later state.
            miss("unverified_heat_path", predictions[i:])
            break
        assert row.delivered_heat_kw is not None
        heat_err = abs(pred.planned_heat_kw - row.delivered_heat_kw)
        if heat_err > max(.05, .05 * pred.planned_heat_kw):
            miss("unexecuted_dispatch", predictions[i:])
            break
        if not _in(row.room_c, 5, 35):
            miss("missing_room_outcome", (pred,))
            continue
        assert row.room_c is not None
        if pred.delayed_low_c is None or pred.delayed_high_c is None:
            miss("candidate_abstained", (pred,))
            continue
        mid = (pred.delayed_low_c + pred.delayed_high_c) / 2
        paired.append({
            "hours": pred.hours,
            "immediate_error_k": pred.immediate_c - row.room_c,
            "delayed_error_k": mid - row.room_c,
            "width_k": pred.delayed_high_c - pred.delayed_low_c,
            "idle": float(row.phase == "idle"),
            "above": max(0.0, row.room_c - target_c),
            "immediate_abs_k": abs(pred.immediate_c - row.room_c),
            "delayed_abs_k": abs(mid - row.room_c),
            "delayed_covered": float(pred.delayed_low_c <= row.room_c <= pred.delayed_high_c),
            "actual_below": max(0.0, target_c - row.room_c),
            "immediate_below": max(0.0, target_c - pred.immediate_c),
            "delayed_below": max(0.0, target_c - mid),
        })
    return paired, misses, missed_seconds


def _metrics(rows: Sequence[Mapping[str, float]]) -> dict[str, Any]:
    hours = sum(r["hours"] for r in rows)
    out: dict[str, Any] = {"paired_slots": len(rows), "paired_hours": hours}
    for model in ("immediate", "delayed"):
        out[f"{model}_bias_k"] = sum(r["hours"] * r[f"{model}_error_k"] for r in rows) / hours if hours else None
        out[f"{model}_mae_k"] = sum(r["hours"] * r[f"{model}_abs_k"] for r in rows) / hours if hours else None
        out[f"{model}_endpoint_below_target_degree_hours"] = (
            sum(r["hours"] * r[f"{model}_below"] for r in rows) if hours else None)
        out[f"{model}_endpoint_below_target_hours"] = (
            sum(r["hours"] for r in rows if r[f"{model}_below"] > 0) if hours else None)
    out["observed_endpoint_below_target_degree_hours"] = (
        sum(r["hours"] * r["actual_below"] for r in rows) if hours else None)
    out["observed_endpoint_below_target_hours"] = (
        sum(r["hours"] for r in rows if r["actual_below"] > 0) if hours else None)
    out["peak_idle_overshoot_k"] = max((r["above"] for r in rows if r["idle"]), default=None)
    out["mean_width_k"] = sum(r["hours"] * r["width_k"] for r in rows) / hours if hours else None
    out["delayed_interval_coverage"] = sum(r["hours"] * r["delayed_covered"] for r in rows) / hours if hours else None
    return out


def _policy_metrics(rows: Sequence[Mapping[str, float]], requested_s: float) -> dict[str, Any]:
    m = _metrics(rows)
    return {"evaluated_h": m["paired_hours"],
            "unscored_fraction": 1 - m["paired_hours"] * HOUR_S / requested_s if requested_s else None,
            "baseline_mae_k": m["immediate_mae_k"], "policy_mae_k": m["delayed_mae_k"],
            "policy_bias_k": m["delayed_bias_k"], "observed_below_h": m["observed_endpoint_below_target_hours"],
            "observed_degree_hours": m["observed_endpoint_below_target_degree_hours"],
            "peak_idle_overshoot_k": m["peak_idle_overshoot_k"]}


def evaluate(cases: Sequence[tuple[Origin, Sequence[Slot], Sequence[Outcome]]]) -> dict[str, Any]:
    """Chronological holdout for one replay stream; group metrics by emitter."""
    prev_end = -math.inf
    counts: dict[str, Counter[str]] = {}
    scored: dict[str, list[dict[str, float]]] = {}
    policy: dict[str, list[dict[str, float]]] = {}
    duration: dict[str, Counter[str]] = {}
    unavailable: dict[str, Counter[str]] = {}
    for origin, slots, actual in cases:
        if not math.isfinite(origin.ts) or origin.ts < prev_end:
            raise ValueError("overlapping or unordered holdouts")
        prev_end = max(origin.ts + 1, slots[-1].end_ts if slots else origin.ts + 1)
        key = origin.emitter if origin.emitter in SUPPORTED_EMITTERS else "unsupported"
        count = counts.setdefault(key, Counter())
        rows = scored.setdefault(key, [])
        durations = duration.setdefault(key, Counter())
        missed = unavailable.setdefault(key, Counter())
        seconds = [span for s in slots if _in(span := s.end_ts - s.start_ts, 30, HOUR_S)]
        durations["requested"] += sum(seconds)
        count["unknown_duration_slots"] += len(slots) - len(seconds)
        predictions, reason = predict(origin, slots)
        predicted = sum(pred.hours * HOUR_S for pred in predictions)
        durations["immediate_available"] += predicted
        if reason is None:
            durations["candidate_available"] += predicted
        elif not predictions and seconds:
            missed[reason] += sum(seconds)
        count["origins"] += 1
        count["requested_slots"] += len(slots)
        count["immediate_slots"] += len(predictions)
        count["candidate_slots"] += len(predictions) if reason is None else 0
        if reason:
            count[reason] += 1
        got, misses, missed_seconds = _score(predictions, actual, origin.target_c)
        # Score the deployed fallback on all defensible outcomes, including
        # origins where only the immediate model could issue a forecast.
        policy_rows = policy.setdefault(key, [])
        if reason and predictions:
            fallback = [replace(p, delayed_low_c=p.immediate_c, delayed_high_c=p.immediate_c) for p in predictions]
            policy_rows.extend(_score(fallback, actual, origin.target_c)[0])
        else:
            policy_rows.extend(got)
        rows.extend(got)
        count.update(misses)
        missed.update(missed_seconds)
    return {
        k: {
            "availability": dict(count),
            **_metrics(scored[k]),
            "with_fallback": _policy_metrics(policy[k], duration[k]["requested"]),
            "hours_accounting": {
                "requested": duration[k]["requested"] / HOUR_S,
                "immediate_available": duration[k]["immediate_available"] / HOUR_S,
                "candidate_available": duration[k]["candidate_available"] / HOUR_S,
                "abstained_by_reason": {name: seconds / HOUR_S for name, seconds in unavailable[k].items()},
            },
        }
        for k, count in counts.items()
    }


def synthetic() -> list[tuple[Origin, list[Slot], list[Outcome]]]:
    """Independent fine-step truth; not evidence from equipment."""
    cases = []
    for i, (emitter, tau, cap) in enumerate((
        ("underfloor", 3.0, 10.0), ("radiators", 1.0, 8.0), ("fan_coils", .5, 6.0), ("mixed", 2.0, 8.0),
    )):
        ts = 2_000_000 + i * 86400
        o = Origin(ts, ts - 10, ts - 86400, 20.25, ts - 5, 20.5, 165, cap, .2, emitter,
                   (-4, 10), tau, (0.25, .75), ts, True)
        room, q = o.room_c, .5
        slots, actual = [], []
        for j, p in enumerate((0.0, 5.0, 7.0, 5.0, 0.0, 0.0, 3.0, 5.0)):
            outside = 1.0 + j * .4
            s = Slot(ts + j * HOUR_S, ts + (j + 1) * HOUR_S, ts - 900, outside, p)
            slots.append(s)
            for _ in range(5000):
                room += (q + o.gains_kw - o.ua_w_k / 1000 * (room - outside)) / (cap * 5000)
                q += (p - q) / (tau * 5000)
            actual.append(Outcome(s.end_ts, room, p, "space_heat" if p else "idle"))
        cases.append((o, slots, actual))
    return cases


@dataclass(frozen=True)
class HeatingDay:
    day: dt.date
    available_ts: float
    data: dict[str, Any]
    checks: tuple[str, ...]
    finalised: bool

    def eligible(self) -> bool:
        return (self.finalised and de.valid_row({"checks": self.checks})
                and _in(self.data.get("th_kwh"), .01, 2000) and _in(self.data.get("el_kwh"), .01, 2000)
                and _in(self.data.get("cop"), 1, 8))


def _weather(data: Mapping[str, Any]) -> float | None:
    t = data.get("outdoor_run_mean")
    return float(t) if _in(t, -60, 45) else None


def _matched(rows: Sequence[HeatingDay], forecast_c: float) -> list[HeatingDay]:
    choices = [(t, r) for r in rows if (t := _weather(r.data)) is not None and abs(t - forecast_c) <= WEATHER_RADIUS_K]
    # Do not let a near but one-sided cluster extrapolate.
    if len(choices) < MIN_MATCHES or not min(t for t, _ in choices) <= forecast_c <= max(t for t, _ in choices):
        return []
    return [r for _, r in choices]


def _aggregate(scores: Sequence[tuple[float, float, float]]) -> dict[str, Any]:
    n = len(scores)
    return {"paired_days": n,
            "baseline_mae": sum(abs(b - actual) for b, _, actual in scores) / n if n else None,
            "candidate_mae": sum(abs(c - actual) for _, c, actual in scores) / n if n else None}


def recorded(fixture: Path = FIXTURE) -> dict[str, Any]:
    """Use only the bundled already-sanitized archive; daily signal, not room truth."""
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(gzip.decompress(fixture.read_bytes()).decode())
        logs = list(db.execute("SELECT key,value_json,updated_ts FROM model_state WHERE key LIKE 'forecast_log.%' ORDER BY key"))
        heating = {
            dt.date.fromisoformat(d): HeatingDay(dt.date.fromisoformat(d), t, json.loads(data),
                                                tuple(x.strip() for x in ch.split(",") if x.strip()), bool(finalised))
            for d, data, ch, finalised, t in db.execute(
                "SELECT day,data_json,checks,finalised,updated_ts FROM daily_stats WHERE mode='heating'")
        }
        thermal_rows = db.execute(
            "SELECT count(*) FROM cop_samples WHERE mode='heating' AND thermal_kw>0 AND is_reconstructed=0").fetchone()[0]
    finally:
        db.close()

    counts: Counter[str] = Counter(archived_forecasts=len(logs))
    heat, cop = [], []
    # The fixture index gives +01:00 for the archived November/December
    # forecast days. No DST change occurs within that narrow holdout.
    tz = dt.timezone(dt.timedelta(hours=1))
    for key, raw, written in logs:
        day = dt.date.fromisoformat(key.removeprefix("forecast_log."))
        start = dt.datetime.combine(day, dt.time(), tz).timestamp()
        out = json.loads(raw)
        made, outside = out.get("made_ts"), out.get("t_out")
        if not _in(made, start - 86400, start - 1) or not _in(written, made, start - 1) or not _in(outside, -60, 45):
            counts["no_valid_issuance"] += 1
            continue
        counts["issued_before_target_day"] += 1
        asof = [row for d, row in heating.items()
                if 0 < (day - d).days <= NATIVE_COP_LOOKBACK_DAYS
                and dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), tz).timestamp()
                <= row.available_ts <= made and row.eligible()]
        candidates = _matched([row for row in asof if (day - row.day).days <= MATCHED_DAYS], outside)
        bands = de.cop_model({"data": row.data, "checks": row.checks} for row in asof)
        base_cop = de.cop_at(bands, outside)
        counts["native_cop_available"] += int(base_cop is not None)
        counts["weather_matched_available"] += int(bool(candidates))
        counts["weather_matched_fallback"] += int(not candidates)
        baseline_heat = out.get("heat_kwh")
        counts["logged_heat_available"] += int(_in(baseline_heat, 0, 2000))
        actual = heating.get(day)
        if actual is None or not actual.eligible() or actual.available_ts < start + 86400:
            counts["no_finalized_outcome"] += 1
            continue
        counts["valid_daily_outcome"] += 1
        if not candidates:
            continue
        if _in(baseline_heat, 0, 2000):
            heat.append((baseline_heat, median(r.data["th_kwh"] for r in candidates), actual.data["th_kwh"]))
        if base_cop is not None:
            cop.append((base_cop, median(r.data["cop"] for r in candidates), actual.data["cop"]))
    return {"fixture": fixture.name, "counts": dict(counts), "nonreconstructed_positive_thermal_rows": thermal_rows,
            "daily_heat_kwh": _aggregate(heat), "daily_conditional_cop": _aggregate(cop),
            "indoor_holdout": {"paired_origins": 0, "room_mae_k": None, "confidence": "unavailable"},
            "comparable_comfort_cost": None,
            "limits": ["daily heating report outcomes, not validated thermal meter ground truth",
                       "no point-in-time room plus executed dispatch at Planner origins",
                       "native COP bands replayed from finalized rows available at issue time; no logged heating-only COP",
                       "candidate is a weather-matched benchmark, not a runtime model"]}


def main() -> None:
    cases = synthetic()
    result = {"synthetic": evaluate(cases), "recorded": recorded()}
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
