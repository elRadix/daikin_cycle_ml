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
    keys = {f["key"] for f in setup["en"]["fields"]}
    assert {"plan_preheat_k", "plan_coast_k", "energy_import_price", "capacity_limit_kw", "weather_entity"} <= keys
    out = _node(base, setup)
    for k in card.LANGS:                                         # every text in every language
        assert set(out["i18n"][k]) == set(out["i18n"]["en"]), k
        for sub in ("g", "prof"):
            assert set(out["i18n"][k][sub]) == set(out["i18n"]["en"][sub]), (k, sub)
    assert out["tabs"][-1] == "settings"
    t = card._text(out["html"]["en"])
    assert "+2 K / −1 K" in t and "Comfort or savings" in t and "Electricity price" in t and "Solar and battery" in t and "Grid peak" in t
    assert 'aria-checked="true" data-stp="balanced"' in out["html"]["en"]
    assert "Now Room band: 20.0 °C – 21.5 °C" in t and "target 20.5 °C" in t and "After saving" not in t
    assert "Preheat above the target (K)" in t and "Cool below the target (K)" in t      # labels from the integration
    assert "Information only" in t and "never limits the heat pump" in t
    assert "Read-only here: the hot-water setpoint" in t and "Unsaved changes" not in t
    assert 'data-st="save"' in out["html"]["en"] and 'data-st="cancel" disabled' in out["html"]["en"]
    nl = card._text(out["html"]["nl"])
    assert "Comfort of besparing" in nl and "Gebalanceerd" in nl and "Kamerband: 20,0 °C – 21,5 °C" in nl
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
    assert "Saving…" in out["busy"] and 'data-st="save" disabled' in out["busy"]


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang, admin] of [['phone320', 336, false, 'fr', true], ['phone', 390, false, 'en', true],
                                              ['desktop', 1100, true, 'nl', true], ['user', 390, false, 'it', false]]) {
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
      const el = document.createElement('daikin-planner-card'); el.setConfig({ language: lang, default_tab: 'settings' });
      document.getElementById('c').appendChild(el);
      el.hass = { states: B.states, entities: B.entities, devices: B.devices, config: B.config, language: lang, locale: { language: lang },
        user: { is_admin: admin }, callWS: async (m) => {
          if (m.service === 'get_card_setup') { calls.push(['get', m.service_data]); return { response: S[lang] }; }
          if (m.service === 'set_card_settings') {
            calls.push(['set', m.service_data]); await new Promise((r) => setTimeout(r, 40));
            if (fail) { fail = false; throw { message: 'boom' }; }
            return { response: { changed: Object.keys(m.service_data.settings) } };
          }
          return { response: null };
        } };
      await wait(80);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const res = { fits: fits(), calls, tab: q('.tab.on') && q('.tab.on').getAttribute('data-tab') };
      res.inputs = R.querySelectorAll('[data-sf]').length;
      res.disabled = R.querySelectorAll('[data-sf]:disabled').length;
      res.minH = Math.min(...Array.from(R.querySelectorAll('.pc2, .btn')).map((x) => x.getBoundingClientRect().height));
      if (!admin) { res.save = !!q('[data-st="save"]'); return res; }
      q('[data-stp="savings"]').click(); await wait(30);
      res.after = !!q('.bb.b1'); res.dirty = !!q('.dirty');
      q('[data-st="save"]').click(); q('[data-st="save"]').click(); await wait(10);
      res.busy = q('[data-st="save"]').disabled;
      await wait(80);
      res.failed = q('.smsg.err') ? q('.smsg.err').textContent : null;
      res.kept = q('[data-stp="savings"]').getAttribute('aria-checked');
      q('[data-st="save"]').click(); await wait(80);
      res.ok = q('.smsg.ok') ? q('.smsg.ok').textContent : null;
      res.clean = !q('.dirty');
      const inp = q('[data-sf="plan_coast_k"]'); inp.focus(); inp.value = '1.5';
      inp.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
      res.typedKeep = inp.value === '1.5' && R.activeElement === inp;
      inp.dispatchEvent(new Event('change', { bubbles: true, composed: true })); await wait(30);
      res.typed = { dirty: !!q('.dirty'), profile: q('[aria-checked="true"]').getAttribute('data-stp'), value: q('[data-sf="plan_coast_k"]').value };
      q('[data-st="cancel"]').click(); await wait(30);
      res.cancelled = !q('.dirty') && q('[aria-checked="true"]').getAttribute('data-stp');
      q('[data-st="reset"]').click(); await wait(30);
      res.reset = !q('.dirty');
      q('[data-st="cancel"]').click(); await wait(30);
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
        assert r["calls"][0] == ["get", {"card": "planner", "language": {"phone320": "fr", "phone": "en", "desktop": "nl", "user": "it"}[name],
                                         "entry_id": entry}], (name, r)
        assert r["inputs"] == len(setup["en"]["fields"]) and r["minH"] >= 44, (name, r)
        if name == "user":                                       # read-only: every field disabled, no save
            assert r["disabled"] == r["inputs"] and r["save"] is False and all(c[0] == "get" for c in r["calls"]), r   # the Setup bar asks too
            continue
        assert r["disabled"] == 0 and r["after"] and r["dirty"] and r["busy"], (name, r)
        sets = [c for c in r["calls"] if c[0] == "set"]
        assert len(sets) == 2, (name, r)                         # the double click saved once; the retry once more
        assert sets[0][1] == {"card": "planner", "settings": {"plan_preheat_k": 2, "plan_coast_k": 1}, "entry_id": entry}
        assert "boom" in r["failed"] and r["kept"] == "true", (name, r)       # a failed save keeps the draft
        assert r["ok"] and r["clean"], (name, r)
        assert r["typedKeep"] and r["typed"]["dirty"] and r["typed"]["value"] == "1.5", (name, r)
        assert r["typed"]["profile"] == "custom" and r["cancelled"] == "balanced" and r["reset"] and r["fits2"], (name, r)
