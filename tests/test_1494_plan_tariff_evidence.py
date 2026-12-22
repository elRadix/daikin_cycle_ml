"""Explicit live quote evidence cannot relabel a Recorder tariff."""
from __future__ import annotations

import datetime as dt

from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


def stamp(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.UTC).isoformat()


def row(ts: float, rate: float, **extra) -> dict:
    return {"start": stamp(ts), "end": stamp(ts + 3600), "value": rate, **extra}


async def test_live_provider_declared_provenance(hass: HomeAssistant) -> None:
    entity = er.async_get(hass).async_get_or_create("sensor", "nordpool", "currency_proof")
    eid = entity.entity_id
    source = {"kind": "entity", "entity": eid}
    rates = [row(0, .25), row(3600, 0), row(7200, -.2)]
    hass.states.async_set(eid, "0.25", {"unit_of_measurement": "EUR/kWh", "raw_today": rates})
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    pr = [(0., .25), (3600., 0.), (7200., -.2), (10800., None)]
    view = {"price": [{"ts": t, "v": v} for t, v in pr if v is not None]}
    got = pe.evidence(quote, source, "EUR", pr, view, 3600)
    assert got["verified_price_ts"] == [3600, 7200]
    assert got["cost_status"] == "confirmed"
    assert pe.evidence(quote, source, "GBP", pr, view, 3600)["status"] == "currency_mismatch"
    assert pe.evidence(quote, source, "EUR", pr, view, 3600, "unconfirmed")["cost_status"] == "unconfirmed"
    assert pe.evidence(quote, {**source, "formula": {"a": 1, "b": .1}}, "EUR", pr, view, 3600)["status"] == "unconfirmed"

    # Equal full-slot mean is not proof if the actual subinterval prices differ.
    mismatched = [(0., .25), (3600., .1), (5400., -.1), (7200., -.2), (10800., None)]
    got = pe.evidence(quote, source, "EUR", mismatched, view, 3600)
    assert got["verified_price_ts"] == [7200] and got["cost_status"] == "unconfirmed"

    # Different physical denomination; genuine new quote permits display.
    hass.states.async_set(eid, "0.25", {"unit_of_measurement": "GBP/kWh", "raw_today": rates})
    assert not pe.unchanged(hass, quote)
    updated = pe.snapshot(hass, eid)
    assert updated is not None
    assert pe.evidence(updated, source, "GBP", pr, view, 3600)["verified_price_ts"] == [3600, 7200]

    for bad in ([row(3600, 0, currency="EUR"), row(7200, -.2)],
                [{"start": stamp(3600), "value": 0}, row(7200, -.2)],
                [row(3600, 0), row(5400, -.1), row(7200, -.2)]):
        hass.states.async_set(eid, "0", {"unit_of_measurement": "GBP/kWh", "raw_today": bad})
        quote = pe.snapshot(hass, eid)
        if bad[0].get("currency"):
            assert quote is None
            continue
        assert quote is not None
        got = pe.evidence(quote, source, "GBP", pr, view, 3600)
        assert 3600 not in got["verified_price_ts"] and got["cost_status"] == "unconfirmed"


async def test_scalar_and_generated_cost_entity(hass: HomeAssistant) -> None:
    entity = er.async_get(hass).async_get_or_create("sensor", "mqtt", "currency_scalar")
    eid = entity.entity_id
    hass.states.async_set(eid, "0", {"unit_of_measurement": "EUR/kWh"})
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    result = pe.evidence(quote, {"kind": "entity", "entity": eid}, "EUR",
                         [(3600., 0.)], {"price_now": 0, "price": [{"ts": 3600, "v": 0}]}, 3600)
    assert result["current_status"] == "confirmed"
    assert result["verified_price_ts"] == [] and result["cost_status"] == "unconfirmed"
    for unit in ["EUR", "ct/kWh", "energy", None]:
        hass.states.async_set(eid, "0", {"unit_of_measurement": unit})
        assert pe.snapshot(hass, eid) is None
    generated = er.async_get(hass).async_get_or_create("sensor", "energy", "generated_currency_cost")
    hass.states.async_set(generated.entity_id, "0.25", {"unit_of_measurement": "EUR/kWh"})
    assert pe.snapshot(hass, generated.entity_id) is None
