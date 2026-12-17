"""Private NC1 preferences for one captured P1/P2 channel. No control consumer."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .engine.native_trim_preferences import InputSpec, PreviewBlock, _valid
from .native_trim_shadow import SHADOW_KEY, _encode, _record, _registry_route
from .planner_automation import _cycle_states, async_trim_inventory
from .storage.migration import _per_entry_db_path

KEY = "nc1.comfort_trim.preferences"
# No mode, entity, route, legacy ownership, curve or service inputs here.
EDITABLE = frozenset({
    "target_temp", "follow_room_setpoint", "deadband", "house_settings", "min_offset",
    "max_offset", "min_lwt", "max_lwt", "cooldown_hours", "min_write_budget",
    "follow_advice", "pause_while_learning", "notify_steps", "notify_problems",
})


@dataclass(frozen=True)
class Settings:
    version: str
    legacy_mode_key: str
    specs: tuple[InputSpec, ...]
    values: dict[str, Any] = field(repr=False)
    original: str = field(repr=False)
    saved: str | None = field(repr=False)

    @property
    def revision(self) -> int:
        return int(json.loads(self.saved)["data"]["revision"]) if self.saved else 0

    def valid(self, values: Any) -> bool:
        """Reuse the installed version's exact step sizes and bounds."""
        return (type(values) is dict and values.keys() == EDITABLE
                and all(_valid(spec, values[spec.name]) for spec in self.specs)
                and values["min_lwt"] <= values["max_lwt"])

    def encode(self, values: dict[str, Any], revision: int) -> str:
        data = {"schema": 1, "revision": revision, "effective": "off",
                "original": sha256(self.original.encode()).hexdigest(), "values": values}
        return _encode({"data": data, "sha256": sha256(_encode(data).encode()).hexdigest()})


def _load(path: Path, base: Settings) -> Settings | None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        rows = dict(db.execute("SELECT key,value_json FROM model_state WHERE key IN (?,?)", (SHADOW_KEY, KEY)))
    if rows.get(SHADOW_KEY) != base.original:
        return None
    if KEY not in rows:
        return base
    raw = rows[KEY]
    data = json.loads(raw)["data"]
    values, revision = data["values"], data["revision"]
    if (type(revision) is not int or revision < 1 or not base.valid(values)
            or raw != base.encode(values, revision)):
        return None
    return Settings(base.version, base.legacy_mode_key, base.specs, values, base.original, raw)


async def async_settings(hass: HomeAssistant, entry: ConfigEntry) -> Settings | None:
    """Open and submit both require the original, live identity and saved inputs."""
    cycles = _cycle_states(hass)
    cycle = cycles.get(entry.entry_id)
    if cycle is None:
        return None
    item = await async_trim_inventory(hass, cycles, cycle, None)
    if isinstance(item, PreviewBlock):
        return None
    route = _registry_route(hass, entry, cycle, item)
    if route is None:
        return None
    inventory = item.inventory
    prefs = [p for p in inventory.preferences if p.spec.name in EDITABLE]
    mode = next((p for p in inventory.preferences if p.spec.name == "run_mode"), None)
    if mode is None:
        legacy_mode_key = "undeclared"
    elif mode.explicit:
        legacy_mode_key = str(mode.value)
    else:
        legacy_mode_key = f"{mode.value}_default"
    try:
        base = Settings(inventory.version, legacy_mode_key, tuple(p.spec for p in prefs),
                        {p.spec.name: p.value for p in prefs}, _record(route, item), None)
        current = await hass.async_add_executor_job(_load, _per_entry_db_path(hass, entry.entry_id), base)
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError, RecursionError):
        return None
    if (hass.states.get(cycle.entity_id) is not cycle or _registry_route(hass, entry, cycle, item) != route):
        return None
    return current


def _save(path: Path, current: Settings, values: dict[str, Any]) -> bool:
    """Compare both rows under the same lock. Never create a database or replace an original."""
    payload = current.encode(values, current.revision + 1)
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = dict(db.execute("SELECT key,value_json FROM model_state WHERE key IN (?,?)", (SHADOW_KEY, KEY)))
            if rows.get(SHADOW_KEY) != current.original or rows.get(KEY) != current.saved:
                return False
            db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_ts=excluded.updated_ts",
                       (KEY, payload, time.time()))
    except sqlite3.Error:
        return False
    return True


async def async_save_settings(
    hass: HomeAssistant, entry: ConfigEntry, current: Settings, values: dict[str, Any],
) -> bool:
    if not current.valid(values) or await async_settings(hass, entry) != current:
        return False
    return await hass.async_add_executor_job(_save, _per_entry_db_path(hass, entry.entry_id), current, values)
