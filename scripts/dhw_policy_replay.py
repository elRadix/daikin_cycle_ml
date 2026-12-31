"""Offline, source-bound thermal validation and opt-in schedule research (#1996)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
from typing import Any

from scripts.dhw_shadow_replay import EvidenceError, _number, _windows, compare_day

PROFILES = ("comfort", "balanced", "economy")
BACKENDS = ("espaltherma_v1", "espaltherma_v2", "p1p2", "onecta")


def _identity(data: dict[str, Any]) -> tuple[Any, ...]:
    keys = ("backend", "model", "route", "primary", "upper", "epoch")
    values = tuple(data.get(k) for k in keys)
    if (any(not isinstance(x, str) or not x.strip() for x in values)
            or values[0] not in BACKENDS or values[3] == values[4]
            or data.get("mapping_verified") is not True or data.get("volume_verified") is not True):
        raise EvidenceError("unverified installation")
    return (*values, _number(data.get("litres"), "volume", low=1, high=2000))


def _cycle(row: dict[str, Any], source: tuple[Any, ...], cutoff: float) -> tuple[float, ...]:
    if (_identity(row) != source or row.get("compressor_only") is not True
            or row.get("defrost") is not False or row.get("auxiliary") is not False
            or row.get("full") is not True or row.get("independent_meter") is not True):
        raise EvidenceError("incomparable run")
    start, end, recorded = (_number(row[k], k, high=cutoff) for k in ("start", "end", "recorded"))
    lower, upper, final = (_number(row[k], k, high=90) for k in ("lower_c", "upper_c", "final_c"))
    age = _number(row["probe_age_s"], "age", high=120)
    ambient = _number(row["outside_c"], "ambient", low=-50, high=60)
    if start < age or not start + 300 <= end <= min(start + 21600, recorded) or final - lower < 3:
        raise EvidenceError("invalid run boundary")
    heat = _number(row["heat_kwh"], "heat", low=.01, high=100)
    power = _number(row["electric_kwh"], "electric", low=.01, high=100)
    loss = _number(row["loss_kw"], "loss", high=2)
    reserve = _number(row["delivered_kwh"], "independent reserve", high=100)
    cop = _number(heat / power, "COP", low=.5, high=10)
    hours = (end - start) / 3600
    net = _number(heat / hours - loss, "net heat", low=.01, high=100)
    return start, end, recorded, lower, upper - lower, final, ambient, hours, cop, net, reserve


def thermal(data: dict[str, Any]) -> dict[str, Any]:
    """Score paired and single-probe estimates on the same later full runs."""
    source = _identity(data)
    cutoff = _number(data["as_of"], "cutoff", high=1e11)
    rows = data["cycles"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 336:
        raise EvidenceError("bounded cycles required")
    runs = [_cycle(row, source, cutoff) for row in rows]
    errors: list[list[float]] = []
    qualified: list[tuple[float, ...]] = []
    for i, current in enumerate(runs):
        start, _, _, lower, gap, final, ambient, hours, cop, _, delivered = current
        if i and runs[i - 1][1] > start:
            raise EvidenceError("overlapping or unordered runs")
        # Never use the actual endpoint to choose peers. The expected endpoint
        # must have been known at request time, before the held-out outcome.
        target = _number(rows[i]["planned_c"], "planned target", high=90)
        if abs(target - final) > 1 or target <= lower:
            continue
        peers = [r for r in qualified if r[2] <= start and abs(r[3] - lower) <= 3
                 and abs(r[5] - target) <= 2 and abs(r[6] - ambient) <= 5]
        qualified.append(current)
        paired = [r for r in peers if abs(r[4] - gap) <= 2]
        if len(paired) < 4 or len(peers) == len(paired):
            continue
        outcome = []
        for pool in (peers, paired):
            # Scale observed net energy per kelvin to this planned lift.
            energy = median(r[9] * r[7] / (r[5] - r[3]) for r in pool) * (target - lower)
            duration = energy / median(r[9] for r in pool)
            prediction = median(r[10] for r in pool)
            outcome.extend([abs(hours - duration) * 60, abs(cop - median(r[8] for r in pool)),
                            abs(delivered - prediction), max(0., prediction - delivered)])
        errors.append(outcome)
    names = ("minutes_mae", "cop_mae", "reserve_mae_kwh", "reserve_overestimate_kwh")
    return {"scored": len(errors), "excluded": len(rows) - len(errors),
            "status": "comparison_available" if len(errors) >= 8 else "insufficient_evidence",
            "models": {name: {metric: round(sum(e[i * 4 + j] for e in errors) / len(errors), 4)
                              for j, metric in enumerate(names)}
                       for i, name in enumerate(("primary", "paired"))} if len(errors) >= 8 else {}}


def _evaluate(day: dict[str, Any], windows: list[dict[str, Any]], floor: float) -> dict[str, Any]:
    compared = compare_day({**day, "normal": windows, "preview": windows})
    if not compared.get("normal") or compared["normal"]["electric_cost"] is None:
        raise EvidenceError("incomplete day or pricing")
    metrics = compared["normal"]
    step = day["step_s"]
    slots = _windows(windows, step, day["duration_s"])
    cost = grid = solar = 0.
    stock = day["initial_kwh"]
    minimum = stock
    for row, source in zip(day["intervals"], slots, strict=True):
        stock = max(0., stock - row["loss_kwh"] - row["draw_kwh"])
        minimum = min(minimum, stock)
        if source is None:
            continue
        if source != "heat_pump" or row.get("allowed") is not True:
            raise EvidenceError("protected window or unsupported source")
        cop = row["heat_pump_cop"]
        feed = min((day["capacity_kwh"] - stock) / cop, row["heat_pump_kw"] * step / 3600)
        stock += feed * cop
        pv, home, battery = (_number(row[k], k, high=100) for k in ("pv_kwh", "home_kwh", "battery_reserved_kwh"))
        export, opportunity = (_number(row[k], k, low=-100, high=100)
                               for k in ("export_per_kwh", "battery_value_per_kwh"))
        used = min(feed, max(0., pv - home - battery))
        solar += used
        grid += feed - used
        tariff = _number(row["tariff_per_kwh"], "tariff", low=-100, high=100)
        cost += used * max(export, opportunity) + (feed - used) * tariff
    return {**metrics, "grid_kwh": grid, "solar_kwh": solar, "opportunity_cost": cost,
            "minimum_kwh": minimum, "reserve_gap_kwh": max(0., floor - minimum)}


def _safe(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (b["reserve_gap_kwh"] <= 1e-9 and b["end_reserve_kwh"] >= a["end_reserve_kwh"] - 1e-9
            and b["unmet_draw_kwh"] <= a["unmet_draw_kwh"] + 1e-9
            and b["shortfall_intervals"] <= a["shortfall_intervals"]
            and b["heat_pump_starts"] <= a["heat_pump_starts"])


def compare(data: dict[str, Any], profile: str) -> dict[str, Any]:
    """Select on a frozen forecast only. Report subsequent outcomes separately."""
    try:
        if profile not in PROFILES:
            raise EvidenceError("unknown profile")
        identity = _identity(data)
        forecast, outcome = data["forecast"], data["outcome"]
        if any(_identity(d) != identity for d in (forecast, outcome)):
            raise EvidenceError("installation changed")
        times = [_number(data[k], k, high=1e11) for k in ("issued", "start", "as_of")]
        if (not times[0] <= times[1] < times[0] + 86400 or times[1] + outcome["duration_s"] > times[2]
                or forecast.get("fresh") is not True or data.get("limits_verified") is not True
                or data.get("native_safety_clear") is not True
                or any(forecast[k] != outcome[k] for k in ("duration_s", "step_s", "currency", "capacity_kwh", "evidence"))):
            raise EvidenceError("unqualified forecast or outcome")
        floor = _number(data["reserve_floor_kwh"], "reserve", low=.01, high=forecast["capacity_kwh"])
        choices = data["schedules"]
        if (not isinstance(choices, list) or not 1 <= len(choices) <= 32
                or not choices[0] or choices[0] != forecast["normal"]
                or any(not isinstance(c, list) or not 1 <= len(c) <= 24 for c in choices)):
            raise EvidenceError("supply native and up to 31 permitted alternatives")
        plans = [_evaluate(forecast, choice, floor) for choice in choices]
        base = plans[0]
        ranked = [0]
        for i, plan in enumerate(plans[1:], 1):
            if not _safe(base, plan):
                continue
            if profile == "balanced" and plan["minimum_kwh"] < base["minimum_kwh"]:
                continue
            ranked.append(i)

        def rank(i: int) -> tuple[float, ...]:
            p = plans[i]
            return (p["unmet_draw_kwh"], p["reserve_gap_kwh"],
                    -p["minimum_kwh"] if profile == "comfort" else 0., p["opportunity_cost"])

        winner = min(ranked, key=rank)
        before, after = (_evaluate(outcome, choices[i], floor) for i in (0, winner))
        return {"mode": "comparison_only", "basis": forecast["evidence"], "profile": profile,
                "selected_index": winner, "forecast": plans[winner], "currency": forecast["currency"],
                "held_out_native": before, "held_out_selected": after,
                "service_preserved": _safe(before, after) and (
                    profile == "economy" or after["minimum_kwh"] >= before["minimum_kwh"]),
                "thermal": thermal(data)}
    except (EvidenceError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        return {"mode": "comparison_only", "status": "insufficient_evidence"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--profile", choices=PROFILES, required=True)
    args = parser.parse_args()
    result = compare(json.loads(args.fixture.read_text(encoding="utf-8")), args.profile)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if "selected_index" not in result else 0


if __name__ == "__main__":
    raise SystemExit(main())
