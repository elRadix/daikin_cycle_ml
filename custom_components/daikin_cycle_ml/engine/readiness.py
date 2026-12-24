"""#646 §5: readiness checklist per blueprint ("ready 4 of 6").

Each blueprint lists what it needs; every item says whether it is there,
where to set it, and when a default stands in for it (the datasheet or the
home profile for a new install without history), marked ``fallback``.

``act_allowed`` is the gate of the roadmap (#653): a blueprint may act
only when its checklist is complete, its backtest has been shown and it
ran at least ``MIN_ADVISE_DAYS`` in advise mode with a shadow score. Pure:
no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from . import advice

MIN_HISTORY_DAYS = 14
MIN_ADVISE_DAYS = 14

# item -> where the user sets it (a key the cards translate)
WHERE = {
    "heat_loss": "building_card",          # published after 14 heating days (#495)
    "room_sensor": "configure_sensors",
    "control_entity": "control_backend",   # Onecta / P1/P2 / ESPAltherma v2 (#629)
    "pv_forecast": "energy_dashboard",     # a solar forecast on the Energy dashboard (#658)
    "prices": "energy_dashboard",          # import price (#658)
    "history": "wait",                     # finalised days
}

# blueprint -> (items, the control roles that count as its control entity)
NEEDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "damped_lwt_comfort_trim": (("room_sensor", "control_entity", "heat_loss", "history"),
                                ("lwt_offset", "lwt_offset_climate", "lwt_target", "lwt_absolute")),
    "mild_weather_turnover_guard": (("control_entity", "heat_loss", "history"),
                                    ("room_climate", "lwt_climate", "power_limit", "lwt_offset")),
    "room_temp_climate_start_stop": (("room_sensor", "control_entity", "history"),
                                     ("room_climate", "lwt_climate")),
    "learning_phase_guard": (("control_entity",), ("room_climate", "lwt_climate", "lwt_offset")),
    # #642 PR 2: a hot-water boost (Onecta water heater, P1/P2 DHW boost, ESPAltherma hot-water target)
    "smart_hot_water": (("control_entity", "history"), ("dhw", "dhw_boost", "dhw_target")),
    # #641 PR 4: a solar forecast and one of the boost actions (hot water, water offset, room setpoint)
    "solar_boost": (("control_entity", "history", "pv_forecast"),
                    ("dhw", "dhw_boost", "dhw_target", "lwt_offset", "lwt_target", "room_climate")),
    # #643 PR 4: import prices, the house model and a water offset / setpoint or the room setpoint
    "cheap_hours_preheat": (("control_entity", "history", "prices", "heat_loss"),
                            ("lwt_offset", "lwt_offset_climate", "lwt_target", "room_climate")),
}


def control_roles(controls: Mapping[str, Any] | None) -> set[str]:
    """Every control role found by the detection (#574 / #629), any backend."""
    out: set[str] = set()
    for backend in ("onecta", "p1p2", "espaltherma_v2"):
        found = (controls or {}).get(backend)
        if isinstance(found, Mapping):
            out |= {str(k) for k, v in found.items() if v}
    return out


def facts(*, heat_loss: Mapping[str, Any] | None, room_sensor: Any, controls: Mapping[str, Any] | None,
          energy_lines: Mapping[str, Any] | None, history_days: int,
          home_profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The state of each item, from what the integration already knows."""
    lines = energy_lines or {}
    solar = lines.get("solar") or {}
    price = lines.get("import_price") or {}
    profile = home_profile or {}
    return {
        "heat_loss": bool((heat_loss or {}).get("published")),
        "heat_loss_fallback": ("home_profile" if profile.get("floor_area_m2") or profile.get("home_type")
                               else "datasheet"),
        "room_sensor": bool(room_sensor),
        "roles": control_roles(controls),
        "pv_forecast": bool(solar.get("forecast_entries")),
        "prices": price.get("status") == "found",
        "history_days": int(history_days),
    }


def checklist(blueprint: str, f: Mapping[str, Any]) -> dict[str, Any] | None:
    """The checklist of one blueprint; None for an unknown blueprint."""
    if blueprint not in NEEDS:
        return None
    needs, roles = NEEDS[blueprint]
    items: list[dict[str, Any]] = []
    for key in needs:
        item: dict[str, Any] = {"key": key, "where": WHERE[key]}
        if key == "control_entity":
            item["ok"] = bool(f["roles"] & set(roles))
            item["roles"] = sorted(f["roles"] & set(roles)) or list(roles)
        elif key == "history":
            item["ok"] = f["history_days"] >= MIN_HISTORY_DAYS
            item["days"], item["need"] = f["history_days"], MIN_HISTORY_DAYS
        else:
            item["ok"] = bool(f[key])
        if key == "heat_loss" and not item["ok"]:
            item["fallback"] = f["heat_loss_fallback"]
        items.append(item)
    ready = sum(1 for i in items if i["ok"])
    return {"ready": ready, "of": len(items), "complete": ready == len(items),
            "missing": [i["key"] for i in items if not i["ok"]], "items": items}


def all_checklists(f: Mapping[str, Any], blueprints: Any = None) -> dict[str, dict[str, Any]]:
    names = list(blueprints) if blueprints else list(NEEDS)
    return {b: c for b in names if (c := checklist(str(b), f)) is not None}


# the blueprints that write to the heat pump; the learning phase guard only
# switches other automations off, so it may act from the start
GATED = frozenset({"damped_lwt_comfort_trim", "mild_weather_turnover_guard", "room_temp_climate_start_stop",
                   "smart_hot_water", "solar_boost", "cheap_hours_preheat"})
LEGACY_WRITERS = frozenset({"damped_lwt_comfort_trim", "mild_weather_turnover_guard",
                            "room_temp_climate_start_stop"})
_LEGACY_WRITE_KINDS = frozenset({"step", "stop", "start", "hold"})
FORGET_S = 35 * 86400.0    # an automation not heard from in this long starts over


def note_advise(state: dict[str, Any], automation: str, blueprint: str, now: float) -> None:
    """A blueprint reported an advice: it runs in Advise (or Ask) mode."""
    book: dict[str, dict[str, Any]] = state.setdefault("advise", {})
    rec = book.get(automation)
    if rec is None or rec.get("blueprint") != blueprint or now - float(rec.get("seen") or 0.0) > FORGET_S:
        rec = book[automation] = {"blueprint": blueprint, "since": now}
    rec["seen"] = now


def advise_days(state: Mapping[str, Any], automation: str, now: float) -> int:
    rec = (state.get("advise") or {}).get(automation) or {}
    since = rec.get("since")
    return int((now - float(since)) // 86400) if since is not None else 0


def _scored(state: Mapping[str, Any], automation: str, blueprint: str, since: float) -> bool:
    return any(r.get("automation") == automation and r.get("blueprint") == blueprint
               and float(r.get("ts") or 0) >= since and advice.scored_outcome(r)
               for r in state.get("advice") or ())


def _acted_first(state: Mapping[str, Any], automation: str, blueprint: str, since: Any) -> bool:
    """Require a material legacy actuator write from this blueprint before its first advice."""
    ctrl = (state.get("controllers") or {}).get(automation) or {}
    if blueprint not in LEGACY_WRITERS or ctrl.get("blueprint") != blueprint:
        return False
    return any(isinstance(a, Mapping) and a.get("kind") in _LEGACY_WRITE_KINDS
               and a.get("entity") and a.get("new") is not None and a.get("new") != a.get("old")
               and (a.get("blueprint") == blueprint or (not a.get("blueprint") and not ctrl.get("mixed_blueprints")))
               and isinstance(a.get("ts"), (int, float)) and (since is None or a["ts"] < float(since))
               for a in ctrl.get("actions") or ())


def gates(state: dict[str, Any], instances: Mapping[str, Mapping[str, Any]],
          checks: Mapping[str, Mapping[str, Any]], now: float, *,
          price_shift_dynamic: bool = False) -> tuple[dict[str, dict[str, Any]], bool]:
    """The #653 act gate of every official blueprint instance, and whether
    the state changed. Once a blueprint has done its advise days with a
    shadow score that part stays done (it stops reporting advice when it
    acts); readiness and the backtest are checked every time. An automation
    that acted before the gate existed is grandfathered (M7.5): it keeps
    acting; the season, budget, priority and fail-safe checks still apply."""
    book: dict[str, dict[str, Any]] = state.get("advise") or {}
    changed = False
    out: dict[str, dict[str, Any]] = {}
    for auto, info in instances.items():
        bp = str(info.get("blueprint") or "")
        rec = book.get(auto) or {}
        if rec and rec.get("blueprint") != bp:
            del book[auto]
            rec = {}
            changed = True
        if bp not in GATED:
            out[auto] = {"allowed": True, "reasons": [], "gated": False}
            continue
        verified = rec.get("grandfathered") and rec.get("verified_write") is True and bp in LEGACY_WRITERS
        # Older builds saved unverified grandfathered and done flags. Recheck
        # those records before allowing Act, and don't treat their latch as an advice score.
        eligible = rec.get("done") is None or rec.get("grandfathered")
        if verified or (eligible and _acted_first(state, auto, bp, rec.get("since"))):
            if not verified:
                book[auto] = {**rec, "blueprint": bp, "since": rec.get("since", now), "seen": now,
                              "done": now, "grandfathered": True, "verified_write": True}
                state["advise"] = book
                changed = True
            out[auto] = {"allowed": True, "reasons": [], "gated": True, "grandfathered": True,
                         "advise_days": MIN_ADVISE_DAYS, "need_days": MIN_ADVISE_DAYS}
            continue
        if rec.get("grandfathered"):
            rec = {}
            del book[auto]
            changed = True
        check = checks.get(bp)
        price_shift = bp == "cheap_hours_preheat"
        done = rec.get("done") is not None and (not price_shift or rec.get("dynamic_tariff_verified") is True)
        shadow = done or bool(rec and _scored(state, auto, bp, float(rec.get("since") or 0)))
        gate = act_allowed(check, bool((check or {}).get("backtest")),
                           MIN_ADVISE_DAYS if done else advise_days(state, auto, now),
                           shadow and (not price_shift or price_shift_dynamic))
        if gate["allowed"] and not done and auto in book:
            book[auto]["done"] = now
            if price_shift:
                book[auto]["dynamic_tariff_verified"] = True
            changed = True
        out[auto] = {**gate, "gated": True}
    for auto in [a for a, r in book.items() if a not in instances and now - float(r.get("seen") or 0.0) > FORGET_S]:
        del book[auto]
        changed = True
    return out, changed


def act_allowed(check: Mapping[str, Any] | None, backtest_shown: bool, advise_days: int,
                shadow_scored: bool, need_days: int = MIN_ADVISE_DAYS) -> dict[str, Any]:
    """The #653 gate before a blueprint may write: why not, in order."""
    reasons = []
    if not (check or {}).get("complete"):
        reasons.append("readiness")
    if not backtest_shown:
        reasons.append("backtest")
    if advise_days < need_days:
        reasons.append("advise_days")
    if not shadow_scored:
        reasons.append("shadow_score")
    return {"allowed": not reasons, "reasons": reasons, "advise_days": advise_days, "need_days": need_days}
