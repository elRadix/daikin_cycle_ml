"""#641 PR 3: solar forecast learning and the "start early" plan.

Learning (per house, kept in the model state):

- **forecast bias per local hour**: each forecast for an hour still ahead
  is remembered (the last one made before the hour started); once the
  hour is over and the solar meter has its kWh, the hour's slot learns
  the sums of forecast and actual (decaying, about three weeks). The
  correction is the slot's actual / forecast ratio. The error of the raw
  and of the corrected forecast is scored *before* each update (out of
  sample), and the correction is only used while it beats the raw
  forecast (positive skill, roadmap gate #657 item 8);
- **base load** per hour and weekday kind (workday / weekend): the house
  without the heat pump, median over the recent weeks (needs an import
  meter: without it the house load is unknown);
- **battery**: the highest charge power seen (p90 of charging hours) and
  the capacity from SOC changes against the charged kWh (a typed or
  exposed capacity wins; the learned one is the check);
- **heat pump ramp-up**: minutes from a compressor start until the power
  reaches 80 % of the run's median (median over recent runs).

The plan for the hours left today, hour by hour:

    spare = PV (corrected) - base load - the heat pump's normal use
            - the battery's charge (the battery comes first)

The battery fills to its target charge as early as possible; with a
deadline (*full by* an hour) it fills as late as possible before that
hour instead, so the solar before it can go to a boost first, and holds
its target after the deadline.

The boost ranks consecutive spare-solar blocks by the solar the heat
pump can absorb above its normal use. Its size is also capped by what
the house can store within the comfort ceiling
(``store kWh/K x max extra K``, electric at the COP). It starts the
learned ramp-up earlier. Pure: no Home Assistant import.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from statistics import median
from typing import Any

LEARN_VERSION = 1
H = 3600.0
DECAY = 0.95                 # per learned hour of a slot (about one a day: ~20 days of memory)
MIN_FORECAST_KWH = 0.05      # an hour below this (forecast and actual) teaches nothing
MIN_SAMPLES = 7              # learned hours of a slot before its correction counts
FACTOR_MIN, FACTOR_MAX = 0.3, 2.0
KEEP_PENDING_S = 3 * 86400.0
BASE_MIN = 3                 # hours per (kind, hour) before the base load is used
BASE_DEFAULT_KW = 0.4        # house without the heat pump when it cannot be learned
CHARGE_MIN_KWH = 0.05
CAP_MIN_PAIRS = 10
CAP_MIN_DSOC = 1.0           # % per hour before a pair counts
RAMP_SHARE = 0.8
RAMP_MIN_RUNS = 3
RAMP_MIN_SAMPLES = 5
MIN_SPARE_KW = 0.5
MIN_BOOST_KWH = 0.5          # electric kWh before a boost is proposed
MAX_EXTRA_K = 1.0            # comfort ceiling above the target (same band as the house plan)


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def new_state() -> dict[str, Any]:
    return {"v": LEARN_VERSION, "pending": {}, "slots": {}}


def restore(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("v") != LEARN_VERSION:
        return new_state()
    return {"v": LEARN_VERSION, "pending": dict(payload.get("pending") or {}),
            "slots": {str(k): dict(v) for k, v in (payload.get("slots") or {}).items() if isinstance(v, dict)},
            "boosts": [dict(b) for b in payload.get("boosts") or [] if isinstance(b, dict)],   # #641 PR 4
            "advice": payload.get("advice"), "advice_right": payload.get("advice_right") is True}   # #1766


def remember(state: dict[str, Any], forecast_kwh: Mapping[float, float], now: float) -> None:
    """Keep the forecast of every hour that has not started yet."""
    pend = state["pending"]
    for ts, kwh in forecast_kwh.items():
        if ts >= now and math.isfinite(kwh) and kwh >= 0:
            pend[str(int(ts))] = round(float(kwh), 4)
    for k in [k for k in pend if float(k) < now - KEEP_PENDING_S]:
        del pend[k]


def factor(slot: Mapping[str, Any] | None) -> float:
    if not slot or (slot.get("n") or 0) < MIN_SAMPLES or (slot.get("f") or 0.0) <= 0:
        return 1.0
    return min(FACTOR_MAX, max(FACTOR_MIN, float(slot.get("a") or 0.0) / float(slot["f"])))


def learn(state: dict[str, Any], actual_kwh: Mapping[float, float], now: float,
          slot_of: Callable[[float], int]) -> int:
    """Learn every remembered hour that is over and measured; returns how many."""
    pend, slots, n = state["pending"], state["slots"], 0
    for key in sorted(pend, key=float):
        ts = float(key)
        if ts + H > now or ts not in actual_kwh:
            continue
        a = float(actual_kwh[ts])
        if not math.isfinite(a) or a < 0:
            continue  # the meter can recover/reconcile; retain the pending forecast
        f = float(pend.pop(key))
        if not math.isfinite(f) or f < 0:
            continue  # reject invalid pending rows restored from earlier versions
        if f < MIN_FORECAST_KWH and a < MIN_FORECAST_KWH:
            continue
        s = slots.setdefault(str(slot_of(ts)), {"n": 0, "f": 0.0, "a": 0.0, "e_raw": 0.0, "e_cor": 0.0})
        fac = factor(s)
        s["e_raw"] = s["e_raw"] * DECAY + abs(f - a)
        s["e_cor"] = s["e_cor"] * DECAY + abs(f * fac - a)
        s["f"] = s["f"] * DECAY + f
        s["a"] = s["a"] * DECAY + a
        s["n"] += 1
        n += 1
    return n


def skill(state: Mapping[str, Any]) -> float | None:
    """1 - corrected error / raw error over all slots; None before any slot
    has enough hours."""
    slots = [s for s in (state.get("slots") or {}).values() if (s.get("n") or 0) >= MIN_SAMPLES]
    raw = sum(float(s.get("e_raw") or 0.0) for s in slots)
    if not slots or raw <= 0:
        return None
    return round(1.0 - sum(float(s.get("e_cor") or 0.0) for s in slots) / raw, 3)


def corrected(forecast_kwh: Mapping[float, float], state: Mapping[str, Any],
              slot_of: Callable[[float], int]) -> tuple[dict[float, float], bool]:
    """The forecast with the learned bias, and whether it was applied."""
    sk = skill(state)
    if sk is None or sk <= 0:
        return dict(forecast_kwh), False
    slots = state.get("slots") or {}
    return {ts: kwh * factor(slots.get(str(slot_of(ts)))) for ts, kwh in forecast_kwh.items()}, True


def base_load(rows: Sequence[Mapping[str, float]], key_of: Callable[[float], tuple[str, int]]) -> dict[str, Any]:
    """Median house load without the heat pump per (weekday kind, hour)."""
    groups: dict[tuple[str, int], list[float]] = {}
    for r in rows:
        groups.setdefault(key_of(float(r["ts"])), []).append(max(0.0, float(r["house"]) - float(r["hp"])))
    prof: dict[str, list[float | None]] = {"workday": [None] * 24, "weekend": [None] * 24}
    for (kind, hr), vals in groups.items():
        if len(vals) >= BASE_MIN:
            prof[kind][hr] = round(median(vals), 3)
    return prof


def base_at(profile: Mapping[str, Sequence[float | None]] | None, kind: str, hr: int) -> float | None:
    if not profile:
        return None
    return profile[kind][hr]


def battery_model(b_in: Mapping[float, float], b_out: Mapping[float, float], soc: Mapping[float, float],
                  configured_kwh: Any = None) -> dict[str, Any] | None:
    """Charge power and capacity; None without any charging hour."""
    charge = sorted(v for v in b_in.values() if v >= CHARGE_MIN_KWH)
    if not charge:
        return None
    max_kw = charge[min(len(charge) - 1, int(0.9 * len(charge)))]
    net = dsoc = 0.0
    pairs = 0
    for ts in sorted(soc):
        nxt = ts + H
        if nxt not in soc:
            continue
        d = soc[nxt] - soc[ts]
        e = b_in.get(ts, 0.0) - b_out.get(ts, 0.0)
        if d >= CAP_MIN_DSOC and e > 0:
            net, dsoc, pairs = net + e, dsoc + d, pairs + 1
    learned = round(100.0 * net / dsoc, 1) if pairs >= CAP_MIN_PAIRS else None
    cfg = _num(configured_kwh)
    return {"max_charge_kw": round(max_kw, 2), "capacity_learned_kwh": learned,
            "capacity_kwh": cfg if cfg is not None and cfg > 0 else learned,
            "capacity_src": "configured" if cfg is not None and cfg > 0 else "learned" if learned else None,
            "pairs": pairs}


def ramp_minutes(runs: Sequence[Sequence[tuple[float, float]]]) -> float | None:
    """Median minutes until 80 % of a run's median power; ``runs`` hold
    (seconds after the start, power W)."""
    out = []
    for run in runs:
        pts = [(t, p) for t, p in run if p > 0]
        if len(pts) < RAMP_MIN_SAMPLES:
            continue
        lim = RAMP_SHARE * median(p for _t, p in pts)
        out.append(next(t for t, p in pts if p >= lim) / 60.0)
    return round(median(out), 1) if len(out) >= RAMP_MIN_RUNS else None


def _block_headroom(rows: Sequence[Mapping[str, Any]]) -> float:
    return float(sum(min(r["spare"], r["room"]) for r in rows))


def _best_block(rows: Sequence[Mapping[str, Any]]) -> tuple[int, int] | None:
    best: tuple[float, int, int] | None = None
    i = 0
    while i < len(rows):
        if rows[i]["spare"] < MIN_SPARE_KW * rows[i]["frac"]:
            i += 1
            continue
        j = i
        while (j + 1 < len(rows) and rows[j + 1]["ts"] == rows[j]["ts"] + H
               and rows[j + 1]["spare"] >= MIN_SPARE_KW * rows[j + 1]["frac"]):
            j += 1
        tot = _block_headroom(rows[i:j + 1])
        if best is None or tot > best[0]:
            best = (tot, i, j)
        i = j + 1
    return None if best is None else (best[1], best[2])


def plan(*, hours: Sequence[float], now: float, pv_kwh: Mapping[float, float],
         base_kw: Callable[[float], float | None], hp_kw: Mapping[float, float],
         battery_need_kwh: float = 0.0, battery_max_kw: float = 0.0, store_kwh_k: float | None,
         cop: float, hp_max_kw: float, ramp_min: float | None, max_extra_k: float = MAX_EXTRA_K,
         battery_by: float | None = None) -> dict[str, Any]:
    """The boost for the rest of the day (``hours`` are hour starts).

    ``battery_by``: the battery is to reach its target by this time; it is
    then charged as late as possible before it (a past deadline: as early
    as possible).
    """
    rows: list[dict[str, Any]] = []
    base_src = "learned"
    for h in hours:
        if h + H <= now or h not in pv_kwh:
            continue
        frac = min(1.0, (h + H - now) / H)
        b = base_kw(h)
        if b is None:
            b, base_src = BASE_DEFAULT_KW, "default"
        pv = max(0.0, float(pv_kwh[h])) * frac
        hp = max(0.0, float(hp_kw.get(h, 0.0))) * frac
        rows.append({"ts": h, "frac": frac, "pv": pv, "base": b * frac, "hp": hp,
                     "raw": max(0.0, pv - b * frac - hp), "room": max(0.0, hp_max_kw * frac - hp)})
    by = battery_by if battery_by is not None and battery_by > now else None
    order = [r for r in rows if r["ts"] + H <= by][::-1] if by is not None else rows
    need = max(0.0, battery_need_kwh)
    for r in rows:
        r["battery"] = 0.0
    for r in order:
        r["battery"] = min(r["raw"], battery_max_kw * r["frac"], need)
        need -= r["battery"]
    for r in rows:
        r["spare"] = r.pop("raw") - r["battery"]
    out: dict[str, Any] = {"ok": False, "reason": None, "base_src": base_src,
                           "battery_by": by, "battery_short_kwh": round(need, 2),
                           "pv_kwh": round(sum(r["pv"] for r in rows), 2),
                           "spare_kwh": round(sum(r["spare"] for r in rows), 2),
                           "battery_kwh": round(sum(r["battery"] for r in rows), 2),
                           "rows": [{k: round(v, 3) if k != "ts" else v for k, v in r.items() if k not in ("frac", "room")}
                                    for r in rows]}
    if not rows:
        out["reason"] = "no_forecast"
        return out
    blk = _best_block(rows)
    if blk is None:
        out["reason"] = "no_spare"
        return out
    if not store_kwh_k or store_kwh_k <= 0:
        out["reason"] = "no_storage"
        return out
    sel = rows[blk[0]:blk[1] + 1]
    can = _block_headroom(sel)
    boost = min(can, store_kwh_k * max_extra_k / cop)
    if boost < MIN_BOOST_KWH:
        out["reason"] = "too_small"
        return out
    start = sel[0]["ts"]
    ramp_start = max(now, start - 60.0 * (ramp_min or 0.0))
    # Keep the optional ramp only across forecast-backed time.
    while start > ramp_start and start - H in pv_kwh:
        start = max(ramp_start, start - H)
    start = max(now, start)
    out.update({"ok": True, "start": start, "end": sel[-1]["ts"] + H,
                "window_spare_kwh": round(sum(r["spare"] for r in sel), 2), "boost_kwh": round(boost, 2),
                "heat_kwh": round(boost * cop, 2), "extra_k": round(boost * cop / store_kwh_k, 2),
                "ramp_min": ramp_min})
    return out
