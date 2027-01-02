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
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _now, _with_history
from tests.test_651_dhw_profile import MON, _weeks
from tests.test_652_plan_builder import NOON, _wire
from tests.test_native_cards_responsive import _playwright

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "custom_components/daikin_cycle_ml/frontend"
FILES = ["dcm-planner-model.js", "dcm-planner-i18n.js", "dcm-planner-render.js", "dcm-planner-water.js", "dcm-planner-styles.js",
         "dcm-planner-today.js", "dcm-planner-views.js", "dcm-planner-settings.js", "dcm-planner-control.js",
         "dcm-planner-tour.js", "dcm-planner-plan.js", "dcm-planner-besttime.js", "dcm-planner-advice.js", "dcm-planner-target.js", "dcm-planner-week.js", "dcm-planner-asks.js", "dcm-planner-health.js", "dcm-planner-battery.js",
         "dcm-planner-words.js", "dcm-planner-look.js", "dcm-planner-day.js", "dcm-planner-pages.js", "daikin-planner-card.js",
         str(ROOT / "tests/fixtures/planner_open_folds.js")]
SHOTS = Path(tempfile.gettempdir()) / "dcm-planner-shots"
LANGS = ("en", "nl", "fr", "it", "de", "pl")
TABS = ["today", "plan", "water", "savings", "advice", "control"]   # #672: "actions" is now "plan" (legacy YAML still maps)

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _text(h: str) -> str:
    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()


async def _states(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, savings: bool = True,
                  hook: Any = None, before: Any = None) -> dict[str, Any]:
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
        if before is not None:                          # #643: the cost test wires its own prices and meter
            before(c)
        await st.async_refresh(hass, c, now=_now())     # learns the house cool-down too: wire the plan after it
    await _wire(hass, c, NOON, monkeypatch)
    if hook is not None:
        await hook(c)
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


def _clock(base: dict[str, Any]) -> float | None:
    """#672: a minute after the plan was made, so the card does not call it stale."""
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    ts = base["states"][pid]["attributes"].get("ts")
    return ts + 60 if isinstance(ts, (int, float)) else None


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat, parseInt,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinPlannerCardParts, M = P.model;
/* #1828: a tab in one look, followed by its details page: every value has to stay reachable on one of the two */
const full = (m) => P.render.render(m) + (m.tab === 'today' ? P.render.render({ ...m, tab: 'plan' }) : m.tab === 'water' ? P.render.render({ ...m, waterPage: 'details' }) : '');
const out = { tags: Object.keys(ctx.customElements._d), picker: win.customCards, i18n: P.i18n, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, config: c.config, language: c.lang, locale: { language: c.lang } };
  const res = { html: {} };
  /* #672: the card's clock a minute after the plan was made (a stale plan only when a case asks for it) */
  const pid = Object.keys(c.entities || {}).find((k) => c.entities[k].translation_key === 'plan'), plan = pid && c.states[pid];
  const clock = c.clock !== undefined ? c.clock : plan ? plan.attributes.ts + 60 : undefined;
  for (const tab of D.tabs) res.html[tab] = full(M.buildModel(hass, c.cfg || {}, { tab, clock }));
  const m = M.buildModel(hass, c.cfg || {}, { tab: 'today', hour: 13, clock });
  res.hourHtml = full(m);
  res.model = { tabs: m.tabs, status: m.status, ids: m.ids, hour: m.hour, tiles: m.tiles, notes: m.notes, planned: m.planned,
    bands: m.bands?.length ?? 0, n: m.hours ? m.hours.length : 0, lanes: m.tl ? P.render.lanes(m).list.map((l) => l.key) : [] };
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
    assert m["status"] == "ok" and m["tabs"] == ["today", "plan", "water", "savings", "control"] and m["n"] == 24   # #1006: Settings moved to the header gear
    assert m["lanes"] == ["price", "solar", "t_out", "tank", "hp", "runs", "plan"]
    assert m["ids"]["plan"].startswith("sensor.") and m["ids"]["savings"]
    today = _text(en["html"]["today"])
    assert "Next recommendation" in today and "Price now" in today and "€0.17" in today
    assert 'class="hour"' not in en["html"]["today"]                        # no hour tapped yet (#672: the hero shows its own time)
    assert "measured" in today and "forecast / plan" in today and "cheap" in today and "now" in today
    assert "Tap an hour" in today and "Advice only" in today
    hour = _text(en["hourHtml"])
    assert "13:00–14:00" in hour and "€0.17/kWh · cheap" in hour and "3.0 kW" in hour         # the sunny hour
    assert any(p["kind"] == "dhw_reheat" and "13:00" in p["title"] and "19:00" in p["title"] for p in m["planned"])
    plan = _text(en["html"]["plan"])
    assert "Hot water at 13:00 instead of 19:00" in plan and "modelled" in plan and "saves €" in plan
    assert "Coast" in plan and "Expensive 17:00–21:00" in plan
    sv = _text(en["html"]["savings"])
    assert "Water Temperature Comfort Trim" in sv and "kWh" in sv and "Season" in sv
    for language, heading in (("en", "Per function"), ("pl", "Według funkcji"), ("nl", "Per functie"),
                              ("fr", "Par fonction"), ("it", "Per funzione"), ("de", "Pro Funktion")):
        assert heading in _text(out["cases"][language]["html"]["savings"]), language
    for lang, word in (("nl", "Warm water om 13:00 in plaats van 19:00"), ("fr", "Eau chaude à 13:00 au lieu de 19:00"),
                       ("it", "Acqua calda alle 13:00 invece delle 19:00")):
        assert word in _text(out["cases"][lang]["html"]["plan"]), lang
    assert "Volgend advies" in _text(out["cases"]["nl"]["html"]["today"])
    assert "Prochaine recommandation" in _text(out["cases"]["fr"]["html"]["today"])
    assert "&lt;b&gt;x&lt;/b&gt;" in out["empty"] and "plan sensor" in out["empty"]
    assert "15 minutes" in out["waiting"]


