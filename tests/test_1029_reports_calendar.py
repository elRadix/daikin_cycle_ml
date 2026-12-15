"""Reports keeps date picker, request and Solar on Home Assistant's clock."""
import json
import os
import shutil
import subprocess

import pytest

from tests.test_508_reports_card import FILES, FRONT

NODE = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, console: { info() {} },
  HTMLElement: class {}, customElements: { get() {}, define() {} } });
for (const file of files) vm.runInContext(fs.readFileSync(file, "utf8"), ctx, { filename: file });
const P = win.DaikinReportsCardParts, M = P.model, ui = {type:"range"};
const hass = {config:{time_zone:"Europe/Brussels"}, states:{}, entities:{}, language:"en"};
for (const [instant, from, to, today] of [
  ["2026-10-25T22:30:00Z", "2026-10-18", "2026-10-24", "2026-10-25"],
  ["2026-03-29T22:30:00Z", "2026-03-23", "2026-03-29", "2026-03-30"],
  ["2026-11-24T23:30:00Z", "2026-11-18", "2026-11-24", "2026-11-25"],
]) {
  const now = Date.parse(instant), request = M.request("entry", {}, ui, hass, now);
  assert.deepEqual([request.start, request.end], [from, to], instant);
  const model = M.buildModel(hass, {}, ui, null);
  // A selected installation normally supplies this report entity.
  model.ok = true; model.now = now;
  const html = P.render.render(model, {});
  assert.match(html, new RegExp('data-ctl="start" value="' + from + '" max="' + to + '"'));
  assert.match(html, new RegExp('data-ctl="end" value="' + to + '" min="' + from + '" max="' + today + '"'));
  const explicit = M.request("entry", {}, {...ui, start:"2025-02-03", end:"2025-02-01"}, hass, now);
  assert.deepEqual([explicit.start, explicit.end], ["2025-02-01", "2025-02-03"]);
}
const invalid = M.request("entry", {}, ui, {config:{time_zone:"invalid"}},
  Date.parse("2026-11-24T23:30:00Z"));
if (process.env.TZ === "America/Los_Angeles") assert.equal(invalid.end, "2026-11-23");

function solar(times, from, to) {
  const epoch = when => Date.parse(when) / 1000;
  const model = M.buildModel(hass, {}, {tab:"solar"}, {found:true});
  model.ok = true;
  model.so.plan = {
    ok:true, start:epoch(from), end:epoch(to), boost_kwh:2, extra_k:0.5,
    rows: times.map(ts => ({ ts:epoch(ts), pv:1, spare:1 })),
  };
  return P.render.render(model, {});
}
const split = solar(["2026-11-19T07:00:00Z", "2026-11-19T08:00:00Z", "2026-11-19T23:00:00Z"],
  "2026-11-19T11:00:00Z", "2026-11-19T13:00:00Z");
assert.match(split, /Boost window 12:00 PM–02:00 PM/);
assert.match(split, /08:00 AM: 1.0/);
assert.match(split, /09:00 AM: 1.0/);
assert.doesNotMatch(split, /12:00 AM: 1.0/);
const fold = solar(["2026-10-25T00:00:00Z", "2026-10-25T01:00:00Z"],
  "2026-10-25T00:00:00Z", "2026-10-25T01:00:00Z");
assert.match(fold, /Boost window 02:00 AM GMT\+2–02:00 AM GMT\+1/);
assert.match(fold, /02:00 AM GMT\+2: 1.0/);
assert.match(fold, /02:00 AM GMT\+1: 1.0/);
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("browser_zone", ["Europe/Brussels", "America/Los_Angeles"])
def test_reports_picker_request_and_solar_use_ha_calendar(browser_zone):
    run = subprocess.run(
        ["node", "-e", NODE], input=json.dumps([str(FRONT / f) for f in FILES]),
        capture_output=True, text=True, timeout=30, check=False,
        env={**os.environ, "TZ": browser_zone},
    )
    assert run.returncode == 0, run.stderr


def test_mounted_reports_uses_ha_dates_for_service_and_picker():
    from tests.test_native_cards_responsive import _playwright

    if not _playwright():
        pytest.skip("node / playwright not installed")
    run = subprocess.run(
        ["node", "-e", r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), { chromium } = require("playwright");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ timezoneId: "America/Los_Angeles", viewport: { width: 390, height: 900 } });
    await p.setContent("<main></main>");
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
    for (const f of files) await p.addScriptTag({ path: f });
    const data = await p.evaluate(async () => {
      Date.now = () => Date.parse("2026-03-29T22:30:00Z");
      const calls = [], id = "sensor.test_last_month_report";
      const card = document.createElement("daikin-reports-card");
      card.setConfig({ period_type: "range" });
      document.querySelector("main").appendChild(card);
      card.hass = {
        config: { time_zone: "Europe/Brussels" },
        states: { [id]: { state: "ok", attributes: {} } },
        callWS: async (req) => { calls.push(req.service_data); return { response: { found: false } }; },
      };
      await new Promise(resolve => setTimeout(resolve, 0));
      const q = key => card.shadowRoot.querySelector('[data-ctl="' + key + '"]');
      const first = [q("start").value, q("end").value, q("end").max];
      card.hass = { ...card.hass, config: { time_zone: "America/Los_Angeles" } };
      await new Promise(resolve => setTimeout(resolve, 0));
      return { ranges: calls.map(r => [r.start, r.end]), first,
        second: [q("start").value, q("end").value, q("end").max] };
    });
    assert.deepEqual(data.ranges, [["2026-03-23", "2026-03-29"], ["2026-03-22", "2026-03-28"]]);
    assert.deepEqual(data.first, ["2026-03-23", "2026-03-29", "2026-03-30"]);
    assert.deepEqual(data.second, ["2026-03-22", "2026-03-28", "2026-03-29"]);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True, text=True, timeout=60, check=False,
    )
    assert run.returncode == 0, run.stderr
