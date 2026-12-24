"""Efficiency keeps all native tabs and their keyboard paths in the Planner layout."""
import json
import os
import subprocess

import pytest

from tests.test_efficiency_native_card import FRONT, ORDER, _case, _playwright, _set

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
        const device = "device-test-hp";
        const entities = Object.fromEntries(Object.entries(c.entities).map(([id, row]) => [id, {...row, device_id:device}]));
        const attrs = { active: ["automation.room_control"], verdict:"good", blueprints:{
          "automation.room_control": { blueprint: "room_temp_climate_start_stop", enabled:true, verdict:"good" }
        }, log:[{ts:Date.now()/1000-1800, by:"automation", entity:"number.heat_pump_offset", old:0,new:1}] };
        window.setupRequests = [];
        el.hass = {states:{...c.states,[eid]:{state:"blueprint",attributes:attrs}},
          entities:{...entities,[eid]:{platform:"daikin_cycle_ml",device_id:device,translation_key:"control"}},
          devices:{[device]:{config_entry_id:"test-hp"}}, user:{is_admin:false},
          language:lang, locale:{language:lang}, callWS:async (message) => {
            if (message.service !== "get_card_setup") return c.history;
            window.setupRequests.push(message);
            return {response:{entry_id:"test-hp",version:"0.0-test",model:"EPRA12EAV3",
              checks:[{key:"water",status:"ok"},{key:"flow",status:"ok"},{key:"power",status:"optional"}],
              rules:{short_run_min:10},fields:[{key:"min_flow",kind:"number",label:"Minimum water flow",
                min:0,max:30,step:.5,value:12,unit:"l/min"}]}};
          }};

      }, { c:D.case, lang: dark ? "fr" : "en" });
      const card = p.locator("daikin-efficiency-card"), tab = id => card.locator(`[role="tab"][data-tab="${id}"]`);
      assert.ok(await tab("eff").getAttribute("aria-label"));
      assert.equal(await tab("eff").locator(".eff-short-name").isVisible(), narrow);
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
      assert.equal(await card.locator(".head [data-act='todo']").count(), 0);
      assert.equal(await card.locator(".head .ic").evaluate(e => e.getBoundingClientRect().width), 42);
      assert.match(await card.locator(".head .hs").innerText(), /Daikin Cycle ML/);
      const advice = card.locator("footer.eff-footer button[data-act='todo']");
      assert.equal(await advice.count(), 1);
      assert.match(await advice.getAttribute("aria-label"), dark ? /conseil/i : /advice/i);
      assert.equal(await advice.evaluate(e => e.getBoundingClientRect().height >= 44), true);
      assert.equal(await card.locator(".dsb [data-ds='toggle']").count(), 0);
      const settings = card.locator(".head button[data-card-settings]");
      assert.equal(await settings.evaluate(e => e.getBoundingClientRect().width >= 44), true);
      assert.match(await settings.getAttribute("aria-label"), dark ? /réglages/i : /settings/i);
      await settings.focus();
      await p.keyboard.press("Enter");
      assert.equal(await settings.getAttribute("aria-expanded"), "true");
      assert.equal(await settings.isVisible(), true);
      assert.equal(await tab("live").isVisible(), false);
      assert.equal(await advice.isVisible(), false);
      await card.locator(".dsp .dsc").first().waitFor({state:"visible", timeout:5000});
      assert.equal(await card.locator("[data-ds='save']").count(), 0);
      assert.equal(await card.locator("[data-sf='min_flow']").isDisabled(), true);
      assert.ok(await p.evaluate(() => window.setupRequests.some(r =>
        r.service_data.card === "efficiency" && r.service_data.entry_id === "test-hp")));
      const diag = card.locator("[data-diag]").first();
      assert.equal(await diag.isVisible(), true);
      // A routine refresh must not expose the dashboard behind the settings panel.
      await card.evaluate(el => {el._sig = null; el._draw();});
      assert.equal(await tab("live").isVisible(), false);
      assert.equal(await settings.getAttribute("aria-expanded"), "true");
      if (D.shots) {
        fs.mkdirSync(D.shots, {recursive:true});
        await card.screenshot({path:path.join(D.shots, "efficiency-" + label + "-settings.png")});
      }
      await settings.focus();
      await p.keyboard.press("Space");
      assert.equal(await settings.getAttribute("aria-expanded"), "false");
      assert.equal(await tab("live").isVisible(), true);
      assert.equal(await diag.isVisible(), false);
      await settings.click();
      await card.locator("[data-ds='close']").click();
      assert.equal(await settings.getAttribute("aria-expanded"), "false");
      assert.equal(await settings.evaluate(e => e.getRootNode().activeElement === e), true);
      assert.equal(await card.locator(".dsb").getByText(await p.evaluate(() => "v" + window.DaikinEfficiencyCard.version), {exact:true}).count(), 1);
      assert.equal(await advice.evaluate(e => !!(e.compareDocumentPosition(e.getRootNode().querySelector(".dsb"))
        & Node.DOCUMENT_POSITION_FOLLOWING)), true);
      await advice.focus();
      await p.keyboard.press("Enter");
      assert.equal(await tab("advice").getAttribute("aria-selected"), "true");
      assert.equal(await tab("advice").evaluate(e => e.getRootNode().activeElement === e), true);
      const panels = {live:".eff-lead + .eff-metrics.three",today:".eff-frame svg.chart",eff:".eff-frame .gauges",
        curve:".eff-frame svg.chart",advice:".eff-link-row + details",control:"[data-planner-control]"};
      for (const [id, content] of Object.entries(panels)) {
        await tab(id).click();
        const panel = card.locator("[role=tabpanel]");
        assert.equal(await panel.getAttribute("aria-labelledby"), "eff-tab-" + id);
        assert.equal(await card.locator('[role="tab"][tabindex="0"]').count(), 1);
        assert.equal(await panel.locator(content).count() > 0, true, label + "/" + id);
        assert.equal(await panel.locator(":scope > .eff-lead:first-child").count(), 1);
        assert.equal(await tab(id).locator(".tn").evaluate(el => getComputedStyle(el).whiteSpace), "nowrap");
        if (id === "curve") {
          assert.equal(await panel.locator('[data-c2-big] tr.grp').count(), 2);
          assert.equal(await panel.locator('[data-mmi="adv"],[data-mmi="unit"]').count(), 2);
          assert.equal(await panel.locator("details[data-sec='curve-setting']").count(), 1);
        }
        if (id === "today") assert.equal(await panel.locator(':scope > .eff-metrics .tile').count(), 4);
        if (id === "live") assert.equal(await panel.locator(':scope > .eff-metrics .tile').count(), 3);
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
      await card.evaluate(el => {
        const room = "climate.living";
        const hass = el.hass;
        el.setConfig({tabs:["advice"], room_entity:room});
        el.hass = {...hass, config:{...hass.config, unit_system:{temperature:"°F"}},
          states:{...hass.states, [room]:{state:"heat", attributes:{current_temperature:68, temperature:70}}}};
      });
      const advicePanel = card.locator('[data-eff-panel="advice"]');
      assert.equal(await advicePanel.locator('button[data-tab="curve"]').count(), 0);
      assert.match(await advicePanel.innerText(), /20[.,]0 °C/);
      assert.match(await advicePanel.innerText(), /21[.,]1 °C/);
      await card.evaluate(el => el.setConfig({tabs:["live", "today"]}));
      assert.equal(await advice.count(), 0);
      assert.equal(await card.locator("footer.eff-footer span.chip").count(), 1);
      assert.deepEqual(errors, [], label);
      await p.close();
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_efficiency_all_tabs_planner_layout():
    # The current and advised curves are deliberately different; the native
    # chart must label and draw both without confusing them with observations.
    synthetic_curve = {
        "low_ambient_c": -7.0, "high_ambient_c": 15.0, "low_lwt_c": 42.0, "high_lwt_c": 26.0, "fit_days": 42,
        "current_curve": {"low_ambient_c": -7.0, "high_ambient_c": 15.0, "low_lwt_c": 44.0, "high_lwt_c": 27.0},
        "points": [{"t_out": 4.0, "lwt": 33.2, "room": "cool"}],
    }
    proc = subprocess.run(
        ["node", "-e", ATTACHMENTS], capture_output=True, text=True, timeout=180, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "case": _set(_case(), "heating_curve_advice", curve_2pt=synthetic_curve),
                          "shots": os.environ.get("DCM_EFFICIENCY_ALIGNMENT_SHOTS")}),
    )
    assert proc.returncode == 0, proc.stderr


def test_curve_without_two_point_advice_shows_no_phantom_text():
    from tests.test_efficiency_native_card import _run

    html = _run({"no-advice": _case()})["cases"]["no-advice"]["html"]["curve"]
    assert "function big" not in html
    assert "data-c2-big" not in html
