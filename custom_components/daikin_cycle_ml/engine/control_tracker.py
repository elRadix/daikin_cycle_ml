"""#574: who controls the heat pump, and is the blueprint doing well.

Pure module (no Home Assistant imports). The state is a plain dict kept in
a Home Assistant Store by ``control.py``:

- ``controllers``: one per automation or script that runs an official
  blueprint and reports its writes (``daikin_cycle_ml.report_action``):
  blueprint, version, role, entities, first / last report, the last
  actions, the last time of each kind (the cooldown and the "last sync"
  the blueprints used to keep in a helper), what it paused;
- ``changes``: writes to a control entity that no blueprint reported: by
  a person in Home Assistant (``by = user``) or from outside Home
  Assistant / another automation (``by = external``);
- ``rooms``: room temperature and target every 30 min, 7 days, to judge
  whether the blueprint keeps the room on target.

``summary`` turns that into the ``control`` sensor: who controls the
system, a verdict per blueprint (stabilizing / good / watch / act / idle)
with its reason, and the settings suggested for this house.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from . import advice as _advice
from . import blueprint_trial as _trial
from . import control_budget as _budget
from . import control_hold as _hold
from . import season as _season
from . import trim_response as _resp
from .blueprint_tuning import normalize as _tuning

BLUEPRINT_ROLES: dict[str, str] = {
    "damped_lwt_comfort_trim": "lwt_offset",
    "room_temp_climate_start_stop": "start_stop",
    "mild_weather_turnover_guard": "turnover_guard",
    "learning_phase_guard": "learning_guard",
    "p1p2_curve_sync": "curve",
    "smart_hot_water": "dhw",            # #642 PR 2 (boost-only)
    "solar_boost": "solar_boost",        # #641 PR 4
    "cheap_hours_preheat": "price_shift",   # #643 PR 4
}
KINDS = ("step", "stop", "start", "hold", "release", "pause", "resume",
         "sync", "refresh", "refused", "notify", "user_off",   # #662: user_off = not started, off by a person
         "advice")                                             # #645: what it would do (writes nothing)
WRITE_KINDS = frozenset({"step", "stop", "start", "hold", "release", "sync"})
STEP_SOURCES = ("advice", "room")       # #596 PR 2: what a comfort-trim step followed

MAX_ACTIONS = 60           # per controller
MAX_CHANGES = 40
ACTIVE_S = 7 * 86400.0     # a controller without a report for 7 days is idle
STABILIZE_S = 48 * 3600.0  # first 48 h after the first write
OWN_S = 900.0              # a command of DCM itself and its state change, through the cloud
MATCH_S = 180.0            # a reported write and its state change
# #605: the P1/P2 bridge reports a written value only once the unit has it
# (prod-1: 20-50 min after the write), often on a second entity of the same
# role (number.*_leaving_water_offset next to the bridge climate)
READBACK_S = 5400.0
DAY_S = 86400.0
ROOM_EVERY_S = 1800.0
ROOM_KEEP_S = 7 * 86400.0
MANUAL_ALERT_S = 1800.0    # a manual change raises the alert this long
HUNT_REVERSALS = 3         # direction changes of the offset in 48 h
FLAP_SWITCHES = 8          # stops + starts (holds + releases) in 24 h
REFUSED_WATCH = 3          # refused writes in 24 h
GOOD_ERR_K = 0.5
ACT_ERR_K = 1.0
MIN_ROOM_SAMPLES = 12      # 6 h of 30-min samples

# Settings that suit the heat emitters (Configure -> Home profile)
COOLDOWN_H = {"underfloor": 3.5, "radiators": 1.5, "fan_coils": 1.0, "mixed": 2.5}
MIN_LWT_C = {"underfloor": 25, "radiators": 30, "fan_coils": 30, "mixed": 28}
MAX_LWT_C = {"underfloor": 40, "radiators": 55, "fan_coils": 50, "mixed": 45}
TURNOVER_FALLBACK_C = 6.0


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _val(v: Any) -> Any:
    """A reported value as a number when it is one, else short text."""
    x = _num(v)
    if x is not None:
        return int(x) if x == int(x) else round(x, 2)
    return None if v is None else str(v)[:60]


def new_state() -> dict[str, Any]:
    # entity_roles (#605): watched entity -> role, for the P1/P2 readback
    return {"version": 1, "controllers": {}, "changes": [], "rooms": [], "shadow": [],
            "entity_roles": {}, "tuning": {}, "held": {}, "released": [], "advice": [], "writes": [],
            "held_back_seen": {}, "trim_pause": {}, "off_seen": {}}


def normalize(data: Any) -> dict[str, Any]:
    """A stored state, repaired where a field is missing or of the wrong type."""
    out = new_state()
    if not isinstance(data, Mapping):
        return out
    ctrls = data.get("controllers")
    if isinstance(ctrls, Mapping):
        out["controllers"] = {str(k): dict(v) for k, v in ctrls.items() if isinstance(v, Mapping)}
    for key in ("changes", "rooms", "shadow", "released"):
        val = data.get(key)
        if isinstance(val, list):
            out[key] = [x for x in val if isinstance(x, (Mapping, list))]
    roles = data.get("entity_roles")
    if isinstance(roles, Mapping):
        out["entity_roles"] = {str(k): str(v) for k, v in roles.items()}
    out["tuning"] = _tuning(data.get("tuning"))   # #625
    out["held"] = _hold.normalize(data.get("held"))  # #646 §1
    out["advice"] = _advice.normalize(data.get("advice"))  # #645
    out["writes"] = _budget.normalize(data.get("writes"))  # #646 §2
    out["trim_pause"] = _resp.normalize(data.get("trim_pause"))  # #659
    off = data.get("off_seen")        # automation -> last seen turned off (ownership restarts there)
    if isinstance(off, Mapping):
        out["off_seen"] = {str(k): float(v) for k, v in off.items() if isinstance(v, (int, float))}
    seen = data.get("held_back_seen")
    if isinstance(seen, Mapping):
        out["held_back_seen"] = {str(k): str(v) for k, v in seen.items()}
    dhw_cooldowns = data.get("dhw_cooldowns")
    if isinstance(dhw_cooldowns, Mapping):
        out["dhw_cooldowns"] = {str(k): float(v) for k, v in dhw_cooldowns.items()
                                if isinstance(v, (int, float))}
    book = data.get("advise")         # #653 act gate: days in Advise and "done" survive a restart
    if isinstance(book, Mapping):
        out["advise"] = {str(k): dict(v) for k, v in book.items() if isinstance(v, Mapping)}
    night = data.get("room_night")    # #1642: the night in which heating has been off
    if isinstance(night, str):
        out["room_night"] = night
    cold = data.get("room_night_cold")
    if isinstance(cold, str) and len(cold) <= 128:
        out["room_night_cold"] = cold
    ready = data.get("room_night_ready")
    if isinstance(ready, str) and len(ready) <= 160:
        out["room_night_ready"] = ready
    by_day, source = data.get("room_day_c"), data.get("room_day_scope")
    if (isinstance(by_day, (int, float)) and not isinstance(by_day, bool)
            and 5 <= by_day <= 35 and isinstance(source, str)
            and len(source) == 64 and all(char in "0123456789abcdef" for char in source)):
        out.update(room_day_c=by_day, room_day_scope=source)
    warm = data.get("room_warm")
    if isinstance(warm, Mapping):
        out["room_warm"] = {k: v for k, v in warm.items() if k in ("due", "goal", "late", "shift", "ran", "water")
                            and isinstance(v, (int, float)) and math.isfinite(v)}
    proof = data.get("p1p2_answers")  # #1462: this heat pump's proof that it acts on a P1/P2 offset
    if isinstance(proof, Mapping) and isinstance(proof.get("pair"), str):
        out["p1p2_answers"] = {"pair": proof["pair"], **{way: float(proof[way]) for way in ("up", "down")
                                                        if isinstance(proof.get(way), (int, float))}}
    trial = _trial.normalize(data.get(_trial.STATE_KEY))
    if trial:
        out[_trial.STATE_KEY] = trial
    season = data.get("season")       # #646 §8: kept over a restart (no write before the first check)
    if isinstance(season, Mapping) and season.get("season") in _season.SEASONS:
        out["season"] = dict(season)
    return out


def record_action(state: dict[str, Any], *, now: float, automation: str, blueprint: str,
                  version: str = "", kind: str = "step", entity: str | None = None,
                  old: Any = None, new: Any = None, reason: str = "",
                  cooldown_h: Any = None, target: Any = None, at_limit: bool = False,
                  paused: list[str] | None = None, source: str | None = None,
                  context_id: str | None = None) -> dict[str, Any]:
    """Store one reported action; returns it."""
    ctrls = state.setdefault("controllers", {})
    ctrl = ctrls.setdefault(automation, {"first_ts": now, "actions": [], "last": {}, "entities": []})
    if ctrl.get("blueprint") and ctrl["blueprint"] != blueprint:
        ctrl["mixed_blueprints"] = True
    ctrl["blueprint"] = blueprint
    ctrl["role"] = BLUEPRINT_ROLES.get(blueprint, "other")
    ctrl["version"] = str(version or "")
    ctrl["last_ts"] = now
    if kind in WRITE_KINDS and "first_write_ts" not in ctrl:
        ctrl["first_write_ts"] = now
    ctrl.setdefault("last", {})[kind] = now
    if entity:
        ents = ctrl.setdefault("entities", [])
        if entity not in ents:
            ents.append(entity)
            del ents[:-6]
    if _num(cooldown_h) is not None:
        ctrl["cooldown_h"] = _num(cooldown_h)
    if _num(target) is not None:
        ctrl["target"] = _num(target)
    if kind == "pause":
        ctrl["paused"] = sorted(set(ctrl.get("paused") or []) | set(paused or []))
    elif kind == "resume":
        ctrl["paused"] = []
    action = {"ts": now, "kind": kind, "blueprint": blueprint, "entity": entity or "", "old": _val(old),
              "new": _val(new), "reason": str(reason or "")[:200], "at_limit": bool(at_limit)}
    if context_id:
        action["context_id"] = context_id
    if source:
        action["source"] = source       # #596: the step followed the forecast advice or the room
    acts = ctrl.setdefault("actions", [])
    acts.append(action)
    del acts[:-MAX_ACTIONS]
    return action


def record_change(state: dict[str, Any], *, now: float, entity: str, old: Any, new: Any,
                  by: str, user_id: str | None = None,
                  context_id: str | None = None, parent_id: str | None = None) -> dict[str, Any]:
    """A write that may not come from a blueprint: ``by`` is user or pending."""
    change = {"ts": now, "entity": entity, "old": _val(old), "new": _val(new), "by": by}
    if user_id:
        change["user_id"] = user_id
    if context_id:
        change["context_id"] = context_id
    if parent_id:
        change["parent_id"] = parent_id
    changes = state.setdefault("changes", [])
    changes.append(change)
    del changes[:-MAX_CHANGES]
    return change




def _prefer_context(change: Mapping[str, Any], writes: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    contexts = (change.get("context_id"), change.get("parent_id"))
    matches = [w for w in writes if w.get("context_id") and w["context_id"] in contexts]
    return matches or writes


def _reported(state: Mapping[str, Any], change: Mapping[str, Any]) -> bool:
    ts = float(change.get("ts", 0))
    writes: list[Mapping[str, Any]] = [
        a for ctrl in (state.get("controllers") or {}).values() for a in ctrl.get("actions") or ()
        if a.get("kind") in WRITE_KINDS and a.get("entity") == change.get("entity")
        and abs(float(a.get("ts", 0)) - ts) <= MATCH_S]
    return any(_matches_target(change, a) for a in _prefer_context(change, writes)) or any(
        a["entity"] == change.get("entity") and 0 <= ts - a["ts"] <= OWN_S and _matches_target(change, a)
        for a in state.get("own") or ())


def record_own(state: dict[str, Any], now: float, entity: str, new: Any) -> None:
    """A command DCM's own functions send: its state change is not someone else's."""
    own = [a for a in state.get("own") or () if 0 <= now - a["ts"] <= OWN_S]
    state["own"] = [*own, {"ts": now, "entity": entity, "new": new}][-MAX_CHANGES:]


def _numval(v: Any) -> float | None:
    """A written value as a number: -3, "-3" or a climate's "heat/-3.0"."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).rsplit("/", 1)[-1])
    except (TypeError, ValueError):
        return None



