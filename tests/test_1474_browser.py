"""Read-only mobile and desktop evidence for the #1439 upgrade path."""
from __future__ import annotations

import json
import os
import time
import subprocess

import pytest

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, LINK, PLAN, SENSOR
from tests.test_1474_control import blocked_case
from tests.test_native_cards_responsive import _playwright


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_guided_control_in_chromium(tmp_path):
    fixture = blocked_case("missing_or_ambiguous_feedback")
    attrs = fixture["states"][CONTROL]["attributes"]
    trim = "damped_lwt_comfort_trim"
    attrs["blueprints"] = {LINK: {"blueprint": trim, "enabled": False}}
    attrs["blueprint_catalog"] = {trim: {"domain": "automation"}}
    fixture["states"][LINK].update(state="off", attributes={"friendly_name": "Comfort Trim 1.5.3"})
    attrs["native_control"].update(preferences={"imported": 1},
        trim_advice=True, requested_modes={"damped_lwt_comfort_trim": "act"})
    attrs["native_control"]["commissioning"].update(feedback_status="missing", backend="onecta")
    fixture["states"][SENSOR]["attributes"]["entity_map"] = {"binary_sensor": {"source_stale": "binary_sensor.stale"}}
    fixture["states"]["binary_sensor.stale"] = {"state": "off", "attributes": {}}
    now = int(time.time())
    fixture["states"][PLAN]["attributes"].update(ts=now, now=now, start=now-3600, end=now+82800)
    fixture["states"][SENSOR]["attributes"]["automation"] = {"running": False, "defrost": False}
    fixture["states"][SENSOR]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    fixture["devices"]["dcm"]["model"] = "ERGA08EAV3"
    files = [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]]
    data = {"fixture": fixture, "files": files, "langs": card.LANGS, "control": CONTROL,
            "out": os.environ.get("DCM_GUIDE_SHOTS") or os.environ.get("DCM_PROFILE_SHOTS") or str(tmp_path)}
    result = subprocess.run(["node", "-e", BROWSER], input=json.dumps(data), text=True, capture_output=True, timeout=110)
    assert result.returncode == 0, result.stderr[-1800:]


PRELUDE = r"""
const fs=require("fs"),{chromium}=require("playwright"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
  fs.mkdirSync(D.out,{recursive:true});
  const browser=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
  const trim="damped_lwt_comfort_trim";
  try {
    const p=await browser.newPage();
    p.setDefaultTimeout(7500);
    p.on("dialog",d=>d.accept());
    const errors=[];
    const capture=async name=>{
      assert.equal(await p.evaluate(()=>el._m.lang),"en");
      await p.screenshot({path:D.out+"/"+name+".png"});
    };
    p.on("pageerror", e=>errors.push(e.message));
    await p.setContent('<style>body{margin:0;font:14px Arial,sans-serif;background:var(--card-background-color);color:var(--primary-text-color)}ha-card{display:block}</style>');
    await p.evaluate(()=>{
      const prefs = new Map();
      Object.defineProperty(window,"localStorage",{configurable:true,value:{
        getItem:key=>prefs.get(key)??null,setItem:(key,val)=>prefs.set(key,val),removeItem:key=>prefs.delete(key)}});
    });
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
"""


