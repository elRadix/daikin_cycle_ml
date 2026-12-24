"""#1619: which weekday needs an extra hot-water run, and which run is one too many."""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_schedule as sched
from custom_components.daikin_cycle_ml.engine import dhw_stock, dhw_week, dhw_week_edit as edit
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests.test_642_dhw_schedule import _DAY, REAL

ZONE = ZoneInfo("Europe/Brussels")
HOME = json.loads((Path(__file__).parent / "fixtures" / "dhw_week_1619.json").read_text())
NOON = [{"weekday": d, "time_s": 12 * 3600} for d in sched.WEEKDAYS]
STOCK = dhw_stock.Stock(230, 0.42, 54.0)


def home(cut: int | None = None) -> dict[str, Any]:
    """Two real weeks: one run a day, showers in the evening."""
    assert HOME["missing"] == []
    lower = HOME["lower"][:cut]
    samples = [(float(HOME["start"] + i * 3600 + m * 60), a + (b - a) * m / 60, 0)
               for i, (a, b) in enumerate(zip(lower, lower[1:], strict=False)) for m in range(60)]
    upper = [(float(HOME["start"] + i * 3600 + 1800), t) for i, t in enumerate(HOME["upper"][:cut])]
    runs = [{"start_ts": float(a), "end_ts": float(a + s), "kwh": kw * s / 3600, "compressor_only": True} for a, s, kw in HOME["runs"]]
    return dhw_week.learn(samples, tank.draws(samples, 230), runs, upper, STOCK, 0.25, ZONE)


