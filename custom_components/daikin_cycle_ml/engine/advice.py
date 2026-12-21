"""#645 PR1: the advice contract and its shadow score.

Pure module (no Home Assistant imports). A blueprint in Advise mode
reports what it *would* do through ``report_action`` with ``kind: advice``
instead of writing. One record per advice, kept in the control state
(``state["advice"]``, newest last)::

    {"id", "automation", "blueprint", "role", "ts", "expires_ts",
     "action", "best_time", "why", "expected": {kwh, cost}, "lost": {kwh, cost},
     "confidence", "confidence_reason", "comfort", "comfort_k",
     "status": open / approved / followed / dismissed / expired / superseded / none,
     "ask": the blueprint is in Ask mode, "approved_ts",
     "room_err_k": room error when advised, "outcome": {...}}

- An empty ``action`` is stored as **no advice** with its reason
  (``status: none``), so the score never counts silence as agreement.
- A new advice of the same automation supersedes the open one. A "no
  advice" report does not withdraw an advice whose time window
  (``check_ts``) is still ahead or running, unless it waits for an Ask
  answer: it expires normally and gets its outcome (#1468).
- A write by the same automation while its advice is open marks it
  ``followed`` (Act mode, or the user applied it).
- The user can dismiss an open advice (``dismissed``, #645 PR2): it is
  not followed and not counted as missed, but still scored.
- Ask mode (#645 PR4): an advice reported with ``ask`` waits for the
  user's Apply (mobile app action or the card): ``approved``. The
  blueprint then applies exactly that step, which marks it ``followed``.
- After it expires an advice is scored by the outcome function of its
  role. Room roles (trim, start / stop, turnover guard): was the advised
  comfort direction what the room needed? Roles without an outcome
  function stay ``unscored`` until their measurement exists.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

from . import price_shift as _price_shift
from . import solar_boost as _solar_boost

MAX_RECORDS = 200
MAX_LOG_ROWS = 30
KEEP_S = 35 * 86400.0
DEFAULT_EXPIRES_H = 6.0
MAX_EXPIRES_H = 72.0
CONFIDENCE = ("high", "medium", "low")
GOOD_ERR_K = 0.5          # the room was on target
ROOM_ROLES = frozenset({"lwt_offset", "start_stop", "turnover_guard"})
DHW_GAIN_K = 1.0          # #642 PR 2: the boost slot was this much warmer than the reheat
TEXT_MAX = 160
LIVE = ("open", "approved")   # an advice that still applies


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _text(v: Any) -> str:
    return "" if v is None else str(v).strip()[:TEXT_MAX]


def _money(kwh: Any, cost: Any) -> dict[str, float] | None:
    k, c = _num(kwh), _num(cost)
    if k is None and c is None:
        return None
    out: dict[str, float] = {}
    if k is not None:
        out["kwh"] = round(k, 3)
    if c is not None:
        out["cost"] = round(c, 3)
    return out


def normalize(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    return [dict(r) for r in data if isinstance(r, Mapping) and r.get("automation") and r.get("ts")]


def room_error(state: Mapping[str, Any], now: float, max_age_s: float = 3600.0) -> float | None:
    """Target minus room of the latest room sample (control tracker rows
    ``[ts, room, target]``), when it is recent."""
    rows = [r for r in state.get("rooms") or () if isinstance(r, (list, tuple)) and len(r) >= 3]
    if not rows:
        return None
    ts, room, target = rows[-1][0], _num(rows[-1][1]), _num(rows[-1][2])
    if room is None or target is None or now - float(ts) > max_age_s:
        return None
    return round(target - room, 2)


def record(state: dict[str, Any], *, now: float, automation: str, blueprint: str, role: str,
           data: Mapping[str, Any], room_err_k: float | None = None) -> dict[str, Any]:
    """Store one advice (or one "no advice") and supersede the open one."""
    recs: list[dict[str, Any]] = state.setdefault("advice", [])
    action = _text(data.get("action"))
    for r in recs:
        if r["automation"] == automation and r.get("status") in LIVE:
            # #1468: a rolling planner reports "no advice" between windows.
            # That must not withdraw a windowed advice before its window
            # ends, or no advice ever reaches its outcome. An Ask question
            # is still withdrawn: nobody may approve a step the planner dropped.
            window_end = _num(r.get("check_ts"))
            if not action and not r.get("ask") and window_end is not None and now < window_end:
                continue
            if now > float(r["expires_ts"]):
                continue  # already ended: settle() expires and scores it, a report never withdraws it
            r["status"] = "superseded"
            r["closed_ts"] = now
    hours = _num(data.get("expires_h"))
    hours = DEFAULT_EXPIRES_H if hours is None or hours <= 0 else min(hours, MAX_EXPIRES_H)
    conf = _text(data.get("confidence")).lower()
    rec: dict[str, Any] = {
        "id": f"{automation}:{int(now)}", "automation": automation, "blueprint": blueprint,
        "role": role, "ts": now, "expires_ts": now + hours * 3600.0, "action": action,
        "status": "open" if action else "none",
    }
    if not action:
        rec["reason_none"] = _text(data.get("no_advice_reason")) or "no reason given"
        rec["expires_ts"] = now
    for key in ("best_time", "why", "comfort", "confidence_reason"):
        if _text(data.get(key)):
            rec[key] = _text(data.get(key))
    rec["confidence"] = conf if conf in CONFIDENCE else "low"
    if role == "price_shift":
        rec["price_kind"] = data.get("price_kind")
    if action and data.get("ask"):
        rec["ask"] = True
    for key in ("expected", "lost"):
        m = _money(data.get(f"{key}_kwh"), data.get(f"{key}_cost"))
        if m is not None:
            rec[key] = m
    ck = _num(data.get("comfort_k"))
    if ck is not None:
        rec["comfort_k"] = round(ck, 2)
    for key in ("slot_ts", "check_ts"):          # #642 PR 2
        v = _num(data.get(key))
        if v is not None:
            rec[key] = v
    if room_err_k is not None:
        rec["room_err_k"] = room_err_k
    recs.append(rec)
    _trim(state, now)
    return rec


def _trim(state: dict[str, Any], now: float) -> None:
    recs: list[dict[str, Any]] = state.get("advice") or []
    keep = [r for r in recs if now - float(r["ts"]) <= KEEP_S]
    state["advice"] = keep[-MAX_RECORDS:]


def followed(state: dict[str, Any], automation: str, now: float) -> bool:
    """The automation wrote while its advice was open: the advice was followed."""
    for r in state.get("advice") or ():
        if r["automation"] == automation and r.get("status") in LIVE and now <= float(r["expires_ts"]):
            r["status"] = "followed"
            r["closed_ts"] = now
            return True
    return False


def dismiss(state: dict[str, Any], advice_id: str, now: float) -> dict[str, Any] | None:
    """The user dismissed an open advice; None when it is not open."""
    recs: list[dict[str, Any]] = state.get("advice") or []
    for r in recs:
        if r.get("id") == advice_id and r.get("status") in LIVE and now <= float(r["expires_ts"]):
            r["status"] = "dismissed"
            r["closed_ts"] = now
            return r
    return None


def approve(state: dict[str, Any], advice_id: str, now: float) -> dict[str, Any] | None:
    """Ask mode: the user tapped Apply; None when the advice is not open."""
    recs: list[dict[str, Any]] = state.get("advice") or []
    for r in recs:
        if r.get("id") == advice_id and r.get("status") == "open" and now <= float(r["expires_ts"]):
            r["status"] = "approved"
            r["approved_ts"] = now
            return r
    return None


def _room_outcome(rec: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Was the advised comfort direction what the room needed?

    ``comfort_k`` > 0 (warmer) is right when the room was below target by
    more than ``GOOD_ERR_K``, < 0 when it was above, 0 when it was on target.
    The mean room error over the advice window is kept as context.
    """
    err = _num(rec.get("room_err_k"))
    ck = _num(rec.get("comfort_k"))
    if err is None or ck is None:
        return None
    need = 1 if err > GOOD_ERR_K else -1 if err < -GOOD_ERR_K else 0
    said = 1 if ck > 0.05 else -1 if ck < -0.05 else 0
    t0, t1 = float(rec["ts"]), float(rec["expires_ts"])
    errs: list[float] = []
    for row in state.get("rooms") or ():
        if not isinstance(row, (list, tuple)) or len(row) < 3 or not t0 <= float(row[0]) <= t1:
            continue
        room, target = _num(row[1]), _num(row[2])
        if room is not None and target is not None:
            errs.append(target - room)
    out: dict[str, Any] = {"right": need == said, "needed": need, "advised": said}
    if errs:
        out["err_after_k"] = round(sum(errs) / len(errs), 2)
    return out


