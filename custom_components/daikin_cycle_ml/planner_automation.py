"""Read-only Planner automation details and preflight for a native HA draft (#1006)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

import voluptuous as vol

from homeassistant.components.websocket_api import async_register_command
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, require_admin, websocket_command
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, async_validate_config_item
from homeassistant.components.automation.helpers import async_get_blueprints
from homeassistant.components.blueprint.errors import BlueprintException
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.util.yaml import dump, load_yaml_dict

from .blueprint_support import paired_esp_controls
from .const import CONF_P1P2_MAP, CONF_P1P2_PREFIX, CONF_SOURCE_TYPE, DOMAIN, SOURCE_TYPE_P1P2
from .engine import blueprint_tuning as bt
from .engine.native_trim_preferences import TRIM_PATH, PreviewBlock
from .loaded_blueprint import original_inputs
from .native_trim_discovery import InstalledTrim, async_discover_trim
from .native_trim_notice import async_snapshot_notice
from .native_trim_shadow import async_shadow_status

COMMAND = f"{DOMAIN}/planner_automation"
AUTOMATION_OVERVIEW = "/config/automation"
BLUEPRINT_OVERVIEW = "/config/blueprint/dashboard"
# Hash the full HA-parsed YAML (including actions and selector/default values),
# ignoring only source_url, which HA rewrites during import. Each allowed
# source URL is checked independently. Update these when shipping new files.
DRAFT_DIGESTS = {
    "cheap_hours_preheat": "c84fc1f22a5f257f9d77bce552944e28648861e513856d5b51b087f0f0698b0a",
    "smart_hot_water": "3fe0584ceb60f6b3746639e420ec4017f032a6a7e3ffcb884f0a341fa99d0f01",
    "solar_boost": "1c4da26d4b6264326490d5037cd6a73554ea12ba72153105355dd028fc0d2a1c",
}
_DHW_ROLES = (
    ("switch", "p1p2", "dhw_boost", "switch"),
    ("target", "espaltherma_v2", "dhw_target", "number"),
    ("switch", "espaltherma_v2", "dhw_boost", "switch"),
)
_SPACE_ROLES = (
    ("offset", "p1p2", "lwt_offset", "number"),
    ("offset", "onecta", "lwt_offset", "number"),
    ("room", "onecta", "room_climate", "climate"),
)
_TARGET_ROLES = {
    "cheap_hours_preheat": _SPACE_ROLES,
    "smart_hot_water": _DHW_ROLES,
    "solar_boost": _DHW_ROLES + _SPACE_ROLES,
}
_PUBLIC_INPUTS = frozenset({
    "dcm_sensor", "run_mode", "method", "control_entity", "strategy",
    "climate_entity", "switch_entity", "offset_entity", "esp_target_entity",
    "room_sensor", "house_settings", "backend", "control_mode",
    "notify_changes", "room_up_k", "room_down_k", "min_room_c", "max_room_c",
    "offset_up_k", "offset_down_k", "boost_k", "battery_min_soc",
}) | frozenset(key for keys in bt.INPUTS.values() for key in keys)
_MODES = ("advise", "ask", "act")


class PlannerAutomationError(Exception):
    """The requested row or the proposed binding cannot be verified."""


def _map(raw: Any) -> Mapping[str, Any]:
    return raw if isinstance(raw, Mapping) else {}


def _cycle_states(hass: HomeAssistant) -> dict[str, State]:
    registry = er.async_get(hass)
    out = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_cycle_state")
        state = hass.states.get(entity_id) if entity_id else None
        if (state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                and state.attributes.get("configured_entry_id") == entry.entry_id
                and {"entity_map", "automation"} <= state.attributes.keys()):
            out[entry.entry_id] = state
    return out


def _entities(hass: HomeAssistant) -> list[Any]:
    return list(getattr(hass.data.get("automation"), "entities", ()) or ())


def _use(entity: Any) -> tuple[str, Mapping[str, Any]] | None:
    path = getattr(entity, "referenced_blueprint", None)
    if not isinstance(path, str):
        return None
    inputs = original_inputs(entity, path)
    return (path, inputs) if inputs is not None else None


def _sources(bp: str) -> tuple[str, ...]:
    return tuple(url.format(ref=bt.BLUEPRINT_REF, domain="automation", bp=bp)
                 for url in (bt.RAW_URL, bt.SOURCE_URL))


def _editor_url(hass: HomeAssistant, entity: Any, state: State | None) -> str | None:
    uid = getattr(entity, "unique_id", None)
    if (not isinstance(uid, str) or re.fullmatch(r"[a-zA-Z0-9_-]+", uid) is None
            or state is None or state.attributes.get("id") != uid):
        return None
    registry = er.async_get(hass)
    if registry.async_get_entity_id("automation", "automation", uid) != entity.entity_id:
        return None
    return f"{AUTOMATION_OVERVIEW}/edit/{quote(uid, safe='')}"


def _public_inputs(inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in inputs.items()
            if key in _PUBLIC_INPUTS
            and (isinstance(value, (str, bool, int))
                 or isinstance(value, float) and math.isfinite(value))}


def _existing(
    hass: HomeAssistant, all_cycles: Mapping[str, State], cycle: State, automation: str,
) -> dict[str, Any]:
    matches = [entity for entity in _entities(hass) if getattr(entity, "entity_id", None) == automation]
    if len(matches) != 1 or (use := _use(matches[0])) is None:
        raise PlannerAutomationError("No matching blueprint automation can be verified.")
    entity = matches[0]
    path, inputs = use
    bp = Path(path).stem
    if bt.BLUEPRINT_DOMAIN.get(bp) != "automation":
        raise PlannerAutomationError("This is not a Planner blueprint automation.")
    source = inputs.get("dcm_sensor")
    if source != cycle.entity_id:
        # The installed template falls back to the first cycle-state-like
        # sensor. Prove that this is really the sole candidate, not an alias.
        candidates = [s.entity_id for s in hass.states.async_all("sensor")
                      if {"entity_map", "automation"} <= s.attributes.keys()]
        if source not in ("", None) or len(all_cycles) != 1 or candidates != [cycle.entity_id]:
            raise PlannerAutomationError("This automation is not bound to the selected heat pump.")
    state = hass.states.get(automation)
    mode = inputs.get("run_mode")
    return {"kind": "existing", "automation": automation, "blueprint": bp,
            "enabled": None if state is None or state.state not in ("on", "off") else state.state == "on",
            "mode": mode if mode in _MODES else None, "provenance": "read_only",
            "inputs": _public_inputs(inputs), "editor_url": _editor_url(hass, entity, state)}


def _loaded_trim(
    hass: HomeAssistant, others: frozenset[str],
) -> tuple[str, dict[str, Any]] | PreviewBlock:
    """Take a copy so a reload or a second writer during disk I/O is visible."""
    matches = []
    for entity in _entities(hass):
        path = getattr(entity, "referenced_blueprint", None)
        if not isinstance(path, str) or Path(path).stem != Path(TRIM_PATH).stem:
            continue
        use = _use(entity)
        if use is None or path != TRIM_PATH:
            return PreviewBlock.SOURCE
        owner = use[1].get("dcm_sensor")
        if not isinstance(owner, str) or owner not in others:
            matches.append((entity.entity_id, use[1]))
    if len(matches) != 1:
        return PreviewBlock.CONFLICT
    return matches[0][0], dict(matches[0][1])


async def async_trim_inventory(
    hass: HomeAssistant, cycles: Mapping[str, State], cycle: State, automation: str | None,
) -> InstalledTrim | PreviewBlock:
    """Share the exact loaded/saved agreement check with the private options flow."""
    others = frozenset(s.entity_id for s in cycles.values() if s.entity_id != cycle.entity_id)
    if len(cycles) != len(hass.config_entries.async_entries(DOMAIN)):
        return PreviewBlock.IDENTITY
    candidate = _loaded_trim(hass, others)
    if isinstance(candidate, PreviewBlock):
        return candidate
    selected, inputs = candidate
    if automation is not None and automation != selected:
        return PreviewBlock.CONFLICT
    result = await async_discover_trim(hass, selected, cycle.entity_id, others, inputs)
    if _loaded_trim(hass, others) != candidate:
        return PreviewBlock.CONFLICT
    return result


async def _trim_status(
    hass: HomeAssistant, cycles: Mapping[str, State], cycle: State, automation: str | None,
    *, capture: ConfigEntry | None = None,
) -> dict[str, Any]:
    """Admin-only status. Do not expose configuration, unique IDs or file paths."""
    result = await async_trim_inventory(hass, cycles, cycle, automation)
    if isinstance(result, PreviewBlock):
        return {"reason": result.value}
    inventory = result.inventory
    extra = {}
    entry = hass.config_entries.async_get_entry(cycle.attributes["configured_entry_id"])
    if entry is not None and entry.data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_P1P2:
        fresh = _cycle_states(hass)
        if ({k: s.entity_id for k, s in fresh.items()} != {k: s.entity_id for k, s in cycles.items()}
                or fresh.get(entry.entry_id) is not cycle or (capture is not None and capture is not entry)):
            return {"reason": PreviewBlock.IDENTITY.value}
        # Inventory performs file I/O. Stop or unload may begin after the
        # watcher started but before a SQLite worker is submitted.
        if capture is not None and (hass.state is not CoreState.running or entry.state is not ConfigEntryState.LOADED):
            return {"reason": PreviewBlock.IDENTITY.value}
        extra["snapshot"] = await async_shadow_status(hass, entry, cycle, result, save=capture is entry)
    return {**extra, "reason": "binding_pending", "version": inventory.version,
            "explicit": sum(pref.explicit for pref in inventory.preferences),
            "total": len(inventory.preferences),
            "requested": inventory.requested_mode.value if inventory.requested_mode else None}


def _trim_wake_entities(hass: HomeAssistant, entry: ConfigEntry) -> set[str]:
    """Bound connection hints to this entry; none of them prove ownership."""
    mapping = _map(entry.data.get(CONF_P1P2_MAP))
    cycle = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_cycle_state")
    entities = {entity for entity in (cycle, mapping.get("lw_setpoint"), mapping.get("room_temp"))
                if isinstance(entity, str) and entity.startswith("sensor.")}
    prefix = entry.data.get(CONF_P1P2_PREFIX)
    if isinstance(prefix, str):
        prefix = prefix.split(".", 1)[-1]
        entities.update((f"climate.{prefix}lwt_deviation_heating", f"number.{prefix}bridge_write_budget"))
    return entities


def async_watch_trim(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Capture once at startup, reload or when an exact source becomes available."""
    if entry.data.get(CONF_SOURCE_TYPE) != SOURCE_TYPE_P1P2:
        return
    pending: asyncio.Task[None] | None = None
    state_unsub: Callable[[], None] | None = None
    rerun = False
    stopped = False
    retry_cycle: str | None = None
    retry_after = 0.0

    @callback
    def detach_state_watch() -> None:
        nonlocal state_unsub
        if state_unsub is not None:
            state_unsub()
            state_unsub = None

    async def scan() -> None:
        nonlocal rerun, retry_cycle, retry_after
        while (rerun and not stopped and hass.state is CoreState.running
               and entry.state is ConfigEntryState.LOADED):
            rerun = False
            retry_cycle = None
            try:
                cycles = _cycle_states(hass)
                if (cycle := cycles.get(entry.entry_id)) is not None:
                    result = await _trim_status(hass, cycles, cycle, None, capture=entry)
                    if not stopped and hass.state is CoreState.running and entry.state is ConfigEntryState.LOADED:
                        await async_snapshot_notice(hass, entry.entry_id, result.get("snapshot", ""))
                    if result.get("snapshot") == "saved":
                        detach_state_watch()
                        return
                    # Inventory can yield while an ordinary report replaces
                    # the cycle. Never save that old snapshot: re-read once,
                    # then wait for a later real report rather than spinning.
                    if (result.get("reason") == PreviewBlock.IDENTITY.value and not stopped
                            and hass.state is CoreState.running and entry.state is ConfigEntryState.LOADED):
                        latest = _cycle_states(hass).get(entry.entry_id)
                        if latest is not None and latest.entity_id == cycle.entity_id and latest is not cycle:
                            retry_cycle = latest.entity_id
                            now = time.monotonic()
                            if now >= retry_after:
                                retry_after = now + 30.0
                                rerun = True
            except Exception:
                # Keep HA running and do not log automation contents or paths.
                logging.getLogger(__name__).warning("Comfort Trim settings capture deferred")

    @callback
    def schedule(_: HomeAssistant | Event[Any]) -> None:
        nonlocal pending, rerun
        if stopped or hass.state is not CoreState.running or entry.state is not ConfigEntryState.LOADED:
            return
        rerun = True
        if pending is None or pending.done():
            pending = entry.async_create_background_task(hass, scan(), "Comfort Trim inventory")

    @callback
    def source_available(event: Event[EventStateChangedData]) -> None:
        nonlocal retry_cycle, retry_after
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if old is None or old.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            schedule(event)
        elif retry_cycle == new.entity_id:
            now = time.monotonic()
            if now >= retry_after:
                retry_cycle = None
                retry_after = now + 30.0
                schedule(event)

    @callback
    def entry_loaded() -> None:
        if entry.state is ConfigEntryState.LOADED:
            schedule(hass)

    @callback
    def stop() -> None:
        nonlocal stopped
        stopped = True
        detach_state_watch()
        # The entry cancels and drains its outstanding background task.

    state_unsub = async_track_state_change_event(hass, _trim_wake_entities(hass, entry), source_available)
    entry.async_on_unload(entry.async_on_state_change(entry_loaded))
    entry.async_on_unload(async_at_started(hass, schedule))
    entry.async_on_unload(hass.bus.async_listen(EVENT_AUTOMATION_RELOADED, schedule))
    entry.async_on_unload(stop)


