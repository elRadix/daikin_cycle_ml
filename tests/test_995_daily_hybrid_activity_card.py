"""Hybrid reporting render checks: measured counters are not episode lengths."""
from __future__ import annotations

import html
import json
import shutil
import subprocess
from datetime import datetime

import pytest

from tests.test_daily_summary_native_card import CARD, _fixture, _playwright, _run, _text

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

CLOCK = "2026-11-18T23:30:00+00:00"  # already Nov 19 in Brussels
NOW = datetime.fromisoformat(CLOCK).timestamp()
LABELS = {
    "en": ("Hybrid activity today", "Active heating episode", "Last recorded heating episode",
           "Measured compressor-on time", "Verified compressor starts", "Unknown phase or sampling gap"),
    "nl": ("Hybride activiteit vandaag", "Actieve verwarmingsperiode", "Laatst vastgelegde verwarmingsperiode",
           "Gemeten compressorbedrijfstijd", "Bevestigde compressorstarts", "Onbekende fase of meetgat"),
    "fr": ("Activité hybride aujourd'hui", "Épisode de chauffage en cours", "Dernier épisode de chauffage enregistré",
           "Temps de marche mesuré du compresseur", "Démarrages confirmés du compresseur", "Phase inconnue ou mesure manquante"),
    "it": ("Attività ibrida di oggi", "Episodio di riscaldamento in corso", "Ultimo episodio di riscaldamento registrato",
           "Tempo di funzionamento misurato del compressore", "Avvii confermati del compressore", "Fase sconosciuta o misura mancante"),
}


def case(lang="en", **overrides):
    fixture = _fixture(lang)
    for eid, state in fixture["states"].items():
        role = fixture["entities"].get(eid, {}).get("translation_key")
        if role == "hp_specs":
            state["attributes"] = {"model": "EVLQ08CV3", "family": "Altherma R Hybrid"}
        if role == "alerts_today":
            state["attributes"] = {"alerts": []}
        if role == "cycles_today":
            state["state"] = "0"
        if role == "quality_today":
            state.update(state="unknown", attributes={"live_score": 90})
        if role == "runtime_buh_today":
            state["state"] = "0"
        if role == "defrost_count_today":
            state["state"] = "1"
        if role == "daily_summary_recent":
            state["attributes"]["hybrid_activity"] = {
                "enabled": True, "day": "2026-11-19", "observed_s": 1800,
                "compressor_s": 300, "compressor_starts": 0,
                "phases": {"heat_pump_only_s": 180, "combined_s": 120, "boiler_only_s": 540,
                           "defrost_s": 120, "unknown_s": 25},
                **overrides,
            }
        if role == "current_cycle":
            state.update(state="heating", attributes={"started_at": NOW - 12 * 3600, "duration_min": 720})
        if role == "last_cycle":
            state.update(state="100", attributes={"mode": "heating", "end_ts": NOW - 12 * 3600, "duration_min": 4914})
    return {**fixture, "now": CLOCK, "hassConfig": {"time_zone": "Europe/Brussels"}}


def text(raw):
    return html.unescape(_text(raw))


def test_today_separates_measured_on_time_and_starts_from_hybrid_episodes():
    out = _run({lang: case(lang) for lang in LABELS})["cases"]
    old = _run({lang: _fixture(lang) for lang in LABELS})["cases"]
    for lang, labels in LABELS.items():
        raw = out[lang]["html"]["today"]
        shown = text(raw)
        heading, current, previous, on_time, starts, unknown = labels
        assert heading in shown and f"{current} 12 h" in shown and f"{previous}: 81 h 54" in shown
        assert f"{on_time} 5 min" in shown and f"{starts} 0" in shown
        assert f"{unknown} <1 min" in shown
        assert raw.count("data-hybrid-phase=") == 5 and 'class="hybrid-track"' in raw
        assert out[lang]["stats"]["quality"] == old[lang]["stats"]["quality"]
    en = text(out["en"]["html"]["today"])
    assert "Live score 90" in en and "Quality today —" in en