BROWSER = PRELUDE + r"""
    for(const lang of D.langs) for(const [width,dark,admin] of [[360,false,true],[1040,true,false],[360,true,false],[1040,false,true]]){
      const name=lang+"-"+width+"-"+(dark?"dark":"light");
      await p.setViewportSize({width,height:960});
      await p.evaluate(({D,dark,admin,lang,trim,width})=>{
        const body=document.body;
        body.replaceChildren();
        const theme=dark?["#18262f","#edf4f8","#bacbd6","#253b48","#465d6c","#75d3ff"]:
          ["#ffffff","#192e3d","#455f73","#eef5fa","#cfdce6","#00699a"];
        ["card-background-color","primary-text-color","secondary-text-color","secondary-background-color","divider-color","primary-color"]
          .forEach((key,i)=>body.style.setProperty("--"+key,theme[i]));
        const el=window.el=body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        window.calls=[];
        window.diag=null;
        el.hass={...D.fixture,language:lang,user:{id:"synthetic",is_admin:admin},config:{time_zone:"Europe/Brussels"},
          callService:()=>calls.push("WRITE"),callWS:async msg=>{
            if(msg.action) calls.push(msg.action);
            if(msg.action==="planner_status") return window.diag;
            if(msg.type==="frontend/get_user_data") return {value:true};
            if(msg.action==="read_profiles") return {revision:1,review:{},versions:{[trim]:"1.5.3"},
              profiles:{solar_boost:{source:"native",mode:"off",effective:"off",fields:{},values:{},scope:"bound"},
                [trim]:{source:"imported",mode:"advise",effective:"advise",fields:{},values:{},scope:"bound"}},
              connections:{"espaltherma_v2-heating_target":lang==="en"&&width===1040
                ? [{target:"number.demo_ram",feedback:"",reason:"missing"}] : [],"onecta-heating_offset":[{target:"number.demo_offset",feedback:"",reason:"missing"}]}};
            return {};
          }};
      },{D,dark,admin,lang,trim,width});
      const health=p.locator("[data-pc-health]");
      await health.waitFor();
      const panel=p.locator("[data-pc-check]");
      assert(!/undefined|NaN|\[object Object\]/.test(await panel.innerText()),name);
      assert.equal(await panel.locator("button").count(),0);
      assert.equal(await panel.locator('a[href="/config/integrations/integration/daikin_cycle_ml"]').count(),admin?1:0);
      assert.equal(await panel.locator('a[href$="NC_COMMISSIONING.md#automatic-checks-in-planner--control"]').count(),1);
      assert(!/undefined|NaN|\[object Object\]/.test(await p.locator("ha-card").innerText()),name);
      assert.equal(await p.locator("[data-pc-profile]").count()>0,admin);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name);
      if (lang==="en") {
        // #1559: a switched-off older automation is no longer mentioned
        assert.doesNotMatch(await p.locator('[data-pc-feature="'+trim+'"]').innerText(),/[Bb]lueprint|automation/);
        assert.doesNotMatch(await p.locator("ha-card").innerText(),/Nothing to import/);
      }
      assert(await health.locator("[data-trim-advice]").isVisible());
      assert.match(await panel.innerText(),/ESPAltherma/);
      if(lang==="en"){
        assert.match(await health.innerText(),/Comfort Trim · Advice only/);
        assert.match(await panel.innerText(),/No independent sensor/);
        await health.evaluate(n=>n.scrollIntoView());   // the functions come first now
        assert(await panel.evaluate(n=>n.getBoundingClientRect().top<innerHeight));
        await capture(name);
      }
      if(admin && width===360){
        const change=async (check,status={})=>{
          await p.evaluate(({check,status,control,initial})=>{
            window.diag=check?{entry:"dcm-entry",...check}:null;
            window.DaikinPlannerCardParts.control.resetPanel(el);
            el._hass.states[control].attributes.native_control={...initial,...status};
            el._draw(true);
          },{check,status,control:D.control,initial:D.fixture.states[D.control].attributes.native_control});
          await p.waitForFunction(()=>!el._nativeRead);
          assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name);
          const text=await panel.innerText();
          assert(!/undefined|NaN|\[object Object\]/.test(text));
          return text;
        };
        const blocked={state:"blocked",configured:"advise",backend:"onecta"};
        const paired={...blocked,feedback:"sensor.demo",target:"number.demo"};
        const messages=[await panel.innerText()];
        for(const [check,expected] of [
          [{...blocked,reason:"missing_or_ambiguous_feedback",feedback_status:"ambiguous"},/Several sensors/],
          [{...paired,reason:"feedback_disagrees_or_stale",feedback_age_s:132},/older than 120 s/],
          [{...paired,reason:"feedback_disagrees",feedback_age_s:10},/disagree/],
          [{...paired,reason:"unavailable_or_optimistic"},/Reading unavailable/],
          [{...paired,state:"ready",feedback_age_s:9},/No test command sent/]
        ]){
          const value=await change(check);
          if(lang==="en") assert.match(value,expected);
          messages.push(value);
          assert.equal(await panel.locator("button").count(),0);
          assert.equal(await health.locator("[data-trim-advice]").count(),check.feedback_status?1:0);
        }
        assert.equal(new Set(messages).size,6);
        const unknown=await change({...blocked,reason:"unverified_source"});
        assert(!unknown.includes("ESPAltherma"));
        const live={mode:"act",phase:"held",trim_advice:false,recovery_pending:true};
        const held={...paired,state:"verified",enrolled:true,configured:"act",phase:"held",pending:true,
          feedback_age_s:12,adjustment:{before:0,wanted:1,unit:"kelvin_delta",confirmed:true}};
        await change(held,live);
        const stop=panel.locator('[data-pc-native="stop_unattended"]');
        assert(await stop.isVisible());
        if(lang==="en"){
          assert.match(await health.innerText(),/Return pending/);
          assert.match(await panel.innerText(),/Device confirmed/);
          await capture("en-360-return");
        }
        await p.locator("[data-pc-advanced]").press("Space");
        assert(await stop.isVisible());
        await p.locator('[data-pc-profile="'+trim+'"]').click();
        assert(await stop.isVisible());
        await p.locator(".pf-back").click();
        await p.locator("[data-pc-advanced]").press("Space");
        await change(null);
      }
      if(lang==="en" && width===360 && admin) {
        const pref=p.locator("[data-pc-advanced]");
        const reason=p.locator('[data-pc-disclosure="reason"]');
        assert.equal(await pref.isChecked(),false);
        assert.equal(await reason.count(),0);
        await pref.press("Space");
        await p.evaluate(()=>el._draw(true));
        assert(await reason.evaluate(el=>el.open));
        assert(await pref.evaluate(el=>el.getRootNode().activeElement===el));
        await p.locator('[role="tab"][data-tab="today"]').click();
        await p.locator('[role="tab"][data-tab="control"]').click();
        assert(await pref.isChecked() && await reason.evaluate(el=>el.open));
        await p.evaluate(()=>{delete el._pc.advanced;el._draw(true)});
        assert(await pref.isChecked());
        await pref.press("Space");
        await p.evaluate(()=>el._draw(true));
        assert.equal(await reason.count(),0);
      }
      if(admin){
        await p.locator('[data-pc-profile="'+trim+'"]').click();
        const links=p.locator("[data-connection-review]");
        await links.locator(":scope > summary").click();
        assert.match(await links.innerText(),/Onecta/);
        assert(!/undefined|NaN/.test(await links.innerText()));
        if(lang==="en"&&width===1040) {
          assert.match(await links.innerText(),/ESPAltherma/);
          await p.locator(".pf-back").click();
          await p.locator('[data-pc-profile="solar_boost"]').click();
          await links.locator(":scope > summary").click();
          assert.match(await links.innerText(),/Onecta/);
          assert.doesNotMatch(await links.innerText(),/ESPAltherma/);
        }
        if(lang==="en"&&width===360) await capture("connections");
      }
      if (lang==="en" && width===360) {
        await p.evaluate(()=>{
          window.copies=[];
          Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async text=>copies.push(text)}});
        });
        await p.locator(".dp-gear").click();
        const support=p.locator('[data-pc-disclosure="support"]');
        await support.locator("summary").press("Enter");
        const preview=await support.locator("[data-pc-preview]").textContent();
        assert.equal(JSON.parse(preview).reason,"missing_or_ambiguous_feedback");
        assert.deepEqual(await p.evaluate(()=>copies),[]);
        await support.locator("[data-pc-copy]").press("Enter");
        assert.deepEqual(await p.evaluate(()=>copies),[preview]);
        assert.equal(JSON.parse(preview).feedback_age_s,null);
        if(admin){
          const update=async data=>{
            await p.evaluate(data=>{
              window.diag=data;
              window.DaikinPlannerCardParts.control.resetPanel(el);
              el._draw(true);
            },data);
            await p.waitForFunction(()=>!el._nativeRead);
            return JSON.parse(await support.locator("[data-pc-preview]").textContent());
          };
          const report={state:"ready",entry:"dcm-entry",feedback:"sensor.private",feedback_age_s:132};
          const result=await update(report);
          assert(result.feedback_age_s>=132 && result.feedback_age_s<140);
          assert(!JSON.stringify(result).includes("private"));
          assert.equal((await update({...report,entry:"other"})).feedback_age_s,null);
          assert.equal((await update({...report,feedback_age_s:-15})).feedback_age_s,null);
          assert.equal((await update(null)).feedback_age_s,null);
        } else assert(!(await p.evaluate(()=>calls.includes("planner_status"))));
      }
      assert.deepEqual(await p.evaluate(()=>calls.filter(v=>!["read_profiles","planner_status","field_status"].includes(v))),[]);
      assert.deepEqual(errors,[]);
    }
  }finally{await browser.close();}
})().catch(err=>{console.error(err); process.exitCode=1;});
"""


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_offline_comprehension_check(tmp_path):
    """Test the exercise mechanics only. No human acceptance result is inferred."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "docs" / "comfort-trim-check.html"
    script = r"""
