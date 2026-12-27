"""Reproduce Planner source faults found in the December 27 audit."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import (
    control_ledger,
    plan_builder,
    plan_input_watch,
    solar_planner,
)
from custom_components.daikin_cycle_ml.engine import energy_detect
from homeassistant.helpers import entity_registry as er


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
async def test_nonfinite_export_price_never_reaches_plan(hass, value):
    coordinator = SimpleNamespace(energy_setup={"lines": {"export_price": {"entity": "sensor.export"}}})
    hass.states.async_set("sensor.export", value, {"unit_of_measurement": "EUR/kWh"})
    assert plan_builder.export_price(hass, coordinator) is None


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan"), True, 10**400])
async def test_malformed_fixed_tariffs_do_not_seed_plan(hass, value):
    coordinator = SimpleNamespace(energy_setup={"lines": {"import_price": {"number": value},
                                                          "export_price": {"number": value}}})
    assert control_ledger.price_source(coordinator) is None
    assert await plan_builder.prices(hass, coordinator, 0) == ([], None)
    assert plan_builder.export_price(hass, coordinator) is None


def test_valid_fixed_tariffs_still_accept_zero_and_negative():
    for value in (0, -0.1, 0.25):
        assert control_ledger.fixed_number(value) == value
    assert control_ledger.fixed_number("0.12") is None


async def test_invalid_historical_soc_cannot_train_battery_capacity(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import coordinator

    rows = [{"start": i * 3600, "mean": value} for i, value in enumerate(
        [0, -1, 100.1, float("inf"), float("nan"), True, 50, 100])]
    monkeypatch.setattr(coordinator, "_room_statistics", AsyncMock(return_value=rows))
    assert await solar_planner._soc(hass, "sensor.battery_soc") == {0: 0.0, 21600: 50.0, 25200: 100.0}


async def test_export_tariff_change_triggers_plan_update(hass, monkeypatch):
    monkeypatch.setattr(plan_input_watch, "COOLDOWN_S", .01)
    coordinator = SimpleNamespace(energy_setup={"lines": {"export_price": {"entity": "sensor.feed_in"}}})
    refresh = AsyncMock()
    watch = plan_input_watch.async_watch_inputs(hass, coordinator, refresh)
    try:
        hass.states.async_set("sensor.feed_in", "0.12")
        await asyncio.sleep(.04)
        await hass.async_block_till_done()
        refresh.assert_awaited_once()
        hass.states.async_set("sensor.feed_in", "0.12", {"forecast": [0.09]})
        await asyncio.sleep(.04)
        await hass.async_block_till_done()
        assert refresh.await_count == 2
    finally:
        watch.async_stop()
    registry = er.async_get(hass)
    for platform, disabled in (("mqtt", er.RegistryEntryDisabler.USER), ("daikin_cycle_ml", None)):
        entry = registry.async_get_or_create("sensor", platform, "export", disabled_by=disabled)
        coordinator.energy_setup["lines"]["export_price"]["entity"] = entry.entity_id
        assert not plan_input_watch._tracked_entities(hass, coordinator)
    coordinator.energy_setup["lines"]["export_price"] = {"number": 0.1}
    assert not plan_input_watch._tracked_entities(hass, coordinator)


@pytest.mark.parametrize("value", [True, float("inf"), float("nan"), 10**400])
def test_energy_dashboard_invalid_rate_is_not_a_contract(value):
    prefs = {"energy_sources": [{"type": "grid", "flow_from": [{"stat_energy_from": "sensor.import",
                "number_energy_price": value}], "flow_to": [{"stat_energy_to": "sensor.export",
                "number_energy_price": value}]}]}
    lines = energy_detect.detect(prefs, [])["lines"]
    assert lines["import_price"]["status"] == "missing"
    assert lines["export_price"]["status"] == "missing"