def advice(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {r["weekday"]: (r["advice"]["kind"], r["advice"]["time_s"] // 3600, r["advice"]["times"], r["advice"]["of"])
            for r in rows if r["advice"]}


def test_only_the_day_that_keeps_running_short_gets_an_extra_run() -> None:
    """Tuesday ran cold twice in two weeks. Four other days did so once: that is no pattern."""
    facts = home()
    short = [g["day"].strftime("%a") for g in facts["gaps"] if g["hit"] is not None]
    assert short.count("Tue") == 2 and len(short) > 2
    # hourly minimums: the end of a run reads about 2 °C low
    assert advice(dhw_week.judge(facts, NOON, target_c=52, may_drop=True)) == {"tuesday": ("add", 22, 2, 2)}


def test_a_warmer_tank_is_tried_first() -> None:
    assert advice(dhw_week.judge(home(), NOON, target_c=58, may_drop=True)) == {"tuesday": ("watch", 22, 2, 2)}


def test_a_run_that_is_there_already_is_not_proposed_again() -> None:
    rows = dhw_week.judge(home(), [*NOON, {"weekday": "tuesday", "time_s": 21 * 3600}], target_c=52, may_drop=True)
    assert advice(rows) == {} and rows[1]["runs"] == [12 * 3600, 21 * 3600]
    assert advice(dhw_week.judge(None, [], target_c=None, may_drop=True)) == {}


def _days(n: int, *, evening: bool, use: float, upper: bool = True, holiday: int | None = None) -> dict[str, Any]:
    """Runs at noon (and at 22:00); ``use`` kelvin is drawn every morning at 08:00."""
    base = dt.datetime(2026, 11, 2, tzinfo=ZONE)
    samples, top, runs, temp = [], [], [], 40.0
    for day in range(n):
        midnight = (base + dt.timedelta(days=day)).timestamp()
        for start in (12, 22) if evening else (12,):
            runs.append({"start_ts": midnight + start * 3600, "end_ts": midnight + start * 3600 + 3600, "kwh": 3.0, "compressor_only": True})
        for m in range(1440):
            hot = m // 60 in ((12, 22) if evening else (12,))
            temp = min(55.0, temp + 0.8) if hot else temp - (use / 20 if 480 <= m < 500 else 0.2 / 60)
            samples.append((midnight + m * 60, temp, tank.HEATING if hot else tank.HOLIDAY if day == holiday else 0))
            if m % 60 == 30:
                top.append((midnight + m * 60, temp + 1))
    return dhw_week.learn(samples, tank.draws(samples, 230), runs, top if upper else [], STOCK, 0.2, ZONE)


def test_a_run_with_plenty_left_can_go_but_never_two_in_a_row() -> None:
    items = [{"weekday": d, "time_s": h * 3600} for d in sched.WEEKDAYS for h in (12, 22)]
    facts = _days(24, evening=True, use=2)
    rows = dhw_week.judge(facts, items, target_c=55, may_drop=True)
    dropped = [(i * 2 + (r["advice"]["time_s"] == 22 * 3600)) for i, r in enumerate(rows) if r["advice"]]
    assert dropped and all(r["advice"]["kind"] == "remove" and r["advice"]["times"] >= 3 for r in rows if r["advice"])
    assert all(b - a > 1 for a, b in zip(dropped, dropped[1:], strict=False)) and dropped[-1] - dropped[0] < 13
    assert advice(dhw_week.judge(facts, items, target_c=55, may_drop=False)) == {}            # disinfection not certain
    assert advice(dhw_week.judge(_days(10, evening=True, use=2), items, target_c=55, may_drop=True)) == {}    # once or twice
    assert advice(dhw_week.judge(facts, items[:2], target_c=55, may_drop=True)) == {}         # almost nothing left to drop
    assert not any(s["enough"] for s in _days(8, evening=False, use=25)["spare"])


@pytest.mark.parametrize("upper", [True, False])
def test_with_and_without_an_upper_sensor(upper: bool) -> None:
    """Every morning at 08:00 the tank runs cold and is used again: too late for that day, so the evening before."""
    base = dt.datetime(2026, 11, 2, tzinfo=ZONE)
    samples, top, runs = [], [], []
    for day in range(15):
        at = (base + dt.timedelta(days=day)).timestamp()
        runs.append({"start_ts": at + 43200, "end_ts": at + 46800, "kwh": 9.0, "compressor_only": True})
        for m in range(1440):
            temp = 50 if m < 420 else 30 if m < 540 else 25 if m < 720 else 25 + (m - 720) / 2 if m < 780 else 55 if m < 1200 else 50
            samples.append((at + m * 60, float(temp), tank.HEATING if 720 <= m < 780 else 0))
            if upper and m % 60 == 30:
                top.append((at + m * 60, float(temp)))
    facts = dhw_week.learn(samples, tank.draws(samples, 230), runs, top, None, None, ZONE)
    got = advice(dhw_week.judge(facts, NOON, target_c=55, may_drop=True))
    assert got["monday"] == ("add", 22, 2, 2) and len(got) == 7 and facts["spare"] == []


def test_the_extra_run_comes_before_the_water_is_missed() -> None:
    def at(hour: float) -> float:
        return (dt.datetime(2026, 11, 3, tzinfo=ZONE) + dt.timedelta(hours=hour)).timestamp()
    assert dhw_week._slot(at(8.5), ZONE) == (dt.date(2026, 11, 2), 22 * 3600)
    assert dhw_week._slot(at(20), ZONE) == (dt.date(2026, 11, 3), 17 * 3600 + 1800)
    assert dhw_week._slot(at(23.9), ZONE)[1] == 21 * 3600


def test_a_holiday_says_nothing() -> None:
    assert len(_days(6, evening=False, use=2, holiday=3)["gaps"]) < len(_days(6, evening=False, use=2)["gaps"])


HOT = {"domesticHotWaterTemperature": "comfort"}
OFF = {"domesticHotWaterTemperature": "turn_off"}
SCHEDULES = REAL["water_heater.water_heater"]["schedules"]
# #1626: Daikin takes four actions a day, so the "off" at midnight that repeats yesterday's goes when a second run comes.
ROOM = {k: v for k, v in _DAY.items() if k != "00:00:00"}
ASK: dict[str, Any] = {"mode": "heating", "sched_id": "scheduleHeatingMode1"}


def _acts(payload: Any, day: str) -> Any:
    return payload["heating"]["scheduleHeatingMode1"]["actions"][day]


def _change(kind: str, days: Any, at: float, to: float | None = None, src: Any = SCHEDULES, level: str | None = None, **kw: Any) -> Any:
    return edit.change(src, **{**ASK, **kw}, kind=kind, weekdays=days if isinstance(days, list) else [days],
                       at_s=int(at * 3600), to_s=None if to is None else int(to * 3600), level=level)


def _same_runs(payload: Any) -> bool:
    return edit.runs(payload, "heating", "scheduleHeatingMode1") == edit.runs(SCHEDULES, "heating", "scheduleHeatingMode1")


def test_only_the_chosen_days_change() -> None:
    before = copy.deepcopy(SCHEDULES)
    more, why = _change("add", ["tuesday", "saturday"], 21)
    assert why is None and _acts(more, "tuesday") == _acts(more, "saturday") == {**ROOM, "21:00:00": HOT, "23:50:00": OFF}
    assert all(_acts(more, d) == _acts(SCHEDULES, d) for d in sched.WEEKDAYS if d not in ("tuesday", "saturday"))
    back, why = _change("remove", ["tuesday", "saturday"], 21, src=more)
    assert why is None and _acts(back, "tuesday") == _acts(back, "saturday") == ROOM
    assert _same_runs(back)                                                                # the same runs as before
    sunday, why = _change("add", "sunday", 11)
    assert why is None and _acts(sunday, "sunday") == {**_acts(SCHEDULES, "sunday"), "11:00:00": HOT}
    later, why = _change("move", ["monday", "friday"], 11, 12.5)
    assert why is None and list(_acts(later, "monday")) == ["00:00:00", "12:30:00", "16:30:00"] and _acts(later, "friday") == _acts(later, "monday")
    assert _acts(later, "tuesday") == _DAY and before == SCHEDULES


def test_what_cannot_be_changed_is_refused() -> None:
    def add(at: float, day: str = "tuesday", src: Any = SCHEDULES, **kw: Any) -> str | None:
        return _change("add", day, at, src=src, **kw)[1]
    assert add(12) == add(11) == add(10.5) == "overlap"                                # inside the run of 11:00, or into it
    assert add(23) == add(22.01) == add(-1) == add(1, "someday") == "overlap" and add(9) is None
    assert add(1, mode="cooling") == add(1, sched_id="x") == "no_schedule"
    assert _change("add", ["sunday", "tuesday"], 12) == (None, "overlap")              # all of the days or none
    locked = copy.deepcopy(SCHEDULES)
    locked["heating"]["scheduleHeatingMode1"]["meta"]["isReadOnly"] = True
    assert add(1, src=locked) == _change("remove", "monday", 11, src=locked)[1] == "read_only"
    empty = copy.deepcopy(SCHEDULES)
    empty["heating"]["scheduleHeatingMode1"]["actions"] = {"monday": {"00:00:00": OFF}}
    assert add(1, src=empty) == "no_example"
    assert _change("remove", "tuesday", 12)[1] == _change("remove", "someday", 12)[1] == "overlap"
    assert _change("move", "tuesday", 11, 23)[1] == _change("move", "tuesday", 11)[1] == _change("move", "tuesday", 12, 13)[1] == "overlap"
    one = copy.deepcopy(SCHEDULES)
    one["heating"]["scheduleHeatingMode1"]["actions"] = {"monday": copy.deepcopy(_DAY)}
    assert _change("remove", "monday", 11, src=one)[1] == "last"


def test_a_schedule_with_temperatures_and_short_times() -> None:
    days = {"monday": {"0600": {"temp": 50}, "0800": {"temp": 40}}, "friday": {"0600": {"temp": 50}, "0800": {"temp": 40}}, "sunday": {}}
    src = {"auto": {"value": {"1": {"actions": days}}}}
    got, why = _change("add", "sunday", 1, src=src, mode="auto", sched_id="1")
    assert why is None and list(got["auto"]["1"]["actions"]["sunday"].values()) == [{"temp": 50}, {"temp": 40}]
    got, _ = _change("remove", "monday", 6, src=src, mode="auto", sched_id="1")
    assert got["auto"]["1"]["actions"]["monday"] == {"0800": {"temp": 40}}             # what came before is another day: keep the end
    assert edit._plain(5) == {"value": 5}


ECO = {"domesticHotWaterTemperature": "eco"}


def test_a_run_can_heat_to_the_eco_temperature() -> None:
    """Eco after 'off' is a run of its own. Eco after Comfort only lowers the target."""
    one, _ = _change("add", "tuesday", 21, level="eco")
    assert _acts(one, "tuesday")["21:00:00"] == ECO
    found = [r for r in edit.runs(one, "heating", "scheduleHeatingMode1") if r["weekday"] == "tuesday"]
    assert found == [{"weekday": "tuesday", "time_s": 39600, "eco": False}, {"weekday": "tuesday", "time_s": 75600, "eco": True}]
    assert dhw_week.judge(None, found, target_c=58, may_drop=False)[1]["eco"] == [75600]
    warm, _ = _change("move", "tuesday", 21, 21, src=one, level="comfort")
    assert _acts(warm, "tuesday")["21:00:00"] == HOT
    cool, _ = _change("move", ["monday", "tuesday"], 11, 12, level="eco")
    assert _acts(cool, "monday") == {"00:00:00": OFF, "12:00:00": ECO, "16:00:00": OFF}
    same, _ = _change("move", "tuesday", 21, 20, src=one)
    assert _acts(same, "tuesday")["20:00:00"] == ECO                                       # no level: as it was
    back, _ = _change("remove", "tuesday", 21, src=one)
    assert _acts(back, "tuesday") == ROOM and _same_runs(back)
    after = {"00:00:00": OFF, "05:00:00": HOT, "06:30:00": ECO}
    assert [r[3] for r in edit._day(after)] == [False, True, False]
    assert [r[3] for r in edit._day({"20:00:00": ECO, "23:00:00": OFF})] == [True, False]  # off since yesterday


def test_when_eco_can_be_chosen() -> None:
    def ask(src: Any) -> bool:
        return edit.has_levels(src, "heating", "scheduleHeatingMode1")
    assert ask(SCHEDULES) and not edit.has_levels(SCHEDULES, "cooling", "x") and not edit.has_levels({}, None, None)
    src = copy.deepcopy(SCHEDULES)
    meta = src["heating"]["scheduleHeatingMode1"]["meta"]
    meta["actionTypes"] = {"domesticHotWaterTemperature": {"values": ["comfort", "turn_off"]}}
    assert not ask(src)
    meta["actionTypes"]["domesticHotWaterTemperature"]["values"].append("eco")
    assert ask(src)
    warm = {"heating": {"1": {"actions": {"monday": {"06:00": {"temp": 50}, "08:00": {"temp": 40}}}}}}
    assert not edit.has_levels(warm, "heating", "1")
    assert _change("move", "monday", 6, 6, src=warm, sched_id="1", level="eco") == (None, "no_example")
