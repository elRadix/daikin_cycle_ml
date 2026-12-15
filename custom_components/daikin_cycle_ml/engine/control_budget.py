"""#646 §2 + §3: one write budget per backend and one priority order.

Pure: no Home Assistant import. The control tracker counts every write a
blueprint reports (``note``) per backend over a rolling 24 h window. Each
backend keeps a reserve for the fail-safe release (#646 §1); the rest is
shared between the enabled blueprints that write to it, by priority. A
blueprint that used its share, or a lower-priority blueprint whose entity
is held by a higher-priority one, is "held back": it gets an advice line
(#645), never a silent skip. #646 §8: outside the heating season
(``state["season"]``, set by the tracker) a space-heating blueprint is held
back with reason ``season``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from . import season as _season
from .control_hold import SCHEDULE_SUFFIX

WINDOW_S = 86400.0
MAX_LOG = 600
# Writes per 24 h a blueprint may spend per backend. Onecta: Daikin allows
# 200 calls a day per account; the Onecta integration's default polling uses
# about 55 % of them and a write is followed by a refresh, so the blueprints
# get 40 writes. When its diagnostic sensor "Rate limit remaining day" is
# enabled, the account's live count caps that too (``live``): blueprints stop
# while fewer than ACCOUNT_KEEP calls are left for the integration and the app.
# P1/P2: the bridge has its own budget entity on top. ESPAltherma has no
# budget: its firmware (beta, include/control.h) writes a target to the
# unit's RAM at once and to its memory only after 30 s unchanged and at
# most every 5 min (never in RAM-only mode); the ESP itself keeps only the
# thermostat relay state in flash, once per switch.
LIMITS: dict[str, int] = {"onecta": 40, "p1p2": 288}
BACKEND_NAMES = {"onecta": "Daikin Onecta", "p1p2": "P1/P2", "espaltherma_v2": "ESPAltherma"}
RESERVE_MIN = 2            # writes always kept for the fail-safe release
ACCOUNT_KEEP = 20          # Onecta calls left on the account for its own polling and the app

# §3: lower = wins. Safety beats every saving.
CLASSES = ("safety", "comfort", "peak", "solar", "price", "efficiency", "dhw")
BLUEPRINT_CLASS: dict[str, str] = {
    "learning_phase_guard": "safety",
    "frost_guard": "safety",
    "dew_point_guard": "safety",
    "comfort_limits": "comfort",
    "capacity_peak_guard": "peak",
    "solar_boost": "solar",
    "cheap_hours_preheat": "price",
    "hybrid_price_switch": "price",
    "damped_lwt_comfort_trim": "efficiency",
    "mild_weather_turnover_guard": "efficiency",
    "room_temp_climate_start_stop": "efficiency",
    "p1p2_curve_sync": "efficiency",
    "smart_hot_water": "dhw",
}


def rank(blueprint: Any) -> int:
    """Priority of a blueprint (0 = safety); unknown ones rank as efficiency."""
    return CLASSES.index(BLUEPRINT_CLASS.get(str(blueprint), "efficiency"))


def backend_map(controls: Mapping[str, Any] | None, *, schedule_entity: str | None = None) -> dict[str, str]:
    """entity_id -> backend, from the detected controls (blueprint_support)."""
    out: dict[str, str] = {}
    for backend in LIMITS:
        ents = (controls or {}).get(backend)
        if isinstance(ents, Mapping):
            for ent in ents.values():
                if isinstance(ent, str) and "." in ent:
                    out.setdefault(ent, backend)
    if schedule_entity:
        # The bound Onecta tank can be separate from the space-heating unit.
        out[f"{schedule_entity}{SCHEDULE_SUFFIX}"] = "onecta"
    return out


def normalize(data: Any) -> list[list[Any]]:
    """The stored write log: [ts, backend, automation] rows."""
    if not isinstance(data, list):
        return []
    out = []
    for row in data:
        if isinstance(row, list) and len(row) == 3 and isinstance(row[0], (int, float)):
            out.append([float(row[0]), str(row[1]), str(row[2])])
    return out[-MAX_LOG:]


def _log(state: Mapping[str, Any], now: float) -> list[list[Any]]:
    return [r for r in state.get("writes") or [] if now - float(r[0]) < WINDOW_S]


def note(state: dict[str, Any], *, now: float, backend: str | None, automation: str) -> None:
    """Count one write (a release by the fail-safe counts as "fail-safe")."""
    if backend not in LIMITS:
        return
    log = _log(state, now)
    log.append([now, backend, automation])
    state["writes"] = log[-MAX_LOG:]


def reserve(state: Mapping[str, Any], backend: str, backends: Mapping[str, str]) -> int:
    """Writes kept for the fail-safe release: one per held entity, at least 2."""
    held = sum(1 for e in state.get("held") or {} if backends.get(e) == backend)
    return max(RESERVE_MIN, held)


def _writers(state: Mapping[str, Any], instances: Mapping[str, Mapping[str, Any]],
             backends: Mapping[str, str]) -> dict[str, set[str]]:
    """Enabled instance -> backends it writes to (from what it reported)."""
    ctrls = state.get("controllers") or {}
    out: dict[str, set[str]] = {}
    for auto, info in instances.items():
        if info.get("enabled"):
            ents = (ctrls.get(auto) or {}).get("entities") or []
            out[auto] = {backends[e] for e in ents if e in backends}
    return out


def usage(state: Mapping[str, Any], now: float, instances: Mapping[str, Mapping[str, Any]],
          backends: Mapping[str, str], live: Mapping[str, int] | None = None) -> dict[str, dict[str, Any]]:
    """Per backend: used / limit / reserve / left, and the share of every
    enabled blueprint (weight 7 for safety down to 1 for hot water).
    ``live``: calls the account still has today (Onecta's own counter);
    ``left`` is then at most that minus ACCOUNT_KEEP."""
    log = _log(state, now)
    writers = _writers(state, instances, backends)
    out: dict[str, dict[str, Any]] = {}
    for backend, limit in LIMITS.items():
        rows = [r for r in log if r[1] == backend]
        if not rows and not any(backend in b for b in writers.values()):
            continue
        res = reserve(state, backend, backends)
        by: dict[str, int] = {}
        for r in rows:
            by[r[2]] = by.get(r[2], 0) + 1
        users = sorted(a for a, b in writers.items() if backend in b)
        weights = {a: len(CLASSES) - rank(instances[a].get("blueprint")) for a in users}
        pool = max(0, limit - res)
        total = sum(weights.values()) or 1
        left = max(0, limit - len(rows))
        account = (live or {}).get(backend)
        if account is not None:
            left = min(left, max(0, account - ACCOUNT_KEEP))
        out[backend] = {
            "used": len(rows), "limit": limit, "reserve": res,
            "left": left, "account_left": account,
            "by": by,
            "shares": {a: max(1, pool * w // total) for a, w in weights.items()},
            "next_free_ts": rows[0][0] + WINDOW_S if rows else None,
        }
    return out


def _first_own(log: Iterable[list[Any]], backend: str, automation: str) -> float:
    """When the oldest write of ``automation`` on ``backend`` leaves the window
    (a spent share means it wrote at least once)."""
    return next(float(r[0]) + WINDOW_S for r in log if r[1] == backend and r[2] == automation)


def held_back(state: Mapping[str, Any], now: float, instances: Mapping[str, Mapping[str, Any]],
              backends: Mapping[str, str], live: Mapping[str, int] | None = None) -> dict[str, dict[str, Any]]:
    """Enabled instances that may not write now, with who / what holds them
    back and until when: {"reason": "season" | "priority" | "budget" |
    "reserve" | "account", "by": [...], "until": ts | None}. ``account``:
    the account itself has too few calls left today (``live``); ``season``:
    a space-heating blueprint in summer or while cooling (by = [season])."""
    out: dict[str, dict[str, Any]] = {}
    ctrls = state.get("controllers") or {}
    held = state.get("held") or {}
    season = state.get("season")
    for auto, info in sorted(instances.items()):
        if not info.get("enabled"):
            continue
        if _season.paused(season, info.get("blueprint")):
            out[auto] = {"reason": "season", "by": [str((season or {}).get("season"))], "until": None}
            continue
        mine = set((ctrls.get(auto) or {}).get("entities") or [])
        me = rank(info.get("blueprint"))
        by: list[str] = []
        until: list[float] = []
        for ent, row in held.items():
            owner = row.get("automation")
            if ent in mine and owner != auto and owner in instances \
                    and (instances[owner] or {}).get("enabled") \
                    and rank(instances[owner].get("blueprint")) < me:
                by.append(str(owner))
                if row.get("max_until") is not None:
                    until.append(float(row["max_until"]))
        if by:
            out[auto] = {"reason": "priority", "by": sorted(set(by)),
                         "until": min(until) if until else None}
    log = _log(state, now)
    for backend, use in usage(state, now, instances, backends, live).items():
        for auto, share in use["shares"].items():
            if auto in out:
                continue
            acc = use["account_left"]
            if acc is not None and acc - ACCOUNT_KEEP <= use["reserve"]:
                out[auto] = {"reason": "account", "by": [backend], "until": None}
            elif use["left"] <= use["reserve"]:
                out[auto] = {"reason": "reserve", "by": [backend], "until": use["next_free_ts"]}
            elif use["by"].get(auto, 0) >= share:
                out[auto] = {"reason": "budget", "by": [backend],
                             "until": _first_own(log, backend, auto)}
    return out
