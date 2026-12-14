"""#643 PR 4: the Cheap hours pre-heat blueprint's live decision and its score.

``decide`` is what the blueprint reads every two minutes (the
``automation.price_shift`` flag): is one of today's planned pre-heat or
coast windows (the house plan of ``engine/day_plan.py``, price / COP) open
now. Solar wins (locked decision 3): while the Solar boost window is open
the price plan waits. A defrost holds a pre-heat back. The other guards are
the blueprint's own inputs: comfort floor and ceiling, minimum on and off
time and the capacity tariff (the plan itself already stays under it).

The advice of the blueprint in Advise mode is scored afterwards on the
prices that were really paid (``advice_outcome``): a pre-heat was right
when its hours cost less than the day around them, a coast when they cost
more. The hourly prices are kept for a week (``keep_prices``).

Pure: no Home Assistant import.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

H = 3600.0
KINDS = ("preheat", "coast")
PRICE_KEEP_S = 7 * 86400.0
AROUND_S = 12 * H            # the day around an advised window, for its score
TEXTS = {
    "en": {"preheat": "Pre-heat {start}–{end}: heat costs less now (price ÷ COP), {save} saved today.",
           "coast": "Coast {start}–{end}: dear hours, the house lives on the stored heat."},
    "nl": {"preheat": "Voorstoken {start}–{end}: warmte is nu goedkoper (prijs ÷ COP), {save} bespaard vandaag.",
           "coast": "Uitrollen {start}–{end}: dure uren, het huis teert op de opgeslagen warmte."},
    "fr": {"preheat": "Préchauffe {start}–{end} : la chaleur coûte moins maintenant (prix ÷ COP), {save} économisés aujourd'hui.",
           "coast": "Roue libre {start}–{end} : heures chères, la maison vit sur la chaleur stockée."},
    "it": {"preheat": "Preriscaldo {start}–{end}: il calore costa meno ora (prezzo ÷ COP), {save} risparmiati oggi.",
           "coast": "Inerzia {start}–{end}: ore care, la casa vive del calore accumulato."},
}


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def hhmm(ts: float, tz: dt.tzinfo) -> str:
    return dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")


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
    ws = windows(p)
    cur = next((w for w in ws if w["start"] <= now and w["end"] - now >= 60.0), None)
    nxt = next((w for w in ws if w["start"] > now and w["end"] - w["start"] >= 60.0), None)
    w = cur or nxt
    if w is None:
        return {"want": None, "reason": "done" if ws else "no_action", "window": None}
    save = _num(p.get("saving_cost")) or 0.0
    win = {**w, "minutes": round((w["end"] - max(now, w["start"])) / 60.0), "saving_cost": round(save, 2),
           "text": TEXTS.get(lang, TEXTS["en"])[w["kind"]].format(
               start=hhmm(w["start"], tz), end=hhmm(w["end"], tz), save=f"{save:.2f}")}
    reason = ("not_yet" if cur is None else "solar" if solar_want
              else "defrost" if defrost and w["kind"] == "preheat" else None)
    return {"want": w["kind"] if reason is None else None, "reason": reason, "window": win}


def keep_prices(rows: list[list[float]], price: Sequence[Mapping[str, Any]], now: float) -> list[list[float]]:
    """The hourly prices of the last week (scores the advice)."""
    seen = {float(r[0]): float(r[1]) for r in rows}
    seen.update({float(p["ts"]): float(v) for p in price if (v := _num(p.get("v"))) is not None})
    return [[h, v] for h, v in sorted(seen.items()) if now - h <= PRICE_KEEP_S]


def advice_outcome(rec: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Were the advised hours cheaper (pre-heat, ``comfort_k`` > 0) or
    dearer (coast) than the day around them, at the prices paid."""
    t0, t1, ck = _num(rec.get("slot_ts")), _num(rec.get("check_ts")), _num(rec.get("comfort_k"))
    rows = [(float(h), float(v)) for h, v in state.get("price_hours") or []]
    if t0 is None or t1 is None or ck is None or ck == 0 or t1 <= t0:
        return None
    inside = [v for h, v in rows if t0 <= h < t1]
    around = [v for h, v in rows if t0 - AROUND_S <= h < t1 + AROUND_S]
    if not inside or len(around) <= len(inside):
        return None
    mi, ma = sum(inside) / len(inside), sum(around) / len(around)
    return {"right": mi < ma if ck > 0 else mi > ma, "price_window": round(mi, 4), "price_day": round(ma, 4)}
