"""#574: what the official blueprints read and the notify service they call.

The blueprints under ``blueprints/automation/daikin_cycle_ml/`` find this
integration on their own: the ``cycle_state`` sensor carries

- ``entity_map``: every Daikin Cycle ML entity by its key (the translation
  key), so a blueprint finds ``heating_curve_advice`` in any language;
- ``controls``: the control entities found on this Home Assistant (Daikin
  Onecta, the P1/P2 MQTT bridge, ESPAltherma v2 control numbers), each with
  the backend it belongs to;
- ``automation``: small live values the guards need (outdoor and room
  temperature, the learned turnover point, safe_to_adjust, learning).

``daikin_cycle_ml.notify`` sends a blueprint's message the way the
integration sends its alerts: to the notify target chosen in Configure
(entity or legacy service), with quiet hours, else as a persistent
notification.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Mapping
from datetime import tzinfo
from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .access import admin_if_user
from .blueprint_notice_text import localized_notice, persistent_warnings
from .const import (
    ATTR_DEFROST_OPERATION,
    CONF_HEATING_SYSTEM,
    CONF_INDIVIDUAL_PREFIX,
    CONF_LWT_TRIM_FORECAST,
    CONF_P1P2_MAP,
    CONF_P1P2_PREFIX,
    CONF_SCREED_CM,
    CONF_SOURCE_TYPE,
    DEFAULT_INDIVIDUAL_PREFIX,
    DOMAIN,
    MODE_HEATING,
    SOURCE_SENSOR_ENTITY,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_DEFAULT,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
    family_for_model,
)
from . import onecta_heating
from .engine import lwt_trim_forecast as _lwt_trim
from .engine import p1p2_writes as _p1p2_writes
from .engine import price_shift as _price_shift
from .engine import season as _season
from .engine import solar_boost as _solar_boost
from .engine.timer_health import latest_source_report
from .espaltherma_power_limit import SOURCE_MAX_AGE_S
from .ha_clock import ha_timezone
from .native_trim_discovery import device_belongs_to
from .engine.alert_texts import resolve_language
from .temperature_sensor import read_configured_temperature_c

_LOGGER = logging.getLogger(__name__)

SERVICE_NOTIFY = "notify"
ATTR_MESSAGE = "message"
ATTR_TITLE = "title"
ATTR_ENTRY_ID = "entry_id"
ATTR_QUIET = "respect_quiet_hours"
ATTR_PERSISTENT = "persistent"

SAFE_RUN_MIN = 15.0          # a run settles (flow, ΔT) before a trim is judged
CONTROLS_TTL_S = 300.0       # the registry scan is cached this long
OFFSET_RANGE_K = 10.0        # Onecta / P1/P2 deviation: -10..+10 K

# Daikin Onecta: translation keys of its climate / number entities
_ONECTA = "daikin_onecta"
_ONECTA_KEYS: dict[tuple[str, str], str] = {
    ("climate", "room_temperature"): "room_climate",
    ("climate", "leaving_water_temperature"): "lwt_climate",
    ("climate", "leaving_water_offset"): "lwt_offset_climate",
    ("number", "leaving_water_offset"): "lwt_offset",
    # #629: fixed setpoint (no curve) -> an absolute water temperature, never an offset
    ("number", "leaving_water_temperature"): "lwt_absolute",
    # #629: how the unit is controlled ([C-07]) and whether it has a heating curve
    ("sensor", "controlmode"): "control_mode",
    ("sensor", "setpointmode"): "setpoint_mode",
}

# P1/P2 MQTT bridge: object-id endings (any prefix, see engine/p1p2.py).
# lwt_deviation_heating is the offset in weather-dependent mode;
# lwt_abs_heating is the ABSOLUTE water temperature in fixed mode, never
# an offset (hybrid dump: 43 °C, select fieldsettings_rt_lwt = LWT).
_P1P2_ENDINGS: tuple[tuple[str, str, str], ...] = (
    ("climate", "lwt_deviation_heating", "lwt_offset"),
    ("climate", "lwt_abs_heating", "lwt_absolute"),
    ("climate", "room_room_heating", "room_climate"),
    ("number", "bridge_write_budget", "write_budget"),
    ("select", "quiet_quiet_mode", "quiet_mode"),
    ("switch", "mode_altherma_on", "heat_pump_switch"),
    ("select", "fieldsettings_rt_lwt", "control_mode"),
    ("select", "mode_program_wd_abs", "setpoint_mode"),
    # #642 PR 2: hot water (EPRA12EAV3 bridge0 dump)
    ("switch", "dhw_dhw_boost", "dhw_boost"),
    ("climate", "dhw_dhw_setpoint", "dhw_setpoint"),
)
_P1P2_CURVE = re.compile(r"fieldsettings_1_0([0-3])_")

# ESPAltherma v2 control (experimental): MQTT numbers, names vary per build
_ESP_LWT = re.compile(r"espaltherma.*(leaving_water|lwt).*(target|setpoint)")
_ESP_POWER = re.compile(r"espaltherma.*power_limit")
# #642 PR 2: hot-water target (number.espaltherma_hot_water_target, 45-60 °C) and powerful
_ESP_DHW = re.compile(r"espaltherma.*(hot_water|dhw).*(target|setpoint)")
_ESP_POWERFUL = re.compile(r"espaltherma.*powerful")

_ESP_ROLES = (
    ("number", _ESP_LWT, "lwt_target"), ("number", _ESP_POWER, "power_limit"),
    ("number", _ESP_DHW, "dhw_target"), ("switch", _ESP_POWERFUL, "dhw_boost"),
)

_RegistryScope = tuple[str, str]
_ControlBinding = tuple[str | None, str | None, str | None, _RegistryScope | None, tuple[tuple[str, str], ...]]
_cache: dict[str, tuple[float, _ControlBinding, dict[str, Any]]] = {}

# #596: shadow mode. The comfort trim follows ``sensor.recommended_lwt_trim``
# as soon as the entity map names it; under another key nothing follows it
# until following is switched on (PR 2).
SHADOW_KEYS = {"recommended_lwt_trim": "recommended_lwt_trim_shadow"}


def entity_map(hass: HomeAssistant, entry_id: str) -> dict[str, dict[str, str]]:
    """This entry's entities by key: {"sensor": {key: id}, "binary_sensor": {...}}."""
    out: dict[str, dict[str, str]] = {"sensor": {}, "binary_sensor": {}}
    reg = er.async_get(hass)
    entry = hass.config_entries.async_get_entry(entry_id)
    opts = getattr(getattr(entry, "runtime_data", None), "options", None) or {}
    # #596 PR 2: "follow" publishes the advice under its own key: the comfort trim steps towards it
    shadow = {} if opts.get(CONF_LWT_TRIM_FORECAST) == "follow" else SHADOW_KEYS
    for ent in er.async_entries_for_config_entry(reg, entry_id):
        if ent.platform != DOMAIN or ent.domain not in out or ent.disabled_by is not None:
            continue
        key = ent.translation_key or str(ent.unique_id).rsplit(f"{entry_id}_", 1)[-1]
        out[ent.domain][shadow.get(key, key)] = ent.entity_id
    return out


