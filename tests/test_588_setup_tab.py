"""#588: the Setup tab of the five native cards (frontend/dcm-setup.js).

A "Setup" button under each card opens a panel: card and integration
versions and the model; the status of every input the card needs, with what
to do when one is missing (the #571 reporter had no room sensor, no weather
forecast and no floor area); the rules and numbers the card judges by; the
card's own Configure settings, saved through set_card_settings; links to the
card's guide and related docs; a bug report prefilled with card, versions and
model; the diagnostics buttons. The panel is rendered from the response of
the real integration (get_card_setup), in EN / NL / FR / IT.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from custom_components.daikin_cycle_ml import card_setup as cs
from custom_components.daikin_cycle_ml.const import DOMAIN, VERSION
from custom_components.daikin_cycle_ml.frontend import CARD_FILES
from tests import test_495_building_card as bc
from tests.test_588_card_setup import _setup
from tests.test_native_cards_responsive import _playwright

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "custom_components/daikin_cycle_ml/frontend"
SETUP = str(FRONT / "dcm-setup.js")
LANGS = ["en", "nl", "fr", "it", "de", "pl"]
SHOTS = Path(tempfile.gettempdir()) / "dcm-setup-shots"
CARD_JS = {"daily_summary": "daikin-daily-summary-card.js", "efficiency": "daikin-efficiency-card.js",
           "performance": "daikin-performance-card.js", "reports": "daikin-reports-card.js", "building": "daikin-building-card.js",
           "planner": "daikin-planner-card.js"}

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")

RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
vm.runInContext(fs.readFileSync(D.file, 'utf8'), vm.createContext({ window: win, URLSearchParams, Event: class {} }));
const S = win.DcmSetup, out = { I18N: S.I18N, CARDS: S.CARDS, DOCS: S.DOCS, html: {}, bar: {} };
const hass = (admin) => ({ user: { is_admin: admin }, config: { version: '2026.12.1' },
  states: { 'sensor.living_room': {}, 'sensor.outdoor': {}, 'weather.home': {}, 'light.x': {} } });
for (const [name, c] of Object.entries(D.cases)) {
  out.html[name] = S.render(c.card, '9.9.9', c.lang, { data: c.data, form: c.form }, hass(c.admin !== false));
  out.bar[name] = S.barHtml(c.lang, '9.9.9', false, { data: c.data });
}
out.loading = S.render('reports', '1', 'nl', {}, hass(true));
out.error = S.render('reports', '1', 'en', { error: 'boom' }, hass(true));
const f = D.cases.en_efficiency.data.fields;
out.changes = [
  S.changes(f, {}),
  S.changes(f, { good_dt_threshold_k: '4.5', indoor_temp_sensor: ' sensor.living_room ', comfort_min_c: '' }),
  S.changes(f, { good_dt_threshold_k: String(f[0].value) }),
  S.changes(D.cases.en_reports.data.fields, { degree_day_scheme: 'nl18', weather_entity: '' }),
  S.changes(D.cases.set_efficiency.data.fields, { good_dt_threshold_k: '', indoor_temp_sensor: '' }),
];
process.stdout.write(JSON.stringify(out));
"""


async def _responses(hass, hass_admin_user=None) -> dict:
    """get_card_setup of every card in every language; plus one after a save."""
    entry = await _setup(hass)
    cases = {}
    for lang in LANGS:
        for card in cs.CARDS:
            data = await hass.services.async_call(DOMAIN, "get_card_setup", {"card": card, "language": lang},
                                                  blocking=True, return_response=True)
            cases[f"{lang}_{card}"] = {"card": card, "lang": lang, "data": data}
    hass.states.async_set("sensor.living_room", "21.0")
    hass.config_entries.async_update_entry(entry, options={**entry.options, "indoor_temp_sensor": "sensor.living_room",
                                                           "good_dt_threshold_k": 4.0})
    data = await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "efficiency", "language": "en"},
                                          blocking=True, return_response=True)
    cases["set_efficiency"] = {"card": "efficiency", "lang": "en", "data": data, "form": {"msg": "Saved", "err": False}}
    cases["readonly"] = {"card": "daily_summary", "lang": "nl", "data": cases["nl_daily_summary"]["data"], "admin": False}
    assert await hass.config_entries.async_unload(entry.entry_id)
    return cases


def _node(cases: dict) -> dict:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"file": SETUP, "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _keys(d: dict, pre: str = "") -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        out |= _keys(v, f"{pre}{k}.") if isinstance(v, dict) else {pre + k}
    return out


