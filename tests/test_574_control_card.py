"""#574: the Control tab of the Efficiency card and the "who controls" badge
on every native card (frontend/dcm-efficiency-control.js, dcm-setup.js).

The control sensor is written by the real integration: blueprint instances
are discovered, blueprints report their changes through report_action and a
change by hand is recorded by the tracker. The card is then rendered under
Node in EN / NL / FR / IT and run in Chromium (switches, confirmation,
badge), with screenshots in the temp folder (``dcm-control-shots``).
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _clear_cache, _eid, _fake_component, _refresh  # noqa: F401
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _run, _text
from tests.test_native_cards_responsive import _playwright

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
SHOTS = Path(tempfile.gettempdir()) / "dcm-control-shots"
LANGS = ["en", "nl", "fr", "it"]
NAMES = {"automation.comfort_trim": "Comfort trim", "automation.room_start_stop": "Room start/stop",
         "automation.mild_guard": "Mild guard", "automation.learning_guard": "Learning guard",
         "script.curve_sync": "Curve sync", "number.hp_offset": "LWT offset"}


async def _report(hass: HomeAssistant, auto: str, blueprint: str, kind: str, entity: str, old: Any, new: Any) -> None:
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": auto, "blueprint": blueprint, "version": "1.1.0", "kind": kind, "entity": entity,
        "old": old, "new": new, "cooldown_h": 3, "target": 21, "at_limit": False}, blocking=True, return_response=True)


async def _control_states(hass: HomeAssistant) -> tuple[dict[str, Any], dict[str, Any]]:
    """The control sensor after (1) a step, a guard hold + release, a change
    by hand and (2) the trim hunting: up, down, up, down."""
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "heating_system": "underfloor", "screed_thickness_cm": 8})
    _fake_component(hass, "automation", {
        "automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
        "automation.room_start_stop": "elRadix/room_temp_climate_start_stop.yaml",
        "automation.mild_guard": "elRadix/mild_weather_turnover_guard.yaml",
        "automation.learning_guard": "elRadix/learning_phase_guard.yaml"},
        {"automation.comfort_trim": {"offset_entity": "number.hp_offset"},
         "automation.room_start_stop": {"climate_entity": "climate.hp_room"},
         "automation.mild_guard": {"method": "climate", "control_entity": "climate.hp_room"}})
    _fake_component(hass, "script", {"script.curve_sync": "elRadix/p1p2_curve_sync.yaml"})
    for eid, st in (("automation.comfort_trim", "on"), ("automation.room_start_stop", "on"),
                    ("automation.mild_guard", "on"), ("automation.learning_guard", "off"), ("script.curve_sync", "off")):
        hass.states.async_set(eid, st, {"friendly_name": NAMES[eid]})
    await _report(hass, "automation.comfort_trim", "damped_lwt_comfort_trim", "step", "number.hp_offset", 0, 1)
    await _report(hass, "automation.mild_guard", "mild_weather_turnover_guard", "hold", "select.hp_quiet", "Off", "On")
    await _report(hass, "automation.mild_guard", "mild_weather_turnover_guard", "release", "select.hp_quiet", "On", "Off")
    tracker = control.tracker_of(entry.runtime_data)
    ct.record_change(tracker.state, now=time.time(), entity="number.hp_offset", old=1, new=2, by="user", user_id="u1")
    await _refresh(hass, entry)
    sensor = _eid(hass, entry, "control")
    first = json.loads(json.dumps(hass.states.get(sensor).as_dict(), default=str))
    for old, new in ((1, 0), (0, 1), (1, 0)):
        await _report(hass, "automation.comfort_trim", "damped_lwt_comfort_trim", "step", "number.hp_offset", old, new)
    await _refresh(hass, entry)
    second = json.loads(json.dumps(hass.states.get(sensor).as_dict(), default=str))
    return first, second


def _with_control(lang: str, ctl: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """The localized card fixture with the integration's control sensor and the automations."""
    case = _case(lang, config={"climate_entity": "number.hp_offset"}, **extra)
    eid = next(k for k, v in case["entities"].items() if v["translation_key"] == "control")
    case["states"][eid] = {"entity_id": eid, "state": ctl["state"], "attributes": ctl["attributes"],
                           "last_updated": ctl["last_updated"], "last_changed": ctl["last_changed"]}
    for aid, name in NAMES.items():
        if not aid.startswith("number."):
            on = aid in ctl["attributes"]["blueprints"] and ctl["attributes"]["blueprints"][aid]["enabled"]
            case["states"][aid] = {"entity_id": aid, "state": "on" if on else "off", "attributes": {"friendly_name": name}}
    case["states"]["number.hp_offset"] = {"entity_id": "number.hp_offset", "state": "2", "attributes": {"friendly_name": NAMES["number.hp_offset"]}}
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
const P = win.DaikinEfficiencyCardParts, S = win.DcmSetup, c = D.case;
(async () => {
  const out = { calls: [], ui: [] };
  const hass = { states: c.states, entities: c.entities, language: 'en',
    callService: async (d, s, data) => { out.calls.push([d, s, data]); if (data.automation === 'automation.fail') throw new Error('boom'); } };
  const ids = P.data.resolveEntities(hass, {});
  const card = { _ui: {}, _hass: hass, _sig: 1, _draw() { out.ui.push(JSON.stringify(this._ui)); },
    _lastModel: P.data.buildModel(hass, {}, { samples: [], spans: {} }, Date.parse(c.now) / 1000, '3h'), _ctlEntry: () => 'entry1' };
  const el = (a) => ({ getAttribute: () => a });
  await P.control.click(card, el('automation.mild_guard'), 'bp-on');      /* conflicts: asks first */
  out.ask = card._ui.ctlAsk; out.callsAfterAsk = out.calls.length;
  await P.control.click(card, el(null), 'bp-no'); out.cancel = card._ui.ctlAsk;
  await P.control.click(card, el('automation.mild_guard'), 'bp-on');
  await P.control.click(card, el('automation.mild_guard'), 'bp-yes');
  await P.control.click(card, el('automation.mild_guard'), 'bp-off');
  await P.control.click(card, el('automation.learning_guard'), 'bp-on');       /* no conflict: at once */
  card._ctlEntry = null;
  await P.control.click(card, el('automation.fail'), 'bp-off');
  out.msg = card._ui.ctlMsg; out.busy = card._ui.ctlBusy;
  card._lastModel = null;
  await P.control.click(card, el('automation.x'), 'bp-on');
  const bp = card._lastModel?.ctl?.a?.blueprints || Object.values(c.states).find(x => x.attributes?.blueprints)?.attributes.blueprints || {};
  out.preview = ['automation.mild_guard', 'automation.learning_guard'].map(id => P.control.wouldTurnOff(bp, id));
  out.none = [P.control.level({}), P.control.curveOwner({}), P.control.model(hass, null), P.control.ownerNote({ lang: 'en' })];
  out.noCtl = P.control.render({ lang: 'xx' }, {}, P.render.makeFmt('en'), {});
  /* the badge of the shared Setup bar, every language */
  out.badge = {};
  for (const lang of ['en', 'nl', 'fr', 'it']) out.badge[lang] = S.barHtml(lang, '1', false, {}, S.ctlOf(hass, ids));
  out.badgeOpen = S.barHtml('en', '1', true, {}, S.ctlOf(hass, ids));
  out.ctlEntity = S.ctlEntity(hass, ids); out.ctlNoIds = S.ctlEntity(hass, {});
  out.ctl = S.ctlOf(hass, ids);
  out.noHass = [S.ctlOf(null, ids), S.ctlOf({ states: {}, entities: {} }, {})];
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
      const r = {};
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: c.tab || 'live', language: c.lang });
      document.getElementById('c').appendChild(el);
      el.addEventListener('hass-more-info', (e) => r.more.push(e.detail.entityId));
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang },
        callWS: async () => ({}), callService: async (d, s, data) => { (window.__calls = window.__calls || []).push([d, s, data]); } };
      const wait = () => new Promise((res) => setTimeout(res, 60));
      await wait();
      const q = (s) => el.shadowRoot.querySelector(s);
      r.badge = q('[data-ds="ctl"]') ? q('[data-ds="ctl"]').textContent : null;
      if (c.tab !== 'control') { q('[data-ds="ctl"]').click(); await wait(); }
      r.tab = q('.tab.on').dataset.tab;
      // The onboarding runner also captures Advice, which has no Planner control.
      if (r.tab === 'control') { q('[data-act="bp-planner"]').click(); await wait(); }
      r.rows = el.shadowRoot.querySelectorAll('.bp').length;
      if (c.click) {
        q('[data-bp-row="automation.mild_guard"] [data-act="bp-on"]').click(); await wait();
        r.ask = q('[data-bp-row="automation.mild_guard"] [data-act="bp-yes"]')?.previousElementSibling?.textContent || '';
        r.shotAsk = true;
      }
      r.width = el.shadowRoot.querySelector('ha-card').scrollWidth <= el.getBoundingClientRect().width + 1;
      return r;
    }, c);
    await p.screenshot({ path: D.shots + '/' + name + '.png', fullPage: true });
    if (c.click) {
      await p.evaluate(async () => {
        const el = document.querySelector('daikin-efficiency-card');
        el.shadowRoot.querySelector('[data-act="bp-yes"]').click(); await new Promise((r) => setTimeout(r, 60));
      });
      res.calls = await p.evaluate(() => window.__calls || []);
    }
    res.errors = errors;
    out[name] = res;
    await p.close();
  }
  /* another card: the badge opens the Control sensor (hass-more-info) */
  const p = await b.newPage();
  await p.setContent('<html><body><div id="h"></div></body></html>');
  await p.addScriptTag({ content: fs.readFileSync(D.setup, 'utf8') });
  out.other = await p.evaluate(async (c) => {
    const el = document.createElement('div'); document.body.appendChild(el);
    const sh = el.attachShadow({ mode: 'open' }); const host = document.createElement('div'); const root = document.createElement('div');
    sh.appendChild(host); host.appendChild(root);
    el._hass = { states: c.states, entities: c.entities };
    const more = []; el.addEventListener('hass-more-info', (e) => more.push(e.detail.entityId));
    window.DcmSetup.mount(el, { card: 'reports', version: '1', host, root, info: () => ({ lang: 'nl', ids: {} }), entry: () => null });
    const btn = sh.querySelector('[data-ds="ctl"]'); const text = btn.textContent; btn.click();
    return { text, more };
  }, D.cases.en_control);
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _node(script: str, payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=240, check=False,
                          input=json.dumps(payload))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.timeout(600)
