"""Diagnostics export from the native cards.

Home Assistant's "Download diagnostics" file also lists every other custom
integration of the install (custom_components, integration_manifest,
setup_times): hundreds of lines on an install with many integrations. Each
native card now has a row "Diagnostics for a bug report: Download / Copy"
that fetches the same file through Home Assistant's API, for the entry of the
heat pump it shows, and drops those three blocks.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_467_performance_card import FILES as PERF_FILES
from tests.test_467_performance_card import _with_profile
from tests.test_daily_summary_native_card import _fixture as daily_fixture
from tests.test_efficiency_native_card import ORDER as EFF_ORDER
from tests.test_efficiency_native_card import _case as eff_case
from tests.test_native_cards_responsive import _playwright

FRONT = Path(__file__).resolve().parent.parent / "custom_components/daikin_cycle_ml/frontend"
CARDS = ["daikin-daily-summary-card.js", "daikin-efficiency-card.js", "daikin-performance-card.js", "daikin-reports-card.js",
         "daikin-building-card.js", "daikin-planner-card.js"]
BLOCK = re.compile(r"  /\* DCM-DIAG:BEGIN.*?/\* DCM-DIAG:END \*/\n", re.S)

BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const c of D.cards) {
    const p = await b.newPage({ viewport: { width: 480, height: 900 }, timezoneId: 'Europe/Brussels' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    await p.setContent('<html><body><div id="c"></div></body></html>');
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of c.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[c.tag] = await p.evaluate(async (c) => {
      const N = Date.parse(c.now || '2026-11-19T14:00:00+01:00'); Date.now = () => N;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const res = { api: [], copied: null, saved: null, name: null };
      Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { res.copied = t; } }, configurable: true });
      URL.createObjectURL = (blob) => { res.blob = blob; return 'blob:x'; };
      HTMLAnchorElement.prototype.click = function () { res.name = this.download; };
      const raw = { home_assistant: { version: '2026.11.2' }, custom_components: { a: {}, b: {} }, integration_manifest: { domain: 'daikin_cycle_ml' },
        setup_times: { x: 1 }, data: { source: { attributes: {} } } };
      const entities = {}; for (const [id, e] of Object.entries(c.entities || {})) entities[id] = Object.assign({}, e, { device_id: 'dev1', config_entry_id: 'entry_9' });
      const el = document.createElement(c.tag); el.setConfig(c.config || {});
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities, devices: { dev1: { config_entries: ['other_entry', 'entry_9'] } }, language: 'nl', locale: { language: 'nl' },
        callWS: async () => c.history || {}, callService: async () => {},
        callApi: async (method, path) => { res.api.push([method, path]); return raw; } };
      await wait(150);
      const R = el.shadowRoot, btn = (k) => R.querySelector(`[data-diag="${k}"]`);
      res.label = btn('save') ? btn('save').parentElement.parentElement.textContent : null;
      btn('copy').click(); await wait(50);
      res.msgCopy = R.querySelector('[role="status"]').textContent;
      btn('save').click(); await wait(50);
      res.saved = res.blob ? await res.blob.text() : null;
      res.msgSave = R.querySelector('[role="status"]').textContent;
      el.hass = Object.assign({}, el.hass, { callApi: async () => { throw new Error('401 Unauthorized'); } });
      await wait(30); btn('copy').click(); await wait(50);
      res.msgFail = R.querySelector('[role="status"]').textContent;
      /* #572: inside the Home Assistant Android app (bridge v1, then v2) the file goes through handleBlob */
      res.android = [];
      el.hass = Object.assign({}, el.hass, { callApi: async () => raw }); await wait(30);
      window.externalApp = { externalBus: (m) => res.android.push(['v1', m]) };
      res.blob = null; btn('save').click(); await wait(50);
      res.blobAndroidV1 = res.blob;
      window.externalAppV2 = { postMessage: (m) => res.android.push(['v2', m]) };
      btn('save').click(); await wait(50);
      res.msgAndroid = R.querySelector('[role="status"]').textContent;
      delete window.externalApp; delete window.externalAppV2;
      el.hass = Object.assign({}, el.hass, { devices: {}, entities: Object.fromEntries(Object.entries(entities).map(([k,e])=>[k,{...e,config_entry_id:undefined}])) });
      await wait(30); btn('save').click(); await wait(50);
      res.msgNoEntry = R.querySelector('[role="status"]').textContent;
      return res;
    }, c);
    out[c.tag].errors = errors; await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def test_every_native_card_carries_the_same_export_block():
    blocks = [BLOCK.findall((FRONT / f).read_text(encoding="utf-8")) for f in CARDS]
    assert all(len(b) == 1 for b in blocks) and len({b[0] for b in blocks}) == 1


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_download_and_copy_without_the_list_of_other_integrations():
    cards = [
        {"tag": "daikin-daily-summary-card", "files": [str(FRONT / "daikin-daily-summary-card.js")], **daily_fixture("nl")},
        {"tag": "daikin-efficiency-card", "files": [str(FRONT / f) for f in EFF_ORDER], **eff_case("nl")},
        {"tag": "daikin-performance-card", "files": [str(FRONT / f) for f in PERF_FILES], **_with_profile(eff_case("nl"))},
    ]
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=300, check=False,
                          input=json.dumps({"cards": cards}))
    assert proc.returncode == 0, proc.stderr
    for tag, r in json.loads(proc.stdout).items():
        assert r["errors"] == [], (tag, r["errors"])
        assert "Diagnose voor een foutmelding" in r["label"], tag
        assert r["api"][:2] == [["GET", "diagnostics/config_entry/entry_9"]] * 2, (tag, r["api"])
        for text in (r["copied"], r["saved"]):
            doc = json.loads(text)
            assert set(doc) == {"home_assistant", "data"}, tag          # the three HA blocks are gone
        # #572: a dated name (Android saved it as a random id), shown in the message
        name = "daikin_cycle_ml_diagnostics_2026-11-19_1400.json"     # local time of the browser
        assert r["name"] == name, (tag, r["name"])
        assert r["msgCopy"].startswith("Gekopieerd") and r["msgSave"] == f"Opgeslagen: {name}", tag
        # inside the Android app: no blob download, the app's handleBlob message with the name
        assert r["blobAndroidV1"] is None, tag
        (v1, m1), (v2, m2) = r["android"]
        assert (v1, v2) == ("v1", "v2"), tag
        p1, wrap = json.loads(m1), json.loads(m2)
        assert wrap["type"] == "externalBus" and wrap["payload"] == p1, tag
        assert p1["type"] == "handleBlob" and p1["filename"] == name, tag
        head, b64 = p1["data"].split(",", 1)
        assert head == "data:application/json;base64", tag
        assert json.loads(base64.b64decode(b64).decode("utf-8")) == json.loads(r["saved"]), tag
        assert r["msgAndroid"] == f"Opgeslagen: {name}", tag
        assert r["msgFail"] == "Niet beschikbaar: 401 Unauthorized", tag
        assert r["msgNoEntry"].startswith("Geen Daikin Cycle ML-installatie"), tag


def test_diag_entry_prefers_entity_registry_and_rejects_mixed_scope():
    node = r"""