def _matches_target(change: Mapping[str, Any], write: Mapping[str, Any]) -> bool:
    """Compare the changed setting to the reported value, not just its entity."""
    expected, actual = write.get("new"), change.get("new")
    if expected is None or actual is None:
        return False
    if expected == actual:
        return True
    if str(change.get("entity")).startswith("climate.") and "/" in str(actual):
        mode, temperature = str(actual).split("/", 1)
        if write.get("kind") == "start" and expected == "on":  # legacy room blueprint log
            expected = "heat"
        if expected == mode:
            return True
        old_mode, sep, _ = str(change.get("old")).partition("/")
        if sep and old_mode != mode:
            # A setpoint change alone does not explain an HVAC mode change.
            return False
        actual = temperature
    if (expected, actual) in (("turn_off", "off"), ("turn_on", "on")):
        return True
    target = _numval(expected)
    return target is not None and _numval(actual) == target

def _readback(state: Mapping[str, Any], ch: Mapping[str, Any]) -> bool:
    """#605: the unit reporting a value a blueprint or a person wrote to
    another entity of the same role (or the same entity) not long before."""
    roles: Mapping[str, Any] = state.get("entity_roles") or {}
    ent = str(ch.get("entity"))
    role = roles.get(ent)
    if role == "heat_pump_switch" and ch.get("new") in ("on", "off"):
        return _switch_follows(state, ch)
    val = _numval(ch.get("new"))
    if val is None:
        return False
    ts = float(ch.get("ts", 0))

    def same(e: Any) -> bool:
        return e == ent or (role is not None and roles.get(e) == role)

    writes: list[Mapping[str, Any]] = [
        a for ctrl in (state.get("controllers") or {}).values() for a in ctrl.get("actions") or ()
        if a.get("kind") in WRITE_KINDS]
    writes += [c for c in state.get("changes") or () if c.get("by") == "user"]
    nearby = [w for w in writes if same(w.get("entity")) and 0 <= ts - float(w.get("ts", 0)) <= READBACK_S]
    return any(_matches_target(ch, w) for w in _prefer_context(ch, nearby))


