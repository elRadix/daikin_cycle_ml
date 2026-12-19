"""#495 PR 6: native card custom:daikin-building-card.

The building states come from production code (R397): a coordinator with
the heat-loss fit of a simulated house (engine.heat_loss.fit on day rows),
the home profile in its options and the degree-day summary, read through
the sensors' own value_fn / attr_fn; the rest of the card states is the
real-integration fixture. Node renders every tab in EN / NL / FR; Chromium
mounts the element (tabs, phone width, dark, editor) and writes
screenshots to look at (R402).
"""
from __future__ import annotations

import html as _html
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml import sensor as s_mod
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from tests.test_495_heat_loss import _house
from tests.test_508_period_reports_coordinator import _coord
from tests.test_efficiency_native_card import _case
from tests.test_efficiency_native_card import _text as _raw_text
from tests.test_native_cards_responsive import _playwright

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "custom_components/daikin_cycle_ml/frontend"
FILES = ["daikin-building-card.js", "dcm-building-live.js", "dcm-building-render.js", "dcm-building-i18n.js", "dcm-building-model.js"]
SHOTS = Path(tempfile.gettempdir()) / "dcm-building-shots"
TABS = ["live", "overview", "battery", "heat_loss", "degree_days", "profile"]
KEYS = ["building_heat_loss", "building_peak_load", "building_specific_load", "degree_days_today", "heat_per_degree_day",
        "building_heat_balance"]
OBJ = {
    "de": ["warmeverlust_des_gebaudes", "spitzenlast_des_gebaudes", "spezifische_heizlast_des_gebaudes",
           "gradtage_heute", "warmemenge_pro_gradtag", "warmebilanz_des_gebaudes"],
    "en": ["building_heat_loss", "building_peak_load", "building_specific_load", "degree_days_today", "heat_per_degree_day",
           "building_heat_balance"],
    "nl": ["warmteverlies_woning", "piekvermogen_woning", "specifiek_vermogen_woning", "graaddagen_vandaag", "warmte_per_graaddag",
           "warmtebalans_woning"],
    "fr": ["deperditions_du_logement", "puissance_de_pointe_du_logement", "puissance_specifique_du_logement",
           "degres_jours_aujourd_hui", "chaleur_par_degre_jour", "bilan_thermique_du_logement"],
}
PROFILE = {"floor_area_m2": 210, "home_type": "detached", "build_period": "renovated", "heating_system": "underfloor",
           "screed_thickness_cm": 7, "design_temp_c": -8, "ref_indoor_c": 20, "calc_heat_loss_w": 8500}

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _text(h: str) -> str:
    return _html.unescape(_raw_text(h))


# #655: the whole house learned from night cooling (the learner's output shape)
HOUSE = {"v": 1, "nights": 7, "published": True, "confidence": "medium", "tau_h": 46.0, "tau_p25_h": 41.0,
         "tau_p75_h": 52.0, "capacity_kwh_k": 12.0, "cools_1k_h": 3.2}


def _building_states(options: dict, days: int = 40, running: bool = False, house: dict | None = HOUSE) -> dict:
    """key -> (state, attributes) as the sensors publish them."""
    import datetime as dt
    c = _coord()
    c.options = dict(options, degree_day_scheme="be1515")
    rows = [(age, {**row, "day": (dt.date(2026, 11, 28) - dt.timedelta(days=age + 1)).isoformat()})
            for age, row in _house(260.0, 220.0, 2000.0, n=days)]
    rows[3] = (3, {**rows[3][1], "indoor_drift": 0.9})          # one day left out
    rows[5] = (5, {**rows[5][1], "building_reconstructed": True, "heat_sh_s": 80000})   # rebuilt, 93 %
    c._heat_loss = hl.fit(rows)
    # what async_refresh_report_summary adds: the heat at minimum speed (2.6 kW
    # flat) and the turnover point, (260 x 21 - 220 - 2600) / 260 = 10.2 °C
    pmin = hl.pmin_fit([(t, 2.6) for t in range(-2, 10)] * 2)
    c._heat_loss.update(pmin=pmin, turnover_c=hl.turnover(c._heat_loss, pmin))
    c._degree_day_summary = {"yesterday": 11.2, "season_since": "2026-10-01", "prev_means": {},
                             "week": {"kwh": 412.0, "dd": 78.4, "days": 7, "kwh_per_dd": 5.26},
                             "month": {"kwh": 1530.0, "dd": 290.0, "days": 30, "kwh_per_dd": 5.28},
                             "season": {"kwh": 2410.0, "dd": 455.0, "days": 58, "kwh_per_dd": 5.3}}
    c._outdoor_sum, c._outdoor_s, c._outdoor_min, c._outdoor_max = 4.2 * 36000, 36000.0, 1.0, 7.0
    # the heat balance through the coordinator's own tick (#495 PR 7): one
    # hour of heating, then the compressor state asked for
    from types import SimpleNamespace
    from custom_components.daikin_cycle_ml.const import ATTR_OUTDOOR_AIR_R1T
    from tests.test_495_building_day import HEAT
    view = {**HEAT, ATTR_OUTDOOR_AIR_R1T: 5.2}
    c.house_cooldown = house
    c.detector = SimpleNamespace(state="running")
    c._tick_battery(view, 3600, 22.2)
    c.detector = SimpleNamespace(state="running" if running else "idle")
    c._tick_battery(view, 300, 22.2)
    defs = {d["key"]: d for d in s_mod.SENSOR_DEFS}
    out = {}
    for k in KEYS:
        v = defs[k]["value_fn"](None, c)
        out[k] = ("unknown" if v is None else str(v), json.loads(json.dumps(defs[k]["attr_fn"](None, c), default=str)))
    return out


