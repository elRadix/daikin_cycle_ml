/* All data below is invented. Never use a diagnostic, user configuration or transport. */
const $ = id => document.getElementById(id);
const H = 3600;
const roles = ["damped_lwt_comfort_trim", "smart_hot_water", "solar_boost", "cheap_hours_preheat", "room_temp_climate_start_stop", "mild_weather_turnover_guard", "learning_phase_guard", "p1p2_curve_sync", "quiet_hours"];
const cards = new Set();
const stateId = (role, binary=false) => `${binary ? "binary_sensor" : "sensor"}.daikin_cycle_ml_${role}`;
const settings = () => ({scenario:$("scenario").value, lang:$("language").value, mode:$("mode").value, tariff:$("tariff").checked, emhass:$("emhass").checked});
function fixture() {
  const {scenario,lang,mode,tariff,emhass} = settings(), now = Math.floor(Date.now()/1000), start = Math.floor(now/86400)*86400;
  const day = offset => new Date((start+offset*86400)*1000).toISOString().slice(0,10);
  const states = {}, entities = {}, stamp = new Date(now*1000).toISOString();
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
  add("dhw_usage",4,{tank_installed:true,tank_c:46.8,reason:"learning",litres:230}); add("savings",2,{controllers:{},periods:{month:{shown:true,days:20,saved_pct:7,saved_kwh:14}}}); add("solar",36,{solar_now_kw:1.4});
  const hourly=Array.from({length:24},(_,i)=>({ts:start+i*H,price:0.19+(i>16&&i<21?.11:0),solar:Math.max(0,3.8-Math.abs(i-12)*.7),out:6+Math.sin(i/24*Math.PI*2)*2}));
  const upcoming=Math.min(start+23*H,Math.floor(now/H)*H+H);
  add("plan","ok",{start,end:start+86400,day:day(0),now,ts:now,price_kind:"dynamic",price:hourly.map(x=>({ts:x.ts,v:tariff?x.price:null})),solar:hourly.map(x=>({ts:x.ts,kw:x.solar})),t_out:hourly.map(x=>({ts:x.ts,v:x.out,src:"forecast"})),actions:[{kind:"preheat",start:upcoming,end:upcoming+H}],house:{ok:true,target_c:21.5,band_k:[.5,1]},estimates:{cop:4.1,heat_kwh:36,heating_cost:tariff?2.3:null,dhw_kwh:4},saving_cost:tariff ? .16 : null});
  add("control","manual",{configured_entry_id:"demo-entry",native_control:{mode:mode==="advise"?"off":mode,phase:mode==="ask"||mode==="act"?"active":"shadow",features:roles,function_modes:Object.fromEntries(roles.map(r=>[r,mode])),requested_modes:Object.fromEntries(roles.map(r=>[r,mode])),qualification:"unverified",recovery_pending:false},advice_log:[{id:"demo-example",action:"Example forecast",blueprint:"cheap_hours_preheat",status:"suggested",ts:now-3600}]});
  add("emhass",emhass?"captured":"unavailable",emhass?{bridge_configured:true,bridge:{status:"captured",validation:"monitored",as_of:now,generated:now-600,shared_mode:"monitor",mapping:{entry_id:"demo-entry",revision:"example",step_seconds:900},series:[{start:now-1800,plan:.6,meter:.5,exact:true,reference:.8}],plan:[{start_utc:now,end_utc:now+900,watts:900}]}}:{bridge_configured:false});
  add("heat_cost_total",1.1,{unit_of_measurement:"EUR",tariff:{currency_status:"confirmed",currency:"EUR",yesterday:{day:day(-1),cost:1.55,normal_cost:1.7,saved:.15,kwh:7},periods:{week:{days:7,cost:12.3},month:{days:20,cost:37.5}}}});
  return {states,entities,devices:{"demo-pump":{config_entry_id:"demo-entry",name:"Fictional Altherma",model:"EPRA12EAV3"}},lang,now,day,tp,days};
}
function report(msg,f) {
  const p=msg.service_data||{}, type=p.period_type||"month", key=p.period || (type==="day"?f.day(-1):type==="week"?`${f.day(0).slice(0,4)}-W52`:type==="year"?f.day(0).slice(0,4):f.day(-1).slice(0,7));
  return {response:{found:true,period_type:type,key,available:[key],finalised:true,data:{n_days:7,n_days_recorded:7,coverage_days:1,el_kwh:51,th_kwh:213,runtime_h:42,cycles:28,quality_mean:93,lwt_mean:33,return_mean:29,flow_mean:17.2,outdoor_mean:6.5,defrost_count:3},derived:{cop:4.18},days:f.days.slice(-7)}};
}
function isolatedHass() {
  const f=fixture(), lang=f.lang;
  return {states:f.states,entities:f.entities,devices:f.devices,language:lang,locale:{language:lang},config:{time_zone:"UTC",currency:"EUR",unit_system:{temperature:"°C"}},user:{id:"demo-visitor",name:"Demo visitor",is_admin:false},connected:true, themes:{darkMode:$("theme").value==="dark"},
    callWS:async msg=>{
      if(msg.type==="history/history_during_period") return Object.fromEntries((msg.entity_ids||[]).filter(id=>f.states[id]).map(id=>[id,Array.from({length:48},(_,i)=>({s:f.states[id].state,a:{...f.states[id].attributes,...(id===stateId("thermal_power_live")?{lwt_c:31+Math.sin(i/5)*2}:{} )},lu:f.now-(47-i)*1800}))]));
      if(msg.type==="call_service"&&msg.domain==="daikin_cycle_ml"&&msg.service==="get_report") return report(msg,f);
      if(msg.type==="call_service"&&msg.domain==="daikin_cycle_ml"&&msg.service==="get_card_setup") return {response:{}};
      throw new Error("Simulation only: live actions and unavailable reads are disabled.");
    },callService:async()=>{throw new Error("Simulation only: no service calls.");},callApi:async()=>{throw new Error("Simulation only: no backend API.");}};
}
class SafeDemo extends HTMLElement {
  setConfig(config) {this.tag=config.card; if(!/^daikin-(daily-summary|efficiency|performance|building|reports|planner)-card$/.test(this.tag)) throw new Error("Unknown demo card");}
  connectedCallback(){cards.add(this);this.refresh();}
  disconnectedCallback(){cards.delete(this);}
  set hass(_provider){this.refresh();}
  getCardSize(){return this.el?.getCardSize?.()||4;}
  refresh(){if(!this.isConnected||!this.tag)return; if(!this.el){this.el=document.createElement(this.tag);this.lang=settings().lang;this.el.setConfig({language:this.lang});this.append(this.el);} else if(this.lang!==settings().lang){this.lang=settings().lang;this.el.setConfig({language:this.lang});}this.el.hass=isolatedHass();}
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
for(const id of ["theme","scenario","language","mode","tariff","emhass"])$(id).addEventListener("change",refresh);
try {const release=await fetch("release.json").then(r=>{if(!r.ok)throw new Error("No release manifest");return r.json();});
  $("title").textContent=`Daikin Cycle ML · ${release.channel}`;$("version").textContent=`Published ${release.tag} · ${release.cards.length} native cards · ${release.commit.slice(0,8)}`;
  $("mode-label").hidden=$("price-label").hidden=$("emhass-label").hidden=release.channel!=="beta";await mount(release);
} catch(error){$("status").textContent=`Demo could not load: ${error.message}`;}
