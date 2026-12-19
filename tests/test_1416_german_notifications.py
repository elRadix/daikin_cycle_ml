"""#1416: German alerts, notifications and reports.

The German UI translations (#1416) left the backend texts in English: a
German Home Assistant with notification language "auto" got English
alerts. German is now a notification language with its own alert texts,
status report labels, heating-curve advice and the decimal comma.
"""
from __future__ import annotations

import re

from custom_components.daikin_cycle_ml import const
from custom_components.daikin_cycle_ml.engine import alert_texts as at
from custom_components.daikin_cycle_ml.engine import status_report as sr

FIELD = re.compile(r"\{(\w+)\}")


def test_german_hass_gets_german_alerts() -> None:
    assert at.resolve_language({"notification_language": "auto"}, "de-DE") == "de"
    assert at.resolve_language({"notification_language": "de"}, "en") == "de"
    assert "de" in const.NOTIFICATION_LANGUAGES


def test_german_texts_match_english_keys_and_placeholders() -> None:
    en, de = at.TEXTS["en"], at.TEXTS["de"]
    assert set(de.ALERTS) == set(en.ALERTS)
    for name, texts in en.ALERTS.items():
        assert set(de.ALERTS[name]) == set(texts), name
        for key, text in texts.items():
            assert set(FIELD.findall(de.ALERTS[name][key])) == set(FIELD.findall(text)), (name, key)
    for table in ("LEVELS", "WORDS", "CARDS", "OTHER_TITLES", "KMEANS_REASONS", "TUNED_NAMES", "P1P2_SOURCE_STALE"):
        assert set(getattr(de, table)) == set(getattr(en, table)), table
    assert {k: set(v) for k, v in de.TABS.items()} == {k: set(v) for k, v in en.TABS.items()}
    assert set(de.GRAPHS) == set(en.GRAPHS)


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
