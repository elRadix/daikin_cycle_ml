"""Stop pre-v2 DCM writers without deleting automations or changing equipment."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started

from .loaded_blueprint import original_inputs
from .native_fleet import obligations
from .native_profiles import CATALOG, CURVE, GUARD, TRIM

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime


def registered(hass: HomeAssistant, name: str) -> bool:
    """A disabled registry record outlives the loaded automation."""
    row = er.async_get(hass).async_get(name)
    component = hass.data.get(name.partition(".")[0])
    loaded = getattr(component, "get_entity", None)
    return bool((row and row.platform in ("automation", "script")) or (loaded and loaded(name)))


async def _capture(runtime: NativeRuntime, cycles: Any, cycle: Any, name: str, feature: str) -> None:
    """Only the Trim watcher can persist an installed offset snapshot."""
    if feature != TRIM:
        return
    from .planner_automation import _trim_status
    await _trim_status(runtime.hass, cycles, cycle, name, capture=runtime.entry)


def watch(runtime: NativeRuntime) -> None:
    """Keep archived migration identities available for pending readback and return."""
    hass, entry = runtime.hass, runtime.entry

    async def retire(_: object) -> None:
        from .control import discover_instances
        from .planner_automation import _cycle_states
        async with runtime.lock:
            cycles = _cycle_states(hass)
            cycle = cycles.get(entry.entry_id)
            if cycle is None:
                return
            registry = er.async_get(hass)
            found = discover_instances(hass)
            for name, info in found.items():
                if info["source_entry_id"] != entry.entry_id or info["entry_id"] not in (None, entry.entry_id):
                    continue
                domain = info["domain"]
                component = hass.data[domain]
                entity = next((item for item in component.entities if item.entity_id == name), None)
                path = getattr(entity, "referenced_blueprint", None)
                if path not in (f"daikin_cycle_ml/{info['blueprint']}.yaml", f"elRadix/{info['blueprint']}.yaml"):
                    continue
                inputs = original_inputs(entity, path)
                if inputs is None or inputs.get("run_mode") == "advise":
                    continue
                row = registry.async_get(name)
                if not row or row.platform != domain or row.unique_id != getattr(entity, "unique_id", None) or row.disabled_by:
                    continue
                trim = await runtime.journal.read()
                if trim and json.loads(trim.original)["entity"] == name and (trim.autonomy or trim.command or trim.phase != "shadow"):
                    continue
                # Current gated templates consume the public deny verdict. Keep
                # only a pinned, bound migration source for private NCO review.
                feature = info["blueprint"]
                if feature not in (CURVE, GUARD) and (feature != TRIM or inputs.get("backend")):
                    items, _instances = await runtime.inventory(cycle)
                    if any(i.instance == name and i.digest == CATALOG.get(feature) for i in items):
                        continue
                phases = await hass.async_add_executor_job(obligations, runtime.journal)
                if info["blueprint"] in phases:
                    continue
                # The reload watcher may otherwise lose the loaded inputs when
                # the registry unloads the old, ungated writer. An unavailable
                # snapshot must never authorize that writer or delete its YAML.
                try:
                    await _capture(runtime, cycles, cycle, name, feature)
                finally:
                    if (not runtime.stopped and registry.async_get(name) is row
                            and component.get_entity(name) is entity and original_inputs(entity, path) == inputs):
                        registry.async_update_entity(name, disabled_by=er.RegistryEntryDisabler.INTEGRATION)

    entry.async_on_unload(async_at_started(hass, retire))
    entry.async_on_unload(hass.bus.async_listen(EVENT_AUTOMATION_RELOADED, retire))
