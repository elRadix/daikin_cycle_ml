"""As-issued battery input forecast checks; never infer adoption or savings."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .battery_advice import H, number

KEY = "battery_charge_advice_v1"
MAX_RECORDS = 31
MATURITY = 2 * H
WAIT = 72 * H


def expected(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, float]]:
    """Regrid only fully covered UTC hours, matching Recorder meter buckets."""
    if not rows:
        return []
    start, end = number(rows[0].get("start")), number(rows[-1].get("end"))
    if start is None or end is None or not start < end <= start + 24 * H:
        return []
    result = []
    for h in range(math.ceil(start / H) * int(H), math.floor(end / H) * int(H), int(H)):
        coverage = pv = load = 0.
        for row in rows:
            a, b = number(row.get("start")), number(row.get("end"))
            if a is None or b is None or not 0 < b - a <= H:
                return []
            span = min(b, h + H) - max(a, h)
            if span <= 0:
                continue
            values = [number(row.get(k)) for k in ("pv_kwh", "house_kwh", "heat_kwh", "water_kwh", "ev_kwh")]
            if any(v is None or v < 0 for v in values):
                return []
            coverage += span
            pv += float(values[0] or 0.) * span / (b - a)
            load += sum(float(v or 0.) for v in values[1:]) * span / (b - a)
        if abs(coverage - H) > 1e-6:
            return []
        result.append({"ts": h, "pv": pv, "load": load})
    return result


def restore(payload: Any) -> list[dict[str, Any]]:
    """Reject malformed persisted data instead of blocking the Planner."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("records"), list):
        return []
    records = []
    for r in payload["records"][-MAX_RECORDS:]:
        if (not isinstance(r, dict) or not isinstance(r.get("night"), str)
                or not isinstance(r.get("source"), str) or number(r.get("end")) is None
                or r.get("status") not in ("pending", "source_changed", "incomplete", "scored")):
            continue
        forecast = r.get("forecast")
        if not isinstance(forecast, list) or not forecast or not all(isinstance(p, Mapping) and all(
            number(p.get(k)) is not None for k in ("ts", "pv", "load")) for p in forecast):
            continue
        records.append(dict(r))
    return records


def update(records: Sequence[Mapping[str, Any]], *, now: float, night: str, source: str,
           status: Mapping[str, Any] | None, observations: Mapping[float, Mapping[str, float]]) -> list[dict[str, Any]]:
    """First issued scenario per civil night; compare after complete observations."""
    kept = [dict(record) for record in records]
    for record in kept:
        if record.get("status") != "pending":
            continue
        if record["source"] != source:
            record["status"] = "source_changed"
            continue
        if now < record["end"] + MATURITY:
            continue
        scored = [(row, observations.get(row["ts"])) for row in record["forecast"]]
        if not all(actual is not None and number(actual.get("pv")) is not None
                   and number(actual.get("load")) is not None for _, actual in scored):
            if now >= record["end"] + WAIT:
                record["status"] = "incomplete"
            continue
        pairs = [(row, actual or {}) for row, actual in scored]
        record.update({"status": "scored", "hours": len(pairs),
                       "pv_mae_kwh": round(sum(abs(pred["pv"] - actual["pv"]) for pred, actual in pairs) / len(pairs), 3),
                       "load_mae_kwh": round(sum(abs(pred["load"] - actual["load"]) for pred, actual in pairs) / len(pairs), 3)})
    if (status is not None and status.get("status") == "estimated"
            and not any(record["night"] == night for record in kept)):
        forecast = expected((status.get("proposed") or {}).get("rows") or [])
        end = number(status.get("end"))
        if forecast and end is not None and now < end:
            kept.append({"night": night, "issued_ts": now, "source": source, "currency": status.get("currency"),
                         "target_soc": status.get("target_soc"), "proposed_soc": status.get("proposed_soc"),
                         "end": end, "status": "pending", "forecast": forecast})
    return kept[-MAX_RECORDS:]


def public(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    latest = next((r for r in reversed(records) if r.get("status") != "pending"), None)
    return {"pending": sum(r.get("status") == "pending" for r in records),
            "last": {k: latest.get(k) for k in ("night", "status", "hours", "pv_mae_kwh", "load_mae_kwh")} if latest else None}