ON_MODES = frozenset({"on", "heat", "cool", "heat_cool", "auto", "turn_on"})


def _on_off(write: Mapping[str, Any]) -> str | None:
    """What a write asks of the unit: ``on``, ``off`` or nothing (a setpoint)."""
    kind, new = write.get("kind"), str(write.get("new")).split("/", 1)[0]
    if kind == "stop" or new in ("off", "turn_off"):
        return "off"
    if kind == "start" or (new in ON_MODES and str(write.get("entity", "")).split(".", 1)[0] in ("climate", "switch")):
        return "on"
    return None


def _switch_follows(state: Mapping[str, Any], ch: Mapping[str, Any]) -> bool:
    """The P1/P2 bridge's heat-pump switch following a start / stop written
    on a climate (Onecta or the bridge): the latest on/off write before it,
    by a blueprint or a person, asked for this state."""
    ts = float(ch.get("ts", 0))
    writes: list[Mapping[str, Any]] = [
        a for ctrl in (state.get("controllers") or {}).values() for a in ctrl.get("actions") or ()
        if a.get("kind") in WRITE_KINDS]
    writes += [c for c in state.get("changes") or () if c.get("by") == "user"]
    asked = [(float(w.get("ts", 0)), s) for w in writes
             if (s := _on_off(w)) is not None and 0 <= ts - float(w.get("ts", 0)) <= READBACK_S]
    return bool(asked) and max(asked)[1] == ch.get("new")


