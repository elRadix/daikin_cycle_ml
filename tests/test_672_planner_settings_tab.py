"""#672 Phase 3: the Planner card's Settings tab.

The fields come from the real integration (R397): get_card_setup of the
planner card in EN / NL / FR / IT, asked while the #652 card fixture is
loaded. Node renders the tab (profiles, band preview, draft, read-only
for non-admins, errors); Chromium drives the element with a recorded
callWS: profile -> preview -> one save, a failed save keeps the draft,
cancel, typing, and screenshots at 336 / 390 / 1100 px (R402).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from tests import test_652_planner_card as card
from tests.test_643_cost import _wire
from tests.test_native_cards_responsive import _playwright

DOMAIN = "daikin_cycle_ml"


async def _base(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], dict[str, Any]]:
    """The card states plus get_card_setup('planner') per language, from the loaded integration."""
    setup: dict[str, Any] = {}

    async def hook(c: Any) -> None:
        for lang in card.LANGS:
            setup[lang] = await hass.services.async_call(
                DOMAIN, "get_card_setup", {"card": "planner", "language": lang, "entry_id": c.config_entry.entry_id},
                blocking=True, return_response=True)

    base = await card._states(hass, monkeypatch, hook=hook, before=lambda c: _wire(c, monkeypatch))
    return base, setup


RUNNER = r"""
const fs = require('fs'), vm = require('vm');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Math, Date, JSON, Object, Array, Number, String, Set, Map, Intl, isNaN, parseInt, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {}, setTimeout,
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinPlannerCardParts, M = P.model, S = P.settings;
const out = { i18n: S.I18N, tags: Object.keys(ctx.customElements._d), html: {}, changes: {} };
const pid = Object.keys(D.base.entities).find((k) => D.base.entities[k].translation_key === 'plan');
const clock = D.base.states[pid].attributes.ts + 60;
const draw = (lang, stg, admin) => {
  const hass = { states: D.base.states, entities: D.base.entities, config: D.base.config, language: lang, locale: { language: lang },
    user: { is_admin: admin !== false } };
  const m = M.buildModel(hass, {}, { tab: 'settings', clock });
  m.stg = stg;
  return { html: P.render.render(m), tabs: m.tabs, v: S.model(m) };
};
for (const lang of Object.keys(D.setup)) out.html[lang] = draw(lang, { draft: {}, data: D.setup[lang] }).html;
const en = D.setup.en, f = en.fields;
const sav = draw('en', { draft: S.profileDraft(f, 'savings'), data: en });
out.savings = { html: sav.html, profile: sav.v.profile, dirty: sav.v.dirty, after: sav.v.after, before: sav.v.before };
out.changes.savings = S.changes(f, S.profileDraft(f, 'savings'));
out.changes.reset = S.changes(f, S.defaultsDraft(f));
out.changes.none = S.changes(f, {});
out.changes.typed = S.changes(f, { plan_preheat_k: '1.5', price_factor: 'x', weather_entity: ' weather.home ' });
const cust = draw('en', { draft: { plan_preheat_k: '2.5' }, data: en });
out.custom = { profile: cust.v.profile, html: cust.html };
out.readonly = draw('nl', { draft: {}, data: D.setup.nl }, false).html;
out.loading = draw('en', { draft: {} }).html;
out.error = draw('fr', { draft: {}, error: 'Indisponible : boom' }).html;
out.failed = draw('en', { draft: S.profileDraft(f, 'comfort'), data: en, msg: 'Not saved: x. Your changes are kept.', err: true }).html;
out.busy = draw('en', { draft: {}, data: en, busy: true }).html;
out.tabs = sav.tabs;
const bad = { price_factor: 'x', battery_target_hour: '7.5', capacity_limit_kw: '99', weather_entity: 'weather.nope',
  energy_import_price: 'nope', solar_share: 'other', plan_coast_k: '' };
