/* Exercise the exact released pure renderers and the demo's artificial read boundary. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const root=path.resolve(process.argv[2]||"_site");
(async()=>{
for(const channel of ["stable","beta"]){
  const dir=path.join(root,"demo",channel), release=JSON.parse(fs.readFileSync(path.join(dir,"release.json")));
  const selection={scenario:{value:"heating"},language:{value:"en"},mode:{value:"advise"},tariff:{checked:true},theme:{value:"light"},emhass:{checked:channel==="beta"},"week-scenario":{value:"normal"},"learning-scenario":{value:"ready"}};
  const ctx=vm.createContext({window:{},Intl,Date,Math,JSON,Object,Array,String,Number,Set,Map,parseFloat,isFinite,RegExp,Error, console:{info(){},log(){},warn(){},debug(){}},HTMLElement:class{},CustomEvent:class{},document:{getElementById:id=>selection[id]},customElements:{_d:{},get(n){return this._d[n]},define(n,c){this._d[n]=c}},setInterval:()=>0,clearInterval:()=>0});
  for(const name of release.modules)vm.runInContext(fs.readFileSync(path.join(dir,"assets",name),"utf8"),ctx,{filename:name});
  vm.runInContext(fs.readFileSync(path.join(dir,"demo.js"),"utf8").split("class SafeDemo extends HTMLElement")[0],ctx);
  vm.runInContext(`channel=${JSON.stringify(channel)}`,ctx);
  let count=0;
  for(const scenario of ["heating","idle","dhw","defrost"])for(const lang of ["en","nl","fr","it","de","pl"]){
    selection.scenario.value=scenario;selection.language.value=lang;
    const result=vm.runInContext(`(()=>{const h=isolatedHass(),w=window,f=fixture(),cfg={},out={};
      {const p=w.DaikinDailySummaryCard,m=p.buildModel(h,cfg,Date.now());out.daily=[m.ok,m.allDays.length,p.render(m,cfg,{tab:'today',win:7}).length];}
      {const p=w.DaikinEfficiencyCardParts,m=p.data.buildModel(h,cfg,{samples:[],spans:{}},Date.now()/1000,'3h');m.buf={samples:[],spans:{}};out.eff=[m.ok,p.render.render(m,p.assess.assess(m),cfg,{tab:'live',range:'3h'}).length];}
      {const p=w.DaikinPerformanceCardParts,m=p.model.buildModel(h,cfg,Date.now()/1000);out.performance=[m.ok,p.render.render(m,cfg,{}).length];}
      {const p=w.DaikinBuildingCardParts,m=p.model.buildModel(h,cfg,{});out.building=[m.ok,p.render.render(m,cfg).length];}
      {const p=w.DaikinReportsCardParts,m=p.model.buildModel(h,cfg,{},report({service_data:{}},f).response);out.reports=[m.ok,m.found,p.render.render(m,cfg).length];}
      if(w.DaikinPlannerCardParts){const p=w.DaikinPlannerCardParts,m=p.model.buildModel(h,cfg,{});out.planner=[m.status,p.render.render(m).length,m.tabs];}
      return out})()`,ctx);
    for(const [key,value] of Object.entries(result)){
      if(key==="planner"){assert.equal(value[0],"ok");assert.ok(value[1]>500);assert.ok(value[2].includes("savings")&&value[2].includes("emhass"));}
      else{assert.equal(value[0],true);assert.ok(value.at(-1)>500);}
    }count++;
  }
  await assert.rejects(vm.runInContext('isolatedHass().callService("climate","set_temperature",{})',ctx),/Simulation only/);
  await assert.rejects(vm.runInContext('isolatedHass().callWS({type:"daikin_cycle_ml/native_commission",action:"authorize"})',ctx),/Simulation only/);
  assert.equal((await vm.runInContext('isolatedHass().callWS({type:"call_service",domain:"daikin_cycle_ml",service:"get_report"})',ctx)).response.found,true);
  if(channel==="beta"){
    const read=cmd=>vm.runInContext(`isolatedHass().callWS(${JSON.stringify(cmd)})`,ctx);
    const preview={type:"call_service",domain:"daikin_cycle_ml",service:"request_dhw_boost",service_data:{entry_id:"demo-entry"},return_response:true};
    assert.equal((await read(preview)).response.state,"preview");
    await assert.rejects(read({...preview,service_data:{entry_id:"demo-entry",confirm:true}}),/Simulation only/);
    await assert.rejects(read({...preview,service_data:{entry_id:"foreign"}}),/Simulation only/);
    await assert.rejects(read({type:"daikin_cycle_ml/hot_water_week",entry_id:"demo-entry",change:"add"}),/Simulation only/);
    await assert.rejects(read({type:"call_service",domain:"daikin_cycle_ml",service:"set_card_settings",service_data:{entry_id:"demo-entry"}}),/Simulation only/);
    const setup=await read({type:"call_service",domain:"daikin_cycle_ml",service:"get_card_setup",service_data:{entry_id:"demo-entry",card:"planner",language:"en"},return_response:true});
    assert.ok(setup.response.fields.length>5);
    assert.equal(vm.runInContext("fixture().states[stateId('dhw_usage')].attributes.week_plan.days[1].runs.length",ctx),2);
    selection["week-scenario"].value="conflict";
    assert.equal(vm.runInContext("fixture().states[stateId('dhw_usage')].attributes.week_plan.reason",ctx),"smart");
    await assert.rejects(read(preview),/Simulation only/);
    selection["learning-scenario"].value="sparse";
    assert.equal(vm.runInContext("fixture().states[stateId('dhw_usage')].attributes.learning_v2.days",ctx),4);
  }
  console.log(`${channel}: ${count} synthetic scenarios/locales across ${release.cards.length} real native card models; live service blocked`);
}
})().catch(err=>{console.error(err);process.exitCode=1;});
