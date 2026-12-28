"""#643 PR 4: the Cheap hours pre-heat blueprint's live decision and its score.

``decide`` is what the blueprint reads every two minutes (the
``automation.price_shift`` flag): is one of today's planned pre-heat or
coast windows (the house plan of ``engine/day_plan.py``, price / COP) open
now. Solar wins (locked decision 3): while the Solar boost window is open
the price plan waits. A defrost holds a pre-heat back. The other guards are
the blueprint's own inputs: comfort floor and ceiling, minimum on and off
time and the capacity tariff (the plan itself already stays under it).

The advice of the blueprint in Advise mode is scored afterwards on the
dynamic tariff prices (``advice_outcome``): a pre-heat was right
when its hours cost less than the day around them, a coast when they cost
more. Equal quotes and fixed tariffs cannot validate an efficiency shift.
Dynamic hourly prices are kept for a week (``keep_prices``).

Pure: no Home Assistant import.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

H = 3600.0
KINDS = ("preheat", "coast")
TARIFF_EVIDENCE = "dynamic_tariff"
PRICE_KEEP_S = 7 * 86400.0
AROUND_S = 12 * H            # the day around an advised window, for its score
TEXTS = {
    "en": {"preheat": "Pre-heat {start}–{end}: heat costs less now (price ÷ COP), {save} saved today.",
           "coast": "Coast {start}–{end}: dear hours, the house lives on the stored heat."},
    "pl": {"preheat": "Grzanie na zapas {start}–{end}: ciepło kosztuje teraz mniej (cena ÷ COP), oszczędność dzisiaj {save}.",
           "coast": "Korzystanie z zapasu ciepła {start}–{end}: drogie godziny, dom używa zmagazynowanego ciepła."},
    "nl": {"preheat": "Voorstoken {start}–{end}: warmte is nu goedkoper (prijs ÷ COP), {save} bespaard vandaag.",
           "coast": "Uitrollen {start}–{end}: dure uren, het huis teert op de opgeslagen warmte."},
    "fr": {"preheat": "Préchauffe {start}–{end} : la chaleur coûte moins maintenant (prix ÷ COP), {save} économisés aujourd'hui.",
           "coast": "Roue libre {start}–{end} : heures chères, la maison vit sur la chaleur stockée."},
    "it": {"preheat": "Preriscaldo {start}–{end}: il calore costa meno ora (prezzo ÷ COP), {save} risparmiati oggi.",
           "coast": "Inerzia {start}–{end}: ore care, la casa vive del calore accumulato."},
    "de": {"preheat": "Vorheizen {start}–{end}: Wärme ist jetzt günstiger (Preis ÷ COP), heute {save} gespart.",
           "coast": "Trägheit {start}–{end}: teure Stunden, das Haus lebt von der gespeicherten Wärme."},
}

EFFICIENCY_TEXTS = {
    "en": {"preheat": "Pre-heat {start}–{end}: the model sees a better time to heat based on efficiency or available solar.",
           "coast": "Coast {start}–{end}: the model expects stored heat to cover this window."},
    "pl": {"preheat": "Grzanie na zapas {start}–{end}: model widzi lepszą porę ogrzewania dzięki sprawności lub energii słonecznej.",
           "coast": "Korzystanie z zapasu ciepła {start}–{end}: według modelu zmagazynowane ciepło wystarczy na ten okres."},
    "nl": {"preheat": "Voorstoken {start}–{end}: volgens het model is dit een beter moment door rendement of beschikbare zonnestroom.",
           "coast": "Uitrollen {start}–{end}: volgens het model volstaat de opgeslagen warmte."},
    "fr": {"preheat": "Préchauffe {start}–{end} : le modèle prévoit un meilleur créneau grâce au rendement ou au solaire disponible.",
           "coast": "Roue libre {start}–{end} : le modèle prévoit que la chaleur stockée suffit."},
    "it": {"preheat": "Preriscaldo {start}–{end}: il modello prevede un orario migliore per rendimento o solare disponibile.",
           "coast": "Inerzia {start}–{end}: secondo il modello basta il calore accumulato."},
    "de": {"preheat": "Vorheizen {start}–{end}: Das Modell erwartet eine bessere Zeit für Effizienz oder verfügbaren Solarstrom.",
           "coast": "Trägheit {start}–{end}: Laut Modell reicht die gespeicherte Wärme."},
}


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def hhmm(ts: float, tz: dt.tzinfo) -> str:
    return dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")


def tariff_basis(day_plan: Mapping[str, Any]) -> str | None:
    """How a shift has to prove itself. A sensor that lists one rate is judged as a fixed price (#1839)."""
    return "fixed" if day_plan.get("flat_price") is True else day_plan.get("price_kind")


def windows(day_plan: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Today's planned pre-heat and coast windows, by start."""
    acts = (day_plan or {}).get("actions") or []
    return sorted(({"kind": a["kind"], "start": float(a["start"]), "end": float(a["end"])}
                   for a in acts if a.get("kind") in KINDS), key=lambda w: w["start"])


def decide(day_plan: Mapping[str, Any] | None, *, now: float, defrost: bool, solar_want: bool,
           tz: dt.tzinfo = dt.timezone.utc, lang: str = "en") -> dict[str, Any]:
    """Which window is open now (``want`` = its kind), ``window`` the one
    open or next, ``reason`` why nothing is wanted."""
    p = day_plan or {}
    house = p.get("house") or {}
    if not house.get("ok"):
        return {"want": None, "reason": "no_plan", "window": None}
    weather = (p.get("input_freshness") or {}).get("weather") or {}
    if weather.get("status") in ("cached", "partial"):
        return {"want": None, "reason": "forecast_cached", "window": None}
    ws = windows(p)
    cur = next((w for w in ws if w["start"] <= now and w["end"] - now >= 60.0), None)
    nxt = next((w for w in ws if w["start"] > now and w["end"] - w["start"] >= 60.0), None)
    w = cur or nxt
    if w is None:
        return {"want": None, "reason": "done" if ws else "no_action", "window": None}
    # Aggregate plan savings include DHW moves; heating advice may only
    # claim the space-heating comparison. Keep legacy plans readable.
    save = _num(house.get("saving_cost", p.get("saving_cost"))) or 0.0
    # Source type alone says nothing about whether this window is cheap or dear.
    level = "cheap" if w["kind"] == "preheat" else "expensive"
    rows = [r for r in p.get("price") or () if (h := _num(r.get("ts"))) is not None
            and h < w["end"] and h + H > w["start"]]
    texts = (TEXTS if p.get("price_kind") != "fixed" and rows
             and all(r.get("level") == level for r in rows) else EFFICIENCY_TEXTS)
    win = {**w, "minutes": round((w["end"] - max(now, w["start"])) / 60.0), "saving_cost": round(save, 2),
           "text": texts.get(lang, texts["en"])[w["kind"]].format(
               start=hhmm(w["start"], tz), end=hhmm(w["end"], tz), save=f"{save:.2f}")}
    reason = ("not_yet" if cur is None else "solar" if solar_want
              else "defrost" if defrost and w["kind"] == "preheat" else None)
    return {"want": w["kind"] if reason is None else None, "reason": reason, "window": win,
            "price_kind": p.get("price_kind")}


def keep_prices(rows: list[list[float]], price: Sequence[Mapping[str, Any]], now: float) -> list[list[float]]:
    """The hourly prices of the last week (scores the advice)."""
    seen = {float(r[0]): float(r[1]) for r in rows}
    seen.update({float(p["ts"]): float(v) for p in price if (v := _num(p.get("v"))) is not None})
    return [[h, v] for h, v in sorted(seen.items()) if now - h <= PRICE_KEEP_S]


def advice_outcome(rec: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Score only a dynamic tariff comparison, never efficiency or savings."""
    if rec.get("price_kind") != "dynamic":
        return None
    t0, t1, ck = _num(rec.get("slot_ts")), _num(rec.get("check_ts")), _num(rec.get("comfort_k"))
    if t0 is None or t1 is None or ck is None or ck == 0 or t1 <= t0:
        return None
    rows = {h: v for h, v in state.get("dynamic_price_hours") or [] if math.isfinite(h) and math.isfinite(v)}
    inside = sorted((h, v) for h, v in rows.items() if h < t1 and t0 < h + H)
    if (not inside or inside[0][0] > t0 or inside[-1][0] + H < t1
            or any(b[0] - a[0] != H for a, b in pairwise(inside))):
        return None
    around = [v for h, v in rows.items() if t0 - AROUND_S <= h < t1 + AROUND_S]
    if len(around) <= len(inside):
        return None
    mi = sum(v * (min(t1, h + H) - max(t0, h)) for h, v in inside) / (t1 - t0)
    ma = sum(around) / len(around)
    if math.isclose(mi, ma, abs_tol=1e-9):
        return None
    return {"right": mi < ma if ck > 0 else mi > ma, "price_window": round(mi, 4), "price_day": round(ma, 4),
            "evidence": TARIFF_EVIDENCE}
