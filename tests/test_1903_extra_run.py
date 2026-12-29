"""#1903: one extra hot-water run now. Daikin only knows a weekly schedule, so DCM puts the day back afterwards."""
from __future__ import annotations

import copy
import json
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.daikin_cycle_ml import dhw_once as do
from custom_components.daikin_cycle_ml import dhw_week as dw
from custom_components.daikin_cycle_ml.engine import dhw_week_edit as edit
from tests.test_1619_week_set import TANK, _done, onecta  # noqa: F401
from tests.test_1626_week_daily_limit import ID, KEY, _program

ZONE = ZoneInfo("Europe/Brussels")


def _acts(**rows: str) -> dict[str, Any]:
    return {f"{k[1:3]}:{k[3:]}:00": {KEY: v} for k, v in rows.items()}


FULL = _acts(t1200="comfort", t1500="turn_off", t2200="eco", t2350="turn_off")


def _week(tuesday: dict[str, Any], limit: Any = None) -> dict[str, Any]:
    src = _program(limit)
    src["heating"][ID]["actions"]["tuesday"] = copy.deepcopy(tuesday)
    return src


def _once(src: Any, at: float, level: str | None = "eco") -> tuple[Any, int, str | None]:
    got, end, why = edit.once(src, mode="heating", sched_id=ID, weekday="tuesday", at_s=round(at * 3600), level=level)
    return (got["heating"][ID]["actions"]["tuesday"] if got else None), end, why


def _back(src: Any, before: Any, after: Any) -> Any:
    got = edit.put_back(src, mode="heating", sched_id=ID, weekday="tuesday", before=before, after=after)
    return got["heating"][ID]["actions"]["tuesday"] if got else None


def test_a_full_day_makes_room_and_comes_back() -> None:
    """Two runs already are the four actions Daikin takes; six were refused on a real unit."""
    acts, end, why = _once(_week(FULL), 2)
    assert why is None and end == 5 * 3600
    assert acts == _acts(t0200="eco", t0500="turn_off", t1200="comfort", t1500="turn_off")
    assert _back(_week(acts), FULL, acts) == FULL and _back(_week(FULL), FULL, acts) is None


def test_what_is_over_makes_room_first() -> None:
    acts, _, why = _once(_week(FULL), 17)
    assert why is None and acts == _acts(t1700="eco", t2000="turn_off", t2200="eco", t2350="turn_off")
    assert _back(_week(acts), FULL, acts) == FULL


def test_the_end_replaces_the_off_at_the_same_time() -> None:
    day = _acts(t0000="turn_off", t0500="turn_off", t1200="comfort", t1500="turn_off")
    acts, end, _ = _once(_week(day), 2)
    assert end == 5 * 3600 and _back(_week(acts), day, acts) == day


@pytest.mark.parametrize(("at", "why"), [(13, "running"), (11, "soon"), (23.5, "overlap")])
def test_no_extra_run_now(at: float, why: str) -> None:
    day = _acts(t0000="turn_off", t1200="comfort", t1500="turn_off")
    assert _once(_week(day), at) == (None, 0, why)


def test_no_room_or_no_schedule() -> None:
    day = _acts(t0600="comfort", t0900="turn_off", t1200="comfort", t1500="turn_off")
    assert _once(_week(day), 1)[2] is None                                # the run of 12:00 can wait: back in time
    day = _acts(t0430="comfort", t0600="turn_off", t0630="comfort", t0800="turn_off")
    assert _once(_week(day), 1.5)[2] == "full"
    assert edit.once({}, mode="heating", sched_id=ID, weekday="tuesday", at_s=0) == (None, 0, "no_schedule")
    src = _week(FULL)
    del src["heating"][ID]["actions"]["tuesday"]
    assert _once(src, 2)[0] == _acts(t0200="eco", t0500="turn_off")
    assert _back(src, FULL, FULL) is None and _back({}, FULL, FULL) is None


def test_what_the_user_changed_since_stays() -> None:
    acts = _once(_week(FULL), 2)[0]
    mine = {**{k: v for k, v in acts.items() if k != "15:00:00"}, **_acts(t1600="turn_off")}
    assert _back(_week(mine), FULL, acts) == {**{k: v for k, v in FULL.items() if k != "15:00:00"}, **_acts(t1600="turn_off")}


