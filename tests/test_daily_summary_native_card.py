"""Native Lovelace card ``custom:daikin-daily-summary-card``.

Node (vm, no browser) runs the card's pure functions on the states of the
real integration (tests/fixtures/card_states_427.json, en / nl / fr) and
on the #436 reporter's data. Chromium (Playwright, skipped when absent)
mounts the custom element, clicks tabs / windows / days / alerts, uses the
keyboard and drives the visual editor.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

import pytest
from homeassistant.util import slugify

from tests.test_427_cards_live_states import FIXTURE, _localized
from tests.test_436_quality_consistency import DAYS_436

ROOT = Path(__file__).resolve().parent.parent
CARD = ROOT / "custom_components/daikin_cycle_ml/frontend/daikin-daily-summary-card.js"
COMP = ROOT / "custom_components/daikin_cycle_ml"

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number,
  parseFloat, isFinite, RegExp, Error, console: { info() {}, log() {}, warn() {} },
  HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } },
  setInterval: () => 0, clearInterval: () => 0 });
vm.runInContext(fs.readFileSync(D.card, 'utf8'), ctx);
const K = win.DaikinDailySummaryCard;
const out = { version: K.version, suffix: K.SUFFIX, defined: Object.keys(ctx.customElements._d),
  picker: win.customCards, i18n: K.I18N, cases: {} };
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang }, config: c.hassConfig };
  const m = K.buildModel(hass, c.config || {}, Date.parse(c.now || '2026-11-19T14:00:00+01:00'));
  const r = { ids: m.ids, lang: m.lang, ok: m.ok, days: m.allDays.length, html: {} };
  const days = m.allDays.slice(-(c.config && c.config.window || 7));
  r.stats = K.periodStats(days);
  r.stats.best = r.stats.best && r.stats.best.day; r.stats.worst = r.stats.worst && r.stats.worst.day;
  r.dayq = days.map((d) => [d.day, d.quality === null ? null : Math.round(d.quality), d.runs, d.avg_run]);
  for (const tab of K.TABS) {
    const ui = Object.assign({ tab, win: 7, day: null, alert: null, allAlerts: false }, c.ui || {}, { tab });
    r.html[tab] = K.render(m, c.config || {}, ui);
  }
  out.cases[name] = r;
}
process.stdout.write(JSON.stringify(out));
"""


