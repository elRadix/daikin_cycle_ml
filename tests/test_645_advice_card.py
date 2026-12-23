"""#645 PR2: the advice list in the Efficiency card's Control tab.

The control sensor is written by the real integration (R397): blueprints in
Advise mode report through ``report_action`` (an open advice with every
field, a "no advice" with its reason, one followed by a write). Node
renders the Control tab in EN / NL / FR / IT, for an administrator and for
a user; Dismiss calls ``dismiss_advice``; Chromium mounts the card in light
and dark and writes screenshots to look at (``dcm-advice-shots``, R402).
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _clear_cache, _eid, _fake_component, _refresh  # noqa: F401
from tests.test_574_control_card import _with_control
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
SHOTS = Path(tempfile.gettempdir()) / "dcm-advice-shots"
LANGS = ["en", "nl", "fr", "it", "de", "pl"]


async def _advice_state(hass: HomeAssistant) -> tuple[dict[str, Any], str]:
    """The control sensor with advice from the real integration."""
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    _fake_component(hass, "automation", {
        "automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
        "automation.room_start_stop": "elRadix/room_temp_climate_start_stop.yaml",
        "automation.mild_guard": "elRadix/mild_weather_turnover_guard.yaml"})
    for eid, name in (("automation.comfort_trim", "Comfort trim"), ("automation.room_start_stop", "Room start/stop"),
                      ("automation.mild_guard", "Mild guard")):
        hass.states.async_set(eid, "on", {"friendly_name": name, "id": eid.split(".")[1]})
    call = hass.services.async_call
    old = await call(DOMAIN, "report_action", {
        "automation": "automation.mild_guard", "blueprint": "mild_weather_turnover_guard", "kind": "advice",
        "action": "Quiet mode on", "expected_kwh": 0.3}, blocking=True, return_response=True)
    await call(DOMAIN, "report_action", {
        "automation": "automation.mild_guard", "blueprint": "mild_weather_turnover_guard", "kind": "step",
        "entity": "select.hp_quiet", "old": "Off", "new": "On"}, blocking=True)          # followed
    res = await call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "advice",
        "action": "Raise water +1 K", "best_time": "now", "why": "room 0.8 K below target, outdoor 2 °C",
        "expected_kwh": 0.42, "expected_cost": 0.11, "confidence": "medium", "confidence_reason": "14 steady days",
        "comfort": "+0.4 K in 3 h", "comfort_k": 0.4, "expires_h": 3}, blocking=True, return_response=True)
    await call(DOMAIN, "report_action", {
        "automation": "automation.room_start_stop", "blueprint": "room_temp_climate_start_stop", "kind": "advice",
        "action": "", "no_advice_reason": "room on target"}, blocking=True)
    await _refresh(hass, entry)
    st = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))
    assert old["status"] == "open" and control.tracker_of(entry.runtime_data).state["advice"][0]["status"] == "followed"
    return st, res["advice_id"]


def _case(lang: str, st: dict[str, Any], **extra: Any) -> dict[str, Any]:
    c = _with_control(lang, st, **extra)
    for eid, name in (("automation.comfort_trim", "Comfort trim"), ("automation.room_start_stop", "Room start/stop"),
                      ("automation.mild_guard", "Mild guard")):
        c["states"][eid] = {"entity_id": eid, "state": "on", "attributes": {"friendly_name": name, "id": eid.split(".")[1]}}
    c["hass_config"] = {"currency": "EUR"}
    return c


CLICK = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Promise, Set,
  parseFloat, isFinite, RegExp, Error, console: { info() {}, log() {}, warn() {}, debug() {} },
  HTMLElement: class {}, CustomEvent: class {}, Event: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } },
  setInterval: () => 0, clearInterval: () => 0 });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinEfficiencyCardParts, c = D.case;
(async () => {
  const out = { calls: [], ui: [] };
  let fail = false;
  const hass = { states: c.states, entities: c.entities, language: 'en', config: { currency: 'EUR' },
    callService: async (d, s, data) => { out.calls.push([d, s, data]); if (fail) throw new Error('boom'); } };
  const card = { _ui: {}, _hass: hass, _sig: 1, _draw() { out.ui.push(JSON.stringify(this._ui)); },
    _lastModel: P.data.buildModel(hass, {}, { samples: [], spans: {} }, Date.parse(c.now) / 1000, '3h'), _ctlEntry: () => 'entry1' };
  const el = { getAttribute: (k) => (k === 'data-adv' ? D.id : null) };
  await P.control.click(card, el, 'bp-dismiss');
  fail = true;
  await P.control.click(card, el, 'bp-dismiss');
  card._ctlEntry = null;
  fail = false;
  await P.control.click(card, el, 'bp-dismiss');
  out.empty = P.control.advice({ a: {}, names: {}, edit: {}, lang: 'en', cur: 'EUR' }, P.ctltext.T.en, P.render.makeFmt('en'), {}, true);
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, c] of Object.entries(D.cases)) {
    const p = await b.newPage({ viewport: { width: 400, height: 900 }, deviceScaleFactor: 2, colorScheme: c.dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const bg = c.dark ? '#111' : '#fafafa', fg = c.dark ? '#e1e1e1' : '#212121', card = c.dark ? '#1c1c1c' : '#fff';
    await p.setContent(`<html><body style="margin:0;padding:10px;background:${bg};font-family:Roboto,Arial,sans-serif;--primary-text-color:${fg};`
      + `--secondary-text-color:${c.dark ? '#9e9e9e' : '#727272'};--card-background-color:${card};--secondary-background-color:${c.dark ? '#282828' : '#f3f3f3'};`
      + `--divider-color:${c.dark ? '#333' : '#e0e0e0'}"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block';"
      + "this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; this.style.color='var(--primary-text-color)'; } });" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (c) => {
      const N = Date.parse(c.now); Date.now = () => N;
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: 'control', language: c.lang });
      document.getElementById('c').appendChild(el);
      const calls = [];
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang }, config: { currency: 'EUR' },
        user: { is_admin: true }, callWS: async () => ({}), callService: async (d, s, data) => { calls.push([d, s, data]); } };
      const wait = () => new Promise((res) => setTimeout(res, 60));
      await wait();
      const q = (s) => el.shadowRoot.querySelector(s);
      const r = { items: el.shadowRoot.querySelectorAll('.adv').length, score: q('[data-adv-score]') && q('[data-adv-score]').textContent,
        width: el.shadowRoot.querySelector('ha-card').scrollWidth <= el.getBoundingClientRect().width + 1 };
      const sect = q('[data-adv-sect]'); if (sect) sect.scrollIntoView();
      q('[data-act="bp-dismiss"]').click(); await wait();
      r.calls = calls;
      return r;
    }, c);
    out[name].errors = errors;
    await p.evaluate(() => { const s = document.querySelector('daikin-efficiency-card').shadowRoot.querySelector('[data-adv-sect]'); window.scrollTo(0, s.getBoundingClientRect().top - 20); });
    await p.screenshot({ path: D.shots + '/' + name + '.png' });
    await p.close();
  }
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _node(script: str, payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=240, check=False,
                          input=json.dumps(payload))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.timeout(600)
async def test_advice_list_in_the_control_tab(hass: HomeAssistant) -> None:
    st, aid = await _advice_state(hass)
    adv = st["attributes"]["advice"]
    assert [r["status"] for r in adv] == ["none", "open"]          # newest first: start / stop's no advice, the trim's open one
    assert st["attributes"]["advice_score"]["7d"]["followed"] == 1

    # ---------- Node: the Control tab in EN / NL / FR / IT, an administrator and a user ----------
    cases = {lang: _case(lang, st) for lang in LANGS}
    cases["user"] = _case("en", st, user={"is_admin": False})
    cases["busy"] = _case("en", st, ui={"advBusy": aid, "advMsg": "Not changed: boom"})
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert 'data-act="bp-dismiss"' in html[lang] and f'data-adv="{aid}"' in html[lang]
    en = _text(html["en"])
    assert "Advice" in en and "Raise water +1 K" in en and "Comfort trim" in en
    assert "best time now" in en and "saves 0.42 kWh" in en and "confidence medium" in en
    assert "€0.11" not in en  # the real legacy advice has no denomination
    assert "room 0.8 K below target, outdoor 2 °C" in en and "Comfort: +0.4 K in 3 h" in en and "14 steady days" in en
    assert "Room start/stop: no advice now (room on target)" in en
    assert "This week: 2 advice, 1 followed, 0 dismissed · estimated savings 0.3 kWh" in en
    assert "Open the automation" not in en
    assert en.index("Raise water +1 K") < en.index("no advice now")              # the open advice first
    nl = _text(html["nl"])
    assert "Advies" in nl and "beste moment nu" in nl and "zekerheid middel" in nl and "Negeren" in nl
    assert "Deze week: 2 adviezen, 1 opgevolgd, 0 genegeerd" in nl
    assert "Ignorer" in _text(html["fr"]) and "Ignora" in _text(html["it"])
    assert 'data-act="bp-dismiss"' not in html["user"] and "Raise water +1 K" in _text(html["user"])
    assert "Working…" in _text(html["busy"]) and "Not changed: boom" in _text(html["busy"])

    # Synthetic UI proof is distinct from the unproven real legacy data.
    proven = json.loads(json.dumps(st))
    row = next(r for r in proven["attributes"]["advice"] if r["id"] == aid)
    row["expected"]["currency"] = "EUR"
    euro = _case("en", proven)
    sterling = {**euro, "hass_config": {"currency": "GBP"}}
    currencies = _run({"matched": euro, "mismatched": sterling})["cases"]
    assert "€0.11" in _text(currencies["matched"]["html"]["control"])
    mismatch = _text(currencies["mismatched"]["html"]["control"])
    assert "saves 0.42 kWh" in mismatch and "£0.11" not in mismatch and "€0.11" not in mismatch

    # ---------- Dismiss: the service, an error, no entry ----------
    clicks = _node(CLICK, {"files": [str(FRONT / f) for f in ORDER], "case": cases["en"], "id": aid})
    assert clicks["calls"][0] == [DOMAIN, "dismiss_advice", {"advice_id": aid, "entry_id": "entry1"}]
    assert clicks["calls"][2] == [DOMAIN, "dismiss_advice", {"advice_id": aid}]
    assert any('"advMsg":"Not changed: boom"' in u for u in clicks["ui"])
    assert json.loads(clicks["ui"][-1])["advBusy"] is None and clicks["empty"] == ""

    # ---------- Chromium: light EN, dark NL, phone width ----------
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ORDER], "shots": str(SHOTS),
                         "cases": {"en": cases["en"], "nl_dark": {**cases["nl"], "dark": True}}})
    for name, r in br.items():
        assert r["errors"] == [] and r["width"], (name, r)
        assert r["items"] == 2 and r["score"]
        assert r["calls"] == [[DOMAIN, "dismiss_advice", {"advice_id": aid, "entry_id": r["calls"][0][2].get("entry_id", "")}]] or \
            r["calls"][0][:2] == [DOMAIN, "dismiss_advice"]
    assert (SHOTS / "en.png").exists() and (SHOTS / "nl_dark.png").exists()
