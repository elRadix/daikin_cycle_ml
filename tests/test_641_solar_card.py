"""#641 PR 5: the Solar tab of custom:daikin-reports-card and the green
badge in the header bar of every native card.

The responses come from production code (R397): prod-1's history
(tests/fixtures/db via test_639) gets solar blocks from the recorder's
hourly statistics on the savings refresh, the solar planner makes today's
plan from a forecast, the solar sensor carries the periods, the plan and
the missed-solar advice, and report_query.get_report the month. Node
renders the tab in EN / NL / FR / IT; Chromium mounts the element in light
and dark at phone and desktop width (R402).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml import solar_planner as spl
from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.storage import report_query as rq
from homeassistant.core import HomeAssistant
from tests.test_508_reports_card import FILES, FRONT, RUNNER, _card_case, _text
from tests.test_639_savings import _with_history
from tests.test_641_solar_plan import _hourly_fake, _now, _setup_energy
from tests.test_native_cards_responsive import _playwright

H = 3600.0
SHOTS = Path(tempfile.gettempdir()) / "dcm-solar-shots"
SO_ID = {"en": "solar", "nl": "zonne_aandeel", "fr": "part_solaire", "it": "quota_solare"}
SV_ID = {"en": "savings", "nl": "besparing", "fr": "economies", "it": "risparmio"}
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


async def _responses(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    c = await _with_history(hass)
    _setup_energy(c)
    now = _now() - 4 * H                                           # 08:00 on the fixture's last day
    monkeypatch.setattr(es, "_hourly", _hourly_fake(2.0))

    async def forecast(hass: HomeAssistant, coordinator: Any) -> dict[float, float]:
        base = now - now % H
        return {base + k * H: (5000.0 if 2 <= k < 8 else 100.0) for k in range(-8, 40)}
    monkeypatch.setattr(pb, "solar", forecast)

    async def soc_stats(hass: HomeAssistant, entity: str, days: int) -> list[dict[str, Any]]:
        return []
    monkeypatch.setattr(co, "_room_statistics", soc_stats)
    hass.states.async_set("sensor.bat_soc", "100")  # Configured default target met; no reserve evidence needed.
    c.options = {**c.options, "floor_area_m2": 120, "heating_system": "underfloor", "screed_cm": 6}
    conn = c.db._require()
    sv = await st.async_refresh(hass, c, now=now)
    await spl.async_refresh(hass, c, now=now)
    res = await so.async_refresh(hass, c, now=now)
    spec = {d["key"]: d for d in sensor.SENSOR_DEFS}["solar"]
    month = await rq.get_report(conn, period_type="month", key="2026-11", include_days=True)
    day = await rq.get_report(conn, period_type="day", key=res["days"][-1]["day"], include_days=True)
    await c.async_refresh_report_summary()
    return json.loads(json.dumps({"solar": {"state": spec["value_fn"](None, c), "attributes": spec["attr_fn"](None, c)},
                                  "savings": sv, "month": month, "day": day, "summary": c.last_month_report},
                                 default=str))


def _case(lang: str, r: dict[str, Any], resp: dict[str, Any], solar: bool = True) -> dict[str, Any]:
    c = _card_case(lang if lang != "it" else "en", r["summary"])
    c["lang"] = lang
    sid = "sensor.daikin_cycle_ml_" + SV_ID[lang]
    c["entities"][sid] = {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": "dev1"}
    c["states"][sid] = {"entity_id": sid, "state": str(r["savings"]["state"]),
                        "attributes": {k: v for k, v in r["savings"].items() if k != "state"}}
    if solar:
        oid = "sensor.daikin_cycle_ml_" + SO_ID[lang]
        c["entities"][oid] = {"platform": "daikin_cycle_ml", "translation_key": "solar", "device_id": "dev1"}
        c["states"][oid] = {"entity_id": oid, "state": str(r["solar"]["state"]), "attributes": r["solar"]["attributes"]}
    return {**c, "resp": resp, "config": {"language": lang}}


def _node(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases,
                                            "tabs": ["solar", "savings"]}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_solar_tab(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    r = await _responses(hass, monkeypatch)
    period, attrs = r["month"]["data"]["solar"], r["solar"]["attributes"]
    assert period and period["green_pct"] is not None and attrs["missed"] and attrs["plan"]["plan"]["rows"]
    out = await asyncio.to_thread(_node, {lang: _case(lang, r, r["month"]) for lang in SO_ID}
                                  | {"day": _case("en", r, r["day"]), "bare": _case("en", r, r["month"], solar=False)})
    html = out["cases"]["en"]["solar"]
    en = _text(html)
    pct = f"{period['green_pct']:.0f} % of the heat pump's electricity was your own solar"
    assert pct in en and 'data-so="share"' in html and 'data-tab="solar"' in html
    assert "Straight from the panels" in en and "Through the battery" in en and "Fed into the grid" in en
    assert "Heat pump electricity per day: own solar and total (kWh)" in html and "Best solar days" in en
    assert "kWh green (" in en and "Saved on electricity" in en
    # A confirmed matching currency can be displayed, but a legacy value is
    # never silently re-denominated. Preserve the observed solar share.
    cases = {}
    for currency, evidence in (("matching", {"currency":"EUR","currency_status":"confirmed","days_unpriced_currency":3}),
                               ("mismatch", {"currency":"GBP","currency_status":"confirmed"}),
                               ("legacy", {}), ("unknown", {"currency":"EUR"})):
        resp = {**r["month"], "data": {**r["month"]["data"],
               "solar": {**period, "value":10.50, **evidence}}}
        cases[currency] = {**_case("en", r, resp), "ha_config":{"currency":"EUR"}}
    monetary = _node(cases)["cases"]
    assert "€10.50" in _text(monetary["matching"]["solar"])
    assert "3 days excluded because the currency is unknown" in _text(monetary["matching"]["solar"])
    for key in ("mismatch", "legacy", "unknown"):
        assert "Currency unknown or different" in _text(monetary[key]["solar"])
        assert "€10.50" not in _text(monetary[key]["solar"])
    m = attrs["missed"]
    assert f"kWh of solar went to the grid while the heat pump took {m['grid_kwh']:.1f} kWh" in en
    assert f"a solar boost could have used {m['could_kwh']:.1f} kWh of it" in en
    assert ("of it (no more than the heat" in en) is m["capped"] and 'data-so="missed"' in html
    plan = attrs["plan"]["plan"]
    assert "Today's solar plan" in en and "Forecast per hour (kWh)" in html and 'data-so="plan"' in html
    assert ("Boost window" in en) if plan["ok"] else (plan["reason"] in ("no_spare", "no_storage", "too_small"))
    assert "Forecast learning: still collecting" in en and "Counted proportionally" in en
    assert "undefined" not in html and "NaN" not in html
    # the savings tab gets the green part of the same days (#639)
    assert f"In these days {period['green_pct']:.0f} % of the heat pump's electricity was your own solar" in \
        _text(out["cases"]["en"]["savings"])
    for lang, word, head in (("nl", "Zon", "van de stroom van de warmtepomp kwam van je eigen zon"),
                             ("fr", "Solaire", "de l'électricité de la pompe à chaleur venait de votre soleil"),
                             ("it", "Solare", "dell'elettricità della pompa di calore veniva dal tuo sole")):
        t = _text(out["cases"][lang]["solar"])
        assert word in t and head in t, lang
    # a single day: no chart per day; without the solar sensor: no plan, no advice
    assert "per day" not in out["cases"]["day"]["solar"] and pct.split(" %")[0] in _text(out["cases"]["day"]["solar"])
    bare = out["cases"]["bare"]["solar"]
    assert "Today's solar plan" not in _text(bare) and 'data-so="missed"' not in bare and 'data-so="share"' in bare
    await asyncio.to_thread(_efficiency, r)
    if _playwright():
        await asyncio.to_thread(_chromium, r)


def _efficiency(r: dict[str, Any]) -> None:
    """The Efficiency card's Control tab: the missed solar under "Solar boost" (the badge: _chromium)."""
    from tests.test_efficiency_native_card import _case as eff_case, _run as eff_run   # noqa: PLC0415

    cases = {}
    for lang in SO_ID:
        c = eff_case(lang)
        oid = "sensor.daikin_cycle_ml_" + SO_ID[lang]
        c["entities"][oid] = {"platform": "daikin_cycle_ml", "translation_key": "solar"}
        c["states"][oid] = {"entity_id": oid, "state": str(r["solar"]["state"]), "attributes": r["solar"]["attributes"]}
        cases[lang] = c
    out = eff_run(cases)
    m = r["solar"]["attributes"]["missed"]
    kwh = f"{m['could_kwh']:.1f}"
    words = {"en": ("Solar boost", kwh), "nl": ("Zonneboost", kwh.replace(".", ",")),
             "fr": ("Boost solaire", kwh.replace(".", ",")), "it": ("Boost solare", kwh.replace(".", ","))}
    for lang, (name, n) in words.items():
        h = out["cases"][lang]["html"]["control"]
        t = _text(h)
        assert out["cases"][lang]["ids"]["solar"] and 'data-missed="1"' in h and name in t and n in t, lang
        note = _text(h[h.index('data-missed="1"'):].split("</div>")[0])
        assert n in note and "☀" in note, (lang, note)
    if _playwright():   # R402: the element in Chromium (the shared bar carries the green badge)
        from tests.test_574_control_card import BROWSER, _node as ctl_node   # noqa: PLC0415
        from tests.test_efficiency_native_card import ORDER   # noqa: PLC0415

        SHOTS.mkdir(exist_ok=True)
        # without the "another card" step: this fixture has no Control badge to click
        shoot = BROWSER.split("  /* another card")[0] + "  process.stdout.write(JSON.stringify(out)); await b.close();\n})();\n"
        br = ctl_node(shoot, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                                "shots": str(SHOTS), "cases": {"en_control": {**cases["en"], "tab": "control"},
                                                               "eff_fr_dark": {**cases["fr"], "tab": "control", "dark": True}}})
        for name in ("en_control", "eff_fr_dark"):
            assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", t), lang


