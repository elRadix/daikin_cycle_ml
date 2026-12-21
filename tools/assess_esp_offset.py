"""Offline-only comparison for #1439. Read a JSON array from stdin.

Each row contains one aligned main-zone snapshot. The reference must come
from an independently verified offset. All times are seconds before capture.
No network, HA imports, entity access or control paths.
"""
from __future__ import annotations

from collections import Counter
import json
from math import isfinite
from statistics import mean
import sys
from typing import Any


def compare(row: dict[str, Any]) -> float | str:
    """Return signed error in K, or the reason the sample was excluded."""
    if row.get("reference") != "independent":
        return "unverified"
    if row.get("mode") != "weather_dependent_heating":
        return "wrong_mode"
    for flag in ("defrost", "hot_water", "override", "limited"):
        if row.get(flag) is not False:
            return flag
    if not row.get("curve_revision") or row["curve_revision"] != row.get("setpoint_revision"):
        return "curve_changed"
    for key in ("outdoor_age", "setpoint_age", "reference_age", "curve_age"):
        age = row.get(key)
        if type(age) not in (int, float) or not 0 <= age <= 120:
            return "stale"
    fields = ("cold_c", "mild_c", "cold_lwt_c", "mild_lwt_c", "outdoor_c", "setpoint_c", "verified_k")
    values = [row.get(k) for k in fields]
    if not all(type(v) in (float, int) and isfinite(v) for v in values):
        return "invalid"
    cold, mild, high, low, outdoor, setpoint, verified = values
    if cold >= mild or high < low:
        return "invalid_curve"
    fraction = min(1.0, max(0.0, (outdoor - cold) / (mild - cold)))
    curve = high + fraction * (low - high)
    return round(setpoint - curve - verified, 6)


def evaluate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    errors, rejected = [], Counter()
    for row in rows:
        result = compare(row)
        if isinstance(result, str):
            rejected[result] += 1
        else:
            errors.append(abs(result))
    return {"use": "observation_only", "total": len(rows), "compared": len(errors),
            "exact": errors.count(0), "mae_k": mean(errors) if errors else None,
            "worst_k": max(errors, default=None), "excluded": dict(rejected)}


if __name__ == "__main__":
    print(json.dumps(evaluate(json.load(sys.stdin)), indent=2))
