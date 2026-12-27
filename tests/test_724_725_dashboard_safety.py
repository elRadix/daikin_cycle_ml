"""#724/#725: the actual dashboard update and manual actions with mocked HA."""
from __future__ import annotations

import json
import subprocess

import pytest

from tests.test_491_card_feedback import FRONT, ORDER, _apply_case
from tests.test_574_control_card import _node
from tests.test_native_cards_responsive import _playwright

UPDATE = r"""
const vm = require('node:vm'); const fs = require('node:fs');
const d = JSON.parse(fs.readFileSync(0, 'utf8')), id = 'damped_lwt_comfort_trim';
const window = {DaikinEfficiencyCardParts: {data: {esc: String}, ctltext: {T: {en: {names: {[id]: 'Comfort trim'}}}}}};
vm.runInNewContext(fs.readFileSync(d.file, 'utf8'), {window});
const B = window.DaikinEfficiencyCardParts.bpsync;
const catalog = 'https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/v1.40.3/blueprints/automation/daikin_cycle_ml/' + id + '.yaml';
const source = 'https://github.com/elRadix/daikin_cycle_ml/blob/main/blueprints/automation/daikin_cycle_ml/' + id + '.yaml';
const official = 'elRadix/' + id + '.yaml', bundled = 'daikin_cycle_ml/' + id + '.yaml', custom = 'custom/' + id + '.yaml';
const md = (url, version = '1.5.2') => ({metadata: {description: 'Version ' + version, name: 'Installed', source_url: url}});
const unverified = md('https://github.com/SomeoneElse/daikin_cycle_ml/blob/main/blueprints/automation/daikin_cycle_ml/' + id + '.yaml');
const upstream = {[official]: md(source)};
const wrongDomain = source.replace('/automation/', '/script/');
const cases = {
  clean: [upstream],
  matchWithCollision: [{...upstream, [custom]: unverified}],
  matchWithReorderedCollision: [{[custom]: unverified, ...upstream}],
  supportedLocal: [{[bundled]: md(catalog)}],
  unrelatedOnly: [{[custom]: unverified}],
  conflictingMetadata: [{[official]: unverified}],
  metadataAlone: [{[custom]: md(source)}],
  canonicalPathAlone: [{[official]: md(undefined)}],
  wrongSourceDomain: [{[official]: md(wrongDomain)}],
  ambiguous: [{...upstream, [bundled]: md(catalog)}],
  changedDuringUpdate: [upstream, {[official]: unverified}],
  newerDuringUpdate: [upstream, {[official]: md(source, '1.5.4')}],
  duplicateDuringUpdate: [upstream, {...upstream, [bundled]: md(catalog)}],
};
(async () => {
  const out = {};
  for (const [key, [installed, refreshed]] of Object.entries(cases)) {
    const calls = []; let lists = 0;
    const c = {a: {blueprint_catalog: {[id]: {domain: 'automation', version: '1.5.3', url: catalog}}}, names: {}, lang: 'en'};
    const card = {_ui: {}, _draw() {}, _lastModel: {lang: 'en', ctl: c}, _hass: {
      user: {is_admin: true}, callWS: async m => {
        calls.push(m);
        if (m.type === 'blueprint/list') return m.domain !== 'automation' ? {} : (lists++ && refreshed) || installed;
        if (m.type === 'blueprint/import') return {raw_data: 'blueprint: official', blueprint: {metadata: {description: 'Version 1.5.3'}}};
        return {};
      }
    }};
    await B.load?.(card);
    const available = !!B.updates?.(c, card._ui)?.body.includes('data-act="bs-upd"');
    // Call the genuine handler even if the UI hid it: a stale button must not overwrite.
    await B.click?.(card, {getAttribute: () => id}, 'bs-upd');
    out[key] = {available, saved: calls.filter(m => m.type === 'blueprint/save').map(m => m.path)};
  }
  process.stdout.write(JSON.stringify(out));
})().catch(err => {console.error(err); process.exitCode = 1});
"""


def test_retired_update_action_cannot_write_any_path() -> None:
    result = _node(UPDATE, {"file": str(FRONT / "dcm-efficiency-bpsync.js")})
    assert "clean" in result and "ambiguous" in result
    for case, actual in result.items():
        assert actual == {"available": False, "saved": []}, case


MANUAL = r"""
const { chromium } = require('playwright'); const fs = require('node:fs');
const d = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = [];
  for (const c of d.cases) {
    const p = await b.newPage();
    await p.setContent('<html><body></body></html>');
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
    for (const f of d.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out.push(await p.evaluate(async (c) => {
      const now = Date.parse(c.now); Date.now = () => now; const calls = [];
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: 'advice', ...c.config }); document.body.append(el);
      el.hass = { states: c.states, entities: c.entities, language: 'en', config: c.hass_config,
        callWS: async () => c.history || ({}), callService: async (...args) => calls.push(args) };
      await new Promise(resolve => setTimeout(resolve, 100));
      // The curve navigation link also uses .ctl. Select the manual step itself.
      const direction = c.direction === 0 ? -1 : 1;
      const findButton = () => el.shadowRoot.querySelector(`[data-act="set-lwt"][data-lwt-direction="${direction}"]`);
      const button = findButton(), disabled = button.disabled;
      if (c.staleValue !== undefined) button.setAttribute('data-v', c.staleValue);
      // A stale event must not bypass an unavailable/disabled or off-grid target.
      if (button.disabled) button.dispatchEvent(new Event('click', { bubbles: true }));
      else button.click();
      // #1788: a valid dispatch disables further steps until the service settles.
      // Availability before the click and the pending guard are distinct states.
      const pending = findButton().disabled;
      await new Promise(resolve => setTimeout(resolve, 0));
      return { calls, disabled, pending, settled: findButton().disabled };
    }, c));
    await p.close();
  }
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch(err => {console.error(err); process.exitCode = 1});
"""


MANUAL_CASES = [
    ("4", 1, None), ("3.5", 1, None), ("2.1", 1, 3.5), ("2.1", 0, 2), ("2", 1, 3.5),
    ("4", 0, 3.5), ("-2.5", 0, None), ("-2.5", 1, -1), ("-2.1", 0, -2.5),
    ("1.9999999999999998", 1, 3.5), ("2.0000000000000004", 0, 0.5),
    ("unavailable", 1, None),
]


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_manual_curve_buttons_dispatch_only_a_valid_directional_step() -> None:
    cases = []
    for current, direction, expected in MANUAL_CASES:
        case = _apply_case("upper")
        entity = case["config"]["climate_entity"]
        case["states"][entity]["state"] = current
        cases.append({**case, "label": f"{current}/{direction}", "direction": direction,
                      "expected": expected, "disabled": expected is None})
    cases.append({**cases[4], "label": "stale off-grid value", "staleValue": "4", "expected": None})
    cases.append({**_apply_case("helper_f"), "label": "native Fahrenheit helper step", "direction": 1,
                  "expected": 0.1, "disabled": False})
    proc = subprocess.run(["node", "-e", MANUAL], capture_output=True, text=True, timeout=90, check=False,
                          input=json.dumps({"cases": cases, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    for case, result in zip(cases, json.loads(proc.stdout), strict=True):
        entity = case["config"]["climate_entity"]
        assert result["disabled"] is case["disabled"], case["label"]
        expected = case["expected"]
        calls = [] if expected is None else [[entity.split(".")[0], "set_value", {"entity_id": entity, "value": expected}]]
        assert result["calls"] == calls, case["label"]
        assert result["pending"] is (case["disabled"] or expected is not None), case["label"]
        assert result["settled"] is case["disabled"], case["label"]
