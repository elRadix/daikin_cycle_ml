"""Diagnostic privacy and normalized meter evidence on the actual HA paths."""
from __future__ import annotations

import json

import pytest

from custom_components.daikin_cycle_ml.const import COP_SAMPLE_INTERVAL_S
from custom_components.daikin_cycle_ml.coordinator import (
    DaikinCycleMLCoordinator,
    _cop_meter_report,
)
from custom_components.daikin_cycle_ml.diagnostics import (
    _redact_strings_recursive,
    _source_full,
    async_get_config_entry_diagnostics,
)
from tests.test_1222_cop_provenance import _coord
from tests.test_588_card_setup import SRC, _setup, real_reload  # noqa: F401


@pytest.mark.parametrize(("url", "expected"), [
    ("https://synthetic-user:synthetic-pass@example.test/firmware",
     "https://**REDACTED**@example.test/firmware"),
    ("https://synthetic-token@example.test/firmware",
     "https://**REDACTED**@example.test/firmware"),
    ("https://:synthetic-pass@example.test/firmware",
     "https://**REDACTED**@example.test/firmware"),
    ("HTTPS://synthetic-user:synthetic-pass@example.test/firmware",
     "HTTPS://**REDACTED**@example.test/firmware"),
    ("https://example.test/firmware?api_key=synthetic-secret",
     "https://example.test/firmware?api_key=**REDACTED**"),
    ("https://example.test/firmware@2.0?version=1",
     "https://example.test/firmware@2.0?version=1"),
])
async def test_diagnostic_privacy_preserves_public_url_parts(hass, url, expected):
    entry = await _setup(hass)
    try:
        attrs = dict(hass.states.get(SRC).attributes)
        attrs["Firmware URL"] = url
        hass.states.async_set(SRC, "Online", attrs)
        envelope = _source_full(hass, entry.runtime_data)
        assert envelope["attributes_full"]["Firmware URL"] == expected
        exported = await async_get_config_entry_diagnostics(hass, entry)
        assert exported["source"]["attributes_full"]["Firmware URL"] == expected
        assert hass.states.get(SRC).attributes["Firmware URL"] == url
        assert _redact_strings_recursive({"nested": [url]}) == {"nested": [expected]}
        if "**REDACTED**" in expected:
            assert all(value not in json.dumps(exported, default=str) for value in
                       ("synthetic-user", "synthetic-pass", "synthetic-token", "synthetic-secret"))
    finally:
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()


METER = "sensor.unit_meter"


@pytest.mark.parametrize(("value", "unit", "offset", "watts", "verified"), [
    ("850", "W", 0, 850., True),
    ("0.85", "kW", 0, 850., True),
    ("850000", "mW", 0, 850., True),
    ("0.00085", "MW", 0, 850., True),
    ("850", None, 0, 850., False),
    ("850", "W", 3600, 850., False),
    ("850", "mW", 3600, .85, False),
    ("850", "W", -1, 850., False),
    ("850", "kWh", 0, None, False),
    ("unavailable", "W", 0, None, False),
])
async def test_power_meter_receipts_match_physical_units(hass, value, unit, offset, watts, verified):
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "power_sensor_entity": METER})
    try:
        c = entry.runtime_data
        assert c.power_sensor == METER
        attributes = {"unit_of_measurement": unit} if unit else {}
        if unit == "kWh":
            attributes["device_class"] = "energy"
        elif unit:
            attributes["device_class"] = "power"
        hass.states.async_set(METER, value, attributes)
        state = hass.states.get(METER)
        ts = state.last_reported.timestamp()
        actual = c._power_from_meter()
        if watts is None:
            assert actual is None
        else:
            assert actual == pytest.approx(watts)
        assert c._fresh_energy_meter(ts + offset, actual, state) == verified
        assert _cop_meter_report(c, ts + offset, actual) == ((METER, ts) if verified else None)
        if verified:
            assert not c._fresh_energy_meter(ts, actual + 1, state)
            assert _cop_meter_report(c, ts, actual + 1) is None
    finally:
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()


@pytest.mark.parametrize(("value", "unit", "repeated", "expected"), [
    ("850", "W", False, "similar_endpoints"),
    ("0.85", "kW", False, "similar_endpoints"),
    ("850000", "mW", False, "similar_endpoints"),
    ("0.00085", "MW", False, "similar_endpoints"),
    ("850", "W", True, "unknown"),
    ("850000", "mW", True, "unknown"),
])
async def test_unit_equivalent_cop_samples_keep_independent_receipt(hass, freezer, value, unit, repeated, expected):
    c = _coord([850., 850.])
    c.hass = hass
    c.power_sensor = METER

    def publish():
        hass.states.async_set(METER, value, {"unit_of_measurement": unit, "device_class": "power"})
        return hass.states.get(METER).last_reported.timestamp()

    t0 = publish()
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=t0)
    freezer.tick(COP_SAMPLE_INTERVAL_S)
    t1 = t0 + COP_SAMPLE_INTERVAL_S if repeated else publish()
    assert t1 - t0 == pytest.approx(COP_SAMPLE_INTERVAL_S)
    await DaikinCycleMLCoordinator._maybe_collect_cop_sample(c, now=t1)
    rows = [call.args[0] for call in c.db.async_insert_cop_sample.await_args_list]
    assert len(rows) == 2
    assert [(r["power_basis"], r["power_stability"]) for r in rows] == [("meter", "unknown"), ("meter", expected)]
