"""One-off hot water preview and request status use the entry-scoped HA contract."""
import json
import shutil
import subprocess

import pytest

from tests.test_652_planner_card import FILES, FRONT
from tests.test_native_cards_responsive import _playwright

NODE = r"""
const assert = require("node:assert/strict");
global.window = global;
global.HTMLElement = class {};
const els = new Map();
global.customElements = { get: (name) => els.get(name), define: (name, value) => els.set(name,value) };
global.document = { querySelectorAll: () => [] };
for (const path of JSON.parse(require("fs").readFileSync(0, "utf8"))) require(path);
const {parts: P, Card} = window.DaikinPlannerCard;
const allParts = (m) => Object.values(P.water.parts(m)).filter((x) => typeof x === "string").join("");   // #1828: the tab is built from parts
const now = Date.parse("2026-12-14T12:00:00Z") / 1000;
const hass = {config: {time_zone: "Europe/Brussels",unit_system: {temperature: "°F"}}};
const live = {state: "ok", attributes: {extra_boost: {state: "idle", can_preview: true}}};
const preview = {state:"preview", reason:"cop", start_ts:now+3600, ready_by_ts:now+7200, target_c:50};
const capable = {state:"idle", can_preview:true, can_request:true, can_cancel:false};
const scheduled = {...preview, state:"scheduled", can_preview:false, can_request:false, can_cancel:true,
  request_id:"id-one"};
const attrs = extra_boost => ({state:"ok",attributes:{extra_boost}});
for (const lang of ["en","nl","fr","it"]) {
  const T=P.i18n[lang], labels=T.waterComfort.extraBoost;
  const draw = (b, entry="entry-A") => allParts({T, waterComfort:null, waterClock:now,
      extraBoost:b, extraBoostEntry:entry});
  const probePlan = {mode:"advice", estimated:true, status:"enough", as_of:now, tank_sample_ts:now, tank_c:24.2,
      reserve_level:"low", second_probe_display:{temp_c:47.6, reported_ts:now-600}};
  const two = P.water.comfortAdvice({state:"ok",attributes:{comfort_plan:probePlan}},T.waterComfort,hass,lang,now);
  const twoHtml = allParts({T, waterComfort:two, waterClock:now});
  // #2039: an Eco run is the next run only when it comes before the full one and the schedule is recent.
  const soon = (eco, age=60) => P.water.comfortAdvice({state:"ok",attributes:{week_plan:{next_eco:{start_ts:now+eco,target_c:40,as_of:now-age}},
    comfort_plan:{...probePlan,scheduled_reheat:{start_ts:now+7200,target_c:50,as_of:now-60}}}},T.waterComfort,hass,lang,now);
  assert.equal(soon(3600).eco.eco, true);
  assert.equal(soon(3600).eco.start, now+3600);
  assert.equal(soon(3600).normal.start, now+7200);
  for (const other of [soon(9000), soon(-60), soon(3600, 7*3600)]) assert.equal(other.eco, null);
  assert.ok(twoHtml.includes(new Intl.NumberFormat(lang,{minimumFractionDigits:1,maximumFractionDigits:1}).format(117.7) + " °F"));
  assert.equal(two.reserveLevel, "low");
  assert.doesNotMatch(twoHtml, /R5T|R8T/);
  const documented = P.water.comfortAdvice({state:"ok",attributes:{
      comfort_plan:{...probePlan,tank_layout_r8t_upper:true}}},T.waterComfort,hass,lang,now);
  const vessel = html => html.slice(html.indexOf('<svg class="hw-tank'), html.indexOf("</svg>") + 6);
  const deployed = allParts({T, waterComfort:documented, waterClock:now});
  assert.doesNotMatch(deployed, /R5T|R8T/);
  assert.ok(deployed.includes(T.waterComfort.measuredTank));
  const localized = (n) => new Intl.NumberFormat(lang,{minimumFractionDigits:1,maximumFractionDigits:1}).format(n);
  const top = (svg) => svg.split('data-tank-probe="top"')[1].split("</g>")[0];
  const lower = (svg) => svg.split('data-tank-probe="lower"')[1].split("</g>")[0];
  assert.ok(top(vessel(deployed)).includes(T.waterComfort.probeUpper));
  assert.ok(top(vessel(deployed)).includes(localized(117.7) + " °F"));
  assert.ok(lower(vessel(deployed)).includes(T.waterComfort.probeLower));
  assert.ok(lower(vessel(deployed)).includes(localized(75.6) + " °F"));
  assert.ok(top(vessel(twoHtml)).includes(T.waterComfort.probePrimaryShort));
  assert.ok(lower(vessel(twoHtml)).includes(T.waterComfort.probeSecondShort));
  assert.match(vessel(deployed), /class="probe-band probe-older" data-tank-probe="top"/);
  const inverted = P.water.comfortAdvice({state:"ok",attributes:{comfort_plan:
    {...probePlan,tank_c:50,second_probe_display:{temp_c:44,reported_ts:now},tank_layout_r8t_upper:true}}},T.waterComfort,hass,lang,now);
  const inverse = vessel(allParts({T,waterComfort:inverted,waterClock:now}));
  // Display the higher current reading in the upper visual slot.
  assert.ok(top(inverse).includes(localized(122.0) + " °F"));
  assert.ok(top(inverse).includes(T.waterComfort.probeUpper));
  assert.ok(lower(inverse).includes(localized(111.2) + " °F"));
  assert.ok(lower(inverse).includes(T.waterComfort.probeLower));
  assert.equal(documented.reserveLevel, two.reserveLevel);
  const unavailable = P.water.comfortAdvice({state:"ok",attributes:{
      comfort_plan:{...probePlan,second_probe_display:{temp_c:47.6,reported_ts:now+60}}}},T.waterComfort,hass,lang,now);
  assert.match(allParts({T, waterComfort:unavailable, waterClock:now}), /data-tank-probe="lower"/);
  assert.equal(unavailable.secondProbe.temperature, null);
  const single = P.water.comfortAdvice({state:"ok",attributes:{
      comfort_plan:{...probePlan,second_probe_display:null}}},T.waterComfort,hass,lang,now);
  assert.equal(single.secondProbe, null);
  assert.equal(single.tankTemperature, two.tankTemperature);
  assert.doesNotMatch(allParts({T, waterComfort:single, waterClock:now}), /data-tank-probe/);
  const idle=P.water.extraBoost(live,labels,hass,lang,now);
  assert.match(draw(idle), /data-hw-boost="preview"/);
  assert.match(draw(idle,null), /data-hw-boost="preview" disabled/);
  assert.doesNotMatch(draw(idle), /data-hw-boost="request"/);
  const blockedCaps={state:"idle",can_preview:true,can_request:false,act_blocked:"native_queue_unavailable"};
  const blocked=P.water.extraBoost(attrs(blockedCaps),labels,hass,lang,now,preview);
  assert.ok(draw(blocked).includes(labels.reasons.native_queue_unavailable));
  assert.match(draw(blocked), /data-hw-boost="preview"/);
  assert.doesNotMatch(draw(blocked), /data-hw-boost="request"/);
  assert.doesNotMatch(draw(null), /data-hw-boost/);
  assert.equal(P.water.extraBoost({...live,state:"unavailable"},labels,hass,lang,now),null);
  const planned=P.water.extraBoost(live,labels,hass,lang,now,preview);
  const html=draw(planned);
  assert.match(html, /14:00/);
  assert.match(html, /15:00/);
  assert.match(html, /122 °F/);
  assert.ok(html.includes(labels.states.preview));
  assert.ok(html.includes(labels.reasons.cop));
  assert.doesNotMatch(html, /data-hw-boost="cancel"/);
  const expired=P.water.extraBoost(live,labels,hass,lang,now+7200,preview);
  assert.equal(expired.state,"expired");
  assert.equal(expired.start,null);
  assert.equal(expired.canPreview,true);

  const ready=P.water.extraBoost(attrs(capable),labels,hass,lang,now);
  assert.match(draw(ready), /data-hw-boost="request"/);
  assert.match(draw(ready,null), /data-hw-boost="request" disabled/);
  const queued=P.water.extraBoost(attrs(scheduled),labels,hass,lang,now,preview);
  const queuedHtml=draw(queued);
  assert.equal(queued.requestId,"id-one");
  assert.ok(queuedHtml.includes(labels.states.scheduled));
  assert.match(queuedHtml, /data-hw-boost="cancel"/);
  assert.doesNotMatch(queuedHtml, /data-hw-boost="(?:request|preview)"/);
  for (const state of ["ask_pending", "waiting_readback", "return_pending", "recovery"]) {
    const v=P.water.extraBoost(attrs({...scheduled,state}),labels,hass,lang,now);
    assert.ok(draw(v).includes(labels.states[state]));
    assert.doesNotMatch(draw(v), /data-hw-boost="(?:request|preview)"/);
    assert.match(draw(v), /data-hw-boost="cancel"/);
  }
  assert.doesNotMatch(draw(P.water.extraBoost(attrs({...scheduled,request_id:null}),labels,hass,lang,now)),
    /data-hw-boost="cancel"/);
  assert.equal(P.water.extraBoost(attrs(scheduled),labels,hass,lang,now+7200).state,"awaiting");
  assert.equal(P.water.extraBoost(attrs({...scheduled,state:"active"}),labels,hass,lang,now+7200).state,"active");
  for (const state of ["satisfied","cancelled","expired","unavailable"]) {
    const v=P.water.extraBoost(attrs({...capable,state,can_request:false}),labels,hass,lang,now);
    assert.ok(draw(v).includes(labels.states[state]));
    assert.doesNotMatch(draw(v), /data-hw-boost="(?:request|cancel)"/);
  }
  assert.equal(P.water.extraBoost(attrs(capable),labels,hass,lang,now,null,scheduled).state,"scheduled");
}
(async()=>{
  const card=new Card();
  let resolve;
  const messages=[];
  let directWrites=0;
  card._draw=()=>{};
  card._hass={callWS: req=>(messages.push(req),new Promise(r=>resolve=r)),callService:()=>{directWrites++;}};
  card._m={tab:"water",extraBoost:{canPreview:true},extraBoostEntry:"entry-A",extraBoostEntity:"sensor.tank_a"};
  const pending=card._extraHotWater("preview");
  await card._extraHotWater("preview");
  await card._extraHotWater("request");
  assert.equal(messages.length,1);
  assert.deepEqual(messages[0],{type:"call_service",domain:"daikin_cycle_ml",service:"request_dhw_boost",service_data:{entry_id:"entry-A"},return_response:true});
  resolve({response:preview});
  await pending;
  assert.equal(card._boostResult.answer.state,"preview");
  assert.equal(card._boostResult.entity,"sensor.tank_a");
  assert.equal(directWrites,0);
  card._hass.callWS = async () => ({});
  await card._extraHotWater("preview");
  assert.equal(card._boostFeedback.state,"error");
  card._m.extraBoostEntry=null;
  await card._extraHotWater("preview");
  assert.equal(messages.length,1);

  card._m.extraBoostEntry="entry-A";
  card._m.extraBoostScope="before";
  card._m.extraBoost={canRequest:true};
  card._hass.callWS=req=>(messages.push(req),new Promise(r=>resolve=r));
  const queue=card._extraHotWater("request");
  await card._extraHotWater("request");
  assert.equal(messages.length,2);
  assert.deepEqual(messages[1],{type:"call_service",domain:"daikin_cycle_ml",service:"request_dhw_boost",
    service_data:{entry_id:"entry-A", mode:"queue"},return_response:true});
  resolve({response:scheduled});
  await queue;
  assert.equal(card._boostMutation.answer.request_id,"id-one");
  assert.equal(card._boostMutation.scope,"before");
  card._m.extraBoost={canCancel:true, requestId:"id-one"};
  card._hass.callWS=async req=>(messages.push(req),{response:{state:"cancelled"}});
  await card._extraHotWater("cancel");
  assert.deepEqual(messages[2],{type:"call_service",domain:"daikin_cycle_ml",service:"cancel_dhw_boost",
    service_data:{entry_id:"entry-A", request_id:"id-one"},return_response:true});
  assert.equal(card._boostMutation.answer.state,"cancelled");
  assert.equal(directWrites,0);

  card._m.extraBoost={canRequest:true};
  card._hass.callWS=req=>(messages.push(req),new Promise(r=>resolve=r));
  const old=card._extraHotWater("request");
  card._boostMutation=null; card._boostFeedback=null; // config reassignment scopes out the old result
  card._m.extraBoostEntry="entry-B";
  resolve({response:scheduled});
  await old;
  assert.equal(card._boostMutation,null);
  card._m.extraBoostEntry="entry-A";
  for(const state of ["ask_pending", "waiting_readback", "return_pending", "recovery"]) {
    const status={...scheduled,state};
    const action=state === "return_pending" ? "cancel" : "request";
    card._m.extraBoost={canRequest:true,canCancel:true,requestId:"id-one"};
    card._hass.callWS=async()=>({response:status});
    await card._extraHotWater(action);
    assert.equal(card._boostFeedback,null,`valid backend state ${state} must not report failure`);
    assert.equal(card._boostMutation.answer.state,state);
  }
  card._hass.callWS=async()=>({response:{state:"bogus"}});
  await card._extraHotWater("request");
  assert.equal(card._boostFeedback.state,"error");
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_hotwater_extra_preview_and_request_card_contract():
    proc = subprocess.run(
        ["node", "-e", NODE], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True,
        text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr


BROWSER = r"""
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const D = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
(async () => {
  const b = await chromium.launch();
  try {
    const p = await b.newPage({viewport: {width: 390, height: 980}, deviceScaleFactor: 2});
    const errors = [];
    p.on("pageerror", e => errors.push(e.message));
    await p.route("**/*", route => route.abort());
    await p.setContent(`<!doctype html><meta charset=utf-8><style>
      :root { --primary-text-color:#17202a; --secondary-text-color:#525e69; --card-background-color:#fff;
        --secondary-background-color:#f0f3f5; --divider-color:#dbe2e8; --primary-color:#039be5; }
      body { margin:8px; font:14px Arial,sans-serif; }
    </style>`);
    await p.addScriptTag({content: "customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.display='block'}}); customElements.define('ha-form',class extends HTMLElement{});"});
    for (const path of D) await p.addScriptTag({path});
    await p.clock.setFixedTime(new Date("2026-12-14T11:00:00Z"));
    await p.evaluate(() => {
      const now = Date.now()/1000, plan = "sensor.daikin_cycle_ml_plan", water = "sensor.daikin_cycle_ml_dhw_usage";
      const cap = {state:"idle",can_preview:true,can_request:true,can_cancel:false};
      const statuses = window.statuses = {
        scheduled: {state:"scheduled", can_cancel:true, can_request:false, can_preview:false, request_id:"request-1",
          reason:"solar", start_ts:now+3600, ready_by_ts:now+7200, target_c:49.5},
        cancelled: {state:"cancelled", can_cancel:false, can_request:true, can_preview:true},
        return_pending: {state:"return_pending", can_cancel:true, can_request:false, can_preview:true, request_id:"request-1"},
        satisfied: {state:"satisfied", can_cancel:false, can_request:false, can_preview:true},
        expired: {state:"expired", can_cancel:false, can_request:false, can_preview:true, reason:"deadline_passed"},
      };
      const card = document.createElement("daikin-planner-card");
      card.setConfig({default_tab:"water"});
      const states = {
        [plan]:{state:"ok",last_updated:"plan",attributes:{day:"2026-12-14",ts:now,now,start:now-43200,end:now+43200}},
        [water]:{state:"ok",last_updated:"0",attributes:{tank_c:40.2,extra_boost:cap,
          comfort_plan:{mode:"advice",estimated:true,status:"enough",as_of:now,tank_sample_ts:now,tank_c:40.2,
            reserve_level:"medium",second_probe_display:{temp_c:47.6,reported_ts:now-420}}}},
      };
      const entities = {
        [plan]:{platform:"daikin_cycle_ml",device_id:"A",config_entry_id:"entry-a",translation_key:"plan"},
        [water]:{platform:"daikin_cycle_ml",device_id:"A",config_entry_id:"entry-a",translation_key:"dhw_usage"},
      };
      const messages = window.messages = [];
      const config = {time_zone:"Europe/Brussels",unit_system:{temperature:"°C"}};
      let update=0;
      window.setStatus = (name, admin=true) => {
        const previous = states[water];
        states[water]={...previous,last_updated:String(++update),attributes:{...previous.attributes,extra_boost:statuses[name] || cap}};
        card.hass={...card.hass,states:{...states},user:{is_admin:admin}};
      };
      card.hass = {states,entities,config,user:{is_admin:true},language:"en",callWS:async req=>{
        messages.push(req);
        if (req.service === "request_dhw_boost") return {response:statuses.scheduled};
        if (req.service === "cancel_dhw_boost") return {response:statuses.return_pending};
        throw new Error("Unexpected service");
      }};
      document.body.append(card);
    });
    const extra=p.locator(".hw-extra"), button=action=>extra.locator(`[data-hw-boost="${action}"]`);
    // #1828: asking for extra hot water is a fold on the first page; the probes are on the details page.
    const page = async (sel) => { await p.locator(sel).click(); await p.locator("daikin-planner-card").evaluate(el => el.shadowRoot.querySelectorAll("details").forEach(d => { d.open = true; })); };
    await page('[data-dp-page="details"]');
    const probes=p.locator(".hw-tank");
    assert.match(await probes.locator('[data-tank-probe="top"]').textContent(), /Primary\s*40[.,]2 °C/);
    assert.match(await probes.locator('[data-tank-probe="lower"]').textContent(), /Second\s*47[.,]6 °C/);
    assert(await probes.evaluate(el => el.getBoundingClientRect().right <= innerWidth));
    if (process.env.DCM_TANK_PROBES_SCREENSHOT) {
      await p.locator(".hw-summary").screenshot({path:process.env.DCM_TANK_PROBES_SCREENSHOT, animations:"disabled"});
    }
    await p.setViewportSize({width:980,height:1024});
    await probes.waitFor();
    assert(await probes.evaluate(el => el.getBoundingClientRect().right <= innerWidth));
    await p.setViewportSize({width:390,height:980});
    await page('.dp-back');
    await button("request").focus();
    await p.keyboard.press("Enter");
    await button("cancel").waitFor();
    assert.match(await extra.innerText(), /Extra reheat scheduled/);
    await p.evaluate(()=>window.setStatus("scheduled"));
    assert.equal(await button("request").count(),0);
    if (process.env.DCM_HOT_WATER_QUEUE_SCREENSHOT) {
      await extra.screenshot({path:process.env.DCM_HOT_WATER_QUEUE_SCREENSHOT,animations:"disabled"});
    }
    await button("cancel").focus();
    await p.keyboard.press("Space");
    await p.waitForFunction(()=>document.querySelector("daikin-planner-card").shadowRoot.querySelector(".hw-extra-status").textContent === window.DaikinPlannerCard.parts.i18n.en.waterComfort.extraBoost.states.return_pending);
    assert.equal(await button("request").count(),0);
    await p.evaluate(()=>window.setStatus("cancelled"));
    assert.match(await extra.innerText(), /Request cancelled/);
    await p.evaluate(()=>window.setStatus("satisfied"));
    assert.match(await extra.innerText(), /Hot-water need covered/);
    await p.evaluate(()=>window.setStatus("expired"));
    assert.match(await extra.innerText(), /expired/i);
    await p.evaluate(()=>window.setStatus("idle",false));
    assert.equal(await button("request").isDisabled(), true);
    assert.deepEqual(await p.evaluate(()=>window.messages.map(({service,service_data})=>[service,service_data])), [
      ["request_dhw_boost",{entry_id:"entry-a",mode:"queue"}],
      ["cancel_dhw_boost",{entry_id:"entry-a",request_id:"request-1"}],
    ]);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth <= window.innerWidth));
    assert.deepEqual(errors,[]);
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
"""


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_hotwater_requests_can_be_queued_and_cancelled_with_keyboard():
    proc = subprocess.run(
        ["node", "-e", BROWSER], input=json.dumps([str(FRONT / f) for f in FILES]), capture_output=True,
        text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stderr
