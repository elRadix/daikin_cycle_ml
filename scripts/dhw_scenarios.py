"""Offline context, peak demand and post-reheat diagnostics for #1996 and #1519."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from itertools import accumulate
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from scripts.dhw_policy_replay import _identity
from scripts.dhw_shadow_replay import EvidenceError, _number

CONTEXTS = ("normal", "guests", "home_office", "school_break")
DAY = dt.timedelta(days=1)


def _demand(data: dict[str, Any], source: tuple[Any, ...], issued: float) -> dict[str, Any]:
    """Only use complete reconciled prior days known at issuance, including real zeros."""
    zone = ZoneInfo(data["zone"])
    target = dt.date.fromisoformat(data["target"])
    midnight = dt.datetime.combine(target, dt.time(), zone).timestamp()
    context = data["context"]
    days = data["days"]
    if (context not in CONTEXTS or not midnight - 86400 <= issued < midnight
            or not isinstance(days, list) or not 1 <= len(days) <= 56):
        raise EvidenceError("invalid horizon or temporary context")
    seen = set()
    curves = []
    for row in days:
        date = dt.date.fromisoformat(row["date"])
        if row.get("evidence") != data["evidence"] or _identity(row) != source or date in seen or not target - 56 * DAY <= date < target:
            raise EvidenceError("mixed, duplicate or out of window")
        seen.add(date)
        if (row.get("complete") is not True or row.get("reconciled") is not True
                or row.get("context") != context or (date.weekday() < 5) != (target.weekday() < 5)):
            continue
        end = dt.datetime.combine(date + DAY, dt.time(), zone).timestamp()
        recorded = _number(row["recorded"], "recorded", high=1e11)
        # A 24-bin export cannot distinguish both folds or prove a missing hour.
        if end - dt.datetime.combine(date, dt.time(), zone).timestamp() != 86400 or not end <= recorded <= issued:
            continue
        bins = row["hourly_kwh"]
        if not isinstance(bins, list) or len(bins) != 24:
            raise EvidenceError("incomplete hourly trace")
        curves.append(list(accumulate(_number(v, "draw", high=100) for v in bins)))
    report: dict[str, Any] = {"days": len(curves), "context": context}
    if (len(curves) < 8
            or dt.datetime.combine(target + DAY, dt.time(), zone).timestamp() - midnight != 86400):
        return {**report, "status": "insufficient_evidence"}
    # Take quantiles of whole-day trajectories. Summing separate hourly
    # extremes could create a day never observed in this household.
    columns = list(zip(*curves, strict=True))
    return {**report, "status": "available",
            "p50_kwh": [round(median(col), 4) for col in columns],
            "p90_kwh": [round(sorted(col)[math.ceil(.9 * len(col)) - 1], 4) for col in columns]}


def _runs(data: dict[str, Any], source: tuple[Any, ...], issued: float) -> dict[str, Any]:
    """Keep heater energy out of compressor COP and isolate defrost observations."""
    runs = data["runs"]
    if not isinstance(runs, list) or not 1 <= len(runs) <= 336:
        raise EvidenceError("unbounded runs")
    previous = 0.
    mixing = pairs = 0
    metered = 0
    auxiliary = 0.
    groups: dict[str, list[tuple[float, float]]] = {"ordinary": [], "defrost": []}
    for run in runs:
        if run.get("evidence") != data["evidence"] or _identity(run) != source:
            raise EvidenceError("different source")
        start, end, recorded = (_number(run[k], k, high=issued) for k in ("start", "end", "recorded"))
        if start < previous or not start + 300 <= end <= min(recorded, start + 21600):
            raise EvidenceError("overlapping or incomplete run")
        previous = end
        if run.get("meter_split_verified") is not True or type(run.get("defrost")) is not bool:
            continue
        heat, power, backup = (_number(run[k], k, high=100) for k in
                               ("compressor_heat_kwh", "compressor_electric_kwh", "auxiliary_electric_kwh"))
        metered += 1
        auxiliary += backup
        if not power and heat:
            raise EvidenceError("unmetered compressor")
        if power > 0:
            samples = groups["defrost" if run["defrost"] else "ordinary"]
            samples.append((_number(heat / power, "cop", high=10), power * 3600 / (end - start)))
        if (backup or not power or not heat or run["defrost"] or run.get("idle_verified") is not True
                or run.get("no_draw_verified") is not True or run.get("positions_verified") is not True):
            continue
        after = _number(run["after"], "after", high=recorded)
        if not end + 300 <= after <= end + 1200 or _number(run["pair_age_s"], "age", high=1e6) > 120:
            continue
        previous = after
        lo, hi, later_lo, later_hi = (_number(run[k], k, high=90) for k in
                                      ("lower_c", "upper_c", "after_lower_c", "after_upper_c"))
        pairs += 1
        if hi - lo >= 3 and later_lo >= lo + 1 and later_hi <= hi - 1 and later_lo <= later_hi:
            mixing += 1
    return {"idle_pairs": pairs, "possible_mixing": mixing if pairs else None,
            "metered_runs": metered, "excluded_runs": len(runs) - metered,
            "metered_auxiliary_kwh": round(auxiliary, 4) if metered else None,
            "compressor": {name: {"runs": len(rows), "median_cop": round(median(x[0] for x in rows), 3),
                                  "median_kw": round(median(x[1] for x in rows), 3)}
                           for name, rows in groups.items() if rows}}


def compare(data: dict[str, Any]) -> dict[str, Any]:
    """No integration imports, writes, simulated control or evidence promotion."""
    result: dict[str, Any] = {"mode": "comparison_only"}
    try:
        source = _identity(data)
        issued = _number(data["issued"], "issued", high=1e11)
        if data["evidence"] not in ("synthetic", "historical"):
            raise EvidenceError("unknown basis")
        return {**result, "basis": data["evidence"], "demand": _demand(data, source, issued),
                "thermal": _runs(data, source, issued)}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError):
        return {**result, "status": "insufficient_evidence"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    print(json.dumps(compare(json.loads(parser.parse_args().path.read_text(encoding="utf-8")))))