def _text(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace("&#39;", "'").replace("&amp;", "&")


async def test_setup_panel_from_the_integration(hass):
    cases = await _responses(hass)
    out = _node(cases)
    T = out["I18N"]
    # every language has every text; every check and rule the integration sends has a name
    for lang in LANGS:
        assert _keys(T[lang]) == _keys(T["en"]), lang
    assert set(out["CARDS"]) == set(cs.CARDS)
    template = yaml.safe_load((ROOT / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text())
    areas = next(b for b in template["body"] if b.get("id") == "area")["attributes"]["options"]
    for card, spec in out["CARDS"].items():
        assert (ROOT / "dashboard/cards" / spec["dir"] / "README.md").exists(), card
        assert spec["area"] in areas, card
    assert all((ROOT / p).exists() for p in out["DOCS"].values())
    for name, c in cases.items():
        lang, h, d = c["lang"], out["html"][name], c["data"]
        t, tx = T[lang], _text(out["html"][name])
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", h), name
        # versions and model
        assert f"{t['card']} 9.9.9" in tx and f"{t['integration']} {VERSION}" in tx and "ERGA08EVH7" in tx, name
        assert t["names"][c["card"]] in tx
        # every check: its name and status word; a missing one says what to do
        for ck in d["checks"]:
            assert ck["key"] in t["ck"], ck
            assert f'class="i {ck["status"]}"' in h
        for k in d["rules"]:
            assert k in t["rl"], k
            assert t["rl"][k] in tx.replace("&#39;", "'"), (name, k)
        if c["card"] == "planner":                    # #672: the planner's settings live in its Settings tab
            assert 'data-sf=' not in h and 'data-ds="tab"' in h and t["tab"] in tx.replace("&#39;", "'"), name
        else:                                          # the settings with Configure's labels; an input per field
            assert re.findall(r'data-sf="(\w+)"', h) == [f["key"] for f in d["fields"]], name
            for f in d["fields"]:
                assert f["label"] in tx, (name, f["key"])
        # docs: the card's guide first, then related docs; a prefilled bug report
        links = re.findall(r'href="(https://github.com/[^"]+)"', h)
        assert links[0].endswith(f"dashboard/cards/{out['CARDS'][c['card']]['dir']}/README.md"), name
        issue = next(u for u in links if "/issues/new?" in u).replace("&amp;", "&")
        assert "template=bug_report.yml" in issue and "model=erga08evh7" in issue and "ha_version=2026.12.1" in issue
    # the reporter's missing inputs, worded with what to do (EN and NL)
    b = _text(out["html"]["en_building"])
    for key in ("room", "weather", "floor_area"):
        assert T["en"]["hint"][key] in b, key
    assert "0 of 14 steady days" in b
    assert T["nl"]["hint"]["room"] in _text(out["html"]["nl_efficiency"])
    # the bar counts what needs a look; a saved room sensor turns OK
    n = sum(ck["status"] in ("missing", "warn") for ck in cases["en_building"]["data"]["checks"])
    assert f"{n} to check" in _text(out["bar"]["en_building"]) and n >= 4
    room = next(ck for ck in cases["set_efficiency"]["data"]["checks"] if ck["key"] == "room")
    assert room["status"] == "ok" and T["en"]["hint"]["room"] not in _text(out["html"]["set_efficiency"])
    assert 'value="4"' in out["html"]["set_efficiency"] and "default 5 K" in _text(out["html"]["set_efficiency"])
    assert 'role="status">Saved' in out["html"]["set_efficiency"]
    # an entity field offers the entities of its domain
    assert '<datalist id="dsl-weather"><option value="weather.home"></option></datalist>' in out["html"]["en_reports"]
    # not an administrator: read-only with a note, no save button
    ro = out["html"]["readonly"]
    assert T["nl"]["admin"] in _text(ro) and 'data-ds="save"' not in ro and ro.count(" disabled") == len(cases["readonly"]["data"]["fields"])
    assert "Laden" in out["loading"] and "boom" in out["error"]
    # what a save sends: only changed values; an emptied field restores the default
    none, one, same, rep, cleared = out["changes"]
    assert none == {} and same == {}
    assert one == {"good_dt_threshold_k": 4.5, "indoor_temp_sensor": "sensor.living_room"}
    assert rep == {"degree_day_scheme": "nl18"}
    assert cleared == {"good_dt_threshold_k": None, "indoor_temp_sensor": None}


async def test_no_internal_rules_or_empty_default(hass):
    """#1881: "[object Object]" and "default null kW" in the settings."""
    cases = await _responses(hass)
    for name, c in cases.items():
        c["data"]["rules"].update(be_price_contracts=[{"id": "a"}], be_price_previous_export="sensor.injection_a")
        if name.endswith("_efficiency"):
            c["data"]["fields"][0].update(set=True, value=5, default=None, unit="kW")
    for name, html in _node(cases)["html"].items():
        assert "be_price" not in html and "[object" not in html and "null kW" not in html, name


def test_every_card_mounts_the_setup_tab():
    assert CARD_FILES[0] == "dcm-setup.js"
    for card, f in CARD_JS.items():
        src = (FRONT / f).read_text()
        assert f'window.DcmSetup.mount(this, {{ card: "{card}", version: CARD_VERSION' in src, f
        assert "entry: dcmDiagEntry" in src and 'addEventListener("dcm-setup-ready"' in src, f


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang, setupFirst] of [['phone', 390, false, 'en', true], ['desktop', 900, true, 'nl', false], ['polish', 390, false, 'pl', true]]) {
    const p = await b.newPage({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 1, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    /* phone: the Setup file loads first; desktop: after the card (it mounts on the ready event) */
    const files = setupFirst ? [D.setup].concat(D.files) : D.files;
    for (const f of files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async ({ D, lang, late }) => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const c = D.cases[lang], resp = D.resp[lang];
      const el = document.createElement('daikin-building-card'); el.setConfig({});
      document.getElementById('c').appendChild(el);
      const calls = [];
      el.hass = { states: c.states, entities: c.entities, devices: { dev1: { config_entry_id: resp.entry_id } }, language: lang, locale: { language: lang },
        user: { is_admin: true }, config: { version: '2026.12.1' }, callService: async () => {},
        callApi: async () => ({}),
        callWS: async (msg) => { calls.push(msg); if (msg.service === 'set_card_settings') return { response: { changed: ['x'] } };
          return { response: resp }; } };
      await wait(60);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const res = { before: !!q('[data-card-settings]') };
      if (late) { const s = document.createElement('script'); s.textContent = late; document.head.appendChild(s); await wait(60); }
      res.mounted = !!q('[data-card-settings]') && !q('.dsb [data-ds="toggle"]');
      res.diagHidden = !q('[data-diag="save"]').offsetParent;
      q('[data-card-settings]').click(); await wait(80);
      res.rootHidden = R.getElementById('root').hasAttribute('data-ds-screen') && !!q('[data-ds-header]').offsetParent;
      res.expanded = q('[data-card-settings]').getAttribute('aria-expanded') === 'true';
      res.diagShown = !!q('[data-diag="save"]').offsetParent;
      res.panel = q('.dsp').textContent;
      res.overflow = document.documentElement.scrollWidth <= window.innerWidth + 1;
      const room = q('[data-sf="indoor_temp_sensor"]'); room.value = 'sensor.living_room';
      q('[data-ds="save"]').click(); await wait(60);
      res.status = q('.dsa [role="status"]') && q('.dsa [role="status"]').textContent;
      const count = calls.filter(m => m.service === 'set_card_settings').length;
      el.hass = {...el.hass, user:{id:'fixture-unknown-role'}};
      await wait(60);
      res.readOnly = !!q('[data-sf="indoor_temp_sensor"]')?.disabled && !q('[data-ds="save"]')
        && calls.filter(m => m.service === 'set_card_settings').length === count;
      res.calls = calls;
      return res;
    }, { D, lang, late: setupFirst ? null : fs.readFileSync(D.setup, 'utf8') });
    out[name].errors = errors;
    await p.screenshot({ path: `${D.shots}/${name}-setup.png`, fullPage: true });
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


async def test_setup_tab_in_chromium(hass):
    SHOTS.mkdir(exist_ok=True)
    entry = await _setup(hass)
    resp = {}
    for lang in ("en", "nl", "pl"):
        resp[lang] = await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "building", "language": lang},
                                                    blocking=True, return_response=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    data = {"files": [str(FRONT / f) for f in bc.FILES], "setup": SETUP, "resp": resp, "shots": str(SHOTS),
            "cases": {lang: bc._card_case(lang) for lang in resp}}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["phone"]["before"] and not out["desktop"]["before"]        # loaded later: mounts on the ready event
    for name, r in out.items():
        assert r["errors"] == [], (name, r["errors"])
        assert r["mounted"] and r["diagHidden"] and r["rootHidden"] and r["diagShown"] and r["overflow"] and r["expanded"] and r["readOnly"], (name, r)
        assert "ERGA08EVH7" in r["panel"]
        get = r["calls"][0]
        (put,) = [call for call in r["calls"] if call["service"] == "set_card_settings"]
        assert get["service"] == "get_card_setup" and get["service_data"]["card"] == "building"
        assert get["service_data"]["entry_id"] == entry.entry_id and get["return_response"] is True
        assert put["service"] == "set_card_settings" and put["service_data"] == {
            "card": "building", "settings": {"indoor_temp_sensor": "sensor.living_room"}, "entry_id": entry.entry_id}
        assert r["status"]
    assert "Konfiguracja" in out["polish"]["panel"]
    assert (SHOTS / "phone-setup.png").exists() and (SHOTS / "desktop-setup.png").exists()


CARDS_BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const c of D.cards) {
    const p = await b.newPage({ viewport: { width: 480, height: 1600 } });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    await p.setContent('<html><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>');
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; } });customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of [D.setup].concat(c.files)) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[c.card] = await p.evaluate(async (c) => {
      const N = Date.parse('2026-11-19T14:00:00+01:00'); Date.now = () => N;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const entities = {}; for (const [id, e] of Object.entries(c.entities || {})) entities[id] = Object.assign({}, e, { device_id: 'dev1' });
      const el = document.createElement(c.tag); el.setConfig(c.config || {});
      document.getElementById('c').appendChild(el);
      const asked = [];
      el.hass = { states: c.states, entities, devices: { dev1: { config_entries: [c.resp.entry_id] } }, language: 'nl', locale: { language: 'nl' },
        user: { is_admin: true }, config: { version: '2026.12.1' }, callService: async () => {}, callApi: async () => ({}),
        callWS: async (m) => { if (m.service === 'get_card_setup') { asked.push(m.service_data); return { response: c.resp }; } return c.history || {}; } };
      await wait(150);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const res = { asked };
      res.bar = q('.dsb') && q('.dsb').textContent;
      res.settingsLabel = q("[data-card-settings]").getAttribute("aria-label");
      res.footerHasSetup = !!q('.dsb [data-ds="toggle"]');
      q('[data-card-settings]').click(); await wait(80);
      res.rootHidden = R.getElementById('root').hasAttribute('data-ds-screen') && !!q('[data-ds-header]').offsetParent;
      res.panel = q('.dsp') && q('.dsp').textContent;
      res.diag = !!q('[data-diag="copy"]').offsetParent;
      q('[data-ds="close"]').click(); await wait(30);
      res.back = !R.getElementById('root').hasAttribute('data-ds-screen') && !q('[data-diag="copy"]').offsetParent
        && q('[data-card-settings]').getAttribute('aria-expanded') === 'false';
      return res;
    }, c);
    out[c.card].errors = errors;
    await p.close();
  }
  await b.close(); process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


