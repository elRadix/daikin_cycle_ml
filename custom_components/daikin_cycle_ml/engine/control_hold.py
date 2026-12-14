"""#646 §1: held values and the fail-safe release.

Pure module (no Home Assistant imports). Every value a blueprint writes
away from its normal setting is registered here with the value to return
to. The integration (``control.py``) puts it back when the blueprint is
turned off or removed, when Home Assistant stops, when the source goes
stale, after the blueprint's maximum hold time, or on request
(``daikin_cycle_ml.release_control``).

The registry lives in the control state (``state["held"]``), one entry per
entity::

    {"automation": ..., "blueprint": ..., "since": ts, "value": new,
     "normal": value to return to, "max_until": ts or None, "kind": ...}

A curve sync (``sync``) is a permanent change the user asked for and is
never held. A person changing a held entity takes it over: the entry is
dropped and nothing is put back.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

from . import season as _season

HOLD_KINDS = frozenset({"step", "stop", "start", "hold"})
RELEASE_LOG = 20
SCHEDULE_SUFFIX = "#schedule"   # beta.2: held key of a moved Onecta schedule (engine.dhw_move.key)
ONECTA = "daikin_onecta"
SILENT_S = 7 * 86400.0      # an owner without a report for 7 days is gone
STALE_CHECKS = 2            # consecutive stale checks before a release
REASONS = ("disabled", "removed", "shutdown", "source_stale", "max_time",
           "silent", "service", "uninstall", "season")
_HVAC = frozenset({"off", "heat", "cool", "auto", "heat_cool", "dry", "fan_only"})
_ON = frozenset({"on", "true", "1"})
_OFF = frozenset({"off", "false", "0"})


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _same(a: Any, b: Any) -> bool:
    x, y = _num(a), _num(b)
    if x is not None and y is not None:
        return abs(x - y) < 1e-6
    return str(a).strip().lower() == str(b).strip().lower()


def reported_value(entity: str | None, blueprint: str, kind: str, value: Any) -> Any:
    """Older Room Start/Stop blueprints logged on after commanding climate heat."""
    if (entity and entity.startswith("climate.") and blueprint == "room_temp_climate_start_stop"
            and kind == "start" and value == "on"):
        return "heat"
    return value


def normalize(data: Any) -> dict[str, dict[str, Any]]:
    """The stored registry, entries without an entity or a normal value dropped."""
    if not isinstance(data, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for ent, row in data.items():
        if isinstance(row, Mapping) and row.get("normal") is not None and "." in str(ent):
            value = row.get("value")
            actual = reported_value(str(ent), row.get("blueprint", ""), row.get("kind", ""), value)
            if actual != value:
                if _same(row["normal"], actual):
                    continue
                out[str(ent)] = {**row, "value": actual}
            else:
                out[str(ent)] = dict(row)
    return out


def register(state: dict[str, Any], *, now: float, automation: str, blueprint: str,
             kind: str, entity: str | None, old: Any, new: Any,
             restore: Any = None, max_hold_h: Any = None) -> str:
    """Track one reported write. Returns what happened:
    ``held`` (new or updated), ``back`` (returned to normal, dropped),
    ``released`` (a reported release), or ``ignored``."""
    held = state.setdefault("held", {})
    if not entity:
        return "ignored"
    if kind == "release":
        return "released" if held.pop(entity, None) is not None else "ignored"
    if kind not in HOLD_KINDS or new is None:
        return "ignored"
    row = held.get(entity)
    if row is None:
        normal = restore if restore is not None else old
        if normal is None or _same(normal, new):
            return "ignored"
        row = {"automation": automation, "blueprint": blueprint, "since": now, "normal": normal}
        held[entity] = row
    elif restore is not None:
        row["normal"] = restore
    if _same(row["normal"], new):
        held.pop(entity, None)
        return "back"
    row.update(automation=automation, blueprint=blueprint, value=new, kind=kind, ts=now)
    hours = _num(max_hold_h)
    if hours is not None and hours > 0:
        row["max_until"] = float(row["since"]) + hours * 3600.0
    return "held"


def take_over(state: dict[str, Any], entity: str) -> bool:
    """A person changed a held entity: it is theirs now, nothing is put back."""
    return state.setdefault("held", {}).pop(entity, None) is not None


def due(state: Mapping[str, Any], now: float, *,
        disabled: Iterable[str] = (), removed: Iterable[str] = ()) -> list[tuple[str, str]]:
    """(entity, reason) for every held value that must be put back now:
    its automation is off or removed, its maximum hold time has passed, or
    its automation has not reported for ``SILENT_S``, or (#646 §8) it heats
    the house outside the heating season (``state["season"]``)."""
    off, gone = set(disabled), set(removed)
    season = state.get("season")
    last = {a: float(c.get("last_ts") or 0) for a, c in (state.get("controllers") or {}).items()}
    out: list[tuple[str, str]] = []
    for ent, row in (state.get("held") or {}).items():
        auto = str(row.get("automation") or "")
        if auto in gone:
            out.append((ent, "removed"))
        elif auto in off:
            out.append((ent, "disabled"))
        elif _season.paused(season, row.get("blueprint")):
            out.append((ent, "season"))
        elif row.get("max_until") is not None and now >= float(row["max_until"]):
            out.append((ent, "max_time"))
        elif now - last.get(auto, float(row.get("ts") or row.get("since") or now)) > SILENT_S:
            out.append((ent, "silent"))
    return out


def select(state: Mapping[str, Any], *, automation: str | None = None,
           entity: str | None = None) -> list[str]:
    """Held entities matching a release request (all when nothing is given)."""
    return sorted(e for e, r in (state.get("held") or {}).items()
                  if (automation is None or r.get("automation") == automation)
                  and (entity is None or e == entity))


def restore_call(entity: str, normal: Any) -> tuple[str, str, dict[str, Any]] | None:
    """The service call that puts ``normal`` back on ``entity``, or None
    when this kind of entity cannot be restored."""
    if entity.endswith(SCHEDULE_SUFFIX):
        # beta.2: a moved Onecta schedule; ``normal`` keeps the original
        sched = normal.get("schedules") if isinstance(normal, Mapping) else None
        if not isinstance(sched, Mapping) or not sched:
            return None
        return ONECTA, "set_schedule_data", {"entity_id": entity[: -len(SCHEDULE_SUFFIX)],
                                             "schedules": dict(sched)}
    domain = entity.split(".", 1)[0]
    x = _num(normal)
    text = str(normal).strip()
    low = text.lower()
    data: dict[str, Any] = {"entity_id": entity}
    if domain in ("number", "input_number"):
        return (domain, "set_value", {**data, "value": x}) if x is not None else None
    if domain == "climate":
        if x is not None:
            return "climate", "set_temperature", {**data, "temperature": x}
        mode, _, temp = low.partition("/")
        t = _num(temp)
        if mode in _HVAC and t is not None:
            return "climate", "set_temperature", {**data, "temperature": t, "hvac_mode": mode}
        if mode in _HVAC:
            return "climate", "set_hvac_mode", {**data, "hvac_mode": mode}
        return None
    if domain == "water_heater":
        if x is not None:
            return "water_heater", "set_temperature", {**data, "temperature": x}
        return ("water_heater", "set_operation_mode", {**data, "operation_mode": text}) if text else None
    if domain in ("select", "input_select"):
        return (domain, "select_option", {**data, "option": text}) if text else None
    if domain in ("switch", "input_boolean"):
        if low in _ON:
            return domain, "turn_on", data
        if low in _OFF:
            return domain, "turn_off", data
    return None


def release(state: dict[str, Any], entity: str, *, now: float, reason: str,
            ok: bool, error: str | None = None, keep: bool | None = None) -> dict[str, Any] | None:
    """Drop a held entry after an attempt to restore it and log the attempt.
    A failed attempt keeps the entry (it is tried again on the next check)
    unless ``keep`` is False (nothing can restore it)."""
    held = state.setdefault("held", {})
    row = held.get(entity)
    if row is None:
        return None
    rec = {"ts": now, "entity": entity, "automation": row.get("automation"),
           "blueprint": row.get("blueprint"), "value": row.get("value"),
           "normal": row.get("normal"), "since": row.get("since"),
           "reason": reason, "ok": ok}
    if error:
        rec["error"] = str(error)[:120]
    if ok or keep is False:
        held.pop(entity, None)
    log = state.setdefault("released", [])
    log.append(rec)
    del log[:-RELEASE_LOG]
    return rec


def _shown(normal: Any) -> Any:
    """A held schedule shows what moved, not the whole Daikin schedule."""
    if isinstance(normal, Mapping):
        return {k: normal.get(k) for k in ("weekday", "from", "to", "until_ts")}
    return normal


def view(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """What the control sensor shows: every held value and since when, and
    the last releases."""
    held = []
    for ent, row in sorted((state.get("held") or {}).items()):
        since = float(row.get("since") or now)
        held.append({"entity": ent, "automation": row.get("automation"),
                     "blueprint": row.get("blueprint"), "value": row.get("value"), "kind": row.get("kind"),
                     "normal": _shown(row.get("normal")), "since": since,
                     "held_h": round((now - since) / 3600.0, 1),
                     "max_until": row.get("max_until")})
    released = list(state.get("released") or [])[-10:]
    released.reverse()
    return {"held": held, "released": released}
