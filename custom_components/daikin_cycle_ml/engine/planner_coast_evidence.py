"""One-step zero-new-heat shadow holdout, never a dispatch forecast source."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeGuard

from .delayed_house_plan import Physics, State, advance
from .heat_arrival_evidence import HEAT_MAX_AGE_S, Trace
from .heat_model import house_next

HORIZON_S = 1800
ROOM_AGE_S = 180
WX_AGE_S = 3 * 3600
KEEP_S = 14 * 86400
MAX_ROWS = 96
EMITTERS = frozenset({"underfloor", "radiators", "fan_coils"})
WITHHELD = frozenset({"no_zero_heat_evidence", "no_room_endpoint", "overlapping_run",
                      "interrupted", "forecast_unavailable", "scope_changed", "history_unavailable", "expired"})


@dataclass(frozen=True)
class Probe:
    at: float
    emitter: str
    immediate_c: float
    delayed_lo_c: float
    delayed_hi_c: float

    @property
    def end(self) -> float:
        return self.at + HORIZON_S


def _in(v: Any, lo: float, hi: float) -> TypeGuard[float]:
    return type(v) in (int, float) and lo <= v <= hi


def project(*, now: float, emitter: str, room_c: float, delay_h: float, pending_kw: tuple[float, float],
            outside_c: float | None, weather_at: Any, fit: Mapping[str, Any],
            cooldown: Mapping[str, Any]) -> Probe | None:
    """Freeze the hypothetical coast with only values available at issue time."""
    if (emitter not in EMITTERS or not _in(weather_at, max(1.0, now - WX_AGE_S), now)
            or not fit.get("published") or fit.get("scatter") or not cooldown.get("published")):
        return None
    envelope = fit.get("t_out_range")
    ua, cap, gains = fit.get("ua_w_k"), cooldown.get("capacity_kwh_k"), fit.get("gains_w")
    lo, hi = pending_kw
    if (not isinstance(envelope, (list, tuple)) or len(envelope) != 2
            or not _in(envelope[0], -60, 45) or not _in(envelope[1], envelope[0], 45)
            or not _in(outside_c, *envelope) or not _in(room_c, 5, 35)
            or not _in(ua, 10, 3000) or not _in(cap, .5, 100) or not _in(gains, 0, 25000)
            or not _in(delay_h, .5, 8) or not _in(lo, 0, 100) or not _in(hi, lo, 100)):
        return None
    h = HORIZON_S / 3600.0
    immediate = house_next(room_c, heat_kwh=0.0, outdoor_c=outside_c, ua_w_k=ua,
                           capacity_kwh_k=cap, gains_kw=gains / 1000, dt_h=h)
    phy = Physics(h, delay_h, ua / 1000, cap)
    low = advance(State(room_c, lo), phy, 0.0, outside_c, gains / 1000)[0].room_c
    high = advance(State(room_c, hi), phy, 0.0, outside_c, gains / 1000)[0].room_c
    return Probe(now, emitter, immediate, low, high)


def _right(trace: Trace, boundary: float, max_age: int) -> float | None:
    """No forecast/outcome evidence from an unbracketed recorder edge."""
    i = bisect_left(trace.ts, boundary)
    if i == len(trace.ts) or trace.ts[i] - boundary > max_age or trace.val[i] is None:
        return None
    return trace.ts[i]


def _row(probe: Probe, status: str) -> dict[str, Any]:
    return {"at": probe.at, "emitter": probe.emitter, "status": status}


def withheld(probe: Probe, reason: str) -> dict[str, Any]:
    """Record an abstention without retaining temperature or identifiers."""
    return _row(probe, reason)


def score(probe: Probe, room: Trace, thermal: Trace) -> dict[str, Any]:
    """Use later observations only as outcome evidence, not forecast inputs."""
    right = _right(thermal, probe.end, HEAT_MAX_AGE_S)
    if (right is None or thermal.at(right, HEAT_MAX_AGE_S) != 0
            or thermal.integral(probe.at, right, HEAT_MAX_AGE_S) != 0):
        return withheld(probe, "no_zero_heat_evidence")
    end = room.at(probe.end, ROOM_AGE_S)
    room_right = _right(room, probe.end, ROOM_AGE_S)
    if room_right is None or not _in(room.at(room_right, ROOM_AGE_S), 5, 35) or not _in(end, 5, 35):
        return withheld(probe, "no_room_endpoint")
    mid = (probe.delayed_lo_c + probe.delayed_hi_c) / 2
    return {
        **_row(probe, "scored"),
        "immediate_abs_k": round(abs(probe.immediate_c - end), 3),
        "delayed_abs_k": round(abs(mid - end), 3),
        "immediate_error_k": round(probe.immediate_c - end, 3),
        "delayed_error_k": round(mid - end, 3),
        "covered": probe.delayed_lo_c <= end <= probe.delayed_hi_c,
    }


def compact(raw: Any, now: float) -> list[dict[str, Any]]:
    """Whitelist compact errors and counts; never reload raw recorded traces."""
    if not isinstance(raw, list):
        return []
    valid: dict[float, dict[str, Any]] = {}
    for row in raw[-MAX_ROWS:]:
        if not isinstance(row, dict):
            continue
        stamp, emitter, status = row.get("at"), row.get("emitter"), row.get("status")
        if (not _in(stamp, now - KEEP_S, now) or not isinstance(emitter, str) or emitter not in EMITTERS
                or not isinstance(status, str)):
            continue
        out = {"at": stamp, "emitter": emitter, "status": status}
        if status == "scored":
            a, b, covered = row.get("immediate_abs_k"), row.get("delayed_abs_k"), row.get("covered")
            if not _in(a, 0, 100) or not _in(b, 0, 100) or type(covered) is not bool:
                continue
            out.update(immediate_abs_k=a, delayed_abs_k=b, covered=covered)
            for name in ("immediate_error_k", "delayed_error_k"):
                if _in(row.get(name), -100, 100):
                    out[name] = row[name]
        elif status not in WITHHELD:
            continue
        valid[stamp] = out
    return [valid[t] for t in sorted(valid)]


def summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compact diagnostics only; never export per-origin times or room traces."""
    counts = Counter(row["status"] for row in rows)
    scored = [row for row in rows if row["status"] == "scored"]
    n = len(scored)
    signed = [r for r in scored if "immediate_error_k" in r and "delayed_error_k" in r]
    by_emitter = {}
    for emitter in sorted({r["emitter"] for r in rows}):
        outcomes = Counter(r["status"] for r in rows if r["emitter"] == emitter)
        by_emitter[emitter] = {
            "requested_s": sum(outcomes.values()) * HORIZON_S,
            "available_s": (sum(outcomes.values()) - outcomes["forecast_unavailable"]) * HORIZON_S,
            "paired_s": outcomes["scored"] * HORIZON_S,
            "excluded_s": {k: v * HORIZON_S for k, v in outcomes.items() if k != "scored"},
        }
    return {
        "horizon_s": HORIZON_S, "by_emitter": by_emitter,
        "active_delivery": "withheld_no_verified_intervals",
        "signed_pairs": len(signed),
        "immediate_bias_k": sum(r["immediate_error_k"] for r in signed)/len(signed) if signed else None,
        "delayed_bias_k": sum(r["delayed_error_k"] for r in signed)/len(signed) if signed else None,
        "basis": "conditional_zero_measured_heat",
        "resolved_origins": len(rows),
        "scored": n,
        "withheld": {k: v for k, v in counts.items() if k != "scored"},
        "scored_by_emitter": dict(Counter(row["emitter"] for row in scored)),
        "immediate_mae_k": round(sum(row["immediate_abs_k"] for row in scored) / n, 3) if n else None,
        "delayed_mae_k": round(sum(row["delayed_abs_k"] for row in scored) / n, 3) if n else None,
        "delayed_interval_coverage": round(sum(row["covered"] for row in scored) / n, 3) if n else None,
    }
