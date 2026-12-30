"""#651 phase 3: the tank temperature the household needs (advice only).

Pure (no Home Assistant imports).

- The expected draws of a weekday are the profile's slots (phase 2) with a
  chance of at least ``P_EVENT``, joined when they touch.
- Before each draw the tank must hold its energy plus ``RESERVE`` and the
  standing loss since the reheat before it (the schedule's reheat of that
  weekday, else the last reheat seen): needed temperature = ``USABLE_C`` +
  that many kelvin, at least ``MIN_TANK_C``, at most what the heat pump
  reaches without the electric heater. The setpoint must cover the worst
  weekday.
- Against the setpoint: the standing loss scales with tank minus room
  temperature; the hot-water COP drops per kelvin of tank (fitted on own
  runs when their end temperatures spread 5 K, else ``COP_PER_K``). The
  saving is the electricity for the lower temperature per week.
- A scheduled reheat whose biggest draw comes more than ``LATE_H`` after
  it pays that standing loss every day: it should move closer to the draw.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import dhw_stock
from .dhw_profile import WEEKDAYS

P_EVENT = 0.5
RESERVE = 0.2            # 20 % on top of the expected draw
USABLE_C = 40.0          # the tank still gives a shower down to this
MIN_TANK_C = 45.0
ROOM_C = 20.0            # around the tank
COP_PER_K = 0.025        # hot-water COP lost per kelvin of tank (estimate)
MIN_STEP_K = 2.0         # smaller differences are not advised
LATE_H = 12.0

TEXT = {
    "en": ("A {need} °C tank covers your hot water (the worst day: {day} {time}).",
           " Your {sp} °C setpoint costs about {kwh} kWh a week in standing loss and lower COP{eur}.",
           " about €{eur} a month",
           " Your {sp} °C setpoint may run short: raise it to {need} °C.",
           " The {reheat} reheat comes {h} h before the {time} draw on {day}: move it closer."),
    "pl": ("Zasobnik o temperaturze {need} °C pokryje zużycie ciepłej wody (najtrudniejszy dzień: {day} {time}).",
           " Ustawienie {sp} °C kosztuje około {kwh} kWh tygodniowo przez straty postojowe i niższy COP{eur}.",
           " około €{eur} miesięcznie",
           " Przy ustawieniu {sp} °C może zabraknąć ciepłej wody: podnieś je do {need} °C.",
           " Dogrzewanie o {reheat} odbywa się {h} godz. przed poborem o {time} ({day}): zbliż te pory."),
    "nl": ("Een boiler van {need} °C dekt je warm water (de zwaarste dag: {day} {time}).",
           " Je setpoint van {sp} °C kost ongeveer {kwh} kWh per week aan stilstandsverlies en lagere COP{eur}.",
           " ongeveer €{eur} per maand",
           " Je setpoint van {sp} °C kan tekortschieten: zet het op {need} °C.",
           " De opwarming van {reheat} komt {h} u vóór het tappen van {time} op {day}: schuif ze dichterbij."),
    "fr": ("Un ballon à {need} °C couvre votre eau chaude (le jour le plus chargé : {day} {time}).",
           " Votre consigne de {sp} °C coûte environ {kwh} kWh par semaine en pertes et en COP plus bas{eur}.",
           " environ {eur} € par mois",
           " Votre consigne de {sp} °C peut manquer : montez-la à {need} °C.",
           " Le réchauffage de {reheat} arrive {h} h avant le puisage de {time} le {day} : rapprochez-le."),
    "it": ("Un serbatoio a {need} °C copre la tua acqua calda (il giorno peggiore: {day} {time}).",
           " Il tuo setpoint di {sp} °C costa circa {kwh} kWh a settimana in dispersione e COP più basso{eur}.",
           " circa {eur} € al mese",
           " Il tuo setpoint di {sp} °C può non bastare: alzalo a {need} °C.",
           " Il riscaldamento delle {reheat} arriva {h} h prima del prelievo delle {time} di {day}: avvicinalo."),
    "de": ("Ein Speicher mit {need} °C deckt dein Warmwasser (schlechtester Tag: {day} {time}).",
           " Dein Sollwert von {sp} °C kostet etwa {kwh} kWh pro Woche durch Wärmeverlust und niedrigeren COP{eur}.",
           " etwa {eur} € pro Monat",
           " Dein Sollwert von {sp} °C reicht eventuell nicht: Erhöhe ihn auf {need} °C.",
           " Das Aufheizen um {reheat} kommt {h} h vor der Entnahme um {time} am {day}: Lege es näher daran."),
}
DAYS = {
    "en": WEEKDAYS,
    "pl": ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"),
    "nl": ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"),
    "fr": ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
    "it": ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
    "de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
}


def hhmm(sec: float) -> str:
    return f"{int(sec) // 3600 % 24:02d}:{int(sec) % 3600 // 60:02d}"


def events(prof: Mapping[str, Any], weekday: int) -> list[dict[str, Any]]:
    """Expected draws of a weekday (slots with p >= P_EVENT, joined)."""
    day = (prof.get("weekdays") or {}).get(WEEKDAYS[weekday]) or {}
    out: list[dict[str, Any]] = []
    for r in day.get("slots") or []:
        if r["p"] < P_EVENT:
            continue
        if out and out[-1]["last"] == r["slot"] - 1:
            out[-1]["last"] = r["slot"]
            out[-1]["kwh"] = round(out[-1]["kwh"] + r["kwh_draw"], 2)
            out[-1]["p"] = min(out[-1]["p"], r["p"])
        else:
            out.append({"slot": r["slot"], "last": r["slot"], "time": r["time"], "kwh": r["kwh_draw"], "p": r["p"]})
    return out


def kwh_per_k(litres: float) -> float:
    return litres * 4.186 / 3600.0


def needed_c(kwh: float, litres: float, *, loss_k_per_h: float | None, hours: float, cap_c: float | None,
             stock: dhw_stock.Stock | None = None) -> float:
    """Tank temperature that covers ``kwh`` (+ reserve) after ``hours`` of standing loss."""
    k = kwh * (1.0 + RESERVE) / kwh_per_k(litres) + max(0.0, loss_k_per_h or 0.0) * max(0.0, hours)
    t = max(MIN_TANK_C, USABLE_C + k)
    if stock is not None and stock.share is not None:        # #1614: the usable share is the reserve
        t = max(MIN_TANK_C, stock.target_c(kwh) + max(0.0, loss_k_per_h or 0.0) * max(0.0, hours))
    return round(min(t, cap_c) if cap_c is not None else t, 1)


def cop_slope(runs: Sequence[Mapping[str, Any]]) -> tuple[float, str]:
    """Share of the hot-water COP lost per kelvin of tank: fitted on own runs
    (COP against the tank at their end) when they spread 5 K, else the estimate."""
    pts = [(float(r["tank_end_c"]), float(r["cop"])) for r in runs
           if isinstance(r.get("tank_end_c"), (int, float)) and isinstance(r.get("cop"), (int, float))
           and 0.8 < r["cop"] < 8.0]
    if len(pts) >= 8 and max(t for t, _ in pts) - min(t for t, _ in pts) >= 5.0:
        mx = sum(t for t, _ in pts) / len(pts)
        my = sum(c for _, c in pts) / len(pts)
        b = sum((t - mx) * (c - my) for t, c in pts) / sum((t - mx) ** 2 for t, _ in pts)
        if b < 0:
            return round(-b / my, 4), "measured"
    return COP_PER_K, "estimate"


def _reheat_before(slot_s: int, reheats: Sequence[int], fallback_s: int | None) -> tuple[int | None, float]:
    """The last reheat start before a draw (wrapping midnight) and the hours between."""
    cands = list(reheats) or ([fallback_s] if fallback_s is not None else [])
    if not cands:
        return None, 0.0
    best = min(cands, key=lambda r: (slot_s - r) % 86400)
    return best, ((slot_s - best) % 86400) / 3600.0


# #1480: the weekly disinfection heats the tank like a reheat. The bridge's
# field settings name it (2-00: 0 daily, 1..7 Monday..Sunday; 2-02 start hour);
# without them, the run that brought the tank to 60 °C (legionella.last_hot_ts)
# while the disinfection status is "ok" gives its weekday and start.
def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


DISINFECTION_MATCH_S = 3 * 3600          # the peak can follow the run's end (stratification)
SAME_REHEAT_S = 3600                     # within an hour of a scheduled reheat: the same one


def disinfection_reheats(legionella: Mapping[str, Any] | None, runs: Sequence[Mapping[str, Any]],
                         local: Callable[[float], tuple[int, int]]) -> list[dict[str, Any]]:
    """The disinfection runs to add to the advice's reheats (weekday, time_s, source)."""
    leg = legionella or {}
    if leg.get("status") != "ok":
        return []
    sched = leg.get("scheduled") or {}
    day, hour = _num(sched.get("interval")), _num(sched.get("start_hour"))
    if (sched.get("enabled") not in (0, False, "0", "off") and day is not None and day in range(8)
            and hour is not None and 0 <= hour < 24):
        days = range(7) if day == 0 else (int(day) - 1,)
        return [{"weekday": WEEKDAYS[d], "time_s": int(hour * 3600), "source": "field_settings"} for d in days]
    hot = _num(leg.get("last_hot_ts"))
    if hot is None:
        return []
    match = [r for r in runs if _num(r.get("start_ts")) is not None and _num(r.get("end_ts")) is not None
             and float(r["start_ts"]) <= hot <= float(r["end_ts"]) + DISINFECTION_MATCH_S]
    if not match:
        return []
    wd, sec = local(float(max(match, key=lambda r: float(r["start_ts"]))["start_ts"]))
    return [{"weekday": WEEKDAYS[wd], "time_s": int(sec), "source": "observed"}]


