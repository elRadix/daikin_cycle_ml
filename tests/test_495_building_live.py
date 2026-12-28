"""Building card 1.4.0: the Live tab.

A cross-section of the house from the integration's own states (the
real-integration fixture of the card tests): water from the heat pump to
the emitters (underfloor loops, radiators, fan coils, a mix, two storeys),
heat loss through roof and walls, the floor battery, solar panels, a gas
boiler's chimney, night after sunset. Every part, tile and balance row is a
button with an explanation in EN / NL / FR / IT. Rendered under Node and
clicked in Chromium.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.test_495_building_card import FILES, FRONT, _card_case

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

LANGS = ("en", "nl", "fr", "it", "de", "pl")
KEYS = ["hp", "sup", "ret", "floor", "rad", "fc", "room", "walls", "out", "pv"]


def _live(lang: str = "en", running: bool = True, pv: float | None = None, hybrid: bool = False,
          night: bool = False, **cfg) -> dict:
    c = _card_case(lang if lang != "it" else "en")
    hb = next(k for k, v in c["entities"].items() if v["translation_key"] == "building_heat_balance")
    if running:
        c["states"][hb]["attributes"].update(mode="charging", flow="charging", heat_pump_kw=5.0, balance_kw=0.79, keeps_warm_min=None)
        c["states"][hb]["state"] = "0.79"
    else:
        cid = next(k for k, v in c["entities"].items() if v["translation_key"] == "compressor_running")
        c["states"][cid] = dict(c["states"][cid], state="off")
    # This fixture represents either confirmed space heating or confirmed idle.
    # Compressor-off alone is not evidence that circulation has stopped.
    hid = next((k for k, v in c["entities"].items() if v["translation_key"] == "heating_active"),
               "binary_sensor.daikin_cycle_ml_heating_active")
    c["entities"][hid] = {"platform": "daikin_cycle_ml", "translation_key": "heating_active",
                         "device_id": c["entities"][hb]["device_id"]}
    c["states"][hid] = {"state": "on" if running else "off", "attributes": {}}
    if pv is not None:
        c["states"]["sensor.pv_power"] = {"entity_id": "sensor.pv_power", "state": str(pv), "attributes": {"unit_of_measurement": "W"}}
        cfg["pv_entity"] = "sensor.pv_power"
    if hybrid:
        c["states"]["sensor.daikin_cycle_ml_hybrid_mode"] = {"entity_id": "sensor.daikin_cycle_ml_hybrid_mode", "state": "Hybrid", "attributes": {}}
        c["entities"]["sensor.daikin_cycle_ml_hybrid_mode"] = {"platform": "daikin_cycle_ml", "translation_key": "hybrid_mode", "device_id": "dev1"}
    c["states"]["sun.sun"] = {"entity_id": "sun.sun", "state": "below_horizon" if night else "above_horizon", "attributes": {}}
    return {**c, "lang": lang, "config": {"language": lang, **cfg}}


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinBuildingCardParts, M = P.model;
const out = { T: P.live.T, tabs: M.TABS, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, locale: { language: c.lang } };
  const m = M.buildModel(hass, c.config, {});
  const html = P.render.render(m, c.config);
  const f = P.render.fmt(m.lang), t = P.live.T[m.lang];
  const pops = {};
  for (const k of D.keys) pops[k] = P.live.popText(m, Object.assign({}, m.live, { pop: k }), t, f);
  const L = m.live;
  out.cases[name] = { tab: m.tab, html, pops, live: { floor: L.floor, rad: L.rad, fc: L.fc, up: L.up, boiler: L.boiler,
    solarCovers: L.solarCovers, share: L.share, night: L.night, rps: L.rps, dt: L.dt,
    heat: L.heat, el: L.el, grid: L.grid, pv: L.pv }, ua: m.ua, model: m.model };
}
process.stdout.write(JSON.stringify(out));
"""

