"""Mounted native cards keep displayed units, report selections and keyboard state coherent."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONT = Path(__file__).resolve().parents[1] / 'custom_components/daikin_cycle_ml/frontend'
BROWSER = r'''
const assert = require('node:assert/strict'),fs=require('node:fs');
const path=require('node:path'),{chromium}=require('playwright');
const dir=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
const b=await chromium.launch({args:['--disable-dev-shm-usage']});
try {
 const p=await b.newPage({viewport:{width:390,height:900}});await p.setContent('<main></main>');
 for(const kind of ['building','performance','reports','efficiency']) {
  await p.addScriptTag({path:path.join(dir,'daikin-'+kind+'-card.js')});
  for(const file of fs.readdirSync(dir).filter(f=>f.startsWith('dcm-'+kind+'-')&&f.endsWith('.js'))) await p.addScriptTag({path:path.join(dir,file)});
 }
 const result=await p.evaluate(async()=>{
  const now=new Date().toISOString();
  const sensors={building_heat_loss:{state:'200',attributes:{published:true,t_in_mean:20}},building_peak_load:{state:'4',attributes:{profile:{floor_area_m2:144},design_temp_c:-7}},building_heat_balance:{state:'1',attributes:{mode:'charging',heat_pump_kw:2,house_loss_kw:1}},hp_specs:{state:'model',attributes:{model:'model',points:[{t_out:7,t_lwc:35,hmax:10,cop:4}],rps_min:10,rps_max:80}},thermal_power_live:{state:'2',attributes:{input_power_w:500,input_cop:4,input_rps:30,lwt_c:35,outdoor_c:7,return_c:30,input_flow_lmin:9}},last_month_report:{state:'ok',attributes:{}},current_cycle:{state:'heating',attributes:{}},heating_active:{state:'on',attributes:{}},compressor_running:{state:'on',attributes:{}},buh_active:{state:'off',attributes:{}}};
  const makeHass=(other={})=>{const states={},entities={};for(const [role,st] of Object.entries(sensors)){const id=(['heating_active','compressor_running','buh_active'].includes(role)?'binary_sensor':'sensor')+'.test_'+role;states[id]={...st,entity_id:id,last_updated:now,last_changed:now};entities[id]={device_id:'dev',platform:'daikin_cycle_ml',translation_key:role,config_entry_id:'dcm-entry'};} states['sensor.test_pv']={state:'0',attributes:{unit_of_measurement:'W'},last_updated:now};return {states,entities,devices:{dev:{config_entry_id:'dcm-entry'}},language:'en',user:{id:'alice',is_admin:true},connected:true,config:{unit_system:{temperature:'°C'},time_zone:'Europe/Brussels'},...other};};
  const mount=(kind,hass,config={})=>{const card=document.createElement('daikin-'+kind+'-card');document.querySelector('main').append(card);card.setConfig({device_id:'dev',...config});card.hass=hass;return card;};let seq=0;
  const change=(card,id,state,attrs)=>{const h=card.hass,prev=h.states[id];card.hass={...h,states:{...h.states,[id]:{...prev,state,attributes:attrs??prev.attributes,last_updated:new Date(Date.parse(now)+ ++seq*1000).toISOString()}}};};
  const tick=()=>new Promise(r=>setTimeout(r,5));const key=(el,k)=>el.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true,composed:true}));const out={};
  {const card=mount('building',makeHass(),{pv_entity:'sensor.test_pv'});const pvs=[];
   for(const [v,unit] of [[1000,'mW'],[1.5,'MW'],[1.5,'kW'],[4,'kWh'],[4,undefined]]){change(card,'sensor.test_pv',String(v),{unit_of_measurement:unit});pvs.push(card._m.live.pv);}out.pvs=pvs;
   change(card,'binary_sensor.test_compressor_running','unknown');change(card,'binary_sensor.test_buh_active','unknown');out.buildingUnknownDraw=card._m.live.el;
   change(card,'binary_sensor.test_compressor_running','off');change(card,'binary_sensor.test_buh_active','off');out.buildingKnownZero=card._m.live.el;
   change(card,'binary_sensor.test_buh_active','on');out.buildingKnownDraw=card._m.live.el;
   const q=s=>card.shadowRoot.querySelector(s),tab=s=>q('[role=tab][data-tab="'+s+'"]');tab('live').focus();key(tab('live'),'ArrowRight');
   out.buildingTab=[card._m.tab,card.shadowRoot.activeElement?.dataset.tab,q('[role=tabpanel]')?.getAttribute('aria-labelledby')??null,[...card.shadowRoot.querySelectorAll('[role=tab]')].filter(e=>e.tabIndex===0).length];key(card.shadowRoot.activeElement,'End');out.buildingEnd=card._m.tab;key(card.shadowRoot.activeElement,'Home');out.buildingHome=card._m.tab;card.remove();}
  {const card=mount('performance',makeHass()),q=s=>card.shadowRoot.querySelector(s);change(card,'binary_sensor.test_buh_active','unavailable');out.performanceBackup=q('.cond > div:last-child .v').textContent;change(card,'binary_sensor.test_buh_active','off');out.performanceBackupOff=q('.cond > div:last-child .v').textContent;change(card,'binary_sensor.test_buh_active','on');out.performanceBackupOn=q('.cond > div:last-child .v').textContent;change(card,'binary_sensor.test_buh_active','off');change(card,'sensor.test_current_cycle','cooling');change(card,'sensor.test_thermal_power_live','-2');out.performanceCooling=[card._m.loads.thermal,card._m.live.heat,card._m.headroom,!!q('.room'),card.shadowRoot.querySelectorAll('.house').length];card.remove();}
  {const calls=[];const h=makeHass({callWS:req=>new Promise(resolve=>calls.push({req,resolve}))});const card=mount('reports',h),q=s=>card.shadowRoot.querySelector(s);
   const respond=(i,key,type,mode)=>calls[i].resolve({response:{found:true,key,period_type:type,mode,against:'previous',available:[key],finalised:true,data:{el_kwh:mode==='all'?100:10,th_kwh:20},derived:{},compare:{}}});respond(0,'2026-12','month','all');await tick();const select=q('[data-ctl="mode"]');select.value='heating';select.dispatchEvent(new Event('change',{bubbles:true}));out.reportsModePending=[!!q('.panel'),!!q('[role=status]')];respond(1,'2026-12','month','heating');await tick();out.reportsFreshPanel=!!q('.panel');const type=q('[data-ctl="type"]');type.value='week';type.dispatchEvent(new Event('change',{bubbles:true}));out.reportsTypePending=[!!q('.panel'),q('[data-ctl="key"]').value];respond(2,'2026-W52','week','heating');await tick();const tab=s=>q('[role=tab][data-tab="'+s+'"]');tab('overview').focus();key(tab('overview'),'ArrowRight');out.reportsTab=[card._m.ui.tab,card.shadowRoot.activeElement?.dataset.tab,q('[role=tabpanel]')?.getAttribute('aria-labelledby')??null,[...card.shadowRoot.querySelectorAll('[role=tab]')].filter(e=>e.tabIndex===0).length];key(card.shadowRoot.activeElement,'End');out.reportsEnd=card._m.ui.tab;key(card.shadowRoot.activeElement,'Home');out.reportsHome=card._m.ui.tab;card.remove();}
  {const C=DaikinReportsCardParts.charts,m=document.createElement('div');m.innerHTML=C.chart({title:'Negative savings',labels:['a','b'],f:(v,d)=>Number(v).toFixed(d),bars:{values:[-10,-8],name:'Savings',dec:1},decL:1});document.querySelector('main').append(m);const bars=[...m.querySelectorAll('rect')].filter(x=>x.querySelector('title'));out.negativeBars=bars.every(x=>Number(x.getAttribute('y'))>=16&&Number(x.getAttribute('y'))+Number(x.getAttribute('height'))<=138.1);out.negativeZero=Array.from(m.querySelectorAll('.ax')).some(x=>Number(x.textContent)===0);out.negativeBarCount=bars.length;m.remove();}
  {const roomId='climate.room',t=Date.now()/1000-1800;const hist={[roomId]:[{s:'heat',a:{current_temperature:68,temperature_unit:'°F'},lu:t},{s:'auto',lu:t+300},{s:'unavailable',lu:t+600},{s:'heat',lu:t+900},{s:'heat',a:{current_temperature:21,temperature_unit:'°C'},lu:t+1200}]};const h=makeHass({callWS:async()=>hist});h.states[roomId]={state:'heat',attributes:{current_temperature:21,temperature_unit:'°C'},last_updated:now};const card=mount('efficiency',h,{room_entity:roomId});await tick();out.roomHistory=card._buf.room.map(x=>x.room);card.remove();}
  return out;
 });
 const expected={pvs:[.001,1500,1.5,null,.004],buildingUnknownDraw:null,buildingKnownZero:0,buildingKnownDraw:.5,buildingTab:['overview','overview','building-tab-overview',1],buildingEnd:'profile',buildingHome:'live',performanceBackup:'—',performanceBackupOff:'Off',performanceBackupOn:'On',performanceCooling:[null,-2,null,false,1],reportsModePending:[false,true],reportsFreshPanel:true,reportsTypePending:[false,''],reportsTab:['energy','energy','reports-tab-energy',1],reportsEnd:'compare',reportsHome:'overview',negativeBars:true,negativeZero:true,negativeBarCount:2,roomHistory:[20,20,null,null,21]};
 const differences={};for(const [k,v] of Object.entries(expected)){try{assert.deepEqual(result[k],v);}catch(err){differences[k]={actual:result[k],expected:v};}}if(Object.keys(differences).length){console.error(JSON.stringify(differences));process.exitCode=1;}
}finally{await b.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
'''


def test_native_measurement_and_navigation_contracts() -> None:
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required')
    if subprocess.run([node, '-e', "require('playwright')"], capture_output=True, check=False).returncode:
        pytest.skip('Playwright is required')
    result = subprocess.run([node, '-e', BROWSER], input=json.dumps(str(FRONT)), text=True, capture_output=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
