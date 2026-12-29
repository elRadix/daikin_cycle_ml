"""The Planner keeps reports, projections and authority separate in all its views."""
from __future__ import annotations

import json
import subprocess
from copy import deepcopy
from typing import Any

import pytest

from tests import test_652_planner_card as card
from tests.test_672_planner_card import _base, _plan_id
from tests.test_native_cards_responsive import _playwright


def _entity(base: dict[str, Any], key: str) -> str:
    return next(eid for eid, row in base["entities"].items() if row["translation_key"] == key)


async def test_plan_proposal_is_not_the_existing_schedule(hass, monkeypatch) -> None:
    base = await _base(hass, monkeypatch)
    plan = _plan_id(base)
    timestamp = base["states"][plan]["attributes"]["ts"]
    scheduled = deepcopy(base)
    native = next(
        action for action in scheduled["states"][plan]["attributes"]["actions"] if action["kind"] == "dhw_reheat"
    )
    native["moved"] = False
    learned = deepcopy(scheduled)
    tank_state = scheduled["states"][_entity(scheduled, "dhw_usage")]
    # The base fixture has an unknown DHW usage counter. A confirmed fresh
    # schedule fixture must have an available sensor, even with zero draws.
    tank_state["state"] = "0"
    tank = tank_state["attributes"]
    tank["comfort_plan"] = {
        "mode": "advice", "estimated": True, "status": "enough", "as_of": timestamp,
        "tank_sample_ts": timestamp, "tank_c": 48,
        "scheduled_reheat": {"as_of": timestamp, "start_ts": native["start"], "target_c": 50},
    }
    unknown = deepcopy(scheduled)
    unknown["states"][_entity(unknown, "dhw_usage")]["state"] = "unknown"
    restored = deepcopy(scheduled)
    restored["states"][_entity(restored, "dhw_usage")]["attributes"]["restored"] = True
    cases = card._node({
        "learned": {**learned, "lang": "en"},
        "unknown": {**unknown, "lang": "en"},
        "restored": {**restored, "lang": "en"},
        **{lang: {**scheduled, "lang": lang} for lang in card.LANGS},
        "forecast": {**base, "lang": "en"},
        "stale": {**base, "lang": "en", "clock": timestamp + 7200},
    })["cases"]
    for lang in card.LANGS:
        html = cases[lang]["html"]["plan"]
        assert 'data-plan-kind="scheduled"' in html
        assert 'data-plan-kind="proposal"' in html
        assert 'class="tl"' in html and "data-plan-hour" in html and "data-plan-basis" in html
    for key in ("unknown", "restored"):
        html = cases[key]["html"]["plan"]
        assert 'data-plan-kind="scheduled"' not in html
        assert 'data-plan-kind="forecast"' in html
    html = cases["forecast"]["html"]["plan"]
    assert 'data-plan-kind="scheduled"' not in html
    assert "Proposed · not scheduled" in html
    learned_plan = cases["learned"]["html"]["plan"]
    assert 'data-plan-kind="scheduled"' not in learned_plan
    assert 'data-plan-kind="forecast"' in learned_plan and "Forecast or estimate" in learned_plan
    assert '<div class="hk">Forecast or estimate' in cases["learned"]["html"]["today"]
    stale = cases["stale"]["html"]["plan"]
    assert "Plan needs an update" in stale and "data-plan-hour" not in stale
    assert "Proposed · not scheduled" not in stale


async def test_log_labels_actor_and_report_without_claiming_confirmation(hass, monkeypatch) -> None:
    base = await _base(hass, monkeypatch)
    timestamp = base["states"][_plan_id(base)]["attributes"]["ts"]
    control = _entity(base, "control")
    base["states"][control].update(state="manual", attributes={"advice_log": [
        {"ts": timestamp, "action": "Trim flow", "automation": "automation.raw_test",
         "blueprint": "damped_lwt_comfort_trim", "status": "followed", "outcome": {"right": True}},
        {"ts": timestamp - 1, "action": "Heat tank earlier", "automation": "automation.secret_name",
         "blueprint": "smart_hot_water", "status": "approved"},
    ]})
    cases = card._node({lang: {**base, "lang": lang} for lang in card.LANGS})["cases"]
    for lang in card.LANGS:
        html = cases[lang]["html"]["advice"]
        assert "data-log-actor" in html and html.count("data-log-verification") == 2
        assert not any(raw in html for raw in ("automation.raw_test", "automation.secret_name", ">damped_lwt_comfort_trim<"))
    html = card._text(cases["en"]["html"]["advice"])
    assert "Water Temperature Comfort Trim" in html and "Smart Hot Water" in html
    assert "Reported by automation" in html and "Approved · not confirmed" in html


