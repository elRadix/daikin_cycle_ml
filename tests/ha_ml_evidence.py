"""Offline Home Assistant Core container smoke. All measurements are synthetic."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from homeassistant import config_entries, loader
from homeassistant.components.recorder import statistics
from homeassistant.const import EVENT_CALL_SERVICE, __version__
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.recorder import async_initialize_recorder, get_instance
from homeassistant.setup import async_setup_component

from custom_components.daikin_cycle_ml import energy_statistics, ml_shadow, savings_tracker, solar_tracker
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, DataSnapshot
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_validation
from custom_components.daikin_cycle_ml.engine.timer_health import latest_source_report
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tools import replay_cop_evidence as replay
from tools import replay_space_heating_v3 as room
from tools.replay_healthy_reference import comparison

SOURCE, POWER = "sensor.test_heat", "sensor.test_power"
TANK = "sensor.test_tank"


async def record_paired_probe(hass, tracker, phase):
    """Use a synthetic combined report with the actual matching HA receipt."""
    tick = phase * 1800.0
    primary = 39 + phase
    hass.states.async_set(TANK, "online", {
        "Unit model": "ETVX12S23EJ6V", ATTR_DHW_TANK_TEMP: primary,
        "2nd Domestic hot water temperature": 46,
    }, timestamp=tick)
    receipt = latest_source_report(hass.states, (TANK,))
    assert receipt == tick
    await tracker._record_temperature_validation(tick, primary, receipt, TANK)


def recorded():
    hours = replay.archive_hours()
    result = replay.report(hours)["heating"]["hourly_blend"]
    paired = result["all_supported"]
    assert paired["paired_hours"] == 101
    assert paired["paired_candidate"]["mae"] < paired["paired_planner_hourly"]["mae"]
    assert paired["paired_candidate"]["mae"] < result["persistence_only"]["mae"]
    return result, replay.forward_checks(hours)


async def check_hourly_restart(db, phase):
    # A separate synthetic stream checks persistence through the real HA database.
    key = "test.hourly_restart"
    ledger = await db.async_get_model_state(key) or {}
    hourly = ml_shadow.hourly
    if phase == 2:
        assert ledger["pending"]["target"] == 65 and ledger["pending"]["blend"] is not None
    for hour in (range(65) if phase == 1 else [65]):
        for sec in range(0, 3600, 300):
            hourly.observe(ledger, {"ts": hour*3600+sec, "mode": "heating", "cop": 3+hour%3/10,
                                    "outdoor": 4+hour%4}, "reported")
    await db.async_set_model_state(key, ledger)
    result = hourly.summary(ledger)
    assert result["calibration_pairs"] == 16 and result["paired_hours"] == phase-1
    return result


async def check_recorder(hass, db, phase):
    """Use HA's real metadata manager, hourly changes and startup refreshes."""
    hour = dt.timedelta(hours=1)
    hp, pv = "test:heat_pump", "test:solar"
    if phase == 1:
        start = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) - 3 * hour
        await db.async_set_model_state("test.recorder", {"start": start.timestamp()})
        for sid, unit, step in ((hp, "Wh", 1500), (pv, "kWh", 2)):
            statistics.async_add_external_statistics(
                hass, {"source": "test", "statistic_id": sid, "name": sid, "has_sum": True,
                       "mean_type": statistics.StatisticMeanType.NONE, "unit_class": "energy",
                       "unit_of_measurement": unit},
                [{"start": start + i * hour, "sum": i * step, "state": i * step} for i in range(3)],
            )
        await get_instance(hass).async_block_till_done()
    else:
        saved = await db.async_get_model_state("test.recorder")
        start = dt.datetime.fromtimestamp(saved["start"], dt.UTC)
    before = time.monotonic()
    rows = await energy_statistics._hourly(hass, [hp, pv, "test:missing"], start + hour, start + 3 * hour)
    elapsed = time.monotonic() - before
    for sid, value in ((hp, 1.5), (pv, 2.0)):
        assert rows[sid] == {(start + i * hour).timestamp(): value for i in (1, 2)}, rows
    assert "test:missing" not in rows
    fixture = SimpleNamespace(hass=hass, db=db, entry=SimpleNamespace(entry_id="test_home"),
                              options={}, async_update_listeners=lambda: None,
                              energy_setup={"lines": {"heat_pump_meter": {"entity": hp},
                                                      "solar": {"entities": [pv]}}})
    result = {"boot": phase, "hourly_ms": round(elapsed * 1000, 2), "kwh": rows}
    for setup in (savings_tracker.async_setup_savings, solar_tracker.async_setup_solar):
        before = time.monotonic()
        stop = await setup(hass, fixture)
        result[setup.__name__ + "_ms"] = round((time.monotonic() - before) * 1000, 2)
        assert stop is not None
        stop()
    return result