async def test_planner_card_without_savings_or_price(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _states(hass, monkeypatch, savings=False)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    a["price"] = [dict(p, v=None, level=None) for p in a["price"]]
    a["rolling"]["price_now"] = None
    a["house"] = None
    out = _node({"bare": {**base, "lang": "en", "cfg": {"default_tab": "savings"}}})
    m = out["cases"]["bare"]["model"]
    assert m["tabs"] == ["today", "plan", "water", "control"]                      # no blueprint ledger: tab hidden   # #1006: Settings moved to the header gear
    notes = " ".join(n["text"] for n in m["notes"])
    assert "No import price" in notes and "heat storage" in notes
    assert m["tiles"][2]["v"] == "—"



ONECTA = json.loads((ROOT / "tests/fixtures/states/onecta_water_heater.json").read_text(encoding="utf-8"))


async def _hot_water(hass: HomeAssistant, c: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """#652 ph3: the dhw_usage sensor from the #651 / #642 pipeline: five
    weeks of tank samples (showers, 02:00 reheats), the hot-water runs, a
    warm afternoon in the forecast and the Onecta water heater (42 °C)."""
    usage = c.dhw_tank
    conn = usage._conn()
    await conn.execute("DELETE FROM dhw_tank_samples")
    await ds.insert(conn, [r for r in _weeks(5) if r[0] <= NOON])
    for i in range(34):                                       # the 02:00 reheats, COP by outdoor temperature
        start = MON + i * 86400 + 2 * 3600
        t = -2.0 + (i % 2) * 10.0
        await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, cop_avg, outdoor_temp) "
                           "VALUES (?, ?, 3600, 'dhw', 2.5, ?, ?)", (start, start + 3600, 2.0 + (i % 2), t))
    await conn.commit()
    ent = er.async_get(hass).async_get_or_create("water_heater", ONECTA["platform"], "tank1")
    hass.states.async_set(ent.entity_id, ONECTA["state"], ONECTA["attributes"])
    rows = []
    zone = ZoneInfo(hass.config.time_zone)
    for h in range(-24, 48):
        ts = NOON + h * 3600
        # The forecast first warms at 13:00 in the configured HA timezone.
        hour = datetime.fromtimestamp(ts, zone).hour
        rows.append({"ts": ts, "t": 9.0 if 13 <= hour <= 18 else -3.0, "cloud": 50.0})
    c._weather = {**c._weather, "rows": rows}
    await usage.async_judge_schedule(NOON)
    await usage.async_learn(NOON)
    usage.cache = await ds.fetch(conn, NOON - du.WEEK_S)
    usage.refresh(NOON)


