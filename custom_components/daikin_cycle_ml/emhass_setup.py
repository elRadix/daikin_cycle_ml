"""Entry-local EMHASS setup. Never send credentials during discovery."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, cast
from uuid import uuid4

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector as sel
from homeassistant.helpers.storage import Store

from . import emhass_bridge as api
from . import emhass_loop as loop
from . import emhass_shared as shared
from . import emhass_validation as check
from .conditional_fields import conditional_field
from .const import DOMAIN
from .emhass_history import history_store
from .engine.emhass_plan_packet import _utc_epoch, plan_slots, supported

LINK = "emhass_link"
PLANNERS = ("dcm", "emhass", "custom")
OWN = {"field": "planner", "value": "custom"}
CHOICES = ("mode", "legacy_index", "profile", "dhw", "nco", "follow_room", "fewer_starts", "use_inputs", "closed_loop", "proactive", "execute_dhw", "power")
BLOCKED = ("daikin_cycle_ml", "integration", "utility_meter", "template")


def store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.emhass_{entry_id}", private=True)


async def settings(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any] | None:
    marker = entry.options.get(LINK)
    if marker is None:
        return cast(dict[str, Any] | None, hass.data.get(api.KEY, {}).get(entry.entry_id))
    cfg = await store(hass, entry.entry_id).async_load()
    if cfg and marker == cfg.get("revision"):
        return cfg
    return None


def origins(hass: HomeAssistant) -> list[str]:
    """Inspect only HA-discovered metadata. Never probe arbitrary LAN hosts."""
    devices: Any = dr.async_get(hass).devices
    # HA 2026.9 iterates entries directly. Older registries iterate IDs.
    found_devices = [
        device
        for device in (devices.values() if isinstance(devices, Mapping) else devices)
        if "emhass" in f"{device.name} {device.model} {device.manufacturer}".lower()
    ]
    candidates = [device.configuration_url for device in found_devices]
    # The Supervisor gives each app its ID as host name, with "-" for "_".
    candidates.extend(
        f"http://{key[1].replace('_', '-')}:5000"
        for device in found_devices for key in device.identifiers if key[0] == "hassio"
    )
    candidates.extend(
        entry.data.get("url") for entry in hass.config_entries.async_entries("emhass")
    )
    found = set()
    for value in candidates:
        try:
            if isinstance(value, str):
                found.add(api._origin(value))
        except (ValueError, vol.Invalid):
            continue
    return sorted(found)


def meters(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Eligible physical counters, with a known heat-pump meter first."""
    registry = er.async_get(hass)
    setup = getattr(getattr(entry, "runtime_data", None), "energy_setup", None) or {}
    preferred = (setup.get("lines", {}).get("heat_pump_meter") or {}).get("entity")
    result = {}
    for state in hass.states.async_all("sensor"):
        row = registry.async_get(state.entity_id)
        if (
            row
            and not row.disabled
            and row.platform not in BLOCKED
            and row.unique_id
            and state.attributes.get("device_class") == "energy"
            and state.attributes.get("state_class") == "total_increasing"
            and state.attributes.get("unit_of_measurement") in ("Wh", "kWh")
        ):
            result[state.entity_id] = row.unique_id
    return dict(sorted(result.items(), key=lambda item: (item[0] != preferred, item[0])))


