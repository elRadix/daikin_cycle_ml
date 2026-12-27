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
    const folds = () => page.locator("daikin-planner-card").evaluate((el) => el.shadowRoot.querySelectorAll("details[data-dp-fold]").forEach((d) => { d.open = true; }));
    await page.locator('.dp-more[data-tab="plan"]').focus();       // #1828: inputs are with the details of Today
    await page.keyboard.press("Enter");
    await folds();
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


def _price_snapshot(kind: str, lang: str = "en") -> dict[str, Any]:
    case = _case({}, lang)
    a = case["states"][PLAN]["attributes"]
    a["price_kind"] = "fixed" if kind in ("fixed", "stale") else "dynamic"

    if kind == "stale":
        a.update(ts=NOW - 3700, now=NOW - 3700)
    for i, row in enumerate(a["price"]):
        row["v"] = None if kind == "missing" else 0.25 if kind in ("fixed", "stale") else (i + 1) / 100
    # Synthetic interval quotes explicitly have EUR denomination. Keep a
    # separate case without proof, rather than implicitly authorizing values.
    if kind in ("fixed", "stale", "dynamic"):
        a["price_evidence"] = {"status": "confirmed", "currency": "EUR",
                               "verified_price_ts": [r["ts"] for r in a["price"]],
                               "cost_status": "confirmed"}
    if kind == "dynamic":
        # The verified active provider quote is not the hourly chart mean.
        a["rolling"] = {"start": NOW, "end": NOW + 86400, "price_kind": "dynamic", "price_now": .18,
                        "price_evidence": {"status": "confirmed", "currency": "EUR", "verified_price_ts": [],
                                           "cost_status": "unconfirmed", "current_status": "confirmed",
                                           "current_rate": .18, "current_valid_from": NOW, "current_valid_until": NOW + 900}}
    return case


def test_today_price_tile_does_not_promote_a_stale_plan_slot() -> None:
    cases = {kind: _price_snapshot(kind) for kind in ("stale", "fixed", "dynamic", "missing")}
    cases.update({lang: _price_snapshot("stale", lang) for lang in ("nl", "fr", "it")})
    cases["dynamic_unverified"] = _price_snapshot("dynamic")
    unverified = cases["dynamic_unverified"]["states"][PLAN]["attributes"]
    del unverified["price_evidence"]
    del unverified["rolling"]["price_evidence"]
    cases["dynamic_hour_only"] = _price_snapshot("dynamic")
    del cases["dynamic_hour_only"]["states"][PLAN]["attributes"]["rolling"]
    for age in (3600, 3601):
        case = cases[f"age_{age}"] = _price_snapshot("fixed")
        case["states"][PLAN]["attributes"]["ts"] = NOW - age
    data = _node(cases)
    tiles = {
        key: _text(out["html"]["today"].split('class="kpi c-price', 1)[1].split("</div></div>", 1)[0].split(">", 1)[1])
        for key, out in data["cases"].items()
    }
    assert "—" in tiles["stale"] and "/kWh" not in tiles["stale"]
    assert "fixed price" not in tiles["stale"]
    assert "€0.25/kWh" in tiles["fixed"] and "fixed price" in tiles["fixed"]
    assert "€0.18/kWh" in tiles["dynamic"] and "€0.12/kWh" not in tiles["dynamic"]
    assert "—" in tiles["dynamic_hour_only"] and "/kWh" not in tiles["dynamic_hour_only"]
    assert "—" in tiles["dynamic_unverified"] and "/kWh" not in tiles["dynamic_unverified"]
    assert "—" in tiles["missing"] and "/kWh" not in tiles["missing"]
    assert tiles["age_3600"] == tiles["fixed"]
    assert tiles["age_3601"] == tiles["stale"]
    for lang, case in (("en", "stale"), ("nl", "nl"), ("fr", "fr"), ("it", "it")):
        labels = data["i18n"][lang]["td"]
        assert labels["stale_title"] in _text(data["cases"][case]["html"]["today"])
        assert labels["price_stale"] in tiles[case]


PRICE_BROWSER = r"""
const { chromium } = require("playwright");
const fs = require("node:fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport:{width:360,height:800}});
    await p.clock.setFixedTime(new Date(D.stale.clock * 1000));
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(stale => {
      const c = document.createElement("daikin-planner-card");
      document.body.appendChild(c);
      c.setConfig({});
      c.hass = stale;
    }, D.stale);
    await p.locator('.dp-more[data-tab="plan"]').click();
    await p.locator("daikin-planner-card").evaluate(el => el.shadowRoot.querySelectorAll("details").forEach(d => { d.open = true; }));
    const tile = p.locator('.today-detail-kpis .c-price');
    assert.match(await p.locator(".today-summary").innerText(),/Plan needs an update/i);
    assert.equal(await tile.locator(".tv").innerText(),"—");
    assert.match(await tile.locator(".ts").innerText(),/Waiting for an updated plan/);
    await p.evaluate(fresh => {
      const c = document.querySelector("daikin-planner-card");
      Object.values(fresh.states)[0].last_updated = "recovered";
      c.hass = fresh;
    }, D.fresh);
    assert.doesNotMatch(await p.locator(".today-summary").innerText(),/Plan needs an update/i);
    assert.equal(await tile.locator(".tv").textContent(),"€0.25/kWh");
    assert.equal(await tile.locator(".ts").textContent(),"fixed price");
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_planner_price_tile_recovers_on_a_fresh_snapshot_in_chromium() -> None:
    proc = subprocess.run(
        ["node", "-e", PRICE_BROWSER], capture_output=True, text=True, timeout=90, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "stale": _price_snapshot("stale"),
                          "fresh": _price_snapshot("fixed")}),
    )
    assert proc.returncode == 0, proc.stderr
