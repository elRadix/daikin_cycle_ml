"""#652: native card custom:daikin-planner-card (today's timeline).

The card states come from production code (R397): Home Assistant with
prod-1's database (tests/fixtures/db), the plan sensor refreshed by
plan_builder and the savings sensor refreshed by savings_tracker with two
blueprints, read back from hass.states. Node renders every tab in EN / NL /
FR / IT; Chromium mounts the element (hour taps, tabs, phone width, dark,
editor) and writes screenshots to look at (R402).
"""
from __future__ import annotations

import html as _html
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _now, _with_history
from tests.test_652_plan_builder import NOON, _wire
from tests.test_native_cards_responsive import _playwright

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "custom_components/daikin_cycle_ml/frontend"
FILES = ["dcm-planner-model.js", "dcm-planner-i18n.js", "dcm-planner-render.js", "daikin-planner-card.js"]
SHOTS = Path(tempfile.gettempdir()) / "dcm-planner-shots"
LANGS = ("en", "nl", "fr", "it")
TABS = ["today", "actions", "savings"]

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _text(h: str) -> str:
    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()


async def _states(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, savings: bool = True) -> dict[str, Any]:
    """The card's hass from the real integration: plan + savings sensors."""
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    if savings:
        t0 = time.mktime(time.strptime("2026-11-28 09", "%Y-%m-%d %H"))
        c.control.state["controllers"] = {
            "automation.trim": {"blueprint": "damped_lwt_comfort_trim", "role": "lwt_offset", "first_write_ts": t0,
                                "last_ts": _now(), "actions": [{"ts": t0, "kind": "step", "new": -1.0, "source": "advice"}]}}

        async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
            return [(start, 0.30)]
        monkeypatch.setattr(cl, "_points", points)
        await st.async_refresh(hass, c, now=_now())     # learns the house cool-down too: wire the plan after it
    await _wire(hass, c, NOON, monkeypatch)
    await pb.async_refresh(hass, c, now=NOON)
    c.async_update_listeners()
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    ents = {e.entity_id: {"platform": e.platform, "translation_key": e.translation_key, "device_id": e.device_id}
            for e in er.async_entries_for_config_entry(reg, c.config_entry.entry_id)}
    devices = {d: {"config_entry_id": c.config_entry.entry_id} for d in {e["device_id"] for e in ents.values()} if d}
    states = {}
    for eid in ents:
        s = hass.states.get(eid)
        if s is not None:
            states[eid] = {"entity_id": eid, "state": s.state, "attributes": json.loads(json.dumps(dict(s.attributes), default=str)),
                           "last_updated": s.last_updated.isoformat()}
    return {"states": states, "entities": ents, "devices": devices, "config": {"time_zone": "Europe/Brussels", "currency": "EUR"}}


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat, parseInt,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinPlannerCardParts, M = P.model;
const out = { tags: Object.keys(ctx.customElements._d), picker: win.customCards, i18n: P.i18n, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, config: c.config, language: c.lang, locale: { language: c.lang } };
  const res = { html: {} };
  for (const tab of D.tabs) res.html[tab] = P.render.render(M.buildModel(hass, c.cfg || {}, { tab }));
  const m = M.buildModel(hass, c.cfg || {}, { tab: 'today', hour: 13 });
  res.hourHtml = P.render.render(m);
  res.model = { tabs: m.tabs, status: m.status, ids: m.ids, hour: m.hour, tiles: m.tiles, notes: m.notes, planned: m.planned,
    bands: m.bands.length, n: m.hours ? m.hours.length : 0, lanes: m.tl ? P.render.lanes(m).list.map((l) => l.key) : [] };
  out.cases[name] = res;
}
out.empty = P.render.render(M.buildModel({ states: {}, entities: {} }, { title: '<b>x</b>' }, {}));
const wait = { states: { 'sensor.daikin_cycle_ml_plan': { state: 'unknown', attributes: {} } }, entities: {} };
out.waiting = P.render.render(M.buildModel(wait, {}, {}));
process.stdout.write(JSON.stringify(out));
"""


def _node(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases, "tabs": TABS}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_planner_card_under_node(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _states(hass, monkeypatch)
    out = _node({lang: {**base, "lang": lang} for lang in LANGS})
    assert out["tags"] == ["daikin-planner-card", "daikin-planner-card-editor"]
    assert out["picker"][0]["type"] == "daikin-planner-card"
    for k in ("en", "nl", "fr", "it"):                                     # every text in every language
        assert set(out["i18n"][k]) == set(out["i18n"]["en"]), k
        for sub in ("lanes", "legend", "act", "why", "hv", "tabs", "basis"):
            assert set(out["i18n"][k][sub]) == set(out["i18n"]["en"][sub]), (k, sub)
    en = out["cases"]["en"]
    m = en["model"]
    assert m["status"] == "ok" and m["tabs"] == ["today", "actions", "savings"] and m["n"] == 24
    assert m["lanes"] == ["price", "solar", "t_out", "tank", "hp", "runs", "plan"]
    assert m["ids"]["plan"].startswith("sensor.") and m["ids"]["savings"]
    today = _text(en["html"]["today"])
    assert "Next" in today and "Price now" in today and "€0.17" in today and "13:00–14:00" not in today
    assert "measured" in today and "forecast / plan" in today and "cheap" in today and "now" in today
    assert "Tap an hour" in today and "Advice only" in today
    hour = _text(en["hourHtml"])
    assert "13:00–14:00" in hour and "€0.17/kWh · cheap" in hour and "3.0 kW" in hour         # the sunny hour
    assert any(p["kind"] == "dhw_reheat" and "13:00" in p["title"] and "19:00" in p["title"] for p in m["planned"])
    plan = _text(en["html"]["actions"])
    assert "Hot water at 13:00 instead of 19:00" in plan and "modelled" in plan and "saves €" in plan
    assert "Coast" in plan and "Expensive 17:00–21:00" in plan
    sv = _text(en["html"]["savings"])
    assert "damped_lwt_comfort_trim" in sv and "kWh" in sv and "Season" in sv
    for lang, word in (("nl", "Warm water om 13:00 in plaats van 19:00"), ("fr", "Eau chaude à 13:00 au lieu de 19:00"),
                       ("it", "Acqua calda alle 13:00 invece delle 19:00")):
        assert word in _text(out["cases"][lang]["html"]["actions"]), lang
    assert "Volgende" in _text(out["cases"]["nl"]["html"]["today"]) and "Suivant" in _text(out["cases"]["fr"]["html"]["today"])
    assert "&lt;b&gt;x&lt;/b&gt;" in out["empty"] and "plan sensor" in out["empty"]
    assert "15 minutes" in out["waiting"]


async def test_planner_card_without_savings_or_price(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    a["price"] = [dict(p, v=None, level=None) for p in a["price"]]
    a["house"] = None
    out = _node({"bare": {**base, "lang": "en", "cfg": {"default_tab": "savings"}}})
    m = out["cases"]["bare"]["model"]
    assert m["tabs"] == ["today", "actions"]                               # no blueprint ledger: tab hidden
    notes = " ".join(n["text"] for n in m["notes"])
    assert "No import price" in notes and "heat storage" in notes
    assert m["tiles"][2]["v"] == "—"


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone', 390, false, 'en'], ['desktop', 900, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1300 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    /* as Home Assistant loads them: dcm-setup.js first (CARD_FILES[0]) */
    for (const f of [D.setup].concat(D.files)) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (args) => {
      const [D, lang, resp] = args;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const el = document.createElement('daikin-planner-card'); el.setConfig({});
      document.getElementById('c').appendChild(el);
      const calls = [];
      el.hass = { states: D.states, entities: D.entities, devices: D.devices, config: D.config, language: lang, locale: { language: lang },
        user: { is_admin: true }, callWS: async (msg) => { calls.push(msg); return { response: resp }; } };
      window.__calls = calls;
      await wait(50);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const tog = q('[data-ds="toggle"]');
      const setup = { button: tog && tog.textContent, diagHidden: !q('[data-diag="save"]').offsetParent };
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const res = { fits: {}, svgW: q('svg.tl').getBoundingClientRect().width };
      res.fits.today = fits();
      q('rect.hit[data-h="13"]').dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); await wait(30);
      res.hour = q('.hour') && q('.hour').textContent;
      res.sel = !!q('rect.sel');
      const before = R.getElementById('root').firstChild;
      el.hass = Object.assign({}, el.hass); await wait(30);
      res.kept = R.getElementById('root').firstChild === before && !!q('.hour');
      q('[data-act="close"]').click(); await wait(30);
      res.closed = !q('.hour');
      q('[data-tab="actions"]').click(); await wait(30);
      res.acts = R.querySelectorAll('.act').length; res.fits.actions = fits();
      q('[data-tab="savings"]').click(); await wait(30);
      res.table = !!q('table'); res.fits.savings = fits();
      q('[data-tab="today"]').click(); await wait(30);
      const ed = document.createElement('daikin-planner-card-editor'); ed.hass = el.hass; ed.setConfig({});
      res.editor = ed.querySelector('ha-form').schema.map((s) => s.name);
      let bad = null; try { el.setConfig({ default_tab: 'nope' }); } catch (e) { bad = e.message; }
      res.bad = bad; el.setConfig({});
      res.setup = setup; res.calls = calls;
      return res;
    }, [D.base, lang, D.resp[lang]]);
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-today.png' });
    await p.evaluate(() => { const el = document.querySelector('daikin-planner-card'); el.shadowRoot.querySelector('rect.hit[data-h="17"]')
      .dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); });
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-hour.png' });
    await p.evaluate(() => document.querySelector('daikin-planner-card').shadowRoot.querySelector('[data-tab="actions"]').click());
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-plan.png' });
    /* the Setup button under the card, as on the other native cards (#588) */
    await p.evaluate(() => document.querySelector('daikin-planner-card').shadowRoot.querySelector('[data-ds="toggle"]').click());
    await p.waitForTimeout(80);
    out[name].panel = await p.evaluate(() => { const R = document.querySelector('daikin-planner-card').shadowRoot;
      return { text: R.querySelector('.dsp') && R.querySelector('.dsp').textContent, rootHidden: R.getElementById('root').hidden,
               diagShown: !!R.querySelector('[data-diag="save"]').offsetParent, fits: document.documentElement.scrollWidth <= window.innerWidth + 1 }; });
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-setup.png' });
    /* #658: the Energy dashboard link opens Home Assistant's own page in place */
    out[name].nav = await p.evaluate(async () => {
      const seen = [], R = document.querySelector('daikin-planner-card').shadowRoot;
      window.history.pushState = (s, t, url) => seen.push(url);
      window.addEventListener('location-changed', () => seen.push('event'), { once: true });
      const a = R.querySelectorAll('[data-ds="nav"]');
      a[0].click();
      return { seen, hrefs: Array.from(a).map((x) => x.getAttribute('href')) };
    });
    /* #658: Re-scan searches the energy inputs again (get_card_setup with rescan) */
    out[name].rescan = await p.evaluate(async () => {
      const R = document.querySelector('daikin-planner-card').shadowRoot, btn = () => R.querySelector('[data-ds="rescan"]');
      const label = btn() && btn().textContent, n = window.__calls.length;
      btn().click();
      const busy = btn().disabled;
      await new Promise((r) => setTimeout(r, 50));
      return { label, busy, after: btn().textContent, enabled: !btn().disabled, sent: window.__calls.slice(n).map((c) => c.service_data.rescan) };
    });
    out[name].errors = errors;
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_planner_card_in_chromium(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _states(hass, monkeypatch)
    resp = {lang: await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "planner", "language": lang},
                                                 blocking=True, return_response=True) for lang in ("en", "nl")}
    resp = json.loads(json.dumps(resp, default=str))
    SHOTS.mkdir(exist_ok=True)
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"),
                                            "base": base, "resp": resp, "shots": str(SHOTS)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name in ("phone", "desktop"):
        r = out[name]
        assert r["errors"] == [], (name, r["errors"])
        assert all(r["fits"].values()), (name, r["fits"])
        assert r["sel"] and r["kept"] and r["closed"] and "13:00–14:00" in r["hour"]
        assert r["acts"] >= 2 and r["table"]
        assert r["editor"] == ["device_id", "title", "default_tab", "language"]
        assert r["bad"] and "default_tab" in r["bad"]
        # the Setup button replaces the diagnostics row, as on the other native cards (#588)
        assert "⚙" in r["setup"]["button"] and r["setup"]["diagHidden"], (name, r["setup"])
        assert r["panel"]["rootHidden"] and r["panel"]["diagShown"] and r["panel"]["fits"], (name, r["panel"])
        assert r["calls"] and r["calls"][0]["service_data"]["card"] == "planner"
        assert r["nav"] == {"seen": ["/config/energy", "event"],
                            "hrefs": ["/config/energy", "/config/integrations/integration/daikin_cycle_ml"]}
        assert ("Nord Pool" in r["panel"]["text"]) and ("180 L" in r["panel"]["text"])
        assert "rescan" not in r["calls"][0]["service_data"]
        assert r["rescan"] == {"label": {"phone": "Re-scan", "desktop": "Opnieuw zoeken"}[name], "busy": True,
                               "after": r["rescan"]["label"], "enabled": True, "sent": [True]}, (name, r["rescan"])
        assert r["calls"][0]["service_data"]["entry_id"] == base["devices"][next(iter(base["devices"]))]["config_entry_id"]
    assert out["phone"]["svgW"] < out["desktop"]["svgW"]
