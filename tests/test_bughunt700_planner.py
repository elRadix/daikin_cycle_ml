"""Planner source continuity, capacity and DHW timeline regressions."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from homeassistant.helpers import entity_registry as er
from tests.test_643_prices import _quarters
from tests.test_652_day_plan import DAY, HOURS, TZ, H, _inp, _moves


def test_best_time_move_does_not_overlap_another_native_reheat():
    first, second = HOURS[10], HOURS[13]
    result = _moves([first, second], HOURS[9], native_reheats=[first, second], best_time={
        first: {"start": second - 1800, "saving_cost": .12, "saving_kwh": .1}})
    assert result[0]["start"] == first and not result[0]["moved"]


def test_an_accepted_best_time_move_reserves_its_compressor_slot():
    first, second = HOURS[10], HOURS[13]
    result = _moves([first, second], HOURS[9], best_time={
        first: {"start": HOURS[12], "saving_cost": .12, "saving_kwh": .1}},
        prices=[(HOURS[0], .3), (HOURS[12], .01), (HOURS[13], .3)], solar_wh={})
    assert result[0]["start"] == HOURS[12]
    assert result[1]["start"] != HOURS[12]


def test_delaying_water_reheat_never_subtracts_standing_loss_from_required_heat():
    at = HOURS[11]
    dhw = {"reheats": [at], "cop_at": lambda _: 3., "heat_kwh": .5, "loss_kw": .3,
           "best_time": {at: {"start": HOURS[15], "saving_cost": .12, "saving_kwh": .1}}}
    result = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp(dhw=dhw, house={}))
    assert result["estimates"]["dhw_kwh"] == .5
    assert result["estimates"]["dhw_el_kwh"] == .17


@pytest.mark.parametrize("kind", ["dynamic", "generic"])
async def test_disabled_price_entity_does_not_seed_future_rate(hass, monkeypatch, kind):
    reg = er.async_get(hass)
    item = reg.async_get_or_create("sensor", "nordpool" if kind == "dynamic" else "template", "spot")
    eid = item.entity_id
    reg.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(eid, "0.1", _quarters(HOURS[0]) | {"unit_of_measurement": "EUR/kWh"})
    monkeypatch.setattr(pb.time, "time", lambda: HOURS[9])
    monkeypatch.setattr(pb, "_points", AsyncMock(return_value=[]))
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": eid}}})
    prices, _ = await pb.prices(hass, coord, HOURS[0])
    assert dp.step_mean(prices, HOURS[10], HOURS[11], complete=True) is None
    assert pb.published_prices(hass, coord) == []
    assert pb._live_entity_price(hass, coord, "entity") is None


async def test_price_fetch_cannot_return_replaced_entity_during_history_read(hass, monkeypatch):
    hass.states.async_set("sensor.old_tariff", "0.1")
    hass.states.async_set("sensor.new_tariff", "0.4")
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": "sensor.old_tariff"}}})

    async def history(*_):
        coord.energy_setup["lines"]["import_price"] = {"entity": "sensor.new_tariff"}
        return [(HOURS[0], .1)]

    monkeypatch.setattr(pb, "_points", history)
    monkeypatch.setattr(pb.time, "time", lambda: HOURS[9])
    assert await pb.prices(hass, coord, HOURS[0]) == ([], None)


async def test_disabled_export_rate_is_not_a_live_opportunity_cost(hass):
    reg = er.async_get(hass)
    item = reg.async_get_or_create("sensor", "template", "export")
    reg.async_update_entity(item.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(item.entity_id, ".12")
    c = SimpleNamespace(energy_setup={"lines": {"export_price": {"entity": item.entity_id}}})
    assert pb.export_price(hass, c) is None


def test_non_hour_dst_gap_ends_civil_house_lookahead():
    """Lord Howe has a half-hour DST jump; don't treat the 30m gap as no elapsed time."""
    from datetime import date
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Australia/Lord_Howe")
    day = date(2026, 10, 4)
    hours = dp.day_hours(day, tz)[-6:]
    end = dp.day_bounds(day, tz)[1]
    assert end - (hours[-1] + H) == H / 2
    args = dict(hours=hours, now=hours[0], price=[{"v": .25}] * 6,
                t_out=[{"v": 8.0}] * 6, fit={"published": True, "ua_w_k": 180., "gains_w": 200.},
                cooldown={"published": True, "capacity_kwh_k": 8.}, room_c=20.5, target_c=20.5,
                supply_c=lambda _: 33., cop_at=lambda o: 5. if o > 5 else 2., hp_max_kw=3., max_heat_kw=None)
    base = dp.house_plan(**args)
    gap = dp.house_plan(**args, ahead=[(end + i * H, .25, -4.) for i in range(12)])
    assert gap == base


