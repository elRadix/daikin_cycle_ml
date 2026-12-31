"""Empty DHW reserve must never create a second automatic run or a new owner."""
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml import dhw_once, dhw_reserve as reserve, plan_builder
from custom_components.daikin_cycle_ml.native_routes import MOVE_AHEAD_S
from tests.test_1619_week_set import onecta  # noqa: F401
from tests.test_1903_extra_run import unit  # noqa: F401

ZONE = ZoneInfo("Europe/Brussels")
H = 3600


async def test_only_the_nearest_verified_earlier_block(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    now = datetime(2027, 1, 1, 7, tzinfo=ZONE).timestamp()
    usual = now + 5*H
    live = NS(last_success_ts=now, last_sample_ts=now, attrs={}, mode="heating", state="idle")
    timer = {"enabled": 1, "interval": 7, "start_hour": 11, "duration_min": 40}
    info = {"last_hot_ts": now-4*86400, "status": "ok", "scheduled": timer}
    compare = {"weekday": "friday", "ts": now, "usual_ts": usual,
               "starts": [{"ts": now+H, "why": "taken"}, {"ts": now+2*H}, {"ts": now+2*H, "why": None}]}
    move = {"reason": "no_gain", "compare": compare, "next_reheat": {"ts": usual}}
    schedule = {"current": {"enabled": True}, "ts": now, "source": "schedule", "legionella": info,
                "move_plan": move, "reheats": [{"weekday": "friday", "time_s": 12*H}]}
    water = {"next": {"reason": "reserve"}, "status": "low", "reason": "reserve_low", "as_of": now,
             "tank_sample_ts": now, "tank_c": 14, "reserve_kwh": 0, "heating": False,
             "second_probe_display": {"temp_c": 18, "reported_ts": now}, "tank_layout_r8t_upper": True,
             "scheduled_reheat": {"start_ts": usual, "as_of": now}}
    usage = {"comfort_plan": water, "extra_boost": {"state": "idle"}}
    c = NS(hass=hass, data=live, dhw_usage=usage, dhw_schedule=schedule)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_schedule", lambda *_: schedule)

    def option():
        return reserve.earlier(c, now, MOVE_AHEAD_S)

    assert option() == {"start_ts": now+2*H, "reheat_ts": usual, "weekday": "friday", "kind": "reserve"}
    assert plan_builder._joint_heat_reason(c, now) == "draw_profile_unverified"
    for obj, key, value in (
        (water, "tank_sample_ts", now-121), (water, "second_probe_display", None),
        (water, "tank_layout_r8t_upper", False), (water, "tank_c", 44), (water, "heating", True),
        (water, "next", {"reason": "after_use"}), (water, "reserve_kwh", 1),
        (water["second_probe_display"], "temp_c", 48), (water["second_probe_display"], "reported_ts", now+1),
        (usage, "extra_boost", {"state": "scheduled"}), (move, "reason", "few_runs"),
        (usage, "extra_boost", {"state": "idle", "act_blocked": "storage_unavailable"}),
        (move, "next_reheat", {"ts": usual-1}), (compare, "ts", now-1), (compare, "weekday", "monday"),
        (compare, "starts", [{"ts": now+2*H+60, "why": None}]), (compare, "starts", []),
        (timer, "interval", 5), (info, "last_hot_ts", now+1), (info, "last_hot_ts", now-8*86400),
        (vars(live), "last_success_ts", now-121), (vars(live), "attrs", {"BSH": "ON"}),
    ):
        old, obj[key] = obj[key], value
        assert option() is None, (key, value)
        obj[key] = old

    for interval, hour in ((5, 8), (0, 7), (None, 7), (7, None)):
        timer.update(interval=interval, start_hour=hour)
        assert plan_builder._joint_heat_reason(c, now) == "disinfection_not_cleared"


async def test_separate_schedule_preview_cannot_enqueue_or_write(unit, monkeypatch):  # noqa: F811
    s = unit
    await s.judge()
    c = s.coordinator
    c.data = NS(last_success_ts=s.now, last_sample_ts=s.now, attrs={}, mode="heating")
    c.dhw_schedule["legionella"]["last_hot_ts"] = s.now - 86400
    water = {"next": {"reason": "reserve"}, "status": "low", "reason": "reserve_low", "as_of": s.now,
             "tank_sample_ts": s.now, "tank_c": 14, "reserve_kwh": 0, "heating": False,
             "second_probe_display": {"temp_c": 18, "reported_ts": s.now}, "tank_layout_r8t_upper": True}
    c.dhw_usage = {"week_plan": s.week.public(), "comfort_plan": water}

    async def reread():
        await s.judge()
        c.dhw_schedule["legionella"]["last_hot_ts"] = s.now - 86400

    monkeypatch.setattr(s.usage, "async_judge_schedule", reread)
    monkeypatch.setattr(s.usage, "_comfort", lambda *_: water)
    queue = s.usage.one_off
    queue._loaded = True
    monkeypatch.setattr(queue, "_candidate", lambda: (None, "native_queue_unavailable"))
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_schedule", lambda *_: c.dhw_schedule)
    status = queue.public(s.now)
    assert status["can_request"] is False and status["act_blocked"] == "native_queue_unavailable"
    preview = status["schedule_request"]
    assert preview["requires_confirmation"] and preview["level"] == "comfort"
    assert preview["end_ts"] > preview["start_ts"] > s.now
    c.dhw_schedule["legionella"]["scheduled"]["interval"] = 2
    assert "schedule_request" not in queue.public(s.now)
    c.dhw_usage["week_plan"]["seen"] = "stale"
    assert "schedule_request" not in queue.public(s.now)
    assert not s.sent and not s.once.row
    ticks = iter(range(1000))
    monkeypatch.setattr(dhw_once.cloud_schedule, "time", NS(time=lambda: s.now - 1 + next(ticks) / 1000))
    queue._loaded = False
    assert await s.press(require_empty=True, level="comfort") == "reserve_unverified"
    queue._loaded = True
    s.left = 6
    assert await s.press(require_empty=True, level="comfort") == "reserve_unverified"
    s.left = 100
    c.dhw_schedule["legionella"]["scheduled"]["interval"] = 3
    c.dhw_usage["pause_reason"] = "holiday"
    assert await s.press(require_empty=True, level="comfort") == "reserve_unverified"
    assert not s.sent and not s.once.row
    c.dhw_usage["pause_reason"] = None
    with monkeypatch.context() as m:
        m.setattr(dhw_once.cloud_schedule, "reserve", lambda *_: 1)
        assert await s.press(require_empty=True, level="comfort") == "reserve_unverified"
        m.setattr(dhw_once.cloud_schedule, "proven", lambda *_: False)
        assert await s.press(require_empty=True, level="comfort") == "reserve_unverified"
    assert not s.sent
    assert "at" in await s.press(require_empty=True, level="comfort")
    from tests.test_1619_week_set import _done
    assert await _done(s) == "done"
    assert len(s.sent) == 1 and s.once.row["level"] == "comfort"
    assert await s.press(require_empty=True, level="comfort") == "busy"
    s.now = s.once.row["end_ts"] + dhw_once.AFTER_S
    await s.once.async_tick(s.now)
    s.now += 2 * dhw_once.cloud_schedule.SETTLE_S + 1
    await s.once.async_tick(s.now)
    assert not s.once.row and s.tuesday() == s.day and len(s.sent) == 2
