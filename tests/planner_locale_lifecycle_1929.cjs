/* #1929 deterministic actual Planner settings lifecycle. Usage: node card-lifecycle.cjs fixture.json frontend result.json
   Fixture schema: the actual lab get_card_setup payload + synthetic HA state for six native cards.
   No server network, external requests or writes. */
const fs=require('node:fs'),path=require('node:path'),{chromium}=require('playwright'),assert=require('node:assert/strict');
const [fixture,front,out]=process.argv.slice(2);
const cards=JSON.parse(fs.readFileSync(fixture,'utf8')).filter(c=>!process.env.CARD_FILTER||c.tag.includes(process.env.CARD_FILTER));
const report={seed:0x1536703,checks:[],mounts:[]};
let rng=report.seed;function random(){rng=(Math.imul(rng,1664525)+1013904223)>>>0;return rng/2**32;}
function shuffle(a){for(let i=a.length-1;i>0;i--){const j=Math.floor(random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a;}
function save(){fs.writeFileSync(out,JSON.stringify(report,null,2));}
(async()=>{
const browser=await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
try{
for(const card of cards){
 const p=await browser.newPage({viewport:{width:390,height:780},hasTouch:true,locale:"en",colorScheme:"dark"});
 const row={card:card.tag,checks:[],errors:[],requests:[]};p.on("pageerror",e=>row.errors.push(e.message));await p.route("**/*",route=>{row.requests.push(route.request().url());return route.abort()});
 const check=(name,ok,details)=>{const r={card:card.tag,name,ok,details};row.checks.push(r);report.checks.push(r);console.log(card.tag,name,ok?"PASS":"FAIL",ok?"":JSON.stringify(details));};
 try{
  await p.setContent('<html lang="en" style="--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#b4bbc3"><body style="margin:8px;font:14px Arial,sans-serif"><main></main></body></html>');
  await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.cssText='display:block;color:var(--primary-text-color);background:var(--card-background-color)';}});customElements.define('ha-form',class extends HTMLElement {});"});
  await p.addScriptTag({content:card.files.map(f=>fs.readFileSync(path.join(front,path.basename(f)),"utf8")).join("\n;\n")});
  await p.evaluate(card=>{
   const base=structuredClone(card.c), fixed=Date.parse(base.now||"2026-12-15T12:00:00Z");
   if(Number.isFinite(fixed))Date.now=()=>fixed;
   const el=document.querySelector("main").appendChild(document.createElement(card.tag));el.setConfig({...base.config});
   const hub=window.hub={el,card,base,pending:[],writes:[],entry:"entry-A",lang:"en",admin:true,actor:"admin-1",connected:true};
   hub.apply=(changes={})=>{
    Object.assign(hub,changes);
    const c=structuredClone(base),entry=hub.entry,lang=hub.lang;
    for(const [id,e] of Object.entries(c.entities))if(e.platform==="daikin_cycle_ml"){
      e.device_id="device-"+entry;e.config_entry_id=entry;
      if(c.states[id]?.attributes && Object.hasOwn(c.states[id].attributes,"configured_entry_id")) c.states[id].attributes.configured_entry_id=entry;
    }
    c.devices={["device-"+entry]:{config_entry_id:entry,config_entries:[entry],model:"EPRA12EAV3"}};
    el.hass={...c,config:{time_zone:"Europe/Brussels",currency:"EUR",...(c.hass_config||c.ha_config||c.config)},language:lang,locale:{language:lang},themes:{darkMode:true},user:{id:hub.actor,is_admin:hub.admin},connected:hub.connected,
      callWS:async m=>{
       if(m.service==="get_card_setup")return new Promise((resolve,reject)=>hub.pending.push({entry:m.service_data.entry_id,lang:m.service_data.language,actor:hub.actor,resolve,reject,done:false}));
       if(m.service==="set_card_settings"){hub.writes.push(m);return {response:{changed:[]}};}
       if(m.service==="get_report")return {response:{...card.report,mode:m.service_data?.mode}};
       if(m.type==="blueprint/list")return card.inventory||{};
       return c.history||{};
      }, callService:async(...a)=>hub.writes.push(a)};
   };
   hub.release=(index,marker,badEntry=false)=>{
    const q=hub.pending[index];if(!q||q.done)throw Error("bad release "+index);q.done=true;
    if(marker==="OLD-LOCALE-NETWORK-ERROR"){q.reject(new Error("Connection interrupted"));return;}
    const resp=structuredClone(card.setup[q.lang]||card.setup.en);resp.entry_id=badEntry?"entry-WRONG":q.entry;resp.model=marker;
    if(q.lang==="fr")resp.fields=resp.fields.map(f=>({...f,label:"FR-"+f.label}));
    q.resolve({response:resp});
   };
   hub.apply();
  },card);
  const host=p.locator(card.tag);
  await p.waitForTimeout(30);
  const settings=host.locator('[data-card-settings],[data-planner-settings]').first();
  await settings.tap({timeout:1500});
  const pending=()=>p.evaluate(()=>hub.pending.map(({entry,lang,actor,done})=>({entry,lang,actor,done})));
  const apply=async change=>{await p.evaluate(c=>hub.apply(c),change);await p.waitForTimeout(50);};
  const release=async(index,marker,bad=false)=>{await p.evaluate(({index,marker,bad})=>hub.release(index,marker,bad),{index,marker,bad});await p.waitForTimeout(50);};
  const snapshot=async()=>{
    // Settings neatly collapse several disclosures; reveal their real user-facing controls
    // before assessing value access. Only the data attached to the live card may qualify.
    await host.evaluate(el=>{for(const d of el.shadowRoot.querySelectorAll("details"))d.open=true;});
    await p.waitForTimeout(100);
    return host.evaluate(el=>({visible:[...el.shadowRoot.querySelectorAll(".dsh,.dsc")].filter(e=>e.getBoundingClientRect().width>0).map(e=>e.textContent),
       dataModel:el._setup?.state?.data?.model||null,plannerModel:el._stg?.data?.model||null,plannerError:el._stg?.error||null,
       enabled:[...el.shadowRoot.querySelectorAll("[data-sf]")].filter(e=>e.getBoundingClientRect().width>0&&!e.disabled).length,
       save:[...el.shadowRoot.querySelectorAll('[data-ds="save"],[data-st="save"]')].filter(e=>e.getBoundingClientRect().width>0&&!e.disabled).length,writes:hub.writes.length}));
  };
  const index=(qs,entry,lang,actor)=>qs.findLastIndex(q=>!q.done&&q.entry===entry&&q.lang===lang&&q.actor===actor);
  const ensure=(i,why)=>{if(i<0)throw Error("fixture no request for "+why);return i;};
  // Planner can make two legitimate reads (setup panel + settings draft).
  // Complete every current-scope request, including requests queued by a redraw.
  const drain=async(entry,lang,actor,marker,bad=false)=>{
    for(let n=0;n<6;n++){
      const qs=await pending(),idx=qs.flatMap((q,i)=>!q.done&&q.entry===entry&&q.lang===lang&&q.actor===actor?[i]:[]);
      if(!idx.length){await p.waitForTimeout(50);if(!(await pending()).some(q=>!q.done&&q.entry===entry&&q.lang===lang&&q.actor===actor))return;}
      for(const i of idx)await release(i,marker,bad);
    }
    throw Error("unbounded duplicate reads "+entry+":"+lang+":"+actor);
  };
  let q=await pending(),a1=ensure(index(q,"entry-A","en","admin-1"),"A/EN");
  // A -> B -> A: earlier A is also obsolete, even if its entry matches again.
  await apply({entry:"entry-B",lang:"nl"});q=await pending();let b=ensure(index(q,"entry-B","nl","admin-1"),"B/NL");
  await apply({entry:"entry-A",lang:"fr"});q=await pending();let a2=ensure(index(q,"entry-A","fr","admin-1"),"A/FR");
  await drain("entry-A","fr","admin-1","LATEST-FR");
  let s=await snapshot();check("source + locale current response",s.dataModel==="LATEST-FR" && (card.tag!=="daikin-planner-card"||s.plannerModel==="LATEST-FR"),s);
  for(const [entry,lang,name] of shuffle([["entry-A","en","STALE-A"],["entry-B","nl","STALE-B"]]))await drain(entry,lang,"admin-1",name);
  await drain("entry-A","fr","admin-1","LATEST-FR");
  s=await snapshot();check("A-B-A delayed responses cannot overwrite current",s.dataModel==="LATEST-FR" && (card.tag!=="daikin-planner-card"||s.plannerModel==="LATEST-FR"),s);
  // A read under an administrator is stranded by a disconnect and identity downgrade.
  await apply({lang:"nl"});q=await pending();let privileged=ensure(index(q,"entry-A","nl","admin-1"),"privileged");
  await apply({connected:false});
  s=await snapshot();check("disconnect immediate no editable controls",s.enabled===0&&s.save===0,s);
  await apply({connected:true,actor:"reader-2",admin:false});
  q=await pending();let reader=ensure(index(q,"entry-A","nl","reader-2"),"reader");
  await drain("entry-A","nl","reader-2","READER-NL");await drain("entry-A","nl","admin-1","OLD-ADMIN");
  await drain("entry-A","nl","reader-2","READER-NL");
  s=await snapshot();check("readonly downgrade + stale privileged response",s.enabled===0&&s.save===0&&s.dataModel==="READER-NL" && (card.tag!=="daikin-planner-card"||s.plannerModel==="READER-NL"),s);
  // Detach/reinsert while changing user/locale; stale wrong-entry payload never accepted.
  await p.evaluate(()=>{const el=hub.el;el.remove();document.querySelector("main").appendChild(el);});
  await apply({actor:"admin-3",admin:true,lang:"en"});q=await pending();let wrong=ensure(index(q,"entry-A","en","admin-3"),"admin-3");
  if(card.tag==="daikin-planner-card"){
    await release(wrong,"WRONG-ENTRY",true);
    // Keep the tab's own retry in flight while shared Setup transitions locale.
    await p.waitForFunction(()=>hub.pending.some(q=>!q.done&&q.entry==="entry-A"&&q.lang==="en"&&q.actor==="admin-3"),{},{timeout:2000});
  }else await drain("entry-A","en","admin-3","WRONG-ENTRY",true);
  s=await snapshot();check("mismatched service response rejected",s.dataModel!=="WRONG-ENTRY"&&s.plannerModel!=="WRONG-ENTRY"&&s.enabled===0&&s.save===0,s);
  await apply({lang:"nl"});q=await pending();let correct=ensure(index(q,"entry-A","nl","admin-3"),"admin-3 NL");
  await drain("entry-A","nl","admin-3","RECONNECTED-NL");
  const marker=process.env.DCM_LOCALE_ABA?"CURRENT-EN":"RECONNECTED-NL";
  const oldMarker=process.env.DCM_OLD_LOCALE_SUCCESS?"OUTDATED-EN":"OLD-LOCALE-NETWORK-ERROR";
  if(process.env.DCM_LOCALE_ABA){
    // EN's own fallback is still pending. Switch NL→EN again: the new
    // EN request must not be confused with the previous generation.
    const before=(await pending()).length;
    await apply({lang:"en"});
    await p.waitForFunction(n=>hub.pending.slice(n).some(q=>!q.done&&q.lang==="en"),before,{timeout:2000});
    const fresh=(await pending()).flatMap((q,i)=>i>=before&&!q.done&&q.lang==="en"?[i]:[]);
    for(const i of fresh)await release(i,marker);
    const old=(await pending()).flatMap((q,i)=>i<before&&!q.done&&q.lang==="en"?[i]:[]);
    for(const i of old)await release(i,oldMarker);
    await drain("entry-A","en","admin-3",marker);
  }else{
    await drain("entry-A","en","admin-3",oldMarker);
    await drain("entry-A","nl","admin-3",marker);
  }
  s=await snapshot();
  row.pending=await pending();
  check("late old-locale completion cannot suppress successful current settings",s.dataModel===marker&&(card.tag!=="daikin-planner-card"||s.plannerModel===marker)&&s.enabled>0,{...s,pending:row.pending});
  check("no unintended service writes or requests",s.writes===0&&row.requests.length===0,s.writes);
 }catch(e){row.fixtureFailure=String(e);console.log(card.tag,"FIXTURE",row.fixtureFailure);}
 finally{await p.close();report.mounts.push(row);save();}
}
}finally{await browser.close();}
if(report.checks.some(c=>!c.ok)||report.mounts.some(m=>m.fixtureFailure||m.errors.length))process.exitCode=1;
})().catch(err=>{console.error(err);process.exit(1)});
