"""#1513: a hybrid on underfloor heating had 0 valid days for its heat loss.

Replay of the reported diagnostics (EVLQ08CV3 through the P1/P2 bridge, no
tank, 1.42.1). The unit heated on 16, 17 and 22 December, but 53 280, 70 890
and 62 521 of 86 400 s counted as measured. The seconds with the gas boiler
on, and those with the heating flag off while the pump kept running, were left
out. 18 to 20 December (heating off all day, fully measured) read "measured
less than 90 %", and 21 December counted as valid without any heat.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_COMPRESSOR_ON_P1P2,
    ATTR_DHW_TANK_TEMP,
    ATTR_FLOW_SENSOR,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_OPERATION_MODE,
    CONF_DHW_PRESENT,
    DHW_PRESENT_NEVER,
)
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine import p1p2
from tests.test_495_building_day import HEAT
from tests.test_c5_coordinator_methods import _bare

STATES = {e: s["state"] for e, s in json.loads(
    (Path(__file__).parent / "fixtures/p1p2/evlq08cv3_hybrid_hc.json").read_text())["states"].items()}
KW = 4.186 / 60.0


def _bridge(**roles):
    """The bridge's own attributes, with the given roles set to a value."""
    # this dump has no compressor frequency; the reporter's bridge does
    mapping = {"compressor_hz": "sensor.hc_mode_compressor_rpm", **p1p2.detect(STATES).mapping}
    states = {**STATES, **{mapping[k]: str(v) for k, v in roles.items()}}
    return p1p2.resolve(mapping, states.get)


def _day(*parts, hybrid=True):
    """One day through the coordinator: (seconds, bridge roles) per part."""
    c = _bare()
    c.indoor_temp_entity = None
    c.hass = SimpleNamespace(states=SimpleNamespace(get=lambda _e: None))
    for seconds, roles in parts:
        read = _bridge(**roles)
        attrs = read.attrs
        c._source_resolution = {"no_tank": read.no_tank}
        c.data = SimpleNamespace(is_hybrid=hybrid, is_bivalent=not hybrid,
                                 boiler_heat_active=attrs["Boiler Operation Demand"] == "ON")
        c._tick_building(attrs, seconds)
    return {**bd.day_fields({"building": c._building_acc}), "outdoor_mean": 8.3, "day_len_s": 86400}


RUN = {"compressor_on": "on", "compressor_hz": 54, "op_heating": "on", "gasboiler_active": "off",
       "flow": 18, "leaving_r1t": 29.0, "leaving_r2t": 29.0, "inlet_r4t": 26.0}
IDLE = {**RUN, "compressor_on": "off", "compressor_hz": 0, "flow": 0}
BOILER = {**IDLE, "gasboiler_active": "on", "flow": 17, "leaving_r1t": 26.0, "leaving_r2t": 32.0}


def test_boiler_time_counts_with_its_heat():
    # 22 December: 62 521 s counted, the other 23 879 s had the boiler on
    day = _day((18661, RUN), (43860, IDLE), (23879, BOILER))
    assert day["heat_sh_s"] == 86400 and day["heat_lost_s"] == {"boiler": 0, "mode": 0, "reading": 0}
    heat = (18 * 3 * 18661 + 17 * 6 * 23879) * KW / 3600
    assert day["heat_sh_signed_kwh"] == pytest.approx(heat, abs=0.01)
    point, why = hl.day_point(day)
    assert why is None and point["p_w"] == pytest.approx(heat * 1e6 / 86400 * 3.6, abs=1)


def test_pump_running_between_runs_counts():
    # 16 December: 33 120 s with the heating flag off and the pump still running
    pause = {**IDLE, "op_heating": "off", "flow": 12, "leaving_r1t": 26.2, "leaving_r2t": 26.2}
    day = _day((46128, RUN), (7152, IDLE), (33120, pause))
    assert day["heat_sh_s"] == 86400 and hl.day_point(day)[1] is None
    assert day["heat_sh_signed_kwh"] == pytest.approx((18 * 3 * 46128 + 12 * 0.2 * 33120) * KW / 3600, abs=0.01)