def _target(
    hass: HomeAssistant, all_cycles: Mapping[str, State], cycle: State, bp: str,
) -> tuple[str, str] | None:
    # An offline entry could also control a candidate. Don't guess its owner.
    if len(all_cycles) != len(hass.config_entries.async_entries(DOMAIN)):
        return None
    registry = er.async_get(hass)
    controls = _map(cycle.attributes.get("controls"))
    options = set()
    for method, backend, role, domain in _TARGET_ROLES[bp]:
        target = _map(controls.get(backend)).get(role)
        if not isinstance(target, str) or not target.startswith(domain + "."):
            continue
        if backend == "espaltherma_v2":
            entry = hass.config_entries.async_get_entry(cycle.attributes["configured_entry_id"])
            if paired_esp_controls(hass, entry).get(role) != target:
                return None
        row = registry.async_get(target)
        live = hass.states.get(target)
        platform = "daikin_onecta" if backend == "onecta" else "mqtt"
        if row is None or row.platform != platform or row.disabled_by is not None or live is None:
            continue
        if live.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            continue
        if any(other.entity_id != cycle.entity_id and any(
            target in _map(_map(other.attributes.get("controls")).get(key)).values()
            for key in ("p1p2", "onecta", "espaltherma_v2")) for other in all_cycles.values()):
            continue
        options.add((method, target))
    return next(iter(options)) if len(options) == 1 else None


