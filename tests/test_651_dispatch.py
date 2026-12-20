"""Onecta dispatch races, hourly PV carryover and P1/P2 schedule protection."""

from dataclasses import replace
from datetime import UTC

import pytest

from custom_components.daikin_cycle_ml import native_routes
from custom_components.daikin_cycle_ml.engine import dhw_boost, dhw_extra, dhw_schedule
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_learned as learned
from homeassistant.core import State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup
from tests.test_651_timing import ENT, RAW, fixture
from tests.test_651_water_windows import MON, H, inputs
from tests.test_1355_routes import HOT, standalone_site


@pytest.mark.parametrize("strategy", ["learned_timing", "move"])
async def test_schedule_selector_off_blocks_native_write(hass, tmp_path, strategy):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    coord = entry.runtime_data
    tank = coord.dhw_tank
    platform = "daikin_onecta"
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(platform, "water")}
    )
    reg = er.async_get(hass)
    heater = reg.async_get_or_create(
        "water_heater",
        platform,
        "gateway_tank",
        device_id=device.id,
        config_entry=entry,
        suggested_object_id="water_heater",
    )
    assert heater.entity_id == ENT
    hass.states.async_set(ENT, "auto")
    select = reg.async_get_or_create(
        "select", platform, "gateway_tank_schedule", device_id=device.id, config_entry=entry
    )
    hass.states.async_set(
        select.entity_id, "User defined" if strategy == "learned_timing" else "off"
    )
    d = fixture()
    now = d["now"]
    tank.schedule_raw = RAW
    tank.schedule_ts = now
    parsed = dhw_schedule.parse_onecta(RAW)
    tank._selection = tank._active_schedule(parsed)
    current = dhw_schedule.current(parsed)

    coord.dhw_usage = d["water"]
    coord.dhw_schedule = d["schedule"]
    coord.dhw_schedule.update(current=current, ts=now, reheats=dhw_schedule.reheats(parsed))
    coord.energy_setup = {"lines": {"tank": {"litres": 230}}}
    coord._weather = {**d["forecast"], "ok_ts": now}
    coord.day_plan = {"price": d["prices"], "ts": now}
    tank.profile = {
        "ready": True,
        "weekdays": {"monday": {"days": 4, "slots": [{"slot": 30, "p": 1, "kwh_draw": 0.95}]}},
        "quiet_weekdays": {"tuesday": 4},
    }
    water = coord.dhw_usage["comfort_plan"]
    water["tank_sample_ts"] = now
    tank._refresh_window(now)
    if strategy == "move":
        coord.dhw_schedule["move_plan"] = dhw_boost.plan(
            coord.dhw_schedule["reheats"],
            days=[(MON, "monday"), (MON + 24 * H, "tuesday")],
            now=now,
            t_at=lambda t: 15 if t == MON + 13 * H else 0,
            model=d["schedule"]["learned_cop"],
            kwh_heat=4,
            move=True,
            setpoint_c=52,
        )
        assert coord.dhw_schedule["move_plan"]["boost"]
        assert not current["enabled"]
    else:
        assert water["learned_window"]["later_block"]
        hass.states.async_set(select.entity_id, "off")
    assert tank._selected_schedule() == ""
    if strategy == "move":
        assert tank.move_now(now, {}, False, {})["want"] != "move"
    s = await standalone_site(hass, tmp_path, HOT, "schedule", "act", strategy=strategy)
    s.now = now + 10
    c = s.live.conditions
    c = replace(c, frame=replace(c.frame, observed=s.now), move={}, veto="")
    c = native_routes.window(s.item, c, {}, hass.states.get(ENT), s.now, 100, coord)
    assert await s.run(conditions=c) == "dhw_schedule_unverified"
    assert not s.calls


def test_pending_solar_hour_retains_only_remaining_production():
    d = inputs()
    d["water"]["standing_loss_k_per_h"] = 0
    start = MON + H
    solar = {
        "ts": start - 60,
        "bias_used": True,
        "plan": {"base_src": "learned", "rows": [{"ts": start, "spare": 3}]},
    }
    for now in [start - 60, start, start + 1, start + 120]:
        d.update(
            now=now,
            spare=dhw_extra.surplus(
                solar, now, battery_configured=False, pending_start=d["previous"].get("start_ts")
            ),
        )
        slot = learned.choose(**d)
        assert slot["start_ts"] == start and slot["reason"] == "solar"
        d["previous"] = slot
    assert d["spare"][start] == pytest.approx(3 * 3480 / 3600)
    assert not dhw_extra.surplus(solar, start + 121, battery_configured=False, pending_start=start)
    assert not dhw_extra.surplus(solar, start + 1, battery_configured=False)
    assert not dhw_extra.surplus(
        dict(solar, ts=start + 1), start + 2, battery_configured=False, pending_start=start
    )


