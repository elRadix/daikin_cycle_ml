/* node planner-settings-entry.cjs <checkout>; offline, no network/HA. */
const assert = require("node:assert/strict"), path = require("node:path");
global.window = {};
global.setTimeout = cb => { cb(); return 1; };
require(path.resolve(process.argv[2], "custom_components/daikin_cycle_ml/frontend/dcm-planner-settings.js"));
const S = window.DaikinPlannerCardParts.settings;
const make = (id, value) => ({entry_id:id, fields:[{key:"plan_preheat_k",kind:"number",min:0,max:3,step:0.5,value,set:true,default:1}]});
function stub() {
 const calls = [], db = {A:make("A",1), B:make("B",.5)};
 const card = {_hass:{async callWS(q){ const d=q.service_data; calls.push([q.service,d.entry_id]);
  if(q.service==="set_card_settings"){db[d.entry_id]=make(d.entry_id,d.settings.plan_preheat_k);return {response:{}};}
  return {response:db[d.entry_id]}; }}, _m:{lang:"en"},_stg:{draft:{}},_draw(){}};
 return {card,calls,db};
}
(async()=>{
 const hit = stub();
 await S.load(hit.card,"A");
 hit.card._stg.draft.plan_preheat_k="2";
 S.ensure(hit.card,"B");
 await S.save(hit.card);
 console.log("switch A→B", hit.calls, "A/B", hit.db.A.fields[0].value,hit.db.B.fields[0].value);
 const control=stub();
 await S.load(control.card,"B");
 control.card._stg.draft.plan_preheat_k="2";
 await S.save(control.card);
 assert.equal(control.db.B.fields[0].value,2);
 assert.equal(control.db.A.fields[0].value,1);
 console.log("fresh B control",control.calls);
 const late=stub();
 S.ensure(late.card,undefined);
 S.ensure(late.card,"B");
 await Promise.resolve();
 console.log("late registry",late.calls,late.card._stg.error);
 const inflight=stub();
 let release;
 const first=new Promise(resolve=>{ release=resolve; });
 const request=inflight.card._hass.callWS;
 inflight.card._hass.callWS=q=>q.service_data.entry_id==="A" ? first : request(q);
 const a=S.load(inflight.card,"A");
 S.ensure(inflight.card,"B");
 release({response:inflight.db.A});
 await a;
 console.log("late A response while B selected", inflight.card._stg.entry, inflight.card._stg.data?.entry_id);
 const saving=stub();
 await S.load(saving.card,"A");
 saving.card._stg.draft.plan_preheat_k="2";
 const ws=saving.card._hass.callWS;
 let finishSave;
 saving.card._hass.callWS=q=>q.service==="set_card_settings"
   ? new Promise(resolve=>{finishSave=resolve;}) : ws(q);
 const savingA=S.save(saving.card);
 S.ensure(saving.card,"B");
 await Promise.resolve();
 saving.card._stg.draft.plan_preheat_k="1.5";
 finishSave({response:{}});
 await savingA;
 assert.equal(saving.card._stg.data.entry_id,"B");
 assert.equal(saving.card._stg.draft.plan_preheat_k,"1.5");
 assert.deepEqual(saving.calls,[["get_card_setup","A"],["get_card_setup","B"]]);
 const errors=[];
 if (hit.db.A.fields[0].value!==1) errors.push("switching to B must not change A");
 if (!late.calls.some(q=>q[0]==="get_card_setup"&&q[1]==="B")) errors.push("resolved entry must clear startup error");
 if (inflight.card._stg.data?.entry_id==="A") errors.push("old result must not populate new entry");
 assert.deepEqual(errors, []);
})().catch(err=>{console.error(err.message); process.exitCode=1;});
