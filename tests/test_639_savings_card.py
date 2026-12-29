"""#639 PR3: the Savings tab of custom:daikin-reports-card.

The responses come from production code on prod-1's database (R397):
daily_stats + cop_hourly -> savings_tracker.async_refresh (frozen baseline,
per-day blocks, period aggregates) -> report_query.get_report, and the
savings sensor's attributes from the same refresh. prod-1 itself shows no
measurable difference; the "improved" case runs the same code after the
heating electricity of the days after the freeze is lowered by 12 % (a
better COP at the same heat), so the measured figure, its confidence and
the running total come out of the engine, never typed by hand.

Node renders the tab in EN / NL / FR / IT; Chromium mounts the element in
light and dark at phone and desktop width (R402).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.engine import savings as sv
from custom_components.daikin_cycle_ml.storage import report_query as rq
from homeassistant.core import HomeAssistant
from tests.test_508_reports_card import FILES, FRONT, RUNNER, _card_case, _text
from tests.test_639_savings import _now, _with_history
from tests.test_native_cards_responsive import _playwright

SHOTS = Path(tempfile.gettempdir()) / "dcm-savings-shots"
SV_ID = {"en": "savings", "nl": "besparing", "fr": "economies", "it": "risparmio"}
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _short_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """#698 merge: October's part-time days left the heat-loss fit, so the
    baseline freezes on 22 Nov and the 6 Dec snapshot has 9 judged November
    days (13 in all), below MEDIUM_DAYS (14). The rendering of a measured
    figure is checked at 8 days; the thresholds: test_aggregate_confidence."""
    monkeypatch.setattr(sv, "MEDIUM_DAYS", 8)


async def _responses(hass: HomeAssistant, improve: float | None) -> dict[str, Any]:
    c = await _with_history(hass)
    conn = c.db._require()
    if improve is not None:            # the heating after the freeze day used less electricity
        await st.async_refresh(hass, c, now=_now())
        freeze = (await c.db.async_get_model_state(st.BASELINE_KEY))["freeze_day"]
        rows = await (await conn.execute("SELECT day, mode, data_json FROM daily_stats WHERE day >= ? "
                                         "AND mode IN ('all', 'heating')", (freeze,))).fetchall()
        for day, mode, raw in rows:
            data = json.loads(raw)
            if mode == "heating" or "heating_el_kwh" in data:
                key = "el_kwh" if mode == "heating" else "heating_el_kwh"
                if isinstance(data.get(key), (int, float)):
                    data[key] = data[key] * (1 - improve)
            await conn.execute("UPDATE daily_stats SET data_json = ? WHERE day = ? AND mode = ?",
                               (json.dumps(data), day, mode))
        await conn.commit()
    res = await st.async_refresh(hass, c, now=_now())
    month = await rq.get_report(conn, period_type="month", key="2026-11", include_days=True)
    before = await rq.get_range_report(conn, start="2026-11-05", end="2026-11-11", include_days=True)
    day = await rq.get_report(conn, period_type="day", key=res["days"][-1]["day"], include_days=True)
    await c.async_refresh_report_summary()
    return json.loads(json.dumps({"savings": res, "month": month, "before": before, "day": day,
                                  "summary": c.last_month_report}))


def _case(lang: str, r: dict[str, Any], resp: dict[str, Any], sensor: bool = True) -> dict[str, Any]:
    c = _card_case(lang if lang != "it" else "en", r["summary"])
    c["lang"] = lang
    if sensor:
        sid = "sensor.daikin_cycle_ml_" + SV_ID[lang]
        c["entities"][sid] = {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": "dev1"}
        attrs = {k: v for k, v in r["savings"].items() if k != "state"}
        value = r["savings"]["state"]
        c["states"][sid] = {"entity_id": sid, "state": "unknown" if value is None else str(value), "attributes": attrs}
    return {**c, "resp": resp, "config": {"language": lang}}


def _node(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases,
                                            "tabs": ["savings"]}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_savings_tab_on_prod1_no_difference(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    # #1918: without the hot-water COP the hot-water use hides the difference
    monkeypatch.setattr(sv, "_with_dhw_cop", lambda dhw_m, values: dict(dhw_m))
    # This snapshot pins a legacy UTC-bucketed replay. Do not mix those
    # frozen day keys with COP grouped in the HA test fixture's default zone.
    hass.config.time_zone = "UTC"
    r = await _responses(hass, None)
    sav = r["month"]["data"]["savings"]
    assert sav["status"] == "no_difference" and not sav["shown"]          # prod-1 as it is
    out = await asyncio.to_thread(_node, {lang: _case(lang, r, r["month"]) for lang in SV_ID}
                                  | {"before": _case("en", r, r["before"]), "bare": _case("en", r, r["before"], sensor=False),
                                     "day": _case("en", r, r["day"])})
    en = _text(out["cases"]["en"]["savings"])
    pct, kwh = abs(sav["saved_pct"]), abs(sav["saved_kwh"])                 # #1885: always the estimate, with its certainty
    less = sav["saved_kwh"] >= 0
    assert f"{kwh:.1f} kWh ({pct:.1f} %) {'less' if less else 'more'} electricity than expected for this weather (low confidence)." in en
    assert "Baseline: your own history" in en and "frozen on Nov 19" in en   # #1566 (was Nov 22, 9 days)
    assert "Saved" in en.replace("Saved per day", "")
    assert "Expected electricity" in en and "Electricity used" in en and "Days judged: 0 with a function in control" in en
    assert "Days not judged" not in en                   # #698 merge: 27 Nov (-2.2 °C) is in range now
    assert "Saved per day and in total (kWh)" in out["cases"]["en"]["savings"]
    assert 'data-sv="no_difference"' in out["cases"]["en"]["savings"]
    assert "(lage zekerheid)." in _text(out["cases"]["nl"]["savings"])
    assert "(confiance faible)." in _text(out["cases"]["fr"]["savings"])
    assert "(affidabilità bassa)." in _text(out["cases"]["it"]["savings"])
    for lang, word in (("en", "Savings"), ("nl", "Besparing"), ("fr", "Économies"), ("it", "Risparmio")):
        assert 'data-tab="savings"' in out["cases"][lang]["savings"] and word in _text(out["cases"][lang]["savings"])
    # days before the freeze day there is no savings block; the baseline still shows
    before = _text(out["cases"]["before"]["savings"])
    assert "Baseline: your own history" in before and "Collecting a baseline" not in before
    assert 'data-sv="none"' in out["cases"]["bare"]["savings"] and "Collecting a baseline" in _text(out["cases"]["bare"]["savings"])
    # a single day: no chart, still the status
    assert "Saved per day and in total" not in out["cases"]["day"]["savings"]


async def test_savings_tab_measured_after_an_improvement(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    _short_history(monkeypatch)
    r = await _responses(hass, 0.12)
    sav = r["month"]["data"]["savings"]
    assert sav["shown"] and sav["saved_kwh"] > 0 and sav["confidence"] in ("medium", "high")
    out = await asyncio.to_thread(_node, {lang: _case(lang, r, r["month"]) for lang in SV_ID})
    html = out["cases"]["en"]["savings"]
    en = _text(html)
    assert 'data-sv="shown"' in html
    assert f"kWh ({sav['saved_pct']:.1f} %) less electricity than expected for this weather ({sav['confidence']} confidence)." in en
    assert "Saved" in en and "Best day" in en and "Weakest day" in en and " % kWh" in en
    since = r["savings"]["periods"]["since_freeze"]
    assert since["shown"] and f"Since the baseline: −{abs(since['saved_kwh']):.1f} kWh" in en
    assert "minder stroom dan verwacht" in _text(out["cases"]["nl"]["savings"])
    assert "d'électricité en moins que prévu" in _text(out["cases"]["fr"]["savings"])
    assert "di elettricità in meno del previsto" in _text(out["cases"]["it"]["savings"])
    if _playwright():
        await asyncio.to_thread(_chromium, r)


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['savings_en', 390, false, 'en'], ['savings_fr_dark', 900, true, 'fr']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 1, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (A) => {
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const c = A.cases[A.lang];
      const el = document.createElement('daikin-reports-card'); el.setConfig({ language: A.lang, default_tab: 'savings' });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, devices: c.devices, language: A.lang, locale: { language: A.lang },
        callWS: async (msg) => { if (msg.service !== 'get_report') throw new Error('no setup here'); return { response: c.resp }; }, callService: async () => {} };
      await wait(250);
      const R = el.shadowRoot;
      await wait(250);
      const badge = R.querySelector('[data-ds="sv"]');
      const more = [];
      el.addEventListener('hass-more-info', (e) => more.push(e.detail.entityId));
      if (badge) badge.click();
      return { badge: badge ? badge.textContent : null, more, on: R.querySelector('.tab.on').getAttribute('data-tab'), text: R.querySelector('.panel').textContent,
        svg: !!R.querySelector('.panel svg'), fits: document.documentElement.scrollWidth <= window.innerWidth + 1 };
    }, { cases: D.cases, lang });
    out[name].errors = errors;
    await p.screenshot({ path: `${D.shots}/${name}.png`, fullPage: true });
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


def _chromium(r: dict[str, Any]) -> None:
    SHOTS.mkdir(exist_ok=True)
    data = {"files": [str(FRONT / f) for f in [*FILES, "dcm-setup.js"]], "shots": str(SHOTS),
            "cases": {lang: _case(lang, r, r["month"]) for lang in ("en", "fr")}}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name, res in out.items():
        assert res["errors"] == [] and res["on"] == "savings" and res["svg"] and res["fits"], (name, res)
    assert "less electricity than expected" in out["savings_en"]["text"]
    assert out["savings_en"]["badge"].startswith("📉 −") and "energy this season" in out["savings_en"]["badge"]
    assert "d'énergie cette saison" in out["savings_fr_dark"]["badge"]
    assert out["savings_en"]["more"] == ["sensor.daikin_cycle_ml_savings"]
    assert "d'électricité en moins" in out["savings_fr_dark"]["text"]
    assert (SHOTS / "savings_en.png").exists() and (SHOTS / "savings_fr_dark.png").exists()


BADGE = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {}, setTimeout: () => 0,
  customElements: { get() {}, define() {} } });
vm.runInContext(fs.readFileSync(D.file, 'utf8'), ctx, { filename: D.file });
const S = win.DcmSetup, out = {};
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities };
  const sv = S.svOf(hass, c.ids || {});
  out[name] = { sv, bar: {} };
  for (const lang of ['en', 'nl', 'fr', 'it']) out[name].bar[lang] = S.barHtml(lang, '1', false, {}, null, sv);
  out[name].open = S.barHtml('en', '1', true, {}, null, sv);
}
out.none = [S.svOf(null, {}), S.svOf({ states: {}, entities: {} }, {})];
process.stdout.write(JSON.stringify(out));
"""


