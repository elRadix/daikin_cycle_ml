const {chromium}=require("playwright"), fs=require("node:fs"), assert=require("node:assert/strict");
const cards=JSON.parse(fs.readFileSync(0,"utf8"));
(async()=>{
 const b=await chromium.launch();
 try {
  for(const d of cards) for(const dark of [false,true]){
   const p=await b.newPage({viewport:{width:390,height:900},colorScheme:dark?"dark":"light"});
   const errors=[];p.on("pageerror",e=>errors.push(e.message));
   const css=dark
    ? "--card-background-color:#20252a;--primary-text-color:#f1f3f5;--secondary-text-color:#b4bbc3;--secondary-background-color:#2b3038;--divider-color:#3e4853;background:#15191e"
    : "--card-background-color:#fff;--primary-text-color:#18232c;--secondary-text-color:#4e5e6b;--secondary-background-color:#f2f6f9;--divider-color:#dbe4eb;background:#f1f5f8";
   await p.setContent(`<html style="${css}"><body style="margin:8px;font:14px/1.35 Arial,sans-serif;color:var(--primary-text-color)"></body></html>`);
   await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement {connectedCallback(){this.style.cssText='display:block;background:var(--card-background-color);color:var(--primary-text-color)';}});customElements.define('ha-form',class extends HTMLElement {});"});
   for(const f of d.files)await p.addScriptTag({content:fs.readFileSync(f,"utf8")});
   await p.evaluate(({d,dark})=>{
    const c=d.c; Date.now=()=>c.now_ts?c.now_ts*1000:Date.parse(c.now||"2026-12-15T12:00:00Z");
    const el=document.createElement(d.tag);el.setConfig(c.config||{});document.body.appendChild(el);
    el.hass={...c,language:"en",locale:{language:"en"},themes:{darkMode:dark},user:{id:"synthetic",is_admin:false},
     config:c.hass_config||c.ha_config||c.config,
     callWS:async m=>{
      if(m.service==="get_report")return {response:{...d.report,mode:m.service_data.mode}};
      if(m.service==="get_card_setup")return {response:d.setup||{entry_id:m.service_data.entry_id,fields:[],checks:[],version:"test",model:"EPRA12EAV3"}};
      return c.history||{};
     }};
   },{d,dark});
   const card=p.locator(d.tag);
   async function tab(k){await card.locator(`[role=tab][data-tab="${k}"]`).click();}
   async function confirm(selector){
    const l=card.locator(selector).filter({visible:true});
    await l.first().waitFor({timeout:5000});
    const result=await l.evaluateAll(nodes=>{
      // Canvas reads computed colors into sRGB (including CSS color-mix()).
      const canvas=document.createElement("canvas");canvas.width=canvas.height=1;
      const ctx=canvas.getContext("2d",{willReadFrequently:true});
      const rgba=s=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data]};
      const lum=c=>c.slice(0,3).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
      return nodes.map(e=>{
       const fg=rgba(getComputedStyle(e).color);
       let bg;
       for(let n=e;n;n=n.parentElement||n.getRootNode()?.host){
        const color=rgba(getComputedStyle(n).backgroundColor);
        if(color[3]===255){bg=color;break;}
       }
       if(!bg||fg[3]!==255)throw new Error("Cannot compare non-opaque text background");
       const a=lum(fg),b=lum(bg);
       return {text:e.textContent.trim(),ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
      });
    });
    for(const entry of result) assert(entry.ratio>=4.5,`${d.tag} dark=${dark} ${selector} ${JSON.stringify(entry)}`);
   }
   if(d.tag==="daikin-daily-summary-card"){
    await tab("today");await confirm(".tv[style*='color:']");await confirm(".more");
    await tab("overview");await confirm(".win.on");
   } else if(d.tag==="daikin-efficiency-card"){
    await tab("live");await confirm(".tv[style*='color:']");await confirm("b[style*='color:']");
    await tab("control");await confirm(".bpv");
   } else if(d.tag==="daikin-performance-card"){
    await confirm(".more[data-act=prof]");
   } else if(d.tag==="daikin-building-card"){
    await tab("overview");await confirm(".doc a");
    await tab("battery");await confirm(".bp");
   } else if(d.tag==="daikin-reports-card"){
    await tab("overview");await confirm(".why .dt");
    await card.locator("[data-card-settings]").click();
    await confirm(".dsbtn:not([disabled])");
   } else {
    await card.locator("[data-planner-settings]").click();
    await confirm(".dsbtn:not([disabled])");
   }
   assert.deepEqual(errors,[]);
   await p.close();
  }
 } finally {await b.close()}
})().catch(err=>{console.error(err);process.exit(1)});