def matches_sibling(roles: Mapping[str, Any], entity: str, new: Any,
                    values: Mapping[str, Any]) -> bool:
    """#636: ``new`` is what another entity of the same role already holds:
    the unit (or Onecta's cloud) reporting a value written on the other one."""
    role = roles.get(entity)
    val = _numval(new)
    if role is None or val is None:
        return False
    return any(e != entity and roles.get(e) == role and _numval(v) == val for e, v in values.items())


def resolve_changes(state: dict[str, Any], now: float) -> None:
    """Pending changes: a blueprint reported it -> dropped; else after MATCH_S external.

    A person's call recorded on the same entity just before also explains it.
    #605: the unit reporting a recent write back (P1/P2 readback) is kept
    as ``readback``, not counted as an external change.
    """
    keep: list[dict[str, Any]] = []
    changes = state.get("changes") or []
    for ch in changes:
        if ch.get("by") != "pending":
            keep.append(ch)
            continue
        ts = float(ch.get("ts", 0))
        if _reported(state, ch):
            continue
        if _readback(state, ch):
            ch["by"] = "readback"
            keep.append(ch)
            continue
        if any(o.get("by") == "user" and o.get("entity") == ch.get("entity")
               and 0 <= ts - float(o.get("ts", 0)) <= MATCH_S and _matches_target(ch, o)
               for o in changes):
            continue
        if now - ts >= MATCH_S:
            ch["by"] = "external"
        keep.append(ch)
    state["changes"] = keep


def record_room(state: dict[str, Any], now: float, room: Any, target: Any, outdoor: Any = None) -> bool:
    """One room sample per ROOM_EVERY_S; keeps ROOM_KEEP_S. The outdoor
    temperature (4th value) scores the hot-water boost advice (#642 PR 2)."""
    r = _num(room)
    if r is None:
        return False
    rooms = state.setdefault("rooms", [])
    if rooms and now - float(rooms[-1][0]) < ROOM_EVERY_S - 60:
        return False
    rooms.append([now, round(r, 2), _num(target), _num(outdoor)])
    while rooms and now - float(rooms[0][0]) > ROOM_KEEP_S:
        rooms.pop(0)
    return True


# #596: the forecast trim advice next to every step the comfort trim takes
SHADOW_KEEP_S = 14 * 86400.0
SHADOW_MAX = 300
SHADOW_SUMMARY_S = 7 * 86400.0


def record_shadow(state: dict[str, Any], *, now: float, old: Any, new: Any, advice: Any,
                  room_error_k: Any, source: str | None = None) -> dict[str, Any] | None:
    """One trim step with the advice published at that moment (None: no step)."""
    o, n = _num(old), _num(new)
    if o is None or n is None or o == n:
        return None
    a = _num(advice)
    row = {"ts": now, "old": _val(o), "new": _val(n), "advice": None if a is None else int(round(a)),
           "err": None if _num(room_error_k) is None else round(float(room_error_k), 2)}
    if source:
        row["source"] = source          # follow mode: advice or room (the blueprint says)
    rows = state.setdefault("shadow", [])
    rows.append(row)
    while rows and (now - float(rows[0]["ts"]) > SHADOW_KEEP_S or len(rows) > SHADOW_MAX):
        rows.pop(0)
    return row


