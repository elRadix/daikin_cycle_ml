"""Changing the Reports mode preserves a supported selection and finds an available period."""
import json
import subprocess

import pytest

from tests.test_508_reports_card import FILES, FRONT, _playwright


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_reports_mode_change_preserves_or_finds_period():
    proc = subprocess.run(
        ["node", "-e", r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), { chromium } = require("playwright");
const files = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const page = await b.newPage({ viewport: { width: 390, height: 900 } });
    await page.setContent("<main></main>");
    for (const file of files) await page.addScriptTag({ path: file });
    const output = await page.evaluate(async () => {
      const current = "2026-10", prior = "2026-09", oldest = "2026-08";
      const wait = () => new Promise(resolve => setTimeout(resolve, 0));
      const scenario = async (cooling, kind) => {
        const card = document.createElement("daikin-reports-card"), calls = [];
        card.setConfig({});
        document.querySelector("main").appendChild(card);
        const coolingReplies = [];
        card.hass = {
          language: "en", states: { "sensor.test_last_month_report": { state: "ok", attributes: {} } },
          callWS: async ({ service_data: data }) => {
            calls.push([data.mode, data.period || null, data.start || null, data.end || null]);
            const available = data.mode === "cooling"
              ? kind === "revisit" && coolingReplies.length === 1 ? [current] : cooling
              : ["2026-11", current, prior, oldest];
            const key = data.period || available[0];
            if (["stale", "revisit"].includes(kind) && data.mode === "cooling") {
              await new Promise(resolve => coolingReplies.push(resolve));
            }
            return { response: { period_type: data.period_type, found: available.includes(key),
              key, available, mode: data.mode, data: {} } };
          },
        };
        const q = key => card.shadowRoot.querySelector(key);
        const select = (ctl, value) => {
          const s = q(`[data-ctl="${ctl}"]`);
          s.value = value;
          s.dispatchEvent(new Event("change", { bubbles: true }));
        };
        await wait();
        select("key", current);
        await wait();
        const mark = calls.length;
        select("mode", "cooling");
        await wait();
        if (kind === "stale") {
          select("mode", "all"); await wait();
          coolingReplies[0](); await wait();
        }
        if (kind === "revisit") {
          select("mode", "all"); await wait();
          select("mode", "cooling"); await wait();
          // The first cooling lookup may not schedule its fallback, even
          // though the newest lookup has the exact same request key.
          coolingReplies[0](); await wait();
          coolingReplies[1](); await wait();
        }
        const snapshot = () => ({ key: q('[data-ctl="key"]').value,
          found: !!q(".panel"), earlier: !q('[data-act="prev"]').disabled, later: !q('[data-act="next"]').disabled });
        const first = snapshot();
        const beforeNav = calls.length;
        if (first.earlier && kind === "navigate") {
          q('[data-act="prev"]').click(); await wait();
        }
        const result = { first, switched: calls.slice(mark, beforeNav), nav: calls.slice(beforeNav), last: snapshot() };
        card.remove();
        return result;
      };
      return { same: await scenario(["2026-11", current, prior]), empty: await scenario([]),
        older: await scenario([prior, oldest], "navigate"), stale: await scenario([prior], "stale"),
        revisit: await scenario([prior], "revisit") };
    });
    const selected = ["cooling", "2026-10", null, null];
    const october = {key:"2026-10",found:true,earlier:true,later:true};
    assert.deepEqual(output.same.switched, [selected]);
    assert.deepEqual(output.same.first, october);
    assert.deepEqual(output.empty.switched, [selected]);
    assert.deepEqual(output.empty.first, {key:"2026-10",found:false,earlier:false,later:false});
    assert.deepEqual(output.older.switched, [selected, ["cooling","2026-09",null,null]]);
    assert.deepEqual(output.older.first, {key:"2026-09",found:true,earlier:true,later:false});
    assert.deepEqual(output.older.nav, [["cooling","2026-08",null,null]]);
    assert.deepEqual(output.older.last, {key:"2026-08",found:true,earlier:false,later:true});
    assert.deepEqual(output.stale.switched, [selected, ["all","2026-10",null,null]]);
    assert.deepEqual(output.stale.first, october);
    assert.deepEqual(output.revisit.switched, [selected, ["all","2026-10",null,null], selected]);
    assert.deepEqual(output.revisit.first, {key:"2026-10",found:true,earlier:false,later:false});
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
"""], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr
