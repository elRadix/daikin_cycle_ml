"""Bounded, source-scoped learning of *observed* reversals (#1523).

Operation and inferred cause are different: the oil flag being OFF does not
exclude an oil-management-triggered defrost.  A positive icing label is a
physical-evidence hypothesis, not a sensor-confirmed ice measurement.  Nothing
in this module grants equipment authority or changes the existing COP ledger.
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

AGE_S = 90 * 86400
LIVE_S = 180
MAX_EVENTS = 256
MAX_WINDOWS = 4096
VISIBLE_EVENTS = 16
EXPOSURE_MIN = 30
TRIGGERS = ("periodic_likely", "icing_likely", "explicit_oil", "mixed", "unknown")
OPERATIONS = ("defrost", "oil", "overlap", "unknown")
METRICS = ("electric_kwh", "heat_removed_kwh", "buh_electric_kwh", "recovery_s", "recovery_electric_kwh")
Row = dict[str, Any]


def _number(value: Any, lo: float = -math.inf, hi: float = math.inf) -> float | None:
    if type(value) not in (int, float):
        return None
    n = float(value)
    return n if math.isfinite(n) and lo <= n <= hi else None


def _source(evidence: Mapping[str, Any]) -> str | None:
    value = evidence.get("source")
    return value if isinstance(value, str) and value else None


def _rows(evidence: Mapping[str, Any], kind: str, now: float, limit: int) -> list[Row]:
    """Only complete in-scope, unique, non-overlapping rows at the cutoff."""
    values = evidence.get(kind)
    source = _source(evidence)
    if not isinstance(values, list) or source is None:
        return []
    candidates: list[Row] = []
    # Rows of another source stay stored; they may not use up this source's limit.
    for row in [r for r in values if isinstance(r, dict) and r.get("source") == source][-limit:]:
        start = _number(row.get("start"), now - AGE_S, now)
        end = _number(row.get("end"), now - AGE_S, now)
        if start is None or end is None or end <= start:
            continue
        candidates.append({**row, "start": start, "end": end})
    candidates.sort(key=lambda r: (r["start"], r["end"]))
    result: list[Row] = []
    conflict_end = -math.inf
    for row in candidates:
        if row["start"] < conflict_end:
            conflict_end = max(conflict_end, row["end"])
            continue
        if result and row == result[-1]:
            # An exact persisted retry is the same observation, not a conflict.
            continue
        if result and row["start"] < result[-1]["end"]:
            # Neither overlapping record is a trustworthy independent event.
            conflict_end = max(row["end"], result.pop()["end"])
            continue
        result.append(row)
    return result


def _operation(row: Mapping[str, Any]) -> str:
    value = row.get("operation")
    return str(value) if value in OPERATIONS else "unknown"


def _warm(row: Mapping[str, Any]) -> bool:
    # The collector qualifies the *physical outdoor coil role*, never water R4T.
    return _number(row.get("coil_min_c"), 2.0, 60.0) is not None


def _dew_point(outdoor: float, rh: float) -> float:
    gamma = math.log(rh / 100) + 17.62 * outdoor / (243.12 + outdoor)
    return 243.12 * gamma / (17.62 - gamma)


def _frost(row: Mapping[str, Any]) -> bool:
    """Pre-event freezing coil and sufficient vapour for frost, not proof of ice."""
    coil = _number(row.get("coil_min_c"), -60, -.5)
    outdoor = _number(row.get("outdoor_c"), -50, 50)
    if coil is None or outdoor is None:
        return False
    dew = _number(row.get("dew_point_c"), -80, outdoor + .2)
    if dew is None:
        rh = _number(row.get("rh_pct"), 1, 100)
        if rh is None:
            return False
        dew = _dew_point(outdoor, rh)
    # Frost-point approximation: invert saturation pressure over ice using
    # the vapour-pressure implied by liquid-water dewpoint. Margin for noise.
    gamma = 17.62 * dew / (243.12 + dew)
    frost_point = 272.62 * gamma / (22.46 - gamma)
    return coil <= min(-.5, frost_point - .3)


@dataclass(frozen=True)
class _Cadence:
    interval: float
    tolerance: float
    training: int
    holdout: int
    error: float
    within: float

    def matches(self, exposure: float | None) -> bool:
        return exposure is not None and abs(exposure - self.interval) <= self.tolerance


def _cadence(events: Sequence[Row]) -> tuple[str, _Cadence | None]:
    # A complete, observed, warm-coil reversal can expose timer-like regularity.
    # Choose the population by physical evidence, not by interval similarity.
    values = [v for row in events if _warm(row) and _operation(row) in ("defrost", "oil")
              and (v := _number(row.get("exposure_s"), 300, AGE_S)) is not None]
    if len(values) < 9:
        return "learning", None
    n = max(3, len(values) // 4)
    train, holdout = values[:-n], values[-n:]
    interval = float(median(train))
    tolerance = max(60.0, .05 * interval)
    fits = sum(abs(v - interval) <= tolerance for v in train) / len(train)
    errors = [abs(v - interval) for v in holdout]
    within = sum(v <= tolerance for v in errors) / len(errors)
    if fits < .8 or within < .8:
        return "rejected", None
    return "qualified", _Cadence(interval, tolerance, len(train), len(holdout), float(median(errors)), within)


def _trigger(row: Row, cadence: _Cadence | None) -> str:
    operation = _operation(row)
    periodic = bool(cadence and cadence.matches(_number(row.get("exposure_s"), 0)))
    if operation == "overlap":
        return "mixed"
    if operation == "oil":
        return "explicit_oil"
    if operation != "defrost":
        return "unknown"
    if _frost(row):
        return "mixed" if periodic else "icing_likely"
    return "periodic_likely" if periodic and _warm(row) else "unknown"


def _periodic_view(status: str, cadence: _Cadence | None, evidence: Mapping[str, Any], live: bool) -> Row:
    if not live and status == "qualified":
        status = "stale"
    remaining = None
    bounds = None
    if live and cadence is not None:
        elapsed = _number(evidence.get("exposure_s"), 0, cadence.interval + cadence.tolerance)
        if elapsed is not None:
            remaining = round(max(0.0, cadence.interval - elapsed) / 60, 1)
            bounds = [round(max(0.0, cadence.interval + delta - elapsed) / 60, 1)
                      for delta in (-cadence.tolerance, cadence.tolerance)]
    return {"status": status, "interval_min": round(cadence.interval / 60, 1) if cadence else None,
            "due_in_run_min": remaining, "due_range_run_min": bounds,
            "training_count": cadence.training if cadence else 0,
            "holdout_count": cadence.holdout if cadence else 0,
            "error_min": round(cadence.error / 60, 1) if cadence else None,
            "within_tolerance": round(cadence.within, 3) if cadence else None}


def _causal_triggers(events: Sequence[Row]) -> list[str]:
    """For training labels, use cadence qualified strictly before each event."""
    prior: list[Row] = []
    labels = []
    for row in events:
        _, cadence = _cadence(prior)
        labels.append(_trigger(row, cadence))
        prior.append(row)
    return labels


# (outdoor temperature, matched humidity, inferred icing event)
Exposure = tuple[float, float | None, int]
DatedExposure = tuple[int, Exposure]
Band = tuple[int, ...]


def _exposures(windows: Sequence[Row], events: Sequence[Row]) -> list[DatedExposure]:
    labels = _causal_triggers(events)
    result: list[DatedExposure] = []
    cursor = 0
    for row in windows:
        outdoor = _number(row.get("outdoor_c"), -50, 50)
        event = row.get("event")
        # A reversal within a shorter exposure establishes the positive
        # 30-minute opportunity. Only a complete interval can be a negative.
        exposure = _number(row.get("exposure_s"), 1 if event is True else 1680, 1920)
        if outdoor is None or exposure is None or type(event) is not bool:
            continue
        # Right-closed boundary matches the 30-minute collector. Never label
        # an unknown, overlapping, conflicting or periodic reversal as a
        # no-icing observation just because the wide flag was inactive later.
        while cursor < len(events) and events[cursor]["end"] <= row["start"]:
            cursor += 1
        overlaps: list[int] = []
        for i in range(cursor, len(events)):
            if events[i]["start"] > row["end"]:
                break
            overlaps.append(i)
        if event:
            if len(overlaps) != 1:
                continue
            i = overlaps[0]
            match = events[i]
            if not row["start"] < match["start"] <= row["end"] or labels[i] != "icing_likely":
                continue
            if match.get("prior_mode") not in (None, "heating"):
                continue
        elif overlaps:
            continue
        result.append((int(row["end"] // 86400), (outdoor, _number(row.get("rh_pct"), 1, 100), int(event))))
    return result


def _band(t: float, rh: float | None, humid: bool) -> Band | None:
    if humid:
        return (math.floor(t / 4), min(4, math.floor(rh / 20))) if rh is not None else None
    return (math.floor(t / 4),)


@dataclass(frozen=True)
class _Risk:
    model: str
    scores: dict[Band, float]
    training: int
    holdout: int
    tuning: int
    gain: float
    calibration: float
    false_positive: float

    def predict(self, t: float, rh: float | None) -> float | None:
        key = _band(t, rh, self.model == "temperature_humidity")
        return self.scores.get(key) if key is not None else None


def _rates(rows: Sequence[Exposure], humid: bool) -> dict[Band, float]:
    groups: dict[Band, list[int]] = defaultdict(list)
    for t, rh, event in rows:
        key = _band(t, rh, humid)
        if key is not None:
            groups[key].append(event)
    return {key: (sum(group) + 1) / (len(group) + 2)
            for key, group in groups.items() if len(group) >= 6}


def _brier(prediction: float, actual: int) -> float:
    return (prediction - actual) ** 2


def _score_groups(rows: Sequence[Exposure], rates: dict[Band, float],
                  simple: dict[Band, float], humid: bool) -> dict[Band, list[tuple[float, int, float]]]:
    groups: dict[Band, list[tuple[float, int, float]]] = defaultdict(list)
    for t, rh, event in rows:
        key = _band(t, rh, humid)
        baseline = (math.floor(t / 4),)
        if key is not None and key in rates and baseline in simple:
            groups[key].append((rates[key], event, simple[baseline]))
    return groups


def _calibrated(values: Sequence[tuple[float, int, float]]) -> bool:
    return len(values) >= 3 and abs(sum(p-y for p, y, _ in values) / len(values)) <= .15


def _skill(groups: Mapping[Band, list[tuple[float, int, float]]],
           rows: Sequence[Exposure], base: float, humid: bool) -> tuple[int, float, float, float] | None:
    matched = [x for values in groups.values() for x in values]
    if len(matched) < max(10, .8 * len(rows)) or len({x[1] for x in matched}) < 2:
        return None
    gain = sum(_brier(base, y) - _brier(p, y) for p, y, _ in matched) / len(matched)
    increment = sum(_brier(s, y) - _brier(p, y) for p, y, s in matched) / len(matched)
    if gain <= 0 or (humid and increment <= .01):
        return None
    calibration = abs(sum(p - y for p, y, _ in matched) / len(matched))
    negatives = sum(not y for _, y, _ in matched)
    return len(matched), gain, calibration, sum(p >= .5 and not y for p, y, _ in matched) / negatives


def _risk_candidate(train: Sequence[Exposure], tune: Sequence[Exposure], test: Sequence[Exposure],
                    humid: bool) -> _Risk | None:
    """Fit, select supported bands, then validate without tuning on the holdout."""
    # Humidity increment is compared with temperature-only rates fitted and
    # scored on the exact same RH-present subset at each chronological cutoff.
    if humid:
        train = [row for row in train if row[1] is not None]
        tune = [row for row in tune if row[1] is not None]
        test = [row for row in test if row[1] is not None]
    if len(train) < 30 or len(tune) < 10 or len(test) < 10 or len({row[2] for row in train}) < 2:
        return None
    rates = _rates(train, humid)
    simple = _rates(train, False)
    base = sum(row[2] for row in train) / len(train)
    selected = {k: values for k, values in _score_groups(tune, rates, simple, humid).items()
                if _calibrated(values)}
    tune_score = _skill(selected, tune, base, humid)
    if tune_score is None:
        return None
    # Freeze tuning-selected bands before seeing the latest holdout. Reject
    # the whole model if any chosen band lacks coverage or drifts; never
    # discard failed holdout bands and report the surviving score as skill.
    chosen = {k: rates[k] for k in selected}
    heldout = _score_groups(test, chosen, simple, humid)
    if set(heldout) != set(chosen) or not all(_calibrated(values) for values in heldout.values()):
        return None
    score = _skill(heldout, test, base, humid)
    if score is None:
        return None
    count, gain, calibration, fpr = score
    return _Risk("temperature_humidity" if humid else "temperature", chosen,
                 len(train), count, tune_score[0], gain, calibration, fpr)


def _risk_models(exposures: Sequence[DatedExposure]) -> tuple[_Risk | None, _Risk | None, str]:
    # Whole UTC days are held out; never split adjacent windows of the same
    # day between fit, tuning and test. Days may still share weather, so the
    # score is temporal validation, not independent climate/field validation.
    daily: dict[int, list[Exposure]] = defaultdict(list)
    for day, sample in exposures:
        daily[day].append(sample)
    days = sorted(daily)
    n = len(days) // 5
    if n < 2 or len(exposures) < 50:
        return None, None, "learning"
    train, tune, test = ([row for day in group for row in daily[day]]
                         for group in (days[:-2*n], days[-2*n:-n], days[-n:]))
    simple = _risk_candidate(train, tune, test, False)
    humidity = _risk_candidate(train, tune, test, True)
    return simple, humidity, "qualified" if simple or humidity else "rejected"


def _predict(simple: _Risk | None, humid: _Risk | None, t: float,
             rh: float | None) -> tuple[_Risk, float] | None:
    for model in (humid, simple):
        if model is not None and (risk := model.predict(t, rh)) is not None:
            return model, risk
    return None


def _icing_view(simple: _Risk | None, humid: _Risk | None, status: str,
                evidence: Mapping[str, Any], live: bool) -> Row:
    model = humid or simple
    if not live and model is not None:
        status = "stale"
    t = _number(evidence.get("outdoor_c"), -50, 50)
    rh = _number(evidence.get("rh_pct"), 1, 100)
    prediction = _predict(simple, humid, t, rh) if live and t is not None else None
    actual_model, risk = prediction if prediction else (model, None)
    return {"status": status, "risk": round(risk, 4) if risk is not None else None,
            "model": actual_model.model if actual_model else None,
            "training_count": actual_model.training if actual_model else 0,
            "holdout_count": actual_model.holdout if actual_model else 0,
            "tuning_count": actual_model.tuning if actual_model else 0,
            "brier_gain": round(actual_model.gain, 5) if actual_model else None,
            "calibration_error": round(actual_model.calibration, 5) if actual_model else None,
            "false_positive_rate": round(actual_model.false_positive, 5) if actual_model else None,
            "lead_time_min": None, "exposure_min": EXPOSURE_MIN, "scope": "heating_exposure"}


def _event_view(row: Row, label: str) -> Row:
    return {"start": row["start"], "end": row["end"], "operation": _operation(row), "trigger": label,
            "duration_s": round(row["end"] - row["start"], 1),
            "prior_mode": row.get("prior_mode") if row.get("prior_mode") in ("heating", "dhw", "cooling") else None,
            "exposure_s": _number(row.get("exposure_s"), 0), "heating_exposure_s": _number(row.get("heating_exposure_s"), 0),
            "coil_min_c": _number(row.get("coil_min_c"), -60, 60), "outdoor_c": _number(row.get("outdoor_c"), -50, 50),
            "rh_pct": _number(row.get("rh_pct"), 1, 100), "dew_point_c": _number(row.get("dew_point_c"), -80, 50),
            **{metric: _number(row.get(metric), 0) for metric in METRICS}}


def _categories(events: Sequence[Row]) -> dict[str, Row]:
    result = {}
    for trigger in TRIGGERS:
        group = [r for r in events if r["trigger"] == trigger]
        measured = {metric: [r[metric] for r in group if r[metric] is not None] for metric in METRICS}
        result[trigger] = {"count": len(group), "duration_s": round(sum(r["duration_s"] for r in group), 1),
                           **{key: round(sum(values), 4) if values and len(values) == len(group) else None
                              for key, values in measured.items()},
                           "measured_count": {key: len(values) for key, values in measured.items()}}
    return result


def _comparable(row: Row, latest: Row) -> bool:
    """Same observed operation, inferred trigger, mode and broad weather band."""
    if (row["trigger"] != latest["trigger"] or row["operation"] != latest["operation"]
            or row["prior_mode"] != latest["prior_mode"]):
        return False
    a, b = row["outdoor_c"], latest["outdoor_c"]
    if a is None or b is None or abs(a-b) > 4:
        return False
    ah, bh = row["rh_pct"], latest["rh_pct"]
    return (ah is None and bh is None) or (ah is not None and bh is not None and abs(ah-bh) <= 20)


def _anomaly(events: Sequence[Row], live: bool) -> Row:
    result: Row = {"status": "unavailable", "trigger": None, "reason": None, "duration_min": None}
    if not live or not events:
        return result
    latest = events[-1]
    trigger = latest["trigger"]
    duration = latest["duration_s"]
    result.update(trigger=trigger, duration_min=round(duration / 60, 1), status="learning")
    if trigger not in ("periodic_likely", "icing_likely", "explicit_oil"):
        return result
    prior = [row for row in events[:-1] if _comparable(row, latest)]
    if len(prior) < 6:
        return result
    durations = [row["duration_s"] for row in prior]
    mid = median(durations)
    spread = median([abs(v - mid) for v in durations])
    if duration > mid + max(120, .5 * mid, 3 * spread):
        return {**result, "status": "unusual", "reason": "duration"}
    if trigger == "icing_likely":
        intervals = [row["exposure_s"] for row in prior if row["exposure_s"] is not None]
        if len(intervals) >= 6 and latest["exposure_s"] is not None:
            mid = median(intervals)
            spread = median([abs(v - mid) for v in intervals])
            if latest["exposure_s"] < mid - max(300, .5 * mid, 3 * spread):
                return {**result, "status": "unusual", "reason": "frequency"}
    return {**result, "status": "normal"}


def _live(evidence: Mapping[str, Any], now: float) -> tuple[float | None, bool]:
    ts = _number(evidence.get("ts"), now - AGE_S, now)
    return ts, bool(ts is not None and now - ts <= LIVE_S and _source(evidence) is not None)


def _partial_count(evidence: Mapping[str, Any], now: float) -> int:
    """Count separate unconfirmed phase receipts; never train or count full events."""
    rows = evidence.get("partial_receipts")
    source = _source(evidence)
    if not isinstance(rows, list) or source is None:
        return 0
    starts: set[float] = set()
    for row in rows[-MAX_EVENTS:]:
        if (not isinstance(row, dict) or row.get("source") != source
                or row.get("status") != "phase_without_wide"):
            continue
        start = _number(row.get("start"), now-AGE_S, now)
        end = row.get("end")
        if start is not None and (end is None or _number(end, start, now) is not None):
            starts.add(start)
    return len(starts)


def _projection(evidence: Mapping[str, Any], now: float, events: Sequence[Row],
                simple: _Risk | None, humid: _Risk | None, istatus: str) -> Row:
    ts, live = _live(evidence, now)
    source = _source(evidence)
    pstatus, cadence = _cadence(events)
    if source is None:
        pstatus = istatus = "unavailable"
    view = [_event_view(row, _trigger(row, cadence)) for row in events]
    tier = "unavailable" if source is None else "basic"
    if any(row["coil_min_c"] is not None for row in view):
        tier = "advanced"
    elif any(row["rh_pct"] is not None for row in view):
        tier = "enhanced"
    status = "unavailable" if source is None else "stale" if not live else (
        "qualified" if cadence or simple or humid else "learning")
    return {"status": status, "as_of": ts, "tier": tier, "events": view[-VISIBLE_EVENTS:],
            "categories": _categories(view), "partial_phase_count": _partial_count(evidence, now), "periodic": _periodic_view(pstatus, cadence, evidence, live),
            "icing": _icing_view(simple, humid, istatus, evidence, live), "anomaly": _anomaly(view, live)}


def summarize(evidence: Mapping[str, Any], now: float) -> Row:
    """Small existing-card attribute projection; no private source identity."""
    return project(evidence, (), now)[0]


def forecast(evidence: Mapping[str, Any], rows: Sequence[Row], now: float) -> list[Row]:
    """Validated weather-conditioned *heating-exposure* risk, not wall-clock ETA.

    Callers must also gate forecast-provider freshness before invoking. No
    weather-only model can guarantee the heat pump runs or alter its defrosts.
    """
    return project(evidence, rows, now)[1]


def project(evidence: Mapping[str, Any], rows: Sequence[Row], now: float) -> tuple[Row, list[Row]]:
    """Shared fit for the existing attributes and Planner, not two training jobs."""
    events = _rows(evidence, "events", now, MAX_EVENTS)
    windows = _rows(evidence, "windows", now, MAX_WINDOWS)
    simple, humid, status = _risk_models(_exposures(windows, events))
    summary = _projection(evidence, now, events, simple, humid, status)
    if not _live(evidence, now)[1]:
        return summary, []
    result = []
    for row in rows[:96]:
        ts = _number(row.get("ts"), now, now + 48 * 3600)
        t = _number(row.get("v"), -50, 50)
        rh = _number(row.get("rh_pct"), 1, 100)
        if ts is None or t is None or row.get("src") != "forecast":
            continue
        prediction = _predict(simple, humid, t, rh)
        if prediction is not None:
            model, risk = prediction
            result.append({"ts": ts, "risk": round(risk, 4), "model": model.model,
                           "training": model.training, "holdout": model.holdout,
                           "brier_gain": round(model.gain, 5), "exposure_min": EXPOSURE_MIN,
                           "scope": "heating_exposure"})
    return summary, result
