"""#646 #657: the DP planner ported from EMHASS (MIT).

The first group mirrors EMHASS tests/test_thermal_dp.py (commit c884b7a)
for the single store we ported (no coupled store, no cool mode); the
second replays the two EMHASS cookbook examples (pre-heat the house,
hot-water tank with a booster and a legionella window). EMHASS solved
those with its MILP optimizer; the DP must show the same plan shape.
"""
from __future__ import annotations

import math
import time

import pytest

from custom_components.daikin_cycle_ml.engine import heat_dp as hdp
from custom_components.daikin_cycle_ml.engine import heat_model as hm


def _spread_price(n: int = 48, dt: float = 0.5, cheap: float = 0.05, dear: float = 0.50, start_h: int = 8) -> list[float]:
    return [cheap if 8 <= (start_h + i * dt) % 24 < 16 else dear for i in range(n)]


def _kwh(series: list[float], dt: float = 0.5) -> float:
    return sum(series) * dt


# --- EMHASS tests/test_thermal_dp.py, single store ---------------------------

def test_super_heats_only_when_spread_pays() -> None:
    p = hdp.Params(demand_kw=4.0)
    flat = hdp.solve([0.20] * 48, 8.0, p)
    spread = hdp.solve(_spread_price(), 8.0, p)
    assert max(flat["trajectory"]) < max(spread["trajectory"])
    assert max(spread["trajectory"]) > 45.0


def test_cop_floor_when_outdoor_above_supply() -> None:
    p = hdp.Params(heat_capacity=2.0, min_temp=25.0, max_temp=30.0, hp_max_power=6.0, backup_max_power=0.0,
                   demand_kw=2.0)
    res = hdp.solve([0.20] * 12, 40.0, p)
    traj = res["trajectory"]
    heat = 2.0 * 0.5 * 12 + 2.0 * (traj[-1] - traj[0])
    elec = _kwh(res["hp_kw"])
    assert elec > 0 and heat / elec < 1.5


def test_per_step_ambient_prices_loss_per_step() -> None:
    p = hdp.Params(heat_capacity=1.0, loss_coeff=0.2, min_temp=20.0, max_temp=60.0, backup_max_power=0.0,
                   ambient_temperature=[0.0] * 4 + [40.0] * 4)
    res = hdp.solve([5.0] * 8, 40.0, p, start=40.0)
    assert _kwh(res["hp_kw"]) <= 4 * 0.5 * 1.0 + 1e-6      # the one-cell rounding pad, nothing more
    traj = res["trajectory"]
    assert traj[0] - traj[4] > traj[4] - traj[8] + 1.0


def test_negative_demand_is_free_heat() -> None:
    def run(gain: float) -> dict:
        p = hdp.Params(heat_capacity=1.0, min_temp=28.0, max_temp=60.0, backup_max_power=0.0,
                       demand_kw=[0.0, 0.0] + [gain] * 4 + [4.0, 4.0])
        return hdp.solve([5.0] * 8, 10.0, p, start=30.0)
    banked, control = run(-2.0), run(0.0)
    assert not banked["infeasible"] and sum(banked["hp_kw"]) < 1e-9
    assert not control["infeasible"] and sum(control["hp_kw"]) > 0.1
    sub = hdp.solve([5.0] * 8, 10.0, hdp.Params(heat_capacity=1.0, min_temp=20.0, max_temp=60.0,
                                                backup_max_power=0.0, demand_kw=[-0.4] * 8), start=30.0)
    assert not sub["infeasible"] and sum(sub["hp_kw"]) < 1e-9
    top = hdp.solve([5.0] * 6, 10.0, hdp.Params(heat_capacity=1.0, min_temp=20.0, max_temp=40.0,
                                                backup_max_power=0.0, demand_kw=[-3.0] * 6), start=40.0)
    assert not top["infeasible"] and sum(top["hp_kw"]) < 1e-9


def test_respects_max_thermal_power() -> None:
    base = {"heat_capacity": 1.0, "min_temp": 20.0, "max_temp": 60.0, "hp_max_power": 5.7,
            "carnot_efficiency": 0.5, "backup_max_power": 0.0}
    price = [0.50] * 8
    price[2] = 0.01
    demand = [0.0] * 6 + [12.0, 12.0]

    def delivered(res: dict) -> float:
        t = res["trajectory"]
        return max(((t[k + 1] - t[k]) + demand[k] * 0.5) / 0.5 for k in range(8))
    free = hdp.solve(price, 15.0, hdp.Params(demand_kw=demand, **base), start=25.0)
    capped = hdp.solve(price, 15.0, hdp.Params(demand_kw=demand, max_thermal_power=6.0, **base), start=25.0)
    assert not free["infeasible"] and not capped["infeasible"]
    assert delivered(free) > 6.5 and delivered(capped) <= 6.0 + 1e-6


