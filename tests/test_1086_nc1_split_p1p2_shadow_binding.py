"""NC1 cannot borrow a bridge budget or setpoint from another zone."""

import json

import pytest

from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_588_card_setup import real_reload  # noqa: F401
from tests.test_1086_nc1_trim_shadow import (
    AUTO, BUDGET, SETPOINT, TARGET, blueprint, call, prepare, read_row, register,
)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("case", ["matching", "split_budget", "foreign_budget", "wrong_zone"])
async def test_planner_shadow_never_borrows_a_bridge_or_zone(hass, tmp_path, case):
    (tmp_path / ".storage").mkdir()
    entry, cycle, _ = await prepare(hass, tmp_path)
    db = entry.runtime_data.db.path
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    target = registry.async_get(TARGET)
    main = devices.async_get(target.device_id)
    mqtt = hass.config_entries.async_get_entry(target.config_entry_id)
    assert main is not None and mqtt is not None
    bridge = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "reported_Bridge")})
    foreign = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "reported-copy_Bridge")})
    additional = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "reported_LWT2")})
    add_setpoint = "sensor.bridge0_lwt2_lwt_setpoint_add"
    add_offset = "climate.bridge0_lwt2_deviation_heating_add"
    for name in (add_setpoint, add_offset):
        # The recorded corpus includes states for these roles, but not a
        # registry entry. Replace the unregistered state with a registered one.
        hass.states.async_remove(name)
        assert register(hass, mqtt, additional, name).entity_id == name
    hass.states.async_set(add_setpoint, hass.states.get(SETPOINT).state)
    hass.states.async_set(add_offset, "heat", {"temperature": -1})
    if case in ("split_budget", "foreign_budget"):
        registry.async_update_entity(BUDGET, device_id=(bridge if case == "split_budget" else foreign).id)
        changed = registry.async_get(BUDGET)
        assert changed.config_entry_id == target.config_entry_id and changed.device_id != target.device_id
    elif case == "wrong_zone":
        hass.config_entries.async_update_entry(entry, data={
            **entry.data, "p1p2_map": {**entry.data["p1p2_map"], "lw_setpoint": add_setpoint},
        })
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.data["p1p2_map"]["lw_setpoint"] == add_setpoint

    async def status():
        conn = await call(hass, entry.entry_id, cycle.entity_id, automation=AUTO)
        assert not conn.send_error.called, conn.send_error.call_args
        return conn.send_result.call_args.args[1]["trim_preview"]

    events = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, events.append)
    try:
        before = await status()
        assert before["effective"] == "off"
        assert before["snapshot"] == ("missing" if case == "matching" else "unverified")
        assert not await hass.async_add_executor_job(read_row, db)
        hass.bus.async_fire(EVENT_AUTOMATION_RELOADED)
        await hass.async_block_till_done(wait_background_tasks=True)
        after = await status()
        assert after["effective"] == "off"
        rows = await hass.async_add_executor_job(read_row, db)
        if case == "matching":
            assert after["snapshot"] == "saved"
            [(raw, _)] = rows
            channels = json.loads(raw)["record"]["route"]["channels"]
            assert {name: ref["entity"] for name, ref in channels.items()} == {
                "setpoint": SETPOINT, "offset": TARGET, "budget": BUDGET,
            }
        else:
            assert after["snapshot"] == "unverified" and rows == []
        assert not events and hass.states.get(AUTO).state == "on"
    finally:
        unsubscribe()
        await hass.services.async_call("automation", "turn_off", {"entity_id": AUTO}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)