def _p1p2_prefix(object_id: str, ending: str) -> str:
    return object_id[: -len(ending)]


def installation_entity_identity(hass: HomeAssistant, entity_id: str, platform: str) -> _RegistryScope | None:
    """Verified (device, integration entry) identity from Home Assistant's registry."""
    row = er.async_get(hass).async_get(entity_id)
    if (row is None or row.platform != platform or row.disabled_by is not None
            or not row.device_id or not row.config_entry_id):
        return None
    owner = hass.config_entries.async_get_entry(row.config_entry_id)
    device = dr.async_get(hass).async_get(row.device_id)
    if (owner is None or owner.domain != platform or owner.disabled_by is not None
            or device is None or device.disabled_by is not None or not device_belongs_to(device, owner.entry_id)):
        return None
    return row.device_id, row.config_entry_id


def installation_source_identity(hass: HomeAssistant, entry: Any) -> _RegistryScope | None:
    """Bind the selected source; candidates, names and equal values are not proof."""
    settings = {**entry.data, **entry.options}
    mode = settings.get(CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC)
    if mode == SOURCE_TYPE_P1P2:
        entity = (settings.get(CONF_P1P2_MAP) or {}).get("lw_setpoint")
        return installation_entity_identity(hass, entity, "mqtt") if isinstance(entity, str) else None
    mono = settings.get("source_sensor", SOURCE_SENSOR_ENTITY)
    sources: tuple[Any, ...]
    if mode == SOURCE_TYPE_MONOLITHIC:
        sources = (mono,)
    else:
        coordinator = getattr(entry, "runtime_data", None)
        observed = getattr(getattr(coordinator, "data", None), "source_entity_ids", None)
        prefix = settings.get(CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX)
        if (mode not in (SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO) or not isinstance(observed, tuple)
                or not observed or getattr(coordinator, "source_type", None) != mode
                or getattr(coordinator, "source_entity", None) != mono
                or getattr(coordinator, "individual_prefix", None) != prefix):
            return None
        sources = observed
        suffix = (prefix or "").split(".", 1)[-1]
        if (mode != SOURCE_TYPE_AUTO or sources != (mono,)) and (not suffix or not all(
                isinstance(eid, str) and eid.startswith(("sensor." + suffix, "binary_sensor." + suffix))
                for eid in sources)):
            return None
    identities = {
        (installation_entity_identity(hass, eid, "mqtt")
         or installation_entity_identity(hass, eid, _ONECTA)) if isinstance(eid, str) else None
        for eid in sources
    }
    return next(iter(identities)) if len(identities) == 1 else None