const fs=require('fs'), vm=require('vm');
const files=JSON.parse(fs.readFileSync(0,'utf8'));
const out={};
for(const file of files) {
  const src=fs.readFileSync(file,'utf8');
  const fn=vm.runInNewContext('('+src.match(/function dcmDiagEntry\(hass, ids\) \{[\s\S]*?\n  \}/)[0]+')');
  const states={entities:{'sensor.a':{device_id:'d',platform:'daikin_cycle_ml',config_entry_id:'good'},
                          'sensor.b':{device_id:'d',platform:'daikin_cycle_ml',config_entry_id:'other'},
                          'sensor.foreign':{device_id:'f',platform:'mqtt',config_entry_id:'third'}},
                devices:{d:{config_entry_id:'wrong',config_entries:['wrong','good']},f:{config_entry_id:'third'}}};
  out[file]=[fn(states,{a:'sensor.a'}),fn(states,{a:'sensor.a',b:'sensor.b'}),
             fn(states,{foreign:'sensor.foreign',a:'sensor.a'})];
  delete states.entities['sensor.a'].config_entry_id;
  delete states.devices.d.config_entry_id;
  out[file].push(fn(states,{a:'sensor.a'}));
  states.devices.d.config_entries=['old'];
  out[file].push(fn(states,{a:'sensor.a'}));
}
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(["node", "-e", node], capture_output=True, text=True, timeout=30, check=False,
                          input=json.dumps([str(FRONT / f) for f in CARDS]))
    assert proc.returncode == 0, proc.stderr
    assert all(value == ["good", None, "good", None, "old"] for value in json.loads(proc.stdout).values())
