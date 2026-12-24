"""#625: blueprint settings from the house, adapted when a blueprint hunts.

The control sensor's ``suggestions`` are the settings that fit the house
(home profile, learned turnover point). Each automation that uses an
official blueprint gets its own copy (``tuned``): one step wider each time
it keeps reversing itself (a trim that hunts, a start / stop that flaps),
one step back after two quiet weeks. A blueprint with "Use the house
settings" on reads its copy at every run; one with its own values can be
synced from the Efficiency card (``sync``: the inputs that differ).

Pure functions on the control tracker's state (no Home Assistant imports).
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

# The versions this release ships (blueprints/*/daikin_cycle_ml/*.yaml;
# tests/test_625_blueprint_settings.py pins them to the files).
BLUEPRINT_VERSIONS: dict[str, str] = {
    "damped_lwt_comfort_trim": "1.9.3",
    "room_temp_climate_start_stop": "1.5.5",
    "mild_weather_turnover_guard": "1.7.4",
    "learning_phase_guard": "1.3.3",
    "p1p2_curve_sync": "1.3.2",
    "smart_hot_water": "1.1.5",          # #642 PR 2; beta.2 move mode
    "solar_boost": "1.0.4",              # #641 PR 4
    "cheap_hours_preheat": "1.0.5",      # #643 PR 4
}
BLUEPRINT_DOMAIN: dict[str, str] = dict.fromkeys(BLUEPRINT_VERSIONS, "automation")
BLUEPRINT_DOMAIN["p1p2_curve_sync"] = "script"
RAW_URL = "https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/{ref}/blueprints/{domain}/daikin_cycle_ml/{bp}.yaml"
# Where the blueprints of this build come from. The beta branch serves its
# own blueprints (they need act_ok and the season, which main does not have);
# the blueprint files' source_url and the card's import links use the same ref
# (tests/test_m75_blueprint_ref.py). Set to "main" when beta merges into main.
BLUEPRINT_REF = "beta"
SOURCE_URL = "https://github.com/elRadix/daikin_cycle_ml/blob/{ref}/blueprints/{domain}/daikin_cycle_ml/{bp}.yaml"

# First version with the "Use the house settings" input
HOUSE_SINCE: dict[str, str] = {
    "damped_lwt_comfort_trim": "1.3.0",
    "room_temp_climate_start_stop": "1.2.0",
    "mild_weather_turnover_guard": "1.4.0",
}
HOUSE_INPUT = "house_settings"

# blueprint input -> suggestion key, with the blueprint's own default
INPUTS: dict[str, dict[str, tuple[str, float]]] = {
    "damped_lwt_comfort_trim": {
        "deadband": ("deadband_k", 0.3), "min_offset": ("min_offset_k", -3), "max_offset": ("max_offset_k", 3),
        "cooldown_hours": ("cooldown_h", 3), "min_lwt": ("min_lwt_c", 25), "max_lwt": ("max_lwt_c", 50),
    },
    "room_temp_climate_start_stop": {
        "hysteresis": ("hysteresis_k", 0.3), "min_on_minutes": ("min_on_min", 60),
        "min_off_minutes": ("min_off_min", 45), "frost_guard": ("frost_guard_c", 2),
        "turnover_fallback": ("turnover_c", 6),
    },
    "mild_weather_turnover_guard": {
        "hysteresis": ("guard_hysteresis_k", 0.4), "min_hold_minutes": ("guard_min_hold_min", 45),
        "turnover_fallback": ("turnover_c", 6),
    },
}

# One step wider per hunting episode: (key, "mul" | "add", step, limit)
WIDEN: dict[str, tuple[tuple[str, str, float, float], ...]] = {
    "damped_lwt_comfort_trim": (("cooldown_h", "mul", 1.5, 12.0), ("deadband_k", "add", 0.1, 0.8)),
    "room_temp_climate_start_stop": (("hysteresis_k", "add", 0.1, 1.0), ("min_on_min", "add", 15, 180),
                                     ("min_off_min", "add", 15, 180)),
    "mild_weather_turnover_guard": (("guard_hysteresis_k", "add", 0.2, 2.0), ("guard_min_hold_min", "add", 15, 180)),
}
MAX_LEVEL = 4
WIDEN_GAP_S = 2 * 86400.0      # one step per hunting episode (the verdict looks back 48 h)
RELAX_S = 14 * 86400.0         # one step back after two quiet weeks


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if math.isfinite(x) else None      # #1637: "nan" / "inf" is no reading


def _ver(v: Any) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in str(v).split("."))
    except ValueError:
        return ()


def level_for(blueprint: str, record: Any) -> int:
    """Only apply tuning whose stored blueprint identity is verified."""
    if blueprint not in WIDEN or not isinstance(record, Mapping) or record.get("blueprint") != blueprint:
        return 0
    return int(record.get("level") or 0)


def tune(state: dict[str, Any], now: float, hunting: Mapping[str, str]) -> bool:
    """Widen the automations in ``hunting`` (automation -> blueprint) one
    step, relax the quiet ones; True when something changed."""
    tun = state.setdefault("tuning", {})
    changed = False
    for auto, bp in hunting.items():
        if bp not in WIDEN:
            continue
        t = tun.get(auto)
        if t is None or t.get("blueprint") != bp:
            # The automation ID may have been reused. Restart both the
            # tuning level and the episode timer for the new blueprint.
            t = tun[auto] = {"level": 0, "ts": None, "blueprint": bp}
        if t["level"] < MAX_LEVEL and (t["ts"] is None or now - float(t["ts"]) >= WIDEN_GAP_S):
            t["level"] += 1
            t["ts"] = now
            changed = True
    for auto in list(tun):
        t = tun[auto]
        if auto in hunting or now - float(t.get("ts") or 0.0) < RELAX_S:
            continue
        t["level"] = int(t.get("level") or 0) - 1
        t["ts"] = now
        changed = True
        if t["level"] <= 0:
            del tun[auto]
    return changed


def normalize(data: Any) -> dict[str, dict[str, Any]]:
    """A stored ``tuning`` map, repaired."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(data, Mapping):
        return out
    for auto, t in data.items():
        lvl = _num(t.get("level")) if isinstance(t, Mapping) else None
        if lvl is None or lvl <= 0:
            continue
        out[str(auto)] = {"level": min(int(lvl), MAX_LEVEL), "ts": _num(t.get("ts")) or 0.0,
                          "blueprint": str(t.get("blueprint") or "")}
    return out


