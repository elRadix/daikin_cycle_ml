"""Efficiency keeps all native tabs and their keyboard paths in the Planner layout."""
import json
import os
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright

ATTACHMENTS = r"""
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const width of [320, 900]) for (const dark of [false, true]) {
      const narrow = width === 320, label = (narrow ? "mobile" : "desktop") + "-" + (dark ? "dark" : "light");
      const p = await b.newPage({ viewport: { width, height: 900 }, reducedMotion: "reduce",
        colorScheme: dark ? "dark" : "light" });
      const errors = [];
      p.on("pageerror", e => errors.push(e.message));
      await p.setContent(`<html style="--card-background-color:${dark ? "#1d2b37" : "#fff"};
        --primary-background-color:${dark ? "#10202b" : "#f4f7f8"};--primary-text-color:${dark ? "#edf4fa" : "#172b36"};
        --secondary-text-color:${dark ? "#bac9d6" : "#485f6d"};--secondary-background-color:${dark ? "#253644" : "#edf5f8"};
        --divider-color:${dark ? "#42566a" : "#d3dfe5"};--dcm-accent:${dark ? "#71cdef" : "#067a9f"}">
        <style>body{margin:0;padding:6px;font:14px/1.4 system-ui;background:var(--primary-background-color)}
        ha-card{display:block;color:var(--primary-text-color);background:var(--card-background-color);
        border:1px solid var(--divider-color);border-radius:16px}</style><body></body></html>`);
      await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback() {"
        + "this.style.background = 'var(--card-background-color)'; this.style.border = '1px solid var(--divider-color)';"
        + "this.style.borderRadius = '16px'; this.style.color = 'var(--primary-text-color)'; } })" });
      for (const f of D.files) await p.addScriptTag({ path: f });
      await p.evaluate(async ({ c, lang }) => {
        Date.now = () => Date.parse(c.now);
        const el = document.createElement("daikin-efficiency-card");
        el.setConfig({range: "24h"});
        document.body.append(el);
        const eid = "sensor.daikin_cycle_ml_control";
        const device = Object.values(c.entities).find(x => x.translation_key === "thermal_power_live").device_id;
        const attrs = { active: ["automation.room_control"], verdict:"good", blueprints:{
          "automation.room_control": { blueprint: "room_temp_climate_start_stop", enabled:true, verdict:"good" }
        }, log:[{ts:Date.now()/1000-1800, by:"automation", entity:"number.heat_pump_offset", old:0,new:1}] };
        el.hass = {states:{...c.states,[eid]:{state:"blueprint",attributes:attrs}},
          entities:{...c.entities,[eid]:{platform:"daikin_cycle_ml",device_id:device,translation_key:"control"}},
          language:lang, locale:{language:lang}, callWS:async () => c.history};
      }, { c:D.case, lang: dark ? "fr" : "en" });
      const card = p.locator("daikin-efficiency-card"), tab = id => card.locator(`[data-act="tab"][data-tab="${id}"]`);
      await tab("live").focus();
      await p.keyboard.press("End");
      assert.equal(await tab("control").getAttribute("aria-selected"), "true");
      assert.equal(await tab("control").evaluate(e => e.getRootNode().activeElement === e), true);
      assert.equal(await tab("control").evaluate(e => getComputedStyle(e).outlineStyle), "solid");
      await p.keyboard.press("ArrowRight");
      assert.equal(await tab("live").getAttribute("aria-selected"), "true");
      await p.keyboard.press("ArrowLeft");
      assert.equal(await tab("control").getAttribute("aria-selected"), "true");
      await p.keyboard.press("Home");
      assert.equal(await tab("live").getAttribute("aria-selected"), "true");
      const panels = {live:".hero + .tracker",today:".tiles",eff:".gauges",curve:"svg.chart",
        advice:".adv",control:".dx"};
      for (const [id, content] of Object.entries(panels)) {
        await tab(id).click();
        const panel = card.locator("[role=tabpanel]");
        assert.equal(await panel.getAttribute("aria-labelledby"), "eff-tab-" + id);
        assert.equal(await card.locator('[role="tab"][tabindex="0"]').count(), 1);
        assert.equal(await panel.locator(content).count() > 0, true, label + "/" + id);
        assert.equal(await panel.locator(".hero").count(), id === "live" ? 1 : 0);
        const geo = await card.evaluate(el => {
          const s = el.shadowRoot, c = s.querySelector("ha-card"), t = s.querySelector(".tabs");
          return [c.scrollWidth <= c.clientWidth + 1, t.scrollWidth <= t.clientWidth + 1,
            ...Array.from(t.children, e => e.getBoundingClientRect().height >= 44)];
        });
        const overflow = geo[0] ? [] : await card.evaluate(el => {
          const s = el.shadowRoot, c = s.querySelector("ha-card").getBoundingClientRect();
          return Array.from(s.querySelectorAll("*")).filter(x => x.getBoundingClientRect().right > c.right + 1)
            .map(x => [x.className, x.textContent.slice(0, 40)]).slice(0, 12);
        });
        assert.ok(geo.every(Boolean), label + "/" + id + " overflows: " + JSON.stringify({geo, overflow}));
        if (D.shots) {
          fs.mkdirSync(D.shots, {recursive:true});
          await card.screenshot({path:path.join(D.shots, "efficiency-" + label + "-" + id + ".png")});
        }
      }
      assert.deepEqual(errors, [], label);
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_efficiency_all_tabs_planner_layout():
    proc = subprocess.run(
        ["node", "-e", ATTACHMENTS], capture_output=True, text=True, timeout=180, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ORDER], "case": _case(),
                          "shots": os.environ.get("DCM_EFFICIENCY_ALIGNMENT_SHOTS")}),
    )
    assert proc.returncode == 0, proc.stderr