def detect_controls(
    hass: HomeAssistant, p1p2_prefix: str | None = None, *, scope: _RegistryScope | None = None,
    scoped: bool = False, allow_p1p2: bool = True,
) -> dict[str, Any]:
    """Control entities on this Home Assistant, per backend (pure registry scan)."""
    cands: dict[str, list[er.RegistryEntry]] = {}
    p1p2: dict[str, dict[str, str]] = {}
    esp: dict[str, str] = {}
    ratelimit: str | None = None
    onecta_owners: set[str] = set()
    registry = er.async_get(hass)
    candidates = (er.async_entries_for_device(registry, scope[0]) if scope else ()) if scoped else registry.entities.values()
    for ent in candidates:
        if ent.disabled_by is not None:
            continue
        dom, obj = ent.entity_id.split(".", 1)
        if ent.platform == _ONECTA:
            if scoped:
                link = installation_entity_identity(hass, ent.entity_id, _ONECTA)
                if scope is None or link is None or link[0] != scope[0]:
                    continue
                onecta_owners.add(link[1])
            if dom == "sensor" and ent.translation_key == "ratelimitremainingday":
                ratelimit = ent.entity_id    # #646 §2: the account's calls left today (diagnostic, opt-in)
                continue
            role = _ONECTA_KEYS.get((dom, ent.translation_key or ""))
            if role is None and dom == "water_heater":
                role = "dhw"
            if role:
                cands.setdefault(role, []).append(ent)
            continue
        if ent.platform != "mqtt" or (scoped and (not allow_p1p2 or scope is None or
                installation_entity_identity(hass, ent.entity_id, "mqtt") != scope)):
            continue
        for want, ending, role in _P1P2_ENDINGS:
            if dom == want and obj.endswith(ending):
                p1p2.setdefault(_p1p2_prefix(obj, ending), {})[role] = ent.entity_id
        m = _P1P2_CURVE.search(obj)
        if dom == "number" and m:
            p1p2.setdefault(obj[: m.start()], {})[f"curve_1_0{m.group(1)}"] = ent.entity_id
        for domain, pattern, key in _ESP_ROLES:
            if dom == domain and pattern.search(obj):
                esp.setdefault(key, ent.entity_id)
    onecta = _pick_onecta(cands)
    if scoped:
        if len(onecta_owners) != 1:
            onecta, ratelimit = {}, None
        else:
            onecta = {role: entity for role, entity in onecta.items() if len(cands[role]) == 1}
    if p1p2_prefix is not None:
        # Match the configured bridge only. An empty prefix is a valid
        # prefixless bridge, not permission to guess a different one.
        chosen = p1p2.get(p1p2_prefix.split(".", 1)[-1], {})
    else:
        chosen = max(p1p2.values(), key=len, default={})
    backends = [name for name, found in (("p1p2", "lwt_offset" in chosen or "lwt_absolute" in chosen),
                                          ("onecta", bool(onecta)),
                                          ("espaltherma_v2", "lwt_target" in esp)) if found]
    return {"backends": backends, "onecta": onecta, "p1p2": chosen, "espaltherma_v2": esp,
            "onecta_ratelimit": ratelimit, "offset_range_k": OFFSET_RANGE_K}


