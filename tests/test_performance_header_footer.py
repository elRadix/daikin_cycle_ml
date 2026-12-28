"""Mount Performance with its actual profile editor and shared Setup footer."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_467_performance_card import FILES, FRONT, SHOTS, _case, _playwright, _with_profile

BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const [mode, theme] of Object.entries(D.themes)) {
      for (const width of [320, 1120]) {
        const p = await b.newPage({ viewport: { width, height: 900 }, colorScheme: mode });
        p.setDefaultTimeout(5000);
        const errors = [];
        p.on("pageerror", e => errors.push(e.message));
        await p.setContent(`<style>body{margin:0;padding:4px;background:${theme.bg};
          font:14px Arial,sans-serif;color:${theme.text};
          --card-background-color:${theme.card};--secondary-background-color:${theme.panel};
          --primary-text-color:${theme.text};--secondary-text-color:${theme.muted};--divider-color:${theme.line}}
          </style><main></main>`);
        await p.evaluate(() => {
          customElements.define("ha-card", class extends HTMLElement {
            connectedCallback() {
              this.style.cssText = "display:block;background:var(--card-background-color);border:1px solid var(--divider-color);"
                + "border-radius:12px;box-sizing:border-box";
            }
          });
        });
        for (const file of D.files) await p.addScriptTag({ content: fs.readFileSync(file, "utf8") });
        await p.evaluate(({ states, entities, lang, now }) => {
          Date.now = () => Date.parse(now);
          const card = document.createElement("daikin-performance-card");
          const device = Object.values(entities).find(e => e.translation_key === "hp_specs").device_id || "performance-device";
          for (const entity of Object.values(entities)) {
            if (entity.platform === "daikin_cycle_ml" && !entity.device_id) entity.device_id = device;
          }
          window.opened = [];
          window.requests = [];
          window.badgeEntities = [];
          for (const [key, state, attributes] of [
            ["control", "blueprint", { controlled_entities: { a: "automation.sample" } }],
            ["savings", "12", { periods: { month: { shown: true, saved_kwh: 12, saved_pct: 8 } } }],
            ["solar", "15", {}],
          ]) {
            const id = Object.keys(entities).find(id => entities[id].translation_key === key
              && entities[id].device_id === device) || "sensor.dcm_" + key;
            entities[id] = { platform: "daikin_cycle_ml", translation_key: key, device_id: device };
            states[id] = { state, attributes };
            window.badgeEntities.push(id);
          }
          card.addEventListener("hass-more-info", e => window.opened.push(e.detail.entityId));
          card.setConfig({});
          document.querySelector("main").append(card);
          card.hass = {
            states, entities, language: lang, user: { is_admin: true },
            devices: { [device]: { config_entry_id: "entry-performance" } },
            callWS: async message => {
              window.requests.push(message);
              return { response: { entry_id: "entry-performance", version: "2.0.0-beta.4", checks: [], rules: [], fields: [], messages: [] } };
            },
          };
        }, structuredClone(D.fixture));
        const el = p.locator("daikin-performance-card");
        await el.locator(".dsb").waitFor();
        const shell = await el.evaluate(card => {
          const root = card.shadowRoot, head = root.querySelector(".head"), ic = head.querySelector(".ic");
          return { cardWidth: card.clientWidth, overflow: card.scrollWidth - card.clientWidth,
            title: head.querySelector(".ht").textContent, subtitle: head.querySelector(".hs").textContent,
            icon: [ic.offsetWidth, ic.offsetHeight], wash: getComputedStyle(head).backgroundImage,
            gear: [head.querySelector(".perf-gear").offsetWidth, head.querySelector(".perf-gear").offsetHeight],
            dials: root.querySelectorAll(".dial").length, score: head.querySelector(".badge").getAttribute("aria-label"),
            version: root.querySelector(".dsb span:last-child").textContent };
        });
        assert.ok(shell.cardWidth <= width && shell.overflow <= 0, JSON.stringify(shell));
        assert.equal(shell.title, "Performance");
        assert.match(shell.subtitle, /^Daikin Cycle ML · EPRA12EAV3$/);
        assert.deepEqual(shell.icon, [42, 42]);
        assert.equal(shell.wash, "none");
        assert.deepEqual(shell.gear, [44, 44]);
        assert.equal(await el.locator('[data-ds="toggle"]').isVisible(), false);
        assert.equal(shell.dials, 3);
        assert.ok(shell.score);
        assert.match(shell.version, /^v\d+\.\d+\.\d+$/);
        await el.screenshot({ path: D.shots + "/performance-shell-" + mode + "-" + width + ".png" });
        for (const key of ["ctl", "sv", "so"]) await el.locator('[data-ds="' + key + '"]').click();
        assert.deepEqual(...await p.evaluate(() => [window.opened, window.badgeEntities]));
        const gear = el.getByRole("button", { name: "Settings", exact: true });
        await gear.focus();
        await gear.press("Enter");
        await el.locator('[data-diag="save"]').waitFor({ state: "visible" });
        assert.equal(await gear.getAttribute("aria-expanded"), "true");
        assert.equal(await el.locator(".cluster").isVisible(), false);
        assert.ok(await p.evaluate(() => window.requests.some(r => r.service_data?.card === "performance"
          && r.service_data?.entry_id === "entry-performance")));
        if (width === 320) {
          await el.screenshot({ path: D.shots + "/performance-settings-" + mode + "-" + width + ".png" });
        }
        await el.locator('[data-ds="close"]').click();
        assert.equal(await gear.getAttribute("aria-expanded"), "false");
        assert.ok(await gear.evaluate(button => button.getRootNode().activeElement === button));
        assert.equal(await el.locator(".cluster").isVisible(), true);
        assert.equal(await el.locator('[data-diag="save"]').isVisible(), false);
        assert.deepEqual(errors, []);
        await p.close();
      }
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_performance_native_shell_light_dark_narrow_and_wide():
    SHOTS.mkdir(exist_ok=True)
    themes = {
        "light": {"bg": "#f4f6f7", "card": "#fff", "panel": "#f2f4f6", "text": "#171b20", "muted": "#53606b", "line": "#d9dfe4"},
        "dark": {"bg": "#0e1114", "card": "#161c21", "panel": "#202830", "text": "#f5f7fb", "muted": "#afbac4", "line": "#424c56"},
    }
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=160, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in [*FILES, "dcm-setup.js"]],
                                            "fixture": _with_profile(_case("en")), "shots": str(SHOTS), "themes": themes}))
    assert proc.returncode == 0, proc.stderr
