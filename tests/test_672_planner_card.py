"""#672: Planner card 2.0 (Today, Plan, Hot water, Savings).

States from the real integration (R397): the #652 card fixture (prod-1's
database, plan and savings sensors) with the #643 cost wiring for the
heat_cost_total tariff. Node renders every tab in EN / NL / FR / IT;
Chromium mounts the element at phone and desktop width (R402).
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


def _plan_id(base: dict[str, Any]) -> str:
    return next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")


async def _base(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    return await card._states(hass, monkeypatch, before=lambda c: _wire(c, monkeypatch))


def _copy(base: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(base))
    return out


async def test_today_tab(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _base(hass, monkeypatch)
    out = card._node({lang: {**base, "lang": lang} for lang in card.LANGS})
    for k in card.LANGS:                                         # every v2 text in every language
        for sub in ("td", "pl", "s2"):
            assert set(out["i18n"][k][sub]) == set(out["i18n"]["en"][sub]), (k, sub)
        assert set(out["i18n"][k]["td"]["kind"]) == set(out["i18n"]["en"]["td"]["kind"]), k
        assert set(out["i18n"][k]["tabs"]) == {"today", "plan", "water", "savings", "advice", "settings"}, k
    html = out["cases"]["en"]["html"]["today"]
    t = card._text(html)
    assert "Advice only" in t and "updated 12:00" in t and "not updated" not in t       # fresh plan
    assert "Next recommendation · 13:00–14:00 Hot water at 13:00 instead of 19:00" in t
    assert "saves €0.29 · modelled" in t and "No effect on the room" in t
    assert "Room 20.4 °C target 20.5 °C · plan 20.0–21.5 °C" in t                      # room_c + band from the plan
    assert "Saving today €0.41 modelled" in t and "Price now €0.27/kWh cheap" in t
    assert "Solar now — peak 3.0 kW at 13:00" in t                                       # no forecast for the hour itself
    assert "Cheapest ahead: 12:00–16:00 · €0.27/kWh" in t and "Dearest ahead: 17:00–21:00 · €0.41/kWh" in t
    assert 'class="pc"' in html and 'aria-label="Price per hour today from €0.27 to €0.41 per kWh' in html
    assert "Upcoming actions 13:00–14:00 Hot water €0.29 15:00–16:00 Pre-heat 19:00–21:00 Coast" in t
    assert '<details class="tlx" open>' in html and 'data-act="tl"' in html                # wide: the timeline is open
    assert "Electricity cost Measured €1.95 At the usual hours €2.63" in t and 'class="cb"' in html
    assert "a comparison, not a measurement" in t
    for lang, words in (("nl", ("Volgend advies", "Alleen advies", "Goedkoopst nog: 12:00–16:00", "Komende acties")),
                        ("fr", ("Prochaine recommandation", "Conseil uniquement", "Le moins cher à venir", "Actions à venir")),
                        ("it", ("Prossimo consiglio", "Solo consigli", "Più economico in arrivo", "Prossime azioni"))):
        h = card._text(out["cases"][lang]["html"]["today"])
        assert all(w in h for w in words), (lang, h[:300])


async def test_today_edge_cases(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stale plan, negative prices, a fixed tariff, nothing planned, no house plan."""
    base = await _base(hass, monkeypatch)
    pid = _plan_id(base)
    stale = _copy(base)
    neg = _copy(base)
    for p in neg["states"][pid]["attributes"]["price"][14:16]:
        p["v"] = -0.05
    fixed = _copy(base)
    fa = fixed["states"][pid]["attributes"]
    fa["price"] = [dict(p, v=0.25, level=None) for p in fa["price"]]
    fa["actions"] = [a for a in fa["actions"] if a["kind"] not in ("cheap", "expensive")]
    calm = _copy(base)
    ca = calm["states"][pid]["attributes"]
    ca["actions"], ca["next"], ca["house"], ca["saving_cost"] = [], None, None, 0.0
    out = card._node({"stale": {**stale, "lang": "en", "clock": stale["states"][pid]["attributes"]["ts"] + 7200},
                      "neg": {**neg, "lang": "en"}, "fixed": {**fixed, "lang": "en"}, "calm": {**calm, "lang": "en"}})
    assert "not updated for over an hour" in card._text(out["cases"]["stale"]["html"]["today"])
    n = out["cases"]["neg"]["html"]["today"]
    assert "Below the line: negative prices" in card._text(n) and 'class="z"' in n
    f = card._text(out["cases"]["fixed"]["html"]["today"])
    assert "Fixed price: €0.25/kWh all day" in f and "Cheapest ahead" not in f and "€0.25/kWh fixed price" in f
    c = card._text(out["cases"]["calm"]["html"]["today"])
    assert "Nothing planned for the rest of today" in c and "No pre-heat, coast or hot-water move" in c
    assert "Room — No room sensor" in c and "Saving today — nothing to gain today" in c
    assert "house plan needs the measured heat loss" in c