_BROWSER = r"""
const {chromium} = require("playwright"), fs = require("node:fs");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({viewport:{width:360,height:850}});
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  await p.clock.setFixedTime(new Date(D.clock * 1000));
  await p.setContent("<html><body></body></html>");
  for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
  const result = await p.evaluate(async (D) => {
    const el = document.createElement("daikin-planner-card"); el.setConfig({ default_tab: "plan" });
    document.body.append(el);
    const hass = {...D.base, language:"en", callWS:() => { throw Error("Must stay read-only"); }};
    el.hass = hass;
    const q = s => el.shadowRoot.querySelector(s);
    const picker = q("[data-plan-hour]");
    picker.value = "13"; picker.dispatchEvent(new Event("change",{bubbles:true}));
    const hour = q(".hour")?.textContent.includes("13:00\u201314:00");
    q('[data-tab="savings"]').click();
    const priced = !!q('[data-savings="measured"]');
    q('[data-sp="year"]').click();
    const missing = !q('[data-savings="measured"]') && q('[data-sp="year"]').getAttribute("aria-pressed") === "true"
      && q('#root').textContent.includes("No measured cost yet");
    q('[data-sp="week"]').click();
    const zero = q('[data-savings="measured"]')?.textContent.includes("€0.00");
    return {hour, priced, missing, zero, fits:document.documentElement.scrollWidth <= innerWidth+1};
  }, D);
  await b.close(); process.stdout.write(JSON.stringify({...result,errors}));
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_live_tab_markup_supports_hour_and_unknown_cost_selection(hass, monkeypatch) -> None:
    base = await _base(hass, monkeypatch)
    cost = _entity(base, "heat_cost_total")
    periods = base["states"][cost]["attributes"]["tariff"]["periods"]
    periods["year"] = {"cost": 0.0, "days": 0}
    periods["week"] = {"cost": 0.0, "days": 1, "kwh": 0.0}
    result = subprocess.run(
        ["node", "-e", _BROWSER],
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base, "clock": card._clock(base)}),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"hour": True, "priced": True, "missing": True, "zero": True, "fits": True, "errors": []}

_MEASURED_COVERAGE_BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch({args:["--no-sandbox"]});
  const p = await b.newPage({viewport:{width:360,height:850}});
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  await p.clock.setFixedTime(new Date(D.clock * 1000));
  await p.setContent("<html><body></body></html>");
  for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
  await p.evaluate((D) => {
    const assert = (ok, caseName) => { if (!ok) throw Error(caseName); };
    const period = (cost, days = 1) => ({cost, days, kwh:23});
    const partial = {...period(9.20), days_partial:1};
    function mount(state, tariff, {keepLedger = false, unit, currency = "EUR", sourceCurrency = "EUR"} = {}) {
      const base = structuredClone(D.base);
      const measured = base.states[D.cost];
      measured.state = state;
      measured.attributes.tariff = {...tariff, currency:sourceCurrency, currency_status:"confirmed"};
      if (unit) measured.attributes.unit_of_measurement = unit;
      for (const [id, row] of Object.entries(base.entities)) {
        if ((!keepLedger && row.translation_key === "savings") || row.translation_key === "solar") delete base.states[id];
      }
      const el = document.createElement("daikin-planner-card"); el.setConfig({language:"en"});
      document.body.replaceChildren(el);
      el.hass = {...base, config:{...base.config, currency}, language:"en"};
      const q = sel => el.shadowRoot.querySelector(sel);
      q('.dp-more[data-tab="plan"]').click();                         // #1828: the costs are with the details of Today
      const today = q("[data-cost]")?.cloneNode(true);
      const bars = q(".cb");
      const button = q('[data-tab="savings"]');
      if (button) button.click();
      return {el, q, today, bars, button, select:key=>q('[data-sp="' + key + '"]').click(),
        measured:()=>q('[data-savings="measured"]')?.textContent || ""};
    }
    const blockedDay = {day:"2026-12-20", reason:"no_data"};
    const a = mount("unknown", {yesterday:blockedDay, periods:{week:partial, month:partial, year:partial}});
    assert(a.today?.textContent.includes("€9.20") && a.today.textContent.includes("partial cost coverage")
      && !a.bars && !a.today.textContent.includes("per kWh"), "independent Today month");
    assert(a.button && a.measured().includes("Measured · Month") && a.measured().includes("€9.20")
      && a.q("#root").textContent.includes("partial cost coverage"), "period not lifetime");
    a.select("year");
    assert(a.measured().includes("Measured · Year") && a.measured().includes("€9.20"), "valid year");
    const mixed = mount("unknown", {periods:{month:{...partial,days_unpriced_currency:2}}});
    assert(mixed.today?.textContent.includes("€9.20") && mixed.today.textContent.includes("2 days excluded"),
      "mixed denomination subset is labelled on Today");
    assert(mixed.q("#root").textContent.includes("2 days excluded"), "Savings explains excluded days");
    const noProof = mount("unknown", {periods:{month:{cost:null,days:0,days_unpriced_currency:3}}});
    assert(noProof.today?.textContent.includes("3 days excluded") && !noProof.today.textContent.includes("€0.00"),
      "all unsupported days are explained, not zero");
    assert(noProof.button && noProof.q("#root").textContent.includes("3 days excluded"), "Savings shows reason without amount");

    const b = mount("42.00", {yesterday:null, periods:{month:partial}});
    assert(b.today?.textContent.includes("€9.20") && !b.today.textContent.includes("€42.00") && !b.bars,
      "numeric lifetime is not the month or day");
    const c = mount("unknown", {periods:{week:period(0), month:period(0,0), year:period(-4.5)}});
    assert(!c.today && c.button && c.measured().includes("Measured · Week") && c.measured().includes("€0.00"),
      "valid week zero enables Savings even without Today month or a savings ledger");
    c.select("year");
    assert(c.measured().includes("Measured · Year") && c.measured().includes("-€4.50"), "negative year");
    c.select("month");
    assert(c.measured() === "" && c.q("#root").textContent.includes("No measured cost yet"),
      "zero days is unavailable, not zero currency");

    const d = mount("unavailable", {yesterday:{day:"2026-12-20", cost:9.2}, periods:{month:partial}},
      {keepLedger:true});
    assert(!d.today && !d.measured(), "unavailable entity does not present stale amounts");
    const e = mount("unknown", {yesterday:blockedDay, periods:{}}, {keepLedger:true});
    assert(!e.today && !e.measured(), "all costs unavailable");
    const f = mount("unknown", {periods:{month:partial}}, {unit:"EUR", currency:"GBP", keepLedger:true});
    assert(!f.today && !f.measured(), "mismatched explicit currency must not be relabeled");
    const g = mount("unknown", {periods:{month:partial}}, {unit:"GBP", currency:"GBP", sourceCurrency:"GBP"});
    assert(g.today?.textContent.includes("£9.20") && g.measured().includes("£9.20"), "matching source returns");
    const unmatchedFallback = mount("unknown", {periods:{month:partial}}, {unit:"GBP", currency:null, keepLedger:true});
    assert(!unmatchedFallback.today && !unmatchedFallback.measured(), "display fallback must not invent EUR provenance");
    // A real dashboard stays mounted as the currency changes. A redraw from a
    // later state event must not give the old amounts the new currency symbol.
    const live = mount("unknown", {periods:{month:partial}}, {unit:"EUR", keepLedger:true});
    const old = live.el.hass;
    live.el.hass = {...old, config:{...old.config, currency:"GBP"}};
    const initialCosts = live.measured();
    assert(!initialCosts.includes("£9.20"), "config change must not relabel old costs");
    const updatedState = (unit, lastUpdated, tariff) => {
      const current = live.el.hass;
      const entity = current.states[D.cost];
      live.el.hass = {...current, states:{...current.states, [D.cost]:{...entity, last_updated:lastUpdated,
        attributes:{...entity.attributes, unit_of_measurement:unit, tariff:tariff || entity.attributes.tariff}}}};
    };
    updatedState("EUR", "2026-12-22T01:00:00+00:00");
    assert(!live.measured(), "a normal state redraw hides stale EUR meter periods");
    updatedState("GBP", "2026-12-22T01:00:01+00:00");
    assert(!live.measured(), "reload changing only entity unit cannot re-denominate older EUR costs");
    updatedState("GBP", "2026-12-22T01:00:02+00:00", {
      currency:"GBP", currency_status:"confirmed", periods:{month:{...partial, cost:8.10}}});
    assert(live.measured().includes("£8.10"), "new separately denominated measured source restores costs");

  }, D);
  assert.deepEqual(errors, []);
  await b.close();
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_measured_cost_uses_independent_period_coverage(hass, monkeypatch) -> None:
    base = await _base(hass, monkeypatch)
    result = subprocess.run(
        ["node", "-e", _MEASURED_COVERAGE_BROWSER],
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base,
                          "clock": card._clock(base), "cost": _entity(base, "heat_cost_total")}),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
