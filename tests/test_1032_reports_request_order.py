"""The mounted Reports card only accepts the current request's outcome."""
import json
import shutil
import subprocess

import pytest

from tests.test_508_reports_card import FILES, FRONT


def test_reports_ignores_out_of_order_requests() -> None:
    """Drive real controls and a same-key timer refresh with deferred service replies."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the native Reports browser test")
    playwright = subprocess.run(
        [node, "-e", "require('playwright')"], capture_output=True, check=False,
    )
    if playwright.returncode:
        pytest.skip("Playwright is required for the native Reports browser test")
    result = subprocess.run(
        [node, "-e", r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), { chromium } = require("playwright");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const page = await b.newPage({ viewport: { width: 390, height: 900 } });
    await page.setContent("<main></main>");
    await page.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
    for (const file of files) await page.addScriptTag({ path: file });
    const output = await page.evaluate(async () => {
      const calls = [], id = "sensor.test_last_month_report", card = document.createElement("daikin-reports-card");
      const originalInterval = window.setInterval;
      let tick;
      window.setInterval = fn => { tick = fn; return 0; };
      card.setConfig({ period_type: "month" });
      document.querySelector("main").appendChild(card);
      window.setInterval = originalInterval;
      const hass = {
        language: "en", states: { [id]: { state: "ok", attributes: {} } },
        callWS: req => new Promise((resolve, reject) => {
          calls.push({ data: req.service_data, resolve, reject });
        }),
      };
      card.hass = hass;
      const settle = () => new Promise(resolve => setTimeout(resolve, 0));
      const reply = (idx, marker, found = true) => calls[idx].resolve({ response: { found, marker } });
      const snapshot = () => [card._resp?.marker, card._ui.loading,
        card.shadowRoot.querySelector(".note.err")?.textContent || "", card.shadowRoot.querySelector("[role=status]") !== null];
      const pick = mode => {
        const select = card.shadowRoot.querySelector('[data-ctl="mode"]');
        select.value = mode;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      };
      reply(0, "baseline");
      await settle();
      pick("heating");
      pick("dhw");
      pick("heating");                   // A → B → A, A's service keys match.
      card.hass = hass;                  // An identical HASS update is deduplicated.
      const keysMatch = JSON.stringify(calls[1].data) === JSON.stringify(calls[3].data);
      const duringSwitch = snapshot();
      reply(1, "late A");
      calls[2].reject(new Error("late B"));
      await settle();
      const afterLate = snapshot();
      reply(3, "newest A");
      await settle();
      const afterNewest = snapshot();

      tick();
      tick();                           // Repeat a same-key forced refresh.
      const refreshKeysMatch = JSON.stringify(calls[4].data) === JSON.stringify(calls[5].data);
      calls[4].reject(new Error("old refresh error"));
      await settle();
      const duringRefresh = snapshot();
      calls[5].reject(new Error("current refresh error"));
      await settle();
      const afterError = snapshot();
      tick();
      const afterRetry = snapshot();
      reply(6, "recovered");
      await settle();
      return { keysMatch, refreshKeysMatch, duringSwitch, afterLate, afterNewest, duringRefresh,
        afterError, afterRetry, recovered: snapshot(), modes: calls.map(c => c.data.mode) };
    });
    assert.equal(output.keysMatch, true);
    assert.equal(output.refreshKeysMatch, true);
    assert.deepEqual(output.modes, ["all", "heating", "dhw", "heating", "heating", "heating", "heating"]);
    assert.deepEqual(output.duringSwitch, ["baseline", true, "", true]);
    assert.deepEqual(output.afterLate, output.duringSwitch);
    assert.deepEqual(output.afterNewest, ["newest A", false, "", false]);
    assert.deepEqual(output.duringRefresh, ["newest A", true, "", true]);
    assert.equal(output.afterError[1], false);
    assert.match(output.afterError[2], /current refresh error/);
    assert.deepEqual(output.afterRetry, output.duringRefresh);
    assert.deepEqual(output.recovered, ["recovered", false, "", false]);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
