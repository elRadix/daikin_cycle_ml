"""#652 phase 4: the day's timeline for the Planner card.

One local day (00:00 to 24:00; 23 or 25 hours on a DST day) on hourly
slots. Before ``now`` the rows hold what was measured, after it the
forecast and the plan:

- ``price``: the import price per hour with a level (cheap / normal /
  expensive: the lower, middle and upper third of the day's range; only
  when the range is at least ``MIN_SPREAD`` of the mean);
- ``solar``: the solar forecast (kW mean per hour);
- ``t_out``: measured outdoor temperature, then the (aligned) forecast;
- ``tank``: measured tank temperature, then the planned curve (standing
  loss until the planned reheat, then the reheat's usual top);
- ``hp_plan``: planned heat-pump power, modeled COP and the alternative power
  for holding the room target flat on the same intervals;
- ``runs``: today's compressor runs (heating / hot water / defrost).

Actions (each with a start, an end, the expected saving in kWh and money
and its basis, always ``modelled`` here):

- ``dhw_reheat``: each scheduled reheat moved to its cheapest slot in the
  ``DHW_LEAD_H`` before it (never later: the water must be hot in time),
  priced at COP(outdoor) x price, with the extra standing loss of heating
  early and solar counted at the export price when it covers the heat pump;
- ``preheat`` / ``coast``: hours where the cheapest house plan (``heat_dp``
  on our measured UA and learned heat storage, band target -0.5 to +1.0 K)
  runs harder or idles compared with holding the target flat;
- ``cheap``, ``expensive``, ``solar``, ``mild``: information bands
  (``mild``: forecast above the turnover point, the unit will cycle).

#641 PR 3 adds the solar plan when it is known: the ``spare`` row (spare
solar per hour after the house, the heat pump's normal use and the
battery) and a ``solar_boost`` action (the window, electric kWh, heat and
the room's rise; ``green_kwh`` is the solar it would use).

No Home Assistant import (engine rule). Pure, no I/O.
"""
from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from . import heat_dp as hdp
from . import heat_load as hl
from . import heat_model as hm
from .cooldown import MIN_NIGHTS

H = 3600.0
MIN_SPREAD = 0.15          # (max - min) / mean of the day's prices before levels are shown
DHW_LEAD_H = 6             # a reheat may move at most this many hours earlier
DHW_MIN_SAVING = 0.03      # share of the reheat's cost before a move is advised
DHW_HP_KW = 2.0            # electric power of a reheat, for the solar cover test
SOLAR_BAND_KW = 1.0
BAND_LO_K, BAND_HI_K = 0.5, 1.0
PREHEAT_MIN_KW = 0.3       # plan minus flat hold before an hour is preheat / coast
PREHEAT_MIN_SAVING = 0.02  # share of the flat cost before the house plan is shown
COMFORT_PENALTY = 5.0      # per K below the target per hour (well above any price)


def day_bounds(day: dt.date, tz: dt.tzinfo) -> tuple[float, float]:
    """Two civil midnights; a local day need not contain a whole number of hours."""
    start = dt.datetime.combine(day, dt.time(), tzinfo=tz).timestamp()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), tzinfo=tz).timestamp()
    return start, end


