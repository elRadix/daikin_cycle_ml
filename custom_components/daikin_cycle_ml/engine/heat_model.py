"""#657: the heat-pump store models the planner (``heat_dp``) needs.

Formulas from EMHASS (MIT, see ``heat_dp`` and LICENSES/EMHASS-MIT.txt),
written again in pure Python with our measured values in place of typed-in
parameters:

- **COP**: ``carnot x T_supply_K / (T_supply - T_outdoor)``, clipped to
  1..8, the resistive floor 1.0 for a vanishing lift (EMHASS
  ``utils.calculate_cop_heatpump``); a tank is charged at its own
  temperature + a 5 K approach (``utils.cop_from_tank_temperature``).
- **Hot-water tank**: ``dT = (heat - draw - loss) / C`` with
  ``C = litres x 4.186 / 3600`` kWh/K (EMHASS ``3600 / (rho c V)``); a draw
  profile is laid on the plan's steps by local clock time, so a DST day
  keeps the shower at 07:00.
- **Heat-arrival delay** (thermal inertia): ``Q[t+1] = Q[t] + a (heat[t] -
  Q[t])`` with ``a = dt / tau`` (at most 1).
- **House zone**: loss ``UA x (T - T_out)``, solar gain ``area x g x GHI``,
  heat capacity ``UA x cool-down tau`` (our #655 learner).

No Home Assistant import (engine rule).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from . import heat_dp as hdp

CARNOT = 0.45          # EMHASS default; the planner prefers our measured COP
APPROACH_K = 5.0
KWH_PER_K_L = 4.186 / 3600.0


carnot_cop = hdp.carnot_cop


def cop_from_tank_temperature(tank_c: Sequence[float], outdoor_c: Sequence[float], efficiency: float = CARNOT,
                              approach_k: float = APPROACH_K) -> list[float]:
    """COP per step for charging a tank to its own temperature."""
    return [carnot_cop(t + approach_k, o, efficiency) for t, o in zip(tank_c, outdoor_c, strict=True)]


# --- hot-water tank ---------------------------------------------------------

def tank_capacity_kwh_k(litres: float) -> float:
    return litres * KWH_PER_K_L


def tank_next(temp_c: float, *, litres: float, heat_kwh: float = 0.0, draw_kwh: float = 0.0,
              loss_kw_k: float = 0.0, ambient_c: float = 20.0, dt_h: float = 0.5) -> float:
    """The tank temperature after one step."""
    loss = loss_kw_k * (temp_c - ambient_c) * dt_h
    return temp_c + (heat_kwh - draw_kwh - loss) / tank_capacity_kwh_k(litres)


def loss_kw_k(standing_k_per_h: float, litres: float, tank_c: float, ambient_c: float) -> float | None:
    """Our measured standing loss (K/h at ``tank_c``) as a loss coefficient (kW/K)."""
    if tank_c - ambient_c <= 1.0 or standing_k_per_h <= 0:
        return None
    return standing_k_per_h * tank_capacity_kwh_k(litres) / (tank_c - ambient_c)


def draws_on_steps(profile: Mapping[int, float], start_ts: float, n: int, step_s: int, tz: dt.tzinfo) -> list[float]:
    """kWh drawn per plan step from a profile by local minute of the day
    (``{420: 1.2}`` = 1.2 kWh at 07:00): every profile slot falls in the step
    holding that local time, also across a DST change."""
    out = [0.0] * n
    for k in range(n):
        a = dt.datetime.fromtimestamp(start_ts + k * step_s, tz)
        b = dt.datetime.fromtimestamp(start_ts + (k + 1) * step_s, tz)
        for minute, kwh in profile.items():
            hh, mm = divmod(int(minute), 60)
            for day in {a.date(), b.date()}:
                at = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).timestamp()
                if start_ts + k * step_s <= at < start_ts + (k + 1) * step_s:
                    out[k] += float(kwh)
    return [round(v, 4) for v in out]


# --- heat-arrival delay -----------------------------------------------------

def inertia(heat: Sequence[float], tau_h: float, dt_h: float, q0: float = 0.0) -> list[float]:
    """Heat that reaches the store per step through a first-order delay."""
    if tau_h <= 0:
        return list(heat)
    a = min(1.0, dt_h / tau_h)
    q, out = q0, []
    for h in heat:
        out.append(q)
        q += a * (h - q)
    return out


# --- house zone --------------------------------------------------------------

def solar_gain_kw(window_m2: float, g_value: float, ghi_w_m2: float) -> float:
    return max(0.0, window_m2 * g_value * ghi_w_m2 / 1000.0)


def thermal_mass_kwh_k(ua_w_k: float, tau_h: float) -> float:
    return ua_w_k / 1000.0 * tau_h


def house_next(room_c: float, *, heat_kwh: float, outdoor_c: float, ua_w_k: float, capacity_kwh_k: float,
               gains_kw: float = 0.0, dt_h: float = 0.5) -> float:
    """The room temperature after one step of the house zone."""
    loss = ua_w_k / 1000.0 * (room_c - outdoor_c) * dt_h
    return room_c + (heat_kwh + gains_kw * dt_h - loss) / capacity_kwh_k


def house_params(fit: Mapping[str, Any], cooldown: Mapping[str, Any], *, band: tuple[float, float],
                 target: float | None = None, outdoor: Sequence[float], supply_c: Sequence[float] | float,
                 hp_max_kw: float, max_heat_kw: float | None = None, gains_kw: Sequence[float] | float = 0.0,
                 comfort_penalty: float = 1.0, grid_step: float = 0.1) -> hdp.Params | None:
    """The house as the planner's store, from our measured heat loss (#495)
    and the learned whole-house heat storage (#655); None until both are
    published. Internal gains from the fit, plus ``gains_kw`` (sun), are a
    negative demand: free heat."""
    ua = fit.get("ua_w_k") if fit.get("published") else None
    cap = cooldown.get("capacity_kwh_k") if cooldown.get("published") else None
    if not isinstance(ua, (int, float)) or not isinstance(cap, (int, float)) or ua <= 0 or cap <= 0:
        return None
    n = len(outdoor)
    base = float(fit.get("gains_w") or 0.0) / 1000.0
    extra = [float(gains_kw)] * n if isinstance(gains_kw, (int, float)) else [float(g) for g in gains_kw]
    return hdp.Params(heat_capacity=float(cap), loss_coeff=float(ua) / 1000.0, min_temp=band[0], max_temp=band[1],
                      grid_step=grid_step, ambient_temperature=list(outdoor), hp_max_power=hp_max_kw,
                      max_thermal_power=max_heat_kw, supply_temp=supply_c, comfort_target=target,
                      comfort_penalty=comfort_penalty, demand_kw=[-(base + g) for g in extra], backup_max_power=0.0)


def tank_params(*, litres: float, band: tuple[float, float], hp_max_c: float | None, loss_coeff: float,
                ambient_c: float, draws_kwh: Sequence[float], dt_h: float, hp_max_kw: float,
                floor_c: Sequence[float | None] | None = None, heater_kw: float = 0.0,
                heater_price: Sequence[float] | float = 0.0, grid_step: float = 0.5) -> hdp.Params:
    """The hot-water tank as the planner's store: our tank volume, standing
    loss and the heat pump's learned maximum tank temperature (#651); the
    electric heater as the backup at the grid price."""
    return hdp.Params(heat_capacity=tank_capacity_kwh_k(litres), loss_coeff=loss_coeff, min_temp=band[0],
                      max_temp=band[1], grid_step=grid_step, ambient_temperature=ambient_c,
                      hp_max_power=hp_max_kw, hp_max_temp=hp_max_c, demand_kw=[d / dt_h for d in draws_kwh],
                      floor_temp=floor_c, backup_max_power=heater_kw, backup_efficiency=1.0,
                      backup_price=heater_price)