def _run(cases: dict) -> dict:
    proc = subprocess.run(
        ["node", "-e", RUNNER], capture_output=True, text=True, timeout=120,
        input=json.dumps({"card": str(CARD), "cases": cases}), check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _fixture(lang: str) -> dict:
    loc = _localized(json.loads(FIXTURE.read_text(encoding="utf-8")), lang)
    return {"states": loc["states"], "entities": loc["entities"], "lang": lang, "now": loc["now"]}


def _without_registry(case: dict) -> dict:
    return {**case, "entities": {}}


def _states_436() -> dict:
    case = _fixture("en")
    sid = "sensor.daikin_cycle_ml_daily_summary_recent"
    st = json.loads(json.dumps(case["states"][sid]))
    st["attributes"].update({"days": DAYS_436, "events_by_day": {}})
    case["states"][sid] = st
    return case


@pytest.fixture(scope="module")
def out() -> dict:
    cases = {lang: _fixture(lang) for lang in ("en", "nl", "fr", "it", "de", "pl")}
    cases["nl_no_registry"] = _without_registry(_fixture("nl"))
    cases["fr_no_registry"] = _without_registry(_fixture("fr"))
    cases["pl_no_registry"] = _without_registry(_fixture("pl"))
    cases["de_no_registry"] = _without_registry(_fixture("de"))
    cases["it_no_registry"] = _without_registry(_fixture("it"))
    cases["i436"] = _states_436()
    cases["lang_override"] = {**_fixture("en"), "config": {"language": "fr"}}
    cases["other_device"] = {**_fixture("en"), "config": {"device_id": "not-this-one"}}
    cases["empty"] = {"states": {}, "entities": {}, "lang": "en"}
    xss = _fixture("en")
    aid = "sensor.daikin_cycle_ml_alerts_today"
    st = json.loads(json.dumps(xss["states"][aid]))
    st["attributes"]["alerts"] = [{
        "time": "2026-11-19T10:00:00", "type": "x", "severity": "warning",
        "message": "<img src=x onerror=alert(1)> — <b>boom</b>\n━━━━\n<script>bad()</script>",
    }]
    xss["states"][aid] = st
    cases["xss"] = {**xss, "ui": {"alert": 0}}
    first = _fixture("en")
    for role, value in (("cycles_today", "0"), ("last_cycle", "unknown")):
        eid = f"sensor.daikin_cycle_ml_{role}"
        first["states"][eid] = {**first["states"][eid], "state": value}
    cases["first_run"] = first
    # #435: one run open for 24 h, no closed cycle yet (reporter's day 2)
    long_run = _fixture("en")
    for role, value in (("cycles_today", "0"), ("last_cycle", "unknown")):
        eid = f"sensor.daikin_cycle_ml_{role}"
        long_run["states"][eid] = {**long_run["states"][eid], "state": value}
    cid = "sensor.daikin_cycle_ml_current_cycle"
    cur = json.loads(json.dumps(long_run["states"][cid]))
    cur["attributes"]["started_at"] = 1795093200 - 1430 * 60  # 2026-11-18 14:10 local
    long_run["states"][cid] = cur
    rid = "sensor.daikin_cycle_ml_daily_summary_recent"
    rec = json.loads(json.dumps(long_run["states"][rid]))
    rec["attributes"]["days"] = [
        {"day": "2026-11-18", "mode": "heating", "cycles": 0, "runs": 1, "dur_min": 905.5, "dur_max": 905.5},
        {"day": "2026-11-19", "mode": "heating", "cycles": 0, "runs": 1, "dur_min": 524.2, "dur_max": 524.2},
    ]
    rec["attributes"]["events_by_day"] = {}
    long_run["states"][rid] = rec
    cases["long_run_435"] = long_run
    return _run(cases)


def test_suffix_table_matches_translations(out):
    tr = {
        lang: json.loads((COMP / f"translations/{lang}.json").read_text(encoding="utf-8"))
        for lang in ("en", "nl", "fr", "it", "de", "pl")
    }
    for role, names in out["suffix"].items():
        expected = [slugify(tr[lang]["entity"]["sensor"][role]["name"]) for lang in ("en", "nl", "fr", "it", "de", "pl")]
        assert names == expected, role


def test_texts_complete_in_every_language(out):
    en = out["i18n"]["en"]
    for lang in ("nl", "fr", "it", "de", "pl"):
        assert set(out["i18n"][lang]) == set(en), lang
        assert all(out["i18n"][lang].values()), lang


def test_registered_element_editor_and_picker(out):
    assert out["defined"] == ["daikin-daily-summary-card", "daikin-daily-summary-card-editor"]
    assert [c["type"] for c in out["picker"]] == ["daikin-daily-summary-card"]
    assert out["picker"][0]["preview"] is True


@pytest.mark.parametrize("case", ["en", "nl", "fr", "it", "de", "pl", "nl_no_registry", "fr_no_registry", "it_no_registry", "de_no_registry", "pl_no_registry"])
def test_entities_found_in_every_language(out, case):
    r = out["cases"][case]
    assert r["ok"] is True
    # the fixture predates the savings (#639) and solar (#641) sensors; test_639_savings_card
    # and test_1574_daily_card render those from real values
    assert all(v for k, v in r["ids"].items() if k not in ("savings", "solar")), r["ids"]
    assert r["days"] == 3


def test_language_follows_ha_and_override(out):
    assert [out["cases"][x]["lang"] for x in ("en", "nl", "fr", "it", "de", "pl")] == ["en", "nl", "fr", "it", "de", "pl"]
    assert out["cases"]["lang_override"]["lang"] == "fr"
    assert "Aujourd'hui" in _text(out["cases"]["lang_override"]["html"]["today"]).replace("&#39;", "'")


def test_device_filter_and_not_found(out):
    for case in ("other_device", "empty"):
        r = out["cases"][case]
        assert r["ok"] is False
        assert "entities not found" in r["html"]["today"]


@pytest.mark.parametrize(
    "lang,words",
    [
        ("en", ["Today", "Overview", "Running", "Heating", "Today's alerts", "Show all (8)"]),
        ("nl", ["Vandaag", "Overzicht", "In bedrijf", "Verwarming", "Meldingen vandaag", "Alles tonen (8)"]),
        ("fr", ["Aujourd'hui", "Synthèse", "En marche", "Chauffage", "Alertes du jour", "Tout afficher (8)"]),
        ("de", ["Heute", "Übersicht", "In Betrieb", "Heizen", "Warnungen heute", "Alle anzeigen (8)", "Ungewöhnliches Verhalten"]),
        ("pl", ["Dzisiaj", "Przegląd", "Ogrzewanie", "Dzisiejsze alerty"]),
        ("it", ["Oggi", "Panoramica", "In funzione", "Riscaldamento", "Avvisi di oggi", "Mostra tutto (8)"]),
    ],
)
def test_today_tab_localized(out, lang, words):
    text = _text(out["cases"][lang]["html"]["today"]).replace("&#39;", "'")
    for w in words:
        assert w in text, (lang, w)
    # three alerts until "show all"
    assert out["cases"][lang]["html"]["today"].count('class="alert"') == 3


@pytest.mark.parametrize("lang", ["en", "nl", "fr", "it", "de", "pl"])
def test_every_tab_renders_without_gaps(out, lang):
    for tab, html in out["cases"][lang]["html"].items():
        assert "undefined" not in html and "NaN" not in html, (lang, tab)
        assert "EPRA12EAV3" in html  # model in the header
        assert 'aria-selected="true"' in html


def test_charts_and_day_targets(out):
    html = out["cases"]["en"]["html"]
    for tab in ("quality", "cycles", "duration", "events"):
        assert "<svg" in html[tab]
        assert html[tab].count('data-day="2026-11-1') >= 3, tab
    assert "Tap a day for details" in html["cycles"]


def test_436_quality_and_runs(out):
    r = out["cases"]["i436"]
    assert round(r["stats"]["quality"]) == 84  # average of all 18 cycles
    assert [q for _, q, _, _ in r["dayq"]] == [93, 80, 81, 89]
    assert r["stats"]["worst"] == "2026-11-17" and r["stats"]["best"] == "2026-11-16"
    assert "84" in _text(r["html"]["overview"])


def test_alert_text_is_escaped(out):
    html = out["cases"]["xss"]["html"]["today"]
    assert "<script>" not in html and "<img" not in html and "<b>boom" not in html
    assert "&lt;script&gt;bad()&lt;/script&gt;" in html
    assert "━" not in html  # separator lines dropped


def test_first_run_note(out):
    assert "The first cycle is still running" in out["cases"]["first_run"]["html"]["today"]
    assert "The first cycle is still running" not in out["cases"]["en"]["html"]["today"]


def _defrost_case(lang: str, state: str, attributes: dict) -> dict:
    case = _fixture(lang)
    eid = next(e for e, item in case["entities"].items() if item["translation_key"] == "defrost_count_today")
    # Mimic distinct HA attribute-report timestamps across status changes.
    reason = attributes.get("reason_unknown")
    updated = {"native_defrost_counter_missing": "12", "defrost_counter_regressed": "13"}.get(reason, "11")
    case["states"][eid].update(state=state, attributes=attributes, last_updated=f"2026-11-18T{updated}:00:00+00:00")
    return case


@pytest.mark.parametrize(
    ("lang", "label", "detail"),
    [
        ("en", "Defrosts", "Source: 0 · DCM observed: 1"),
        ("nl", "Ontdooiingen", "Bron: 0 · DCM telde: 1"),
        ("fr", "Dégivrages", "Source : 0 · Détectés par DCM : 1"),
        ("it", "Sbrinamenti", "Fonte: 0 · Rilevati da DCM: 1"),
        ("de", "Abtauen", "Quelle: 0 · Von DCM erkannt: 1"),
    ],
)
def test_today_distinguishes_defrost_count_sources(lang, label, detail):
    case = _defrost_case(lang, "0", {"native_count": 0, "computed_count": 1})
    r = _run({"disagreement": case})["cases"]["disagreement"]
    assert f"{label} 0 / 1 {detail}" in _text(r["html"]["today"])
    assert detail not in r["html"]["events"]


@pytest.mark.parametrize(
    ("state", "native", "computed", "value"),
    [
        ("2", 2, 2, "2"), ("3", None, 3, "3"), ("0", 0, None, "0"),
        ("0", None, 0, "0"), ("unknown", None, None, "—"),
        ("unavailable", 0, 1, "—"), ("3", -1, 3, "3"), ("0", 0, 0.5, "0"),
        ("3", False, 3, "3"),
    ],
)
def test_today_defrost_count_preserves_single_value_and_unavailable(state, native, computed, value):
    case = _defrost_case("en", state, {"native_count": native, "computed_count": computed})
    html = _run({"single": case})["cases"]["single"]["html"]["today"]
    assert re.search(fr'class="tl">Defrosts</div><div class="tv"[^>]*>{value}</div></div>', html)
    assert "DCM observed:" not in html


@pytest.mark.parametrize(
    ("lang", "label", "detail"),
    [
        ("en", "Defrosts", "The counter went down today. The daily total is temporarily unknown."),
        ("nl", "Ontdooiingen", "De teller is vandaag gedaald. Het dagtotaal is voorlopig onbekend."),
        ("fr", "Dégivrages", "Le compteur a baissé aujourd’hui. Le total du jour reste provisoirement inconnu."),
        ("it", "Sbrinamenti", "Il contatore è diminuito oggi. Il totale del giorno è temporaneamente sconosciuto."),
        ("de", "Abtauen", "Der Zähler ist heute gesunken. Die Tageszahl bleibt vorerst unbekannt."),
    ],
)
def test_today_explains_only_unknown_regressed_counter_in_all_languages(lang, label, detail):
    reason = {"native_count": 987, "computed_count": 654, "reason_unknown": "defrost_counter_regressed"}
    cases = _run({
        "regressed": _defrost_case(lang, "unknown", reason),
        "unavailable": _defrost_case(lang, "unavailable", reason),
        "missing": _defrost_case(lang, "unknown", {**reason, "reason_unknown": "native_defrost_counter_missing"}),
    })["cases"]
    assert f"{label} — {detail}" in _text(cases["regressed"]["html"]["today"])
    for case in cases.values():
        today = case["html"]["today"]
        assert "987" not in today and "654" not in today
        assert "defrost_counter_regressed" not in today
    assert all(detail not in cases[name]["html"]["today"] for name in ("unavailable", "missing"))
    assert detail not in cases["regressed"]["html"]["events"]


@pytest.mark.parametrize(("lang", "label"), [
    ("en", "Compressor status unknown"), ("nl", "Compressorstatus onbekend"),
    ("fr", "État du compresseur inconnu"), ("it", "Stato del compressore sconosciuto"),
    ("de", "Verdichterstatus unbekannt"), ("pl", "Stan sprężarki nieznany"),
])
def test_unknown_current_cycle_has_localized_banner(lang, label):
    case = _fixture(lang)
    current = next(eid for eid, row in case["entities"].items()
                   if row.get("translation_key") == "current_cycle")
    case["states"][current]["state"] = "unavailable"
    html = _run({"unavailable": case})["cases"]["unavailable"]["html"]["today"]
    assert label in _text(html)


def test_card_version_matches_changelog(out):
    log = (ROOT / "dashboard/cards/daikin-daily-summary-card/CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{out['version']}]" in log


# ---------- Chromium: the real custom element ----------

def _event_only_case(rows: list | None = None, events: dict | None = None) -> dict:
    case = _fixture("en")
    sid = "sensor.daikin_cycle_ml_daily_summary_recent"
    case["states"][sid]["attributes"].update({
        "days": rows or [],
        "events_by_day": events if events is not None else {
            "2026-11-18": {"defrost_events": 2, "buh_min": 12},
        },
    })
    return case


def test_events_without_cycle_rows_do_not_create_cycle_history() -> None:
    row = {"day": "2026-11-19", "mode": "heating", "cycles": 2,
           "runs": 2, "dur_min": 60, "dur_max": 32, "quality_avg": 90, "defrost": 1}
    cases = {
        "events_only": _event_only_case(),
        "defrost_only": _event_only_case([], {"2026-11-18": {"defrost_events": 2}}),
        "cycle_only": _event_only_case([row], {}),
        "mixed": _event_only_case([row], {
            "2026-11-18": {"defrost_events": 2, "buh_min": 12},
            "2026-11-19": {"defrost_events": 3, "buh_min": 5},
            "2026-11-17": {"defrost_events": 0, "buh_min": 0},
            "invalid": {"defrost_events": 12},
        }),
        "empty": _event_only_case([], {}),
    }
    out = _run(cases)["cases"]
    only = out["events_only"]
    assert only["stats"]["defrosts"] == 2 and only["stats"]["buh_min"] == 12
    assert only["stats"]["days"] == 0 and only["stats"]["quality"] is None
    assert only["html"]["events"].count('data-day="2026-11-18"') == 2
    assert "No daily data yet" in only["html"]["cycles"] and "<svg viewBox" not in only["html"]["cycles"]
    assert "No daily data yet" in only["html"]["duration"]
    assert "No daily data yet" in only["html"]["quality"]
    assert out["defrost_only"]["stats"]["buh_known"] is False
    mixed = out["mixed"]
    assert mixed["stats"]["defrosts"] == 5 and mixed["stats"]["buh_min"] == 17
    for key in ("cycles", "minutes", "quality", "days", "avg_run", "cycles_per_day"):
        assert mixed["stats"][key] == out["cycle_only"]["stats"][key], key
    assert 'data-day="2026-11-18"' in mixed["html"]["events"]
    assert 'data-day="2026-11-18"' not in mixed["html"]["cycles"]
    assert 'data-day="2026-11-17"' not in mixed["html"]["events"]
    assert "No daily data yet" in out["empty"]["html"]["events"]


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 420, height: 900 } });
  const errors = []; p.on('pageerror', (e) => errors.push(e.message));
  await p.setContent('<html><body><div id="c"></div></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});"
    + "customElements.define('ha-form', class extends HTMLElement { set data(v){ this._d = v; } get data(){ return this._d; } });" });
  await p.addScriptTag({ content: fs.readFileSync(D.card, 'utf8') });
  const res = await p.evaluate(async ([s, events, defrost, unavailable, regressed, overnight]) => {
    const out = {};
    const el = document.createElement('daikin-daily-summary-card');
    try { el.setConfig({ default_tab: 'nope' }); out.badTab = 'no error'; } catch (e) { out.badTab = e.message; }
    el.setConfig({ window: 7 });
    document.getElementById('c').appendChild(el);
    el.hass = { states: s.states, entities: s.entities, language: 'en', locale: { language: 'en' } };
    const R = () => el.shadowRoot;
    const sel = () => R().querySelector('.tab.on').dataset.tab;
    out.first = sel();
    R().querySelector('[data-tab="cycles"]').click(); out.afterClick = sel();
    R().querySelector('[data-win="15"]').click(); out.win = R().querySelector('.win.on').dataset.win;
    const hits = R().querySelectorAll('.hit'); hits[hits.length - 1].dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }));
    out.detail = !!R().querySelector('.detail');
    R().querySelector('[data-act="close"]').click(); out.closed = !R().querySelector('.detail');
    R().querySelector('[data-tab="overview"]').click();
    R().querySelector('.bw').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, composed: true }));
    out.bwTab = sel(); out.bwDetail = !!R().querySelector('.detail');
    R().querySelector('[data-tab="duration"]').click();
    const duration = R().getElementById('root');
    out.durationText = duration.textContent;
    out.durationFits = duration.scrollWidth <= duration.clientWidth;
    R().querySelector('[data-tab="today"]').click();
    el.hass = {...el.hass, states: defrost.states, entities: defrost.entities};
    const defrostTile = () => {
      const tile = [...R().querySelectorAll('.tile')].find((el) => el.querySelector('.tl').textContent === 'Defrosts');
      return [tile.querySelector('.tv')?.textContent, tile.querySelector('.ts')?.textContent];
    };
    out.defrostTile = defrostTile();
    el.hass = {...el.hass, states: unavailable.states};
    out.unavailableTile = defrostTile();
    el.hass = {...el.hass, states: regressed.states};
    out.regressedTile = defrostTile();
    el.hass = {...el.hass, states: defrost.states};
    out.recoveredTile = defrostTile();
    const currentId = Object.keys(el.hass.entities).find(id => el.hass.entities[id].translation_key === "current_cycle");
    const current = el.hass.states[currentId], source = el.hass.states;
    const setState = state => {el.hass={...el.hass,states:{...source,[currentId]:{...current,state}}};};
    const banner = () => R().querySelector(".banner b").textContent;
    setState("unavailable"); out.cycleUnavailable=banner();
    setState("unknown"); out.cycleUnknown=banner();
    setState("idle"); out.cycleIdle=banner();
    setState("heating"); out.cycleRecovered=banner();
    el.hass={...el.hass,states:source};
    R().querySelector('.alert').click(); out.alertOpen = !!R().querySelector('.msg');
    R().querySelector('[data-act="more"]').click(); out.alerts = R().querySelectorAll('.alert').length;
    const before = R().getElementById('root').innerHTML;
    el.hass = Object.assign({}, el.hass);  /* same states -> no re-render */
    out.stable = R().getElementById('root').innerHTML === before;
    out.cardSize = el.getCardSize(); out.grid = el.getGridOptions();
    out.stub = customElements.get('daikin-daily-summary-card').getStubConfig();
    const ed = customElements.get('daikin-daily-summary-card').getConfigElement();
    document.body.appendChild(ed);
    let changed = null; ed.addEventListener('config-changed', (e) => { changed = e.detail.config; });
    ed.setConfig({ window: 15 }); ed.hass = el.hass;
    const form = ed.querySelector('ha-form');
    out.schema = form.schema.map((x) => x.name); out.formWin = form.data.window;
    form.dispatchEvent(new CustomEvent('value-changed', { detail: { value: { window: '30', title: '', tabs: [], default_tab: 'quality' } } }));
    out.changed = changed;
    el.hass = {...el.hass, states: events.states, entities: events.entities};
    R().querySelector('[data-tab="events"]').click();
    R().querySelector('.hit[data-day="2026-11-18"]')?.dispatchEvent(new MouseEvent('click', { bubbles: true, composed: true }));
    out.eventTiles = [...R().querySelectorAll('.detail .tile')].map(e => [e.querySelector('.tl').textContent, e.querySelector('.tv').textContent]);
    R().querySelector('[data-tab="duration"]').click();
    out.noCycleChart = !R().querySelector('.chart');
    el.hass = {...el.hass, states: overnight.states, entities: overnight.entities};
    R().querySelector('[data-tab="events"]').click();
    const count = (scope) => [...R().querySelectorAll(scope)].find(e =>
      e.querySelector('.tl')?.textContent === 'Observed defrosts')?.querySelector('.tv')?.textContent;
    out.overnightTotal = count('.tile');
    out.overnightDays = [];
    for (const day of ['2026-11-18', '2026-11-19']) {
      R().querySelector('.hit[data-day="' + day + '"]')?.dispatchEvent(
        new MouseEvent('click', { bubbles: true, composed: true }));
      out.overnightDays.push(count('.detail .tile'));
      R().querySelector('[data-act="close"]')?.click();
    }
    return out;
  }, [D.states, D.events, D.defrost, D.unavailable, D.regressed, D.overnight]);
  res.errors = errors;
  process.stdout.write(JSON.stringify(res)); await b.close();
})().catch((e) => { process.stderr.write(String(e)); process.exit(1); });
"""


def _playwright() -> bool:
    proc = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, check=False)
    return proc.returncode == 0


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_card_in_chromium():
    proc = subprocess.run(
        ["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
        input=json.dumps({
            "card": str(CARD), "states": _fixture("en"), "events": _event_only_case(),
            "defrost": _defrost_case("en", "0", {"native_count": 0, "computed_count": 1}),
            "unavailable": _defrost_case("en", "unknown", {
                "native_count": 987, "computed_count": 654, "reason_unknown": "native_defrost_counter_missing",
            }),
            "regressed": _defrost_case("en", "unknown", {
                "native_count": 987, "computed_count": 654, "reason_unknown": "defrost_counter_regressed",
            }),
            "overnight": _event_only_case([
                {"day": "2026-11-18", "mode": "heating", "cycles": 1, "defrost": 1},
                {"day": "2026-11-19", "mode": "heating", "cycles": 0, "defrost": 0},
            ], {
                "2026-11-18": {"defrost_events": 0},
                "2026-11-19": {"defrost_events": 1},
            }),
        }),
    )
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout)
    assert r["errors"] == []
    assert "default_tab must be one of" in r["badTab"]
    assert r["first"] == "today" and r["afterClick"] == "cycles" and r["win"] == "15"
    assert r["detail"] is True and r["closed"] is True
    assert r["bwTab"] == "quality" and r["bwDetail"] is True
    assert r["eventTiles"] == [["Backup heater (min)", "12"], ["Observed defrosts", "2"]]
    assert r["noCycleChart"]
    assert r["overnightTotal"] == "1" and r["overnightDays"] == ["0", "1"]
    assert r["defrostTile"] == ["0 / 1", "Source: 0 · DCM observed: 1"]
    assert r["unavailableTile"] == ["—", None]
    assert r["regressedTile"] == ["—", "The counter went down today. The daily total is temporarily unknown."]
    assert r["recoveredTile"] == r["defrostTile"]
    assert r["cycleUnavailable"] == r["cycleUnknown"] == "Compressor status unknown"
    assert r["cycleIdle"] == "Compressor off"
    assert "Running" in r["cycleRecovered"]
    assert r["durationFits"]
    assert "Avg run segment" in r["durationText"] and "Longest run segment" in r["durationText"]
    assert "not full runs" in r["durationText"]
    assert r["alertOpen"] is True and r["alerts"] == 8
    assert r["stable"] is True
    assert r["cardSize"] == 9 and r["grid"]["columns"] == 12
    assert r["stub"] == {"default_tab": "today", "window": 7}
    assert r["schema"] == ["device_id", "title", "default_tab", "window", "tabs", "language", "show_help"]
    assert r["formWin"] == "15"
    assert r["changed"] == {"window": 30, "default_tab": "quality"}


def test_435_long_open_run(out):
    html = out["cases"]["long_run_435"]["html"]
    # started yesterday: the weekday is named
    assert re.search(r"since Wed \d\d:\d\d", _text(html["today"])), _text(html["today"])[:400]
    # a maximum of 0 / 1 per day: every axis label once
    for tab in ("cycles", "events"):
        for svg in re.findall(r"<svg.*?</svg>", html[tab], re.S):
            ticks = re.findall(r'class="tick"[^>]*>([^<]*)<', svg)
            assert len(ticks) == len(set(ticks)), (tab, ticks)



def test_daily_quality_does_not_rank_days_across_scoring_versions():
    from custom_components.daikin_cycle_ml.coordinator import _compute_daily_summary_recent

    case = _fixture("en")
    rows = [
        {"day": "2026-11-16", "mode": "heating", "cycles": 1, "quality_sum": 88},
        {"day": "2026-11-17", "mode": "heating", "cycles": 1, "quality_sum": 100, "quality_version": 3},
        {"day": "2026-11-18", "mode": "heating", "cycles": 2, "quality_sum": 188, "quality_version": 0},
        {"day": "2026-11-19", "mode": "heating", "runs": 1, "quality_run": 100, "quality_run_version": 3},
    ]
    made = _compute_daily_summary_recent(rows)
    case["states"]["sensor.daikin_cycle_ml_daily_summary_recent"]["attributes"].update(made)
    result = _run({"mixed": case})["cases"]["mixed"]
    assert result["stats"]["quality"] is None
    assert result["stats"]["best"] is result["stats"]["worst"] is None
    assert [day[1] for day in result["dayq"]] == [88, 100, 94, None]
    assert 'class="qline"' not in result["html"]["quality"]
    assert "Scoring rules changed" in result["html"]["quality"]
    assert "Scoring rules changed" in result["html"]["overview"]
    assert [r["quality_version"] for r in made["days"]] == [2, 0, 3, 2]
    assert made["days"][0]["quality_run_version"] == 3


async def test_daily_defrost_starts_follow_the_event_not_the_heating_run(tmp_path):
    """Pass actual SQLite rollups and runtime events through the HA card payload."""
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import patch
    from zoneinfo import ZoneInfo

    from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
    from custom_components.daikin_cycle_ml.engine.defrost_limit import compute
    from custom_components.daikin_cycle_ml.sensor import _attrs_daily_summary_recent
    from tests.test_400_daily_summary_midnight import _close, _ins, _mk_db
    from tests.test_v171_daily_summary_recent import _make_coord

    d0, d1 = "2026-11-18", "2026-11-19"
    zone = ZoneInfo("Europe/Brussels")

    def ts(day, hour):
        return datetime.fromisoformat(day + "T" + hour).replace(tzinfo=zone).timestamp()

    db = await _mk_db(tmp_path)
    db.report_tz = zone
    try:
        await _ins(db, ts(d0, "23:00"), ts(d1, "04:00"), defrost_used=1)
        await db.async_set_model_state("runtime_acc." + d0, {"defrost_count": 0})
        await db.async_set_model_state("runtime_acc." + d1, {"defrost_count": 1})
        c = _make_coord()
        c.db = db
        c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=str(zone)))
        with patch("custom_components.daikin_cycle_ml.coordinator.time.time",
                   return_value=ts(d1, "14:15")):
            await db.async_rollup_day(d0)
            await db.async_rollup_day(d1)
            await c._refresh_daily_summary_recent()
            payload = _attrs_daily_summary_recent(DataSnapshot(), c)
            weekly = compute(
                await db.async_daily_summary(days=36500),
                await db.async_runtime_events_by_day(),
                [], cutoff_day=d0, last_day=d1,
            )
    finally:
        await _close(db)

    assert {row["day"]: row["defrost"] for row in payload["days"]} == {d0: 1, d1: 0}
    assert [payload["events_by_day"][d]["defrost_events"] for d in (d0, d1)] == [0, 1]
    result = _run({"overnight": _event_only_case(payload["days"], payload["events_by_day"])})
    assert result["cases"]["overnight"]["stats"]["defrosts"] == weekly["events_7d"] == 1


@pytest.mark.parametrize("value", [None, -1, 0.5, True, "2", 9007199254740992])
def test_unobserved_or_invalid_counts_are_not_promoted_from_run_flags(value):
    day = "2026-11-18"
    case = _event_only_case(
        [{"day": day, "mode": "heating", "cycles": 1, "defrost": 1}],
        {day: {"defrost_events": value}},
    )
    out = _run({"legacy": case})["cases"]["legacy"]
    assert out["stats"]["defrosts"] == 0
    assert out["stats"]["defrost_known"] is False


def test_findings_use_observed_values_and_never_combine_counts():
    cases = {}
    for lang in ("en", "nl", "fr", "it", "de", "pl"):
        case = _defrost_case(lang, "0", {"native_count": 0, "computed_count": 3})
        for role, value in (("runtime_buh_today", "600"), ("quality_today", "27"), ("cycles_today", "4")):
            eid = next(e for e, item in case["entities"].items() if item["translation_key"] == role)
            case["states"][eid].update(state=value, attributes={})
        cases[lang] = case
    for result in _run(cases)["cases"].values():
        html = result["html"]["today"]
        assert html.count("data-daily-finding") == 3
        assert "0 / 3" in html and "undefined" not in html
