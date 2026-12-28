"""Planner card audit: 60 contracts against rendered production models and actions."""
from __future__ import annotations

import json
import subprocess

from tests.test_652_planner_card import FILES, FRONT
from tests.test_1712_planner_tariff_display import _case

NODE = r"""
const fs=require("fs"), vm=require("vm"), assert=require("node:assert/strict");
const D=JSON.parse(fs.readFileSync(0,"utf8")), win={};
const registry={}; const ctx=vm.createContext({window:win,Intl,Date,JSON,console:{info(){}},
  HTMLElement:class {}, customElements:{get:n=>registry[n],define:(n,c)=>registry[n]=c},
  document:{},setTimeout,clearTimeout,setInterval,clearInterval});
for(const f of D.files)vm.runInContext(fs.readFileSync(f,"utf8"),ctx);
const P=win.DaikinPlannerCardParts,M=P.model,T=P.i18n.en,now=D.case.clock;
const plan="sensor.daikin_cycle_ml_plan",sv="sensor.daikin_cycle_ml_savings",hw="sensor.daikin_cycle_ml_dhw_usage", ctl="sensor.daikin_cycle_ml_control",cy="sensor.daikin_cycle_ml_cycle_state";
const h=()=>({...JSON.parse(JSON.stringify(D.case)),connected:true,language:"en",user:{id:"u",is_admin:true},devices:{test:{config_entry_id:"e"}}});
function add(x,id,role,state,attributes={},device="test"){
  x.states[id]={state,attributes,last_updated:"same"};
  x.entities[id]={platform:"daikin_cycle_ml",device_id:device,config_entry_id:"e",translation_key:role};
}
const model=(x,tab="today",clock=now,ui={})=>M.buildModel(x,{language:x.language},{tab,clock,...ui});
const render=(x,tab="today",clock=now,ui={})=>{const m=model(x,tab,clock,ui);if(m.status==="ok")P.plan.prepare(m,m.planAttributes,ui);return P.render.render(m)};
const attrs=x=>x.states[plan].attributes;
let failures=[];
function check(n,fn,expect=true){
 try{assert.deepEqual(JSON.parse(JSON.stringify(fn())??"null"),expect)}
 catch(e){failures.push([n,e.message])}
}
const copy=o=>JSON.parse(JSON.stringify(o));
const variant=(change,fn)=>{const x=h();change(x);return fn(x)};
const row={kind:"preheat",start:now+3600,end:now+7200,basis:"modelled",saving_cost:.23};
const bounds={start:now-3600,end:now+3600*23,now,price:[]};
check("R581 baseline Today model",()=>model(h()).status,"ok");
check("R581 live tab accessibility",()=>render(h()).includes('role="tablist"') && render(h()).includes('role="tabpanel"'));
check("R581 responsive price chart narrows",()=>{const m=model(h());m.narrow=true;return P.today.priceChart(m).includes('viewBox="0 0 320 92"')});
check("R582 unavailable Plan retained attrs",()=>variant(x=>x.states[plan].state="unavailable",x=>model(x).status),"waiting");
check("R583 unknown Plan no upcoming action is legitimate",()=>variant(x=>x.states[plan].state="unknown",x=>model(x).status),"ok");
check("R584 reversed horizon",()=>variant(x=>attrs(x).end=attrs(x).start-1,x=>model(x).status),"waiting");
check("R585 zero length horizon",()=>variant(x=>attrs(x).end=attrs(x).start,x=>model(x).status),"waiting");
check("R586 bad timestamp cannot crash Today",()=>variant(x=>attrs(x).price.push({v:0.1}),x=>render(x).includes("NaN")),false);
check("R587 future snapshot cannot certify a live proposal",()=>variant(x=>{attrs(x).ts=now+120;attrs(x).now=now+120;attrs(x).actions=[row]},x=>model(x).today.stale));
check("R588 stale day snapshot age",()=>model(h(),"today",now+3601).today.stale);
check("R589 connection loss no live proposal",()=>variant(x=>x.connected=false,x=>model(x).today.stale));
check("R590 current quote mismatched currency",()=>variant(x=>x.config.currency="GBP",x=>model(x).tl.priceMin),null);
check("R591 dynamic historical slot is not planning proof",()=>model(h()).tl.price[0].v,null);
check("R592 dynamic historical slot remains displayed",()=>model(h()).tl.displayPrice[0].historical);
check("R593 unavailable weather expires future action",()=>M.actionInputsExpired({freshness:{weather:{status:"unavailable"}},solar:[]},row,now));
check("R594 ordinary action not expired by missing optional PV",()=>M.actionInputsExpired({freshness:{pv:{status:"unavailable"}},solar:[]},row,now),false);
check("R595 scheduled action not gated by forecast",()=>M.actionInputsExpired({freshness:{price:{status:"unavailable"}},solar:[]},{...row,kind:"scheduled"},now),false);
check("R596 locale normalization nl-BE",()=>M.pickLang({locale:{language:"nl-BE"}},{}),"nl");
check("R597 explicit language override",()=>M.pickLang({language:"de"},{language:"fr"}),"fr");
check("R598 HTML escaping",()=>M.esc('<img onerror="x">').includes("<img"),false);
const fold=M.clock({config:{time_zone:"Europe/Brussels"}},"en");
const repeated=Date.parse("2026-10-25T01:00Z")/1000;
check("R599 DST folded hour gets offset",()=>M.hourWindow(repeated,fold).from.includes("UTC"));
check("R600 absent action timestamp must not crash Plan",()=>variant(x=>attrs(x).actions=[{kind:"preheat",end:now+1000}],x=>render(x,"plan").includes("NaN")),false);
const water=()=>({mode:"advice",estimated:true,status:"enough",reason:"reserve_sufficient",as_of:now,tank_sample_ts:now,tank_c:50,reserve_level:"high",until_ts:now+1200,scheduled_reheat:{start_ts:now+1800,end_ts:now+2400,as_of:now,target_c:50}});
const waterState=(state="ok")=>({state,attributes:{comfort_plan:water(),tank_c:50}});
const comfort=(state="ok",conn=true,t=now,change=null)=>{const s=waterState(state);if(change)change(s.attributes.comfort_plan);return P.water.comfortAdvice(s,T.waterComfort,{...h(),connected:conn},"en",t)};
check("R601 fresh tank measurement",()=>comfort().tankC,50);
check("R602 offline tank not current",()=>comfort("ok",false).tankC,null);
check("R603 offline tank historical reading labelled",()=>!!comfort("ok",false).history);
check("R604 unavailable tank not current",()=>comfort("unavailable").tankC,null);
check("R605 unavailable tank cannot certify native upcoming schedule",()=>comfort("unavailable").normal,null);
check("R606 unavailable tank cannot certify native current interval",()=>comfort("unavailable").normalWindow,null);
check("R606 unavailable legacy details cannot claim a current reheat or tank temperature",()=>variant(x=>{
 add(x,hw,"dhw_usage","unavailable",{tank_c:50,profile:{},schedule:{boost_plan:{next_reheat:{time:"19:00"},
  boost:{kind:"move",start:"13:00",reheat:"19:00",target_c:51}},current:{enabled:true,days:{monday:[{time:"19:00",action:51}]}}}});
},x=>{const w=model(x,"water").water;return [w.reheat,w.sch.cur,w.tiles[0].v];}),[null,null,T.none]);
check("R607 tank age expires measurement",()=>comfort("ok",true,now+3601).tankC,null);
check("R608 future sample rejected",()=>comfort("ok",true,now,a=>a.tank_sample_ts=now+1).tankC,null);
check("R609 bad temperature out of range",()=>comfort("ok",true,now,a=>a.tank_c=150).tankC,null);
check("R610 native schedule independently fresh despite stale tank",()=>!!comfort("ok",true,now,a=>a.tank_sample_ts=now-9999).normal);
check("R611 schedule reservation expiry",()=>comfort("ok",true,now,a=>a.scheduled_reheat.as_of=now-21601).normal,null);
check("R612 upcoming not declared scheduled without proof",()=>P.views.planStatus({waterComfort:{}},{kind:"dhw_reheat"},{moved:false}),"forecast");
check("R613 actual native schedule evidenced",()=>P.views.planStatus({waterComfort:{normal:{start:now}}},{kind:"dhw_reheat",start:now},{moved:false}),"scheduled");
check("R614 moved reheat remains proposal",()=>P.views.planStatus({waterComfort:{normal:{start:now}}},{kind:"dhw_reheat",start:now},{moved:true}),"proposal");
const boostLabels=T.waterComfort.extraBoost,boost=(a,t=now)=>P.water.extraBoost({state:"ok",attributes:{extra_boost:a}},boostLabels,h(),"en",t);
check("R615 expired preview hides target",()=>boost({state:"preview",expires_ts:now,target_c:50}).target,null);
check("R616 pending approval deadline must trigger redraw",()=>boost({state:"ask_pending",expires_ts:now+10,request_id:"abc"}).expires,now+10);
check("R617 pending approval cannot submit duplicate",()=>boost({state:"ask_pending",can_request:true,expires_ts:now+10,request_id:"abc"}).canRequest,false);
check("R618 active run not assumed ended after deadline",()=>boost({state:"active",expires_ts:now-1}).state,"active");
check("R619 cancellation requires named ticket",()=>boost({state:"active",can_cancel:true}).canCancel,false);
check("R619 offline boost actions cannot be offered",()=>P.water.extraBoost({state:"ok",attributes:{extra_boost:{state:"idle",can_request:true,can_preview:true}}},boostLabels,{...h(),connected:false},"en",now),null);
check("R620 invalid target not formatted",()=>boost({state:"preview",target_c:150}).target,null);
const controller={blueprint:"smart_hot_water",daily:{"2026-12-01":1.2},monthly:{"2026-12":2},month:{kwh_delta:4}};
check("R621 unavailable savings ledger withheld",()=>variant(x=>{x.states[sv].state="unavailable";x.states[sv].attributes.controllers={a:controller}},x=>model(x).savings.length),0);
check("R622 unknown savings state can retain valid archived records",()=>variant(x=>{x.states[sv].state="unknown";x.states[sv].attributes.controllers={a:controller}},x=>model(x).savings.length),1);
check("R623 controller duplicate numeric strings sum arithmetically",()=>M.savingsRows({controllers:{a:{...controller,daily:{"2026-12-01":"1.2"}},b:{...controller,daily:{"2026-12-01":"2.3"}}}},h())[0].daily["2026-12-01"],3.5);
check("R624 unavailable savings baseline not current",()=>variant(x=>{x.states[sv].state="unavailable";x.states[sv].attributes={baseline:{freeze_day:"2026-12-01"},periods:{month:{key:"2026-12",days:5,saved_kwh:8}}};},x=>model(x).sv.energy),null);
check("R625 other currency cannot certify controller cost",()=>M.savingsRows({controllers:{a:{...controller,month:{...controller.month,currency:"GBP",days_judged:2,cost_days:2,cost_delta:5}}}},h())[0].month.cost,null);
check("R626 missing measured cost days refuse priced ledger",()=>M.savingsRows({controllers:{a:{...controller,month:{...controller.month,currency:"EUR",days_judged:2,cost_days:1,cost_delta:5}}}},h())[0].month.cost,null);
check("R627 explicit fallback arithmetic cost",()=>M.savingsRows({controllers:{a:controller}},h(),{month:{price_paid:.25}})[0].month.cost,1);
check("R628 invalid solar counterfactual date",()=>P.views.potentialModel({states:{s:{state:"ok",attributes:{missed:{day:"2026-02-31",could_kwh:4}}}}},{solar:"s"}),null);
check("R629 advice paging caps out-of-range page",()=>P.views.advicePage([{status:"open",action:"x"}],{advicePage:99}).page,0);
check("R630 advice superseded hidden by default",()=>P.views.advicePage([{status:"superseded",action:"x"}],{}).rows.length,0);
const field={key:"capacity_limit_kw",kind:"number",min:0,max:10,step:.5,value:4,set:true,default:2};
const errT=P.settings.I18N.en;
check("R631 valid number accepted",()=>P.settings.invalid(field,"4.5",h(),errT,"en"),null);
check("R632 step violation rejected",()=>!!P.settings.invalid(field,"4.3",h(),errT,"en"));
check("R633 invalid range rejected",()=>!!P.settings.invalid(field,"20",h(),errT,"en"));
check("R634 deliberate blank resets numeric option",()=>P.settings.changes([field],{capacity_limit_kw:""}),{capacity_limit_kw:null});
check("R635 incomplete browser number must not become clear",()=>{
 const card={_hass:h(),_stg:{entry:"e",draft:{},data:{fields:[field]}},_draw(){}};
 P.settings.syncEntry(card,"e"); card._stg.data={fields:[field]};
 P.settings.input(card,{getAttribute:k=>k==="data-sf"?field.key:null,type:"number",value:"",validity:{badInput:true}},true);
 return [P.settings.changes([field],card._stg.draft),!!P.settings.errors([field],card._stg.draft,h(),errT,"en")[field.key]];
},[{},true]);
check("R636 readback mismatch remains unconfirmed",()=>P.settings.applied([field],{capacity_limit_kw:3}),false);
check("R637 no valid backend native status from foreign pump",()=>{
 const x=h();add(x,cy,"cycle_state","idle",{configured_entry_id:"e"});add(x,ctl,"control","ok",{native_control:{mode:"off"}},"other");
 return P.control.nativeStatus({hass:x,ids:{cycle_state:cy,control:ctl}});
},null);
check("R638 offline native status cannot display active mode",()=>{
 const x=h();x.connected=false;return P.control.nativeStatus({hass:x,ids:{}});
},null);
check("R639 language key polish is not English",()=>{
 const x=h(),m=model(x,"settings");m.stg={data:{fields:[{key:"native_notifications_enabled",kind:"switch",value:"on"},{key:"native_notify_target",kind:"entity",domain:"notify",value:""},{key:"notification_language",kind:"select",label:"Language",options:["en","pl"],value:"pl"}]},draft:{}};
 const html=P.settings.render(m);return html.includes('value="pl" selected>Polski');
});
check("R640 emhass expired slots excluded",()=>M.emhassBridge({states:{em:{state:"unavailable",attributes:{bridge:{status:"captured",plan:[{start_utc:now-10,end_utc:now}]}}}},entities:{}},{emhass:"em"}),{status:"unavailable"});
(async()=>{
 const Card=registry["daikin-planner-card"],card=new Card();let calls=0;
 card._m={tab:"water",extraBoost:{canPreview:true},extraBoostEntry:"e"};
 card._hass={connected:false,callWS:async()=>{calls++;return {response:{state:"preview"}}}};card._draw=()=>{};
 await card._extraHotWater("preview");check("R619 disconnected click must not send",()=>calls,0);
 if(failures.length){console.error(JSON.stringify(failures));process.exitCode=1}
})().catch(err=>{console.error(err);process.exitCode=1});
"""


def test_planner_card_audit_contracts() -> None:
    result = subprocess.run(
        ["node", "-e", NODE], input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": _case("en")}),
        text=True, capture_output=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
