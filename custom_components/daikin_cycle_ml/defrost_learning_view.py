"""Read-only reversal-learning projection in the existing Planner and meters (#1523).

No action changes, authority, tariff/energy credit or additional weather fetch.
The ice model predicts a qualified heating exposure, not a calendar event.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from math import isfinite
from typing import Any

from .engine import reversal_learning as learning
from .engine.weather_forecast import STALE_S

SOURCE_FRESH_S = 120.0
PROJECTION_FRESH_S = 1800.0
HOUR_S = 3600.0
RISK_REVIEW = 0.5


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if isfinite(value) else None


def _fresh(value: Any, now: float, limit: float) -> bool:
    ts = _number(value)
    return ts is not None and 0 <= now - ts <= limit


def forecast_rows(weather: Mapping[str, Any], now: float) -> list[dict[str, Any]]:
    """Only forecast rows from the current successful provider receipt."""
    receipt = weather.get("ok_ts")
    status = weather.get("cache_status")
    if weather.get("error") or not _fresh(receipt, now, STALE_S):
        return []
    if isinstance(status, Mapping) and status.get("status") not in {"fresh", "partial"}:
        return []
    rows: dict[float, dict[str, Any]] = {}
    for row in weather.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        if row.get("received_ts", None if status else receipt) != receipt:
            continue
        ts, temp = _number(row.get("ts")), _number(row.get("t"))
        if ts is None or temp is None or not now <= ts < now + 24 * HOUR_S or not -50 <= temp <= 60:
            continue
        item: dict[str, Any] = {"ts": ts, "v": temp, "src": "forecast"}
        rh = _number(row.get("rh_pct"))
        if rh is not None and 0 <= rh <= 100:
            item["rh_pct"] = rh
        rows[ts] = item
    return [row for _, row in sorted(rows.items())]


def review(plan: Mapping[str, Any], summary: Mapping[str, Any],
           forecast: list[dict[str, Any]], now: float) -> dict[str, Any]:
    """Flag optional overlaps only; never move, add or delete a plan action."""
    periodic = summary.get("periodic") or {}
    due = _number(periodic.get("due_in_run_min")) if periodic.get("status") == "qualified" else None
    if due is not None and due < 0:
        due = None
    bounds = periodic.get("due_range_run_min")
    lower = _number(bounds[0]) if isinstance(bounds, list) and len(bounds) == 2 else due
    earliest = now + lower * 60 if lower is not None and due is not None else None
    actions: list[dict[str, Any]] = []
    for action in plan.get("actions") or []:
        kind = action.get("kind")
        if kind not in {"preheat", "solar_boost", "dhw_reheat"}:
            continue
        if kind == "dhw_reheat" and action.get("moved") is not True:
            continue
        start, end = _number(action.get("start")), _number(action.get("end"))
        if start is None or end is None or not now <= start < end <= now + 24 * HOUR_S:
            continue
        risks = [float(row["risk"]) for row in forecast
                 if row["ts"] < end and row["ts"] + HOUR_S > start and row["risk"] >= RISK_REVIEW]
        if risks:
            actions.append({"kind": kind, "start": start, "end": end, "reason": "icing_risk", "risk": max(risks)})
        # Remaining RUN time cannot become a precise wall-clock ETA: flag
        # only an optional action containing the earliest possible instant.
        if earliest is not None and start <= earliest < end:
            actions.append({"kind": kind, "start": start, "end": end, "reason": "periodic_run_exposure"})
    return {"status": "review" if actions else "clear" if forecast or due is not None else "unavailable",
            "actions": actions[:24], "forecast": forecast, "periodic_due_in_run_min": due}


def _calculate(evidence: dict[str, Any], rows: list[dict[str, Any]],
               now: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    return learning.project(evidence, rows, now)


def live(coordinator: Any, now: float) -> dict[str, Any] | None:
    """Share one calculation across existing entities, without leaking identity."""
    evidence = getattr(coordinator, "_defrost_evidence", None)
    cache = getattr(coordinator, "_defrost_learning_projection", None)
    if not isinstance(evidence, dict) or not isinstance(cache, dict) or not evidence.get("source"):
        return None
    if evidence["source"] != cache.get("source"):
        return None
    summary: dict[str, Any] = cache["summary"]
    periodic = dict(summary["periodic"])
    current, original = _number(evidence.get("exposure_s")), _number(cache.get("exposure_s"))
    if (_fresh(evidence.get("ts"), now, SOURCE_FRESH_S)
            and _fresh(cache.get("computed_at"), now, PROJECTION_FRESH_S)):
        # Adjust only the bounded remaining compressor minutes; never fit a
        # model in the entity property or carry a countdown through a reset.
        if current is None or original is None or current < original:
            periodic.update(due_in_run_min=None, due_range_run_min=None)
        elif (due := _number(periodic.get("due_in_run_min"))) is not None:
            delta = (current - original) / 60
            bounds = periodic.get("due_range_run_min")
            if isinstance(bounds, list) and len(bounds) == 2:
                if delta <= bounds[1]:
                    periodic.update(due_in_run_min=round(max(0., due - delta), 1),
                                    due_range_run_min=[round(max(0., bound-delta), 1) for bound in bounds])
                else:
                    periodic.update(due_in_run_min=None, due_range_run_min=None)
            else:
                periodic.update(due_in_run_min=None, due_range_run_min=None)
        return {**summary, "periodic": periodic}
    periodic.update(status="stale", due_in_run_min=None, due_range_run_min=None)
    return {**summary, "status": "stale", "periodic": periodic,
            "icing": {**summary["icing"], "status": "stale", "risk": None},
            "anomaly": {**summary.get("anomaly", {}), "status": "unavailable"}}


async def async_apply(hass: Any, coordinator: Any, plan: dict[str, Any],
                      rolling: dict[str, Any], weather: Mapping[str, Any], now: float) -> None:
    """Use the Planner's existing cadence/executor and one bounded evidence snapshot."""
    evidence = getattr(coordinator, "_defrost_evidence", None)
    if not isinstance(evidence, dict) or not evidence.get("source"):
        return
    source = evidence["source"]
    summary, predicted = await hass.async_add_executor_job(
        _calculate, deepcopy(evidence), forecast_rows(weather, now), now)
    current = getattr(coordinator, "_defrost_evidence", None)
    if not isinstance(current, dict) or current.get("source") != source:
        return
    coordinator._defrost_learning_projection = {"source": source, "summary": summary, "computed_at": now, "exposure_s": evidence.get("exposure_s"),
                                                "weather_receipt": weather.get("ok_ts"),
                                                "weather_identity": weather.get("identity")}
    fresh = live(coordinator, now)
    assert fresh is not None  # source and cache were checked without yielding
    for view in (plan, rolling):
        view["defrost_learning"] = fresh
        view["defrost_review"] = review(view, fresh, predicted if fresh.get("status") != "stale" else [], now)


