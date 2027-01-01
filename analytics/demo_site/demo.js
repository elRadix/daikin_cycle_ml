/* All data below is invented. Never use a diagnostic, user configuration or transport. */
const $ = id => document.getElementById(id);
const H = 3600;
const roles = ["damped_lwt_comfort_trim", "smart_hot_water", "solar_boost", "cheap_hours_preheat", "room_temp_climate_start_stop", "mild_weather_turnover_guard", "learning_phase_guard", "p1p2_curve_sync", "quiet_hours"];
const cards = new Set();
let channel = "stable";
const demoEntry = "demo-entry";
let lastSyntheticUpdate = 0;
const stateId = (role, binary=false) => `${binary ? "binary_sensor" : "sensor"}.daikin_cycle_ml_${role}`;
const settings = () => ({scenario:$("scenario").value, lang:$("language").value, mode:$("mode").value, tariff:$("tariff").checked, emhass:$("emhass").checked, week:$("week-scenario")?.value||"normal", learning:$("learning-scenario")?.value||"ready"});
function fixture() {
  const {scenario,lang,mode,tariff,emhass,week,learning} = settings(), now = Math.floor(Date.now()/1000), start = Math.floor(now/86400)*86400;
  const day = offset => new Date((start+offset*86400)*1000).toISOString().slice(0,10);
  const states = {}, entities = {};
  // HA state signatures compare timestamps; rapid local scenario changes must not share one report.
  lastSyntheticUpdate = Math.max(Date.now(), lastSyntheticUpdate + 1);
  const stamp = new Date(lastSyntheticUpdate).toISOString();
  const add = (role,value,attributes={},binary=false) => {
    const entity_id=stateId(role,binary);
    states[entity_id]={entity_id,state:String(value),attributes:{friendly_name:role.replaceAll("_"," "),...attributes},last_changed:stamp,last_updated:stamp,last_reported:stamp};
    entities[entity_id]={platform:"daikin_cycle_ml",translation_key:role,device_id:"demo-pump",config_entry_id:"demo-entry"};
  };
  const running=scenario!=="idle", hot=scenario==="dhw", frost=scenario==="defrost", heat=running&&!frost?(hot?5.4:4.8):frost?-2.2:0;
  const power=running?(hot?1700:1200):35, lwt=hot?49:frost?25:running?33:28;
  const tp={unit_of_measurement:"kW",lwt_c:lwt,return_c:lwt-(running?4:0),outdoor_c:6.5,flow_lmin:running?17.2:0,flow_l_min:running?17.2:0,input_power_w:power,input_cop:running&&heat>0?heat*1000/power:null,input_rps:running?34:0,lw_setpoint_c:hot?51:33,room_c:21.1,indoor_c:21.1};
  add("hp_specs","epra_demo",{model:"EPRA12EAV3",family:"Altherma 3 H MT",kw:12,refrigerant:"R32",min_rps:15,max_rps:90});
  add("cycle_state",running?"running":"idle",{configured_entry_id:"demo-entry",configured_language:lang,automation:{room_c:21.1,room_setpoint_c:21.5,room_setpoint_source:"sensor"}});
  add("thermal_power_live",heat,tp); add("current_cycle",running?(hot?"dhw":"heating"):"idle",{duration_min:84,started_at:now-5040});
  add("last_cycle",94,{duration_min:120,end_ts:now-5600,mode:"heating"});
  for(const [role,on] of Object.entries({compressor_running:running,heating_active:running&&!hot,dhw_active:hot,defrost_active:frost,buh_active:false,source_stale:false,short_cycling_pattern:false,high_cycle_rate:false})) add(role,on?"on":"off",{},true);
  for(const [role,value] of Object.entries({cop_today:4.1,cop_combined_today:4.0,cop_mean_day:4.1,cop_mean_week:4.5,cop_mean_month:4.3,cop_normalized_a7w35:4.4,cop_vs_datasheet_pct:95,spf_season:4.2,quality_today:94,cycles_today:4,compressor_starts_today:4,runtime_compressor_today:14400,runtime_buh_today:0,defrost_count_today:1,defrost_duration_today:240,duty_cycle_today:42,electrical_energy_total_today:5.8,thermal_energy_heating_today:23.8})) add(role,value);
  const days=Array.from({length:30},(_,i)=>({day:day(i-29),date:day(i-29),cycles:3+i%3,compressor_starts:3+i%3,mode:"heating",quality_avg:88+i%9,dur_min:230+i,dur_max:120,runtime_s:14000+i*90,el_kwh:7+i%4,th_kwh:31+i%6,cop:4.1,heating:{cycles:3,runtime_s:12000},dhw:{cycles:1,runtime_s:1900},defrost_count:i%2}));
  add("daily_summary_recent",30,{days,events_by_day:{}}); add("alerts_today",1,{alerts:[{time:stamp,type:"short_cycling",severity:"info",message:"Simulated alert: example cycle recorded"}]});
  add("building_heat_loss",280,{published:true,valid_days:24,ua_w_k_learning:280,r2:.94,balance_point_c:15.5,sigma_w_k:20,t_in_mean:21.1,t_out_range:[-3,12],gains_w:330});
  add("building_peak_load",8.1,{design_temp_c:-8,ref_indoor_c:21.5,at_comfort_kw:8.1,profile:{floor_area_m2:180,floor_heating_area_m2:110,home_type:"detached",heating_system:"underfloor",screed_thickness_cm:7,design_temp_c:-8,ref_indoor_c:21.5}});
  add("building_specific_load",45,{floor_area_m2:180,class:"good"}); add("degree_days_today",10.2,{scheme:"be1515",yesterday:11,season_dd:489,season_since:day(-60)}); add("heat_per_degree_day",5.3,{week:{kwh:320,dd:64,days:7,kwh_per_dd:5},month:{kwh:1380,dd:280,days:30,kwh_per_dd:4.9}});
  add("building_heat_balance",heat-3.6,{mode:scenario,heat_pump_kw:heat,house_loss_kw:3.6,stored_kwh:8.5,capacity_kwh:18,level_pct:47,settled:true,indoor_c:21.1,outdoor_c:6.5,house_nights:8,house_cools_1k_h:3.5});
  add("heat_forecast",36,{expected_kwh:36}); add("last_month_report",4.3,{month:day(-30).slice(0,7)});
  const weekdays=["monday","tuesday","wednesday","thursday","friday","saturday","sunday"];
  const upcomingRun=now+3600, learned=learning==="ready", score=(days,predictions,draws,hits,mae)=>({days,predictions,draws,hits,precision:hits/predictions,recall:hits/draws,mae});
  const coverage={window_days:56,span_days:56,covered_days:learned?34:5,hourly_days:learned?40:5,observed_event_days:learned?30:4,observed_no_event_days:learned?4:1,excluded:{low_coverage:learned?22:51}};
  const learningV2={days:learned?30:4,adaptive:learned,observed:2.4,expected:3.3,showers:2.1,reserve_kwh:1.5,unexpected:0,minutes:65,control_adaptive:false};
  if(learned)Object.assign(learningV2,{next:{ts:now+10800,frequency:.75},seven:score(6,12,14,9,.65),thirty:score(23,46,50,31,.91),baseline:score(14,28,30,17,1.1),candidate:score(14,28,30,21,.8),prospective:{basis:"prospective_inferred_draws",retention_days:56,maturation_days:2,pending:4,missing:3,source_changed:0,adaptive_days:0,policy_confounded:1,policy_unattributed:2,current_epoch:{days:0,predictions:0,draws:0,hits:0,precision:null,recall:null,mae:null}}});
  const dhw={tank_installed:true,tank_c:46.8,litres:230,hp_max_tank_c:56,draws_today:2,standing_loss_kwh_day:1.1,draws:[{onset_ts:now-10800,kwh:.8},{onset_ts:now-3600,kwh:1.6}],profile:{ready:learned,days:learned?30:4,learning_coverage:coverage,weekdays:{}},learning_v2:learningV2,
    comfort_plan:{status:"enough",estimated:true,mode:"advice",reason:"reserve_sufficient",as_of:now-10,tank_sample_ts:now-20,until_ts:now+3600,heating:hot,tank_c:46.8,reserve_level:"high",next:{start_ts:upcomingRun,target_c:49.5,reason:"warmer"},scheduled_reheat:{as_of:now-120,start_ts:now+7200,target_c:52},learned_week:Array.from({length:7},(_,i)=>({reheat_ts:now+3600+i*86400,draw_ts:now+10800+i*86400,target_c:learned?50:null}))},
    week_plan:{entity:"water_heater.demo_tank",seen:"demo-week-"+week,reason:week==="off"?"off":week==="conflict"?"smart":null,target_c:58,eco:true,eco_c:45,request:null,days:weekdays.map((weekday,i)=>({weekday,runs:i===1?[43200,79200]:[43200],eco:i===6?[43200]:[],advice:i===1?{kind:"add",time_s:75600,times:3,of:4}:null}))},
    tank_target:{route:"espaltherma",entity:"number.demo_tank_target",target_c:51,by:"set",min:45,max:65,step:1,reason:null,curve:[58,60],saved:false,restore:"button.demo_restore",follow:{on:mode==="act",temporary:mode==="act"?"held":null,solar_status:"ready",blocked:null,ended:null,runs:[50,45,56,45,46,52,45].map((c,i)=>({ts:now+3600+i*86400,c})),next:{ts:now+3600,c:50,learned}}},
    extra_boost:{state:"idle",can_preview:week==="normal"}};
  add("dhw_usage",4,channel==="beta"?dhw:{tank_installed:true,tank_c:46.8,reason:"learning",litres:230});
  const daily=day(-2), provisional=day(-1), month=provisional.slice(0,7);
  const thursday=new Date(provisional+"T00:00:00Z");
  thursday.setUTCDate(thursday.getUTCDate()+4-(thursday.getUTCDay()||7));
  const isoYear=thursday.getUTCFullYear(), isoWeek=Math.ceil(((thursday-Date.UTC(isoYear,0,1))/864e5+1)/7);
  const weekKey=isoYear+"-W"+String(isoWeek).padStart(2,"0");
  const controllers={smart_hot_water:{blueprint:"smart_hot_water",daily:{[daily]:.5},monthly:{[month]:.5},total:{kwh_delta:.5},week:{kwh_delta:.5}}};
  add("savings",2,channel==="beta"?{controllers,provisional:{[provisional]:{smart_hot_water:.4,room_temp_climate_start_stop:1.2}},baseline:{freeze_day:day(-20)},periods:{week:{key:weekKey,days:1,saved_kwh:.5},month:{key:month,shown:true,days:20,saved_pct:7,saved_kwh:14},since_freeze:{days:1,saved_kwh:.5}}}:{controllers:{},periods:{month:{shown:true,days:20,saved_pct:7,saved_kwh:14}}}); add("solar",36,{solar_now_kw:1.4});
  const hourly=Array.from({length:24},(_,i)=>({ts:start+i*H,price:0.19+(i>16&&i<21?.11:0),solar:Math.max(0,3.8-Math.abs(i-12)*.7),out:6+Math.sin(i/24*Math.PI*2)*2}));
  const upcoming=Math.min(start+23*H,Math.floor(now/H)*H+H);
  add("plan","ok",{start,end:start+86400,day:day(0),now,ts:now,price_kind:"dynamic",price:hourly.map(x=>({ts:x.ts,v:tariff?x.price:null})),solar:hourly.map(x=>({ts:x.ts,kw:x.solar})),t_out:hourly.map(x=>({ts:x.ts,v:x.out,src:"forecast"})),actions:[{kind:"preheat",start:upcoming,end:upcoming+H}],house:{ok:true,target_c:21.5,band_k:[.5,1]},estimates:{cop:4.1,heat_kwh:36,heating_cost:tariff?2.3:null,dhw_kwh:4},saving_cost:tariff ? .16 : null});
  add("control","manual",{configured_entry_id:"demo-entry",native_control:{mode:mode==="advise"?"off":mode,phase:mode==="ask"||mode==="act"?"active":"shadow",features:roles,function_modes:Object.fromEntries(roles.map(r=>[r,mode])),requested_modes:Object.fromEntries(roles.map(r=>[r,mode])),qualification:"unverified",settings_status:"ready",function_backends:{damped_lwt_comfort_trim:"espaltherma_v2",smart_hot_water:"onecta",room_temp_climate_start_stop:"onecta"},functions:{room_temp_climate_start_stop:"idle"},native_advice:{decisions:{room_temp_climate_start_stop:"no_opportunity"},room_stop:{wait:null,on_below_c:20.5,stop_c:21.0,target_c:21.2,rest_min:45,run_min:60,own_plan:true,until:now+7200,planned:"rest"}},recovery_pending:false},advice_log:[{id:"demo-example",action:"Example forecast",blueprint:"cheap_hours_preheat",status:"suggested",ts:now-3600}]});
  add("emhass",emhass?"captured":"unavailable",emhass?{bridge_configured:true,bridge:{status:"captured",validation:"monitored",as_of:now,generated:now-600,shared_mode:"monitor",mapping:{entry_id:"demo-entry",revision:"example",step_seconds:900},series:[{start:now-1800,plan:.6,meter:.5,exact:true,reference:.8}],plan:[{start_utc:now,end_utc:now+900,watts:900}]}}:{bridge_configured:false});
  add("heat_cost_total",1.1,{unit_of_measurement:"EUR",tariff:{currency_status:"confirmed",currency:"EUR",yesterday:{day:day(-1),cost:1.55,normal_cost:1.7,saved:.15,kwh:7},periods:{week:{days:7,cost:12.3},month:{days:20,cost:37.5}}}});
  if(channel==="beta"){
    states["weather.demo_home"]={entity_id:"weather.demo_home",state:"partlycloudy",attributes:{temperature:6.5},last_updated:stamp};
    states["sensor.demo_price"]={entity_id:"sensor.demo_price",state:tariff?".19":"unavailable",attributes:{unit_of_measurement:"EUR/kWh"},last_updated:stamp};
    states["sensor.demo_room"]={entity_id:"sensor.demo_room",state:"21.1",attributes:{unit_of_measurement:"°C"},last_updated:stamp};
    states["sensor.demo_pv"]={entity_id:"sensor.demo_pv",state:"1400",attributes:{unit_of_measurement:"W"},last_updated:stamp};
  }
  return {states,entities,devices:{"demo-pump":{config_entry_id:"demo-entry",name:"Fictional Altherma",model:"EPRA12EAV3"}},lang,now,day,tp,days};
}
function report(msg,f) {
  const p=msg.service_data||{}, type=p.period_type||"month", key=p.period || (type==="day"?f.day(-1):type==="week"?`${f.day(0).slice(0,4)}-W52`:type==="year"?f.day(0).slice(0,4):f.day(-1).slice(0,7));
  return {response:{found:true,period_type:type,key,available:[key],finalised:true,data:{n_days:7,n_days_recorded:7,coverage_days:1,el_kwh:51,th_kwh:213,runtime_h:42,cycles:28,quality_mean:93,lwt_mean:33,return_mean:29,flow_mean:17.2,outdoor_mean:6.5,defrost_count:3},derived:{cop:4.18},days:f.days.slice(-7)}};
}
function readOnlySetup(msg) {
  const num=(key,label,value,def,min,max,step,unit)=>({key,label,kind:"number",value,default:def,min,max,step,unit,set:true,help:"Synthetic example only; changes cannot be saved."});
  const entity=(key,label,value,domain)=>({key,label,kind:"entity",value,domain,set:true,help:"Fictional example entity."});
  return {response:{entry_id:msg.service_data.entry_id,version:"2.0.0-beta.19",model:"EPRA12EAV3",checks:[],rules:{},fields:[
    num("plan_preheat_k","Preheat margin",1,1,0,3,.5,"K"),
    num("plan_coast_k","Coast margin",.5,.5,0,3,.5,"K"),
    num("price_factor","Import price factor",1,1,0,5,.01,""),
    num("price_adder","Import price addition",0,0,-1,1,.01,"EUR/kWh"),
    num("capacity_limit_kw","House capacity limit",3,3,1,20,.5,"kW"),
    entity("weather_entity","Weather forecast","weather.demo_home","weather"),
    entity("energy_import_price","Import electricity price","sensor.demo_price","sensor"),
    entity("indoor_temp_sensor","Room sensor","sensor.demo_room","sensor"),
    num("battery_target_soc","Battery target",60,60,0,100,1,"%")
  ]}};
}
const exactKeys=(value,keys)=>value && typeof value==="object" && Object.keys(value).length===keys.length && keys.every(k=>Object.hasOwn(value,k));
function denyDemo(message="Simulation only: live actions and unavailable reads are disabled.",code) {
  const notice=$("demo-action-status");
  if(notice)notice.textContent=message;
  const e=new Error(message); if(code)e.code=code; throw e;
}
function isolatedHass() {
  const f=fixture(), lang=f.lang;
  return {states:f.states,entities:f.entities,devices:f.devices,language:lang,locale:{language:lang},config:{time_zone:"UTC",currency:"EUR",unit_system:{temperature:"°C"}},user:{id:"demo-visitor",name:"Synthetic demo visitor",is_admin:channel==="beta"},connected:true, themes:{darkMode:$("theme").value==="dark"},
    callWS:async msg=>{
      if(msg.type==="history/history_during_period") return Object.fromEntries((msg.entity_ids||[]).filter(id=>f.states[id]).map(id=>[id,Array.from({length:48},(_,i)=>({s:f.states[id].state,a:{...f.states[id].attributes,...(id===stateId("thermal_power_live")?{lwt_c:31+Math.sin(i/5)*2}:{} )},lu:f.now-(47-i)*1800}))]));
      if(msg.type==="call_service"&&msg.domain==="daikin_cycle_ml"&&msg.service==="get_report") return report(msg,f);
      if(msg.type==="call_service"&&msg.domain==="daikin_cycle_ml"&&msg.service==="get_card_setup"){
        if(channel==="beta"&&msg.service_data?.entry_id===demoEntry&&msg.service_data.card==="planner"&&exactKeys(msg.service_data,["entry_id","card","language"])) return readOnlySetup(msg);
        return {response:{}};
      }
      // Only the released card's exact read-only preview shape has a canned response.
      if(channel==="beta"&&msg.type==="call_service"&&msg.domain==="daikin_cycle_ml"&&msg.service==="request_dhw_boost"&&msg.return_response===true&&exactKeys(msg.service_data,["entry_id"])&&msg.service_data.entry_id===demoEntry&&settings().week==="normal"){
        const notice=$("demo-action-status");if(notice)notice.textContent="Synthetic preview only. No reheat queued.";
        return {response:{state:"preview",reason:"solar",start_ts:f.now+3600,ready_by_ts:f.now+7200,target_c:49.5}};
      }
      if(msg.type==="daikin_cycle_ml/hot_water_week") return denyDemo("Simulation only: schedule preview was not saved; no command sent.",settings().week==="conflict"?"changed":"unauthorized");
      return denyDemo();
    },callService:async()=>denyDemo("Simulation only: no service calls."),callApi:async()=>denyDemo("Simulation only: no backend API.")};
}
class SafeDemo extends HTMLElement {
  setConfig(config) {this.tag=config.card; if(!/^daikin-(daily-summary|efficiency|performance|building|reports|planner)-card$/.test(this.tag)) throw new Error("Unknown demo card");}
  connectedCallback(){cards.add(this);this.refresh();}
  disconnectedCallback(){cards.delete(this);}
  set hass(_provider){this.refresh();}
  getCardSize(){return this.el?.getCardSize?.()||4;}
  refresh(){if(!this.isConnected||!this.tag)return; if(!this.el){this.el=document.createElement(this.tag);this.lang=settings().lang;this.el.setConfig({language:this.lang,...(this.tag==="daikin-planner-card"?{default_tab:"today"}:{})});this.append(this.el);} else if(this.lang!==settings().lang){this.lang=settings().lang;this.el.setConfig({language:this.lang});}this.el.hass=isolatedHass();}
}
customElements.define("dcm-safe-demo",SafeDemo);
function addJSON(parent, value){const s=document.createElement("script");s.type="application/json";s.textContent=JSON.stringify(value);parent.append(s);}
function loadModule(src){return new Promise((resolve,reject)=>{const s=document.createElement("script");s.src=src;s.onload=resolve;s.onerror=reject;document.head.append(s);});}
async function mount(release){
  const host=$("cards"), provider=document.createElement("ha-embed-provider");provider.id="mock-provider";
  addJSON(provider,{entities:Object.values(fixture().states).map(s=>({entity_id:s.entity_id,state:s.state,attributes:s.attributes,platform:"daikin_cycle_ml",device_id:"demo-pump"})),devices:[{id:"demo-pump",name:"Fictional Altherma"}]});
  for(const tag of release.cards){const el=document.createElement("ha-embed-card");addJSON(el,{type:"custom:dcm-safe-demo",card:tag});provider.append(el);}
  // Load the official embedding runtime first, as required by HA's custom-card docs.
  let embedded=false;
  try {
    await Promise.race([import("https://demo.home-assistant.io/embed.js"),new Promise((_,reject)=>setTimeout(()=>reject(new Error("Embed timed out")),7000))]);
    await Promise.race([customElements.whenDefined("ha-embed-provider"),new Promise((_,reject)=>setTimeout(()=>reject(new Error("Embed element missing")),3000))]);embedded=true;
  } catch(_error){ /* Standalone rendering is still available. */ }
  // The published custom element modules are local copies from two immutable release commits.
  for(const name of release.modules) await loadModule(`assets/${name}`);
  try {
    if(!embedded) throw new Error("Embed unavailable");host.replaceChildren(provider);
    // If official embed changes or is blocked, the original DCM cards still render offline.
    await new Promise((resolve,reject)=>{let tries=0; const t=setInterval(()=>{if(cards.size===release.cards.length){clearInterval(t);resolve();}else if(++tries>30){clearInterval(t);reject(new Error("Embed did not mount"));}},100);});
    $("status").textContent="Home Assistant demo frontend · synthetic data";
  } catch(_error){
    host.replaceChildren();for(const tag of release.cards){const el=document.createElement("dcm-safe-demo");el.setConfig({card:tag});host.append(el);}
    $("status").textContent="Standalone preview (official HA demo frontend unavailable) · original DCM cards, synthetic data";
  }
  refresh();
}
function refresh(){const theme=$("theme").value;document.documentElement.dataset.theme=theme;document.documentElement.lang=$("language").value;const p=$("mock-provider");if(p){if(theme==="auto")p.removeAttribute("color-scheme");else p.setAttribute("color-scheme",theme);}for(const el of cards)el.refresh();}
for(const id of ["theme","scenario","language","mode","tariff","emhass","week-scenario","learning-scenario"])$(id).addEventListener("change",refresh);
try {const release=await fetch("release.json").then(r=>{if(!r.ok)throw new Error("No release manifest");return r.json();});
  $("title").textContent=`Daikin Cycle ML · ${release.channel}`;$("version").textContent=`Published ${release.tag} · ${release.cards.length} native cards · ${release.commit.slice(0,8)}`;
  channel=release.channel;
  $("mode-label").hidden=$("price-label").hidden=$("emhass-label").hidden=$("beta-options").hidden=channel!=="beta";
  if(channel==="beta")release.cards=["daikin-planner-card",...release.cards.filter(tag=>tag!=="daikin-planner-card")];
  await mount(release);
} catch(error){$("status").textContent=`Demo could not load: ${error.message}`;}