def _card_case(lang: str, options: dict | None = None, days: int = 40, running: bool = False, house: dict | None = HOUSE) -> dict:
    c = _case(lang)
    hp = next(k for k, v in c["entities"].items() if v["translation_key"] == "hp_specs")
    prefix = re.sub(r"_(hp_specs|wp_specs|caracteristiques_de_la_pac|technische_daten_der_warmepumpe)$", "", hp)
    c["entities"] = {k: dict(v, device_id="dev1") for k, v in c["entities"].items()}
    for key, obj, (state, attrs) in zip(KEYS, OBJ[lang], _building_states(PROFILE if options is None else options, days, running, house).values(),
                                        strict=True):
        eid = prefix + "_" + obj
        c["entities"][eid] = {"platform": "daikin_cycle_ml", "translation_key": key, "device_id": "dev1"}
        c["states"][eid] = {"entity_id": eid, "state": state, "attributes": attrs,
                            "last_updated": "2026-11-28T10:00:00+00:00"}
    c["devices"] = {"dev1": {"config_entries": ["entry_9"]}}
    return c


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  setInterval: () => 0, clearInterval: () => 0,
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
const defined = [];
for (const f of D.files) { vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f }); defined.push(Object.keys(ctx.customElements._d).length); }
const P = win.DaikinBuildingCardParts, M = P.model;
const out = { defined, tags: Object.keys(ctx.customElements._d), picker: win.customCards, i18n: P.i18n, liveTexts: P.live.T, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, locale: { language: c.lang } };
  const res = {};
  for (const tab of D.tabs) {
    const m = M.buildModel(hass, c.config || {}, { tab, pop: c.pop });
    res[tab] = P.render.render(m, c.config || {});
    if (tab === 'overview') res.model = { lang: m.lang, ok: m.ok, published: m.published, ua: m.ua, learning: m.learning,
      installer: m.installer, cls: m.specific.cls, points: m.chart ? m.chart.pts.length : 0,
      line: m.chart && m.chart.line, newest: m.chart && m.chart.newest, profileSet: m.profileSet, ids: m.ids };
  }
  out.cases[name] = res;
}
out.inst = [M.installerVerdict(-10), M.installerVerdict(-30), M.installerVerdict(40), M.installerVerdict(null)];
out.esc = P.render.render(M.buildModel({ states: {}, entities: {} }, {}, {}), { title: '<script>x</script>' });
process.stdout.write(JSON.stringify(out));
"""


def _run(cases: dict) -> dict:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases, "tabs": TABS}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_building_card_under_node():
    cases = {lang: _card_case(lang) for lang in ("en", "nl", "fr", "de")}
    cases["learning"] = _card_case("en", {}, days=8)
    cases["charging"] = _card_case("fr", running=True)
    cases["no_flow"] = _card_case("nl", {})
    for st in cases["no_flow"]["states"].values():
        if "rejected" in st["attributes"]:
            st["state"] = "unknown"
            st["attributes"].update(published=False, reason="no_flow_measurement", points=[], ua_w_k_learning=None,
                                    valid_days=0, rejected={"low_coverage": 40})
    # reported install: profile set, heat loss still learning, first season (no last season)
    cases["reported"] = _card_case("en", {"floor_area_m2": 228, "heating_system": "underfloor",
                                          "screed_thickness_cm": 8}, days=8)
    for st in cases["reported"]["states"].values():
        if "week" in st["attributes"] and "season" in st["attributes"]:
            st["attributes"]["last_season"] = {"kwh": 0, "dd": 0, "days": 0, "kwh_per_dd": None, "dd_all": 0}
    cases["last_season"] = _card_case("en")
    for st in cases["last_season"]["states"].values():
        if "week" in st["attributes"] and "season" in st["attributes"]:
            st["attributes"]["last_season"] = {"kwh": 2200, "dd": 430, "days": 58, "kwh_per_dd": 5.12, "dd_all": 430}
    cases["no_entity"] = {**_case("en"), "entities": {}, "states": {}}
    cases["title"] = {**_card_case("en"), "config": {"title": "My <b>", "default_tab": "profile"}}
    for lang in ("en", "nl", "fr"):   # #655: radiators, the house holds the heat
        cases["house_" + lang] = _card_case(lang, dict(PROFILE, heating_system="radiators"))
    cases["no_house"] = _card_case("en", house=None)
    out = _run(cases)

    assert out["tags"] == ["daikin-building-card", "daikin-building-card-editor"]
    assert out["defined"][-1] == 2 and out["defined"][0] == 0          # defined once every part is loaded
    assert out["picker"][0]["type"] == "daikin-building-card"

    def keys(d, pre=""):
        return {pre + k for k in d} | {x for k, v in d.items() if isinstance(v, dict) for x in keys(v, pre + k + ".")}
    assert keys(out["i18n"]["en"]) == keys(out["i18n"]["nl"]) == keys(out["i18n"]["fr"]) == keys(out["i18n"]["it"]) == keys(out["i18n"]["de"])

    for lang in ("en", "nl", "fr", "de"):
        c = out["cases"][lang]
        mdl = c["model"]
        T = out["i18n"][lang]
        assert mdl["ok"] and mdl["lang"] == lang and mdl["published"] and abs(mdl["ua"] - 260) < 8
        assert all(mdl["ids"][k] for k in KEYS), mdl["ids"]
        assert mdl["installer"] in ("close", "below")
        assert "kW nominal" not in _text(c["overview"]) and "nominaal" not in _text(c["overview"])
        assert mdl["cls"] == "good" and mdl["points"] == 39 and mdl["newest"] == "2026-11-27"
        assert mdl["line"][0]["x"] < mdl["line"][1]["x"] and mdl["profileSet"]
        for tab in TABS:
            h = c[tab]
            assert T["tabs"][tab] in _text(h), (lang, tab)
            assert "EPRA12EAV3" in h and "undefined" not in h and "NaN" not in h and "[object" not in h, (lang, tab)
            assert re.search(r'data-tab="' + tab + r'" aria-selected="true"', h), (lang, tab)
        assert T["cls"]["good"] in _text(c["overview"]) and T["installer"] in _text(c["overview"])
        assert "<svg" in c["heat_loss"] and c["heat_loss"].count("<circle") == 39
        assert T["rej"]["room_drift"] in _text(c["heat_loss"])
        assert T["win"]["season"] in _text(c["degree_days"]) and ("5,26" in c["degree_days"] or "5.26" in c["degree_days"])
        # every tab links to the guide, at the section for that tab
        for tab, anchor in (("overview", "1-what-you-get"), ("battery", "7-the-thermal-battery"),
                            ("heat_loss", "4-how-the-heat-loss-ua-is-measured"), ("degree_days", "8-degree-days"),
                            ("profile", "3-setup")):
            assert "docs/BUILDING.md#" + anchor in c[tab] and T["doc"] in _text(c[tab])
        # the profile tab is a form with the saved values
        pf = c["profile"]
        assert 'data-pf="floor_area_m2"' in pf and 'value="210"' in pf and 'data-act="save-profile"' in pf
        assert '<option value="detached" selected>' + T["choice"]["home_type"]["detached"] in pf
        assert '<option value="underfloor" selected>' in pf and 'data-pf="room_source"' in pf
        # the newest day and the steady-night / last-season extras
        assert T["lg_rec"] in _text(c["heat_loss"]) and T["lg_low"] in _text(c["heat_loss"])
        assert 'fill="none" stroke=' in c["heat_loss"] and 'fill-opacity="0.85"' in c["heat_loss"]
        B = T["battery"]
        assert B["title"] in _text(c["battery"]) and B["modes"]["off"] in _text(c["battery"])
        assert 'class="on">' + B["modes"]["off"] in c["battery"] and B["flow"]["discharging"] in _text(c["battery"])
        assert c["battery"].count('class="seg on"') >= 1 and ("22.2" in c["battery"] or "22,2" in c["battery"])
        assert "≈ 10 °C" in _text(c["battery"]) and ("20 °C" in _text(c["battery"])) and "kWh" in c["battery"]
    learning = out["cases"]["learning"]
    assert learning["model"]["published"] is False and learning["model"]["learning"] is not None
    assert "Learning: 7 of 14 valid days" in _text(learning["overview"]) and "stroke-dasharray" in learning["heat_loss"]
    assert "No home profile yet" in _text(learning["profile"]) and "Set the floor area" in _text(learning["overview"])
    assert learning["model"]["installer"] is None
    # a provisional fit shows no gains / r², the area set waits for the heat loss,
    # an empty last season is not shown, the battery says how far the learning is
    assert "Internal gains" not in _text(learning["heat_loss"]) and "r²" not in _text(learning["heat_loss"])
    rep = out["cases"]["reported"]
    assert "Floor area 228 m² set" in _text(rep["overview"]) and "Set the floor area" not in _text(rep["overview"])
    assert "Same period last season" not in _text(rep["degree_days"])
    assert "Learning: 7 of 14 valid days." in _text(rep["battery"])
    assert "Same period last season" in _text(out["cases"]["last_season"]["degree_days"])
    assert "Internal gains" in _text(out["cases"]["en"]["heat_loss"])
    ch = out["cases"]["charging"]["battery"]
    assert "En charge" in _text(ch) and 'class="on">Charge' in ch and "le sol le stocke" in _text(ch)
    lb = out["cases"]["learning"]["battery"]
    assert "Indiquez" not in _text(lb) and "Set the heat emitters" in _text(lb)
    assert "once the heat loss of the house is measured" in _text(lb)
    nf = out["cases"]["no_flow"]
    assert "Geen debietmeting" in _text(nf["overview"]) and "Nog geen geldige dagen" in _text(nf["heat_loss"])
    assert "not found" in _text(out["cases"]["no_entity"]["overview"])
    title = out["cases"]["title"]
    assert "My &lt;b&gt;" in title["overview"] and "&lt;script&gt;" in out["esc"]
    assert out["inst"] == ["close", "below", "above", None]
    # #655: "keeps warm" from the whole house on radiators, the cooling line on every system
    for lang in ("en", "nl", "fr"):
        B = out["i18n"][lang]["battery"]
        hb = _text(out["cases"]["house_" + lang]["battery"])
        assert B["say"]["off_house"].split("{d}")[0] in hb and B["no_cap"] in hb
        assert B["cools"].split("{h}")[0] in hb and ("3.2" in hb or "3,2" in hb) and "7" in hb
        assert B["say"]["off"].split("{t}")[0] not in hb
        assert B["cools"].split("{h}")[0] in _text(out["cases"][lang]["battery"])     # underfloor: line too
    nh = _text(out["cases"]["no_house"]["battery"])
    assert out["i18n"]["en"]["battery"]["cools"].split("{h}")[0] not in nh


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone', 390, false, 'en'], ['desktop', 900, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1200 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (D) => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const c = D.cases[D.lang];
      const el = document.createElement('daikin-building-card'); el.setConfig({});
      document.getElementById('c').appendChild(el);
      el._savedCalls = [];
      el.hass = { states: c.states, entities: c.entities, devices: c.devices, language: D.lang, locale: { language: D.lang },
        callService: async (d, sv, data) => { el._savedCalls.push([d, sv, data]); } };
      await wait(50);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const res = { tabs: {}, overflow: {} };
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      for (const t of D.tabs) { q(`[data-tab="${t}"]`).click(); await wait(30); res.tabs[t] = q('.panel').textContent.length; res.overflow[t] = fits(); }
      q('.tabs [data-tab="overview"]').click(); await wait(30);
      const shortcut = q('.profile-check');
      res.shortcut = shortcut !== null;
      if (shortcut) {
        shortcut.click(); await wait(30);
        res.profileOpened = q('.tabs [data-tab="profile"]').getAttribute('aria-selected') === 'true';
      }
      const before = R.getElementById('root').firstChild;
      el.hass = Object.assign({}, el.hass); await wait(30);
      res.kept = R.getElementById('root').firstChild === before;
      q('[data-tab="profile"]').click(); await wait(30);
      const area = q('[data-pf="floor_area_m2"]'); area.value = '185'; area.dispatchEvent(new Event('input', { bubbles: true }));
      const rs = q('[data-pf="room_source"]'); rs.value = 'combined';
      q('[data-act="save-profile"]').click(); await wait(60);
      res.saved = el._savedCalls; res.status = q('.pfa [role="status"]') && q('.pfa [role="status"]').textContent;
      res.areaKept = q('[data-pf="floor_area_m2"]').value;
      area.value = '9999'; q('[data-act="save-profile"]').click(); await wait(30);
      res.bad = q('.pfa .err') && q('.pfa .err').textContent;
      const ed = document.createElement('daikin-building-card-editor'); ed.hass = el.hass; ed.setConfig({});
      res.editor = ed.querySelector('ha-form').schema.map((s) => s.name);
      let bad = null; try { el.setConfig({ default_tab: 'nope' }); } catch (e) { bad = e.message; }
      res.badTab = bad;
      return res;
    }, { cases: D.cases, lang, tabs: D.tabs });
    out[name].errors = errors;
    for (const t of D.tabs) {
      await p.evaluate((t) => { const el = document.querySelector('daikin-building-card'); el.setConfig({ default_tab: t }); }, t);
      await p.waitForTimeout(60);
      await p.screenshot({ path: `${D.shots}/${name}-${t}.png`, fullPage: true });
    }
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_building_card_in_chromium():
    SHOTS.mkdir(exist_ok=True)
    data = {"files": [str(FRONT / f) for f in FILES], "cases": {"en": _card_case("en"), "nl": _card_case("nl", dict(PROFILE, floor_area_m2=9))},
            "tabs": TABS, "shots": str(SHOTS)}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["phone"]["shortcut"] is False
    assert out["desktop"]["shortcut"] is True and out["desktop"]["profileOpened"] is True
    for name, r in out.items():
        assert r["errors"] == [], (name, r["errors"])
        assert all(v > 40 for v in r["tabs"].values()), r["tabs"]
        assert all(r["overflow"].values()), (name, r["overflow"])       # no horizontal scroll
        assert r["kept"]                                                # same states: no redraw
        assert r["editor"] == ["device_id", "title", "default_tab", "language", "pv_entity", "emitters", "upstairs", "night", "boiler"]
        assert "default_tab must be one of" in r["badTab"]
        # the profile form saves through set_home_profile with the entry id
        dom, svc, data = r["saved"][0]
        assert (dom, svc) == ("daikin_cycle_ml", "set_home_profile") and data["entry_id"] == "entry_9"
        assert data["floor_area_m2"] == 185 and data["room_source"] == "combined" and data["home_type"] == "detached"
        assert data["outdoor_sensor_entity"] is None and r["areaKept"] == "185" and r["status"]
        assert r["bad"] and len(r["saved"]) == 1                      # out of range: not sent
    assert (SHOTS / "phone-overview.png").exists() and (SHOTS / "desktop-heat_loss.png").exists()


PERF_FILES = ["daikin-performance-card.js", "dcm-performance-render.js", "dcm-performance-model.js"]
PERF = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  setInterval: () => 0, clearInterval: () => 0,
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinPerformanceCardParts, out = {};
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, locale: { language: c.lang } };
  const m = P.model.buildModel(hass, {});
  out[name] = { house: m.house, html: P.render.render(m, {}, {}) };
}
process.stdout.write(JSON.stringify(out));
"""


