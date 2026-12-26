"""Read-only attribution from signed application/return and independent metered windows."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from contextlib import closing
from typing import Any

from .native_journal import Journal, digest, encode

KEY = "native.metered.cycles.1."
ENERGY = ("heat_kwh", "electricity_kwh", "gas_kwh", "solar_kwh")
RATES = ("electric_rate", "gas_rate", "export_rate")
FIELDS = (*ENERGY, *RATES, "start", "end", "room_start_c", "room_mean_c", "room_end_c",
          "room_min_c", "target_c", "outdoor_c")


def _read(db: sqlite3.Connection, name: str, pin: str) -> list[dict[str, Any]]:
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY+name,)).fetchone()
    if not row:
        return []
    checksum, raw = json.loads(row[0])
    saved, events = json.loads(raw)
    return list(events) if checksum == digest(raw) and saved == pin else []


def confirmation(db: sqlite3.Connection, name: str, live: Any, prior: dict[str, Any], state: Any) -> None:
    """Track complete reversible sequences only. No raw target or feedback values."""
    if (not live.meter_pin or not prior["pending"] or state.pending or state.phase == "recovery"
            or live.meter_at <= prior["sent"]):
        return
    try:
        events = _read(db, name, live.meter_pin)
        if prior["pending"] > 0 and prior["count"] == 0:
            events = [e for e in events if e["measured"]][-9:]
            events.append(dict(proposal=digest(encode([state.binding, state.revision, prior["sent"]])),
                               applied_at=live.meter_at, measured=None, binding=state.binding,
                               mode=live.mode, complete=state.count == len(state.changes)))
        elif (prior["pending"] > 0 and state.count == len(state.changes) and events
              and events[-1]["binding"] == state.binding and not events[-1]["measured"]):
            events[-1]["complete"] = True
        elif (prior["pending"] < 0 and not state.changes and events and not events[-1]["measured"]
              and events[-1]["binding"] == state.binding and live.meter_at > events[-1]["applied_at"]):
            events[-1]["measured"] = live.meter_at
        else:
            return
        raw = encode([live.meter_pin, events])
        db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                   (KEY+name, encode([digest(raw), raw]), time.time()))
    except (ValueError, KeyError, TypeError, sqlite3.Error):
        # A missing outcome is preferable to interrupting a verified restore.
        return


def cycles(journal: Journal, name: str, pin: str) -> list[dict[str, Any]]:
    with closing(sqlite3.connect(journal.path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        return _read(db, name, pin)


def valid(row: dict[str, Any], now: float) -> bool:
    return bool(all(type(row.get(k)) in (int, float) and abs(row[k]) < 1e12 and math.isfinite(row[k]) for k in FIELDS)
                and row.get("metered") is True and row.get("complete") is True
                and row.get("override") is False and row.get("confounded") is False
                and row.get("recovered") is True and type(row.get("occupied")) is bool
                and now-90*86400 <= row["start"] < row["end"] <= now
                and 900 <= row["end"]-row["start"] <= 86400
                and 10 <= row["target_c"] <= 30 and -40 <= row["outdoor_c"] <= 45
                and row["target_c"] <= row["room_min_c"]
                and all(row["room_min_c"] <= row[k] <= 35 for k in ("room_start_c", "room_mean_c", "room_end_c"))
                and 0 < row["heat_kwh"] <= 1000 and 0 <= row["gas_kwh"] <= 1000
                and 0 <= row["solar_kwh"] <= row["electricity_kwh"] <= 1000
                and row["gas_kwh"] + row["electricity_kwh"] > 0
                and all(-5 <= row[k] <= 10 for k in RATES))


def comparable(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return bool(b.get("uncontrolled") is True and b["end"] <= a["start"]
                and a["end"]-a["start"] == b["end"]-b["start"]
                and all(a[k] == b[k] for k in (*RATES, "target_c", "occupied"))
                and abs(a["outdoor_c"]-b["outdoor_c"]) <= .5
                and abs(a["heat_kwh"]-b["heat_kwh"]) <= .05*b["heat_kwh"]
                and all(abs(a[k]-b[k]) <= .2 for k in ("room_min_c","room_mean_c","room_start_c","room_end_c")))


def cost(row: dict[str, Any]) -> float:
    return float((row["electricity_kwh"]-row["solar_kwh"])*row["electric_rate"]
                 + row["solar_kwh"]*row["export_rate"] + row["gas_kwh"]*row["gas_rate"])


def attribute(events: list[dict[str, Any]], windows: list[dict[str, Any]], now: float, *,
              native_route: tuple[str, str] | None = None, hot_water: bool = False) -> dict[str, Any]:
    """Select the most recent comparable baseline without ranking by savings."""
    # Indoor comfort and space-heat output cannot establish equivalent hot-water
    # service. Keep the existing room comparison out of DHW reviews until a
    # separately metered DHW outcome is available.
    if hot_water:
        return {"basis": "dhw_comfort_evidence_required", "matched": 0,
                "comparisons": [], "estimated_cost_saved": None}
    # Do not silently drop an overridden or incomplete duplicate and
    # then treat the remaining version of the same window as clean.
    rows = [r for r in windows if valid(r, now) and sum(
        other.get("start") == r["start"] and other.get("end") == r["end"]
        for other in windows) == 1]
    used: list[dict[str, Any]] = []
    matches = []
    for event in events:
        start, end = event.get("applied_at"), event.get("measured")
        if not start or not end or start >= end or not event.get("proposal"):
            continue
        # Keep rejected events in the overlap checks below; a partial change
        # can still contaminate an otherwise valid meter window.
        if native_route is not None and (event.get("complete") is not True
                or (event.get("binding"), event.get("mode")) != native_route):
            continue
        actual = [r for r in rows if r.get("uncontrolled") is False and r["start"] == start and r["end"] >= end]
        if len(actual) != 1:
            continue
        a = actual[0]
        if any(other is not event and other.get("applied_at") and other["applied_at"] < a["end"]
               and (other.get("measured") or now) > start for other in events):
            continue
        refs = [b for b in rows if comparable(a,b) and not any(
            x.get("applied_at") and x["applied_at"] < b["end"] and (x.get("measured") or now) > b["start"]
            for x in events)]
        if not refs:
            continue
        b = max(refs, key=lambda x: x["end"])
        if any(x["start"] < y["end"] and y["start"] < x["end"] for x in used for y in (a,b)):
            continue
        used.extend((a,b))
        matches.append({"proposal": event["proposal"], "applied_at": start, "restored_at": end,
                        "estimated_cost_saved": round(cost(b)-cost(a), 5),
                        "actual_cost": round(cost(a), 5), "baseline_cost": round(cost(b), 5),
                        "actual_room_mean_c": a["room_mean_c"], "baseline_room_mean_c": b["room_mean_c"],
                        "target_c": a["target_c"], "baseline_start": b["start"], "window_end": a["end"],
                        "room_difference_c": round(a["room_mean_c"]-b["room_mean_c"], 3),
                        "input_saved_kwh": round(b["electricity_kwh"]+b["gas_kwh"]-a["electricity_kwh"]-a["gas_kwh"], 4),
                        "actual": {k:a[k] for k in ENERGY}, "baseline": {k:b[k] for k in ENERGY}})
    return {"basis": "matched_meter_windows", "matched": len(matches), "comparisons": matches,
            "estimated_cost_saved": round(sum(m["estimated_cost_saved"] for m in matches), 5) if matches else None}
