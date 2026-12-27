"""#495 PR 7: the floor as a thermal battery, the live heat balance and the
turnover point.

    heat balance = heat pump space heat now - what the house loses now
    house loss   = UA * (room - outdoor) - internal gains      (measured fit)

A positive balance charges the screed of an underfloor system, a negative
one (compressor off, or less heat than the house loses) discharges it. The
stored heat is the running sum of the balance, kept between empty and the
screed's usable capacity:

    capacity = floor area * screed thickness * 0.556 kWh/(m3 K) * 3 K

(screed about 2000 kg/m3 and 1 kJ/(kg K); the floor surface may swing about
3 K above the room before it is felt). Mixed systems count half the area.
Radiators and fan coils store next to nothing: no battery, the balance and
the turnover point still apply. The turnover point is the outdoor
temperature above which even the lowest compressor speed gives more heat
than the house needs (the heat pump starts cycling); the heating limit is
the one where the house needs no heat at all (the fit's balance point).

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

SCREED_KWH_PER_M3K = 2000.0 * 1.0 / 3600.0      # 2000 kg/m3 x 1 kJ/(kg K) -> kWh
USABLE_K = 3.0
DEFAULT_SCREED_CM = 6.0
BALANCE_DEADBAND_KW = 0.3
FULL_SHARE = 0.95
STORING_SYSTEMS = {"underfloor": 1.0, "mixed": 0.5}


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def heated_floor_m2(heating_system: Any, floor_area_m2: Any,
                    floor_heating_m2: Any = None) -> tuple[float, str] | None:
    """#655: the floor with heating pipes and where the figure comes from:
    the *Floor heating area* when set (any emitter mix), else the heated
    floor area x the share of the heating system."""
    fh = _num(floor_heating_m2)
    if fh is not None and fh > 0:
        return fh, "floor_heating_area"
    share = STORING_SYSTEMS.get(str(heating_system or ""))
    area = _num(floor_area_m2)
    if share is None or area is None or area <= 0:
        return None
    return area * share, "share"


def capacity_kwh(heating_system: Any, floor_area_m2: Any, screed_cm: Any,
                 floor_heating_m2: Any = None) -> dict[str, Any] | None:
    """Usable heat in the screed (kWh), or None when the floor stores nothing
    worth showing or the area is not set."""
    fl = heated_floor_m2(heating_system, floor_area_m2, floor_heating_m2)
    if fl is None:
        return None
    cm = _num(screed_cm)
    assumed = cm is None or cm <= 0
    thick = DEFAULT_SCREED_CM if assumed else float(cm or 0.0)
    kwh = fl[0] * thick / 100.0 * SCREED_KWH_PER_M3K * USABLE_K
    return {"kwh": round(kwh, 1), "screed_cm": thick, "screed_assumed": assumed,
            "floor_m2": round(fl[0], 1), "floor_from": fl[1]}


def capacity_kwh_per_k(heating_system: Any, floor_area_m2: Any, screed_cm: Any,
                       floor_heating_m2: Any = None) -> float | None:
    """#570: heat the screed takes per K the room warms (kWh/K), for the
    heat-loss points; None when the floor stores nothing or the area is unset."""
    fl = heated_floor_m2(heating_system, floor_area_m2, floor_heating_m2)
    cap = capacity_kwh(heating_system, floor_area_m2, screed_cm, floor_heating_m2)
    if fl is None or cap is None:
        return None
    return round(fl[0] * float(cap["screed_cm"]) / 100.0 * SCREED_KWH_PER_M3K, 2)


def house_loss_kw(fit: Mapping[str, Any], indoor: float | None, outdoor: float | None) -> float | None:
    """What the house loses now (kW), from the published fit."""
    ua = _num(fit.get("ua_w_k"))
    if not fit.get("published") or ua is None or indoor is None or outdoor is None:
        return None
    return max(0.0, (ua * (indoor - outdoor) - (_num(fit.get("gains_w")) or 0.0)) / 1000.0)


def new_state() -> dict[str, Any]:
    return {"stored_kwh": None, "settled": False}


def step(state: dict[str, Any], *, heat_kw: float, loss_kw: float, cap_kwh: float | None, dt_s: float) -> None:
    """Add one tick of the balance to the stored heat (kept within 0 .. capacity).

    The first value is a guess (half full); it is ``settled`` once the store
    has been full or empty once, the only moments it is known exactly."""
    if cap_kwh is None or cap_kwh <= 0 or dt_s <= 0:
        return
    cur = _num(state.get("stored_kwh"))
    if cur is None or not 0 <= cur <= cap_kwh:
        cur = cap_kwh / 2.0
        state["settled"] = False  # an obsolete capacity is not proof of a full store
    cur += (heat_kw - loss_kw) * dt_s / 3600.0
    if cur >= cap_kwh or cur <= 0.0:
        state["settled"] = True
    state["stored_kwh"] = round(min(cap_kwh, max(0.0, cur)), 4)


def restore(payload: Any) -> dict[str, Any]:
    src: Mapping[str, Any] = payload if isinstance(payload, Mapping) else {}
    st = new_state()
    st["stored_kwh"] = _num(src.get("stored_kwh"))
    st["settled"] = bool(src.get("settled")) and st["stored_kwh"] is not None
    return st


def view(state: Mapping[str, Any], *, heat_kw: float | None, loss_kw: float | None,
         running: bool, cap: Mapping[str, Any] | None, fit: Mapping[str, Any],
         indoor: float | None, outdoor: float | None, house: Mapping[str, Any] | None = None,
         heating_system: Any = None, tank: bool = False) -> dict[str, Any]:
    """Everything the sensor and the card show.

    #655: ``house`` is the whole-house storage learned from night cooling
    (``engine.cooldown``). Once published, radiator and mixed homes get
    their "keeps warm" time from it (minutes until the room falls 1 K);
    underfloor homes keep the screed battery. ``tank``: the water goes to the
    hot-water tank, so a running compressor gives the house nothing (#1566)."""
    heat = heat_kw if running else 0.0
    balance = None if loss_kw is None or heat is None else heat - loss_kw
    cap_kwh = _num((cap or {}).get("kwh"))
    stored = _num(state.get("stored_kwh")) if cap_kwh else None
    if stored is not None and cap_kwh is not None and not 0 <= stored <= cap_kwh:
        stored = None  # restored energy may predate a floor-area/capacity correction
    level = None if stored is None or not cap_kwh else min(1.0, stored / cap_kwh)
    if heat is None:
        mode = "unknown"
    elif running and tank:
        mode = "hot_water"
    elif not running or heat <= 0:
        mode = "off"
    elif level is not None and level >= FULL_SHARE or (balance is not None and abs(balance) <= BALANCE_DEADBAND_KW):
        mode = "full"
    else:
        mode = "charging" if balance is None or balance > 0 else "discharging"
    keeps = None
    if stored is not None and loss_kw and loss_kw > 0 and balance is not None and balance < 0:
        keeps = round(stored / loss_kw * 60.0)
    hc = house if house and house.get("published") else {}
    c_house = _num(hc.get("capacity_kwh_k"))
    keeps_from = "floor" if keeps is not None else None
    if (c_house and STORING_SYSTEMS.get(str(heating_system), 0.0) < 1.0 and loss_kw and loss_kw > 0
            and (balance is None or balance < 0)):
        keeps, keeps_from = round(c_house / loss_kw * 60.0), "house"
    return {
        "mode": mode,
        "flow": None if balance is None else ("charging" if balance > BALANCE_DEADBAND_KW
                                              else "discharging" if balance < -BALANCE_DEADBAND_KW else "steady"),
        "heat_pump_kw": None if heat is None else round(heat, 2),
        "house_loss_kw": None if loss_kw is None else round(loss_kw, 2),
        "balance_kw": None if balance is None else round(balance, 2),
        "stored_kwh": None if stored is None else round(stored, 1),
        "capacity_kwh": cap_kwh,
        "level_pct": None if level is None else round(level * 100.0),
        "settled": bool(state.get("settled")) if stored is not None else False,
        "keeps_warm_min": keeps, "keeps_from": keeps_from,
        # #655: the whole house, learned from night cooling
        "house_capacity_kwh_k": c_house, "house_tau_h": _num(hc.get("tau_h")),
        "house_cools_1k_h": _num(hc.get("cools_1k_h")), "house_nights": hc.get("nights"),
        # the turnover point (minimum compressor output > what the house needs)
        # and the heating limit (the house needs no heat at all)
        "turnover_c": _num(fit.get("turnover_c")) if fit.get("published") else None,
        "heating_limit_c": _num(fit.get("balance_point_c")) if fit.get("published") else None,
        "indoor_c": indoor, "outdoor_c": outdoor,
        "screed_cm": (cap or {}).get("screed_cm"), "screed_assumed": (cap or {}).get("screed_assumed"),
    }
