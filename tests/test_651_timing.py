"""Conservative postponement on a full Onecta schedule with independent readback."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_decisions, native_routes
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_learned as learned
from custom_components.daikin_cycle_ml.engine import dhw_schedule
from homeassistant.core import State
from tests.test_651_water_windows import H, MON, inputs
from tests.test_1355_routes import HOT, standalone_site
from tests.test_beta2_dhw_move import ENT, RAW, SID


def fixture():
    d = inputs()
    d.pop("profile")
    d.pop("previous")
    d["now"] = MON + 11 * H - 900
    d["schedule"]["current"] = dhw_schedule.current(dhw_schedule.parse_onecta(RAW))
    d["schedule"]["current"]["enabled"] = True
    d["forecast"]["rows"] = [dict(ts=MON + h * H, t=5 if h < 12 else 10) for h in range(10, 18)]
    d["prices"] = [dict(ts=MON + h * H, v=0.25) for h in range(10, 18)]
    d["window"] = dict(
        start_ts=MON + 11 * H, reheat_ts=MON + 11 * H, draw_ts=MON + 15 * H, target_c=51
    )
    d["water"]["comfort_plan"].update(
        scheduled_reheat={"target_c": 52}, coverage={"draw_count": 0}, reserve_kwh=1.5
    )
    return d


def test_later_requires_equivalent_comfort_and_safe_block():
    d = fixture()
    assert learned.later_block(**d)["start_ts"] == MON + 11.5 * H
    d["water"]["comfort_plan"]["reserve_kwh"] = 1.1
    assert learned.later_block(**d) is None
    d = fixture()
    d["schedule"]["learned_cop"]["a"] = 10
    assert learned.later_block(**d) is None
    d = fixture()
    d["prices"] = []
    assert learned.later_block(**d) is None
    d = fixture()
    d["water"]["comfort_plan"]["coverage"]["draw_count"] = 1
    assert learned.later_block(**d) is None
    d = fixture()
    actions = d["schedule"]["current"]["days"]["monday"]
    actions.append(dict(time="15:15", action="eco"))
    assert learned.later_block(**d) is None
    actions.pop()
    actions[1]["action"] = "powerful"
    assert learned.later_block(**d) is None
    actions.pop()
    assert learned.later_block(**d) is None
    d = fixture()
    d["forecast"]["rows"] = [dict(ts=MON + h * H, t=5) for h in range(10, 18)]
    assert learned.later_block(**d) is None


@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_later_schedule_original_restored(hass, tmp_path, mode):
    await hass.config.async_set_time_zone("UTC")
    d = fixture()
    now = d["now"]
    slot = dict(d["window"], as_of=now, later_block=learned.later_block(**d))
    tank = DhwUsage(hass, SimpleNamespace())
    tank._window = slot
    tank.schedule_raw = RAW
    tank.schedule_ts = now - 1200
    assert tank.move_due_soon(now)
    tank.schedule_ts = now
    assert not tank.move_due_soon(now)
    coord = SimpleNamespace(dhw_usage=d["water"], dhw_tank=tank, dhw_schedule=d["schedule"])
    water = d["water"]["comfort_plan"]
    water.update(tank_sample_ts=now, learned_window=slot)
    site = await standalone_site(hass, tmp_path, HOT, "schedule", mode, strategy="learned_timing")
    site.now = now
    base = site.live.conditions
    c = replace(base, frame=replace(base.frame, observed=now))

    def check(view):
        return native_decisions.review(
            c.frame,
            now,
            (site.item,),
            frozenset(),
            {},
            {},
            {},
            view,
            {},
            (),
            "joint_model_unverified",
        )["decisions"][HOT]

    assert check(water) == "review_schedule_move"
    assert check(dict(status="enough")) == "keep_schedule"

    def route(revision=None):
        return native_routes.window(site.item, c, {}, State(ENT, "auto"), now, 100, coord, revision)

    assert route("other").veto
    slot["as_of"] = now - 121
    assert route().veto
    slot["as_of"] = now
    actual = route()
    assert actual.move["boost"]["start_ts"] == MON + 11.5 * H
    site.live = replace(site.live, conditions=actual)
    for returning in (False, True):
        answer = await site.run(return_due=returning)
        if mode == "ask":
            assert answer.startswith("ask:")
            answer = await site.run(approved=answer[4:], approved_at=site.now)
        assert answer == ("returning" if returning else "sending")
        site.observe()
        assert await site.run() == "confirmed"
    moved = site.calls[0][1]["schedules"]["heating"][SID]["actions"]
    assert "11:30:00" in moved["monday"] and "15:30:00" in moved["monday"]
    assert site.calls[1][1]["schedules"] == RAW[ENT]["schedules"]


async def test_usage_withdraws_later_option_when_schedule_is_disabled(hass):
    from tests.test_574_blueprint_support import _setup

    await hass.config.async_set_time_zone("UTC")
    c = (await _setup(hass)).runtime_data
    d = fixture()
    now = d["now"]
    c.energy_setup = {"lines": {"tank": {"litres": 230}}}
    c.dhw_usage = d["water"]
    c.dhw_schedule = d["schedule"]
    c.dhw_schedule.update(ts=now, reheats=dhw_schedule.reheats(dhw_schedule.parse_onecta(RAW)))
    c._weather = {**d["forecast"], "ok_ts": now}
    c.day_plan = {"price": d["prices"], "ts": now}
    c.dhw_tank.profile = {
        "ready": True,
        "weekdays": {"monday": {"days": 4, "slots": [{"slot": 30, "p": 1, "kwh_draw": 0.95}]}},
        "quiet_weekdays": {"tuesday": 4},
    }
    c.dhw_tank._refresh_window(now)
    plan = c.dhw_usage["comfort_plan"]
    assert plan["learned_window"]["later_block"]["start_ts"] == MON + 11.5 * H
    c.dhw_schedule["current"]["enabled"] = False
    c.dhw_tank._refresh_window(now + 60)
    assert plan["learned_window"] is None