def _duplicate(hass: HomeAssistant, all_cycles: Mapping[str, State], cycle: State, bp: str) -> bool:
    other_sensors = {item.entity_id for item in all_cycles.values() if item.entity_id != cycle.entity_id}
    for entity in _entities(hass):
        path = getattr(entity, "referenced_blueprint", None)
        if isinstance(path, str) and Path(path).stem == bp:
            use = _use(entity)
            source = use[1].get("dcm_sensor") if use is not None else None
            if not isinstance(source, str) or source not in other_sensors:
                return True
    return False


def _digest(data: Mapping[str, Any]) -> str:
    top = dict(data)
    top["blueprint"] = {key: value for key, value in _map(top.get("blueprint")).items()
                        if key != "source_url"}
    return hashlib.sha256(dump(top).encode()).hexdigest()


def _installed_path(directory: Path, bp: str) -> tuple[str, str]:
    # Private HA snapshots, not a network request. Reject ambiguous names,
    # YAML modifications, copied source metadata, symlinks, and oversized files.
    files = list(directory.glob(f"**/{bp}.yaml"))
    if len(files) != 1:
        raise PlannerAutomationError("Import one official copy of this blueprint in Home Assistant first.")
    path = files[0]
    if not path.resolve().is_relative_to(directory.resolve()) or path.is_symlink() or path.stat().st_size > 120_000:
        raise PlannerAutomationError("The installed blueprint could not be verified.")
    data = load_yaml_dict(path)
    if (_map(data.get("blueprint")).get("source_url") not in _sources(bp)
            or _digest(data) != DRAFT_DIGESTS[bp]):
        raise PlannerAutomationError("The installed blueprint does not match the shipped beta version.")
    return path.relative_to(directory).as_posix(), _digest(AUTOMATION_BLUEPRINT_SCHEMA(data))


