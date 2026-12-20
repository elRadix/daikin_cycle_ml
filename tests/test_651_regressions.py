"""Regressions for PR #1438 using isolated HA services and journal readback."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_routes
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_learned as learned
from custom_components.daikin_cycle_ml.engine import dhw_schedule
from homeassistant.core import State
from tests.test_651_timing import ENT, RAW, fixture
from tests.test_651_water_windows import MON, H, inputs
from tests.test_1355_routes import HOT, standalone_site


@pytest.mark.parametrize("change", ["prices", "heating", "capacity"])
async def test_cached_start_rechecked_before_dispatch(hass, tmp_path, change):
    d = inputs()
    d["water"]["standing_loss_k_per_h"] = 0
    d["prices"][2]["v"] = 0.01
    now = MON + 2 * H
    d["now"] = now - 60
    slot = learned.choose(**d)
    assert slot["start_ts"] == now
    d["now"] = now
    w = d["water"]["comfort_plan"]
    if change == "prices":
        d["prices"] = []
    if change == "heating":
        w["heating"] = True
    if change == "capacity":
        d["schedule"]["learned_kw"] = 0.5
    fresh = learned.choose(**d)
    d["previous"] = slot
    w.update(learned_window=learned.choose(**d), tank_sample_ts=now)
    s = await standalone_site(hass, tmp_path, HOT, "target", "act", strategy="learned")
    s.now = now
    c = s.live.conditions
    c = replace(c, frame=replace(c.frame, observed=now), slot=None, readings=(49,))
    target = State(c.targets[0], "49", {"min": 30, "max": 60, "step": 1})
    c = native_routes.window(s.item, c, {}, target, now, 100, SimpleNamespace(dhw_usage=d["water"]))
    if change == "prices":
        assert fresh == w["learned_window"] and fresh["start_ts"] == now + 3 * H
    else:
        assert fresh is None
    await s.run(conditions=c)
    assert not s.calls


@pytest.mark.parametrize("mode", ["act", "ask"])
@pytest.mark.parametrize("risk", ["low", "stale", "holiday", "emhass", "boost", "paused"])
async def test_restore_postponed_block_on_lost_reserve_or_authority(hass, tmp_path, mode, risk):
    await hass.config.async_set_time_zone("UTC")
    d = fixture()
    now = d["now"]
    tank = DhwUsage(hass, SimpleNamespace())
    tank.schedule_raw = RAW
    tank.schedule_ts = now
    coord = SimpleNamespace(dhw_usage=d["water"], dhw_tank=tank, dhw_schedule=d["schedule"])
    water = d["water"]["comfort_plan"]
    water.update(
        tank_sample_ts=now,
        learned_window=dict(d["window"], as_of=now, later_block=learned.later_block(**d)),
    )
    s = await standalone_site(hass, tmp_path, HOT, "schedule", mode, strategy="learned_timing")
    s.now = now

    def route(revision=None):
        c = s.live.conditions
        c = replace(c, frame=replace(c.frame, observed=s.now), move={}, veto="")
        return native_routes.window(s.item, c, {}, State(ENT, "auto"), s.now, 100, coord, revision)

    async def dispatch(c):
        reply = await s.run(conditions=c)
        if mode == "ask":
            assert reply.startswith("ask:")
            reply = await s.run(approved=reply[4:], approved_at=s.now)
        return reply

    assert await dispatch(route()) == "sending"
    s.observe()
    assert await s.run() == "confirmed"
    s.now = now + 120
    # Reading back the shifted schedule removes the proposal. This alone
    # must not undo the shift before the new start.
    water.update(learned_window=None)
    assert await s.run(conditions=route()) == "holding"
    if risk == "low":
        water.update(status="low", tank_c=41, reserve_kwh=0.2, tank_sample_ts=s.now)
    elif risk == "boost":
        d["water"]["extra_boost"] = {"state": "active"}
    elif risk == "holiday":
        d["water"]["pause_reason"] = "holiday"
    elif risk == "stale":
        s.now += 1
    c = route("revision" if risk == "emhass" else None)
    if risk == "paused":
        water.update(status="low")
        c = replace(route(), veto="learning_paused")
    assert await dispatch(c) == "returning"
    assert s.calls[-1][1]["schedules"] == RAW[ENT]["schedules"]
    s.observe()
    assert await s.run() == "confirmed"
    assert len(s.calls) == 2


@pytest.mark.parametrize(
    "extra",
    [
        {"enabled": False, "schedules": {}},
        {"enabled": True, "schedules": {"other": {"name": "Other"}}},
    ],
)
def test_multiple_modes_cannot_bypass_selector(monkeypatch, extra):
    from copy import deepcopy

    from tests.test_642_dhw_schedule import ONECTA

    raw = deepcopy(ONECTA)
    modes = raw["water_heater.altherma"]["schedule"]["value"]["modes"]
    modes["cooling"] = extra
    parsed = dhw_schedule.parse_onecta(raw)
    monkeypatch.setattr(
        DhwUsage, "_selected_schedule", lambda self: "User defined" if extra["enabled"] else ""
    )
    tank = DhwUsage(None, SimpleNamespace())
    tank._active_schedule(parsed)
    d = inputs()
    d["profile"]["quiet_weekdays"] = {"tuesday": 4}
    d["schedule"].update(current=dhw_schedule.current(parsed), reheats=dhw_schedule.reheats(parsed))
    selected = learned.choose(**d)
    assert selected is None


@pytest.mark.parametrize("flag", ["settable", "isReadOnly"])
def test_locked_onecta_block_cannot_be_proposed_or_written(flag):
    from copy import deepcopy

    from custom_components.daikin_cycle_ml.engine import dhw_move
    from tests.test_651_timing import SID

    d = fixture()
    raw = deepcopy(RAW)
    schedules = raw[ENT]["schedules"]
    block = schedules["heating"][SID]
    if flag == "settable":
        block[flag] = False
    else:
        block["meta"][flag] = True
    current = dhw_schedule.current(dhw_schedule.parse_onecta(raw))
    d["schedule"]["current"] = current
    assert current["read_only"]
    assert learned.later_block(**d) is None
    assert (
        dhw_move.moved(
            schedules, mode="heating", sched_id=SID, weekday="monday", from_s=11 * H, to_s=12 * H
        )[1]
        == "read_only"
    )


def test_revalidate_just_after_hour_and_retire_old_window():
    d = inputs()
    d["water"]["standing_loss_k_per_h"] = 0
    d["prices"][2]["v"] = 0.01
    start = MON + 2 * H
    d["now"] = start - 30
    d["previous"] = learned.choose(**d)
    d["now"] = start + 45
    slot = learned.choose(**d)
    assert slot["start_ts"] == start and not slot.get("hold_only")
    assert (slot["reheat_day"], slot["reheat"]) == ("monday", "05:00")
    d.update(previous=slot, now=start + 121)
    held = learned.choose(**d)
    assert held["hold_only"]
    d.update(previous=held, now=start + 180)
    assert learned.choose(**d)["hold_only"]