def _is_air_conditioner(ent: er.RegistryEntry) -> bool:
    """An Onecta air conditioner (dx models): fan_only / dry, which no Altherma zone has."""
    modes = (ent.capabilities or {}).get("hvac_modes") or ()
    return "fan_only" in modes or "dry" in modes


def _pick_onecta(cands: Mapping[str, list[er.RegistryEntry]]) -> dict[str, str]:
    """Resolve at most one physical Onecta device; never borrow missing roles."""
    candidates = [(role, ent) for role, ents in cands.items()
                  for ent in ents if not _is_air_conditioner(ent)]
    # A lone legacy entity can still be used without establishing an association
    # to another entity. None never links several entities to one device.
    if len(candidates) == 1:
        role, ent = candidates[0]
        return {role: ent.entity_id}
    anchor_roles = ("control_mode", "lwt_offset", "lwt_climate", "lwt_absolute", "lwt_offset_climate")
    anchors = {ent.device_id for role, ent in candidates if role in anchor_roles}
    devices = anchors or {ent.device_id for _, ent in candidates}
    if len(devices) != 1 or None in devices:
        return {}
    device = next(iter(devices))
    out: dict[str, str] = {}
    for role, ent in candidates:
        if ent.device_id == device:
            out.setdefault(role, ent.entity_id)  # two zones on one verified device: keep the first
    return out


def paired_esp_controls(hass: HomeAssistant, entry: Any) -> dict[str, str]:
    """Resolve ESP roles against the current telemetry device, never the first name match."""
    coordinator = getattr(entry, "runtime_data", None)
    sources = getattr(getattr(coordinator, "data", None), "source_entity_ids", None)
    if coordinator is None or not isinstance(sources, tuple) or not sources:
        return {}
    scope = installation_source_identity(hass, entry)
    if scope is None or any(installation_entity_identity(hass, eid, "mqtt") != scope for eid in sources):
        return {}
    registry = er.async_get(hass)
    live = tuple(eid for eid in sources if _state(hass, eid))
    if not live or not 0 <= time.time() - latest_source_report(hass.states, live) <= SOURCE_MAX_AGE_S:
        return {}
    # Count offline duplicates too. Availability alone cannot disambiguate zones.
    candidates: dict[str, list[str]] = {}
    for ent in er.async_entries_for_device(registry, scope[0]):
        if installation_entity_identity(hass, ent.entity_id, "mqtt") == scope:
            for domain, pattern, role in _ESP_ROLES:
                if ent.domain == domain and pattern.search(ent.entity_id):
                    candidates.setdefault(role, []).append(ent.entity_id)
    return {role: ids[0] for role, ids in candidates.items() if len(ids) == 1 and _state(hass, ids[0])}


def controls_cached(hass: HomeAssistant, entry: Any) -> dict[str, Any]:
    """Reuse a registry scan only while its effective entry binding is unchanged."""
    now = time.monotonic()
    data = {**dict(entry.data or {}), **dict(entry.options or {})}
    origin = installation_source_identity(hass, entry)
    esp = paired_esp_controls(hass, entry)
    binding: _ControlBinding = (data.get(CONF_P1P2_PREFIX), data.get(CONF_SOURCE_TYPE), data.get("model"),
                                origin, tuple(sorted(esp.items())))
    hit = _cache.get(entry.entry_id)
    prefix, source, model, _, _ = binding
    res = detect_controls(hass, prefix, scope=origin, scoped=True, allow_p1p2=source == SOURCE_TYPE_P1P2)
    res["espaltherma_v2"] = esp
    res["backends"] = [name for name in res["backends"] if name != "espaltherma_v2"]
    if "lwt_target" in esp:
        res["backends"].append("espaltherma_v2")
    if source == SOURCE_TYPE_P1P2 and "p1p2" in res["backends"]:
        res["backends"] = ["p1p2", *[b for b in res["backends"] if b != "p1p2"]]
    # The global first reported model is not evidence about the selected bridge.
    res["p1p2_writes"] = _p1p2_writes.support(model, family=family_for_model(model) if model else None)
    res["unit_control"] = unit_control(hass, {**res, "onecta": {}} if source == SOURCE_TYPE_P1P2 and res["p1p2"] else res)
    # Revalidate the scoped registry before reusing a published payload: an
    # entity can be reassigned to another device without changing its name.
    if hit is not None and hit[1] == binding and now - hit[0] < CONTROLS_TTL_S and hit[2] == res:
        return hit[2]
    _cache[entry.entry_id] = (now, binding, res)
    return res


