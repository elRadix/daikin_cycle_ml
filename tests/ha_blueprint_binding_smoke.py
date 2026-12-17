"""Offline smoke test against an installed Home Assistant, without pytest fixtures.

No MQTT client, physical device, or DCM runtime is set up. Home Assistant
loads the shipped blueprint YAML against synthetic registry/state evidence.
"""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from homeassistant import config_entries, loader
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import condition, trigger
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.daikin_cycle_ml.control import discover_instances
from custom_components.daikin_cycle_ml.native_trim_discovery import InstalledTrim, async_discover_trim
from custom_components.daikin_cycle_ml.planner_automation import _existing, _loaded_trim

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINTS = {
    "automation": "damped_lwt_comfort_trim.yaml",
    "script": "p1p2_curve_sync.yaml",
}


async def check(domain: str, reverse: bool) -> None:
    """Load and reload one official Blueprint without running its actions."""
    with TemporaryDirectory() as directory:
        config_dir = Path(directory)
        hass = HomeAssistant(directory)
        hass.config.skip_pip = True
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        await condition.async_setup(hass)
        await trigger.async_setup(hass)
        dr.async_setup(hass)
        await dr.async_get(hass).async_load()
        await er.async_get(hass).async_load()
        observed: list[tuple[str, str]] = []

        @callback
        def track(event: Event) -> None:
            observed.append((event.data["domain"], event.data["service"]))

        unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
        path = f"daikin_cycle_ml/{BLUEPRINTS[domain]}"
        target = config_dir / "blueprints" / domain / path
        target.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "blueprints" / domain / path, target)
        entries = ("second", "first") if reverse else ("first", "second")
        for entry in entries:
            hass.states.async_set(f"sensor.{entry}", "running", {
                "configured_entry_id": entry, "entity_map": {}, "automation": {},
                "controls": {"backends": ["p1p2"], "p1p2": {"lwt_offset": f"number.{entry}"}},
            })
        inputs = {"dcm_sensor": "sensor.second"}
        if domain == "automation":
            inputs.update(backend="p1p2", offset_entity="number.second")
        use = {"use_blueprint": {"path": path, "input": inputs}}
        config = {domain: [{"id": "probe", "alias": "probe", **use}]} if domain == "automation" else {
            domain: {"probe": use}}
        entity_id = f"{domain}.probe"

        async def assert_binding() -> None:
            row = discover_instances(hass)[entity_id]
            assert row["inputs"] == inputs, row
            assert row["source_entry_id"] == "second", row
            if domain == "automation":
                assert row["target"] == "number.second" and row["target_unique_entry"] == "second", row
                first = hass.states.get("sensor.first")
                second = hass.states.get("sensor.second")
                assert first is not None and second is not None
                assert _existing(hass, {"first": first, "second": second}, second, entity_id)["inputs"] == inputs
                assert _loaded_trim(hass, frozenset({first.entity_id})) == (entity_id, inputs)
                source = await async_discover_trim(hass, entity_id, second.entity_id, frozenset({first.entity_id}), inputs)
                assert isinstance(source, InstalledTrim), source

        try:
            yaml_file = config_dir / "configuration.yaml"
            await hass.async_add_executor_job(yaml_file.write_text, yaml.safe_dump(config), "utf-8")
            assert await async_setup_component(hass, domain, config)
            await hass.async_block_till_done()
            await assert_binding()
            component = hass.data[domain]
            previous = component.get_entity(entity_id)
            registry_row = er.async_get(hass).async_get(entity_id)
            assert registry_row is not None
            if domain == "automation":
                # Presence of a runtime toggle says nothing about durable edits.
                available = hass.services.async_services()[domain]
                assert {"turn_on", "turn_off", "reload"} <= available.keys()
                assert not {"create", "delete", "remove", "update", "recreate"} & available.keys()
                assert registry_row.unique_id == "probe"
            # Changing a description forces both domains to replace the loaded
            # entity rather than passing on a no-op reload.
            use["description"] = "Updated description"
            if domain == "automation":
                config[domain][0]["description"] = "Updated description"
            await hass.async_add_executor_job(yaml_file.write_text, yaml.safe_dump(config), "utf-8")
            await hass.services.async_call(domain, "reload", blocking=True)
            await hass.async_block_till_done()
            assert previous is not None and component.get_entity(entity_id) is not previous
            await assert_binding()
            reloaded = er.async_get(hass).async_get(entity_id)
            assert reloaded is not None and reloaded.id == registry_row.id
            assert reloaded.unique_id == registry_row.unique_id
            assert observed == [(domain, "reload")], observed
        finally:
            unsub()
            await hass.async_stop(force=True)


async def main() -> None:
    """Exercise both domains and both installation orders."""
    for domain in BLUEPRINTS:
        for reverse in (False, True):
            await check(domain, reverse)
            print(f"{domain}, reverse={reverse}: reload preserved selection; zero control calls")


if __name__ == "__main__":
    asyncio.run(main())