async def test_control_tab_badge_and_switches(hass: HomeAssistant) -> None:
    first, second = await _control_states(hass)
    a = first["attributes"]
    assert first["state"] == "mixed" and a["verdict"] == "stabilizing"
    # #663: start / stop runs with the trim; the guard (same job as start / stop) is paused
    assert a["blueprints"]["automation.room_start_stop"]["verdict"] == "waiting"
    assert a["blueprints"]["automation.mild_guard"]["verdict"] == "blocked"
    assert a["blueprints"]["automation.learning_guard"]["verdict"] == "off"
    assert a["suggestions"]["cooldown_h"] == 4.5                    # underfloor 3.5 + thick screed 1
    assert second["attributes"]["verdict"] == "act"

    # ---------- Node: every tab in EN / NL / FR / IT ----------
    cases = {lang: _with_control(lang, first) for lang in LANGS}
    cases["hunting"] = _with_control("en", second)
    cases["historical_owner"] = _with_control("en", {**first, "attributes": {
        **first["attributes"], "controlled_entities": {}}})
    cases["ask"] = _with_control("en", first, ui={"ctlAsk": "automation.mild_guard", "ctlConflicts": ["automation.room_start_stop"]})
    cases["busy"] = _with_control("en", first, ui={"ctlBusy": "automation.mild_guard", "ctlMsg": "Not changed: boom"})
    base = _case("en")                                            # the generated fixture: no blueprint at all
    out = _run({**cases, "base": base})
    html = {k: v["html"] for k, v in out["cases"].items()}
    assert out["tabs"][-1] == "control"
    for lang in LANGS:
        for tab, h in html[lang].items():
            assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(h)), (lang, tab)
    en = _text(html["en"]["control"])
    assert "Who controls the heat pump: Blueprints + changes by hand" in en
    assert "Still stabilizing" in en and "First 48 h after its first change" in en
    assert "Paused: Room start/stop has control" in en and "Give it control" in en
    assert "Turned off." in en and "Turn on" in en and "Script: runs when you start it." in en
    # #617: the change by hand is in the log, marked on a setting a blueprint controls
    assert "By hand LWT offset 1 → 2" in en and '<li data-log="user" class="watch">' in html["en"]["control"]
    assert "Last: step 0 → 1" in en and "4,5 h" not in en and "4.5 h" in en
    assert "From your home profile (underfloor)." in en and "6.0 °C" in en
    assert re.search(r'data-tab="control">(?:(?!</button>).)*?<i class="tdot watch"', html["en"]["live"])
    assert re.search(r'data-tab="control">(?:(?!</button>).)*?<i class="tdot bad"', html["hunting"]["live"])
    assert "The offset went up and down 3 times in 48 h" in _text(html["hunting"]["control"])
    assert "Needs a change" in _text(html["hunting"]["control"])
    # the advice: no − / + while the trim steers the water
    assert 'data-ctl-owner="1"' in html["en"]["advice"] and "Comfort trim steers the water temperature" in _text(html["en"]["advice"])
    assert "data-ctl-owner" not in html["base"]["advice"]
    assert "data-ctl-owner" not in html["historical_owner"]["advice"]
    assert 'data-act="set-lwt"' in html["historical_owner"]["advice"]
    # the base fixture: the control sensor of an install without blueprints
    assert "Native control" in _text(html["base"]["control"])
    assert "blueprint_import" not in html["base"]["control"]
    assert re.search(r'data-tab="control">(?:(?!</button>|class="tdot).)*?Control</span></button>', html["base"]["live"])
    # turning on asks first; busy and errors
    assert "Turning on Mild guard turns off Room start/stop" in _text(html["ask"]["control"])
    assert 'data-act="bp-yes"' in html["ask"]["control"] and 'data-act="bp-no"' in html["ask"]["control"]
    assert "Working…" in _text(html["busy"]["control"]) and "Not changed: boom" in _text(html["busy"]["control"])
    # the other languages are written out, never English
    words = {"nl": "Wie regelt de warmtepomp", "fr": "Qui pilote la pompe à chaleur", "it": "Chi controlla la pompa di calore"}
    for lang, w in words.items():
        t = _text(html[lang]["control"])
        assert w in t and "Who controls" not in t and "Turn on" not in t, lang

    # ---------- Node: switches and the shared badge ----------
    files = [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]]
    r = _node(CLICKS, {"files": files, "case": cases["en"]})
    assert r["ask"] == "automation.mild_guard" and r["callsAfterAsk"] == 0 and r["cancel"] is None
    assert r["calls"][0] == ["daikin_cycle_ml", "set_blueprint_active", {
        "automation": "automation.mild_guard", "active": True, "turn_off_conflicting": True, "entry_id": "entry1",
        "confirmed_conflicts": ["automation.room_start_stop"]}]
    assert r["calls"][1][2]["automation"] == "automation.mild_guard" and r["calls"][1][2]["active"] is False
    assert r["calls"][2][2] == {"automation": "automation.learning_guard", "active": True, "turn_off_conflicting": False, "entry_id": "entry1"}
    assert "entry_id" not in r["calls"][3][2] and r["msg"] == "Not changed: boom" and r["busy"] is None
    assert r["calls"][4][2]["automation"] == "automation.x"
    # The card uses the backend's scoped conflict list, never a global type table.
    assert r["preview"] == [["automation.room_start_stop"], []]
    assert r["none"] == [None, None, None, ""]
    assert "No automation uses" in r["noCtl"]
    assert "Blueprint + changes by hand" in r["badge"]["en"] and 'class="ctl watch"' in r["badge"]["en"]
    assert "Blueprint + wijzigingen met de hand" in r["badge"]["nl"] and "Blueprint + changements manuels" in r["badge"]["fr"]
    assert "Blueprint + modifiche manuali" in r["badge"]["it"] and 'data-ds="ctl"' not in r["badgeOpen"]
    assert r["ctlEntity"] == r["ctlNoIds"] == "sensor.daikin_cycle_ml_control"
    assert r["ctl"] == {"id": "sensor.daikin_cycle_ml_control", "state": "mixed", "n": 1, "lvl": "watch"}
    assert r["noHass"] == [None, None]
    rb = _node(CLICKS, {"files": files, "case": base})
    assert rb["ctl"] is None and 'data-ds="ctl"' not in rb["badge"]["en"]

    # ---------- Chromium: the element, the switches, screenshots ----------
    SHOTS.mkdir(exist_ok=True)
    shots = {"en_control": {**cases["en"], "tab": "control", "click": True},
             "nl_control": {**cases["nl"], "tab": "control"},
             "dark_hunting": {**cases["hunting"], "tab": "control", "dark": True},
             "en_badge": {**cases["en"], "tab": "live"}}
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": shots, "shots": str(SHOTS)})
    for name, res in br.items():
        if name != "other":
            assert res["errors"] == [] and res["tab"] == "control" and res["rows"] == 5 and res["width"], (name, res)
    assert "Blueprint + changes by hand" in br["en_control"]["badge"]
    assert "Turning on Mild guard turns off Room start/stop" in br["en_control"]["ask"]
    assert br["en_badge"]["tab"] == "control"
    assert br["en_control"]["calls"] == [["daikin_cycle_ml", "set_blueprint_active", {
        "automation": "automation.mild_guard", "active": True, "turn_off_conflicting": True,
        "confirmed_conflicts": ["automation.room_start_stop"]}]]
    assert "Blueprint + wijzigingen met de hand" in br["other"]["text"]
    assert br["other"]["more"] == ["sensor.daikin_cycle_ml_control"]
