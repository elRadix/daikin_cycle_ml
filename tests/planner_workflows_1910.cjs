const { chromium } = require("playwright");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const D = JSON.parse(fs.readFileSync(0, "utf8"));
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
(async () => {
  const b = await chromium.launch();
  async function mount(width, lang, dark, tab = "settings", auto = false, stale = false) {
    const p = await b.newPage({viewport:{width,height:900},hasTouch:width<500,colorScheme:dark?"dark":"light"});
    const errors = []; p.on("pageerror", e => errors.push(e.message));
    const css = dark
      ? "--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#b4bbc3;--secondary-background-color:#2b3038"
      : "--card-background-color:#fff;--primary-text-color:#18232c;--secondary-text-color:#4e5e6b;--secondary-background-color:#f2f6f9";
    await p.setContent(`<html style="${css};--divider-color:#ccc"><body style="margin:8px;font:14px Arial"></body></html>`);
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.display='block';this.style.background='var(--card-background-color)';}});customElements.define('ha-form',class extends HTMLElement {});"});
    for (const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
    await p.evaluate(({D,lang,dark,tab,auto,stale}) => {
      Date.now = () => D.now_ts*1000;
      const el = document.createElement("daikin-planner-card");
      el.setConfig({default_tab:tab,...(auto?{}:{language:lang})});
      document.body.append(el);
      const resp = structuredClone(D.setup[lang]), next = structuredClone(resp);
      window.hub = {el,resp,next,calls:[],ready:!stale,sequence:0};
      el.hass = { ...D, language:lang, locale:{language:lang}, themes:{darkMode:dark},
        user:{id:"synthetic",is_admin:true}, callWS:async m => {
          hub.calls.push(m);
          if(m.service==="get_card_setup") return {response:structuredClone(auto ? D.setup[m.service_data.language] : hub.ready ? next : resp)};
          if(m.service==="set_card_settings") {
            for(const f of next.fields) if(f.key in m.service_data.settings) {
              f.set=m.service_data.settings[f.key]!==null;
              f.value=f.set?m.service_data.settings[f.key]:f.default;
            }
            return {response:{changed:Object.keys(m.service_data.settings)}};
          }
          return {response:null};
        }};
      window.DaikinPlannerCardParts.settings.RELOAD_MS.splice(0,99,10,10);
    },{D,lang,dark,tab,auto,stale});
    const card=p.locator("daikin-planner-card");
    const click=async l=>width<500?l.tap():l.click();
    async function openAncestors(l) {
      // Use the real summary interaction, not direct mutation of details.open.
      for(let attempt=0;attempt<5;attempt++){
        const sel=await l.evaluate(e=>{
          const closed=[];for(let n=e.parentElement;n;n=n.parentElement)if(n.tagName==="DETAILS"&&!n.open)closed.push(n);
          const q=closed.at(-1), key=q?.getAttribute("data-dp-fold"), section=q?.getAttribute("data-settings-disclosure");
          return key?`[data-dp-fold="${key}"] > summary`:section?`[data-settings-disclosure="${section}"] > summary`:null;
        });
        if(!sel) return;
        await click(card.locator(sel));
      }
    }
    const close=async()=>{assert.deepEqual(errors,[]);await p.close();};
    return {p,card,click,openAncestors,close};
  }
  try {
    for(const [width,lang,dark] of [[390,"en",false],[390,"nl",true],[1280,"fr",false]]){
      const {p,card,click,openAncestors,close}=await mount(width,lang,dark);
      await card.locator("[data-st=save]").waitFor();
      for(const [key,choice,check] of [["native_notifications_enabled","",true],["native_notify_modes",'[data-choice="advise"]',true],["notification_language","",false],["solar_share","",false]]){
        const l=card.locator(`[data-sf="${key}"]${choice}`).first();
        await openAncestors(l);
        const snapshot=()=>l.evaluate(e=>({value:e.value,checked:e.checked,draft:{...e.getRootNode().host._stg.draft}}));
        const before=await snapshot();
        if(check) await click(l);
        else {const options=await l.locator("option").evaluateAll(all=>all.map(e=>e.value)); await l.selectOption(options.find(x=>x!==before.value));}
        const changed=await snapshot();
        assert.notEqual(check?changed.checked:changed.value,check?before.checked:before.value,key);
        await l.focus();
        const refreshed=await l.evaluate(e=>{
          const el=e.getRootNode().host,h=el.hass,id=Object.keys(h.entities).find(id=>h.entities[id].translation_key==="plan");
          const previous=el._sig, st=h.states[id];
          hub.sequence+=1;
          el.hass={...h,states:{...h.states,[id]:{...st,last_updated:new Date(Date.now()+hub.sequence*1000).toISOString()}}};
          return {redrawn:el._sig!==previous, same:e===el.shadowRoot.querySelector(`[data-sf="${e.dataset.sf}"]${e.dataset.choice?`[data-choice="${e.dataset.choice}"]`:""}`), focused:el.shadowRoot.activeElement===e};
        });
        assert.deepEqual(refreshed,{redrawn:true,same:true,focused:true});
        assert.deepEqual(await snapshot(),changed);
        await click(card.locator("[data-st=cancel]"));
        assert.deepEqual(await snapshot(),before,key+" restores actual selection");
        assert.equal(await p.evaluate(()=>hub.calls.filter(m=>m.service==="set_card_settings").length),0);
      }
      await close();
    }
    for(const [next,openBefore] of [["nl",false],["fr",false],["de",false],["nl",true],["en",false]]){
      const {p,card,click,close}=await mount(390,"en",false,"today",true);
      await p.waitForFunction(()=>hub.el._setup?.state?.data?.fields?.length);
      if(openBefore){await click(card.locator("[data-planner-settings]"));await card.locator("[data-st=save]").waitFor();}
      await p.evaluate(next=>{const el=hub.el;el.hass={...el.hass,language:next,locale:{language:next}}},next);
      if(!openBefore) await click(card.locator("[data-planner-settings]"));
      const want=D.setup[next].fields.find(x=>x.key==="price_adder").label;
      await p.waitForFunction(want=>hub.el._stg?.data?.fields.find(x=>x.key==="price_adder")?.label===want,want);
      assert.equal(await card.locator('label[for="stf-price_adder"] > span:first-child').textContent(),want);
      const requests=await p.evaluate(()=>hub.calls.filter(m=>m.service==="get_card_setup").map(m=>m.service_data.language));
      assert.equal(requests[0],"en");
      assert.equal(requests.at(-1),next);
      assert.equal(requests.filter(x=>x===next).length,1,"no duplicate same-language read");
      assert.equal(await p.evaluate(()=>hub.calls.filter(m=>m.service==="set_card_settings").length),0);
      await close();
    }
    for(const [width,lang] of [[390,"en"],[1280,"nl"]]){
      const {p,card,click,openAncestors,close}=await mount(width,lang,false,"settings",false,true);
      await card.locator("[data-st=save]").waitFor();
      const savings=card.locator('[data-stp="savings"]');
      await openAncestors(savings);
      await click(savings);
      await click(card.locator("[data-st=save]"));
      await p.waitForFunction(()=>!hub.el._stg.busy&&hub.el._stg.unconfirmedSettings?.plan_preheat_k===2);
      assert.equal(await p.evaluate(()=>hub.el._stg.data.fields.find(f=>f.key==="plan_preheat_k").value),1);
      const reads=await p.evaluate(()=>hub.calls.filter(m=>m.service==="get_card_setup").length);
      await p.evaluate(()=>hub.ready=true);
      await click(card.locator('[role="tab"][data-tab="today"]'));
      await click(card.locator("[data-planner-settings]"));
      await p.waitForFunction(()=>hub.el._stg.data.fields.find(f=>f.key==="plan_preheat_k").value===2);
      assert.equal(await card.locator("[data-sf=plan_preheat_k]").inputValue(),"2");
      assert.equal(await p.evaluate(()=>hub.calls.filter(m=>m.service==="set_card_settings").length),1);
      assert.equal(await p.evaluate(()=>hub.calls.filter(m=>m.service==="get_card_setup").length),reads+1);
      assert.equal(await p.evaluate(()=>hub.el._stg.unconfirmedSettings),null);
      await close();
    }
  } finally { await b.close(); }
})().catch(err=>{console.error(err);process.exit(1);});
