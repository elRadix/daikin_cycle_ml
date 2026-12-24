"""One hot-water run more, less or at another time, on chosen weekdays of the Onecta schedule.

Daikin replaces every schedule of an operation mode at once, so ``change`` returns the
whole mode with only those weekdays changed. Nothing else in it is touched.
Pure: no Home Assistant import (engine rule).
"""
from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

from .dhw_move import _fmt, block
from .dhw_move import moved as move_block
from .dhw_schedule import WEEKDAYS, _hot, _num_of, _val, time_s

MIN_S = 3600
LATEST_END_S = 86400 - 600
STEP_S = 600
REST_S = 1800              # between two runs


def _plain(action: Any) -> dict[str, Any]:
    body = _val(action)
    return {k: _val(v) for k, v in body.items()} if isinstance(body, Mapping) else {"value": body}


def _day(actions: Mapping[str, Any]) -> list[tuple[int, str, Any, bool]]:
    """(second, key, action, hot) in the order of the day."""
    out, before = [], None
    for at, key, action in sorted(((t, k, a) for k, a in actions.items() if (t := time_s(k)) is not None),
                                  key=lambda r: r[0]):
        plain = _plain(action)
        out.append((at, key, action, _hot(plain, before)))
        before = _num_of(plain) if _num_of(plain) is not None else before
    return out


def _open(schedules: Mapping[str, Any], mode: str, sched_id: str) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
    """A copy of the mode and the days of the schedule in it."""
    body = _val(schedules.get(mode))
    sched = body.get(sched_id) if isinstance(body, Mapping) else None
    if not isinstance(sched, Mapping) or not isinstance(sched.get("actions"), Mapping):
        return None, {}, "no_schedule"
    if bool(_val((_val(sched.get("meta")) or {}).get("isReadOnly"))) or _val(sched.get("settable")) is False:
        return None, {}, "read_only"
    out = copy.deepcopy(dict(body))
    return out, out[sched_id]["actions"], None


def _common(found: list[Any]) -> Any:
    texts = [json.dumps(a, sort_keys=True, default=str) for a in found]
    return found[texts.index(max(texts, key=texts.count))] if found else None


def _off_again(rows: dict[str, list[Any]]) -> list[tuple[int, Any]]:
    """(length, action that ends it) of every run that ends on its own day."""
    return [(b[0] - a[0], b[2]) for day in rows.values() for a, b in zip(day, day[1:], strict=False) if a[3] and not b[3]]


def _add(days: dict[str, Any], weekday: str, at_s: int) -> str | None:
    rows = {day: _day(acts) for day, acts in days.items() if day in WEEKDAYS and isinstance(acts, Mapping)}
    hot, ends = _common([r[2] for day in rows.values() for r in day if r[3]]), _off_again(rows)
    if hot is None or not ends:
        return "no_example"                 # how this installation writes a run is not known
    if weekday not in WEEKDAYS or not 0 <= at_s < 86400 or at_s % STEP_S:
        return "overlap"
    today = rows.get(weekday, [])
    before = [r for r in today if r[0] <= at_s]
    after = next((r for r in today if r[0] > at_s), None)
    end = min(at_s + max(MIN_S, _common([length for length, _ in ends])), LATEST_END_S)
    if after is not None:
        end = min(end, after[0] - REST_S if after[3] else after[0])
    if (before and before[-1][3]) or end - at_s < MIN_S:
        return "overlap"
    like = next(r[1] for day in rows.values() for r in day)
    acts = {k: v for k, v in (days.get(weekday) or {}).items() if time_s(k) != at_s}
    acts[_fmt(at_s, like)] = copy.deepcopy(hot)
    if after is None or after[0] != end:
        acts[_fmt(end, like)] = copy.deepcopy(_common([off for _, off in ends]))
    days[weekday] = dict(sorted(acts.items(), key=lambda kv: time_s(kv[0]) or 0))
    return None


def _remove(days: dict[str, Any], weekday: str, at_s: int) -> str | None:
    acts = days.get(weekday)
    found = block(acts, at_s) if isinstance(acts, Mapping) else None
    if not isinstance(acts, Mapping) or found is None or found[1] is None:
        return "overlap"
    gone = {found[0]}
    rows = _day(acts)
    before = [r for r in rows if r[0] < at_s]
    if before and not before[-1][3] and not next(r for r in rows if r[1] == found[1])[3]:
        gone.add(found[1])                  # it was off before the run: that lasts, so 'off' again says nothing
    days[weekday] = {k: v for k, v in acts.items() if k not in gone}
    return None


def change(schedules: Mapping[str, Any], *, mode: str, sched_id: str, kind: str, weekdays: Sequence[str],
           at_s: int, to_s: int | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """``add`` a run at ``at_s``, ``remove`` the one there, or ``move`` it to ``to_s``, on each weekday.

    (mode, None), or (None, why). It is all of the days or none."""
    out, days, why = _open(schedules, mode, sched_id)
    if out is None:
        return None, why
    for weekday in weekdays:
        if kind == "move":
            moved, why, _ = move_block({mode: out}, mode=mode, sched_id=sched_id, weekday=weekday, from_s=at_s,
                                       to_s=-1 if to_s is None or to_s % STEP_S else to_s)
            if moved is None:
                return None, "overlap"
            out = moved[mode]
        else:
            why = (_add if kind == "add" else _remove)(days, weekday, at_s)
            if why:
                return None, why
    left = out[sched_id]["actions"]
    if not any(r[3] for day, acts in left.items() if day in WEEKDAYS and isinstance(acts, Mapping) for r in _day(acts)):
        return None, "last"
    return {mode: out}, None
