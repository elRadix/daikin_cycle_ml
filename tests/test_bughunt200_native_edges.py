"""Native feedback/ownership regressions from rounds 121-140."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import native_dhw_queue as queue
from custom_components.daikin_cycle_ml import native_liveness, native_self_check, native_tank_curve
from custom_components.daikin_cycle_ml.native_fleet import PREFIX, SLOW, State
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_1703_native_queue_protocol import fixture, store


def _device(hass, entry, name):
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("mqtt", name)}, model="ESPAltherma")


def _entity(hass, entry, device, domain, uid):
    return er.async_get(hass).async_get_or_create(
        domain, "mqtt", uid, config_entry=entry, device_id=device.id).entity_id


@pytest.mark.parametrize("context", [Context(user_id="operator"), Context(parent_id="automation")])
async def test_manual_peer_report_cannot_refresh_an_old_heat_pump_reading(hass, freezer, context):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = _device(hass, entry, "esp")
    target = _entity(hass, entry, device, "binary_sensor", "esp_on")
    other = _entity(hass, entry, device, "sensor", "esp_lwt")
    hass.states.async_set(target, "on")
    hass.states.async_set(other, "25")
    freezer.tick(native_liveness.ALIVE_S + 1)
    hass.states.async_set(other, "31", context=context, force_update=True)
    with pytest.raises(Blocked, match="untrusted_feedback"):
        native_liveness.current(hass, target, time.time())
    hass.states.async_set(other, "32", force_update=True)
    assert native_liveness.current(hass, target, time.time())[0].state == "on"


async def test_failsafe_does_not_restore_after_manual_mode_change(hass, monkeypatch):
    change = dict(entity="climate.hp", before="heat", after="off",
                  operation="climate.set_hvac_mode", attribute="hvac_mode")
    state = State("binding", phase="standalone", changes=[change], count=1, last=SLOW)
    runtime = SimpleNamespace(hass=hass, journal=None, entry=SimpleNamespace(entry_id="pump"),
                              supervised={ROOM: 0}, current=lambda: True)
    monkeypatch.setattr(native_self_check, "_held", lambda *_: ("raw", state))
    from tests.test_1334_adapter_isolation import _device as registered_device, _role
    registered = _role(hass, registered_device(hass, "mqtt", "rescue-fixture"), "climate", "hp")
    assert registered == "climate.hp"
    pin = list(native_self_check.identity(hass, registered))
    monkeypatch.setattr(native_self_check, "_pinned", lambda *_: [pin])
    returning = Mock()
    monkeypatch.setattr(native_self_check, "_returning", returning)
    calls = async_mock_service(hass, "climate", "set_hvac_mode")
    hass.states.async_set("climate.hp", "cool")
    assert not await native_self_check.rescue(runtime, "lost")
    returning.assert_not_called()
    assert not calls
    hass.states.async_set("climate.hp", "off")
    assert await native_self_check.rescue(runtime, "lost")
    assert len(calls) == 1 and calls[0].data["hvac_mode"] == "heat"


@pytest.mark.parametrize("case", ["other_device", "disabled", "unavailable"])
async def test_ram_tank_return_only_uses_its_own_available_button(hass, case):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = _device(hass, entry, "first")
    target = _entity(hass, entry, device, "number", "esp_dhw_target")
    other = _device(hass, entry, "second") if case == "other_device" else device
    button = _entity(hass, entry, other, "button", "esp_dhw_target_restore")
    if case == "disabled":
        er.async_get(hass).async_update_entity(button, disabled_by=er.RegistryEntryDisabler.USER)
    # unknown is the valid unpressed button state; unavailable is not.
    hass.states.async_set(button, "unavailable" if case == "unavailable" else "unknown")
    with pytest.raises(Blocked, match="restore_unavailable"):
        native_tank_curve.restore_call(hass, target)


async def test_ram_tank_has_no_restore_without_a_registered_button(hass):
    with pytest.raises(Blocked, match="restore_unavailable"):
        native_tank_curve.restore_call(hass, "number.unregistered")
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = _device(hass, entry, "first")
    target = _entity(hass, entry, device, "number", "esp_dhw_target")
    with pytest.raises(Blocked, match="restore_unavailable"):
        native_tank_curve.restore_call(hass, target)


async def test_ram_tank_return_accepts_unpressed_own_button(hass):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = _device(hass, entry, "first")
    target = _entity(hass, entry, device, "number", "esp_dhw_target")
    button = _entity(hass, entry, device, "button", "esp_dhw_target_restore")
    hass.states.async_set(button, "unknown")
    assert native_tank_curve.restore_call(hass, target) == {"entity_id": button}


def test_persisted_queue_does_not_certify_an_unsent_claim_as_return(tmp_path):
    path = tmp_path / "queue.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        row, pending, args = fixture("switch")
        store(db, row)
        db.execute("BEGIN IMMEDIATE")
        queue.claim(db, pending=pending, **args)
        # A pre-send fence rejects the pending effect before any device write.
        state = dict(pending, pending=0, count=0, changes=[])
        queue.note(db, pending, state, 1011)
        raw = encode(state)
        db.execute("INSERT INTO model_state VALUES(?,?,?)",
                   (PREFIX + HOT, encode([digest(raw), raw]), 1011))
    recovered = queue.persisted(SimpleNamespace(path=path))
    assert recovered["native_recovery"] is True
    assert not recovered.get("native_returned")


@pytest.mark.parametrize("evidence", ["user", "parent", "retained", "assumed_state", "restored"])
async def test_onecta_quota_requires_real_cloud_report(hass, evidence):
    from custom_components.daikin_cycle_ml import native_schedule

    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "account")})
    registry = er.async_get(hass)
    tank = registry.async_get_or_create("water_heater", "daikin_onecta", "tank",
                                       config_entry=entry, device_id=device.id).entity_id
    assert native_schedule.left(hass, tank, time.time()) is None
    counter = registry.async_get_or_create("sensor", "daikin_onecta", "quota",
                                          config_entry=entry, device_id=device.id,
                                          translation_key="ratelimitremainingday").entity_id
    context = Context(user_id="user") if evidence == "user" else (
        Context(parent_id="automation") if evidence == "parent" else None)
    attrs = {evidence: True} if context is None else {}
    hass.states.async_set(counter, "100", attrs, context=context)
    assert native_schedule.left(hass, tank, time.time()) is None
    hass.states.async_set(counter, "not a number", force_update=True)
    assert native_schedule.left(hass, tank, time.time()) is None
    hass.states.async_set(counter, "50", force_update=True)
    assert native_schedule.left(hass, tank, time.time()) == 50