async def test_plan_and_savings_tabs(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _base(hass, monkeypatch)
    legacy = {**base, "lang": "en", "cfg": {"default_tab": "actions"}}          # 1.x YAML keeps working
    out = card._node({**{lang: {**base, "lang": lang} for lang in card.LANGS}, "legacy": legacy})
    assert out["cases"]["legacy"]["model"]["tabs"] == ["today", "plan", "water", "savings", "settings"]   # #672: Settings always last
    p = card._text(out["cases"]["en"]["html"]["plan"])
    i1, i2, i3 = p.index("13:00–14:00 · Hot water"), p.index("15:00–16:00 · Pre-heat"), p.index("19:00–21:00 · Coast")
    assert i1 < i2 < i3                                                          # time order
    assert "Why: Heating the tank earlier costs less" in p and "Room may rise up to +1.0 °C (21.5 °C)" in p
    assert "Room may drop up to −0.5 °C (20.0 °C)" in p and "the room may rise up to 1.0 °C above your setpoint" in p
    assert "Details Price €0.27/kWh · cheap Outside 6.0 °C · forecast Sun 3.0 kW · forecast" in p and "Usual time 19:00" in p and "Basis modelled" in p
    assert "Windows today" in p and "Expensive 17:00–21:00" in p and "this card switches nothing" in p
    s = card._text(out["cases"]["en"]["html"]["savings"])
    assert "Measured electricity cost Week Month Year Measured cost €10.95 Heat pump electricity 46.5 kWh" in s
    assert "Measured €10.95 Usual hours €11.62 Difference: €0.68 less than at the usual hours" in s
    assert "Difference:" in s and "a comparison, not a measurement" in s
    assert "Modelled opportunities today" in s and "Pre-heat and coast" in s and "Pre-heat and coast €0.12 Hot water moves €0.29" in s
    assert "not added to the measured cost" in s and "damped_lwt_comfort_trim" in s
    assert 'data-sp="week"' in out["cases"]["en"]["html"]["savings"]
    for lang, words in (("nl", ("Waarom:", "Gemeten stroomkosten", "Berekende kansen vandaag")),
                        ("fr", ("Pourquoi :", "Coût mesuré de l'électricité", "Opportunités modélisées")),
                        ("it", ("Perché:", "Costo misurato dell'elettricità", "Opportunità modellate"))):
        h = card._text(out["cases"][lang]["html"]["plan"]) + card._text(out["cases"][lang]["html"]["savings"])
        assert all(w in h for w in words), lang


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone320', 336, false, 'fr'], ['phone', 390, false, 'en'], ['desktop', 1100, true, 'nl']]) {
    const p = await b.newPage({ viewport: { width: w, height: 1400 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light' });
    await p.clock.setFixedTime(new Date(D.clock * 1000));
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const css = dark ? ':root{--card-background-color:#1c1c1c;--primary-text-color:#e1e1e1;--secondary-text-color:#9b9b9b;--secondary-background-color:#282828;--divider-color:#3a3a3a}body{background:#111}'
      : ':root{--card-background-color:#fff;--primary-text-color:#212121;--secondary-text-color:#727272;--secondary-background-color:#f3f3f3;--divider-color:#e0e0e0}body{background:#fafafa}';
    await p.setContent(`<html><head><style>${css}</style></head><body style="margin:0;padding:8px;font-family:sans-serif"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block'; this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; } });"
      + "customElements.define('ha-form', class extends HTMLElement {});" });
    for (const f of [D.setup].concat(D.files)) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    out[name] = await p.evaluate(async (args) => {
      const [B, lang] = args;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const el = document.createElement('daikin-planner-card'); el.setConfig({ language: lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: B.states, entities: B.entities, devices: B.devices, config: B.config, language: lang, locale: { language: lang },
        user: { is_admin: true }, callWS: async () => ({ response: null }) };
      await wait(60);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const tabH = Math.min(...Array.from(R.querySelectorAll('.tab')).map((t) => t.getBoundingClientRect().height));
      const res = { fits: { today: fits() }, tabH, open: q('details.tlx').open };
      const preview = [...R.querySelectorAll('details.tlx')].find((d) => !d.querySelector('[data-act="tl"]'));
      preview.querySelector('summary').click(); await wait(30);
      res.preview = preview.open && preview.textContent.includes(lang === 'en' ? '0.75 kW' : '0,75 kW') && fits();

      q('summary[data-act="tl"]').click(); await wait(30);
      res.toggled = q('details.tlx').open;
      el.hass = Object.assign({}, el.hass); await wait(30);
      res.kept = q('details.tlx').open === res.toggled;                         /* survives a state update */
      q('[data-tab="savings"]').click(); await wait(30);
      res.fits.savings = fits();
      const btn = q('[data-sp="week"]');
      if (btn) { btn.click(); await wait(30); }
      res.week = q('[data-sp="week"]') && q('[data-sp="week"]').getAttribute('aria-pressed');
      q('[data-tab="plan"]').focus(); q('[data-tab="plan"]').click(); await wait(30);
      res.focus = R.activeElement && R.activeElement.getAttribute('data-tab');
      res.fits.plan = fits();
      return res;
    }, [D.base, lang]);
    out[name].errors = errors;
    const shot = async (tab, file) => {
      await p.evaluate((t) => { const R = document.querySelector('daikin-planner-card').shadowRoot; R.querySelector(`[data-tab="${t}"]`).click();
        if (R.activeElement) R.activeElement.blur(); }, tab);                     /* no focus ring left by the test */
      await p.waitForTimeout(40);
      await p.locator('daikin-planner-card').screenshot({ path: D.shots + '/' + name + '-' + file + '.png' });
    };
    await p.evaluate((o) => { const R = document.querySelector('daikin-planner-card').shadowRoot; R.querySelector('[data-tab="today"]').click();
      const d = R.querySelector('details.tlx');
      if (d && d.open !== o) R.querySelector('summary[data-act="tl"]').click(); }, out[name].open);   /* back to the first view */
    await p.waitForTimeout(30);
    await shot('today', 'today'); await shot('plan', 'plan'); await shot('savings', 'savings');
    await p.close();
  }
  await b.close();
  process.stdout.write(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_planner_v2_in_chromium(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _base(hass, monkeypatch)
    plan = base["states"][_plan_id(base)]["attributes"]
    begin = plan["ts"]
    plan["delayed_heat_advice"] = {"basis": "modeled_advice_only", "starts": [begin], "ends": [begin + 3600],
                                   "room_low_c": [20.1], "room_high_c": [21.2], "hp_kw": [0.75]}
    shots = card.SHOTS / "v2"
    shots.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=240, check=False,
                          input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "setup": str(card.FRONT / "dcm-setup.js"),
                                            "base": base, "shots": str(shots), "clock": card._clock(base)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name, r in out.items():
        assert r["errors"] == [] and all(r["fits"].values()) and r["preview"], (name, r)
        assert r["tabH"] >= 44 and r["kept"] and r["toggled"] != r["open"], (name, r)
        assert r["week"] == "true" and r["focus"] == "plan", (name, r)
    assert out["phone"]["open"] is False and out["desktop"]["open"] is True     # folded on a phone, open on a wide card
