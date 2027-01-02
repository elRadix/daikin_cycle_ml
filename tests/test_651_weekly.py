"""Recompute a full week's obligations and run real NCO journals against simulated equipment."""
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import State

from custom_components.daikin_cycle_ml import native_routes
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_learned as learned
from tests.test_651_water_windows import H, MON, inputs
from tests.test_1355_routes import HOT, route_conditions, standalone_site


def week_inputs():
    data = inputs()
    data["schedule"]["legionella"]["scheduled"] = dict(enabled=1, interval=7, start_hour=12, duration_min=40)
    data["schedule"]["reheats"] = data["schedule"]["reheats"][:1]
    data["water"]["standing_loss_k_per_h"] = 0.02
    for i, day in enumerate(learned.schedule_model.WEEKDAYS):
        data["profile"]["weekdays"][day] = dict(days=4, slots=[
            dict(slot=14, p=1, kwh_draw=0.8 if i < 5 else 1.52)])
    return data


def test_replan_from_current_week_without_skipping_uncertain_days():
    d = week_inputs()
    week = []
    first = learned.choose(**d, week=week)
    assert [row["target_c"] for row in week] == [50] * 5 + [53] * 2
    assert week[-1]["until_ts"] == MON + (7*24+5)*H
    assert first["target_c"] == week[0]["target_c"]
    d["profile"]["weekdays"]["monday"]["days"] = 1
    d["water"]["hp_max_tank_c"] = d["water"]["hp_max_proven_tank_c"] = 51
    week = []
    assert learned.choose(**d, week=week) is None
    assert [row["target_c"] for row in week] == [None] + [50] * 4 + [None] * 2
    # A missing weekday before the first block also prevents preheating.
    d["now"] += 6 * H
    d["schedule"]["ts"] = d["forecast"]["ok_ts"] = d["now"]
    assert learned.choose(**d) is None
    d["schedule"]["reheats"] = [dict(weekday=day, time_s=5*H, schedule="a")
                                for day in ("wednesday", "thursday")]
    week = []
    assert learned.choose(**d, week=week) is None
    assert len(week) == 2 and week[-1]["target_c"] is None
    assert week[-1]["until_ts"] is None


def test_use_at_changing_times_counts():
    """A shower every day, never at the same time, is a shower every day."""
    d = week_inputs()
    for day in d["profile"]["weekdays"]:
        d["profile"]["weekdays"][day] = dict(days=8, kwh_day=1.6, kwh_high=1.6, slots=[
            dict(slot=slot, p=0.25, kwh_draw=1.6) for slot in (14, 24, 36, 44)])
    week = []
    assert learned.choose(**d, week=week) is None           # no fixed time: nothing to move the run for
    assert [row["target_c"] for row in week] == [53] * 7    # was None: no half hour had a chance of one in two
    d["profile"]["weekdays"]["tuesday"]["kwh_high"] = 3.6   # some Tuesdays take much more
    rows = []
    learned.choose(**d, week=rows)
    assert rows[1]["target_c"] is None and rows[1]["short"] and rows[1]["best_c"] == 56


def test_a_planned_disinfection_is_no_heating_yet():
    """#2032: it can start late, take long or fail. Only the next real run ends the time the tank must last."""
    d = week_inputs()
    for day in d["profile"]["weekdays"]:
        d["profile"]["weekdays"][day] = dict(days=8, kwh_day=1.0, kwh_high=1.0, slots=[dict(slot=22, p=1.0, kwh_draw=1.0)])
    d["schedule"]["legionella"]["scheduled"].update(interval=7, start_hour=11, duration_min=40)
    week = []
    learned.choose(**d, week=week)
    sunday = week[-1]
    assert sunday["until_ts"] - sunday["reheat_ts"] == 24 * H
    assert sunday["demand_kwh"] == pytest.approx(1.0)       # the use at 11:15, during the disinfection, counts
    d["schedule"]["reheats"] = [dict(weekday=day, time_s=12*H, schedule="a") for day in ("saturday", "monday")]
    rows = []
    learned.choose(**d, week=rows)
    saturday = next(row for row in rows if row["reheat_day"] == "saturday")
    assert saturday["target_c"] is None                     # 48 hours on one tank: the own temperature stays


def test_a_window_to_midnight_leaves_the_next_day_out():
    """#2032: Monday 23:00 to Tuesday 00:00 holds nothing of a busy Tuesday."""
    d = week_inputs()
    for day, high in (("monday", 1.6), ("tuesday", 3.6)):
        d["profile"]["weekdays"][day] = dict(days=8, kwh_day=1.6, kwh_high=high, slots=[dict(slot=46, p=1.0, kwh_draw=1.6)])
    zone, late = d["zone"], MON + 23*H
    assert comfort.use_between(late, late + H, zone, d["profile"]) == (1.6, 0.0)
    assert comfort.use_between(late, late + H + 1, zone, d["profile"])[1] == pytest.approx(2.0)


@pytest.mark.parametrize("month,day,hours", [(3, 27, 23), (10, 23, 25)])
def test_week_tracks_local_time_and_rejects_nonexistent_starts(month, day, hours):
    d = week_inputs()
    zone = ZoneInfo("Europe/Brussels")
    now = datetime(2026, month, day, tzinfo=zone).timestamp()
    d.update(zone=zone, now=now)
    d["schedule"]["ts"] = d["forecast"]["ok_ts"] = now
    rows = []
    learned.choose(**d, week=rows)
    assert len(rows) == 7
    assert rows[1]["until_ts"] - rows[1]["reheat_ts"] == hours*H
    assert all(datetime.fromtimestamp(row["reheat_ts"], zone).hour == 5 for row in rows)
    d["schedule"]["reheats"][0]["time_s"] = 2*H + 1800
    rows = []
    learned.choose(**d, week=rows)
    assert len(rows) == (6 if month == 3 else 7)
    if month == 3:
        assert rows[1]["target_c"] is None