async def test_daily_efficiency_and_performance_cards_open_their_setup_tab(hass):
    from tests.test_467_performance_card import FILES as PERF_FILES
    from tests.test_467_performance_card import _with_profile
    from tests.test_daily_summary_native_card import _fixture as daily_fixture
    from tests.test_efficiency_native_card import ORDER as EFF_ORDER
    from tests.test_efficiency_native_card import _case as eff_case

    entry = await _setup(hass)
    resp = {card: await hass.services.async_call(DOMAIN, "get_card_setup", {"card": card, "language": "nl"},
                                                 blocking=True, return_response=True)
            for card in ("daily_summary", "efficiency", "performance")}
    assert await hass.config_entries.async_unload(entry.entry_id)
    cards = [
        {"card": "daily_summary", "tag": "daikin-daily-summary-card", "files": [str(FRONT / CARD_JS["daily_summary"])], **daily_fixture("nl")},
        {"card": "efficiency", "tag": "daikin-efficiency-card", "files": [str(FRONT / f) for f in EFF_ORDER], **eff_case("nl")},
        {"card": "performance", "tag": "daikin-performance-card", "files": [str(FRONT / f) for f in PERF_FILES], **_with_profile(eff_case("nl"))},
    ]
    for c in cards:
        c["resp"] = resp[c["card"]]
    proc = subprocess.run(["node", "-e", CARDS_BROWSER], capture_output=True, text=True, timeout=300, check=False,
                          input=json.dumps({"cards": cards, "setup": SETUP}))
    assert proc.returncode == 0, proc.stderr
    names = {"daily_summary": "Dagoverzicht", "efficiency": "Efficiëntie", "performance": "Prestaties"}
    for card, r in json.loads(proc.stdout).items():
        assert r["errors"] == [], (card, r["errors"])
        assert r["bar"].startswith("v") or "v" in r["bar"], (card, r["bar"])
        assert "Instellingen" in r["settingsLabel"], (card, r["settingsLabel"])
        assert r["asked"][-1] == {"card": card, "language": "nl", "entry_id": entry.entry_id}, card
        assert not r["footerHasSetup"] and r["rootHidden"] and r["diag"] and r["back"], (card, r)
        assert f"Instellingen · {names[card]}" in r["panel"] and "Kaart " in r["panel"], card