def _state(hass: HomeAssistant, entity_id: str | None) -> str:
    st = hass.states.get(entity_id) if entity_id else None
    v = str(st.state).strip() if st is not None else ""
    return "" if v in ("unknown", "unavailable") else v


def _method_of(raw: str) -> str | None:
    """Onecta controlmode / P1/P2 RT-LWT select -> lwt / external_thermostat / room_thermostat."""
    v = raw.lower().replace(" ", "_")
    if not v:
        return None
    if v in ("lwt", "leaving_water_temperature") or v.startswith("leaving"):
        return "lwt"
    if "ext" in v:
        return "external_thermostat"
    return "room_thermostat" if "room" in v or v == "rt" else None


def _setpoint_of(raw: str) -> str | None:
    """Onecta setpointmode / P1/P2 WD-ABS select -> weather_dependent / fixed (for heating)."""
    v = raw.lower().replace(" ", "_")
    if v in ("wd", "weather_dependent", "weather_dependent_heating_fixed_cooling"):
        return "weather_dependent"
    if v in ("abs", "fixed", "weather_dependent_cooling_fixed_heating"):
        return "fixed"
    return None


def unit_control(hass: HomeAssistant, ctl: Mapping[str, Any]) -> dict[str, Any]:
    """#629: the unit's control method ([C-07]) and setpoint mode, and whether
    the comfort trim can work on it.

    The setpoints Onecta / the bridge expose decide first (Onecta warns its
    controlmode value can disagree with them); the reported mode settles the
    rest. ``trim``: ok / room_thermostat / fixed_setpoint / unknown."""
    for source in ("onecta", "p1p2"):
        roles = ctl.get(source) or {}
        if roles:
            break
    else:
        return {"source": None, "control_method": None, "setpoint_mode": None, "trim": "unknown"}
    has_offset = "lwt_offset" in roles or "lwt_offset_climate" in roles
    has_lwt = has_offset or "lwt_absolute" in roles or "lwt_climate" in roles
    reported = _method_of(_state(hass, roles.get("control_mode")))
    if source == "onecta" and "room_climate" in roles and not has_lwt:
        method: str | None = "room_thermostat"
    elif source == "onecta" and has_lwt and "room_climate" not in roles:
        method = "lwt" if reported != "external_thermostat" else reported
    else:
        method = reported
    setpoint = _setpoint_of(_state(hass, roles.get("setpoint_mode")))
    if has_offset:
        setpoint = "weather_dependent"
    elif setpoint is None and ("lwt_absolute" in roles or "lwt_climate" in roles):
        setpoint = "fixed"
    if method == "room_thermostat":
        trim = "room_thermostat"
    elif setpoint == "fixed" and not has_offset:
        trim = "fixed_setpoint"
    else:
        trim = "ok" if has_offset else "unknown"
    return {"source": source, "control_method": method, "setpoint_mode": setpoint, "trim": trim}


def _unit_model(hass: HomeAssistant) -> str:
    """The code the unit reports (catalog match first, else any raw code)."""
    from .engine.model_catalog import detected_unit_model
    code = detected_unit_model(hass)
    if code:
        return code
    for st in hass.states.async_all("sensor"):
        if st.entity_id.endswith("_unit_model") and st.state not in ("", "unknown", "unavailable"):
            return str(st.state)[:64]
    return ""


