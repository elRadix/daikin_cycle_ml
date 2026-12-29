"""#1915: ordinary values change while a function stays on Automatic; its permission and P1/P2 reserve stay."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest

from custom_components.daikin_cycle_ml import native_live_settings as live
from custom_components.daikin_cycle_ml.native_dhw_queue import KEY as ONE_OFF
from custom_components.daikin_cycle_ml.native_profiles import CURVE, HOT, KEY, ROOM, SCHEDULE, SUN
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1538_self_confirmed_heating import unit  # noqa: F401
from tests.test_1823_p1p2_reserve import outage, permit, rows, spare, state  # noqa: F401


def current(s):
    return rows(s, KEY)["profiles"][s.name]["current"]


async def save(s, error="", mode="act", **values):
    await s.scan(tick=0)
    view = await s.command("read_profiles")
    row = view["profiles"][s.name]
    extra = {"error": error} if error else {}
    return await s.command("save_profile", feature=s.name, scope=row["scope"], revision=view["revision"], mode=mode,
                           values={**row["values"], **values}, **extra)


def warmer(s):
    return {"setpoint" if s.name == ROOM else "target_temp": 20.5, "hysteresis": 0.6}


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_values_change_while_heating_is_held_off(spare):  # noqa: F811
    s = spare
    await s.allow()
    before, held = permit(s), state(s)
    await save(s, **warmer(s))
    now = permit(s)
    assert {k: v for k, v in now.items() if k != "route_scope"} == before and state(s) == held
    assert current(s)["values"]["hysteresis"] == 0.6 and current(s)["mode"] == "act"
    # The same connection, the same open change, no command and no new permission.
    assert await s.both("off", "off", tick=30) == "holding"
    assert not s.on and not s.off and len(s.calls) == 1
    row = (await s.command("read_profiles"))["profiles"][s.name]
    assert row["enrolled"] and row["effective"] == "act" and row["undo"] and "hysteresis" in row["live"]
    # A second change keeps the first key, and the values can be put back.
    await save(s, hysteresis=0.8)
    assert permit(s) == now
    await s.scan(tick=0)
    await s.ask("undo_profile")
    assert permit(s) == now and current(s)["values"]["hysteresis"] == 0.6
    # The reserve still takes over, and heating still comes back.
    await outage(s, 12)
    assert permit(s)["binding"] == now["reserve"]["spare"]["binding"]
    s.auto.update(outdoor_c=1, running=False, safe_to_adjust=False)
    await s.both("off", "off")
    assert len(s.on) == 1


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_warmer_target_ends_the_stop_with_the_new_value(spare):  # noqa: F811
    s = spare
    s.auto.update(room_c=20.8)
    for _ in range(60):
        await s.both("off", "off", tick=60)
    if len(s.calls) == 1:                       # still off at the old target: the new one decides
        await save(s, **{"setpoint" if s.name == ROOM else "target_temp": 24})
        await s.both("off", "off", tick=2)
    assert [c.data["hvac_mode"] for c in s.calls] == ["off", "heat"]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_a_command_on_its_way_is_confirmed_first(hass, unit):  # noqa: F811
    s = unit
    assert state(s)["pending"] == 1
    before = state(s)
    await save(s, hysteresis=0.6)
    assert state(s) == before
    assert await s.scan("off", "off", tick=40) in ("confirmed", "holding") and not state(s)["pending"]
    assert len(s.calls) == 1 and current(s)["values"]["hysteresis"] == 0.6


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_what_still_needs_a_stop(hass, unit):  # noqa: F811
    s = unit
    before = permit(s), current(s)
    await save(s, error="stop_unattended_first", mode="advise")
    await save(s, error="stop_unattended_first",
               **({"backend_order": "onecta,p1p2,espaltherma_v2"} if s.name == ROOM else {"method": "climate"}))
    with pytest.raises(AssertionError, match="commission_failed|commission_blocked"):
        await save(s, hysteresis=9)                 # outside the limits of the setting
    with closing(sqlite3.connect(s.runtime.journal.path)) as db, db:
        db.execute("INSERT OR REPLACE INTO model_state(key,value_json,updated_ts) VALUES(?,?,0)",
                   (ONE_OFF, json.dumps({"source": "native", "state": "active"})))
    await save(s, error="hot_water_pending", hysteresis=0.6)
    with closing(sqlite3.connect(s.runtime.journal.path)) as db, db:
        db.execute("DELETE FROM model_state WHERE key=?", (ONE_OFF,))
    assert (permit(s), current(s)) == before
    await s.scan("off", "off", tick=40)
    view = await s.command("read_profiles")
    await s.command("stop_function", feature=s.name, revision=view["revision"])
    await save(s, error="stop_unattended_first", hysteresis=0.6)            # heating must come back first
    assert not live.possible(s.name, {"permit": permit(s), "current": current(s)}, None)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_the_day_plan_changes_without_a_stop(hass, spare):  # noqa: F811
    s = spare
    if s.name != ROOM:
        return
    await s.allow()
    before = permit(s)
    day = {"day_targets": "06:00=20.5,17:00=21.5", "follow_day_plan": True, "night_hours": "22:00-05:00", "night_setpoint": 19}
    for change in (day, {"day_targets": "off", "follow_day_plan": False, "night_hours": "off"}):
        await save(s, **change)
        assert change.items() <= current(s)["values"].items()
        await s.both(None, None, hass.states.get(s.switch).state, tick=30)
        assert s.runtime.status["functions"][s.name] != "binding_changed" and s.runtime.status["function_modes"][s.name] == "act"
        assert {k: v for k, v in permit(s).items() if k != "route_scope"} == before


def test_only_ordinary_values_are_live():
    assert live.live_fields(CURVE) == frozenset()
    assert {"night_hours", "day_targets", "follow_day_plan", "min_off_minutes"} <= live.live_fields(ROOM)
    assert not {"backend_order", "setpoint_unit"} & live.live_fields(ROOM)
    assert "quiet_hours" in live.live_fields(SCHEDULE) and "method" not in live.live_fields(SCHEDULE)
    assert not {"strategy", "method", "peak_limit_kw"} & live.live_fields(HOT) and "house_settings" not in live.live_fields(ROOM)
    assert "boost_k" in live.live_fields(HOT) and "max_room_c" in live.live_fields(SUN)
