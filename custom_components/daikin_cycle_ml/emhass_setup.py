"""Entry-local EMHASS setup. Never send credentials during discovery."""

from __future__ import annotations

import asyncio
import sqlite3
import json
import time
from collections.abc import Mapping
from typing import Any, cast
from uuid import uuid4

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr, entity_registry as er, selector as sel
from homeassistant.helpers.storage import Store
import voluptuous as vol

from . import emhass_bridge as api
from .const import DOMAIN
from . import emhass_shared as shared
from .engine.emhass_plan_packet import SCHEMA, VERSION, plan_slots
from .emhass_history import history_store

LINK = "emhass_link"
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
    candidates = [
        device.configuration_url
        for device in (devices.values() if isinstance(devices, Mapping) else devices)
        if "emhass" in f"{device.name} {device.model} {device.manufacturer}".lower()
    ]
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
    hass: HomeAssistant, entry: ConfigEntry, data: dict[str, Any]
) -> dict[str, Any]:
    """Validate mapping, test GET only and return a pending connection."""
    cfg = dict(data, revision=uuid4().hex, step_seconds=int(data["step_seconds"]))
    cfg["counter_id"] = meters(hass, entry)[data["meter"]]
    cfg = dict(api.CONNECTION(cfg))
    async with asyncio.timeout(12):
        run = await api.request(hass, cfg, api.RUN)
        packet = await api.request(hass, cfg, api.PLAN)
    if (
        run.get("emhass_version") != VERSION
        or run.get("schema_version") != SCHEMA
        or packet.get("emhass_schema_version") != SCHEMA
        or run.get("status") not in ("ok", "no-run", "infeasible", "error")
        or packet.get("status") not in ("ok", "no-run")
    ):
        raise ValueError("unexpected optimizer")
    if packet.get("status") == "ok":
        slots = plan_slots(packet, load_index=cfg["load_index"], step_seconds=cfg["step_seconds"])
        if len(slots) < 2:
            raise ValueError("not enough slots to verify the configured time grid")
    return cfg


async def save(
    hass: HomeAssistant, entry: ConfigEntry, cfg: dict[str, Any] | None
) -> dict[str, Any]:
    options = dict(entry.options)
    options.pop(shared.GUARD, None)
    vault = store(hass, entry.entry_id)
    if cfg is None:
        bridge = getattr(getattr(entry, "runtime_data", None), "emhass_active_bridge", None)
        if bridge is not None:
            bridge.closed = True
            await bridge.history.retire()
        await vault.async_remove()
        await history_store(hass, entry.entry_id).async_remove()
        return {**options, LINK: "disabled"}
    if meters(hass, entry).get(cfg["meter"]) != cfg["counter_id"]:
        raise ValueError("meter changed during setup")
    if "shared" in cfg:
        await unchanged(hass, cfg)
        if cfg["shared"]["nco"]:
            options[shared.GUARD] = cfg["revision"]
    await vault.async_save(cfg)
    registry = er.async_get(hass)
    eid = registry.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_emhass")
    if eid and (row := registry.async_get(eid)) and row.disabled_by is not None:
        registry.async_update_entity(eid, disabled_by=None)
    return {**options, LINK: cfg["revision"]}


ERRORS = (
    AttributeError,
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
            vol.Required("mode", default="monitor"): vol.In(
                {"monitor": "Monitor", "enrich": "Enrich"}
            ),
            vol.Optional("dhw", default=False): bool,
            vol.Optional("nco", default=False): bool,
        }
    )


async def model(entry: ConfigEntry) -> dict[str, Any]:
    from .emhass_export import _load_model, export

    now = time.time()
    coord = entry.runtime_data
    return export(coord, now, await _load_model(coord, now))


async def review(
    hass: HomeAssistant, entry: ConfigEntry, data: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    raw = dict(data)
    mode, nco, dhw = raw.pop("mode"), raw.pop("nco"), raw.pop("dhw")
    if mode == "monitor" and dhw:
        raise ValueError("DHW requires enrichment")
    origin = api._origin(raw["origin"])
    async with asyncio.timeout(12):
        saved = await api.request(hass, dict(raw, origin=origin), shared.CONFIG)
    mapping = shared.discover(saved, dhw)
    cfg = await test_connection(
        hass,
        entry,
        dict(raw, load_index=mapping["load_index"], step_seconds=mapping["step_seconds"]),
    )
    diff: dict[str, Any] = {}
    if mode == "enrich":
        _, diff = shared.overlay(saved["heat_topology"], mapping, await model(entry))
        if not diff:
            raise ValueError("no model")
    cfg["shared"] = dict(
        mode=mode,
        nco=nco,
        mapping=mapping,
        digest=shared.fingerprint(saved),
        original={key: pair[0] for key, pair in diff.items()},
    )
    return cfg, json.dumps(diff, sort_keys=True)


async def unchanged(hass: HomeAssistant, cfg: dict[str, Any]) -> dict[str, Any]:
    async with asyncio.timeout(12):
        current = await api.request(hass, cfg, shared.CONFIG)
    if shared.fingerprint(current) != cfg["shared"]["digest"]:
        raise ValueError("configuration changed")
    return current


async def handle_runtime(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """The owner chooses whether to consume this payload. No POST or dispatch."""
    entry = hass.config_entries.async_get_entry(call.data["entry_id"])
    payload = call.data["payload"]
    fallback = {"payload": payload, "status": "inactive"}
    if entry is None or entry.domain != DOMAIN:
        return fallback
    try:
        cfg = await settings(hass, entry)
        if (
            not cfg
            or "shared" not in cfg
            or cfg["shared"]["mode"] != "enrich"
            or call.data["rollback"]
        ):
            return fallback
        learned = await model(entry)
        current = await unchanged(hass, cfg)
        if (
            entry.options.get(LINK) != cfg["revision"]
            or meters(hass, entry).get(cfg["meter"]) != cfg["counter_id"]
        ):
            return fallback
        return shared.runtime(current, cfg["shared"], learned, payload)
    except ERRORS:
        return {"payload": payload, "status": "review"}