def p1p2_write_support(hass: HomeAssistant, model: str | None) -> dict[str, Any]:
    """Field settings and quiet mode through the P1/P2 bridge: accepted on
    this unit type? (the bridge never confirms a write, see engine/p1p2_writes)."""
    from .const import family_for_model
    return _p1p2_writes.support(model, _unit_model(hass), family_for_model(model) if model else None)


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def _on(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "on", "true", "yes", "active")


def live_flags(s: Any, c: Any) -> dict[str, Any]:
    """The live values the blueprint guards read (all None-safe)."""
    from .coordinator import _stooklijn_room
    attrs = getattr(s, "attrs", None) or {}
    temps = _stooklijn_room(attrs)
    hass = getattr(c, "hass", None)
    # Your own sensor missing for a moment (a restart) is no cold room: the unit's own value is
    # another place, and often a fixed 20.0. It switched heating back on at 22.2 °C (#1679).
    opts = getattr(c, "options", None) or {}
    # Options can already identify the chosen sensor while the runtime is starting.
    sensor = getattr(c, "indoor_temp_entity", None) or opts.get("indoor_temp_sensor")
    room = read_configured_temperature_c(hass, sensor) if sensor else temps.get("room_c")
    # the user's own room setpoint, else the controller's, else the reference (#613: one resolver)
    from .coordinator import resolve_room_setpoint
    setpoint, sp_src = resolve_room_setpoint(hass, opts, temps.get("room_setpoint_c"))
    hl = getattr(c, "_heat_loss", None) or {}
    turnover = _num(hl.get("turnover_c"))
    outdoor = temps.get("outdoor_c")
    running = getattr(s, "state", "") == "running"
    heating = running and getattr(s, "mode", "") == MODE_HEATING
    start = float(getattr(s, "cycle_start_ts", 0.0) or 0.0)
    run_min = round((time.time() - start) / 60.0, 1) if running and start > 0 else 0.0
    defrost = _on(attrs.get(ATTR_DEFROST_OPERATION))
    curve = str((getattr(s, "stooklijn_advies", None) or {}).get("state", "unknown"))
    tank = getattr(c, "dhw_tank", None)     # #642 PR 2: the planned hot-water boost, live
    boost = tank.boost_now(time.time(), attrs, defrost) if tank is not None else None
    one_off = getattr(tank, "one_off", None)
    # beta.2: move mode, the Onecta schedule's reheat moved (one run) and put back after
    held = (getattr(getattr(c, "control", None), "state", None) or {}).get("held") or {}
    move = tank.move_now(time.time(), attrs, defrost, held) if tank is not None else None
    solar = getattr(c, "solar_plan", None) or {}   # #641 PR 4: today's solar boost window, live
    config = getattr(hass, "config", None)
    units = getattr(config, "units", None)
    lang = str(getattr(config, "language", None) or "en")[:2]
    now = time.time()
    sboost = _solar_boost.decide(solar.get("plan"), now=now, defrost=defrost,
                                 size_factor=float(solar.get("size_factor") or 1.0),
                                 tz=dt_util.get_default_time_zone(), lang=lang)
    sboost["soc"] = solar.get("soc")
    # #643 PR 4: today's pre-heat / coast window, live; solar wins
    pshift = _price_shift.decide(getattr(c, "day_plan", None), now=now, defrost=defrost,
                                 solar_want=bool(sboost.get("want")), tz=dt_util.get_default_time_zone(), lang=lang)
    schedule = onecta_heating.live(c, now)
    block = None
    if schedule is not None:
        block = schedule.block(now)
        onecta_heating.protect(schedule, sboost, pshift)
    return {
        **({"heating_schedule": block} if block else {}),
        # cards may show the stand-in, native control waits for the chosen entity (#1679)
        **({"room_setpoint_lost": True} if opts.get("room_setpoint_entity") and sp_src != "entity" else {}),
        "outdoor_c": outdoor,
        "room_c": room,
        "temperature_unit": str(getattr(units, "temperature_unit", "°C")),
        "persistent_notices": persistent_warnings(resolve_language(opts, lang)),
        "room_setpoint_c": setpoint,
        # #634: entity / controller / profile: the trim follows only a setpoint someone chose
        "room_setpoint_source": sp_src,
        "lw_setpoint_c": temps.get("lw_setpoint_c"),
        "turnover_c": turnover,
        "above_turnover": None if turnover is None or outdoor is None else outdoor > turnover,
        "running": running,
        "mode": str(getattr(s, "mode", "unknown")),
        "heating": heating,
        "defrost": defrost,
        "run_min": run_min,
        "safe_to_adjust": heating and not defrost and run_min >= SAFE_RUN_MIN
        and not getattr(s, "retained_individual", False)
        and (block is None or block["block"] == "comfort"),
        "curve_advice": curve,
        # "unknown" = not computed yet (just after a restart), not learning
        "curve_learning": curve == "no_data",
        "notify_configured": "." in str(opts.get("notify_service") or ""),
        "dhw_boost": boost,
        "dhw_one_off": one_off.signal(time.time()) if one_off is not None else None,
        "dhw_move": move,
        "solar_boost": sboost,
        "price_shift": pshift,
        # #596 PR 3: the forecast stays above the turnover over the floor's window
        # (aligned to the local outdoor sensor, like the turnover it is compared with)
        **_lwt_trim.mild_ahead(_aligned_weather(c), time.time(), turnover,
                               opts.get(CONF_HEATING_SYSTEM), opts.get(CONF_SCREED_CM)),
    }