def test_solar_tab_without_data() -> None:
    """No solar meter: the sensor's reason, else the generic hint; a dark day."""
    summary = {"cop": 3.1, "period": "2026-11"}
    base = {"found": True, "period_type": "month", "key": "2026-11", "available": ["2026-11"], "data": {}, "days": []}
    reasons = {"no_meter": {"state": "unknown", "attributes": {"reason": "no_heat_pump_meter"}},
               "waiting": {"state": "unknown", "attributes": {"reason": "no_days"}}}
    cases = {}
    for name, sol in reasons.items():
        r = {"summary": summary, "savings": {"state": None}, "solar": sol}
        cases[name] = _case("en", r, base)
    r = {"summary": summary, "savings": {"state": None}, "solar": {"state": "unknown", "attributes": {}}}
    cases["none"] = _case("en", r, base, solar=False)
    dark = {**base, "data": {"solar": {"green_pct": None, "hp_kwh": 0.05, "green_kwh": 0.0}}}
    cases["dark"] = _case("en", r, dark, solar=False)
    partial = {**base, "data": {"solar": {"coverage_complete": False, "days": 1, "missing_days": 1}}}
    cases["partial"] = _case("en", r, partial, solar=False)
    plan = {"plan": {"plan": {"ok": False, "reason": "no_storage", "rows": []}, "learning": {"skill": -0.2, "slots": 4}},
            "mode": "hp_first"}
    cases["raw"] = _case("en", {**r, "solar": {"state": "40", "attributes": plan}}, base)
    good = {"plan": {"plan": {"ok": False, "reason": "bogus", "rows": []}, "learning": {"skill": 0.25, "slots": 9}}}
    cases["good"] = _case("en", {**r, "solar": {"state": "40", "attributes": good}}, base)
    out = _node(cases)
    assert "has no meter for the heat pump" in _text(out["cases"]["no_meter"]["solar"])
    assert "Waiting for the first hourly statistics" in _text(out["cases"]["waiting"]["solar"])
    assert "No solar data: add your solar panels" in _text(out["cases"]["none"]["solar"])
    assert 'data-so="low"' in out["cases"]["dark"]["solar"] and "Too little heat pump electricity" in _text(out["cases"]["dark"]["solar"])
    assert 'data-so="incomplete"' in out["cases"]["partial"]["solar"]
    assert 'data-so="share"' not in out["cases"]["partial"]["solar"]
    assert "some meter readings are missing" in _text(out["cases"]["partial"]["solar"])
    raw = _text(out["cases"]["raw"]["solar"])
    assert "is not known yet" in raw and "the raw forecast is closer so far" in raw and "Counted heat pump first" in raw
    good_t = _text(out["cases"]["good"]["solar"])
    assert "9 hours of the day scored, 25 % closer" in good_t and "Solar boost plan unavailable." in good_t


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['solar_en', 390, false, 'en'], ['solar_nl_dark', 900, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1600 }, deviceScaleFactor: 1, colorScheme: dark ? 'dark' : 'light' });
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
      const el = document.createElement('daikin-reports-card'); el.setConfig({ language: A.lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, devices: c.devices, language: A.lang, locale: { language: A.lang },
        config: { currency: 'EUR' },
        callWS: async (msg) => { if (msg.service !== 'get_report') throw new Error('no setup here'); return { response: c.resp }; }, callService: async () => {} };
      await wait(250);
      const R = el.shadowRoot;
      await wait(250);
      const badge = R.querySelector('[data-ds="so"]');
      const before = R.querySelector('.tab.on').getAttribute('data-tab');
      (badge || R.querySelector('[data-tab="solar"]')).click();
      await wait(150);
      const h=el.hass;
      el.hass={...h,config:{...h.config,currency:"GBP"},locale:{language:A.lang},language:A.lang};
      await wait(20);
      const switched=R.querySelector('.panel').textContent;
      el.hass=h;
      return { switched, badge: badge ? badge.textContent : null, before, on: R.querySelector('.tab.on').getAttribute('data-tab'),
        text: R.querySelector('.panel').textContent, svg: R.querySelectorAll('.panel svg').length,
        fits: document.documentElement.scrollWidth <= window.innerWidth + 1 };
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
            "cases": {lang: _case(lang, r, r["month"]) for lang in ("en", "nl")}}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    state = r["solar"]["state"]
    for name, res in out.items():
        assert res["errors"] == [] and res["before"] == "overview" and res["on"] == "solar", (name, res)
        assert res["svg"] >= 2 and res["fits"], (name, res)
    if state is None:
        assert r["solar"]["attributes"]["month"]["coverage_complete"] is False
        assert out["solar_en"]["badge"] is None and out["solar_nl_dark"]["badge"] is None
    else:
        pct = round(float(state))
        assert out["solar_en"]["badge"] == f"☀ {pct} % green this month"
        assert out["solar_nl_dark"]["badge"] == f"☀ {pct} % groen deze maand"
    assert "£" not in out["solar_en"]["switched"]
    assert "€" not in out["solar_en"]["text"]
    assert "currency" in out["solar_en"]["text"].lower()
    assert "Zonneplan van vandaag" in out["solar_nl_dark"]["text"]
    assert (SHOTS / "solar_en.png").exists() and (SHOTS / "solar_nl_dark.png").exists()


