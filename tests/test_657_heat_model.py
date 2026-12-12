"""#657: heat-pump store models (EMHASS formulas, MIT) with our measured values."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import heat_dp as hdp
from custom_components.daikin_cycle_ml.engine import heat_model as hm

BXL = ZoneInfo("Europe/Brussels")


def test_cop_matches_the_emhass_docstring() -> None:
    # EMHASS utils.calculate_cop_heatpump: 35 °C supply, 0.4, outdoor 0..20
    cops = [hm.carnot_cop(35.0, o, 0.4) for o in (0.0, 5.0, 10.0, 15.0, 20.0)]
    assert [round(c, 3) for c in cops] == [3.522, 4.109, 4.930, 6.163, 8.0]   # 8.217 clipped to 8
    assert hm.carnot_cop(30.0, 40.0) == 1.0                                       # no lift: resistive floor
    assert hm.cop_from_tank_temperature([45.0, 55.0], [7.0, 7.0]) == [
        pytest.approx(0.45 * 323.15 / 43.0), pytest.approx(0.45 * 333.15 / 53.0)]


def test_tank() -> None:
    assert hm.tank_capacity_kwh_k(200) == pytest.approx(0.2326, abs=1e-4)
    # 1 kWh into 200 l: +4.3 K; a 0.5 kWh draw and 2 W/K at 50 °C over 30 min
    assert hm.tank_next(50.0, litres=200, heat_kwh=1.0) == pytest.approx(54.3, abs=0.05)
    nxt = hm.tank_next(50.0, litres=200, draw_kwh=0.5, loss_kw_k=0.002, ambient_c=20.0, dt_h=0.5)
    assert nxt == pytest.approx(50.0 - (0.5 + 0.03) / 0.2326, abs=1e-3)
    # our measured standing loss (K/h) as a coefficient: 0.6 K/h at 50 °C, 20 °C around it
    assert hm.loss_kw_k(0.6, 200, 50.0, 20.0) == pytest.approx(0.6 * 0.2326 / 30.0, abs=1e-6)
    assert hm.loss_kw_k(0.6, 200, 20.5, 20.0) is None and hm.loss_kw_k(0.0, 200, 50.0, 20.0) is None


def test_draws_follow_the_local_clock_across_dst() -> None:
    profile = {420: 1.2, 1200: 0.8}                         # 07:00 and 20:00 local
    start = dt.datetime(2026, 10, 24, 0, 0, tzinfo=BXL).timestamp()   # the night before DST ends
    steps = hm.draws_on_steps(profile, start, 96, 1800, BXL)          # 48 h
    hits = [(dt.datetime.fromtimestamp(start + k * 1800, BXL).strftime("%d %H:%M"), v)
            for k, v in enumerate(steps) if v]
    assert hits == [("24 07:00", 1.2), ("24 20:00", 0.8), ("25 07:00", 1.2), ("25 20:00", 0.8)]
    hourly = hm.draws_on_steps({450: 1.0}, start, 24, 3600, BXL)       # 07:30 in an hourly plan
    assert hourly[7] == 1.0 and sum(hourly) == 1.0


def test_heat_arrival_delay() -> None:
    assert hm.inertia([2.0, 2.0], 0.0, 0.5) == [2.0, 2.0]
    q = hm.inertia([2.0] * 6, 1.0, 0.5)
    assert q == [0.0, 1.0, 1.5, 1.75, 1.875, 1.9375]
    assert hm.inertia([2.0, 0.0], 0.25, 0.5, q0=1.0) == [1.0, 2.0]     # tau below the step: a = 1


def test_house_zone() -> None:
    assert hm.solar_gain_kw(8.0, 0.6, 500.0) == pytest.approx(2.4)
    assert hm.solar_gain_kw(8.0, 0.6, -5.0) == 0.0
    assert hm.thermal_mass_kwh_k(250.0, 72.0) == 18.0                  # the cookbook's 0.25 kW/K x 72 h
    nxt = hm.house_next(20.0, heat_kwh=0.0, outdoor_c=0.0, ua_w_k=250.0, capacity_kwh_k=18.0, dt_h=1.0)
    assert nxt == pytest.approx(20.0 - 5.0 / 18.0)


def test_house_params_from_our_measurements() -> None:
    fit = {"published": True, "ua_w_k": 250.0, "gains_w": 300.0}
    cool = {"published": True, "capacity_kwh_k": 18.0}
    p = hm.house_params(fit, cool, band=(19.5, 21.5), target=20.5, outdoor=[2.0, 3.0], supply_c=36.8,
                        hp_max_kw=3.0, gains_kw=[0.0, 1.0])
    assert p is not None and p.heat_capacity == 18.0 and p.loss_coeff == 0.25
    assert p.demand_kw == [-0.3, -1.3] and p.ambient_temperature == [2.0, 3.0] and p.backup_max_power == 0.0
    assert hm.house_params(fit, cool, band=(19.5, 21.5), outdoor=[2.0], supply_c=36.8, hp_max_kw=3.0,
                           gains_kw=0.5).demand_kw == [-0.8]  # type: ignore[union-attr]
    for f, c in (({"published": False}, cool), (fit, {"published": False, "capacity_kwh_k": None}),
                 ({"published": True, "ua_w_k": 0}, cool)):
        assert hm.house_params(f, c, band=(19.5, 21.5), outdoor=[2.0], supply_c=36.8, hp_max_kw=3.0) is None


def test_tank_params() -> None:
    p = hm.tank_params(litres=180, band=(42.0, 60.0), hp_max_c=52.0, loss_coeff=0.002, ambient_c=18.0,
                       draws_kwh=[0.0, 1.0], dt_h=0.5, hp_max_kw=2.0, heater_kw=3.0, heater_price=[0.3, 0.2])
    assert isinstance(p, hdp.Params) and p.demand_kw == [0.0, 2.0] and p.hp_max_temp == 52.0
    assert p.backup_efficiency == 1.0 and p.backup_price == [0.3, 0.2]
    assert p.heat_capacity == pytest.approx(180 * 4.186 / 3600)