const inv = draw('en', { draft: bad, data: en });
out.invalid = { errs: inv.v.errs, html: inv.html, nl: draw('nl', { draft: bad, data: D.setup.nl }).v.errs };
const set = { plan_preheat_k: 2, plan_coast_k: null };
const after = JSON.parse(JSON.stringify(f)).map((x) => (x.key === 'plan_preheat_k' ? Object.assign(x, { value: 2, set: true }) : x));
out.applied = [S.applied(f, set), S.applied(after, set), S.applied(after, { nope: 1 })];
out.profiles = [S.profileOf(0.5, 0), S.profileOf(1, 0.5), S.profileOf(2, 1), S.profileOf(1.5, 0.5)];
process.stdout.write(JSON.stringify(out));
"""


def _node(base: dict[str, Any], setup: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base, "setup": setup}))
    assert proc.returncode == 0, proc.stderr
    out: dict[str, Any] = json.loads(proc.stdout)
    return out


async def test_settings_tab_under_node(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base, setup = await _base(hass, monkeypatch)
    if os.environ.get("DCML_DUMP_PLANNER"):                    # opt-in: the states for tools/render_card_gifs.py
        with open(os.environ["DCML_DUMP_PLANNER"], "w", encoding="utf-8") as fh:
            json.dump({**base, "now_ts": card._clock(base), "setup": setup}, fh)
    keys = {f["key"] for f in setup["en"]["fields"]}
    assert {"plan_preheat_k", "plan_coast_k", "energy_import_price", "capacity_limit_kw", "weather_entity"} <= keys
    out = _node(base, setup)
    for k in card.LANGS:                                         # every text in every language
        assert set(out["i18n"][k]) == set(out["i18n"]["en"]), k
        for sub in ("g", "prof"):
            assert set(out["i18n"][k][sub]) == set(out["i18n"]["en"][sub]), (k, sub)
    assert out["tabs"][-1] == "control"
    t = card._text(out["html"]["en"])
    assert "+2 K / −1 K" in t and "Comfort range" in t and "Electricity price" in t and "Solar and battery" in t and "Grid peak" in t
    assert 'aria-checked="true" data-stp="balanced"' in out["html"]["en"]
    assert "Now Room band: 20.0 °C – 21.5 °C" in t and "target 20.5 °C" in t and "After saving" not in t
    assert "Preheat above the target (K)" in t and "Cool below the target (K)" in t      # labels from the integration
    assert "Information only" in t and "never limits the heat pump" in t
    assert t.index("Connections") < t.index("Sensors") < t.index("Comfort range") < t.index("Reset to defaults")
    assert "Solar forecast" in t and "Weather source" in t
    assert 'data-settings-disclosure="advanced">' in out["html"]["en"]
    for key in ("s-grid", "s-sensors"):                           # a value that is wrong opens its own fold
        assert re.search(rf'data-dp-fold="{key}"[^>]* open', out["invalid"]["html"]), key
    assert "Read-only here: the hot-water setpoint" in t and "Unsaved changes" not in t
    assert 'data-st="save"' in out["html"]["en"] and 'data-st="cancel" disabled' in out["html"]["en"]
    nl = card._text(out["html"]["nl"])
    assert "Comfortgrenzen" in nl and "Gebalanceerd" in nl and "Kamerband: 20,0 °C – 21,5 °C" in nl
    assert setup["nl"]["fields"][0]["label"] in nl                                       # Dutch labels from the integration
    assert "Confort maximal" in card._text(out["html"]["fr"]) and "Massimo risparmio" in card._text(out["html"]["it"])
    # a profile only fills the draft: the preview shows the band before and after
    s = out["savings"]
    assert s["profile"] == "savings" and s["dirty"] is True and s["after"] == [2, 1] and s["before"] == [1, 0.5]
    st = card._text(s["html"])
    assert "After saving Room band: 19.5 °C – 22.5 °C" in st and "● Unsaved changes" in st
    assert 'aria-checked="true" data-stp="savings"' in s["html"]
    assert out["changes"]["savings"] == {"plan_preheat_k": 2, "plan_coast_k": 1}
    assert out["changes"]["none"] == {} and out["changes"]["reset"] == {}                 # defaults in use: reset saves nothing
    assert out["changes"]["typed"] == {"plan_preheat_k": 1.5, "weather_entity": "weather.home"}   # junk number ignored
    assert out["custom"]["profile"] == "custom" and 'aria-checked="true" data-stp="custom"' in out["custom"]["html"]
    assert out["profiles"] == ["comfort", "balanced", "savings", "custom"]
    # non-admin: the values in use, nothing to press
    ro = out["readonly"]
    assert "Alleen een beheerder" in card._text(ro) and 'data-st="save"' not in ro
    assert ro.count(" disabled>") + ro.count(" disabled ") >= len(setup["nl"]["fields"])
    assert "Loading…" in card._text(out["loading"])
    assert 'role="alert">Indisponible : boom' in out["error"] and 'data-st="retry"' in out["error"]
    assert 'class="smsg err"' in out["failed"] and "Your changes are kept" in out["failed"]
    assert 'aria-checked="true" data-stp="comfort"' in out["failed"]                    # the draft survives the error
    e = out["invalid"]["errs"]                                   # every wrong value named at its field
    assert e == {"price_factor": "Enter a number.", "battery_target_hour": "In steps of 1.", "capacity_limit_kw": "Between 1 and 25.",
                 "weather_entity": "weather.nope is not in Home Assistant.", "energy_import_price": "A sensor.… entity id.",
                 "solar_share": "Pick one of the options."}, e
    assert out["invalid"]["nl"]["capacity_limit_kw"] == "Tussen 1 en 25." and out["invalid"]["nl"]["battery_target_hour"] == "In stappen van 1."
    assert out["invalid"]["html"].count('aria-invalid="true"') == 6 and 'id="stf-capacity_limit_kw-e" role="alert">Between 1 and 25.' in out["invalid"]["html"]
    assert out["applied"] == [False, True, False]                   # the reload confirms the saved values
    h = out["html"]["en"]                                         # the band as sliders with their value
    assert 'type="range" data-sf="plan_preheat_k" min="0" max="3" step="0.5" value="1" aria-valuetext="1 K"' in h
    assert '<output for="stf-plan_coast_k">0.5 K</output>' in h
    assert "Saving…" in out["busy"] and 'data-st="save" disabled' in out["busy"]


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang, admin] of [['phone320', 336, false, 'fr', true], ['phone', 390, false, 'en', true],
                                              ['desktop', 1100, true, 'nl', true], ['user', 390, false, 'it', false],
                                              ['unknown', 390, false, 'en', null]]) {
    const p = await b.newPage({ viewport: { width: w, height: 1600 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    await p.clock.setFixedTime(new Date(D.clock * 1000));
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of [D.setup].concat(D.files)) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (args) => {
      const [B, S, lang, admin] = args;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const calls = []; let fail = true;
      /* like the integration: a saved setting shows up in the next get_card_setup */
      const resp = JSON.parse(JSON.stringify(S[lang]));
      const apply = (set) => resp.fields.forEach((f) => { if (f.key in set) { f.set = set[f.key] !== null; f.value = set[f.key] === null ? f.default : set[f.key]; } });
      window.DaikinPlannerCardParts.settings.RELOAD_MS.splice(0, 99, 150, 30, 30);
      const el = document.createElement('daikin-planner-card'); el.setConfig({ language: lang, default_tab: 'today' });
      document.getElementById('c').appendChild(el);
      el.hass = { states: B.states, entities: B.entities, devices: B.devices, config: B.config, language: lang, locale: { language: lang },
        user: admin === null ? {} : {is_admin: admin}, callWS: async (m) => {
          if (m.service === 'get_card_setup') { calls.push(['get', m.service_data]); await new Promise((r) => setTimeout(r, 20)); return { response: JSON.parse(JSON.stringify(resp)) }; }
          if (m.service === 'set_card_settings') {
            calls.push(['set', m.service_data]); await new Promise((r) => setTimeout(r, 40));
            if (fail) { fail = false; throw { message: 'boom' }; }
            apply(m.service_data.settings);
            return { response: { changed: Object.keys(m.service_data.settings) } };
          }
          return { response: null };
        } };
      await wait(400);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const before = { tab: q('.tab.on')?.dataset.tab, diagnosticsHidden: !q('[data-diag="save"]').offsetParent };
      q('[data-planner-settings]').click(); await wait(60);
      const res = { fits: fits(), calls, before, tab: q('.dp-gear[aria-expanded=true]') ? 'settings' : null };
      res.gets0 = calls.filter((c) => c[0] === 'get').length;     /* the tab and the Setup bar share one request */
      res.bar = R.querySelector('[data-planner-settings]').getAttribute('aria-label');
      res.footerSetup = !!R.querySelector('.dsb [data-ds="toggle"]');
      res.inputs = new Set(Array.from(R.querySelectorAll('[data-sf]')).map((x) => x.getAttribute('data-sf'))).size;
      res.ranges = R.querySelectorAll('input[type=range][data-sf]').length;
      res.disabled = new Set(Array.from(R.querySelectorAll('[data-sf]:disabled')).map((x) => x.getAttribute('data-sf'))).size;
      res.minH = Math.min(...Array.from(R.querySelectorAll('.pc2, .btn')).map((x) => x.getBoundingClientRect().height));
      if (!admin) { res.save = !!q('[data-st="save"]'); return res; }
      /* a value out of range: marked at the field, Save sends nothing and moves the focus there */
      const cap = q('[data-sf="capacity_limit_kw"]'); cap.value = '99';
      cap.dispatchEvent(new Event('change', { bubbles: true, composed: true })); await wait(30);
      res.invalid = { aria: q('[data-sf="capacity_limit_kw"]').getAttribute('aria-invalid'), text: q('.sf.bad .fe') && q('.sf.bad .fe').textContent };
      q('[data-st="save"]').click(); await wait(30);
      res.invalid.msg = q('.smsg.err') && q('.smsg.err').textContent;
      res.invalid.focus = R.activeElement && R.activeElement.getAttribute('data-sf');
      res.invalid.sets = calls.filter((c) => c[0] === 'set').length;
      q('[data-st="cancel"]').click(); await wait(30);
      q('[data-stp="savings"]').click(); await wait(30);
      res.after = !!q('.bb.b1'); res.dirty = !!q('.dirty');
      q('[data-st="save"]').click(); q('[data-st="save"]').click(); await wait(10);
      res.busy = q('[data-st="save"]').disabled;
      await wait(80);
      res.failed = q('.smsg.err') ? q('.smsg.err').textContent : null;
      res.kept = q('[data-stp="savings"]').getAttribute('aria-checked');
      q('[data-st="save"]').click(); await wait(90);                /* sent; now waiting for the reload */
      res.held = { text: q('.smsg.ok') && q('.smsg.ok').textContent, save: q('[data-st="save"]').disabled,
        fields: new Set(Array.from(R.querySelectorAll('[data-sf]:disabled')).map((x) => x.getAttribute('data-sf'))).size, prof: q('[data-stp="comfort"]').disabled };
      q('[data-st="save"]').click(); q('[data-stp="comfort"]').click(); await wait(400);
      res.ok = q('.smsg.ok') ? q('.smsg.ok').textContent : null;
      res.clean = !q('.dirty');
      res.now = q('[aria-checked="true"]').getAttribute('data-stp');   /* the reloaded values */
      const inp = q('[data-sf="plan_coast_k"]'); inp.focus(); inp.value = '1.5';
      inp.dispatchEvent(new Event('input', { bubbles: true, composed: true })); await wait(30);
      res.typedKeep = inp.value === '1.5' && R.activeElement === inp;
      res.live = q('.sf.ch output') && q('.sf.ch output').textContent;
      inp.dispatchEvent(new Event('change', { bubbles: true, composed: true })); await wait(30);
      res.typed = { dirty: !!q('.dirty'), profile: q('[aria-checked="true"]').getAttribute('data-stp'), value: q('[data-sf="plan_coast_k"]').value };
      q('[data-st="cancel"]').click(); await wait(30);
      res.cancelled = !q('.dirty') && q('[aria-checked="true"]').getAttribute('data-stp');
      q('[data-st="reset"]').click(); await wait(30);
      res.reset = !!q('.dirty') && q('[aria-checked="true"]').getAttribute('data-stp');
      q('[data-st="cancel"]').click(); await wait(30);
      /* Save one tariff adjustment through the same form. A cancelled edit must not be sent,
         and both the tariff and the saved comfort preset must survive a fresh card instance. */
      const price = q('[data-sf="price_adder"]');
      const storedBefore = resp.fields.find(x => x.key === "price_adder").value;
      price.value = '0.035';
      price.dispatchEvent(new Event('input',{bubbles:true,composed:true}));
      price.dispatchEvent(new Event('change',{bubbles:true,composed:true})); await wait(25);
      q('[data-st="cancel"]').click(); await wait(25);
      res.tariffCancel = {field:q('[data-sf="price_adder"]').value, stored:resp.fields.find(x => x.key === "price_adder").value,
        noChange:resp.fields.find(x => x.key === "price_adder").value === storedBefore, sends:calls.filter(c=>c[0]==='set').length};
      q('[data-sf="price_adder"]').value = '0.025';
      q('[data-sf="price_adder"]').dispatchEvent(new Event('input',{bubbles:true,composed:true}));
      q('[data-sf="price_adder"]').dispatchEvent(new Event('change',{bubbles:true,composed:true})); await wait(25);
      q('[data-st="save"]').click(); q('[data-st="save"]').click();
      // The mock updates its store before the card receives the reload response.
      // Wait for that response and redraw even on a busy mobile renderer.
      for (let attempt = 0; attempt < 120 && (q('.dirty') || q('[data-st="save"]').disabled); attempt++) {
        await wait(25);
      }
      res.tariffSaved = {field:q('[data-sf="price_adder"]').value, stored:resp.fields.find(x => x.key === "price_adder").value,
        profile:q('[aria-checked="true"]').getAttribute('data-stp'), clean:!q('.dirty')};
      const remount=document.createElement('daikin-planner-card'); remount.setConfig({language:lang});
      document.getElementById('c').appendChild(remount); remount.hass=el.hass; await wait(80);
      remount.shadowRoot.querySelector('[data-planner-settings]').click(); await wait(80);
      res.fresh={tariff:remount.shadowRoot.querySelector('[data-sf="price_adder"]').value,
        preheat:remount.shadowRoot.querySelector('[data-sf="plan_preheat_k"]').value,
        coast:remount.shadowRoot.querySelector('[data-sf="plan_coast_k"]').value};
      remount.remove();
      /* Settings has one form plus inline diagnostics; nothing in the card footer. */
      q('[data-tab="today"]').click(); await wait(30);
      res.closed = !q('[data-diag="save"]').offsetParent;
      R.querySelector('[data-planner-settings]').click(); await wait(60);
      res.panelForm = R.querySelectorAll('.dsp [data-sf]').length;
      res.diagShown = !!q('[data-diag="save"]').offsetParent;
      res.linked = q('.dp-gear[aria-expanded=true]') ? 'settings' : null;
      res.fits2 = fits();
      return res;
    }, [D.base, D.resp, lang, admin]);
    out[name].errors = errors;
    await p.evaluate(() => { const R = document.querySelector('daikin-planner-card').shadowRoot; if (R.activeElement) R.activeElement.blur(); });
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-settings.png' });
    if (name === 'phone') {
      await p.evaluate(() => document.querySelector('daikin-planner-card').shadowRoot.querySelector('[data-stp="savings"]').click());
      await p.waitForTimeout(40);
      await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/phone-settings-draft.png' });
    }
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_settings_tab_in_chromium(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base, setup = await _base(hass, monkeypatch)
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=240, check=False,
                          input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "setup": str(card.FRONT / "dcm-setup.js"),
                                            "base": base, "resp": setup, "shots": str(shots), "clock": card._clock(base)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    entry = next(iter(base["devices"].values()))["config_entry_id"]
    for name, r in out.items():
        assert r["errors"] == [] and r["fits"] and r["tab"] == "settings", (name, r)
        assert r["calls"][0] == ["get", {"card": "planner", "language": {"phone320": "fr", "phone": "en", "desktop": "nl", "user": "it", "unknown": "en"}[name],
                                         "entry_id": entry}], (name, r)
        assert r["before"] == {"tab": "today", "diagnosticsHidden": True}, (name, r)
        assert r["inputs"] == len(setup["en"]["fields"]) and r["minH"] >= 44, (name, r)
        if name in {"user", "unknown"}:                          # read-only: no admin or not yet known
            assert r["disabled"] == r["inputs"] and r["save"] is False and all(c[0] == "get" for c in r["calls"]), r   # the Setup bar asks too
            continue
        assert r["gets0"] == 1 and r["ranges"] == 2, (name, r)
        assert r["disabled"] == 0 and r["after"] and r["dirty"] and r["busy"], (name, r)
        assert r["invalid"]["aria"] == "true" and r["invalid"]["text"] and r["invalid"]["msg"], (name, r)
        assert r["invalid"]["focus"] == "capacity_limit_kw" and r["invalid"]["sets"] == 0, (name, r)   # nothing sent
        sets = [c for c in r["calls"] if c[0] == "set"]
        assert len(sets) == 3, (name, r)               # failed comfort write, successful retry, and one tariff write
        comfort = {"card": "planner", "settings": {"plan_preheat_k": 2, "plan_coast_k": 1}, "entry_id": entry}
        assert sets[0][1] == sets[1][1] == comfort
        assert sets[2][1] == {"card": "planner", "settings": {"price_adder": 0.025}, "entry_id": entry}
        assert r["tariffCancel"]["noChange"] and r["tariffCancel"]["sends"] == 2
        assert r["tariffCancel"]["field"] != "0.035"
        assert r["tariffSaved"] == {"field": "0.025", "stored": 0.025, "profile": "savings", "clean": True}
        assert r["fresh"] == {"tariff": "0.025", "preheat": "2", "coast": "1"}
        assert "boom" in r["failed"] and r["kept"] == "true", (name, r)       # a failed save keeps the draft
        held = r["held"]                                # the form is held until the reload confirms the values
        assert held["text"] and held["save"] and held["prof"] and held["fields"] == r["inputs"], (name, r)
        assert r["ok"] and r["clean"] and r["now"] == "savings", (name, r)
        assert r["typedKeep"] and r["live"] == {"phone320": "1,5 K", "desktop": "1,5 K"}.get(name, "1.5 K"), (name, r)
        assert r["typed"]["dirty"] and r["typed"]["value"] == "1.5" and r["typed"]["profile"] == "custom", (name, r)
        assert r["cancelled"] == "savings" and r["reset"] == "balanced" and r["fits2"], (name, r)
        assert r["panelForm"] == 0 and r["linked"] == "settings" and r["closed"] and r["diagShown"], (name, r)
    assert out["phone"]["bar"] == "Settings" and out["desktop"]["bar"] == "Instellingen"
    assert all(not case["footerSetup"] for case in out.values())


async def test_automatic_price_source_visible_without_override(hass, monkeypatch):
    setup: dict[str, Any] = {}

    async def hook(c: Any) -> None:
        c.energy_setup["lines"]["weather"] = {"status": "found", "entity": "weather.fixture"}
        c.energy_setup["lines"]["export_price"] = {"status": "found", "entity": "sensor.fixture_export"}
        for lang in card.LANGS:
            setup[lang] = await hass.services.async_call(
                DOMAIN, "get_card_setup", {"card": "planner", "language": lang, "entry_id": c.config_entry.entry_id},
                blocking=True, return_response=True)

    base = await card._states(hass, monkeypatch, hook=hook, before=lambda c: _wire(c, monkeypatch))
    field = next(f for f in setup["en"]["fields"] if f["key"] == "energy_import_price")
    assert not field["value"]
    assert field["selected_source"].startswith("sensor.")
    out = _node(base, setup)
    for lang in card.LANGS:
        assert field["selected_source"] in out["html"][lang]
        assert "sensor.fixture_export" in out["html"][lang]
        assert "weather.fixture" in out["html"][lang]
        assert out["i18n"][lang]["source_detected"] in out["html"][lang]
    assert not out["changes"]["none"]


async def test_zonneplan_provider_sources_are_local_and_unselected(hass, monkeypatch):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="zonneplan_one")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    contract = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("zonneplan_one", "fixture_contract")})
    foreign = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("zonneplan_one", "other_contract")})
    for key in ("current_quarter_hourly_electricity_tariff", "current_return_price", "state_of_charge", "charge_point_power"):
        registry.async_get_or_create("sensor", "zonneplan_one", key, translation_key=key,
                                     device_id=contract.id, config_entry=entry, suggested_object_id="provider_" + key)
        registry.async_get_or_create("sensor", "zonneplan_one", key + "_other", translation_key=key,
                                     device_id=foreign.id, config_entry=entry, suggested_object_id="foreign_" + key)
    setup: dict[str, Any] = {}

    async def hook(c: Any) -> None:
        # Only the actual configured contract is an authority for disclosure;
        # the source remains an automatic Energy-dashboard choice, not an override.
        c.energy_setup["lines"]["import_price"] = {"status": "found", "entity": "sensor.provider_current_quarter_hourly_electricity_tariff"}
        for lang in card.LANGS:
            setup[lang] = await hass.services.async_call(
                DOMAIN, "get_card_setup", {"card": "planner", "language": lang, "entry_id": c.config_entry.entry_id},
                blocking=True, return_response=True)

    base = await card._states(hass, monkeypatch, hook=hook, before=lambda c: _wire(c, monkeypatch))
    rules = setup["en"]["rules"]
    assert rules["zonneplan_sources"]["import_quarter"] == ["sensor.provider_current_quarter_hourly_electricity_tariff"]
    assert not next(f for f in setup["en"]["fields"] if f["key"] == "energy_import_price")["value"]
    out = _node(base, setup)
    for lang in card.LANGS:
        html = out["html"][lang]
        assert 'data-settings-disclosure="zonneplan"' in html
        assert 'data-zonneplan-role="import_quarter"' in html
        assert 'data-zonneplan-role="export_estimate"' in html
        assert 'data-zonneplan-role="battery_soc"' in html
        assert 'data-zonneplan-role="ev_power"' in html
        assert "sensor.foreign_" not in html
    assert out["changes"]["none"] == {}


def test_planner_settings_share_connection_scope_and_retire_late_reply() -> None:
    """The planner and shared Setup must have identical connection generations."""
    proc = subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict'), fs = require('node:fs');
const files = JSON.parse(fs.readFileSync(0, 'utf8'));
global.window = {}; for (const file of files) require(file);
const S = window.DaikinPlannerCardParts.settings, setup = window.DcmSetup;
(async () => {
  const data = {entry_id:'entry', fields:[{key:'x', value:1}]};
  let gets = 0;
  const hass = {connected:true,user:{id:'u',is_admin:true},callWS:async()=>{gets++;return {response:data};}};
  const card = {_hass:hass,_m:{lang:'en'},_draw(){},_setup:{state:{entry:'entry',actor:JSON.stringify(['u',true,false]),lang:'en',data}}};
  S.ensure(card,'entry'); assert.equal(gets,0); assert.equal(card._stg.data,data);
  card._hass={...hass,connected:false}; S.ensure(card,'entry');
  assert.equal(card._stg.data,undefined); await S.load(card,'entry'); assert.equal(gets,0);
  card._hass=hass; card._setup.state={entry:'entry',actor:setup.permissionKey(hass),lang:'en',data};
  S.ensure(card,'entry'); assert.equal(card._stg.data,data); assert.equal(gets,0);
  let resolve;
  card._setup=null; card._hass={...hass,user:{id:'other',is_admin:true},callWS:()=>new Promise(r=>resolve=r)};
  const late=S.load(card,'entry'); card._hass={...card._hass,connected:false}; S.ensure(card,'entry');
  resolve({response:data}); await late; assert.equal(card._stg.data,undefined);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""], input=json.dumps([str(card.FRONT / "dcm-setup.js"), str(card.FRONT / "dcm-planner-settings.js")]),
        capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
