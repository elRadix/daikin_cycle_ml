/* #1523: mounted browser projection over existing card fixtures, no services. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const root = path.join(__dirname, '..');
const front = path.join(root,'custom_components/daikin_cycle_ml/frontend');
const core = fs.readFileSync(path.join(front,'dcm-defrost-learning.js'),'utf8');
const w = {};vm.runInNewContext(core,{window:w,Intl,Date});
const title = ['Defrost and reversal learning','Leren van ontdooiingen','Apprentissage des dégivrages','Apprendimento di sbrinamento','Abtau- und Umkehrlernmodell','Uczenie odszraniania'];
const langs = ['en','nl','fr','it','de','pl'];
const make = now => ({status:'qualified',as_of:now-10,tier:'advanced',periodic:{status:'qualified',interval_min:360,due_in_run_min:30,due_range_run_min:[24,36],holdout_count:8,error_min:5},icing:{status:'qualified',model:'temperature_humidity',holdout_count:20},anomaly:{status:'normal'},categories:{periodic_likely:{count:3,duration_s:300,electric_kwh:null,heat_removed_kwh:0.2,buh_electric_kwh:0,recovery_s:240,recovery_electric_kwh:0.4,measured_count:{duration_s:3,electric_kwh:1,heat_removed_kwh:3,buh_electric_kwh:3,recovery_s:3,recovery_electric_kwh:3}},mixed:{count:1}}});
const sample={...make(1795093200),partial_phase_count:2};
const partial=['Unconfirmed phase receipts','Onbevestigde fasemeldingen','Signaux de phase non confirmés','Segnali di fase non confermati','Unbestätigte Phasenmeldungen','Niepotwierdzone sygnały fazy'];
for (const [i,lang] of langs.entries()) {
  const html=w.DcmDefrostLearning.render(sample,lang,1795093200,'UTC');
  assert.ok(html.includes(title[i]));assert.ok(html.includes(partial[i]));assert.ok(html.includes('24–36'));assert.ok(html.includes('— (1/3)'));assert.ok(html.includes('data-defrost-learning'));
  assert.ok(!w.DcmDefrostLearning.render({...sample,status:'stale'},lang,1795093200,'UTC').includes('24–36'));
  assert.ok(!w.DcmDefrostLearning.render(sample,lang,1795096200,'UTC').includes('24–36'));
  assert.equal(w.DcmDefrostLearning.render(null,lang,1795093200,'UTC'),'');
  const review = {status:'review',actions:[{kind:'preheat',start:1795093800,end:1795094400,reason:'icing_risk'}],forecast:[{ts:1795093200,risk:0.7}]};
  const render = expired => w.DcmDefrostLearning.review(review,lang,1795093200,()=> 'TEST-TIME',1795093200,()=>expired);
  assert.ok(render(false).includes('70 %')); assert.ok(!render(true).includes('70 %'));assert.ok(!render(true).includes('TEST-TIME'));
  assert.ok(!render(false).includes('<button'));
}
if (process.argv.includes('--node-only')) { console.log('Six locale projection checks passed'); process.exit(0); }
const { chromium } = require('playwright');
const cfg = JSON.parse(fs.readFileSync(0,'utf8')||'{}');
(async()=>{
  const b=await chromium.launch(process.env.DCM_CHROMIUM?{executablePath:process.env.DCM_CHROMIUM}:{ });let mounted=0;
  try {
    const files=[...fs.readFileSync(path.join(front,'__init__.py'),'utf8').matchAll(/"([a-z0-9-]+\.js)"/g)].map(m=>m[1]);
    const fixture=JSON.parse(fs.readFileSync(path.join(root,'tests/fixtures/card_states_427.json'),'utf8'));
    for (const [i,lang] of langs.entries()) {
      for (const width of [320,1024]) {
        const p=await b.newPage({viewport:{width,height:900}}); const errors=[];p.on('pageerror',e=>errors.push(e.message));
        await p.setContent('<html><body style="margin:0;padding:4px;font:14px Arial;--primary-text-color:#17242d;--secondary-text-color:#435363;--card-background-color:#fff;--divider-color:#cddde7"><div id="scenario">heating</div><div id="language"></div><div id="mode">off</div><input id="tariff" checked><input id="emhass"></body></html>');
        await p.clock.install({time:new Date(fixture.now)});
        await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{connectedCallback(){this.style.display='block';}});customElements.define('ha-form',class extends HTMLElement{});"});
        for(const f of files) await p.addScriptTag({path:path.join(front,f)});
        // Local smoke run uses the repository's synthetic demo plan; CI passes an existing
        // production-code-generated plan from test_652_planner_card._states instead.
        if(!cfg.plan) await p.addScriptTag({content:fs.readFileSync(path.join(root,'analytics/demo_site/demo.js'),'utf8').split('function report(')[0]+';window.makePlanFixture=fixture;'});
        for (const [kind,tab] of [['daily-summary','today'],['efficiency','today'],['planner','plan']]) {
          await p.evaluate(({kind,tab,fixture,lang,plan,sample})=>{
            document.querySelectorAll('daikin-daily-summary-card,daikin-efficiency-card,daikin-planner-card').forEach(el=>el.remove());
            const base=JSON.parse(JSON.stringify(kind==='planner'?(plan||(()=>{for(const [id,value] of Object.entries({scenario:'heating',language:lang,mode:'off'}))document.getElementById(id).value=value;return window.makePlanFixture();})()):fixture));
            const role=kind==='planner'?'plan':'defrost_count_today';
            const id=Object.keys(base.entities).find(id=>base.entities[id].translation_key===role);
            const a=base.states[id].attributes; const time=kind==='planner'?a.ts+60:Date.parse(fixture.now)/1000;
            Date.now=()=>time*1000;sample.as_of=time-10;a.defrost_learning=sample;
            if(kind==='planner')a.defrost_review={status:'review',actions:[{kind:'preheat',start:time+600,end:time+1200,reason:'periodic_run_exposure'}],forecast:[]};
            const el=document.createElement(`daikin-${kind}-card`);el.style.display='block';el.setConfig({language:lang,default_tab:tab});
            el.hass={...base,connected:true,language:lang,locale:{language:lang},config:{time_zone:'UTC',currency:'EUR'},callWS:async()=>({}),callService:async()=>{throw Error('Read-only test called service');}};
            document.body.append(el);
            for (const fold of el.shadowRoot.querySelectorAll('[data-dp-fold]')) fold.open = true;   // #1828: the hours stay folded until the user opens them
          },{kind,tab,fixture,lang,plan:cfg.plan,sample});
          const box=p.locator(`daikin-${kind}-card`).locator('[data-defrost-learning]').last();await box.waitFor();
          assert.ok((await box.locator('summary').innerText()).includes(title[i]),`${kind} ${lang}`);
          await box.locator('summary').click();
          assert.ok((await box.innerText()).includes('24–36'),`${kind} ${lang} no conditional range`);
          assert.ok(await box.evaluate(el=>el.scrollWidth<=el.clientWidth+1),`${kind} ${lang} width ${width}`);
          assert.equal(await box.locator('button').count(),0);
          if(cfg.shots){fs.mkdirSync(cfg.shots,{recursive:true});await box.screenshot({path:path.join(cfg.shots,`${kind}-${lang}-${width}.png`)});}
          mounted++;
        }
        assert.deepEqual(errors,[]);await p.close();
      }
    }
  }finally{await b.close();}
  console.log(`${mounted} mounted card/locale/viewport checks passed`);
})().catch(err=>{console.error(err);process.exit(1);});
