"""#901: the production Planner renderer labels cached inputs without claiming live data."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine.weather_forecast import cache_status
from tests.test_652_planner_card import FILES, FRONT, _node, _text
from tests.test_native_cards_responsive import _playwright

NOW = int(datetime(2026, 12, 14, 11, tzinfo=UTC).timestamp())
PLAN = "sensor.daikin_cycle_ml_plan"
MIX = {
    "weather": {"status": "cached", "updated_ts": NOW - 3600, "covered_until_ts": NOW + 3600},
    "price": {"status": "unavailable", "updated_ts": NOW + 1, "covered_until_ts": NOW + 3600},
    "pv": {"status": "partial", "updated_ts": NOW - 7200, "covered_until_ts": NOW - 1},
}


def _case(status: Any, lang: str = "en") -> dict[str, Any]:
    start = NOW - 11 * 3600
    return {
        "states": {PLAN: {"state": "ok", "last_updated": "initial", "attributes": {
            "start": start, "end": start + 86400, "hours": 24, "ts": NOW, "now": NOW,
            "price": [{"ts": start + i * 3600, "v": None} for i in range(24)], "actions": [],
            "input_freshness": status,
        }}},
        "entities": {PLAN: {"platform": "daikin_cycle_ml", "translation_key": "plan"}},
        "config": {"currency": "EUR", "time_zone": "Europe/Brussels"}, "lang": lang, "clock": NOW,
    }


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_cache_panel_shows_only_affected_sources_and_valid_boundaries() -> None:
    out = _node({
        "mixed": _case(MIX),
        "mixed_coverage": _case({"pv": {"status": "partial", "cached_hours": 2}}),
        "healthy": _case({k: {"status": "fresh"} for k in MIX}),
        "older": _case(None),
        "expired": _case({"weather": {"status": "cached", "covered_until_ts": NOW},
                          "pv": {"status": "<b>unknown</b>"}}),
        "malformed": _case({"price": {"status": "partial", "updated_ts": "12invalid",
                                      "covered_until_ts": 9_000_000_000_000}}),
        **{lang: _case(MIX, lang) for lang in ("nl", "fr", "it")},
    })["cases"]
    for tab in ("today", "plan"):
        html = out["mixed"]["html"][tab]
        assert html.count('class="input-freshness"') == 1
        text = _text(html.split('class="input-freshness"', 1)[1].split("</section>", 1)[0])
        assert "Weather forecast: Using saved data" in text
        assert "Import prices: Unavailable" in text
        assert "Solar forecast: Incomplete coverage" in text
        assert text.count("Last valid update") == 2
        assert "11:00 GMT+1" in text and "13:00 GMT+1" in text  # Home Assistant's Brussels zone, not UTC
        assert text.count("Coverage until") == 1
    for case in ("healthy", "older"):
        assert 'class="input-freshness"' not in out[case]["html"]["today"]
    assert "Some hours use saved data; coverage is incomplete" in _text(out["mixed_coverage"]["html"]["today"])
    expired = _text(out["expired"]["html"]["today"])
    assert "Weather forecast: Unavailable" in expired and "Using saved data" not in expired
    assert "Last valid update" not in _text(out["malformed"]["html"]["today"])
    assert "Coverage until" not in _text(out["malformed"]["html"]["today"])
    for lang, word in (("nl", "Opgeslagen gegevens"), ("fr", "Données enregistrées"), ("it", "Dati salvati")):
        assert word in _text(out[lang]["html"]["today"])


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_weather_coverage_panel_does_not_claim_missing_hour() -> None:
    def forecast_status(now_slots: list[int]) -> dict[str, Any]:
        return cache_status([{"ts": NOW + offset * 3600, "received_ts": NOW - 60}
                             for offset in now_slots], NOW, None, outage=True)

    out = _node({
        "middle_gap": _case({"weather": forecast_status([0, 2])}),
        "initial_gap": _case({"weather": forecast_status([1, 2])}),
    })["cases"]
    middle = _text(out["middle_gap"]["html"]["today"])
    initial = _text(out["initial_gap"]["html"]["today"])
    assert "Weather forecast: Using saved data" in middle
    assert "Coverage until" in middle and "13:00 GMT+1" in middle and "15:00 GMT+1" not in middle
    assert "Weather forecast: Using saved data" in initial and "Coverage until" not in initial


BROWSER = r"""
const { chromium } = require("playwright");
const fs = require("node:fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 340, height: 900 }, timezoneId: "UTC" });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.clock.setFixedTime(new Date(D.clock * 1000));
    await page.setContent('<style>ha-card{display:block}body{margin:0;font-family:sans-serif}</style>');
    for (const f of D.files) await page.addScriptTag({ content: fs.readFileSync(f, "utf8") });
    await page.evaluate((D) => {
      const card = document.createElement("daikin-planner-card");
      document.body.appendChild(card);
      card.setConfig({});
      card.hass = { states: D.states, entities: D.entities, config: D.config, locale: { language: "fr" },
        user: { is_admin: false }, callWS: async () => ({}) };
    }, D);
    const region = page.getByRole("region", { name: "Prévisions et tarifs" });
    await region.waitFor();
    assert.equal(await region.count(), 1);
    const rates = page.getByRole("img", { name: /^Prix publiés .*tarifs en cache$/ });
    assert.equal(await rates.count(), 0); // Closed details are absent from the accessibility tree.
    const details = page.locator('summary[data-act="tl"]');
    await details.focus();
    await page.keyboard.press("Enter");
    await rates.waitFor();
    assert.equal(await rates.locator("rect").count(), 3);
    assert(await rates.evaluate((svg) => svg.getBoundingClientRect().right <= window.innerWidth));
    const plan = page.getByRole("tab", { name: "Plan", exact: true });
    await plan.focus();
    await page.keyboard.press("Enter");
    await page.getByRole("tabpanel", { name: "Plan" }).waitFor();
    assert.equal(await region.count(), 1);
    assert(await region.evaluate((r) => r.scrollWidth <= r.clientWidth
      && r.getBoundingClientRect().right <= window.innerWidth && !r.querySelector("button, a, [tabindex]")));
    await page.evaluate((D) => {
      const card = document.querySelector("daikin-planner-card");
      const id = Object.keys(D.states)[0], old = D.states[id];
      card.hass = { ...card.hass, states: { [id]: { ...old, last_updated: "recovered",
        attributes: { ...old.attributes, input_freshness: { weather: { status: "fresh" } } } } } };
    }, D);
    await region.waitFor({ state: "detached" });
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_cache_panel_fits_and_clears_after_keyboard_navigation_and_recovery() -> None:
    case = _case(MIX, "fr")
    case["states"][PLAN]["attributes"]["tariff_preview"] = {
        "status": "available", "provider": "Nord Pool", "rate": 0.1, "expires": NOW + 900,
        "currency": "EUR", "basis": "configured", "freshness": {"status": "cached"},
        "published_slots": [[NOW - 3600, NOW, 0.1], [NOW, NOW + 900, 0.1],
                            [NOW + 1800, NOW + 2700, -0.05]],
    }
    proc = subprocess.run(
        ["node", "-e", BROWSER], input=json.dumps({**case, "files": [str(FRONT / f) for f in FILES]}),
        capture_output=True, text=True, timeout=90, check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_unverified_battery_note_is_localized_and_clears() -> None:
    notes = {"en": "No solar boost suggested", "nl": "Geen zonneboost voorgesteld",
             "fr": "Pas de boost solaire proposé", "it": "Nessun boost solare suggerito"}
    cases = {lang: _case({}, lang) for lang in notes}
    for case in cases.values():
        case["states"][PLAN]["attributes"]["solar_plan_reason"] = "battery_unverified"
    out = _node({"clear": _case({}), **cases})["cases"]
    for tab in ("today", "plan"):
        assert notes["en"] not in _text(out["clear"]["html"][tab])
        for lang, note in notes.items():
            assert note in _text(out[lang]["html"][tab])
