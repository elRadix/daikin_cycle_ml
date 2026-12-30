"""Synthetic heater-bit replay from the public inline ETVX telemetry shape."""
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml.binary_sensor import _is_buh_active
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.sensor import _attrs_runtime_buh_today_s, _value_runtime_buh_today_s

FIXTURE = Path(__file__).parent / "fixtures/states/espaltherma_v2_etvx12s23.json"

@pytest.mark.asyncio
@pytest.mark.parametrize("ghost", [True, False], ids=["zero-flow-no-rise", "flow-positive-rise"])
async def test_inline_buh_runtime_tracks_evidence_not_board_request(hass, ghost):
    entry = MagicMock()
    source = json.loads(FIXTURE.read_text())
    entry.data = {"source_sensor": source["entity_id"], "model": "ETVX12S23EJ6V"}
    entry.options = {}
    coord = DaikinCycleMLCoordinator(hass, entry)
    baseline = dict(source["attributes"], **{"Unit Model": "ETVX12S23EJ6V"})
    report = dict(baseline)
    report.update({"BUH Step1": "ON", "BUH Step2": "OFF", "I/U Thermostat ON/OFF": "OFF"})
    # The ghost path keeps a fresh stuck request after the thermostat stops.
    # The control path has a definite hydraulic rise with real circulation.
    if ghost:
        report.update({"INV frequency (rps)": 0, "Flow sensor (l/min)": 0,
                       "Water pump operation": "OFF",
                       "Leaving water temp. after BUH (R2T)": 32})
    else:
        report.update({"Leaving water temp. after BUH (R2T)": 35.5})
    with freeze_time("2026-12-22 12:00:00", real_asyncio=True) as clock:
        hass.states.async_set(source["entity_id"], "Online", baseline)
        await coord._async_update_data()
        for i in range(7):
            clock.tick(30)
            hass.states.async_set(source["entity_id"], "Online", report, force_update=True)
            snap = await coord._async_update_data()
        total = coord._buh_total_s
        print("ghost", ghost, "source_age", snap.last_sample_ts - snap.last_success_ts,
              "buh_s", total, "buh_active", _is_buh_active(snap, coord),
              "mode", snap.mode, "state", snap.state, "missing", snap.missing_attrs)
    assert snap.last_sample_ts == snap.last_success_ts
    assert total == (0.0 if ghost else 210.0)
    assert _is_buh_active(snap, coord) is True
    assert coord._event_hours  # conservative report/COP event exclusion stays raw


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "expect_skipped"),
    [
        ("canonical", True), ("equipment_runtime", True), ("auto", True), ("other_model", False), ("missing_model", False),
        ("contradictory_model", False), ("buffer", False), ("missing_point", False), ("non_numeric", False),
        ("stale_transition", False), ("no_recent_flow", False), ("protecting", False),
        ("during_defrost", False), ("recent_defrost", False), ("meter", False),
        ("custom_map", False), ("mode_switch", False), ("positive_flow_no_lift", False), ("outage", False),
    ],
)
async def test_inline_stopped_runtime_requires_exact_current_ha_evidence(hass, case, expect_skipped):
    entry = MagicMock()
    source = json.loads(FIXTURE.read_text())
    entry.data = {"source_sensor": source["entity_id"], "model": "ETVX12S23EJ6V"}
    entry.options = {}
    coord = DaikinCycleMLCoordinator(hass, entry)
    baseline = dict(source["attributes"])
    report = dict(baseline)
    report.update({"BUH Step1": "ON", "BUH Step2": "ON", "I/U Thermostat ON/OFF": "OFF",
                   "INV frequency (rps)": 0, "Flow sensor (l/min)": 0, "Water pump operation": "OFF",
                   "Leaving water temp. after BUH (R2T)": 32})
    if case == "equipment_runtime":
        report["Stats: Backup heater today (min)"] = 1.5
    elif case == "auto":
        coord.source_type = "auto"
    elif case == "other_model":
        report["Unit model"] = "ETVX12S23EA6V"
    elif case == "missing_model":
        report.pop("Unit model")
    elif case == "contradictory_model":
        report["Indoor Unit Model"] = "ECH2O"
    elif case == "buffer":
        report["Temperature after buffer"] = 32
    elif case == "missing_point":
        report.pop("Leaving water temp. after BUH (R2T)")
    elif case == "non_numeric":
        report["Leaving water temp. before BUH (R1T)"] = "not a measurement"
    elif case == "protecting":
        report["Freeze Protection"] = "ON"
    elif case == "during_defrost":
        report["Defrost Operation"] = "ON"
    elif case == "meter":
        coord.buh_power_sensor = "sensor.backup_meter"
        hass.states.async_set("sensor.backup_meter", "2400", {"unit_of_measurement": "W"})
    elif case == "custom_map":
        entry.data["attribute_map"] = {"unrelated": "alternative"}
    elif case == "mode_switch":
        report["3way valve(On:DHW_Off:Space)"] = "ON"
    elif case == "positive_flow_no_lift":
        report["Flow sensor (l/min)"] = 12.9
        report["Water pump operation"] = "ON"
    skip_receipts = []
    original_skip = coord._skip_inline_buh_runtime

    def observe_skip(*args, **kwargs):
        result = original_skip(*args, **kwargs)
        skip_receipts.append(result)
        return result

    coord._skip_inline_buh_runtime = observe_skip
    with freeze_time("2026-12-22 12:00:00", real_asyncio=True) as clock:
        hass.states.async_set(source["entity_id"], "Online", report if case == "no_recent_flow" else baseline)
        await coord._async_update_data()
        if case == "recent_defrost":
            coord._last_defrost_end_ts = time.time()
        elif case == "outage":
            clock.tick(15)
            assert hass.states.async_remove(source["entity_id"])
            await coord._async_update_data()
        clock.tick(121 if case == "stale_transition" else 30)
        hass.states.async_set(source["entity_id"], "Online", report, force_update=True)
        snap = await coord._async_update_data()
    assert snap.last_sample_ts == snap.last_success_ts
    assert _is_buh_active(snap, coord) is True  # public raw-bit sensor stays unchanged
    assert skip_receipts[-1] is expect_skipped
    # Loss of interval continuity is independent of the stopped-loop veto.
    assert coord._buh_total_s == (0 if expect_skipped or case in {"stale_transition", "outage"} else 30)
    if case == "equipment_runtime":
        totals = _attrs_runtime_buh_today_s(snap, coord)
        assert _value_runtime_buh_today_s(snap, coord) == totals["total_s"] == 90
        assert totals["computed_total_s"] == 0
    assert coord._buh_step1_s == coord._buh_step2_s == coord._buh_total_s
    if case in {"during_defrost", "recent_defrost"}:
        assert coord._buh_defrost_s == coord._buh_total_s == 30


