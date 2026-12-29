"""Mounted regression for the Planner's read-only profile setup and editor."""

from __future__ import annotations

import json
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, PLAN, SENSOR
from tests.test_1006_planner_control_parity import _control_home
from tests.test_native_cards_responsive import _playwright


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_planner_setup_and_friendly_profile():
    """The editor is reachable in Control and carries only advisory preferences."""
    fixture, _ = _control_home()
    fixture["states"][SENSOR]["attributes"]["automation"] = {
        "room_setpoint_c": 21,
        "room_setpoint_source": "controller",
    }
    fixture["states"][CONTROL]["attributes"]["native_control"].update(
        preferences={"imported": 1},
        settings_status="deferred",
        migration_phases={"smart_hot_water": "legacy"},
    )
    fixture["states"][CONTROL]["attributes"]["blueprints"]["automation.smart_water"]["enabled"] = True
    # The Control fixture alone has no hourly rows and would render the stale fallback.
    plan = fixture["states"][PLAN]["attributes"]
    fixture["config"] = {"currency": "EUR", "time_zone": "UTC"}
    start = 1797292800  # 15 December 2026, UTC
    plan.update(start=start, end=start+86400, now=start+28800, ts=start+28800)
    plan["house"] = {"target_c": 20.5, "band_k": [.5, 1]}
    plan["estimates"] = {"cop": 3.75, "heating_cost": 2.85, "heat_kwh": 44.5, "dhw_kwh": 4.2}
    hours = [plan["start"] + 3600*i for i in range(24)]
    plan["price"] = [dict(ts=ts, v=.24) for ts in hours]
    plan["solar"] = [dict(ts=ts, kw=max(0, 3-abs(i-12)*.6)) for i, ts in enumerate(hours)]
    plan["t_out"] = [dict(ts=ts, v=6, src="forecast") for ts in hours]
    plan["actions"] = [dict(kind="preheat", start=hours[10], end=hours[12]),
                       dict(kind="dhw_reheat", start=hours[13], end=hours[14], planned=hours[13], moved=False)]
    data = {
        "now": plan["now"],
        "files": [str(card.FRONT / name) for name in [*card.FILES, "dcm-native-commission.js"]],
        "fixture": fixture,
        "control": CONTROL,
        "sensor": SENSOR,
    }
    script = r"""
const {chromium} = require("playwright"), fs = require("fs"), assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch({args:["--no-sandbox"]});
  try {
    for (const width of [390,1040]) {
      const p = await b.newPage({viewport:{width,height:850}});
      p.setDefaultTimeout(5000);
      const errors = [];
      p.on("pageerror", e => errors.push(e.message));
      await p.setContent("<style>body{margin:0;font:14px Arial,sans-serif}</style>");
      for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
      // Keep Dutch interaction assertions. Capture only the English examples below.
      await p.evaluate(D => {
        const el = document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control"});
        window.calls = [];
        const fields = {
          follow_room_setpoint:{group:"boolean", choices:[]},
          target_temp:{group:"number",choices:[],grid:[15,26,.5],unit:"°C"},
          deadband:{group:"number",choices:[],grid:[.1,1.5,.1],unit:"K"},
          min_offset:{group:"number",choices:[],grid:[-10,0,1],unit:"K"},
          max_lwt:{group:"number",choices:[],grid:[25,65,1],unit:"°C"},
        };
        el.hass = {...D.fixture, language:"nl", user:{id:"local",is_admin:true}, callWS:async m => {
          window.calls.push(m);
          if (window.feature && m.action) {
            if (m.action === "function_status")
              return {ticket:"b".repeat(32),service:"number.set_value",returning:false,feature:m.feature,expires:Date.now()/1000+30,
                      payload:{entity_id:"number.heating_offset",value:2}};
            if (m.action.startsWith("function_")) return {decision_recorded:true};
            if (m.action === "save_profile") window.mode = m.mode;
            if (m.action === "authorize_function" || m.action === "stop_function")
              window.enrolled = m.action === "authorize_function";
            const enrolled = !!window.enrolled, mode = window.mode || "advise";
            const quiet=window.feature==="quiet_hours";
            return {functionAct:1,revision:7,profiles:{[window.feature]:{
              fields:{}, values:{}, source:"native", scope:"current", eligibility:"verified_settings",
              mode, effective:enrolled ? mode : "advise", enrolled,
              function:{backend:quiet?"p1p2":"onecta",preferred_backend:"auto",preferred_operation:"auto",operation:quiet?"quiet_mode":"offset",route_options:quiet?[{backend:"p1p2",operation:"quiet_mode",reason:""}]:[{backend:"p1p2",operation:"offset",reason:"not_ready"},{backend:"onecta",operation:"offset",reason:""}],sample_age:8,report_budget:72,targets:[quiet?"select.quiet":"number.heating_offset"],sensors:[quiet?"sensor.quiet_feedback":"sensor.offset_feedback"],advise_days:15,need_days:14,ticket:"a".repeat(32),
                        state:!enrolled ? "awaiting_consent" : mode === "ask" ? "ask_pending" : "monitoring"}
            }}};
          }
          if (m.action === "read_profiles" || m.action === "save_profile") {
            return {revision:m.action === "save_profile" ? 5 : 4, profiles:{damped_lwt_comfort_trim:{
              fields, values:m.values || {follow_room_setpoint:!window.fresh,target_temp:21,deadband:.3,min_offset:-2,max_lwt:42},
              source:window.fresh ? "native" : "imported", scope:"bound", eligibility:"verified_settings", mode:m.mode || "advise",
              effective:m.mode || "advise"
            }},review:{}};
          }
          if (m.type === "frontend/get_user_data") return {value:true};
          return {};
        }};
      }, D);
      await p.locator(".pc-setup-title, [data-pc-native-status]").first().waitFor();
      await p.getByText("Wacht op veilige overdracht", {exact:true}).waitFor();
      const edit = p.locator('[data-pc-profile="damped_lwt_comfort_trim"]');
      await edit.click();
      const editor = p.locator("dcm-native-preferences");
      await editor.getByRole("heading", {name:"Comfortcorrectie",exact:true}).waitFor();
      assert(await editor.getByRole("button",{name:"Vragen",exact:true}).isDisabled());
      assert(await editor.getByRole("button",{name:"Automatisch",exact:true}).isDisabled());
      assert.equal(await editor.getByRole("button",{name:"Advies",exact:true}).getAttribute("aria-pressed"),"true");
      const band = editor.locator("[data-comfort-range]");
      assert.match(await band.innerText(), /20,7.*21,3/);
      const margin = editor.locator('[data-preference="deadband"]');
      await margin.fill(".4");
      const updateTarget = (value, source, tick) => p.evaluate(({sensor,value,source,tick}) => {
        const el = document.querySelector("daikin-planner-card"), hass = el.hass;
        const old = hass.states[sensor];
        el.hass = {...hass, states:{...hass.states, [sensor]:{...old,last_updated:tick,
          attributes:{...old.attributes, automation:{room_setpoint_c:value,room_setpoint_source:source}}}}};
      }, {sensor:D.sensor,value,source,tick});
      await updateTarget(18,"controller","2026-12-17T20:01:00Z");
      await editor.getByText("Huidig kamerdoel · 18,0 °C · van de Daikin-regelaar",{exact:true}).waitFor();
      assert.match(await band.innerText(), /17,6.*18,4/);
      assert.equal(Number(await margin.inputValue()), .4);
      await updateTarget(18,"fallback","2026-12-17T20:02:00Z");
      await band.waitFor({state:"hidden"});
      await updateTarget(21,"controller","2026-12-17T20:03:00Z");
      await margin.fill(".3");
      const point = editor.locator('[data-preference="target_temp"]');
      assert(!await point.isVisible());
      await editor.getByRole("button",{name:"Eigen doel"}).click();
      await point.fill("21.5");
      assert.match(await band.innerText(), /21,2.*21,8/);
      const max = editor.locator('[data-preference="max_lwt"]');
      assert(!await max.isVisible());
      await editor.getByText("Geavanceerd",{exact:true}).click();
      assert(await max.isVisible());
      assert.equal(await max.inputValue(),"42");
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
      assert(await p.evaluate(() => {
        const card = document.querySelector("daikin-planner-card");
        const editor = card.shadowRoot.querySelector("dcm-native-preferences"), below = editor.nextElementSibling;
        return editor.getBoundingClientRect().height > 0 && !below;       // #1828: nothing sits under the save bar
      }));
      await editor.getByRole("button",{name:"Instellingen opslaan"}).click();
      await editor.getByText("Instellingen opgeslagen",{exact:true}).waitFor();
      // Background field/planner status polls are read-only and can interleave
      // on slow CI hosts. Keep the exact action sequence for all other calls.
      const writes = await p.evaluate(() => window.calls.filter(c=>c.type === "daikin_cycle_ml/native_commission" && !["field_status","planner_status"].includes(c.action)));
      assert.deepEqual(writes.map(m=>m.action), ["read_profiles","save_profile"]);
      assert.equal(writes[1].feature,"damped_lwt_comfort_trim");
      assert.equal(writes[1].revision,4);
      assert.equal(writes[1].scope,"bound");
      assert.equal(writes[1].mode,"advise");
      assert.deepEqual(writes[1].values,{follow_room_setpoint:false,target_temp:21.5,deadband:.3,min_offset:-2,max_lwt:42});
      await editor.locator(".pf-back").click();
      assert.equal(await editor.count(),0);
      assert(await edit.isVisible());
      const handoff = p.locator("[data-pc-handoff]");
      const cases = [
        {phase:"removed", enabled:[], title:"Overdracht bevestigd"},
        {phase:"removed", enabled:[true], title:"Wacht op veilige overdracht"},
        {phase:"native", enabled:[false], title:"Overdracht bevestigd"},
        {phase:"native", enabled:[false,true], title:"Wacht op veilige overdracht"},
        {phase:"native", enabled:[false,false], title:"Wacht op veilige overdracht"},
        {phase:"native", enabled:[null], title:"Wacht op veilige overdracht"},
        {phase:"native", enabled:[false], deferred:true, title:"Wacht op veilige overdracht"},
        {phase:"unknown", enabled:[false], title:"Wacht op veilige overdracht"},
        {phase:"recovery", enabled:[], title:"Overdracht of herstel bezig"},
      ];
      for (const [i,c] of cases.entries()) {
        await p.evaluate(({c,control,i}) => {
          const el = document.querySelector("daikin-planner-card");
          const hass = el.hass;
          const old = hass.states[control];
          const bp = {blueprint:"smart_hot_water", kind:"existing"};
          const blueprints = Object.fromEntries(c.enabled.map((enabled,i) =>
            ["automation.smart_"+i, {...bp, enabled}]));
          const native_control = {...old.attributes.native_control, settings_status:c.deferred ? "deferred" : "ready",
            migration_phases:{smart_hot_water:c.phase}};
          el.hass = {...hass, states:{...hass.states, [control]:{...old,
            last_updated:"2026-12-17T21:00:0"+i+"Z", attributes:{...old.attributes, blueprints, native_control}}}};
        }, {c,control:D.control,i});
        await handoff.getByText(c.title,{exact:true}).waitFor();
        const text = await handoff.innerText();
        assert.equal(text.includes("Overdracht bevestigd"), c.title === "Overdracht bevestigd");
        assert(!text.includes("blijft aan het stuur"));
        if (!c.enabled.length) assert(!text.includes("Gekoppeld aan deze warmtepomp"));
      }
      // A new installation has no catalog, blueprint entity, editor or migration.
      await p.evaluate(({control}) => {
        const card = document.querySelector("daikin-planner-card"), hass = card.hass, old = hass.states[control];
        const native_control = {mode:"off",phase:"monitoring",settings_status:"ready",features:[],
          preferences:{imported:0,deferred:{}},migration_phases:{},planner_api:1,field_api:1};
        window.calls = [];
        window.fresh = true;
        native_control.native_trim = {advise_days:5,need_days:14,reasons:["advise_days","shadow_score"]};
        card.hass = {...hass,states:{...hass.states,[control]:{...old,state:"manual",
          last_updated:"2026-12-17T22:00:00Z",attributes:{native_control}}}};
      }, D);
      await p.locator("[data-pc-feature]").first().waitFor();
      await p.getByText(/Leert nog · 5 van 14 dagen/).waitFor();
      assert.equal(await p.locator("[data-pc-feature]").count(),9);
      assert.equal(await p.locator('[data-pc-disclosure="legacy"],[data-pc-blueprint],[data-pc-handoff]').count(),0);
      await edit.click();
      await editor.getByRole("heading", {name:"Comfortcorrectie",exact:true}).waitFor();
      const trimAsk = editor.getByRole("button",{name:"Vragen",exact:true});
      await trimAsk.click();
      assert.equal(await trimAsk.getAttribute("aria-pressed"),"true");
      assert(!await p.evaluate(() => calls.some(m => m.action === "select_ask")));
      await editor.getByRole("button",{name:"Automatisch",exact:true}).click();
      await editor.getByText(/14 dagen advies/).waitFor();
      assert.equal(await editor.getByRole("button",{name:"Automatisch",exact:true}).getAttribute("aria-pressed"),"true");
      await editor.getByRole("button",{name:"Instellingen opslaan"}).click();
      await editor.getByText("Instellingen opgeslagen",{exact:true}).waitFor();
      assert.equal(await p.evaluate(() => calls.find(m => m.action === "save_profile").mode),"act");
      assert(!await p.evaluate(() => calls.some(m => m.action === "select_act")));
      assert.equal(await p.evaluate(() => calls.some(m => m.type.startsWith("blueprint/") ||
        m.type === "daikin_cycle_ml/planner_automation")),false);
      await editor.locator(".pf-back").click();
      const names = await p.locator("[data-pc-profile]").evaluateAll(nodes=>nodes.map(b=>b.dataset.pcProfile));
      assert.equal(names.length,9);
      for (const feature of names.filter(n=>n!=="damped_lwt_comfort_trim")) {
        await p.evaluate(n=>{window.feature=n;window.calls=[];window.mode=window.enrolled=undefined;},feature);
        await p.locator('[data-pc-profile="'+feature+'"]').click();
        await editor.getByRole("button",{name:"Automatisch",exact:true}).click();
        await editor.getByRole("button",{name:"Instellingen opslaan"}).click();
        if (feature === "quiet_hours") {
          await editor.getByText("Doel · select.quiet",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Geselecteerde adapter · P1/P2 MQTT",{exact:true}).waitFor({state:"attached"});
          assert(!/Onecta/.test(await editor.innerText()));
        } else {
          await editor.getByText("Doel · number.heating_offset",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Voorkeursadapter · Automatisch",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Geselecteerde adapter · Onecta",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Bewerking · offset",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Mogelijke routes (geen toestemming)",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("P1/P2 MQTT · offset · not ready",{exact:true}).waitFor({state:"attached"});
          await editor.getByText("Onecta · offset · Klaar voor controle",{exact:true}).waitFor({state:"attached"});
        }
        await editor.getByText("Leeftijd toestelmeting bij vernieuwen · 8 s",{exact:true}).waitFor({state:"attached"});
        await editor.getByText("Gemeld schrijfbudget · 72",{exact:true}).waitFor({state:"attached"});
        await editor.getByRole("button",{name:"Automatische regeling toestaan"}).click();
        await editor.getByRole("button",{name:"Automatische regeling stoppen"}).click();
        await editor.getByRole("button",{name:"Instellingen opslaan"}).waitFor();
        const actions = await p.evaluate(()=>calls.filter(m=>m.action && !["field_status","planner_status"].includes(m.action)));
        assert.deepEqual(actions.map(m=>m.action), ["read_profiles","save_profile","authorize_function","stop_function"]);
        assert.equal(actions[1].mode,"act");
        assert.equal(actions[2].feature,feature);
        assert.equal(actions[2].ticket,"a".repeat(32));
        await editor.locator(".pf-back").click();
      }
      // Native Ask: same enrollment, each proposed change is shown with Approve and Decline.
      await p.evaluate(()=>{window.feature="solar_boost";window.calls=[];window.mode=window.enrolled=undefined;
        const el = document.querySelector("daikin-planner-card");
        el.hass = {...el.hass, states:{...el.hass.states, "number.heating_offset":{entity_id:"number.heating_offset",state:"0",
          attributes:{friendly_name:"Verwarming offset",unit_of_measurement:"°C"}}}};});
      await p.locator('[data-pc-profile="solar_boost"]').click();
      await editor.getByRole("button",{name:"Vragen",exact:true}).click();
      await editor.getByRole("button",{name:"Instellingen opslaan"}).click();
      await editor.getByRole("button",{name:"Automatische regeling toestaan"}).click();
      await editor.getByText("Een ingreep wacht op je antwoord",{exact:true}).waitFor();
      await editor.getByText("Voorgestelde ingreep",{exact:true}).waitFor();
      // Plain words first: device name and current -> new value. The service call stays under details.
      const proposal = editor.locator("[data-function-proposal]");
      assert.match(await proposal.innerText(), /Verwarming offset[\s\S]*Nu\s*0 °C\s*→\s*Nieuw\s*2 °C/);
      assert.equal(await proposal.locator("code").isVisible(), false);
      assert.match(await proposal.locator("code").textContent(), /number\.set_value .*"value":2/);
      await editor.getByText("Doel · Verwarming offset",{exact:true}).waitFor({state:"attached"});
      const choice = width === 390 ? "Weigeren" : "Goedkeuren";
      await editor.getByRole("button",{name:choice,exact:true}).press("Enter");
      await editor.getByText("Voorgestelde ingreep",{exact:true}).waitFor();
      const asked = await p.evaluate(()=>calls.filter(m=>m.action && !["field_status","planner_status"].includes(m.action)));
      assert.deepEqual(asked.map(m=>m.action), ["read_profiles","save_profile","authorize_function","function_status",
        width === 390 ? "function_decline" : "function_approve","read_profiles","function_status"]);
      assert.equal(asked[1].mode,"ask");
      assert.equal(asked[4].ticket,"b".repeat(32));
      await editor.locator(".pf-back").click();
      const profileHass = await p.evaluateHandle(()=>document.querySelector("daikin-planner-card").hass);
      await p.clock.install({time:new Date(D.now * 1000)});
      for (const language of ["en","nl","fr","it"]) {
        await p.evaluate(({fixture,language,control})=>{
          const el = document.createElement("daikin-planner-card");
          document.body.replaceChildren(el);
          el.setConfig({default_tab:"control",language});
          Object.assign(fixture.states[control].attributes.native_control,{
            requested_modes:{solar_boost:"act"},function_modes:{solar_boost:"advise",cheap_hours_preheat:"ask"},
            functions:{solar_boost:"resource_in_use",smart_hot_water:innerWidth>600?"manual_takeover":"recovery_required",
              mild_weather_turnover_guard:"forecast_conflict",
              learning_phase_guard:"learning_paused",p1p2_curve_sync:"p1p2_capability_unverified"},migration_phases:{smart_hot_water:innerWidth>600?"held":"recovery",
              cheap_hours_preheat:"readback_pending",room_temp_climate_start_stop:"return_pending"}
          });
          el.hass = {...fixture,language,locale:{language},user:{id:"local",is_admin:false},          // #1828: the notes unfold here; an administrator opens the function
            callWS:async m=>m.type==="frontend/get_user_data" ? {value:true} : {}};
        }, {fixture:D.fixture,language,control:D.control});
        await p.locator("[data-pc-feature]").first().waitFor();
        await p.locator("daikin-planner-card").evaluate(el=>el.shadowRoot.querySelectorAll("[data-pc-feature] details").forEach(d=>{ d.open=true; }));
        const card = p.locator("daikin-planner-card");
        await card.locator('[data-pc-feature="solar_boost"] [data-pc-requested]').waitFor();
        for (const code of [2,3,4,5,11,14,15]) {
          const note = card.locator('[data-pc-next-check="'+code+'"]');
          assert(await note.isVisible(), language+" "+code);
          assert.doesNotMatch(await note.innerText(), /undefined|manual_takeover|recovery_required|resource_in_use|readback_pending|forecast_conflict|learning_paused|capability_unverified/);
        }
        assert.equal(await card.locator('[data-pc-feature="cheap_hours_preheat"] [data-native-mode="ask"]').count(),1);
        const badge = card.locator('[data-planner-native-mode="ask"]');
        assert.equal(await badge.count(),1);
        assert(await badge.evaluate(el=>{
          const range=document.createRange();
          range.selectNodeContents(el);
          return range.getClientRects().length===1 && el.scrollWidth<=el.clientWidth+1;
        }),language+" effective mode badge "+width);
        assert.equal(await card.locator('[data-pc-native-status] [data-native-mode="ask"]').count(),1);
        assert.equal(await card.locator('[data-pc-native-status] + section.pc-update-head').count(),0);
        for (const tab of ["control","plan"]) {
          if (tab==="plan") {
            await card.locator('.tab[data-tab="today"]').press("Enter");
            await card.locator('.dp-more[data-tab="plan"]').press("Enter");
            await card.locator(".plan-page").waitFor();
          }
          assert.equal(await card.locator('[data-planner-native-mode="ask"]').count(),1);
          assert(await p.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),language+" "+tab);
          if (tab === "control") {
            const lines=card.locator(".pc-about > small");
            assert(await lines.count()>0,language+" control descriptions");
            assert(await lines.evaluateAll(nodes=>nodes.every(el=>getComputedStyle(el).display==="block")),language+" separate explanations");
          } else {
            const health=card.locator(".ph-summary");
            assert.equal(await health.count(),1,language+" health summary");
            assert(await health.evaluate(el=>getComputedStyle(el).flexWrap==="wrap"&&parseFloat(getComputedStyle(el).columnGap)>=12),language+" health heading spacing");
          }

          if (language === "en" && process.env.DCM_PROFILE_SHOTS)
            await card.screenshot({path:process.env.DCM_PROFILE_SHOTS+"/"+tab+"-"+language+"-"+width+".png"});
        }
        // Mount the real editor with an enrolled profile and a simulated HA transport.
        await p.evaluate(({ha,language,entity})=>{
          const el=document.createElement("dcm-native-preferences");
          document.body.replaceChildren(el);
          window.feature="solar_boost"; window.mode="ask"; window.enrolled=true;
          window.calls=[]; window.expired=false;
          el.setConfig({entity,feature:window.feature,fixedFeature:true});
          el.hass={...ha,language,callWS:async m=>{
            if (m.action==="function_approve" || m.action==="function_decline") {
              window.calls.push(m);
              throw new Error("transport lost");
            }
            const result=await ha.callWS(m);
            if (m.action==="function_status" && window.expired) result.expires=Date.now()/1000-1;
            return result;
          }};
        },{ha:profileHass,language,entity:D.sensor});
        const current=p.locator("[data-function-proposal]");
        const answer=width===390?"function_decline":"function_approve";
        const choice=current.locator('[data-answer="'+answer+'"]');
        await choice.focus();
        await p.clock.fastForward(31000);
        const refresh=current.locator("button");
        assert.equal(await current.locator("[data-answer]").count(),0);
        assert.equal(await refresh.evaluate(el => el === el.getRootNode().activeElement),true,
          "focus follows the removed decision button at expiry: "+language+" "+width);
        assert.equal(await p.evaluate(()=>calls.filter(m=>m.action==="function_approve" || m.action==="function_decline").length),0);
        await p.keyboard.press("Enter");
        await choice.press("Enter");
        const message=current.locator('[role="status"]');
        await message.waitFor();
        const failed=await message.innerText();
        assert(!failed.includes("transport lost"));
        assert.equal(await current.locator("[data-answer]").count(),0);
        await p.evaluate(()=>{window.expired=true;});
        await current.locator("button").press("Enter");
        await p.waitForFunction(old=> {
          const note=document.querySelector('[data-function-proposal] [role="status"]');
          return note && note.innerText!==old;
        },failed);
        assert.equal(await current.locator("[data-answer]").count(),0);
        const sent=await p.evaluate(()=>calls.filter(m=>m.action==="function_approve" || m.action==="function_decline"));
        assert.deepEqual(sent.map(m=>m.action),[answer]);
        assert.equal(sent[0].ticket,"b".repeat(32));
        if (language === "en" && process.env.DCM_PROFILE_SHOTS)
          await current.screenshot({path:process.env.DCM_PROFILE_SHOTS+"/expired-"+language+"-"+width+".png"});
      }
      await profileHass.dispose();
      assert.deepEqual(errors,[]);
      await p.close();
    }
  } finally {await b.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(data),
        timeout=95,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
