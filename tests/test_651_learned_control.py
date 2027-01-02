"""Learned DHW limits in a real HA registry and the native decision path."""
from datetime import date
from types import SimpleNamespace

from custom_components.daikin_cycle_ml import dhw_usage, native_actions, native_routes
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.engine import dhw_advice, dhw_profile, dhw_tank
from custom_components.daikin_cycle_ml.storage import dhw_samples
from homeassistant.core import State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import MON, _weeks
from tests.test_1086_fleet import HOT, make


def test_absence_needs_observations():
    day = [(i * 60, 50, dhw_tank.OBSERVED) for i in range(1441)]
    assert dhw_profile.absent(day, None, 86400)
    assert not dhw_profile.absent(day, 1, 86400)
    assert not dhw_profile.absent(day[:500] + day[530:], None, 86400)
    assert not dhw_profile.absent(day[:-4], None, 86400)
    assert not dhw_profile.absent([(0, 50, 0)], None, 86400)


async def test_holiday_registry_and_learning(hass):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    usage = entry.runtime_data.dhw_tank
    reg = er.async_get(hass)
    devices = dr.async_get(hass)
    platform = dhw_usage.ONECTA
    gateway = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(platform, "gw")})
    child = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(platform, "gw_dhw")})
    devices.async_update_device(child.id, via_device_id=gateway.id)
    heater = reg.async_get_or_create("water_heater", platform, "gw_dhw", device_id=child.id)
    today = date(2026, 11, 2)
    for field in ("start", "end"):
        sensor = reg.async_get_or_create("sensor", platform, f"gw_zone_holiday_{field}_date", device_id=gateway.id)
        assert not usage._holiday(today)
        hass.states.async_set(sensor.entity_id, today.isoformat())
    assert usage._holiday(today)
    assert not usage._holiday(date(2026, 11, 3))
    rows = _weeks(2)
    await dhw_samples.insert(usage._conn(), rows)
    entry.runtime_data.data.attrs[ATTR_DHW_TANK_TEMP] = 45
    assert await usage.async_sample(MON + 750 * 60)
    assert entry.runtime_data.dhw_usage["pause_reason"] == "holiday"
    hass.states.async_set(sensor.entity_id, "unknown")
    assert not usage._holiday(today)
    reg.async_update_entity(heater.entity_id, device_id=gateway.id)
    assert not usage._holiday(today)
    hass.states.async_remove(sensor.entity_id)
    profile = await usage.async_learn(MON + 14 * 86400)
    assert profile["holiday_days"] == 1
    assert profile["days"] == 13
    assert profile["weekdays"]["monday"]["days"] == 1


async def test_native_learned_ceiling(hass, tmp_path):
    site = await make(hass, tmp_path, HOT)
    now = site.now
    target = State("number.water", "51", {"min": 30, "max": 60})
    slot = dict(start_ts=now, end_ts=now + 600, reheat_ts=now + 3600, weekday="sunday", reheat="23:00")
    auto = {"dhw_boost": {"want": True, "boost": slot}}
    profile = {"ready": True, "weekdays": {"monday": {"days": 4}}}
    event = dict(reheat_day="sunday", reheat="23:00", needed_c=52.5, p=0.8)
    reheats = [{"weekday": "sunday", "time_s": 82800}]
    advice = dict(as_of=now, reheats=reheats, days=[dict(weekday="monday", events=[event])])
    usage = dict(profile=profile, standing_loss_k_per_h=0.3, hp_max_tank_c=55, hp_max_proven_tank_c=55, setpoint_advice=advice,
                 comfort_plan=dict(status="enough", tank_c=40, tank_sample_ts=now))
    schedule = dict(ts=now, source="schedule", current={"enabled": True}, reheats=reheats, legionella={"status": "ok", "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}})
    coordinator = SimpleNamespace(dhw_usage=usage, dhw_schedule=schedule)

    def evaluate():
        return native_routes.window(site.item, site.live.conditions, auto, target, now, 100, coordinator)

    profile["ready"] = False
    assert evaluate().slot.maximum == 60
    profile["ready"] = True
    for enabled in (False, None):
        schedule["current"]["enabled"] = enabled
        assert not evaluate().reserve_clear
    schedule["current"]["enabled"] = True
    state = evaluate()
    assert state.slot.maximum == 53
    assert native_actions.plan(site.item, state, now)[0].after == 53
    assert dhw_advice.boost_ceiling(usage, schedule, slot, now + 22000) is None
    assert dhw_advice.boost_ceiling(usage, schedule, dict(slot, weekday="tuesday"), now) is None
    event["p"] = 0.4
    assert not evaluate().reserve_clear
    event["p"] = 0.8
    usage["hp_max_tank_c"] = usage["hp_max_proven_tank_c"] = 52
    assert not evaluate().reserve_clear
    schedule["legionella"]["status"] = "overdue"
    assert not evaluate().reserve_clear
    usage["week_plan"] = {"once": {"start_ts": now}}                 # #1903: the user's extra run is in the schedule
    assert evaluate().veto == "dhw_competing_plan" and not evaluate().reserve_clear
    usage["pause_reason"] = "holiday"
    assert evaluate().veto == "dhw_absent"
