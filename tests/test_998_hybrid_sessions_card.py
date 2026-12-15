"""Chronological hybrid phase bars disclose only what the backend recorded."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.test_995_daily_hybrid_activity_card import NOW, case, text
from tests.test_daily_summary_native_card import CARD, _playwright, _run

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

LABELS = {
    "en": ("Recent hybrid sessions today", "Elapsed", "Last observed active", "No phase breakdown recorded"),
    "nl": ("Recente hybride sessies vandaag", "Verstreken", "Laatst actief gemeten", "Geen faseverdeling vastgelegd"),
    "fr": ("Sessions hybrides récentes aujourd’hui", "Durée écoulée", "Dernière observation : active", "Aucun détail des phases enregistré"),
    "it": ("Sessioni ibride recenti di oggi", "Tempo trascorso", "Ultima osservazione: attiva", "Nessun dettaglio delle fasi registrato"),
}


def session(start, end, phases=(), **attrs):
    return {"start_ts": NOW + start, "end_ts": NOW + end, "active": False,
            "segments": [{"start_ts": NOW + a, "end_ts": NOW + b, "phase": p} for a, b, p in phases], **attrs}


def sessions():
    return [
        session(-660, -60, [
            (-660, -510, "heat_pump_only_s"), (-510, -390, "combined_s"),
            # Missing 30 seconds between known phases inside this record.
            (-360, -240, "defrost_s"), (-240, -60, "boiler_only_s"),
        ], active=True, unknown_start=True),
        session(-1080, -900, unknown_end=True),  # recorded duration only, no historical partition
    ]


def test_chronological_sessions_keep_distinct_measurements_and_phase_evidence():
    out = _run({lang: case(lang, sessions=sessions(), boiler_evidence="demand_proxy") for lang in LABELS})["cases"]
    for lang, labels in LABELS.items():
        raw = out[lang]["html"]["today"]
        shown = text(raw)
        heading, elapsed, active, duration_only = labels
        assert heading in shown and active in shown and duration_only in shown
        assert f"{elapsed}: 3 min" in shown and f"{elapsed}: 10 min" in shown
        assert shown.index("00:12–00:15") < shown.index("00:19–00:29")
        assert raw.count("data-hybrid-session=") == 2 and raw.count('class="session-track"') == 1
        assert re.findall('data-session-phase="([^"]+)"', raw) == [
            "heat_pump_only_s", "combined_s", "unknown_s", "defrost_s", "boiler_only_s",
        ]
    en = text(out["en"]["html"]["today"])
    assert "Measured compressor-on time 5 min" in en
    assert "Boiler phases use demand as a proxy, not a burner measurement." in en
    assert "Start not observed" in en and "End not observed" in en
    assert "Unknown phase or sampling gap 00:23:30–00:24:00 <1 min" in en
    assert "since Wed 12:30" in en and "since Wed 12:30 PM" not in en


def test_stale_malformed_or_duplicate_sessions_do_not_invent_detail():
    valid = sessions()[0]
    overlap = session(-1800, -1200, [
        (-1800, -1300, "combined_s"), (-1400, -1200, "defrost_s"),
    ])
    malformed = session(-1170, -1100, [(-1200, -1110, "boiler_only_s")])
    old_live = session(-900, -780, [(-900, -780, "boiler_only_s")], active=True)
    out = _run({
        "malformed": case(sessions=[overlap, malformed, old_live, valid, valid], boiler_evidence="bridge_status"),
        "stale": case(day="2026-11-18", sessions=[valid]),
        "older_backend": case(sessions=None),
        "nonhybrid": case(enabled=False, sessions=[valid]),
    })["cases"]
    raw = out["malformed"]["html"]["today"]
    assert raw.count("data-hybrid-session=") == 4 and raw.count('class="session-track"') == 2
    assert text(raw).count("No phase breakdown recorded") == 2
    assert text(raw).count("Last observed active") == 2
    assert text(raw).count("End not observed") == 1
    assert "Boiler phases use bridge boiler status." in text(raw)
    assert "No recorded sessions yet" in text(out["stale"]["html"]["today"])
    for name in ("stale", "older_backend", "nonhybrid"):
        assert "data-hybrid-session=" not in out[name]["html"]["today"]


def test_last_observed_active_does_not_invent_a_stop_after_90_seconds():
    cases = {}
    for name, age, labels, attrs in [
        ("fresh_90", 90, ("Last observed active",), {"active": True}),
        ("stale_91", 91, ("Last observed active", "End not observed"), {"active": True}),
        ("explicit_end_gap", 90, ("End not observed",), {"active": True, "unknown_end": True}),
        ("stopped", 91, (), {}),
    ]:
        phases = [(-age - 480, -age - 300, "heat_pump_only_s"), (-age - 300, -age, "boiler_only_s")]
        cases[name] = (case(sessions=[session(-age - 480, -age, phases, **attrs)]), labels)
    views = _run({name: fixture for name, (fixture, _) in cases.items()})["cases"]
    for name, (_, labels) in cases.items():
        raw = views[name]["html"]["today"]
        shown = text(raw)
        assert "Elapsed: 8 min" in shown, name
        assert re.findall('data-session-phase="([^"]+)"', raw) == ["heat_pump_only_s", "boiler_only_s"], name
        for label in ("Last observed active", "End not observed"):
            assert (label in shown) == (label in labels), (name, label)


BROWSER = r"""
const { chromium } = require("playwright");
const fs = require("node:fs"), assert = require("node:assert/strict");
const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ viewport: { width: 360, height: 900 }, timezoneId: "UTC", colorScheme: "dark" });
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
    const section = p.locator(".hybrid-sessions");
    await section.waitFor();
    assert.equal(await section.locator("details").count(), 2);
    assert(await section.evaluate(s => s.scrollWidth <= s.clientWidth && s.getBoundingClientRect().right <= innerWidth));
    const latest = section.locator("details").last();
    const opener = latest.locator("summary");
    await opener.focus();
    await p.keyboard.press("Enter");
    await latest.locator(".session-detail").waitFor({ state: "visible" });
    assert.equal(await latest.locator(".session-detail li").count(), 5);
    await p.evaluate(() => {
      const el = document.querySelector("daikin-daily-summary-card"), old = el.hass;
      const summary = Object.keys(old.states).find(key => old.states[key].attributes?.hybrid_activity);
      el.hass = { ...old, states: { ...old.states, [summary]: { ...old.states[summary], last_updated: "changed" } } };
    });
    assert.equal(await latest.getAttribute("open"), "");
    const before = await latest.locator(".session-line").textContent();
    for (const [seconds, stale] of [[30, false], [31, true]]) {
      await p.clock.setFixedTime(new Date(Date.parse(d.now) + seconds * 1000));
      await p.evaluate((seconds) => {
        const el = document.querySelector("daikin-daily-summary-card"), old = el.hass;
        const summary = Object.keys(old.states).find(key => old.states[key].attributes?.hybrid_activity);
        el.hass = { ...old, states: { ...old.states, [summary]: { ...old.states[summary], last_updated: String(seconds) } } };
      }, seconds);
      const note = await latest.locator(".session-active").textContent();
      assert.match(note,/Laatst actief gemeten/);
      assert.equal(note.includes("Einde niet gemeten"), stale);
      assert.equal(await latest.locator(".session-line").textContent(), before);
      assert.equal(await latest.locator(".session-detail li").count(), 5);
    }
    if (process.env.DCM_HYBRID_SESSION_SHOT) {
      await p.locator("daikin-daily-summary-card").screenshot({ path: process.env.DCM_HYBRID_SESSION_SHOT });
    }
    await opener.click();
    assert.equal(await latest.getAttribute("open"), null);
    assert.deepEqual(errors, []);
  } finally { await b.close(); }
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_hybrid_session_disclosure_works_by_keyboard_and_tap_in_dark_mobile():
    result = subprocess.run(
        ["node", "-e", BROWSER],
        input=json.dumps({**case("nl", sessions=sessions(), boiler_evidence="demand_proxy"), "card": str(CARD)}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
