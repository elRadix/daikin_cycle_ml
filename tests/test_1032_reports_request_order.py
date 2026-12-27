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

    const reconnect = await page.evaluate(async () => {
      const card = document.createElement("daikin-reports-card"), calls = [];
      const states = { "sensor.test_last_month_report": { state: "ok", last_updated: "unchanged", attributes: {} } };
      let tick, intervalMs;
      const originalInterval = window.setInterval;
      window.setInterval = (fn, ms) => { tick = fn; intervalMs = ms; return 0; };
      card.setConfig({ period_type: "month" });
      document.querySelector("main").appendChild(card);
      window.setInterval = originalInterval;
      const assign = connected => {
        card.hass = { language: "en", connected, states, callWS: req => {
          if (!connected) {
            calls.push({ disconnected: true });
            return Promise.reject(new Error("Home Assistant socket offline"));
          }
          return new Promise((resolve, reject) => calls.push({ data: req.service_data, resolve, reject }));
        } };
      };
      const settle = () => new Promise(resolve => setTimeout(resolve, 0));
      const reply = (idx, marker) => calls[idx].resolve({ response: { found: true, marker } });
      const snapshot = () => ({
        count: calls.length, marker: card._resp?.marker, loading: !!card._ui.loading,
        error: card.shadowRoot.querySelector(".note.err")?.textContent || "",
        status: card.shadowRoot.querySelector("[role=status]")?.textContent || "",
      });
      assign(false); tick(); assign(false);
      await settle();
      const offline = snapshot();
      if (offline.count !== 0) return { offline };
      assign(true); assign(true);
      const connecting = snapshot();
      // Retire both requests (including a same-key timer refresh) on disconnect.
      tick();
      assign(false); tick();
      const disconnected = snapshot();
      assign(true); assign(true);
      const recovering = snapshot();
      const keysMatch = JSON.stringify(calls[0].data) === JSON.stringify(calls[2].data);
      reply(0, "pre-disconnect report");
      await settle();
      const afterStaleSuccess = snapshot();
      reply(2, "fresh report");
      await settle();
      const recovered = snapshot();
      calls[1].reject(new Error("pre-disconnect failure"));
      await settle();
      const afterStaleError = snapshot();
      assign(true);
      // The scheduled refresh is still 15 minutes; normal updates do not retry errors.
      tick();
      calls[3].reject(new Error("permission denied"));
      await settle();
      assign(true);
      return { intervalMs, keysMatch, offline, connecting, disconnected, recovering,
        afterStaleSuccess, recovered, afterStaleError, permanentError: snapshot() };
    });
    assert.equal(reconnect.offline.count, 0);
    assert.match(reconnect.offline.status, /Waiting for Home Assistant to reconnect/);
    assert.equal(reconnect.offline.error, "");
    assert.equal(reconnect.connecting.count, 1);
    assert.equal(reconnect.connecting.loading, true);
    assert.equal(reconnect.disconnected.count, 2);
    assert.equal(reconnect.disconnected.loading, false);
    assert.match(reconnect.disconnected.status, /Waiting for Home Assistant to reconnect/);
    assert.equal(reconnect.recovering.count, 3);
    assert.equal(reconnect.intervalMs, 900000);
    assert.equal(reconnect.keysMatch, true);
    assert.deepEqual(reconnect.afterStaleSuccess, reconnect.recovering);
    assert.deepEqual(reconnect.recovered, { count: 3, marker: "fresh report", loading: false, error: "", status: "" });
    assert.deepEqual(reconnect.afterStaleError, reconnect.recovered);
    const scope = await page.evaluate(async () => {
      const card = document.createElement("daikin-reports-card"), calls = [];
      const id = "sensor.test_last_month_report";
      const states = {[id]:{state:"ok",last_updated:"unchanged",attributes:{}}};
      const h = {states, language:"en", entities:{[id]:{device_id:"pump"}}, devices:{pump:{config_entry_id:"entry_a"}},
        callWS: req => new Promise(resolve => calls.push({req,resolve}))};
      card.setConfig({period_type:"month"});
      document.querySelector("main").appendChild(card);
      card.hass = {...h,user:{id:"alice",is_admin:true}};
      calls[0].resolve({response:{found:true,marker:"Alice report"}});
      await Promise.resolve();
      card.hass = {...h,user:{id:"bob",is_admin:false}};
      const afterActor = [calls.length,card._resp?.marker];
      if(calls.length !== 2) return {afterActor};
      card.hass = {...h,user:{id:"bob",is_admin:false},devices:{pump:{config_entry_id:"entry_b"}}};
      calls[1].resolve({response:{found:true,marker:"old entry"}});
      await Promise.resolve();
      const afterEntry = [calls.length,card._resp?.marker];
      card.hass = {...h,user:{id:"bob",is_admin:false},states:{}};
      calls[2].resolve({response:{found:true,marker:"lost source"}});
      await Promise.resolve();
      const afterSource = [calls.length,card._resp?.marker,card._ui.loading];
      return {afterActor,afterEntry,afterSource};
    });
    assert.deepEqual(scope.afterActor, [2,undefined], "new actor must request fresh data, not show prior report");
    assert.deepEqual(scope.afterEntry,[3,undefined], "rebound entry invalidates old report");
    assert.deepEqual(scope.afterSource,[3,undefined,undefined], "removed source invalidates pending response");
    assert.equal(reconnect.permanentError.count, 4);
    assert.match(reconnect.permanentError.error, /permission denied/);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
