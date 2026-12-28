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
        assert set(out["i18n"][k]["tabs"]) == {"today", "plan", "water", "savings", "advice", "control", "emhass", "settings"}, k
    html = out["cases"]["en"]["html"]["today"]
    t = card._text(html)
    assert "Advice only" in t and "older than an hour" not in t       # fresh plan
    assert "Next recommendation · 13:00–14:00 Hot water at 13:00 instead of 19:00" in t
    assert "saves €0.21 · modelled" in t and "No effect on the room" in t
    assert "Room 20.4 °C At plan time Room target 20.5 °C At plan time · plan 20.0–21.5 °C" in t                      # room_c + band from the plan
    assert "Saving today €0.24 modelled" in t and "Price now €0.17/kWh Current rate · until 13:00" in t
    assert "Solar now — peak 3.0 kW at 13:00" in t and "Most sun 3.0 kW at 13:00" in t                                       # no forecast for the hour itself
    assert "Cheapest ahead: 12:00–16:00 · €0.17/kWh" in t and "Dearest ahead: 17:00–21:00 · €0.31/kWh" in t
    assert 'class="pc"' in html and 'aria-label="Price per hour today from €0.17 to €0.31 per kWh' in html
    assert "Upcoming actions Open plan 13:00–16:00 Pre-heat 18:00–20:00 Coast" in t
    # #1828: the first page has the state, the day and what comes; the rest is on the details page.
    first = t[:t.index("Details: weather, cost and use")]
    assert ("Coming up 13:00 Hot water Suggestion · expires at 13:00 (59 min left) 13:00 Pre-heat Suggestion · expires at 16:00 (3 h 59 min left)"
            " 18:00 Coast Suggestion · expires at 20:00 (7 h 59 min left)") in first
    assert "Next recommendation" not in first and "€" not in first
    assert "Electricity cost Measured €1.95 At the usual hours €2.63" in t and 'class="cb"' in html
    assert "a comparison, not a measurement" in t
    for lang, words in (("nl", ("Volgend advies", "Alleen advies", "Goedkoopst nog: 12:00–16:00", "Komende acties")),
                        ("fr", ("Prochaine recommandation", "Conseil uniquement", "Le moins cher à venir", "Actions à venir")),
                        ("it", ("Prossimo consiglio", "Solo consigli", "Più economico in arrivo", "Prossime azioni"))):
        h = card._text(out["cases"][lang]["html"]["today"])
        assert all(w in h for w in words), (lang, h[:300])


