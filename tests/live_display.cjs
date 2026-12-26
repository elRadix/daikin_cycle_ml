const assert = require("node:assert/strict");
global.window = {};
for (const part of ["performance-model","efficiency-data","efficiency-live-ui","efficiency-ui","building-model","building-live"])
  require("../custom_components/daikin_cycle_ml/frontend/dcm-" + part + ".js");
const t = Date.now()/1000;
const a = { report_hold:"mixed_reports", hydraulics_source_unavailable:true, input_cop:99,
  display_readings:{reported_heat_kw:[2.96,t-7],input_rps:[16,t-20], input_power_w:[529.08,t-30], lwt_c:[28.5,t-7],
    return_c:[26,t-7],outdoor_c:[8.1,t-68],lw_setpoint_c:[30.9,t-127],input_flow_lmin:[17,t-7],input_cop:[9,t]} };
const id="sensor.daikin_cycle_ml_thermal_power_live", ids={thermal_power_live:id,compressor_running:"binary_sensor.daikin_cycle_ml_compressor_running",heating_active:"binary_sensor.daikin_cycle_ml_heating_active"};
const tp={state:"unknown",attributes:a,last_updated:new Date(t*1000).toISOString()};
// Fresh staggered readings belong to the space-heating circuit only when its mode is confirmed.
const h={states:{[id]:tp,[ids.compressor_running]:{state:"on",attributes:{}},[ids.heating_active]:{state:"on",attributes:{}}}};
const perf=window.DaikinPerformanceCardParts.model, eff=window.DaikinEfficiencyCardParts.data;
const b=window.DaikinBuildingCardParts.live.model(h,{},ids,{battery:{heat:null,indoor:null,outdoor:null},profile:[]});
assert.deepEqual([b.lwt,b.ret,b.dt,b.flow,b.el],[28.5,26,null,17,0.52908]);
const withoutMode={states:{[id]:tp,[ids.compressor_running]:h.states[ids.compressor_running]}};
const unknownBuilding=window.DaikinBuildingCardParts.live.model(withoutMode,{},ids,{battery:{heat:null,indoor:null,outdoor:null},profile:[]});
assert.equal(unknownBuilding.unknownScope,true);
assert.deepEqual([unknownBuilding.lwt,unknownBuilding.ret,unknownBuilding.dt,unknownBuilding.flow,unknownBuilding.el,unknownBuilding.reportedHeat],[null,null,null,null,null,null]);
const m=perf.buildModel(h,{},t);
assert.equal(m.key,"data_missing");
assert.deepEqual([m.live.rps,m.live.power,m.live.heat,m.live.cop,m.live.target],[16,529.08,null,null,null]);
const buf=eff.parseHistory({[id]:[{s:"unknown",a,lu:t-1}]},ids);
assert.equal(buf.samples[0].lwt,28.5);
eff.appendLive(buf,h,ids,t+1);
assert.equal(buf.samples.at(-1).power,529.08);
const v=eff.buildModel(h,{},buf,t,"1h").live;
assert.deepEqual([v.ret,v.out,v.dt,v.cop,v.hydraulicsUnavailable],[26,8.1,null,null,true]);
assert.deepEqual([b.reportedHeat,v.reportedHeat,m.live.reportedHeat],[2.96,2.96,2.96]);
assert.equal(eff.sampleOf(t+121,"unknown",a).power,null);
assert.equal(perf.buildModel(h,{},t+121).live.rps,null);
assert.equal(eff.sampleOf(t-8,"unknown",a).lwt,null);
tp.state="unavailable";
assert.equal(perf.buildModel(h,{},t).live.rps,null);
assert.equal(eff.sampleOf(t,tp.state,a).lwt,null);
