"""Mounted regression for the Planner summary, cost and activity views."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tests import test_652_planner_card as card
from tests.test_672_planner_card import _base, _plan_id
from tests.test_native_cards_responsive import _playwright


def _entity(base: dict[str, Any], key: str) -> str:
    return next(eid for eid, row in base["entities"].items() if row["translation_key"] == key)


_BROWSER = r"""
const assert = require("node:assert/strict"), fs = require("node:fs");
const { chromium } = require("playwright");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  for (const width of [390, 1050]) {
    const p = await b.newPage({viewport:{width,height:900}});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.clock.setFixedTime(new Date(D.clock * 1000));
    await p.setContent("<html><head><style>body{margin:0;padding:8px;font:14px Arial,sans-serif;"
      + "background:#eef2f6;--primary-text-color:#152637;--secondary-text-color:#455a6e;"
      + "--card-background-color:#fff;--divider-color:#dae5ed;--primary-color:#0874a8;"
      + "--secondary-background-color:#f1f7fc}</style></head><body></body></html>");
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {" +
      "connectedCallback(){ this.style.display='block';this.style.background='#fff';this.style.borderRadius='14px'; } });"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    const result = await p.evaluate(async (D) => {
      const C = D.cycle, L = D.control;
      const clean = structuredClone(D.base);
      const el = document.createElement("daikin-planner-card"); el.setConfig({language:"nl"});
      document.body.append(el);
      const writes = [];
      const connection = {subscribeMessage: async (cb, msg) => {
        if (msg.type !== "weather/subscribe_forecast") throw Error("Unexpected subscription: "+msg.type);
        cb({type:msg.forecast_type, forecast:msg.forecast_type === "daily" ? [D.weather] : []});
        return () => {};
      }};
      const hass = {...clean, connection, language:"nl", callWS:async (msg) => {
        if (msg.type === "frontend/get_user_data") return {value:true};
        writes.push(msg);
        return {};
      }, callService: (...args)=>writes.push(args)};
      el.hass = hass;
      await new Promise(resolve=>setTimeout(resolve,30));
      const q = s => el.shadowRoot.querySelector(s);
      const fitsFirst = document.documentElement.scrollWidth <= innerWidth+1;
      const panel = s => q(`[data-tab="${s}"]`).click();
      const fits = () => document.documentElement.scrollWidth <= innerWidth+1;
      const result = {fitsFirst, live: q(".body").textContent.includes("Verwarming is aan"),
        measuredRoom: q(".body").textContent.includes("20,7"), measuredOutdoor: q(".body").textContent.includes("8,5"),
        forecast: (panel("today"), q('.dp-more[data-tab="plan"]').click(), q(".body")).textContent.includes("7,9–9,7 °C")
          && fits() && q(".body").textContent.includes("100% kans op regen"),
        ask: q(".today-summary").textContent.includes("Toestemming nodig"),
      };
      panel("today");
      const changed = structuredClone(clean);
      changed.states[C].attributes.automation.defrost = true;
      changed.states[C].last_updated = new Date(D.clock*1000 + 500).toISOString();
      el.hass = {...hass, states:changed.states};
      result.defrost = q(".body").textContent.includes("ntdooi");
      const stale = structuredClone(changed);
      stale.states[C].last_updated = new Date((D.clock-301)*1000).toISOString();
      stale.states[C].last_reported = stale.states[C].last_updated;
      el.hass = {...hass, states:stale.states};
      result.stale = q(".body").textContent.includes("Geen verse metingen")
        && !q(".body").textContent.includes("ntdooi") && !q(".body").textContent.includes("8,5");
      const outdated = structuredClone(clean);
      outdated.states[C].attributes.entity_map.binary_sensor.source_stale = "binary_sensor.summary_source_test";
      outdated.states["binary_sensor.summary_source_test"] = {state:"on"};
      el.hass = {...hass, states:outdated.states};
      result.staleSource = q(".body").textContent.includes("Geen verse metingen");
      el.hass = hass;
      panel("savings");
      result.fitsSavings = fits();
      result.realZeroMissing = (() => {
        q('[data-sp="week"]').click();
        const measured = q('[data-savings="measured"]').textContent;
        q('[data-sp="year"]').click();
        return /€\s*0,00/.test(measured) && !q('[data-savings="measured"]')
          && q('[data-sp="year"]').getAttribute("aria-pressed") === "true";
      })();
      q('[data-sp="month"]').click();
      result.noPaidAsSaving = q(".savings-headline") &&
        !q(".savings-headline").textContent.includes("Geschatte winst") &&
        !!q(".savings-comparison");
      panel("advice");
      result.fitsLog = fits();
      result.pager = !!q("[data-advice-page]:not([disabled])");
      const filter = q("[data-advice-status]");
      filter.value = "ask"; filter.dispatchEvent(new Event("change",{bubbles:true}));
      result.filtered = el.shadowRoot.querySelectorAll(".summary-log-row").length === 1
        && q("details.dp-lg:has(.summary-log-row)").textContent.includes("Toestemming nodig");
      q("[data-advice-details]").open = true;
      const upd = structuredClone(clean); upd.states[L].last_updated = new Date(D.clock*1000 + 900).toISOString();
      el.hass={...hass,states:upd.states};
      result.retained = q("[data-advice-status]").value === "ask" && q("[data-advice-details]").open;
      q("[data-log-hour]").click();
      result.planLink = el._ui.tab === "plan" && el._ui.planDay === "today" && Number.isInteger(el._ui.hour);
      return {...result, writes};
    }, D);
    assert.deepEqual(errors, []);
    assert.deepEqual(result.writes, []);
    for (const [k,v] of Object.entries(result)) if (k !== "writes") assert.ok(v, width + ":" + k);
    if (D.shots) {
      for (const [tab,f] of [["today","Vandaag"],["savings","Besparing"],["advice","Logboek"]]) {
        await p.locator(`daikin-planner-card [data-tab="${tab}"]`).first().click();
        await p.locator("daikin-planner-card").screenshot({path:D.shots+"/"+width+"-"+f+".png"});
      }
    }
    await p.close();
  }
  await b.close();
})().catch(err=> { console.error(err); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_planner_summary_mockup_is_data_backed_and_read_only(hass, monkeypatch) -> None:
    base = await _base(hass, monkeypatch)
    plan = base["states"][_plan_id(base)]["attributes"]
    clock = plan["ts"]
    plan["weather_entity"] = "weather.fixture_summary"
    base["states"]["weather.fixture_summary"] = {
        "state": "rainy", "attributes": {"friendly_name": "Open-Meteo (fixture)", "temperature_unit": "°C"},
    }
    weather = {"datetime": datetime.fromtimestamp(plan["start"], tz=timezone.utc).isoformat(),
               "temperature": 9.7, "templow": 7.9, "precipitation_probability": 100, "condition": "rainy"}
    cycle, control = (_entity(base, key) for key in ("cycle_state", "control"))
    stamp = datetime.fromtimestamp(clock, tz=timezone.utc).isoformat()
    base["states"][cycle].update(state="running", last_updated=stamp, last_reported=stamp)
    base["states"][cycle]["attributes"]["automation"] = {
        "running": True, "defrost": False, "mode": "heating", "room_c": 20.7,
        "room_setpoint_c": 21.0, "outdoor_c": 8.5,
    }
    mapped = base["states"][cycle]["attributes"].setdefault("entity_map", {}).setdefault("binary_sensor", {})
    mapped.update(source_stale="binary_sensor.summary_source_test",
                  defrost_active="binary_sensor.summary_defrost_test", dhw_active="binary_sensor.summary_dhw_test")
    for sensor in mapped.values():
        if sensor.startswith("binary_sensor.summary_"):
            base["states"][sensor] = {"state": "off"}
    base["states"][control].update(state="manual", last_updated=stamp)
    base["states"][control]["attributes"]["advice_log"] = [
        {"id": "test-ask", "ts": clock, "slot_ts": clock + 300, "expires_ts": clock + 600,
         "action": "Comfortbijsturing", "why": "Rustiger verwarmen", "status": "open", "ask": True},
        *({"ts": clock - offset, "action": f"Heat adjustment {offset}", "status": "approved"}
          for offset in range(1, 8)),
    ]
    periods = base["states"][_entity(base, "heat_cost_total")]["attributes"]["tariff"]["periods"]
    periods["week"] = {"cost": 0.0, "days": 1, "kwh": 0.0}
    periods["year"] = {"cost": 0.0, "days": 0}
    shots = os.environ.get("DCM_PLANNER_SUMMARY_SHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["node", "-e", _BROWSER],
        input=json.dumps({"files": [str(card.FRONT / filename) for filename in card.FILES],
                          "base": base, "clock": clock, "cycle": cycle, "control": control,
                          "weather": weather, "shots": shots}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr
