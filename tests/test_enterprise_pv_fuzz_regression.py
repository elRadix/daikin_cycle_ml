"""Reject malformed PV arithmetic at the provider and persisted-cache boundaries."""
import json
import math
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from custom_components.daikin_cycle_ml.engine.day_plan import day_hours
from homeassistant.components.energy import websocket_api


@pytest.mark.parametrize("route", ["live_huge_int", "stored_huge_int", "within_hour_sum", "multiple_arrays_sum"])
async def test_malformed_pv_value_does_not_break_planner_or_advertise_nonfinite(hass, monkeypatch, route):
    entries = ["first", "second"] if route == "multiple_arrays_sum" else ["first"]
    for eid in entries:
        MockConfigEntry(domain="pv", entry_id=eid).add_to_hass(hass)
    hours = day_hours(date(2026, 12, 15), UTC)
    h0, h1 = hours[:2]

    def iso(ts):
        return datetime.fromtimestamp(ts, UTC).isoformat()

    raw = {"first": {iso(h0): 100}}
    previous = None
    if route == "live_huge_int":
        raw["first"][iso(h1)] = 10**400
    if route == "stored_huge_int":
        previous = {"first": {
            "source": ["pv", hass.config_entries.async_get_entry("first").modified_at.isoformat()],
            "version": pv.CACHE_VERSION, "rows": [[h1, 10**400, h0]],
        }}
    if route == "within_hour_sum":
        raw["first"].update({iso(h0 + 1800): 100, iso(h1): 1e308, iso(h1 + 1800): 1e308})
    if route == "multiple_arrays_sum":
        raw["first"][iso(h1)] = 1e308
        raw["second"] = {iso(h0): 50, iso(h1): 1e308}

    async def forecast(_hass, eid):
        return json.loads(json.dumps({"wh_hours": raw[eid]}, allow_nan=False))

    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": forecast}))
    co = SimpleNamespace(
        db=SimpleNamespace(
            async_get_model_state=AsyncMock(return_value=json.loads(json.dumps(previous, allow_nan=False))),
            async_set_model_state=AsyncMock(),
        ),
        energy_setup={"lines": {"solar": {"forecast_entries": entries}}},
    )
    got = await pv.async_read(hass, co, hours, h0, outlook_hours=hours)
    expected = {h0: 200 if route == "within_hour_sum" else 150 if route == "multiple_arrays_sum" else 100}
    assert got.watt_hours == expected
    assert got.status["status"] == "partial"
    assert all(math.isfinite(v) for v in got.watt_hours.values())
    assert got.outlook == expected
    assert (await pv.async_live_grids(hass, entries, {}, local_hours=hours)) == (expected, expected)