def test_performance_card_house_line():
    cases = {lang: _card_case(lang) for lang in ("en", "nl", "fr", "de")}
    cases["learning"] = _card_case("en", {}, days=8)
    cases["none"] = _case("en")
    proc = subprocess.run(["node", "-e", PERF], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in PERF_FILES], "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for lang, word in (("en", "House: needs about"), ("nl", "Woning: vraagt ongeveer"), ("fr", "Logement : demande environ")):
        h = out[lang]["house"]
        tp = next(s for s in cases[lang]["states"].values()
                  if s["entity_id"].startswith("sensor.") and "outdoor_c" in s["attributes"])
        t_out = tp["attributes"]["outdoor_c"]
        ua_state = next(s for s in cases[lang]["states"].values() if "ua_w_k_learning" in s["attributes"])
        a = ua_state["attributes"]
        assert h["needKw"] == pytest.approx((float(ua_state["state"]) * (a["t_in_mean"] - t_out) - a["gains_w"]) / 1000)
        assert word in _text(out[lang]["html"]) and "W/K" in out[lang]["html"]
    assert out["learning"]["house"] is None and "🏠" not in out["learning"]["html"]
    assert out["none"]["house"] is None


def test_heat_loss_guidance_632():
    cases = {}
    for lang in ("en", "nl", "fr", "it"):
        sensor_lang = "en" if lang == "it" else lang
        for label, area, days, scatter in (
            ("regular", 210, 40, False), ("small", 9, 40, True),
            ("dense", 31, 40, False), ("learning", 210, 8, True),
        ):
            case = _card_case(sensor_lang, dict(PROFILE, floor_area_m2=area), days=days)
            case["lang"] = lang
            case["pop"] = "walls"
            for state in case["states"].values():
                attrs = state["attributes"]
                if "ua_w_k_learning" in attrs:
                    attrs["scatter"] = scatter
                if label == "dense" and attrs.get("floor_area_m2") == 31 and "class" in attrs:
                    state["state"] = "251"
            cases[label + "_" + lang] = case
    out = _run(cases)
    for lang in ("en", "nl", "fr", "it"):
        regular, small, dense, learning = [out["cases"][label + "_" + lang]
                                            for label in ("regular", "small", "dense", "learning")]
        T = out["i18n"][lang]
        assert "210 m²" in _text(regular["overview"])
        assert "class=\"pill\"" in regular["overview"]
        assert 'class="pill"' in regular["live"]
        for suspect, area in ((small, 9), (dense, 31)):
            assert 'class="pill"' not in suspect["live"]
            live = _text(suspect["live"])
            assert T["cls"]["poor"] not in live
            assert T["area_check"].replace("{a}", str(area)) in live
            assert "259 W/K" in live and ("7.3 kW" in live or "7,3 kW" in live)
            h = suspect["overview"]
            assert "class=\"pill\"" not in h
            assert 'class="tab profile-check" data-tab="profile"' in h
        assert T["fit_scatter"] in _text(small["overview"])
        assert T["fit_scatter"] in _text(small["heat_loss"])
        assert T["fit_scatter"] not in _text(regular["overview"])
        assert T["fit_scatter"] not in _text(learning["overview"])
        assert T["provisional_gains"] in _text(learning["overview"])


