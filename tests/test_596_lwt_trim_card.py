"""#596 PR 1: the forecast trim advice on the Efficiency card's Control tab.

The advice sensor and the control sensor come from the real integration
(the option on, the advice computed from a cold night ahead, two trim steps
reported). The tab is rendered under Node in EN / NL / FR / IT, the on / off
button is clicked (set_card_settings) and the element runs in Chromium,
with screenshots in the temp folder (``dcm-trim-shots``).
"""
from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as lt
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _clear_cache, _eid, _refresh  # noqa: F401
from tests.test_574_control_card import _node
from tests.test_596_lwt_trim_forecast import _inp
from tests.test_596_lwt_trim_integration import ON, _report
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _run, _text
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
SHOTS = Path(tempfile.gettempdir()) / "dcm-trim-shots"
LANGS = ["en", "nl", "fr", "it", "de", "pl"]


def _dump(hass: HomeAssistant, eid: str) -> dict[str, Any]:
    return json.loads(json.dumps(hass.states.get(eid).as_dict(), default=str))


async def _states(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """advice on (a value, two steps logged), on but waiting, and the control sensor."""
    entry = await _setup(hass, ON)
    c = entry.runtime_data
    trim, ctl = _eid(hass, entry, "recommended_lwt_trim"), _eid(hass, entry, "control")
    await _refresh(hass, entry)
    waiting = _dump(hass, trim)
    now = time.time()
    cold = _inp(now, temp=lambda i: 3.0 - 0.8 * i)
    with patch.object(type(c), "_lwt_trim_inputs", lambda self, t: cold):
        c._lwt_trim_state = {**lt.new_state(), "room_hist": [[now - i * lt.EVAL_S, 21.0] for i in (3, 2, 1)]}
        assert c.lwt_trim_advice["state"] is None                # first pass
        c._lwt_trim_state["eval_ts"] = 0.0
        await _report(hass, old=0, new=1)
        await _report(hass, old=1, new=0)
        await _refresh(hass, entry)
    return {"value": _dump(hass, trim), "waiting": waiting, "control": _dump(hass, ctl)}


def _with(lang: str, trim: dict[str, Any] | None, ctl: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    case = _case(lang, **extra)
    for key, st in (("recommended_lwt_trim", trim), ("control", ctl)):
        if st is None:
            continue
        eid = next(k for k, v in case["entities"].items() if v["translation_key"] == key)
        case["states"][eid] = {**st, "entity_id": eid}
    return case


CLICKS = r"""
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
  const out = { calls: [] };
  let fail = false;
  const hass = { states: c.states, entities: c.entities, language: 'en', user: { is_admin: true },
    callService: async (d, s, data) => { out.calls.push([d, s, data]); if (fail) throw new Error('boom'); } };
  const card = { _ui: {}, _hass: hass, _sig: 1, _draw() {},
    _lastModel: P.data.buildModel(hass, {}, { samples: [], spans: {} }, Date.parse(c.now) / 1000, '3h'), _ctlEntry: () => 'entry1' };
  const el = { getAttribute: () => null };
  await P.control.click(card, el, 'fc-on');
  card._ctlEntry = null;
  await P.control.click(card, el, 'fc-off');
  fail = true;
  await P.control.click(card, el, 'fc-on');
  out.fail = card._ui.fcMsg; out.busy = card._ui.fcBusy;
  hass.user = { is_admin: false }; card._ui.fcMsg = null;
  await P.control.click(card, el, 'fc-on');
  out.admin = card._ui.fcMsg;
  hass.user = {}; card._ui.fcMsg = null;
  await P.control.click(card, el, 'fc-on');
  out.noAdminProof = card._ui.fcMsg;
  out.none = P.control.forecast({ trim: null }, P.control.T.en, P.render.makeFmt('en'), {});
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, c] of Object.entries(D.cases)) {
    const p = await b.newPage({ viewport: { width: 440, height: 900 }, deviceScaleFactor: 2, colorScheme: c.dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const bg = c.dark ? '#111' : '#fafafa', fg = c.dark ? '#e1e1e1' : '#212121', card = c.dark ? '#1c1c1c' : '#fff';
    await p.setContent(`<html><body style="margin:0;padding:10px;background:${bg};font-family:Roboto,Arial,sans-serif;--primary-text-color:${fg};`
      + `--secondary-text-color:${c.dark ? '#9e9e9e' : '#727272'};--card-background-color:${card};--secondary-background-color:${c.dark ? '#282828' : '#f3f3f3'};`
      + `--divider-color:${c.dark ? '#333' : '#e0e0e0'}"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block';"
      + "this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; this.style.color='var(--primary-text-color)'; } });" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    const res = await p.evaluate(async (c) => {
      const N = Date.parse(c.now); Date.now = () => N;
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: 'control', language: c.lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang }, user: { is_admin: true },
        callWS: async () => ({}), callService: async (d, s, data) => { (window.__calls = window.__calls || []).push([d, s, data]); } };
      const wait = () => new Promise((res) => setTimeout(res, 60));
      await wait();
      const q = (s) => el.shadowRoot.querySelector(s);
      const r = { fc: q('.fc') ? q('.fc').dataset.fc : null, text: q('.fc') ? q('.fc').textContent : '' };
      r.width = el.shadowRoot.querySelector('ha-card').scrollWidth <= el.getBoundingClientRect().width + 1;
      return r;
    }, c);
    await p.evaluate(() => { const el = document.querySelector('daikin-efficiency-card'); const fc = el.shadowRoot.querySelector('.fc'); if (fc) fc.scrollIntoView(); });
    await p.screenshot({ path: D.shots + '/' + name + '.png', fullPage: true });
    if (c.click) {
      await p.evaluate(async () => {
        const el = document.querySelector('daikin-efficiency-card');
        el.shadowRoot.querySelector('[data-act^="fc-"]').click(); await new Promise((r) => setTimeout(r, 60));
      });
      res.calls = await p.evaluate(() => window.__calls || []);
    }
    if (name === "en") {
      await p.evaluate(()=>{const el=document.querySelector('daikin-efficiency-card'); el.hass={...el.hass,user:{id:'guest',is_admin:false}};});
      if(await p.locator('[data-act^="fc-"]').count()) throw new Error('guest retains forecast controls after account switch');
      await p.evaluate(()=>{const el=document.querySelector('daikin-efficiency-card'); el.hass={...el.hass,user:{id:'admin',is_admin:true}};});
      if(!await p.locator('[data-act^="fc-"]').count()) throw new Error('administrator controls not restored');
    }
    res.errors = errors;
    out[name] = res;
    await p.close();
  }
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.mark.timeout(600)
async def test_forecast_advice_on_the_control_tab(hass: HomeAssistant) -> None:
    st = await _states(hass)
    v = st["value"]
    assert int(v["state"]) >= 1 and v["attributes"]["enabled"] is True
    assert st["waiting"]["state"] == "unknown" and st["waiting"]["attributes"]["reason_unknown"] in lt.REASONS
    assert st["control"]["attributes"]["shadow"]["steps"] == 2

    # ---------- Node: EN / NL / FR / IT ----------
    cases = {lang: _with(lang, v, st["control"]) for lang in LANGS}
    cases["guest"] = {**cases["en"], "user": {"is_admin": False}}
    cases["unknown_user"] = {**cases["en"], "user": {}}
    cases["waiting"] = _with("en", st["waiting"], st["control"])
    cases["off"] = _case("en")                                    # the fixture: option off, no blueprint
    cases["busy"] = _with("en", v, st["control"], ui={"fcBusy": True, "fcMsg": "Not changed: boom"})
    cases["held"] = _with("en", {**v, "state": "0", "attributes": {**v["attributes"], "held_by": "dhw", "confidence": None,
                                                                   "drivers": {}}}, None)
    html = {k: r["html"]["control"] for k, r in _run(cases)["cases"].items()}
    for k, h in html.items():
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(h)), k
    en = _text(html["en"])
    val = int(v["state"])
    assert f"Advice: +{val} K on the water temperature from now (next 6 h)" in en
    assert "Colder ahead" in en and "Confidence 100 %" in en and "Shadow mode: nothing follows this advice yet" in en
    assert "Last 7 days: 1 of 2 trim steps went the way the advice said, 1 the other way." in en
    assert 'data-act="fc-off"' in html["en"] and 'data-fc="on"' in html["en"]
    assert 'data-act="fc-off"' not in html["guest"] and 'data-act="fc-off"' not in html["unknown_user"]
    assert "Only an administrator can change this" in _text(html["guest"])
    assert "No advice yet:" in _text(html["waiting"])
    off = _text(html["off"])
    assert 'data-fc="off"' in html["off"] and "Turn on (advice only)" in off and "nothing changes on the heat pump" in off
    assert "Working…" in _text(html["busy"]) and "Not changed: boom" in _text(html["busy"])
    held = _text(html["held"])
    assert "keep the water as it is" in held and "Kept while hot water." in held and "No trim step to compare yet" in held
    words = {"nl": ("Voorspellend correctie-advies", "Kouder op komst"), "fr": ("Conseil de correction prévisionnel", "Plus froid à venir"),
             "it": ("Consiglio di correzione previsionale", "Più freddo in arrivo")}
    for lang, (title, drv) in words.items():
        t = _text(html[lang])
        assert title in t and drv in t and "Shadow mode" not in t and "Colder ahead" not in t, lang

    # ---------- Node: the on / off button ----------
    r = _node(CLICKS, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "case": cases["en"]})
    assert r["calls"][0] == ["daikin_cycle_ml", "set_card_settings", {
        "card": "efficiency", "settings": {"lwt_trim_forecast": "advise"}, "entry_id": "entry1"}]
    assert r["calls"][1][2] == {"card": "efficiency", "settings": {"lwt_trim_forecast": "off"}}
    assert r["fail"] == "Not changed: boom" and r["busy"] is False
    assert len(r["calls"]) == 3 and r["admin"] == "Not changed: Only an administrator can change this."
    assert r["noAdminProof"] == "Not changed: Only an administrator can change this."
    assert r["none"] == ""

    # ---------- Chromium: the element, the button, screenshots ----------
    SHOTS.mkdir(exist_ok=True)
    shots = {"en_on": {**cases["en"], "click": True}, "nl_on": cases["nl"],
             "en_off": {**cases["off"], "click": True}, "dark_on": {**cases["en"], "dark": True}}
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "cases": shots, "shots": str(SHOTS)})
    for name, res in br.items():
        assert res["errors"] == [] and res["width"], (name, res)
    assert br["en_on"]["fc"] == "on" and br["en_off"]["fc"] == "off"
    assert br["en_on"]["calls"] == [["daikin_cycle_ml", "set_card_settings",      # PR 2: the first button
                                     {"card": "efficiency", "settings": {"lwt_trim_forecast": "follow"}}]]
    assert br["en_off"]["calls"][0][2]["settings"] == {"lwt_trim_forecast": "advise"}
    assert "Advice: +" in br["en_on"]["text"] and "Advies: +" in br["nl_on"]["text"]
