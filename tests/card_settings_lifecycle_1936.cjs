/* #1936/#1937/#1938/#1939: actual cards, save rejection/explicit retry/readback/concurrent edit,
   offline same actor, rebind pending write, identity downgrade and relocalization.
   Synthetic HA payload + in-memory service responses; no external traffic.
   Usage node card-save-rebind.cjs fixture.json frontend result.json [mobile|desktop|mixed] */
const fs=require("node:fs"),path=require("node:path"),{chromium}=require("playwright");
const [fixture,front,out,layout=process.env.DCM_SETTINGS_LAYOUT||"mixed"]=process.argv.slice(2);
const cards=JSON.parse(fs.readFileSync(fixture,"utf8")).filter(c=>!process.env.CARD_FILTER||c.tag.includes(process.env.CARD_FILTER));
const spec={
 "daikin-daily-summary-card":["short_run_threshold_min","21","22","23"],
 "daikin-efficiency-card":["good_dt_threshold_k","5.5","6","6.5"],
 "daikin-performance-card":["compressor_rps_threshold","4","5","6"],
 "daikin-building-card":["indoor_temp_sensor","sensor.fixture_room_a","sensor.fixture_room_b","sensor.fixture_room_c"],
 "daikin-reports-card":["degree_day_scheme","nl18","be1515","fr18"],
 "daikin-planner-card":["energy_tank","10","20","30"],
};
const report={seed:0x1536703,layout,mounts:[],checks:[]};
(async()=>{
const browser=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
try{
for(const [i,card] of cards.entries()){
 const mobile=layout==="mobile"||layout==="mixed"&&i%2===0,width=mobile?390:1280,lang=mobile?"nl":"en";
 const p=await browser.newPage({viewport:{width,height:mobile?780:960},hasTouch:mobile,locale:lang,colorScheme:mobile?"dark":"light"});
 const row={card:card.tag,width,lang,checks:[],errors:[],requests:[],tabs:[]};
 p.on("pageerror",e=>row.errors.push(e.message));await p.route("**/*",route=>{row.requests.push(route.request().url());return route.abort()});
 const check=(name,ok,details)=>{const r={card:card.tag,width,name,ok,details};row.checks.push(r);report.checks.push(r);console.log(card.tag,width,name,ok?"PASS":"FAIL",ok?"":JSON.stringify(details));};
 try{
  await p.setContent('<html lang="'+lang+'" style="--card-background-color:'+(mobile?'#20252a':'#fff')+';--primary-text-color:'+(mobile?'#f1f3f5':'#18232c')+';--secondary-text-color:'+(mobile?'#b4bbc3':'#4e5e6b')+'"><body style="margin:8px;font:14px Arial,sans-serif"><main></main></body></html>');
  await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.cssText='display:block;color:var(--primary-text-color);background:var(--card-background-color)';}});customElements.define('ha-form',class extends HTMLElement {});"});
  await p.addScriptTag({content:card.files.map(f=>fs.readFileSync(path.join(front,path.basename(f)),"utf8")).join("\n;\n")});
  await p.evaluate(({card,lang,mobile})=>{
   const base=structuredClone(card.c),fixed=Date.parse(base.now||"2026-12-15T12:00:00Z");
   if(Number.isFinite(fixed))Date.now=()=>fixed;
   const el=document.querySelector("main").appendChild(document.createElement(card.tag));el.setConfig({...base.config});
   const hub=window.hub={el,card,base,entry:"entry-A",lang,connected:true,actor:"admin-1",admin:true,store:{"entry-A":{},"entry-B":{}},pending:[],writes:[],reads:[],unintended:[]};
   hub.apply=(changes={})=>{
    Object.assign(hub,changes);
    const c=structuredClone(base),entry=hub.entry,lang=hub.lang;
    for(const [id,e] of Object.entries(c.entities))if(e.platform==="daikin_cycle_ml"){
      e.device_id="device-"+entry;e.config_entry_id=entry;
      if(c.states[id]?.attributes&&Object.hasOwn(c.states[id].attributes,"configured_entry_id"))c.states[id].attributes.configured_entry_id=entry;
    }
    for(const room of ["a","b","c"]){const id="sensor.fixture_room_"+room;c.states[id]={state:"21.0",attributes:{device_class:"temperature",unit_of_measurement:"°C",friendly_name:"Synthetic room "+room}};c.entities[id]={platform:"fixture"};}
    c.devices={["device-"+entry]:{config_entry_id:entry,config_entries:[entry],model:"EPRA12EAV3"}};
    el.hass={...c,config:{time_zone:"Europe/Brussels",currency:"EUR",...(c.hass_config||c.ha_config||c.config)},language:lang,locale:{language:lang},themes:{darkMode:mobile},user:{id:hub.actor,is_admin:hub.admin},connected:hub.connected,
      callWS:async m=>{
       if(m.service==="get_card_setup"){
         const d=m.service_data,resp=structuredClone(card.setup[d.language]||card.setup.en);resp.entry_id=d.entry_id;resp.model="MODEL-"+d.entry_id;
         const committed=hub.store[d.entry_id]||{};
         resp.fields=resp.fields.map(f=>Object.hasOwn(committed,f.key)?{...f,value:committed[f.key]??f.default,set:committed[f.key]!==null}:f);
         hub.reads.push({entry:d.entry_id,lang:d.language,committed:{...committed}});return {response:resp};
       }
       if(m.service==="set_card_settings")return new Promise((resolve,reject)=>{const rec={data:structuredClone(m.service_data),actor:hub.actor,resolve,reject,done:false};hub.writes.push({data:rec.data,actor:rec.actor});hub.pending.push(rec);});
       if(m.service==="get_report")return {response:{...card.report,mode:m.service_data?.mode}};
       if(m.type==="blueprint/list")return card.inventory||{};
       if(m.type==="daikin_cycle_ml/native_commission")return {};
       return c.history||{};
      },callService:async(...a)=>hub.unintended.push(a)};
   };
   hub.finish=(index,ok)=>{
    const rec=hub.pending[index];if(!rec||rec.done)throw Error("bad write index");
    rec.done=true;if(!ok){rec.reject(new Error("Settings changed elsewhere; refresh before retry"));return;}
    Object.assign(hub.store[rec.data.entry_id],rec.data.settings);rec.resolve({response:{changed:Object.keys(rec.data.settings)}});
   };
   hub.apply();
  },{card,lang,mobile});
  const host=p.locator(card.tag),[key,v1,v2,v3]=spec[card.tag];
  const click=async l=>mobile?l.tap({timeout:1800}):l.click({timeout:1800});
  const openAll=async()=>{await host.evaluate(el=>{for(const d of el.shadowRoot.querySelectorAll("details"))d.open=true;});await p.waitForTimeout(35);};
  const field=()=>host.locator('[data-sf="'+key+'"]').filter({visible:true}).first();
  const ensureField=async()=>{await host.locator('[data-sf="'+key+'"]').first().waitFor({state:"attached",timeout:3500});await openAll();await field().waitFor({timeout:1800});};
  const saveButton=()=>host.locator('[data-ds="save"],[data-st="save"]').filter({visible:true}).first();
  const setField=async v=>{const f=field();if(await f.evaluate(e=>e.tagName==="SELECT"))await f.selectOption(v);else await f.fill(v);};
  const counts=()=>p.evaluate(()=>({writes:hub.writes.length,reads:hub.reads.length,unintended:hub.unintended.length}));
  const snap=()=>host.evaluate((el,key)=>{
   const root=el.shadowRoot,visible=e=>e&&e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0;
   const e=[...root.querySelectorAll("[data-sf]")].find(x=>x.dataset.sf===key&&visible(x));
   const b=[...root.querySelectorAll('[data-ds="save"],[data-st="save"]')].find(visible);
   const statuses=[...root.querySelectorAll('[role=status],.dsa .err,.dsa .ok')].filter(visible).map(x=>x.textContent);
   return {value:e?.value??null,disabled:e?.disabled??null,focused:root.activeElement===e,canSave:!!b&&!b.disabled,statuses,tab:el._m?.tab,planner:el._stg?{entry:el._stg.entry,draft:el._stg.draft,msg:el._stg.msg,error:el._stg.error,busy:el._stg.busy,loading:el._stg.loading,data:!!el._stg.data}:null,setupEntry:el._setup?.state?.entry,
      writes:hub.writes.length,store:structuredClone(hub.store),entry:hub.entry,actor:hub.actor};
  },key);
  const apply=async change=>{await p.evaluate(c=>hub.apply(c),change);await openAll();};
  const finish=async(index,ok)=>{await p.evaluate(({index,ok})=>hub.finish(index,ok),{index,ok});await openAll();};
  const awaitCount=async n=>p.waitForFunction(n=>hub.writes.length>=n,n,{timeout:2500});
  // Real tab navigation before entering settings. One pass only, no screenshot matrix.
  const tabs=await host.evaluate(el=>[...el.shadowRoot.querySelectorAll('[role=tab][data-tab]')].filter(e=>e.getBoundingClientRect().width).map(e=>e.dataset.tab));
  for(const name of tabs){
   const t=host.locator('[role=tab][data-tab="'+name+'"]').filter({visible:true}).first();
   if(mobile)await click(t);else{await t.focus();await p.keyboard.press("Enter");}
   const ok=await t.getAttribute("aria-selected")==="true";row.tabs.push({name,selected:ok});
  }
  check("actual tab navigation",row.tabs.every(t=>t.selected),row.tabs);
  const settings=host.locator('[data-card-settings],[data-planner-settings]').first();
  if(mobile)await click(settings);else{await settings.focus();await p.keyboard.press("Enter");}
  await openAll();await field().waitFor({timeout:2500});await openAll();
  const initial=await snap();
  if(process.env.DCM_SETTINGS_SHOT_DIR&&card.tag==="daikin-planner-card")await host.screenshot({path:path.join(process.env.DCM_SETTINGS_SHOT_DIR,"planner-"+width+"-clean.png")});
  await setField(v1);await field().focus();
  await apply({});let s=await snap();
  check("live refresh preserves dirty value and keyboard focus",s.value===v1&&s.focused&&s.writes===0,s);
  if(card.tag==="daikin-planner-card"){
    // An abandoned gesture must not send anything. Chromium drives real
    // mouse input or a touch-cancel; this is not a synthesized Save click.
    await saveButton().scrollIntoViewIfNeeded();
    const box=await saveButton().boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2;
    if(mobile){
      const cdp=await p.context().newCDPSession(p);
      await cdp.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[{x,y}]});
      await cdp.send("Input.dispatchTouchEvent",{type:"touchCancel",touchPoints:[]});
      await cdp.detach();
    }else{
      await p.mouse.move(x,y);await p.mouse.down();
      await p.mouse.move(Math.min(width-20,x+Math.max(150,box.width*2)),y);await p.mouse.up();
    }
    await openAll();s=await snap();
    check("cancelled Save gesture issues no write and retains draft",s.writes===0&&s.value===v1,s);
    await field().focus();
  }
  if(process.env.DCM_SETTINGS_SHOT_DIR&&card.tag==="daikin-planner-card")await host.screenshot({path:path.join(process.env.DCM_SETTINGS_SHOT_DIR,"planner-"+width+"-dirty.png")});
  await p.evaluate(()=>{hub.clicks=[];for(const type of ["pointerdown","pointerup","click","change"])hub.el.shadowRoot.addEventListener(type,e=>{const a=e.composedPath()[0];hub.clicks.push([type,a?.tagName,a?.dataset?.st,a?.dataset?.ds,a?.dataset?.sf]);},true);});
  await click(saveButton());try{await awaitCount(1);check("first deliberate save click not swallowed after focused edit",true,{events:await p.evaluate(()=>hub.clicks)});}catch(e){
    row.saveDiagnostic=await snap();row.firstClick=await p.evaluate(()=>hub.clicks);console.log("save diagnostic",JSON.stringify({state:row.saveDiagnostic,events:row.firstClick}));
    await click(saveButton());await awaitCount(1);
    check("first deliberate save click not swallowed after focused edit",false,{state:row.saveDiagnostic,events:row.firstClick});
  }await finish(0,false);
  s=await snap();check("rejected save keeps attempted value without duplicate request",s.value===v1&&s.canSave&&s.writes===1,s);
  await field().press("Tab");await openAll();
  if(card.tag==="daikin-planner-card"){await saveButton().focus();await p.keyboard.press("Enter");}
  else await click(saveButton());
  await awaitCount(2);
  s=await snap();const editAllowed=s.disabled===false;
  if(editAllowed){await setField(v2);await field().focus();}
  const during=await snap();check("only explicit retry is sent",during.writes===2&&(!editAllowed||during.value===v2),during);
  const readsBefore=(await counts()).reads;
  await finish(1,true);
  const ack=await snap();
  check("fields remain locked until saved readback",ack.disabled===true&&!ack.canSave&&ack.writes===2,ack);
  // Real 700ms Planner / 4s generic readback; no accelerated timers.
  await p.waitForFunction(({n,key,v1})=>hub.reads.length>n&&hub.reads.some((r,i)=>i>=n&&String(r.committed[key])===v1),{n:readsBefore,key,v1},{timeout:6500});
  await openAll();s=await snap();
  check("readback applies earlier save without erasing any accepted newer draft",s.writes===2&&String(s.store["entry-A"][key])===v1&&s.value===(editAllowed?v2:v1),{editAllowed,...s});
  // Fresh unsaved input, same entry/user network interruption. Initial blur is acceptable;
  // no acceptance of changed value in backend until explicit save.
  await setField(v3);await field().focus();
  await p.evaluate(()=>{hub.el.hidden=true;});await p.waitForTimeout(50);await p.evaluate(()=>{hub.el.hidden=false;});await openAll();
  let vis=await snap();check("temporary hidden dashboard does not discard unsaved text",vis.value===v3&&vis.writes===2,vis);
  await apply({connected:false});const down=await snap();
  check("offline removes ability to save",!down.canSave&&down.writes===2,down);
  await apply({connected:true});try{await ensureField()}catch(e){row.reconnectDiagnostic=await snap();console.log("reconnect diagnostic",JSON.stringify(row.reconnectDiagnostic));throw e;}s=await snap();
  check("same actor/installation reconnect preserves unsaved input",s.value===v3&&s.writes===2,s);
  if(card.tag==="daikin-daily-summary-card"){
    const input=field();await input.fill("");await input.pressSequentially("1e");
    const bad=await input.evaluate(e=>e.validity.badInput);
    check("incomplete number really is invalid before reconnect",bad,await snap());
    await apply({connected:false});await apply({connected:true});await ensureField();s=await snap();
    check("unrepresentable partial number is not reset silently",s.value===v1&&s.statuses.some(t=>/incomplete|onvolledige/i.test(t))&&s.writes===2,s);
  }
  // Explicitly re-enter draft if prior witness was red, then bind another installation
  // while a write is in flight. Intentional discard of A's draft is correct for B.
  if(s.value!==v3)await setField(v3);
  await field().press("Tab");await openAll();await click(saveButton());await awaitCount(3);
  await apply({entry:"entry-B"});await ensureField();
  const beforeAck=await snap();await finish(2,true);await p.waitForTimeout(120);s=await snap();
  check("rebind during pending write isolates other installation",beforeAck.value===initial.value&&s.value===initial.value&&s.entry==="entry-B"&&s.writes===3&&String(s.store["entry-A"][key])===v3&&!Object.hasOwn(s.store["entry-B"],key),{beforeAck,...s});
  if(s.setupEntry!=="entry-B"||s.value!==initial.value){
    await p.evaluate(()=>{hub.el.setConfig({...hub.el._config,device_id:"device-entry-B"});hub.apply();});
    await openAll();
    if(!(await field().count())){const b=host.locator('[data-card-settings],[data-planner-settings]').first();await click(b);}
    await ensureField();s=await snap();
    check("explicit card reconfiguration recovers current installation without a write",s.setupEntry==="entry-B"&&s.value===initial.value&&s.writes===3,s);
  }else check("explicit card reconfiguration not needed for live rebind",true,{entry:s.setupEntry});
  await apply({admin:false,actor:"reader-2",lang:lang==="nl"?"en":"nl"});s=await snap();
  check("new read-only actor and locale cannot save or inherit draft",!s.canSave&&(s.disabled===true||s.value===null)&&s.writes===3&&s.store["entry-B"][key]===undefined,s);
  if(process.env.DCM_SETTINGS_SHOT_DIR&&["daikin-daily-summary-card","daikin-planner-card"].includes(card.tag))await host.screenshot({path:path.join(process.env.DCM_SETTINGS_SHOT_DIR,card.tag+".png")});
  check("no network or unintended equipment calls",row.requests.length===0&&row.errors.length===0&&(await counts()).unintended===0,{errors:row.errors,requests:row.requests,counts:await counts()});
 }catch(e){row.fixtureFailure=String(e);console.log(card.tag,width,"FIXTURE",row.fixtureFailure);}
 finally{await p.close();report.mounts.push(row);fs.writeFileSync(out,JSON.stringify(report,null,2));}
}
}finally{await browser.close();}
if(report.checks.some(c=>!c.ok)||report.mounts.some(m=>m.fixtureFailure))process.exitCode=1;
})().catch(err=>{console.error(err);process.exit(1)});
