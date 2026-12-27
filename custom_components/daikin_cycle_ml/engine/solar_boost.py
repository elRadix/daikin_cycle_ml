"""#641 PR 4: the Solar boost blueprint's live decision and its outcomes.

``decide`` is what the blueprint reads every two minutes (the
``automation.solar_boost`` flag): is today's planned boost window
(``engine/solar_plan.py``) open now, and does a defrost hold it back. The
other guards are the blueprint's own inputs: comfort ceiling, minimum on
and off time, capacity tariff, battery first, and a stop when the grid
imports for longer than a window (the surplus is gone).

Every boost is scored afterwards from the hourly meters (``score``): the
heat pump's kWh and its green share during the boost, and the evening
payback (its use in the hours after the boost against its normal use in
those hours). ``size_factor`` shrinks the next boosts when the past ones
ran on the grid more than planned. The advice of the blueprint in Advise
mode is scored on the solar that was really exported in the advised
window (``advice_outcome``): the spare solar was there to use, or not.

Pure: no Home Assistant import.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from statistics import median
from typing import Any

H = 3600.0
AFTER_H = 6                  # evening payback: the hours after a boost
KEEP_BOOSTS = 30
MIN_BOOSTS = 3               # scored boosts before the size adapts
GOOD_GREEN_PCT = 80.0        # a boost that ran on this much solar keeps its full size
MIN_FACTOR = 0.5
MAX_HOLD_S = 8 * H           # a boost without a release counts this long at most
ADVICE_RIGHT_SHARE = 0.5     # exported solar in the window vs the advised kWh
EXPORT_KEEP_S = 7 * 86400.0
TEXTS = {
    "en": "Solar boost: +{k} K, {kwh} kWh spare solar until {end}.",
    "pl": "Doładowanie słoneczne: +{k} K, {kwh} kWh nadwyżki słonecznej do {end}.",
    "nl": "Zonneboost: +{k} K, {kwh} kWh zon over tot {end}.",
    "fr": "Boost solaire : +{k} K, {kwh} kWh de soleil en trop jusqu'à {end}.",
    "it": "Boost solare: +{k} K, {kwh} kWh di sole in più fino alle {end}.",
    "de": "Solar-Boost: +{k} K, {kwh} kWh mehr Sonne bis {end}.",
}


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def hhmm(ts: float, tz: dt.tzinfo) -> str:
    return dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")


def text(boost: Mapping[str, Any], tz: dt.tzinfo, lang: str = "en") -> str:
    return TEXTS.get(lang, TEXTS["en"]).format(k=boost["extra_k"], kwh=boost["window_spare_kwh"],
                                               end=hhmm(float(boost["end"]), tz))


def decide(plan: Mapping[str, Any] | None, *, now: float, defrost: bool, size_factor: float = 1.0,
           tz: dt.tzinfo = dt.timezone.utc, lang: str = "en") -> dict[str, Any]:
    """Is the boost due now; ``boost`` holds the window whenever one is planned."""
    p = plan or {}
    if not p.get("ok"):
        return {"want": False, "reason": p.get("reason") or "no_plan", "boost": None}
    boost = {"start": p["start"], "end": p["end"], "extra_k": round(float(p["extra_k"]) * size_factor, 2),
             "boost_kwh": round(float(p["boost_kwh"]) * size_factor, 2), "heat_kwh": p["heat_kwh"],
             "window_spare_kwh": p["window_spare_kwh"], "size_factor": round(size_factor, 2),
             "minutes": round((float(p["end"]) - max(now, float(p["start"]))) / 60.0)}
    boost["text"] = text(boost, tz, lang)
    reason = ("not_yet" if now < float(p["start"]) else "done" if now >= float(p["end"])
              else "defrost" if defrost else None)
    return {"want": reason is None, "reason": reason, "boost": boost}


def windows(actions: Sequence[Mapping[str, Any]], now: float) -> list[tuple[float, float]]:
    """(start, end) of each finished boost: a hold and the release after it."""
    out: list[tuple[float, float]] = []
    start: float | None = None
    for a in sorted(actions, key=lambda a: float(a.get("ts") or 0.0)):
        ts = float(a.get("ts") or 0.0)
        if a.get("kind") == "hold" and start is None:
            start = ts
        elif a.get("kind") == "release" and start is not None:
            out.append((start, ts))
            start = None
    if start is not None and now - start > MAX_HOLD_S:
        out.append((start, start + MAX_HOLD_S))
    return out


def score(start: float, end: float, rows: Mapping[float, Mapping[str, float]],
          normal: Callable[[float], float]) -> dict[str, Any] | None:
    """One boost from the hourly balance rows (``solar_share.allocate``) and
    the heat pump's normal use per hour; None while the hours are missing."""
    first = start - start % H
    hours = [first + k * H for k in range(int((end - first + H - 1) // H))]
    after = [hours[-1] + H * (k + 1) for k in range(AFTER_H)]
    if not all(h in rows for h in hours + after):
        return None
    hp = sum(float(rows[h]["hp"]) for h in hours)
    green = sum(float(rows[h]["hp_green"]) for h in hours)
    used = sum(float(rows[h]["hp"]) for h in after)
    norm = sum(normal(h) for h in after)
    return {"start": start, "end": end, "hp_kwh": round(hp, 2), "green_kwh": round(green, 2),
            "green_pct": round(100.0 * green / hp, 1) if hp > 0 else None,
            "after_kwh": round(used, 2), "normal_after_kwh": round(norm, 2), "payback_kwh": round(norm - used, 2)}


def remember(boosts: list[dict[str, Any]], scored: dict[str, Any]) -> bool:
    if any(abs(float(b["start"]) - float(scored["start"])) < 1.0 for b in boosts):
        return False
    boosts.append(scored)
    boosts.sort(key=lambda b: float(b["start"]))
    del boosts[:-KEEP_BOOSTS]
    return True


def size_factor(boosts: Sequence[Mapping[str, Any]]) -> float:
    """1.0 until MIN_BOOSTS are scored; then the median green share of the
    last ten against GOOD_GREEN_PCT (never below MIN_FACTOR)."""
    pcts = [p for b in boosts[-10:] if (p := _num(b.get("green_pct"))) is not None]
    if len(pcts) < MIN_BOOSTS:
        return 1.0
    return round(min(1.0, max(MIN_FACTOR, median(pcts) / GOOD_GREEN_PCT)), 2)


def keep_export(rows: list[list[float]], hourly: Mapping[float, float], now: float) -> list[list[float]]:
    """The exported kWh per hour of the last week (scores the advice)."""
    seen = {float(r[0]): float(r[1]) for r in rows}
    seen.update({float(h): round(float(v), 3) for h, v in hourly.items()})
    return [[h, v] for h, v in sorted(seen.items()) if now - h <= EXPORT_KEEP_S]


def advice_outcome(rec: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Was the spare solar there: the export in the advised window against
    the advised kWh (``expected.kwh``)."""
    t0, t1 = _num(rec.get("slot_ts")), _num(rec.get("check_ts"))
    kwh = _num((rec.get("expected") or {}).get("kwh"))
    rows = state.get("solar_export") or []
    if t0 is None or t1 is None or kwh is None or kwh <= 0:
        return None
    hours = [(float(h), float(v)) for h, v in rows if t0 - H < float(h) < t1]
    if not hours or max(h for h, _ in hours) + H < t1:
        return None
    got = sum(v for _h, v in hours)
    return {"right": got >= ADVICE_RIGHT_SHARE * kwh, "export_kwh": round(got, 2)}


def follow_advice(state: dict[str, Any], plan: Mapping[str, Any], now: float) -> bool:
    """#1766: freeze the advice of the next hour, or of a window that starts now. A later plan cannot change it.

    The solar the plan kept for the battery in that window has to be there as well."""
    if state.get("advice") or not plan.get("ok") or not now <= plan["start"] <= now + H:
        return False
    battery = sum(r["battery"] for r in plan["rows"] if plan["start"] - H < r["ts"] < plan["end"])
    state["advice"] = {"slot_ts": plan["start"], "check_ts": plan["end"], "expected": {"kwh": plan["boost_kwh"] + battery}}
    return True


def check_advice(state: dict[str, Any], series: Mapping[str, Mapping[float, float]], now: float) -> bool:
    """Was one advice borne out by measured solar the house did not use: exported or charged. No heating run needed.

    Right as soon as enough was measured, so the rest of the sun is still of use; wrong only after the last hour."""
    rec = state.get("advice")
    if rec:
        export, charge = series.get("export") or {}, series.get("b_in") or {}
        # Of the hour in which the window starts, only the part inside it counts.
        rows = [(h, (v + charge.get(h, 0.0)) * min(1.0, (h + H - rec["slot_ts"]) / H)) for h, v in export.items()]
        measured = min(rec["check_ts"], max(export, default=0.0) + H)
        out = advice_outcome({**rec, "check_ts": measured}, {"solar_export": rows})
        right = bool(out and out["right"])
        if right:
            state["advice_right"] = True
        if right or (out and measured == rec["check_ts"]) or now - rec["check_ts"] > 24 * H:
            del state["advice"]
    return state.get("advice_right") is True
