"""Additional adverse paths and identity checks for quote denomination."""
from __future__ import annotations

import datetime as dt

from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er


def _source(platform="nordpool", attrs=None, state="0.2"):
    attrs = {"unit_of_measurement": "EUR/kWh", **(attrs or {})}
    return pe.QuoteSource("sensor.test", "id-test", platform, State("sensor.test", state, attrs), "EUR")


def _ts(ts):
    return dt.datetime.fromtimestamp(ts, dt.UTC).isoformat()


def test_declared_invalid_and_scaled_quotes():
    assert pe._number(True) is None
    assert pe._number("bogus") is None
    assert pe._number(float("nan")) is None
    assert pe._timestamp("invalid") is None
    assert pe._timestamp(dt.datetime(2025, 1, 1)) is None
    assert pe._timestamp(dt.datetime(2025, 1, 1, tzinfo=dt.UTC)) is not None
    assert pe.declared(_source("zonneplan_one"), {}) == set()
    assert pe.declared(_source(attrs={"raw_today": [None]}), {}) == set()
    for attrs in ({"unit_of_measurement": "GBP/kWh"}, {"unit": "ct/kWh"},
                  {"end": _ts(180)}, {"value": True}, {"value": "NaN"}):
        row = {"start": _ts(0), "end": _ts(3600), "value": .2, **attrs}
        assert pe.declared(_source(attrs={"raw_today": [row]}), {}) == set()
    scalar = _source("mqtt", {"start": _ts(0), "end": _ts(3600)}, "0.2")
    assert pe.declared(scalar, {}) == {(0., 3600., .2)}
    assert pe.declared(scalar, {"formula": {"a": 2, "b": 0}}) == {(0., 3600., .4)}
    assert pe.declared(scalar, {"formula": {"a": float("inf"), "b": 0}}) == set()
    assert not pe._matches([(0., None)], {(0., 3600., .2)}, 0, 3600)


def test_partial_or_mismatched_view_numbers():
    state = _source("mqtt", {"start": _ts(0), "end": _ts(3600)}, "0.2")
    rate = {}
    view = {"price_now": .1, "price": [None, {"ts": None, "v": .2}, {"ts": 0, "v": None},
                                      {"ts": 0, "v": .25}]}
    got = pe.evidence(state, rate, "EUR", [(0., .2)], view, 1)
    assert got["verified_price_ts"] == []
    assert got["cost_status"] == got["current_status"] == "unconfirmed"
    got = pe.evidence(state, rate, "EUR", [], {"price": [{"ts": 0, "v": .2}]}, 1)
    assert got["verified_price_ts"] == [] and got["cost_status"] == "unconfirmed"
    got = pe.evidence(_source("mqtt", state="unknown"), rate, "EUR", [], {"price_now": .2}, 1)
    assert got["current_status"] == "unconfirmed"


async def test_live_quote_registry_identity(hass: HomeAssistant) -> None:
    assert pe.snapshot(hass, None) is None
    assert pe.snapshot(hass, "sensor.missing") is None
    hass.states.async_set("sensor.no_registry", "0.2", {"unit_of_measurement": "EUR/kWh"})
    assert pe.snapshot(hass, "sensor.no_registry") is None
    reg = er.async_get(hass)
    ent = reg.async_get_or_create("sensor", "mqtt", "identity")
    eid = ent.entity_id
    hass.states.async_set(eid, "unavailable", {"unit_of_measurement": "EUR/kWh"})
    assert pe.snapshot(hass, eid) is None
    hass.states.async_set(eid, "0.2", {"unit_of_measurement": "€/kWh"})
    proof = pe.snapshot(hass, eid)
    assert proof is not None and proof.currency == "EUR" and pe.unchanged(hass, proof)
    reg.async_update_entity(eid, disabled_by=er.RegistryEntryDisabler.USER)
    assert not pe.unchanged(hass, proof)
    assert pe.snapshot(hass, eid) is None


def test_live_conflicting_nested_denomination_blocks_even_current_price():
    good = {"start": _ts(0), "end": _ts(3600), "value": .2}
    view = {"price_now": .2, "price": [{"ts": 0, "v": .2}]}
    for bad in ({"currency":"GBP"}, {"unit":"GBP/kWh"}, {"unit_of_measurement":"ct/kWh"}):
        source = _source(attrs={"raw_today":[good, {**good, **bad}]})
        assert pe.declared(source, {}) == set()
        proof = pe.evidence(source, {}, "EUR", [(0., .2)], view, 1)
        assert proof["status"] == proof["current_status"] == proof["cost_status"] == "unconfirmed"
        assert proof["verified_price_ts"] == []
    good_source = _source(attrs={"raw_today":[{**good, "unit":"€/kWh"}]})
    assert pe.evidence(good_source, {}, "EUR", [(0., .2)], view, 1)["current_status"] == "confirmed"
    scalar = _source("mqtt", {"start": _ts(0), "end": _ts(3600), "currency":"GBP"})
    assert pe.evidence(scalar, {}, "EUR", [(0., .2)], view, 1)["current_status"] == "unconfirmed"
