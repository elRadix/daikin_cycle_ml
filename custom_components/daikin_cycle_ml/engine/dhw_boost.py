"""#642 PR 2: Smart hot water, boost-only.

Pure module (no Home Assistant imports). The Daikin schedule (or the
pattern learned from the runs, #642 PR 1) stays as it is. Before a
reheat that runs at a poor hot-water COP (night, cold), a boost
("powerful" / DHW boost) in a warmer slot heats the tank, so the
scheduled reheat finds it hot and does little or nothing.

``plan`` picks, for the reheats of the next 24 h, the best slot inside the
comfort window before each one (expected COP from the forecast and the
hot-water COP per outdoor temperature). ``decide`` is the live check the
blueprint reads every few minutes: is the boost due now, and do the
guards allow it (tank already hot, defrost)? The capacity peak guard is
in the blueprint (the P1 meter's quarter-hour demand).

The weekly disinfection is never touched: a boost only adds heat.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, tzinfo
from typing import Any

from .dhw_schedule import MIN_GAIN_COP, MIN_GAIN_KWH, SLOT_S, WINDOW, civil_stamp, cop_at, hhmm

BOOST_MIN = 60              # default boost length
MOVE_LEAD_S = 900.0         # a moved reheat is planned at least 15 min ahead (the schedule write)
HORIZON_S = 86400.0         # reheats of the next 24 h
HOT_MARGIN_K = 3.0          # the tank counts as hot this close to the setpoint
REASONS = ("few_runs", "no_reheats", "no_gain",                       # plan
           "no_plan", "not_yet", "done", "tank_hot", "defrost")            # decide (the capacity peak: blueprint)
TEXTS = {
    "en": "Boost the hot water at {start} (outdoor {t_out} °C, COP {cop}) so the {reheat} reheat (COP {cop_r}) has little left to do: about {kwh} kWh less electricity.",
    "pl": "Doładuj CWU o {start} (na zewnątrz {t_out} °C, COP {cop}), aby dogrzewaniu o {reheat} (COP {cop_r}) zostało niewiele pracy: około {kwh} kWh mniej prądu.",
    "nl": "Warm water boosten om {start} (buiten {t_out} °C, COP {cop}), dan heeft de opwarming van {reheat} (COP {cop_r}) weinig meer te doen: ongeveer {kwh} kWh minder stroom.",
    "fr": "Booster l'eau chaude à {start} (extérieur {t_out} °C, COP {cop}) : la chauffe de {reheat} (COP {cop_r}) n'aura presque plus rien à faire, environ {kwh} kWh d'électricité en moins.",
    "it": "Boost dell'acqua calda alle {start} (esterno {t_out} °C, COP {cop}): il riscaldamento delle {reheat} (COP {cop_r}) avrà poco da fare, circa {kwh} kWh di elettricità in meno.",
    "de": "Warmwasser-Boost um {start} (außen {t_out} °C, COP {cop}): Das Aufheizen um {reheat} (COP {cop_r}) hat wenig zu tun, etwa {kwh} kWh weniger Strom.",
}

MOVE_TEXTS = {
    "en": "Move the {reheat} hot-water reheat (COP {cop_r}) to {start} (outdoor {t_out} °C, COP {cop}): about {kwh} kWh less electricity, still one run.",
    "pl": "Przesuń dogrzewanie CWU z {reheat} (COP {cop_r}) na {start} (na zewnątrz {t_out} °C, COP {cop}): około {kwh} kWh mniej prądu, nadal jeden cykl.",
    "nl": "De warmwateropwarming van {reheat} (COP {cop_r}) verplaatsen naar {start} (buiten {t_out} °C, COP {cop}): ongeveer {kwh} kWh minder stroom, nog steeds één run.",
    "fr": "Déplacer la chauffe de l'eau chaude de {reheat} (COP {cop_r}) à {start} (extérieur {t_out} °C, COP {cop}) : environ {kwh} kWh d'électricité en moins, toujours une seule chauffe.",
    "it": "Spostare il riscaldamento dell'acqua calda delle {reheat} (COP {cop_r}) alle {start} (esterno {t_out} °C, COP {cop}): circa {kwh} kWh di elettricità in meno, sempre un solo ciclo.",
    "de": "Das Warmwasser-Aufheizen von {reheat} (COP {cop_r}) auf {start} verschieben (außen {t_out} °C, COP {cop}): etwa {kwh} kWh weniger Strom, weiterhin ein einzelner Takt.",
}



def _reheats_ahead(items: Sequence[Mapping[str, Any]], days: Sequence[tuple[float, str]],
                   now: float, zone: tzinfo | None = None) -> list[float]:
    """Start times of the reheats in (now, now + 24 h]."""
    out: set[float] = set()
    for day_start, weekday in days:
        for it in items:
            if it.get("weekday") in (weekday, "daily"):
                ts = civil_stamp(day_start, float(it["time_s"]), zone)
                if ts is None:
                    return []  # unknown switching instant: do not optimise around it
                if now < ts <= now + HORIZON_S:
                    out.add(ts)
    return sorted(out)


def plan(items: Sequence[Mapping[str, Any]], *, days: Sequence[tuple[float, str]], now: float,
         t_at: Callable[[float], float | None], model: Mapping[str, Any] | None,
         kwh_heat: float, window: tuple[int, int] = WINDOW, boost_min: int = BOOST_MIN,
         lang: str = "en", setpoint_c: float | None = None, loss_k_per_h: float | None = None,
         max_c: float | None = None, move: bool = False, zone: tzinfo | None = None) -> dict[str, Any]:
    """The next boost worth doing, or a reason why none is; with the next
    reheat in the coming 24 h (#652 Hot water tab).

    beta.2: ``target_c`` is the tank temperature the plan heats to: the
    setpoint plus the standing loss between the boost and the reheat it
    replaces, so the tank holds what the reheat would have given; capped at
    ``max_c``. None without a setpoint.

    ``move`` (beta.2, move mode): the slot replaces the reheat instead of
    coming on top of it, so it may also be later the same day (before the
    next reheat); the slot must be at least ``MOVE_LEAD_S`` ahead so the
    moved schedule can be written first."""
    ahead = _reheats_ahead(items, days, now, zone)
    nxt = {"ts": ahead[0], "time": hhmm(_sod(ahead[0], days, zone))} if ahead else None
    if model is None:
        return {"boost": None, "reason": "few_runs", "next_reheat": nxt}
    if not ahead:
        return {"boost": None, "reason": "no_reheats", "next_reheat": None}
    length = boost_min * 60.0
    for i, reheat in enumerate(ahead):
        t_r = t_at(reheat)
        if t_r is None:
            continue
        cop_r = cop_at(model, t_r)
        prev = ahead[i - 1] if i else now - SLOT_S
        nxt_r = ahead[i + 1] if i + 1 < len(ahead) else None
        best: tuple[float, float, float] | None = None
        for day_start, day_name in days:
            if move and day_name != _weekday(reheat, days):
                continue                      # a move stays on the reheat's own day
            for slot in range(window[0], window[1] + 1, SLOT_S):
                ts = civil_stamp(day_start, slot, zone)
                if ts is None:
                    continue
                if move:
                    # ahead enough to write the schedule, between the reheats around it
                    if ts == reheat or ts <= prev or ts < now + MOVE_LEAD_S or (nxt_r is not None and ts >= nxt_r):
                        continue
                # in the future (or the slot running now), after the reheat before, done before this one
                elif ts <= prev or ts + length > reheat or ts + SLOT_S <= now:
                    continue
                t = t_at(ts)
                if t is not None and (best is None or cop_at(model, t) > best[2]):
                    best = (ts, t, cop_at(model, t))
        if best is None:
            continue
        save = kwh_heat / cop_r - kwh_heat / best[2]
        if save < MIN_GAIN_KWH or best[2] - cop_r < MIN_GAIN_COP:
            continue
        boost = {"start_ts": best[0], "end_ts": best[0] + length, "start": hhmm(_sod(best[0], days, zone)),
                 "reheat_ts": reheat, "reheat": hhmm(_sod(reheat, days, zone)),
                 "t_out": round(best[1], 1), "cop": round(best[2], 2),
                 "reheat_t_out": round(t_r, 1), "reheat_cop": round(cop_r, 2),
                 "saving_kwh": round(save, 2), "minutes": boost_min, "kind": "move" if move else "boost",
                 "weekday": _weekday(reheat, days),
                 "target_c": target_temp(setpoint_c, loss_k_per_h, (reheat - best[0]) / 3600.0, max_c)}
        texts = MOVE_TEXTS if move else TEXTS
        boost["text"] = texts.get(lang, texts["en"]).format(
            start=boost["start"], t_out=boost["t_out"], cop=f"{best[2]:.1f}", reheat=boost["reheat"],
            cop_r=f"{cop_r:.1f}", kwh=f"{save:.1f}")
        return {"boost": boost, "reason": None, "next_reheat": nxt}
    return {"boost": None, "reason": "no_gain", "next_reheat": nxt}


def target_temp(setpoint_c: float | None, loss_k_per_h: float | None, lead_h: float,
                max_c: float | None) -> float | None:
    """The setpoint raised by the standing loss over ``lead_h`` hours (whole
    degrees, up), never above ``max_c``; None without a setpoint."""
    if setpoint_c is None:
        return None
    t = float(setpoint_c) + max(0.0, float(loss_k_per_h or 0.0)) * max(0.0, lead_h)
    t = float(math.ceil(t - 1e-9))
    return min(t, float(max_c)) if max_c is not None else t


def _weekday(ts: float, days: Sequence[tuple[float, str]]) -> str:
    """The weekday of ``ts`` among the days passed in."""
    return max(((d, w) for d, w in days if d <= ts), default=days[0])[1]


def _sod(ts: float, days: Sequence[tuple[float, str]], zone: tzinfo | None = None) -> float:
    """Seconds of the local day of ``ts`` (the day starts passed in)."""
    if zone is not None:
        local = datetime.fromtimestamp(ts, zone)
        return local.hour * 3600 + local.minute * 60 + local.second + local.microsecond / 1e6
    start = max((d for d, _ in days if d <= ts), default=days[0][0])
    return ts - start


def decide(planned: Mapping[str, Any] | None, *, now: float, tank_c: float | None,
           setpoint_c: float | None, defrost: bool = False) -> dict[str, Any]:
    """Whether the boost runs now. ``want`` is True only inside the planned
    slot with every guard passing; ``reason`` names what stopped it."""
    boost = (planned or {}).get("boost") if isinstance(planned, Mapping) else None
    if not isinstance(boost, Mapping):
        return {"want": False, "reason": "no_plan", "boost": None}
    out: dict[str, Any] = {"want": False, "reason": None, "boost": dict(boost)}
    if now < float(boost["start_ts"]):
        out["reason"] = "not_yet"
    elif now >= float(boost["end_ts"]):
        out["reason"] = "done"
    elif tank_c is not None and setpoint_c is not None and tank_c >= setpoint_c - HOT_MARGIN_K:
        out["reason"] = "tank_hot"
    elif defrost:
        out["reason"] = "defrost"
    else:
        out["want"] = True
    return out
