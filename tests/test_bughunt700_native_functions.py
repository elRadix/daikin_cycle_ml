"""Synthetic native function regressions, without equipment or household data."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_dhw_queue as queue
from custom_components.daikin_cycle_ml import native_schedule as schedule
from custom_components.daikin_cycle_ml import native_space, native_tank_curve
from custom_components.daikin_cycle_ml.native_fleet import PREFIX
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.native_provider import Blocked
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_1581_onecta_schedule import real_reload, unit  # noqa: F401
from tests.test_1703_native_queue_protocol import fixture, store


@pytest.mark.parametrize("bad", ["future_forecast", "stale_forecast", "stale_reserve", "future_reserve", "missing_reserve", "missing_schedule"])
def test_early_return_of_moved_schedule_requires_current_forecast_and_reserve(bad):
    now = 100000.0
    plan = {"ts": now, "move_plan": {"stay": False}}
    water = {"status": "enough", "tank_sample_ts": now}
    coordinator = NS(dhw_tank=NS(water_off=lambda now: None, moved=(now + 1800, now + 3600)), dhw_schedule=plan,
                     dhw_usage={"comfort_plan": water})
    assert schedule.regret(coordinator, now)
    if bad == "future_forecast":
        plan["ts"] = now + 1
    elif bad == "stale_forecast":
        plan["ts"] = now - schedule.RECHECK_S
    elif bad == "stale_reserve":
        water["tank_sample_ts"] = now - 121
    elif bad == "future_reserve":
        water["tank_sample_ts"] = now + 1
    elif bad == "missing_reserve":
        del water["tank_sample_ts"]
    else:
        coordinator.dhw_schedule = None
    assert not schedule.regret(coordinator, now)


async def test_pending_manual_schedule_edit_invalidates_old_cloud_proof(hass, unit):  # noqa: F811
    s = unit
    cloud = schedule._cloud(hass, s.tank)
    await schedule._fetch(hass, cloud, s.tank)
    now = time.time()
    assert schedule.proven(hass, s.tank, now)
    # The service event comes before Onecta's async operation finishes, so the
    # old local schedule can still be byte-for-byte identical to cloud proof.
    hass.bus.async_fire("call_service", {"domain": "daikin_onecta", "service": "set_schedule_data",
                                        "service_data": {"entity_id": s.tank}})
    await hass.async_block_till_done()
    assert not schedule.proven(hass, s.tank, now)
    await schedule._fetch(hass, cloud, s.tank)
    assert schedule.proven(hass, s.tank, time.time())


@pytest.mark.parametrize("which", ["tank", "select"])
@pytest.mark.parametrize("kind", ["user", "automation", "retained", "assumed_state", "restored"])
async def test_schedule_readback_is_independent_not_optimistic(hass, unit, which, kind):  # noqa: F811
    entity = getattr(unit, which)
    old = hass.states.get(entity)
    context = Context(user_id="operator") if kind == "user" else (
        Context(parent_id="automation") if kind == "automation" else None)
    attrs = {**old.attributes, **({kind: True} if context is None else {})}
    hass.states.async_set(entity, old.state, attrs, context=context, force_update=True)
    with pytest.raises(Blocked, match=r"target_offline|untrusted_feedback"):
        schedule.observe(hass, unit.tank, unit.select, time.time())


def test_queue_and_confirmation_are_read_from_one_database_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "queue.db"
    row, pending, args = fixture("target")
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        store(writer, row)
        with writer:
            writer.execute("BEGIN IMMEDIATE")
            queue.claim(writer, pending=pending, **args)
            raw = encode(dict(pending, pending=0, count=1, held_since=1011))
            writer.execute("INSERT INTO model_state VALUES(?,?,?)", (PREFIX + HOT, encode([digest(raw), raw]), 1011))
        actual_connect = sqlite3.connect
        calls = []

        def connect(*args, **kwargs):
            connection = actual_connect(*args, **kwargs)

            def trace(statement):
                if statement.startswith("SELECT"):
                    calls.append(statement)
                    if len(calls) == 2:
                        # Commit a later request between two independent reads.
                        with writer:
                            writer.execute("UPDATE model_state SET value_json=? WHERE key=?", (encode({**row, "request_id": "b" * 32}), queue.KEY))
                            changed = encode(dict(pending, binding="new-journal"))
                            writer.execute("UPDATE model_state SET value_json=? WHERE key=?", (encode([digest(changed), changed]), PREFIX + HOT))
            connection.set_trace_callback(trace)
            return connection

        monkeypatch.setattr(queue.sqlite3, "connect", connect)
        found = queue.persisted(NS(path=path))
        assert found["native_applied"] is True and not found.get("native_recovery")
        assert len(calls) == 1


async def test_disabled_tank_probe_does_not_make_feedback_ambiguous(hass):
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "tank")})
    registry = er.async_get(hass)
    target = registry.async_get_or_create("number", "mqtt", "tank_target", config_entry=entry, device_id=device.id)
    real = registry.async_get_or_create("sensor", "mqtt", "active_dhw_setpoint", config_entry=entry, device_id=device.id)
    old = registry.async_get_or_create("sensor", "mqtt", "disabled_dhw_setpoint", config_entry=entry, device_id=device.id,
                                       disabled_by=er.RegistryEntryDisabler.USER)
    assert old.disabled_by
    assert native_tank_curve.reading(hass, target.entity_id) == [real.entity_id]


async def test_split_space_bit_is_not_overruled_by_an_unrelated_platform_mode(hass):
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    unrelated = MockConfigEntry(domain="template")
    unrelated.add_to_hass(hass)
    registry = er.async_get(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "space")})
    bit = registry.async_get_or_create("binary_sensor", "mqtt", native_space.SPACE_BIT, config_entry=mqtt, device_id=device.id)
    peer = registry.async_get_or_create("sensor", "template", native_space.SPACE_MODE, config_entry=unrelated, device_id=device.id)
    hass.states.async_set(bit.entity_id, "off")
    hass.states.async_set(peer.entity_id, "heating")
    assert native_space.heating(hass, bit, hass.states.get(bit.entity_id), time.time()) == "off"

    own = registry.async_get_or_create("sensor", "mqtt", native_space.SPACE_MODE, config_entry=mqtt, device_id=device.id)
    hass.states.async_set(own.entity_id, "heating")
    with pytest.raises(Blocked, match="feedback_disagrees"):
        native_space.heating(hass, bit, hass.states.get(bit.entity_id), time.time())
    hass.states.async_set(own.entity_id, "DHW")
    assert native_space.heating(hass, bit, hass.states.get(bit.entity_id), time.time()) == "off"


def test_no_durable_queue_row_is_not_a_request(tmp_path):
    path = tmp_path / "empty.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    assert queue.persisted(NS(path=path)) is None
