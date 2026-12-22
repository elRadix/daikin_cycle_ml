"""A confirmed fixed quote is not evidence for hours before confirmation."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from homeassistant.core import HomeAssistant
from tests.test_652_plan_builder import NOON, _wire, _with_history


def proof(currency="EUR", confirmed=3900.0):
    return {"status": "confirmed", "currency": currency, "unit": f"{currency}/kWh",
            "confirmed_ts": confirmed}


@pytest.mark.parametrize("rate", [0.25, 0.0, -0.07])
def test_fixed_slots_and_prospective_estimates(rate):
    now = 4000
    view = {"price_now": rate, "price": [{"ts": ts, "v": rate} for ts in (0, 3600, 7200, 10800)]}
    result = pe.fixed_evidence(proof(), "EUR", rate, view, now)
    assert result["verified_price_ts"] == [7200, 10800]
    assert result["cost_status"] == result["current_status"] == "confirmed"
    assert pe.fixed_evidence(proof(), "EUR", rate, view, now, "unconfirmed")["cost_status"] == "unconfirmed"
    assert pe.fixed_evidence(proof(), "EUR", rate, view, now, "confirmed")["cost_status"] == "confirmed"
    # The current hour becomes visible when confirmation predates its start.
    assert pe.fixed_evidence(proof(confirmed=3500), "EUR", rate, view, now)["verified_price_ts"] == [3600, 7200, 10800]
    assert pe.fixed_evidence(proof(), "GBP", rate, view, now)["status"] == "currency_mismatch"
    assert pe.fixed_evidence(proof("GBP"), "GBP", rate, view, now)["status"] == "confirmed"


def test_invalid_fixed_proof_and_partial_rows():
    view = {"price": [None, {"ts": None, "v": .25}, {"ts": 7200, "v": .2},
                      {"ts": 10800, "v": .25}]}
    for record in ({"status": "unconfirmed"}, {**proof(), "unit": "GBP/kWh"},
                   proof(confirmed=True), proof(confirmed="3900"), proof(confirmed=float("inf")),
                   proof(confirmed=0), proof(confirmed=4001)):
        got = pe.fixed_evidence(record, "EUR", .25, view, 4000)
        assert not got["verified_price_ts"] and got["cost_status"] == got["current_status"] == "unconfirmed"
    assert pe.fixed_evidence(proof(), "EUR", None, view, 4000)["status"] == "unconfirmed"
    got = pe.fixed_evidence(proof(), "EUR", .25, view, 4000)
    assert got["verified_price_ts"] == [10800] and got["current_status"] == "unconfirmed"


async def test_fixed_prospective_plan_in_ha(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    now = NOON + 600
    hours = await _wire(hass, c, now, monkeypatch)
    c.energy_setup["lines"]["import_price"] = {"number": .25, "price_evidence": proof(confirmed=now - 100)}
    c.energy_setup["lines"]["export_price"] = {"number": 0.05, "price_evidence": proof(confirmed=now - 100)}
    plan = await pb.async_refresh(hass, c, now=now)
    e = plan["price_evidence"]
    assert e["status"] == e["cost_status"] == e["current_status"] == "confirmed"
    assert e["verified_price_ts"] and all(ts >= now - 100 for ts in e["verified_price_ts"])
    assert hours[0] not in e["verified_price_ts"] and NOON not in e["verified_price_ts"]
    assert plan["rolling"]["price_now"] == .25
    assert plan["rolling"]["price_evidence"]["verified_price_ts"][0] == now
    assert plan["outlook"]["price_evidence"]["verified_price_ts"]
    hass.config.currency = "GBP"
    plan = await pb.async_refresh(hass, c, now=now)
    e = plan["price_evidence"]
    assert e["status"] == "currency_mismatch" and e["verified_price_ts"] == []
    assert e["cost_status"] == e["current_status"] == "unconfirmed"