CASES = {
    "underfloor": _live("en", emitters="underfloor"),
    "radiators_nl": _live("nl", emitters="radiators"),
    "fan_coils_hybrid": _live("en", emitters="fan_coils", hybrid=True),
    "mixed_fr": _live("fr", emitters="mixed"),
    "two_storeys_it": _live("it", emitters="underfloor", upstairs="radiators+fan_coils"),
    "solar_covers": _live("en", emitters="underfloor", upstairs="radiators", pv=2300),
    "solar_partial_night": _live("nl", emitters="underfloor+fan_coils", pv=400, night=True),
    "off_profile": _live("en", running=False),
    "boiler_option": _live("en", emitters="radiators", boiler="on"),
    "house_keeps": _live("nl", running=False, emitters="radiators"),
}
for _name, _state, _unit, _explicit_kw in (
    ("fallback_w", "5000", "W", None),
    ("fallback_kw", "5", "kW", None),
    ("fallback_wrong_unit", "5000", "kWh", None),
    ("explicit_kw", "9999", "W", 5),
):
    _c = CASES[_name] = _live()
    _balance = next(k for k, v in _c["entities"].items() if v["translation_key"] == "building_heat_balance")
    _thermal = next(k for k, v in _c["entities"].items() if v["translation_key"] == "thermal_power_live")
    _c["states"][_balance]["attributes"]["heat_pump_kw"] = _explicit_kw
    _c["states"][_thermal]["state"] = _state
    _c["states"][_thermal]["attributes"].update(unit_of_measurement=_unit, input_power_w=1230)

for lang in LANGS:
    for reading in ("unknown", "unavailable", "0", "400", "1500"):
        sample = _live(lang, pv=0)
        sample["states"]["sensor.pv_power"]["state"] = reading
        thermal = next(k for k, v in sample["entities"].items() if v["translation_key"] == "thermal_power_live")
        sample["states"][thermal]["attributes"]["input_power_w"] = 1200
        CASES[f"grid_{lang}_{reading}"] = sample

# #655: radiators, compressor off: the whole house holds the heat (learned from night cooling)
_hk = CASES["house_keeps"]
next(v for k, v in _hk["states"].items() if _hk["entities"].get(k, {}).get("translation_key") == "building_heat_balance")[
    "attributes"].update(keeps_warm_min=180, keeps_from="house")


@pytest.fixture(scope="module")
def out() -> dict:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in reversed(FILES)], "cases": CASES, "keys": KEYS}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


for _name, _patch in (("no_sun", {"gains_w": 600, "solar_w": None}), ("no_gains", {"gains_w": None, "solar_w": None}),
                      ("sun", {"gains_w": 600, "solar_w": 900})):
    _c = CASES[_name] = _live()
    next(v for k, v in _c["states"].items() if _c["entities"].get(k, {}).get("translation_key") == "building_heat_loss")[
        "attributes"].update(_patch)


def test_room_text_leaves_out_an_unknown_gain(out):
    """#1881: "up to — W from the sun" while the solar gain is not known."""
    room = {k: out["cases"][k]["pops"]["room"] for k in ("sun", "no_sun", "no_gains")}
    assert "600 W from people and appliances, up to 900 W from the sun." in room["sun"]
    assert room["no_sun"].endswith("600 W from people and appliances.")
    assert "Free heat" not in room["no_gains"] and "—" not in "".join(room.values())


def test_texts_complete_in_every_language(out):
    ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))  # noqa: E731
    en = out["T"]["en"]
    for lang in LANGS[1:]:
        assert set(out["T"][lang]) == set(en), lang
        for k, v in en.items():
            assert ph(out["T"][lang][k]) == ph(v), (lang, k)


def test_live_is_the_first_and_default_tab(out):
    assert out["tabs"][0] == "live"
    assert all(c["tab"] == "live" for c in out["cases"].values())


@pytest.mark.parametrize("name", list(CASES))
def test_every_button_explains_itself(out, name):
    c = out["cases"][name]
    html = c["html"]
    assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html)), name
    keys = set(re.findall(r'data-pop="(\w+)"', html))
    assert {"hp", "sup", "ret", "floor", "room", "walls", "out"} <= keys, keys
    for k in keys:                      # every button in the drawing, tiles and bars has a text
        assert c["pops"][k].strip(), (name, k)
        assert not re.search(r"undefined|NaN|\{\w+\}|null", c["pops"][k]), (name, k, c["pops"][k])
    # the tiles and balance rows are buttons too
    assert html.count('class="tile hot') == 4 and 'class="lvr hot' in html


