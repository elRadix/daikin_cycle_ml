"""#578 (follow-ups of #570): signed water dT, the forecast's minimum-output
floor and heat-loss points corrected for heat stored in the floor.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.engine import day_forecast as df
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine import thermal
from custom_components.daikin_cycle_ml.engine import thermal_battery as tb
from tests.test_547_heat_forecast import _hours, _models

R1T, R4T = "Leaving water temp. before BUH (R1T)", "Inlet water temp.(R4T)"
FIX2 = Path(__file__).parent / "fixtures/diagnostics/epra08eav3_1_33_0_95d43f8546_202611282345.json"
DOC2 = json.loads(FIX2.read_text())


# --- signed dT: a defrost cools the water ------------------------------------

def test_signed_dt_and_reversed_flow():
    heat = {R1T: 45.0, R4T: 40.0}
    defrost = {R1T: 38.0, R4T: 44.0}                  # DHW defrost: the water gives heat back
    assert thermal.dt_signed_from_attrs(heat) == 5.0 and thermal.dt_from_attrs(heat) == 5.0
    assert thermal.dt_signed_from_attrs(defrost) == -6.0 and thermal.dt_from_attrs(defrost) == 6.0
    assert thermal.flow_reversed(defrost, "dhw") and thermal.flow_reversed(defrost, "heating")
    assert not thermal.flow_reversed(heat, "dhw")
    assert thermal.flow_reversed(heat, "cooling") and not thermal.flow_reversed(defrost, "cooling")
    assert not thermal.flow_reversed({R1T: 40.0, R4T: 39.5}, "dhw")   # below 1.5 K: no sign
    assert not thermal.flow_reversed(heat, "unknown")
    # without R1T before the backup heater: the water after it
    assert thermal.dt_signed_from_attrs({"Leaving water temp. after BUH (R2T)": 30.0, R4T: 33.0}) == -3.0


def test_a_dhw_defrost_is_not_booked_as_heat():
    kw = dict(power_w=None, cop=None, flow_lmin=20.0, dt_k=6.0, rps=40.0, mode="dhw")
    # before: abs(dT) -> 8.4 kW "delivered" while the defrost took heat from the tank circuit
    assert thermal.compute_thermal_power_live(**kw) == (pytest.approx(8.372, abs=0.01), "flow_dt")
    assert thermal.compute_thermal_power_live(**kw, reversed_flow=True) == (0.0, "reversed")
    heat = dict(kw, mode="heating")
    assert thermal.compute_thermal_power_live(**heat, reversed_flow=True) == (0.0, "reversed")
    # power x COP stays first in heating
    assert thermal.compute_thermal_power_live(**dict(heat, power_w=500.0, cop=4.0), reversed_flow=True) == (2.0, "power_cop")


# --- the forecast's minimum output -------------------------------------------

PMIN = DOC2["entities"]["sensor:building_heat_loss"]["attributes"]["pmin"]   # install 2, 15.8 rps


def test_install2_ran_continuously_with_a_learned_minimum():
    assert float(DOC2["entities"]["sensor:duty_cycle_today"]["state"]) > df.CONTINUOUS_DUTY_PCT
    assert PMIN["a_kw"] == 2.368 and PMIN["b_kw_per_k"] == 0.1184


def test_floor_lifts_a_mild_day_forecast():
    """At 12 °C the fit (UA 250, gains 200 W, room 20 °C) needs 1.8 kW; at its
    minimum speed install 2 gives 2.368 + 0.1184 x 12 = 3.79 kW."""
    hours = _hours(12, t_out=12.0, el_per_h=1.3)
    free = df.forecast(_models(), hours, elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=15.6)
    floor = df.forecast(_models(pmin=PMIN, continuous=True), hours, elapsed_s=12 * 3600, weekday=0,
                        t_in=20.0, sun_h=0.0, el_so_far=15.6)
    assert free["tomorrow_heat_kwh"] == pytest.approx(1.8 * 24, abs=0.01)
    assert free["min_output_floor"] is None
    p = 2.368 + 0.1184 * 12.0
    assert floor["tomorrow_heat_kwh"] == pytest.approx(p * 24, abs=0.05)
    assert floor["tomorrow_el_kwh"] == pytest.approx(p * 24 / 3.0 + 3.0, abs=0.05)
    assert floor["today_heat_kwh"] == pytest.approx(p * 24, abs=0.05)
    assert floor["expected_so_far_kwh"] == pytest.approx(p * 12 / 3.0 + 1.0, abs=0.05)
    assert floor["min_output_floor"] == {"so_far": True, "rest": True, "tomorrow": True}
    # a unit that cycles can stay below its minimum: no floor
    cyc = df.forecast(_models(pmin=PMIN, continuous=False), hours, elapsed_s=12 * 3600, weekday=0,
                      t_in=20.0, sun_h=0.0, el_so_far=15.6)
    assert cyc["tomorrow_heat_kwh"] == free["tomorrow_heat_kwh"]


def test_floor_below_the_need_changes_nothing():
    hours = _hours(12, t_out=0.0)
    a = df.forecast(_models(), hours, elapsed_s=12 * 3600, weekday=0, t_in=20.0, sun_h=0.0, el_so_far=20.2)
    b = df.forecast(_models(pmin=PMIN, continuous=True), hours, elapsed_s=12 * 3600, weekday=0,
                    t_in=20.0, sun_h=0.0, el_so_far=20.2)
    assert a["tomorrow_el_kwh"] == b["tomorrow_el_kwh"] and a["today_el_kwh"] == b["today_el_kwh"]
    assert b["min_output_floor"] == {"so_far": False, "rest": False, "tomorrow": False}
    assert df.floor_kwh({"continuous": True, "pmin": PMIN}, None, 3600.0) == 0.0
    assert df.floor_kwh({"continuous": True, "pmin": {"a_kw": -5.0}}, 0.0, 3600.0) == 0.0


# --- heat-loss points: heat stored in the floor --------------------------------

def _day(drift: float, heat: float = 48.0) -> dict:
    return {"indoor_mean": 21.0, "outdoor_mean": 5.0, "heat_sh_signed_kwh": heat, "heat_sh_s": 86400,
            "heat_off_s": 0, "indoor_drift": drift, "sun_h": None, "day_len_s": 86400}


def test_capacity_per_k_of_the_floor():
    # 100 m2 underfloor, 8 cm screed: 100 x 0.08 m3 x 2000 kg x 1 kJ/kgK = 4.44 kWh/K
    assert tb.capacity_kwh_per_k("underfloor", 100, 8) == pytest.approx(4.44, abs=0.01)
    assert tb.capacity_kwh_per_k("fan_coils", 100, 8) is None
    assert tb.capacity_kwh_per_k("underfloor", None, 8) is None


def test_a_drifting_day_is_corrected_not_rejected():
    cap = tb.capacity_kwh_per_k("underfloor", 100, 8)
    # before: rejected above 0.5 K whatever the floor stores
    assert hl.day_point(_day(1.2)) == (None, "room_drift")
    p, why = hl.day_point(_day(1.2), cap)
    assert why is None and p["stored_kwh"] == pytest.approx(4.44 * 1.2, abs=0.01)
    assert p["p_w"] == pytest.approx((48.0 - 4.44 * 1.2) * 1000 / 24, abs=1)
    cooled, _ = hl.day_point(_day(-0.4), cap)              # the floor gave heat back: the house lost more
    assert cooled["p_w"] == pytest.approx((48.0 + 4.44 * 0.4) * 1000 / 24, abs=1)
    assert hl.day_point(_day(2.5), cap) == (None, "room_drift")   # a jump, not storage
    plain, _ = hl.day_point(_day(0.3))
    assert plain["stored_kwh"] == 0.0 and plain["p_w"] == pytest.approx(2000.0)


def test_fit_takes_the_corrected_days():
    days = [(i, {**_day(0.8 if i % 2 else -0.8, heat=0.25 * (21 - t) * 24 - 0.25 * 4.44 * 0),
                 "outdoor_mean": t, "day": f"2026-11-{i + 1:02d}"})
            for i, t in enumerate([-2, 0, 2, 4, 6, 8, 10, 12, -1, 3, 7, 11, 1, 5, 9, 13])]
    assert hl.fit(days)["valid_days"] == 0                          # all rejected before
    res = hl.fit(days, 4.44)
    assert res["valid_days"] == 16 and res["rejected"] == {}


# --- stored capacity read back from model_state --------------------------------

@pytest.mark.asyncio
async def test_capacity_k_reads_model_state():
    import aiosqlite

    from custom_components.daikin_cycle_ml.storage import report_builder as rb

    async with aiosqlite.connect(":memory:") as conn:
        await conn.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT)")
        assert await rb.capacity_k(conn) is None                     # nothing stored
        for raw, want in (("12.5", 12.5), ("{bad", None), ("true", None), ("0", None)):
            await conn.execute("INSERT OR REPLACE INTO model_state VALUES (?, ?)", (rb.CAPACITY_KEY, raw))
            assert await rb.capacity_k(conn) == want
