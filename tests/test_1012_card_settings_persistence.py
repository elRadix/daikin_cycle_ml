"""Exercise the actual HA Settings services for every card and two entries."""

from __future__ import annotations

import json

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from tests.test_588_card_setup import FIX, real_reload  # noqa: F401


async def _install(hass, name: str):
    src = f"sensor.altherma_{name}"
    hass.states.async_set(src, "Online", json.loads(FIX.read_text())["source"]["attributes"])
    entry = MockConfigEntry(domain=DOMAIN, title=name, data={"source_sensor": src, "model": "erga08evh7"},
                            options={"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _call(hass, operation, card, *, user, entry=None, settings=None):
    data = {"card": card}
    if entry is not None:
        data["entry_id"] = entry.entry_id
    if settings is not None:
        data["settings"] = settings
    return await hass.services.async_call(
        DOMAIN, f"{operation}_card_{'setup' if operation == 'get' else 'settings'}",
        data, blocking=True, return_response=True, context=Context(user_id=user.id),
    )


@pytest.mark.usefixtures("real_reload")
async def test_settings_reload_every_card_on_only_the_bound_entry(hass, hass_admin_user) -> None:
    a = await _install(hass, "unit_a")
    b = await _install(hass, "unit_b")
    hass.states.async_set("sensor.indoor_b", "20.5", {"unit_of_measurement": "°C"})
    fields = (
        ("daily_summary", "short_run_threshold_min", 26),
        ("efficiency", "comfort_max_c", 23.5),
        ("performance", "fallback_power_threshold_w", 230),
        ("reports", "degree_day_scheme", "nl18"),
        ("building", "indoor_temp_sensor", "sensor.indoor_b"),
        ("planner", "plan_preheat_k", 2),
    )
    coord_a = a.runtime_data
    before_a = dict(a.options)
    for card, field, value in fields:
        coord_b = b.runtime_data
        result = await _call(hass, "set", card, user=hass_admin_user, entry=b, settings={field: value})
        assert result == {"card": card, "changed": [field], "reload": True}
        await hass.async_block_till_done()
        assert b.runtime_data is not coord_b
        assert b.options[field] == b.runtime_data.options[field] == value
        shown = await _call(hass, "get", card, user=hass_admin_user, entry=b)
        assert shown["entry_id"] == b.entry_id
        assert next(row for row in shown["fields"] if row["key"] == field)["value"] == value
        assert a.runtime_data is coord_a and dict(a.options) == before_a

    # A shared sensor setting is correctly read by another card, but not another entry.
    for entry, expect in ((a, None), (b, "sensor.indoor_b")):
        setup = await _call(hass, "get", "planner", user=hass_admin_user, entry=entry)
        row = next(row for row in setup["fields"] if row["key"] == "indoor_temp_sensor")
        assert row["value"] == expect and row["set"] is (expect is not None)
    export = await async_get_config_entry_diagnostics(hass, b)
    assert export["entry"]["entry_id"] == b.entry_id
    assert export["entry"]["options"]["degree_day_scheme"] == "nl18"
    assert export["entry"]["options"]["plan_preheat_k"] == 2

    # Clearing a card override restores the default on reload.
    result = await _call(hass, "set", "building", user=hass_admin_user, entry=b,
                         settings={"indoor_temp_sensor": None})
    assert result["changed"] == ["indoor_temp_sensor"]
    await hass.async_block_till_done()
    assert "indoor_temp_sensor" not in b.options
    setup = await _call(hass, "get", "building", user=hass_admin_user, entry=b)
    assert next(row for row in setup["fields"] if row["key"] == "indoor_temp_sensor")["set"] is False
    assert a.runtime_data is coord_a
    assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)


async def test_settings_reject_unbound_and_invalid_before_mutation(hass, hass_admin_user, hass_read_only_user) -> None:
    a = await _install(hass, "unit_a")
    b = await _install(hass, "unit_b")
    foreign = MockConfigEntry(domain="other", title="not Daikin")
    foreign.add_to_hass(hass)
    foreign.runtime_data = b.runtime_data  # Emulate an unrelated entry with a runtime object.
    action = {"plan_preheat_k": 2}
    for operation in ("get", "set"):
        kwargs = {"settings": action} if operation == "set" else {}
        with pytest.raises(HomeAssistantError) as error:
            await _call(hass, operation, "planner", user=hass_admin_user, entry=foreign, **kwargs)
        assert error.value.translation_key == "unknown_entry"
        with pytest.raises(ServiceValidationError) as error:
            await _call(hass, operation, "planner", user=hass_admin_user, **kwargs)
        assert error.value.translation_key == "multiple_entries"

    with pytest.raises(Unauthorized):
        await _call(hass, "set", "planner", user=hass_read_only_user, entry=b, settings=action)
    for invalid in (
        {"plan_preheat_k": 2, "plan_coast_k": 3},
        {"plan_preheat_k": 2, "plan_coast_k": float("inf")},
        {"plan_preheat_k": 2, "outdoor_sensor_entity": "sensor.not_present"},
        {"plan_preheat_k": 2, "degree_day_scheme": "nl18"},
    ):
        with pytest.raises(ServiceValidationError):
            await _call(hass, "set", "planner", user=hass_admin_user, entry=b, settings=invalid)
        assert dict(a.options) == dict(b.options) == {"compressor_rps_threshold": 3}

    # HA Configure permits in-range manually entered decimals regardless of the
    # advertised slider step; saving another card field must not round them.
    hass.config_entries.async_update_entry(b, options={**b.options, "price_factor": 1.23456})
    saved = await _call(hass, "set", "planner", user=hass_admin_user, entry=b,
                        settings={"capacity_limit_kw": 8.3})
    assert saved["changed"] == ["capacity_limit_kw"] and b.options["price_factor"] == 1.23456
    assert a.options == {"compressor_rps_threshold": 3}
    assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)