const assert=require("node:assert/strict"), {chromium}=require("playwright"), fs=require("fs");
(async()=>{
  const browser=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
  try {
    const page=await browser.newPage({viewport:{width:360,height:740}});
    const problems=[];
    page.setDefaultTimeout(7500);
    page.on("pageerror",error=>problems.push(error.message));
    page.on("request",r=>{if(/^https?:/.test(r.url())) problems.push(r.url())});
    await page.context().setOffline(true);
    await page.clock.install({time:new Date("2026-01-01T10:00:00Z")});
    await page.goto(process.argv[1]);
    await page.clock.pauseAt(new Date("2026-01-01T10:01:00Z"));
    const start=page.locator("#start"),screen=page.locator("#view");
    await start.click();
    assert(await screen.isVisible());
    await page.keyboard.press("Escape");
    assert(await start.isVisible());
    await start.press("Enter");
    await page.clock.fastForward(4999);
    assert(await screen.isVisible() && !await page.locator("#recall").isVisible());
    await page.clock.fastForward(1);
    await page.locator("#recall").waitFor();
    assert(!await page.locator("img:visible").count());
    assert(!await page.locator("blockquote").count());
    for(const id of ["answers","details"]){
      const form=page.locator("#"+id);
      for(const field of await form.locator("textarea").all()) await field.fill("private <b>text</b>");
      await form.locator("button").click();
      if(id==="answers") assert.equal(await page.locator("img:visible").count(),2);
    }
    assert.equal(await page.locator("fieldset b").count(),0);
    const marks=await page.locator("select").all();
    assert.equal(marks.length,7);
    for(const [i,mark] of marks.entries()) await mark.selectOption(i===0?"unclear":"understood");
    await page.locator("#marks button").click();
    const [download]=await Promise.all([page.waitForEvent("download"),page.locator("#save").click()]);
    await download.saveAs(process.argv[2]);
    const raw=fs.readFileSync(process.argv[2],"utf8");
    assert(!raw.includes("private"));
    const data=JSON.parse(raw);
    assert.deepEqual([data.language,data.repeat,data.recall,data.lookup],["en",true,2,4]);
    assert.equal(data.duration_ms,5000);
    assert.equal(await page.locator("fieldset").count(),0);
    assert.deepEqual(problems,[]);
  } finally {await browser.close()}
})().catch(err=>{console.error(err); process.exitCode=1;});
"""
    subprocess.run(["node", "-e", script, source.as_uri(), str(tmp_path / "synthetic.json")],
                   check=True, timeout=45)


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
def test_nine_guided_profiles(tmp_path):
    """Render the integration's profile schema in each language, including returns."""
    from custom_components.daikin_cycle_ml.native_profiles import (
        TRIM, HOT, SUN, ROOM, MILD, GUARD, CURVE, PRICE, SCHEDULE, Source, present,
    )

    fixture = blocked_case("missing_or_ambiguous_feedback")
    attrs = fixture["states"][CONTROL]["attributes"]
    attrs.update(blueprints={}, blueprint_catalog={})
    keys = [TRIM, HOT, SUN, PRICE, ROOM, MILD, GUARD, CURVE, SCHEDULE]
    sources = {key: Source("one", SENSOR, key, None) for key in keys}
    view = present(sources, {"revision": 0, "profiles": {}})[0]
    view.update(functionAct=1, review={}, connections={}, controls={
        "onecta": {"quiet_mode": "select.wrong"}, "p1p2": {"quiet_mode": "select.quiet"}})
    fixture["states"]["select.quiet"] = {"state": "off", "attributes": {"friendly_name": "Outdoor unit · Quiet mode"}}
    now = int(time.time())
    progress = {"advise_days": 6, "need_days": 14,
                "progress": {"last": now, "since": now-6*86400, "collecting": True, "scored": True, "backtest": False}}
    view["profiles"][HOT].update(mode="ask", effective="advise", function=dict(progress, state="readiness_required"))
    attrs["native_control"] = dict(mode="off", phase="shadow", planner_api=1, trim_advice=True,
        requested_modes={HOT: "ask"}, function_modes={HOT: "advise"}, function_progress={HOT: progress},
        function_backends={HOT: "onecta"})
    fixture["states"][PLAN]["attributes"].update(ts=now, now=now, start=now-3600, end=now+82800)
    fixture["states"][SENSOR]["attributes"]["automation"] = {"running": False, "defrost": False}
    fixture["states"][SENSOR]["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    files = [str(card.FRONT / n) for n in [*card.FILES, "dcm-native-commission.js"]]
    data = {"fixture": fixture, "files": files, "langs": card.LANGS, "control": CONTROL, "keys": keys, "view": view,
            "out": os.environ.get("DCM_GUIDE_SHOTS") or os.environ.get("DCM_PROFILE_SHOTS") or str(tmp_path)}
    result = subprocess.run(["node", "-e", NINE], input=json.dumps(data), text=True, capture_output=True, timeout=100)
    assert result.returncode == 0, result.stderr[-1800:]


NINE = PRELUDE + r"""
    const list=p.locator('#planner-tabpanel');
    const editor=p.locator("dcm-native-preferences");
    const back=()=>p.locator(".pf-back").click();
    const show=async id=>{
      await p.locator('[data-pc-profile="'+id+'"]').click();
      const link=editor.locator("[data-connection-review]");       // #1828: how it works is folded under the connection
      await link.locator(":scope > summary").waitFor();
      if (!await link.evaluate(n=>n.open)) await link.locator(":scope > summary").click();
      await editor.locator('[data-function-guide="'+id+'"]').waitFor();
      assert(!/undefined|NaN|\[object Object\]/.test(await editor.innerText()),id);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),id);
    };
    const quiet="quiet_hours";
    for (const lang of D.langs) {
      await p.setViewportSize({width:lang==="en"?1040:360,height:1024});
      await p.evaluate(({D,lang})=>{
        document.body.replaceChildren();
        const theme=["#ffffff","#192e3d","#455f73","#eef5fa","#cfdce6","#00699a"];
        ["card-background-color","primary-text-color","secondary-text-color","secondary-background-color","divider-color","primary-color"]
          .forEach((key,i)=>document.body.style.setProperty("--"+key,theme[i]));
        const el=window.el=document.body.appendChild(document.createElement("daikin-planner-card"));
        el.setConfig({default_tab:"control",language:lang});
        window.calls=[];
        window.view=D.view;
        el.hass={...D.fixture,language:lang,user:{id:"synthetic",is_admin:true},config:{time_zone:"Europe/Brussels"},
          callService:()=>calls.push("WRITE"),callWS:async msg=>{
            if(msg.action) calls.push(msg.action);
            if(msg.type==="frontend/get_user_data") return {value:true};
            if(msg.action==="read_profiles") return structuredClone(view);
            return {};
          }};
      },{D,lang});
      await list.waitFor();
      assert.deepEqual(await list.locator("[data-pc-feature]").evaluateAll(ns=>ns.map(n=>n.dataset.pcFeature).sort()),[...D.keys].sort());
      assert.match(await list.innerText(),/6 \D+ 14/);
      if(lang==="en"){
        assert.equal(await p.evaluate(()=>el._m.lang),"en");
        assert.doesNotMatch(await list.innerText(),/Control owner not verified/);
        await list.screenshot({path:D.out+"/en-functions.png"});
        await p.setViewportSize({width:360,height:980});
      }
      const hints=new Set();
      for(const id of D.keys){
        await show(id);
        const tips=editor.locator("[data-function-guide]");
        hints.add(await tips.innerText());
        if(id==="smart_hot_water") {
          assert.match(await tips.innerText(),/6\/14/);
          const priority=editor.locator('[data-preference="backend_order"]');
          assert.equal(await priority.inputValue(),"p1p2,onecta,espaltherma_v2");
          assert.equal(await priority.locator("option").count(),7);
          assert.match(await editor.locator("[data-control-device]").innerText(),/Onecta/);
        }
        if(id===quiet){
          const hours=editor.locator('[data-preference="quiet_hours"]');
          assert.equal(await hours.inputValue(),"22:00-06:00");
          assert(await hours.evaluate(n=>n.validity.valid));
          const links=editor.locator("[data-connection-review]");
          assert.match(await links.innerText(),/P1\/P2/);
          assert.doesNotMatch(await links.innerText(),/Onecta|wrong/);
          if(lang==="en"){
            assert.equal(await p.evaluate(()=>el._m.lang),"en");
            await editor.screenshot({path:D.out+"/en-quiet-hours.png"});
          }
          for(const bad of ["off","23:00-23:00","24:00-01:00"]){
            await hours.fill(bad);
            assert(!(await hours.evaluate(n=>n.validity.valid)));
          }
        }
        await back();
      }
      assert.equal(hints.size,9);
      await p.evaluate(()=>{
        view.profiles.quiet_hours={...view.profiles.quiet_hours,mode:"act",effective:"advise",enrolled:true,
          stopping:true,function:{state:"recovery_required",backend:"p1p2",sensors:["sensor.reading"],targets:["select.quiet"]}};
        view.phases={quiet_hours:"recovery"};
        view.adjustments={quiet_hours:{returning:true,steps:[
          {entity:"select.quiet",before:"Normal",wanted:"Level 1",confirmed:false}]}};
      });
      await show(quiet);
      const returned=editor.locator('[data-function-return="quiet_hours"]');
      assert.match(await returned.innerText(),/Normal.*Level 1/);
      if(lang==="en"){
        assert.match(await returned.innerText(),/Device confirmed · Pending/);
        assert(await editor.getByRole("button",{name:"Stop automatic control"}).isDisabled());
      }
      assert(!await p.evaluate(()=>calls.some(c=>!["read_profiles","planner_status"].includes(c))),JSON.stringify(await p.evaluate(()=>calls)));
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
"""
