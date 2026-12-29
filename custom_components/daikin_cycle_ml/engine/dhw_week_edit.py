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

from .dhw_move import _fmt
from .dhw_schedule import WEEKDAYS, _hot, _num_of, _val, time_s

MIN_S = 3600
LATEST_END_S = 86400 - 600
STEP_S = 600
REST_S = 1800              # between two runs
DAY_ACTIONS = 4            # what Daikin takes on one day of a hot-water schedule, when it gives no number
BACK_S = 3 * 3600          # time to put a run back that made room for an extra one
OFF_WORDS = ("turn_off", "off")


def _plain(action: Any) -> dict[str, Any]:
    body = _val(action)
    return {k: _val(v) for k, v in body.items()} if isinstance(body, Mapping) else {"value": body}


def _word(action: Any) -> str | None:
    """comfort / eco / turn_off as Daikin wrote it; None for a schedule with temperatures."""
    return next((v.lower() for v in _plain(action).values() if isinstance(v, str)), None)


def _day(actions: Mapping[str, Any]) -> list[tuple[int, str, Any, bool]]:
    """(second, key, action, hot) in the order of the day.

    Eco starts a run when the tank was off before it. After Comfort it only lowers the target."""
    rows = sorted(((t, k, a) for k, a in actions.items() if (t := time_s(k)) is not None), key=lambda r: r[0])
    out: list[tuple[int, str, Any, bool]] = []
    before = None
    last = rows[-1][2] if rows else None            # the day before ended like this one, as far as this schedule tells
    for at, key, action in rows:
        plain = _plain(action)
        out.append((at, key, action, _hot(plain, before) or _word(action) == "eco" and _word(last) in OFF_WORDS))
        before, last = _num_of(plain) if _num_of(plain) is not None else before, action
    return out


def runs(schedules: Mapping[str, Any], mode: str | None, sched_id: str | None) -> list[dict[str, Any]]:
    """Every run of the schedule: weekday, start, and whether it heats to the Eco temperature."""
    _, days, _ = _open(schedules, str(mode), str(sched_id), read=True)
    return [{"weekday": day, "time_s": at, "eco": _word(action) == "eco"} for day in WEEKDAYS
            if isinstance(days.get(day), Mapping) for at, _, action, hot in _day(days[day]) if hot]


def has_levels(schedules: Mapping[str, Any], mode: str | None, sched_id: str | None) -> bool:
    """Comfort and Eco can be chosen: the schedule has words, not temperatures, and Daikin does not exclude Eco."""
    _, days, why = _open(schedules, str(mode), str(sched_id))
    words = {_word(a) for acts in days.values() if isinstance(acts, Mapping) for a in acts.values()}
    types = _val((_val((_val(_val(schedules.get(str(mode))) or {}).get(str(sched_id)) or {}).get("meta")) or {}).get("actionTypes"))
    allowed = [w for t in types.values() if isinstance(t, Mapping) for w in t.get("values") or ()] if isinstance(types, Mapping) else []
    return why is None and bool(words & {"comfort", "eco"}) and (not allowed or "eco" in allowed)


def _as_level(action: Any, level: str | None) -> Any:
    """The same action with Comfort or Eco; None when it has no such word."""
    if level is None or _word(action) == level:
        return copy.deepcopy(action)
    text = json.dumps(action)
    word = json.dumps(next((v for v in _plain(action).values() if isinstance(v, str)), None))
    return json.loads(text.replace(word, json.dumps(level))) if word != "null" else None


def _open(schedules: Mapping[str, Any], mode: str, sched_id: str, read: bool = False) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
    """A copy of the mode and the days of the schedule in it."""
    body = _val(schedules.get(mode))
    sched = body.get(sched_id) if isinstance(body, Mapping) else None
    if not isinstance(sched, Mapping) or not isinstance(sched.get("actions"), Mapping):
        return None, {}, "no_schedule"
    if not read and bool(_val((_val(sched.get("meta")) or {}).get("isReadOnly"))) or not read and _val(sched.get("settable")) is False:
        return None, {}, "read_only"
    out = copy.deepcopy(dict(body))
    return out, out[sched_id]["actions"], None