def plan_attributes(coordinator: Any, now: float) -> dict[str, Any]:
    """Invalidate stale or detached review data immediately, not at the next refresh."""
    plan = dict(getattr(coordinator, "day_plan", None) or {})
    if "defrost_learning" not in plan:
        return plan
    summary = live(coordinator, now)
    cache = getattr(coordinator, "_defrost_learning_projection", None) or {}
    weather_reader = getattr(coordinator, "_weather_aligned", None)
    weather = weather_reader(now, for_planning=True) if callable(weather_reader) else {}
    eligible = (forecast_rows(weather, now) if weather.get("ok_ts") == cache.get("weather_receipt")
                and weather.get("identity") == cache.get("weather_identity") else [])
    accepted = {row["ts"] for row in eligible}
    for view in (plan, dict(plan["rolling"])):
        if summary is None:
            view.pop("defrost_learning", None)
            view.pop("defrost_review", None)
        elif summary.get("status") == "stale":
            view["defrost_learning"] = summary
            view["defrost_review"] = review(view, summary, [], now)
        else:
            view["defrost_learning"] = summary
            forecast = [row for row in view["defrost_review"]["forecast"] if row["ts"] in accepted]
            view["defrost_review"] = review(view, summary, forecast, now)
        if view is not plan:
            plan["rolling"] = view
    return plan