def test_boiler_heat_that_is_not_in_the_measurement_stays_out():
    lost = {"boiler": 600, "mode": 0, "reading": 0}
    # an external boiler next to a heat pump: after the unit's own sensors
    outside = _day((600, BOILER), hybrid=False)
    assert outside["heat_sh_s"] == 0 and outside["heat_lost_s"] == lost
    # a hybrid whose water after the boiler is not read
    acc = bd.new_acc()
    before = {k: v for k, v in _bridge(**BOILER).attrs.items() if k != ATTR_LEAVING_WATER_AFTER_BUH}
    assert ATTR_LEAVING_WATER_BEFORE_BUH in before
    bd.tick(acc, before, dt_s=600, indoor=21.0, indoor_src="sensor", sun_elevation=None,
            boiler=True, boiler_in_loop=True)
    assert acc["heat_sh_s"] == 0 and bd.day_fields({"building": acc})["heat_lost_s"] == lost


@pytest.mark.parametrize(("change", "counts"), [
    ({ATTR_COMPRESSOR_ON_P1P2: "OFF"}, True),
    ({ATTR_INV_FREQUENCY_RPS: 0.0}, True),
    ({ATTR_COMPRESSOR_ON_P1P2: "ON"}, False),               # a run of an unknown kind
    ({ATTR_INV_FREQUENCY_RPS: 30.0}, False),
    ({}, False),                                            # compressor not known
    ({ATTR_INV_FREQUENCY_RPS: 0.0, ATTR_DHW_TANK_TEMP: 48.0}, False),   # maybe to the tank
    ({ATTR_INV_FREQUENCY_RPS: 0.0, ATTR_DHW_TANK_TEMP: 48.0, ATTR_3WAY_VALVE: "OFF"}, True),
    # a reading that is not there says nothing about the compressor
    ({ATTR_COMPRESSOR_ON_P1P2: "unknown"}, False),
    ({ATTR_COMPRESSOR_ON_P1P2: "unavailable"}, False),
    ({ATTR_COMPRESSOR_ON_P1P2: "garbage"}, False),
    ({ATTR_COMPRESSOR_ON_P1P2: "unknown", ATTR_INV_FREQUENCY_RPS: 0.0}, True),
    ({ATTR_COMPRESSOR_ON_P1P2: "ON", ATTR_INV_FREQUENCY_RPS: 0.0}, False),
])
def test_mode_off_counts_only_when_the_water_goes_to_the_house(change, counts):
    off = {**HEAT, ATTR_OPERATION_MODE: "Off", ATTR_IU_OPERATION_MODE: None, **change}
    assert (bd.space_heat_kw(off, no_tank=True) is not None) is counts


@pytest.mark.parametrize("mode", ["Off", "DHW"])            # DHW: the mode that stays after a tank run (#582)
@pytest.mark.parametrize(("valve", "counts"), [
    ("OFF", True), (False, True), (0, True), ("0", True),
    ("ON", False), (None, False), ("unknown", False), ("unavailable", False), ("garbage", False),
])
def test_a_tank_needs_a_valve_that_says_space(mode, valve, counts):
    view = {**HEAT, ATTR_OPERATION_MODE: "Off", ATTR_IU_OPERATION_MODE: mode, ATTR_INV_FREQUENCY_RPS: 0.0,
            ATTR_DHW_TANK_TEMP: 48.0, ATTR_3WAY_VALVE: valve}
    assert (bd.space_heat_kw(view) is not None) is counts


PAUSE = {**IDLE, "op_heating": "off", "flow": 12, "leaving_r1t": 29.0, "leaving_r2t": 29.0}


@pytest.mark.parametrize(("roles", "counts"), [
    ({}, True),                                                                 # this unit has no tank
    ({"dhw_tank_installed": "on", "dhw_tank": 48, "threeway_valve": "off"}, True),
    ({"dhw_tank_installed": "on", "dhw_tank": 48, "threeway_valve": "unavailable"}, False),
    ({"dhw_tank_installed": "on", "dhw_tank": "unavailable", "threeway_valve": "unavailable"}, False),
    ({"dhw_tank_installed": "unavailable", "dhw_tank": "unavailable", "threeway_valve": "unavailable"}, False),
    ({"dhw_tank_installed": "off", "dhw_tank": "unavailable", "threeway_valve": "unavailable"}, True),
])
def test_an_unreadable_tank_is_not_a_unit_without_a_tank(roles, counts):
    day = _day((600, {**PAUSE, **roles}))
    assert day["heat_sh_s"] == (600 if counts else 0)