def edit_reason(schedules: Mapping[str, Any], mode: str | None, sched_id: str | None) -> str | None:
    """Why the selected schedule cannot be edited on the current read."""
    return _open(schedules, str(mode), str(sched_id))[2]


def day_of(schedules: Mapping[str, Any], mode: str, sched_id: str, weekday: str) -> dict[str, Any]:
    """The actions of one weekday as Daikin wrote them."""
    return dict(_open(schedules, mode, sched_id, read=True)[1].get(weekday) or {})


def _common(found: list[Any]) -> Any:
    texts = [json.dumps(a, sort_keys=True, default=str) for a in found]
    return found[texts.index(max(texts, key=texts.count))] if found else None


def _off_again(rows: dict[str, list[Any]]) -> list[tuple[int, Any]]:
    """(length, action that ends it) of every run that ends on its own day."""
    return [(b[0] - a[0], b[2]) for day in rows.values() for a, b in zip(day, day[1:], strict=False) if a[3] and not b[3]]


def _add(days: dict[str, Any], weekday: str, at_s: int, level: str | None) -> str | None:
    rows = {day: _day(acts) for day, acts in days.items() if day in WEEKDAYS and isinstance(acts, Mapping)}
    found = [r[2] for day in rows.values() for r in day if r[3]]
    hot, ends = _as_level(_common([a for a in found if _word(a) != "eco"] or found), level), _off_again(rows)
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


def _block(acts: Any, at_s: int) -> tuple[list[Any], int] | None:
    """The actions of the day and which of them starts the run at ``at_s``; it must end that day."""
    rows = _day(acts) if isinstance(acts, Mapping) else []
    n = next((i for i, r in enumerate(rows) if r[0] == at_s and r[3]), None)
    return (rows, n) if n is not None and n + 1 < len(rows) else None


def _remove(days: dict[str, Any], weekday: str, at_s: int) -> str | None:
    found = _block(days.get(weekday), at_s)
    if found is None:
        return "overlap"
    rows, n = found
    gone = {rows[n][1]}
    if n and not rows[n - 1][3] and not rows[n + 1][3]:
        gone.add(rows[n + 1][1])            # it was off before the run: that lasts, so 'off' again says nothing
    days[weekday] = {k: v for k, v in days[weekday].items() if k not in gone}
    return None


def _move(days: dict[str, Any], weekday: str, at_s: int, to_s: int | None, level: str | None) -> str | None:
    """The same run, as long as it was, at another time or another temperature."""
    found = _block(days.get(weekday), at_s)
    if found is None or to_s is None or to_s % STEP_S:
        return "overlap"
    rows, n = found
    start, stop, end = rows[n], rows[n + 1], rows[n + 1][0] + to_s - at_s
    hot = _as_level(start[2], level)
    if hot is None:
        return "no_example"
    if to_s != at_s:
        if stop[3] or n and to_s <= rows[n - 1][0] or end >= (rows[n + 2][0] if n + 2 < len(rows) else 86400):
            return "overlap"                # it stays between the action before it and the one after it
    acts = {k: v for k, v in days[weekday].items() if k not in (start[1], stop[1])}
    acts[_fmt(to_s, start[1]) if to_s != at_s else start[1]] = hot
    acts[_fmt(end, stop[1]) if to_s != at_s else stop[1]] = stop[2]
    days[weekday] = dict(sorted(acts.items(), key=lambda kv: time_s(kv[0]) or 0))
    return None


def _limit(sched: Mapping[str, Any]) -> int | None:
    """The most actions on one day, as Daikin gives it."""
    value = _val((_val(sched.get("meta")) or {}).get("maxActionsPerActionPeriod"))
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _fit(days: dict[str, Any], weekday: str, at_s: int, limit: int | None) -> str | None:
    """Leave out actions that repeat what is in force already, only as many as the day has too many.

    Never the start that was asked for, also when the night before ended hot (#1626)."""
    acts, most = days[weekday], limit or DAY_ACTIONS
    n = WEEKDAYS.index(weekday)
    earlier = (_day(days[day]) for i in range(1, 8) if isinstance(days.get(day := WEEKDAYS[n - i]), Mapping))
    force = next((_plain(rows[-1][2]) for rows in earlier if rows), None)
    for _, key, action, _ in _day(acts):
        if len(acts) <= most:
            break
        if _plain(action) == force and time_s(key) != at_s:
            acts = {k: v for k, v in acts.items() if k != key}
        force = _plain(action)
    days[weekday] = acts
    return "full" if limit is not None and len(acts) > limit else None