PLAUSIBILITY_BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8")); const {chromium} = require("playwright");
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport:{width:390,height:900}});
    await p.setContent("<html><body></body></html>");
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {})"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(c => {
      const el = document.createElement("daikin-building-card");
      el.setConfig({}); document.body.append(el);
      el.hass = {...c, language:c.lang};
    }, D.case);
    const card = p.locator("daikin-building-card");
    await card.locator(".tabs [data-tab=overview]").click();
    assert.equal(await card.locator(".profile-check").count(), 1);
    await card.locator(".tabs [data-tab=live]").click();
    const walls = card.locator('.tile[data-pop="walls"]');
    assert.equal(await walls.locator(".pill").count(), 0, "implausible classification in Live");
    assert.deepEqual(await walls.locator(".tv").allTextContents(), ["259 W/K", "7.3 kW"]);
    await walls.first().press("Enter");
    const popup = await card.locator(".lvpop").textContent();
    assert.match(popup, /Check the heated floor area/);
    assert.doesNotMatch(popup, /Poorly insulated/);
  } finally { await b.close(); }
})().catch(err => {console.error(err); process.exitCode = 1});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_plausibility_live_wall_popup_in_chromium():
    case = _card_case("en", dict(PROFILE, floor_area_m2=20))
    proc = subprocess.run(
        ["node", "-e", PLAUSIBILITY_BROWSER], text=True, capture_output=True, timeout=60, check=False,
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": case}),
    )
    assert proc.returncode == 0, proc.stderr
