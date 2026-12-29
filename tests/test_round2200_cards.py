"""Fresh card contracts on exact beta: incomplete evidence, scoping and rendered values."""
from __future__ import annotations

import json
import subprocess

from tests.test_467_performance_card import FILES as PERFORMANCE_FILES
from tests.test_652_planner_card import FILES, FRONT
from tests.test_1712_planner_tariff_display import _case
from tests.test_efficiency_native_card import ORDER

NODE = r"""
const fs=require("fs"),vm=require("vm"),assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8")),win={},reg={};
const ctx=vm.createContext({window:win,Intl,Date,JSON,console:{info(){}},HTMLElement:class{},CustomEvent:class{},
 customElements:{get:n=>reg[n],define:(n,c)=>reg[n]=c},document:{},setTimeout,clearTimeout,setInterval,clearInterval});
for(const f of D.files)vm.runInContext(fs.readFileSync(f,"utf8"),ctx);
const P=win.DaikinPlannerCardParts,M=P.model,T=P.i18n.en,L=P.words("en"),R=win.DaikinReportsCardParts;
const B=win.DaikinBuildingCardParts.model,E=win.DaikinEfficiencyCardParts.data,F=win.DaikinPerformanceCardParts.model,Y=win.DaikinDailySummaryCard;
const now=D.case.clock;
Date.now=()=>now*1000;
const plan="sensor.daikin_cycle_ml_plan", water="sensor.daikin_cycle_ml_dhw_usage";
const h=()=>({...JSON.parse(JSON.stringify(D.case)),connected:true,language:"en",user:{id:"u",is_admin:true},devices:{test:{config_entry_id:"e"}}});
const model=(x=h(),tab="today",clock=now,ui={})=>M.buildModel(x,{language:x.language},{tab,clock,...ui});
const result=[];
function check(name,fn,want=true){ const id="R"+(1801+result.length);try{const got=fn();assert.deepEqual(JSON.parse(JSON.stringify(got)??"null"),want);result.push([id,name,true]);}catch(e){result.push([id,name,false,e.message]);}}
const W=()=>({mode:"advice",estimated:true,status:"low",reason:"reserve_low",as_of:now,tank_sample_ts:now,tank_c:20,reserve_level:"low",scheduled_reheat:{start_ts:now+1800,end_ts:now+2400,as_of:now,target_c:51}});
function comfort(change=()=>{},clock=now,state="ok",extra={},hass=h()){let a=W();change(a);return P.water.comfortAdvice({state,attributes:{comfort_plan:a,...extra}},T.waterComfort,hass,"en",clock);}
const second=(a,temp,ts=now)=>a.second_probe_display={temp_c:temp,reported_ts:ts};
const warn=c=>P.day.emptyTank({lang:"en",tabs:["water"],hhmm:n=>"T"+n,tl:{end:now+7200},today:{live:{mode:5}},waterComfort:c});
check("fresh warm companion excludes whole-tank empty claim",()=>warn(comfort(a=>second(a,46))),"");
check("warm companion ages before fresh lower measurement",()=>warn(comfort(a=>second(a,46,now-301))),"");
check("cold but stale companion cannot certify current whole-tank contents",()=>warn(comfort(a=>second(a,25,now-301))),"");
check("companion unavailable with explicit display provenance",()=>warn(comfort(a=>second(a,null))),"");
check("companion in future not current proof",()=>warn(comfort(a=>second(a,46,now+1))),"");
check("companion has invalid reported timestamp",()=>warn(comfort(a=>second(a,46,null))),"");
check("companion temperature unavailable despite timestamp",()=>warn(comfort(a=>second(a,110))),"");
check("confirmed dual sensors both cold",()=>warn(comfort(a=>second(a,34))).includes(L.tank_empty));
check("companion reaches exact shower threshold",()=>warn(comfort(a=>second(a,35))),"");
check("primary reaches exact shower threshold",()=>warn(comfort(a=>{a.tank_c=35;second(a,25)})),"");
check("true single-probe cold tank retains warning",()=>warn(comfort()).includes(L.tank_empty));
check("upper recovers after stale episode",()=>{const a=comfort(x=>second(x,46,now-301)),b=comfort(x=>second(x,46));return [warn(a),warn(b)]},["",""]);
check("upper recovers cold after stale episode",()=>{const a=comfort(x=>second(x,25,now-301)),b=comfort(x=>second(x,25));return [warn(a),warn(b).includes(L.tank_empty)]},["",true]);
check("upper temperature remains readable as older observation",()=>comfort(a=>second(a,46,now-301)).secondProbe.temperature,"46.0 °C");
check("upper report marked stale independently",()=>comfort(a=>second(a,46,now-301)).secondProbe.current,false);
check("upper report expiry precedes primary",()=>comfort(a=>second(a,46,now-240)).expires,now+60);
check("Fahrenheit display does not change Celsius threshold",()=>{let x=h();x.config.unit_system={temperature:"°F"};const c=comfort(a=>second(a,36),now,"ok",{},x);return [warn(c),c.secondProbe.temperature]},["","96.8 °F"]);
check("definitely heating tank suppresses redundant warning",()=>warn(comfort(a=>a.heating=true)),"");
check("actual native schedule expired at six-hour boundary",()=>comfort(a=>a.scheduled_reheat.as_of=now-21600).normal,null);
check("native schedule with unknown source cannot certify upcoming run",()=>comfort(()=>{},now,"unknown").normal,null);
check("native schedule with unknown source cannot certify overlap",()=>comfort(()=>{},now,"unknown").normalWindow,null);
check("restored tank snapshot does not report a live measurement",()=>comfort(()=>{},now,"ok",{restored:true}).tankC,null);
check("restored tank does not certify fresh schedule",()=>comfort(()=>{},now,"ok",{restored:true}).normal,null);
check("restored companion is not live",()=>comfort(a=>second(a,46),now,"ok",{restored:true}).secondProbe.current,false);
check("restored snapshot may still show explicitly historic primary",()=>!!comfort(()=>{},now,"ok",{restored:true}).history);
check("future native schedule snapshot rejected",()=>comfort(a=>a.scheduled_reheat.as_of=now+1).normal,null);
check("future normal event must not show already-active window",()=>comfort(a=>a.scheduled_reheat.end_ts=now+1000).normalWindow,null);
check("invalid native target not promoted as a number",()=>comfort(a=>a.scheduled_reheat.target_c=100).normal.target,null);
check("normal next scheduled start exactly now belongs to interval, not upcoming",()=>{const c=comfort(a=>a.scheduled_reheat.start_ts=now);return [c.normal,c.normalWindow.start]},[null,now]);
check("schedule end exactly now no longer overlaps",()=>comfort(a=>{a.scheduled_reheat.start_ts=now-600;a.scheduled_reheat.end_ts=now}).normalWindow,null);
check("stale lower independently suppresses whole-tank warning",()=>warn(comfort(a=>{a.tank_sample_ts=now-301;second(a,25)})),"");
check("lower missing reading with fresh upper does not fabricate temperature",()=>comfort(a=>{a.tank_c=null;second(a,45)}).tankC,null);
check("unsupported status not a comfort model",()=>comfort(a=>a.status="surprise"),null);
check("unestimated advice not accepted as model",()=>comfort(a=>a.estimated=false),null);
check("future draw should be omitted on disconnected source",()=>{const x=h();x.connected=false;return comfort(()=>{},now,"ok",{learning_v2:{next:{ts:now+500}}},x).nextDraw},null);
check("heating activity unknown vs false distinct",()=>{const a=comfort(x=>x.heating=null),b=comfort(x=>x.heating=false);return [a.activity,b.activity]},[null,false]);

const renderReport=(fn,whole=8,lang="en",currency="EUR",days=4)=>{
 const f=(v,d)=>new Intl.NumberFormat(lang,{minimumFractionDigits:d,maximumFractionDigits:d}).format(v);
 const html=R.render.savings({T:R.i18n[lang],lang,currency,days:[],ptype:"month",sv:{days:[],base:null,since:null,period:{days,saved_kwh:whole,saved_pct:2,confidence:"low",functions:fn}}},f);
 const table=/<table data-sv="split">(.*?)<\/table>/s.exec(html)?.[1];
 return table? [...table.matchAll(/text-align:end;font-weight:600">([^<]+)<\/td>/g)].map(m=>m[1].replace(/\u00a0/g," ")):null;
};
const priced=(delta,ext={})=>({kwh:10,price_paid:.25,currency:"EUR",cost_delta:delta,...ext});
check("complete function ledger replaces price-average estimate",()=>renderReport(priced(4)),["€4.00 · 10.0 kWh","-€2.00 · -2.0 kWh","€2.00 · 8.0 kWh"]);
check("complete signed function loss independent of energy saving",()=>renderReport(priced(-3)),["-€3.00 · 10.0 kWh","€5.00 · -2.0 kWh","€2.00 · 8.0 kWh"]);
check("exact zero cost ledger is not absent",()=>renderReport(priced(0)),["€0.00 · 10.0 kWh","€2.00 · -2.0 kWh","€2.00 · 8.0 kWh"]);
check("reported unknown function cost does not become average",()=>renderReport(priced(null)),["10.0 kWh","-2.0 kWh","8.0 kWh"]);
check("reported malformed function cost does not become average",()=>renderReport(priced("4")),["10.0 kWh","-2.0 kWh","8.0 kWh"]);
check("missing overall price cannot calculate residual",()=>renderReport(priced(4,{price_paid:null})),["10.0 kWh","-2.0 kWh","8.0 kWh"]);
check("legacy report still uses price average",()=>renderReport({kwh:10,price_paid:.25,currency:"EUR"}),["€2.50 · 10.0 kWh","-€0.50 · -2.0 kWh","€2.00 · 8.0 kWh"]);
check("other currency cannot authorize priced split",()=>renderReport(priced(4,{currency:"GBP"})),["10.0 kWh","-2.0 kWh","8.0 kWh"]);
check("same currency with negative price shows signed cost",()=>renderReport(priced(-4,{price_paid:-.25})),["-€4.00 · 10.0 kWh","€2.00 · -2.0 kWh","-€2.00 · 8.0 kWh"]);
check("zero average price retains independent ledger amount",()=>renderReport(priced(4,{price_paid:0})),["€4.00 · 10.0 kWh","-€4.00 · -2.0 kWh","€0.00 · 8.0 kWh"]);
check("negative function kWh and positive function money survive",()=>renderReport(priced(3,{kwh:-5})),["€3.00 · -5.0 kWh","-€1.00 · 13.0 kWh","€2.00 · 8.0 kWh"]);
check("unjudged period has no residual table",()=>renderReport(priced(4),8,"en","EUR",0),null);
check("unknown whole period energy has no residual table",()=>renderReport(priced(4),null),null);
check("unknown function energy has no residual table",()=>renderReport(priced(4,{kwh:null})),null);
check("Dutch ledger decimal comma and signed outside row",()=>renderReport(priced(4),8,"nl"),["€ 4,00 · 10,0 kWh","€ -2,00 · -2,0 kWh","€ 2,00 · 8,0 kWh"]);
check("German ledger decimal comma and suffix currency",()=>renderReport(priced(4),8,"de"),["4,00 € · 10,0 kWh","-2,00 € · -2,0 kWh","2,00 € · 8,0 kWh"]);
check("Polish PLN ledger remains PLN",()=>renderReport(priced(4,{currency:"PLN"}),8,"pl","PLN"),["4,00 zł · 10,0 kWh","-2,00 zł · -2,0 kWh","2,00 zł · 8,0 kWh"]);
check("cost rounds cents first, residual reconciles them",()=>renderReport(priced(3.567,{kwh:10.04,price_paid:.2547}),8.14),["€3.57 · 10.0 kWh","-€1.51 · -1.9 kWh","€2.06 · 8.1 kWh"]);
check("legacy missing tariff stays electricity-only",()=>renderReport({kwh:10,currency:"EUR"}),["10.0 kWh","-2.0 kWh","8.0 kWh"]);
check("missing function payload means no attribution",()=>renderReport(null),null);
check("zero whole kWh still reconciles positive function amount",()=>renderReport(priced(4),0),["€4.00 · 10.0 kWh","-€4.00 · -10.0 kWh","€0.00 · 0.0 kWh"]);

const cards=[["Planner",M,"plan"],["Building",B,"building_heat_loss"],["Efficiency",E,"thermal_power_live"],["Performance",F,"thermal_power_live"],["Daily Summary",Y,"daily_summary_recent"],["Reports",R.model,"last_month_report"]];
function regCase(role,secondRole,opts={}){
 const id="sensor.a_daikin_cycle_ml_"+role,j="sensor.b_daikin_cycle_ml_"+role,k="sensor.a_daikin_cycle_ml_"+secondRole;
 const states={[id]:{state:"1"},[j]:{state:"2"},[k]:{state:"3"}};
 const ents={[id]:{platform:"daikin_cycle_ml",device_id:"a",translation_key:role,...opts},
   [j]:{platform:"daikin_cycle_ml",device_id:"b",translation_key:role},
   [k]:{platform:"daikin_cycle_ml",device_id:"a",translation_key:secondRole}};
 return {x:{states,entities:ents},id,j,k};
}
for(const [name,C,role] of cards){
 const secondRole=Object.keys(C.SUFFIX).find(k=>k!==role&&!k.endsWith("_active")&&k!=="compressor_running");
 check(name+" selected disabled primary is not used",()=>{const {x}=regCase(role,secondRole,{disabled_by:"user"});return C.resolveEntities(x,{device_id:"a"})[role]},null);
 check(name+" disabled old primary yields to active same-device replacement",()=>{const {x,id}=regCase(role,secondRole,{disabled_by:"integration"});x.states["sensor.a_renamed"]={state:"7"};x.entities["sensor.a_renamed"]={...x.entities[id],disabled_by:null};return C.resolveEntities(x,{device_id:"a"})[role]},"sensor.a_renamed");
 check(name+" disabled registry primary not revived by suffix fallback",()=>{const {x,id}=regCase(role,secondRole,{disabled_by:"user",device_id:null});delete x.entities[Object.keys(x.entities)[1]];delete x.states[Object.keys(x.states)[1]];delete x.entities[Object.keys(x.entities)[1]];delete x.states[Object.keys(x.states)[1]];return C.resolveEntities(x,{})[role]},null);
 check(name+" entity from another platform not used as known DCM role",()=>{const {x,id}=regCase(role,secondRole,{platform:"mqtt"});return C.resolveEntities(x,{device_id:"a"})[role]},null);
 check(name+" explicit other device chooses that device",()=>{const {x,j}=regCase(role,secondRole);return C.resolveEntities(x,{device_id:"b"})[role]===j});
 check(name+" registry rename on same selected device resolves",()=>{const {x,id}=regCase(role,secondRole);x.entities["sensor.new_name"]=x.entities[id];x.states["sensor.new_name"]=x.states[id];delete x.entities[id];delete x.states[id];return C.resolveEntities(x,{device_id:"a"})[role]},"sensor.new_name");
 check(name+" missing selected device does not silently choose another",()=>{const {x}=regCase(role,secondRole);return C.resolveEntities(x,{device_id:"missing"})[role]},null);
}
const baseModel=()=>{const m=model();P.plan.prepare(m,m.planAttributes,{});return m;};
const tl={start:now-3600,end:now+3600,now,solar:[],runs:[]};
const bare=(rows,runs)=>P.day.strip(baseModel(),{...tl,runs},rows,true);
const slot=(kind,start,end,more={})=>({kind,start,end,...more});
const countPlan=s=>(s.match(/<rect class="plan"/g)||[]).length;
check("expired DHW recommendation absent from strip",()=>countPlan(bare([slot("dhw_reheat",now-1000,now+200)],[])),0);
check("incomplete inputs cannot draw DHW run as planned",()=>countPlan(bare([slot("dhw_reheat",now+100,now+300,{inputsExpired:true})],[])),0);
check("tomorrow's native run cannot draw in today's chart",()=>countPlan(bare([slot("scheduled",now+4000,null)],[])),0);
check("tomorrow's forecast cannot draw in today's chart",()=>countPlan(bare([slot("dhw_reheat",now+4000,now+5000)],[])),0);
check("today's confirmed future native event shown",()=>countPlan(bare([slot("scheduled",now+1800,null)],[])),1);
check("ongoing native schedule remains scheduled marker",()=>countPlan(bare([slot("scheduled",now-1500,now+300)],[])),1);
check("last hour marker at day end does not extend beyond strip width",()=>{const s=bare([slot("scheduled",tl.end-60,null)],[]);const m=/<rect class="plan" x="([^"]+)" y="99" width="([^"]+)"/.exec(s);return Number(m[1])+Number(m[2])<=348});
check("past observed heating clips to chart end",()=>{const s=bare([], [{mode:"heating",start:now-600,end:now+4000}]);return s.includes("Heating ·")});
check("future observed water never draws an actual run",()=>bare([], [{mode:"dhw",start:now+1,end:now+100}]).includes("Hot water ·"),false);
check("previous-day observed run ending before chart absent",()=>bare([], [{mode:"cooling",start:tl.start-500,end:tl.start}]).includes("Cooling ·"),false);
const dayEvents=rows=>P.day.events(baseModel(),rows,false);
check("expired DHW suggestion not listed even during predicted run",()=>dayEvents([slot("dhw_reheat",now-60,now+120)]).length,0);
check("scheduled event active during native interval listed",()=>dayEvents([slot("scheduled",now-60,now+120)]).length,1);
check("suggestion with stale input not listed",()=>dayEvents([slot("preheat",now+60,now+120,{inputsExpired:true})]).length,0);
check("passed instantaneous native marker absent",()=>dayEvents([slot("scheduled",now-60,null)]).length,0);
check("future events sorted by actual time",()=>dayEvents([slot("scheduled",now+180,null),slot("scheduled",now+60,null)]).map(x=>x.ts),[now+60,now+180]);
check("sub-minute proposal deadline not rounded up",()=>P.day.planEnds(baseModel(),slot("preheat",now-1,now+59)),"");
check("DHW deadline uses start not predicted end",()=>P.day.planEnds(baseModel(),slot("dhw_reheat",now-1,now+900)),"");
check("preheat deadline during active window remains future",()=>!!P.day.planEnds(baseModel(),slot("preheat",now-1,now+900)));
check("24-hour graph labels civil endpoint and no NaN",()=>{const m=baseModel();return !/NaN|Infinity/.test(P.day.strip(m,m.tl,[],true))});
check("unknown kind cannot masquerade as confirmed DHW",()=>countPlan(bare([slot("weird",now+100,now+300)],[])),0);

const s=P.settings,S=s.I18N.en,field=(kind,more={})=>({key:"x",kind,set:true,value:"a",...more});
const error=(f,v,hh=h())=>!!s.invalid(f,v,hh,S,"en");
check("disabled sensor not selectable in settings even while old state retained",()=>{const x=h();x.states["sensor.a"]={state:"21"};x.entities["sensor.a"]={disabled_by:"user"};return error(field("entity",{domain:"sensor"}),"sensor.a",x)});
check("valid existing notification service not misidentified as missing entity",()=>{const x=h();x.services={notify:{abc:{}}};return error(field("entity",{domain:"notify"}),"notify.abc",x)},false);
check("unsupported notification action rejected",()=>error(field("entity",{domain:"notify"}),"notify.missing"));
check("domain mismatch weather vs sensor refused",()=>error(field("entity",{domain:"weather"}),"sensor.a"));
check("valid numeric zero is explicit setting",()=>s.changes([field("number",{value:2,default:1})],{x:"0"}),{x:0});
check("negative signed temperature threshold preserved",()=>s.changes([field("number",{value:1,default:0})],{x:"-7.5"}),{x:-7.5});
check("non-finite draft never sent as setting",()=>s.changes([field("number",{value:2,default:0})],{x:"Infinity"}),{});
check("entity deletion maps explicitly to null",()=>s.changes([field("entity",{value:"sensor.x"})],{x:""}),{x:null});
check("switch disabled is represented as off",()=>s.changes([field("switch",{value:"on"})],{x:"off"}),{x:"off"});
check("many reset becomes none not a missing value",()=>s.changes([field("many",{value:"a,b"})],{x:""}),{x:"none"});
check("invalid enum value cannot pass validation",()=>error(field("select",{options:["a","b"]}),"c"));
check("valid enum value passes validation",()=>error(field("select",{options:["a","b"]}),"b"),false);
check("numeric value at exact lower boundary accepted",()=>error(field("number",{min:-10,max:5,step:0.5}),"-10"),false);
check("negative value outside field bound rejected",()=>error(field("number",{min:-10,max:5,step:0.5}),"-10.5"));
check("valid decimal step from negative minimum",()=>error(field("number",{min:-10,max:5,step:0.5}),"-7.5"),false);
check("readback cannot use missing setting field",()=>s.applied([], {x:4}),false);
check("readback string numeric equivalent accepted",()=>s.applied([field("number",{value:"4"})],{x:4}));
check("readback if different must not be called saved",()=>s.applied([field("number",{value:"3"})],{x:4}),false);
check("readback empty multiselect means explicit none",()=>s.applied([field("many",{value:""})],{x:"none"}));
check("readback multiselect order not silently changed",()=>s.applied([field("many",{value:"a,b"})],{x:"b,a"}),false);
check("readback cleared field must equal default or be unset",()=>s.applied([field("number",{value:3,default:4})],{x:null}),false);
check("readback unset numeric leaves default",()=>s.applied([field("number",{set:false,value:4,default:4})],{x:null}));
check("custom profile cannot stage arbitrary setting",()=>s.profileDraft([field("number")],"not_a_profile"),{});
check("default reset preserves notification target",()=>s.defaultsDraft([{key:"native_notify_target",kind:"entity",value:"notify.x"},field("number")]),{x:""});
check("reset default select retains defined fallback",()=>s.defaultsDraft([field("select",{default:"auto"})]),{x:"auto"});

const r=R.model,rf=(type,key,lang="en")=>r.periodLabel(type,key,lang,R.i18n[lang]);
const ms=v=>Date.parse(v);
check("report range uses HA civil day east of UTC",()=>r.rangeOf({},ms("2026-01-01T22:30Z"),"Europe/Helsinki"),["2025-12-26","2026-01-01"]);
check("report range uses HA civil day west of UTC",()=>r.rangeOf({},ms("2026-01-01T02:30Z"),"America/New_York"),["2025-12-24","2025-12-30"]);
check("report last week across leap date",()=>r.rangeOf({},ms("2024-03-04T12:00Z"),"UTC"),["2024-02-26","2024-03-03"]);
check("report range reverses explicitly inverted chosen dates",()=>r.rangeOf({start:"2026-12-08",end:"2026-12-02"},ms("2026-12-10T12:00Z"),"UTC"),["2026-12-02","2026-12-08"]);
check("report range only start uses yesterday as end",()=>r.rangeOf({start:"2026-12-01"},ms("2026-12-10T12:00Z"),"UTC"),["2026-12-01","2026-12-09"]);
check("report range end-only preserves valid default start",()=>r.rangeOf({end:"2026-12-07"},ms("2026-12-10T12:00Z"),"UTC"),["2026-12-03","2026-12-07"]);
check("day label includes leap-day date",()=>rf("day","2024-02-29").includes("29"));
check("month label uses first-day timezone independent string",()=>rf("month","2026-12"),"December 2026");
check("ISO week labels do not parse W as month",()=>rf("week","2026-W01").includes("1 · 2026"));
check("heat season label preserves range",()=>rf("season","2025/26"),"2025/26");
check("custom range across years includes both years",()=>{const a=rf("range","2025-12-31..2026-01-01");return a.includes("2025")&&a.includes("2026")});
check("report day-range single calendar day includes weekday",()=>rf("range","2026-12-29..2026-12-29").includes("Tue"));
check("report date controls no older at oldest loaded period",()=>r.step(["2026-12","2026-11"],"2026-11",-1),null);
check("report date controls no newer at newest loaded period",()=>r.step(["2026-12","2026-11"],"2026-12",1),null);
check("report previous follows actual available list gaps",()=>r.step(["2026-12","2026-10"],"2026-12",-1),"2026-10");
check("report new selected range removes previous period-key filter",()=>{const d=r.request("e",{}, {type:"range",key:"2026-12",start:"2026-12-01",end:"2026-12-02"},h());return [d.start,d.end,d.period??null,d.entry_id]},["2026-12-01","2026-12-02",null,"e"]);
check("report cooling comparison transmits explicit no comparison",()=>{const d=r.request("e",{}, {mode:"cooling",against:"none"},h());return [d.mode,d.compare]},["cooling","none"]);
check("report configured day and DHW defaults survive empty UI",()=>{const d=r.request("e",{period_type:"day",mode:"dhw"},{},h());return [d.period_type,d.mode]},["day","dhw"]);
check("report invalid selector safe defaults",()=>{const d=r.uiState({default_tab:"other",period_type:"other",compare:"other",mode:"other"},{});return [d.tab,d.type,d.against,d.mode]},["overview","month","previous","all"]);
check("report date selector unknown key cannot navigate",()=>r.step(["2026-12"],"2027-01",-1),null);
check("report escaped markup not rendered as raw",()=>r.esc("<img src=x>").includes("<img"),false);
check("report same-day range labels no duplicate year",()=>{const a=rf("range","2026-12-29..2026-12-29");return (a.match(/2026/g)||[]).length},1);
check("report missing period label empty without fabricated date",()=>rf("month",null),"");
check("report impossible calendar day not normalized into another month",()=>rf("day","2026-02-31"),"2026-02-31");
check("report impossible month not normalized into subsequent year",()=>rf("month","2026-13"),"2026-13");


const graph=(opts)=>R.charts.chart({title:"Audit chart",f:(v,d)=>Number(v).toFixed(d),labels:["A","B","C"],...opts});
const line=values=>({values,name:"COP",color:"#123",dec:1});
const bar=values=>({values,name:"Usage",unit:"kWh",dec:1});
const graphCount=(html,pattern)=>(html.match(pattern)||[]).length;
check("charts with no numeric measurements return no graph",()=>graph({lines:[line([null,null,null])]}),"");
check("chart zero measurement still plotted as point",()=>graphCount(graph({lines:[line([0,null,null])]}),/<circle /g),1);
check("chart missing line observation does not interpolate over gap",()=>graphCount(graph({lines:[line([1,null,3])]}),/stroke-linejoin="round"/g),0);
check("chart adjacent observations connect",()=>graphCount(graph({lines:[line([1,2,null])]}),/stroke-linejoin="round"/g),1);
check("chart gap in actual civil dates breaks visually continuous line",()=>graphCount(graph({civilDates:["2026-12-01","2026-12-03","2026-12-04"],lines:[line([1,2,null])]}),/stroke-linejoin="round"/g),0);
check("chart two measured hourly samples separated by missing actual hour do not connect",()=>graphCount(graph({hourlyTs:[now-7200,now,now+3600],lines:[line([1,2,null])]}),/stroke-linejoin="round"/g),0);
check("chart below-zero energy retains signed axis",()=>R.charts.axis([-2,3],true).lo<0);
check("chart zero-only axis nondegenerate",()=>{const a=R.charts.axis([0],true);return a.hi>a.lo});
check("chart all missing axis not invented",()=>R.charts.axis([null,undefined,NaN],false),null);
check("chart invalid Boolean is not a measured zero",()=>R.charts.axis([false],false),null);
check("chart blank string does not count as zero",()=>R.charts.axis([" "],false),null);
check("chart partial history average excludes missing measurements",()=>graph({bars:bar([1,null,3]),avg:true,avgLabel:"Average"}).includes("Average 2.0"));
check("chart right-axis units appear only with valid right series",()=>graph({lines:[{...line([null,null,null]),right:true}],bars:bar([1,2,3]),unitR:"COP"}).includes('class="ax u r"'),false);
check("chart right-only series retains right axis",()=>graph({lines:[{...line([1,2,3]),right:true}],unitR:"COP"}).includes('class="ax u r"'));
check("chart selected bar has explicit highlight",()=>graphCount(graph({bars:bar([1,2,3]),hi:1}),/class="hi"/g),1);
check("chart impossible measurement range does not emit NaN",()=>!/NaN|Infinity/.test(graph({bars:bar([0,-1,1]),lines:[{...line([1,null,2]),right:true}]})));
check("chart with entire absence of labels cannot render phantom sample",()=>graph({labels:[],bars:bar([1,2,3])}),"");
check("chart single observed high-low band remains visible",()=>graphCount(graph({band:{lo:[null,1,null],hi:[null,3,null],name:"Outdoor"}}),/class="band-point"/g),1);
check("chart band cannot bridge missing interval",()=>graphCount(graph({band:{lo:[1,null,2],hi:[3,null,4],name:"Outdoor"}}),/class="band-point"/g),2);
check("chart legend omits empty line",()=>graph({bars:bar([2,4,6]),lines:[line([null,null,null])]}).includes(">COP</span>"),false);
check("chart tooltip label and unit escaped",()=>graph({title:"<script>",labels:["<em>A</em>"],bars:{...bar([2]),unit:"<b>U</b>"}}).includes("<script>"),false);
const dated=R.charts.dayLabel;
check("report day-of-month chart label remains number",()=>dated("2026-04-30","month","nl"),"30");
check("chart weekday label across leap day authentic",()=>dated("2024-02-29","week","en"),"Thu");
check("chart invalid day cannot be relabelled as a different day",()=>dated("2026-02-31","week","en"),"2026-02-31");
check("Efficiency room Fahrenheit exact conversion",()=>E.roomC(68,"°F"),20);
check("Efficiency room Kelvin converts using physical offset",()=>E.roomC(293.15,"K"),20);
check("Efficiency room unrelated unit withheld",()=>E.roomC(20,"kWh"),null);
check("Efficiency room malformed sensor state must not parse leading digits",()=>E.roomC("21 unavailable","°C"),null);
check("Performance cold-condition Carnot invalid direction withheld",()=>F.carnot(10,25),null);
check("Performance capacity interpolation not an assertion beyond data",()=>F.atCondition([{t_out:7,t_lwc:35,hmax:10},{t_out:-7,t_lwc:35,hmax:8}],"hmax",0,35).value,9);
check("Performance no model points means unknown capacity",()=>F.atCondition([],"hmax",0,35),null);

console.log(JSON.stringify(result));
if(result.some(r=>!r[2]))process.exitCode=1;
"""


