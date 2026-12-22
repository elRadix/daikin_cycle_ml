"""Use the production Planner renderer for tariff availability and setup."""
from __future__ import annotations

from typing import Any

from tests.test_652_planner_card import _node, _text

NOW = 1_797_246_000
BASE: dict[str, Any] = {
    "status": "available", "provider": "Octopus Agile", "market": "GB",
    "basis": "retail", "vat_basis": "included", "currency": "GBP",
    "rate": -0.035, "expires": NOW + 900, "through": NOW + 4500,
    "cheapest": {"start": NOW + 900, "end": NOW + 2700, "rate": -0.05},
}


def _case(feed: dict[str, Any], *, lang: str = "en", fixed: bool = False) -> dict[str, Any]:
    entity = "sensor.daikin_cycle_ml_plan"
    start = NOW - 1800
    attributes = {
        "start": start, "end": start + 86400, "hours": 24, "ts": NOW, "now": NOW,
        "price": [{"ts": start + i * 3600, "v": 0.25 if fixed else None} for i in range(24)],
        "price_kind": "fixed" if fixed else None, "actions": [], "tariff_preview": feed,
        "price_evidence": {"status": "confirmed", "currency": "EUR",
                           "verified_price_ts": [start + i * 3600 for i in range(24)],
                           "cost_status": "confirmed"} if fixed else None,
    }
    return {
        "states": {entity: {"state": "ok", "attributes": attributes}},
        "entities": {entity: {"platform": "daikin_cycle_ml", "translation_key": "plan", "device_id": "test"}},
        "config": {"currency": "EUR", "time_zone": "Europe/Brussels"}, "lang": lang, "clock": NOW,
    }


def test_current_tariff_status_shows_actual_coverage_and_never_promotes_a_bad_quote() -> None:
    out = _node({
        "forecast": _case({**BASE, "coverage": "gap", "tomorrow_available": False}),
        "scalar": _case({**BASE, "coverage": "current_only"}),
        "ambiguity": _case({"status": "ambiguous"}),
        "overlap": _case({**BASE, "status": "unavailable", "reason": "overlap"}),
        "expired": _case({**BASE, "expires": NOW}),
        "invalid_rate": _case({**BASE, "rate": None}),
        "fixed": _case(BASE, fixed=True),
        **{lang: _case({**BASE, "coverage": "current_only"}, lang=lang) for lang in ("nl", "fr", "it")},
    })["cases"]
    html = {k: v["html"]["today"] for k, v in out.items()}
    text = {k: _text(v) for k, v in html.items()}
    assert "Auto · Octopus Agile · GB" in text["forecast"]
    assert "-£0.035/kWh" in text["forecast"] and "VAT included" in text["forecast"]
    assert "Lowest upcoming rate" in text["forecast"] and "Rates through" in text["forecast"]
    assert "Gap in upcoming rates" in text["forecast"] and "Tomorrow’s rates aren’t available yet" in text["forecast"]
    assert "Current rate only; no forecast" in text["scalar"] and "Lowest upcoming rate" not in text["scalar"]
    assert "Multiple sources" in text["ambiguity"] and 'data-tab="settings">Tariff settings</button>' in html["ambiguity"]
    assert "Overlapping rates; no price shown" in text["overlap"]
    for k in ("overlap", "expired", "invalid_rate", "ambiguity", "fixed"):
        assert "£" not in text[k]
    assert "€0.25/kWh" in text["fixed"] and "Octopus Agile" not in text["fixed"]
    assert "Alleen huidig tarief" in text["nl"]
    assert "pas de prévision" in text["fr"] and "nessuna previsione" in text["it"]
