"""The best start of the next hot-water reheat (#1581).

Pure module (no Home Assistant imports). Every start time of the reheat's own
day is worked out in the same way: the heat the tank will need by then, the COP the unit
reached at that outdoor temperature, how much of the run the solar panels can
carry after the house, and what the rest costs. Cheapest first; at the same
price the start with the most own solar power; then the best COP. Solar power that
would otherwise charge the battery is not lost, so it only counts for what
storing it costs. The sun alone moves a run when it carries a good part of it.

A later start is only offered when hardly any hot water is expected before the
moved run ends. An earlier start pays for the heat the tank loses while waiting.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import tzinfo
from typing import Any

from .dhw_boost import BOOST_MIN, MOVE_LEAD_S, _reheats_ahead, _sod, _weekday, target_temp
from .dhw_extra import SOLAR_MARGIN
from .dhw_schedule import MIN_GAIN_COP, MIN_GAIN_KWH, SLOT_S, WINDOW, civil_stamp, cop_at, hhmm

HOUR, DAY_S = 3600.0, 86400.0
RUN_H = (0.25, 5.0)         # a run shorter or longer than this is not a normal reheat
MAINS_C = 15.0              # an empty tank holds mains water
QUIET_KWH = 0.5             # washing hands is no reason to keep the reheat where it is
MIN_GAIN_COST = 0.05        # money: less is not worth a changed schedule
MIN_GAIN_SOLAR = 0.3        # kWh more own solar at no extra cost
MIN_SOLAR_SHARE = 1 / 3     # ... and at least this part of the run (#1865)
STORED_LOSS = 0.15          # what a home battery loses between charging and use
SAME_COST = 0.02            # starts this close in price are chosen on solar power
TEXTS = {
    "en": "Move the {reheat} hot-water reheat to {start}: {solar} of {kwh} kWh from your own solar panels (at {reheat}: {solar_r}), COP {cop}{money}.",
    "pl": "Przesuń dogrzewanie CWU z {reheat} na {start}: {solar} z {kwh} kWh z własnych paneli słonecznych (o {reheat}: {solar_r}), COP {cop}{money}.",
    "nl": "De warmwateropwarming van {reheat} verplaatsen naar {start}: {solar} van {kwh} kWh uit je eigen zonnepanelen (om {reheat}: {solar_r}), COP {cop}{money}.",
    "fr": "Déplacer la chauffe de l'eau chaude de {reheat} à {start} : {solar} des {kwh} kWh viennent de vos panneaux solaires (à {reheat} : {solar_r}), COP {cop}{money}.",
    "it": "Spostare il riscaldamento dell'acqua calda delle {reheat} alle {start}: {solar} dei {kwh} kWh dai tuoi pannelli solari (alle {reheat}: {solar_r}), COP {cop}{money}.",
    "de": "Das Warmwasser-Aufheizen von {reheat} auf {start} verschieben: {solar} von {kwh} kWh aus der eigenen Solaranlage (um {reheat}: {solar_r}), COP {cop}{money}.",
}
MONEY = {"en": ", {cost} cheaper",
"pl": ", o {cost} taniej", "nl": ", {cost} goedkoper", "fr": ", {cost} de moins", "it": ", {cost} in meno",
         "de": ", {cost} günstiger"}


def run_hours(kwh_heat: float, kw: float | None) -> float:
    """How long the run takes at the output the unit showed; an hour when that is not known."""
    return min(RUN_H[1], max(RUN_H[0], kwh_heat / kw)) if kw else 1.0


def tank_heat(start: float, *, since: float, tank_c: float, target_c: float, kwh_k: float, loss_k_per_h: float,
              draws: Sequence[tuple[float, float]], missing: float | None = None) -> float:
    """The heat (kWh) a run at ``start`` has to put back: every run is as long as the tank is cold.

    ``tank_c`` is the tank at ``since``; the expected draws and the standing loss up to the start come off it.
    """
    used = sum(kwh for ts, kwh in draws if since <= ts < start)
    gap = kwh_k * (target_c - tank_c) if missing is None else missing      # #1614: the lower half can be cold
    cold = gap + kwh_k * loss_k_per_h * max(0.0, start - since) / HOUR + used
    return min(kwh_k * max(5.0, target_c - MAINS_C), max(kwh_k * 5.0, cold))


def _parts(start: float, hours: float, offset: float) -> list[tuple[float, float]]:
    """(start of the clock hour, hours of the run in it)."""
    out, ts, end = [], start, start + hours * HOUR
    while ts < end - 1:
        bucket = math.floor((ts - offset) / HOUR) * HOUR + offset
        stop = min(end, bucket + HOUR)
        out.append((bucket, (stop - ts) / HOUR))
        ts = stop
    return out


def run(start: float, *, heat: float, cop: float, hours: float, solar: Mapping[float, float],
        export: Mapping[float, float], price: Callable[[float], float | None],
        export_rate: float | None) -> dict[str, Any]:
    """One start: electricity, own solar in it and the cost (None without a price).

    ``solar`` is what the panels make above the house, ``export`` the part of it
    that would otherwise be sold; only that part changes the bill.
    """
    kwh, own, cost = heat / cop, 0.0, 0.0
    known = True
    offset = next(iter(solar), 0.0) % HOUR
    for bucket, share in _parts(start, hours, offset):
        need = kwh * share / hours
        own += min(need, solar.get(bucket, 0.0) * share / SOLAR_MARGIN)
        tariff = price(bucket)
        if tariff is None:
            known = False
            continue
        cost += need * tariff
        if export_rate is not None:
            # Import avoided and export forgone are both signed rates.
            cost += min(need, export.get(bucket, 0.0) * share / SOLAR_MARGIN) * (export_rate - tariff)
    free = own
    if any(start - HOUR < h < start + DAY_S for h in export):
        # The battery still fills from what would be sold later; the rest it would have kept.
        free = min(own, sum(v for h, v in export.items() if start - HOUR < h < start + DAY_S) / SOLAR_MARGIN)
        free += (own - free) * STORED_LOSS
    return {"ts": start, "cop": round(cop, 2), "kwh": round(kwh, 3), "solar_kwh": round(own, 3), "free_kwh": round(free, 3),
            "cost": round(cost, 3) if known else None}


def _better(row: Mapping[str, Any], usual: Mapping[str, Any]) -> bool:
    """Worth a changed schedule: cheaper, or as cheap with more solar or less electricity."""
    more = row["free_kwh"] - usual["free_kwh"] >= MIN_GAIN_SOLAR and row["free_kwh"] >= MIN_SOLAR_SHARE * row["kwh"]
    if usual["cost"] is not None:
        # Heating earlier costs a little standing loss; more own solar is worth that much.
        if row["cost"] is None or row["cost"] > usual["cost"] + (SAME_COST if more else 0.005):
            return False
        if usual["cost"] - row["cost"] >= MIN_GAIN_COST:
            return True
    return bool(more or usual["kwh"] - row["kwh"] >= MIN_GAIN_KWH and row["cop"] - usual["cop"] >= MIN_GAIN_COP)


def _pick(rows: Sequence[dict[str, Any]], usual: Mapping[str, Any]) -> dict[str, Any] | None:
    good = [r for r in rows if r["why"] is None and _better(r, usual)]
    if not good:
        return None
    if usual["cost"] is not None:
        low = min(r["cost"] for r in good)
        good = [r for r in good if r["cost"] <= low + SAME_COST]
    most = max(r["free_kwh"] for r in good)
    good = [r for r in good if r["free_kwh"] >= most - 0.05]
    return min(good, key=lambda r: (r["kwh"], abs(r["ts"] - usual["ts"]) if r["solar_kwh"] else r["ts"]))


def plan(items: Sequence[Mapping[str, Any]], *, days: Sequence[tuple[float, str]], now: float,
         t_at: Callable[[float], float | None], model: Mapping[str, Any] | None, kwh_heat: float,
         tank: Mapping[str, float] | None = None, missing: float | None = None, kw: float | None = None, solar: Mapping[float, float] | None = None,
         export: Mapping[float, float] | None = None, price: Callable[[float], float | None] = lambda _: None,
         export_rate: float | None = None, draws: Sequence[tuple[float, float]] = (),
         fits: Callable[[str, int, int], bool] = lambda *_: True, loss_kw: float = 0.0,
         setpoint_c: float | None = None, loss_k_per_h: float | None = None, max_c: float | None = None,
         lang: str = "en", currency: str = "", window: tuple[int, int] = WINDOW, zone: tzinfo | None = None,
         moved: tuple[float, float] | None = None, priced: bool = False,
         wish: Callable[[float, float], float | None] = lambda *_: None,
         room_advice: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """The next reheat worth moving, and every start of that day for the card.

    ``moved`` is a run that already moved: (its start now, its usual time). ``stay`` then tells
    whether that is still worth it; it is left out while the sun or a ``priced`` cost is unknown.
    ``wish`` gives the start another planner chose for a day (#1893). It replaces the comparison, not the checks.
    """
    ahead = _reheats_ahead(items, days, now, zone)
    nxt = {"ts": ahead[0], "time": hhmm(_sod(ahead[0], days, zone))} if ahead else None
    if model is None or not ahead:
        return {"boost": None, "reason": "few_runs" if model is None else "no_reheats", "next_reheat": nxt,
                "compare": None}
    solar, export = solar or {}, export or {}
    first: dict[str, Any] | None = None

    def at(ts: float, reheat: float, need: float, hours: float) -> dict[str, Any] | None:
        out = t_at(ts + (hours * HOUR / 2 if kw else 0.0))
        if out is None:
            return None
        heat = need + loss_kw * max(0.0, reheat - ts) / HOUR
        return {**run(ts, heat=heat, cop=cop_at(model, out), hours=hours, solar=solar, export=export, price=price,
                      export_rate=export_rate), "t_out": round(out, 1), "start": hhmm(_sod(ts, days, zone))}

    def heat_at(ts: float, i: int) -> float:
        if tank is None:
            return kwh_heat
        # After an earlier run in between, the tank is back at its target.
        since, temp = (ahead[i - 1], tank["target_c"]) if i else (now, tank["tank_c"])
        return tank_heat(ts, since=since, tank_c=temp, target_c=tank["target_c"], kwh_k=tank["kwh_k"],
                         loss_k_per_h=loss_k_per_h or 0.0, draws=draws, missing=None if i else missing)

    stay: dict[str, bool] = {}
    if moved is not None and ahead[0] == moved[0] and solar and wish(ahead[0] - DAY_S / 2, ahead[0] + DAY_S / 2) is None:
        need = heat_at(moved[1], 0)
        here, back = (at(ts, moved[1], need, run_hours(need, kw)) for ts in moved)
        if here and back and not (priced and None in (here["cost"], back["cost"])):
            stay["stay"] = _better(here, back)

    for i, reheat in enumerate(ahead):
        need = heat_at(reheat, i)
        hours = run_hours(need, kw)
        usual = at(reheat, reheat, need, hours)
        if usual is None:
            continue
        midnight = max((d for d, _ in days if d <= reheat), default=days[0][0])
        weekday = _weekday(reheat, days)
        before = max((d for d in ahead[:i]), default=now - SLOT_S)
        after = ahead[i + 1] if i + 1 < len(ahead) else math.inf
        rows = []
        day_end = civil_stamp(midnight, 86400, zone) or midnight + 86400
        asked = wish(max(midnight, before + SLOT_S), min(day_end, after))
        asked = None if asked is None else asked - asked % SLOT_S
        extra = set() if asked is None else {int(_sod(asked, days, zone))}
        for sod in sorted({*range(window[0], window[1] + 1, SLOT_S)} | extra):
            ts = civil_stamp(midnight, sod, zone)
            if ts is None:
                continue
            row = at(ts, reheat, need, hours) if ts != reheat else None
            if row is None:
                continue
            late = sum(kwh for t, kwh in draws if reheat <= t < ts + hours * HOUR) if ts > reheat else 0.0
            row["why"] = ("passed" if ts < now + MOVE_LEAD_S else "taken" if ts <= before or ts >= after
                          else "water_needed" if late > QUIET_KWH
                          else None if fits(weekday, int(_sod(reheat, days, zone)), sod) else "no_room")
            rows.append(row)
        follow = next((r for r in [*rows, {**usual, "why": None}] if r["ts"] == asked and r["why"] is None), None)
        best = _pick(rows, usual) if follow is None else follow if asked != reheat else None
        shown = [{k: r[k] for k in ("ts", "start", "cop", "kwh", "solar_kwh", "cost", "t_out", "why")}
                 for r in sorted([*rows, {**usual, "why": None}], key=lambda r: r["ts"])
                 if r["ts"] in (reheat, (best or usual)["ts"]) or not _sod(r["ts"], days, zone) % HOUR]
        compare = {"weekday": weekday, "usual": usual["start"], "usual_ts": reheat, "best": (best or usual)["start"],
                   "best_ts": (best or usual)["ts"], "minutes": round(hours * 60), "heat_kwh": round(need, 1), "starts": shown,
                   "solar_known": any(midnight <= h < day_end for h in solar),
                   "price_known": usual["cost"] is not None, "ts": now, **({"by": "emhass"} if follow else {})}
        if room_advice is not None:
            compare["room_advice"] = room_advice(rows, usual, best, hours)
        first = first or compare
        if best is None:
            continue
        saved = None if usual["cost"] is None or best["cost"] is None else round(usual["cost"] - best["cost"], 2)
        boost = {"start_ts": best["ts"], "end_ts": best["ts"] + BOOST_MIN * 60.0, "start": best["start"],
                 "reheat_ts": reheat, "reheat": usual["start"], "t_out": best["t_out"], "cop": best["cop"],
                 "reheat_t_out": usual["t_out"], "reheat_cop": usual["cop"],
                 "saving_kwh": round(usual["kwh"] - best["kwh"], 2), "minutes": BOOST_MIN, "kind": "move",
                 "weekday": weekday, "solar_kwh": best["solar_kwh"], "reheat_solar_kwh": usual["solar_kwh"],
                 "kwh": best["kwh"], "saving_cost": saved,
                 "target_c": target_temp(setpoint_c, loss_k_per_h, (reheat - best["ts"]) / HOUR, max_c)}
        code = lang if lang in TEXTS else "en"
        money = MONEY[code].format(cost=f"{currency} {saved:.2f}".strip()) if saved and saved >= 0.01 else ""
        boost["text"] = TEXTS[code].format(
            reheat=boost["reheat"], start=boost["start"], solar=f"{best['solar_kwh']:.1f}", kwh=f"{best['kwh']:.1f}",
            solar_r=f"{usual['solar_kwh']:.1f}", cop=f"{best['cop']:.1f}", money=money)
        return {"boost": boost, "reason": None, "next_reheat": nxt, "compare": compare, **stay}
    return {"boost": None, "reason": "no_gain", "next_reheat": nxt, "compare": first, **stay}
