"""Synthetic hot-water schedule and evidence regression cases."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import aiosqlite
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import dhw_target_set as dts
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_move, dhw_schedule, dhw_tank
from custom_components.daikin_cycle_ml.storage import dhw_samples
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_1614_tank_target import OWN, heat_pump  # noqa: F401
from tests.test_1614_tank_target_set import NUMBER, READING, SET, T0, pump  # noqa: F401

ZONE = ZoneInfo("Europe/Brussels")
TANK = "water_heater.test"
H = 3600


def _schedule():
    actions = {"00:00:00": {"t": "turn_off"}, "10:00:00": {"t": "comfort"},
               "10:30:00": {"t": "turn_off"}, "11:00:00": {"t": "comfort"},
               "11:30:00": {"t": "turn_off"}, "12:00:00": {"t": "comfort"},
               "12:30:00": {"t": "turn_off"}}
    return {TANK: {"schedules": {"heating": {"one": {"actions": {"sunday": actions}}}}}}



@pytest.mark.parametrize("month,day", [(3, 29), (10, 25)])
def test_clock_change_day_cannot_move_wrong_schedule_block(hass, monkeypatch, month, day):
    at = lambda h: datetime(2026, month, day, h, tzinfo=ZONE).timestamp()  # noqa: E731
    now = at(6)
    boost = dict(start_ts=at(9 if month == 3 else 15), reheat_ts=at(11), weekday="sunday", target_c=50, minutes=60)
    coordinator = NS(dhw_schedule=dict(current=dict(mode="heating", id="one", enabled=True), move_plan=dict(boost=boost)))
    usage = DhwUsage(hass, coordinator)
    usage.schedule_raw, usage.schedule_ts = _schedule(), now
    monkeypatch.setattr(usage, "schedule_current", lambda: True)
    with monkeypatch.context() as local:
        local.setattr(dt_util, "DEFAULT_TIME_ZONE", ZONE)
        result = usage.move_now(now, {}, False, {})
    assert result["want"] is None and result["schedules"] is None


def test_future_schedule_receipt_is_not_fresh():
    day = 1700000000.0
    now = day + 6 * H
    boost = dict(start_ts=day + 9 * H, reheat_ts=day + 10 * H, weekday="sunday")
    out = dhw_move.decide(now=now, raw=_schedule(), mode="heating", sched_id="one", boost=boost,
                          day_start=day, held=None, read_ts=now+1)
    assert out["want"] is None and out["reason"] == "stale_read"


@pytest.mark.parametrize("last", [T0 + 1, T0 - 8 * 86400 - 1])
def test_disinfection_age_never_accepts_future_or_rounded_overdue_evidence(last):
    info = dhw_schedule.legionella(last, T0 - 30 * 86400, T0)
    assert info["status"] != "ok"


async def test_held_or_hourly_tank_values_are_not_genuine_hot_receipts():
    async with aiosqlite.connect(":memory:") as db:
        await db.execute(dhw_samples.DDL)
        await dhw_samples.insert(db, [(T0 - 180, 61, dhw_tank.OBSERVED),
                                      (T0 - 120, 63, 0), (T0 - 60, 65, dhw_tank.HOURLY | dhw_tank.OBSERVED)])
        assert await dhw_samples.last_at_or_above(db, 60) == T0 - 180


async def test_manual_restore_button_must_belong_to_same_pump(heat_pump):  # noqa: F811
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **SET)
    foreign = heat_pump.another("other")
    heat_pump.add("button", "espaltherma_hot_water_target_restore", "unknown", foreign)
    assert heat_pump.facts(55.0)["restore"] is None


async def test_manual_restore_does_not_send_foreign_button(pump, heat_pump):  # noqa: F811
    pump.report(NUMBER, "55", T0 - 30, **SET)
    button = heat_pump.add("button", "espaltherma_hot_water_target_restore", "unknown", heat_pump.another("other"))
    calls = async_mock_service(pump.hass, "button", "press")
    assert await pump.send(by="set", restore=button) == "changed"
    assert not calls


@pytest.mark.parametrize("kind", ["retained", "assumed_state", "restored", "user", "automation"])
async def test_tank_target_websocket_independent_device_evidence(pump, kind):  # noqa: F811
    async_mock_service(pump.hass, "number", "set_value")
    assert await pump.send(value=55.0) == {"at": T0}
    pump.clock[0] = T0 + 30
    pump.report(NUMBER, "55", T0 + 5, **SET)
    context = Context(user_id="operator") if kind == "user" else Context(parent_id="automation") if kind == "automation" else None
    attrs = {kind: True} if context is None else {}
    pump.hass.states.async_set(READING, "55", attrs, context=context, timestamp=T0+10, force_update=True)
    assert pump.target()["request"]["state"] == "wait"
    pump.report(READING, "55", T0 + 15)
    assert pump.target()["request"]["state"] == "done"


async def test_manual_target_feedback_ignores_foreign_config_entry(pump):  # noqa: F811
    registry = er.async_get(pump.hass)
    source = registry.async_get(READING)
    other = MockConfigEntry(domain="mqtt")
    other.add_to_hass(pump.hass)
    registry.async_get_or_create("sensor", "mqtt", "second_dhw_setpoint", config_entry=other, device_id=source.device_id)
    assert dts._sources(pump.hass, NUMBER, None) == {READING: None}


def test_malformed_tank_number_does_not_break_planner(heat_pump):  # noqa: F811
    heat_pump.add("number", "espaltherma_hot_water_target", "not-a-temperature", **OWN)
    target = heat_pump.facts()
    assert target["entity"] is None and target["target_c"] == 58


@pytest.mark.parametrize("new", [dict(state="unavailable"), dict(state="preview", start_ts=None, target_c=53)])
async def test_new_unavailable_preview_revokes_previous_native_queue_permission(hass, monkeypatch, hass_admin_user, new):
    from tests.test_894_dhw_one_off import _Rig

    rig = _Rig(hass, hass_admin_user)
    q = rig.usage.one_off
    candidate = dict(source="native", automation="native.smart_hot_water", entity="switch.boost",
                     method="switch", route_binding="route", scope="scope", profile_revision=3,
                     mode="act", boost_limit_c=rig.goal)
    rig.coord.control.native = NS(enrolled={"smart_hot_water"}, native_water_candidate=candidate, current=lambda: True)
    hass.states.async_set(candidate["entity"], "off")
    await q.async_load()
    assert (await q.async_request(rig.now))["state"] == "scheduled"
    rig.advance(rig.start)
    await q.async_tick(rig.now)
    assert q.native_signal(rig.now)["want"]
    rig.advance(rig.now + 10)
    monkeypatch.setattr(rig.usage, "extra_boost_preview", lambda *_a, **_kw: new)
    await q.async_tick(rig.now)
    assert not q.native_signal(rig.now)["want"] and not rig.writes


def test_ordinary_day_and_unknown_zone():
    import json

    day = datetime(2026, 4, 5, tzinfo=ZONE).timestamp()
    now = day + 6 * H
    boost = dict(start_ts=day + 9 * H, reheat_ts=day + 10 * H, weekday="sunday")
    kwargs = dict(now=now, raw=_schedule(), mode="heating", sched_id="one", boost=boost,
                  day_start=day, held=None, read_ts=now)
    # Native fleet transports this evidence in JSON.
    encoded = json.loads(json.dumps({**kwargs, "zone": str(ZONE)}))
    assert dhw_move.decide(**encoded)["want"] == "move"
    assert dhw_move.decide(**kwargs, zone="Bad/Zone")["reason"] == "no_plan"
    assert dhw_move.decide(**{**kwargs, "day_start": day + 1}, zone=str(ZONE))["reason"] == "no_plan"


@pytest.mark.parametrize("last", [float("nan"), 0.0, -1.0, float("inf")])
def test_unusable_hot_timestamp(last):
    assert dhw_schedule.legionella(last, T0 - 20 * 86400, T0)["status"] != "ok"


async def test_cutoff_excludes_future_tank_reports():
    async with aiosqlite.connect(":memory:") as db:
        await db.execute(dhw_samples.DDL)
        await dhw_samples.insert(db, [(T0 + 1, 61, dhw_tank.OBSERVED)])
        assert await dhw_samples.last_at_or_above(db, 60, until=T0) is None


def test_nonfinite_tank_number_does_not_break_planner(heat_pump):  # noqa: F811
    heat_pump.add("number", "espaltherma_hot_water_target", "nan", **OWN)
    assert heat_pump.facts()["entity"] is None


def test_unavailable_same_device_restore_not_offered(heat_pump):  # noqa: F811
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **SET)
    heat_pump.add("button", "espaltherma_hot_water_target_restore", "unavailable")
    assert heat_pump.facts(55.0)["restore"] is None


@pytest.fixture(autouse=True)
def _fresh_installer_fields(monkeypatch):
    from tests.test_1614_tank_target import simulated_installer_fields
    monkeypatch.setattr("custom_components.daikin_cycle_ml.dhw_target.hygiene_fields", simulated_installer_fields)
