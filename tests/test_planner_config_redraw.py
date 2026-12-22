"""Planner tracks time-zone changes without entity updates."""
import shutil
import subprocess

import pytest

from tests.test_native_cards_responsive import FRONT, _playwright


_BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const path = require("node:path"); const { chromium } = require("playwright");
const FRONT = process.argv[1];
const parts = ["model","i18n","render","water","styles","today","views","settings","control","tour","plan"];
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport: {width: 390, height: 900}});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    const ts = Date.UTC(2026, 11, 22, 10) / 1000;
    await p.clock.install({time: new Date(ts * 1000)});
    await p.clock.pauseAt(new Date(ts * 1000 + 1000));
    for (const f of [...parts.map(s => "dcm-planner-" + s), "daikin-planner-card"]) {
      await p.addScriptTag({content: fs.readFileSync(path.join(FRONT, f + ".js"), "utf8")});
    }
    await p.evaluate(ts => {
      const id = "sensor.dcm_plan", start = ts - 10 * 3600;
      const price = Array.from({length: 24}, (_, h) => ({ts: start + 3600 * h, v: 0.25}));
      const card = document.createElement("daikin-planner-card");
      card.setConfig({language: "en", default_tab: "today"});
      document.body.append(card);
      card.hass = {
        states: {[id]: {state: "ready", attributes: {
          start, end: start + 24 * 3600, ts, now: ts, price, price_kind: "fixed", actions: [],
        }, last_updated: "unchanged"}},
        entities: {[id]: {platform: "daikin_cycle_ml", device_id: "pump", translation_key: "plan"}},
        devices: {pump: {config_entry_id: "entry"}}, config: {time_zone: "UTC", currency: "EUR"},
        connected: true, user: {id: "test", is_admin: false},
      };
    }, ts);
    const snapshots = await p.locator("daikin-planner-card").evaluate(el => {
      const M = window.DaikinPlannerCardParts.model, build = M.buildModel;
      let builds = 0;
      M.buildModel = (...args) => { builds += 1; return build(...args); };
      const snapshot = () => ({
        time: el.shadowRoot.querySelector(".hs").textContent,
        prices: el.shadowRoot.querySelector(".today-detail-kpis").textContent,
        builds,
      });
      const base = snapshot();
      const push = patch => { const h = el.hass; el.hass = {...h, config: {...h.config, ...patch}}; return snapshot(); };
      return {base, zone: push({time_zone: "Europe/Brussels"}), unchanged: push({})};
    });
    assert.match(snapshots.base.time, /10:00/);
    assert.match(snapshots.base.prices, /€0\.25\/kWh/);
    assert.match(snapshots.zone.time, /11:00/);
    assert.match(snapshots.zone.prices, /€0\.25\/kWh/);
    assert.equal(snapshots.zone.builds, 1);
    assert.deepEqual(snapshots.unchanged, snapshots.zone);
    assert.deepEqual(errors, []);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node") or not _playwright(), reason="Playwright unavailable")
def test_planner_redraws_when_only_home_assistant_time_zone_changes():
    result = subprocess.run(
        ["node", "-e", _BROWSER, str(FRONT)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