def shadow_summary(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Last 7 days: did the advice point the way the trim stepped?

    The advice is a change from the water temperature at that moment
    (#596): ``agree``: the step went the way it pointed; ``disagree``: the
    advice pointed the other way or asked to stay; ``no_advice``: unknown at that moment. The mean room error (target
    - room, K) of each group tells which side kept the room closer."""
    rows = [r for r in state.get("shadow") or []
            if isinstance(r, Mapping) and now - float(r.get("ts") or 0.0) <= SHADOW_SUMMARY_S]
    groups: dict[str, list[float | None]] = {"agree": [], "disagree": [], "no_advice": []}
    for r in rows:
        o, n, a = _num(r.get("old")), _num(r.get("new")), _num(r.get("advice"))
        if o is None or n is None:
            continue
        if a is None:
            key = "no_advice"
        else:
            key = "agree" if (n - o) * a > 0 else "disagree"
        groups[key].append(_num(r.get("err")))
    out: dict[str, Any] = {"steps": sum(len(g) for g in groups.values()),
                           "followed": sum(1 for r in rows if r.get("source") == "advice")}
    for key, errs in groups.items():
        known = [e for e in errs if e is not None]
        out[key] = len(errs)
        out[f"{key}_err_k"] = round(sum(known) / len(known), 2) if known else None
    return out


def active_controllers(state: Mapping[str, Any], now: float) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in (state.get("controllers") or {}).items()
            if now - float(v.get("last_ts", 0)) <= ACTIVE_S}



def controlled_entities(state: Mapping[str, Any], now: float,
                        instances: Mapping[str, Mapping[str, Any]] | None = None,
                        arbitration: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, str]:
    """Current write ownership, distinct from recently seen automation history."""
    out: dict[str, str] = {}
    arb = arbitration if arbitration is not None else arbitrate(instances or {}, state.get("controllers") or {})
    for auto, ctrl in active_controllers(state, now).items():
        inst = (instances or {}).get(auto) or {}
        if instances is not None and not (arb.get(auto) or {}).get("allowed"):
            continue
        own = inst.get("owned_since", inst.get("since"))   # beta.1: a restart is not a fresh start
        since = max(float(own or 0), now - ACTIVE_S)
        targets = inst.get("targets") or ()
        for act in ctrl.get("actions") or ():
            ent = act.get("entity")
            if (not ent or act.get("kind") not in WRITE_KINDS or act.get("new") is None
                    or float(act.get("ts") or 0) < since or (targets and ent not in targets)):
                continue
            # A verified alias is the same setting, not a second owner.
            for target in targets or (ent,):
                out.setdefault(target, auto)
    return out

def suggestions(options: Mapping[str, Any], turnover_c: Any = None) -> dict[str, Any]:
    """Blueprint settings that suit this house (home profile + learned turnover)."""
    hs = str(options.get("heating_system") or "unknown")
    known = hs in COOLDOWN_H
    cooldown = COOLDOWN_H.get(hs, 3.0)
    screed = _num(options.get("screed_thickness_cm"))
    if hs in ("underfloor", "mixed") and screed:
        cooldown += 1.0 if screed >= 7 else (-1.0 if screed <= 4 else 0.0)
    t = _num(turnover_c)
    return {
        "heating_system": hs,
        "basis": "home_profile" if known else "default",
        "cooldown_h": round(max(0.5, cooldown), 1),
        "deadband_k": 0.3,
        "min_offset_k": -3,
        "max_offset_k": 3,
        "min_lwt_c": MIN_LWT_C.get(hs, 25),
        "max_lwt_c": MAX_LWT_C.get(hs, 50),
        "hysteresis_k": 0.3,
        "guard_hysteresis_k": 0.4,
        "guard_min_hold_min": 45,
        "min_on_min": 60,
        "min_off_min": 45,
        "frost_guard_c": 2.0,
        "turnover_c": round(t, 1) if t is not None else TURNOVER_FALLBACK_C,
        "turnover_learned": t is not None,
    }


def _reversals(acts: list[Mapping[str, Any]]) -> int:
    signs: list[int] = []
    for a in acts:
        o, n = _num(a.get("old")), _num(a.get("new"))
        if o is None or n is None or o == n:
            continue
        signs.append(1 if n > o else -1)
    return sum(1 for i in range(1, len(signs)) if signs[i] != signs[i - 1])


def _room_error(rooms: list[Any], since: float, until: float, fallback: float | None) -> tuple[float | None, int]:
    errs = []
    for row in rooms:
        ts, room = float(row[0]), _num(row[1])
        tgt = _num(row[2]) if len(row) > 2 else None
        tgt = tgt if tgt is not None else fallback
        if since <= ts <= until and room is not None and tgt is not None:
            errs.append(abs(room - tgt))
    return (round(sum(errs) / len(errs), 2) if errs else None), len(errs)


def verdict(ctrl: Mapping[str, Any], rooms: list[Any], now: float) -> dict[str, Any]:
    """stabilizing / good / watch / act / idle, with the reason and the numbers."""
    acts = list(ctrl.get("actions") or [])
    if now - float(ctrl.get("last_ts", 0)) > ACTIVE_S:
        return {"verdict": "idle", "reason": "no_reports"}
    role = ctrl.get("role")
    day = [a for a in acts if now - float(a["ts"]) <= DAY_S]
    two = [a for a in acts if now - float(a["ts"]) <= 2 * DAY_S]
    out: dict[str, Any] = {"actions_24h": len([a for a in day if a["kind"] in WRITE_KINDS])}
    steps = [a for a in two if a["kind"] == "step"]
    if role == "lwt_offset":
        out["reversals_48h"] = _reversals(steps)
        if out["reversals_48h"] >= HUNT_REVERSALS:
            return {**out, "verdict": "act", "reason": "hunting"}
    if role in ("start_stop", "turnover_guard"):
        sw = len([a for a in day if a["kind"] in ("stop", "start", "hold", "release")])
        out["switches_24h"] = sw
        if sw >= FLAP_SWITCHES:
            return {**out, "verdict": "act", "reason": "flapping"}
    refused = len([a for a in day if a["kind"] == "refused"])
    if refused >= REFUSED_WATCH:
        return {**out, "refused_24h": refused, "verdict": "watch", "reason": "refused"}
    first = ctrl.get("first_write_ts")
    if first is None:
        return {**out, "verdict": "good", "reason": "no_writes_needed"}
    if now - float(first) < STABILIZE_S:
        return {**out, "verdict": "stabilizing", "reason": "first_48h",
                "until_ts": float(first) + STABILIZE_S}
    cooldown_s = (_num(ctrl.get("cooldown_h")) or 0.0) * 3600.0
    last_step = (ctrl.get("last") or {}).get("step")
    if role == "lwt_offset" and last_step and now - float(last_step) < 2 * cooldown_s:
        return {**out, "verdict": "stabilizing", "reason": "settling",
                "until_ts": float(last_step) + 2 * cooldown_s}
    if role == "lwt_offset" and steps[-1:] and steps[-1].get("at_limit") \
            and now - float(steps[-1]["ts"]) >= DAY_S:
        return {**out, "verdict": "watch", "reason": "at_limit"}
    if role in ("lwt_offset", "start_stop", "turnover_guard"):
        err, n = _room_error(rooms, now - DAY_S, now, _num(ctrl.get("target")))
        out["room_error_k"], out["room_samples"] = err, n
        if err is not None and n >= MIN_ROOM_SAMPLES:
            if err > ACT_ERR_K:
                return {**out, "verdict": "act", "reason": "off_target"}
            if err > GOOD_ERR_K:
                return {**out, "verdict": "watch", "reason": "near_target"}
            return {**out, "verdict": "good", "reason": "on_target"}
        return {**out, "verdict": "stabilizing", "reason": "few_room_samples"}
    return {**out, "verdict": "good", "reason": "working"}


def summary(state: dict[str, Any], now: float, options: Mapping[str, Any] | None = None,
            turnover_c: Any = None,
            instances: Mapping[str, Mapping[str, Any]] | None = None,
            backends: Mapping[str, str] | None = None,
            live: Mapping[str, int] | None = None) -> dict[str, Any]:
    """The control sensor: state + attributes.

    ``instances``: the automations / scripts that use an official blueprint
    (enabled or not, reported or not), see ``arbitrate``.
    """
    resolve_changes(state, now)
    _advice.settle(state, now)
    active = active_controllers(state, now)
    inst = dict(instances or {})
    arb = arbitrate(inst, state.get("controllers") or {})
    controlled = controlled_entities(state, now, instances, arb)
    rooms = list(state.get("rooms") or [])
    ctrls: dict[str, Any] = {}
    for auto, ctrl in (state.get("controllers") or {}).items():
        ctrls[auto] = {
            "blueprint": ctrl.get("blueprint"), "version": ctrl.get("version"),
            "role": ctrl.get("role"), "entities": list(ctrl.get("entities") or []),
            "first_ts": ctrl.get("first_ts"), "last_ts": ctrl.get("last_ts"),
            "last": dict(ctrl.get("last") or {}), "paused": list(ctrl.get("paused") or []),
            "cooldown_h": ctrl.get("cooldown_h"), "target": ctrl.get("target"),
            "recent": [{k: v for k, v in a.items() if k != "context_id"} for a in (ctrl.get("actions") or [])[-5:]],
            **verdict(ctrl, rooms, now),
        }
        if ctrl.get("role") == "lwt_offset":   # #659: the house's response to a step
            ctrls[auto]["response"] = _resp.response(ctrl, rooms, now, state.get("trim_pause"))
        hold = ctrl.get("hold") or {}
        if hold.get("changed_ts") is not None and (instances is None or holding(inst.get(auto) or {}, ctrl)):
            ctrls[auto]["hold"] = {"entity": hold["entity"], "changed_ts": hold["changed_ts"]}
    back = _budget.held_back(state, now, inst, backends or {}, live)   # #646 §2 + §3
    blueprints: dict[str, Any] = {}
    for auto, info in inst.items():
        row = {"blueprint": info.get("blueprint"), "enabled": bool(info.get("enabled")),
               "since": info.get("since"), "activation_conflicts": to_turn_off(inst, auto), **arb[auto]}
        if row["allowed"] and auto in back:
            row.update(allowed=False, blocked_by=back[auto]["by"], reason=back[auto]["reason"],
                       until=back[auto]["until"])
        c = ctrls.get(auto)
        row["verdict"] = ("off" if not row["enabled"] else "blocked" if not row["allowed"]
                          else (c or {}).get("verdict", "waiting"))
        row["reason_verdict"] = (c or {}).get("reason") if row["verdict"] == (c or {}).get("verdict") else None
        blueprints[auto] = row
    day_changes = [c for c in state.get("changes") or [] if now - float(c["ts"]) <= DAY_S]
    manual = [c for c in day_changes if c.get("by") == "user"]
    external = [c for c in day_changes if c.get("by") == "external"]
    on_controlled = [c for c in manual + external if c.get("entity") in controlled]
    if not controlled:
        who = "external" if external else "manual"
    else:
        who = "mixed" if on_controlled else "blueprint"
    worst = "none"
    eligible = active if instances is None else {a for a in active if (arb.get(a) or {}).get("allowed")}
    for rank in ("act", "watch", "stabilizing", "good"):
        if any(c["verdict"] == rank for a, c in ctrls.items() if a in eligible):
            worst = rank
            break
    return {
        "state": who,
        "verdict": worst,
        "active": sorted(active),
        "controllers": ctrls,
        "blueprints": blueprints,
        "blocked": sorted(a for a, r in blueprints.items() if r["verdict"] == "blocked"),
        "controlled_entities": controlled,
        "manual_changes_24h": len(manual),
        "external_changes_24h": len(external),
        # #605: the unit reporting a recent write back (P1/P2), not counted above
        "readbacks_24h": sum(1 for c in day_changes if c.get("by") == "readback"),
        "changes": [{k: v for k, v in c.items() if k not in ("context_id", "parent_id")}
                    for c in day_changes if c.get("by") != "pending"][-10:],
        "log": control_log(state),
        "suggestions": suggestions(options or {}, turnover_c),
        **_hold.view(state, now),     # #646 §1: held values, last releases
        **_advice.view(state, now),   # #645: open advice and its score
        "budget": _budget.usage(state, now, inst, backends or {}, live),   # #646 §2
        "held_back": back,                                           # #646 §3
    }


LOG_SIZE = 10


def control_log(state: Mapping[str, Any], size: int = LOG_SIZE) -> list[dict[str, Any]]:
    """#617: the last ``size`` events, newest first: what a blueprint did
    (``by`` = blueprint, with its automation, blueprint and kind) and what
    a person or something outside changed (``by`` = user / external /
    readback). Not limited to 24 h: the card shows the latest whatever their age."""
    events: list[dict[str, Any]] = []
    for auto, ctrl in (state.get("controllers") or {}).items():
        for act in ctrl.get("actions") or ():
            ev = {"ts": act.get("ts"), "by": "blueprint", "automation": auto,
                  "blueprint": ctrl.get("blueprint"), "kind": act.get("kind"),
                  "entity": act.get("entity") or "", "old": act.get("old"), "new": act.get("new"),
                  "reason": act.get("reason") or ""}
            if act.get("source"):
                ev["source"] = act["source"]
            events.append(ev)
    for ch in state.get("changes") or ():
        if ch.get("by") in ("user", "external", "readback"):
            events.append({"ts": ch.get("ts"), "by": ch.get("by"), "entity": ch.get("entity") or "",
                           "old": ch.get("old"), "new": ch.get("new")})
    events.sort(key=lambda e: float(e.get("ts") or 0), reverse=True)
    return events[:size]


DHW_ROLES = frozenset({"dhw", "dhw_boost", "dhw_setpoint", "dhw_target"})
DHW_BLUEPRINTS = frozenset({"smart_hot_water"})
DHW_LOG_S = 7 * 86400.0


def dhw_log(state: Mapping[str, Any], now: float, size: int = LOG_SIZE) -> list[dict[str, Any]]:
    """beta.2: what blueprints did to the hot water in the last 7 days,
    newest first (writes on an entity of a hot-water role, or anything the
    hot-water blueprint reported); ``held`` while the value is still held."""
    roles: Mapping[str, Any] = state.get("entity_roles") or {}
    held = state.get("held") or {}
    out: list[dict[str, Any]] = []
    for auto, ctrl in (state.get("controllers") or {}).items():
        for act in ctrl.get("actions") or ():
            ent = str(act.get("entity") or "")
            ts = float(act.get("ts") or 0)
            if act.get("kind") not in WRITE_KINDS or now - ts > DHW_LOG_S:
                continue
            if roles.get(ent) not in DHW_ROLES and ctrl.get("blueprint") not in DHW_BLUEPRINTS:
                continue
            out.append({"ts": ts, "automation": auto, "blueprint": ctrl.get("blueprint"),
                        "kind": act.get("kind"), "entity": ent, "old": act.get("old"), "new": act.get("new"),
                        "reason": act.get("reason") or "", "held": ent in held})
    out.sort(key=lambda e: e["ts"], reverse=True)
    return out[:size]


def alert_states(state: dict[str, Any], now: float, instances: Mapping[str, Mapping[str, Any]] | None = None
                 ) -> tuple[dict[str, bool], dict[str, dict[str, Any]]]:
    """(binary states, alert context) of blueprint_manual_change and blueprint_hunting."""
    controlled = controlled_entities(state, now, instances)
    ctrls = state.get("controllers") or {}
    manual = [c for c in state.get("changes") or [] if c.get("by") == "user"
              and c.get("entity") in controlled and now - float(c["ts"]) <= MANUAL_ALERT_S]
    ctx: dict[str, dict[str, Any]] = {}
    if manual:
        last = manual[-1]
        auto = controlled[last["entity"]]
        ctx["blueprint_manual_change"] = {
            "entity": last["entity"], "old": last.get("old"), "new": last.get("new"),
            "automation": auto, "blueprint": (ctrls.get(auto) or {}).get("blueprint", ""),
        }
    rooms = list(state.get("rooms") or [])
    for auto in dict.fromkeys(controlled.values()):
        v = verdict(ctrls[auto], rooms, now)
        if v["verdict"] == "act" and v["reason"] in ("hunting", "flapping"):
            ctx["blueprint_hunting"] = {
                "automation": auto, "blueprint": ctrls[auto].get("blueprint", ""),
                "reason": v["reason"],
                "count": v.get("reversals_48h", v.get("switches_24h")),
            }
            break
    return ({"blueprint_manual_change": bool(manual),
             "blueprint_hunting": "blueprint_hunting" in ctx}, ctx)


# ---------- #574: several blueprints on one heat pump ----------

# Pairs that must not write at the same time: they steer the same thing
# (heating on / off) and would undo each other. The one that has been on
# longest keeps control. #663: start / stop (heating on / off) and the
# comfort trim (water temperature) steer different things and work together;
# the trim waits while start / stop holds the heating off (DEFER below).
EXCLUSIVE: frozenset[frozenset[str]] = frozenset({
    frozenset({"room_temp_climate_start_stop", "mild_weather_turnover_guard"}),
})
# A blueprint of which only one copy may write (a second copy fights the first)
SINGLE = frozenset({"damped_lwt_comfort_trim", "room_temp_climate_start_stop",
                    "mild_weather_turnover_guard", "solar_boost", "cheap_hours_preheat"})
# (waits, while) : the first does not write while the second holds back
# #641 PR 4: during a solar boost (its hold) the turnover guard yields, the
# comfort trim pauses, room start / stop leaves the heating as it is and the
# hot-water boost waits (the boost may be heating the tank itself)
DEFER: tuple[tuple[str, str], ...] = (("damped_lwt_comfort_trim", "mild_weather_turnover_guard"),
                                      ("damped_lwt_comfort_trim", "room_temp_climate_start_stop"),
                                      ("mild_weather_turnover_guard", "solar_boost"),
                                      ("damped_lwt_comfort_trim", "solar_boost"),
                                      ("room_temp_climate_start_stop", "solar_boost"),
                                      ("smart_hot_water", "solar_boost"),
                                      # #643 PR 4: solar beats price; the price plan beats the efficiency trims
                                      ("cheap_hours_preheat", "solar_boost"),
                                      ("damped_lwt_comfort_trim", "cheap_hours_preheat"),
                                      ("mild_weather_turnover_guard", "cheap_hours_preheat"),
                                      ("room_temp_climate_start_stop", "cheap_hours_preheat"))


def conflicts(a: str, b: str) -> bool:
    """True when blueprints a and b may not both write."""
    if a == b:
        return a in SINGLE
    return frozenset({a, b}) in EXCLUSIVE



def holding(instance: Mapping[str, Any], ctrl: Mapping[str, Any] | None) -> bool:
    """True only for a currently observed hold from this enable session."""
    hold = (ctrl or {}).get("hold") or {}
    changed = hold.get("changed_ts")
    return bool(instance.get("enabled") and changed is not None and hold.get("entity") == instance.get("target")
                and changed == instance.get("target_changed_ts")
                and changed >= float(instance.get("since") or 0))


def _same_unit(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return bool(a.get("target") and b.get("target") and a.get("entry_id") and a.get("entry_id") == b.get("entry_id"))


def _same_actuator(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return bool(set(a.get("targets") or ()).intersection(b.get("targets") or ()))


def _shared_conflict(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    bp, other = str(a.get("blueprint")), str(b.get("blueprint"))
    # Stop and turnover can each interrupt the same heat pump via different
    # controls (thermostat, switch or power limit); otherwise compare actuators.
    return conflicts(bp, other) and (_same_actuator(a, b) or (bp != other and _same_unit(a, b)))

def arbitrate(instances: Mapping[str, Mapping[str, Any]],
              controllers: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Which blueprint instances may write now.

    ``instances``: entity_id -> {"blueprint", "enabled", "since"} (since = when
    it was turned on). Among enabled instances that conflict, the one on the
    longest keeps control (ties: entity id); a deferring one waits while the
    other holds back. Returns entity_id -> {"allowed", "blocked_by", "reason"}.
    """
    on = sorted(((float(v.get("since") or 0), k) for k, v in instances.items() if v.get("enabled")))
    out: dict[str, dict[str, Any]] = {}
    winners: list[str] = []
    for _, auto in on:
        by = [w for w in winners if _shared_conflict(instances[auto], instances[w])]
        if by:
            out[auto] = {"allowed": False, "blocked_by": by, "reason": "exclusive"}
            continue
        winners.append(auto)
        out[auto] = {"allowed": True, "blocked_by": [], "reason": ""}
    for auto in winners:
        bp = str(instances[auto].get("blueprint"))
        waits = [w for w in winners if w != auto and (bp, instances[w].get("blueprint")) in DEFER
                 and (_same_unit(instances[auto], instances[w]) or _same_actuator(instances[auto], instances[w]))
                 and holding(instances[w], controllers.get(w))]
        if waits:
            out[auto] = {"allowed": False, "blocked_by": waits, "reason": "deferred"}
    for auto, v in instances.items():
        if not v.get("enabled"):
            out[auto] = {"allowed": False, "blocked_by": [], "reason": "off"}
    return out


def to_turn_off(instances: Mapping[str, Mapping[str, Any]], automation: str) -> list[str]:
    """Enabled instances that conflict with ``automation`` (turned off to activate it)."""
    me = instances.get(automation) or {}
    return sorted(k for k, v in instances.items()
                  if k != automation and v.get("enabled") and _shared_conflict(me, v))