def tuned(base: Mapping[str, Any], blueprint: str, level: int) -> dict[str, Any]:
    """The house settings, ``level`` steps wider for this blueprint."""
    out = dict(base)
    for key, kind, step, limit in WIDEN.get(blueprint, ()):
        v = _num(out.get(key))
        if v is None or level <= 0:
            continue
        v = v * step ** level if kind == "mul" else v + step * level
        v = min(v, limit)
        out[key] = math.floor(v * 2 + 0.5) / 2 if kind == "mul" else (round(v) if step >= 1 else round(v, 1))
    return out


def inputs_for(blueprint: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """The blueprint inputs that carry these values."""
    return {inp: values[key] for inp, (key, _d) in INPUTS.get(blueprint, {}).items() if key in values}


def uses_house(blueprint: str, inputs: Mapping[str, Any], version: Any) -> bool:
    """The automation reads the house settings at every run."""
    if blueprint not in HOUSE_SINCE:
        return False
    if HOUSE_INPUT in inputs:
        return inputs[HOUSE_INPUT] is True
    return bool(_ver(version)) and _ver(version) >= _ver(HOUSE_SINCE[blueprint])   # its default: on


def sync_diff(blueprint: str, inputs: Mapping[str, Any], values: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Inputs whose value (or the blueprint default) differs from ``values``."""
    out: list[dict[str, Any]] = []
    for inp, (key, default) in INPUTS.get(blueprint, {}).items():
        want = _num(values.get(key))
        have = _num(inputs.get(inp, default))
        if want is not None and (have is None or abs(have - want) > 1e-6):
            out.append({"input": inp, "key": key, "current": have, "suggested": values.get(key)})
    return out


def describe(blueprint: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """The widened values of this blueprint (for the hunting alert)."""
    return {key: values.get(key) for key, *_ in WIDEN.get(blueprint, ())}


def catalog(ref: str) -> dict[str, dict[str, str]]:
    """Every official blueprint: the version this release ships and where
    to import it from (the branch or tag ``ref``, normally BLUEPRINT_REF)."""
    return {bp: {"version": ver, "domain": BLUEPRINT_DOMAIN[bp],
                 "url": RAW_URL.format(ref=ref, domain=BLUEPRINT_DOMAIN[bp], bp=bp)}
            for bp, ver in BLUEPRINT_VERSIONS.items()}


def per_automation(base: Mapping[str, Any], tuning: Mapping[str, Any],
                   instances: Mapping[str, Mapping[str, Any]],
                   versions: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """automation -> {values, level, house, sync} for every instance of a
    blueprint that takes the house settings."""
    out: dict[str, dict[str, Any]] = {}
    for auto, info in instances.items():
        bp = str(info.get("blueprint") or "")
        if bp not in INPUTS:
            continue
        level = level_for(bp, tuning.get(auto))
        values = tuned(base, bp, level)
        inputs = info.get("inputs") or {}
        house = uses_house(bp, inputs, versions.get(auto))
        out[auto] = {"values": values, "level": level, "house": house,
                     "sync": [] if house else sync_diff(bp, inputs, values)}
    return out
