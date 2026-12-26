"""#1707: the pairing dialog cannot offer an absolute water setpoint as offset proof."""

import time
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.native_pairing import feedback_for, review_candidates
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import observe
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL
from tests.test_1474_control import blocked_case
from tests.test_1474_options import options
from tests.test_1651_onecta_first import site


@pytest.mark.parametrize(("language", "denial", "learning"), [
    ("en", "cannot confirm the offset", "valid observation days can still accumulate"),
    ("nl", "kan de offset niet bevestigen", "geldige observatiedagen kunnen wel verder oplopen"),
    ("fr", "ne peut pas confirmer le décalage", "valides peuvent continuer"),
    ("it", "non può confermare lo scostamento", "giorni di osservazione validi possono continuare ad accumularsi"),
    ("de", "kann den Versatz nicht bestätigen", "gültige Beobachtungstage können weiter gezählt werden"),
    ("pl", "nie może potwierdzić przesunięcia", "ważne dni obserwacji mogą być nadal zliczane"),
])
async def test_offset_dialog_describes_real_feedback_and_observation_independently(hass, monkeypatch, language, denial, learning):
    s = await site(hass, monkeypatch)
    hass.config.language = language
    flow = options(hass, s.entry)
    route = "onecta-heating_offset"
    result = await flow.async_step_native_pairing({"route": route})
    assert result["step_id"] == "native_pairing_target"
    description = result["description_placeholders"]["operation"]
    assert denial in description and learning in description
    assert all(term in description for term in ("ESPAltherma", "°C", "P1/P2", "K"))
    assert s.offset in result["description_placeholders"]["preview"]
    assert s.setpoint not in result["description_placeholders"]["preview"]
    assert not result["data_schema"].schema
    row, = review_candidates(hass, s.entry, route)
    assert row["target"] == s.offset and row["reason"] == "missing"
    assert not row["feedback"] and not row["selectable"]
    invalid = await flow.async_step_native_pairing_target({"target": s.offset, "feedback": s.setpoint})
    assert invalid["errors"]["base"] == "pair_missing"
    assert flow._pairing_request is None


async def test_coincident_bidirectional_weather_target_changes_never_grant_offset_pairing(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    # Synthetic state observations only. A matching step in each direction in
    # an absolute setpoint is not an independent measurement of the offset.
    calls = AsyncMock()
    with monkeypatch.context() as patched:
        patched.setattr(type(hass.services), "async_call", calls)
        for value, absolute in [(1, 32.), (0, 31.), (-1, 30.), (0, 31.)]:
            hass.states.async_set(s.offset, str(value), {"min": -10, "max": 10, "step": 1})
            hass.states.async_set(s.setpoint, str(absolute), {"unit_of_measurement": "°C"})
            with pytest.raises(Blocked, match="independent_feedback_required"):
                feedback_for(hass, "onecta", "heating_offset", s.offset)
            with pytest.raises(Blocked):
                observe(hass, s.route, time.time())
        calls.assert_not_awaited()


def test_planner_blocked_hint_explains_absolute_target_weather_correlation(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    denial = {"en": "also moves with the weather", "nl": "verandert ook met het weer",
              "fr": "varie aussi avec la météo", "it": "varia anche con il meteo",
              "de": "ändert sich auch mit dem Wetter", "pl": "zmienia się też z pogodą"}
    cases = {}
    for language in card.LANGS:
        case = blocked_case("independent_feedback_required", language)
        status = case["states"][CONTROL]["attributes"]["native_control"]["commissioning"]
        status.update(backend="onecta", feedback_status="missing")
        cases[language] = case
    screens = card._node(cases)["cases"]
    for language, screen in screens.items():
        message = screen["html"]["control"].split('data-pc-check="blocked"')[1].split("</p>")[0]
        assert denial[language] in message
        assert all(term in message for term in ("ESPAltherma", "°C", "P1/P2", "K"))
        assert "undefined" not in message