def split_schedule_write(live: dict[str, Any]) -> dict[str, Any] | None:
    """beta.2: the Daikin schedules to write (moved, original) leave the
    recorded ``automation`` attribute for the unrecorded
    ``dhw_schedule_write``; ``automation.dhw_move`` keeps the summary."""
    mv = live.get("dhw_move")
    if not isinstance(mv, dict):
        return None
    full = mv.get("move") or None                       # with the original to keep for the restore
    write = {"schedules": mv.get("schedules"), "restore": mv.get("restore"), "move": full}
    move = {k: v for k, v in (full or {}).items() if k != "schedules"}
    live["dhw_move"] = {**{k: v for k, v in mv.items() if k not in ("schedules", "restore")},
                        "move": move or None, "has_schedules": mv.get("schedules") is not None,
                        "has_restore": mv.get("restore") is not None}
    return write


def season_of(c: Any) -> dict[str, Any]:
    """#646 §8: heating / summer / cooling, from the complete days' outdoor
    means, the learned turnover, the live mode and the Onecta climates."""
    dd = getattr(c, "_degree_day_summary", None)
    prev = dd.get("prev_means") if isinstance(dd, Mapping) else None
    n, total = _num(getattr(c, "_outdoor_s", None)), _num(getattr(c, "_outdoor_sum", None))
    today = total / n if n and total is not None else None
    hl = getattr(c, "_heat_loss", None)
    hass, entry = getattr(c, "hass", None), getattr(c, "entry", None)
    hvac: list[str] = []
    if hass is not None and entry is not None:
        ctl = controls_cached(hass, entry).get("onecta") or {}
        hvac = [_state(hass, ctl.get(r)) for r in ("room_climate", "lwt_climate", "lwt_offset_climate")]
    return _season.classify(prev if isinstance(prev, Mapping) else None, today,
                            hl.get("turnover_c") if isinstance(hl, Mapping) else None,
                            getattr(getattr(c, "data", None), "mode", None), hvac)


def _aligned_weather(c: Any) -> dict[str, Any] | None:
    fn = getattr(c, "_weather_aligned", None)
    if callable(fn):
        res: dict[str, Any] = fn(time.time())
        return res
    w: dict[str, Any] | None = getattr(c, "_weather", None)
    return w


def automation_attrs(s: Any, c: Any) -> dict[str, Any]:
    """Attributes of the cycle_state sensor for the blueprints."""
    entry = getattr(c, "entry", None)
    hass = getattr(c, "hass", None)
    if entry is None or hass is None:
        return {}
    try:
        from .control import tracker_of, discover_instances
        from .native_retirement import registered
        tracker = tracker_of(c)
        live = live_flags(s, c)
        # #574: instances that may not write now (another blueprint has control)
        live["blocked"] = sorted(set(tracker.blocked()).union(
            name for name in discover_instances(hass) if registered(hass, name))) if tracker is not None else []
        live["season"] = season_of(c)       # #646 §8
        write = split_schedule_write(live)
        return {"entity_map": entity_map(hass, entry.entry_id),
                "controls": controls_cached(hass, entry),
                "automation": live, "dhw_schedule_write": write}
    except (AttributeError, KeyError, TypeError, ValueError):
        _LOGGER.debug("blueprint attributes unavailable", exc_info=True)
        return {}


