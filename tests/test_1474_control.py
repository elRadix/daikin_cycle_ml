"""Public Planner rendering for a migrated Comfort Trim installation."""
from __future__ import annotations

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, SENSOR, _fixture


def blocked_case(reason, language="en"):
    case = _fixture()
    case["lang"] = language
    for entity in case["entities"].values():
        entity["config_entry_id"] = "dcm-entry"
    case["states"][SENSOR]["attributes"]["configured_entry_id"] = "dcm-entry"
    case["states"][CONTROL]["attributes"]["native_control"] = {
        "mode": "off", "phase": "shadow", "planner_api": 1,
        "commissioning": {"state": "blocked", "reason": reason, "configured": "advise"},
    }
    return case


def test_blocked_messages_are_localized_and_distinct(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    reasons = ("unverified_source", "unsupported_preferences", "explicit_mode_and_target", "unknown_code")
    starts = {"en": "Check the source", "nl": "Controleer de bron", "fr": "Vérifiez la source",
              "it": "Verifica la fonte", "de": "Prüfe die Quelle"}
    cases = {lang + r: blocked_case(r, lang) for lang in card.LANGS for r in reasons}
    screens = card._node(cases)["cases"]
    for lang in card.LANGS:
        messages = []
        for reason in reasons:
            html = screens[lang + reason]["html"]["control"]
            message = html.split('data-pc-check="blocked"')[1].split("</p>")[0]
            assert "undefined" not in message and "unknown_code" not in message
            messages.append(message)
        assert starts[lang] in messages[0]
        assert len(set(messages)) == len(reasons)