def test_the_user_can_say_there_is_no_tank():
    c = _bare()
    assert c._surely_no_tank() is False
    c.options = {CONF_DHW_PRESENT: DHW_PRESENT_NEVER}
    assert c._surely_no_tank() is True


def test_seconds_that_were_not_measured_have_a_cause():
    acc = bd.new_acc()
    for view in ({**HEAT, ATTR_FLOW_SENSOR: None},
                 {**HEAT, ATTR_OPERATION_MODE: "Cooling", ATTR_IU_OPERATION_MODE: "Cooling"}):
        bd.tick(acc, view, dt_s=60, indoor=21.0, indoor_src="sensor", sun_elevation=None)
    assert bd.day_fields({"building": acc})["heat_lost_s"] == {"boiler": 0, "mode": 60, "reading": 60}


# day, outdoor, indoor, drift, signed heat, measured seconds: from the diagnostics
OFF_DAYS = [
    ("2026-12-18", 9.4, 19.84, -1.8, None, 86339),
    ("2026-12-19", 9.5, 18.25, -1.5, None, 86399),
    ("2026-12-20", 7.5, 16.79, -1.3, None, 86399),
    ("2026-12-21", 7.9, 15.59, -1.0, -0.011, 86400),
]


@pytest.mark.parametrize("cap", [None, 1.16])
def test_days_with_the_heating_off(cap):
    for _day_key, out, room, drift, heat, seconds in OFF_DAYS:
        row = {"outdoor_mean": out, "indoor_mean": room, "indoor_drift": drift, "heat_sh_signed_kwh": heat,
               "heat_sh_s": seconds, "heat_off_s": seconds if heat is None else seconds - 60}
        assert hl.day_point(row, cap) == (None, "no_heat")


@pytest.mark.parametrize(("previous_on", "now_on", "hybrid", "covered"), [
    (False, True, False, False),  # newly active external boiler is outside the measurement
    (True, False, False, True),  # next space-heating observation must not inherit the boiler flag
    (False, True, True, True),  # the integral hybrid does have its own post-boiler reading
])
def test_building_uses_this_tick_boiler_layout(previous_on, now_on, hybrid, covered):
    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    c = _bare()
    c.hass = SimpleNamespace(states=SimpleNamespace(get=lambda _e: None))
    c._last_runtime_tick_ts = 1797000000.
    c._source_fresh_s = c._outdoor_s = c._outdoor_sum = 0.
    c._outdoor_min = c._outdoor_max = None
    read = _bridge(**(BOILER if now_on else RUN))
    c._source_resolution = {"no_tank": read.no_tank}
    c.data = DataSnapshot(is_hybrid=hybrid, is_bivalent=not hybrid, boiler_heat_active=previous_on)
    snap = DataSnapshot(is_hybrid=hybrid, is_bivalent=not hybrid, boiler_heat_active=now_on)
    c._tick_buh_and_defrost(read.attrs, 1797000030., sample=snap)
    fields = bd.day_fields({"building": c._building_acc})
    assert fields["heat_sh_s"] == (30 if covered else 0)
    assert fields["heat_lost_s"]["boiler"] == (0 if covered else 30)
    assert (fields["heat_sh_signed_kwh"] is not None) is covered
    assert c.data.boiler_heat_active is previous_on


async def test_live_tick_passes_current_boiler_snapshot(monkeypatch):
    from tests.test_v1172_hybrid_gate import _bare as update_fixture

    c = update_fixture()
    c._last_observed_mode = "heating"
    read = _bridge(**BOILER)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.read", lambda *a, **k: read.attrs)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.missing_required", lambda _attrs: [])
    out = await c._async_update_data()
    assert out.boiler_heat_active is True
    assert c._tick_buh_and_defrost.call_args.kwargs["sample"].boiler_heat_active is True
