"""Only configured Planner provider events can advance a debounced refresh."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import plan_input_watch as watch
from custom_components.daikin_cycle_ml.tariff_preview import Feed
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

PRICE = "sensor.user_tariff"
NEXT_PRICE = "sensor.replacement_tariff"
OUTSIDE = "weather.home"


def _setup(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(watch, "COOLDOWN_S", .01)
    entry = MockConfigEntry(domain="forecast_solar")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    solar = registry.async_get_or_create(
        "sensor", "forecast_solar", "array_energy_production_today", config_entry=entry,
        suggested_object_id="roof_forecast", translation_key="energy_production_today",
    )
    unrelated = registry.async_get_or_create(
        "sensor", "forecast_solar", "array_temperature", config_entry=entry, suggested_object_id="roof_temperature",
    )
    disabled = registry.async_get_or_create(
        "sensor", "forecast_solar", "array_energy_production_tomorrow", config_entry=entry,
        suggested_object_id="roof_tomorrow", disabled_by=er.RegistryEntryDisabler.USER,
    )
    coordinator = SimpleNamespace(energy_setup={"lines": {
        "import_price": {"status": "selected", "entity": PRICE},
        "solar": {"forecast_entries": [entry.entry_id]},
    }})
    return coordinator, solar.entity_id, unrelated.entity_id, disabled.entity_id


async def _settle(hass: HomeAssistant) -> None:
    await asyncio.sleep(.04)
    await hass.async_block_till_done()


async def test_burst_coalesces_and_unrelated_sensors_do_not_trigger(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, solar, unrelated, disabled = _setup(hass, monkeypatch)
    refresh = AsyncMock()
    w = watch.async_watch_inputs(hass, coordinator, refresh)
    try:
        for eid in (OUTSIDE, unrelated, disabled, NEXT_PRICE, "sensor.daikin_cycle_ml_plan"):
            hass.states.async_set(eid, "online")
        await _settle(hass)
        refresh.assert_not_called()
        hass.states.async_set(PRICE, "0.30", {"forecast": [0.30, 0.20]})
        hass.states.async_set(PRICE, "0.30", {"forecast": [0.30, 0.28]})
        hass.states.async_set(solar, "1500")
        hass.states.async_set(solar, "1800")
        await _settle(hass)
        refresh.assert_awaited_once()
        hass.states.async_set(solar, "1800", force_update=True)
        await _settle(hass)
        refresh.assert_awaited_once()
        hass.states.async_remove(solar)
        await _settle(hass)
        assert refresh.await_count == 2
    finally:
        w.async_stop()


async def test_rebind_on_periodic_pull_and_stop_pending(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, _, _, _ = _setup(hass, monkeypatch)
    refresh = AsyncMock()
    w = watch.async_watch_inputs(hass, c, refresh)
    try:
        c.energy_setup["lines"] = {"import_price": {"status": "selected", "entity": NEXT_PRICE}}
        await w.async_refresh()
        hass.states.async_set(PRICE, "0.30")
        await _settle(hass)
        refresh.assert_awaited_once()
        hass.states.async_set(NEXT_PRICE, "0.22")
        await hass.async_block_till_done()  # Schedule but do not wait for the debounce.
    finally:
        w.async_stop()
    await _settle(hass)
    w.async_rebind()
    await w.async_refresh()
    refresh.assert_awaited_once()


async def test_no_overlap_and_inflight_refresh_cancelled_at_unload(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, _, _, _ = _setup(hass, monkeypatch)
    begun, cancelled = asyncio.Event(), asyncio.Event()

    async def slow() -> None:
        begun.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    callback = AsyncMock(side_effect=slow)
    w = watch.async_watch_inputs(hass, c, callback)
    hass.states.async_set(PRICE, ".24")
    await asyncio.wait_for(begun.wait(), 2)
    queued = asyncio.create_task(w.async_refresh())
    await asyncio.sleep(0)
    callback.assert_awaited_once()
    w.async_stop()
    await asyncio.wait_for(cancelled.wait(), 2)
    await asyncio.wait_for(queued, 2)
    callback.assert_awaited_once()


async def test_auto_event_hints_are_meter_bound_and_do_not_override_fixed(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    key = "octopus_energy_electricity_SERIAL_METER"
    quote = registry.async_get_or_create("sensor", "octopus_energy", key + "_current_rate",
                                         suggested_object_id="renamed_price")
    tomorrow = registry.async_get_or_create("event", "octopus_energy", key + "_next_day_rates",
                                            suggested_object_id="renamed_tomorrow")
    registry.async_get_or_create("event", "octopus_energy", key + "_current_day_rates",
                                 disabled_by=er.RegistryEntryDisabler.USER)
    registry.async_get_or_create("event", "octopus_energy", "another_meter_next_day_rates")
    c = SimpleNamespace(energy_setup={"lines": {"import_price": {"status": "missing"}}},
                        _auto_tariff_feed=Feed("octopus_energy", key + "_current_rate", "GB", True, ("METER", "SERIAL")))
    assert watch._tracked_entities(hass, c) == {quote.entity_id, tomorrow.entity_id}
    c.energy_setup["lines"]["import_price"] = {"status": "fixed", "number": 0.30}
    assert not watch._tracked_entities(hass, c)
    c.energy_setup["lines"]["import_price"] = {"status": "disabled"}
    assert not watch._tracked_entities(hass, c)
    c.energy_setup["lines"]["import_price"] = {"status": "missing"}
    c._auto_tariff_feed = Feed("nordpool", "entry", "BE", False)
    assert not watch._tracked_entities(hass, c)
    c._auto_tariff_feed = Feed("octopus_energy", "missing_current_rate", "GB", True, ("METER", "SERIAL"))
    assert not watch._tracked_entities(hass, c)  # validated feed's registry entries may have since disappeared
    output = registry.async_get_or_create("sensor", "daikin_cycle_ml", "planner")
    c.energy_setup["lines"]["import_price"] = {"status": "selected", "entity": output.entity_id}
    assert not watch._tracked_entities(hass, c)


async def test_removed_sources_detach_and_cleanup_is_idempotent(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, solar, _, _ = _setup(hass, monkeypatch)
    refresh = AsyncMock()
    w = watch.async_watch_inputs(hass, c, refresh)
    c.energy_setup["lines"] = {}
    w.async_rebind()
    hass.states.async_set(PRICE, "0.30")
    hass.states.async_set(solar, "900")
    await _settle(hass)
    refresh.assert_not_awaited()
    w.async_stop()
    w.async_stop()
