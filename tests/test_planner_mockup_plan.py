"""Render the production Planner with Home Assistant forecast messages."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from homeassistant.core import HomeAssistant
from tests import test_652_planner_card as card
from tests.test_652_plan_builder import PRICE, _wire, _with_history
from tests.test_native_cards_responsive import _playwright


async def test_separate_plan_outlook_uses_published_inputs_and_civil_day(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    zone = ZoneInfo("Europe/Brussels")
    await hass.config.async_set_time_zone(zone.key)
    today = datetime(2026, 10, 24, 12, tzinfo=zone)
    now = today.timestamp()
    coordinator = await _with_history(hass)
    await _wire(hass, coordinator, now, monkeypatch)
    from homeassistant.components.energy import websocket_api

    next_hours = dp.day_hours(today.date() + timedelta(days=1), zone)
    def iso(x: float) -> str:
        return datetime.fromtimestamp(x, timezone.utc).isoformat()

    source = hass.states.get(PRICE)
    assert source is not None
    raw = dict(source.attributes)
    raw["raw_tomorrow"] = [{"start": iso(next_hours[1]), "value": -0.07}]
    hass.states.async_set(PRICE, "0.24", raw)
    coordinator.options = {**coordinator.options, "weather_entity": "weather.example"}

    async def platforms(_: HomeAssistant) -> dict[str, Any]:
        async def sample(_hass: HomeAssistant, _entry: str) -> dict[str, Any]:
            return {"wh_hours": {iso(next_hours[12]): 1800.0, iso(next_hours[12] + 1800): 200.0}}
        return {"forecast_solar": sample}

    monkeypatch.setattr(websocket_api, "async_get_energy_platforms", platforms)
    result = await pb.async_refresh(hass, coordinator, now=now)
    forecast = result["outlook"]
    assert forecast["day"] == "2026-10-25"
    assert result["end"] == forecast["start"] and forecast["end"] - forecast["start"] == 25 * 3600
    assert len(forecast["price"]) == 25
    assert [r["v"] for r in forecast["price"][:3]] == [None, -0.07, None]
    assert [r["kw"] for r in forecast["solar"] if r["kw"] is not None] == [2.0]
    assert "actions" not in forecast
    from custom_components.daikin_cycle_ml.sensor import DaikinCycleMLLargeSensor
    assert "outlook" in DaikinCycleMLLargeSensor._unrecorded_attributes
    assert result["weather_entity"] == "weather.example"


_BROWSER = r"""
const assert = require("node:assert/strict"); const fs = require("node:fs");
const { chromium } = require("playwright");
const d = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch({args:["--no-sandbox"]});
  try {
    const p = await b.newPage({ viewport: { width: 360, height: 900 } });
    const internal = [];
    p.on("pageerror", error => internal.push(error.message));
    await p.clock.install({time: new Date(d.now * 1000)});
    await p.setContent("<html><body style='margin:0;font:15px Arial'></body></html>");
    for (const f of d.files) await p.addScriptTag({path:f});
    await p.evaluate(({base, pid, now}) => {
      const t = base.states[pid].attributes;
      t.estimates = {heat_kwh:21.3, cop:3.75, heating_cost:0, dhw_kwh:null};
      t.weather_entity = "weather.test_one";
      t.t_out = t.price.map((r,i) => ({ts:r.ts,v:i===2?5:null,src:i===2?"measured":null}));
      const examplePv = {9:0.2,10:0.6,11:1.6,12:2.6,13:3.2,14:2.6,15:1.2,16:0.4};
      for (const [i,row] of t.outlook.price.entries()) row.v = 0.18 + (i % 7) * 0.025;
      for (const [i,row] of t.outlook.solar.entries()) row.kw = examplePv[i] ?? 0;
      const ctl = Object.keys(base.entities).find(e => base.entities[e].translation_key === "control");
      base.states[ctl].state = "manual";
      base.states[ctl].attributes.advice_log = [
        {ts:now,slot_ts:t.start+14.5*3600,expires_ts:now+3600,ask:true,status:"open",action:"Comfortbijsturing"},
        {ts:now,slot_ts:t.start+16.5*3600,expires_ts:now-1,ask:true,status:"open",action:"Oud verzoek"},
      ];
      const all = {};
      for (const name of ["test_one", "test_two"]) {
        base.states["weather." + name] = {state:"rainy", last_updated:name, attributes:{
          friendly_name:name === "test_one" ? "Selected forecast" : "Replacement forecast",
          temperature_unit:"°C", supported_features:3
        }};
      }
      window.calls = [];
      window.staleEvent = null;
      const iso = (ts) => new Date(ts * 1000).toISOString();
      const provide = (cb, cmd) => {
        window.calls.push(cmd);
        if (cmd.forecast_type === "hourly") {
          if (cmd.entity_id === "weather.test_two") {
            if (window.transientTwo) throw new Error("temporary provider failure");
            throw {code:"forecast_not_supported"};
          }
          if (window.calls.filter(q => q.entity_id === cmd.entity_id && q.forecast_type === "hourly").length === 1) {
            throw new Error("temporary provider failure");
          }
        }
        if (cmd.entity_id === "weather.test_one") {
          cb({type:cmd.forecast_type, forecast:cmd.forecast_type === "daily" ?
            [{datetime:iso(t.start),temperature:9.7,templow:7.9,condition:"rainy",precipitation_probability:100},
             {datetime:iso(t.end),temperature:10.9,templow:8.2,condition:"rainy",precipitation_probability:24}] :
            [{datetime:iso(t.start + 20*3600),temperature:8.4,condition:"cloudy",precipitation_probability:6},
             ...Array.from({length:24}, (_,i) => ({
               datetime:iso(t.end + i*3600),temperature:i===13 ? 10.5 : 8.2 + Math.max(0, 3.1 - Math.abs(14-i)*0.4),
               condition:i===13?"sunny":"cloudy",precipitation_probability:i===13?0:4,
             }))]});
          if (cmd.forecast_type === "daily") window.staleEvent = cb;
        }
        let current = all[cmd.entity_id] ?? 0;
        all[cmd.entity_id] = current + 1;
        return () => { window.calls.push({type:"unsubscribe", entity_id:cmd.entity_id}); };
      };
      const el = document.createElement("daikin-planner-card"); el.setConfig({default_tab:"plan"}); document.body.append(el);
      el.hass = {...base, language:"nl", user:{id:"tour-test"}, connection:{subscribeMessage: async (cb, cmd) => provide(cb,cmd)},
        callWS:async(cmd) => { window.calls.push(cmd); return {value:true}; }};
    }, d);
    const el = p.locator("daikin-planner-card");
    await el.locator(".plan-daily").getByText("7,9–9,7 °C", {exact:false}).waitFor();
    assert.equal(await el.locator(".plan-daily").getByText("24%", {exact:false}).count(), 1);
    assert.ok(await el.locator(".plan-plot").getByText("Geen uurdata").count());
    await el.locator("[role=tab][data-tab=today]").click();
    await el.locator("[role=tab][data-tab=plan]").click();
    await p.clock.runFor(1500);
    const subscribed = await p.evaluate(() => window.calls.filter(c => c.type === "weather/subscribe_forecast").map(c => c.forecast_type));
    assert.deepEqual(subscribed, ["daily", "hourly", "hourly"]);
    assert.match(await el.locator(".plan-estimates").innerText(),/3,75[\s\S]*0,00[\s\S]*21,3 kWh[\s\S]*—/);
    assert.ok(await el.locator(".plan-table button").count() > 0);
    assert.match(await el.locator(".plan-table tr").filter({hasText:"Comfortbijsturing"}).textContent(), /14:30.*Toestemming nodig/);
    assert.equal(await el.locator(".plan-table tr").filter({hasText:"Oud verzoek"}).count(), 0);
    await el.locator(".plan-table button").first().click();
    assert.equal(await el.locator(".plan-table tr.selected").count(), 1);
    await el.locator("[data-h='2']").first().dispatchEvent("click");
    assert.match(await el.locator(".plan-hour").textContent(), /5,0 °C · Gemeten/);
    assert.doesNotMatch(await el.locator(".plan-hour").textContent(), /Verwacht/);
    await el.locator("[data-h='20']").first().dispatchEvent("click");
    assert.match(await el.locator(".plan-hour").textContent(), /8,4 °C · Verwacht.*Verwacht: Bewolkt.*Regenkans 6%/);
    if (process.env.PLAN_MOCKUP_SCREENSHOTS) await el.screenshot({path:process.env.PLAN_MOCKUP_SCREENSHOTS + "/01-plan-today.png"});
    await el.locator("[data-plan-day='rolling']").click();
    assert.equal(await el.locator("[data-plan-day='rolling']").getAttribute("aria-pressed"), "true");
    assert.equal(await el.locator(".plan-estimates").count(), 1);
    assert.ok(await el.locator(".plan-plot").count());
    await el.locator("[data-plan-day='tomorrow']").click();
    assert.equal(await el.locator(".plan-estimates").count(), 0);
    assert.equal(await el.locator(".plan-table button").count(), 0);
    assert.ok(await el.locator(".plan-plot rect.plan-rate").count() > 0);
    assert.ok(await el.locator(".plan-plot line.plan-pv").count() > 0);
    await el.locator("[data-h='13']").dispatchEvent("click");
    assert.match(await el.locator(".plan-hour").textContent(), /10,5 °C.*Zonnig.*0%/);
    if (process.env.PLAN_MOCKUP_SCREENSHOTS) await el.screenshot({path:process.env.PLAN_MOCKUP_SCREENSHOTS + "/02-plan-tomorrow.png"});
    await p.evaluate((pid) => {
      const el = document.querySelector("daikin-planner-card"), before = el.hass;
      const old = before.states[pid];
      el.hass = {...before, states:{...before.states,[pid]:{...old,last_updated:"next-id",attributes:{...old.attributes,weather_entity:"weather.test_two"}}}};
      const prior = window.staleEvent;
      prior({type:"daily",forecast:[{datetime:new Date(old.attributes.start * 1000).toISOString(),temperature:100}]});
    },d.pid);
    await el.getByText("Replacement forecast", {exact:false}).waitFor();
    assert.equal(await el.getByText("Selected forecast", {exact:false}).count(), 0);
    assert.equal(await el.getByText("100 °C", {exact:false}).count(), 0);
    const inspect = await p.evaluate(() => ({
      calls:window.calls, fit:document.documentElement.scrollWidth <= innerWidth+1,
    }));
    assert.ok(inspect.fit);
    assert.equal(inspect.calls.filter((q) => q.type === "unsubscribe" && q.entity_id === "weather.test_one").length, 2);
    assert.ok(!inspect.calls.some((q) => q.type === "call_service"));
    await p.evaluate((pid) => {
      const el = document.querySelector("daikin-planner-card"), state = {...el.hass.states};
      window.retryPlan = state[pid];
      delete state[pid];
      el.hass = {...el.hass,states:state};
    },d.pid);
    assert.equal(await el.locator(".plan-page").count(), 0);
    await p.clock.runFor(60000);
    assert.equal(await p.evaluate(() => window.calls.filter(c => c.entity_id === "weather.test_two" && c.forecast_type === "hourly").length), 1);
    await p.evaluate((pid) => {
      const el = document.querySelector("daikin-planner-card");
      window.transientTwo = true;
      el.hass = {...el.hass, connection:{...el.hass.connection},
        states:{...el.hass.states, [pid]:window.retryPlan}};
    },d.pid);
    await el.getByText("Replacement forecast", {exact:false}).waitFor();
    await p.waitForFunction(() => window.calls.filter(c => c.entity_id === "weather.test_two" && c.forecast_type === "hourly").length === 2);
    await el.locator("[role=tab][data-tab=settings]").click();
    await p.clock.runFor(25000);
    assert.equal(await p.evaluate(() => window.calls.filter(c => c.entity_id === "weather.test_two" && c.forecast_type === "hourly").length), 2);
    assert.deepEqual(internal, []);
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node") or not _playwright(), reason="Playwright unavailable")
async def test_mounted_planner_weather_and_selection(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = await card._states(hass, monkeypatch)
    pid = next(eid for eid, value in base["entities"].items() if value["translation_key"] == "plan")
    result = subprocess.run(
        ["node", "-e", _BROWSER],
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES],
                          "base": base, "pid": pid, "now": card._clock(base)}),
        capture_output=True, text=True, timeout=40, check=False,
    )
    assert result.returncode == 0, result.stderr
