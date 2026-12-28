"""#1849: three Planner texts say what the data says: the day of a cost, the used connections and the compared kWh."""
from __future__ import annotations

import copy

import pytest

from custom_components.daikin_cycle_ml.native_profiles import HOT, ROOM
from tests.test_1474_browser import CONTROL
from tests.test_1828_simple_planner import BROWSER, FILES, _case, _run, card
from tests.test_efficiency_native_card import _playwright

COST, SAVED = "sensor.daikin_cycle_ml_heat_cost_total", "sensor.daikin_cycle_ml_savings"
MONTH = {"key": "2026-12", "days": 21, "status": "no_difference", "shown": False, "saved_kwh": -8.9}


def _flat_price() -> dict:
    """An installation with one price all day: a cost, no usual hours to compare with."""
    fixture = _case()
    fixture["config"] = {"currency": "EUR", "time_zone": "UTC"}
    period = {"key": "2026-12", "days": 15, "days_partial": 0, "kwh": 215.4, "cost": 54.85, "price_paid": 0.2547, "days_saved": 0,
              "normal_cost": None, "saved": None, "currency": "EUR", "days_unpriced_currency": 0}
    day = {"day": "2026-12-25", "kwh": 8.4, "cost": 2.14, "price_paid": 0.2547, "reason": "flat_price", "currency": "EUR"}
    fixture["states"][COST] = {"entity_id": COST, "state": "unknown", "attributes": {"unit_of_measurement": "EUR", "tariff": {
        "currency": "EUR", "currency_status": "confirmed", "yesterday": day, "periods": {"month": period, "year": {**period, "key": "2026"}}}}}
    fixture["states"][SAVED] = {"entity_id": SAVED, "state": "unknown", "attributes": {
        "baseline": {"freeze_day": "2026-12-05"}, "periods": {"month": MONTH, "since_freeze": MONTH}}}
    like = fixture["entities"][CONTROL]
    for key, entity in (("heat_cost_total", COST), ("savings", SAVED)):
        fixture["entities"][entity] = {**like, "entity_id": entity, "translation_key": key}
    fixture["states"][CONTROL]["attributes"]["native_control"].update(
        function_backends={ROOM: "onecta", HOT: "onecta"}, function_connections={ROOM: ["p1p2", "onecta"], "learning_phase_guard": ["ha"]})
    return fixture


def _texts(fixture: dict) -> dict[str, str]:
    script = BROWSER.replace('if (m.action !== "pause_function") return {};',
        'if (m.service === "get_card_setup") return { response: { entry_id: m.service_data.entry_id, fields: [], checks: [], rules: {} } };\n'
        '      if (m.action !== "pause_function") return {};')
    assert script != BROWSER
    out = _run(script, {"files": [*FILES, str(card.FRONT / "dcm-native-commission.js")], "fixture": fixture, "langs": ["nl", "en"],
                        "tabs": ["plan", "savings", "settings"]})
    assert out["errors"] == []
    return {name: got["text"] for name, got in out["tabs"].items()}


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_texts_follow_the_data():
    fixture = _flat_price()
    got = _texts(fixture)
    assert "25 december: € 2,14" in got["nl.plan"].replace("\xa0", " ") and "Gisteren €" not in got["nl.plan"].replace("\xa0", " ")
    assert "2 verbonden" in got["nl.settings"] and "Alleen metingen" not in got["nl.settings"]
    # #1885: the estimate is always shown, with the amount at the price paid (8.9 × 0.2547)
    assert "Ongeveer 8,9 kWh meer stroom · € 2,27" in got["nl.savings"].replace("\xa0", " ") and "Vergeleken dagen: 21" in got["nl.savings"]
    assert "kan nog schuiven" in got["nl.savings"]
    assert "Geen vergelijkbare dagen" not in got["nl.savings"]

    # a proven difference is named, more or less; a rejected figure is not
    clear = copy.deepcopy(fixture)
    clear["states"][SAVED]["attributes"]["periods"]["month"] = {**MONTH, "status": "measured", "shown": True, "saved_kwh": 31.6}
    clear["states"][CONTROL]["attributes"]["native_control"].update(function_backends={}, function_connections={})
    got = _texts(clear)
    assert "About 31.6 kWh less electricity" in got["en.savings"] and "can shift" not in got["en.savings"]
    assert "Readings only" in got["en.settings"]

    more = copy.deepcopy(clear)
    more["states"][SAVED]["attributes"]["periods"]["month"]["saved_kwh"] = -31.6
    assert "About 31.6 kWh more electricity" in _texts(more)["en.savings"]
    # #1855: the electricity of the whole period, and the days the cost covers
    part = copy.deepcopy(fixture)
    part["states"][COST]["attributes"]["tariff"]["periods"]["month"].update(kwh_all=408.9, days_all=25)
    said = _texts(part)["nl.savings"].replace("\xa0", " ")
    assert "409 kWh" in said and "Kosten bekend voor 15 van 25 dagen: € 55 (215 kWh)" in said
    part["states"][COST]["attributes"]["tariff"]["periods"]["month"].update(kwh_all=215.4, days_all=15)
    assert "Kosten bekend" not in _texts(part)["nl.savings"]
    none = copy.deepcopy(fixture)
    none["states"][SAVED]["attributes"]["periods"] = {}
    assert "No comparable days available" in _texts(none)["en.savings"]