async def test_inflight_read_never_refreshes_old_schedule(hass, tmp_path, monkeypatch):
    import asyncio

    await hass.config.async_set_time_zone("UTC")
    coord = (await _setup(hass)).runtime_data
    tank = coord.dhw_tank
    d = fixture()
    now = d["now"]
    tank.schedule_raw = RAW
    tank.schedule_ts = now - 3600
    coord.dhw_usage = d["water"]
    coord.dhw_schedule = d["schedule"]
    coord.dhw_usage["comfort_plan"].update(
        tank_sample_ts=now,
        learned_window=dict(d["window"], as_of=now, later_block=learned.later_block(**d)),
    )
    s = await standalone_site(hass, tmp_path, HOT, "schedule", "act", strategy="learned_timing")
    s.now = now
    c = s.live.conditions
    c = replace(c, frame=replace(c.frame, observed=now), move={}, veto="")

    def route():
        return native_routes.window(s.item, c, {}, State(ENT, "auto"), now, 100, coord)

    assert await s.run(conditions=route()) == "idle"
    entered = asyncio.Event()

    async def delayed(self):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(type(tank), "_read_onecta", delayed)
    task = asyncio.create_task(tank.async_judge_schedule(now))
    try:
        await entered.wait()
        assert tank.schedule_ts == now - 3600
        assert await s.run(conditions=route()) == "dhw_schedule_unverified"
        assert not s.calls
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize(
    "enabled,hour,duration,day,age,expected",
    [
        (1, 23, 60, 0, 1, False),
        (1, 18, 60, 0, 1, True),
        (1, 23, 60, 1, 1, True),
        (1, 5, 60, 1, 1, False),
        (1, 5, 60, 2, 1, True),
        (1, 23, 60, 7, 1, False),
        (1, 23, None, 1, 1, False),
        (1, 5, 60, None, 1, False),
        (1, 23, 60, 0, 10, False),
        (0, None, None, None, 1, True),
        (0, None, None, None, 10, False),
        (0, None, None, None, -1, False),
    ],
)
def test_p1p2_disinfection(enabled, hour, duration, day, age, expected):
    d = inputs()
    now = d["now"]
    sch = d["schedule"]
    fields = {
        key: {"value": v}
        for key, v in (("2-01", enabled), ("2-02", hour), ("2-04", duration), ("2-00", day))
        if v is not None
    }
    sch["legionella"] = dhw_schedule.legionella(now - age * 86400, now - 30 * 86400, now, fields)
    p = comfort.plan(
        now=now,
        tz=UTC,
        has_tank=True,
        tank_c=46,
        tank_ts=now,
        litres=230,
        loss_kph=0.05,
        setpoint_c=52,
        hp_max_c=56,
        learned=d["profile"],
        schedule=sch,
    )
    p["heating"] = False
    d["water"]["comfort_plan"] = p
    assert (p["reason"] != "disinfection_guard") is expected
    assert bool(learned.choose(**d)) is expected
    # The independent window validator must also reject a stale comfort snapshot.
    p["reason"] = "reserve_sufficient"
    assert bool(learned.choose(**d)) is expected


def test_postponement_checks_entire_shifted_block():
    d = fixture()
    d["schedule"]["legionella"]["scheduled"] = {
        "enabled": 1,
        "start_hour": 16.5,
        "duration_min": 60,
    }
    assert learned.later_block(**d) is None


def test_disinfection_clock_change_and_midnight():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Brussels")
    info = {
        "legionella": {
            "status": "ok",
            "scheduled": {"enabled": 1, "start_hour": 2.5, "duration_min": 60},
        }
    }
    for month, day in ((3, 29), (10, 25)):
        for fold in (0, 1):
            t = datetime(2026, month, day, 2, 30, tzinfo=tz, fold=fold).timestamp()
            assert not comfort.hygiene_clear(info, t, t + H, tz)
            assert comfort.hygiene_clear(info, t + 6 * H, t + 7 * H, tz)
    info["legionella"]["scheduled"]["start_hour"] = 23
    t = datetime(2026, 11, 2, 0, 30, tzinfo=tz).timestamp()
    assert not comfort.hygiene_clear(info, t, t + H, tz)
    assert comfort.hygiene_clear(info, t + 5 * H, t + 6 * H, tz)


async def test_solar_start_on_late_sample(hass):
    await hass.config.async_set_time_zone("UTC")
    c = (await _setup(hass)).runtime_data
    d = inputs()
    c.dhw_usage = d["water"]
    c.dhw_usage["standing_loss_k_per_h"] = 0
    c.dhw_schedule = d["schedule"]
    c.dhw_tank.profile = d["profile"]
    c._weather = d["forecast"]
    c.day_plan = {"price": d["prices"], "ts": MON}
    c.energy_setup = {"lines": {"tank": {"litres": 230}, "export_price": {"number": 0.05}}}
    start = MON + H
    c.solar_plan = {
        "ts": start - 60,
        "bias_used": True,
        "plan": {"base_src": "learned", "rows": [{"ts": start, "spare": 3}]},
    }
    for now in (start - 60, start + 1):
        c.dhw_tank._refresh_window(now)
        assert c.dhw_usage["comfort_plan"]["learned_window"]["start_ts"] == start
    c.solar_plan["bias_used"] = False
    c.dhw_tank._refresh_window(start + 2)
    assert c.dhw_usage["comfort_plan"]["learned_window"]["reason"] == "schedule"