def day_hours(day: dt.date, tz: dt.tzinfo) -> list[float]:
    """Starts of complete one-hour slots wholly within the civil day."""
    start, end = day_bounds(day, tz)
    return [start + k * H for k in range(int((end - start) // H))]


def step_mean(points: Sequence[tuple[float, float | None]], start: float, end: float, *, complete: bool = False) -> float | None:
    """Time-weighted mean of a step series over ``start``..``end`` (from its
    first value inside the window when none came before it)."""
    before = [v for t, v in points if t <= start]
    inside = [(t, v) for t, v in points if start < t < end]
    if not before and (complete or not inside):
        return None
    s0, cur = (start, before[-1]) if before else inside[0]
    total, last = 0.0, s0
    for t, v in inside:
        if cur is None and t > last:
            return None
        total += (cur or 0.0) * (t - last)
        cur, last = v, t
    if cur is None:
        return None
    total += cur * (end - last)
    return total / (end - s0)


def price_row(hours: Sequence[float], prices: Sequence[tuple[float, float | None]], *, complete: bool = False) -> list[dict[str, Any]]:
    """The hour's price: the time-weighted mean of its quarters (#643: 15-min
    prices) or the hour price itself."""
    vals = [None if (m := step_mean(prices, h, h + H, complete=complete)) is None else round(m, 6) for h in hours]
    known = [v for v in vals if v is not None]
    levels: list[str | None] = [None] * len(vals)
    if len(known) >= 3:
        mean = sum(known) / len(known)
        span = max(known) - min(known)
        lo, hi = min(known) + span / 3.0, max(known) - span / 3.0
        # M7.5: a day whose mean is zero or negative (spot prices) has cheap hours too
        if span > 0 and (mean <= 0 or span / mean >= MIN_SPREAD):
            levels = [None if v is None else "cheap" if v < lo else "expensive" if v > hi else "normal"
                      for v in vals]
    return [{"ts": h, "v": None if v is None else round(v, 4), "level": lv}
            for h, v, lv in zip(hours, vals, levels, strict=True)]


def solar_row(hours: Sequence[float], wh: Mapping[float, float]) -> list[dict[str, Any]]:
    return [{"ts": h, "kw": round(float(wh[h]) / 1000.0, 2) if h in wh else None} for h in hours]


def t_out_row(hours: Sequence[float], now: float, measured: Mapping[float, float],
              forecast: Callable[[float], float | None]) -> list[dict[str, Any]]:
    out = []
    for h in hours:
        if h + H <= now and h in measured:
            out.append({"ts": h, "v": round(measured[h], 1), "src": "measured"})
        elif (f := forecast(h + H / 2)) is not None and h + H > now:
            out.append({"ts": h, "v": round(f, 1), "src": "forecast"})
        else:
            out.append({"ts": h, "v": round(measured[h], 1) if h in measured else None,
                        "src": "measured" if h in measured else None})
    return out


def _bands(hours: Sequence[float], flags: Sequence[bool], kind: str, **extra: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    start = None
    for h, f in zip(list(hours) + [hours[-1] + H], list(flags) + [False], strict=True):
        if f and start is None:
            start = h
        elif not f and start is not None:
            out.append({"kind": kind, "start": start, "end": h, **extra})
            start = None
    return out


def dhw_moves(reheats: Sequence[float], *, hours: Sequence[float], now: float, price: Sequence[dict[str, Any]],
              solar: Sequence[dict[str, Any]], t_out: Sequence[dict[str, Any]], cop_at: Callable[[float], float],
              heat_kwh: float, loss_kw: float, export_price: float | None,
              native_reheats: Sequence[float] = (),
              best_time: Mapping[float, Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Choose independent earlier slots without spending a compressor hour twice."""
    out: list[dict[str, Any]] = []
    # The moves are advice: original device schedules still run unless
    # changed independently. Also keep each accepted alternative exclusive.
    occupied = set(reheats) | set(native_reheats)
    for at in reheats:
        hk = bisect_right(hours, at) - 1
        if at < now or hk < 0 or at >= hours[hk] + H:
            continue
        if (chosen := (best_time or {}).get(at)) is not None:
            # #1581: solar, price and COP over the whole run were compared before
            start = chosen["start"]
            moved = (start != at and now <= start < hours[-1] + H
                     and not any(start < reserved + H and reserved < start + H
                                 for reserved in occupied - {at}))
            if moved:
                occupied.add(start)
            out.append({"kind": "dhw_reheat", "start": start if moved else at, "end": (start if moved else at) + H,
                        "moved": moved, "planned": at, "saving_cost": chosen["saving_cost"] if moved else 0.0,
                        "saving_kwh": chosen["saving_kwh"] if moved else 0.0, "basis": "modelled", "by": "best_time"})
            continue

        def cost(k: int, lead_h: float) -> float | None:
            p, t = price[k]["v"], t_out[k]["v"]
            if p is None or t is None:
                return None
            sol = solar[k]["kw"] if solar else None
            if export_price is not None and sol is not None and sol >= DHW_HP_KW:
                # This surplus would have been sold, even when injection
                # is dearer than import or either tariff is negative.
                p = export_price
            return float((heat_kwh + loss_kw * lead_h) / cop_at(t) * p)
        base = cost(hk, 0.0)
        if base is None:
            # Without a price or outdoor temperature there is nothing to
            # compare, but the reheat still runs at its own time.
            out.append({"kind": "dhw_reheat", "start": at, "end": at + H, "moved": False, "planned": at,
                        "saving_cost": None, "saving_kwh": None, "basis": "modelled"})
            continue
        best = (hk, base)
        for k in range(max(0, hk - DHW_LEAD_H), hk):
            start = hours[k]
            if start < now or any(start < reserved + H and reserved < start + H for reserved in occupied):
                continue
            c = cost(k, (at - hours[k]) / H)
            if c is not None and c < best[1] - 1e-9:
                best = (k, c)
        k, c = best
        save = base - c
        if k == hk or save < DHW_MIN_SAVING * abs(base):
            out.append({"kind": "dhw_reheat", "start": at, "end": at + H, "moved": False, "planned": at,
                        "saving_cost": 0.0, "saving_kwh": 0.0, "basis": "modelled"})
            continue
        occupied.add(hours[k])
        lead = (at - hours[k]) / H
        kwh_base = heat_kwh / cop_at(float(t_out[hk]["v"]))
        kwh_best = (heat_kwh + loss_kw * lead) / cop_at(float(t_out[k]["v"]))
        out.append({"kind": "dhw_reheat", "start": hours[k], "end": hours[k] + H, "moved": True, "planned": at,
                    "saving_cost": round(save, 3), "saving_kwh": round(kwh_base - kwh_best, 2),
                    "basis": "modelled"})
    return out


def tank_plan(*, now: float, tank_c: float | None, loss_k_per_h: float | None, reheats: Sequence[dict[str, Any]],
              top_c: float | None, end: float, step_s: float = 1800.0) -> list[dict[str, Any]]:
    """The tank from now: standing loss, then each planned reheat to ``top_c``."""
    if tank_c is None or loss_k_per_h is None or top_c is None:
        return []
    starts = sorted(float(r["start"]) for r in reheats)
    out, t, ts = [], tank_c, now
    while ts <= end:
        out.append({"ts": ts, "v": round(t, 1)})
        nxt = ts + step_s
        if any(ts <= s < nxt for s in starts):
            t = max(t, top_c)
        else:
            t -= loss_k_per_h * step_s / H
        ts = nxt
    return out


def solar_price(p: float, spare_kw: float | None, export: float | None, hp_kw: float) -> float:
    """#643: an hour's price for the heat pump when the sun has spare power:
    the covered share at the export price (what the kWh would have earned),
    the rest at the import price. Solar beats a cheap grid hour."""
    cover = min(1.0, max(0.0, spare_kw or 0.0) / hp_kw) if hp_kw > 0 else 0.0
    return (export or 0.0) * cover + p * (1.0 - cover)


def _worth_shifting(flat_cost: float, plan_cost: float) -> bool:
    """Compare monetary improvement even if the baseline is zero or a credit."""
    return flat_cost - plan_cost >= max(0.01, PREHEAT_MIN_SAVING * abs(flat_cost))


def house_plan(*, hours: Sequence[float], now: float, price: Sequence[dict[str, Any]],
               t_out: Sequence[dict[str, Any]], fit: Mapping[str, Any], cooldown: Mapping[str, Any],
               room_c: float | None, target_c: float | None, supply_c: Callable[[float], float],
               cop_at: Callable[[float], float] | None, hp_max_kw: float,
               max_heat_kw: float | None, spare: Mapping[float, float] | None = None,
               export_price: float | None = None, band_k: tuple[float, float] | None = None,
               defrost_risk: dict[float, float] | None = None,
               ahead: Sequence[tuple[float, float, float]] = ()) -> dict[str, Any] | None:
    """The cheapest way through the hours ahead against holding the target:
    each hour costs price / COP(outdoor, supply) per kWh of heat (#643), an
    hour with spare solar at the export price, the heat pump capped at
    ``hp_max_kw`` (capacity tariff).

    ``ahead`` holds the known hours after ``hours`` (start, price, outdoor;
    #1839). They decide what is worth storing now. The result covers
    ``hours`` only, and its saving leaves out what those later hours could
    still save on their own."""
    if room_c is None or target_c is None:
        return None
    # A full-slot solve cannot spend the elapsed portion of this hour.
    first = next((k for k, h in enumerate(hours) if h >= now), len(hours))
    ks = []
    for k in range(first, len(hours)):
        if price[k]["v"] is None or t_out[k]["v"] is None:
            break
        ks.append(k)
    seen = len(ks)
    # A gap in the shown hours also ends the look ahead.
    more = []
    if first + seen == len(hours) and seen:
        expected = hours[-1] + H
        for item in ahead:
            if item[0] != expected:
                break
            more.append(item)
            expected += H
    if not seen or seen + len(more) < 3:
        return None
    sp = spare or {}
    at = [hours[k] for k in ks] + [h for h, _, _ in more]
    pr = [solar_price(float(price[k]["v"]), sp.get(hours[k]), export_price, hp_max_kw) for k in ks]
    pr += [p for _, p, _ in more]
    out = [float(t_out[k]["v"]) for k in ks] + [t for _, _, t in more]
    sup = [supply_c(o) for o in out]
    cfn = (lambda s, o: cop_at(o)) if cop_at is not None else None
    lo_k, hi_k = band_k or (BAND_LO_K, BAND_HI_K)     # #672: coast below / preheat above the target
    band = (target_c - lo_k, target_c + hi_k)
    plan_p = hm.house_params(fit, cooldown, band=band, target=target_c, outdoor=out, supply_c=sup,
                             hp_max_kw=hp_max_kw, max_heat_kw=max_heat_kw, comfort_penalty=COMFORT_PENALTY)
    if plan_p is None:
        return None
    plan_p.cop_fn = cfn
    plan_p.loads = hl.loads(fit, target_c, out, supply_c)
    flat_p = hm.house_params(fit, cooldown, band=(target_c, target_c), target=target_c, outdoor=out, supply_c=sup,
                             hp_max_kw=hp_max_kw, max_heat_kw=max_heat_kw, comfort_penalty=COMFORT_PENALTY)
    assert flat_p is not None
    flat_p.cop_fn, flat_p.loads = cfn, plan_p.loads
    # The current solver can model recovery below its floor, but cannot
    # represent an above-ceiling initial state without inventing cooling.
    if room_c > band[1]:
        return {"ok": False, "reason": "infeasible"}
    plan = hdp.solve(pr, out, plan_p, time_step=1.0, start=room_c)
    flat = hdp.solve(pr, out, flat_p, time_step=1.0,
                     start=min(room_c, target_c))    # both warm a cold room first
    if plan["infeasible"] or flat["infeasible"]:
        return {"ok": False, "reason": "infeasible"}
    from .defrost_schedule import select
    risk = dict(defrost_risk or {})
    if more and all(h in risk for h in at[:seen]):      # no preference between the later hours
        usual = sum(risk[h] for h in at[:seen]) / seen
        risk.update((h, usual) for h in at[seen:])
    plan = select(plan, plan_p, at, pr, out, room_c, risk)
    # Each step here is one hour. Weight COP by actual modeled electrical input.
    electric = sum(plan["hp_kw"][:seen])
    heat = sum(kw * cop for kw, cop in zip(plan["hp_kw"][:seen], plan["cop"], strict=False))
    save, save_kwh = flat["cost"] - plan["cost"], sum(flat["hp_kw"]) - sum(plan["hp_kw"])
    flat_cost, now_cost = flat["cost"], plan["cost"]
    if more:
        later_p = replace(plan_p, ambient_temperature=out[seen:], supply_temp=sup[seen:],
                          loads=plan_p.loads[seen:] if plan_p.loads else None)
        later = hdp.solve(pr[seen:], out[seen:], later_p, time_step=1.0, start=target_c)
        save -= sum(flat["hp_kw"][k] * pr[k] for k in range(seen, len(pr))) - later["cost"]
        save_kwh -= sum(flat["hp_kw"][seen:]) - sum(later["hp_kw"])
        flat_cost, now_cost = (sum(kw * p for kw, p in zip(r["hp_kw"][:seen], pr, strict=False)) for r in (flat, plan))
    res: dict[str, Any] = {
        "ok": True, "saving_cost": round(save, 3),
        "defrost_shift": plan.get("defrost_shift"),
        "compressor_heat_kwh": round(heat, 2), "compressor_el_kwh": round(electric, 2),
        "planned_cop": round(heat / electric, 2) if electric > 0 else None,
        "saving_kwh": round(save_kwh, 2), "heating_cost": round(now_cost, 3),
        "hp_plan": [{"ts": hours[k], "kw": round(v, 2), "cop": round(cop, 2), "flat_kw": round(baseline, 2)}
                    for k, v, cop, baseline in zip(ks, plan["hp_kw"], plan["cop"], flat["hp_kw"], strict=False)],
        "room_plan": [{"ts": hours[k] + H, "v": round(v, 2)} for k, v in zip(ks, plan["trajectory"][1:], strict=False)],
        "flat_cost": round(flat_cost, 3), "plan_cost": round(flat_cost - save, 3), "actions": [],
        "hp_max_kw": round(hp_max_kw, 2), "solar_hours": sum(1 for k in ks if (sp.get(hours[k]) or 0.0) > 0),
        "band_k": [lo_k, hi_k], "target_c": round(target_c, 1)}
    if not _worth_shifting(flat_cost, flat_cost - save):
        return res
    diff = [p - f for p, f in zip(plan["hp_kw"][:seen], flat["hp_kw"], strict=False)]
    hrs = at[:seen]
    res["actions"] = (_bands(hrs, [d >= PREHEAT_MIN_KW for d in diff], "preheat", basis="modelled")
                      + _bands(hrs, [d <= -PREHEAT_MIN_KW for d in diff], "coast", basis="modelled"))
    return res



def delayed_advice(*, now: float, hours: Sequence[float], prices: Sequence[tuple[float, float | None]],
                   forecast_window: Callable[[float, float], float | None], house: Mapping[str, Any],
                   arrival: Mapping[str, Any]) -> dict[str, Any] | None:
    """Optional independent advisory schedule, never a source of control actions."""
    from .delayed_house_plan import plan  # noqa: PLC0415

    target = house.get("target_c")
    room = arrival["room_c"]
    slots = [ts for ts in hours if ts + H > now]
    if target is None or len(slots) < 3 or now < slots[0]:
        return None
    starts: list[float] = []
    weather: list[float] = []
    price: list[float] = []
    cops: list[float] = []
    measured_only = True
    supply = house.get("supply_c")
    cop_at = house.get("cop_at")
    hp_cap = float(house["hp_max_kw"])
    first_h = (slots[0] + H - now) / H
    last_end = None
    for ts in slots:
        if last_end is not None and ts != last_end:
            break
        at = max(ts, now)
        end = ts + H
        pr = step_mean(prices, at, end, complete=True)
        outside = forecast_window(at, end)
        if pr is None or outside is None:
            break
        supply_c = supply(outside) if supply else 35.0
        measured_cop = cop_at(outside) if cop_at else None
        measured_only = measured_only and measured_cop is not None and 1 <= measured_cop <= 8
        cop = min(8.0, max(1.0, measured_cop)) if measured_cop else hdp.carnot_cop(supply_c, outside)
        starts.append(at)
        weather.append(outside)
        price.append(pr)
        cops.append(cop)
        last_end = end
    if len(starts) < 3:
        return None
    fit, cooldown = house["fit"], house["cooldown"]
    loads = hl.loads(fit, target, weather, supply) if supply else None
    caps = [min(hp_cap * cop if loads is None else hl.heat_cap(cop, hp_cap, loads[i]), arrival["observed_peak_kw"])
            for i, cop in enumerate(cops)]
    ua = float(fit["ua_w_k"])
    capacity = float(cooldown["capacity_kwh_k"])
    gains = float(fit["gains_w"]) / 1000.0
    low, high = house.get("band_k") or (BAND_LO_K, BAND_HI_K)
    reference = [max(0.0, min(cap, ua / 1000.0 * (target - outside) - gains))
                 for cap, outside in zip(caps, weather, strict=True)]
    proposed = plan(step_h=1.0, first_step_h=first_h, room_c=room, band_c=(target - low, target + high),
                    target_c=target, delay_h=arrival["delay_h"], pending_kw=arrival["pending_kw"],
                    ua_w_k=ua, capacity_kwh_k=capacity, price=price, outdoor_c=weather, cop=cops,
                    heat_cap_kw=caps, gains_kw=[gains] * len(starts), reference_heat_kw=reference, loads=loads)
    if proposed is None:
        return None
    return {"basis": "modeled_advice_only", "model": "measured_heat_arrival",
            "compares_to": "modeled_steady_heat_reference", "measured_cop_only": measured_only, "starts": starts,
            "ends": [ts + H for ts in slots[:len(starts)]], "delay_h": arrival["delay_h"], **proposed}


def info_bands(hours: Sequence[float], price: Sequence[dict[str, Any]], solar: Sequence[dict[str, Any]],
               t_out: Sequence[dict[str, Any]], turnover_c: float | None) -> list[dict[str, Any]]:
    out = _bands(hours, [p["level"] == "cheap" for p in price], "cheap")
    out += _bands(hours, [p["level"] == "expensive" for p in price], "expensive")
    if solar:
        out += _bands(hours, [(s["kw"] or 0.0) >= SOLAR_BAND_KW for s in solar], "solar")
    if turnover_c is not None:
        out += _bands(hours, [t["v"] is not None and t["v"] >= turnover_c for t in t_out], "mild",
                      turnover_c=round(turnover_c, 1))
    return out


def _house_waiting(house: Mapping[str, Any]) -> str:
    """Explain a missing solve without making its incomplete inputs a plan."""
    if house.get("room_c") is None or house.get("target_c") is None:
        return "room_missing"
    fit = house.get("fit") or {}
    if not fit.get("published") or not fit.get("ua_w_k"):
        return "heat_loss_learning"
    cooldown = house.get("cooldown") or {}
    if cooldown.get("room_sensor") is False:
        return "room_history_missing"
    if not cooldown.get("published"):
        return "cooldown_learning"
    if not cooldown.get("capacity_kwh_k"):
        return "capacity_unknown"
    return "forecast_missing"


def build(*, day: dt.date, tz: dt.tzinfo, now: float, inp: Mapping[str, Any]) -> dict[str, Any]:
    """The timeline of ``day``; ``inp`` holds the inputs the runner found
    (every key optional): prices, price_kind, export_price, solar_wh,
    measured_out, forecast_t, runs, tank_samples, dhw, house."""
    planning_hours = inp.get("planning_hours")
    hours = planning_hours or day_hours(day, tz)
    end = hours[-1] + H if planning_hours else day_bounds(day, tz)[1]
    price = price_row(hours, inp.get("prices") or [], complete=inp.get("price_kind") == "dynamic" or bool(inp.get("listed_only")))
    solar = solar_row(hours, inp.get("solar_wh") or {}) if inp.get("solar_wh") else []
    fc: Callable[[float], float | None] = inp.get("forecast_t") or (lambda ts: None)
    t_out = t_out_row(hours, now, inp.get("measured_out") or {}, fc)
    dhw = inp.get("dhw") or {}
    house = inp.get("house") or {}
    actions = info_bands(hours, price, solar, t_out, house.get("turnover_c"))
    moves: list[dict[str, Any]] = []
    if dhw.get("cop_at") is not None and dhw.get("reheats"):
        moves = dhw_moves(dhw["reheats"], hours=hours, now=now, price=price, solar=solar, t_out=t_out,
                          cop_at=dhw["cop_at"], heat_kwh=float(dhw.get("heat_kwh") or 2.0),
                          loss_kw=float(dhw.get("loss_kw") or 0.0), export_price=inp.get("export_price"),
                          native_reheats=dhw.get("native_reheats") or (), best_time=dhw.get("best_time"))
        actions += moves
    schedule = inp.get("heating_schedule")
    hp = None
    spl = inp.get("solar_plan") or {}
    if house.get("fit") and house.get("cooldown") and now < end:
        hp = house_plan(hours=hours, now=now, price=price, t_out=t_out, fit=house["fit"], cooldown=house["cooldown"],
                        room_c=house.get("room_c"), target_c=house.get("target_c"),
                        supply_c=house.get("supply_c") or (lambda o: 35.0), cop_at=house.get("cop_at"),
                        hp_max_kw=float(house.get("hp_max_kw") or 3.0), max_heat_kw=house.get("max_heat_kw"),
                        spare={float(r["ts"]): float(r["spare"]) for r in spl.get("rows") or []},
                        export_price=inp.get("export_price"), band_k=house.get("band_k"),
                        defrost_risk=inp.get("defrost_risk"),
                        ahead=inp["look_ahead"](end) if inp.get("look_ahead") else ())
        if hp and hp.get("ok"):
            # A preheat and its coast form one modelled trajectory. Removing
            # just one would also invalidate the savings and temperature plot.
            if schedule is not None and any(not schedule.permits(a["kind"], a["start"], a["end"])
                                            for a in hp["actions"]):
                hp = {"ok": False, "reason": "heating_schedule",
                      "target_c": hp.get("target_c"), "band_k": hp.get("band_k")}
            else:
                actions += hp["actions"]
    tank = [{"ts": t, "v": round(v, 1)} for t, v in inp.get("tank_samples") or [] if hours[0] <= t < min(now, end)]
    plan_tank = (tank_plan(now=max(now, hours[0]), tank_c=dhw.get("tank_c"), loss_k_per_h=dhw.get("loss_k_per_h"),
                           reheats=[m for m in moves], top_c=dhw.get("top_c"), end=end)
                 if now < end and dhw.get("tank_c") is not None else [])
    spare = [{"ts": r["ts"], "kw": round(float(r["spare"]), 2), "pv": round(float(r["pv"]), 2)}
             for r in spl.get("rows") or [] if hours[0] <= r["ts"] < end]
    solar_reason = None
    if spl.get("ok"):
        # Reserve the original shared-compressor slot, not the proposed move.
        # The day plan models a reheat as one hour; no actual duration or write
        # is inferred. Withhold the whole boost rather than retaining its
        # energy estimates after clipping the modeled window.
        native = dhw.get("native_reheats", dhw.get("reheats") or [])
        if any(spl["start"] < start + H and start < spl["end"] for start in native):
            solar_reason = "native_dhw_overlap"
        elif schedule is not None and not schedule.permits("solar_boost", spl["start"], spl["end"]):
            solar_reason = "heating_schedule"
        else:
            actions.append({"kind": "solar_boost", "start": spl["start"], "end": spl["end"],
                            "green_kwh": spl["boost_kwh"], "heat_kwh": spl["heat_kwh"], "extra_k": spl["extra_k"],
                            "basis": "modelled"})
    # Only count future reheats, priced or not. A missing slot is not zero demand.
    remaining = [at for at in dhw.get("reheats") or [] if now <= at < end]
    water_heat = None
    if moves and len(moves) == len(remaining) and (dhw.get("heat_kwh") or 0) > 0:
        water_heat = round(sum(float(dhw["heat_kwh"]) + float(dhw.get("loss_kw") or 0.0)
                               * max(0.0, item["planned"] - item["start"]) / H for item in moves), 2)
    # What the meter will count: the heat over the COP at each reheat's own hour.
    water_el = None
    t_at = {r["ts"]: r["v"] for r in t_out}
    slots = [t_at.get(hours[bisect_right(hours, m["start"]) - 1]) for m in moves]
    if water_heat is not None and all(t is not None for t in slots):
        water_el = round(sum((float(dhw["heat_kwh"]) + float(dhw.get("loss_kw") or 0.0) * max(0.0, m["planned"] - m["start"]) / H)
                             / dhw["cop_at"](t) for m, t in zip(moves, slots, strict=True)), 2)
    planned = [a for a in actions if a["kind"] in ("dhw_reheat", "preheat", "coast", "solar_boost")]
    ahead = sorted((a for a in planned if a["end"] > now), key=lambda a: a["start"])
    saving_cost = sum(a.get("saving_cost") or 0.0 for a in moves) + (hp["saving_cost"] if hp and hp.get("actions") else 0.0)
    saving_kwh = sum(a.get("saving_kwh") or 0.0 for a in moves) + (hp["saving_kwh"] if hp and hp.get("actions") else 0.0)
    return {
        "day": day.isoformat(), "start": hours[0], "end": end, "now": now, "hours": len(hours),
        "price": price, "price_kind": inp.get("price_kind"), "solar": solar, "t_out": t_out,
        "tank": tank, "tank_plan": plan_tank, "spare": spare,
        **({"solar_plan_reason": solar_reason} if solar_reason else {}),
        "defrost_shift": (hp or {}).get("defrost_shift"),
        "estimates": {"heat_kwh": (hp or {}).get("compressor_heat_kwh"),
                      "cop": (hp or {}).get("planned_cop"), "heating_cost": (hp or {}).get("heating_cost"),
                      "dhw_kwh": water_heat,
                      "heating_el_kwh": (hp or {}).get("compressor_el_kwh"), "dhw_el_kwh": water_el},
        "hp_plan": (hp or {}).get("hp_plan") or [], "room_plan": (hp or {}).get("room_plan") or [],
        "room_learning": {"nights": (house.get("cooldown") or {}).get("nights"),
                          "required": MIN_NIGHTS} if house else None,
        "house_waiting": _house_waiting(house) if hp is None and house and now < end else None,
        "house": None if hp is None else {k: hp.get(k) for k in ("ok", "reason", "saving_cost", "saving_kwh",
                                                                  "flat_cost", "plan_cost", "hp_max_kw", "solar_hours",
                                                                  "band_k", "target_c")}
        | {"cop": "measured" if house.get("cop_at") else "carnot", "cap": house.get("cap"),
           "room_c": house.get("room_c")},                     # #672: the room when the plan was made
        "runs": [r for r in inp.get("runs") or [] if r["end"] > hours[0] and r["start"] < end],
        "actions": sorted(actions, key=lambda a: (a["start"], a["kind"])),
        "next": ahead[0] if ahead else None,
        "saving_cost": round(saving_cost, 3), "saving_kwh": round(saving_kwh, 2),
    }
