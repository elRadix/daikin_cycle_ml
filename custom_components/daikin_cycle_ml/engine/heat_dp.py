"""#646 #657: cheapest dispatch of a heat-pump-charged store by dynamic programming.

Ported from EMHASS ``src/emhass/thermal_dp.py`` (commit c884b7a, 2026-12-11),
pure Python instead of numpy. EMHASS is MIT-licensed; its notice:

    Copyright (c) 2021-2026 David HERNANDEZ TORRES

    Permission is hereby granted, free of charge, to any person obtaining a
    copy of this software and associated documentation files (the
    "Software"), to deal in the Software without restriction, including
    without limitation the rights to use, copy, modify, merge, publish,
    distribute, sublicense, and/or sell copies of the Software, and to permit
    persons to whom the Software is furnished to do so, subject to the
    following conditions:

    The above copyright notice and this permission notice shall be included
    in all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
    OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
    MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN
    NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
    DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
    OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE
    USE OR OTHER DEALINGS IN THE SOFTWARE.

(also in LICENSES/EMHASS-MIT.txt). The heat pump's COP depends on the
temperature it charges the store to, so delivered heat = electricity x
COP(T) is bilinear; dynamic programming over the store temperature
evaluates the real COP at every state and returns the globally cheapest
dispatch, with an optional backup source (gas boiler, electric element) at
its own price. The state count is bounded (``MAX_STATES``).

Kept from EMHASS: the backward induction, the COP at the target
(end-of-step) temperature, the resistive floor for a vanishing lift, the
surplus slack for free gains, the rated thermal ceiling, the soft comfort
target and the heat pump's maximum supply temperature.

Not ported: the coupled second store and cool mode (no use here yet).

Added for Daikin Cycle ML:

- ``supply_temp``: the COP at the heating-curve supply per step instead of
  the store temperature + approach (a house zone, where the "store" is the
  room);
- ``cop_fn(supply, outdoor)``: our measured COP per band, Carnot when it
  returns None;
- ``floor_temp``: a priced minimum per step (a legionella window, a comfort
  floor) and a start below ``min_temp`` priced as a recovery instead of an
  infeasible plan (EMHASS optimization.py, SHARED_TANK_START_RECOVERY_PENALTY);
- ``loads``: a step that asks for more heat than usual runs at a lower COP;
- ``backup_price`` per step (an electric element pays the grid price).

No Home Assistant import (engine rule).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .heat_load import Load, cop_at, heat_cap

MAX_STATES = 200            # EMHASS MAX_TANK_STATES
RECOVERY_PENALTY = 1000.0   # per K below a floor per step (EMHASS SHARED_TANK_START_RECOVERY_PENALTY)
INF = 1e15
EPS = 1e-9

Series = float | Sequence[float | None] | None


@dataclass
class Params:
    """One heat-pump store (a tank or the house). Names follow EMHASS."""

    heat_capacity: float = 1.0          # kWh/K
    loss_coeff: float = 0.0             # kW/K to ambient
    min_temp: float = 25.0
    max_temp: float = 65.0
    grid_step: float = 0.5
    ambient_temperature: Series = 20.0  # scalar or per step
    carnot_efficiency: float = 0.45
    hx_approach: float = 5.0
    cop_bounds: tuple[float, float] = (1.0, 8.0)
    hp_max_power: float = 3.0           # kW electric
    backup_price: Series = 0.10         # per kWh input, scalar or per step
    backup_efficiency: float = 0.95
    backup_max_power: float = 0.0       # kW input; 0 = no backup
    comfort_target: Series = None       # end-of-step target; None entries: no target
    comfort_penalty: float = 0.0        # per K below the target per step
    hp_max_temp: Series = None          # the heat pump charges no higher
    demand_kw: Series = 0.0             # drawn from the store; negative = free gain
    max_thermal_power: float | None = None
    supply_temp: Series = None          # COP at this supply instead of state + approach
    cop_fn: Callable[[float, float], float | None] | None = None
    floor_temp: Series = None           # priced minimum per step (end of step)
    loads: Sequence[Load] | None = None  # #1839: the COP falls when a step asks for more heat


def carnot_cop(supply_c: float, outdoor_c: float, efficiency: float = 0.45,
               bounds: tuple[float, float] = (1.0, 8.0)) -> float:
    """Carnot COP of heating to ``supply_c`` from ``outdoor_c``: the resistive
    floor for a vanishing lift (EMHASS utils.calculate_cop_heatpump)."""
    lift = supply_c - outdoor_c
    if lift <= 1e-6:
        return bounds[0]
    return min(bounds[1], max(bounds[0], efficiency * (supply_c + 273.15) / lift))


def _series(value: Series, n: int, fill: float | None) -> list[float | None]:
    """A scalar or a per-step series of length n; a short series is padded
    with ``fill`` (None: its last value)."""
    if value is None or isinstance(value, (int, float)):
        return [None if value is None else float(value)] * n
    out = [None if v is None else float(v) for v in value][:n]
    pad = fill if fill is not None else (out[-1] if out else None)
    return out + [pad] * (n - len(out))


def _num(value: Series, n: int) -> list[float]:
    return [0.0 if v is None else v for v in _series(value, n, None)]


def _grid(lo: float, hi: float, step: float) -> list[float]:
    span = hi - lo
    if span <= 0:
        return [lo]
    nt = min(MAX_STATES, max(2, int(round(span / step)) + 1))
    return [lo + span * k / (nt - 1) for k in range(nt)]


def _cop(p: Params, supply: float, outdoor: float) -> float:
    c = p.cop_fn(supply, outdoor) if p.cop_fn is not None else None
    if c is None:
        return carnot_cop(supply, outdoor, p.carnot_efficiency, p.cop_bounds)
    return min(p.cop_bounds[1], max(p.cop_bounds[0], float(c)))


def solve(price: Sequence[float], outdoor: float | Sequence[float], p: Params, *,
          time_step: float = 0.5, start: float = 35.0) -> dict[str, Any]:
    """Cheapest store trajectory and heat-pump / backup dispatch against ``price``.

    Returns ``trajectory`` (n + 1 temperatures), ``hp_kw`` and ``backup_kw``
    (electric / input power per step), ``cop`` per step, ``cost`` (energy
    only; inf when no plan is feasible) and ``infeasible``, ``states``,
    ``recovery`` (the start was below the minimum)."""
    n, dt = len(price), time_step
    out = _num(outdoor if not isinstance(outdoor, (int, float)) else float(outdoor), n)
    amb = _num(p.ambient_temperature, n)
    demand = _num(p.demand_kw, n)
    bprice = _num(p.backup_price, n)
    supply_ext = _series(p.supply_temp, n, None)
    ceiling = _series(p.hp_max_temp, n, None)
    target = _series(p.comfort_target, n, float("nan"))
    floor = _series(p.floor_temp, n, None)
    recovery = start < p.min_temp - EPS
    grid = _grid(start if recovery else p.min_temp, p.max_temp, p.grid_step)
    # Preserve the measured start rather than rounding it up to a state
    # with more stored heat. Recovery already places it at the lower end.
    if grid[0] < start < grid[-1] and start not in grid:
        if len(grid) == MAX_STATES:
            nearest = min(range(1, len(grid) - 1), key=lambda i: abs(grid[i] - start))
            grid[nearest] = start
        else:
            grid.append(start)
        grid.sort()
    nt = len(grid)
    bk_cap = p.backup_max_power * p.backup_efficiency * dt

    cop = [[_cop(p, s if (s := supply_ext[t]) is not None else g + p.hx_approach, out[t]) for g in grid]
           for t in range(n)]
    hp_cap = []
    for t in range(n):
        row = []
        for j, g in enumerate(grid):
            cap = (p.hp_max_power * cop[t][j] if p.loads is None
                   else heat_cap(cop[t][j], p.hp_max_power, p.loads[t])) * dt
            if p.max_thermal_power is not None:
                cap = min(cap, p.max_thermal_power * dt)
            if (c := ceiling[t]) is not None and g > c + EPS:
                cap = 0.0
            row.append(cap)
        hp_cap.append(row)
    penalty = []
    for t in range(n):
        tg = target[t]
        f = floor[t]
        lo = f if f is not None else (p.min_temp if recovery else None)
        penalty.append([(p.comfort_penalty * max(0.0, tg - g) if tg is not None and tg == tg else 0.0)
                        + (RECOVERY_PENALTY * max(0.0, lo - g) if lo is not None else 0.0) for g in grid])

    value = [0.0] * nt
    policy = [[0] * nt for _ in range(n)]
    for t in range(n - 1, -1, -1):
        cpb = bprice[t] / p.backup_efficiency
        new = [INF] * nt
        for i, gi in enumerate(grid):
            ext = demand[t] * dt + p.loss_coeff * (gi - amb[t]) * dt
            surplus = max(0.0, -ext)
            best, bj = INF, 0
            for j, gj in enumerate(grid):
                qin = (gj - gi) * p.heat_capacity + ext
                if qin < -surplus - EPS or qin > hp_cap[t][j] + bk_cap + EPS:
                    continue
                q = max(qin, 0.0)
                c = cop[t][j]
                if p.loads is not None:
                    c = cop_at(c, min(q, hp_cap[t][j]) / dt, p.loads[t])
                qhp = min(q, hp_cap[t][j]) if price[t] / c <= cpb else max(q - bk_cap, 0.0)
                v = qhp / c * price[t] + (q - qhp) * cpb + penalty[t][j] + value[j]
                if v < best:
                    best, bj = v, j
            new[i] = best
            policy[t][i] = bj
        value = new

    it = min(range(nt), key=lambda k: abs(grid[k] - start))
    infeasible = value[it] >= INF * 0.5
    traj, hp_kw, bk_kw, cops, cost = [grid[it]], [], [], [], 0.0
    for t in range(n):
        j = policy[t][it]
        q = max(0.0, (grid[j] - grid[it]) * p.heat_capacity + demand[t] * dt
                + p.loss_coeff * (grid[it] - amb[t]) * dt)
        c = cop[t][j]
        if p.loads is not None:
            c = cop_at(c, min(q, hp_cap[t][j]) / dt, p.loads[t])
        if price[t] / c <= bprice[t] / p.backup_efficiency:
            qhp = min(q, hp_cap[t][j])
            qbk = q - qhp
        else:
            qbk = min(q, bk_cap)
            qhp = q - qbk
        cost += qhp / c * price[t] + qbk / p.backup_efficiency * bprice[t]
        hp_kw.append(qhp / c / dt)
        bk_kw.append(qbk / p.backup_efficiency / dt)
        cops.append(c)
        it = j
        traj.append(grid[it])
    return {"trajectory": traj, "hp_kw": hp_kw, "backup_kw": bk_kw, "cop": cops,
            "cost": float("inf") if infeasible else cost, "infeasible": infeasible,
            "states": nt, "horizon": n, "recovery": recovery}