async def _draft(hass: HomeAssistant, entry_id: str, cycle: State, bp: str) -> dict[str, Any]:
    if bp not in DRAFT_DIGESTS:
        raise PlannerAutomationError("Create this automation in the Home Assistant blueprint editor.")
    cycles = _cycle_states(hass)
    if _duplicate(hass, cycles, cycle, bp):
        raise PlannerAutomationError("An existing or unbound automation already uses this blueprint.")
    if (target := _target(hass, cycles, cycle, bp)) is None:
        raise PlannerAutomationError("No unique compatible control is verified for this heat pump.")
    method, entity = target
    try:
        manager = async_get_blueprints(hass)
        path, digest = await hass.async_add_executor_job(_installed_path, manager.blueprint_folder, bp)
        loaded = await manager.async_get_blueprint(path)
        # Refuse a stale HA in-memory copy; don't reset/reload other automations.
        if (loaded.metadata.get("source_url") not in _sources(bp)
                or _digest(loaded.data) != digest):
            raise PlannerAutomationError("Home Assistant loaded a different copy of the blueprint.")
        inputs = {"dcm_sensor": cycle.entity_id, "run_mode": "advise",
                  "method": method, "control_entity": entity}
        if bp == "smart_hot_water":
            inputs["strategy"] = "extra"
        config = {"alias": loaded.name, "initial_state": False,
                  "use_blueprint": {"path": path, "input": inputs}}
        await async_validate_config_item(hass, "planner_draft", config)
        if await hass.async_add_executor_job(_installed_path, manager.blueprint_folder, bp) != (path, digest):
            raise PlannerAutomationError("The installed blueprint changed. Review it in Home Assistant.")
    except (OSError, ValueError, HomeAssistantError, vol.Invalid, BlueprintException) as err:
        raise PlannerAutomationError("Home Assistant could not verify the installed blueprint draft.") from err
    fresh = _cycle_states(hass)
    current = fresh.get(entry_id)
    if (current is None or current.entity_id != cycle.entity_id
            or _target(hass, fresh, current, bp) != target or _duplicate(hass, fresh, current, bp)):
        raise PlannerAutomationError("Automation or control settings changed. Refresh the Planner and try again.")
    # Native HA config POST has no create-if-absent/CAS. Never POST this
    # preview or enable an automation. HA's editor is a separate user action.
    return {"kind": "draft", "blueprint": bp, "target": entity,
            "editor_url": BLUEPRINT_OVERVIEW, "draft": config}


