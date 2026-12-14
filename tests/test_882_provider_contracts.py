"""Public provider contracts, replayed against HA service/event boundaries.

Synthetic identities only. Two historical Octopus rates were supplied as a
redacted excerpt in BottlecapDave/HomeAssistant-OctopusEnergy discussion #619.
They are evidence about the shape of the rates, not modern account binding.
"""
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import tariff_preview
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

FALL_START = "2026-10-25T02:45:00+02:00"
FALL_REPEAT = "2026-10-25T02:00:00+01:00"
FALL_NEXT = "2026-10-25T02:15:00+01:00"


def _coordinator() -> SimpleNamespace:
    return SimpleNamespace(energy_setup={"lines": {"import_price": {"status": "missing"}}})


def _ts(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


@pytest.mark.parametrize("provider", ["energyzero", "zonneplan"])
async def test_dutch_provider_vat_and_fall_dst_with_real_service_boundary(
    hass: HomeAssistant, provider: str,
) -> None:
    """The repeated clock hour uses contiguous UTC slots, without markup."""
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain=provider)
    entry.add_to_hass(hass)
    expected_data: dict[str, Any] = {"config_entry": entry.entry_id, "interval": "quarter"}
    service = "get_electricity_prices"
    if provider == "energyzero":
        service = "get_energy_prices"
        expected_data.update(price_type="market", incl_vat=True)
    rows = [{"start": FALL_START, "end": FALL_REPEAT, "price": 0.28977},
            {"start": FALL_REPEAT, "end": FALL_NEXT, "price": -0.02453}]
    if provider == "energyzero":
        rows = [dict(row, timestamp=row["start"]) for row in rows]
    calls = []

    async def get_prices(call: ServiceCall) -> dict[str, Any]:
        calls.append(dict(call.data))
        return {"prices": rows}

    hass.services.async_register(provider, service, get_prices, supports_response=SupportsResponse.ONLY)
    preview = await tariff_preview.async_preview(hass, _coordinator(), _ts(FALL_START))
    assert len(calls) == 1
    assert {key: calls[0][key] for key in expected_data} == expected_data
    assert preview["basis"] == ("retail" if provider == "zonneplan" else "market")
    assert preview["rate"] == 0.28977
    assert preview["through"] == _ts(FALL_NEXT)
    assert preview["cheapest"] == {"start": _ts(FALL_REPEAT), "end": _ts(FALL_NEXT), "rate": -0.02453}


async def test_nord_pool_eur_area_response_and_missing_tomorrow(hass: HomeAssistant) -> None:
    """Belgian EUR/MWh quotes must not blend with adjacent market rows."""
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain="nordpool", data={"areas": ["BE", "FR"]})
    entry.add_to_hass(hass)
    start, end = "2026-12-14T11:00:00+00:00", "2026-12-14T11:15:00+00:00"
    calls = []

    async def get_prices(call: ServiceCall) -> dict[str, Any]:
        calls.append(dict(call.data))
        if call.data["date"] == "2026-12-15":
            raise HomeAssistantError("Tomorrow not published")
        return {"BE": [{"start": start, "end": end, "price": -25.5}],
                "FR": [{"start": start, "end": end, "price": 220}]}

    hass.services.async_register("nordpool", "get_prices_for_date", get_prices, supports_response=SupportsResponse.ONLY)
    preview = await tariff_preview.async_preview(hass, _coordinator(), _ts(start))
    assert preview["rate"] == -0.0255
    assert preview["through"] == _ts(end)
    assert "cheapest" not in preview
    expected = {"config_entry": entry.entry_id, "areas": ["BE"], "currency": "EUR"}
    assert sorted(calls, key=lambda x: x["date"]) == [
        dict(expected, date="2026-12-14"), dict(expected, date="2026-12-15"),
    ]


async def test_public_redacted_octopus_excerpt_is_already_in_pounds(hass: HomeAssistant) -> None:
    """Replay two published home-install rows; identity and state are synthetic."""
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    start, half, end = ("2023-12-10T00:00:00+00:00", "2023-12-10T00:30:00+00:00",
                        "2023-12-10T01:00:00+00:00")
    # https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy/discussions/619
    rows = [{"start": start, "end": half, "value_inc_vat": 0.091665, "is_capped": False},
            {"start": half, "end": end, "value_inc_vat": 0.11907, "is_capped": False}]
    base = "octopus_energy_electricity_test_meter_test_mpan"
    tariff = "E-1R-AGILE-23-12-06-A"
    entry = MockConfigEntry(domain="octopus_energy")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    meter = {"mpan": "test_mpan", "serial_number": "test_meter"}
    sensor = registry.async_get_or_create("sensor", "octopus_energy", base + "_current_rate",
                                          config_entry=entry, suggested_object_id=base + "_current_rate")
    hass.states.async_set(sensor.entity_id, "0.091665", {
        **meter, "tariff": tariff, "is_export": False, "start": start, "end": half,
        "unit_of_measurement": "GBP/kWh",
    })
    event = registry.async_get_or_create("event", "octopus_energy", base + "_current_day_rates",
                                         config_entry=entry, suggested_object_id=base + "_current_day_rates")
    hass.states.async_set(event.entity_id, start, {
        **meter, "tariff_code": tariff, "event_type": "octopus_energy_electricity_current_day_rates",
        "rates": rows,
    })
    preview = await tariff_preview.async_preview(hass, _coordinator(), _ts(start))
    assert preview["currency"] == "GBP" and preview["rate"] == 0.091665
    assert preview["cheapest"] == {"start": _ts(half), "end": _ts(end), "rate": 0.11907}
    assert (await tariff_preview.async_preview(hass, _coordinator(), _ts(end)))["status"] == "unavailable"


async def test_energyzero_explicit_interval_bounds_win_over_timestamp(hass: HomeAssistant) -> None:
    """A documented hourly response covers the full hour, including its last quarter."""
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    start, end = "2026-12-14T11:00:00+00:00", "2026-12-14T12:00:00+00:00"

    async def get_prices(_call: ServiceCall) -> dict[str, Any]:
        return {"prices": [{"timestamp": start, "start": start, "end": end, "price": 0.2175}]}

    hass.services.async_register("energyzero", "get_energy_prices", get_prices,
                                 supports_response=SupportsResponse.ONLY)
    preview = await tariff_preview.async_preview(hass, _coordinator(), _ts(end) - 1)
    assert preview["rate"] == 0.2175
    assert preview["expires"] == _ts(end)
