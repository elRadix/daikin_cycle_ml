"""NC1 inert P1/P2 settings snapshot. Never a control binding or grant.

One insert-only record per DCM database. Retain the first supported original
even after edits. A match proves that registry and configuration facts agree,
not that the bridge has been physically qualified or can control equipment.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Mapping
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_P1P2_MAP, CONF_P1P2_PREFIX, CONF_SOURCE_TYPE, DOMAIN, SOURCE_TYPE_P1P2
from .native_journal import KEY as JOURNAL_KEY
from .native_journal import digest
from .native_trim_discovery import InstalledTrim, device_belongs_to
from .storage.migration import _per_entry_db_path

SHADOW_KEY = "nc1.comfort_trim.original"


def _registry_route(
    hass: HomeAssistant, entry: ConfigEntry, cycle: State, item: InstalledTrim,
) -> dict[str, Any] | None:
    """Require independent saved telemetry and the exact installed offset channel."""
    inputs = item.source.inputs
    mapping = entry.data.get(CONF_P1P2_MAP)
    prefix = entry.data.get(CONF_P1P2_PREFIX)
    controls = cycle.attributes.get("controls")
    if (entry.data.get(CONF_SOURCE_TYPE) != SOURCE_TYPE_P1P2 or not isinstance(mapping, Mapping)
            or not isinstance(prefix, str) or not isinstance(controls, Mapping)
            or inputs.get("dcm_sensor") != cycle.entity_id
            or cycle.attributes.get("configured_entry_id") != entry.entry_id):
        return None
    bridge = controls.get("p1p2")
    backend = inputs.get("backend", "auto")
    order = controls.get("backends")
    if not isinstance(bridge, Mapping) or not (
        backend == "p1p2" or (backend == "auto" and isinstance(order, (list, tuple)) and order and order[0] == "p1p2")
    ):
        return None
    prefix = prefix.split(".", 1)[-1]
    target = f"climate.{prefix}lwt_deviation_heating"
    if (target != bridge.get("lwt_offset") or inputs.get("offset_entity") not in ("", target, None)
            or inputs.get("last_step_helper") or inputs.get("esp_target_entity") or inputs.get("target_entity")):
        return None
    # A configured bridge prefix or an automation target alone is insufficient.
    references: dict[str, Any] = {"setpoint": mapping.get("lw_setpoint"), "offset": target}
    if references["setpoint"] != f"sensor.{prefix}lwt_lwt_setpoint":
        return None
    if room := inputs.get("room_sensor"):
        if room != mapping.get("room_temp"):
            return None
        references["room"] = room
    if budget := inputs.get("write_budget_entity") or bridge.get("write_budget"):
        if budget != bridge.get("write_budget") or budget != f"number.{prefix}bridge_write_budget":
            return None
        references["budget"] = budget

    registry = er.async_get(hass)
    sensor = registry.async_get(cycle.entity_id)
    automation = registry.async_get(item.source.automation_id)
    if (sensor is None or sensor.config_entry_id != entry.entry_id or sensor.platform != DOMAIN
            or sensor.disabled_by is not None or automation is None or automation.disabled_by is not None
            or automation.platform != "automation" or automation.unique_id != item.unique_id):
        return None
    channels = {}
    owners = set()
    for role, entity_id in references.items():
        row = registry.async_get(entity_id)
        state = hass.states.get(entity_id)
        if (row is None or row.platform != "mqtt" or row.disabled_by is not None
                or not row.config_entry_id or not row.device_id or not row.unique_id
                or state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)):
            return None
        owners.add((row.config_entry_id, row.device_id))
        channels[role] = {"registry": row.id, "unique": row.unique_id, "entity": row.entity_id}
    if len(owners) != 1:
        return None
    ((mqtt_id, device_id),) = owners
    mqtt = hass.config_entries.async_get_entry(mqtt_id)
    device = dr.async_get(hass).async_get(device_id)
    if (mqtt is None or mqtt.domain != "mqtt" or mqtt.disabled_by is not None
            or device is None or device.disabled_by is not None or not device_belongs_to(device, mqtt_id)):
        return None
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id == entry.entry_id:
            continue
        other_map = other.data.get(CONF_P1P2_MAP, {})
        if not isinstance(other_map, Mapping) or any(
            isinstance(ref, str) and (registered := registry.async_get(ref)) and registered.device_id == device_id
            for ref in other_map.values()
        ):
            return None
    return {"entry": entry.entry_id, "sensor": sensor.id, "automation": automation.id,
            "backend": "p1p2", "mqtt": mqtt_id, "device": device_id, "channels": channels}


def _encode(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _record(route: dict[str, Any], item: InstalledTrim) -> str:
    inv = item.inventory
    body = {"schema": 1, "phase": "shadow", "effective": "off", "owner": "legacy",
            "route": route, "automation": item.source.automation_id, "enabled": item.source.enabled,
            "original": item.original, "artifact": item.source.blueprint.decode(),
            "version": inv.version, "source_sha256": inv.source_sha256,
            "requested": inv.requested_mode.value if inv.requested_mode else None,
            "settings": {p.spec.name: {"value": p.value, "explicit": p.explicit, "unit": p.spec.unit}
                         for p in inv.preferences}}
    return _encode({"sha256": sha256(_encode(body).encode()).hexdigest(), "record": body})


# Journal phases in which the native handoff itself keeps the legacy automation off.
HANDOFF_OFF = ("disabling", "disabled", "active", "sending", "held", "returning", "fenced", "enabling")


def _handoff_toggle(stored: str, expected: str, journal: str | None, automation: str) -> bool:
    """The snapshot differs only by the on/off switch the native handoff set.

    A user's own toggle outside a handoff still reports a changed backup.
    """
    try:
        old = json.loads(stored)["record"]
        body = json.loads(expected)["record"]
        checksum, raw = json.loads(journal or "")
        if not isinstance(raw, str) or digest(raw) != checksum:
            return False
        row = json.loads(raw)
        legacy = json.loads(row["original"])
    except (ValueError, KeyError, TypeError):
        return False
    if (not isinstance(old.get("enabled"), bool) or row.get("phase") not in HANDOFF_OFF
            or legacy.get("entity") != automation or old.get("automation") != automation):
        return False
    body = dict(body, enabled=old["enabled"])
    return stored == _encode({"sha256": sha256(_encode(body).encode()).hexdigest(), "record": body})


def _compare(path: Path, expected: str, save: bool, automation: str = "") -> str:
    """Never create a missing database, replace a row, or trust a failed read."""
    uri = path.as_uri()
    if save:
        with closing(sqlite3.connect(uri + "?mode=rw", uri=True, timeout=5)) as db, db:
            db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?) "
                       "ON CONFLICT(key) DO NOTHING", (SHADOW_KEY, expected, time.time()))
    # Verify the committed bytes from a second, read-only connection.
    with closing(sqlite3.connect(uri + "?mode=ro", uri=True, timeout=5)) as check:
        row = check.execute("SELECT value_json FROM model_state WHERE key=?", (SHADOW_KEY,)).fetchone()
        journal = check.execute("SELECT value_json FROM model_state WHERE key=?", (JOURNAL_KEY,)).fetchone()
    if row is None:
        return "missing"
    if row[0] == expected or (automation and _handoff_toggle(row[0], expected, journal and journal[0], automation)):
        return "saved"
    return "changed"


async def async_shadow_status(
    hass: HomeAssistant, entry: ConfigEntry, cycle: State, item: InstalledTrim, *, save: bool,
) -> str:
    """Only setup/reload may request capture. The Planner always compares read-only."""
    route = _registry_route(hass, entry, cycle, item)
    if route is None:
        return "unverified"
    automation = hass.states.get(item.source.automation_id)
    if automation is None or automation.state != (STATE_ON if item.source.enabled else STATE_OFF):
        return "changed"
    path = _per_entry_db_path(hass, entry.entry_id)
    try:
        status = await hass.async_add_executor_job(_compare, path, _record(route, item), save,
                                                   item.source.automation_id)
    except (sqlite3.Error, OSError, ValueError):
        return "unavailable"
    if (hass.states.get(cycle.entity_id) is not cycle
            or hass.states.get(item.source.automation_id) is not automation
            or _registry_route(hass, entry, cycle, item) != route):
        return "changed"
    return status