def test_emitters_per_case(out):
    cs = out["cases"]
    floor = cs["underfloor"]["html"]
    assert floor.count('class="loop"') == 12 and 'class="mani"' in floor and 'class="rad"' not in floor
    rad = cs["radiators_nl"]["html"]
    assert 'class="rad"' in rad and 'class="loop"' not in rad and 'class="mani"' not in rad
    mixed = cs["mixed_fr"]["html"]
    assert 'class="rad"' in mixed and 'class="loop"' in mixed
    two = cs["two_storeys_it"]
    assert two["live"]["up"] == {"floor": False, "rad": True, "fc": True}
    assert 'class="slab"' in two["html"] and 'class="rad"' in two["html"] and 'data-pop="fc"' in two["html"]
    # the profile decides when no option is set (underfloor in the fixture)
    assert cs["off_profile"]["live"]["floor"] is True


def test_device_compressor_and_delta_t(out):
    c = out["cases"]["underfloor"]
    assert c["model"] == "EPRA12EAV3" and ">EPRA12EAV3 · 5.0 kW<" in c["html"]
    assert 'class="rps">32<' in c["html"] and "ΔT 4.0 K · 18.0 l/min" in c["html"]
    assert 'class="fan"' in c["html"] and re.search(r"transform-origin:33px 191px;animation-duration:0\.6[23]s", c["html"])  # 20 / 32 rps
    off = out["cases"]["off_profile"]["html"]
    assert 'class="rps">—<' in off and 'class="dots mv"' not in off                  # no flow when off


def test_chimney_only_with_a_gas_boiler(out):
    cs = out["cases"]
    assert 'class="chim"' in cs["fan_coils_hybrid"]["html"] and cs["fan_coils_hybrid"]["live"]["boiler"]
    assert 'class="chim"' in cs["boiler_option"]["html"]
    assert 'class="chim"' not in cs["underfloor"]["html"]


def test_solar_panels(out):
    cs = out["cases"]
    sun = cs["solar_covers"]
    # 2.3 kW of sun against 0.95 kW: the unit runs on sun, the sun beams to the panels
    assert sun["live"]["solarCovers"] and sun["live"]["share"] == 100
    assert 'class="ou sol"' in sun["html"] and sun["html"].count('class="beam"') == 3 and 'class="pnl"' in sun["html"]
    assert "2.30 kW" in sun["pops"]["pv"] and "100 %" in sun["pops"]["pv"]
    part = cs["solar_partial_night"]
    assert not part["live"]["solarCovers"] and 'class="ou"' in part["html"] and 'class="beam"' not in part["html"]
    assert part["live"]["night"] and 'class="star"' in part["html"] and "lv night" in part["html"]
    assert 'class="pnl"' not in cs["underfloor"]["html"]


@pytest.mark.parametrize("lang", LANGS)
def test_grid_estimate_requires_known_solar_power(out, lang):
    labels = out["T"][lang]
    samples = (("unknown", None, None), ("unavailable", None, None), ("0", 0, 1.2), ("400", 0.4, 0.8), ("1500", 1.5, 0))
    for reading, power, estimate in samples:
        case = out["cases"][f"grid_{lang}_{reading}"]
        data = case["live"]
        assert (data["el"], data["pv"]) == (1.2, power)
        assert data["grid"] == (pytest.approx(estimate) if estimate is not None else None)
        tile = re.search(r'<div class="tile hot[^"]*" data-pop="pv" role="button" tabindex="0">.*?<div class="ts">(.*?)</div>', case["html"])
        assert tile
        popup = case["pops"]["pv"]
        if estimate is None:
            assert tile[1] == ""
            assert popup == labels["p_pv_none"]
            continue
        value = f"{estimate:.2f}"
        if lang != "en":
            value = value.replace(".", ",")
        assert tile[1] == f'{labels["grid"]} {value} kW'
        assert labels["p_pv_grid"].replace("{g}", value) in popup


def test_overview_figures_on_the_live_tab(out):
    """The tiles show what the Overview shows: heat loss ± sigma, peak load,
    W/m² with the insulation class; the walls explain the installer check."""
    c = out["cases"]["underfloor"]
    text = _text(c["html"])
    assert "259 W/K" in text and "± 4 W/K" in text and "7.3 kW" in text and "35 W/m²" in text and "Well insulated" in text
    assert "Installer's calculation" in c["pops"]["walls"] or "installer" in c["pops"]["walls"].lower()
    assert "Well insulated" in c["pops"]["walls"]