def _outdoor_mean(state: Mapping[str, Any], t0: float, t1: float) -> float | None:
    vals = [x for row in state.get("rooms") or ()
            if isinstance(row, (list, tuple)) and len(row) >= 4 and t0 <= float(row[0]) <= t1
            and (x := _num(row[3])) is not None]
    return sum(vals) / len(vals) if vals else None


def _dhw_outcome(rec: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any] | None:
    """#642 PR 2: was the boost slot really warmer outside than the reheat
    it replaces (the forecast the advice relied on)? Right at DHW_GAIN_K."""
    slot, check = _num(rec.get("slot_ts")), _num(rec.get("check_ts"))
    if slot is None or check is None:
        return None
    t_slot = _outdoor_mean(state, slot - 1800.0, slot + 3600.0)
    t_check = _outdoor_mean(state, check - 1800.0, check + 3600.0)
    if t_slot is None or t_check is None:
        return None
    gain = round(t_slot - t_check, 1)
    return {"right": gain >= DHW_GAIN_K, "gain_k": gain}


OUTCOMES: dict[str, Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any] | None]] = {
    **{role: _room_outcome for role in ROOM_ROLES}, "dhw": _dhw_outcome,
    "solar_boost": _solar_boost.advice_outcome,           # #641 PR 4: was the spare solar there
    "price_shift": _price_shift.advice_outcome}           # #643 PR 4: were the hours cheaper / dearer