# ---------- daikin_cycle_ml.notify ----------

SCHEMA_NOTIFY = vol.Schema({
    vol.Required(ATTR_MESSAGE): vol.All(cv.string, vol.Length(min=1, max=4000)),
    vol.Optional(ATTR_TITLE): vol.All(cv.string, vol.Length(max=200)),
    vol.Optional(ATTR_ENTRY_ID): cv.string,
    vol.Optional("automation"): vol.Any("", cv.entity_id),
    vol.Optional("category"): vol.All(cv.string, vol.Length(max=80)),
    vol.Optional("localize_blueprint"): cv.boolean,
    vol.Optional("notice_readings"): dict,
    vol.Optional(ATTR_QUIET, default=True): cv.boolean,
    vol.Optional(ATTR_PERSISTENT): cv.boolean,
})


def _quiet_now(opts: dict[str, Any], now: float, *, zone: tzinfo | None = None) -> bool:
    from .engine.notification_engine import (
        DEFAULT_QUIET_END,
        DEFAULT_QUIET_START,
        _in_quiet_hours,
        _parse_hhmm,
    )
    if not bool(opts.get("quiet_hours_enabled", False)):
        return False
    return _in_quiet_hours(now, _parse_hhmm(opts.get("quiet_hours_start"), DEFAULT_QUIET_START),
                           _parse_hhmm(opts.get("quiet_hours_end"), DEFAULT_QUIET_END), zone=zone)


def _slug(text: str) -> str:
    """Readable prefix for persistent notification identifiers."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "message"


async def async_notify(hass: HomeAssistant, coord: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Send like the integration's own alerts; returns what was done."""
    opts = dict(getattr(coord, "options", None) or {})
    title = str(data.get(ATTR_TITLE) or "").strip()
    message = str(data[ATTR_MESSAGE])
    language = resolve_language(opts, getattr(hass.config, "language", None))
    fields = data.get("notice_readings")
    if fields:
        owner = hass.states.get(str(data.get("automation") or ""))
        if owner is not None and (name := owner.attributes.get("friendly_name")):
            data = {**data, "notice_readings": {**fields, "owner": name}}
    title, message = localized_notice(data, language, title, message, zone=ha_timezone(hass))
    if data.get(ATTR_QUIET, True) and _quiet_now(opts, time.time(), zone=ha_timezone(hass)):
        return {"sent": False, "persistent": False, "reason": "quiet_hours"}
    svc = str(opts.get("notify_service") or "")
    sent = False
    if "." in svc:
        sent = bool(await coord._dispatch_notify(svc, message, context="blueprint", title=title))
    persistent = data.get(ATTR_PERSISTENT)
    if persistent is None:
        persistent = not sent and bool(opts.get("persistent_enabled", True))
    if persistent:
        entry = data.get(ATTR_ENTRY_ID) or getattr(getattr(coord, "entry", None), "entry_id", "")
        automation = data.get("automation", "")
        category = data.get("category") or title
        card_id = f"{DOMAIN}_blueprint_{_slug(category)}"
        if entry or automation or data.get("category"):
            # Separate scopes without exposing raw entry or entity IDs.
            digest = hashlib.sha256(repr((entry, automation, category)).encode()).hexdigest()[:20]
            card_id += f"_{digest}"
        await hass.services.async_call(
            "persistent_notification", "create",
            {"title": title or "Daikin Cycle ML", "message": message,
             "notification_id": card_id},
            blocking=False)
    return {"sent": sent, "target": svc or None, "persistent": bool(persistent),
            "reason": None if sent or persistent else "no_target"}


async def _handle_notify(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    from .services import _resolve_optional_coordinator
    coord = _resolve_optional_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
    return await async_notify(hass, coord, dict(call.data))


def async_register_blueprint_services(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, SERVICE_NOTIFY, partial(admin_if_user, hass, _handle_notify),
                                 schema=SCHEMA_NOTIFY, supports_response=SupportsResponse.OPTIONAL)