@pytest.mark.asyncio
async def test_real_ha_preserves_transition_from_possible_active_heater_and_requires_new_frame(hass):
    entry = MagicMock()
    source = json.loads(FIXTURE.read_text())
    entry.data = {"source_sensor": source["entity_id"], "model": "ETVX12S23EJ6V"}
    entry.options = {}
    coord = DaikinCycleMLCoordinator(hass, entry)
    baseline = {**source["attributes"], "BUH Step1": "ON"}
    stopped = {**baseline, "I/U Thermostat ON/OFF": "OFF", "INV frequency (rps)": 0,
               "Flow sensor (l/min)": 0, "Water pump operation": "OFF",
               "Leaving water temp. after BUH (R2T)": 32}
    with freeze_time("2026-12-22 12:00:00", real_asyncio=True) as clock:
        hass.states.async_set(source["entity_id"], "Online", baseline)
        await coord._async_update_data()

        clock.tick(30)
        hass.states.async_set(source["entity_id"], "Online", stopped, force_update=True)
        await coord._async_update_data()
        assert coord._buh_total_s == 30

        clock.tick(30)
        await coord._async_update_data()  # repeated poll has no new source receipt
        assert coord._buh_total_s == 60

        clock.tick(30)
        hass.states.async_set(source["entity_id"], "Online", stopped, force_update=True)
        await coord._async_update_data()
        assert coord._buh_total_s == 60
