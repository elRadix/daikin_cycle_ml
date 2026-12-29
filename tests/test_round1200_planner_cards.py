"""Fourth extended Planner UI audit: live evidence, weekly editor, dates and interaction."""

from __future__ import annotations

import json
import subprocess

from tests.test_652_planner_card import FILES, FRONT
from tests.test_1712_planner_tariff_display import _case

NODE = r"""
const fs=require("fs"),vm=require("vm"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8")),win={},reg={};
const ctx=vm.createContext({window:win,Intl,Date,JSON,console:{info(){}},HTMLElement:class{},
 customElements:{get:n=>reg[n],define:(n,c)=>reg[n]=c},document:{},setTimeout,clearTimeout,setInterval,clearInterval});
for(const f of D.files)vm.runInContext(fs.readFileSync(f,"utf8"),ctx);
const P=win.DaikinPlannerCardParts,M=P.model,T=P.i18n.en,L=P.words("en"),now=D.case.clock;
Date.now=()=>now*1000;
const PLAN="sensor.daikin_cycle_ml_plan",CV="sensor.daikin_cycle_ml_cycle_state",HW="sensor.daikin_cycle_ml_dhw_usage",CTL="sensor.daikin_cycle_ml_control",EM="sensor.daikin_cycle_ml_emhass";
const states=()=>({...JSON.parse(JSON.stringify(D.case)),connected:true,language:"en",user:{id:"u",is_admin:true},devices:{test:{config_entry_id:"e"}}});
const attrs=x=>x.states[PLAN].attributes;
function add(x,id,role,state,attributes={},device="test"){
 x.states[id]={state,attributes,last_updated:new Date(now*1000).toISOString()};
 x.entities[id]={platform:"daikin_cycle_ml",device_id:device,config_entry_id:"e",translation_key:role};
}
const model=(x,tab="today",clock=now,ui={})=>M.buildModel(x,{language:x.language},{tab,clock,...ui});
const failures=[], checks=[];
function check(n,fn,want=true){checks.push(n);try{const got=fn();assert.deepEqual(JSON.parse(JSON.stringify(got)??"null"),want)}catch(e){failures.push([n,e.message])}}
const mutate=(fn,test)=>{const x=states();fn(x);return test(x)};
const live=(state="running",raw={},patch={})=>{const x=states();add(x,CV,"cycle_state",state,{automation:{running:true,mode:"heating",defrost:false,room_c:21,room_setpoint_c:20,outdoor_c:6,...raw}});Object.assign(x.states[CV],patch);return x};
const lm=x=>model(x).today.live;
check("R1001 detector heating",()=>lm(live()).mode,2);
check("R1002 detector cooling",()=>lm(live("running",{mode:"cooling"})).mode,6);
check("R1003 detector hot water",()=>lm(live("running",{mode:"dhw"})).mode,3);
check("R1004 explicit defrost wins",()=>lm(live("running",{defrost:true})).mode,4);
check("R1005 idle detector agrees",()=>lm(live("idle",{running:false})).mode,5);
check("R1006 unknown mode not fabricated",()=>lm(live("running",{mode:"other"})).mode,7);
check("R1007 contradictory idle state and running flag",()=>lm(live("idle",{running:true})).mode,7);
check("R1008 stale report does not call unit idle",()=>lm(live("idle",{running:false},{last_updated:new Date((now-301)*1000).toISOString()})).mode,7);
check("R1009 future report beyond tolerance",()=>lm(live("running",{},{last_updated:new Date((now+61)*1000).toISOString()})).mode,7);
check("R1010 independent last_reported supersedes old last_updated",()=>lm(live("running",{},{last_reported:new Date(now*1000).toISOString(),last_updated:new Date((now-301)*1000).toISOString()})).mode,2);
function mapped(flag,state){let x=live();x.states[CV].attributes.entity_map={binary_sensor:{[flag]:"binary_sensor.flag"}};x.states["binary_sensor.flag"]={state};return x}
check("R1011 source stale flag withholds live",()=>lm(mapped("source_stale","on")).mode,7);
check("R1012 missing source-stale flag state withholds live",()=>lm(mapped("source_stale","unknown")).room,null);
check("R1013 source-stale off permits report",()=>lm(mapped("source_stale","off")).room,21);
check("R1014 actual DHW signal replaces heating",()=>lm(mapped("dhw_active","on")).mode,3);
check("R1015 actual reversal signal replaces heating",()=>lm(mapped("defrost_active","on")).mode,4);
check("R1016 malformed room numeric string not live measurement",()=>lm(live("running",{room_c:"21"})).room,null);
check("R1017 numeric zero outside temp preserved",()=>lm(live("running",{outdoor_c:0})).outdoor,0);
check("R1018 disconnected live target unavailable",()=>{const x=live();x.connected=false;return lm(x).target},null);
check("R1019 next live expiry anchored to report",()=>lm(live()).expires,now+300);
check("R1020 restored state must not act as a live measurement",()=>{const x=live();x.states[CV].attributes.restored=true;return lm(x).room},null);
const days=["monday","tuesday","wednesday","thursday","friday","saturday","sunday"];
function weekModel(opt={}){const x=states();x.user={id:"u",is_admin:false};const week={entity:"water_heater.tank",seen:"abc",reason:null,eco:true,eco_c:40,target_c:51,request:null,days:days.map(weekday=>({weekday,runs:[43200],eco:[],advice:null})),...opt};
 add(x,HW,"dhw_usage","ok",{tank_c:50,week_plan:week});return {...model(x,"water"),hw:x.states[HW],hwEntry:"e",waterClock:now};}
const wEl=(act,d={})=>({disabled:false,getAttribute:k=>k==="data-hw-week"?act:k==="data-entry"?"e":d[k]??null});
function fake(m=weekModel()){let calls=[];const card={_hass:m.hass,_m:m,_ui:{},isConnected:true,_draw(){this._m.weekPlan=this._ui.weekPlan;this._m.extraRun=this._ui.extraRun;},calls};card._hass.callWS=async r=>{calls.push(r);return {at:now}};return card;}
const tap=(c,act,d={})=>P.week.click(c,wEl(act,d));
const open=c=>tap(c,"open",{"data-day":"0"});
const edit=c=>{open(c);tap(c,"add");};
const out=c=>P.week.render(c._m);
const tick=async()=>{await Promise.resolve();await Promise.resolve();await Promise.resolve();await Promise.resolve();};
(async()=>{
check("R1021 schedule can be inspected without sending",()=>{const c=fake();open(c);return out(c).includes('aria-expanded="true"') && !c.calls.length});
check("R1022 nonadmin control-authorized user not preemptively forbidden",()=>{const c=fake();open(c);return out(c).includes('data-hw-week="add"')});
check("R1023 signed-out viewer cannot edit",()=>{const c=fake();c._m.hass.user=null;open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1024 offline viewer cannot edit",()=>{const c=fake();c._m.hass.connected=false;open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1025 unavailable tank schedule not writable",()=>{const c=fake();c._m.hw.state="unavailable";open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1026 missing installation entry not writable",()=>{const c=fake();c._m.hwEntry=null;open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1027 existing disabled schedule permits read-only",()=>{const c=fake(weekModel({reason:"off"}));open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1028 actual waiting schedule prevents overlapping edit",()=>{const c=fake(weekModel({request:{state:"wait",at:now}}));open(c);return out(c).includes('data-hw-week="add"')},false);
check("R1029 add opens draft not command",()=>{const c=fake();edit(c);return [c._ui.weekPlan.edit.change,c.calls.length]},["add",0]);
check("R1030 cancel drops draft",()=>{const c=fake();edit(c);tap(c,"cancel");return !!c._ui.weekPlan.edit},false);
check("R1031 move time increments within cap",()=>{const c=fake();open(c);tap(c,"move",{"data-time":"43200"});tap(c,"later");return c._ui.weekPlan.edit.time},45000);
check("R1032 existing eco mode preserved",()=>{const c=fake();c._m.hw.attributes.week_plan.days[0].eco=[43200];open(c);tap(c,"move",{"data-time":"43200"});return c._ui.weekPlan.edit.level},"eco");
check("R1033 same move without changed settings not offered for saving",()=>{const c=fake();open(c);tap(c,"move",{"data-time":"43200"});return out(c).includes('data-hw-week="send"')},false);
check("R1034 selecting more days remains draft",()=>{const c=fake();edit(c);tap(c,"also",{"data-day":"2"});return [c._ui.weekPlan.edit.days,c.calls.length]},[[0,2],0]);
check("R1035 selected additional day deselects",()=>{const c=fake();edit(c);tap(c,"also",{"data-day":"2"});tap(c,"also",{"data-day":"2"});return c._ui.weekPlan.edit.days},[0]);
check("R1036 stale draft not applied to another tank/entry",()=>{const c=fake();edit(c);c._m.hwEntry="other";return out(c).includes('data-hw-week="send"')},false);
check("R1037 stale draft not applied to another user",()=>{const c=fake();edit(c);c._m.hass.user={id:"v",is_admin:false};return out(c).includes('data-hw-week="send"')},false);
let c=fake();edit(c);tap(c,"send");c._hass.connected=false;await tick();check("R1038 queued click disconnect before websocket",()=>c.calls.length,0);
c=fake();edit(c);tap(c,"send");c._m.hwEntry="other";await tick();check("R1039 queued click entry swap before websocket",()=>c.calls.length,0);
c=fake();edit(c);tap(c,"send");await tick();check("R1040 valid scheduled request sends exact entry and revision",()=>[c.calls.length,c.calls[0]?.entry_id,c.calls[0]?.seen],[1,"e","abc"]);
c=fake();edit(c);tap(c,"send");c._m.hw.attributes.week_plan.seen="updated";await tick();check("R1041 revision swap before websocket refuses obsolete snapshot",()=>c.calls.length,0);
c=fake();edit(c);let resolve;c._hass.callWS=()=>new Promise(r=>resolve=r);tap(c,"send");await Promise.resolve();c._m.hwEntry="other";c._ui.weekPlan={open:3};resolve({at:now});await tick();check("R1042 late response cannot overwrite a different week draft",()=>c._ui.weekPlan.open,3);
c=fake();edit(c);tap(c,"send");tap(c,"send");await tick();check("R1043 double-submit sends only once",()=>c.calls.length,1);
c=fake();edit(c);c._m.hw.attributes.week_plan.request={state:"wait",at:now};tap(c,"send");await tick();check("R1044 already waiting response blocks stale send click",()=>c.calls.length,0);
c=fake();edit(c);tap(c,"send");await tick();check("R1045 request awaiting not labelled device confirmation",()=>out(c).includes(P.week.WORDS.en.state.wait));
check("R1046 week localized weekdays with aria-label",()=>{const c=fake();c._m.lang="nl";return out(c).includes("maandag")});
check("R1047 week rows retain seven day controls",()=>{const c=fake();return (out(c).match(/data-hw-week="open"/g)||[]).length},7);
check("R1048 week advice-only watch cannot be applied",()=>{const m=weekModel();m.hw.attributes.week_plan.days[0].advice={kind:"watch",time_s:3600};const c=fake(m);open(c);return out(c).includes('data-hw-week="take"')},false);
check("R1049 incompatible additional day not sent as subset",()=>{const c=fake();edit(c);tap(c,"also",{"data-day":"2"});c._m.hw.attributes.week_plan.days[2].runs.push(c._ui.weekPlan.edit.time);tap(c,"send");return [c.calls.length,c._ui.weekPlan.error]},[0,"overlap"]);
check("R1050 no request from missing schedule owner",()=>{const c=fake(weekModel({entity:null}));open(c);return out(c).includes('data-hw-week="add"')},false);
// Health sensor inputs: distinguish cached snapshot, actual state and registry permission.
function healthInput(kind="room"){const x=states(),id=kind==="room"?"sensor.room":"input_number.target";
 x.states[id]={state:"21",attributes:{unit_of_measurement:"°C"}};x.entities[id]={platform:kind==="room"?"mqtt":"input_number",id:"reg"};
 attrs(x).planner_health={[kind]:{entity:id,status:"available",reported_ts:now-5,expires_ts:now+120,...kind==="target"?{static:true,static_value_c:21}:{}}};
 return {x,id,kind};}
function hr(f,t=now){return P.health.model(model(f.x,"today",t)).rows.find(r=>r.kind===f.kind);}
check("R1051 room valid freshness",()=>hr(healthInput()).status,"available");
check("R1052 room removed visible state",()=>{const f=healthInput();delete f.x.states[f.id];return hr(f).status},"missing");
check("R1053 disabled registry sensor retained state",()=>{const f=healthInput();f.x.entities[f.id].disabled_by="user";return hr(f).status},"missing");
check("R1054 selected target disabled registry retained state",()=>{const f=healthInput("target");f.x.entities[f.id].disabled_by="user";return hr(f).status},"missing");
check("R1055 restored room reading is not available",()=>{const f=healthInput();f.x.states[f.id].attributes.restored=true;return hr(f).status},"missing");
check("R1056 wrong unit invalidates room measurement",()=>{const f=healthInput();f.x.states[f.id].attributes.unit_of_measurement="kWh";return hr(f).reason},"invalid_temperature");
check("R1057 Fahrenheit room reading admitted after conversion",()=>{const f=healthInput();f.x.states[f.id]={state:"70",attributes:{unit_of_measurement:"°F"}};return hr(f).status},"available");
check("R1058 Kelvin converted independently",()=>{const f=healthInput();f.x.states[f.id]={state:"294.15",attributes:{unit_of_measurement:"K"}};return hr(f).status},"available");
check("R1059 static target drift from snapshot",()=>{const f=healthInput("target");f.x.states[f.id].state="22";return hr(f).status},"partial");
check("R1060 static target wrong registry platform",()=>{const f=healthInput("target");f.x.entities[f.id].platform="mqtt";return hr(f).status},"partial");
check("R1061 static local target does not expire on calm sensor",()=>hr(healthInput("target"),now+121).status,"available");
check("R1062 live sensor expiry not a fault",()=>hr(healthInput(),now+121).status,"unconfirmed");
check("R1063 invalid timestamp proof not fabricated",()=>{const f=healthInput();delete attrs(f.x).planner_health.room.expires_ts;return hr(f).status},"unknown");
check("R1064 already expired plan supersedes live source",()=>hr(healthInput(),now+4000).status,"stale");
check("R1065 optional solar not treated as missing input",()=>mutate(x=>attrs(x).planner_health={pv:{configured:false}},x=>P.health.model(model(x)).rows.find(r=>r.kind==="pv").status),"optional");
check("R1066 storage learning distinguishes false from unknown",()=>mutate(x=>attrs(x).planner_health={learning:{capacity_ready:false}},x=>P.health.model(model(x)).rows.find(r=>r.kind==="storage").status),"learning");
check("R1067 storage nights negative not admitted",()=>mutate(x=>attrs(x).planner_health={learning:{nights:-1}},x=>P.health.model(model(x)).rows.find(r=>r.kind==="storage").nights),null);
check("R1068 price coverage duplicate slots not counted twice",()=>mutate(x=>{let a=attrs(x);a.price.push({...a.price.at(-1)});},x=>P.health.model(model(x)).rows.find(r=>r.kind==="price").count),10);
check("R1069 yesterday price row not live forecast evidence",()=>mutate(x=>{let a=attrs(x);a.price_evidence.verified_price_ts=[a.start];},x=>P.health.model(model(x)).rows.find(r=>r.kind==="price").count),0);
check("R1070 explicit stale input does not certify price coverage",()=>mutate(x=>attrs(x).input_freshness={price:{status:"stale"}},x=>P.health.model(model(x)).rows.find(r=>r.kind==="price").status),"stale");
// Civil calendar log grouping and safe display of boundary events.
const epoch=s=>Date.parse(s)/1000;
const logModel=(t,ts)=>{const m=model(states(),"advice",t);m.lang="en";m.hass.config.time_zone="Europe/Brussels";m.hhmm=M.clock(m.hass,"en");m.notifications=[];m.advice=[];m.adviceView={kind:"",status:""};const old=P.views.adviceItems;P.views.adviceItems=()=>({items:[{ts,key:"x",type:"advice",title:"MARKER",body:"",feature:"smart_hot_water",status:"x"}],filters:"",none:"",pages:"",caption:""});const html=P.pages.log(m);P.views.adviceItems=old;return html;};
check("R1071 spring DST yesterday civil date",()=>logModel(epoch("2026-03-29T22:05Z"),epoch("2026-03-29T08:00Z")).includes('>'+L.yesterday+'</h3>'));
check("R1072 autumn DST yesterday civil date",()=>logModel(epoch("2026-10-25T22:05Z"),epoch("2026-10-24T08:00Z")).includes('>'+L.yesterday+'</h3>'));
check("R1073 ordinary previous-day grouping",()=>logModel(epoch("2026-12-28T15:00Z"),epoch("2026-12-27T15:00Z")).includes('>'+L.yesterday+'</h3>'));
check("R1074 future log records are not shown as today's history",()=>logModel(now,now+3600).includes("MARKER"),false);
check("R1075 old log records retained",()=>logModel(now,now-7*86400).includes("MARKER"));
check("R1076 selected hour price and weather data use same slot timestamp",()=>{let x=states(),a=attrs(x);a.t_out=[{ts:a.price[13].ts,v:5,src:"forecast"}];let m=model(x,"today",now,{hour:13});return m.hour.rows.some(r=>r[0]===T.hv.t_out)});
check("R1077 hour detail fallback when no price row",()=>{const tl=M.timeline({start:now,end:now+3600,now,price:[],t_out:[{ts:now,v:6,src:"forecast"}]});return M.hourView(tl,0,{},T,M.clock(states(),"en"),M.money(states(),"en"),"en").rows.length},1);
check("R1078 negative price is signed not silently absolute",()=>{let x=states();attrs(x).price[13].v=-0.1;return model(x).tl.price[13].v},-0.1);
check("R1079 today displayed measurement avoids future running evidence",()=>{const m=model(states()),tl={start:now-3600,end:now+3600,now,solar:[],runs:[{start:now+120,end:now+300,mode:"dhw"}]};return P.day.strip(m,tl,[],true).includes(L.water+" ·")},false);
check("R1080 proposal deadline equal to now excluded from future list",()=>{const m=model(states());P.plan.prepare(m,m.planAttributes,{});return P.day.events(m,[{kind:"preheat",start:now-120,end:now}],false).length},0);
// Layout and shared UI semantics without rendering actual hardware.
check("R1081 expanded fold explicit user false overrides default open",()=>P.look.fold({folds:new Map([["x",false]])},"x","Title","","body",true).includes('data-dp-fold="x" open'),false);
check("R1082 fold remembers explicit true",()=>P.look.fold({folds:new Map([["x",true]])},"x","Title","","body").includes('data-dp-fold="x" open'));
check("R1083 empty fold omitted",()=>P.look.fold({},"x","Title","",""),"");
check("R1084 segmented control disabled explanation",()=>P.look.seg("Days",[["data-day=tomorrow","Tomorrow",false,"Missing forecast"]]).includes('disabled title="Missing forecast"'));
check("R1085 selected segmented state announced",()=>P.look.seg("Days",[["data-day=today","Today",true]]).includes('aria-pressed="true"'));
check("R1086 service button explicitly non-submit",()=>P.look.more("data-x","More").includes('type="button"'));
check("R1087 icon decorative for screen reader",()=>P.look.icon("rain").includes('aria-hidden="true"'));
check("R1088 unknown icon safe fallback",()=>P.look.icon("unknown")===P.look.icon("ok"));
check("R1089 table invalid text escaped",()=>P.look.table([["<script>","x"]]).includes("<script>"),false);
check("R1090 return navigation has accessible label",()=>P.look.back("data-x","Page","Back").includes('aria-label="Page · Back"'));
check("R1091 plan forecast normalization excludes naive time",()=>P.plan.normalize([{datetime:"2026-12-28T12:00",temperature:12}],"°C").length,0);
check("R1092 forecast duplicates excluded",()=>P.plan.normalize([{datetime:"2026-12-28T12:00Z",temperature:12},{datetime:"2026-12-28T12:00Z",temperature:13}],"°C").length,0);
check("R1093 forecast Fahrenheit conversion",()=>P.plan.normalize([{datetime:"2026-12-28T12:00Z",temperature:50}],"°F")[0].temperature,10);
check("R1094 invalid rain probability not presented",()=>P.plan.normalize([{datetime:"2026-12-28T12:00Z",precipitation_probability:200}],"°C")[0].rain,null);
check("R1095 unrecognized condition withheld",()=>P.plan.normalize([{datetime:"2026-12-28T12:00Z",condition:"<script>"}],"°C")[0].condition,null);
check("R1096 EMHASS configured false does not advertise connector",()=>M.emhassBridge({states:{em:{state:"ok",attributes:{bridge:{status:"captured"},bridge_configured:false}}}},{emhass:"em"}),null);
check("R1097 EMHASS restored bridge not treated as live",()=>M.emhassBridge({states:{em:{state:"ok",attributes:{bridge:{status:"captured"},restored:true}}}},{emhass:"em"}),null);
check("R1098 native tank target on unavailable entity not writable",()=>{const m=weekModel();m.hw.state="unavailable";m.hw.attributes.tank_target={entity:"number.target",route:"espaltherma",by:"set",target_c:51,min:45,max:60,step:1};return P.target.render(m).includes('data-hw-target="set"')},false);
check("R1099 native tank target readback pending not confirmed without receipt",()=>{const m=weekModel();m.hw.attributes.tank_target={entity:"number.target",route:"espaltherma",by:"set",target_c:51,min:45,max:60,step:1,request:{state:"wait",at:now}};return P.target.render(m).includes(P.target.WORDS.en.wait)});
check("R1100 scope mismatch bridge mapping not visible",()=>{const x=states();add(x,EM,"emhass","ok",{bridge:{status:"captured",mapping:{entry_id:"other"}}});return M.emhassBridge(x,{emhass:EM,plan:PLAN})},null);
// Concurrent #1905 feature reconciliation: one-off and weekly mutations share a schedule.
const one=(card,level="eco",entry="e")=>P.week.click(card,{disabled:false,getAttribute:k=>k==="data-hw-once"?level:k==="data-entry"?entry:null});
const extra=card=>P.week.once(card._m);
check("merge once unsigned viewer cannot start",()=>{const c=fake();c._m.hass.user=null;one(c);return [extra(c).includes('disabled'),!!c._ui.extraRun]},[true,false]);
check("merge once unavailable tank cannot start",()=>{const c=fake();c._m.hw.state="unavailable";one(c);return [extra(c).includes('disabled'),!!c._ui.extraRun]},[true,false]);
check("merge once wrong entry rejected",()=>{const c=fake();one(c,"eco","other");return !!c._ui.extraRun},false);
c=fake();one(c);await tick();check("merge valid one-off preserves explicit level, entry, entity and revision",()=>c.calls,[{type:"daikin_cycle_ml/hot_water_once",entry_id:"e",entity:"water_heater.tank",seen:"abc",level:"eco"}]);
check("merge once success remains waiting for source readback",()=>extra(c).includes(P.week.WORDS.en.state.wait));
c=fake();one(c);c._hass.connected=false;await tick();check("merge once disconnected before sending",()=>c.calls.length,0);
c=fake();one(c);c._m.hwEntry="other";await tick();check("merge once entry swapped before sending",()=>c.calls.length,0);
c=fake();one(c);c._m.hw.attributes.week_plan.seen="updated";await tick();check("merge once revision swapped before sending",()=>c.calls.length,0);
c=fake();one(c);one(c);await tick();check("merge repeated once click sends only once",()=>c.calls.length,1);
c=fake();let finish;c._hass.callWS=()=>new Promise(r=>finish=r);one(c);await Promise.resolve();c._m.hwEntry="other";c._ui.extraRun={sent:42};finish({at:now});await tick();check("merge late one-off response cannot overwrite newer entry",()=>c._ui.extraRun.sent,42);
c=fake();edit(c);tap(c,"send");one(c);await tick();check("merge weekly write blocks concurrent extra run",()=>c.calls.map(x=>x.type),["daikin_cycle_ml/hot_water_week"]);
c=fake();edit(c);one(c);tap(c,"send");await tick();check("merge extra run blocks concurrent weekly write",()=>c.calls.map(x=>x.type),["daikin_cycle_ml/hot_water_once"]);
c=fake(weekModel({request:{state:"wait",change:"once",at:now}}));one(c);open(c);check("merge backend pending blocks both weekly and one-off commands",()=>[!!c._ui.extraRun,out(c).includes('data-hw-week="add"'),extra(c).includes('data-hw-once=')],[false,false,false]);
check("merge active extra run hides weekly edit",()=>{const c=fake(weekModel({once:{start_ts:now,end_ts:now+3600,level:"eco"}}));open(c);return out(c).includes('data-hw-week="add"')},false);
c=fake(weekModel({eco:false}));one(c,"eco");await tick();check("merge invalid Eco route does not send",()=>c.calls.length,0);
c=fake(weekModel({eco:false}));one(c,"");await tick();check("merge no Eco route sends no synthetic level",()=>c.calls[0]?.level,null);
c=fake();one(c);await tick();c._m.hass.user={id:"other",is_admin:false};check("merge stale one-off feedback does not cross user scope",()=>extra(c).includes(P.week.WORDS.en.state.wait),false);
if(checks.length!==117)failures.push(["contract count",String(checks.length)]);
if(failures.length){console.error(JSON.stringify(failures));process.exitCode=1}
})().catch(err=>{console.error(err);process.exitCode=1});
"""


def test_planner_card_interaction_contracts() -> None:
    result = subprocess.run(
        ["node", "-e", NODE],
        input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": _case("en")}),
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
