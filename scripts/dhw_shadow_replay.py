#!/usr/bin/env python3
"""Replay offline DHW days against two supplied reheat schedules."""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path
from typing import Any

EPS_KWH = 0.01
HOUR_S = 3600


class EvidenceError(ValueError):
    """The input does not establish a comparable day."""


def _number(raw: Any, label: str, *, low: float = 0.0, high: float) -> float:
    if type(raw) not in (int, float) or not low <= raw <= high or not math.isfinite(raw):
        raise EvidenceError(label)
    return float(raw)


def _windows(raw: Any, step: int, duration: int) -> list[str | None]:
    slots: list[str | None] = [None] * (duration // step)
    if not isinstance(raw, list):
        raise EvidenceError("expected an explicit schedule")
    for item in raw:
        if not isinstance(item, dict):
            raise EvidenceError("invalid reheat window")
        start, end, kind = (item.get(k) for k in ("start_s", "end_s", "source"))
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= duration
                or start % step or end % step or kind not in ("heat_pump", "backup")):
            raise EvidenceError("invalid or unaligned reheat window")
        for i in range(start // step, end // step):
            if slots[i] is not None:
                raise EvidenceError("overlapping reheat windows")
            slots[i] = kind
    return slots


def _simulate(rows: list[dict[str, Any]], slots: list[str | None], *, runtime_h: float,
              initial: float, capacity: float) -> dict[str, Any]:
    stored = initial
    underserved = supply = electricity = backup = cost = 0.0
    priced = True
    starts = backup_starts = misses = 0
    previous = None
    for row, source in zip(rows, slots, strict=True):
        # Known demand and standing loss are identical for the two scenarios.
        # Debit them before making heat in this interval to avoid crediting
        # heat we cannot establish was available at the time of the draw.
        stored = max(0.0, stored - row["loss"])
        draw = row["draw"]
        served = min(draw, stored)
        misses += int(draw - served > 1e-9)
        underserved += draw - served
        stored -= served
        feed = 0.0
        if source:
            cop = row["cop"] if source == "heat_pump" else 1.0
            heat = min(capacity - stored, row[source] * runtime_h * cop)
            feed = heat / cop
            electricity += feed
            stored += heat
            if source == "backup":
                backup += feed
            if feed > 1e-9:
                if source != previous:
                    starts += int(source == "heat_pump")
                    backup_starts += int(source == "backup")
                rate = row["rate"]
                if rate is None:
                    priced = False
                else:
                    cost += feed * rate
        previous = source if feed > 1e-9 else None
        supply += served
    return {"draw_served_kwh": supply, "unmet_draw_kwh": underserved, "shortfall_intervals": misses,
            "end_reserve_kwh": stored, "electric_kwh": electricity, "backup_electric_kwh": backup,
            "heat_pump_starts": starts, "backup_starts": backup_starts, "electric_cost": cost if priced else None}


def _outcome(normal: dict[str, Any], preview: dict[str, Any], comparable_cost: bool) -> str:
    if (preview["unmet_draw_kwh"] > normal["unmet_draw_kwh"] + EPS_KWH
            or preview["shortfall_intervals"] > normal["shortfall_intervals"]
            or preview["end_reserve_kwh"] < normal["end_reserve_kwh"] - EPS_KWH):
        return "keep_normal_service_or_reserve"
    if (preview["unmet_draw_kwh"] < normal["unmet_draw_kwh"] - EPS_KWH
            or preview["shortfall_intervals"] < normal["shortfall_intervals"]):
        return "preview_models_less_shortfall"
    if comparable_cost and preview["electric_cost"] < normal["electric_cost"] - 1e-9:
        return "preview_models_lower_cost"
    return "no_demonstrated_gain" if comparable_cost else "cost_evidence_missing"


def compare_day(data: Any) -> dict[str, Any]:
    """Fail closed on incomplete physical inputs; missing tariff only blocks price."""
    try:
        if not isinstance(data, dict):
            raise EvidenceError("expected a day object")
        duration, step, raw_rows = (data.get(key) for key in ("duration_s", "step_s", "intervals"))
        if (type(duration) is not int or duration not in (23 * HOUR_S, 24 * HOUR_S, 25 * HOUR_S)
                or type(step) is not int or not 60 <= step <= 900 or duration % step
                or not isinstance(raw_rows, list) or len(raw_rows) != duration // step):
            raise EvidenceError("expected a complete regular 23/24/25-hour day")
        capacity = _number(data.get("capacity_kwh"), "usable tank capacity", low=0.01, high=100)
        initial = _number(data.get("initial_kwh"), "starting reserve", high=capacity)
        normal = _windows(data.get("normal"), step, duration)
        preview = _windows(data.get("preview"), step, duration)
        rows = []
        for i, raw in enumerate(raw_rows):
            if not isinstance(raw, dict) or type(raw.get("offset_s")) is not int or raw["offset_s"] != i * step:
                raise EvidenceError("intervals must start at zero and be ordered, gap-free and non-duplicated")
            row: dict[str, Any] = {
                "loss": _number(raw.get("loss_kwh"), "standing loss", high=capacity),
                "draw": _number(raw.get("draw_kwh"), "draw energy", high=4 * capacity),
                "rate": raw.get("tariff_per_kwh"),
            }
            if row["rate"] is not None:
                try:
                    row["rate"] = _number(row["rate"], "tariff", low=-100, high=100)
                except EvidenceError:
                    row["rate"] = None
            active = {normal[i], preview[i]} - {None}
            for source in active:
                row[str(source)] = _number(raw.get(f"{source}_kw"), f"{source} input power", low=0.001, high=100)
            if "heat_pump" in active:
                row["cop"] = _number(raw.get("heat_pump_cop"), "heat pump COP", low=0.5, high=10)
            rows.append(row)
        basis = data.get("evidence")
        if basis not in ("recorded_day_inputs", "synthetic"):
            raise EvidenceError("declare recorded_day_inputs or synthetic evidence")
    except EvidenceError as err:
        return {"basis": "modeled", "outcome": "insufficient_evidence", "reason": str(err)}
    a = _simulate(rows, normal, runtime_h=step / HOUR_S, initial=initial, capacity=capacity)
    b = _simulate(rows, preview, runtime_h=step / HOUR_S, initial=initial, capacity=capacity)
    comparable_cost = (a["electric_cost"] is not None and b["electric_cost"] is not None
                       and isinstance(data.get("currency"), str) and bool(data["currency"].strip()))
    if not comparable_cost:
        a["electric_cost"] = b["electric_cost"] = None
    outcome = _outcome(a, b, comparable_cost)
    return {"basis": "modeled", "input_evidence": basis, "normal": a, "preview": b,
            "outcome": outcome, "currency": data["currency"] if comparable_cost else None,
            "modeled_cost_reduction": a["electric_cost"] - b["electric_cost"]
            if outcome == "preview_models_lower_cost" else None}



_SUMS = ("draw_served_kwh", "unmet_draw_kwh", "shortfall_intervals", "electric_kwh",
         "backup_electric_kwh", "heat_pump_starts", "backup_starts")


def compare_days(days: Any) -> dict[str, Any]:
    """Compare paired days without hiding a bad or unscorable day in the average."""
    if not isinstance(days, list) or not days:
        return {"basis": "modeled", "outcome": "insufficient_evidence", "reason": "expected a non-empty days array"}
    dates: set[str] = set()
    results = []
    for day in days:
        label = day.get("date") if isinstance(day, dict) else None
        try:
            if not isinstance(label, str) or date.fromisoformat(label).isoformat() != label or label in dates:
                raise ValueError("invalid or duplicate date")
        except ValueError:
            return {"basis": "modeled", "outcome": "insufficient_evidence", "reason": "use distinct ISO local dates"}
        dates.add(label)
        results.append({"date": label, **compare_day(day)})
    valid = [item for item in results if item["outcome"] != "insufficient_evidence"]
    bases = {item["input_evidence"] for item in valid}
    counts = {"requested": len(days), "compared": len(valid), "excluded": len(days) - len(valid)}
    if len(bases) != 1:
        return {"basis": "modeled", "outcome": "insufficient_evidence", "counts": counts, "days": results,
                "reason": "do not mix synthetic and recorded days" if bases else "no comparable days"}
    currencies = {item["currency"] for item in valid}
    priced = len(currencies) == 1 and None not in currencies and len(valid) == len(days)
    totals: dict[str, dict[str, float | None]] = {}
    for mode in ("normal", "preview"):
        totals[mode] = {key: sum(item[mode][key] for item in valid) for key in _SUMS}
        totals[mode]["electric_cost"] = sum(item[mode]["electric_cost"] for item in valid) if priced else None
    blocked = [item["date"] for item in valid if item["outcome"] == "keep_normal_service_or_reserve"]
    if blocked:
        outcome = "keep_normal_service_or_reserve"
    elif counts["excluded"]:
        outcome = "insufficient_evidence"
    elif any(item["outcome"] == "preview_models_less_shortfall" for item in valid):
        outcome = "preview_models_less_shortfall"
    elif priced and sum(item["normal"]["electric_cost"] - item["preview"]["electric_cost"] for item in valid) > 1e-9:
        outcome = "preview_models_lower_cost"
    else:
        outcome = "no_demonstrated_gain" if priced else "cost_evidence_missing"
    reduction = sum(item["normal"]["electric_cost"] - item["preview"]["electric_cost"] for item in valid) \
        if outcome == "preview_models_lower_cost" else None
    return {"basis": "modeled", "input_evidence": next(iter(bases)), "outcome": outcome,
            "counts": counts, "compared_totals": totals, "service_regression_dates": blocked,
            "currency": next(iter(currencies)) if priced else None, "modeled_cost_reduction": reduction,
            "days": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="read-only JSON input (see docs/DHW_SHADOW_REPLAY.md)")
    args = parser.parse_args()
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as err:
        parser.error(str(err))
    result = compare_days(data['days']) if isinstance(data, dict) and 'days' in data else compare_day(data)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if result["outcome"] == "insufficient_evidence" else 0


if __name__ == "__main__":
    raise SystemExit(main())