async def run(folder: str, phase: int):
    hass = HomeAssistant(folder)
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await hass.config_entries.async_initialize()
    db = CycleDB(Path(folder) / "measurements.db")
    calls = []

    @callback
    def watch(event):
        calls.append(event.data["domain"])

    try:
        assert await async_setup_component(hass, "homeassistant", {})
        async_initialize_recorder(hass)
        assert await async_setup_component(hass, "recorder", {"recorder": {"commit_interval": 0}})
        await hass.async_start()
        assert hass.is_running
        unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, watch)
        await db.async_initialize()
        evidence = await check_recorder(hass, db, phase)
        from ha_emhass_smoke import exercise
        emhass = await exercise(hass, folder, phase)
        coord = object.__new__(DaikinCycleMLCoordinator)
        coord.hass = hass
        coord.db = db
        coord.entry = SimpleNamespace(entry_id="test_home")
        coord.power_sensor = POWER
        coord._last_cop_sample_ts = 0
        coord._cop_sample_seed_done = False
        attrs = {"Leaving water temp. before BUH (R1T)": 34, "Inlet water temp.(R4T)": 29,
                 "Outdoor air temp.(R1T)": 5, "Flow sensor (l/min)": 14,
                 "INV frequency (rps)": 31, "Unit model": "ETVX12S23EJ6V",
                 "2nd Domestic hot water temperature": 46}
        hass.states.async_set(SOURCE, "online", attrs)
        hass.states.async_set(POWER, "1200", {"unit_of_measurement": "W"})
        await hass.async_block_till_done()
        now = time.time()
        tracker = DhwUsage(hass, coord)
        if phase == 1:
            snap = DataSnapshot(mode="heating", state="running", attrs=dict(hass.states.get(SOURCE).attributes),
                                last_success_ts=now, source_entity_ids=(SOURCE,), cop=3.8,
                                cop_source="computed_power_meter", power_w=coord._read_power_w())
            await coord._maybe_collect_cop_sample(now, snap)
            assert coord._last_cop_sample_ts == now
        else:
            assert await db.async_get_max_cop_sample_ts(at_or_before=now)
        await record_paired_probe(hass, tracker, phase)
        saved = await db.async_get_model_state(ml_shadow.KEY)
        report = ml_shadow.summary(saved)
        assert report["heating"]["reasons"] == {"reported": 1}, report
        assert report["promotion"] == "withheld"
        tank = await db.async_get_model_state(dhw_validation.KEY)
        paired = tank["paired_probe"]
        assert len(paired.get("rows", [])) == phase - 1
        assert paired["pending"]["due"] == (phase + 1) * 1800
        if phase == 2:
            assert paired["rows"] == [{"at": 3600.0, "delta": 1.0, "group": 1}]
        archive, forward = await hass.async_add_executor_job(recorded)
        restarted = await check_hourly_restart(db, phase)
        await hass.async_block_till_done()
        unsub()
        assert not calls, calls
        indoor = room.evaluate(room.synthetic())
        assert indoor["unsupported"]["paired_slots"] == 0
        assert all(indoor[k]["paired_slots"] == 8 for k in room.SUPPORTED_EMITTERS)
        drift = comparison()
        assert drift["recorded_real_home_metrics"] is None
        assert __version__ == os.environ.get("DCM_EXPECTED_HA", "2026.12.2")
        return {"emhass": emhass, "recorder": evidence, "ha": __version__, "boot": phase, "synthetic_devices": True, "service_calls": len(calls),
                "cop": report, "tank_pairs": phase - 1,
                "recorded_archive": archive, "recorded_forward": forward,
                "synthetic_hourly_restart": restarted,
                "synthetic_room": {k: v["with_fallback"] for k, v in indoor.items()},
                "synthetic_drift": drift["methods"]}
    finally:
        await db.async_close()
        await hass.async_stop(force=True)


def main():
    directory, phase = sys.argv[1:]
    result = asyncio.run(run(directory, int(phase)))
    from ha_installed import boot
    result["installed"] = boot(Path(directory) / "installed", int(phase))
    result["upgrades"] = {
        tag: [boot(Path(directory) / tag, step, tag) for step in ((1,) if phase == "1" else (2, 3))]
        for tag in ("v1.41.1", "v2.0.0-beta.8")
    }
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