async def test_hot_water_tab(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hook(c: Any) -> None:
        await _hot_water(hass, c, monkeypatch)
    base = await _states(hass, monkeypatch, savings=False, hook=hook)
    hid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][hid]["attributes"].pop("comfort_plan", None)  # exercise the legacy sensor/card contract
    early = json.loads(json.dumps(base))                     # the first week: still learning, no boost yet
    a = early["states"][hid]["attributes"]
    a["profile"]["ready"], a["profile"]["days"] = False, 3
    a["schedule"]["boost_plan"] = {"boost": None, "reason": "few_runs"}
    a["schedule"]["legionella"] = {"status": "ok", "days_since": 2.4}
    a["draws"], a["draws_today"], a["setpoint_advice"] = [], 0, None
    gone = json.loads(json.dumps(base))
    gone["states"][hid] = {**gone["states"][hid], "state": "unknown", "attributes": {"reason": "no_tank", "schedule": None}}
    out = _node({**{lang: {**base, "lang": lang} for lang in LANGS}, "early": {**early, "lang": "en"}, "gone": {**gone, "lang": "en"}})
    for k in LANGS:                                          # every Hot water text in every language
        assert set(out["i18n"][k]["w"]) == set(out["i18n"]["en"]["w"]), k
        for sub in ("src", "kind", "boost_reason", "leg", "col"):
            assert set(out["i18n"][k]["w"][sub]) == set(out["i18n"]["en"]["w"][sub]), (k, sub)
    en = out["cases"]["en"]
    assert en["model"]["tabs"] == ["today", "plan", "water", "control"] and en["model"]["ids"]["dhw_usage"] == hid   # #1006: Settings moved to the header gear
    w = _text(en["html"]["water"])
    assert "Expected draws" in w and "20% reserve" in w and "Frequency" in w
    assert w.index("Weekly pattern") < w.index("Disinfection: no reading")
    assert "Last stored tank reading 41.0 °C setpoint 43 °C · ESPAltherma" in w and "1 draw · 36 L at 40 °C" in w
    assert "Standing loss 0.16 K/h 0.82 kWh/day" in w
    # Keep model demand for diagnosis without presenting an unreachable target.
    assert base["states"][hid]["attributes"]["setpoint_advice"]["needed_c"] == 55
    assert "more than one full tank" in w and "Needed 55 °C" not in w
    assert "needs 55 °C in the tank" not in w
    assert "On some days you use more hot water than one full tank of 52 °C holds." in w and "Raise your setpoint" not in w
    assert "Boost 13:00 instead of 03:00" in w and "9 °C outside, COP 3.1" in w and "saves 0.5 kWh" in w
    assert "Next reheat 03:00 · to 43 °C" in w
    assert "Tank today" in w and "Draws today" in w and "Weekly pattern" in w and "Darker = more often" in w
    assert "since the measurement started" in w                           # never at 60 °C in five weeks
    assert 'class="tl wt"' in en["html"]["water"] and en["html"]["water"].count("<rect x=") >= 12   # curve + heat map
    for lang, words in (("nl", ("Laatste opgeslagen boilermeting", "Boost 13:00 in plaats van 03:00", "Weekpatroon")),
                        ("fr", ("Dernière mesure enregistrée", "Boost à 13:00 au lieu de 03:00", "Profil hebdomadaire")),
                        ("it", ("Ultima lettura registrata", "Boost alle 13:00 invece delle 03:00", "Profilo settimanale"))):
        h = _text(out["cases"][lang]["html"]["water"])
        assert all(x in h for x in words), (lang, h[:300])
    e = _text(out["cases"]["early"]["html"]["water"])
    assert "No boost planned" in e and "Too few hot-water runs" in e and "No draws yet today." in e
    assert "Learning your weekly pattern: 3 of 7 days." in e and "60 °C reached 2.4 days ago" in e and "Weekly pattern" in e
    assert e.index("Weekly pattern") < e.index("Learning your weekly pattern") < e.index("60 °C reached")   # #672: in its section
    assert "Darker" not in e and "Needed —" in e and "Next reheat" not in e
    assert out["cases"]["gone"]["model"]["tabs"] == ["today", "plan", "control"]   # no tank: no tab   # #1006: Settings moved to the header gear


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone', 390, false, 'en'], ['desktop', 900, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1300 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    if (D.clock) await p.clock.setFixedTime(new Date(D.clock * 1000));   /* #672: the plan is fresh */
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
      const tog = q('[data-planner-settings]');
      const setup = { button: tog && tog.getAttribute("aria-label"), footerSetup: !!q('.dsb [data-ds="toggle"]'), diagHidden: !q('[data-diag="save"]').offsetParent };
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const plan = async () => { q('[data-tab="today"]').click(); await wait(30); q('.dp-more[data-tab="plan"]').click(); await wait(30); };
      const res = { fits: {} };
      res.fits.today = fits();
      await plan();                                          /* #1828: the hours are on the details page of Today */
      q('summary[data-act="tl"]').click(); await wait(30);
      Object.assign(res, { svgW: q('svg.tl').getBoundingClientRect().width });
      res.fits.plan = fits();
      q('rect.hit[data-h="13"]').dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); await wait(30);
      res.hour = q('.hour') && q('.hour').textContent;
      res.sel = !!q('rect.sel');
      const before = R.getElementById('root').firstChild;
      el.hass = Object.assign({}, el.hass); await wait(30);
      res.kept = R.getElementById('root').firstChild === before && !!q('.hour');
      q('[data-act="close"]').click(); await wait(30);
      res.closed = !q('.hour');
      res.acts = R.querySelectorAll('.act').length; res.fits.actions = fits();
      q('[data-tab="savings"]').click(); await wait(30);
      res.table = !!q('table'); res.fits.savings = fits();
      await plan();
      const ed = document.createElement('daikin-planner-card-editor'); ed.hass = el.hass; ed.setConfig({});
      res.editor = ed.querySelector('ha-form').schema.map((s) => s.name);
      // Same card and editor across connect, outage and disconnect. Keep timestamps fixed.
      const id = Object.keys(D.entities).find(k => D.entities[k].translation_key === "emhass");
      const initial = el.hass;
      const config = {default_tab:"emhass"};
      el.setConfig(config);
      ed.setConfig(config);
      res.emhass = []; res.broken = [];
      const checkBridge = (bridge) => {
        el.hass = {...initial, states:{...initial.states, [id]:{state:"ready", attributes:{bridge}}}};
        ed.hass = el.hass;
        const form = ed.querySelector("ha-form");
        const options = form.schema.find(s => s.name === "default_tab").selector.select.options;
        res.broken.push([q('[data-tab="emhass"]')?.textContent.includes("⛓️‍💥") || false,
          !!q('.em-broken'), q('.em-head [role=status]')?.textContent || ""]);
        res.emhass.push([!!q('[data-tab="emhass"]'), !!q('.em-section'),
          options.some(o => o.value === "emhass"), form.data.default_tab, q('.tab.on')?.dataset.tab]);
      };
      for (const bridge of [undefined, {}, {status:"captured"}, {status:"unavailable",api_connected:false},
                            {status:"unavailable",api_connected:true}, {status:"unavailable",shared_status:"changed"}, {status:"captured"}, undefined]) checkBridge(bridge);
      el.hass = initial;
      let bad = null; try { el.setConfig({ default_tab: 'nope' }); } catch (e) { bad = e.message; }
      res.bad = bad; el.setConfig({}); await wait(30); await plan();
      res.setup = setup; res.calls = calls;
      return res;
    }, [D.base, lang, D.resp[lang]]);
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-today.png' });
    await p.evaluate(() => { const el = document.querySelector('daikin-planner-card'); el.shadowRoot.querySelector('rect.hit[data-h="17"]')
      .dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); });
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-hour.png' });
    await p.evaluate(() => document.querySelector('daikin-planner-card').shadowRoot.querySelector('[data-tab="today"]').click());
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-plan.png' });
    /* Settings is opened from the gear; the diagnostics panel is inline. */
    await p.evaluate(() => document.querySelector('daikin-planner-card').shadowRoot.querySelector('[data-planner-settings]').click());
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
                                            "base": base, "resp": resp, "shots": str(SHOTS), "clock": _clock(base)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name in ("phone", "desktop"):
        r = out[name]
        assert r["errors"] == [], (name, r["errors"])
        assert all(r["fits"].values()), (name, r["fits"])
        assert r["sel"] and r["kept"] and r["closed"] and "13:00–14:00" in r["hour"]
        assert r["acts"] >= 2 and r["table"]
        assert r["editor"] == ["device_id", "title", "default_tab", "language"]
        hidden = [False, False, False, "today", "today"]
        visible = [True, True, True, "emhass", "emhass"]
        assert r["emhass"] == [hidden, hidden, visible, visible, visible, visible, visible, hidden]
        assert [x[:2] for x in r["broken"]] == [[i == 3, i == 3] for i in range(8)]
        assert ("Connection broken" if name == "phone" else "Verbinding verbroken") in r["broken"][3][2]
        assert ("No current plan" if name == "phone" else "Geen actueel plan") in r["broken"][4][2]
        assert ("Settings changed" if name == "phone" else "Instellingen gewijzigd") in r["broken"][5][2]
        assert r["bad"] and "default_tab" in r["bad"]
        # the Setup button replaces the diagnostics row, as on the other native cards (#588)
        assert r["setup"]["button"] and not r["setup"]["footerSetup"] and r["setup"]["diagHidden"], (name, r["setup"])
        assert not r["panel"]["rootHidden"] and r["panel"]["diagShown"] and r["panel"]["fits"], (name, r["panel"])
        assert r["calls"] and r["calls"][0]["service_data"]["card"] == "planner"
        assert r["nav"] == {"seen": ["/config/energy", "event"],
                            "hrefs": ["/config/energy", "/config/integrations/integration/daikin_cycle_ml"]}
        assert ("Nord Pool" in r["panel"]["text"]) and ("180 L" in r["panel"]["text"])
        assert "rescan" not in r["calls"][0]["service_data"]
        assert r["rescan"] == {"label": {"phone": "Re-scan", "desktop": "Opnieuw zoeken"}[name], "busy": True,
                               "after": r["rescan"]["label"], "enabled": True, "sent": [True]}, (name, r["rescan"])
        assert r["calls"][0]["service_data"]["entry_id"] == base["devices"][next(iter(base["devices"]))]["config_entry_id"]
    assert out["phone"]["svgW"] < out["desktop"]["svgW"]


