"""#495 PR 7: live heat balance, the floor as a thermal battery, turnover point."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import sensor as s_mod
from custom_components.daikin_cycle_ml.const import ATTR_OUTDOOR_AIR_R1T
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine import thermal_battery as tb
from tests.test_495_building_day import HEAT
from tests.test_495_heat_loss import _house
from tests.test_508_period_reports_coordinator import _coord

FIT = {"published": True, "ua_w_k": 260.0, "gains_w": 220.0, "balance_point_c": 20.2}
PROFILE = {"heating_system": "underfloor", "floor_area_m2": 120, "screed_thickness_cm": 7}


def test_capacity():
    # 120 m² x 7 cm x 0.556 kWh/(m³K) x 3 K = 14.0 kWh
    # #655: the result also says which floor counted and where that figure came from
    assert tb.capacity_kwh("underfloor", 120, 7) == {"kwh": 14.0, "screed_cm": 7.0, "screed_assumed": False,
                                                     "floor_m2": 120.0, "floor_from": "share"}
    mixed = tb.capacity_kwh("mixed", 120, 0)                      # half the area, 6 cm assumed
    assert mixed == {"kwh": 6.0, "screed_cm": 6.0, "screed_assumed": True, "floor_m2": 60.0, "floor_from": "share"}
    for args in (("radiators", 120, 7), ("unknown", 120, 7), (None, 120, 7), ("underfloor", 0, 7),
                 ("underfloor", None, 7), ("underfloor", "x", 7)):
        assert tb.capacity_kwh(*args) is None


def test_house_loss():
    assert tb.house_loss_kw(FIT, 21.0, 5.0) == pytest.approx((260 * 16 - 220) / 1000)
    assert tb.house_loss_kw(FIT, 21.0, 25.0) == 0.0                # warmer outside: no loss to make up
    assert tb.house_loss_kw({**FIT, "published": False}, 21.0, 5.0) is None
    assert tb.house_loss_kw(FIT, None, 5.0) is None and tb.house_loss_kw(FIT, 21.0, None) is None
    assert tb.house_loss_kw({"published": True, "ua_w_k": True}, 21.0, 5.0) is None


def test_step_charges_discharges_and_settles():
    st = tb.new_state()
    tb.step(st, heat_kw=5.0, loss_kw=4.0, cap_kwh=14.0, dt_s=3600)     # starts half full
    assert st["stored_kwh"] == pytest.approx(8.0) and st["settled"] is False
    tb.step(st, heat_kw=12.0, loss_kw=4.0, cap_kwh=14.0, dt_s=3600)
    assert st["stored_kwh"] == 14.0 and st["settled"] is True          # full: known exactly
    tb.step(st, heat_kw=0.0, loss_kw=4.0, cap_kwh=14.0, dt_s=3600 * 5)
    assert st["stored_kwh"] == 0.0
    before = dict(st)
    tb.step(st, heat_kw=5.0, loss_kw=4.0, cap_kwh=None, dt_s=60)
    tb.step(st, heat_kw=5.0, loss_kw=4.0, cap_kwh=14.0, dt_s=0)
    assert st == before
    assert tb.restore({"stored_kwh": 3.0, "settled": True}) == {"stored_kwh": 3.0, "settled": True}
    assert tb.restore({"settled": True}) == {"stored_kwh": None, "settled": False}
    assert tb.restore(None) == tb.new_state()


@pytest.mark.parametrize(("heat", "loss", "running", "stored", "mode", "flow"), [
    (5.0, 4.0, True, 7.0, "charging", "charging"),
    (3.0, 4.0, True, 7.0, "discharging", "discharging"),
    (4.1, 4.0, True, 7.0, "full", "steady"),
    (5.0, 4.0, True, 13.9, "full", "charging"),
    (None, 4.0, False, 7.0, "off", "discharging"),
    (5.0, None, True, None, "charging", None),
])
def test_view_modes(heat, loss, running, stored, mode, flow):
    cap = tb.capacity_kwh("underfloor", 120, 7)
    v = tb.view({"stored_kwh": stored, "settled": True}, heat_kw=heat, loss_kw=loss, running=running,
                cap=cap, fit=FIT, indoor=21.0, outdoor=5.0)
    assert v["mode"] == mode and v["flow"] == flow
    assert v["heating_limit_c"] == 20.2 and v["turnover_c"] is None and v["capacity_kwh"] == 14.0


def test_view_keeps_warm_and_without_floor():
    cap = tb.capacity_kwh("underfloor", 120, 7)
    v = tb.view({"stored_kwh": 7.0, "settled": False}, heat_kw=None, loss_kw=4.0, running=False, cap=cap,
                fit=FIT, indoor=21.0, outdoor=5.0)
    assert v["keeps_warm_min"] == 105 and v["level_pct"] == 50 and v["settled"] is False
    assert v["balance_kw"] == -4.0 and v["heat_pump_kw"] == 0.0
    rad = tb.view(tb.new_state(), heat_kw=5.0, loss_kw=4.0, running=True, cap=None,
                  fit={**FIT, "published": False}, indoor=21.0, outdoor=5.0)
    assert rad["stored_kwh"] is None and rad["level_pct"] is None and rad["keeps_warm_min"] is None
    assert rad["turnover_c"] is None and rad["balance_kw"] == 1.0


def test_coordinator_ticks_and_sensor():
    c = _coord()
    c.options = dict(PROFILE)
    c._heat_loss = hl.fit(_house(260.0, 220.0, 0.0))
    c.detector = SimpleNamespace(state="running")
    view = {**HEAT, ATTR_OUTDOOR_AIR_R1T: 5.0}
    c._tick_battery(view, 1800, 21.0)            # 5.02 kW in, about 3.9 kW out: charging
    v = c.thermal_battery
    assert v["mode"] == "charging" and v["heat_pump_kw"] == pytest.approx(5.02, abs=0.01)
    assert v["stored_kwh"] > 7.0 and v["capacity_kwh"] == 14.0
    c.detector = SimpleNamespace(state="idle")
    c._tick_battery(view, 600, 21.0)
    v = c.thermal_battery
    assert v["mode"] == "off" and v["keeps_warm_min"] > 60 and v["balance_kw"] < 0
    defs = {d["key"]: d for d in s_mod.SENSOR_DEFS}
    assert defs["building_heat_balance"]["value_fn"](None, c) == v["balance_kw"]
    assert defs["building_heat_balance"]["attr_fn"](None, c)["mode"] == "off"
    # persisted with the report accumulators, restored after a restart
    payload = c._report_acc_payload()
    c2 = _coord()
    c2._restore_report_acc(payload)
    assert c2._battery_state["stored_kwh"] == c._battery_state["stored_kwh"]
    # nothing measured yet: no balance, never raises
    c3 = _coord()
    c3.options = {}
    c3._tick_battery(view, 60, None)
    assert c3.thermal_battery["balance_kw"] is None
    assert defs["building_heat_balance"]["value_fn"](None, _coord()) is None


def test_floor_heating_area_655():
    """#655: a mixed house (radiators + 9 m² of floor heating in the kitchen):
    the set floor heating area replaces 130 m² x 0.5."""
    guess = tb.capacity_kwh("mixed", 130, 6)
    real = tb.capacity_kwh("mixed", 130, 6, 9)
    assert guess is not None and real is not None
    assert guess["kwh"] == 6.5 and real["kwh"] == 0.9 and real["floor_from"] == "floor_heating_area"
    assert tb.capacity_kwh_per_k("mixed", 130, 6, 9) == pytest.approx(0.3, abs=0.01)
    assert tb.capacity_kwh_per_k("mixed", 130, 6) == pytest.approx(2.17, abs=0.01)
    # set on a radiator house (a heated bathroom floor): it counts; 0 = not set
    assert tb.capacity_kwh("radiators", 130, 5, 6)["floor_m2"] == 6.0
    assert tb.capacity_kwh("radiators", 130, 5, 0) is None
    assert tb.capacity_kwh_per_k("radiators", 130, 5) is None


def test_restored_battery_larger_than_corrected_floor_does_not_claim_impossible_energy():
    c = _coord()
    c.options = {**PROFILE, "floor_area_m2": 60}
    c._heat_loss = FIT
    c.detector = SimpleNamespace(state="idle")
    c._battery_state = tb.restore({"stored_kwh": 14.0, "settled": True})
    c._tick_battery({**HEAT, ATTR_OUTDOOR_AIR_R1T: 5.0}, 0, 21.0)
    v = c.thermal_battery
    assert v["capacity_kwh"] == 7.0
    assert v["stored_kwh"] is None and v["level_pct"] is None and not v["settled"]
    assert v["keeps_warm_min"] is None
    c._tick_battery({**HEAT, ATTR_OUTDOOR_AIR_R1T: 5.0}, 60, 21.0)
    assert 0 < c.thermal_battery["stored_kwh"] < 7.0 and not c.thermal_battery["settled"]
