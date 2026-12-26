"""Local observational hot-water comparison, never a controller or qualification.

Read private JSON on stdin. All measurements must be independently acquired;
this verifier checks evidence structure and comparability, not authenticity.
"""
from __future__ import annotations

import json
import sys
from typing import Any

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


if __name__ == "__main__":
    print(json.dumps(compare(json.load(sys.stdin)), allow_nan=False))
