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
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.storage import report_query as rq
from homeassistant.core import HomeAssistant
from tests.test_508_reports_card import FILES, FRONT, RUNNER, _card_case, _text
from tests.test_639_savings import _now, _with_history
from tests.test_native_cards_responsive import _playwright

SHOTS = Path(tempfile.gettempdir()) / "dcm-savings-shots"
SV_ID = {"en": "savings", "nl": "besparing", "fr": "economies", "it": "risparmio"}
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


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
        c["states"][sid] = {"entity_id": sid, "state": str(r["savings"]["state"]), "attributes": attrs}
    return {**c, "resp": resp, "config": {"language": lang}}


def _node(cases: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases,
                                            "tabs": ["savings"]}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_savings_tab_on_prod1_no_difference(hass: HomeAssistant) -> None:
    r = await _responses(hass, None)
    sav = r["month"]["data"]["savings"]
    assert sav["status"] == "no_difference" and not sav["shown"]          # prod-1 as it is
    out = await asyncio.to_thread(_node, {lang: _case(lang, r, r["month"]) for lang in SV_ID}
                                  | {"before": _case("en", r, r["before"]), "bare": _case("en", r, r["before"], sensor=False),
                                     "day": _case("en", r, r["day"])})
    en = _text(out["cases"]["en"]["savings"])
    assert "No measurable difference with your baseline over 15 days." in en
    assert "Baseline: your own history" in en and "frozen on Nov 13" in en
    assert "Saved" not in en.replace("Saved per day", "")                  # no kWh figure when not measured
    assert "Expected electricity" in en and "Electricity used" in en and "Days judged: 0 under a blueprint" in en
    assert "Days not judged" in en and "colder or warmer than the baseline saw: 1 days" in en
    assert "Saved per day and in total (kWh)" in out["cases"]["en"]["savings"]
    assert 'data-sv="no_difference"' in out["cases"]["en"]["savings"]
    assert "Geen meetbaar verschil met je basislijn over 15 dagen." in _text(out["cases"]["nl"]["savings"])
    assert "Aucun écart mesurable avec votre référence sur 15 jours." in _text(out["cases"]["fr"]["savings"])
    assert "Nessuna differenza misurabile con il riferimento in 15 giorni." in _text(out["cases"]["it"]["savings"])
    for lang, word in (("en", "Savings"), ("nl", "Besparing"), ("fr", "Économies"), ("it", "Risparmio")):
        assert 'data-tab="savings"' in out["cases"][lang]["savings"] and word in _text(out["cases"][lang]["savings"])
    # days before the freeze day there is no savings block; the baseline still shows
    before = _text(out["cases"]["before"]["savings"])
    assert "Baseline: your own history" in before and "Collecting a baseline" not in before
    assert 'data-sv="none"' in out["cases"]["bare"]["savings"] and "Collecting a baseline" in _text(out["cases"]["bare"]["savings"])
    # a single day: no chart, still the status
    assert "Saved per day and in total" not in out["cases"]["day"]["savings"]


async def test_savings_tab_measured_after_an_improvement(hass: HomeAssistant) -> None:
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
        callWS: async () => ({ response: c.resp }), callService: async () => {} };
      await wait(250);
      const R = el.shadowRoot;
      return { on: R.querySelector('.tab.on').getAttribute('data-tab'), text: R.querySelector('.panel').textContent,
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
    data = {"files": [str(FRONT / f) for f in FILES], "shots": str(SHOTS),
            "cases": {lang: _case(lang, r, r["month"]) for lang in ("en", "fr")}}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name, res in out.items():
        assert res["errors"] == [] and res["on"] == "savings" and res["svg"] and res["fits"], (name, res)
    assert "less electricity than expected" in out["savings_en"]["text"]
    assert "d'électricité en moins" in out["savings_fr_dark"]["text"]
    assert (SHOTS / "savings_en.png").exists() and (SHOTS / "savings_fr_dark.png").exists()
