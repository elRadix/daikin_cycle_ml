"""Local observational hot-water comparison, never a controller or qualification.

Read private JSON on stdin. All measurements must be independently acquired;
this verifier checks evidence structure and comparability, not authenticity.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from scripts.native_outcome import numeric

BOUNDARIES = ("installation", "route_binding", "electricity_boundary", "comfort_boundary", "stock_boundary")
METERS = ("electricity_kwh", "delivered_kwh", "delivered_l", "stock_start_kwh", "stock_end_kwh",
          "cold_inlet_c", "ambient_c", "min_outlet_c", "comfort_target_c", "start", "end")


def measured(row: dict[str, Any]) -> bool:
    """Reject estimates, missing demand, confounders and shared meter loads."""
    return bool(all(row.get(k) is True for k in ("complete", "tap_metered", "stock_metered", "input_metered",
                                                "includes_backup", "includes_booster", "whole_service_window", "fresh_measurements"))
                and all(row.get(k) is False for k in ("override", "competing", "disinfection", "confounded", "other_heat_source"))
                and row.get("input_scope") == "dhw_only"
                and all(isinstance(row.get(k), str) and row[k] for k in BOUNDARIES)
                and numeric(*(row.get(k) for k in METERS))
                and 0 < row["start"] < row["end"] and 4*3600 <= row["end"]-row["start"] <= 7*86400
                and 0 < row["electricity_kwh"] <= 1000 and 0 < row["delivered_kwh"] <= 1000
                and 0 < row["delivered_l"] <= 10000 and 0 <= row["stock_start_kwh"] <= 100
                and 0 <= row["stock_end_kwh"] <= 100 and -40 <= row["ambient_c"] <= 50
                and 0 <= row["cold_inlet_c"] <= 35
                and 35 <= row["comfort_target_c"] <= row["min_outlet_c"] <= 60
                and type(row.get("requests")) is int and row["requests"] > 0
                and type(row.get("unmet_requests")) is int and row["unmet_requests"] == 0)


def compare(data: dict[str, Any]) -> dict[str, Any]:
    """Reference minus controlled electricity for an equivalent measured service."""
    event, actual, base = (data.get(key) for key in ("event", "actual", "baseline"))
    if not isinstance(event, dict) or not isinstance(actual, dict) or not isinstance(base, dict):
        return {"excluded": "missing_window"}
    if (event.get("complete") is not True or event.get("independent_readback") is not True
            or event.get("returned") is not True or not event.get("proposal")
            or event["proposal"] != actual.get("proposal") or not event.get("route_binding")
            or event["route_binding"] != actual.get("route_binding")
            or not numeric(event.get("applied_at"), event.get("measured"))
            or not 0 < event["applied_at"] < event["measured"]):
        return {"excluded": "readback"}
    if not measured(actual) or not measured(base):
        return {"excluded": "measurement"}
    if (actual.get("uncontrolled") is not False or base.get("uncontrolled") is not True
            or base.get("proposal") or base["end"] > actual["start"]
            or not actual["start"] <= event["applied_at"] < event["measured"] < actual["end"]
            or actual["end"]-actual["start"] != base["end"]-base["start"]
            or any(actual[k] != base[k] for k in (*BOUNDARIES, "requests", "comfort_target_c"))
            or any(abs(actual[k]-base[k]) > .05*base[k] for k in ("delivered_l", "delivered_kwh"))
            or any(abs(actual[k]-base[k]) > .25 for k in ("stock_start_kwh", "stock_end_kwh"))
            or any(abs(actual[k]-base[k]) > 1 for k in ("ambient_c", "cold_inlet_c", "min_outlet_c"))):
        return {"excluded": "unmatched"}
    # Omit private installation/route/meter identifiers from the result.
    return {"basis": "matched_dhw_service_observation", "causal": False,
            "observed_electricity_difference_kwh": round(base["electricity_kwh"]-actual["electricity_kwh"], 5),
            "actual_electricity_kwh": actual["electricity_kwh"], "baseline_electricity_kwh": base["electricity_kwh"]}


def _windows(pair: Any) -> list[dict[str, Any]]:
    """Include even invalid meter rows in the overlap fence."""
    if not isinstance(pair, dict):
        return []
    return [row for key in ("actual", "baseline") if isinstance(row := pair.get(key), dict)
            and numeric(row.get("start"), row.get("end")) and 0 < row["start"] < row["end"]]


def _conflict(pair: dict[str, Any], other: Any) -> bool:
    if isinstance(other, dict) and isinstance(other.get("event"), dict):
        if pair["event"]["proposal"] == other["event"].get("proposal"):
            return True
    # Comparisons must be independent; a baseline cannot be reused and even a
    # rejected, partially overlapping row can contaminate a matched observation.
    return any(a["start"] < b["end"] and b["start"] < a["end"]
               for a in _windows(pair) for b in _windows(other))


def _periods(start: float, zone: ZoneInfo) -> tuple[tuple[str, float], tuple[str, float]]:
    day = datetime.fromtimestamp(start, zone).date()
    iso = day.isocalendar()
    week_end = day + timedelta(days=7-day.weekday())
    month_end = day.replace(day=28) + timedelta(days=4)
    month_end = month_end.replace(day=1)
    return ((f"{iso.year}-W{iso.week:02d}", datetime.combine(week_end, time(), zone).timestamp()),
            (day.strftime("%Y-%m"), datetime.combine(month_end, time(), zone).timestamp()))


def _add(period: dict[str, Any], pair: dict[str, Any]) -> None:
    actual, baseline = pair["actual"], pair["baseline"]
    period["matched_pairs"] += 1
    period["sampled_hours"] += (actual["end"]-actual["start"])/3600
    period["actual_electricity_kwh"] += actual["electricity_kwh"]
    period["baseline_electricity_kwh"] += baseline["electricity_kwh"]


def evaluate(data: dict[str, Any]) -> dict[str, Any]:
    """Single-pair compatibility or a private batch of independent matched samples.

    Aggregate complete pairs only, never extrapolate a period or imply that
    unmetered outcomes are zero. The supplied cutoff is the observation cutoff,
    not proof of when a file was assembled.
    """
    if "pairs" not in data:
        return compare(data)
    pairs, cutoff, tz = data["pairs"], data.get("as_of"), data.get("timezone")
    if (not isinstance(pairs, list) or not isinstance(cutoff, (int, float))
            or not numeric(cutoff) or not 0 < cutoff < 4102444800
            or not isinstance(tz, str)):
        return {"excluded": "invalid_period"}
    try:
        zone = ZoneInfo(tz)
    except (ValueError, ZoneInfoNotFoundError):
        return {"excluded": "invalid_period"}
    excluded: Counter[str] = Counter()
    accepted = []
    for i, pair in enumerate(pairs):
        result = compare(pair) if isinstance(pair, dict) else {"excluded": "missing_window"}
        if "excluded" in result:
            excluded[result["excluded"]] += 1
        elif pair["actual"]["end"] > cutoff:
            excluded["not_mature"] += 1
        elif any(_conflict(pair, other) for j, other in enumerate(pairs) if i != j):
            excluded["overlapping_windows"] += 1
        else:
            accepted.append(pair)
    # A boundary change invalidates aggregation, even if each pair is individually
    # comparable. Require a separate batch per installation and exact meter scope.
    if len({tuple(row["actual"][k] for k in BOUNDARIES) for row in accepted}) > 1:
        excluded["mixed_boundaries"] += len(accepted)
        accepted = []
    reports: dict[str, dict[str, dict[str, Any]]] = {"weekly": {}, "monthly": {}}
    crossed = dict.fromkeys(reports, 0)
    for pair in accepted:
        a = pair["actual"]
        for kind, (label, end) in zip(reports, _periods(a["start"], zone), strict=True):
            if a["end"] > end:
                crossed[kind] += 1
                continue
            period = reports[kind].setdefault(label, dict(matched_pairs=0, sampled_hours=0.0,
                                                          actual_electricity_kwh=0.0, baseline_electricity_kwh=0.0,
                                                          basis="matched_samples_only"))
            _add(period, pair)
    for periods in reports.values():
        for period in periods.values():
            period["observed_electricity_difference_kwh"] = round(
                period["baseline_electricity_kwh"]-period["actual_electricity_kwh"], 5)
            for key in ("sampled_hours", "actual_electricity_kwh", "baseline_electricity_kwh"):
                period[key] = round(period[key], 5)
    return {"basis": "matched_dhw_service_observation", "causal": False, "matched_pairs": len(accepted),
            "excluded": dict(excluded), "cross_period": crossed, **reports}


if __name__ == "__main__":
    print(json.dumps(evaluate(json.load(sys.stdin)), allow_nan=False))