async def test_today_live_room_without_house_plan(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real HA entry point has room data despite a cold-start house model.

    The fixed timestamp makes the serialized live snapshot fresh relative to
    the replay clock; no actual user measurements or physical writes.
    """
    async def hook(c: Any) -> None:
        c.house_cooldown = {"room_sensor": True, "nights": 0, "published": False, "capacity_kwh_k": None}
        hass.states.async_set(c.indoor_temp_entity, "22.2")
        c.options = {**c.options, "room_setpoint_c": 21.0}

    base = await card._states(hass, monkeypatch, hook=hook)
    pid = _plan_id(base)
    attrs = base["states"][pid]["attributes"]
    assert attrs["house"] is None and attrs["house_waiting"] == "cooldown_learning"
    assert attrs["hp_plan"] == [] and attrs["estimates"]["heat_kwh"] is None
    cid = next(k for k, v in base["entities"].items() if v["translation_key"] == "cycle_state")
    cycle = base["states"][cid]
    assert cycle["attributes"]["automation"]["room_c"] == 22.2
    assert cycle["attributes"]["automation"]["room_setpoint_c"] == 21.0
    import datetime as dt
    cycle["last_reported"] = dt.datetime.fromtimestamp(attrs["ts"], dt.UTC).isoformat()
    cycle["state"] = "running"
    cycle["attributes"]["automation"].update(running=True, mode="heating", defrost=False)
    stale = _copy(base)
    stale["states"][cid]["last_reported"] = dt.datetime.fromtimestamp(attrs["ts"] - 600, dt.UTC).isoformat()
    cases = {lang: {**base, "lang": lang} for lang in card.LANGS}
    out = card._node({**cases, "stale": {**stale, "lang": "en"}})
    for lang in card.LANGS:
        html = out["cases"][lang]["html"]["today"]
        rendered = card._text(html)
        locale = out["i18n"][lang]
        for value in ("22.2", "21.0") if lang == "en" else ("22,2", "21,0"):
            assert value + "°" in rendered and rendered.count(value + " °C") == 1, (lang, rendered)     # first page, and its details
        assert rendered.count(locale["house_waiting"]["cooldown_learning"]) == 1
        # #1712: explicitly tell the user why the remaining-day COP is absent.
        assert "COP" in locale["house_waiting"]["cooldown_learning"]
        assert locale["td"]["no_room"] not in rendered
    rendered = card._text(out["cases"]["stale"]["html"]["today"])
    assert "22.2" not in rendered and "21.0" not in rendered
    assert "No fresh readings" in rendered and "Room temperature unavailable" in rendered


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
    fa["price_kind"] = "fixed"
    fa["price_evidence"] = {"status": "confirmed", "currency": "EUR",
        "verified_price_ts": [row["ts"] for row in fa["price"]], "cost_status": "confirmed"}
    fa["price"] = [dict(p, v=0.25, level=None) for p in fa["price"]]
    fa["actions"], fa["next"] = [], None
    variable = _copy(neg)
    va = variable["states"][pid]["attributes"]
    va["price_kind"] = "dynamic"
    va["price"] = [dict(p, level=None) for p in va["price"]]
    va["saving_cost"] = -0.15
    gap = _copy(fixed)
    ga = gap["states"][pid]["attributes"]
    ga["price"][-1]["v"] = None
    ga["house"] = None
    expired = _copy(base)
    ea = expired["states"][pid]["attributes"]
    ea["actions"], ea["next"] = [ea["next"]], ea["next"]
    ea["now"] = ea["next"]["end"]
    ea["ts"] = ea["now"]
    ea["saving_cost"] = 0.0
    calm = _copy(base)
    ca = calm["states"][pid]["attributes"]
    ca["actions"], ca["next"], ca["house"], ca["saving_cost"] = [], None, None, 0.0
    out = card._node({"stale": {**stale, "lang": "en", "clock": stale["states"][pid]["attributes"]["ts"] + 7200},
                      "neg": {**neg, "lang": "en"}, "fixed": {**fixed, "lang": "en"}, "calm": {**calm, "lang": "en"},
                      "variable": {**variable, "lang": "en"}, "gap": {**gap, "lang": "en"},
                      "expired": {**expired, "lang": "en"}})
    old = card._text(out["cases"]["stale"]["html"]["today"])
    assert "The plan is older than an hour." in old and "Plan needs an update" in old
    old = old[:old.index("Details: weather, cost and use")]                               # the first page: nothing to act on
    assert "Nothing is planned." in old and "Suggestion" not in old
    n = out["cases"]["neg"]["html"]["today"]
    assert "Below the line: negative prices" in card._text(n) and 'class="z"' in n
    f = out["cases"]["fixed"]["html"]["today"]
    assert "Fixed price: €0.25/kWh all day" in f and "Cheapest ahead" not in f and 'class="pc"' not in f
    assert "Upcoming actions" not in f and f.count("Nothing planned for the rest of today") >= 1
    v = out["cases"]["variable"]["html"]["today"]
    assert 'class="pc"' in v and "Fixed price:" not in v and "-€0.15" in card._text(v)
    g = out["cases"]["gap"]["html"]["today"]
    assert 'class="pc"' in g and "Fixed price:" not in g and "No current recommendation" in g
    x = card._text(out["cases"]["expired"]["html"]["today"])
    assert "Hot water 13:00" not in x[:x.index("Details: weather, cost and use")] and "Saving today €0.00 modelled" in x
    assert "Earlier recommendations (1)" in out["cases"]["expired"]["html"]["plan"]
    c = card._text(out["cases"]["calm"]["html"]["today"])
    assert "No current recommendation" in c and "Missing data is not zero savings" in c
    assert "Room — Room temperature unavailable" in c and "Saving today — Estimate unavailable" in c
    assert "house plan needs the measured heat loss" in c


async def test_plan_and_savings_tabs(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    base = await _base(hass, monkeypatch)
    legacy = {**base, "lang": "en", "cfg": {"default_tab": "actions"}}          # 1.x YAML keeps working
    out = card._node({**{lang: {**base, "lang": lang} for lang in card.LANGS}, "legacy": legacy})
    assert out["cases"]["legacy"]["model"]["tabs"] == ["today", "plan", "water", "savings", "control"]   # #1006: Settings moved to the header gear
    p = card._text(out["cases"]["en"]["html"]["plan"])
    i1, i2, i3 = p.index("13:00–14:00 · Hot water"), p.index("13:00–16:00 · Pre-heat"), p.index("18:00–20:00 · Coast")
    assert i1 < i2 < i3                                                          # time order
    assert "Why: Heating the tank earlier costs less" in p and "Room may rise up to +1.0 °C (21.5 °C)" in p
    assert "Room may drop up to −0.5 °C (20.0 °C)" in p and "the room may rise up to 1.0 °C above your setpoint" in p
    assert "Details Price €0.17/kWh · cheap Outside 6.0 °C · forecast Sun 3.0 kW · forecast" in p and "Usual time 19:00" in p and "Basis modelled" in p
    assert "Forecast context" in p and "Expensive 17:00–21:00" in p
    assert p.count("Viewing this card does not apply the plan.") == 1
    s = card._text(out["cases"]["en"]["html"]["savings"])
    assert "Week Month Year Electricity for your heat pump, measured" in s and "Measured · Month €10.95 Heat pump electricity cost" in s
    assert "Heat pump electricity 46.5 kWh" in s
    assert "Difference: €0.68 less than at the usual hours" in s
    assert "Measured €10.95 · Usual hours €11.62" in s and "a comparison, not a measurement" in s
    assert "Modelled opportunities today" in s and "Pre-heat and coast Estimated to cost €0.03 less." in s
    assert "Hot water moves Estimated to cost €0.21 less." in s
    assert "not added to the measured cost" in s and "Water Temperature Comfort Trim" in s
    assert 'data-sp="week"' in out["cases"]["en"]["html"]["savings"]
    for lang, words in (("nl", ("Waarom:", "Stroom voor je warmtepomp, gemeten", "Berekende kansen vandaag")),
                        ("fr", ("Pourquoi :", "mesur", "Opportunités modélisées")),
                        ("it", ("Perché:", "misurat", "Opportunità modellate"))):
        h = card._text(out["cases"][lang]["html"]["plan"]) + card._text(out["cases"][lang]["html"]["savings"])
        assert all(w in h for w in words), lang


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, w, dark, lang] of [['phone320', 336, false, 'fr'], ['phone-fixed', 390, false, 'nl'], ['phone', 390, false, 'en'], ['desktop', 1100, true, 'nl']]) {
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
      const [B, lang, fixed] = args;
      if (fixed) {
        const st = Object.keys(B.entities).find((key) => B.entities[key].translation_key === 'plan');
        const a = B.states[st].attributes;
        a.price_kind = "fixed"; a.price_evidence = {status:"confirmed",currency:"EUR",verified_price_ts:a.price.map(r=>r.ts),cost_status:"confirmed"}; a.price = a.price.map((r) => ({...r, v: .25, level: null}));
        a.actions = []; a.next = null; a.saving_cost = 0;
      }
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const el = document.createElement('daikin-planner-card'); el.setConfig({ language: lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: B.states, entities: B.entities, devices: B.devices, config: B.config, language: lang, locale: { language: lang },
        user: { is_admin: true }, callWS: async () => ({ response: null }) };
      await wait(60);
      const R = el.shadowRoot, q = (s) => R.querySelector(s);
      const fits = () => document.documentElement.scrollWidth <= window.innerWidth + 1;
      const tabH = Math.min(...Array.from(R.querySelectorAll('.tab')).map((t) => t.getBoundingClientRect().height));
      const tl = () => q('summary[data-act="tl"]').closest('details');
      const res = { fits: { today: fits() }, headerFits: q('.dp-hd .ht').scrollWidth <= q('.dp-hd .ht').clientWidth + 1, tabH };
      const open = () => { for (const d of R.querySelectorAll('details[data-dp-fold]')) if (!d.open) d.querySelector('summary').click(); };
      q('.dp-more[data-tab="plan"]').focus(); q('.dp-more[data-tab="plan"]').click(); await wait(30); open(); await wait(30);
      res.focus = q('.dp-back')?.getAttribute('data-tab');
      Object.assign(res, { open: tl().open,
        fixed: !!q('.tariff-summary') && !q('.pc') && !q('.today-up') && R.querySelectorAll('.hero').length === 1 });
      const preview = [...R.querySelectorAll('details.tlx')].find((d) => d.textContent.includes(lang === 'en' ? '0.75 kW' : '0,75 kW'));
      preview.querySelector('summary').click(); await wait(30);
      res.preview = preview.open && preview.textContent.includes(lang === 'en' ? '0.75 kW' : '0,75 kW') && fits();

      q('summary[data-act="tl"]').click(); await wait(30);
      res.toggled = tl().open;
      const pickers = () => [...R.querySelectorAll('[data-plan-hour]')], picker = pickers()[0]; picker.focus();
      picker.value = '13'; picker.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
      await wait(20);
      res.hour = pickers().every((x) => x.value === '13') && R.activeElement?.matches('[data-plan-hour]') && !!q('.hour') && !!q('rect.sel');
      const cost = q('[data-plan-cost]');
      res.costClosed = !cost.open; cost.querySelector('summary').click();
      el.hass = Object.assign({}, el.hass); await wait(30);
      res.costKept = q('[data-plan-cost]').open; cost.querySelector('summary').click();
      res.kept = tl().open === res.toggled;                         /* survives a state update */
      q('[data-tab="savings"]').click(); await wait(30);
      res.fits.savings = fits();
      const btn = q('[data-sp="week"]');
      if (btn) { btn.click(); await wait(30); }
      res.week = q('[data-sp="week"]') && q('[data-sp="week"]').getAttribute('aria-pressed');
      q('[data-tab="today"]').click(); await wait(30); q('.dp-more[data-tab="plan"]').click(); await wait(30);
      res.fits.plan = fits();
      return res;
    }, [D.base, lang, name === 'phone-fixed']);
    out[name].errors = errors;
    const shot = async (tab, file) => {
      await p.evaluate((t) => { const R = document.querySelector('daikin-planner-card').shadowRoot; if (t === 'plan') R.querySelector('[data-tab="today"]').click();
        R.querySelector(`${t === 'plan' ? '.dp-more' : ''}[data-tab="${t}"]`).click();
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
        assert r["errors"] == [] and all(r["fits"].values()) and r["preview"] and r["hour"], (name, r)
        assert r["headerFits"] and r["costClosed"] and r["costKept"] and r["tabH"] >= 44 and r["kept"] and r["toggled"] != r["open"], (name, r)
        assert r["week"] == "true" and r["focus"] == "today", (name, r)
    assert out["phone-fixed"]["fixed"]
    assert all(not r["open"] for r in out.values())  # opt-in at every width


async def test_auto_tariff_preview_localized_and_never_promoted_to_savings(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = await _base(hass, monkeypatch)
    a = base["states"][_plan_id(base)]["attributes"]
    a["price"] = [dict(p, v=None, level=None) for p in a["price"]]
    a.update(actions=[], next=None, price_kind=None, house=None, saving_cost=0)
    a["tariff_preview"] = {"status": "available", "provider": "Nord Pool", "currency": "EUR",
                           "basis": "market", "expires": a["now"] + 900, "through": a["now"] + 3600,
                           "rate": 0.0, "cheapest": {"start": a["now"] + 900,
                                                     "end": a["now"] + 1800, "rate": -0.07}}
    expired = _copy(base)
    expired["states"][_plan_id(base)]["attributes"]["tariff_preview"]["expires"] = a["now"]
    cases = {lang: {**base, "lang": lang} for lang in card.LANGS}
    out = card._node({**cases, "expired": expired})["cases"]
    for lang, basis in (("en", "Market rate · not your bill"), ("nl", "Marktprijs · niet je factuur"),
                        ("fr", "Prix de marché · hors facture"), ("it", "Prezzo di mercato · non è la bolletta")):
        html = card._text(out[lang]["html"]["today"])
        assert "Nord Pool" in html and basis in html
    assert "€0.00/kWh" in card._text(out["en"]["html"]["today"])
    stale = card._text(out["expired"]["html"]["today"])
    assert "Rates unavailable" in stale and "€0.00/kWh" not in stale


async def test_savings_distinguishes_measured_cost_from_unverified_savings(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = await _base(hass, monkeypatch)
    plan = _plan_id(base)
    cost_id = next(k for k, v in base["entities"].items() if v["translation_key"] == "heat_cost_total")
    period = {"key": "2026-12", "cost": 54.38, "kwh": 172.7, "price_paid": 0.315,
              "days": 12, "days_saved": 0, "normal_cost": None, "saved": None}
    base["states"][cost_id]["attributes"]["tariff"]["periods"]["month"] = period
    saved_id = next(k for k, v in base["entities"].items() if v["translation_key"] == "savings")
    base["states"][saved_id]["attributes"]["periods"] = {}      # no comparison in kWh either (#1849)
    attrs = base["states"][plan]["attributes"]
    attrs["house"]["saving_cost"] = -0.10
    attrs.update(actions=[], next=None)
    stale = _copy(base)
    stale["states"][plan]["attributes"]["ts"] -= 86400
    bare = _copy(base)
    bare["states"][saved_id]["attributes"]["controllers"] = {}
    out = card._node({"fresh": {**base, "lang": "en"}, "bare": {**bare, "lang": "en"}, "stale": {**stale, "lang": "en", "clock": attrs["ts"]}})
    none = card._text(out["cases"]["bare"]["html"]["savings"])
    assert none.index("€54.38") < none.index("Savings not established yet") and "No comparable days available." in none
    fresh = card._text(out["cases"]["fresh"]["html"]["savings"])
    assert fresh.index("€54.38") < fresh.rindex("All functions together") < fresh.index("Keep the current heating schedule")
    assert "12 days with price data" in fresh and "No comparable days available." not in fresh   # #1885: the functions have figures
    assert "Estimated to cost €0.10 more." in fresh and "€-0.10" not in fresh
    assert "Water Temperature Comfort Trim" in fresh and "damped_lwt_comfort_trim" not in fresh
    expired = card._text(out["cases"]["stale"]["html"]["savings"])
    assert "€54.38" in expired and "A current plan is needed" in expired and "€0.10 more" not in expired