@websocket_command({
    vol.Required("type"): COMMAND,
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Required("sensor"): cv.entity_id,
    vol.Exclusive("automation", "selection"): cv.entity_id,
    vol.Exclusive("blueprint", "selection"): vol.In(tuple(bt.BLUEPRINT_VERSIONS)),
})
@require_admin
@async_response
async def _command(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any],
) -> None:
    entry_id = msg["entry_id"]
    cycles = _cycle_states(hass)
    cycle = cycles.get(entry_id)
    try:
        if cycle is None or cycle.entity_id != msg["sensor"]:
            raise PlannerAutomationError("The Planner could not verify the selected heat pump.")
        if "automation" in msg:
            automation = msg["automation"]
            result = _existing(hass, cycles, cycle, automation)
            if result["blueprint"] == Path(TRIM_PATH).stem:
                status = await _trim_status(hass, cycles, cycle, automation)
                fresh = _cycle_states(hass)
                if ({k: s.entity_id for k, s in fresh.items()} != {k: s.entity_id for k, s in cycles.items()}
                        or _existing(hass, fresh, fresh[entry_id], automation) != result):
                    raise PlannerAutomationError("Automation or installation changed. Refresh the Planner.")
                result["trim_preview"] = {"effective": "off", **status}
        elif "blueprint" in msg:
            result = await _draft(hass, entry_id, cycle, msg["blueprint"])
        else:
            raise PlannerAutomationError("Choose a blueprint or an automation.")
    except PlannerAutomationError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
    else:
        connection.send_result(msg["id"], result)


def async_register_planner_automation(hass: HomeAssistant) -> None:
    """Register the administrator-only Planner and native backend commands."""
    from .dhw_follow import tank_follow
    from .dhw_target_set import tank_target
    from .dhw_once import hot_water_once
    from .dhw_week import hot_water_week
    from .native_commission import commission
    from .native_device import device
    from .native_pairing import pairing
    async_register_command(hass, device)
    async_register_command(hass, pairing)
    async_register_command(hass, _command)
    async_register_command(hass, commission)
    async_register_command(hass, tank_target)
    async_register_command(hass, tank_follow)
    async_register_command(hass, hot_water_week)
    async_register_command(hass, hot_water_once)