def settle(state: dict[str, Any], now: float) -> int:
    """Close the open advice that has expired and score every advice that
    has ended and has no outcome yet. Returns how many changed."""
    n = 0
    for r in state.get("advice") or ():
        if r.get("status") in LIVE and now > float(r["expires_ts"]):
            r["status"] = "expired"
            r["closed_ts"] = r["expires_ts"]
            n += 1
        if r.get("status") in (*LIVE, "none", "superseded") or "outcome" in r or now <= float(r["expires_ts"]):
            continue
        fn = OUTCOMES.get(str(r.get("role")))
        res = fn(r, state) if fn is not None else None
        r["outcome"] = res if res is not None else {"right": None, "unscored": True}
        n += 1
    return n


def open_advice(state: Mapping[str, Any], now: float) -> list[dict[str, Any]]:
    """The advice that applies now, one per automation, newest first, and
    the latest "no advice" of automations without an open one."""
    latest: dict[str, dict[str, Any]] = {}
    for r in state.get("advice") or ():
        latest[r["automation"]] = r
    out = [dict(r) for r in latest.values()
           if (r.get("status") in LIVE and now <= float(r["expires_ts"])) or r.get("status") == "none"]
    out.sort(key=lambda r: float(r["ts"]), reverse=True)
    return out


def scored_outcome(rec: Mapping[str, Any]) -> bool:
    """Legacy price-only records cannot establish dynamic evidence."""
    outcome = rec.get("outcome") or {}
    return rec.get("status") != "superseded" and outcome.get("right") is not None and (
        rec.get("blueprint") != "cheap_hours_preheat" or outcome.get("evidence") == _price_shift.TARIFF_EVIDENCE)


def score(state: Mapping[str, Any], now: float, days: int) -> dict[str, Any]:
    """The advice score over ``days``: counts, right of scored, and the
    expected saving of advice followed vs not followed (missed)."""
    since = now - days * 86400.0
    recs = [r for r in state.get("advice") or () if float(r["ts"]) >= since]
    given = [r for r in recs if r.get("status") != "none"]
    scored = [r for r in given if scored_outcome(r)]
    right = sum(1 for r in scored if r["outcome"]["right"])

    def _sum(rows: list[dict[str, Any]], key: str) -> float:
        return round(sum(float((r.get("expected") or {}).get(key) or 0.0) for r in rows), 3)

    fol = [r for r in given if r.get("status") == "followed"]
    # A revision withdrawn before delivery never represents a missed chance.
    # A completed window must have independent outcome evidence in its favor.
    opportunities: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in given:
        if r.get("status") == "superseded":
            continue
        slot, end = _num(r.get("slot_ts")), _num(r.get("check_ts"))
        key = ((r["automation"], slot, end) if slot is not None and end is not None
               else (r["automation"], r["ts"]))
        opportunities[key] = r
    # #1468: an advice that ended without a measurable outcome (for example
    # timing advice on a fixed tariff) is reported, not silently dropped.
    unscorable: dict[str, int] = {}
    for r in opportunities.values():
        if "outcome" in r and not scored_outcome(r):
            why = ("fixed_tariff" if r.get("role") == "price_shift" and r.get("price_kind") != "dynamic"
                   else "no_measurement")
            unscorable[why] = unscorable.get(why, 0) + 1
    missed = [r for r in opportunities.values()
              if (r.get("status") == "expired" and now > (_num(r.get("expires_ts")) or now)
                  and now >= (_num(r.get("check_ts")) or 0.0)
                  and scored_outcome(r) and r["outcome"]["right"] is True)]
    return {
        # #1468: one advice per opportunity, not one per revision.
        "days": days, "advice": len(opportunities), "no_advice": len(recs) - len(given),
        "unscorable": sum(unscorable.values()), "unscorable_reasons": unscorable,
        "followed": len(fol), "dismissed": sum(1 for r in given if r.get("status") == "dismissed"),
        "approved": sum(1 for r in given if r.get("approved_ts")),
        "scored": len(scored), "right": right,
        "right_pct": round(100.0 * right / len(scored)) if scored else None,
        "saved_kwh": _sum(fol, "kwh"), "saved_cost": _sum(fol, "cost"),
        "missed_kwh": _sum(missed, "kwh"), "missed_cost": _sum(missed, "cost"),
    }


def view(state: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Current advice, bounded history and scores for the control sensor."""
    rows = [r for r in state.get("advice") or ()
            if r.get("status") != "none" and now - KEEP_S <= float(r["ts"]) <= now]
    rows.sort(key=lambda r: float(r["ts"]), reverse=True)
    # Detach nested estimate/outcome dicts from the live control state.
    log = [{key: dict(value) if isinstance(value, dict) else value for key, value in r.items()}
           for r in rows[:MAX_LOG_ROWS]]
    return {"advice": open_advice(state, now), "advice_log": log,
            "advice_score": {"7d": score(state, now, 7), "30d": score(state, now, 30)}}
