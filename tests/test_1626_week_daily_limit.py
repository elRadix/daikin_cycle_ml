"""#1626: Daikin takes four actions a day; a second run on a day that starts with "off" made five."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_week_edit as edit
from custom_components.daikin_cycle_ml.engine.dhw_schedule import WEEKDAYS

ID = "scheduleHeatingMode1"
KEY = "domesticHotWaterTemperature"


def _program(limit: Any = None) -> dict[str, Any]:
    """As Onecta gave it: off at midnight, one run at noon, every day; no number of actions in it."""
    day = {"00:00:00": {KEY: "turn_off"}, "12:00:00": {KEY: "comfort"}, "15:00:00": {KEY: "turn_off"}}
    meta: dict[str, Any] = {"isReadOnly": False, "actionPeriods": list(WEEKDAYS)}
    if limit is not None:
        meta["maxActionsPerActionPeriod"] = limit
    return {"heating": {ID: {"settable": True, "name": {"value": "User defined"}, "meta": meta,
                             "actions": {d: copy.deepcopy(day) for d in WEEKDAYS}}}}


def _change(src: Any, kind: str, days: list[str], at: float) -> tuple[Any, str | None]:
    got, why = edit.change(src, mode="heating", sched_id=ID, kind=kind, weekdays=days, at_s=int(at * 3600))
    return (got["heating"][ID]["actions"] if got else None), why


@pytest.mark.parametrize("limit", [None, 4])
@pytest.mark.parametrize("weekday", WEEKDAYS)
def test_a_second_run_fits(weekday: str, limit: Any) -> None:
    src = _program(limit)
    acts, why = _change(src, "add", [weekday], 20.5)
    assert why is None
    assert {k: v[KEY] for k, v in acts[weekday].items()} == {
        "12:00:00": "comfort", "15:00:00": "turn_off", "20:30:00": "comfort", "23:30:00": "turn_off"}
    before = src["heating"][ID]["actions"]
    assert all(acts[d] == before[d] for d in WEEKDAYS if d != weekday)
    shown = {"heating": {ID: {**src["heating"][ID], "actions": acts}}}
    assert [r["time_s"] for r in edit.runs(shown, "heating", ID) if r["weekday"] == weekday] == [43200, 73800]
    back, why = _change(shown, "remove", [weekday], 20.5)
    assert why is None and list(back[weekday]) == ["12:00:00", "15:00:00"]


def test_the_whole_week_at_once() -> None:
    acts, why = _change(_program(), "add", list(WEEKDAYS), 20.5)
    assert why is None and {len(a) for a in acts.values()} == {4}


def test_an_off_that_ends_the_night_stays() -> None:
    """The day before ends hot: 'off' at midnight is what stops it."""
    src = _program()
    del src["heating"][ID]["actions"]["thursday"]["15:00:00"]
    acts, why = _change(src, "add", ["friday"], 20.5)
    assert why is None and len(acts["friday"]) == 5 and "00:00:00" in acts["friday"]
    src["heating"][ID]["meta"]["maxActionsPerActionPeriod"] = 4
    assert _change(src, "add", ["friday"], 20.5) == (None, "full")          # Daikin's own number: nothing is sent


def test_nothing_is_left_out_when_it_fits() -> None:
    acts, why = _change(_program(6), "add", ["friday"], 20.5)
    assert why is None and len(acts["friday"]) == 5


def test_a_full_day_is_refused() -> None:
    acts, _ = _change(_program(4), "add", ["friday"], 20.5)
    src = _program(4)
    src["heating"][ID]["actions"] = acts
    assert _change(src, "add", ["friday"], 5) == (None, "full")


def _hot_night(limit: Any) -> dict[str, Any]:
    """Thursday ends on Comfort, and Friday has a stop at 21:00 that says nothing new."""
    src = _program(limit)
    week = src["heating"][ID]["actions"]
    del week["thursday"]["15:00:00"]
    week["friday"] = {"12:00:00": {KEY: "comfort"}, "15:00:00": {KEY: "turn_off"}, "21:00:00": {KEY: "turn_off"}}
    return src


@pytest.mark.parametrize("limit", [None, 4])
def test_the_new_start_is_never_left_out(limit: Any) -> None:
    acts, why = _change(_hot_night(limit), "add", ["friday"], 5)
    assert why is None
    assert {k: v[KEY] for k, v in acts["friday"].items()} == {
        "05:00:00": "comfort", "08:00:00": "turn_off", "12:00:00": "comfort", "15:00:00": "turn_off"}


def test_a_start_that_cannot_stay_is_refused_for_every_day() -> None:
    src = _hot_night(3)
    before = copy.deepcopy(src)
    assert _change(src, "add", ["wednesday", "friday"], 5) == (None, "full")
    assert src == before


def test_sunday_to_monday() -> None:
    src = _program(4)
    week = src["heating"][ID]["actions"]
    del week["sunday"]["15:00:00"]
    week["monday"] = _hot_night(4)["heating"][ID]["actions"]["friday"]
    acts, why = _change(src, "add", ["monday"], 5)
    assert why is None and list(acts["monday"]) == ["05:00:00", "08:00:00", "12:00:00", "15:00:00"]
