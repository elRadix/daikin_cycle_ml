"""#642 PR 1: read and judge the hot-water schedule (no writes).

- ``parse_onecta``: the response of ``daikin_onecta.get_schedule_data``,
  grouped by operation mode: each schedule with its id, name, read-only
  flag, allowed action types and the actions per weekday. Values may come
  wrapped (``{"value": x}``) and times as ``HH:MM``, ``HH:MM:SS`` or
  ``HHMM``. Schedules without a name or named ``undefined`` are listed by
  id. Two shapes: the Onecta README / cloud API one (``modes`` -> mode ->
  ``schedules``) and the one Onecta returns (``schedules`` -> mode ->
  schedule id, without a current schedule), confirmed on a real install.
- ``reheats``: the reheat starts of the active hot-water schedule.
- ``pattern``: without a schedule, the reheats learned from the runs (a
  start slot seen on at least ``MIN_SEEN`` days).
- ``cop_model``: hot-water COP against the outdoor temperature, from the
  runs (kWh-weighted fit, never falling with a warmer outdoor).
- ``judge``: per reheat, the expected COP now and in the best slot of the
  comfort window by the weather forecast, and the electricity saved.

No Home Assistant import (engine rule).
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SLOT_S = 1800
MIN_SEEN = 2
MIN_RUNS = 5
CHECK_RUNS, CHECK_ERROR = 7, 0.15      # later runs whose COP the runs before them predicted
WINDOW = (9 * 3600, 20 * 3600)      # default comfort window for a moved reheat
MIN_GAIN_KWH = 0.2
MIN_GAIN_COP = 0.2
HOT_WORDS = ("comfort", "on", "heating", "powerful", "boost")

TEXTS = {
    "en": "Your {time} hot-water reheat runs at a COP of about {cop}; {best} would give {best_cop} "
          "(-{kwh} kWh per day, about {year} kWh a year).",
    "pl": "Dogrzewanie CWU o {time} pracuje z COP około {cop}; o {best} byłoby to {best_cop} "
          "(-{kwh} kWh dziennie, około {year} kWh rocznie).",
    "nl": "Je warmwateropwarming om {time} draait met een COP van ongeveer {cop}; om {best} wordt dat "
          "{best_cop} (-{kwh} kWh per dag, ongeveer {year} kWh per jaar).",
    "fr": "Votre chauffe de l'eau chaude à {time} tourne avec un COP d'environ {cop} ; à {best} ce serait "
          "{best_cop} (-{kwh} kWh par jour, environ {year} kWh par an).",
    "it": "Il riscaldamento dell'acqua calda delle {time} ha un COP di circa {cop}; alle {best} sarebbe "
          "{best_cop} (-{kwh} kWh al giorno, circa {year} kWh all'anno).",
    "de": "Das Warmwasser-Aufheizen um {time} hat einen COP von etwa {cop}; um {best} wäre er "
          "{best_cop} (-{kwh} kWh pro Tag, etwa {year} kWh pro Jahr).",
}


# Daikin wraps a value with its metadata: {"value": x, "settable": ..., "requiresReboot": ...}
_META = {"value", "settable", "requiresReboot", "minValue", "maxValue", "stepValue", "values", "maxLength"}


def _val(v: Any) -> Any:
    return v.get("value") if isinstance(v, Mapping) and set(v) <= _META and "value" in v else v


def time_s(key: Any) -> int | None:
    m = re.fullmatch(r"(\d{1,2}):?(\d{2})(?::(\d{2}))?", str(key).strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60


def hhmm(sec: float) -> str:
    s = int(sec) % 86400
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def _is_schedule(s: Any) -> bool:
    return isinstance(_val(s), Mapping) and isinstance(_val(_val(s).get("actions")), Mapping)


def _find_modes(obj: Any, depth: int = 0) -> Mapping[str, Any] | None:
    if not isinstance(obj, Mapping) or depth > 6:
        return None
    modes = _val(obj.get("modes"))
    if isinstance(modes, Mapping):
        return modes
    # Onecta's own response: schedules -> mode -> schedule id -> schedule
    sch = _val(obj.get("schedules"))
    if isinstance(sch, Mapping) and any(isinstance(_val(m), Mapping) and any(_is_schedule(x) for x in _val(m).values())
                                        for m in sch.values()):
        return {mode: {"schedules": body} for mode, body in sch.items()}
    for v in obj.values():
        found = _find_modes(_val(v), depth + 1)
        if found is not None:
            return found
    return None


def _actions(raw: Any) -> dict[str, list[tuple[int, dict[str, Any]]]]:
    days: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for day, acts in (_val(raw) or {}).items():
        if str(day).lower() not in WEEKDAYS or not isinstance(acts, Mapping):
            continue
        rows = [(t, {k: _val(v) for k, v in a.items()} if isinstance(a, Mapping) else {"value": a})
                for key, a in acts.items() if (t := time_s(key)) is not None]
        days[str(day).lower()] = sorted(rows, key=lambda r: r[0])
    return days


def parse_onecta(response: Any) -> dict[str, Any] | None:
    """Schedules per operation mode; None when the response has none."""
    modes = _find_modes(response)
    if modes is None:
        return None
    out: dict[str, Any] = {}
    for mode, body in modes.items():
        body = _val(body)
        if not isinstance(body, Mapping):
            continue
        scheds, undefined = [], []
        common = _val(body.get("meta"))
        common = common if isinstance(common, Mapping) else {}
        for sid, s in (_val(body.get("schedules")) or {}).items():
            s = _val(s)
            if not isinstance(s, Mapping):
                continue
            name = _val(s.get("name"))
            if not name or str(name).lower() == "undefined":
                undefined.append(str(sid))
            meta = _val(s.get("meta"))
            meta = meta if isinstance(meta, Mapping) else {}
            scheds.append({"id": str(sid), "name": name,
                           "read_only": bool(_val(meta.get("isReadOnly"))) or _val(s.get("settable")) is False,
                           "action_types": _val(meta.get("actionTypes")) or _val(common.get("actionTypes")),
                           "days": _actions(s.get("actions"))})
        out[str(mode)] = {"current": _val(body.get("currentSchedule")), "enabled": _val(body.get("enabled")),
                          "schedules": scheds, "undefined": undefined}
    return out


def _hot(action: Mapping[str, Any], prev: float | None) -> bool:
    for v in action.values():
        if isinstance(v, str) and v.lower() in HOT_WORDS:
            return True
        if isinstance(v, (int, float)) and not isinstance(v, bool) and (prev is None or v > prev):
            return prev is not None or v >= 45
    return False


def _num_of(action: Mapping[str, Any]) -> float | None:
    return next((float(v) for v in action.values() if isinstance(v, (int, float)) and not isinstance(v, bool)), None)


def reheats(parsed: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Reheat starts of the active schedule of the first mode with one."""
    for body in (parsed or {}).values():
        scheds = body.get("schedules") or []
        cur = next((s for s in scheds if s["id"] == str(body.get("current"))), scheds[0] if scheds else None)
        if cur is None:
            continue
        out = []
        for day, acts in cur["days"].items():
            prev: float | None = None
            for t, a in acts:
                if _hot(a, prev):
                    out.append({"weekday": day, "time_s": t, "source": "schedule", "schedule": cur["id"]})
                prev = _num_of(a) if _num_of(a) is not None else prev
        if out:
            return out
    return []