def form(hass: HomeAssistant, entry: ConfigEntry, current: dict[str, Any]) -> vol.Schema:
    urls = origins(hass)
    choices = list(meters(hass, entry))
    meter = current.get("meter", choices[0] if len(choices) == 1 else vol.UNDEFINED)
    url = current.get("origin", urls[0] if len(urls) == 1 else vol.UNDEFINED)
    entity = sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor"))
    return vol.Schema(
        {
            vol.Required("origin", default=url): sel.SelectSelector(
                sel.SelectSelectorConfig(
                    options=urls, custom_value=True, mode=sel.SelectSelectorMode.DROPDOWN
                )
            ),
            vol.Required("token"): sel.TextSelector(
                sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)
            ),
            vol.Required("meter", default=meter): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor", include_entities=choices)
            ),
            vol.Required("dedicated_meter_confirmed", default=False): bool,
            vol.Optional("heating_only_meter", default=current.get("heating_only_meter", False)): bool,
            vol.Required("load_index", default=current.get("load_index", 0)): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=1023)
            ),
            vol.Required("step_seconds", default=str(current.get("step_seconds", 1800))): vol.In(
                {
                    "300": "5 min",
                    "600": "10 min",
                    "900": "15 min",
                    "1800": "30 min",
                    "3600": "60 min",
                }
            ),
            vol.Optional("sync", default=False): bool,
            vol.Optional("isolated_optimizer", default=False): bool,
            vol.Optional("baseline", default=current.get("baseline", vol.UNDEFINED)): entity,
            vol.Optional("witness", default=current.get("witness", vol.UNDEFINED)): entity,
        }
    )


async def test_connection(
    hass: HomeAssistant, entry: ConfigEntry, data: dict[str, Any], *, adding: bool = False
) -> dict[str, Any]:
    """Validate mapping, test GET only and return a pending connection."""
    cfg = dict(data, revision=uuid4().hex, step_seconds=int(data["step_seconds"]))
    cfg["counter_id"] = meters(hass, entry)[data["meter"]]
    cfg = dict(api.CONNECTION(cfg))
    async with asyncio.timeout(12):
        run = await api.request(hass, cfg, api.RUN)
        packet = await api.request(hass, cfg, api.PLAN)
    if (
        not supported(run, packet)
        or run.get("status") not in ("ok", "no-run", "infeasible", "error")
        or packet.get("status") not in ("ok", "no-run")
    ):
        raise ValueError("unexpected optimizer")
    if packet.get("status") == "ok" and not adding:
        slots = plan_slots(packet, load_index=cfg["load_index"], step_seconds=cfg["step_seconds"])
        if len(slots) < 2:
            raise ValueError("not enough slots to verify the configured time grid")
    return cfg


async def save(
    hass: HomeAssistant, entry: ConfigEntry, cfg: dict[str, Any] | None
) -> dict[str, Any]:
    options = dict(entry.options)
    options.pop(shared.GUARD, None)
    options.pop(loop.LOOP, None)
    options.pop(loop.DHW, None)
    options.pop(loop.ROOM, None)
    vault = store(hass, entry.entry_id)
    if cfg is None:
        coordinator: Any = getattr(entry, "runtime_data", None)
        bridge = getattr(coordinator, "emhass_active_bridge", None)
        if bridge is not None:
            bridge.closed = True
            coordinator.emhass_report = None
            await bridge.history.retire()
        await vault.async_remove()
        await check.revoke(hass,entry.entry_id)
        await history_store(hass, entry.entry_id).async_remove()
        return {**options, LINK: "disabled"}
    if meters(hass, entry).get(cfg["meter"]) != cfg["counter_id"]:
        raise ValueError("meter changed during setup")
    if "shared" in cfg:
        await unchanged(hass, cfg)
        if cfg["shared"]["nco"]:
            options[shared.GUARD] = cfg["revision"]
            if cfg["shared"]["mapping"].get("execute_dhw"):
                options[loop.DHW] = cfg["revision"]
            if cfg["shared"]["mapping"].get("follow_room"):
                options[loop.ROOM] = cfg["revision"]
            if power := cfg["shared"].get("power"):
                if loop.reading(hass, cfg["meter"], power, time.time())[0] != cfg["shared"]["binding"]:
                    raise ValueError("power channel changed")
                options[loop.LOOP] = cfg["revision"]
    await vault.async_save(cfg)
    await check.revoke(hass,entry.entry_id)
    registry = er.async_get(hass)
    eid = registry.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_emhass")
    if eid and (row := registry.async_get(eid)) and row.disabled_by is not None:
        registry.async_update_entity(eid, disabled_by=None)
    return {**options, LINK: cfg["revision"]}


