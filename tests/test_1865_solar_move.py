"""#1865: a hot-water run moved for a little sun that then disappeared.

Values of the day it happened: 3 kWh of electricity, usual start 12:00, moved to 10:00 for 0.8 kWh of expected sun
above the house, a battery at 10 % that would have taken that sun, and a flat price.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import dhw_best_inputs as inputs
from custom_components.daikin_cycle_ml import native_schedule as ns
from custom_components.daikin_cycle_ml.engine import dhw_best_time as best
from custom_components.daikin_cycle_ml.engine import dhw_move
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1581_onecta_schedule import ORIGINAL, jump, unit, until  # noqa: F401
from tests.test_beta2_dhw_move import SID

H, DAY = 3600.0, 86400.0
FLAT = {"a": 3.8, "b": 0.0, "t_min": 0.0, "t_max": 20.0}


def plan(sun, *, at=12, sold=None, now=7 * H, **kw):
    base = dict(days=[(0.0, "monday"), (DAY, "tuesday")], now=now, t_at=lambda _: 10.0, model=FLAT, kwh_heat=11.6, kw=6.0,
                solar={h * H: v for h, v in sun.items()}, export={h * H: v for h, v in (sold or {}).items()},
                price=lambda _: .25)
    return best.plan([{"weekday": "monday", "time_s": at * 3600}], **{**base, **kw})


def test_a_little_sun_is_no_reason_to_move():
    assert plan({10: .5, 11: .45})["boost"] is None                      # 0.8 of 3 kWh
    assert plan({10: .8, 11: .8})["boost"]["start"] == "10:00"           # 1.3 kWh: more than a third


def test_sun_the_battery_would_take_is_not_free():
    sun = {10: 2.0, 11: 2.0}
    assert plan(sun, sold=dict.fromkeys(range(10, 20), 0.0))["boost"] is None
    # The battery is full later on: what the run takes now is only sold less then.
    full = plan(sun, sold={**dict.fromkeys(range(10, 20), 0.0), 14: 4.0})
    assert full["compare"]["best"] != "12:00" and full["boost"]["solar_kwh"] > 1
    row = best.run(10 * H, heat=11.6, cop=3.8, hours=2, solar={10 * H: 1.2, 11 * H: 1.2}, export={11 * H: 0.0},
                   price=lambda _: None, export_rate=None)
    assert row["solar_kwh"] == 2 and row["free_kwh"] == pytest.approx(2 * best.STORED_LOSS)


def test_is_a_moved_run_still_worth_it():
    moved = (10 * H, 12 * H)
    assert plan({10: 2.0, 11: 2.0}, at=10, moved=moved)["stay"] is True
    assert plan({10: .1, 11: .1}, at=10, moved=moved)["stay"] is False
    assert "stay" not in plan({}, at=10, moved=moved)                                       # the sun is not known
    assert "stay" not in plan({10: .1}, at=10, moved=moved, price=lambda _: None, priced=True)
    assert "stay" not in plan({10: .1}, at=11, moved=moved)                                 # another run is next
    cheap = plan({10: .1}, at=10, moved=moved, price=lambda ts: .1 if ts < 12 * H else .3, priced=True)
    assert cheap["stay"] is True                                                            # moved for the price
    assert "stay" not in plan({10: .1}, at=10, moved=moved, t_at=lambda _: None)


def test_the_moved_block_is_read_from_both_schedules():
    new, _, _ = dhw_move.moved(ORIGINAL, mode="heating", sched_id=SID, weekday="monday", from_s=39600, to_s=36000)
    assert dhw_move.shift(ORIGINAL, new, "monday") == (39600, 36000)
    assert dhw_move.shift(ORIGINAL, new, "tuesday") is None
    state = dict(pending=0, returning=False, count=1, until=time.time(), changes=[dict(before=ORIGINAL, after=ORIGINAL)])
    assert ns._moved({}) is ns._moved({**state, "pending": 1}) is ns._moved(state) is None


def test_a_moved_run_is_compared_again_before_it_starts(hass):
    c = NS(dhw_schedule={"move_plan": {"compare": {"usual_ts": 10 * H, "solar_known": True}}}, solar_plan=None,
           dhw_tank=NS(water_off=lambda now: None, moved=(10 * H, 12 * H)))
    assert inputs.due(hass, c, 9 * H, 9.3 * H) and not inputs.due(hass, c, 9.2 * H, 9.3 * H)
    assert not inputs.due(hass, c, 8 * H, 8.5 * H)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(("status", "back"), [("enough", True), ("low", False)])
async def test_the_usual_time_comes_back_when_the_sun_is_gone(unit, freezer, monkeypatch, status, back):  # noqa: F811
    s, o, answer = unit, unit.onecta, {}
    tank = s.coordinator.dhw_tank
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_usage.best.plan", lambda *_, **k: {
        "boost": s.boost if s.plan else None, "reason": None, "next_reheat": None, "compare": None,
        **(answer if k["moved"] else {})})
    s.boost.update(weekday="tuesday", start_ts=s.today + 34 * H, reheat_ts=s.today + 35 * H)
    jump(freezer, s, 32)
    await tank.async_judge_schedule()
    await s.scan()
    await s.allow()
    await until(s, ("holding",))
    tuesday = lambda: sorted(o.cloud["heating"][SID]["actions"]["tuesday"])  # noqa: E731
    assert "10:00:00" in tuesday()
    await s.scan()
    assert tank.moved == (s.today + 34 * H, s.today + 35 * H)
    answer["stay"], s.plan = False, False
    await tank.async_judge_schedule()
    assert await s.scan() == "holding"                       # two hours ahead: the forecast may still change
    jump(freezer, s, 33.3)
    await tank.async_judge_schedule()
    real = s.runtime.live.review

    def review(*args):
        s.coordinator.dhw_usage["comfort_plan"]["status"] = status
        return real(*args)
    monkeypatch.setattr(s.runtime.live, "review", review)
    if not back:
        assert [await s.scan() for _ in range(3)] == ["holding"] * 3 and len(o.writes) == 1
        return
    await until(s, ("returning",))
    await until(s, ("confirmed", "idle", "already_applied"))
    assert o.cloud == ORIGINAL and len(o.writes) == 2
    s.plan = True                                            # the sun is back in the forecast: no back and forth
    await tank.async_judge_schedule()
    assert await s.scan() != "sending" and await s.scan() != "sending" and len(o.writes) == 2
