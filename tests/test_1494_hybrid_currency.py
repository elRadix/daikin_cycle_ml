"""Hybrid source comparison never assigns money a display currency by inference."""
from __future__ import annotations

from types import SimpleNamespace

from custom_components.daikin_cycle_ml import hybrid_cost_tracker as ht
from custom_components.daikin_cycle_ml.engine import hybrid_cost as hc
from homeassistant.helpers import entity_registry as er


def test_hybrid_explicit_live_rate_proof(hass):
    hass.config.currency = "EUR"
    reg = er.async_get(hass)
    ent = reg.async_get_or_create("sensor", "test", "gas_quote")
    c = SimpleNamespace(hass=hass)
    quote = {"kind": "entity", "entity": ent.entity_id, "formula": {"a": 1.0, "b": 0}}
    hass.states.async_set(ent.entity_id, ".1", {"unit_of_measurement": "EUR/kWh"})
    assert ht._source_currency(hass, c, quote, gas=True) == "EUR"
    hass.config.currency = "GBP"
    assert ht._source_currency(hass, c, quote, gas=True) is None
    hass.states.async_set(ent.entity_id, ".1", {"unit_of_measurement": "GBP/kWh"})
    assert ht._source_currency(hass, c, quote, gas=True) == "GBP"
    assert ht._source_currency(hass, c, {"kind": "fixed", "number": .1}, gas=True) is None
    assert ht._source_currency(hass, c, {**quote, "formula": {"a": .1, "b": 0}}, gas=True) is None
    assert ht._source_currency(hass, c, {**quote, "formula": {"a": 1, "b": .2}}, gas=True) is None
    gen = reg.async_get_or_create("sensor", "energy", "generated_cost")
    hass.states.async_set(gen.entity_id, ".1", {"unit_of_measurement": "GBP/kWh"})
    assert ht._source_currency(hass, c, {"kind": "entity", "entity": gen.entity_id}, gas=True) is None


def test_public_hybrid_guard_never_changes_raw_advice_or_history():
    raw = hc.day_item("2026-01-01", [{"src": "heat_pump", "heat": 1.0, "cost": .1, "alt": .2}],
                      eta=.9, eta_source="assumed")
    e, g = {**raw, "currency": "EUR"}, {**raw, "currency": "GBP"}
    per = ht._currency_period([raw, e, g], "GBP")
    assert per["days"] == 1 and per["days_unpriced_currency"] == 2
    assert ht._currency_period([raw, e, g], "USD")["days"] == 0
    c = SimpleNamespace(
        hass=SimpleNamespace(config=SimpleNamespace(currency="GBP")),
        hybrid_cost={"periods": {"month": hc.aggregate([raw, e, g])}, "published_periods": {"month": per}},
        hybrid_cost_now={"cheaper": "boiler", "currency": "GBP", "advice": {"currency": "EUR"}},
    )
    assert ht.published(c)["now"]["advice"] is None
    c.hass.config.currency = "EUR"
    assert ht.published(c)["now"] is None and ht.published(c)["periods"]["month"]["days_unpriced_currency"] == 3
    assert c.hybrid_cost_now["cheaper"] == "boiler" and c.hybrid_cost["periods"]["month"]["days"] == 3
