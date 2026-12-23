"""#1416: German alerts, notifications and reports.

The German UI translations (#1416) left the backend texts in English: a
German Home Assistant with notification language "auto" got English
alerts. German is now a notification language with its own alert texts,
status report labels, heating-curve advice and the decimal comma.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml import const
from custom_components.daikin_cycle_ml.engine import alert_texts as at
from custom_components.daikin_cycle_ml.engine import status_report as sr

FIELD = re.compile(r"\{(\w+)\}")


def test_german_hass_gets_german_alerts() -> None:
    assert at.resolve_language({"notification_language": "auto"}, "de-DE") == "de"
    assert at.resolve_language({"notification_language": "de"}, "en") == "de"
    assert "de" in const.NOTIFICATION_LANGUAGES


@pytest.mark.parametrize("language", ["de", "pl"])
def test_alert_texts_match_english_keys_and_placeholders(language) -> None:
    en, translated = at.TEXTS["en"], at.TEXTS[language]
    assert set(translated.ALERTS) == set(en.ALERTS)
    for name, texts in en.ALERTS.items():
        assert set(translated.ALERTS[name]) == set(texts), name
        for key, text in texts.items():
            assert set(FIELD.findall(translated.ALERTS[name][key])) == set(FIELD.findall(text)), (name, key)
    for table in ("LEVELS", "WORDS", "CARDS", "OTHER_TITLES", "KMEANS_REASONS", "TUNED_NAMES", "P1P2_SOURCE_STALE"):
        assert set(getattr(translated, table)) == set(getattr(en, table)), table
    assert {k: set(v) for k, v in translated.TABS.items()} == {k: set(v) for k, v in en.TABS.items()}
    assert set(translated.GRAPHS) == set(en.GRAPHS)


def test_german_rendered_alert() -> None:
    ctx = {"duration_min": 12, "threshold_min": 20, "outdoor": "8.2", "mode": "heating"}
    out = sr.build_rich_alert("short_run", "warning", ctx, language="de")
    assert "Kurzer Lauf" in out and "Kein Handlungsbedarf" in out
    assert "12 min" in out and "Short run" not in out
    assert at.localize_number("COP 3.5", "de") == "COP 3,5"


def test_german_reports_and_labels() -> None:
    assert "Schwelle" in sr.build_cop_low_report(2.1, 30, language="de")
    assert "Niedriger Tages-COP" in sr.build_cop_low_report(2.1, 30, language="de")
    report = sr.build_stooklijn_report({"state": "lower_lwt", "step_c": 2, "samples": 5}, language="de")
    assert "Heizkurvenempfehlung" in report and "Vorlauf um 2 °C senken" in report and "Messwerte" in report
    for table in (sr.GREETINGS, sr.LABELS, sr.MODE_LABELS, sr.ALERT_LABELS, sr.SEVERITY_LABELS):
        assert set(table["de"]) == set(table["it"])
    assert set(const.STOOKLIJN_STATE_LABEL_DE) == set(const.STOOKLIJN_STATE_LABEL_EN)


def test_options_offer_german() -> None:
    from custom_components.daikin_cycle_ml.config_flow import _build_language_selector
    assert {"value": "de", "label": "Deutsch"} in _build_language_selector().config["options"]


def test_heating_curve_state_label_in_german() -> None:
    from custom_components.daikin_cycle_ml.sensor import _state_label
    assert _state_label("raise_lwt", 1, "de") == "Vorlauf um 1 °C anheben"


def test_polish_notification_language() -> None:
    from custom_components.daikin_cycle_ml.config_flow import _build_language_selector
    from custom_components.daikin_cycle_ml.sensor import _state_label

    assert at.resolve_language({"notification_language": "auto"}, "pl-PL") == "pl"
    assert at.resolve_language({"notification_language": "pl"}, "en") == "pl"
    assert {"value": "pl", "label": "Polski"} in _build_language_selector().config["options"]
    assert at.localize_number("COP 3.5", "pl") == "COP 3,5"
    assert _state_label("raise_lwt", 1, "pl") == "Podnieś temperaturę zasilania o 1 °C"

    ctx = {"duration_min": 12, "threshold_min": 20}
    report = sr.build_rich_alert("short_run", "warning", ctx, language="pl")
    assert "Krótki cykl" in report and "12 min" in report
    assert "Niski dzienny COP" in sr.build_cop_low_report(2.1, 30, language="pl")
    advice = sr.build_stooklijn_report({"state": "lower_lwt", "step_c": 2}, language="pl")
    assert "Obniż temperaturę zasilania o 2 °C" in advice and "Pomiary" in advice


def test_polish_daily_card_uses_notification_titles() -> None:
    card = Path(const.__file__).parent / "frontend/daikin-daily-summary-card.js"
    titles = re.search(r"const ALERT_TITLES = \{(.+?)\n  \};", card.read_text(encoding="utf-8"), re.S)
    assert titles is not None
    block = re.search(r"\n    pl: \{([^}]+)\}", titles[1])
    assert block is not None
    entries = re.findall(r'(\w+): ("(?:[^"\\]|\\.)*")', block[1])
    actual = {key: json.loads(label) for key, label in entries}

    polish = at.TEXTS["pl"]
    expected = {key: alert["title"] for key, alert in polish.ALERTS.items()} | polish.OTHER_TITLES
    assert actual == expected