def change(schedules: Mapping[str, Any], *, mode: str, sched_id: str, kind: str, weekdays: Sequence[str],
           at_s: int, to_s: int | None = None, level: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """``add`` a run at ``at_s``, ``remove`` the one there, or ``move`` it to ``to_s``, on each weekday.

    ``level`` is comfort or eco, or None to leave it. (mode, None), or (None, why): all of the days or none."""
    out, days, why = _open(schedules, mode, sched_id)
    if out is None:
        return None, why
    for weekday in weekdays:
        why = (_add(days, weekday, at_s, level) if kind == "add" else _remove(days, weekday, at_s) if kind == "remove"
               else _move(days, weekday, at_s, to_s, level))
        if why:
            return None, why
    if kind == "add":
        for weekday in weekdays:
            if why := _fit(days, weekday, at_s, _limit(out[sched_id])):
                return None, why
    if not runs({mode: out}, mode, sched_id):
        return None, "last"
    return {mode: out}, None


def once(schedules: Mapping[str, Any], *, mode: str, sched_id: str, weekday: str, at_s: int,
         level: str | None = None) -> tuple[dict[str, Any] | None, int, str | None]:
    """One extra run at ``at_s``; the caller puts the day back afterwards (``put_back``).

    Daikin takes four actions a day. On a full day the actions that are over make room first, then
    the last run that starts long enough after this one to be put back in time. (mode, end, why not)."""
    out, days, why = _open(schedules, mode, sched_id)
    if out is None:
        return None, 0, why
    today = _day(days[weekday]) if isinstance(days.get(weekday), Mapping) else []
    before = [r for r in today if r[0] <= at_s]
    if before and before[-1][3]:
        return None, 0, "running"
    if any(r[3] and at_s < r[0] < at_s + MIN_S + REST_S for r in today):
        return None, 0, "soon"
    if why := _add(days, weekday, at_s, level):
        return None, 0, why
    end = next(r[0] for r in _day(days[weekday]) if r[0] > at_s)
    most = _limit(out[sched_id]) or DAY_ACTIONS
    _fit(days, weekday, at_s, most)
    while len(days[weekday]) > most:
        rows = _day(days[weekday])
        later = [r[0] for r in rows if r[3] and r[0] >= end + BACK_S]
        if rows[0][0] < at_s:
            days[weekday] = {k: v for k, v in days[weekday].items() if k != rows[0][1]}
        elif not later or _remove(days, weekday, later[-1]):
            return None, 0, "full"
    return {mode: out}, end, None


def put_back(schedules: Mapping[str, Any], *, mode: str, sched_id: str, weekday: str,
             before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """(Write payload, confirmed restored). Only a readable matching day proves recovery."""
    out, days, _ = _open(schedules, mode, sched_id, read=True)
    if out is None or not isinstance(days.get(weekday), Mapping):
        return None, False
    was, made, now = ({time_s(k): (k, a) for k, a in acts.items()} for acts in (before, after, days[weekday]))

    def same(one: Any, two: Any) -> bool:
        return one is not None and two is not None and _plain(one[1]) == _plain(two[1])

    new = {at: row for at, row in now.items() if not same(row, made.get(at)) or at in was}
    for at, row in was.items():
        if at not in made and at not in new or same(new.get(at), made.get(at)):
            new[at] = row
    if new.keys() == now.keys() and all(same(new[at], now[at]) for at in new):
        return None, True
    if _open(schedules, mode, sched_id)[0] is None:
        return None, False
    days[weekday] = {key: copy.deepcopy(action) for _, (key, action) in sorted(new.items(), key=lambda kv: kv[0] or 0)}
    return {mode: out}, False