@pytest.mark.parametrize("role,backend", [("target", "espaltherma_v2"), ("performance", "onecta"), ("switch", "p1p2")])
async def test_seven_automatic_starts_and_verified_returns(hass, tmp_path, role, backend):
    d = week_inputs()
    # This seven-start journal scenario has a verified disabled timer and recent independent heat.
    # The enabled weekly timer and its conflict are exercised separately.
    d["schedule"]["legionella"] = dict(status="off", scheduled={"enabled": 0}, last_hot_ts=MON-H)
    site = await standalone_site(hass, tmp_path, HOT, role, "act", strategy="learned")
    base = route_conditions(site, HOT, backend, role)
    target = State(base.targets[0], "51", {"min": 30, "max": 60, "step": 1})
    plan = d["water"]["comfort_plan"]
    d["water"]["hp_max_proven_tank_c"] = 56
    coord = SimpleNamespace(dhw_usage=d["water"])
    for day in range(7):
        start = MON + (24*day+5)*H
        d["schedule"]["ts"] = d["forecast"]["ok_ts"] = start - 60
        d["forecast"]["rows"] = [dict(ts=start+h*H, t=5) for h in range(-1, 3)]
        d.update(now=start-30, previous={})
        def measure(now):
            measured = learned.comfort.plan(
                now=now, tz=d["zone"], has_tank=True, tank_c=49.5 if day < 5 else 52.5,
                tank_ts=now, litres=230, loss_kph=0.02, setpoint_c=51, hp_max_c=56,
                learned=d["profile"], schedule=d["schedule"])
            assert measured["status"] == "enough"
            plan.update(measured, heating=False)

        measure(d["now"])
        d["previous"] = learned.choose(**d)
        site.now = d["now"] = start+30
        week = []
        measure(site.now)
        plan.update(learned_window=learned.choose(**d, week=week))
        assert plan["learned_window"]["target_c"] == week[0]["target_c"]
        limit = 50 if day < 5 else 53
        state = replace(base, frame=replace(base.frame, observed=site.now), slot=None, boost_limit_c=limit)
        if role != "target":
            wrong_limit = replace(state, boost_limit_c=limit+1)
            assert native_routes.window(site.item, wrong_limit, {}, target, site.now, 100, coord).veto
        checked = native_routes.window(site.item, state, {}, target, site.now, 100, coord)
        assert await site.run(conditions=checked, return_due=False) == "sending"
        site.observe()
        assert await site.run() == "confirmed"
        assert site.live.conditions.readings == ({"target": limit, "switch": "on", "performance": "performance"}[role],)
        # No user/fixture release signal. NCO must undo the change when its
        # own journal reaches the end of the window, even after a reload.
        if day:
            site.now = start + H
            current = site.live.conditions
            live = replace(current, frame=replace(current.frame, observed=site.now))
        else:
            # Lost permission for this window causes an early return.
            live = replace(site.live.conditions, slot=None, tank_request="")
        assert await site.run(conditions=live) == "returning"
        site.observe()
        assert await site.run() == "confirmed"
        assert site.live.conditions.readings == base.readings
        if not day:
            assert await site.run(conditions=checked) == "already_applied"
    assert len(site.calls) == 14


def test_low_reserve_after_rollover_blocks_new_start():
    d = week_inputs()
    start = MON + 5*H
    d["profile"]["weekdays"]["monday"]["slots"][0]["kwh_draw"] = 1.6
    d.update(now=start-30)
    d["schedule"]["ts"] = d["forecast"]["ok_ts"] = start-60
    d["previous"] = learned.choose(**d)
    d["now"] = start + 30
    plan = learned.comfort.plan(now=d["now"], tz=d["zone"], has_tank=True,
        tank_c=52.5, tank_ts=d["now"], litres=230, loss_kph=0.02, setpoint_c=51,
        hp_max_c=56, learned=d["profile"], schedule=d["schedule"])
    assert plan["status"] == "low"
    d["water"]["comfort_plan"] = dict(plan, heating=False)
    assert learned.choose(**d)["hold_only"]


async def test_week_published_and_withdrawn_on_pause_or_selector_change(hass):
    from tests.test_574_blueprint_support import _setup

    await hass.config.async_set_time_zone("UTC")
    c = (await _setup(hass)).runtime_data
    d = week_inputs()
    c.dhw_usage = d["water"]
    c.dhw_schedule, c._weather = d["schedule"], d["forecast"]
    c.dhw_tank.profile = d["profile"]
    c.energy_setup = {"lines": {"tank": {"litres": 230}}}
    c.day_plan = {"ts": MON, "price": d["prices"]}
    plan = c.dhw_usage["comfort_plan"]
    c.dhw_schedule["legionella"]["scheduled"] = dict(enabled=1, interval=3, start_hour=5, duration_min=60)
    c.dhw_tank._refresh_window(MON)
    assert [r["target_c"] for r in plan["learned_week"]] == [50, 50, None, 50, 50, 53, 53]
    c.dhw_usage["pause_reason"] = "holiday"
    c.dhw_tank._refresh_window(MON)
    assert "learned_week" not in plan and plan["learned_window"] is None
    del c.dhw_usage["pause_reason"]
    c.dhw_tank._refresh_window(MON)
    assert len(plan["learned_week"]) == 7
    c.dhw_tank._selection = "different"
    c.dhw_tank._refresh_window(MON)
    assert "learned_week" not in plan and "learned_window" not in plan
