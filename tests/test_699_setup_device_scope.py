"""#699: exercise per-device Setup routing through the native Reports element."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_native_cards_responsive import _playwright

FRONT = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/frontend"


NODE = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs"); const vm = require("node:vm");
const window = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), { window });
const S = window.DcmSetup;
const entities = {
  "sensor.report_a": { device_id: "A" },
  "sensor.report_b": { device_id: "B" },
  "sensor.control_a": { device_id: "A", platform: "daikin_cycle_ml", translation_key: "control" },
  "sensor.control_b": { device_id: "B", platform: "daikin_cycle_ml", translation_key: "control" },
};
const a = { last_month_report: "sensor.report_a" }, b = { last_month_report: "sensor.report_b" };
const states = { "sensor.control_a": { state: "blueprint", attributes: { controlled_entities: { "climate.a": "trim" } } } };
const hass = { entities, states };
assert.equal(S.ctlEntity(hass, a), "sensor.control_a");
assert.equal(S.ctlEntity(hass, b), null);
assert.equal(S.ctlEntity(hass, {}), "sensor.control_a");
assert.doesNotMatch(S.barHtml("en", "1", false, {}, S.ctlOf(hass, b)), /data-ds="ctl"/);
states["sensor.control_b"] = { state: "manual", attributes: {} };
assert.equal(S.ctlEntity(hass, b), "sensor.control_b");
assert.equal(S.ctlEntity(hass, {}), null);
assert.equal(S.ctlEntity(hass, { ...a, other: b.last_month_report }), null);
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_setup_badge_never_falls_back_to_another_known_device():
    run = subprocess.run(["node", "-e", NODE, str(FRONT / "dcm-setup.js")], capture_output=True, text=True, timeout=30, check=False)
    assert run.returncode == 0, run.stderr


BROWSER = r"""
const { chromium } = require("playwright"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({ viewport: { width: 390, height: 900 } });
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.setContent("<html><body></body></html>");
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, "utf8") });
    const result = await p.evaluate(async () => {
      const el = document.createElement("daikin-reports-card");
      const calls = [], writes = [], infos = [];
      let finishSave;
      const control = "sensor.control_a";
      el.addEventListener("hass-more-info", e => infos.push(e.detail.entityId));
      el.setConfig({ device_id: "A" });
      document.body.appendChild(el);
      const entities = {
        "sensor.summary_a": { platform: "daikin_cycle_ml", translation_key: "last_month_report", device_id: "A" },
        "sensor.summary_b": { platform: "daikin_cycle_ml", translation_key: "last_month_report", device_id: "B" },
        [control]: { platform: "daikin_cycle_ml", translation_key: "control", device_id: "A" },
      };
      const states = {
        "sensor.summary_a": { state: "4", attributes: {}, last_updated: "" },
        "sensor.summary_b": { state: "4", attributes: {}, last_updated: "" },
        [control]: { state: "blueprint", attributes: { controlled_entities: { "climate.a": "trim" } } },
      };
      el.hass = { entities, states, devices: { A: { config_entry_id: "entry-a" }, B: { config_entry_id: "entry-b" } },
        language: "en", user: { is_admin: true },
        callWS: msg => {
          const { service, service_data } = msg;
          if (service === "get_card_setup") return new Promise(resolve => calls.push({ entry: service_data.entry_id, resolve }));
          if (service === "set_card_settings") { writes.push(service_data); return new Promise(resolve => { finishSave = resolve; }); }
          return Promise.resolve({ response: { found: false, available: [] } });
        } };
      const wait = () => new Promise(resolve => setTimeout(resolve, 0));
      const q = sel => el.shadowRoot.querySelector(sel);
      const badge = () => q('[data-ds="ctl"]');
      const toggle = () => q('[data-card-settings]').click();
      const field = () => q('[data-sf="degree_day_scheme"]');
      const save = () => q('[data-ds="save"]');
      const setup = (id, model) => ({ response: { entry_id: id, model, checks: [], rules: {}, version: "1",
        fields: [{ key: "degree_day_scheme", kind: "select", label: "Method", value: "auto", options: ["auto", "nl18"] }] } });
      badge().click();
      toggle();
      calls.at(-1).resolve(setup("entry-a", "first device"));
      await wait();

      field().value = "nl18";
      el.setConfig({ device_id: "A" });
      await wait();
      const draftKept = field().value;
      el._setup.load(); // A response remains in flight when the mounted card switches.
      const lateA = calls.at(-1);

      el.setConfig({ device_id: "B" });
      await wait();
      const loading = { field: !!field(), save: !!save(), last: calls.at(-1).entry };
      const latest = calls.at(-1);
      let mismatchedHidden = false;
      if (latest !== lateA) {
        latest.resolve(setup("entry-a", "mismatched response"));
        await wait();
        mismatchedHidden = !field() && !save();
        el._setup.load();
        calls.at(-1).resolve(setup("entry-b", "second device"));
      }
      await wait();
      lateA.resolve(setup("entry-a", "outdated device"));
      await wait();
      const beforeSave = field().value, showedB = el.shadowRoot.textContent.includes("SECOND DEVICE");
      field().value = "nl18";
      save().click();
      await wait();
      toggle();
      toggle();
      const lockedAfterReopen = save()?.disabled === true;
      save()?.click();
      const writesWhilePending = writes.length;
      const beforeReadback = calls.length;
      finishSave({ response: {} });
      await wait();
      // #1936: the service acknowledgement is not yet a fresh readback.
      // Keep every field and the action locked until B's own readback completes.
      const lockedUntilReadback = save()?.disabled === true && field()?.disabled === true;
      save()?.click();
      const writesBeforeReadback = writes.length;
      const deadline = Date.now() + 6000;
      while (calls.length === beforeReadback && Date.now() < deadline) await new Promise(r=>setTimeout(r,25));
      const readback = calls.at(-1), response = setup("entry-b", "second device");
      response.response.fields[0].value = "nl18";
      const readbackForB = calls.length > beforeReadback && readback.entry === "entry-b";
      if (readbackForB) readback.resolve(response);
      await wait();
      const unlockedAfterReadback = save()?.disabled === false && field()?.disabled === false && field()?.value === "nl18";
      toggle();
      return { infos, draftKept, loading, mismatchedHidden, beforeSave, showedB, writes, falselyHasBadge: !!badge(),
        lockedAfterReopen, writesWhilePending, lockedUntilReadback, writesBeforeReadback, readbackForB, unlockedAfterReadback };
    });
    console.log(JSON.stringify({ result, errors }));
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_mounted_setup_discards_old_entry_draft_and_response():
    files = ("dcm-setup.js", "daikin-reports-card.js", "dcm-reports-render.js", "dcm-reports-i18n.js",
             "dcm-reports-model.js", "dcm-reports-charts.js")
    run = subprocess.run(["node", "-e", BROWSER], input=json.dumps({"files": [str(FRONT / file) for file in files]}),
                         capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["errors"] == []
    r = result["result"]
    assert r["infos"] == ["sensor.control_a"]
    assert r["draftKept"] == "nl18"
    assert r["loading"] == {"field": False, "save": False, "last": "entry-b"}
    assert r["mismatchedHidden"] and r["showedB"] and r["beforeSave"] == "auto"
    assert r["writes"] == [{"card": "reports", "settings": {"degree_day_scheme": "nl18"}, "entry_id": "entry-b"}]
    assert r["lockedAfterReopen"] and r["writesWhilePending"] == 1 and r["lockedUntilReadback"]
    assert r["writesBeforeReadback"] == 1 and r["readbackForB"] and r["unlockedAfterReadback"]
    assert not r["falselyHasBadge"]
