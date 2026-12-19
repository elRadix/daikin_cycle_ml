"""Compare one local field-review event with two independently metered windows.

Run python scripts/native_outcome.py < private-comparison.json. This audit never
grants readiness, changes a model, authenticates an export or estimates savings.
"""
from __future__ import annotations

import json
import math
import sys
from typing import Any

METERS = ("heat_kwh", "electricity_kwh", "gas_kwh", "solar_kwh", "cost")
VALUES = (*METERS, "start", "end", "room_min_c", "room_mean_c", "room_end_c",
          "target_c", "outdoor_c", "electric_rate", "gas_rate", "export_rate")


def numeric(*values: Any) -> bool:
    return all(type(v) in (float, int) and math.isfinite(v) for v in values)


def valid(row: dict[str, Any]) -> bool:
    return bool(row.get("complete") is True and row.get("override") is False
                and row.get("confounded") is False and row.get("metered") is True
                and numeric(*(row.get(k) for k in VALUES))
                and 0 < row["start"] < row["end"] and 10 <= row["target_c"] <= 30
                and row["target_c"] <= row["room_min_c"] <= row["room_mean_c"] <= 35
                and row["room_min_c"] <= row["room_end_c"] <= 35
                and -40 <= row["outdoor_c"] <= 45 and row["heat_kwh"] > 0
                and row["gas_kwh"] >= 0 and row["electricity_kwh"] >= row["solar_kwh"] >= 0
                and row["gas_kwh"] + row["electricity_kwh"] > 0)


def compare(data: dict[str, Any]) -> dict[str, Any]:
    """Act minus reference. A difference is observational, never a causal estimate."""
    event, actual, base = (data.get(key) for key in ("event", "actual", "baseline"))
    if not isinstance(event, dict) or not isinstance(actual, dict) or not isinstance(base, dict):
        return {"excluded": "missing_window"}
    if (not event.get("proposal") or event["proposal"] != actual.get("proposal")
            or not numeric(*(event.get(k) for k in ("before", "requested", "restored", "applied_at", "measured")))
            or event["before"] != event["restored"] or event["before"] == event["requested"]
            or not 0 < event["applied_at"] < event["measured"]):
        return {"excluded": "readback"}
    if not valid(actual) or not valid(base):
        return {"excluded": "measurement"}
    if (not actual.get("installation") or actual["installation"] != base.get("installation")
            or actual["start"] != event["applied_at"] or actual["end"] < event["measured"]
            or base["end"] > actual["start"] or base.get("uncontrolled") is not True
            or base.get("proposal") or actual["end"]-actual["start"] != base["end"]-base["start"]
            or any(actual[k] != base[k] for k in ("target_c", "electric_rate", "gas_rate", "export_rate"))
            or any(abs(actual[k]-base[k]) > .2 for k in ("room_min_c", "room_mean_c", "room_end_c"))
            or abs(actual["outdoor_c"]-base["outdoor_c"]) > .5
            or abs(actual["heat_kwh"]-base["heat_kwh"]) > .05 * base["heat_kwh"]):
        return {"excluded": "unmatched"}
    return {"observed_difference": {k: round(actual[k]-base[k], 5) for k in (*METERS, "room_mean_c")}}


if __name__ == "__main__":
    print(json.dumps(compare(json.load(sys.stdin)), allow_nan=False))