def test_delayed_advice_does_not_compress_a_gap_in_the_horizon():
    from custom_components.daikin_cycle_ml.engine import delayed_house_plan

    hours = [HOURS[9], HOURS[10], HOURS[12]]
    house = {"target_c": 20.5, "hp_max_kw": 3., "fit": {"ua_w_k": 180., "gains_w": 200.},
             "cooldown": {"capacity_kwh_k": 8.}}
    arr = {"room_c": 20.5, "observed_peak_kw": 5., "delay_h": 2., "pending_kw": (2., 2.)}
    # The existing delayed solver may return None for an unprofitable plan;
    # a gap must not even be handed to its contiguous hourly dynamics.
    old = delayed_house_plan.plan
    called = []
    def capture(**kw):
        called.append(kw)
        return old(**kw)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(delayed_house_plan, "plan", capture)
        dp.delayed_advice(now=hours[0], hours=hours, prices=[(hours[0], .25)],
                          forecast_window=lambda *_: 4., house=house, arrival=arr)
    assert not called


def test_heating_shift_explanation_excludes_hot_water_savings():
    from custom_components.daikin_cycle_ml.engine import price_shift
    from tests.test_643_price_shift import PLAN, T0

    plan = {**PLAN, "house": {"ok": True, "saving_cost": .15}, "saving_cost": 2.15}
    shift = price_shift.decide(plan, now=T0 + 2 * H, defrost=False, solar_want=False)
    assert shift["window"]["saving_cost"] == .15
    assert "0.15" in shift["window"]["text"] and "2.15" not in shift["window"]["text"]


def test_new_weather_response_retains_valid_neighbor_of_oversized_numeric_value():
    from custom_components.daikin_cycle_ml.engine import weather_forecast
    from tests.test_547_weather_forecast import ENT, _resp

    raw = _resp([4., 10**400, 6.])
    result = weather_forecast.parse(raw, ENT)
    assert [row["t"] for row in result] == [4., 6.]


@pytest.mark.parametrize("fleet", [False, True])
async def test_disabled_battery_soc_never_allocates_spare_solar(hass, monkeypatch, fleet):
    from custom_components.daikin_cycle_ml import solar_planner as sp

    reg = er.async_get(hass)
    item = reg.async_get_or_create("sensor", "template", "battery_soc")
    reg.async_update_entity(item.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(item.entity_id, "90", {"unit_of_measurement": "%"})
    now = hass.states.get(item.entity_id).last_reported.timestamp()
    line = {"soc": item.entity_id}
    if fleet:
        line.update(units=[{}], soc_aggregation="user")
    monkeypatch.setattr(sp, "_soc", AsyncMock(return_value={}))
    assert await sp._battery_observations(hass, line, now) == ({}, None)


@pytest.mark.parametrize("fleet", [False, True])
async def test_current_soc_is_read_after_history_wait(hass, monkeypatch, fleet):
    from custom_components.daikin_cycle_ml import solar_planner as sp

    entity = "sensor.battery_soc"
    hass.states.async_set(entity, "90", {"unit_of_measurement": "%"})
    now = hass.states.get(entity).last_reported.timestamp()
    line = {"soc": entity}
    if fleet:
        line.update(units=[{}], soc_aggregation="user")

    async def history(*_):
        hass.states.async_set(entity, "unavailable", {"unit_of_measurement": "%"})
        return {}

    monkeypatch.setattr(sp, "_soc", history)
    assert await sp._battery_observations(hass, line, now) == ({}, None)


async def test_weighted_bank_does_not_publish_stale_member_after_recorder_read(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import solar_planner as sp

    for entity in ("sensor.battery_a", "sensor.battery_b"):
        hass.states.async_set(entity, "80", {"unit_of_measurement": "%"})
    now = max(hass.states.get(entity).last_reported.timestamp() for entity in ("sensor.battery_a", "sensor.battery_b"))
    line = {"units": [{"soc": f"sensor.battery_{name}", "capacity_kwh": 5.} for name in ("a", "b")],
            "capacity_kwh": 10., "soc_aggregation": "capacity_weighted"}

    async def history(*_):
        hass.states.async_set("sensor.battery_b", "unknown", {"unit_of_measurement": "%"})
        return {}

    monkeypatch.setattr(sp, "_soc", history)
    assert await sp._battery_observations(hass, line, now) == ({}, None)


async def test_single_battery_disabled_during_history_read(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import solar_planner as sp

    registry = er.async_get(hass)
    item = registry.async_get_or_create("sensor", "template", "battery_soc")
    eid = item.entity_id
    hass.states.async_set(eid, "80")

    async def history(*_):
        registry.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
        return {HOURS[0]: 80.}

    monkeypatch.setattr(sp, "_soc", history)
    assert await sp._battery_observations(hass, {"soc": eid}, HOURS[9]) == ({}, None)


async def test_planner_refresh_withholds_disabled_tariff_and_price_shift(hass, monkeypatch):
    from tests.test_639_savings import _with_history
    from tests.test_652_plan_builder import NOON, PRICE, _wire

    await hass.config.async_set_time_zone("Europe/Brussels")
    coordinator = await _with_history(hass)
    await _wire(hass, coordinator, NOON, monkeypatch)
    registry = er.async_get(hass)
    registry.async_update_entity(PRICE, disabled_by=er.RegistryEntryDisabler.USER)
    plan = await pb.async_refresh(hass, coordinator, now=NOON)
    for view in (plan, plan["rolling"], plan["outlook"]):
        assert all(row["v"] is None for row in view["price"])
        assert not any(action["kind"] in ("preheat", "coast") for action in view.get("actions", ()))
