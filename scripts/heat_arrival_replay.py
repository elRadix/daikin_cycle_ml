#!/usr/bin/env python3
"""Compare a space-heating arrival delay against immediate heat, offline only."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import mean
from typing import Any

CANDIDATES_H = (0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0)
STEPS_S = (900, 1800, 3600)
MIN_WINDOWS = 4
MAX_WINDOWS = 60
MAX_SPAN_H = 12
MIN_SPAN_H = 8
MIN_OFF_H = 2
MIN_HEAT_KWH = 4.0
MIN_GAIN_K = 0.05
MIN_GAIN_SHARE = 0.1
Row = tuple[float, float, float, float]
Window = tuple[int, list[Row]]


class EvidenceError(ValueError):
    """The input does not establish a comparable window."""


def _number(raw: Any, label: str, low: float, high: float) -> float:
    if type(raw) not in (int, float) or not low <= raw <= high:
        raise EvidenceError(label)
    return float(raw)


def _windows(raw: Any, step_s: int) -> list[Window]:
    if not isinstance(raw, list) or not MIN_WINDOWS <= len(raw) <= MAX_WINDOWS:
        raise EvidenceError("expected 4 to 60 independent windows")
    windows: list[Window] = []
    step_h = step_s / 3600
    off_rows = MIN_OFF_H * 3600 // step_s
    for window in raw:
        if not isinstance(window, dict) or window.get("paired_and_unconfounded") is not True:
            raise EvidenceError("each window needs paired and unconfounded inputs")
        start, series = window.get("start_ts"), window.get("intervals")
        if type(start) is not int or start < 0:
            raise EvidenceError("expected a Unix start timestamp in seconds")
        if (not isinstance(series, list)
                or not MIN_SPAN_H * 3600 <= len(series) * step_s <= MAX_SPAN_H * 3600):
            raise EvidenceError("expected 8 to 12 complete hours per window")
        rows: list[Row] = []
        for i, row in enumerate(series):
            if (not isinstance(row, dict) or type(row.get("offset_s")) is not int
                    or row["offset_s"] != i * step_s):
                raise EvidenceError("missing, duplicate or unaligned interval")
            rows.append((
                _number(row.get("room_start_c"), "missing or invalid room start", 5.0, 35.0),
                _number(row.get("room_end_c"), "missing or invalid room end", 5.0, 35.0),
                _number(row.get("outdoor_mean_c"), "missing or invalid outdoor mean", -50.0, 30.0),
                _number(row.get("heat_kw"), "missing or invalid measured heat", 0.0, 100.0),
            ))
        if any(before[1] != after[0] for before, after in zip(rows, rows[1:])):
            raise EvidenceError("room history is not contiguous")
        if any(row[3] != 0 for row in rows[:off_rows]) or sum(row[3] for row in rows) * step_h < MIN_HEAT_KWH:
            raise EvidenceError("need a measured idle lead-in and a heating response")
        windows.append((start, rows))
    windows.sort()
    if any(b[0] - a[0] < 86400 for a, b in zip(windows, windows[1:])):
        raise EvidenceError("windows must start at least 24 hours apart")
    return windows


def _room_mae(rows: list[Row], step_h: float, delay_h: float, *,
              ua_kw_k: float, capacity_kwh_k: float, gains_kw: float) -> float:
    # First-order arrival: beginning/end room readings are point samples, while
    # the water-side power and outside temperature are means over the interval.
    # Integrate the arrival term rather than crediting all heat at the boundary.
    room = rows[0][0]
    pending_kw = 0.0
    error = 0.0
    for _, actual_end, outdoor, heat_kw in rows:
        delivered = heat_kw * step_h
        if delay_h:
            relaxed = -math.expm1(-step_h / delay_h)
            change_kw = (heat_kw - pending_kw) * relaxed
            delivered -= change_kw * delay_h
            pending_kw += change_kw
        room += (delivered + (gains_kw - ua_kw_k * (room - outdoor)) * step_h) / capacity_kwh_k
        error += abs(room - actual_end)
    return error / len(rows)


def compare_arrival(data: Any) -> dict[str, Any]:
    """Fit on earlier windows and compare both models on later windows."""
    try:
        if not isinstance(data, dict) or data.get("evidence") not in ("recorded", "synthetic"):
            raise EvidenceError("evidence must be labeled recorded or synthetic")
        step_s = data.get("step_s")
        if type(step_s) is not int or step_s not in STEPS_S:
            raise EvidenceError("step_s must be 900, 1800 or 3600")
        ua = _number(data.get("ua_w_k"), "missing or invalid published heat loss", 10.0, 3000.0) / 1000
        capacity = _number(data.get("capacity_kwh_k"), "missing or invalid published capacity", 0.5, 100.0)
        gains = _number(data.get("gains_w"), "missing or invalid fitted gains", 0.0, 3000.0) / 1000
        if ua * step_s / 3600 > capacity:
            raise EvidenceError("sample interval is longer than the house time constant")
        windows = _windows(data.get("windows"), step_s)
    except EvidenceError as exc:
        return {"outcome": "insufficient_evidence", "reason": str(exc), "candidate_delay_h": None}

    errors = {
        h: [_room_mae(rows, step_s / 3600, h, ua_kw_k=ua, capacity_kwh_k=capacity, gains_kw=gains)
            for _, rows in windows]
        for h in CANDIDATES_H if h == 0 or h >= step_s / 3600
    }
    split = len(windows) // 2
    best = min(errors, key=lambda h: mean(errors[h][:split]))
    baseline = errors[0.0][split:]
    delayed = errors[best][split:]
    out = {
        "basis": "modeled", "input_evidence": data["evidence"],
        "train_windows": split, "validation_windows": len(windows) - split,
        "immediate_mae_k": round(mean(baseline), 4), "candidate_mae_k": round(mean(delayed), 4),
    }
    if best > 0.0 and all(a - b >= max(MIN_GAIN_K, a * MIN_GAIN_SHARE)
                          for a, b in zip(baseline, delayed, strict=True)):
        return {**out, "outcome": "candidate_improved_all_validation_windows", "candidate_delay_h": best}
    return {**out, "outcome": "no_demonstrated_gain", "candidate_delay_h": None}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local paired JSON evidence; no live Home Assistant access")
    args = parser.parse_args()
    print(json.dumps(compare_arrival(json.loads(args.input.read_text(encoding="utf-8"))), indent=2))


if __name__ == "__main__":
    main()
