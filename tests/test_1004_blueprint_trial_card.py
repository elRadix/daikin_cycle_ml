"""Pre-install blueprint trial is shown by the native Efficiency Control tab."""
from __future__ import annotations

import shutil

import pytest

from tests.test_574_control_card import BROWSER, _node, _with_control
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")


def _trial_case(lang: str = "en", **extra):
    return _with_control(lang, {"state": "manual", "last_updated": "2026-12-15T10:00:00Z",
        "last_changed": "2026-12-15T10:00:00Z", "attributes": {"blueprints": {},
          "blueprint_trial": {"need_days": 14, "candidates": {
              "room_temp_climate_start_stop": {"status": "preview_ready", "eligible_days": 21,
                  "scored_days": 0, "historical_backtest": True, "reusable": False, "reason": "preview_only"},
              "mild_weather_turnover_guard": {"status": "waiting", "eligible_days": 0,
                  "scored_days": 0, "historical_backtest": False, "reusable": False, "reason": "waiting_for_data"},
              "smart_hot_water": {"status": "waiting", "eligible_days": 0, "scored_days": 0,
                  "historical_backtest": False, "reusable": False, "reason": "no_exact_engine"},
          }},
          "backtest": {"blueprints": {"room_temp_climate_start_stop": {"kwh_saved": -1.2},
                                     "smart_hot_water": {"kwh_saved": 4.2}}}}}, **extra)


def test_native_control_catalog_trial_copy_in_four_locales():
    labels = {"en": "Before installing", "nl": "Vóór installatie", "fr": "Avant installation",
              "it": "Prima dell\u2019installazione"}
    cases = _run({lang: _trial_case(lang) for lang in labels})["cases"]
    for lang, label in labels.items():
        html = cases[lang]["html"]["control"]
        assert html.count('data-bp-trial=') == 3
        assert 'data-add="room_temp_climate_start_stop"' in html
        assert label in _text(html)
        assert "21" in _text(html) and "14" in _text(html)
        assert "4.2 kWh" not in _text(html)
    en = _text(cases["en"]["html"]["control"])
    assert "Not measured savings" in en and "No matching trial engine" in en
    assert "0 scored in this trial" in en and "nothing transfers to Act" in en


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_native_trial_at_narrow_dark_viewport(tmp_path):
    browser = BROWSER.split("  /* another card:", 1)[0] + BROWSER[BROWSER.index("  process.stdout.write(JSON.stringify(out));"):]
    browser = browser.replace("width: 440", "width: 375").replace(
        "r.rows = el.shadowRoot.querySelectorAll('.bp').length;",
        """r.trials = [...el.shadowRoot.querySelectorAll('[data-bp-trial]')].map(e => e.textContent);
        r.actions = el.shadowRoot.querySelectorAll('[data-bp-trial] button, [data-bp-trial] a').length;
        r.writes = (window.__calls || []).length;""")
    out = _node(browser, {"cases": {"en_control": _trial_case(dark=True, tab="control")},
        "files": [str(FRONT / f) for f in ORDER], "shots": str(tmp_path)})
    result = out["en_control"]
    assert result["tab"] == "control" and result["width"] is True and result["errors"] == []
    assert len(result["trials"]) == 3
    assert result["actions"] == result["writes"] == 0
