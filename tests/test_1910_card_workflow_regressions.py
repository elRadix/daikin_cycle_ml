"""Actual Chromium regressions for cancellable settings and scoped readbacks."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests import test_652_planner_card as card
from tests.test_672_planner_settings_tab import _base
from tests.test_native_cards_responsive import _playwright


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_planner_settings_checkbox_locale_and_unconfirmed_readback(hass, monkeypatch):
    base, setup = await _base(hass, monkeypatch)
    data = {**base, "setup": setup, "now_ts": card._clock(base),
            "files": [str(card.FRONT / n) for n in ["dcm-setup.js", "dcm-blueprint-manager.js", *card.FILES]]}
    script = Path(__file__).with_name("planner_workflows_1910.cjs")
    proc = subprocess.run(["node", str(script)], input=json.dumps(data),
                          text=True, capture_output=True, timeout=180, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_normal_text_contrast_in_default_light_and_dark_cards(hass, monkeypatch, tmp_path):
    from tests.test_467_performance_card import FILES as PERF
    from tests.test_467_performance_card import _with_profile
    from tests.test_495_building_card import FILES as BUILD
    from tests.test_495_building_card import _card_case as building
    from tests.test_508_reports_card import FILES as REP
    from tests.test_508_reports_card import _card_case as reports_case
    from tests.test_508_reports_card import _reports
    from tests.test_daily_summary_native_card import _fixture as daily
    from tests.test_efficiency_native_card import ORDER
    from tests.test_efficiency_native_card import _case as efficiency

    base, setup = await _base(hass, monkeypatch)
    report = await _reports(tmp_path)
    def case(tag, files, states, **extra):
        return {"tag": tag, "files": [str(card.FRONT / n) for n in files], "c": states, **extra}
    cards = [
        case("daikin-daily-summary-card", ["dcm-setup.js", "daikin-daily-summary-card.js"], daily("en")),
        case("daikin-efficiency-card", ["dcm-setup.js", *ORDER], efficiency("en")),
        case("daikin-performance-card", ["dcm-setup.js", *PERF], _with_profile(efficiency("en"))),
        case("daikin-building-card", ["dcm-setup.js", *BUILD], building("en")),
        case("daikin-reports-card", ["dcm-setup.js", *REP], reports_case("en", report["summary"]), report=report["month"]),
        case("daikin-planner-card", ["dcm-setup.js", "dcm-blueprint-manager.js", *card.FILES],
             {**base, "now_ts": card._clock(base)}, setup=setup["en"]),
    ]
    script = Path(__file__).with_name("card_contrast_1910.cjs")
    proc = subprocess.run(["node", str(script)], input=json.dumps(cards),
                          text=True, capture_output=True, timeout=180, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
