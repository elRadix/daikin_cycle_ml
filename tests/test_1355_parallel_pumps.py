"""Exercise concurrent pump decisions and registry aliases across HA integrations."""
import asyncio

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_fleet import holding, obligations, sweep
from tests.test_1086_fleet import HOT, MILD, PRICE, SUN, make
from tests.test_1086_live_routes import site
from tests.test_1334_adapter_isolation import _device, _role


@pytest.mark.parametrize("name", [HOT, MILD, SUN])
async def test_serial_alias_is_a_veto_only(hass, tmp_path, freezer, name):
    s = await site(hass, tmp_path, freezer, name)
    devices = dr.async_get(hass)
    device_id = er.async_get(hass).async_get("sensor.origin").device_id
    devices.async_update_device(device_id, serial_number="Pump-97")
    peer = _device(hass, "mqtt" if name == SUN else "daikin_onecta", "other-bridge")
    eid = _role(hass, peer, "sensor", "other_reading")
    MockConfigEntry(domain=DOMAIN, data=dict(source_type="monolithic", source_sensor=eid)).add_to_hass(hass)
    devices.async_update_device(peer[1].id, serial_number="pump-97")
    disabled = async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "competing_owner"
    assert not disabled
    devices.async_update_device(peer[1].id, serial_number="pump-52")
    # An unconfigured entry has no registered source or serial to compare.
    MockConfigEntry(domain=DOMAIN, data={}).add_to_hass(hass)
    s.owner.proofs.clear()
    assert await s.scan() == "qualification_required"
    s.certify()
    assert await s.scan() == "disabling"
    assert len(disabled) == 1


async def test_two_pumps_isolate_override_and_handback(hass, tmp_path):
    a, b = tmp_path / "heat", tmp_path / "tank"
    a.mkdir()
    b.mkdir()
    heat = await make(hass, a, MILD)
    tank = await make(hass, b, HOT, entry="two")
    assert heat.journal.entry != tank.journal.entry
    await heat.start()
    await tank.start()
    assert await asyncio.gather(heat.run(), tank.run()) == ["sending", "sending"]
    heat.observe()
    tank.observe()
    assert await asyncio.gather(heat.run(), tank.run()) == ["confirmed", "confirmed"]
    heat.observe("Manual")
    assert await asyncio.gather(heat.run(), tank.run(rollback=True)) == ["manual_takeover", "returning"]
    tank.observe()
    assert await tank.run() == "confirmed"
    assert await tank.run() == "enabling"
    assert await tank.run() == "restored"
    assert await heat.run(rollback=True) == "recovery_required"
    assert len(heat.calls) == 1 and len(tank.calls) == 2
    assert heat.history == ["disable"] and tank.history == ["disable", "enable"]
    assert await hass.async_add_executor_job(holding, heat.journal) == {MILD:True}
    assert await hass.async_add_executor_job(obligations, heat.journal) == {MILD: "recovery"}
    assert await hass.async_add_executor_job(obligations, tank.journal) == {HOT:"restored"}



@pytest.mark.parametrize("first", [SUN, PRICE])
async def test_shared_offset_withdraws_both_requests_until_unambiguous(hass, tmp_path, first):
    peer = PRICE if first == SUN else SUN
    other = tmp_path / "other"
    other.mkdir()
    owner = await make(hass, tmp_path, first)
    rival = await make(hass, other, peer)
    ports = {first: owner, peer: rival}
    profiles = {**owner.profiles, peer: rival.profiles[peer]}
    for _ in range(3):
        states = await sweep(owner.journal, profiles, ports, owner.now)
        assert states[first] == states[peer] == "resource_in_use"
        assert not owner.history and not rival.history
    await owner.start()
    assert await owner.run() == "sending"
    owner.observe()
    assert await owner.run() == "confirmed"
    # A new bid against a held target cannot displace the owner or cause a second change.
    states = await sweep(owner.journal, profiles, ports, owner.now)
    assert states[first] == states[peer] == "resource_in_use"
    assert len(owner.calls) == 1 and not rival.calls
    assert await owner.run(rollback=True) == "returning"
    owner.observe()
    assert await owner.run() == "confirmed"
    assert await owner.run() == "enabling"
    assert await owner.run() == "restored"
    assert len(owner.calls) == 2 and not rival.history
