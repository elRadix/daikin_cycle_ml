"""Offline cold detector replay and hybrid compressor handoff regressions."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_COP, ATTR_DEFROST_OPERATION, ATTR_FLOW_SENSOR, ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE, ATTR_OUTDOOR_AIR_R1T, ATTR_WATER_PUMP_OPERATION,
)
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector


def sample(speed=30, pump="ON", cop=3, defrost=False, mode="Heating", outdoor=-4):
    return {ATTR_INV_FREQUENCY_RPS: speed, ATTR_IU_OPERATION_MODE: mode,
            ATTR_WATER_PUMP_OPERATION: pump, ATTR_COP: cop, ATTR_FLOW_SENSOR: 10,
            ATTR_DEFROST_OPERATION: defrost, ATTR_OUTDOOR_AIR_R1T: outdoor}


@pytest.mark.parametrize("held_cop", [False, True])
def test_cold_hybrid_day_keeps_real_gas_handoffs_and_defrost_holds(held_cop):
    d = CycleDetector({}, dhw_present=False)
    closed = []
    defrost_holds = starts = 0
    start = 1_768_521_600
    for i in range(24 * 120):
        hour, tick = divmod(i, 120)
        stage = "gas" if tick < 30 else "hp" if tick < 90 else "mixed" if tick < 108 else "defrost" if tick < 116 else "resume"
        hp = stage in ("hp", "mixed", "resume")
        boiler = stage in ("gas", "mixed", "defrost")
        now = start + i * 30
        rec = d.update(sample(55.0 if hp else 0.0, cop=3.0 if hp or held_cop else 0.0,
                              defrost=stage == "defrost", outdoor=(-8, -3, -6)[hour // 8]),
                       now, power_w=1300.0 if hp else None,
                       boiler_active=boiler, boiler_heat_active=boiler)
        if rec:
            closed.append((stage, rec["ended_by"], rec["boiler_heat_samples"]))
        if tick == 115:
            defrost_holds += int(d.state == "running")
        if tick == 30:
            starts += int(d.snapshot()["start_ts"] == now)
    assert closed == [("gas", "boiler", 18)] * 23
    assert defrost_holds == starts == 24


@pytest.mark.parametrize("pump", ["ON", "OFF"])
def test_cofire_counts_even_with_pump_off(pump):
    d = CycleDetector()
    assert d.update(sample(), 1000) is None
    assert d.update(sample(pump=pump), 1030,
                    boiler_active=True, boiler_heat_active=True) is None
    cycle = d.update(sample(0, cop=0), 1060)
    assert cycle is not None
    assert (cycle["boiler_contribution_samples"], cycle["boiler_heat_samples"]) == (1, 1)


def test_confirming_split_books_cofire_on_the_new_segment():
    d = CycleDetector()
    d.update(sample(), 1000)
    d.update(sample(mode="DHW"), 1030)
    heat = d.update(sample(mode="DHW"), 1090, boiler_active=True, boiler_dhw_active=True)
    dhw = d.update(sample(0, cop=0, mode="DHW"), 1120)
    assert heat is not None and dhw is not None
    assert heat["ended_by"] == "split" and dhw["continued"]
    assert (heat["boiler_dhw_samples"], dhw["boiler_dhw_samples"]) == (0, 1)
    assert (heat["boiler_contribution_samples"], dhw["boiler_contribution_samples"]) == (0, 1)


@pytest.mark.parametrize("held_cop", [0.0, 3.0])
def test_cold_boiler_only_defrost_hold_times_out_without_fake_restarts(held_cop):
    d = CycleDetector()
    assert d.update(sample(), 1000) is None
    stopped = sample(0, "OFF", held_cop, True)
    results = [c for t in range(1030, 2350, 30) if
               (c := d.update(stopped, t, boiler_active=True, boiler_heat_active=True))]
    assert len(results) == 1 and d.state == "idle"
    assert (results[0]["ended_by"], results[0]["defrost_s"]) == ("boiler", 1200)


@pytest.mark.parametrize(("speed", "power", "boiler", "running"), [
    (None, None, True, True),  # unknown speed still uses flow and COP
    (0, 1200, True, True),     # high electrical power still proves activity
    (0, None, False, True),    # non-hybrid detection unchanged
    (0, None, True, False),    # gas plus explicit zero, stale flow and COP
])
def test_hybrid_stop_does_not_remove_other_compressor_evidence(speed, power, boiler, running):
    d = CycleDetector()
    assert d.update(sample(speed), 1000, power_w=power, boiler_active=boiler) is None
    assert (d.state == "running") is running
