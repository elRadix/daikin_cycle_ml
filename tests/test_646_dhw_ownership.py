"""Offline release and hot-water admission through the real tracker and HA registry."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import control
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr, entity_registry as er

TARGET = json.loads((Path(__file__).parent / "fixtures/states/espaltherma_v2_hot_water_target.json").read_text())
ENTITY = TARGET["entity_id"]
DATA = {"entity": ENTITY, "automation": "automation.hot_water", "blueprint": "solar_boost",
        "operation": "start", "kind": "start", "method": "target", "old": 51, "new": 55, "max_hold_h": 2}


def register(hass, entity=ENTITY):
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", entity)})
    row = er.async_get(hass).async_get_or_create("number", "mqtt", entity, config_entry=mqtt,
        device_id=device.id, suggested_object_id=entity.split(".")[1])
    assert row.entity_id == entity
    return mqtt, device


def tracker(hass):
    result = control.ControlTracker(hass, SimpleNamespace(), "fixture")
    result._store = SimpleNamespace(async_save=AsyncMock(), async_delay_save=lambda *_: None)
    return result


def display(hass, value=51, **attrs):
    hass.states.async_set(ENTITY, str(value), {**TARGET["attributes"], "ram_only": True, **attrs})


async def test_never_acquire_external_or_persistent_target(hass):
    calls = async_mock_service(hass, "number", "set_value")
    t = tracker(hass)
    display(hass)
    assert not (await t.async_dhw_write(DATA, Context(), []))["applied"]  # no registry identity
    hass.states.async_remove(ENTITY)
    register(hass)
    for patch in ({"ram_only": False}, {"ram_only": "true"}, {"restoring": True}, {"held": 51},
                  {"held": None}, {"held": "-1"}, {"held": False}):
        display(hass, **patch)
        assert not (await t.async_dhw_write(DATA, Context(), []))["applied"], patch
    # Another writer acquires the hold while the intended owner is being saved.
    display(hass)
    t._store.async_save.side_effect = lambda _: display(hass, held=51)
    assert not (await t.async_dhw_write(DATA, Context(), []))["applied"]
    assert not t.state["held"] and not calls


@pytest.mark.parametrize("reason", ["disabled", "shutdown", "uninstall", "source_stale", "max_time"])
async def test_restored_hold_cannot_follow_reassigned_entity_or_override_another_hold(hass, reason):
    calls = async_mock_service(hass, "number", "set_value")
    mqtt, device = register(hass)
    t = tracker(hass)
    display(hass)
    assert (await t.async_dhw_write(DATA, Context(), []))["applied"]
    assert len(calls) == 1
    after = tracker(hass)
    after.state = control.ct.normalize(json.loads(json.dumps(t.state)))
    reg = er.async_get(hass)
    other = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "foreign")})
    display(hass, 55, held=55)
    reg.async_update_entity(ENTITY, device_id=other.id)
    assert not await control.async_restore(hass, after.state, [ENTITY], reason)
    for operation in ("refresh", "release"):
        assert not (await after.async_dhw_write({**DATA, "operation": operation}, Context(), []))["applied"]
    display(hass, 50, held=50)
    assert not await control.async_restore(hass, after.state, [ENTITY], reason)
    assert ENTITY in after.state["held"]
    reg.async_update_entity(ENTITY, device_id=device.id)
    display(hass, 55, held=55)
    assert control.da.can_return(hass, ENTITY, after.state["held"][ENTITY])
    for patch in ({"held": 50}, {"held": -1}, {"held": 55, "ram_only": False}, {"held": 55, "restoring": True}):
        display(hass, 55, **patch)
        assert not await control.async_restore(hass, after.state, [ENTITY], reason)
    assert ENTITY in after.state["held"] and len(calls) == 1
    # A manual value belongs to the user. Never write the former target over it.
    display(hass, 50, held=50)
    await control.async_restore(hass, after.state, [ENTITY], reason)
    assert ENTITY not in after.state["held"] and len(calls) == 1


@pytest.mark.parametrize("release", ["owner", "shutdown"])
async def test_same_device_acknowledges_hold_and_allows_one_return_after_restart(hass, release):
    calls = async_mock_service(hass, "number", "set_value")
    register(hass)
    t = tracker(hass)
    display(hass)
    assert (await t.async_dhw_write(DATA, Context(), []))["applied"]
    after = tracker(hass)
    after.state = control.ct.normalize(json.loads(json.dumps(t.state)))
    display(hass, 55, held=55)
    if release == "owner":
        assert (await after.async_dhw_write({**DATA, "operation": "release"}, Context(), []))["applied"]
    else:
        assert await control.async_restore(hass, after.state, [ENTITY], release)
    assert not await control.async_restore(hass, after.state, [ENTITY], "shutdown")
    assert ENTITY not in after.state["held"]
    assert [float(call.data["value"]) for call in calls] == [55, 51]
