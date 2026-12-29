"""Ordinary values of a function that keeps running on its given permission (#1915).

A permission names the connection. Its key was made with the values of that moment, so that key is
kept: the entities and the device behind it are still checked on every scan."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .engine import room_night
from .native_dhw_queue import KEY as ONE_OFF
from .native_journal import digest, encode
from .native_profiles import CURVE, FOLLOW, ORDER, ROOM, ROOM_EXTRA, SCHEDULE, fields
from .native_provider import require
from .native_quiet import QUIET

_EXTRA = {spec.name: spec.default for spec in (ORDER, FOLLOW, *room_night.FIELDS, *ROOM_EXTRA, QUIET)}

# DCM cannot run with these on (native_actions.supported): an open change could then not be put back.
_UNSUPPORTED = {"house_settings", "forecast_hold", "peak_limit_kw"}
_PEAK = {"peak_limit_kw": 0, "peak_sensor": "", "month_peak_sensor": ""}


def peak_configured(values: dict[str, Any]) -> bool:
    """Native code cannot enforce these per-function peak measurements."""
    return any(values.get(key) for key in _PEAK)


def peak_changed(record: dict[str, Any], setting: Any) -> bool:
    """Identify a peak-setting edit without touching the old mandate."""
    if not isinstance(setting, dict) or not isinstance(setting.get("values"), dict):
        return False
    before, after = record["current"]["values"], setting["values"]
    return any(before.get(key, default) != after.get(key, default) for key, default in _PEAK.items())


def live_fields(name: str) -> frozenset[str]:
    """Numbers, switches and hours. What chooses a connection, a method or a strategy is not in here."""
    if name == CURVE:
        return frozenset()          # its values are the change itself: Stop puts the first curve back
    own = {key for key, spec in fields(name).items() if spec.group in ("number", "boolean")} - _UNSUPPORTED
    if name == ROOM:
        own |= {spec.name for spec in (FOLLOW, *room_night.FIELDS, *ROOM_EXTRA)}
    return frozenset(own | {QUIET.name} if name == SCHEDULE else own)


def route_scope(entry: str, name: str, record: dict[str, Any]) -> str:
    """The key under which the connection was, or will be, permitted."""
    from .native_enrollment import build

    kept = (record.get("permit") or {}).get("route_scope")
    if kept:
        return str(kept)
    item = build(entry, name, record)
    return digest(encode([record["scope"], item.digest, item.inputs]))


def possible(name: str, record: dict[str, Any], setting: Any) -> bool:
    """Only ordinary values differ, for a permission that is not being stopped."""
    permit, old = record["permit"], record["current"]
    if permit["stopping"] or not setting or setting["mode"] != old["mode"] or not isinstance(setting["values"], dict):
        return False
    before, after = ({**_EXTRA, **_PEAK, **row["values"]} for row in (old, setting))
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} <= live_fields(name)


def admit(db: sqlite3.Connection, entry: str, name: str, record: dict[str, Any], setting: Any) -> None:
    """Allow new values under the same permission, inside the caller's transaction."""
    from .dhw_one_off import PENDING

    # Never adopt an unsupported mapping while the original adjustment may
    # still be owned. The explicit Stop path retains its proof and journal.
    require(not peak_changed(record, setting), "peak_limit_stop_first")
    require(possible(name, record, setting), "stop_unattended_first")
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (ONE_OFF,)).fetchone()
    # A requested extra hot-water run is bound to this revision of the settings.
    asked = json.loads(row[0]) if row else {}
    require(asked.get("source") != "native" or asked.get("state") not in PENDING, "hot_water_pending")
    record["permit"]["route_scope"] = route_scope(entry, name, record)
