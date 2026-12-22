"""Prove a ledger denomination follows the recorded quote, not the setup-time HA currency."""
from __future__ import annotations

import datetime as dt

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from custom_components.daikin_cycle_ml import sensor
from homeassistant.helpers import entity_registry as er
from tests.test_1489_avoided_cost_retry import _audited_history, _event, _registered_price
from tests.test_574_blueprint_support import _setup


async def test_entry_setup_unit_can_relabel_raw_carried_snapshot(hass):
    entry = await _setup(hass)
    c = entry.runtime_data
    old = {"periods": {"month": {"cost": 12, "days": 2}}}
    c.price_cost = old

    async def create(currency):
        hass.config.currency = currency
        entities = []
        await sensor.async_setup_entry(hass, entry, entities.extend)
        state = next(e for e in entities if getattr(e, "_key", None) == "heat_cost_total")
        return state

    first = await create("EUR")
    second = await create("GBP")
    assert first.native_unit_of_measurement == "EUR"
    assert second.native_unit_of_measurement == "GBP"
    # Two real platform setups, carrying the same payload. Unit alone is not proof.
    definition = next(s for s in sensor.SENSOR_DEFS if s["key"] == "heat_cost_total")
    assert definition["attr_fn"](None, c)["tariff"] is old
    assert "currency" not in old


async def test_explicit_new_source_quotes_do_not_inherit_ha_currency(hass, monkeypatch):
    day = "2026-12-01"
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp()
    ent = _registered_price(hass)
    src = {"kind": "entity", "entity": ent.entity_id}
    rates = {start+i*3600: -.2 for i in range(24)}
    hass.config.currency = "GBP"
    events = [_event(ts, price, "EUR/kWh") for ts, price in rates.items()]
    _audited_history(hass, monkeypatch, events)
    # Changing HA currency cannot certify the previously recorded EUR quote.
    assert await pct._verified_day_currencies(hass, src, [day], dt.UTC, rates) == {}
    hass.states.async_set(ent.entity_id, "-0.2", {"unit_of_measurement": "GBP/kWh"})
    events[:] = [_event(ts, price, "GBP/kWh") for ts, price in rates.items()]
    assert await pct._verified_day_currencies(hass, src, [day], dt.UTC, rates) == {day: "GBP"}
    # Even a misleading per-kWh unit from HA's generated cost entity cannot
    # supply independent tariff denomination.
    generated = er.async_get(hass).async_get_or_create("sensor", "energy", "generated_cost")
    object.__setattr__(generated, "modified_at", dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
    hass.states.async_set(generated.entity_id, "0.2", {"unit_of_measurement": "GBP/kWh"})
    assert es._avoidance_scope(hass, {"kind": "entity", "entity": generated.entity_id}, day, dt.UTC) is None