@pytest.fixture
async def unit(onecta: Any, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: F811
    """A real week, and a tuesday that is full."""
    s, kept = onecta, {}

    async def read(key: str) -> Any:
        return json.loads(kept.get(key, "null"))

    async def write(key: str, value: Any) -> None:
        kept[key] = json.dumps(value)

    s.coordinator.db, s.kept, s.once = NS(async_get_model_state=read, async_set_model_state=write), kept, s.week.once
    actions = s.daikin["heating"][s.program]["actions"]
    like = next(iter(actions["monday"].values()))
    name = next(iter(like))
    s.day = {k: {name: v[KEY]} for k, v in FULL.items()}
    actions["tuesday"] = copy.deepcopy(s.day)
    s.local = copy.deepcopy(s.daikin)
    s.now = datetime(2026, 12, 29, 1, 24, tzinfo=ZONE).timestamp()
    await s.hass.config.async_set_time_zone("Europe/Brussels")
    monkeypatch.setattr(do, "time", NS(time=lambda: s.now))

    async def ask(**msg: Any) -> Any:
        s.connection.reset_mock()
        await do.hot_water_once.__wrapped__(s.hass, s.connection, {
            "id": 1, "type": do.COMMAND, "entry_id": s.hass.config_entries.async_entries(dw.DOMAIN)[0].entry_id, "entity": TANK,
            "seen": (s.week.public() or {}).get("seen"), "level": "eco", **msg})
        return s.connection.send_error.call_args.args[1] if s.connection.send_error.called else s.connection.send_result.call_args.args[1]

    s.press, s.tuesday = ask, lambda: s.daikin["heating"][s.program]["actions"]["tuesday"]
    return s


async def test_one_run_and_the_day_comes_back(unit: Any) -> None:
    s = unit
    await s.judge()
    assert s.week.public()["once"] is None
    assert "at" in await s.press() and await _done(s) == "done"
    assert "01:40:00" in s.tuesday() and "22:00:00" not in s.tuesday()
    shown = s.week.public()
    assert shown["request"]["change"] == "once" and shown["once"]["level"] == "eco"
    start = shown["once"]["start_ts"]
    assert s.now + do.LEAD_S <= start == datetime(2026, 12, 29, 1, 40, tzinfo=ZONE).timestamp()
    assert await s.press() == "busy" and len(s.sent) == 1
    await s.once.async_tick(shown["once"]["end_ts"])                       # not over yet
    assert len(s.sent) == 1
    s.week.once = again = do.ExtraRun(s.week)                              # Home Assistant restarted
    await again.async_load()
    assert again.public() == shown["once"]
    s.now = shown["once"]["end_ts"] + do.AFTER_S
    await again.async_tick(s.now)
    assert s.tuesday() == s.day and again.row                              # sent; Daikin must show it first
    s.now += 2 * do.cloud_schedule.SETTLE_S + 1
    await again.async_tick(s.now)
    assert again.row == {} and len(s.sent) == 2 and s.week.public()["once"] is None


async def test_a_refusal_forgets_the_run_at_once(unit: Any) -> None:
    s = unit
    await s.judge()
    s.deaf = s.fails = True
    assert "at" in await s.press()
    await s.once.async_tick(s.now)                                         # still looking
    assert await _done(s) == "refused" and s.once.row
    await s.once.async_tick(s.now)
    assert s.once.row == {} and len(s.sent) == 1 and s.tuesday() == s.day


async def test_it_keeps_trying_and_tells(unit: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    s, notes = unit, []
    monkeypatch.setattr(do.persistent_notification, "async_create", lambda *a, **k: notes.append(k["notification_id"]))
    await s.judge()
    await s.press()
    await _done(s)
    s.offline, end = True, s.once.row["end_ts"]
    await s.once.async_tick(end + do.AFTER_S)
    assert s.once.row and notes == [] and len(s.sent) == 1
    await s.once.async_tick(end + do.AFTER_S + 60)                         # not every minute
    await s.once.async_tick(end + do.LATE_S + do.RETRY_S)
    assert len(notes) == 1 and s.once.row
    s.offline, s.fails = False, True
    await s.once.async_tick(end + 2 * do.LATE_S)
    assert len(s.sent) == 2 and s.once.row


async def test_nothing_is_sent_without_a_good_reason(unit: Any) -> None:
    s = unit
    await s.judge()
    assert await s.press(seen="old") == "changed"
    s.now = datetime(2026, 12, 29, 13, 0, tzinfo=ZONE).timestamp()
    assert await s.press() == "running"
    assert s.sent == [] and s.kept == {} and s.once.row == {}


async def test_late_in_the_evening_the_next_day_starts_it(unit: Any) -> None:
    s = unit
    s.now = datetime(2026, 12, 28, 23, 20, tzinfo=ZONE).timestamp()
    await s.judge()
    assert "at" in await s.press()
    assert s.once.row["weekday"] == "tuesday" and s.once.row["start_ts"] == datetime(2026, 12, 29, tzinfo=ZONE).timestamp()


async def test_no_start_fits_in_the_coming_hour_and_a_half(unit: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await unit.judge()
    asked: list[int] = []
    monkeypatch.setattr(edit, "once", lambda *_, at_s, **__: asked.append(at_s) or (None, 0, "overlap"))
    assert await unit.press() == "overlap" and len(asked) == do.TRIES and unit.sent == []


def test_the_best_time_shows_when_the_run_ends() -> None:
    """ready_by_ts is when the water is needed: 07:19 for a run at 02:00."""
    code = """const fs=require("fs"),vm=require("vm"),window={};
for (const f of process.argv.slice(1)) vm.runInNewContext(fs.readFileSync(f,"utf8"),{window,Intl,Math,Number,Object,Date});
const P=window.DaikinPlannerCardParts, at=(h,m=0)=>Date.UTC(2026,11,29,h-1,m)/1000;
const see=(ready)=>P.water.extraBoost({state:"1",attributes:{extra_boost:{state:"idle",can_preview:true}}},{states:{preview:"x",unavailable:"x",idle:"x"},reasons:{}},
  {config:{time_zone:"Europe/Brussels"}},"nl",at(1,20),{state:"preview",start_ts:at(2),ready_by_ts:ready,target_c:42.5});
const long=see(at(7,19)),short=see(at(2,30));process.stdout.write(JSON.stringify([long.start,long.ready,short.ready]));"""
    front = Path(do.__file__).parent / "frontend"
    run = subprocess.run(["node", "-e", code, str(front / "dcm-planner-water.js")], capture_output=True, text=True, check=True)
    start, ready, short = json.loads(run.stdout)
    assert start.endswith("02:00") and ready.endswith("03:00") and short.endswith("02:30")