def with_disinfection(reheats: dict[str, list[int]], extra: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Add the disinfection runs that are not already a scheduled reheat; return the added ones."""
    added = []
    for d in extra:
        same = reheats.get(d["weekday"], [])
        if any(abs(t - d["time_s"]) < SAME_REHEAT_S for t in same):
            continue
        reheats.setdefault(d["weekday"], []).append(d["time_s"])
        added.append(dict(d))
    return added


def _low_confidence(prof: Mapping[str, Any]) -> bool:
    """#1480: every learned weekday rests on too few days to speak."""
    confs = [d.get("confidence") for d in (prof.get("weekdays") or {}).values()
             if isinstance(d, Mapping) and "confidence" in d]
    return bool(confs) and all(c == "low" for c in confs)


def _observed_draw_days(
    grouped: Mapping[int, list[dict[str, Any]]], last_reheat_s: int | None,
) -> list[dict[str, Any]]:
    """Keep draw timing, not a temperature estimate, without a schedule."""
    days = []
    for wd, evs in grouped.items():
        if evs:
            for event in evs:
                reheat, hours = _reheat_before(event["slot"] * 1800, (), last_reheat_s)
                event.update(reheat=hhmm(reheat) if reheat is not None else None, reheat_day=None,
                             hours=round(hours, 1), weekday=WEEKDAYS[wd], needed_c=None)
            days.append({"weekday": WEEKDAYS[wd], "events": evs, "needed_c": None})
    return days


def advise(prof: Mapping[str, Any], *, litres: float, setpoint_c: float | None, loss: Mapping[str, Any],
           reheats: Mapping[str, Sequence[int]], last_reheat_s: int | None, cop: float | None,
           cop_per_k: float, price: float | None,
           disinfection: Sequence[Mapping[str, Any]] = (), stock: dhw_stock.Stock | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"setpoint_c": setpoint_c, "needed_c": None, "days": [], "advice": None,
                           "late_reheats": [], "reason": None}
    if not prof.get("ready"):
        out["reason"] = prof.get("reason") or "few_days"
        return out
    cap = loss.get("hp_max_tank_c")
    k_h = loss.get("standing_loss_k_per_h")
    day_s = 86400
    week_s = 7 * day_s
    schedule = sorted({wd * day_s + t for wd in range(7)
                       for t in (*reheats.get("daily", ()), *reheats.get(WEEKDAYS[wd], ()))})
    grouped = {wd: events(prof, wd) for wd in range(7)}
    if not schedule:
        days = _observed_draw_days(grouped, last_reheat_s)
        out.update(days=days, reason="no_regular_reheat" if days else "no_pattern")
        return out
    fixed_reheats = {t for t in schedule if any(
        WEEKDAYS[t // day_s] == r["weekday"] and abs(t % day_s - r["time_s"]) < SAME_REHEAT_S
        for r in disinfection)}
    windows: dict[int, list[tuple[float, dict[str, Any]]]] = {}
    for wd, evs in grouped.items():
        for e in evs:
            at = wd * day_s + e["slot"] * 1800
            reheat = min(schedule, key=lambda event: (at - event) % week_s)
            elapsed = (at - reheat) % week_s
            e["reheat"] = hhmm(reheat % day_s)
            e["reheat_day"] = WEEKDAYS[reheat // day_s]
            e["hours"] = round(elapsed / 3600.0, 1)
            e["weekday"] = WEEKDAYS[wd]
            windows.setdefault(reheat, []).append((elapsed, e))

    worst: dict[str, Any] | None = None
    for reheat, group in windows.items():
        drawn_kwh = 0.0
        for _, e in sorted(group, key=lambda event: event[0]):
            drawn_kwh += e["kwh"]
            e["needed_c"] = needed_c(drawn_kwh, litres,
                                     loss_k_per_h=float(k_h) if isinstance(k_h, (int, float)) else None,
                                     hours=e["hours"], cap_c=None, stock=stock)
            if worst is None or e["needed_c"] > worst["needed_c"]:
                worst = e
        big = max((e for _, e in group), key=lambda e: e["kwh"])
        # Disinfection heats the tank, but is not a daily reheat users should move.
        if reheat not in fixed_reheats and big["hours"] > LATE_H:
            out["late_reheats"].append({k: big[k] for k in ("weekday", "time", "reheat", "hours")})
    for wd, evs in grouped.items():
        if evs:
            out["days"].append({"weekday": WEEKDAYS[wd], "events": evs, "needed_c": max(e["needed_c"] for e in evs)})
    if worst is not None and _low_confidence(prof):
        # Keep the per-day view; no verdict, setpoint or reheat hint from single days.
        out.update(reason="low_confidence", late_reheats=[])
        return out
    if worst is None:
        out["reason"] = "no_pattern"
        return out
    need = float(int(-(-worst["needed_c"] // 1)))          # whole degrees, up
    out["needed_c"], out["worst"] = need, {k: worst[k] for k in ("weekday", "time", "needed_c")}
    if isinstance(cap, (int, float)) and need > cap:
        out["reason"] = "insufficient_capacity"
        out["hp_max_tank_c"] = cap
        return out
    if setpoint_c is None:
        out["reason"] = "no_setpoint"
        return out
    diff = round(float(setpoint_c) - need, 1)
    out["diff_k"] = diff
    if diff <= -MIN_STEP_K:
        if not isinstance(cap, (int, float)) or not math.isfinite(cap):
            out.update(reason="capacity_unknown", needed_c=None)
            return out
        out["advice"] = {"kind": "raise", "setpoint_c": need, "from_c": setpoint_c}
        return out
    if diff < MIN_STEP_K:
        out["reason"] = "setpoint_ok"
        return out
    loss_day = loss.get("standing_loss_kwh_day")
    tank = loss.get("standing_loss_tank_c")
    loss_week = 7.0 * float(loss_day) if isinstance(loss_day, (int, float)) else 0.0
    saved_loss = loss_week * diff / (float(tank) - ROOM_C) if isinstance(tank, (int, float)) and tank - ROOM_C > 5.0 else 0.0
    heat = sum(float(d.get("kwh_day") or 0.0) for d in (prof.get("weekdays") or {}).values()) + loss_week
    kwh = None
    if cop:
        kwh = round(max(0.0, heat / cop - (heat - saved_loss) / (cop * (1.0 + cop_per_k * diff))), 2)
    out["advice"] = {"kind": "lower", "setpoint_c": need, "from_c": setpoint_c, "kwh_week": kwh,
                     "loss_kwh_week": round(saved_loss, 2),
                     "eur_month": round(kwh * price * 52 / 12, 2) if kwh is not None and price else None}
    return out


def for_every_run(res: dict[str, Any] | None, runs: Sequence[Mapping[str, Any]], zone: dt.tzinfo, lang: str,
                  following: bool = False) -> dict[str, Any] | None:
    """#1957: one fixed temperature must also cover the hot water and the reserve of every single run."""
    if res and following and runs:
        return {**res, "advice": None, "reason": "setpoint_ok", "text": None}      # DCM already sets one per run
    top = max((run for run in runs if run.get("c") is not None), key=lambda run: float(run["c"]), default=None)
    need = _num((res or {}).get("needed_c"))
    if res is None or top is None or need is None or top["c"] <= need or res.get("reason") == "insufficient_capacity":
        return res
    local = dt.datetime.fromtimestamp(top["ts"], zone)
    out = {**res, "needed_c": top["c"], "worst": {"weekday": WEEKDAYS[local.weekday()], "time": local.strftime("%H:%M"), "needed_c": top["c"]}}
    adv, now = res.get("advice") or {}, _num(res.get("setpoint_c"))
    if now is not None:
        out["diff_k"] = round(now - top["c"], 1)
    if adv.get("kind") == "lower":
        diff, before = adv["from_c"] - top["c"], adv["from_c"] - adv["setpoint_c"]
        less = {k: None if adv.get(k) is None else round(adv[k] * diff / before, 2) for k in ("kwh_week", "loss_kwh_week", "eur_month")}
        out.update(advice={**adv, **less, "setpoint_c": top["c"]} if diff >= MIN_STEP_K else None)
        if diff < MIN_STEP_K:
            out["reason"] = "setpoint_ok"
    elif adv:
        out["advice"] = {**adv, "setpoint_c": top["c"]}
    return {**out, "text": text(out, lang)}


def text(res: Mapping[str, Any], lang: str) -> str | None:
    """The advice in plain words, or None when there is nothing to say."""
    if res.get("needed_c") is None:
        return None
    lead, cost, eur, low, late = TEXT.get(lang, TEXT["en"])
    days = DAYS.get(lang, DAYS["en"])
    w = res["worst"]
    if res.get("reason") == "insufficient_capacity":
        messages = {
            "en": "The hot water you normally use on {day} before {time} is more than one full tank of {cap:g} °C holds. An extra reheat before that keeps the water warm.",
            "pl": "Zwykłe zużycie ciepłej wody w {day} przed {time} przekracza jeden pełny zasobnik o temperaturze {cap:g} °C. Dodatkowe dogrzanie wcześniej utrzyma ciepłą wodę.",
            "nl": "Het warm water dat u op {day} normaal vóór {time} gebruikt, is meer dan één volle tank van {cap:g} °C bevat. Een extra opwarming daarvoor houdt het water warm.",
            "fr": "L'eau chaude que vous utilisez d'habitude le {day} avant {time} dépasse ce que contient un ballon plein à {cap:g} °C. Une réchauffe supplémentaire avant garde l'eau chaude.",
            "it": "L'acqua calda che usa di solito {day} prima delle {time} supera quella di un serbatoio pieno a {cap:g} °C. Un riscaldamento in più prima mantiene l'acqua calda.",
            "de": "Das Warmwasser, das Sie am {day} normalerweise vor {time} verbrauchen, ist mehr, als ein voller Speicher mit {cap:g} °C enthält. Eine zusätzliche Aufheizung davor hält das Wasser warm.",
        }
        out = messages.get(lang, messages["en"]).format(
            cap=res["hp_max_tank_c"], day=days[WEEKDAYS.index(w["weekday"])], time=w["time"])
    else:
        out = lead.format(need=f"{res['needed_c']:g}", day=days[WEEKDAYS.index(w["weekday"])], time=w["time"])
    adv = res.get("advice") or {}
    if adv.get("kind") == "lower" and adv.get("kwh_week") is not None:
        e = eur.format(eur=f"{adv['eur_month']:.2f}") if adv.get("eur_month") is not None else ""
        out += cost.format(sp=f"{adv['from_c']:g}", kwh=f"{adv['kwh_week']:.1f}", eur=":" + e if e else "")
    elif adv.get("kind") == "raise":
        out += low.format(sp=f"{adv['from_c']:g}", need=f"{adv['setpoint_c']:g}")
    for r in (res.get("late_reheats") or [])[:1]:
        out += late.format(reheat=r["reheat"], h=f"{r['hours']:g}", time=r["time"], day=days[WEEKDAYS.index(r["weekday"])])
    return out


def boost_ceiling(usage: Mapping[str, Any], schedule: Mapping[str, Any], slot: Mapping[str, Any],
                  now: float) -> float | None:
    """Limit a native extra boost to the demand served by this exact reheat."""
    advice = usage.get("setpoint_advice") or {}
    days = (usage.get("profile") or {}).get("weekdays") or {}
    loss: Any = usage.get("standing_loss_k_per_h")
    cap: Any = usage.get("hp_max_tank_c")
    start: Any = slot.get("start_ts")
    reheat: Any = slot.get("reheat_ts")
    stamp: Any = advice.get("as_of")
    planned: Any = schedule.get("ts")
    if (schedule.get("source") != "schedule" or (schedule.get("legionella") or {}).get("status") != "ok"
            or (schedule.get("current") or {}).get("enabled") is not True
            or not all(type(x) in (float, int) and math.isfinite(x) for x in (loss, cap, start, reheat, stamp, planned))
            or not (0 <= now - stamp <= 21600 and 0 <= now - planned <= 21600 and 0 <= loss <= 2
                    and start <= now < reheat <= start + 86400)
            or advice.get("reheats") != schedule.get("reheats") or not schedule.get("reheats")):
        return None
    needs = []
    for day in advice.get("days", []):
        for event in day["events"]:
            if (event["reheat_day"], event["reheat"]) != (slot.get("weekday"), slot.get("reheat")):
                continue
            if days.get(day["weekday"], {}).get("days", 0) < 3 or event["p"] < 0.6:
                return None
            needs.append(event["needed_c"])
    if not needs:
        return None
    target = math.ceil(max(needs) + loss * (reheat - start) / 3600)
    return float(target) if MIN_TANK_C <= target <= min(60, cap) else None