ERRORS = (
    AttributeError,
    RuntimeError,
    IndexError,
    sqlite3.Error,
    OverflowError,
    ValueError,
    KeyError,
    TypeError,
    vol.Invalid,
    aiohttp.ClientError,
    OSError,
    TimeoutError,
    RecursionError,
)


def shared_form(hass: HomeAssistant, entry: ConfigEntry, current: dict[str, Any]) -> vol.Schema:
    schema = {
        k: v
        for k, v in form(hass, entry, current).schema.items()
        if k.schema not in ("sync", "isolated_optimizer", "step_seconds", "load_index")
    }
    return vol.Schema(
        {
            **schema,
            vol.Required("planner", default=current.get("planner", "dcm")): sel.SelectSelector(
                sel.SelectSelectorConfig(options=list(PLANNERS), translation_key="emhass_planner")
            ),
            conditional_field("mode", default="monitor", visible=OWN): vol.In(
                {
                    "monitor": "Monitor",
                    "enrich": "Enrich",
                    "append": "Append",
                    "legacy": "Thermal battery",
                }
            ),
            conditional_field("legacy_index", visible=[OWN, {"field": "mode", "value": "legacy"}]): vol.All(vol.Coerce(int), vol.Range(min=0, max=1023)),
            conditional_field("profile", default=False, visible=[OWN, {"field": "dhw", "value": True}]): bool,
            conditional_field("dhw", default=False, visible=[OWN, {"field": "mode", "value": "enrich"}]): bool,
            conditional_field("nco", default=False, visible=[OWN, {"field": "mode", "operator": "not_eq", "value": "monitor"}]): bool,
            conditional_field("follow_room", default=False, visible=[OWN, {"field": "nco", "value": True}]): bool,
            conditional_field("fewer_starts", default=False, visible=[OWN, {"field": "mode", "operator": "in", "value": ["enrich", "append"]}]): bool,
            conditional_field("use_inputs", default=False, visible=OWN): bool,
            conditional_field("closed_loop", default=False, visible=[OWN, {"field": "nco", "value": True}]): bool,
            conditional_field("proactive", default=False, visible=[OWN, {"field": "closed_loop", "value": True}]): bool,
            conditional_field("execute_dhw", default=False, visible=[OWN, {"field": "dhw", "value": True}, {"field": "nco", "value": True}, {"field": "mode", "value": "enrich"}]): bool,
            conditional_field("power", visible=[OWN, {"field": "closed_loop", "value": True}]): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="power")),
        }
    )


async def model(entry: ConfigEntry) -> dict[str, Any]:
    from homeassistant.util import dt as dt_util

    from .emhass_export import _load_model, draw_profile, export

    now = time.time()
    coord = entry.runtime_data
    values = export(coord, now, await _load_model(coord, now))
    if values["draw_profile"]:
        values["draw_profile"] = draw_profile(
            coord.dhw_usage["profile"], now - now % 1800, dt_util.get_default_time_zone()
        )
    return values


async def choose(hass: HomeAssistant, entry: ConfigEntry, saved: dict[str, Any], meter: str) -> dict[str, Any]:
    """EMHASS makes the plan: every option that fits the saved EMHASS configuration (#1893)."""
    chosen: dict[str, Any] = dict(mode="append", nco=True, follow_room=True, fewer_starts=True, use_inputs=True)
    if saved.get("heat_topology"):
        chosen["mode"] = "enrich"
        try:
            mapping = shared.discover(saved, True)
        except ValueError:
            pass                # no hot-water tank, or more than one
        else:
            chosen.update(dhw=True, execute_dhw=mapping["other_hp_loads"] == [mapping["tank_load"]])
            learned = await model(entry)
            try:
                shared.attach_draw(deepcopy(saved["heat_topology"]), mapping, learned)
                chosen["profile"] = True
            except (KeyError, TypeError, ValueError):
                pass            # hot-water use is not learned yet, or EMHASS already has it
    powers = []
    for state in hass.states.async_all("sensor"):
        try:
            loop.reading(hass, meter, state.entity_id, time.time())
        except (KeyError, ValueError):
            continue
        powers.append(state.entity_id)
    if len(powers) == 1:
        chosen.update(closed_loop=True, power=powers[0])
    return chosen


