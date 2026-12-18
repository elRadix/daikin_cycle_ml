"""Offline Home Assistant Core container smoke. All measurements are synthetic."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from homeassistant import config_entries, loader
from homeassistant.const import EVENT_CALL_SERVICE, __version__
from homeassistant.core import HomeAssistant, callback
from homeassistant.setup import async_setup_component

from custom_components.daikin_cycle_ml import ml_shadow
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, DataSnapshot
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_validation
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tools import replay_cop_evidence as replay
from tools import replay_space_heating_v3 as room
from tools.replay_healthy_reference import comparison

SOURCE, POWER = "sensor.test_heat", "sensor.test_power"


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
        await hass.async_start()
        assert hass.is_running
        unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, watch)
        await db.async_initialize()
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
            await tracker._record_temperature_validation(1800, 40, 1800, SOURCE)
        else:
            assert await db.async_get_max_cop_sample_ts(at_or_before=now)
            await tracker._record_temperature_validation(3600, 41, 3600, SOURCE)
        saved = await db.async_get_model_state(ml_shadow.KEY)
        report = ml_shadow.summary(saved)
        assert report["heating"]["reasons"] == {"reported": 1}, report
        assert report["promotion"] == "withheld"
        tank = await db.async_get_model_state(dhw_validation.KEY)
        assert len(tank["paired_probe"].get("rows", [])) == phase - 1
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
        assert __version__ == "2026.12.2"
        return {"ha": __version__, "boot": phase, "synthetic_devices": True, "service_calls": len(calls),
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
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