def test_uses_per_step_outdoor() -> None:
    # cheap heat in the mild afternoon, not in the cold morning at the same price
    out = [-10.0] * 8 + [15.0] * 8
    res = hdp.solve([0.2] * 16, out, hdp.Params(demand_kw=[0.0] * 15 + [10.0], backup_max_power=0.0),
                    start=25.0)
    assert sum(res["hp_kw"][:8]) < sum(res["hp_kw"][8:])
    assert res["cop"][10] > res["cop"][2]


def test_state_count_is_capped() -> None:
    fine = hdp.solve(_spread_price(8), 8.0, hdp.Params(grid_step=0.1, demand_kw=2.0))
    assert fine["states"] <= hdp.MAX_STATES
    assert hdp.solve(_spread_price(8), 8.0, hdp.Params(demand_kw=2.0))["states"] == 81
    assert hdp.solve([0.1], 8.0, hdp.Params(min_temp=40.0, max_temp=40.0), start=40.0)["states"] == 1


def test_flags_infeasible() -> None:
    p = hdp.Params(hp_max_power=1.0, backup_max_power=0.0, demand_kw=7.0, min_temp=30.0, max_temp=60.0)
    res = hdp.solve([0.2] * 4, 10.0, p, start=30.0)
    assert res["infeasible"] is True and res["cost"] == math.inf
    ok = hdp.solve([0.2] * 4, 10.0, hdp.Params(hp_max_power=1.0, backup_max_power=10.0, demand_kw=7.0,
                                               min_temp=30.0, max_temp=60.0), start=30.0)
    assert ok["infeasible"] is False and math.isfinite(ok["cost"])


def test_soft_comfort_target() -> None:
    p = hdp.Params(min_temp=20.0, max_temp=65.0)
    assert max(hdp.solve([0.10] * 24, -5.0, p, start=25.0)["trajectory"]) <= 25.0
    p.comfort_target = [40.0] * 23 + [None]
    p.comfort_penalty = 50.0
    warm = hdp.solve([0.10] * 24, -5.0, p, start=25.0)
    assert warm["trajectory"][-2] >= 39.5 and max(warm["trajectory"]) <= 40.0 and warm["cost"] > 0


def test_heat_pump_stops_at_its_max_supply() -> None:
    p = hdp.Params(min_temp=20.0, max_temp=65.0, comfort_target=60.0, comfort_penalty=50.0)
    assert max(hdp.solve([0.10] * 24, 5.0, p, start=40.0)["trajectory"]) >= 59.5
    p.hp_max_temp = 55.0
    assert max(hdp.solve([0.10] * 24, 5.0, p, start=40.0)["trajectory"]) <= 55.0
    p.backup_max_power, p.backup_price = 10.0, 0.05
    backed = hdp.solve([0.10] * 24, 5.0, p, start=40.0)
    assert max(backed["trajectory"]) >= 59.5 and sum(backed["backup_kw"]) > 0


def test_dispatch_balances_heat_loss_and_cop() -> None:
    dt = 0.25
    outdoor = [5.0, 13.0, 9.0, 17.0, 6.0, 14.0]
    ambient = [12.0, 14.0, 10.0, 16.0, 12.0, 15.0]
    demand = [8.0, 9.0, 8.0, 9.0, 8.0, 9.0]
    price = [0.26, 0.13, 0.27, 0.11, 0.18, 0.31]
    p = hdp.Params(heat_capacity=2.0, loss_coeff=0.04, min_temp=40.0, max_temp=42.0, ambient_temperature=ambient,
                   hp_max_power=5.0, backup_max_power=0.0, demand_kw=demand)
    res = hdp.solve(price, outdoor, p, time_step=dt, start=41.0)
    temp = res["trajectory"]
    assert not res["infeasible"] and len(temp) == 7 and 40.0 <= min(temp) and max(temp) <= 42.0
    for k in range(6):
        cop = hdp.carnot_cop(temp[k + 1] + 5.0, outdoor[k])
        need = 2.0 * (temp[k + 1] - temp[k]) + demand[k] * dt + 0.04 * (temp[k] - ambient[k]) * dt
        assert need > 0 and res["hp_kw"][k] * cop * dt == pytest.approx(need, abs=1e-8)
    assert max(res["hp_kw"]) <= 5.0 + 1e-8 and sum(res["backup_kw"]) == 0
    assert res["cost"] == pytest.approx(sum(h * pr * dt for h, pr in zip(res["hp_kw"], price)), abs=1e-8)


def test_solves_quickly() -> None:
    t0 = time.perf_counter()
    res = hdp.solve(_spread_price(), 8.0, hdp.Params(demand_kw=2.0))
    assert time.perf_counter() - t0 < 10.0 and len(res["trajectory"]) == 49


# --- additions for Daikin Cycle ML -------------------------------------------

def test_measured_cop_replaces_carnot() -> None:
    p = hdp.Params(demand_kw=2.0, cop_fn=lambda s, o: 3.0 if s < 45 else None)
    res = hdp.solve([0.2] * 4, 8.0, p, start=35.0)
    assert all(c == 3.0 for c in res["cop"])
    p.cop_fn = lambda s, o: 12.0                                      # clipped to 8
    assert hdp.solve([0.2] * 2, 8.0, p, start=35.0)["cop"] == [8.0, 8.0]