async def review(
    hass: HomeAssistant, entry: ConfigEntry, data: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    raw = dict(data)
    saved = None
    if (planner := raw.pop("planner", "custom")) != "custom":
        raw = {key: value for key, value in raw.items() if key not in CHOICES} | {"mode": "monitor"}
        if planner == "emhass":
            saved = await configuration(hass, raw)
            raw |= await choose(hass, entry, saved, raw["meter"])
    mode, nco, dhw = raw.pop("mode"), raw.pop("nco", False), raw.pop("dhw", False)
    feedback = raw.pop("closed_loop", False)
    proactive = raw.pop("proactive", False)
    execute_dhw = raw.pop("execute_dhw", False)
    follow_room, fewer_starts = raw.pop("follow_room", False), raw.pop("fewer_starts", False)
    use_inputs = raw.pop("use_inputs", False)
    if (follow_room and not nco) or (fewer_starts and mode not in ("enrich", "append")):
        raise ValueError("review room and start options")
    if (proactive and not feedback) or (execute_dhw and not (dhw and nco and mode == "enrich")):
        raise ValueError("review feedback and hot water options")
    power = raw.pop("power", None)
    if feedback and (not nco or not power):
        raise ValueError("feedback requires restriction and pump power")
    index = raw.pop("legacy_index", None)
    profile = raw.pop("profile", False)
    if (mode != "enrich" and dhw) or (profile and not dhw) or (mode == "monitor" and nco):
        raise ValueError("DHW requires enrichment")
    saved = saved or await configuration(hass, raw)
    info: dict[str, Any] = {}
    if feedback:
        info.update(power=power, binding=loop.reading(hass, raw["meter"], power, time.time())[0])
    diff: dict[str, Any] = {}
    if mode in ("append", "legacy"):
        if saved.get("heat_topology"):
            raise ValueError("use existing topology")
        learned = await model(entry)
        if mode == "append":
            graph = shared.addition(learned)
            mapping = shared.discover({**saved, "heat_topology": graph}, False)
            if mapping["step_seconds"] != 1800:
                raise ValueError("draft uses half hours")
            info["structure"] = shared.structure(graph)
            if fewer_starts:
                mapping["fewer_starts"] = True
            _, diff = shared.overlay(graph, mapping, learned)
            mapping["nominal_w"] = graph["sources"][0]["nominal_power"]
            mapping["comfort_c"] = [
                graph["storage"][0][k][0] for k in ("min_temperatures", "max_temperatures")
            ]
        else:
            count = saved["number_of_deferrable_loads"]
            if index is None or index >= count:
                raise ValueError("select the existing heat pump")
            mapping = dict(
                load_index=index,
                count=count,
                other_hp_loads=[],
                step_seconds=saved["optimization_time_step"] * 60,
            )
            diff["source.carnot_efficiency"] = [None, learned["heat_pump"]["carnot_efficiency"]]
    else:
        mapping = shared.discover(saved, dhw)
    for key, value in (("proactive", proactive), ("follow_room", follow_room), ("fewer_starts", fewer_starts),
                       ("use_inputs", use_inputs)):
        if value:
            mapping[key] = True
    if execute_dhw:
        if mapping["other_hp_loads"] != [mapping["tank_load"]]:
            raise ValueError("cannot attribute pump power to a single tank")
        mapping["execute_dhw"] = True
    cfg = await test_connection(
        hass,
        entry,
        dict(raw, load_index=mapping["load_index"], step_seconds=mapping["step_seconds"]),
        adding=mode == "append",
    )
    if mode == "enrich":
        learned = await model(entry)
        graph, diff = shared.overlay(saved["heat_topology"], mapping, learned)
        if profile:
            shared.attach_draw(graph, mapping, learned)
            mapping["draw_kwh"] = sum(learned["draw_profile"]["profile"])
        if not diff:
            raise ValueError("no model")
    cfg["shared"] = dict(
        **info,
        profile=profile,
        mode=mode,
        nco=nco,
        mapping=mapping,
        digest=shared.fingerprint(saved),
        original={key: pair[0] for key, pair in diff.items()},
    )
    return cfg, json.dumps(diff, sort_keys=True)


async def configuration(hass: HomeAssistant, raw: dict[str, Any]) -> dict[str, Any]:
    async with asyncio.timeout(12):
        return await api.request(hass, dict(raw, origin=api._origin(raw["origin"])), shared.CONFIG)


async def unchanged(hass: HomeAssistant, cfg: dict[str, Any]) -> dict[str, Any]:
    async with asyncio.timeout(12):
        current = await api.request(hass, cfg, shared.CONFIG)
    if shared.fingerprint(current) != cfg["shared"]["digest"]:
        raise ValueError("configuration changed")
    return current


async def handle_runtime(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Preview only. The caller owns the live solve and publication."""
    entry = hass.config_entries.async_get_entry(call.data["entry_id"])
    payload = call.data["payload"]
    fallback = {"payload": payload, "status": "inactive"}
    if entry is None or entry.domain != DOMAIN:
        return fallback
    state = hass.data.setdefault(check.STATE, {})
    active: set[str] = hass.data.setdefault(check.STATE + "_active_requests", set())
    key = entry.entry_id
    if state.get(key) == "checking" or key in active:
        return {"payload": payload, "status": "busy"}
    # Revocation deliberately changes the visible state before waiting for
    # a writer. Keep the operation fence until that writer has unwound.
    active.add(key)
    state[key] = "checking"
    try:
        cfg = await settings(hass, entry)
        if not cfg or "shared" not in cfg or cfg["shared"]["mode"] == "monitor":
            state[key] = "inactive"
            return fallback
        if getattr(entry, "runtime_data", None) is not None:
            entry.runtime_data.emhass_report = None
        proof_store = check.store(hass, key)
        await proof_store.async_remove()
        if call.data["rollback"]:
            state[key] = "rollback"
            return fallback
        action = call.data["action"]
        learned = await model(entry)
        current = await unchanged(hass, cfg)
        result = shared.runtime(current, cfg["shared"], learned, payload)
        if result["status"] != "ready":
            state[key] = result["status"]
            return result
        async with asyncio.timeout(60):
            previous = await api.request(hass, cfg, api.RUN)
            data = await api.request(hass, cfg, check.DRY + action, result["payload"])
            proof = check.preview(data, action, cfg)
            proof["previous"] = previous.get("timestamp")
            if cfg["shared"].get("profile") and (
                _utc_epoch(data["plan"][0]["timestamp"]) != learned["draw_profile"]["start_ts"]
                or len(data["plan"]) > 48
            ):
                raise ValueError("DHW time grid changed")
            if call.data.get("compare"):
                base = await api.request(hass, cfg, check.DRY + action, payload)
                check.require_successful_preview(base, action)
                result["forecast_cost"] = proof["forecast_cost"] = check.costs(
                    base["plan"], data["plan"], cfg["step_seconds"]
                )
            await unchanged(hass, cfg)
        if (
            entry.options.get(LINK) != cfg["revision"]
            or meters(hass, entry).get(cfg["meter"]) != cfg["counter_id"]
        ):
            state[key] = "inactive"
            return fallback
        async with check.lock(hass,key):
            if state.get(key)!="checking":
                return fallback
            await proof_store.async_save(proof)
            # Revocation can mark this entry inactive while the write awaits.
            # The revoker owns removal; never revive a revoked lease.
            if state.get(key) != "checking":
                return fallback
            state[key] = "pending"
        return result
    except ERRORS:
        state[key] = "review"
        return {"payload": payload, "status": "review"}
    finally:
        active.discard(key)
        if state.get(key) == "checking":
            state[key] = "review"
