"""NC1–NC5 interface and recovery tests on simulated HA installations."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

import pytest
from homeassistant.components.persistent_notification import _async_get_or_create_notifications
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import native_profiles as p, native_notice
from custom_components.daikin_cycle_ml.native_archive import recover, offline_config
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_prediction import defer
from tests.test_1086_live_provider import call, P12, V2, blueprint, real_reload  # noqa: F401
from tests.test_1086_nc1_trim_shadow import prepare, TARGET
from tests.test_1086_unattended import enrolled


def forecast(now, low=20.8, high=21.2):
    return {"now": now, "delayed_heat_advice": {
        "model": "measured_heat_arrival", "reference_feasible": True, "modeled_saving": 0.1,
        "starts": [now, now+900], "ends": [now+900, now+3600], "heat_kw": [2, 0],
        "room_low_c": [low, 21], "room_high_c": [high, 21]}}


def test_predictive_window():
    def reason(day, water=None, direction=1):
        return defer(day, water or {}, 2000, 21, .3, 1800, direction)
    assert reason({}) is None
    assert reason({"now": 100}) is None
    assert reason(forecast(2000)) == "predicted_comfort_recovery"
    assert reason(forecast(2000), direction=-1) == "predicted_comfort_recovery"
    assert reason(forecast(2000, 20.6)) is None
    assert reason(forecast(2000, high=21.4), direction=-1) is None
    assert reason(forecast(2000) | {"input_freshness": {"weather": {"status": "cached"}}}) is None
    assert reason({"now": 2000, "actions": [{"kind": "dhw_reheat", "start": 2100, "end": 2600}]}) == "scheduled_reheat_overlap"
    assert reason({"now": 2000, "actions": [{"kind": "dhw_reheat", "start": 3800, "end": 4200}]}) is None
    assert reason({}, {"tank_sample_ts": 2000, "status": "low"}) == "protect_tank_reserve"
    assert reason({}, {"tank_sample_ts": 1879, "status": "low"}) is None
    for start, expected in ((1999, None), (2000, "scheduled_reheat_overlap"), (3800, None)):
        assert reason({}, {"tank_sample_ts": 2000, "scheduled_reheat": {"start_ts": start}}) == expected


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", [P12, V2, "onecta"])
async def test_live_predictor_never_grants_or_delays_return(hass, tmp_path, freezer, monkeypatch, hass_admin_user, backend):
    f = await enrolled(hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend)
    coord = f.runtime.tracker.coordinator
    from custom_components.daikin_cycle_ml import plan_builder

    async def supplied_plan(hass, coordinator, **kwargs):
        return coordinator.day_plan

    # Simulate the forecast provider across the scheduled HA refresh.
    monkeypatch.setattr(plan_builder, "async_refresh", supplied_plan)
    try:
        coord.day_plan = forecast(time.time()+1905)
        await f.next_cycle()
        assert f.runtime.status["reason"] == "predicted_comfort_recovery", f.runtime.status
        assert hass.states.is_state("automation.nc1", "on") and len(f.writes) == 2
        coord.day_plan = forecast(time.time(), 20.1)
        await f.telemetry()
        assert f.runtime.status["phase"] == "sending", f.runtime.status
        await f.observe(f.wanted)
        coord.day_plan = forecast(time.time())
        assert f.runtime.provider.select() is None
        await f.telemetry(room=21)
        assert f.runtime.status["phase"] == "returning"
        await f.observe(f.original)
        assert f.runtime.status["ownership"] == "native"
        await f.command("stop_unattended")
        assert f.runtime.status["ownership"] == "restored"
        assert len(f.writes) == 4 and hass.states.is_state("automation.nc1", "on")
    finally:
        await hass.config_entries.async_unload(f.entry.entry_id)


async def test_completion_and_recovery_notices(hass):
    notifications = _async_get_or_create_notifications(hass)
    key = "dcm_ownership_unit"
    def change(previous, phase, mode="off"):
        return native_notice.report(hass, "unit", previous, dict(phase=phase, mode=mode))
    assert change("unclaimed", "restored") == "restored" and key not in notifications
    assert change("restored", "shadow") == "unclaimed" and key not in notifications
    assert change("unclaimed", "disabled") == "unclaimed" and key not in notifications
    assert change("unclaimed", "active", "act") == "native"
    assert "handoff verified" in notifications[key]["message"]
    assert change("native", "held", "act") == "native"
    assert change("native", "sending") == "recovery"
    assert "could not be verified" in notifications[key]["message"]
    assert change("recovery", "restored") == "restored"
    assert "rollback verified" in notifications[key]["message"]
    for state, phrase in (("imported", "copied"), ("deferred", "deferred"), ("recovery", "storage")):
        p.notice(hass, "second", None, state)
        message = notifications["dcm_preferences_second"]["message"]
        assert phrase in message and "handoff" not in message and "migration" not in message
    p.notice(hass, "second", "recovery", "ready")
    assert "available again" in notifications["dcm_preferences_second"]["message"]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_import_upgrade_and_rollback(hass, tmp_path):
    entry, cycle, config = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        initial = await call(hass, entry, "read_profiles")
        scope = initial["profiles"][p.TRIM]["scope"]
        assert initial["profiles"][p.TRIM]["eligibility"] == "verified_settings"
        def inspect_db(old=False):
            with closing(sqlite3.connect(runtime.journal.path)) as db, db:
                original = recover(db, entry.entry_id, scope)
                assert original["original"] == config
                assert "use_blueprint" not in offline_config(db, entry.entry_id, scope)
                _, raw = json.loads(db.execute("SELECT value_json FROM model_state WHERE key=?", (p.KEY,)).fetchone()[0])
                data = json.loads(raw)
                record = data["profiles"][p.TRIM]
                assert TARGET in record["binding"] and cycle.entity_id in record["binding"]
                if old:
                    del record["binding"]
                    body = encode(data)
                    db.execute("UPDATE model_state SET value_json=? WHERE key=?", (encode([digest(body), body]), p.KEY))
        await hass.async_add_executor_job(inspect_db, True)
        again = await call(hass, entry, "read_profiles")
        assert again["profiles"] == initial["profiles"] and again["revision"] == initial["revision"] + 1
        await hass.async_add_executor_job(inspect_db)
        items, sources = await runtime.inventory(cycle)
        source = sources["automation.nc1"]
        assert p.paired(hass, entry, TARGET)
        source["competing"] = True
        assert p.sources(hass, runtime.journal, cycle, items, sources)[p.TRIM].reason == "competing_reference"
        source["competing"] = False
        sources["automation.other"] = dict(targets=set(), inputs=dict(paused_helper="input_boolean.pause"))
        source["inputs"]["paused_helper"] = "input_boolean.pause"
        assert p.competing("automation.nc1", sources)
        assert not p.paired(hass, entry, "sensor.missing")
        other = er.async_get(hass).async_get_or_create("number", "mqtt", "another",
            config_entry=hass.config_entries.async_get_entry(er.async_get(hass).async_get(TARGET).config_entry_id))
        source["target"] = other.entity_id
        assert p.sources(hass, runtime.journal, cycle, items, {"automation.nc1": source})[p.TRIM].reason == "unverified_device_link"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
