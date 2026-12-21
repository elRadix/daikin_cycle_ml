"""Building and Reports use the Planner shell without replacing card actions."""

import json
import subprocess
from pathlib import Path

import pytest

from tests.test_495_building_card import FILES as BUILDING_FILES
from tests.test_495_building_card import _card_case as building_case
from tests.test_508_reports_card import FILES as REPORTS_FILES
from tests.test_508_reports_card import _card_case as reports_case
from tests.test_508_reports_card import reports  # noqa: F401
from tests.test_native_cards_responsive import FRONT, _playwright

BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const { chromium } = require("playwright"); const data = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    for (const card of data.cards) {
      for (const [width, dark] of [[320, false], [320, true], [960, false], [960, true]]) {
        const p = await b.newPage({ viewport: { width: width + 16, height: 900 }, colorScheme: dark ? "dark" : "light" });
        const errors = [];
        p.on("pageerror", e => errors.push(e.message));
        const css = dark
          ? "--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#b4bbc3;--secondary-background-color:#2b3038;--divider-color:#3e4853;background:#15191e"
          : "--card-background-color:#fff;--primary-text-color:#18232c;--secondary-text-color:#4e5e6b;--secondary-background-color:#f2f6f9;--divider-color:#dbe4eb;background:#f1f5f8";
        await p.setContent(`<html style="${css}"><body style="margin:8px;font:14px/1.35 Arial,sans-serif"></body></html>`);
        await p.addScriptTag({ content: "customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.cssText='display:block;background:var(--card-background-color);border-radius:12px;border:1px solid var(--divider-color)';}})" });
        for (const f of card.files) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
        await p.evaluate(({ tag, c, report }) => {
          Date.now = () => Date.parse(c.now);
          window.testCalls = [];
          const el = document.createElement(tag); el.setConfig({ default_tab: "overview" });
          document.body.append(el);
          el.hass = { ...c, language: c.lang, locale: { language: c.lang }, user: { is_admin: true },
            callWS: async msg => {
              window.testCalls.push(msg);
              if (msg.service === "get_report") return { response: { ...report, mode: msg.service_data.mode } };
              if (msg.service === "get_card_setup") return { response: { entry_id: msg.service_data.entry_id,
                version: "2.0.0-beta.4", model: "EPRA12EAV3", checks: [], fields: [] } };
              throw Error("Unexpected request");
            },
          };
        }, card);
        const outer = p.locator(card.tag), head = outer.locator(".head"), gear = head.getByRole("button", { name: "Settings" });
        const badge = head.locator(".badge");
        const footerToggle = outer.locator('.dsb [data-ds="toggle"]');
        const diag = outer.locator('[data-diag="save"]');
        await badge.waitFor();
        assert(await gear.isVisible());
        assert(!(await footerToggle.isVisible()), "no duplicate footer Settings control");
        assert(!(await diag.isVisible()), "diagnostics belong inside Settings");
        assert(await head.locator(".hs").textContent().then(s => s.includes("Daikin Cycle ML") && s.includes("EPRA12EAV3")));
        assert.equal(await head.locator(".ic").evaluate(el => getComputedStyle(el).backgroundColor), "rgb(8, 119, 158)");
        assert.equal(await gear.evaluate(el => el.getBoundingClientRect().width), 44);
        assert.equal(await head.evaluate(el => {
          const box = el.getBoundingClientRect();
          return [...el.querySelectorAll(".ic, .hm, .badge, .head-gear")].every(child => {
            const b = child.getBoundingClientRect();
            return b.left >= box.left && b.right <= box.right + 1;
          });
        }), true);
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
        const cardFolder = card.tag.includes("building") ? "building" : "reports";
        await outer.screenshot({path: `${data.shots}/${cardFolder}-${width}-${dark ? "dark" : "light"}.png`});

        await gear.press("Enter");
        await diag.waitFor();
        await outer.locator(".dsh").waitFor();
        assert(await head.isVisible());
        assert.equal(await gear.getAttribute("aria-expanded"), "true");
        assert(!(await outer.locator(".body").isVisible()));
        const calls = await p.evaluate(() => window.testCalls);
        assert(calls.some(msg => msg.service === "get_card_setup" && msg.service_data.entry_id === "entry_9"));
        await gear.press("Enter");
        assert.equal(await gear.getAttribute("aria-expanded"), "false");
        assert(await outer.locator(".body").isVisible());
        assert(!(await diag.isVisible()));
        if (card.tag.includes("reports")) {
          assert(await outer.locator('select[data-ctl="key"]').isVisible());
          await outer.locator('.tabs [data-tab="energy"]').click();
          await badge.click();
          assert.equal(await outer.locator('.tabs [data-tab="overview"]').getAttribute("aria-selected"), "true");
          await outer.locator('select[data-ctl="mode"]').selectOption("dhw");
          await p.waitForFunction(() => window.testCalls.some(msg => msg.service === "get_report" && msg.service_data.mode === "dhw"));
        } else {
          assert.match(await badge.textContent(), /W\/K/);
          await outer.locator('.tabs [data-tab="profile"]').click();
          await outer.locator('[data-pf="floor_area_m2"]').waitFor();
        }
        assert.deepEqual(errors, []);
        await p.close();
      }
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_native_headers_and_settings_at_320_and_960px(tmp_path: Path, reports) -> None:  # noqa: F811 — imported pytest fixture
    def files(parts):
        return [str(FRONT / part) for part in ["dcm-setup.js", *parts]]

    cards = [
        {"tag": "daikin-building-card", "files": files(BUILDING_FILES), "c": building_case("en")},
        {"tag": "daikin-reports-card", "files": files(REPORTS_FILES),
         "c": reports_case("en", reports["summary"]), "report": reports["month"]},
    ]
    proc = subprocess.run(
        ["node", "-e", BROWSER], text=True, capture_output=True, timeout=180, check=False,
        input=json.dumps({"cards": cards, "shots": str(tmp_path)}),
    )
    assert proc.returncode == 0, proc.stderr
    assert len(list(tmp_path.glob("*.png"))) == 8