def test_start_below_the_minimum_is_a_recovery() -> None:
    """EMHASS: a tank below its minimum (after a long shower) still plans;
    the minimum is priced and the tank recovers as fast as it can."""
    p = hdp.Params(min_temp=45.0, max_temp=60.0, hp_max_power=2.0, backup_max_power=0.0, grid_step=1.0)
    res = hdp.solve([0.3] * 6, 8.0, p, start=38.0)
    assert res["recovery"] and not res["infeasible"] and res["trajectory"][0] == 38.0
    # as fast as the heat pump allows: 3 K a step (4 K would need 4 kWh, the cap is 3.78)
    assert res["trajectory"][1] == 41.0 and res["trajectory"][3] >= 45.0 and min(res["trajectory"][3:]) >= 45.0


def test_supply_temp_sets_the_cop() -> None:
    res = hdp.solve([0.2] * 2, 2.0, hdp.Params(demand_kw=1.0, supply_temp=[35.0, 45.0]), start=35.0)
    assert res["cop"][0] == pytest.approx(hdp.carnot_cop(35.0, 2.0)) and res["cop"][1] < res["cop"][0]


def test_series_padding() -> None:
    assert hdp._series([1.0], 3, None) == [1.0, 1.0, 1.0]
    assert hdp._series([1.0], 3, 0.0) == [1.0, 0.0, 0.0]
    assert hdp._series([], 2, None) == [None, None]
    assert hdp._series(None, 2, None) == [None, None]


# --- EMHASS cookbook examples --------------------------------------------------

def test_cookbook_preheat_the_house() -> None:
    """docs/cookbook/heatpump_preheat_house.md: 18 kWh/K, 0.25 kW/K, 2 °C
    outside, band 19.5-21.5, target 20.5; 0.25 per kWh, 0.10 in steps 8-15,
    0.45 in steps 34-41."""
    price = [0.25] * 48
    price[8:16] = [0.10] * 8
    price[34:42] = [0.45] * 8
    p = hm.house_params({"published": True, "ua_w_k": 250.0, "gains_w": 0.0},
                        {"published": True, "capacity_kwh_k": 18.0}, band=(19.5, 21.5), target=20.5,
                        outdoor=[2.0] * 48, supply_c=38 - 0.6 * 2, hp_max_kw=3.0)
    assert p is not None
    res = hdp.solve(price, 2.0, p, start=20.2)
    t, hp = res["trajectory"], res["hp_kw"]
    assert not res["infeasible"] and min(t) >= 19.5 - 1e-9 and max(t) <= 21.5 + 1e-9
    assert t[2] == pytest.approx(20.5)                                  # lifted to the target first
    assert max(t[9:17]) >= 21.4                                         # banks heat on the cheap tariff
    assert t[34] > 21.0                                                 # pre-heated before the peak
    hold = hp[5]
    assert hold == pytest.approx(1.15, abs=0.05)                        # about 1150 W holds 20.5
    assert max(hp[34:42]) < 0.4 * hold                                  # coasts through the peak
    assert max(hp[12:15]) > 2.9                                         # full power on the cheap steps


def test_cookbook_hot_water_with_booster_and_legionella() -> None:
    """docs/cookbook/dhw_heat_pump_with_booster.md: 200 l, 45-65 °C, heat pump
    2.5 kW up to 53 °C, booster 3 kW; showers at steps 14-15 and 38-39;
    legionella 60 °C at steps 30-33; cheaper in steps 20-29, 8 °C outside."""
    price = [0.30] * 48
    price[20:30] = [0.15] * 10
    draws = [0.035] * 48                                                # the cookbook's flat standing loss
    for k, v in ((14, 1.0), (15, 0.6), (38, 1.2), (39, 0.6)):
        draws[k] += v
    floor: list[float | None] = [None] * 48
    floor[30:34] = [60.0] * 4
    p = hm.tank_params(litres=200, band=(45.0, 65.0), hp_max_c=53.0, loss_coeff=0.0, ambient_c=20.0,
                       draws_kwh=draws, dt_h=0.5, hp_max_kw=2.5, floor_c=floor, heater_kw=3.0, heater_price=price)
    p.supply_temp, p.carnot_efficiency = 55.0, 0.4
    res = hdp.solve(price, 8.0, p, start=48.0)
    t, hp, bk = res["trajectory"], res["hp_kw"], res["backup_kw"]
    assert not res["infeasible"] and min(t) >= 45.0
    assert all(x >= 60.0 for x in t[31:35])                             # disinfected through the window
    assert t[28] == pytest.approx(53.0)                                 # the heat pump lifts it to 53 first
    assert sum(1 for k in range(20, 31) if bk[k] > 0.5) == 2            # the element runs two steps
    assert all(hp[k] == 0 for k in range(48) if t[k + 1] > 53.0)        # heat pump off above its limit
    assert sum(hp[20:30]) > sum(hp[:20])                                # heated on the cheap tariff