WATER_BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone', 390, false, 'en'], ['desktop', 900, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    if (D.clock) await p.clock.setFixedTime(new Date(D.clock * 1000));   /* #672: the plan is fresh */
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of [D.setup].concat(D.files)) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (args) => {
      const [D, lang, resp] = args;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const el = document.createElement('daikin-planner-card'); el.setConfig({ default_tab: 'water' });
      document.getElementById('c').appendChild(el);
      el.hass = { states: D.states, entities: D.entities, devices: D.devices, config: D.config, language: lang, locale: { language: lang },
        user: { is_admin: true }, callWS: async () => ({ response: resp }) };
      await wait(60);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      q('[data-dp-page="details"]').click(); await wait(30);
      for (const fold of R.querySelectorAll('details')) fold.open = true;
      const box = (s) => { const e = q(s); return e ? e.getBoundingClientRect().width : 0; };
      for (const fold of R.querySelectorAll('details')) fold.open = true;
      if (!q(".hw-week details").open || !q(".hw-week tbody tr")) throw new Error("Missing draw forecast");
      return { active: q('[data-tab="water"]') && q('[data-tab="water"]').className, tiles: R.querySelectorAll('.tiles.t4 .tile').length,
        curve: box('svg.wt'), heat: box('svg.wh'), fits: document.documentElement.scrollWidth <= window.innerWidth + 1 };
    }, [D.base, lang, D.resp[lang]]);
    out[name].errors = errors;
    await p.waitForTimeout(50);
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-water.png' });
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_hot_water_tab_in_chromium(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    async def hook(c: Any) -> None:
        await _hot_water(hass, c, monkeypatch)
    base = await _states(hass, monkeypatch, savings=False, hook=hook)
    hid = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    base["states"][hid]["attributes"].pop("comfort_plan", None)  # legacy renderer; new card covered separately
    resp = {lang: await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "planner", "language": lang},
                                                 blocking=True, return_response=True) for lang in ("en", "nl")}
    resp = json.loads(json.dumps(resp, default=str))
    SHOTS.mkdir(exist_ok=True)
    proc = subprocess.run(["node", "-e", WATER_BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "setup": str(FRONT / "dcm-setup.js"),
                                            "base": base, "resp": resp, "shots": str(SHOTS), "clock": _clock(base)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name in ("phone", "desktop"):
        r = out[name]
        assert r["errors"] == [] and r["fits"] and r["tiles"] == 4, (name, r)
        assert "on" in r["active"] and r["curve"] > 300 and r["heat"] > 300, (name, r)


async def test_real_hot_water_advice_reaches_the_card(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real monitor, HA water sensor, and card agree on the advisory boundary."""
    from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP, MODE_DHW

    async def hook(c: Any) -> None:
        source = c.source_entity
        old = hass.states.get(source)
        assert old is not None
        attrs = {**old.attributes, ATTR_DHW_TANK_TEMP: 58.0}
        hass.states.async_set(source, old.state, attrs, timestamp=NOON)
        c.dhw_present = True
        c.data.attrs = attrs
        c.data.source_entity_ids = (source,)
        c.data.last_sample_ts = c.data.last_success_ts = NOON
        c.data.state, c.data.mode = "running", MODE_DHW
        c.energy_setup = {"lines": {"tank": {"litres": 200}}}
        c.dhw_schedule = {"ts": NOON, "source": "schedule",
                          "reheats": [{"weekday": "daily", "time_s": 18 * 3600}]}
        u = c.dhw_tank
        u.cache = [(NOON, 58.0, 0)]
        u.profile_ts = u.schedule_ts = NOON  # same snapshot as the readings below
        u.profile = {"ready": True, "weekdays": {"sunday": {"days": 4, "slots": [
            {"slot": 30, "p": .8, "kwh_draw": 1.0}, {"slot": 34, "p": .8, "kwh_draw": .8},
        ]}}}
        monkeypatch.setattr(du.dt_, "usage", lambda *_a, **_kw: {
            "kwh_drawn": 0.0, "tank_c": 58.0, "draws_today": 0,
            "standing_loss_k_per_h": .1, "standing_loss_kwh_day": .7,
        })
        u.refresh(NOON)

    base = await _states(hass, monkeypatch, savings=False, hook=hook)
    did = next(k for k, v in base["entities"].items() if v["translation_key"] == "dhw_usage")
    p = base["states"][did]["attributes"]["comfort_plan"]
    assert base["states"][did]["attributes"]["weak_use_candidates"] == []
    assert p["status"] == "enough" and p["heating"] is True and p["estimated"] is True
    assert p["coverage"]["draw_count"] == 2 and p["next"]["reason"] == "schedule"
    result = _node({"real": {**base, "lang": "en", "clock": NOON + 60}})["cases"]["real"]
    rendered = _text(result["html"]["water"])
    assert "Enough hot water" in rendered and "Heating hot water now" in rendered
    assert "Advice only" in rendered and "The card does not start a reheat or change your schedule." in rendered
    assert "No draw observed" in rendered
    # #1735: washbasins only
    base["states"][did]["attributes"]["weak_use_candidates"] = [{"start_ts": NOON - 7200, "end_ts": NOON - 3600, "fall_k": .7}] * 2
    small = _node({lang: {**base, "lang": lang, "clock": NOON + 60} for lang in LANGS})["cases"]
    words = {"en": "Possible small uses: 2", "nl": "Mogelijk klein gebruik: 2×", "fr": "Petits puisages possibles : 2",
             "it": "Possibili piccoli prelievi: 2", "de": "Mögliche kleine Entnahmen: 2", "pl": "Możliwe małe pobory: 2"}
    for lang, word in words.items():
        assert _text(small[lang]["html"]["water"]).count(word) == 2, lang
    base["states"][did]["attributes"]["weak_use_candidates"] = []

    # The Today overview uses the same fresh measurement, not reserve or a
    # last-known historical value. A complete hourly PV forecast gets kWh.
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    a = base["states"][pid]["attributes"]
    a["solar"] = [{"ts": r["ts"], "kw": 0.5} for r in a["price"]]
    a["actions"], a["next"] = [], None
    a["house"] = {"ok": True, "target_c": 21.0}
    p["scheduled_reheat"] = {"start_ts": NOON + 3600, "as_of": NOON, "target_c": 50}
    a["price_kind"] = "fixed"
    a["price_evidence"] = {"status": "confirmed", "currency": "EUR",
        "verified_price_ts": [row["ts"] for row in a["price"]], "cost_status": "confirmed"}
    a["price"] = [dict(r, v=0.25, level=None) for r in a["price"]]
    today = _node({"fresh": {**base, "lang": "en", "clock": NOON + 60},
                   "stale": {**base, "lang": "en", "clock": NOON + 7200}})["cases"]
    fresh = _text(today["fresh"]["html"]["today"])
    stale = _text(today["stale"]["html"]["today"])
    assert "Next scheduled action 13:00 · Hot water Your normal tank schedule is unchanged." in fresh
    assert "Solar today 12.00 kWh forecast" in fresh
    assert "Hot water · measured 58.0 °C" in fresh
    assert "Hot water · measured 58.0 °C" not in stale

    # #2039: an Eco run before the next full run is named first, here and under Today.
    base["states"][did]["attributes"]["week_plan"] = {"next_eco": {"start_ts": NOON + 1800, "target_c": 40, "as_of": NOON}}
    eco = _node({"eco": {**base, "lang": "en", "clock": NOON + 60}})["cases"]["eco"]["html"]
    water = _text(eco["water"])
    assert 0 < water.index("Hot water · Eco Your own schedule, up to 40°") < water.index("Hot water Your own schedule, up to 50°")
    assert "Next scheduled action 12:30 · Hot water" in _text(eco["today"])


def test_outdoor_timeline_does_not_draw_through_missing_hours() -> None:
    """A missing measured or forecast slot isn't an interpolated temperature."""
    start = 1_798_000_000
    values = [(6, "measured"), (7, "measured"), (None, None), (11, "measured"),
              (12, "forecast"), (13, "forecast"), (None, None), (16, "forecast")]
    pid = "sensor.daikin_cycle_ml_plan"
    attrs = {"start": start, "end": start + 24 * 3600, "now": start + 4 * 3600, "ts": start + 4 * 3600,
             "price": [{"ts": start + h * 3600, "v": None} for h in range(24)],
             "t_out": [{"ts": start + h * 3600, "v": v, "src": src} for h, (v, src) in enumerate(values)]}
    out = _node({"gaps": {"lang": "en", "states": {pid: {"state": "ok", "attributes": attrs}},
                           "entities": {pid: {"translation_key": "plan", "platform": "daikin_cycle_ml"}}}})
    html = out["cases"]["gaps"]["html"]["today"]
    lines = re.findall(r'<path d="([^"]*)"[^>]*stroke="#0097E0"[^>]*>', html)
    # First two measured points; the adjacent measured-to-forecast transition.
    assert [d.count("L") for d in lines] == [1, 2]
    # The measured endpoint and the isolated forecast after an outage stay visible.
    points = re.findall(r'<circle [^>]*?(?:fill|stroke)="#0097E0"[^>]*>', html)
    assert len(points) == 2


async def test_room_progress(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _states(hass, monkeypatch)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    attrs = base["states"][pid]["attributes"]
    attrs.update(house=None, house_waiting="cooldown_learning", room_learning={"nights": 2, "required": 3})
    result = _node({lang: {**base, "lang": lang} for lang in LANGS})
    for case in result["cases"].values():
        assert any("(2/3)" in n["text"] for n in case["model"]["notes"])
        assert "(2/3)" in case["html"]["today"]
