"""beta.2: Smart hot water, move mode (#642).

Pure module (no Home Assistant imports). Instead of a boost on top of the
schedule (a second hot-water run), the planned boost moves the reheat of
the Daikin Onecta schedule itself: the hot block (Comfort, or a higher
temperature) of that weekday starts at the planned slot, with the same
length, and the original schedule is written back once the original block
has ended. One run per reheat, as the schedule has it.

The blueprint writes with ``daikin_onecta.set_schedule_data``: Daikin
replaces every schedule of an operation mode at once, so ``moved`` returns
the whole mode with only that weekday's block shifted. Daikin Cycle ML
keeps the original (``restore``) in the control registry (held value of
``<water heater>#schedule``), so a restart, a disabled automation or the
fail-safe still puts it back.

``decide`` is the live check: ``move`` (a move is planned, the schedule
was read just now, the slot is still ahead), ``restore`` (the original
block has ended, the plan dropped the move before it started, or someone
changed the schedule while it was moved: then it is theirs and nothing
is written), or nothing.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .dhw_schedule import WEEKDAYS, _hot, _num_of, _val, civil_stamp, time_s

KEY_SUFFIX = "#schedule"
WRITE_BEFORE_S = 300.0        # the moved schedule is written at least 5 min before the slot
FRESH_S = 1800.0              # ... from a schedule read at most 30 min ago
MAX_HOLD_H = 30.0             # fail-safe: a move never stays longer
REASONS = ("no_onecta", "no_plan", "no_block", "read_only", "overlap", "too_late", "stale_read",
           "held", "changed", "cancelled", "ended")


def key(entity: str) -> str:
    """The control registry key of the schedule of ``entity``."""
    return f"{entity}{KEY_SUFFIX}"


def entity_schedules(raw: Any) -> tuple[str, dict[str, Any]] | None:
    """(entity, ``schedules``) from the ``get_schedule_data`` response
    ``{entity: {"schedules": {mode: {id: schedule}}}}``."""
    if not isinstance(raw, Mapping):
        return None
    for ent, body in raw.items():
        sch = body.get("schedules") if isinstance(body, Mapping) else None
        if isinstance(sch, Mapping) and "." in str(ent):
            return str(ent), dict(sch)
    return None


def signature(mode_body: Any, sched_id: Any, weekday: Any) -> str | None:
    """What one weekday of one schedule does (action times and values),
    whatever key format or metadata Daikin returns; None when absent."""
    sched = _val(_val(mode_body).get(str(sched_id))) if isinstance(_val(mode_body), Mapping) else None
    acts = _val(_val(sched.get("actions") or {}).get(str(weekday))) if isinstance(sched, Mapping) else None
    if not isinstance(acts, Mapping):
        return None
    rows = sorted((time_s(k), json.dumps({kk: _val(v) for kk, v in _val(a).items()} if isinstance(_val(a), Mapping)
                                         else _val(a), sort_keys=True, default=str))
                  for k, a in acts.items() if time_s(k) is not None)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def _fmt(sec: int, like: str) -> str:
    """``sec`` in the key format Daikin used (``HH:MM:SS`` or ``HH:MM``)."""
    hh, mm = sec // 3600, sec % 3600 // 60
    return f"{hh:02d}:{mm:02d}:00" if str(like).count(":") == 2 else f"{hh:02d}:{mm:02d}"


def block(actions: Mapping[str, Any], at_s: int) -> tuple[str, str | None, int | None, int | None] | None:
    """The hot block of one weekday that starts at ``at_s``: (start key,
    end key, end second, previous action second). None when no hot action
    starts there."""
    rows = sorted(((t, k, _val(a)) for k, a in actions.items() if (t := time_s(k)) is not None),
                  key=lambda r: r[0])
    prev_num: float | None = None
    for i, (t, k, a) in enumerate(rows):
        act = {kk: _val(v) for kk, v in a.items()} if isinstance(a, Mapping) else {"value": a}
        if t == at_s and _hot(act, prev_num):
            end = rows[i + 1] if i + 1 < len(rows) else None
            before = rows[i - 1][0] if i else None
            return k, (end[1] if end else None), (end[0] if end else None), before
        n = _num_of(act)
        prev_num = n if n is not None else prev_num
    return None


def moved(schedules: Mapping[str, Any], *, mode: str, sched_id: str, weekday: str,
          from_s: int, to_s: int) -> tuple[dict[str, Any] | None, str | None, dict[str, Any]]:
    """The whole ``mode`` with the hot block of ``weekday`` at ``from_s``
    moved to start at ``to_s`` (same length). Returns (payload, reason,
    info); payload is ``{mode: {id: schedule}}`` as Daikin wants it."""
    body = _val(schedules.get(mode))
    sched = _val(body.get(sched_id)) if isinstance(body, Mapping) else None
    if not isinstance(sched, Mapping):
        return None, "no_block", {}
    meta = _val(sched.get("meta")) or {}
    if bool(_val(meta.get("isReadOnly"))) or _val(sched.get("settable")) is False:
        return None, "read_only", {}
    acts = _val(_val(sched.get("actions") or {}).get(weekday))
    if not isinstance(acts, Mapping):
        return None, "no_block", {}
    found = block(acts, from_s)
    if found is None:
        return None, "no_block", {}
    start_k, end_k, end_s, _before = found
    if end_k is None or end_s is None:
        return None, "no_block", {}
    delta = to_s - from_s
    new_start, new_end = to_s, end_s + delta
    others = [t for k, _a in acts.items() if k not in (start_k, end_k) and (t := time_s(k)) is not None]
    lo = max((t for t in others if t < from_s), default=None)
    hi = min((t for t in others if t > end_s), default=None)
    # the moved block stays between the action before it and the one after it
    if not 0 <= new_start < new_end < 86400 or (lo is not None and new_start <= lo) \
            or (hi is not None and new_end >= hi):
        return None, "overlap", {}
    new_acts = {k: v for k, v in acts.items() if k not in (start_k, end_k)}
    new_acts[_fmt(new_start, start_k)] = acts[start_k]
    new_acts[_fmt(new_end, end_k)] = acts[end_k]
    new_acts = dict(sorted(new_acts.items(), key=lambda kv: time_s(kv[0]) or 0))
    out = copy.deepcopy(dict(body))
    target = out[sched_id]
    if isinstance(target, dict) and isinstance(target.get("actions"), dict):
        target["actions"][weekday] = new_acts
    else:                                       # pragma: no cover - wrapped value form
        return None, "no_block", {}
    info = {"weekday": weekday, "from_s": from_s, "to_s": to_s, "end_s": end_s, "new_end_s": new_end}
    return {mode: out}, None, info


def shift(before: Any, after: Any, weekday: str) -> tuple[int, int] | None:
    """(usual second, moved second) of the block that differs between two schedules on ``weekday``."""
    for mode, body in before.items():
        for sched_id, sched in body.items():
            old, new = (((_val(s) or {}).get("actions") or {}).get(weekday) or {}
                        for s in (sched, (after.get(mode) or {}).get(sched_id)))
            gone, came = ([time_s(k) for k, a in one.items() if other.get(k) != a] for one, other in ((old, new), (new, old)))
            if gone and came and None not in (*gone, *came):
                return min(t for t in gone if t is not None), min(t for t in came if t is not None)
    return None


def decide(*, now: float, raw: Any, read_ts: float | None, mode: str | None, sched_id: str | None,
           boost: Mapping[str, Any] | None, day_start: float | None,
           held: Mapping[str, Any] | None, zone: str | None = None) -> dict[str, Any]:
    """The live move / restore decision for the blueprint.

    ``boost`` is the planned boost (``dhw_boost.plan``): ``start_ts``,
    ``reheat_ts``, ``weekday``. ``day_start`` is the local midnight of the
    reheat's day. ``held`` is the control registry row of the schedule key
    (``normal`` = {schedules, digest, until_ts, start_ts, from, to}).
    """
    es = entity_schedules(raw)
    out: dict[str, Any] = {"want": None, "reason": None, "entity": es[0] if es else None,
                           "key": key(es[0]) if es else None, "schedules": None, "restore": None,
                           "active": False, "move": None}
    if held is not None:
        raw_normal = held.get("normal")
        normal: Mapping[str, Any] = raw_normal if isinstance(raw_normal, Mapping) else {}
        out.update(active=True, move={k: normal.get(k) for k in ("from", "to", "end", "weekday", "start_ts",
                                                                 "until_ts", "reheat_ts", "target_c", "minutes")},
                   restore=normal.get("schedules"))
        cur = es[1].get(str(normal.get("mode"))) if es else None
        sig = signature(cur, normal.get("sched_id"), normal.get("weekday")) if cur is not None else None
        if sig is not None and read_ts is not None and read_ts > float(held.get("ts") or held.get("since") or 0) \
                and normal.get("moved_sig") and sig != normal["moved_sig"]:
            out.update(want="drop", reason="changed")        # someone changed it: it is theirs
        elif now >= float(normal.get("until_ts") or 0):
            out.update(want="restore", reason="ended")
        elif now < float(normal.get("start_ts") or 0) - WRITE_BEFORE_S and (
                not boost or float(boost.get("reheat_ts") or 0) != float(normal.get("reheat_ts") or 0)):
            out.update(want="restore", reason="cancelled")
        else:
            out["reason"] = "held"
        return out
    if es is None or mode is None or sched_id is None:
        out["reason"] = "no_onecta"
        return out
    if not boost or day_start is None:
        out["reason"] = "no_plan"
        return out
    start_ts, reheat_ts = float(boost["start_ts"]), float(boost["reheat_ts"])
    if now > start_ts - WRITE_BEFORE_S:
        out["reason"] = "too_late"
        return out
    weekday = str(boost.get("weekday") or "")
    if weekday not in WEEKDAYS:
        out["reason"] = "no_plan"
        return out
    if zone is not None:
        try:
            calendar = ZoneInfo(zone)
            # The schedule operates on civil time, not seconds elapsed from
            # midnight. Never edit a weekly block on a clock-change day.
            if (civil_stamp(day_start, 0, calendar) != day_start
                    or civil_stamp(day_start, 86400, calendar) != day_start + 86400):
                out["reason"] = "no_plan"
                return out
        except (ValueError, ZoneInfoNotFoundError, OverflowError, OSError):
            out["reason"] = "no_plan"
            return out
    from_s, to_s = int(round(reheat_ts - day_start)), int(round(start_ts - day_start))
    payload, why, info = moved(es[1], mode=mode, sched_id=sched_id, weekday=weekday, from_s=from_s, to_s=to_s)
    if payload is None:
        out["reason"] = why
        return out
    if read_ts is None or not 0 <= now - read_ts <= FRESH_S:
        out["reason"] = "stale_read"
        return out
    until = day_start + max(info["end_s"], info["new_end_s"])
    out.update(want="move", schedules=payload, move={
        "from": _hm(from_s), "to": _hm(to_s), "weekday": weekday, "start_ts": start_ts, "until_ts": until,
        "end": _hm(info["new_end_s"]), "mode": mode, "reheat_ts": reheat_ts,
        "target_c": boost.get("target_c"), "minutes": boost.get("minutes"),
        "schedules": {mode: copy.deepcopy(_val(es[1].get(mode)))},
        "sched_id": sched_id, "moved_sig": signature(payload[mode], sched_id, weekday)})
    return out


def _hm(sec: int) -> str:
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}"