def test_card_contracts() -> None:
    filenames = list(dict.fromkeys(FILES + ORDER + PERFORMANCE_FILES + [
        "dcm-building-model.js", "dcm-reports-i18n.js", "dcm-reports-model.js",
        "dcm-reports-charts.js", "dcm-reports-render.js", "daikin-daily-summary-card.js",
    ]))
    done = subprocess.run(
        ["node", "-e", NODE], input=json.dumps({"files": [str(FRONT / f) for f in filenames], "case": _case("en")}),
        text=True, capture_output=True, timeout=60, check=False,
    )
    assert done.stdout, done.stderr
    rows = json.loads(done.stdout)
    assert len(rows) == 200, len(rows)
    assert done.returncode == 0, "\n".join(str(r) for r in rows if not r[2])


def test_grouped_function_cost_requires_complete_period_evidence() -> None:
    script = r"""
const assert=require("node:assert/strict");global.window=global;
require(process.argv[1]);
const M=window.DaikinPlannerCardParts.model,hass={config:{currency:"EUR"}};
const priced={kwh_delta:4,cost_delta:1,currency:"EUR",cost_days:4,days_judged:4};
const unknown={kwh_delta:6};
const combine=(a,b,prices={})=>M.savingsRows({controllers:{a:{blueprint:"room",month:a},b:{blueprint:"room",month:b}}},hass,prices)[0].month;
const failures=[];
function check(name,got,want){try{assert.deepEqual(got,want)}catch(e){failures.push([name,e.message])}}
check("same function: unpriced old automation not omitted from total",combine(priced,unknown),{kwh:10,cost:null});
check("same function: no ordering dependence",combine(unknown,priced),{kwh:10,cost:null});
check("same function: period price closes genuinely unpriced contribution",combine(priced,unknown,{month:{price_paid:.5}}),{kwh:10,cost:4});
check("unjudged controller without energy contributes no amount",combine(priced,{cost_delta:4,currency:"EUR"}),{kwh:4,cost:1});
const w=M.savingsRows({controllers:{a:{week:unknown}}},hass,{month:{price_paid:.5},year:{price_paid:.25}})[0].week;
check("week cannot be priced with month or year average",w,{kwh:6,cost:null});
if(failures.length){console.error(JSON.stringify(failures));process.exitCode=1}
"""
    done = subprocess.run(
        ["node", "-e", script, str(FRONT / "dcm-planner-model.js")], capture_output=True,
        text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