async def _planner_states(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The Planner card's hass (test_652) with today's solar plan from the engine."""
    from custom_components.daikin_cycle_ml.engine import day_plan as dp
    from custom_components.daikin_cycle_ml.engine import solar_plan as sp
    from tests.test_652_plan_builder import NOON
    from tests.test_652_planner_card import _states

    async def hook(c: Any) -> None:
        tz = dt.timezone(dt.timedelta(hours=1))                     # Europe/Brussels in winter
        hours = dp.day_hours(dt.datetime.fromtimestamp(NOON, tz).date(), tz)
        pv = {h: (3.0 if 13 <= dt.datetime.fromtimestamp(h, tz).hour < 16 else 0.1) for h in hours}
        c.solar_plan = {"plan": sp.plan(hours=hours, now=NOON, pv_kwh=pv, base_kw=lambda h: 0.4,
                                        hp_kw={h: 0.5 for h in hours}, store_kwh_k=5.0, cop=4.0, hp_max_kw=3.0,
                                        ramp_min=20.0)}
        assert c.solar_plan["plan"]["ok"]
    return await _states(hass, monkeypatch, savings=False, hook=hook)


async def test_planner_shows_the_solar_boost(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_652_planner_card import _node as planner_node
    base = await _planner_states(hass, monkeypatch)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    attrs = base["states"][pid]["attributes"]
    boost = next(a for a in attrs["actions"] if a["kind"] == "solar_boost")
    assert attrs["spare"] and base["states"][pid]["state"] in ("solar_boost", "dhw_reheat", "preheat", "coast")
    out = await asyncio.to_thread(planner_node, {lang: {**base, "lang": lang} for lang in ("en", "nl", "fr", "it")})
    en = out["cases"]["en"]
    assert any(p["kind"] == "solar_boost" for p in en["model"]["planned"])
    acts = _text(en["html"]["plan"])
    assert "Solar boost 12:40–16:00" in acts
    def js1(v: float) -> str:                                           # toFixed(1) rounds half up
        return str(Decimal(str(v)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    assert f"About {js1(boost['green_kwh'])} kWh of your own solar is spare" in acts
    assert f"the house may rise up to {js1(boost['extra_k'])} °C" in acts
    today = en["html"]["today"]
    assert "spare solar" in _text(today) and "#7CB342" in today
    for lang, word in (("nl", "Zonneboost 12:40–16:00"), ("fr", "Boost solaire 12:40–16:00"), ("it", "Boost solare 12:40–16:00")):
        assert word in _text(out["cases"][lang]["html"]["plan"]), lang
    if _playwright():
        await asyncio.to_thread(_planner_chromium, base)


PLANNER_BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['planner_en', 390, false, 'en'], ['planner_fr_dark', 900, true, 'fr']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1300 }, deviceScaleFactor: 1, colorScheme: dark ? 'dark' : 'light' });
    if (D.clock) await p.clock.setFixedTime(new Date(D.clock * 1000));
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (args) => {
      const [B, lang, tab] = args;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const el = document.createElement('daikin-planner-card'); el.setConfig({ default_tab: tab, language: lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: B.states, entities: B.entities, devices: B.devices, config: B.config, language: lang, locale: { language: lang },
        callWS: async () => { throw new Error('no setup here'); } };
      await wait(120);
      const R = el.shadowRoot;
      if (tab === 'today') { R.querySelector('.dp-more[data-tab="plan"]').click(); await wait(40); }
      for (const d of R.querySelectorAll('details')) d.open = true;
      return { text: R.querySelector('.body').textContent, spare: R.querySelectorAll('rect[fill="#7CB342"]').length,
        fits: document.documentElement.scrollWidth <= window.innerWidth + 1 };
    }, [D.base, lang, name === 'planner_en' ? 'today' : 'actions']);
    out[name].errors = errors;
    await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '.png' });
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


def _planner_chromium(base: dict[str, Any]) -> None:
    from tests.test_652_planner_card import FILES as PFILES, _clock
    SHOTS.mkdir(exist_ok=True)
    proc = subprocess.run(["node", "-e", PLANNER_BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in [*PFILES, "dcm-setup.js"]],
                                            "base": base, "shots": str(SHOTS), "clock": _clock(base)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name, res in out.items():
        assert res["errors"] == [] and res["fits"], (name, res)
    assert out["planner_en"]["spare"] >= 2                      # spare bar(s) + the plan lane's boost
    assert "Boost solaire 12:40–16:00" in out["planner_fr_dark"]["text"]


def test_open_solar_report_and_forecast():
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from freezegun import freeze_time
    from custom_components.daikin_cycle_ml.services_reports import _live_solar

    tz = ZoneInfo("Europe/Brussels")
    day = "2026-12-18"
    stamp = dt.datetime(2026, 12, 18, 10, 2, tzinfo=tz).timestamp()
    missing = {"v": 2, "coverage_complete": False}
    month = {"v": 2, "days": 18, "green_pct": 17.6, "hp_kwh": 300.49, "green_kwh": 52.759,
             "direct_kwh": 34.789, "battery_kwh": 17.97, "solar_kwh": 149.4}
    today = {"v": 2, "hp_kwh": 5.01, "green_kwh": 0.038, "green_pct": 0.8}
    live = {"ts": stamp, "month": month, "today": today, "days": [{"day": day, **today}]}
    base = {"found": True, "period_type": "month", "key": "2026-12", "mode": "all", "finalised": False,
            "data": {"solar": missing}, "days": [{"day": day, "finalised": False}, {"day": "2026-12-17", "finalised": True}]}
    with freeze_time("2026-12-18T10:08:54+01:00"):
        for override in ({"month": missing}, {"month": {**month, "days": 17}}, {"ts": stamp - 86400}):
            _live_solar(base, SimpleNamespace(solar={**live, **override}), tz)
            assert base["data"]["solar"] == missing
        coord = SimpleNamespace(solar=live)
        for changes in ({"finalised": True}, {"mode": "heating"}, {"key": "2026-11"}):
            _live_solar({**base, **changes}, coord, tz)
            assert base["data"]["solar"] == missing
        daily = {**base, "period_type": "day", "key": day, "data": {}, "days": []}
        _live_solar(daily, coord, tz)
        assert daily["data"]["solar"] == today
        _live_solar(base, coord, tz)
        _live_solar(base, coord, tz)
        assert base["data"]["solar"] == month
        assert base["days"][0]["solar"]["green_pct"] == 0.8
        assert "solar" not in base["days"][1]
        base["data"]["solar"] = missing
        live["days"].append({**today, "day": "2026-12-17"})
        _live_solar(base, coord, tz)
        assert base["days"][1]["solar"]["green_kwh"] == today["green_kwh"]
        base["data"]["solar"] = missing
        base["days"][1]["solar"] = month
        _live_solar(base, coord, tz)
        assert base["days"][1]["solar"] == month
    cases = {}
    for reason in ("no_spare", "battery_unverified", "no_forecast"):
        plan = {"plan": {"ok": False, "reason": reason, "rows": []}}
        if reason != "no_forecast":
            plan.update(forecast_kwh=14.48, forecast_hours=1, day_hours=24)
        else:
            plan = {"reason": reason}
        r = {"summary": {"period": "2026-11", "cop": 5.38}, "savings": {"state": None},
             "solar": {"state": "17.6", "attributes": {"plan": plan}}}
        cases[reason] = _case("nl", r, base)
    out = _node(cases)["cases"]
    for reason, case in out.items():
        html = case["solar"]
        assert 'data-so="share"' in html and 'data-so="incomplete"' not in html
        assert ("Geen zonneverwachting" in html) == (reason == "no_forecast")
        assert ("Gedeeltelijke zonneverwachting" in html) == (reason != "no_forecast")
        assert ("14,5 kWh" in html) == (reason != "no_forecast")
    assert "Accureserve onbekend" in out["battery_unverified"]["solar"]
    assert "Vandaag geen zonnestroom over" in out["no_spare"]["solar"]