def _playwright() -> bool:
    return bool(shutil.which("node")) and subprocess.run(
        ["node", "-e", "require('playwright')"], capture_output=True, check=False).returncode == 0


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 420, height: 1000 } });
  const errors = []; p.on('pageerror', (e) => errors.push(e.message));
  await p.setContent('<html><body><div id="c"></div></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});customElements.define('ha-form', class extends HTMLElement {});" });
  for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
  const res = await p.evaluate(async (c) => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const el = document.createElement('daikin-building-card'); el.setConfig(c.config);
    document.getElementById('c').appendChild(el);
    el.hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, locale: { language: c.lang }, callService: async () => {} };
    await wait(50);
    const R = el.shadowRoot, out = { opened: {}, closed: null, key: null };
    const keys = [...new Set([...R.querySelectorAll('[data-pop]')].map((n) => n.getAttribute('data-pop')).filter(Boolean))];
    for (const k of keys) {
      R.querySelector(`[data-pop="${k}"]`).dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }));
      await wait(20);
      const pop = R.querySelector('.lvpop');
      out.opened[k] = pop ? pop.textContent.length : 0;
      if (pop) { R.querySelector('.lvx').dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true })); await wait(20); }
    }
    out.closed = !R.querySelector('.lvpop');
    const tile = R.querySelector('.tile[data-pop="walls"]'); tile.focus();
    tile.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, composed: true }));
    await wait(20);
    out.key = !!R.querySelector('.lvpop');
    return out;
  }, D.c);
  res.errors = errors; await b.close(); process.stdout.write(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_every_button_is_clickable_in_chromium():
    c = CASES["solar_covers"]
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in reversed(FILES)], "c": c}))
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout)
    assert r["errors"] == []
    assert set(r["opened"]) >= {"hp", "sup", "ret", "floor", "rad", "room", "walls", "out", "pv"}
    assert all(n > 20 for n in r["opened"].values()), r["opened"]       # each opens its explanation
    assert r["closed"] and r["key"]                                      # ✕ closes it; Enter opens it


def test_house_keeps_the_room_warm_655(out):
    t = out["T"]["nl"]
    hp = out["cases"]["house_keeps"]["pops"]["hp"]
    assert t["p_keeps_house"].split("{d}")[0].strip() in hp and "3,0" in hp
    assert t["p_keeps"].split("{d}")[0].strip() not in hp
    assert t["p_keeps_house"].split("{d}")[0].strip() not in out["cases"]["off_profile"]["pops"]["hp"]



def test_live_power_state_conversion_preserves_native_attributes(out):
    cases = out["cases"]
    for name in ("fallback_w", "fallback_kw", "explicit_kw"):
        result = cases[name]
        assert result["live"]["heat"] == 5
        assert result["live"]["el"] == pytest.approx(1.23)
        assert "5.0 kW" in _text(result["html"])
        assert "5,000.0" not in result["html"]
    assert cases["fallback_wrong_unit"]["live"]["heat"] is None


GRID_BROWSER = r"""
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
      el.setConfig(c.config); document.body.append(el);
      el.hass = {...c, language:c.lang};
      window.c = c;
    }, D.case);
    const card = p.locator("daikin-building-card");
    const solar = card.locator('.tile[data-pop="pv"]');
    const popup = card.locator(".lvpop");
    assert.equal(await solar.locator(".ts").textContent(), "", "unavailable is not fresh zero");
    await solar.press("Enter");
    assert.match(await popup.textContent(), /solar power sensor has no value/);
    assert.doesNotMatch(await popup.textContent(), /grid draw/);
    for (const [value, estimate] of [["0","1.20"],["400","0.80"],["1500","0.00"]]) {
      await p.evaluate(state => {
        const c = window.c, id = "sensor.pv_power";
        c.states[id] = {...c.states[id], state, last_updated:new Date(1760000000000 + Number(state) * 1000).toISOString()};
        document.querySelector("daikin-building-card").hass = {...c, language:c.lang};
      }, value);
      assert.equal(await solar.locator(".ts").textContent(), `Estimated grid draw: ${estimate} kW`);
      assert.match(await popup.textContent(), new RegExp(`Estimated grid draw for the heat pump: ${estimate} kW`));
    }
  } finally { await b.close(); }
})().catch(err => {console.error(err); process.exitCode = 1});
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_grid_estimate_and_popup_follow_pv_recovery_in_chromium():
    result = subprocess.run(
        ["node", "-e", GRID_BROWSER],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": CASES["grid_en_unavailable"]}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