def test_stale_missing_and_nonhybrid_dont_manufacture_activity():
    out = _run({
        "stale": case(day="2026-11-18"),
        "missing": case(observed_s=0, compressor_s=None, compressor_starts=None, phases={}),
        "untrusted": case(compressor_s="123", compressor_starts=-1),
        "only_gap": case(observed_s=0, compressor_s=None, compressor_starts=None, phases={"unknown_s": 120}),
        "plain": case(enabled=False),
    })["cases"]
    for name in ("stale", "missing", "untrusted", "only_gap"):
        shown = text(out[name]["html"]["today"])
        assert "Measured compressor-on time —" in shown and "Verified compressor starts —" in shown
        assert "Active heating episode 12 h" in shown  # independent live record
    for name in ("stale", "missing", "only_gap"):
        assert "No timed coverage yet" in text(out[name]["html"]["today"])
    assert "Unknown phase or sampling gap 2 min" in text(out["only_gap"]["html"]["today"])
    plain = text(out["plain"]["html"]["today"])
    assert "Hybrid activity today" not in plain and "running for 12 h" in plain and "Runtime today" in plain


BROWSER = r"""
const { chromium } = require("playwright");
const fs = require("node:fs"), assert = require("node:assert/strict");
const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ viewport: { width: 340, height: 900 }, timezoneId: "UTC", colorScheme: "dark" });
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.clock.setFixedTime(new Date(d.now));
    await p.setContent("<style>body{margin:0;background:#111;font-family:sans-serif;--primary-text-color:#eee;--secondary-text-color:#bbb;--secondary-background-color:#292929;--divider-color:#555}ha-card{display:block}</style>");
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {})" });
    await p.addScriptTag({ content: fs.readFileSync(d.card, "utf8") });
    await p.evaluate((d) => {
      const el = document.createElement("daikin-daily-summary-card");
      el.setConfig({ default_tab: "today" });
      document.body.appendChild(el);
      el.hass = { states: d.states, entities: d.entities, config: d.hassConfig, locale: {language: d.lang} };
    }, d);
    const section = p.locator(".hybrid-activity");
    await section.waitFor();
    assert.equal(await section.locator("[data-hybrid-phase]").count(), 5);
    assert(await section.evaluate(s => s.scrollWidth <= s.clientWidth && s.getBoundingClientRect().right <= innerWidth));
    assert.equal(await section.locator(".hybrid-phases li b").first().evaluate(s => getComputedStyle(s).color), "rgb(238, 238, 238)");
    assert.deepEqual(errors, []);
    if (process.env.DCM_HYBRID_SHOT) {
      await p.locator("daikin-daily-summary-card").screenshot({ path: process.env.DCM_HYBRID_SHOT });
    }
  } finally { await b.close(); }
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_hybrid_activity_card_fits_dark_mobile_dashboard():
    result = subprocess.run(
        ["node", "-e", BROWSER], input=json.dumps({**case("fr"), "card": str(CARD)}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_empty_hybrid_sessions_explain_unknown_observations_without_claiming_heating_stopped():
    phases = {"unknown_s": 8 * 3600 + 46 * 60}
    cases = {
        language: case(language, observed_s=0, compressor_s=420, sessions=[],
                       boiler_evidence="bridge_status", phases=phases)
        for language in LABELS
    }
    cases["idle"] = case(observed_s=300, sessions=[], boiler_evidence="bridge_status", phases={})
    cases["old"] = case(day="2026-11-18", observed_s=0, sessions=[], boiler_evidence="bridge_status", phases=phases)
    cases["proxy"] = case(observed_s=0, sessions=[], boiler_evidence="demand_proxy", phases=phases)
    out = _run(cases)["cases"]
    for language, explanation in {
        "en": "This does not mean heating stopped.",
        "nl": "Dit betekent niet dat de verwarming stopte.",
        "fr": "Cela ne signifie pas que le chauffage s’est arrêté.",
        "it": "Non significa che il riscaldamento si sia fermato.",
    }.items():
        shown = text(out[language]["html"]["today"])
        assert explanation in shown and "8 h 46" in shown
    en = text(out["en"]["html"]["today"])
    assert "confirmed minimum" in en and "new timestamp in Home Assistant" in en
    for name in ("idle", "old", "proxy"):
        assert "No recorded sessions yet" in text(out[name]["html"]["today"])