def _label(action: Mapping[str, Any]) -> Any:
    """One schedule action as shown: ``comfort`` / ``eco`` / ``turn_off`` or a temperature."""
    for v in action.values():
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str) and v:
            return v.lower()
    return None


def current(parsed: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """beta.2: the active hot-water schedule as the card shows it (the same
    one ``reheats`` reads): its mode, id, name and per weekday the actions
    ``{"time": "HH:MM", "action": ...}`` in time order."""
    for mode, body in (parsed or {}).items():
        scheds = body.get("schedules") or []
        cur = next((s for s in scheds if s["id"] == str(body.get("current"))), scheds[0] if scheds else None)
        if cur is None or not cur["days"]:
            continue
        days = {d: [{"time": hhmm(t), "action": _label(a)} for t, a in cur["days"][d]]
                for d in WEEKDAYS if d in cur["days"]}
        return {"mode": str(mode), "id": cur["id"], "name": cur["name"] or cur["id"],
                "read_only": cur["read_only"], "enabled": body.get("enabled"), "days": days}
    return None


def pattern(runs: Sequence[Mapping[str, Any]], weekday_of: Callable[[float], int],
            sec_of_day: Callable[[float], int], *, zone: tzinfo = UTC) -> list[dict[str, Any]]:
    """Learned reheats: start slots (30 min) seen on ``MIN_SEEN`` distinct local days."""
    seen: dict[tuple[str, int], list[float]] = defaultdict(list)
    seen_days: dict[tuple[str, int], set[date]] = defaultdict(set)
    by_slot: dict[int, list[float]] = defaultdict(list)
    by_slot_days: dict[int, set[date]] = defaultdict(set)
    for r in runs:
        stamp = r["start_ts"]
        slot = sec_of_day(stamp) // SLOT_S * SLOT_S
        key = (WEEKDAYS[weekday_of(stamp)], slot)
        day = datetime.fromtimestamp(stamp, zone).date()
        heat = float(r.get("kwh") or 0.0)
        seen[key].append(heat)
        seen_days[key].add(day)
        by_slot[slot].append(heat)
        by_slot_days[slot].add(day)
    out = [{"weekday": d, "time_s": slot, "source": "runs", "n": len(seen_days[d, slot]), "kwh": round(sum(kw) / len(kw), 2)}
           for (d, slot), kw in sorted(seen.items(), key=lambda x: (WEEKDAYS.index(x[0][0]), x[0][1]))
           if len(seen_days[d, slot]) >= MIN_SEEN]
    if out:
        return out
    # too few weeks for a weekday pattern: the same slot on MIN_SEEN days, any weekday
    return [{"weekday": "daily", "time_s": slot, "source": "runs", "n": len(by_slot_days[slot]), "kwh": round(sum(kw) / len(kw), 2)}
            for slot, kw in sorted(by_slot.items()) if len(by_slot_days[slot]) >= MIN_SEEN]


def cop_model(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    pts = [(float(r["outdoor"]), float(r["cop"]), max(0.1, float(r.get("kwh") or 0.1))) for r in runs
           if r.get("outdoor") is not None and r.get("cop") and 0.8 < float(r["cop"]) < 8.0]
    if len(pts) < MIN_RUNS:
        return None
    w = sum(p[2] for p in pts)
    mt = sum(p[0] * p[2] for p in pts) / w
    mc = sum(p[1] * p[2] for p in pts) / w
    den = sum(p[2] * (p[0] - mt) ** 2 for p in pts)
    b = max(0.0, sum(p[2] * (p[0] - mt) * (p[1] - mc) for p in pts) / den) if den > 0 else 0.0
    bands: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for t, c, k in pts:
        bands[int(t // 2 * 2)].append((c, k))
    return {"a": round(mc - b * mt, 3), "b": round(b, 4), "runs": len(pts),
            "t_min": min(p[0] for p in pts), "t_max": max(p[0] for p in pts),
            "bands": {str(k): round(sum(c * kk for c, kk in v) / sum(kk for _, kk in v), 2)
                      for k, v in sorted(bands.items())}}


def cop_check(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """#1586: predict each run from the runs before it, then compare with what it measured."""
    done = [r for r in runs if r.get("compressor_only") and r.get("cop") and r.get("outdoor") is not None]
    errors = sorted(abs(cop_at(model, float(r["outdoor"])) / float(r["cop"]) - 1)
                    for i, r in enumerate(done) if (model := cop_model(done[:i])) is not None)
    if not errors:
        return None
    typical = errors[len(errors) // 2]
    return {"runs": len(errors), "error_pct": round(typical * 100, 1),
            "ok": len(errors) >= CHECK_RUNS and typical <= CHECK_ERROR}


def cop_at(model: Mapping[str, Any], t_out: float) -> float:
    t = min(max(t_out, float(model["t_min"]) - 3.0), float(model["t_max"]) + 3.0)   # no far extrapolation
    return float(model["a"]) + float(model["b"]) * t


def civil_stamp(day_start: float, seconds: float, zone: tzinfo | None) -> float | None:
    """Convert local-day schedule seconds; do not guess a skipped/repeated time."""
    if zone is None:
        return day_start + seconds
    wall = datetime.combine(datetime.fromtimestamp(day_start, zone).date(), time()) + timedelta(seconds=seconds)
    first = wall.replace(tzinfo=zone, fold=0).timestamp()
    second = wall.replace(tzinfo=zone, fold=1).timestamp()
    return first if first == second else None


def judge(items: Sequence[Mapping[str, Any]], *, day_start: float, t_at: Callable[[float], float | None],
          model: Mapping[str, Any] | None, kwh_heat: float, window: tuple[int, int] = WINDOW,
          lang: str = "en", zone: tzinfo | None = None) -> list[dict[str, Any]]:
    """Per reheat of the next day: expected COP now and at the best slot."""
    out: list[dict[str, Any]] = []
    if model is None:
        return out
    for it in items:
        now_ts = civil_stamp(day_start, float(it["time_s"]), zone)
        if now_ts is None:
            continue
        t_now = t_at(now_ts)
        if t_now is None:
            continue
        cop_now = cop_at(model, t_now)
        best = (it["time_s"], t_now, cop_now)
        for slot in range(window[0], window[1] + 1, SLOT_S):
            stamp = civil_stamp(day_start, slot, zone)
            t = t_at(stamp) if stamp is not None else None
            if t is not None and cop_at(model, t) > best[2]:
                best = (slot, t, cop_at(model, t))
        heat = float(it.get("kwh") or kwh_heat)
        save = heat / cop_now - heat / best[2]
        row = {**it, "time": hhmm(it["time_s"]), "t_out": round(t_now, 1), "cop": round(cop_now, 2),
               "best_time": hhmm(best[0]), "best_t_out": round(best[1], 1), "best_cop": round(best[2], 2),
               "saving_kwh": round(save, 2), "advice": None}
        if save >= MIN_GAIN_KWH and best[2] - cop_now >= MIN_GAIN_COP:
            row["advice"] = TEXTS.get(lang, TEXTS["en"]).format(
                time=row["time"], cop=f"{cop_now:.1f}", best=row["best_time"], best_cop=f"{best[2]:.1f}",
                kwh=f"{save:.1f}", year=round(save * 365))
        out.append(row)
    return out


LEGIONELLA_C = 60.0
LEGIONELLA_DAYS = 8.0          # a weekly disinfection plus a day
# Daikin field settings of the disinfection, as the P1/P2 bridge reads them
LEGIONELLA_FIELDS = {"2-00": "interval", "2-01": "enabled", "2-02": "start_hour", "2-03": "target_c", "2-04": "duration_min"}


def legionella(last_hot_ts: float | None, first_ts: float | None, now: float,
               fields: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """#642: when the tank was last at 60 °C or more, against the disinfection
    setting when the P1/P2 bridge reads it. ``overdue`` only when the series
    covers more than ``LEGIONELLA_DAYS``."""
    sched = {name: (fields or {}).get(code, {}).get("value") for code, name in LEGIONELLA_FIELDS.items()
             if isinstance((fields or {}).get(code), Mapping)}
    if last_hot_ts is not None and (not math.isfinite(last_hot_ts) or not 0 < last_hot_ts <= now):
        last_hot_ts = None
    age = (now - last_hot_ts) / 86400.0 if last_hot_ts is not None else None
    days = round(age, 1) if age is not None else None
    covered = first_ts is not None and math.isfinite(first_ts) and (now - first_ts) / 86400.0 > LEGIONELLA_DAYS
    if sched.get("enabled") in (0, False, "0", "off"):
        status = "off"
    elif age is not None and age <= LEGIONELLA_DAYS:
        status = "ok"
    elif covered:
        status = "overdue"
    else:
        status = "no_data"
    return {"last_hot_ts": last_hot_ts, "days_since": days, "status": status, "scheduled": sched or None}