def _sv_hass(attrs: dict[str, Any], dev: str = "dev1") -> dict[str, Any]:
    sid = "sensor.daikin_cycle_ml_savings"
    month = attrs["periods"]["month"]
    state = str(month["saved_kwh"]) if month["shown"] else "unknown"
    return {"states": {sid: {"entity_id": sid, "state": state, "attributes": attrs},
                       "sensor.other_savings": {"entity_id": "sensor.other_savings", "state": "unknown", "attributes": {}}},
            "entities": {sid: {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": dev},
                         "sensor.other_savings": {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": "dev0"},
                         "sensor.hp": {"platform": "daikin_cycle_ml", "translation_key": "hp_specs", "device_id": dev}},
            "ids": {"hp": "sensor.hp"}}


def _badge(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", BADGE], capture_output=True, text=True, timeout=60, check=False,
                          input=json.dumps({"file": str(FRONT / "dcm-setup.js"), "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_header_badge_only_when_measured(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """#639 PR3: the Setup bar of every native card shows the month's saving
    (or the season's) next to "Controlled by", hidden at low confidence."""
    _short_history(monkeypatch)
    improved = await _responses(hass, 0.12)
    attrs = {k: v for k, v in improved["savings"].items() if k != "state"}
    season_only = json.loads(json.dumps(attrs))      # December has too few days: the season shows
    attrs["periods"]["month"] = month = improved["month"]["data"]["savings"]   # November, same engine
    worse = json.loads(json.dumps(attrs))
    worse["periods"]["month"].update(saved_pct=-6.4, cop_gain=-0.31)
    season = season_only
    assert not season["periods"]["month"]["shown"] and season["periods"]["season"]["shown"]
    flat = json.loads(json.dumps(attrs))
    flat["periods"] = {"month": {**month, "shown": False}, "season": {**month, "shown": False}}
    unavailable, unknown = _sv_hass(attrs), _sv_hass(attrs)
    unavailable["states"]["sensor.daikin_cycle_ml_savings"]["state"] = "unavailable"
    unknown["states"]["sensor.daikin_cycle_ml_savings"]["state"] = "unknown"
    out = await asyncio.to_thread(_badge, {"measured": _sv_hass(attrs), "worse": _sv_hass(worse),
                                          "season": _sv_hass(season), "flat": _sv_hass(flat),
                                          "unavailable": unavailable, "unknown": unknown,
                                          "nodev": {**_sv_hass(attrs), "ids": {}}})
    pct = f"−{abs(month['saved_pct']):.0f} %"
    assert out["measured"]["sv"]["id"] == "sensor.daikin_cycle_ml_savings" and out["measured"]["sv"]["per"] == "month"
    assert f"📉 {pct} energy this month" in out["measured"]["bar"]["en"] and 'class="sv"' in out["measured"]["bar"]["en"]
    assert f"{pct} energie deze maand" in out["measured"]["bar"]["nl"]
    assert f"{pct} d&#39;énergie ce mois-ci" in out["measured"]["bar"]["fr"]
    assert f"{pct} di energia questo mese" in out["measured"]["bar"]["it"]
    gain = month["cop_gain"]
    assert (f" · COP +{gain:.1f}" in out["measured"]["bar"]["en"]) is (abs(gain) >= 0.05)
    assert "+6 % energy this month · COP −0.3" in out["worse"]["bar"]["en"] and 'class="sv watch"' in out["worse"]["bar"]["en"]
    assert "energy this season" in out["season"]["bar"]["en"]
    assert out["flat"]["sv"] is None and 'data-ds="sv"' not in out["flat"]["bar"]["en"]   # low confidence: no badge
    assert 'data-ds="sv"' not in out["measured"]["open"]                                  # hidden while Setup is open
    assert out["nodev"]["sv"] is None              # #699 merge: no device, two savings sensors: no guess
    assert out["none"] == [None, None]
    assert all(out[k]["sv"] is None and 'data-ds="sv"' not in out[k]["bar"]["en"] for k in ("unavailable", "unknown"))


async def test_daily_summary_today_line(hass: HomeAssistant) -> None:
    """#639 PR3: one line on the Daily summary's Today tab: the last judged
    day against the baseline and the month (or its status)."""
    from tests.test_daily_summary_native_card import _fixture
    from tests.test_daily_summary_native_card import _run as _daily

    r = await _responses(hass, 0.12)
    attrs = {k: v for k, v in r["savings"].items() if k != "state"}
    last = [d for d in attrs["days"] if d["reason"] is None][-1]
    month = attrs["periods"]["month"]

    def case(lang: str, a: dict[str, Any] | None, now: str | None = None) -> dict[str, Any]:
        c = _fixture(lang)
        if a is not None:
            sid = "sensor.daikin_cycle_ml_" + SV_ID[lang]
            dev = next(v.get("device_id") for v in c["entities"].values() if v.get("translation_key") == "hp_specs")
            c["entities"][sid] = {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": dev}
            c["states"][sid] = {"entity_id": sid, "state": "unknown", "attributes": a}
        if now:
            c["now"] = now
        return c

    after = last["day"] + "T12:00:00"
    next_day = (dt.date.fromisoformat(last["day"]) + dt.timedelta(days=1)).isoformat() + "T12:00:00"
    out = await asyncio.to_thread(_daily, {lang: case(lang, attrs, next_day) for lang in SV_ID}
                                  | {"dated": case("en", attrs, after + "+00:00"), "none": case("en", None),
                                     "nobase": case("en", {**attrs, "baseline": None})})
    html = {k: v["html"]["today"] for k, v in out["cases"].items()}
    en = _text(html["en"])
    word = "less" if last["saved_pct"] >= 0 else "more"
    sign = "−" if last["saved_pct"] >= 0 else "+"
    assert f"Whole heat pump against your baseline: yesterday {sign}{abs(last['saved_pct']):.1f} % ({abs(last['saved_kwh']):.1f} kWh {word})" in en, en
    tail = f"this month {'' if month['shown'] else '≈ '}{'−' if month['saved_pct'] >= 0 else '+'}{abs(month['saved_pct']):.1f} %"   # #1885
    assert tail in en
    assert "Hele warmtepomp tegen je basislijn: gisteren" in _text(html["nl"]) and "Pompe à chaleur entière, par rapport à votre référence : hier" in _text(html["fr"])
    assert "Intera pompa di calore rispetto al riferimento: ieri" in _text(html["it"])
    assert "Whole heat pump against your baseline: yesterday" not in _text(html["dated"]) and "Whole heat pump against your baseline:" in _text(html["dated"])
    assert "data-sv-today" not in html["none"] and "data-sv-today" not in html["nobase"]
    if _playwright():
        await asyncio.to_thread(_daily_chromium, case("en", attrs), case("nl", attrs))


DAILY = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, c, dark] of [['daily_today_en', D.en, false], ['daily_today_nl_dark', D.nl, true]]) {
    const p = await b.newPage({ viewport: { width: 420, height: 900 }, deviceScaleFactor: 1, colorScheme: dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });" });
    await p.addScriptTag({ content: fs.readFileSync(D.card, 'utf8') });
    out[name] = await p.evaluate(async (c) => {
      const el = document.createElement('daikin-daily-summary-card'); el.setConfig({ window: 7 });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang } };
      await new Promise((r) => setTimeout(r, 100));
      const n = el.shadowRoot.querySelector('[data-sv-today]');
      return { line: n ? n.textContent : null };
    }, c);
    out[name].errors = errors;
    await p.screenshot({ path: `${D.shots}/${name}.png`, fullPage: true });
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


def _daily_chromium(en: dict[str, Any], nl: dict[str, Any]) -> None:
    SHOTS.mkdir(exist_ok=True)
    card = FRONT / "daikin-daily-summary-card.js"
    proc = subprocess.run(["node", "-e", DAILY], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"card": str(card), "en": en, "nl": nl, "shots": str(SHOTS)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["daily_today_en"]["errors"] == [] and "Whole heat pump against your baseline:" in out["daily_today_en"]["line"]
    assert out["daily_today_nl_dark"]["errors"] == [] and "Hele warmtepomp tegen je basislijn:" in out["daily_today_nl_dark"]["line"]
